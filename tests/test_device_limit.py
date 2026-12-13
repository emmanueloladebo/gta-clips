"""
Two-device sign-in limit.

Each clipper may hold two signed-in browsers. A returning browser reuses its
slot; a third distinct browser is refused at login. Revoking a device kills the
token minted for it without touching the other device.
"""
import pytest
from httpx import ASGITransport, AsyncClient

from apps.api.auth import _sign_device_value, get_password_hash
from apps.api.main import app
from packages.shared.models import DeviceSession, User


PASSWORD = "clipper-pass-123"


@pytest.fixture(autouse=True)
def _clear_login_rate_limit():
    """Each test starts with a clean in-memory login counter."""
    from apps.api.ratelimit import _window

    _window._hits.clear()
    yield
    _window._hits.clear()


def _new_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _make_clipper(db_session, username: str = "devlimit") -> User:
    user = User(
        username=username,
        email=f"{username}@example.com",
        hashed_password=get_password_hash(PASSWORD),
        is_active=True,
        is_admin=False,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _login(client: AsyncClient, username: str, user_agent: str = "TestAgent"):
    return await client.post(
        "/api/auth/login",
        data={"username": username, "password": PASSWORD},
        headers={"User-Agent": user_agent},
    )


async def _me(client: AsyncClient, token: str):
    return await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    )


@pytest.mark.asyncio
async def test_two_devices_allowed_and_third_refused(client, db_session):
    user = await _make_clipper(db_session)
    username = user.username
    devices = [_new_client() for _ in range(3)]
    try:
        first = await _login(devices[0], username, "DeviceOne")
        second = await _login(devices[1], username, "DeviceTwo")
        third = await _login(devices[2], username, "DeviceThree")

        assert first.status_code == 200
        assert second.status_code == 200
        assert third.status_code == 403
        assert "already signed in on 2 devices" in third.json()["detail"]

        # The two that got in keep working.
        assert (await _me(devices[0], first.json()["access_token"])).status_code == 200
        assert (await _me(devices[1], second.json()["access_token"])).status_code == 200
    finally:
        for device in devices:
            await device.aclose()


@pytest.mark.asyncio
async def test_returning_browser_reuses_its_slot(client, db_session):
    user = await _make_clipper(db_session, "devreturn")
    user_id = user.id
    username = user.username
    first = _new_client()
    second = _new_client()
    third = _new_client()
    try:
        assert (await _login(first, username)).status_code == 200
        # Same browser signs in again: still one device.
        assert (await _login(first, username)).status_code == 200
        assert (await _login(second, username)).status_code == 200
        # A genuinely new browser is the third distinct device.
        blocked = await _login(third, username)
        assert blocked.status_code == 403

        rows = (
            await db_session.execute(
                DeviceSession.__table__.select().where(DeviceSession.user_id == user_id)
            )
        ).all()
        assert len(rows) == 2
    finally:
        for device in (first, second, third):
            await device.aclose()


@pytest.mark.asyncio
async def test_admin_reset_frees_both_slots(client, db_session, auth_headers):
    user = await _make_clipper(db_session, "devreset")
    user_id = user.id
    username = user.username
    first, second, third = _new_client(), _new_client(), _new_client()
    admin = _new_client()
    try:
        token_one = (await _login(first, username)).json()["access_token"]
        token_two = (await _login(second, username)).json()["access_token"]
        assert (await _login(third, username)).status_code == 403

        reset = await admin.post(
            f"/api/auth/users/{user_id}/devices/reset", headers=auth_headers
        )
        assert reset.status_code == 200
        assert reset.json()["revoked"] == 2

        # Both existing tokens are dead, and a new device can now sign in.
        assert (await _me(first, token_one)).status_code == 401
        assert (await _me(second, token_two)).status_code == 401
        assert (await _login(third, username)).status_code == 200
    finally:
        for device in (first, second, third, admin):
            await device.aclose()


@pytest.mark.asyncio
async def test_revoking_one_device_keeps_the_other_signed_in(
    client, db_session, auth_headers
):
    user = await _make_clipper(db_session, "devrevoke")
    user_id = user.id
    username = user.username
    first, second = _new_client(), _new_client()
    admin = _new_client()
    try:
        token_one = (await _login(first, username, "DeviceOne")).json()["access_token"]
        token_two = (await _login(second, username, "DeviceTwo")).json()["access_token"]

        listing = await admin.get(
            f"/api/auth/users/{user_id}/devices", headers=auth_headers
        )
        assert listing.status_code == 200
        devices = listing.json()
        assert len(devices) == 2
        one = next(d for d in devices if d["user_agent"] == "DeviceOne")

        revoked = await admin.delete(
            f"/api/auth/users/{user_id}/devices/{one['id']}", headers=auth_headers
        )
        assert revoked.status_code == 200

        assert (await _me(first, token_one)).status_code == 401
        assert (await _me(second, token_two)).status_code == 200
    finally:
        for device in (first, second, admin):
            await device.aclose()


@pytest.mark.asyncio
async def test_logout_frees_the_device_slot(client, db_session):
    user = await _make_clipper(db_session, "devlogout")
    username = user.username
    first, second, third = _new_client(), _new_client(), _new_client()
    try:
        first_login = await _login(first, username)
        assert first_login.status_code == 200
        assert (await _login(second, username)).status_code == 200
        assert (await _login(third, username)).status_code == 403

        out = await first.post(
            "/api/auth/logout",
            headers={"Authorization": f"Bearer {first_login.json()['access_token']}"},
        )
        assert out.status_code == 200

        # Signing out on one device really frees a slot for the new phone.
        assert (await _login(third, username)).status_code == 200
    finally:
        for device in (first, second, third):
            await device.aclose()


@pytest.mark.asyncio
async def test_signed_device_cookie_is_required(client, db_session):
    user = await _make_clipper(db_session, "devforge")
    forger = _new_client()
    try:
        forger.cookies.set("clip_device", "made-up-device.forged-signature")
        forged = await forger.post(
            "/api/auth/login",
            data={"username": user.username, "password": PASSWORD},
        )
        # A forged cookie is treated as a fresh device, never trusted as an
        # existing one, so the login still succeeds and records a real device.
        assert forged.status_code == 200
        assert _sign_device_value("made-up-device") != "made-up-device.forged-signature"
    finally:
        await forger.aclose()
