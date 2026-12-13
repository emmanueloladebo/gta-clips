"""Clips kept per capture segment.

The scorer is asked for several moments per segment. These tests pin the hard
ceiling that stops one rich segment from flooding the review queue.
"""
from packages.shared.config import settings
from packages.shared.schemas import HighlightCandidateScoring
from workers.candidate_worker import select_viral_highlights


def _moment(index: int, score: float) -> HighlightCandidateScoring:
    start = float(index * 40)
    return HighlightCandidateScoring(
        hook_summary=f"Moment {index}",
        start_second=start,
        end_second=start + 30.0,
        duration_seconds=30.0,
        score=score,
        excitement_score=score,
        clarity_score=score,
        why_highlight=f"Reason {index}",
        evidence_quote=f"Quote {index}",
    )


def test_clip_cap_defaults_to_four():
    assert settings.MAX_CLIPS_PER_SEGMENT == 4


def test_viral_threshold_defaults_to_seventy():
    assert settings.VIRAL_SCORE_THRESHOLD == 70.0


def test_cap_keeps_only_the_strongest_moments():
    moments = [_moment(i, 90.0 - i) for i in range(6)]

    kept = select_viral_highlights(moments, threshold=75.0, max_clips=4)

    assert len(kept) == 4
    assert [m.score for m in kept] == [90.0, 89.0, 88.0, 87.0]


def test_below_threshold_moments_are_dropped_before_the_cap():
    moments = [_moment(0, 90.0), _moment(1, 60.0), _moment(2, 50.0)]

    kept = select_viral_highlights(moments, threshold=75.0, max_clips=4)

    assert len(kept) == 1
    assert kept[0].score == 90.0


def test_fewer_than_the_cap_is_left_untouched():
    moments = [_moment(0, 88.0), _moment(1, 81.0)]

    kept = select_viral_highlights(moments, threshold=75.0, max_clips=4)

    assert len(kept) == 2


def test_cap_of_zero_still_keeps_one_moment():
    moments = [_moment(0, 88.0), _moment(1, 81.0)]

    kept = select_viral_highlights(moments, threshold=75.0, max_clips=0)

    assert len(kept) == 1
