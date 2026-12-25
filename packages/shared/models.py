"""
SQLAlchemy Async database models for the livestream clipping platform.
"""
from datetime import datetime, timezone
from typing import List, Optional, Any
from decimal import Decimal
from sqlalchemy import (
    String, Integer, BigInteger, Float, Boolean, Text, JSON, DateTime, ForeignKey, Index,
    Numeric, Enum as SQLEnum
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from packages.shared.enums import (
    PlatformType, ClipLayout, StreamerStatus, PermissionStatus, SessionStatus,
    SegmentStatus, CandidateStatus, ApprovalStatus, PublishStatus,
    PublishPlatform, StorageType, StorageCategory, MetricType
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    token_generation: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    streamer_access: Mapped[List["UserStreamerAccess"]] = relationship(
        "UserStreamerAccess", back_populates="user", cascade="all, delete-orphan", lazy="selectin"
    )


class DeviceSession(Base):
    """
    One browser/device a clipper has signed in from.

    A clipper may hold only a small number of these at a time (default two).
    The device is identified by a long-lived, signed cookie plus a hash of that
    cookie's value, so a re-login from the same browser lands on the same row
    instead of consuming another slot. Revoking a row remotely kills the JWT
    minted for it, because the token carries the device hash in its `did` claim.
    """
    __tablename__ = "device_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # SHA-256 of the raw cookie value, never the cookie itself.
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    label: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)


class UserStreamerAccess(Base):
    """Maps non-admin clipper accounts to the specific streamers they are allowed to access."""
    __tablename__ = "user_streamer_access"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    streamer_id: Mapped[int] = mapped_column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    user: Mapped["User"] = relationship("User", back_populates="streamer_access")


class StreamerChange(Base):
    """One self-service streamer selection or replacement.

    Row per action so the monthly replacement quota can be counted without
    scanning audit JSON. Admin-initiated changes are stored with
    ``counts_as_replacement=False`` so they never consume a clipper's quota.
    """
    __tablename__ = "streamer_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subscription_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(16), default="select")
    old_creator_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    new_creator_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    old_streamer_ids_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    new_streamer_ids_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="self")
    counts_as_replacement: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class StreamerRequest(Base):
    """A clipper's request for a streamer that is not in the admin catalogue yet."""
    __tablename__ = "streamer_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    streamer_name: Mapped[str] = mapped_column(String(128), nullable=False)
    platform: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    channel_hint: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    admin_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_streamer_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("streamers.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class AccessGrant(Base):
    """
    The terms under which a clipper account may use the platform.

    One active row per user: the newest grant with ``revoked_at IS NULL``.
    A ``trial`` grant carries an ``expires_at``; a ``standard`` grant leaves it
    null. Expiry disables the account, it never deletes data.
    """
    __tablename__ = "access_grants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    access_type: Mapped[str] = mapped_column(String(16), default="standard", index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ActivityEvent(Base):
    """
    One thing a person did, recorded for the admin activity view.

    Deliberately append-only and queried by ``(user_id, created_at)``. Login
    times, download counts and last-seen are derived from this table rather than
    stored on ``users``, so there is only one source of truth.
    """
    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Kept even if the user row is deleted, so the trail stays readable.
    actor: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    target_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class Streamer(Base):
    __tablename__ = "streamers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), default=PlatformType.TWITCH.value, index=True)
    channel_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    channel_url: Mapped[str] = mapped_column(String(512), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    clip_layout: Mapped[str] = mapped_column(String(32), default=ClipLayout.SQUARE.value, index=True)
    content_focus: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(16), default="auto", nullable=True)
    is_monitored: Mapped[bool] = mapped_column(Boolean, default=True)
    live_status: Mapped[str] = mapped_column(String(32), default=StreamerStatus.OFFLINE.value, index=True)
    stream_title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    game_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    viewer_count: Mapped[int] = mapped_column(Integer, default=0)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    permissions: Mapped[List["CreatorPermission"]] = relationship("CreatorPermission", back_populates="streamer", cascade="all, delete-orphan")
    sessions: Mapped[List["StreamSession"]] = relationship("StreamSession", back_populates="streamer", cascade="all, delete-orphan")
    clips: Mapped[List["Clip"]] = relationship("Clip", back_populates="streamer", cascade="all, delete-orphan")


class CreatorPermission(Base):
    __tablename__ = "creator_permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    streamer_id: Mapped[int] = mapped_column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), nullable=False, index=True)
    permission_status: Mapped[str] = mapped_column(String(32), default=PermissionStatus.PENDING.value, index=True)
    authorized_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    license_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    streamer: Mapped["Streamer"] = relationship("Streamer", back_populates="permissions")


class StreamSession(Base):
    __tablename__ = "stream_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    streamer_id: Mapped[int] = mapped_column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), nullable=False, index=True)
    platform_session_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=SessionStatus.ACTIVE.value, index=True)
    total_segments: Mapped[int] = mapped_column(Integer, default=0)
    total_duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)

    streamer: Mapped["Streamer"] = relationship("Streamer", back_populates="sessions")
    segments: Mapped[List["Segment"]] = relationship("Segment", back_populates="session", cascade="all, delete-orphan")


class Segment(Base):
    __tablename__ = "segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("stream_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    sequence_num: Mapped[int] = mapped_column(Integer, nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    end_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(32), default=SegmentStatus.RECORDING.value, index=True)
    disk_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    session: Mapped["StreamSession"] = relationship("StreamSession", back_populates="segments")
    transcript: Mapped[Optional["Transcript"]] = relationship("Transcript", back_populates="segment", uselist=False, cascade="all, delete-orphan")
    candidates: Mapped[List["Candidate"]] = relationship("Candidate", back_populates="segment", cascade="all, delete-orphan")


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    segment_id: Mapped[int] = mapped_column(Integer, ForeignKey("segments.id", ondelete="CASCADE"), unique=True, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    words_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    sound_events_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    # Resolved diarization map: [{speaker_id, name, role, talk_seconds, share}].
    speaker_labels_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    provider: Mapped[str] = mapped_column(String(64), default="deepgram")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    segment: Mapped["Segment"] = relationship("Segment", back_populates="transcript")


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    segment_id: Mapped[int] = mapped_column(Integer, ForeignKey("segments.id", ondelete="CASCADE"), nullable=False, index=True)
    start_second: Mapped[float] = mapped_column(Float, nullable=False)
    end_second: Mapped[float] = mapped_column(Float, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    excitement_score: Mapped[float] = mapped_column(Float, default=0.0)
    clarity_score: Mapped[float] = mapped_column(Float, default=0.0)
    hook_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    why_highlight: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_quote: Mapped[str] = mapped_column(Text, nullable=False)
    safety_flags: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    visual_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    visual_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=CandidateStatus.DETECTED.value, index=True)
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    # Last render failure for the admin failure queue. Cleared once a render succeeds.
    render_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    render_failed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    render_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    segment: Mapped["Segment"] = relationship("Segment", back_populates="candidates")
    clips: Mapped[List["Clip"]] = relationship("Clip", back_populates="candidate")


class Clip(Base):
    __tablename__ = "clips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("candidates.id", ondelete="SET NULL"), nullable=True, index=True)
    streamer_id: Mapped[int] = mapped_column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    context_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tags: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    portrait_video_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    thumbnail_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    r2_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True, index=True)
    r2_thumbnail_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    r2_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    r2_thumbnail_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    resolution: Mapped[str] = mapped_column(String(32), default="1080x1920")
    aspect_ratio: Mapped[str] = mapped_column(String(16), default="9:16")
    clip_layout: Mapped[str] = mapped_column(String(32), default=ClipLayout.SQUARE.value)
    # Premade finishing edit applied on top of the layout/headline (None = clean).
    edit_style: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, default=None)
    # AI virality scores copied from the source candidate at render time, so the
    # score stays attached to the clip even if the candidate row is later removed.
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    excitement_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    clarity_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    approval_status: Mapped[str] = mapped_column(String(32), default=ApprovalStatus.PENDING_REVIEW.value, index=True)
    auto_post_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    # The battle whose scores are burned into this clip, plus the clip's own
    # start on the wall clock. Kept so a later layout re-render can redraw the
    # bar at the same point in the battle.
    battle_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("live_battles.id", ondelete="SET NULL"), nullable=True)
    clip_start_epoch: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    candidate: Mapped[Optional["Candidate"]] = relationship("Candidate", back_populates="clips")
    streamer: Mapped["Streamer"] = relationship("Streamer", back_populates="clips")
    publish_jobs: Mapped[List["PublishJob"]] = relationship("PublishJob", back_populates="clip", cascade="all, delete-orphan")


class LiveBattle(Base):
    """
    One TikTok live battle seen from a streamer's room.

    Scores are only obtainable while the battle is running, so the watcher
    records the score timeline as it moves. A clip rendered later is matched to
    the battle that covered its own wall-clock window.
    """
    __tablename__ = "live_battles"
    __table_args__ = (
        Index("ix_live_battles_streamer_started", "streamer_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    streamer_id: Mapped[int] = mapped_column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("stream_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    remote_battle_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    anchor_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    anchor_handle: Mapped[str] = mapped_column(String(128), default="")
    opponent_user_id: Mapped[str] = mapped_column(String(64), default="")
    opponent_handle: Mapped[str] = mapped_column(String(128), default="")
    battle_type: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    start_time_known: Mapped[bool] = mapped_column(Boolean, default=False)
    peak_anchor_score: Mapped[int] = mapped_column(BigInteger, default=0)
    peak_opponent_score: Mapped[int] = mapped_column(BigInteger, default=0)
    # Every side of the battle in stable left-to-right order, own side first:
    # [{"key", "handle", "handles", "own"}]. A 1v1 has two entries; a 4-way has
    # four. Kept as JSON so the number of sides is not baked into the schema.
    # `anchor_*`/`opponent_*` above stay for older rows and the first two sides.
    participants_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    scores: Mapped[List["BattleScore"]] = relationship(
        "BattleScore", back_populates="battle", cascade="all, delete-orphan"
    )


class BattleScore(Base):
    """A recorded score snapshot for every side of a battle."""
    __tablename__ = "battle_scores"
    __table_args__ = (
        Index("ix_battle_scores_battle_captured", "battle_id", "captured_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    battle_id: Mapped[int] = mapped_column(Integer, ForeignKey("live_battles.id", ondelete="CASCADE"), nullable=False, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    anchor_score: Mapped[int] = mapped_column(BigInteger, default=0)
    opponent_score: Mapped[int] = mapped_column(BigInteger, default=0)
    # {"<side key>": score} for every side present at capture time. Older rows
    # have only the pair above and are read through the two-side fallback.
    scores_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)

    battle: Mapped["LiveBattle"] = relationship("LiveBattle", back_populates="scores")


class DestinationAccount(Base):
    __tablename__ = "destination_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    account_name: Mapped[str] = mapped_column(String(128), nullable=False)
    external_account_id: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_post_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    auth_metadata: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    publish_jobs: Mapped[List["PublishJob"]] = relationship("PublishJob", back_populates="destination_account")


class PublishJob(Base):
    __tablename__ = "publish_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    clip_id: Mapped[int] = mapped_column(Integer, ForeignKey("clips.id", ondelete="CASCADE"), nullable=False, index=True)
    destination_account_id: Mapped[int] = mapped_column(Integer, ForeignKey("destination_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=PublishStatus.PENDING.value, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    external_post_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    clip: Mapped["Clip"] = relationship("Clip", back_populates="publish_jobs")
    destination_account: Mapped["DestinationAccount"] = relationship("DestinationAccount", back_populates="publish_jobs")


class StorageObject(Base):
    __tablename__ = "storage_objects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    storage_type: Mapped[str] = mapped_column(String(32), default=StorageType.SCRATCH.value, index=True)
    file_path_or_key: Mapped[str] = mapped_column(String(512), unique=True, index=True, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    category: Mapped[str] = mapped_column(String(32), default=StorageCategory.TEMP.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class UsageRecord(Base):
    __tablename__ = "usage_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    metric_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    count_or_value: Mapped[float] = mapped_column(Float, nullable=False)
    streamer_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("streamers.id", ondelete="SET NULL"), nullable=True)
    metadata_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(128), default="system")
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    details_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class SystemConfig(Base):
    __tablename__ = "system_configs"

    key: Mapped[str] = mapped_column(String(128), primary_key=True, index=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class HeadlineEdit(Base):
    """
    One operator headline correction, captured when a clip is re-rendered with an
    edited headline. Together these become the global "house style" training signal
    that steers future headline generation.
    """
    __tablename__ = "headline_edits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    clip_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("clips.id", ondelete="SET NULL"), nullable=True, index=True)
    streamer_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("streamers.id", ondelete="SET NULL"), nullable=True, index=True)
    transcript_excerpt: Mapped[str] = mapped_column(Text, default="")
    ai_headline: Mapped[str] = mapped_column(Text, default="")
    user_headline: Mapped[str] = mapped_column(Text, default="")
    ai_caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    user_caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actor: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    # Set to the style-guide version that already incorporated this edit, so the
    # distiller knows which edits are new.
    distilled_version: Mapped[int] = mapped_column(Integer, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


# ===========================================================================
# Billing
#
# Money is stored as NUMERIC(12, 2) in NGN. Bachs sends decimal strings and
# explicitly forbids minor units, so floats are never used. Every table here is
# additive: nothing in the clipping pipeline reads it except the entitlement
# ceiling check on streamer assignment.
# ===========================================================================


class Plan(Base):
    """
    A purchasable plan. Prices and limits live on immutable PlanVersion rows,
    so editing a plan can never rewrite an existing customer's agreed price.
    """

    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    included_streamers: Mapped[int] = mapped_column(Integer, default=1)
    streamer_changes_per_month: Mapped[int] = mapped_column(Integer, default=2)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class PlanVersion(Base):
    """
    An immutable price/limit snapshot of a plan.

    A subscription points at a version, which is what makes launch-price
    protection and "never silently change the amount" mechanically true.
    """

    __tablename__ = "plan_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    currency: Mapped[str] = mapped_column(String(8), default="NGN", nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    included_streamers: Mapped[int] = mapped_column(Integer, default=1)
    streamer_changes_per_month: Mapped[int] = mapped_column(Integer, default=2)
    interval: Mapped[str] = mapped_column(String(16), default="monthly")
    is_launch_price: Mapped[bool] = mapped_column(Boolean, default=False)
    # Bachs product id for this exact price point. Null until the catalogue entry
    # exists; a version without one cannot be sold.
    provider_product_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    # Direct Bachs payment link for this price point. The pricing and billing
    # buttons open this link; access is granted after an admin approves the
    # customer's payment proof.
    payment_link: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class Subscription(Base):
    """One customer's subscription. Access itself still flows through AccessGrant."""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_version_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("plan_versions.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    current_period_start: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    # Launch-price protection: the customer keeps the agreed price until this.
    price_locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_subscription_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    provider_customer_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    # True when the customer paid once and must renew manually (e.g. NGN transfer).
    manual_renewal: Mapped[bool] = mapped_column(Boolean, default=False)
    # Grandfathered accounts migrated from the old access model.
    is_grandfathered: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class StreamerEntitlement(Base):
    """
    One source of streamer slots.

    The effective allowance is the sum of the active rows; it is never stored as
    a number on the user or the plan, so a temporary reward cannot outlive its
    own expiry date.
    """

    __tablename__ = "streamer_entitlements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subscription_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(16), default="plan", index=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Addon(Base):
    """A priced extra. Only add-ons whose feature actually exists may be active."""

    __tablename__ = "addons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="NGN")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    interval: Mapped[str] = mapped_column(String(16), default="monthly")
    # "streamer_slot" is the only kind wired to a real feature today.
    kind: Mapped[str] = mapped_column(String(32), default="streamer_slot")
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    provider_product_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    payment_link: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Transaction(Base):
    """A payment attempt or receipt mapped to its gateway reference."""

    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subscription_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str] = mapped_column(String(32), default="bachs")
    provider_checkout_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    provider_reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="NGN")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    receipt_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    # Set only by a verified provider callback, never by an admin edit.
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class PaymentProof(Base):
    """A customer-submitted payment reference and optional screenshot.

    Direct payment links carry no account metadata, so the customer submits
    proof after paying and an admin approves it before access is attached.
    The screenshot lives in R2; only its key and content type are stored here.
    """

    __tablename__ = "payment_proofs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_type: Mapped[str] = mapped_column(String(16), nullable=False)  # plan | addon
    item_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    item_name: Mapped[str] = mapped_column(String(128), nullable=False)
    plan_version_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("plan_versions.id", ondelete="SET NULL"), nullable=True
    )
    addon_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("addons.id", ondelete="SET NULL"), nullable=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="NGN")
    transaction_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    proof_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    proof_content_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    proof_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    admin_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    subscription_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class WebhookEvent(Base):
    """Every provider callback, recorded once. The unique id is the dedupe guard."""

    __tablename__ = "webhook_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), default="bachs")
    event_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    payload: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class ReferralCode(Base):
    __tablename__ = "referral_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Referral(Base):
    __tablename__ = "referrals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    referrer_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    referred_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # pending -> signed_up -> qualified (paid) -> rejected
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    qualified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class BillingAudit(Base):
    """Every money-related admin action, with the values before and after."""

    __tablename__ = "billing_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(128), default="system")
    action: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    before_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    after_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class SupportIssue(Base):
    """A support issue logged by an admin for the operations scorecard."""

    __tablename__ = "support_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(32), default="other", index=True)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    user_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class RenderFailure(Base):
    """Append-only record of failed clip renders for the operations scorecard."""

    __tablename__ = "render_failures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("candidates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    segment_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("segments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    streamer_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("streamers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
