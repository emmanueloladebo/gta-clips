"""
Clip cutting policy: candidate timing must land on whole-sentence boundaries,
stay inside the [MIN, MAX] duration bounds, and be allowed to continue into the
next contiguous capture segment instead of cutting off mid-sentence.
"""
from packages.shared.config import settings
from workers.candidate_worker import find_utterance_bounds


def test_bounds_snap_to_complete_utterances():
    """Both edges land on whole-sentence boundaries, never mid-sentence."""
    utterances = [
        {"start": 0, "end": 20, "text": "a short introduction about the topic"},
        {"start": 20, "end": 55, "text": "she told him the truth about everything and he froze"},
        {"start": 55, "end": 95, "text": "then the whole chat started going crazy after that"},
    ]

    start, end = find_utterance_bounds(
        utterances=utterances,
        evidence_quote="she told him the truth about everything",
        fallback_start=25.0,
        fallback_end=40.0,
        segment_duration=300.0,
    )

    # Both edges must coincide with an utterance boundary (no mid-sentence cut).
    assert start in {0.0, 20.0, 55.0}
    assert end in {20.0, 55.0, 95.0}
    assert settings.MIN_CLIP_SECONDS <= (end - start) <= settings.MAX_CLIP_SECONDS


def test_bounds_continue_past_end_of_segment():
    """A moment running to the segment edge continues into the next segment."""
    utterances = [
        {"start": 230, "end": 245, "text": "so he looked at her and said something"},
        {"start": 245, "end": 262, "text": "and she could not believe what she heard"},
        {"start": 262, "end": 280, "text": "the whole room went completely silent"},
        {"start": 280, "end": 300, "text": "then came the final truth about the whole thing"},
    ]

    start, end = find_utterance_bounds(
        utterances=utterances,
        evidence_quote="the final truth about the whole thing",
        fallback_start=280.0,
        fallback_end=296.0,
        segment_duration=300.0,
    )

    # The clip spills past the 300s segment boundary so the sentence can finish.
    assert end > 300.0
    assert end <= 300.0 + settings.SEGMENT_CONTINUATION_SECONDS
    assert settings.MIN_CLIP_SECONDS <= (end - start) <= settings.MAX_CLIP_SECONDS


def test_bounds_never_exceed_hard_maximum():
    """An over-long AI window is trimmed to a whole-sentence boundary under MAX."""
    utterances = [
        {"start": 0, "end": 40, "text": "the opening sentence of the whole story"},
        {"start": 40, "end": 80, "text": "the second part of what was being said"},
        {"start": 80, "end": 125, "text": "the third part with more of the detail"},
        {"start": 125, "end": 200, "text": "the final drawn out conclusion of it all"},
    ]

    start, end = find_utterance_bounds(
        utterances=utterances,
        evidence_quote="the opening sentence of the whole story",
        fallback_start=0.0,
        fallback_end=200.0,
        segment_duration=300.0,
    )

    assert (end - start) <= settings.MAX_CLIP_SECONDS
    assert end == 80.0


def test_bounds_extend_short_window_to_minimum():
    """A too-short window is extended so it meets the minimum duration."""
    utterances = [{"start": 100, "end": 105, "text": "a single quick remark"}]

    start, end = find_utterance_bounds(
        utterances=utterances,
        evidence_quote="a single quick remark",
        fallback_start=100.0,
        fallback_end=105.0,
        segment_duration=300.0,
    )

    assert (end - start) >= settings.MIN_CLIP_SECONDS


def test_bounds_without_utterances_stay_within_segment():
    """With no transcript evidence the window never spills past the segment."""
    start, end = find_utterance_bounds(
        utterances=[],
        evidence_quote="",
        fallback_start=10.0,
        fallback_end=20.0,
        segment_duration=300.0,
    )

    assert end <= 300.0
    assert (end - start) >= settings.MIN_CLIP_SECONDS
