"""
Async Database Session & Engine Configuration.
"""
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

from packages.shared.config import settings
from packages.shared.models import Base

# Configure database engine based on DATABASE_URL
database_url = settings.DATABASE_URL

# For SQLite, ensure directory exists
if "sqlite" in database_url:
    connect_args = {"check_same_thread": False}
    engine = create_async_engine(
        database_url,
        echo=settings.DEBUG,
        connect_args=connect_args,
    )
else:
    engine = create_async_engine(
        database_url,
        echo=settings.DEBUG,
        pool_pre_ping=True,
    )

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)


async def init_db() -> None:
    """Initialize database tables and apply lightweight column upgrades."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if "sqlite" in database_url:
            await conn.run_sync(_ensure_sqlite_streamer_columns)
        else:
            await conn.run_sync(_ensure_postgres_streamer_columns)
        await conn.run_sync(_apply_data_migrations)


def _ensure_sqlite_streamer_columns(conn) -> None:
    """Add columns introduced after the initial schema to existing SQLite DBs."""
    existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(streamers)").fetchall()}
    if existing:
        if "clip_layout" not in existing:
            conn.exec_driver_sql("ALTER TABLE streamers ADD COLUMN clip_layout VARCHAR(32) DEFAULT 'square'")
        if "content_focus" not in existing:
            conn.exec_driver_sql("ALTER TABLE streamers ADD COLUMN content_focus VARCHAR(255)")
        if "gender" not in existing:
            conn.exec_driver_sql("ALTER TABLE streamers ADD COLUMN gender VARCHAR(16) DEFAULT 'auto'")

    clip_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(clips)").fetchall()}
    if clip_existing:
        if "clip_layout" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN clip_layout VARCHAR(32) DEFAULT 'square'")
        if "edit_style" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN edit_style VARCHAR(32)")
        if "context_summary" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN context_summary TEXT")
        if "score" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN score FLOAT")
        if "excitement_score" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN excitement_score FLOAT")
        if "clarity_score" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN clarity_score FLOAT")
        if "battle_id" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN battle_id INTEGER")
        if "clip_start_epoch" not in clip_existing:
            conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN clip_start_epoch FLOAT")
        conn.exec_driver_sql(
            "UPDATE clips SET "
            "score = (SELECT score FROM candidates WHERE candidates.id = clips.candidate_id), "
            "excitement_score = (SELECT excitement_score FROM candidates WHERE candidates.id = clips.candidate_id), "
            "clarity_score = (SELECT clarity_score FROM candidates WHERE candidates.id = clips.candidate_id) "
            "WHERE score IS NULL AND candidate_id IS NOT NULL"
        )

    transcript_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(transcripts)").fetchall()}
    if transcript_existing and "speaker_labels_json" not in transcript_existing:
        conn.exec_driver_sql("ALTER TABLE transcripts ADD COLUMN speaker_labels_json JSON")

    user_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(users)").fetchall()}
    if user_existing and "token_generation" not in user_existing:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN token_generation INTEGER DEFAULT 0")

    battle_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(live_battles)").fetchall()}
    if battle_existing and "participants_json" not in battle_existing:
        conn.exec_driver_sql("ALTER TABLE live_battles ADD COLUMN participants_json JSON")

    score_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(battle_scores)").fetchall()}
    if score_existing and "scores_json" not in score_existing:
        conn.exec_driver_sql("ALTER TABLE battle_scores ADD COLUMN scores_json JSON")

    plan_version_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(plan_versions)").fetchall()}
    if plan_version_existing and "payment_link" not in plan_version_existing:
        conn.exec_driver_sql("ALTER TABLE plan_versions ADD COLUMN payment_link VARCHAR(1024)")

    addon_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(addons)").fetchall()}
    if addon_existing and "payment_link" not in addon_existing:
        conn.exec_driver_sql("ALTER TABLE addons ADD COLUMN payment_link VARCHAR(1024)")

    candidate_existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(candidates)").fetchall()}
    if candidate_existing:
        if "render_error" not in candidate_existing:
            conn.exec_driver_sql("ALTER TABLE candidates ADD COLUMN render_error TEXT")
        if "render_failed_at" not in candidate_existing:
            conn.exec_driver_sql("ALTER TABLE candidates ADD COLUMN render_failed_at DATETIME")
        if "render_attempts" not in candidate_existing:
            conn.exec_driver_sql("ALTER TABLE candidates ADD COLUMN render_attempts INTEGER DEFAULT 0")


def _ensure_postgres_streamer_columns(conn) -> None:
    """Add columns introduced after the initial schema to an existing PostgreSQL DB."""
    conn.exec_driver_sql("ALTER TABLE streamers ADD COLUMN IF NOT EXISTS clip_layout VARCHAR(32) DEFAULT 'square'")
    conn.exec_driver_sql("ALTER TABLE streamers ADD COLUMN IF NOT EXISTS content_focus VARCHAR(255)")
    conn.exec_driver_sql("ALTER TABLE streamers ADD COLUMN IF NOT EXISTS gender VARCHAR(16) DEFAULT 'auto'")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS clip_layout VARCHAR(32) DEFAULT 'square'")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS edit_style VARCHAR(32)")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS context_summary TEXT")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS score DOUBLE PRECISION")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS excitement_score DOUBLE PRECISION")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS clarity_score DOUBLE PRECISION")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS battle_id INTEGER")
    conn.exec_driver_sql("ALTER TABLE clips ADD COLUMN IF NOT EXISTS clip_start_epoch DOUBLE PRECISION")
    conn.exec_driver_sql(
        "UPDATE clips SET score = c.score, excitement_score = c.excitement_score, clarity_score = c.clarity_score "
        "FROM candidates c WHERE clips.candidate_id = c.id AND clips.score IS NULL"
    )
    conn.exec_driver_sql("ALTER TABLE transcripts ADD COLUMN IF NOT EXISTS speaker_labels_json JSON")
    conn.exec_driver_sql("ALTER TABLE users ADD COLUMN IF NOT EXISTS token_generation INTEGER DEFAULT 0")
    conn.exec_driver_sql("ALTER TABLE live_battles ADD COLUMN IF NOT EXISTS participants_json JSON")
    conn.exec_driver_sql("ALTER TABLE battle_scores ADD COLUMN IF NOT EXISTS scores_json JSON")
    conn.exec_driver_sql("ALTER TABLE plan_versions ADD COLUMN IF NOT EXISTS payment_link VARCHAR(1024)")
    conn.exec_driver_sql("ALTER TABLE addons ADD COLUMN IF NOT EXISTS payment_link VARCHAR(1024)")
    conn.exec_driver_sql("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS render_error TEXT")
    conn.exec_driver_sql("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS render_failed_at TIMESTAMPTZ")
    conn.exec_driver_sql("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS render_attempts INTEGER DEFAULT 0")


def _apply_data_migrations(conn) -> None:
    """
    One-time data changes, recorded so a restart never repeats them.

    `schema_migrations` is created here rather than by the ORM because it is
    bookkeeping for this function, not application data.
    """
    conn.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS schema_migrations (name VARCHAR(128) PRIMARY KEY)"
    )
    applied = conn.exec_driver_sql(
        "SELECT 1 FROM schema_migrations WHERE name = '2026_12_twitch_default_switch'"
    ).fetchone()
    if applied:
        return

    # Default Switch is the default for every Twitch streamer. This runs once;
    # a later explicit layout choice in the dashboard is never overwritten.
    conn.exec_driver_sql(
        "UPDATE streamers SET clip_layout = 'switch_default' WHERE platform = 'twitch'"
    )
    conn.exec_driver_sql(
        "INSERT INTO schema_migrations (name) VALUES ('2026_12_twitch_default_switch')"
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for providing an async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
