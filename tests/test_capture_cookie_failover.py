"""A stale TikTok cookie must not crash-loop every capture on the worker."""
from datetime import datetime, timedelta, timezone
import shlex
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.enums import SessionStatus, StreamerStatus
from packages.shared.models import Streamer, StreamSession
from workers.capture_worker import build_streamlink_args, capture_worker


class _DeadProc:
    def poll(self):
        return 1


def _reset_cookie_state():
    capture_worker.active_processes.clear()
    capture_worker.active_sessions.clear()
    capture_worker.active_cookies.clear()
    capture_worker.active_capture_meta.clear()
    capture_worker.cookie_failures.clear()


def test_quarantined_cookie_is_skipped_then_falls_back_to_no_cookie(monkeypatch):
    monkeypatch.setattr(settings, "TIKTOK_COOKIE", "")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_1", "stale-one")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_2", "stale-two")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_3", "")
    _reset_cookie_state()
    try:
        capture_worker._quarantine_cookie("stale-one")
        assert capture_worker._next_cookie("tiktok") == "stale-two"

        capture_worker._quarantine_cookie("stale-two")
        # Every cookie is benched: run unauthenticated instead of blocking or
        # repeatedly reusing a cookie TikTok rejects.
        assert capture_worker._next_cookie("tiktok") == ""
    finally:
        _reset_cookie_state()


@pytest.mark.asyncio
async def test_instant_capture_failure_benches_cookie_and_retries_unauthenticated(
    db_session: AsyncSession,
    mock_session_factory,
    monkeypatch,
):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(settings, "TIKTOK_COOKIE", "")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_1", "stale-cookie")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_2", "")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_3", "")
    _reset_cookie_state()

    # Other tests share this in-memory database; keep their streamers out of
    # this poll so only the streamer under test is captured.
    previously_monitored = (await db_session.execute(
        select(Streamer).where(Streamer.is_monitored == True)
    )).scalars().all()
    previous_ids = {s.id for s in previously_monitored}
    for other in previously_monitored:
        other.is_monitored = False
    await db_session.commit()

    streamer = Streamer(
        platform="tiktok",
        channel_id="cookie_failover_test",
        channel_url="https://www.tiktok.com/@cookie_failover_test/live",
        display_name="Cookie Failover",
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

    capture_worker.active_processes[streamer.id] = _DeadProc()
    capture_worker.active_sessions[streamer.id] = session.id
    capture_worker.active_cookies[streamer.id] = "stale-cookie"
    capture_worker.active_capture_meta[streamer.id] = {
        "session_id": session.id,
        "cookie": "stale-cookie",
        # Detection can lag the actual process exit by minutes.
        "started_at": now - timedelta(minutes=3),
        "start_number": 0,
    }

    live = {
        "is_live": True,
        "title": "Live",
        "game": "",
        "viewers": 100,
        "session_id": "room-1",
        "uncertain": False,
    }
    start_mock = AsyncMock(return_value=session)
    try:
        with patch(
            "workers.capture_worker.check_streamer_live",
            new=AsyncMock(return_value=live),
        ), patch(
            "workers.capture_worker.AsyncSessionLocal",
            side_effect=mock_session_factory,
        ), patch(
            "workers.capture_worker.storage_manager.get_scratch_usage",
            return_value=(0, settings.SCRATCH_LIMIT_BYTES),
        ), patch.object(
            capture_worker, "scan_completed_segments", new=AsyncMock()
        ), patch.object(
            capture_worker, "start_capture_session", new=start_mock
        ):
            await capture_worker.check_and_capture_streamers()

        assert "stale-cookie" in capture_worker.cookie_failures
        start_mock.assert_awaited_once()
        assert start_mock.await_args.kwargs["cookie"] == ""
    finally:
        streamer.is_monitored = False
        streamer.live_status = StreamerStatus.OFFLINE.value
        session.status = SessionStatus.ENDED.value
        for other in (await db_session.execute(
            select(Streamer).where(Streamer.id.in_(previous_ids))
        )).scalars().all():
            other.is_monitored = True
        await db_session.commit()
        _reset_cookie_state()


def test_capture_error_tail_redacts_cookies(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "TIKTOK_COOKIE", "")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_1", "super-secret-cookie")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_2", "")
    monkeypatch.setattr(settings, "TIKTOK_COOKIE_3", "")
    old_scratch = capture_worker.scratch_dir
    capture_worker.scratch_dir = tmp_path
    try:
        log_path = capture_worker._capture_log_path(999)
        log_path.write_text(
            "error: Unable to open URL with Cookie=super-secret-cookie (403 Forbidden)\n"
            "Error opening input file pipe:0.\n"
            "Error opening input files: Invalid data found when processing input\n",
            encoding="utf-8",
        )
        tail = capture_worker._capture_error_tail(999)
        assert "super-secret-cookie" not in tail
        assert "REDACTED" in tail
        assert "403 Forbidden" in tail
        assert "Invalid data" not in tail
    finally:
        capture_worker.scratch_dir = old_scratch


def test_streamlink_command_preserves_quoted_cookie_for_shell():
    # Real browser cookie headers can contain double quotes. The pipeline runs
    # through a shell, which strips unescaped quotes and breaks the header.
    cookie = 'sessionid="abc;def"; ttwid="xyz"'
    command = build_streamlink_args(
        "tiktok", "https://www.tiktok.com/@x/live", cookie=cookie
    )
    args = shlex.split(command)
    assert f"Cookie={cookie}" in args
    assert "https://www.tiktok.com/@x/live" in args
