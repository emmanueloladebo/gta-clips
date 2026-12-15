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
        "total": sum(by_source.values()),
    }


async def assigned_streamer_count(db: AsyncSession, user_id: int) -> int:
    from packages.shared.models import UserStreamerAccess

    return int(
        (
            await db.execute(
                select(func.count(UserStreamerAccess.id)).where(
                    UserStreamerAccess.user_id == user_id
                )
            )
        ).scalar_one()
        or 0
    )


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

    The ceiling only binds accounts that are actually on a subscription. An
    admin-provisioned account or a trial has no plan to exceed, and the admin is
    the authority for how many streamers it gets; blocking those would break
    account creation.
    """
    from packages.shared.enums import SubscriptionStatus
    from packages.shared.models import Subscription, UserStreamerAccess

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
    if subscription.status not in (
        SubscriptionStatus.ACTIVE.value,
        SubscriptionStatus.PAST_DUE.value,
    ):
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
    added = set(requested_streamer_ids) - current_ids
    if not added:
        return None

    allowance = await allowance_for_user(db, user_id)
    if not allowance:
        return (
            "This subscription has no active streamer allowance. Add a streamer "
            "slot or ask an administrator to grant one."
        )
    # Only count assignments that survive the change, so removing some and
    # adding others in the same save is judged on the final set.
    projected = len(set(requested_streamer_ids))
    if projected > allowance:
        return (
            f"This plan allows {allowance} streamer(s); the change would leave "
            f"{projected} assigned. Add a streamer slot or remove another streamer first."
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
