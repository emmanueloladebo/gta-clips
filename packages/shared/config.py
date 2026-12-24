"""
Configuration module loading environment variables with strict typing.
"""
import os
from pathlib import Path
from typing import List, Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    APP_NAME: str = "Klypa"
    APP_ENV: str = "production"
    DEBUG: bool = False
    PUBLIC_BASE_URL: str = "http://localhost:8000"

    # Database & Cache
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/clips.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    SESSION_SECRET: str = "super-secret-production-key-change-me"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Streamer Platforms
    TWITCH_CLIENT_ID: str = ""
    TWITCH_CLIENT_SECRET: str = ""
    # TikTok session cookies (name=value; name2=value2). TikTok only serves
    # playable stream URLs to an authenticated session, and one account cannot
    # reliably drive more than one concurrent capture, so provide one cookie per
    # concurrent capture. TIKTOK_COOKIE is kept as a single-account fallback.
    TIKTOK_COOKIE: str = ""
    TIKTOK_COOKIE_1: str = ""
    TIKTOK_COOKIE_2: str = ""
    TIKTOK_COOKIE_3: str = ""
    # Optional YouTube cookie (name=value; name2=value2). Public YouTube live
    # pages can trigger a bot check from cloud IPs; an authenticated cookie
    # lets Streamlink resolve streams from the server.
    YOUTUBE_COOKIE: str = ""

    # Audio Transcription (Deepgram)
    DEEPGRAM_API_KEY: str = ""
    DEEPGRAM_MODEL: str = "nova-3"
    DEEPGRAM_BASE_URL: str = "https://api.deepgram.com/v1"
    # Base transcription language. Nigerian Pidgin is English-lexified, so "en"
    # transcribes it best. Deepgram has no Pidgin model and Yoruba ("yo") is only
    # a separate monolingual model (excluded from the "multi" code-switching set),
    # so Yoruba/Pidgin vocabulary is boosted via DEEPGRAM_KEYTERMS instead.
    DEEPGRAM_LANGUAGE: str = "en"
    # Comma-separated terms to boost (Yoruba/Pidgin slang, streamer names). Maps
    # to repeated Deepgram `keyterm` params (Nova-3; max 100 terms / 500 tokens).
    DEEPGRAM_KEYTERMS: str = ""

    # Primary AI Highlight Scorer (9router AI Gateway)
    ROUTER_API_KEY: str = ""
    ROUTER_BASE_URL: str = "https://api.9router.oladapo.dev/v1"
    ROUTER_MODEL_ID: str = "openai/gpt-6-luna"

    # Fallback AI Highlight Scorer (Groq / GPT-OSS)
    GROQ_API_KEY: str = ""
    GROQ_MODEL_ID: str = "openai/gpt-oss-120b"
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"

    # Fast AI Highlight Scorer (FastRouter)
    FASTROUTER_API_KEY: str = ""
    FASTROUTER_MODEL_ID: str = "deepseek/deepseek-v4.1-flash-1214"
    FASTROUTER_BASE_URL: str = "https://api.fastrouter.ai/api/v1"

    # Free / Third AI Highlight Scorer (OpenRouter)
    # The paid balance is spent, so the default is the free reasoner that still
    # answers. Paid models stay reachable through the panel and the fallback chain.
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_MODEL_ID: str = "nvidia/nemotron-3.5-lightning:free"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"

    # Fallback LLM Provider
    FALLBACK_LLM_PROVIDER: str = "disabled"  # disabled | openai | anthropic
    FALLBACK_LLM_MODEL_ID: str = ""
    FALLBACK_LLM_API_KEY: str = ""

    # Optional Vision Model Gating
    VISION_MODEL_ENABLED: bool = False
    VISION_MODEL_ID: str = "llama-3.2-11b-vision-preview"

    # Non-speech visual moments (dancing, welcoming skits, physical comedy)
    VISUAL_MOMENTS_ENABLED: bool = True
    VISUAL_MOMENTS_MIN_GAP_SECONDS: float = 24.0
    VISUAL_MOMENTS_MIN_MOTION: float = 7.0
    VISUAL_MOMENTS_MAX_PER_SEGMENT: int = 1

    # Hard ceiling on clips kept from one capture segment (5-min TikTok,
    # 10-min Twitch). The scorer is asked for several moments, but this is the
    # number the pipeline will never exceed, so one busy segment cannot flood
    # the review queue with near-duplicate picks.
    MAX_CLIPS_PER_SEGMENT: int = 4

    # Cloudflare R2 Storage
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET: str = "clips"
    R2_ENDPOINT_URL: str = ""
    R2_PUBLIC_URL_PREFIX: str = ""  # If public CDN or custom domain enabled
    R2_SOFT_LIMIT_BYTES: int = 8 * 1024 * 1024 * 1024  # 8 GiB
    R2_HARD_LIMIT_BYTES: int = 10 * 1024 * 1024 * 1024  # 10 GiB

    # Scratch Media Storage (VPS local storage)
    SCRATCH_DIR: str = str(Path(__file__).parent.parent.parent / "scratch")
    # Azure production mounts a 128 GiB data disk at /data for scratch. 110 GiB
    # leaves the 8 GiB disk-pressure reserve plus filesystem overhead.
    SCRATCH_LIMIT_BYTES: int = 110 * 1024 * 1024 * 1024  # 110 GiB workspace

    # Retention & Capture Rules
    # MEDIA_TTL_HOURS keeps finished clips and their R2 objects for 24h.
    MEDIA_TTL_HOURS: int = 24  # Hard 24h retention policy (clips + R2 objects)
    # Raw capture segments share the 24h window now that scratch lives on the
    # 128 GiB data disk: measured raw capture runs 275-704 MB per live hour, so
    # a full day of raw segments stays far below the 110 GiB workspace cap.
    RAW_SEGMENT_TTL_HOURS: int = 24  # Raw scratch segment/temp-audio retention
    SEGMENT_SECONDS: int = 600  # 10 minutes per segment (Twitch default)
    TIKTOK_SEGMENT_SECONDS: int = 300  # 5 minutes per TikTok segment
    YOUTUBE_SEGMENT_SECONDS: int = 300  # 5 minutes per YouTube segment
    MAX_CONCURRENT_STREAMS: int = 10
    AUTO_POST_ENABLED: bool = False  # Review-before-post default
    # Public self-registration is closed by default. Accounts are created by an
    # admin from Settings, which is the only path that assigns streamer access.
    # Public signup is open so the pricing page can convert. A self-registered
    # account still has no streamers and no entitlement until it pays, so this
    # never hands out working access.
    ALLOW_SELF_REGISTRATION: bool = True
    # Used only on an empty database to create the first admin. When unset, a
    # random password is generated and logged once. There is no fixed default.
    INITIAL_ADMIN_PASSWORD: Optional[str] = None
    VIRAL_SCORE_THRESHOLD: float = 70.0  # Quality threshold: only genuinely funny, insightful, or emotional moments are saved (0-100)
    # Comma-separated streamer display names or channel IDs whose pending
    # candidates render ahead of the rest of the queue (case-insensitive).
    RENDER_PRIORITY_STREAMERS: str = ""

    # Clip duration policy (seconds). Every rendered clip must fall inside
    # [MIN, MAX]; the scorer is steered toward PREFERRED_MAX so clips are tight.
    MIN_CLIP_SECONDS: float = 30.0
    PREFERRED_MAX_CLIP_SECONDS: float = 90.0
    MAX_CLIP_SECONDS: float = 120.0
    # When a moment runs right up to the end of a capture segment, the clip may
    # continue this many seconds into the next contiguous segment so the
    # sentence/thought can finish instead of being cut off mid-sentence.
    SEGMENT_CONTINUATION_SECONDS: float = 20.0
    # A forced fallback clip is only surfaced when the scorer's best moment for a
    # TikTok segment still clears this floor. Below it, no clip is produced —
    # a moment the model itself judged weak is worse than no clip at all.
    FALLBACK_MIN_SCORE: float = 65.0

    # Live battle score bar (TikTok only). When a recorded battle overlaps a
    # clip's own time window, the running score is drawn at the top of the video
    # panel. Clips with no battle keep exactly their current look.
    BATTLE_BAR_ENABLED: bool = True
    BATTLE_BAR_CLEANUP_HOURS: int = 72

    # Headline learning (learn the operator's headline style from re-render edits)
    HEADLINE_LEARNING_ENABLED: bool = True
    # How many recent (transcript excerpt -> edited headline) examples to show the
    # scorer as few-shot guidance. Kept small so prompt cost stays flat.
    HEADLINE_FEWSHOT_EXAMPLES: int = 4
    # A distilled "house style" guide is refreshed in the background once at least
    # this many new edits have accumulated since the last distillation.
    HEADLINE_STYLE_GUIDE_MIN_EDITS: int = 3
    # Max characters kept for the transcript excerpt stored per edit / shown as context.
    HEADLINE_EXAMPLE_TRANSCRIPT_CHARS: int = 240

    # Billing (Bachs.io). Naira is the primary currency; money is always a
    # decimal string, never minor units, because Bachs forbids that.
    BACHS_API_KEY: str = ""
    BACHS_SECRET_KEY: str = ""
    BACHS_WEBHOOK_SECRET: str = ""
    BACHS_BASE_URL: str = ""          # blank = pick sandbox/live from BACHS_SANDBOX
    BACHS_SANDBOX: bool = True        # flip to false only when going live
    BILLING_CURRENCY: str = "NGN"
    # Verified 2026-12-15: Bachs rejects recurring NGN checkouts with
    # NGN_SUBSCRIPTIONS_NOT_AVAILABLE. Keep this False until they enable it;
    # monthly plans are then shown as unavailable rather than failing at checkout.
    BILLING_NGN_RECURRING_ENABLED: bool = False
    # Prepaid term: one payment covers this many days of access. Renewal is a
    # deliberate customer action, never an automatic charge.
    PREPAID_PERIOD_DAYS: int = 30
    # Days before expiry to email a renewal reminder.
    PREPAID_REMINDER_DAYS: int = 3
    # Launch-price protection window applied at first successful payment.
    PRICE_LOCK_MONTHS: int = 3
    # Referral programme
    REFERRALS_ENABLED: bool = True
    REFERRAL_QUALIFYING_COUNT: int = 2
    REFERRAL_REWARD_SLOTS: int = 1
    REFERRAL_REWARD_DAYS: int = 30
    # Paid access continues this long after a failed renewal before suspension.
    BILLING_GRACE_DAYS: int = 3

    # Social Publishing (Zernio)
    ZERNIO_API_KEY: str = ""
    ZERNIO_BASE_URL: str = "https://api.zernio.com/v1"
    ZERNIO_ACCOUNT_IDS: str = ""

    # Publishing follow-through. A post that was accepted is not proof the
    # platform took it, so the worker asks the adapter for the real status a few
    # times before calling it published. Media is only swept once that status
    # settles, so a failed or rejected post can still be retried.
    PUBLISH_STATUS_CHECKS: int = 6          # status lookups before giving up
    PUBLISH_STATUS_BACKOFF_SECONDS: int = 90  # base gap between those lookups
    PUBLISH_MEDIA_GRACE_MINUTES: int = 1320  # 22h: keep media until just before the 24h clip TTL

    # Operational Alerts (Resend email notifications)
    # The worker emails the operator when something breaks: a live stream stops
    # producing capture segments (expired TikTok cookie / IP rate-limit), a
    # recorded segment gets stuck unprocessed (transcription or scoring down),
    # or the scratch disk is about to fill up.
    ALERTS_ENABLED: bool = True
    RESEND_API_KEY: str = ""
    # Resend "from" must use a domain verified in Resend; onboarding@resend.dev
    # works for test sends to the account owner's own address.
    ALERT_EMAIL_FROM: str = "Clipping Alerts <clips@emmanueloladebo.com>"
    ALERT_EMAIL_TO: str = ""
    # Minimum gap between repeats of the *same* alert so a persistent fault
    # emails once per window instead of every check.
    ALERT_COOLDOWN_MINUTES: int = 60
    # Streamer digests are batched: each recipient gets ONE email covering every
    # streamer they follow, at most once per this many minutes. Email providers
    # count each recipient, so cadence matters more than streamer count.
    DIGEST_INTERVAL_MINUTES: int = 180
    # Combined "now live" notice cadence per recipient. Live notices are queued
    # for a few minutes and sent together, never one email per streamer. Kept at
    # the digest interval so the first live event is immediate and later ones in
    # the same window fold into the next digest instead of adding emails.
    LIVE_DIGEST_COOLDOWN_MINUTES: int = 180
    # A live stream with no new segment for the greater of 2x its segment length
    # or this many minutes is presumed to have a broken capture.
    CAPTURE_STALL_MINUTES: int = 20
    # A recorded segment left unprocessed for longer than this means the
    # transcription/scoring pipeline is stalled.
    PIPELINE_STALL_MINUTES: int = 20
    # Send a warning when free disk space on the scratch filesystem drops below
    # this many gigabytes.
    DISK_ALERT_FREE_GB: float = 8.0

    # Cost Model (unit prices used to turn usage_records into dollars)
    # These are used by /api/metrics/cost to estimate cost-per-clip. Override any
    # of them in .env to match your real invoices.
    DEEPGRAM_USD_PER_MIN: float = 0.0043          # Nova-3 streaming transcription
    ROUTER_USD_PER_MTOK_IN: float = 0.15          # 9router passthrough input price /M tokens
    ROUTER_USD_PER_MTOK_OUT: float = 0.75         # 9router passthrough output price /M tokens
    GROQ_USD_PER_MTOK_IN: float = 0.15            # Groq fallback input price /M tokens
    GROQ_USD_PER_MTOK_OUT: float = 0.75           # Groq fallback output price /M tokens
    R2_USD_PER_GB_MONTH: float = 0.015            # Cloudflare R2 storage
    EC2_USD_PER_HOUR: float = 0.0832              # Compute box (covers capture + render)

    # Video Rendering Options
    WATERMARK_TEXT: str = ""
    DEFAULT_FONT: str = "Arial"
    RENDER_FPS: int = 30
    RENDER_BITRATE: str = "4500k"
    # Main clip encodes use x264 ultrafast: benchmarked ~4.5x faster than
    # veryfast (62s -> 14s for a 37.5s 1080x1920 clip) at +2% file size and
    # SSIM 0.995 against veryfast, so visually indistinguishable for social clips.
    RENDER_PRESET: str = "ultrafast"

    # Security
    CORS_ORIGINS: List[str] = []
    # Login rate-limit: how many attempts an IP gets before being blocked.
    LOGIN_RATE_LIMIT: int = 5          # max attempts
    LOGIN_RATE_WINDOW_SECONDS: int = 60  # per this many seconds
    # Media cookie lifetime. Matches the JWT and is auto-refreshed on /me.
    MEDIA_COOKIE_MAX_AGE: int = 60 * 60 * 24 * 7  # 7 days

    # Device sign-in limit. Each clipper may be signed in on this many browsers
    # at once; a further device is refused rather than silently kicking one off.
    # The device cookie is long-lived so a returning browser reuses its slot.
    MAX_DEVICES_PER_USER: int = 2
    DEVICE_COOKIE_MAX_AGE: int = 60 * 60 * 24 * 400  # ~13 months

    @property
    def tiktok_cookie_pool(self) -> List[str]:
        """Configured TikTok session cookies, one per concurrent capture slot."""
        raw = [self.TIKTOK_COOKIE_1, self.TIKTOK_COOKIE_2, self.TIKTOK_COOKIE_3, self.TIKTOK_COOKIE]
        return [c.strip() for c in raw if c and c.strip()]

    @property
    def deepgram_keyterms(self) -> List[str]:
        """Individual Deepgram `keyterm` values (capped at the 100-term limit)."""
        terms = [t.strip() for t in self.DEEPGRAM_KEYTERMS.split(",") if t.strip()]
        return terms[:100]


settings = Settings()

# Ensure scratch directory exists
os.makedirs(settings.SCRATCH_DIR, exist_ok=True)
os.makedirs(Path(__file__).parent.parent.parent / "data", exist_ok=True)
