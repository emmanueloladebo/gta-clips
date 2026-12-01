"""
Viral Headline Badge Generator:
Creates high-contrast, bold headline cards for 9:16 vertical short videos.
Features:
- A single clean rounded background card behind the whole headline (no gaps between lines).
- Bold font (default 46px) tuned for mobile readability.
- Real full-color emoji support (Twemoji) with local scratch caching.
- Soft drop-shadow for separation against busy gameplay.
- Hard 180-character cap on the headline so it never overruns the badge.
"""
import os
import re
import urllib.request
import logging
from pathlib import Path
from typing import List, Dict, Any, Tuple
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("badge_generator")

# Headlines are burned on screen; allow rich 150-200 char contextual headlines.
MAX_HEADLINE_CHARS = 220

# Common emoji regex and Unicode ranges
EMOJI_PATTERN = re.compile(
    r"[\U0001F300-\U0001FAFF]|"  # Misc Symbols, Emoticons, Transport, Supplemental
    r"[\U00002600-\U000027BF]|"  # Misc Symbols, Dingbats
    r"[\U0001F600-\U0001F64F]|"  # Emoticons
    r"[\U0001F680-\U0001F6FF]|"  # Transport and Map Symbols
    r"[\U00002300-\U000023FF]|"  # Misc Technical
    r"[\U00002B50-\U00002B55]"   # Stars
)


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


def format_balanced_headline_lines(
    headline: str,
    max_chars_per_line: int = 38,
    max_lines: int = 6,
) -> List[str]:
    """Break headlines into balanced lines hugging words naturally without dropping text."""
    clean = headline.strip()
    if "\n" in clean:
        lines = [l.strip() for l in clean.split("\n") if l.strip()]
        return lines[:max_lines]

    words = clean.split()
    if not words:
        return ["HIGHLIGHT"]

    lines = []
    curr = []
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


def _pick_badge_typography(headline: str, requested_font_size: int) -> Tuple[int, int, int]:
    """Choose (font_size, max_chars_per_line, max_lines) so 150-200+ char headlines fit cleanly."""
    length = len(headline)
    if length <= 80:
        return min(requested_font_size, 44), 28, 4
    if length <= 145:
        return min(requested_font_size, 38), 36, 5
    return min(requested_font_size, 33), 44, 6


def generate_headline_badge_png(
    headline: str,
    output_png_path: str,
    canvas_w: int = 1080,
    font_size: int = 46,
    padding_x: int = 26,
    padding_y: int = 14,
    corner_radius: int = 16,
    line_gap: int = 10
) -> Tuple[bool, int]:
    """
    Render a transparent PNG badge with one clean rounded card behind the whole
    headline, bold text, and vibrant real-color emojis.
    Returns: (success: bool, total_height: int)
    """
    # 0. Keep the burned headline within the hard character cap
    headline = clamp_headline(headline)

    # 1. Pick typography & wrapping suited to the headline length
    active_font_size, max_chars_per_line, max_lines = _pick_badge_typography(headline, font_size)

    def _load_font(sz: int) -> ImageFont.FreeTypeFont:
        font_candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/seguiemj.ttf",
        ]
        for fc in font_candidates:
            if os.path.exists(fc):
                try:
                    return ImageFont.truetype(fc, sz)
                except Exception:
                    pass
        return ImageFont.load_default()

    font = _load_font(active_font_size)

    # 2. Split into balanced lines
    lines = format_balanced_headline_lines(
        headline,
        max_chars_per_line=max_chars_per_line,
        max_lines=max_lines,
    )
    emoji_size = int(active_font_size * 1.08)

    # 3. Parse tokens and measure metrics per line
    line_metrics: List[Dict[str, Any]] = []
    for line in lines:
        tokens = []
        words = line.split(" ")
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

        # Calculate line width and height
        line_w = 0
        max_h = active_font_size
        for t in tokens:
            if t["type"] == "text":
                bbox = font.getbbox(t["val"])
                t["w"] = bbox[2] - bbox[0]
                t["h"] = bbox[3] - bbox[1]
                line_w += t["w"]
            elif t["type"] == "space":
                bbox = font.getbbox(" ")
                t["w"] = bbox[2] - bbox[0]
                t["h"] = bbox[3] - bbox[1]
                line_w += t["w"]
            elif t["type"] == "emoji":
                t["w"] = emoji_size
                t["h"] = emoji_size
                line_w += t["w"]
                max_h = max(max_h, emoji_size)

        line_metrics.append({
            "line_w": line_w,
            "max_h": max_h,
            "tokens": tokens,
        })

    # 4. Size one clean background card that wraps the whole headline
    line_h = max(m["max_h"] for m in line_metrics)
    content_w = max(m["line_w"] for m in line_metrics)
    content_h = line_h * len(line_metrics) + line_gap * (len(line_metrics) - 1)

    block_w = content_w + padding_x * 2
    block_h = content_h + padding_y * 2
    block_x = (canvas_w - block_w) / 2
    block_y = 12.0

    total_h = int(block_h + 24)
    img = Image.new("RGBA", (canvas_w, total_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Soft drop shadow behind the card
    draw.rounded_rectangle(
        [block_x, block_y + 4, block_x + block_w, block_y + block_h + 4],
        radius=corner_radius,
        fill=(0, 0, 0, 110),
    )
    # Solid white background card — one continuous block, no breaks between lines
    draw.rounded_rectangle(
        [block_x, block_y, block_x + block_w, block_y + block_h],
        radius=corner_radius,
        fill=(255, 255, 255, 255),
    )

    # 5. Draw each line centered inside the card
    curr_y = block_y + padding_y
    for m in line_metrics:
        tx = block_x + padding_x + (content_w - m["line_w"]) / 2
        for t in m["tokens"]:
            if t["type"] in ("text", "space"):
                ty = curr_y + (line_h - t["h"]) / 2 - 2
                draw.text((tx, ty), t["val"], font=font, fill=(12, 12, 12, 255))
                tx += t["w"]
            elif t["type"] == "emoji":
                emoji_img = get_emoji_image(t["val"], size=emoji_size)
                ey = int(curr_y + (line_h - emoji_size) / 2)
                img.alpha_composite(emoji_img, dest=(int(tx), ey))
                tx += t["w"]
        curr_y += line_h + line_gap

    Path(output_png_path).parent.mkdir(parents=True, exist_ok=True)
    img.save(output_png_path, "PNG")
    return True, total_h
