"""
Speaker attribution tests: talk-time host heuristics, name resolution, and the
attribution directive injected into the scoring prompt.
"""
import pytest
from unittest.mock import AsyncMock, patch

from packages.shared.schemas import HighlightCandidateScoring, GroqScoringPayload, SpeakerLabel
from packages.shared.speakers import (
    build_speaker_directive,
    dominant_speaker_id,
    resolve_speaker_labels,
    speaker_talk_stats,
)
from workers.candidate_worker import GroqCandidateWorker


UTTERANCES = [
    {"speaker": 0, "start": 0.0, "end": 3.0, "text": "Hello everyone welcome back"},
    {"speaker": 1, "start": 3.0, "end": 6.0, "text": "Hey how are you doing"},
    {"speaker": 0, "start": 6.0, "end": 12.0, "text": "I want to talk about something today"},
    {"speaker": 2, "start": 12.0, "end": 13.0, "text": "Same here"},
]


def test_speaker_talk_stats_ranks_by_talk_time():
    stats = speaker_talk_stats(UTTERANCES)
    assert [s["speaker_id"] for s in stats] == [0, 1, 2]
    assert stats[0]["talk_seconds"] == 9.0
    # 9s of 13s total ~= 0.69
    assert 0.65 <= stats[0]["share"] <= 0.72


def test_dominant_speaker_is_the_longest_talker():
    assert dominant_speaker_id(UTTERANCES) == 0
    assert dominant_speaker_id([]) is None


def test_speaker_directive_names_host_and_flags_guests():
    directive = build_speaker_directive(UTTERANCES, host_name="Enzo")
    assert "Speaker 0" in directive
    assert "Enzo" in directive
    assert "Speaker 1" in directive
    assert "guest" in directive.lower()


def test_resolve_speaker_labels_merges_llm_names():
    stats = speaker_talk_stats(UTTERANCES)
    llm = [SpeakerLabel(speaker_id=0, name="Enzo", role="host"),
           SpeakerLabel(speaker_id=1, name="Ngozi", role="guest")]
    labels = resolve_speaker_labels(stats, llm, "Enzo")
    by_id = {l["speaker_id"]: l for l in labels}
    assert by_id[0]["name"] == "Enzo"
    assert by_id[1]["name"] == "Ngozi"
    # Speaker 2 was not named by the LLM -> generic guest fallback, never the host name
    assert by_id[2]["name"] == "Guest"
    assert by_id[2]["role"] == "guest"


def test_resolve_speaker_labels_falls_back_to_host_for_dominant():
    stats = speaker_talk_stats(UTTERANCES)
    labels = resolve_speaker_labels(stats, None, "Enzo")
    by_id = {l["speaker_id"]: l for l in labels}
    assert by_id[0]["name"] == "Enzo"
    assert by_id[0]["role"] == "host"
    assert by_id[1]["name"] == "Guest"


def test_resolve_speaker_labels_rejects_ungrounded_leaked_guest_name():
    stats = speaker_talk_stats(UTTERANCES)
    llm = [
        SpeakerLabel(speaker_id=0, name="2skiiii", role="host"),
        SpeakerLabel(speaker_id=1, name="Ngozi", role="guest"),
        SpeakerLabel(speaker_id=2, name="Amaya", role="guest"),
    ]
    labels = resolve_speaker_labels(
        stats,
        llm,
        "2skiiii",
        transcript_text="Look Amaya, let's restart. What's your name?",
    )
    by_id = {l["speaker_id"]: l for l in labels}
    assert by_id[0]["name"] == "2skiiii"
    # "Ngozi" was never spoken in the transcript -> must NOT leak onto this clip
    assert by_id[1]["name"] == "Guest"
    assert by_id[1]["role"] == "guest"
    # "Amaya" IS spoken in the transcript -> kept
    assert by_id[2]["name"] == "Amaya"


def test_prompt_contains_attribution_and_learning_sections():
    worker = GroqCandidateWorker()
    directive = build_speaker_directive(UTTERANCES, host_name="Enzo")
    prompt = worker.build_prompt(
        transcript_text="(Speaker 0): hi\n(Speaker 1): hey",
        duration_seconds=60.0,
        streamer_name="Enzo",
        speaker_directive=directive,
        speaker_count=3,
        learning_block="\n\nHOUSE HEADLINE STYLE:\nKeep it punchy.\n",
    )
    assert "SPEAKER ATTRIBUTION" in prompt
    assert "3 distinct speaker(s)" in prompt
    assert "HOUSE HEADLINE STYLE" in prompt
    # The LLM must return attribution fields.
    assert '"spoken_by"' in prompt
    assert '"speakers"' in prompt


@pytest.mark.asyncio
async def test_score_transcript_stashes_resolved_speakers():
    worker = GroqCandidateWorker()
    worker.router_api_key = "test_key"
    worker.router_base_url = "https://router.invalid"
    payload = GroqScoringPayload(
        highlights=[HighlightCandidateScoring(
            hook_summary="trust blowup",
            start_second=10.0,
            end_second=40.0,
            duration_seconds=30.0,
            score=90.0,
            excitement_score=88.0,
            clarity_score=92.0,
            why_highlight="A heated exchange.",
            evidence_quote="You never trusted me.",
            spoken_by="Ngozi",
        )],
        speakers=[SpeakerLabel(speaker_id=0, name="Enzo", role="host"),
                  SpeakerLabel(speaker_id=1, name="Ngozi", role="co_host")],
    )

    with patch.object(worker, "_call_llm", new=AsyncMock(return_value=payload)):
        result = await worker.score_transcript("(Speaker 0): hi\n(Speaker 1): hey", 60.0)

    assert len(result) == 1
    assert result[0].spoken_by == "Ngozi"
    assert [s.name for s in worker.last_speakers] == ["Enzo", "Ngozi"]
