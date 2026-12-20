"""
Streamer Platform Adapters for TikTok and Twitch.
Live status is resolved via official APIs where available and Streamlink as a
universal capture-capability probe.
"""
import asyncio
import json
import re
from typing import Optional, Dict, Any
from datetime import datetime, timezone
import httpx
import streamlink
from packages.shared.config import settings
from packages.shared.enums import StreamerStatus, PlatformType


def normalize_tiktok_username(value: str) -> str:
    """Extract a bare TikTok username from a username, @handle, or profile/live URL."""
    raw = (value or "").strip()
    if not raw:
        return ""
    match = re.search(r"tiktok\.com/@([^/?#]+)", raw, flags=re.IGNORECASE)
    if match:
        return match.group(1)
    return raw.lstrip("@").split("/")[0].split("?")[0]


def tiktok_live_url(value: str) -> str:
    """Build the canonical TikTok live URL for a username or URL input."""
    username = normalize_tiktok_username(value)
    return f"https://www.tiktok.com/@{username}/live"


class TwitchAdapter:
    def __init__(self):
        self.client_id = settings.TWITCH_CLIENT_ID
        self.client_secret = settings.TWITCH_CLIENT_SECRET
        self._access_token: Optional[str] = None
        self._token_expires_at: Optional[datetime] = None

    async def _get_app_token(self) -> Optional[str]:
        if not self.client_id or not self.client_secret:
            return None
        if self._access_token and self._token_expires_at and datetime.now(timezone.utc) < self._token_expires_at:
            return self._access_token

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(
                    "https://id.twitch.tv/oauth2/token",
                    params={
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "grant_type": "client_credentials"
                    }
                )
                if res.status_code == 200:
                    data = res.json()
                    self._access_token = data["access_token"]
                    self._token_expires_at = datetime.now(timezone.utc)
                    return self._access_token
        except Exception:
            return None
        return None

    async def check_live_status(self, channel_login: str) -> Dict[str, Any]:
        """
        Check live status using Twitch Helix API (if app keys present)
        or the high-speed Twitch GQL metadata endpoint (real-time viewers, title without developer keys).
        """
        clean_login = channel_login.lower().strip().replace("https://twitch.tv/", "").replace("twitch.tv/", "").rstrip("/")
        token = await self._get_app_token()
        if token:
            try:
                headers = {
                    "Client-ID": self.client_id,
                    "Authorization": f"Bearer {token}"
                }
                async with httpx.AsyncClient(timeout=8.0) as client:
                    res = await client.get(
                        "https://api.twitch.tv/helix/streams",
                        headers=headers,
                        params={"user_login": clean_login}
                    )
                    if res.status_code == 200:
                        data = res.json()
                        streams = data.get("data", [])
                        if streams:
                            s = streams[0]
                            return {
                                "is_live": True,
                                "title": s.get("title", ""),
                                "game": s.get("game_name", ""),
                                "viewers": s.get("viewer_count", 0),
                                "session_id": s.get("id")
                            }
                        return {"is_live": False, "title": None, "game": None, "viewers": 0, "session_id": None}
            except Exception:
                pass

        # High-speed public Twitch GQL metadata endpoint
        try:
            gql_headers = {
                "Client-ID": "kimne78kx3ncx6brgo4mv6wki5h1ko",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            }
            gql_payload = [
                {
                    "operationName": "StreamMetadata",
                    "variables": {"channelLogin": clean_login},
                    "query": "query StreamMetadata($channelLogin: String!) { user(login: $channelLogin) { stream { id title viewersCount game { name } } } }"
                }
            ]
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.post("https://gql.twitch.tv/gql", headers=gql_headers, json=gql_payload)
                if res.status_code == 200:
                    data = res.json()
                    if isinstance(data, list) and len(data) > 0:
                        stream = data[0].get("data", {}).get("user", {}).get("stream")
                        if stream:
                            return {
                                "is_live": True,
                                "title": stream.get("title") or "Live Stream",
                                "game": (stream.get("game") or {}).get("name") or "",
                                "viewers": stream.get("viewersCount", 0),
                                "session_id": str(stream.get("id") or "")
                            }
                        return {"is_live": False, "title": None, "game": None, "viewers": 0, "session_id": None}
        except Exception:
            pass

        return await check_streamlink_live(f"https://twitch.tv/{clean_login}")


class TikTokAdapter:
    """
    TikTok live adapter.

    Liveness is read from TikTok's public live-room endpoint, where
    `user.status == 2` means the creator is streaming right now. This is
    independent of streamlink, so detection still works when a capture session
    is unavailable. Streamlink remains the capture backend and requires an
    authenticated cookie.
    """

    async def check_live_status(self, channel_id_or_url: str) -> Dict[str, Any]:
        username = normalize_tiktok_username(channel_id_or_url)
        url = tiktok_live_url(username)

        room = await _fetch_tiktok_room(username, url)
        if room is not None:
            if _tiktok_status_is_live(room.get("status")):
                return {
                    "is_live": True,
                    "title": room.get("title") or "Live Stream",
                    "game": "",
                    "viewers": room.get("viewers") or 0,
                    "session_id": str(room.get("room_id") or f"tt_{username}"),
                }
            return {"is_live": False, "title": None, "game": None, "viewers": 0, "session_id": None}

        # Room metadata unavailable (network/blocked): fall back to streamlink.
        return await check_streamlink_live(url)


def _tiktok_status_is_live(status: Any) -> bool:
    """TikTok reports a live room as status 2; every other value is offline."""
    try:
        return int(status) == 2
    except (TypeError, ValueError):
        return False


async def _fetch_tiktok_room(username: str, live_url: str) -> Optional[Dict[str, Any]]:
    """
    Read TikTok's public live-room metadata for a username.

    Returns the creator's live status, current viewer count, room id and title,
    or None when the endpoint could not be reached.
    """
    if not username:
        return None

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": live_url,
    }
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            response = await client.get(
                "https://www.tiktok.com/api-live/user/room",
                params={
                    "aid": 1988,
                    "sourceType": 54,
                    "staleTime": 600000,
                    "uniqueId": username.lower(),
                },
                headers=headers,
            )
            response.raise_for_status()
            payload = response.json()
    except Exception:
        return None

    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        return None

    user = data.get("user") or {}
    room = data.get("liveRoom") or {}
    stats = room.get("liveRoomStats") or room.get("stats") or {}

    viewers = None
    for key in ("userCount", "user_count", "viewerCount", "viewer_count"):
        value = stats.get(key)
        try:
            if value is not None:
                viewers = max(0, int(str(value).replace(",", "")))
                break
        except (TypeError, ValueError):
            continue

    return {
        "status": user.get("status", room.get("status")),
        "viewers": viewers,
        "room_id": user.get("roomId") or room.get("streamId"),
        "user_id": user.get("id"),
        "title": room.get("title") or "",
    }


async def check_streamlink_live(channel_url: str, cookie: Optional[str] = None) -> Dict[str, Any]:
    """
    Probe liveness using the streamlink CLI. Returns live metadata when a
    playable stream resolves. When streamlink cannot reach the platform (timeout,
    rate limit, network error) the result is marked ``uncertain`` so callers do
    not mistake a failed probe for an offline stream.
    """
    if not channel_url:
        return {
            "is_live": False, "title": None, "game": None, "viewers": 0,
            "session_id": None, "uncertain": True,
        }

    conclusive_offline = False
    try:
        cmd = ["streamlink", "--json"]
        session_cookie = (cookie if cookie is not None else settings.TIKTOK_COOKIE).strip()
        if session_cookie and "tiktok.com" in channel_url:
            cmd += ["--http-header", f"Cookie={session_cookie}"]
        cmd.append(channel_url)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=15.0)
        data = {}
        if stdout:
            try:
                parsed = json.loads(stdout.decode())
                if isinstance(parsed, dict):
                    data = parsed
            except (ValueError, UnicodeDecodeError):
                data = {}
        if proc.returncode == 0 and data and not data.get("error"):
            meta = data.get("metadata", {}) or {}
            return {
                "is_live": True,
                "title": meta.get("title") or "Live Stream",
                "game": meta.get("category") or "",
                "viewers": 0,
                "session_id": str(meta.get("id") or f"sl_{int(datetime.now(timezone.utc).timestamp())}"),
                "uncertain": False,
            }
        error_text = str(data.get("error") or "").lower()
        if "no playable streams" in error_text:
            conclusive_offline = True
    except Exception:
        pass

    return {
        "is_live": False,
        "title": None,
        "game": None,
        "viewers": 0,
        "session_id": None,
        "uncertain": not conclusive_offline,
    }


twitch_adapter = TwitchAdapter()
tiktok_adapter = TikTokAdapter()


async def check_streamer_live(platform: str, channel_id: str, channel_url: str) -> Dict[str, Any]:
    platform_key = (platform or "").lower()
    if platform_key == PlatformType.TIKTOK.value:
        return await tiktok_adapter.check_live_status(channel_id or channel_url)
    if platform_key == PlatformType.TWITCH.value:
        return await twitch_adapter.check_live_status(channel_id)
    return await check_streamlink_live(channel_url)
