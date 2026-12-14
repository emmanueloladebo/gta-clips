"""
Role-based email notification tests (admin + clipper live & 60-min clip digests).
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.models import (
    AccessGrant,
    Clip,
    Streamer,
    User,
    UserStreamerAccess,
)
from packages.shared import notifications
from packages.shared.notifications import (
    _check_clip_digests,
    _flush_live_digest,
    _recipients_for_streamer,
    notify_streamer_live,
    render_digest_email,
    render_studio_email,
)


def test_render_studio_email_includes_branding_and_highlights():
    html = render_studio_email(
        badge="LIVE NOW",
        title="Enzo is live",
        intro="Enzo just went live on TikTok and live moments have started capturing.",
        details=[("Streamer", "Enzo"), ("Platform", "Tiktok")],
        highlights=["Enzo tells Mmeso the full story 😂"],
    )
    assert "LIVE NOW" in html
    assert "Enzo is live" in html
    assert "Recent Headlines" in html
    assert "#ff4d2e" in html


@pytest.mark.asyncio
async def test_recipients_filter_by_role_access_and_expiry(db_session: AsyncSession):
    now = datetime.now(timezone.utc)
    s1 = Streamer(
        platform="tiktok",
        channel_id="enzo1",
        channel_url="https://tiktok.com/@enzo1",
        display_name="Enzo",
        is_monitored=True,
    )
    s2 = Streamer(
        platform="tiktok",
        channel_id="quam1",
        channel_url="https://tiktok.com/@quam1",
        display_name="Quam",
        is_monitored=True,
    )
    admin = User(username="admin", email="admin@example.com", hashed_password="x", is_admin=True, is_active=True)
    clipper_ok = User(username="clip1", email="clip1@example.com", hashed_password="x", is_admin=False, is_active=True)
    clipper_other = User(username="clip2", email="clip2@example.com", hashed_password="x", is_admin=False, is_active=True)
    clipper_expired = User(username="clip3", email="clip3@example.com", hashed_password="x", is_admin=False, is_active=True)
    db_session.add_all([s1, s2, admin, clipper_ok, clipper_other, clipper_expired])
    await db_session.flush()

    db_session.add_all([
        UserStreamerAccess(user_id=clipper_ok.id, streamer_id=s1.id),
        UserStreamerAccess(user_id=clipper_other.id, streamer_id=s2.id),
        UserStreamerAccess(user_id=clipper_expired.id, streamer_id=s1.id),
        AccessGrant(user_id=clipper_ok.id, access_type="standard", expires_at=None),
        AccessGrant(user_id=clipper_expired.id, access_type="trial", expires_at=now - timedelta(hours=1)),
    ])
    await db_session.commit()

    recs = await _recipients_for_streamer(db_session, s1.id)
    emails = {email for _k, email in recs}
    assert "admin@example.com" in emails
    assert "clip1@example.com" in emails
    assert "clip2@example.com" not in emails
    assert "clip3@example.com" not in emails


@pytest.mark.asyncio
async def test_live_and_clip_digests_are_one_email_per_recipient(db_session: AsyncSession, monkeypatch):
    """Two streamers must never mean two separate emails for the same person."""
    s1 = Streamer(
        platform="tiktok", channel_id="mmeso07",
        channel_url="https://tiktok.com/@mmeso07", display_name="Mmeso",
        is_monitored=True, live_status="live",
    )
    s2 = Streamer(
        platform="tiktok", channel_id="zeez01",
        channel_url="https://tiktok.com/@zeez01", display_name="Zeez",
        is_monitored=True, live_status="live",
    )
    db_session.add_all([s1, s2])
    await db_session.flush()

    recipient = {
        "key": "u_test",
        "email": "clip@example.com",
        "is_admin": False,
        "streamer_ids": {s1.id, s2.id},
    }
    monkeypatch.setattr(
        notifications, "_recipient_directory",
        AsyncMock(return_value=[recipient]),
    )

    with patch("packages.shared.notifications.settings.RESEND_API_KEY", "re_test_key"), \
         patch("packages.shared.notifications.settings.ALERT_EMAIL_TO", ""), \
         patch("packages.shared.notifications.send_email", new_callable=AsyncMock, return_value=True) as mock_send:

        # Both lives are queued, not emailed one by one.
        assert await notify_streamer_live(db_session, s1) == 0
        assert await notify_streamer_live(db_session, s2) == 0
        await db_session.commit()

        live_fired = await _flush_live_digest(db_session)
        assert len(live_fired) == 1
        assert mock_send.await_count == 1
        live_subject, live_html = mock_send.call_args.args[:2]
        assert "2 streamers are live now" in live_subject
        assert "Mmeso" in live_html and "Zeez" in live_html

        # No pending rows left, so a second flush sends nothing.
        assert await _flush_live_digest(db_session) == []
        assert mock_send.await_count == 1

        # Clips from both streamers arrive as ONE combined digest.
        exp = datetime.now(timezone.utc) + timedelta(days=7)
        db_session.add_all([
            Clip(streamer_id=s1.id, title="Mmeso story one", expires_at=exp),
            Clip(streamer_id=s1.id, title="Mmeso story two", expires_at=exp),
            Clip(streamer_id=s2.id, title="Zeez reacts", expires_at=exp),
        ])
        await db_session.commit()

        fired = await _check_clip_digests(db_session)
        assert len(fired) == 1
        assert mock_send.await_count == 2
        subject, html = mock_send.call_args.args[:2]
        assert "3 new clips from 2 streamers" in subject
        assert "Mmeso" in html and "Zeez" in html
        assert "Mmeso story one" in html and "Zeez reacts" in html

        # Cooldown: the same recipient is not emailed again immediately.
        assert await _check_clip_digests(db_session) == []
        assert mock_send.await_count == 2


@pytest.mark.asyncio
async def test_live_pending_survives_a_failed_send(db_session: AsyncSession, monkeypatch):
    s = Streamer(
        platform="tiktok", channel_id="failcase",
        channel_url="https://tiktok.com/@failcase", display_name="Failcase",
        is_monitored=True, live_status="live",
    )
    db_session.add(s)
    await db_session.flush()
    recipient = {"key": "u_fail", "email": "fail@example.com", "is_admin": False,
                 "streamer_ids": {s.id}}
    monkeypatch.setattr(notifications, "_recipient_directory", AsyncMock(return_value=[recipient]))

    with patch("packages.shared.notifications.settings.RESEND_API_KEY", "re_test_key"), \
         patch("packages.shared.notifications.settings.ALERT_EMAIL_TO", ""), \
         patch("packages.shared.notifications.send_email", new_callable=AsyncMock, return_value=False):
        await notify_streamer_live(db_session, s)
        await db_session.commit()
        assert await _flush_live_digest(db_session) == []

    pending = (await db_session.execute(
        select(notifications.SystemConfig).where(
            notifications.SystemConfig.key == f"live_pending:{s.id}"
        )
    )).scalar_one_or_none()
    assert pending is not None, "a failed send must not drop the live notice"

    with patch("packages.shared.notifications.settings.RESEND_API_KEY", "re_test_key"), \
         patch("packages.shared.notifications.settings.ALERT_EMAIL_TO", ""), \
         patch("packages.shared.notifications.send_email", new_callable=AsyncMock, return_value=True) as ok:
        fired = await _flush_live_digest(db_session)
        assert len(fired) == 1
        assert ok.await_count == 1

    pending = (await db_session.execute(
        select(notifications.SystemConfig).where(
            notifications.SystemConfig.key == f"live_pending:{s.id}"
        )
    )).scalar_one_or_none()
    assert pending is None


def test_digest_email_collapses_groups_and_escapes_names():
    html = render_digest_email(
        "2 new clips ready",
        "Everything new since your last digest.",
        [
            {"name": "Mmeso", "platform": "tiktok", "live": True, "count": 2,
             "headlines": ["One & only", "Second"]},
            {"name": "Zeez", "platform": "tiktok", "live": False, "count": 1,
             "headlines": ["Third"]},
        ],
    )
    assert "Mmeso" in html and "Zeez" in html
    assert "LIVE NOW" in html
    assert "One &amp; only" in html
    assert html.count("<div style=\"margin:0 0 10px;padding:13px 15px") == 2
