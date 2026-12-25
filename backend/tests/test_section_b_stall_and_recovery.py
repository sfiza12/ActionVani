"""Regression & live E2E tests for Section A->B transition, Start from Scratch, and LLM timeout recovery."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch
import urllib.request
import uuid

import pytest

from ai.ocr.service import extract_document_information
from app.profile_store import ProfileStore
from app.semantic_engine import invalidate_semantic_cache, resolve_section_fields
from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SAMPLE_DOCS = _REPO_ROOT / "sample documents"


def _nssap_reachable() -> bool:
    try:
        with urllib.request.urlopen("http://localhost:3000", timeout=2) as resp:
            return resp.status < 500
    except Exception:
        return False


def test_llm_timeout_falls_back_cleanly_without_stall(tmp_path: Path, monkeypatch) -> None:
    invalidate_semantic_cache()
    monkeypatch.setenv("ACTIONVANI_CONVERSATIONAL_LLM", "1")
    store = ProfileStore(db_path=tmp_path / "t.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    u = store.register_user(email="llm.timeout@example.com", password="Password123!", full_name="Test User")
    uid = u["user_id"]
    doc = store.save_uploaded_document(
        user_id=uid,
        filename="aadhaar.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="identity",
        extraction={"document_type": "aadhaar", "extracted_fields": {"full_name": {"value": "Test User"}}},
    )
    store.verify_document_fields(user_id=uid, document_id=doc["document_id"], corrected_fields={"full_name": "Test User"})

    dom_fields = [
        {
            "id": "unfamiliarCustomField",
            "name": "unfamiliarCustomField",
            "type": "text",
            "tag": "input",
            "label": "Unfamiliar Custom Field*",
            "required": True,
            "visible": True,
            "has_value": False,
            "options": [],
            "constraints": {},
        }
    ]
    with patch("backend.ai.reasoning.llm_client.OllamaClient.generate_json", side_effect=TimeoutError("Ollama timed out")):
        plan = resolve_section_fields(
            user_id=uid,
            dom_fields=dom_fields,
            session_values={},
            section_title="Section A: Personal Information",
        )
    assert plan.decisions[0].status == "missing"
    assert plan.decisions[0].question_reason == "Required information is genuinely absent."


@pytest.mark.skipif(not _nssap_reachable(), reason="NSSAP localhost:3000 is not running")
def test_live_start_from_scratch_advances_into_section_b_and_fills_aadhaar_address(
    tmp_path: Path, monkeypatch
) -> None:
    """Reproduce exact physical test: Start from Scratch completes Section A and auto-fills Section B from Aadhaar."""
    monkeypatch.setenv("ACTIONVANI_DEMO_MODE", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")
    monkeypatch.setenv("ACTIONVANI_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_PLAYWRIGHT_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "0")

    store = ProfileStore(db_path=tmp_path / "live_b.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.workflow_orchestrator.profile_store", store)

    uniq = uuid.uuid4().hex[:8]
    user = store.register_user(
        email=f"priya.scratch.{uniq}@example.com",
        password="Password123!",
        full_name="Priya Sharma",
    )
    uid = user["user_id"]
    token = user["token"]

    aadhaar_path = _SAMPLE_DOCS / "sample Aadhar card.pdf"
    ext = extract_document_information(str(aadhaar_path), category_hint="identity")
    saved = store.save_uploaded_document(
        user_id=uid,
        filename=aadhaar_path.name,
        mime_type="application/pdf",
        raw_bytes=aadhaar_path.read_bytes(),
        category="identity",
        extraction=ext,
    )
    store.verify_document_fields(
        user_id=uid,
        document_id=saved["document_id"],
        corrected_fields={
            "full_name": ext["extracted_fields"]["full_name"]["value"],
            "dob": ext["extracted_fields"]["date_of_birth"]["value"],
            "gender": ext["extracted_fields"]["gender"]["value"],
            "address": ext["extracted_fields"]["address"]["value"],
        },
    )

    store.update_profile_fields(
        user_id=uid,
        updates={
            "nationality": "Indian",
            "religion": "Hindu",
            "category": "OBC",
            "caste_category": "OBC",
            "caste_name": "Kuruba",
            "marital_status": "Single",
            "disability_status": "No",
            "father_name": "Ramesh Sharma",
            "mother_name": "Sunita Sharma",
            "annual_income": "96000",
            "domicile_state": "Karnataka",
        },
    )

    async def _run() -> dict:
        sstore = InMemorySessionStore()
        st = await sstore.create_session()
        sid = st.session_id
        router = WorkflowRouter(sstore)

        await router._handle_form_navigate(sid, "n1", {"target_portal": "nssap", "auth_token": token}, note="")
        reg = await router._handle_portal_register(
            sid, "r1",
            {
                "auth_token": token,
                "full_name": "Priya Sharma",
                "username": f"priya.{uniq}",
                "email": f"priya.scratch.{uniq}@example.com",
                "mobile": "9876543210",
                "password": "Password123!",
            },
        )
        assert reg["data"]["success"] is True

        # Trigger Start from Scratch (restart_application)
        res = await router._handle_workflow_control(
            sid,
            "ctrl1",
            {"action": "restart_application", "confirm": True, "auth_token": token},
        )
        # Answer any remaining non-Aadhaar Section A question (e.g. casteCommunity)
        for step in range(5):
            if "Section B" in str(res["data"].get("section_title") or ""):
                break
            pq = res["data"].get("pending_question")
            if not pq:
                break
            fk = pq.get("field_key")
            ans = "Kuruba" if fk == "casteCommunity" else "Yes"
            res = await router._handle_section_answer(
                sid,
                f"ans-{step}",
                {"question_id": pq["question_id"], "value": ans, "auto_continue": True, "auth_token": token},
            )
        return res["data"]

    out = asyncio.run(_run())
    # Must NOT stall on SECTION_ADVANCED; must already be in Section B!
    assert out["workflow_state"] != "SECTION_ADVANCED"
    assert "Section B" in str(out.get("section_title") or ""), f"Stopped at {out.get('pending_question')} | msg={out.get('portal_message')}"
    assert out["workflow_state"] == "WAIT_FOR_MISSING_INFORMATION"
    # Communication address fields from Aadhaar must already be populated (e.g. commHouseNumber, commStreet, commPinCode)
    field_map = {f["id"]: f["has_value"] for f in (out.get("fields") or []) if f.get("id")}
    assert field_map.get("commHouseNumber") is True
    assert field_map.get("commStreet") is True
    assert field_map.get("commVillageCity") is True
    assert field_map.get("commDistrict") is True
    assert field_map.get("commState") is True
    assert field_map.get("commPinCode") is True
