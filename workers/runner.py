"""
Unified Background Worker Orchestrator.
Runs all processing stages asynchronously in the cloud environment.
"""
import asyncio
import logging
import signal
import sys
from typing import NoReturn
from sqlalchemy import case, func, or_, select

from packages.shared.config import settings
from packages.shared.database import init_db, AsyncSessionLocal
from packages.shared.models import Segment, Candidate, Clip, StreamSession, Streamer
from packages.shared.enums import SegmentStatus, CandidateStatus, ApprovalStatus
from packages.shared import headline_learning, notifications
from workers.capture_worker import capture_worker
from workers.transcription_worker import transcription_worker
from workers.candidate_worker import (
    candidate_worker,
    has_source_video,
    provider_outage_seconds_left,
    scoring_cooldown_seconds_left,
)
from workers.render_worker import render_worker
from workers.storage_worker import storage_worker
from workers.cleanup_worker import cleanup_worker
from workers.publish_worker import publish_worker
from workers.access_worker import expire_due_grants, expire_due_billing
from workers.battle_worker import battle_supervisor
from packages.shared.storage import QuotaExceededError

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("worker_runner")

_shutdown_event = asyncio.Event()


def handle_signal(sig, frame):
    logger.info(f"Received signal {sig}, initiating graceful shutdown...")
    _shutdown_event.set()


async def capture_loop():
    while not _shutdown_event.is_set():
        try:
            await capture_worker.check_and_capture_streamers()
        except Exception as e:
            logger.error(f"Error in capture loop: {e}")
        # Poll every 2 minutes to avoid hammering TikTok's live-status endpoint.
        await asyncio.sleep(120)


async def segment_clock_loop():
    """Watch segment files appear so each one gets a wall-clock start time."""
    while not _shutdown_event.is_set():
        try:
            capture_worker.track_segment_files()
        except Exception as e:
            logger.error(f"Error in segment clock loop: {e}")
        await asyncio.sleep(2)


async def battle_loop():
    """Record live TikTok battle scores while streams are being captured."""
    while not _shutdown_event.is_set():
        try:
            await battle_supervisor.refresh()
        except Exception as e:
            logger.error(f"Error in battle loop: {e}")
        await asyncio.sleep(20)


async def transcription_loop():
    while not _shutdown_event.is_set():
        try:
            async with AsyncSessionLocal() as db:
                stmt = select(Segment).where(Segment.status == SegmentStatus.RECORDED.value).limit(3)
                segments = (await db.execute(stmt)).scalars().all()

            for seg in segments:
                await transcription_worker.process_segment(seg.id)
        except Exception as e:
            logger.error(f"Error in transcription loop: {e}")
        await asyncio.sleep(10)


async def candidate_loop():
    while not _shutdown_event.is_set():
        try:
            pause = provider_outage_seconds_left()
            if pause:
                logger.warning(f"Scoring providers unavailable; pausing the queue for {pause}s.")
                await asyncio.sleep(min(pause, 120))
                continue

            async with AsyncSessionLocal() as db:
                stmt = (
                    select(Segment)
                    .where(Segment.status == SegmentStatus.TRANSCRIBED.value)
                    .order_by(Segment.id.asc())
                    .limit(40)
                )
                segments = (await db.execute(stmt)).scalars().all()

                # A segment whose raw capture was already swept can never become
                # a clip. Retire it instead of spending model quota on it.
                swept = [s for s in segments if not has_source_video(s)]
                for seg in swept:
                    seg.status = SegmentStatus.FAILED.value
                    seg.error_message = "Raw capture was swept before scoring; nothing left to clip."
                if swept:
                    await db.commit()
                    logger.warning(
                        f"Retired {len(swept)} segment(s) whose raw capture was already swept."
                    )
                segments = [s for s in segments if s not in swept]

            # Skip segments that just failed so one bad moment does not block
            # the rest of the backlog.
            ready = [
                s for s in segments
                if scoring_cooldown_seconds_left(s.id) == 0
            ][:5]

            for seg in ready:
                await candidate_worker.process_segment_candidates(seg.id)
                if provider_outage_seconds_left():
                    break
        except Exception as e:
            logger.error(f"Error in candidate scoring loop: {e}")
        await asyncio.sleep(5)


async def render_loop():
    while not _shutdown_event.is_set():
        try:
            async with AsyncSessionLocal() as db:
                # Render high-scoring candidates and explicit TikTok fallback picks.
                eligible = or_(
                    (
                        (Candidate.status == CandidateStatus.DETECTED.value) &
                        (Candidate.score >= settings.VIRAL_SCORE_THRESHOLD)
                    ),
                    Candidate.status == CandidateStatus.SHORTLISTED.value,
                )
                priority_names = [
                    name.strip().lower()
                    for name in (settings.RENDER_PRIORITY_STREAMERS or "").split(",")
                    if name.strip()
                ]
                if priority_names:
                    priority_order = case(
                        (
                            func.lower(Streamer.display_name).in_(priority_names)
                            | func.lower(Streamer.channel_id).in_(priority_names),
                            0,
                        ),
                        else_=1,
                    )
                    stmt = (
                        select(Candidate)
                        .join(Segment, Segment.id == Candidate.segment_id)
                        .join(StreamSession, StreamSession.id == Segment.session_id)
                        .join(Streamer, Streamer.id == StreamSession.streamer_id)
                        .where(eligible)
                        .order_by(priority_order.asc(), Candidate.id.asc())
                        .limit(3)
                    )
                else:
                    stmt = (
                        select(Candidate)
                        .where(eligible)
                        .order_by(Candidate.id.asc())
                        .limit(3)
                    )
                candidates = (await db.execute(stmt)).scalars().all()

            for cand in candidates:
                clip = await render_worker.render_candidate_to_clip(cand.id)
                if clip:
                    # The Review player requests /preview, which builds the
                    # playback proxy lazily on first view. Keeping it out of
                    # the render loop saves FFmpeg CPU for full renders.
                    # Immediately upload to R2; a quota miss should not abort
                    # the rest of the render batch or hide local playback.
                    try:
                        await storage_worker.upload_clip_to_r2(clip.id)
                    except QuotaExceededError as e:
                        logger.warning(f"Skipping R2 upload for clip {clip.id}: {e}")
                    except Exception as e:
                        logger.error(f"R2 upload failed for clip {clip.id}: {e}")
        except Exception as e:
            logger.error(f"Error in render loop: {e}")
        await asyncio.sleep(10)


async def media_prewarm_loop():
    """Gradually fill missing thumbnails for recent local clips."""
    while not _shutdown_event.is_set():
        try:
            warmed = await render_worker.prewarm_recent_clips(limit=2)
            if warmed:
                logger.info(f"Media prewarm prepared {warmed} recent clip(s).")
        except Exception as e:
            logger.error(f"Error in media prewarm loop: {e}")
        await asyncio.sleep(120)


async def publish_loop():
    while not _shutdown_event.is_set():
        try:
            await publish_worker.evaluate_auto_post_queue()
            await publish_worker.process_queued_jobs()
            await publish_worker.reconcile_published_jobs()
        except Exception as e:
            logger.error(f"Error in publish loop: {e}")
        await asyncio.sleep(30)


async def cleanup_loop():
    while not _shutdown_event.is_set():
        try:
            logger.info(
                "Executing retention sweep (raw segments %sh, clips/R2 %sh)...",
                settings.RAW_SEGMENT_TTL_HOURS,
                settings.MEDIA_TTL_HOURS,
            )
            await cleanup_worker.execute_retention_sweep()
            await cleanup_worker.orphan_reconciliation()
        except Exception as e:
            logger.error(f"Error in cleanup loop: {e}")
        await asyncio.sleep(3600)  # Hourly sweep


async def scratch_pressure_loop():
    """Keep scratch below the safe line without shortening the raw retention window."""
    while not _shutdown_event.is_set():
        try:
            removed = await cleanup_worker.evict_on_scratch_pressure()
            if removed:
                logger.warning(f"Scratch pressure eviction removed {removed} processed segment(s).")
        except Exception as e:
            logger.error(f"Error in scratch pressure loop: {e}")
        await asyncio.sleep(300)  # Every 5 minutes


async def learning_loop():
    while not _shutdown_event.is_set():
        try:
            async with AsyncSessionLocal() as db:
                await headline_learning.refresh_style_guide(db)
        except Exception as e:
            logger.error(f"Error in headline learning loop: {e}")
        await asyncio.sleep(600)  # Distill new edits at most every 10 minutes


async def alerts_loop():
    """Watch for capture/cookie failures, stalled clipping, and low disk; email the operator."""
    while not _shutdown_event.is_set():
        try:
            async with AsyncSessionLocal() as db:
                fired = await notifications.evaluate_alerts(db)
                if fired:
                    logger.warning(f"Operational alerts sent: {fired}")
        except Exception as e:
            logger.error(f"Error in alerts loop: {e}")
        await asyncio.sleep(300)  # Check every 5 minutes


async def access_loop():
    """Deactivate clipper accounts whose trial grant has run out."""
    while not _shutdown_event.is_set():
        try:
            async with AsyncSessionLocal() as db:
                await expire_due_grants(db)
                await expire_due_billing(db)
                # Trial countdown emails (12h, 6h, 30m before expiry — once each).
                from workers.access_worker import send_trial_expiry_reminders

                trial_sent = await send_trial_expiry_reminders(db)
                if trial_sent:
                    logger.info(f"Trial reminders sent: {trial_sent}")
                # Prepaid access never auto-renews, so the reminder is the only
                # thing that keeps a customer from lapsing unexpectedly.
                from packages.shared.billing_reminders import send_renewal_reminders

                sent = await send_renewal_reminders(db)
                if sent:
                    logger.info(f"Renewal reminders sent: {len(sent)}")
        except Exception as e:
            logger.error(f"Error in access expiry loop: {e}")
        await asyncio.sleep(300)  # Every 5 minutes


async def main():
    logger.info("Starting Live Stream Clipping Platform Workers...")
    await init_db()

    # Startup reconciliation: check stuck segments and run initial cleanup
    await capture_worker.startup_reconciliation()
    await transcription_worker.recover_interrupted_transcriptions()
    await cleanup_worker.execute_retention_sweep()
    await cleanup_worker.orphan_reconciliation()

    # Launch worker tasks
    tasks = [
        asyncio.create_task(capture_loop()),
        asyncio.create_task(segment_clock_loop()),
        asyncio.create_task(battle_loop()),
        asyncio.create_task(transcription_loop()),
        asyncio.create_task(candidate_loop()),
        asyncio.create_task(render_loop()),
        asyncio.create_task(media_prewarm_loop()),
        asyncio.create_task(publish_loop()),
        asyncio.create_task(cleanup_loop()),
        asyncio.create_task(scratch_pressure_loop()),
        asyncio.create_task(learning_loop()),
        asyncio.create_task(alerts_loop()),
        asyncio.create_task(access_loop()),
    ]

    try:
        await _shutdown_event.wait()
    finally:
        logger.info("Cancelling worker tasks...")
        try:
            await battle_supervisor.shutdown()
        except Exception:
            pass
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("All workers stopped cleanly.")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    asyncio.run(main())
