"""Phase 4 regression tests: semantic input, dialogue state, reasoner, doc reprocessing, portal linking."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ai.ocr.document_extractor import DocumentInformationExtractor, DocumentType
from app.conversational_reasoner import (
    ConversationalReasoner,
    ReasoningContext,
    ReasoningDecision,
)
from app.dialogue_state import DialogueStateManager
from app.profile_store import ProfileStore
from app.semantic_input import semantic_input_processor
from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("96000", "96000"),
        ("96,000", "96000"),
        ("₹96,000", "96000"),
        ("Ninety-six thousand", "96000"),
        ("My annual income is ninety-six thousand rupees", "96000"),
        ("one lakh twenty thousand", "120000"),
    ],
)
def test_semantic_income_normalization(raw, expected):
    res = semantic_input_processor.parse_for_field(
        raw,
        field_key="annualFamilyIncome",
        field_label="Annual Family Income (INR)*",
        field_type="number",
        constraints={"min": "0"},
    )
    assert res.valid is True
    assert res.canonical_value == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("42", "42"),
        ("42 percent", "42"),
        ("42%", "42"),
        ("579 out of 625", "92.64"),
    ],
)
def test_semantic_percentage_and_marks(raw, expected):
    res = semantic_input_processor.parse_for_field(
        raw,
        field_key="percentage",
        field_label="Percentage*",
        field_type="number",
        constraints={"min": "0", "max": "100"},
    )
    assert res.valid is True
    assert res.canonical_value == expected


def test_semantic_marks_obtained():
    res = semantic_input_processor.parse_for_field(
        "579 out of 625",
        field_key="marksObtained",
        field_label="Marks Obtained*",
        field_type="number",
    )
    assert res.valid is True
    assert res.canonical_value == "579"
    assert res.extra_fields == {"marks_obtained": "579", "max_marks": "625"}


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("14 August 2006", "2006-08-14"),
        ("14/08/2006", "2006-08-14"),
        ("2006-08-14", "2006-08-14"),
    ],
)
def test_semantic_dates(raw, expected):
    res = semantic_input_processor.parse_for_field(
        raw, field_key="dateOfBirth", field_label="Date of Birth*", field_type="date"
    )
    assert res.valid is True
    assert res.canonical_value == expected


def test_leading_zero_preservation():
    pin = semantic_input_processor.parse_for_field(
        "011001", field_key="pinCode", field_label="PIN Code*", field_type="text"
    )
    assert pin.valid is True
    assert pin.canonical_value == "011001"
    assert pin.semantic_type == "pincode"

    enroll = semantic_input_processor.parse_for_field(
        "0012345", field_key="enrollmentNumber", field_label="Enrollment Number*", field_type="text"
    )
    assert enroll.valid is True
    assert enroll.canonical_value == "0012345"


def test_reasoning_decision_rejects_invalid_action():
    with pytest.raises(ValidationError):
        ReasoningDecision.model_validate(
            {
                "action": "run_arbitrary_python",
                "response_text": "bad",
                "preserve_pending_question": True,
                "confidence": 0.9,
            }
        )


def test_contextual_interruption_preserves_pending_question():
    reasoner = ConversationalReasoner()
    ctx = ReasoningContext(
        user_message="Why do you need that?",
        workflow_phase="WAIT_FOR_MISSING_INFORMATION",
        current_section="Section A: Personal Information",
        pending_field="annualFamilyIncome",
        pending_label="Annual Family Income (INR)*",
        expected_type="number",
    )
    dec = reasoner.reason(ctx)
    assert dec.action == "explain_field"
    assert dec.preserve_pending_question is True
    assert "financial eligibility" in dec.response_text.lower()


@pytest.mark.asyncio
async def test_repeated_numeric_prompt_resolved_after_interruption(tmp_path, monkeypatch):
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    sstore = InMemorySessionStore()
    sess = await sstore.create_session()
    router = WorkflowRouter(sstore)
    router._session_users[sess.session_id] = "usr_test"

    class _FakeOrch:
        _dom_fields = [{"id": "annualFamilyIncome", "type": "number", "label": "Annual Family Income (INR)*"}]
        _completed_sections: list[str] = []
        _section_state = "WAIT_FOR_MISSING_INFORMATION"
        _dom_revision = 1
        _pending_question = {
            "question_id": "q_1_annualFamilyIncome",
            "section_title": "Section A: Personal Information",
            "field_key": "annualFamilyIncome",
            "label": "Annual Family Income (INR)*",
            "type": "number",
            "constraints": {"min": "0"},
        }

        async def resume_pending_question(self, *, question_id, value, all_values, advance=True):
            assert question_id == "q_1_annualFamilyIncome"
            assert value == "96000"
            self._pending_question = None
            return {
                "success": True,
                "workflow_state": "SECTION_ADVANCED",
                "section_title": "Section B: Address",
                "fields": [],
                "filled_fields": ["annualFamilyIncome"],
                "missing_fields": [],
                "validation_errors": [],
                "advanced": True,
                "completed_sections": ["Section A: Personal Information"],
            }

    fake_orch = _FakeOrch()
    monkeypatch.setattr("app.workflow_router.get_or_create_orchestrator", lambda sid: fake_orch)

    # 1. Interruption question preserves pending_question
    r_why = await router._handle_section_answer(
        sess.session_id,
        "req_1",
        {"question_id": "q_1_annualFamilyIncome", "value": "Why do you need that?"},
    )
    assert r_why["data"]["pending_question"]["question_id"] == "q_1_annualFamilyIncome"
    assert fake_orch._pending_question is not None

    # 2. Spoken numeric answer resolves cleanly and advances
    r_ans = await router._handle_section_answer(
        sess.session_id,
        "req_2",
        {"question_id": "q_1_annualFamilyIncome", "value": "My annual income is ninety-six thousand rupees"},
    )
    assert r_ans["data"]["advanced"] is True
    assert "annualFamilyIncome" in r_ans["data"]["filled_fields"]


def test_signature_classification_for_low_text_visual():
    res = DocumentInformationExtractor().extract("Priya", [], category_hint="identity")
    assert res.document_type == DocumentType.SIGNATURE


def test_document_reprocessing_preserves_verified_profile_and_reports_diffs(tmp_path):
    store = ProfileStore(db_path=tmp_path / "reproc.db", upload_dir=tmp_path / "uploads")
    user = store.register_user(
        email="priya@example.com", password="StrongPass!23", full_name="Priya Sharma"
    )
    doc = store.save_uploaded_document(
        user_id=user["user_id"],
        filename="sample_class_10_marks_card.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="marksheet_10th",
        extraction={
            "document_type": "marks_card",
            "extracted_fields": {"dob": {"value": "2022-05-19", "confidence": 0.9}},
        },
    )
    store.verify_document_fields(
        user_id=user["user_id"],
        document_id=doc["document_id"],
        corrected_fields={"dob": "2022-05-19"},
    )

    reproc = store.reprocess_document(
        user_id=user["user_id"],
        document_id=doc["document_id"],
        extractor_fn=lambda path, cat: {
            "document_type": "marks_card",
            "extracted_fields": {"dob": {"value": "2006-08-14", "confidence": 0.95}},
        },
    )
    assert reproc["requires_user_review"] is True
    assert reproc["verified_profile_preserved"] is True
    assert reproc["changed_fields"] == [
        {"field": "dob", "old_value": "2022-05-19", "new_value": "2006-08-14"}
    ]
    # Stale value from invalidated document must NOT remain trusted before user re-verification
    prof = store.get_profile_for_scheme(user_id=user["user_id"])
    assert prof["fields"]["dob"]["verified"] is False


def test_portal_account_association_and_cross_user_isolation(tmp_path):
    store = ProfileStore(db_path=tmp_path / "portal.db", upload_dir=tmp_path / "uploads")
    u1 = store.register_user(email="u1@example.com", password="StrongPass!23", full_name="User One")
    u2 = store.register_user(email="u2@example.com", password="StrongPass!23", full_name="User Two")

    store.link_portal_account(
        user_id=u1["user_id"],
        portal_origin="http://localhost:3000",
        portal_username="priya.nssap",
        account_label="Priya NSSAP",
    )
    assert store.get_portal_account(user_id=u1["user_id"], portal_origin="http://localhost:3000")["portal_username"] == "priya.nssap"
    assert store.get_portal_account(user_id=u2["user_id"], portal_origin="http://localhost:3000") is None
