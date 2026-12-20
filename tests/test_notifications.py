"""
Operational alert tests: Resend transport, per-fault cooldown de-duplication,
and the capture-stall / pipeline-stall detectors.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from packages.shared import notifications
from packages.shared.config import settings
from packages.shared.enums import (
    PlatformType, SegmentStatus, SessionStatus, StreamerStatus,
)
from packages.shared.models import (
    Segment, StreamSession, Streamer, SystemConfig,
)


class _FakeResponse:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


class _FakeClient:
    def __init__(self, response, calls):
        self._response = response
        self._calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None, headers=None):
        self._calls.append({"url": url, "json": json, "headers": headers})
        return self._response


def _patch_client(monkeypatch, response, calls):
    monkeypatch.setattr(
        notifications.httpx, "AsyncClient",
        lambda *a, **k: _FakeClient(response, calls),
    )


@pytest.mark.asyncio
async def test_send_email_requires_api_key(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "me@example.com")
    calls = []
    _patch_client(monkeypatch, _FakeResponse(), calls)

    assert await notifications.send_email("s", "<p>x</p>") is False
    assert calls == []


@pytest.mark.asyncio
async def test_send_email_posts_to_resend(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test_key")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "me@example.com")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "Alerts <alerts@example.com>")
    calls = []
    _patch_client(monkeypatch, _FakeResponse(200), calls)

    ok = await notifications.send_email("Subject", "<p>hi</p>")

    assert ok is True
    assert calls[0]["url"] == notifications.RESEND_ENDPOINT
    assert calls[0]["json"]["to"] == ["me@example.com"]
    assert calls[0]["json"]["subject"] == "Subject"
    assert calls[0]["json"]["from"] == "Alerts <alerts@example.com>"
    assert calls[0]["headers"]["Authorization"] == "Bearer re_test_key"


@pytest.mark.asyncio
async def test_send_email_reports_failure_on_non_2xx(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test_key")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "me@example.com")
    _patch_client(monkeypatch, _FakeResponse(422, "bad"), [])

    assert await notifications.send_email("s", "<p>x</p>") is False


@pytest.mark.asyncio
async def test_notify_dedupes_within_cooldown(db_session, monkeypatch):
    monkeypatch.setattr(settings, "ALERTS_ENABLED", True)
    monkeypatch.setattr(settings, "ALERT_COOLDOWN_MINUTES", 60)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(notifications, "send_email", send)

    first = await notifications.notify(db_session, "unit_test:fault", "s", "<p>b</p>")
    second = await notifications.notify(db_session, "unit_test:fault", "s", "<p>b</p>")

    assert first is True
    assert second is False
    assert send.await_count == 1
    stored = (await db_session.execute(
        select(SystemConfig).where(SystemConfig.key == "alert_last_sent:unit_test:fault")
    )).scalar_one_or_none()
    assert stored is not None


@pytest.mark.asyncio
async def test_capture_stall_alert_fires_for_live_streamer(db_session, monkeypatch):
    monkeypatch.setattr(settings, "ALERTS_ENABLED", True)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(notifications, "send_email", send)

    streamer = Streamer(
        platform=PlatformType.TIKTOK.value,
        channel_id="rynenz0",
        channel_url="https://www.tiktok.com/@rynenz0/live",
        display_name="Rynenz0",
        is_monitored=True,
        live_status=StreamerStatus.LIVE.value,
    )
    db_session.add(streamer)
    await db_session.flush()
    db_session.add(StreamSession(
        streamer_id=streamer.id,
        status=SessionStatus.ACTIVE.value,
        started_at=datetime.now(timezone.utc) - timedelta(minutes=40),
    ))
    await db_session.commit()

    fired = await notifications.evaluate_alerts(db_session)

    assert any("Capture stalled" in s and "Rynenz0" in s for s in fired)
    assert send.await_count >= 1


@pytest.mark.asyncio
async def test_no_alert_when_streamer_recently_active(db_session, monkeypatch):
    monkeypatch.setattr(settings, "ALERTS_ENABLED", True)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(notifications, "send_email", send)

    streamer = Streamer(
        platform=PlatformType.TWITCH.value,
        channel_id="enzo",
        channel_url="https://twitch.tv/enzo",
        display_name="Enzo",
        is_monitored=True,
        live_status=StreamerStatus.LIVE.value,
    )
    db_session.add(streamer)
    await db_session.flush()
    session = StreamSession(
        streamer_id=streamer.id,
        status=SessionStatus.ACTIVE.value,
        started_at=datetime.now(timezone.utc) - timedelta(hours=2),
    )
    db_session.add(session)
    await db_session.flush()
    db_session.add(Segment(
        session_id=session.id, sequence_num=1, file_path="/tmp/seg_1.ts",
        status=SegmentStatus.RECORDED.value,
        created_at=datetime.now(timezone.utc) - timedelta(minutes=2),
    ))
    await db_session.commit()

    fired = await notifications.evaluate_alerts(db_session)

    assert all("Enzo" not in s for s in fired)


@pytest.mark.asyncio
async def test_no_capture_stall_alert_for_fresh_session(db_session, monkeypatch):
    """A new capture session restarts the clock; the old stream's gap is not a stall."""
    monkeypatch.setattr(settings, "ALERTS_ENABLED", True)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(notifications, "send_email", send)

    now = datetime.now(timezone.utc)
    streamer = Streamer(
        platform=PlatformType.TIKTOK.value,
        channel_id="jaysongsicon55",
        channel_url="https://www.tiktok.com/@jaysongsicon55/live",
        display_name="Jay",
        is_monitored=True,
        live_status=StreamerStatus.LIVE.value,
        last_checked_at=now,
    )
    db_session.add(streamer)
    await db_session.flush()

    old_session = StreamSession(
        streamer_id=streamer.id,
        status=SessionStatus.ENDED.value,
        started_at=now - timedelta(hours=10),
        ended_at=now - timedelta(hours=9),
    )
    db_session.add(old_session)
    await db_session.flush()
    db_session.add(Segment(
        session_id=old_session.id, sequence_num=1, file_path="/tmp/old_seg.ts",
        status=SegmentStatus.SCORED.value,
        created_at=now - timedelta(hours=9),
    ))
    db_session.add(StreamSession(
        streamer_id=streamer.id,
        status=SessionStatus.ACTIVE.value,
        started_at=now - timedelta(minutes=3),
    ))
    await db_session.commit()

    fired = await notifications.evaluate_alerts(db_session)

    assert all("Jay" not in s for s in fired)


@pytest.mark.asyncio
async def test_pipeline_stall_alert_fires_for_stuck_segment(db_session, monkeypatch):
    monkeypatch.setattr(settings, "ALERTS_ENABLED", True)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(notifications, "send_email", send)

    streamer = Streamer(
        platform=PlatformType.TWITCH.value,
        channel_id="ngozi",
        channel_url="https://twitch.tv/ngozi",
        display_name="Ngozi",
        is_monitored=True,
        live_status=StreamerStatus.OFFLINE.value,
    )
    db_session.add(streamer)
    await db_session.flush()
    session = StreamSession(streamer_id=streamer.id, status=SessionStatus.ENDED.value)
    db_session.add(session)
    await db_session.flush()
    db_session.add(Segment(
        session_id=session.id, sequence_num=1, file_path="/tmp/stuck.ts",
        status=SegmentStatus.RECORDED.value,
        created_at=datetime.now(timezone.utc) - timedelta(minutes=90),
    ))
    await db_session.commit()

    fired = await notifications.evaluate_alerts(db_session)

    assert any("pipeline stalled" in s.lower() for s in fired)
    assert send.await_count >= 1


@pytest.mark.asyncio
async def test_provider_backoff_stops_repeat_calls(monkeypatch):
    """A quota/outage rejection must not be retried every worker cycle."""
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test_key")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "me@example.com")
    monkeypatch.setattr(notifications, "_PROVIDER_COOLDOWN_UNTIL", 0.0)
    calls = []
    _patch_client(monkeypatch, _FakeResponse(429, "quota"), calls)

    assert await notifications.send_email("s", "<p>x</p>") is False
    assert len(calls) == 1

    # Second attempt inside the backoff window never reaches the provider.
    assert await notifications.send_email("s", "<p>x</p>") is False
    assert len(calls) == 1

    monkeypatch.setattr(notifications, "_PROVIDER_COOLDOWN_UNTIL", 0.0)


def test_render_email_supports_dark_mode_and_title():
    html = notifications.render_email("Hello", "Body", [("A", "B")])
    assert "prefers-color-scheme: dark" in html
    assert "Hello" in html
    assert "A" in html and "B" in html
