"""Manual clipping from a segment: window validation, layout, and persistence."""
from datetime import datetime, timedelta, timezone

import pytest

from packages.shared.models import Clip, CreatorPermission, Segment, StreamSession, Streamer
from packages.shared.enums import ApprovalStatus, PermissionStatus


async def _seed_segment(db_session, temp_scratch, duration=300.0):
    streamer = Streamer(
        platform="tiktok",
        channel_id="manualclip",
        channel_url="https://www.tiktok.com/@manualclip",
        display_name="Manual Clipper",
        clip_layout="square",
    )
    db_session.add(streamer)
    await db_session.flush()

    session = StreamSession(streamer_id=streamer.id, status="active")
    db_session.add(session)
    await db_session.flush()

    media = temp_scratch / "sess_1_seg_000.ts"
    media.write_bytes(b"\x00" * (60 * 1024))

    seg = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path=str(media),
        duration_seconds=duration,
        status="recorded",
        disk_bytes=media.stat().st_size,
    )
    db_session.add(seg)
    db_session.add(CreatorPermission(
        streamer_id=streamer.id,
        permission_status=PermissionStatus.GRANTED.value,
    ))
    await db_session.commit()
    return streamer, seg


def test_manual_clip_shape():
    """A manual clip is a normal pending clip with no candidate behind it."""
    now = datetime.now(timezone.utc)
    clip = Clip(
        candidate_id=None,
        streamer_id=1,
        title="A manual moment",
        duration_seconds=42.0,
        approval_status=ApprovalStatus.PENDING_REVIEW.value,
        expires_at=now + timedelta(hours=24),
    )
    assert clip.candidate_id is None
    assert clip.approval_status == "pending_review"


@pytest.mark.asyncio
async def test_manual_clip_rejects_too_short_window(client, db_session, auth_headers, temp_scratch):
    _streamer, seg = await _seed_segment(db_session, temp_scratch)

    response = await client.post(
        f"/api/segments/{seg.id}/manual-clip",
        json={"start_sec": 10.0, "end_sec": 20.0},
        headers=auth_headers,
    )
    assert response.status_code == 400
    assert "seconds" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_manual_clip_rejects_reversed_window(client, db_session, auth_headers, temp_scratch):
    _streamer, seg = await _seed_segment(db_session, temp_scratch)

    response = await client.post(
        f"/api/segments/{seg.id}/manual-clip",
        json={"start_sec": 120.0, "end_sec": 60.0},
        headers=auth_headers,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_manual_clip_rejects_over_limit(client, db_session, auth_headers, temp_scratch):
    _streamer, seg = await _seed_segment(db_session, temp_scratch, duration=400.0)

    response = await client.post(
        f"/api/segments/{seg.id}/manual-clip",
        json={"start_sec": 0.0, "end_sec": 200.0},
        headers=auth_headers,
    )
    assert response.status_code == 400
    assert "capped" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_manual_clip_missing_segment(client, auth_headers):
    response = await client.post(
        "/api/segments/99999/manual-clip",
        json={"start_sec": 0.0, "end_sec": 45.0},
        headers=auth_headers,
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_manual_clip_returns_clip_when_render_succeeds(
    client, db_session, auth_headers, temp_scratch, monkeypatch,
):
    streamer, seg = await _seed_segment(db_session, temp_scratch)
    now = datetime.now(timezone.utc)

    async def fake_create_manual_clip(self, segment_id, start_sec, end_sec, headline="", layout=None, created_by=None):
        clip = Clip(
            candidate_id=None,
            streamer_id=streamer.id,
            title=headline or "Manual clip",
            duration_seconds=round(end_sec - start_sec, 2),
            clip_layout=layout or "square",
            approval_status=ApprovalStatus.PENDING_REVIEW.value,
            expires_at=now + timedelta(hours=24),
        )
        db_session.add(clip)
        await db_session.commit()
        await db_session.refresh(clip)
        return clip

    monkeypatch.setattr(
        "workers.render_worker.FFmpegRenderWorker.create_manual_clip",
        fake_create_manual_clip,
    )

    response = await client.post(
        f"/api/segments/{seg.id}/manual-clip",
        json={"start_sec": 30.0, "end_sec": 80.0, "headline": "She did not see that coming", "layout": "letterbox_blur"},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["title"] == "She did not see that coming"
    assert body["streamer_id"] == streamer.id
    assert body["clip_layout"] == "letterbox_blur"
    assert body["candidate_id"] is None
