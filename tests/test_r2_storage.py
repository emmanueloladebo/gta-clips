"""
Acceptance Test 7: Cloudflare R2 Storage thresholds and Presigned URLs.
Verifies soft 8 GiB / 10 GiB threshold reporting while uploads continue above
the included tier (Cloudflare bills the overage).
"""
import pytest
from packages.shared.storage import StorageManager


def test_r2_upload_and_presigned_url(tmp_path):
    mgr = StorageManager()
    mgr.mock_mode = True
    mgr.mock_r2_dir = tmp_path / "mock_r2"
    mgr.mock_r2_dir.mkdir(parents=True, exist_ok=True)

    dummy_clip = tmp_path / "clip_1.mp4"
    dummy_clip.write_bytes(b"\x00" * 1024 * 100)  # 100 KB

    key = mgr.upload_to_r2(str(dummy_clip), "clips/clip_1.mp4")
    assert key == "clips/clip_1.mp4"
    assert (mgr.mock_r2_dir / "clips" / "clip_1.mp4").exists()

    url = mgr.generate_presigned_url(key)
    assert "mock-media/clips/clip_1.mp4" in url


def test_r2_download_roundtrip(tmp_path):
    mgr = StorageManager()
    mgr.mock_mode = True
    mgr.mock_r2_dir = tmp_path / "mock_r2"
    mgr.mock_r2_dir.mkdir(parents=True, exist_ok=True)

    source = tmp_path / "source.mp4"
    source.write_bytes(b"rendered-clip-bytes")
    mgr.upload_to_r2(str(source), "clips/source.mp4")

    target = tmp_path / "fetched.mp4"
    mgr.download_from_r2("clips/source.mp4", str(target))
    assert target.read_bytes() == b"rendered-clip-bytes"

    with pytest.raises(FileNotFoundError):
        mgr.download_from_r2("clips/missing.mp4", str(tmp_path / "missing.mp4"))


def test_r2_quota_enforcement(tmp_path):
    mgr = StorageManager()
    mgr.mock_mode = True
    mgr.mock_r2_dir = tmp_path / "mock_r2"
    mgr.mock_r2_dir.mkdir(parents=True, exist_ok=True)

    # Set mock limits for test: soft 1 MB, hard 2 MB
    mgr.soft_limit = 1024 * 1024  # 1 MB
    mgr.hard_limit = 2 * 1024 * 1024  # 2 MB

    # 1. Upload 500 KB: within limits
    file_500kb = tmp_path / "file_500k.mp4"
    file_500kb.write_bytes(b"\x00" * (500 * 1024))
    mgr.upload_to_r2(str(file_500kb), "file1.mp4")

    quota = mgr.check_r2_quota()
    assert not quota["soft_limit_exceeded"]
    assert not quota["hard_limit_exceeded"]

    # 2. Upload another 700 KB: total 1.2 MB -> exceeds soft limit (1 MB)
    file_700kb = tmp_path / "file_700k.mp4"
    file_700kb.write_bytes(b"\x00" * (700 * 1024))
    mgr.upload_to_r2(str(file_700kb), "file2.mp4")

    quota = mgr.check_r2_quota()
    assert quota["soft_limit_exceeded"]
    assert not quota["hard_limit_exceeded"]

    # 3. Upload 1.5 MB: total 2.7 MB -> exceeds the 2 MB threshold, but uploads
    #    continue and Cloudflare bills the overage.
    file_1500kb = tmp_path / "file_1500k.mp4"
    file_1500kb.write_bytes(b"\x00" * (1500 * 1024))
    mgr.upload_to_r2(str(file_1500kb), "file3_above_tier.mp4")
    assert (mgr.mock_r2_dir / "file3_above_tier.mp4").exists()

    quota = mgr.check_r2_quota()
    assert quota["hard_limit_exceeded"]
    assert quota["current_used_bytes"] > mgr.hard_limit


def test_r2_batch_delete_and_list(tmp_path):
    mgr = StorageManager()
    mgr.mock_mode = True
    mgr.mock_r2_dir = tmp_path / "mock_r2"
    (mgr.mock_r2_dir / "clips").mkdir(parents=True)
    (mgr.mock_r2_dir / "clips" / "a.mp4").write_bytes(b"a")
    (mgr.mock_r2_dir / "clips" / "b.mp4").write_bytes(b"b")

    listed = mgr.list_r2_objects()
    assert {item["key"] for item in listed} == {"clips/a.mp4", "clips/b.mp4"}

    deleted, failed = mgr.delete_many_from_r2(["clips/a.mp4", "clips/missing.mp4"])
    assert deleted == {"clips/a.mp4", "clips/missing.mp4"}
    assert failed == set()
    assert not (mgr.mock_r2_dir / "clips" / "a.mp4").exists()
    assert (mgr.mock_r2_dir / "clips" / "b.mp4").exists()


class _FakePaginator:
    def __init__(self, owner):
        self.owner = owner

    def paginate(self, Bucket):
        self.owner.list_calls += 1
        if self.owner.fail_lists:
            raise RuntimeError("R2 unavailable")
        return [{"Contents": [{"Size": 1000}, {"Size": 2000}]}]


class _FakeS3Client:
    def __init__(self):
        self.list_calls = 0
        self.fail_lists = False

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return _FakePaginator(self)


def test_r2_usage_is_cached_and_falls_back_to_last_good_reading(monkeypatch):
    mgr = StorageManager()
    mgr.mock_mode = False
    fake = _FakeS3Client()
    monkeypatch.setattr(mgr, "_s3_client", fake)

    assert mgr.get_r2_usage() == (3000, 2)
    assert mgr.get_r2_usage() == (3000, 2)
    assert fake.list_calls == 1

    # Quota checks must see fresh data even inside the UI cache window.
    assert mgr.get_r2_usage(force_refresh=True) == (3000, 2)
    assert fake.list_calls == 2

    # A transient R2 error keeps the last known total instead of reporting 0,
    # which would wrongly let uploads pass the hard quota check.
    fake.fail_lists = True
    quota = mgr.check_r2_quota()
    assert quota["current_used_bytes"] == 3000
    assert quota["hard_limit_exceeded"] is False
