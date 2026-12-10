"""
Live TikTok battle score bar.

Scores are captured while a battle is running (see ``workers/battle_worker.py``)
and stored as timestamped snapshots. When a clip is rendered, the battle that
covered that clip's wall-clock window is looked up and the bar is drawn for the
clip's own timecode.

Everything drawn here comes from recorded events: no scores are invented. Between
two recorded snapshots the number is interpolated, which is how the TikTok app
itself animates a score jump.
"""
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Tuple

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
# Fraction of the bar the leading side is clamped to, so the trailing score
# never collapses into a sliver.
SHARE_MIN = 0.32
SHARE_MAX = 0.68

PINK = (247, 36, 107)
CYAN = (34, 198, 222)
WHITE = (255, 255, 255)
PILL_BG = (18, 20, 26)
PILL_TEXT = (233, 235, 239)
SCORE_SHADOW = (0, 0, 0)

ZONE_HEIGHT = BAR_HEIGHT + PILL_GAP + PILL_HEIGHT

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)

_font_cache: dict = {}


def _font(size: int) -> ImageFont.ImageFont:
    size = max(8, int(size))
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


@dataclass
class BattleTimeline:
    """A recorded battle plus its score snapshots, in epoch seconds."""

    battle_id: int
    anchor_handle: str
    opponent_handle: str
    started_at: float
    ended_at: Optional[float]
    duration_seconds: int
    start_time_known: bool
    snapshots: List[Tuple[float, int, int]] = field(default_factory=list)

    def active_at(self, t: float) -> bool:
        if t < self.started_at - 0.25:
            return False
        if self.ended_at is not None and t > self.ended_at + 0.25:
            return False
        return True

    def scores_at(self, t: float) -> Tuple[int, int]:
        """Score pair at `t`, interpolated between recorded snapshots."""
        snaps = self.snapshots
        if not snaps:
            return 0, 0
        if t <= snaps[0][0]:
            return snaps[0][1], snaps[0][2]
        if t >= snaps[-1][0]:
            return snaps[-1][1], snaps[-1][2]
        lo = 0
        hi = len(snaps) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if snaps[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        t0, a0, b0 = snaps[lo]
        t1, a1, b1 = snaps[hi]
        span = t1 - t0
        if span <= 0:
            return a1, b1
        k = (t - t0) / span
        return int(round(a0 + (a1 - a0) * k)), int(round(b0 + (b1 - b0) * k))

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


async def load_battle_timeline(db, streamer_id: int, start: datetime, end: datetime) -> Optional[BattleTimeline]:
    """Battle whose live window overlaps [start, end] for this streamer."""
    from sqlalchemy import or_, select

    from packages.shared.models import BattleScore, LiveBattle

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

    rows = (await db.execute(
        select(BattleScore.captured_at, BattleScore.anchor_score, BattleScore.opponent_score)
        .where(BattleScore.battle_id == battle.id)
        .order_by(BattleScore.captured_at.asc())
    )).all()

    snapshots = []
    for captured_at, anchor_score, opponent_score in rows:
        ts = _epoch(captured_at)
        if ts is None:
            continue
        snapshots.append((ts, int(anchor_score or 0), int(opponent_score or 0)))

    if not snapshots:
        return None

    return BattleTimeline(
        battle_id=battle.id,
        anchor_handle=(battle.anchor_handle or "").strip(),
        opponent_handle=(battle.opponent_handle or "").strip(),
        started_at=_epoch(battle.started_at) or 0.0,
        ended_at=_epoch(battle.ended_at),
        duration_seconds=int(battle.duration_seconds or 0),
        start_time_known=bool(battle.start_time_known),
        snapshots=snapshots,
    )


def _pill(draw, cx: float, y0: float, h: float, text: str, font, fill, bg=PILL_BG, pad: float = HANDLE_PILL_PAD):
    if not text:
        return
    width = draw.textlength(text, font=font)
    x0 = cx - width / 2 - pad
    x1 = cx + width / 2 + pad
    draw.rounded_rectangle([x0, y0, x1, y0 + h], radius=h / 2, fill=bg)
    draw.text((cx, y0 + h / 2), text, font=font, fill=fill, anchor="mm")


def render_frame(
    timeline: BattleTimeline,
    wall_time: float,
    width: int = 1080,
) -> Image.Image:
    """One RGBA frame of the score bar at `wall_time` (epoch seconds)."""
    scale = width / 1080.0
    height = max(1, int(round(ZONE_HEIGHT * scale)))
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if not timeline.active_at(wall_time):
        return img

    anchor_score, opponent_score = timeline.scores_at(wall_time)
    draw = ImageDraw.Draw(img)

    bar_h = BAR_HEIGHT * scale
    radius = BAR_RADIUS * scale
    total = anchor_score + opponent_score
    share = 0.5 if total <= 0 else anchor_score / float(total)
    share = min(SHARE_MAX, max(SHARE_MIN, share))
    split = int(round(width * share))

    bar = Image.new("RGBA", (width, max(1, int(round(bar_h)))), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bar)
    h = bar.height
    bd.rectangle([0, 0, split, h], fill=PINK + (255,))
    bd.rectangle([split, 0, width, h], fill=CYAN + (255,))
    line = max(1, int(round(SPLIT_LINE * scale)))
    bd.rectangle([split - line // 2, 0, split + line // 2, h], fill=WHITE + (255,))

    mask = Image.new("L", (width, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, width - 1, h - 1], radius=radius, fill=255)
    img.paste(bar, (0, 0), mask)

    score_font = _font(SCORE_FONT * scale)
    edge = EDGE_PAD * scale
    mid_y = h / 2
    for text, anchor, x in (
        (f"{anchor_score:,}", "lm", edge),
        (f"{opponent_score:,}", "rm", width - edge),
    ):
        # A soft shadow keeps white numbers legible on pale moments.
        draw.text((x + 2 * scale, mid_y + 2 * scale), text, font=score_font, fill=SCORE_SHADOW + (110,), anchor=anchor)
        draw.text((x, mid_y), text, font=score_font, fill=WHITE + (255,), anchor=anchor)

    pill_font = _font(PILL_FONT * scale)
    pill_y = h + PILL_GAP * scale
    pill_h = PILL_HEIGHT * scale

    remaining = timeline.seconds_remaining(wall_time)
    if remaining is not None:
        minutes, seconds = divmod(remaining, 60)
        _pill(draw, width / 2, pill_y, pill_h, f"{minutes}:{seconds:02d}", pill_font, WHITE + (235,))

    # Both handles or neither. A lonely pill on one side reads as a label that
    # failed to load, which is exactly what it would be.
    if timeline.anchor_handle and timeline.opponent_handle:
        handle_w = draw.textlength(timeline.anchor_handle, font=pill_font)
        cx = 24 * scale + handle_w / 2 + HANDLE_PILL_PAD * scale
        _pill(draw, cx, pill_y, pill_h, timeline.anchor_handle, pill_font, PILL_TEXT + (235,))
        handle_w = draw.textlength(timeline.opponent_handle, font=pill_font)
        cx = width - 24 * scale - handle_w / 2 - HANDLE_PILL_PAD * scale
        _pill(draw, cx, pill_y, pill_h, timeline.opponent_handle, pill_font, PILL_TEXT + (235,))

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
                a, b = self.timeline.scores_at(wall)
                remaining = self.timeline.seconds_remaining(wall)
                key = (a, b, remaining)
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
