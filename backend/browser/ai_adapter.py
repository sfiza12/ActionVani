"""Safely adapt Playwright DOM metadata to the ActionVani AI mapping contract.

The adapter deliberately keeps the browser metadata and the AI-facing field
descriptions separate. AI results are checked against the original metadata and
FormFiller's name/id/label matching rules before a values mapping is returned.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import re
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Optional, Protocol

from browser.form_filler import FormFiller, _find_field_index


class _ResponseModel(Protocol):
    """Small interface implemented by the approved Pydantic response model."""

    @classmethod
    def model_validate(cls, value: Any) -> Any: ...


_RESPONSE_CATEGORIES = (
    "suggested_mappings",
    "missing_fields",
    "ambiguous_mappings",
    "manual_handling",
)

# These aliases match the deterministic Member 4 mock's current fixed contract.
# Keep this list limited to conflict detection; value mapping remains Member 4's job.
_KNOWN_ALIAS_GROUPS: dict[str, tuple[str, ...]] = {
    "name": ("name", "full_name", "applicant_name"),
    "dob": ("dob", "date_of_birth", "birth_date"),
    "gender": ("gender", "sex"),
    "agreement": ("agreement", "terms_agreed", "agreed"),
}
_ALIAS_GROUP_BY_KEY = {
    alias: aliases
    for aliases in _KNOWN_ALIAS_GROUPS.values()
    for alias in aliases
}

_SENSITIVE_WORDS = {
    "password",
    "passwd",
    "pwd",
    "passcode",
    "otp",
    "totp",
    "mfa",
    "token",
    "secret",
    "credential",
    "credentials",
    "authorization",
    "auth",
    "apikey",
    "security_code",
    "verification_code",
    "one_time_code",
}
_SENSITIVE_PIN_NAMES = {
    "pin",
    "login_pin",
    "security_pin",
    "atm_pin",
    "transaction_pin",
    "upi_pin",
    "pin_number",
}
_SUPPORTED_INPUT_TYPES = {"text", "date", "checkbox"}


def _normalise_key(value: Any) -> str:
    return str(value).strip().casefold()


def _is_sensitive_identifier(value: Any) -> bool:
    """Identify credential names while allowing ordinary postal PIN codes."""
    normalised = re.sub(r"[^a-z0-9]+", "_", str(value).strip().casefold()).strip("_")
    if not normalised:
        return False
    if normalised in _SENSITIVE_PIN_NAMES:
        return True
    if normalised in _SENSITIVE_WORDS:
        return True
    words = set(normalised.split("_"))
    compact = normalised.replace("_", "")
    return bool(words & _SENSITIVE_WORDS) or compact in _SENSITIVE_WORDS


def _field_identifier(field: Mapping[str, Any]) -> Optional[str]:
    """Use the same name, then ID, then label preference as the AI schema."""
    for attribute in ("name", "id", "label"):
        value = field.get(attribute)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _field_type(field: Mapping[str, Any]) -> str:
    tag = str(field.get("tag", "")).strip().casefold()
    raw_type = str(field.get("type") or tag or "text").strip().casefold()
    if tag == "select" or raw_type in {"select", "select-multiple", "multi-select"}:
        if bool(field.get("multiple")) or raw_type in {"select-multiple", "multi-select"}:
            return "select-multiple"
        return "select"
    if tag == "textarea":
        return "textarea"
    return raw_type


def _is_sensitive_field(field: Mapping[str, Any]) -> bool:
    if _field_type(field) == "password":
        return True
    return any(
        _is_sensitive_identifier(field.get(attribute, ""))
        for attribute in ("name", "id", "label")
    )


def _is_supported_field(field: Mapping[str, Any]) -> bool:
    """Mirror FormFiller's supported control set, with textarea tag handling."""
    if field.get("disabled") or field.get("read_only") or _is_sensitive_field(field):
        return False

    tag = str(field.get("tag", "")).strip().casefold()
    field_type = _field_type(field)
    if field_type == "select-multiple":
        return False
    if tag == "textarea":
        return True
    if tag == "select" or field_type == "select":
        return not bool(field.get("multiple"))
    if tag == "input":
        return field_type in _SUPPORTED_INPUT_TYPES

    # Metadata from DOMExtractor always has a tag. This fallback keeps small
    # callers compatible while rejecting every type outside FormFiller's set.
    return field_type in _SUPPORTED_INPUT_TYPES or field_type == "select"


def _enabled_option_values(field: Mapping[str, Any]) -> list[str]:
    """Return only literal string values from enabled DOM option records."""
    options = field.get("options")
    if not isinstance(options, Sequence) or isinstance(options, (str, bytes)):
        return []

    values: list[str] = []
    for option in options:
        if not isinstance(option, Mapping) or option.get("disabled"):
            continue
        if "value" not in option or not isinstance(option.get("value"), str):
            continue
        values.append(option["value"])
    return values


def _values_equal(left: Any, right: Any) -> bool:
    try:
        return bool(left == right)
    except Exception:
        return False


class DOMAIAdapter:
    """Bridge DOMExtractor metadata to an injected form-reasoning function.

    Args:
        reasoning_function: Synchronous ``process_form_fields``-compatible callable.
        response_model: Optional approved ``FormMappingResponse`` model. It is
            imported lazily from ``backend.ai.common.schemas`` when omitted, so
            this module remains importable before Member 4's package is merged.

    ``adapt`` is synchronous for standalone use. Async FastAPI handlers should
    call ``adapt_in_worker_thread`` so synchronous reasoning never blocks the
    event loop.
    """

    def __init__(
        self,
        reasoning_function: Callable[[list[dict[str, Any]], dict[str, Any]], Any],
        *,
        response_model: Optional[type[_ResponseModel]] = None,
    ) -> None:
        if not callable(reasoning_function):
            raise TypeError("reasoning_function must be callable")
        self._reasoning_function = reasoning_function
        self._response_model = response_model

    @staticmethod
    def _is_event_loop_active() -> bool:
        """Return ``True`` when called from a *genuine* ``asyncio`` event loop.

        Playwright's **synchronous** API runs its own background ``asyncio``
        loop on the calling thread. In that situation ``asyncio.get_running_loop``
        returns a loop, but we must treat the call as *synchronous* so that the
        adapter can be used without raising ``sync_call_inside_event_loop``.

        The implementation therefore inspects the currently‑running task (or,
        if none, all tasks) and looks for Playwright‑specific coroutine names
        and source filenames (e.g. ``PlaywrightContextManager`` or files
        containing ``playwright`` together with ``sync_api`` / ``_impl``). These
        checks are deliberately tied to Playwright's internal implementation –
        they are the only reliable way, today, to differentiate Playwright's
        internal loop from a true async application task.

        **Important:** The detection relies on private Playwright internals.
        If Playwright changes its internal coroutine names or module layout,
        this logic may need to be revisited. Nevertheless it correctly rejects
        genuine asynchronous tasks while allowing synchronous Playwright calls.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False

        if hasattr(loop, "is_running") and not loop.is_running():
            return False

        try:
            task = asyncio.current_task(loop)
        except Exception:
            task = None

        if task is not None:
            coro = getattr(task, "get_coro", lambda: None)()
            coro_name = getattr(coro, "__qualname__", "")
            if "PipeTransport" in coro_name or "PlaywrightContextManager" in coro_name:
                return False
            code = getattr(coro, "cr_code", None)
            filename = getattr(code, "co_filename", "")
            if "playwright" in filename and ("sync_api" in filename or "_impl" in filename):
                return False
            return True

        # When task is None, check if loop is Playwright's sync_api internal loop
        try:
            all_tasks = asyncio.all_tasks(loop)
            for t in all_tasks:
                coro = getattr(t, "get_coro", lambda: None)()
                coro_name = getattr(coro, "__qualname__", "")
                if "PlaywrightContextManager" in coro_name:
                    return False
                code = getattr(coro, "cr_code", None)
                filename = getattr(code, "co_filename", "")
                if "playwright" in filename and ("sync_api" in filename or "_impl" in filename):
                    return False
        except Exception:
            pass

        return True

    def adapt(
        self,
        dom_fields: Sequence[Mapping[str, Any]],
        user_information: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Return preserved DOM fields, validated AI categories and safe fill values.

        Actual user information is replaced with opaque per-key markers before
        reasoning. Only a validated marker is restored after independent checks.
        Error and issue messages contain no requested or actual field values.
        """
        try:
            original_fields = self._copy_dom_fields(dom_fields)
        except (TypeError, ValueError, copy.Error):
            return self._failure("invalid_dom_metadata", "DOM metadata must be a sequence of field objects.")

        if self._is_event_loop_active():
            return self._failure(
                "sync_call_inside_event_loop",
                "Use adapt_in_worker_thread from an async event loop.",
                fields=original_fields,
            )

        if not isinstance(user_information, Mapping):
            return self._failure(
                "invalid_user_information",
                "User information must be a mapping.",
                fields=original_fields,
            )
        if any(not isinstance(key, str) for key in user_information):
            return self._failure(
                "invalid_user_information",
                "User information keys must be strings.",
                fields=original_fields,
            )

        ai_fields = [self._normalise_field(field) for field in original_fields]
        safe_information, value_lookup, conflicts = self._prepare_user_information(
            original_fields, user_information
        )
        if conflicts:
            return {
                "status": "blocked",
                "fields": original_fields,
                "values": {},
                "response": None,
                "ready_for_review": False,
                "issues": conflicts,
            }

        try:
            response_model = self._resolve_response_model()
        except Exception:
            return self._failure(
                "response_schema_unavailable",
                "The approved FormMappingResponse schema is not available.",
                fields=original_fields,
            )

        try:
            raw_response = self._reasoning_function(ai_fields, safe_information)
            if inspect.isawaitable(raw_response):
                close = getattr(raw_response, "close", None)
                if callable(close):
                    close()
                return self._failure(
                    "async_reasoner_not_supported",
                    "The injected reasoning function must be synchronous.",
                    fields=original_fields,
                )
            validated = response_model.model_validate(raw_response)
            payload = self._dump_model(validated)
        except Exception:
            return self._failure(
                "invalid_ai_response",
                "The reasoning response did not validate against FormMappingResponse.",
                fields=original_fields,
            )

        if not isinstance(payload, dict):
            return self._failure(
                "invalid_ai_response",
                "The validated reasoning response was not an object.",
                fields=original_fields,
            )

        categories = {
            category: payload.get(category, [])
            for category in _RESPONSE_CATEGORIES
        }
        if any(not isinstance(items, list) for items in categories.values()):
            return self._failure(
                "invalid_ai_response",
                "The reasoning response mapping categories were invalid.",
                fields=original_fields,
            )

        suggested = categories["suggested_mappings"]
        resolutions = [self._resolve_suggestion(field, original_fields) for field in suggested]
        index_counts: dict[int, int] = {}
        for resolution in resolutions:
            index = resolution.get("index")
            if index is not None:
                index_counts[index] = index_counts.get(index, 0) + 1

        values: dict[str, Any] = {}
        rejected: list[dict[str, Any]] = []
        accepted_suggestions: list[dict[str, Any]] = []
        added_manual: list[dict[str, Any]] = []

        for mapping, resolution in zip(suggested, resolutions):
            if not isinstance(mapping, Mapping):
                rejected.append({"code": "invalid_mapping", "message": "A suggested mapping was malformed."})
                continue

            reason = resolution.get("error")
            index = resolution.get("index")
            if index is not None and index_counts.get(index, 0) > 1:
                reason = "duplicate_suggestion"

            actual_field = original_fields[index] if index is not None else None
            token = mapping.get("value")
            if reason is None and actual_field is not None:
                reason = self._validate_suggestion(mapping, actual_field, token, value_lookup)

            if reason is not None or actual_field is None:
                safe_mapping = self._manual_mapping(mapping, actual_field, reason or "unresolved_target")
                added_manual.append(safe_mapping)
                rejected.append({
                    "code": reason or "unresolved_target",
                    "field": self._safe_target(mapping.get("target_field")),
                    "message": self._issue_message(reason or "unresolved_target"),
                })
                continue

            target_field = mapping["target_field"]
            _, restored_value = value_lookup[token]
            value_issue = self._validate_fill_value(actual_field, restored_value)
            if value_issue:
                added_manual.append(self._manual_mapping(mapping, actual_field, value_issue))
                rejected.append({
                    "code": value_issue,
                    "field": target_field,
                    "message": self._issue_message(value_issue),
                })
                continue

            if actual_field is not None and (_field_type(actual_field) == "select" or str(actual_field.get("tag", "")).strip().casefold() == "select"):
                matched_opt = FormFiller._find_option(actual_field, restored_value)
                if matched_opt is not None and matched_opt.get("value") is not None:
                    restored_value = str(matched_opt["value"])

            accepted = copy.deepcopy(dict(mapping))
            accepted["value"] = restored_value
            accepted_suggestions.append(accepted)
            values[target_field] = restored_value

        categories["suggested_mappings"] = accepted_suggestions
        categories["manual_handling"].extend(added_manual)

        # Rebuild the consolidated list after transforming suggestions.
        payload.update(categories)
        payload["all_mappings"] = [
            mapping
            for category in _RESPONSE_CATEGORIES
            for mapping in categories[category]
        ]
        if added_manual:
            payload["ready_for_review"] = False

        try:
            final_response = response_model.model_validate(payload)
            final_payload = self._dump_model(final_response)
        except Exception:
            # A schema incompatibility must never leak unvalidated values to filler.
            return self._failure(
                "invalid_transformed_response",
                "The independently checked response did not satisfy FormMappingResponse.",
                fields=original_fields,
            )

        if not isinstance(final_payload, dict):
            return self._failure(
                "invalid_transformed_response",
                "The transformed response was not an object.",
                fields=original_fields,
            )

        unresolved = any(final_payload.get(category) for category in (
            "missing_fields", "ambiguous_mappings", "manual_handling"
        ))
        return {
            "status": "partial" if rejected or unresolved else "ok",
            "fields": original_fields,
            "values": values,
            "response": final_payload,
            # This is forwarded for display only; it does not authorize submission.
            "ready_for_review": bool(final_payload.get("ready_for_review", False)),
            "issues": rejected,
        }

    async def adapt_in_worker_thread(
        self,
        dom_fields: Sequence[Mapping[str, Any]],
        user_information: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Run the synchronous adapter and reasoner away from an async event loop."""
        return await asyncio.to_thread(self.adapt, dom_fields, user_information)

    @staticmethod
    def _copy_dom_fields(dom_fields: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not isinstance(dom_fields, Sequence) or isinstance(dom_fields, (str, bytes)):
            raise TypeError("DOM fields must be a sequence")
        copied: list[dict[str, Any]] = []
        for field in dom_fields:
            if not isinstance(field, Mapping):
                raise TypeError("Each DOM field must be a mapping")
            copied.append(copy.deepcopy(dict(field)))
        return copied

    @staticmethod
    def _normalise_field(field: Mapping[str, Any]) -> dict[str, Any]:
        """Build only the candidate properties accepted by FormFieldCandidate."""
        candidate = {
            "name": field.get("name"),
            "id": field.get("id"),
            "label": field.get("label"),
            "type": _field_type(field),
            "selector": field.get("selector"),
            "required": bool(field.get("required", False)),
        }
        if candidate["type"] in {"select", "select-multiple"}:
            candidate["options"] = _enabled_option_values(field)
        return candidate

    def _prepare_user_information(
        self,
        fields: Sequence[Mapping[str, Any]],
        user_information: Mapping[str, Any],
    ) -> tuple[dict[str, str], dict[str, tuple[str, Any]], list[dict[str, str]]]:
        normalized_values: dict[str, list[Any]] = {}
        for key, value in user_information.items():
            normalized_key = _normalise_key(key)
            if not normalized_key or _is_sensitive_identifier(normalized_key):
                continue
            normalized_values.setdefault(normalized_key, []).append(value)

        conflicts: list[dict[str, str]] = []
        seen_conflicts: set[tuple[str, str]] = set()
        for field in fields:
            if _is_sensitive_field(field) or not _is_supported_field(field):
                continue
            identifier = _field_identifier(field)
            if identifier is None:
                continue
            normalized_identifier = identifier.casefold()
            aliases = _ALIAS_GROUP_BY_KEY.get(normalized_identifier, (normalized_identifier,))
            values = [value for alias in aliases for value in normalized_values.get(alias, [])]
            if len(values) < 2 or all(_values_equal(values[0], value) for value in values[1:]):
                continue
            conflict_key = (identifier, normalized_identifier)
            if conflict_key not in seen_conflicts:
                seen_conflicts.add(conflict_key)
                conflicts.append({
                    "code": "conflicting_user_information",
                    "field": identifier,
                    "message": "Conflicting information was supplied through aliases for this field.",
                })

        safe_information: dict[str, str] = {}
        token_values: dict[str, tuple[str, Any]] = {}
        for key, values in normalized_values.items():
            if len(values) > 1 and not all(_values_equal(values[0], value) for value in values[1:]):
                # This key is already represented by an alias conflict when used.
                continue
            actual_value = values[0]
            if actual_value is None:
                continue
            token = f"__actionvani_value_{uuid.uuid4().hex}__"
            safe_information[key] = token
            token_values[token] = (key, actual_value)
        return safe_information, token_values, conflicts

    def _resolve_suggestion(
        self,
        mapping: Any,
        original_fields: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        if not isinstance(mapping, Mapping):
            return {"error": "invalid_mapping"}
        target = mapping.get("target_field")
        if not isinstance(target, str) or not target.strip():
            return {"error": "missing_target"}

        index, match_error = _find_field_index(original_fields, target)
        if index is None:
            return {"error": match_error or "missing_target"}

        field = original_fields[index]
        # FormFiller matches case-insensitively, but the AI target must still be
        # an exact identifier present in the resolved source record.
        identifiers = [field.get(key) for key in ("name", "id", "label")]
        if target not in identifiers:
            return {"index": index, "error": "invented_target"}
        return {"index": index}

    def _validate_suggestion(
        self,
        mapping: Mapping[str, Any],
        field: Mapping[str, Any],
        token: Any,
        value_lookup: Mapping[str, tuple[str, Any]],
    ) -> Optional[str]:
        if field.get("disabled"):
            return "disabled_field"
        if field.get("read_only"):
            return "read_only_field"
        if _is_sensitive_field(field):
            return "sensitive_field"
        if not _is_supported_field(field):
            return "unsupported_control"

        selector = field.get("selector")
        if not isinstance(selector, str) or not selector.strip():
            return "missing_selector"
        if mapping.get("selector") != selector:
            return "selector_mismatch"
        if mapping.get("field_type") != _field_type(field):
            return "field_type_mismatch"
        if mapping.get("label") != field.get("label"):
            return "label_mismatch"
        if not isinstance(token, str) or token not in value_lookup:
            return "unrecognized_value"
        supplied_key, _ = value_lookup[token]
        identifier = _field_identifier(field)
        normalized_identifier = _normalise_key(identifier) if identifier else ""
        allowed_keys = _ALIAS_GROUP_BY_KEY.get(normalized_identifier, (normalized_identifier,))
        if supplied_key not in allowed_keys:
            return "value_field_mismatch"
        return None

    @staticmethod
    def _validate_fill_value(field: Mapping[str, Any], value: Any) -> Optional[str]:
        tag = str(field.get("tag", "")).strip().casefold()
        field_type = _field_type(field)
        if field_type == "checkbox":
            return None if isinstance(value, bool) else "invalid_checkbox_value"
        if field_type == "date":
            if not isinstance(value, str):
                return "invalid_date_value"
            try:
                from datetime import date

                parsed_date = date.fromisoformat(value)
            except ValueError:
                return "invalid_date_value"
            if parsed_date.isoformat() != value:
                return "invalid_date_value"
            return None
        if tag == "textarea" or field_type in {"text", "textarea"}:
            return None if isinstance(value, (str, int, float)) and not isinstance(value, bool) else "invalid_text_value"
        if tag == "select" or field_type == "select":
            option = FormFiller._find_option(field, value)
            if option is None:
                return "invalid_select_option"
            if option.get("disabled"):
                return "disabled_option"
            return None
        return "unsupported_control"

    @staticmethod
    def _manual_mapping(
        mapping: Mapping[str, Any],
        field: Optional[Mapping[str, Any]],
        reason: str,
    ) -> dict[str, Any]:
        target = _field_identifier(field) if field is not None else None
        return {
            "target_field": target,
            "field_id": target,
            "value": None,
            "status": "manual_handling",
            "field_type": _field_type(field) if field is not None else mapping.get("field_type", "text"),
            "selector": field.get("selector") if field is not None else None,
            "label": field.get("label") if field is not None else None,
            "confidence": None,
            "reasoning": f"Adapter rejected this suggestion: {reason}.",
            "clarification_prompt": None,
            "candidate_values": None,
        }

    @staticmethod
    def _issue_message(code: str) -> str:
        messages = {
            "missing_target": "The suggestion has no usable DOM field identifier.",
            "missing_field": "No original DOM field matches this identifier.",
            "ambiguous_field": "More than one DOM field matches this identifier.",
            "invented_target": "The identifier is not an exact identifier on the resolved DOM field.",
            "duplicate_suggestion": "More than one suggestion resolves to the same DOM field.",
            "unsupported_control": "This control is not supported for automatic filling.",
            "disabled_field": "Disabled fields cannot be filled.",
            "read_only_field": "Read-only fields cannot be filled.",
            "sensitive_field": "Credential fields cannot be filled through this adapter.",
            "missing_selector": "The original DOM field has no usable selector.",
            "selector_mismatch": "The suggested selector does not exactly match the original DOM metadata.",
            "field_type_mismatch": "The suggested control type does not match the original DOM metadata.",
            "label_mismatch": "The suggested label does not match the original DOM metadata.",
            "unrecognized_value": "The suggestion did not refer to a supplied user-information value.",
            "value_field_mismatch": "The supplied value is not associated with this field identifier.",
            "invalid_checkbox_value": "Checkbox suggestions must resolve to true or false.",
            "invalid_date_value": "Date suggestions must use a valid ISO date.",
            "invalid_text_value": "Text suggestions must be scalar text or numeric values.",
            "invalid_select_option": "The suggested value does not match an available dropdown option.",
            "disabled_option": "The suggested dropdown option is disabled.",
        }
        return messages.get(code, "The suggestion was rejected by the adapter.")

    @staticmethod
    def _safe_target(target: Any) -> Optional[str]:
        return target if isinstance(target, str) and target.strip() else None

    @staticmethod
    def _dump_model(model: Any) -> Any:
        dump = getattr(model, "model_dump", None)
        if callable(dump):
            try:
                return dump(mode="python")
            except TypeError:
                return dump()
        if isinstance(model, Mapping):
            return copy.deepcopy(dict(model))
        raise TypeError("Response model does not provide model_dump()")

    def _resolve_response_model(self) -> type[_ResponseModel]:
        if self._response_model is not None:
            return self._response_model
        # The documented server command runs from backend/, which places that
        # directory (but not the repository root) on sys.path. Member 4's
        # package uses the import path backend.ai.common.schemas, so make the
        # repository package root available before the lazy import.
        repository_root = str(Path(__file__).resolve().parents[2])
        if repository_root not in sys.path:
            sys.path.insert(0, repository_root)
        try:
            from backend.ai.common.schemas import FormMappingResponse
        except ImportError as exc:
            raise ImportError("Member 4's FormMappingResponse schema is not merged") from exc
        return FormMappingResponse

    @staticmethod
    def _failure(
        code: str,
        message: str,
        *,
        fields: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        return {
            "status": "error",
            "fields": fields or [],
            "values": {},
            "response": None,
            "ready_for_review": False,
            "issues": [{"code": code, "message": message}],
        }
