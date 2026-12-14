"""Co-host names must come from this segment, never from stale battle rows."""
from datetime import datetime, timedelta, timezone

import pytest

from packages.shared.models import LiveBattle, StreamSession, Streamer
from workers.candidate_worker import name_is_spoken, resolve_cohost_names


def _participants(own_handle: str, opponent_handle: str, opponent_nick: str = "") -> list:
    return [
        {"key": "a", "handle": own_handle, "handles": [own_handle], "own": True},
        {
            "key": "b",
            "handle": opponent_handle,
            "handles": [opponent_handle],
            "nicknames": [opponent_nick],
            "own": False,
        },
    ]


async def _seed(db_session, start: datetime, transcript: str = ""):
    streamer = Streamer(
        platform="tiktok",
        channel_id="heemwtw",
        channel_url="https://www.tiktok.com/@heemwtw",
        display_name="Heem",
    )
    db_session.add(streamer)
    await db_session.flush()

    session = StreamSession(
        streamer_id=streamer.id,
        status="active",
        started_at=start - timedelta(hours=1),
    )
    db_session.add(session)
    await db_session.flush()

    from packages.shared.models import Segment, Transcript

    segment = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path="/tmp/seg.mp4",
        duration_seconds=300,
        status="recorded",
        start_time=start,
        end_time=start + timedelta(seconds=300),
        created_at=start,
    )
    db_session.add(segment)
    await db_session.flush()

    if transcript:
        db_session.add(Transcript(segment_id=segment.id, text=transcript))
    await db_session.commit()
    return streamer, session, segment


def _battle(streamer_id: int, session_id, start: datetime, ended, opponent: str, nick: str = "") -> LiveBattle:
    return LiveBattle(
        streamer_id=streamer_id,
        session_id=session_id,
        remote_battle_id=f"b_{int(start.timestamp())}_{opponent}",
        anchor_user_id="1",
        anchor_handle="heemwtw",
        opponent_user_id="2",
        opponent_handle=opponent,
        started_at=start,
        ended_at=ended,
        duration_seconds=300,
        participants_json=_participants("heemwtw", opponent, nick),
    )


@pytest.mark.asyncio
async def test_stale_open_battle_from_previous_day_is_ignored(db_session):
    """The production bug: an unclosed battle kept naming an absent guest."""
    now = datetime.now(timezone.utc)
    streamer, session, segment = await _seed(db_session, now, transcript="so what do you mean by that")

    # Opponent Ngozi from ~2 days ago, never closed.
    db_session.add(_battle(
        streamer.id, None,
        now - timedelta(days=2), None,
        "ngozifestus_onlybackup", "Ngozi_festus",
    ))
    await db_session.commit()

    names = await resolve_cohost_names(db_session, segment, session, "so what do you mean by that")
    assert names == []


@pytest.mark.asyncio
async def test_previous_session_battle_is_ignored_even_if_recent(db_session):
    now = datetime.now(timezone.utc)
    streamer, session, segment = await _seed(db_session, now, transcript="davrel asked me a question")

    # Recent enough, but recorded in a different stream session.
    db_session.add(_battle(
        streamer.id, session.id + 999,
        now - timedelta(minutes=10), now - timedelta(minutes=5),
        "davrel99", "Davrel",
    ))
    await db_session.commit()

    names = await resolve_cohost_names(db_session, segment, session, "davrel asked me a question")
    assert names == []


@pytest.mark.asyncio
async def test_guest_present_but_unspoken_is_not_offered(db_session):
    """A real battle guest whose name is never said must not be handed to the model."""
    now = datetime.now(timezone.utc)
    streamer, session, segment = await _seed(db_session, now, transcript="we were just talking about music")

    db_session.add(_battle(
        streamer.id, session.id,
        now - timedelta(minutes=3), None,
        "khayrah029", "Khayrah",
    ))
    await db_session.commit()

    names = await resolve_cohost_names(db_session, segment, session, "we were just talking about music")
    assert names == []


@pytest.mark.asyncio
async def test_battle_overlapping_segment_with_spoken_name_is_kept(db_session):
    now = datetime.now(timezone.utc)
    transcript = "khayrah said she is not coming back tonight"
    streamer, session, segment = await _seed(db_session, now, transcript=transcript)

    db_session.add(_battle(
        streamer.id, session.id,
        now - timedelta(minutes=3), None,
        "khayrah029", "Khayrah",
    ))
    await db_session.commit()

    names = await resolve_cohost_names(db_session, segment, session, transcript)
    assert names == ["Khayrah"]


@pytest.mark.parametrize(
    "name,text,expected",
    [
        ("Ngozi_festus", "ngozi asked him why", True),
        ("davrel99", "hello everyone welcome back", False),
        ("Khayrah", "", False),
        ("", "anything", False),
    ],
)
def test_name_grounding(name, text, expected):
    tokens = {t for t in __import__("re").split(r"[^a-z0-9]+", text.lower()) if t}
    assert name_is_spoken(name, text.lower(), tokens) is expected
