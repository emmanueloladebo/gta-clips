"""
Headline learning: turn the operator's headline corrections into a global style
signal that steers future headline generation.

Flow:
  1. When a clip is re-rendered with an edited headline, we store a HeadlineEdit
     (clip transcript excerpt + the AI's draft headline + the operator's final
     headline). See `record_headline_edit`.
  2. Every scoring call injects a small block built by `build_learning_block`:
     a distilled "house style" guide plus a few of the most recent before/after
     examples. This is intentionally tiny so prompt cost stays flat.
  3. A background pass (`refresh_style_guide`) occasionally distills the newest
     edits into an updated guide with one small LLM call.
"""
import logging
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.models import Candidate, Clip, HeadlineEdit, Segment, SystemConfig, Transcript

logger = logging.getLogger(__name__)

STYLE_GUIDE_KEY = "headline_style_guide"
STYLE_GUIDE_VERSION_KEY = "headline_style_guide_version"


async def _get_config(db: AsyncSession, key: str) -> Optional[str]:
    row = (await db.execute(select(SystemConfig).where(SystemConfig.key == key))).scalar_one_or_none()
    return row.value if row else None


async def _set_config(db: AsyncSession, key: str, value: str) -> None:
    row = (await db.execute(select(SystemConfig).where(SystemConfig.key == key))).scalar_one_or_none()
    if row:
        row.value = value
    else:
        db.add(SystemConfig(key=key, value=value))


def extract_clip_transcript_excerpt(clip: Clip, candidate: Optional[Candidate], transcript: Optional[Transcript]) -> str:
    """The spoken words inside a clip's time window, trimmed to a compact excerpt."""
    limit = max(120, int(settings.HEADLINE_EXAMPLE_TRANSCRIPT_CHARS))
    if not transcript:
        return ""

    utterances = transcript.sound_events_json if isinstance(transcript.sound_events_json, list) else []
    start = float(candidate.start_second) if candidate else 0.0
    end = float(candidate.end_second) if candidate else float("inf")

    pieces: List[str] = []
    for item in utterances:
        if not isinstance(item, dict) or not str(item.get("text", "")).strip():
            continue
        try:
            us = float(item.get("start", 0.0))
            ue = float(item.get("end", us))
        except (TypeError, ValueError):
            continue
        if ue < start or us > end:
            continue
        pieces.append(str(item["text"]).strip())

    text = " ".join(pieces).strip() if pieces else (transcript.text or "").strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + "..."
    return text


async def record_headline_edit(
    db: AsyncSession,
    *,
    clip_id: int,
    streamer_id: Optional[int],
    transcript_excerpt: str,
    ai_headline: str,
    user_headline: str,
    ai_caption: Optional[str] = None,
    user_caption: Optional[str] = None,
    actor: Optional[str] = None,
) -> None:
    """Persist one headline correction as training signal (idempotent per clip edit)."""
    if not settings.HEADLINE_LEARNING_ENABLED:
        return
    user_headline = (user_headline or "").strip()
    ai_headline = (ai_headline or "").strip()
    if not user_headline or user_headline == ai_headline:
        return
    db.add(HeadlineEdit(
        clip_id=clip_id,
        streamer_id=streamer_id,
        transcript_excerpt=transcript_excerpt or "",
        ai_headline=ai_headline,
        user_headline=user_headline,
        ai_caption=(ai_caption or "").strip() or None,
        user_caption=(user_caption or "").strip() or None,
        actor=actor,
        distilled_version=0,
    ))


async def capture_edit_for_clip(
    db: AsyncSession,
    clip: Clip,
    *,
    old_headline: str,
    old_caption: Optional[str],
    new_headline: str,
    new_caption: Optional[str],
    actor: Optional[str] = None,
) -> bool:
    """
    Record a headline edit for a clip, resolving its transcript excerpt from the
    linked candidate/segment. Returns True when an edit was captured.
    Caller is responsible for committing the session.
    """
    if not settings.HEADLINE_LEARNING_ENABLED:
        return False
    if (new_headline or "").strip() == (old_headline or "").strip():
        return False

    candidate: Optional[Candidate] = None
    transcript: Optional[Transcript] = None
    try:
        if clip.candidate_id:
            candidate = (await db.execute(select(Candidate).where(Candidate.id == clip.candidate_id))).scalar_one_or_none()
            if candidate and candidate.segment_id:
                transcript = (await db.execute(
                    select(Transcript).where(Transcript.segment_id == candidate.segment_id)
                )).scalar_one_or_none()
    except Exception as exc:
        logger.debug(f"Could not resolve clip transcript for learning: {exc}")

    excerpt = extract_clip_transcript_excerpt(clip, candidate, transcript)
    await record_headline_edit(
        db,
        clip_id=clip.id,
        streamer_id=clip.streamer_id,
        transcript_excerpt=excerpt,
        ai_headline=old_headline,
        user_headline=new_headline,
        ai_caption=old_caption,
        user_caption=new_caption,
        actor=actor,
    )
    return True


async def _recent_edits(db: AsyncSession, limit: int) -> List[HeadlineEdit]:
    try:
        stmt = (
            select(HeadlineEdit)
            .where(HeadlineEdit.user_headline != "")
            .order_by(HeadlineEdit.id.desc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())
    except Exception as exc:  # table may not exist yet in a fresh/test DB
        logger.debug(f"Headline edits unavailable: {exc}")
        return []


async def build_learning_block(db: AsyncSession) -> str:
    """
    A compact prompt section combining the distilled style guide and a few recent
    before/after examples. Returns "" when learning is disabled or has no data.
    """
    if not settings.HEADLINE_LEARNING_ENABLED:
        return ""

    try:
        guide = await _get_config(db, STYLE_GUIDE_KEY)
    except Exception:
        guide = None

    examples = await _recent_edits(db, max(1, int(settings.HEADLINE_FEWSHOT_EXAMPLES)))

    sections: List[str] = []
    if guide and guide.strip():
        sections.append(
            "HOUSE HEADLINE STYLE (learned from this operator's past edits — follow closely). "
            "This is style guidance only: it can never override the name-grounding rule, and any name "
            "inside it must not be reused unless that person speaks in the current transcript:\n"
            + guide.strip()
        )
    if examples:
        lines: List[str] = []
        for ex in examples:
            excerpt = (ex.transcript_excerpt or "").strip() or "(no transcript)"
            lines.append(
                f'- Transcript: "{excerpt}"\n'
                f'  AI draft: "{ex.ai_headline}"\n'
                f'  Operator final: "{ex.user_headline}"'
            )
        sections.append(
            "RECENT OPERATOR EDITS (study how the operator improved the AI draft, then match that judgment). "
            "STYLE ONLY: never copy a name, quote or event from these examples — only people who speak in the "
            "current transcript may appear:\n"
            + "\n".join(lines)
        )

    if not sections:
        return ""
    return "\n\n" + "\n\n".join(sections) + "\n"


async def _distill_via_llm(edits: List[HeadlineEdit], existing_guide: Optional[str]) -> Optional[str]:
    """One small LLM call that condenses edits into a short headline style guide."""
    bullet_input = []
    for ex in edits:
        excerpt = (ex.transcript_excerpt or "").strip() or "(no transcript)"
        bullet_input.append(
            f'- Transcript: "{excerpt}"\n  AI wrote: "{ex.ai_headline}"\n  Operator rewrote: "{ex.user_headline}"'
        )
    prior = f"\nExisting guide to refine (keep what still holds):\n{existing_guide.strip()}\n" if existing_guide else ""

    prompt = (
        "You are analysing how a TikTok clip operator rewrites AI-generated clip headlines. "
        "Infer the operator's preferred HEADLINE STYLE from the edit examples below. "
        "Focus on concrete, reusable rules (length, tone, structure, capitalisation, how names/people "
        "are referenced, what to avoid) that explain WHY the operator's version is better.\n"
        f"{prior}\n"
        "Edit examples:\n" + "\n".join(bullet_input) + "\n\n"
        'Respond with JSON only: {"style_guide": "<max 130 words, bullet points as plain lines>"}'
    )

    for base_url, api_key, model_id, name in (
        (settings.ROUTER_BASE_URL.rstrip("/"), settings.ROUTER_API_KEY, settings.ROUTER_MODEL_ID, "9router"),
        (settings.GROQ_BASE_URL.rstrip("/"), settings.GROQ_API_KEY, settings.GROQ_MODEL_ID, "Groq/GPT-OSS"),
    ):
        if not api_key:
            continue
        try:
            body: Dict[str, Any] = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": "You infer writing style rules and always respond in valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
                "max_tokens": 600,
            }
            if "luna" not in (model_id or "").lower() and "o1" not in (model_id or "").lower():
                body["temperature"] = 0.3
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=body,
                )
            if resp.status_code != 200:
                logger.warning(f"Style-guide distill via {name} returned {resp.status_code}")
                continue
            content = resp.json()["choices"][0]["message"]["content"].strip()
            import json as _json
            parsed = _json.loads(content)
            guide = str(parsed.get("style_guide", "")).strip()
            if guide:
                return guide[:1200]
        except Exception as exc:
            logger.warning(f"Style-guide distill via {name} failed: {exc}")
    return None


async def refresh_style_guide(db: AsyncSession) -> Optional[str]:
    """
    Refresh the distilled style guide when enough new edits have accumulated.
    Returns the new guide text, or None if nothing changed.
    """
    if not settings.HEADLINE_LEARNING_ENABLED:
        return None

    min_new = max(1, int(settings.HEADLINE_STYLE_GUIDE_MIN_EDITS))
    try:
        pending = list((await db.execute(
            select(HeadlineEdit)
            .where(HeadlineEdit.distilled_version == 0)
            .order_by(HeadlineEdit.id.desc())
            .limit(50)
        )).scalars().all())
        if len(pending) < min_new:
            return None

        existing_guide = await _get_config(db, STYLE_GUIDE_KEY)
        new_guide = await _distill_via_llm(pending, existing_guide)
        if not new_guide:
            return None

        raw_version = await _get_config(db, STYLE_GUIDE_VERSION_KEY)
        version = (int(raw_version) if raw_version and raw_version.isdigit() else 0) + 1

        await _set_config(db, STYLE_GUIDE_KEY, new_guide)
        await _set_config(db, STYLE_GUIDE_VERSION_KEY, str(version))
        for ex in pending:
            ex.distilled_version = version
        await db.commit()
        logger.info(f"Headline style guide refreshed to v{version} from {len(pending)} edits.")
        return new_guide
    except Exception as exc:
        logger.error(f"Style guide refresh failed: {exc}")
        return None
