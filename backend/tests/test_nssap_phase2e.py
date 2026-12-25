from __future__ import annotations

from pathlib import Path
import pytest

from app.document_matcher import (
    classify_vault_document_slot,
    is_slot_required,
    match_documents_to_slots,
)
from app.session_store import InMemorySessionStore
from app.workflow_orchestrator import WorkflowOrchestrator
from app.workflow_router import WorkflowRouter


def test_classify_vault_document_distinguishes_10th_and_12th_marksheets() -> None:
    tenth = {"document_id": "d1", "document_type": "marksheet", "filename": "class_10_sslc_marksheet.pdf", "fields": {"course_class": "10th"}}
    twelfth = {"document_id": "d2", "document_type": "marksheet", "filename": "12th_hsc_marksheet.pdf", "fields": {"course_class": "12th"}}
    generic = {"document_id": "d3", "document_type": "marksheet", "filename": "marksheet.pdf", "fields": {}}

    assert classify_vault_document_slot(tenth) == ("tenthMarksheet", False)
    assert classify_vault_document_slot(twelfth) == ("twelfthMarksheet", False)
    assert classify_vault_document_slot(generic) == (None, True)


def test_conditional_caste_and_disability_requirements() -> None:
    assert is_slot_required("casteCertificate", dom_required=False, session_values={"category": "General"}) is False
    assert is_slot_required("casteCertificate", dom_required=False, session_values={"category": "OBC"}) is True
    assert is_slot_required("disabilityCertificate", dom_required=False, session_values={"disabilityStatus": "No"}) is False
    assert is_slot_required("disabilityCertificate", dom_required=False, session_values={"disabilityStatus": "Yes"}) is True


def test_match_documents_to_slots_matches_valid_and_reports_missing(tmp_path: Path) -> None:
    photo = tmp_path / "student_photo.jpg"
    photo.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 100)
    tenth = tmp_path / "10th_marksheet.pdf"
    tenth.write_bytes(b"%PDF-1.4\n10th")
    passbook = tmp_path / "bank_passbook.pdf"
    passbook.write_bytes(b"%PDF-1.4\npassbook")

    files = {"d_photo": photo, "d_10": tenth, "d_bank": passbook}
    docs = [
        {"document_id": "d_photo", "document_type": "photograph", "category": "identity", "filename": "student_photo.jpg", "fields": {}},
        {"document_id": "d_10", "document_type": "10th_marksheet", "category": "academic", "filename": "10th_marksheet.pdf", "fields": {}},
        {"document_id": "d_bank", "document_type": "bank_passbook", "category": "bank", "filename": "bank_passbook.pdf", "fields": {}},
    ]
    slots = [
        {"slot_key": "photograph", "selector": "#doc_upload_photograph", "label": "1. Student Photograph", "accept": ".jpg,.jpeg,.png", "max_size_kb": 500, "required": True, "attached": False},
        {"slot_key": "tenthMarksheet", "selector": "#doc_upload_tenthMarksheet", "label": "3. 10th Marksheet", "accept": ".pdf,.jpg,.jpeg,.png", "max_size_kb": 2048, "required": True, "attached": False},
        {"slot_key": "twelfthMarksheet", "selector": "#doc_upload_twelfthMarksheet", "label": "4. 12th Marksheet", "accept": ".pdf,.jpg,.jpeg,.png", "max_size_kb": 2048, "required": True, "attached": False},
        {"slot_key": "casteCertificate", "selector": "#doc_upload_casteCertificate", "label": "6. Caste Certificate", "accept": ".pdf,.jpg,.jpeg,.png", "max_size_kb": 2048, "required": False, "attached": False},
        {"slot_key": "bankPassbook", "selector": "#doc_upload_bankPassbook", "label": "10. Bank Passbook", "accept": ".pdf,.jpg,.jpeg,.png", "max_size_kb": 2048, "required": True, "attached": False},
    ]

    plan = match_documents_to_slots(
        slots=slots,
        documents=docs,
        file_path_resolver=lambda doc_id: files.get(doc_id),
        session_values={"category": "General", "disabilityStatus": "No"},
    )
    assert [m.slot_key for m in plan.matched] == ["photograph", "tenthMarksheet", "bankPassbook"]
    assert [m.slot_key for m in plan.missing] == ["twelfthMarksheet"]
    assert "casteCertificate" in plan.skipped_conditional


@pytest.mark.asyncio
async def test_router_documents_execute_requires_auth_and_returns_missing_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = InMemorySessionStore()
    state = await store.create_session()
    router = WorkflowRouter(store)

    # Unauthenticated request must fail
    unauth = await router._handle_documents_execute(state.session_id, "r1", {})
    assert unauth["event"] == "error"
    assert unauth["data"]["code"] == "unauthorized"

    # Authenticated request delegates to orchestrator
    router._session_users[state.session_id] = "user-2e"
    orch = WorkflowOrchestrator(state.session_id)

    async def _fake_exec(*, user_id: str, session_values: dict):
        assert user_id == "user-2e"
        return {
            "success": True,
            "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
            "portal_message": "Please upload your 12th Marksheet so I can attach it to your application.",
            "matched_uploads": [{"slot_key": "tenthMarksheet", "document_id": "d10", "filename": "10th.pdf", "acknowledged": True}],
            "missing_documents": [{"slot_key": "twelfthMarksheet", "label": "4. 12th Marksheet"}],
            "ambiguous_documents": [],
            "pending_document": {"slot_key": "twelfthMarksheet", "label": "4. 12th Marksheet", "ambiguous": False},
        }

    monkeypatch.setattr(orch, "execute_document_uploads", _fake_exec)
    import app.workflow_router as wr

    monkeypatch.setattr(
        wr,
        "get_or_create_orchestrator",
        lambda sid: orch if sid == state.session_id else WorkflowOrchestrator(sid),
    )

    resp = await router._handle_documents_execute(state.session_id, "r2", {})
    assert resp["event"] == "documents.execute_result"
    assert resp["data"]["workflow_state"] == "WAIT_FOR_MISSING_DOCUMENT"
    assert resp["data"]["documents_uploaded"] == 1
    assert resp["data"]["pending_document"]["slot_key"] == "twelfthMarksheet"
