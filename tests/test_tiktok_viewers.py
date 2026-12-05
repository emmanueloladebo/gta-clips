import pytest
from unittest.mock import AsyncMock

from packages.shared import platforms
from packages.shared.config import settings
from workers.capture_worker import build_streamlink_args, capture_worker


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class _Client:
    def __init__(self, response):
        self.response = response
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def get(self, url, **kwargs):
        self.request = (url, kwargs)
        return self.response


def _room_payload(status=2, viewers=1234, room_id="room-1", title="Live now"):
    return {
        "statusCode": 0,
        "data": {
            "user": {"status": status, "roomId": room_id},
            "liveRoom": {
                "title": title,
                "liveRoomStats": {"userCount": viewers},
            },
        },
    }


@pytest.mark.asyncio
async def test_fetch_tiktok_room_reads_status_viewers_and_room_id(monkeypatch):
    client = _Client(_Response(_room_payload()))
    monkeypatch.setattr(platforms.httpx, "AsyncClient", lambda **_: client)

    room = await platforms._fetch_tiktok_room(
        "rynenz0",
        "https://www.tiktok.com/@rynenz0/live",
    )

    assert room["status"] == 2
    assert room["viewers"] == 1234
    assert room["room_id"] == "room-1"
    assert room["title"] == "Live now"
    assert client.request[1]["params"]["uniqueId"] == "rynenz0"


@pytest.mark.asyncio
async def test_fetch_tiktok_room_returns_none_when_unreachable(monkeypatch):
    class _BrokenClient:
        async def __aenter__(self):
            raise RuntimeError("network down")

        async def __aexit__(self, *_):
            pass

    monkeypatch.setattr(platforms.httpx, "AsyncClient", lambda **_: _BrokenClient())

    assert await platforms._fetch_tiktok_room("rynenz0", "https://www.tiktok.com/@rynenz0/live") is None


def test_tiktok_status_is_live_only_when_status_is_two():
    assert platforms._tiktok_status_is_live(2) is True
    assert platforms._tiktok_status_is_live("2") is True
    for offline in (4, 0, None, "ended", 3):
        assert platforms._tiktok_status_is_live(offline) is False


@pytest.mark.asyncio
async def test_tiktok_adapter_reports_live_from_room_api(monkeypatch):
    monkeypatch.setattr(
        platforms,
        "_fetch_tiktok_room",
        AsyncMock(return_value={"status": 2, "viewers": 87, "room_id": "room-1", "title": "Live now"}),
    )

    result = await platforms.TikTokAdapter().check_live_status("https://www.tiktok.com/@rynenz0/live")

    assert result["is_live"] is True
    assert result["viewers"] == 87
    assert result["session_id"] == "room-1"


@pytest.mark.asyncio
async def test_tiktok_adapter_reports_offline_when_status_not_two(monkeypatch):
    monkeypatch.setattr(
        platforms,
        "_fetch_tiktok_room",
        AsyncMock(return_value={"status": 4, "viewers": 0, "room_id": None, "title": ""}),
    )

    result = await platforms.TikTokAdapter().check_live_status("rynenz0")

    assert result["is_live"] is False


@pytest.mark.asyncio
async def test_tiktok_adapter_falls_back_to_streamlink_when_room_unavailable(monkeypatch):
    monkeypatch.setattr(platforms, "_fetch_tiktok_room", AsyncMock(return_value=None))
    fallback = AsyncMock(return_value={
        "is_live": True,
        "title": "From streamlink",
        "game": "",
        "viewers": 0,
        "session_id": "sl-1",
    })
    monkeypatch.setattr(platforms, "check_streamlink_live", fallback)

    result = await platforms.TikTokAdapter().check_live_status("rynenz0")

    assert result["session_id"] == "sl-1"
    fallback.assert_awaited_once()


def test_tiktok_cookie_pool_lists_configured_accounts(monkeypatch):
    monkeypatch.setattr(settings, "TIKTOK_COOKIE", "")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_1", "account-one")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_2", "account-two")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_3", "  ")

    assert settings.tiktok_cookie_pool == ["account-one", "account-two"]


def test_build_streamlink_args_adds_cookie_only_for_tiktok():
    tiktok_cmd = build_streamlink_args(
        "tiktok", "https://www.tiktok.com/@x/live", cookie="session-abc"
    )
    assert 'Cookie=session-abc' in tiktok_cmd
    assert "--stdout" in tiktok_cmd

    twitch_cmd = build_streamlink_args("twitch", "https://twitch.tv/x", cookie="session-abc")
    assert "Cookie=" not in twitch_cmd


def test_build_streamlink_args_puts_url_before_quality():
    # streamlink requires: streamlink [OPTIONS] <URL> [STREAM]. If the quality
    # token precedes the URL, streamlink treats it as the URL and fails with
    # "No plugin can handle URL", so no capture is ever produced.
    tiktok_cmd = build_streamlink_args("tiktok", "https://www.tiktok.com/@x/live", cookie="c")
    assert tiktok_cmd.index("https://www.tiktok.com/@x/live") < tiktok_cmd.index("best")

    twitch_cmd = build_streamlink_args("twitch", "https://twitch.tv/x")
    assert twitch_cmd.index("https://twitch.tv/x") < twitch_cmd.index("720p60,720p,best")


def test_cookie_pool_prefers_distinct_then_reuses(monkeypatch):
    monkeypatch.setattr(settings, "TIKTOK_COOKIE", "")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_1", "account-one")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_2", "account-two")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_3", "")

    original = dict(capture_worker.active_cookies)
    capture_worker.active_cookies.clear()
    try:
        # Twitch never needs a cookie.
        assert capture_worker._next_cookie("twitch") == ""

        first = capture_worker._next_cookie("tiktok")
        assert first == "account-one"
        capture_worker.active_cookies[1] = first

        second = capture_worker._next_cookie("tiktok")
        assert second == "account-two"
        capture_worker.active_cookies[2] = second

        # Pool exhausted: reuse the least-loaded cookie instead of blocking, so
        # extra concurrent TikTok captures are still allowed.
        third = capture_worker._next_cookie("tiktok")
        assert third == "account-one"
        capture_worker.active_cookies[3] = third

        # account-two now has fewer active captures, so it is reused next.
        assert capture_worker._next_cookie("tiktok") == "account-two"
    finally:
        capture_worker.active_cookies.clear()
        capture_worker.active_cookies.update(original)
