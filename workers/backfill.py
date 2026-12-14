"""Score every segment that never produced a clip, in one controlled pass.

Run inside the worker container:

    python -m workers.backfill

Two jobs, both oldest-first:

1. Re-queue recent segments that were wrongly marked ``scored`` while the AI
   providers were down. Only segments whose raw file is still on disk are
   touched, so the 12-hour retention window is respected.
2. Score the remaining ``transcribed`` queue.

Each segment is claimed by setting ``status = 'scoring'``. The normal candidate
loop only looks at ``transcribed`` rows, so the two never score the same segment
twice. Failures go back to ``transcribed`` for a later retry instead of being
dropped. The regular render loop turns new candidates into clips.
"""
import asyncio
import logging
import os
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from packages.shared.database import AsyncSessionLocal
from packages.shared.enums import SegmentStatus
from packages.shared.models import Candidate, Segment
from workers.candidate_worker import (
    candidate_worker,
    has_source_video,
    provider_outage_seconds_left,
    scoring_cooldown_seconds_left,
)

logger = logging.getLogger("backfill")

REQUEUE_HOURS = 12
CLAIMED_STATUS = "scoring"
IDLE_ROUNDS_BEFORE_EXIT = 6


async def _release(segment_id: int) -> None:
    """Return a claimed segment to the queue after a failed attempt."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Segment)
            .where(Segment.id == segment_id, Segment.status == CLAIMED_STATUS)
            .values(status=SegmentStatus.TRANSCRIBED.value)
        )
        await db.commit()


async def reset_stale_claims() -> int:
    """Any 'scoring' row is a leftover from a previous run; put it back."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            update(Segment)
            .where(Segment.status == CLAIMED_STATUS)
            .values(status=SegmentStatus.TRANSCRIBED.value)
        )
        await db.commit()
        return result.rowcount or 0


async def requeue_unclipped_segments() -> int:
    """Move recent segments with no candidates back to the scoring queue."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=REQUEUE_HOURS)
    requeued = 0
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(Segment).where(
                    Segment.status == SegmentStatus.SCORED.value,
                    Segment.created_at >= cutoff,
                )
            )
        ).scalars().all()

        for segment in rows:
            has_candidate = (
                await db.execute(
                    select(Candidate.id).where(Candidate.segment_id == segment.id).limit(1)
                )
            ).first()
            if has_candidate:
                continue
            if not segment.file_path or not os.path.exists(segment.file_path):
                continue
            segment.status = SegmentStatus.TRANSCRIBED.value
            requeued += 1
        await db.commit()
    return requeued


async def claim_next() -> int | None:
    """Atomically claim the oldest ready segment, skipping cooled-down ones."""
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(Segment)
                .where(Segment.status == SegmentStatus.TRANSCRIBED.value)
                .order_by(Segment.id.asc())
                .limit(60)
            )
        ).scalars().all()

        for segment in rows:
            if scoring_cooldown_seconds_left(segment.id):
                continue
            if not has_source_video(segment):
                segment.status = SegmentStatus.FAILED.value
                segment.error_message = (
                    "Raw capture was swept before scoring; nothing left to clip."
                )
                await db.commit()
                continue
            segment_id = segment.id
            result = await db.execute(
                update(Segment)
                .where(
                    Segment.id == segment_id,
                    Segment.status == SegmentStatus.TRANSCRIBED.value,
                )
                .values(status=CLAIMED_STATUS)
            )
            await db.commit()
            if result.rowcount:
                return segment_id
    return None


async def run() -> int:
    released = await reset_stale_claims()
    if released:
        logger.info("Released %s stale claim(s) from a previous run.", released)

    requeued = await requeue_unclipped_segments()
    logger.info("Re-queued %s recent segment(s) that were marked scored with no clip.", requeued)

    processed = 0
    failed = 0
    idle_rounds = 0

    while True:
        pause = provider_outage_seconds_left()
        if pause:
            logger.warning("All providers just failed; waiting %ss before the next attempt.", pause)
            await asyncio.sleep(pause)

        segment_id = await claim_next()
        if segment_id is None:
            idle_rounds += 1
            if idle_rounds >= IDLE_ROUNDS_BEFORE_EXIT:
                break
            # The transcription loop may still be feeding the queue.
            await asyncio.sleep(20)
            continue

        idle_rounds = 0
        try:
            await candidate_worker.process_segment_candidates(segment_id)
            if scoring_cooldown_seconds_left(segment_id):
                # Provider failure: keep it queued, do not lose the segment.
                failed += 1
                await _release(segment_id)
            else:
                processed += 1
        except Exception as exc:  # noqa: BLE001 - one bad segment must not stop the run
            failed += 1
            logger.error("Segment %s failed during backfill: %s", segment_id, exc)
            await _release(segment_id)

        if (processed + failed) % 10 == 0:
            logger.info("Progress: %s scored, %s deferred.", processed, failed)

    logger.info("Backfill finished: %s scored, %s deferred for retry.", processed, failed)
    return 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )
    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
