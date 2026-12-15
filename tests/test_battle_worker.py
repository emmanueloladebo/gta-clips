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


async def _score_vectors(db: AsyncSession, battle_id: int):
    rows = (await db.execute(
        select(BattleScore.scores_json)
        .where(BattleScore.battle_id == battle_id)
        .order_by(BattleScore.captured_at)
    )).all()
    return [row[0] for row in rows]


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
async def test_a_three_way_battle_records_every_side(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_three")
    third = "7680183960554816534"

    event = FakeEvent(
        battle_id="7717469334137948950",
        trigger_reason=1,
        armies={
            OURS: SimpleNamespace(hostscore=100),
            THEIRS: SimpleNamespace(hostscore=200),
            third: SimpleNamespace(hostscore=300),
        },
    )
    await watcher._handle_armies(event)

    battles = await _battles(db_session, watcher.streamer_id)
    assert len(battles) == 1
    parts = battles[0].participants_json
    assert [p["key"] for p in parts] == [OURS, THEIRS, third]
    assert parts[0]["own"] is True
    assert await _score_vectors(db_session, battles[0].id) == [
        {OURS: 100, THEIRS: 200, third: 300},
    ]


@pytest.mark.asyncio
async def test_a_four_way_battle_records_every_side(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_four")
    second, third, fourth = "111", "222", "333"

    await watcher._handle_armies(FakeEvent(
        battle_id="7717469334137948951",
        armies={
            OURS: SimpleNamespace(hostscore=100),
            second: SimpleNamespace(hostscore=200),
            third: SimpleNamespace(hostscore=300),
            fourth: SimpleNamespace(hostscore=400),
        },
    ))

    battle = (await _battles(db_session, watcher.streamer_id))[0]
    assert len(battle.participants_json) == 4
    assert await _score_vectors(db_session, battle.id) == [
        {OURS: 100, second: 200, third: 300, fourth: 400},
    ]


@pytest.mark.asyncio
async def test_a_two_team_battle_shows_team_totals(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_team")

    # 2v2: two teams, two anchors each. The bar uses the real team totals.
    crowd = FakeEvent(
        battle_id="7717466541235604299",
        team_armies=[
            team(OURS, [OURS, "111"], 400),
            team(THEIRS, [THEIRS, "222"], 900),
        ],
    )
    await watcher._handle_armies(crowd)

    battles = await _battles(db_session, watcher.streamer_id)
    assert len(battles) == 1
    battle = battles[0]
    assert await _scores(db_session, battle.id) == [(400, 900)]
    assert len(battle.participants_json) == 2
    own, other = battle.participants_json
    assert own["own"] is True and own["key"] == OURS
    assert own["members"] == [OURS, "111"]
    assert other["key"] == THEIRS and other["members"] == [THEIRS, "222"]

    # 1v1 played as a team battle stays a clean two-side bar.
    await watcher._handle_armies(FakeEvent(
        battle_id="7717466541235604300",
        team_armies=[team(OURS, [OURS], 300), team(THEIRS, [THEIRS], 700)],
    ))
    battles = await _battles(db_session, watcher.streamer_id)
    assert len(battles) == 2
    assert await _scores(db_session, battles[1].id) == [(300, 700)]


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
async def test_a_team_start_event_waits_for_team_scores(db_session: AsyncSession, mock_session_factory, monkeypatch):
    """A team battle must open on its team keys, not on the anchor ids."""
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_team_start")
    battle_id = "7717466541235604304"

    await watcher._handle_battle(FakeEvent(
        battle_id=battle_id,
        action=0,
        battle_settings=SimpleNamespace(status=battle_worker.STATUS_STARTED, start_time_ms=0,
                                        duration=300, battle_type=battle_worker.BATTLE_TYPE_TEAM),
        anchors_info=[anchor(OURS, "heemwtw"), anchor(THEIRS, "mmeso07")],
    ))
    assert await _battles(db_session, watcher.streamer_id) == []

    await watcher._handle_armies(FakeEvent(
        battle_id=battle_id,
        team_armies=[team(OURS, [OURS], 300), team(THEIRS, [THEIRS], 800)],
    ))
    battle = (await _battles(db_session, watcher.streamer_id))[0]
    assert [p["key"] for p in battle.participants_json] == [OURS, THEIRS]
    assert await _scores(db_session, battle.id) == [(300, 800)]


@pytest.mark.asyncio
async def test_a_two_v_two_battle_names_both_members_per_side(db_session: AsyncSession, mock_session_factory, monkeypatch):
    monkeypatch.setattr(battle_worker, "AsyncSessionLocal", mock_session_factory)
    watcher = await _watcher(db_session, monkeypatch, "rec_team_two")
    battle_id = "7717466541235604303"

    await watcher._handle_battle(FakeEvent(
        battle_id=battle_id,
        action=battle_worker.ACTION_OPEN,
        anchors_info=[
            anchor(OURS, "heemwtw"), anchor("111", "mate"),
            anchor(THEIRS, "mmeso07"), anchor("222", "other"),
        ],
        team_member=[
            SimpleNamespace(team_id=int(OURS), user_id=int(OURS)),
            SimpleNamespace(team_id=int(OURS), user_id=111),
            SimpleNamespace(team_id=int(THEIRS), user_id=int(THEIRS)),
            SimpleNamespace(team_id=int(THEIRS), user_id=222),
        ],
    ))
    await watcher._handle_armies(FakeEvent(
        battle_id=battle_id,
        team_armies=[team(OURS, [OURS, "111"], 400), team(THEIRS, [THEIRS, "222"], 900)],
    ))

    battle = (await _battles(db_session, watcher.streamer_id))[0]
    own, other = battle.participants_json
    assert own["handles"] == ["heemwtw", "mate"]
    assert other["handles"] == ["mmeso07", "other"]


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



def test_guest_avatar_is_read_from_the_event_not_scraped():
    """
    The avatar must come from the live event.

    Fetching the public profile page from the server returns 403, which is why an
    earlier version stored no avatars at all. The event carries the CDN URL even
    for guests whose display id is empty, which is the case that matters.
    """
    from types import SimpleNamespace

    from workers.battle_worker import BattleWatcher, _avatar_url_from_user

    image = SimpleNamespace(url_list=["https://p16-sign.tiktokcdn.com/g.jpeg"])
    guest = SimpleNamespace(
        user_id="6806379389968008198", display_id="", nick_name="", room_id="0",
        avatar_thumb=image, avatar_medium=image, avatar_large=image,
    )

    assert _avatar_url_from_user(guest).startswith("https://p16-sign.tiktokcdn.com/")

    anchors = BattleWatcher._anchors_from_event(
        SimpleNamespace(anchors_info=[SimpleNamespace(value=SimpleNamespace(user=guest))])
    )
    # A guest with no handle but a picture is still identifiable.
    assert anchors["6806379389968008198"]["display_id"] == ""
    assert anchors["6806379389968008198"]["avatar_url"].endswith("g.jpeg")


def test_a_user_without_an_avatar_yields_nothing():
    from types import SimpleNamespace

    from workers.battle_worker import _avatar_url_from_user

    bare = SimpleNamespace(
        user_id="1", display_id="x", nick_name="",
        avatar_thumb=None, avatar_medium=None, avatar_large=None,
    )
    assert _avatar_url_from_user(bare) == ""
