"""Offline tests for the M3-owned, reference-only AI mapping boundary."""

from __future__ import annotations

import asyncio
import copy
import json
from typing import Any

import pytest

from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter
from browser.ai_adapter import DOMAIAdapter


class _Validated:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = copy.deepcopy(payload)

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return copy.deepcopy(self.payload)


class _ResponseSchema:
    @classmethod
    def model_validate(cls, value: Any) -> _Validated:
        if not isinstance(value, dict):
            raise ValueError("response must be an object")
        categories = (
            "suggested_mappings", "missing_fields", "ambiguous_mappings", "manual_handling"
        )
        if any(not isinstance(value.get(key), list) for key in categories):
            raise ValueError("all mapping categories are required")
        flattened = [entry for category in categories for entry in value[category]]
        if value.get("all_mappings") != flattened:
            raise ValueError("all_mappings must match categories")
        for category, expected in zip(categories, ("suggested", "missing", "ambiguous", "manual_handling")):
            for entry in value[category]:
                if not isinstance(entry, dict) or entry.get("status") != expected:
                    raise ValueError("mapping status/category mismatch")
        return _Validated(value)


def _fields() -> list[dict[str, Any]]:
    return [
        {
            "id": "private-dom-id-name",
            "name": "full_name",
            "label": "Applicant's Full Name",
            "type": "text",
            "tag": "input",
            "selector": "#private-name-selector",
            "required": True,
            "disabled": False,
            "read_only": False,
            "multiple": False,
            "options": [],
            "constraints": {"min_length": 2, "max_length": 40},
        },
        {
            "id": "private-dom-id-dob",
            "name": "dob",
            "label": "Date of Birth",
            "type": "date",
            "tag": "input",
            "selector": "#private-dob-selector",
            "required": True,
            "disabled": False,
            "read_only": False,
            "multiple": False,
            "options": [],
            "constraints": {"min": "1900-01-01", "max": "2025-12-31", "step": "1"},
        },
        {
            "id": "private-dom-id-gender",
            "name": "gender",
            "label": "Applicant Gender",
            "type": "select",
            "tag": "select",
            "selector": "#private-gender-selector",
            "required": False,
            "disabled": False,
            "read_only": False,
            "multiple": False,
            "options": [
                {"value": "", "label": "Choose one", "disabled": False},
                {"value": "m", "label": "Male", "disabled": False},
                {"value": "f", "label": "Female", "disabled": False},
                {"value": "x", "label": "Unavailable", "disabled": True},
            ],
            "constraints": {},
        },
        {
            "id": "private-dom-id-agreement",
            "name": "agreement",
            "label": "I agree to the terms",
            "type": "checkbox",
            "tag": "input",
            "selector": "#private-agreement-selector",
            "required": False,
            "disabled": False,
            "read_only": False,
            "multiple": False,
            "options": [],
            "constraints": {},
        },
    ]


def _information() -> dict[str, Any]:
    return {
        "full_name": "Alice Example",
        "date_of_birth": "2001-02-03",
        "gender": "Female",
        "agreement": True,
        "password": "private-password",
    }


def _response(
    *,
    suggested: list[dict[str, Any]] | None = None,
    missing: list[dict[str, Any]] | None = None,
    ambiguous: list[dict[str, Any]] | None = None,
    manual: list[dict[str, Any]] | None = None,
    ready: bool | None = None,
) -> dict[str, Any]:
    categories = {
        "suggested_mappings": suggested or [],
        "missing_fields": missing or [],
        "ambiguous_mappings": ambiguous or [],
        "manual_handling": manual or [],
    }
    if ready is None:
        ready = not any(categories[key] for key in (
            "missing_fields", "ambiguous_mappings", "manual_handling"
        ))
    return {
        "status": "success" if ready else "partial",
        "ready_for_review": ready,
        **categories,
        "all_mappings": [entry for category in categories.values() for entry in category],
        "is_mock": True,
        "processing_time_seconds": None,
        "error_message": None,
    }


def _field_by_label(request: dict[str, Any], label: str) -> dict[str, Any]:
    return next(item for item in request["fields"] if item["label"] == label)


def _value_by_label(request: dict[str, Any], label: str) -> dict[str, Any]:
    return next(item for item in request["user_values"] if item["source_label"] == label)


def _suggest(field: dict[str, Any], value: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "target_field": field["field_id"],
        "field_id": field["field_id"],
        "value_ref": value["value_ref"],
        "value": None,
        "status": "suggested",
        "field_type": field["field_type"],
        **extra,
    }


def _adapter(reasoner, fields=None, information=None, **scope) -> DOMAIAdapter:
    return DOMAIAdapter(
        reasoner,
        response_model=_ResponseSchema,
        session_id="session-test",
        request_id="request-test",
        draft_revision=4,
        dom_revision=2,
        **scope,
    )


def test_text_mapping_uses_opaque_refs_and_restores_only_validated_value():
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        field = _field_by_label(request, "Applicant's Full Name")
        value = _value_by_label(request, "full name")
        date_field = _field_by_label(request, "Date of Birth")
        date_value = _value_by_label(request, "date of birth")
        return _response(suggested=[_suggest(field, value), _suggest(date_field, date_value)])

    fields = _fields()
    info = _information()
    result = _adapter(reason).adapt(fields, info)

    assert result["values"] == {"full_name": "Alice Example", "dob": "2001-02-03"}
    assert result["ready_for_review"] is True
    assert result["response"]["all_mappings"] == result["response"]["suggested_mappings"]
    assert captured["fields"][0]["field_id"].startswith("field_")
    assert captured["fields"][0]["validation"]["min_length"] == 2
    assert isinstance(captured["fields"][0]["validation"]["min_length"], int)
    assert captured["user_values"][0]["value_ref"].startswith("value_")


def test_date_uses_actual_value_and_enforces_dom_constraints():
    def valid_reason(request):
        return _response(suggested=[
            _suggest(_field_by_label(request, "Date of Birth"), _value_by_label(request, "date of birth"))
        ])

    result = _adapter(valid_reason).adapt(_fields(), _information())
    assert result["values"]["dob"] == "2001-02-03"

    invalid = dict(_information(), date_of_birth="1899-12-31")
    rejected = _adapter(valid_reason).adapt(_fields(), invalid)
    assert rejected["values"] == {}
    assert rejected["issues"][0]["code"] == "below_date_minimum"


def test_dropdown_resolves_to_actual_enabled_dom_option_value():
    def reason(request):
        field = _field_by_label(request, "Sex")
        value = _value_by_label(request, "Sex")
        female = next(option for option in field["options"] if option["label"] == "Female")
        return _response(suggested=[_suggest(field, value, option_ref=female["option_ref"])])

    info = dict(_information(), gender="f")
    result = _adapter(reason).adapt(_fields(), info)
    assert result["values"]["gender"] == "f"
    options = _field_by_label(result["request"], "Sex")["options"]
    assert len(options) == 2  # Empty placeholder and disabled options have no references.
    assert all("value" not in option for option in options)


def test_missing_and_ambiguous_mappings_never_create_fill_values():
    fields = _fields()

    def missing_reason(request):
        field = _field_by_label(request, "Applicant's Full Name")
        return _response(missing=[{
            "target_field": field["field_id"], "field_id": field["field_id"],
            "status": "missing", "field_type": "text",
        }], ready=False)

    missing = _adapter(missing_reason).adapt(fields, _information())
    assert missing["values"] == {}
    assert missing["response"]["missing_fields"][0]["status"] == "missing"
    assert missing["ready_for_review"] is False

    def ambiguous_reason(request):
        field = _field_by_label(request, "Applicant's Full Name")
        return _response(ambiguous=[{
            "target_field": field["field_id"], "field_id": field["field_id"],
            "status": "ambiguous", "field_type": "text",
        }], ready=False)

    ambiguous = _adapter(ambiguous_reason).adapt(fields, _information())
    assert ambiguous["values"] == {}
    assert ambiguous["response"]["ambiguous_mappings"][0]["status"] == "ambiguous"


def test_reasoner_cannot_mark_unmapped_required_fields_ready_for_review():
    result = _adapter(lambda _request: _response(ready=True)).adapt(
        _fields(), _information()
    )
    assert result["values"] == {}
    assert result["ready_for_review"] is False
    assert {item["field_type"] for item in result["response"]["missing_fields"]} == {
        "text", "date"
    }
    assert "required_field_unmapped" in {issue["code"] for issue in result["issues"]}


def test_conflicting_aliases_block_reasoner_without_exposing_either_value():
    called = False

    def reason(_request):
        nonlocal called
        called = True
        raise AssertionError("reasoner should not be called")

    result = _adapter(reason).adapt(
        _fields(), {"name": "Private One", "full_name": "Private Two"}
    )
    assert result["status"] == "blocked"
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "conflicting_user_information"
    assert called is False
    assert "Private One" not in json.dumps(result["request"])
    assert "Private Two" not in json.dumps(result["request"])


@pytest.mark.parametrize(
    "field_update,field_type",
    [
        ({"type": "file"}, "file"),
        ({"type": "password"}, "password"),
        ({"type": "radio"}, "radio"),
        ({"type": "select", "tag": "select", "multiple": True}, "select-multiple"),
        ({"read_only": True}, "text"),
        ({"disabled": True}, "text"),
    ],
)
def test_unsupported_fields_are_never_executable(field_update, field_type):
    fields = _fields()
    fields[0].update(field_update)

    def reason(request):
        field = request["fields"][0]
        value = _value_by_label(request, "full name")
        return _response(suggested=[_suggest(field, value)])

    result = _adapter(reason).adapt(fields, _information())
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "unsupported_control"
    assert result["response"]["manual_handling"][0]["status"] == "manual_handling"
    assert result["request"]["fields"][0]["field_type"] == field_type


def test_unknown_field_and_value_references_are_rejected():
    def reason(_request):
        return _response(suggested=[{
            "target_field": "field_unknown",
            "field_id": "field_unknown",
            "value_ref": "value_unknown",
            "value": None,
            "status": "suggested",
            "field_type": "text",
        }])

    result = _adapter(reason).adapt(_fields(), _information())
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "unknown_field_reference"


def test_ai_supplied_actual_value_is_rejected_and_never_echoed():
    private_value = "Private AI Fabrication"

    def reason(request):
        field = _field_by_label(request, "Applicant's Full Name")
        value = _value_by_label(request, "full name")
        suggestion = _suggest(field, value)
        suggestion["value"] = private_value
        return _response(suggested=[suggestion])

    result = _adapter(reason).adapt(_fields(), _information())
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "untrusted_ai_value"
    assert private_value not in json.dumps(result["request"])
    assert private_value not in json.dumps(result["response"])


def test_stale_references_are_invalid_after_scope_revision_request_or_dom_changes():
    def reason(request):
        return _response()

    fields = _fields()
    adapter = _adapter(reason)
    adapter.adapt(fields, _information())
    assert adapter.is_current(
        session_id="session-test", request_id="request-test", draft_revision=4,
        dom_revision=2, dom_fields=fields,
    )
    assert not adapter.is_current(
        session_id="session-test", request_id="request-test", draft_revision=5,
        dom_revision=2, dom_fields=fields,
    )
    assert not adapter.is_current(
        session_id="different-session", request_id="request-test", draft_revision=4,
        dom_revision=2, dom_fields=fields,
    )
    assert not adapter.is_current(
        session_id="session-test", request_id="new-request", draft_revision=4,
        dom_revision=2, dom_fields=fields,
    )
    changed_dom = copy.deepcopy(fields)
    changed_dom[0]["label"] = "Changed Label"
    assert not adapter.is_current(
        session_id="session-test", request_id="request-test", draft_revision=4,
        dom_revision=3, dom_fields=changed_dom,
    )
    adapter.invalidate()
    assert not adapter.is_current(
        session_id="session-test", request_id="request-test", draft_revision=4,
        dom_revision=2, dom_fields=fields,
    )


def test_generated_references_are_unique_and_scoped_to_each_request():
    requests = []

    def reason(request):
        requests.append(copy.deepcopy(request))
        return _response()

    fields = _fields()
    first = DOMAIAdapter(
        reason, response_model=_ResponseSchema, session_id="session-test",
        request_id="request-one", draft_revision=4, dom_revision=2,
    )
    second = DOMAIAdapter(
        reason, response_model=_ResponseSchema, session_id="session-test",
        request_id="request-two", draft_revision=4, dom_revision=2,
    )
    first.adapt(fields, _information())
    second.adapt(fields, _information())

    def references(request):
        values = [item["field_id"] for item in request["fields"]]
        values += [item["value_ref"] for item in request["user_values"]]
        values += [option["option_ref"] for field in request["fields"] for option in field["options"]]
        return values

    first_refs = references(requests[0])
    second_refs = references(requests[1])
    assert len(first_refs) == len(set(first_refs))
    assert len(second_refs) == len(set(second_refs))
    assert set(first_refs).isdisjoint(second_refs)


def test_option_reference_from_another_field_is_rejected():
    fields = _fields()
    extra = copy.deepcopy(fields[2])
    extra.update({"id": "private-other-select", "name": "other_gender", "label": "Alternate Gender", "selector": "#private-other"})
    fields.append(extra)

    def reason(request):
        select_fields = [field for field in request["fields"] if field["field_type"] == "select"]
        gender, other = select_fields
        value = _value_by_label(request, "Sex")
        other_option = other["options"][0]
        return _response(suggested=[_suggest(gender, value, option_ref=other_option["option_ref"])])

    result = _adapter(reason).adapt(fields, _information())
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "cross_field_option_reference"


def test_duplicate_field_mappings_are_all_rejected():
    def reason(request):
        field = _field_by_label(request, "Applicant's Full Name")
        value = _value_by_label(request, "full name")
        date_field = _field_by_label(request, "Date of Birth")
        date_value = _value_by_label(request, "date of birth")
        return _response(suggested=[
            _suggest(field, value), _suggest(field, value), _suggest(date_field, date_value)
        ])

    result = _adapter(reason).adapt(_fields(), _information())
    assert result["values"] == {"dob": "2001-02-03"}
    assert [issue["code"] for issue in result["issues"]] == ["duplicate_mapping", "duplicate_mapping"]
    assert len(result["response"]["manual_handling"]) == 2
    assert result["response"]["all_mappings"] == (
        result["response"]["suggested_mappings"]
        + result["response"]["missing_fields"]
        + result["response"]["ambiguous_mappings"]
        + result["response"]["manual_handling"]
    )


@pytest.mark.parametrize(
    "consent_claim",
    [
        {},
        {"agreement": False},
        {"agreement": True},
        {"terms_accepted": True},
        {"consent_provenance": {"source": "user_action", "revision": 4, "confirmed": True}},
        {"consent_provenance": {"source": "client", "revision": 1, "confirmed": True}},
    ],
)
def test_consent_control_stays_manual_without_server_owned_provenance(consent_claim):
    info = dict(_information())
    info.pop("agreement", None)
    info.update(consent_claim)
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        consent_field = next(
            field for field in request["fields"]
            if field["metadata"]["consent_control"]
        )
        # An AI cannot create consent by proposing an invented value reference.
        return _response(suggested=[{
            "target_field": consent_field["field_id"],
            "field_id": consent_field["field_id"],
            "value_ref": "forged-consent-value-ref",
            "status": "suggested",
            "field_type": "checkbox",
            "value": True,
        }])

    result = _adapter(reason).adapt(_fields(), info)
    assert not any(
        "consent" in item.get("source_label", "").casefold()
        or "agreement" in item.get("source_label", "").casefold()
        or "terms" in item.get("source_label", "").casefold()
        for item in captured["user_values"]
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] in {"untrusted_ai_value", "unsupported_control"}
    assert result["response"]["suggested_mappings"] == []
    assert result["response"]["manual_handling"]


@pytest.mark.parametrize(
    "label",
    [
        "Applicant private-dom-id-name Full Name #private-name-selector",
        "APPLICANT PRIVATE-DOM-ID-NAME / INPUT[ID='PRIVATE-NAME-SELECTOR']",
        "Alice Example private-dom-id-name private-name-selector Alice Example",
    ],
)
def test_ai_request_redacts_embedded_ids_selectors_values_and_multiple_sentinels(label):
    fields = _fields()
    fields[0]["label"] = label
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        return _response()

    result = _adapter(reason).adapt(fields, _information())
    serialized = json.dumps(captured, ensure_ascii=False).casefold()
    protected = (
        "private-dom-id-name", "private-name-selector", "alice example",
        "private-password", "full_name",
    )
    assert all(term.casefold() not in serialized for term in protected)
    assert captured["fields"][0]["label"] == "Applicant details"
    assert result["status"] in {"ok", "partial"}


def test_option_label_with_embedded_option_value_is_neutralized_and_safe_labels_remain():
    fields = _fields()
    fields[2]["options"][1]["label"] = "Choose FEMALE (internal-female-value)"
    fields[2]["options"][1]["value"] = "internal-female-value"
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        return _response()

    _adapter(reason).adapt(fields, dict(_information(), gender="f"))
    serialized = json.dumps(captured, ensure_ascii=False).casefold()
    assert "internal-female-value" not in serialized
    assert captured["fields"][0]["label"] == "Applicant's Full Name"
    assert "female" in {item["label"].casefold() for item in captured["fields"][2]["options"]}


def test_known_secret_value_under_misleading_key_is_not_sent_to_reasoner():
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        return _response()

    info = dict(_information(), notes="Authorization: Bearer synthetic-secret-token-123456789")
    result = _adapter(reason).adapt(_fields(), info)
    serialized = json.dumps(captured, ensure_ascii=False).casefold()
    assert "synthetic-secret-token-123456789" not in serialized
    assert result["status"] == "blocked"
    assert result["issues"][0]["code"] == "restricted_user_information"


def test_ai_request_contains_no_user_values_dom_identifiers_selectors_or_option_values():
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        field = _field_by_label(request, "Applicant's Full Name")
        value = _value_by_label(request, "full name")
        return _response(suggested=[_suggest(field, value)])

    fields = _fields()
    info = _information()
    result = _adapter(reason).adapt(fields, info)
    request_json = json.dumps(captured)

    for private_value in ("Alice Example", "2001-02-03", "private-password"):
        assert private_value not in request_json
    for private_dom_text in (
        "private-dom-id-name", "full_name", "private-name-selector",
        "private-dob-selector", "private-gender-selector", "private-agreement-selector",
    ):
        assert private_dom_text not in request_json
    assert '"value":"f"' not in request_json
    assert all(set(item) == {"field_id", "label", "field_type", "required", "metadata", "validation", "options"}
               for item in captured["fields"])
    assert all(set(item) == {"value_ref", "source_label", "data_type"} for item in captured["user_values"])
    assert set(captured["context"]) == {"task_type"}
    assert result["values"]["full_name"] == "Alice Example"


def test_short_private_value_is_redacted_from_labels_and_validation_metadata():
    fields = [{
        "id": "age", "name": "age", "label": "Age 18", "type": "text",
        "tag": "input", "selector": "#age", "required": False,
        "disabled": False, "read_only": False, "multiple": False,
        "options": [], "constraints": {"min_length": 18},
    }]
    captured = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        return _response()

    _adapter(reason).adapt(fields, {"age": "18"})
    assert captured["fields"][0]["label"] == "Form field 1"
    assert "min_length" not in captured["fields"][0]["validation"]


def test_duplicate_dom_identifiers_make_target_non_executable():
    fields = _fields()
    duplicate = copy.deepcopy(fields[0])
    duplicate.update({"id": "another-id", "selector": "#another-name"})
    fields.append(duplicate)

    def reason(request):
        field = request["fields"][0]
        value = _value_by_label(request, "full name")
        return _response(suggested=[_suggest(field, value)])

    result = _adapter(reason).adapt(fields, _information())
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "ambiguous_dom_target"


def test_contract_v1_stub_response_keeps_opaque_refs_and_never_values():
    def reason(request):
        field = _field_by_label(request, "Applicant's Full Name")
        value = _value_by_label(request, "full name")
        date_field = _field_by_label(request, "Date of Birth")
        date_value = _value_by_label(request, "date of birth")
        return _response(suggested=[_suggest(field, value), _suggest(date_field, date_value)])

    result = _adapter(reason).adapt(_fields(), _information())
    assert result["values"] == {"full_name": "Alice Example", "dob": "2001-02-03"}
    mapping = result["response"]["suggested_mappings"][0]
    assert mapping["value_ref"].startswith("value_")
    assert result["response"]["all_mappings"] == result["response"]["suggested_mappings"]
    assert mapping["value"] is None
    assert mapping["selector"] is None


def test_contract_v1_request_renames_safe_metadata_and_validation_only():
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        return _response()

    fields = _fields()
    fields.append({
        "id": "private-radio-id", "name": "category", "label": "Category",
        "type": "radio", "tag": "input", "selector": "#private-radio-selector",
        "required": True, "disabled": False, "read_only": False, "multiple": False,
        "options": [], "constraints": {},
    })
    _adapter(reason).adapt(fields, _information())

    assert set(captured) == {"fields", "user_values", "context"}
    assert all(set(item) == {
        "field_id", "label", "field_type", "required", "metadata", "validation", "options",
    } for item in captured["fields"])
    radio = next(item for item in captured["fields"] if item["field_type"] == "radio")
    assert radio["metadata"]["supported"] is False
    assert radio["validation"]["supported_type"] is False
    consent = next(item for item in captured["fields"] if item["metadata"]["consent_control"])
    assert consent["metadata"]["sensitive"] is False
    assert consent["validation"]["requires_explicit_consent"] is True
    serialized = json.dumps(captured, ensure_ascii=False).casefold()
    for private in (
        "alice example", "2001-02-03", "private-password", "private-radio-id",
        "#private-radio-selector", "private-dom-id-name", "private-name-selector",
    ):
        assert private not in serialized
    assert '"value":"f"' not in serialized


def test_contract_v1_statuses_normalize_across_categories_and_all_mappings():
    fields = _fields()
    fields.extend([
        {
            "id": "private-course-id", "name": "course_title", "label": "Course title",
            "type": "text", "tag": "input", "selector": "#private-address-selector",
            "required": True, "disabled": False, "read_only": False, "multiple": False,
            "options": [], "constraints": {},
        },
        {
            "id": "private-radio-id", "name": "category", "label": "Category",
            "type": "radio", "tag": "input", "selector": "#private-radio-selector",
            "required": False, "disabled": False, "read_only": False, "multiple": False,
            "options": [], "constraints": {},
        },
    ])

    def reason(request):
        name_field = _field_by_label(request, "Applicant's Full Name")
        name_value = _value_by_label(request, "full name")
        missing_field = request["fields"][4]
        date_field = _field_by_label(request, "Date of Birth")
        radio_field = request["fields"][5]
        response = _response(
            suggested=[_suggest(name_field, name_value)],
            missing=[{
                "target_field": missing_field["field_id"],
                "field_id": missing_field["field_id"],
                "value_ref": None,
                "option_ref": None,
                "status": "missing_value",
                "field_type": "text",
            }],
            ambiguous=[{
                "target_field": date_field["field_id"],
                "field_id": date_field["field_id"],
                "value_ref": None,
                "option_ref": None,
                "status": "ambiguous",
                "field_type": "date",
            }],
            manual=[{
                "target_field": radio_field["field_id"],
                "field_id": radio_field["field_id"],
                "value_ref": None,
                "option_ref": None,
                "status": "unsupported",
                "field_type": "radio",
            }],
            ready=False,
        )
        response["suggested_mappings"][0]["status"] = "mapped"
        response["all_mappings"] = [
            item for category in (
                "suggested_mappings", "missing_fields", "ambiguous_mappings", "manual_handling"
            ) for item in response[category]
        ]
        response["all_mappings"].reverse()
        return response

    result = _adapter(reason, fields=fields).adapt(fields, _information())
    response = result["response"]
    assert result["values"] == {"full_name": "Alice Example"}, result["issues"]
    assert response["suggested_mappings"][0]["status"] == "suggested"
    assert response["missing_fields"][0]["status"] == "missing"
    assert response["ambiguous_mappings"][0]["status"] == "ambiguous"
    assert response["manual_handling"][0]["status"] == "manual_handling"
    assert response["all_mappings"] == [
        *response["suggested_mappings"], *response["missing_fields"],
        *response["ambiguous_mappings"], *response["manual_handling"],
    ]
    assert response["missing_fields"][0]["value_ref"] is None
    assert response["suggested_mappings"][0]["value_ref"].startswith("value_")


def test_contract_v1_select_with_no_option_ref_resolves_only_exact_private_option():
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        field = _field_by_label(request, "Sex")
        value = _value_by_label(request, "Sex")
        response = _response(suggested=[_suggest(field, value, option_ref=None)])
        response["suggested_mappings"][0]["status"] = "mapped"
        response["all_mappings"] = copy.deepcopy(response["suggested_mappings"])
        return response

    result = _adapter(reason).adapt(_fields(), dict(_information(), gender="Female"))
    assert result["values"] == {"gender": "f"}
    mapping = result["response"]["suggested_mappings"][0]
    assert mapping["value_ref"] == _value_by_label(captured, "Sex")["value_ref"]
    assert mapping["option_ref"].startswith("option_")


@pytest.mark.parametrize(
    ("option_labels", "user_value", "expected_issue"),
    [
        (["Same", "Same"], "Same", "ambiguous_option"),
        (["Male", "Female"], "Unknown", "no_matching_option"),
    ],
)
def test_contract_v1_option_ref_none_keeps_ambiguous_or_unmatched_values_manual(
    option_labels, user_value, expected_issue
):
    fields = _fields()
    fields[2]["options"] = [
        {"value": "option-a", "label": option_labels[0], "disabled": False},
        {"value": "option-b", "label": option_labels[1], "disabled": False},
    ]

    def reason(request):
        field = _field_by_label(request, "Sex")
        value = _value_by_label(request, "Sex")
        response = _response(suggested=[_suggest(field, value, option_ref=None)])
        response["suggested_mappings"][0]["status"] = "mapped"
        response["all_mappings"] = copy.deepcopy(response["suggested_mappings"])
        return response

    result = _adapter(reason).adapt(copy.deepcopy(fields), dict(_information(), gender=user_value))
    assert result["values"] == {}
    assert result["response"]["suggested_mappings"] == []
    assert result["response"]["manual_handling"]
    assert result["issues"][0]["code"] == expected_issue


@pytest.mark.parametrize("include_option_ref", [False, True])
def test_contract_v1_duplicate_enabled_options_with_same_value_remain_ambiguous(
    include_option_ref,
):
    fields = _fields()
    fields[2]["options"] = [
        {"value": "shared-value", "label": "First choice", "disabled": False},
        {"value": "shared-value", "label": "Second choice", "disabled": False},
    ]

    def reason(request):
        field = _field_by_label(request, "Sex")
        value = _value_by_label(request, "Sex")
        option_ref = field["options"][0]["option_ref"] if include_option_ref else None
        response = _response(suggested=[_suggest(field, value, option_ref=option_ref)])
        response["suggested_mappings"][0]["status"] = "mapped"
        response["all_mappings"] = copy.deepcopy(response["suggested_mappings"])
        return response

    result = _adapter(reason).adapt(copy.deepcopy(fields), dict(_information(), gender="shared-value"))
    assert result["values"] == {}
    assert result["response"]["suggested_mappings"] == []
    assert result["response"]["manual_handling"]
    assert result["issues"][0]["code"] == "ambiguous_option"


def test_contract_v1_disabled_matching_option_is_not_resolved_without_option_ref():
    captured: dict[str, Any] = {}

    def reason(request):
        captured.update(copy.deepcopy(request))
        field = _field_by_label(request, "Sex")
        value = _value_by_label(request, "Sex")
        response = _response(suggested=[_suggest(field, value, option_ref=None)])
        response["suggested_mappings"][0]["status"] = "mapped"
        response["all_mappings"] = copy.deepcopy(response["suggested_mappings"])
        return response

    result = _adapter(reason).adapt(_fields(), dict(_information(), gender="Unavailable"))
    assert result["values"] == {}
    assert result["response"]["suggested_mappings"] == []
    assert result["response"]["manual_handling"]
    assert result["issues"][0]["code"] == "no_matching_option"
    serialized = json.dumps(captured, ensure_ascii=False).casefold()
    assert "unavailable" not in serialized
    assert '"value":"x"' not in serialized


@pytest.mark.parametrize("bad_status", ["invented", "", None, 3])
def test_contract_v1_unknown_or_malformed_mapping_status_fails_closed(bad_status):
    def reason(request):
        field = _field_by_label(request, "Applicant's Full Name")
        value = _value_by_label(request, "full name")
        response = _response(suggested=[_suggest(field, value)])
        response["suggested_mappings"][0]["status"] = bad_status
        response["all_mappings"] = copy.deepcopy(response["suggested_mappings"])
        return response

    result = _adapter(reason).adapt(_fields(), _information())
    assert result["status"] == "error"
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "invalid_ai_response"


def test_contract_v1_inconsistent_all_mappings_fails_closed():
    def reason(request):
        field = _field_by_label(request, "Applicant's Full Name")
        value = _value_by_label(request, "full name")
        response = _response(suggested=[_suggest(field, value)])
        response["all_mappings"] = []
        return response

    result = _adapter(reason).adapt(_fields(), _information())
    assert result["status"] == "error"
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "invalid_ai_response"


def test_ready_for_review_does_not_submit_without_confirmation(monkeypatch):
    class _FakeOrchestrator:
        submit_calls = 0

        async def ready_for_submission(self):
            return {"ready": True}

        async def submit(self, authorization):
            assert authorization is not None
            self.submit_calls += 1
            return {"success": True, "reference": None, "portal_message": "demo"}

    async def scenario():
        store = InMemorySessionStore()
        state = await store.create_session()
        pending = await store.create_pending_confirmation(state.session_id, expected_revision=0)
        fake = _FakeOrchestrator()
        monkeypatch.setattr("app.workflow_router.get_or_create_orchestrator", lambda _sid: fake)
        router = WorkflowRouter(store, response_model=_ResponseSchema)

        denied = await router._handle_user_confirm(
            state.session_id, "request-denied", {"confirmation_id": "wrong-token"}
        )
        assert denied["event"] == "error"
        assert denied["data"]["code"] == "invalid_confirmation"
        assert fake.submit_calls == 0

        confirmation_id = pending.pending_confirmation.confirmation_id
        accepted = await router._handle_user_confirm(
            state.session_id,
            "request-accepted",
            {"confirmation_id": confirmation_id, "expected_draft_revision": 0},
        )
        assert accepted["event"] == "form.confirm_result"
        assert fake.submit_calls == 1

    asyncio.run(scenario())
