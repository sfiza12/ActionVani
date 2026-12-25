"""Offline integration checks for the M3-to-M4 Contract V1 boundary."""

from __future__ import annotations

import json

from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter
from backend.ai.common.schemas import FormMappingResponse
from backend.ai.reasoning.process import process_contract_v1
from browser.ai_adapter import DOMAIAdapter


def test_router_defaults_to_contract_v1_and_adapter_keeps_values_private():
    router = WorkflowRouter(InMemorySessionStore())
    assert router._reasoning_function is process_contract_v1
    assert router._response_model is FormMappingResponse

    requests: list[dict] = []

    def capture_request(request: dict) -> dict:
        requests.append(request)
        return router._reasoning_function(request)

    adapter = DOMAIAdapter(
        capture_request,
        response_model=router._response_model,
        session_id="contract-v1-test-session",
        request_id="contract-v1-test-request",
        task_type="form_filling",
    )
    result = adapter.adapt(
        [
            {
                "id": "private-dom-id-742",
                "name": "full_name",
                "label": "Applicant Name",
                "type": "text",
                "tag": "input",
                "selector": "#private-name-selector",
                "required": True,
                "disabled": False,
                "read_only": False,
                "multiple": False,
                "options": [],
                "constraints": {},
            }
        ],
        {
            "full_name": "Alice Example",
            "password": "private-password",
        },
    )

    assert result["status"] == "ok"
    assert result["values"] == {"full_name": "Alice Example"}
    assert result["response"]["is_mock"] is False
    assert len(requests) == 1

    serialized_request = json.dumps(requests[0])
    assert "Alice Example" not in serialized_request
    assert "private-password" not in serialized_request
    assert "private-dom-id-742" not in serialized_request
    assert "#private-name-selector" not in serialized_request
    assert "selector" not in requests[0]["fields"][0]
    assert set(requests[0]["user_values"][0]) == {
        "value_ref",
        "source_label",
        "data_type",
    }


def test_contract_v1_recognizes_privacy_safe_dob_label():
    requests: list[dict] = []

    def capture_request(request: dict) -> dict:
        requests.append(request)
        return process_contract_v1(request)

    adapter = DOMAIAdapter(
        capture_request,
        response_model=FormMappingResponse,
        session_id="contract-v1-dob-session",
        request_id="contract-v1-dob-request",
        task_type="form_filling",
    )
    result = adapter.adapt(
        [
            {
                "id": "private-dob-dom-id",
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
                "constraints": {},
            }
        ],
        {"dob": "2006-03-15"},
    )

    assert result["status"] == "ok"
    assert result["ready_for_review"] is True
    assert result["values"] == {"dob": "2006-03-15"}
    assert requests[0]["user_values"][0]["source_label"] == "Date of birth"
    serialized_request = json.dumps(requests[0])
    assert "2006-03-15" not in serialized_request
    assert '"dob"' not in serialized_request
    assert "private-dob-dom-id" not in serialized_request
    assert "#private-dob-selector" not in serialized_request
