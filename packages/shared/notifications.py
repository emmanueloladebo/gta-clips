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
import time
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
# How long to stop calling Resend after it rejects us (quota or outage).
PROVIDER_BACKOFF_SECONDS = 15 * 60
_PROVIDER_COOLDOWN_UNTIL = 0.0

# Addresses that can never be delivered still count against the provider quota,
# so they are skipped before any send is attempted.
_UNDELIVERABLE_SUFFIXES = (".internal", ".local", ".localhost", ".invalid")


def _deliverable(email: Optional[str]) -> bool:
    clean = (email or "").strip().lower()
    if "@" not in clean or " " in clean:
        return False
    return not clean.endswith(_UNDELIVERABLE_SUFFIXES)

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
    global _PROVIDER_COOLDOWN_UNTIL
    recipient = (to or settings.ALERT_EMAIL_TO or "").strip()
    if not settings.RESEND_API_KEY:
        logger.warning("Alert email skipped: RESEND_API_KEY is not configured")
        return False
    if not recipient:
        logger.warning("Alert email skipped: ALERT_EMAIL_TO is not configured")
        return False

    # After a quota/outage rejection, stop calling the provider for a while.
    # Digests otherwise retry every worker cycle and fill the log.
    if time.monotonic() < _PROVIDER_COOLDOWN_UNTIL:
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
            if resp.status_code == 429 or resp.status_code >= 500:
                _PROVIDER_COOLDOWN_UNTIL = time.monotonic() + PROVIDER_BACKOFF_SECONDS
                logger.warning(
                    "Pausing outbound email for %s minutes after a provider rejection",
                    PROVIDER_BACKOFF_SECONDS // 60,
                )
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
def _email_shell(
    badge: str,
    title: str,
    intro: str,
    body_html: str = "",
    accent: str = "#ff4d4d",
    cta_label: Optional[str] = None,
    cta_url: Optional[str] = None,
    footer_note: Optional[str] = None,
) -> str:
    """Modern, clean, mobile-friendly email shell compatible with Gmail/Outlook/Apple Mail."""
    app_name = escape(settings.APP_NAME or "Klypa")
    safe_badge = escape((badge or "UPDATE").upper())
    safe_title = escape(title)
    safe_intro = escape(intro).replace("\n", "<br>")
    safe_footer = escape(footer_note or f"Sent to your {settings.APP_NAME or 'Klypa'} account email.")

    cta_html = ""
    if cta_label and cta_url:
        cta_html = (
            f'<div style="margin:24px 0 4px;">'
            f'<a href="{escape(cta_url, quote=True)}" '
            f'style="display:inline-block;padding:12px 22px;background:{accent};color:#150a12;'
            f'text-decoration:none;border-radius:10px;font-size:14px;font-weight:700;'
            f'letter-spacing:0.01em;">{escape(cta_label)}</a>'
            f'</div>'
        )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark light">
<meta name="supported-color-schemes" content="dark light">
<title>{safe_title}</title>
<style>
  @media (prefers-color-scheme: dark) {{
    body {{ background-color: #0d081a !important; }}
  }}
</style>
</head>
<body style="margin:0;padding:0;background:#0d081a;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#0d081a;padding:32px 14px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#130e21;border:1px solid #2a2140;border-radius:18px;overflow:hidden;">
          <tr>
            <td style="height:3px;background:{accent};font-size:0;line-height:0;">&nbsp;</td>
          </tr>
          <tr>
            <td style="padding:20px 28px;border-bottom:1px solid #2a2140;background:#0f0a1d;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="font-size:15px;font-weight:800;letter-spacing:-0.01em;color:#f8fafc;">
                    {app_name}
                  </td>
                  <td align="right">
                    <span style="display:inline-block;padding:4px 11px;border-radius:999px;background:{accent}1f;border:1px solid {accent}55;color:{accent};font-size:10px;font-weight:700;letter-spacing:0.09em;text-transform:uppercase;">
                      {safe_badge}
                    </span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td style="padding:28px 28px 24px;">
              <h1 style="margin:0 0 10px;font-size:22px;line-height:1.25;font-weight:800;letter-spacing:-0.02em;color:#ffffff;">
                {safe_title}
              </h1>
              <p style="margin:0 0 18px;font-size:14px;line-height:1.65;color:#cbd5e1;">
                {safe_intro}
              </p>
              {body_html}
              {cta_html}
            </td>
          </tr>
          <tr>
            <td style="padding:16px 28px 22px;border-top:1px solid #2a2140;background:#0f0a1d;font-size:12px;line-height:1.5;color:#64748b;">
              {safe_footer}
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def render_email(
    title: str,
    intro: str,
    details: Optional[List[Tuple[str, str]]] = None,
    accent: str = "#ff4d4d",
    badge: str = "ALERT",
    cta_label: Optional[str] = None,
    cta_url: Optional[str] = None,
) -> str:
    """Modern, clean HTML for operational alerts and notices."""
    body_html = ""
    if details:
        rows = "".join(
            f'<tr>'
            f'<td style="padding:9px 14px;border-bottom:1px solid #2a2140;color:#94a3b8;font-size:12px;font-weight:600;white-space:nowrap;vertical-align:top;">{escape(str(label))}</td>'
            f'<td style="padding:9px 14px;border-bottom:1px solid #2a2140;color:#f1f5f9;font-size:13px;line-height:1.45;">{value}</td>'
            f'</tr>'
            for label, value in details
        )
        body_html = (
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="background:#19132b;border:1px solid #2a2140;border-radius:12px;overflow:hidden;">'
            f'{rows}</table>'
        )
    return _email_shell(
        badge=badge,
        title=title,
        intro=intro,
        body_html=body_html,
        accent=accent,
        cta_label=cta_label,
        cta_url=cta_url,
        footer_note=f"{settings.APP_NAME or 'Klypa'} · automated notification",
    )


def render_custom_email(
    title: str,
    message: str,
    badge: str = "MESSAGE",
    accent: str = "#ff4d4d",
    cta_label: Optional[str] = None,
    cta_url: Optional[str] = None,
) -> str:
    """Modern HTML for admin-composed announcements and personal clipper emails."""
    return _email_shell(
        badge=badge,
        title=title,
        intro=message,
        body_html="",
        accent=accent,
        cta_label=cta_label,
        cta_url=cta_url,
        footer_note=f"Sent by the {settings.APP_NAME or 'Klypa'} team.",
    )


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _segment_seconds_for(platform: str) -> int:
    name = (platform or "").lower()
    if name == PlatformType.TIKTOK.value:
        return settings.TIKTOK_SEGMENT_SECONDS
    if name == PlatformType.YOUTUBE.value:
        return settings.YOUTUBE_SEGMENT_SECONDS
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

        # Measure the quiet window against the capture session that is running
        # now. A new session restarts the clock: the silence before it belongs
        # to the previous stream, and counting it made "Capture stalled" mail
        # land in the same minute a stream went live.
        active_start = (await db.execute(
            select(func.max(StreamSession.started_at)).where(
                StreamSession.streamer_id == s.id,
                StreamSession.status == SessionStatus.ACTIVE.value,
            )
        )).scalar()

        if active_start is not None:
            active_start = _as_utc(active_start)
            latest_segment = (await db.execute(
                select(func.max(Segment.created_at))
                .select_from(Segment)
                .join(StreamSession, Segment.session_id == StreamSession.id)
                .where(
                    StreamSession.streamer_id == s.id,
                    StreamSession.status == SessionStatus.ACTIVE.value,
                )
            )).scalar()
            latest = active_start if latest_segment is None else max(_as_utc(latest_segment), active_start)
        else:
            # Live with no capture session means capture never started, so fall
            # back to the last segment from any session to catch that fault.
            last_segment = (await db.execute(
                select(func.max(Segment.created_at))
                .select_from(Segment)
                .join(StreamSession, Segment.session_id == StreamSession.id)
                .where(StreamSession.streamer_id == s.id)
            )).scalar()
            if last_segment is None:
                continue  # nothing has ever been captured for this streamer
            latest = _as_utc(last_segment)

        if (now - latest) <= threshold:
            continue

        quiet_minutes = int((now - latest).total_seconds() // 60)
        is_tiktok = (s.platform or "").lower() == PlatformType.TIKTOK.value
        hint = (
            "TikTok is refusing the capture request (expired cookie or rate-limited "
            "server IP) or every capture slot is busy. Check TIKTOK_COOKIE_* and "
            "MAX_CONCURRENT_STREAMS, then the worker log."
            if is_tiktok
            else "The stream may have ended, the capture URL is failing, or every "
            "capture slot is busy. Check the worker log."
        )
        subject = f"Capture stalled: {s.display_name} ({s.platform})"
        details = [
            ("Streamer", s.display_name),
            ("Platform", s.platform),
            ("Channel", s.channel_url),
            ("Quiet for", f"{quiet_minutes} min"),
        ]
        if active_start is not None:
            details.append(("Capturing since", active_start.strftime("%Y-%m-%d %H:%M UTC")))
        details.append(("Likely cause", hint))
        html = render_email(
            subject,
            f"<strong>{s.display_name}</strong> is marked live but has not produced a "
            f"new capture segment for {quiet_minutes} minutes, so nothing is being clipped.",
            details,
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
        _flush_live_digest,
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
    accent: str = "#ff4d4d",
) -> str:
    """Branded Klypa HTML email matching the studio dark/coral aesthetic."""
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
            '<div style="margin-top:16px;padding:14px 16px;background:#0d081a;border:1px solid #2a2140;border-radius:10px;">'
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
<body style="margin:0;padding:28px 12px;background:#0d081a;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <div style="max-width:540px;margin:0 auto;background:#130e21;border:1px solid #2a2140;border-radius:16px;overflow:hidden;box-shadow:0 8px 24px rgba(0,0,0,0.35);">
    <div style="height:4px;background:{accent};"></div>
    <div style="padding:18px 24px;border-bottom:1px solid #2a2140;background:#130e21;display:flex;align-items:center;justify-content:space-between;">
      <span style="font-size:14px;font-weight:700;letter-spacing:0.02em;color:#f8fafc;">{escape(settings.APP_NAME)}</span>
      <span style="display:inline-block;padding:3px 10px;border-radius:999px;background:{accent}22;border:1px solid {accent}55;color:{accent};font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;">{escape(badge)}</span>
    </div>
    <div style="padding:24px;">
      <h1 style="margin:0 0 10px;font-size:20px;line-height:1.3;color:#ffffff;">{escape(title)}</h1>
      <p style="margin:0 0 18px;font-size:14px;line-height:1.55;color:#cbd5e1;">{escape(intro)}</p>
      <div style="padding:12px 16px;background:#19132b;border:1px solid #2a2140;border-radius:12px;">
        <table role="presentation" cellpadding="0" cellspacing="0" width="100%">{rows}</table>
      </div>
      {hl_block}
      <div style="margin-top:20px;padding-top:14px;border-top:1px solid #2a2140;font-size:12px;color:#64748b;">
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
        if _deliverable(email) and email.lower() not in seen_emails:
            seen_emails.add(email.lower())
            recipients.append((f"u{u.id}", email))

    for u in clippers:
        email = (u.email or "").strip()
        if not _deliverable(email) or email.lower() in seen_emails:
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
    if fallback and _deliverable(fallback) and fallback.lower() not in seen_emails:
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


# --------------------------------------------------------------------------- #
# Combined recipients and digest rendering
# --------------------------------------------------------------------------- #
async def _recipient_directory(db: AsyncSession) -> List[dict]:
    """
    Every email address that should receive digests, with the streamers it may see.

    One entry per address (admins, active clippers with access, and the operator
    fallback). This is what lets one email cover many streamers instead of one
    email per streamer per clipper.
    """
    now = datetime.now(timezone.utc)
    monitored_ids = set(
        (await db.execute(select(Streamer.id).where(Streamer.is_monitored == True))).scalars().all()  # noqa: E712
    )

    entries: dict = {}
    seen_emails: set = set()

    def add(key: str, email: str, is_admin: bool, streamer_ids: set) -> None:
        clean = (email or "").strip()
        if not _deliverable(clean) or clean.lower() in seen_emails:
            return
        seen_emails.add(clean.lower())
        entries[key] = {
            "key": key,
            "email": clean,
            "is_admin": is_admin,
            "streamer_ids": set(streamer_ids),
        }

    admins = (await db.execute(
        select(User).where(User.is_active == True, User.is_admin == True)  # noqa: E712
    )).scalars().all()
    for user in admins:
        add(f"u{user.id}", user.email, True, monitored_ids)

    access_rows = (await db.execute(
        select(User, UserStreamerAccess.streamer_id)
        .join(UserStreamerAccess, UserStreamerAccess.user_id == User.id)
        .where(User.is_active == True, User.is_admin == False)  # noqa: E712
    )).all()
    clipper_access: dict = {}
    clippers: dict = {}
    for user, streamer_id in access_rows:
        clippers[user.id] = user
        clipper_access.setdefault(user.id, set()).add(streamer_id)

    if clippers:
        grants = (await db.execute(
            select(AccessGrant).order_by(AccessGrant.id.desc())
        )).scalars().all()
        latest_grant: dict = {}
        for grant in grants:
            latest_grant.setdefault(grant.user_id, grant)

        for user_id, user in clippers.items():
            grant = latest_grant.get(user_id)
            if grant is not None:
                if grant.revoked_at is not None:
                    continue
                if grant.expires_at is not None and _as_utc(grant.expires_at) <= now:
                    continue
            add(f"u{user.id}", user.email, False, clipper_access.get(user_id, set()))

    fallback = (settings.ALERT_EMAIL_TO or "").strip()
    if fallback and "@" in fallback and fallback.lower() not in seen_emails:
        entries["op"] = {
            "key": "op",
            "email": fallback,
            "is_admin": True,
            "streamer_ids": set(monitored_ids),
        }

    return list(entries.values())


def render_digest_email(
    title: str,
    intro: str,
    groups: List[dict],
    accent: str = "#ff4d4d",
    badge: str = "DIGEST",
) -> str:
    """
    One email covering several streamers.

    Each group is {"name", "platform", "live", "count", "headlines"}. Everything
    is escaped; the layout collapses cleanly on a phone.
    """
    blocks = []
    for group in groups[:12]:
        name = escape(str(group.get("name") or "Streamer"))
        platform = escape(str(group.get("platform") or "").capitalize())
        live_pill = (
            '<span style="display:inline-block;margin-left:8px;padding:2px 8px;border-radius:999px;'
            'background:#ff4d4d22;border:1px solid #ff4d4d55;color:#ff4d4d;font-size:10px;'
            'font-weight:700;text-transform:uppercase;letter-spacing:0.06em;">LIVE NOW</span>'
            if group.get("live") else ""
        )
        count = int(group.get("count") or 0)
        count_line = f"{count} new clip{'s' if count != 1 else ''}" if count else "Live now"
        headlines = [h for h in (group.get("headlines") or []) if h][:3]
        hl_html = ""
        if headlines:
            items = "".join(
                f'<li style="margin:5px 0;color:#cbd5e1;font-size:13px;line-height:1.45;">{escape(h)}</li>'
                for h in headlines
            )
            hl_html = f'<ul style="margin:8px 0 0;padding-left:18px;">{items}</ul>'
        blocks.append(
            '<div style="margin:0 0 10px;padding:13px 15px;background:#19132b;border:1px solid #2a2140;border-radius:12px;">'
            f'<div style="font-size:14px;font-weight:700;color:#f8fafc;">{name}'
            f'<span style="margin-left:8px;font-size:11px;font-weight:600;color:#94a3b8;">{platform}</span>{live_pill}</div>'
            f'<div style="margin-top:3px;font-size:12px;color:#94a3b8;">{count_line}</div>'
            f'{hl_html}'
            '</div>'
        )

    if len(groups) > 12:
        blocks.append(
            f'<div style="font-size:12px;color:#94a3b8;">+{len(groups) - 12} more streamer(s) with new clips.</div>'
        )

    return _email_shell(
        badge=badge,
        title=title,
        intro=intro,
        body_html="".join(blocks),
        accent=accent,
        footer_note=f"Sent to your {settings.APP_NAME or 'Klypa'} account email. We group updates so your inbox stays quiet.",
    )


# --------------------------------------------------------------------------- #
# Live notices (deferred into one combined email)
# --------------------------------------------------------------------------- #
_LIVE_PENDING_PREFIX = "live_pending:"


async def _set_config(db: AsyncSession, key: str, value: str) -> None:
    row = (await db.execute(select(SystemConfig).where(SystemConfig.key == key))).scalar_one_or_none()
    if row:
        row.value = value
    else:
        db.add(SystemConfig(key=key, value=value))


async def notify_streamer_live(db: AsyncSession, streamer: Streamer) -> int:
    """
    Record that a streamer went live. The email itself is sent on the next
    flush, combined with every other streamer that went live in the same window,
    instead of one email per streamer.

    Returns 0 because nothing is sent synchronously now.
    """
    if not settings.RESEND_API_KEY:
        return 0
    await _set_config(
        db,
        f"{_LIVE_PENDING_PREFIX}{streamer.id}",
        datetime.now(timezone.utc).isoformat(),
    )
    return 0


async def _flush_live_digest(db: AsyncSession) -> List[str]:
    """Send one combined 'now live' email per recipient, then clear the queue."""
    if not settings.RESEND_API_KEY:
        return []
    rows = (await db.execute(
        select(SystemConfig).where(SystemConfig.key.like(f"{_LIVE_PENDING_PREFIX}%"))
    )).scalars().all()
    if not rows:
        return []

    streamer_ids = []
    for row in rows:
        try:
            streamer_ids.append(int(row.key.split(":", 1)[1]))
        except (ValueError, IndexError):
            continue
    if not streamer_ids:
        return []

    live = (await db.execute(
        select(Streamer).where(
            Streamer.id.in_(streamer_ids),
            Streamer.live_status == StreamerStatus.LIVE.value,
        )
    )).scalars().all()

    fired: List[str] = []
    failures = 0
    oldest_pending: Optional[datetime] = None
    for row in rows:
        try:
            stamp = datetime.fromisoformat(row.value)
            stamp = stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
            if oldest_pending is None or stamp < oldest_pending:
                oldest_pending = stamp
        except (TypeError, ValueError):
            continue

    if live:
        now = datetime.now(timezone.utc)
        for recipient in await _recipient_directory(db):
            visible = [s for s in live if s.id in recipient["streamer_ids"]]
            if not visible:
                continue
            key = f"live_digest:{recipient['key']}"
            last = await _last_sent_at(db, key)
            if last is not None and (now - last) < timedelta(minutes=settings.LIVE_DIGEST_COOLDOWN_MINUTES):
                continue  # already received a live notice recently, not a failure
            names = [(s.display_name or s.channel_id or "Streamer").strip() for s in visible]
            subject = (
                f"{names[0]} is live now" if len(names) == 1
                else f"{len(names)} streamers are live now"
            )
            groups = [
                {
                    "name": name,
                    "platform": s.platform,
                    "live": True,
                    "count": 0,
                    "headlines": [],
                }
                for name, s in zip(names, visible)
            ]
            html = render_digest_email(
                subject,
                "Live capture has started. Open the workspace to see moments as they become clips.",
                groups,
                badge="LIVE NOW",
            )
            if await send_email(subject, html, to=recipient["email"]):
                await _mark_sent(db, key, now)
                fired.append(f"{subject} -> {recipient['email']}")
            else:
                failures += 1

    # Keep the queue when a send failed (provider outage/quota) so the notice is
    # not lost; recipients who already got it are skipped by their cooldown on
    # the next pass. Abandoned pending rows expire after two hours.
    expired = oldest_pending is not None and (datetime.now(timezone.utc) - oldest_pending) > timedelta(hours=2)
    if failures and not expired:
        return fired

    for row in rows:
        await db.delete(row)
    await db.commit()
    return fired


async def _check_clip_digests(db: AsyncSession) -> List[str]:
    """
    One email per recipient covering every streamer with new clips.

    Previously this sent one email per streamer per recipient every hour, which
    is what exhausted the email quota. Now each address gets a single combined
    digest, at most once per hour, and only containing clips created since its
    previous digest.
    """
    if not settings.RESEND_API_KEY:
        return []
    now = datetime.now(timezone.utc)
    lookback = now - timedelta(hours=6)

    rows = (await db.execute(
        select(Clip, Streamer)
        .join(Streamer, Clip.streamer_id == Streamer.id)
        .where(Clip.created_at >= lookback)
        .order_by(Clip.created_at.desc())
    )).all()

    by_streamer: dict = {}
    for clip, streamer in rows:
        entry = by_streamer.setdefault(streamer.id, {"streamer": streamer, "clips": []})
        entry["clips"].append(clip)
    if not by_streamer:
        return []

    fired: List[str] = []
    interval = max(15, int(settings.DIGEST_INTERVAL_MINUTES))
    default_since = now - timedelta(minutes=interval)

    for recipient in await _recipient_directory(db):
        last = await _last_sent_at(db, f"clip_digest:{recipient['key']}")
        # One digest per recipient per interval, no matter how many streamers
        # produced clips in between.
        if last is not None and (now - last) < timedelta(minutes=interval):
            continue
        since = last or default_since

        groups = []
        for streamer_id, entry in by_streamer.items():
            if streamer_id not in recipient["streamer_ids"]:
                continue
            fresh = [c for c in entry["clips"] if _as_utc(c.created_at) > since]
            if not fresh:
                continue
            streamer = entry["streamer"]
            groups.append({
                "name": (streamer.display_name or streamer.channel_id or "Streamer").strip(),
                "platform": streamer.platform,
                "live": streamer.live_status == StreamerStatus.LIVE.value,
                "count": len(fresh),
                "headlines": [(c.title or "").strip() for c in fresh if (c.title or "").strip()],
            })

        if not groups:
            continue

        total = sum(group["count"] for group in groups)
        subject = (
            f"{total} new clip from {len(groups)} streamer"
            if total == 1 and len(groups) == 1
            else f"{total} new clips from {len(groups)} streamers"
        )
        html = render_digest_email(
            f"{total} new clip{'s' if total != 1 else ''} ready",
            "Here is everything new since your last digest, across the streamers you follow.",
            groups,
            badge="NEW CLIPS",
        )
        if await send_email(subject, html, to=recipient["email"]):
            await _mark_sent(db, f"clip_digest:{recipient['key']}", now)
            fired.append(f"{subject} -> {recipient['email']}")

    return fired
