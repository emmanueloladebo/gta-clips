"""
Live TikTok battle score bar.

Scores are captured while a battle is running (see ``workers/battle_worker.py``)
and stored as timestamped snapshots. When a clip is rendered, the battle that
covered that clip's wall-clock window is looked up and the bar is drawn for the
clip's own timecode.

A battle can have two sides (1v1), three (a three-way), or four (a four-way).
A team battle (2v2, 2v1) is drawn as two sides using the real team totals, with
each side's members named under its segment.

Everything drawn here comes from recorded events: no scores are invented. Between
two recorded snapshots the number is interpolated, which is how the TikTok app
itself animates a score jump.
"""
import logging
import math
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("battle_bar")

# Canvas geometry (1080x1920 reference). Every dimension is scaled by the bar
# width so the bar keeps the same visual weight inside inset layouts.
BAR_HEIGHT = 68
BAR_RADIUS = 30
SCORE_FONT = 40
PILL_FONT = 21
EDGE_PAD = 44
PILL_GAP = 8
PILL_HEIGHT = 44
HANDLE_PILL_PAD = 18
SPLIT_LINE = 3

# A two-sided bar keeps the trailing side from collapsing into a sliver.
SHARE_MIN = 0.32
SHARE_MAX = 0.68

# A three- or four-sided bar needs a smaller floor so every person stays
# readable, while a dominant score still gets the room it earned.
MULTI_MIN_SHARE = {3: 0.18, 4: 0.14}
MULTI_TIMER_GAP = 6

PINK = (247, 36, 107)
BLUE = (38, 108, 245)
YELLOW = (240, 170, 0)
PURPLE = (150, 80, 230)
WHITE = (255, 255, 255)
PILL_BG = (18, 20, 26)
PILL_TEXT = (233, 235, 239)
SCORE_SHADOW = (0, 0, 0)

# Left-to-right fallback palette for sides that are not ours: blue, yellow,
# purple. Our own side is always pink.
SIDE_COLORS = (PINK, BLUE, YELLOW, PURPLE)
FALLBACK_COLORS = (BLUE, YELLOW, PURPLE)

ZONE_HEIGHT = BAR_HEIGHT + PILL_GAP + PILL_HEIGHT

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)

_font_cache: dict = {}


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


def _epoch(value: Optional[datetime]) -> Optional[float]:
    if value is None:
        return None
    if value.tzinfo is None:
        # SQLite hands back naive datetimes; they were written as UTC.
        from datetime import timezone
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def _zone_height(side_count: int) -> int:
    """Source frame height: two sides fit one pill row, three/four need two."""
    if side_count <= 2:
        return ZONE_HEIGHT
    return BAR_HEIGHT + PILL_GAP + PILL_HEIGHT + MULTI_TIMER_GAP + PILL_HEIGHT


@dataclass
class BattleSide:
    """One person, or one team, taking part in a battle."""

    key: str
    handle: str = ""
    own: bool = False
    handles: List[str] = field(default_factory=list)
    # Public TikTok profile picture, captured at battle open. Used to fill a
    # guest tile that has no camera instead of leaving a black box.
    avatar_url: str = ""

    def label(self) -> str:
        names = [h for h in (self.handles or []) if h]
        if names:
            return " + ".join(names)
        return self.handle


@dataclass
class BattleTimeline:
    """A recorded battle plus its score snapshots, in epoch seconds."""

    battle_id: int
    started_at: float
    ended_at: Optional[float]
    duration_seconds: int
    start_time_known: bool
    snapshots: List[Tuple[float, Dict[str, int]]] = field(default_factory=list)
    sides: List[BattleSide] = field(default_factory=list)
    # Kept for older call sites and for rows recorded before multi-side storage.
    anchor_handle: str = ""
    opponent_handle: str = ""

    def __post_init__(self) -> None:
        self.sides = list(self.sides or [])
        if not self.sides:
            # Legacy two-side shape: the anchor is our side.
            self.sides = [
                BattleSide(
                    key="a",
                    handle=(self.anchor_handle or "").strip(),
                    own=True,
                    handles=[(self.anchor_handle or "").strip()] if self.anchor_handle else [],
                ),
                BattleSide(
                    key="b",
                    handle=(self.opponent_handle or "").strip(),
                    own=False,
                    handles=[(self.opponent_handle or "").strip()] if self.opponent_handle else [],
                ),
            ]
        # Old constructors and tests use (t, ours, theirs); normalise to dicts.
        normalised: List[Tuple[float, Dict[str, int]]] = []
        for snap in self.snapshots:
            if len(snap) == 3:
                t, ours, theirs = snap
                values = {self.sides[0].key: int(ours or 0)}
                if len(self.sides) > 1:
                    values[self.sides[1].key] = int(theirs or 0)
                normalised.append((float(t), values))
            else:
                t, values = snap
                normalised.append((
                    float(t),
                    {str(k): int(v or 0) for k, v in (values or {}).items()},
                ))
        normalised.sort(key=lambda item: item[0])
        self.snapshots = normalised

    def active_at(self, t: float) -> bool:
        if t < self.started_at - 0.25:
            return False
        if self.ended_at is not None and t > self.ended_at + 0.25:
            return False
        return True

    def scores_at(self, t: float) -> Dict[str, int]:
        """Every side's score at `t`, interpolated between real snapshots."""
        snaps = self.snapshots
        if not snaps:
            return {side.key: 0 for side in self.sides}
        if t <= snaps[0][0]:
            return dict(snaps[0][1])
        if t >= snaps[-1][0]:
            return dict(snaps[-1][1])

        lo = 0
        hi = len(snaps) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if snaps[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        t0, v0 = snaps[lo]
        t1, v1 = snaps[hi]
        span = t1 - t0
        if span <= 0:
            return dict(v1)

        k = (t - t0) / span
        keys = set(v0) | set(v1) | {side.key for side in self.sides}
        return {
            key: int(round(v0.get(key, 0) + (v1.get(key, 0) - v0.get(key, 0)) * k))
            for key in keys
        }

    def seconds_remaining(self, t: float) -> Optional[int]:
        if not self.start_time_known or self.duration_seconds <= 0:
            return None
        return max(0, int(round(self.started_at + self.duration_seconds - t)))

    def covers(self, start: float, end: float) -> bool:
        if not self.snapshots:
            return False
        if self.started_at > end:
            return False
        if self.ended_at is not None and self.ended_at < start:
            return False
        # The bar can only tell the truth where we actually have score data.
        return self.snapshots[-1][0] >= start - 1.0


def _sides_from_participants(participants, anchor_handle: str, opponent_handle: str) -> List[BattleSide]:
    """Turn stored participants JSON into sides, or fall back to the pair."""
    sides: List[BattleSide] = []
    for item in participants or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        if not key:
            continue
        handles = [str(h) for h in (item.get("handles") or []) if h]
        handle = str(item.get("handle") or (handles[0] if handles else ""))
        if handle and handle not in handles:
            handles.insert(0, handle)
        sides.append(BattleSide(
            key=key,
            handle=handle,
            own=bool(item.get("own")),
            handles=handles,
            avatar_url=str(item.get("avatar_url") or ""),
        ))
    if sides:
        return sides
    return [
        BattleSide(
            key="a",
            handle=(anchor_handle or "").strip(),
            own=True,
            handles=[(anchor_handle or "").strip()] if anchor_handle else [],
        ),
        BattleSide(
            key="b",
            handle=(opponent_handle or "").strip(),
            own=False,
            handles=[(opponent_handle or "").strip()] if opponent_handle else [],
        ),
    ]


async def load_battle_timeline(db, streamer_id: int, start: datetime, end: datetime) -> Optional[BattleTimeline]:
    """Battle whose live window overlaps [start, end] for this streamer."""
    from sqlalchemy import or_, select

    from packages.shared.models import LiveBattle

    battles = (await db.execute(
        select(LiveBattle).where(
            LiveBattle.streamer_id == streamer_id,
            LiveBattle.started_at <= end,
            or_(LiveBattle.ended_at.is_(None), LiveBattle.ended_at >= start),
        ).order_by(LiveBattle.started_at.desc()).limit(5)
    )).scalars().all()
    for battle in battles:
        timeline = await _timeline_for(db, battle)
        # A duplicate or half-recorded row is skipped rather than drawn.
        if timeline is not None and timeline.covers(_epoch(start) or 0.0, _epoch(end) or 0.0):
            return timeline
    return None


async def load_battle_timeline_by_id(db, battle_id: int) -> Optional[BattleTimeline]:
    """Recorded battle by primary key, used when re-rendering a clip."""
    from sqlalchemy import select

    from packages.shared.models import LiveBattle

    battle = (await db.execute(
        select(LiveBattle).where(LiveBattle.id == battle_id)
    )).scalar_one_or_none()
    if not battle:
        return None
    return await _timeline_for(db, battle)


async def _timeline_for(db, battle) -> Optional[BattleTimeline]:
    from sqlalchemy import select

    from packages.shared.models import BattleScore

    sides = _sides_from_participants(
        getattr(battle, "participants_json", None),
        getattr(battle, "anchor_handle", "") or "",
        getattr(battle, "opponent_handle", "") or "",
    )

    rows = (await db.execute(
        select(
            BattleScore.captured_at,
            BattleScore.anchor_score,
            BattleScore.opponent_score,
            BattleScore.scores_json,
        )
        .where(BattleScore.battle_id == battle.id)
        .order_by(BattleScore.captured_at.asc())
    )).all()

    snapshots = []
    for captured_at, anchor_score, opponent_score, scores_json in rows:
        ts = _epoch(captured_at)
        if ts is None:
            continue
        stored = getattr(scores_json, "items", None)
        if stored is not None and scores_json:
            values = {str(k): int(v or 0) for k, v in stored()}
        else:
            values = {sides[0].key: int(anchor_score or 0)}
            if len(sides) > 1:
                values[sides[1].key] = int(opponent_score or 0)
        for side in sides:
            values.setdefault(side.key, 0)
        snapshots.append((ts, values))

    if not snapshots:
        return None

    return BattleTimeline(
        battle_id=battle.id,
        started_at=_epoch(battle.started_at) or 0.0,
        ended_at=_epoch(battle.ended_at),
        duration_seconds=int(battle.duration_seconds or 0),
        start_time_known=bool(battle.start_time_known),
        snapshots=snapshots,
        sides=sides,
        anchor_handle=(battle.anchor_handle or "").strip(),
        opponent_handle=(battle.opponent_handle or "").strip(),
    )


def _fit_text(draw, text: str, font, max_width: float) -> str:
    """Shorten a label with an ellipsis rather than letting it spill over."""
    if not text or max_width <= 0:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    ellipsis = "…"
    trimmed = text
    while trimmed and draw.textlength(trimmed + ellipsis, font=font) > max_width:
        trimmed = trimmed[:-1]
    return (trimmed + ellipsis) if trimmed else ""


def _score_font(draw, text: str, max_width: float, base: float):
    """Largest bold size that keeps a full score inside its segment."""
    size = max(12.0, base)
    while size > 16.0:
        font = _font(size)
        if draw.textlength(text, font=font) <= max_width:
            return font
        size -= 2.0
    return _font(size)


def _pill(draw, cx: float, y0: float, h: float, text: str, font, fill,
          bg=PILL_BG, pad: float = HANDLE_PILL_PAD, max_width: Optional[float] = None):
    if not text:
        return
    if max_width is not None:
        text = _fit_text(draw, text, font, max(1.0, max_width - 2 * pad))
        if not text:
            return
    width = draw.textlength(text, font=font)
    x0 = cx - width / 2 - pad
    x1 = cx + width / 2 + pad
    draw.rounded_rectangle([x0, y0, x1, y0 + h], radius=h / 2, fill=bg)
    draw.text((cx, y0 + h / 2), text, font=font, fill=fill, anchor="mm")


def _side_colors(sides: List[BattleSide]) -> Dict[str, tuple]:
    """Own side is always pink; opponents take blue, yellow, then purple."""
    colors: Dict[str, tuple] = {}
    if any(side.own for side in sides):
        next_color = 0
        for side in sides:
            if side.own:
                colors[side.key] = PINK
            else:
                colors[side.key] = FALLBACK_COLORS[min(next_color, len(FALLBACK_COLORS) - 1)]
                next_color += 1
        return colors
    if sides:
        colors[sides[0].key] = PINK
    for index, side in enumerate(sides[1:]):
        colors[side.key] = FALLBACK_COLORS[min(index, len(FALLBACK_COLORS) - 1)]
    return colors


def _allocate(values: List[int], floor: float) -> List[float]:
    """
    Turn scores into bar widths with a floor per side.

    The floor is what keeps a trailing player from becoming a one-pixel sliver.
    Any deficit is taken proportionally from the sides that are above it, so the
    widths still add up to the full bar.
    """
    count = len(values)
    if count == 0:
        return []
    total = sum(max(0, int(v)) for v in values)
    if total <= 0:
        return [1.0 / count] * count

    shares = [max(0, int(v)) / float(total) for v in values]
    for _ in range(8):
        below = [i for i, share in enumerate(shares) if share < floor - 1e-12]
        if not below:
            break
        reserved = len(below) * floor
        above_total = sum(shares[i] for i in range(count) if i not in below)
        if above_total <= 1e-12:
            return [1.0 / count] * count
        scale = (1.0 - reserved) / above_total
        for i in range(count):
            shares[i] = floor if i in below else shares[i] * scale

    current = sum(shares)
    if current > 0:
        shares = [share / current for share in shares]
    return shares


def _draw_scores(draw, img_width: float, bar_h: float, scale: float,
                 values: List[int], centers: List[float], widths: List[float]) -> None:
    for value, center, available in zip(values, centers, widths):
        text = f"{value:,}"
        font = _score_font(draw, text, max(1.0, available - 12 * scale), SCORE_FONT * scale)
        mid_y = bar_h / 2
        draw.text(
            (center + 2 * scale, mid_y + 2 * scale),
            text, font=font, fill=SCORE_SHADOW + (110,), anchor="mm",
        )
        draw.text((center, mid_y), text, font=font, fill=WHITE + (255,), anchor="mm")


def _timer_text(timeline: BattleTimeline, wall_time: float) -> Optional[str]:
    remaining = timeline.seconds_remaining(wall_time)
    if remaining is None:
        return None
    minutes, seconds = divmod(remaining, 60)
    return f"{minutes}:{seconds:02d}"


def _score_intensity(value: int) -> float:
    """Normalized 0..1 visual energy from a side's score."""
    if value <= 0:
        return 0.0
    return min(1.0, math.log10(value + 1.0) / 4.5)


def _draw_animated_fill(
    bar: Image.Image,
    x0: int,
    x1: int,
    base_color: tuple,
    value: int,
    wall_time: float,
    scale: float,
    direction: int = 1,
) -> None:
    """
    Fill one side's bar segment with subtle moving energy stripes and a glossy top edge.

    More points produce denser, brighter moving stripes flowing toward the clash divider.
    Uses a 1-second periodic phase so FrameSource can cache the animation loop cleanly.
    """
    seg_w = x1 - x0
    if seg_w <= 0:
        return
    h = bar.height
    bd = ImageDraw.Draw(bar)
    bd.rectangle([x0, 0, x1, h], fill=base_color + (255,))

    phase = wall_time % 1.0
    intensity = _score_intensity(value)

    # Subtle top glossy highlight so the bar feels 3D.
    gloss_h = max(2, int(round(5 * scale)))
    overlay = Image.new("RGBA", (seg_w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([0, 0, seg_w, gloss_h], fill=(255, 255, 255, 28))

    if value > 0:
        # Higher points -> tighter spacing (more stripes) and stronger shimmer.
        pitch = max(22.0, (74.0 - 34.0 * intensity)) * scale
        stripe_w = max(4.0, (8.0 + 7.0 * intensity) * scale)
        alpha = int(round(18 + 34 * intensity))
        slant = h * 0.55
        # Integer cycles per second keeps the 1.0s animation loop seamless.
        cycles_per_sec = 1 if intensity < 0.5 else 2
        shift = (phase * cycles_per_sec) * pitch * (1 if direction >= 0 else -1)

        start_x = -slant - pitch * 2
        end_x = seg_w + slant + pitch * 2
        k_start = int(math.floor((start_x - shift) / pitch)) - 1
        k_end = int(math.ceil((end_x - shift) / pitch)) + 1
        for k in range(k_start, k_end + 1):
            bx = k * pitch + shift
            # Tilted forward in the direction of flow.
            top_dx = slant if direction >= 0 else -slant
            pts = [
                (bx, h),
                (bx + stripe_w, h),
                (bx + stripe_w + top_dx, 0),
                (bx + top_dx, 0),
            ]
            od.polygon(pts, fill=(255, 255, 255, alpha))

    bar.alpha_composite(overlay, dest=(x0, 0))


def _draw_clash_divider(
    bar: Image.Image,
    split: int,
    combined_score: int,
    wall_time: float,
    scale: float,
) -> None:
    """
    Draw an animated slanted clash divider between two sides.

    As combined points grow, extra animated energy ripple lines and a traveling
    highlight pulse along the split.
    """
    h = bar.height
    phase = wall_time % 1.0
    intensity = _score_intensity(combined_score)

    overlay = Image.new("RGBA", (bar.width, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    tilt = 7.0 * scale
    pulse = 0.5 + 0.5 * math.sin(phase * 2.0 * math.pi)
    base_w = max(2, int(round((SPLIT_LINE + 0.6 * intensity) * scale)))

    def _slanted_line(cx: float, width_px: int, rgba: tuple) -> None:
        od.line(
            [(cx + tilt * 0.5, -1), (cx - tilt * 0.5, h + 1)],
            fill=rgba,
            width=max(1, width_px),
        )

    # Extra animated ripple lines radiating out when points are higher.
    ripple_pairs = 0
    if combined_score >= 25:
        ripple_pairs = 1
    if combined_score >= 400:
        ripple_pairs = 2
    if combined_score >= 3000:
        ripple_pairs = 3

    for idx in range(1, ripple_pairs + 1):
        # Wave travels outward from the center divider and fades out.
        wave_p = (phase + (idx - 1) / max(1, ripple_pairs)) % 1.0
        dist = (4.0 + wave_p * (11.0 + 7.0 * intensity)) * scale
        ripple_alpha = int(round((1.0 - wave_p) * (95 + 85 * intensity)))
        if ripple_alpha > 6:
            rw = max(1, int(round(1.6 * scale)))
            _slanted_line(split - dist, rw, (255, 255, 255, ripple_alpha))
            _slanted_line(split + dist, rw, (255, 255, 255, ripple_alpha))

    # Soft pulsing glow around the main clash beam.
    glow_w = max(base_w + 2, int(round((7.0 + 5.0 * intensity + 3.0 * pulse) * scale)))
    glow_alpha = int(round(65 + 55 * intensity + 35 * pulse))
    _slanted_line(split, glow_w, (255, 255, 255, glow_alpha))

    # Crisp white core beam.
    _slanted_line(split, base_w, (255, 255, 255, 255))

    # Bright traveling glint sliding vertically along the divider.
    glint_y = h * (1.0 - phase)
    glint_x = split + tilt * (0.5 - (glint_y / max(1.0, float(h))))
    glint_r = max(2.0, (3.5 + 2.0 * intensity) * scale)
    od.ellipse(
        [glint_x - glint_r, glint_y - glint_r * 1.6, glint_x + glint_r, glint_y + glint_r * 1.6],
        fill=(255, 255, 255, 240),
    )

    bar.alpha_composite(overlay)


def _draw_two(img: Image.Image, sides: List[BattleSide], values: List[int],
              colors: Dict[str, tuple], timeline: BattleTimeline,
              wall_time: float, scale: float) -> None:
    width = img.width
    draw = ImageDraw.Draw(img)
    bar_h = BAR_HEIGHT * scale
    radius = BAR_RADIUS * scale

    total = sum(values)
    share = 0.5 if total <= 0 else values[0] / float(total)
    share = min(SHARE_MAX, max(SHARE_MIN, share))
    split = int(round(width * share))

    bar = Image.new("RGBA", (width, max(1, int(round(bar_h)))), (0, 0, 0, 0))
    h = bar.height
    _draw_animated_fill(bar, 0, split, colors[sides[0].key], values[0], wall_time, scale, direction=1)
    _draw_animated_fill(bar, split, width, colors[sides[1].key], values[1], wall_time, scale, direction=-1)
    _draw_clash_divider(bar, split, values[0] + values[1], wall_time, scale)

    mask = Image.new("L", (width, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, width - 1, h - 1], radius=radius, fill=255)
    img.paste(bar, (0, 0), mask)

    score_font = _font(SCORE_FONT * scale)
    edge = EDGE_PAD * scale
    mid_y = h / 2
    for side, value, anchor, x in (
        (sides[0], values[0], "lm", edge),
        (sides[1], values[1], "rm", width - edge),
    ):
        text = f"{value:,}"
        # A soft shadow keeps white numbers legible on pale moments.
        draw.text((x + 2 * scale, mid_y + 2 * scale), text, font=score_font,
                  fill=SCORE_SHADOW + (110,), anchor=anchor)
        draw.text((x, mid_y), text, font=score_font, fill=WHITE + (255,), anchor=anchor)

    pill_font = _font(PILL_FONT * scale)
    pill_y = h + PILL_GAP * scale
    pill_h = PILL_HEIGHT * scale

    timer = _timer_text(timeline, wall_time)
    if timer is not None:
        _pill(draw, width / 2, pill_y, pill_h, timer, pill_font, WHITE + (235,))

    # Both handles or neither. A lonely pill on one side reads as a label that
    # failed to load, which is exactly what it would be.
    left_label, right_label = sides[0].label(), sides[1].label()
    if left_label and right_label:
        left_w = draw.textlength(left_label, font=pill_font)
        cx = 24 * scale + left_w / 2 + HANDLE_PILL_PAD * scale
        _pill(draw, cx, pill_y, pill_h, left_label, pill_font, PILL_TEXT + (235,))
        right_w = draw.textlength(right_label, font=pill_font)
        cx = width - 24 * scale - right_w / 2 - HANDLE_PILL_PAD * scale
        _pill(draw, cx, pill_y, pill_h, right_label, pill_font, PILL_TEXT + (235,))


def _draw_multi(img: Image.Image, sides: List[BattleSide], values: List[int],
                colors: Dict[str, tuple], timeline: BattleTimeline,
                wall_time: float, scale: float) -> None:
    width = img.width
    draw = ImageDraw.Draw(img)
    bar_h = BAR_HEIGHT * scale
    radius = BAR_RADIUS * scale
    floor = MULTI_MIN_SHARE.get(len(sides), MULTI_MIN_SHARE[4])

    shares = _allocate(values, floor)
    bounds = [0]
    running = 0.0
    for share in shares:
        running += share
        bounds.append(int(round(width * running)))
    bounds[-1] = width

    bar = Image.new("RGBA", (width, max(1, int(round(bar_h)))), (0, 0, 0, 0))
    h = bar.height
    for index, side in enumerate(sides):
        direction = 1 if index == 0 else -1
        _draw_animated_fill(
            bar,
            bounds[index],
            bounds[index + 1],
            colors[side.key],
            values[index],
            wall_time,
            scale,
            direction=direction,
        )
    for index in range(1, len(sides)):
        _draw_clash_divider(
            bar,
            bounds[index],
            values[index - 1] + values[index],
            wall_time,
            scale,
        )

    mask = Image.new("L", (width, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, width - 1, h - 1], radius=radius, fill=255)
    img.paste(bar, (0, 0), mask)

    centers = [(bounds[i] + bounds[i + 1]) / 2 for i in range(len(sides))]
    widths = [bounds[i + 1] - bounds[i] for i in range(len(sides))]
    _draw_scores(draw, width, h, scale, values, centers, widths)

    pill_font = _font(PILL_FONT * scale)
    pill_h = PILL_HEIGHT * scale
    handle_y = h + PILL_GAP * scale
    for index, side in enumerate(sides):
        _pill(
            draw, centers[index], handle_y, pill_h, side.label(), pill_font,
            PILL_TEXT + (235,), max_width=max(1.0, widths[index] - 8 * scale),
        )

    timer = _timer_text(timeline, wall_time)
    if timer is not None:
        timer_y = handle_y + pill_h + MULTI_TIMER_GAP * scale
        _pill(draw, width / 2, timer_y, pill_h, timer, pill_font, WHITE + (235,))


def render_frame(
    timeline: BattleTimeline,
    wall_time: float,
    width: int = 1080,
) -> Image.Image:
    """One RGBA frame of the score bar at `wall_time` (epoch seconds)."""
    scale = width / 1080.0
    sides = list(timeline.sides[:4]) if len(timeline.sides) > 4 else list(timeline.sides)
    while len(sides) < 2:
        sides.append(BattleSide(key=f"__empty{len(sides)}"))
    side_count = len(sides)
    height = max(1, int(round(_zone_height(side_count) * scale)))
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if not timeline.active_at(wall_time):
        return img

    scores = timeline.scores_at(wall_time)
    values = [max(0, int(scores.get(side.key, 0))) for side in sides]
    colors = _side_colors(sides)

    if side_count <= 2:
        _draw_two(img, sides, values, colors, timeline, wall_time, scale)
    else:
        _draw_multi(img, sides, values, colors, timeline, wall_time, scale)
    return img


class FrameSource:
    """
    Supplies RGBA frames for FFmpeg's raw-video input.

    Repeated states are cached, because the bar only changes when a score or the
    clock ticks even though it is sampled at a steady frame rate.
    """

    def __init__(self, timeline: BattleTimeline, clip_start: float, fps: int, width: int):
        self.timeline = timeline
        self.clip_start = clip_start
        self.fps = max(1, int(fps))
        self.width = width
        self._cache: dict = {}
        self._last: Optional[bytes] = None

        probe = render_frame(timeline, clip_start, width)
        self.height = probe.height
        self.frame_bytes = self.width * probe.height * 4

    def frames(self, duration: float):
        count = max(1, int(round(duration * self.fps)))
        for i in range(count):
            wall = self.clip_start + i / self.fps
            if self.timeline.active_at(wall):
                scores = self.timeline.scores_at(wall)
                remaining = self.timeline.seconds_remaining(wall)
                anim_tick = int(round((wall % 1.0) * self.fps)) % self.fps
                key = (
                    tuple((side.key, int(scores.get(side.key, 0))) for side in self.timeline.sides),
                    remaining,
                    anim_tick,
                )
            else:
                key = None
            if key is None:
                self._last = bytes(self.frame_bytes)
                yield self._last
                continue
            cached = self._cache.get(key)
            if cached is None:
                cached = render_frame(self.timeline, wall, self.width).tobytes()
                self._cache[key] = cached
            self._last = cached
            yield cached
