"""
Render Worker: FFmpeg clip renderer for talking / IRL / desktop livestreams.

Produces an MP4 with normalized audio. Vertical layouts render 1080x1920 (9:16);
Default Switch renders the live frame as it aired at 1920x1080 (16:9) with no
headline, badge or battle overlay.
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
  - TWITCH_DESKTOP: main gameplay at the bottom, the streamer's webcam face on
    top (desktop game streams).
  - SWITCH_DEFAULT: a straight 16:9 cut of the live frame — no crop, no
    reframing, no headline or battle overlays. The Twitch default.

Hashtags and "Post N:" prefixes are intentionally not added; the operator adds
their own tags at publish time.
"""
import os
import re
import shutil
import hashlib
import asyncio
import array
import zlib
import logging
import subprocess
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional
from sqlalchemy import select

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import Candidate, Segment, StreamSession, Streamer, Clip, UsageRecord, RenderFailure
from packages.shared.enums import CandidateStatus, ApprovalStatus, MetricType, ClipLayout, SegmentStatus
from packages.shared.battle_bar import FrameSource, load_battle_timeline, load_battle_timeline_by_id
from packages.shared.edit_templates import (
    EDIT_SPEAKER_SPOTLIGHT,
    is_clear_edit_value,
    normalize_edit_style,
)
from workers.edit_templates import apply_edit_template
from workers.facecam_detector import facecam_detector

logger = logging.getLogger("render_worker")


OUTPUT_W = 1080
OUTPUT_H = 1920
# Default Switch is a straight cut of the live frame: 1920x1080, no reframing.
LANDSCAPE_W = 1920
LANDSCAPE_H = 1080
# Vertical band at the top of the canvas reserved for the headline badge.
# The band is painted with a fully OPAQUE plate so the headline card never lets
# the underlying video bleed through. This is essential for correctness: when a
# clip is re-rendered with a new headline and its raw source is already gone we
# can only re-burn over the already-rendered clip, and an opaque band is the only
# way to fully erase the previously burned headline (previously a 35%-opacity
# plate left the old white headline card visible beneath the new one).
HEADLINE_BAND_H = 380
HEADLINE_PLATE_ALPHA = 1.0
HEADLINE_PLATE_COLOR = "0x080A0F"

# Twitch desktop layout geometry: the wide gameplay fills the lower panel and
# the streamer's webcam face fills the panel above it. Below the reserved
# headline band the face and gameplay keep the reference's 31:69 split, so the
# face stays the first thing a viewer sees without crowding out the action. The
# top band (HEADLINE_BAND_H) stays for the headline plate + badge, as in every
# layout, so the badge never covers the face.
TWITCH_FACE_PANEL_H = 480
TWITCH_GAME_PANEL_H = OUTPUT_H - HEADLINE_BAND_H - TWITCH_FACE_PANEL_H

# Fast, low-resolution previews shown in the Review screen before a full render.
PREVIEW_W = 540
PREVIEW_H = 960
PREVIEW_LANDSCAPE_W = 960
PREVIEW_LANDSCAPE_H = 540
PREVIEW_SECONDS = 4.0
# Bump whenever the headline badge or layout geometry changes so stale cached
# previews on scratch disk are automatically bypassed.
PREVIEW_STYLE_VERSION = "v15"

# Live battle bar: drawn at the top edge of the video panel (the headline plate
# ends exactly at HEADLINE_BAND_H). Sampled at 10 fps — scores change a few times
# a second at most, and FFmpeg holds each frame in between.
BATTLE_OVERLAY_FPS = 10

# Lightweight playback proxy: the in-app player streams this instead of the
# full master, cutting mobile data per view by roughly 6-8x. The full-quality
# master is still served for download / publishing.
PLAYBACK_PROXY_W = 540
PLAYBACK_PROXY_H = 960
# Landscape clips get a matching 16:9 proxy so they fill a widescreen player.
PLAYBACK_PROXY_LANDSCAPE_W = 960
PLAYBACK_PROXY_LANDSCAPE_H = 540
PLAYBACK_PROXY_CRF = 30
PLAYBACK_PROXY_VERSION = "v2"

# Cap concurrent preview renders so a burst of thumbnail requests cannot thrash the CPU.
_PREVIEW_SEMAPHORE: Optional["asyncio.Semaphore"] = None


def _preview_semaphore() -> "asyncio.Semaphore":
    global _PREVIEW_SEMAPHORE
    if _PREVIEW_SEMAPHORE is None:
        _PREVIEW_SEMAPHORE = asyncio.Semaphore(2)
    return _PREVIEW_SEMAPHORE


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


class _CombinedFrameSource:
    """
    Union of several animated overlay layers into one rawvideo stream.

    FFmpeg receives a single RGBA input, so both overlays are composited here
    rather than adding a second pipe. Mirrors the battle bar source's interface.
    """

    def __init__(self, sources: list, canvas_size: Optional[tuple] = None, offsets: Optional[list] = None):
        self.sources = []
        self.offsets = []
        for idx, s in enumerate(sources):
            if s is None:
                continue
            self.sources.append(s)
            if offsets and idx < len(offsets):
                self.offsets.append(offsets[idx])
            else:
                self.offsets.append((0, 0))
        first = self.sources[0] if self.sources else None
        if canvas_size:
            self.width, self.height = int(canvas_size[0]), int(canvas_size[1])
        else:
            self.width = max((getattr(s, "width", 1080) for s in self.sources), default=1080)
            self.height = max((getattr(s, "height", 1920) for s in self.sources), default=1920)
        self.fps = getattr(first, "fps", 10)
        self.duration = getattr(first, "duration", 0.0)

    def frames(self, duration: float):
        iterators = [s.frames(duration) for s in self.sources]
        while True:
            layers = []
            for iterator in iterators:
                try:
                    layers.append(next(iterator))
                except StopIteration:
                    return
            if not layers:
                return
            if (
                len(layers) == 1
                and getattr(self.sources[0], "width", self.width) == self.width
                and getattr(self.sources[0], "height", self.height) == self.height
                and self.offsets[0] == (0, 0)
            ):
                yield layers[0]
                continue
            from PIL import Image

            base = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            for src, (ox, oy), data in zip(self.sources, self.offsets, layers):
                sw = int(getattr(src, "width", self.width))
                sh = int(getattr(src, "height", self.height))
                layer = Image.frombytes("RGBA", (sw, sh), data)
                base.alpha_composite(layer, dest=(int(ox), int(oy)))
            yield base.tobytes()


class FFmpegRenderWorker:
    def __init__(self):
        self.output_dir = Path(settings.SCRATCH_DIR) / "clips"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.watermark_text = settings.WATERMARK_TEXT
        # Bounded retries per candidate. The render loop always picks the first
        # rows it sees, so a moment that keeps failing would otherwise starve
        # every clip behind it.
        self._render_failures: Dict[int, int] = {}

    def _headline_badge_y(self, badge_h: int) -> int:
        """Position the badge inside the reserved top band, shifted slightly down from the top edge."""
        centered = (HEADLINE_BAND_H - badge_h) // 2
        return min(max(36, HEADLINE_BAND_H - badge_h - 12), max(48, centered + 44))

    def _headline_tail(self, composed: str, badge_y: int, vlabel: str = "composed", badge_label: str = "1:v") -> str:
        """Paint the headline plate over the top band and overlay the badge."""
        return (
            f"[{composed}]drawbox=x=0:y=0:w={OUTPUT_W}:h={HEADLINE_BAND_H}:"
            f"color={HEADLINE_PLATE_COLOR}@{HEADLINE_PLATE_ALPHA}:t=fill[plated];"
            f"[plated][{badge_label}]overlay=x=0:y={badge_y}[final_v]"
        )

    def _is_plain_layout(self, layout_key: str) -> bool:
        """Default Switch: the live frame as it aired, with nothing burned on top."""
        return (layout_key or "").lower() == ClipLayout.SWITCH_DEFAULT.value

    def _output_spec(self, layout_key: str, edit_style: Optional[str] = None) -> tuple:
        """(resolution, aspect_ratio) written to the Clip row for this layout + edit."""
        if normalize_edit_style(edit_style) == EDIT_SPEAKER_SPOTLIGHT:
            return f"{OUTPUT_W}x{OUTPUT_H}", "9:16"
        if self._is_plain_layout(layout_key):
            return f"{LANDSCAPE_W}x{LANDSCAPE_H}", "16:9"
        return f"{OUTPUT_W}x{OUTPUT_H}", "9:16"

    def _input_dimensions(self, layout_key: str) -> tuple:
        """Native rendered dimensions of a base clip in `layout_key`."""
        if self._is_plain_layout(layout_key):
            return LANDSCAPE_W, LANDSCAPE_H
        return OUTPUT_W, OUTPUT_H

    def _edit_base_cache_path(self, clip_id: int) -> Path:
        """Unedited base clip kept for switching/clearing finishing edits."""
        return self.output_dir / f"base_clip_{clip_id}.mp4"

    def _bar_geometry(self, layout_key: str) -> tuple:
        """
        Where the battle bar sits for this layout: (x, y, width).

        The bar belongs at the top edge of the picture, directly under the
        headline plate. Full-bleed layouts use the whole canvas; inset card
        layouts keep the bar inside the card so it never floats in the margin.
        """
        if layout_key == ClipLayout.SQUARE.value:
            card = int(OUTPUT_W * 0.82)
            return (OUTPUT_W - card) // 2, (OUTPUT_H - card) // 2, card
        if layout_key == ClipLayout.LETTERBOX_BLUR.value:
            box_w = int(OUTPUT_W * 0.86)
            return (OUTPUT_W - box_w) // 2, HEADLINE_BAND_H, box_w
        if self._is_plain_layout(layout_key):
            return 0, 0, LANDSCAPE_W
        return 0, HEADLINE_BAND_H, OUTPUT_W

    def _bar_tail(self, filter_str: str, bar_label: str, geometry: tuple) -> str:
        """Append the score-bar overlay to a graph that ends in `[final_v]`."""
        x, y, _w = geometry
        return (
            filter_str
            + f";[final_v][{bar_label}]overlay=x={x}:y={y}:format=auto,"
            + "format=yuv420p[final_bar]"
        )

    def _battle_frames(self, battle, clip_start_epoch: float, duration: float, layout_key: str) -> Optional[FrameSource]:
        """Frame source for an overlapping battle, or None when there is none."""
        if self._is_plain_layout(layout_key):
            return None
        if battle is None or clip_start_epoch is None or not settings.BATTLE_BAR_ENABLED:
            return None
        try:
            _x, _y, bar_w = self._bar_geometry(layout_key)
            frames = FrameSource(battle, float(clip_start_epoch), BATTLE_OVERLAY_FPS, bar_w)
            frames.duration = max(0.1, float(duration))
            return frames
        except Exception as exc:
            # A bad frame source must never cost us the clip.
            logger.warning("Battle bar could not be prepared (%s); rendering without it", exc)
            return None

    def _run_ffmpeg_process(self, cmd: list, bar_frames: Optional[FrameSource], timeout: int) -> bool:
        """
        Run FFmpeg, optionally streaming animated overlays into raw-video inputs.

        One overlay is the battle bar. A second (the guest tile layer) is
        composite into the *same* frame source by the caller, so FFmpeg still
        receives exactly one rawvideo stream and the pipes stay simple.
        """
        if bar_frames is None:
            try:
                res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
                return res.returncode == 0
            except Exception:
                return False

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except Exception:
            return False

        def _pump():
            try:
                for frame in bar_frames.frames(bar_frames.duration):
                    proc.stdin.write(frame)
            except Exception:
                pass
            finally:
                try:
                    proc.stdin.close()
                except Exception:
                    pass

        writer = threading.Thread(target=_pump, daemon=True)
        writer.start()
        try:
            # Read stderr to EOF so a chatty FFmpeg can never block on a full pipe.
            proc.stderr.read()
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            return False
        except Exception:
            return False
        return proc.returncode == 0


    def _guest_overlay_for(
        self,
        clip_start_epoch: Optional[float],
        duration: float,
        layout_key: str,
        battle=None,
        fallback_handles: Optional[list] = None,
    ) -> Optional["GuestFrameSource"]:
        """
        Build the guest-tile layer for this clip, or None.

        Runs only when a recording exists for the clip's own window, the battle
        had at least one non-own side with an avatar, and a sampled frame really
        does show an empty tile of plausible size. Any failure yields None, so a
        render can never be broken by this feature.
        """
        try:
            from workers.guest_tile import (
                CornerLabelsFrameSource, GuestFrameSource, GuestOverlay,
                detect_empty_tiles, load_avatar_from_bytes, sample_frame,
            )
        except Exception:
            return None

        # Always draw small TikTok-style bottom-right handle labels on multi-guest
        # clips (2, 3, or 4 sides) — works for both PK battles and normal co-hosts.
        corner_source = None
        all_handles = []
        if battle is not None and getattr(battle, "sides", None):
            all_handles = [
                (getattr(s, "handle", "") or "").strip()
                for s in battle.sides
                if (getattr(s, "handle", "") or "").strip()
            ]
        elif fallback_handles:
            all_handles = [
                str(h).strip()
                for h in fallback_handles
                if str(h or "").strip()
            ]
        if len(all_handles) >= 2:
            corner_source = CornerLabelsFrameSource(
                all_handles,
                canvas_w=OUTPUT_W,
                canvas_h=OUTPUT_H,
                square_h=OUTPUT_W,
                square_y=(OUTPUT_H - OUTPUT_W) // 2,
                fps=BATTLE_OVERLAY_FPS,
            )
            corner_source.duration = duration
            logger.info("Guest corner name tags active for %d participant(s)", len(all_handles))

        if battle is None or not getattr(battle, "sides", None):
            return corner_source

        guests = [s for s in battle.sides if not getattr(s, "own", False)]
        guests = [g for g in guests if getattr(g, "avatar_url", None)]
        if not guests:
            return corner_source

        ctx = getattr(self, "_active_render_ctx", None)
        if not ctx:
            return corner_source
        frame_path = sample_frame(ctx.get("input_file", ""), ctx.get("start_sec", 0.0) + min(1.0, duration / 2))
        if not frame_path:
            return corner_source
        try:
            tiles = detect_empty_tiles(frame_path)
        finally:
            try:
                os.unlink(frame_path)
            except Exception:
                pass
        if not tiles:
            return corner_source

        overlays = []
        for tile, side in zip(tiles, guests):
            avatar = None
            url = getattr(side, "avatar_url", None)
            if url:
                try:
                    import httpx as _httpx

                    with _httpx.Client(timeout=10, follow_redirects=True) as client:
                        resp = client.get(url)
                    if resp.status_code == 200:
                        avatar = load_avatar_from_bytes(resp.content)
                except Exception as exc:
                    logger.debug("Guest avatar download failed: %s", exc)
            overlays.append(GuestOverlay(tile=tile, handle=getattr(side, "handle", ""), avatar=avatar))

        if not overlays:
            return corner_source
        source = GuestFrameSource(overlays, OUTPUT_W, OUTPUT_H, fps=BATTLE_OVERLAY_FPS)
        source.duration = duration
        logger.info("Guest tile overlay active for %d empty tile(s)", len(overlays))
        if corner_source is not None:
            return _CombinedFrameSource([source, corner_source])
        return source

    def _guest_tail(self, filter_str: str, guest_label: str) -> str:
        """Composite the guest-avatar layer over the finished picture."""
        # Chain off whatever the graph currently ends with, so the guest layer
        # can sit above a battle bar as well as above a bare picture.
        source = "final_bar" if "[final_bar]" in filter_str else "final_v"
        return filter_str + f";[{source}][{guest_label}]overlay=0:0:format=auto[final_guest]"

    def _square_filter(self, badge_y: int, vlabel: str = "0:v", badge_label: str = "1:v") -> str:
        """
        A floating square card: a centre square is cropped from the source and
        inset on the canvas over a blurred fill, so clear margins show on every
        side. Reads as a card even when the source is already vertical, which is
        where geometry-only crops start looking alike.
        """
        card = int(OUTPUT_W * 0.82)
        return (
            f"[{vlabel}]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{OUTPUT_H},gblur=sigma=34,setsar=1[bg];"
            f"[{vlabel}]crop=w='min(iw,ih)':h='min(iw,ih)':x='(iw-ow)/2':y='(ih-oh)/2',"
            f"scale={card}:{card}:flags=lanczos,setsar=1[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[composed];"
            + self._headline_tail("composed", badge_y, badge_label=badge_label)
        )

    def _follow_speaker_filter(self, crop_filter: Optional[str], badge_y: int, vlabel: str = "0:v", badge_label: str = "1:v") -> str:
        """
        Portrait 9:16 crop that follows the on-screen speaker, with the headline
        badge on top. Keeps full source height so it is never a tight close-up.
        """
        if crop_filter:
            chain = f"[{vlabel}]{crop_filter},setsar=1,scale={OUTPUT_W}:{OUTPUT_H}[composed];"
        else:
            # No confident face tracking: fall back to a full-bleed crop rather
            # than stretching the frame and distorting faces.
            chain = (
                f"[{vlabel}]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
                f"crop={OUTPUT_W}:{OUTPUT_H},setsar=1[composed];"
            )
        return chain + self._headline_tail("composed", badge_y, badge_label=badge_label)

    def _fullscreen_fill_filter(self, badge_y: int, vlabel: str = "0:v", badge_label: str = "1:v") -> str:
        """Zoom-crop: scale the frame to completely fill 9:16, cropping the edges."""
        chain = (
            f"[{vlabel}]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{OUTPUT_H},setsar=1[composed];"
        )
        return chain + self._headline_tail("composed", badge_y, badge_label=badge_label)

    def _letterbox_blur_filter(self, badge_y: int, vlabel: str = "0:v", badge_label: str = "1:v") -> str:
        """
        The whole frame as an inset card over a blurred zoomed backdrop, with
        visible margins on all four sides. The inset is what keeps it distinct
        from `fullscreen_fill` when the source is already 9:16.
        """
        box_w = int(OUTPUT_W * 0.86)
        box_h = int(OUTPUT_H * 0.86)
        chain = (
            f"[{vlabel}]scale={OUTPUT_W}:{OUTPUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{OUTPUT_H},gblur=sigma=34,setsar=1[bg];"
            f"[{vlabel}]scale={box_w}:{box_h}:force_original_aspect_ratio=decrease,"
            "setsar=1[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[composed];"
        )
        return chain + self._headline_tail("composed", badge_y, badge_label=badge_label)

    def _punch_in_filter(self, badge_y: int, vlabel: str = "0:v", badge_label: str = "1:v") -> str:
        """
        Sharp, static portrait crop that is deliberately tighter than the
        full-bleed fill: a 1.35x zoom on the centre of the frame so the person
        reads much larger. This is the layout that must never look like
        `fullscreen_fill`.
        """
        # 1.35x tighter than a plain 9:16 crop, keeping the portrait aspect.
        chain = (
            f"[{vlabel}]crop=w='min(iw,ih*9/16)/1.35':h='min(ih,iw*16/9)/1.35':"
            "x='(iw-ow)/2':y='(ih-oh)/2',"
            f"scale={OUTPUT_W}:{OUTPUT_H}:flags=lanczos,setsar=1[composed];"
        )
        return chain + self._headline_tail("composed", badge_y, badge_label=badge_label)

    def _split_screen_filter(self, badge_y: int, vlabel: str = "0:v", badge_label: str = "1:v") -> str:
        """
        Two stacked panels that show two genuinely different framings:
        the wide frame (letterboxed over blur) on top, and a tight punch-in
        crop of the same moment on the bottom.
        """
        panel_h = OUTPUT_H // 2
        chain = (
            # Top: whole frame, uncropped, over a blurred fill.
            f"[{vlabel}]scale={OUTPUT_W}:{panel_h}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{panel_h},gblur=sigma=25,setsar=1[topbg];"
            f"[{vlabel}]scale={OUTPUT_W}:{panel_h}:force_original_aspect_ratio=decrease,setsar=1[topfg];"
            "[topbg][topfg]overlay=(W-w)/2:(H-h)/2[top];"
            # Bottom: tight centre crop (1.4x) so the panel is clearly closer.
            f"[{vlabel}]crop=w='min(iw,ih*9/16)/1.4':h='min(ih,iw*16/9)/1.4':"
            "x='(iw-ow)/2':y='(ih-oh)/2',"
            f"scale={OUTPUT_W}:{panel_h}:flags=lanczos,setsar=1[bottom];"
            "[top][bottom]vstack=inputs=2[composed];"
        )
        return chain + self._headline_tail("composed", badge_y, badge_label=badge_label)

    def _twitch_desktop_filter(
        self, input_file: str, start_sec: float, duration_sec: float, badge_y: int,
        vlabel: str = "0:v", badge_label: str = "1:v",
    ) -> str:
        """
        Three stacked bands: a blurred headline backdrop, the streamer's webcam
        facecam, then the main gameplay filling the bottom.

        The face band uses a small face tracked in one of six stable side zones.
        If that webcam cannot be located confidently, the band stays neutral
        instead of accidentally enlarging a person from the watched video.
        """
        face_crop, reason = facecam_detector.build_facecam_crop(
            video_path=input_file,
            start_sec=start_sec,
            duration_sec=duration_sec,
            target_ratio=OUTPUT_W / float(TWITCH_FACE_PANEL_H),
        )
        if face_crop:
            # The webcam square is small, so it is upscaled with Lanczos and a
            # light sharpen to keep the face crisp on the full-width panel.
            face_chain = (
                f"[{vlabel}]{face_crop},"
                f"scale={OUTPUT_W}:{TWITCH_FACE_PANEL_H}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={OUTPUT_W}:{TWITCH_FACE_PANEL_H},"
                f"unsharp=5:5:0.6:5:5:0.0,"
                f"setsar=1[facepanel];"
            )
        else:
            # Never enlarge the watched video into the webcam band when no
            # stable streamer facecam was found.
            logger.warning("Twitch facecam was not confidently located (%s); using neutral panel", reason)
            face_chain = (
                f"color=c=0x1c2830:s={OUTPUT_W}x{TWITCH_FACE_PANEL_H}:r=30,"
                "setsar=1[facepanel];"
            )
        chain = (
            # Headline backdrop: a blurred slice of the source behind the plate.
            f"[{vlabel}]scale={OUTPUT_W}:{HEADLINE_BAND_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{HEADLINE_BAND_H},gblur=sigma=30,setsar=1[head];"
            # Streamer's webcam face on top.
            f"{face_chain}"
            # Main gameplay at the bottom, edge to edge.
            f"[{vlabel}]scale={OUTPUT_W}:{TWITCH_GAME_PANEL_H}:force_original_aspect_ratio=increase,"
            f"crop={OUTPUT_W}:{TWITCH_GAME_PANEL_H},setsar=1[game];"
            "[head][facepanel][game]vstack=inputs=3[composed];"
        )
        return chain + self._headline_tail("composed", badge_y, badge_label=badge_label)

    def _switch_default_filter(self, vlabel: str = "0:v") -> str:
        """
        Default Switch: keep the live 16:9 frame exactly as it aired.

        Fit the whole frame inside 1920x1080 without cropping and without
        stretching. A normal Twitch capture lands edge to edge with no padding;
        an unusual source shape is centred rather than distorted.
        """
        return (
            f"[{vlabel}]scale={LANDSCAPE_W}:{LANDSCAPE_H}:force_original_aspect_ratio=decrease:"
            "flags=lanczos,"
            f"pad={LANDSCAPE_W}:{LANDSCAPE_H}:(ow-iw)/2:(oh-ih)/2,setsar=1[final_v]"
        )

    def _build_filter_for_layout(
        self,
        layout_key: str,
        input_file: str,
        start_sec: float,
        duration_sec: float,
        badge_y: int,
        vlabel: str = "0:v",
        badge_label: str = "1:v",
    ) -> str:
        """Build the FFmpeg filter_complex for one layout (shared by render + preview)."""
        if self._is_plain_layout(layout_key):
            return self._switch_default_filter(vlabel)
        if layout_key == ClipLayout.FOLLOW_SPEAKER.value:
            crop_filter, _reason = facecam_detector.build_follow_speaker_crop(
                video_path=input_file, start_sec=start_sec, duration_sec=duration_sec
            )
            return self._follow_speaker_filter(crop_filter, badge_y, vlabel, badge_label)
        if layout_key == ClipLayout.AUTO_SPEAKER.value:
            crop_filter, _reason = facecam_detector.build_auto_speaker_crop(
                video_path=input_file, start_sec=start_sec, duration_sec=duration_sec
            )
            # Hard-cut tracking when it applies, otherwise fall back to a square frame.
            return self._follow_speaker_filter(crop_filter, badge_y, vlabel, badge_label) if crop_filter else self._square_filter(badge_y, vlabel, badge_label)
        if layout_key == ClipLayout.FULLSCREEN_FILL.value:
            return self._fullscreen_fill_filter(badge_y, vlabel, badge_label)
        if layout_key == ClipLayout.LETTERBOX_BLUR.value:
            return self._letterbox_blur_filter(badge_y, vlabel, badge_label)
        if layout_key == ClipLayout.PUNCH_IN.value:
            return self._punch_in_filter(badge_y, vlabel, badge_label)
        if layout_key == ClipLayout.SPLIT_SCREEN.value:
            return self._split_screen_filter(badge_y, vlabel, badge_label)
        if layout_key == ClipLayout.TWITCH_DESKTOP.value:
            return self._twitch_desktop_filter(input_file, start_sec, duration_sec, badge_y, vlabel, badge_label)
        return self._square_filter(badge_y, vlabel, badge_label)

    def _run_ffmpeg(
        self,
        input_file: str,
        start_sec: float,
        duration_sec: float,
        output_file: str,
        filter_str: str,
        badge_file: Optional[Path] = None,
        bar_frames: Optional[FrameSource] = None,
        timeout: int = 300,
    ) -> bool:
        """Execute an FFmpeg render to an H.264/AAC MP4 with normalized audio.

        Audio is anchored to the video clock (`aresample=async=1`), padded to the
        exact clip length, and hard-capped there, so a segment whose audio ends a
        little early can never leave the clip with a silent tail or drift the
        speech ahead of the picture.

        When `bar_frames` is given, the animated battle bar is fed in as a raw
        RGBA stream on stdin and composited in the same encode — no second pass.
        """
        duration = max(0.05, float(duration_sec))
        cmd = [
            "ffmpeg", "-y",
            "-err_detect", "ignore_err",
            "-ss", str(start_sec),
            "-t", str(duration),
            "-i", input_file,
        ]
        if badge_file is not None:
            cmd += ["-i", str(badge_file)]
        if bar_frames is not None:
            cmd += [
                "-f", "rawvideo", "-pix_fmt", "rgba",
                "-s", f"{bar_frames.width}x{bar_frames.height}",
                "-r", str(bar_frames.fps),
                "-i", "pipe:0",
            ]
        cmd += [
            "-filter_complex", filter_str,
            "-map", (
                "[final_guest]" if "[final_guest]" in filter_str
                else "[final_bar]" if "[final_bar]" in filter_str
                else "[final_v]"
            ),
            "-map", "0:a?",
            "-af", (
                "aresample=async=1:first_pts=0,"
                "loudnorm=I=-14:TP=-1.5:LRA=11,"
                f"apad,atrim=0:{duration:.3f}"
            ),
            "-c:v", "libx264",
            "-preset", settings.RENDER_PRESET,
            "-b:v", settings.RENDER_BITRATE,
            # Constant frame rate keeps picture and sound on one clock even when
            # the capture dropped frames during a glitch.
            "-r", "30", "-fps_mode", "cfr",
            # A keyframe every second makes future per-clipper trims cheap and
            # frame-accurate without re-encoding.
            "-x264-params", "keyint=30:min-keyint=30:scenecut=0",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "48000",
            "-t", f"{duration:.3f}",
            "-max_muxing_queue_size", "2048",
            # Put the moov atom at the front so the browser can read duration and
            # start playing/seeking from a tiny range request instead of pulling
            # the whole file down (critical for mobile data usage).
            "-movflags", "+faststart",
            output_file
        ]
        try:
            ok = self._run_ffmpeg_process(cmd, bar_frames, timeout)
            return ok and Path(output_file).exists() and Path(output_file).stat().st_size > 50000
        except Exception:
            return False

    def _probe_duration(self, media_file: str) -> float:
        """Real duration (seconds) of a media file, or 0.0 when it cannot be read."""
        try:
            res = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(media_file)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20,
            )
            if res.returncode == 0:
                return max(0.0, float(res.stdout.decode().strip() or 0.0))
        except Exception:
            pass
        return 0.0

    def _segment_part_paths(self, start_file: str) -> list:
        """
        Ordered capture segment files starting at `start_file` and walking the
        numbered sequence (…_seg_000.mp4, …_seg_001.mp4, …). The segmenter writes
        contiguous chunks, so the following file continues exactly where the
        previous one stopped.
        """
        path = Path(start_file)
        match = re.search(r"^(.*_seg_)(\d+)(\.[A-Za-z0-9]+)$", path.name)
        if not match:
            return [start_file]
        prefix, num, ext, width = match.group(1), int(match.group(2)), match.group(3), len(match.group(2))
        files = [start_file]
        n = num + 1
        while len(files) < 12:
            nxt = path.parent / f"{prefix}{n:0{width}d}{ext}"
            if not nxt.exists():
                break
            files.append(str(nxt))
            n += 1
        return files

    def _resolve_render_parts(self, segment: Segment, start_sec: float, duration_sec: float) -> tuple:
        """
        Split a clip window into (file_path, part_start, part_duration) parts,
        spilling into the following contiguous capture segments when a moment
        runs past its own segment's end.

        Returns (parts, complete) where `complete` is False when the remaining
        footage has not been captured yet (caller may defer and retry).
        """
        parts: list = []
        remaining = max(0.0, float(duration_sec))
        cur_start = max(0.0, float(start_sec))

        files = [f for f in self._segment_part_paths(segment.file_path) if Path(f).exists()]
        if not files:
            return [], False

        for idx, fpath in enumerate(files):
            if remaining <= 0.05:
                break
            seg_dur = float(segment.duration_seconds or 0.0) if idx == 0 else 0.0
            if seg_dur <= 0.0:
                seg_dur = self._probe_duration(fpath)
            if seg_dur <= 0.0:
                # Still being written (fragmented MP4 is readable, length unknown):
                # request what we need and let FFmpeg cap it at the bytes on disk.
                seg_dur = cur_start + remaining
            avail = seg_dur - cur_start
            if avail <= 0.05:
                cur_start = 0.0
                continue
            take = min(remaining, avail)
            parts.append((fpath, cur_start, take))
            remaining -= take
            cur_start = 0.0

        return parts, remaining <= 0.5

    async def _battle_for_render(self, db, streamer_id: int, segment: Optional[Segment], parts: list) -> tuple:
        """
        Battle timeline covering this clip's own wall-clock window.

        The clip starts at a known point inside a capture segment, so the real
        time can be derived exactly. Returns (timeline, clip_start_epoch) or
        (None, None) when the clip has no recorded battle behind it.
        """
        if not settings.BATTLE_BAR_ENABLED or segment is None or not parts:
            return None, None
        seg_start = segment.start_time
        if seg_start is None:
            return None, None
        if seg_start.tzinfo is None:
            seg_start = seg_start.replace(tzinfo=timezone.utc)

        abs_start = seg_start + timedelta(seconds=float(parts[0][1]))
        total = sum(float(pd) for _fp, _ps, pd in parts)
        abs_end = abs_start + timedelta(seconds=max(0.1, total))
        try:
            timeline = await load_battle_timeline(db, streamer_id, abs_start, abs_end)
        except Exception as exc:
            logger.warning("Battle lookup failed for streamer %s: %s", streamer_id, exc)
            return None, None
        if timeline is None:
            return None, None
        return timeline, abs_start.timestamp()

    async def _battle_from_clip(self, db, clip) -> Optional["BattleTimeline"]:
        """Recorded battle already attached to a rendered clip."""
        if not settings.BATTLE_BAR_ENABLED or not clip.battle_id:
            return None
        try:
            return await load_battle_timeline_by_id(db, int(clip.battle_id))
        except Exception as exc:
            logger.warning("Battle %s could not be reloaded: %s", clip.battle_id, exc)
            return None

    def _concat_videos(self, part_files: list, output_file: str) -> bool:
        """Concatenate identically-encoded clip parts into a single MP4."""
        if not part_files:
            return False
        list_file = self.output_dir / f"concat_{os.getpid()}_{int(datetime.now(timezone.utc).timestamp()*1000)}.txt"
        try:
            with open(list_file, "w", encoding="utf-8") as fh:
                for p in part_files:
                    fh.write(f"file '{Path(p).as_posix()}'\n")
            cmd = [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
                "-c", "copy", "-movflags", "+faststart", output_file,
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            if res.returncode == 0 and Path(output_file).exists() and Path(output_file).stat().st_size > 50000:
                return True
            # Fallback: re-encode when a straight stream copy is rejected.
            cmd = [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
                "-c:v", "libx264", "-preset", settings.RENDER_PRESET, "-b:v", settings.RENDER_BITRATE,
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", output_file,
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
            return res.returncode == 0 and Path(output_file).exists() and Path(output_file).stat().st_size > 50000
        except Exception:
            return False
        finally:
            if list_file.exists():
                try:
                    list_file.unlink()
                except Exception:
                    pass

    def _build_multi_part_filter(
        self,
        layout: str,
        parts: list,
        total_duration: float,
        badge_y: int,
        bar_geometry: Optional[tuple] = None,
    ) -> str:
        """One filter graph for a clip that spans several capture segments.

        Every part is trimmed on its own input, reset to a zero start, joined
        into a single video+audio timeline, and only then framed. Because the
        whole clip is encoded once, a part with a short or glitched audio tail
        cannot push later speech ahead of the picture.
        """
        n = len(parts)
        head = []
        concat_inputs = []
        for i, _ in enumerate(parts):
            head.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}]")
            head.append(f"[{i}:a]asetpts=PTS-STARTPTS[a{i}]")
            concat_inputs.append(f"[v{i}][a{i}]")
        prefix = (
            ";".join(head)
            + ";"
            + "".join(concat_inputs)
            + f"concat=n={n}:v=1:a=1[cv][ca]"
        )
        layout_chain = self._build_filter_for_layout(
            layout,
            parts[0][0],
            parts[0][1],
            total_duration,
            badge_y,
            vlabel="cv",
            badge_label=f"{n}:v",
        )
        if bar_geometry is not None:
            layout_chain = self._bar_tail(layout_chain, f"{n + 1}:v", bar_geometry)
        audio_chain = (
            "[ca]aresample=async=1:first_pts=0,"
            "loudnorm=I=-14:TP=-1.5:LRA=11,"
            f"apad,atrim=0:{total_duration:.3f}[final_a]"
        )
        return f"{prefix};{layout_chain};{audio_chain}"

    def _run_ffmpeg_parts(
        self,
        parts: list,
        output_file: str,
        filter_str: str,
        badge_file: Optional[Path],
        total_duration: float,
        bar_frames: Optional[FrameSource] = None,
        timeout: int = 600,
    ) -> bool:
        """Encode several contiguous source parts as one continuous clip."""
        duration = max(0.05, float(total_duration))
        cmd = ["ffmpeg", "-y", "-err_detect", "ignore_err"]
        for fp, ps, pd in parts:
            cmd += ["-ss", str(ps), "-t", str(pd), "-i", fp]
        if badge_file is not None:
            cmd += ["-i", str(badge_file)]
        if bar_frames is not None:
            cmd += [
                "-f", "rawvideo", "-pix_fmt", "rgba",
                "-s", f"{bar_frames.width}x{bar_frames.height}",
                "-r", str(bar_frames.fps),
                "-i", "pipe:0",
            ]
        cmd += [
            "-filter_complex", filter_str,
            "-map", "[final_bar]" if bar_frames is not None else "[final_v]",
            "-map", "[final_a]",
            "-c:v", "libx264",
            "-preset", settings.RENDER_PRESET,
            "-b:v", settings.RENDER_BITRATE,
            "-r", "30", "-fps_mode", "cfr",
            "-x264-params", "keyint=30:min-keyint=30:scenecut=0",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "48000",
            "-t", f"{duration:.3f}",
            "-max_muxing_queue_size", "2048",
            "-movflags", "+faststart",
            output_file,
        ]
        try:
            ok = self._run_ffmpeg_process(cmd, bar_frames, timeout)
            return ok and Path(output_file).exists() and Path(output_file).stat().st_size > 50000
        except Exception:
            return False

    def _render_parts_to_file(
        self,
        parts: list,
        output_file: str,
        headline_text: str,
        layout: str,
        tag: str,
        battle=None,
        clip_start_epoch: Optional[float] = None,
        headline_style: Optional[str] = None,
    ) -> bool:
        """
        Render one or more contiguous parts with the same layout/headline.

        A single part is a normal render. A span across capture segments is
        joined inside one FFmpeg graph so audio and video share one clock end to
        end; if that graph cannot be built (for example the segments have
        mismatched geometry after a capture glitch), it falls back to the older
        per-part encode plus concat.
        """
        if not parts:
            return False
        total_duration = sum(float(pd) for _fp, _ps, pd in parts)
        if len(parts) == 1:
            fp, ps, pd = parts[0]
            return self.render_clip(
                input_file=fp, start_sec=ps, duration_sec=pd,
                output_file=output_file, headline_text=headline_text, layout=layout,
                battle=battle, clip_start_epoch=clip_start_epoch,
                headline_style=headline_style,
            )

        layout_key = (layout or "").lower()
        plain = self._is_plain_layout(layout_key)
        badge_file: Optional[Path] = None

        if plain:
            # A straight cut has no badge to build and no bar to draw.
            badge_y = 0
            bar_frames = None
        else:
            from packages.shared.badge_generator import generate_headline_badge_png

            temp_dir = self.output_dir / "tmp_badges"
            temp_dir.mkdir(parents=True, exist_ok=True)
            badge_file = temp_dir / f"span_{tag}_{os.getpid()}_{int(datetime.now(timezone.utc).timestamp()*1000)}.png"
            badge_headline = headline_text.strip() or "HIGHLIGHT"
            ok, badge_h = generate_headline_badge_png(
                headline=badge_headline,
                output_png_path=str(badge_file),
                canvas_w=OUTPUT_W,
                font_size=46,
                style=headline_style,
            )
            badge_y = self._headline_badge_y(badge_h)
            bar_frames = self._battle_frames(battle, clip_start_epoch, total_duration, layout_key)

        bar_geometry = self._bar_geometry(layout_key) if bar_frames is not None else None

        try:
            filter_str = self._build_multi_part_filter(
                layout_key, parts, total_duration, badge_y, bar_geometry=bar_geometry
            )
            if self._run_ffmpeg_parts(parts, output_file, filter_str, badge_file, total_duration, bar_frames):
                return True

            logger.warning("Single-timeline multi-part render failed for %s; using per-part fallback", tag)
            if self._render_parts_legacy(
                parts, output_file, headline_text, layout, tag,
                battle=battle, clip_start_epoch=clip_start_epoch,
            ):
                return True
            if bar_frames is not None:
                logger.warning("Battle bar broke the multi-part render for %s; rendering without it", tag)
                return self._render_parts_legacy(parts, output_file, headline_text, layout, tag)
            return False
        finally:
            if badge_file is not None and badge_file.exists():
                try:
                    badge_file.unlink()
                except Exception:
                    pass

    def _render_parts_legacy(
        self,
        parts: list,
        output_file: str,
        headline_text: str,
        layout: str,
        tag: str,
        battle=None,
        clip_start_epoch: Optional[float] = None,
    ) -> bool:
        """Older path: encode parts separately, then stitch. Fallback only."""
        part_files: list = []
        offset = 0.0
        try:
            for i, (fp, ps, pd) in enumerate(parts):
                part_out = str(self.output_dir / f"span_{tag}_part{i}.mp4")
                if not self.render_clip(
                    input_file=fp, start_sec=ps, duration_sec=pd,
                    output_file=part_out, headline_text=headline_text, layout=layout,
                    battle=battle,
                    clip_start_epoch=(clip_start_epoch + offset
                                      if battle is not None and clip_start_epoch is not None else None),
                ):
                    return False
                part_files.append(part_out)
                offset += float(pd)
            return self._concat_videos(part_files, output_file)
        finally:
            for p in part_files:
                if Path(p).exists():
                    try:
                        Path(p).unlink()
                    except Exception:
                        pass

    def render_clip(
        self,
        input_file: str,
        start_sec: float,
        duration_sec: float,
        output_file: str,
        headline_text: str,
        layout: str = ClipLayout.SQUARE.value,
        battle=None,
        clip_start_epoch: Optional[float] = None,
        headline_style: Optional[str] = None,
    ) -> bool:
        """Render a clip in the requested layout."""
        from packages.shared.badge_generator import generate_headline_badge_png

        layout_key = (layout or "").lower()
        plain = self._is_plain_layout(layout_key)
        badge_file: Optional[Path] = None

        if plain:
            # No headline plate, no score badge, no battle bar: just the cut.
            badge_y = 0
            bar_frames = None
        else:
            temp_dir = self.output_dir / "tmp_badges"
            temp_dir.mkdir(parents=True, exist_ok=True)
            unique_prefix = f"render_{int(datetime.now(timezone.utc).timestamp()*1000)}_{os.getpid()}"
            badge_file = temp_dir / f"{unique_prefix}_badge.png"

            badge_headline = headline_text.strip() or "HIGHLIGHT"
            ok, badge_h = generate_headline_badge_png(
                headline=badge_headline,
                output_png_path=str(badge_file),
                canvas_w=OUTPUT_W,
                font_size=46,
                style=headline_style,
            )
            badge_y = self._headline_badge_y(badge_h)
            bar_frames = self._battle_frames(battle, clip_start_epoch, duration_sec, layout_key)

        try:
            filter_str = self._build_filter_for_layout(
                layout_key, input_file, start_sec, duration_sec, badge_y
            )
            bar_geom = self._bar_geometry(layout_key) if bar_frames is not None else None

            # A guest with no camera leaves a black tile, and multi-guest clips
            # get small bottom-right handle labels. Both share the same rawvideo
            # pipe as the battle bar on a full OUTPUT_W x OUTPUT_H canvas.
            self._active_render_ctx = {"input_file": input_file, "start_sec": start_sec}
            try:
                guest_frames = self._guest_overlay_for(
                    clip_start_epoch, duration_sec, layout_key, battle
                )
            finally:
                self._active_render_ctx = None
            if guest_frames is not None:
                guest_index = 2 if badge_file is not None else 1
                if bar_frames is None:
                    filter_str = self._guest_tail(filter_str, f"{guest_index}:v")
                    bar_frames = guest_frames
                else:
                    bx, by, _bw = bar_geom
                    filter_str = self._bar_tail(filter_str, f"{guest_index}:v", (0, 0, OUTPUT_W))
                    bar_frames = _CombinedFrameSource(
                        [bar_frames, guest_frames],
                        canvas_size=(OUTPUT_W, OUTPUT_H),
                        offsets=[(bx, by), (0, 0)],
                    )
            elif bar_frames is not None:
                filter_str = self._bar_tail(filter_str, "2:v", bar_geom)

            return self._run_ffmpeg(
                input_file=input_file,
                start_sec=start_sec,
                duration_sec=duration_sec,
                output_file=output_file,
                filter_str=filter_str,
                badge_file=badge_file,
                bar_frames=bar_frames,
            )
        finally:
            if badge_file is not None and badge_file.exists():
                try:
                    badge_file.unlink()
                except Exception:
                    pass

    def _silent_tail_seconds(self, input_file: str, start_sec: float, duration_sec: float) -> float:
        """
        Seconds of silent audio at the end of a candidate window.

        Capture can drop audio packets under load (for example several live
        streams recording at once). The picture keeps running while the sound
        stops, so a clip taken from that stretch ends in silence even though the
        person is still talking on screen.

        The window is decoded to mono PCM (cheap: a few hundred KB per clip) and
        measured in half-second blocks. That is more dependable than
        ``silencedetect``, which stays silent on exactly this kind of damaged
        capture audio. The same ``-ss``/``-t`` the render uses are passed, so the
        measurement reflects what would actually be encoded.
        """
        duration = float(duration_sec)
        if duration <= 2.0:
            return 0.0
        cmd = [
            "ffmpeg", "-v", "error",
            "-ss", str(max(0.0, start_sec)),
            "-t", str(duration),
            "-i", input_file,
            "-vn", "-ac", "1", "-ar", "8000",
            "-f", "s16le", "-",
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
        except Exception:
            return 0.0
        raw = res.stdout
        samples = array.array("h")
        samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
        if len(samples) < 8000:
            return 0.0

        block = 4000  # 0.5s at 8kHz
        levels = []
        for i in range(0, len(samples) - block, block):
            chunk = samples[i:i + block]
            total = 0
            for value in chunk:
                total += value * value
            levels.append((total / block) ** 0.5)
        if len(levels) < 6:
            return 0.0

        # -40 dBFS expressed in the int16 domain.
        quiet = (10 ** (-40 / 20)) * 32768
        trailing = 0
        for level in reversed(levels):
            if level > quiet:
                break
            trailing += 1
        if trailing == 0:
            return 0.0
        # A wholly quiet window is not a tail problem and cannot be fixed by
        # trimming or sliding; leave it alone.
        if trailing >= len(levels) - 1:
            return 0.0
        return min(10.0, trailing * 0.5)

    def _guard_silent_tail(self, parts: list) -> list:
        """
        Keep the end of a clip on audible audio.

        Preference order: trim the dead tail, then (for a single-part clip that
        cannot be trimmed without breaking the minimum length) slide the whole
        window earlier by the dead amount so it keeps its length and still ends
        on sound. Nothing is changed when the tail is fine.
        """
        if not parts:
            return parts
        fp, ps, pd = parts[-1]
        dead = self._silent_tail_seconds(fp, ps, pd)
        if dead < 2.0:
            return parts

        trimmed_dur = float(pd) - dead + 0.15
        if trimmed_dur >= settings.MIN_CLIP_SECONDS:
            logger.warning(
                "Audio stops %.1fs before the picture in %s @ %.1fs; trimming the tail to %.1fs",
                dead, Path(fp).name, ps, trimmed_dur,
            )
            return parts[:-1] + [(fp, ps, trimmed_dur)]

        # Trimming would make the clip too short. Slide a single-part window back
        # instead so the clip keeps its length and ends where audio is alive.
        if len(parts) == 1 and ps - dead >= 0:
            new_start = max(0.0, float(ps) - dead)
            logger.warning(
                "Audio stops %.1fs before the picture in %s @ %.1fs; moving the window "
                "back to %.1fs so the clip ends on sound",
                dead, Path(fp).name, ps, new_start,
            )
            return [(fp, new_start, pd)]

        logger.warning(
            "Clip window ends in %.1fs of silence and cannot be adjusted safely "
            "(too short to trim, or spans several segments); leaving it as-is "
            "(%s @ %.1fs)", dead, Path(fp).name, ps
        )
        return parts

    def generate_thumbnail(self, video_file: str, output_thumb: str, at_second: float = 1.0) -> bool:
        """Extract a thumbnail JPEG at the clip's native frame size."""
        for seek in (at_second, 0.0):
            cmd = [
                "ffmpeg", "-y",
                "-ss", str(seek),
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
        """Convert a candidate highlight into a clip using the streamer's layout."""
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

            # A swept capture can never render. Retire the candidate so it stops
            # being picked first on every pass and blocking the queue.
            if not segment.file_path or not Path(segment.file_path).exists():
                failure_text = "Raw capture was swept before the clip could be cut."
                attempts = (candidate.render_attempts or 0) + 1
                candidate.status = CandidateStatus.REJECTED.value
                candidate.render_error = failure_text
                candidate.render_failed_at = datetime.now(timezone.utc)
                candidate.render_attempts = attempts
                segment.status = SegmentStatus.FAILED.value
                segment.error_message = failure_text
                db.add(RenderFailure(
                    candidate_id=candidate.id,
                    segment_id=segment.id,
                    streamer_id=session.streamer_id,
                    attempt=attempts,
                    error_message=failure_text,
                ))
                await db.commit()
                logger.warning(
                    f"Candidate {candidate.id}: raw capture for segment {segment.id} is "
                    f"gone; retired it so the render queue can move on."
                )
                return None

            layout = (streamer.clip_layout if streamer and streamer.clip_layout else ClipLayout.SQUARE.value)

            clip_filename = f"clip_cand_{candidate.id}_{int(datetime.now(timezone.utc).timestamp())}.mp4"
            thumb_filename = f"thumb_cand_{candidate.id}_{int(datetime.now(timezone.utc).timestamp())}.jpg"
            clip_path = str(self.output_dir / clip_filename)
            thumb_path = str(self.output_dir / thumb_filename)

            start_sec = max(0.0, candidate.start_second)
            duration_sec = float(candidate.duration_seconds or 0.0)
            # Enforce the duration policy (also for any legacy candidates).
            if duration_sec < settings.MIN_CLIP_SECONDS:
                duration_sec = settings.MIN_CLIP_SECONDS
            duration_sec = min(duration_sec, settings.MAX_CLIP_SECONDS)

            # A moment that runs to the end of its capture segment continues into
            # the next contiguous segment so the sentence is never cut mid-way.
            parts, _complete = self._resolve_render_parts(segment, start_sec, duration_sec)
            if not parts:
                parts = [(segment.file_path, start_sec, duration_sec)]
            # Never let a clip end in silence where the capture dropped audio.
            parts = self._guard_silent_tail(parts)
            battle, battle_start = (None, None) if self._is_plain_layout(layout) else await self._battle_for_render(
                db, session.streamer_id, segment, parts
            )

            meta = candidate.safety_flags if isinstance(candidate.safety_flags, dict) else {}
            headline = (meta.get("headline") or candidate.hook_summary or "").strip()
            caption = (meta.get("caption") or candidate.why_highlight or "").strip()

            headline = re.sub(r'\bSTREAMER\b', clean_name, headline, flags=re.IGNORECASE)
            headline = re.sub(r'\bstreamer\b', clean_name, headline, flags=re.IGNORECASE)
            caption = re.sub(r'\bSTREAMER\b', clean_name, caption, flags=re.IGNORECASE)
            caption = re.sub(r'\bstreamer\b', clean_name, caption, flags=re.IGNORECASE)

            rendered = self._render_parts_to_file(
                parts=parts,
                output_file=clip_path,
                headline_text=headline,
                layout=layout,
                tag=f"cand{candidate.id}_{int(datetime.now(timezone.utc).timestamp())}",
                battle=battle,
                clip_start_epoch=battle_start,
            )

            if not rendered or not Path(clip_path).exists() or Path(clip_path).stat().st_size < 50000:
                failures = self._render_failures.get(candidate.id, 0) + 1
                self._render_failures[candidate.id] = failures
                failure_text = (
                    "Render failed: the encoder did not produce a valid clip file."
                )
                candidate.render_error = failure_text
                candidate.render_failed_at = datetime.now(timezone.utc)
                candidate.render_attempts = failures
                db.add(RenderFailure(
                    candidate_id=candidate.id,
                    segment_id=segment.id,
                    streamer_id=session.streamer_id,
                    attempt=failures,
                    error_message=failure_text,
                ))
                if failures >= 3:
                    # Stop retrying a moment the encoder cannot cut, otherwise it
                    # sits at the front of the queue forever.
                    candidate.status = CandidateStatus.REJECTED.value
                    logger.warning(
                        f"Candidate {candidate.id}: render failed {failures} times; "
                        f"retired it so the queue can move on."
                    )
                else:
                    logger.warning(
                        f"Candidate {candidate.id}: render failed "
                        f"(attempt {failures}/3); will retry."
                    )
                await db.commit()
                return None

            # Trust the encoder's real duration (a stitched clip may be a little
            # shorter when the continuation segment is still being written).
            probed = self._probe_duration(clip_path)
            if probed > 0.0:
                duration_sec = round(probed, 1)

            self.generate_thumbnail(
                video_file=clip_path,
                output_thumb=thumb_path,
                at_second=min(2.0, duration_sec / 2)
            )

            file_size = Path(clip_path).stat().st_size if Path(clip_path).exists() else 0
            now = datetime.now(timezone.utc)
            expires_at = now + timedelta(hours=settings.MEDIA_TTL_HOURS)
            resolution, aspect_ratio = self._output_spec(layout)

            clip = Clip(
                candidate_id=candidate.id,
                streamer_id=session.streamer_id,
                title=headline,
                context_summary=(meta.get("context_summary") or candidate.why_highlight or None),
                description=caption,
                tags=None,
                portrait_video_path=clip_path,
                thumbnail_path=thumb_path,
                duration_seconds=duration_sec,
                file_size_bytes=file_size,
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                clip_layout=layout,
                battle_id=(battle.battle_id if battle is not None else None),
                clip_start_epoch=battle_start,
                score=candidate.score,
                excitement_score=candidate.excitement_score,
                clarity_score=candidate.clarity_score,
                approval_status=ApprovalStatus.PENDING_REVIEW.value,
                auto_post_eligible=False,
                created_at=now,
                expires_at=expires_at,
            )
            db.add(clip)
            candidate.status = CandidateStatus.RENDERED.value
            candidate.render_error = None
            candidate.render_failed_at = None
            candidate.render_attempts = 0

            db.add(UsageRecord(
                metric_type=MetricType.RENDER_SECONDS.value,
                count_or_value=duration_sec * 1.5,
                streamer_id=session.streamer_id,
                metadata_json={"clip_title": clip.title, "layout": layout}
            ))

            await db.commit()
            await db.refresh(clip)

            # NOTE: the raw capture is kept on scratch disk here so clips can be
            # re-rendered into a different layout from their source. It is swept
            # after RAW_SEGMENT_TTL_HOURS by cleanup_worker, so after that a
            # layout re-render falls back to the rendered clip pulled from R2.
            return clip

    async def re_render_clip(
        self,
        clip_id: int,
        new_headline: str,
        new_layout: Optional[str] = None,
        headline_style: Optional[str] = None,
        edit_style: Optional[str] = None,
    ) -> Optional[Clip]:
        """
        Re-render an existing clip with an updated headline, layout and/or
        premade finishing edit.

        Layout changes are framed from the raw source capture when it is still on
        scratch disk (full quality); otherwise they are re-framed from the
        already-rendered clip. Finishing edits are applied as a short post-render
        pass so they compose with every layout. A clean base copy is kept at
        scratch/clips/base_clip_<id>.mp4 so switching or clearing an edit does not
        stack effects.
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
            plain = self._is_plain_layout(layout)

            current_edit = normalize_edit_style(getattr(clip, "edit_style", None))
            if edit_style is None:
                target_edit = current_edit
            elif is_clear_edit_value(edit_style):
                target_edit = None
            else:
                target_edit = normalize_edit_style(edit_style)
                if target_edit is None:
                    return None
            edit_changed = target_edit != current_edit

            raw_seg_exists = bool(segment and Path(segment.file_path).exists())
            old_clip_exists = bool(clip.portrait_video_path and Path(clip.portrait_video_path).exists())

            ts = int(datetime.now(timezone.utc).timestamp())
            if not raw_seg_exists and not old_clip_exists and clip.r2_key:
                # Pull the rendered clip back from R2 to re-burn the headline.
                from packages.shared.storage import storage_manager
                temp_down = self.output_dir / f"r2_dl_{clip_id}_{ts}.mp4"
                try:
                    storage_manager.download_from_r2(clip.r2_key, str(temp_down))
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
            base_cache = self._edit_base_cache_path(clip_id)
            base_w, base_h = self._input_dimensions(layout)

            rendered = False
            duration_sec = clip.duration_seconds
            base_for_edit: Optional[str] = None

            if raw_seg_exists and candidate:
                start_sec = max(0.0, candidate.start_second)
                duration_sec = min(
                    settings.MAX_CLIP_SECONDS,
                    max(settings.MIN_CLIP_SECONDS, float(candidate.duration_seconds or 0.0)),
                )
                parts, _complete = self._resolve_render_parts(segment, start_sec, duration_sec)
                if not parts:
                    parts = [(segment.file_path, start_sec, duration_sec)]
                parts = self._guard_silent_tail(parts)
                if plain:
                    battle, battle_start = None, None
                else:
                    battle, battle_start = await self._battle_for_render(db, clip.streamer_id, segment, parts)
                    if battle is None:
                        battle = await self._battle_from_clip(db, clip)
                        battle_start = clip.clip_start_epoch if battle is not None else None
                base_target = str(base_cache) if target_edit else new_clip_path
                rendered = self._render_parts_to_file(
                    parts=parts,
                    output_file=base_target,
                    headline_text=new_headline,
                    layout=layout,
                    tag=f"re{cand_id_tag}_{ts}",
                    battle=battle,
                    clip_start_epoch=battle_start,
                    headline_style=headline_style,
                )
                probed = self._probe_duration(base_target) if rendered else 0.0
                if probed > 0.0:
                    duration_sec = round(probed, 1)
                if rendered and target_edit:
                    base_for_edit = base_target
            elif old_clip_exists and layout_changed:
                # No raw source available: re-frame from the rendered clip, but
                # first crop off the old headline band so the previously burned
                # headline cannot ride along into the new framing.
                clean_src = str(self.output_dir / f"clean_{cand_id_tag}_{ts}.mp4")
                frame_src = clip.portrait_video_path
                if self._strip_headline_band(clip.portrait_video_path, clean_src):
                    frame_src = clean_src
                battle = None if plain else await self._battle_from_clip(db, clip)
                base_target = str(base_cache) if target_edit else new_clip_path
                rendered = self.render_clip(
                    input_file=frame_src,
                    start_sec=0.0,
                    duration_sec=clip.duration_seconds,
                    output_file=base_target,
                    headline_text=new_headline,
                    layout=layout,
                    battle=battle,
                    clip_start_epoch=clip.clip_start_epoch,
                    headline_style=headline_style,
                )
                if clean_src != frame_src or Path(clean_src).exists():
                    try:
                        Path(clean_src).unlink()
                    except Exception:
                        pass
                if rendered and target_edit:
                    base_for_edit = base_target
                probed = self._probe_duration(base_target) if rendered else 0.0
                if probed > 0.0:
                    duration_sec = round(probed, 1)
            elif old_clip_exists and edit_changed:
                # Layout unchanged but the finishing edit was added, switched or
                # cleared. Prefer the cached clean base so effects never stack.
                if current_edit is None:
                    base_source = clip.portrait_video_path
                elif base_cache.exists() and base_cache.stat().st_size > 50000:
                    base_source = str(base_cache)
                else:
                    base_source = clip.portrait_video_path

                if current_edit is None and base_source != str(base_cache):
                    try:
                        shutil.copyfile(base_source, base_cache)
                        base_source = str(base_cache)
                    except Exception:
                        pass

                if target_edit is None:
                    # Clearing the edit. This needs a clean base; a legacy clip
                    # with no clean base cannot safely un-bake its old effect.
                    if current_edit is not None and base_source == clip.portrait_video_path:
                        return None
                    if plain:
                        rendered = self._plain_copy(base_source, new_clip_path)
                    else:
                        rendered = self._reburn_headline(
                            base_source, new_clip_path, new_headline, headline_style
                        )
                    probed = self._probe_duration(new_clip_path) if rendered else 0.0
                    if rendered and probed > 0.0:
                        duration_sec = round(probed, 1)
                    if rendered and base_cache.exists():
                        try:
                            base_cache.unlink()
                        except Exception:
                            pass
                else:
                    temp_base = str(self.output_dir / f"edit_base_{clip_id}_{ts}.mp4")
                    try:
                        if plain:
                            try:
                                shutil.copyfile(base_source, temp_base)
                                ok_base = True
                            except Exception:
                                ok_base = False
                        else:
                            ok_base = self._reburn_headline(
                                base_source, temp_base, new_headline, headline_style
                            )
                        if not ok_base:
                            return None
                        rendered = apply_edit_template(
                            temp_base,
                            new_clip_path,
                            target_edit,
                            layout_key=layout,
                            duration_sec=duration_sec,
                            width=base_w,
                            height=base_h,
                        )
                    finally:
                        if Path(temp_base).exists():
                            try:
                                Path(temp_base).unlink()
                            except Exception:
                                pass
                    probed = self._probe_duration(new_clip_path) if rendered else 0.0
                    if rendered and probed > 0.0:
                        duration_sec = round(probed, 1)
            elif old_clip_exists:
                # No layout/edit change: fast headline-only path. If the clip
                # already carries a finishing edit, re-burning the headline on
                # the finished clip preserves that edit.
                if plain:
                    rendered = self._plain_copy(clip.portrait_video_path, new_clip_path)
                else:
                    rendered = self._reburn_headline(
                        clip.portrait_video_path,
                        new_clip_path,
                        new_headline,
                        headline_style=headline_style,
                    )

            if rendered and target_edit and base_for_edit:
                rendered = apply_edit_template(
                    base_for_edit,
                    new_clip_path,
                    target_edit,
                    layout_key=layout,
                    duration_sec=duration_sec,
                    width=base_w,
                    height=base_h,
                )
                probed = self._probe_duration(new_clip_path) if rendered else 0.0
                if rendered and probed > 0.0:
                    duration_sec = round(probed, 1)

            if not rendered or not Path(new_clip_path).exists() or Path(new_clip_path).stat().st_size < 50000:
                return None

            if target_edit is None and base_cache.exists():
                try:
                    base_cache.unlink()
                except Exception:
                    pass

            self.generate_thumbnail(
                video_file=new_clip_path,
                output_thumb=new_thumb_path,
                at_second=min(2.0, duration_sec / 2)
            )

            for old_path in (clip.portrait_video_path, clip.thumbnail_path):
                if old_path and Path(old_path).exists() and Path(old_path) != Path(new_clip_path):
                    try:
                        Path(old_path).unlink()
                    except Exception:
                        pass

            clip.title = new_headline
            clip.portrait_video_path = new_clip_path
            clip.thumbnail_path = new_thumb_path
            clip.duration_seconds = duration_sec
            clip.file_size_bytes = Path(new_clip_path).stat().st_size
            clip.clip_layout = layout
            clip.edit_style = target_edit
            clip.resolution, clip.aspect_ratio = self._output_spec(layout, target_edit)
            await db.commit()

            from workers.storage_worker import storage_worker
            try:
                asyncio.create_task(storage_worker.upload_clip_to_r2(clip.id))
            except Exception:
                pass
            await db.refresh(clip)
            return clip

    # ------------------------------------------------------------------
    # Fast layout previews (Review screen): a still frame per layout for the
    # picker, and a short low-res clip to eyeball before committing a render.
    # ------------------------------------------------------------------

    def _preview_dir(self) -> Path:
        preview_dir = Path(settings.SCRATCH_DIR) / "previews"
        preview_dir.mkdir(parents=True, exist_ok=True)
        return preview_dir

    def _preview_cache_path(
        self,
        clip_id: int,
        layout_key: str,
        source_path: str,
        as_still: bool,
        headline: str = "",
    ) -> Path:
        """Cache key includes source mtime, badge style version, and headline hash."""
        try:
            sig = int(Path(source_path).stat().st_mtime)
        except Exception:
            sig = 0
        ext = "jpg" if as_still else "mp4"
        safe_layout = re.sub(r"[^a-z_]", "", (layout_key or "").lower()) or "square"
        h_digest = hashlib.sha1((headline or "").encode("utf-8")).hexdigest()[:8]
        return self._preview_dir() / f"prev_{PREVIEW_STYLE_VERSION}_{clip_id}_{safe_layout}_{sig}_{h_digest}.{ext}"

    async def _resolve_preview_context(self, clip_id: int) -> Optional[dict]:
        """Find the best source + a short representative window for a clip preview."""
        async with AsyncSessionLocal() as db:
            clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
            if not clip:
                return None
            candidate = None
            segment = None
            if clip.candidate_id:
                candidate = (await db.execute(select(Candidate).where(Candidate.id == clip.candidate_id))).scalar_one_or_none()
                if candidate and candidate.segment_id:
                    segment = (await db.execute(select(Segment).where(Segment.id == candidate.segment_id))).scalar_one_or_none()

        if segment and segment.file_path and Path(segment.file_path).exists():
            source_path = segment.file_path
            start_sec = max(0.0, candidate.start_second if candidate else 0.0)
        elif clip.portrait_video_path and Path(clip.portrait_video_path).exists():
            source_path = clip.portrait_video_path
            start_sec = 0.0
        else:
            return None

        duration = max(2.0, min(PREVIEW_SECONDS, clip.duration_seconds or PREVIEW_SECONDS))
        seg_dur = segment.duration_seconds if segment and segment.duration_seconds else None
        if seg_dur:
            duration = min(duration, seg_dur)
            start_sec = min(start_sec, max(0.0, seg_dur - duration))

        return {
            "source": source_path,
            "start": start_sec,
            "duration": duration,
            "headline": (clip.title or "HIGHLIGHT"),
        }

    def _run_preview_ffmpeg(
        self,
        input_file: str,
        start_sec: float,
        duration_sec: float,
        output_file: str,
        filter_str: str,
        badge_file: Path,
        as_still: bool,
    ) -> bool:
        """Render a low-res preview — a single JPEG frame or a short silent MP4."""
        base = [
            "ffmpeg", "-y",
            "-fflags", "+discardcorrupt",
            "-ss", str(start_sec),
            "-t", str(duration_sec),
            "-i", input_file,
            "-i", str(badge_file),
            "-filter_complex", filter_str,
            "-map", "[preview_v]",
        ]
        if as_still:
            cmd = base + ["-frames:v", "1", "-q:v", "4", output_file]
            min_size, timeout = 3000, 45
        else:
            cmd = base + [
                "-map", "0:a?",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "96k", "-ac", "1",
                "-movflags", "+faststart",
                output_file,
            ]
            min_size, timeout = 5000, 150
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
            return res.returncode == 0 and Path(output_file).exists() and Path(output_file).stat().st_size > min_size
        except Exception:
            return False

    def _render_preview_sync(self, ctx: dict, layout_key: str, out_path: Path, as_still: bool) -> Optional[Path]:
        from packages.shared.badge_generator import generate_headline_badge_png

        out_path.parent.mkdir(parents=True, exist_ok=True)
        temp_dir = self.output_dir / "tmp_badges"
        temp_dir.mkdir(parents=True, exist_ok=True)
        badge_file = temp_dir / f"prev_badge_{os.getpid()}_{int(datetime.now(timezone.utc).timestamp()*1000)}.png"

        ok, badge_h = generate_headline_badge_png(
            headline=(str(ctx["headline"]).strip() or "HIGHLIGHT"),
            output_png_path=str(badge_file),
            canvas_w=OUTPUT_W,
            font_size=46,
        )
        badge_y = self._headline_badge_y(badge_h)

        try:
            base = self._build_filter_for_layout(
                layout_key, ctx["source"], ctx["start"], ctx["duration"], badge_y
            )
            # Build at full canvas geometry, then downscale once for a small, fast preview.
            if self._is_plain_layout(layout_key):
                filter_str = f"{base};[final_v]scale={PREVIEW_LANDSCAPE_W}:{PREVIEW_LANDSCAPE_H}[preview_v]"
            else:
                filter_str = f"{base};[final_v]scale={PREVIEW_W}:{PREVIEW_H}[preview_v]"
            rendered = self._run_preview_ffmpeg(
                input_file=ctx["source"],
                start_sec=ctx["start"],
                duration_sec=ctx["duration"],
                output_file=str(out_path),
                filter_str=filter_str,
                badge_file=badge_file,
                as_still=as_still,
            )
            return out_path if rendered else None
        finally:
            if badge_file.exists():
                try:
                    badge_file.unlink()
                except Exception:
                    pass

    async def _preview_layout(self, clip_id: int, layout: str, as_still: bool) -> Optional[Path]:
        layout_key = (layout or "").lower()
        if layout_key not in {l.value for l in ClipLayout}:
            return None
        ctx = await self._resolve_preview_context(clip_id)
        if not ctx:
            return None

        cache = self._preview_cache_path(
            clip_id, layout_key, ctx["source"], as_still=as_still, headline=ctx.get("headline", "")
        )
        min_size = 3000 if as_still else 5000
        if cache.exists() and cache.stat().st_size > min_size:
            return cache

        async with _preview_semaphore():
            # Re-check after waiting for the semaphore (another request may have built it).
            if cache.exists() and cache.stat().st_size > min_size:
                return cache
            return await asyncio.to_thread(self._render_preview_sync, ctx, layout_key, cache, as_still)

    async def preview_layout_still(self, clip_id: int, layout: str) -> Optional[Path]:
        """Fast 540x960 JPEG of the clip in `layout`, for the Review picker cards."""
        return await self._preview_layout(clip_id, layout, as_still=True)

    async def preview_layout_clip(self, clip_id: int, layout: str) -> Optional[Path]:
        """Fast ~4s low-res MP4 of the clip in `layout`, to preview before a full render."""
        return await self._preview_layout(clip_id, layout, as_still=False)

    def _playback_proxy_dir(self) -> Path:
        d = Path(settings.SCRATCH_DIR) / "proxies"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _playback_proxy_path(self, clip_id: int, source_path: str) -> Path:
        try:
            sig = int(Path(source_path).stat().st_mtime)
        except Exception:
            sig = 0
        return self._playback_proxy_dir() / f"proxy_{PLAYBACK_PROXY_VERSION}_{clip_id}_{sig}.mp4"

    def _render_playback_proxy_sync(
        self,
        source_path: str,
        out_path: Path,
        width: int = PLAYBACK_PROXY_W,
        height: int = PLAYBACK_PROXY_H,
    ) -> Optional[Path]:
        """Downscale a rendered clip to a small, data-light H.264 rendition."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "ffmpeg", "-y",
            "-i", source_path,
            "-vf", (
                f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
            ),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(PLAYBACK_PROXY_CRF),
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-ac", "2",
            "-movflags", "+faststart",
            str(out_path),
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
            if res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 20000:
                return out_path
        except Exception:
            pass
        return None

    async def ensure_playback_proxy(self, clip_id: int) -> Optional[Path]:
        """
        Return a cached low-bitrate rendition of a clip for in-app playback,
        building it on first request. Returns None when no local master is
        available, in which case the endpoint falls back to the full file.
        """
        async with AsyncSessionLocal() as db:
            clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
        if not clip or not clip.portrait_video_path:
            return None
        source = clip.portrait_video_path
        if not Path(source).exists():
            return None

        cache = self._playback_proxy_path(clip_id, source)
        if cache.exists() and cache.stat().st_size > 20000:
            return cache

        plain = (
            self._is_plain_layout(clip.clip_layout or "")
            and normalize_edit_style(getattr(clip, "edit_style", None)) != EDIT_SPEAKER_SPOTLIGHT
        )
        width, height = (
            (PLAYBACK_PROXY_LANDSCAPE_W, PLAYBACK_PROXY_LANDSCAPE_H)
            if plain else (PLAYBACK_PROXY_W, PLAYBACK_PROXY_H)
        )

        async with _preview_semaphore():
            if cache.exists() and cache.stat().st_size > 20000:
                return cache
            return await asyncio.to_thread(self._render_playback_proxy_sync, source, cache, width, height)

    def _thumbnail_cache_dir(self) -> Path:
        d = Path(settings.SCRATCH_DIR) / "thumbs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _thumbnail_cache_path(self, clip_id: int, source_path: str) -> Path:
        try:
            sig = int(Path(source_path).stat().st_mtime)
        except Exception:
            sig = 0
        return self._thumbnail_cache_dir() / f"derived_thumb_{clip_id}_{sig}.jpg"

    def _find_local_clip_master(self, clip: Clip) -> Optional[Path]:
        if clip.portrait_video_path:
            p = Path(clip.portrait_video_path)
            if p.exists() and p.stat().st_size > 0:
                return p
        if clip.candidate_id:
            clips_dir = Path(settings.SCRATCH_DIR) / "clips"
            matches = sorted(clips_dir.glob(f"clip_cand_{clip.candidate_id}_*.mp4"), reverse=True)
            for match in matches:
                if match.exists() and match.stat().st_size > 0:
                    return match
        return None

    async def ensure_thumbnail(self, clip_id: int) -> Optional[Path]:
        """
        Return an existing local thumbnail, or derive one from the local clip
        master and cache it under scratch/thumbs when the stored file is gone.
        """
        async with AsyncSessionLocal() as db:
            clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
        if not clip:
            return None
        if clip.thumbnail_path:
            existing = Path(clip.thumbnail_path)
            if existing.exists() and existing.stat().st_size > 1000:
                return existing

        source = self._find_local_clip_master(clip)
        if source is None:
            return None

        cache = self._thumbnail_cache_path(clip_id, str(source))
        if cache.exists() and cache.stat().st_size > 1000:
            return cache

        async with _preview_semaphore():
            if cache.exists() and cache.stat().st_size > 1000:
                return cache
            ok = await asyncio.to_thread(self.generate_thumbnail, str(source), str(cache), 1.0)
            return cache if ok and cache.exists() else None

    async def prewarm_recent_clips(self, limit: int = 2) -> int:
        """
        Backfill thumbnails for recent local clips that are missing them. This
        heals older clips and any generation that was interrupted. Playback
        proxies are built lazily on first view, never in the background.
        """
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as db:
            clips = (
                await db.execute(
                    select(Clip)
                    .where(Clip.expires_at > now)
                    .order_by(Clip.created_at.desc())
                    .limit(300)
                )
            ).scalars().all()

        warmed = 0
        for clip in clips:
            if warmed >= limit:
                break
            source = self._find_local_clip_master(clip)
            if source is None:
                continue

            needs_thumb = not (
                clip.thumbnail_path
                and Path(clip.thumbnail_path).exists()
                and Path(clip.thumbnail_path).stat().st_size > 1000
            ) and not clip.r2_thumbnail_key

            if not needs_thumb:
                continue

            try:
                await self.ensure_thumbnail(clip.id)
            except Exception:
                pass
            warmed += 1

        return warmed

    def _download_variant_bucket(self, user_id: int, clip_id: int) -> int:
        """
        Stable group number for one user on one clip.

        Three buckets means roughly two to three clippers land on the same cut,
        which keeps cache reuse high (one file per bucket, not per user) while
        nobody gets the exact same start and end as everyone else.
        """
        return zlib.crc32(f"{user_id}:{clip_id}".encode("utf-8")) % 3

    def _download_variant_offsets(self, bucket: int, full_duration: float) -> tuple:
        """Trim amounts for a bucket, kept inside the clip's minimum length."""
        start_trim = round(bucket * 0.8, 3)
        end_trim = round(bucket * 0.6, 3)
        if bucket == 0:
            return 0.0, 0.0
        room = max(0.0, float(full_duration) - float(settings.MIN_CLIP_SECONDS))
        total = start_trim + end_trim
        if total <= 0:
            return 0.0, 0.0
        if total > room:
            if room < 1.0:
                return 0.0, 0.0
            scale = room / total
            start_trim = round(start_trim * scale, 3)
            end_trim = round(end_trim * scale, 3)
        return start_trim, end_trim

    def _download_variant_path(self, clip_id: int, bucket: int, source: str) -> Path:
        try:
            sig = int(Path(source).stat().st_mtime)
        except Exception:
            sig = 0
        out_dir = Path(settings.SCRATCH_DIR) / "variants"
        out_dir.mkdir(parents=True, exist_ok=True)
        return out_dir / f"var_{clip_id}_b{bucket}_{sig}.mp4"

    def _render_download_variant_sync(
        self, source_path: str, out_path: Path, start_trim: float, end_trim: float, full_duration: float
    ) -> Optional[Path]:
        """
        Cut a per-clipper variant from the shared master with clean audio/video
        sync and an atomic write so a half-written file can never be served.
        """
        new_duration = max(1.0, float(full_duration) - start_trim - end_trim)
        tmp_path = out_path.with_name(f"{out_path.stem}.{os.getpid()}.{int(datetime.now(timezone.utc).timestamp() * 1000)}.tmp.mp4")
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{start_trim:.3f}",
            "-i", source_path,
            "-t", f"{new_duration:.3f}",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-af", "aresample=async=1:first_pts=0",
            "-movflags", "+faststart",
            str(tmp_path),
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
            if res.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size < 20000:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass
                return None
            os.replace(tmp_path, out_path)
            return out_path
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
            return None

    async def ensure_download_variant(self, clip_id: int, user_id: int) -> Optional[Path]:
        """
        Return this user's slightly different cut of a shared clip, if one can
        be built cheaply. Returns None when the master is unavailable or the clip
        is too short to vary, in which case the caller serves the master.
        """
        async with AsyncSessionLocal() as db:
            clip = (await db.execute(select(Clip).where(Clip.id == clip_id))).scalar_one_or_none()
        if not clip or not clip.portrait_video_path:
            return None
        source = clip.portrait_video_path
        if not Path(source).exists():
            return None

        bucket = self._download_variant_bucket(user_id, clip_id)
        if bucket == 0:
            return None
        full_duration = float(clip.duration_seconds or 0.0)
        start_trim, end_trim = self._download_variant_offsets(bucket, full_duration)
        if start_trim <= 0 and end_trim <= 0:
            return None

        cache = self._download_variant_path(clip_id, bucket, source)
        if cache.exists() and cache.stat().st_size > 20000:
            return cache

        async with _preview_semaphore():
            if cache.exists() and cache.stat().st_size > 20000:
                return cache
            return await asyncio.to_thread(
                self._render_download_variant_sync,
                source, cache, start_trim, end_trim, full_duration,
            )

    def _strip_headline_band(self, source_clip: str, output_file: str) -> bool:
        """
        Produce a copy of an already-rendered clip with the top headline band
        cropped away. Used when a layout re-render has no raw source: cropping the
        old band off guarantees the previously burned headline cannot survive into
        the re-framed clip (a re-frame would otherwise carry the old headline card
        along at a new position).
        """
        cmd = [
            "ffmpeg", "-y",
            "-i", source_clip,
            "-vf", f"crop={OUTPUT_W}:{OUTPUT_H - HEADLINE_BAND_H}:0:{HEADLINE_BAND_H}",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_file,
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            return res.returncode == 0 and Path(output_file).exists() and Path(output_file).stat().st_size > 50000
        except Exception:
            return False

    def _plain_copy(self, source_clip: str, output_file: str) -> bool:
        """Copy a straight-cut clip unchanged (used when only its title changes)."""
        cmd = [
            "ffmpeg", "-y",
            "-i", source_clip,
            "-map", "0:v:0",
            "-map", "0:a?",
            "-c", "copy",
            "-movflags", "+faststart",
            output_file,
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            return res.returncode == 0 and Path(output_file).exists() and Path(output_file).stat().st_size > 50000
        except Exception:
            return False

    def _reburn_headline(
        self,
        source_clip: str,
        output_file: str,
        headline_text: str,
        headline_style: Optional[str] = None,
    ) -> bool:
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
            font_size=46,
            style=headline_style,
        )
        badge_y = self._headline_badge_y(badge_h)

        cmd = [
            "ffmpeg", "-y",
            "-i", source_clip,
            "-i", str(badge_file),
            "-filter_complex",
            f"[0:v]drawbox=x=0:y=0:w={OUTPUT_W}:h={HEADLINE_BAND_H}:"
            f"color={HEADLINE_PLATE_COLOR}@{HEADLINE_PLATE_ALPHA}:t=fill[cleaned];"
            f"[cleaned][1:v]overlay=x=0:y={badge_y}[v]",
            "-map", "[v]",
            "-map", "0:a?",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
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


    # ------------------------------------------------------------------
    # Manual clipping from the Segments screen.
    # ------------------------------------------------------------------

    async def create_manual_clip(
        self,
        segment_id: int,
        start_sec: float,
        end_sec: float,
        headline: str = "",
        layout: Optional[str] = None,
        created_by: Optional[str] = None,
    ) -> Optional[Clip]:
        """
        Cut a clip from a hand-picked window of one scratch segment.

        This is the clipper's own rescue path for a moment the scorer missed or
        rated too low. The clip it produces is an ordinary Clip row with no
        candidate behind it, so it lands in the shared per-streamer collection
        for everyone with access and behaves exactly like an AI clip afterwards
        (review, approve, download, delete, re-render).

        The window is clamped to the footage that actually exists, so a careless
        trim can never ask FFmpeg for frames that were never captured.
        """
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(Segment, StreamSession, Streamer)
                    .join(StreamSession, Segment.session_id == StreamSession.id)
                    .join(Streamer, StreamSession.streamer_id == Streamer.id)
                    .where(Segment.id == segment_id)
                )
            ).first()
            if not row:
                return None
            segment, session, streamer = row

            if not segment.file_path or not Path(segment.file_path).exists():
                return None

            real_duration = self._probe_duration(segment.file_path) or float(segment.duration_seconds or 0.0)
            if real_duration <= 0.0:
                return None

            start = max(0.0, float(start_sec))
            end = min(float(end_sec), real_duration)
            if end - start < 1.0:
                return None

            layout_key = (layout or (streamer.clip_layout if streamer else "") or ClipLayout.SQUARE.value).lower()
            duration_sec = round(end - start, 2)

            ts = int(datetime.now(timezone.utc).timestamp())
            tag = f"manual_{segment_id}_{ts}_{os.getpid()}"
            clip_path = str(self.output_dir / f"clip_{tag}.mp4")
            thumb_path = str(self.output_dir / f"thumb_{tag}.jpg")

            parts, _complete = self._resolve_render_parts(segment, start, duration_sec)
            if not parts:
                parts = [(segment.file_path, start, duration_sec)]
            parts = self._guard_silent_tail(parts)

            battle, battle_start = (None, None) if self._is_plain_layout(layout_key) else await self._battle_for_render(
                db, session.streamer_id, segment, parts
            )

            clean_name = ((streamer.display_name if streamer else "") or "Streamer").strip() or "Streamer"
            headline_text = (headline or "").strip()
            if headline_text:
                headline_text = re.sub(r"\bSTREAMER\b", clean_name, headline_text, flags=re.IGNORECASE)

            rendered = await asyncio.to_thread(
                self._render_parts_to_file,
                parts=parts,
                output_file=clip_path,
                headline_text=headline_text,
                layout=layout_key,
                tag=tag,
                battle=battle,
                clip_start_epoch=battle_start,
            )
            if not rendered or not Path(clip_path).exists() or Path(clip_path).stat().st_size < 50000:
                return None

            probed = self._probe_duration(clip_path)
            if probed > 0.0:
                duration_sec = round(probed, 2)

            self.generate_thumbnail(
                video_file=clip_path,
                output_thumb=thumb_path,
                at_second=min(2.0, duration_sec / 2),
            )

            now = datetime.now(timezone.utc)
            resolution, aspect_ratio = self._output_spec(layout_key)
            clip = Clip(
                candidate_id=None,
                streamer_id=session.streamer_id,
                title=headline_text or f"Manual clip · {clean_name}",
                context_summary=None,
                description=None,
                tags=None,
                portrait_video_path=clip_path,
                thumbnail_path=thumb_path,
                duration_seconds=duration_sec,
                file_size_bytes=Path(clip_path).stat().st_size,
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                clip_layout=layout_key,
                battle_id=(battle.battle_id if battle is not None else None),
                clip_start_epoch=battle_start,
                score=None,
                excitement_score=None,
                clarity_score=None,
                approval_status=ApprovalStatus.PENDING_REVIEW.value,
                auto_post_eligible=False,
                created_at=now,
                expires_at=now + timedelta(hours=settings.MEDIA_TTL_HOURS),
            )
            db.add(clip)

            db.add(UsageRecord(
                metric_type=MetricType.RENDER_SECONDS.value,
                count_or_value=duration_sec * 1.5,
                streamer_id=session.streamer_id,
                metadata_json={"clip_title": clip.title, "layout": layout_key, "manual": True, "created_by": created_by},
            ))

            await db.commit()
            await db.refresh(clip)

            from workers.storage_worker import storage_worker
            try:
                asyncio.create_task(storage_worker.upload_clip_to_r2(clip.id))
            except Exception:
                pass
            return clip


render_worker = FFmpegRenderWorker()
