import json
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient

from packages.shared import platforms
from packages.shared.enums import PlatformType
from workers.capture_worker import build_streamlink_args, capture_worker


class _Response:
    def __init__(self, text: str, status_code: int = 200):
        self.text = text
        self.status_code = status_code


class _Client:
    def __init__(self, response: _Response):
        self.response = response
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def get(self, url, **kwargs):
        self.request = (url, kwargs)
        return self.response


def _player_html(player: dict) -> str:
    return (
        "<html><script>var ytInitialPlayerResponse = "
        + json.dumps(player)
        + ";var meta = {};</script></html>"
    )


def test_platform_type_includes_youtube():
    assert PlatformType.YOUTUBE.value == "youtube"


def test_normalize_youtube_channel_variants():
    assert platforms.normalize_youtube_channel("@enzo") == (
        "enzo",
        "https://www.youtube.com/@enzo/live",
    )
    assert platforms.normalize_youtube_channel("https://www.youtube.com/@enzo/live") == (
        "enzo",
        "https://www.youtube.com/@enzo/live",
    )
    assert platforms.normalize_youtube_channel(
        "https://www.youtube.com/channel/UC1234567890123456789012"
    ) == (
        "UC1234567890123456789012",
        "https://www.youtube.com/channel/UC1234567890123456789012/live",
    )
    assert platforms.normalize_youtube_channel("youtube.com/@enzo/streams") == (
        "enzo",
        "https://www.youtube.com/@enzo/live",
    )
    assert platforms.normalize_youtube_channel(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    ) == (
        "dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    )


def test_parse_youtube_live_html_reads_live_metadata():
    html = _player_html(
        {
            "playabilityStatus": {"status": "OK"},
            "videoDetails": {
                "videoId": "abc12345678",
                "title": "Late night live",
                "viewCount": "1234",
                "isLive": True,
            },
        }
    )
    result = platforms.parse_youtube_live_html(html)
    assert result["is_live"] is True
    assert result["title"] == "Late night live"
    assert result["viewers"] == 1234
    assert result["session_id"] == "abc12345678"
    assert result["uncertain"] is False


def test_parse_youtube_live_html_detects_offline_explicitly():
    html = _player_html(
        {
            "playabilityStatus": {
                "status": "ERROR",
                "reason": "This channel is not currently live",
            }
        }
    )
    result = platforms.parse_youtube_live_html(html)
    assert result["is_live"] is False
    assert result["uncertain"] is False


def test_parse_youtube_live_html_returns_none_when_inconclusive():
    assert platforms.parse_youtube_live_html("<html>consent wall</html>") is None


def test_parse_youtube_live_html_marks_bot_check_uncertain():
    html = _player_html(
        {
            "playabilityStatus": {
                "status": "LOGIN_REQUIRED",
                "reason": "Sign in to confirm you're not a bot",
            }
        }
    )
    result = platforms.parse_youtube_live_html(html)
    assert result["is_live"] is False
    assert result["uncertain"] is True


@pytest.mark.asyncio
async def test_youtube_adapter_uses_page_metadata(monkeypatch):
    probe = AsyncMock(
        return_value={
            "is_live": True,
            "title": "Live on YouTube",
            "game": "",
            "viewers": 42,
            "session_id": "vid12345678",
            "uncertain": False,
        }
    )
    monkeypatch.setattr(platforms, "_fetch_youtube_live_metadata", probe)

    result = await platforms.YouTubeAdapter().check_live_status("https://www.youtube.com/@enzo")

    assert result["is_live"] is True
    assert result["viewers"] == 42
    probe.assert_awaited_once_with("https://www.youtube.com/@enzo/live")


@pytest.mark.asyncio
async def test_youtube_adapter_falls_back_to_streamlink(monkeypatch):
    monkeypatch.setattr(platforms, "_fetch_youtube_live_metadata", AsyncMock(return_value=None))
    fallback = AsyncMock(
        return_value={
            "is_live": True,
            "title": "From streamlink",
            "game": "",
            "viewers": 0,
            "session_id": "sl-1",
            "uncertain": False,
        }
    )
    monkeypatch.setattr(platforms, "check_streamlink_live", fallback)

    result = await platforms.YouTubeAdapter().check_live_status("enzo")

    assert result["session_id"] == "sl-1"
    fallback.assert_awaited_once_with("https://www.youtube.com/@enzo/live")


@pytest.mark.asyncio
async def test_youtube_adapter_falls_back_when_page_is_bot_checked(monkeypatch):
    monkeypatch.setattr(
        platforms,
        "_fetch_youtube_live_metadata",
        AsyncMock(
            return_value={
                "is_live": False,
                "title": None,
                "game": None,
                "viewers": 0,
                "session_id": None,
                "uncertain": True,
            }
        ),
    )
    fallback = AsyncMock(
        return_value={
            "is_live": True,
            "title": "Streamlink works",
            "game": "",
            "viewers": 0,
            "session_id": "sl-2",
            "uncertain": False,
        }
    )
    monkeypatch.setattr(platforms, "check_streamlink_live", fallback)

    result = await platforms.YouTubeAdapter().check_live_status("enzo")

    assert result["is_live"] is True
    assert result["session_id"] == "sl-2"


@pytest.mark.asyncio
async def test_youtube_adapter_stays_uncertain_when_both_probes_are_blocked(monkeypatch):
    monkeypatch.setattr(
        platforms,
        "_fetch_youtube_live_metadata",
        AsyncMock(
            return_value={
                "is_live": False,
                "title": None,
                "game": None,
                "viewers": 0,
                "session_id": None,
                "uncertain": True,
            }
        ),
    )
    monkeypatch.setattr(
        platforms,
        "check_streamlink_live",
        AsyncMock(
            return_value={
                "is_live": False,
                "title": None,
                "game": None,
                "viewers": 0,
                "session_id": None,
                "uncertain": False,
            }
        ),
    )

    result = await platforms.YouTubeAdapter().check_live_status("enzo")

    assert result["is_live"] is False
    assert result["uncertain"] is True


@pytest.mark.asyncio
async def test_check_streamer_live_routes_youtube(monkeypatch):
    adapter = AsyncMock(return_value={"is_live": False, "title": None, "game": None, "viewers": 0, "session_id": None})
    monkeypatch.setattr(platforms.youtube_adapter, "check_live_status", adapter)

    await platforms.check_streamer_live(
        "youtube",
        "enzo",
        "https://www.youtube.com/@enzo/live",
    )

    adapter.assert_awaited_once_with("https://www.youtube.com/@enzo/live")


def test_build_streamlink_args_supports_youtube_without_cookie(monkeypatch):
    from packages.shared.config import settings

    monkeypatch.setattr(settings, "YOUTUBE_COOKIE", "")
    cmd = build_streamlink_args(
        "youtube",
        "https://www.youtube.com/@enzo/live",
        cookie="",
    )
    assert "--stdout" in cmd
    assert "Cookie=" not in cmd
    assert cmd.index("https://www.youtube.com/@enzo/live") < cmd.index("720p60,720p,best")


def test_build_streamlink_args_adds_cookie_for_youtube():
    cmd = build_streamlink_args(
        "youtube",
        "https://www.youtube.com/@enzo/live",
        cookie="yt-cookie",
    )
    assert "Cookie=yt-cookie" in cmd
    assert "--plugin-dirs" in cmd
    assert cmd.index("--http-header") < cmd.index("https://www.youtube.com/@enzo/live")


def test_youtube_cookie_used_by_capture_worker(monkeypatch):
    from packages.shared.config import settings

    monkeypatch.setattr(settings, "YOUTUBE_COOKIE", "yt-session-cookie")
    assert capture_worker._next_cookie("youtube") == "yt-session-cookie"
    command = build_streamlink_args("youtube", "https://www.youtube.com/@enzo/live")
    assert "Cookie=yt-session-cookie" in command


def test_youtube_uses_ten_minute_segments():
    assert capture_worker.segment_duration_for_platform(PlatformType.YOUTUBE.value) == 600


@pytest.mark.asyncio
async def test_create_youtube_streamer_normalizes_channel_and_layout(
    client: AsyncClient,
    auth_headers: dict,
):
    response = await client.post(
        "/api/streamers",
        headers=auth_headers,
        json={
            "platform": "youtube",
            "channel_id": "@yt_test_channel",
            "channel_url": "https://www.youtube.com/@yt_test_channel",
            "display_name": "YT Test Channel",
            "is_monitored": True,
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["platform"] == "youtube"
    assert data["channel_id"] == "yt_test_channel"
    assert data["channel_url"] == "https://www.youtube.com/@yt_test_channel/live"
    assert data["clip_layout"] == "switch_default"
