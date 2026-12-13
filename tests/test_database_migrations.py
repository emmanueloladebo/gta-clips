"""One-time data migrations: existing streamers pick up the new defaults."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
import pytest

from packages.shared.database import _apply_data_migrations
from packages.shared.models import Base, Streamer


@pytest.mark.asyncio
async def test_default_switch_migration_moves_every_twitch_streamer_once():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    Session = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with Session() as db:
            db.add_all([
                Streamer(platform="twitch", channel_id="a", channel_url="https://twitch.tv/a", display_name="A"),
                Streamer(platform="twitch", channel_id="b", channel_url="https://twitch.tv/b", display_name="B"),
                Streamer(platform="tiktok", channel_id="c", channel_url="https://www.tiktok.com/@c", display_name="C"),
            ])
            await db.commit()

        async with engine.begin() as conn:
            await conn.run_sync(_apply_data_migrations)

        async with Session() as db:
            rows = (await db.execute(select(Streamer).order_by(Streamer.id))).scalars().all()
            assert [(row.platform, row.clip_layout) for row in rows] == [
                ("twitch", "switch_default"),
                ("twitch", "switch_default"),
                ("tiktok", "square"),
            ]

            # An explicit change after the migration must survive the next boot.
            rows[0].clip_layout = "punch_in"
            await db.commit()

        async with engine.begin() as conn:
            await conn.run_sync(_apply_data_migrations)

        async with Session() as db:
            rows = (await db.execute(select(Streamer).order_by(Streamer.id))).scalars().all()
            assert rows[0].clip_layout == "punch_in"
    finally:
        await engine.dispose()
