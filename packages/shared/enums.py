"""
Shared enums for the livestream clipping platform.
"""
from enum import Enum


class PlatformType(str, Enum):
    TWITCH = "twitch"
    TIKTOK = "tiktok"
    YOUTUBE = "youtube"


class ClipLayout(str, Enum):
    """How a finished clip frames the source stream."""
    SQUARE = "square"                    # TikTok / desktop: whole frame as a square with headline on top
    FOLLOW_SPEAKER = "follow_speaker"    # IRL: portrait crop that smoothly follows whoever is speaking
    FULLSCREEN_FILL = "fullscreen_fill"  # zoom-crop: source scaled to completely fill 9:16, edges cropped
    LETTERBOX_BLUR = "letterbox_blur"    # entire frame shown uncropped over a blurred zoomed backdrop
    PUNCH_IN = "punch_in"                # tight ~1.35x portrait crop, clearly closer than full-frame
    SPLIT_SCREEN = "split_screen"        # two stacked panels: wide frame over a tight punch-in
    AUTO_SPEAKER = "auto_speaker"        # dynamic: hard-cuts to the active speaker, frames both when together
    SWITCH_DEFAULT = "switch_default"    # Twitch: straight 16:9 cut of the live frame, no reframing, no overlays
    TWITCH_DESKTOP = "twitch_desktop"    # Twitch desktop: streamer facecam on top, main gameplay on the bottom


class StreamerStatus(str, Enum):
    OFFLINE = "offline"
    LIVE = "live"
    UNKNOWN = "unknown"


class PermissionStatus(str, Enum):
    GRANTED = "granted"
    PENDING = "pending"
    DENIED = "denied"
    REVOKED = "revoked"


class SessionStatus(str, Enum):
    ACTIVE = "active"
    ENDED = "ended"
    INTERRUPTED = "interrupted"


class SegmentStatus(str, Enum):
    RECORDING = "recording"
    RECORDED = "recorded"
    TRANSCRIBING = "transcribing"
    TRANSCRIBED = "transcribed"
    SCORED = "scored"
    RENDERED = "rendered"
    CLEANED = "cleaned"
    FAILED = "failed"


class CandidateStatus(str, Enum):
    DETECTED = "detected"
    SHORTLISTED = "shortlisted"
    REJECTED = "rejected"
    RENDERED = "rendered"


class ApprovalStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"


class PublishStatus(str, Enum):
    PENDING = "pending"
    QUEUED = "queued"
    SUBMITTED = "submitted"
    PUBLISHED = "published"
    FAILED = "failed"


class PublishPlatform(str, Enum):
    TIKTOK = "tiktok"
    YOUTUBE_SHORTS = "youtube_shorts"
    INSTAGRAM_REELS = "instagram_reels"
    X = "x"


class StorageType(str, Enum):
    SCRATCH = "scratch"
    R2 = "r2"


class StorageCategory(str, Enum):
    SEGMENT = "segment"
    CLIP = "clip"
    THUMBNAIL = "thumbnail"
    TEMP = "temp"


class MetricType(str, Enum):
    STREAM_BANDWIDTH_BYTES = "stream_bandwidth_bytes"
    CAPTURE_SECONDS = "capture_seconds"
    TRANSCRIPTION_SECONDS = "transcription_seconds"
    GROQ_PROMPT_TOKENS = "groq_prompt_tokens"
    GROQ_COMPLETION_TOKENS = "groq_completion_tokens"
    R2_STORAGE_BYTES = "r2_storage_bytes"
    R2_EGRESS_BYTES = "r2_egress_bytes"
    RENDER_SECONDS = "render_seconds"


class BillingInterval(str, Enum):
    """How often a plan or add-on bills."""

    MONTHLY = "monthly"
    ONE_TIME = "one_time"


class SubscriptionStatus(str, Enum):
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    # Paid access never granted because the gateway has not confirmed payment.
    PENDING = "pending"


class EntitlementSource(str, Enum):
    """Where one streamer slot came from.

    The effective allowance is the sum of active entitlements, so a temporary
    reward can never be confused with the paid plan itself.
    """

    PLAN = "plan"
    PAID_ADDON = "paid_addon"
    REFERRAL = "referral"
    ADMIN = "admin"
    TRIAL = "trial"


class EntitlementStatus(str, Enum):
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"
    PENDING = "pending"


class TransactionStatus(str, Enum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REFUNDED = "refunded"


class PaymentProofStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
