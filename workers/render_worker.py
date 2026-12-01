"""
Render Worker: FFmpeg clip renderer for talking / IRL / desktop livestreams.

Produces a 1080x1920 (9:16) MP4 with a headline badge on top and normalized audio.
The layout is chosen per streamer via `Streamer.clip_layout` (default) and can be
overridden per clip at review time:

  - SQUARE: the whole stream frame is fitted as a square in the middle of the
    canvas over a blurred background fill, so every co-host stays visible
    (TikTok / desktop group streams).
  - FOLLOW_SPEAKER: a non-close-up portrait crop that follows the on-screen
    speaker as they move (IRL streams).
  - FULLSCREEN_FILL: the frame is scaled to completely fill 9:16, cropping edges.
  - LETTERBOX_BLUR: the entire frame is shown uncropped over a blurred backdrop.
  - PUNCH_IN: a sharp, static center portrait crop (no tracking).
  - SPLIT_SCREEN: two stacked panels — a wide frame over a zoom-crop.
  - AUTO_SPEAKER: hard-cuts between speakers for two-person IRL scenes.

Hashtags and "Post N:" prefixes are intentionally not added; the operator adds
their own tags at publish time.
"""
import os
import re
import asyncio
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional
from sqlalchemy import select

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import Candidate, Segment, StreamSession, Streamer, Clip, UsageRecord
from packages.shared.enums import CandidateStatus, ApprovalStatus, MetricType, ClipLayout
from workers.facecam_detector import facecam_detector


OUTPUT_W = 1080
OUTPUT_H = 1920
# Vertical band at the top of the canvas reserved for the headline badge.
HEADLINE_BAND_H = 380
HEADLINE_PLATE_ALPHA = 0.35


def format_headline_card_text(headline: str, max_chars_per_line: int = 26) -> str:
    """Format headline text into 1-3 balanced lines above the video."""
    words = headline.strip().split()
    if not words:
        return ""
    if "\n" in headline:
        return headline.strip()

    lines = []
    curr = []
    curr_len = 0
    for w in words:
        if curr_len + len(w) + (1 if curr else 0) <= max_chars_per_line:
            curr.append(w)
            curr_len += len(w) + (1 if len(curr) > 1 else 0)
        else:
            if curr:
                lines.append(" ".join(curr))
            curr = [w]
            curr_len = len(w)
    if curr:
        lines.append(" ".join(curr))
    return "\n".join(lines[:3])


class FFmpegRenderWorker:
    def __init__(self):
        self.output_dir = Path(settings.SCRATCH_DIR) / "clips"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.watermark_text = settings.WATERMARK_TEXT

    def _headline_badge_y(self, badge_h: int) -> int:
        """Vertically center the badge inside the reserved top headline band."""
        return max(24, (HEADLINE_BAND_H - badge_h) // 2)

    def _headline_tail(self, composed: str, badge_y: int) -> str:
        """Paint the headline plate over the top band and overlay the badge."""
        return (
            f"[{composed}]drawbox=x=0:y=0:w={OUTPUT_W}:h={HEADLINE_BAND_H}:"
            f"color=black@{HEADLINE_PLATE_ALPHA}:t=fill[plated];"
            f"[plated][1:v]overlay=x=0:y={badge_y}[final_v]"
        )

    def _square_filter(self, badge_y: int) -> str:
        """
        Full stream frame fitted as a square over a blurred background fill,
        with the headline badge on top.
        """
        return (
            f"[0:v]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{OUTPUT_H},gblur=sigma=30,setsar=1[bg];"
            f"[0:v]scale={OUTPUT_W}:{OUTPUT_W}:force_original_aspect_ratio=decrease,setsar=1[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[composed];"
            + self._headline_tail("composed", badge_y)
        )

    def _follow_speaker_filter(self, crop_filter: Optional[str], badge_y: int) -> str:
        """
        Portrait 9:16 crop that follows the on-screen speaker, with the headline
        badge on top. Keeps full source height so it is never a tight close-up.
        """
        if crop_filter:
            chain = f"[0:v]{crop_filter},setsar=1,scale={OUTPUT_W}:{OUTPUT_H}[composed];"
        else:
            chain = f"[0:v]setsar=1,scale={OUTPUT_W}:{OUTPUT_H}[composed];"
        return chain + self._headline_tail("composed", badge_y)

    def _fullscreen_fill_filter(self, badge_y: int) -> str:
        """Zoom-crop: scale the frame to completely fill 9:16, cropping the edges."""
        chain = (
            f"[0:v]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{OUTPUT_H},setsar=1[composed];"
        )
        return chain + self._headline_tail("composed", badge_y)

    def _letterbox_blur_filter(self, badge_y: int) -> str:
        """Show the entire frame uncropped, centered over a blurred zoomed backdrop."""
        chain = (
            f"[0:v]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{OUTPUT_H},gblur=sigma=30,setsar=1[bg];"
            f"[0:v]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=decrease,setsar=1[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[composed];"
        )
        return chain + self._headline_tail("composed", badge_y)

    def _punch_in_filter(self, badge_y: int) -> str:
        """Sharp, static center portrait crop (no tracking)."""
        chain = (
            "[0:v]crop=w='min(iw,ih*9/16)':h='min(ih,iw*16/9)':"
            "x='(iw-ow)/2':y='(ih-oh)/2',"
            f"scale={OUTPUT_W}:{OUTPUT_H},setsar=1[composed];"
        )
        return chain + self._headline_tail("composed", badge_y)

    def _split_screen_filter(self, badge_y: int) -> str:
        """Two stacked panels: the wide frame on top, a zoom-crop of it below."""
        panel_h = OUTPUT_H // 2
        chain = (
            f"[0:v]scale={OUTPUT_W}:{panel_h}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{panel_h},gblur=sigma=25,setsar=1[topbg];"
            f"[0:v]scale={OUTPUT_W}:{panel_h}:force_original_aspect_ratio=decrease,setsar=1[topfg];"
            "[topbg][topfg]overlay=(W-w)/2:(H-h)/2[top];"
            f"[0:v]scale={OUTPUT_W}:{panel_h}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{panel_h},setsar=1[bottom];"
            "[top][bottom]vstack=inputs=2[composed];"
        )
        return chain + self._headline_tail("composed", badge_y)

    def _run_ffmpeg(
        self,
        input_file: str,
        start_sec: float,
        duration_sec: float,
        output_file: str,
        filter_str: str,
        badge_file: Path,
        timeout: int = 300,
    ) -> bool:
        """Execute an FFmpeg render to a 1080x1920 H.264/AAC MP4 with normalized audio."""
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(start_sec),
            "-t", str(duration_sec),
            "-i", input_file,
            "-i", str(badge_file),
            "-filter_complex", filter_str,
            "-map", "[final_v]",
            "-map", "0:a?",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-b:v", settings.RENDER_BITRATE,
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "48000",
            output_file
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
            return res.returncode == 0 and Path(output_file).exists() and Path(output_file).stat().st_size > 50000
        except Exception:
            return False

    def render_clip(
        self,
        input_file: str,
        start_sec: float,
        duration_sec: float,
        output_file: str,
        headline_text: str,
        layout: str = ClipLayout.SQUARE.value,
    ) -> bool:
        """Render a clip using the requested layout (square or follow-speaker)."""
        from packages.shared.badge_generator import generate_headline_badge_png

        temp_dir = self.output_dir / "tmp_badges"
        temp_dir.mkdir(parents=True, exist_ok=True)
        unique_prefix = f"render_{int(datetime.now(timezone.utc).timestamp()*1000)}_{os.getpid()}"
        badge_file = temp_dir / f"{unique_prefix}_badge.png"

        badge_headline = headline_text.strip() or "HIGHLIGHT"
        ok, badge_h = generate_headline_badge_png(
            headline=badge_headline,
            output_png_path=str(badge_file),
            canvas_w=OUTPUT_W,
            font_size=52
        )
        badge_y = self._headline_badge_y(badge_h)

        try:
            layout_key = (layout or "").lower()
            if layout_key == ClipLayout.FOLLOW_SPEAKER.value:
                crop_filter, reason = facecam_detector.build_follow_speaker_crop(
                    video_path=input_file,
                    start_sec=start_sec,
                    duration_sec=duration_sec,
                )
                filter_str = self._follow_speaker_filter(crop_filter, badge_y)
            elif layout_key == ClipLayout.AUTO_SPEAKER.value:
                crop_filter, reason = facecam_detector.build_auto_speaker_crop(
                    video_path=input_file,
                    start_sec=start_sec,
                    duration_sec=duration_sec,
                )
                # Hard-cut tracking when it applies, otherwise fall back to a square frame.
                filter_str = self._follow_speaker_filter(crop_filter, badge_y) if crop_filter else self._square_filter(badge_y)
            elif layout_key == ClipLayout.FULLSCREEN_FILL.value:
                filter_str = self._fullscreen_fill_filter(badge_y)
            elif layout_key == ClipLayout.LETTERBOX_BLUR.value:
                filter_str = self._letterbox_blur_filter(badge_y)
            elif layout_key == ClipLayout.PUNCH_IN.value:
                filter_str = self._punch_in_filter(badge_y)
            elif layout_key == ClipLayout.SPLIT_SCREEN.value:
                filter_str = self._split_screen_filter(badge_y)
            else:
                filter_str = self._square_filter(badge_y)

            return self._run_ffmpeg(
                input_file=input_file,
                start_sec=start_sec,
                duration_sec=duration_sec,
                output_file=output_file,
                filter_str=filter_str,
                badge_file=badge_file,
            )
        finally:
            if badge_file.exists():
                try:
                    badge_file.unlink()
                except Exception:
                    pass

    def generate_thumbnail(self, video_file: str, output_thumb: str, at_second: float = 1.0) -> bool:
        """Extract a 1080x1920 thumbnail JPEG."""
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(at_second),
            "-i", video_file,
            "-vframes", "1",
            "-q:v", "2",
            output_thumb
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if res.returncode == 0 and Path(output_thumb).exists() and Path(output_thumb).stat().st_size > 1000:
                return True
        except Exception:
            pass
        return False

    async def render_candidate_to_clip(self, candidate_id: int) -> Optional[Clip]:
        """Convert a candidate highlight into a 9:16 clip using the streamer's layout."""
        async with AsyncSessionLocal() as db:
            # Avoid duplicate clips for the same candidate.
            existing_clip = (await db.execute(select(Clip).where(Clip.candidate_id == candidate_id))).scalar_one_or_none()
            if existing_clip:
                return existing_clip

            candidate = (await db.execute(select(Candidate).where(Candidate.id == candidate_id))).scalar_one_or_none()
            if not candidate:
                return None

            segment = (await db.execute(select(Segment).where(Segment.id == candidate.segment_id))).scalar_one_or_none()
            if not segment:
                return None

            session = (await db.execute(select(StreamSession).where(StreamSession.id == segment.session_id))).scalar_one_or_none()
            if not session:
                return None

            streamer = (await db.execute(select(Streamer).where(Streamer.id == session.streamer_id))).scalar_one_or_none()
            clean_name = (streamer.display_name if streamer else "Streamer").strip() or "Streamer"
            clean_upper = clean_name.upper()

            layout = (streamer.clip_layout if streamer and streamer.clip_layout else ClipLayout.SQUARE.value)

            clip_filename = f"clip_cand_{candidate.id}_{int(datetime.now(timezone.utc).timestamp())}.mp4"
            thumb_filename = f"thumb_cand_{candidate.id}_{int(datetime.now(timezone.utc).timestamp())}.jpg"
            clip_path = str(self.output_dir / clip_filename)
            thumb_path = str(self.output_dir / thumb_filename)

            start_sec = max(0.0, candidate.start_second)
            duration_sec = candidate.duration_seconds
            if duration_sec < 30.0 and segment.duration_seconds >= 30.0:
                duration_sec = 35.0
            if start_sec + duration_sec > segment.duration_seconds:
                duration_sec = max(10.0, segment.duration_seconds - start_sec)

            meta = candidate.safety_flags if isinstance(candidate.safety_flags, dict) else {}
            headline = (meta.get("headline") or candidate.hook_summary or "").strip().upper()
            caption = (meta.get("caption") or candidate.why_highlight or "").strip()

            headline = re.sub(r'\bSTREAMER\b', clean_upper, headline, flags=re.IGNORECASE)
            headline = re.sub(r'\bstreamer\b', clean_name, headline, flags=re.IGNORECASE)
            caption = re.sub(r'\bSTREAMER\b', clean_upper, caption, flags=re.IGNORECASE)
            caption = re.sub(r'\bstreamer\b', clean_name, caption, flags=re.IGNORECASE)

            rendered = self.render_clip(
                input_file=segment.file_path,
                start_sec=start_sec,
                duration_sec=duration_sec,
                output_file=clip_path,
                headline_text=headline,
                layout=layout,
            )

            if not rendered or not Path(clip_path).exists() or Path(clip_path).stat().st_size < 50000:
                return None

            self.generate_thumbnail(
                video_file=clip_path,
                output_thumb=thumb_path,
                at_second=min(2.0, duration_sec / 2)
            )

            file_size = Path(clip_path).stat().st_size if Path(clip_path).exists() else 0
            now = datetime.now(timezone.utc)
            expires_at = now + timedelta(hours=settings.MEDIA_TTL_HOURS)

            clip = Clip(
                candidate_id=candidate.id,
                streamer_id=session.streamer_id,
                title=headline,
                description=caption,
                tags=None,
                portrait_video_path=clip_path,
                thumbnail_path=thumb_path,
                duration_seconds=duration_sec,
                file_size_bytes=file_size,
                resolution="1080x1920",
                aspect_ratio="9:16",
                clip_layout=layout,
                approval_status=ApprovalStatus.PENDING_REVIEW.value,
                auto_post_eligible=False,
                created_at=now,
                expires_at=expires_at,
            )
            db.add(clip)
            candidate.status = CandidateStatus.RENDERED.value

            db.add(UsageRecord(
                metric_type=MetricType.RENDER_SECONDS.value,
                count_or_value=duration_sec * 1.5,
                streamer_id=session.streamer_id,
                metadata_json={"clip_title": clip.title, "layout": layout}
            ))

            await db.commit()
            await db.refresh(clip)

            # NOTE: the raw capture is intentionally kept on scratch disk here so
            # clips can be re-rendered into a different layout from their source.
            # The 24h retention sweep (cleanup_worker) purges it after the clip
            # itself expires.
            return clip

    async def re_render_clip(self, clip_id: int, new_headline: str, new_layout: Optional[str] = None) -> Optional[Clip]:
        """
        Re-render an existing clip with an updated headline and/or layout.

        Layout changes are framed from the raw source capture when it is still on
        scratch disk (full quality); otherwise they are re-framed from the
        already-rendered clip. When the layout is unchanged only the headline is
        re-burned, which is the fastest path.
        """
        async with AsyncSessionLocal() as db:
            clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
            if not clip:
                return None

            candidate = None
            if clip.candidate_id:
                candidate = (await db.execute(select(Candidate).where(Candidate.id == clip.candidate_id))).scalar_one_or_none()

            segment = None
            if candidate and candidate.segment_id:
                segment = (await db.execute(select(Segment).where(Segment.id == candidate.segment_id))).scalar_one_or_none()

            streamer = (await db.execute(select(Streamer).where(Streamer.id == clip.streamer_id))).scalar_one_or_none()

            valid_layouts = {l.value for l in ClipLayout}
            current_layout = (clip.clip_layout if clip.clip_layout else (streamer.clip_layout if streamer and streamer.clip_layout else ClipLayout.SQUARE.value))
            requested_layout = (new_layout or "").lower() or None
            if requested_layout and requested_layout not in valid_layouts:
                requested_layout = None
            layout = requested_layout or current_layout
            layout_changed = bool(requested_layout) and requested_layout != (current_layout or "").lower()

            raw_seg_exists = bool(segment and Path(segment.file_path).exists())
            old_clip_exists = bool(clip.portrait_video_path and Path(clip.portrait_video_path).exists())

            ts = int(datetime.now(timezone.utc).timestamp())
            if not raw_seg_exists and not old_clip_exists and clip.r2_key:
                # Pull the rendered clip back from R2 to re-burn the headline.
                from packages.shared.storage import storage_manager
                temp_down = self.output_dir / f"r2_dl_{clip_id}_{ts}.mp4"
                try:
                    storage_manager.s3.download_file(storage_manager.bucket, clip.r2_key, str(temp_down))
                    if temp_down.exists() and temp_down.stat().st_size > 50000:
                        clip.portrait_video_path = str(temp_down)
                        old_clip_exists = True
                except Exception:
                    pass

            if not raw_seg_exists and not old_clip_exists:
                return None

            cand_id_tag = candidate.id if candidate else clip_id
            new_clip_path = str(self.output_dir / f"clip_cand_{cand_id_tag}_{ts}.mp4")
            new_thumb_path = str(self.output_dir / f"thumb_cand_{cand_id_tag}_{ts}.jpg")

            rendered = False
            duration_sec = clip.duration_seconds

            if raw_seg_exists and candidate:
                start_sec = max(0.0, candidate.start_second - 3.0)
                duration_sec = candidate.duration_seconds + (candidate.start_second - start_sec)
                rendered = self.render_clip(
                    input_file=segment.file_path,
                    start_sec=start_sec,
                    duration_sec=duration_sec,
                    output_file=new_clip_path,
                    headline_text=new_headline,
                    layout=layout,
                )
            elif old_clip_exists and layout_changed:
                # No raw source available: re-frame straight from the rendered clip.
                rendered = self.render_clip(
                    input_file=clip.portrait_video_path,
                    start_sec=0.0,
                    duration_sec=clip.duration_seconds,
                    output_file=new_clip_path,
                    headline_text=new_headline,
                    layout=layout,
                )
            elif old_clip_exists:
                # Layout unchanged: fast re-burn of the headline band only.
                rendered = self._reburn_headline(clip.portrait_video_path, new_clip_path, new_headline)

            if not rendered or not Path(new_clip_path).exists() or Path(new_clip_path).stat().st_size < 50000:
                return None

            self.generate_thumbnail(
                video_file=new_clip_path,
                output_thumb=new_thumb_path,
                at_second=min(2.0, duration_sec / 2)
            )

            for old_path in (clip.portrait_video_path, clip.thumbnail_path):
                if old_path and Path(old_path).exists():
                    try:
                        Path(old_path).unlink()
                    except Exception:
                        pass

            clip.title = new_headline
            clip.portrait_video_path = new_clip_path
            clip.thumbnail_path = new_thumb_path
            clip.file_size_bytes = Path(new_clip_path).stat().st_size
            clip.clip_layout = layout
            await db.commit()

            from workers.storage_worker import storage_worker
            try:
                asyncio.create_task(storage_worker.upload_clip_to_r2(clip.id))
            except Exception:
                pass
            await db.refresh(clip)
            return clip

    def _reburn_headline(self, source_clip: str, output_file: str, headline_text: str) -> bool:
        """Overlay a fresh headline badge over a rendered clip in place of the old one."""
        from packages.shared.badge_generator import generate_headline_badge_png

        temp_dir = self.output_dir / "tmp_badges"
        temp_dir.mkdir(parents=True, exist_ok=True)
        ts = int(datetime.now(timezone.utc).timestamp())
        badge_file = temp_dir / f"re_badge_{ts}_{os.getpid()}.png"

        ok, badge_h = generate_headline_badge_png(
            headline=headline_text.strip() or "HIGHLIGHT",
            output_png_path=str(badge_file),
            canvas_w=OUTPUT_W,
            font_size=52
        )
        badge_y = self._headline_badge_y(badge_h)

        cmd = [
            "ffmpeg", "-y",
            "-i", source_clip,
            "-i", str(badge_file),
            "-filter_complex",
            f"[0:v]drawbox=x=0:y=0:w={OUTPUT_W}:h={HEADLINE_BAND_H}:"
            f"color=black@{HEADLINE_PLATE_ALPHA}:t=fill[cleaned];"
            f"[cleaned][1:v]overlay=x=0:y={badge_y}[v]",
            "-map", "[v]",
            "-map", "0:a?",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "20",
            "-c:a", "copy",
            output_file
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
            return res.returncode == 0 and Path(output_file).exists() and Path(output_file).stat().st_size > 50000
        except Exception:
            return False
        finally:
            if badge_file.exists():
                try:
                    badge_file.unlink()
                except Exception:
                    pass


render_worker = FFmpegRenderWorker()
