"""
System metrics, cost estimation, and usage overview endpoints.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.models import ActivityEvent, Streamer, Clip, UsageRecord, User, UserStreamerAccess, AuditEvent
from packages.shared.enums import StreamerStatus, ApprovalStatus, PublishStatus, MetricType
from packages.shared.schemas import (
    MetricSummaryResponse, CostReportResponse, CostLineItem, StreamerCost, DailyCost,
    ClipperUsageResponse, ClipperUsageRow,
)
from packages.shared.activity import CLIP_APPROVED, CLIP_DOWNLOADED, CLIP_VIEWED, VISIT
from packages.shared.storage import storage_manager
from apps.api.auth import require_current_user, require_admin_user

router = APIRouter(prefix="/api/metrics", tags=["metrics"])


def _usd_for_metric(metric_type: str, value: float) -> float:
    """Convert a raw usage quantity into dollars using the configured unit prices.

    Render seconds and stream bandwidth are intentionally priced at $0 here: the
    render happens on the same compute box (already billed as the EC2 line) and
    stream ingress into AWS carries no direct charge.
    """
    if metric_type == MetricType.TRANSCRIPTION_SECONDS.value:
        return (value / 60.0) * settings.DEEPGRAM_USD_PER_MIN
    if metric_type == MetricType.GROQ_PROMPT_TOKENS.value:
        return (value / 1_000_000.0) * settings.ROUTER_USD_PER_MTOK_IN
    if metric_type == MetricType.GROQ_COMPLETION_TOKENS.value:
        return (value / 1_000_000.0) * settings.ROUTER_USD_PER_MTOK_OUT
    return 0.0


@router.get("/summary", response_model=MetricSummaryResponse)
async def get_metrics_summary(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_current_user)
):
    # Monitored streamers count
    total_streamers = await db.scalar(select(func.count(Streamer.id)).where(Streamer.is_monitored == True)) or 0
    active_live = await db.scalar(select(func.count(Streamer.id)).where(Streamer.live_status == StreamerStatus.LIVE.value)) or 0

    # Clips ready and published. Expired clips are hidden from the queue once
    # their 24h media window ends, so they must not stay in the ready count.
    now = datetime.now(timezone.utc)
    clips_ready = await db.scalar(
        select(func.count(Clip.id)).where(
            Clip.approval_status == ApprovalStatus.PENDING_REVIEW.value,
            Clip.expires_at > now,
        )
    ) or 0
    clips_published = await db.scalar(select(func.count(Clip.id)).where(Clip.approval_status == ApprovalStatus.APPROVED.value)) or 0

    # Storage in GB (blocking measurements run off the event loop)
    (r2_used, _), (scratch_used, _) = await asyncio.gather(
        asyncio.to_thread(storage_manager.get_r2_usage),
        asyncio.to_thread(storage_manager.get_scratch_usage),
    )

    # Sum usage records
    deepgram_seconds = await db.scalar(
        select(func.sum(UsageRecord.count_or_value)).where(UsageRecord.metric_type == MetricType.TRANSCRIPTION_SECONDS.value)
    ) or 0.0

    groq_prompt_tokens = await db.scalar(
        select(func.sum(UsageRecord.count_or_value)).where(UsageRecord.metric_type == MetricType.GROQ_PROMPT_TOKENS.value)
    ) or 0.0

    groq_completion_tokens = await db.scalar(
        select(func.sum(UsageRecord.count_or_value)).where(UsageRecord.metric_type == MetricType.GROQ_COMPLETION_TOKENS.value)
    ) or 0.0

    bandwidth_bytes = await db.scalar(
        select(func.sum(UsageRecord.count_or_value)).where(UsageRecord.metric_type == MetricType.STREAM_BANDWIDTH_BYTES.value)
    ) or 0.0

    return MetricSummaryResponse(
        total_streamers_monitored=total_streamers,
        active_live_streams=active_live,
        total_clips_ready=clips_ready,
        total_clips_published=clips_published,
        r2_storage_gb=round(r2_used / (1024 ** 3), 3),
        scratch_storage_gb=round(scratch_used / (1024 ** 3), 3),
        estimated_api_usage={
            "deepgram_minutes": round(deepgram_seconds / 60.0, 1),
            "groq_prompt_tokens": int(groq_prompt_tokens),
            "groq_completion_tokens": int(groq_completion_tokens),
            "bandwidth_gb": round(bandwidth_bytes / (1024 ** 3), 2),
        }
    )


@router.get("/cost", response_model=CostReportResponse)
async def get_cost_report(
    days: int = 30,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user)
):
    """Estimate what the pipeline costs and what each clip costs to produce.

    Admin only. Provider spend and margin are not clipper-facing information.

    Provider costs come from metered usage_records multiplied by the configured
    unit prices; compute is billed as a flat EC2 hourly line. Cost-per-clip is
    total window cost divided by clips produced in the window.
    """
    window_days = max(1, min(days, 180))
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=window_days)

    async def _sum(metric: str) -> float:
        return float(await db.scalar(
            select(func.coalesce(func.sum(UsageRecord.count_or_value), 0.0)).where(
                UsageRecord.metric_type == metric,
                UsageRecord.timestamp >= since,
            )
        ) or 0.0)

    deepgram_seconds = await _sum(MetricType.TRANSCRIPTION_SECONDS.value)
    prompt_tokens = await _sum(MetricType.GROQ_PROMPT_TOKENS.value)
    completion_tokens = await _sum(MetricType.GROQ_COMPLETION_TOKENS.value)
    bandwidth_bytes = await _sum(MetricType.STREAM_BANDWIDTH_BYTES.value)
    render_seconds = await _sum(MetricType.RENDER_SECONDS.value)

    deepgram_usd = _usd_for_metric(MetricType.TRANSCRIPTION_SECONDS.value, deepgram_seconds)
    llm_usd = (
        _usd_for_metric(MetricType.GROQ_PROMPT_TOKENS.value, prompt_tokens)
        + _usd_for_metric(MetricType.GROQ_COMPLETION_TOKENS.value, completion_tokens)
    )

    r2_bytes, _ = await asyncio.to_thread(storage_manager.get_r2_usage)
    r2_gb = r2_bytes / (1024 ** 3)
    # R2 is billed monthly; approximate the window's share from current usage.
    r2_usd = r2_gb * settings.R2_USD_PER_GB_MONTH * (window_days / 30.0)

    infra_usd = settings.EC2_USD_PER_HOUR * 24.0 * window_days

    provider_total = deepgram_usd + llm_usd + r2_usd
    total = provider_total + infra_usd

    # Count clip *renders*, not surviving Clip rows. Operators delete clips to
    # reclaim R2 space, so the Clip table badly undercounts what was actually
    # produced. Every full render writes exactly one RENDER_SECONDS usage record
    # and usage_records are never purged, so this count is deletion-proof.
    clips_produced = int(await db.scalar(
        select(func.count(UsageRecord.id)).where(
            UsageRecord.metric_type == MetricType.RENDER_SECONDS.value,
            UsageRecord.timestamp >= since,
        )
    ) or 0)
    # Approvals are read from the audit log, which also survives clip deletion.
    clips_approved = int(await db.scalar(
        select(func.count(AuditEvent.id)).where(
            AuditEvent.action == "approve_clip",
            AuditEvent.timestamp >= since,
        )
    ) or 0)

    line_items = [
        CostLineItem(
            key="deepgram", label="Deepgram transcription", usd=round(deepgram_usd, 4),
            detail=f"{deepgram_seconds / 60.0:,.0f} min @ ${settings.DEEPGRAM_USD_PER_MIN}/min",
        ),
        CostLineItem(
            key="ai_scoring", label="AI highlight scoring", usd=round(llm_usd, 4),
            detail=f"{int(prompt_tokens):,} in / {int(completion_tokens):,} out tokens",
        ),
        CostLineItem(
            key="r2", label="R2 storage", usd=round(r2_usd, 4),
            detail=f"{r2_gb:.2f} GB stored",
        ),
        CostLineItem(
            key="ec2", label="EC2 compute", usd=round(infra_usd, 4),
            detail=f"${settings.EC2_USD_PER_HOUR}/hr x {window_days}d",
        ),
    ]

    usage = {
        "deepgram_minutes": round(deepgram_seconds / 60.0, 1),
        "prompt_tokens": int(prompt_tokens),
        "completion_tokens": int(completion_tokens),
        "bandwidth_gb": round(bandwidth_bytes / (1024 ** 3), 2),
        "render_hours": round(render_seconds / 3600.0, 2),
        "r2_storage_gb": round(r2_gb, 3),
    }

    # Daily variable-cost series (+ flat infra per day), every day in the window.
    rows = (await db.execute(
        select(func.date(UsageRecord.timestamp), UsageRecord.metric_type,
               func.sum(UsageRecord.count_or_value))
        .where(UsageRecord.timestamp >= since)
        .group_by(func.date(UsageRecord.timestamp), UsageRecord.metric_type)
    )).all()

    infra_per_day = settings.EC2_USD_PER_HOUR * 24.0
    day_keys = [(now.date() - timedelta(days=i)).isoformat() for i in range(window_days)]
    day_usd: Dict[str, float] = {k: 0.0 for k in day_keys}
    for dkey, mtype, val in rows:
        key = str(dkey)[:10]
        if key in day_usd:
            day_usd[key] += _usd_for_metric(mtype, float(val or 0.0))
    daily = [
        DailyCost(date=k, usd=round(day_usd[k] + infra_per_day, 4))
        for k in reversed(day_keys)
    ]

    # Per-streamer provider cost (bandwidth/render/transcription carry streamer_id).
    per_streamer_usd: Dict[int, float] = {}
    srows = (await db.execute(
        select(UsageRecord.streamer_id, UsageRecord.metric_type,
               func.sum(UsageRecord.count_or_value))
        .where(UsageRecord.timestamp >= since, UsageRecord.streamer_id.isnot(None))
        .group_by(UsageRecord.streamer_id, UsageRecord.metric_type)
    )).all()
    for sid, mtype, val in srows:
        per_streamer_usd[sid] = per_streamer_usd.get(sid, 0.0) + _usd_for_metric(mtype, float(val or 0.0))

    clips_by_streamer: Dict[int, int] = {}
    crows = (await db.execute(
        select(UsageRecord.streamer_id, func.count(UsageRecord.id))
        .where(
            UsageRecord.metric_type == MetricType.RENDER_SECONDS.value,
            UsageRecord.timestamp >= since,
            UsageRecord.streamer_id.isnot(None),
        )
        .group_by(UsageRecord.streamer_id)
    )).all()
    for sid, cnt in crows:
        if sid is not None:
            clips_by_streamer[sid] = int(cnt)

    sids = set(per_streamer_usd) | set(clips_by_streamer)
    names: Dict[int, str] = {}
    if sids:
        for s in (await db.execute(select(Streamer).where(Streamer.id.in_(sids)))).scalars().all():
            names[s.id] = s.display_name

    by_streamer = [
        StreamerCost(
            streamer_id=sid,
            name=names.get(sid, f"Streamer {sid}"),
            usd=round(per_streamer_usd.get(sid, 0.0), 4),
            clips=clips_by_streamer.get(sid, 0),
        )
        for sid in sorted(sids, key=lambda s: per_streamer_usd.get(s, 0.0), reverse=True)
    ]

    return CostReportResponse(
        window_days=window_days,
        generated_at=now,
        total_usd=round(total, 4),
        provider_total_usd=round(provider_total, 4),
        infra_total_usd=round(infra_usd, 4),
        line_items=line_items,
        usage=usage,
        clips_produced=clips_produced,
        clips_approved=clips_approved,
        cost_per_clip=round(total / clips_produced, 4) if clips_produced else None,
        cost_per_approved_clip=round(total / clips_approved, 4) if clips_approved else None,
        projected_monthly_usd=round(total / window_days * 30.0, 2),
        daily=daily,
        by_streamer=by_streamer,
    )


@router.get("/clipper-usage", response_model=ClipperUsageResponse)
async def get_clipper_usage(
    days: int = 30,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_user),
):
    """
    What each clipper actually did in the window.

    Downloads and views are derived from the append-only activity table, so this
    is real usage rather than a counter that can drift. It answers the two
    questions seat pricing needs: who is consuming the platform, and which
    streamers are earning their share of the roster.
    """
    window_days = max(1, min(days, 180))
    since = datetime.now(timezone.utc) - timedelta(days=window_days)

    users = (await db.execute(select(User))).scalars().all()

    access_rows = (
        await db.execute(select(UserStreamerAccess.user_id, UserStreamerAccess.streamer_id))
    ).all()
    streamers_by_user: Dict[int, List[int]] = {}
    for uid, sid in access_rows:
        streamers_by_user.setdefault(uid, []).append(sid)

    rows = (
        await db.execute(
            select(
                ActivityEvent.user_id,
                ActivityEvent.action,
                func.count(ActivityEvent.id),
                func.count(func.distinct(func.date(ActivityEvent.created_at))),
                func.max(ActivityEvent.created_at),
            )
            .where(
                ActivityEvent.created_at >= since,
                ActivityEvent.user_id.isnot(None),
            )
            .group_by(ActivityEvent.user_id, ActivityEvent.action)
        )
    ).all()

    per_user: Dict[int, Dict[str, int]] = {}
    last_seen: Dict[int, datetime] = {}
    for uid, action, count, _active_days, latest in rows:
        bucket = per_user.setdefault(uid, {"downloaded": 0, "viewed": 0, "approved": 0})
        if action == CLIP_DOWNLOADED:
            bucket["downloaded"] += int(count)
        elif action == CLIP_VIEWED:
            bucket["viewed"] += int(count)
        elif action == CLIP_APPROVED:
            bucket["approved"] += int(count)
        if latest is not None:
            if uid not in last_seen or latest > last_seen[uid]:
                last_seen[uid] = latest

    # Active days has to count visits and downloads together, so it is computed
    # separately from the per-action buckets above.
    active_day_rows = (
        await db.execute(
            select(ActivityEvent.user_id, func.count(func.distinct(func.date(ActivityEvent.created_at))))
            .where(
                ActivityEvent.created_at >= since,
                ActivityEvent.user_id.isnot(None),
                ActivityEvent.action.in_([VISIT, CLIP_DOWNLOADED, CLIP_VIEWED, CLIP_APPROVED]),
            )
            .group_by(ActivityEvent.user_id)
        )
    ).all()
    active_days = {uid: int(count) for uid, count in active_day_rows}

    out: List[ClipperUsageRow] = []
    total_downloads = 0
    active_clippers = 0
    for u in users:
        bucket = per_user.get(u.id, {"downloaded": 0, "viewed": 0, "approved": 0})
        ad = active_days.get(u.id, 0)
        if not u.is_admin and (ad > 0 or bucket["downloaded"] > 0):
            active_clippers += 1
        total_downloads += bucket["downloaded"]
        out.append(ClipperUsageRow(
            user_id=u.id,
            username=u.username,
            email=u.email,
            is_admin=bool(u.is_admin),
            clips_downloaded=bucket["downloaded"],
            clips_viewed=bucket["viewed"],
            clips_approved=bucket["approved"],
            active_days=ad,
            last_seen_at=last_seen.get(u.id),
            streamer_ids=sorted(streamers_by_user.get(u.id, [])),
        ))

    # Busiest clippers first; admins last so the team view starts with customers.
    out.sort(key=lambda r: (r.is_admin, -r.clips_downloaded, -r.active_days, r.username.lower()))

    return ClipperUsageResponse(
        window_days=window_days,
        generated_at=datetime.now(timezone.utc),
        total_clips_downloaded=total_downloads,
        active_clippers=active_clippers,
        rows=out,
    )
