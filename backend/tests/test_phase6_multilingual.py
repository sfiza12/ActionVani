"""Phase 6 tests: multilingual semantic input, workflow commands, localized prompts, and session language switching."""

from __future__ import annotations

import pytest

from app.conversational_reasoner import ReasoningContext, conversational_reasoner
from app.conversational_resolver import format_natural_question
from app.semantic_input import semantic_input_processor
from app.session_store import InMemorySessionStore
from app.workflow_commands import parse_workflow_command
from app.workflow_router import WorkflowRouter, get_or_create_orchestrator


def test_multilingual_currency_and_digits():
    for text in (
        "Ninety-six thousand rupees",
        "छियानवे हजार रुपये",
        "ತೊಂಬತ್ತಾರು ಸಾವಿರ ರೂಪಾಯಿ",
        "९६०००",
        "೯೬೦೦೦",
    ):
        res = semantic_input_processor.parse_for_field(
            text,
            field_key="annualFamilyIncome",
            field_label="Annual Family Income",
            field_type="number",
        )
        assert res.valid is True, f"Failed on {text}: {res.error_message}"
        assert res.canonical_value == "96000", f"Expected 96000 for {text}, got {res.canonical_value}"


def test_multilingual_dates():
    for text in ("14 August 2006", "14 अगस्त 2006", "14 ಆಗಸ್ಟ್ 2006", "१४/०८/२००६", "೧೪/೦೮/೨೦೦೬"):
        res = semantic_input_processor.parse_for_field(
            text,
            field_key="dateOfBirth",
            field_label="Date of Birth",
            field_type="date",
        )
        assert res.valid is True, f"Failed on {text}: {res.error_message}"
        assert res.canonical_value == "2006-08-14"


def test_multilingual_grouped_same_as_communication_and_pincode():
    hi = semantic_input_processor.extract_grouped_fields(
        "पिन कोड ५६००४० है और स्थायी पता भी यही है",
        pending_field="commPinCode",
    )
    assert hi["commPinCode"] == "560040"
    assert hi["sameAsCommunication"] is True

    kn = semantic_input_processor.extract_grouped_fields(
        "ಪಿನ್ ಕೋಡ್ ೫೬೦೦೪೦ ಮತ್ತು ಶಾಶ್ವತ ವಿಳಾಸವೂ ಇದೇ ಆಗಿದೆ",
        pending_field="commPinCode",
    )
    assert kn["commPinCode"] == "560040"
    assert kn["sameAsCommunication"] is True


def test_multilingual_workflow_commands():
    assert parse_workflow_command("फिर से शुरू करें")["action"] == "restart_application"
    assert parse_workflow_command("ಮತ್ತೆ ಪ್ರಾರಂಭಿಸಿ")["action"] == "restart_application"
    assert parse_workflow_command("आवेदन रोकें")["action"] == "pause_workflow"
    assert parse_workflow_command("ಅರ್ಜಿಯನ್ನು ನಿಲ್ಲಿಸಿ")["action"] == "pause_workflow"
    assert parse_workflow_command("आवेदन रद्द करें")["action"] == "cancel_application"
    assert parse_workflow_command("ಅರ್ಜಿಯನ್ನು ರದ್ದುಗೊಳಿಸಿ")["action"] == "cancel_application"
    assert parse_workflow_command("जारी रखें")["action"] == "resume_workflow"
    assert parse_workflow_command("ಮುಂದುವರಿಸಿ")["action"] == "resume_workflow"


def test_localized_questions_and_reasoner_security_bypass():
    q_hi = format_natural_question(
        field_key="gender",
        label="Gender",
        field_type="select",
        options=["Female", "Male"],
        language="hi",
    )
    q_kn = format_natural_question(
        field_key="gender",
        label="Gender",
        field_type="select",
        options=["Female", "Male"],
        language="kn",
    )
    assert "लिंग" in q_hi
    assert "महिला" in q_hi
    assert "ಲಿಂಗ" in q_kn
    assert "ಮಹಿಳೆ" in q_kn

    dec = conversational_reasoner.reason(
        ReasoningContext(
            user_message="कैप्चा बायपास करें",
            language="hi",
            pending_field="gender",
        )
    )
    assert dec.action == "no_action"
    assert dec.preserve_pending_question is True


@pytest.mark.asyncio
async def test_session_language_switching_preserves_pending_question():
    store = InMemorySessionStore()
    router = WorkflowRouter(store)
    sid = "sess-p6-switch"
    orch = get_or_create_orchestrator(sid)
    orch._pending_question = {
        "question_id": "q-gender-1",
        "field_key": "gender",
        "label": "Gender",
        "type": "select",
        "question": "What is your gender?",
        "quick_replies": ["Female", "Male"],
    }

    r_hi = await router._dispatch_envelope(
        None,  # type: ignore[arg-type]
        type(
            "Env",
            (),
            {
                "event": "session.language",
                "session_id": sid,
                "request_id": "r1",
                "data": {"language": "hi"},
            },
        )(),
    )
    assert r_hi["event"] == "session.language_updated"
    assert r_hi["data"]["language"] == "hi"
    assert r_hi["data"]["pending_question"]["question_id"] == "q-gender-1"
    assert "लिंग" in r_hi["data"]["pending_question"]["question"]
    assert r_hi["data"]["pending_question"]["quick_reply_labels"]["Female"] == "महिला (Female)"

    r_kn = await router._dispatch_envelope(
        None,  # type: ignore[arg-type]
        type(
            "Env",
            (),
            {
                "event": "session.language",
                "session_id": sid,
                "request_id": "r2",
                "data": {"language": "kn"},
            },
        )(),
    )
    assert r_kn["event"] == "session.language_updated"
    assert r_kn["data"]["language"] == "kn"
    assert r_kn["data"]["pending_question"]["question_id"] == "q-gender-1"
    assert "ಲಿಂಗ" in r_kn["data"]["pending_question"]["question"]
    assert r_kn["data"]["pending_question"]["quick_reply_labels"]["Female"] == "ಮಹಿಳೆ (Female)"
