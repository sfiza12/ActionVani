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
from pathlib import Path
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
from app.workflow_orchestrator import close_orchestrator, get_or_create_orchestrator

logger = logging.getLogger("actionvani.workflow_router")

# Local demo form.
_DEMO_FORM_URI = Path(__file__).parent.parent / "test_form.html"

# Try importing Member 4's official schemas and reasoning mock.
try:
    import sys
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    from backend.ai.common.schemas import FormMappingResponse as _OfficialFormMappingResponse
    from backend.ai.reasoning.mock import process_form_fields as _official_process_form_fields
    _MEMBER4_AI_AVAILABLE = True
except ImportError:
    _OfficialFormMappingResponse = None
    _official_process_form_fields = None
    _MEMBER4_AI_AVAILABLE = False

# Deterministic fallback reasoning function used when no real AI provider is
# available.  It maps known test-form field names to the citizen information
# supplied via user.text.submit.  This is NOT a real AI call.
_FALLBACK_REASONING_ACTIVE = not _MEMBER4_AI_AVAILABLE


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


def _make_fallback_reasoning(user_info: dict[str, Any]):
    """Return a synchronous reasoning function that maps demo form fields deterministically."""

    def _reason(fields: list[dict[str, Any]], safe_info: dict[str, Any]) -> Any:
        """Deterministic demonstration mapping – not a real AI call.

        Returns a dict matching the FormMappingResponse schema expected by
        DOMAIAdapter.  Only name, dob, gender, and agreement are mapped; all
        other fields go to manual_handling.
        """
        suggested = []
        missing = []
        manual = []

        field_map = {
            (f.get("name") or f.get("id") or "").lower(): f
            for f in fields
        }

        # Build reverse lookup: canonical_key -> token
        for canonical in ("name", "dob", "gender", "agreement"):
            if canonical in field_map:
                f = field_map[canonical]
                # Look for a matching token in safe_info
                token = None
                for key, tok in safe_info.items():
                    if key.lower().replace("-", "_") in (canonical, canonical.replace("_", "")):
                        token = tok
                        break
                if token is None:
                    token = safe_info.get(canonical)

                if token is not None:
                    suggested.append({
                        "target_field": canonical,
                        "field_id": f.get("id") or canonical,
                        "value": token,
                        "status": "suggested",
                        "field_type": f.get("type", "text"),
                        "selector": f.get("selector"),
                        "label": f.get("label"),
                        "confidence": "high",
                        "reasoning": f"Matched citizen field '{canonical}' to form field.",
                        "clarification_prompt": None,
                        "candidate_values": None,
                    })
                else:
                    missing.append({
                        "target_field": canonical,
                        "field_id": f.get("id") or canonical,
                        "value": None,
                        "status": "missing",
                        "field_type": f.get("type", "text"),
                        "selector": f.get("selector"),
                        "label": f.get("label"),
                        "confidence": None,
                        "reasoning": f"No value provided for '{canonical}'.",
                        "clarification_prompt": None,
                        "candidate_values": None,
                    })

        # Everything else goes to manual_handling.
        handled = {s["target_field"] for s in suggested} | {m["target_field"] for m in missing}
        for f in fields:
            fname = (f.get("name") or f.get("id") or "").lower()
            if fname and fname not in handled:
                manual.append({
                    "target_field": fname,
                    "field_id": f.get("id") or fname,
                    "value": None,
                    "status": "manual_handling",
                    "field_type": f.get("type", "text"),
                    "selector": f.get("selector"),
                    "label": f.get("label"),
                    "confidence": None,
                    "reasoning": "No automated mapping available.",
                    "clarification_prompt": None,
                    "candidate_values": None,
                })

        ready = not missing and not manual
        return {
            "status": "ready" if ready else "pending",
            "suggested_mappings": suggested,
            "missing_fields": missing,
            "ambiguous_mappings": [],
            "manual_handling": manual,
            "ready_for_review": ready,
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


class WorkflowRouter:
    """Route application events to the correct handler.

    One instance is shared across all WebSocket connections (via the module-level
    singleton in websocket.py).  It holds no per-connection state; all state lives
    in the per-session WorkflowOrchestrator and InMemorySessionStore.
    """

    def __init__(self, session_store: InMemorySessionStore) -> None:
        self._store = session_store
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
            f"Event '{event}' is not supported.",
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
        except ValueError as exc:
            return _err(rid, sid, "invalid_draft", str(exc))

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
                rid,
                sid,
                "not_ready_for_confirmation",
                readiness.get("reason", "The form is not ready for confirmation."),
            )

        try:
            await self._store.consume_pending_confirmation(
                sid,
                confirmation_id=confirmation_id,
                expected_draft_revision=expected_draft_revision,
            )
        except SessionNotFoundError:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")
        except SessionConflictError as exc:
            return _err(rid, sid, "invalid_confirmation", str(exc))

        # Token consumed – now submit via the orchestrator.
        orch = get_or_create_orchestrator(sid)
        result = await orch.submit()

        if result.get("success"):
            return _ok(rid, sid, "form.confirm_result", {
                "outcome": "submitted",
                "reference": result.get("reference"),
                "portal_message": result.get("portal_message"),
                "submission_id": result.get("submission_id"),
                "note": result.get("note"),
            })
        return {
            "event": "error",
            "session_id": sid,
            "request_id": rid,
            "data": {
                "code": result.get("error_code", "submit_error"),
                "message": result.get("error", "Submission failed."),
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
            return _ok(rid, sid, "form.navigate_result", {**result, "_note": note})
        return _err(
            rid, sid,
            result.get("error_code", "navigation_error"),
            result.get("error", "Navigation failed."),
        )

    async def _handle_form_extract(
        self, sid: str, rid: str, data: Any, note: str
    ) -> dict[str, Any]:
        orch = get_or_create_orchestrator(sid)
        result = await orch.extract()

        if result.get("success"):
            return _ok(rid, sid, "form.extract_result", {**result, "_note": note})
        return _err(
            rid, sid,
            result.get("error_code", "extraction_error"),
            result.get("error", "Extraction failed."),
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
        # 1. Get citizen information.
        citizen_info = self._citizen_info.get(sid, {})
        if not citizen_info:
            # Try to load from store.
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

        # 2. Run AI mapping using Member 4's reasoning module when available.
        if _MEMBER4_AI_AVAILABLE and _official_process_form_fields is not None:
            reasoning_fn = _official_process_form_fields
            response_schema = _OfficialFormMappingResponse
            ai_source_note = "Member 4 deterministic mock AI (backend.ai.reasoning.mock.process_form_fields)"
        else:
            reasoning_fn = _make_fallback_reasoning(citizen_info)
            response_schema = _DemoResponseSchema
            ai_source_note = "Fallback deterministic reasoning"

        ai_result = await orch.ai_map(
            user_information=citizen_info,
            reasoning_function=reasoning_fn,
            response_model=response_schema,
        )
        ai_status = ai_result.get("status", "failed")
        ai_values = ai_result.get("values", {})

        # 3. Fill the form with validated AI values.
        fill_result = await orch.fill(ai_values)
        fill_success = fill_result.get("success", False)

        # 4. Validate the filled form.
        validate_result = await orch.validate(ai_values)
        validate_ok = validate_result.get("valid", False)

        # 5. Get session state for creating a pending confirmation.
        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        ai_ready = bool(ai_result.get("ready_for_review", False))
        ready_for_review = ai_ready and fill_success and validate_ok

        # 6. Create a pending confirmation token (backend-initiated).
        summary: dict[str, Any] = {
            "ai_status": ai_status,
            "ai_issues": ai_result.get("issues", []),
            "fill_success": fill_success,
            "fill_results": fill_result.get("results", []),
            "validation_ok": validate_ok,
            "validation_summary": {
                "native_valid": validate_result.get("native_valid"),
                "required_valid": validate_result.get("required_valid"),
            },
            "ready_for_review": ready_for_review,
            "_note": note,
            "_ai_note": (
                f"AI mapping used: {ai_source_note}."
            ),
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
            except (SessionNotFoundError, SessionConflictError) as exc:
                summary["confirmation_warning"] = str(exc)

        return _ok(rid, sid, "form.fill_result", summary)

    async def _handle_form_validate(
        self, sid: str, rid: str, data: Any, note: str
    ) -> dict[str, Any]:
        orch = get_or_create_orchestrator(sid)
        result = await orch.validate()
        return _ok(rid, sid, "form.validation_result", {**result, "_note": note})
