"""Platform status, admin failure queue, operations scorecard and issue log."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from apps.api.auth import create_access_token, get_password_hash
from packages.shared.enums import (
    CandidateStatus,
    PaymentProofStatus,
    PlatformType,
    SegmentStatus,
    SessionStatus,
    StreamerStatus,
)
from packages.shared.models import (
    AccessGrant,
    ActivityEvent,
    Candidate,
    Clip,
    PaymentProof,
    RenderFailure,
    Segment,
    StreamSession,
    Streamer,
    User,
    UserStreamerAccess,
)
from packages.shared.platform_status import (
    get_failure_queue,
    get_platform_status,
    get_status_notice,
)


def _user(db, name, *, admin=False):
    user = User(
        username=name,
        email=f"{name}@example.com",
        hashed_password=get_password_hash("password123"),
        is_active=True,
        is_admin=admin,
    )
    db.add(user)
    return user


def _streamer(db, name, platform=PlatformType.TWITCH.value, live=StreamerStatus.OFFLINE.value):
    streamer = Streamer(
        platform=platform,
        channel_id=name.lower(),
        channel_url=f"https://example.com/{name.lower()}",
        display_name=name,
        is_monitored=True,
        live_status=live,
    )
    db.add(streamer)
    return streamer


@pytest.mark.asyncio
async def test_platform_status_counts_required_states_and_last_capture(db_session):
    now = datetime.now(timezone.utc)
    live = _streamer(db_session, "StatusLive", live=StreamerStatus.LIVE.value)
    stalled = _streamer(db_session, "StatusStalled", live=StreamerStatus.LIVE.value)
    offline = _streamer(db_session, "StatusOffline", platform=PlatformType.TIKTOK.value)
    await db_session.flush()

    live_session = StreamSession(
        streamer_id=live.id,
        status=SessionStatus.ACTIVE.value,
        started_at=now - timedelta(minutes=5),
    )
    stalled_session = StreamSession(
        streamer_id=stalled.id,
        status=SessionStatus.ACTIVE.value,
        started_at=now - timedelta(minutes=60),
    )
    db_session.add_all([live_session, stalled_session])
    await db_session.flush()

    live_recording = Segment(
        session_id=live_session.id,
        sequence_num=1,
        file_path="/tmp/live_recording.ts",
        status=SegmentStatus.RECORDING.value,
        created_at=now - timedelta(minutes=1),
    )
    live_processing = Segment(
        session_id=live_session.id,
        sequence_num=2,
        file_path="/tmp/live_processing.ts",
        status=SegmentStatus.TRANSCRIBED.value,
        created_at=now - timedelta(minutes=8),
    )
    live_failed_capture = Segment(
        session_id=live_session.id,
        sequence_num=3,
        file_path="/tmp/live_bad_capture.ts",
        status=SegmentStatus.FAILED.value,
        error_message="Capture interrupted by server restart",
        created_at=now - timedelta(minutes=10),
    )
    live_failed_transcription = Segment(
        session_id=live_session.id,
        sequence_num=4,
        file_path="/tmp/live_bad_transcript.ts",
        status=SegmentStatus.FAILED.value,
        error_message="Transcription error: Deepgram timed out",
        created_at=now - timedelta(minutes=12),
    )
    stale_segment = Segment(
        session_id=stalled_session.id,
        sequence_num=1,
        file_path="/tmp/stalled.ts",
        status=SegmentStatus.RECORDED.value,
        created_at=now - timedelta(minutes=45),
    )
    old_failed = Segment(
        session_id=stalled_session.id,
        sequence_num=2,
        file_path="/tmp/old_failed.ts",
        status=SegmentStatus.FAILED.value,
        error_message="Capture interrupted",
        created_at=now - timedelta(hours=30),
    )
    db_session.add_all([
        live_recording,
        live_processing,
        live_failed_capture,
        live_failed_transcription,
        stale_segment,
        old_failed,
    ])
    await db_session.flush()

    failed_candidate = Candidate(
        segment_id=live_processing.id,
        start_second=0,
        end_second=20,
        duration_seconds=20,
        hook_summary="A failed moment",
        why_highlight="The encoder could not cut it.",
        evidence_quote="Clip this.",
        status=CandidateStatus.REJECTED.value,
        render_error="Render failed: encoder error",
        render_failed_at=now - timedelta(minutes=2),
        render_attempts=3,
    )
    db_session.add(failed_candidate)
    db_session.add_all([
        Clip(
            streamer_id=live.id,
            title="Ready clip",
            expires_at=now + timedelta(hours=12),
        ),
        Clip(
            streamer_id=live.id,
            title="Expired clip",
            expires_at=now - timedelta(hours=1),
        ),
    ])
    await db_session.commit()

    ids = {live.id, stalled.id, offline.id}
    status = await get_platform_status(db_session, ids)

    assert status["streamers_total"] == 3
    assert status["live_streamers"] == 2
    assert status["offline_streamers"] == 1
    assert status["recording_streamers"] == 1
    assert status["processing_segments"] == 2  # one in-flight segment per live streamer
    assert status["clips_ready"] == 1
    assert status["stalled_captures"] == 1
    assert status["failed_captures"] == 1  # the 30h-old failure is outside the 24h window
    assert status["failed_transcriptions"] == 1
    assert status["failed_renders"] == 1
    assert status["failed_or_stalled"] == 4
    assert status["status"] == "attention"
    assert status["last_successful_capture_at"] is not None

    rows = {row["display_name"]: row for row in status["streamers"]}
    assert rows["StatusLive"]["live_status"] == "live"
    assert rows["StatusLive"]["recording"] is True
    assert rows["StatusLive"]["clips_ready"] == 1
    assert rows["StatusLive"]["failed_captures"] == 1
    assert rows["StatusLive"]["failed_transcriptions"] == 1
    assert rows["StatusLive"]["failed_renders"] == 1
    assert rows["StatusStalled"]["stalled"] is True
    assert rows["StatusStalled"]["recording"] is False
    assert rows["StatusStalled"]["processing_segments"] == 1
    assert rows["StatusOffline"]["live_status"] == "offline"

    queue = await get_failure_queue(db_session)
    assert any(row["streamer_id"] == stalled.id for row in queue["stalled_captures"])
    assert any(row["segment_id"] == live_failed_capture.id for row in queue["failed_captures"])
    assert any(
        row["segment_id"] == live_failed_transcription.id for row in queue["failed_transcriptions"]
    )
    assert any(row["candidate_id"] == failed_candidate.id for row in queue["failed_renders"])


@pytest.mark.asyncio
async def test_status_endpoint_scopes_streamers_and_shows_admin_notice(
    client, db_session, auth_headers
):
    live = _streamer(db_session, "PublicLive", live=StreamerStatus.LIVE.value)
    other = _streamer(db_session, "OtherHidden")
    clipper = _user(db_session, "statusclipper")
    await db_session.flush()
    db_session.add(UserStreamerAccess(user_id=clipper.id, streamer_id=live.id))
    await db_session.commit()

    # Admin updates the public status note.
    save = await client.put(
        "/api/operations/admin/notice",
        headers=auth_headers,
        json={"note": "TikTok capture is slower than usual today."},
    )
    assert save.status_code == 200, save.text
    assert save.json()["note"] == "TikTok capture is slower than usual today."

    # Anonymous visitor gets aggregate counts and the notice, never streamer names.
    public = await client.get("/api/health/status")
    assert public.status_code == 200, public.text
    body = public.json()
    assert body["streamers"] == []
    assert body["notice"]["note"] == "TikTok capture is slower than usual today."
    assert body["streamers_total"] >= 1

    # Admin sees full streamer detail.
    admin_view = await client.get("/api/health/status", headers=auth_headers)
    assert admin_view.status_code == 200
    admin_names = {row["display_name"] for row in admin_view.json()["streamers"]}
    assert {"PublicLive", "OtherHidden"} <= admin_names

    # Clipper sees only the streamer assigned to them.
    token = create_access_token({"sub": clipper.username})
    clipper_view = await client.get(
        "/api/health/status", headers={"Authorization": f"Bearer {token}"}
    )
    assert clipper_view.status_code == 200
    clipper_rows = clipper_view.json()["streamers"]
    assert [row["streamer_id"] for row in clipper_rows] == [live.id]
    assert clipper_view.json()["streamers_total"] == 1

    # Clipper cannot open admin operations endpoints.
    for path in (
        "/api/operations/admin/scorecard",
        "/api/operations/admin/failures",
        "/api/operations/admin/issues",
    ):
        res = await client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert res.status_code in (401, 403), (path, res.status_code)

    # Clearing the note removes it from the public status page.
    clear = await client.put(
        "/api/operations/admin/notice", headers=auth_headers, json={"note": ""}
    )
    assert clear.status_code == 200
    assert clear.json()["note"] == ""
    assert (await get_status_notice(db_session))["note"] == ""


@pytest.mark.asyncio
async def test_admin_scorecard_uses_real_records_and_issue_log(
    client, db_session, auth_headers
):
    before = (await client.get("/api/operations/admin/scorecard", headers=auth_headers)).json()

    now = datetime.now(timezone.utc)
    reached = _user(db_session, "score_reached")
    quiet = _user(db_session, "score_quiet")
    await db_session.flush()

    db_session.add_all([
        ActivityEvent(user_id=reached.id, actor=reached.username, action="clip.downloaded"),
        ActivityEvent(user_id=reached.id, actor=reached.username, action="auth.login_success"),
        AccessGrant(
            user_id=reached.id,
            access_type="trial",
            created_by="test",
        ),
    ])

    # Approved proof submitted 90 minutes before it was reviewed, plus a pending one.
    db_session.add_all([
        PaymentProof(
            user_id=reached.id,
            item_type="plan",
            item_code="single",
            item_name="Single",
            amount=Decimal("5000"),
            currency="NGN",
            transaction_ref="SCORE-APPROVED-1",
            status=PaymentProofStatus.APPROVED.value,
            reviewed_by="testadmin",
            reviewed_at=now,
            created_at=now - timedelta(minutes=90),
        ),
        PaymentProof(
            user_id=quiet.id,
            item_type="plan",
            item_code="single",
            item_name="Single",
            amount=Decimal("5000"),
            currency="NGN",
            transaction_ref="SCORE-PENDING-1",
            status=PaymentProofStatus.PENDING.value,
            created_at=now,
        ),
    ])

    live = _streamer(db_session, "ScoreStreamer")
    await db_session.flush()
    session = StreamSession(streamer_id=live.id, status=SessionStatus.ACTIVE.value)
    db_session.add(session)
    await db_session.flush()
    capture_failed = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path="/tmp/score_capture.ts",
        status=SegmentStatus.FAILED.value,
        error_message="Capture interrupted by server restart",
        created_at=now,
    )
    transcript_failed = Segment(
        session_id=session.id,
        sequence_num=2,
        file_path="/tmp/score_transcript.ts",
        status=SegmentStatus.FAILED.value,
        error_message="Audio extraction failed or audio stream absent",
        created_at=now,
    )
    db_session.add_all([capture_failed, transcript_failed])
    await db_session.flush()
    db_session.add(
        RenderFailure(
            segment_id=capture_failed.id,
            streamer_id=live.id,
            attempt=3,
            error_message="Render failed: no valid clip file",
            created_at=now,
        )
    )
    await db_session.commit()

    created_issue = await client.post(
        "/api/operations/admin/issues",
        headers=auth_headers,
        json={
            "category": "capture_clips",
            "summary": "Scorecard test: clips not appearing",
            "detail": "Checked worker and re-ran render.",
            "user_email": "score_reached@example.com",
        },
    )
    assert created_issue.status_code == 200, created_issue.text
    issue_id = created_issue.json()["id"]

    after = (await client.get("/api/operations/admin/scorecard", headers=auth_headers)).json()

    assert after["signups"]["total"] - before["signups"]["total"] == 2
    assert after["signups"]["reached_first_clip"] - before["signups"]["reached_first_clip"] == 1
    assert after["signups"]["rate"] is not None

    assert after["payment_proofs"]["approved_count"] - before["payment_proofs"]["approved_count"] == 1
    assert after["payment_proofs"]["pending_count"] - before["payment_proofs"]["pending_count"] == 1
    assert after["payment_proofs"]["avg_approval_minutes"] is not None
    assert after["payment_proofs"]["median_approval_minutes"] is not None

    assert after["failures"]["failed_captures_7d"] - before["failures"]["failed_captures_7d"] == 1
    assert (
        after["failures"]["failed_transcriptions_7d"]
        - before["failures"]["failed_transcriptions_7d"]
        == 1
    )
    assert after["failures"]["failed_renders_7d"] - before["failures"]["failed_renders_7d"] == 1

    assert after["trial_conversion"]["trial_users"] - before["trial_conversion"]["trial_users"] == 1
    assert after["trial_conversion"]["converted"] - before["trial_conversion"]["converted"] == 1

    before_capture = next(
        (c for c in before["support_issues"]["by_category"] if c["category"] == "capture_clips"),
        {"count": 0, "open": 0},
    )
    after_capture = next(
        c for c in after["support_issues"]["by_category"] if c["category"] == "capture_clips"
    )
    assert after_capture["count"] - before_capture["count"] == 1
    assert after_capture["open"] - before_capture["open"] == 1
    assert "billing" in after

    # Problematic open issues show up in the filtered list and can be resolved.
    open_issues = await client.get(
        "/api/operations/admin/issues?status=open", headers=auth_headers
    )
    assert open_issues.status_code == 200
    assert any(row["id"] == issue_id for row in open_issues.json())

    resolved = await client.patch(
        f"/api/operations/admin/issues/{issue_id}",
        headers=auth_headers,
        json={"status": "resolved"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolved_at"] is not None

    after_resolve = (
        await client.get("/api/operations/admin/scorecard", headers=auth_headers)
    ).json()
    after_capture_resolved = next(
        c for c in after_resolve["support_issues"]["by_category"] if c["category"] == "capture_clips"
    )
    assert after_capture_resolved["open"] - before_capture["open"] == 0

    # Invalid category and missing issue return clear errors.
    bad_category = await client.post(
        "/api/operations/admin/issues",
        headers=auth_headers,
        json={"category": "not-real", "summary": "Falls back to other"},
    )
    assert bad_category.status_code == 200
    assert bad_category.json()["category"] == "other"

    missing = await client.patch(
        "/api/operations/admin/issues/999999",
        headers=auth_headers,
        json={"status": "resolved"},
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_render_worker_records_failed_render_on_swept_capture(
    db_session, mock_session_factory, tmp_path, monkeypatch
):
    from packages.shared.enums import CandidateStatus
    from workers.render_worker import render_worker

    streamer = _streamer(db_session, "RenderFailureStreamer")
    await db_session.flush()
    session = StreamSession(streamer_id=streamer.id, status=SessionStatus.ACTIVE.value)
    db_session.add(session)
    await db_session.flush()
    source_path = tmp_path / "swept.ts"
    source_path.write_bytes(b"captured")
    segment = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path=str(source_path),
        status=SegmentStatus.SCORED.value,
        duration_seconds=300,
    )
    db_session.add(segment)
    await db_session.flush()
    candidate = Candidate(
        segment_id=segment.id,
        start_second=10.0,
        end_second=40.0,
        duration_seconds=30.0,
        score=90.0,
        excitement_score=88.0,
        clarity_score=91.0,
        hook_summary="A moment worth clipping",
        why_highlight="It lands a clean point.",
        evidence_quote="Trust has to be earned.",
        status=CandidateStatus.DETECTED.value,
    )
    db_session.add(candidate)
    await db_session.commit()
    source_path.unlink()

    monkeypatch.setattr("workers.render_worker.AsyncSessionLocal", mock_session_factory)

    clip = await render_worker.render_candidate_to_clip(candidate.id)

    assert clip is None
    await db_session.refresh(candidate)
    await db_session.refresh(segment)
    assert candidate.status == CandidateStatus.REJECTED.value
    assert segment.status == SegmentStatus.FAILED.value
    assert "swept" in (candidate.render_error or "")
    assert candidate.render_failed_at is not None
    assert candidate.render_attempts == 1

    failures = (
        await db_session.execute(
            select(RenderFailure).where(RenderFailure.candidate_id == candidate.id)
        )
    ).scalars().all()
    assert len(failures) == 1
    assert failures[0].streamer_id == streamer.id
    assert failures[0].attempt == 1
    assert "swept" in failures[0].error_message

    # The same event must show under failed renders, not also as a failed capture.
    queue = await get_failure_queue(db_session)
    assert any(row["segment_id"] == segment.id for row in queue["failed_renders"])
    assert not any(row["segment_id"] == segment.id for row in queue["failed_captures"])
