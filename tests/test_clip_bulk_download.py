"""Bulk clip download: one ZIP, stored files, access-scoped."""
import io
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from apps.api.auth import create_access_token, get_password_hash
from packages.shared.models import Clip, Streamer, User, UserStreamerAccess


async def _noop_record_event(*args, **kwargs):
    return None


def _make_clip(streamer_id: int, title: str, path=None) -> Clip:
    now = datetime.now(timezone.utc)
    return Clip(
        streamer_id=streamer_id,
        title=title,
        portrait_video_path=str(path) if path else None,
        duration_seconds=20,
        file_size_bytes=len(path.read_bytes()) if path else 0,
        resolution="1080x1920",
        aspect_ratio="9:16",
        expires_at=now + timedelta(hours=24),
        created_at=now,
    )


@pytest.mark.asyncio
async def test_bulk_download_returns_one_zip_with_original_bytes(
    client,
    db_session,
    auth_headers,
    temp_scratch,
    monkeypatch,
):
    monkeypatch.setattr("apps.api.routes.clips.record_event", _noop_record_event)

    streamer = Streamer(
        platform="tiktok",
        channel_id="bulk-zip-test",
        channel_url="https://www.tiktok.com/@bulk-zip-test",
        display_name="Bulk Zip Test",
    )
    db_session.add(streamer)
    await db_session.flush()

    first_bytes = b"\x00\x00\x00\x18ftypmp42" + b"a" * 2048
    second_bytes = b"\x00\x00\x00\x18ftypmp42" + b"b" * 4096
    first_file = temp_scratch / "first.mp4"
    second_file = temp_scratch / "second.mp4"
    first_file.write_bytes(first_bytes)
    second_file.write_bytes(second_bytes)

    clips = [
        _make_clip(streamer.id, "First Big Moment", first_file),
        _make_clip(streamer.id, "Second Big Moment", second_file),
    ]
    db_session.add_all(clips)
    await db_session.commit()
    ids = [clip.id for clip in clips]

    response = await client.get(
        f"/api/clips/bulk/download?ids={ids[0]},{ids[1]}",
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "attachment" in response.headers["content-disposition"]

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert len(names) == 2
        assert all(name.endswith(".mp4") for name in names)
        assert all(name.startswith("bulk_zip_test_") for name in names)
        stored = {info.filename: info for info in archive.infolist()}
        assert all(info.compress_type == zipfile.ZIP_STORED for info in stored.values())
        contents = {archive.read(name) for name in names}
    assert contents == {first_bytes, second_bytes}


@pytest.mark.asyncio
async def test_bulk_download_rejects_bad_selection(client, auth_headers):
    empty = await client.get("/api/clips/bulk/download?ids=", headers=auth_headers)
    assert empty.status_code == 400

    bad = await client.get("/api/clips/bulk/download?ids=1,abc", headers=auth_headers)
    assert bad.status_code == 400

    too_many = ",".join(str(i) for i in range(1, 42))
    capped = await client.get(f"/api/clips/bulk/download?ids={too_many}", headers=auth_headers)
    assert capped.status_code == 400


@pytest.mark.asyncio
async def test_bulk_download_skips_a_clip_without_media(
    client,
    db_session,
    auth_headers,
    temp_scratch,
    monkeypatch,
):
    monkeypatch.setattr("apps.api.routes.clips.record_event", _noop_record_event)

    streamer = Streamer(
        platform="tiktok",
        channel_id="bulk-partial-test",
        channel_url="https://www.tiktok.com/@bulk-partial-test",
        display_name="Partial Test",
    )
    db_session.add(streamer)
    await db_session.flush()

    media = temp_scratch / "present.mp4"
    media.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"c" * 1024)

    present = _make_clip(streamer.id, "Present Clip", media)
    gone = _make_clip(streamer.id, "Gone Clip", None)
    db_session.add_all([present, gone])
    await db_session.commit()

    response = await client.get(
        f"/api/clips/bulk/download?ids={present.id},{gone.id}",
        headers=auth_headers,
    )

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert len(archive.namelist()) == 1


@pytest.mark.asyncio
async def test_bulk_download_404_when_no_clip_has_media(
    client,
    db_session,
    auth_headers,
    temp_scratch,
    monkeypatch,
):
    monkeypatch.setattr("apps.api.routes.clips.record_event", _noop_record_event)

    streamer = Streamer(
        platform="tiktok",
        channel_id="bulk-empty-test",
        channel_url="https://www.tiktok.com/@bulk-empty-test",
        display_name="Empty Test",
    )
    db_session.add(streamer)
    await db_session.flush()

    clip = _make_clip(streamer.id, "No File", None)
    db_session.add(clip)
    await db_session.commit()

    response = await client.get(f"/api/clips/bulk/download?ids={clip.id}", headers=auth_headers)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_bulk_download_blocks_unassigned_clipper(
    client,
    db_session,
    temp_scratch,
    monkeypatch,
):
    monkeypatch.setattr("apps.api.routes.clips.record_event", _noop_record_event)

    allowed_streamer = Streamer(
        platform="tiktok",
        channel_id="bulk-allowed",
        channel_url="https://www.tiktok.com/@bulk-allowed",
        display_name="Allowed",
    )
    blocked_streamer = Streamer(
        platform="tiktok",
        channel_id="bulk-blocked",
        channel_url="https://www.tiktok.com/@bulk-blocked",
        display_name="Blocked",
    )
    clipper = User(
        username="bulk_clipper",
        email="bulk_clipper@example.com",
        hashed_password=get_password_hash("secret123"),
        is_active=True,
        is_admin=False,
    )
    db_session.add_all([allowed_streamer, blocked_streamer, clipper])
    await db_session.flush()
    db_session.add(UserStreamerAccess(user_id=clipper.id, streamer_id=allowed_streamer.id))

    blocked_file = temp_scratch / "blocked.mp4"
    blocked_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"d" * 1024)
    blocked_clip = _make_clip(blocked_streamer.id, "Not Yours", blocked_file)
    db_session.add(blocked_clip)
    await db_session.commit()

    token = create_access_token({"sub": clipper.username})
    response = await client.get(
        f"/api/clips/bulk/download?ids={blocked_clip.id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403
