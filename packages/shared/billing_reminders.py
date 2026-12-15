"""
Prepaid renewal reminders.

Prepaid billing only works if the customer is told in time. This sweep finds
paid periods ending soon and emails the account owner once per period, using the
existing batched notification transport (one email per recipient, not one per
streamer).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.enums import SubscriptionStatus
from packages.shared.models import Plan, PlanVersion, Subscription, User
from packages.shared.notifications import _last_sent_at, _mark_sent, render_digest_email, send_email

logger = logging.getLogger("billing_reminders")


async def send_renewal_reminders(db: AsyncSession) -> List[str]:
    """Email everyone whose paid period ends within the reminder window."""
    if not settings.RESEND_API_KEY:
        return []

    now = datetime.now(timezone.utc)
    window_end = now + timedelta(days=max(1, int(settings.PREPAID_REMINDER_DAYS)))

    rows = (
        await db.execute(
            select(Subscription, User)
            .join(User, User.id == Subscription.user_id)
            .where(
                Subscription.status == SubscriptionStatus.ACTIVE.value,
                Subscription.current_period_end.is_not(None),
                Subscription.current_period_end > now,
                Subscription.current_period_end <= window_end,
            )
        )
    ).all()

    fired: List[str] = []
    for subscription, user in rows:
        period_end = subscription.current_period_end
        if period_end is not None and period_end.tzinfo is None:
            period_end = period_end.replace(tzinfo=timezone.utc)
        key = f"renewal_reminder:{subscription.id}:{period_end.isoformat()}"

        # One reminder per subscription per period.
        if await _last_sent_at(db, key) is not None:
            continue
        email = (user.email or "").strip()
        if not email or "@" not in email:
            continue

        plan_name = "your plan"
        days_left = max(0, (period_end - now).days)
        if subscription.plan_version_id:
            version = await db.get(PlanVersion, subscription.plan_version_id)
            if version is not None:
                plan = await db.get(Plan, version.plan_id)
                if plan is not None:
                    plan_name = f"{plan.name} (NGN {version.amount:,.0f})"

        subject = f"Your Clip Studio access ends in {days_left} day{'s' if days_left != 1 else ''}"
        html = render_digest_email(
            subject,
            (
                f"Your {plan_name} period ends on "
                f"{period_end.strftime('%d %B %Y')}. There is no automatic charge — "
                "renew whenever you are ready and your streamers carry on."
            ),
            [{"name": "Renew to keep capturing", "platform": "", "live": False, "count": 0,
              "headlines": [
                  "Nothing renews by itself and you are never billed automatically.",
                  "Until you renew, your streamers keep working for the days you already paid for.",
              ]}],
            badge="RENEWAL",
        )
        if await send_email(subject, html, to=email):
            await _mark_sent(db, key, now)
            fired.append(f"{subject} -> {email}")

    return fired
