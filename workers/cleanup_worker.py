"""
Cleanup Worker: Retention Enforcer & Orphan Reconciler.
Purges R2 objects and finished clips after MEDIA_TTL_HOURS (24h), and sweeps raw
scratch capture segments / temp audio after RAW_SEGMENT_TTL_HOURS (24h). Rendered
clips on scratch follow the same 24h clip-expiry policy so they can still be
re-rendered locally.
"""
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Any
from sqlalchemy import select, delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import StorageObject, Clip, Segment, AuditEvent, LiveBattle, BattleScore
from packages.shared.enums import SegmentStatus, StorageType
from packages.shared.storage import storage_manager

logger = logging.getLogger(__name__)


class MediaRetentionWorker:
    def __init__(self):
        self.storage = storage_manager
        self.ttl_hours = settings.MEDIA_TTL_HOURS            # clips + R2 objects
        self.raw_ttl_hours = settings.RAW_SEGMENT_TTL_HOURS  # raw scratch segments

    async def execute_retention_sweep(self) -> Dict[str, Any]:
        """
        Execute the scheduled TTL purge: 24h for R2 storage objects and finished
        clips, but only RAW_SEGMENT_TTL_HOURS for raw scratch capture segments.

        The bucket is also reconciled directly against R2's listing so objects
        left behind without a StorageObject/Clip row (failed uploads, older
        deployments, interrupted transactions) are still removed.
        """
        now = datetime.now(timezone.utc)
        ttl_cutoff = now - timedelta(hours=self.ttl_hours)
        orphan_cutoff = now - timedelta(hours=1)
        r2_deleted_count = 0
        r2_freed_bytes = 0
        r2_pointers_cleared = 0
        r2_reconciled_deleted_count = 0
        r2_delete_failed = 0
        deleted_r2_keys: set[str] = set()

        try:
            listed_r2 = self.storage.list_r2_objects()
        except Exception:
            listed_r2 = []
        r2_by_key = {
            str(item["key"]): item
            for item in listed_r2
            if isinstance(item, dict) and item.get("key")
        }

        async with AsyncSessionLocal() as db:
            # 1. Purge expired R2 storage objects (older than 24h).
            stmt = select(StorageObject).where(
                (StorageObject.storage_type == StorageType.R2.value) &
                (StorageObject.expires_at <= now) &
                (StorageObject.deleted_at.is_(None))
            )
            expired_objects = (await db.execute(stmt)).scalars().all()
            expired_keys = [obj.file_path_or_key for obj in expired_objects if obj.file_path_or_key]
            deleted_keys, failed_keys = self.storage.delete_many_from_r2(expired_keys)
            if failed_keys:
                r2_delete_failed += len(failed_keys)
                logger.warning(
                    "R2 retention sweep failed to delete %d tracked object(s); will retry next sweep",
                    len(failed_keys),
                )
            for obj in expired_objects:
                key = obj.file_path_or_key
                if key not in deleted_keys:
                    continue
                obj.deleted_at = now
                if key not in deleted_r2_keys:
                    deleted_r2_keys.add(key)
                    r2_deleted_count += 1
                    r2_freed_bytes += int(obj.size_bytes or 0) or int(
                        (r2_by_key.get(key) or {}).get("size") or 0
                    )

            # 2. Reconcile expired Clips and delete their R2 objects directly,
            #    rather than relying on a StorageObject row existing.
            clip_stmt = select(Clip).where(Clip.expires_at <= now)
            expired_clips = (await db.execute(clip_stmt)).scalars().all()
            for clip in expired_clips:
                # Remove scratch copies if lingering
                if clip.portrait_video_path and Path(clip.portrait_video_path).exists():
                    try:
                        Path(clip.portrait_video_path).unlink()
                    except OSError:
                        pass
                if clip.thumbnail_path and Path(clip.thumbnail_path).exists():
                    try:
                        Path(clip.thumbnail_path).unlink()
                    except OSError:
                        pass
                # Per-clipper download variants belong to this clip.
                try:
                    for variant in (self.storage.scratch_dir / "variants").glob(f"var_{clip.id}_b*"):
                        variant.unlink(missing_ok=True)
                except OSError:
                    pass
                # Playback proxies belong to this clip too.
                try:
                    for proxy in (self.storage.scratch_dir / "proxies").glob(f"proxy_*_{clip.id}_*.mp4"):
                        proxy.unlink(missing_ok=True)
                except OSError:
                    pass
                # Unedited base copy kept for switching finishing edits.
                try:
                    (self.storage.scratch_dir / "clips" / f"base_clip_{clip.id}.mp4").unlink(missing_ok=True)
                except OSError:
                    pass

                clip_changed = False
                for key_attr, url_attr in (
                    ("r2_key", "r2_url"),
                    ("r2_thumbnail_key", "r2_thumbnail_url"),
                ):
                    key = getattr(clip, key_attr)
                    if not key:
                        continue
                    if key not in deleted_r2_keys:
                        if not self.storage.delete_from_r2(key):
                            r2_delete_failed += 1
                            continue
                        deleted_r2_keys.add(key)
                        r2_deleted_count += 1
                        r2_freed_bytes += int((r2_by_key.get(key) or {}).get("size") or 0)
                    setattr(clip, key_attr, None)
                    setattr(clip, url_attr, None)
                    clip_changed = True
                if not clip_changed and (clip.r2_url or clip.r2_thumbnail_url):
                    clip.r2_url = None
                    clip.r2_thumbnail_url = None
                    clip_changed = True
                if clip_changed:
                    r2_pointers_cleared += 1

            # 3. Reconcile the bucket listing itself. This removes:
            #    - any object older than the retention window, and
            #    - any unreferenced object older than a 1-hour grace period
            #      (failed uploads / rows lost before commit).
            if r2_by_key:
                active_storage_keys = set((await db.execute(
                    select(StorageObject.file_path_or_key).where(
                        StorageObject.storage_type == StorageType.R2.value,
                        StorageObject.deleted_at.is_(None),
                        StorageObject.expires_at > now,
                    )
                )).scalars().all())
                active_refs = {k for k in active_storage_keys if k}
                active_clip_rows = (await db.execute(
                    select(Clip.r2_key, Clip.r2_thumbnail_key).where(Clip.expires_at > now)
                )).all()
                for r2_key, r2_thumb_key in active_clip_rows:
                    if r2_key:
                        active_refs.add(r2_key)
                    if r2_thumb_key:
                        active_refs.add(r2_thumb_key)

                reconcile_keys = []
                for key, item in r2_by_key.items():
                    if key in deleted_r2_keys:
                        continue
                    last_modified = item.get("last_modified")
                    if not isinstance(last_modified, datetime):
                        continue
                    if last_modified <= ttl_cutoff or (
                        last_modified <= orphan_cutoff and key not in active_refs
                    ):
                        reconcile_keys.append(key)

                if reconcile_keys:
                    reconciled, failed = self.storage.delete_many_from_r2(reconcile_keys)
                    if failed:
                        r2_delete_failed += len(failed)
                        logger.warning(
                            "R2 bucket reconciliation failed to delete %d object(s); will retry next sweep",
                            len(failed),
                        )
                    for key in reconciled:
                        deleted_r2_keys.add(key)
                        r2_reconciled_deleted_count += 1
                        r2_deleted_count += 1
                        r2_freed_bytes += int((r2_by_key.get(key) or {}).get("size") or 0)

                    if reconciled:
                        reconciled_list = list(reconciled)
                        for start in range(0, len(reconciled_list), 500):
                            chunk = reconciled_list[start:start + 500]
                            tracked_rows = (await db.execute(
                                select(StorageObject).where(
                                    StorageObject.storage_type == StorageType.R2.value,
                                    StorageObject.file_path_or_key.in_(chunk),
                                    StorageObject.deleted_at.is_(None),
                                )
                            )).scalars().all()
                            for row in tracked_rows:
                                row.deleted_at = now

                            stale_clips = (await db.execute(
                                select(Clip).where(
                                    (Clip.r2_key.in_(chunk)) | (Clip.r2_thumbnail_key.in_(chunk))
                                )
                            )).scalars().all()
                            for clip in stale_clips:
                                changed = False
                                if clip.r2_key in reconciled:
                                    clip.r2_key = None
                                    clip.r2_url = None
                                    changed = True
                                if clip.r2_thumbnail_key in reconciled:
                                    clip.r2_thumbnail_key = None
                                    clip.r2_thumbnail_url = None
                                    changed = True
                                if changed:
                                    r2_pointers_cleared += 1

            # 4. Purge raw scratch segments / temp audio older than the short TTL.
            #    Rendered clips (scratch/clips) and their download variants are
            #    excluded so they follow the clip's own 24h expiry instead.
            scratch_deleted_count = self.storage.cleanup_expired_scratch_files(
                ttl_hours=self.raw_ttl_hours,
                exclude_paths=[
                    self.storage.scratch_dir / "clips",
                    self.storage.scratch_dir / "variants",
                ],
            )

            # 5. Drop battle score timelines that no clip can reference any more.
            #    Scores accrue about one row a second per live battle, so they are
            #    kept only long enough for a clip to be re-rendered.
            battle_cutoff = now - timedelta(hours=settings.BATTLE_BAR_CLEANUP_HOURS)
            scores_deleted = (await db.execute(
                delete(BattleScore).where(BattleScore.captured_at < battle_cutoff)
            )).rowcount or 0
            referenced = select(Clip.battle_id).where(Clip.battle_id.isnot(None))
            battles_deleted = (await db.execute(
                delete(LiveBattle).where(
                    func.coalesce(LiveBattle.ended_at, LiveBattle.started_at) < battle_cutoff,
                    LiveBattle.id.notin_(referenced),
                )
            )).rowcount or 0

            # 6. Log audit event
            db.add(AuditEvent(
                actor="cleanup_worker",
                action="retention_purge",
                target_type="storage",
                details_json={
                    "r2_deleted_count": r2_deleted_count,
                    "r2_freed_bytes": r2_freed_bytes,
                    "r2_reconciled_deleted_count": r2_reconciled_deleted_count,
                    "r2_delete_failed": r2_delete_failed,
                    "clip_r2_pointers_cleared": r2_pointers_cleared,
                    "scratch_deleted_count": scratch_deleted_count,
                    "battle_scores_deleted": scores_deleted,
                    "battles_deleted": battles_deleted,
                    "media_ttl_hours": self.ttl_hours,
                    "raw_ttl_hours": self.raw_ttl_hours
                }
            ))

            await db.commit()

        return {
            "r2_deleted_count": r2_deleted_count,
            "r2_freed_bytes": r2_freed_bytes,
            "r2_reconciled_deleted_count": r2_reconciled_deleted_count,
            "r2_delete_failed": r2_delete_failed,
            "clip_r2_pointers_cleared": r2_pointers_cleared,
            "scratch_deleted_count": scratch_deleted_count,
            "battle_scores_deleted": scores_deleted,
            "battles_deleted": battles_deleted,
            "ttl_hours": self.ttl_hours,
            "raw_ttl_hours": self.raw_ttl_hours
        }

    async def evict_on_scratch_pressure(
        self,
        trigger_ratio: float = 0.80,
        target_ratio: float = 0.70,
    ) -> int:
        """
        Safety valve for the raw-retention window.

        Raw capture is normally removed only by the retention sweep. If scratch
        crosses ``trigger_ratio`` meanwhile, the oldest *already processed*
        segments are deleted until usage drops under ``target_ratio`` so capture
        never stalls. Segments still waiting for transcription or scoring are
        never touched.
        """
        try:
            used, limit = self.storage.get_scratch_usage()
        except Exception:
            return 0
        if not limit or used < limit * trigger_ratio:
            return 0

        target = int(limit * target_ratio)
        removable = (SegmentStatus.SCORED.value, SegmentStatus.FAILED.value)
        freed_bytes = 0
        removed = 0

        async with AsyncSessionLocal() as db:
            rows = (await db.execute(
                select(Segment)
                .where(Segment.status.in_(removable), Segment.disk_bytes > 0)
                .order_by(Segment.start_time.asc())
            )).scalars().all()

            for seg in rows:
                if used - freed_bytes <= target:
                    break
                path = Path(seg.file_path) if seg.file_path else None
                if path is None or not path.exists():
                    seg.disk_bytes = 0
                    continue
                size = int(seg.disk_bytes or 0) or path.stat().st_size
                try:
                    path.unlink()
                except OSError:
                    continue
                seg.disk_bytes = 0
                freed_bytes += size
                removed += 1

            if removed:
                db.add(AuditEvent(
                    actor="cleanup_worker",
                    action="scratch_pressure_eviction",
                    target_type="storage",
                    details_json={
                        "segments_removed": removed,
                        "freed_bytes": freed_bytes,
                        "scratch_used_before": used,
                        "scratch_limit_bytes": limit,
                    },
                ))
            await db.commit()

        return removed

    async def orphan_reconciliation(self) -> int:
        """
        Delete unindexed raw capture files under scratch/captures.

        Rendered clips, thumbnails, playback proxies, download variants and
        segment previews are managed caches with their own lifecycle, so this
        sweep must only touch raw captures that no Segment row references.
        """
        async with AsyncSessionLocal() as db:
            active_segs = await db.scalars(select(Segment.file_path))
            known_paths = {path for path in active_segs.all() if path}

        orphans_removed = 0
        captures_dir = Path(settings.SCRATCH_DIR) / "captures"

        if captures_dir.exists():
            for p in captures_dir.rglob("*"):
                if p.is_file() and str(p) not in known_paths:
                    # Wait an hour so a segment still being written is never swept.
                    mtime = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
                    if (datetime.now(timezone.utc) - mtime).total_seconds() > 3600:
                        try:
                            p.unlink()
                            orphans_removed += 1
                        except OSError:
                            pass

        return orphans_removed


cleanup_worker = MediaRetentionWorker()
