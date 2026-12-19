from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from packages.shared.enums import CandidateStatus, SegmentStatus, SessionStatus
from packages.shared.models import Segment, Streamer, StreamSession, Transcript
from packages.shared.schemas import HighlightCandidateScoring
from workers.candidate_worker import GroqCandidateWorker


def _highlight(score: float) -> HighlightCandidateScoring:
    return HighlightCandidateScoring(
        hook_summary="A moment worth watching",
        headline="THE BEST RELATIONSHIPS ARE BUILT ON TRUST 💬",
        caption="He explained why trust has to be earned before anything else can work.",
        start_second=30.0,
        end_second=75.0,
        duration_seconds=45.0,
        score=score,
        excitement_score=score,
        clarity_score=score,
        why_highlight="A clear, self-contained point about trust.",
        evidence_quote="The best relationships are built on trust.",
        safety_flags=[],
    )


async def _seed_tiktok_segment(db_session, tmp_path):
    """Create a TikTok streamer/session/segment/transcript ready for scoring."""
    streamer = Streamer(
        platform="tiktok",
        channel_id="fallback-test",
        channel_url="https://www.tiktok.com/@fallback-test",
        display_name="Fallback Test",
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

    source_path = tmp_path / "tiktok-segment.mp4"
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

    db_session.add(Transcript(
        segment_id=segment.id,
        text=(
            "The best relationships are built on trust. "
            "You have to listen to each other when things get difficult."
        ),
        sound_events_json=[
            {"start": 30, "end": 38, "text": "The best relationships are built on trust."},
            {"start": 38, "end": 48, "text": "You have to listen to each other when things get difficult."},
        ],
        provider="test",
    ))
    await db_session.commit()
    return segment, source_path


@pytest.mark.asyncio
async def test_unconfigured_scorer_does_not_return_mock_highlights(monkeypatch):
    class _UnavailableDatabase:
        async def __aenter__(self):
            raise RuntimeError("database unavailable in this unit test")

        async def __aexit__(self, *_):
            pass

    worker = GroqCandidateWorker()
    worker.router_api_key = ""
    worker.groq_api_key = ""
    worker.openrouter_api_key = ""
    monkeypatch.setattr(
        "workers.candidate_worker.AsyncSessionLocal",
        lambda: _UnavailableDatabase(),
    )

    assert await worker.score_transcript("Actual words from the live.", 300) == []


@pytest.mark.asyncio
async def test_tiktok_segment_without_highlights_produces_no_clip(
    db_session,
    mock_session_factory,
    tmp_path,
    monkeypatch,
):
    """When the scorer finds nothing, TikTok no longer fabricates a clip."""
    segment, source_path = await _seed_tiktok_segment(db_session, tmp_path)

    worker = GroqCandidateWorker()
    monkeypatch.setattr("workers.candidate_worker.AsyncSessionLocal", mock_session_factory)
    monkeypatch.setattr(worker, "score_transcript", AsyncMock(return_value=[]))

    candidates = await worker.process_segment_candidates(segment.id)

    assert candidates == []
    # No clip, but the raw capture stays on scratch until the raw-TTL sweep so the
    # segment is still searchable and downloadable.
    assert source_path.exists()


@pytest.mark.asyncio
async def test_tiktok_below_floor_moment_is_dropped(
    db_session,
    mock_session_factory,
    tmp_path,
    monkeypatch,
):
    """A moment the model itself scored well below the floor is discarded."""
    segment, source_path = await _seed_tiktok_segment(db_session, tmp_path)

    worker = GroqCandidateWorker()
    monkeypatch.setattr("workers.candidate_worker.AsyncSessionLocal", mock_session_factory)
    monkeypatch.setattr(worker, "score_transcript", AsyncMock(return_value=[_highlight(40.0)]))

    candidates = await worker.process_segment_candidates(segment.id)

    assert candidates == []
    assert source_path.exists()


@pytest.mark.asyncio
async def test_tiktok_borderline_moment_is_kept_as_flagged_fallback(
    db_session,
    mock_session_factory,
    tmp_path,
    monkeypatch,
):
    """A below-threshold moment that still clears the floor is kept, but flagged."""
    segment, source_path = await _seed_tiktok_segment(db_session, tmp_path)

    worker = GroqCandidateWorker()
    monkeypatch.setattr("workers.candidate_worker.AsyncSessionLocal", mock_session_factory)
    monkeypatch.setattr(worker, "score_transcript", AsyncMock(return_value=[_highlight(68.0)]))

    candidates = await worker.process_segment_candidates(segment.id)

    assert len(candidates) == 1
    assert candidates[0].status == CandidateStatus.SHORTLISTED.value
    assert candidates[0].safety_flags["automatic_fallback"] is True
    assert source_path.exists()
