"""
Activity tracking and access-grant helpers.

Two rules this module follows:

1. Recording an event must never break the request that produced it. Every
   write goes through its own short session and swallows failures with a log
   line, so a full disk or a schema hiccup cannot turn a successful login into
   a 500.
2. Nothing here raises on a missing grant. Accounts created before grants
   existed simply have no row, which is treated as a permanent standard grant.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.database import AsyncSessionLocal
from packages.shared.models import AccessGrant, ActivityEvent, User

logger = logging.getLogger(__name__)


# Event names are dotted so they group by area in a query.
LOGIN_SUCCESS = "auth.login_success"
LOGIN_FAILED = "auth.login_failed"
LOGOUT = "auth.logout"
TRIAL_EXPIRED = "auth.trial_expired"
VISIT = "auth.visit"
GRANT_CHANGED = "admin.grant_changed"

CLIP_VIEWED = "clip.viewed"
CLIP_DOWNLOADED = "clip.downloaded"
CLIP_APPROVED = "clip.approved"
CLIP_REJECTED = "clip.rejected"
CLIP_HEADLINE_EDITED = "clip.headline_edited"
STREAMER_VIEWED = "streamer.viewed"


def _client_ip(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        # Caddy appends the real client first in the chain.
        return forwarded.split(",")[0].strip()[:64]
    if request.client:
        return (request.client.host or "")[:64] or None
    return None


def _user_agent(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    ua = request.headers.get("user-agent")
    return ua[:255] if ua else None


async def record_event(
    action: str,
    *,
    user: Optional[User] = None,
    user_id: Optional[int] = None,
    actor: Optional[str] = None,
    target_type: Optional[str] = None,
    target_id: Optional[Any] = None,
    metadata: Optional[Dict[str, Any]] = None,
    request: Optional[Request] = None,
) -> None:
    """Append one activity row. Never raises."""
    try:
        async with AsyncSessionLocal() as session:
            session.add(
                ActivityEvent(
                    user_id=user_id if user_id is not None else getattr(user, "id", None),
                    actor=(actor or getattr(user, "username", None)),
                    action=action,
                    target_type=target_type,
                    target_id=None if target_id is None else str(target_id)[:64],
                    metadata_json=metadata,
                    ip_address=_client_ip(request),
                    user_agent=_user_agent(request),
                )
            )
            await session.commit()
    except Exception:  # pragma: no cover - logging must not break the request
        logger.warning("Failed to record activity event %s", action, exc_info=True)


# Visits are recorded at most once per window so the 10-second frontend poll
# does not flood the table.
_VISIT_DEBOUNCE_MINUTES = 15


async def record_visit(
    user: User,
    request: Optional[Request] = None,
) -> None:
    """Record that the user visited the site, debounced to one row per 15 minutes."""
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=_VISIT_DEBOUNCE_MINUTES)
        async with AsyncSessionLocal() as session:
            recent = (
                await session.execute(
                    select(func.count(ActivityEvent.id)).where(
                        ActivityEvent.user_id == user.id,
                        ActivityEvent.action == VISIT,
                        ActivityEvent.created_at >= cutoff,
                    )
                )
            ).scalar_one()
            if recent:
                return
            session.add(
                ActivityEvent(
                    user_id=user.id,
                    actor=user.username,
                    action=VISIT,
                    ip_address=_client_ip(request),
                    user_agent=_user_agent(request),
                )
            )
            await session.commit()
    except Exception:  # pragma: no cover
        logger.warning("Failed to record visit for user %s", getattr(user, "id", "?"), exc_info=True)


async def get_active_grant(db: AsyncSession, user_id: int) -> Optional[AccessGrant]:
    """Newest unrevoked grant for a user, or None for legacy accounts."""
    return (
        await db.execute(
            select(AccessGrant)
            .where(AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None))
            .order_by(AccessGrant.created_at.desc(), AccessGrant.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def get_active_grants(
    db: AsyncSession, user_ids: Iterable[int]
) -> Dict[int, AccessGrant]:
    """Newest unrevoked grant per user, in one query."""
    ids = [uid for uid in user_ids if uid is not None]
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(AccessGrant)
            .where(AccessGrant.user_id.in_(ids), AccessGrant.revoked_at.is_(None))
            .order_by(AccessGrant.created_at.asc(), AccessGrant.id.asc())
        )
    ).scalars().all()
    latest: Dict[int, AccessGrant] = {}
    for grant in rows:
        latest[grant.user_id] = grant
    return latest


def grant_is_expired(grant: Optional[AccessGrant], now: Optional[datetime] = None) -> bool:
    if not grant or not grant.expires_at:
        return False
    now = now or datetime.now(timezone.utc)
    expires = grant.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= now


def serialize_grant(grant: Optional[AccessGrant]) -> Dict[str, Any]:
    """Shape a grant for the admin API without leaking internals."""
    if not grant:
        return {
            "access_type": "standard",
            "access_expires_at": None,
            "access_seconds_remaining": None,
            "access_expired": False,
            "access_note": None,
        }
    now = datetime.now(timezone.utc)
    expires = grant.expires_at
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    remaining = int((expires - now).total_seconds()) if expires else None
    return {
        "access_type": grant.access_type,
        "access_expires_at": expires,
        "access_seconds_remaining": remaining,
        "access_expired": grant_is_expired(grant, now),
        "access_note": grant.note,
    }


async def replace_grant(
    db: AsyncSession,
    *,
    user_id: int,
    access_type: str,
    expires_at: Optional[datetime],
    created_by: Optional[str],
    note: Optional[str] = None,
) -> AccessGrant:
    """
    Revoke any open grant and insert a new one.

    History is kept on purpose: revoking rather than updating means the admin
    view can always explain why somebody lost access.
    """
    now = datetime.now(timezone.utc)
    open_grants = (
        await db.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == user_id, AccessGrant.revoked_at.is_(None)
            )
        )
    ).scalars().all()
    for grant in open_grants:
        grant.revoked_at = now

    grant = AccessGrant(
        user_id=user_id,
        access_type=access_type,
        starts_at=now,
        expires_at=expires_at,
        created_by=created_by,
        note=note,
    )
    db.add(grant)
    await db.flush()
    return grant


def trial_expiry(hours: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=hours)


async def summarize_activity(
    db: AsyncSession, user_ids: Iterable[int]
) -> Dict[int, Dict[str, Any]]:
    """
    Fold activity rows into one summary per user.

    One grouped query rather than one query per user, so the admin list stays a
    single round trip no matter how many clippers there are.
    """
    ids = [uid for uid in user_ids if uid is not None]
    if not ids:
        return {}

    rows = (
        await db.execute(
            select(
                ActivityEvent.user_id,
                ActivityEvent.action,
                func.max(ActivityEvent.created_at),
                func.count(ActivityEvent.id),
            )
            .where(ActivityEvent.user_id.in_(ids))
            .group_by(ActivityEvent.user_id, ActivityEvent.action)
        )
    ).all()

    summary: Dict[int, Dict[str, Any]] = {}
    for user_id, action, last_at, count in rows:
        entry = summary.setdefault(
            user_id,
            {
                "last_seen_at": None,
                "last_login_at": None,
                "clips_downloaded": 0,
                "clips_viewed": 0,
                "login_count": 0,
            },
        )

        if action == VISIT:
            # Visit events are the primary "last seen" signal.
            if last_at and (entry["last_seen_at"] is None or last_at > entry["last_seen_at"]):
                entry["last_seen_at"] = last_at
        elif action == LOGIN_SUCCESS:
            entry["last_login_at"] = last_at
            entry["login_count"] += count
            # Fall back to login for accounts that existed before visit tracking.
            if entry["last_seen_at"] is None:
                entry["last_seen_at"] = last_at
        elif action == CLIP_DOWNLOADED:
            entry["clips_downloaded"] += count
        elif action == CLIP_VIEWED:
            entry["clips_viewed"] += count

    return summary
