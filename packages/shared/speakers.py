"""
Speaker attribution helpers for diarized livestream transcripts.

Deepgram already returns per-utterance `speaker` indices (diarization is on), but
the indices are anonymous and reset every segment. We combine two cheap signals
so a headline is never attributed to the wrong person:

1. Talk-time dominance — in a livestream the monitored creator is almost always
   the person who talks the most, so the top speaker is a strong host candidate.
2. Name inference — the LLM (in the scoring call it already makes) reads who is
   addressed by whom and resolves real guest names.

No extra API calls and no ML dependencies are required.
"""
import re
from typing import Any, Dict, List, Optional


def _valid_utterances(utterances: Optional[List[Dict[str, Any]]]) -> List[tuple]:
    """Normalise raw diarized utterances into (speaker_id, start, end, text) rows."""
    rows: List[tuple] = []
    for u in utterances or []:
        if not isinstance(u, dict):
            continue
        text = str(u.get("text", "")).strip()
        if not text:
            continue
        try:
            start = max(0.0, float(u.get("start", 0.0)))
            end = float(u.get("end", start))
            speaker = int(u.get("speaker", 0))
        except (TypeError, ValueError):
            continue
        if end < start:
            end = start
        rows.append((speaker, start, end, text))
    return rows


def speaker_talk_stats(utterances: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Per-speaker talk-time stats for a segment, sorted by talk time descending."""
    rows = _valid_utterances(utterances)
    if not rows:
        return []

    totals: Dict[int, float] = {}
    turns: Dict[int, int] = {}
    for speaker, start, end, _text in rows:
        totals[speaker] = totals.get(speaker, 0.0) + max(0.0, end - start)
        turns[speaker] = turns.get(speaker, 0) + 1

    grand = sum(totals.values()) or 1.0
    stats = [
        {
            "speaker_id": speaker,
            "talk_seconds": round(seconds, 1),
            "share": round(seconds / grand, 2),
            "turns": turns.get(speaker, 0),
        }
        for speaker, seconds in totals.items()
    ]
    stats.sort(key=lambda item: item["talk_seconds"], reverse=True)
    return stats


def dominant_speaker_id(utterances: Optional[List[Dict[str, Any]]]) -> Optional[int]:
    """The speaker with the largest talk share (best host guess), or None."""
    stats = speaker_talk_stats(utterances)
    return stats[0]["speaker_id"] if stats else None


def build_speaker_directive(
    utterances: Optional[List[Dict[str, Any]]],
    host_name: str = "Host",
    cohost_names: Optional[List[str]] = None,
) -> str:
    """
    A compact, token-cheap attribution directive for the scoring prompt: one line
    per speaker with their talk share, plus any known co-host display names from
    the live room / battle metadata so the LLM uses real names instead of "a guest".
    """
    stats = speaker_talk_stats(utterances)
    if not stats:
        return ""

    host = (host_name or "Host").strip() or "Host"
    clean_cohosts = [c.strip() for c in (cohost_names or []) if c and c.strip() and c.strip().lower() != host.lower()]
    lines: List[str] = []
    if clean_cohosts:
        lines.append(
            f'- Other people whose names appear in THIS transcript: {", ".join(clean_cohosts)}. '
            f'Only use one of these names when the transcript shows that person speaking, being addressed, '
            f'or introducing themselves. A name that is not said in this transcript is not present in this clip.'
        )

    for idx, s in enumerate(stats):
        pct = int(round(s["share"] * 100))
        turns = int(s.get("turns") or 0)
        turn_note = f", {turns} turn{'s' if turns != 1 else ''}" if turns else ""
        if idx == 0 and not clean_cohosts:
            guess = f'most likely "{host}" (largest talk share — verify from context, never force if a guest is speaking)'
        elif clean_cohosts:
            guess = (
                f'could be "{host}" OR one of the named people above — '
                f'do NOT assume the loudest or only voice is "{host}"; verify from who is speaking or addressed'
            )
        else:
            guess = "a co-host / guest (name unknown — infer it only if they are addressed by name)"
        lines.append(f"- Speaker {s['speaker_id']}: ~{pct}% of talking time ({s['talk_seconds']}s{turn_note}) -> {guess}")

    if len(stats) == 1:
        if clean_cohosts:
            lines.append(
                f'- Only one voice was detected, and a known name appears in the transcript. Credit "{host}" only '
                f'if context confirms it is "{host}", and never hand that name to a different speaker.'
            )
        else:
            lines.append(
                f'- Only one voice was detected — usually "{host}". Do not attach any other name that is not '
                f'spoken in this transcript.'
            )

    return "\n".join(lines)


def _name_in_transcript(name: str, transcript_text: str) -> bool:
    """Return True if a speaker name (or a 3+ char token from it) is spoken in the transcript."""
    clean = (name or "").strip().lower()
    if not clean or clean in {"host", "guest", "co-host", "cohost", "friend", "unknown", "speaker"}:
        return True
    if re.search(r"^(?:guest|speaker|co-?host)\s*\d+$", clean):
        return True
    haystack = (transcript_text or "").lower()
    if not haystack:
        return True
    if re.search(rf"\b{re.escape(clean)}\b", haystack):
        return True
    for tok in re.findall(r"[a-z0-9]{3,}", clean):
        if tok in {"the", "and", "mrs", "miss", "bro", "sis", "man", "girl", "guy"}:
            continue
        if re.search(rf"\b{re.escape(tok)}\b", haystack):
            return True
    return False


def resolve_speaker_labels(
    stats: List[Dict[str, Any]],
    llm_speakers: Optional[List[Any]],
    host_name: str = "Host",
    transcript_text: str = "",
) -> List[Dict[str, Any]]:
    """
    Merge the LLM's resolved speaker names with the talk-time stats for persistence.
    Falls back to host/guest role labels when the LLM did not name a speaker, OR
    when the LLM returned a non-host name that never actually appeared in the transcript.
    """
    host = (host_name or "Host").strip() or "Host"
    resolved_by_id: Dict[int, Dict[str, str]] = {}
    for item in llm_speakers or []:
        try:
            if isinstance(item, dict):
                sid = int(item.get("speaker_id"))
                name = str(item.get("name") or "").strip()
                role = str(item.get("role") or "unknown").strip()
            else:
                sid = int(getattr(item, "speaker_id"))
                name = str(getattr(item, "name", "") or "").strip()
                role = str(getattr(item, "role", "unknown") or "unknown").strip()
        except (TypeError, ValueError, AttributeError):
            continue
        resolved_by_id[sid] = {"name": name, "role": role or "unknown"}

    top_id = stats[0]["speaker_id"] if stats else None
    labels: List[Dict[str, Any]] = []
    for s in stats:
        sid = s["speaker_id"]
        info = resolved_by_id.get(sid)
        if info and info["name"]:
            candidate_name = info["name"]
            candidate_role = info["role"]
            is_host_name = candidate_name.lower() == host.lower()
            if (
                transcript_text
                and not is_host_name
                and not _name_in_transcript(candidate_name, transcript_text)
            ):
                # Never persist a leaked/hallucinated guest name not spoken in this segment.
                name, role = "Guest", "guest"
            else:
                name, role = candidate_name, candidate_role
        else:
            is_top = sid == top_id
            name = host if is_top else "Guest"
            role = "host" if is_top else "guest"
        labels.append({
            "speaker_id": sid,
            "name": name,
            "role": role,
            "talk_seconds": s["talk_seconds"],
            "share": s["share"],
        })
    return labels
