"""
Live battle score bar: recorded scores, interpolation, colours, and render wiring.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.battle_bar import (
    BAR_HEIGHT,
    BLUE,
    PINK,
    PURPLE,
    SHARE_MAX,
    SHARE_MIN,
    YELLOW,
    BattleSide,
    BattleTimeline,
    FrameSource,
    load_battle_timeline,
    load_battle_timeline_by_id,
    render_frame,
)
from packages.shared.models import BattleScore, LiveBattle, Segment, StreamSession, Streamer
from packages.shared.enums import PlatformType, SessionStatus, SegmentStatus
from workers.render_worker import HEADLINE_BAND_H, OUTPUT_H, OUTPUT_W, FFmpegRenderWorker

TWO_SIDES = [
    BattleSide(key="a", handle="heemwtw", own=True, handles=["heemwtw"]),
    BattleSide(key="b", handle="mmeso07", own=False, handles=["mmeso07"]),
]


def _timeline(**over):
    data = dict(
        battle_id=1,
        started_at=1000.0,
        ended_at=1301.0,
        duration_seconds=301,
        start_time_known=True,
        sides=list(TWO_SIDES),
        snapshots=[(1000.0, {"a": 100, "b": 300}), (1010.0, {"a": 500, "b": 100})],
    )
    data.update(over)
    return BattleTimeline(**data)


def _sides(count):
    names = [("me", "heemwtw"), ("alpha", "alpha"), ("bravo", "bravo"), ("charlie", "charlie")]
    return [
        BattleSide(key=key, handle=handle, own=index == 0, handles=[handle])
        for index, (key, handle) in enumerate(names[:count])
    ]


def _multi(count):
    sides = _sides(count)
    values = {side.key: (index + 1) * 100 for index, side in enumerate(sides)}
    return _timeline(sides=sides, snapshots=[(1000.0, values)])


def test_scores_interpolate_between_recorded_snapshots():
    tl = _timeline()
    # Halfway between the two real snapshots.
    assert tl.scores_at(1005.0) == {"a": 300, "b": 200}
    # Held flat outside the recorded range instead of inventing movement.
    assert tl.scores_at(999.0) == {"a": 100, "b": 300}
    assert tl.scores_at(1200.0) == {"a": 500, "b": 100}


def test_share_is_clamped_so_the_trailing_side_never_collapses():
    frame = render_frame(_timeline(), 1000.0)
    assert frame.size == (1080, BAR_HEIGHT + 8 + 44)
    frame = render_frame(_timeline(snapshots=[(1000.0, 5000, 1)]), 1000.0)
    # One white split line, never a sliver: the losing side keeps 32%.
    row = [frame.getpixel((x, 30)) for x in range(1080)]
    pink_end = max(i for i, px in enumerate(row) if px[0] > 200 and px[1] < 90)
    assert pink_end / 1080 <= SHARE_MAX + 0.01
    assert pink_end / 1080 >= SHARE_MIN - 0.01


def test_three_and_four_way_bars_get_room_for_every_side():
    three = render_frame(_multi(3), 1000.0)
    four = render_frame(_multi(4), 1000.0)
    assert three.size == (1080, 170)
    assert four.size == (1080, 170)

    row = [four.getpixel((x, 30)) for x in range(1080)]
    # Own side is always pink and sits first, left to right.
    assert row[10][:3] == PINK
    for colour in (BLUE, YELLOW, PURPLE):
        assert any(px[:3] == colour for px in row)


def test_each_person_keeps_a_distinct_colour_in_a_four_way():
    sides = _sides(4)
    frame = render_frame(_timeline(sides=sides, snapshots=[(1000.0, {s.key: 100 for s in sides})]), 1000.0)
    row = [frame.getpixel((x, 30))[:3] for x in range(1080)]
    # Equal scores split the bar into four even quarters, in side order.
    quarter = 1080 // 4
    assert row[quarter // 2] == PINK
    assert row[quarter + quarter // 2] == BLUE
    assert row[2 * quarter + quarter // 2] == YELLOW
    assert row[3 * quarter + quarter // 2] == PURPLE


def test_a_team_side_names_every_member():
    side = BattleSide(key="team1", own=False, handles=["alpha", "bravo"])
    assert side.label() == "alpha + bravo"
    team_sides = [
        BattleSide(key="team0", own=True, handles=["heemwtw", "mate"]),
        BattleSide(key="team1", own=False, handles=["alpha", "bravo"]),
    ]
    frame = render_frame(
        _timeline(sides=team_sides, snapshots=[(1000.0, {"team0": 400, "team1": 900})]),
        1000.0,
    )
    # Two team sides keep the two-side bar, with one pill under each side.
    assert frame.size == (1080, BAR_HEIGHT + 8 + 44)


def test_frame_source_matches_the_four_way_height():
    src = FrameSource(_multi(4), 1000.0, 10, 1080)
    assert src.height == 170
    frames = list(src.frames(0.5))
    assert len(frames) == 5
    assert len(frames[0]) == 1080 * 170 * 4
    # A narrower inset layout keeps the same proportions.
    inset = FrameSource(_multi(4), 1000.0, 10, 885)
    assert inset.width == 885
    assert len(list(inset.frames(0.1))[0]) == 885 * inset.height * 4


def test_frame_is_fully_transparent_outside_the_battle_window():
    tl = _timeline()
    for t in (900.0, 1400.0):
        frame = render_frame(tl, t)
        assert frame.getbbox() is None


def test_countdown_uses_the_real_battle_duration():
    tl = _timeline()
    assert tl.seconds_remaining(1000.0) == 301
    assert tl.seconds_remaining(1271.0) == 30
    # An unknown start means no honest timer to show.
    assert _timeline(start_time_known=False).seconds_remaining(1000.0) is None


def test_frame_source_reuses_identical_states():
    # Scores hold steady across multiple seconds, so the 1-second (10-frame)
    # animation loop is cached and reused without redrawing every frame.
    tl = _timeline(start_time_known=False, snapshots=[(1000.0, 500, 100), (1100.0, 500, 100)])
    src = FrameSource(tl, 1000.0, 10, 1080)
    assert src.height == BAR_HEIGHT + 8 + 44
    frames = list(src.frames(2.0))
    assert len(frames) == 20
    assert len(frames[0]) == 1080 * src.height * 4
    assert len(src._cache) == 10
    assert len({id(f) for f in frames}) == len(src._cache)


def test_battle_bar_animates_across_frames_and_scales_with_points():
    low = _timeline(snapshots=[(1000.0, 0, 0), (1010.0, 0, 0)])
    high = _timeline(snapshots=[(1000.0, 12000, 8000), (1010.0, 12000, 8000)])

    f_high_a = render_frame(high, 1000.0).tobytes()
    f_high_b = render_frame(high, 1000.3).tobytes()
    assert f_high_a != f_high_b

    # Higher points add more animated fill stripes and clash ripple lines.
    f_low_a = render_frame(low, 1000.0)
    f_high_img = render_frame(high, 1000.0)
    assert f_low_a.tobytes() != f_high_img.tobytes()


def test_handle_pills_are_drawn_as_a_pair():
    """A lone handle reads as a label that failed to load, so neither is drawn."""
    y = BAR_HEIGHT + 8 + 22  # inside the pill band

    def opaque(frame, x0, x1):
        return any(frame.getpixel((x, y))[3] > 0 for x in range(x0, x1))

    both = render_frame(_timeline(), 1000.0)
    assert opaque(both, 0, 200) and opaque(both, both.width - 240, both.width)

    nameless = render_frame(_timeline(sides=[
        BattleSide(key="a", handle="heemwtw", own=True, handles=["heemwtw"]),
        BattleSide(key="b", handle="", own=False, handles=[]),
    ]), 1000.0)
    assert not opaque(nameless, 0, 200)
    assert not opaque(nameless, nameless.width - 240, nameless.width)
    # The timer still shows: it is the battle's real time left.
    assert opaque(nameless, 480, 600)


def test_bar_geometry_follows_each_layout():
    worker = FFmpegRenderWorker()
    assert worker._bar_geometry("fullscreen_fill") == (0, HEADLINE_BAND_H, OUTPUT_W)
    assert worker._bar_geometry("follow_speaker") == (0, HEADLINE_BAND_H, OUTPUT_W)
    square = worker._bar_geometry("square")
    card = int(OUTPUT_W * 0.82)
    assert square == ((OUTPUT_W - card) // 2, (OUTPUT_H - card) // 2, card)
    letterbox = worker._bar_geometry("letterbox_blur")
    box_w = int(OUTPUT_W * 0.86)
    assert letterbox == ((OUTPUT_W - box_w) // 2, HEADLINE_BAND_H, box_w)


def test_bar_is_skipped_without_a_battle():
    worker = FFmpegRenderWorker()
    assert worker._battle_frames(None, 1000.0, 30.0, "fullscreen_fill") is None
    assert worker._battle_frames(_timeline(), None, 30.0, "fullscreen_fill") is None
    src = worker._battle_frames(_timeline(), 1000.0, 30.0, "fullscreen_fill")
    assert src is not None and src.fps == 10


async def _seed_battle(db: AsyncSession, start: datetime, snapshots=None, participants=None) -> tuple:
    streamer = Streamer(
        platform=PlatformType.TIKTOK.value,
        channel_id="heemwtw",
        channel_url="https://www.tiktok.com/@heemwtw/live",
        display_name="Heem",
    )
    db.add(streamer)
    await db.flush()

    session = StreamSession(streamer_id=streamer.id, status=SessionStatus.ACTIVE.value)
    db.add(session)
    await db.flush()

    battle = LiveBattle(
        streamer_id=streamer.id,
        session_id=session.id,
        remote_battle_id="7717446347766450952",
        anchor_user_id="7003390974584226821",
        anchor_handle="heemwtw",
        opponent_user_id="6953237915414856709",
        opponent_handle="mmeso07",
        started_at=start,
        ended_at=start + timedelta(seconds=301),
        duration_seconds=301,
        start_time_known=True,
        participants_json=participants,
    )
    db.add(battle)
    await db.flush()

    for item in (snapshots or ((0, 402, 900), (5, 1200, 700), (40, 2110, 640), (60, 3194, 400))):
        offset, values = item[0], item[1:]
        if len(values) == 2:
            db.add(BattleScore(
                battle_id=battle.id,
                captured_at=start + timedelta(seconds=offset),
                anchor_score=values[0],
                opponent_score=values[1],
            ))
        else:
            db.add(BattleScore(
                battle_id=battle.id,
                captured_at=start + timedelta(seconds=offset),
                anchor_score=0,
                opponent_score=0,
                scores_json=values[0],
            ))
    await db.commit()
    return streamer, session, battle


@pytest.mark.asyncio
async def test_render_worker_maps_a_clip_to_its_battle_window(db_session: AsyncSession, tmp_path):
    start = datetime(2026, 12, 9, 20, 0, 0, tzinfo=timezone.utc)
    streamer, session, battle = await _seed_battle(db_session, start)

    seg_file = tmp_path / "seg_0.mp4"
    seg_file.write_bytes(b"\x00" * 1000)
    segment = Segment(
        session_id=session.id,
        sequence_num=0,
        file_path=str(seg_file),
        start_time=start,
        end_time=start + timedelta(seconds=300),
        duration_seconds=300.0,
        status=SegmentStatus.RECORDED.value,
    )
    db_session.add(segment)
    await db_session.commit()

    worker = FFmpegRenderWorker()
    # Clip starts 40s into the segment, which is 40s into the battle.
    timeline, clip_start = await worker._battle_for_render(
        db_session, streamer.id, segment, [(str(seg_file), 40.0, 30.0)]
    )
    assert timeline is not None
    assert timeline.battle_id == battle.id
    assert clip_start == pytest.approx(start.timestamp() + 40.0)
    # Snapshot exactly at the clip start, so the very first frame is real.
    assert timeline.scores_at(clip_start) == {"a": 2110, "b": 640}


@pytest.mark.asyncio
async def test_a_four_way_battle_reloads_every_side(db_session: AsyncSession):
    start = datetime(2026, 12, 9, 20, 30, 0, tzinfo=timezone.utc)
    participants = [
        {"key": "me", "handle": "heemwtw", "handles": ["heemwtw"], "own": True},
        {"key": "o1", "handle": "alpha", "handles": ["alpha"], "own": False},
        {"key": "o2", "handle": "bravo", "handles": ["bravo"], "own": False},
        {"key": "o3", "handle": "charlie", "handles": ["charlie"], "own": False},
    ]
    values = {"me": 120, "o1": 340, "o2": 560, "o3": 780}
    _streamer, _session, battle = await _seed_battle(
        db_session, start, snapshots=[(0, values)], participants=participants,
    )

    timeline = await load_battle_timeline_by_id(db_session, battle.id)
    assert timeline is not None
    assert [side.key for side in timeline.sides] == ["me", "o1", "o2", "o3"]
    assert [side.handle for side in timeline.sides] == ["heemwtw", "alpha", "bravo", "charlie"]
    assert timeline.scores_at(start.timestamp()) == values


@pytest.mark.asyncio
async def test_clip_outside_the_battle_gets_no_bar(db_session: AsyncSession, tmp_path):
    start = datetime(2026, 12, 9, 20, 0, 0, tzinfo=timezone.utc)
    streamer, session, _battle = await _seed_battle(db_session, start)

    seg_file = tmp_path / "seg_1.mp4"
    seg_file.write_bytes(b"\x00" * 1000)
    segment = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path=str(seg_file),
        start_time=start + timedelta(hours=2),
        duration_seconds=300.0,
        status=SegmentStatus.RECORDED.value,
    )
    db_session.add(segment)
    await db_session.commit()

    worker = FFmpegRenderWorker()
    timeline, clip_start = await worker._battle_for_render(
        db_session, streamer.id, segment, [(str(seg_file), 10.0, 30.0)]
    )
    assert timeline is None and clip_start is None


@pytest.mark.asyncio
async def test_stored_battle_is_reloadable_for_a_re_render(db_session: AsyncSession):
    start = datetime(2026, 12, 9, 21, 0, 0, tzinfo=timezone.utc)
    _streamer, _session, battle = await _seed_battle(db_session, start)

    by_id = await load_battle_timeline_by_id(db_session, battle.id)
    assert by_id is not None and len(by_id.snapshots) == 4

    by_window = await load_battle_timeline(
        db_session,
        battle.streamer_id,
        start + timedelta(seconds=20),
        start + timedelta(seconds=50),
    )
    assert by_window is not None and by_window.battle_id == battle.id

    # A window with no recorded scores behind it stays untouched.
    far = await load_battle_timeline(
        db_session,
        battle.streamer_id,
        start + timedelta(seconds=200),
        start + timedelta(seconds=230),
    )
    assert far is None

    # An unknown battle id cannot be drawn honestly.
    assert await load_battle_timeline_by_id(db_session, 99999) is None
