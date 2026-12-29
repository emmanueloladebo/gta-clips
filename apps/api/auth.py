"""
Authentication and security helpers for FastAPI.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, Set, Tuple
import hashlib
import hmac
import logging
import secrets
import jwt
import bcrypt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import DeviceSession, User, UserStreamerAccess

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token", auto_error=False)

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"
MEDIA_COOKIE_NAME = "clip_session"
DEVICE_COOKIE_NAME = "clip_device"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire, "iat": datetime.now(timezone.utc)})
    encoded_jwt = jwt.encode(to_encode, settings.SESSION_SECRET, algorithm=ALGORITHM)
    return encoded_jwt


async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db)
) -> Optional[User]:
    if not token:
        return None

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SESSION_SECRET, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except jwt.PyJWTError:
        raise credentials_exception

    stmt = select(User).where(User.username == username)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if user is None:
        raise credentials_exception
    # Tokens minted before the last revocation are dead.
    token_gen = payload.get("gen", 0)
    if token_gen != (user.token_generation or 0):
        raise credentials_exception
    # A token tied to a device dies if that device is revoked.
    did = payload.get("did")
    if did and not await device_session_is_active(db, user.id, did):
        raise credentials_exception
    return user


async def user_has_current_access(db: AsyncSession, user: User) -> bool:
    """False when the user's access grant has expired."""
    from packages.shared.activity import get_active_grant, grant_is_expired

    return not grant_is_expired(await get_active_grant(db, user.id))


async def _assert_access_current(db: AsyncSession, user: User) -> None:
    """Reject a user whose trial grant has run out on every request, not just at login."""
    if not await user_has_current_access(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This trial has ended. Ask your administrator for continued access.",
        )


async def require_billing_user(
    user: Optional[User] = Depends(get_current_user),
) -> User:
    """Signed-in, active account even after its trial/plan grant expired.

    Used only for profile, logout and billing routes so an expired clipper can
    still sign in, see the billing page, and pay. Streamers, clips and downloads
    keep using ``require_current_user`` and stay locked.
    """
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user account")
    return user


async def require_current_user(
    user: Optional[User] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user account")
    await _assert_access_current(db, user)
    return user


async def require_admin_user(
    user: User = Depends(require_current_user)
) -> User:
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return user


async def get_allowed_streamer_ids(user: User, db: AsyncSession) -> Optional[Set[int]]:
    """
    Returns None for admins (unrestricted access), or the set of streamer IDs
    explicitly assigned to a non-admin clipper user.
    """
    if user.is_admin:
        return None
    rows = (
        await db.execute(
            select(UserStreamerAccess.streamer_id).where(UserStreamerAccess.user_id == user.id)
        )
    ).scalars().all()
    return set(rows)


async def ensure_streamer_access(user: User, streamer_id: int, db: AsyncSession) -> None:
    """Raise 403 if a non-admin user tries to access an unassigned streamer."""
    allowed = await get_allowed_streamer_ids(user, db)
    if allowed is not None and streamer_id not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this streamer"
        )


# Trial accounts see only mid-band clips. Below 75 is too weak to show off the
# product; 88 and above is the paid tier's best work.
TRIAL_CLIP_MIN_SCORE = 75.0
TRIAL_CLIP_MAX_SCORE = 88.0
TRIAL_LOCKED_CLIPS_HEADER = "X-Trial-Locked-Clips"


async def is_trial_user(db: AsyncSession, user: User) -> bool:
    """True when a non-admin account is on an unrevoked trial grant."""
    if getattr(user, "is_admin", False):
        return False
    from packages.shared.activity import get_active_grant

    grant = await get_active_grant(db, user.id)
    return bool(grant is not None and grant.access_type == "trial")


def trial_clip_unlocked(clip) -> bool:
    """Trial-visible clips score from 75 up to (not including) 88."""
    score = getattr(clip, "score", None)
    if score is None:
        return False
    try:
        value = float(score)
    except (TypeError, ValueError):
        return False
    return TRIAL_CLIP_MIN_SCORE <= value < TRIAL_CLIP_MAX_SCORE


async def ensure_trial_clip_access(db: AsyncSession, user: User, clip) -> None:
    """Block a trial account from a clip outside its visible score band."""
    if await is_trial_user(db, user) and not trial_clip_unlocked(clip):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This clip is not included in the free trial. Trial accounts can open "
                "clips scored 75 to 87.9. Choose a paid plan to unlock all clips."
            ),
        )


async def ensure_paid_segments_access(db: AsyncSession, user: User) -> None:
    """Raw Segments are reserved for paid and admin accounts."""
    if await is_trial_user(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Segments are available on paid plans. Choose a paid plan to search, "
                "watch, download or cut clips from raw segments."
            ),
        )


async def resolve_user_from_token_str(token: Optional[str], db: AsyncSession) -> Optional[User]:
    """Decode a raw JWT string (e.g. from a download query param) into an active User."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.SESSION_SECRET, algorithms=[ALGORITHM])
        username: Optional[str] = payload.get("sub")
        if not username:
            return None
    except jwt.PyJWTError:
        return None
    user = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
    if not user or not user.is_active:
        return None
    if payload.get("gen", 0) != (user.token_generation or 0):
        return None
    did = payload.get("did")
    if did and not await device_session_is_active(db, user.id, did):
        return None
    from packages.shared.activity import get_active_grant, grant_is_expired

    if grant_is_expired(await get_active_grant(db, user.id)):
        return None
    return user


async def seed_initial_admin(db: AsyncSession) -> None:
    """Create the first admin on an empty database.

    There is no fixed default password. Set INITIAL_ADMIN_PASSWORD to choose one;
    otherwise a random password is generated and logged once so the operator can
    sign in and change it.
    """
    stmt = select(User)
    result = await db.execute(stmt)
    existing_user = result.scalars().first()
    if not existing_user:
        password = (settings.INITIAL_ADMIN_PASSWORD or "").strip()
        generated = False
        if len(password) < 12:
            password = secrets.token_urlsafe(18)
            generated = True
        admin_user = User(
            username="admin",
            email="admin@gta6clips.internal",
            hashed_password=get_password_hash(password),
            is_active=True,
            is_admin=True,
        )
        db.add(admin_user)
        await db.commit()
        if generated:
            logger.warning(
                "Created admin account with generated password: %s (change it after sign-in)",
                password,
            )


# ---------------------------------------------------------------------------
# Signed media cookie — authenticates <video src>, <img src>, and downloads
# without putting a JWT in the URL or requiring JavaScript fetch headers.
#
# Format: user_id.expires_unix.gen.signature
# Signature: HMAC-SHA256 of "user_id.expires_unix.gen" with SESSION_SECRET.
# ---------------------------------------------------------------------------

def _sign_media_value(user_id: int, expires: int, gen: int) -> str:
    msg = f"{user_id}.{expires}.{gen}"
    sig = hmac.new(settings.SESSION_SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{msg}.{sig}"


def sign_media_cookie(user: User) -> str:
    expires = int((datetime.now(timezone.utc) + timedelta(seconds=settings.MEDIA_COOKIE_MAX_AGE)).timestamp())
    return _sign_media_value(user.id, expires, user.token_generation or 0)


def set_media_cookie(response: Response, user: User) -> None:
    is_https = settings.PUBLIC_BASE_URL.startswith("https")
    response.set_cookie(
        key=MEDIA_COOKIE_NAME,
        value=sign_media_cookie(user),
        max_age=settings.MEDIA_COOKIE_MAX_AGE,
        httponly=True,
        secure=is_https,
        samesite="lax",
        path="/api/clips",
    )


def clear_media_cookie(response: Response) -> None:
    response.delete_cookie(key=MEDIA_COOKIE_NAME, path="/api/clips")


def verify_media_cookie(request: Request) -> Optional[Tuple[int, int]]:
    """Return (user_id, generation) if the cookie is valid and not expired."""
    raw = request.cookies.get(MEDIA_COOKIE_NAME)
    if not raw:
        return None
    parts = raw.split(".")
    if len(parts) != 4:
        return None
    try:
        user_id, expires_str, gen_str, sig = parts
        user_id = int(user_id)
        expires = int(expires_str)
        gen = int(gen_str)
    except (ValueError, TypeError):
        return None
    # Verify signature
    expected = hmac.new(
        settings.SESSION_SECRET.encode(),
        f"{user_id}.{expires}.{gen}".encode(),
        hashlib.sha256,
    ).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected):
        return None
    # Check expiry
    if datetime.now(timezone.utc).timestamp() > expires:
        return None
    return user_id, gen


async def require_media_auth(request: Request, db: AsyncSession) -> User:
    """Authenticate a media request via cookie, then fall back to Bearer token.

    Used by stream/preview/thumbnail/download endpoints — anything that the
    browser loads as an <img>, <video>, or <a download>.
    """
    # Try cookie first (set by login / /me)
    cookie = verify_media_cookie(request)
    if cookie is not None:
        user_id, gen = cookie
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if (
            user
            and user.is_active
            and gen == (user.token_generation or 0)
            and await user_has_current_access(db, user)
        ):
            return user

    # Fall back to Bearer header for API clients
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:]
        user = await resolve_user_from_token_str(token, db)
        if user:
            return user

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")


# ---------------------------------------------------------------------------
# Two-device sign-in limit.
#
# The raw device id lives in a long-lived, signed, httponly cookie. Only its
# SHA-256 hash is stored, so the database cannot be used to reconstruct a
# working cookie. A returning browser reuses its row; a third distinct browser
# is refused at login instead of silently kicking one of the others off.
# ---------------------------------------------------------------------------

DEVICE_ALLOWED = "allowed"
DEVICE_NEW = "new"
DEVICE_LIMIT = "limit"
DEVICE_REVOKED = "revoked"


def hash_device_id(raw_device_id: str) -> str:
    return hashlib.sha256(raw_device_id.encode("utf-8")).hexdigest()


def _sign_device_value(raw_device_id: str) -> str:
    sig = hmac.new(
        settings.SESSION_SECRET.encode(),
        f"device:{raw_device_id}".encode(),
        hashlib.sha256,
    ).hexdigest()[:32]
    return f"{raw_device_id}.{sig}"


def verify_device_cookie(value: Optional[str]) -> Optional[str]:
    """Return the raw device id if the signed cookie is intact."""
    if not value:
        return None
    try:
        raw, sig = value.split(".", 1)
    except ValueError:
        return None
    if not raw or not sig:
        return None
    expected = hmac.new(
        settings.SESSION_SECRET.encode(),
        f"device:{raw}".encode(),
        hashlib.sha256,
    ).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected):
        return None
    return raw


def set_device_cookie(response: Response, raw_device_id: str) -> None:
    is_https = settings.PUBLIC_BASE_URL.startswith("https")
    response.set_cookie(
        key=DEVICE_COOKIE_NAME,
        value=_sign_device_value(raw_device_id),
        max_age=settings.DEVICE_COOKIE_MAX_AGE,
        httponly=True,
        secure=is_https,
        samesite="lax",
        path="/",
    )


def _device_label(user_agent: Optional[str]) -> str:
    """A short, human-readable name for the device list."""
    ua = (user_agent or "").lower()
    if "iphone" in ua:
        return "iPhone"
    if "ipad" in ua:
        return "iPad"
    if "android" in ua:
        return "Android"
    if "macintosh" in ua or "mac os" in ua:
        return "Mac"
    if "windows" in ua:
        return "Windows"
    if "linux" in ua:
        return "Linux"
    return "Browser"


def _request_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client:
        return (request.client.host or "")[:64] or None
    return None


def _request_user_agent(request: Request) -> Optional[str]:
    ua = request.headers.get("user-agent")
    return ua[:255] if ua else None


async def device_session_is_active(db: AsyncSession, user_id: int, device_hash: str) -> bool:
    row = (
        await db.execute(
            select(DeviceSession.id).where(
                DeviceSession.user_id == user_id,
                DeviceSession.device_id == device_hash,
                DeviceSession.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    return row is not None


async def register_login_device(
    db: AsyncSession,
    user: User,
    request: Request,
) -> Tuple[str, str]:
    """
    Resolve (or register) the browser a clipper is signing in from.

    Returns ``(raw_device_id, status)`` where status is one of
    ``allowed`` (existing device), ``new`` (slot consumed), ``limit`` (third
    device refused) or ``revoked`` (an admin signed this device out).
    The caller commits when the status is ``allowed`` or ``new``.
    """
    raw = verify_device_cookie(request.cookies.get(DEVICE_COOKIE_NAME))
    if raw is None:
        raw = secrets.token_urlsafe(32)

    device_hash = hash_device_id(raw)
    now = datetime.now(timezone.utc)
    user_agent = _request_user_agent(request)
    ip_address = _request_ip(request)

    existing = (
        await db.execute(
            select(DeviceSession).where(
                DeviceSession.user_id == user.id,
                DeviceSession.device_id == device_hash,
            )
        )
    ).scalars().first()

    if existing is not None:
        if existing.revoked_at is not None:
            return raw, DEVICE_REVOKED
        existing.last_seen_at = now
        if user_agent:
            existing.user_agent = user_agent
        if ip_address:
            existing.ip_address = ip_address
        return raw, DEVICE_ALLOWED

    active_count = (
        await db.execute(
            select(func.count(DeviceSession.id)).where(
                DeviceSession.user_id == user.id,
                DeviceSession.revoked_at.is_(None),
            )
        )
    ).scalar_one()
    if active_count >= settings.MAX_DEVICES_PER_USER:
        return raw, DEVICE_LIMIT

    db.add(
        DeviceSession(
            user_id=user.id,
            device_id=device_hash,
            label=_device_label(user_agent),
            user_agent=user_agent,
            ip_address=ip_address,
            first_seen_at=now,
            last_seen_at=now,
        )
    )
    return raw, DEVICE_NEW


async def touch_login_device(db: AsyncSession, user: User, request: Request) -> Optional[str]:
    """Refresh last-seen for an already known device. Returns the raw id if known."""
    raw = verify_device_cookie(request.cookies.get(DEVICE_COOKIE_NAME))
    if raw is None:
        return None
    device_hash = hash_device_id(raw)
    row = (
        await db.execute(
            select(DeviceSession).where(
                DeviceSession.user_id == user.id,
                DeviceSession.device_id == device_hash,
                DeviceSession.revoked_at.is_(None),
            )
        )
    ).scalars().first()
    if row is None:
        return None
    row.last_seen_at = datetime.now(timezone.utc)
    ip_address = _request_ip(request)
    if ip_address:
        row.ip_address = ip_address
    return raw
