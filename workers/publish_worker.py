"""
Publish Worker: Auto-post evaluator and Zernio distribution orchestrator.
Enforces review-before-post by default, creator licensing checks,
and asynchronous status polling.
"""
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import Clip, CreatorPermission, DestinationAccount, PublishJob, AuditEvent
from packages.shared.enums import ApprovalStatus, PermissionStatus, PublishStatus
from packages.shared.storage import storage_manager
from packages.shared.zernio import zernio_adapter

logger = logging.getLogger("publish_worker")


class AutoPublishWorker:
    def __init__(self):
        self.adapter = zernio_adapter
        self.auto_post_enabled = settings.AUTO_POST_ENABLED

    async def evaluate_auto_post_queue(self) -> int:
        """
        If auto-post is enabled, queues approved clips from authorized creators.
        If auto-post is disabled (default), clips remain in pending_review.
        """
        if not self.auto_post_enabled:
            return 0

        queued_count = 0
        async with AsyncSessionLocal() as db:
            # Find approved clips not yet published
            stmt = select(Clip).where(
                (Clip.approval_status == ApprovalStatus.APPROVED.value) &
                (Clip.auto_post_eligible == True)
            )
            clips = (await db.execute(stmt)).scalars().all()

            # Find active destination accounts
            dest_stmt = select(DestinationAccount).where(
                (DestinationAccount.is_active == True) &
                (DestinationAccount.auto_post_enabled == True)
            )
            destinations = (await db.execute(dest_stmt)).scalars().all()

            if not destinations:
                return 0

            for clip in clips:
                # Double-check creator permission
                perm_stmt = select(CreatorPermission).where(
                    (CreatorPermission.streamer_id == clip.streamer_id) &
                    (CreatorPermission.permission_status == PermissionStatus.GRANTED.value)
                )
                perm = (await db.execute(perm_stmt)).scalars().first()
                if not perm:
                    continue

                for dest in destinations:
                    # Check if already queued
                    job_stmt = select(PublishJob).where(
                        (PublishJob.clip_id == clip.id) &
                        (PublishJob.destination_account_id == dest.id)
                    )
                    existing_job = (await db.execute(job_stmt)).scalars().first()
                    if not existing_job:
                        idempotency_key = f"auto_{clip.id}_{dest.id}_{int(datetime.now(timezone.utc).timestamp())}"
                        job = PublishJob(
                            clip_id=clip.id,
                            destination_account_id=dest.id,
                            platform=dest.platform,
                            status=PublishStatus.QUEUED.value,
                            idempotency_key=idempotency_key,
                        )
                        db.add(job)
                        queued_count += 1

            await db.commit()
        return queued_count

    async def process_queued_jobs(self) -> int:
        """Process all queued publishing jobs."""
        processed = 0
        async with AsyncSessionLocal() as db:
            stmt = select(PublishJob).where(
                PublishJob.status.in_([PublishStatus.QUEUED.value, PublishStatus.PENDING.value])
            )
            jobs = (await db.execute(stmt)).scalars().all()

            for job in jobs:
                clip_stmt = select(Clip).where(Clip.id == job.clip_id)
                clip = (await db.execute(clip_stmt)).scalar_one_or_none()

                dest_stmt = select(DestinationAccount).where(DestinationAccount.id == job.destination_account_id)
                dest = (await db.execute(dest_stmt)).scalar_one_or_none()

                if not clip or not dest:
                    job.status = PublishStatus.FAILED.value
                    job.error_message = "Clip or Destination not found"
                    continue

                # Strict check: clip must be approved
                if clip.approval_status != ApprovalStatus.APPROVED.value:
                    job.status = PublishStatus.FAILED.value
                    job.error_message = "Clip is not approved"
                    continue

                # Strict check: creator permission must be granted
                perm_stmt = select(CreatorPermission).where(
                    (CreatorPermission.streamer_id == clip.streamer_id) &
                    (CreatorPermission.permission_status == PermissionStatus.GRANTED.value)
                )
                perm = (await db.execute(perm_stmt)).scalars().first()
                if not perm:
                    job.status = PublishStatus.FAILED.value
                    job.error_message = "Creator permission revoked or not granted"
                    continue

                try:
                    media_url = clip.r2_url or f"{settings.PUBLIC_BASE_URL}/api/clips/mock-media/{clip.r2_key}"
                    res = await self.adapter.submit_publish_job(
                        media_url=media_url,
                        caption=f"{clip.title}\n\n{clip.tags or ''}",
                        platforms=[dest.platform],
                        idempotency_key=job.idempotency_key,
                        account_id=dest.external_account_id,
                        title=clip.title,
                        scheduled_at=job.scheduled_at
                    )
                    job.external_post_id = res.get("id")
                    job.status = PublishStatus.PUBLISHED.value if not job.scheduled_at else PublishStatus.QUEUED.value
                    job.published_at = datetime.now(timezone.utc) if not job.scheduled_at else None

                    # Once confirmed posted, mark the clip published. The media
                    # itself is kept: a platform can reject a post after
                    # accepting the upload, and the clip must survive so the
                    # operator can still retry it. Retention sweeps it later.
                    if job.status == PublishStatus.PUBLISHED.value:
                        clip.approval_status = ApprovalStatus.PUBLISHED.value

                    processed += 1
                except Exception as e:
                    job.status = PublishStatus.FAILED.value
                    job.error_message = str(e)
                    job.retry_count += 1

            await db.commit()
        return processed

    async def reconcile_published_jobs(self) -> int:
        """
        Ask the platform for the real status of recently submitted posts.

        A successful submit only means the platform accepted the upload. The
        post can still be rejected afterwards (review, copyright, format), and
        until now nothing checked. This runs for every submitted post that does
        not yet have a confirming status, marks the settled ones, and leaves the
        rest for the next pass.
        """
        settled = 0
        lookback_hours = max(1, int(settings.PUBLISH_STATUS_CHECKS) * settings.PUBLISH_STATUS_BACKOFF_SECONDS // 3600 + 1)
        since = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)

        async with AsyncSessionLocal() as db:
            stmt = select(PublishJob).where(
                PublishJob.external_post_id.isnot(None),
                PublishJob.status.in_([PublishStatus.SUBMITTED.value, PublishStatus.QUEUED.value, PublishStatus.PUBLISHED.value]),
                PublishJob.created_at >= since,
            )
            jobs = (await db.execute(stmt)).scalars().all()

            for job in jobs:
                try:
                    status_res = await self.adapter.get_publish_status(job.external_post_id)
                except Exception as exc:
                    logger.debug("Status check failed for job %s: %s", job.id, exc)
                    continue

                remote_status = str((status_res or {}).get("status") or "").lower()
                if not remote_status:
                    continue

                if remote_status in ("published", "success", "completed"):
                    if job.status != PublishStatus.PUBLISHED.value:
                        job.status = PublishStatus.PUBLISHED.value
                        job.published_at = job.published_at or datetime.now(timezone.utc)
                        clip = (await db.execute(select(Clip).where(Clip.id == job.clip_id))).scalar_one_or_none()
                        if clip is not None:
                            clip.approval_status = ApprovalStatus.PUBLISHED.value
                        settled += 1
                elif remote_status in ("failed", "error", "rejected"):
                    if job.status != PublishStatus.FAILED.value:
                        job.status = PublishStatus.FAILED.value
                        job.error_message = str((status_res or {}).get("error") or "The platform reported the post failed")
                        settled += 1
                elif remote_status in ("scheduled", "processing", "pending", "queued"):
                    job.status = PublishStatus.QUEUED.value

            if settled:
                await db.commit()
        return settled


publish_worker = AutoPublishWorker()
