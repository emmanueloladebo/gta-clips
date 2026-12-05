"""
Candidate Worker: Groq LLM highlight detection and optional vision adapter.
Enforces text-only guardrails, token context budgets, JSON schema validation,
and deduplication.
"""
import asyncio
import json
import hashlib
import logging
import re
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import Segment, Transcript, Candidate, Clip, UsageRecord, Streamer, StreamSession, SystemConfig
from packages.shared.enums import SegmentStatus, CandidateStatus, MetricType, PlatformType
from packages.shared.schemas import HighlightCandidateScoring, GroqScoringPayload, SpeakerLabel
from packages.shared import headline_learning
from packages.shared.speakers import build_speaker_directive, dominant_speaker_id, resolve_speaker_labels, speaker_talk_stats

logger = logging.getLogger(__name__)


def _utterance_spans(utterances: List[Dict[str, Any]]) -> List[Tuple[float, float, str]]:
    """Normalise raw Deepgram utterances into sorted (start, end, text) spans."""
    spans: List[Tuple[float, float, str]] = []
    for u in utterances or []:
        if not isinstance(u, dict) or not str(u.get("text", "")).strip():
            continue
        try:
            us = max(0.0, float(u.get("start", 0.0)))
            ue = float(u.get("end", us))
        except (TypeError, ValueError):
            continue
        if ue > us:
            spans.append((us, ue, str(u["text"])))
    spans.sort(key=lambda span: span[0])
    return spans


def _snap_start_backward(spans: List[Tuple[float, float, str]], t: float) -> float:
    """Move a start time back to the beginning of the sentence that contains it."""
    chosen = spans[0][0]
    for us, _ue, _txt in spans:
        if us <= t:
            chosen = us
        else:
            break
    return chosen


def _snap_end_forward(spans: List[Tuple[float, float, str]], t: float) -> float:
    """Move an end time forward to the end of the sentence that contains it."""
    for _us, ue, _txt in spans:
        if ue >= t:
            return ue
    return spans[-1][1]


def find_utterance_bounds(
    utterances: List[Dict[str, Any]],
    evidence_quote: str,
    fallback_start: float,
    fallback_end: float,
    segment_duration: float
) -> Tuple[float, float]:
    """
    Locates the spoken quote in Deepgram utterances to anchor ground-truth timestamps.

    Guarantees two things the raw AI timestamps do not:
      1. The clip never starts or ends in the middle of a spoken sentence — both
         edges are snapped to whole-utterance boundaries.
      2. The clip stays inside the duration policy [MIN_CLIP_SECONDS,
         MAX_CLIP_SECONDS]. When a moment runs right up to the end of the
         capture segment, the window is allowed to continue past the segment
         boundary (the renderer stitches the next contiguous segment) so the
         sentence/thought is not cut off mid-way.
    """
    min_sec = float(settings.MIN_CLIP_SECONDS)
    max_sec = float(settings.MAX_CLIP_SECONDS)
    continuation = float(settings.SEGMENT_CONTINUATION_SECONDS)

    seg_dur = max(0.0, float(segment_duration))
    hard_limit = seg_dur + continuation

    spans = _utterance_spans(utterances)

    s = max(0.0, float(fallback_start))
    e = max(s, float(fallback_end))

    # 1) Anchor to the evidence quote so timestamps follow the actual speech.
    best_start = best_end = None
    if spans and evidence_quote:
        quote_words = [w for w in evidence_quote.lower().split() if len(w) > 3]
        max_overlap = 0
        for us, ue, text in spans:
            overlap = sum(1 for w in quote_words if w in text.lower())
            if overlap > max_overlap:
                max_overlap = overlap
                best_start, best_end = us, ue
        if max_overlap < 1:
            best_start = best_end = None

    if best_start is not None:
        # Include a little buildup before the quote and resolution after it.
        s = max(0.0, min(s, best_start - 10.0))
        e = max(e, best_end + 15.0)

    # 2) Snap both edges to whole sentences so nothing is cut mid-sentence.
    if spans:
        s = max(0.0, min(s, _snap_start_backward(spans, s)))
        e = _snap_end_forward(spans, e)

    # 3) If the moment runs to the very end of the segment, let it continue into
    #    the next contiguous segment so the final sentence can finish.
    if spans and e >= seg_dur - 0.75 and hard_limit > e:
        e = hard_limit

    # Without utterance evidence there is no basis to spill into the next
    # segment, so cap at the segment boundary in that case.
    limit = hard_limit if spans else seg_dur
    e = min(e, limit)

    # 4) Enforce the duration policy. Extend backwards first so the payoff is
    #    preserved, then trim any excess tail back to a whole-sentence boundary.
    if e - s < min_sec:
        s = max(0.0, e - min_sec)
        if e - s < min_sec:
            e = min(limit, s + min_sec)

    if e - s > max_sec:
        trimmed = None
        for _us, ue, _txt in spans:
            if s < ue <= s + max_sec:
                trimmed = ue
        if trimmed is not None and (trimmed - s) >= min_sec:
            e = trimmed
        else:
            e = s + max_sec

    if e <= s:
        e = min(limit, s + min_sec)

    return round(s, 1), round(e, 1)


def build_tiktok_fallback_highlight(
    transcript_text: str,
    utterances: List[Dict[str, Any]],
    segment_duration: float,
    streamer_name: str,
) -> Optional[HighlightCandidateScoring]:
    """Choose a real speech-dense window when the scorer returns no highlights."""
    duration = max(0.0, float(segment_duration))
    if duration < 10.0 or not transcript_text.strip():
        return None

    window = min(45.0, duration)
    latest_start = max(0.0, duration - window)
    valid_utterances: List[Tuple[float, float, str]] = []
    for item in utterances:
        if not isinstance(item, dict) or not str(item.get("text", "")).strip():
            continue
        try:
            start = max(0.0, float(item.get("start", 0.0)))
            end = min(duration, float(item.get("end", start)))
        except (TypeError, ValueError):
            continue
        if end >= start:
            valid_utterances.append((start, end, str(item["text"]).strip()))

    if valid_utterances:
        starts = {0.0, latest_start}
        starts.update(float(value) for value in range(0, int(latest_start) + 1, 15))
        starts.update(
            max(0.0, min(latest_start, start - 2.0))
            for start, _, _ in valid_utterances
        )
        start_second = max(
            starts,
            key=lambda start: sum(
                len(text.split())
                for utterance_start, utterance_end, text in valid_utterances
                if utterance_start < start + window and utterance_end >= start
            ),
        )
    else:
        start_second = latest_start / 2.0
    end_second = min(duration, start_second + window)
    window_text = " ".join(
        text
        for utterance_start, utterance_end, text in valid_utterances
        if utterance_start < end_second and utterance_end >= start_second
    )
    quote = re.sub(r"\s+", " ", window_text or transcript_text).strip()[:500]
    if not quote:
        return None

    clean_name = streamer_name.strip() or "Host"
    clean_quote = re.sub(r"\s+", " ", quote).strip()
    snippet = clean_quote[:170].rstrip()
    if len(clean_quote) > 170 and " " in snippet:
        snippet = snippet[: snippet.rfind(" ")].rstrip(" ,;:-")
    headline = f'{clean_name.upper()} ON LIVE: "{snippet.upper()}" 😭'[:200]
    caption_quote = quote if len(quote) <= 220 else f"{quote[:217].rstrip()}..."
    return HighlightCandidateScoring(
        hook_summary="Automatically selected spoken moment",
        headline=headline,
        caption=f'"{clean_name}: {caption_quote}"',
        start_second=round(start_second, 1),
        end_second=round(end_second, 1),
        duration_seconds=round(end_second - start_second, 1),
        score=0.0,
        excitement_score=0.0,
        clarity_score=0.0,
        why_highlight="Fallback clip selected from the live transcript because no scored moment cleared the highlight threshold.",
        evidence_quote=quote,
        safety_flags=[],
    )


class GroqCandidateWorker:
    def __init__(self):
        # Primary: 9router AI Gateway (OpenAI compatible)
        self.router_api_key = settings.ROUTER_API_KEY
        self.router_base_url = settings.ROUTER_BASE_URL.rstrip("/")
        self.router_model_id = settings.ROUTER_MODEL_ID or "openai/gpt-6-luna"
        self.model_id = self.router_model_id

        # Fallback: Groq / GPT-OSS
        self.groq_api_key = settings.GROQ_API_KEY
        self.groq_base_url = settings.GROQ_BASE_URL.rstrip("/")
        self.groq_model_id = settings.GROQ_MODEL_ID or "openai/gpt-oss-120b"

        self.vision_enabled = settings.VISION_MODEL_ENABLED
        self.vision_model_id = settings.VISION_MODEL_ID
        self.max_retries = 3

    def build_prompt(
        self,
        transcript_text: str,
        duration_seconds: float,
        recent_headlines: Optional[List[str]] = None,
        streamer_name: str = "Host",
        content_focus: str = "",
        speaker_directive: str = "",
        speaker_count: int = 0,
        learning_block: str = ""
    ) -> str:
        """Construct a genre-neutral prompt for talk / IRL / desktop livestream moments."""
        banned_section = ""
        if recent_headlines:
            formatted_recent = "\n".join(f"- {h}" for h in recent_headlines[:15])
            banned_section = f"""
STRICT HEADLINE DIVERSITY (DO NOT REPEAT):
Do NOT use or closely imitate any of these existing headlines:
{formatted_recent}
Every new headline must be 100% fresh, creative, and strictly specific to what happened in THIS clip.
"""

        clean_name = streamer_name.strip() or "Host"
        clean_upper = clean_name.upper()

        focus_section = ""
        if content_focus and content_focus.strip():
            focus_section = f"""
CONTENT FOCUS (this creator's usual subject matter):
- {content_focus.strip()}
- Prioritise moments that land within this theme, but only clip a moment if it genuinely stands out on its own.
"""

        speaker_map_section = speaker_directive.strip() or f'- Speaker 0: ~100% of talking time -> most likely "{clean_name}" (the main host)'
        speaker_rule = f"""SPEAKER ATTRIBUTION (MANDATORY — THIS IS THE MOST IMPORTANT RULE):
- This broadcast has {max(1, speaker_count)} distinct speaker(s). The monitored creator's display name is "{clean_name}".
- Each transcript line below is tagged with the diarized speaker it came from, e.g. "(Speaker 0):".
- Talk-time speaker map for this segment:
{speaker_map_section}
- ATTRIBUTE EVERY STATEMENT TO THE PERSON WHO ACTUALLY SAID IT. If a co-host or guest speaks, do NOT credit their words to "{clean_name}". Misattributing a guest's words to the host is the worst possible error.
- Resolve guest names from the conversation itself: when someone is addressed by name, or introduces themselves, use that name for that speaker.
- If a guest's name is never stated, refer to them as "a guest" or "the co-host" — NEVER as "{clean_name}".
- Only state that "{clean_name}" said or did something when {clean_name}'s speaker is the one who said it.
- Never write the generic word "streamer". Never invent a name, quote, or person that was not present.
- Put the name of whoever actually spoke the highlight line in the "spoken_by" field.
"""

        return f"""You are a top short-form content curator for TikTok, Reels and Shorts.
You are analysing a {duration_seconds:.0f}-second transcript from a live "talking" broadcast:
a casual talking stream, a co-hosted chat, a podcast-style conversation, or an IRL stream.
There is NO video game here. The value is in what the people SAY and how they say it.
{speaker_rule}{focus_section}
YOUR OBJECTIVE:
Find the top 1 to 3 distinct, non-overlapping moments that would stop someone scrolling. Look for:
- FUNNY moments: jokes, roasts, unexpected punchlines, chaotic banter, contagious laughter.
- INSIGHTFUL moments: a genuinely useful lesson, advice, an "aha" explanation, a strong opinion.
- EMOTIONAL / WHOLESOME moments: vulnerability, a heartfelt admission, a touching story, real chemistry.
- RELATABLE moments: truths the audience will feel seen by, arguments, hot takes, debate.
- SURPRISING moments: a wild story, a shocking reveal, a strong reaction.

WHAT MAKES A GREAT MOMENT:
- It stands on its own without extra context.
- It has a clear setup, a peak, and a natural resolution.
- The spoken words carry the moment; the emotion is real, not manufactured.

HEADLINE ON-SCREEN RULES (CRITICAL — READ CAREFULLY):
- Length: Write a catchy, story-rich headline that is **150 to 200 characters long** (about 22 to 34 words), in UPPERCASE, ending with 1-2 fitting emojis. Never write a short 4-8 word title.
- Full Context & Concept: Read the whole transcript for this moment, understand what is really happening, what was said, and why it matters. Give the viewer the full setup and tension in plain, natural words.
- Correct Person & Real Names: Name the person who actually drove the moment. Use "{clean_upper}" only when {clean_name} really spoke; if a guest or co-host spoke, use THEIR name (or "A GUEST" when unnamed). You may also name anyone mentioned in the clip (e.g. "{clean_upper} TOLD NGOZI THAT...", "NGOZI CALLED OUT {clean_upper} FOR...").
- Catchy & Conversational: Make people stop scrolling immediately. No robotic or big-grammar phrasing, no vague filler like "A MOMENT FROM LIVE" or the generic word "STREAMER". Never invent anything that was not said.
- Good examples (150-200 characters):
  * "{clean_upper} TOLD NGOZI TO HER FACE WHY HE WOULD NEVER TRUST HER AGAIN AFTER SHE HID THE WHOLE TRUTH FROM THE GROUP CHAT ALL WEEK 😭💀"
  * "NGOZI EXPOSED {clean_upper} ON LIVE FOR SOMETHING HE SAID BEHIND HER BACK AT THE PARTY LAST NIGHT AND CHAT COULD NOT BELIEVE IT 😳🔥"
  * "{clean_upper} GOT REAL WITH CHAT ABOUT WHY PEOPLE ALWAYS PULL AWAY RIGHT WHEN THINGS START GETTING SERIOUS IN LONG DISTANCE ❤️😭"

CAPTION RULES (this is the text a TikTok viewer reads — it must SELL the clip):
- Write 2 to 4 full sentences (roughly 180 to 420 characters). Never a single short line.
- Sentence 1: a scroll-stopping hook that names the exact situation in a curious, conversational way. Use the CORRECT speaker's name (the host or the guest who actually spoke); never the word "streamer".
- Middle sentence(s): give real CONTEXT — who said what, the setup, what is at stake, and why it is funny / shocking / relatable — so someone who never watched the stream instantly understands the moment. Keep each person's words with the person who said them.
- Final sentence: a light nudge that makes them want to press play (e.g. "Wait for the end 😭", "Who else can relate?", "Tell me I'm wrong.").
- Write in the natural everyday voice the audience speaks; light Pidgin or slang is fine when it fits the moment.
- Tease the moment — never spoil the exact punchline or the ending.
- No hashtags. No "Post 1:" prefixes. Plain text, at most 1-2 emojis, no line breaks.
{banned_section}{learning_block}
CRITICAL TIMING & STORY RESOLUTION RULES (MANDATORY):
- Every clip MUST start at a clean, natural setup stage (the start of the topic, question, or confrontation) and end at a clean, satisfying resolution stage (after the punchline, reaction, or payoff lands).
- Aim for 45 to 90 seconds so the full story lands. NEVER shorter than 30 seconds and NEVER longer than 120 seconds.
- NEVER start in the middle of a thought without context, and NEVER end in the middle of a sentence or reaction — always stop on a natural beat after the payoff.
- Always capture the full setup + the peak + the payoff / punchline / outcome.
- "start_second" and "end_second" must match the transcript timestamps.
- "duration_seconds" must equal end_second - start_second.
- Assign an entertainment score between 75.0 and 99.0.

JSON SCHEMA:
{{
  "highlights": [
    {{
      "hook_summary": "Catchy 4-7 word internal note",
      "headline": "THE TRUTH ABOUT LONG DISTANCE ❤️",
      "caption": "Ngozi just explained why so many people pull away right when things start getting real. What began as a joke about dating apps turned into a full lesson on self-worth that hit way too close to home. Wait for the part where the whole chat goes silent — who else needed to hear this today?",
      "spoken_by": "Ngozi",
      "start_second": 185.0,
      "end_second": 225.0,
      "duration_seconds": 40.0,
      "score": 92.0,
      "excitement_score": 90.0,
      "clarity_score": 93.0,
      "why_highlight": "Short explanation of why this moment stands out.",
      "evidence_quote": "Exact spoken words from the transcript",
      "safety_flags": []
    }}
  ],
  "speakers": [
    {{"speaker_id": 0, "name": "{clean_name}", "role": "host"}},
    {{"speaker_id": 1, "name": "Ngozi", "role": "guest"}}
  ]
}}

Transcript (each line tagged with its diarized speaker and exact second timestamps):
\"\"\"{transcript_text}\"\"\"

Respond with valid JSON only."""

    async def _call_llm(
        self,
        base_url: str,
        api_key: str,
        model_id: str,
        prompt: str,
        provider_name: str = "LLM"
    ) -> GroqScoringPayload:
        """Make an OpenAI-compatible /chat/completions call and parse JSON highlights + speakers."""
        if not api_key:
            return GroqScoringPayload()

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        body: Dict[str, Any] = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": "You are a professional viral video clipping AI. You always respond in valid JSON matching the schema."},
                {"role": "user", "content": prompt}
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": 2048
        }
        # Models like luna and o1 only support default temperature
        if "luna" not in model_id.lower() and "o1" not in model_id.lower():
            body["temperature"] = 0.2

        delay = 1.0
        for attempt in range(self.max_retries):
            try:
                async with httpx.AsyncClient(timeout=45.0) as client:
                    resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=body)
                    if resp.status_code == 200:
                        data = resp.json()
                        content = data["choices"][0]["message"]["content"]
                        # Clean potential markdown fences
                        clean_content = content.strip()
                        if clean_content.startswith("```"):
                            lines = clean_content.split("\n")
                            if lines[0].startswith("```"):
                                lines = lines[1:]
                            if lines and lines[-1].startswith("```"):
                                lines = lines[:-1]
                            clean_content = "\n".join(lines).strip()
                        payload = GroqScoringPayload.model_validate_json(clean_content)
                        logger.info(f"{provider_name} ({model_id}) extracted {len(payload.highlights)} highlights.")
                        # Stash the provider-reported token usage so cost accounting
                        # uses real numbers instead of an estimate.
                        raw_usage = data.get("usage") or {}
                        self.last_usage = {
                            "prompt_tokens": raw_usage.get("prompt_tokens"),
                            "completion_tokens": raw_usage.get("completion_tokens"),
                            "total_tokens": raw_usage.get("total_tokens"),
                            "model": model_id,
                            "provider": provider_name,
                        }
                        return payload
                    elif resp.status_code in [429, 500, 502, 503]:
                        logger.warning(f"{provider_name} returned status {resp.status_code}, retrying...")
                        await asyncio.sleep(delay)
                        delay *= 2
                    else:
                        logger.error(f"{provider_name} returned error status {resp.status_code}: {resp.text}")
                        resp.raise_for_status()
            except Exception as e:
                logger.warning(f"{provider_name} attempt {attempt+1}/{self.max_retries} failed: {e}")
                if attempt == self.max_retries - 1:
                    logger.error(f"All {provider_name} attempts failed: {e}")
                    raise
                await asyncio.sleep(delay)
                delay *= 2
        return GroqScoringPayload()

    async def score_transcript(
        self,
        transcript_text: str,
        duration_seconds: float,
        recent_headlines: Optional[List[str]] = None,
        streamer_name: str = "Host",
        content_focus: str = "",
        speaker_directive: str = "",
        speaker_count: int = 0,
        learning_block: str = ""
    ) -> List[HighlightCandidateScoring]:
        """
        Extract viral highlight moments.
        Uses 9router (openai/gpt-6-luna) as primary engine.
        Falls back to Groq (openai/gpt-oss-120b) if 9router is unconfigured or fails.
        The resolved diarized speaker map from the winning call is stashed on
        `self.last_speakers` so the caller can persist it.
        """
        self.last_speakers: List[SpeakerLabel] = []
        self.last_usage: Optional[Dict[str, Any]] = None
        if not transcript_text or not transcript_text.strip():
            logger.info("Empty transcript text provided. No highlights to extract.")
            return []

        prompt = self.build_prompt(
            transcript_text,
            duration_seconds,
            recent_headlines=recent_headlines,
            streamer_name=streamer_name,
            content_focus=content_focus,
            speaker_directive=speaker_directive,
            speaker_count=speaker_count,
            learning_block=learning_block,
        )

        # Query dynamic AI engine settings from system configuration
        router_enabled = True
        primary_provider = "9router"
        router_model = self.router_model_id
        groq_model = self.groq_model_id

        try:
            async with AsyncSessionLocal() as db:
                configs = (await db.execute(select(SystemConfig))).scalars().all()
                for c in configs:
                    if c.key == "router_enabled":
                        router_enabled = (c.value.lower() == "true")
                    elif c.key == "primary_provider":
                        primary_provider = c.value.lower()
                    elif c.key == "router_model_id" and c.value.strip():
                        router_model = c.value.strip()
                    elif c.key == "groq_model_id" and c.value.strip():
                        groq_model = c.value.strip()
        except Exception as e:
            logger.warning(f"Could not read dynamic system config: {e}")

        async def call_router() -> GroqScoringPayload:
            if not self.router_api_key or not router_enabled:
                return GroqScoringPayload()
            try:
                return await self._call_llm(
                    base_url=self.router_base_url,
                    api_key=self.router_api_key,
                    model_id=router_model,
                    prompt=prompt,
                    provider_name="9router"
                )
            except Exception as e:
                logger.warning(f"9router ({router_model}) failed: {e}")
                return GroqScoringPayload()

        async def call_groq() -> GroqScoringPayload:
            if not self.groq_api_key:
                return GroqScoringPayload()
            try:
                return await self._call_llm(
                    base_url=self.groq_base_url,
                    api_key=self.groq_api_key,
                    model_id=groq_model,
                    prompt=prompt,
                    provider_name="Groq/GPT-OSS"
                )
            except Exception as e:
                logger.error(f"Groq ({groq_model}) failed: {e}")
                return GroqScoringPayload()

        def _accept(payload: GroqScoringPayload) -> bool:
            if payload and payload.highlights:
                self.last_speakers = list(payload.speakers or [])
                return True
            return False

        if primary_provider == "groq" or not router_enabled:
            # Groq primary
            logger.info(f"Evaluating with Groq ({groq_model}) [9router enabled: {router_enabled}]")
            payload = await call_groq()
            if _accept(payload):
                return payload.highlights
            if router_enabled:
                logger.info(f"Falling back to 9router ({router_model})")
                payload = await call_router()
                if _accept(payload):
                    return payload.highlights
        else:
            # 9router primary
            logger.info(f"Evaluating with 9router ({router_model})")
            payload = await call_router()
            if _accept(payload):
                return payload.highlights
            logger.info(f"Falling back to Groq ({groq_model})")
            payload = await call_groq()
            if _accept(payload):
                return payload.highlights

        # Do not fabricate highlights for production footage when no scorer is available.
        if not self.router_api_key and not self.groq_api_key:
            logger.warning("No LLM API keys configured. TikTok transcript fallback may still produce a clip.")
        return []

    def _generate_mock_highlights(self, duration_seconds: float) -> List[HighlightCandidateScoring]:
        """Realistic mock candidates matching the JSON schema."""
        return [
            HighlightCandidateScoring(
                hook_summary="Hard truth about relationships",
                headline="NOBODY LISTENS IN RELATIONSHIPS 😭💔",
                caption="Honestly this is the reason most relationships fall apart.",
                start_second=20.0,
                end_second=48.0,
                duration_seconds=28.0,
                score=94.5,
                excitement_score=90.0,
                clarity_score=95.0,
                why_highlight="A blunt, instantly relatable truth about why couples stop connecting.",
                evidence_quote="Honestly the biggest mistake people make in relationships is they stop listening to each other.",
                safety_flags=[],
                visual_score=None,
                visual_description=None
            ),
            HighlightCandidateScoring(
                hook_summary="Wild long distance story",
                headline="THE TRUTH ABOUT LONG DISTANCE ❤️",
                caption="She really flew all that way just to say sorry, that is love.",
                start_second=25.0,
                end_second=55.0,
                duration_seconds=30.0,
                score=86.0,
                excitement_score=84.0,
                clarity_score=90.0,
                why_highlight="A heartfelt long-distance story that lands with a satisfying payoff.",
                evidence_quote="Wait, so you're telling me you flew all the way there just to say sorry? That's actually so sweet.",
                safety_flags=[],
                visual_score=None,
                visual_description=None
            )
        ]

    def deduplicate_candidates(self, candidates: List[HighlightCandidateScoring]) -> List[HighlightCandidateScoring]:
        """
        Filter out overlapping candidates to prevent duplicate clips.
        If two candidates overlap by > 50% in time, keep the one with the higher score.
        """
        sorted_cands = sorted(candidates, key=lambda c: c.score, reverse=True)
        accepted: List[HighlightCandidateScoring] = []

        for cand in sorted_cands:
            overlap = False
            for existing in accepted:
                # Calculate time overlap
                start_max = max(cand.start_second, existing.start_second)
                end_min = min(cand.end_second, existing.end_second)
                intersection = max(0.0, end_min - start_max)

                min_dur = min(cand.duration_seconds, existing.duration_seconds)
                if min_dur > 0 and (intersection / min_dur) > 0.4:
                    overlap = True
                    break

            if not overlap:
                accepted.append(cand)

        return accepted

    async def process_segment_candidates(self, segment_id: int) -> List[Candidate]:
        """Extract and persist highlight candidates for a segment."""
        async with AsyncSessionLocal() as db:
            # Fetch segment and streamer display name / content focus
            stmt = (
                select(Segment, Streamer.display_name, Streamer.content_focus, Streamer.platform)
                .join(StreamSession, Segment.session_id == StreamSession.id)
                .join(Streamer, StreamSession.streamer_id == Streamer.id)
                .where(Segment.id == segment_id)
            )
            res = (await db.execute(stmt)).first()
            if not res:
                seg_stmt = select(Segment).where(Segment.id == segment_id)
                segment = (await db.execute(seg_stmt)).scalar_one_or_none()
                if not segment:
                    return []
                streamer_name = "Host"
                content_focus = ""
                streamer_platform = ""
            else:
                segment, streamer_display_name, streamer_focus, streamer_platform = res
                streamer_name = (streamer_display_name or "Host").strip()
                content_focus = (streamer_focus or "").strip()

            # Fetch transcript
            trans_stmt = select(Transcript).where(Transcript.segment_id == segment_id)
            transcript = (await db.execute(trans_stmt)).scalar_one_or_none()
            if not transcript or not transcript.text:
                return []

            # Format timestamped utterances from Deepgram Nova-3 with exact second offsets
            scoring_text = transcript.text
            raw_utterances = transcript.sound_events_json if isinstance(transcript.sound_events_json, list) else []
            if raw_utterances:
                dialogue_lines = []
                for item in raw_utterances:
                    if isinstance(item, dict) and "start" in item and "text" in item and item["text"]:
                        s = float(item["start"])
                        e = float(item.get("end", item["start"]))
                        s_m, s_s = divmod(int(s), 60)
                        e_m, e_s = divmod(int(e), 60)
                        spk = item.get("speaker", 0)
                        dialogue_lines.append(f"[{s:05.1f}s ({s_m:02d}:{s_s:02d}) - {e:05.1f}s ({e_m:02d}:{e_s:02d})] (Speaker {spk}): {item['text']}")
                if dialogue_lines:
                    scoring_text = "\n".join(dialogue_lines)

            # Speaker attribution: talk-time heuristic to guess the host, and let
            # the scoring LLM resolve names from the conversation in the same call.
            speaker_stats = speaker_talk_stats(raw_utterances)
            speaker_directive = build_speaker_directive(raw_utterances, streamer_name)
            # Global learned headline style (few-shot examples + distilled guide).
            learning_block = await headline_learning.build_learning_block(db)

            # Fetch recent headlines to actively prevent duplicate or repetitive titles across clips
            recent_cands = (await db.execute(select(Candidate.hook_summary).order_by(Candidate.id.desc()).limit(15))).scalars().all()
            recent_clips = (await db.execute(select(Clip.title).order_by(Clip.id.desc()).limit(15))).scalars().all()
            all_recent = list(set([h for h in (recent_cands + recent_clips) if h]))

            raw_highlights = await self.score_transcript(
                scoring_text,
                segment.duration_seconds,
                recent_headlines=all_recent,
                streamer_name=streamer_name,
                content_focus=content_focus,
                speaker_directive=speaker_directive,
                speaker_count=len(speaker_stats),
                learning_block=learning_block,
            )
            deduped = self.deduplicate_candidates(raw_highlights)

            # Persist the resolved speaker map so attribution stays reusable.
            if speaker_stats:
                transcript.speaker_labels_json = resolve_speaker_labels(
                    speaker_stats, getattr(self, "last_speakers", []), streamer_name
                )

            # Strict Virality Gate: only moments meeting or exceeding the viral threshold are saved
            viral_highlights = [h for h in deduped if h.score >= settings.VIRAL_SCORE_THRESHOLD]
            automatic_fallback = False
            if not viral_highlights and streamer_platform == PlatformType.TIKTOK.value:
                if deduped:
                    viral_highlights = [deduped[0]]
                else:
                    fallback = build_tiktok_fallback_highlight(
                        transcript_text=transcript.text,
                        utterances=raw_utterances,
                        segment_duration=float(segment.duration_seconds),
                        streamer_name=streamer_name,
                    )
                    viral_highlights = [fallback] if fallback else []
                automatic_fallback = bool(viral_highlights)

            # Keep TikTok source footage until its automatic fallback has rendered.
            if automatic_fallback:
                logger.info(
                    f"Segment {segment.id} queued one transcript-backed TikTok fallback clip."
                )
            elif not viral_highlights:
                logger.info(f"Segment {segment.id} has 0 viral highlights (score >= {settings.VIRAL_SCORE_THRESHOLD}). Purging raw video to save scratch disk.")
                raw_p = Path(segment.file_path)
                if raw_p.exists():
                    try:
                        raw_p.unlink()
                    except Exception:
                        pass
                segment.disk_bytes = 0

            clean_name = streamer_name
            clean_upper = streamer_name.upper()

            db_candidates = []
            for h in viral_highlights:
                # Ground-truth alignment: anchor timestamps to actual Deepgram utterance and expand to viral 35-50s window
                precise_start, precise_end = find_utterance_bounds(
                    utterances=raw_utterances,
                    evidence_quote=h.evidence_quote,
                    fallback_start=float(h.start_second),
                    fallback_end=float(h.end_second),
                    segment_duration=float(segment.duration_seconds)
                )

                precise_duration = round(precise_end - precise_start, 1)

                # Ensure the host name is used instead of a generic "STREAMER"
                hl = (h.headline or h.hook_summary or clean_upper).strip()
                hl = re.sub(r'\bSTREAMER\b', clean_upper, hl, flags=re.IGNORECASE)
                hl = re.sub(r'\bStreamer\b', clean_name, hl)
                hl = re.sub(r'\bstreamer\b', clean_name, hl)

                cap = (h.caption or h.why_highlight or "").strip()
                cap = re.sub(r'\bSTREAMER\b', clean_upper, cap, flags=re.IGNORECASE)
                cap = re.sub(r'\bStreamer\b', clean_name, cap)
                cap = re.sub(r'\bstreamer\b', clean_name, cap)

                why_hl = (h.why_highlight or "").strip()
                why_hl = re.sub(r'\bSTREAMER\b', clean_upper, why_hl, flags=re.IGNORECASE)
                why_hl = re.sub(r'\bStreamer\b', clean_name, why_hl)
                why_hl = re.sub(r'\bstreamer\b', clean_name, why_hl)

                # Dedupe key based on segment and time window
                time_key = f"{segment.id}_{int(precise_start)}_{int(precise_end)}"
                dedupe_hash = hashlib.sha256(time_key.encode()).hexdigest()[:16]

                cand = Candidate(
                    segment_id=segment.id,
                    start_second=precise_start,
                    end_second=precise_end,
                    duration_seconds=precise_duration,
                    score=h.score,
                    excitement_score=h.excitement_score,
                    clarity_score=h.clarity_score,
                    hook_summary=hl,
                    why_highlight=why_hl,
                    evidence_quote=h.evidence_quote,
                    safety_flags={
                        "flags": h.safety_flags if isinstance(h.safety_flags, list) else [],
                        "headline": hl,
                        "caption": cap,
                        "spoken_by": (h.spoken_by or "").strip() or None,
                        "automatic_fallback": automatic_fallback,
                    },
                    visual_score=h.visual_score if self.vision_enabled else None,
                    visual_description=h.visual_description if self.vision_enabled else None,
                    status=(
                        CandidateStatus.SHORTLISTED.value
                        if automatic_fallback
                        else CandidateStatus.DETECTED.value
                    ),
                    dedupe_key=dedupe_hash
                )
                db.add(cand)
                db_candidates.append(cand)

            segment.status = SegmentStatus.SCORED.value

            # Log tokens metric — use the provider's real usage when available and
            # fall back to a rough estimate only if the response omitted counts.
            usage = getattr(self, "last_usage", None) or {}
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            if prompt_tokens is None:
                prompt_tokens = len(transcript.text.split()) * 2
            if completion_tokens is None:
                completion_tokens = 350
            usage_meta = {
                "segment_id": segment.id,
                "model": usage.get("model") or self.model_id,
                "provider": usage.get("provider") or "estimate",
            }
            db.add(UsageRecord(
                metric_type=MetricType.GROQ_PROMPT_TOKENS.value,
                count_or_value=float(prompt_tokens),
                metadata_json=usage_meta,
            ))
            db.add(UsageRecord(
                metric_type=MetricType.GROQ_COMPLETION_TOKENS.value,
                count_or_value=float(completion_tokens),
                metadata_json=usage_meta,
            ))

            await db.commit()
            return db_candidates


candidate_worker = GroqCandidateWorker()
