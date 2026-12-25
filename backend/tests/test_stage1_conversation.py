"""Stage 1 multi-turn conversational intelligence and state management tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.nl_extractor import extract_conversational_fields


def test_nl_extractor_handles_multi_field_out_of_order_corrections_and_uncertainty() -> None:
    multi = extract_conversational_fields("I'm female and my DOB is 23 April 2002.")
    assert multi["sensitive"] is False
    assert multi["fields"] == {"dob": "2002-04-23", "gender": "female"}

    corr = extract_conversational_fields("Correction: my name is Asha R. Rao.")
    assert corr["fields"] == {"name": "Asha R. Rao"}

    uncertain = extract_conversational_fields("Maybe later on 31 February 2002")
    assert uncertain["fields"] == {}
    assert uncertain["clarification_message"] is not None

    sensitive = extract_conversational_fields("My Aadhaar is 1234 5678 9012")
    assert sensitive["sensitive"] is True
    assert sensitive["fields"] == {}


def test_websocket_multi_turn_scholarship_conversation_and_correction() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            ws.send_json({
                "event": "session.start",
                "session_id": "client-placeholder",
                "request_id": "req-0",
                "data": {},
            })
            ready = ws.receive_json()
            assert ready["event"] == "session.ready"
            sid = ready["session_id"]
            rev = ready["data"]["revision"]

            # 1. Initial service classification
            ws.send_json({
                "event": "intent.classify",
                "session_id": sid,
                "request_id": "req-1",
                "data": {"transcript": "I want to apply for an SSP scholarship"},
            })
            intent_res = ws.receive_json()
            assert intent_res["event"] == "intent.classify_result"
            assert intent_res["data"]["intent"] == "scholarship_application"
            assert intent_res["data"]["target_scheme"] == "ssp"

            # 2. Natural-language name answer -> navigate -> extract -> fill
            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "req-2",
                "data": {"text": "My name is Asha Rao.", "revision": rev, "pending_field": "name"},
            })
            sub1 = ws.receive_json()
            assert sub1["event"] == "user.text.submit_result"
            assert sub1["session_id"] == sid
            assert sub1["data"]["revision"] == 1
            assert sub1["data"]["draft_revision"] == 1
            assert sub1["data"]["draft_fields"] == {"name": "Asha Rao"}
            rev = sub1["data"]["revision"]

            ws.send_json({"event": "form.navigate", "session_id": sid, "request_id": "req-3", "data": {}})
            assert ws.receive_json()["data"]["success"] is True

            ws.send_json({"event": "form.extract", "session_id": sid, "request_id": "req-4", "data": {}})
            assert ws.receive_json()["data"]["success"] is True

            ws.send_json({"event": "form.fill", "session_id": sid, "request_id": "req-5", "data": {}})
            fill1 = ws.receive_json()["data"]
            assert fill1["pending_field"] == "dob"
            assert "date of birth" in fill1["next_question"].lower()
            assert "name" in fill1["next_question"].lower()

            # 3. Natural-language DOB answer -> fill
            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "req-6",
                "data": {"text": "I was born on 23 April 2002.", "revision": rev, "pending_field": "dob"},
            })
            sub2 = ws.receive_json()
            assert sub2["data"]["revision"] == 2
            assert sub2["data"]["draft_revision"] == 2
            assert sub2["data"]["draft_fields"] == {"name": "Asha Rao", "dob": "2002-04-23"}
            rev = sub2["data"]["revision"]

            ws.send_json({"event": "form.fill", "session_id": sid, "request_id": "req-7", "data": {}})
            fill2 = ws.receive_json()["data"]
            assert fill2["pending_field"] == "gender"
            assert "gender" in fill2["next_question"].lower()

            # 4. Uncertain answer must NOT overwrite draft
            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "req-8",
                "data": {"text": "I am not sure", "revision": rev, "pending_field": "gender"},
            })
            uncertain_res = ws.receive_json()
            assert uncertain_res["data"]["clarification_required"] is True
            assert uncertain_res["data"]["draft_changed"] is False
            assert uncertain_res["data"]["revision"] == rev

            # 5. Natural-language gender answer -> fill
            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "req-9",
                "data": {"text": "I am female.", "revision": rev, "pending_field": "gender"},
            })
            sub3 = ws.receive_json()
            assert sub3["data"]["revision"] == 3
            assert sub3["data"]["draft_fields"] == {
                "name": "Asha Rao",
                "dob": "2002-04-23",
                "gender": "female",
            }
            rev = sub3["data"]["revision"]

            ws.send_json({"event": "form.fill", "session_id": sid, "request_id": "req-10", "data": {}})
            fill3 = ws.receive_json()["data"]
            assert fill3["missing_fields"] == []
            assert fill3["manual_review_fields"] == ["consent_or_manual_control"]
            assert fill3["ready_for_review"] is False

            # 6. Correction of existing field preserves dob & gender
            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "req-11",
                "data": {"text": "Correction: my name is Asha R. Rao.", "revision": rev},
            })
            sub4 = ws.receive_json()
            assert sub4["data"]["revision"] == 4
            assert sub4["data"]["draft_fields"] == {
                "name": "Asha R. Rao",
                "dob": "2002-04-23",
                "gender": "female",
            }


def test_websocket_out_of_order_multi_field_single_message() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            ws.send_json({"event": "session.start", "session_id": "c", "request_id": "r0", "data": {}})
            ready = ws.receive_json()
            sid = ready["session_id"]
            rev = ready["data"]["revision"]

            ws.send_json({
                "event": "user.text.submit",
                "session_id": sid,
                "request_id": "r1",
                "data": {"text": "I'm female and my DOB is 23 April 2002.", "revision": rev},
            })
            sub1 = ws.receive_json()
            assert sub1["data"]["draft_fields"] == {"dob": "2002-04-23", "gender": "female"}

            ws.send_json({"event": "form.navigate", "session_id": sid, "request_id": "r2", "data": {}})
            ws.receive_json()
            ws.send_json({"event": "form.extract", "session_id": sid, "request_id": "r3", "data": {}})
            ws.receive_json()
            ws.send_json({"event": "form.fill", "session_id": sid, "request_id": "r4", "data": {}})
            fill = ws.receive_json()["data"]
            assert fill["missing_fields"] == ["name"]
            assert fill["pending_field"] == "name"
            assert "full name" in fill["next_question"].lower()
