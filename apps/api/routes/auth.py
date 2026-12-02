"""
Authentication API endpoints.
"""
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.database import get_db
from packages.shared.models import User, UserStreamerAccess, Streamer, AuditEvent
from packages.shared.schemas import UserCreate, UserResponse, TokenResponse, ClipperCreate, ClipperUpdate
from apps.api.auth import (
    verify_password, get_password_hash, create_access_token,
    require_current_user, require_admin_user,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _serialize_user(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        is_active=user.is_active,
        is_admin=user.is_admin,
        created_at=user.created_at,
        streamer_ids=[a.streamer_id for a in (user.streamer_access or [])],
    )


@router.post("/register", response_model=UserResponse)
async def register(payload: UserCreate, db: AsyncSession = Depends(get_db)):
    stmt = select(User).where((User.username == payload.username) | (User.email == payload.email))
    existing = (await db.execute(stmt)).scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="Username or email already exists")

    user = User(
        username=payload.username,
        email=payload.email,
        hashed_password=get_password_hash(payload.password),
        is_active=True,
        is_admin=False,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
async def login(form_data: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
    stmt = select(User).where(User.username == form_data.username)
    user = (await db.execute(stmt)).scalars().first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user account")
    token = create_access_token(data={"sub": user.username})
    return {"access_token": token, "token_type": "bearer", "user": _serialize_user(user)}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(require_current_user)):
    return _serialize_user(current_user)


@router.get("/users", response_model=List[UserResponse])
async def list_users(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """List all dashboard users and their assigned streamer IDs (admin only)."""
    users = (await db.execute(select(User).order_by(User.id.asc()))).scalars().all()
    return [_serialize_user(u) for u in users]


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_clipper_user(
    payload: ClipperCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Create a clipper account with access scoped to specific streamers (admin only)."""
    existing = (
        await db.execute(
            select(User).where((User.username == payload.username) | (User.email == payload.email))
        )
    ).scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="Username or email already exists")

    valid_ids = set()
    if payload.streamer_ids:
        rows = (
            await db.execute(select(Streamer.id).where(Streamer.id.in_(payload.streamer_ids)))
        ).scalars().all()
        valid_ids = set(rows)

    user = User(
        username=payload.username.strip(),
        email=payload.email.strip(),
        hashed_password=get_password_hash(payload.password),
        is_active=True,
        is_admin=False,
    )
    db.add(user)
    await db.flush()

    for sid in sorted(valid_ids):
        db.add(UserStreamerAccess(user_id=user.id, streamer_id=sid))

    db.add(AuditEvent(
        actor=admin.username,
        action="create_clipper_user",
        target_type="user",
        target_id=str(user.id),
        details_json={"username": user.username, "streamer_ids": sorted(valid_ids)},
    ))
    await db.commit()
    await db.refresh(user)
    return _serialize_user(user)


@router.patch("/users/{user_id}", response_model=UserResponse)
async def update_clipper_user(
    user_id: int,
    payload: ClipperUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Update a clipper account's assigned streamers, password, or active status (admin only)."""
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.is_admin and payload.is_active is False:
        raise HTTPException(status_code=400, detail="Cannot deactivate an admin account")

    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.password:
        user.hashed_password = get_password_hash(payload.password)
    if payload.streamer_ids is not None:
        await db.execute(delete(UserStreamerAccess).where(UserStreamerAccess.user_id == user.id))
        if payload.streamer_ids:
            valid_ids = (
                await db.execute(select(Streamer.id).where(Streamer.id.in_(payload.streamer_ids)))
            ).scalars().all()
            for sid in sorted(set(valid_ids)):
                db.add(UserStreamerAccess(user_id=user.id, streamer_id=sid))

    db.add(AuditEvent(
        actor=admin.username,
        action="update_clipper_user",
        target_type="user",
        target_id=str(user.id),
        details_json={"username": user.username, "streamer_ids": payload.streamer_ids, "is_active": user.is_active},
    ))
    await db.commit()
    await db.refresh(user)
    return _serialize_user(user)


@router.delete("/users/{user_id}")
async def delete_clipper_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Delete a clipper account (admin only)."""
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.is_admin:
        raise HTTPException(status_code=400, detail="Cannot delete an admin account")
    await db.delete(user)
    db.add(AuditEvent(
        actor=admin.username,
        action="delete_clipper_user",
        target_type="user",
        target_id=str(user_id),
        details_json={"username": user.username},
    ))
    await db.commit()
    return {"deleted": True, "user_id": user_id}
