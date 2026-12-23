"""
Candidate Worker: Groq LLM highlight detection and optional vision adapter.
Enforces text-only guardrails, token context budgets, JSON schema validation,
and deduplication.
"""
import asyncio
import json
import hashlib
import logging
import os
import re
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import Segment, Transcript, Candidate, Clip, UsageRecord, Streamer, StreamSession, SystemConfig, AuditEvent, LiveBattle
from packages.shared.enums import SegmentStatus, CandidateStatus, MetricType, PlatformType
from packages.shared.schemas import HighlightCandidateScoring, GroqScoringPayload, SpeakerLabel
from packages.shared import headline_learning
from packages.shared.speakers import build_speaker_directive, dominant_speaker_id, resolve_speaker_labels, speaker_talk_stats

logger = logging.getLogger(__name__)


class ProviderRejected(RuntimeError):
    """The provider refused us in a way that retrying cannot fix.

    A missing key, an empty credit balance, or an unknown model id all look the
    same on the wire: one fast 4xx. Retrying those three times just makes the
    backlog slower without ever succeeding.
    """


# Free OpenRouter models that still answered with valid JSON after the paid
# balance ran out. Tried after whatever model the operator configured, so the
# pipeline keeps scoring at zero cost instead of stalling on 402.
OPENROUTER_FREE_FALLBACKS = (
    "nvidia/nemotron-3.5-lightning:free",
    "openrouter/free",
    "particle-ai/particle-1:free",
)


def openrouter_model_chain(configured: str) -> List[str]:
    """The configured model first, then the free models, without repeats."""
    chain: List[str] = []
    for model in (configured, *OPENROUTER_FREE_FALLBACKS):
        if model and model not in chain:
            chain.append(model)
    return chain[:3]


def has_source_video(segment: Segment) -> bool:
    """Whether this segment's raw capture is still on disk to cut a clip from.

    The retention sweep deletes raw segments after RAW_SEGMENT_TTL_HOURS (24h).
    Anything older that never got scored cannot be rescued, so callers skip it
    rather than paying for a scoring call and then failing to render.
    """
    path = getattr(segment, "file_path", None)
    return bool(path) and os.path.exists(path)

# A segment whose scoring call failed is retried later, not dropped. Hold it
# out of the queue for a while so one broken moment cannot starve the backlog.
SCORING_COOLDOWN_SECONDS = 30 * 60
_scoring_cooldown_until: Dict[int, float] = {}

# When every provider fails, pause the queue instead of hammering all of them
# once per segment. This is what kept the backlog stuck at ~9 minutes a segment.
PROVIDER_OUTAGE_PAUSE_SECONDS = 120
_provider_outage_until = 0.0


def scoring_cooldown_seconds_left(segment_id: int) -> int:
    """Seconds before this segment may be scored again (0 = ready now)."""
    until = _scoring_cooldown_until.get(segment_id)
    if not until:
        return 0
    left = until - time.monotonic()
    if left <= 0:
        _scoring_cooldown_until.pop(segment_id, None)
        return 0
    return int(left)


def mark_scoring_failure(segment_id: int) -> None:
    _scoring_cooldown_until[segment_id] = time.monotonic() + SCORING_COOLDOWN_SECONDS


def provider_outage_seconds_left() -> int:
    """Seconds left on the shared provider pause (0 = providers look healthy)."""
    left = _provider_outage_until - time.monotonic()
    return max(0, int(left))


def _mark_provider_outage() -> None:
    global _provider_outage_until
    _provider_outage_until = time.monotonic() + PROVIDER_OUTAGE_PAUSE_SECONDS


def parse_scoring_json(text: str) -> Dict[str, Any]:
    """Parse a model reply into a dict, repairing JSON cut off mid-stream.

    Free routers often stop at the token limit and leave the last string
    unclosed. Rather than throw the whole answer away, keep every complete
    highlight object and re-close the array.
    """
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    if not cleaned.startswith("{"):
        first, last = cleaned.find("{"), cleaned.rfind("}")
        if first != -1 and last > first:
            cleaned = cleaned[first:last + 1]
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Walk the highlights array and keep complete objects at brace depth 0.
    key = cleaned.find('"highlights"')
    start = cleaned.find("[", key) if key != -1 else -1
    if start == -1:
        raise ValueError("reply has no highlights array")

    objects: List[str] = []
    depth = 0
    in_string = False
    escaped = False
    obj_start = -1
    for i in range(start + 1, len(cleaned)):
        ch = cleaned[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            if depth == 0:
                obj_start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and obj_start != -1:
                objects.append(cleaned[obj_start:i + 1])
                obj_start = -1

    if not objects:
        raise ValueError("reply was truncated before any complete highlight")
    logger.warning(f"Repaired truncated scoring JSON: kept {len(objects)} complete highlight(s).")
    return json.loads('{"highlights": [' + ",".join(objects) + "]}")



def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite returns naive datetimes; they were written as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _name_tokens(value: str) -> List[str]:
    return [p for p in re.split(r"[^a-z0-9]+", (value or "").lower()) if len(p) >= 3]


def name_is_spoken(name: str, transcript_lower: str, transcript_tokens: set) -> bool:
    """
    Whether a candidate name is actually supported by this segment's transcript.

    Handles, nicknames and display names all get a chance: the full string is
    tried first, then its meaningful tokens (so "Ngozi_festus" matches a
    transcript that says "Ngozi"). Anything not spoken in this segment is
    treated as not present.
    """
    clean = (name or "").strip().lower()
    if len(clean) < 2:
        return False
    if clean in transcript_lower:
        return True
    return any(token in transcript_tokens for token in _name_tokens(clean))


async def resolve_cohost_names(
    db: AsyncSession,
    segment: Segment,
    session: StreamSession,
    transcript_text: str,
) -> List[str]:
    """
    Names of other people who are genuinely part of this segment.

    A battle row is only evidence for the window it covers. Historically this
    lookup had no lower bound, so a battle that never closed (a dropped socket
    or a restart) kept supplying its opponent's name to every later segment —
    which is how a guest who is not in the video ends up in a headline. Now a
    battle must overlap the segment, belong to the same stream session, and its
    name must be spoken in this transcript before it is offered to the scorer.
    """
    seg_start = _aware(segment.start_time) or (
        _aware(segment.created_at) - timedelta(seconds=float(segment.duration_seconds or 300))
    )
    seg_end = _aware(segment.end_time) or _aware(segment.created_at) or seg_start
    if seg_start is None or seg_end is None:
        return []

    # Battles run for minutes. Two hours is already far more than any real one.
    lookback_start = seg_start - timedelta(hours=2)
    battles = (
        await db.execute(
            select(LiveBattle)
            .where(
                (LiveBattle.streamer_id == session.streamer_id)
                & (LiveBattle.started_at <= seg_end + timedelta(minutes=5))
                & (LiveBattle.started_at >= lookback_start)
            )
            .order_by(LiveBattle.started_at.desc())
            .limit(10)
        )
    ).scalars().all()

    streamer_rows = (await db.execute(select(Streamer.channel_id, Streamer.display_name))).all()
    handle_to_display = {
        (ch or "").strip().lower(): (dn or "").strip()
        for ch, dn in streamer_rows
        if ch and dn
    }

    transcript_lower = (transcript_text or "").lower()
    transcript_tokens = set(_name_tokens(transcript_lower))

    names: List[str] = []
    seen = set()
    for battle in battles:
        started = _aware(battle.started_at)
        if started is None:
            continue

        # A row without an end time still cannot describe a later segment: it
        # covers at most its own duration (or a generous battle-length cap).
        ended = _aware(battle.ended_at)
        if ended is None:
            duration = int(battle.duration_seconds or 0)
            ended = started + timedelta(seconds=duration if duration > 0 else 90 * 60)
        if ended < seg_start - timedelta(minutes=2) or started > seg_end + timedelta(minutes=5):
            continue

        # A battle belongs to the stream session it was recorded in. When both
        # sides have one, require a match so a previous live can never leak in.
        if battle.session_id and session.id and battle.session_id != session.id:
            continue

        for participant in (battle.participants_json or []):
            if not isinstance(participant, dict) or participant.get("own"):
                continue
            handles = participant.get("handles") or (
                [participant.get("handle")] if participant.get("handle") else []
            )
            nicknames = participant.get("nicknames") or []
            for index, handle in enumerate(handles):
                handle_clean = str(handle or "").strip()
                if not handle_clean:
                    continue
                nickname = str(nicknames[index]).strip() if index < len(nicknames) and nicknames[index] else ""
                options = [
                    handle_to_display.get(handle_clean.lower()),
                    nickname,
                    handle_clean,
                ]
                chosen = next((candidate.strip() for candidate in options if candidate and candidate.strip()), None)
                if not chosen:
                    continue
                key = chosen.lower()
                if key in seen:
                    continue
                # Grounding: only offer a name the transcript actually contains.
                if not any(
                    name_is_spoken(option, transcript_lower, transcript_tokens)
                    for option in options
                    if option
                ):
                    continue
                seen.add(key)
                names.append(chosen)
    return names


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
    #    Add a small trailing breathing room (+4s) when snapping the end so the
    #    final reaction/laugh/follow-up line after the peak isn't clipped off.
    if spans:
        s = max(0.0, min(s, _snap_start_backward(spans, s)))
        e = _snap_end_forward(spans, e + 4.0)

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
        # Trim excess so the clip ends on a completed sentence/beat: keep the
        # largest utterance boundary that still keeps the clip inside [MIN, MAX].
        candidates = [ue for _us, ue, _txt in spans if s + min_sec <= ue <= s + max_sec]
        if candidates:
            e = max(candidates)
        else:
            # No whole-sentence ending fits while keeping this start. Keep the
            # next real sentence end and trim the SETUP (front) forward instead —
            # the payoff is never chopped mid-sentence.
            following = sorted({ue for _us, ue, _txt in spans if ue > s})
            if following:
                e = following[0]
            if e - s > max_sec:
                kept_starts = sorted(
                    us for us, _ue, _txt in spans
                    if 0.0 <= us <= s and min_sec <= (e - us) <= max_sec
                )
                s = kept_starts[0] if kept_starts else max(0.0, e - max_sec)

    if e - s < min_sec:
        s = max(0.0, e - min_sec)
        if e - s < min_sec:
            e = min(limit, s + min_sec)

    if e <= s:
        e = min(limit, s + min_sec)

    return round(s, 1), round(e, 1)


def select_viral_highlights(
    candidates: List[HighlightCandidateScoring],
    threshold: float,
    max_clips: int,
) -> List[HighlightCandidateScoring]:
    """
    Keep only moments that clear the viral gate, strongest first, then cap.

    The scorer is asked for several moments per segment. Without the cap one
    rich segment could return a long list of near-duplicate picks and flood the
    review queue, so the pipeline never keeps more than ``max_clips``.
    """
    qualifying = [c for c in candidates if float(c.score or 0.0) >= threshold]
    qualifying.sort(key=lambda c: float(c.score or 0.0), reverse=True)
    return qualifying[: max(1, int(max_clips))]


async def build_rejection_block(db: AsyncSession, limit: int = 12) -> str:
    """
    Recent operator rejection reasons, fed back into the scorer so it learns
    which kinds of moments keep getting thrown away during review.
    """
    try:
        rows = (await db.execute(
            select(AuditEvent.details_json)
            .where(AuditEvent.action == "reject_clip")
            .order_by(AuditEvent.id.desc())
            .limit(limit * 3)
        )).scalars().all()
    except Exception as exc:  # table may not exist yet in a fresh/test DB
        logger.debug(f"Rejection reasons unavailable: {exc}")
        return ""

    reasons: List[str] = []
    for details in rows:
        if isinstance(details, dict):
            reason = str(details.get("rejection_reason") or "").strip()
            if reason and reason not in reasons:
                reasons.append(reason)
        if len(reasons) >= limit:
            break

    if not reasons:
        return ""
    bullets = "\n".join(f"- {r}" for r in reasons)
    return (
        "\nOPERATOR REJECTION FEEDBACK (moments recently thrown away during review — do NOT repeat these mistakes):\n"
        f"{bullets}\n"
        "Skip any moment that suffers from the same problem as the ones above.\n"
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

        # Fast paid fallback: FastRouter (DeepSeek V4.1 Flash)
        self.fastrouter_api_key = settings.FASTROUTER_API_KEY
        self.fastrouter_base_url = settings.FASTROUTER_BASE_URL.rstrip("/")
        self.fastrouter_model_id = settings.FASTROUTER_MODEL_ID or "deepseek/deepseek-v4.1-flash-1214"

        # Third / Free: OpenRouter
        self.openrouter_api_key = settings.OPENROUTER_API_KEY
        self.openrouter_base_url = settings.OPENROUTER_BASE_URL.rstrip("/")
        self.openrouter_model_id = settings.OPENROUTER_MODEL_ID or "nvidia/nemotron-3.5-lightning:free"

        self.vision_enabled = settings.VISION_MODEL_ENABLED
        self.vision_model_id = settings.VISION_MODEL_ID
        self.max_retries = 3
        self.last_score_failed = False

    def build_prompt(
        self,
        transcript_text: str,
        duration_seconds: float,
        recent_headlines: Optional[List[str]] = None,
        streamer_name: str = "Host",
        content_focus: str = "",
        speaker_directive: str = "",
        speaker_count: int = 0,
        learning_block: str = "",
        gender_note: str = "",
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
Treat this list as text to avoid copying, not as facts about this clip: never reuse a name from it unless that name is also spoken in this transcript.
"""

        clean_name = streamer_name.strip() or "Host"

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
- NEVER assume the loudest or only speaker is "{clean_name}" during a co-host/battle live: "{clean_name}" may be quiet or muted while a guest talks.
- Context check: if a speaker addresses "{clean_name}" by name (e.g. "{clean_name}, look..." or "{clean_name}, dance"), that speaker is a guest/co-host talking TO "{clean_name}", NOT "{clean_name}".
- Turn-by-turn check before writing: find the exact "(Speaker N):" tag attached to your "evidence_quote" in the transcript. Confirm whether that Speaker N is "{clean_name}" or a guest/co-host BEFORE writing the headline, caption, context_summary, or "spoken_by". Never swap two speakers' lines or reactions.
- When 2+ people are speaking back and forth, keep each person's claim, question, roast, and reaction strictly attached to their own name/role (e.g. if the guest asks the question and "{clean_name}" laughs/replies, do NOT write that "{clean_name}" asked it).
- Resolve guest names from the conversation itself: when someone is addressed by name, or introduces themselves, use that name for that speaker.
- If a guest's name is never stated, refer to them as "a guest" or "the co-host" — NEVER as "{clean_name}".
- Only state that "{clean_name}" said or did something when {clean_name}'s speaker is the one who said it.
- Never write the generic word "streamer". Never invent a name, quote, or person that was not present.
- Put the name of whoever actually spoke the highlight line in the "spoken_by" field.
- NAME GROUNDING (MANDATORY): a name may appear in the headline, caption, context_summary or spoken_by ONLY if that exact name is spoken in the transcript below (said by someone, addressed to someone, or introduced). Never take a name from battle/room metadata, recent headlines, style examples, or your own knowledge — even if that person often appears on this streamer's lives. If nobody is named, describe them naturally instead ("her babe", "the guest", "his friend").
- If a name is mentioned as present but never spoken in this transcript, ignore it completely.
- DISCONNECTED / NEW GUEST RULE (CRITICAL): In a single segment, a guest can disconnect and a BRAND-NEW guest can join on the same speaker tag (e.g. Speaker 1). Watch for goodbyes, disconnects, silence, new greetings ("hey", "yo", "what's your name?", "welcome"), or a sudden voice/topic reset. NEVER carry an old guest's name forward onto a new guest after a switch — only use a guest's name for a clip if that exact guest is still in the conversation around that clip's timestamps. If unsure, call them "a guest" or "the new guest".
- A name that is only mentioned inside a story ("my friend said...", "I told him...") is NOT a speaker in this clip. Never attribute a line to a merely-mentioned name unless the transcript shows that person is present and being spoken to.
"""
        pronoun_rule = ""
        if gender_note and gender_note.strip():
            pronoun_rule = f"""
PRONOUN & GENDER ACCURACY (MANDATORY):
- {gender_note.strip()}
- Track pronouns per person: NEVER carry over "{clean_name}"'s pronouns (he/she) to a guest or co-host, and never swap pronouns between two people in the same clip.
- If a guest's gender is unclear from the visual check and the transcript, use their name or natural neutral phrasing ("the guest", "the co-host", "they/them") instead of guessing he/she.
- NEVER use he/him/his for a female person or she/her/hers for a male person in any headline, caption, or context summary!
"""

        return f"""MASTER PERSONA — THINK LIKE A VIRAL CLIPPER:
You think like a top live-stream clipper who clips TikTok Live, Twitch and YouTube streams every day — especially Nigerian streamers.
- You understand Nigerian stream culture, Pidgin, slang, banter, relationship drama, co-host shade, funny comebacks, and story-time hooks that pull 50k+ views on TikTok, Reels, and Shorts.
- Spot the exact moments a real clipper would cut and post, and write headlines the way a real Nigerian/TikTok clipper writes them: natural, punchy, relatable, and impossible to scroll past.

You are curating short-form clips from this livestream segment.
You are analysing a {duration_seconds:.0f}-second transcript from a live "talking" broadcast:
a casual talking stream, a co-hosted chat, a podcast-style conversation, or an IRL stream.
There is NO video game here. The value is in what the people SAY and how they say it.
{speaker_rule}{pronoun_rule}{focus_section}
YOUR OBJECTIVE:
Find the top 2 to 4 distinct, non-overlapping moments that would stop someone scrolling. Look for:
- FUNNY moments: jokes, roasts, unexpected punchlines, chaotic banter, contagious laughter.
- INSIGHTFUL moments: a genuinely useful lesson, advice, an "aha" explanation, a strong opinion.
- EMOTIONAL / WHOLESOME moments: vulnerability, a heartfelt admission, a touching story, real chemistry.
- RELATABLE moments: truths the audience will feel seen by, arguments, hot takes, debate.
- SURPRISING moments: a wild story, a shocking reveal, a strong reaction.

WHAT MAKES A GREAT MOMENT:
- It stands on its own without extra context.
- It has a clear setup, a peak, and a natural resolution.
- The spoken words carry the moment; the emotion is real, not manufactured.

HEADLINE ON-SCREEN RULES (PROVEN VIRAL STYLE — READ CAREFULLY):
- Your headline is the hook burned directly on the video. It must pull views, NOT sound like a dry news report.
- Write in the raw, natural everyday social voice (Nigerian/Gen-Z social tone or light Pidgin when it fits the moment, e.g. "her babe", "coz", "Which kind combo be this?", "Omo them don show...", "you'll be shocked...", "reply will shock you").
- Length: 85 to 190 characters in natural sentence case (capitalise only the first word, names, and proper nouns — NEVER all caps).
- Curiosity Gap / Cliffhanger: Tease the twist or reaction so people MUST watch to find out (e.g. ending with "...then", "you'll be shocked who she used", "their reply will shock you"). Never spoil the final punchline in the headline.
- Correct Person & Real Names: ALWAYS use the real names of who actually spoke and who they are talking to/about ("{clean_name}", co-hosts, or people mentioned). Never swap speakers, never guess a guest's gender, and never write "streamer".
- Strong Momentum: Lead with the action or tension right away (who did/said what), build the reaction or twist, and end with the curiosity hook so viewers stay to watch it play out.
- Emojis (REQUIRED): Always end with 1-3 expressive emojis matching the vibe — especially laughter (😂, 😭), love/softness (❤️, 🥹, 🥺), or shock/heartbreak (💔, 😳, 😢).
- Proven 50k+ view headline examples to learn the exact vibe from
  (these are for TONE ONLY — never reuse the people, names or events in them):
  * "Mmeso explaining to a friend how hard it is to feel wanted and how hard it is to contact her babe coz her babes phone is always on dnd 💔😢"
  * "Mmeso asks her babe what he means by he gets bored of someone and this give her babe a chance to express his love to Mmeso 🥺❤️"
  * "Which kind combo be this ? 😂💔💔 Zeez and Clara 😂💔"
  * "Zeez tells his babe no one has ever loved him like this with tears in his eyes 🥺"
  * "Omo them don show Zeez pepper for this live , Zeez insults them and their man then..."
  * "Which love Zeez and Clara d baddie dey do? Zeez showed he used Clara as his wallpaper then Clara showed her wallpaper too , you'll be shocked who she used 😂🥹💔"
  * "Clara screaming at Ngozi for sending 250k to him then proceeds to ask \"How much have Enzo give you before\" Ngozi's reply will shock you 😳😳"

CONTEXT SUMMARY RULES (SEPARATE FROM HEADLINE):
- Write a clear, factual 1-2 sentence "context_summary" explaining what actually happened in this clip (who said what, the topic, and the outcome) so an editor scrolling through dozens of clips can immediately tell what the clip is about and search for it easily.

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
      "headline": "Guest asking {clean_name} why he never picks up when called then his excuse made the whole live lose it 😂💔",
      "context_summary": "A guest confronts {clean_name} about ignoring calls all week, and {clean_name} admits keeping his phone on DND while gaming with friends.",
      "caption": "This guest just explained why so many people pull away right when things start getting real. What began as a joke turned into a full lesson that hit way too close to home. Wait for the part where the whole chat goes silent — who else needed to hear this today?",
      "spoken_by": "Guest",
      "start_second": 185.0,
      "end_second": 225.0,
      "duration_seconds": 40.0,
      "score": 92.0,
      "excitement_score": 90.0,
      "clarity_score": 93.0,
      "why_highlight": "Short explanation of why this moment stands out.",
      "evidence_quote": "Exact spoken words from the transcript",
      "headline_options": [
        {{"angle": "curiosity", "text": "Curiosity-gap headline (85-160 chars) ending with 1-2 emojis 😳"}},
        {{"angle": "funny", "text": "Funny/playful headline (85-160 chars) ending with 1-2 emojis 😂😭"}},
        {{"angle": "debate", "text": "Opinion/debate-starter headline (85-160 chars) ending with 1-2 emojis 💔🤔"}}
      ],
      "hook_score": 91.0,
      "audio_clarity_score": 88.0,
      "pacing_score": 90.0,
      "safety_flags": []
    }}
  ],
  "speakers": [
    {{"speaker_id": 0, "name": "{clean_name}", "role": "host"}},
    {{"speaker_id": 1, "name": "Guest", "role": "guest"}}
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
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        }
        if "openrouter.ai" in base_url:
            headers["HTTP-Referer"] = "https://klypa.app"
            headers["X-Title"] = settings.APP_NAME or "Klypa"
        is_openrouter = "openrouter.ai" in base_url
        is_fastrouter = "fastrouter.ai" in base_url
        is_groq = "groq.com" in base_url or "groq" in provider_name.lower()
        body: Dict[str, Any] = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": "You are a professional viral video clipping AI. You always respond in valid JSON matching the schema."},
                {"role": "user", "content": prompt}
            ],
            "response_format": {"type": "json_object"},
            # Free routers are reasoning models. Left to think, they spend the
            # whole budget in the hidden reasoning channel and hand back a
            # half-written JSON object. Off, the same model answers in ~26s.
            "max_tokens": 6000 if ("deepseek" in model_id.lower() or "gemini" in model_id.lower() or "9router" in provider_name.lower()) else (2500 if "openrouter.ai" in base_url else 2048),
        }
        if is_openrouter:
            body["reasoning"] = {"enabled": False}
        elif is_fastrouter:
            # DeepSeek V4.1 Flash thinks by default and ignores the `thinking`
            # flag on FastRouter, burning the whole max_tokens budget in
            # hidden reasoning and returning empty content. `reasoning_effort`
            # "none" turns reasoning off and the JSON comes back in ~8s.
            body["max_tokens"] = max(body.get("max_tokens", 6000), 6000)
            if "deepseek" in model_id.lower():
                body["reasoning_effort"] = "none"
        elif is_groq:
            # Groq's gpt-oss models spend hidden reasoning tokens out of the
            # same max_tokens budget. The default effort burns past 2048 before
            # the JSON closes (json_validate_failed) and is slow enough to hit
            # TPM. Low effort finishes in ~2s and fits the prompt + answer in
            # the 8k TPM bucket.
            body["max_tokens"] = 4096
            if "gpt-oss" in model_id.lower():
                body["reasoning_effort"] = "low"
        # Models like luna and o1 only support default temperature
        if "luna" not in model_id.lower() and "o1" not in model_id.lower():
            body["temperature"] = 0.2

        delay = 1.0
        for attempt in range(self.max_retries):
            try:
                async with httpx.AsyncClient(
                    timeout=150.0 if "openrouter.ai" in base_url else 60.0
                ) as client:
                    resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=body)
                    if resp.status_code == 200:
                        data = resp.json()
                        choice = (data.get("choices") or [{}])[0]
                        msg = choice.get("message") or {}
                        content = msg.get("content") or msg.get("reasoning") or ""
                        if not isinstance(content, str) or not content.strip():
                            raise ProviderRejected(
                                f"{provider_name} returned empty content (finish_reason={choice.get('finish_reason')})"
                            )
                        try:
                            parsed = parse_scoring_json(content)
                            payload = GroqScoringPayload.model_validate(parsed)
                        except Exception as exc:
                            # A model that answers with prose or a broken shape
                            # tends to do it again. Move on to the next model
                            # instead of spending three more calls here.
                            raise ProviderRejected(
                                f"{provider_name} returned unusable JSON: {exc}"
                            ) from exc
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
                    elif resp.status_code == 400 and "response_format" in body and is_openrouter:
                        logger.warning(f"{provider_name} rejected response_format=json_object, retrying without it...")
                        body.pop("response_format", None)
                        continue
                    elif resp.status_code == 400:
                        # json_validate_failed (answer cut off or bad JSON shape)
                        # fails the same way on retry and still burns TPM quota.
                        raise ProviderRejected(
                            f"{provider_name} returned status 400: {resp.text[:240]}"
                        )
                    elif resp.status_code == 429:
                        # Retrying a rate-limited model seconds later only burns
                        # the request budget. Move straight to the next model or
                        # provider so the queue keeps moving.
                        raise ProviderRejected(
                            f"{provider_name} rate limited (429): {resp.text[:200]}"
                        )
                    elif resp.status_code in [500, 502, 503]:
                        logger.warning(f"{provider_name} returned status {resp.status_code}, retrying...")
                        if attempt == self.max_retries - 1:
                            raise RuntimeError(f"{provider_name} returned status {resp.status_code} after {self.max_retries} attempts")
                        await asyncio.sleep(delay)
                        delay *= 2
                    elif resp.status_code in [401, 402, 403, 404, 413, 422]:
                        # Bad key, empty balance, unknown model, or a prompt
                        # bigger than the model's token budget: retrying the
                        # same request is pointless. Let the next provider try.
                        raise ProviderRejected(
                            f"{provider_name} returned status {resp.status_code}: {resp.text[:200]}"
                        )
                    else:
                        logger.error(f"{provider_name} returned error status {resp.status_code}: {resp.text}")
                        resp.raise_for_status()
            except Exception as e:
                logger.warning(f"{provider_name} attempt {attempt+1}/{self.max_retries} failed: {e}")
                if isinstance(e, ProviderRejected):
                    raise
                if attempt == self.max_retries - 1:
                    logger.error(f"All {provider_name} attempts failed: {e}")
                    raise
                await asyncio.sleep(delay)
        raise RuntimeError(f"{provider_name} failed after {self.max_retries} attempts")

    async def score_transcript(
        self,
        transcript_text: str,
        duration_seconds: float,
        recent_headlines: Optional[List[str]] = None,
        streamer_name: str = "Host",
        content_focus: str = "",
        speaker_directive: str = "",
        speaker_count: int = 0,
        learning_block: str = "",
        gender_note: str = "",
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
            gender_note=gender_note,
        )

        # Query dynamic AI engine settings from system configuration
        router_enabled = True
        groq_enabled = True
        fastrouter_enabled = True
        openrouter_enabled = True
        primary_provider = "9router"
        router_model = self.router_model_id
        groq_model = self.groq_model_id
        fastrouter_model = self.fastrouter_model_id
        openrouter_model = self.openrouter_model_id
        self.last_score_failed = False

        try:
            async with AsyncSessionLocal() as db:
                configs = (await db.execute(select(SystemConfig))).scalars().all()
                for c in configs:
                    if c.key == "router_enabled":
                        router_enabled = (c.value.lower() == "true")
                    elif c.key == "groq_enabled":
                        groq_enabled = (c.value.lower() == "true")
                    elif c.key == "fastrouter_enabled":
                        fastrouter_enabled = (c.value.lower() == "true")
                    elif c.key == "openrouter_enabled":
                        openrouter_enabled = (c.value.lower() == "true")
                    elif c.key == "primary_provider":
                        primary_provider = c.value.lower()
                    elif c.key == "router_model_id" and c.value.strip():
                        router_model = c.value.strip()
                    elif c.key == "groq_model_id" and c.value.strip():
                        groq_model = c.value.strip()
                    elif c.key == "fastrouter_model_id" and c.value.strip():
                        fastrouter_model = c.value.strip()
                    elif c.key == "openrouter_model_id" and c.value.strip():
                        openrouter_model = c.value.strip()
        except Exception as e:
            logger.warning(f"Could not read dynamic system config: {e}")

        attempted = 0
        succeeded = 0

        async def call_router() -> GroqScoringPayload:
            nonlocal attempted, succeeded
            if not self.router_api_key or not router_enabled:
                return GroqScoringPayload()
            attempted += 1
            try:
                res = await self._call_llm(
                    base_url=self.router_base_url,
                    api_key=self.router_api_key,
                    model_id=router_model,
                    prompt=prompt,
                    provider_name="9router"
                )
                if res.highlights:
                    succeeded += 1
                return res
            except Exception as e:
                logger.warning(f"9router ({router_model}) failed: {e}")
                return GroqScoringPayload()

        async def call_groq() -> GroqScoringPayload:
            nonlocal attempted, succeeded
            if not self.groq_api_key or not groq_enabled:
                return GroqScoringPayload()
            attempted += 1
            try:
                res = await self._call_llm(
                    base_url=self.groq_base_url,
                    api_key=self.groq_api_key,
                    model_id=groq_model,
                    prompt=prompt,
                    provider_name="Groq/GPT-OSS"
                )
                if res.highlights:
                    succeeded += 1
                return res
            except Exception as e:
                logger.error(f"Groq ({groq_model}) failed: {e}")
                # Do not fall to gpt-oss-20b here: on the real prompt it
                # answers with an empty highlights list, which would retire the
                # segment without producing any clip. Let OpenRouter's free
                # model be the second opinion instead.
                return GroqScoringPayload()

        async def call_fastrouter() -> GroqScoringPayload:
            nonlocal attempted, succeeded
            if not self.fastrouter_api_key or not fastrouter_enabled:
                return GroqScoringPayload()
            attempted += 1
            try:
                res = await self._call_llm(
                    base_url=self.fastrouter_base_url,
                    api_key=self.fastrouter_api_key,
                    model_id=fastrouter_model,
                    prompt=prompt,
                    provider_name="FastRouter"
                )
                if res.highlights:
                    succeeded += 1
                return res
            except Exception as e:
                logger.error(f"FastRouter ({fastrouter_model}) failed: {e}")
                return GroqScoringPayload()

        async def call_openrouter() -> GroqScoringPayload:
            nonlocal attempted, succeeded
            if not self.openrouter_api_key or not openrouter_enabled:
                return GroqScoringPayload()
            attempted += 1
            for model in openrouter_model_chain(openrouter_model):
                try:
                    res = await self._call_llm(
                        base_url=self.openrouter_base_url,
                        api_key=self.openrouter_api_key,
                        model_id=model,
                        prompt=prompt,
                        provider_name=f"OpenRouter/{model.split('/')[-1]}"
                    )
                    if res.highlights:
                        succeeded += 1
                    return res
                except ProviderRejected as e:
                    # Keep walking the chain: a paid model can be rejected for
                    # an empty balance while a free model on the same key works.
                    logger.error(f"OpenRouter ({model}) refused: {e}")
                except Exception as e:
                    logger.error(f"OpenRouter ({model}) failed: {e}")
            return GroqScoringPayload()

        def _accept(payload: GroqScoringPayload) -> bool:
            if payload and payload.highlights:
                self.last_speakers = list(payload.speakers or [])
                return True
            return False

        order = [primary_provider, "groq", "fastrouter", "openrouter", "9router"]
        seen_providers = []
        for p in order:
            if p not in seen_providers:
                seen_providers.append(p)

        for idx, prov in enumerate(seen_providers):
            if prov == "9router" and router_enabled and self.router_api_key:
                logger.info(f"{'Evaluating' if idx == 0 else 'Falling back to'} 9router ({router_model})")
                payload = await call_router()
                if _accept(payload):
                    return payload.highlights
            elif prov == "groq" and groq_enabled and self.groq_api_key:
                logger.info(f"{'Evaluating' if idx == 0 else 'Falling back to'} Groq ({groq_model})")
                payload = await call_groq()
                if _accept(payload):
                    return payload.highlights
            elif prov == "fastrouter" and fastrouter_enabled and self.fastrouter_api_key:
                logger.info(f"{'Evaluating' if idx == 0 else 'Falling back to'} FastRouter ({fastrouter_model})")
                payload = await call_fastrouter()
                if _accept(payload):
                    return payload.highlights
            elif prov == "openrouter" and openrouter_enabled and self.openrouter_api_key:
                logger.info(f"{'Evaluating' if idx == 0 else 'Falling back to'} OpenRouter ({openrouter_model})")
                payload = await call_openrouter()
                if _accept(payload):
                    return payload.highlights

        if attempted > 0 and succeeded == 0:
            self.last_score_failed = True
            _mark_provider_outage()

        # Do not fabricate highlights for production footage when no scorer is available.
        if (
            not self.router_api_key
            and not self.groq_api_key
            and not self.fastrouter_api_key
            and not self.openrouter_api_key
        ):
            logger.warning("No LLM API keys configured.")
        return []

    def _generate_mock_highlights(self, duration_seconds: float) -> List[HighlightCandidateScoring]:
        """Realistic mock candidates matching the JSON schema."""
        return [
            HighlightCandidateScoring(
                hook_summary="Hard truth about relationships",
                headline="Nobody listens in relationships 😭💔",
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
                headline="The truth about long distance ❤️",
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
                select(Segment, Streamer.display_name, Streamer.content_focus, Streamer.platform, Streamer.gender)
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
                streamer_gender = "auto"
            else:
                segment, streamer_display_name, streamer_focus, streamer_platform, raw_gender = res
                streamer_name = (streamer_display_name or "Host").strip()
                content_focus = (streamer_focus or "").strip()
                streamer_gender = (raw_gender or "auto").strip().lower()

            # Fetch transcript
            trans_stmt = select(Transcript).where(Transcript.segment_id == segment_id)
            transcript = (await db.execute(trans_stmt)).scalar_one_or_none()
            if not transcript or not transcript.text:
                # No speech to score (music, dancing, a silent stretch). Mark it
                # done so the candidate loop stops re-reading it, but keep the
                # raw media on scratch: it stays searchable and downloadable
                # until the raw-retention sweep.
                segment.status = SegmentStatus.SCORED.value
                await db.commit()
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

            # Resolve co-host names for this segment window. Only names that are
            # actually spoken in this transcript survive, so a guest who is not
            # in the clip can never be named from old battle metadata.
            cohost_names: List[str] = []
            try:
                sess_row = (
                    await db.execute(select(StreamSession).where(StreamSession.id == segment.session_id))
                ).scalar_one_or_none()
                if sess_row:
                    raw_cohosts = await resolve_cohost_names(
                        db, segment, sess_row, transcript.text or ""
                    )
                    cohost_names = [
                        name for name in raw_cohosts
                        if name.strip().lower() != streamer_name.strip().lower()
                    ]
            except Exception as cohost_err:
                logger.debug(f"Could not resolve co-host names for segment {segment.id}: {cohost_err}")

            # Speaker attribution: talk-time heuristic to guess the host, plus known
            # co-host names from live battle/room metadata so the LLM uses real names.
            speaker_stats = speaker_talk_stats(raw_utterances)
            speaker_directive = build_speaker_directive(raw_utterances, streamer_name, cohost_names=cohost_names)

            # Visual facial gender check (for both host and guests) + saved streamer gender backup.
            gender_parts: List[str] = []
            if streamer_gender == "female":
                gender_parts.append(f'Monitored host "{streamer_name}" is female (use she/her/hers).')
            elif streamer_gender == "male":
                gender_parts.append(f'Monitored host "{streamer_name}" is male (use he/him/his).')
            try:
                visual_gender = await visual_moment_detector.detect_frame_genders(
                    segment.file_path,
                    segment.duration_seconds,
                    streamer_name,
                    cohost_names=cohost_names,
                )
                if visual_gender:
                    gender_parts.append(f"Visual check on stream frames: {visual_gender}")
            except Exception as vg_err:
                logger.debug(f"Visual gender check skipped for segment {segment.id}: {vg_err}")
            gender_note = " ".join(gender_parts)
            # Global learned headline style (few-shot examples + distilled guide)
            # plus the operator's recent rejection reasons so weak moments stop
            # being resurfaced.
            learning_block = await headline_learning.build_learning_block(db)
            learning_block += await build_rejection_block(db)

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
                gender_note=gender_note,
            )
            deduped = self.deduplicate_candidates(raw_highlights)

            # A provider outage is not "no highlights". Keep the segment queued
            # so the next pass can score it, instead of burying it as SCORED.
            if not deduped and getattr(self, "last_score_failed", False):
                logger.warning(
                    f"Segment {segment.id}: all enabled AI providers failed (e.g. 429/timeout); "
                    f"leaving it TRANSCRIBED to retry and keeping the raw video on disk."
                )
                mark_scoring_failure(segment.id)
                await db.rollback()
                return []

            # Persist the resolved speaker map so attribution stays reusable.
            if speaker_stats:
                transcript.speaker_labels_json = resolve_speaker_labels(
                    speaker_stats,
                    getattr(self, "last_speakers", []),
                    streamer_name,
                    transcript_text=transcript.text or "",
                )

            # Strict Virality Gate: only moments meeting or exceeding the viral
            # threshold are saved. TikTok no longer fabricates a clip when the
            # scorer finds nothing — a forced clip the model itself judged weak
            # just clutters the review queue, so it is dropped instead.
            viral_highlights = select_viral_highlights(
                deduped,
                settings.VIRAL_SCORE_THRESHOLD,
                settings.MAX_CLIPS_PER_SEGMENT,
            )
            automatic_fallback = False
            if not viral_highlights and streamer_platform == PlatformType.TIKTOK.value and deduped:
                # Surface the single best below-threshold moment only when it is
                # close to the bar; anything weaker is discarded.
                best = max(deduped, key=lambda h: h.score)
                if best.score >= settings.FALLBACK_MIN_SCORE:
                    viral_highlights = [best]
                    automatic_fallback = True

            if automatic_fallback:
                logger.info(
                    f"Segment {segment.id} kept one borderline TikTok moment "
                    f"(score {viral_highlights[0].score:.1f} >= floor {settings.FALLBACK_MIN_SCORE})."
                )
            elif not viral_highlights:
                logger.info(
                    f"Segment {segment.id} has 0 qualifying highlights (score >= "
                    f"{settings.VIRAL_SCORE_THRESHOLD}). Keeping the raw capture on "
                    f"scratch until the {settings.RAW_SEGMENT_TTL_HOURS}h sweep."
                )

            clean_name = streamer_name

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
                hl = (h.headline or h.hook_summary or clean_name).strip()
                hl = re.sub(r'\bSTREAMER\b', clean_name, hl, flags=re.IGNORECASE)
                hl = re.sub(r'\bStreamer\b', clean_name, hl)
                hl = re.sub(r'\bstreamer\b', clean_name, hl)

                cap = (h.caption or h.why_highlight or "").strip()
                cap = re.sub(r'\bSTREAMER\b', clean_name, cap, flags=re.IGNORECASE)
                cap = re.sub(r'\bStreamer\b', clean_name, cap)
                cap = re.sub(r'\bstreamer\b', clean_name, cap)

                why_hl = (h.why_highlight or "").strip()
                why_hl = re.sub(r'\bSTREAMER\b', clean_name, why_hl, flags=re.IGNORECASE)
                why_hl = re.sub(r'\bStreamer\b', clean_name, why_hl)
                why_hl = re.sub(r'\bstreamer\b', clean_name, why_hl)

                ctx_sum = (h.context_summary or why_hl or "").strip()
                ctx_sum = re.sub(r'\bSTREAMER\b', clean_name, ctx_sum, flags=re.IGNORECASE)
                ctx_sum = re.sub(r'\bStreamer\b', clean_name, ctx_sum)
                ctx_sum = re.sub(r'\bstreamer\b', clean_name, ctx_sum)

                # Dedupe key based on segment and time window
                time_key = f"{segment.id}_{int(precise_start)}_{int(precise_end)}"
                dedupe_hash = hashlib.sha256(time_key.encode()).hexdigest()[:16]

                # Build 3 alternative headline angles (curiosity, funny, debate)
                cleaned_options: List[Dict[str, str]] = []
                raw_opts = h.headline_options if isinstance(h.headline_options, list) else []
                for opt in raw_opts[:3]:
                    if not isinstance(opt, dict):
                        continue
                    angle = str(opt.get("angle") or "alt").strip().lower()
                    text = str(opt.get("text") or "").strip()
                    if not text:
                        continue
                    text = re.sub(r'\bSTREAMER\b', clean_name, text, flags=re.IGNORECASE)
                    text = re.sub(r'\bStreamer\b', clean_name, text)
                    text = re.sub(r'\bstreamer\b', clean_name, text)
                    cleaned_options.append({"angle": angle, "text": text})

                # Ready to Post score (0-100): weighted blend of hook strength, audio clarity, pacing
                hook_s = float(h.hook_score) if h.hook_score is not None else float(h.excitement_score or h.score or 80.0)
                audio_s = float(h.audio_clarity_score) if h.audio_clarity_score is not None else float(h.clarity_score or h.score or 80.0)
                if h.pacing_score is not None:
                    pacing_s = float(h.pacing_score)
                else:
                    # Prefer 35-90s clips with a natural payoff
                    pacing_s = 92.0 if 35.0 <= precise_duration <= 90.0 else (80.0 if 25.0 <= precise_duration <= 110.0 else 68.0)
                hook_s = max(0.0, min(100.0, round(hook_s, 1)))
                audio_s = max(0.0, min(100.0, round(audio_s, 1)))
                pacing_s = max(0.0, min(100.0, round(pacing_s, 1)))
                ready_to_post_score = round((0.40 * hook_s) + (0.30 * audio_s) + (0.30 * pacing_s), 1)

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
                        "headline_options": cleaned_options,
                        "context_summary": ctx_sum,
                        "caption": cap,
                        "spoken_by": (h.spoken_by or "").strip() or None,
                        "hook_score": hook_s,
                        "audio_clarity_score": audio_s,
                        "pacing_score": pacing_s,
                        "ready_to_post_score": ready_to_post_score,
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
