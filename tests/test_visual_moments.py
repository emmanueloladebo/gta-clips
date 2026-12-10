"""
Tests for non-speech visual/dance moment detection and audio-sound check.
"""
import math
import struct
import wave
from unittest.mock import AsyncMock, patch

import pytest

from workers.transcription_worker import DeepgramTranscriptionWorker
from workers.visual_moment_detector import (
    VisualMomentDetector,
    find_non_speech_gaps,
)


def test_find_non_speech_gaps_empty_and_mixed():
    assert find_non_speech_gaps([], 300.0, min_gap_sec=24.0) == [(0.0, 300.0)]

    utterances = [
        {"start": 5.0, "end": 18.0, "text": "Yo welcome everybody"},
        {"start": 60.0, "end": 75.0, "text": "That dance was crazy"},
    ]
    gaps = find_non_speech_gaps(utterances, 120.0, min_gap_sec=24.0)
    assert gaps == [(18.0, 60.0), (75.0, 120.0)]


def test_audio_has_sound_distinguishes_silence_from_music(tmp_path):
    worker = DeepgramTranscriptionWorker()

    silent_wav = tmp_path / "silent.wav"
    with wave.open(str(silent_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 16000 * 3)
    assert worker._audio_has_sound(str(silent_wav)) is False

    music_wav = tmp_path / "music.wav"
    with wave.open(str(music_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        samples = [int(4000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(16000 * 3)]
        wf.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    assert worker._audio_has_sound(str(music_wav)) is True


@pytest.mark.asyncio
async def test_detect_visual_highlights_returns_dance_candidate(tmp_path):
    dummy_video = tmp_path / "seg_dance.ts"
    dummy_video.write_bytes(b"0" * 4096)

    detector = VisualMomentDetector()

    mock_json = {
        "choices": [{
            "message": {
                "content": (
                    '{"is_viral_visual": true, "score": 88.0, '
                    '"hook_summary": "Enzo welcoming dance", '
                    '"headline": "Enzo hit the funniest welcoming dance on live and everyone lost it 😭🕺", '
                    '"caption": "Enzo didn\'t even need to say a word — the welcoming dance alone had the whole chat crying.", '
                    '"visual_description": "Streamer doing an energetic welcoming dance on camera."}'
                )
            }
        }]
    }

    class FakeResp:
        status_code = 200
        text = "ok"
        def json(self):
            return mock_json

    with patch("workers.visual_moment_detector.settings.ROUTER_API_KEY", "test_key"), \
         patch("workers.visual_moment_detector.settings.VISUAL_MOMENTS_ENABLED", True), \
         patch("workers.visual_moment_detector.find_high_motion_windows", return_value=[(20.0, 58.0, 14.5)]), \
         patch("workers.visual_moment_detector.extract_window_frames_b64", return_value=["ZmFrZQ==", "ZmFrZQ=="]), \
         patch("httpx.AsyncClient.post", new=AsyncMock(return_value=FakeResp())):

        results = await detector.detect_visual_highlights(
            video_path=str(dummy_video),
            utterances=[],
            segment_duration=300.0,
            streamer_name="Enzo",
        )

    assert len(results) == 1
    cand = results[0]
    assert cand.score == 88.0
    assert "visual_moment" in cand.safety_flags
    assert "Enzo" in cand.headline
    assert cand.start_second == 20.0
    assert cand.end_second == 58.0
