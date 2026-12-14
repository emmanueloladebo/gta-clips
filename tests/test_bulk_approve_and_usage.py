"""Bulk approval and per-clipper usage are scoped and permission-checked."""
from datetime import datetime, timedelta, timezone

import pytest

from packages.shared.models import Clip, CreatorPermission, Streamer, User, UserStreamerAccess
from packages.shared.enums import ApprovalStatus, PermissionStatus


def _clip(streamer_id: int, title: str, status: str = "pending_review") -> Clip:
    now = datetime.now(timezone.utc)
    return Clip(
        streamer_id=streamer_id,
        title=title,
        duration_seconds=40,
        approval_status=status,
        expires_at=now + timedelta(hours=24),
        created_at=now,
    )


async def _streamer(db_session, handle: str, granted: bool = True) -> Streamer:
    s = Streamer(
        platform="tiktok",
        channel_id=handle,
        channel_url=f"https://www.tiktok.com/@{handle}",
        display_name=handle.title(),
    )
    db_session.add(s)
    await db_session.flush()
    if granted:
        db_session.add(CreatorPermission(
            streamer_id=s.id,
            permission_status=PermissionStatus.GRANTED.value,
        ))
    return s


@pytest.mark.asyncio
async def test_bulk_approve_approves_and_reports_missing(client, db_session, auth_headers):
    s = await _streamer(db_session, "bulkapprove")
    clips = [_clip(s.id, "One"), _clip(s.id, "Two")]
    db_session.add_all(clips)
    await db_session.commit()
    ids = [c.id for c in clips]

    response = await client.post(
        "/api/clips/bulk-approve",
        json={"clip_ids": ids + [999999]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["approved_count"] == 2
    assert set(body["approved_ids"]) == set(ids)
    assert body["blocked_ids"] == []
    assert body["not_found_ids"] == [999999]

    for cid in ids:
        refreshed = await db_session.get(Clip, cid)
        assert refreshed.approval_status == ApprovalStatus.APPROVED.value


@pytest.mark.asyncio
async def test_bulk_approve_blocks_streamer_without_permission(client, db_session, auth_headers):
    allowed = await _streamer(db_session, "nopermission", granted=False)
    clip = _clip(allowed.id, "Should not approve")
    db_session.add(clip)
    await db_session.commit()

    response = await client.post(
        "/api/clips/bulk-approve",
        json={"clip_ids": [clip.id]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["approved_count"] == 0
    assert body["blocked_ids"] == [clip.id]

    refreshed = await db_session.get(Clip, clip.id)
    assert refreshed.approval_status == "pending_review"


@pytest.mark.asyncio
async def test_clipper_usage_summarises_downloads(client, db_session, auth_headers, monkeypatch, mock_session_factory):
    from packages.shared.activity import record_event, CLIP_DOWNLOADED

    # Activity writes use their own short-lived session; point it at the test DB.
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)

    user = User(username="usageclip", email="usage@example.com", hashed_password="x", is_active=True)
    db_session.add(user)
    await db_session.commit()

    for _ in range(3):
        await record_event(CLIP_DOWNLOADED, user=user, target_type="clip", target_id=1)

    response = await client.get("/api/metrics/clipper-usage?days=7", headers=auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["window_days"] == 7
    row = next(r for r in body["rows"] if r["username"] == "usageclip")
    assert row["clips_downloaded"] == 3
    assert body["total_clips_downloaded"] >= 3
    # Admins are listed after customers.
    assert body["rows"][-1]["is_admin"] is True

    # The suite shares one in-memory database, so drop the events this test
    # created; other analytics tests count today's downloads exactly.
    from sqlalchemy import delete
    from packages.shared.models import ActivityEvent
    await db_session.execute(delete(ActivityEvent).where(ActivityEvent.user_id == user.id))
    await db_session.commit()
