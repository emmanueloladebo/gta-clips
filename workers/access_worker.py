"""
Trial expiry sweep.

Expired grants lock streamers, clips and downloads, but the account stays
``is_active`` so the clipper can still sign in and open the billing page to pay.
This sweep records the transition once (audit + activity event) so the admin
list and audit trail show it without repeatedly writing the same row.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.activity import TRIAL_EXPIRED, record_event
from packages.shared.models import AccessGrant, AuditEvent, SystemConfig, User

logger = logging.getLogger(__name__)


async def expire_due_grants(db: AsyncSession) -> List[Dict[str, str]]:
    """Record every grant whose date has passed. Idempotent."""
    now = datetime.now(timezone.utc)

    rows = (
        await db.execute(
            select(AccessGrant, User)
            .join(User, User.id == AccessGrant.user_id)
            .where(
                AccessGrant.revoked_at.is_(None),
                AccessGrant.expires_at.is_not(None),
                AccessGrant.expires_at <= now,
            )
        )
    ).all()

    expired: List[Dict[str, str]] = []
    for grant, user in rows:
        marker = f"grant_expired_notified:{grant.id}"
        already = (
            await db.execute(select(SystemConfig.key).where(SystemConfig.key == marker))
        ).scalar_one_or_none()
        if already:
            continue

        # Older builds set is_active=False on expiry, which blocked sign-in
        # entirely. Reactivate only when that was the last admin action on the
        # account (an explicit admin pause must stay paused).
        if not user.is_active and not user.is_admin:
            last = (
                await db.execute(
                    select(AuditEvent.action)
                    .where(
                        AuditEvent.target_type == "user",
                        AuditEvent.target_id == str(user.id),
                        AuditEvent.action.in_(("trial_expired", "update_clipper_user")),
                    )
                    .order_by(AuditEvent.timestamp.desc(), AuditEvent.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if last in (None, "trial_expired"):
                user.is_active = True

        db.add(SystemConfig(key=marker, value=now.isoformat()))
        db.add(
            AuditEvent(
                actor="system",
                action="trial_expired",
                target_type="user",
                target_id=str(user.id),
                details_json={
                    "username": user.username,
                    "grant_id": grant.id,
                    "access_type": grant.access_type,
                    "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
                },
            )
        )
        expired.append({"user_id": str(user.id), "username": user.username})

    if expired:
        await db.commit()
        for row in expired:
            await record_event(
                TRIAL_EXPIRED,
                user_id=int(row["user_id"]),
                actor=row["username"],
                target_type="user",
                target_id=row["user_id"],
                metadata={"reason": "grant_expired"},
            )
        logger.info("Recorded %d expired grant(s)", len(expired))

    return expired


async def send_trial_expiry_reminders(db: AsyncSession) -> List[str]:
    """
    Send one-time countdown reminders before a trial ends:
    - 12 hours left
    - 6 hours left
    - 30 minutes left

    Each milestone is recorded in system_configs so it is sent at most once per
    grant (no spam).
    """
    from datetime import timedelta

    from packages.shared.notifications import (
        _deliverable,
        _last_sent_at,
        _mark_sent,
        render_email,
        send_email,
    )

    now = datetime.now(timezone.utc)
    milestones = [
        ("30m", timedelta(minutes=30), timedelta(seconds=0), "Your trial ends in 30 minutes", "#ef4444"),
        ("6h", timedelta(hours=6), timedelta(minutes=30), "Your trial ends in 6 hours", "#f59e0b"),
        ("12h", timedelta(hours=12), timedelta(hours=6), "Your trial ends in 12 hours", "#3b82f6"),
    ]

    rows = (
        await db.execute(
            select(AccessGrant, User)
            .join(User, User.id == AccessGrant.user_id)
            .where(
                AccessGrant.revoked_at.is_(None),
                AccessGrant.access_type == "trial",
                AccessGrant.expires_at.is_not(None),
                AccessGrant.expires_at > now,
                AccessGrant.expires_at <= now + timedelta(hours=12),
                User.is_active.is_(True),
            )
        )
    ).all()

    sent_list: List[str] = []
    for grant, user in rows:
        if not _deliverable(user.email):
            continue
        expires_at = grant.expires_at
        if expires_at is None:
            continue
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        remaining = expires_at - now

        for tag, upper, lower, subject, accent in milestones:
            if not (lower < remaining <= upper):
                continue
            dedupe_key = f"trial_warn:{grant.id}:{tag}"
            if await _last_sent_at(db, dedupe_key) is not None:
                break
            mins_left = max(1, int(remaining.total_seconds() // 60))
            time_str = f"{mins_left} minutes" if mins_left < 90 else f"about {round(mins_left / 60, 1)} hours"
            html = render_email(
                subject,
                f"Hi {user.username}, just a quick heads-up that your Klypa trial wraps up in {time_str}. "
                "Download any clips you still need, or reach out to keep your access active.",
                details=[
                    ("Account", user.username),
                    ("Time left", time_str),
                    ("Ends at (UTC)", expires_at.strftime("%b %d, %Y · %H:%M UTC")),
                ],
                accent=accent,
                badge="TRIAL ENDING",
            )
            if await send_email(subject, html, to=user.email):
                await _mark_sent(db, dedupe_key, now)
                sent_list.append(f"{tag}:{user.email}")
            break

    return sent_list


async def expire_due_billing(db: AsyncSession) -> List[str]:
    """
    Billing housekeeping that must not be forgotten between worker restarts:
    time-limited entitlements (referral rewards) lapse, and a subscription whose
    grace period has passed is marked expired.

    Access for a *paid period* is never cut early: the sweep only touches
    subscriptions already past their period end plus the grace window.
    """
    from datetime import timedelta

    from packages.shared.billing import expire_due_entitlements
    from packages.shared.config import settings
    from packages.shared.enums import SubscriptionStatus
    from packages.shared.models import Subscription

    touched: List[str] = []

    await expire_due_entitlements(db)

    now = datetime.now(timezone.utc)
    grace = timedelta(days=max(0, int(settings.BILLING_GRACE_DAYS)))
    rows = (
        await db.execute(
            select(Subscription).where(
                Subscription.status.in_(
                    [SubscriptionStatus.ACTIVE.value, SubscriptionStatus.PAST_DUE.value]
                ),
                Subscription.current_period_end.is_not(None),
            )
        )
    ).scalars().all()

    for subscription in rows:
        period_end = subscription.current_period_end
        if period_end is not None and period_end.tzinfo is None:
            period_end = period_end.replace(tzinfo=timezone.utc)
        if period_end is None or now <= period_end + grace:
            continue
        subscription.status = SubscriptionStatus.EXPIRED.value
        touched.append(str(subscription.user_id))

    if touched:
        await db.commit()
        logger.info("Expired %d subscription(s) past grace", len(touched))
    return touched
