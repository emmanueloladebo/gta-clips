"""
FFmpeg finishing passes for the three premade clip edits.

Each template is applied after the base layout/headline render, keeping the
existing framing untouched and preserving the headline band. Audio sound
effects are mixed from small original WAV loops in workers/assets/sfx.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from packages.shared.config import settings
from packages.shared.edit_templates import (
    EDIT_PUNCH_POP,
    EDIT_SPEAKER_SPOTLIGHT,
    EDIT_WHITE_FLARE,
    normalize_edit_style,
)

logger = logging.getLogger("edit_templates")

# Same canvas geometry as the render worker.
OUTPUT_W = 1080
OUTPUT_H = 1920
HEADLINE_BAND_H = 380
LANDSCAPE_W = 1920
LANDSCAPE_H = 1080
SQUARE_CARD = int(OUTPUT_W * 0.82) // 2 * 2  # 884
SQUARE_X = (OUTPUT_W - SQUARE_CARD) // 2
SQUARE_Y = (OUTPUT_H - SQUARE_CARD) // 2

SFX_DIR = Path(__file__).resolve().parent / "assets" / "sfx"
SFX_FILES = {
    EDIT_PUNCH_POP: ("punch_pop.wav", 0.32),
    EDIT_WHITE_FLARE: ("white_flare.wav", 0.28),
    EDIT_SPEAKER_SPOTLIGHT: ("speaker_spotlight.wav", 0.30),
}


def _punch_chain(in_label: str, w: int, h: int, out_label: str) -> str:
    sw = int(round(w * 1.10))
    sh = int(round(h * 1.10))
    ox = max(0, (sw - w) // 2)
    oy = max(0, (sh - h) // 2)
    ax = max(8, int(round(w * 0.022)))
    ay = max(6, int(round(h * 0.012)))
    return (
        f"[{in_label}]scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=bilinear,"
        f"crop={w}:{h}:x='{ox}+{ax}*sin(2*PI*t*1.1)':y='{oy}+{ay}*sin(2*PI*t*1.1+1.2)',"
        "drawbox=x=0:y=0:w=iw:h=ih:color=white@0.20:t=fill:enable='lt(mod(t,2.0),0.10)',"
        "eq=contrast=1.08:saturation=1.16:brightness=0.01,"
        "rgbashift=rh=2:bh=-2,unsharp=5:5:0.30:5:5:0.0"
        f"[{out_label}]"
    )


def _flare_chain(in_label: str, out_label: str) -> str:
    return (
        f"[{in_label}]split=2[fl_a][fl_b];"
        "[fl_b]gblur=sigma=18,eq=brightness=0.16:saturation=1.08[fl_glow];"
        "[fl_a][fl_glow]blend=all_mode=screen:all_opacity=0.22,"
        "eq=contrast=1.10:saturation=1.16:brightness=0.015,"
        "drawbox=x=0:y=0:w=iw:h=ih:color=white@0.30:t=fill:enable='lt(mod(t,3.2),0.10)',"
        "drawbox=x=0:y=0:w=iw:h=ih:color=white@0.14:t=fill:"
        "enable='between(mod(t,3.2),0.26,0.40)',"
        "noise=alls=4:allf=t+u,unsharp=5:5:0.35:5:5:0.0,vignette=PI/5"
        f"[{out_label}]"
    )


def _speaker_spotlight_filter(layout_key: str, width: int, height: int) -> str:
    """
    Recompose a clip as a vertical Speaker Spotlight frame:

    - top band (0..380): original headline strip, preserved untouched
    - spotlight (160..920 x 400..820): active speaker crop that slides between
      the left and right guest every 3 seconds, with a white flare on the switch
    - main screen (840..1920): both guests kept visible on a blurred backdrop
    """
    layout = (layout_key or "").lower()
    plain = layout == "switch_default"
    w, h = OUTPUT_W, OUTPUT_H
    band = HEADLINE_BAND_H

    # Source picture used for the main screen and the active-speaker crop.
    if plain:
        source_crop = "[for_src]null[src];"
        top_chain = ""
    elif layout == "square":
        source_crop = (
            f"[for_src]crop={SQUARE_CARD}:{SQUARE_CARD}:{SQUARE_X}:{SQUARE_Y},"
            "setsar=1[src];"
        )
        top_chain = f"[for_top]crop={w}:{band}:0:0[top];"
    else:
        source_crop = (
            f"[for_src]crop={width}:{height - band}:0:{band},setsar=1[src];"
        )
        top_chain = f"[for_top]crop={w}:{band}:0:0[top];"

    # Active speaker slides between left guest (x=0) and right guest (x=760)
    # every 6 seconds: hold left, quick slide to right around t=2.5..2.85s,
    # hold right, quick slide back around t=5.5..5.85s.
    p = "mod(t,6)"
    slide_x = (
        f"760*if(lt({p},2.5),0,"
        f"if(lt({p},2.85),sin(PI/2*({p}-2.5)/0.35),"
        f"if(lt({p},5.5),1,"
        f"if(lt({p},5.85),cos(PI/2*({p}-5.5)/0.35),0))))"
    )

    split_head = (
        "[0:v]split=2[for_bg][for_src];"
        if plain
        else "[0:v]split=3[for_top][for_bg][for_src];"
    )
    chain = (
        f"{split_head}"
        f"[for_bg]scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},gblur=sigma=30,setsar=1[bg];"
        f"{top_chain}"
        f"{source_crop}"
        "[src]split=2[main_src][spot_src];"
        "[main_src]scale=1032:800:force_original_aspect_ratio=decrease:flags=lanczos,"
        "setsar=1[mainfg];"
        "[bg]drawbox=x=0:y=840:w=1080:h=1080:color=black@0.30:t=fill[canvas];"
        "[canvas][mainfg]overlay=x='(W-w)/2':y='840+(1080-h)/2':format=auto[withmain];"
        "[spot_src]scale=1520:-2:flags=lanczos,"
        f"crop=760:420:x='{slide_x}':y='(ih-oh)/2',setsar=1[spot];"
        "[withmain]drawbox=x=148:y=388:w=784:h=444:color=black@0.55:t=fill[shadow];"
        "[shadow][spot]overlay=160:400:format=auto[withspot];"
        "[withspot]drawbox=x=160:y=400:w=760:h=420:color=white@0.88:t=4,"
        "drawbox=x=160:y=400:w=760:h=420:color=white@0.34:t=fill:"
        "enable='lt(abs(mod(t,3)),0.16)'[spotfin];"
    )
    if plain:
        return chain + (
            "[spotfin]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.18:t=fill,"
            "eq=contrast=1.06:saturation=1.12,unsharp=5:5:0.30:5:5:0.0[final_v]"
        )
    return chain + (
        "[spotfin][top]overlay=0:0:format=auto[withtop];"
        "[withtop]eq=contrast=1.06:saturation=1.12,"
        "unsharp=5:5:0.30:5:5:0.0[final_v]"
    )


def build_edit_filter(
    template_key: str,
    layout_key: str = "square",
    width: int = OUTPUT_W,
    height: int = OUTPUT_H,
) -> str | None:
    """Return the FFmpeg filter_complex for one finishing template."""
    key = normalize_edit_style(template_key)
    if not key:
        return None

    layout = (layout_key or "").lower()
    plain = layout == "switch_default"

    if key == EDIT_SPEAKER_SPOTLIGHT:
        return _speaker_spotlight_filter(layout, width, height)

    if plain:
        if key == EDIT_PUNCH_POP:
            return _punch_chain("0:v", width, height, "final_v")
        return _flare_chain("0:v", "final_v")

    pic_h = height - HEADLINE_BAND_H
    pre = (
        "[0:v]split=2[top_src][pic_full];"
        f"[top_src]crop={width}:{HEADLINE_BAND_H}:0:0[top];"
        f"[pic_full]crop={width}:{pic_h}:0:{HEADLINE_BAND_H}[pic_src];"
    )
    if key == EDIT_PUNCH_POP:
        fx = _punch_chain("pic_src", width, pic_h, "pic_fx")
    else:
        fx = _flare_chain("pic_src", "pic_fx")
    tail = (
        f";[pic_fx]pad={width}:{height}:0:{HEADLINE_BAND_H}:color=0x080A0F[padded];"
        "[padded][top]overlay=0:0:format=auto[final_v]"
    )
    return pre + fx + tail


def apply_edit_template(
    input_file: str,
    output_file: str,
    template_key: str,
    layout_key: str = "square",
    duration_sec: float = 30.0,
    width: int = OUTPUT_W,
    height: int = OUTPUT_H,
    timeout: int = 600,
) -> bool:
    """
    Apply a finishing template to a rendered clip and mix its sound effect.

    Returns True only when FFmpeg produced a healthy MP4. A missing SFX asset
    degrades gracefully to a video-only finishing pass.
    """
    key = normalize_edit_style(template_key)
    if not key:
        return False
    filter_str = build_edit_filter(key, layout_key, width, height)
    if not filter_str:
        return False

    duration = max(0.05, float(duration_sec))
    cmd = ["ffmpeg", "-y", "-err_detect", "ignore_err", "-i", input_file]

    sfx_name, sfx_volume = SFX_FILES.get(key, ("", 0.0))
    sfx_path = SFX_DIR / sfx_name if sfx_name else None
    use_sfx = bool(sfx_path and sfx_path.exists())

    audio_map = "0:a?"
    if use_sfx:
        cmd += ["-stream_loop", "-1", "-i", str(sfx_path)]
        audio_filter = (
            f"[1:a]volume={sfx_volume},atrim=0:{duration:.3f},asetpts=PTS-STARTPTS[sfx];"
            "[0:a]aresample=async=1:first_pts=0[orig];"
            "[orig][sfx]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
            f"atrim=0:{duration:.3f}[final_a]"
        )
        filter_str = f"{filter_str};{audio_filter}"
        audio_map = "[final_a]"

    cmd += [
        "-filter_complex", filter_str,
        "-map", "[final_v]",
        "-map", audio_map,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-b:v", settings.RENDER_BITRATE,
        "-r", "30",
        "-fps_mode", "cfr",
        "-x264-params", "keyint=30:min-keyint=30:scenecut=0",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-t", f"{duration:.3f}",
        "-max_muxing_queue_size", "2048",
        "-movflags", "+faststart",
        output_file,
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        ok = (
            res.returncode == 0
            and Path(output_file).exists()
            and Path(output_file).stat().st_size > 50000
        )
        if not ok:
            tail = (res.stderr or b"").decode("utf-8", "replace")[-600:]
            logger.warning("Edit template %s failed for %s: %s", key, Path(input_file).name, tail)
        return ok
    except Exception as exc:
        logger.warning("Edit template %s errored for %s: %s", key, Path(input_file).name, exc)
        return False
