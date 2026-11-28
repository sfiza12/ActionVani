"""Offline tests for the DOM-to-AI boundary adapter."""

import asyncio
import copy
import json
import inspect
import os
from pathlib import Path
import platform
import sys
from typing import Any

import pytest

from browser import BrowserManager, DOMExtractor, FormFiller, NavigationManager, SecurityPolicy
from browser.ai_adapter import DOMAIAdapter


FIXTURE_FORM_PATH = Path(__file__).resolve().parents[1] / "test_form.html"


def _expected_chromium_headless_shell() -> Path:
    """Resolve Playwright's required headless executable without starting it."""
    from playwright._impl._driver import compute_driver_executable

    _, driver_script = compute_driver_executable()
    package_dir = Path(driver_script).parent
    browser_manifest = json.loads((package_dir / "browsers.json").read_text(encoding="utf-8"))
    browser = next(
        item for item in browser_manifest["browsers"]
        if item["name"] == "chromium-headless-shell"
    )
    revision = browser["revision"]

    configured_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured_path == "0":
        browsers_dir = package_dir / ".local-browsers"
    elif configured_path:
        browsers_dir = Path(configured_path).expanduser().resolve()
    elif sys.platform == "win32":
        local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        browsers_dir = local_app_data / "ms-playwright"
    elif sys.platform == "darwin":
        browsers_dir = Path.home() / "Library" / "Caches" / "ms-playwright"
    else:
        cache_dir = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        browsers_dir = cache_dir / "ms-playwright"

    revision_dir = browsers_dir / f"chromium_headless_shell-{revision}"
    if sys.platform == "win32":
        executable = revision_dir / "chrome-headless-shell-win64" / "chrome-headless-shell.exe"
    elif sys.platform == "darwin":
        architecture = "arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "x64"
        executable = revision_dir / f"chrome-headless-shell-mac-{architecture}" / "chrome-headless-shell"
    else:
        executable = revision_dir / "chrome-headless-shell-linux64" / "chrome-headless-shell"
    return executable


class _ValidatedResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = copy.deepcopy(payload)

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return copy.deepcopy(self._payload)


class _ResponseSchemaDouble:
    """Small injectable contract double; the production model is Member 4's schema."""

    @classmethod
    def model_validate(cls, value: Any) -> _ValidatedResponse:
        if not isinstance(value, dict):
            raise ValueError("response must be an object")
        categories = (
            "suggested_mappings",
            "missing_fields",
            "ambiguous_mappings",
            "manual_handling",
        )
        if not all(category in value and isinstance(value[category], list) for category in categories):
            raise ValueError("all response categories are required")
        if "status" not in value or "ready_for_review" not in value:
            raise ValueError("required response properties are missing")
        payload = copy.deepcopy(value)
        combined = [mapping for category in categories for mapping in payload[category]]
        if "all_mappings" in payload and payload["all_mappings"] != combined:
            raise ValueError("all_mappings must match the categorized mappings")
        payload["all_mappings"] = combined
        return _ValidatedResponse(payload)


def _mapping(
    target: str | None,
    *,
    value: Any = None,
    status: str = "suggested",
    field_type: str = "text",
    selector: str | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    return {
        "target_field": target,
        "field_id": target,
        "value": value,
        "status": status,
        "field_type": field_type,
        "selector": selector,
        "label": label,
        "confidence": None,
        "reasoning": "Deterministic test double.",
        "clarification_prompt": None,
        "candidate_values": None,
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
        "status": "success",
        "ready_for_review": ready,
        **categories,
        "all_mappings": [item for values in categories.values() for item in values],
        "confidence": None,
        "is_mock": True,
        "processing_time_seconds": None,
        "error_message": None,
    }


def _suggestion_from_candidate(
    fields: list[dict[str, Any]],
    safe_information: dict[str, Any],
    target: str,
    information_key: str,
) -> dict[str, Any]:
    candidate = next(field for field in fields if field.get("name") == target)
    return _mapping(
        target,
        value=safe_information[information_key],
        field_type=candidate["type"],
        selector=candidate["selector"],
        label=candidate["label"],
    )


@pytest.fixture
def page():
    executable = _expected_chromium_headless_shell()
    if not executable.is_file():
        pytest.skip(f"Required Playwright Chromium headless-shell executable is unavailable: {executable}")

    with BrowserManager(headless=True) as browser_manager:
        browser_page = browser_manager.new_page()
        navigation = NavigationManager(
            security_policy=SecurityPolicy(allow_file_scheme=True)
        )
        result = navigation.navigate(browser_page, FIXTURE_FORM_PATH.as_uri())
        assert result.success, result.error_message
        yield browser_page


def test_adapter_maps_actual_fixture_controls_and_never_submits(page):
    dom_fields = DOMExtractor(page).extract_fields()
    original_snapshot = copy.deepcopy(dom_fields)
    actual_values = {
        "full_name": "Asha Rao",
        "date_of_birth": "2002-04-23",
        "gender": "female",
        "agreement": True,
    }
    seen: dict[str, Any] = {}

    def reasoner(ai_fields, safe_information):
        seen["fields"] = copy.deepcopy(ai_fields)
        seen["information"] = copy.deepcopy(safe_information)
        return _response(suggested=[
            _suggestion_from_candidate(ai_fields, safe_information, "name", "full_name"),
            _suggestion_from_candidate(ai_fields, safe_information, "dob", "date_of_birth"),
            _suggestion_from_candidate(ai_fields, safe_information, "gender", "gender"),
            _suggestion_from_candidate(ai_fields, safe_information, "agreement", "agreement"),
        ])

    adapter = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble)
    result = adapter.adapt(dom_fields, actual_values)

    by_name = {field.get("name"): field for field in seen["fields"]}
    assert by_name["gender"]["options"] == ["", "male", "female", "other"]
    assert by_name["name"]["type"] == "text"
    assert by_name["dob"]["type"] == "date"
    assert by_name["gender"]["type"] == "select"
    assert by_name["agreement"]["type"] == "checkbox"
    assert "value" not in by_name["name"]
    assert all(str(value) not in str(seen["information"]) for value in actual_values.values())
    assert dom_fields == original_snapshot
    assert result["fields"] == original_snapshot
    assert result["values"] == {
        "name": "Asha Rao",
        "dob": "2002-04-23",
        "gender": "female",
        "agreement": True,
    }
    assert result["status"] == "ok"

    fill_result = FormFiller(page).fill_fields(result["fields"], result["values"])
    assert fill_result["success"] is True
    assert page.locator("#name").input_value() == "Asha Rao"
    assert page.locator("#dob").input_value() == "2002-04-23"
    assert page.locator("#gender").input_value() == "female"
    assert page.locator("#agreement").is_checked()
    assert page.locator("#result").inner_text() == ""


def test_select_options_use_enabled_literal_values_and_preserve_original_metadata():
    dom_fields = [{
        "name": "choice",
        "id": "choice",
        "label": "Choice",
        "type": "select",
        "tag": "select",
        "selector": "#choice",
        "required": False,
        "disabled": False,
        "read_only": False,
        "multiple": False,
        "options": [
            {"value": "", "label": "Choose", "disabled": False},
            {"value": "open", "label": "Open label", "disabled": False},
            {"value": "closed", "label": "Closed label", "disabled": True},
            {"label": "No actual value", "disabled": False},
        ],
    }]
    snapshot = copy.deepcopy(dom_fields)
    observed = {}

    def reasoner(fields, information):
        observed["fields"] = fields
        return _response()

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        dom_fields, {"choice": "open"}
    )
    assert observed["fields"][0]["options"] == ["", "open"]
    assert dom_fields == snapshot
    assert result["fields"][0]["options"] == snapshot[0]["options"]


def test_text_date_single_select_and_checkbox_values_are_validated_for_filler():
    fields = [
        {"name": "applicant", "id": "applicant", "label": "Applicant",
         "type": "text", "tag": "input", "selector": "#applicant"},
        {"name": "dob", "id": "dob", "label": "Date of Birth", "type": "date",
         "tag": "input", "selector": "#dob"},
        {"name": "choice", "id": "choice", "label": "Choice", "type": "select",
         "tag": "select", "selector": "#choice", "multiple": False,
         "options": [{"value": "x", "label": "Choice X", "disabled": False}]},
        {"name": "agreement", "id": "agreement", "label": "Agreement",
         "type": "checkbox", "tag": "input", "selector": "#agreement"},
    ]
    information = {
        "applicant": "Rita Rao",
        "dob": "2000-02-29",
        "choice": "x",
        "agreement": False,
    }
    snapshot = copy.deepcopy(fields)

    def reasoner(ai_fields, safe_information):
        return _response(suggested=[
            _suggestion_from_candidate(ai_fields, safe_information, "applicant", "applicant"),
            _suggestion_from_candidate(ai_fields, safe_information, "dob", "dob"),
            _suggestion_from_candidate(ai_fields, safe_information, "choice", "choice"),
            _suggestion_from_candidate(ai_fields, safe_information, "agreement", "agreement"),
        ])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(fields, information)
    assert result["values"] == information
    assert result["status"] == "ok"
    assert fields == snapshot
    assert result["fields"] == snapshot


@pytest.mark.parametrize("requested_value", ["20200229", "2020-W09-6", "2020-02-30"])
def test_date_suggestions_must_use_html_date_format(requested_value):
    field = {
        "name": "dob", "id": "dob", "label": "Date of Birth",
        "type": "date", "tag": "input", "selector": "#dob",
    }

    def reasoner(fields, information):
        return _response(suggested=[_mapping(
            "dob", value=information["dob"], field_type="date",
            selector="#dob", label="Date of Birth",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"dob": requested_value}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "invalid_date_value"
    assert requested_value not in str(result)


def test_disabled_dropdown_option_suggestion_is_rejected():
    field = {
        "name": "choice", "id": "choice", "label": "Choice", "type": "select",
        "tag": "select", "selector": "#choice", "required": False,
        "multiple": False, "disabled": False, "read_only": False,
        "options": [
            {"value": "enabled", "label": "Enabled", "disabled": False},
            {"value": "locked", "label": "Locked", "disabled": True},
        ],
    }
    observed = {}

    def reasoner(fields, information):
        observed["options"] = fields[0]["options"]
        return _response(suggested=[_mapping(
            "choice", value=information["choice"], field_type="select",
            selector="#choice", label="Choice",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"choice": "locked"}
    )
    assert observed["options"] == ["enabled"]
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "disabled_option"
    assert result["response"]["suggested_mappings"] == []
    assert result["response"]["manual_handling"][0]["status"] == "manual_handling"


@pytest.mark.parametrize(
    ("field", "expected_type"),
    [
        ({"name": "multi", "type": "select", "tag": "select", "multiple": True,
          "selector": "#multi", "options": [{"value": "x", "label": "X", "disabled": False}]},
         "select-multiple"),
        ({"name": "choice", "type": "radio", "tag": "input", "selector": "#choice"},
         "radio"),
    ],
)
def test_multi_select_and_radio_suggestions_are_never_fillable(field, expected_type):
    field = {
        "id": field["name"], "label": field["name"], "required": False,
        "disabled": False, "read_only": False, **field,
    }
    observed = {}

    def reasoner(fields, information):
        candidate = fields[0]
        observed["type"] = candidate["type"]
        return _response(suggested=[_mapping(
            candidate["name"], value=information[candidate["name"]],
            field_type=candidate["type"], selector=candidate["selector"],
            label=candidate["label"],
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {field["name"]: "some-value"}
    )
    assert observed["type"] == expected_type
    assert result["fields"][0]["type"] == field["type"]
    assert result["fields"][0].get("multiple", False) == field.get("multiple", False)
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "unsupported_control"
    assert result["response"]["manual_handling"][0]["status"] == "manual_handling"


@pytest.mark.parametrize("field_type", ["file", "password", "email"])
def test_unsupported_and_credential_controls_are_rejected_without_sending_values(field_type):
    field_name = "password" if field_type == "password" else "attachment"
    field = {
        "name": field_name, "id": field_name, "label": field_name,
        "type": field_type, "tag": "input", "selector": f"#{field_name}",
        "required": False, "disabled": False, "read_only": False,
    }
    secret = "never-send-this-value"
    observed = {}

    def reasoner(fields, information):
        observed["information"] = copy.deepcopy(information)
        return _response(suggested=[_mapping(
            field_name,
            value=information.get(field_name, secret),
            field_type=field_type,
            selector=field["selector"],
            label=field["label"],
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {field_name: secret}
    )
    assert secret not in str(observed["information"])
    assert secret not in str(result["issues"])
    assert result["values"] == {}
    assert result["issues"][0]["code"] in {"sensitive_field", "unsupported_control"}


def test_credential_keys_are_excluded_and_remaining_values_are_tokenized():
    field = {
        "name": "name", "id": "name", "label": "Name", "type": "text",
        "tag": "input", "selector": "#name", "required": False,
    }
    secrets = {
        "password": "password-value",
        "otp": "otp-value",
        "access_token": "access-token-value",
        "verification_code": "verification-value",
        "security_code": "security-value",
        "login_pin": "pin-value",
    }
    observed = {}

    def reasoner(fields, information):
        observed["information"] = copy.deepcopy(information)
        return _response()

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "Citizen name", **secrets}
    )
    assert set(observed["information"]) == {"name"}
    assert "Citizen name" not in str(observed["information"])
    assert all(secret not in str(observed["information"]) for secret in secrets.values())
    assert result["status"] == "ok"


def test_missing_identifiers_are_not_invented_and_remain_manual():
    field = {
        "name": None, "id": None, "label": None, "type": "text", "tag": "input",
        "selector": "input:nth-of-type(4)", "required": True,
        "disabled": False, "read_only": False,
    }
    seen = {}

    def reasoner(fields, information):
        seen["field"] = fields[0]
        return _response(manual=[_mapping(
            None, status="manual_handling", field_type="text",
            selector=fields[0]["selector"],
        )], ready=False)

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt([field], {})
    assert seen["field"]["name"] is None
    assert seen["field"]["id"] is None
    assert result["values"] == {}
    assert result["response"]["manual_handling"][0]["target_field"] is None


def test_duplicate_identifiers_are_rejected_using_form_filler_matching_rules():
    fields = [
        {"name": "same", "id": "first", "label": "First", "type": "text",
         "tag": "input", "selector": "#first", "required": False},
        {"name": "same", "id": "second", "label": "Second", "type": "text",
         "tag": "input", "selector": "#second", "required": False},
    ]

    def reasoner(ai_fields, information):
        return _response(suggested=[
            _mapping("same", value=information["same"], field_type="text",
                     selector="#first", label="First"),
            _mapping("same", value=information["same"], field_type="text",
                     selector="#second", label="Second"),
        ])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        fields, {"same": "Some citizen value"}
    )
    assert result["values"] == {}
    assert all(issue["code"] == "ambiguous_field" for issue in result["issues"])
    assert result["response"]["suggested_mappings"] == []


@pytest.mark.parametrize("identifier", ["id", "label"])
def test_duplicate_ids_or_labels_are_rejected(identifier):
    if identifier == "id":
        fields = [
            {"name": "first", "id": "shared", "label": "First", "type": "text",
             "tag": "input", "selector": "#first"},
            {"name": "second", "id": "shared", "label": "Second", "type": "text",
             "tag": "input", "selector": "#second"},
        ]
    else:
        fields = [
            {"name": "first", "id": "first", "label": "Shared", "type": "text",
             "tag": "input", "selector": "#first"},
            {"name": "second", "id": "second", "label": "Shared", "type": "text",
             "tag": "input", "selector": "#second"},
        ]

    def reasoner(ai_fields, information):
        return _response(suggested=[_mapping(
            "shared", value=information["shared"], field_type="text",
            selector="#first", label="Shared" if identifier == "label" else "First",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        fields, {"shared": "Citizen value"}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "ambiguous_field"


def test_name_id_collision_that_changes_form_filler_resolution_is_rejected():
    fields = [
        {"name": None, "id": "shared", "label": "First", "type": "text",
         "tag": "input", "selector": "#first", "required": False},
        {"name": "shared", "id": "second", "label": "Second", "type": "text",
         "tag": "input", "selector": "#second", "required": False},
    ]

    def reasoner(ai_fields, information):
        return _response(suggested=[_mapping(
            "shared", value=information["shared"], field_type="text",
            selector="#first", label="First",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        fields, {"shared": "Some citizen value"}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "selector_mismatch"


def test_label_collision_with_a_name_uses_form_filler_name_priority():
    fields = [
        {"name": None, "id": None, "label": "Shared label", "type": "text",
         "tag": "input", "selector": "#label-field", "required": False},
        {"name": "Shared label", "id": "named-field", "label": "Other label",
         "type": "text", "tag": "input", "selector": "#named-field", "required": False},
    ]

    def reasoner(ai_fields, information):
        return _response(suggested=[_mapping(
            "Shared label", value=information["shared label"], field_type="text",
            selector="#label-field", label="Shared label",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        fields, {"shared label": "Some citizen value"}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "selector_mismatch"


def test_conflicting_user_information_aliases_block_reasoning():
    field = {
        "name": "name", "id": "name", "label": "Full Name", "type": "text",
        "tag": "input", "selector": "#name", "required": True,
    }
    called = False

    def reasoner(fields, information):
        nonlocal called
        called = True
        return _response()

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "First value", "full_name": "Different value"}
    )
    assert called is False
    assert result["status"] == "blocked"
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "conflicting_user_information"
    assert "First value" not in str(result)
    assert "Different value" not in str(result)


def test_conflicting_aliases_are_detected_when_dom_uses_noncanonical_alias():
    field = {
        "name": "full_name", "id": "applicant", "label": "Full Name",
        "type": "text", "tag": "input", "selector": "#applicant",
    }
    called = False

    def reasoner(fields, information):
        nonlocal called
        called = True
        return _response()

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "First value", "applicant_name": "Different value"}
    )
    assert called is False
    assert result["status"] == "blocked"
    assert result["issues"][0]["code"] == "conflicting_user_information"
    assert "First value" not in str(result)
    assert "Different value" not in str(result)


def test_missing_user_information_does_not_create_fill_values():
    field = {
        "name": "dob", "id": "dob", "label": "Date of Birth",
        "type": "date", "tag": "input", "selector": "#dob", "required": True,
    }
    observed = {}

    def reasoner(fields, information):
        observed["information"] = information
        return _response(missing=[_mapping(
            "dob", status="missing", field_type="date", selector="#dob", label="Date of Birth",
        )], ready=False)

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt([field], {})
    assert observed["information"] == {}
    assert result["values"] == {}
    assert result["response"]["missing_fields"][0]["target_field"] == "dob"


def test_reasoner_cannot_reassign_another_fields_opaque_value():
    fields = [
        {"name": "applicant", "id": "applicant", "label": "Applicant",
         "type": "text", "tag": "input", "selector": "#applicant"},
        {"name": "address", "id": "address", "label": "Address",
         "type": "text", "tag": "input", "selector": "#address"},
    ]

    def reasoner(ai_fields, information):
        return _response(suggested=[_mapping(
            "address", value=information["applicant"], field_type="text",
            selector="#address", label="Address",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        fields, {"applicant": "Asha Rao", "address": "12 Main Street"}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "value_field_mismatch"
    assert "Asha Rao" not in str(result)
    assert "12 Main Street" not in str(result)


def test_invalid_ai_target_is_demoted_to_manual_without_using_ai_selector():
    field = {
        "name": "name", "id": "name", "label": "Full Name", "type": "text",
        "tag": "input", "selector": "#name", "required": False,
    }

    def reasoner(fields, information):
        return _response(suggested=[_mapping(
            "invented-name", value=information["name"], field_type="text",
            selector="#invented-selector", label="Full Name",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "Citizen value"}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "missing_field"
    manual = result["response"]["manual_handling"][0]
    assert manual["target_field"] is None
    assert manual["selector"] is None


@pytest.mark.parametrize(
    ("attribute", "suggested_value", "expected_code"),
    [
        ("selector", "#invented", "selector_mismatch"),
        ("field_type", "date", "field_type_mismatch"),
        ("label", "Different label", "label_mismatch"),
    ],
)
def test_suggested_dom_metadata_must_match_original(attribute, suggested_value, expected_code):
    field = {
        "name": "name", "id": "name", "label": "Full Name", "type": "text",
        "tag": "input", "selector": "#name",
    }

    def reasoner(fields, information):
        suggestion = _mapping(
            "name", value=information["name"], field_type="text",
            selector="#name", label="Full Name",
        )
        suggestion[attribute] = suggested_value
        return _response(suggested=[suggestion])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "Citizen value"}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == expected_code


@pytest.mark.parametrize(
    ("field_updates", "expected_code"),
    [
        ({"disabled": True}, "disabled_field"),
        ({"read_only": True}, "read_only_field"),
    ],
)
def test_disabled_or_read_only_suggestions_are_rejected(field_updates, expected_code):
    field = {
        "name": "name", "id": "name", "label": "Name", "type": "text",
        "tag": "input", "selector": "#name", "required": False,
        "disabled": False, "read_only": False,
        **field_updates,
    }

    def reasoner(fields, information):
        return _response(suggested=[_mapping(
            "name", value=information["name"], field_type="text",
            selector="#name", label="Name",
        )])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "Some value"}
    )
    assert result["values"] == {}
    assert result["issues"][0]["code"] == expected_code


def test_duplicate_suggestions_for_one_field_are_both_rejected():
    field = {
        "name": "name", "id": "name", "label": "Name", "type": "text",
        "tag": "input", "selector": "#name", "required": False,
    }

    def reasoner(fields, information):
        return _response(suggested=[
            _mapping("name", value=information["name"], field_type="text",
                     selector="#name", label="Name"),
            _mapping("name", value=information["name"], field_type="text",
                     selector="#name", label="Name"),
        ])

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "Some value"}
    )
    assert result["values"] == {}
    assert [issue["code"] for issue in result["issues"]] == [
        "duplicate_suggestion", "duplicate_suggestion"
    ]


def test_all_response_categories_are_preserved_and_all_mappings_resynchronized():
    field = {
        "name": "name", "id": "name", "label": "Name", "type": "text",
        "tag": "input", "selector": "#name", "required": False,
    }

    def reasoner(fields, information):
        return _response(
            suggested=[_mapping("name", value=information["name"], field_type="text",
                                selector="#name", label="Name")],
            missing=[_mapping("dob", status="missing", field_type="date", selector="#dob")],
            ambiguous=[_mapping("gender", status="ambiguous", field_type="select", selector="#gender")],
            manual=[_mapping(None, status="manual_handling", selector="#other")],
            ready=False,
        )

    result = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble).adapt(
        [field], {"name": "Some citizen value"}
    )
    response = result["response"]
    assert len(response["suggested_mappings"]) == 1
    assert len(response["missing_fields"]) == 1
    assert len(response["ambiguous_mappings"]) == 1
    assert len(response["manual_handling"]) == 1
    assert response["all_mappings"] == (
        response["suggested_mappings"]
        + response["missing_fields"]
        + response["ambiguous_mappings"]
        + response["manual_handling"]
    )
    assert result["ready_for_review"] is False


def test_invalid_schema_response_fails_closed_without_fill_values():
    class RejectingSchema:
        @classmethod
        def model_validate(cls, value):
            raise ValueError("details may contain data")

    field = {"name": "name", "id": "name", "type": "text", "tag": "input", "selector": "#name"}
    result = DOMAIAdapter(
        lambda fields, information: {"invalid": True},
        response_model=RejectingSchema,
    ).adapt([field], {"name": "Some citizen value"})
    assert result["status"] == "error"
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "invalid_ai_response"
    assert "Some citizen value" not in str(result)


def test_missing_ai_package_requires_schema_injection_and_never_skips_validation(monkeypatch):
    import builtins

    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "backend.ai.common.schemas":
            raise ImportError("simulated missing package")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    field = {
        "name": "name", "id": "name", "label": "Name", "type": "text",
        "tag": "input", "selector": "#name", "required": False,
    }
    called = False

    def reasoner(fields, information):
        nonlocal called
        called = True
        return _response()

    result = DOMAIAdapter(reasoner).adapt([field], {"name": "Some value"})
    assert called is False
    assert result["status"] == "error"
    assert result["values"] == {}
    assert result["issues"][0]["code"] == "response_schema_unavailable"


def test_lazy_schema_import_adds_repo_root_when_started_from_backend(monkeypatch):
    import builtins

    repository_root = Path(__file__).resolve().parents[2]
    backend_directory = repository_root / "backend"
    monkeypatch.chdir(backend_directory)
    monkeypatch.setattr(sys, "path", [str(backend_directory)])
    original_import = builtins.__import__

    def observe_schema_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "backend.ai.common.schemas":
            assert str(repository_root) in sys.path
            raise ImportError("Member 4 package absent in this checkout")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", observe_schema_import)
    adapter = DOMAIAdapter(lambda fields, information: {})
    with pytest.raises(ImportError, match="FormMappingResponse schema is not merged"):
        adapter._resolve_response_model()


def test_async_entrypoint_dispatches_adapter_through_worker_thread_api(monkeypatch):
    dispatched: list[Any] = []
    field = {
        "name": "name", "id": "name", "label": "Name", "type": "text",
        "tag": "input", "selector": "#name", "required": False,
    }

    def reasoner(fields, information):
        return _response(suggested=[_mapping(
            "name", value=information["name"], field_type="text",
            selector="#name", label="Name",
        )])

    adapter = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble)

    async def fake_to_thread(function, *args, **kwargs):
        dispatched.append(function)
        return function(*args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", fake_to_thread)
    coroutine = adapter.adapt_in_worker_thread([field], {"name": "Some value"})
    with pytest.raises(StopIteration) as completed:
        coroutine.send(None)
    result = completed.value.value
    assert result["status"] == "ok"
    assert dispatched == [adapter.adapt]
    assert inspect.iscoroutinefunction(adapter.adapt_in_worker_thread)


def test_synchronous_entrypoint_refuses_to_run_inside_event_loop(monkeypatch):
    called = False

    def reasoner(fields, information):
        nonlocal called
        called = True
        return _response()

    adapter = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble)
    monkeypatch.setattr(asyncio, "get_running_loop", lambda: object())
    result = adapter.adapt([], {})
    assert result["status"] == "error"
    assert result["issues"][0]["code"] == "sync_call_inside_event_loop"
    assert called is False


def test_synchronous_entrypoint_refuses_to_run_inside_genuine_async_event_loop():
    called = False

    def reasoner(fields, information):
        nonlocal called
        called = True
        return _response()

    adapter = DOMAIAdapter(reasoner, response_model=_ResponseSchemaDouble)

    async def call_adapt_in_coroutine():
        return adapter.adapt([], {})

    result = asyncio.run(call_adapt_in_coroutine())
    assert result["status"] == "error"
    assert result["issues"][0]["code"] == "sync_call_inside_event_loop"
    assert called is False


def test_adapter_has_no_page_or_submission_action():
    assert "page" not in inspect.signature(DOMAIAdapter.adapt).parameters
    assert not hasattr(DOMAIAdapter, "submit")
