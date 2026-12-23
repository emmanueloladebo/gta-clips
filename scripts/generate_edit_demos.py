"""Generate the demo preview videos for the three finishing edits.

Creates a synthetic two-guest vertical clip, applies each premade edit with the
real FFmpeg finishing pass (including sound effects), and writes lightweight
540x960 web previews + poster frames to apps/web/public/demos.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from workers.edit_templates import apply_edit_template  # noqa: E402

OUT = ROOT / "apps" / "web" / "public" / "demos"
OUT.mkdir(parents=True, exist_ok=True)

W, H = 1080, 1920
FPS = 30
DURATION = 7.0
BAND = 380
CARD = 884
CARD_X, CARD_Y = (W - CARD) // 2, (H - CARD) // 2
SR = 48000


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        ]
        if sys.platform == "win32"
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


F_HEAD = _font(58, True)
F_LABEL = _font(34, True)
F_SMALL = _font(24, True)
F_TINY = _font(20, False)


def _rounded(draw: ImageDraw.ImageDraw, box, radius, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _draw_presenter(draw, cx, cy, accent, label, active, phase):
    bob = int(6 * math.sin(phase * 2.2)) if active else 0
    cy += bob
    # torso
    _rounded(draw, (cx - 150, cy + 105, cx + 150, cy + 335), 78, fill=(28, 20, 48))
    # head
    draw.ellipse((cx - 96, cy - 96, cx + 96, cy + 96), fill=(236, 226, 250))
    # hair cap
    draw.pieslice((cx - 100, cy - 112, cx + 100, cy + 88), 180, 360, fill=(33, 23, 58))
    # shoulders accent stripe
    _rounded(draw, (cx - 112, cy + 206, cx + 112, cy + 230), 12, fill=accent)
    # name plate
    text_w = draw.textlength(label, font=F_LABEL)
    _rounded(
        draw,
        (cx - text_w / 2 - 26, cy + 360, cx + text_w / 2 + 26, cy + 422),
        18,
        fill=(12, 9, 24),
        outline=accent if active else (60, 52, 86),
        width=4 if active else 2,
    )
    draw.text((cx - text_w / 2, cy + 372), label, font=F_LABEL, fill=(250, 248, 255))


def _draw_frame(frame_idx: int) -> Image.Image:
    t = frame_idx / FPS
    img = Image.new("RGB", (W, H), (13, 8, 26))
    draw = ImageDraw.Draw(img)

    # Backdrop arena
    draw.rectangle((0, BAND, W, H), fill=(19, 13, 38))
    draw.ellipse((90, 430, 990, 1330), fill=(27, 18, 53))
    draw.ellipse((640, 1180, 1100, 1640), outline=(123, 44, 191), width=2)
    draw.ellipse((20, 1230, 360, 1570), outline=(255, 77, 77), width=2)

    # Top headline plate
    draw.rectangle((0, 0, W, BAND), fill=(8, 10, 15))
    # Badge card
    _rounded(draw, (120, 108, 960, 282), 28, fill=(255, 255, 255))
    headline = "WHEN THE HOOK HITS"
    tw = draw.textlength(headline, font=F_HEAD)
    draw.text(((W - tw) / 2, 132), headline, font=F_HEAD, fill=(12, 10, 22))
    _rounded(draw, ((W - 150) / 2, 232, (W + 150) / 2, 244), 6, fill=(255, 77, 77))

    # Square guest card
    _rounded(draw, (CARD_X - 8, CARD_Y - 8, CARD_X + CARD + 8, CARD_Y + CARD + 8), 42, fill=(255, 255, 255))
    half = CARD // 2
    _rounded(draw, (CARD_X, CARD_Y, CARD_X + half - 2, CARD_Y + CARD), 32, fill=(40, 27, 76))
    _rounded(draw, (CARD_X + half + 2, CARD_Y, CARD_X + CARD, CARD_Y + CARD), 32, fill=(58, 28, 48))
    draw.rectangle((CARD_X + half - 2, CARD_Y, CARD_X + half + 2, CARD_Y + CARD), fill=(13, 8, 26))

    left_active = int(t // 3) % 2 == 0
    for i, (label, accent, active) in enumerate(
        (
            ("ADA", (176, 124, 255), left_active),
            ("KAI", (255, 108, 108), not left_active),
        )
    ):
        cx = CARD_X + half // 2 + i * half
        if active:
            _rounded(
                draw,
                (cx - half // 2 + 14, CARD_Y + 16, cx + half // 2 - 14, CARD_Y + CARD - 16),
                28,
                outline=accent,
                width=5,
            )
            pill_x = cx - 62
            _rounded(draw, (pill_x, CARD_Y + 36, pill_x + 124, CARD_Y + 76), 20, fill=accent)
            text = "ON MIC"
            tw = draw.textlength(text, font=F_TINY)
            draw.text((cx - tw / 2, CARD_Y + 43), text, font=F_TINY, fill=(15, 10, 24))
        _draw_presenter(draw, cx, CARD_Y + 420, accent, label, active, t + i * 0.6)

    # Bottom waveform / captions
    bars = 40
    base_y = 1640
    total_w = 760
    step = total_w / bars
    for i in range(bars):
        x = 160 + i * step
        energy = 0.5 + 0.5 * math.sin(t * 6.2 + i * 0.7) * math.sin(t * 2.4 + i * 0.23)
        if (left_active and i < bars // 2) or ((not left_active) and i >= bars // 2):
            h = int(20 + 150 * abs(energy))
            color = (176, 124, 255) if left_active else (255, 108, 108)
        else:
            h = int(10 + 40 * abs(energy))
            color = (74, 62, 112)
        _rounded(draw, (x, base_y - h // 2, x + step - 6, base_y + h // 2), 4, fill=color)

    caption = "Two guests. One live room. Every beat framed for the feed."
    tw = draw.textlength(caption, font=F_TINY)
    draw.text(((W - tw) / 2, 1760), caption, font=F_TINY, fill=(170, 162, 198))
    brand = "KLYPA · FINISHING EDIT DEMO"
    tw = draw.textlength(brand, font=F_TINY)
    draw.text(((W - tw) / 2, 1812), brand, font=F_TINY, fill=(110, 102, 140))
    return img


def _make_audio(path: Path) -> None:
    dur = DURATION
    t = np.arange(int(SR * dur)) / SR
    # warm pad
    pad = (
        0.22 * np.sin(2 * np.pi * 130.81 * t)
        + 0.18 * np.sin(2 * np.pi * 196.0 * t)
        + 0.12 * np.sin(2 * np.pi * 261.63 * t)
    ) * (0.75 + 0.25 * np.sin(2 * np.pi * 0.35 * t))
    # gentle kick each second
    kick = np.zeros_like(t)
    for beat in np.arange(0.25, dur, 1.0):
        local = np.clip(t - beat, 0, None)
        mask = t >= beat
        env = np.exp(-local * 22) * mask
        kick += (0.42 * np.sin(2 * np.pi * 58 * local) + 0.10 * np.sin(2 * np.pi * 110 * local)) * env
    # light hats
    rng = np.random.default_rng(3)
    noise = rng.normal(0, 1, len(t))
    noise = np.convolve(noise, [1, -1], mode="same")
    hats = np.zeros_like(t)
    for beat in np.arange(0.75, dur, 1.0):
        local = np.clip(t - beat, 0, None)
        hats += noise * np.exp(-local * 70) * (t >= beat) * 0.10
    mix = pad * 0.55 + kick + hats
    mix = mix / (np.max(np.abs(mix)) or 1.0) * 0.55
    pcm = np.int16(np.clip(mix, -1, 1) * 32767)
    stereo = np.column_stack([pcm, pcm]).reshape(-1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(stereo.tobytes())


def _run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or b"").decode("utf-8", "replace")[-1200:])


def main() -> None:
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is required to generate demos")

    with tempfile.TemporaryDirectory(prefix="klypa_demo_") as tmp_str:
        tmp = Path(tmp_str)
        base_audio = tmp / "base.wav"
        _make_audio(base_audio)

        base_mp4 = tmp / "base.mp4"
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
            "-i", str(base_audio),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
            str(base_mp4),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        assert proc.stdin is not None
        for i in range(int(DURATION * FPS)):
            frame = _draw_frame(i)
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        err = proc.stderr.read() if proc.stderr else b""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(err.decode("utf-8", "replace")[-1200:])

        demos = (
            ("punch_pop", "punch-pop", 1.0),
            ("white_flare", "white-flare", 0.35),
            ("speaker_spotlight", "speaker-spotlight", 0.9),
        )
        requested = set(sys.argv[1:])
        if requested:
            demos = tuple(item for item in demos if item[1] in requested)
        for key, slug, poster_at in demos:
            raw_finish = tmp / f"{slug}-full.mp4"
            if not apply_edit_template(
                str(base_mp4), str(raw_finish), key,
                layout_key="square", duration_sec=DURATION, width=W, height=H,
            ):
                raise RuntimeError(f"Edit template {key} failed while generating demo")
            out_mp4 = OUT / f"{slug}.mp4"
            _run([
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(raw_finish),
                "-vf", "scale=540:960:flags=lanczos",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                str(out_mp4),
            ])
            poster = OUT / f"{slug}.jpg"
            _run([
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", str(poster_at), "-i", str(raw_finish),
                "-frames:v", "1", "-vf", "scale=540:960:flags=lanczos", "-q:v", "4",
                str(poster),
            ])
            print(f"{slug}: {out_mp4.stat().st_size} bytes, poster {poster.stat().st_size} bytes")


if __name__ == "__main__":
    main()
