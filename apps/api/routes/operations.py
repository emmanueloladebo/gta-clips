"""Admin operations: scorecard, failure queue, support issue log and status notice."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.activity import CLIP_DOWNLOADED, CLIP_VIEWED
from packages.shared.billing_service import billing_overview
from packages.shared.database import get_db
from packages.shared.enums import (
    PaymentProofStatus,
    SegmentStatus,
)
from packages.shared.models import (
    AccessGrant,
    ActivityEvent,
    Candidate,
    PaymentProof,
    RenderFailure,
    Segment,
    StreamSession,
    Subscription,
    SupportIssue,
    User,
)
from packages.shared.platform_status import (
    get_failure_queue,
    get_status_notice,
    is_render_swept_failure,
    is_transcription_failure,
    set_status_notice,
)
from apps.api.auth import require_admin_user

router = APIRouter(prefix="/api/operations", tags=["operations"])

ISSUE_CATEGORIES = (
    "payment_access",
    "capture_clips",
    "streamer_request",
    "billing_refund",
    "other",
)
ISSUE_STATUSES = ("open", "resolved")


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    value = _as_utc(value)
    return value.isoformat() if value else None


def _rate(numerator: int, denominator: int) -> Optional[float]:
    if not denominator:
        return None
    return round(numerator / denominator, 4)


class SupportIssueCreate(BaseModel):
    category: str = Field(default="other")
    summary: str = Field(..., min_length=2, max_length=255)
    detail: Optional[str] = Field(default=None, max_length=4000)
    user_email: Optional[str] = Field(default=None, max_length=255)


class SupportIssueUpdate(BaseModel):
    category: Optional[str] = None
    summary: Optional[str] = Field(default=None, min_length=2, max_length=255)
    detail: Optional[str] = Field(default=None, max_length=4000)
    user_email: Optional[str] = Field(default=None, max_length=255)
    status: Optional[str] = None


class StatusNoticeUpdate(BaseModel):
    note: str = Field(default="", max_length=2000)


def _serialize_issue(issue: SupportIssue) -> Dict[str, Any]:
    return {
        "id": issue.id,
        "category": issue.category,
        "summary": issue.summary,
        "detail": issue.detail,
        "user_email": issue.user_email,
        "status": issue.status,
        "created_by": issue.created_by,
        "resolved_at": _iso(issue.resolved_at),
        "created_at": _iso(issue.created_at),
    }


@router.get("/admin/failures")
async def admin_failure_queue(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """One place for stalled captures, failed transcriptions and failed renders."""
    return await get_failure_queue(db)


@router.get("/admin/scorecard")
async def admin_scorecard(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Small operations scorecard built from real database records."""
    now = datetime.now(timezone.utc)
    since_7d = now - timedelta(days=7)

    # 1. Signups that reach their first delivered clip. A clip counts as
    # delivered once the clipper opens or downloads it; activity rows survive
    # clip cleanup, so the number stays accurate after the 24h media window.
    clipper_ids = (await db.execute(
        select(User.id).where(User.is_admin == False)  # noqa: E712
    )).scalars().all()
    signups_total = len(clipper_ids)
    first_clip_user_ids: List[int] = []
    if clipper_ids:
        first_clip_user_ids = (await db.execute(
            select(ActivityEvent.user_id)
            .where(
                ActivityEvent.user_id.in_(clipper_ids),
                ActivityEvent.action.in_((CLIP_DOWNLOADED, CLIP_VIEWED)),
            )
            .group_by(ActivityEvent.user_id)
        )).scalars().all()
    signups_with_first_clip = len([uid for uid in first_clip_user_ids if uid is not None])

    # 2. Payment proof submitted -> approved time.
    proof_rows = (await db.execute(
        select(PaymentProof).where(PaymentProof.reviewed_at.isnot(None))
    )).scalars().all()
    approval_minutes: List[float] = []
    approved_count = 0
    for proof in proof_rows:
        if proof.status != PaymentProofStatus.APPROVED.value:
            continue
        created = _as_utc(proof.created_at)
        reviewed = _as_utc(proof.reviewed_at)
        if created and reviewed:
            approved_count += 1
            approval_minutes.append(max(0.0, (reviewed - created).total_seconds() / 60.0))
    pending_proofs = int(await db.scalar(
        select(func.count(PaymentProof.id)).where(
            PaymentProof.status == PaymentProofStatus.PENDING.value
        )
    ) or 0)
    approval_minutes.sort()
    avg_approval_minutes = (
        round(sum(approval_minutes) / len(approval_minutes), 1)
        if approval_minutes else None
    )
    median_approval_minutes = None
    if approval_minutes:
        mid = len(approval_minutes) // 2
        if len(approval_minutes) % 2:
            median_approval_minutes = round(approval_minutes[mid], 1)
        else:
            median_approval_minutes = round(
                (approval_minutes[mid - 1] + approval_minutes[mid]) / 2.0, 1
            )

    # 3. Failed captures, failed transcriptions and failed renders.
    failed_segments = (await db.execute(
        select(Segment.created_at, Segment.error_message).where(
            Segment.status == SegmentStatus.FAILED.value
        )
    )).all()
    failed_captures_total = 0
    failed_captures_7d = 0
    failed_transcriptions_total = 0
    failed_transcriptions_7d = 0
    for created_at, error_message in failed_segments:
        created = _as_utc(created_at)
        recent = created is not None and created >= since_7d
        if is_transcription_failure(error_message):
            failed_transcriptions_total += 1
            if recent:
                failed_transcriptions_7d += 1
        elif is_render_swept_failure(error_message):
            # Counted by the render failure ledger, not again as a capture failure.
            continue
        else:
            failed_captures_total += 1
            if recent:
                failed_captures_7d += 1

    render_failure_times = (await db.execute(
        select(RenderFailure.created_at)
    )).scalars().all()
    failed_renders_total = len(render_failure_times)
    failed_renders_7d = sum(
        1 for ts in render_failure_times
        if (t := _as_utc(ts)) is not None and t >= since_7d
    )
    # Candidate rows that failed before the append-only ledger existed still
    # show up in the failure queue; keep the scorecard from reading zero then.
    legacy_render_errors = int(await db.scalar(
        select(func.count(Candidate.id)).where(
            Candidate.render_error.isnot(None),
            Candidate.status != "rendered",
        )
    ) or 0)

    # 4. Trial -> paid conversion.
    trial_user_ids = set((await db.execute(
        select(AccessGrant.user_id).where(AccessGrant.access_type == "trial")
    )).scalars().all())
    paid_user_ids = set((await db.execute(
        select(PaymentProof.user_id).where(
            PaymentProof.status == PaymentProofStatus.APPROVED.value
        )
    )).scalars().all())
    paid_user_ids.update((await db.execute(
        select(Subscription.user_id).where(Subscription.plan_version_id.isnot(None))
    )).scalars().all())
    trial_converted = len(trial_user_ids & paid_user_ids)

    # 5. Most common support issues from the admin issue log.
    issue_rows = (await db.execute(select(SupportIssue))).scalars().all()
    category_counts: Dict[str, Dict[str, int]] = {
        category: {"count": 0, "open": 0} for category in ISSUE_CATEGORIES
    }
    for issue in issue_rows:
        bucket = category_counts.setdefault(issue.category, {"count": 0, "open": 0})
        bucket["count"] += 1
        if issue.status != "resolved":
            bucket["open"] += 1
    by_category = [
        {"category": category, "count": counts["count"], "open": counts["open"]}
        for category, counts in category_counts.items()
        if counts["count"] > 0
    ]
    by_category.sort(key=lambda item: (-item["count"], item["category"]))

    billing = await billing_overview(db)

    return {
        "generated_at": now.isoformat(),
        "signups": {
            "total": signups_total,
            "reached_first_clip": signups_with_first_clip,
            "rate": _rate(signups_with_first_clip, signups_total),
        },
        "payment_proofs": {
            "approved_count": approved_count,
            "pending_count": pending_proofs,
            "avg_approval_minutes": avg_approval_minutes,
            "median_approval_minutes": median_approval_minutes,
        },
        "failures": {
            "failed_captures_7d": failed_captures_7d,
            "failed_captures_total": failed_captures_total,
            "failed_transcriptions_7d": failed_transcriptions_7d,
            "failed_transcriptions_total": failed_transcriptions_total,
            "failed_renders_7d": failed_renders_7d,
            "failed_renders_total": failed_renders_total,
            "legacy_render_errors": legacy_render_errors,
        },
        "trial_conversion": {
            "trial_users": len(trial_user_ids),
            "converted": trial_converted,
            "rate": _rate(trial_converted, len(trial_user_ids)),
        },
        "support_issues": {
            "total": len(issue_rows),
            "open": sum(1 for i in issue_rows if i.status != "resolved"),
            "by_category": by_category,
        },
        "billing": billing,
    }


@router.get("/admin/issues")
async def list_support_issues(
    status: str = "all",
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    stmt = select(SupportIssue).order_by(SupportIssue.created_at.desc(), SupportIssue.id.desc())
    if status in ISSUE_STATUSES:
        stmt = stmt.where(SupportIssue.status == status)
    issues = (await db.execute(stmt.limit(300))).scalars().all()
    return [_serialize_issue(issue) for issue in issues]


@router.post("/admin/issues")
async def create_support_issue(
    payload: SupportIssueCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    category = payload.category if payload.category in ISSUE_CATEGORIES else "other"
    issue = SupportIssue(
        category=category,
        summary=payload.summary.strip(),
        detail=(payload.detail or "").strip() or None,
        user_email=(payload.user_email or "").strip() or None,
        status="open",
        created_by=admin.username,
    )
    db.add(issue)
    await db.commit()
    await db.refresh(issue)
    return _serialize_issue(issue)


@router.patch("/admin/issues/{issue_id}")
async def update_support_issue(
    issue_id: int,
    payload: SupportIssueUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    issue = await db.get(SupportIssue, issue_id)
    if issue is None:
        raise HTTPException(status_code=404, detail="Support issue not found")
    if payload.category is not None:
        if payload.category not in ISSUE_CATEGORIES:
            raise HTTPException(status_code=400, detail="Unknown support issue category")
        issue.category = payload.category
    if payload.summary is not None:
        issue.summary = payload.summary.strip()
    if payload.detail is not None:
        issue.detail = payload.detail.strip() or None
    if payload.user_email is not None:
        issue.user_email = payload.user_email.strip() or None
    if payload.status is not None:
        if payload.status not in ISSUE_STATUSES:
            raise HTTPException(status_code=400, detail="Status must be open or resolved")
        issue.status = payload.status
        issue.resolved_at = datetime.now(timezone.utc) if payload.status == "resolved" else None
    await db.commit()
    await db.refresh(issue)
    return _serialize_issue(issue)


@router.get("/admin/notice")
async def admin_get_notice(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    return await get_status_notice(db)


@router.put("/admin/notice")
async def admin_set_notice(
    payload: StatusNoticeUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    return await set_status_notice(db, payload.note)
