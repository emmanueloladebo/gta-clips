"""
Tests for automatic Yoruba detection and Groq whisper-large-v3 transcription fallback.
"""
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from workers.transcription_worker import DeepgramTranscriptionWorker


def test_clean_english_stays_on_deepgram(tmp_path):
    worker = DeepgramTranscriptionWorker()
    worker.mock_mode = False
    wav = tmp_path / "clean.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 2000)

    dg = {
        "text": "Welcome back everyone to the stream tonight, let us get started.",
        "words": [
            {"word": "welcome", "start": 0.0, "end": 0.4, "confidence": 0.96},
            {"word": "back", "start": 0.4, "end": 0.7, "confidence": 0.95},
            {"word": "everyone", "start": 0.7, "end": 1.1, "confidence": 0.97},
            {"word": "to", "start": 1.1, "end": 1.2, "confidence": 0.98},
            {"word": "the", "start": 1.2, "end": 1.3, "confidence": 0.99},
            {"word": "stream", "start": 1.3, "end": 1.7, "confidence": 0.94},
        ],
        "utterances": [],
    }
    with patch("workers.transcription_worker.settings.GROQ_API_KEY", "gsk_test"):
        need, _ = worker._needs_groq_yoruba_fallback(dg, str(wav), 60.0)
    assert need is False


def test_low_confidence_or_yoruba_markers_switch_to_groq(tmp_path):
    worker = DeepgramTranscriptionWorker()
    worker.mock_mode = False
    wav = tmp_path / "yoruba.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 2000)

    low_conf = {
        "text": "o mo ba wo ni sha",
        "words": [{"word": w, "start": i * 0.3, "end": (i + 1) * 0.3, "confidence": 0.45} for i, w in enumerate(["o", "mo", "ba", "wo", "ni", "sha"])],
    }
    markers_mid_conf = {
        "text": "Omo abeg wetin dey happen for here",
        "words": [{"word": w, "start": i * 0.3, "end": (i + 1) * 0.3, "confidence": 0.70} for i, w in enumerate(["omo", "abeg", "wetin", "dey", "happen", "for", "here"])],
    }
    with patch("workers.transcription_worker.settings.GROQ_API_KEY", "gsk_test"):
        need1, reason1 = worker._needs_groq_yoruba_fallback(low_conf, str(wav), 60.0)
        need2, reason2 = worker._needs_groq_yoruba_fallback(markers_mid_conf, str(wav), 60.0)

    assert need1 is True and "low_confidence" in reason1
    assert need2 is True and "yoruba_markers" in reason2


@pytest.mark.asyncio
async def test_transcribe_with_groq_whisper_maps_speakers(tmp_path):
    worker = DeepgramTranscriptionWorker()
    wav = tmp_path / "sample.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 2000)

    dg_utterances = [
        {"start": 0.0, "end": 3.0, "speaker": 1, "text": "..."},
    ]
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "text": "Ẹ káàárọ̀ gbogbo ènìyàn, báwo ni?",
        "language": "yoruba",
        "segments": [
            {"start": 0.2, "end": 2.4, "text": "Ẹ káàárọ̀ gbogbo ènìyàn, báwo ni?"},
        ],
        "words": [
            {"word": "Ẹ", "start": 0.2, "end": 0.4},
            {"word": "káàárọ̀", "start": 0.4, "end": 0.9},
        ],
    }

    with patch("workers.transcription_worker.settings.GROQ_API_KEY", "gsk_test"), \
         patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=fake_resp):
        res = await worker.transcribe_with_groq_whisper(str(wav), dg_utterances=dg_utterances)

    assert res is not None
    assert "gbogbo" in res["text"]
    assert res["utterances"][0]["speaker"] == 1
    assert res["words"][0]["speaker"] == 1
