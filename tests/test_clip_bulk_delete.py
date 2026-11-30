from datetime import datetime, timedelta, timezone

import pytest

from packages.shared.models import Clip, Streamer


@pytest.mark.asyncio
async def test_bulk_delete_removes_clips_and_cleans_media(
    client,
    db_session,
    auth_headers,
    monkeypatch,
):
    streamer = Streamer(
        platform="tiktok",
        channel_id="bulk-delete-test",
        channel_url="https://www.tiktok.com/@bulk-delete-test",
        display_name="Bulk Delete Test",
    )
    db_session.add(streamer)
    await db_session.flush()

    clips = [
        Clip(
            streamer_id=streamer.id,
            title=f"Test clip {index}",
            portrait_video_path=f"/tmp/test-clip-{index}.mp4",
            duration_seconds=20,
            file_size_bytes=100,
            resolution="1080x1920",
            aspect_ratio="9:16",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        )
        for index in range(2)
    ]
    db_session.add_all(clips)
    await db_session.commit()
    clip_ids = [clip.id for clip in clips]
    cleaned = []

    def fake_cleanup(clip):
        cleaned.append(clip.id)
        return {"local_video": True, "r2_video": False}

    monkeypatch.setattr(
        "apps.api.routes.clips.storage_manager.cleanup_clip_media",
        fake_cleanup,
    )

    response = await client.request(
        "DELETE",
        "/api/clips/bulk",
        headers=auth_headers,
        json={"clip_ids": clip_ids},
    )

    assert response.status_code == 200
    assert response.json()["deleted_count"] == 2
    assert set(response.json()["deleted_ids"]) == set(clip_ids)
    assert response.json()["not_found_ids"] == []
    assert set(cleaned) == set(clip_ids)

    list_response = await client.get("/api/clips", headers=auth_headers)
    remaining_ids = {clip["id"] for clip in list_response.json()}
    assert remaining_ids.isdisjoint(clip_ids)
