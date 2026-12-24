"""
Tests for clipper access grants, trial expiry, and the activity log.

These cover the parts that can go wrong silently: an expired trial that keeps
working, an admin list that shows stale numbers, and the cost report leaking to
a clipper account.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from packages.shared.models import AccessGrant, ActivityEvent, User
from packages.shared.activity import grant_is_expired, serialize_grant
from workers.access_worker import expire_due_grants


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #

def test_missing_grant_never_expires():
    assert grant_is_expired(None) is False


def test_future_and_past_grants():
    future = AccessGrant(access_type="trial", expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    past = AccessGrant(access_type="trial", expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    assert grant_is_expired(future) is False
    assert grant_is_expired(past) is True


def test_naive_timestamps_are_treated_as_utc():
    naive_past = AccessGrant(
        access_type="trial",
        expires_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2),
    )
    assert grant_is_expired(naive_past) is True


def test_serialize_grant_for_legacy_account_without_a_row():
    payload = serialize_grant(None)
    assert payload["access_type"] == "standard"
    assert payload["access_expires_at"] is None
    assert payload["access_expired"] is False


def test_serialize_grant_reports_remaining_seconds():
    grant = AccessGrant(
        access_type="trial",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        note="demo",
    )
    payload = serialize_grant(grant)
    assert payload["access_type"] == "trial"
    assert 7_000 < payload["access_seconds_remaining"] <= 7_200
    assert payload["access_expired"] is False
    assert payload["access_note"] == "demo"


# --------------------------------------------------------------------------- #
# End to end through the API
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_admin_creates_trial_clipper_and_sees_login_activity(
    client, auth_headers, mock_session_factory, monkeypatch
):
    # Route activity writes into the test database instead of the real one.
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)

    created = await client.post(
        "/api/auth/users",
        headers=auth_headers,
        json={
            "username": "trialclipper",
            "email": "trialclipper@example.com",
            "password": "secret123",
            "streamer_ids": [],
            "access_type": "trial",
            "trial_hours": 24,
            "note": "first look",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["access_type"] == "trial"
    assert 86_000 < body["access_seconds_remaining"] <= 86_400
    assert body["access_note"] == "first look"

    login = await client.post(
        "/api/auth/login",
        data={"username": "trialclipper", "password": "secret123"},
    )
    assert login.status_code == 200, login.text
    clipper_token = login.json()["access_token"]

    listing = await client.get("/api/auth/users", headers=auth_headers)
    assert listing.status_code == 200
    users = {u["username"]: u for u in listing.json()}
    row = users["trialclipper"]
    assert row["access_type"] == "trial"
    assert row["last_login_at"] is not None
    assert row["login_count"] >= 1

    # The activity trail is readable and says what happened.
    trail = await client.get(
        f"/api/auth/users/{row['id']}/activity", headers=auth_headers
    )
    assert trail.status_code == 200
    actions = [e["action"] for e in trail.json()]
    assert "auth.login_success" in actions

    # Cost data is operator-only.
    cost = await client.get(
        "/api/metrics/cost",
        headers={"Authorization": f"Bearer {clipper_token}"},
    )
    assert cost.status_code == 403


@pytest.mark.asyncio
async def test_expired_trial_is_billing_only(client, db_session, auth_headers, mock_session_factory, monkeypatch):
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)

    created = await client.post(
        "/api/auth/users",
        headers=auth_headers,
        json={
            "username": "expiredclipper",
            "email": "expired@example.com",
            "password": "secret123",
            "streamer_ids": [],
            "access_type": "trial",
            "trial_hours": 1,
        },
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    # Move the window into the past, as time would.
    grant = (
        await db_session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().first()
    grant.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    # Expired clippers can still sign in and see billing, but working routes
    # (streamers, clips) stay locked.
    login = await client.post(
        "/api/auth/login",
        data={"username": "expiredclipper", "password": "secret123"},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    me = await client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["access_expired"] is True

    billing_resp = await client.get("/api/billing/subscription", headers=headers)
    assert billing_resp.status_code == 200
    assert billing_resp.json()["access_expired"] is True

    locked = await client.get("/api/streamers", headers=headers)
    assert locked.status_code == 403
    assert "trial has ended" in locked.json()["detail"]

    # The sweep records the expiry once but leaves the account able to sign in
    # and pay.
    expired = await expire_due_grants(db_session)
    assert any(row["username"] == "expiredclipper" for row in expired)

    user = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    assert user.is_active is True

    events = (
        await db_session.execute(
            select(ActivityEvent).where(ActivityEvent.action == "auth.trial_expired")
        )
    ).scalars().all()
    assert events, "the sweep should leave an audit trail"


@pytest.mark.asyncio
async def test_sweep_is_idempotent(client, db_session, auth_headers, mock_session_factory, monkeypatch):
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)

    created = await client.post(
        "/api/auth/users",
        headers=auth_headers,
        json={
            "username": "sweeponce",
            "email": "sweeponce@example.com",
            "password": "secret123",
            "streamer_ids": [],
            "access_type": "trial",
            "trial_hours": 1,
        },
    )
    user_id = created.json()["id"]

    grant = (
        await db_session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().first()
    grant.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    first = await expire_due_grants(db_session)
    second = await expire_due_grants(db_session)
    assert first
    assert second == []  # nothing left to do


@pytest.mark.asyncio
async def test_clipper_is_refused_operator_endpoints(
    client, auth_headers, mock_session_factory, monkeypatch
):
    """Every operator endpoint must refuse a clipper token, not just hide in the UI."""
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)

    created = await client.post(
        "/api/auth/users",
        headers=auth_headers,
        json={
            "username": "boundarycheck",
            "email": "boundary@example.com",
            "password": "secret123",
            "streamer_ids": [],
            "access_type": "standard",
        },
    )
    assert created.status_code == 201, created.text

    login = await client.post(
        "/api/auth/login",
        data={"username": "boundarycheck", "password": "secret123"},
    )
    clipper = {"Authorization": f"Bearer {login.json()['access_token']}"}

    for path in ("/api/storage/usage", "/api/audit", "/api/permissions", "/api/health/blockers"):
        resp = await client.get(path, headers=clipper)
        assert resp.status_code == 403, f"{path} returned {resp.status_code}"

    cleanup = await client.post("/api/storage/cleanup", headers=clipper)
    assert cleanup.status_code == 403

    # The liveness probe stays public but does not name the mocked integrations.
    public_health = await client.get("/api/health")
    assert public_health.status_code == 200
    assert public_health.json()["blockers"] == []
    admin_health = await client.get("/api/health", headers=auth_headers)
    assert admin_health.status_code == 200
