"""Tests for Stage 6B-6E backend HTTP/WebSocket AI, speech, OCR, and receipt endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.receipt_store import receipt_store


def _auth_headers(client: TestClient) -> dict[str, str]:
    import uuid

    email = f"stage6_{uuid.uuid4().hex[:8]}@test.local"
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": "Stage6 Tester", "password": "Password123"},
    )
    assert reg.status_code == 200
    return {"Authorization": f"Bearer {reg.json()['token']}"}


def test_intent_classify_http_and_sensitive_rejection() -> None:
    with TestClient(app) as client:
        unauth = client.post(
            "/api/intent/classify",
            json={"transcript": "I want to apply for a scholarship"},
        )
        assert unauth.status_code == 401

        headers = _auth_headers(client)
        resp = client.post(
            "/api/intent/classify",
            json={"transcript": "I want to apply for a scholarship"},
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == "scholarship_application"
        assert body["target_scheme"] in (None, "ssp", "nsp", "nssap")
        assert body["is_mock"] is False
        assert body["clarification_required"] is False

        unknown_resp = client.post(
            "/api/intent/classify",
            json={"transcript": "hello"},
            headers=headers,
        )
        assert unknown_resp.status_code == 200
        assert unknown_resp.json()["clarification_required"] is True

        blocked = client.post(
            "/api/intent/classify",
            json={"transcript": "password=mysecretvalue"},
            headers=headers,
        )
        assert blocked.status_code == 400


def test_intent_classify_websocket_event() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            ws.send_json(
                {
                    "event": "session.start",
                    "session_id": "client-placeholder",
                    "request_id": "req-start",
                    "data": {},
                }
            )
            ready = ws.receive_json()
            assert ready["event"] == "session.ready"
            sid = ready["session_id"]

            ws.send_json(
                {
                    "event": "intent.classify",
                    "session_id": sid,
                    "request_id": "req-intent",
                    "data": {"transcript": "Need scholarship application help"},
                }
            )
            res = ws.receive_json()
            assert res["event"] == "intent.classify_result"
            assert res["session_id"] == sid
            assert res["request_id"] == "req-intent"
            assert res["data"]["intent"] == "scholarship_application"
            assert res["data"]["is_mock"] is False


def test_speech_transcribe_endpoint_validation_and_mock() -> None:
    import io
    import wave

    with TestClient(app) as client:
        unauth = client.post(
            "/api/speech/transcribe",
            content=b"1234",
            headers={"X-Filename": "sample.wav"},
        )
        assert unauth.status_code == 401

        headers = _auth_headers(client)
        bad_ext = client.post(
            "/api/speech/transcribe",
            content=b"1234",
            headers={**headers, "X-Filename": "sample.exe"},
        )
        assert bad_ext.status_code == 400

        empty_body = client.post(
            "/api/speech/transcribe",
            content=b"",
            headers={**headers, "X-Filename": "sample.wav"},
        )
        assert empty_body.status_code == 400

        # Invalid/corrupt WAV must fail rather than silently returning mock text.
        invalid_wav = client.post(
            "/api/speech/transcribe",
            content=b"RIFF....WAVEfmt ",
            headers={**headers, "X-Filename": "hindi_sample.wav", "X-Language": "hi"},
        )
        assert invalid_wav.status_code == 422

        # Valid synthetic PCM16 WAV exercises the real Whisper pipeline.
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 8000)
        ok = client.post(
            "/api/speech/transcribe",
            content=wav_buf.getvalue(),
            headers={**headers, "X-Filename": "hindi_sample.wav", "X-Language": "hi"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["is_mock"] is False
        assert isinstance(body.get("transcript"), str)


def test_ocr_extract_endpoint_validation_and_manual_review() -> None:
    import io
    from PIL import Image, ImageDraw

    with TestClient(app) as client:
        unauth = client.post(
            "/api/ocr/extract",
            content=b"1234",
            headers={"X-Filename": "doc.png"},
        )
        assert unauth.status_code == 401

        headers = _auth_headers(client)
        bad_ext = client.post(
            "/api/ocr/extract",
            content=b"1234",
            headers={**headers, "X-Filename": "script.sh"},
        )
        assert bad_ext.status_code == 400

        img = Image.new("RGB", (600, 160), color="white")
        draw = ImageDraw.Draw(img)
        draw.text((20, 30), "Name: Asha Rao", fill="black")
        draw.text((20, 80), "Annual Income: Rs 80000", fill="black")
        img_buf = io.BytesIO()
        img.save(img_buf, format="PNG")

        ok = client.post(
            "/api/ocr/extract",
            content=img_buf.getvalue(),
            headers={**headers, "X-Filename": "income_cert.png"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["status"] in ("success", "partial")
        assert body["manual_review_required"] is True
        assert body["is_mock"] is False


def test_demo_receipt_creation_and_download() -> None:
    rec = receipt_store.create_demo_receipt(
        submission_id="sub_demo_001",
        portal_message="Registration submitted successfully!",
        note="Demonstration only.",
    )
    assert rec is not None
    assert rec.file_path.is_file()

    with TestClient(app) as client:
        unauth = client.get("/api/receipts/sub_demo_001")
        assert unauth.status_code == 401

        headers = _auth_headers(client)
        missing = client.get("/api/receipts/nonexistent_id", headers=headers)
        assert missing.status_code == 404

        found = client.get("/api/receipts/sub_demo_001", headers=headers)
        assert found.status_code == 200
        assert "ActionVani Local Demonstration Acknowledgement" in found.text
        assert "Not issued (local demonstration only)" in found.text
