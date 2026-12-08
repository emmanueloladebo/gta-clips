"""
Tests for per-streamer scoped clipper access and clip download endpoint.
"""
import pytest
from datetime import datetime, timezone, timedelta
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.main import app
from apps.api.auth import get_password_hash, create_access_token
from packages.shared.database import get_db
from packages.shared.models import User, Streamer, Clip, UserStreamerAccess
from packages.shared.enums import PlatformType, StreamerStatus, ApprovalStatus


@pytest.mark.asyncio
async def test_clipper_sees_only_assigned_streamer_and_can_download(db_session: AsyncSession, tmp_path):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        admin = User(
            username="admin_test",
            email="admin_test@example.com",
            hashed_password=get_password_hash("secret123"),
            is_active=True,
            is_admin=True,
        )
        s1 = Streamer(
            platform=PlatformType.TIKTOK.value,
            channel_id="streamer_one",
            channel_url="https://www.tiktok.com/@streamer_one/live",
            display_name="Streamer One",
            is_monitored=True,
            live_status=StreamerStatus.OFFLINE.value,
        )
        s2 = Streamer(
            platform=PlatformType.TIKTOK.value,
            channel_id="streamer_two",
            channel_url="https://www.tiktok.com/@streamer_two/live",
            display_name="Streamer Two",
            is_monitored=True,
            live_status=StreamerStatus.OFFLINE.value,
        )
        db_session.add_all([admin, s1, s2])
        await db_session.flush()

        clip_file = tmp_path / "clip1.mp4"
        clip_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 1024)

        now = datetime.now(timezone.utc)
        c1 = Clip(
            streamer_id=s1.id,
            title="Streamer One Funny Moment",
            portrait_video_path=str(clip_file),
            duration_seconds=35.0,
            approval_status=ApprovalStatus.PENDING_REVIEW.value,
            created_at=now,
            expires_at=now + timedelta(hours=24),
        )
        c2 = Clip(
            streamer_id=s2.id,
            title="Streamer Two Secret Moment",
            portrait_video_path=str(clip_file),
            duration_seconds=40.0,
            approval_status=ApprovalStatus.PENDING_REVIEW.value,
            created_at=now,
            expires_at=now + timedelta(hours=24),
        )
        db_session.add_all([c1, c2])
        await db_session.commit()

        admin_token = create_access_token({"sub": admin.username})
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Admin creates a clipper scoped only to Streamer One
            res = await client.post(
                "/api/auth/users",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={
                    "username": "clipper_one",
                    "email": "clipper1@example.com",
                    "password": "password123",
                    "streamer_ids": [s1.id],
                },
            )
            assert res.status_code == 201
            assert res.json()["streamer_ids"] == [s1.id]

            clipper_token = create_access_token({"sub": "clipper_one"})
            headers = {"Authorization": f"Bearer {clipper_token}"}

            # Clipper only sees Streamer One
            s_res = await client.get("/api/streamers", headers=headers)
            assert s_res.status_code == 200
            assert [s["id"] for s in s_res.json()] == [s1.id]

            # Clipper only sees Streamer One's clip
            c_res = await client.get("/api/clips", headers=headers)
            assert c_res.status_code == 200
            assert [c["id"] for c in c_res.json()] == [c1.id]

            # Clipper cannot access Streamer Two's clip
            forbidden = await client.get(f"/api/clips/{c2.id}", headers=headers)
            assert forbidden.status_code == 403

            # Clipper can download Streamer One's clip via Bearer header
            dl = await client.get(f"/api/clips/{c1.id}/download", headers=headers)
            assert dl.status_code == 200
            assert "attachment" in dl.headers.get("content-disposition", "").lower()
            assert ".mp4" in dl.headers.get("content-disposition", "").lower()

            # A raw ?token= query no longer authenticates downloads
            dl_query = await client.get(f"/api/clips/{c1.id}/download?token={clipper_token}")
            assert dl_query.status_code == 401

            # Media endpoints reject unauthenticated requests
            anon = await client.get(f"/api/clips/{c1.id}/stream")
            assert anon.status_code == 401

            # Bulk re-render enforces max 10 clips
            too_many = await client.post(
                "/api/clips/bulk-re-render",
                headers=headers,
                json={"clip_ids": list(range(1, 12)), "layout": "follow_speaker"},
            )
            assert too_many.status_code == 422

            # Bulk re-render blocks unassigned streamer's clip
            forbidden_bulk = await client.post(
                "/api/clips/bulk-re-render",
                headers=headers,
                json={"clip_ids": [c2.id], "layout": "follow_speaker"},
            )
            assert forbidden_bulk.status_code == 403
    finally:
        app.dependency_overrides.clear()
