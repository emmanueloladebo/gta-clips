"""
Live TikTok battle recorder.

A battle score only exists while the battle is running: the number moves in the
TikTok room's live event stream and is gone once the battle ends. To keep it, we
listen to the same public event socket the app uses, for every TikTok streamer we
are already capturing, and store the score timeline as it moves. Rendering later
looks the battle up by the clip's own wall-clock window.

No account, cookie, signing key, OCR or vision model is involved. The client
library is AGPL-3.0 and is used here as an internal service only.

The socket carries chat and gift traffic too, so the client is kept strictly
read-only: it never posts, follows, or sends anything.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Optional

from sqlalchemy import select

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import BattleScore, LiveBattle, StreamSession, Streamer
from packages.shared.enums import PlatformType, SessionStatus, StreamerStatus
from packages.shared.platforms import _fetch_tiktok_room, normalize_tiktok_username

logger = logging.getLogger("battle_worker")

# One snapshot a second is enough: scores update in whole points and the bar
# interpolates between recorded values.
SCORE_WRITE_INTERVAL = 1.0
# How long to wait after the socket drops before reconnecting. A room that
# refuses a connection (rate limit, challenge page) must not be hammered: each
# retry backs off, and a successful connection resets the delay.
RECONNECT_SECONDS = 8
RECONNECT_MAX_SECONDS = 300
SUPERVISOR_SECONDS = 20

# LinkMicBattle action/status values, mirrored from the proto enums so the
# recorder does not depend on enum internals.
ACTION_OPEN = 4
ACTION_FINISH = 5
STATUS_STARTED = 1
STATUS_FINISHED = 2
TRIGGER_BATTLE_END = 2

_CLIENT_AVAILABLE: Optional[bool] = None


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite hands back naive datetimes; they were stored as UTC."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _load_client():
    """Import the TikTok live client, tolerating an image without it."""
    global _CLIENT_AVAILABLE
    if _CLIENT_AVAILABLE is False:
        return None, None, None
    try:
        # The library logs a harmless parse error for an unrelated message type
        # on every connection; keep the worker log readable.
        logging.getLogger("TikTokLive").setLevel(logging.CRITICAL)
        logging.getLogger("TikTokLive.proto").setLevel(logging.CRITICAL)
        from TikTokLive import TikTokLiveClient
        from TikTokLive.events import LinkMicArmiesEvent, LinkMicBattleEvent
        _CLIENT_AVAILABLE = True
        return TikTokLiveClient, LinkMicBattleEvent, LinkMicArmiesEvent
    except Exception as exc:  # pragma: no cover - depends on the deployed image
        _CLIENT_AVAILABLE = False
        logger.warning("TikTok live client unavailable; battle scores are off (%s)", exc)
        return None, None, None


class BattleWatcher:
    """Records battles for one live TikTok room."""

    def __init__(self, streamer_id: int, handle: str, session_id: Optional[int]):
        self.streamer_id = streamer_id
        self.handle = normalize_tiktok_username(handle)
        self.session_id = session_id
        self.room_id: str = ""
        self.anchor_user_id: str = ""
        self._stop = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self._client = None
        self._current: Optional[LiveBattle] = None
        # Battle metadata seen before the first score arrives (an invite/OPEN
        # event). Held in memory so the battle is only recorded from the moment
        # scores are actually running.
        self._pending: dict = {}
        self._last_write = datetime.min.replace(tzinfo=timezone.utc)
        self._last_scores = (0, 0)
        self._last_score_at: Optional[datetime] = None
        # Last pair seen, oriented as (ours, theirs). A score inside one battle
        # only ever goes up, so a drop means the next battle has started.
        self._last_pair: Optional[tuple] = None
        # Battles without an id on the event still need a unique local key.
        self._synthetic_seq = 0
        # The client dispatches events as concurrent tasks, so a battle start and
        # its first score can arrive interleaved. One lock keeps the recorder
        # state single-threaded and stops duplicate battle rows.
        self._lock = asyncio.Lock()
        # One-shot diagnostics, so a misread event shape shows up in the log
        # once instead of every second.
        self._logged: set = set()

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name=f"battle_{self.streamer_id}")

    def stop(self) -> None:
        self._stop.set()
        if self._client is not None:
            try:
                asyncio.create_task(self._client.disconnect())
            except Exception:
                pass
        if self._task is not None:
            self._task.cancel()

    async def _run(self) -> None:
        TikTokLiveClient, BattleEvent, ArmiesEvent = _load_client()
        if TikTokLiveClient is None:
            return
        # Proves the socket really came up, not just that a task was spawned.
        from TikTokLive.events import ConnectEvent

        delay = RECONNECT_SECONDS
        while not self._stop.is_set():
            client = TikTokLiveClient(unique_id=self.handle)
            self._client = client

            @client.on(BattleEvent)
            async def _on_battle(event, watcher=self):
                async with watcher._lock:
                    await watcher._handle_battle(event)

            @client.on(ArmiesEvent)
            async def _on_armies(event, watcher=self):
                async with watcher._lock:
                    await watcher._handle_armies(event)

            @client.on(ConnectEvent)
            async def _on_connect(event, watcher=self):
                logger.info("Battle listener connected for %s", watcher.handle)

            began = asyncio.get_running_loop().time()
            try:
                await client.connect()
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.info("Battle listener for %s stopped: %s", self.handle, str(exc)[:160])
            lasted = asyncio.get_running_loop().time() - began
            if self._stop.is_set():
                return

            if lasted >= 120:
                delay = RECONNECT_SECONDS
            else:
                # Short-lived connections mean the room is refusing us; back off
                # instead of retrying every few seconds.
                delay = min(RECONNECT_MAX_SECONDS, max(RECONNECT_SECONDS, delay * 2))
                logger.info("Battle listener for %s retrying in %ss", self.handle, delay)
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                return

    # -- anchor resolution -------------------------------------------------

    async def _ensure_identity(self) -> None:
        """Learn this room's own TikTok user id so scores are never swapped."""
        if self.anchor_user_id:
            return
        room = await _fetch_tiktok_room(self.handle, f"https://www.tiktok.com/@{self.handle}/live")
        if room:
            self.room_id = str(room.get("room_id") or "")
            self.anchor_user_id = str(room.get("user_id") or "")

    def _pick_anchor(self, anchors: Dict[str, Dict[str, str]]) -> Optional[str]:
        """Which anchor id belongs to the streamer we are watching."""
        handle = self.handle.lower()
        for uid, info in anchors.items():
            if (info.get("display_id") or "").lower() == handle:
                return uid
        if self.room_id:
            for uid, info in anchors.items():
                if info.get("room_id") and info["room_id"] == self.room_id:
                    return uid
        if self.anchor_user_id and self.anchor_user_id in anchors:
            return self.anchor_user_id
        return None

    @staticmethod
    def _anchors_from_event(event) -> Dict[str, Dict[str, str]]:
        anchors: Dict[str, Dict[str, str]] = {}
        for wrapper in (getattr(event, "anchors_info", None) or []):
            info = getattr(wrapper, "value", None)
            user = getattr(info, "user", None) if info is not None else None
            if user is None:
                continue
            uid = str(getattr(user, "user_id", "") or "")
            if not uid:
                continue
            anchors[uid] = {
                "display_id": (getattr(user, "display_id", "") or "").strip(),
                "nick_name": (getattr(user, "nick_name", "") or "").strip(),
                "room_id": str(getattr(user, "room_id", "") or ""),
            }
        return anchors

    @staticmethod
    def _handle_from_anchors(anchors: Dict[str, Dict[str, str]], key: str,
                             members: Optional[Dict[str, str]] = None) -> str:
        """
        The handle for one side of a bar, given that side's score key.

        A 1v1 battle keys its scores by anchor user id, so the key is the anchor.
        A two-team battle keys them by team id, so the key has to be mapped back
        to the single anchor sitting in that team.
        """
        if not key:
            return ""
        for uid, meta in anchors.items():
            if uid != key and (not members or members.get(uid) != key):
                continue
            return meta.get("display_id") or ""
        return ""

    # -- battle events -----------------------------------------------------

    async def _handle_battle(self, event) -> None:
        settings_obj = getattr(event, "battle_settings", None)
        battle_id = str(getattr(event, "battle_id", "") or getattr(settings_obj, "battle_id", "") or "")
        if battle_id == "0":
            battle_id = ""
        action = int(getattr(event, "action", 0) or 0)
        status = int(getattr(settings_obj, "status", 0) or 0) if settings_obj is not None else 0

        start_ms = int(getattr(settings_obj, "start_time_ms", 0) or 0) if settings_obj is not None else 0
        duration = int(getattr(settings_obj, "duration", 0) or 0) if settings_obj is not None else 0
        battle_type = int(getattr(settings_obj, "battle_type", 0) or 0) if settings_obj is not None else 0
        anchors = self._anchors_from_event(event)

        if status == STATUS_FINISHED or action == ACTION_FINISH:
            await self._close_current()
            return

        # A battle's names can arrive on a later event than the scores that
        # opened it. Fill them in instead of leaving a nameless side of the bar.
        if anchors and self._current is not None and (
            not battle_id or battle_id == self._current.remote_battle_id
        ):
            await self._fill_handles(anchors)

        if action == ACTION_OPEN:
            # A new invite means whatever we were recording has ended. The
            # battle itself is not opened here: a bar drawn before the first
            # score exists would be invented.
            await self._close_current()
            self._pending = {
                "battle_id": battle_id,
                "start_ms": start_ms,
                "duration": duration,
                "battle_type": battle_type,
                "anchors": anchors or self._pending.get("anchors") or {},
            }
            return

        if start_ms or duration or battle_type or anchors:
            self._pending = {
                "battle_id": battle_id or self._pending.get("battle_id", ""),
                "start_ms": start_ms or int(self._pending.get("start_ms") or 0),
                "duration": duration or int(self._pending.get("duration") or 0),
                "battle_type": battle_type or int(self._pending.get("battle_type") or 0),
                "anchors": anchors or self._pending.get("anchors") or {},
            }

        # Some start events carry no battle id at all; the first scores open
        # the battle instead, with an id built from the pair and the clock.
        if not battle_id or status != STATUS_STARTED:
            return
        if self._current is not None and self._current.remote_battle_id == battle_id:
            return

        await self._ensure_identity()
        own = self._pick_anchor(self._pending.get("anchors") or anchors)
        if not own:
            logger.info("Battle %s on %s: could not tell which anchor is ours; waiting for scores", battle_id, self.handle)
            return
        if not self.anchor_user_id:
            self.anchor_user_id = own

        opponent = next((uid for uid in (self._pending.get("anchors") or anchors) if uid != own), "")
        meta = self._pending
        await self._close_current()
        await self._open_battle(
            battle_id=battle_id,
            own=own,
            own_handle=self._handle_from_anchors(meta["anchors"], own) or self.handle,
            opponent=opponent,
            opponent_handle=self._handle_from_anchors(meta["anchors"], opponent),
            start_ms=int(meta.get("start_ms") or 0),
            duration=int(meta.get("duration") or 0),
            battle_type=int(meta.get("battle_type") or 0),
        )

    async def _handle_armies(self, event) -> None:
        battle_id = str(getattr(event, "battle_id", "") or "")
        if battle_id == "0":
            battle_id = ""
        scores, members = self._scores_from_event(event)
        # A two-sided bar only: two named sides each with one anchor.
        if len(scores) != 2:
            self._log_once(
                ("shape", battle_id or "?"),
                "Battle %s on %s reports %d sides; a two-sided bar needs exactly 2",
                battle_id or "(no id)", self.handle, len(scores),
            )
            return

        await self._ensure_identity()
        own_key = self._match_side(scores, members)
        if own_key is None:
            self._log_once(
                ("side", battle_id or "?"),
                "Battle %s on %s: cannot match our anchor id %s to sides %s",
                battle_id or "(no id)", self.handle, self.anchor_user_id or "?", sorted(scores),
            )
            return
        other_key = next(k for k in scores if k != own_key)
        pair = (scores[own_key], scores[other_key])

        if self._needs_new_battle(battle_id, pair):
            await self._open_from_scores(battle_id, own_key, other_key, event, members)

        if self._current is None:
            return

        self._last_pair = pair
        await self._record_scores(pair[0], pair[1])

        if int(getattr(event, "trigger_reason", 0) or 0) == TRIGGER_BATTLE_END:
            await self._close_current()

    def _log_once(self, key: tuple, message: str, *args) -> None:
        if key in self._logged:
            return
        if len(self._logged) > 400:
            self._logged.clear()
        self._logged.add(key)
        logger.info(message, *args)

    def _needs_new_battle(self, battle_id: str, pair: tuple) -> bool:
        """True when this score pair belongs to a battle we are not recording."""
        current = self._current
        if current is None:
            return True
        if battle_id and current.remote_battle_id != battle_id:
            return True
        previous = self._last_pair
        if previous is not None and self._is_reset(previous, pair):
            return True
        return False

    @staticmethod
    def _is_reset(previous: tuple, pair: tuple) -> bool:
        """
        Both sides falling back to single digits marks the next battle.

        Scores run up over a battle and start again from zero for the next one.
        A mid-battle dip does happen (TikTok occasionally revises a gift), but
        it never takes a live score back down to zero.
        """
        return max(pair) <= 10 and max(previous) > 60

    @staticmethod
    def _member_of(key: str, members: Optional[Dict[str, str]]) -> str:
        """The single anchor inside a team key, when the key is a team id."""
        for uid, team in (members or {}).items():
            if team == key:
                return uid
        return ""

    async def _open_from_scores(self, battle_id: str, own_key: str, other_key: str, event,
                                members: Optional[Dict[str, str]] = None) -> None:
        """Open a battle from its first observed score pair."""
        if self._current is not None:
            # The previous battle never sent its own finish; close it where its
            # last score landed so it cannot absorb this one.
            await self._close_current()

        pending = self._pending if self._pending.get("battle_id") in ("", battle_id) else {}
        settings_obj = getattr(event, "battle_settings", None)
        start_ms = int(getattr(settings_obj, "start_time_ms", 0) or 0) if settings_obj is not None else 0
        duration = int(getattr(settings_obj, "duration", 0) or 0) if settings_obj is not None else 0
        start_ms = start_ms or int(pending.get("start_ms") or 0)
        duration = duration or int(pending.get("duration") or 0)

        anchors = pending.get("anchors") or {}
        own_handle = self._handle_from_anchors(anchors, own_key, members) or self.handle
        opponent_handle = self._handle_from_anchors(anchors, other_key, members)
        if not battle_id:
            self._synthetic_seq += 1
            battle_id = (
                f"{own_key}-{other_key}-"
                f"{int(datetime.now(timezone.utc).timestamp() * 1000)}-{self._synthetic_seq}"
            )
        await self._open_battle(
            battle_id=battle_id,
            own=self.anchor_user_id or self._member_of(own_key, members) or own_key,
            own_handle=own_handle,
            opponent=self._member_of(other_key, members) or other_key,
            opponent_handle=opponent_handle,
            start_ms=start_ms,
            duration=duration,
            battle_type=int(pending.get("battle_type") or 0),
        )

    @staticmethod
    def _scores_from_event(event) -> tuple:
        """
        Running scores for both sides, plus team membership when available.

        A normal 1v1 battle reports one score per anchor in `armies`. A team
        battle leaves `armies` empty and reports team totals in `team_armies`
        keyed by team id. Only a two-team battle where each team is a single
        anchor is used: that keeps one real name on each side of the bar. A
        3-way battle, or a team with several members, has no honest left/right
        pair and is left out.
        """
        scores: Dict[str, int] = {}
        members: Dict[str, str] = {}

        for anchor_id, payload in (getattr(event, "armies", None) or {}).items():
            try:
                scores[str(anchor_id)] = int(getattr(payload, "hostscore", 0) or 0)
            except Exception:
                continue
        if len(scores) >= 2:
            return scores, members

        scores = {}
        teams = getattr(event, "team_armies", None) or []
        if len(teams) != 2:
            return {}, {}
        if sum(len(getattr(t, "team_user", None) or []) for t in teams) != 2:
            return {}, {}
        for team in teams:
            users = getattr(team, "team_user", None) or []
            team_id = str(getattr(team, "team_id", "") or "")
            if not team_id and users:
                team_id = str(getattr(users[0], "user_id", "") or "")
            if not team_id:
                return {}, {}
            army = getattr(team, "user_armies", None)
            score = getattr(army, "hostscore", None) if army is not None else None
            if score is None:
                score = getattr(team, "team_total_score", 0)
            try:
                scores[team_id] = int(score or 0)
            except Exception:
                return {}, {}
            for user in users:
                uid = str(getattr(user, "user_id", "") or "")
                if uid:
                    members[uid] = team_id
        return scores, members

    def _match_side(self, scores: Dict[str, int], members: Dict[str, str]) -> Optional[str]:
        """Which key in `scores` is the streamer we are watching."""
        candidates = []
        if self._current is not None:
            candidates.append(self._current.anchor_user_id)
        candidates.append(self.anchor_user_id)
        for uid in candidates:
            if not uid:
                continue
            if uid in scores:
                return uid
            if uid in members and members[uid] in scores:
                return members[uid]
        if self.room_id and self.room_id in scores:
            return self.room_id
        return None

    # -- persistence -------------------------------------------------------

    async def _open_battle(self, battle_id: str, own: str, own_handle: str, opponent: str,
                           opponent_handle: str, start_ms: int, duration: int, battle_type: int) -> None:
        now = datetime.now(timezone.utc)
        started_at = now
        start_known = False
        if start_ms > 0:
            candidate = datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc)
            delta = (now - candidate).total_seconds()
            # Guard against a wildly different clock; a real battle cannot be
            # more than ten minutes old or start in the future.
            if -5.0 <= delta <= 600.0:
                started_at = candidate
                start_known = True

        async with AsyncSessionLocal() as db:
            existing = (await db.execute(
                select(LiveBattle).where(
                    LiveBattle.streamer_id == self.streamer_id,
                    LiveBattle.remote_battle_id == battle_id,
                ).order_by(LiveBattle.id.desc()).limit(1)
            )).scalar_one_or_none()
            if existing is not None and existing.ended_at is None:
                self._current = existing
                self._last_write = datetime.min.replace(tzinfo=timezone.utc)
                self._last_score_at = None
                self._last_pair = None
                return

            battle = LiveBattle(
                streamer_id=self.streamer_id,
                session_id=self.session_id,
                remote_battle_id=battle_id,
                anchor_user_id=own,
                anchor_handle=own_handle or self.handle,
                opponent_user_id=opponent,
                opponent_handle=opponent_handle,
                battle_type=battle_type,
                started_at=started_at,
                duration_seconds=max(0, duration),
                start_time_known=start_known,
            )
            db.add(battle)
            await db.commit()
            await db.refresh(battle)
            self._current = battle
            self._last_write = datetime.min.replace(tzinfo=timezone.utc)
            self._last_score_at = None
            self._last_scores = (0, 0)
            self._last_pair = None
            logger.info(
                "Battle started for %s: %s vs %s (%ss, start known=%s)",
                self.handle, own_handle or own, opponent_handle or opponent, duration, start_known,
            )

    async def _fill_handles(self, anchors: Dict[str, Dict[str, str]]) -> None:
        """
        Put anchor names on the battle already being recorded.

        Scores for a two-team battle open the row before any event carries the
        names, so the names are written here as soon as one does.
        """
        battle = self._current
        if battle is None:
            return
        names = {
            "anchor_handle": self._handle_from_anchors(anchors, battle.anchor_user_id or "") or self.handle,
            "opponent_handle": self._handle_from_anchors(anchors, battle.opponent_user_id or ""),
        }
        missing = {f: v for f, v in names.items() if v and not getattr(battle, f, "")}
        if not missing:
            return
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(LiveBattle).where(LiveBattle.id == battle.id))).scalar_one_or_none()
            if row is None:
                return
            for field, value in missing.items():
                if not getattr(row, field, ""):
                    setattr(row, field, value)
                    setattr(battle, field, value)
            await db.commit()

    async def _record_scores(self, anchor_score: int, opponent_score: int) -> None:
        if self._current is None:
            return
        now = datetime.now(timezone.utc)
        if (now - self._last_write).total_seconds() < SCORE_WRITE_INTERVAL:
            return
        self._last_write = now
        self._last_scores = (anchor_score, opponent_score)
        self._last_score_at = now
        battle_id = self._current.id
        async with AsyncSessionLocal() as db:
            db.add(BattleScore(
                battle_id=battle_id,
                captured_at=now,
                anchor_score=anchor_score,
                opponent_score=opponent_score,
            ))
            battle = (await db.execute(select(LiveBattle).where(LiveBattle.id == battle_id))).scalar_one_or_none()
            if battle is not None:
                battle.peak_anchor_score = max(int(battle.peak_anchor_score or 0), anchor_score)
                battle.peak_opponent_score = max(int(battle.peak_opponent_score or 0), opponent_score)
            await db.commit()

    async def _close_current(self) -> None:
        """Close whatever battle is being recorded, if any."""
        if self._current is not None:
            await self._close_battle(self._current.remote_battle_id)

    async def _close_battle(self, battle_id: str) -> None:
        if self._current is None or self._current.remote_battle_id != battle_id:
            return
        battle_row_id = self._current.id
        now = datetime.now(timezone.utc)
        # End the battle where its last real score landed, not where the finish
        # event happened to arrive after a socket gap.
        ended_at = self._last_score_at or now
        async with AsyncSessionLocal() as db:
            battle = (await db.execute(select(LiveBattle).where(LiveBattle.id == battle_row_id))).scalar_one_or_none()
            if battle is not None:
                started = _aware(battle.started_at) or ended_at
                battle.ended_at = max(ended_at, started)
                anchor_score, opponent_score = self._last_scores
                battle.peak_anchor_score = max(int(battle.peak_anchor_score or 0), anchor_score)
                battle.peak_opponent_score = max(int(battle.peak_opponent_score or 0), opponent_score)
                await db.commit()
        logger.info("Battle finished for %s (%s)", self.handle, battle_id)
        self._current = None
        self._last_score_at = None
        self._last_pair = None
        self._pending = {}


class BattleSupervisor:
    """Starts one watcher per live, captured TikTok streamer."""

    def __init__(self):
        self.watchers: Dict[int, BattleWatcher] = {}

    async def refresh(self) -> None:
        if not settings.BATTLE_BAR_ENABLED:
            await self.shutdown()
            return
        if _load_client()[0] is None:
            return

        async with AsyncSessionLocal() as db:
            sessions = (await db.execute(
                select(StreamSession.streamer_id, StreamSession.id).where(
                    StreamSession.status == SessionStatus.ACTIVE.value
                )
            )).all()
            session_by_streamer = {sid: sess_id for sid, sess_id in sessions}

            streamers = (await db.execute(
                select(Streamer).where(
                    Streamer.platform == PlatformType.TIKTOK.value,
                    Streamer.is_monitored.is_(True),
                    Streamer.live_status == StreamerStatus.LIVE.value,
                )
            )).scalars().all()

        keep = set()
        for streamer in streamers:
            if streamer.id not in session_by_streamer:
                continue
            handle = normalize_tiktok_username(streamer.channel_id or streamer.channel_url or "")
            if not handle:
                continue
            keep.add(streamer.id)
            existing = self.watchers.get(streamer.id)
            if existing is not None and existing.handle == handle:
                existing.session_id = session_by_streamer[streamer.id]
                continue
            if existing is not None:
                existing.stop()
            watcher = BattleWatcher(streamer.id, handle, session_by_streamer[streamer.id])
            self.watchers[streamer.id] = watcher
            watcher.start()

        for streamer_id in list(self.watchers):
            if streamer_id not in keep:
                self.watchers.pop(streamer_id).stop()

    async def shutdown(self) -> None:
        for watcher in list(self.watchers.values()):
            watcher.stop()
        self.watchers.clear()


battle_supervisor = BattleSupervisor()
