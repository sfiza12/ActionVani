from __future__ import annotations

import pytest

from app.conversational_resolver import (
    clean_field_label,
    filter_selectable_options,
    format_field_acknowledgement,
    format_friendly_validation_error,
    format_natural_question,
    resolve_dropdown_option,
)
from app.session_store import InMemorySessionStore
from app.workflow_orchestrator import WorkflowOrchestrator
from app.workflow_router import WorkflowRouter


GENDER_OPTIONS = [
    {"value": "", "label": "-- Select Gender --"},
    {"value": "Male", "label": "Male"},
    {"value": "Female", "label": "Female"},
    {"value": "Other", "label": "Other"},
]


def test_filter_selectable_options_excludes_placeholders() -> None:
    assert filter_selectable_options(GENDER_OPTIONS) == [
        {"value": "Male", "label": "Male"},
        {"value": "Female", "label": "Female"},
        {"value": "Other", "label": "Other"},
    ]
    assert filter_selectable_options(
        [
            {"value": "SC", "label": "SC"},
            {"value": "ST", "label": "ST"},
            {"value": "X", "label": "Disabled", "disabled": True},
        ]
    ) == [{"value": "SC", "label": "SC"}, {"value": "ST", "label": "ST"}]


@pytest.mark.parametrize(
    "utterance,expected",
    [
        ("Female", "Female"),
        ("female.", "Female"),
        ("I am female", "Female"),
        ("महिला", "Female"),
        ("ಮಹಿಳೆ", "Female"),
        ("the second option", "Female"),
        ("option 2", "Female"),
        ("Male", "Male"),
        ("I am male", "Male"),
        ("पुरुष", "Male"),
        ("ಪುರುಷ", "Male"),
        ("option 1", "Male"),
    ],
)
def test_resolve_dropdown_option_gender_variants(utterance: str, expected: str) -> None:
    res = resolve_dropdown_option(utterance, GENDER_OPTIONS)
    assert res.matched_value == expected
    assert res.error_reason is None
    assert not res.ambiguous_labels


def test_female_never_matches_male_substring() -> None:
    res = resolve_dropdown_option(
        "Female",
        [{"value": "Male", "label": "Male"}, {"value": "Female", "label": "Female"}],
    )
    assert res.matched_value == "Female"


def test_negation_with_binary_options_resolves_other_option() -> None:
    res = resolve_dropdown_option(
        "not male",
        [
            {"value": "", "label": "-- Select --"},
            {"value": "Male", "label": "Male"},
            {"value": "Female", "label": "Female"},
        ],
    )
    assert res.matched_value == "Female"


def test_negation_with_three_options_requests_clarification() -> None:
    res = resolve_dropdown_option("not male", GENDER_OPTIONS)
    assert res.matched_value is None
    assert "Female" in res.ambiguous_labels
    assert "Male" not in res.ambiguous_labels


def test_invalid_option_requests_clarification() -> None:
    res = resolve_dropdown_option("purple elephant", GENDER_OPTIONS)
    assert res.matched_value is None
    assert res.error_reason is not None


def test_natural_question_and_acknowledgement_formatting() -> None:
    assert clean_field_label("Gender *") == "Gender"
    q = format_natural_question(
        field_key="gender",
        label="Gender *",
        field_type="select",
        options=["Male", "Female", "Other"],
    )
    assert "WAIT_FOR_MISSING_INFORMATION" not in q
    assert "gender" in q.lower()
    assert "Male" in q

    ack = format_field_acknowledgement(field_key="gender", label="Gender *", value="Female")
    assert "Female" in ack
    assert "gender" in ack.lower()

    val_err = format_friendly_validation_error(
        "Please select a valid option.",
        field_key="gender",
        options=["Male", "Female", "Other"],
    )
    assert "Male" in val_err and "Female" in val_err


@pytest.mark.asyncio
async def test_router_section_answer_resolves_dropdown_and_strips_raw_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_NSSAP_DEMO", "1")
    store = InMemorySessionStore()
    state = await store.create_session()

    orch = WorkflowOrchestrator(state.session_id)
    orch._dom_fields = [
        {
            "id": "gender",
            "name": "gender",
            "label": "Gender *",
            "type": "select",
            "required": True,
            "options": GENDER_OPTIONS,
            "section_context": "Section A: Personal Information",
        },
        {
            "id": "full_name",
            "name": "full_name",
            "label": "Full Name *",
            "type": "text",
            "required": True,
            "section_context": "Section A: Personal Information",
        },
    ]
    orch._pending_question = {
        "question_id": "q_secA_gender",
        "section_title": "Section A: Personal Information",
        "field_key": "gender",
        "label": "Gender *",
        "type": "select",
        "options": ["Male", "Female", "Other"],
        "raw_options": GENDER_OPTIONS,
        "quick_replies": ["Male", "Female", "Other"],
        "constraints": {"required": True},
    }

    monkeypatch.setattr(
        orch,
        "_sync_execute_section_step",
        lambda *args, **kwargs: {
            "success": True,
            "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
            "section_title": "Section A: Personal Information",
            "section_index": 0,
            "portal_message": format_natural_question(
                field_key="full_name",
                label="Full Name *",
                field_type="text",
            ),
            "pending_question": {
                "question_id": "q_secA_full_name",
                "section_title": "Section A: Personal Information",
                "field_key": "full_name",
                "label": "Full Name *",
                "type": "text",
                "raw_options": [],
            },
            "fields": orch._dom_fields,
            "filled_fields": [
                {
                    "field": "gender",
                    "value": (args[0] if args else kwargs.get("values") or kwargs.get("all_values") or {}).get("gender"),
                }
            ],
            "missing_fields": ["full_name"],
            "validation_errors": [],
            "advanced": False,
            "completed_sections": [],
        },
    )

    import app.workflow_router as wr

    monkeypatch.setattr(
        wr,
        "get_or_create_orchestrator",
        lambda sid: orch if sid == state.session_id else WorkflowOrchestrator(sid),
    )

    router = WorkflowRouter(store)
    monkeypatch.setattr(router, "_authorize_demo_portal_session", lambda sid, rid, data: None)
    resp = await router._handle_section_answer(
        state.session_id,
        "req-1",
        {
            "question_id": "q_secA_gender",
            "value": "महिला",
            "advance": True,
        },
    )

    assert resp["event"] == "section.execute_result"
    data = resp["data"]
    assert data["success"] is True
    assert data["filled_fields"][0]["value"] == "Female"
    assert "full name" in data["portal_message"].lower()
    assert "raw_options" not in (data["pending_question"] or {})
