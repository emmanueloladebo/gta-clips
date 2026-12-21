"""
Visual Moment Detector: finds funny, high-energy non-speech moments (dancing,
welcoming skits, celebrations, physical comedy) that text-only transcript
scoring would miss.

Pipeline:
1. Locate stretches in a capture segment with little/no speech (>= 24s).
2. Run a fast 1-fps low-res OpenCV motion scan over those gaps to find sustained
   movement (filtering out static chairs, loading screens, or single bumps).
3. Extract 4 evenly spaced frames from the best high-motion window and ask the
   multimodal LLM (9router) to verify it is genuinely entertaining/funny and
   write a natural, contextual headline & caption with the streamer's name.
"""
import base64
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from packages.shared.config import settings
from packages.shared.schemas import HighlightCandidateScoring

logger = logging.getLogger("visual_moment_detector")

try:
    import cv2
    import numpy as np
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False


def find_non_speech_gaps(
    utterances: List[Dict[str, Any]],
    segment_duration: float,
    min_gap_sec: float = 24.0,
) -> List[Tuple[float, float]]:
    """Return sorted (start, end) stretches of >= min_gap_sec with no spoken utterances."""
    dur = max(0.0, float(segment_duration or 0.0))
    if dur < min_gap_sec:
        return []

    spans: List[Tuple[float, float]] = []
    for u in utterances or []:
        if not isinstance(u, dict) or not str(u.get("text", "")).strip():
            continue
        try:
            us = max(0.0, float(u.get("start", 0.0)))
            ue = min(dur, float(u.get("end", us)))
        except (TypeError, ValueError):
            continue
        if ue > us:
            spans.append((us, ue))

    if not spans:
        return [(0.0, dur)]

    spans.sort(key=lambda s: s[0])
    merged: List[Tuple[float, float]] = []
    for us, ue in spans:
        if merged and us <= merged[-1][1] + 2.0:
            merged[-1] = (merged[-1][0], max(merged[-1][1], ue))
        else:
            merged.append((us, ue))

    gaps: List[Tuple[float, float]] = []
    cursor = 0.0
    for us, ue in merged:
        if us - cursor >= min_gap_sec:
            gaps.append((round(cursor, 1), round(us, 1)))
        cursor = max(cursor, ue)

    if dur - cursor >= min_gap_sec:
        gaps.append((round(cursor, 1), round(dur, 1)))

    return gaps


def _extract_motion_series(video_path: str, duration_sec: float) -> List[float]:
    """Compute per-second grayscale frame-diff motion energy across the segment."""
    if not CV2_AVAILABLE or not os.path.exists(video_path):
        return []

    tmp_dir = Path(settings.SCRATCH_DIR) / "motion_scan" / f"scan_{os.getpid()}_{int(time.time() * 1000)}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(tmp_dir / "m_%05d.jpg")

    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-t", str(max(1.0, duration_sec)),
        "-vf", "fps=1,scale=240:-1",
        "-q:v", "6",
        pattern,
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        frames = sorted(tmp_dir.glob("m_*.jpg"))
        if len(frames) < 5:
            return []

        scores: List[float] = [0.0]
        prev_gray = None
        for fp in frames:
            img = cv2.imread(str(fp), cv2.IMREAD_GRAYSCALE)
            if img is None:
                scores.append(0.0)
                continue
            img = cv2.GaussianBlur(img, (5, 5), 0)
            if prev_gray is not None and prev_gray.shape == img.shape:
                diff = cv2.absdiff(prev_gray, img)
                scores.append(float(np.mean(diff)))
            prev_gray = img
        return scores
    except Exception as e:
        logger.debug(f"Motion scan failed on {video_path}: {e}")
        return []
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def find_high_motion_windows(
    video_path: str,
    gaps: List[Tuple[float, float]],
    segment_duration: float,
    min_motion: float = 7.0,
    max_windows: int = 1,
) -> List[Tuple[float, float, float]]:
    """
    Find top (start_sec, end_sec, motion_score) windows inside non-speech gaps
    that have sustained movement (e.g. dancing, welcoming skits).
    """
    if not gaps:
        return []

    series = _extract_motion_series(video_path, segment_duration)
    if not series:
        return []

    min_win = max(24.0, float(settings.MIN_CLIP_SECONDS))
    target_win = 38.0
    candidates: List[Tuple[float, float, float]] = []

    for g_start, g_end in gaps:
        gap_len = g_end - g_start
        if gap_len < min_win:
            continue
        win = min(target_win, gap_len)
        w_len = int(round(win))
        s_idx = max(0, int(round(g_start)))
        e_idx = min(len(series), int(round(g_end)))
        if e_idx - s_idx < w_len:
            continue

        best_avg = 0.0
        best_pos = s_idx
        for idx in range(s_idx, e_idx - w_len + 1):
            slice_vals = series[idx : idx + w_len]
            avg_m = sum(slice_vals) / len(slice_vals)
            # Require sustained movement across at least 40% of seconds (not one spike)
            active_ratio = sum(1 for v in slice_vals if v >= min_motion * 0.7) / len(slice_vals)
            if avg_m >= min_motion and active_ratio >= 0.40 and avg_m > best_avg:
                best_avg = avg_m
                best_pos = idx

        if best_avg >= min_motion:
            w_start = round(float(best_pos), 1)
            w_end = round(min(g_end, w_start + win), 1)
            if w_end - w_start >= min_win:
                candidates.append((w_start, w_end, round(best_avg, 2)))

    candidates.sort(key=lambda item: item[2], reverse=True)
    return candidates[:max_windows]


def extract_window_frames_b64(
    video_path: str,
    start_sec: float,
    end_sec: float,
    num_frames: int = 4,
) -> List[str]:
    """Extract evenly spaced 512px-wide JPEG frames as base64 strings."""
    if not os.path.exists(video_path) or end_sec <= start_sec:
        return []

    tmp_dir = Path(settings.SCRATCH_DIR) / "motion_scan" / f"vframes_{os.getpid()}_{int(time.time() * 1000)}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    duration = end_sec - start_sec
    b64_frames: List[str] = []

    try:
        for i in range(num_frames):
            frac = (i + 0.5) / num_frames
            ts = start_sec + duration * frac
            out_jpg = tmp_dir / f"vf_{i}.jpg"
            cmd = [
                "ffmpeg", "-y",
                "-ss", f"{ts:.2f}",
                "-i", video_path,
                "-vframes", "1",
                "-vf", "scale=512:-2",
                "-q:v", "4",
                str(out_jpg),
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            if out_jpg.exists() and out_jpg.stat().st_size > 500:
                b64_frames.append(base64.b64encode(out_jpg.read_bytes()).decode("ascii"))
    except Exception as e:
        logger.debug(f"Frame extraction failed: {e}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return b64_frames


class VisualMomentDetector:
    async def detect_visual_highlights(
        self,
        video_path: str,
        utterances: List[Dict[str, Any]],
        segment_duration: float,
        streamer_name: str,
        recent_headlines: Optional[List[str]] = None,
        router_enabled: bool = True,
        router_model: Optional[str] = None,
    ) -> List[HighlightCandidateScoring]:
        """
        Scan non-speech stretches in a segment for funny/energetic visual moments
        (dancing, welcoming skits, celebrations) and verify them via vision LLM.
        """
        if not settings.VISUAL_MOMENTS_ENABLED or not video_path or not os.path.exists(video_path):
            return []
        if not router_enabled or not settings.ROUTER_API_KEY:
            return []

        gaps = find_non_speech_gaps(
            utterances=utterances,
            segment_duration=segment_duration,
            min_gap_sec=settings.VISUAL_MOMENTS_MIN_GAP_SECONDS,
        )
        if not gaps:
            return []

        windows = find_high_motion_windows(
            video_path=video_path,
            gaps=gaps,
            segment_duration=segment_duration,
            min_motion=settings.VISUAL_MOMENTS_MIN_MOTION,
            max_windows=settings.VISUAL_MOMENTS_MAX_PER_SEGMENT,
        )
        if not windows:
            return []

        results: List[HighlightCandidateScoring] = []
        model_id = (router_model or settings.ROUTER_MODEL_ID or "openai/gpt-6-luna").strip()
        base_url = settings.ROUTER_BASE_URL.rstrip("/")

        for w_start, w_end, motion_score in windows:
            frames = extract_window_frames_b64(video_path, w_start, w_end, num_frames=4)
            if len(frames) < 2:
                continue

            scored = await self._verify_with_vision(
                base_url=base_url,
                api_key=settings.ROUTER_API_KEY,
                model_id=model_id,
                frames_b64=frames,
                streamer_name=streamer_name,
                start_sec=w_start,
                end_sec=w_end,
                motion_score=motion_score,
                recent_headlines=recent_headlines or [],
            )
            if scored is not None:
                results.append(scored)

        return results

    async def _verify_with_vision(
        self,
        base_url: str,
        api_key: str,
        model_id: str,
        frames_b64: List[str],
        streamer_name: str,
        start_sec: float,
        end_sec: float,
        motion_score: float,
        recent_headlines: List[str],
    ) -> Optional[HighlightCandidateScoring]:
        clean_name = (streamer_name or "Host").strip()
        recent_block = "\n".join(f"- {h}" for h in recent_headlines[:8]) if recent_headlines else "None"

        prompt = f"""You are a TikTok/Reels viral clip curator looking at 4 frames sampled across a {end_sec - start_sec:.0f}-second non-speech stretch ({start_sec:.1f}s to {end_sec:.1f}s) of {clean_name}'s livestream (motion energy: {motion_score:.1f}).

There was little or no talking during this stretch. Decide if this is a genuinely FUNNY, HYPE, or ENTERTAINING visual moment worth posting — for example:
- Dancing, doing a funny welcoming dance, celebrating, vibing hard to music
- Physical comedy, exaggerated facial reactions, chaotic group gestures, funny skit

REJECT (score below 60) if it is just someone sitting still, looking at their phone, walking away from the camera, an empty room, or a static screen.

If it IS worth clipping (score 75-95):
- Write a catchy, natural headline (90-180 characters) in sentence case (not ALL CAPS) using "{clean_name}" (never the word "streamer"), ending with 1-2 fitting emojis. Example: "{clean_name} broke into the funniest welcoming dance on live and couldn't even keep a straight face 😭🕺"
- NAME RULE: the only person you may name is "{clean_name}". Never invent or borrow a name for anyone else in the frame, and never reuse a name that appears in the recent-headline list below.
- Write a natural 2-3 sentence TikTok caption teasing the visual moment (no hashtags).
- Do NOT repeat any recent headline (that list is text to avoid copying, not facts about this clip):
{recent_block}

Respond with valid JSON ONLY:
{{
  "is_viral_visual": true,
  "score": 84.0,
  "hook_summary": "4-7 word internal note",
  "headline": "...",
  "caption": "...",
  "visual_description": "What is happening visually in the frames"
}}"""

        content: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for b64 in frames_b64:
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            })

        body: Dict[str, Any] = {
            "model": model_id,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
            "max_tokens": 512,
        }

        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=body,
                )
            if resp.status_code != 200:
                logger.warning(f"Visual scoring returned HTTP {resp.status_code}: {resp.text[:200]}")
                return None

            raw_text = resp.json()["choices"][0]["message"]["content"].strip()
            if raw_text.startswith("```"):
                lines = [l for l in raw_text.splitlines() if not l.strip().startswith("```")]
                raw_text = "\n".join(lines).strip()
            data = json.loads(raw_text)

            is_viral = bool(data.get("is_viral_visual", False))
            score = float(data.get("score", 0.0))
            if not is_viral or score < settings.VIRAL_SCORE_THRESHOLD:
                logger.info(
                    f"Visual window {start_sec:.1f}-{end_sec:.1f}s rejected by vision "
                    f"(is_viral={is_viral}, score={score:.1f})."
                )
                return None

            duration = round(end_sec - start_sec, 1)
            return HighlightCandidateScoring(
                hook_summary=str(data.get("hook_summary") or f"{clean_name} dance moment"),
                headline=str(data.get("headline") or f"{clean_name} broke into a hilarious dance on live 😭🕺"),
                caption=str(data.get("caption") or f"Wait till you see the moves {clean_name} pulled out on live 😭"),
                spoken_by=clean_name,
                start_second=round(start_sec, 1),
                end_second=round(end_sec, 1),
                duration_seconds=duration,
                score=score,
                excitement_score=score,
                clarity_score=85.0,
                why_highlight=str(data.get("visual_description") or "High-energy non-speech dance/visual moment"),
                evidence_quote="",
                safety_flags=["visual_moment"],
                visual_score=score,
                visual_description=str(data.get("visual_description") or ""),
            )
        except Exception as e:
            logger.warning(f"Vision verification failed for visual window {start_sec}-{end_sec}s: {e}")
            return None

    async def detect_frame_genders(
        self,
        video_path: str,
        segment_duration: float,
        streamer_name: str,
        cohost_names: Optional[List[str]] = None,
        router_enabled: bool = True,
        router_model: Optional[str] = None,
    ) -> str:
        """
        Sample 3 frames from the segment and ask a multimodal model to identify
        the apparent gender (he/him vs she/her) of the host and any guests visible
        on screen so headlines never use the wrong pronouns.
        """
        if not video_path or not os.path.exists(video_path):
            return ""

        if settings.OPENROUTER_API_KEY:
            base_url = (settings.OPENROUTER_BASE_URL or "https://openrouter.ai/api/v1").rstrip("/")
            api_key = settings.OPENROUTER_API_KEY
            model = "nvidia/nemotron-nano-12b-v2-vl:free"
        elif router_enabled and settings.ROUTER_API_KEY:
            base_url = settings.ROUTER_BASE_URL.rstrip("/")
            api_key = settings.ROUTER_API_KEY
            model = router_model or settings.ROUTER_MODEL_ID or "openai/gpt-6-luna"
        else:
            return ""

        dur = max(10.0, float(segment_duration or 60.0))
        frames = _extract_frames_b64(video_path, dur * 0.20, dur * 0.80, count=3)
        if not frames:
            return ""

        clean_name = (streamer_name or "Host").strip()
        cohosts_txt = f" Known co-host(s): {', '.join(cohost_names)}." if cohost_names else ""
        prompt = (
            f"Look at these 3 frames from a livestream hosted by \"{clean_name}\".{cohosts_txt} "
            "Identify EVERY person visible on camera (host and any guests/co-hosts in split-screen or grid layout) "
            "so our caption writer uses accurate pronouns (he/him vs she/her) for each person.\n"
            "Reply concisely with position and apparent gender for each visible person, e.g.: "
            "\"Solo host on screen appears female (she/her).\" OR "
            "\"2 people on screen: top/left appears male (he/him), bottom/right guest appears female (she/her).\" "
            "If a guest's gender is unclear, write \"unclear (avoid guessing he/she)\". "
            "If no face is clearly visible at all, reply \"UNCLEAR\"."
        )
        content_parts: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for b64 in frames:
            content_parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            })

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": content_parts}],
                        "max_tokens": 200,
                        "temperature": 0.1,
                    },
                )
            if resp.status_code != 200:
                return ""
            answer = str(resp.json()["choices"][0]["message"]["content"] or "").strip()
            if not answer or "UNCLEAR" in answer.upper():
                return ""
            return answer
        except Exception as e:
            logger.debug(f"Visual gender check skipped: {e}")
            return ""


visual_moment_detector = VisualMomentDetector()
