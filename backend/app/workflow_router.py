"""Route validated session envelopes to the appropriate workflow handler.

The WorkflowRouter sits between SessionManager (which owns session lifecycle
and validates the envelope) and WorkflowOrchestrator (which runs Playwright).

Event-name policy:
- session.start / session.ready – handled exclusively by SessionManager.
- user.text.submit              – agreed integration contract (Member 2 guide).
- client.text.test              – bounded, non-persisted connectivity acknowledgment.
- user.confirm                  – agreed integration contract (Member 2 guide).
- form.navigate / form.extract / form.fill / form.validate are proposed events
  accepted by this router but are NOT part of the current Flutter client
  request flow. The router emits a note in their responses that they are not
  part of the official client contract.
- Any unrecognised event returns a structured ``unsupported_event`` error.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
import secrets
import os
import sys
from collections.abc import Mapping
from typing import Any

from fastapi import WebSocket

from app.ai_bridge import classify_user_intent
from app.banking_service import (
    is_approved_synthetic_banking_fixture,
    is_demo_banking_permitted,
    is_demo_portal_origin,
    is_encrypted_transport,
    is_synthetic_demo_banking_allowed,
    validate_banking_payload,
)
from app.candidate_resolver import (
    _normalize_canonical_date,
    build_section_candidate_values,
    resolve_pending_field_candidates,
    resolve_pending_field_from_documents,
)
from app.conversational_reasoner import ReasoningContext, conversational_reasoner
from app.conversational_resolver import format_friendly_validation_error, format_natural_question
from app.dialogue_state import dialogue_state_manager
from app.field_validator import revalidate_application_draft, validate_field_value
from app.i18n import localized_field_label, localized_option_label, normalize_language, t
from app.nl_extractor import extract_conversational_fields
from app.semantic_input import semantic_input_processor
from app.profile_store import profile_store
from app.receipt_store import receipt_store
from app.requirement_engine import evaluate_requirements
from app.session_models import SessionStatus, SessionUpdate
from app.session_protocol import SessionEnvelope
from app.session_store import (
    InMemorySessionStore,
    SessionConflictError,
    SessionNotFoundError,
    validate_application_draft,
)
from app.sensitive_data import contains_restricted_secret, is_sensitive_field_identifier
from app.workflow_commands import parse_workflow_command
from browser.security import SecurityPolicy, get_demo_portal_config
from app.workflow_orchestrator import (
    OrchestratorConfigurationError,
    close_orchestrator,
    get_or_create_orchestrator,
    invalidate_orchestrator_ai_mapping,
)

logger = logging.getLogger("actionvani.workflow_router")

# Local demo form.
_DEMO_FORM_URI = (Path(__file__).parent.parent / "demo_scholarship_form.html").resolve()


def _to_iso_date_str(val: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\s*", val)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return val.strip()

# Make the shared backend.ai package importable both when started from the
# repository root and when uvicorn is started from the backend directory.
_repo_root = str(Path(__file__).resolve().parents[2])
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)

from backend.ai.common.schemas import FormMappingResponse as _OfficialFormMappingResponse
from backend.ai.reasoning.process import process_contract_v1 as _process_contract_v1


class _DemoValidatedResponse:
    """Wrapper matching Member 4's Pydantic response model contract."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        import copy
        return copy.deepcopy(self._data)


class _DemoResponseSchema:
    """Explicit schema double retained for deterministic legacy fallback tests."""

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
        if "address" in normalized:
            return "address"
        if "study mode" in normalized or "studymode" in normalized:
            return "study_mode"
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


_ORDERED_CONVERSATIONAL_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("name", "full name", "What is your full name?"),
    ("dob", "date of birth", "What is your date of birth? (e.g., 23 April 2002)"),
    ("gender", "gender", "What is your gender? (Male, Female, or Other)"),
)


def _build_missing_field_prompt(
    *,
    citizen_info: Mapping[str, Any],
    fill_results: Any,
    ready_for_review: bool,
) -> tuple[list[str], list[str], str | None, str | None]:
    """Compute missing fields, manual-review fields, and the next conversational question."""
    missing: list[str] = []
    saved_labels: list[str] = []
    next_q_map: dict[str, str] = {}

    for key, label, question in _ORDERED_CONVERSATIONAL_FIELDS:
        val = citizen_info.get(key)
        if isinstance(val, str) and val.strip():
            saved_labels.append(label)
        else:
            missing.append(key)
            next_q_map[key] = question

    manual_review: list[str] = []
    if isinstance(fill_results, list):
        for item in fill_results:
            if not isinstance(item, Mapping):
                continue
            status = str(item.get("status") or "")
            if status in {"unsupported", "unsupported_multiple_select"}:
                manual_review.append("consent_or_manual_control")
                break

    if missing:
        pending = missing[0]
        question = next_q_map[pending]
        if saved_labels:
            joined = (
                saved_labels[0]
                if len(saved_labels) == 1
                else ", ".join(saved_labels[:-1]) + f" and {saved_labels[-1]}"
            )
            verb = "is" if len(saved_labels) == 1 else "are"
            next_question = f"Your {joined} {verb} saved. {question}"
        else:
            next_question = question
        return missing, manual_review, pending, next_question

    if manual_review or not ready_for_review:
        if not manual_review:
            manual_review.append("consent_or_manual_control")
        return (
            [],
            manual_review,
            None,
            "Your full name, date of birth, and gender are saved. Manual consent review is required before submission.",
        )

    return [], [], None, None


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
        self._reasoning_function = (
            reasoning_function if reasoning_function is not None else _process_contract_v1
        )
        self._response_model = (
            response_model if response_model is not None else _OfficialFormMappingResponse
        )
        # In-memory mapping of session_id -> last submitted citizen information.
        # This avoids repeatedly patching the store when the same user data is
        # used across multiple workflow steps.
        self._citizen_info: dict[str, dict[str, Any]] = {}
        self._session_users: dict[str, str] = {}
        self._session_intents: dict[str, str] = {}
        self._session_uploaded_docs: dict[str, list[str]] = {}
        self._session_transport_encrypted: dict[str, bool] = {}
        self._session_languages: dict[str, str] = {}
        self._session_locks: dict[str, asyncio.Lock] = {}
        self._session_workflow_seq: dict[str, int] = {}
        self._session_websockets: dict[str, WebSocket] = {}
        self._session_active_exec: dict[str, bool] = {}
        self._session_last_result: dict[str, dict[str, Any]] = {}

    def _get_session_lock(self, sid: str) -> asyncio.Lock:
        lock = self._session_locks.get(sid)
        if lock is None:
            lock = asyncio.Lock()
            self._session_locks[sid] = lock
        return lock

    def _next_workflow_seq(self, sid: str) -> int:
        seq = self._session_workflow_seq.get(sid, 0) + 1
        self._session_workflow_seq[sid] = seq
        return seq

    async def _emit_progress(
        self,
        sid: str,
        rid: str,
        *,
        phase: str,
        section_title: str,
        message: str,
    ) -> None:
        ws = self._session_websockets.get(sid)
        if ws is None:
            return
        try:
            await ws.send_json(
                _ok(
                    rid,
                    sid,
                    "workflow.progress",
                    {
                        "phase": phase,
                        "section_title": section_title,
                        "portal_message": message,
                        "workflow_seq": self._session_workflow_seq.get(sid, 0),
                    },
                )
            )
        except Exception:
            pass

    def close_session(self, sid: str) -> None:
        """Clear in-memory citizen information retained for workflow routing."""
        self._citizen_info.pop(sid, None)
        self._session_users.pop(sid, None)
        self._session_intents.pop(sid, None)
        self._session_uploaded_docs.pop(sid, None)
        self._session_transport_encrypted.pop(sid, None)
        self._session_languages.pop(sid, None)
        self._session_locks.pop(sid, None)
        self._session_workflow_seq.pop(sid, None)
        self._session_websockets.pop(sid, None)
        self._session_active_exec.pop(sid, None)
        self._session_last_result.pop(sid, None)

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
        if isinstance(data, dict) and isinstance(data.get("language"), str) and data["language"].strip():
            self._session_languages[sid] = normalize_language(data["language"])
        if websocket is not None:
            self._session_websockets[sid] = websocket
            self._session_transport_encrypted[sid] = is_encrypted_transport(
                scheme=getattr(websocket.url, "scheme", None),
                headers=getattr(websocket, "headers", None),
                client_host=getattr(getattr(websocket, "client", None), "host", None),
            )

        if event == "session.language":
            lang = self._session_languages.get(sid, "en")
            orch = get_or_create_orchestrator(sid)
            pending_q = orch._pending_question if orch else None
            if isinstance(pending_q, dict):
                pending_q = self._localize_pending_question(dict(pending_q), lang)
            return _ok(
                rid,
                sid,
                "session.language_updated",
                {
                    "language": lang,
                    "message": t("language_updated", lang),
                    "pending_question": pending_q,
                },
            )

        if event == "user.text.submit":
            return await self._handle_user_text_submit(sid, rid, data)

        if event == "client.text.test":
            return self._handle_client_text_test(sid, rid, data)

        if event == "user.confirm":
            return await self._handle_user_confirm(sid, rid, data)

        if event == "user.consent":
            return await self._handle_user_consent(sid, rid, data)

        if event == "intent.classify":
            return self._handle_intent_classify(sid, rid, data)

        if event == "profile.preload":
            return await self._handle_profile_preload(sid, rid, data)

        if event == "form.upload_document":
            return await self._handle_form_upload_document(sid, rid, data)

        if event == "documents.execute":
            return await self._handle_documents_execute(sid, rid, data)

        if event == "bank.submit":
            return await self._handle_bank_submit(sid, rid, data)

        if event == "bank.manual_check":
            return await self._handle_bank_manual_check(sid, rid, data)

        if event == "preview.fetch":
            return await self._handle_preview_fetch(sid, rid, data)

        if event == "preview.confirm_review":
            return await self._handle_preview_confirm_review(sid, rid, data)

        if event == "captcha.verify":
            return await self._handle_captcha_verify(sid, rid, data)

        if event == "captcha.refresh":
            return await self._handle_captcha_refresh(sid, rid, data)

        if event == "declaration.fetch":
            return await self._handle_declaration_fetch(sid, rid, data)

        if event == "declaration.accept":
            return await self._handle_declaration_accept(sid, rid, data)

        if event == "submission.execute":
            return await self._handle_submission_execute(sid, rid, data)

        if event == "receipt.retry_download":
            return await self._handle_receipt_retry_download(sid, rid, data)

        if event == "application.status_check":
            return await self._handle_application_status_check(sid, rid, data)

        # --- Proposed internal events (pending full team agreement) -----------
        # These work for the demo but carry a note in the response.
        _PROPOSED_NOTE = (
            "PROPOSED EVENT – not yet part of the official client contract."
        )

        if event == "form.navigate":
            return await self._handle_form_navigate(sid, rid, data, _PROPOSED_NOTE)

        if event == "portal.login":
            async with self._get_session_lock(sid):
                return await self._handle_portal_login(sid, rid, data)

        if event == "portal.register":
            async with self._get_session_lock(sid):
                return await self._handle_portal_register(sid, rid, data)

        if event == "portal.unlink":
            return await self._handle_portal_unlink(sid, rid, data)

        if event == "section.execute":
            async with self._get_session_lock(sid):
                self._session_active_exec[sid] = True
                try:
                    return await self._handle_section_execute(sid, rid, data)
                finally:
                    self._session_active_exec[sid] = False

        if event == "section.answer":
            async with self._get_session_lock(sid):
                self._session_active_exec[sid] = True
                try:
                    return await self._handle_section_answer(sid, rid, data)
                finally:
                    self._session_active_exec[sid] = False

        if event == "workflow.control":
            async with self._get_session_lock(sid):
                self._session_active_exec[sid] = True
                try:
                    return await self._handle_workflow_control(sid, rid, data)
                finally:
                    self._session_active_exec[sid] = False

        if event == "workflow.state_sync":
            return await self._handle_workflow_state_sync(sid, rid, data)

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

    def _handle_intent_classify(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Classify a natural-language citizen request using Member 4's module."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        transcript = data.get("transcript")
        if not isinstance(transcript, str) or not transcript.strip():
            return _err(
                rid, sid, "invalid_payload", "data.transcript must be a non-empty string."
            )
        try:
            result = classify_user_intent(transcript)
        except ValueError:
            return _err(
                rid,
                sid,
                "invalid_draft",
                "Sensitive credentials cannot be processed through intent classification.",
            )
        if not result.get("clarification_required"):
            intent_name = str(result.get("intent") or "")
            self._session_intents[sid] = intent_name
            if intent_name == "scholarship_application":
                demo_portal = get_demo_portal_config()
                if demo_portal.enabled:
                    result = {
                        **result,
                        "demo_portal_enabled": True,
                        "target_portal": "nssap",
                    }
        return _ok(rid, sid, "intent.classify_result", result)

    @staticmethod
    def _handle_client_text_test(
        sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Acknowledge a non-sensitive connectivity test without storing it."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        text = data.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            return _err(
                rid,
                sid,
                "invalid_payload",
                "data.text must be a non-empty string of at most 500 characters.",
            )
        return _ok(rid, sid, "client.text.test_result", {
            "message": "Message received successfully by ActionVani backend.",
        })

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

        # Determine patch: batch patch, single field/value, or natural-language text.
        extracted_keys: list[str] = []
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
        elif isinstance(data.get("text"), str):
            pending_field = (
                data.get("pending_field")
                if isinstance(data.get("pending_field"), str)
                else None
            )
            nl_result = extract_conversational_fields(
                data["text"], pending_field=pending_field
            )
            if nl_result["sensitive"]:
                return _err(
                    rid,
                    sid,
                    "invalid_draft",
                    "The submitted information contains unsupported or restricted data.",
                )
            patch = nl_result["fields"]
            if not patch:
                cmd = parse_workflow_command(data["text"])
                if cmd:
                    return await self._handle_workflow_control(
                        sid, rid, {"action": cmd["action"], "confirm": False}
                    )
                state = await self._store.get_session(sid)
                if state is None:
                    return _err(rid, sid, "session_not_found", "Session not found or expired.")
                orch = get_or_create_orchestrator(sid)
                r_ctx = ReasoningContext(
                    user_message=data["text"],
                    language=self._session_languages.get(sid, "en"),
                    workflow_phase=str(orch._section_state or "idle"),
                    current_section=str((orch._pending_question or {}).get("section_title") or ""),
                    pending_field=pending_field,
                    completed_fields=sorted(state.application_draft.keys()),
                )
                r_dec = conversational_reasoner.reason(r_ctx)
                ctrl_map = {
                    "pause_workflow": "pause_workflow",
                    "resume_workflow": "resume_workflow",
                    "restart_workflow": "restart_application",
                    "cancel_workflow": "cancel_application",
                    "summarize_progress": "refresh_status",
                    "explain_missing": "summarize_missing",
                    "use_uploaded_docs": "use_uploaded_docs",
                    "check_manual_banking": "check_manual_banking",
                }
                if r_dec.action in ctrl_map:
                    return await self._handle_workflow_control(
                        sid, rid, {"action": ctrl_map[r_dec.action], "confirm": False}
                    )
                return _ok(rid, sid, "user.text.submit_result", {
                    "revision": state.revision,
                    "draft_revision": state.draft_revision,
                    "draft_changed": False,
                    "idempotent": True,
                    "extracted_fields": [],
                    "collected_fields": sorted(state.application_draft.keys()),
                    "clarification_required": True,
                    "clarification_message": r_dec.response_text or nl_result["clarification_message"],
                })
            extracted_keys = sorted(patch.keys())
        else:
            return _err(
                rid, sid, "invalid_payload",
                "data must contain 'patch', 'field'+'value', or 'text'."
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
            "extracted_fields": extracted_keys or sorted(validated_patch.keys()),
            "collected_fields": sorted(new_state.application_draft.keys()),
            "draft_fields": dict(new_state.application_draft),
            "clarification_required": False,
        })

    async def _handle_user_consent(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Apply explicit user consent and prepare pending confirmation when valid."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if data.get("confirmed") is not True:
            return _err(
                rid,
                sid,
                "consent_required",
                "Explicit user consent (confirmed=true) is required.",
            )
        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        revision = data.get("revision")
        if isinstance(revision, int) and revision != state.revision:
            return _err(rid, sid, "stale_revision", "Session revision is stale.")

        missing_fields, _, pending_field, next_question = _build_missing_field_prompt(
            citizen_info=state.application_draft,
            fill_results=[],
            ready_for_review=False,
        )
        if missing_fields:
            return _err(
                rid,
                sid,
                "missing_required_fields",
                next_question or f"Missing required field: {pending_field}.",
            )

        orch = get_or_create_orchestrator(sid)
        consent_res = await orch.confirm_manual_consent(
            confirmed=True, draft_revision=state.draft_revision
        )
        if not consent_res.get("valid", False):
            return _err(
                rid,
                sid,
                "consent_validation_failed",
                "Consent could not be applied to the current form state.",
            )

        snap = await orch.capture_confirmation_state(
            draft_revision=state.draft_revision
        )
        if not snap.get("success", False):
            return _err(
                rid,
                sid,
                "not_ready_for_confirmation",
                "The form is not ready for confirmation.",
            )

        try:
            new_state = await self._store.create_pending_confirmation(
                sid, expected_revision=state.revision
            )
        except SessionNotFoundError:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")
        except SessionConflictError:
            return _err(
                rid,
                sid,
                "stale_revision",
                "The draft changed before consent could be recorded.",
            )

        pending = new_state.pending_confirmation
        return _ok(rid, sid, "user.consent_result", {
            "consent_confirmed": True,
            "ready_for_review": pending is not None,
            "confirmation_id": pending.confirmation_id if pending else None,
            "revision": new_state.revision,
            "draft_revision": new_state.draft_revision,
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
            submission_id = result.get("submission_id")
            portal_message = _safe_portal_message(result.get("portal_message"))
            note = "Demonstration only. No official receipt or reference was generated."
            receipt_record = (
                receipt_store.create_demo_receipt(
                    submission_id=str(submission_id),
                    portal_message=portal_message,
                    note=note,
                    user_id=self._session_users.get(sid),
                )
                if isinstance(submission_id, str)
                else None
            )
            return _ok(rid, sid, "form.confirm_result", {
                "outcome": "submitted",
                "reference": None,
                "portal_message": portal_message,
                "submission_id": submission_id,
                "receipt_available": receipt_record is not None,
                "receipt_url": (
                    f"/api/receipts/{submission_id}" if receipt_record is not None else None
                ),
                "note": note,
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
        demo_portal = get_demo_portal_config()
        demo_policy = (
            SecurityPolicy(allowed_origins=[demo_portal.origin])
            if demo_portal.enabled and demo_portal.origin is not None
            else None
        )
        targets_demo_portal = False
        if demo_portal.enabled:
            if not url and (
                self._session_intents.get(sid) == "scholarship_application"
                or data.get("target_portal") == "nssap"
            ):
                targets_demo_portal = True
            elif isinstance(url, str) and demo_policy is not None and demo_policy.is_origin_allowed(url):
                targets_demo_portal = True

        if targets_demo_portal:
            token = data.get("auth_token")
            bound_user_id = self._session_users.get(sid)
            if isinstance(token, str) and token.strip():
                auth_user = profile_store.authenticate_token(token)
                if auth_user is None:
                    return _err(
                        rid,
                        sid,
                        "unauthorized",
                        "Valid auth_token is required to open the scholarship portal.",
                    )
                if bound_user_id is not None and bound_user_id != auth_user["user_id"]:
                    return _err(rid, sid, "unauthorized", "Session user mismatch.")
                self._session_users[sid] = auth_user["user_id"]
            elif bound_user_id is None:
                return _err(
                    rid,
                    sid,
                    "unauthorized",
                    "Valid auth_token is required to open the scholarship portal.",
                )
            url = demo_portal.url
        elif not url:
            # Default to demo form in demo mode.
            url = _DEMO_FORM_URI.as_uri()

        orch = get_or_create_orchestrator(sid)
        orch.bind_user(self._session_users.get(sid))
        result = await orch.navigate(url, advance_to_login=targets_demo_portal)

        if result.get("success"):
            state = await self._store.get_session(sid)
            title = _safe_portal_title(result.get("title"), state.application_draft if state else {})
            if result.get("is_demo_portal"):
                bound_uid = self._session_users.get(sid)
                portal_origin = str(demo_portal.url or "http://localhost:3000").rstrip("/")
                linked_account = (
                    profile_store.get_portal_account(
                        user_id=bound_uid,
                        portal_origin=portal_origin,
                    )
                    if bound_uid
                    else None
                )
                has_linked = bool(linked_account)
                linked_user = linked_account.get("portal_username") if isinstance(linked_account, dict) else None
                p_state = result.get("portal_state")
                req_login = bool(result.get("requires_login"))
                portal_msg = result.get("portal_message")
                quick_replies: list[str] = []
                if p_state == "dashboard_saved_draft":
                    quick_replies = ["Resume Application", "Start from Scratch"]
                    portal_msg = (
                        "An existing unsubmitted scholarship draft was found on your NSSAP account. "
                        "Would you like to resume it or start from scratch?"
                    )
                elif req_login:
                    if has_linked and linked_user:
                        quick_replies = ["Login", "Register Account"]
                        portal_msg = (
                            f"Please sign in to your linked NSSAP account ({linked_user}) to continue, "
                            "or register a new NSSAP account."
                        )
                    else:
                        quick_replies = ["Register Account", "Login"]
                        portal_msg = (
                            "No NSSAP portal account is linked yet. Register a new NSSAP account "
                            "or sign in to an existing one to start your scholarship application."
                        )
                return _ok(rid, sid, "form.navigate_result", {
                    "success": True,
                    "title": title,
                    "portal_state": p_state,
                    "requires_login": req_login,
                    "has_linked_portal_account": has_linked,
                    "linked_portal_username": linked_user,
                    "quick_replies": quick_replies,
                    "portal_message": portal_msg,
                    "section_title": result.get("section_title"),
                    "fields": result.get("fields", []),
                    "stop_after_navigate": True,
                    "_note": note,
                })
            return _ok(rid, sid, "form.navigate_result", {
                "success": True, "title": title, "_note": note,
            })
        return _err(
            rid, sid,
            "navigation_error",
            result.get("error") or "The requested page could not be opened.",
        )

    async def _handle_portal_login(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Authenticate on the active NSSAP portal without storing credentials."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        demo_portal = get_demo_portal_config()
        if not demo_portal.enabled:
            return _err(
                rid,
                sid,
                "navigation_not_allowed",
                "Demo portal is not enabled.",
            )

        token = data.get("auth_token")
        bound_user_id = self._session_users.get(sid)
        if isinstance(token, str) and token.strip():
            auth_user = profile_store.authenticate_token(token)
            if auth_user is None:
                return _err(
                    rid,
                    sid,
                    "unauthorized",
                    "Valid auth_token is required for portal sign-in.",
                )
            if bound_user_id is not None and bound_user_id != auth_user["user_id"]:
                return _err(rid, sid, "unauthorized", "Session user mismatch.")
            bound_user_id = auth_user["user_id"]
            self._session_users[sid] = bound_user_id
        elif bound_user_id is None:
            return _err(
                rid,
                sid,
                "unauthorized",
                "Valid auth_token is required for portal sign-in.",
            )

        username = data.get("username")
        password = data.get("password")
        if (
            not isinstance(username, str)
            or not username.strip()
            or not isinstance(password, str)
            or not password.strip()
        ):
            return _err(
                rid,
                sid,
                "invalid_payload",
                "Both username and password are required.",
            )

        orch = get_or_create_orchestrator(sid)
        orch.bind_user(bound_user_id)
        result = await orch.portal_login(
            username=username.strip(),
            password=password,
        )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result.get("error_code")),
                str(result.get("error") or "Portal sign-in failed."),
            )

        if result.get("success") and bound_user_id:
            try:
                profile_store.link_portal_account(
                    user_id=bound_user_id,
                    portal_origin=str(demo_portal.url or "http://localhost:3000").rstrip("/"),
                    portal_username=username.strip(),
                    account_label="NSSAP Demo Portal",
                )
            except Exception:
                pass

        fields = result.get("fields", [])
        p_state = result.get("portal_state")
        quick_replies = (
            ["Resume Application", "Start from Scratch"]
            if p_state == "dashboard_saved_draft"
            else (["Login", "Register Account"] if result.get("requires_login") else [])
        )
        return _ok(
            rid,
            sid,
            "portal.login_result",
            {
                "success": bool(result.get("success")),
                "portal_state": p_state,
                "requires_login": bool(result.get("requires_login")),
                "quick_replies": quick_replies,
                "portal_message": result.get("portal_message"),
                "section_title": result.get("section_title"),
                "fields": fields,
                "progress": {
                    "fields_discovered": len(fields),
                    "mappings_accepted": 0,
                    "fields_filled": 0,
                    "documents_uploaded": 0,
                },
                "stop_after_init": True,
            },
        )

    async def _handle_portal_register(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        demo_portal = get_demo_portal_config()
        if not demo_portal.enabled:
            return _err(rid, sid, "navigation_not_allowed", "Demo portal is not enabled.")
        bound_user_id = self._session_users.get(sid)
        token = data.get("auth_token")
        if isinstance(token, str) and token.strip():
            auth_user = profile_store.authenticate_token(token)
            if auth_user is None:
                return _err(rid, sid, "unauthorized", "Invalid or expired auth_token.")
            bound_user_id = auth_user["user_id"]
            self._session_users[sid] = bound_user_id
        elif bound_user_id is None:
            return _err(rid, sid, "unauthorized", "Valid auth_token is required.")

        full_name = str(data.get("full_name") or "").strip()
        username = str(data.get("username") or "").strip()
        email = str(data.get("email") or "").strip()
        mobile = str(data.get("mobile") or "").strip()
        password = str(data.get("password") or "")
        if not all([full_name, username, email, mobile, password]):
            return _err(rid, sid, "invalid_payload", "full_name, username, email, mobile, and password are required.")

        orch = get_or_create_orchestrator(sid)
        orch.bind_user(bound_user_id)
        result = await orch.portal_register(
            full_name=full_name,
            username=username,
            email=email,
            mobile=mobile,
            password=password,
        )
        if result.get("error_code"):
            return _err(rid, sid, str(result["error_code"]), str(result.get("error") or "Portal registration failed."))
        if result.get("success") and bound_user_id:
            profile_store.link_portal_account(
                user_id=bound_user_id,
                portal_origin=str(demo_portal.url or "http://localhost:3000").rstrip("/"),
                portal_username=username,
                account_label="NSSAP Applicant Account",
            )
        fields = result.get("fields", [])
        p_state = result.get("portal_state")
        return _ok(
            rid,
            sid,
            "portal.register_result",
            {
                "success": True,
                "portal_state": p_state,
                "requires_login": bool(result.get("requires_login")),
                "portal_username": username,
                "portal_message": result.get("portal_message"),
                "section_title": result.get("section_title"),
                "fields": fields,
                "progress": {
                    "fields_discovered": len(fields),
                    "mappings_accepted": 0,
                    "fields_filled": 0,
                    "documents_uploaded": 0,
                },
                "stop_after_init": True,
            },
        )

    async def _handle_portal_unlink(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        demo_portal = get_demo_portal_config()
        bound_user_id = self._session_users.get(sid)
        if isinstance(data, dict) and isinstance(data.get("auth_token"), str):
            auth_user = profile_store.authenticate_token(data["auth_token"])
            if auth_user is not None:
                bound_user_id = auth_user["user_id"]
        if bound_user_id is None:
            return _err(rid, sid, "unauthorized", "Authentication required.")
        unlinked = profile_store.unlink_portal_account(
            user_id=bound_user_id,
            portal_origin=str(demo_portal.url or "http://localhost:3000").rstrip("/"),
        )
        orch = get_or_create_orchestrator(sid)
        orch.reset_isolated_context()
        return _ok(
            rid,
            sid,
            "portal.unlink_result",
            {
                "success": True,
                "unlinked": unlinked,
                "portal_message": "Disconnected scholarship portal account and cleared browser session.",
            },
        )

    def _authorize_demo_portal_session(
        self, sid: str, rid: str, data: dict[str, Any]
    ) -> dict[str, Any] | None:
        token = data.get("auth_token")
        bound_user_id = self._session_users.get(sid)
        if isinstance(token, str) and token.strip():
            auth_user = profile_store.authenticate_token(token)
            if auth_user is None:
                return _err(
                    rid,
                    sid,
                    "unauthorized",
                    "Valid auth_token is required for portal automation.",
                )
            if bound_user_id is not None and bound_user_id != auth_user["user_id"]:
                return _err(rid, sid, "unauthorized", "Session user mismatch.")
            self._session_users[sid] = auth_user["user_id"]
            orch = get_or_create_orchestrator(sid)
            if hasattr(orch, "bind_user"):
                orch.bind_user(auth_user["user_id"])
            return None
        if bound_user_id is None:
            return _err(
                rid,
                sid,
                "unauthorized",
                "Valid auth_token is required for portal automation.",
            )
        orch = get_or_create_orchestrator(sid)
        if hasattr(orch, "bind_user"):
            orch.bind_user(bound_user_id)
        return None

    async def _handle_section_execute(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if isinstance(data.get("language"), str) and data["language"].strip():
            self._session_languages[sid] = normalize_language(data["language"])
        auth_err = self._authorize_demo_portal_session(sid, rid, data)
        if auth_err is not None:
            return auth_err

        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        merged_values: dict[str, Any] = {}
        merged_values.update(state.application_draft)
        merged_values.update(self._citizen_info.get(sid, {}))

        raw_values = data.get("values")
        if isinstance(raw_values, Mapping):
            for k, v in raw_values.items():
                key_str = str(k).strip()
                if not key_str or is_sensitive_field_identifier(key_str):
                    return _err(
                        rid,
                        sid,
                        "invalid_draft",
                        "Sensitive fields cannot be submitted through ordinary section execution.",
                    )
                if isinstance(v, str) and contains_restricted_secret(v):
                    return _err(
                        rid,
                        sid,
                        "invalid_draft",
                        "Sensitive credentials cannot be submitted through ordinary section execution.",
                    )
                merged_values[key_str] = v
                self._citizen_info.setdefault(sid, {})[key_str] = v

        advance = bool(data.get("advance", True))
        auto_continue = bool(data.get("auto_continue", False))
        orch = get_or_create_orchestrator(sid)
        user_id = self._session_users.get(sid)

        initial_section = (
            (orch._dom_fields[0].get("section_context") if orch._dom_fields else None)
            or "Section A: Personal Information"
        )
        result = await self._run_section_loop(
            orch=orch,
            user_id=user_id,
            session_values=merged_values,
            initial_section=str(initial_section),
            advance=advance,
            auto_continue=auto_continue,
        )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Section execution failed."),
            )
        return self._format_section_result(rid, sid, result)

    async def _handle_workflow_control(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        raw_action = str(data.get("action") or "").strip()
        raw_text = str(data.get("text") or "").strip()
        if not raw_action and raw_text:
            parsed = parse_workflow_command(raw_text)
            if parsed:
                raw_action = str(parsed["action"])
        if not raw_action:
            return _err(rid, sid, "invalid_payload", "action is required.")

        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        orch = get_or_create_orchestrator(sid)
        token = data.get("auth_token")
        if isinstance(token, str) and token.strip():
            auth_user = profile_store.authenticate_token(token)
            if auth_user is None:
                return _err(rid, sid, "unauthorized", "Invalid or expired auth_token.")
            bound_uid = self._session_users.get(sid)
            if bound_uid is not None and bound_uid != auth_user["user_id"]:
                return _err(rid, sid, "unauthorized", "Session user mismatch.")
            self._session_users[sid] = auth_user["user_id"]
            orch.bind_user(auth_user["user_id"])
        confirmed = bool(data.get("confirm", False))

        if raw_action in {"restart_application", "cancel_application"} and not confirmed:
            prompt = (
                "Are you sure you want to restart the current scholarship application? "
                "Your uploaded documents, saved profile, and receipts will stay safe."
                if raw_action == "restart_application"
                else "Are you sure you want to cancel this application? "
                "Your uploaded documents, saved profile, and receipts will stay safe."
            )
            return _ok(
                rid,
                sid,
                "workflow.control_result",
                {
                    "success": True,
                    "action": raw_action,
                    "confirmation_required": True,
                    "portal_message": prompt,
                },
            )

        if raw_action in {"restart_application", "new_conversation", "cancel_application"}:
            self._citizen_info.pop(sid, None)
            dialogue_state_manager.reset(sid)
            orch._pending_question = None
            orch._completed_sections.clear()
            orch._dom_fields = []
            orch._dom_revision = 0
            orch._section_state = (
                "CANCELLED" if raw_action == "cancel_application" else "IDLE"
            )
            try:
                if state.application_draft:
                    patch = {k: None for k in state.application_draft}
                    await self._store.update_session(
                        sid,
                        SessionUpdate(application_draft_patch=patch),
                        expected_revision=state.revision,
                    )
            except Exception:
                pass
            if raw_action == "restart_application" and orch._browser_manager is not None:
                demo_portal = get_demo_portal_config()
                if demo_portal.enabled:
                    fresh = await orch.reset_and_start_fresh_application()
                    if fresh.get("requires_login"):
                        return _ok(
                            rid,
                            sid,
                            "workflow.control_result",
                            {
                                "success": False,
                                "action": raw_action,
                                "requires_login": True,
                                "portal_state": "login",
                                "quick_replies": ["Login", "Register Account"],
                                "portal_message": fresh.get("portal_message")
                                or "Please sign in or register on NSSAP first to start a fresh application.",
                            },
                        )
                    if fresh.get("portal_state") == "application_form":
                        uid = self._session_users.get(sid) or ""
                        sec_res = await self._run_section_loop(
                            orch=orch,
                            user_id=uid,
                            session_values={},
                            initial_section=str(fresh.get("section_title") or "Section A: Personal Information"),
                            advance=True,
                            auto_continue=True,
                        )
                        if sec_res.get("error_code"):
                            return _err(
                                rid,
                                sid,
                                str(sec_res["error_code"]),
                                str(sec_res.get("error") or "Section execution failed."),
                            )
                        sec_res["portal_message"] = (
                            "Started a fresh application. "
                            + str(sec_res.get("portal_message") or "")
                        ).strip()
                        return self._format_section_result(rid, sid, sec_res)

            msg_map = {
                "restart_application": "Application restarted. Your uploaded documents and saved profile are still ready whenever you want to begin.",
                "new_conversation": "Started a fresh conversation. Your uploaded documents, saved profile, and receipts are preserved.",
                "cancel_application": "Application cancelled. Your uploaded documents, saved profile, and receipts are still safe.",
            }
            return _ok(
                rid,
                sid,
                "workflow.control_result",
                {
                    "success": True,
                    "action": raw_action,
                    "confirmation_required": False,
                    "workflow_state": orch._section_state,
                    "portal_message": msg_map[raw_action],
                    "preserved": ["documents", "profile", "authentication", "receipts"],
                },
            )

        if raw_action == "pause_workflow":
            orch._section_state = "PAUSED"
            return _ok(
                rid,
                sid,
                "workflow.control_result",
                {
                    "success": True,
                    "action": raw_action,
                    "workflow_state": "PAUSED",
                    "pending_question": orch._pending_question,
                    "portal_message": "Workflow paused. Tap Resume or say 'resume' whenever you're ready to continue.",
                },
            )

        if raw_action == "check_manual_banking":
            return await self._handle_bank_manual_check(
                sid, rid, {"user_confirmed": True}
            )

        if raw_action == "resume_workflow":
            if orch._browser_manager is not None:
                portal_res = await orch.resume_existing_portal_application()
                if portal_res.get("requires_login"):
                    return _ok(
                        rid,
                        sid,
                        "workflow.control_result",
                        {
                            "success": False,
                            "action": raw_action,
                            "requires_login": True,
                            "portal_state": "login",
                            "quick_replies": ["Login", "Register Account"],
                            "portal_message": portal_res.get("portal_message")
                            or "Please sign in to NSSAP to resume your application.",
                        },
                    )
                if orch._pending_question:
                    orch._section_state = "WAIT_FOR_MISSING_INFORMATION"
                    msg = str(
                        orch._pending_question.get("label")
                        or "Continuing where we left off."
                    )
                    return _ok(
                        rid,
                        sid,
                        "workflow.control_result",
                        {
                            "success": True,
                            "action": raw_action,
                            "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                            "section_title": portal_res.get("section_title")
                            or orch._pending_question.get("section_title"),
                            "pending_question": orch._pending_question,
                            "portal_message": f"Resuming your application. Please provide {msg}.",
                        },
                    )
                state = await self._store.get_session(sid)
                merged_values: dict[str, Any] = {}
                if state is not None:
                    merged_values.update(state.application_draft)
                merged_values.update(self._citizen_info.get(sid, {}))
                uid = self._session_users.get(sid) or ""
                res = await orch.resume_active_workflow(
                    user_id=uid,
                    session_values=merged_values,
                )
                if res.get("workflow_state") == "SECTION_ADVANCED":
                    res = await self._run_section_loop(
                        orch=orch,
                        user_id=uid,
                        session_values=merged_values,
                        initial_section=str(res.get("section_title") or ""),
                        advance=True,
                        auto_continue=True,
                    )
                return self._format_section_result(rid, sid, res)
            if orch._pending_question:
                orch._section_state = "WAIT_FOR_MISSING_INFORMATION"
                msg = str(
                    orch._pending_question.get("label")
                    or "Continuing where we left off."
                )
                return _ok(
                    rid,
                    sid,
                    "workflow.control_result",
                    {
                        "success": True,
                        "action": raw_action,
                        "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                        "section_title": orch._pending_question.get("section_title"),
                        "pending_question": orch._pending_question,
                        "portal_message": f"Resuming your application. Please provide {msg}.",
                    },
                )
            orch._section_state = "IDLE"
            return _ok(
                rid,
                sid,
                "workflow.control_result",
                {
                    "success": True,
                    "action": raw_action,
                    "workflow_state": "IDLE",
                    "portal_message": "Resumed your saved session. Say 'Apply for scholarship' to open the portal.",
                },
            )

        if raw_action in {"refresh_status", "summarize_missing"}:
            completed = list(orch._completed_sections)
            pending_q = orch._pending_question
            missing = [pending_q["field_key"]] if isinstance(pending_q, dict) and pending_q.get("field_key") else []
            summary_parts = []
            if completed:
                summary_parts.append(f"Completed sections: {', '.join(completed)}.")
            if missing:
                summary_parts.append(f"Waiting on: {', '.join(missing)}.")
            if not summary_parts:
                summary_parts.append(f"Current workflow state: {orch._section_state or 'IDLE'}.")
            return _ok(
                rid,
                sid,
                "workflow.control_result",
                {
                    "success": True,
                    "action": raw_action,
                    "workflow_state": orch._section_state,
                    "completed_sections": completed,
                    "missing_fields": missing,
                    "pending_question": pending_q,
                    "portal_message": " ".join(summary_parts),
                },
            )

        if raw_action == "use_uploaded_docs":
            user_id = self._session_users.get(sid)
            if not user_id:
                return _err(rid, sid, "unauthorized", "Please sign in to load your uploaded documents.")
            ctx = profile_store.get_profile_for_scheme(user_id=user_id)
            docs = ctx.get("documents", [])
            fields = ctx.get("fields", {})
            state = await self._store.get_session(sid)
            merged_values: dict[str, Any] = {}
            if state is not None:
                merged_values.update(state.application_draft)
            merged_values.update(self._citizen_info.get(sid, {}))
            if orch._pending_question:
                pq = orch._pending_question
                fkey = str(pq.get("field_key") or "")
                qid = str(pq.get("question_id") or "")
                sec_title = str(pq.get("section_title") or "")
                cand_info = resolve_pending_field_candidates(
                    user_id=user_id,
                    pending_field=fkey,
                    section_title=sec_title,
                    session_values=merged_values,
                    allow_reextract=True,
                )
                resolved = cand_info.get("verified_value")
                if resolved:
                    merged_values[fkey] = resolved
                    self._citizen_info.setdefault(sid, {})[fkey] = resolved
                    res = await orch.resume_pending_question(
                        question_id=qid,
                        value=resolved,
                        all_values=merged_values,
                        advance=True,
                    )
                    if res.get("workflow_state") == "SECTION_ADVANCED":
                        res = await self._run_section_loop(
                            orch=orch,
                            user_id=user_id,
                            session_values=merged_values,
                            initial_section=str(res.get("section_title") or ""),
                            advance=True,
                            auto_continue=True,
                        )
                    return self._format_section_result(rid, sid, res)
                unver = cand_info.get("unverified_candidates") or []
                if unver:
                    top = unver[0]
                    top_val = str(top.get("value") or "").strip()
                    top_file = str(top.get("filename") or "uploaded document")
                    if top_val:
                        pq["suggested_candidate"] = top_val
                        qr = [str(c.get("value")).strip() for c in unver if str(c.get("value") or "").strip()]
                        if "Confirm" not in qr:
                            qr.append("Confirm")
                        pq["quick_replies"] = qr
                        lbl = str(pq.get("label") or fkey)
                        return self._format_section_result(
                            rid,
                            sid,
                            {
                                "success": True,
                                "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                                "section_title": sec_title,
                                "portal_message": (
                                    f"I found {lbl}: {top_val} in your uploaded document ({top_file}). "
                                    f"Tap Confirm or {top_val} to verify and use it."
                                ),
                                "pending_question": pq,
                                "fields": orch._dom_fields,
                                "filled_fields": [],
                                "missing_fields": [fkey],
                                "validation_errors": [],
                                "advanced": False,
                                "completed_sections": list(orch._completed_sections),
                            },
                        )
            elif orch._browser_manager is not None and orch._dom_fields:
                res = await orch.resume_active_workflow(
                    user_id=user_id,
                    session_values=merged_values,
                )
                if res.get("workflow_state") == "SECTION_ADVANCED":
                    res = await self._run_section_loop(
                        orch=orch,
                        user_id=user_id,
                        session_values=merged_values,
                        initial_section=str(res.get("section_title") or ""),
                        advance=True,
                        auto_continue=True,
                    )
                return self._format_section_result(rid, sid, res)
            verified_docs = sum(1 for d in docs if d.get("verified"))
            return _ok(
                rid,
                sid,
                "workflow.control_result",
                {
                    "success": True,
                    "action": raw_action,
                    "documents_count": len(docs),
                    "verified_documents_count": verified_docs,
                    "fields_count": len(fields),
                    "portal_message": (
                        f"Checked {len(docs)} uploaded documents ({verified_docs} verified, {len(fields)} profile fields) for autofill."
                    ),
                },
            )

        return _err(rid, sid, "invalid_payload", f"Unsupported workflow control action: {raw_action}")

    async def _handle_section_answer(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if isinstance(data.get("language"), str) and data["language"].strip():
            self._session_languages[sid] = normalize_language(data["language"])
        auth_err = self._authorize_demo_portal_session(sid, rid, data)
        if auth_err is not None:
            return auth_err

        question_id = data.get("question_id")
        if not isinstance(question_id, str) or not question_id.strip():
            return _err(rid, sid, "invalid_payload", "question_id is required.")
        if "value" not in data:
            return _err(rid, sid, "invalid_payload", "value is required.")
        value = data["value"]
        if isinstance(value, str) and contains_restricted_secret(value):
            return _err(
                rid,
                sid,
                "invalid_draft",
                "Sensitive credentials cannot be submitted through section answers.",
            )

        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        merged_values: dict[str, Any] = {}
        merged_values.update(state.application_draft)
        merged_values.update(self._citizen_info.get(sid, {}))
        merged_values, removed_draft_keys = revalidate_application_draft(merged_values)
        for rk in removed_draft_keys:
            self._citizen_info.get(sid, {}).pop(rk, None)

        orch = get_or_create_orchestrator(sid)
        dlg = dialogue_state_manager.get_or_create(sid, user_id=self._session_users.get(sid))
        pending = orch._pending_question
        qid_clean = question_id.strip()
        if (
            qid_clean in dlg.processed_answers
            and (not pending or pending.get("question_id") != qid_clean)
        ):
            last_res = self._session_last_result.get(sid)
            if last_res is not None:
                return _ok(rid, sid, "section.execute_result", dict(last_res))
            return await self._handle_workflow_state_sync(sid, rid, data)
        fkey = (
            str(pending.get("field_key") or "")
            if pending and pending.get("question_id") == qid_clean
            else None
        )
        has_dropdown_options = bool(
            pending
            and pending.get("question_id") == qid_clean
            and pending.get("raw_options")
        )
        extracted_answer = value
        if isinstance(value, str):
            dlg.add_turn("user", value)
            if (
                pending
                and fkey
                and pending.get("suggested_candidate")
                and value.strip().casefold() in {"yes", "y", "confirm", "use it", "use that", "ok", "okay", "correct", "haan", "ha", "ಹೌದು", "ಸರಿ"}
            ):
                value = str(pending["suggested_candidate"])
                extracted_answer = value
            cmd = parse_workflow_command(value)
            if cmd:
                return await self._handle_workflow_control(
                    sid, rid, {"action": cmd["action"], "confirm": False}
                )
            if pending and fkey:
                r_ctx = ReasoningContext(
                    user_message=value,
                    language=self._session_languages.get(sid, "en"),
                    workflow_phase=str(orch._section_state or "collecting_details"),
                    current_section=str(pending.get("section_title") or ""),
                    pending_field=fkey,
                    pending_label=str(pending.get("label") or fkey),
                    expected_type=str(pending.get("type") or "text"),
                    completed_fields=list(dlg.previous_answers.keys()),
                    recent_turns=list(dlg.recent_turns),
                )
                r_dec = conversational_reasoner.reason(r_ctx)
                if r_dec.action == "explain_field":
                    dlg.add_turn("assistant", r_dec.response_text)
                    return self._format_section_result(
                        rid,
                        sid,
                        {
                            "success": True,
                            "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                            "section_title": pending.get("section_title"),
                            "portal_message": r_dec.response_text,
                            "pending_question": pending,
                            "fields": orch._dom_fields,
                            "filled_fields": [],
                            "missing_fields": [fkey],
                            "validation_errors": [],
                            "advanced": False,
                            "completed_sections": list(orch._completed_sections),
                        },
                    )
                if r_dec.action in {"pause_workflow", "resume_workflow", "restart_workflow", "cancel_workflow", "summarize_progress", "explain_missing", "use_uploaded_docs", "check_manual_banking"}:
                    ctrl_map = {
                        "pause_workflow": "pause_workflow",
                        "resume_workflow": "resume_workflow",
                        "restart_workflow": "restart_application",
                        "cancel_workflow": "cancel_application",
                        "summarize_progress": "refresh_status",
                        "explain_missing": "summarize_missing",
                        "use_uploaded_docs": "use_uploaded_docs",
                        "check_manual_banking": "check_manual_banking",
                    }
                    return await self._handle_workflow_control(
                        sid, rid, {"action": ctrl_map[r_dec.action], "confirm": False}
                    )
            elif not fkey:
                # Stale or missing pending_question: recover via reasoner or active browser state
                r_ctx = ReasoningContext(
                    user_message=value,
                    language=self._session_languages.get(sid, "en"),
                    workflow_phase=str(orch._section_state or "idle"),
                    completed_fields=list(dlg.previous_answers.keys()),
                    recent_turns=list(dlg.recent_turns),
                )
                r_dec = conversational_reasoner.reason(r_ctx)
                ctrl_map = {
                    "pause_workflow": "pause_workflow",
                    "resume_workflow": "resume_workflow",
                    "restart_workflow": "restart_application",
                    "cancel_workflow": "cancel_application",
                    "summarize_progress": "refresh_status",
                    "explain_missing": "summarize_missing",
                    "use_uploaded_docs": "use_uploaded_docs",
                    "check_manual_banking": "check_manual_banking",
                }
                if r_dec.action in ctrl_map:
                    return await self._handle_workflow_control(
                        sid, rid, {"action": ctrl_map[r_dec.action], "confirm": False}
                    )
                if pending is not None and pending.get("question_id") != qid_clean:
                    cur_lbl = str(pending.get("label") or pending.get("field_key") or "current field")
                    return _err(
                        rid,
                        sid,
                        "stale_pending_question",
                        f"No matching pending question is active. Please provide {cur_lbl}.",
                    )
                if pending is None and orch._browser_manager is not None:
                    nl_rec = extract_conversational_fields(value)
                    for nk, nv in (nl_rec.get("fields") or {}).items():
                        self._citizen_info.setdefault(sid, {})[nk] = nv
                        merged_values[nk] = nv
                    uid = self._session_users.get(sid) or ""
                    res = await orch.resume_active_workflow(
                        user_id=uid,
                        session_values=merged_values,
                    )
                    if res.get("workflow_state") == "SECTION_ADVANCED":
                        res = await self._run_section_loop(
                            orch=orch,
                            user_id=uid,
                            session_values=merged_values,
                            initial_section=str(res.get("section_title") or ""),
                            advance=True,
                            auto_continue=True,
                        )
                    return self._format_section_result(rid, sid, res)

            nl = extract_conversational_fields(value, pending_field=fkey)
            if nl.get("sensitive"):
                return _err(
                    rid,
                    sid,
                    "invalid_draft",
                    "Sensitive credentials cannot be submitted through section answers.",
                )
            nl_fields = nl.get("fields") or {}
            if has_dropdown_options:
                # Preserve the user's raw utterance for context-aware dropdown resolution
                # (handles multilingual aliases, ordinals, and negations like "not male").
                extracted_answer = value.strip()
            elif fkey and pending:
                sem = semantic_input_processor.parse_for_field(
                    value,
                    field_key=fkey,
                    field_label=str(pending.get("label") or fkey),
                    field_type=str(pending.get("type") or "text"),
                    raw_options=pending.get("raw_options"),
                    constraints=pending.get("constraints"),
                    context_values=merged_values,
                )
                if not sem.valid:
                    err_msg = sem.error_message or f"Please provide a valid value for {pending.get('label') or fkey}."
                    dlg.add_turn("assistant", err_msg)
                    return self._format_section_result(
                        rid,
                        sid,
                        {
                            "success": True,
                            "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                            "section_title": pending.get("section_title"),
                            "portal_message": err_msg,
                            "pending_question": pending,
                            "fields": orch._dom_fields,
                            "filled_fields": [],
                            "missing_fields": [fkey],
                            "validation_errors": [],
                            "advanced": False,
                            "completed_sections": list(orch._completed_sections),
                        },
                    )
                extracted_answer = sem.canonical_value
                grouped = semantic_input_processor.extract_grouped_fields(
                    value, pending_field=fkey
                )
                if fkey and fkey in grouped and str(grouped[fkey]).strip():
                    extracted_answer = grouped[fkey]
                for gk, gv in grouped.items():
                    if gk != fkey and gk not in merged_values:
                        self._citizen_info.setdefault(sid, {})[gk] = gv
                        merged_values[gk] = gv
                if str(grouped.get("sameAsCommunication") or "").lower() == "true":
                    for comm_k, perm_k in (
                        ("commHouseNumber", "permHouseNumber"),
                        ("commStreet", "permStreet"),
                        ("commVillageCity", "permVillageCity"),
                        ("commTaluk", "permTaluk"),
                        ("commDistrict", "permDistrict"),
                        ("commState", "permState"),
                        ("commPinCode", "permPinCode"),
                    ):
                        comm_v = extracted_answer if fkey == comm_k else merged_values.get(comm_k)
                        if comm_v and not str(merged_values.get(perm_k) or "").strip():
                            self._citizen_info.setdefault(sid, {})[perm_k] = comm_v
                            merged_values[perm_k] = comm_v
                if sem.extra_fields:
                    for ek, ev in sem.extra_fields.items():
                        self._citizen_info.setdefault(sid, {})[ek] = ev
                        merged_values[ek] = ev
            elif nl_fields:
                for nk, nv in nl_fields.items():
                    self._citizen_info.setdefault(sid, {})[nk] = nv
                    merged_values[nk] = nv
                if fkey and fkey in nl_fields:
                    extracted_answer = nl_fields[fkey]
                elif len(nl_fields) == 1:
                    extracted_answer = next(iter(nl_fields.values()))

        if fkey:
            if (
                isinstance(extracted_answer, str)
                and fkey.lower() in {"dateofbirth", "dob", "date_of_birth"}
            ):
                norm_dob = _normalize_canonical_date(extracted_answer)
                if norm_dob:
                    extracted_answer = norm_dob
            merged_values[fkey] = extracted_answer
            dlg.previous_answers[fkey] = extracted_answer
            dlg.processed_answers[qid_clean] = str(extracted_answer)
            if not has_dropdown_options:
                self._citizen_info.setdefault(sid, {})[fkey] = extracted_answer
            if isinstance(extracted_answer, str) and extracted_answer.strip() and not is_sensitive_field_identifier(fkey):
                try:
                    await self._store.update_session(
                        sid,
                        updates=SessionUpdate(application_draft_patch={fkey: extracted_answer.strip()}),
                        expected_revision=state.revision,
                    )
                except Exception:
                    pass

        advance = bool(data.get("advance", True))
        auto_continue = bool(data.get("auto_continue", False))
        result = await orch.resume_pending_question(
            question_id=question_id.strip(),
            value=extracted_answer,
            all_values=merged_values,
            advance=advance,
        )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not resume section."),
            )
        if auto_continue and result.get("workflow_state") == "SECTION_ADVANCED":
            user_id = self._session_users.get(sid)
            result = await self._run_section_loop(
                orch=orch,
                user_id=user_id,
                session_values=merged_values,
                initial_section=str(result.get("section_title") or ""),
                advance=advance,
                auto_continue=True,
            )
            if result.get("error_code"):
                return _err(
                    rid,
                    sid,
                    str(result["error_code"]),
                    str(result.get("error") or "Could not continue section."),
                )
        return self._format_section_result(rid, sid, result)

    async def _run_section_loop(
        self,
        *,
        orch: Any,
        user_id: str | None,
        session_values: dict[str, Any],
        initial_section: str,
        advance: bool = True,
        auto_continue: bool = True,
    ) -> dict[str, Any]:
        """Bounded observe-retrieve-plan-execute-verify-advance loop across sections."""
        result: dict[str, Any] = {}
        session_values, _ = revalidate_application_draft(session_values)
        max_sections = 9 if auto_continue else 1
        cur_section = initial_section or "Section A: Personal Information"
        for _ in range(max_sections):
            cand_res = build_section_candidate_values(
                user_id=user_id,
                session_values=session_values,
                section_title=str(cur_section),
            )
            step_advance = False if cand_res.conflicts else advance
            result = await orch.execute_section_step(
                values=cand_res.resolved_values, advance=step_advance
            )
            if result.get("error_code"):
                return result
            if cand_res.conflicts:
                conflict = cand_res.conflicts[0]
                candidates = conflict.get("candidates") or []
                quick_replies = list(
                    dict.fromkeys(
                        str(c.get("value")).strip()
                        for c in candidates
                        if isinstance(c, dict) and str(c.get("value") or "").strip()
                    )
                )
                c_field = str(conflict["field"])
                pending_q = {
                    "question_id": f"q_conflict_{c_field}",
                    "section_title": result.get("section_title") or cur_section,
                    "field_key": c_field,
                    "label": str(conflict.get("label") or c_field),
                    "type": "date" if "birth" in c_field.lower() or "dob" in c_field.lower() else "text",
                    "quick_replies": quick_replies,
                    "conflict": conflict,
                }
                orch._pending_question = pending_q
                orch._section_state = "WAIT_FOR_MISSING_INFORMATION"
                return {
                    **result,
                    "success": True,
                    "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                    "portal_message": conflict["message"],
                    "pending_question": pending_q,
                    "conflicts": cand_res.conflicts,
                    "missing_fields": [c_field],
                    "advanced": False,
                }
            if not auto_continue or result.get("workflow_state") != "SECTION_ADVANCED":
                break
            cur_section = str(result.get("section_title") or cur_section)
            await self._emit_progress(
                getattr(orch, "_session_id", None) or getattr(orch, "session_id", ""),
                "progress",
                phase="section_transition",
                section_title=cur_section,
                message=f"Moved to {cur_section}. Inspecting and filling fields...",
            )

        if (
            result.get("workflow_state") == "WAIT_FOR_MISSING_INFORMATION"
            and isinstance(result.get("pending_question"), dict)
            and user_id
        ):
            pq = result["pending_question"]
            fkey = str(pq.get("field_key") or "")
            if fkey and not pq.get("suggested_candidate"):
                cand_info = resolve_pending_field_candidates(
                    user_id=user_id,
                    pending_field=fkey,
                    section_title=str(pq.get("section_title") or ""),
                    session_values=session_values,
                    allow_reextract=False,
                )
                unver = cand_info.get("unverified_candidates") or []
                if unver:
                    top = unver[0]
                    top_val = str(top.get("value") or "").strip()
                    top_file = str(top.get("filename") or "uploaded document")
                    if top_val:
                        pq["suggested_candidate"] = top_val
                        existing_qr = [str(q) for q in (pq.get("quick_replies") or []) if q]
                        for q in (top_val, "Confirm"):
                            if q not in existing_qr:
                                existing_qr.append(q)
                        pq["quick_replies"] = existing_qr
                        lbl = str(pq.get("label") or fkey)
                        result["portal_message"] = (
                            f"I found {lbl}: {top_val} in your unverified document ({top_file}). "
                            f"Tap Confirm or {top_val} to verify and use it, or enter the correct value."
                        )
        return result

    @staticmethod
    def _localize_pending_question(
        pending_q: dict[str, Any], lang: str
    ) -> dict[str, Any]:
        clean_q = {k: v for k, v in pending_q.items() if k != "raw_options"}
        if lang not in {"hi", "kn"}:
            return clean_q
        fkey = str(clean_q.get("field_key") or "")
        flbl = str(clean_q.get("label") or fkey)
        ftype = str(clean_q.get("type") or "text")
        opts = [str(o) for o in (clean_q.get("quick_replies") or []) if o]
        clean_q["label"] = localized_field_label(fkey, lang, fallback_label=flbl)
        clean_q["question"] = format_natural_question(
            field_key=fkey,
            label=flbl,
            field_type=ftype,
            options=opts,
            language=lang,
        )
        if opts:
            clean_q["quick_reply_labels"] = {
                o: localized_option_label(o, lang) for o in opts
            }
        return clean_q

    def _format_section_result(
        self, rid: str, sid: str, result: dict[str, Any]
    ) -> dict[str, Any]:
        fields = result.get("fields", [])
        filled = result.get("filled_fields", [])
        missing = result.get("missing_fields", [])
        lang = self._session_languages.get(sid, "en")
        pending_q = result.get("pending_question")
        if isinstance(pending_q, dict):
            pending_q = self._localize_pending_question(pending_q, lang)
        portal_msg = result.get("portal_message")
        wf_state = str(result.get("workflow_state") or "")
        if lang in {"hi", "kn"}:
            if wf_state == "WAIT_FOR_PORTAL_LOGIN":
                portal_msg = t("portal_login_required", lang)
            elif wf_state == "WAIT_FOR_BANK_DETAILS":
                portal_msg = t("bank_details_required", lang)
            elif wf_state == "WAIT_FOR_MANUAL_CAPTCHA":
                portal_msg = t("captcha_required", lang)
            elif isinstance(pending_q, dict) and pending_q.get("question"):
                if wf_state == "VALIDATION_ERROR" and isinstance(portal_msg, str):
                    portal_msg = format_friendly_validation_error(
                        portal_msg,
                        field_key=str(pending_q.get("field_key") or ""),
                        options=pending_q.get("quick_replies") or (),
                        language=lang,
                    )
                else:
                    portal_msg = str(pending_q["question"])
        auth_uid = self._session_users.get(sid)
        if auth_uid:
            try:
                profile_store.upsert_application_record(
                    application_id=f"{auth_uid}:nssap:{sid}",
                    user_id=auth_uid,
                    portal_origin=str(get_demo_portal_config().url or "http://localhost:3000").rstrip("/"),
                    portal_name="NSSAP Scholarship Portal",
                    scheme="scholarship",
                    current_section=str(result.get("section_title") or ""),
                    completed_sections=list(result.get("completed_sections") or []),
                    missing_fields=[str(m) for m in missing],
                    workflow_state=str(result.get("workflow_state") or "IN_PROGRESS"),
                    status_message=str(result.get("portal_message") or ""),
                )
            except Exception:
                pass
        seq = self._next_workflow_seq(sid)
        payload = {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "workflow_seq": seq,
                "application_id": f"{auth_uid}:nssap:{sid}" if auth_uid else None,
                "section_title": result.get("section_title"),
                "section_index": result.get("section_index"),
                "previous_section": result.get("previous_section"),
                "portal_message": portal_msg,
                "language": lang,
                "portal_account_notice": result.get("portal_account_notice"),
                "pending_question": pending_q,
                "conflicts": result.get("conflicts", []),
                "fields": fields,
                "filled_fields": filled,
                "missing_fields": missing,
                "validation_errors": result.get("validation_errors", []),
                "advanced": bool(result.get("advanced")),
                "completed_sections": result.get("completed_sections", []),
                "field_audit": getattr(get_or_create_orchestrator(sid), "_last_field_audit", []),
                "bank_prefill": (
                    self._get_verified_bank_prefill(auth_uid)
                    if wf_state == "WAIT_FOR_BANK_DETAILS" and auth_uid
                    else None
                ),
                "demo_portal_banking_allowed": (
                    is_synthetic_demo_banking_allowed()
                    and is_demo_portal_origin(str(get_demo_portal_config().url or os.getenv("NSSAP_BASE_URL", "http://localhost:3000")))
                    if wf_state == "WAIT_FOR_BANK_DETAILS"
                    else False
                ),
                "progress": {
                    "fields_discovered": len(fields),
                    "mappings_accepted": len(filled),
                    "fields_filled": len(filled),
                    "documents_uploaded": 0,
                    "missing_fields": missing,
                },
        }
        self._session_last_result[sid] = payload
        return _ok(rid, sid, "section.execute_result", payload)

    async def _handle_workflow_state_sync(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Return the latest authoritative workflow state for mobile-to-backend reconciliation."""
        if not isinstance(data, dict):
            data = {}
        token = data.get("auth_token")
        auth_uid = self._session_users.get(sid)
        if isinstance(token, str) and token.strip():
            user = profile_store.authenticate_token(token)
            if user is not None:
                if auth_uid is not None and auth_uid != user["user_id"]:
                    return _err(rid, sid, "unauthorized", "Session user mismatch.")
                auth_uid = user["user_id"]
                self._session_users[sid] = auth_uid

        orch = get_or_create_orchestrator(sid)
        if auth_uid and hasattr(orch, "bind_user"):
            orch.bind_user(auth_uid)

        lang = self._session_languages.get(sid, "en")
        pending_q = orch._pending_question
        if isinstance(pending_q, dict):
            pending_q = self._localize_pending_question(dict(pending_q), lang)

        last_res = self._session_last_result.get(sid)
        if last_res is not None:
            synced = dict(last_res)
            synced["execution_active"] = bool(self._session_active_exec.get(sid, False))
            synced["workflow_seq"] = self._session_workflow_seq.get(sid, synced.get("workflow_seq") or 0)
            if pending_q is not None:
                synced["pending_question"] = pending_q
            return _ok(rid, sid, "workflow.state_result", synced)

        # Reconstruct from live orchestrator / persisted application if no cached result
        sec_title = (
            (pending_q.get("section_title") if isinstance(pending_q, dict) else None)
            or (orch._dom_fields[0].get("section_context") if getattr(orch, "_dom_fields", None) else None)
            or ""
        )
        wf_state = str(getattr(orch, "_section_state", None) or "IDLE")
        portal_msg = ""
        if isinstance(pending_q, dict):
            portal_msg = str(
                pending_q.get("question")
                or format_natural_question(
                    field_key=str(pending_q.get("field_key") or ""),
                    label=str(pending_q.get("label") or ""),
                    field_type=str(pending_q.get("type") or "text"),
                    options=pending_q.get("options") or (),
                    language=lang,
                )
            )
        elif auth_uid:
            apps = profile_store.list_applications(auth_uid)
            if apps:
                latest = apps[0]
                sec_title = sec_title or str(latest.get("current_section") or "")
                wf_state = str(latest.get("workflow_state") or wf_state)
                portal_msg = str(latest.get("status_message") or "")

        return _ok(
            rid,
            sid,
            "workflow.state_result",
            {
                "success": True,
                "application_id": f"{auth_uid}:nssap:{sid}" if auth_uid else None,
                "section_title": sec_title,
                "workflow_state": wf_state,
                "workflow_seq": self._session_workflow_seq.get(sid, 0),
                "execution_active": bool(self._session_active_exec.get(sid, False)),
                "completed_sections": list(getattr(orch, "_completed_sections", []) or []),
                "pending_question": pending_q,
                "fields": list(getattr(orch, "_dom_fields", []) or []),
                "missing_fields": [pending_q["field_key"]] if isinstance(pending_q, dict) and pending_q.get("field_key") else [],
                "portal_message": portal_msg,
                "progress": {
                    "fields_discovered": len(getattr(orch, "_dom_fields", []) or []),
                    "mappings_accepted": 0,
                    "fields_filled": 0,
                    "documents_uploaded": 0,
                    "missing_fields": [pending_q["field_key"]] if isinstance(pending_q, dict) and pending_q.get("field_key") else [],
                },
            },
        )

    async def _handle_profile_preload(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Bind an authenticated user's verified profile into the active session draft."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        token = data.get("auth_token")
        user = profile_store.authenticate_token(token if isinstance(token, str) else None)
        if user is None:
            return _err(rid, sid, "unauthorized", "Valid auth_token is required.")

        scheme = str(data.get("scheme") or "ssp")
        self._session_users[sid] = user["user_id"]
        profile_summary = profile_store.get_profile_for_scheme(
            user_id=user["user_id"], scheme=scheme
        )
        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        verified_fields = profile_summary.get("fields", {})
        patch: dict[str, str] = {}
        unverified_keys: list[str] = []
        for key, meta in verified_fields.items():
            if isinstance(meta, dict) and meta.get("verified") is False:
                unverified_keys.append(str(key))
                continue
            raw_val = meta.get("value") if isinstance(meta, dict) else meta
            if not isinstance(key, str) or not isinstance(raw_val, str) or not raw_val.strip():
                continue
            target_key = "name" if key == "full_name" else key
            clean_val = _to_iso_date_str(raw_val) if target_key == "dob" else raw_val.strip()
            if target_key not in state.application_draft:
                patch[target_key] = clean_val

        if patch:
            state = await self._store.update_session(
                sid,
                updates=SessionUpdate(application_draft_patch=patch),
                expected_revision=state.revision,
            )

        requirements = evaluate_requirements(
            scheme=scheme,
            profile_summary=profile_summary,
        )

        return _ok(rid, sid, "profile.preload_result", {
            "preloaded_fields": sorted(patch.keys()),
            "unverified_fields": sorted(unverified_keys),
            "verified_field_keys": sorted(verified_fields.keys()),
            "conflicts": profile_summary.get("conflicts", []),
            "documents": profile_summary.get("documents", []),
            "requirements": requirements,
            "revision": state.revision,
            "draft_revision": state.draft_revision,
        })

    async def _handle_application_status_check(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Return current application/receipt status or manual portal tracking guidance."""
        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        submission_id = data.get("submission_id") if isinstance(data, dict) else None
        receipt = (
            receipt_store.get_receipt(submission_id)
            if isinstance(submission_id, str) and submission_id.strip()
            else None
        )
        if receipt is not None:
            return _ok(rid, sid, "application.status_result", {
                "status": "submitted_demo",
                "submission_id": receipt.submission_id,
                "receipt_available": True,
                "message": (
                    "Your controlled demonstration submission was recorded. "
                    "Official government portal tracking requires manual login on the official portal."
                ),
            })

        return _ok(rid, sid, "application.status_result", {
            "status": state.status.value,
            "draft_revision": state.draft_revision,
            "receipt_available": False,
            "message": (
                "Current application is in progress. "
                "Official government portal status tracking is not automated without portal authorization."
            ),
        })

    async def _handle_form_upload_document(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Attach an authenticated user's vault document to the active portal form."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        user_id = self._session_users.get(sid)
        token = data.get("auth_token")
        if not user_id and isinstance(token, str):
            user = profile_store.authenticate_token(token)
            if user:
                user_id = user["user_id"]
                self._session_users[sid] = user_id

        if not user_id:
            return _err(rid, sid, "unauthorized", "User authentication required for document upload.")

        document_id = data.get("document_id")
        if not isinstance(document_id, str) or not document_id.strip():
            docs = profile_store.list_documents(user_id)
            if not docs:
                return _err(rid, sid, "document_not_found", "No uploaded documents found for user.")
            document_id = docs[0]["document_id"]

        file_path = profile_store.get_document_file_path(
            user_id=user_id,
            document_id=document_id,
        )
        if file_path is None:
            return _err(rid, sid, "document_not_found", "Document not found for current user.")

        orch = get_or_create_orchestrator(sid)
        selector = data.get("selector") if isinstance(data.get("selector"), str) else None
        result = await orch.upload_document_file(str(file_path), selector=selector)
        if not result.get("success"):
            return _err(
                rid,
                sid,
                str(result.get("error_code") or "upload_error"),
                str(result.get("error") or "Could not attach document to the portal form."),
            )

        uploaded = self._session_uploaded_docs.setdefault(sid, [])
        if document_id not in uploaded:
            uploaded.append(document_id)

        return _ok(rid, sid, "form.upload_document_result", {
            "success": True,
            "document_id": document_id,
            "filename": result.get("filename"),
            "acknowledged": bool(result.get("acknowledged")),
            "documents_uploaded": len(uploaded),
        })

    async def _handle_documents_execute(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Match and attach user-owned vault documents to live portal document slots."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        user_id = self._session_users.get(sid)
        token = data.get("auth_token")
        if not user_id and isinstance(token, str):
            user = profile_store.authenticate_token(token)
            if user:
                user_id = user["user_id"]
                self._session_users[sid] = user_id

        if not user_id:
            return _err(rid, sid, "unauthorized", "User authentication required for document upload.")

        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        merged_values: dict[str, Any] = {}
        merged_values.update(state.application_draft)
        merged_values.update(self._citizen_info.get(sid, {}))

        orch = get_or_create_orchestrator(sid)
        result = await orch.execute_document_uploads(
            user_id=user_id,
            session_values=merged_values,
        )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Document upload workflow failed."),
            )

        uploaded = self._session_uploaded_docs.setdefault(sid, [])
        for item in result.get("matched_uploads") or []:
            doc_id = item.get("document_id")
            if isinstance(doc_id, str) and doc_id not in uploaded:
                uploaded.append(doc_id)

        return _ok(
            rid,
            sid,
            "documents.execute_result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "portal_message": result.get("portal_message"),
                "matched_uploads": result.get("matched_uploads", []),
                "document_checklist": result.get("document_checklist", []),
                "missing_documents": result.get("missing_documents", []),
                "ambiguous_documents": result.get("ambiguous_documents", []),
                "pending_document": result.get("pending_document"),
                "documents_uploaded": len(uploaded),
            },
        )

    def _resolve_authenticated_user(self, sid: str, data: Mapping[str, Any]) -> str | None:
        user_id = self._session_users.get(sid)
        if user_id:
            return user_id
        token = data.get("auth_token")
        if isinstance(token, str) and token.strip():
            user = profile_store.authenticate_token(token)
            if user:
                self._session_users[sid] = user["user_id"]
                return user["user_id"]
        return None

    def _get_verified_bank_prefill(self, user_id: str | None) -> dict[str, Any]:
        """Extract non-credential bank metadata from verified passbook documents only."""
        if not user_id:
            return {}
        try:
            docs = profile_store.list_documents(user_id)
        except Exception:
            return {}
        prefill: dict[str, Any] = {}
        key_map = {
            "account_holder_name": "accountHolderName",
            "bank_account_holder_name": "accountHolderName",
            "bank_name": "bankName",
            "branch_name": "branchName",
            "ifsc_code": "ifscCode",
            "bank_ifsc_code": "ifscCode",
            "account_type": "accountType",
            "bank_account_type": "accountType",
            "branch_address": "branchAddress",
            "bank_branch_address": "branchAddress",
            "bank_address": "branchAddress",
        }
        # Prefer verified bank_passbook docs first, then any bank_passbook doc.
        passbook_docs = [
            d
            for d in docs
            if str(d.get("document_type") or d.get("category") or "").lower()
            in {"bank_passbook", "passbook"}
        ]
        passbook_docs.sort(key=lambda d: (not bool(d.get("verified")),))
        for doc in passbook_docs:
            prefill.setdefault("hasPassbookDocument", True)
            if doc.get("filename") and "passbookFilename" not in prefill:
                prefill["passbookFilename"] = str(doc.get("filename"))
            if not bool(doc.get("verified")):
                continue
            fields = doc.get("fields") or {}
            if not isinstance(fields, Mapping):
                continue
            for raw_k, target_k in key_map.items():
                if target_k in prefill:
                    continue
                entry = fields.get(raw_k)
                val = entry.get("value") if isinstance(entry, Mapping) else entry
                text = str(val or "").strip()
                if text and text.lower() not in {"na", "n/a", "null", "none", "unknown"}:
                    prefill[target_k] = text
        return prefill

    async def _handle_bank_submit(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Restricted Section H banking handler with transport security enforcement."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        user_id = self._resolve_authenticated_user(sid, data)
        if not user_id:
            return _err(rid, sid, "unauthorized", "User authentication required for banking.")

        encrypted = bool(self._session_transport_encrypted.get(sid, False))
        portal_url = str(data.get("portal_url") or get_demo_portal_config().url or os.getenv("NSSAP_BASE_URL", "http://localhost:3000"))
        synthetic_demo = is_demo_banking_permitted(data, portal_url=portal_url)
        if not encrypted and not synthetic_demo:
            return _ok(
                rid,
                sid,
                "bank.submit_result",
                {
                    "success": False,
                    "workflow_state": "WAIT_FOR_BANK_DETAILS",
                    "requires_manual_browser": True,
                    "portal_message": (
                        "Encrypted transport (wss://) is unavailable on this local connection. "
                        "Please enter your bank details directly in the NSSAP browser window, "
                        "then tap 'I Entered Bank Details' in ActionVani."
                    ),
                },
            )

        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        prefill = self._get_verified_bank_prefill(user_id)
        bank_payload = dict(data)
        for k in ("accountHolderName", "bankName", "branchName", "ifscCode", "accountType", "branchAddress"):
            if not str(bank_payload.get(k) or "").strip() and prefill.get(k):
                bank_payload[k] = prefill[k]

        validation = validate_banking_payload(bank_payload, auto_confirm=True)
        if not validation.valid:
            first_err = next(iter(validation.errors.values()), "Invalid banking details.")
            return _ok(
                rid,
                sid,
                "bank.submit_result",
                {
                    "success": False,
                    "workflow_state": "WAIT_FOR_BANK_DETAILS",
                    "section_title": "Section H: Bank Account Details",
                    "validation_errors": [
                        {"field": k, "message": v} for k, v in validation.errors.items()
                    ],
                    "portal_message": first_err,
                    "bank_prefill": prefill,
                },
            )

        merged_values: dict[str, Any] = {}
        merged_values.update(state.application_draft)
        merged_values.update(self._citizen_info.get(sid, {}))

        orch = get_or_create_orchestrator(sid)
        result = await orch.execute_restricted_banking(
            user_id=user_id,
            bank_values=validation.sanitized,
            session_values=merged_values,
        )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Banking step failed."),
            )

        uploaded = self._session_uploaded_docs.setdefault(sid, [])
        for item in result.get("matched_uploads") or []:
            doc_id = item.get("document_id")
            if isinstance(doc_id, str) and doc_id not in uploaded:
                uploaded.append(doc_id)

        seq = self._next_workflow_seq(sid)
        payload = {
            "success": bool(result.get("success")),
            "workflow_state": result.get("workflow_state"),
            "workflow_seq": seq,
            "section_title": result.get("section_title"),
            "previous_section": result.get("previous_section"),
            "portal_message": result.get("portal_message"),
            "masked_account": result.get("masked_account"),
            "masked_readback": result.get("masked_readback", {}),
            "validation_errors": result.get("validation_errors", []),
            "matched_uploads": result.get("matched_uploads", []),
            "document_checklist": result.get("document_checklist", []),
            "missing_documents": result.get("missing_documents", []),
            "ambiguous_documents": result.get("ambiguous_documents", []),
            "pending_document": result.get("pending_document"),
            "documents_uploaded": len(uploaded),
        }
        self._session_last_result[sid] = dict(payload)
        try:
            profile_store.upsert_application_record(
                application_id=f"{user_id}:nssap:{sid}",
                user_id=user_id,
                portal_origin="http://localhost:3000",
                portal_name="NSSAP Scholarship Portal",
                scheme="scholarship",
                current_section=str(result.get("section_title") or ""),
                completed_sections=list(result.get("completed_sections") or []),
                missing_fields=[str(m) for m in (result.get("missing_documents") or [])],
                workflow_state=str(result.get("workflow_state") or "IN_PROGRESS"),
                status_message=str(result.get("portal_message") or ""),
            )
        except Exception:
            pass

        return _ok(rid, sid, "bank.submit_result", payload)

    async def _handle_bank_manual_check(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        """Monitor manual browser completion of Section H and auto-resume Section I."""
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")

        user_id = self._resolve_authenticated_user(sid, data)
        if not user_id:
            return _err(rid, sid, "unauthorized", "User authentication required.")

        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        merged_values: dict[str, Any] = {}
        merged_values.update(state.application_draft)
        merged_values.update(self._citizen_info.get(sid, {}))

        orch = get_or_create_orchestrator(sid)
        result = await orch.monitor_section_h_completion(
            user_id=user_id,
            session_values=merged_values,
        )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not check Section H status."),
            )

        uploaded = self._session_uploaded_docs.setdefault(sid, [])
        for item in result.get("matched_uploads") or []:
            doc_id = item.get("document_id")
            if isinstance(doc_id, str) and doc_id not in uploaded:
                uploaded.append(doc_id)

        return _ok(
            rid,
            sid,
            "bank.submit_result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "section_title": result.get("section_title"),
                "portal_message": result.get("portal_message"),
                "validation_errors": result.get("validation_errors", []),
                "matched_uploads": result.get("matched_uploads", []),
                "document_checklist": result.get("document_checklist", []),
                "missing_documents": result.get("missing_documents", []),
                "ambiguous_documents": result.get("ambiguous_documents", []),
                "pending_document": result.get("pending_document"),
                "documents_uploaded": len(uploaded),
            },
        )

    async def _handle_preview_fetch(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if not self._resolve_authenticated_user(sid, data):
            return _err(rid, sid, "unauthorized", "User authentication required.")
        orch = get_or_create_orchestrator(sid)
        result = await orch.extract_application_preview()
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not open application preview."),
            )
        state = await self._store.get_session(sid)
        return _ok(
            rid,
            sid,
            "preview.result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "section_title": result.get("section_title"),
                "preview_blocks": result.get("preview_blocks", []),
                "missing_warnings": result.get("missing_warnings", []),
                "draft_revision": state.draft_revision if state is not None else 0,
                "portal_message": result.get("portal_message"),
            },
        )

    async def _handle_preview_confirm_review(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if not self._resolve_authenticated_user(sid, data):
            return _err(rid, sid, "unauthorized", "User authentication required.")
        confirmed = data.get("confirmed") is True
        orch = get_or_create_orchestrator(sid)
        result = await orch.confirm_application_review(confirmed=confirmed)
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not confirm application review."),
            )
        return _ok(
            rid,
            sid,
            "preview.confirm_result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "section_title": result.get("section_title"),
                "captcha_challenge_id": result.get("captcha_challenge_id"),
                "captcha_image_base64": result.get("captcha_image_base64"),
                "portal_message": result.get("portal_message"),
            },
        )

    async def _handle_captcha_refresh(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            data = {}
        if not self._resolve_authenticated_user(sid, data):
            return _err(rid, sid, "unauthorized", "User authentication required.")
        orch = get_or_create_orchestrator(sid)
        result = await orch.refresh_captcha_challenge()
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not refresh CAPTCHA."),
            )
        return _ok(
            rid,
            sid,
            "captcha.refresh_result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "section_title": result.get("section_title"),
                "captcha_challenge_id": result.get("captcha_challenge_id"),
                "captcha_image_base64": result.get("captcha_image_base64"),
                "portal_message": result.get("portal_message"),
            },
        )

    async def _handle_captcha_verify(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if not self._resolve_authenticated_user(sid, data):
            return _err(rid, sid, "unauthorized", "User authentication required.")
        answer = str(data.get("challenge_answer") or "").strip()
        challenge_id = str(data.get("challenge_id") or "").strip() or None
        orch = get_or_create_orchestrator(sid)
        if challenge_id is not None:
            result = await orch.submit_manual_captcha_verification(
                challenge_answer=answer, challenge_id=challenge_id
            )
        else:
            result = await orch.submit_manual_captcha_verification(
                challenge_answer=answer
            )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not verify CAPTCHA."),
            )
        return _ok(
            rid,
            sid,
            "captcha.verify_result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "section_title": result.get("section_title"),
                "captcha_verified": bool(result.get("captcha_verified")),
                "captcha_challenge_id": result.get("captcha_challenge_id"),
                "captcha_image_base64": result.get("captcha_image_base64"),
                "declaration_text": result.get("declaration_text"),
                "declaration_accepted": bool(result.get("declaration_accepted")),
                "final_submission_disabled": bool(result.get("final_submission_disabled", True)),
                "portal_message": result.get("portal_message"),
            },
        )

    async def _handle_declaration_fetch(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if not self._resolve_authenticated_user(sid, data):
            return _err(rid, sid, "unauthorized", "User authentication required.")
        orch = get_or_create_orchestrator(sid)
        result = await orch.extract_final_declaration()
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not load final declaration."),
            )
        return _ok(
            rid,
            sid,
            "declaration.result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "declaration_text": result.get("declaration_text"),
                "declaration_accepted": bool(result.get("declaration_accepted")),
                "portal_message": result.get("portal_message"),
            },
        )

    async def _handle_declaration_accept(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        if not self._resolve_authenticated_user(sid, data):
            return _err(rid, sid, "unauthorized", "User authentication required.")
        accepted = data.get("accepted") is True
        orch = get_or_create_orchestrator(sid)
        result = await orch.accept_final_declaration(accepted=accepted)
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not process final declaration."),
            )

        confirmation_id: str | None = None
        draft_rev = 0
        state = await self._store.get_session(sid)
        if state is not None:
            draft_rev = state.draft_revision
        if accepted and result.get("declaration_accepted"):
            if state is None:
                return _err(rid, sid, "session_not_found", "Session not found or expired.")
            if state.status == SessionStatus.AWAITING_CONFIRMATION and state.pending_confirmation:
                confirmation_id = state.pending_confirmation.confirmation_id
                draft_rev = state.pending_confirmation.draft_revision
            else:
                conf_state = await self._store.create_pending_confirmation(
                    sid, expected_revision=state.revision
                )
                confirmation_id = (
                    conf_state.pending_confirmation.confirmation_id
                    if conf_state.pending_confirmation
                    else None
                )
                draft_rev = conf_state.draft_revision

        return _ok(
            rid,
            sid,
            "declaration.accept_result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "declaration_accepted": bool(result.get("declaration_accepted")),
                "confirmation_id": confirmation_id,
                "draft_revision": draft_rev,
                "portal_message": result.get("portal_message"),
            },
        )

    async def _handle_submission_execute(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        user_id = self._resolve_authenticated_user(sid, data)
        if not user_id:
            return _err(rid, sid, "unauthorized", "User authentication required.")
        if data.get("confirmed") is not True:
            return _err(rid, sid, "submission_cancelled", "Explicit final submission consent is required.")
        confirmation_id = str(data.get("confirmation_id") or "").strip()
        if not confirmation_id:
            return _err(rid, sid, "invalid_confirmation", "A valid confirmation_id is required.")

        state = await self._store.get_session(sid)
        if state is None:
            return _err(rid, sid, "session_not_found", "Session not found or expired.")

        try:
            _state, auth = await self._store.consume_pending_confirmation_for_submission(
                sid,
                confirmation_id=confirmation_id,
                expected_draft_revision=data.get("draft_revision")
                if isinstance(data.get("draft_revision"), int)
                else state.draft_revision,
            )
        except (SessionNotFoundError, SessionConflictError) as exc:
            return _err(rid, sid, "submission_not_authorized", str(exc))

        orch = get_or_create_orchestrator(sid)
        result = await orch.execute_nssap_demo_submission(
            user_id=user_id,
            authorization=auth,
            draft_revision=_state.draft_revision,
        )
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Submission failed."),
            )

        if result.get("workflow_state") == "SUBMISSION_SUCCESS":
            try:
                await self._store.update_session(
                    sid,
                    expected_revision=_state.revision,
                    workflow_step="submitted",
                    status=SessionStatus.COMPLETED,
                )
            except Exception:
                pass

        auth_uid = self._session_users.get(sid)
        if auth_uid and result.get("success"):
            try:
                profile_store.upsert_application_record(
                    application_id=f"{auth_uid}:nssap:{sid}",
                    user_id=auth_uid,
                    portal_origin=str(get_demo_portal_config().url or "http://localhost:3000").rstrip("/"),
                    portal_name="NSSAP Scholarship Portal",
                    scheme="scholarship",
                    current_section="Submitted",
                    completed_sections=["A", "B", "C", "D", "E", "F", "G", "H", "I"],
                    missing_fields=[],
                    workflow_state=str(result.get("workflow_state") or "SUBMISSION_SUCCESS"),
                    reference_number=result.get("reference_number"),
                    receipt_id=result.get("receipt_id"),
                    status_message=str(result.get("portal_message") or "Submitted successfully."),
                )
            except Exception:
                pass
        return _ok(
            rid,
            sid,
            "submission.result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "reference_number": result.get("reference_number"),
                "portal_status": result.get("portal_status"),
                "scholarship_name": result.get("scholarship_name"),
                "submitted_at": result.get("submitted_at"),
                "receipt_id": result.get("receipt_id"),
                "acknowledgement_available": bool(result.get("acknowledgement_available")),
                "filename": result.get("filename"),
                "checksum_sha256": result.get("checksum_sha256"),
                "portal_message": result.get("portal_message"),
            },
        )

    async def _handle_receipt_retry_download(
        self, sid: str, rid: str, data: Any
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            return _err(rid, sid, "invalid_payload", "data must be a JSON object.")
        user_id = self._resolve_authenticated_user(sid, data)
        if not user_id:
            return _err(rid, sid, "unauthorized", "User authentication required.")
        orch = get_or_create_orchestrator(sid)
        result = await orch.retry_nssap_acknowledgement_download(user_id=user_id)
        if result.get("error_code"):
            return _err(
                rid,
                sid,
                str(result["error_code"]),
                str(result.get("error") or "Could not download acknowledgement."),
            )
        return _ok(
            rid,
            sid,
            "receipt.download_result",
            {
                "success": bool(result.get("success")),
                "workflow_state": result.get("workflow_state"),
                "reference_number": result.get("reference_number"),
                "receipt_id": result.get("receipt_id"),
                "filename": result.get("filename"),
                "checksum_sha256": result.get("checksum_sha256"),
                "acknowledgement_available": bool(result.get("acknowledgement_available")),
                "portal_message": result.get("portal_message"),
            },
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
                "progress": {
                    "fields_discovered": len(public_fields),
                    "mappings_accepted": 0,
                    "fields_filled": 0,
                    "documents_uploaded": len(self._session_uploaded_docs.get(sid, [])),
                },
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

        # Bind authenticated user if auth_token was supplied on form.fill.
        if isinstance(data, dict) and isinstance(data.get("auth_token"), str) and not self._session_users.get(sid):
            auth_user = profile_store.authenticate_token(data["auth_token"])
            if auth_user is not None:
                self._session_users[sid] = auth_user["user_id"]

        user_id = self._session_users.get(sid)
        unverified_profile_keys: list[str] = []
        if user_id:
            profile_summary = profile_store.get_profile_for_scheme(
                user_id=user_id,
                scheme=str(data.get("scheme") or "ssp") if isinstance(data, dict) else "ssp",
            )
            profile_patch: dict[str, str] = {}
            for key, meta in (profile_summary.get("fields") or {}).items():
                if isinstance(meta, dict) and meta.get("verified") is False:
                    unverified_profile_keys.append(str(key))
                    continue
                raw_val = meta.get("value") if isinstance(meta, dict) else meta
                if not isinstance(key, str) or not isinstance(raw_val, str) or not raw_val.strip():
                    continue
                target_key = "name" if key == "full_name" else key
                clean_val = _to_iso_date_str(raw_val) if target_key == "dob" else raw_val.strip()
                if target_key not in state.application_draft:
                    profile_patch[target_key] = clean_val
            if profile_patch:
                state = await self._store.update_session(
                    sid,
                    updates=SessionUpdate(application_draft_patch=profile_patch),
                    expected_revision=state.revision,
                )

        citizen_info = dict(state.application_draft)
        self._citizen_info[sid] = citizen_info

        if not citizen_info:
            if unverified_profile_keys:
                orch = get_or_create_orchestrator(sid)
                return _ok(rid, sid, "form.fill_result", {
                    "ai_status": "partial",
                    "ai_issues": [],
                    "fill_success": False,
                    "fill_results": [],
                    "validation_ok": False,
                    "validation_summary": {"native_valid": False, "required_valid": False},
                    "missing_fields": ["name", "dob", "gender"],
                    "manual_review_fields": sorted(unverified_profile_keys),
                    "pending_field": "name",
                    "next_question": (
                        "I found extracted fields in your uploaded documents "
                        f"({', '.join(sorted(unverified_profile_keys))}) that still need verification. "
                        "Please approve them in Documents, or tell me your full name."
                    ),
                    "ready_for_review": False,
                    "progress": {
                        "fields_discovered": len(getattr(orch, "_dom_fields", []) or []),
                        "mappings_accepted": 0,
                        "fields_filled": 0,
                        "documents_uploaded": len(self._session_uploaded_docs.get(sid, [])),
                        "missing_fields": ["name", "dob", "gender"],
                        "field_statuses": [],
                    },
                    "_note": note,
                })
            return _err(
                rid, sid, "missing_citizen_info",
                "Submit citizen information via user.text.submit before filling."
            )

        orch = get_or_create_orchestrator(sid)

        # 2. Run M4 Contract V1 through the orchestrator's DOMAIAdapter. The
        # adapter constructs the privacy-safe request and validates its result.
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

        # 3b. If an authenticated user has uploaded relevant, non-failed documents,
        # attach them to any <input type="file"> on the portal form.
        if user_id:
            docs = profile_store.list_documents(user_id)
            relevant_categories = {"academic", "income", "caste", "identity", "bank", "general"}
            relevant_types = {
                "marks_card", "income_certificate", "caste_certificate",
                "aadhaar", "bank_passbook", "ration_card",
            }
            doc_pairs: list[tuple[str, str]] = []
            for d in docs:
                if d.get("ocr_status") == "failed":
                    continue
                if (
                    d.get("category") not in relevant_categories
                    and d.get("document_type") not in relevant_types
                ):
                    continue
                doc_id = d["document_id"]
                doc_path = profile_store.get_document_file_path(
                    user_id=user_id,
                    document_id=doc_id,
                )
                if doc_path is not None:
                    doc_pairs.append((doc_id, str(doc_path)))
            if doc_pairs:
                upload_res = await orch.upload_document_file(
                    [p for _, p in doc_pairs]
                )
                if upload_res.get("success"):
                    uploaded = self._session_uploaded_docs.setdefault(sid, [])
                    attached_cnt = int(upload_res.get("uploaded_count") or 1)
                    for doc_id, _ in doc_pairs[:attached_cnt]:
                        if doc_id not in uploaded:
                            uploaded.append(doc_id)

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

        # 6. Build actionable missing-field / next-question metadata for Flutter.
        missing_fields, manual_review_fields, pending_field, next_question = (
            _build_missing_field_prompt(
                citizen_info=citizen_info,
                fill_results=fill_result.get("results", []),
                ready_for_review=ready_for_review,
            )
        )

        # 7. Create a pending confirmation token (backend-initiated).
        public_fills = _public_fill_results(fill_result.get("results", []))
        filled_count = sum(1 for item in public_fills if item.get("status") == "filled")
        mapped_count = len(ai_result.get("values", {}) or {})
        docs_uploaded_count = len(self._session_uploaded_docs.get(sid, []))
        summary: dict[str, Any] = {
            "ai_status": ai_status,
            "ai_issues": _public_ai_issues(ai_result.get("issues", [])),
            "fill_success": fill_success,
            "fill_results": public_fills,
            "validation_ok": validate_ok,
            "validation_summary": {
                "native_valid": validate_result.get("native_valid"),
                "required_valid": validate_result.get("required_valid"),
            },
            "missing_fields": missing_fields,
            "manual_review_fields": manual_review_fields,
            "pending_field": pending_field,
            "next_question": next_question,
            "ready_for_review": ready_for_review,
            "progress": {
                "fields_discovered": max(
                    len(getattr(orch, "_dom_fields", []) or []),
                    len(public_fills),
                ),
                "mappings_accepted": len(ai_result.get("values", {}) or {}),
                "fields_filled": filled_count,
                "documents_uploaded": docs_uploaded_count,
                "missing_fields": missing_fields,
                "field_statuses": public_fills,
            },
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
