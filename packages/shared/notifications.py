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
from html import escape
import logging
import shutil
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Tuple

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.enums import PlatformType, StreamerStatus, SessionStatus, SegmentStatus
from packages.shared.models import (
    AccessGrant,
    Clip,
    Segment,
    StreamSession,
    Streamer,
    SystemConfig,
    User,
    UserStreamerAccess,
)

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
    for check in (
        _check_capture_stalls,
        _check_pipeline_stall,
        _check_disk_pressure,
        _check_clip_digests,
    ):
        try:
            fired.extend(await check(db))
        except Exception as e:
            logger.error(f"Alert check {check.__name__} failed: {e}")
    return fired


# --------------------------------------------------------------------------- #
# Role-based Streamer Live & Clip Digest Emails (Admin + Clipper)
# --------------------------------------------------------------------------- #
def render_studio_email(
    badge: str,
    title: str,
    intro: str,
    details: Optional[List[Tuple[str, str]]] = None,
    highlights: Optional[List[str]] = None,
    accent: str = "#ff4d2e",
) -> str:
    """Branded Clip Studio HTML email matching the studio dark/tally aesthetic."""
    rows = "".join(
        f'<tr>'
        f'<td style="padding:7px 16px 7px 0;color:#94a3b8;font-size:12px;'
        f'font-weight:600;text-transform:uppercase;letter-spacing:0.05em;white-space:nowrap;vertical-align:top;">{escape(label)}</td>'
        f'<td style="padding:7px 0;color:#f8fafc;font-size:14px;font-weight:500;">{escape(value)}</td>'
        f'</tr>'
        for label, value in (details or [])
    )
    hl_block = ""
    if highlights:
        items = "".join(
            f'<li style="margin:6px 0;color:#cbd5e1;font-size:13px;line-height:1.45;">{escape(item)}</li>'
            for item in highlights[:4]
        )
        hl_block = (
            '<div style="margin-top:16px;padding:14px 16px;background:#0b0f19;border:1px solid #263044;border-radius:10px;">'
            '<div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#94a3b8;margin-bottom:6px;">Recent Headlines</div>'
            f'<ul style="margin:0;padding-left:18px;">{items}</ul>'
            '</div>'
        )
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
</head>
<body style="margin:0;padding:28px 12px;background:#0b0f19;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <div style="max-width:540px;margin:0 auto;background:#151a26;border:1px solid #263044;border-radius:16px;overflow:hidden;box-shadow:0 8px 24px rgba(0,0,0,0.35);">
    <div style="height:4px;background:{accent};"></div>
    <div style="padding:18px 24px;border-bottom:1px solid #263044;background:#111622;display:flex;align-items:center;justify-content:space-between;">
      <span style="font-size:14px;font-weight:700;letter-spacing:0.02em;color:#f8fafc;">{escape(settings.APP_NAME)}</span>
      <span style="display:inline-block;padding:3px 10px;border-radius:999px;background:{accent}22;border:1px solid {accent}55;color:{accent};font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;">{escape(badge)}</span>
    </div>
    <div style="padding:24px;">
      <h1 style="margin:0 0 10px;font-size:20px;line-height:1.3;color:#ffffff;">{escape(title)}</h1>
      <p style="margin:0 0 18px;font-size:14px;line-height:1.55;color:#cbd5e1;">{escape(intro)}</p>
      <div style="padding:12px 16px;background:#0f1420;border:1px solid #263044;border-radius:12px;">
        <table role="presentation" cellpadding="0" cellspacing="0" width="100%">{rows}</table>
      </div>
      {hl_block}
      <div style="margin-top:20px;padding-top:14px;border-top:1px solid #263044;font-size:12px;color:#64748b;">
        Sent to your {escape(settings.APP_NAME)} account email.
      </div>
    </div>
  </div>
</body>
</html>"""


async def _recipients_for_streamer(db: AsyncSession, streamer_id: int) -> List[Tuple[str, str]]:
    """
    Return unique (recipient_key, email) pairs for a streamer:
    - All active admin users with an email
    - All active, non-expired clippers granted access to this streamer
    - Operator ALERT_EMAIL_TO fallback if not already in the list
    """
    now = datetime.now(timezone.utc)
    admins = (await db.execute(
        select(User).where(User.is_active == True, User.is_admin == True)
    )).scalars().all()

    clippers = (await db.execute(
        select(User)
        .join(UserStreamerAccess, UserStreamerAccess.user_id == User.id)
        .where(
            User.is_active == True,
            User.is_admin == False,
            UserStreamerAccess.streamer_id == streamer_id,
        )
    )).scalars().all()

    recipients: List[Tuple[str, str]] = []
    seen_emails: set = set()

    for u in admins:
        email = (u.email or "").strip()
        if email and "@" in email and email.lower() not in seen_emails:
            seen_emails.add(email.lower())
            recipients.append((f"u{u.id}", email))

    for u in clippers:
        email = (u.email or "").strip()
        if not email or "@" not in email or email.lower() in seen_emails:
            continue
        # Skip clippers whose latest grant is revoked or expired.
        grant = (await db.execute(
            select(AccessGrant)
            .where(AccessGrant.user_id == u.id)
            .order_by(AccessGrant.id.desc())
            .limit(1)
        )).scalar_one_or_none()
        if grant is not None:
            if grant.revoked_at is not None:
                continue
            if grant.expires_at is not None:
                exp = _as_utc(grant.expires_at)
                if exp <= now:
                    continue
        seen_emails.add(email.lower())
        recipients.append((f"u{u.id}", email))

    fallback = (settings.ALERT_EMAIL_TO or "").strip()
    if fallback and "@" in fallback and fallback.lower() not in seen_emails:
        recipients.append(("op", fallback))

    return recipients


async def _send_with_cooldown(
    db: AsyncSession,
    cooldown_key: str,
    cooldown_minutes: int,
    subject: str,
    html: str,
    to_email: str,
) -> bool:
    now = datetime.now(timezone.utc)
    last = await _last_sent_at(db, cooldown_key)
    if last is not None and (now - last) < timedelta(minutes=cooldown_minutes):
        return False
    if await send_email(subject, html, to=to_email):
        await _mark_sent(db, cooldown_key, now)
        return True
    return False


async def notify_streamer_live(db: AsyncSession, streamer: Streamer) -> int:
    """
    Notify admins and assigned clippers when a streamer goes live and capture begins.
    Returns the number of emails sent.
    """
    if not settings.RESEND_API_KEY:
        return 0
    name = (streamer.display_name or streamer.channel_id or "Streamer").strip()
    platform = (streamer.platform or "live").capitalize()
    subject = f"{name} is live on {platform} — capturing moments now"
    html = render_studio_email(
        badge="LIVE NOW",
        title=f"{name} is live",
        intro=f"{name} just went live on {platform} and live moments have started capturing.",
        details=[
            ("Streamer", name),
            ("Platform", platform),
            ("Status", "Capturing live moments"),
        ],
        accent="#ff4d2e",
    )
    sent = 0
    for rec_key, email in await _recipients_for_streamer(db, streamer.id):
        key = f"live_alert:{streamer.id}:{rec_key}"
        if await _send_with_cooldown(db, key, 45, subject, html, email):
            sent += 1
    return sent


async def _check_clip_digests(db: AsyncSession) -> List[str]:
    """
    Notify admins and assigned clippers when a streamer has 2+ new clips
    in the last 60 minutes (60-minute cooldown per streamer + recipient).
    """
    if not settings.RESEND_API_KEY:
        return []
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=60)

    streamers = (await db.execute(
        select(Streamer).where(Streamer.is_monitored == True)
    )).scalars().all()

    fired: List[str] = []
    for streamer in streamers:
        recent_clips = (await db.execute(
            select(Clip)
            .where(Clip.streamer_id == streamer.id, Clip.created_at >= cutoff)
            .order_by(Clip.created_at.desc())
            .limit(20)
        )).scalars().all()
        count = len(recent_clips)
        if count < 2:
            continue

        name = (streamer.display_name or streamer.channel_id or "Streamer").strip()
        platform = (streamer.platform or "live").capitalize()
        subject = f"{name} has {count} new clips in the last 60 minutes"
        headlines = [
            (c.title or "").strip()
            for c in recent_clips
            if (c.title or "").strip()
        ][:3]
        html = render_studio_email(
            badge="NEW CLIPS",
            title=f"{count} new clips from {name}",
            intro=f"{name} has {count} clips from the last 60 minutes. You might find something good to post.",
            details=[
                ("Streamer", name),
                ("Platform", platform),
                ("New clips (60m)", str(count)),
            ],
            highlights=headlines,
            accent="#ff4d2e",
        )
        for rec_key, email in await _recipients_for_streamer(db, streamer.id):
            key = f"clip_digest:{streamer.id}:{rec_key}"
            if await _send_with_cooldown(db, key, 60, subject, html, email):
                fired.append(f"{subject} -> {email}")
    return fired
