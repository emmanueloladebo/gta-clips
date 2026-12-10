"""
Battle recorder: turning live score events into stored battle timelines.

The event shapes here mirror what the real TikTok socket delivered while a
battle was running, including the two awkward cases: a battle with no id on the
event, and the score reset that marks the start of the next battle.
"""
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import workers.battle_worker as battle_worker
from packages.shared.enums import PlatformType, SessionStatus
from packages.shared.models import BattleScore, LiveBattle, StreamSession, Streamer
from workers.battle_worker import BattleWatcher

OURS = "7003390974584226821"     # heemwtw
THEIRS = "6953237915414856709"   # mmeso07


class FakeEvent(SimpleNamespace):
    """An event with every field the recorder reads, defaulted to empty."""

    def __init__(self, **fields):
        super().__init__(
            battle_id="",
            battle_settings=None,
            armies=None,
            team_armies=None,
            anchors_info=None,
            action=0,
            trigger_reason=0,
        )
        self.__dict__.update(fields)


def armies_event(pair, battle_id=""):
    """A LinkMicArmies event carrying one score per anchor."""
    return FakeEvent(
        battle_id=battle_id,
        trigger_reason=1,
        armies={
            OURS: SimpleNamespace(hostscore=pair[0]),
            THEIRS: SimpleNamespace(hostscore=pair[1]),
        },
    )


def anchor(uid, display_id):
    """One entry of the battle event's anchors_info, as the socket sends it."""
    user = SimpleNamespace(
        user_id=int(uid), display_id=display_id, nick_name=display_id, room_id="123",
    )
    return SimpleNamespace(value=SimpleNamespace(user=user))


def team(team_id, user_ids, score):
    """One side of a team battle: a team id, its single anchor, and its total."""
    return SimpleNamespace(
        team_id=int(team_id),
        team_user=[SimpleNamespace(user_id=int(uid)) for uid in user_ids],
        team_total_score=score,
        user_armies=SimpleNamespace(hostscore=score),
    )


async def _watcher(db: AsyncSession, monkeypatch, handle: str) -> BattleWatcher:
    streamer = Streamer(
        platform=PlatformType.TIKTOK.value,
        channel_id=handle,
        channel_url=f"https://www.tiktok.com/@{handle}/live",
        display_name=handle,
        is_monitored=True,
    )
    db.add(streamer)
    await db.flush()
    session = StreamSession(streamer_id=streamer.id, status=SessionStatus.ACTIVE.value)
    db.add(session)
    await db.commit()

    watcher = BattleWatcher(streamer.id, handle, session.id)
    # Identity normally comes from a live room lookup; fix it here.
    watcher.anchor_user_id = OURS
    watcher.room_id = "7717435240583252744"
    # Every event must be able to write, so the test does not depend on wall
    # clock spacing between calls.
    monkeypatch.setattr(battle_worker, "SCORE_WRITE_INTERVAL", 0.0)
    return watcher


async def _battles(db: AsyncSession, streamer_id: int):
    return (await db.execute(
        select(LiveBattle).where(LiveBattle.streamer_id == streamer_id).order_by(LiveBattle.id)
    )).scalars().all()


async def _scores(db: AsyncSession, battle_id: int):
    return [tuple(r) for r in (await db.execute(
        select(BattleScore.anchor_score, BattleScore.opponent_score)
        .where(BattleScore.battle_id == battle_id)
        .order_by(BattleScore.captured_at)
    )).all()]


@pytest.mark.asyncio
async def test_scores_are_oriented_to_our_side(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_orient")

    await watcher._handle_armies(armies_event((120, 900)))
    await watcher._handle_armies(armies_event((340, 910)))

    battles = await _battles(db_session, watcher.streamer_id)
    assert len(battles) == 1
    battle = battles[0]
    assert battle.anchor_user_id == OURS
    assert battle.anchor_handle == watcher.handle
    # Ours first, never the higher number first.
    assert await _scores(db_session, battle.id) == [(120, 900), (340, 910)]
    assert battle.peak_anchor_score == 340
    assert battle.peak_opponent_score == 910


@pytest.mark.asyncio
async def test_a_score_drop_starts_the_next_battle(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_reset")

    for pair in ((2682, 384), (3210, 103), (3240, 165)):
        await watcher._handle_armies(armies_event(pair))
    first = (await _battles(db_session, watcher.streamer_id))[0]

    # A running score never goes backwards, so this is the next battle.
    for pair in ((0, 3), (12, 40), (19, 95)):
        await watcher._handle_armies(armies_event(pair))
    battles = await _battles(db_session, watcher.streamer_id)

    assert len(battles) == 2
    second = battles[1]
    assert second.id != first.id
    # The old battle stops where its last real score landed.
    await db_session.refresh(first)
    assert first.ended_at is not None
    assert first.ended_at >= first.started_at
    assert await _scores(db_session, first.id) == [(2682, 384), (3210, 103), (3240, 165)]
    assert await _scores(db_session, second.id) == [(0, 3), (12, 40), (19, 95)]


@pytest.mark.asyncio
async def test_a_small_mid_battle_dip_is_not_a_new_battle(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_dip")

    # TikTok really did revise a score down by three points mid-battle.
    for pair in ((279, 5574), (279, 5571), (282, 5574)):
        await watcher._handle_armies(armies_event(pair))

    battles = await _battles(db_session, watcher.streamer_id)
    assert len(battles) == 1
    assert await _scores(db_session, battles[0].id) == [(279, 5574), (279, 5571), (282, 5574)]
    assert battles[0].ended_at is None


@pytest.mark.asyncio
async def test_a_finish_event_closes_the_battle(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_finish")

    await watcher._handle_armies(armies_event((500, 300)))
    await watcher._handle_battle(FakeEvent(battle_id="7717466541235604226", action=battle_worker.ACTION_FINISH))

    battle = (await _battles(db_session, watcher.streamer_id))[0]
    await db_session.refresh(battle)
    assert battle.ended_at is not None
    assert watcher._current is None


@pytest.mark.asyncio
async def test_three_sided_battles_are_left_out(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_three")

    event = FakeEvent(
        battle_id="7717469334137948950",
        trigger_reason=1,
        armies={
            OURS: SimpleNamespace(hostscore=100),
            THEIRS: SimpleNamespace(hostscore=200),
            "7680183960554816534": SimpleNamespace(hostscore=300),
        },
    )
    await watcher._handle_armies(event)

    assert await _battles(db_session, watcher.streamer_id) == []


@pytest.mark.asyncio
async def test_a_two_team_battle_needs_one_anchor_per_team(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_team")

    # 2v2: two teams, two anchors each. No single name fits either side.
    crowd = FakeEvent(
        battle_id="7717466541235604299",
        team_armies=[
            team(OURS, [OURS, "111"], 400),
            team(THEIRS, [THEIRS, "222"], 900),
        ],
    )
    await watcher._handle_armies(crowd)
    assert await _battles(db_session, watcher.streamer_id) == []

    # 1v1 played as a team battle: one anchor each, so both sides have a name.
    pair = FakeEvent(
        battle_id="7717466541235604300",
        team_armies=[team(OURS, [OURS], 400), team(THEIRS, [THEIRS], 900)],
    )
    await watcher._handle_armies(pair)
    battles = await _battles(db_session, watcher.streamer_id)
    assert len(battles) == 1
    assert await _scores(db_session, battles[0].id) == [(400, 900)]
    assert battles[0].opponent_user_id == THEIRS


@pytest.mark.asyncio
async def test_a_team_battle_is_named_from_its_anchors(db_session: AsyncSession, mock_session_factory, monkeypatch):
    """A team battle keys its scores by team id, so names need the anchor list."""
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_team_names")
    battle_id = "7717466541235604301"

    # The start event names both anchors; the scores then arrive per team.
    await watcher._handle_battle(FakeEvent(
        battle_id=battle_id,
        action=battle_worker.ACTION_OPEN,
        anchors_info=[anchor(OURS, "heemwtw"), anchor(THEIRS, "mmeso07")],
    ))
    await watcher._handle_armies(FakeEvent(
        battle_id=battle_id,
        team_armies=[team("111", [OURS], 300), team("222", [THEIRS], 800)],
    ))

    battles = await _battles(db_session, watcher.streamer_id)
    assert len(battles) == 1
    # 111 and 222 are team ids; the handles are the anchors inside them.
    assert battles[0].anchor_handle == "heemwtw"
    assert battles[0].opponent_handle == "mmeso07"


@pytest.mark.asyncio
async def test_a_name_arriving_after_the_scores_is_still_written(db_session: AsyncSession, mock_session_factory, monkeypatch):
    """Scores can open a battle before any event names the opponent."""
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_late_name")
    battle_id = "7717466541235604302"

    await watcher._handle_armies(FakeEvent(
        battle_id=battle_id,
        team_armies=[team("111", [OURS], 300), team("222", [THEIRS], 800)],
    ))
    battle = (await _battles(db_session, watcher.streamer_id))[0]
    assert battle.opponent_handle == ""

    await watcher._handle_battle(FakeEvent(
        battle_id=battle_id,
        anchors_info=[anchor(OURS, "heemwtw"), anchor(THEIRS, "mmeso07")],
    ))

    await db_session.refresh(battle)
    # Our own side already had a trustworthy name: the handle we monitor.
    assert battle.anchor_handle == watcher.handle
    assert battle.opponent_handle == "mmeso07"

