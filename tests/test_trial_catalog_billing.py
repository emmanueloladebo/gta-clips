"""Self-serve trial, admin streamer catalogue, replacement quota, manual plans."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from packages.shared import billing, billing_service
from packages.shared.models import (
    AccessGrant,
    BillingAudit,
    Streamer,
    StreamerChange,
    StreamerEntitlement,
    StreamerRequest,
    Subscription,
    Transaction,
    User,
)


@pytest.fixture(autouse=True)
def _quiet_activity(mock_session_factory, monkeypatch):
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)


async def _register(client, username: str):
    client_ip = f"10.9.{sum(map(ord, username)) % 250}.7"
    resp = await client.post(
        "/api/auth/register",
        headers={"X-Real-IP": client_ip},
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": "SecurePassword123!",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    login = await client.post(
        "/api/auth/login",
        headers={"X-Real-IP": client_ip},
        data={"username": username, "password": "SecurePassword123!"},
    )
    assert login.status_code == 200, login.text
    return body, {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.mark.asyncio
async def test_self_registration_grants_24_hour_trial(client, db_session):
    body, headers = await _register(client, "trialstarter")
    assert body["access_type"] == "trial"
    assert 86_000 < body["access_seconds_remaining"] <= 86_400
    assert body["streamer_ids"] == []

    grant = (
        await db_session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == body["id"], AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().first()
    assert grant is not None and grant.access_type == "trial"
    assert grant.expires_at is not None

    assert await billing.allowance_for_user(db_session, body["id"]) == 1
    breakdown = await billing.allowance_breakdown(db_session, body["id"])
    assert breakdown["trial"] == 1

    # Trial account reaches the catalogue and working routes.
    catalog = await client.get("/api/streamers/catalog", headers=headers)
    assert catalog.status_code == 200


@pytest.mark.asyncio
async def test_catalog_lists_admin_streamers_grouped_by_creator(client, db_session):
    tiktok = Streamer(
        platform="tiktok", channel_id="catalog_tt", channel_url="https://tiktok.com/@cat",
        display_name="Catalog Creator",
    )
    twitch = Streamer(
        platform="twitch", channel_id="catalog_tw", channel_url="https://twitch.tv/cat",
        display_name="Catalog Creator",
    )
    other = Streamer(
        platform="tiktok", channel_id="unrelated_other", channel_url="https://tiktok.com/@other",
        display_name="Other Creator",
    )
    db_session.add_all([tiktok, twitch, other])
    await db_session.commit()

    _, headers = await _register(client, "catalogviewer")
    resp = await client.get("/api/streamers/catalog?q=Catalog", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    names = [c["display_name"] for c in data["creators"]]
    assert names == ["Catalog Creator"]
    creator = data["creators"][0]
    assert len(creator["channels"]) == 2
    assert set(creator["platforms"]) == {"tiktok", "twitch"}
    assert data["allowance"] == {"total": 1, "used": 0, "remaining": 1}

    # A clipper cannot create a streamer themselves.
    denied = await client.post(
        "/api/streamers",
        headers=headers,
        json={
            "platform": "tiktok",
            "channel_id": "selfmade",
            "channel_url": "https://tiktok.com/@selfmade",
            "display_name": "Self Made",
        },
    )
    assert denied.status_code == 403


@pytest.mark.asyncio
async def test_trial_selects_one_creator_and_cannot_replace_until_paid(client, db_session):
    rows = [
        Streamer(platform="tiktok", channel_id=f"sel_{i}", channel_url=f"u{i}", display_name=f"Pick{i}")
        for i in range(4)
    ]
    db_session.add_all(rows)
    await db_session.commit()
    ids = [r.id for r in rows]

    body, headers = await _register(client, "picker")
    user_id = body["id"]

    first = await client.post(
        "/api/streamers/catalog/select", headers=headers, json={"streamer_id": ids[0]}
    )
    assert first.status_code == 200, first.text
    assert first.json()["allowance"]["used"] == 1
    assert first.json()["trial_locked"] is True

    # A trial has one slot and stays locked to its first creator.
    second = await client.post(
        "/api/streamers/catalog/select", headers=headers, json={"streamer_id": ids[1]}
    )
    assert second.status_code == 409
    assert "locked to your first streamer" in second.json()["detail"]

    blocked = await client.post(
        "/api/streamers/catalog/replace",
        headers=headers,
        json={"old_streamer_id": ids[0], "new_streamer_id": ids[1]},
    )
    assert blocked.status_code == 409
    assert "not available during the free trial" in blocked.json()["detail"]

    # Once the account is on a paid grant, replacements use the monthly quota.
    grant = (
        await db_session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().first()
    grant.access_type = "standard"
    await db_session.commit()

    paid_catalog = await client.get("/api/streamers/catalog", headers=headers)
    assert paid_catalog.status_code == 200
    assert paid_catalog.json()["trial_locked"] is False

    for old, new in ((ids[0], ids[1]), (ids[1], ids[2])):
        resp = await client.post(
            "/api/streamers/catalog/replace",
            headers=headers,
            json={"old_streamer_id": old, "new_streamer_id": new},
        )
        assert resp.status_code == 200, resp.text

    third = await client.post(
        "/api/streamers/catalog/replace",
        headers=headers,
        json={"old_streamer_id": ids[2], "new_streamer_id": ids[3]},
    )
    assert third.status_code == 409
    assert "used all 2" in third.json()["detail"]

    # Old creator access is gone immediately; only the last pick remains.
    listing = await client.get("/api/streamers", headers=headers)
    assert listing.status_code == 200
    assert {s["id"] for s in listing.json()} == {ids[2]}

    changes = (
        await db_session.execute(
            select(StreamerChange).where(StreamerChange.user_id == user_id)
        )
    ).scalars().all()
    assert len([c for c in changes if c.counts_as_replacement]) == 2


@pytest.mark.asyncio
async def test_same_name_cross_platform_counts_as_one_and_grants_all_channels(client, db_session):
    tt = Streamer(
        platform="tiktok", channel_id="cross_tt", channel_url="https://tt/cross",
        display_name="Cross Creator",
    )
    tw = Streamer(
        platform="twitch", channel_id="cross_tw", channel_url="https://tw/cross",
        display_name="Cross Creator",
    )
    other = Streamer(
        platform="tiktok", channel_id="cross_other", channel_url="https://tt/other",
        display_name="Another",
    )
    db_session.add_all([tt, tw, other])
    await db_session.commit()

    body, headers = await _register(client, "crossuser")
    resp = await client.post(
        "/api/streamers/catalog/select", headers=headers, json={"streamer_id": tt.id}
    )
    assert resp.status_code == 200, resp.text
    state = resp.json()
    assert state["allowance"]["used"] == 1
    assert set(state["streamer_ids"]) == {tt.id, tw.id}

    listing = await client.get("/api/streamers", headers=headers)
    assert {s["id"] for s in listing.json()} == {tt.id, tw.id}
    assert await billing.assigned_streamer_count(db_session, body["id"]) == 1

    # Selecting the other platform row for the same creator is not a replacement.
    again = await client.post(
        "/api/streamers/catalog/select", headers=headers, json={"streamer_id": tw.id}
    )
    assert again.status_code == 200
    window = await client.get("/api/billing/subscription", headers=headers)
    assert window.json()["replacement"]["used"] == 0


@pytest.mark.asyncio
async def test_streamer_request_flow(client, db_session, auth_headers):
    _, headers = await _register(client, "requester")
    created = await client.post(
        "/api/streamers/requests",
        headers=headers,
        json={
            "streamer_name": "Not On Record",
            "platform": "tiktok",
            "channel_hint": "@notonrecord",
            "note": "Please add",
        },
    )
    assert created.status_code == 201, created.text
    req = created.json()
    assert req["status"] == "pending"

    admin_list = await client.get("/api/streamers/admin/requests", headers=auth_headers)
    assert admin_list.status_code == 200
    assert any(r["id"] == req["id"] for r in admin_list.json())

    resolved = await client.patch(
        f"/api/streamers/admin/requests/{req['id']}",
        headers=auth_headers,
        json={"status": "resolved", "admin_note": "Added to catalogue"},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"

    mine = await client.get("/api/streamers/requests", headers=headers)
    assert mine.status_code == 200
    assert mine.json()[0]["admin_note"] == "Added to catalogue"


@pytest.mark.asyncio
async def test_admin_trial_creation_enforces_one_slot_ceiling(client, db_session, auth_headers):
    rows = [
        Streamer(platform="tiktok", channel_id=f"adm_{i}", channel_url=f"u{i}", display_name=f"AdmCreator{i}")
        for i in range(2)
    ]
    db_session.add_all(rows)
    await db_session.commit()
    row_ids = [r.id for r in rows]

    refused = await client.post(
        "/api/auth/users",
        headers=auth_headers,
        json={
            "username": "overfulltrial",
            "email": "overfulltrial@example.com",
            "password": "secret123",
            "streamer_ids": row_ids,
            "access_type": "trial",
            "trial_hours": 24,
        },
    )
    assert refused.status_code == 409
    assert "allows 1 streamer" in refused.json()["detail"]

    ok = await client.post(
        "/api/auth/users",
        headers=auth_headers,
        json={
            "username": "onetrial",
            "email": "onetrial@example.com",
            "password": "secret123",
            "streamer_ids": [row_ids[0]],
            "access_type": "trial",
            "trial_hours": 24,
        },
    )
    assert ok.status_code == 201, ok.text


@pytest.mark.asyncio
async def test_admin_manual_plan_attachment_replaces_trial_and_sets_slots(
    client, db_session, auth_headers
):
    await billing_service.seed_default_plans(db_session)
    body, headers = await _register(client, "manualpayer")
    user_id = body["id"]

    clipper_plan = await billing_service.current_plan_version(db_session, "clipper")
    db_session.add(StreamerEntitlement(
        user_id=user_id,
        source="trial",
        quantity=1,
        status="active",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    ))
    await db_session.commit()

    resp = await client.post(
        f"/api/billing/admin/users/{user_id}/attach-plan",
        headers=auth_headers,
        json={"plan_code": "clipper", "duration_days": 30, "note": "Bank transfer"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["included_streamers"] == clipper_plan.included_streamers == 3
    assert data["allowance"]["included_plan"] == 3
    assert data["allowance"]["trial"] == 0
    assert data["allowance"]["total"] >= 3

    sub = (
        await db_session.execute(
            select(Subscription).where(Subscription.user_id == user_id).order_by(Subscription.id.desc())
        )
    ).scalars().first()
    assert sub is not None and sub.status == "active"
    assert sub.manual_renewal is True
    period_end = sub.current_period_end
    if period_end.tzinfo is None:
        period_end = period_end.replace(tzinfo=timezone.utc)
    remaining = period_end - datetime.now(timezone.utc)
    assert timedelta(days=29) < remaining <= timedelta(days=30, minutes=1)

    # Trial grant replaced by a standard grant that ends with the duration.
    grant = (
        await db_session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().first()
    assert grant.access_type == "standard"
    assert grant.expires_at is not None

    # Audit row only, no invented payment transaction.
    audits = (
        await db_session.execute(
            select(BillingAudit).where(
                BillingAudit.target_id == str(user_id),
                BillingAudit.action == "manual_plan_attached",
            )
        )
    ).scalars().all()
    assert len(audits) == 1
    txs = (
        await db_session.execute(select(Transaction).where(Transaction.user_id == user_id))
    ).scalars().all()
    assert txs == []

    # Plan slots now allow picking up to 3 different creators.
    rows = [
        Streamer(platform="tiktok", channel_id=f"plan_{i}", channel_url=f"u{i}", display_name=f"PlanCreator{i}")
        for i in range(4)
    ]
    db_session.add_all(rows)
    await db_session.commit()
    for row in rows[:3]:
        pick = await client.post(
            "/api/streamers/catalog/select", headers=headers, json={"streamer_id": row.id}
        )
        assert pick.status_code == 200, pick.text
    fourth = await client.post(
        "/api/streamers/catalog/select", headers=headers, json={"streamer_id": rows[3].id}
    )
    assert fourth.status_code == 409
