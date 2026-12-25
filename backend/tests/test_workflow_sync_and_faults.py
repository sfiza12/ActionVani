"""WebSocket workflow synchronization, fault-injection, and conflict-to-Section-B tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.profile_store import ProfileStore
from app.semantic_engine import resolve_section_fields
from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SAMPLE_DOCS = _REPO_ROOT / "sample documents"


def test_websocket_state_sync_returns_authoritative_state(tmp_path: Path, monkeypatch) -> None:
    store = ProfileStore(db_path=tmp_path / "ws.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    u = store.register_user(email="sync@example.com", password="Password123!", full_name="Sync User")

    client = TestClient(app)
    with client.websocket_connect("/ws/session") as ws:
        ws.send_json(
            {
                "event": "session.start",
                "session_id": "client-init",
                "request_id": "start-1",
                "data": {},
            }
        )
        ready = ws.receive_json()
        assert ready["event"] == "session.ready"
        sid = ready["session_id"]

        ws.send_json(
            {
                "event": "workflow.state_sync",
                "session_id": sid,
                "request_id": "req-sync-1",
                "data": {"auth_token": u["token"]},
            }
        )
        res = ws.receive_json()
        assert res["event"] == "workflow.state_result"
        assert res["request_id"] == "req-sync-1"
        assert res["data"]["success"] is True
        assert "workflow_seq" in res["data"]


def test_conflict_answer_persists_and_delivers_section_b_pending_question(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(db_path=tmp_path / "c.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    monkeypatch.setattr("app.semantic_engine.profile_store", store)

    u = store.register_user(email="priya.sync@example.com", password="Password123!", full_name="Priya Sharma")

    async def _run() -> tuple[dict, dict]:
        sstore = InMemorySessionStore()
        st = await sstore.create_session()
        sid = st.session_id
        router = WorkflowRouter(sstore)
        router._session_users[sid] = u["user_id"]

        mock_orch = MagicMock()
        mock_orch.session_id = sid
        mock_orch._dom_fields = []
        mock_orch._completed_sections = []
        mock_orch._section_state = "WAIT_FOR_MISSING_INFORMATION"
        mock_orch._pending_question = {
            "question_id": "q_conflict_fatherName",
            "section_title": "Section A: Personal Information",
            "field_key": "fatherName",
            "label": "Father's Name",
            "type": "text",
            "quick_replies": ["Ramesh Sharma", "RAMESA SHARMA"],
            "conflict": {"field": "fatherName"},
        }
        mock_orch.resume_pending_question = AsyncMock(
            return_value={
                "success": True,
                "workflow_state": "SECTION_ADVANCED",
                "section_title": "Section B: Address and Contact Information",
                "completed_sections": ["Section A: Personal Information"],
                "fields": [],
                "filled_fields": ["fatherName"],
                "missing_fields": [],
                "validation_errors": [],
                "advanced": True,
            }
        )
        sec_b_pq = {
            "question_id": "q_2_commTaluk",
            "section_title": "Section B: Address and Contact Information",
            "field_key": "commTaluk",
            "label": "Taluk / Tehsil*",
            "type": "text",
            "quick_replies": [],
        }
        mock_orch.execute_section_step = AsyncMock(
            return_value={
                "success": True,
                "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                "section_title": "Section B: Address and Contact Information",
                "completed_sections": ["Section A: Personal Information"],
                "portal_message": "Could you please tell me your taluk / tehsil?",
                "pending_question": sec_b_pq,
                "fields": [],
                "filled_fields": ["commHouseNumber", "commStreet"],
                "missing_fields": ["commTaluk"],
                "validation_errors": [],
                "advanced": False,
            }
        )
        with patch("app.workflow_router.get_or_create_orchestrator", return_value=mock_orch):
            ans_res = await router._handle_section_answer(
                sid,
                "req-ans-1",
                {
                    "question_id": "q_conflict_fatherName",
                    "value": "Ramesh Sharma",
                    "auto_continue": True,
                    "auth_token": u["token"],
                },
            )
            mock_orch._pending_question = sec_b_pq
            sync_res = await router._handle_workflow_state_sync(
                sid,
                "req-sync-after",
                {"auth_token": u["token"]},
            )
            updated_sess = await sstore.get_session(sid)
            assert updated_sess.application_draft.get("fatherName") == "Ramesh Sharma"
            return ans_res, sync_res

    ans_res, sync_res = asyncio.run(_run())
    assert ans_res["event"] == "section.execute_result"
    assert ans_res["data"]["section_title"] == "Section B: Address and Contact Information"
    assert ans_res["data"]["workflow_state"] == "WAIT_FOR_MISSING_INFORMATION"
    assert ans_res["data"]["pending_question"]["field_key"] == "commTaluk"
    assert ans_res["data"]["workflow_seq"] >= 1

    assert sync_res["event"] == "workflow.state_result"
    assert sync_res["data"]["section_title"] == "Section B: Address and Contact Information"
    assert sync_res["data"]["pending_question"]["field_key"] == "commTaluk"


def test_stale_aadhaar_without_pin_recovers_pin_candidate_on_demand(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(db_path=tmp_path / "pin.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    u = store.register_user(email="pin.rec@example.com", password="Password123!", full_name="Priya Sharma")
    uid = u["user_id"]
    aadhaar_bytes = (_SAMPLE_DOCS / "sample Aadhar card.pdf").read_bytes()
    saved = store.save_uploaded_document(
        user_id=uid,
        filename="sample Aadhar card.pdf",
        mime_type="application/pdf",
        raw_bytes=aadhaar_bytes,
        category="identity",
        extraction={
            "document_type": "aadhaar",
            "extracted_fields": {
                "full_name": {"value": "Priya Sharma"},
                "address": {"value": "Priya Sharma, #42, 3rd Cross, Vijayanagar 2nd, Stage,, Bengaluru; Bengaluru Urban; Karnataka"},
            },
        },
    )
    store.verify_document_fields(
        user_id=uid,
        document_id=saved["document_id"],
        corrected_fields={
            "full_name": "Priya Sharma",
            "address": "Priya Sharma, #42, 3rd Cross, Vijayanagar 2nd, Stage,, Bengaluru; Bengaluru Urban; Karnataka",
        },
    )

    dom_fields = [
        {
            "id": "commPinCode",
            "name": "commPinCode",
            "type": "text",
            "tag": "input",
            "label": "PIN Code*",
            "required": True,
            "visible": True,
            "has_value": False,
            "options": [],
            "constraints": {"max_length": "6"},
        }
    ]
    plan = resolve_section_fields(
        user_id=uid,
        dom_fields=dom_fields,
        session_values={},
        section_title="Section B: Address and Contact Information",
    )
    assert "commPinCode" in plan.unverified_candidates
    assert plan.unverified_candidates["commPinCode"][0]["value"] == "560040"
