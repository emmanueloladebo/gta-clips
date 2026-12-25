"""
Guest tile filler.

On a co-hosted TikTok live, a guest who has not turned their camera on appears
as a black rectangle with a loading spinner. Nobody can tell who they are, and
the name is often not spoken either, so the clip is left with an anonymous black
box.

This module finds such a tile and paints the guest's real TikTok avatar into it:
a circular picture, a ring, and their handle underneath. It is deliberately
conservative — it only draws over a tile that is verifiably empty — and does
nothing at all when that cannot be established, so a genuinely dark scene is
never covered by an avatar card.

`render_frames()` returns raw RGBA frames for FFmpeg's rawvideo input, the same
mechanism the live battle bar uses, so no second encode is needed.
"""
from __future__ import annotations

import io
import logging
import math
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("guest_tile")

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)

# A tile is "empty" when almost every pixel is near-black and the region has no
# colour variance. The loading spinner is white on black, so the threshold is
# about brightness, not edges.
EMPTY_LUMA_MAX = 34
EMPTY_PIXEL_SHARE = 0.965
# The tile must be reasonably large, otherwise a dark patch of gameplay would
# qualify. Fractions of the frame.
MIN_TILE_W = 0.18
MIN_TILE_H = 0.30

_font_cache: Dict[int, ImageFont.ImageFont] = {}


def _font(size: float) -> ImageFont.ImageFont:
    size = max(8, int(round(size)))
    cached = _font_cache.get(size)
    if cached is not None:
        return cached
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size)
                _font_cache[size] = font
                return font
            except Exception:
                continue
    font = ImageFont.load_default()
    _font_cache[size] = font
    return font


@dataclass
class GuestTile:
    """Where an empty guest tile sits, in frame pixels."""

    x: int
    y: int
    w: int
    h: int
    # How confident the detector is that this really is an empty tile.
    emptiness: float = 0.0


@dataclass
class GuestOverlay:
    """One guest to draw, with the tile it occupies."""

    tile: GuestTile
    handle: str = ""
    avatar: Optional[Image.Image] = None


def detect_empty_tiles(frame_path: str, max_tiles: int = 2) -> List[GuestTile]:
    """
    Empty rectangles in one sampled frame, largest first.

    Uses connected components on a closed dark mask. Projection was tried first
    and failed on the real case: the guest tile rarely spans a whole column or
    row across the frame, so projections merge it with gameplay or miss it
    completely.
    """
    try:
        import cv2
        import numpy as np
    except Exception:  # pragma: no cover - depends on the image
        return []

    img = cv2.imread(frame_path)
    if img is None:
        return []
    height, width = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    dark = (gray < EMPTY_LUMA_MAX).astype("uint8") * 255

    # Close small gaps so the loading spinner and compression noise inside the
    # tile do not split the region, then open to drop thin dark seams.
    kernel = np.ones((11, 11), np.uint8)
    mask = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))

    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=4)

    tiles: List[GuestTile] = []
    for index in range(1, count):
        x, y, w, h, area = (
            int(stats[index][cv2.CC_STAT_LEFT]),
            int(stats[index][cv2.CC_STAT_TOP]),
            int(stats[index][cv2.CC_STAT_WIDTH]),
            int(stats[index][cv2.CC_STAT_HEIGHT]),
            int(stats[index][cv2.CC_STAT_AREA]),
        )
        if w < width * MIN_TILE_W or h < height * MIN_TILE_H:
            continue
        # A rectangle whose fill ratio is low is an outline, not a filled tile.
        fill = area / float(max(1, w * h))
        if fill < 0.85:
            continue
        region = gray[y:y + h, x:x + w]
        share = float((region < EMPTY_LUMA_MAX).mean()) if region.size else 0.0
        if share < EMPTY_PIXEL_SHARE:
            continue

        # A guest tile is a hole *surrounded* by picture. A frame that is simply
        # dark everywhere (camera off, a loading screen, a black transition) is
        # not a tile and must never get an avatar painted on it.
        if not _has_content_around(gray, x, y, w, h):
            continue
        tiles.append(GuestTile(x=x, y=y, w=w, h=h, emptiness=share))

    tiles.sort(key=lambda tile: tile.w * tile.h, reverse=True)
    return _dedupe(tiles)[:max_tiles]


def _has_content_around(gray, x: int, y: int, w: int, h: int) -> bool:
    """
    Whether ordinary picture exists beside this region.

    Checked on two horizontal strips (left/right) and two vertical strips
    (above/below), each just outside the region, so a tile that touches one edge
    still qualifies as long as the opposite side has picture.
    """
    try:
        import numpy as np
    except Exception:
        return False

    height, width = gray.shape[:2]
    pad = max(8, int(min(width, height) * 0.02))

    def strip_has_content(sl) -> bool:
        """
        Picture beside the tile means pixels that are meaningfully brighter than
        the tile itself, whichever way the source is exposed.

        Comparing against the tile's own brightness instead of a fixed threshold
        keeps this working on dark gameplay and on bright footage alike.
        """
        region = gray[sl]
        if region.size == 0:
            return False
        tile_mean = float(gray[y:y + h, x:x + w].mean()) if h and w else 0.0
        return float(region.mean()) > tile_mean + 12.0 or float(region.std()) > 18.0

    sides = []
    if x - pad > 0:
        sides.append(strip_has_content(np.s_[y:y + h, x - pad:x]))
    if x + w + pad < width:
        sides.append(strip_has_content(np.s_[y:y + h, x + w:x + w + pad]))
    if y - pad > 0:
        sides.append(strip_has_content(np.s_[y - pad:y, x:x + w]))
    if y + h + pad < height:
        sides.append(strip_has_content(np.s_[y + h:y + h + pad, x:x + w]))

    return sum(1 for s in sides if s) >= 1


def _runs(mask) -> List[Tuple[int, int]]:
    runs: List[Tuple[int, int]] = []
    start = None
    for i, on in enumerate(mask):
        if on and start is None:
            start = i
        elif not on and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(mask)))
    return runs


def _dedupe(tiles: List[GuestTile]) -> List[GuestTile]:
    """Drop tiles that mostly sit inside a larger one."""
    kept: List[GuestTile] = []
    for tile in tiles:
        inside = False
        for other in kept:
            ox = max(tile.x, other.x)
            oy = max(tile.y, other.y)
            ex = min(tile.x + tile.w, other.x + other.w)
            ey = min(tile.y + tile.h, other.y + other.h)
            if ex > ox and ey > oy:
                overlap = (ex - ox) * (ey - oy)
                if overlap > 0.6 * tile.w * tile.h:
                    inside = True
                    break
        if not inside:
            kept.append(tile)
    return kept


def sample_frame(video_path: str, at_second: float) -> Optional[str]:
    """Write one JPEG of the video at a timestamp, for detection."""
    out = os.path.join(tempfile.gettempdir(), f"guest_probe_{os.getpid()}_{int(at_second*1000)}.jpg")
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-ss", str(max(0.0, at_second)), "-i", video_path,
        "-frames:v", "1", "-q:v", "3", out,
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=25)
        if res.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1000:
            return out
    except Exception as exc:
        logger.debug("Frame sample failed at %ss: %s", at_second, exc)
    return None


def _circular_avatar(avatar: Image.Image, size: int) -> Image.Image:
    """The avatar cropped to a centred square and masked to a circle."""
    img = avatar.convert("RGBA")
    side = min(img.width, img.height)
    left = (img.width - side) // 2
    top = (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def render_tile(overlay: GuestOverlay, frame_w: int, frame_h: int, pulse: float = 0.0) -> Image.Image:
    """
    One RGBA image the size of the guest tile.

    `pulse` (0..1) animates the ring so the picture reads as "this person is on
    the live" rather than a static sticker.
    """
    tile = overlay.tile
    width = max(2, tile.w)
    height = max(2, tile.h)
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    # A soft dark disc behind the avatar keeps it legible over any leftover
    # spinner that flickers inside the tile.
    avatar_size = int(min(width, height) * 0.56)
    avatar_size = max(48, avatar_size)
    cx = width // 2
    cy = int(height * 0.42)

    halo = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    glow_r = int(avatar_size * (0.62 + 0.04 * pulse))
    hd.ellipse(
        (cx - glow_r, cy - glow_r, cx + glow_r, cy + glow_r),
        fill=(255, 255, 255, int(18 + 26 * pulse)),
    )
    img = Image.alpha_composite(img, halo)

    if overlay.avatar is not None:
        avatar = _circular_avatar(overlay.avatar, avatar_size)
        img.paste(avatar, (cx - avatar_size // 2, cy - avatar_size // 2), avatar)

    draw = ImageDraw.Draw(img)
    ring_w = max(3, int(avatar_size * 0.055))
    ring_r = avatar_size // 2 + ring_w
    # Ring brightens with the pulse: a simple activity cue standing in for the
    # real audio level, which is not available per guest here.
    alpha = int(150 + 90 * pulse)
    draw.ellipse(
        (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
        outline=(255, 255, 255, alpha),
        width=ring_w,
    )

    label = (overlay.handle or "").strip()
    if label:
        if not label.startswith("@"):
            label = "@" + label
        font = _font(max(11, int(width * 0.075)))
        # Trim very long handles rather than letting them spill outside the tile.
        while label and draw.textlength(label, font=font) > width * 0.86:
            label = label[:-1]
        tw = draw.textlength(label, font=font)
        ty = cy + ring_r + max(6, int(height * 0.035))
        draw.rounded_rectangle(
            (cx - tw / 2 - 8, ty - 3, cx + tw / 2 + 8, ty + font.size + 5),
            radius=(font.size) // 2 + 4,
            fill=(0, 0, 0, 150),
        )
        draw.text((cx, ty + font.size / 2), label, font=font, fill=(255, 255, 255, 245), anchor="mm")

    return img


class GuestFrameSource:
    """
    Supplies RGBA frames for FFmpeg, one per output frame.

    Frames are cached by pulse step, exactly like the battle bar's source, so the
    same PNG-shaped tile is not rebuilt for every single frame.
    """

    def __init__(self, overlays: List[GuestOverlay], frame_w: int, frame_h: int, fps: int = 10):
        self.overlays = overlays
        self.frame_w = frame_w
        self.frame_h = frame_h
        self.fps = max(1, int(fps))
        self._cache: Dict[int, bytes] = {}

    @property
    def width(self) -> int:
        return self.frame_w

    @property
    def height(self) -> int:
        return self.frame_h

    def _frame(self, step: int) -> bytes:
        cached = self._cache.get(step)
        if cached is not None:
            return cached
        canvas = Image.new("RGBA", (self.frame_w, self.frame_h), (0, 0, 0, 0))
        pulse = 0.5 + 0.5 * math.sin((step / self.fps) * 2 * math.pi)
        for overlay in self.overlays:
            tile = render_tile(overlay, self.frame_w, self.frame_h, pulse=pulse)
            canvas.alpha_composite(tile, dest=(overlay.tile.x, overlay.tile.y))
        data = canvas.tobytes()
        self._cache[step] = data
        return data

    def frames(self, duration: float):
        count = max(1, int(round(duration * self.fps)))
        steps = 8  # one cycle at 10 fps keeps the animation loop short
        for i in range(count):
            yield self._frame(i % steps)


def load_avatar_from_bytes(raw: bytes) -> Optional[Image.Image]:
    """Avatar image from downloaded bytes, or None when unusable."""
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
        return img.convert("RGBA")
    except Exception:
        return None


def _truncate_handle(name: str, max_chars: int = 12) -> str:
    clean = (name or "").strip().lstrip("@")
    if len(clean) <= max_chars:
        return clean
    return clean[: max(1, max_chars - 2)].rstrip() + "..."


def draw_corner_name_label(
    canvas: Image.Image,
    handle: str,
    box: Tuple[int, int, int, int],
    max_chars: int = 12,
    font_size: int = 24,
    pad_x: int = 14,
    pad_y: int = 12,
) -> None:
    """
    Draw a small, clean white TikTok-style handle in the bottom-right corner of
    a guest box `(x, y, w, h)` with a subtle dark shadow/stroke (no pill box).
    """
    label = _truncate_handle(handle, max_chars=max_chars)
    if not label:
        return
    x, y, w, h = box
    draw = ImageDraw.Draw(canvas)
    font = _font(font_size)
    bbox = draw.textbbox((0, 0), label, font=font, stroke_width=2)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = int(x + w - tw - pad_x)
    ty = int(y + h - th - pad_y)
    # Soft dark drop shadow for readability on bright clothes/backgrounds
    draw.text(
        (tx, ty + 2),
        label,
        font=font,
        fill=(0, 0, 0, 150),
        stroke_width=2,
        stroke_fill=(0, 0, 0, 150),
    )
    draw.text(
        (tx, ty),
        label,
        font=font,
        fill=(255, 255, 255, 255),
        stroke_width=1,
        stroke_fill=(0, 0, 0, 210),
    )


def build_corner_labels_png(
    handles: List[str],
    output_png_path: str,
    frame_w: int = 1080,
    frame_h: int = 1080,
    font_size: int = 24,
) -> bool:
    """
    Render a transparent PNG with TikTok-style bottom-right name tags for
    multi-guest split/grid layouts (2, 3, or 4 participants). Does nothing for
    solo streams.
    """
    names = [h for h in (handles or []) if (h or "").strip()]
    if len(names) < 2:
        return False

    canvas = Image.new("RGBA", (frame_w, frame_h), (0, 0, 0, 0))
    if len(names) == 2:
        boxes = [
            (0, 0, frame_w // 2, frame_h),
            (frame_w // 2, 0, frame_w // 2, frame_h),
        ]
    elif len(names) == 3:
        boxes = [
            (0, 0, frame_w // 2, frame_h // 2),
            (frame_w // 2, 0, frame_w // 2, frame_h // 2),
            (0, frame_h // 2, frame_w, frame_h // 2),
        ]
    else:
        boxes = [
            (0, 0, frame_w // 2, frame_h // 2),
            (frame_w // 2, 0, frame_w // 2, frame_h // 2),
            (0, frame_h // 2, frame_w // 2, frame_h // 2),
            (frame_w // 2, frame_h // 2, frame_w // 2, frame_h // 2),
        ]

    for handle, box in zip(names[:4], boxes):
        draw_corner_name_label(canvas, handle, box, font_size=font_size)

    os.makedirs(os.path.dirname(output_png_path) or ".", exist_ok=True)
    canvas.save(output_png_path, "PNG")
    return True


class CornerLabelsFrameSource:
    """
    Yields a static transparent RGBA overlay with TikTok-style bottom-right
    guest name tags positioned over the centered video square on a 1080x1920
    canvas. Shares the same rawvideo pipe as the battle bar.
    """

    def __init__(
        self,
        handles: List[str],
        canvas_w: int = 1080,
        canvas_h: int = 1920,
        square_h: int = 1080,
        square_y: int = 420,
        fps: int = 10,
        font_size: int = 24,
    ):
        self.width = canvas_w
        self.height = canvas_h
        self.fps = max(1, int(fps))
        self.duration = 0.0
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        names = [h for h in (handles or []) if (h or "").strip()]
        if len(names) == 2:
            boxes = [
                (0, square_y, canvas_w // 2, square_h),
                (canvas_w // 2, square_y, canvas_w // 2, square_h),
            ]
        elif len(names) == 3:
            boxes = [
                (0, square_y, canvas_w // 2, square_h // 2),
                (canvas_w // 2, square_y, canvas_w // 2, square_h // 2),
                (0, square_y + square_h // 2, canvas_w, square_h // 2),
            ]
        else:
            boxes = [
                (0, square_y, canvas_w // 2, square_h // 2),
                (canvas_w // 2, square_y, canvas_w // 2, square_h // 2),
                (0, square_y + square_h // 2, canvas_w // 2, square_h // 2),
                (canvas_w // 2, square_y + square_h // 2, canvas_w // 2, square_h // 2),
            ]
        for handle, box in zip(names[:4], boxes):
            draw_corner_name_label(canvas, handle, box, font_size=font_size)
        self._frame_bytes = canvas.tobytes()

    def frames(self, duration: float):
        count = max(1, int(round(duration * self.fps)))
        for _ in range(count):
            yield self._frame_bytes
