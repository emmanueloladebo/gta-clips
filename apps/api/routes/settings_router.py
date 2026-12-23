"""
Settings API routes: dynamic configuration of AI Highlight engines (9router vs Groq),
models, and cost controls.
"""
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import SystemConfig, User, AuditEvent
from apps.api.auth import require_admin_user

router = APIRouter(prefix="/api/settings", tags=["settings"])


class AiModelSettings(BaseModel):
    router_enabled: bool
    groq_enabled: bool = True
    fastrouter_enabled: bool = True
    openrouter_enabled: bool = True
    primary_provider: str  # "9router" | "groq" | "fastrouter" | "openrouter"
    router_model_id: str
    groq_model_id: str
    fastrouter_model_id: str = "deepseek/deepseek-v4.1-flash-1214"
    openrouter_model_id: str
    router_available: bool
    groq_available: bool
    fastrouter_available: bool = False
    openrouter_available: bool


class AiModelSettingsUpdate(BaseModel):
    router_enabled: Optional[bool] = None
    groq_enabled: Optional[bool] = None
    fastrouter_enabled: Optional[bool] = None
    openrouter_enabled: Optional[bool] = None
    primary_provider: Optional[str] = None
    router_model_id: Optional[str] = None
    groq_model_id: Optional[str] = None
    fastrouter_model_id: Optional[str] = None
    openrouter_model_id: Optional[str] = None


async def get_or_set_config(db: AsyncSession, key: str, default_val: str) -> str:
    stmt = select(SystemConfig).where(SystemConfig.key == key)
    res = (await db.execute(stmt)).scalar_one_or_none()
    if res:
        return res.value
    # Seed default
    new_cfg = SystemConfig(key=key, value=default_val)
    db.add(new_cfg)
    await db.flush()
    return default_val


async def set_config(db: AsyncSession, key: str, val: str) -> None:
    stmt = select(SystemConfig).where(SystemConfig.key == key)
    res = (await db.execute(stmt)).scalar_one_or_none()
    if res:
        res.value = val
    else:
        db.add(SystemConfig(key=key, value=val))


@router.get("/ai-models", response_model=AiModelSettings)
async def get_ai_model_settings(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    """Get active AI highlight extraction engine settings."""
    router_enabled_str = await get_or_set_config(db, "router_enabled", "true")
    groq_enabled_str = await get_or_set_config(db, "groq_enabled", "true")
    fastrouter_enabled_str = await get_or_set_config(db, "fastrouter_enabled", "true")
    openrouter_enabled_str = await get_or_set_config(db, "openrouter_enabled", "true")
    primary_provider = await get_or_set_config(db, "primary_provider", "9router")
    router_model_id = await get_or_set_config(db, "router_model_id", settings.ROUTER_MODEL_ID or "openai/gpt-6-luna")
    groq_model_id = await get_or_set_config(db, "groq_model_id", settings.GROQ_MODEL_ID or "openai/gpt-oss-120b")
    fastrouter_model_id = await get_or_set_config(
        db,
        "fastrouter_model_id",
        settings.FASTROUTER_MODEL_ID or "deepseek/deepseek-v4.1-flash-1214",
    )
    openrouter_model_id = await get_or_set_config(
        db,
        "openrouter_model_id",
        settings.OPENROUTER_MODEL_ID or "nvidia/nemotron-3.5-lightning:free",
    )
    await db.commit()

    return AiModelSettings(
        router_enabled=(router_enabled_str.lower() == "true"),
        groq_enabled=(groq_enabled_str.lower() == "true"),
        fastrouter_enabled=(fastrouter_enabled_str.lower() == "true"),
        openrouter_enabled=(openrouter_enabled_str.lower() == "true"),
        primary_provider=primary_provider,
        router_model_id=router_model_id,
        groq_model_id=groq_model_id,
        fastrouter_model_id=fastrouter_model_id,
        openrouter_model_id=openrouter_model_id,
        router_available=bool(settings.ROUTER_API_KEY),
        groq_available=bool(settings.GROQ_API_KEY),
        fastrouter_available=bool(settings.FASTROUTER_API_KEY),
        openrouter_available=bool(settings.OPENROUTER_API_KEY),
    )


@router.patch("/ai-models", response_model=AiModelSettings)
async def update_ai_model_settings(
    payload: AiModelSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    """Update active AI highlight extraction engine settings."""
    if payload.router_enabled is not None:
        await set_config(db, "router_enabled", "true" if payload.router_enabled else "false")
    if payload.groq_enabled is not None:
        await set_config(db, "groq_enabled", "true" if payload.groq_enabled else "false")
    if payload.fastrouter_enabled is not None:
        await set_config(db, "fastrouter_enabled", "true" if payload.fastrouter_enabled else "false")
    if payload.openrouter_enabled is not None:
        await set_config(db, "openrouter_enabled", "true" if payload.openrouter_enabled else "false")
    if payload.primary_provider is not None:
        if payload.primary_provider not in ("9router", "groq", "fastrouter", "openrouter"):
            raise HTTPException(
                status_code=400,
                detail="Invalid provider. Must be '9router', 'groq', 'fastrouter', or 'openrouter'.",
            )
        await set_config(db, "primary_provider", payload.primary_provider)
    if payload.router_model_id is not None:
        await set_config(db, "router_model_id", payload.router_model_id.strip())
    if payload.groq_model_id is not None:
        await set_config(db, "groq_model_id", payload.groq_model_id.strip())
    if payload.fastrouter_model_id is not None:
        await set_config(db, "fastrouter_model_id", payload.fastrouter_model_id.strip())
    if payload.openrouter_model_id is not None:
        await set_config(db, "openrouter_model_id", payload.openrouter_model_id.strip())

    db.add(AuditEvent(
        actor=user.username,
        action="update_ai_model_settings",
        target_type="system_config",
        details_json=payload.model_dump(exclude_unset=True)
    ))
    await db.commit()

    return await get_ai_model_settings(db, user)


@router.post("/ai-models/toggle-router", response_model=AiModelSettings)
async def toggle_router_engine(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    """Quick toggle to turn 9router ON/OFF to preserve API credits."""
    router_enabled_str = await get_or_set_config(db, "router_enabled", "true")
    new_val = "false" if router_enabled_str.lower() == "true" else "true"
    await set_config(db, "router_enabled", new_val)

    db.add(AuditEvent(
        actor=user.username,
        action="toggle_9router",
        target_type="system_config",
        details_json={"router_enabled": new_val == "true"}
    ))
    await db.commit()

    return await get_ai_model_settings(db, user)
