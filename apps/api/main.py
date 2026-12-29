"""
Main FastAPI Application for the Live Stream Clipping Platform.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from packages.shared.config import settings
from packages.shared.database import init_db, AsyncSessionLocal
from apps.api.auth import seed_initial_admin
from apps.api.routes import (
    auth, streamers, permissions, sessions, segments,
    candidates, clips, publishing, storage,
    metrics, audit, health, settings_router, billing, operations
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Initialize database schema and default admin
    await init_db()
    async with AsyncSessionLocal() as db:
        await seed_initial_admin(db)
        # Billing catalogue and grandfathering run every boot; both are idempotent
        # and never modify an existing plan price or a live customer's terms.
        # A failure here must never take the clip pipeline down with it: billing
        # is additive, so the API keeps serving and the error is logged loudly.
        try:
            from packages.shared.billing_service import (
                seed_default_plans,
                grandfather_existing_users,
            )

            await seed_default_plans(db)
            await grandfather_existing_users(db)
        except Exception:
            import logging

            logging.getLogger("startup").exception(
                "Billing initialisation failed; the app is still serving. "
                "Billing routes will return errors until this is fixed."
            )
    yield
    # Shutdown logic if any


app = FastAPI(
    title=settings.APP_NAME,
    description="Automated livestream capture (TikTok / Twitch / YouTube), AI highlight detection, vertical video editing, and publishing.",
    version="1.0.0",
    lifespan=lifespan
)

# CORS Configuration — locked to the dashboard origin.
_cors_origins = settings.CORS_ORIGINS
if not _cors_origins:
    # Derive from the public URL so the default is never "*".
    from urllib.parse import urlparse
    _p = urlparse(settings.PUBLIC_BASE_URL)
    _cors_origins = [f"{_p.scheme}://{_p.netloc}"] if _p.netloc else ["http://localhost:5173"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Trial-Locked-Clips"],
)

# Include API Routers
app.include_router(auth.router)
app.include_router(streamers.router)
app.include_router(permissions.router)
app.include_router(sessions.router)
app.include_router(segments.router)
app.include_router(candidates.router)
app.include_router(clips.router)
app.include_router(publishing.router)
app.include_router(storage.router)
app.include_router(metrics.router)
app.include_router(audit.router)
app.include_router(health.router)
app.include_router(settings_router.router)
app.include_router(billing.router)
app.include_router(operations.router)

# Serve web dashboard build if it exists
web_dist = Path(__file__).parent.parent / "web" / "dist"
if web_dist.exists():
    app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="web")


@app.get("/api")
async def root():
    return {
        "app": settings.APP_NAME,
        "version": "1.0.0",
        "docs_url": "/docs",
        "health_url": "/api/health"
    }
