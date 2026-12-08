"""
Authentication and security helpers for FastAPI.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, Set
import logging
import secrets
import jwt
import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import User, UserStreamerAccess

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token", auto_error=False)

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"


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
    to_encode.update({"exp": expire})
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
