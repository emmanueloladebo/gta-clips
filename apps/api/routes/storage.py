"""
Storage metrics, R2 budget tracking, and retention cleanup endpoints.
"""
import asyncio
import shutil
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import AuditEvent, User
from packages.shared.schemas import StorageUsageResponse
from packages.shared.storage import storage_manager
from apps.api.auth import require_admin_user
from workers.cleanup_worker import cleanup_worker

router = APIRouter(prefix="/api/storage", tags=["storage"])


def _collect_storage_usage():
    """Blocking storage measurements, run off the API event loop.

    Listing R2 and walking the scratch directory are network/disk operations;
    doing them directly inside an async handler stalls every other request in
    the single API process.
    """
    r2_used, r2_count = storage_manager.get_r2_usage()
    scratch_used, scratch_limit = storage_manager.get_scratch_usage()
    try:
        disk = shutil.disk_usage(str(storage_manager.scratch_dir))
        scratch_disk_total, scratch_disk_free = disk.total, disk.free
    except OSError:
        scratch_disk_total, scratch_disk_free = 0, 0
    return r2_used, r2_count, scratch_used, scratch_limit, scratch_disk_total, scratch_disk_free


@router.get("/usage", response_model=StorageUsageResponse)
async def get_storage_usage(user: User = Depends(require_admin_user)):
    """R2 and scratch capacity. Operator data, not clipper-facing."""
    (
        r2_used,
        r2_count,
        scratch_used,
        scratch_limit,
        scratch_disk_total,
        scratch_disk_free,
    ) = await asyncio.to_thread(_collect_storage_usage)

    return StorageUsageResponse(
        r2_used_bytes=r2_used,
        r2_soft_limit_bytes=settings.R2_SOFT_LIMIT_BYTES,
        r2_hard_limit_bytes=settings.R2_HARD_LIMIT_BYTES,
        r2_soft_limit_exceeded=r2_used >= settings.R2_SOFT_LIMIT_BYTES,
        r2_hard_limit_exceeded=r2_used >= settings.R2_HARD_LIMIT_BYTES,
        r2_object_count=r2_count,
        scratch_used_bytes=scratch_used,
        scratch_limit_bytes=scratch_limit,
        scratch_limit_exceeded=scratch_used >= scratch_limit,
        media_ttl_hours=settings.MEDIA_TTL_HOURS,
        raw_ttl_hours=settings.RAW_SEGMENT_TTL_HOURS,
        scratch_disk_total_bytes=scratch_disk_total,
        scratch_disk_free_bytes=scratch_disk_free,
    )


@router.post("/cleanup")
async def trigger_cleanup(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    """Manually invoke the retention cleanup cycle.

    Admin only: it deletes files, so it is not something a clipper account should
    be able to trigger.
    """
    result = await cleanup_worker.execute_retention_sweep()

    db.add(AuditEvent(
        actor=user.username,
        action="manual_cleanup",
        target_type="storage",
        details_json={
            "deleted_scratch_files": result.get("scratch_deleted_count", 0),
            "r2_deleted_count": result.get("r2_deleted_count", 0),
            "media_ttl_hours": settings.MEDIA_TTL_HOURS,
            "raw_ttl_hours": settings.RAW_SEGMENT_TTL_HOURS,
        },
    ))
    await db.commit()

    return {
        "status": "success",
        "deleted_scratch_files": result.get("scratch_deleted_count", 0),
        "r2_deleted_count": result.get("r2_deleted_count", 0),
        "result": result,
        "message": (
            f"Purged expired media: raw captures older than "
            f"{settings.RAW_SEGMENT_TTL_HOURS}h and clips/R2 older than "
            f"{settings.MEDIA_TTL_HOURS}h."
        ),
    }
