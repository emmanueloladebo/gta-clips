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
    assert "crop=760:420" in spotlight and "overlay=160:400" in spotlight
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
    assert "split=2[for_bg][for_src]" in spotlight
    assert "scale=1080:1920" in spotlight


def test_output_spec_speaker_spotlight_is_vertical():
    worker = FFmpegRenderWorker()
    assert worker._output_spec("switch_default") == ("1920x1080", "16:9")
    assert worker._output_spec("square") == ("1080x1920", "9:16")
    assert worker._output_spec("switch_default", EDIT_SPEAKER_SPOTLIGHT) == ("1080x1920", "9:16")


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
