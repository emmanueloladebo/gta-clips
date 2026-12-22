"""Expired clips stay in the database for history but are hidden and return 410."""
from datetime import datetime, timedelta, timezone

import pytest

from packages.shared.models import Clip, Streamer


async def _noop_record_event(*args, **kwargs):
    return None


def _make_clip(streamer_id: int, title: str, *, expired: bool, path=None, thumb=None) -> Clip:
    now = datetime.now(timezone.utc)
    expires = now - timedelta(minutes=5) if expired else now + timedelta(hours=24)
    return Clip(
        streamer_id=streamer_id,
        title=title,
        portrait_video_path=str(path) if path else None,
        thumbnail_path=str(thumb) if thumb else None,
        r2_key="clips/old-deleted-object.mp4",
        r2_thumbnail_key="thumbnails/old-deleted-object.jpg",
        duration_seconds=30.0,
        file_size_bytes=1024,
        approval_status="pending_review",
        created_at=now - timedelta(hours=25) if expired else now,
        expires_at=expires,
    )


@pytest.mark.asyncio
async def test_expired_clips_are_hidden_and_return_gone(
    client,
    db_session,
    auth_headers,
    temp_scratch,
    monkeypatch,
):
    monkeypatch.setattr("apps.api.routes.clips.record_event", _noop_record_event)

    streamer = Streamer(
        platform="twitch",
        channel_id="expiry-test",
        channel_url="https://twitch.tv/expiry-test",
        display_name="Expiry Test",
    )
    db_session.add(streamer)
    await db_session.flush()

    expired_video = temp_scratch / "expired.mp4"
    expired_video.write_bytes(b"\x00" * 2048)
    expired_thumb = temp_scratch / "expired.jpg"
    expired_thumb.write_bytes(b"\xff\xd8\xff\xd9")
    active_thumb = temp_scratch / "active.jpg"
    active_thumb.write_bytes(b"\xff\xd8\xff\xd9")

    expired = _make_clip(
        streamer.id,
        "Expired Clip",
        expired=True,
        path=expired_video,
        thumb=expired_thumb,
    )
    active = _make_clip(
        streamer.id,
        "Active Clip",
        expired=False,
        thumb=active_thumb,
    )
    db_session.add_all([expired, active])
    await db_session.commit()

    # The review queue only lists clips whose 24h media window is still open.
    listing = await client.get("/api/clips", headers=auth_headers)
    assert listing.status_code == 200
    listed_ids = {clip["id"] for clip in listing.json()}
    assert active.id in listed_ids
    assert expired.id not in listed_ids

    # Direct links or stale tabs get a clear expired response, not a dead R2
    # redirect or a missing-file error.
    for path in (
        f"/api/clips/{expired.id}",
        f"/api/clips/{expired.id}/download",
        f"/api/clips/{expired.id}/stream",
        f"/api/clips/{expired.id}/preview",
        f"/api/clips/{expired.id}/thumbnail?w=180",
        f"/api/clips/{expired.id}/posting-prompt",
        f"/api/clips/{expired.id}/layout-preview/square/frame",
        f"/api/clips/{expired.id}/layout-preview/square/clip",
    ):
        response = await client.get(path, headers=auth_headers)
        assert response.status_code == 410, f"{path}: {response.status_code} {response.text}"
        assert "expired" in response.json()["detail"].lower()

    expired_download = await client.get(
        f"/api/clips/{expired.id}/download", headers=auth_headers
    )
    assert "expired" in expired_download.json()["detail"].lower()

    # Bulk download reports the expired selection instead of silently writing
    # an incomplete ZIP.
    bulk = await client.get(
        f"/api/clips/bulk/download?ids={active.id},{expired.id}",
        headers=auth_headers,
    )
    assert bulk.status_code == 410
    assert "expired" in bulk.json()["detail"].lower()

    # Expired clips cannot be approved.
    approve = await client.post(
        "/api/clips/bulk-approve",
        headers=auth_headers,
        json={"clip_ids": [expired.id]},
    )
    assert approve.status_code == 200
    assert approve.json()["approved_count"] == 0
    assert expired.id in approve.json()["not_found_ids"]

    # The active clip and its thumbnail still work normally.
    active_detail = await client.get(f"/api/clips/{active.id}", headers=auth_headers)
    assert active_detail.status_code == 200
    active_thumb_resp = await client.get(
        f"/api/clips/{active.id}/thumbnail?w=180", headers=auth_headers
    )
    assert active_thumb_resp.status_code == 200


@pytest.mark.asyncio
async def test_metrics_ready_count_ignores_expired_clips(
    client,
    db_session,
    auth_headers,
):
    streamer = Streamer(
        platform="twitch",
        channel_id="metrics-expiry-test",
        channel_url="https://twitch.tv/metrics-expiry-test",
        display_name="Metrics Expiry Test",
    )
    db_session.add(streamer)
    await db_session.flush()

    expired = _make_clip(streamer.id, "Metrics Expired", expired=True)
    db_session.add(expired)
    await db_session.commit()

    before = await client.get("/api/metrics/summary", headers=auth_headers)
    assert before.status_code == 200
    ready_before = before.json()["total_clips_ready"]

    active = _make_clip(streamer.id, "Metrics Active", expired=False)
    db_session.add(active)
    await db_session.commit()

    after = await client.get("/api/metrics/summary", headers=auth_headers)
    assert after.status_code == 200
    assert after.json()["total_clips_ready"] == ready_before + 1
