"""
Daily clipper analytics tests (day-by-day downloads, views, bulk zip counts, and user filtering).
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.activity import (
    CLIP_DOWNLOADED,
    CLIP_VIEWED,
    VISIT,
    get_daily_analytics,
)
from packages.shared.models import ActivityEvent, User


@pytest.mark.asyncio
async def test_daily_analytics_groups_by_day_and_clipper(db_session: AsyncSession):
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)

    u1 = User(username="clipper_a", email="a@example.com", hashed_password="x", is_admin=False, is_active=True)
    u2 = User(username="clipper_b", email="b@example.com", hashed_password="x", is_admin=False, is_active=True)
    db_session.add_all([u1, u2])
    await db_session.flush()

    db_session.add_all([
        ActivityEvent(user_id=u1.id, actor="clipper_a", action=CLIP_DOWNLOADED, created_at=now),
        ActivityEvent(
            user_id=u1.id,
            actor="clipper_a",
            action=CLIP_DOWNLOADED,
            metadata_json={"bulk": True, "clip_count": 4},
            created_at=now,
        ),
        ActivityEvent(user_id=u1.id, actor="clipper_a", action=CLIP_VIEWED, created_at=now),
        ActivityEvent(user_id=u2.id, actor="clipper_b", action=CLIP_DOWNLOADED, created_at=yesterday),
        ActivityEvent(user_id=u2.id, actor="clipper_b", action=VISIT, created_at=yesterday),
    ])
    await db_session.commit()

    res = await get_daily_analytics(db_session, days=7)
    assert res["summary"]["today_downloaded"] == 5
    assert res["summary"]["today_viewed"] == 1
    assert res["summary"]["yesterday_downloaded"] == 1
    assert res["summary"]["period_downloaded"] == 6

    by_user = {c["username"]: c for c in res["clippers"]}
    assert by_user["clipper_a"]["today_downloaded"] == 5
    assert by_user["clipper_a"]["yesterday_downloaded"] == 0
    assert by_user["clipper_b"]["yesterday_downloaded"] == 1

    # Filtering to clipper_b only
    filtered = await get_daily_analytics(db_session, days=7, user_id=u2.id)
    assert filtered["summary"]["today_downloaded"] == 0
    assert filtered["summary"]["yesterday_downloaded"] == 1
