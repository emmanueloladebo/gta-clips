"""
Operational email alerts (Resend).

The worker calls :func:`evaluate_alerts` on a loop to detect the two failure
modes that matter in production:

* **Capture stalled** - a streamer is live but no new capture segment has been
  written for a while. On TikTok this almost always means the session cookie
  expired or the IP is being rate-limited; the stream keeps showing as live but
  produces nothing to clip.
* **Pipeline stalled** - segments are being recorded but are stuck unprocessed,
  so transcription or highlight scoring is down and no clips are produced.

Alerts are de-duplicated per fault with a cooldown that is persisted in the
``system_configs`` table, so a fault that stays broken emails once per window
instead of on every check.
"""
import logging
import shutil
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Tuple

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.enums import PlatformType, StreamerStatus, SessionStatus, SegmentStatus
from packages.shared.models import Segment, StreamSession, Streamer, SystemConfig

logger = logging.getLogger(__name__)

RESEND_ENDPOINT = "https://api.resend.com/emails"
_COOLDOWN_PREFIX = "alert_last_sent:"

# Segment states that mean "recorded but not yet fully processed". A segment
# parked in one of these past the threshold means the pipeline is stuck.
_IN_FLIGHT_STATUSES = (
    SegmentStatus.RECORDED.value,
    SegmentStatus.TRANSCRIBING.value,
    SegmentStatus.TRANSCRIBED.value,
)


# --------------------------------------------------------------------------- #
# Transport
# --------------------------------------------------------------------------- #
async def send_email(subject: str, html: str, to: Optional[str] = None) -> bool:
    """Send one transactional email through Resend. Returns True on 2xx."""
    recipient = (to or settings.ALERT_EMAIL_TO or "").strip()
    if not settings.RESEND_API_KEY:
        logger.warning("Alert email skipped: RESEND_API_KEY is not configured")
        return False
    if not recipient:
        logger.warning("Alert email skipped: ALERT_EMAIL_TO is not configured")
        return False

    payload = {
        "from": settings.ALERT_EMAIL_FROM,
        "to": [recipient],
        "subject": subject,
        "html": html,
    }
    headers = {
        "Authorization": f"Bearer {settings.RESEND_API_KEY}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(RESEND_ENDPOINT, json=payload, headers=headers)
        if resp.status_code >= 300:
            logger.error(f"Resend rejected alert email ({resp.status_code}): {resp.text[:300]}")
            return False
        logger.info(f"Alert email sent to {recipient}: {subject}")
        return True
    except Exception as e:
        logger.error(f"Resend alert email failed: {e}")
        return False


# --------------------------------------------------------------------------- #
# De-duplication (persisted in system_configs so restarts don't spam)
# --------------------------------------------------------------------------- #
def _cooldown_key(key: str) -> str:
    return f"{_COOLDOWN_PREFIX}{key}"


async def _last_sent_at(db: AsyncSession, key: str) -> Optional[datetime]:
    row = (await db.execute(
        select(SystemConfig).where(SystemConfig.key == _cooldown_key(key))
    )).scalar_one_or_none()
    if not row:
        return None
    try:
        sent = datetime.fromisoformat(row.value)
    except (TypeError, ValueError):
        return None
    return sent if sent.tzinfo else sent.replace(tzinfo=timezone.utc)


async def _mark_sent(db: AsyncSession, key: str, when: datetime) -> None:
    db_key = _cooldown_key(key)
    row = (await db.execute(
        select(SystemConfig).where(SystemConfig.key == db_key)
    )).scalar_one_or_none()
    if row:
        row.value = when.isoformat()
    else:
        db.add(SystemConfig(key=db_key, value=when.isoformat()))
    await db.commit()


async def notify(
    db: AsyncSession,
    key: str,
    subject: str,
    html: str,
    cooldown_minutes: Optional[int] = None,
) -> bool:
    """
    Send an alert unless one already fired for ``key`` inside the cooldown.

    ``key`` identifies the fault (e.g. ``capture_stall:12``) so unrelated
    problems are never suppressed by one another.
    """
    if not settings.ALERTS_ENABLED:
        return False
    cooldown = settings.ALERT_COOLDOWN_MINUTES if cooldown_minutes is None else cooldown_minutes
    now = datetime.now(timezone.utc)
    last = await _last_sent_at(db, key)
    if last and (now - last) < timedelta(minutes=cooldown):
        return False
    if await send_email(subject, html):
        await _mark_sent(db, key, now)
        return True
    return False


# --------------------------------------------------------------------------- #
# Email rendering
# --------------------------------------------------------------------------- #
def render_email(
    title: str,
    intro: str,
    details: Optional[List[Tuple[str, str]]] = None,
    accent: str = "#e11d48",
) -> str:
    """Responsive, light/dark-aware HTML for a single alert."""
    rows = "".join(
        f'<tr>'
        f'<td style="padding:6px 14px 6px 0;color:#6b7280;font-size:13px;'
        f'white-space:nowrap;vertical-align:top;">{label}</td>'
        f'<td style="padding:6px 0;color:#111827;font-size:14px;">{value}</td>'
        f'</tr>'
        for label, value in (details or [])
    )
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<style>
  body {{ margin:0; padding:24px 12px; background:#f3f4f6;
         font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif; }}
  .card {{ max-width:520px; margin:0 auto; background:#ffffff; border-radius:14px;
           overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,0.08); }}
  .bar {{ height:4px; background:{accent}; }}
  .pad {{ padding:22px 24px 26px; }}
  h1 {{ margin:0 0 8px; font-size:18px; line-height:1.3; color:#111827; }}
  p {{ margin:0 0 16px; font-size:14px; line-height:1.5; color:#374151; }}
  .foot {{ margin-top:20px; font-size:12px; color:#9ca3af; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background:#0b0f19; }}
    .card {{ background:#151a26; }}
    h1 {{ color:#f9fafb; }}
    p {{ color:#d1d5db; }}
    td {{ color:#e5e7eb !important; }}
    .foot {{ color:#6b7280; }}
  }}
</style>
</head>
<body>
  <div class="card">
    <div class="bar"></div>
    <div class="pad">
      <h1>{title}</h1>
      <p>{intro}</p>
      <table role="presentation" cellpadding="0" cellspacing="0">{rows}</table>
      <div class="foot">{settings.APP_NAME} &middot; automated alert</div>
    </div>
  </div>
</body>
</html>"""


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _segment_seconds_for(platform: str) -> int:
    if (platform or "").lower() == PlatformType.TIKTOK.value:
        return settings.TIKTOK_SEGMENT_SECONDS
    return settings.SEGMENT_SECONDS


async def _check_capture_stalls(db: AsyncSession) -> List[str]:
    """Alert for live streamers that have gone quiet (no new capture segment)."""
    fired: List[str] = []
    now = datetime.now(timezone.utc)

    streamers = (await db.execute(
        select(Streamer).where(
            Streamer.is_monitored == True,  # noqa: E712
            Streamer.live_status == StreamerStatus.LIVE.value,
        )
    )).scalars().all()

    for s in streamers:
        threshold = timedelta(seconds=max(2 * _segment_seconds_for(s.platform),
                                          settings.CAPTURE_STALL_MINUTES * 60))

        latest = (await db.execute(
            select(func.max(Segment.created_at))
            .select_from(Segment)
            .join(StreamSession, Segment.session_id == StreamSession.id)
            .where(StreamSession.streamer_id == s.id)
        )).scalar()

        if latest is None:
            # No segment yet: measure from when the active capture session began.
            latest = (await db.execute(
                select(func.max(StreamSession.started_at)).where(
                    StreamSession.streamer_id == s.id,
                    StreamSession.status == SessionStatus.ACTIVE.value,
                )
            )).scalar()

        if latest is None:
            continue  # capture has not started for this streamer yet

        latest = _as_utc(latest)
        if (now - latest) <= threshold:
            continue

        quiet_minutes = int((now - latest).total_seconds() // 60)
        is_tiktok = (s.platform or "").lower() == PlatformType.TIKTOK.value
        hint = (
            "The TikTok session cookie may have expired, or TikTok is rate-limiting "
            "this server's IP. Refresh TIKTOK_COOKIE_* on the server."
            if is_tiktok
            else "The stream may have ended, or the capture URL is failing."
        )
        subject = f"Capture stalled: {s.display_name} ({s.platform})"
        html = render_email(
            subject,
            f"<strong>{s.display_name}</strong> is marked live but has not produced a "
            f"new capture segment for {quiet_minutes} minutes, so nothing is being clipped.",
            [
                ("Streamer", s.display_name),
                ("Platform", s.platform),
                ("Channel", s.channel_url),
                ("Quiet for", f"{quiet_minutes} min"),
                ("Likely cause", hint),
            ],
        )
        if await notify(db, f"capture_stall:{s.id}", subject, html):
            fired.append(subject)

    return fired


async def _check_pipeline_stall(db: AsyncSession) -> List[str]:
    """Alert when recorded segments are stuck unprocessed for too long."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=settings.PIPELINE_STALL_MINUTES)

    stuck = (await db.execute(
        select(Segment)
        .where(
            Segment.status.in_(_IN_FLIGHT_STATUSES),
            Segment.created_at < cutoff,
        )
        .order_by(Segment.created_at.asc())
        .limit(50)
    )).scalars().all()

    if not stuck:
        return []

    oldest = _as_utc(stuck[0].created_at)
    stuck_minutes = int((now - oldest).total_seconds() // 60)
    by_status: dict = {}
    for seg in stuck:
        by_status[seg.status] = by_status.get(seg.status, 0) + 1
    breakdown = ", ".join(f"{k}: {v}" for k, v in sorted(by_status.items()))

    subject = f"Clipping pipeline stalled ({len(stuck)} segments waiting)"
    html = render_email(
        subject,
        "Captured segments are not moving through transcription/scoring, so no new "
        "clips are being produced.",
        [
            ("Segments waiting", str(len(stuck))),
            ("By status", breakdown),
            ("Oldest waiting", f"{stuck_minutes} min"),
            ("Check", "Worker logs (transcription_worker / candidate_worker) and Deepgram/LLM keys."),
        ],
        accent="#d97706",
    )
    if await notify(db, "pipeline_stall", subject, html):
        return [subject]
    return []


async def _check_disk_pressure(db: AsyncSession) -> List[str]:
    """Alert when the scratch filesystem is nearly full."""
    from packages.shared.storage import storage_manager

    try:
        free_bytes = shutil.disk_usage(str(storage_manager.scratch_dir)).free
    except OSError:
        return []

    free_gb = free_bytes / (1024 ** 3)
    if free_gb >= settings.DISK_ALERT_FREE_GB:
        return []

    used_bytes, _ = storage_manager.get_scratch_usage()
    subject = f"Scratch disk almost full ({free_gb:.1f} GB free)"
    html = render_email(
        subject,
        "Free disk space on the capture volume is running low. New captures pause "
        "when the disk fills, so streams will stop being clipped until space is freed "
        "or the volume is enlarged.",
        [
            ("Free space", f"{free_gb:.1f} GB"),
            ("Scratch used", f"{used_bytes / (1024 ** 3):.1f} GB"),
            ("Threshold", f"{settings.DISK_ALERT_FREE_GB:.1f} GB"),
        ],
        accent="#d97706",
    )
    if await notify(db, "disk_pressure", subject, html):
        return [subject]
    return []


async def evaluate_alerts(db: AsyncSession) -> List[str]:
    """
    Run every operational check and email the operator about anything broken.

    Returns the subjects of the alerts that were actually sent, so the caller
    can log them. Safe to call repeatedly; de-duplication lives in ``notify``.
    """
    if not settings.ALERTS_ENABLED:
        return []
    fired: List[str] = []
    for check in (_check_capture_stalls, _check_pipeline_stall, _check_disk_pressure):
        try:
            fired.extend(await check(db))
        except Exception as e:
            logger.error(f"Alert check {check.__name__} failed: {e}")
    return fired
