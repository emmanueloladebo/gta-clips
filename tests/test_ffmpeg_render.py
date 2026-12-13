"""
Acceptance Test 6: FFmpeg portrait rendering pipeline.
Verifies 1080x1920 MP4 formatting, audio normalization, subtitles, and safe framing.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.models import Streamer, StreamSession, Segment, Candidate, Clip
from packages.shared.enums import PlatformType, SegmentStatus, CandidateStatus, ApprovalStatus
from workers.render_worker import (
    FFmpegRenderWorker,
    TWITCH_FACE_PANEL_H,
    TWITCH_GAME_PANEL_H,
    HEADLINE_BAND_H,
    HEADLINE_PLATE_ALPHA,
    HEADLINE_PLATE_COLOR,
)


def test_ffmpeg_filter_construction():
    worker = FFmpegRenderWorker()

    # Square layout: a centre square card, inset over a blurred bg so it reads
    # as a card even when the source is already vertical.
    square = worker._square_filter(badge_y=100)
    assert "gblur" in square
    assert "overlay=(W-w)/2:(H-h)/2" in square
    assert "[final_v]" in square

    # Letterbox and square must not collapse to the same framing.
    letterbox = worker._letterbox_blur_filter(badge_y=100)
    assert letterbox != square
    assert "scale=1080:1080" not in letterbox

    # Punch-in is a deliberate zoom, not a plain full-frame crop.
    punch = worker._punch_in_filter(badge_y=100)
    assert "/1.35" in punch or "1.35" in punch
    assert punch != worker._fullscreen_fill_filter(badge_y=100)

    # Follow-speaker layout: portrait crop with a moving x expression
    follow = worker._follow_speaker_filter("crop=w=606:h=1080:x='0':y=0", badge_y=100)
    assert "crop=w=606:h=1080" in follow
    assert "scale=1080:1920" in follow
    assert "[final_v]" in follow


def test_switch_default_is_a_plain_landscape_cut():
    """Default Switch must stay the live 16:9 frame: no crop, no overlays."""
    worker = FFmpegRenderWorker()
    chain = worker._build_filter_for_layout(
        "switch_default", "does_not_exist.mp4", start_sec=0.0, duration_sec=10.0, badge_y=100
    )
    assert "scale=1920:1080" in chain
    assert "pad=1920:1080" in chain
    assert "force_original_aspect_ratio=decrease" in chain
    # A straight cut never paints a headline plate, badge or battle bar.
    assert "drawbox" not in chain
    assert "overlay" not in chain
    assert "gblur" not in chain
    assert chain.endswith("[final_v]")

    assert worker._output_spec("switch_default") == ("1920x1080", "16:9")
    assert worker._bar_geometry("switch_default") == (0, 0, 1920)
    assert worker._battle_frames(object(), 1.0, 5.0, "switch_default") is None


def test_twitch_desktop_filter_construction():
    worker = FFmpegRenderWorker()

    # With no confidently detected face, never put the watched video in the webcam panel.
    layout = worker._build_filter_for_layout(
        "twitch_desktop", "does_not_exist.mp4", start_sec=0.0, duration_sec=10.0, badge_y=100
    )
    assert "vstack=inputs=3" in layout
    assert f"color=c=0x1c2830:s=1080x{TWITCH_FACE_PANEL_H}" in layout
    assert f"crop=1080:{TWITCH_GAME_PANEL_H}" in layout
    # Bands must exactly fill the 1920px canvas (380 headline backdrop + face + game).
    assert 380 + TWITCH_FACE_PANEL_H + TWITCH_GAME_PANEL_H == 1920
    assert "[final_v]" in layout


def test_twitch_desktop_uses_selected_facecam_crop(monkeypatch):
    worker = FFmpegRenderWorker()
    monkeypatch.setattr(
        "workers.render_worker.facecam_detector.build_facecam_crop",
        lambda **_kwargs: ("crop=w=320:h=200:x=1450:y=700", "facecam"),
    )

    layout = worker._twitch_desktop_filter(
        "source.mp4", start_sec=0.0, duration_sec=10.0, badge_y=100
    )

    assert "[0:v]crop=w=320:h=200:x=1450:y=700" in layout
    assert "color=c=0x1c2830" not in layout
    assert "[facepanel]" in layout


def test_headline_plate_is_opaque():
    """The headline band must be fully opaque so re-burning erases the old card."""
    assert HEADLINE_PLATE_ALPHA == 1.0
    worker = FFmpegRenderWorker()
    tail = worker._headline_tail("composed", badge_y=100)
    assert f"color={HEADLINE_PLATE_COLOR}@1.0" in tail
    assert f"h={HEADLINE_BAND_H}" in tail
    assert "[final_v]" in tail


def test_download_variant_bucket_is_stable_and_grouped():
    """The same user always gets the same cut, and users spread across groups."""
    worker = FFmpegRenderWorker()

    assert worker._download_variant_bucket(7, 42) == worker._download_variant_bucket(7, 42)

    buckets = {worker._download_variant_bucket(user, 42) for user in range(1, 31)}
    assert len(buckets) >= 2, "users must not all land in one group"
    assert buckets <= {0, 1, 2}


def test_download_variant_offsets_respect_the_minimum_length():
    worker = FFmpegRenderWorker()

    # A clip already at the minimum length cannot be trimmed at all.
    for bucket in (1, 2):
        assert worker._download_variant_offsets(bucket, 30.0) == (0.0, 0.0)

    # A longer clip is trimmed, but never below the minimum.
    for bucket in (1, 2):
        start, end = worker._download_variant_offsets(bucket, 60.0)
        assert start > 0 or end > 0
        assert 60.0 - start - end >= 30.0

    # Group 0 keeps the full clip.
    assert worker._download_variant_offsets(0, 90.0) == (0.0, 0.0)


def test_download_variant_is_a_shorter_stream_copy(tmp_path):
    """A delivery variant must be a real, shorter cut of the master."""
    import subprocess

    master = str(tmp_path / "master.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=40",
         "-c:v", "libx264", "-preset", "ultrafast",
         "-x264-params", "keyint=30:min-keyint=30:scenecut=0", master],
        check=True,
    )

    worker = FFmpegRenderWorker()
    out = tmp_path / "variant.mp4"
    result = worker._render_download_variant_sync(master, out, 1.6, 1.2, 40.0)

    assert result is not None and Path(result).exists()

    def duration(path):
        raw = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            stdout=subprocess.PIPE,
        ).stdout.decode().strip()
        return float(raw)

    assert duration(out) < duration(master) - 1.0


def test_silent_tail_detection_measures_real_silence(tmp_path):
    """The detector must find genuine silence in decoded audio (silencedetect does not)."""
    import subprocess

    src = str(tmp_path / "tone_then_silence.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "aevalsrc='0.4*sin(2*PI*440*t)*lt(t,9)':s=8000:d=12",
         src],
        check=True,
    )

    worker = FFmpegRenderWorker()
    dead = worker._silent_tail_seconds(src, 0.0, 12.0)
    assert 2.5 <= dead <= 3.5, f"expected about 3s of dead tail, got {dead}"

    # A clip that is audible to the end must report no dead tail.
    assert worker._silent_tail_seconds(src, 0.0, 8.0) == 0.0


def test_silent_tail_guard_trims_dead_audio(monkeypatch):
    """A long clip whose audio stops before its picture must not end in silence."""
    worker = FFmpegRenderWorker()
    monkeypatch.setattr(worker, "_silent_tail_seconds", lambda *a, **k: 4.0)

    parts = [("/captures/sess_1_seg_0.ts", 10.0, 60.0)]
    trimmed = worker._guard_silent_tail(parts)

    assert len(trimmed) == 1
    _fp, start, duration = trimmed[0]
    assert start == 10.0
    assert duration == pytest.approx(60.0 - 4.0 + 0.15)


def test_silent_tail_guard_slides_a_minimum_length_clip_back(monkeypatch):
    """A clip already at the minimum length keeps its length but ends on sound."""
    worker = FFmpegRenderWorker()
    monkeypatch.setattr(worker, "_silent_tail_seconds", lambda *a, **k: 4.0)

    parts = [("/captures/sess_1_seg_0.ts", 10.0, 30.0)]
    guarded = worker._guard_silent_tail(parts)

    assert len(guarded) == 1
    _fp, start, duration = guarded[0]
    assert start == 6.0
    assert duration == 30.0


def test_silent_tail_guard_leaves_a_healthy_clip_alone(monkeypatch):
    worker = FFmpegRenderWorker()
    monkeypatch.setattr(worker, "_silent_tail_seconds", lambda *a, **k: 0.4)

    parts = [("/captures/sess_1_seg_0.ts", 10.0, 30.0)]
    assert worker._guard_silent_tail(parts) == parts


def test_silent_tail_guard_never_ships_a_clip_shorter_than_the_minimum(monkeypatch):
    """When neither trim nor slide is safe, leave the clip rather than break length."""
    worker = FFmpegRenderWorker()
    monkeypatch.setattr(worker, "_silent_tail_seconds", lambda *a, **k: 20.0)

    parts = [("/captures/sess_1_seg_0.ts", 0.0, 20.0)]
    assert worker._guard_silent_tail(parts) == parts


@pytest.mark.asyncio
async def test_render_candidate_to_clip_and_24h_ttl(db_session: AsyncSession, tmp_path):
    worker = FFmpegRenderWorker()
    worker.output_dir = tmp_path

    # Setup Streamer, Session, Segment, Candidate
    streamer = Streamer(
        platform=PlatformType.TWITCH.value,
        channel_id="render_tester",
        channel_url="https://twitch.tv/render_tester",
        display_name="RenderTester",
    )
    db_session.add(streamer)
    await db_session.flush()

    session = StreamSession(streamer_id=streamer.id)
    db_session.add(session)
    await db_session.flush()

    dummy_seg_file = tmp_path / "raw_seg.mp4"
    dummy_seg_file.write_bytes(b"\x00" * 50000)

    # The dummy segment is not a real decodable video, so stub the ffmpeg encode
    # step; this test verifies clip bookkeeping (record fields + 24h TTL), not
    # the actual encoder output.
    def fake_run_ffmpeg(input_file, start_sec, duration_sec, output_file, filter_str, badge_file, bar_frames=None, timeout=300):
        assert bar_frames is None  # no battle on this Twitch segment
        with open(output_file, "wb") as fh:
            fh.write(b"\x00" * 60000)
        return True

    def fake_generate_thumbnail(video_file, output_thumb, at_second=1.0):
        with open(output_thumb, "wb") as fh:
            fh.write(b"\x00" * 2000)
        return True

    segment = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path=str(dummy_seg_file),
        duration_seconds=600.0,
        status=SegmentStatus.SCORED.value,
    )
    db_session.add(segment)
    await db_session.flush()

    cand = Candidate(
        segment_id=segment.id,
        start_second=30.0,
        end_second=55.0,
        duration_seconds=25.0,
        score=91.0,
        excitement_score=95.0,
        clarity_score=88.0,
        hook_summary="Double flip landing",
        why_highlight="Epic car stunt",
        evidence_quote="Did you see that flip?!",
        status=CandidateStatus.DETECTED.value,
    )
    db_session.add(cand)
    await db_session.commit()

    from unittest.mock import patch
    with patch("workers.render_worker.AsyncSessionLocal", return_value=db_session), \
         patch.object(worker, "_run_ffmpeg", side_effect=fake_run_ffmpeg), \
         patch.object(worker, "generate_thumbnail", side_effect=fake_generate_thumbnail):
        clip = await worker.render_candidate_to_clip(cand.id)

    assert clip is not None
    assert clip.resolution == "1080x1920"
    assert clip.aspect_ratio == "9:16"
    assert clip.approval_status == ApprovalStatus.PENDING_REVIEW.value
    assert Path(clip.portrait_video_path).exists()
    assert Path(clip.thumbnail_path).exists()

    # Crucial check: Clip expires_at must be exactly ~24 hours from creation
    expected_expiry = clip.created_at + timedelta(hours=24)
    assert abs((clip.expires_at - expected_expiry).total_seconds()) < 60
