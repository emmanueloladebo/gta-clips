import shutil
import subprocess

import pytest

from packages.shared.edit_templates import (
    EDIT_PUNCH_POP,
    EDIT_SPEAKER_SPOTLIGHT,
    EDIT_TEMPLATE_META,
    EDIT_WHITE_FLARE,
    is_clear_edit_value,
    normalize_edit_style,
)
from workers.edit_templates import apply_edit_template, build_edit_filter
from workers.render_worker import FFmpegRenderWorker


def test_edit_template_catalogue_has_three_premade_edits():
    assert len(EDIT_TEMPLATE_META) == 3
    assert {item["key"] for item in EDIT_TEMPLATE_META} == {
        EDIT_PUNCH_POP,
        EDIT_WHITE_FLARE,
        EDIT_SPEAKER_SPOTLIGHT,
    }
    for item in EDIT_TEMPLATE_META:
        assert item["name"]
        assert item["description"]
        assert item["demo"].startswith("/demos/")
        assert item["poster"].startswith("/demos/")


def test_normalize_edit_style_handles_clean_and_invalid_values():
    assert normalize_edit_style("punch_pop") == EDIT_PUNCH_POP
    assert normalize_edit_style(" WHITE_FLARE ") == EDIT_WHITE_FLARE
    assert normalize_edit_style("speaker_spotlight") == EDIT_SPEAKER_SPOTLIGHT
    for clear in (None, "", "clean", "none", "off"):
        assert normalize_edit_style(clear) is None
    assert normalize_edit_style("not_a_real_edit") is None
    assert is_clear_edit_value("clean") is True
    assert is_clear_edit_value("") is True
    assert is_clear_edit_value("none") is True
    assert is_clear_edit_value("punch_pop") is False


def test_edit_filters_are_distinct_and_composable():
    punch = build_edit_filter(EDIT_PUNCH_POP, "square", 1080, 1920)
    flare = build_edit_filter(EDIT_WHITE_FLARE, "square", 1080, 1920)
    spotlight = build_edit_filter(EDIT_SPEAKER_SPOTLIGHT, "square", 1080, 1920)

    assert punch and flare and spotlight
    assert punch != flare != spotlight
    assert "rgbashift" in punch and "eq=contrast" in punch
    assert "blend=all_mode=screen" in flare and "noise" in flare and "vignette" in flare
    # Speaker Spotlight: full-width stacked panels (Twitch-desktop geometry),
    # same width with no gap, and a face-centered crop expression.
    assert "scale=1080:480" in spotlight
    assert "overlay=0:380" in spotlight
    assert "overlay=0:860" in spotlight
    assert "overlay=160:400" not in spotlight
    assert "crop=1080:1060" in spotlight
    # Finishing edits must not touch the headline band: it is cut off and
    # re-overlaid after the picture pass.
    assert "crop=1080:380:0:0[top]" in punch
    assert "crop=1080:380:0:0[top]" in flare
    assert "[top]overlay=0:0" in punch
    assert "[top]overlay=0:0" in flare


def test_build_edit_filter_handles_plain_landscape():
    punch = build_edit_filter(EDIT_PUNCH_POP, "switch_default", 1920, 1080)
    flare = build_edit_filter(EDIT_WHITE_FLARE, "switch_default", 1920, 1080)
    spotlight = build_edit_filter(EDIT_SPEAKER_SPOTLIGHT, "switch_default", 1920, 1080)

    assert punch and flare and spotlight
    assert "[final_v]" in punch
    assert "[final_v]" in flare
    # Speaker Spotlight always recomposes to a vertical spotlight canvas.
    assert "split=3[for_main][for_mainbg][for_spot]" in spotlight
    assert "scale=1080:480" in spotlight
    assert "pad=1080:1920:0:480" in spotlight


def test_output_spec_speaker_spotlight_is_vertical():
    worker = FFmpegRenderWorker()
    assert worker._output_spec("switch_default") == ("1920x1080", "16:9")
    assert worker._output_spec("square") == ("1080x1920", "9:16")
    assert worker._output_spec("switch_default", EDIT_SPEAKER_SPOTLIGHT) == ("1080x1920", "9:16")


def test_speaker_spotlight_tracks_mouth_motion_and_centers_face(tmp_path, monkeypatch):
    """The active speaker is chosen by mouth-region motion, not frame center."""
    import numpy as np
    import workers.facecam_detector as fd_mod
    from workers.facecam_detector import FacecamDetector

    detector = FacecamDetector()
    monkeypatch.setattr(detector, "probe_dimensions", lambda _p: (1080, 1920))

    # 4 samples at 2fps, tracking frames are 720x1280.
    frame_h, frame_w = 1280, 720
    boxes = [(100, 300, 60, 80), (420, 300, 60, 80)]  # left, right face
    frames = []
    for i in range(4):
        img = np.zeros((frame_h, frame_w, 3), dtype=np.uint8)
        # Right guest's mouth area toggles every sample -> high motion.
        if i % 2 == 0:
            img[335:375, 432:468, :] = 255
        frames.append(img)

    class _Cascade:
        def detectMultiScale(self, *_args, **_kwargs):
            return boxes

    detector.cascade = _Cascade()
    monkeypatch.setattr(fd_mod.cv2, "imread", lambda p: frames[int(str(p).split("_")[-1].split(".")[0])])
    monkeypatch.setattr(fd_mod.cv2, "cvtColor", lambda img, _code: img[:, :, 0])

    def _fake_extract(_video, _start, _dur, fps=1.0, scale_width=None):
        d = tmp_path / "frames"
        d.mkdir(exist_ok=True)
        files = []
        for i in range(4):
            f = d / f"f_{i:05d}.jpg"
            f.write_bytes(b"x")
            files.append(f)
        return d, files

    monkeypatch.setattr(detector, "_extract_interval_frames", _fake_extract)
    clip_file = tmp_path / "clip.mp4"
    clip_file.write_bytes(b"x")

    track, reason = detector.build_speaker_spotlight_track(str(clip_file), 0, 2.0)
    assert reason == "tracked"
    assert track is not None
    assert track["crop_w"] % 2 == 0 and track["crop_h"] % 2 == 0
    assert track["crop_w"] <= 1080 and track["crop_h"] <= 480
    assert track["crop_w"] < 1080, "crop must be narrower than the frame so it can move"
    assert track["switch_times"], "expected a switch to the moving-mouth guest"
    # Crop x expression should move toward the right guest's x region after switching.
    assert "t" in track["x_expr"]
    assert track["enable_expr"] != "0"
    assert "between(t," in track["enable_expr"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_apply_all_templates_produces_playable_vertical_clip(tmp_path):
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=1.2",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=1.2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(source),
        ],
        check=True,
        timeout=60,
    )
    for key in (EDIT_PUNCH_POP, EDIT_WHITE_FLARE, EDIT_SPEAKER_SPOTLIGHT):
        out = tmp_path / f"{key}.mp4"
        assert apply_edit_template(
            str(source), str(out), key,
            layout_key="square", duration_sec=1.2, width=1080, height=1920,
        )
        assert out.exists() and out.stat().st_size > 50000
