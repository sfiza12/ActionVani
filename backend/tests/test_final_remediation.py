"""Targeted regression tests for ActionVani Critical Final Functional Remediation."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ai.ocr.service import extract_document_information
from app.candidate_resolver import (
    build_section_candidate_values,
    decompose_address,
    resolve_pending_field_from_documents,
)
from app.conversational_reasoner import ReasoningContext, conversational_reasoner
from app.profile_store import ProfileStore
from app.session_store import InMemorySessionStore
from app.workflow_commands import parse_workflow_command
from app.workflow_orchestrator import WorkflowOrchestrator
from app.workflow_router import WorkflowRouter

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SAMPLE_DOCS = _REPO_ROOT / "sample documents"


def test_class10_and_class12_extraction_identifiers_and_noise_cleanup() -> None:
    c10 = extract_document_information(str(_SAMPLE_DOCS / "sample class 10 marks card.pdf"))
    f10 = {k: v["value"] for k, v in (c10.get("extracted_fields") or {}).items()}
    assert f10.get("roll_number") == "20220845192"
    assert f10.get("registration_number") == "20220845192"
    assert f10.get("total_marks") == "579"
    assert f10.get("max_marks") == "625"
    assert f10.get("year_of_passing") == "2022"

    c12 = extract_document_information(str(_SAMPLE_DOCS / "sample class 12 marks card.pdf"))
    f12 = {k: v["value"] for k, v in (c12.get("extracted_fields") or {}).items()}
    assert f12.get("roll_number") == "20249203258"
    assert f12.get("registration_number") == "20249203258"
    assert f12.get("mother_name") == "SUNITA SHARMA"
    assert f12.get("percentage") == "85.33%"
    assert "RNATA" not in f12.get("school_name", "")


def test_bank_passbook_and_caste_income_extraction() -> None:
    bank = extract_document_information(str(_SAMPLE_DOCS / "sample bank passbook.pdf"))
    fb = {k: v["value"] for k, v in (bank.get("extracted_fields") or {}).items()}
    assert fb.get("bank_name") == "State Bank of India"
    assert fb.get("branch_name") == "VIJAYANAGAR BRANCH"
    assert fb.get("ifsc_code") == "SBIN0004128"
    assert fb.get("account_holder_name") == "PRIYA SHARMA"
    assert "Proorquersed" not in fb.get("branch_name", "")

    caste = extract_document_information(str(_SAMPLE_DOCS / "sample income and caste certificate.pdf"))
    fc = {k: v["value"] for k, v in (caste.get("extracted_fields") or {}).items()}
    assert fc.get("certificate_number") == "RD0038291048995"
    assert fc.get("caste_category") == "2A"
    assert fc.get("annual_income") == "96000"
    assert fc.get("date_of_issue") == "12/06/2026"
    assert fc.get("issuing_authority") == "Tahsildar"


def test_contextual_isolation_and_on_demand_resolution(tmp_path: Path, monkeypatch) -> None:
    store = ProfileStore(db_path=str(tmp_path / "profile.db"))
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    u = store.register_user(email="priya@example.com", password="Password123!", full_name="Priya Sharma")
    uid = u["user_id"]

    d10 = store.save_uploaded_document(
        user_id=uid,
        filename="sample class 10 marks card.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="marks_card",
        extraction={
            "document_type": "marks_card",
            "extracted_fields": {
                "full_name": {"value": "PRIYA SHARMA", "verified": True},
                "board_university": {"value": "Karnataka Secondary Education Examination Board", "verified": True},
                "roll_number": {"value": "20220845192", "verified": True},
                "total_marks": {"value": "579", "verified": True},
                "max_marks": {"value": "625", "verified": True},
            },
        },
    )
    store.verify_document_fields(
        user_id=uid,
        document_id=d10["document_id"],
        corrected_fields={
            "full_name": "PRIYA SHARMA",
            "board_university": "Karnataka Secondary Education Examination Board",
            "roll_number": "20220845192",
            "total_marks": "579",
            "max_marks": "625",
        },
    )

    d12 = store.save_uploaded_document(
        user_id=uid,
        filename="sample class 12 marks card.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="marks_card",
        extraction={
            "document_type": "marks_card",
            "extracted_fields": {
                "full_name": {"value": "PRIYA SHARMA", "verified": True},
                "board_university": {"value": "Karnataka School Examination and Assessment Board", "verified": True},
                "roll_number": {"value": "20249203258", "verified": True},
                "total_marks": {"value": "512", "verified": True},
                "max_marks": {"value": "600", "verified": True},
            },
        },
    )
    store.verify_document_fields(
        user_id=uid,
        document_id=d12["document_id"],
        corrected_fields={
            "full_name": "PRIYA SHARMA",
            "board_university": "Karnataka School Examination and Assessment Board",
            "roll_number": "20249203258",
            "total_marks": "512",
            "max_marks": "600",
        },
    )

    r10 = build_section_candidate_values(
        user_id=uid, session_values={}, section_title="Section D: Class 10 Academic Details"
    )
    assert r10.resolved_values.get("tenthRollNumber") == "20220845192"
    assert r10.resolved_values.get("tenthPercentage") == "92.64"

    r12 = build_section_candidate_values(
        user_id=uid, session_values={}, section_title="Section E: Class 12 Academic Details"
    )
    assert r12.resolved_values.get("twelfthRollNumber") == "20249203258"
    assert r12.resolved_values.get("twelfthPercentage") == "85.33"

    assert (
        resolve_pending_field_from_documents(
            user_id=uid,
            pending_field="tenthRollNumber",
            section_title="Section D: Class 10 Academic Details",
        )
        == "20220845192"
    )
    assert (
        resolve_pending_field_from_documents(
            user_id=uid,
            pending_field="twelfthRollNumber",
            section_title="Section E: Class 12 Academic Details",
        )
        == "20249203258"
    )


def test_full_address_decomposition() -> None:
    parts = decompose_address(
        "Priya Sharma, #42, 3rd Cross, Vijayanagar 2nd Stage, Bengaluru, Bengaluru Urban, Karnataka, 560040",
        applicant_name="Priya Sharma",
    )
    assert parts.get("commHouseNumber") == "42"
    assert parts.get("commPinCode") == "560040"
    assert parts.get("commState") == "Karnataka"
    assert "Vijayanagar" in parts.get("commStreet", "")


def test_natural_workflow_commands_and_reasoner_routing() -> None:
    assert parse_workflow_command("Continue from where you stopped")["action"] == "resume_workflow"
    assert parse_workflow_command("Check my documents again")["action"] == "use_uploaded_docs"
    assert parse_workflow_command("I have completed the bank details manually")["action"] == "check_manual_banking"

    dec = conversational_reasoner.reason(
        ReasoningContext(
            user_message="Continue from where you stopped",
            workflow_phase="WAIT_FOR_MISSING_INFORMATION",
            pending_field="tenthRollNumber",
        )
    )
    assert dec.action == "resume_workflow"


def test_stale_pending_question_recovers_without_error() -> None:
    async def _run() -> dict:
        store = InMemorySessionStore()
        state = await store.create_session()
        sid = state.session_id
        router = WorkflowRouter(store)
        router._session_users[sid] = "user-1"
        mock_orch = MagicMock()
        mock_orch._pending_question = None
        mock_orch._browser_manager = object()
        mock_orch._section_state = "WAIT_FOR_BANK_DETAILS"
        mock_orch._dom_fields = []
        mock_orch._completed_sections = ["Section A"]
        mock_orch.resume_existing_portal_application = AsyncMock(
            return_value={"requires_login": False, "portal_state": "application_form"}
        )
        mock_orch.resume_active_workflow = AsyncMock(
            return_value={
                "success": True,
                "workflow_state": "DOCUMENTS_READY",
                "section_title": "Section I: Document Upload",
                "portal_message": "Section I documents attached.",
                "fields": [],
                "filled_fields": [],
                "missing_fields": [],
                "validation_errors": [],
                "advanced": True,
                "completed_sections": ["Section A", "Section H: Bank Account Details"],
            }
        )
        with patch("app.workflow_router.get_or_create_orchestrator", return_value=mock_orch):
            return await router._handle_section_answer(
                sid,
                "req-1",
                {"question_id": "stale_q", "value": "Continue from where you stopped"},
            )

    out = asyncio.run(_run())
    assert out["event"] == "section.execute_result"
    assert out["data"]["workflow_state"] == "DOCUMENTS_READY"
    assert "No matching pending question" not in str(out)


def test_prepare_portal_upload_converts_pdf_photo_and_signature_to_jpg() -> None:
    orch = WorkflowOrchestrator("sess-img")
    for fname, limit in (("sample student photograph.pdf", 500), ("sample signature.pdf", 300)):
        src = str(_SAMPLE_DOCS / fname)
        out = orch._prepare_portal_upload_path(
            src,
            accept=".jpg,.jpeg,.png",
            max_size_kb=limit,
            slot_key="photograph" if "photo" in fname else "signature",
        )
        out_p = Path(out)
        assert out_p.is_file()
        assert out_p.suffix.lower() == ".jpg"
        assert out_p.stat().st_size <= limit * 1024


@pytest.mark.parametrize(
    ("text", "expected_roll", "expected_reg"),
    [
        (
            "CENTRAL BOARD OF SECONDARY EDUCATION\n"
            "Secondary School Examination (Class X) Marks Statement\n"
            "Roll No.: 20219988776\nYear: 2021\n",
            "20219988776",
            "20219988776",
        ),
        (
            "STATE BOARD OF SECONDARY EDUCATION\n"
            "Class X Marks Card\n"
            "Roll Number: 004512\nYear: 2022\n",
            "004512",
            "004512",
        ),
        (
            "MAHARASHTRA STATE BOARD\n"
            "Higher Secondary Certificate Examination (Class XII) Marks Statement\n"
            "Seat No: MH24CS0091\nYear: 2024\n",
            "MH24CS0091",
            "MH24CS0091",
        ),
        (
            "UNIVERSITY EXAMINATIONS\n"
            "Class XII Marks Statement\n"
            "Registration No.: 123456789012\n"
            "Roll No.: 998877\nYear: 2024\n",
            "998877",
            "123456789012",
        ),
    ],
)
def test_variable_length_and_alphanumeric_roll_and_registration_numbers(
    text: str, expected_roll: str, expected_reg: str
) -> None:
    from ai.ocr.document_extractor import document_extractor

    res = document_extractor.extract(full_text=text, text_blocks=[])
    assert res.extracted_fields["roll_number"].value == expected_roll
    assert res.extracted_fields["registration_number"].value == expected_reg

