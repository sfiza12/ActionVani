"""Route validated session envelopes to the appropriate workflow handler.

The WorkflowRouter sits between SessionManager (which owns session lifecycle
and validates the envelope) and WorkflowOrchestrator (which runs Playwright).

Event-name policy:
- session.start / session.ready – handled exclusively by SessionManager.
- user.text.submit              – agreed integration contract (Member 2 guide).
- user.confirm                  – agreed integration contract (Member 2 guide).
- form.navigate / form.extract / form.fill / form.validate are proposed events
  accepted by this router but are NOT part of the current Flutter client
  request flow. The router emits a note in their responses that they are not
  part of the official client contract.
- Any unrecognised event returns a structured ``unsupported_event`` error.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
import secrets
from collections.abc import Mapping
from typing import Any

from fastapi import WebSocket

from app.session_models import SessionStatus, SessionUpdate
from app.session_protocol import SessionEnvelope
from app.session_store import (
    InMemorySessionStore,
    SessionConflictError,
    SessionNotFoundError,
    validate_application_draft,
)
from app.sensitive_data import contains_restricted_secret, is_sensitive_field_identifier
from app.workflow_orchestrator import (
    OrchestratorConfigurationError,
    close_orchestrator,
    get_or_create_orchestrator,
    invalidate_orchestrator_ai_mapping,
)

logger = logging.getLogger("actionvani.workflow_router")

# Local demo form.
_DEMO_FORM_URI = (Path(__file__).parent.parent / "test_form.html").resolve()

# Import the response schema when present. The current Member 4 reasoner uses
# the legacy fields/user_information call contract and cannot receive V1 refs.
try:
    import sys
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    from backend.ai.common.schemas import FormMappingResponse as _OfficialFormMappingResponse
except ImportError:
    _OfficialFormMappingResponse = None


class _DemoValidatedResponse:
    """Wrapper matching Member 4's Pydantic response model contract."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        import copy
        return copy.deepcopy(self._data)


class _DemoResponseSchema:
    """Demonstration schema double implementing Member 4's FormMappingResponse contract.

    Used when Member 4's backend.ai.common.schemas package has not yet been merged.
    """

    @classmethod
    def model_validate(cls, value: Any) -> _DemoValidatedResponse:
        import copy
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
        payload = copy.deepcopy(value)
        if "all_mappings" not in payload:
            payload["all_mappings"] = [
                mapping for category in categories for mapping in payload[category]
            ]
        return _DemoValidatedResponse(payload)


def _make_fallback_reasoning():
    """Return a small deterministic demo reasoner for the V1 reference request.

    It sees only opaque field/value/option references and descriptive labels.
    This is a local demo fallback, not a replacement for Member 4's reasoner.
    """
    def _kind(text: str) -> str | None:
        normalized = " ".join(str(text).casefold().replace("_", " ").split())
        if any(word in normalized for word in (
            "date of birth", "birth date", "birth information", " dob", "dob"
        )):
            return "date"
        if "gender" in normalized or "sex" in normalized:
            return "gender"
        if any(word in normalized for word in ("agreement", "consent", "terms", "agree")):
            return "agreement"
        if "name" in normalized or "applicant details" in normalized:
            return "name"
        if normalized in {"dateofbirth", "birthdate"}:
            return "date"
        return None

    def _reason(request: dict[str, Any]) -> dict[str, Any]:
        fields = request.get("fields", [])
        user_values = request.get("user_values", [])
        suggested: list[dict[str, Any]] = []
        missing: list[dict[str, Any]] = []
        manual: list[dict[str, Any]] = []
        value_by_kind: dict[str, list[dict[str, Any]]] = {}
        for item in user_values:
            kind = _kind(item.get("source_label", ""))
            if kind:
                value_by_kind.setdefault(kind, []).append(item)

        for field_info in fields:
            if not field_info.get("required") and field_info.get("field_type") not in {"select", "checkbox"}:
                continue
            kind = _kind(field_info.get("label", ""))
            field_metadata = field_info.get("metadata", field_info.get("safe_metadata", {}))
            if not isinstance(field_metadata, Mapping) or not field_metadata.get("supported"):
                if field_info.get("required"):
                    manual.append({
                        "target_field": field_info["field_id"],
                        "field_id": field_info["field_id"],
                        "status": "manual_handling",
                        "field_type": field_info.get("field_type", "text"),
                    })
                continue
            candidates = value_by_kind.get(kind, []) if kind else []
            if len(candidates) == 1:
                suggested.append({
                    "target_field": field_info["field_id"],
                    "field_id": field_info["field_id"],
                    "value_ref": candidates[0]["value_ref"],
                    "status": "suggested",
                    "field_type": field_info.get("field_type", "text"),
                })
            elif field_info.get("required"):
                missing.append({
                    "target_field": field_info["field_id"],
                    "field_id": field_info["field_id"],
                    "status": "missing",
                    "field_type": field_info.get("field_type", "text"),
                })

        # Manual controls are explicitly left for the user to review. Mapping
        # readiness can be true with manual work; live browser validation still
        # blocks confirmation until required controls are satisfied.
        ready = not missing
        categories = {
            "suggested_mappings": suggested,
            "missing_fields": missing,
            "ambiguous_mappings": [],
            "manual_handling": manual,
        }
        return {
            "status": "success" if ready else "partial",
            "ready_for_review": ready,
            **categories,
            "all_mappings": [item for category in categories.values() for item in category],
            "is_mock": True,
            "processing_time_seconds": None,
            "error_message": None,
        }

    return _reason


def _ok(request_id: str, session_id: str, event: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"event": event, "session_id": session_id, "request_id": request_id, "data": data}


def _err(request_id: str, session_id: str, code: str, message: str) -> dict[str, Any]:
    return {
        "event": "error",
        "session_id": session_id,
        "request_id": request_id,
        "data": {"code": code, "message": message},
    }


_LABEL_PII_PATTERNS = (
    re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"),
    re.compile(r"\b[6-9]\d{9}\b"),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(r"https?://\S+", re.IGNORECASE),
)


def _private_texts(value: Any) -> list[str]:
    """Collect candidate private strings only for local response filtering."""
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, Mapping):
        return [term for child in value.values() for term in _private_texts(child)]
    if isinstance(value, (list, tuple)):
        return [term for child in value for term in _private_texts(child)]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [str(value)]
    return []


def _neutral_client_label(index: int, protected: list[str]) -> str:
    for label in (f"Form field {index + 1}", f"Control {index + 1}", f"Entry {index + 1}"):
        if not any(len(term) >= 3 and term.casefold() in label.casefold() for term in protected):
            return label
    while True:
        label = f"Control {secrets.token_urlsafe(8)}"
        if not any(len(term) >= 3 and term.casefold() in label.casefold() for term in protected):
            return label


def _safe_client_label(value: Any, index: int, protected: list[str]) -> str:
    fallback = _neutral_client_label(index, protected)
    if not isinstance(value, str) or contains_restricted_secret(value):
        return fallback
    label = " ".join("".join(char for char in value if char.isprintable()).split())
    if not label or any(pattern.search(label) for pattern in _LABEL_PII_PATTERNS):
        return fallback
    folded = label.casefold()
    if any(term.casefold() in folded for term in protected if len(term) >= 2):
        return fallback
    return label[:120]


def _safe_portal_title(value: Any, draft: Any) -> str:
    title = _safe_client_label(value, 0, _private_texts(draft))
    return "Portal" if title.startswith(("Form field ", "Control ", "Entry ")) else title


def _safe_portal_message(_value: Any) -> str:
    # Page-controlled result text is unnecessary to the mobile contract and can
    # contain reflected personal data or diagnostics.
    return "The local demonstration form reported completion."


def _public_ai_issues(issues: Any) -> list[dict[str, str]]:
    if not isinstance(issues, list) or not issues:
        return []
    return [{
        "code": "mapping_needs_review",
        "message": "One or more form fields need manual review.",
    }]


def _public_extracted_fields(fields: Any, draft: Any) -> list[dict[str, Any]]:
    if not isinstance(fields, list):
        return []
    protected = _private_texts(draft)
    for field in fields:
        if not isinstance(field, dict):
            continue
        protected.extend(
            str(field[key]) for key in ("id", "name", "selector")
            if field.get(key) is not None
        )
        options = field.get("options", [])
        if isinstance(options, list):
            protected.extend(
                str(option["value"]) for option in options
                if isinstance(option, dict) and option.get("value") is not None
            )

    allowed_types = {
        "text", "date", "textarea", "select", "select-multiple", "checkbox",
        "radio", "password", "file", "number", "email", "tel", "url", "other",
    }
    result: list[dict[str, Any]] = []
    for index, field in enumerate(fields):
        if not isinstance(field, dict):
            continue
        field_type = str(field.get("type", "other")).casefold()
        result.append({
            "label": (
                _neutral_client_label(index, protected)
                if is_sensitive_field_identifier(field.get("name"))
                or is_sensitive_field_identifier(field.get("id"))
                or is_sensitive_field_identifier(field.get("label"))
                else _safe_client_label(field.get("label"), index, protected)
            ),
            "type": field_type if field_type in allowed_types else "other",
            "required": bool(field.get("required")),
            "multiple": bool(field.get("multiple")),
        })
    return result


def _public_fill_results(results: Any) -> list[dict[str, Any]]:
    if not isinstance(results, list):
        return []
    safe_statuses = {
        "filled", "verification_failed", "missing_selector", "disabled", "read_only",
        "invalid_value", "unsupported", "unsupported_option", "unsupported_multiple_select",
        "disabled_option", "ambiguous_field", "missing_field", "conflicting_values", "fill_failed",
    }
    message_by_status = {
        "filled": "The field was filled and verified.",
        "verification_failed": "The field could not be verified.",
        "disabled": "A disabled field needs manual handling.",
        "read_only": "A read-only field needs manual handling.",
        "unsupported": "This field needs manual handling.",
        "unsupported_option": "The requested option is unavailable.",
        "unsupported_multiple_select": "This multi-select field needs manual handling.",
        "disabled_option": "The requested option is disabled.",
        "ambiguous_field": "The field could not be uniquely identified.",
        "missing_field": "The field could not be identified.",
        "conflicting_values": "Conflicting information needs review.",
        "fill_failed": "The browser could not fill this field.",
        "missing_selector": "The field could not be safely located.",
        "invalid_value": "The value is not valid for this field.",
    }
    safe: list[dict[str, Any]] = []
    for index, item in enumerate(results):
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        status = status if isinstance(status, str) and status in safe_statuses else "fill_failed"
        safe.append({
            "field": f"Form field {index + 1}",
            "status": status,
            "verified": bool(item.get("verified")),
            "message": message_by_status.get(status, "The field needs review."),
        })
    return safe


def _public_validation(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {"valid": False, "native_valid": False, "required_valid": False,
                "values_match_requested": False, "fields": [], "invalid_fields": [],
                "unmatched_requested_fields": []}

    def safe_records(records: Any) -> list[dict[str, Any]]:
        if not isinstance(records, list):
            return []
        output: list[dict[str, Any]] = []
        for index, item in enumerate(records):
            if not isinstance(item, dict):
                continue
            inspection = item.get("inspection_status")
            inspection = (
                inspection
                if isinstance(inspection, str) and inspection in {"ok", "failed", "missing_selector"}
                else "failed"
            )
            output.append({
                "field": f"Form field {index + 1}",
                "valid": bool(item.get("valid")),
                "required_missing": item.get("required_missing") if isinstance(item.get("required_missing"), bool) else None,
                "inspection_succeeded": bool(item.get("inspection_succeeded")),
                "inspection_status": inspection,
                "matches_requested": item.get("matches_requested") if isinstance(item.get("matches_requested"), bool) else None,
                "message": None if item.get("valid") else "The field needs browser validation.",
            })
        return output

    unmatched = result.get("unmatched_requested_fields", [])
    safe_unmatched = []
    if isinstance(unmatched, list):
        for index, item in enumerate(unmatched):
            if not isinstance(item, dict):
                continue
            status = item.get("status")
            if not isinstance(status, str) or status not in {"missing_field", "ambiguous_field", "conflicting_values"}:
                status = "invalid_request"
            safe_unmatched.append({"field": f"Requested value {index + 1}", "status": status})
    return {
        "valid": bool(result.get("valid")),
        "native_valid": bool(result.get("native_valid")),
        "required_valid": bool(result.get("required_valid")),
        "values_match_requested": bool(result.get("values_match_requested")),
        "fields": safe_records(result.get("fields")),
        "invalid_fields": safe_records(result.get("invalid_fields")),
        "unmatched_requested_fields": safe_unmatched,
        "scope_note": (
            "This checks required fields and native HTML constraints only; "
            "it does not verify government-specific business rules."
        ),
    }


class WorkflowRouter:
    """Route application events to the correct handler.

    One instance is shared across all WebSocket connections (via the module-level
    singleton in websocket.py).  It holds no per-connection state; all state lives
    in the per-session WorkflowOrchestrator and InMemorySessionStore.
    """

    def __init__(
        self,
        session_store: InMemorySessionStore,
        *,
        reasoning_function: Any = None,
        response_model: Any = None,
    ) -> None:
        self._store = session_store
        self._reasoning_function = reasoning_function or _make_fallback_reasoning()
        self._response_model = response_model or _OfficialFormMappingResponse or _DemoResponseSchema
        # In-memory mapping of session_id -> last submitted citizen information.
        # This avoids repeatedly patching the store when the same user data is
        # used across multiple workflow steps.
        self._citizen_info: dict[str, dict[str, Any]] = {}

    def close_session(self, sid: str) -> None:
        """Clear in-memory citizen information retained for workflow routing."""
        self._citizen_info.pop(sid, None)

    async def handle_envelope(
        self, websocket: WebSocket, envelope: SessionEnvelope
    ) -> dict[str, Any] | None:
        """Return a stable public error if an internal handler unexpectedly fails."""
        try:
            return await self._dispatch_envelope(websocket, envelope)
        except OrchestratorConfigurationError:
            logger.warning("Workflow session configuration conflict.")
            return _err(
                envelope.request_id,
                envelope.session_id,
                "session_configuration_conflict",
                "The active session configuration cannot be changed.",
            )
        except Exception as exc:
            logger.warning("Workflow event failed (%s).", type(exc).__name__)
            return _err(
                envelope.request_id,
                envelope.session_id,
                "workflow_error",
                "The requested workflow action could not be completed safely.",
            )

    async def _dispatch_envelope(
        self, websocket: WebSocket, envelope: SessionEnvelope
    ) -> dict[str, Any] | None:
        """Dispatch the envelope to the correct handler.

        Returns a dict to send back to the client, or None if the event was
        handled without a reply (not currently used).  Returns the original
        envelope unchanged for unrecognised events (echo fallback).
        """
        event = envelope.event
        sid = envelope.session_id
        rid = envelope.request_id
        data = envelope.data or {}

        if event == "user.text.submit":
            return await self._handle_user_text_submit(sid, rid, data)

        if event == "user.confirm":
            return await self._handle_user_confirm(sid, rid, data)

        # --- Proposed internal events (pending full team agreement) -----------
        # These work for the demo but carry a note in the response.
        _PROPOSED_NOTE = (
            "PROPOSED EVENT – not yet part of the official client contract."
        )

        if event == "form.navigate":
            return await self._handle_form_navigate(sid, rid, data, _PROPOSED_NOTE)

        if event == "form.extract":
            return await self._handle_form_extract(sid, rid, data, _PROPOSED_NOTE)

        if event == "form.fill":
            return await self._handle_form_fill(sid, rid, data, _PROPOSED_NOTE)

        if event == "form.validate":
            return await self._handle_form_validate(sid, rid, data, _PROPOSED_NOTE)

        return _err(
            rid,
            sid,
            "unsupported_event",
            "The requested event is not supported.",
        )

    # ------------------------------------------------------------------
    # Agreed event handlers
    # ------------------------------------------------------------------

    async def _handle_user_text_submit(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Handle user.text.submit – store citizen information as application_draft patch.

        Payload contract (Integration Guide style):
            data = {"field": "name", "value": "Alice", "revision": 0}
          or batch style (proposed Option B, also supported):
            data = {"patch": {"name": "Alice", "dob": "2000-01-01"}, "revision": 0}

        revision is required for optimistic concurrency.
        """
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        revision = data.get("revision")
        if revision is None:
            return _err(
                rid, sid, "missing_revision",
                "data.revision (overall session revision) is required."
            )
        if not isinstance(revision, int):
            return _err(rid, sid, "invalid_revision", "data.revision must be an integer.")

        # Determine patch: batch patch OR single field/value.
        if "patch" in data:
            patch_raw = data["patch"]
            if not isinstance(patch_raw, dict):
                return _err(rid, sid, "invalid_payload", "data.patch must be a JSON object.")
            patch = patch_raw
        elif "field" in data and "value" in data:
            field = data["field"]
            value = data["value"]
            if not isinstance(field, str) or not field.strip():
                return _err(rid, sid, "invalid_payload", "data.field must be a non-empty string.")
            patch = {field: value}
        else:
            return _err(
                rid, sid, "invalid_payload",
                "data must contain either 'patch' (batch) or 'field'+'value' (single field)."
            )

        # Validate the patch keys (credential check etc.)
        try:
            validated_patch = validate_application_draft(patch)
        except ValueError:
            return _err(
                rid, sid, "invalid_draft",
                "The submitted information contains unsupported or restricted data.",
            )

        try:
            existing_state = await self._store.get_session(sid)
            new_state = await self._store.update_session(
                sid,
                updates=SessionUpdate(application_draft_patch=validated_patch),
                expected_revision=revision,
            )
        except SessionNotFoundError:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")
        except SessionConflictError:
            return _err(rid, sid, "stale_revision", "Session revision is stale.")

        draft_changed = False
        if existing_state is not None:
            proposed_draft = dict(existing_state.application_draft)
            proposed_draft.update(validated_patch)
            draft_changed = proposed_draft != existing_state.application_draft

        # Keep a local copy so orchestrator steps can access it without touching the store.
        existing = dict(self._citizen_info.get(sid, {}))
        existing.update(validated_patch)
        self._citizen_info[sid] = existing
        if draft_changed:
            await invalidate_orchestrator_ai_mapping(sid)

        return _ok(rid, sid, "user.text.submit_result", {
            "revision": new_state.revision,
            "draft_revision": new_state.draft_revision,
            "draft_changed": draft_changed,
            "idempotent": not draft_changed,
        })

    async def _handle_user_confirm(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Handle user.confirm – consume the pending confirmation token and submit."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        confirmation_id = data.get("confirmation_id")
        if not isinstance(confirmation_id, str) or not confirmation_id.strip():
            return _err(
                rid, sid, "invalid_payload", "data.confirmation_id must be a non-empty string."
            )

        expected_draft_revision = data.get("expected_draft_revision")
        if expected_draft_revision is not None:
            if (
                not isinstance(expected_draft_revision, int)
                or isinstance(expected_draft_revision, bool)
                or expected_draft_revision < 0
            ):
                return _err(
                    rid,
                    sid,
                    "invalid_payload",
                    "data.expected_draft_revision must be a non-negative integer.",
                )

        orch = get_or_create_orchestrator(sid)
        readiness = await orch.ready_for_submission()
        if not readiness.get("ready", False):
            return _err(
                rid, sid, "not_ready_for_confirmation",
                "The form is not ready for confirmation.",
            )

        try:
            _state, submission_authorization = await self._store.consume_pending_confirmation_for_submission(
                sid,
                confirmation_id=confirmation_id,
                expected_draft_revision=expected_draft_revision,
            )
        except SessionNotFoundError:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")
        except SessionConflictError:
            return _err(rid, sid, "invalid_confirmation", "The confirmation is invalid or no longer current.")

        # The capability exists only after the matching, one-time user token is consumed.
        orch = get_or_create_orchestrator(sid)
        result = await orch.submit(submission_authorization)

        if result.get("success"):
            return _ok(rid, sid, "form.confirm_result", {
                "outcome": "submitted",
                "reference": None,
                "portal_message": _safe_portal_message(result.get("portal_message")),
                "submission_id": result.get("submission_id"),
                "note": "Demonstration only. No official receipt or reference was generated.",
            })
        public_code = result.get("error_code")
        if not isinstance(public_code, str) or public_code not in {
            "submission_state_changed", "submission_not_supported",
            "submission_not_confirmed", "no_submit_button", "submit_error",
        }:
            public_code = "submit_error"
        public_message = {
            "submission_state_changed": "The form changed after review. Review it again before confirming.",
            "submission_not_supported": "Automatic submission is limited to the approved local demo.",
            "submission_not_confirmed": "The local demonstration did not confirm completion.",
            "no_submit_button": "The local demonstration form could not be completed.",
            "submit_error": "The local demonstration could not be completed.",
        }[public_code]
        return {
            "event": "error",
            "session_id": sid,
            "request_id": rid,
            "data": {
                "code": public_code,
                "message": public_message,
                "retry_allowed": False,
                "retry_action": "form.fill",
                "replay_allowed": False,
                "reason": "Confirmation was consumed and replay is disabled after a submission attempt.",
            },
        }

    # ------------------------------------------------------------------
    # Proposed / internal event handlers
    # ------------------------------------------------------------------

    async def _handle_form_navigate(
        self, sid: str, rid: str, data: Any, note: str
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        url = data.get("url")
        if not url:
            # Default to demo form in demo mode.
            url = _DEMO_FORM_URI.as_uri()

        orch = get_or_create_orchestrator(sid)
        result = await orch.navigate(url)

        if result.get("success"):
            state = await self._store.get_session(sid)
            title = _safe_portal_title(result.get("title"), state.application_draft if state else {})
            return _ok(rid, sid, "form.navigate_result", {
                "success": True, "title": title, "_note": note,
            })
        return _err(
            rid, sid,
            "navigation_error",
            "The requested page could not be opened.",
        )

    async def _handle_form_extract(
        self, sid: str, rid: str, data: Any, note: str
    ) -> dict[str, Any]:
        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")
        orch = get_or_create_orchestrator(sid)
        result = await orch.extract()

        if result.get("success"):
            public_fields = _public_extracted_fields(result.get("fields"), state.application_draft)
            return _ok(rid, sid, "form.extract_result", {
                "success": True,
                "field_count": len(public_fields),
                "fields": public_fields,
                "_note": note,
            })
        return _err(
            rid, sid,
            "extraction_error",
            "The page fields could not be inspected.",
        )

    async def _handle_form_fill(
        self, sid: str, rid: str, data: Any, note: str
    ) -> dict[str, Any]:
        """Handle form.fill – run AI mapping then fill the form.

        The client sends an empty data payload (or omits AI suggestions entirely).
        The backend fetches the citizen information from the store and runs the
        AI adapter.  It then fills the form and returns a summary for review.
        After this step the backend creates a pending confirmation automatically
        (via session.create_pending_confirmation).
        """
        # Always read the authoritative draft and revision from the store.
        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")
        citizen_info = dict(state.application_draft)
        self._citizen_info[sid] = citizen_info

        if not citizen_info:
            return _err(
                rid, sid, "missing_citizen_info",
                "Submit citizen information via user.text.submit before filling."
            )

        orch = get_or_create_orchestrator(sid)

        # 2. Run the request-scoped V1 reference contract. The current M4
        # two-argument reasoner is intentionally not called until it supports it.
        ai_result = await orch.ai_map(
            user_information=citizen_info,
            reasoning_function=self._reasoning_function,
            response_model=self._response_model,
            request_id=rid,
            draft_revision=state.draft_revision,
            task_type="form_filling",
        )
        ai_status = ai_result.get("status", "failed")
        if not isinstance(ai_status, str) or ai_status not in {"ok", "partial", "blocked", "failed"}:
            ai_status = "failed"

        # 3. Only the orchestrator's private, independently validated values
        # can reach FormFiller. The router never receives those values.
        fill_result = await orch.fill(draft_revision=state.draft_revision)
        fill_success = bool(fill_result.get("success", False))

        # 4. Validate the filled form.
        validate_result = await orch.validate(draft_revision=state.draft_revision)
        validate_ok = bool(validate_result.get("valid", False))

        # 5. Get session state for creating a pending confirmation.
        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        ai_ready = bool(ai_result.get("ready_for_review", False))
        ready_for_review = ai_ready and fill_success and validate_ok
        snapshot_result: dict[str, Any] = {"success": False}
        if ready_for_review:
            snapshot_result = await orch.capture_confirmation_state(
                draft_revision=state.draft_revision
            )
            ready_for_review = bool(snapshot_result.get("success"))

        # 6. Create a pending confirmation token (backend-initiated).
        summary: dict[str, Any] = {
            "ai_status": ai_status,
            "ai_issues": _public_ai_issues(ai_result.get("issues", [])),
            "fill_success": fill_success,
            "fill_results": _public_fill_results(fill_result.get("results", [])),
            "validation_ok": validate_ok,
            "validation_summary": {
                "native_valid": validate_result.get("native_valid"),
                "required_valid": validate_result.get("required_valid"),
            },
            "ready_for_review": ready_for_review,
            "_note": note,
            "_ai_note": "The V1 mapping request contains opaque references only.",
        }

        # Create confirmation only after a complete, validated, review-ready fill.
        if ready_for_review:
            try:
                new_state = await self._store.create_pending_confirmation(
                    sid, expected_revision=state.revision
                )
                pending = new_state.pending_confirmation
                summary["confirmation_id"] = (
                    pending.confirmation_id if pending else None
                )
                summary["revision"] = new_state.revision
                summary["draft_revision"] = new_state.draft_revision
            except SessionNotFoundError:
                summary["confirmation_warning"] = "The session expired before confirmation could be prepared."
            except SessionConflictError:
                summary["confirmation_warning"] = "The draft changed before confirmation could be prepared."

        return _ok(rid, sid, "form.fill_result", summary)

    async def _handle_form_validate(
        self, sid: str, rid: str, data: Any, note: str
    ) -> dict[str, Any]:
        orch = get_or_create_orchestrator(sid)
        result = await orch.validate()
        return _ok(rid, sid, "form.validation_result", {
            **_public_validation(result), "_note": note,
        })
