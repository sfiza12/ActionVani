from __future__ import annotations

import inspect
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.ai_bridge import classify_user_intent, transcribe_uploaded_audio
from app.main import app
from backend.ai.speech.service import transcribe_audio


def test_transcribe_audio_signature_accepts_optional_language() -> None:
    sig = inspect.signature(transcribe_audio)
    assert "audio_path" in sig.parameters
    assert "language" in sig.parameters
    assert sig.parameters["language"].default is None


def test_ai_bridge_forwards_language_and_returns_real_transcript(tmp_path: Path) -> None:
    dummy_audio = tmp_path / "sample.wav"
    dummy_audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")

    captured: dict[str, object] = {}

    def _fake_real_transcribe(audio_path: str, language: str | None = None) -> dict:
        captured["audio_path"] = audio_path
        captured["language"] = language
        return {
            "status": "success",
            "text": "My father is a farmer.",
            "language": language or "en",
            "confidence": None,
            "is_mock": False,
        }

    with patch("backend.ai.speech.service.transcribe_audio", side_effect=_fake_real_transcribe):
        res = transcribe_uploaded_audio(str(dummy_audio), language="en")

    assert captured["audio_path"] == str(dummy_audio)
    assert captured["language"] == "en"
    assert res["status"] == "success"
    assert res["transcript"] == "My father is a farmer."
    assert res["is_mock"] is False
    assert res["fallback_reason"] is None


def test_ai_bridge_never_fabricates_transcript_on_inference_failure(tmp_path: Path) -> None:
    dummy_audio = tmp_path / "broken.m4a"
    dummy_audio.write_bytes(b"not-valid-audio")

    with patch(
        "backend.ai.speech.service.transcribe_audio",
        side_effect=RuntimeError("ffmpeg decode error"),
    ):
        res = transcribe_uploaded_audio(str(dummy_audio), language="en")

    assert res["status"] == "failed"
    assert res["transcript"] == ""
    assert res["is_mock"] is False
    assert "RuntimeError" in str(res.get("error_message") or "")


def test_speech_endpoint_returns_422_on_failed_transcription() -> None:
    client = TestClient(app)
    with patch(
        "app.api_routes.transcribe_uploaded_audio",
        return_value={
            "status": "failed",
            "transcript": "",
            "detected_language": "en",
            "confidence": None,
            "is_mock": False,
            "error_message": "Could not decode audio.",
        },
    ):
        import uuid
        reg = client.post(
            "/api/auth/register",
            json={
                "email": f"p2d2_{uuid.uuid4().hex[:8]}@test.local",
                "full_name": "P2D2 Tester",
                "password": "Password123",
            },
        )
        assert reg.status_code == 200
        resp = client.post(
            "/api/speech/transcribe",
            content=b"dummy-audio-bytes",
            headers={
                "Authorization": f"Bearer {reg.json()['token']}",
                "X-Filename": "voice.m4a",
                "X-Language": "en",
            },
        )
    assert resp.status_code == 422
    assert "Could not decode audio." in resp.json()["detail"]


def test_classify_user_intent_scholarship_utterance() -> None:
    for q in (
        "I want to apply for a scholarship.",
        "I want to apply for a government scholarship.",
        "Can you help me apply for a scholarship?",
        "Help me get a scholarship.",
        "I need to apply for a student scholarship.",
        "I want to apply for NSP.",
        "National Scholarship Portal.",
        "NSP scholarship.",
        "NSSAP.",
        "NSP.",
        "Yes, NSP.",
        "मुझे छात्रवृत्ति के लिए आवेदन करना है",
        "ನಾನು ವಿದ್ಯಾರ್ಥಿವೇತನಕ್ಕೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಬೇಕು",
    ):
        res = classify_user_intent(q)
        assert res["status"] == "success"
        assert res["intent"] == "scholarship_application", f"Failed on {q!r}: {res}"
        assert res["clarification_required"] is False, f"Unexpected clarify on {q!r}: {res}"

    unrelated = classify_user_intent("What is the weather today?")
    assert unrelated["intent"] == "unknown"
    assert unrelated["clarification_required"] is True
