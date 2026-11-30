from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from packages.shared.enums import CandidateStatus, SegmentStatus, SessionStatus
from packages.shared.models import Segment, Streamer, StreamSession, Transcript
from workers.candidate_worker import (
    GroqCandidateWorker,
    build_tiktok_fallback_highlight,
)


def test_tiktok_fallback_uses_a_real_speech_dense_window():
    transcript = "Short opening. A detailed conversation about learning to trust someone again."
    utterances = [
        {"start": 10, "end": 12, "text": "Short opening."},
        {
            "start": 165,
            "end": 190,
            "text": "A detailed conversation about learning to trust someone again.",
        },
    ]

    fallback = build_tiktok_fallback_highlight(
        transcript_text=transcript,
        utterances=utterances,
        segment_duration=300,
        streamer_name="Enzo",
    )

    assert fallback is not None
    assert fallback.start_second <= 165
    assert fallback.end_second - fallback.start_second <= 45
    assert "trust someone again" in fallback.evidence_quote
    assert fallback.score == 0
    assert fallback.caption.startswith('"')


def test_tiktok_fallback_skips_empty_transcripts():
    assert build_tiktok_fallback_highlight("", [], 300, "Enzo") is None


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
    monkeypatch.setattr(
        "workers.candidate_worker.AsyncSessionLocal",
        lambda: _UnavailableDatabase(),
    )

    assert await worker.score_transcript("Actual words from the live.", 300) == []


@pytest.mark.asyncio
async def test_tiktok_segment_gets_reviewable_fallback_when_ai_returns_none(
    db_session,
    mock_session_factory,
    tmp_path,
    monkeypatch,
):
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

    transcript_text = (
        "The best relationships are built on trust. "
        "You have to listen to each other when things get difficult."
    )
    db_session.add(Transcript(
        segment_id=segment.id,
        text=transcript_text,
        sound_events_json=[
            {"start": 30, "end": 38, "text": "The best relationships are built on trust."},
            {"start": 38, "end": 48, "text": "You have to listen to each other when things get difficult."},
        ],
        provider="test",
    ))
    await db_session.commit()

    worker = GroqCandidateWorker()
    monkeypatch.setattr(
        "workers.candidate_worker.AsyncSessionLocal",
        mock_session_factory,
    )
    monkeypatch.setattr(worker, "score_transcript", AsyncMock(return_value=[]))

    candidates = await worker.process_segment_candidates(segment.id)

    assert len(candidates) == 1
    assert candidates[0].status == CandidateStatus.SHORTLISTED.value
    assert candidates[0].score == 0
    assert candidates[0].safety_flags["automatic_fallback"] is True
    assert source_path.exists()
