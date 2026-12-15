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
from datetime import datetime, timedelta, timezone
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
# BattleSetting.battle_type: a team battle keys its scores by team id, so it
# must be opened from its first score event, not from the invite's anchor list.
BATTLE_TYPE_TEAM = 2

_CLIENT_AVAILABLE: Optional[bool] = None


def _avatar_url_from_user(user) -> str:
    """
    The user's profile picture URL, taken from the live event itself.

    TikTok sends avatars as ImageModel objects holding a list of CDN URLs, the
    first being the smallest. Falls back through medium and large, and returns
    "" when the user has none (private or hidden guests).

    This is read from the event rather than by fetching the public profile page:
    from a datacenter IP TikTok answers that request with 403, which is why an
    earlier version stored no avatars at all.
    """
    for attr in ("avatar_thumb", "avatar_medium", "avatar_large"):
        image = getattr(user, attr, None)
        if image is None:
            continue
        for url in (getattr(image, "url_list", None) or []):
            url = str(url or "").strip()
            if url.startswith("http"):
                return url
    return ""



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
        # Last recorded vector and last vector seen (every side keyed). A score
        # inside one battle only ever goes up, so a reset means the next battle.
        self._last_scores: dict = {}
        self._last_seen: Optional[dict] = None
        self._last_score_at: Optional[datetime] = None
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

    async def aclose(self) -> None:
        """
        Finish any open battle, then stop the watcher.

        Without this, a streamer going offline (or a worker restart) left the
        battle row open forever. Later segments then treated that old opponent as
        a guest of the current live, and their name leaked into headlines.
        """
        try:
            await self._close_current()
        except Exception as exc:  # pragma: no cover - best effort during shutdown
            logger.debug("Could not close battle for %s: %s", self.handle, exc)
        finally:
            self.stop()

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
                # The event already carries the profile picture on the CDN.
                # Reading it here is reliable; fetching the public profile page
                # from this server is not (TikTok returns 403).
                "avatar_url": _avatar_url_from_user(user),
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
        members = self._members_from_teams(getattr(event, "team_member", None) or [])

        if status == STATUS_FINISHED or action == ACTION_FINISH:
            await self._close_current()
            return

        # A battle's names can arrive on a later event than the scores that
        # opened it. Fill them in instead of leaving a nameless side of the bar.
        if anchors and self._current is not None and (
            not battle_id or battle_id == self._current.remote_battle_id
        ):
            await self._fill_handles(anchors, members)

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
                "members": members or self._pending.get("members") or {},
            }
            return

        if start_ms or duration or battle_type or anchors or members:
            self._pending = {
                "battle_id": battle_id or self._pending.get("battle_id", ""),
                "start_ms": start_ms or int(self._pending.get("start_ms") or 0),
                "duration": duration or int(self._pending.get("duration") or 0),
                "battle_type": battle_type or int(self._pending.get("battle_type") or 0),
                "anchors": anchors or self._pending.get("anchors") or {},
                "members": members or self._pending.get("members") or {},
            }

        # Some start events carry no battle id at all; the first scores open
        # the battle instead, with an id built from the pair and the clock.
        if not battle_id or status != STATUS_STARTED:
            return
        if self._current is not None and self._current.remote_battle_id == battle_id:
            return
        # A team battle keys its scores by team id, which the invite's anchor
        # list does not carry. Let the first score event open it so the sides
        # are keyed correctly from the start.
        if members or getattr(event, "team_armies", None) or battle_type == BATTLE_TYPE_TEAM:
            return

        await self._ensure_identity()
        pending = self._pending
        own = self._pick_anchor(pending.get("anchors") or anchors)
        if not own:
            logger.info("Battle %s on %s: could not tell which anchor is ours; waiting for scores", battle_id, self.handle)
            return
        if not self.anchor_user_id:
            self.anchor_user_id = own

        all_anchors = pending.get("anchors") or anchors
        participants = self._build_participants(own, list(all_anchors.keys()), all_anchors, {})
        await self._close_current()
        await self._open_battle(
            battle_id=battle_id,
            own=own,
            own_handle=self._handle_from_anchors(all_anchors, own) or self.handle,
            opponent=next((uid for uid in all_anchors if uid != own), ""),
            opponent_handle=self._handle_from_anchors(
                all_anchors, next((uid for uid in all_anchors if uid != own), "")
            ),
            start_ms=int(pending.get("start_ms") or 0),
            duration=int(pending.get("duration") or 0),
            battle_type=int(pending.get("battle_type") or 0),
            participants=participants,
        )

    async def _handle_armies(self, event) -> None:
        battle_id = str(getattr(event, "battle_id", "") or "")
        if battle_id == "0":
            battle_id = ""
        scores, members = self._sides_from_event(event)
        if len(scores) < 2:
            self._log_once(
                ("shape", battle_id or "?"),
                "Battle %s on %s reports %d sides; a score bar needs at least 2",
                battle_id or "(no id)", self.handle, len(scores),
            )
            return
        if len(scores) > 4:
            # Four is the widest clean bar; a larger crowd has no honest
            # four-colour layout, so it is left out rather than squeezed.
            self._log_once(
                ("wide", battle_id or "?"),
                "Battle %s on %s reports %d sides; only 2-4 are drawn",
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

        if self._needs_new_battle(battle_id, scores):
            await self._open_from_scores(battle_id, own_key, scores, event, members)

        if self._current is None:
            return

        self._last_seen = dict(scores)
        await self._record_scores(scores)

        if int(getattr(event, "trigger_reason", 0) or 0) == TRIGGER_BATTLE_END:
            await self._close_current()

    def _log_once(self, key: tuple, message: str, *args) -> None:
        if key in self._logged:
            return
        if len(self._logged) > 400:
            self._logged.clear()
        self._logged.add(key)
        logger.info(message, *args)

    def _needs_new_battle(self, battle_id: str, scores: dict) -> bool:
        """True when these scores belong to a battle we are not recording."""
        current = self._current
        if current is None:
            return True
        if battle_id and current.remote_battle_id != battle_id:
            return True
        previous = self._last_seen
        if previous and self._is_reset(previous, scores):
            return True
        return False

    @staticmethod
    def _is_reset(previous: dict, scores: dict) -> bool:
        """
        Every side falling back to single digits marks the next battle.

        Scores run up over a battle and start again from zero for the next one.
        A mid-battle dip does happen (TikTok occasionally revises a gift), but
        it never takes a live score back down to zero.
        """
        if not previous or not scores:
            return False
        return max(scores.values()) <= 10 and max(previous.values()) > 60

    @staticmethod
    def _member_of(key: str, members: Optional[Dict[str, str]]) -> str:
        """One anchor inside a team key, when the key is a team id."""
        for uid, team in (members or {}).items():
            if team == key:
                return uid
        return ""

    @staticmethod
    def _members_from_teams(items) -> Dict[str, str]:
        """Team membership from a battle event's `team_member` list."""
        members: Dict[str, str] = {}
        for item in items or []:
            team_id = str(getattr(item, "team_id", "") or "")
            uid = str(getattr(item, "user_id", "") or "")
            if team_id and uid:
                members[uid] = team_id
        return members

    @staticmethod
    def _handles_for_members(member_ids, anchors: Dict[str, Dict[str, str]],
                             fallback_key: str = "") -> list:
        """Display names for a side from its member user ids, in order."""
        handles: list = []
        for uid in member_ids or []:
            meta = (anchors or {}).get(str(uid))
            if not meta:
                continue
            display = (meta.get("display_id") or "").strip()
            if display and display not in handles:
                handles.append(display)
        if not handles and fallback_key:
            meta = (anchors or {}).get(str(fallback_key))
            display = (meta.get("display_id") or "").strip() if meta else ""
            if display:
                handles.append(display)
        return handles

    @staticmethod
    def _member_ids(key: str, members: Optional[Dict[str, str]] = None) -> list:
        ids = [uid for uid, team in (members or {}).items() if team == key]
        return ids or [key]

    @staticmethod
    def _nicknames_for_members(member_ids, anchors: Dict[str, Dict[str, str]],
                               fallback_key: str = "") -> list:
        """TikTok display names (`nick_name`) for a side from its member user ids."""
        names: list = []
        for uid in member_ids or []:
            meta = (anchors or {}).get(str(uid))
            if not meta:
                continue
            nick = (meta.get("nick_name") or "").strip()
            if nick and nick not in names:
                names.append(nick)
        if not names and fallback_key:
            meta = (anchors or {}).get(str(fallback_key))
            nick = (meta.get("nick_name") or "").strip() if meta else ""
            if nick:
                names.append(nick)
        return names

    async def _attach_avatars(self, db, participants: list) -> list:
        """
        Fill in any avatar the event did not carry.

        TikTok includes the profile picture on the battle event, so most sides
        already have one by this point. The public profile page is deliberately
        not scraped: from a datacenter IP TikTok answers 403, which silently
        produced no avatars at all.
        """
        out = []
        for participant in participants:
            part = dict(participant)
            if not part.get("own") and not part.get("avatar_url"):
                logger.debug(
                    "No avatar on the event for %s", part.get("handle") or part.get("key")
                )
            out.append(part)
        return out

    def _build_participants(self, own_key: str, keys, anchors: Dict[str, Dict[str, str]],
                            members: Optional[Dict[str, str]] = None) -> list:
        """
        Stable left-to-right sides: our own first, then the others.

        Order is fixed when the battle opens so a colour never moves to another
        person while the battle is running.
        """
        ordered = [own_key]
        ordered += sorted(str(k) for k in keys if str(k) != str(own_key))
        participants = []
        for key in ordered:
            key = str(key)
            member_ids = self._member_ids(key, members)
            handles = self._handles_for_members(member_ids, anchors, key)
            nicknames = self._nicknames_for_members(member_ids, anchors, key)
            own = key == str(own_key)
            if own and not handles and self.handle:
                handles = [self.handle]
                member_ids = member_ids or [key]
            avatar_url = ""
            for member in member_ids:
                candidate = (anchors.get(str(member)) or {}).get("avatar_url") or ""
                if candidate:
                    avatar_url = candidate
                    break
            if not avatar_url and handles:
                match = next((m for m in anchors.values()
                              if m.get("display_id") in handles), None)
                avatar_url = (match or {}).get("avatar_url") or ""

            participants.append({
                "key": key,
                "handle": handles[0] if handles else "",
                "handles": handles,
                "nicknames": nicknames,
                "members": member_ids,
                "own": own,
                "avatar_url": avatar_url,
            })
        return participants

    async def _open_from_scores(self, battle_id: str, own_key: str, scores: Dict[str, int], event,
                                members: Optional[Dict[str, str]] = None) -> None:
        """Open a battle from its first observed score snapshot."""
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
        members = members or pending.get("members") or {}
        participants = self._build_participants(own_key, list(scores.keys()), anchors, members)
        own_handle = next((p["handle"] for p in participants if p["own"]), "") or self.handle
        opponents = [p for p in participants if not p["own"]]
        opponent = opponents[0] if opponents else None
        if not battle_id:
            self._synthetic_seq += 1
            battle_id = (
                f"{own_key}-{len(scores)}way-"
                f"{int(datetime.now(timezone.utc).timestamp() * 1000)}-{self._synthetic_seq}"
            )
        await self._open_battle(
            battle_id=battle_id,
            own=self.anchor_user_id or self._member_of(own_key, members) or own_key,
            own_handle=own_handle,
            opponent=(self._member_of(opponent["key"], members) or opponent["key"]) if opponent else "",
            opponent_handle=opponent["handle"] if opponent else "",
            start_ms=start_ms,
            duration=duration,
            battle_type=int(pending.get("battle_type") or 0),
            participants=participants,
        )

    @staticmethod
    def _sides_from_event(event) -> tuple:
        """
        Running scores for every side, plus team membership when available.

        A solo battle reports one score per anchor in `armies`, whether there
        are two, three, or four anchors. A team battle reports team totals in
        `team_armies` keyed by team id; each team can have one or more members.
        """
        teams = getattr(event, "team_armies", None) or []
        if teams:
            scores: Dict[str, int] = {}
            members: Dict[str, str] = {}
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
            if len(scores) >= 2:
                return scores, members

        # A solo battle reports one score per anchor, however many anchors.
        scores = {}
        for anchor_id, payload in (getattr(event, "armies", None) or {}).items():
            try:
                scores[str(anchor_id)] = int(getattr(payload, "hostscore", 0) or 0)
            except Exception:
                continue
        return (scores, {}) if len(scores) >= 2 else ({}, {})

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
                           opponent_handle: str, start_ms: int, duration: int, battle_type: int,
                           participants: Optional[list] = None) -> None:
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
                self._last_scores = {}
                self._last_seen = None
                return

            # Fetch each guest's profile picture once, at battle open. TikTok
            # does not send it on the battle event, but it is public on the
            # profile page. Stored on the participants so a later render can fill
            # a guest tile that would otherwise be a black box.
            try:
                async with AsyncSessionLocal() as adb:
                    participants = await self._attach_avatars(adb, participants or [])
            except Exception as exc:
                logger.debug("Avatar lookup skipped for %s: %s", self.handle, exc)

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
                participants_json=participants or None,
            )
            db.add(battle)
            await db.commit()
            await db.refresh(battle)
            self._current = battle
            self._last_write = datetime.min.replace(tzinfo=timezone.utc)
            self._last_score_at = None
            self._last_scores = {}
            self._last_seen = None
            logger.info(
                "Battle started for %s: %s vs %s (%d sides, %ss, start known=%s)",
                self.handle, own_handle or own, opponent_handle or opponent,
                len(participants or []), duration, start_known,
            )

    async def _fill_handles(self, anchors: Dict[str, Dict[str, str]],
                            members: Optional[Dict[str, str]] = None) -> None:
        """
        Put anchor names on the battle already being recorded.

        Scores can open a battle before any event carries names, so the names
        are written here as soon as one does. Team sides collect every member.
        """
        battle = self._current
        if battle is None:
            return
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(LiveBattle).where(LiveBattle.id == battle.id))).scalar_one_or_none()
            if row is None:
                return
            parts = [dict(p) for p in (getattr(row, "participants_json", None) or []) if isinstance(p, dict)]
            changed = False
            if parts:
                for part in parts:
                    key = str(part.get("key") or "")
                    if not key:
                        continue
                    member_ids = part.get("members") or self._member_ids(key, members)
                    handles = self._handles_for_members(member_ids, anchors, key)
                    if not handles:
                        continue
                    if not part.get("handles") or not part.get("handle"):
                        part["handles"] = handles
                        part["handle"] = handles[0]
                        changed = True
                own_part = next((p for p in parts if p.get("own")), None)
                opp_part = next((p for p in parts if not p.get("own")), None)
                own_handle = (own_part or {}).get("handle") or self.handle
                opp_handle = (opp_part or {}).get("handle") or ""
                if changed:
                    row.participants_json = parts
                    battle.participants_json = parts
            else:
                own_handle = self._handle_from_anchors(anchors, row.anchor_user_id or "") or self.handle
                opp_handle = self._handle_from_anchors(anchors, row.opponent_user_id or "")

            for field, value in (("anchor_handle", own_handle), ("opponent_handle", opp_handle)):
                if value and not getattr(row, field, ""):
                    setattr(row, field, value)
                    setattr(battle, field, value)
            await db.commit()

    async def _record_scores(self, scores: dict) -> None:
        if self._current is None:
            return
        now = datetime.now(timezone.utc)
        if (now - self._last_write).total_seconds() < SCORE_WRITE_INTERVAL:
            return
        self._last_write = now
        values = {str(key): int(value) for key, value in scores.items()}
        self._last_scores = dict(values)
        self._last_score_at = now
        battle_id = self._current.id
        async with AsyncSessionLocal() as db:
            battle = (await db.execute(select(LiveBattle).where(LiveBattle.id == battle_id))).scalar_one_or_none()
            if battle is None:
                return

            parts = [dict(p) for p in (getattr(battle, "participants_json", None) or []) if isinstance(p, dict)]
            known = {str(p.get("key")) for p in parts}
            pending = self._pending
            changed = False
            for key in values:
                if key in known:
                    continue
                member_ids = self._member_ids(key, pending.get("members") or {})
                handles = self._handles_for_members(
                    member_ids, pending.get("anchors") or {}, key,
                )
                parts.append({
                    "key": key,
                    "handle": handles[0] if handles else "",
                    "handles": handles,
                    "members": member_ids,
                    "own": False,
                })
                known.add(key)
                changed = True
            if changed:
                battle.participants_json = parts
                self._current.participants_json = parts

            own_key = next((str(p.get("key")) for p in parts if p.get("own")), "")
            if not own_key:
                own_key = str(self._current.anchor_user_id or "")
            anchor_score = int(values.get(own_key, 0))
            others = [value for key, value in values.items() if key != own_key]
            opponent_score = max(others) if others else 0

            db.add(BattleScore(
                battle_id=battle_id,
                captured_at=now,
                anchor_score=anchor_score,
                opponent_score=opponent_score,
                scores_json=values,
            ))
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
                parts = [p for p in (getattr(battle, "participants_json", None) or []) if isinstance(p, dict)]
                own_key = next((str(p.get("key")) for p in parts if p.get("own")), "")
                anchor_score = int(self._last_scores.get(own_key, 0))
                others = [v for k, v in self._last_scores.items() if k != own_key]
                opponent_score = max(others) if others else 0
                battle.peak_anchor_score = max(int(battle.peak_anchor_score or 0), anchor_score)
                battle.peak_opponent_score = max(int(battle.peak_opponent_score or 0), opponent_score)
                await db.commit()
        logger.info("Battle finished for %s (%s)", self.handle, battle_id)
        self._current = None
        self._last_score_at = None
        self._last_scores = {}
        self._last_seen = None
        self._pending = {}


async def close_stale_battles(max_age_hours: float = 3.0) -> int:
    """
    End battle rows that can no longer be running.

    A battle lasts minutes, so an open row older than a few hours is a record
    left behind by a dropped socket or a restart. Closing it here keeps the
    co-host lookup honest even if the in-memory watcher that owned it is gone.
    """
    from sqlalchemy import select

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=max_age_hours)
    closed = 0
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(LiveBattle).where(
                LiveBattle.ended_at.is_(None),
                LiveBattle.started_at < cutoff,
            )
        )).scalars().all()

        for battle in rows:
            started = _aware(battle.started_at) or cutoff
            last_score = (await db.execute(
                select(BattleScore.captured_at)
                .where(BattleScore.battle_id == battle.id)
                .order_by(BattleScore.captured_at.desc())
                .limit(1)
            )).scalar_one_or_none()
            ended = _aware(last_score)
            if ended is None:
                duration = int(battle.duration_seconds or 0) or 10 * 60
                ended = started + timedelta(seconds=duration)
            battle.ended_at = max(started, ended)
            closed += 1

        if closed:
            await db.commit()
            logger.info("Closed %s stale open battle(s)", closed)
    return closed


class BattleSupervisor:
    """Starts one watcher per live, captured TikTok streamer."""

    def __init__(self):
        self.watchers: Dict[int, BattleWatcher] = {}

    async def refresh(self) -> None:
        # Close abandoned rows even when battle capture is paused, so they can
        # never be mistaken for a guest of a later clip.
        await close_stale_battles()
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
                await existing.aclose()
            watcher = BattleWatcher(streamer.id, handle, session_by_streamer[streamer.id])
            self.watchers[streamer.id] = watcher
            watcher.start()

        for streamer_id in list(self.watchers):
            if streamer_id not in keep:
                await self.watchers.pop(streamer_id).aclose()

    async def shutdown(self) -> None:
        for watcher in list(self.watchers.values()):
            await watcher.aclose()
        self.watchers.clear()


battle_supervisor = BattleSupervisor()
