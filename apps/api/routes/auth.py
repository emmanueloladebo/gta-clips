"""
Authentication API endpoints.

Also owns the admin's view of clipper access: the terms each clipper is on, when
they last logged in, how much they have actually downloaded, and a readable
activity trail per person.
"""
import logging
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import (
    DeviceSession, User, UserStreamerAccess, Streamer, AuditEvent, ActivityEvent,
)
from packages.shared.schemas import (
    UserCreate, UserResponse, TokenResponse, ClipperCreate, ClipperUpdate,
    ActivityEventResponse, DeviceSessionResponse,
)
from packages.shared.activity import (
    LOGIN_SUCCESS, LOGIN_FAILED, LOGOUT, DEVICE_BLOCKED, DEVICE_REVOKED,
    get_active_grant, get_active_grants, grant_is_expired, serialize_grant,
    replace_grant, summarize_activity, get_daily_analytics, trial_expiry, record_event, record_visit,
)
from apps.api.ratelimit import check_login_rate, check_register_rate

logger = logging.getLogger("api.auth")
from apps.api.auth import (
    verify_password, get_password_hash, create_access_token,
    require_current_user, require_billing_user, require_admin_user, get_current_user,
    user_has_current_access, set_media_cookie, clear_media_cookie,
    DEVICE_ALLOWED, DEVICE_NEW, DEVICE_LIMIT, DEVICE_REVOKED,
    hash_device_id, register_login_device, set_device_cookie, touch_login_device,
    verify_device_cookie, DEVICE_COOKIE_NAME,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _serialize_user(
    user: User,
    grant=None,
    summary: Optional[Dict[str, Any]] = None,
    active_devices: Optional[int] = None,
) -> UserResponse:
    payload: Dict[str, Any] = {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_active": user.is_active,
        "is_admin": user.is_admin,
        "created_at": user.created_at,
        "streamer_ids": [a.streamer_id for a in (user.streamer_access or [])],
    }
    if active_devices is not None:
        payload["active_devices"] = active_devices
    if grant is not None or (summary is not None):
        payload.update(serialize_grant(grant))
    if summary:
        payload.update(
            {
                "last_login_at": summary.get("last_login_at"),
                "last_seen_at": summary.get("last_seen_at"),
                "clips_downloaded": summary.get("clips_downloaded", 0),
                "clips_viewed": summary.get("clips_viewed", 0),
                "login_count": summary.get("login_count", 0),
            }
        )
    return UserResponse(**payload)


@router.post("/register", response_model=UserResponse)
async def register(
    payload: UserCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    caller: Optional[User] = Depends(get_current_user),
):
    """Create an account.

    Closed to the public: access is granted by an admin from Settings, because
    that is the only path that assigns streamers. An admin can still use this
    endpoint directly, and `ALLOW_SELF_REGISTRATION=true` reopens it if you ever
    need open signup.
    """
    is_admin = bool(caller and caller.is_admin)
    if not is_admin and not settings.ALLOW_SELF_REGISTRATION:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is closed. Ask an administrator for access.",
        )
    # Only throttle public signups; admin-created accounts are deliberate.
    if not is_admin:
        check_register_rate(request)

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

    # A referral code only records the relationship; it grants nothing until the
    # referred account actually pays.
    if payload.referral_code:
        try:
            from packages.shared.referrals import attach_referral

            await attach_referral(db, new_user_id=user.id, code=payload.referral_code)
        except Exception:
            logger.warning("Could not attach referral code for new user %s", user.id, exc_info=True)

    # Every self-registered account starts with a 24-hour trial that can pick
    # one streamer from the admin catalogue. No streamers are assigned here.
    trial_expires_at = trial_expiry(24)
    try:
        from packages.shared.billing import grant_entitlement

        await replace_grant(
            db,
            user_id=user.id,
            access_type="trial",
            expires_at=trial_expires_at,
            created_by="system",
            note="24-hour self-registration trial",
        )
        await grant_entitlement(
            db, user_id=user.id, source="trial", quantity=1,
            expires_at=trial_expires_at,
            reason="24-hour self-registration trial", created_by="system",
        )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.warning("Post-signup trial setup skipped for user %s", user.id, exc_info=True)

    grant = await get_active_grant(db, user.id)
    return _serialize_user(user, grant=grant)


@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    check_login_rate(request)

    stmt = select(User).where(User.username == form_data.username)
    user = (await db.execute(stmt)).scalars().first()

    if not user or not verify_password(form_data.password, user.hashed_password):
        # Recorded against the attempted username, not a real account.
        await record_event(
            LOGIN_FAILED,
            actor=form_data.username[:128],
            request=request,
            metadata={"reason": "bad_credentials"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        await record_event(
            LOGIN_FAILED, user=user, request=request, metadata={"reason": "inactive"}
        )
        raise HTTPException(status_code=400, detail="Inactive user account")

    # An expired trial / plan can still sign in: the dashboard opens on billing
    # so the customer can pay, while streamers, clips and downloads are locked by
    # require_current_user and the media auth checks.
    grant = await get_active_grant(db, user.id)

    # Two-device rule for clipper accounts. Admins are exempt so the operator
    # can never lock themselves out while resetting someone else's devices.
    device_raw: Optional[str] = None
    if not user.is_admin:
        device_raw, device_status = await register_login_device(db, user, request)
        if device_status == DEVICE_LIMIT:
            await db.rollback()
            await record_event(
                DEVICE_BLOCKED,
                user=user,
                request=request,
                metadata={
                    "reason": "device_limit",
                    "limit": settings.MAX_DEVICES_PER_USER,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"This account is already signed in on {settings.MAX_DEVICES_PER_USER} "
                    "devices. Sign out on another device, or ask your administrator "
                    "to reset your devices before trying again."
                ),
            )
        if device_status == DEVICE_REVOKED:
            await db.rollback()
            await record_event(
                DEVICE_BLOCKED,
                user=user,
                request=request,
                metadata={"reason": "device_revoked"},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "This device was signed out by an administrator. Ask them to "
                    "reset your devices before signing in again."
                ),
            )
        await db.commit()

    token_data: Dict[str, Any] = {
        "sub": user.username,
        "gen": user.token_generation or 0,
    }
    if device_raw:
        # Ties the token to this device so revoking the device kills the token.
        token_data["did"] = hash_device_id(device_raw)
    token = create_access_token(data=token_data)
    await record_event(LOGIN_SUCCESS, user=user, request=request)
    response = JSONResponse(content={
        "access_token": token,
        "token_type": "bearer",
        "user": _serialize_user(user, grant=grant).model_dump(mode="json"),
    })
    if device_raw:
        set_device_cookie(response, device_raw)
    set_media_cookie(response, user)
    return response


@router.post("/logout")
async def logout(
    request: Request,
    user: User = Depends(require_billing_user),
    db: AsyncSession = Depends(get_db),
):
    # Free this browser's device slot so "sign out on another device" is a real
    # way to make room for a new phone. Admin-revoked devices never reach here
    # because their token is already dead.
    raw_device = verify_device_cookie(request.cookies.get(DEVICE_COOKIE_NAME))
    if raw_device:
        await db.execute(
            delete(DeviceSession).where(
                DeviceSession.user_id == user.id,
                DeviceSession.device_id == hash_device_id(raw_device),
            )
        )
        await db.commit()
    await record_event(LOGOUT, user=user, request=request)
    response = JSONResponse(content={"ok": True})
    clear_media_cookie(response)
    response.delete_cookie(DEVICE_COOKIE_NAME, path="/")
    return response


@router.get("/me", response_model=UserResponse)
async def get_me(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_billing_user),
):
    grant = await get_active_grant(db, current_user.id)
    summary = (await summarize_activity(db, [current_user.id])).get(current_user.id, {})
    # Fire-and-forget: debounced to one row per 15 minutes so the 10-second
    # frontend poll never floods the table, but the admin always sees a fresh
    # "last visit" timestamp for every active user.
    await record_visit(current_user, request=request)
    device_raw = await touch_login_device(db, current_user, request)
    if device_raw:
        await db.commit()
        set_device_cookie(response, device_raw)
    if await user_has_current_access(db, current_user):
        set_media_cookie(response, current_user)
    return _serialize_user(current_user, grant=grant, summary=summary)


@router.get("/users", response_model=List[UserResponse])
async def list_users(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """List dashboard users with their access terms and real activity (admin only)."""
    users = (await db.execute(select(User).order_by(User.id.asc()))).scalars().all()
    if not users:
        return []

    grants = await get_active_grants(db, [u.id for u in users])
    summaries = await summarize_activity(db, [u.id for u in users])
    device_rows = (
        await db.execute(
            select(DeviceSession.user_id, func.count(DeviceSession.id))
            .where(DeviceSession.revoked_at.is_(None))
            .group_by(DeviceSession.user_id)
        )
    ).all()
    device_counts = {user_id: int(count) for user_id, count in device_rows}

    return [
        _serialize_user(
            u,
            grant=grants.get(u.id),
            summary=summaries.get(u.id, {}),
            active_devices=device_counts.get(u.id, 0),
        )
        for u in users
    ]


@router.get("/users/{user_id}/activity", response_model=List[ActivityEventResponse])
async def user_activity(
    user_id: int,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """The last N things this person did, newest first (admin only)."""
    limit = max(1, min(limit, 200))
    rows = (
        await db.execute(
            select(ActivityEvent)
            .where(ActivityEvent.user_id == user_id)
            .order_by(ActivityEvent.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()

    return [
        ActivityEventResponse(
            id=row.id,
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            metadata=row.metadata_json,
            ip_address=row.ip_address,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.get("/users/{user_id}/devices", response_model=List[DeviceSessionResponse])
async def list_user_devices(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Signed-in devices for one clipper, newest activity first (admin only)."""
    rows = (
        await db.execute(
            select(DeviceSession)
            .where(
                DeviceSession.user_id == user_id,
                DeviceSession.revoked_at.is_(None),
            )
            .order_by(DeviceSession.last_seen_at.desc())
        )
    ).scalars().all()
    return [
        DeviceSessionResponse(
            id=row.id,
            label=row.label,
            user_agent=row.user_agent,
            ip_address=row.ip_address,
            first_seen_at=row.first_seen_at,
            last_seen_at=row.last_seen_at,
            is_current=False,
        )
        for row in rows
    ]


@router.delete("/users/{user_id}/devices/{device_id}")
async def revoke_user_device(
    user_id: int,
    device_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Sign one device out. Its JWT stops working immediately (admin only)."""
    row = (
        await db.execute(
            select(DeviceSession).where(
                DeviceSession.id == device_id,
                DeviceSession.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Device not found")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        row.revoked_by = admin.username
        db.add(AuditEvent(
            actor=admin.username,
            action="revoke_device",
            target_type="user",
            target_id=str(user_id),
            details_json={"device_id": device_id, "label": row.label},
        ))
        await record_event(
            DEVICE_REVOKED,
            user=admin,
            actor=admin.username,
            target_type="user",
            target_id=user_id,
            metadata={"device_id": device_id, "label": row.label},
            request=request,
        )
    await db.commit()
    return {"revoked": True, "device_id": device_id}


@router.post("/users/{user_id}/devices/reset")
async def reset_user_devices(
    user_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Sign every device out for a clipper, freeing both slots (admin only)."""
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    now = datetime.now(timezone.utc)
    rows = (
        await db.execute(
            select(DeviceSession).where(
                DeviceSession.user_id == user_id,
                DeviceSession.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    for row in rows:
        row.revoked_at = now
        row.revoked_by = admin.username
    db.add(AuditEvent(
        actor=admin.username,
        action="reset_devices",
        target_type="user",
        target_id=str(user_id),
        details_json={"username": user.username, "revoked": len(rows)},
    ))
    await record_event(
        DEVICE_REVOKED,
        user=admin,
        actor=admin.username,
        target_type="user",
        target_id=user_id,
        metadata={"username": user.username, "revoked": len(rows)},
        request=request,
    )
    await db.commit()
    return {"revoked": len(rows)}


@router.get("/analytics/daily")
async def daily_clipper_analytics(
    days: int = 14,
    user_id: Optional[int] = None,
    tz_offset_minutes: int = 0,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Day-by-day downloads, views, visits, and per-clipper breakdown (admin only)."""
    return await get_daily_analytics(
        db,
        days=days,
        user_id=user_id,
        tz_offset_minutes=tz_offset_minutes,
    )


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_clipper_user(
    payload: ClipperCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Create a clipper account, optionally on a time-boxed trial (admin only)."""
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

    expires_at = trial_expiry(payload.trial_hours) if payload.access_type == "trial" else None
    # A trial account gets its one catalogue slot before the ceiling check, so
    # an admin cannot accidentally create a trial with more than one streamer.
    # Standard admin-provisioned accounts keep the legacy uncapped behaviour
    # until a plan is attached.
    if payload.access_type == "trial":
        from packages.shared.billing import grant_entitlement

        await grant_entitlement(
            db, user_id=user.id, source="trial", quantity=1, expires_at=expires_at,
            reason=f"{payload.trial_hours}-hour trial", created_by=admin.username,
        )

    # Billing ceiling: a plan/trial limits how many streamers may be assigned.
    from packages.shared.billing import allowance_guard_reason

    ceiling = await allowance_guard_reason(db, user.id, sorted(valid_ids))
    if ceiling:
        await db.rollback()
        raise HTTPException(status_code=409, detail=ceiling)

    for sid in sorted(valid_ids):
        db.add(UserStreamerAccess(user_id=user.id, streamer_id=sid))

    await replace_grant(
        db,
        user_id=user.id,
        access_type=payload.access_type,
        expires_at=expires_at,
        created_by=admin.username,
        note=payload.note,
    )

    db.add(AuditEvent(
        actor=admin.username,
        action="create_clipper_user",
        target_type="user",
        target_id=str(user.id),
        details_json={
            "username": user.username,
            "streamer_ids": sorted(valid_ids),
            "access_type": payload.access_type,
            "trial_hours": payload.trial_hours if payload.access_type == "trial" else None,
        },
    ))
    await db.commit()
    await db.refresh(user)

    await record_event(
        "admin.clipper_created",
        user=admin,
        actor=admin.username,
        target_type="user",
        target_id=user.id,
        metadata={"username": user.username, "access_type": payload.access_type},
        request=request,
    )

    grant = await get_active_grant(db, user.id)
    return _serialize_user(user, grant=grant)


@router.patch("/users/{user_id}", response_model=UserResponse)
async def update_clipper_user(
    user_id: int,
    payload: ClipperUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Update a clipper's streamers, password, active status, or access terms (admin only)."""
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.is_admin and payload.is_active is False:
        raise HTTPException(status_code=400, detail="Cannot deactivate an admin account")

    if payload.is_active is not None:
        user.is_active = payload.is_active
        if not payload.is_active:
            user.token_generation = (user.token_generation or 0) + 1
    if payload.password:
        user.hashed_password = get_password_hash(payload.password)
        user.token_generation = (user.token_generation or 0) + 1
    if payload.streamer_ids is not None:
        valid_ids = []
        if payload.streamer_ids:
            valid_ids = list(
                (
                    await db.execute(select(Streamer.id).where(Streamer.id.in_(payload.streamer_ids)))
                ).scalars().all()
            )
        # Reject before deleting anything, so a refused change leaves the
        # customer's current assignment untouched.
        from packages.shared.billing import allowance_guard_reason

        ceiling = await allowance_guard_reason(db, user.id, sorted(set(valid_ids)))
        if ceiling:
            raise HTTPException(status_code=409, detail=ceiling)

        from packages.shared.streamer_catalog import (
            assigned_creator_groups, group_streamers_by_creator, record_streamer_change,
        )

        old_groups = await assigned_creator_groups(db, user.id)
        new_rows = (
            await db.execute(select(Streamer).where(Streamer.id.in_(set(valid_ids))))
        ).scalars().all() if valid_ids else []
        new_groups = group_streamers_by_creator(new_rows)

        await db.execute(delete(UserStreamerAccess).where(UserStreamerAccess.user_id == user.id))
        for sid in sorted(set(valid_ids)):
            db.add(UserStreamerAccess(user_id=user.id, streamer_id=sid))

        if set(old_groups.keys()) != set(new_groups.keys()):
            await record_streamer_change(
                db,
                user_id=user.id,
                action="admin_update",
                old_keys=old_groups.keys(),
                new_keys=new_groups.keys(),
                old_streamer_ids=[s.id for rows in old_groups.values() for s in rows],
                new_streamer_ids=[s.id for rows in new_groups.values() for s in rows],
                source="admin",
                counts_as_replacement=False,
                created_by=admin.username,
            )

    grant_changed = False
    if payload.access_type is not None or payload.trial_hours is not None:
        existing_grant = await get_active_grant(db, user.id)
        access_type = payload.access_type or (existing_grant.access_type if existing_grant else "standard")
        if access_type == "trial":
            hours = payload.trial_hours
            if hours is None:
                # Extending rather than switching: keep the original window length.
                hours = 24
            expires_at = trial_expiry(hours)
        else:
            expires_at = None
        await replace_grant(
            db,
            user_id=user.id,
            access_type=access_type,
            expires_at=expires_at,
            created_by=admin.username,
            note=payload.note,
        )
        # Keep the slot allowance in step with the access type: an old trial
        # slot ends, and a fresh trial gets one catalogue slot.
        from packages.shared.billing import grant_entitlement
        from packages.shared.models import StreamerEntitlement

        trial_rows = (
            await db.execute(
                select(StreamerEntitlement).where(
                    StreamerEntitlement.user_id == user.id,
                    StreamerEntitlement.source == "trial",
                    StreamerEntitlement.status == "active",
                )
            )
        ).scalars().all()
        for row in trial_rows:
            row.status = "expired"
        if access_type == "trial":
            await grant_entitlement(
                db, user_id=user.id, source="trial", quantity=1, expires_at=expires_at,
                reason=f"{payload.trial_hours or 24}-hour trial", created_by=admin.username,
            )
        # Re-enabling access is the point of converting a trial, so do it here.
        if access_type == "standard" and payload.is_active is None:
            user.is_active = True
        grant_changed = True

    db.add(AuditEvent(
        actor=admin.username,
        action="update_clipper_user",
        target_type="user",
        target_id=str(user.id),
        details_json={
            "username": user.username,
            "streamer_ids": payload.streamer_ids,
            "is_active": user.is_active,
            "access_type": payload.access_type,
            "trial_hours": payload.trial_hours,
        },
    ))
    await db.commit()
    await db.refresh(user)

    if grant_changed:
        await record_event(
            "admin.grant_changed",
            user=admin,
            actor=admin.username,
            target_type="user",
            target_id=user.id,
            metadata={"access_type": payload.access_type, "trial_hours": payload.trial_hours},
            request=request,
        )

    grant = await get_active_grant(db, user.id)
    return _serialize_user(user, grant=grant)


@router.delete("/users/{user_id}")
async def delete_clipper_user(
    user_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Delete a clipper account (admin only)."""
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.is_admin:
        raise HTTPException(status_code=400, detail="Cannot delete an admin account")
    username = user.username
    await db.delete(user)
    db.add(AuditEvent(
        actor=admin.username,
        action="delete_clipper_user",
        target_type="user",
        target_id=str(user_id),
        details_json={"username": username},
    ))
    await db.commit()

    await record_event(
        "admin.clipper_deleted",
        user=admin,
        actor=admin.username,
        target_type="user",
        target_id=user_id,
        metadata={"username": username},
        request=request,
    )
    return {"deleted": True, "user_id": user_id}


class AdminSendEmailRequest(BaseModel):
    subject: str = Field(..., min_length=2, max_length=160)
    message: str = Field(..., min_length=4, max_length=4000)
    target: str = Field(default="all", pattern="^(all|single)$")
    user_id: Optional[int] = None
    badge: str = Field(default="UPDATE", max_length=24)
    cta_label: Optional[str] = Field(default=None, max_length=48)
    cta_url: Optional[str] = Field(default=None, max_length=512)


@router.post("/users/send-email")
async def send_custom_email_to_clippers(
    payload: AdminSendEmailRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Send a modern custom email to one specific clipper or all active clippers."""
    from packages.shared import notifications

    if payload.target == "single":
        if not payload.user_id:
            raise HTTPException(status_code=400, detail="Select a clipper to email.")
        recipients = (
            await db.execute(select(User).where(User.id == payload.user_id))
        ).scalars().all()
        if not recipients:
            raise HTTPException(status_code=404, detail="Clipper account not found.")
    else:
        recipients = (
            await db.execute(
                select(User).where(User.is_admin.is_(False), User.is_active.is_(True))
            )
        ).scalars().all()

    cta_url = (payload.cta_url or "").strip() or None
    cta_label = (payload.cta_label or "").strip() or None
    if cta_url and not cta_url.startswith(("https://", "http://")):
        cta_url = None

    html = notifications.render_custom_email(
        title=payload.subject.strip(),
        message=payload.message.strip(),
        badge=(payload.badge or "UPDATE").strip(),
        accent="#ff4d4d",
        cta_label=cta_label,
        cta_url=cta_url,
    )

    sent_count = 0
    skipped_count = 0
    failed_count = 0
    for u in recipients:
        if not notifications._deliverable(u.email):
            skipped_count += 1
            continue
        ok = await notifications.send_email(payload.subject.strip(), html, to=u.email)
        if ok:
            sent_count += 1
        else:
            failed_count += 1

    db.add(AuditEvent(
        actor=admin.username,
        action="admin_send_email",
        target_type="email",
        target_id=str(payload.user_id or "all"),
        details_json={
            "target": payload.target,
            "subject": payload.subject.strip(),
            "sent_count": sent_count,
            "skipped_count": skipped_count,
            "failed_count": failed_count,
        },
    ))
    await db.commit()

    return {
        "sent_count": sent_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
    }
