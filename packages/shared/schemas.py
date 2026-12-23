"""
Pydantic Schemas for validation, API requests/responses, and AI contracts.
"""
from datetime import datetime
from typing import List, Optional, Any, Dict
from pydantic import BaseModel, Field, ConfigDict

from packages.shared.enums import (
    PlatformType, ClipLayout, StreamerStatus, PermissionStatus, SessionStatus,
    SegmentStatus, CandidateStatus, ApprovalStatus, PublishStatus,
    PublishPlatform, StorageType, MetricType
)


# =====================
# Auth Schemas
# =====================
class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: str = Field(..., pattern=r"^[^@]+@[^@]+\.[^@]+$")
    password: str = Field(..., min_length=6)
    # Referral code captured from a pricing link; never required.
    referral_code: Optional[str] = Field(default=None, max_length=32)


class UserLogin(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    is_active: bool
    is_admin: bool
    created_at: datetime
    streamer_ids: List[int] = []

    # Access terms. Populated on the admin list; null elsewhere.
    access_type: Optional[str] = None
    access_expires_at: Optional[datetime] = None
    access_seconds_remaining: Optional[int] = None
    access_expired: bool = False
    access_note: Optional[str] = None

    # Derived from activity_events. Populated on the admin list only.
    last_login_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None
    clips_downloaded: int = 0
    clips_viewed: int = 0
    login_count: int = 0

    # Signed-in browsers currently allowed for this account (admin list only).
    active_devices: int = 0

    model_config = ConfigDict(from_attributes=True)


class DeviceSessionResponse(BaseModel):
    id: int
    label: Optional[str] = None
    user_agent: Optional[str] = None
    ip_address: Optional[str] = None
    first_seen_at: datetime
    last_seen_at: datetime
    is_current: bool = False

    model_config = ConfigDict(from_attributes=True)


class ActivityEventResponse(BaseModel):
    id: int
    action: str
    target_type: Optional[str] = None
    target_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    ip_address: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ClipperCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: str = Field(..., pattern=r"^[^@]+@[^@]+\.[^@]+$")
    password: str = Field(..., min_length=6)
    streamer_ids: List[int] = []
    # "standard" never expires. "trial" expires after trial_hours (default 24).
    access_type: str = Field(default="standard", pattern="^(standard|trial)$")
    trial_hours: int = Field(default=24, ge=1, le=24 * 90)
    note: Optional[str] = None


class ClipperUpdate(BaseModel):
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=6)
    streamer_ids: Optional[List[int]] = None
    # Change the access terms in the same call as the streamers, if wanted.
    access_type: Optional[str] = Field(default=None, pattern="^(standard|trial)$")
    trial_hours: Optional[int] = Field(default=None, ge=1, le=24 * 90)
    note: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# =====================
# Streamer & Permission Schemas
# =====================
class CreatorPermissionCreate(BaseModel):
    permission_status: PermissionStatus = PermissionStatus.PENDING
    authorized_by: Optional[str] = None
    license_url: Optional[str] = None
    notes: Optional[str] = None
    valid_until: Optional[datetime] = None


class CreatorPermissionUpdate(BaseModel):
    permission_status: Optional[PermissionStatus] = None
    authorized_by: Optional[str] = None
    license_url: Optional[str] = None
    notes: Optional[str] = None
    valid_until: Optional[datetime] = None


class CreatorPermissionResponse(BaseModel):
    id: int
    streamer_id: int
    permission_status: str
    authorized_by: Optional[str]
    license_url: Optional[str]
    notes: Optional[str]
    valid_until: Optional[datetime]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StreamerCreate(BaseModel):
    platform: PlatformType = PlatformType.TWITCH
    channel_id: str
    channel_url: str
    display_name: str
    avatar_url: Optional[str] = None
    # Omitted means "use the platform default" (Default Switch for Twitch).
    clip_layout: Optional[ClipLayout] = None
    content_focus: Optional[str] = None
    gender: Optional[str] = "auto"
    is_monitored: bool = True
    permission: Optional[CreatorPermissionCreate] = None


class StreamerUpdate(BaseModel):
    display_name: Optional[str] = None
    channel_id: Optional[str] = None
    channel_url: Optional[str] = None
    platform: Optional[str] = None
    avatar_url: Optional[str] = None
    clip_layout: Optional[str] = None
    content_focus: Optional[str] = None
    gender: Optional[str] = None
    is_monitored: Optional[bool] = None


class StreamerResponse(BaseModel):
    id: int
    platform: str
    channel_id: str
    channel_url: str
    display_name: str
    avatar_url: Optional[str]
    clip_layout: str
    content_focus: Optional[str]
    gender: Optional[str] = "auto"
    is_monitored: bool
    live_status: str
    stream_title: Optional[str]
    game_name: Optional[str]
    viewer_count: int
    last_checked_at: Optional[datetime]
    created_at: datetime
    permissions: List[CreatorPermissionResponse] = []
    active_session_started_at: Optional[datetime] = None
    session_clips_count: int = 0
    last_clip_at: Optional[datetime] = None
    last_segment_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# =====================
# Sessions & Segments
# =====================
class SegmentResponse(BaseModel):
    id: int
    session_id: int
    sequence_num: int
    file_path: str
    start_time: datetime
    end_time: Optional[datetime]
    duration_seconds: float
    status: str
    disk_bytes: int
    error_message: Optional[str]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StreamSessionResponse(BaseModel):
    id: int
    streamer_id: int
    platform_session_id: Optional[str]
    title: Optional[str]
    started_at: datetime
    ended_at: Optional[datetime]
    status: str
    total_segments: int
    total_duration_seconds: float
    segments: List[SegmentResponse] = []

    model_config = ConfigDict(from_attributes=True)


# =====================
# Transcript & Scoring Schemas
# =====================
class TranscriptWord(BaseModel):
    word: str
    start: float
    end: float
    confidence: float


class TranscriptResponse(BaseModel):
    id: int
    segment_id: int
    text: str
    words_json: Optional[List[Dict[str, Any]]] = None
    sound_events_json: Optional[List[Dict[str, Any]]] = None
    provider: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class HighlightCandidateScoring(BaseModel):
    """Schema expected back from the LLM scoring step."""
    hook_summary: str = Field(..., description="Short catchy hook for the clip, 5-10 words")
    headline: Optional[str] = Field(
        default=None,
        description="Viral, scroll-stopping headline banner text (90-200 characters) using real names and expressive emojis",
    )
    context_summary: Optional[str] = Field(
        default=None,
        description="Clear, factual 1-2 sentence summary of what happened in the clip so it is easy to find when scrolling",
    )
    caption: Optional[str] = Field(default=None, description="Engaging, natural social caption (2-4 sentences)")
    hashtags: Optional[List[str]] = Field(default_factory=list, description="Unused: hashtags are added manually by the operator")
    facecam_position: Optional[str] = Field(default=None, description="Unused legacy field")
    start_second: float = Field(..., description="Start timestamp relative to segment in seconds")
    end_second: float = Field(..., description="End timestamp relative to segment in seconds")
    duration_seconds: float = Field(..., description="Total clip length in seconds")
    score: float = Field(..., ge=0, le=100, description="Overall highlight quality score from 0 to 100")
    excitement_score: float = Field(..., ge=0, le=100, description="Excitement/emotional intensity")
    clarity_score: float = Field(..., ge=0, le=100, description="Speech and context clarity")
    why_highlight: str = Field(..., description="Natural explanation of why this moment stands out")
    evidence_quote: str = Field(..., description="Exact spoken words from transcript supporting the highlight")
    spoken_by: Optional[str] = Field(
        default=None,
        description="Name of the person who actually said the highlight line (host or named guest), when identifiable",
    )
    safety_flags: List[str] = Field(default=[], description="Any safety warnings, e.g. 'dmca_music', 'extreme_profanity'")
    headline_options: Optional[List[Dict[str, str]]] = Field(
        default_factory=list,
        description="Up to 3 alternative headline angles (curiosity, funny, debate)",
    )
    hook_score: Optional[float] = Field(default=None, ge=0, le=100, description="How strong the opening hook is (0-100)")
    audio_clarity_score: Optional[float] = Field(default=None, ge=0, le=100, description="How clear and clean the speech/audio is (0-100)")
    pacing_score: Optional[float] = Field(default=None, ge=0, le=100, description="How tight the pacing and payoff are (0-100)")
    visual_score: Optional[float] = Field(default=None, description="Visual action score if vision verified; null if text-only")
    visual_description: Optional[str] = Field(default=None, description="Visual description if vision verified; null if text-only")


class SpeakerLabel(BaseModel):
    """A diarized speaker resolved to a name/role for the segment."""
    speaker_id: int = Field(..., description="Deepgram diarization speaker index within the segment")
    name: str = Field(..., description="Resolved display name, or a role label such as 'Guest' when unknown")
    role: str = Field(default="unknown", description="host | co_host | guest | unknown")
    talk_seconds: float = Field(default=0.0, description="Total seconds this speaker talked in the segment")
    share: float = Field(default=0.0, description="Fraction of total talk time (0-1)")


class GroqScoringPayload(BaseModel):
    highlights: List[HighlightCandidateScoring] = []
    speakers: List[SpeakerLabel] = Field(default_factory=list, description="Optional resolved speaker map for the segment")


class CandidateResponse(BaseModel):
    id: int
    segment_id: int
    start_second: float
    end_second: float
    duration_seconds: float
    score: float
    excitement_score: float
    clarity_score: float
    hook_summary: str
    why_highlight: str
    evidence_quote: str
    safety_flags: Optional[Any]
    visual_score: Optional[float]
    visual_description: Optional[str]
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================
# Clips & Approval
# =====================
class BulkClipApproveRequest(BaseModel):
    """Approve several clips at once from the review queue."""

    clip_ids: List[int] = Field(..., min_length=1, max_length=100)


class ClipApprovalRequest(BaseModel):
    action: str = Field(..., pattern="^(approve|reject)$")
    custom_title: Optional[str] = None
    custom_description: Optional[str] = None
    custom_tags: Optional[str] = None
    rejection_reason: Optional[str] = Field(
        default=None,
        description="Why the clip was rejected (used as feedback to improve future scoring)",
    )


class ClipReRenderRequest(BaseModel):
    headline: str
    caption: Optional[str] = None
    tags: Optional[str] = None
    layout: Optional[ClipLayout] = None
    headline_style: Optional[str] = None
    # None = keep the clip's current finishing edit; "clean"/"" clears it.
    edit_style: Optional[str] = None


class ClipUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[str] = None
    approval_status: Optional[ApprovalStatus] = None


class ClipResponse(BaseModel):
    id: int
    candidate_id: Optional[int]
    streamer_id: int
    title: str
    context_summary: Optional[str] = None
    description: Optional[str]
    tags: Optional[str]
    portrait_video_path: Optional[str]
    thumbnail_path: Optional[str]
    duration_seconds: float
    r2_key: Optional[str]
    r2_thumbnail_key: Optional[str]
    r2_url: Optional[str]
    r2_thumbnail_url: Optional[str]
    file_size_bytes: int
    resolution: str
    aspect_ratio: str
    clip_layout: Optional[str] = None
    edit_style: Optional[str] = None
    score: Optional[float] = None
    excitement_score: Optional[float] = None
    clarity_score: Optional[float] = None
    headline_options: Optional[List[Dict[str, str]]] = None
    hook_score: Optional[float] = None
    audio_clarity_score: Optional[float] = None
    pacing_score: Optional[float] = None
    ready_to_post_score: Optional[float] = None
    approval_status: str
    auto_post_eligible: bool
    created_at: datetime
    expires_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================
# Publishing & Destinations
# =====================
class DestinationAccountCreate(BaseModel):
    platform: PublishPlatform
    account_name: str
    external_account_id: str
    is_active: bool = True
    auto_post_enabled: bool = False
    auth_metadata: Optional[Dict[str, Any]] = None


class DestinationAccountResponse(BaseModel):
    id: int
    platform: str
    account_name: str
    external_account_id: str
    is_active: bool
    auto_post_enabled: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublishJobCreate(BaseModel):
    clip_id: int
    destination_account_id: int
    scheduled_at: Optional[datetime] = None


class PublishJobResponse(BaseModel):
    id: int
    clip_id: int
    destination_account_id: int
    platform: str
    status: str
    idempotency_key: str
    external_post_id: Optional[str]
    scheduled_at: Optional[datetime]
    published_at: Optional[datetime]
    error_message: Optional[str]
    retry_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================
# Storage & Metrics
# =====================
class StorageUsageResponse(BaseModel):
    r2_used_bytes: int
    r2_soft_limit_bytes: int
    r2_hard_limit_bytes: int
    r2_soft_limit_exceeded: bool
    r2_hard_limit_exceeded: bool
    r2_object_count: int
    scratch_used_bytes: int
    scratch_limit_bytes: int
    scratch_limit_exceeded: bool
    media_ttl_hours: int
    raw_ttl_hours: int
    scratch_disk_total_bytes: int
    scratch_disk_free_bytes: int


class MetricSummaryResponse(BaseModel):
    total_streamers_monitored: int
    active_live_streams: int
    total_clips_ready: int
    total_clips_published: int
    r2_storage_gb: float
    scratch_storage_gb: float
    estimated_api_usage: Dict[str, Any]


class CostLineItem(BaseModel):
    key: str
    label: str
    usd: float
    detail: Optional[str] = None


class StreamerCost(BaseModel):
    streamer_id: int
    name: str
    usd: float
    clips: int


class DailyCost(BaseModel):
    date: str
    usd: float


class ClipperUsageRow(BaseModel):
    """One clipper account's contribution and consumption over the window."""

    user_id: int
    username: str
    email: str
    is_admin: bool
    clips_downloaded: int
    clips_viewed: int
    clips_approved: int
    active_days: int
    last_seen_at: Optional[datetime] = None
    streamer_ids: List[int] = Field(default_factory=list)


class ClipperUsageResponse(BaseModel):
    window_days: int
    generated_at: datetime
    total_clips_downloaded: int
    active_clippers: int
    rows: List[ClipperUsageRow]


class CostReportResponse(BaseModel):
    window_days: int
    generated_at: datetime
    total_usd: float
    provider_total_usd: float
    infra_total_usd: float
    line_items: List[CostLineItem]
    usage: Dict[str, Any]
    clips_produced: int
    clips_approved: int
    cost_per_clip: Optional[float]
    cost_per_approved_clip: Optional[float]
    projected_monthly_usd: float
    daily: List[DailyCost]
    by_streamer: List[StreamerCost]


class AuditEventResponse(BaseModel):
    id: int
    actor: str
    action: str
    target_type: str
    target_id: Optional[str]
    details_json: Optional[Any]
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)


class HealthStatusResponse(BaseModel):
    status: str
    environment: str
    database_connected: bool
    storage_r2_healthy: bool
    scratch_disk_healthy: bool
    workers_active: int
    auto_post_enabled: bool
    blockers: List[str] = []
