"""
Transcription Worker: Deepgram audio transcription pipeline.
Handles audio chunking, timestamp alignment, 429/5xx backoff retries,
and mock fallback.
"""
import asyncio
import os
import subprocess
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
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.post(
                        f"{self.base_url}/listen",
                        headers=headers,
                        params=params,
                        content=audio_bytes
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        return self._parse_deepgram_response(data)
                    elif resp.status_code in [429, 500, 502, 503, 504]:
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
                raw_p = Path(segment.file_path)
                if raw_p.exists():
                    try:
                        raw_p.unlink()
                    except Exception:
                        pass
                segment.disk_bytes = 0
                await db.commit()
                return None

            try:
                result = await self.transcribe_audio_file(audio_file, segment.duration_seconds)
                transcript_text = result["text"].strip()

                # Silence Auto-Purge: if segment has no speech/dialogue, purge raw video immediately to save scratch disk
                if len(transcript_text) < 10:
                    logger.info(f"Segment {segment.id} has no speech/dialogue (silence). Purging raw video to save scratch disk.")
                    raw_p = Path(segment.file_path)
                    if raw_p.exists():
                        try:
                            raw_p.unlink()
                        except Exception:
                            pass
                    segment.disk_bytes = 0
                    segment.status = SegmentStatus.SCORED.value  # Mark completed so candidate worker skips it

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
                    provider="deepgram" if not self.mock_mode else "deepgram_mock"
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
