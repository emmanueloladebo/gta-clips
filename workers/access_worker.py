"""
Trial expiry sweep.

Enforcement already happens at login and on every authenticated request, so a
user with a lapsed grant is blocked even if this sweep never runs. This exists
so the stored state is also correct: ``is_active`` flips to false and the reason
is written down, which is what the admin list and the audit trail read.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.activity import TRIAL_EXPIRED, record_event
from packages.shared.models import AccessGrant, AuditEvent, User

logger = logging.getLogger(__name__)


async def expire_due_grants(db: AsyncSession) -> List[Dict[str, str]]:
    """Deactivate every user whose open grant has run out. Idempotent."""
    now = datetime.now(timezone.utc)

    rows = (
        await db.execute(
            select(AccessGrant, User)
            .join(User, User.id == AccessGrant.user_id)
            .where(
                AccessGrant.revoked_at.is_(None),
                AccessGrant.expires_at.is_not(None),
                AccessGrant.expires_at <= now,
                User.is_active.is_(True),
            )
        )
    ).all()

    expired: List[Dict[str, str]] = []
    for grant, user in rows:
        user.is_active = False
        db.add(
            AuditEvent(
                actor="system",
                action="trial_expired",
                target_type="user",
                target_id=str(user.id),
                details_json={
                    "username": user.username,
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
        logger.info("Deactivated %d expired trial account(s)", len(expired))

    return expired
