"""
Acceptance Test 8: Strict 24-hour retention purge and orphan sweep.
Verifies all raw and finished media older than 24h is permanently removed.
"""
import os
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from unittest.mock import patch
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.models import StorageObject, Clip, Streamer, StreamSession, Segment
from packages.shared.enums import StorageType, StorageCategory, ApprovalStatus, PlatformType, StreamerStatus, SegmentStatus
from workers.cleanup_worker import cleanup_worker
import workers.cleanup_worker as cleanup_worker_module


@pytest.mark.asyncio
async def test_24h_media_retention_purge(db_session: AsyncSession, tmp_path):
    cleanup_worker.storage.mock_mode = True
    cleanup_worker.storage.mock_r2_dir = tmp_path / "mock_r2"
    cleanup_worker.storage.mock_r2_dir.mkdir(parents=True, exist_ok=True)
    cleanup_worker.storage.scratch_dir = tmp_path / "scratch"
    cleanup_worker.storage.scratch_dir.mkdir(parents=True, exist_ok=True)

    # 1. Create a dummy file in mock R2 that is expired
    expired_r2_file = cleanup_worker.storage.mock_r2_dir / "clips" / "expired_clip.mp4"
    expired_r2_file.parent.mkdir(parents=True, exist_ok=True)
    expired_r2_file.write_bytes(b"\x00" * 1000)

    # DB record for this expired R2 object
    past_time = datetime.now(timezone.utc) - timedelta(hours=25)
    storage_obj = StorageObject(
        storage_type=StorageType.R2.value,
        file_path_or_key="clips/expired_clip.mp4",
        size_bytes=1000,
        category=StorageCategory.CLIP.value,
        created_at=past_time,
        expires_at=past_time,
    )
    db_session.add(storage_obj)

    # 2. Create an expired scratch file on disk (set mtime 26 hours ago)
    scratch_file = cleanup_worker.storage.scratch_dir / "old_raw_seg.mp4"
    scratch_file.write_bytes(b"\x00" * 2000)
    old_timestamp = time.time() - (26 * 3600)
    os.utime(str(scratch_file), (old_timestamp, old_timestamp))

    # 3. Create a fresh scratch file (< 24 hours old) that should NOT be deleted
    fresh_file = cleanup_worker.storage.scratch_dir / "fresh_raw_seg.mp4"
    fresh_file.write_bytes(b"\x00" * 3000)

    await db_session.commit()

    with patch("workers.cleanup_worker.AsyncSessionLocal", return_value=db_session):
        res = await cleanup_worker.execute_retention_sweep()

    # Verify R2 object was deleted
    assert not expired_r2_file.exists()
    assert res["r2_deleted_count"] >= 1

    # Verify expired scratch file was deleted
    assert not scratch_file.exists()

    # Verify fresh file is retained
    assert fresh_file.exists()


@pytest.mark.asyncio
async def test_retention_clears_stale_r2_pointers_on_expired_clips(
    db_session: AsyncSession,
    mock_session_factory,
    tmp_path,
):
    cleanup_worker.storage.mock_mode = True
    cleanup_worker.storage.mock_r2_dir = tmp_path / "mock_r2"
    cleanup_worker.storage.mock_r2_dir.mkdir(parents=True, exist_ok=True)
    cleanup_worker.storage.scratch_dir = tmp_path / "scratch"
    cleanup_worker.storage.scratch_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    streamer = Streamer(
        platform=PlatformType.TWITCH.value,
        channel_id="expiry_cleanup_test",
        channel_url="https://twitch.tv/expiry_cleanup_test",
        display_name="Expiry Cleanup Test",
        is_monitored=True,
        live_status=StreamerStatus.OFFLINE.value,
    )
    db_session.add(streamer)
    await db_session.flush()

    expired_r2 = cleanup_worker.storage.mock_r2_dir / "clips" / "clip_expired.mp4"
    expired_r2.parent.mkdir(parents=True, exist_ok=True)
    expired_r2.write_bytes(b"expired")
    expired_thumb = cleanup_worker.storage.mock_r2_dir / "thumbnails" / "thumb_expired.jpg"
    expired_thumb.parent.mkdir(parents=True, exist_ok=True)
    expired_thumb.write_bytes(b"thumb")
    active_r2 = cleanup_worker.storage.mock_r2_dir / "clips" / "clip_active.mp4"
    active_r2.parent.mkdir(parents=True, exist_ok=True)
    active_r2.write_bytes(b"active")
    active_thumb = cleanup_worker.storage.mock_r2_dir / "thumbnails" / "thumb_active.jpg"
    active_thumb.write_bytes(b"active-thumb")

    expired_clip = Clip(
        streamer_id=streamer.id,
        title="Expired clip",
        r2_key="clips/clip_expired.mp4",
        r2_thumbnail_key="thumbnails/thumb_expired.jpg",
        r2_url="https://example.invalid/clip.mp4",
        r2_thumbnail_url="https://example.invalid/thumb.jpg",
        duration_seconds=30.0,
        approval_status=ApprovalStatus.PENDING_REVIEW.value,
        created_at=now - timedelta(hours=25),
        expires_at=now - timedelta(hours=1),
    )
    active_clip = Clip(
        streamer_id=streamer.id,
        title="Active clip",
        r2_key="clips/clip_active.mp4",
        r2_thumbnail_key="thumbnails/thumb_active.jpg",
        r2_url="https://example.invalid/active.mp4",
        r2_thumbnail_url="https://example.invalid/active.jpg",
        duration_seconds=30.0,
        approval_status=ApprovalStatus.PENDING_REVIEW.value,
        created_at=now,
        expires_at=now + timedelta(hours=24),
    )
    db_session.add_all([expired_clip, active_clip])
    await db_session.commit()

    with patch("workers.cleanup_worker.AsyncSessionLocal", new=mock_session_factory):
        res = await cleanup_worker.execute_retention_sweep()

    assert res["clip_r2_pointers_cleared"] == 1
    assert not expired_r2.exists()
    assert not expired_thumb.exists()
    assert active_r2.exists()
    assert active_thumb.exists()
    await db_session.refresh(expired_clip)
    await db_session.refresh(active_clip)
    assert expired_clip.r2_key is None
    assert expired_clip.r2_thumbnail_key is None
    assert expired_clip.r2_url is None
    assert expired_clip.r2_thumbnail_url is None
    # The row stays for history; active clip pointers are untouched.
    assert expired_clip.id is not None
    assert active_clip.r2_key == "clips/clip_active.mp4"
    assert active_clip.r2_thumbnail_key == "thumbnails/thumb_active.jpg"


@pytest.mark.asyncio
async def test_retention_reconciles_orphan_r2_objects(db_session: AsyncSession, tmp_path):
    """R2 objects with no DB rows are still deleted once past retention."""
    cleanup_worker.storage.mock_mode = True
    cleanup_worker.storage.mock_r2_dir = tmp_path / "mock_r2"
    cleanup_worker.storage.mock_r2_dir.mkdir(parents=True, exist_ok=True)
    cleanup_worker.storage.scratch_dir = tmp_path / "scratch"
    cleanup_worker.storage.scratch_dir.mkdir(parents=True, exist_ok=True)

    old_orphan = cleanup_worker.storage.mock_r2_dir / "clips" / "clip_orphan_old.mp4"
    old_orphan.parent.mkdir(parents=True, exist_ok=True)
    old_orphan.write_bytes(b"old")
    old_ts = time.time() - (30 * 3600)
    os.utime(old_orphan, (old_ts, old_ts))

    fresh_orphan = cleanup_worker.storage.mock_r2_dir / "clips" / "clip_orphan_new.mp4"
    fresh_orphan.write_bytes(b"new")

    with patch("workers.cleanup_worker.AsyncSessionLocal", return_value=db_session):
        res = await cleanup_worker.execute_retention_sweep()

    assert not old_orphan.exists()
    assert fresh_orphan.exists()
    assert res["r2_reconciled_deleted_count"] >= 1
    assert res["r2_deleted_count"] >= 1


@pytest.mark.asyncio
async def test_orphan_reconciliation_keeps_managed_media(db_session: AsyncSession, tmp_path):
    """Only stale raw captures are orphans; clip thumbnails and caches stay."""
    scratch = tmp_path / "scratch"
    (scratch / "captures").mkdir(parents=True)
    (scratch / "clips").mkdir(parents=True)
    (scratch / "proxies").mkdir(parents=True)
    (scratch / "variants").mkdir(parents=True)
    (scratch / "thumbs").mkdir(parents=True)

    now = datetime.now(timezone.utc)
    streamer = Streamer(
        platform=PlatformType.TIKTOK.value,
        channel_id="orphan_test",
        channel_url="https://www.tiktok.com/@orphan_test/live",
        display_name="Orphan Test",
        is_monitored=True,
        live_status=StreamerStatus.OFFLINE.value,
    )
    db_session.add(streamer)
    await db_session.flush()
    session = StreamSession(streamer_id=streamer.id, started_at=now)
    db_session.add(session)
    await db_session.flush()

    kept_seg = scratch / "captures" / "sess_1_seg_000.ts"
    kept_seg.write_bytes(b"segment")
    orphan_seg = scratch / "captures" / "orphan_old.ts"
    orphan_seg.write_bytes(b"orphan")
    fresh_orphan = scratch / "captures" / "orphan_new.ts"
    fresh_orphan.write_bytes(b"fresh")

    clip_video = scratch / "clips" / "clip_cand_1_123.mp4"
    clip_video.write_bytes(b"video")
    clip_thumb = scratch / "clips" / "thumb_cand_1_123.jpg"
    clip_thumb.write_bytes(b"thumb")
    proxy = scratch / "proxies" / "proxy_v2_1_123.mp4"
    proxy.write_bytes(b"proxy")
    variant = scratch / "variants" / "var_1_b0_123.mp4"
    variant.write_bytes(b"variant")
    cached_thumb = scratch / "thumbs" / "derived_thumb_1_123.jpg"
    cached_thumb.write_bytes(b"cache")

    old_ts = time.time() - 3 * 3600
    for old_file in (kept_seg, orphan_seg, clip_video, clip_thumb, proxy, variant, cached_thumb):
        os.utime(old_file, (old_ts, old_ts))

    db_session.add(Segment(
        session_id=session.id,
        sequence_num=0,
        file_path=str(kept_seg),
        start_time=now,
        status=SegmentStatus.SCORED.value,
    ))
    db_session.add(Clip(
        streamer_id=streamer.id,
        title="Managed clip",
        portrait_video_path=str(clip_video),
        thumbnail_path=str(clip_thumb),
        duration_seconds=30.0,
        approval_status=ApprovalStatus.PENDING_REVIEW.value,
        created_at=now,
        expires_at=now + timedelta(hours=24),
    ))
    await db_session.commit()

    with patch("workers.cleanup_worker.AsyncSessionLocal", return_value=db_session), \
         patch.object(cleanup_worker_module.settings, "SCRATCH_DIR", str(scratch)):
        removed = await cleanup_worker.orphan_reconciliation()

    assert removed == 1
    assert not orphan_seg.exists()
    assert fresh_orphan.exists()
    assert kept_seg.exists()
    assert clip_video.exists()
    assert clip_thumb.exists()
    assert proxy.exists()
    assert variant.exists()
    assert cached_thumb.exists()
