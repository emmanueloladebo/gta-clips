"""
Capture restart safety: segment filenames must keep advancing so a reconnected
capture never overwrites files whose DB rows already exist (which silently
stalled clip generation).
"""
import pytest
from pathlib import Path

from workers.capture_worker import capture_worker
from packages.shared.models import Segment
from packages.shared.enums import SegmentStatus


@pytest.mark.asyncio
async def test_next_segment_number_uses_disk_and_db(temp_scratch, db_session):
    old = capture_worker.scratch_dir
    capture_worker.scratch_dir = temp_scratch
    try:
        # Files on disk: highest is 3.
        for n in (0, 3):
            (temp_scratch / f"sess_5_seg_{n:03d}.mp4").write_bytes(b"x" * 1024)

        # A DB row for a file already swept from disk: highest is 9.
        db_session.add(Segment(
            session_id=5,
            sequence_num=9,
            file_path=str(temp_scratch / "sess_5_seg_009.mp4"),
            duration_seconds=300.0,
            status=SegmentStatus.SCORED.value,
        ))
        await db_session.commit()

        nxt = await capture_worker._next_segment_number(db_session, 5)
        assert nxt == 10  # continues past the highest known number
    finally:
        capture_worker.scratch_dir = old


@pytest.mark.asyncio
async def test_next_segment_number_ignores_unrelated_sessions(temp_scratch, db_session):
    old = capture_worker.scratch_dir
    capture_worker.scratch_dir = temp_scratch
    try:
        (temp_scratch / "sess_9_seg_040.mp4").write_bytes(b"x" * 1024)
        nxt = await capture_worker._next_segment_number(db_session, 77)
        assert nxt == 0  # other sessions' files must not affect numbering
    finally:
        capture_worker.scratch_dir = old
