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
DEVICE_BLOCKED = "auth.device_blocked"
DEVICE_REVOKED = "admin.device_revoked"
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


async def get_daily_analytics(
    db: AsyncSession,
    days: int = 14,
    user_id: Optional[int] = None,
    tz_offset_minutes: int = 0,
) -> Dict[str, Any]:
    """
    Day-by-day clipper analytics over the last `days` days (localised by `tz_offset_minutes`,
    which matches JS `new Date().getTimezoneOffset()`, i.e. UTC - local in minutes).
    """
    from datetime import timedelta, timezone

    days = max(1, min(int(days), 90))
    offset = timedelta(minutes=-int(tz_offset_minutes or 0))
    now_local = datetime.now(timezone.utc) + offset
    today_date = now_local.date()
    yesterday_date = today_date - timedelta(days=1)
    start_date = today_date - timedelta(days=days - 1)
    # Query slightly wider in UTC to cover timezone shifts cleanly.
    query_since_utc = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc) - timedelta(hours=24)

    users_stmt = select(User).order_by(User.is_admin.asc(), User.username.asc())
    if user_id is not None:
        users_stmt = users_stmt.where(User.id == user_id)
    users = (await db.execute(users_stmt)).scalars().all()
    user_map = {u.id: u for u in users}

    ev_stmt = (
        select(ActivityEvent)
        .where(
            ActivityEvent.created_at >= query_since_utc,
            ActivityEvent.user_id.isnot(None),
        )
        .order_by(ActivityEvent.created_at.asc())
    )
    if user_id is not None:
        ev_stmt = ev_stmt.where(ActivityEvent.user_id == user_id)
    events = (await db.execute(ev_stmt)).scalars().all()

    date_keys = [(start_date + timedelta(days=i)).isoformat() for i in range(days)]
    daily_totals: Dict[str, Dict[str, Any]] = {
        d: {
            "date": d,
            "clips_downloaded": 0,
            "clips_viewed": 0,
            "visits": 0,
            "logins": 0,
            "active_users": set(),
        }
        for d in date_keys
    }

    per_user_daily: Dict[int, Dict[str, Dict[str, int]]] = {}
    per_user_last_seen: Dict[int, datetime] = {}

    for ev in events:
        uid = ev.user_id
        if uid is None or uid not in user_map:
            continue
        ts = ev.created_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        local_day = (ts + offset).date().isoformat()
        if local_day not in daily_totals:
            continue

        if uid not in per_user_last_seen or ts > per_user_last_seen[uid]:
            per_user_last_seen[uid] = ts

        u_days = per_user_daily.setdefault(uid, {})
        u_day = u_days.setdefault(local_day, {"clips_downloaded": 0, "clips_viewed": 0, "visits": 0, "logins": 0})
        d_bucket = daily_totals[local_day]
        d_bucket["active_users"].add(uid)

        meta = ev.metadata_json if isinstance(ev.metadata_json, dict) else {}
        if ev.action == CLIP_DOWNLOADED:
            qty = int(meta.get("clip_count") or 1) if meta.get("bulk") else 1
            qty = max(1, qty)
            d_bucket["clips_downloaded"] += qty
            u_day["clips_downloaded"] += qty
        elif ev.action == CLIP_VIEWED:
            d_bucket["clips_viewed"] += 1
            u_day["clips_viewed"] += 1
        elif ev.action == VISIT:
            d_bucket["visits"] += 1
            u_day["visits"] += 1
        elif ev.action == LOGIN_SUCCESS:
            d_bucket["logins"] += 1
            u_day["logins"] += 1

    today_str = today_date.isoformat()
    yesterday_str = yesterday_date.isoformat()

    daily_series = [
        {
            "date": d["date"],
            "clips_downloaded": d["clips_downloaded"],
            "clips_viewed": d["clips_viewed"],
            "visits": d["visits"],
            "logins": d["logins"],
            "active_clippers": len(d["active_users"]),
        }
        for d in daily_totals.values()
    ]

    clippers_out = []
    for u in users:
        u_days = per_user_daily.get(u.id, {})
        t_day = u_days.get(today_str, {})
        y_day = u_days.get(yesterday_str, {})
        clippers_out.append({
            "user_id": u.id,
            "username": u.username,
            "email": u.email,
            "is_admin": u.is_admin,
            "is_active": u.is_active,
            "today_downloaded": t_day.get("clips_downloaded", 0),
            "today_viewed": t_day.get("clips_viewed", 0),
            "yesterday_downloaded": y_day.get("clips_downloaded", 0),
            "yesterday_viewed": y_day.get("clips_viewed", 0),
            "period_downloaded": sum(v["clips_downloaded"] for v in u_days.values()),
            "period_viewed": sum(v["clips_viewed"] for v in u_days.values()),
            "period_visits": sum(v["visits"] for v in u_days.values()),
            "last_seen_at": per_user_last_seen.get(u.id).isoformat() if per_user_last_seen.get(u.id) else None,
        })

    # Sort non-admin clippers by period downloads desc, then views desc
    clippers_out.sort(key=lambda c: (c["is_admin"], -c["period_downloaded"], -c["period_viewed"], c["username"]))

    today_bucket = daily_totals.get(today_str, {})
    yesterday_bucket = daily_totals.get(yesterday_str, {})
    return {
        "days": days,
        "today": today_str,
        "yesterday": yesterday_str,
        "summary": {
            "today_downloaded": today_bucket.get("clips_downloaded", 0),
            "today_viewed": today_bucket.get("clips_viewed", 0),
            "today_active_clippers": len(today_bucket.get("active_users", set())),
            "yesterday_downloaded": yesterday_bucket.get("clips_downloaded", 0),
            "yesterday_viewed": yesterday_bucket.get("clips_viewed", 0),
            "period_downloaded": sum(d["clips_downloaded"] for d in daily_series),
            "period_viewed": sum(d["clips_viewed"] for d in daily_series),
            "total_clippers": sum(1 for u in users if not u.is_admin),
        },
        "daily": daily_series,
        "clippers": clippers_out,
    }
