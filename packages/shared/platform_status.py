"""Shared platform status, failure queue and notice helpers.

The customer dashboard and the public status page read the same status
calculation so they can never disagree about whether capture is stalled or a
segment failed. Thresholds match the operational alert checks in
``packages.shared.notifications``.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.enums import (
    CandidateStatus,
    PlatformType,
    SegmentStatus,
    SessionStatus,
    StreamerStatus,
)
from packages.shared.models import (
    Candidate,
    Clip,
    Segment,
    StreamSession,
    Streamer,
    SystemConfig,
)

STATUS_NOTICE_KEY = "public_status_notice"

# Segments that have been recorded but are not finished yet. This mirrors the
# in-flight states used by the pipeline stall alert in notifications.py.
PROCESSING_STATUSES = (
    SegmentStatus.RECORDED.value,
    SegmentStatus.TRANSCRIBING.value,
    SegmentStatus.TRANSCRIBED.value,
)


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def segment_seconds_for(platform: str) -> int:
    name = (platform or "").lower()
    if name == PlatformType.TIKTOK.value:
        return settings.TIKTOK_SEGMENT_SECONDS
    if name == PlatformType.YOUTUBE.value:
        return settings.YOUTUBE_SEGMENT_SECONDS
    return settings.SEGMENT_SECONDS


def capture_stall_threshold(platform: str) -> timedelta:
    return timedelta(
        seconds=max(
            2 * segment_seconds_for(platform),
            settings.CAPTURE_STALL_MINUTES * 60,
        )
    )


def is_transcription_failure(message: Optional[str]) -> bool:
    text = (message or "").strip().lower()
    return text.startswith("transcription") or text.startswith("audio extraction")


def is_render_swept_failure(message: Optional[str]) -> bool:
    """A render that failed because the raw capture had already been swept.

    The render worker also marks the segment FAILED. Counting that segment as a
    failed capture would double-count the same event alongside the failed render.
    """
    return "swept before the clip could be cut" in (message or "").lower()


async def _stalled_capture_rows(
    db: AsyncSession,
    streamers: List[Streamer],
    now: datetime,
) -> List[Dict[str, Any]]:
    """Live streamers whose capture has gone quiet past the alert threshold."""
    rows: List[Dict[str, Any]] = []
    for streamer in streamers:
        if streamer.live_status != StreamerStatus.LIVE.value:
            continue

        threshold = capture_stall_threshold(streamer.platform)
        active_start = await db.scalar(
            select(func.max(StreamSession.started_at)).where(
                StreamSession.streamer_id == streamer.id,
                StreamSession.status == SessionStatus.ACTIVE.value,
            )
        )
        active_start = _as_utc(active_start)

        if active_start is not None:
            latest_segment = await db.scalar(
                select(func.max(Segment.created_at))
                .select_from(Segment)
                .join(StreamSession, Segment.session_id == StreamSession.id)
                .where(
                    StreamSession.streamer_id == streamer.id,
                    StreamSession.status == SessionStatus.ACTIVE.value,
                )
            )
            latest_segment = _as_utc(latest_segment)
            latest = active_start if latest_segment is None else max(latest_segment, active_start)
        else:
            latest_segment = await db.scalar(
                select(func.max(Segment.created_at))
                .select_from(Segment)
                .join(StreamSession, Segment.session_id == StreamSession.id)
                .where(StreamSession.streamer_id == streamer.id)
            )
            latest_segment = _as_utc(latest_segment)
            if latest_segment is None:
                continue
            latest = latest_segment

        quiet_for = now - latest
        if quiet_for <= threshold:
            continue

        rows.append({
            "streamer_id": streamer.id,
            "streamer_name": streamer.display_name,
            "platform": streamer.platform,
            "channel_url": streamer.channel_url,
            "live_since": active_start.isoformat() if active_start else None,
            "last_segment_at": latest_segment.isoformat() if latest_segment else None,
            "quiet_minutes": int(quiet_for.total_seconds() // 60),
            "threshold_minutes": int(threshold.total_seconds() // 60),
        })

    rows.sort(key=lambda row: row["quiet_minutes"], reverse=True)
    return rows


async def get_platform_status(
    db: AsyncSession,
    streamer_ids: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    """Status for the public page (aggregate) or a signed-in user's view."""
    now = datetime.now(timezone.utc)
    stmt = select(Streamer)
    if streamer_ids is None:
        stmt = stmt.where(Streamer.is_monitored == True)  # noqa: E712
    else:
        if not streamer_ids:
            return _empty_status(now)
        stmt = stmt.where(Streamer.id.in_(streamer_ids))
    streamers = (await db.execute(stmt.order_by(Streamer.display_name))).scalars().all()
    if not streamers:
        return _empty_status(now)

    ids = [s.id for s in streamers]

    active_sessions = (await db.execute(
        select(StreamSession)
        .where(
            StreamSession.streamer_id.in_(ids),
            StreamSession.status == SessionStatus.ACTIVE.value,
        )
        .order_by(StreamSession.id.desc())
    )).scalars().all()
    active_by_streamer: Dict[int, StreamSession] = {}
    for session in active_sessions:
        active_by_streamer.setdefault(session.streamer_id, session)

    # Recording segments currently being written.
    recording_rows = (await db.execute(
        select(StreamSession.streamer_id, func.count(Segment.id))
        .select_from(Segment)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .where(
            StreamSession.streamer_id.in_(ids),
            Segment.status == SegmentStatus.RECORDING.value,
        )
        .group_by(StreamSession.streamer_id)
    )).all()
    recording_by_streamer = {sid: int(count) for sid, count in recording_rows}

    # Segments waiting on transcription/scoring.
    processing_rows = (await db.execute(
        select(StreamSession.streamer_id, func.count(Segment.id))
        .select_from(Segment)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .where(
            StreamSession.streamer_id.in_(ids),
            Segment.status.in_(PROCESSING_STATUSES),
        )
        .group_by(StreamSession.streamer_id)
    )).all()
    processing_by_streamer = {sid: int(count) for sid, count in processing_rows}

    # Ready clips are the unexpired ones.
    clip_rows = (await db.execute(
        select(Clip.streamer_id, func.count(Clip.id))
        .where(Clip.streamer_id.in_(ids), Clip.expires_at > now)
        .group_by(Clip.streamer_id)
    )).all()
    clips_by_streamer = {sid: int(count) for sid, count in clip_rows}

    # Last successful capture = newest segment that finished recording.
    capture_rows = (await db.execute(
        select(StreamSession.streamer_id, func.max(Segment.created_at))
        .select_from(Segment)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .where(
            StreamSession.streamer_id.in_(ids),
            Segment.status.notin_(
                (SegmentStatus.RECORDING.value, SegmentStatus.FAILED.value)
            ),
        )
        .group_by(StreamSession.streamer_id)
    )).all()
    last_capture_by_streamer = {
        sid: _as_utc(ts) for sid, ts in capture_rows if ts is not None
    }

    recent_cutoff = now - timedelta(hours=24)
    failed_segment_rows = (await db.execute(
        select(
            Segment.id,
            Segment.error_message,
            Segment.created_at,
            StreamSession.streamer_id,
        )
        .select_from(Segment)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .where(
            StreamSession.streamer_id.in_(ids),
            Segment.status == SegmentStatus.FAILED.value,
            Segment.created_at >= recent_cutoff,
        )
    )).all()
    failed_capture_by_streamer: Dict[int, int] = {}
    failed_transcription_by_streamer: Dict[int, int] = {}
    for _seg_id, error_message, _created_at, sid in failed_segment_rows:
        if is_transcription_failure(error_message):
            failed_transcription_by_streamer[sid] = failed_transcription_by_streamer.get(sid, 0) + 1
        elif not is_render_swept_failure(error_message):
            failed_capture_by_streamer[sid] = failed_capture_by_streamer.get(sid, 0) + 1

    render_rows = (await db.execute(
        select(
            Candidate.render_error,
            Candidate.render_failed_at,
            StreamSession.streamer_id,
        )
        .select_from(Candidate)
        .join(Segment, Candidate.segment_id == Segment.id)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .where(
            StreamSession.streamer_id.in_(ids),
            Candidate.render_error.isnot(None),
            Candidate.render_failed_at.isnot(None),
            Candidate.render_failed_at >= recent_cutoff,
        )
    )).all()
    failed_render_by_streamer: Dict[int, int] = {}
    for _error, _failed_at, sid in render_rows:
        failed_render_by_streamer[sid] = failed_render_by_streamer.get(sid, 0) + 1

    stalled_rows = await _stalled_capture_rows(db, list(streamers), now)
    stalled_ids = {row["streamer_id"] for row in stalled_rows}

    per_streamer: List[Dict[str, Any]] = []
    last_capture_times: List[datetime] = []
    for streamer in streamers:
        active_session = active_by_streamer.get(streamer.id)
        is_live = streamer.live_status == StreamerStatus.LIVE.value
        recording_segments = recording_by_streamer.get(streamer.id, 0)
        stalled = streamer.id in stalled_ids
        # A stalled capture is reported as a problem, not as actively recording.
        recording = (not stalled) and (active_session is not None or recording_segments > 0)
        processing = processing_by_streamer.get(streamer.id, 0)
        clips_ready = clips_by_streamer.get(streamer.id, 0)
        last_capture = last_capture_by_streamer.get(streamer.id)
        if last_capture is not None:
            last_capture_times.append(last_capture)
        failed_captures = failed_capture_by_streamer.get(streamer.id, 0)
        failed_transcriptions = failed_transcription_by_streamer.get(streamer.id, 0)
        failed_renders = failed_render_by_streamer.get(streamer.id, 0)
        per_streamer.append({
            "streamer_id": streamer.id,
            "display_name": streamer.display_name,
            "platform": streamer.platform,
            "live_status": "live" if is_live else "offline",
            "recording": recording,
            "recording_since": (
                _as_utc(active_session.started_at).isoformat()
                if active_session and active_session.started_at else None
            ),
            "processing_segments": processing,
            "clips_ready": clips_ready,
            "stalled": stalled,
            "failed_captures": failed_captures,
            "failed_transcriptions": failed_transcriptions,
            "failed_renders": failed_renders,
            "failed_or_stalled": bool(
                stalled or failed_captures or failed_transcriptions or failed_renders
            ),
            "last_capture_at": last_capture.isoformat() if last_capture else None,
        })

    live_count = sum(1 for row in per_streamer if row["live_status"] == "live")
    recording_count = sum(1 for row in per_streamer if row["recording"])
    processing_total = sum(row["processing_segments"] for row in per_streamer)
    clips_ready_total = sum(row["clips_ready"] for row in per_streamer)
    failed_captures_total = sum(row["failed_captures"] for row in per_streamer)
    failed_transcriptions_total = sum(row["failed_transcriptions"] for row in per_streamer)
    failed_renders_total = sum(row["failed_renders"] for row in per_streamer)
    stalled_total = sum(1 for row in per_streamer if row["stalled"])
    failed_or_stalled_total = (
        stalled_total
        + failed_captures_total
        + failed_transcriptions_total
        + failed_renders_total
    )
    last_successful = max(last_capture_times) if last_capture_times else None

    return {
        "generated_at": now.isoformat(),
        "status": "attention" if failed_or_stalled_total else "operational",
        "streamers_total": len(per_streamer),
        "live_streamers": live_count,
        "offline_streamers": len(per_streamer) - live_count,
        "recording_streamers": recording_count,
        "processing_segments": processing_total,
        "clips_ready": clips_ready_total,
        "stalled_captures": stalled_total,
        "failed_captures": failed_captures_total,
        "failed_transcriptions": failed_transcriptions_total,
        "failed_renders": failed_renders_total,
        "failed_or_stalled": failed_or_stalled_total,
        "last_successful_capture_at": last_successful.isoformat() if last_successful else None,
        "streamers": per_streamer,
    }


def _empty_status(now: datetime) -> Dict[str, Any]:
    return {
        "generated_at": now.isoformat(),
        "status": "operational",
        "streamers_total": 0,
        "live_streamers": 0,
        "offline_streamers": 0,
        "recording_streamers": 0,
        "processing_segments": 0,
        "clips_ready": 0,
        "stalled_captures": 0,
        "failed_captures": 0,
        "failed_transcriptions": 0,
        "failed_renders": 0,
        "failed_or_stalled": 0,
        "last_successful_capture_at": None,
        "streamers": [],
    }


async def get_failure_queue(db: AsyncSession) -> Dict[str, Any]:
    """One admin view of stalled captures, failed transcriptions and failed renders."""
    now = datetime.now(timezone.utc)
    streamers = (await db.execute(
        select(Streamer).where(Streamer.is_monitored == True)  # noqa: E712
    )).scalars().all()
    stalled_captures = await _stalled_capture_rows(db, list(streamers), now)

    failed_rows = (await db.execute(
        select(
            Segment.id,
            Segment.error_message,
            Segment.created_at,
            StreamSession.id,
            StreamSession.streamer_id,
            Streamer.display_name,
            Streamer.platform,
        )
        .select_from(Segment)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .join(Streamer, StreamSession.streamer_id == Streamer.id)
        .where(Segment.status == SegmentStatus.FAILED.value)
        .order_by(Segment.created_at.desc())
        .limit(200)
    )).all()

    failed_captures: List[Dict[str, Any]] = []
    failed_transcriptions: List[Dict[str, Any]] = []
    for seg_id, error_message, created_at, session_id, streamer_id, streamer_name, platform in failed_rows:
        item = {
            "segment_id": seg_id,
            "session_id": session_id,
            "streamer_id": streamer_id,
            "streamer_name": streamer_name,
            "platform": platform,
            "error_message": error_message or "No error message recorded.",
            "created_at": _as_utc(created_at).isoformat() if created_at else None,
        }
        if is_transcription_failure(error_message):
            if len(failed_transcriptions) < 40:
                failed_transcriptions.append(item)
        elif is_render_swept_failure(error_message):
            # Shown under failed renders so the same event is not listed twice.
            continue
        elif len(failed_captures) < 40:
            failed_captures.append(item)

    render_rows = (await db.execute(
        select(
            Candidate.id,
            Candidate.segment_id,
            Candidate.status,
            Candidate.render_error,
            Candidate.render_failed_at,
            Candidate.render_attempts,
            Streamer.id,
            Streamer.display_name,
            Streamer.platform,
        )
        .select_from(Candidate)
        .join(Segment, Candidate.segment_id == Segment.id)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .join(Streamer, StreamSession.streamer_id == Streamer.id)
        .where(Candidate.render_error.isnot(None))
        .order_by(Candidate.render_failed_at.desc())
        .limit(40)
    )).all()
    failed_renders = [
        {
            "candidate_id": cand_id,
            "segment_id": segment_id,
            "status": status,
            "retired": status == CandidateStatus.REJECTED.value,
            "streamer_id": streamer_id,
            "streamer_name": streamer_name,
            "platform": platform,
            "error_message": error_message or "Render failed.",
            "failed_at": _as_utc(failed_at).isoformat() if failed_at else None,
            "attempts": int(attempts or 0),
        }
        for (
            cand_id, segment_id, status, error_message, failed_at, attempts,
            streamer_id, streamer_name, platform,
        ) in render_rows
    ]

    return {
        "generated_at": now.isoformat(),
        "stalled_captures": stalled_captures,
        "failed_captures": failed_captures,
        "failed_transcriptions": failed_transcriptions,
        "failed_renders": failed_renders,
    }


async def get_status_notice(db: AsyncSession) -> Dict[str, Any]:
    row = (await db.execute(
        select(SystemConfig).where(SystemConfig.key == STATUS_NOTICE_KEY)
    )).scalar_one_or_none()
    if not row:
        return {"note": "", "updated_at": None}
    updated = _as_utc(row.updated_at)
    return {
        "note": row.value or "",
        "updated_at": updated.isoformat() if updated else None,
    }


async def set_status_notice(db: AsyncSession, note: str) -> Dict[str, Any]:
    clean = (note or "").strip()
    now = datetime.now(timezone.utc)
    row = (await db.execute(
        select(SystemConfig).where(SystemConfig.key == STATUS_NOTICE_KEY)
    )).scalar_one_or_none()
    if row:
        row.value = clean
        row.updated_at = now
    else:
        db.add(SystemConfig(key=STATUS_NOTICE_KEY, value=clean, updated_at=now))
    await db.commit()
    return {"note": clean, "updated_at": now.isoformat()}
