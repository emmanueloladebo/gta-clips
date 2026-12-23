"""
FFmpeg finishing passes for the three premade clip edits.

Each template is applied after the base layout/headline render, keeping the
existing framing untouched and preserving the headline band. Audio sound
effects are mixed from small original WAV loops in workers/assets/sfx.
"""
from __future__ import annotations

import array
import logging
import os
import subprocess
import wave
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


SPOTLIGHT_H = 480
MAIN_PANEL_H = OUTPUT_H - HEADLINE_BAND_H - SPOTLIGHT_H  # 1060, like Twitch desktop


def _speaker_spotlight_filter(
    layout_key: str,
    width: int,
    height: int,
    speaker_track: dict | None = None,
) -> str:
    """
    Recompose a clip as full-width stacked panels, matching the Twitch desktop
    geometry but with a tracking active-speaker spotlight on top:

    - top band (0..380): original headline strip, preserved untouched
    - spotlight (0..1080 x 380..860): face-centered active speaker crop
    - main screen (0..1080 x 860..1920): both guests kept visible, same width,
      directly touching the spotlight with no gap
    """
    layout = (layout_key or "").lower()
    plain = layout == "switch_default"
    w = OUTPUT_W
    spot_h = SPOTLIGHT_H
    spot_y = 0 if plain else HEADLINE_BAND_H
    main_y = spot_y + spot_h
    main_h = OUTPUT_H - main_y
    band = HEADLINE_BAND_H

    # Spotlight crop: use the face-tracking plan when available, otherwise
    # fall back to a smooth left/right pan at a sensible head height.
    if speaker_track:
        crop_w = int(speaker_track.get("crop_w") or 760)
        crop_h = int(speaker_track.get("crop_h") or 338)
        x_expr = str(speaker_track.get("x_expr") or "0")
        y_expr = str(speaker_track.get("y_expr") or "0")
        enable_expr = str(speaker_track.get("enable_expr") or "0")
    else:
        crop_w = min(width, max(2, int(round(width * 0.62)) // 2 * 2))
        crop_h = min(height, max(2, int(round(crop_w / (w / float(spot_h)))) // 2 * 2))
        max_x = max(0, width - crop_w)
        x_expr = f"{max_x}*(0.5-0.5*cos(PI*mod(t,6)/3))"
        y_fallback = max(0, min(height - crop_h, int(round(height * 0.48 - crop_h / 2.0))))
        y_expr = str(y_fallback - (y_fallback % 2))
        enable_expr = "lt(abs(mod(t,3)),0.16)"

    if plain:
        split_head = "[0:v]split=3[for_main][for_mainbg][for_spot];"
        main_chain = (
            f"[for_mainbg]scale={w}:{main_h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{main_h},gblur=sigma=26,setsar=1[mainbg];"
            f"[for_main]scale={w}:{main_h}:force_original_aspect_ratio=decrease:"
            "flags=lanczos,setsar=1[mainfg];"
            "[mainbg][mainfg]overlay=x='(W-w)/2':y='(H-h)/2':format=auto[mainpanel];"
        )
        top_chain = ""
        headline_overlay = ""
    else:
        if layout == "square":
            main_crop = (
                f"crop={SQUARE_CARD}:{SQUARE_CARD}:{SQUARE_X}:{SQUARE_Y},"
            )
        else:
            main_crop = f"crop={width}:{height - band}:0:{band},"
        split_head = "[0:v]split=4[for_top][for_main][for_spot][for_bg];"
        main_chain = (
            f"[for_main]{main_crop}"
            f"scale={w}:{main_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={w}:{main_h},setsar=1[mainpanel];"
        )
        top_chain = (
            f"[for_top]crop={w}:{band}:0:0[top];"
            f"[for_bg]scale={w}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
            f"crop={w}:{OUTPUT_H},gblur=sigma=30,setsar=1[canvas];"
        )
        headline_overlay = "[withtop][top]overlay=0:0:format=auto[final_frame];"

    if plain:
        canvas_chain = (
            f"[mainpanel]pad={w}:{OUTPUT_H}:0:{main_y}:color=0x0D081A[canvas_main];"
        )
        overlay_canvas = "[canvas_main][spotpanel]overlay=0:0:format=auto[withspot];"
        final_label = "withspot"
    else:
        canvas_chain = ""
        overlay_canvas = (
            f"[canvas][mainpanel]overlay=0:{main_y}:format=auto[with_main];"
            "[with_main][spotpanel]overlay=0:"
            f"{spot_y}:format=auto[withspot];"
        )
        final_label = "withspot"

    chain = (
        f"{split_head}"
        f"{top_chain}"
        f"{main_chain}"
        f"[for_spot]crop={crop_w}:{crop_h}:x='{x_expr}':y='{y_expr}',"
        f"scale={w}:{spot_h}:flags=lanczos,setsar=1,"
        "drawbox=x=0:y=0:w=iw:h=ih:color=white@0.30:t=fill:"
        f"enable='{enable_expr}'[spotpanel];"
        f"{canvas_chain}"
        f"{overlay_canvas}"
    )
    if plain:
        return chain + (
            "[withspot]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.14:t=fill,"
            "eq=contrast=1.06:saturation=1.12,unsharp=5:5:0.30:5:5:0.0[final_v]"
        )
    return chain + (
        "[withspot]drawbox=x=0:y="
        f"{spot_y + spot_h - 2}:w={w}:h=2:color=white@0.22:t=fill[withline];"
        "[withline][top]overlay=0:0:format=auto[withtop];"
        "[withtop]eq=contrast=1.06:saturation=1.12,"
        "unsharp=5:5:0.30:5:5:0.0[final_v]"
    )


def build_edit_filter(
    template_key: str,
    layout_key: str = "square",
    width: int = OUTPUT_W,
    height: int = OUTPUT_H,
    speaker_track: dict | None = None,
) -> str | None:
    """Return the FFmpeg filter_complex for one finishing template."""
    key = normalize_edit_style(template_key)
    if not key:
        return None

    layout = (layout_key or "").lower()
    plain = layout == "switch_default"

    if key == EDIT_SPEAKER_SPOTLIGHT:
        return _speaker_spotlight_filter(layout, width, height, speaker_track=speaker_track)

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


def _write_event_sfx(sfx_path: Path, event_times: list[float], duration: float, out_path: Path) -> bool:
    """Place the short pop-whoosh at tracked speaker-switch times."""
    try:
        with wave.open(str(sfx_path), "rb") as w:
            channels = w.getnchannels()
            sr = w.getframerate()
            sampwidth = w.getsampwidth()
            frames = w.readframes(w.getnframes())
        if sampwidth != 2 or channels < 1:
            return False
        samples = array.array("h")
        samples.frombytes(frames)
        total_frames = int(max(0.1, duration) * sr)
        out = array.array("h", [0]) * (total_frames * channels)
        clip_frames = min(len(samples) // channels, int(sr * 0.9))
        segment = samples[: clip_frames * channels]
        wrote = False
        for event_time in sorted(event_times):
            start_frame = max(0, int((float(event_time) - 0.05) * sr))
            if start_frame >= total_frames:
                continue
            start = start_frame * channels
            take = min(len(segment), total_frames * channels - start)
            if take <= 0:
                continue
            out[start:start + take] = segment[:take]
            wrote = True
        if not wrote:
            return False
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(out.tobytes())
        return True
    except Exception as exc:
        logger.debug("Could not build event SFX track: %s", exc)
        return False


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
    duration = max(0.05, float(duration_sec))

    speaker_track = None
    if key == EDIT_SPEAKER_SPOTLIGHT:
        try:
            from workers.facecam_detector import facecam_detector

            speaker_track, reason = facecam_detector.build_speaker_spotlight_track(
                input_file, 0.0, duration, panel_ratio=1080 / float(SPOTLIGHT_H)
            )
            if not speaker_track:
                logger.info(
                    "Speaker Spotlight using fallback pan for %s (%s)",
                    Path(input_file).name,
                    reason,
                )
        except Exception as exc:
            logger.warning("Speaker Spotlight face tracking failed: %s", exc)
            speaker_track = None

    filter_str = build_edit_filter(
        key, layout_key, width, height, speaker_track=speaker_track
    )
    if not filter_str:
        return False

    cmd = ["ffmpeg", "-y", "-err_detect", "ignore_err", "-i", input_file]

    sfx_name, sfx_volume = SFX_FILES.get(key, ("", 0.0))
    sfx_path = SFX_DIR / sfx_name if sfx_name else None
    temp_event_sfx: Path | None = None
    use_loop_sfx = False
    use_event_sfx = False

    if sfx_path and sfx_path.exists():
        if key == EDIT_SPEAKER_SPOTLIGHT and speaker_track is not None:
            switch_times = speaker_track.get("switch_times") or []
            if switch_times:
                temp_event_sfx = Path(output_file).with_name(
                    f".sfx_{Path(output_file).stem}_{os.getpid()}.wav"
                )
                use_event_sfx = _write_event_sfx(sfx_path, switch_times, duration, temp_event_sfx)
        else:
            use_loop_sfx = True

    audio_map = "0:a?"
    if use_loop_sfx:
        cmd += ["-stream_loop", "-1", "-i", str(sfx_path)]
    elif use_event_sfx and temp_event_sfx is not None:
        cmd += ["-i", str(temp_event_sfx)]
    if use_loop_sfx or use_event_sfx:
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
    finally:
        if temp_event_sfx is not None:
            try:
                temp_event_sfx.unlink(missing_ok=True)
            except OSError:
                pass
