"""Billing foundation: entitlement math, ceiling enforcement, webhook safety."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from packages.shared import billing, billing_service
from packages.shared.bachs import money
from packages.shared.enums import SubscriptionStatus
from packages.shared.models import (
    Plan,
    PlanVersion,
    Streamer,
    StreamerEntitlement,
    Transaction,
    User,
    UserStreamerAccess,
)


def _user(db_session, name="billinguser", is_admin=False):
    return User(
        username=name,
        email=f"{name}@example.com",
        hashed_password="x",
        is_active=True,
        is_admin=is_admin,
    )


@pytest.mark.asyncio
async def test_allowance_sums_sources_and_ignores_expired(db_session):
    user = _user(db_session)
    db_session.add(user)
    await db_session.flush()

    now = datetime.now(timezone.utc)
    db_session.add_all([
        StreamerEntitlement(user_id=user.id, source="plan", quantity=3, status="active"),
        StreamerEntitlement(user_id=user.id, source="paid_addon", quantity=2, status="active"),
        # Expired referral reward must not count.
        StreamerEntitlement(
            user_id=user.id, source="referral", quantity=1, status="active",
            starts_at=now - timedelta(days=40), expires_at=now - timedelta(days=1),
        ),
        # Future entitlement must not count yet.
        StreamerEntitlement(
            user_id=user.id, source="admin", quantity=5, status="active",
            starts_at=now + timedelta(days=2),
        ),
    ])
    await db_session.commit()

    assert await billing.allowance_for_user(db_session, user.id) == 5

    breakdown = await billing.allowance_breakdown(db_session, user.id)
    assert breakdown["included_plan"] == 3
    assert breakdown["paid_addon"] == 2
    assert breakdown["referral"] == 0
    assert breakdown["admin"] == 0
    assert breakdown["total"] == 5


@pytest.mark.asyncio
async def test_ceiling_blocks_extra_assignment_but_allows_same_set(db_session):
    from packages.shared.models import Subscription

    user = _user(db_session, "ceiling")
    db_session.add(user)
    await db_session.flush()

    streamers = [
        Streamer(platform="tiktok", channel_id=f"ch{i}", channel_url=f"u{i}", display_name=f"C{i}")
        for i in range(3)
    ]
    db_session.add_all(streamers)
    await db_session.flush()

    # The ceiling only applies to subscribed accounts.
    db_session.add(Subscription(user_id=user.id, status="active"))
    db_session.add(StreamerEntitlement(user_id=user.id, source="plan", quantity=2, status="active"))
    await db_session.commit()
    ids = [s.id for s in streamers]

    # Adding three with a two-slot allowance is refused.
    reason = await billing.allowance_guard_reason(db_session, user.id, ids)
    assert reason is not None and "2 streamer" in reason

    # Two is fine.
    assert await billing.allowance_guard_reason(db_session, user.id, ids[:2]) is None

    # Re-saving the same two already assigned is always allowed.
    db_session.add(UserStreamerAccess(user_id=user.id, streamer_id=ids[0]))
    db_session.add(UserStreamerAccess(user_id=user.id, streamer_id=ids[1]))
    await db_session.commit()
    assert await billing.allowance_guard_reason(db_session, user.id, ids[:2]) is None


@pytest.mark.asyncio
async def test_ceiling_reports_missing_allowance(db_session):
    from packages.shared.models import Subscription

    user = _user(db_session, "noallow")
    db_session.add(user)
    await db_session.flush()
    streamer = Streamer(platform="tiktok", channel_id="x1", channel_url="u", display_name="X")
    db_session.add(streamer)
    db_session.add(Subscription(user_id=user.id, status="active"))
    await db_session.commit()

    reason = await billing.allowance_guard_reason(db_session, user.id, [streamer.id])
    assert reason is not None and "allowance" in reason


@pytest.mark.asyncio
async def test_admin_provisioned_account_is_not_capped(db_session):
    """An account with no subscription must still be creatable by an admin."""
    user = _user(db_session, "adminmade")
    db_session.add(user)
    await db_session.flush()
    streamer = Streamer(platform="tiktok", channel_id="x2", channel_url="u", display_name="Y")
    db_session.add(streamer)
    await db_session.commit()

    # No subscription and no entitlement: the billing ceiling does not apply.
    assert await billing.allowance_guard_reason(db_session, user.id, [streamer.id]) is None


@pytest.mark.asyncio
async def test_seed_plans_is_idempotent_and_never_edits_prices(db_session):
    await billing_service.seed_default_plans(db_session)
    await billing_service.seed_default_plans(db_session)

    plans = (await db_session.execute(
        __import__("sqlalchemy").select(Plan).order_by(Plan.code)
    )).scalars().all()
    assert {p.code for p in plans} >= {"single", "clipper", "power"}

    version = await billing_service.current_plan_version(db_session, "clipper")
    assert version is not None
    assert version.currency == "NGN"
    assert version.amount == Decimal("19000.00")
    assert version.included_streamers == 3
    # No Bachs product id yet, so it is not sellable.
    assert version.provider_product_id is None


@pytest.mark.asyncio
async def test_grandfathering_matches_current_assignments(db_session):
    user = User(username="legacy", email="legacy@example.com", hashed_password="x",
                is_active=True, is_admin=False)
    db_session.add(user)
    await db_session.flush()
    streamers = [
        Streamer(platform="tiktok", channel_id=f"leg{i}", channel_url=f"u{i}", display_name=f"L{i}")
        for i in range(4)
    ]
    db_session.add_all(streamers)
    await db_session.flush()
    for s in streamers:
        db_session.add(UserStreamerAccess(user_id=user.id, streamer_id=s.id))
    await db_session.commit()

    await billing_service.grandfather_existing_users(db_session)
    # Running again must not stack a second entitlement.
    await billing_service.grandfather_existing_users(db_session)

    assert await billing.allowance_for_user(db_session, user.id) == 4


@pytest.mark.asyncio
async def test_activation_replaces_plan_entitlement_not_stacks(db_session):
    user = _user(db_session, "subscriber")
    db_session.add(user)
    await db_session.commit()

    await billing_service.seed_default_plans(db_session)
    single = await billing_service.current_plan_version(db_session, "single")
    clipper = await billing_service.current_plan_version(db_session, "clipper")

    await billing_service.activate_subscription(db_session, user=user, plan_version=single)
    assert await billing.allowance_for_user(db_session, user.id) == 1

    # Upgrading replaces the plan line instead of adding a second one.
    await billing_service.activate_subscription(db_session, user=user, plan_version=clipper)
    assert await billing.allowance_for_user(db_session, user.id) == 3

    active_plan_rows = (await db_session.execute(
        __import__("sqlalchemy").select(StreamerEntitlement).where(
            StreamerEntitlement.user_id == user.id,
            StreamerEntitlement.source == "plan",
            StreamerEntitlement.status == "active",
        )
    )).scalars().all()
    assert len(active_plan_rows) == 1

    # Access itself is still an AccessGrant.
    from packages.shared.activity import get_active_grant

    grant = await get_active_grant(db_session, user.id)
    assert grant is not None and grant.expires_at is not None


def test_money_is_decimal_string_never_minor_units():
    assert money(Decimal("8000.00")) == {"amount": "8000.00", "currency": "NGN"}
    assert money("6500.5") == {"amount": "6500.50", "currency": "NGN"}
    # Kobo would be 800000; the contract is naira with decimals.
    assert money(8000)["amount"] == "8000.00"


@pytest.mark.asyncio
async def test_webhook_rejects_bad_signature_and_dedupes(client, monkeypatch):
    from packages.shared.config import settings

    monkeypatch.setattr(settings, "BACHS_WEBHOOK_SECRET", "whsec_test")
    payload = {"id": "evt_1", "type": "collection.succeeded", "data": {"amount": "8000.00"}}

    bad = await client.post(
        "/api/billing/webhooks/bachs",
        json=payload,
        headers={"x-bachs-signature": "deadbeef"},
    )
    assert bad.status_code == 401

    import hashlib
    import hmac
    import json as _json

    raw = _json.dumps(payload).encode()
    sig = hmac.new(b"whsec_test", raw, hashlib.sha256).hexdigest()

    first = await client.post(
        "/api/billing/webhooks/bachs",
        content=raw,
        headers={"x-bachs-signature": sig, "content-type": "application/json"},
    )
    assert first.status_code == 200
    assert first.json()["status"] != "duplicate"

    # The same event id must be ignored the second time.
    second = await client.post(
        "/api/billing/webhooks/bachs",
        content=raw,
        headers={"x-bachs-signature": sig, "content-type": "application/json"},
    )
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"


@pytest.mark.asyncio
async def test_webhook_amount_mismatch_does_not_activate(db_session, monkeypatch):
    """A verified event whose amount disagrees must not grant access."""
    from apps.api.routes import billing as billing_routes
    from packages.shared.config import settings

    monkeypatch.setattr(settings, "BACHS_WEBHOOK_SECRET", "whsec_test")

    user = _user(db_session, "mismatch")
    db_session.add(user)
    await db_session.flush()
    txn = Transaction(
        user_id=user.id, provider="bachs", amount=Decimal("8000.00"),
        currency="NGN", status="pending", description="Plan: single",
    )
    db_session.add(txn)
    await db_session.commit()

    result = await billing_routes._handle_collection_succeeded(
        db_session,
        {
            "id": "evt_mismatch",
            "type": "collection.succeeded",
            "data": {
                "amount": "500.00",
                "currency": "NGN",
                "metadata": {"user_id": str(user.id), "transaction_id": str(txn.id)},
            },
        },
    )
    assert "mismatch" in result
    refreshed = await db_session.get(Transaction, txn.id)
    assert refreshed.status == "pending"
    assert await billing.allowance_for_user(db_session, user.id) == 0
