"""
Follow-Speaker Face Tracker:
Builds a non-close-up portrait (9:16) crop that follows the active on-screen
person as they move. Used for IRL / talking streams where the clip should focus
on whoever is on camera without zooming in tightly.

The tracker samples frames across the clip window, locates the most prominent
face on each frame, smooths the path, and emits a time-varying FFmpeg `crop`
filter so the portrait window glides toward the speaker instead of jumping.
"""
import os
import math
import time
import shutil
import logging
import subprocess
from pathlib import Path
from typing import Dict, Optional, Tuple, List

from packages.shared.config import settings

logger = logging.getLogger("facecam_detector")

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
    logger.warning("OpenCV not available. Follow-speaker tracking will fall back to a fixed portrait crop.")


def build_time_crop_expr(times: List[float], values: List[int]) -> str:
    """
    Build a piecewise-linear FFmpeg expression approximating values over time.
    Used as a time-varying crop x/y so the framing glides with the speaker.
    """
    n = len(values)
    if n == 0:
        return "0"
    if n == 1:
        return str(int(values[0]))

    expr = str(int(values[-1]))
    for i in range(n - 2, -1, -1):
        t0, t1 = times[i], times[i + 1]
        v0, v1 = int(values[i]), int(values[i + 1])
        dt = t1 - t0
        if dt <= 0.0:
            dt = 0.5
        seg = f"({v0}+({v1}-{v0})*(t-{t0:.2f})/{dt:.2f})"
        expr = f"if(lt(t,{t1:.2f}),{seg},{expr})"
    return expr


def build_time_step_expr(times: List[float], values: List[int]) -> str:
    """
    Build a piecewise-constant FFmpeg expression: each value is held until the
    next control point. Used as a time-varying crop x so the framing HARD-CUTS
    between speakers instead of gliding.
    """
    n = len(values)
    if n == 0:
        return "0"
    if n == 1:
        return str(int(values[0]))

    expr = str(int(values[-1]))
    for i in range(n - 2, -1, -1):
        expr = f"if(lt(t,{times[i + 1]:.2f}),{int(values[i])},{expr})"
    return expr


def _twitch_facecam_zone(cx: float, cy: float) -> Optional[str]:
    """Map a face center to one of the six likely Twitch webcam positions."""
    if cx <= 0.46:
        side = "left"
    elif cx >= 0.54:
        side = "right"
    else:
        return None

    if cy < 0.36:
        row = "top"
    elif cy > 0.64:
        row = "bottom"
    else:
        row = "middle"
    return f"{row}_{side}"


def select_twitch_facecam_track(
    samples: List[Tuple[float, List[Tuple[float, float, float]]]],
) -> Optional[Tuple[float, float, float, str]]:
    """
    Select a small, spatially persistent face in one of the six webcam zones.

    This intentionally does not pick the largest face in the whole frame:
    people in the watched video are commonly larger and move between cuts,
    while the streamer webcam remains small and anchored to one edge.
    """
    if len(samples) < 2:
        return None

    # A webcam face is small next to people in the watched video. Larger faces
    # are usually someone in the stream content, not the corner webcam.
    max_face_area = 0.05
    track_radius = 0.12
    min_support = max(2, math.ceil(len(samples) * 0.25))
    zones: Dict[str, List[Tuple[int, float, float, float]]] = {}

    for frame_index, (_t, faces) in enumerate(samples):
        for cx, cy, area in faces:
            zone = _twitch_facecam_zone(cx, cy)
            if zone is None or area <= 0.0 or area > max_face_area:
                continue
            zones.setdefault(zone, []).append((frame_index, cx, cy, area))

    best_track: Optional[Tuple[float, float, float, str]] = None
    best_rank: Optional[Tuple[float, int, float, float]] = None

    for zone, observations in zones.items():
        for anchor in observations:
            _, anchor_x, anchor_y, anchor_area = anchor
            by_frame: Dict[int, Tuple[float, float, float]] = {}
            for frame_index, cx, cy, area in observations:
                distance = math.hypot(cx - anchor_x, cy - anchor_y)
                scale_ratio = area / anchor_area
                if distance > track_radius or not 0.35 <= scale_ratio <= 2.8:
                    continue
                previous = by_frame.get(frame_index)
                if previous is None or distance < math.hypot(
                    previous[0] - anchor_x, previous[1] - anchor_y
                ):
                    by_frame[frame_index] = (cx, cy, area)

            support = len(by_frame)
            if support < min_support:
                continue

            points = list(by_frame.values())
            cx = sorted(point[0] for point in points)[support // 2]
            cy = sorted(point[1] for point in points)[support // 2]
            area = sorted(point[2] for point in points)[support // 2]
            spread = sum(math.hypot(point[0] - cx, point[1] - cy) for point in points) / support

            # Persistence is primary. Among equally persistent tracks, prefer the
            # most prominent face: in a co-host grid the host is usually the
            # largest webcam, while a tiny face (a thumbnail, a poster) is noise.
            rank = (
                support / len(samples) * 3.0
                + max(0.0, 1.0 - spread / track_radius)
                + min(area / max_face_area, 1.0) * 0.75,
                support,
                -spread,
                area,
            )
            if best_rank is None or rank > best_rank:
                best_rank = rank
                best_track = (cx, cy, area, zone)

    return best_track


class FacecamDetector:
    def __init__(self):
        self.cascade = None
        if CV2_AVAILABLE:
            try:
                cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
                self.cascade = cv2.CascadeClassifier(cascade_path)
            except Exception as e:
                logger.error(f"Failed to load OpenCV Haar Cascade: {e}")

    def probe_dimensions(self, video_path: str) -> Tuple[int, int]:
        """Return (width, height) of the first video stream, or (0, 0)."""
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=s=x:p=0",
            video_path
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
            if res.returncode == 0 and res.stdout:
                line = res.stdout.decode().strip().splitlines()[0]
                w_str, h_str = line.lower().split("x")[:2]
                return int(w_str), int(h_str)
        except Exception as e:
            logger.debug(f"ffprobe dimension lookup failed for {video_path}: {e}")
        return 0, 0

    def _extract_interval_frames(self, video_path: str, start_sec: float, duration_sec: float, fps: float = 1.0):
        """Extract evenly-spaced sample frames across the clip window in one ffmpeg pass."""
        tmp_dir = Path(settings.SCRATCH_DIR) / "faceframes" / f"track_{os.getpid()}_{int(time.time() * 1000)}"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        pattern = str(tmp_dir / "f_%05d.jpg")
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(max(0.0, start_sec)),
            "-t", str(max(1.0, duration_sec)),
            "-i", video_path,
            "-vf", f"fps={fps}",
            "-q:v", "4",
            pattern
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        except Exception as e:
            logger.debug(f"Sample frame extraction failed: {e}")
        return tmp_dir, sorted(tmp_dir.glob("f_*.jpg"))

    def _sample_speaker_centers(
        self, video_path: str, start_sec: float, duration_sec: float, sample_fps: float = 1.0
    ) -> List[Tuple[float, float, float]]:
        """
        Returns a list of (t_seconds, center_x_fraction, center_y_fraction) samples,
        carrying the last known position forward when a frame has no detectable face.
        """
        if not CV2_AVAILABLE or not self.cascade:
            return []

        tmp_dir, frames = self._extract_interval_frames(video_path, start_sec, duration_sec, sample_fps)
        samples: List[Tuple[float, float, float]] = []
        try:
            prev: Optional[Tuple[float, float]] = None
            for idx, frame_file in enumerate(frames):
                t = idx / sample_fps
                cx_frac = cy_frac = None
                img = cv2.imread(str(frame_file))
                if img is not None:
                    h, w = img.shape[:2]
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    faces = self.cascade.detectMultiScale(
                        gray, scaleFactor=1.1, minNeighbors=5,
                        minSize=(int(w * 0.04), int(h * 0.04))
                    )
                    if len(faces) > 0:
                        # The most prominent face is treated as the active speaker.
                        fx, fy, fw, fh = max(faces, key=lambda f: int(f[2]) * int(f[3]))
                        cx_frac = (fx + fw / 2.0) / w
                        cy_frac = (fy + fh / 2.0) / h

                if cx_frac is None or cy_frac is None:
                    cx_frac, cy_frac = prev if prev is not None else (0.5, 0.42)
                prev = (cx_frac, cy_frac)
                samples.append((t, cx_frac, cy_frac))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return samples

    def _sample_all_faces(
        self,
        video_path: str,
        start_sec: float,
        duration_sec: float,
        sample_fps: float = 1.0,
        min_face_size_fraction: float = 0.04,
    ) -> List[Tuple[float, List[Tuple[float, float, float]]]]:
        """
        Returns per-frame faces as (t_seconds, [(center_x_frac, center_y_frac, size_frac), ...]).
        Every detected face is kept so a two-person scene can be handled.
        """
        if not CV2_AVAILABLE or not self.cascade:
            return []

        tmp_dir, frames = self._extract_interval_frames(video_path, start_sec, duration_sec, sample_fps)
        samples: List[Tuple[float, List[Tuple[float, float, float]]]] = []
        try:
            for idx, frame_file in enumerate(frames):
                t = idx / sample_fps
                faces_out: List[Tuple[float, float, float]] = []
                img = cv2.imread(str(frame_file))
                if img is not None:
                    h, w = img.shape[:2]
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    faces = self.cascade.detectMultiScale(
                        gray, scaleFactor=1.1, minNeighbors=5,
                        minSize=(
                            max(16, int(w * min_face_size_fraction)),
                            max(16, int(h * min_face_size_fraction)),
                        )
                    )
                    for (fx, fy, fw, fh) in faces:
                        faces_out.append((((fx + fw / 2.0) / w), ((fy + fh / 2.0) / h), (fw * fh) / float(w * h)))
                samples.append((t, faces_out))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return samples

    def build_follow_speaker_crop(
        self,
        video_path: str,
        start_sec: float = 0.0,
        duration_sec: float = 30.0,
        sample_fps: float = 1.0,
        portrait_bias: float = 0.45,
        max_control_points: int = 18,
        smooth_window: int = 3,
    ) -> Tuple[Optional[str], str]:
        """
        Build a time-varying portrait crop that follows the on-screen speaker.

        Returns (crop_filter_or_None, description). The crop keeps the full source
        height (never a tight close-up) and only pans horizontally (or vertically
        for tall sources) toward the tracked face.
        """
        if not os.path.exists(video_path):
            return None, "unavailable"

        W, H = self.probe_dimensions(video_path)
        if W <= 0 or H <= 0:
            return None, "no_dimensions"

        target = 9.0 / 16.0
        if (W / float(H)) > target:
            crop_w = min(W, int(round(H * target)))
            crop_h = H
            axis = "x"
        else:
            crop_w = W
            crop_h = min(H, int(round(W / target)))
            axis = "y"

        if (axis == "x" and crop_w >= W) or (axis == "y" and crop_h >= H):
            return None, "already_portrait"

        samples = self._sample_speaker_centers(video_path, start_sec, duration_sec, sample_fps)
        if not samples:
            return None, "no_tracking"

        # Smooth the path so the framing glides instead of jittering.
        half = max(1, smooth_window // 2)
        smoothed: List[Tuple[float, float, float]] = []
        for i in range(len(samples)):
            lo = max(0, i - half)
            hi = min(len(samples), i + half + 1)
            window = samples[lo:hi]
            cx = sum(s[1] for s in window) / len(window)
            cy = sum(s[2] for s in window) / len(window)
            smoothed.append((samples[i][0], cx, cy))

        # Downsample control points to keep the FFmpeg expression compact.
        if len(smoothed) > max_control_points:
            step = int(math.ceil(len(smoothed) / max_control_points))
            reduced = smoothed[::step]
            if reduced[-1] != smoothed[-1]:
                reduced.append(smoothed[-1])
        else:
            reduced = smoothed

        times = [round(s[0], 2) for s in reduced]

        if axis == "x":
            max_off = max(0, W - crop_w)
            values = [max(0, min(max_off, int(s[1] * W - crop_w / 2.0))) for s in reduced]
            expr = build_time_crop_expr(times, values)
            crop_filter = f"crop=w={crop_w}:h={crop_h}:x='{expr}':y=0"
        else:
            max_off = max(0, H - crop_h)
            values = [max(0, min(max_off, int(s[2] * H - crop_h * portrait_bias))) for s in reduced]
            expr = build_time_crop_expr(times, values)
            crop_filter = f"crop=w={crop_w}:h={crop_h}:x=0:y='{expr}'"

        logger.info(f"Follow-speaker crop ({axis}-pan, {len(times)} control points): {crop_filter[:160]}...")
        return crop_filter, f"follow_{axis}"

    def build_auto_speaker_crop(
        self,
        video_path: str,
        start_sec: float = 0.0,
        duration_sec: float = 30.0,
        sample_fps: float = 1.0,
        max_control_points: int = 20,
    ) -> Tuple[Optional[str], str]:
        """
        Build a HARD-CUTTING crop that follows the active speaker(s).

        Landscape sources (Twitch / desktop / landscape IRL): a 9:16 window is
        cut out of the wide frame and hard-cuts between speakers.

        Portrait sources (TikTok-style vertical streams) are already 9:16, so a
        modest zoom window is cut instead and switches between speakers, still
        framing both when they are close enough to share one window.

        Returns (crop_filter_or_None, reason). Falls back to (None, reason) when
        nothing useful can be done (no faces, or no room on the source).
        """
        if not os.path.exists(video_path):
            return None, "unavailable"

        W, H = self.probe_dimensions(video_path)
        if W <= 0 or H <= 0:
            return None, "no_dimensions"

        target = 9.0 / 16.0
        landscape = (W / float(H)) > target
        if landscape:
            crop_h = H
            crop_w = min(W, int(round(H * target)))
            pan_y = False
        else:
            # Portrait source: zoom to a slightly tighter 9:16 window so there
            # is room to cut between speakers.
            crop_w = max(2, int(round(W * 0.82)))
            crop_h = int(round(crop_w / target))
            if crop_h > H:
                crop_h = H
                crop_w = int(round(crop_h * target))
            pan_y = True

        if crop_w >= W:
            return None, "already_portrait"

        raw = self._sample_all_faces(video_path, start_sec, duration_sec, sample_fps)
        if not raw or not any(faces for _, faces in raw):
            return None, "no_faces"

        # Fraction of the window that a jump must exceed to trigger a cut.
        hold_frac = 0.28

        xs: List[int] = []
        ys: List[int] = []
        times: List[float] = []
        prev_x: Optional[int] = None
        prev_y: Optional[int] = None

        for t, faces in raw:
            if not faces:
                x = prev_x if prev_x is not None else max(0, (W - crop_w) // 2)
                y = prev_y if prev_y is not None else max(0, int(H * 0.40 - crop_h / 2.0))
            else:
                faces = sorted(faces, key=lambda f: f[2], reverse=True)
                center_frac = faces[0][0]
                center_y_frac = faces[0][1]
                if len(faces) >= 2 and faces[1][2] >= 0.30 * faces[0][2]:
                    pair = [f for f in faces if f[2] >= 0.30 * faces[0][2]][:2]
                    span = (max(f[0] for f in pair) - min(f[0] for f in pair)) * W
                    if span <= crop_w * 0.72:
                        # Both speakers fit in a single window -> frame both.
                        center_frac = sum(f[0] for f in pair) / len(pair)
                        center_y_frac = sum(f[1] for f in pair) / len(pair)
                x = int(center_frac * W - crop_w / 2.0)
                y = int(center_y_frac * H - crop_h / 2.0)

            x = max(0, min(W - crop_w, x))
            y = max(0, min(H - crop_h, y)) if pan_y else 0

            # Hysteresis: ignore small drifts so the switch is a clean cut, not a wobble.
            if prev_x is not None and abs(x - prev_x) < hold_frac * crop_w:
                x = prev_x
            prev_x = x
            if pan_y:
                if prev_y is not None and abs(y - prev_y) < hold_frac * crop_h:
                    y = prev_y
                prev_y = y

            times.append(t)
            xs.append(x)
            ys.append(y)

        # Downsample control points to keep the FFmpeg expression compact.
        if len(xs) > max_control_points:
            step = int(math.ceil(len(xs) / max_control_points))
            times = times[::step]
            xs = xs[::step]
            ys = ys[::step]

        times = [round(t, 2) for t in times]
        x_expr = build_time_step_expr(times, xs)
        if pan_y:
            y_expr = build_time_step_expr(times, ys)
            crop_filter = f"crop=w={crop_w}:h={crop_h}:x='{x_expr}':y='{y_expr}'"
        else:
            crop_filter = f"crop=w={crop_w}:h={crop_h}:x='{x_expr}':y=0"
        logger.info(f"Auto-speaker hard-cut crop ({len(times)} control points): {crop_filter[:160]}...")
        return crop_filter, "auto_x"

    def build_facecam_crop(
        self,
        video_path: str,
        start_sec: float = 0.0,
        duration_sec: float = 30.0,
        sample_fps: float = 1.0,
        target_ratio: float = 1.6,
    ) -> Tuple[Optional[str], str]:
        """
        Build a static crop around the streamer's webcam face for the Twitch
        desktop layout's face panel.

        A desktop facecam sits in a fixed corner for the whole stream, so the
        sample centres are reduced to a single median-centred crop rather than a
        time-varying track. The crop width scales with the detected face size so
        the framing stays head-and-shoulders instead of a tight close-up.

        Returns (crop_filter_or_None, reason). A missing stable webcam track
        leaves the caller with a neutral panel rather than a crop of watched
        content.
        """
        if not os.path.exists(video_path):
            return None, "unavailable"

        W, H = self.probe_dimensions(video_path)
        if W <= 0 or H <= 0:
            return None, "no_dimensions"

        raw = self._sample_all_faces(
            video_path,
            start_sec,
            duration_sec,
            sample_fps,
            min_face_size_fraction=0.035,
        )
        track = select_twitch_facecam_track(raw)
        if not track:
            return None, "no_stable_facecam"

        cx_frac, cy_frac, size_frac, zone = track
        w_frac = math.sqrt(max(size_frac, 1e-6))

        # A webcam sits in a fixed corner square framing the head, shoulders and
        # some room, and the face is roughly a quarter of that square's width.
        # Sizing the crop from the face keeps the framing head-and-shoulders
        # instead of a tight mugshot, and at the panel aspect ratio the square
        # fills the panel with almost no extra cropping.
        face_w = w_frac * W
        crop_w = int(round(face_w * 4.2))
        # About four face widths frames the head and shoulders with a little
        # room. Cap the square at half the stream width so a co-host or stacked
        # layout never drags the neighbouring person into the streamer's panel.
        half_w = int(W * 0.50)
        crop_w = max(int(W * 0.14), min(half_w, crop_w))
        # A close-up webcam can leave the face taller than the capped crop, which
        # would slice off the forehead and chin. Never go below 3.6x the face
        # width; at a 2.25:1 panel that still leaves the same headroom as the
        # taller panel did, even when it costs some extra width.
        crop_w = max(crop_w, int(round(face_w * 3.6)))
        crop_h = int(round(crop_w / max(0.5, target_ratio)))
        crop_w = min(crop_w, W)
        crop_h = min(crop_h, H)

        # Keep a little headroom above the face and slightly more room below it,
        # so the framing shows the head, shoulders and chest instead of a mugshot.
        x = max(0, min(W - crop_w, int(round(cx_frac * W - crop_w / 2.0))))
        y = max(0, min(H - crop_h, int(round(cy_frac * H - crop_h * 0.48))))

        # yuv420p needs even crop geometry.
        crop_w -= crop_w % 2
        crop_h -= crop_h % 2
        x -= x % 2
        y -= y % 2

        crop_filter = f"crop=w={crop_w}:h={crop_h}:x={x}:y={y}"
        logger.info(f"Twitch facecam selected in {zone}: {crop_filter}")
        return crop_filter, "facecam"


facecam_detector = FacecamDetector()
