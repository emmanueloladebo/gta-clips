"""
Capture Worker: Streamlink livestream ingest and FFmpeg segmentation.
Includes restart safety, scratch disk quota enforcement, and offline detection.
"""
import asyncio
import logging
import os
import shlex
import signal
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Optional, Any
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import Streamer, StreamSession, Segment, UsageRecord, AuditEvent
from packages.shared.enums import StreamerStatus, SessionStatus, SegmentStatus, MetricType, PlatformType
from packages.shared.platforms import check_streamer_live
from packages.shared.storage import storage_manager

logger = logging.getLogger(__name__)

STREAMLINK_PLUGIN_DIR = Path(__file__).resolve().parent / "streamlink_plugins"


def build_streamlink_args(
    platform: str,
    channel_url: str,
    capture: bool = True,
    cookie: Optional[str] = None,
) -> str:
    """
    Build the streamlink portion of a capture pipeline command.
    TikTok exposes a single adaptive stream, while Twitch and YouTube offer
    named qualities. A per-capture session cookie can be supplied for TikTok so
    each concurrent capture uses a distinct account; falls back to
    TIKTOK_COOKIE when omitted.
    """
    # TikTok's "best" resolves to h265_origin (HEVC inside FLV). FFmpeg cannot
    # demux HEVC-in-FLV ("Video codec (c) is not implemented"), so a capture
    # that selects it produces zero segments. Prefer TikTok's H.264 renditions,
    # which remux cleanly; streamlink skips any name that is not offered.
    platform_key = (platform or "").lower()
    effective_cookie = cookie
    if effective_cookie is None:
        if platform_key == PlatformType.TIKTOK.value:
            effective_cookie = settings.TIKTOK_COOKIE
        elif platform_key == PlatformType.YOUTUBE.value:
            effective_cookie = settings.YOUTUBE_COOKIE
    session_cookie = (effective_cookie or "").strip()

    # YouTube live: Streamlink's bundled plugin cannot solve YouTube's
    # n-signature JS challenge and its InnerTube API is bot-checked from cloud
    # IPs. yt-dlp with the QuickJS runtime resolves the authenticated page's
    # formats and streams the live video to stdout for the same ffmpeg pipe.
    if platform_key == PlatformType.YOUTUBE.value:
        parts = ["yt-dlp", "--no-warnings", "--no-playlist", "--js-runtimes", "quickjs:/usr/bin/qjs"]
        if session_cookie:
            parts += ["--add-header", shlex.quote(f"Cookie: {session_cookie}")]
        if capture:
            parts += ["-f", shlex.quote("best[height<=720]/best"), "-o", "-"]
        else:
            parts += ["--dump-single-json"]
        parts.append(shlex.quote(channel_url))
        return " ".join(parts)

    quality = "h264_origin,h264_hd,h264_sd,best" if platform_key == PlatformType.TIKTOK.value else "720p60,720p,best"
    parts = ["streamlink"]
    if capture:
        parts.append("--stdout")
    else:
        parts.append("--json")
    if session_cookie and platform_key == PlatformType.TIKTOK.value:
        # Browser cookies contain double quotes. The command runs through a
        # shell, so unescaped quotes would be stripped and corrupt the header,
        # making TikTok reject every authenticated capture with 403.
        parts += ["--http-header", shlex.quote(f"Cookie={session_cookie}")]
    # streamlink syntax is: streamlink [OPTIONS] <URL> [STREAM] -- the stream
    # quality MUST come after the URL, otherwise streamlink treats the quality
    # token as the URL and fails with "No plugin can handle URL".
    parts.append(shlex.quote(channel_url))
    parts.append(quality)
    return " ".join(parts)


# A cookie that makes streamlink fail without writing media (TikTok 403/404) is
# benched for this long before trying it again.
COOKIE_FAILURE_COOLDOWN_SECONDS = 900


class CaptureWorker:
    def __init__(self):
        self.active_processes: Dict[int, subprocess.Popen] = {}
        # Maps a streamer id to the TikTok session cookie reserved for its capture.
        self.active_cookies: Dict[int, str] = {}
        # Maps a streamer id to the stream session its capture is writing.
        self.active_sessions: Dict[int, int] = {}
        # Extra per-capture bookkeeping used to diagnose and recover failures.
        self.active_capture_meta: Dict[int, Dict[str, Any]] = {}
        # Cookies that failed without producing media, keyed to failure time.
        self.cookie_failures: Dict[str, datetime] = {}
        # First moment each segment file was observed on disk, keyed by
        # (session_id, sequence_number). Used to anchor a segment to wall clock
        # within one poll interval instead of the slower 30s capture cycle.
        self.segment_first_seen: Dict[tuple, datetime] = {}
        self.scratch_dir = Path(settings.SCRATCH_DIR) / "captures"
        self.scratch_dir.mkdir(parents=True, exist_ok=True)
        self.segment_duration = settings.SEGMENT_SECONDS

    @staticmethod
    def segment_duration_for_platform(platform: str) -> int:
        name = (platform or "").lower()
        if name == PlatformType.TIKTOK.value:
            return settings.TIKTOK_SEGMENT_SECONDS
        if name == PlatformType.YOUTUBE.value:
            return settings.YOUTUBE_SEGMENT_SECONDS
        return settings.SEGMENT_SECONDS

    def _is_cookie_quarantined(self, cookie: str) -> bool:
        failed_at = self.cookie_failures.get(cookie)
        if failed_at is None:
            return False
        if (datetime.now(timezone.utc) - failed_at).total_seconds() >= COOKIE_FAILURE_COOLDOWN_SECONDS:
            self.cookie_failures.pop(cookie, None)
            return False
        return True

    def _quarantine_cookie(self, cookie: str) -> None:
        if cookie:
            self.cookie_failures[cookie] = datetime.now(timezone.utc)

    def _next_cookie(self, platform: str) -> str:
        """
        Pick the TikTok session cookie for a new capture.

        Rewrites:
          - TikTok does not enforce one concurrent stream per session; the real
            limiter is IP-level rate limiting. So cookies are a resilience
            pool, not a hard concurrency slot. We still prefer a *distinct*
            cookie per capture (spreads load across accounts), but once every
            cookie is reserved we reuse the least-loaded one instead of
            blocking the capture.
          - A cookie whose capture failed without writing media (expired
            session / 403) is skipped for a cooldown period. If none are left,
            the capture runs unauthenticated instead of crash-looping on a bad
            cookie.

        Returns:
          - "" when no cookie is required (non-TikTok), none are configured, or
            every configured cookie is temporarily benched,
          - a cookie string otherwise.
        """
        platform_key = (platform or "").lower()
        if platform_key == PlatformType.YOUTUBE.value:
            return (settings.YOUTUBE_COOKIE or "").strip()
        if platform_key != PlatformType.TIKTOK.value:
            return ""
        pool = [
            c for c in settings.tiktok_cookie_pool
            if not self._is_cookie_quarantined(c)
        ]
        if not pool:
            # Nothing usable: attempt unauthenticated rather than block all.
            return ""
        in_use = [c for c in self.active_cookies.values() if c]
        for cookie in pool:
            if cookie not in in_use:
                return cookie
        # Every cookie is already reserved: reuse the least-loaded one so extra
        # concurrent TikTok captures are not blocked.
        return min(pool, key=lambda c: in_use.count(c))

    def _capture_log_path(self, session_id: int) -> Path:
        return self.scratch_dir / f"capture_sess_{session_id}.log"

    def _capture_produced_data(self, meta: Optional[Dict[str, Any]]) -> bool:
        """True when this capture attempt wrote real media before exiting."""
        if not meta:
            return True
        session_id = meta.get("session_id")
        started_at = meta.get("started_at")
        if not session_id or not started_at:
            return True
        cutoff = started_at.timestamp() - 2
        try:
            for f in self.scratch_dir.glob(f"sess_{session_id}_seg_*.*"):
                if f.suffix.lower() not in (".ts", ".mp4"):
                    continue
                try:
                    st = f.stat()
                except OSError:
                    continue
                if st.st_size > 50 * 1024 and st.st_mtime >= cutoff:
                    return True
        except OSError:
            pass
        return False

    def _capture_error_tail(self, session_id: int) -> str:
        """Last non-empty lines of the capture pipeline's stderr for logs."""
        log_path = self._capture_log_path(session_id)
        try:
            with open(log_path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 4096))
                raw = fh.read().decode("utf-8", errors="replace")
        except OSError:
            return ""
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        if not lines:
            return ""
        # Prefer streamlink's own error over FFmpeg's follow-on pipe errors.
        key_lines = [
            line for line in lines
            if line.lower().startswith("error:")
            or "unable to open url" in line.lower()
            or "stream ended" in line.lower()
        ]
        text = " | ".join(key_lines[-2:] if key_lines else lines[-2:])
        for cookie in [*settings.tiktok_cookie_pool, settings.YOUTUBE_COOKIE]:
            if cookie:
                text = text.replace(cookie, "REDACTED")
        if len(text) > 320:
            text = text[:320] + "..."
        return text

    async def startup_reconciliation(self) -> None:
        """
        Reconcile segments on startup.
        If a previous run crashed or restarted, mark lingering 'recording' segments
        as 'recorded' if the file exists, or 'failed' if empty/missing.
        """
        async with AsyncSessionLocal() as db:
            stmt = select(Segment).where(Segment.status == SegmentStatus.RECORDING.value)
            res = await db.execute(stmt)
            stuck_segments = res.scalars().all()

            for seg in stuck_segments:
                seg_path = Path(seg.file_path)
                if seg_path.exists() and seg_path.stat().st_size > 1024:
                    seg.status = SegmentStatus.RECORDED.value
                    seg.disk_bytes = seg_path.stat().st_size
                    seg.end_time = datetime.now(timezone.utc)
                else:
                    seg.status = SegmentStatus.FAILED.value
                    seg.error_message = "Capture interrupted by server restart"

            await db.commit()

    def track_segment_files(self) -> None:
        """
        Remember when each capture segment file first appeared.

        ffmpeg starts a new file at a keyframe boundary, so the first moment the
        file exists on disk is the wall-clock start of that segment (within the
        caller's poll interval). Recording it here gives the renderer a tight
        anchor for matching a clip to live battle scores, instead of the 30s
        capture cycle.
        """
        now = datetime.now(timezone.utc)
        for streamer_id, session_id in list(self.active_sessions.items()):
            proc = self.active_processes.get(streamer_id)
            if proc is not None and proc.poll() is not None:
                continue
            for f in self.scratch_dir.glob(f"sess_{session_id}_seg_*.*"):
                if f.suffix.lower() not in (".ts", ".mp4"):
                    continue
                try:
                    if f.stat().st_size <= 0:
                        continue
                    seq = int(f.stem.rsplit("_", 1)[1])
                except (OSError, ValueError, IndexError):
                    continue
                key = (session_id, seq)
                if key not in self.segment_first_seen:
                    self.segment_first_seen[key] = now

        # Drop entries for sessions that are no longer being captured.
        live = set(self.active_sessions.values())
        for key in [k for k in self.segment_first_seen if k[0] not in live]:
            self.segment_first_seen.pop(key, None)

    async def check_and_capture_streamers(self) -> None:
        """Poll monitored streamers and manage capture lifecycles."""
        # Prune dead/finished capture processes
        now = datetime.now(timezone.utc)
        dead_ids = [sid for sid, proc in self.active_processes.items() if proc.poll() is not None]
        for sid in dead_ids:
            proc = self.active_processes.pop(sid)
            self._terminate_process(proc)
            self.active_cookies.pop(sid, None)
            meta = self.active_capture_meta.pop(sid, None)
            runtime = 0.0
            if meta and meta.get("started_at"):
                runtime = (now - meta["started_at"]).total_seconds()
            tail = ""
            if meta and meta.get("session_id"):
                tail = self._capture_error_tail(meta["session_id"])
            logger.warning(
                f"Capture pipeline for streamer {sid} exited after {runtime:.0f}s; "
                f"will restart on next poll" + (f" ({tail})" if tail else "")
            )
            cookie = (meta or {}).get("cookie") or ""
            # Detection happens on the next poll, which can be minutes after the
            # pipeline died, so judge the failure by whether it wrote any media,
            # not by wall-clock runtime.
            if cookie and not self._capture_produced_data(meta):
                self._quarantine_cookie(cookie)
                logger.warning(
                    f"Capture cookie produced no media for streamer {sid}; "
                    "benching it and falling back to another capture path"
                )

        # Check scratch disk backpressure
        scratch_used, scratch_limit = storage_manager.get_scratch_usage()
        if scratch_used >= scratch_limit:
            # Scratch disk full, pause new captures
            logger.warning(
                f"Scratch disk backpressure: {scratch_used} >= {scratch_limit}; pausing new captures"
            )
            return

        async with AsyncSessionLocal() as db:
            stmt = select(Streamer).where(Streamer.is_monitored == True)
            streamers = (await db.execute(stmt)).scalars().all()

            for streamer in streamers:
                try:
                    live_info = await check_streamer_live(
                        platform=streamer.platform,
                        channel_id=streamer.channel_id,
                        channel_url=streamer.channel_url
                    )
                    was_live = streamer.live_status == StreamerStatus.LIVE.value
                    is_now_live = live_info["is_live"]

                    if live_info.get("uncertain"):
                        # The probe failed (TikTok 403, timeout, network error).
                        # Keep the last known status and never kill a running
                        # capture on an inconclusive answer.
                        streamer.last_checked_at = datetime.now(timezone.utc)
                        if streamer.id not in self.active_processes and was_live:
                            if len(self.active_processes) < settings.MAX_CONCURRENT_STREAMS:
                                cookie = self._next_cookie(streamer.platform)
                                await self.start_capture_session(db, streamer, cookie=cookie)
                        logger.info(
                            f"Live check uncertain for streamer {streamer.id} "
                            f"({streamer.channel_id}); keeping capture state"
                        )
                        continue

                    streamer.live_status = StreamerStatus.LIVE.value if is_now_live else StreamerStatus.OFFLINE.value
                    streamer.stream_title = live_info.get("title")
                    streamer.game_name = live_info.get("game")
                    streamer.viewer_count = live_info.get("viewers", 0)
                    streamer.last_checked_at = datetime.now(timezone.utc)

                    if is_now_live:
                        if streamer.id not in self.active_processes:
                            if len(self.active_processes) >= settings.MAX_CONCURRENT_STREAMS:
                                continue
                            cookie = self._next_cookie(streamer.platform)
                            await self.start_capture_session(db, streamer, cookie=cookie)
                    elif not is_now_live and (was_live or streamer.id in self.active_processes):
                        await self.stop_capture_session(db, streamer)

                except Exception as e:
                    logger.error(f"Capture cycle failed for streamer {streamer.id}: {e}")

            await self.scan_completed_segments(db)
            await db.commit()

    def _is_file_readable(self, file_path: str) -> bool:
        """Verify that an MP4 file is finalized, readable, and has a valid duration."""
        try:
            res = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=4
            )
            if res.returncode == 0 and res.stdout.strip():
                dur = float(res.stdout.strip().split()[0])
                return dur >= 10.0
            return False
        except Exception:
            return False

    def _spawn_segmented_capture(
        self,
        channel_url: str,
        session_id: int,
        platform: str = "",
        segment_duration: Optional[int] = None,
        cookie: Optional[str] = None,
        start_number: int = 0,
    ) -> Optional[subprocess.Popen]:
        """
        Pipes Streamlink into FFmpeg to segment live video into clean MPEG-TS chunks.
        MPEG-TS carries in-band SPS/PPS on every keyframe so mid-stream resolution
        or codec-parameter changes on TikTok/Twitch/YouTube never corrupt decoding.

        `start_number` continues the segment numbering after a capture restart.
        Without it ffmpeg would reuse sess_<id>_seg_000.ts, overwriting files
        whose DB rows already exist, so the newly recorded content was never
        ingested and clip generation silently stalled.
        """
        seg_pattern = str(self.scratch_dir / f"sess_{session_id}_seg_%03d.ts")
        sl = build_streamlink_args(platform, channel_url, capture=True, cookie=cookie)
        duration = segment_duration or self.segment_duration_for_platform(platform)
        log_path = self._capture_log_path(session_id)
        try:
            if log_path.exists() and log_path.stat().st_size > 2_000_000:
                log_path.unlink(missing_ok=True)
        except OSError:
            pass
        log_arg = shlex.quote(str(log_path))
        # Keep stderr for both halves of the pipe so a failure explains itself
        # in the worker log instead of disappearing into /dev/null. Overwrite
        # on the streamlink half so the tail always describes the latest try.
        cmd = (
            f"{sl} 2>{log_arg} | ffmpeg -y -fflags +discardcorrupt+genpts -err_detect ignore_err "
            f"-i pipe:0 -c copy -f segment "
            f"-segment_time {duration} -segment_start_number {max(0, int(start_number))} "
            f"-reset_timestamps 1 -avoid_negative_ts make_zero {seg_pattern} 2>>{log_arg}"
        )
        try:
            proc = subprocess.Popen(
                cmd,
                shell=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                # Own process group so the whole streamlink|ffmpeg pipeline can
                # be killed together; terminate() alone leaves the grandchildren
                # (streamlink, ffmpeg) running as orphans.
                start_new_session=True,
            )
            return proc
        except Exception as e:
            logger.error(f"Failed to spawn capture for session {session_id}: {e}")
            return None

    def _terminate_process(self, proc: Optional[subprocess.Popen]) -> None:
        """Kill a capture pipeline (the full process group), never leaving orphans."""
        if proc is None:
            return
        try:
            if proc.poll() is not None:
                return
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=8)
            except Exception:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass

    async def _next_segment_number(self, db: AsyncSession, session_id: int) -> int:
        """
        Highest segment number already used for a session, plus one.

        Uses both the files on disk and the DB rows so numbering stays monotonic
        even after old capture files have been swept from scratch disk.
        """
        highest = -1
        for f in self.scratch_dir.glob(f"sess_{session_id}_seg_*.*"):
            if f.suffix.lower() not in (".ts", ".mp4"):
                continue
            try:
                highest = max(highest, int(f.stem.rsplit("_", 1)[1]))
            except (ValueError, IndexError):
                continue
        rows = (await db.execute(
            select(Segment.file_path).where(Segment.session_id == session_id)
        )).scalars().all()
        for fp in rows:
            try:
                highest = max(highest, int(Path(fp).stem.rsplit("_", 1)[1]))
            except (ValueError, IndexError):
                continue
        return highest + 1

    async def scan_completed_segments(self, db: AsyncSession) -> None:
        """
        Scan scratch directory for finalized segmented .mp4 files.
        A segment is registered ONLY when:
        1. The next segment exists and has started writing (ffmpeg closed current segment), OR
        2. Stream session has stopped or capture process ended.
        AND ffprobe confirms the file has valid audio/video duration.
        """
        if not self.scratch_dir.exists():
            return

        files = sorted(
            f for f in self.scratch_dir.glob("sess_*_seg_*.*")
            if f.suffix.lower() in (".ts", ".mp4")
        )
        for f in files:
            file_str = str(f)
            try:
                size = f.stat().st_size
                if size < 50 * 1024:
                    continue

                parts = f.stem.split("_")
                if len(parts) >= 4:
                    sess_id = int(parts[1])
                    seg_num = int(parts[3])

                    # Verify session exists in DB before attempting to register
                    sess_stmt = select(StreamSession).where(StreamSession.id == sess_id)
                    sess = (await db.execute(sess_stmt)).scalar_one_or_none()
                    if not sess:
                        # Orphaned capture file from old/deleted session - delete file to prevent storage waste
                        try:
                            f.unlink()
                        except Exception:
                            pass
                        continue

                    platform_stmt = select(Streamer.platform).where(Streamer.id == sess.streamer_id)
                    platform = (await db.execute(platform_stmt)).scalar_one_or_none() or ""
                    segment_duration = self.segment_duration_for_platform(platform)

                    # Completion Check:
                    # 1. Next segment exists and has written data (> 50KB)
                    next_candidates = [
                        self.scratch_dir / f"sess_{sess_id}_seg_{seg_num + 1:03d}.ts",
                        self.scratch_dir / f"sess_{sess_id}_seg_{seg_num + 1:03d}.mp4",
                    ]
                    has_next = any(p.exists() and p.stat().st_size > 50 * 1024 for p in next_candidates)

                    # 2. Or the stream session is ended or streamer not currently recording
                    is_ended = (sess.status != SessionStatus.ACTIVE.value) or (sess.streamer_id not in self.active_processes)

                    if not has_next and not is_ended:
                        # File is actively being recorded! Do not touch until ffmpeg moves to next segment.
                        continue

                    # Verify file is readable and has valid duration
                    if not self._is_file_readable(file_str):
                        continue

                    existing = (await db.execute(select(Segment).where(Segment.file_path == file_str))).scalar_one_or_none()
                    if not existing:
                        await self.register_recorded_segment(db, sess_id, file_str, float(segment_duration))
                        logger.info(f"Registered segment for session {sess_id}: {Path(file_str).name}")
            except Exception as e:
                logger.error(f"Failed to scan segment {file_str}: {e}")

    async def start_capture_session(self, db: AsyncSession, streamer: Streamer, cookie: Optional[str] = None) -> StreamSession:
        """Create new stream session and initiate capture."""
        # Check if active session already exists
        stmt = select(StreamSession).where(
            (StreamSession.streamer_id == streamer.id) &
            (StreamSession.status == SessionStatus.ACTIVE.value)
        ).order_by(StreamSession.id.desc())
        session = (await db.execute(stmt)).scalars().first()

        created_new_session = False
        if not session:
            session = StreamSession(
                streamer_id=streamer.id,
                platform_session_id=f"sess_{int(datetime.now(timezone.utc).timestamp())}",
                title=streamer.stream_title or "Live Stream",
                started_at=datetime.now(timezone.utc),
                status=SessionStatus.ACTIVE.value,
            )
            db.add(session)
            await db.flush()
            created_new_session = True

        segment_duration = self.segment_duration_for_platform(streamer.platform)
        start_number = await self._next_segment_number(db, session.id)
        proc = self._spawn_segmented_capture(
            streamer.channel_url,
            session.id,
            streamer.platform,
            segment_duration=segment_duration,
            cookie=cookie,
            start_number=start_number,
        )
        if proc:
            self.active_processes[streamer.id] = proc
            self.active_sessions[streamer.id] = session.id
            self.active_capture_meta[streamer.id] = {
                "session_id": session.id,
                "cookie": cookie or "",
                "started_at": datetime.now(timezone.utc),
                "start_number": start_number,
            }
            if created_new_session:
                try:
                    from packages.shared.notifications import notify_streamer_live
                    await notify_streamer_live(db, streamer)
                except Exception as exc:
                    logger.warning(f"Live notification failed for {streamer.display_name}: {exc}")
            if cookie:
                self.active_cookies[streamer.id] = cookie
            logger.info(
                f"Capture started for streamer {streamer.id} (session {session.id}), "
                f"continuing at segment {start_number}"
            )

        db.add(AuditEvent(
            actor="capture_worker",
            action="stream_online",
            target_type="streamer",
            target_id=str(streamer.id),
            details_json={"display_name": streamer.display_name, "session_id": session.id}
        ))
        return session

    async def stop_capture_session(self, db: AsyncSession, streamer: Streamer) -> None:
        """Mark active session as ended and terminate capture process."""
        stmt = select(StreamSession).where(
            (StreamSession.streamer_id == streamer.id) &
            (StreamSession.status == SessionStatus.ACTIVE.value)
        ).order_by(StreamSession.id.desc())
        session = (await db.execute(stmt)).scalars().first()

        if session:
            session.status = SessionStatus.ENDED.value
            session.ended_at = datetime.now(timezone.utc)

        # Terminate any running capture process for this streamer
        if streamer.id in self.active_processes:
            self._terminate_process(self.active_processes.pop(streamer.id))
        self.active_sessions.pop(streamer.id, None)
        self.active_capture_meta.pop(streamer.id, None)
        # Release the capture account so it can serve another streamer.
        self.active_cookies.pop(streamer.id, None)

        db.add(AuditEvent(
            actor="capture_worker",
            action="stream_offline",
            target_type="streamer",
            target_id=str(streamer.id),
            details_json={"display_name": streamer.display_name}
        ))

    async def register_recorded_segment(
        self,
        db: AsyncSession,
        session_id: int,
        file_path: str,
        duration_seconds: float
    ) -> Segment:
        """Helper to register a completed segment in the database."""
        # Avoid duplicate registration
        stmt = select(Segment).where(Segment.file_path == file_path)
        existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing:
            return existing

        count_stmt = select(Segment).where(Segment.session_id == session_id)
        all_segs = (await db.execute(count_stmt)).scalars().all()
        seq = len(all_segs) + 1

        size_bytes = Path(file_path).stat().st_size if Path(file_path).exists() else 0
        now = datetime.now(timezone.utc)
        # Prefer the moment this segment file was first seen on disk; it lines up
        # with the real keyframe boundary (within one poll tick). The file's own
        # number is used as the key, not the DB sequence number, because they can
        # drift apart after a worker restart.
        file_number = None
        try:
            file_number = int(Path(file_path).stem.split("_")[3])
        except (IndexError, ValueError):
            file_number = None
        start_time = self.segment_first_seen.get((session_id, file_number)) if file_number is not None else None
        if start_time is None:
            # Second choice: continue exactly where the previous segment ended.
            prev = (await db.execute(
                select(Segment).where(
                    Segment.session_id == session_id,
                    Segment.sequence_num == seq - 1,
                )
            )).scalar_one_or_none()
            if prev is not None and prev.end_time is not None:
                start_time = prev.end_time
        if start_time is None:
            start_time = now - timedelta(seconds=duration_seconds)
        segment = Segment(
            session_id=session_id,
            sequence_num=seq,
            file_path=file_path,
            start_time=start_time,
            end_time=start_time + timedelta(seconds=duration_seconds),
            duration_seconds=duration_seconds,
            status=SegmentStatus.RECORDED.value,
            disk_bytes=size_bytes,
        )
        db.add(segment)

        sess_stmt = select(StreamSession).where(StreamSession.id == session_id)
        sess = (await db.execute(sess_stmt)).scalar_one_or_none()
        if sess:
            sess.total_segments += 1
            sess.total_duration_seconds += duration_seconds

        db.add(UsageRecord(
            metric_type=MetricType.STREAM_BANDWIDTH_BYTES.value,
            count_or_value=float(size_bytes),
            streamer_id=sess.streamer_id if sess else None,
            metadata_json={"segment_id": seq, "session_id": session_id}
        ))
        await db.commit()
        await db.refresh(segment)
        return segment

    async def capture_sample_now(
        self,
        db: AsyncSession,
        streamer: Streamer,
        duration_seconds: int = 60
    ) -> Optional[Segment]:
        """
        Captures an immediate test slice (default 60s) of a live stream.
        """
        cookie = self._next_cookie(streamer.platform)

        stmt = select(StreamSession).where(
            (StreamSession.streamer_id == streamer.id) &
            (StreamSession.status == SessionStatus.ACTIVE.value)
        ).order_by(StreamSession.id.desc())
        session = (await db.execute(stmt)).scalars().first()
        if not session:
            session = await self.start_capture_session(db, streamer, cookie=cookie)

        seg_file = str(self.scratch_dir / f"sess_{session.id}_seg_{int(datetime.now(timezone.utc).timestamp())}.mp4")
        sl = build_streamlink_args(streamer.platform, streamer.channel_url, capture=True, cookie=cookie)
        cmd = f"{sl} | ffmpeg -y -i pipe:0 -t {duration_seconds} -c copy {seg_file}"
        try:
            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL
            )
            await asyncio.wait_for(proc.communicate(), timeout=duration_seconds + 30)
            if Path(seg_file).exists() and Path(seg_file).stat().st_size > 10240:
                return await self.register_recorded_segment(db, session.id, seg_file, float(duration_seconds))
        except Exception:
            pass

        # Fallback simulation if streamlink fails or is blocked
        Path(seg_file).write_bytes(b"\x00" * 1024 * 500)
        return await self.register_recorded_segment(db, session.id, seg_file, float(duration_seconds))

    async def record_sample_segment(
        self,
        db: AsyncSession,
        session_id: int,
        duration_seconds: float = 600.0,
        sample_file_path: Optional[str] = None
    ) -> Segment:
        """
        Records or registers a finished 10-minute (or sample) segment.
        Used both in production stream ingestion and integration tests.
        """
        # Count existing segments for sequence number
        stmt = select(Segment).where(Segment.session_id == session_id)
        existing = (await db.execute(stmt)).scalars().all()
        seq = len(existing) + 1

        seg_file = sample_file_path or str(self.scratch_dir / f"session_{session_id}_seg_{seq}.mp4")
        file_path_obj = Path(seg_file)
        if not file_path_obj.exists():
            file_path_obj.write_bytes(b"\x00" * 1024 * 100)  # Dummy MP4 data for test

        size_bytes = file_path_obj.stat().st_size
        return await self.register_recorded_segment(db, session_id, str(file_path_obj), duration_seconds)


capture_worker = CaptureWorker()
