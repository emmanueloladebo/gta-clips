"""The scorer must survive provider outages and truncated model replies."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from packages.shared.enums import SegmentStatus, SessionStatus
from packages.shared.models import Segment, Streamer, StreamSession, SystemConfig, Transcript
from packages.shared.schemas import GroqScoringPayload, HighlightCandidateScoring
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
async def test_disabled_primary_falls_back_to_fast_groq_before_openrouter(
    db_session, mock_session_factory, monkeypatch
):
    db_session.add_all([
        SystemConfig(key="router_enabled", value="false"),
        SystemConfig(key="primary_provider", value="9router"),
        SystemConfig(key="groq_enabled", value="true"),
        SystemConfig(key="openrouter_enabled", value="true"),
    ])
    await db_session.commit()

    monkeypatch.setattr("workers.candidate_worker.AsyncSessionLocal", mock_session_factory)
    worker = GroqCandidateWorker()
    worker.router_api_key = "test-router"
    worker.router_base_url = "https://router.invalid/v1"
    worker.groq_api_key = "test-groq"
    worker.groq_base_url = "https://groq.invalid/v1"
    worker.openrouter_api_key = "test-openrouter"
    worker.openrouter_base_url = "https://openrouter.invalid/v1"

    calls = []

    async def fake_call_llm(base_url, api_key, model_id, prompt, provider_name="LLM"):
        calls.append(provider_name)
        return GroqScoringPayload(
            highlights=[
                HighlightCandidateScoring(
                    hook_summary="test moment",
                    start_second=10.0,
                    end_second=40.0,
                    duration_seconds=30.0,
                    score=90.0,
                    excitement_score=88.0,
                    clarity_score=92.0,
                    why_highlight="A standout moment.",
                    evidence_quote="That was wild.",
                )
            ]
        )

    monkeypatch.setattr(worker, "_call_llm", fake_call_llm)

    highlights = await worker.score_transcript("(Speaker 0): That was wild.", 60.0)

    assert len(highlights) == 1
    assert calls == ["Groq/GPT-OSS"]


@pytest.mark.asyncio
async def test_groq_failure_falls_back_to_fastrouter_before_openrouter(
    db_session, mock_session_factory, monkeypatch
):
    settings_rows = {
        "router_enabled": "false",
        "primary_provider": "groq",
        "groq_enabled": "true",
        "fastrouter_enabled": "true",
        "openrouter_enabled": "true",
    }
    for key, value in settings_rows.items():
        row = (await db_session.execute(select(SystemConfig).where(SystemConfig.key == key))).scalar_one_or_none()
        if row:
            row.value = value
        else:
            db_session.add(SystemConfig(key=key, value=value))
    await db_session.commit()

    monkeypatch.setattr("workers.candidate_worker.AsyncSessionLocal", mock_session_factory)
    worker = GroqCandidateWorker()
    worker.router_api_key = "test-router"
    worker.router_base_url = "https://router.invalid/v1"
    worker.groq_api_key = "test-groq"
    worker.groq_base_url = "https://groq.invalid/v1"
    worker.fastrouter_api_key = "test-fastrouter"
    worker.fastrouter_base_url = "https://api.fastrouter.ai/api/v1"
    worker.fastrouter_model_id = "deepseek/deepseek-v4.1-flash-1214"
    worker.openrouter_api_key = "test-openrouter"
    worker.openrouter_base_url = "https://openrouter.invalid/v1"

    calls = []

    async def fake_call_llm(base_url, api_key, model_id, prompt, provider_name="LLM"):
        calls.append((provider_name, model_id))
        if provider_name == "Groq/GPT-OSS":
            raise candidate_worker.ProviderRejected("Groq/GPT-OSS rate limited (429)")
        return GroqScoringPayload(
            highlights=[
                HighlightCandidateScoring(
                    hook_summary="fastrouter moment",
                    start_second=10.0,
                    end_second=40.0,
                    duration_seconds=30.0,
                    score=91.0,
                    excitement_score=89.0,
                    clarity_score=92.0,
                    why_highlight="A standout moment.",
                    evidence_quote="That was wild.",
                )
            ]
        )

    monkeypatch.setattr(worker, "_call_llm", fake_call_llm)

    highlights = await worker.score_transcript("(Speaker 0): That was wild.", 60.0)

    assert len(highlights) == 1
    assert calls == [
        ("Groq/GPT-OSS", "openai/gpt-oss-120b"),
        ("FastRouter", "deepseek/deepseek-v4.1-flash-1214"),
    ]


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


def test_openrouter_chain_tries_the_configured_model_first():
    chain = candidate_worker.openrouter_model_chain("deepseek/deepseek-v4.1-flash")

    assert chain[0] == "deepseek/deepseek-v4.1-flash"
    assert "nvidia/nemotron-3.5-lightning:free" in chain
    assert len(chain) == len(set(chain))
    assert len(chain) <= 3


def test_openrouter_chain_does_not_repeat_a_free_model():
    chain = candidate_worker.openrouter_model_chain("nvidia/nemotron-3.5-lightning:free")

    assert chain.count("nvidia/nemotron-3.5-lightning:free") == 1


class _NoCreditsResponse:
    status_code = 402
    text = '{"error":{"message":"Insufficient credits"}}'

    def json(self):
        return {}

    def raise_for_status(self):
        raise AssertionError("a 402 should not be raised through httpx")


class _NoCreditsClient:
    """Stands in for httpx.AsyncClient and counts how often we are called."""

    calls = 0

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, *args, **kwargs):
        type(self).calls += 1
        return _NoCreditsResponse()


@pytest.mark.asyncio
async def test_empty_credit_balance_is_not_retried(monkeypatch):
    _NoCreditsClient.calls = 0
    monkeypatch.setattr("workers.candidate_worker.httpx.AsyncClient", _NoCreditsClient)

    worker = GroqCandidateWorker()
    with pytest.raises(candidate_worker.ProviderRejected):
        await worker._call_llm(
            base_url="https://openrouter.ai/api/v1",
            api_key="test-key",
            model_id="deepseek/deepseek-v4.1-flash",
            prompt="score this",
        )

    assert _NoCreditsClient.calls == 1


class _ProseClient:
    """Answers 200 with talk instead of JSON; a retry would waste a call."""

    calls = 0

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, *args, **kwargs):
        type(self).calls += 1

        class _Resp:
            status_code = 200
            text = ""

            def json(self):
                return {
                    "choices": [
                        {
                            "message": {"content": "The best moment is around 30 seconds."},
                            "finish_reason": "stop",
                        }
                    ]
                }

            def raise_for_status(self):
                return None

        return _Resp()


class _StatusClient:
    """Returns the same error response every call and counts attempts."""

    calls = 0
    status_code = 400
    text = '{"error":{"message":"Failed to validate JSON","code":"json_validate_failed"}}'

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, *args, **kwargs):
        type(self).calls += 1

        class _Resp:
            status_code = type(self).status_code
            text = type(self).text

            def json(self):
                return {}

            def raise_for_status(self):
                raise AssertionError("non-2xx should go through ProviderRejected")

        return _Resp()


@pytest.mark.asyncio
async def test_groq_json_validation_error_is_not_retried(monkeypatch):
    _StatusClient.calls = 0
    _StatusClient.status_code = 400
    _StatusClient.text = '{"error":{"message":"Failed to validate JSON","code":"json_validate_failed"}}'
    monkeypatch.setattr("workers.candidate_worker.httpx.AsyncClient", _StatusClient)

    worker = GroqCandidateWorker()
    with pytest.raises(candidate_worker.ProviderRejected):
        await worker._call_llm(
            base_url="https://api.groq.com/openai/v1",
            api_key="test-key",
            model_id="openai/gpt-oss-120b",
            prompt="score this",
            provider_name="Groq/GPT-OSS",
        )

    assert _StatusClient.calls == 1


@pytest.mark.asyncio
async def test_groq_rate_limit_is_not_retried(monkeypatch):
    _StatusClient.calls = 0
    _StatusClient.status_code = 429
    _StatusClient.text = '{"error":{"message":"Rate limit reached"}}'
    monkeypatch.setattr("workers.candidate_worker.httpx.AsyncClient", _StatusClient)

    worker = GroqCandidateWorker()
    with pytest.raises(candidate_worker.ProviderRejected):
        await worker._call_llm(
            base_url="https://api.groq.com/openai/v1",
            api_key="test-key",
            model_id="openai/gpt-oss-120b",
            prompt="score this",
            provider_name="Groq/GPT-OSS",
        )

    assert _StatusClient.calls == 1


@pytest.mark.asyncio
async def test_groq_payload_too_large_is_not_retried(monkeypatch):
    _StatusClient.calls = 0
    _StatusClient.status_code = 413
    _StatusClient.text = '{"error":{"message":"Request too large","code":"rate_limit_exceeded"}}'
    monkeypatch.setattr("workers.candidate_worker.httpx.AsyncClient", _StatusClient)

    worker = GroqCandidateWorker()
    with pytest.raises(candidate_worker.ProviderRejected):
        await worker._call_llm(
            base_url="https://api.groq.com/openai/v1",
            api_key="test-key",
            model_id="openai/gpt-oss-120b",
            prompt="score this",
            provider_name="Groq/GPT-OSS",
        )

    assert _StatusClient.calls == 1


class _CapturingClient:
    """Answers 200 with valid JSON and records the request body."""

    bodies = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, *args, **kwargs):
        type(self).bodies.append(kwargs.get("json") or {})

        class _Resp:
            status_code = 200
            text = ""

            def json(self):
                return {
                    "choices": [
                        {
                            "message": {"content": '{"highlights": [], "speakers": []}'},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                }

            def raise_for_status(self):
                return None

        return _Resp()


@pytest.mark.asyncio
async def test_groq_gpt_oss_uses_low_reasoning_and_room_for_the_answer(monkeypatch):
    _CapturingClient.bodies = []
    monkeypatch.setattr("workers.candidate_worker.httpx.AsyncClient", _CapturingClient)

    worker = GroqCandidateWorker()
    await worker._call_llm(
        base_url="https://api.groq.com/openai/v1",
        api_key="test-key",
        model_id="openai/gpt-oss-120b",
        prompt="score this",
        provider_name="Groq/GPT-OSS",
    )

    body = _CapturingClient.bodies[0]
    assert body["reasoning_effort"] == "low"
    assert body["max_tokens"] >= 4096


@pytest.mark.asyncio
async def test_fastrouter_deepseek_request_fits_model_output_limit(monkeypatch):
    _CapturingClient.bodies = []
    monkeypatch.setattr("workers.candidate_worker.httpx.AsyncClient", _CapturingClient)

    worker = GroqCandidateWorker()
    await worker._call_llm(
        base_url="https://api.fastrouter.ai/api/v1",
        api_key="test-key",
        model_id="deepseek/deepseek-v4.1-flash-1214",
        prompt="score this",
        provider_name="FastRouter",
    )

    body = _CapturingClient.bodies[0]
    assert body["model"] == "deepseek/deepseek-v4.1-flash-1214"
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 6000
    assert body["reasoning_effort"] == "none"
    assert "thinking" not in body


@pytest.mark.asyncio
async def test_unusable_json_is_not_retried(monkeypatch):
    _ProseClient.calls = 0
    monkeypatch.setattr("workers.candidate_worker.httpx.AsyncClient", _ProseClient)

    worker = GroqCandidateWorker()
    with pytest.raises(candidate_worker.ProviderRejected):
        await worker._call_llm(
            base_url="https://openrouter.ai/api/v1",
            api_key="test-key",
            model_id="nvidia/nemotron-3-ultra-550b-a55b:free",
            prompt="score this",
        )

    assert _ProseClient.calls == 1


def test_has_source_video_follows_the_file_on_disk(tmp_path):
    from packages.shared.models import Segment

    source = tmp_path / "segment.ts"
    source.write_bytes(b"captured")
    segment = Segment(
        session_id=1,
        sequence_num=1,
        file_path=str(source),
        duration_seconds=300,
    )

    assert candidate_worker.has_source_video(segment) is True

    source.unlink()
    assert candidate_worker.has_source_video(segment) is False


@pytest.mark.asyncio
async def test_backfill_retires_a_segment_whose_capture_is_gone(
    db_session, mock_session_factory, tmp_path, monkeypatch
):
    from workers import backfill

    segment, source_path = await _seed_segment(db_session, tmp_path)
    source_path.unlink()
    monkeypatch.setattr("workers.backfill.AsyncSessionLocal", mock_session_factory)

    # Drain the queue: other tests may leave rows behind, but ours must never
    # be handed out while its capture is gone.
    for _ in range(50):
        claimed = await backfill.claim_next()
        if claimed is None:
            break
        assert claimed != segment.id

    await db_session.refresh(segment)
    assert segment.status == SegmentStatus.FAILED.value
    assert "swept" in (segment.error_message or "")


@pytest.mark.asyncio
async def test_candidate_is_retired_when_its_capture_is_gone(
    db_session, mock_session_factory, tmp_path, monkeypatch
):
    from packages.shared.enums import CandidateStatus
    from packages.shared.models import Candidate
    from workers.render_worker import render_worker

    segment, source_path = await _seed_segment(db_session, tmp_path)
    candidate = Candidate(
        segment_id=segment.id,
        start_second=10.0,
        end_second=40.0,
        duration_seconds=30.0,
        score=90.0,
        excitement_score=88.0,
        clarity_score=91.0,
        hook_summary="A moment worth clipping",
        why_highlight="It lands a clean point.",
        evidence_quote="Trust has to be earned.",
        status=CandidateStatus.DETECTED.value,
    )
    db_session.add(candidate)
    await db_session.commit()

    source_path.unlink()
    monkeypatch.setattr("workers.render_worker.AsyncSessionLocal", mock_session_factory)

    clip = await render_worker.render_candidate_to_clip(candidate.id)

    assert clip is None
    await db_session.refresh(candidate)
    await db_session.refresh(segment)
    # Retired, not left at the front of the queue forever.
    assert candidate.status == CandidateStatus.REJECTED.value
    assert segment.status == SegmentStatus.FAILED.value


def test_backfill_uses_the_worker_instance_not_the_module():
    from workers import backfill

    assert callable(backfill.candidate_worker.process_segment_candidates)
    assert callable(backfill.candidate_worker.score_transcript)
