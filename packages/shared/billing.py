"""
Streamer entitlements: how many streamers a customer may be assigned.

The effective allowance is always *calculated* from active entitlement rows:

    plan slots + paid add-on slots + referral rewards + admin grants

It is never stored as a number on the user or the plan, because a temporary
reward must be able to expire without touching the paid subscription. This
module is the only place that answers "how many can this customer have?".
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.enums import EntitlementStatus, EntitlementSource
from packages.shared.models import StreamerEntitlement

logger = logging.getLogger(__name__)


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def entitlement_is_active(row: StreamerEntitlement, now: Optional[datetime] = None) -> bool:
    """True when this row currently contributes slots."""
    now = now or datetime.now(timezone.utc)
    if row.status != EntitlementStatus.ACTIVE.value:
        return False
    starts = _utc(row.starts_at)
    if starts is not None and starts > now:
        return False
    expires = _utc(row.expires_at)
    if expires is not None and expires <= now:
        return False
    return True


async def active_entitlements(
    db: AsyncSession, user_id: int, now: Optional[datetime] = None
) -> list[StreamerEntitlement]:
    """Every entitlement row for a user that currently counts."""
    now = now or datetime.now(timezone.utc)
    rows = (
        await db.execute(
            select(StreamerEntitlement).where(
                StreamerEntitlement.user_id == user_id,
                StreamerEntitlement.status == EntitlementStatus.ACTIVE.value,
            ).order_by(StreamerEntitlement.id.asc())
        )
    ).scalars().all()
    return [row for row in rows if entitlement_is_active(row, now)]


async def allowance_for_user(
    db: AsyncSession, user_id: int, now: Optional[datetime] = None
) -> int:
    """
    Total streamer slots this user may hold.

    Returns 0 when the user has no entitlements at all, which is the correct
    answer for a brand-new account that has not paid and was not granted access.
    """
    rows = await active_entitlements(db, user_id, now)
    return sum(max(0, int(row.quantity or 0)) for row in rows)


async def allowance_breakdown(
    db: AsyncSession, user_id: int, now: Optional[datetime] = None
) -> dict:
    """Allowance grouped by source, for dashboards and admin views."""
    rows = await active_entitlements(db, user_id, now)
    by_source: dict = {}
    for row in rows:
        by_source[row.source] = by_source.get(row.source, 0) + max(0, int(row.quantity or 0))
    return {
        "included_plan": by_source.get(EntitlementSource.PLAN.value, 0),
        "paid_addon": by_source.get(EntitlementSource.PAID_ADDON.value, 0),
        "referral": by_source.get(EntitlementSource.REFERRAL.value, 0),
        "admin": by_source.get(EntitlementSource.ADMIN.value, 0),
        "trial": by_source.get(EntitlementSource.TRIAL.value, 0),
        "total": sum(by_source.values()),
    }


async def assigned_streamer_count(db: AsyncSession, user_id: int) -> int:
    """Distinct creators assigned to this user.

    Same-name channels across platforms count as one creator / one plan slot.
    """
    from packages.shared.streamer_catalog import assigned_creator_groups

    return len(await assigned_creator_groups(db, user_id))


async def grant_entitlement(
    db: AsyncSession,
    *,
    user_id: int,
    source: str,
    quantity: int = 1,
    subscription_id: Optional[int] = None,
    expires_at: Optional[datetime] = None,
    reason: Optional[str] = None,
    created_by: Optional[str] = None,
    status: str = EntitlementStatus.ACTIVE.value,
) -> StreamerEntitlement:
    row = StreamerEntitlement(
        user_id=user_id,
        subscription_id=subscription_id,
        source=source,
        quantity=max(0, int(quantity)),
        status=status,
        starts_at=datetime.now(timezone.utc),
        expires_at=expires_at,
        reason=reason,
        created_by=created_by,
    )
    db.add(row)
    await db.flush()
    return row


async def expire_due_entitlements(db: AsyncSession) -> int:
    """
    Mark time-limited entitlements as expired once their date passes.

    Used by the worker so dashboards read correctly even if nothing else runs.
    Access enforcement does not depend on this: entitlement_is_active already
    ignores expired rows.
    """
    now = datetime.now(timezone.utc)
    rows = (
        await db.execute(
            select(StreamerEntitlement).where(
                StreamerEntitlement.status == EntitlementStatus.ACTIVE.value,
                StreamerEntitlement.expires_at.is_not(None),
                StreamerEntitlement.expires_at <= now,
            )
        )
    ).scalars().all()
    for row in rows:
        row.status = EntitlementStatus.EXPIRED.value
    if rows:
        await db.commit()
        logger.info("Expired %d streamer entitlement(s)", len(rows))
    return len(rows)


async def allowance_guard_reason(
    db: AsyncSession, user_id: int, requested_streamer_ids: list[int]
) -> Optional[str]:
    """
    Why an assignment would exceed the customer's allowance, or None if allowed.

    Only *newly added* streamers count against the ceiling, so re-saving an
    unchanged assignment never fails. Streamers already assigned remain usable
    even if an entitlement later expires — access is never pulled away abruptly.

    The ceiling binds accounts that are on a subscription or have an active
    entitlement (a trial gets one slot). Legacy admin-provisioned accounts with
    no subscription and no entitlement rows stay unlimited, so account creation
    by an admin is never blocked.

    Streamers are counted by creator name: the same creator on TikTok and Twitch
    is one slot.
    """
    from packages.shared.enums import SubscriptionStatus
    from packages.shared.models import Streamer, Subscription, UserStreamerAccess
    from packages.shared.streamer_catalog import group_streamers_by_creator

    subscription = (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user_id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    on_subscription = subscription is not None and subscription.status in (
        SubscriptionStatus.ACTIVE.value,
        SubscriptionStatus.PAST_DUE.value,
    )
    active_rows = await active_entitlements(db, user_id)
    # Legacy admin-provisioned accounts only hold admin-source entitlement rows
    # and no subscription; they stay uncapped as before.
    counts_toward_ceiling = on_subscription or any(
        row.source != EntitlementSource.ADMIN.value for row in active_rows
    )
    if not counts_toward_ceiling:
        return None

    current_ids = set(
        (
            await db.execute(
                select(UserStreamerAccess.streamer_id).where(
                    UserStreamerAccess.user_id == user_id
                )
            )
        ).scalars().all()
    )
    requested = set(requested_streamer_ids)
    if not (requested - current_ids):
        return None

    # Group both sides by creator name so cross-platform channels share a slot.
    all_ids = current_ids | requested
    streamers = (
        await db.execute(select(Streamer).where(Streamer.id.in_(all_ids)))
    ).scalars().all() if all_ids else []
    by_id = {s.id: s for s in streamers}
    current_keys = {
        group_key
        for group_key in group_streamers_by_creator(s for i, s in by_id.items() if i in current_ids)
    }
    requested_keys = set(group_streamers_by_creator(by_id[i] for i in requested if i in by_id).keys())
    if requested_keys <= current_keys:
        return None

    allowance = await allowance_for_user(db, user_id)
    if not allowance:
        return (
            "This subscription has no active streamer allowance. Add a streamer "
            "slot or ask an administrator to grant one."
        )
    if len(requested_keys) > allowance:
        return (
            f"This plan allows {allowance} streamer(s); the change would leave "
            f"{len(requested_keys)} assigned. Add a streamer slot or remove another streamer first."
        )
    return None

def recurring_plans_sellable() -> bool:
    """
    Whether naira recurring billing is available from the provider.

    Verified against the live sandbox on 2026-12-15: creating a checkout for a
    recurring NGN product returns
    ``403 NGN_SUBSCRIPTIONS_NOT_AVAILABLE ("NGN subscriptions are not available
    right now")``, while a one-time NGN checkout succeeds. Until Bachs enables
    naira recurrence, a monthly plan cannot be sold and the UI must not imply
    that it can.
    """
    from packages.shared.config import settings

    return bool(settings.BILLING_NGN_RECURRING_ENABLED)
