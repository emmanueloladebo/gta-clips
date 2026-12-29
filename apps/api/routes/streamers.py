"""
Streamer management API endpoints.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.database import get_db, AsyncSessionLocal
from packages.shared.models import (
    Clip, Segment, StreamSession, Streamer, CreatorPermission, AuditEvent, User,
    UserStreamerAccess, StreamerRequest,
)
from packages.shared.enums import StreamerStatus, PermissionStatus, SessionStatus, ClipLayout, PlatformType
from packages.shared.schemas import StreamerCreate, StreamerUpdate, StreamerResponse
from packages.shared.platforms import check_streamer_live, normalize_youtube_channel
from apps.api.auth import (
    require_current_user, require_admin_user,
    get_allowed_streamer_ids, ensure_streamer_access, is_trial_user,
)

router = APIRouter(prefix="/api/streamers", tags=["streamers"])


@router.get("", response_model=List[StreamerResponse])
async def list_streamers(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    stmt = select(Streamer).options(selectinload(Streamer.permissions)).order_by(Streamer.id.desc())
    allowed = await get_allowed_streamer_ids(user, db)
    if allowed is not None:
        if not allowed:
            return []
        stmt = stmt.where(Streamer.id.in_(allowed))
    result = await db.execute(stmt)
    streamers = result.scalars().all()
    if not streamers:
        return []

    streamer_ids = [s.id for s in streamers]

    active_sessions = (
        await db.execute(
            select(StreamSession)
            .where(
                StreamSession.streamer_id.in_(streamer_ids),
                StreamSession.status == SessionStatus.ACTIVE.value,
            )
            .order_by(StreamSession.id.desc())
        )
    ).scalars().all()
    session_by_streamer = {}
    for sess in active_sessions:
        if sess.streamer_id not in session_by_streamer:
            session_by_streamer[sess.streamer_id] = sess

    last_clip_rows = (
        await db.execute(
            select(Clip.streamer_id, func.max(Clip.created_at))
            .where(Clip.streamer_id.in_(streamer_ids))
            .group_by(Clip.streamer_id)
        )
    ).all()
    last_clip_by_streamer = {sid: ts for sid, ts in last_clip_rows}

    active_session_ids = [sess.id for sess in session_by_streamer.values()]
    last_seg_by_session = {}
    if active_session_ids:
        seg_rows = (
            await db.execute(
                select(Segment.session_id, func.max(Segment.created_at))
                .where(Segment.session_id.in_(active_session_ids))
                .group_by(Segment.session_id)
            )
        ).all()
        last_seg_by_session = {sess_id: ts for sess_id, ts in seg_rows}

    enriched: List[StreamerResponse] = []
    for s in streamers:
        item = StreamerResponse.model_validate(s)
        sess = session_by_streamer.get(s.id)
        if sess is not None:
            item.active_session_started_at = sess.started_at
            item.last_segment_at = last_seg_by_session.get(sess.id)
            clip_count = (
                await db.execute(
                    select(func.count(Clip.id)).where(
                        Clip.streamer_id == s.id,
                        Clip.created_at >= sess.started_at,
                    )
                )
            ).scalar_one()
            item.session_clips_count = int(clip_count or 0)
        item.last_clip_at = last_clip_by_streamer.get(s.id)
        enriched.append(item)

    return enriched


def _default_layout_for(platform: PlatformType) -> ClipLayout:
    """Landscape-first platforms are cut as they aired; TikTok keeps the vertical card."""
    if platform in (PlatformType.TWITCH, PlatformType.YOUTUBE):
        return ClipLayout.SWITCH_DEFAULT
    return ClipLayout.SQUARE


@router.post("", response_model=StreamerResponse, status_code=status.HTTP_201_CREATED)
async def create_streamer(
    payload: StreamerCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    channel_id = payload.channel_id.strip()
    channel_url = payload.channel_url.strip()
    if payload.platform == PlatformType.YOUTUBE:
        normalized_id, normalized_url = normalize_youtube_channel(channel_url or channel_id)
        if normalized_id:
            channel_id, channel_url = normalized_id, normalized_url

    # Check for existing channel_id on same platform
    stmt = select(Streamer).where(
        (Streamer.platform == payload.platform.value) & (Streamer.channel_id == channel_id)
    )
    existing = (await db.execute(stmt)).scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="Streamer channel already registered")

    streamer = Streamer(
        platform=payload.platform.value,
        channel_id=channel_id,
        channel_url=channel_url,
        display_name=payload.display_name,
        avatar_url=payload.avatar_url,
        clip_layout=(payload.clip_layout or _default_layout_for(payload.platform)).value,
        content_focus=payload.content_focus,
        gender=(payload.gender or "auto").strip().lower(),
        is_monitored=payload.is_monitored,
        live_status=StreamerStatus.OFFLINE.value,
    )
    db.add(streamer)
    await db.flush()

    # Create associated permission record
    perm_status = payload.permission.permission_status.value if payload.permission else PermissionStatus.PENDING.value
    auth_by = payload.permission.authorized_by if payload.permission else None
    lic_url = payload.permission.license_url if payload.permission else None
    notes = payload.permission.notes if payload.permission else None
    valid_until = payload.permission.valid_until if payload.permission else None

    permission = CreatorPermission(
        streamer_id=streamer.id,
        permission_status=perm_status,
        authorized_by=auth_by,
        license_url=lic_url,
        notes=notes,
        valid_until=valid_until,
    )
    db.add(permission)

    # Log audit event
    audit = AuditEvent(
        actor=user.username,
        action="create_streamer",
        target_type="streamer",
        target_id=str(streamer.id),
        details_json={
            "display_name": streamer.display_name,
            "platform": streamer.platform,
            "channel_id": streamer.channel_id,
            "permission_status": perm_status,
        }
    )
    db.add(audit)

    await db.commit()
    # Reload with permissions relationship
    stmt = select(Streamer).options(selectinload(Streamer.permissions)).where(Streamer.id == streamer.id)
    streamer_reloaded = (await db.execute(stmt)).scalar_one()
    return streamer_reloaded


# --------------------------------------------------------------------------- #
# Clipper streamer catalogue: search, select, replace, request a missing name
# --------------------------------------------------------------------------- #

class CatalogSelectRequest(BaseModel):
    streamer_id: int


class CatalogReplaceRequest(BaseModel):
    old_streamer_id: int
    new_streamer_id: int


class StreamerRequestCreate(BaseModel):
    streamer_name: str = Field(..., min_length=1, max_length=128)
    platform: Optional[str] = Field(default=None, max_length=32)
    channel_hint: Optional[str] = Field(default=None, max_length=512)
    note: Optional[str] = Field(default=None, max_length=2000)


class StreamerRequestAdminUpdate(BaseModel):
    status: Optional[str] = Field(default=None, pattern="^(pending|resolved|rejected)$")
    admin_note: Optional[str] = Field(default=None, max_length=2000)
    resolved_streamer_id: Optional[int] = None


def _serialize_streamer_request(row: StreamerRequest, username: Optional[str] = None) -> dict:
    payload = {
        "id": row.id,
        "user_id": row.user_id,
        "streamer_name": row.streamer_name,
        "platform": row.platform,
        "channel_hint": row.channel_hint,
        "note": row.note,
        "status": row.status,
        "admin_note": row.admin_note,
        "resolved_streamer_id": row.resolved_streamer_id,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if username is not None:
        payload["username"] = username
    return payload


def _serialize_replacement(window: dict) -> dict:
    return {
        "limit": window["limit"],
        "used": window["used"],
        "remaining": window["remaining"],
        "period": window["period"],
        "period_start": window["period_start"],
        "period_end": window["period_end"],
    }


async def _catalog_state(db: AsyncSession, user: User, query: str = "") -> dict:
    from packages.shared import billing
    from packages.shared.streamer_catalog import (
        assigned_creator_groups, catalog_groups, replacement_window,
    )

    groups = await catalog_groups(db, query)
    assigned = await assigned_creator_groups(db, user.id)
    allowance = await billing.allowance_for_user(db, user.id)
    replacement = await replacement_window(db, user.id)
    creators = []
    for group in groups:
        assigned_ids = {s.id for s in assigned.get(group["creator_key"], [])}
        item = dict(group)
        item["selected"] = bool(assigned_ids)
        item["selected_streamer_ids"] = sorted(assigned_ids)
        item["channels"] = [
            {**channel, "selected": channel["id"] in assigned_ids}
            for channel in group["channels"]
        ]
        creators.append(item)
    return {
        "creators": creators,
        "allowance": {
            "total": allowance,
            "used": len(assigned),
            "remaining": max(0, allowance - len(assigned)),
        },
        "replacement": _serialize_replacement(replacement),
        "trial_locked": await is_trial_user(db, user),
    }


async def _creator_group_rows(db: AsyncSession, streamer: Streamer) -> List[Streamer]:
    from packages.shared.streamer_catalog import group_streamers_by_creator, streamer_creator_key

    key = streamer_creator_key(streamer)
    rows = (await db.execute(select(Streamer).order_by(Streamer.id.asc()))).scalars().all()
    return group_streamers_by_creator(rows).get(key, [streamer])


@router.get("/catalog")
async def streamer_catalog(
    q: str = "",
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    """Admin-added streamer catalogue, grouped by creator name.

    Clippers can only search names the admin has added. A creator with the same
    name on multiple platforms appears once and selecting them grants access to
    every admin-added channel under that name.
    """
    return await _catalog_state(db, user, q)


@router.post("/catalog/select")
async def select_catalog_streamer(
    payload: CatalogSelectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    """Pick a creator from the catalogue. First pick does not use a replacement."""
    from packages.shared import billing
    from packages.shared.enums import SubscriptionStatus
    from packages.shared.models import Subscription
    from packages.shared.streamer_catalog import (
        assigned_creator_groups, record_streamer_change, streamer_creator_key,
    )

    streamer = await db.get(Streamer, payload.streamer_id)
    if streamer is None:
        raise HTTPException(status_code=404, detail="That streamer is not in the catalogue. Ask the admin to add them.")
    group = await _creator_group_rows(db, streamer)
    key = streamer_creator_key(streamer)
    group_ids = sorted({row.id for row in group})

    assigned = await assigned_creator_groups(db, user.id)
    already_ids = {row.id for row in assigned.get(key, [])}
    missing_ids = [sid for sid in group_ids if sid not in already_ids]
    if missing_ids:
        # Selecting the creator grants all admin-added same-name channels.
        need_new_slot = key not in assigned
        if need_new_slot:
            if assigned and await is_trial_user(db, user):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Your free trial is locked to your first streamer. "
                        "Choose a paid plan to switch streamers."
                    ),
                )
            allowance = await billing.allowance_for_user(db, user.id)
            latest_sub = (
                await db.execute(
                    select(Subscription)
                    .where(Subscription.user_id == user.id)
                    .order_by(Subscription.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            on_sub = latest_sub is not None and latest_sub.status in (
                SubscriptionStatus.ACTIVE.value, SubscriptionStatus.PAST_DUE.value,
            )
            has_entitlements = bool(await billing.active_entitlements(db, user.id))
            if on_sub or has_entitlements:
                if allowance <= 0:
                    raise HTTPException(
                        status_code=409,
                        detail="This account has no active streamer allowance. Renew your plan or ask the admin for a slot.",
                    )
                if len(assigned) >= allowance:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"This plan allows {allowance} streamer(s). "
                            "Replace one of your current streamers to switch."
                        ),
                    )
        for sid in missing_ids:
            db.add(UserStreamerAccess(user_id=user.id, streamer_id=sid))
        await db.flush()
        await record_streamer_change(
            db,
            user_id=user.id,
            action="select" if need_new_slot else "sync_channels",
            old_keys=[key] if not need_new_slot else None,
            new_keys=[key],
            old_streamer_ids=sorted(already_ids),
            new_streamer_ids=group_ids,
            source="self",
            counts_as_replacement=False,
            created_by=user.username,
        )
        db.add(AuditEvent(
            actor=user.username,
            action="select_catalogue_streamer",
            target_type="streamer",
            target_id=str(streamer.id),
            details_json={"creator_key": key, "streamer_ids": group_ids},
        ))
        await db.commit()

    state = await _catalog_state(db, user)
    state.update({"selected": True, "creator_key": key, "streamer_ids": group_ids})
    return state


@router.post("/catalog/replace")
async def replace_catalog_streamer(
    payload: CatalogReplaceRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    """Swap one selected creator for another; consumes one monthly replacement."""
    from packages.shared.streamer_catalog import (
        assigned_creator_groups, record_streamer_change, replacement_window,
        streamer_creator_key,
    )

    if await is_trial_user(db, user):
        raise HTTPException(
            status_code=409,
            detail=(
                "Streamer replacements are not available during the free trial. "
                "Choose a paid plan to switch streamers."
            ),
        )

    old_streamer = await db.get(Streamer, payload.old_streamer_id)
    new_streamer = await db.get(Streamer, payload.new_streamer_id)
    if old_streamer is None or new_streamer is None:
        raise HTTPException(status_code=404, detail="That streamer is not in the catalogue. Ask the admin to add them.")
    old_key = streamer_creator_key(old_streamer)
    new_key = streamer_creator_key(new_streamer)
    if old_key == new_key:
        raise HTTPException(status_code=400, detail="That creator is already your selected streamer")

    assigned = await assigned_creator_groups(db, user.id)
    if old_key not in assigned:
        raise HTTPException(status_code=400, detail="That creator is not currently on your plan")
    if new_key in assigned:
        raise HTTPException(status_code=409, detail="That creator is already on your plan")

    window = await replacement_window(db, user.id)
    if window["remaining"] <= 0:
        resets = window["period_end"]
        raise HTTPException(
            status_code=409,
            detail=(
                f"You have used all {window['limit']} streamer replacements for this period. "
                f"Your next replacement unlocks on {resets.strftime('%b %d, %Y')}."
            ),
        )

    old_group = await _creator_group_rows(db, old_streamer)
    new_group = await _creator_group_rows(db, new_streamer)
    old_ids = sorted({row.id for row in old_group})
    new_ids = sorted({row.id for row in new_group})

    await db.execute(
        delete(UserStreamerAccess).where(
            UserStreamerAccess.user_id == user.id,
            UserStreamerAccess.streamer_id.in_(old_ids),
        )
    )
    await db.flush()
    for sid in new_ids:
        db.add(UserStreamerAccess(user_id=user.id, streamer_id=sid))
    await db.flush()

    await record_streamer_change(
        db,
        user_id=user.id,
        action="replace",
        old_keys=[old_key],
        new_keys=[new_key],
        old_streamer_ids=old_ids,
        new_streamer_ids=new_ids,
        source="self",
        counts_as_replacement=True,
        created_by=user.username,
    )
    db.add(AuditEvent(
        actor=user.username,
        action="replace_catalogue_streamer",
        target_type="streamer",
        target_id=str(new_streamer.id),
        details_json={
            "old_creator_key": old_key,
            "new_creator_key": new_key,
            "old_streamer_ids": old_ids,
            "new_streamer_ids": new_ids,
        },
    ))
    await db.commit()

    state = await _catalog_state(db, user)
    state.update({
        "replaced": True,
        "old_creator_key": old_key,
        "creator_key": new_key,
        "streamer_ids": new_ids,
    })
    return state


@router.get("/requests")
async def my_streamer_requests(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    rows = (
        await db.execute(
            select(StreamerRequest)
            .where(StreamerRequest.user_id == user.id)
            .order_by(StreamerRequest.id.desc())
        )
    ).scalars().all()
    return [_serialize_streamer_request(row) for row in rows]


@router.post("/requests", status_code=status.HTTP_201_CREATED)
async def create_streamer_request(
    payload: StreamerRequestCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user),
):
    """Ask the admin to add a streamer that is not in the catalogue."""
    name = payload.streamer_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Enter the streamer name")
    existing = (
        await db.execute(
            select(StreamerRequest).where(
                StreamerRequest.user_id == user.id,
                StreamerRequest.status == "pending",
                func.lower(StreamerRequest.streamer_name) == name.lower(),
            )
        )
    ).scalars().first()
    if existing is not None:
        return _serialize_streamer_request(existing)

    row = StreamerRequest(
        user_id=user.id,
        streamer_name=name,
        platform=(payload.platform or "").strip().lower() or None,
        channel_hint=(payload.channel_hint or "").strip() or None,
        note=(payload.note or "").strip() or None,
        status="pending",
    )
    db.add(row)
    await db.flush()
    db.add(AuditEvent(
        actor=user.username,
        action="request_streamer",
        target_type="streamer_request",
        target_id=str(row.id),
        details_json={"streamer_name": name, "platform": row.platform},
    ))
    await db.commit()
    await db.refresh(row)
    return _serialize_streamer_request(row)


@router.get("/admin/requests")
async def admin_list_streamer_requests(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user),
):
    rows = (
        await db.execute(
            select(StreamerRequest, User.username)
            .join(User, User.id == StreamerRequest.user_id)
            .order_by(StreamerRequest.id.desc())
        )
    ).all()
    return [_serialize_streamer_request(row, username=username) for row, username in rows]


@router.patch("/admin/requests/{request_id}")
async def admin_update_streamer_request(
    request_id: int,
    payload: StreamerRequestAdminUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user),
):
    row = await db.get(StreamerRequest, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if payload.status is not None:
        row.status = payload.status
    if payload.admin_note is not None:
        row.admin_note = payload.admin_note.strip() or None
    if payload.resolved_streamer_id is not None:
        streamer = await db.get(Streamer, payload.resolved_streamer_id)
        if streamer is None:
            raise HTTPException(status_code=404, detail="Resolved streamer not found")
        row.resolved_streamer_id = payload.resolved_streamer_id
        if payload.status is None:
            row.status = "resolved"
    db.add(AuditEvent(
        actor=user.username,
        action="update_streamer_request",
        target_type="streamer_request",
        target_id=str(row.id),
        details_json={
            "status": row.status,
            "resolved_streamer_id": row.resolved_streamer_id,
        },
    ))
    await db.commit()
    await db.refresh(row)
    owner = await db.get(User, row.user_id)
    return _serialize_streamer_request(row, username=owner.username if owner else None)


@router.get("/{streamer_id}", response_model=StreamerResponse)
async def get_streamer(
    streamer_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    await ensure_streamer_access(user, streamer_id, db)
    stmt = select(Streamer).options(selectinload(Streamer.permissions)).where(Streamer.id == streamer_id)
    streamer = (await db.execute(stmt)).scalar_one_or_none()
    if not streamer:
        raise HTTPException(status_code=404, detail="Streamer not found")
    from packages.shared.activity import record_event, STREAMER_VIEWED

    await record_event(
        STREAMER_VIEWED, user=user, target_type="streamer", target_id=streamer_id, request=request
    )
    return streamer


@router.patch("/{streamer_id}", response_model=StreamerResponse)
async def update_streamer(
    streamer_id: int,
    payload: StreamerUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    stmt = select(Streamer).options(selectinload(Streamer.permissions)).where(Streamer.id == streamer_id)
    streamer = (await db.execute(stmt)).scalar_one_or_none()
    if not streamer:
        raise HTTPException(status_code=404, detail="Streamer not found")

    if payload.display_name is not None:
        streamer.display_name = payload.display_name.strip()
    if payload.channel_id is not None:
        streamer.channel_id = payload.channel_id.strip()
    if payload.channel_url is not None:
        streamer.channel_url = payload.channel_url.strip()
    if payload.platform is not None:
        streamer.platform = payload.platform.strip()
    if payload.avatar_url is not None:
        streamer.avatar_url = payload.avatar_url.strip() if payload.avatar_url else None
    if payload.clip_layout is not None:
        streamer.clip_layout = payload.clip_layout.strip()
    if payload.content_focus is not None:
        streamer.content_focus = payload.content_focus.strip() or None
    if payload.gender is not None:
        g = payload.gender.strip().lower()
        streamer.gender = g if g in ("auto", "male", "female") else "auto"
    if payload.is_monitored is not None:
        streamer.is_monitored = payload.is_monitored

    if (streamer.platform or "").lower() == PlatformType.YOUTUBE.value:
        source = streamer.channel_url or streamer.channel_id
        normalized_id, normalized_url = normalize_youtube_channel(source)
        if normalized_id:
            streamer.channel_id = normalized_id
            streamer.channel_url = normalized_url

    db.add(AuditEvent(
        actor=user.username,
        action="update_streamer",
        target_type="streamer",
        target_id=str(streamer_id),
        details_json={
            "display_name": streamer.display_name,
            "channel_id": streamer.channel_id,
            "platform": streamer.platform
        }
    ))

    await db.commit()
    await db.refresh(streamer)
    return streamer


@router.delete("/{streamer_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_streamer(
    streamer_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    stmt = select(Streamer).where(Streamer.id == streamer_id)
    streamer = (await db.execute(stmt)).scalar_one_or_none()
    if not streamer:
        raise HTTPException(status_code=404, detail="Streamer not found")

    # Clean up all clips from Cloudflare R2 and local scratch BEFORE cascade delete
    # so deleted streamers never leave orphaned GBs behind.
    from packages.shared.storage import storage_manager
    clips = (await db.execute(select(Clip).where(Clip.streamer_id == streamer_id))).scalars().all()
    cleaned_count = 0
    for clip in clips:
        try:
            await asyncio.to_thread(storage_manager.cleanup_clip_media, clip)
            cleaned_count += 1
        except Exception:
            pass

    db.add(AuditEvent(
        actor=user.username,
        action="delete_streamer",
        target_type="streamer",
        target_id=str(streamer_id),
        details_json={
            "display_name": streamer.display_name,
            "cleaned_clips": cleaned_count,
        }
    ))
    await db.delete(streamer)
    await db.commit()


@router.post("/{streamer_id}/toggle-recording", response_model=StreamerResponse)
async def toggle_streamer_recording(
    streamer_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    """Toggle auto-recording ON/OFF for a streamer. If toggled off, any running capture process is terminated immediately."""
    stmt = select(Streamer).options(selectinload(Streamer.permissions)).where(Streamer.id == streamer_id)
    streamer = (await db.execute(stmt)).scalar_one_or_none()
    if not streamer:
        raise HTTPException(status_code=404, detail="Streamer not found")

    streamer.is_monitored = not streamer.is_monitored

    from workers.capture_worker import capture_worker
    if not streamer.is_monitored:
        # Pause recording: stop active capture process and close session to save disk space
        await capture_worker.stop_capture_session(db, streamer)
    else:
        # Resume recording: check if streamer is live right now, and if so start capturing
        live_info = await check_streamer_live(
            platform=streamer.platform,
            channel_id=streamer.channel_id,
            channel_url=streamer.channel_url
        )
        streamer.last_checked_at = datetime.now(timezone.utc)
        if live_info.get("uncertain"):
            # Probe could not reach the platform; keep the last known status.
            pass
        else:
            streamer.live_status = StreamerStatus.LIVE.value if live_info["is_live"] else StreamerStatus.OFFLINE.value
            streamer.stream_title = live_info.get("title")
            streamer.game_name = live_info.get("game")
            streamer.viewer_count = live_info.get("viewers", 0)
            if live_info["is_live"]:
                await capture_worker.start_capture_session(db, streamer)

    db.add(AuditEvent(
        actor=user.username,
        action="toggle_streamer_recording",
        target_type="streamer",
        target_id=str(streamer_id),
        details_json={"display_name": streamer.display_name, "is_monitored": streamer.is_monitored}
    ))

    await db.commit()
    await db.refresh(streamer)
    return streamer


@router.post("/{streamer_id}/check-live", response_model=StreamerResponse)
async def trigger_live_check(
    streamer_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    stmt = select(Streamer).options(selectinload(Streamer.permissions)).where(Streamer.id == streamer_id)
    streamer = (await db.execute(stmt)).scalar_one_or_none()
    if not streamer:
        raise HTTPException(status_code=404, detail="Streamer not found")

    live_info = await check_streamer_live(
        platform=streamer.platform,
        channel_id=streamer.channel_id,
        channel_url=streamer.channel_url
    )

    streamer.last_checked_at = datetime.now(timezone.utc)

    if not live_info.get("uncertain"):
        streamer.live_status = StreamerStatus.LIVE.value if live_info["is_live"] else StreamerStatus.OFFLINE.value
        streamer.stream_title = live_info.get("title")
        streamer.game_name = live_info.get("game")
        streamer.viewer_count = live_info.get("viewers", 0)

        # If stream is live, ensure capture session is started
        if live_info["is_live"]:
            from workers.capture_worker import capture_worker
            if streamer.id not in capture_worker.active_processes:
                await capture_worker.start_capture_session(db, streamer)

    await db.commit()
    await db.refresh(streamer)
    return streamer


async def _run_capture_pipeline_bg(streamer_id: int, duration: int):
    """Background task to capture, transcribe, score, and render clip without blocking API response."""
    logging.info(f"Background capture started for streamer_id={streamer_id} (duration={duration}s)")
    async with AsyncSessionLocal() as db:
        stmt = select(Streamer).where(Streamer.id == streamer_id)
        streamer = (await db.execute(stmt)).scalar_one_or_none()
        if not streamer:
            logging.error(f"Streamer {streamer_id} not found in background capture")
            return

        from workers.capture_worker import capture_worker
        from workers.transcription_worker import transcription_worker
        from workers.candidate_worker import candidate_worker
        from workers.render_worker import render_worker
        from workers.storage_worker import storage_worker
        from packages.shared.config import settings

        try:
            # 1. Capture slice
            segment = await capture_worker.capture_sample_now(db, streamer, duration_seconds=duration)
            if not segment:
                logging.error(f"Failed to capture slice for {streamer.display_name}")
                return

            # 2. Transcribe
            transcript = await transcription_worker.process_segment(segment.id)
            if not transcript:
                logging.error(f"Audio transcription failed for segment {segment.id}")
                return

            # 3. Score for virality (strictly gated by settings.VIRAL_SCORE_THRESHOLD)
            candidates = await candidate_worker.process_segment_candidates(segment.id)
            logging.info(f"Groq evaluated segment {segment.id}: {len(candidates)} candidates scored >= {settings.VIRAL_SCORE_THRESHOLD}")

            # 4. Render viral clips
            for cand in candidates:
                if cand.score >= settings.VIRAL_SCORE_THRESHOLD:
                    clip = await render_worker.render_candidate_to_clip(cand.id)
                    if clip:
                        await storage_worker.upload_clip_to_r2(clip.id)
                        logging.info(f"Successfully rendered viral clip {clip.id}: '{clip.title}'")
        except Exception as e:
            logging.exception(f"Error in background capture for {streamer.display_name}: {e}")


@router.post("/{streamer_id}/capture-now", status_code=status.HTTP_202_ACCEPTED)
async def trigger_instant_capture(
    streamer_id: int,
    duration: int = 60,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    """
    On-demand capture test (Asynchronous): starts recording a live stream slice in the background,
    returning 202 Accepted immediately so reverse proxies (Caddy/Nginx) never timeout.
    """
    stmt = select(Streamer).where(Streamer.id == streamer_id)
    streamer = (await db.execute(stmt)).scalar_one_or_none()
    if not streamer:
        raise HTTPException(status_code=404, detail="Streamer not found")

    from packages.shared.config import settings

    # Launch background capture task
    asyncio.create_task(_run_capture_pipeline_bg(streamer.id, duration))

    return {
        "status": "processing",
        "message": f"Capture started for {streamer.display_name}. Recording {duration}s slice in background. Clip will appear in Review when done.",
        "streamer": streamer.display_name,
        "duration_seconds": duration,
        "viral_threshold_used": settings.VIRAL_SCORE_THRESHOLD
    }
