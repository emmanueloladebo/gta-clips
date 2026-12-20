"""
TikTok's room API intermittently returns 403. A failed fallback probe must
not be read as "stream offline", otherwise active capture sessions get killed
and restarted every few minutes.
"""
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared import platforms
from packages.shared.config import settings
from packages.shared.enums import PlatformType, SessionStatus, StreamerStatus
from packages.shared.models import Streamer, StreamSession
from workers.capture_worker import capture_worker


class _FakeProc:
    def __init__(self, stdout: str, returncode: int):
        self._stdout = stdout.encode()
        self.returncode = returncode

    async def communicate(self):
        return self._stdout, b""


@pytest.mark.asyncio
async def test_streamlink_no_streams_is_conclusive_offline(monkeypatch):
    proc = _FakeProc(json.dumps({"error": "No playable streams found on this URL"}), 1)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))

    result = await platforms.check_streamlink_live("https://www.tiktok.com/@someone/live")

    assert result["is_live"] is False
    assert result["uncertain"] is False


@pytest.mark.asyncio
async def test_streamlink_blocked_probe_is_marked_uncertain(monkeypatch):
    proc = _FakeProc(json.dumps({"error": "Unable to open URL: 403 Client Error"}), 1)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))

    result = await platforms.check_streamlink_live("https://www.tiktok.com/@someone/live")

    assert result["is_live"] is False
    assert result["uncertain"] is True


@pytest.mark.asyncio
async def test_streamlink_timeout_is_marked_uncertain(monkeypatch):
    class _HangingProc:
        returncode = None

        async def communicate(self):
            return b"", b""

    async def _raise_timeout(coro, timeout):
        coro.close()
        raise asyncio.TimeoutError()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=_HangingProc()))
    monkeypatch.setattr(platforms.asyncio, "wait_for", _raise_timeout)

    result = await platforms.check_streamlink_live("https://www.tiktok.com/@someone/live")

    assert result["is_live"] is False
    assert result["uncertain"] is True


@pytest.mark.asyncio
async def test_uncertain_probe_does_not_stop_active_capture(
    db_session: AsyncSession, mock_session_factory, monkeypatch
):
    now = datetime.now(timezone.utc)
    streamer = Streamer(
        platform=PlatformType.TIKTOK.value,
        channel_id="heemwtw",
        channel_url="https://www.tiktok.com/@heemwtw/live",
        display_name="Heem",
        is_monitored=True,
        live_status=StreamerStatus.LIVE.value,
        last_checked_at=now,
    )
    db_session.add(streamer)
    await db_session.flush()
    session = StreamSession(
        streamer_id=streamer.id,
        status=SessionStatus.ACTIVE.value,
        started_at=now,
    )
    db_session.add(session)
    await db_session.commit()

    class _RunningProc:
        def poll(self):
            return None

    capture_worker.active_processes[streamer.id] = _RunningProc()
    capture_worker.active_sessions[streamer.id] = session.id
    uncertain = {
        "is_live": False,
        "title": None,
        "game": None,
        "viewers": 0,
        "session_id": None,
        "uncertain": True,
    }
    try:
        with patch(
            "workers.capture_worker.check_streamer_live",
            new=AsyncMock(return_value=uncertain),
        ), patch(
            "workers.capture_worker.AsyncSessionLocal",
            side_effect=mock_session_factory,
        ), patch(
            "workers.capture_worker.storage_manager.get_scratch_usage",
            return_value=(0, settings.SCRATCH_LIMIT_BYTES),
        ), patch.object(
            capture_worker, "scan_completed_segments", new=AsyncMock()
        ):
            await capture_worker.check_and_capture_streamers()

        refreshed = (await db_session.execute(
            select(Streamer).where(Streamer.id == streamer.id)
        )).scalar_one()
        assert refreshed.live_status == StreamerStatus.LIVE.value
        assert streamer.id in capture_worker.active_processes

        active = (await db_session.execute(
            select(StreamSession).where(
                StreamSession.streamer_id == streamer.id,
                StreamSession.status == SessionStatus.ACTIVE.value,
            )
        )).scalars().all()
        assert len(active) == 1
    finally:
        capture_worker.active_processes.pop(streamer.id, None)
        capture_worker.active_sessions.pop(streamer.id, None)
