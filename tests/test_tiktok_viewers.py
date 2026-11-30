import pytest
from unittest.mock import AsyncMock

from packages.shared import platforms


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


@pytest.mark.asyncio
async def test_fetch_tiktok_viewer_count_reads_live_room_stats(monkeypatch):
    client = _Client(_Response({
        "statusCode": 0,
        "data": {"liveRoom": {"liveRoomStats": {"userCount": 1234}}},
    }))
    monkeypatch.setattr(platforms.httpx, "AsyncClient", lambda **_: client)

    count = await platforms._fetch_tiktok_viewer_count(
        "rynenz0",
        "https://www.tiktok.com/@rynenz0/live",
    )

    assert count == 1234
    assert client.request[1]["params"]["uniqueId"] == "rynenz0"


@pytest.mark.asyncio
async def test_fetch_tiktok_viewer_count_returns_none_when_stats_missing(monkeypatch):
    client = _Client(_Response({"statusCode": 0, "data": {"liveRoom": {}}}))
    monkeypatch.setattr(platforms.httpx, "AsyncClient", lambda **_: client)

    count = await platforms._fetch_tiktok_viewer_count(
        "rynenz0",
        "https://www.tiktok.com/@rynenz0/live",
    )

    assert count is None


@pytest.mark.asyncio
async def test_tiktok_adapter_merges_viewer_count_into_live_probe(monkeypatch):
    monkeypatch.setattr(
        platforms,
        "check_streamlink_live",
        AsyncMock(return_value={
            "is_live": True,
            "title": "Live now",
            "game": "",
            "viewers": 0,
            "session_id": "room-1",
        }),
    )
    monkeypatch.setattr(
        platforms,
        "_fetch_tiktok_viewer_count",
        AsyncMock(return_value=87),
    )

    result = await platforms.TikTokAdapter().check_live_status(
        "https://www.tiktok.com/@rynenz0/live",
    )

    assert result["is_live"] is True
    assert result["viewers"] == 87
    assert result["session_id"] == "room-1"
