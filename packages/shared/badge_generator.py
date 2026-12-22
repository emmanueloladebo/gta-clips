"""
Viral Headline Badge Generator (CapCut-standard templates):
Creates crisp, high-contrast headline overlays for 9:16 vertical short videos.

Features:
- 6 selectable headline templates (`white_card`, `dark_pill`, `bold_stroke`,
  `yellow_pop`, `breaking_red`, `hug_white`).
- True font ascent/descent baseline alignment so letters never jump up and down.
- Pixel-width word wrapping so lines stay balanced and never clip at edges.
- 2x supersampled rendering downscaled with LANCZOS for razor-sharp edges.
- Real full-color emoji support (Twemoji) with local scratch caching.
"""
import os
import re
import urllib.request
import logging
from pathlib import Path
from typing import List, Dict, Any, Tuple
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("badge_generator")

MAX_HEADLINE_CHARS = 220

HEADLINE_STYLES: Dict[str, Dict[str, Any]] = {
    "white_card": {
        "label": "Classic White",
        "mode": "card",
        "bg": (255, 255, 255, 255),
        "fg": (12, 12, 14, 255),
        "shadow": (0, 0, 0, 120),
        "border": None,
        "radius": 20,
    },
    "dark_pill": {
        "label": "Dark Glass",
        "mode": "card",
        "bg": (15, 19, 29, 232),
        "fg": (255, 255, 255, 255),
        "shadow": (0, 0, 0, 145),
        "border": (255, 255, 255, 42),
        "radius": 22,
    },
    "bold_stroke": {
        "label": "Creator Stroke",
        "mode": "stroke",
        "bg": None,
        "fg": (255, 255, 255, 255),
        "stroke": (0, 0, 0, 255),
        "shadow": (0, 0, 0, 160),
        "border": None,
        "radius": 0,
    },
    "yellow_pop": {
        "label": "Highlight Yellow",
        "mode": "card",
        "bg": (250, 204, 21, 255),
        "fg": (15, 15, 18, 255),
        "shadow": (0, 0, 0, 125),
        "border": None,
        "radius": 18,
    },
    "breaking_red": {
        "label": "Hot Red",
        "mode": "card",
        "bg": (225, 29, 72, 255),
        "fg": (255, 255, 255, 255),
        "shadow": (0, 0, 0, 135),
        "border": None,
        "radius": 18,
    },
    "hug_white": {
        "label": "TikTok Hug",
        "mode": "hug",
        "bg": (255, 255, 255, 255),
        "fg": (12, 12, 14, 255),
        "shadow": (0, 0, 0, 95),
        "border": None,
        "radius": 14,
    },
}

DEFAULT_HEADLINE_STYLE = "white_card"

EMOJI_PATTERN = re.compile(
    r"[\U0001F300-\U0001FAFF]|"
    r"[\U00002600-\U000027BF]|"
    r"[\U0001F600-\U0001F64F]|"
    r"[\U0001F680-\U0001F6FF]|"
    r"[\U00002300-\U000023FF]|"
    r"[\U00002B50-\U00002B55]"
)


def normalize_headline_style(style: str | None) -> str:
    key = (style or DEFAULT_HEADLINE_STYLE).strip().lower()
    return key if key in HEADLINE_STYLES else DEFAULT_HEADLINE_STYLE


def emoji_to_hex(char: str) -> str:
    """Convert Unicode emoji to lowercase hex string for Twemoji CDN."""
    chars = [c for c in char if ord(c) != 0xFE0F]
    return "-".join(f"{ord(c):x}" for c in chars)


def get_emoji_image(emoji_char: str, size: int = 54, cache_dir: Path = Path("/scratch/emojis")) -> Image.Image:
    """Fetch and cache Twemoji 72x72 PNG for authentic full-color keyboard emojis."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    hex_code = emoji_to_hex(emoji_char)
    cached_file = cache_dir / f"{hex_code}.png"

    if not cached_file.exists():
        url = f"https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/{hex_code}.png"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                cached_file.write_bytes(resp.read())
        except Exception as e:
            logger.debug(f"Could not download emoji {emoji_char} ({hex_code}): {e}")
            return Image.new("RGBA", (size, size), (0, 0, 0, 0))

    try:
        img = Image.open(cached_file).convert("RGBA")
        return img.resize((size, size), Image.Resampling.LANCZOS)
    except Exception:
        return Image.new("RGBA", (size, size), (0, 0, 0, 0))


def clamp_headline(headline: str, max_chars: int = MAX_HEADLINE_CHARS) -> str:
    """Hard-cap the headline on a word boundary so it never overruns the badge."""
    text = " ".join((headline or "").split())
    if len(text) <= max_chars:
        return text
    trimmed = text[:max_chars].rstrip()
    if " " in trimmed:
        trimmed = trimmed[: trimmed.rfind(" ")].rstrip()
    return trimmed or text[:max_chars]


def _load_bold_font(sz: int) -> ImageFont.FreeTypeFont:
    font_candidates = [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
    ]
    for fc in font_candidates:
        if os.path.exists(fc):
            try:
                return ImageFont.truetype(fc, sz)
            except Exception:
                pass
    return ImageFont.load_default()


def _tokenize(text: str) -> List[Dict[str, Any]]:
    tokens: List[Dict[str, Any]] = []
    words = text.split(" ")
    for w_idx, word in enumerate(words):
        if w_idx > 0:
            tokens.append({"type": "space", "val": " "})
        curr_str = ""
        for ch in word:
            if EMOJI_PATTERN.match(ch):
                if curr_str:
                    tokens.append({"type": "text", "val": curr_str})
                    curr_str = ""
                tokens.append({"type": "emoji", "val": ch})
            else:
                curr_str += ch
        if curr_str:
            tokens.append({"type": "text", "val": curr_str})
    return tokens


def _measure_tokens(tokens: List[Dict[str, Any]], font: ImageFont.FreeTypeFont, emoji_size: int) -> float:
    total = 0.0
    for t in tokens:
        if t["type"] in ("text", "space"):
            t["w"] = float(font.getlength(t["val"]))
        elif t["type"] == "emoji":
            t["w"] = float(emoji_size)
        total += t["w"]
    return total


def _wrap_by_pixel_width(
    headline: str,
    font: ImageFont.FreeTypeFont,
    emoji_size: int,
    max_width_px: float,
    max_lines: int = 6,
) -> List[str]:
    """Wrap headline into balanced lines using real pixel width so edges stay crisp."""
    clean = headline.strip()
    if "\n" in clean:
        lines = [l.strip() for l in clean.split("\n") if l.strip()]
        return lines[:max_lines]

    words = clean.split()
    if not words:
        return ["HIGHLIGHT"]

    def _word_w(w: str) -> float:
        toks = _tokenize(w)
        return _measure_tokens(toks, font, emoji_size)

    space_w = float(font.getlength(" "))
    lines: List[str] = []
    curr: List[str] = []
    curr_w = 0.0
    for w in words:
        ww = _word_w(w)
        added = ww if not curr else (space_w + ww)
        if curr and (curr_w + added) > max_width_px:
            lines.append(" ".join(curr))
            curr = [w]
            curr_w = ww
        else:
            curr.append(w)
            curr_w += added
    if curr:
        lines.append(" ".join(curr))
    return lines[:max_lines]


def _pick_font_size(headline: str, requested_font_size: int) -> Tuple[int, int]:
    length = len(headline)
    if length <= 70:
        return min(requested_font_size, 46), 4
    if length <= 125:
        return min(requested_font_size, 40), 5
    if length <= 175:
        return min(requested_font_size, 36), 6
    return min(requested_font_size, 32), 6


def format_balanced_headline_lines(
    headline: str,
    max_chars_per_line: int = 38,
    max_lines: int = 6,
) -> List[str]:
    """Backward-compatible helper for callers that only need line strings."""
    clean = headline.strip()
    if "\n" in clean:
        return [l.strip() for l in clean.split("\n") if l.strip()][:max_lines]
    words = clean.split()
    if not words:
        return ["HIGHLIGHT"]
    lines: List[str] = []
    curr: List[str] = []
    curr_len = 0
    for w in words:
        w_len = len(w)
        if curr_len + w_len + (1 if curr else 0) <= max_chars_per_line:
            curr.append(w)
            curr_len += w_len + (1 if len(curr) > 1 else 0)
        else:
            if curr:
                lines.append(" ".join(curr))
            curr = [w]
            curr_len = w_len
    if curr:
        lines.append(" ".join(curr))
    return lines[:max_lines]


def generate_headline_badge_png(
    headline: str,
    output_png_path: str,
    canvas_w: int = 1080,
    font_size: int = 46,
    padding_x: int = 30,
    padding_y: int = 16,
    corner_radius: int = 20,
    line_gap: int = 10,
    style: str | None = None,
) -> Tuple[bool, int]:
    """
    Render a 2x-supersampled transparent PNG headline overlay in the chosen template.
    Returns: (success: bool, total_height: int) at target 1x resolution.
    """
    scale = 2
    style_key = normalize_headline_style(style)
    cfg = HEADLINE_STYLES[style_key]
    mode = cfg["mode"]

    headline = clamp_headline(headline)
    base_font_size, max_lines = _pick_font_size(headline, font_size)

    fs = base_font_size * scale
    cw = canvas_w * scale
    px = padding_x * scale
    py = padding_y * scale
    gap = (6 if mode == "hug" else line_gap) * scale
    radius = (cfg.get("radius") or corner_radius) * scale
    emoji_sz = int(fs * 1.06)

    font = _load_bold_font(fs)
    ascent, descent = font.getmetrics()
    text_box_h = ascent + descent
    line_h = max(text_box_h, emoji_sz)

    max_text_w = cw - (140 * scale)
    lines = _wrap_by_pixel_width(headline, font, emoji_sz, max_text_w, max_lines=max_lines)

    line_metrics: List[Dict[str, Any]] = []
    for line in lines:
        toks = _tokenize(line)
        lw = _measure_tokens(toks, font, emoji_sz)
        line_metrics.append({"line_w": lw, "tokens": toks})

    content_w = max(m["line_w"] for m in line_metrics)
    hug_py = int(py * 0.48) if mode == "hug" else py
    hug_px = int(px * 0.78) if mode == "hug" else px

    if mode == "hug":
        content_h = (line_h + hug_py * 2) * len(line_metrics) + gap * (len(line_metrics) - 1)
        block_h = content_h
    else:
        content_h = line_h * len(line_metrics) + gap * (len(line_metrics) - 1)
        block_h = content_h + py * 2

    top_margin = 14 * scale
    total_h = int(block_h + top_margin * 2)
    img = Image.new("RGBA", (cw, total_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    block_w = content_w + px * 2
    block_x = (cw - block_w) / 2
    block_y = float(top_margin)

    # Background shape (card mode)
    if mode == "card":
        shadow_offset = 5 * scale
        draw.rounded_rectangle(
            [block_x, block_y + shadow_offset, block_x + block_w, block_y + block_h + shadow_offset],
            radius=radius,
            fill=cfg["shadow"],
        )
        draw.rounded_rectangle(
            [block_x, block_y, block_x + block_w, block_y + block_h],
            radius=radius,
            fill=cfg["bg"],
            outline=cfg["border"],
            width=(2 * scale) if cfg["border"] else 0,
        )

    # Render each line with locked font baseline
    curr_y = block_y + (0 if mode == "hug" else py)
    stroke_w = (4 * scale) if mode == "stroke" else 0
    fg = cfg["fg"]

    for m in line_metrics:
        lw = m["line_w"]
        line_center_x = cw / 2.0

        if mode == "hug":
            pill_w = lw + hug_px * 2
            pill_h = line_h + hug_py * 2
            pill_x = line_center_x - pill_w / 2.0
            draw.rounded_rectangle(
                [pill_x, curr_y + 3 * scale, pill_x + pill_w, curr_y + pill_h + 3 * scale],
                radius=radius,
                fill=cfg["shadow"],
            )
            draw.rounded_rectangle(
                [pill_x, curr_y, pill_x + pill_w, curr_y + pill_h],
                radius=radius,
                fill=cfg["bg"],
            )
            text_y_top = curr_y + hug_py
        else:
            text_y_top = curr_y

        tx = line_center_x - lw / 2.0
        # Lock baseline vertically inside line_h so descenders never shift words
        ty = text_y_top + (line_h - text_box_h) / 2.0

        for t in m["tokens"]:
            if t["type"] in ("text", "space"):
                if mode == "stroke":
                    # Soft shadow pass
                    draw.text(
                        (tx, ty + 3 * scale),
                        t["val"],
                        font=font,
                        fill=cfg["shadow"],
                        stroke_width=stroke_w,
                        stroke_fill=cfg["shadow"],
                    )
                    draw.text(
                        (tx, ty),
                        t["val"],
                        font=font,
                        fill=fg,
                        stroke_width=stroke_w,
                        stroke_fill=cfg["stroke"],
                    )
                else:
                    draw.text((tx, ty), t["val"], font=font, fill=fg)
                tx += t["w"]
            elif t["type"] == "emoji":
                emoji_img = get_emoji_image(t["val"], size=emoji_sz)
                ey = int(text_y_top + (line_h - emoji_sz) / 2.0)
                img.alpha_composite(emoji_img, dest=(int(tx), ey))
                tx += t["w"]

        curr_y += (line_h + hug_py * 2 + gap) if mode == "hug" else (line_h + gap)

    # Downsample 2x -> 1x for razor-sharp anti-aliased edges
    out_h = max(1, total_h // scale)
    final_img = img.resize((canvas_w, out_h), Image.Resampling.LANCZOS)
    Path(output_png_path).parent.mkdir(parents=True, exist_ok=True)
    final_img.save(output_png_path, "PNG")
    return True, out_h
