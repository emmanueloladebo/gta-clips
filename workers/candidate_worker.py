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
from packages.shared.schemas import HighlightCandidateScoring, GroqScoringPayload

logger = logging.getLogger(__name__)


def find_utterance_bounds(
    utterances: List[Dict[str, Any]],
    evidence_quote: str,
    fallback_start: float,
    fallback_end: float,
    segment_duration: float
) -> Tuple[float, float]:
    """
    Locates the spoken quote in Deepgram utterances to anchor ground-truth timestamps.
    Respects the full natural story duration provided by the AI, ensuring the resolution
    is never prematurely truncated before the payoff or punchline.
    """
    s = max(0.0, fallback_start)
    e = min(segment_duration, fallback_end)

    if not utterances or not evidence_quote:
        if (e - s) < 30.0 and segment_duration >= 30.0:
            e = min(segment_duration, s + 35.0)
        return round(s, 1), round(e, 1)

    quote_clean = evidence_quote.lower().strip()
    quote_words = [w for w in quote_clean.split() if len(w) > 3]

    best_match_start = None
    best_match_end = None
    max_overlap = 0

    for u in utterances:
        u_text = str(u.get("text", "")).lower()
        overlap = sum(1 for w in quote_words if w in u_text)
        if overlap > max_overlap:
            max_overlap = overlap
            best_match_start = float(u.get("start", fallback_start))
            best_match_end = float(u.get("end", fallback_end))

    if best_match_start is not None and max_overlap >= 1:
        # Include buildup: start slightly before the action/quote
        s = max(0.0, min(fallback_start, best_match_start - 10.0))
        # Complete story resolution: NEVER cut off before fallback_end or at least 15s after quote
        e = min(segment_duration, max(fallback_end, best_match_end + 15.0))
    else:
        s = max(0.0, fallback_start)
        e = min(segment_duration, fallback_end)

    # If duration is too short (< 30s), expand naturally
    if (e - s) < 30.0 and segment_duration >= 30.0:
        pad = 30.0 - (e - s)
        s = max(0.0, s - pad * 0.4)
        e = min(segment_duration, e + pad * 0.6)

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

    clean_name = streamer_name.strip() or "the hosts"
    headline = f"A MOMENT FROM {clean_name.upper()}'S LIVE"
    caption_quote = quote if len(quote) <= 180 else f"{quote[:177].rstrip()}..."
    return HighlightCandidateScoring(
        hook_summary="Automatically selected spoken moment",
        headline=headline,
        caption=f'"{caption_quote}"',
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
        content_focus: str = ""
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

        return f"""You are a top short-form content curator for TikTok, Reels and Shorts.
You are analysing a {duration_seconds:.0f}-second transcript from a live "talking" broadcast:
a casual talking stream, a co-hosted chat, a podcast-style conversation, or an IRL stream.
There is NO video game here. The value is in what the people SAY and how they say it.

SPEAKER NAME RULE (MANDATORY):
- The main host's display name is "{clean_name}".
- NEVER write the generic word "streamer" in a headline or caption.
- When you need a name, use "{clean_name}" (or "{clean_upper}") exactly as given.
{focus_section}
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

HEADLINE ON-SCREEN RULES:
- A punchy, curiosity-inducing hook of 4 to 9 words in UPPERCASE, with 1-2 fitting emojis at the end.
- It must accurately describe the exact moment in the clip. Never invent anything that was not said.
- NEVER use the word "STREAMER" or vague filler titles.
- Good examples:
  * "NOBODY LISTENS IN RELATIONSHIPS 😭💔"
  * "THIS IS WHY SHE LEFT HIM 💀"
  * "THE TRUTH ABOUT LONG DISTANCE ❤️"
  * "{clean_upper} TELLS THE WILDEST STORY 😭"
  * "STOP CHASING PEOPLE WHO DON'T CHOOSE YOU"
  * "SHE SAID WHAT?! 😳"

CAPTION RULES:
- Write one short, natural, everyday-language caption (one sentence) that fits a TikTok post.
- No hashtags. No "Post 1:" prefixes. Just the line.
{banned_section}
CRITICAL TIMING & STORY RESOLUTION RULES (MANDATORY):
- A clip must cover the entire moment until it naturally concludes.
- Typically 25 to 75 seconds (up to 90 seconds if the full story needs it).
- NEVER end in the middle of a sentence, a thought, or a reaction.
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
      "caption": "{clean_name} really said what everyone was thinking there.",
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
  ]
}}

Transcript (with exact second timestamps):
\"\"\"{transcript_text}\"\"\"

Respond with valid JSON only."""

    async def _call_llm(
        self,
        base_url: str,
        api_key: str,
        model_id: str,
        prompt: str,
        provider_name: str = "LLM"
    ) -> List[HighlightCandidateScoring]:
        """Make an OpenAI-compatible /chat/completions call and parse JSON highlights."""
        if not api_key:
            return []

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
                        return payload.highlights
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
        return []

    async def score_transcript(
        self,
        transcript_text: str,
        duration_seconds: float,
        recent_headlines: Optional[List[str]] = None,
        streamer_name: str = "Host",
        content_focus: str = ""
    ) -> List[HighlightCandidateScoring]:
        """
        Extract viral highlight moments.
        Uses 9router (openai/gpt-6-luna) as primary engine.
        Falls back to Groq (openai/gpt-oss-120b) if 9router is unconfigured or fails.
        """
        if not transcript_text or not transcript_text.strip():
            logger.info("Empty transcript text provided. No highlights to extract.")
            return []

        prompt = self.build_prompt(
            transcript_text,
            duration_seconds,
            recent_headlines=recent_headlines,
            streamer_name=streamer_name,
            content_focus=content_focus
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

        async def call_router():
            if not self.router_api_key or not router_enabled:
                return []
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
                return []

        async def call_groq():
            if not self.groq_api_key:
                return []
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
                return []

        if primary_provider == "groq" or not router_enabled:
            # Groq primary
            logger.info(f"Evaluating with Groq ({groq_model}) [9router enabled: {router_enabled}]")
            highlights = await call_groq()
            if highlights:
                return highlights
            if router_enabled:
                logger.info(f"Falling back to 9router ({router_model})")
                highlights = await call_router()
                if highlights:
                    return highlights
        else:
            # 9router primary
            logger.info(f"Evaluating with 9router ({router_model})")
            highlights = await call_router()
            if highlights:
                return highlights
            logger.info(f"Falling back to Groq ({groq_model})")
            highlights = await call_groq()
            if highlights:
                return highlights

        # Do not fabricate highlights for production footage when no scorer is available.
        if not self.router_api_key and not self.groq_api_key:
            logger.warning("No LLM API keys configured. TikTok transcript fallback may still produce a clip.")
            return []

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

            # Fetch recent headlines to actively prevent duplicate or repetitive titles across clips
            recent_cands = (await db.execute(select(Candidate.hook_summary).order_by(Candidate.id.desc()).limit(15))).scalars().all()
            recent_clips = (await db.execute(select(Clip.title).order_by(Clip.id.desc()).limit(15))).scalars().all()
            all_recent = list(set([h for h in (recent_cands + recent_clips) if h]))

            raw_highlights = await self.score_transcript(
                scoring_text,
                segment.duration_seconds,
                recent_headlines=all_recent,
                streamer_name=streamer_name,
                content_focus=content_focus
            )
            deduped = self.deduplicate_candidates(raw_highlights)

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

            # Log tokens metric
            db.add(UsageRecord(
                metric_type=MetricType.GROQ_PROMPT_TOKENS.value,
                count_or_value=float(len(transcript.text.split()) * 2),
                metadata_json={"segment_id": segment.id, "model": self.model_id}
            ))
            db.add(UsageRecord(
                metric_type=MetricType.GROQ_COMPLETION_TOKENS.value,
                count_or_value=350.0,
                metadata_json={"segment_id": segment.id, "model": self.model_id}
            ))

            await db.commit()
            return db_candidates


candidate_worker = GroqCandidateWorker()
