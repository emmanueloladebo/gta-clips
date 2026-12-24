"""Semi-manual payment links, proof submission, and admin proof approval."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from packages.shared import billing, billing_service
from packages.shared.enums import EntitlementSource, PaymentProofStatus
from packages.shared.models import (
    AccessGrant,
    BillingAudit,
    PaymentProof,
    StreamerEntitlement,
    Subscription,
    Transaction,
    User,
)
from packages.shared.storage import storage_manager

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9e\x1f\x8a"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture(autouse=True)
def _quiet_activity(mock_session_factory, monkeypatch):
    monkeypatch.setattr("packages.shared.activity.AsyncSessionLocal", mock_session_factory)


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    """Keep proof screenshots in a temp folder, never in real R2 or repo scratch."""
    monkeypatch.setattr(storage_manager, "mock_mode", True)
    monkeypatch.setattr(storage_manager, "mock_r2_dir", tmp_path / "mock_r2")


async def _register(client, username: str):
    client_ip = f"10.11.{sum(map(ord, username)) % 250}.7"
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


async def _set_link(client, auth_headers, item_type, code, link):
    return await client.put(
        "/api/billing/admin/payment-links",
        headers=auth_headers,
        json={"item_type": item_type, "item_code": code, "payment_link": link},
    )


@pytest.mark.asyncio
async def test_admin_configures_payment_links_and_public_catalogue_reflects_them(
    client, db_session, auth_headers
):
    await billing_service.seed_default_plans(db_session)

    # No links yet: prices are still listed, but nothing is purchasable.
    before = await client.get("/api/billing/plans")
    assert before.status_code == 200, before.text
    assert all(
        p["payment_link"] is None and p["purchasable"] is False for p in before.json()["plans"]
    )
    addons_before = await client.get("/api/billing/addons")
    assert addons_before.status_code == 200
    assert addons_before.json() == []

    admin_view = await client.get("/api/billing/admin/payment-links", headers=auth_headers)
    assert admin_view.status_code == 200, admin_view.text
    data = admin_view.json()
    assert [p["code"] for p in data["plans"]] == ["single", "clipper", "power"]
    assert data["addons"][0]["code"] == "extra_streamer"
    assert data["addons"][0]["is_active"] is False
    single = data["plans"][0]
    assert single["payment_link"] is None and single["purchasable"] is False
    assert single["success_url"].endswith("/?billing=success&item=plan&code=single")
    assert single["failure_url"].endswith("/?billing=failed&item=plan&code=single")
    assert data["addons"][0]["success_url"].endswith(
        "/?billing=success&item=addon&code=extra_streamer"
    )

    # Unsafe or malformed links are rejected before saving.
    for bad in (
        "http://pay.bachs.africa/pl_single",
        "javascript:alert(1)",
        "https://user:pass@pay.bachs.africa/x",
        "https://pay.bachs.africa/has space",
        "not-a-url",
    ):
        resp = await _set_link(client, auth_headers, "plan", "single", bad)
        assert resp.status_code == 400, (bad, resp.text)

    link = "https://pay.bachs.africa/pl_single"
    saved = await _set_link(client, auth_headers, "plan", "single", link)
    assert saved.status_code == 200, saved.text
    saved_body = saved.json()
    assert saved_body["payment_link"] == link
    assert saved_body["purchasable"] is True
    assert saved_body["price"] == "7000.00"

    plans = (await client.get("/api/billing/plans")).json()["plans"]
    single_public = next(p for p in plans if p["code"] == "single")
    assert single_public["price"] == "7000.00"
    assert single_public["payment_link"] == link
    assert single_public["purchasable"] is True
    assert next(p for p in plans if p["code"] == "clipper")["purchasable"] is False

    addon_link = "https://pay.bachs.africa/pl_addon"
    addon_saved = await _set_link(client, auth_headers, "addon", "extra_streamer", addon_link)
    assert addon_saved.status_code == 200, addon_saved.text
    assert addon_saved.json()["is_active"] is True
    addons = (await client.get("/api/billing/addons")).json()
    assert len(addons) == 1
    assert addons[0]["code"] == "extra_streamer"
    assert addons[0]["amount" if "amount" in addons[0] else "price"] == "5500.00"
    assert addons[0]["payment_link"] == addon_link
    assert addons[0]["purchasable"] is True

    # A new immutable price version starts without a link; old link is not reused.
    published = await client.post(
        "/api/billing/admin/plan-versions",
        headers=auth_headers,
        json={
            "plan_code": "single",
            "amount": "8000.00",
            "included_streamers": 1,
            "streamer_changes_per_month": 2,
        },
    )
    assert published.status_code == 200, published.text
    plans_after = (await client.get("/api/billing/plans")).json()["plans"]
    single_after = next(p for p in plans_after if p["code"] == "single")
    assert single_after["price"] == "8000.00"
    assert single_after["payment_link"] is None
    assert single_after["purchasable"] is False
    assert single_after["billing"] == "prepaid"

    # Clearing a link makes the product unpurchasable again.
    cleared = await _set_link(client, auth_headers, "addon", "extra_streamer", "")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["payment_link"] is None
    assert cleared.json()["purchasable"] is False
    assert (await client.get("/api/billing/addons")).json()[0]["purchasable"] is False

    # Restore the launch price for any test that runs after this one against
    # the shared in-memory test database.
    restored = await client.post(
        "/api/billing/admin/plan-versions",
        headers=auth_headers,
        json={
            "plan_code": "single",
            "amount": "7000.00",
            "included_streamers": 1,
            "streamer_changes_per_month": 2,
        },
    )
    assert restored.status_code == 200, restored.text
    assert (await client.get("/api/billing/plans")).json()["plans"][0]["price"] == "7000.00"

    audits = (
        await db_session.execute(
            select(BillingAudit).where(BillingAudit.action == "payment_link_updated")
        )
    ).scalars().all()
    assert len(audits) == 3  # single set, addon set, addon cleared
    assert audits[0].actor == "testadmin"

    # Put the add-on back in its launch state for later tests sharing the DB.
    from packages.shared.models import Addon

    addon = (await db_session.execute(select(Addon).where(Addon.code == "extra_streamer"))).scalar_one()
    addon.is_active = False
    addon.payment_link = None
    await db_session.commit()


@pytest.mark.asyncio
async def test_plan_proof_submission_grants_nothing_until_admin_approves(
    client, db_session, auth_headers
):
    await billing_service.seed_default_plans(db_session)
    body, headers = await _register(client, "proofbuyer")
    user_id = body["id"]

    submitted = await client.post(
        "/api/billing/proofs",
        headers=headers,
        data={
            "item_type": "plan",
            "item_code": "single",
            "transaction_ref": "REF-001",
            "note": "Paid on Bachs",
        },
    )
    assert submitted.status_code == 200, submitted.text
    proof = submitted.json()
    proof_id = proof["id"]
    assert proof["status"] == PaymentProofStatus.PENDING.value
    assert proof["item_name"] == "Single"
    assert proof["amount"] == "7000.00"
    assert proof["transaction_ref"] == "REF-001"
    assert proof["has_screenshot"] is False

    dup = await client.post(
        "/api/billing/proofs",
        headers=headers,
        data={
            "item_type": "plan",
            "item_code": "single",
            "transaction_ref": "ref-001",
        },
    )
    assert dup.status_code == 409

    # Submitting proof alone creates no subscription, grant or transaction.
    sub_before = (
        await db_session.execute(select(Subscription).where(Subscription.user_id == user_id))
    ).scalars().all()
    assert sub_before == []
    allowance_before = await billing.allowance_breakdown(db_session, user_id)
    assert allowance_before["included_plan"] == 0
    assert allowance_before["trial"] == 1
    grant_before = (
        await db_session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().first()
    assert grant_before.access_type == "trial"

    mine = await client.get("/api/billing/proofs", headers=headers)
    assert mine.status_code == 200
    assert [p["id"] for p in mine.json()] == [proof_id]

    # Customers cannot list all proofs or review their own.
    forbidden = await client.get("/api/billing/admin/proofs", headers=headers)
    assert forbidden.status_code == 403
    forbidden_review = await client.post(
        f"/api/billing/admin/proofs/{proof_id}/review",
        headers=headers,
        json={"action": "approve", "duration_days": 30},
    )
    assert forbidden_review.status_code == 403

    queue = await client.get("/api/billing/admin/proofs", headers=auth_headers)
    assert queue.status_code == 200, queue.text
    row = next(p for p in queue.json() if p["id"] == proof_id)
    assert row["username"] == "proofbuyer"
    assert row["email"] == "proofbuyer@example.com"
    assert row["screenshot_url"] is None

    approved = await client.post(
        f"/api/billing/admin/proofs/{proof_id}/review",
        headers=auth_headers,
        json={"action": "approve", "duration_days": 45, "admin_note": "Confirmed on statement"},
    )
    assert approved.status_code == 200, approved.text
    result = approved.json()
    assert result["proof"]["status"] == "approved"
    assert result["proof"]["reviewed_by"] == "testadmin"
    assert result["proof"]["admin_note"] == "Confirmed on statement"
    assert result["proof"]["subscription_id"] is not None
    assert result["allowance"]["included_plan"] == 1
    assert result["allowance"]["trial"] == 0
    assert result["allowance"]["total"] >= 1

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
    assert timedelta(days=44) < remaining <= timedelta(days=45, minutes=1)

    grant = (
        await db_session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().first()
    assert grant.access_type == "standard"
    assert grant.expires_at is not None

    # No transaction is invented for a direct payment link.
    txs = (await db_session.execute(select(Transaction).where(Transaction.user_id == user_id))).scalars().all()
    assert txs == []

    # Reviewing an already reviewed proof is refused.
    second_review = await client.post(
        f"/api/billing/admin/proofs/{proof_id}/review",
        headers=auth_headers,
        json={"action": "reject"},
    )
    assert second_review.status_code == 409

    actions = {
        row.action
        for row in (
            await db_session.execute(select(BillingAudit))
        ).scalars().all()
    }
    assert "payment_proof_submitted" in actions
    assert "payment_proof_approved" in actions

    # A second proof can be rejected; rejection grants nothing and is audited.
    second = await client.post(
        "/api/billing/proofs",
        headers=headers,
        data={
            "item_type": "plan",
            "item_code": "clipper",
            "transaction_ref": "REF-REJECT",
        },
    )
    assert second.status_code == 200, second.text
    second_id = second.json()["id"]
    rejected = await client.post(
        f"/api/billing/admin/proofs/{second_id}/review",
        headers=auth_headers,
        json={"action": "reject", "admin_note": "Payment not found"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["proof"]["status"] == "rejected"
    assert rejected.json()["proof"]["admin_note"] == "Payment not found"
    assert rejected.json()["allowance"]["included_plan"] == 1
    assert rejected.json()["allowance"]["total"] == result["allowance"]["total"]

    stored = await db_session.get(PaymentProof, second_id)
    await db_session.refresh(stored)
    assert stored.status == "rejected" and stored.subscription_id is None
    reject_audits = (
        await db_session.execute(
            select(BillingAudit).where(
                BillingAudit.action == "payment_proof_rejected",
                BillingAudit.target_id == str(second_id),
            )
        )
    ).scalars().all()
    assert len(reject_audits) == 1


@pytest.mark.asyncio
async def test_addon_proof_with_screenshot_and_admin_review(
    client, db_session, auth_headers, tmp_path
):
    await billing_service.seed_default_plans(db_session)
    addon_link = await _set_link(
        client, auth_headers, "addon", "extra_streamer", "https://pay.bachs.africa/pl_addon"
    )
    assert addon_link.status_code == 200, addon_link.text

    body, headers = await _register(client, "addonbuyer")
    user_id = body["id"]

    # A disguised non-image is rejected before anything is stored.
    bogus = await client.post(
        "/api/billing/proofs",
        headers=headers,
        data={
            "item_type": "addon",
            "item_code": "extra_streamer",
            "transaction_ref": "ADD-BOGUS",
        },
        files={"screenshot": ("fake.png", b"<html>not an image</html>", "image/png")},
    )
    assert bogus.status_code == 400
    bad_type = await client.post(
        "/api/billing/proofs",
        headers=headers,
        data={
            "item_type": "addon",
            "item_code": "extra_streamer",
            "transaction_ref": "ADD-TEXT",
        },
        files={"screenshot": ("note.txt", b"hello", "text/plain")},
    )
    assert bad_type.status_code == 400

    submitted = await client.post(
        "/api/billing/proofs",
        headers=headers,
        data={
            "item_type": "addon",
            "item_code": "extra_streamer",
            "transaction_ref": "ADD-001",
            "note": "Extra creator for the team",
        },
        files={"screenshot": ("receipt.png", PNG_BYTES, "image/png")},
    )
    assert submitted.status_code == 200, submitted.text
    proof = submitted.json()
    proof_id = proof["id"]
    assert proof["item_name"] == "Additional streamer"
    assert proof["amount"] == "5500.00"
    assert proof["has_screenshot"] is True
    assert proof["proof_filename"] == "receipt.png"

    stored = await db_session.get(PaymentProof, proof_id)
    assert stored.proof_key and stored.proof_key.startswith(f"payment-proofs/{user_id}/")
    assert stored.proof_key.endswith(".png")
    assert (tmp_path / "mock_r2" / stored.proof_key).read_bytes() == PNG_BYTES

    queue = await client.get("/api/billing/admin/proofs?status=pending", headers=auth_headers)
    assert queue.status_code == 200, queue.text
    row = next(p for p in queue.json() if p["id"] == proof_id)
    assert row["screenshot_url"] == f"/api/billing/admin/proofs/{proof_id}/screenshot"

    # Screenshot is private: admin only.
    assert (await client.get(f"/api/billing/admin/proofs/{proof_id}/screenshot")).status_code == 401
    assert (
        await client.get(f"/api/billing/admin/proofs/{proof_id}/screenshot", headers=headers)
    ).status_code == 403
    shot = await client.get(
        f"/api/billing/admin/proofs/{proof_id}/screenshot", headers=auth_headers
    )
    assert shot.status_code == 200, shot.text
    assert shot.headers["content-type"].startswith("image/png")
    assert shot.content == PNG_BYTES

    approved = await client.post(
        f"/api/billing/admin/proofs/{proof_id}/review",
        headers=auth_headers,
        json={"action": "approve", "duration_days": 20},
    )
    assert approved.status_code == 200, approved.text
    result = approved.json()
    assert result["proof"]["status"] == "approved"
    assert result["allowance"]["paid_addon"] == 1
    assert result["allowance"]["included_plan"] == 0
    assert result["allowance"]["trial"] == 1
    assert result["allowance"]["total"] == 2

    entitlement = (
        await db_session.execute(
            select(StreamerEntitlement).where(
                StreamerEntitlement.user_id == user_id,
                StreamerEntitlement.source == EntitlementSource.PAID_ADDON.value,
            )
        )
    ).scalars().first()
    assert entitlement is not None
    assert entitlement.quantity == 1
    assert entitlement.status == "active"
    expires = entitlement.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    remaining = expires - datetime.now(timezone.utc)
    assert timedelta(days=19) < remaining <= timedelta(days=20, minutes=1)

    # Add-on fulfilment does not silently create a plan subscription or grant.
    subs = (await db_session.execute(select(Subscription).where(Subscription.user_id == user_id))).scalars().all()
    assert subs == []

    approved_audit = (
        await db_session.execute(
            select(BillingAudit).where(
                BillingAudit.action == "payment_proof_approved",
                BillingAudit.target_id == str(proof_id),
            )
        )
    ).scalars().first()
    assert approved_audit is not None
    assert approved_audit.after_json["slots_added"] == 1
    assert approved_audit.after_json["duration_days"] == 20

    # Put the add-on back in its launch state for later tests sharing the DB.
    from packages.shared.models import Addon

    addon = (await db_session.execute(select(Addon).where(Addon.code == "extra_streamer"))).scalar_one()
    addon.is_active = False
    addon.payment_link = None
    await db_session.commit()
