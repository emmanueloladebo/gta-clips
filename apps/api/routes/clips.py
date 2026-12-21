"""
Clip review, approval, and streaming endpoints.
"""
from datetime import datetime, timezone
from pathlib import Path
import re
import secrets
import time
import zipfile
from typing import Any, Dict, List, Optional, Sequence
import asyncio
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, RedirectResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import Clip, Candidate, Streamer, CreatorPermission, AuditEvent, User
from packages.shared.enums import ApprovalStatus, PermissionStatus, ClipLayout
from packages.shared.schemas import ClipResponse, ClipUpdate, ClipApprovalRequest, ClipReRenderRequest, BulkClipApproveRequest
from packages.shared.storage import storage_manager
from packages.shared import headline_learning
from packages.shared.activity import (
    record_event, CLIP_VIEWED, CLIP_DOWNLOADED, CLIP_APPROVED, CLIP_REJECTED,
)
from apps.api.auth import (
    require_current_user, require_admin_user, get_current_user,
    get_allowed_streamer_ids, ensure_streamer_access, resolve_user_from_token_str,
    user_has_current_access, require_media_auth,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/clips", tags=["clips"])

# Limit bulk re-renders to 1 sequential FFmpeg job at a time so a 2-vCPU server
# stays responsive for live stream capture and API requests.
_BULK_RENDER_SEMAPHORE = asyncio.Semaphore(1)
MAX_BULK_RERENDER = 10

# Bulk download builds one ZIP on the shared scratch volume. Files are stored
# uncompressed so every MP4 is byte-for-byte the rendered clip; the cap just
# stops one click from copying a whole day of media at once.
MAX_BULK_DOWNLOAD_CLIPS = 40
_BULK_EXPORT_TTL_SECONDS = 60 * 60

# Media caching. A clip's files are immutable for the lifetime of a given file:
# a re-render writes brand-new files and the frontend busts the URL with a ?v=
# token, so the browser can cache hard and stop re-downloading media on every
# poll/remount (a large driver of mobile data usage).
_MEDIA_CACHE_HEADERS = {"Cache-Control": "private, max-age=604800, immutable"}
# Layout previews change with headline edits; cache briefly and revalidate.
_PREVIEW_CACHE_HEADERS = {"Cache-Control": "private, max-age=300, must-revalidate"}


def _slugify(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()


def _clip_download_name(clip: Clip, streamer: Optional[Streamer]) -> str:
    """Filename used both for a single download and inside a bulk ZIP."""
    streamer_slug = _slugify(streamer.display_name if streamer else "clip") or "clip"
    title_slug = _slugify((clip.title or f"clip_{clip.id}")[:48])
    if title_slug:
        return f"{streamer_slug}_{clip.id}_{title_slug}.mp4"
    return f"{streamer_slug}_{clip.id}.mp4"


def _clip_local_media(clip: Clip) -> Optional[Path]:
    """The rendered MP4 on scratch, or None when only R2 still has a copy."""
    if clip.portrait_video_path:
        try:
            path = Path(clip.portrait_video_path)
            if path.is_file() and path.stat().st_size > 0:
                return path
        except OSError:
            pass
    if clip.candidate_id:
        scratch_clips_dir = Path(settings.SCRATCH_DIR) / "clips"
        try:
            candidates = sorted(scratch_clips_dir.glob(f"clip_cand_{clip.candidate_id}_*.mp4"), reverse=True)
        except OSError:
            candidates = []
        for match in candidates:
            try:
                if match.is_file() and match.stat().st_size > 0:
                    return match
            except OSError:
                continue
    return None


def _write_clip_zip(entries: Sequence[Dict[str, Any]], zip_path: Path, work_dir: Path) -> Dict[str, List[int]]:
    """Copy each clip into a stored (uncompressed) ZIP. Runs in a worker thread."""
    included: List[int] = []
    missing: List[int] = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for entry in entries:
            source = entry["path"]
            fetched: Optional[Path] = None
            if source is None and entry["r2_key"]:
                fetched = work_dir / f"r2_{entry['id']}_{secrets.token_hex(4)}.mp4"
                try:
                    storage_manager.s3.download_file(storage_manager.bucket, entry["r2_key"], str(fetched))
                    source = fetched
                except Exception:
                    logger.warning("Bulk download could not fetch clip %s from R2", entry["id"], exc_info=True)
                    source = None
            try:
                if source is None or not Path(source).is_file() or Path(source).stat().st_size == 0:
                    missing.append(entry["id"])
                    continue
                archive.write(source, arcname=entry["name"])
                included.append(entry["id"])
            finally:
                if fetched is not None:
                    fetched.unlink(missing_ok=True)
    return {"included": included, "missing": missing}


def _sweep_bulk_exports(directory: Path) -> None:
    """Remove ZIPs left behind by an interrupted download."""
    cutoff = time.time() - _BULK_EXPORT_TTL_SECONDS
    for path in directory.glob("clips_*.zip"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        except OSError:
            pass


def _downscaled_thumbnail(src: Path, width: int) -> Optional[Path]:
    """
    Build (and cache) a small JPEG thumbnail for grid views. Serves a ~320px-wide
    image instead of the full-size still, cutting thumbnail data by ~10x.
    """
    if width <= 0 or width >= 1080:
        return None
    cache_dir = Path(settings.SCRATCH_DIR) / "thumbs"
    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        sig = int(src.stat().st_mtime)
    except Exception:
        sig = 0
    out = cache_dir / f"{src.stem}_{sig}_{width}.jpg"
    if out.exists() and out.stat().st_size > 400:
        return out
    try:
        from PIL import Image
        with Image.open(src) as im:
            im = im.convert("RGB")
            new_h = max(1, int(im.height * (width / float(im.width))))
            im = im.resize((width, new_h), Image.LANCZOS)
            im.save(out, "JPEG", quality=72, optimize=True)
        if out.exists() and out.stat().st_size > 400:
            return out
    except Exception:
        return None
    return None



class BulkClipDeleteRequest(BaseModel):
    clip_ids: List[int] = Field(min_length=1, max_length=500)


class BulkClipReRenderRequest(BaseModel):
    clip_ids: List[int] = Field(min_length=1, max_length=MAX_BULK_RERENDER)
    layout: ClipLayout


async def _run_bulk_rerender_job(clip_ids: List[int], layout_value: str) -> None:
    """Process bulk layout re-renders sequentially in the background."""
    from workers.render_worker import render_worker
    from packages.shared.database import AsyncSessionLocal

    async with _BULK_RENDER_SEMAPHORE:
        for cid in clip_ids:
            try:
                async with AsyncSessionLocal() as db:
                    clip = (await db.execute(select(Clip).where(Clip.id == cid))).scalar_one_or_none()
                    if not clip:
                        continue
                    headline = clip.title
                await render_worker.re_render_clip(cid, headline, layout_value)
            except Exception as exc:
                logger.error(f"Bulk re-render failed for clip {cid}: {exc}")


def enrich_clip_urls(clip: Clip) -> Clip:
    """Populate fresh presigned URLs for video and thumbnail preview."""
    if clip.r2_key:
        try:
            clip.r2_url = storage_manager.generate_presigned_url(clip.r2_key, expires_in_seconds=3600)
        except Exception:
            pass
    if clip.r2_thumbnail_key:
        try:
            clip.r2_thumbnail_url = storage_manager.generate_presigned_url(clip.r2_thumbnail_key, expires_in_seconds=3600)
        except Exception:
            pass
    return clip


@router.get("", response_model=List[ClipResponse])
async def list_clips(
    approval_status: Optional[str] = None,
    streamer_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    stmt = select(Clip).order_by(Clip.id.desc())
    allowed = await get_allowed_streamer_ids(user, db)
    if allowed is not None:
        if not allowed:
            return []
        stmt = stmt.where(Clip.streamer_id.in_(allowed))
    if approval_status:
        stmt = stmt.where(Clip.approval_status == approval_status)
    if streamer_id:
        if allowed is not None and streamer_id not in allowed:
            raise HTTPException(status_code=403, detail="You do not have access to this streamer")
        stmt = stmt.where(Clip.streamer_id == streamer_id)

    result = await db.execute(stmt)
    clips = result.scalars().all()
    cand_ids = [c.candidate_id for c in clips if c.candidate_id]
    cand_meta: Dict[int, Dict[str, Any]] = {}
    if cand_ids:
        cand_rows = (
            await db.execute(select(Candidate.id, Candidate.safety_flags).where(Candidate.id.in_(cand_ids)))
        ).all()
        for cid, sf in cand_rows:
            if isinstance(sf, dict):
                cand_meta[cid] = sf

    enriched = []
    for c in clips:
        clip_obj = enrich_clip_urls(c)
        sf = cand_meta.get(c.candidate_id or -1, {})
        hook_s = sf.get("hook_score")
        audio_s = sf.get("audio_clarity_score")
        pacing_s = sf.get("pacing_score")
        ready_s = sf.get("ready_to_post_score")
        if hook_s is None:
            hook_s = float(c.excitement_score or c.score or 80.0)
        if audio_s is None:
            audio_s = float(c.clarity_score or c.score or 80.0)
        if pacing_s is None:
            dur = float(c.duration_seconds or 0.0)
            pacing_s = 92.0 if 35.0 <= dur <= 90.0 else (80.0 if 25.0 <= dur <= 110.0 else 68.0)
        if ready_s is None:
            ready_s = round((0.40 * float(hook_s)) + (0.30 * float(audio_s)) + (0.30 * float(pacing_s)), 1)
        setattr(clip_obj, "headline_options", sf.get("headline_options") or [])
        setattr(clip_obj, "hook_score", round(float(hook_s), 1))
        setattr(clip_obj, "audio_clarity_score", round(float(audio_s), 1))
        setattr(clip_obj, "pacing_score", round(float(pacing_s), 1))
        setattr(clip_obj, "ready_to_post_score", round(float(ready_s), 1))
        enriched.append(clip_obj)
    return enriched


@router.delete("/bulk")
async def delete_clips(
    payload: BulkClipDeleteRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user),
) -> Dict[str, Any]:
    """Permanently delete selected clips and their local/R2 media."""
    requested_ids = list(dict.fromkeys(payload.clip_ids))
    stmt = select(Clip).options(selectinload(Clip.publish_jobs)).where(Clip.id.in_(requested_ids))
    clips = (await db.execute(stmt)).scalars().all()
    found_ids = {clip.id for clip in clips}
    not_found_ids = [clip_id for clip_id in requested_ids if clip_id not in found_ids]

    for clip in clips:
        media_cleanup = await asyncio.to_thread(storage_manager.cleanup_clip_media, clip)
        db.add(AuditEvent(
            actor=user.username,
            action="delete_clip",
            target_type="clip",
            target_id=str(clip.id),
            details_json={
                "title": clip.title,
                "media_cleanup": media_cleanup,
            },
        ))
        await db.delete(clip)

    await db.commit()
    return {
        "deleted_count": len(clips),
        "deleted_ids": [clip.id for clip in clips],
        "not_found_ids": not_found_ids,
    }


@router.post("/bulk-approve")
async def bulk_approve_clips(
    payload: BulkClipApproveRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
) -> Dict[str, Any]:
    """
    Approve several reviewed clips in one action.

    Permission is checked once per streamer, not once per clip: approving a
    day's queue should not make the same query thirty times. A clip whose
    creator has no granted permission is skipped and reported back rather than
    failing the whole batch.
    """
    requested_ids = list(dict.fromkeys(payload.clip_ids))
    clips = (
        await db.execute(select(Clip).where(Clip.id.in_(requested_ids)))
    ).scalars().all()
    found_ids = {clip.id for clip in clips}

    permitted_streamers: Dict[int, bool] = {}
    approved_ids: List[int] = []
    blocked_ids: List[int] = []

    for clip in clips:
        await ensure_streamer_access(user, clip.streamer_id, db)

        if clip.streamer_id not in permitted_streamers:
            perm = (
                await db.execute(
                    select(CreatorPermission).where(
                        (CreatorPermission.streamer_id == clip.streamer_id)
                        & (CreatorPermission.permission_status == PermissionStatus.GRANTED.value)
                    )
                )
            ).scalars().first()
            permitted_streamers[clip.streamer_id] = perm is not None

        if not permitted_streamers[clip.streamer_id]:
            blocked_ids.append(clip.id)
            continue

        clip.approval_status = ApprovalStatus.APPROVED.value
        approved_ids.append(clip.id)
        db.add(AuditEvent(
            actor=user.username,
            action="approve_clip",
            target_type="clip",
            target_id=str(clip.id),
            details_json={"title": clip.title, "streamer_id": clip.streamer_id, "bulk": True},
        ))

    await db.commit()

    for clip_id in approved_ids:
        await record_event(
            CLIP_APPROVED, user=user, target_type="clip", target_id=clip_id,
            request=request, metadata={"bulk": True},
        )

    return {
        "approved_count": len(approved_ids),
        "approved_ids": approved_ids,
        "blocked_ids": blocked_ids,
        "not_found_ids": [clip_id for clip_id in requested_ids if clip_id not in found_ids],
    }


@router.post("/bulk-re-render", status_code=status.HTTP_202_ACCEPTED)
async def bulk_re_render_clips(
    payload: BulkClipReRenderRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
) -> Dict[str, Any]:
    """
    Queue up to 10 clips to re-render into a new layout sequentially in the background.
    Returns 202 immediately so the server/proxy never times out on multi-clip batches.
    """
    requested_ids = list(dict.fromkeys(payload.clip_ids))
    if len(requested_ids) > MAX_BULK_RERENDER:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can re-render up to {MAX_BULK_RERENDER} clips at once.",
        )

    clips = (await db.execute(select(Clip).where(Clip.id.in_(requested_ids)))).scalars().all()
    if not clips:
        raise HTTPException(status_code=404, detail="No matching clips found")

    for clip in clips:
        await ensure_streamer_access(user, clip.streamer_id, db)

    queued_ids = [clip.id for clip in clips]
    asyncio.create_task(_run_bulk_rerender_job(queued_ids, payload.layout.value))

    db.add(AuditEvent(
        actor=user.username,
        action="bulk_re_render_clips",
        target_type="clip",
        target_id=",".join(str(cid) for cid in queued_ids),
        details_json={"clip_ids": queued_ids, "layout": payload.layout.value},
    ))
    await db.commit()

    return {
        "queued_count": len(queued_ids),
        "clip_ids": queued_ids,
        "layout": payload.layout.value,
        "message": f"Queued {len(queued_ids)} clips to re-render into {payload.layout.value}.",
    }


@router.get("/bulk/download")
async def bulk_download_clips(
    request: Request,
    ids: str = Query("", description="Comma-separated clip ids"),
    db: AsyncSession = Depends(get_db),
):
    """Download several clips as one ZIP, each file at full rendered quality.

    Stored, not re-encoded: every MP4 is the clip's rendered master, copied
    byte-for-byte, so picture quality is unchanged.
    """
    user = await require_media_auth(request, db)
    if not await user_has_current_access(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This trial has ended. Ask your administrator for continued access.",
        )

    requested_ids: List[int] = []
    for raw in ids.split(","):
        raw = raw.strip()
        if not raw:
            continue
        if not raw.isdigit():
            raise HTTPException(status_code=400, detail="Clip ids must be whole numbers")
        clip_id = int(raw)
        if clip_id not in requested_ids:
            requested_ids.append(clip_id)

    if not requested_ids:
        raise HTTPException(status_code=400, detail="Select at least one clip")
    if len(requested_ids) > MAX_BULK_DOWNLOAD_CLIPS:
        raise HTTPException(
            status_code=400,
            detail=f"Download up to {MAX_BULK_DOWNLOAD_CLIPS} clips at a time",
        )

    clips = (
        await db.execute(select(Clip).where(Clip.id.in_(requested_ids)).order_by(Clip.id.desc()))
    ).scalars().all()
    if not clips:
        raise HTTPException(status_code=404, detail="Those clips are no longer available")

    allowed = await get_allowed_streamer_ids(user, db)
    if allowed is not None:
        blocked = [clip.id for clip in clips if clip.streamer_id not in allowed]
        if blocked:
            raise HTTPException(status_code=403, detail="You do not have access to one or more of those clips")

    streamer_ids = {clip.streamer_id for clip in clips}
    streamers = (
        await db.execute(select(Streamer).where(Streamer.id.in_(streamer_ids)))
    ).scalars().all()
    streamers_by_id = {streamer.id: streamer for streamer in streamers}

    entries: List[Dict[str, Any]] = [
        {
            "id": clip.id,
            "name": _clip_download_name(clip, streamers_by_id.get(clip.streamer_id)),
            "path": _clip_local_media(clip),
            "r2_key": clip.r2_key,
        }
        for clip in clips
    ]

    exports_dir = Path(settings.SCRATCH_DIR) / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    _sweep_bulk_exports(exports_dir)
    zip_path = exports_dir / f"clips_{user.id}_{int(time.time())}_{secrets.token_hex(4)}.zip"

    try:
        # Copying tens of megabytes per clip must not block the event loop that
        # is also serving live thumbnails and previews.
        result = await asyncio.to_thread(_write_clip_zip, entries, zip_path, exports_dir)
    except Exception:
        zip_path.unlink(missing_ok=True)
        logger.exception("Bulk download failed for user %s", user.id)
        raise HTTPException(status_code=500, detail="Could not build the download. Try fewer clips.")

    included: List[int] = result["included"]
    missing: List[int] = result["missing"]
    if not included:
        zip_path.unlink(missing_ok=True)
        raise HTTPException(status_code=404, detail="None of the selected clips have a video file right now")

    await record_event(
        CLIP_DOWNLOADED,
        user=user,
        target_type="clip",
        target_id=f"bulk:{len(included)}",
        metadata={
            "bulk": True,
            "clip_count": len(included),
            "clip_ids": included[:50],
            "missing_count": len(missing),
        },
        request=request,
    )
    if missing:
        logger.warning("Bulk download skipped clips with no media: %s", missing)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        filename=f"clips_{stamp}_{len(included)}.zip",
        content_disposition_type="attachment",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        background=BackgroundTask(zip_path.unlink, missing_ok=True),
    )


@router.get("/{clip_id}", response_model=ClipResponse)
async def get_clip(
    clip_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    stmt = select(Clip).where(Clip.id == clip_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    await ensure_streamer_access(user, clip.streamer_id, db)
    await record_event(
        CLIP_VIEWED,
        user=user,
        target_type="clip",
        target_id=clip.id,
        metadata={"streamer_id": clip.streamer_id},
        request=request,
    )
    return enrich_clip_urls(clip)


@router.post("/{clip_id}/view", status_code=status.HTTP_204_NO_CONTENT)
async def mark_clip_viewed(
    clip_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    """Record that a user opened / watched a clip.

    The frontend calls this when the user selects a clip in the review station
    or plays one in collections. It is a fire-and-forget POST so the UI stays
    responsive even if the write is slow.
    """
    clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
    if not clip:
        return
    await record_event(
        CLIP_VIEWED,
        user=user,
        target_type="clip",
        target_id=clip.id,
        metadata={"streamer_id": clip.streamer_id},
        request=request,
    )


@router.patch("/{clip_id}", response_model=ClipResponse)
async def update_clip(
    clip_id: int,
    payload: ClipUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    stmt = select(Clip).where(Clip.id == clip_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    await ensure_streamer_access(user, clip.streamer_id, db)

    if payload.title is not None:
        clip.title = payload.title
    if payload.description is not None:
        clip.description = payload.description
    if payload.tags is not None:
        clip.tags = payload.tags
    if payload.approval_status is not None:
        clip.approval_status = payload.approval_status.value

    await db.commit()
    await db.refresh(clip)
    return enrich_clip_urls(clip)


@router.post("/{clip_id}/review", response_model=ClipResponse)
async def review_clip(
    clip_id: int,
    payload: ClipApprovalRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    """
    Approve or reject a clip.
    Strict copyright check: if approved, verifies creator permission is granted.
    """
    stmt = select(Clip).where(Clip.id == clip_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    await ensure_streamer_access(user, clip.streamer_id, db)

    if payload.action == "approve":
        # Check creator permission
        perm_stmt = select(CreatorPermission).where(
            (CreatorPermission.streamer_id == clip.streamer_id) &
            (CreatorPermission.permission_status == PermissionStatus.GRANTED.value)
        )
        permission = (await db.execute(perm_stmt)).scalars().first()
        if not permission:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot approve clip: Creator permission is not granted for this streamer."
            )

        clip.approval_status = ApprovalStatus.APPROVED.value
        if payload.custom_title:
            clip.title = payload.custom_title
        if payload.custom_description:
            clip.description = payload.custom_description
        if payload.custom_tags:
            clip.tags = payload.custom_tags

        db.add(AuditEvent(
            actor=user.username,
            action="approve_clip",
            target_type="clip",
            target_id=str(clip.id),
            details_json={"title": clip.title, "streamer_id": clip.streamer_id}
        ))
    elif payload.action == "reject":
        clip.approval_status = ApprovalStatus.REJECTED.value
        reason = (payload.rejection_reason or "").strip() or None
        db.add(AuditEvent(
            actor=user.username,
            action="reject_clip",
            target_type="clip",
            target_id=str(clip.id),
            details_json={
                "title": clip.title,
                "streamer_id": clip.streamer_id,
                "candidate_id": clip.candidate_id,
                "rejection_reason": reason,
            }
        ))

    await db.commit()
    await db.refresh(clip)

    if payload.action == "approve":
        await record_event(
            CLIP_APPROVED, user=user, target_type="clip", target_id=clip.id,
            metadata={"streamer_id": clip.streamer_id}, request=request,
        )
    elif payload.action == "reject":
        await record_event(
            CLIP_REJECTED, user=user, target_type="clip", target_id=clip.id,
            metadata={"streamer_id": clip.streamer_id}, request=request,
        )

    return enrich_clip_urls(clip)


@router.post("/{clip_id}/re-render", response_model=ClipResponse)
async def re_render_clip_endpoint(
    clip_id: int,
    payload: ClipReRenderRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    """
    Re-render a clip with an edited headline and/or layout burned onto the video.
    Updates local scratch video, uploads fresh MP4 to Cloudflare R2, and refreshes preview URL.
    """
    existing_clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
    if not existing_clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    await ensure_streamer_access(user, existing_clip.streamer_id, db)

    # Snapshot the AI-authored headline/caption before re-render so a headline
    # change can be captured as a learning example.
    old_title = existing_clip.title or ""
    old_caption = existing_clip.description or ""

    from workers.render_worker import render_worker
    layout_value = payload.layout.value if payload.layout else None
    re_rendered = await render_worker.re_render_clip(clip_id, payload.headline, layout_value)
    if not re_rendered:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to re-render clip. Source video or segment may have expired or is missing."
        )

    # Re-query clip in the current route session to prevent detached session error
    stmt = select(Clip).where(Clip.id == clip_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    await ensure_streamer_access(user, clip.streamer_id, db)

    if payload.caption is not None:
        clip.description = payload.caption
    if payload.tags is not None:
        clip.tags = payload.tags

    # Learn from the operator's headline edit: store the AI draft vs. the final
    # headline together with the clip transcript so future generations improve.
    await headline_learning.capture_edit_for_clip(
        db,
        clip,
        old_headline=old_title,
        old_caption=old_caption,
        new_headline=payload.headline or "",
        new_caption=payload.caption,
        actor=user.username,
    )

    db.add(AuditEvent(
        actor=user.username,
        action="re_render_clip",
        target_type="clip",
        target_id=str(clip.id),
        details_json={"headline": payload.headline, "layout": layout_value}
    ))

    await db.commit()
    await db.refresh(clip)
    return enrich_clip_urls(clip)



@router.get("/{clip_id}/download")
async def download_clip_video(
    clip_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Download a clip MP4 as a file attachment.

    Authenticates via the media session cookie (set at login), falling back to
    Bearer header for API clients.
    """
    user = await require_media_auth(request, db)
    if not await user_has_current_access(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This trial has ended. Ask your administrator for continued access.",
        )

    clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    await ensure_streamer_access(user, clip.streamer_id, db)

    await record_event(
        CLIP_DOWNLOADED,
        user=user,
        target_type="clip",
        target_id=clip.id,
        metadata={"streamer_id": clip.streamer_id, "title": (clip.title or "")[:120]},
        request=request,
    )

    streamer = (await db.execute(select(Streamer).where(Streamer.id == clip.streamer_id))).scalar_one_or_none()
    download_name = _clip_download_name(clip, streamer)

    if clip.portrait_video_path:
        local_path = Path(clip.portrait_video_path)
        if local_path.exists():
            # Give each clipper a slightly different cut of the shared clip so two
            # people posting the same highlight do not upload identical videos.
            # Falls back to the shared master if a variant cannot be built.
            serve_path = local_path
            try:
                from workers.render_worker import render_worker
                variant = await render_worker.ensure_download_variant(clip.id, user.id)
                if variant and Path(variant).exists():
                    serve_path = Path(variant)
            except Exception:
                serve_path = local_path

            return FileResponse(
                path=str(serve_path),
                media_type="video/mp4",
                filename=download_name,
                content_disposition_type="attachment",
                headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
            )

    scratch_clips_dir = Path(settings.SCRATCH_DIR) / "clips"
    if clip.candidate_id:
        matching_files = sorted(list(scratch_clips_dir.glob(f"clip_cand_{clip.candidate_id}_*.mp4")), reverse=True)
        if matching_files and matching_files[0].exists():
            return FileResponse(
                path=str(matching_files[0]),
                media_type="video/mp4",
                filename=download_name,
                content_disposition_type="attachment",
                headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
            )

    if clip.r2_key:
        try:
            r2_url = storage_manager.generate_presigned_url(clip.r2_key, expires_in_seconds=3600)
            return RedirectResponse(url=r2_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to generate download link: {e}")

    raise HTTPException(status_code=404, detail="Clip video file not found")


@router.api_route("/{clip_id}/stream", methods=["GET", "HEAD"])
async def stream_clip_video(
    clip_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Stream clip video directly from local scratch disk (with HTTP 206 Partial Content range support)
    or redirect to Cloudflare R2 if local copy was purged.
    """
    await require_media_auth(request, db)
    stmt = select(Clip).where(Clip.id == clip_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    # 1. Check if local scratch video file exists at recorded path
    if clip.portrait_video_path:
        local_path = Path(clip.portrait_video_path)
        if local_path.exists():
            return FileResponse(
                path=str(local_path),
                media_type="video/mp4",
                content_disposition_type="inline",
                headers=_MEDIA_CACHE_HEADERS,
            )

    # 2. Check fallback in settings.SCRATCH_DIR / "clips"
    scratch_clips_dir = Path(settings.SCRATCH_DIR) / "clips"
    if clip.candidate_id:
        matching_files = sorted(list(scratch_clips_dir.glob(f"clip_cand_{clip.candidate_id}_*.mp4")), reverse=True)
        if matching_files and matching_files[0].exists():
            return FileResponse(
                path=str(matching_files[0]),
                media_type="video/mp4",
                content_disposition_type="inline",
                headers=_MEDIA_CACHE_HEADERS,
            )

    # 3. If local file not found, redirect to fresh presigned R2 URL
    if clip.r2_key:
        try:
            r2_url = storage_manager.generate_presigned_url(clip.r2_key, expires_in_seconds=3600)
            return RedirectResponse(url=r2_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to generate video stream: {e}")

    raise HTTPException(status_code=404, detail="Clip video file not found")


@router.api_route("/{clip_id}/preview", methods=["GET", "HEAD"])
async def stream_clip_preview(
    clip_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Stream the lightweight 540x960 playback proxy for in-app viewing, building it
    on first request. This is what the review player uses, cutting mobile data per
    view by roughly 6-8x versus the full master. Falls back to the full file when
    no local master is available.
    """
    await require_media_auth(request, db)
    stmt = select(Clip).where(Clip.id == clip_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    from workers.render_worker import render_worker
    proxy_path = None
    try:
        proxy_path = await render_worker.ensure_playback_proxy(clip_id)
    except Exception:
        proxy_path = None

    if proxy_path and Path(proxy_path).exists():
        return FileResponse(
            path=str(proxy_path),
            media_type="video/mp4",
            content_disposition_type="inline",
            headers=_MEDIA_CACHE_HEADERS,
        )

    # No local master to downscale from: fall back to the full-quality stream.
    return await stream_clip_video(clip_id, request, db)


@router.api_route("/{clip_id}/thumbnail", methods=["GET", "HEAD"])
async def stream_clip_thumbnail(
    clip_id: int,
    request: Request,
    w: Optional[int] = Query(None, ge=64, le=1024, description="Downscale thumbnail to this pixel width"),
    db: AsyncSession = Depends(get_db),
):
    """
    Serve thumbnail image directly from local scratch disk or redirect to R2.
    Pass ?w= to get a small grid-sized JPEG instead of the full-size still.
    """
    await require_media_auth(request, db)
    stmt = select(Clip).where(Clip.id == clip_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    if clip.thumbnail_path:
        local_path = Path(clip.thumbnail_path)
        if local_path.exists():
            served = _downscaled_thumbnail(local_path, w) if w else None
            return FileResponse(
                path=str(served or local_path),
                media_type="image/jpeg",
                content_disposition_type="inline",
                headers=_MEDIA_CACHE_HEADERS,
            )

    scratch_clips_dir = Path(settings.SCRATCH_DIR) / "clips"
    if clip.candidate_id:
        matching_files = sorted(list(scratch_clips_dir.glob(f"thumb_cand_{clip.candidate_id}_*.jpg")), reverse=True)
        if matching_files and matching_files[0].exists():
            served = _downscaled_thumbnail(matching_files[0], w) if w else None
            return FileResponse(
                path=str(served or matching_files[0]),
                media_type="image/jpeg",
                content_disposition_type="inline",
                headers=_MEDIA_CACHE_HEADERS,
            )

    if clip.r2_thumbnail_key:
        try:
            r2_url = storage_manager.generate_presigned_url(clip.r2_thumbnail_key, expires_in_seconds=3600)
            return RedirectResponse(url=r2_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
        except Exception:
            pass

    # The stored thumbnail file can be missing (older clips or interrupted
    # cleanup). Derive one from the local clip master instead of returning 404.
    from workers.render_worker import render_worker
    try:
        derived = await render_worker.ensure_thumbnail(clip_id)
    except Exception:
        derived = None
    if derived and Path(derived).exists():
        served = _downscaled_thumbnail(Path(derived), w) if w else None
        return FileResponse(
            path=str(served or derived),
            media_type="image/jpeg",
            content_disposition_type="inline",
            headers=_MEDIA_CACHE_HEADERS,
        )

    raise HTTPException(status_code=404, detail="Thumbnail not found")


@router.api_route("/{clip_id}/layout-preview/{layout}/frame", methods=["GET", "HEAD"])
async def clip_layout_preview_frame(
    clip_id: int,
    layout: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Fast still preview (540x960, or 960x540 for Default Switch) of a clip
    rendered in a specific layout.

    Powers the Review screen layout cards so the operator can see each framing
    before committing to a full-quality re-render.
    """
    await require_media_auth(request, db)
    from workers.render_worker import render_worker
    path = await render_worker.preview_layout_still(clip_id, layout)
    if not path or not Path(path).exists():
        raise HTTPException(status_code=404, detail="Layout preview not available")
    return FileResponse(
        path=str(path),
        media_type="image/jpeg",
        content_disposition_type="inline",
        headers=_PREVIEW_CACHE_HEADERS,
    )


@router.api_route("/{clip_id}/layout-preview/{layout}/clip", methods=["GET", "HEAD"])
async def clip_layout_preview_clip(
    clip_id: int,
    layout: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Short, low-resolution preview video of a clip in a specific layout."""
    await require_media_auth(request, db)
    from workers.render_worker import render_worker
    path = await render_worker.preview_layout_clip(clip_id, layout)
    if not path or not Path(path).exists():
        raise HTTPException(status_code=404, detail="Layout preview not available")
    return FileResponse(
        path=str(path),
        media_type="video/mp4",
        content_disposition_type="inline",
        headers=_PREVIEW_CACHE_HEADERS,
    )


@router.get("/mock-media/{file_path:path}")
async def serve_mock_media(file_path: str):
    """Serve mock media files locally when R2 credentials are not set."""
    base_dir = Path(settings.SCRATCH_DIR) / "mock_r2"
    target = (base_dir / file_path).resolve()
    if not target.is_relative_to(base_dir.resolve()) or not target.exists():
        raise HTTPException(status_code=404, detail="Media file not found")

    media_type = "video/mp4" if target.suffix == ".mp4" else "image/jpeg"
    return FileResponse(path=str(target), media_type=media_type)
