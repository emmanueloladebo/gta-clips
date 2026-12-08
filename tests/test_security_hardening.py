"""
Tests for the security hardening pass:

- Media endpoints require authentication (signed media cookie).
- Login sets that cookie, and it authorizes stream/download requests.
- Tokens minted before a revocation (token_generation bump) are rejected.
- Login attempts from one IP are rate limited.
"""
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.auth import create_access_token, get_password_hash
from apps.api.main import app
from packages.shared.database import get_db
from packages.shared.enums import ApprovalStatus
from packages.shared.models import Clip, Streamer, User


async def _make_user(
    db: AsyncSession, username: str, password: str = "password123", is_admin: bool = False
) -> User:
    user = User(
        username=username,
        email=f"{username}@example.com",
        hashed_password=get_password_hash(password),
        is_active=True,
        is_admin=is_admin,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _make_clip(db: AsyncSession, tmp_path) -> Clip:
    clip_file = tmp_path / "clip.mp4"
    clip_file.write_bytes(b"\x00" * 128)

    streamer = Streamer(
        platform="twitch",
        channel_id="security-test",
        channel_url="https://twitch.tv/security-test",
        display_name="Security Streamer",
    )
    db.add(streamer)
    await db.commit()
    await db.refresh(streamer)

    now = datetime.now(timezone.utc)
    clip = Clip(
        streamer_id=streamer.id,
        title="Security Test Clip",
        portrait_video_path=str(clip_file),
        duration_seconds=30.0,
        approval_status=ApprovalStatus.PENDING_REVIEW.value,
        created_at=now,
        expires_at=now + timedelta(hours=24),
    )
    db.add(clip)
    await db.commit()
    await db.refresh(clip)
    return clip


@pytest.mark.asyncio
async def test_media_endpoints_require_auth_unless_cookie_present(
    db_session: AsyncSession, tmp_path, mock_session_factory, monkeypatch
):
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)
    user = await _make_user(db_session, "mediatester", is_admin=True)
    clip = await _make_clip(db_session, tmp_path)

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)

        # Anonymous request is rejected.
        async with AsyncClient(transport=transport, base_url="http://test") as anon:
            res = await anon.get(f"/api/clips/{clip.id}/stream")
            assert res.status_code == 401

        # Logging in hands the browser a signed media cookie.
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            login = await client.post(
                "/api/auth/login",
                data={"username": "mediatester", "password": "password123"},
                headers={"X-Forwarded-For": "10.0.0.1"},
            )
            assert login.status_code == 200
            assert "clip_session" in client.cookies

            stream = await client.get(f"/api/clips/{clip.id}/stream")
            assert stream.status_code == 200

            download = await client.get(f"/api/clips/{clip.id}/download")
            assert download.status_code == 200
            assert "attachment" in download.headers.get("content-disposition", "").lower()

            # A password reset / deactivation bumps the generation and kills
            # the existing media cookie immediately.
            user.token_generation = 1
            await db_session.commit()
            after_revoke = await client.get(f"/api/clips/{clip.id}/stream")
            assert after_revoke.status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_token_generation_bump_revokes_existing_token(
    db_session: AsyncSession, mock_session_factory, monkeypatch
):
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)
    user = await _make_user(db_session, "revokeme")
    token = create_access_token({"sub": user.username, "gen": 0})
    headers = {"Authorization": f"Bearer {token}"}

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            ok = await client.get("/api/auth/me", headers=headers)
            assert ok.status_code == 200

            # Admin revokes access: all previously issued tokens die immediately.
            user.token_generation = 1
            await db_session.commit()

            dead = await client.get("/api/auth/me", headers=headers)
            assert dead.status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_login_rate_limit_blocks_sixth_attempt(
    db_session: AsyncSession, mock_session_factory, monkeypatch
):
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)
    await _make_user(db_session, "ratelimited")

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = {"X-Forwarded-For": "203.0.113.55"}
            for _ in range(5):
                res = await client.post(
                    "/api/auth/login",
                    data={"username": "ratelimited", "password": "wrong-password"},
                    headers=headers,
                )
                assert res.status_code == 401

            blocked = await client.post(
                "/api/auth/login",
                data={"username": "ratelimited", "password": "wrong-password"},
                headers=headers,
            )
            assert blocked.status_code == 429
            assert "Retry-After" in blocked.headers
    finally:
        app.dependency_overrides.clear()
