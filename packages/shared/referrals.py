"""
Referral programme.

Reward: two paying referrals earn one temporary streamer slot for 30 days. The
reward is written as a separate ``StreamerEntitlement`` row with an expiry, so
it can never permanently change what the customer pays for. Self-referrals and
duplicates are rejected at every entry point; a referral only becomes
``qualified`` on a verified payment, never on signup alone.
"""
from __future__ import annotations

import logging
import secrets
import string
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.enums import EntitlementSource
from packages.shared.models import Referral, ReferralCode, User

logger = logging.getLogger(__name__)

_ALPHABET = string.ascii_uppercase + string.digits


def _new_code(length: int = 8) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


async def code_for_user(db: AsyncSession, user_id: int) -> ReferralCode:
    """The user's referral code, created on first look."""
    existing = (
        await db.execute(select(ReferralCode).where(ReferralCode.user_id == user_id))
    ).scalar_one_or_none()
    if existing:
        return existing

    for _ in range(6):
        code = _new_code()
        clash = (
            await db.execute(select(ReferralCode.id).where(ReferralCode.code == code))
        ).scalar_one_or_none()
        if clash:
            continue
        row = ReferralCode(user_id=user_id, code=code)
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row
    raise RuntimeError("Could not allocate a unique referral code")


async def attach_referral(
    db: AsyncSession, *, new_user_id: int, code: str
) -> Optional[Referral]:
    """
    Record that a new account arrived through a referral code.

    Returns None when the code is unknown, the referrer is the same person, or
    the account is already tied to a referral. None of those cases raise: a bad
    code must not block a signup.
    """
    if not settings.REFERRALS_ENABLED or not code:
        return None

    owner = (
        await db.execute(select(ReferralCode).where(ReferralCode.code == code.strip().upper()))
    ).scalar_one_or_none()
    if owner is None:
        return None
    if owner.user_id == new_user_id:
        logger.info("Self-referral rejected for user %s", new_user_id)
        return None

    already = (
        await db.execute(select(Referral.id).where(Referral.referred_user_id == new_user_id))
    ).scalar_one_or_none()
    if already:
        return None

    row = Referral(
        referrer_user_id=owner.user_id,
        referred_user_id=new_user_id,
        code=owner.code,
        status="signed_up",
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def qualify_referral_on_payment(db: AsyncSession, *, paying_user_id: int) -> Optional[int]:
    """
    Mark this customer's referral as paid and award any completed reward.

    Returns the referrer's user id when a reward was granted, else None. Called
    only from verified payment handling, never from checkout return.
    """
    if not settings.REFERRALS_ENABLED:
        return None

    referral = (
        await db.execute(select(Referral).where(Referral.referred_user_id == paying_user_id))
    ).scalar_one_or_none()
    if referral is None or referral.status == "qualified":
        return None

    referral.status = "qualified"
    referral.qualified_at = datetime.now(timezone.utc)
    await db.commit()

    return await _award_if_due(db, referral.referrer_user_id)


async def _award_if_due(db: AsyncSession, referrer_user_id: int) -> Optional[int]:
    """
    Give one temporary slot per completed group of qualifying referrals.

    Progress is counted in *pairs*: with a requirement of two, the third paid
    referral starts the next pair rather than earning a second slot immediately.
    """
    required = max(1, int(settings.REFERRAL_QUALIFYING_COUNT))

    from sqlalchemy import func

    qualified = int(
        (
            await db.execute(
                select(func.count(Referral.id)).where(
                    Referral.referrer_user_id == referrer_user_id,
                    Referral.status == "qualified",
                )
            )
        ).scalar_one()
        or 0
    )

    # How many rewards have already been issued from the same source.
    from packages.shared.models import StreamerEntitlement

    existing_rewards = (
        await db.execute(
            select(StreamerEntitlement.id).where(
                StreamerEntitlement.user_id == referrer_user_id,
                StreamerEntitlement.source == EntitlementSource.REFERRAL.value,
            )
        )
    ).scalars().all()

    earned = qualified // required
    if earned <= len(existing_rewards):
        return None

    from packages.shared.billing import grant_entitlement

    expires = datetime.now(timezone.utc) + timedelta(days=max(1, int(settings.REFERRAL_REWARD_DAYS)))
    await grant_entitlement(
        db,
        user_id=referrer_user_id,
        source=EntitlementSource.REFERRAL.value,
        quantity=max(1, int(settings.REFERRAL_REWARD_SLOTS)),
        expires_at=expires,
        reason=f"Referral reward: {required} paid referral(s)",
        created_by="system",
    )
    await db.commit()
    logger.info("Referral reward granted to user %s (expires %s)", referrer_user_id, expires)
    return referrer_user_id


async def referral_progress(db: AsyncSession, user_id: int) -> dict:
    """Everything the customer-facing referral panel shows."""
    code = await code_for_user(db, user_id)
    rows = (
        await db.execute(select(Referral).where(Referral.referrer_user_id == user_id))
    ).scalars().all()

    required = max(1, int(settings.REFERRAL_QUALIFYING_COUNT))
    qualified = [r for r in rows if r.status == "qualified"]
    rewarded = len(qualified) // required
    towards_next = len(qualified) % required

    rewards = (
        await db.execute(
            select(StreamerEntitlement)
            .where(
                StreamerEntitlement.user_id == user_id,
                StreamerEntitlement.source == EntitlementSource.REFERRAL.value,
            )
            .order_by(StreamerEntitlement.id.desc())
        )
    ).scalars().all()

    return {
        "code": code.code,
        "link": f"{settings.PUBLIC_BASE_URL.rstrip('/')}/?ref={code.code}",
        "referred": len(rows),
        "qualified": len(qualified),
        "required_for_reward": required,
        "towards_next_reward": towards_next,
        "rewards_earned": rewarded,
        "reward_days": settings.REFERRAL_REWARD_DAYS,
        "rewards": [
            {
                "slots": r.quantity,
                "status": r.status,
                "starts_at": r.starts_at,
                "expires_at": r.expires_at,
            }
            for r in rewards
        ],
    }
