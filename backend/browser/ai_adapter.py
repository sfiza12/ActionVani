"""Privacy-preserving adapter for the ActionVani AI mapping contract.

DOM identifiers, selectors, option values and user values stay in private M3
reference tables. The injected reasoner receives only opaque references and
safe descriptive metadata. Only independently validated references can produce
the values mapping consumed by FormFiller.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import inspect
import json
import re
import secrets
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Protocol

from app.sensitive_data import contains_restricted_secret, is_sensitive_field_identifier
from browser.form_filler import FormFiller, _find_field_index


class _ResponseModel(Protocol):
    @classmethod
    def model_validate(cls, value: Any) -> Any: ...


_CATEGORIES = (
    "suggested_mappings",
    "missing_fields",
    "ambiguous_mappings",
    "manual_handling",
)
_CATEGORY_ALIASES = {
    "suggested_mappings": "suggested",
    "missing_fields": "missing",
    "ambiguous_mappings": "ambiguous",
}
_STATUS_BY_CATEGORY = {
    "suggested_mappings": "suggested",
    "missing_fields": "missing",
    "ambiguous_mappings": "ambiguous",
    "manual_handling": "manual_handling",
}
_CONTRACT_V1_STATUS_TRANSLATION = {
    "mapped": "suggested",
    "suggested": "suggested",
    "missing_value": "missing",
    "missing": "missing",
    "unsupported": "manual_handling",
    "manual_handling": "manual_handling",
    "ambiguous": "ambiguous",
}
_CONTRACT_V1_METADATA_KEYS = (
    "tag", "disabled", "read_only", "multiple", "sensitive", "supported",
    "consent_control",
)
_CONTRACT_V1_VALIDATION_KEYS = (
    "required", "supported_type", "min_length", "max_length", "pattern_required",
    "pattern_verifiable_by_m3", "format", "min", "max", "step",
    "allowed_option_refs", "option_match", "requires_explicit_consent",
)

# These aliases are used only for M3's independent source-to-target check.
_ALIAS_GROUPS: dict[str, frozenset[str]] = {
    "name": frozenset({
        "name", "fullname", "applicantname", "candidate_name", "student_name",
        "citizen_name", "your_name", "applicant_name", "full_name",
    }),
    "date": frozenset({"dob", "dateofbirth", "birthdate", "date_of_birth", "birth_date"}),
    "gender": frozenset({"gender", "sex"}),
    "address": frozenset({
        "address", "current_address", "residential_address",
        "present_address", "postal_address", "residence_address",
    }),
    "agreement": frozenset({
        "agreement", "termsagreed", "terms_agreed", "agreed", "consent",
        "termsconsent", "terms_consent",
    }),
}
_ALIAS_TO_GROUP = {
    re.sub(r"[^a-z0-9]+", "", alias.casefold()): group
    for group, aliases in _ALIAS_GROUPS.items()
    for alias in aliases
}
_DATE_KEYS = _ALIAS_GROUPS["date"]
_CONSENT_KEYS = _ALIAS_GROUPS["agreement"]
_CONSENT_TEXT = re.compile(
    r"(?i)\b(?:agree(?:ment)?|consent|terms|declaration|undertaking|"
    r"affirm(?:ation)?|acknowledg(?:e|ment)|certify|authorize|privacy\s+policy|i\s+have\s+read)\b"
)

_EXECUTABLE_TYPES = {
    "text", "date", "textarea", "select", "checkbox", "number", "email", "tel",
}
_KNOWN_FIELD_TYPES = _EXECUTABLE_TYPES | {
    "select-multiple", "radio", "password", "hidden", "file", "number",
    "email", "tel", "url", "search", "range", "color", "submit",
    "button", "reset", "image",
}
_SAFE_TAGS = {"input", "select", "textarea"}
_SAFE_TASK_TYPES = {"form_mapping", "form_filling"}
_SAFE_LANGUAGES = {"en", "hi", "kn"}
_SIMPLE_PII_PATTERNS = (
    re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"),
    re.compile(r"\b[6-9]\d{9}\b"),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
)


def _normalise_key(value: Any) -> str:
    """Normalise a metadata/key label for local comparisons only."""
    raw = str(value).strip()
    raw = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw)
    return re.sub(r"[^a-z0-9]+", "_", raw.casefold()).strip("_")


def _compact_key(value: Any) -> str:
    return _normalise_key(value).replace("_", "")


def _is_sensitive_identifier(value: Any) -> bool:
    return is_sensitive_field_identifier(value)


def _field_type(field: Mapping[str, Any]) -> str:
    tag = str(field.get("tag", "")).strip().casefold()
    raw_type = str(field.get("type") or tag or "text").strip().casefold()
    if tag == "select" or raw_type in {"select", "select-multiple", "multi-select"}:
        return "select-multiple" if field.get("multiple") or raw_type in {
            "select-multiple", "multi-select"
        } else "select"
    if tag == "textarea":
        return "textarea"
    return raw_type if raw_type in _KNOWN_FIELD_TYPES else "unsupported"


def _field_identifier(field: Mapping[str, Any]) -> Optional[str]:
    for attribute in ("name", "id", "label"):
        value = field.get(attribute)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _is_sensitive_field(field: Mapping[str, Any]) -> bool:
    if _field_type(field) in {"password", "hidden"}:
        return True
    return any(_is_sensitive_identifier(field.get(key, "")) for key in ("name", "id", "label"))


def _is_consent_field(field: Mapping[str, Any]) -> bool:
    text = " ".join(str(field.get(key) or "") for key in ("name", "id", "label"))
    return bool(_CONSENT_TEXT.search(re.sub(r"[_-]+", " ", text)))


def _is_consent_key(key: Any) -> bool:
    return bool(_CONSENT_TEXT.search(re.sub(r"[_-]+", " ", str(key or ""))))


def _is_supported_field(field: Mapping[str, Any]) -> bool:
    field_type = _field_type(field)
    tag = str(field.get("tag", "")).strip().casefold()
    if (
        field.get("disabled")
        or field.get("read_only")
        or field.get("visible") is False
        or _is_sensitive_field(field)
        or _is_consent_field(field)
        or field_type not in _EXECUTABLE_TYPES
    ):
        return False
    if field_type == "select-multiple":
        return False
    if field_type == "select":
        return tag in {"", "select"} and not bool(field.get("multiple"))
    if field_type == "textarea":
        return tag in {"", "textarea"}
    return tag in {"", "input"}


def _safe_text(value: Any, *, fallback: str, limit: int = 120) -> str:
    """Clean display text before it crosses the M3/M4 boundary."""
    if not isinstance(value, str) or contains_restricted_secret(value):
        return fallback
    text = " ".join("".join(ch for ch in value if ch.isprintable()).split())
    for pattern in _SIMPLE_PII_PATTERNS:
        text = pattern.sub("[redacted]", text)
    text = re.sub(r"(?i)(password|otp|token|secret|pin)\s*[:=]\s*\S+", r"\1 [redacted]", text)
    return text[:limit] if text else fallback


def _contains_protected_text(text: str, protected_texts: Sequence[str]) -> bool:
    folded = text.casefold()
    compact = _compact_key(text)
    for protected in protected_texts:
        if not isinstance(protected, str) or not protected:
            continue
        needle = protected.casefold()
        if len(needle) == 1:
            if folded.strip() == needle:
                return True
            continue
        if needle in folded:
            return True
    return False


def _neutral_label(index: int, protected_texts: Sequence[str]) -> str:
    """Choose a neutral display label that does not echo supplied private text."""
    for candidate in (
        f"Form field {index + 1}",
        f"Control {index + 1}",
        f"Entry {index + 1}",
    ):
        if not _contains_protected_text(candidate, protected_texts):
            return candidate
    for _ in range(64):
        candidate = f"Form item {secrets.token_urlsafe(9)}"
        if not _contains_protected_text(candidate, protected_texts):
            return candidate
    # Extremely adversarial identifiers can collide with every conventional
    # fallback. A generated label remains safe after the same deny check.
    candidate = ""
    while not candidate or _contains_protected_text(candidate, protected_texts):
        candidate = "Control " + "".join(
            chr(secrets.randbelow(0x2FFF) + 0x1000) for _ in range(12)
        )
    return candidate


def _safe_semantic_description(value: Any) -> Optional[str]:
    """Use a safe synonym when a natural alias collides with a private ID."""
    group = _ALIAS_TO_GROUP.get(_compact_key(value))
    return {
        "name": "Applicant details",
        "date": "Date of birth",
        "gender": "Sex",
        "address": "Current residence",
        "agreement": "Declaration",
    }.get(group)


def _safe_field_label(
    field: Mapping[str, Any],
    index: int,
    protected_texts: Sequence[str] = (),
) -> str:
    fallback = _neutral_label(index, protected_texts)
    if _is_sensitive_field(field):
        return fallback
    label = _safe_text(field.get("label"), fallback="")
    if not label:
        return fallback
    if _contains_protected_text(label, protected_texts):
        for attribute in ("name", "id", "label"):
            semantic = _safe_semantic_description(field.get(attribute))
            if semantic and not _contains_protected_text(semantic, protected_texts):
                return semantic
        return fallback
    return label


def _safe_source_label(key: str, protected_texts: Sequence[str] = ()) -> str:
    if _is_sensitive_identifier(key):
        return ""
    display = re.sub(r"[_-]+", " ", key).strip()
    display = _safe_text(display, fallback="", limit=80)
    if not display:
        return "provided information"
    if _contains_protected_text(display, protected_texts):
        return _safe_semantic_description(key) or "provided information"
    return display


def _iter_private_text(value: Any):
    """Yield strings and mapping keys without retaining or logging them."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for child in value.values():
            yield from _iter_private_text(child)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for child in value:
            yield from _iter_private_text(child)


def _iter_request_text(value: Any):
    """Yield serialized payload values, excluding fixed schema property names."""
    if isinstance(value, Mapping):
        for child in value.values():
            yield from _iter_request_text(child)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for child in value:
            yield from _iter_request_text(child)
    elif isinstance(value, str):
        match = re.fullmatch(r"(?:field|value|option)_([A-Za-z0-9_-]{32})", value)
        yield match.group(1) if match else value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield str(value)


def _data_type(value: Any, source_key: str) -> Optional[str]:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (date, datetime)):
        return "date" if not isinstance(value, datetime) else None
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        if _compact_key(source_key) in {_compact_key(k) for k in _DATE_KEYS}:
            return "date"
        return "string"
    return None


def _unique_ref(
    prefix: str,
    used: set[str],
    protected_texts: Sequence[str] = (),
) -> str:
    while True:
        random_part = secrets.token_urlsafe(24)
        reference = f"{prefix}_{random_part}"
        if reference not in used and not any(
            len(term) >= 3 and term.casefold() in random_part.casefold()
            for term in protected_texts
            if isinstance(term, str) and term
        ):
            used.add(reference)
            return reference


def _fingerprint(fields: Sequence[Mapping[str, Any]]) -> str:
    serialized = json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _values_equal(left: Any, right: Any) -> bool:
    try:
        return bool(left == right)
    except Exception:
        return False


def _nonnegative_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


@dataclass(frozen=True)
class _FieldReference:
    field_id: str
    index: int
    field: dict[str, Any]
    identifier: Optional[str]
    label: str
    field_type: str
    supported: bool
    unambiguous: bool


@dataclass(frozen=True)
class _ValueReference:
    value_ref: str
    source_key: str
    value: Any
    data_type: str


@dataclass(frozen=True)
class _OptionReference:
    option_ref: str
    field_id: str
    value: str
    label: str
    match_label: str


@dataclass(frozen=True)
class _Scope:
    session_id: str
    request_id: str
    draft_revision: int
    dom_revision: int
    dom_fingerprint: str


@dataclass
class _PrivateReferenceStore:
    """Non-serializable, request-scoped reference-to-value tables."""

    scope: _Scope
    fields_by_id: dict[str, _FieldReference] = field(default_factory=dict)
    values_by_ref: dict[str, _ValueReference] = field(default_factory=dict)
    options_by_ref: dict[str, _OptionReference] = field(default_factory=dict)
    used_refs: set[str] = field(default_factory=set)

    def clear(self) -> None:
        self.fields_by_id.clear()
        self.values_by_ref.clear()
        self.options_by_ref.clear()
        self.used_refs.clear()


class DOMAIAdapter:
    """Build the M3→M4 request and independently resolve M4 references.

    The injected reasoner accepts one request dictionary with ``fields``,
    ``user_values``, and ``context``. Existing Member 4 two-argument reasoners
    do not implement this V1 request shape and must not be passed in directly.
    """

    def __init__(
        self,
        reasoning_function: Callable[[dict[str, Any]], Any],
        *,
        response_model: Optional[type[_ResponseModel]] = None,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
        draft_revision: int = 0,
        dom_revision: int = 0,
        task_type: str = "form_mapping",
        language: Optional[str] = None,
    ) -> None:
        if not callable(reasoning_function):
            raise TypeError("reasoning_function must be callable")
        self._reasoning_function = reasoning_function
        self._response_model = response_model
        self._session_id = session_id or secrets.token_urlsafe(24)
        self._request_id = request_id or secrets.token_urlsafe(24)
        self._draft_revision = draft_revision
        self._dom_revision = dom_revision
        safe_task_type = task_type.casefold() if isinstance(task_type, str) else ""
        self._task_type = safe_task_type if safe_task_type in _SAFE_TASK_TYPES else "form_mapping"
        safe_language = language.casefold() if isinstance(language, str) else None
        self._language = safe_language if safe_language in _SAFE_LANGUAGES else None
        self._references: Optional[_PrivateReferenceStore] = None

    @staticmethod
    def _is_event_loop_active() -> bool:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        if not loop.is_running():
            return False
        try:
            task = asyncio.current_task(loop)
        except Exception:
            task = None
        if task is not None:
            coro = task.get_coro()
            filename = getattr(getattr(coro, "cr_code", None), "co_filename", "")
            name = getattr(coro, "__qualname__", "")
            if "PipeTransport" in name or "PlaywrightContextManager" in name:
                return False
            if "playwright" in filename and ("sync_api" in filename or "_impl" in filename):
                return False
            return True
        return False

    def adapt(
        self,
        dom_fields: Sequence[Mapping[str, Any]],
        user_information: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Map references and return a private M3 values map plus safe response."""
        try:
            original_fields = self._copy_dom_fields(dom_fields)
        except (TypeError, ValueError, copy.Error):
            return self._failure("invalid_dom_metadata")
        if self._is_event_loop_active():
            return self._failure("sync_call_inside_event_loop", fields=original_fields)
        if not isinstance(user_information, Mapping) or any(
            not isinstance(key, str) for key in user_information
        ):
            return self._failure("invalid_user_information", fields=original_fields)
        if (
            not isinstance(self._draft_revision, int)
            or isinstance(self._draft_revision, bool)
            or self._draft_revision < 0
            or not isinstance(self._dom_revision, int)
            or isinstance(self._dom_revision, bool)
            or self._dom_revision < 0
        ):
            return self._failure("invalid_mapping_scope", fields=original_fields)

        references, request, conflicts = self._build_request(original_fields, user_information)
        self._references = references
        try:
            request = self._to_contract_v1_request(request)
        except (TypeError, ValueError, KeyError):
            return self._failure("invalid_mapping_request", fields=original_fields)
        if conflicts:
            return {
                "status": "blocked",
                "fields": original_fields,
                "request": request,
                "values": {},
                "response": None,
                "ready_for_review": False,
                "issues": conflicts,
            }

        try:
            raw = self._reasoning_function(request)
            if inspect.isawaitable(raw):
                close = getattr(raw, "close", None)
                if callable(close):
                    close()
                return self._failure("async_reasoner_not_supported", fields=original_fields)
            contract_response = self._normalize_contract_v1_response(raw)
            normalized = self._validate_response(contract_response)
        except Exception:
            return self._failure("invalid_ai_response", fields=original_fields, request=request)
        if normalized is None:
            return self._failure("invalid_ai_response", fields=original_fields, request=request)

        transformed, values, issues = self._resolve_mappings(normalized, references)
        transformed["all_mappings"] = [
            item for category in _CATEGORIES for item in transformed[category]
        ]
        unresolved = any(transformed[category] for category in (
            "missing_fields", "ambiguous_mappings", "manual_handling"
        ))
        ready = bool(normalized.get("ready_for_review", False)) and not unresolved and not issues
        transformed["ready_for_review"] = ready
        transformed["status"] = "partial" if unresolved or issues else normalized.get("status", "success")
        final = self._validate_response(transformed)
        if final is None:
            return self._failure("invalid_transformed_response", fields=original_fields, request=request)
        final["ready_for_review"] = ready
        return {
            "status": "partial" if unresolved or issues else "ok",
            "fields": original_fields,
            "request": request,
            "values": values,
            "response": final,
            # This is informational. Submission remains gated by the existing confirmation token.
            "ready_for_review": ready,
            "issues": issues,
        }

    async def adapt_in_worker_thread(
        self,
        dom_fields: Sequence[Mapping[str, Any]],
        user_information: Mapping[str, Any],
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self.adapt, dom_fields, user_information)

    def invalidate(self) -> None:
        """Forget all references and values after a scope change."""
        if self._references is not None:
            self._references.clear()
        self._references = None

    def is_current(
        self,
        *,
        session_id: str,
        request_id: str,
        draft_revision: int,
        dom_revision: int,
        dom_fields: Sequence[Mapping[str, Any]],
    ) -> bool:
        store = self._references
        if store is None:
            return False
        try:
            fingerprint = _fingerprint(self._copy_dom_fields(dom_fields))
        except (TypeError, ValueError, copy.Error):
            return False
        return store.scope == _Scope(
            session_id=session_id,
            request_id=request_id,
            draft_revision=draft_revision,
            dom_revision=dom_revision,
            dom_fingerprint=fingerprint,
        )

    @staticmethod
    def _copy_dom_fields(dom_fields: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not isinstance(dom_fields, Sequence) or isinstance(dom_fields, (str, bytes)):
            raise TypeError("DOM fields must be a sequence")
        copied: list[dict[str, Any]] = []
        for field_record in dom_fields:
            if not isinstance(field_record, Mapping):
                raise TypeError("Each DOM field must be an object")
            copied.append(copy.deepcopy(dict(field_record)))
        return copied

    def _build_request(
        self,
        fields: list[dict[str, Any]],
        user_information: Mapping[str, Any],
    ) -> tuple[_PrivateReferenceStore, dict[str, Any], list[dict[str, str]]]:
        scope = _Scope(
            session_id=self._session_id,
            request_id=self._request_id,
            draft_revision=self._draft_revision,
            dom_revision=self._dom_revision,
            dom_fingerprint=_fingerprint(fields),
        )
        store = _PrivateReferenceStore(scope=scope)
        conflicts = self._find_alias_conflicts(fields, user_information)
        protected_texts: list[str] = []

        def protect(value: Any) -> None:
            if isinstance(value, str) and value.strip() and value not in protected_texts:
                protected_texts.append(value.strip())

        for original in fields:
            for attribute in ("name", "id", "selector"):
                protect(original.get(attribute))
            raw_options = original.get("options", [])
            if isinstance(raw_options, Sequence) and not isinstance(raw_options, (str, bytes)):
                for option in raw_options:
                    if isinstance(option, Mapping):
                        protect(option.get("value"))
        for private_text in _iter_private_text(user_information):
            protect(private_text)

        field_payload: list[dict[str, Any]] = []
        for index, original in enumerate(fields):
            field_id = _unique_ref("field", store.used_refs, protected_texts)
            field_type = _field_type(original)
            identifier = _field_identifier(original)
            supported = _is_supported_field(original)
            match_index, match_error = (
                _find_field_index(fields, identifier) if identifier is not None else (None, "missing_field")
            )
            unambiguous = (
                identifier is not None
                and match_error is None
                and match_index == index
                and isinstance(original.get("selector"), str)
                and bool(original.get("selector", "").strip())
            )
            label = _safe_field_label(original, index, protected_texts)
            entry = _FieldReference(
                field_id=field_id,
                index=index,
                field=original,
                identifier=identifier,
                label=label,
                field_type=field_type,
                supported=supported,
                unambiguous=unambiguous,
            )
            store.fields_by_id[field_id] = entry
            options_payload: list[dict[str, str]] = []
            if field_type == "select" and supported:
                raw_options = original.get("options", [])
                if isinstance(raw_options, Sequence) and not isinstance(raw_options, (str, bytes)):
                    for option_index, option in enumerate(raw_options):
                        if not isinstance(option, Mapping) or option.get("disabled"):
                            continue
                        option_value = option.get("value")
                        if not isinstance(option_value, str) or option_value == "":
                            continue
                        option_ref = _unique_ref("option", store.used_refs, protected_texts)
                        fallback = _neutral_label(option_index, protected_texts)
                        display = _safe_text(option.get("label"), fallback="", limit=100)
                        # Labels are page-controlled free text. Never forward one that
                        # contains an identifier, selector, option value, or draft value.
                        if not display or _contains_protected_text(display, protected_texts):
                            display = fallback
                        store.options_by_ref[option_ref] = _OptionReference(
                            option_ref=option_ref,
                            field_id=field_id,
                            value=option_value,
                            label=display,
                            match_label=str(option.get("label") or ""),
                        )
                        options_payload.append({"option_ref": option_ref, "label": display})

            constraints = self._public_constraints(original, field_type, options_payload)
            safe_metadata = {
                "tag": (
                    str(original.get("tag") or "").strip().casefold()
                    if str(original.get("tag") or "").strip().casefold() in _SAFE_TAGS
                    else "other"
                ),
                "disabled": bool(original.get("disabled")),
                "read_only": bool(original.get("read_only")),
                "multiple": bool(original.get("multiple")),
                "sensitive": _is_sensitive_field(original),
                "supported": supported and unambiguous,
                "consent_control": _is_consent_field(original),
            }
            field_payload.append({
                "field_id": field_id,
                "label": label,
                "field_type": field_type,
                "required": bool(original.get("required", False)),
                "safe_metadata": safe_metadata,
                "validation_constraints": constraints,
                "options": options_payload,
            })

        value_payload: list[dict[str, str]] = []
        normalized_groups: dict[str, list[tuple[str, Any, str]]] = {}
        for key, value in user_information.items():
            if (
                _is_sensitive_identifier(key)
                or _is_consent_key(key)
                or value is None
                or contains_restricted_secret(value)
            ):
                continue
            kind = _data_type(value, key)
            source_label = _safe_source_label(key, protected_texts)
            if kind is None or not source_label:
                continue
            normalized_groups.setdefault(_compact_key(key), []).append((key, value, kind))

        for normalized_key, items in normalized_groups.items():
            if len(items) > 1 and not all(_values_equal(items[0][1], item[1]) for item in items[1:]):
                continue
            key, actual_value, kind = items[0]
            value_ref = _unique_ref("value", store.used_refs, protected_texts)
            store.values_by_ref[value_ref] = _ValueReference(
                value_ref=value_ref,
                source_key=key,
                value=copy.deepcopy(actual_value),
                data_type=kind,
            )
            source_label = _safe_source_label(key, protected_texts)
            value_payload.append({
                "value_ref": value_ref,
                "source_label": source_label,
                "data_type": kind,
            })

        # Drop validation metadata if it collides with any protected text.
        # Original constraints and labels remain private in the reference store.
        for record in field_payload:
            for key, value in list(record["validation_constraints"].items()):
                if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    if _contains_protected_text(str(value), protected_texts):
                        del record["validation_constraints"][key]
            field_id = record["field_id"]
            store.fields_by_id[field_id] = replace(
                store.fields_by_id[field_id], label=record["label"]
            )

        context: dict[str, str] = {}
        if not _contains_protected_text(self._task_type, protected_texts):
            context["task_type"] = self._task_type
        if self._language is not None and not _contains_protected_text(self._language, protected_texts):
            context["language"] = self._language
        request = {"fields": field_payload, "user_values": value_payload, "context": context}
        # Final defensive scan over all serialized text-bearing request fields.
        # If any protected input unexpectedly survives a transformation, replace
        # free-form labels with neutral descriptions and omit colliding constraints.
        request_values = [text.casefold() for text in _iter_request_text(request)]
        if any(
            term.casefold() in request_value
            for term in protected_texts if len(term) >= 3
            for request_value in request_values
        ):
            for index, record in enumerate(field_payload):
                record["label"] = _neutral_label(index, protected_texts)
                for option_index, option in enumerate(record["options"]):
                    option["label"] = _neutral_label(option_index, protected_texts)
                for key, value in list(record["validation_constraints"].items()):
                    if isinstance(value, str) and _contains_protected_text(value, protected_texts):
                        del record["validation_constraints"][key]
                field_id = record["field_id"]
                store.fields_by_id[field_id] = replace(
                    store.fields_by_id[field_id], label=record["label"]
                )
            for record in value_payload:
                if _contains_protected_text(record["source_label"], protected_texts):
                    record["source_label"] = _neutral_label(
                        len(value_payload) + 1, protected_texts
                    )
            context = {
                key: value for key, value in context.items()
                if not _contains_protected_text(value, protected_texts)
            }
            request = {"fields": field_payload, "user_values": value_payload, "context": context}
            request_values = [text.casefold() for text in _iter_request_text(request)]
            if any(
                term.casefold() in request_value
                for term in protected_texts if len(term) >= 3
                for request_value in request_values
            ):
                raise ValueError("Unable to construct a privacy-safe mapping request")
        return store, request, conflicts

    @staticmethod
    def _public_constraints(
        field_record: Mapping[str, Any],
        field_type: str,
        options: list[dict[str, str]],
    ) -> dict[str, Any]:
        constraints: dict[str, Any] = {
            "required": bool(field_record.get("required", False)),
            "supported_type": field_type in _EXECUTABLE_TYPES and field_type != "select-multiple",
        }
        native = field_record.get("constraints")
        native = native if isinstance(native, Mapping) else {}
        if field_type in {"text", "textarea"}:
            for key in ("min_length", "max_length"):
                value = _nonnegative_int(native.get(key))
                if value is not None:
                    constraints[key] = value
            constraints["pattern_required"] = bool(native.get("pattern"))
            constraints["pattern_verifiable_by_m3"] = not bool(native.get("pattern"))
        if field_type == "date":
            constraints["format"] = "YYYY-MM-DD"
            for key in ("min", "max"):
                value = native.get(key)
                if isinstance(value, str) and value.strip():
                    try:
                        parsed = date.fromisoformat(value.strip())
                    except ValueError:
                        continue
                    if parsed.isoformat() == value.strip():
                        constraints[key] = parsed.isoformat()
            step = native.get("step")
            if isinstance(step, str) and step.strip().casefold() == "any":
                constraints["step"] = "any"
            elif isinstance(step, str):
                try:
                    numeric_step = float(step)
                except ValueError:
                    numeric_step = 0
                if numeric_step > 0 and numeric_step.is_integer():
                    constraints["step"] = str(int(numeric_step))
        if field_type == "select":
            constraints["allowed_option_refs"] = [option["option_ref"] for option in options]
            constraints["option_match"] = "exact_value_or_display_label"
        if field_type == "checkbox":
            constraints["requires_explicit_consent"] = _is_consent_field(field_record)
        return constraints

    @staticmethod
    def _find_alias_conflicts(
        fields: Sequence[Mapping[str, Any]], user_information: Mapping[str, Any]
    ) -> list[dict[str, str]]:
        for value in user_information.values():
            if contains_restricted_secret(value):
                return [{
                    "code": "restricted_user_information",
                    "message": "Restricted credential-like information cannot be used for mapping.",
                }]
        grouped: dict[str, list[Any]] = {}
        original_keys: dict[str, str] = {}
        for key, value in user_information.items():
            if _is_sensitive_identifier(key) or _is_consent_key(key):
                continue
            normalized = _compact_key(key)
            grouped.setdefault(normalized, []).append(value)
            original_keys.setdefault(normalized, key)

        conflicts: list[dict[str, str]] = []
        for original in fields:
            if _is_sensitive_field(original) or not _is_supported_field(original):
                continue
            group = None
            for attribute in ("name", "id", "label"):
                normalized = _compact_key(original.get(attribute) or "")
                if normalized in _ALIAS_TO_GROUP:
                    group = _ALIAS_TO_GROUP[normalized]
                    break
            if group is None:
                continue
            values = [value for alias in _ALIAS_GROUPS[group] for value in grouped.get(_compact_key(alias), [])]
            if len(values) > 1 and not all(_values_equal(values[0], item) for item in values[1:]):
                conflicts.append({
                    "code": "conflicting_user_information",
                    "message": "Conflicting information was supplied through aliases for a form field.",
                })
                break
        return conflicts

    @staticmethod
    def _to_contract_v1_request(request: Mapping[str, Any]) -> dict[str, Any]:
        """Whitelist-project M3 metadata into M4's Contract V1 request shape.

        The safety values stay explicit: support and sensitivity are carried in
        ``metadata``; consent is carried in both ``metadata`` and the
        validation flag ``requires_explicit_consent``. M3 still makes every
        execution decision independently after reasoning.
        """
        fields = request.get("fields")
        user_values = request.get("user_values")
        context = request.get("context")
        if not isinstance(fields, list) or not isinstance(user_values, list):
            raise ValueError("invalid request collections")
        if not isinstance(context, Mapping):
            raise ValueError("invalid request context")

        translated_fields: list[dict[str, Any]] = []
        for source in fields:
            if not isinstance(source, Mapping):
                raise ValueError("invalid field descriptor")
            safe_metadata = source.get("safe_metadata")
            constraints = source.get("validation_constraints")
            options = source.get("options")
            field_id = source.get("field_id")
            label = source.get("label")
            field_type = source.get("field_type")
            required = source.get("required")
            if (
                not isinstance(safe_metadata, Mapping)
                or not isinstance(constraints, Mapping)
                or not isinstance(options, list)
                or not isinstance(field_id, str)
                or not isinstance(label, str)
                or not isinstance(field_type, str)
                or not isinstance(required, bool)
            ):
                raise ValueError("invalid field descriptor")

            translated_options: list[dict[str, str]] = []
            for option in options:
                if not isinstance(option, Mapping):
                    raise ValueError("invalid option descriptor")
                option_ref = option.get("option_ref")
                option_label = option.get("label")
                if not isinstance(option_ref, str) or not isinstance(option_label, str):
                    raise ValueError("invalid option reference")
                translated_options.append({
                    "option_ref": option_ref,
                    "label": option_label,
                })

            translated_fields.append({
                "field_id": field_id,
                "label": label,
                "field_type": field_type,
                "required": required,
                "metadata": {
                    key: copy.deepcopy(safe_metadata[key])
                    for key in _CONTRACT_V1_METADATA_KEYS
                    if key in safe_metadata
                },
                "validation": {
                    key: copy.deepcopy(constraints[key])
                    for key in _CONTRACT_V1_VALIDATION_KEYS
                    if key in constraints
                },
                "options": translated_options,
            })

        translated_values: list[dict[str, str]] = []
        for source in user_values:
            if not isinstance(source, Mapping):
                raise ValueError("invalid user value descriptor")
            value_ref = source.get("value_ref")
            source_label = source.get("source_label")
            data_type = source.get("data_type")
            if not all(isinstance(value, str) for value in (value_ref, source_label, data_type)):
                raise ValueError("invalid user value descriptor")
            translated_values.append({
                "value_ref": value_ref,
                "source_label": source_label,
                "data_type": data_type,
            })

        return {
            "fields": translated_fields,
            "user_values": translated_values,
            "context": {
                key: value
                for key, value in context.items()
                if key in {"task_type", "language"} and isinstance(value, str)
            },
        }

    @staticmethod
    def _mapping_collection_signature(items: Sequence[Any]) -> list[tuple[Any, ...]]:
        """Compare aggregate/category mappings without inspecting AI values."""
        signature: list[tuple[Any, ...]] = []
        for item in items:
            if not isinstance(item, Mapping):
                return [("invalid",)]
            signature.append(tuple(
                item.get(key)
                for key in (
                    "target_field", "field_id", "status", "field_type",
                    "value_ref", "option_ref",
                )
            ))
        return signature

    @staticmethod
    def _normalize_contract_v1_response(raw_response: Any) -> Optional[dict[str, Any]]:
        """Translate M4 statuses before M3's schema and ownership checks.

        Unknown statuses and inconsistent ``all_mappings`` are rejected. The
        categories and opaque references are retained; actual AI-supplied
        values are stripped later by ``_validate_response``.
        """
        if not isinstance(raw_response, Mapping):
            return None
        normalized = copy.deepcopy(dict(raw_response))

        def normalize_items(items: Any) -> Optional[list[Any]]:
            if not isinstance(items, list):
                return None
            result: list[Any] = []
            for entry in items:
                if not isinstance(entry, Mapping):
                    result.append(copy.deepcopy(entry))
                    continue
                item = copy.deepcopy(dict(entry))
                if "status" in item:
                    status = getattr(item["status"], "value", item["status"])
                    if not isinstance(status, str):
                        return None
                    translated = _CONTRACT_V1_STATUS_TRANSLATION.get(status)
                    if translated is None:
                        return None
                    item["status"] = translated
                result.append(item)
            return result

        categories: dict[str, list[Any]] = {}
        for category in _CATEGORIES:
            alias = _CATEGORY_ALIASES.get(category)
            source_key = category if category in normalized else alias
            source_items = normalized.get(source_key, []) if source_key else []
            translated = normalize_items(source_items)
            if translated is None:
                return None
            normalized[category] = translated
            categories[category] = translated

        flattened = [item for category in _CATEGORIES for item in categories[category]]
        if "all_mappings" in raw_response:
            aggregate = normalize_items(raw_response["all_mappings"])
            if aggregate is None:
                return None
            if Counter(DOMAIAdapter._mapping_collection_signature(aggregate)) != Counter(
                DOMAIAdapter._mapping_collection_signature(flattened)
            ):
                return None
        normalized["all_mappings"] = copy.deepcopy(flattened)
        return normalized

    def _validate_response(self, raw_response: Any) -> Optional[dict[str, Any]]:
        if not isinstance(raw_response, Mapping):
            return None
        response_model = self._resolve_response_model()
        schema_input = {key: copy.deepcopy(raw_response[key]) for key in (
            "status", "ready_for_review", "confidence", "is_mock", "processing_time_seconds", "error_message"
        ) if key in raw_response}
        raw_categories: dict[str, list[Any]] = {}
        for category in _CATEGORIES:
            source_key = category if category in raw_response else _CATEGORY_ALIASES.get(category)
            items = raw_response.get(source_key, []) if source_key else []
            if not isinstance(items, list):
                return None
            raw_categories[category] = items
            safe_items: list[dict[str, Any]] = []
            for item in items:
                if not isinstance(item, Mapping):
                    return None
                safe_item = {
                    key: copy.deepcopy(item[key])
                    for key in ("target_field", "field_id", "status", "field_type")
                    if key in item
                }
                # Preserve only the fact that the model supplied a value. The
                # value itself never enters schema validation or M3 output.
                if item.get("value") is not None:
                    safe_item["_untrusted_value_supplied"] = True
                # AI-supplied values, selectors, labels, prompts and explanations are
                # never carried into M3's response or trusted for execution.
                safe_item.update({
                    "value": None,
                    "selector": None,
                    "label": None,
                    "confidence": None,
                    "reasoning": None,
                    "clarification_prompt": None,
                    "candidate_values": None,
                })
                safe_items.append(safe_item)
            schema_input[category] = safe_items
        schema_input["all_mappings"] = [item for key in _CATEGORIES for item in schema_input[key]]
        try:
            validated = response_model.model_validate(schema_input)
            dump = self._dump_model(validated)
        except Exception:
            return None
        if not isinstance(dump, dict):
            return None

        result = copy.deepcopy(dump)
        for category in _CATEGORIES:
            canonical = result.get(category, [])
            if not isinstance(canonical, list) or len(canonical) != len(raw_categories[category]):
                return None
            merged: list[dict[str, Any]] = []
            for model_item, raw_item in zip(canonical, raw_categories[category]):
                if not isinstance(model_item, Mapping) or not isinstance(raw_item, Mapping):
                    return None
                item = copy.deepcopy(dict(model_item))
                for extension in ("value_ref", "option_ref"):
                    if extension in raw_item:
                        item[extension] = copy.deepcopy(raw_item[extension])
                if raw_item.get("value") is not None:
                    item["_untrusted_value_supplied"] = True
                # Never preserve the reasoner's value or browser-specific details.
                item["value"] = None
                item["selector"] = None
                item["label"] = None
                item["confidence"] = None
                item["reasoning"] = None
                item["clarification_prompt"] = None
                item["candidate_values"] = None
                merged.append(item)
            result[category] = merged
        result["all_mappings"] = [item for key in _CATEGORIES for item in result[key]]
        return result

    def _resolve_mappings(
        self,
        response: dict[str, Any],
        references: _PrivateReferenceStore,
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, str]]]:
        source_categories = {key: response.get(key, []) for key in _CATEGORIES}
        field_ref_counts: Counter[str] = Counter()
        value_ref_counts: Counter[str] = Counter()
        option_ref_counts: Counter[str] = Counter()
        for category in _CATEGORIES:
            for mapping in source_categories[category]:
                if not isinstance(mapping, Mapping):
                    continue
                target = mapping.get("target_field")
                if isinstance(target, str):
                    field_ref_counts[target] += 1
                value_ref = mapping.get("value_ref")
                if isinstance(value_ref, str):
                    value_ref_counts[value_ref] += 1
                option_ref = mapping.get("option_ref")
                if isinstance(option_ref, str):
                    option_ref_counts[option_ref] += 1

        output: dict[str, Any] = {key: [] for key in _CATEGORIES}
        values: dict[str, Any] = {}
        issues: list[dict[str, str]] = []
        seen_value_refs: set[str] = set()

        for category in _CATEGORIES:
            expected_status = _STATUS_BY_CATEGORY[category]
            for mapping in source_categories[category]:
                code = self._mapping_error(
                    mapping,
                    expected_status,
                    references,
                    field_ref_counts,
                    value_ref_counts,
                    option_ref_counts,
                    seen_value_refs,
                )
                if code is not None:
                    converted = self._manual_mapping(mapping, references, code)
                    output["manual_handling"].append(converted)
                    issues.append({"code": code, "message": self._issue_message(code)})
                    continue

                assert isinstance(mapping, Mapping)
                field_id = str(mapping["target_field"])
                field_ref = references.fields_by_id[field_id]
                status = expected_status
                value_ref = mapping.get("value_ref")
                option_ref = mapping.get("option_ref")
                resolved_value = None

                if status == "suggested":
                    value_entry = references.values_by_ref[str(value_ref)]
                    resolved_value, option_ref, value_error = self._resolve_actual_value(
                        field_ref, value_entry, option_ref, references
                    )
                    if value_error:
                        output["manual_handling"].append(
                            self._manual_mapping(mapping, references, value_error)
                        )
                        issues.append({"code": value_error, "message": self._issue_message(value_error)})
                        continue
                    assert field_ref.identifier is not None
                    values[field_ref.identifier] = resolved_value
                    seen_value_refs.add(str(value_ref))

                item = self._safe_mapping(
                    mapping,
                    field_ref,
                    status=status,
                    value_ref=value_ref if isinstance(value_ref, str) else None,
                    option_ref=option_ref if isinstance(option_ref, str) else None,
                )
                output[category].append(item)

        represented_fields = {
            item.get("target_field")
            for category in _CATEGORIES
            for item in output[category]
            if isinstance(item.get("target_field"), str)
        }
        for field_id, field_ref in references.fields_by_id.items():
            if not field_ref.field.get("required") or field_id in represented_fields:
                continue
            if not field_ref.supported:
                code = "unsupported_control"
                category = "manual_handling"
            elif not field_ref.unambiguous or not field_ref.identifier:
                code = "ambiguous_dom_target"
                category = "manual_handling"
            else:
                code = "required_field_unmapped"
                category = "missing_fields"
            output[category].append(self._safe_mapping(
                {}, field_ref, status=_STATUS_BY_CATEGORY[category],
                value_ref=None, option_ref=None,
            ))
            issues.append({"code": code, "message": self._issue_message(code)})

        output["status"] = response.get("status", "success")
        output["ready_for_review"] = bool(response.get("ready_for_review", False))
        output["confidence"] = None
        output["is_mock"] = bool(response.get("is_mock", False))
        output["processing_time_seconds"] = response.get("processing_time_seconds")
        output["error_message"] = None
        output["all_mappings"] = [item for key in _CATEGORIES for item in output[key]]
        return output, values, issues

    def _mapping_error(
        self,
        mapping: Any,
        expected_status: str,
        references: _PrivateReferenceStore,
        field_counts: Counter[str],
        value_counts: Counter[str],
        option_counts: Counter[str],
        used_values: set[str],
    ) -> Optional[str]:
        if not isinstance(mapping, Mapping):
            return "invalid_mapping"
        target = mapping.get("target_field")
        if not isinstance(target, str) or target not in references.fields_by_id:
            return "unknown_field_reference"
        if mapping.get("field_id") not in (None, target):
            return "mismatched_field_reference"
        if field_counts[target] != 1:
            return "duplicate_mapping"
        status = mapping.get("status")
        status = getattr(status, "value", status)
        if status != expected_status:
            return "mapping_status_mismatch"
        if mapping.get("value") is not None or mapping.get("_untrusted_value_supplied"):
            return "untrusted_ai_value"

        value_ref = mapping.get("value_ref")
        if expected_status == "suggested":
            if not isinstance(value_ref, str) or value_ref not in references.values_by_ref:
                return "unknown_value_reference"
            if value_counts[value_ref] != 1 or value_ref in used_values:
                return "duplicate_value_reference"
        elif value_ref is not None and (
            not isinstance(value_ref, str) or value_ref not in references.values_by_ref
        ):
            return "unknown_value_reference"

        option_ref = mapping.get("option_ref")
        if option_ref is not None:
            if not isinstance(option_ref, str) or option_ref not in references.options_by_ref:
                return "unknown_option_reference"
            if option_counts[option_ref] != 1:
                return "duplicate_option_reference"
            if references.options_by_ref[option_ref].field_id != target:
                return "cross_field_option_reference"

        field_ref = references.fields_by_id[target]
        if expected_status == "suggested":
            if not field_ref.supported:
                return "unsupported_control"
            if not field_ref.unambiguous:
                return "ambiguous_dom_target"
            if not field_ref.identifier:
                return "missing_dom_identifier"
        return None

    def _resolve_actual_value(
        self,
        field_ref: _FieldReference,
        value_ref: _ValueReference,
        option_ref: Any,
        references: _PrivateReferenceStore,
    ) -> tuple[Any, Optional[str], Optional[str]]:
        field_record = field_ref.field
        field_type = field_ref.field_type
        if value_ref.data_type != self._expected_data_type(field_type, value_ref):
            return None, None, "value_type_mismatch"
        if not self._source_matches_field(value_ref.source_key, field_record):
            return None, None, "cross_field_value_reference"
        if field_type == "checkbox":
            if not isinstance(value_ref.value, bool):
                return None, None, "invalid_checkbox_value"
            if _is_consent_field(field_record):
                if _compact_key(value_ref.source_key) not in {_compact_key(k) for k in _CONSENT_KEYS}:
                    return None, None, "unverified_consent_source"
                if value_ref.value is not True:
                    return None, None, "consent_not_granted"
            return value_ref.value, None, None
        if field_type == "date":
            if isinstance(value_ref.value, datetime):
                return None, None, "invalid_date_value"
            if isinstance(value_ref.value, date):
                actual_date = value_ref.value
                actual_text = actual_date.isoformat()
            elif isinstance(value_ref.value, str):
                try:
                    actual_date = date.fromisoformat(value_ref.value)
                except ValueError:
                    return None, None, "invalid_date_value"
                if actual_date.isoformat() != value_ref.value:
                    return None, None, "invalid_date_value"
                actual_text = value_ref.value
            else:
                return None, None, "invalid_date_value"
            constraint_error = self._validate_date_constraints(field_record, actual_date)
            if constraint_error:
                return None, None, constraint_error
            return actual_text, None, None
        if field_type in {"text", "textarea"}:
            if isinstance(value_ref.value, bool) or not isinstance(value_ref.value, (str, int, float)):
                return None, None, "invalid_text_value"
            actual_text = str(value_ref.value)
            constraint_error = self._validate_text_constraints(field_record, actual_text)
            if constraint_error:
                return None, None, constraint_error
            return value_ref.value, None, None
        if field_type == "select":
            if not isinstance(value_ref.value, (str, int, float)) or isinstance(value_ref.value, bool):
                return None, None, "invalid_select_value"
            selected = self._resolve_select_option(field_ref, value_ref, option_ref, references)
            if isinstance(selected, str):
                return None, None, selected
            option = selected
            if field_record.get("required") and option.value == "":
                return None, None, "required_select_empty"
            return option.value, option.option_ref, None
        return None, None, "unsupported_control"

    @staticmethod
    def _expected_data_type(field_type: str, value_ref: _ValueReference) -> str:
        if field_type == "date":
            return "date"
        if field_type == "checkbox":
            return "boolean"
        if field_type == "select":
            return "string"
        return value_ref.data_type if value_ref.data_type in {"string", "number"} else "string"

    @staticmethod
    def _source_matches_field(source_key: str, field_record: Mapping[str, Any]) -> bool:
        normalized_source = _compact_key(source_key)
        source_group = _ALIAS_TO_GROUP.get(normalized_source)
        field_keys = [
            _compact_key(field_record.get(attribute) or "")
            for attribute in ("name", "id", "label")
        ]
        field_groups = {_ALIAS_TO_GROUP[key] for key in field_keys if key in _ALIAS_TO_GROUP}
        if source_group is not None:
            return source_group in field_groups
        return normalized_source in {key for key in field_keys if key}

    def _resolve_select_option(
        self,
        field_ref: _FieldReference,
        value_ref: _ValueReference,
        option_ref: Any,
        references: _PrivateReferenceStore,
    ) -> _OptionReference | str:
        actual_text = str(value_ref.value).strip().casefold()
        options = [
            option for option in references.options_by_ref.values()
            if option.field_id == field_ref.field_id
        ]
        selected_ref: Optional[_OptionReference] = None
        if option_ref is not None:
            selected_ref = references.options_by_ref.get(option_ref)
            if selected_ref is None:
                return "unknown_option_reference"
            if selected_ref.field_id != field_ref.field_id:
                return "cross_field_option_reference"
            if not self._option_matches_value(selected_ref, actual_text):
                return "option_value_mismatch"

        matches = [option for option in options if self._option_matches_value(option, actual_text)]
        if not matches:
            return "no_matching_option"
        if len(matches) != 1:
            return "ambiguous_option"
        matched = matches[0]
        if selected_ref is not None and selected_ref.option_ref != matched.option_ref:
            return "option_value_mismatch"
        return matched

    @staticmethod
    def _option_matches_value(option: _OptionReference, normalized_value: str) -> bool:
        return normalized_value in {
            option.value.strip().casefold(),
            option.match_label.strip().casefold(),
            option.label.strip().casefold(),
        }

    @staticmethod
    def _redact_private_text(text: str, values: Sequence[str]) -> str:
        cleaned = text
        for value in values:
            needle = value.strip()
            if len(needle) >= 3:
                cleaned = re.sub(re.escape(needle), "[redacted]", cleaned, flags=re.IGNORECASE)
            elif needle:
                if cleaned.casefold() == needle.casefold():
                    cleaned = "[redacted]"
                elif needle.isalnum():
                    token = re.compile(rf"(?<!\w){re.escape(needle)}(?!\w)", re.IGNORECASE)
                    cleaned = token.sub("[redacted]", cleaned)
        return cleaned

    @staticmethod
    def _validate_text_constraints(field_record: Mapping[str, Any], value: str) -> Optional[str]:
        if field_record.get("required") and not value.strip():
            return "required_value_empty"
        native = field_record.get("constraints")
        if not isinstance(native, Mapping):
            return None
        min_length = _nonnegative_int(native.get("min_length"))
        max_length = _nonnegative_int(native.get("max_length"))
        if min_length is not None and len(value) < min_length:
            return "below_min_length"
        if max_length is not None and len(value) > max_length:
            return "above_max_length"
        # HTML patterns are executable site-controlled regular expressions. M3
        # does not run arbitrary patterns in Python; such a field stays manual.
        if native.get("pattern"):
            return "pattern_not_safely_verifiable"
        return None

    @staticmethod
    def _validate_date_constraints(field_record: Mapping[str, Any], value: date) -> Optional[str]:
        native = field_record.get("constraints")
        if not isinstance(native, Mapping):
            return None
        try:
            minimum = date.fromisoformat(native["min"]) if native.get("min") else None
            maximum = date.fromisoformat(native["max"]) if native.get("max") else None
        except (TypeError, ValueError):
            return "invalid_dom_date_constraint"
        if minimum and value < minimum:
            return "below_date_minimum"
        if maximum and value > maximum:
            return "above_date_maximum"
        step = native.get("step")
        if isinstance(step, str) and step.strip().casefold() != "any":
            try:
                days = float(step)
                base = minimum or date(1970, 1, 1)
                if days <= 0 or (value - base).days % days != 0:
                    return "date_step_mismatch"
            except (TypeError, ValueError, OverflowError):
                return "invalid_dom_date_constraint"
        return None

    def _safe_mapping(
        self,
        mapping: Mapping[str, Any],
        field_ref: _FieldReference,
        *,
        status: str,
        value_ref: Optional[str],
        option_ref: Optional[str],
    ) -> dict[str, Any]:
        item = {
            "target_field": field_ref.field_id,
            "field_id": field_ref.field_id,
            "value": None,
            "status": status,
            "field_type": field_ref.field_type,
            "selector": None,
            "label": field_ref.label,
            "confidence": None,
            "reasoning": None,
            "clarification_prompt": None,
            "candidate_values": None,
            "value_ref": value_ref,
            "option_ref": option_ref,
        }
        return item

    def _manual_mapping(
        self,
        mapping: Any,
        references: _PrivateReferenceStore,
        reason: str,
    ) -> dict[str, Any]:
        target = mapping.get("target_field") if isinstance(mapping, Mapping) else None
        field_ref = references.fields_by_id.get(target) if isinstance(target, str) else None
        if field_ref is None:
            return {
                "target_field": None,
                "field_id": None,
                "value": None,
                "status": "manual_handling",
                "field_type": "text",
                "selector": None,
                "label": None,
                "confidence": None,
                "reasoning": reason,
                "clarification_prompt": None,
                "candidate_values": None,
            }
        return self._safe_mapping(
            mapping,
            field_ref,
            status="manual_handling",
            value_ref=None,
            option_ref=None,
        ) | {"reasoning": reason}

    @staticmethod
    def _issue_message(code: str) -> str:
        safe_messages = {
            "invalid_mapping": "A mapping was malformed.",
            "unknown_field_reference": "The mapping referenced a field outside this request.",
            "mismatched_field_reference": "The mapping's field references did not agree.",
            "duplicate_mapping": "A field was mapped more than once.",
            "mapping_status_mismatch": "The mapping status did not match its response category.",
            "untrusted_ai_value": "Mappings must reference values instead of supplying values.",
            "unknown_value_reference": "The mapping referenced a value outside this request.",
            "duplicate_value_reference": "A value reference was reused.",
            "unknown_option_reference": "The mapping referenced an option outside this request.",
            "duplicate_option_reference": "An option reference was reused.",
            "cross_field_option_reference": "The option belongs to a different field.",
            "required_field_unmapped": "A required field was not accounted for by the mapping response.",
            "option_value_mismatch": "The option does not match the referenced user value.",
            "unsupported_control": "This control cannot be filled automatically.",
            "ambiguous_dom_target": "The DOM field cannot be matched uniquely.",
            "missing_dom_identifier": "The DOM field has no usable identifier or selector.",
            "value_type_mismatch": "The value reference has the wrong data type for this field.",
            "cross_field_value_reference": "The value reference belongs to a different field.",
            "invalid_checkbox_value": "Checkbox values must be true or false.",
            "unverified_consent_source": "Consent was not supplied through a recognized consent field.",
            "consent_not_granted": "Explicit consent was not recorded as true.",
            "invalid_date_value": "The actual date value is not a valid ISO date.",
            "below_date_minimum": "The actual date is below the form minimum.",
            "above_date_maximum": "The actual date is above the form maximum.",
            "date_step_mismatch": "The actual date does not satisfy the form step constraint.",
            "invalid_dom_date_constraint": "A date constraint could not be validated safely.",
            "invalid_text_value": "The actual text value has an unsupported type.",
            "invalid_select_value": "The actual dropdown value has an unsupported type.",
            "no_matching_option": "No enabled dropdown option matches the actual value.",
            "ambiguous_option": "More than one enabled dropdown option matches the actual value.",
            "required_select_empty": "A required dropdown cannot be set to its empty option.",
            "required_value_empty": "A required text value cannot be empty.",
            "below_min_length": "The actual text is below the form minimum length.",
            "above_max_length": "The actual text exceeds the form maximum length.",
            "pattern_not_safely_verifiable": "The form pattern cannot be verified safely by M3.",
        }
        return safe_messages.get(code, "The mapping was rejected by M3 validation.")

    def _resolve_response_model(self) -> type[_ResponseModel]:
        if self._response_model is not None:
            return self._response_model
        repository_root = str(Path(__file__).resolve().parents[2])
        if repository_root not in sys.path:
            sys.path.insert(0, repository_root)
        from backend.ai.common.schemas import FormMappingResponse
        return FormMappingResponse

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

    @staticmethod
    def _failure(
        code: str,
        *,
        fields: Optional[list[dict[str, Any]]] = None,
        request: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        return {
            "status": "error",
            "fields": fields or [],
            "request": request,
            "values": {},
            "response": None,
            "ready_for_review": False,
            "issues": [{"code": code, "message": "AI mapping could not be validated safely."}],
        }
