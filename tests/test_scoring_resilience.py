"""The scorer must survive provider outages and truncated model replies."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from packages.shared.enums import SegmentStatus, SessionStatus
from packages.shared.models import Segment, Streamer, StreamSession, Transcript
from workers import candidate_worker
from workers.candidate_worker import GroqCandidateWorker, parse_scoring_json


@pytest.fixture(autouse=True)
def _clear_cooldowns():
    candidate_worker._scoring_cooldown_until.clear()
    candidate_worker._provider_outage_until = 0.0
    yield
    candidate_worker._scoring_cooldown_until.clear()
    candidate_worker._provider_outage_until = 0.0


async def _seed_segment(db_session, tmp_path):
    streamer = Streamer(
        platform="tiktok",
        channel_id="resilience-test",
        channel_url="https://www.tiktok.com/@resilience-test",
        display_name="Resilience Test",
    )
    db_session.add(streamer)
    await db_session.flush()

    session = StreamSession(
        streamer_id=streamer.id,
        started_at=datetime.now(timezone.utc),
        status=SessionStatus.ACTIVE.value,
    )
    db_session.add(session)
    await db_session.flush()

    source_path = tmp_path / "segment.mp4"
    source_path.write_bytes(b"captured source video")
    segment = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path=str(source_path),
        duration_seconds=300,
        status=SegmentStatus.TRANSCRIBED.value,
    )
    db_session.add(segment)
    await db_session.flush()

    db_session.add(
        Transcript(
            segment_id=segment.id,
            text="The best relationships are built on trust. You have to listen.",
            sound_events_json=[
                {"start": 30, "end": 38, "text": "The best relationships are built on trust."},
                {"start": 38, "end": 48, "text": "You have to listen."},
            ],
            provider="test",
        )
    )
    await db_session.commit()
    return segment, source_path


def test_parse_scoring_json_keeps_complete_highlights_when_truncated():
    text = (
        '{"highlights": ['
        '{"start": 10, "end": 40, "hook_summary": "one", "score": 80},'
        '{"start": 50, "end": 80, "hook_summary": "two", "score": 75},'
        '{"start": 90, "end": 12'
    )
    parsed = parse_scoring_json(text)
    assert [h["hook_summary"] for h in parsed["highlights"]] == ["one", "two"]


def test_parse_scoring_json_strips_markdown_fences():
    parsed = parse_scoring_json('```json\n{"highlights": []}\n```')
    assert parsed == {"highlights": []}


def test_parse_scoring_json_raises_when_nothing_complete():
    with pytest.raises(ValueError):
        parse_scoring_json('{"highlights": [{"start": 10, "en')


@pytest.mark.asyncio
async def test_provider_outage_keeps_the_segment_queued(
    db_session, mock_session_factory, tmp_path, monkeypatch
):
    segment, source_path = await _seed_segment(db_session, tmp_path)
    worker = GroqCandidateWorker()
    monkeypatch.setattr("workers.candidate_worker.AsyncSessionLocal", mock_session_factory)

    async def all_providers_down(*_args, **_kwargs):
        worker.last_score_failed = True
        return []

    monkeypatch.setattr(worker, "score_transcript", all_providers_down)

    candidates = await worker.process_segment_candidates(segment.id)

    assert candidates == []
    await db_session.refresh(segment)
    # Not buried as SCORED, so the next pass retries it.
    assert segment.status == SegmentStatus.TRANSCRIBED.value
    assert candidate_worker.scoring_cooldown_seconds_left(segment.id) > 0
    assert source_path.exists()


@pytest.mark.asyncio
async def test_healthy_empty_result_still_marks_the_segment_scored(
    db_session, mock_session_factory, tmp_path, monkeypatch
):
    segment, _ = await _seed_segment(db_session, tmp_path)
    worker = GroqCandidateWorker()
    monkeypatch.setattr("workers.candidate_worker.AsyncSessionLocal", mock_session_factory)
    monkeypatch.setattr(worker, "score_transcript", AsyncMock(return_value=[]))

    await worker.process_segment_candidates(segment.id)

    await db_session.refresh(segment)
    assert segment.status == SegmentStatus.SCORED.value
    assert candidate_worker.scoring_cooldown_seconds_left(segment.id) == 0


def test_backfill_uses_the_worker_instance_not_the_module():
    from workers import backfill

    assert callable(backfill.candidate_worker.process_segment_candidates)
    assert callable(backfill.candidate_worker.score_transcript)
