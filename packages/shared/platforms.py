"""
Streamer Platform Adapters for TikTok, Twitch and YouTube.
Live status is resolved via official/public metadata where available and
Streamlink as a universal capture-capability probe.
"""
import asyncio
import json
import re
from pathlib import Path
from typing import Optional, Dict, Any
from datetime import datetime, timezone
import httpx
import streamlink
from packages.shared.config import settings
from packages.shared.enums import StreamerStatus, PlatformType

# Sideloaded Streamlink YouTube override: resolves live HLS from the page
# (which works with cookies from cloud IPs) before falling back to the
# bundled InnerTube-based plugin.
_STREAMLINK_PLUGIN_DIR = Path(__file__).resolve().parents[2] / "workers" / "streamlink_plugins"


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


def normalize_youtube_channel(value: str) -> tuple[str, str]:
    """
    Extract a bare channel identifier and canonical live URL from a YouTube
    handle (@name), channel ID (UC...), channel URL, live URL, or video URL.

    Streamlink's YouTube plugin resolves both /@handle/live and
    /channel/UC.../live, so channel-based inputs are normalized to those.
    """
    raw = (value or "").strip()
    if not raw:
        return "", ""

    if not re.match(r"^https?://", raw, flags=re.IGNORECASE):
        if "youtube.com/" in raw.lower() or "youtu.be/" in raw.lower():
            raw = "https://" + raw.lstrip("/")

    if re.match(r"^https?://", raw, flags=re.IGNORECASE):
        match = re.search(r"youtube\.com/channel/(UC[\w-]+)", raw, flags=re.IGNORECASE)
        if match:
            channel_id = match.group(1)
            return channel_id, f"https://www.youtube.com/channel/{channel_id}/live"

        match = re.search(r"youtube\.com/(@[^/?#]+)", raw, flags=re.IGNORECASE)
        if match:
            handle = match.group(1)
            return handle.lstrip("@"), f"https://www.youtube.com/{handle}/live"

        match = re.search(r"youtube\.com/(c|user)/([^/?#]+)", raw, flags=re.IGNORECASE)
        if match:
            kind = match.group(1).lower()
            name = match.group(2)
            return name, f"https://www.youtube.com/{kind}/{name}/live"

        match = re.search(
            r"(?:youtube\.com/(?:live/|watch\?(?:.*&)?v=)|youtu\.be/)([\w-]{11})",
            raw,
            flags=re.IGNORECASE,
        )
        if match:
            video_id = match.group(1)
            return video_id, f"https://www.youtube.com/watch?v={video_id}"

        clean = raw.split("?", 1)[0].rstrip("/")
        return clean.rsplit("/", 1)[-1], raw

    handle = raw.lstrip("@").strip()
    if handle.upper().startswith("UC") and len(handle) >= 20:
        return handle, f"https://www.youtube.com/channel/{handle}/live"
    return handle, f"https://www.youtube.com/@{handle}/live"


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


def _extract_youtube_player_response(html: str) -> Optional[Dict[str, Any]]:
    """Read the ytInitialPlayerResponse JSON object from a YouTube page."""
    if not html:
        return None
    match = re.search(r"ytInitialPlayerResponse[\"']?\s*\]?\s*=\s*(\{)", html)
    if not match:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html[match.start(1):])
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _youtube_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        simple = value.get("simpleText")
        if isinstance(simple, str):
            return simple
        runs = value.get("runs")
        if isinstance(runs, list):
            return "".join(
                str(run.get("text") or "") for run in runs if isinstance(run, dict)
            )
    return ""


def parse_youtube_live_html(html: str) -> Optional[Dict[str, Any]]:
    """
    Interpret YouTube's initial player response.

    Returns a live/offline result when the page is conclusive, or None when
    the page could not be parsed (consent wall, bot check) so the caller can
    fall back to Streamlink.
    """
    data = _extract_youtube_player_response(html)
    if not data:
        return None

    playability = data.get("playabilityStatus")
    if not isinstance(playability, dict):
        return None
    status = str(playability.get("status") or "").upper()
    reason = str(playability.get("reason") or "").lower()

    microformat = (data.get("microformat") or {}).get("playerMicroformatRenderer") or {}
    live_details = microformat.get("liveBroadcastDetails") or {}
    is_live_now = live_details.get("isLiveNow")
    details = data.get("videoDetails") or {}

    is_live = bool(details.get("isLive")) or is_live_now is True
    if is_live and status in ("", "OK"):
        viewers = 0
        try:
            viewers = max(0, int(str(details.get("viewCount") or "0").replace(",", "")))
        except (TypeError, ValueError):
            viewers = 0
        video_id = str(details.get("videoId") or "")
        title = (
            str(details.get("title") or "")
            or _youtube_text(microformat.get("title"))
            or "Live Stream"
        )
        return {
            "is_live": True,
            "title": title,
            "game": "",
            "viewers": viewers,
            "session_id": video_id or None,
            "uncertain": False,
        }

    offline_markers = (
        "not currently live",
        "not live",
        "live event will begin",
        "live event has ended",
        "has ended",
        "offline",
        "video unavailable",
        "video is not available",
        "private video",
    )
    if (
        is_live_now is False
        or status == "LIVE_STREAM_OFFLINE"
        or (status == "ERROR" and any(marker in reason for marker in offline_markers))
    ):
        return {
            "is_live": False,
            "title": None,
            "game": None,
            "viewers": 0,
            "session_id": None,
            "uncertain": False,
        }

    # Cloud IPs can trigger YouTube's sign-in/bot check. Report this as
    # uncertain rather than offline so a live capture is never cancelled
    # because the probe was blocked.
    if status == "LOGIN_REQUIRED" or "not a bot" in reason:
        return {
            "is_live": False,
            "title": None,
            "game": None,
            "viewers": 0,
            "session_id": None,
            "uncertain": True,
        }
    return None


async def _fetch_youtube_live_metadata(url: str) -> Optional[Dict[str, Any]]:
    """Fetch YouTube's public live page and parse the player response."""
    if not url:
        return None
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
    youtube_cookie = (settings.YOUTUBE_COOKIE or "").strip()
    if youtube_cookie:
        headers["Cookie"] = youtube_cookie
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            response = await client.get(url, headers=headers)
            if response.status_code != 200:
                return None
            return parse_youtube_live_html(response.text)
    except Exception:
        return None


class YouTubeAdapter:
    """YouTube live adapter backed by public page metadata, with Streamlink fallback."""

    async def check_live_status(self, channel_id_or_url: str) -> Dict[str, Any]:
        _, url = normalize_youtube_channel(channel_id_or_url)
        if not url:
            return {
                "is_live": False, "title": None, "game": None, "viewers": 0,
                "session_id": None, "uncertain": True,
            }
        info = await _fetch_youtube_live_metadata(url)
        if info is not None and not info.get("uncertain"):
            return info
        fallback = await check_streamlink_live(url)
        if fallback.get("is_live"):
            return fallback
        if info is not None and info.get("uncertain"):
            # The page was bot-checked, so an offline Streamlink answer is not
            # trustworthy either; keep the probe inconclusive.
            return info
        return fallback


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
        url_lower = channel_url.lower()
        if (
            ("youtube.com" in url_lower or "youtu.be" in url_lower)
            and _STREAMLINK_PLUGIN_DIR.is_dir()
        ):
            cmd += ["--plugin-dirs", str(_STREAMLINK_PLUGIN_DIR)]
        if cookie is None:
            if "tiktok.com" in url_lower:
                session_cookie = settings.TIKTOK_COOKIE
            elif "youtube.com" in url_lower or "youtu.be" in url_lower:
                session_cookie = settings.YOUTUBE_COOKIE
            else:
                session_cookie = ""
        else:
            session_cookie = cookie
        session_cookie = (session_cookie or "").strip()
        if session_cookie and (
            "tiktok.com" in url_lower
            or "youtube.com" in url_lower
            or "youtu.be" in url_lower
        ):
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
        offline_hints = (
            "no playable streams",
            "not currently live",
            "not live",
            "live event will begin",
            "live event has ended",
            "has ended",
            "offline",
            "video unavailable",
            "video is not available",
        )
        if any(hint in error_text for hint in offline_hints):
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
youtube_adapter = YouTubeAdapter()


async def check_streamer_live(platform: str, channel_id: str, channel_url: str) -> Dict[str, Any]:
    platform_key = (platform or "").lower()
    if platform_key == PlatformType.TIKTOK.value:
        return await tiktok_adapter.check_live_status(channel_id or channel_url)
    if platform_key == PlatformType.TWITCH.value:
        return await twitch_adapter.check_live_status(channel_id)
    if platform_key == PlatformType.YOUTUBE.value:
        return await youtube_adapter.check_live_status(channel_url or channel_id)
    return await check_streamlink_live(channel_url)
