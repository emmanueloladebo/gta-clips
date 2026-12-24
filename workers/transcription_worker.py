"""
Transcription Worker: Deepgram audio transcription pipeline.
Handles audio chunking, timestamp alignment, 429/5xx backoff retries,
and mock fallback.
"""
import asyncio
import array
import logging
import math
import os
import re
import subprocess
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.models import Segment, StreamSession, Transcript, UsageRecord
from packages.shared.enums import SegmentStatus, MetricType

logger = logging.getLogger("workers.transcription_worker")

YORUBA_PIDGIN_MARKERS = {
    "wahala", "abeg", "wetin", "omo", "olorun", "iya", "baba", "gbogbo",
    "werey", "jare", "aburo", "egbon", "sha", "abi", "sebi", "shey",
    "kini", "kilode", "bawo", "pele", "oyinbo", "olodo", "nawa", "chai",
    "japa", "sabi", "oga", "comot", "waka", "yawa", "mumu", "yarn",
    "shakara", "kolo", "adura", "na", "dey",
}


class DeepgramTranscriptionWorker:
    def __init__(self):
        self.api_key = settings.DEEPGRAM_API_KEY
        self.base_url = settings.DEEPGRAM_BASE_URL.rstrip("/")
        self.model = settings.DEEPGRAM_MODEL
        self.language = settings.DEEPGRAM_LANGUAGE or "en"
        self.keyterms = settings.deepgram_keyterms
        self.mock_mode = not bool(self.api_key)
        self.max_retries = 3
        self.scratch_audio_dir = Path(settings.SCRATCH_DIR) / "audio"
        self.scratch_audio_dir.mkdir(parents=True, exist_ok=True)

    def _audio_has_sound(self, wav_path: str, min_rms: float = 120.0) -> bool:
        """
        Return True when a 16-bit mono WAV contains non-silent audio (music,
        dancing beats, cheering) even if Deepgram detected no speech.
        """
        try:
            with wave.open(wav_path, "rb") as wf:
                if wf.getsampwidth() != 2 or wf.getnframes() == 0:
                    return False
                # Sample up to ~30 seconds of frames evenly or from the start
                raw = wf.readframes(min(wf.getnframes(), wf.getframerate() * 120))
                if not raw:
                    return False
                samples = array.array("h")
                samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
                if not samples:
                    return False
                # Check peak 2-second window RMS so a 30s dance in a 5m segment isn't diluted
                step = max(1, wf.getframerate() * 2)
                for i in range(0, len(samples), step):
                    chunk = samples[i : i + step]
                    if not chunk:
                        continue
                    rms = math.sqrt(sum(s * s for s in chunk) / len(chunk))
                    if rms >= min_rms:
                        return True
                return False
        except Exception:
            return False

    def extract_audio(self, video_path: str, output_path: str) -> bool:
        """Extract 16kHz mono audio from video segment with vocal isolation filter."""
        try:
            cmd = [
                "ffmpeg", "-y", "-i", video_path,
                "-vn",
                "-af", "highpass=f=80,lowpass=f=7500,volume=1.4",
                "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
                output_path
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
            return res.returncode == 0 and Path(output_path).exists() and Path(output_path).stat().st_size > 1000
        except Exception:
            return False

    async def transcribe_audio_file(self, audio_path: str, duration_seconds: float = 600.0) -> Dict[str, Any]:
        """
        Call Deepgram API with exponential backoff on 429 / 5xx errors.
        Uses Nova-3 model with keyterm domain boosting and speaker diarization.
        """
        if self.mock_mode:
            # Generate realistic timestamp-aligned transcript for talk / IRL streams
            return self._generate_mock_transcript(duration_seconds)

        headers = {
            "Authorization": f"Token {self.api_key}",
            "Content-Type": "audio/wav"
        }
        params = [
            ("model", self.model or "nova-3"),
            ("language", self.language),
            ("smart_format", "true"),
            ("punctuate", "true"),
            ("diarize", "true"),
            ("utterances", "true"),
            ("filler_words", "true"),
        ]
        # Boost Yoruba/Pidgin slang and streamer names (repeated keyterm params).
        params += [("keyterm", term) for term in self.keyterms]

        audio_bytes = Path(audio_path).read_bytes()
        delay = 1.0

        for attempt in range(self.max_retries):
            try:
                async with httpx.AsyncClient(timeout=120.0) as client:
                    resp = await client.post(
                        f"{self.base_url}/listen",
                        headers=headers,
                        params=params,
                        content=audio_bytes
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        return self._parse_deepgram_response(data)
                    elif resp.status_code in [408, 429, 500, 502, 503, 504]:
                        logger.warning(f"Deepgram returned {resp.status_code} (attempt {attempt + 1}/{self.max_retries}), retrying...")
                        await asyncio.sleep(delay)
                        delay *= 2
                    else:
                        resp.raise_for_status()
            except httpx.RequestError as e:
                if attempt == self.max_retries - 1:
                    raise RuntimeError(f"Deepgram transcription request failed after retries: {e}")
                await asyncio.sleep(delay)
                delay *= 2

        raise RuntimeError("Deepgram transcription failed: max retries exceeded.")

    def _needs_groq_yoruba_fallback(
        self,
        dg_result: Dict[str, Any],
        audio_path: str,
        duration_seconds: float,
    ) -> tuple[bool, str]:
        """
        Decide whether Deepgram's English transcript should be re-transcribed with
        Groq Whisper (whisper-large-v3) for Yoruba / mixed Yoruba-English speech.
        """
        if self.mock_mode or not settings.GROQ_API_KEY:
            return False, ""

        text = (dg_result.get("text") or "").strip()
        words = dg_result.get("words") or []

        # 1. Audio clearly has sound, but Deepgram returned almost nothing on a real segment.
        if len(text) < 25 and duration_seconds >= 20.0 and self._audio_has_sound(audio_path, min_rms=200.0):
            return True, "empty_or_short_deepgram_with_audio"

        confs = [float(w.get("confidence", 1.0)) for w in words if isinstance(w, dict)]
        avg_conf = (sum(confs) / len(confs)) if confs else 1.0

        # 2. Deepgram struggled badly across the segment (typical when Yoruba is forced into English).
        if len(words) >= 5 and avg_conf < 0.62:
            return True, f"low_confidence({avg_conf:.2f})"

        # 3. Yoruba/Pidgin markers spotted alongside moderate confidence drop.
        tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
        marker_hits = tokens & YORUBA_PIDGIN_MARKERS
        if len(marker_hits) >= 2 and avg_conf < 0.78:
            return True, f"yoruba_markers({len(marker_hits)},conf={avg_conf:.2f})"

        return False, ""

    @staticmethod
    def _map_speaker(start: float, end: float, dg_utterances: List[Dict[str, Any]]) -> int:
        """Borrow Deepgram's diarized speaker ID for the overlapping time window."""
        if not dg_utterances:
            return 0
        mid = (start + end) / 2.0
        for u in dg_utterances:
            if float(u.get("start", 0.0)) <= mid <= float(u.get("end", 0.0)):
                return int(u.get("speaker", 0))
        # Closest utterance fallback
        best = min(
            dg_utterances,
            key=lambda u: abs(((float(u.get("start", 0.0)) + float(u.get("end", 0.0))) / 2.0) - mid),
        )
        return int(best.get("speaker", 0))

    def _compress_audio_for_groq(self, wav_path: str) -> Optional[Path]:
        """Compress WAV to a compact 16kHz mono 48kbps MP3 so Groq Whisper stays well under 25MB."""
        mp3_path = Path(wav_path).with_suffix(".groq.mp3")
        try:
            proc = subprocess.run(
                [
                    "ffmpeg", "-y", "-i", wav_path,
                    "-vn", "-ac", "1", "-ar", "16000",
                    "-b:a", "48k", "-f", "mp3", str(mp3_path),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60,
            )
            if proc.returncode == 0 and mp3_path.exists() and mp3_path.stat().st_size > 1000:
                return mp3_path
        except Exception as exc:
            logger.warning(f"Could not compress audio for Groq Whisper: {exc}")
        return None

    async def transcribe_with_groq_whisper(
        self,
        audio_path: str,
        dg_utterances: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Transcribe audio using Groq Whisper (whisper-large-v3) for accurate Yoruba
        and mixed Yoruba/English speech, aligning speaker IDs from Deepgram utterances.
        """
        if not settings.GROQ_API_KEY:
            return None

        base_url = (settings.GROQ_BASE_URL or "https://api.groq.com/openai/v1").rstrip("/")
        url = f"{base_url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}

        compact_path = self._compress_audio_for_groq(audio_path)
        upload_path = compact_path if compact_path else Path(audio_path)
        mime_type = "audio/mpeg" if compact_path else "audio/wav"

        try:
            audio_bytes = upload_path.read_bytes()
            files = {"file": (upload_path.name, audio_bytes, mime_type)}
            data = [
                ("model", "whisper-large-v3"),
                ("response_format", "verbose_json"),
                ("timestamp_granularities[]", "segment"),
                ("timestamp_granularities[]", "word"),
                ("prompt", "Yoruba and Nigerian English livestream conversation."),
                ("temperature", "0"),
            ]

            delay = 1.0
            for attempt in range(self.max_retries):
                try:
                    async with httpx.AsyncClient(timeout=120.0) as client:
                        resp = await client.post(url, headers=headers, data=data, files=files)
                    if resp.status_code == 200:
                        payload = resp.json()
                        text = str(payload.get("text") or "").strip()
                        raw_segs = payload.get("segments") or []
                        raw_words = payload.get("words") or []
                        dg_utts = dg_utterances or []

                        utterances = []
                        for seg in raw_segs:
                            st = float(seg.get("start", 0.0))
                            en = float(seg.get("end", st))
                            seg_text = str(seg.get("text") or "").strip()
                            if not seg_text:
                                continue
                            utterances.append({
                                "start": st,
                                "end": en,
                                "speaker": self._map_speaker(st, en, dg_utts),
                                "text": seg_text,
                            })

                        words = []
                        for w in raw_words:
                            st = float(w.get("start", 0.0))
                            en = float(w.get("end", st))
                            words.append({
                                "word": str(w.get("word") or "").strip(),
                                "start": st,
                                "end": en,
                                "confidence": 0.9,
                                "speaker": self._map_speaker(st, en, dg_utts),
                            })

                        return {
                            "text": text,
                            "words": words,
                            "utterances": utterances,
                            "sound_events": [],
                            "language": payload.get("language", "yo"),
                        }
                    if resp.status_code in (408, 429, 500, 502, 503):
                        logger.warning(f"Groq Whisper returned {resp.status_code}, retrying...")
                        await asyncio.sleep(delay)
                        delay *= 2
                        continue
                    logger.warning(f"Groq Whisper failed ({resp.status_code}): {resp.text[:250]}")
                    return None
                except Exception as exc:
                    logger.warning(f"Groq Whisper attempt {attempt + 1} failed: {exc}")
                    if attempt == self.max_retries - 1:
                        return None
                    await asyncio.sleep(delay)
                    delay *= 2
            return None
        finally:
            if compact_path and compact_path.exists():
                try:
                    compact_path.unlink()
                except Exception:
                    pass

    def _parse_deepgram_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract text, word-level timestamps, and speaker utterances from Deepgram Nova-3 response."""
        channels = data.get("results", {}).get("channels", [])
        if not channels:
            return {"text": "", "words": [], "utterances": [], "sound_events": []}

        alt = channels[0].get("alternatives", [{}])[0]
        text = alt.get("transcript", "")
        words = alt.get("words", [])

        # Format words with speaker and confidence
        formatted_words = [
            {
                "word": w.get("word", ""),
                "start": float(w.get("start", 0.0)),
                "end": float(w.get("end", 0.0)),
                "confidence": float(w.get("confidence", 0.0)),
                "speaker": int(w.get("speaker", 0)) if "speaker" in w else 0,
            }
            for w in words
        ]

        # Extract timestamped utterances from Deepgram Nova-3
        raw_utterances = data.get("results", {}).get("utterances", [])
        if not raw_utterances and "paragraphs" in alt:
            paragraphs = alt.get("paragraphs", {}).get("paragraphs", [])
            for p in paragraphs:
                for sent in p.get("sentences", []):
                    raw_utterances.append({
                        "start": sent.get("start", 0.0),
                        "end": sent.get("end", 0.0),
                        "transcript": sent.get("text", ""),
                        "speaker": p.get("speaker", 0)
                    })

        formatted_utterances = [
            {
                "start": float(u.get("start", 0.0)),
                "end": float(u.get("end", 0.0)),
                "speaker": int(u.get("speaker", 0)),
                "text": str(u.get("transcript", "")).strip()
            }
            for u in raw_utterances
            if str(u.get("transcript", "")).strip()
        ]

        return {
            "text": text,
            "words": formatted_words,
            "utterances": formatted_utterances,
            "sound_events": []
        }

    def _generate_mock_transcript(self, duration_seconds: float) -> Dict[str, Any]:
        """Realistic mock transcript for talk / IRL / desktop livestreams."""
        phrases = [
            (5.0, 15.0, "Honestly the biggest mistake people make in relationships is they stop listening to each other."),
            (25.0, 38.0, "Wait, so you're telling me you flew all the way there just to say sorry? That's actually so sweet."),
            (60.0, 75.0, "No no no, hold on, that story is wild. Run that back, I need to hear the whole thing again!"),
            (120.0, 135.0, "Okay chat, real talk, how do you actually know when someone is the right person for you?"),
            (200.0, 215.0, "This is the part nobody tells you about long distance, it gets hard before it gets easier."),
            (350.0, 370.0, "I'm telling you, if you love somebody, you show up, even on the days you don't feel like it."),
        ]

        all_words = []
        full_text_list = []
        for start, end, phrase in phrases:
            if start < duration_seconds:
                full_text_list.append(phrase)
                tokens = phrase.split()
                time_step = (end - start) / max(len(tokens), 1)
                for i, token in enumerate(tokens):
                    all_words.append({
                        "word": token,
                        "start": round(start + i * time_step, 2),
                        "end": round(start + (i + 1) * time_step, 2),
                        "confidence": 0.98
                    })

        sound_events = [
            {"event": "laughter", "start": 32.5, "end": 34.0, "confidence": 0.95},
            {"event": "applause", "start": 122.0, "end": 125.0, "confidence": 0.89}
        ]

        # Alternate speakers between two co-hosts to exercise diarization
        mock_utterances = [
            {"start": start, "end": end, "speaker": idx % 2, "text": phrase}
            for idx, (start, end, phrase) in enumerate(phrases)
            if start < duration_seconds
        ]

        return {
            "text": " ".join(full_text_list),
            "words": all_words,
            "utterances": mock_utterances,
            "sound_events": sound_events
        }

    async def recover_interrupted_transcriptions(self) -> int:
        """
        Requeue segments left in TRANSCRIBING when the worker restarts.

        `process_segment` commits TRANSCRIBING before calling Deepgram, so a
        deploy or crash mid-call would otherwise leave the row parked forever:
        the worker loop only selects RECORDED rows. If the transcript already
        landed, move it forward to TRANSCRIBED; if the raw file is still there,
        put it back in the RECORDED queue; otherwise fail it clearly.
        """
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(Segment).where(
                        Segment.status == SegmentStatus.TRANSCRIBING.value
                    )
                )
            ).scalars().all()
            recovered = 0
            for seg in rows:
                has_transcript = await db.scalar(
                    select(Transcript.id).where(Transcript.segment_id == seg.id)
                )
                path = Path(seg.file_path) if seg.file_path else None
                if has_transcript:
                    seg.status = SegmentStatus.TRANSCRIBED.value
                    seg.error_message = None
                elif path is not None and path.exists() and path.stat().st_size > 1024:
                    seg.status = SegmentStatus.RECORDED.value
                    seg.error_message = None
                    recovered += 1
                else:
                    seg.status = SegmentStatus.FAILED.value
                    seg.error_message = (
                        "Transcription interrupted by server restart; raw capture is missing"
                    )
            if rows:
                await db.commit()
                logger.info(
                    f"Recovered {recovered} interrupted transcription segment(s) "
                    f"out of {len(rows)} stale row(s)"
                )
            return recovered

    async def process_segment(self, segment_id: int) -> Optional[Transcript]:
        """Transcribe an un-transcribed segment and persist result."""
        async with AsyncSessionLocal() as db:
            stmt = select(Segment).where(Segment.id == segment_id)
            segment = (await db.execute(stmt)).scalar_one_or_none()
            if not segment:
                return None

            segment.status = SegmentStatus.TRANSCRIBING.value
            await db.commit()

            audio_file = str(self.scratch_audio_dir / f"seg_{segment.id}.wav")
            extracted = self.extract_audio(segment.file_path, audio_file)
            if not extracted or not Path(audio_file).exists() or Path(audio_file).stat().st_size < 1000:
                segment.status = SegmentStatus.FAILED.value
                segment.error_message = "Audio extraction failed or audio stream absent"
                # Keep the raw file for the retention window so it can still be
                # inspected or replaced; the raw-TTL sweep removes it if it was never
                # clip-able.
                await db.commit()
                return None

            try:
                provider_used = "deepgram" if not self.mock_mode else "deepgram_mock"
                try:
                    result = await self.transcribe_audio_file(audio_file, segment.duration_seconds)
                except Exception as dg_exc:
                    if not self.mock_mode and settings.GROQ_API_KEY:
                        logger.warning(
                            f"Segment {segment.id}: Deepgram failed ({dg_exc}); falling back to Groq whisper-large-v3 so the segment is not lost."
                        )
                        groq_fallback = await self.transcribe_with_groq_whisper(audio_file)
                        if groq_fallback and (groq_fallback.get("text") or "").strip():
                            result = groq_fallback
                            provider_used = "groq_whisper"
                        else:
                            raise dg_exc
                    else:
                        raise dg_exc

                if provider_used == "deepgram":
                    should_switch, switch_reason = self._needs_groq_yoruba_fallback(
                        result, audio_file, segment.duration_seconds
                    )
                    if should_switch:
                        logger.info(
                            f"Segment {segment.id}: switching to Groq whisper-large-v3 ({switch_reason})"
                        )
                        groq_res = await self.transcribe_with_groq_whisper(
                            audio_file, dg_utterances=result.get("utterances", [])
                        )
                        if groq_res and (groq_res.get("text") or "").strip():
                            result = groq_res
                            provider_used = "groq_whisper"

                transcript_text = result["text"].strip()

                # Silence Auto-Purge: if segment has no speech/dialogue, check if it still has
                # music/sound (e.g. dancing, welcoming skits) before purging.
                if len(transcript_text) < 10:
                    has_sound = settings.VISUAL_MOMENTS_ENABLED and self._audio_has_sound(audio_file)
                    if has_sound:
                        logger.info(
                            f"Segment {segment.id} has no speech but contains audio/music; "
                            "keeping for visual/dance moment detection."
                        )
                        transcript = Transcript(
                            segment_id=segment.id,
                            text="",
                            words_json=[],
                            sound_events_json=[],
                            provider="deepgram" if not self.mock_mode else "deepgram_mock",
                        )
                        segment.status = SegmentStatus.TRANSCRIBED.value
                        db.add(transcript)
                        await db.commit()
                        await db.refresh(transcript)
                        return transcript

                    logger.info(
                        f"Segment {segment.id} has no speech/dialogue. Keeping the raw "
                        f"capture on scratch until the {settings.RAW_SEGMENT_TTL_HOURS}h sweep."
                    )
                    # Status stays SCORED so the candidate loop skips it; the file
                    # itself is removed by retention, never here.
                    segment.status = SegmentStatus.SCORED.value

                    transcript = Transcript(
                        segment_id=segment.id,
                        text="",
                        words_json=[],
                        sound_events_json=[],
                        provider="deepgram" if not self.mock_mode else "deepgram_mock"
                    )
                    db.add(transcript)
                    await db.commit()
                    return transcript

                transcript = Transcript(
                    segment_id=segment.id,
                    text=result["text"],
                    words_json=result["words"],
                    sound_events_json=result.get("utterances", []),
                    provider=provider_used,
                )
                segment.status = SegmentStatus.TRANSCRIBED.value
                db.add(transcript)

                # Record transcription usage (attribute to the streamer for cost breakdowns)
                streamer_id = await db.scalar(
                    select(StreamSession.streamer_id).where(StreamSession.id == segment.session_id)
                )
                db.add(UsageRecord(
                    metric_type=MetricType.TRANSCRIPTION_SECONDS.value,
                    count_or_value=segment.duration_seconds,
                    streamer_id=streamer_id,
                    metadata_json={"segment_id": segment.id, "provider": transcript.provider}
                ))

                await db.commit()
                await db.refresh(transcript)
                return transcript
            except Exception as e:
                segment.status = SegmentStatus.FAILED.value
                segment.error_message = f"Transcription error: {str(e)}"
                await db.commit()
                return None
            finally:
                if Path(audio_file).exists():
                    try:
                        Path(audio_file).unlink()
                    except Exception:
                        pass

transcription_worker = DeepgramTranscriptionWorker()
