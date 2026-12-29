"""
Live scratch segment search, streaming, and MP4 download endpoints.

Lets users search recent segments (still on scratch disk before TTL cleanup)
by what was said in their transcript, preview them in the browser, or download
single/stitched MP4s without touching the live capture pipeline.
"""
import asyncio
import logging
import os
import re
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from apps.api.auth import (
    ensure_paid_segments_access,
    ensure_streamer_access,
    get_allowed_streamer_ids,
    get_current_user,
    require_current_user,
    resolve_user_from_token_str,
    user_has_current_access,
)
from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import AuditEvent, Clip, Segment, StreamSession, Streamer, Transcript, User
from packages.shared.enums import ClipLayout
from packages.shared.schemas import ClipResponse

logger = logging.getLogger("api.segments")

router = APIRouter(prefix="/api/segments", tags=["segments"])

PREVIEW_TTL_SECONDS = 1800  # 30 minutes


class SegmentSearchItem(BaseModel):
    id: int
    session_id: int
    sequence_num: int
    streamer_id: int
    streamer_name: str
    streamer_handle: str
    start_time: datetime
    end_time: Optional[datetime] = None
    duration_seconds: float
    status: str
    disk_bytes: int
    transcript_text: str = ""
    snippet: str = ""
    match_offset_sec: Optional[float] = None
    on_disk: bool = True


class MergedDownloadRequest(BaseModel):
    segment_ids: List[int] = Field(..., min_length=1, max_length=6)


class ManualClipRequest(BaseModel):
    """A hand-picked window inside one scratch segment."""

    start_sec: float = Field(..., ge=0.0)
    end_sec: float = Field(..., gt=0.0)
    headline: str = Field(default="", max_length=300)
    layout: Optional[str] = None


def _preview_dir() -> Path:
    d = Path(settings.SCRATCH_DIR) / "_segment_preview"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cleanup_old_previews(preview_dir: Path) -> None:
    cutoff = time.time() - PREVIEW_TTL_SECONDS
    try:
        for entry in preview_dir.iterdir():
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
    except Exception:
        pass


def _find_match_snippet_and_offset(
    text: str,
    words_json: Optional[list],
    query: str,
) -> tuple[str, Optional[float]]:
    if not text:
        return "", None
    q = (query or "").strip()
    if not q:
        snippet = text[:220] + ("..." if len(text) > 220 else "")
        return snippet, None

    terms = [t for t in re.split(r"\s+", q) if t]
    lower = text.lower()
    idx = lower.find(q.lower())
    if idx < 0 and terms:
        for term in terms:
            pos = lower.find(term.lower())
            if pos >= 0:
                idx = pos
                break
    if idx >= 0:
        start = max(0, idx - 70)
        end = min(len(text), idx + 150)
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(text) else ""
        snippet = f"{prefix}{text[start:end].strip()}{suffix}"
    else:
        snippet = text[:220] + ("..." if len(text) > 220 else "")

    offset_sec: Optional[float] = None
    if isinstance(words_json, list) and words_json and terms:
        first_term = terms[0].lower().strip(".,!?\"'")
        for w in words_json:
            if not isinstance(w, dict):
                continue
            word_val = str(w.get("word") or w.get("punctuated_word") or "").lower().strip(".,!?\"'")
            if first_term and first_term in word_val:
                start_val = w.get("start")
                if isinstance(start_val, (int, float)):
                    offset_sec = max(0.0, float(start_val) - 1.5)
                    break

    return snippet, offset_sec


async def _run_ffmpeg(args: List[str]) -> None:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        err = (stderr or b"").decode("utf-8", errors="ignore")[-400:]
        raise HTTPException(status_code=500, detail=f"Video remux failed: {err}")


async def _ensure_mp4_preview(seg: Segment) -> Path:
    src = Path(seg.file_path)
    if not src.exists():
        raise HTTPException(status_code=404, detail="Segment file is no longer on scratch disk")

    preview_dir = _preview_dir()
    _cleanup_old_previews(preview_dir)
    mtime_tag = int(src.stat().st_mtime)
    out_path = preview_dir / f"seg_{seg.id}_{mtime_tag}.mp4"
    if out_path.exists() and out_path.stat().st_size > 0:
        return out_path

    tmp_path = preview_dir / f"seg_{seg.id}_{secrets.token_hex(4)}.tmp.mp4"
    await _run_ffmpeg([
        "-y",
        "-i", str(src),
        "-c", "copy",
        "-movflags", "+faststart",
        str(tmp_path),
    ])
    os.replace(tmp_path, out_path)
    return out_path


async def _resolve_media_user(
    token: Optional[str],
    header_user: Optional[User],
    db: AsyncSession,
) -> User:
    if header_user is not None:
        if not header_user.is_active:
            raise HTTPException(status_code=401, detail="Not authenticated")
        if not await user_has_current_access(db, header_user):
            raise HTTPException(
                status_code=403,
                detail="This trial has ended. Ask your administrator for continued access.",
            )
        return header_user
    if token:
        user = await resolve_user_from_token_str(token, db)
        if user is not None:
            return user
    raise HTTPException(status_code=401, detail="Not authenticated")


@router.get("/search", response_model=List[SegmentSearchItem])
async def search_segments(
    q: Optional[str] = Query(None, max_length=200),
    streamer_id: Optional[int] = Query(None),
    limit: int = Query(40, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    await ensure_paid_segments_access(db, user)
    allowed = await get_allowed_streamer_ids(user, db)

    stmt = (
        select(Segment, StreamSession, Streamer, Transcript)
        .join(StreamSession, Segment.session_id == StreamSession.id)
        .join(Streamer, StreamSession.streamer_id == Streamer.id)
        .outerjoin(Transcript, Transcript.segment_id == Segment.id)
        .where(Segment.status != "deleted")
        .order_by(Segment.start_time.desc())
    )

    if allowed is not None:
        if not allowed:
            return []
        stmt = stmt.where(StreamSession.streamer_id.in_(allowed))

    if streamer_id is not None:
        if allowed is not None and streamer_id not in allowed:
            raise HTTPException(status_code=403, detail="Access denied for this streamer")
        stmt = stmt.where(StreamSession.streamer_id == streamer_id)

    query_str = (q or "").strip()
    if query_str:
        terms = [t for t in re.split(r"\s+", query_str) if t]
        if terms:
            stmt = stmt.where(
                and_(*(Transcript.text.ilike(f"%{term}%") for term in terms))
            )

    # Fetch extra rows so we still return `limit` items after checking disk presence.
    stmt = stmt.limit(limit * 3)
    rows = (await db.execute(stmt)).all()

    items: List[SegmentSearchItem] = []
    for seg, _sess, streamer, transcript in rows:
        on_disk = bool(seg.file_path and os.path.exists(seg.file_path))
        if not on_disk:
            continue
        text = transcript.text if transcript and transcript.text else ""
        words = transcript.words_json if transcript else None
        snippet, match_offset = _find_match_snippet_and_offset(text, words, query_str)
        items.append(
            SegmentSearchItem(
                id=seg.id,
                session_id=seg.session_id,
                sequence_num=seg.sequence_num,
                streamer_id=streamer.id,
                streamer_name=streamer.display_name or streamer.channel_id,
                streamer_handle=streamer.channel_id,
                start_time=seg.start_time,
                end_time=seg.end_time,
                duration_seconds=float(seg.duration_seconds or 0.0),
                status=seg.status,
                disk_bytes=int(seg.disk_bytes or 0),
                transcript_text=text,
                snippet=snippet,
                match_offset_sec=match_offset,
                on_disk=True,
            )
        )
        if len(items) >= limit:
            break

    return items


@router.post("/{segment_id}/manual-clip", response_model=ClipResponse, status_code=201)
async def create_manual_clip(
    segment_id: int,
    body: ManualClipRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    """
    Cut a clip from a hand-picked window of one segment.

    The resulting clip is saved as a normal per-streamer clip, so it appears in
    that streamer's shared collection for every clipper with access — not only
    the person who cut it.
    """
    await ensure_paid_segments_access(db, user)
    row = (
        await db.execute(
            select(Segment, StreamSession)
            .join(StreamSession, Segment.session_id == StreamSession.id)
            .where(Segment.id == segment_id)
        )
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Segment not found")
    _seg, sess = row
    await ensure_streamer_access(user, sess.streamer_id, db)

    start = float(body.start_sec)
    end = float(body.end_sec)
    if end <= start:
        raise HTTPException(status_code=400, detail="The clip end must come after its start.")
    if end - start < float(settings.MIN_CLIP_SECONDS):
        raise HTTPException(
            status_code=400,
            detail=f"Pick at least {int(settings.MIN_CLIP_SECONDS)} seconds so the clip has room to breathe.",
        )
    if end - start > float(settings.MAX_CLIP_SECONDS):
        raise HTTPException(
            status_code=400,
            detail=f"Clips are capped at {int(settings.MAX_CLIP_SECONDS)} seconds.",
        )

    requested_layout = (body.layout or "").strip().lower() or None
    valid_layouts = {l.value for l in ClipLayout}
    if requested_layout and requested_layout not in valid_layouts:
        raise HTTPException(status_code=400, detail="Unknown clip layout.")

    from workers.render_worker import render_worker

    clip = await render_worker.create_manual_clip(
        segment_id=segment_id,
        start_sec=start,
        end_sec=end,
        headline=body.headline,
        layout=requested_layout,
        created_by=user.username,
    )
    if clip is None:
        raise HTTPException(
            status_code=409,
            detail="This segment could not be cut. It may have been cleaned up since it was listed.",
        )

    db.add(AuditEvent(
        actor=user.username,
        action="manual_clip",
        target_type="clip",
        target_id=str(clip.id),
        details_json={
            "segment_id": segment_id,
            "start_sec": round(start, 2),
            "end_sec": round(end, 2),
            "layout": clip.clip_layout,
        },
    ))
    await db.commit()

    from apps.api.routes.clips import enrich_clip_urls
    return enrich_clip_urls(clip)


@router.get("/{segment_id}/stream")
async def stream_segment(
    segment_id: int,
    token: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    header_user: Optional[User] = Depends(get_current_user),
):
    user = await _resolve_media_user(token, header_user, db)
    await ensure_paid_segments_access(db, user)
    row = (
        await db.execute(
            select(Segment, StreamSession)
            .join(StreamSession, Segment.session_id == StreamSession.id)
            .where(Segment.id == segment_id)
        )
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Segment not found")
    seg, sess = row
    await ensure_streamer_access(user, sess.streamer_id, db)

    mp4_path = await _ensure_mp4_preview(seg)
    return FileResponse(path=str(mp4_path), media_type="video/mp4")


@router.get("/{segment_id}/download")
async def download_segment(
    segment_id: int,
    token: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    header_user: Optional[User] = Depends(get_current_user),
):
    user = await _resolve_media_user(token, header_user, db)
    await ensure_paid_segments_access(db, user)
    row = (
        await db.execute(
            select(Segment, StreamSession, Streamer)
            .join(StreamSession, Segment.session_id == StreamSession.id)
            .join(Streamer, StreamSession.streamer_id == Streamer.id)
            .where(Segment.id == segment_id)
        )
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Segment not found")
    seg, sess, streamer = row
    await ensure_streamer_access(user, sess.streamer_id, db)

    mp4_path = await _ensure_mp4_preview(seg)
    safe_handle = re.sub(r"[^a-zA-Z0-9_-]", "_", streamer.channel_id or "streamer")
    filename = f"{safe_handle}_seg_{seg.sequence_num}.mp4"
    return FileResponse(
        path=str(mp4_path),
        media_type="video/mp4",
        filename=filename,
        content_disposition_type="attachment",
    )


@router.post("/download-merged")
async def download_merged_segments(
    body: MergedDownloadRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    await ensure_paid_segments_access(db, user)
    unique_ids = list(dict.fromkeys(body.segment_ids))
    rows = (
        await db.execute(
            select(Segment, StreamSession, Streamer)
            .join(StreamSession, Segment.session_id == StreamSession.id)
            .join(Streamer, StreamSession.streamer_id == Streamer.id)
            .where(Segment.id.in_(unique_ids))
            .order_by(Segment.start_time.asc(), Segment.sequence_num.asc())
        )
    ).all()

    if not rows:
        raise HTTPException(status_code=404, detail="No matching segments found")

    for seg, sess, _streamer in rows:
        await ensure_streamer_access(user, sess.streamer_id, db)
        if not seg.file_path or not os.path.exists(seg.file_path):
            raise HTTPException(
                status_code=404,
                detail=f"Segment #{seg.sequence_num} is no longer on scratch disk",
            )

    preview_dir = _preview_dir()
    tag = secrets.token_hex(4)
    list_path = preview_dir / f"concat_{user.id}_{tag}.txt"
    out_path = preview_dir / f"merged_{user.id}_{tag}.mp4"

    lines = []
    for seg, _sess, _streamer in rows:
        escaped = str(Path(seg.file_path).resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_path.write_text("\n".join(lines), encoding="utf-8")

    try:
        await _run_ffmpeg([
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_path),
            "-c", "copy",
            "-movflags", "+faststart",
            str(out_path),
        ])
    finally:
        list_path.unlink(missing_ok=True)

    first_streamer = rows[0][2]
    safe_handle = re.sub(r"[^a-zA-Z0-9_-]", "_", first_streamer.channel_id or "streamer")
    filename = f"{safe_handle}_merged_{len(rows)}_segments.mp4"
    return FileResponse(
        path=str(out_path),
        media_type="video/mp4",
        filename=filename,
        content_disposition_type="attachment",
        background=BackgroundTask(out_path.unlink, missing_ok=True),
    )
