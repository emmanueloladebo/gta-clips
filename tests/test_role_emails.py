"""
Role-based email notification tests (admin + clipper live & 60-min clip digests).
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.models import (
    AccessGrant,
    Clip,
    Streamer,
    User,
    UserStreamerAccess,
)
from packages.shared.notifications import (
    _check_clip_digests,
    _recipients_for_streamer,
    notify_streamer_live,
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
async def test_notify_streamer_live_and_clip_digest_respect_cooldown(db_session: AsyncSession):
    s = Streamer(
        platform="tiktok",
        channel_id="mmeso07",
        channel_url="https://tiktok.com/@mmeso07",
        display_name="Mmeso",
        is_monitored=True,
    )
    admin = User(username="admin2", email="admin2@example.com", hashed_password="x", is_admin=True, is_active=True)
    db_session.add_all([s, admin])
    await db_session.flush()

    exp = datetime.now(timezone.utc) + timedelta(days=7)
    db_session.add_all([
        Clip(streamer_id=s.id, title="Mmeso story part 1 😂", expires_at=exp),
        Clip(streamer_id=s.id, title="Mmeso story part 2 😭", expires_at=exp),
    ])
    await db_session.commit()

    with patch("packages.shared.notifications.settings.RESEND_API_KEY", "re_test_key"), \
         patch("packages.shared.notifications.settings.ALERT_EMAIL_TO", ""), \
         patch("packages.shared.notifications.send_email", new_callable=AsyncMock, return_value=True) as mock_send:
        sent_live = await notify_streamer_live(db_session, s)
        assert sent_live >= 1
        # Second call within cooldown should not resend.
        assert await notify_streamer_live(db_session, s) == 0

        fired = await _check_clip_digests(db_session)
        assert len(fired) == sent_live
        assert "2 new clips" in fired[0]
        # Second digest call within 60m cooldown should not resend.
        assert await _check_clip_digests(db_session) == []
        assert mock_send.await_count == sent_live * 2
