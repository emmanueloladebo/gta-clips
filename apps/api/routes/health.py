"""
System health check and credentials blocker tracking.
"""
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared import notifications
from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import User
from packages.shared.platform_status import get_platform_status, get_status_notice
from packages.shared.schemas import HealthStatusResponse
from packages.shared.storage import storage_manager
from apps.api.auth import (
    require_admin_user,
    get_current_user,
    get_allowed_streamer_ids,
)

router = APIRouter(prefix="/api/health", tags=["health"])


def get_credentials_blockers() -> List[str]:
    """Returns list of pending external credentials required for live production."""
    blockers = []
    if not (settings.TWITCH_CLIENT_ID and settings.TWITCH_CLIENT_SECRET):
        blockers.append("Twitch Helix API: TWITCH_CLIENT_ID or TWITCH_CLIENT_SECRET missing (fallback Streamlink probe active)")
    if not settings.DEEPGRAM_API_KEY:
        blockers.append("Deepgram Speech-to-Text: DEEPGRAM_API_KEY missing (mock audio intelligence active)")
    if not settings.GROQ_API_KEY:
        blockers.append("Groq LLM Highlights: GROQ_API_KEY missing (mock JSON highlights active)")
    if not (settings.R2_ACCESS_KEY_ID and settings.R2_SECRET_ACCESS_KEY and settings.R2_ENDPOINT_URL):
        blockers.append("Cloudflare R2: S3 API credentials missing (mock cloud storage active)")
    if not settings.ZERNIO_API_KEY:
        blockers.append("Zernio Social Publishing: ZERNIO_API_KEY missing (mock publisher active)")
    return blockers


@router.get("", response_model=HealthStatusResponse)
async def health_check(
    db: AsyncSession = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    """Liveness probe. Stays public so monitoring and deploys need no token.

    The credential blocker list names which integrations are still mocked, so it
    is only filled in for an authenticated admin.
    """
    db_ok = False
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    scratch_ok = storage_manager.scratch_dir.exists()
    r2_ok = not storage_manager.mock_mode or storage_manager.mock_r2_dir.exists()
    blockers = get_credentials_blockers() if (user and user.is_admin) else []

    return HealthStatusResponse(
        status="healthy" if db_ok and scratch_ok else "degraded",
        environment=settings.APP_ENV,
        database_connected=db_ok,
        storage_r2_healthy=r2_ok,
        scratch_disk_healthy=scratch_ok,
        workers_active=1,
        auto_post_enabled=settings.AUTO_POST_ENABLED,
        blockers=blockers
    )


@router.get("/status")
async def platform_status(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Public platform status, scrubbed of streamer names for anonymous visitors.

    Signed-in clippers see only the streamers assigned to them. Admins see every
    monitored streamer. The public status page gets aggregate counts and the
    admin-published notice so a stale token can never lock it out.
    """
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    user: Optional[User] = None
    if token:
        try:
            user = await get_current_user(token, db)
        except Exception:
            user = None

    if user and not user.is_admin:
        allowed = await get_allowed_streamer_ids(user, db)
        status = await get_platform_status(db, allowed)
    else:
        status = await get_platform_status(db, None)
        if not (user and user.is_admin):
            status["streamers"] = []
    status["notice"] = await get_status_notice(db)
    return status


@router.get("/blockers")
async def list_blockers(user: User = Depends(require_admin_user)):
    """Detailed blocker status for setup guidance."""
    return {
        "total_blockers": len(get_credentials_blockers()),
        "blockers": get_credentials_blockers(),
        "ready_for_production": len(get_credentials_blockers()) == 0,
        "instructions": "Add required credentials in cloud .env to switch from mock mode to live production."
    }


@router.post("/alerts/test")
async def send_test_alert(user: User = Depends(require_admin_user)):
    """Send a test email through Resend to verify operational alerting is configured."""
    html = notifications.render_email(
        "Alerts are wired up",
        "This is a test notification. If you received it, the platform will email you "
        "here when a stream stops clipping (capture/cookie failure, stalled pipeline) "
        "or the scratch disk runs low.",
        [
            ("Recipient", settings.ALERT_EMAIL_TO or "(not set)"),
            ("Environment", settings.APP_ENV),
        ],
        accent="#16a34a",
    )
    sent = await notifications.send_email("Clipping alerts test", html)
    return {
        "sent": sent,
        "recipient": settings.ALERT_EMAIL_TO or None,
        "configured": bool(settings.RESEND_API_KEY and settings.ALERT_EMAIL_TO),
    }
