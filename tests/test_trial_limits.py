"""Trial anti-spam limits: clip score band, locked media, Segments paid-only."""
from datetime import datetime, timedelta, timezone

import pytest

from apps.api.auth import create_access_token, get_password_hash
from packages.shared.config import settings
from packages.shared.models import (
    AccessGrant,
    Clip,
    Segment,
    Streamer,
    StreamSession,
    Transcript,
    User,
    UserStreamerAccess,
)


async def _noop_record_event(*args, **kwargs):
    return None


def _make_user(username: str, *, admin: bool = False) -> User:
    return User(
        username=username,
        email=f"{username}@example.com",
        hashed_password=get_password_hash("password123"),
        is_active=True,
        is_admin=admin,
    )


def _grant(user: User, access_type: str, hours: int | None = None) -> AccessGrant:
    now = datetime.now(timezone.utc)
    return AccessGrant(
        user_id=user.id,
        access_type=access_type,
        starts_at=now,
        expires_at=now + timedelta(hours=hours) if hours is not None else None,
        created_by="test",
    )


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token({'sub': user.username})}"}


def _clip(streamer_id: int, title: str, score, path, *, hours: int = 24) -> Clip:
    now = datetime.now(timezone.utc)
    data = path.read_bytes() if path else b""
    return Clip(
        streamer_id=streamer_id,
        title=title,
        score=score,
        portrait_video_path=str(path) if path else None,
        duration_seconds=20.0,
        file_size_bytes=len(data),
        approval_status="pending_review",
        created_at=now,
        expires_at=now + timedelta(hours=hours),
    )


async def _seed_clips(db_session, temp_scratch, suffix: str):
    s1 = Streamer(
        platform="tiktok",
        channel_id="trial-band-one",
        channel_url="https://www.tiktok.com/@trial-band-one",
        display_name="Trial Band One",
    )
    s2 = Streamer(
        platform="tiktok",
        channel_id="trial-band-two",
        channel_url="https://www.tiktok.com/@trial-band-two",
        display_name="Trial Band Two",
    )
    db_session.add_all([s1, s2])
    await db_session.flush()

    media = temp_scratch / "trial_clip.mp4"
    media.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 2048)
    thumb = temp_scratch / "trial_thumb.jpg"
    thumb.write_bytes(b"\xff\xd8\xff\xd9")

    clips = {
        "below": _clip(s1.id, "Below Band", 74.9, media),
        "min": _clip(s1.id, "Min Band", 75.0, media),
        "mid": _clip(s1.id, "Mid Band", 79.5, media),
        "max": _clip(s1.id, "Max Band", 87.9, media),
        "at_max": _clip(s1.id, "At Max", 88.0, media),
        "none": _clip(s1.id, "No Score", None, media),
        "expired": _clip(s1.id, "Expired Band", 80.0, media, hours=-1),
        "other": _clip(s2.id, "Other Streamer", 80.0, media),
    }
    for clip in clips.values():
        clip.thumbnail_path = str(thumb)
    db_session.add_all(clips.values())
    await db_session.flush()

    trial = _make_user(f"trial_band_{suffix}")
    paid = _make_user(f"paid_band_{suffix}")
    admin = _make_user(f"admin_band_{suffix}", admin=True)
    db_session.add_all([trial, paid, admin])
    await db_session.flush()
    db_session.add_all([
        _grant(trial, "trial", 24),
        _grant(paid, "standard"),
        UserStreamerAccess(user_id=trial.id, streamer_id=s1.id),
        UserStreamerAccess(user_id=paid.id, streamer_id=s1.id),
    ])
    await db_session.commit()
    return s1, s2, clips, media, trial, paid, admin


@pytest.mark.asyncio
async def test_trial_list_filters_score_band_and_reports_hidden_count(
    client, db_session, temp_scratch, monkeypatch,
):
    monkeypatch.setattr("apps.api.routes.clips.record_event", _noop_record_event)
    s1, s2, clips, _media, trial, paid, admin = await _seed_clips(
        db_session, temp_scratch, "list"
    )

    trial_res = await client.get("/api/clips", headers=_headers(trial))
    assert trial_res.status_code == 200, trial_res.text
    visible_ids = [c["id"] for c in trial_res.json()]
    assert set(visible_ids) == {
        clips["min"].id,
        clips["mid"].id,
        clips["max"].id,
    }
    # Hidden within the trial's allowed streamer: below band, at 88, no score.
    assert trial_res.headers["X-Trial-Locked-Clips"] == "3"

    filtered = await client.get(
        "/api/clips?approval_status=pending_review", headers=_headers(trial)
    )
    assert filtered.status_code == 200
    assert filtered.headers["X-Trial-Locked-Clips"] == "3"

    paid_res = await client.get("/api/clips", headers=_headers(paid))
    assert paid_res.status_code == 200
    assert {c["id"] for c in paid_res.json()} == {
        clips[key].id
        for key in ("below", "min", "mid", "max", "at_max", "none")
    }
    assert paid_res.headers["X-Trial-Locked-Clips"] == "0"

    admin_res = await client.get("/api/clips", headers=_headers(admin))
    assert admin_res.status_code == 200
    admin_ids = {c["id"] for c in admin_res.json()}
    assert {
        clips[key].id
        for key in ("below", "min", "mid", "max", "at_max", "none", "other")
    }.issubset(admin_ids)
    assert admin_res.headers["X-Trial-Locked-Clips"] == "0"


@pytest.mark.asyncio
async def test_trial_media_and_actions_blocked_outside_score_band(
    client, db_session, temp_scratch, monkeypatch,
):
    monkeypatch.setattr("apps.api.routes.clips.record_event", _noop_record_event)
    _s1, _s2, clips, _media, trial, _paid, _admin = await _seed_clips(
        db_session, temp_scratch, "media"
    )
    headers = _headers(trial)

    # Unlocked clip opens and downloads for the trial account.
    unlocked = clips["max"]
    assert (await client.get(f"/api/clips/{unlocked.id}", headers=headers)).status_code == 200
    assert (await client.get(f"/api/clips/{unlocked.id}/download", headers=headers)).status_code == 200
    assert (await client.get(f"/api/clips/{unlocked.id}/stream", headers=headers)).status_code == 200

    for key in ("below", "at_max", "none"):
        clip = clips[key]
        assert (await client.get(f"/api/clips/{clip.id}", headers=headers)).status_code == 403
        assert (await client.get(f"/api/clips/{clip.id}/download", headers=headers)).status_code == 403
        assert (await client.get(f"/api/clips/{clip.id}/stream", headers=headers)).status_code == 403
        assert (await client.get(f"/api/clips/{clip.id}/preview", headers=headers)).status_code == 403
        assert (await client.get(f"/api/clips/{clip.id}/thumbnail", headers=headers)).status_code == 403
        assert (
            await client.get(
                f"/api/clips/{clip.id}/layout-preview/follow_speaker/frame", headers=headers
            )
        ).status_code == 403
        assert (
            await client.get(
                f"/api/clips/{clip.id}/layout-preview/follow_speaker/clip", headers=headers
            )
        ).status_code == 403
        assert (await client.get(f"/api/clips/{clip.id}/posting-prompt", headers=headers)).status_code == 403
        assert (await client.post(f"/api/clips/{clip.id}/view", headers=headers)).status_code == 403
        assert (
            await client.patch(
                f"/api/clips/{clip.id}", headers=headers, json={"title": "Nope"}
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/clips/{clip.id}/review", headers=headers, json={"action": "approve"}
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/clips/{clip.id}/re-render",
                headers=headers,
                json={"headline": "Nope", "layout": "follow_speaker"},
            )
        ).status_code == 403

    locked = clips["at_max"]
    bulk_dl = await client.get(
        f"/api/clips/bulk/download?ids={unlocked.id},{locked.id}", headers=headers
    )
    assert bulk_dl.status_code == 403

    only_unlocked = await client.get(
        f"/api/clips/bulk/download?ids={unlocked.id}", headers=headers
    )
    assert only_unlocked.status_code == 200

    bulk_rerender = await client.post(
        "/api/clips/bulk-re-render",
        headers=headers,
        json={"clip_ids": [locked.id], "layout": "follow_speaker"},
    )
    assert bulk_rerender.status_code == 403


async def _seed_segment(db_session, temp_scratch, streamer: Streamer):
    session = StreamSession(streamer_id=streamer.id, status="active")
    db_session.add(session)
    await db_session.flush()

    media = temp_scratch / "trial_segment.ts"
    media.write_bytes(b"\x00" * (64 * 1024))
    seg = Segment(
        session_id=session.id,
        sequence_num=1,
        file_path=str(media),
        duration_seconds=120.0,
        status="recorded",
        disk_bytes=media.stat().st_size,
    )
    db_session.add(seg)
    await db_session.flush()
    db_session.add(Transcript(segment_id=seg.id, text="this is a test segment moment"))
    await db_session.commit()
    return seg


@pytest.mark.asyncio
async def test_trial_is_blocked_from_all_segment_routes(
    client, db_session, temp_scratch, monkeypatch,
):
    s1, _s2, _clips, _media, trial, paid, _admin = await _seed_clips(
        db_session, temp_scratch, "segments"
    )
    seg = await _seed_segment(db_session, temp_scratch, s1)

    # Pre-create the mp4 preview so a paid stream does not need ffmpeg.
    preview_dir = temp_scratch / "_segment_preview"
    preview_dir.mkdir(parents=True, exist_ok=True)
    mtime_tag = int((temp_scratch / "trial_segment.ts").stat().st_mtime)
    (preview_dir / f"seg_{seg.id}_{mtime_tag}.mp4").write_bytes(
        b"\x00\x00\x00\x18ftypmp42" + b"1" * 512
    )

    trial_headers = _headers(trial)
    trial_token = create_access_token({"sub": trial.username})

    search = await client.get("/api/segments/search", headers=trial_headers)
    assert search.status_code == 403
    assert "paid plans" in search.json()["detail"].lower()

    manual = await client.post(
        f"/api/segments/{seg.id}/manual-clip",
        headers=trial_headers,
        json={"start_sec": 10.0, "end_sec": 40.0},
    )
    assert manual.status_code == 403

    stream = await client.get(f"/api/segments/{seg.id}/stream", headers=trial_headers)
    assert stream.status_code == 403

    stream_token = await client.get(f"/api/segments/{seg.id}/stream?token={trial_token}")
    assert stream_token.status_code == 403

    download = await client.get(f"/api/segments/{seg.id}/download", headers=trial_headers)
    assert download.status_code == 403

    merged = await client.post(
        "/api/segments/download-merged",
        headers=trial_headers,
        json={"segment_ids": [seg.id]},
    )
    assert merged.status_code == 403

    # The same routes work for a paid account with access to that streamer.
    paid_headers = _headers(paid)
    paid_search = await client.get("/api/segments/search", headers=paid_headers)
    assert paid_search.status_code == 200
    assert [item["id"] for item in paid_search.json()] == [seg.id]
    paid_stream = await client.get(f"/api/segments/{seg.id}/stream", headers=paid_headers)
    assert paid_stream.status_code == 200
    paid_download = await client.get(f"/api/segments/{seg.id}/download", headers=paid_headers)
    assert paid_download.status_code == 200
