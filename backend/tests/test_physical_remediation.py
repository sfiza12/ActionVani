"""Regression tests for ActionVani Physical Acceptance Test Remediation."""

from __future__ import annotations

import pytest

from ai.ocr.document_extractor import DocumentInformationExtractor, DocumentType
from app.candidate_resolver import (
    _normalize_canonical_date,
    build_section_candidate_values,
)
from app.profile_store import ProfileStore
from app.session_models import SessionUpdate
from app.session_store import InMemorySessionStore
from app.workflow_commands import parse_workflow_command
from app.workflow_router import WorkflowRouter


def test_canonical_date_normalization_prevents_false_dob_conflicts():
    assert _normalize_canonical_date("14-08-2006") == "2006-08-14"
    assert _normalize_canonical_date("14/08/2006") == "2006-08-14"
    assert _normalize_canonical_date("2006-08-14") == "2006-08-14"
    assert _normalize_canonical_date("14 August 2006") == "2006-08-14"


def test_class10_marksheet_extracts_multiline_dob_not_secretary_date():
    text = (
        "KARNATAKA SECONDARY EDUCATION EXAMINATION BOARD\n"
        "Candidate Name: PRIYA SHARMA\n"
        "14-08-2006\n"
        "Mother's Name: SUNITA SHARMA\n"
        "Date_of Birth\n"
        "Dated: 19-05-2022\n"
        "Secretary\n"
    )
    res = DocumentInformationExtractor().extract(text, [], category_hint="marksheet_10th")
    assert res.extracted_fields["date_of_birth"].value == "14/08/2006"
    assert _normalize_canonical_date(res.extracted_fields["date_of_birth"].value) == "2006-08-14"


def test_low_text_identity_docs_do_not_default_to_aadhaar():
    ext = DocumentInformationExtractor()
    photo = ext.extract("", [], category_hint="identity")
    assert photo.document_type == DocumentType.PHOTOGRAPH

    sig = ext.extract("Priya", [], category_hint="identity")
    assert sig.document_type != DocumentType.AADHAAR


def test_bonafide_course_year_not_placed_in_semester():
    text = (
        "BONAFIDE CERTIFICATE\n"
        "This is to certify that Priya Sharma is a bonafide student of "
        "B.Sc Computer Science studying in Ist Year during 2025-26.\n"
    )
    res = DocumentInformationExtractor().extract(
        text, [], document_type_hint=DocumentType.BONAFIDE_CERTIFICATE
    )
    assert res.extracted_fields["course_year"].value == "Ist Year"
    assert "semester" not in res.extracted_fields


def _seed_verified_doc(
    store: ProfileStore,
    user_id: str,
    filename: str,
    category: str,
    doc_type: str,
    fields: dict[str, str],
) -> dict:
    doc = store.save_uploaded_document(
        user_id=user_id,
        filename=filename,
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category=category,
        extraction={
            "document_type": doc_type,
            "extracted_fields": {
                k: {"value": v, "confidence": 0.95} for k, v in fields.items()
            },
        },
    )
    store.verify_document_fields(
        user_id=user_id,
        document_id=doc["document_id"],
        corrected_fields=fields,
    )
    return doc


def test_bank_fields_excluded_from_profile_fields(tmp_path):
    store = ProfileStore(db_path=tmp_path / "test_profiles.db")
    user = store.register_user(
        email="priya@example.com", password="StrongPass!23", full_name="Priya Sharma"
    )
    _seed_verified_doc(
        store,
        user["user_id"],
        "sample_bank_passbook.pdf",
        "bank_passbook",
        "bank_passbook",
        {
            "bank_name": "State Bank of India",
            "branch_name": "MG Road",
            "account_number": "123456789012",
            "ifsc_code": "SBIN0001234",
            "full_name": "Priya Sharma",
        },
    )
    ctx = store.get_profile_for_scheme(user_id=user["user_id"])
    pfields = ctx["fields"]
    assert "branch_name" not in pfields
    assert "account_number" not in pfields
    assert "ifsc_code" not in pfields
    assert pfields["full_name"]["value"] == "Priya Sharma"


def test_candidate_resolver_conflict_has_friendly_message_and_candidates(
    tmp_path, monkeypatch
):
    store = ProfileStore(db_path=tmp_path / "test_conflict.db")
    user = store.register_user(
        email="priya@example.com", password="StrongPass!23", full_name="Priya Sharma"
    )
    _seed_verified_doc(
        store,
        user["user_id"],
        "sample_Aadhar_card.pdf",
        "identity",
        "aadhaar",
        {"full_name": "Priya Sharma", "dob": "14/08/2006", "gender": "Female"},
    )
    _seed_verified_doc(
        store,
        user["user_id"],
        "sample_class_10_marks_card.pdf",
        "marksheet_10th",
        "marksheet_10th",
        {"full_name": "Priya Sharma", "dob": "2022-05-19"},
    )
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    res = build_section_candidate_values(
        user_id=user["user_id"],
        session_values={},
        section_title="Section A: Personal Information",
    )
    assert res.resolved_values["studentName"] == "Priya Sharma"
    assert res.resolved_values["gender"] == "Female"
    assert len(res.conflicts) == 1
    conflict = res.conflicts[0]
    assert conflict["field"] == "dateOfBirth"
    assert "date of birth" in conflict["message"].lower()
    assert "2006-08-14" in conflict["message"]
    assert "2022-05-19" in conflict["message"]
    assert len(conflict["candidates"]) == 2


@pytest.mark.asyncio
async def test_section_execute_fills_non_conflicting_fields_before_pausing_on_conflict(
    tmp_path, monkeypatch
):
    store = ProfileStore(db_path=tmp_path / "test_partial_fill.db")
    user = store.register_user(
        email="priya@example.com", password="StrongPass!23", full_name="Priya Sharma"
    )
    _seed_verified_doc(
        store,
        user["user_id"],
        "sample_Aadhar_card.pdf",
        "identity",
        "aadhaar",
        {"full_name": "Priya Sharma", "dob": "14/08/2006", "gender": "Female"},
    )
    _seed_verified_doc(
        store,
        user["user_id"],
        "sample_class_10_marks_card.pdf",
        "marksheet_10th",
        "marksheet_10th",
        {"dob": "2022-05-19"},
    )
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    monkeypatch.setattr("app.workflow_router.profile_store", store)

    class _FakeOrch:
        _dom_fields = [{"id": "studentName", "section_context": "Section A: Personal Information"}]
        _completed_sections: list[str] = []
        _pending_question = None
        _section_state = "IDLE"
        _dom_revision = 0

        async def execute_section_step(self, *, values, advance=True):
            assert advance is False
            assert values.get("studentName") == "Priya Sharma"
            assert values.get("gender") == "Female"
            return {
                "success": True,
                "workflow_state": "SECTION_READY",
                "section_title": "Section A: Personal Information",
                "fields": self._dom_fields,
                "filled_fields": ["studentName", "gender"],
                "missing_fields": [],
                "validation_errors": [],
                "advanced": False,
                "completed_sections": [],
            }

    fake_orch = _FakeOrch()
    monkeypatch.setattr("app.workflow_router.get_or_create_orchestrator", lambda sid: fake_orch)

    sstore = InMemorySessionStore()
    sess = await sstore.create_session()
    router = WorkflowRouter(sstore)
    router._session_users[sess.session_id] = user["user_id"]

    resp = await router._handle_section_execute(
        sess.session_id,
        "req_1",
        {"advance": True, "auto_continue": False},
    )
    assert resp["event"] == "section.execute_result"
    data = resp["data"]
    assert data["workflow_state"] == "WAIT_FOR_MISSING_INFORMATION"
    assert data["filled_fields"] == ["studentName", "gender"]
    assert data["pending_question"]["field_key"] == "dateOfBirth"
    assert set(data["pending_question"]["quick_replies"]) == {"2006-08-14", "2022-05-19"}


def test_parse_workflow_command():
    assert parse_workflow_command("Let's start again")["action"] == "restart_application"
    assert parse_workflow_command("start a new conversation")["action"] == "new_conversation"
    assert parse_workflow_command("pause")["action"] == "pause_workflow"
    assert parse_workflow_command("resume")["action"] == "resume_workflow"
    assert parse_workflow_command("cancel application")["action"] == "cancel_application"
    assert parse_workflow_command("refresh status")["action"] == "refresh_status"
    assert parse_workflow_command("what is missing")["action"] == "summarize_missing"
    assert parse_workflow_command("use my uploaded documents")["action"] == "use_uploaded_docs"
    assert parse_workflow_command("My name is Priya Sharma") is None


@pytest.mark.asyncio
async def test_workflow_control_restart_preserves_profile_and_documents(
    tmp_path, monkeypatch
):
    store = ProfileStore(db_path=tmp_path / "test_ctrl.db")
    user = store.register_user(
        email="priya@example.com", password="StrongPass!23", full_name="Priya Sharma"
    )
    _seed_verified_doc(
        store,
        user["user_id"],
        "aadhaar.pdf",
        "identity",
        "aadhaar",
        {"full_name": "Priya Sharma"},
    )
    monkeypatch.setattr("app.workflow_router.profile_store", store)

    sstore = InMemorySessionStore()
    sess = await sstore.create_session()
    await sstore.update_session(
        sess.session_id,
        SessionUpdate(application_draft_patch={"foo": "bar"}),
        expected_revision=sess.revision,
    )
    router = WorkflowRouter(sstore)
    router._session_users[sess.session_id] = user["user_id"]
    router._citizen_info[sess.session_id] = {"studentName": "Priya Sharma"}

    prompt_resp = await router._handle_workflow_control(
        sess.session_id, "r1", {"action": "restart_application", "confirm": False}
    )
    assert prompt_resp["data"]["confirmation_required"] is True

    confirm_resp = await router._handle_workflow_control(
        sess.session_id, "r2", {"action": "restart_application", "confirm": True}
    )
    assert confirm_resp["data"]["confirmation_required"] is False
    assert confirm_resp["data"]["workflow_state"] == "IDLE"
    assert router._citizen_info.get(sess.session_id) is None
    updated_sess = await sstore.get_session(sess.session_id)
    assert updated_sess.application_draft.get("foo") is None
    # Documents & profile preserved
    assert len(store.list_documents(user["user_id"])) == 1
