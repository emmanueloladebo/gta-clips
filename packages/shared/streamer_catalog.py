"""
Streamer catalogue, creator grouping, and replacement quota helpers.

A creator can be live on TikTok and Twitch at the same time. Both channels are
separate ``Streamer`` rows, but they belong to one creator: they count as one
plan slot and one monthly replacement. Grouping is by normalised display name,
which is how the admin catalogue names the creator.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.models import (
    PlanVersion,
    Streamer,
    StreamerChange,
    Subscription,
)

DEFAULT_MONTHLY_REPLACEMENTS = 2


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def creator_key(name: Optional[str], fallback_id: Optional[int] = None) -> str:
    """Stable grouping key: lower-case alphanumerics only."""
    cleaned = re.sub(r"[^a-z0-9]+", "", (name or "").lower())
    if cleaned:
        return cleaned[:128]
    return f"streamer{fallback_id}" if fallback_id is not None else "unknown"


def streamer_creator_key(streamer: Streamer) -> str:
    return creator_key(streamer.display_name, streamer.id)


def group_streamers_by_creator(streamers: Iterable[Streamer]) -> Dict[str, List[Streamer]]:
    groups: Dict[str, List[Streamer]] = {}
    for streamer in streamers:
        groups.setdefault(streamer_creator_key(streamer), []).append(streamer)
    return groups


async def all_catalog_streamers(db: AsyncSession) -> List[Streamer]:
    return list(
        (await db.execute(select(Streamer).order_by(Streamer.display_name.asc(), Streamer.id.asc())))
        .scalars()
        .all()
    )


async def catalog_groups(db: AsyncSession, query: str = "") -> List[Dict[str, Any]]:
    """Every admin-added creator, grouped and optionally filtered by search text."""
    streamers = await all_catalog_streamers(db)
    groups = group_streamers_by_creator(streamers)
    needle = (query or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for key, rows in groups.items():
        haystack = " ".join(
            [key]
            + [r.display_name.lower() for r in rows]
            + [r.channel_id.lower() for r in rows]
            + [r.platform.lower() for r in rows]
        )
        if needle and needle not in haystack:
            continue
        rows_sorted = sorted(rows, key=lambda r: (r.platform, r.id))
        display_name = rows_sorted[0].display_name
        avatar = next((r.avatar_url for r in rows_sorted if r.avatar_url), None)
        out.append({
            "creator_key": key,
            "display_name": display_name,
            "avatar_url": avatar,
            "platforms": sorted({(r.platform or "").lower() for r in rows_sorted if r.platform}),
            "channels": [
                {
                    "id": r.id,
                    "platform": r.platform,
                    "channel_id": r.channel_id,
                    "channel_url": r.channel_url,
                    "display_name": r.display_name,
                    "live_status": r.live_status,
                    "is_monitored": r.is_monitored,
                }
                for r in rows_sorted
            ],
            "streamer_ids": [r.id for r in rows_sorted],
            "is_live": any((r.live_status or "") == "live" for r in rows_sorted),
        })
    out.sort(key=lambda g: g["display_name"].lower())
    return out


async def assigned_streamers(db: AsyncSession, user_id: int) -> List[Streamer]:
    from packages.shared.models import UserStreamerAccess

    rows = (
        await db.execute(
            select(Streamer)
            .join(UserStreamerAccess, UserStreamerAccess.streamer_id == Streamer.id)
            .where(UserStreamerAccess.user_id == user_id)
            .order_by(Streamer.id.asc())
        )
    ).scalars().all()
    return list(rows)


async def assigned_creator_groups(db: AsyncSession, user_id: int) -> Dict[str, List[Streamer]]:
    return group_streamers_by_creator(await assigned_streamers(db, user_id))


def _month_window(now: datetime) -> tuple[datetime, datetime]:
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


async def latest_subscription(db: AsyncSession, user_id: int) -> Optional[Subscription]:
    return (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user_id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def replacement_window(
    db: AsyncSession, user_id: int, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """The current replacement period, its limit, and how many were used."""
    now = now or datetime.now(timezone.utc)
    subscription = await latest_subscription(db, user_id)
    limit = DEFAULT_MONTHLY_REPLACEMENTS
    period = "month"
    start, end = _month_window(now)

    plan_version = None
    if subscription is not None and subscription.plan_version_id:
        plan_version = await db.get(PlanVersion, subscription.plan_version_id)
        if plan_version is not None:
            limit = max(0, int(plan_version.streamer_changes_per_month or 0))

    if (
        subscription is not None
        and subscription.status in ("active", "past_due")
        and subscription.current_period_start
        and subscription.current_period_end
    ):
        sub_start = _utc(subscription.current_period_start)
        sub_end = _utc(subscription.current_period_end)
        if sub_start and sub_end and sub_end > now:
            start, end = sub_start, sub_end
            period = "subscription"

    used_rows = (
        await db.execute(
            select(StreamerChange).where(
                StreamerChange.user_id == user_id,
                StreamerChange.counts_as_replacement.is_(True),
                StreamerChange.created_at >= start,
                StreamerChange.created_at < end,
            )
        )
    ).scalars().all()
    used = len(used_rows)
    return {
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
        "period": period,
        "period_start": start,
        "period_end": end,
        "subscription_id": subscription.id if subscription else None,
    }


async def record_streamer_change(
    db: AsyncSession,
    *,
    user_id: int,
    action: str,
    old_keys: Optional[Iterable[str]] = None,
    new_keys: Optional[Iterable[str]] = None,
    old_streamer_ids: Optional[Iterable[int]] = None,
    new_streamer_ids: Optional[Iterable[int]] = None,
    source: str = "self",
    counts_as_replacement: bool = False,
    created_by: Optional[str] = None,
) -> StreamerChange:
    subscription = await latest_subscription(db, user_id)
    row = StreamerChange(
        user_id=user_id,
        subscription_id=subscription.id if subscription else None,
        action=action,
        old_creator_key=",".join(sorted(set(old_keys or [])))[:128] or None,
        new_creator_key=",".join(sorted(set(new_keys or [])))[:128] or None,
        old_streamer_ids_json=sorted(set(old_streamer_ids or [])),
        new_streamer_ids_json=sorted(set(new_streamer_ids or [])),
        source=source,
        counts_as_replacement=counts_as_replacement,
        created_by=created_by,
    )
    db.add(row)
    await db.flush()
    return row
