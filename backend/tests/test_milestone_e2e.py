"""Phase 7 end-to-end backend milestone test: conversation -> consent -> submit -> receipt."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_complete_e2e_conversation_consent_submit_and_receipt() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            ws.send_json({
                "event": "session.start",
                "session_id": "c",
                "request_id": "r0",
                "data": {},
            })
            ready = ws.receive_json()
            sid = ready["session_id"]
            rev = ready["data"]["revision"]

            ws.send_json({
                "event": "intent.classify",
                "session_id": sid,
                "request_id": "r1",
                "data": {"transcript": "I want to apply for an SSP scholarship"},
            })
            assert ws.receive_json()["data"]["target_scheme"] == "ssp"

            # Short answer to pending name question
            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "r2",
                "data": {"text": "Priyanka Mandloi", "revision": rev, "pending_field": "name"},
            })
            rev = ws.receive_json()["data"]["revision"]

            from pathlib import Path
            legacy_url = (Path(__file__).resolve().parents[1] / "test_form.html").as_uri()
            ws.send_json({"event": "form.navigate", "session_id": sid, "request_id": "r3", "data": {"url": legacy_url}})
            assert ws.receive_json()["data"]["success"] is True

            ws.send_json({"event": "form.extract", "session_id": sid, "request_id": "r4", "data": {}})
            assert ws.receive_json()["data"]["success"] is True

            ws.send_json({"event": "form.fill", "session_id": sid, "request_id": "r5", "data": {}})
            fill1 = ws.receive_json()["data"]
            assert fill1["pending_field"] == "dob"

            # Provide DOB + Gender out of order
            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "r6",
                "data": {"text": "Female, born 23 April 2002", "revision": rev},
            })
            rev = ws.receive_json()["data"]["revision"]

            ws.send_json({"event": "form.fill", "session_id": sid, "request_id": "r7", "data": {}})
            fill2 = ws.receive_json()["data"]
            assert fill2["missing_fields"] == []
            assert fill2["ready_for_review"] is False
            assert fill2["manual_review_fields"] == ["consent_or_manual_control"]

            # Submission blocked before consent
            ws.send_json({
                "event": "user.confirm",
                "session_id": sid,
                "request_id": "r8",
                "data": {"confirmation_id": "fake", "expected_draft_revision": 2},
            })
            assert ws.receive_json()["data"]["code"] == "not_ready_for_confirmation"

            # Unconfirmed consent rejected
            ws.send_json({
                "event": "user.consent",
                "session_id": sid,
                "request_id": "r9",
                "data": {"confirmed": False, "revision": rev},
            })
            assert ws.receive_json()["data"]["code"] == "consent_required"

            # Explicit consent succeeds & issues confirmation_id
            ws.send_json({
                "event": "user.consent",
                "session_id": sid,
                "request_id": "r10",
                "data": {"confirmed": True, "revision": rev},
            })
            consent_res = ws.receive_json()
            assert consent_res["event"] == "user.consent_result"
            assert consent_res["data"]["consent_confirmed"] is True
            assert consent_res["data"]["ready_for_review"] is True
            cid = consent_res["data"]["confirmation_id"]
            draft_rev = consent_res["data"]["draft_revision"]
            assert isinstance(cid, str) and len(cid) > 0

            # Explicit submission succeeds and generates local receipt
            ws.send_json({
                "event": "user.confirm",
                "session_id": sid,
                "request_id": "r11",
                "data": {"confirmation_id": cid, "expected_draft_revision": draft_rev},
            })
            conf_res = ws.receive_json()
            assert conf_res["event"] == "form.confirm_result"
            assert conf_res["data"]["outcome"] == "submitted"
            assert conf_res["data"]["reference"] is None
            assert conf_res["data"]["receipt_available"] is True
            receipt_url = conf_res["data"]["receipt_url"]

        import uuid

        reg = client.post(
            "/api/auth/register",
            json={
                "email": f"milestone_{uuid.uuid4().hex[:8]}@test.local",
                "full_name": "Priyanka Mandloi",
                "password": "Password123",
            },
        )
        assert reg.status_code == 200
        receipt_resp = client.get(
            receipt_url,
            headers={"Authorization": f"Bearer {reg.json()['token']}"},
        )
        assert receipt_resp.status_code == 200
        assert "ActionVani Local Demonstration Acknowledgement" in receipt_resp.text
