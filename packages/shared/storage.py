"""
Storage Manager for Cloudflare R2 and Scratch Disk.
Tracks the 10 GiB included tier and 8 GiB warning threshold, generates presigned
URLs, and maintains 24h retention. R2 uploads are never blocked by the tier;
usage above the included 10 GiB is billed by Cloudflare.
"""
import os
import shutil
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, Iterable
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from packages.shared.config import settings


class QuotaExceededError(Exception):
    """Legacy exception retained for compatibility; R2 uploads are no longer blocked."""
    pass


class StorageManager:
    def __init__(self):
        self.r2_bucket = settings.R2_BUCKET
        self.soft_limit = settings.R2_SOFT_LIMIT_BYTES
        self.hard_limit = settings.R2_HARD_LIMIT_BYTES
        self.scratch_dir = Path(settings.SCRATCH_DIR)
        self.scratch_limit = settings.SCRATCH_LIMIT_BYTES
        self.media_ttl_hours = settings.MEDIA_TTL_HOURS
        self.raw_ttl_hours = settings.RAW_SEGMENT_TTL_HOURS
        # Dashboard endpoints poll storage usage often. Listing every object in
        # R2 takes over a second (and can stall for much longer on a network
        # hiccup), so UI reads reuse a recent listing. Quota checks bypass the
        # cache and still see the true current total.
        self.r2_usage_cache_seconds = 30.0
        self._r2_cache: Optional[Tuple[float, int, int]] = None
        self._r2_cache_lock = threading.Lock()
        self._r2_fetch_lock = threading.Lock()
        # Headroom kept free on the scratch volume for rendering temp files,
        # Postgres, Docker layers and logs. Captures pause once free space drops
        # to this reserve (and the disk-pressure alert warns at the same point).
        self.scratch_reserve_bytes = int(settings.DISK_ALERT_FREE_GB * (1024 ** 3))

        # Mock R2 directory if credentials not set
        self.mock_mode = not bool(settings.R2_ACCESS_KEY_ID and settings.R2_SECRET_ACCESS_KEY and settings.R2_ENDPOINT_URL)
        self.mock_r2_dir = Path(settings.SCRATCH_DIR) / "mock_r2"
        if self.mock_mode:
            self.mock_r2_dir.mkdir(parents=True, exist_ok=True)
            self._s3_client = None
        else:
            self._s3_client = boto3.client(
                "s3",
                endpoint_url=settings.R2_ENDPOINT_URL,
                aws_access_key_id=settings.R2_ACCESS_KEY_ID,
                aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
                # Keep a stalled R2 request from holding a worker or dashboard
                # request open for the botocore default 60 seconds.
                config=Config(
                    signature_version="s3v4",
                    connect_timeout=5,
                    read_timeout=15,
                    retries={"max_attempts": 2, "mode": "standard"},
                ),
                region_name="auto"
            )

    def get_scratch_usage(self) -> Tuple[int, int]:
        """
        Returns (used_bytes, usable_limit_bytes) for the scratch volume.

        ``used_bytes`` is how much the scratch directory currently holds.
        ``usable_limit_bytes`` is how much scratch data we may accumulate before
        new captures are paused: the lower of the configured soft cap and the
        room actually left on the volume (real free space minus the safety
        reserve). Because ``used + free`` is conserved, a guard like
        ``used >= limit`` therefore trips when *free space* drops to the reserve
        rather than when the volume's total size is reached. Always counting the
        total disk size (as before) let the guard sit above the free space and
        only fire once the disk was already full.
        """
        total_size = 0
        if self.scratch_dir.exists():
            for p in self.scratch_dir.rglob("*"):
                if p.is_file():
                    try:
                        total_size += p.stat().st_size
                    except OSError:
                        pass
        try:
            free = shutil.disk_usage(str(self.scratch_dir)).free
            room_left = max(free - self.scratch_reserve_bytes, 0)
            limit = min(self.scratch_limit, total_size + room_left)
        except Exception:
            limit = self.scratch_limit
        return total_size, limit

    def get_r2_usage(self, force_refresh: bool = False) -> Tuple[int, int]:
        """Returns (estimated_used_bytes, object_count).

        Real R2 listings are cached for 30 seconds unless ``force_refresh`` is
        set (quota checks use that). If a refresh fails, the last successful
        listing is returned instead of reporting an empty bucket, which would
        otherwise make the quota guard think there is room for new uploads.
        """
        if self.mock_mode:
            total_size = 0
            count = 0
            if self.mock_r2_dir.exists():
                for p in self.mock_r2_dir.rglob("*"):
                    if p.is_file():
                        try:
                            total_size += p.stat().st_size
                            count += 1
                        except OSError:
                            pass
            return total_size, count

        if not force_refresh:
            with self._r2_cache_lock:
                cached = self._r2_cache
            if cached and (time.monotonic() - cached[0]) < self.r2_usage_cache_seconds:
                return cached[1], cached[2]

        # Single-flight: concurrent dashboard requests wait for one listing
        # rather than each starting their own list on R2.
        with self._r2_fetch_lock:
            if not force_refresh:
                with self._r2_cache_lock:
                    cached = self._r2_cache
                if cached and (time.monotonic() - cached[0]) < self.r2_usage_cache_seconds:
                    return cached[1], cached[2]
            try:
                paginator = self._s3_client.get_paginator("list_objects_v2")
                total_size = 0
                count = 0
                for page in paginator.paginate(Bucket=self.r2_bucket):
                    if "Contents" in page:
                        for obj in page["Contents"]:
                            total_size += obj["Size"]
                            count += 1
                with self._r2_cache_lock:
                    self._r2_cache = (time.monotonic(), total_size, count)
                return total_size, count
            except Exception:
                with self._r2_cache_lock:
                    cached = self._r2_cache
                if cached:
                    return cached[1], cached[2]
                return 0, 0

    def check_r2_quota(self, incoming_bytes: int = 0) -> Dict[str, Any]:
        """Checks if R2 quota permits new uploads."""
        current_used, count = self.get_r2_usage(force_refresh=True)
        projected = current_used + incoming_bytes

        soft_exceeded = projected >= self.soft_limit
        hard_exceeded = projected >= self.hard_limit

        return {
            "current_used_bytes": current_used,
            "projected_bytes": projected,
            "soft_limit_bytes": self.soft_limit,
            "hard_limit_bytes": self.hard_limit,
            "soft_limit_exceeded": soft_exceeded,
            "hard_limit_exceeded": hard_exceeded,
            "object_count": count
        }

    def check_scratch_quota(self, incoming_bytes: int = 0) -> bool:
        """Returns True if scratch disk has sufficient room."""
        current_used, limit = self.get_scratch_usage()
        return (current_used + incoming_bytes) < limit

    def _invalidate_r2_cache(self) -> None:
        with self._r2_cache_lock:
            self._r2_cache = None

    def upload_to_r2(self, local_path: str, r2_key: str, content_type: str = "video/mp4") -> str:
        """
        Upload a file to R2. The 10 GiB threshold is advisory only: uploads
        continue above it and Cloudflare bills the overage. Returns the key.
        """
        file_path = Path(local_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Local file not found: {local_path}")

        if self.mock_mode:
            dest = self.mock_r2_dir / r2_key
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file_path, dest)
            self._invalidate_r2_cache()
            return r2_key

        try:
            self._s3_client.upload_file(
                Filename=str(file_path),
                Bucket=self.r2_bucket,
                Key=r2_key,
                ExtraArgs={"ContentType": content_type}
            )
            self._invalidate_r2_cache()
            return r2_key
        except ClientError as e:
            raise RuntimeError(f"Failed to upload to Cloudflare R2: {e}")

    def upload_bytes_to_r2(
        self, data: bytes, r2_key: str, content_type: str = "application/octet-stream"
    ) -> str:
        """Upload raw bytes directly (used for small payment-proof screenshots)."""
        if self.mock_mode:
            dest = self.mock_r2_dir / r2_key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            self._invalidate_r2_cache()
            return r2_key

        try:
            self._s3_client.put_object(
                Bucket=self.r2_bucket,
                Key=r2_key,
                Body=data,
                ContentType=content_type,
            )
            self._invalidate_r2_cache()
            return r2_key
        except ClientError as e:
            raise RuntimeError(f"Failed to upload to Cloudflare R2: {e}")

    def get_r2_object_bytes(self, r2_key: str) -> bytes:
        """Read one small object back from R2."""
        if self.mock_mode:
            source = self.mock_r2_dir / r2_key
            if not source.exists():
                raise FileNotFoundError(f"R2 object not found: {r2_key}")
            return source.read_bytes()

        try:
            resp = self._s3_client.get_object(Bucket=self.r2_bucket, Key=r2_key)
            return resp["Body"].read()
        except ClientError as e:
            raise RuntimeError(f"Failed to read from Cloudflare R2: {e}")

    def download_from_r2(self, r2_key: str, local_path: str) -> str:
        """Download an R2 object back to a local path (for ZIPs and re-renders)."""
        if self.mock_mode:
            source = self.mock_r2_dir / r2_key
            if not source.exists():
                raise FileNotFoundError(f"R2 object not found: {r2_key}")
            Path(local_path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, local_path)
            return local_path

        try:
            self._s3_client.download_file(self.r2_bucket, r2_key, local_path)
            return local_path
        except ClientError as e:
            raise RuntimeError(f"Failed to download from Cloudflare R2: {e}")

    def generate_presigned_url(self, r2_key: str, expires_in_seconds: int = 3600) -> str:
        """
        Generates a secure, time-limited presigned URL for previewing clips.
        """
        if self.mock_mode:
            # Return API stream/static preview URL in mock mode
            return f"{settings.PUBLIC_BASE_URL}/api/clips/mock-media/{r2_key}"

        try:
            url = self._s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.r2_bucket, "Key": r2_key},
                ExpiresIn=expires_in_seconds
            )
            return url
        except ClientError as e:
            raise RuntimeError(f"Failed to generate presigned URL: {e}")

    def delete_from_r2(self, r2_key: str) -> bool:
        """Delete one object from R2. S3 deletes are idempotent (missing = success)."""
        if not r2_key:
            return True
        if self.mock_mode:
            dest = self.mock_r2_dir / r2_key
            try:
                if dest.exists():
                    dest.unlink()
                self._invalidate_r2_cache()
                return True
            except OSError:
                return False

        try:
            self._s3_client.delete_object(Bucket=self.r2_bucket, Key=r2_key)
            self._invalidate_r2_cache()
            return True
        except ClientError:
            return False

    def list_r2_objects(self) -> list[Dict[str, Any]]:
        """List every object in the R2 bucket with key, size, and LastModified."""
        objects: list[Dict[str, Any]] = []
        if self.mock_mode:
            if self.mock_r2_dir.exists():
                for p in self.mock_r2_dir.rglob("*"):
                    if not p.is_file():
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    objects.append({
                        "key": p.relative_to(self.mock_r2_dir).as_posix(),
                        "size": st.st_size,
                        "last_modified": datetime.fromtimestamp(st.st_mtime, timezone.utc),
                    })
            return objects

        if self._s3_client is None:
            return objects
        try:
            paginator = self._s3_client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.r2_bucket):
                for obj in page.get("Contents", []):
                    last_modified = obj.get("LastModified")
                    if isinstance(last_modified, datetime) and last_modified.tzinfo is None:
                        last_modified = last_modified.replace(tzinfo=timezone.utc)
                    objects.append({
                        "key": obj.get("Key"),
                        "size": int(obj.get("Size") or 0),
                        "last_modified": last_modified,
                    })
        except Exception:
            return []
        return objects

    def delete_many_from_r2(self, keys: Iterable[str]) -> tuple[set[str], set[str]]:
        """
        Batch-delete R2 keys. Returns (deleted_keys, failed_keys). Missing keys
        count as deleted, matching S3/R2 idempotent delete semantics.
        """
        unique_keys = list(dict.fromkeys(k for k in keys if k))
        deleted: set[str] = set()
        failed: set[str] = set()
        if not unique_keys:
            return deleted, failed

        if self.mock_mode:
            for key in unique_keys:
                dest = self.mock_r2_dir / key
                try:
                    if dest.exists():
                        dest.unlink()
                    deleted.add(key)
                except OSError:
                    failed.add(key)
            self._invalidate_r2_cache()
            return deleted, failed

        if self._s3_client is None:
            failed.update(unique_keys)
            return deleted, failed

        for start in range(0, len(unique_keys), 1000):
            chunk = unique_keys[start:start + 1000]
            try:
                response = self._s3_client.delete_objects(
                    Bucket=self.r2_bucket,
                    Delete={
                        "Objects": [{"Key": key} for key in chunk],
                        "Quiet": True,
                    },
                )
                errors = {
                    err.get("Key")
                    for err in (response.get("Errors") or [])
                    if isinstance(err, dict) and err.get("Key")
                }
                failed.update(errors)
                deleted.update(key for key in chunk if key not in errors)
            except ClientError:
                failed.update(chunk)
        if deleted:
            self._invalidate_r2_cache()
        return deleted, failed

    def cleanup_expired_scratch_files(
        self,
        ttl_hours: Optional[int] = None,
        exclude_paths: Optional[Iterable[Path]] = None,
    ) -> int:
        """
        Deletes local scratch files older than TTL (MEDIA_TTL_HOURS default).

        ``exclude_paths`` are subtrees left untouched, e.g. rendered clips under
        scratch/clips which follow the longer 24h clip-expiry policy instead of
        the shorter raw-segment TTL. Returns the number of deleted files.
        """
        ttl = ttl_hours if ttl_hours is not None else self.media_ttl_hours
        cutoff_time = datetime.now(timezone.utc) - timedelta(hours=ttl)
        deleted_count = 0

        if not self.scratch_dir.exists():
            return 0

        excluded = [str(self.mock_r2_dir)] + [str(p) for p in (exclude_paths or [])]

        for p in self.scratch_dir.rglob("*"):
            if not p.is_file() or any(str(p).startswith(e) for e in excluded):
                continue
            try:
                mtime = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
                if mtime < cutoff_time:
                    p.unlink()
                    deleted_count += 1
            except OSError:
                pass

        return deleted_count

    def cleanup_clip_media(self, clip) -> Dict[str, bool]:
        """
        Deletes a clip's video and thumbnail files from local scratch disk
        and from Cloudflare R2 when posted or rejected.
        """
        results = {"local_video": False, "local_thumbnail": False, "r2_video": False, "r2_thumbnail": False}

        # Local portrait video
        if getattr(clip, "portrait_video_path", None):
            try:
                p = Path(clip.portrait_video_path)
                if p.exists() and p.is_file():
                    p.unlink()
                    results["local_video"] = True
            except Exception:
                pass

        # Local thumbnail
        if getattr(clip, "thumbnail_path", None):
            try:
                p = Path(clip.thumbnail_path)
                if p.exists() and p.is_file():
                    p.unlink()
                    results["local_thumbnail"] = True
            except Exception:
                pass

        # Cloudflare R2 video
        if getattr(clip, "r2_key", None):
            results["r2_video"] = self.delete_from_r2(clip.r2_key)

        # Cloudflare R2 thumbnail
        if getattr(clip, "r2_thumbnail_key", None):
            results["r2_thumbnail"] = self.delete_from_r2(clip.r2_thumbnail_key)

        return results


storage_manager = StorageManager()
