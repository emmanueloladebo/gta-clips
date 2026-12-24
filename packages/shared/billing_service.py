"""
Billing service: plan catalogue, verified-payment activation, and migration.

Rules this module enforces, all from the PRD:

* Paid access is granted **only** from a verified payment, never from a return
  to the success page.
* Prices live on immutable ``PlanVersion`` rows, so changing the catalogue can
  never alter an existing customer's amount.
* A subscription writes *entitlements*, and access itself keeps flowing through
  ``AccessGrant`` so the existing enforcement path is untouched.
* Direct payment links are configured per product; access is attached only
  after an admin approves the customer's submitted payment proof.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.enums import (
    EntitlementSource,
    EntitlementStatus,
    PaymentProofStatus,
    SubscriptionStatus,
    TransactionStatus,
)
from packages.shared.models import (
    BillingAudit,
    Plan,
    PlanVersion,
    StreamerEntitlement,
    Subscription,
    Transaction,
    User,
)

logger = logging.getLogger("billing")

# Seed catalogue. NGN, prepaid: every plan is a one-time purchase that covers a
# 30-day period, because the provider does not offer naira recurring billing and
# the market prefers paying month by month. Prices are editable; these are
# launch defaults, not hardcoded truth.
DEFAULT_PLANS = [
    # code, name, monthly NGN, included streamers, streamer changes, sort
    ("single", "Single", Decimal("7000.00"), 1, 2, 1),
    ("clipper", "Clipper", Decimal("17000.00"), 3, 2, 2),
    ("power", "Power Clipper", Decimal("28000.00"), 5, 2, 3),
]
DEFAULT_ADDON_STREAMER = ("extra_streamer", "Additional streamer", Decimal("5500.00"))


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def seed_default_plans(db: AsyncSession) -> int:
    """
    Create the launch plans and streamer add-on if they do not exist yet.

    Idempotent: safe to run on every startup. It never edits an existing plan or
    version, so a price change by an admin is never reverted by a restart.
    """
    created = 0
    for code, name, amount, slots, changes, sort in DEFAULT_PLANS:
        plan = (await db.execute(select(Plan).where(Plan.code == code))).scalar_one_or_none()
        if plan is None:
            plan = Plan(
                code=code,
                name=name,
                included_streamers=slots,
                streamer_changes_per_month=changes,
                sort_order=sort,
            )
            db.add(plan)
            await db.flush()
            created += 1
        has_version = (
            await db.execute(select(PlanVersion.id).where(PlanVersion.plan_id == plan.id).limit(1))
        ).scalar_one_or_none()
        if has_version is None:
            db.add(PlanVersion(
                plan_id=plan.id,
                currency=settings.BILLING_CURRENCY,
                amount=amount,
                included_streamers=slots,
                streamer_changes_per_month=changes,
                # Prepaid: one payment covers PREPAID_PERIOD_DAYS.
                interval="one_time",
                is_launch_price=True,
                created_by="system",
            ))
            created += 1

    await _seed_streamer_addon(db)
    await db.commit()
    return created


async def _seed_streamer_addon(db: AsyncSession) -> None:
    from packages.shared.models import Addon

    existing = (
        await db.execute(select(Addon).where(Addon.code == DEFAULT_ADDON_STREAMER[0]))
    ).scalar_one_or_none()
    if existing is not None:
        return
    db.add(Addon(
        code=DEFAULT_ADDON_STREAMER[0],
        name=DEFAULT_ADDON_STREAMER[1],
        currency=settings.BILLING_CURRENCY,
        amount=DEFAULT_ADDON_STREAMER[2],
        # Purchased once for a 30-day period, not an auto-renewing line item.
        interval="one_time",
        kind="streamer_slot",
        # Not sellable until an admin pastes its Bachs payment link.
        is_active=False,
    ))


async def current_plan_version(db: AsyncSession, plan_code: str) -> Optional[PlanVersion]:
    plan = (await db.execute(select(Plan).where(Plan.code == plan_code))).scalar_one_or_none()
    if plan is None:
        return None
    return (
        await db.execute(
            select(PlanVersion)
            .where(PlanVersion.plan_id == plan.id)
            .order_by(PlanVersion.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def record_transaction(
    db: AsyncSession,
    *,
    user_id: int,
    amount: Decimal,
    currency: str,
    description: str,
    provider_checkout_id: Optional[str] = None,
    provider_reference: Optional[str] = None,
    status: str = TransactionStatus.PENDING.value,
) -> Transaction:
    row = Transaction(
        user_id=user_id,
        provider="bachs",
        provider_checkout_id=provider_checkout_id,
        provider_reference=provider_reference,
        amount=amount,
        currency=currency,
        status=status,
        description=description,
    )
    db.add(row)
    await db.flush()
    return row


async def activate_subscription(
    db: AsyncSession,
    *,
    user: User,
    plan_version: PlanVersion,
    provider_subscription_id: Optional[str] = None,
    provider_customer_id: Optional[str] = None,
    manual_renewal: bool = True,
    period_days: int = 0,
    actor: str = "system",
) -> Subscription:
    """
    Grant paid access after a **verified** payment.

    Writes the subscription, its plan entitlement and a renewed AccessGrant in
    one transaction, so a half-applied payment cannot happen. The price lock is
    fixed to this version's amount for the configured protection window.
    """
    from packages.shared.activity import replace_grant

    now = datetime.now(timezone.utc)
    # Prepaid: a one-time payment buys this many days of access.
    period_days = period_days or max(1, int(settings.PREPAID_PERIOD_DAYS))
    period_end = now + timedelta(days=period_days)
    locked_until = now + timedelta(days=30 * max(0, int(settings.PRICE_LOCK_MONTHS)))

    existing = (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user.id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if existing is not None and existing.status in (
        SubscriptionStatus.ACTIVE.value,
        SubscriptionStatus.PAST_DUE.value,
    ):
        subscription = existing
        subscription.plan_version_id = plan_version.id
        subscription.status = SubscriptionStatus.ACTIVE.value
        subscription.current_period_start = now
        subscription.current_period_end = period_end
        subscription.cancel_at_period_end = False
        subscription.manual_renewal = manual_renewal
        if provider_subscription_id:
            subscription.provider_subscription_id = provider_subscription_id
        if provider_customer_id:
            subscription.provider_customer_id = provider_customer_id
    else:
        subscription = Subscription(
            user_id=user.id,
            plan_version_id=plan_version.id,
            status=SubscriptionStatus.ACTIVE.value,
            current_period_start=now,
            current_period_end=period_end,
            price_locked_until=locked_until,
            provider_subscription_id=provider_subscription_id,
            provider_customer_id=provider_customer_id,
            manual_renewal=manual_renewal,
        )
        db.add(subscription)
    await db.flush()

    # Replace the plan entitlement rather than adding to it: a renewal or plan
    # change must not stack slots. A trial slot also ends the moment a paid plan
    # starts, so the customer gets exactly their plan allowance.
    old_plan_rows = (
        await db.execute(
            select(StreamerEntitlement).where(
                StreamerEntitlement.user_id == user.id,
                StreamerEntitlement.source.in_(
                    (EntitlementSource.PLAN.value, EntitlementSource.TRIAL.value)
                ),
                StreamerEntitlement.status == EntitlementStatus.ACTIVE.value,
            )
        )
    ).scalars().all()
    for row in old_plan_rows:
        row.status = EntitlementStatus.EXPIRED.value

    db.add(StreamerEntitlement(
        user_id=user.id,
        subscription_id=subscription.id,
        source=EntitlementSource.PLAN.value,
        quantity=plan_version.included_streamers,
        status=EntitlementStatus.ACTIVE.value,
        starts_at=now,
        expires_at=period_end,
        reason=f"Plan version {plan_version.id}",
        created_by=actor,
    ))

    # Access itself is still an AccessGrant, so every existing check keeps working.
    user.is_active = True
    await replace_grant(
        db,
        user_id=user.id,
        access_type="standard",
        expires_at=period_end,
        created_by=actor,
        note=f"Subscription to plan version {plan_version.id}",
    )

    db.add(BillingAudit(
        actor=actor,
        action="subscription_activated",
        target_type="user",
        target_id=str(user.id),
        after_json={
            "subscription_id": subscription.id,
            "plan_version_id": plan_version.id,
            "amount": str(plan_version.amount),
            "currency": plan_version.currency,
            "period_end": period_end.isoformat(),
        },
        reason="Verified payment",
    ))
    await db.commit()

    from packages.shared.referrals import qualify_referral_on_payment

    await qualify_referral_on_payment(db, paying_user_id=user.id)
    return subscription


async def attach_plan_manually(
    db: AsyncSession,
    *,
    user: User,
    plan_version: PlanVersion,
    duration_days: int,
    actor: str,
    note: Optional[str] = None,
    commit: bool = True,
) -> Subscription:
    """Attach a plan after an off-platform (manual) payment.

    Starts now, replaces any trial immediately, expires the plan grant and its
    slots after ``duration_days``, and writes an audit row only — no payment
    transaction is invented because none went through the gateway.
    """
    from packages.shared.activity import get_active_grant, replace_grant

    now = datetime.now(timezone.utc)
    days = max(1, int(duration_days))
    period_end = now + timedelta(days=days)
    locked_until = now + timedelta(days=30 * max(0, int(settings.PRICE_LOCK_MONTHS)))

    existing = (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user.id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if existing is not None and existing.status in (
        SubscriptionStatus.ACTIVE.value,
        SubscriptionStatus.PAST_DUE.value,
    ):
        subscription = existing
        subscription.plan_version_id = plan_version.id
        subscription.status = SubscriptionStatus.ACTIVE.value
        subscription.current_period_start = now
        subscription.current_period_end = period_end
        subscription.cancel_at_period_end = False
        subscription.manual_renewal = True
    else:
        subscription = Subscription(
            user_id=user.id,
            plan_version_id=plan_version.id,
            status=SubscriptionStatus.ACTIVE.value,
            current_period_start=now,
            current_period_end=period_end,
            price_locked_until=locked_until,
            manual_renewal=True,
        )
        db.add(subscription)
    await db.flush()

    previous_grant = await get_active_grant(db, user.id)
    before = {
        "grant_access_type": previous_grant.access_type if previous_grant else None,
        "grant_expires_at": (
            previous_grant.expires_at.isoformat()
            if previous_grant and previous_grant.expires_at else None
        ),
        "subscription_id": existing.id if existing else None,
        "subscription_status": existing.status if existing else None,
        "plan_version_id": existing.plan_version_id if existing else None,
    }

    # Replace the active plan and trial slots; paid add-ons, referrals and admin
    # grants stay untouched.
    old_rows = (
        await db.execute(
            select(StreamerEntitlement).where(
                StreamerEntitlement.user_id == user.id,
                StreamerEntitlement.source.in_(
                    (EntitlementSource.PLAN.value, EntitlementSource.TRIAL.value)
                ),
                StreamerEntitlement.status == EntitlementStatus.ACTIVE.value,
            )
        )
    ).scalars().all()
    for row in old_rows:
        row.status = EntitlementStatus.EXPIRED.value

    db.add(StreamerEntitlement(
        user_id=user.id,
        subscription_id=subscription.id,
        source=EntitlementSource.PLAN.value,
        quantity=plan_version.included_streamers,
        status=EntitlementStatus.ACTIVE.value,
        starts_at=now,
        expires_at=period_end,
        reason=f"Manual plan attachment: version {plan_version.id}",
        created_by=actor,
    ))

    user.is_active = True
    await replace_grant(
        db,
        user_id=user.id,
        access_type="standard",
        expires_at=period_end,
        created_by=actor,
        note=(note or f"Manual plan attachment: {days} day(s)"),
    )

    db.add(BillingAudit(
        actor=actor,
        action="manual_plan_attached",
        target_type="user",
        target_id=str(user.id),
        before_json=before,
        after_json={
            "subscription_id": subscription.id,
            "plan_version_id": plan_version.id,
            "included_streamers": plan_version.included_streamers,
            "streamer_changes_per_month": plan_version.streamer_changes_per_month,
            "duration_days": days,
            "period_end": period_end.isoformat(),
        },
        reason=(note or "Manual payment").strip() or "Manual payment",
    ))
    if commit:
        await db.commit()
    return subscription


async def approve_payment_proof(
    db: AsyncSession,
    *,
    proof,
    admin_username: str,
    duration_days: Optional[int] = None,
    note: Optional[str] = None,
):
    """Approve a submitted payment proof and attach what the customer paid for.

    Plans use the same path as a manual attachment (replace trial/old plan,
    start now, expire after the chosen days). Add-ons add one paid slot for the
    chosen duration without touching the plan itself. Both are audit-logged.
    """
    from packages.shared import billing
    from packages.shared.models import Addon, PaymentProof

    if not isinstance(proof, PaymentProof):
        proof = await db.get(PaymentProof, getattr(proof, "id", proof))
    user = await db.get(User, proof.user_id)
    if user is None:
        raise ValueError("User not found")

    now = datetime.now(timezone.utc)
    days = max(1, int(duration_days or settings.PREPAID_PERIOD_DAYS))
    reason = (note or "").strip() or f"Payment proof #{proof.id} ({proof.transaction_ref})"

    subscription: Optional[Subscription] = None
    after: dict = {
        "user_id": user.id,
        "item_type": proof.item_type,
        "item_code": proof.item_code,
        "amount": str(proof.amount),
        "currency": proof.currency,
        "transaction_ref": proof.transaction_ref,
        "duration_days": days,
    }

    if proof.item_type == "plan":
        if user.is_admin:
            raise ValueError("Plans attach to clipper accounts, not admins")
        version = (
            await db.get(PlanVersion, proof.plan_version_id)
            if proof.plan_version_id
            else None
        )
        if version is None:
            raise ValueError("The plan version for this proof no longer exists")
        subscription = await attach_plan_manually(
            db,
            user=user,
            plan_version=version,
            duration_days=days,
            actor=admin_username,
            note=reason,
            commit=False,
        )
        after.update({
            "plan_version_id": version.id,
            "included_streamers": version.included_streamers,
            "subscription_id": subscription.id,
            "period_end": subscription.current_period_end.isoformat()
            if subscription.current_period_end else None,
        })
    elif proof.item_type == "addon":
        addon = await db.get(Addon, proof.addon_id) if proof.addon_id else None
        if addon is None:
            raise ValueError("The add-on for this proof no longer exists")
        subscription = (
            await db.execute(
                select(Subscription)
                .where(
                    Subscription.user_id == user.id,
                    Subscription.status.in_(
                        (SubscriptionStatus.ACTIVE.value, SubscriptionStatus.PAST_DUE.value)
                    ),
                )
                .order_by(Subscription.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        expires = now + timedelta(days=days)
        await billing.grant_entitlement(
            db,
            user_id=user.id,
            source=EntitlementSource.PAID_ADDON.value,
            quantity=1,
            subscription_id=subscription.id if subscription else None,
            expires_at=expires,
            reason=f"Payment proof #{proof.id}: {addon.name}",
            created_by=admin_username,
        )
        user.is_active = True
        after.update({
            "addon_id": addon.id,
            "slots_added": 1,
            "subscription_id": subscription.id if subscription else None,
            "expires_at": expires.isoformat(),
        })
    else:
        raise ValueError("Unknown payment proof item type")

    proof.status = PaymentProofStatus.APPROVED.value
    proof.admin_note = (note or "").strip() or None
    proof.reviewed_by = admin_username
    proof.reviewed_at = now
    proof.subscription_id = subscription.id if subscription else None

    db.add(BillingAudit(
        actor=admin_username,
        action="payment_proof_approved",
        target_type="payment_proof",
        target_id=str(proof.id),
        before_json={"status": PaymentProofStatus.PENDING.value},
        after_json={"status": PaymentProofStatus.APPROVED.value, **after},
        reason=reason,
    ))
    await db.commit()
    await db.refresh(proof)
    return proof


async def reject_payment_proof(
    db: AsyncSession,
    *,
    proof,
    admin_username: str,
    note: Optional[str] = None,
):
    """Mark a payment proof rejected. Grants nothing and keeps the audit trail."""
    from packages.shared.models import PaymentProof

    if not isinstance(proof, PaymentProof):
        proof = await db.get(PaymentProof, getattr(proof, "id", proof))
    note_clean = (note or "").strip() or None
    proof.status = PaymentProofStatus.REJECTED.value
    proof.admin_note = note_clean
    proof.reviewed_by = admin_username
    proof.reviewed_at = datetime.now(timezone.utc)
    db.add(BillingAudit(
        actor=admin_username,
        action="payment_proof_rejected",
        target_type="payment_proof",
        target_id=str(proof.id),
        before_json={"status": PaymentProofStatus.PENDING.value},
        after_json={
            "status": PaymentProofStatus.REJECTED.value,
            "user_id": proof.user_id,
            "item_type": proof.item_type,
            "item_code": proof.item_code,
            "transaction_ref": proof.transaction_ref,
        },
        reason=note_clean or "Payment proof rejected",
    ))
    await db.commit()
    await db.refresh(proof)
    return proof


async def mark_subscription_past_due(
    db: AsyncSession, *, user_id: int, reason: str = "Renewal payment failed"
) -> Optional[Subscription]:
    """
    Flag a failed renewal without cutting access immediately.

    Access is left alone so the customer keeps the period they already paid for;
    the grace sweep suspends it after BILLING_GRACE_DAYS.
    """
    subscription = (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user_id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if subscription is None:
        return None
    subscription.status = SubscriptionStatus.PAST_DUE.value
    db.add(BillingAudit(
        actor="system",
        action="subscription_past_due",
        target_type="user",
        target_id=str(user_id),
        after_json={"status": "past_due"},
        reason=reason,
    ))
    await db.commit()
    return subscription


async def grandfather_existing_users(db: AsyncSession) -> int:
    """
    Give every current non-admin account an entitlement matching what it already
    has, so migrating to billing never removes access.

    Idempotent. Existing ``AccessGrant`` rows are left exactly as they are.
    """
    from sqlalchemy import func

    from packages.shared.models import UserStreamerAccess

    users = (
        await db.execute(select(User).where(User.is_admin == False))  # noqa: E712
    ).scalars().all()

    created = 0
    for user in users:
        has_any = (
            await db.execute(
                select(StreamerEntitlement.id).where(StreamerEntitlement.user_id == user.id).limit(1)
            )
        ).scalar_one_or_none()
        if has_any:
            continue

        assigned = int(
            (
                await db.execute(
                    select(func.count(UserStreamerAccess.id)).where(
                        UserStreamerAccess.user_id == user.id
                    )
                )
            ).scalar_one()
            or 0
        )
        db.add(StreamerEntitlement(
            user_id=user.id,
            source=EntitlementSource.ADMIN.value,
            quantity=max(1, assigned),
            status=EntitlementStatus.ACTIVE.value,
            starts_at=datetime.now(timezone.utc),
            expires_at=None,
            reason="Grandfathered from pre-billing access; no charge",
            created_by="migration",
        ))
        created += 1

    if created:
        await db.commit()
        logger.info("Grandfathered %s existing account(s) with streamer entitlements", created)
    return created


async def billing_overview(db: AsyncSession) -> dict:
    """Admin revenue snapshot. Collected revenue is kept separate from MRR."""
    from sqlalchemy import func

    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    active_subs = int(
        (
            await db.execute(
                select(func.count(Subscription.id)).where(
                    Subscription.status == SubscriptionStatus.ACTIVE.value
                )
            )
        ).scalar_one()
        or 0
    )
    past_due = int(
        (
            await db.execute(
                select(func.count(Subscription.id)).where(
                    Subscription.status == SubscriptionStatus.PAST_DUE.value
                )
            )
        ).scalar_one()
        or 0
    )
    collected = (
        await db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.status == TransactionStatus.SUCCEEDED.value,
                Transaction.created_at >= month_start,
            )
        )
    ).scalar_one() or 0

    mrr = 0
    active_rows = (
        await db.execute(
            select(Subscription).where(Subscription.status == SubscriptionStatus.ACTIVE.value)
        )
    ).scalars().all()
    for sub in active_rows:
        if sub.plan_version_id:
            version = await db.get(PlanVersion, sub.plan_version_id)
            if version is not None:
                mrr += float(version.amount)

    return {
        "active_subscriptions": active_subs,
        "past_due_subscriptions": past_due,
        "collected_this_month_ngn": float(collected),
        # Estimated, and labelled as such: it is not money in the bank.
        "estimated_mrr_ngn": round(mrr, 2),
        "currency": settings.BILLING_CURRENCY,
    }
