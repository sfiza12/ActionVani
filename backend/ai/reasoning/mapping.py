"""
ActionVani – Stage B: Deterministic Field Mapping Engine.

Consumes Stage A ResolvedFieldIdentity results and user_information
to produce structured, explainable FormFieldMapping decisions.

This module is a modular deterministic component designed for later
integration with the LLM-based reasoning pipeline via:
    process_form_fields(fields: list, user_information: dict) -> dict

Core Responsibilities:
    1. Semantic identity matching via controlled alias map.
    2. User-information key normalization (case, punctuation, whitespace).
    3. Per-field-type value validation (text, date, select, checkbox, textarea).
    4. Sensitive information protection (Aadhaar, PAN, bank, IFSC).
    5. Never-auto-map interception (password, OTP, CAPTCHA, auth credentials).
    6. Consent checkbox gating (requires explicit session confirmation).
    7. Deterministic evidence-based confidence scoring.
    8. Explainable reasoning for every mapping decision.

Safety Guarantees:
    - Never invents personal information or field identifiers.
    - Never logs actual sensitive values in reasoning strings.
    - Never auto-maps passwords, OTPs, CAPTCHAs, or auth credentials.
    - Preserves authentic Stage A identifiers without fabrication.
    - Keeps MISSING, AMBIGUOUS, MANUAL_HANDLING strictly separate.
"""

from enum import Enum
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from backend.ai.common.schemas import (
    AIResponseStatus,
    ContractV1Field,
    ContractV1MappingRequest,
    ContractV1Option,
    FieldMappingStatus,
    FormFieldCandidate,
    FormFieldMapping,
    FormMappingResponse,
    SelectOption,
    UNSUPPORTED_FORM_FILLER_TYPES,
    UserValueDescriptor,
)
from backend.ai.reasoning.identity import (
    ResolvedFieldIdentity,
    SemanticIdentity,
    classify_attribute_semantic_identity,
    resolve_field_identities,
)


# ==============================================================================
# Match Method Classification
# ==============================================================================

class MatchMethod(str, Enum):
    """How a user-information value was matched to a form field."""

    EXACT_SEMANTIC = "exact_semantic"
    APPROVED_ALIAS = "approved_alias"
    DIRECT_KEY = "direct_key"
    NONE = "none"


# ==============================================================================
# Deterministic Evidence Confidence Scores
# ==============================================================================
# These scores reflect the quality of the matching method.
# They are NOT calibrated probabilities — they are deterministic evidence
# indicators tied to the specificity of the match.

CONFIDENCE_EXACT_SEMANTIC: float = 0.95
CONFIDENCE_APPROVED_ALIAS: float = 0.85
CONFIDENCE_DIRECT_KEY: float = 0.70


# ==============================================================================
# Semantic Identity → Approved User-Information Keys
# ==============================================================================
# Controlled mapping from each SemanticIdentity to approved user_information
# keys. Order within each tuple is significant: earlier keys are higher priority.
#
# CRITICAL DISTINCTIONS PRESERVED:
#   - Applicant name ≠ father/mother/guardian name
#   - Personal income ≠ family income
#   - Current address ≠ permanent address
#   - Primary mobile ≠ alternate mobile
#
# A generic key like 'name' maps ONLY to APPLICANT_NAME.

SEMANTIC_IDENTITY_USER_KEYS: Dict[SemanticIdentity, Tuple[str, ...]] = {
    SemanticIdentity.APPLICANT_NAME: (
        "applicant_name", "full_name", "candidate_name", "student_name",
        "citizen_name", "your_name", "name",
    ),
    SemanticIdentity.FATHER_NAME: (
        "father_name", "fathers_name", "father_full_name",
    ),
    SemanticIdentity.MOTHER_NAME: (
        "mother_name", "mothers_name", "mother_full_name",
    ),
    SemanticIdentity.GUARDIAN_NAME: (
        "guardian_name", "guardians_name", "guardian_full_name",
    ),
    SemanticIdentity.PERMANENT_ADDRESS: (
        "permanent_address", "perm_address", "permanent_addr",
    ),
    SemanticIdentity.CURRENT_ADDRESS: (
        "current_address", "present_address", "communication_address",
        "postal_address", "residence_address", "address",
    ),
    SemanticIdentity.PERSONAL_INCOME: (
        "personal_income", "applicant_income", "own_income",
        "individual_income",
    ),
    SemanticIdentity.FAMILY_INCOME: (
        "family_income", "annual_income", "household_income",
        "total_family_income",
    ),
    SemanticIdentity.DATE_OF_BIRTH: (
        "date_of_birth", "dob", "birth_date",
    ),
    SemanticIdentity.APPLICATION_DATE: (
        "application_date", "app_date", "submission_date", "applied_on",
    ),
    SemanticIdentity.PRIMARY_MOBILE: (
        "primary_mobile", "mobile", "phone", "mobile_number",
        "phone_number", "applicant_mobile", "student_mobile",
    ),
    SemanticIdentity.ALTERNATE_MOBILE: (
        "alternate_mobile", "alt_mobile", "alternate_phone",
        "parent_mobile", "guardian_mobile", "emergency_contact",
    ),
    SemanticIdentity.EMAIL_ADDRESS: (
        "email", "email_id", "email_address",
    ),
    SemanticIdentity.AADHAAR_NUMBER: (
        "aadhaar", "aadhaar_number", "aadhar", "uid",
    ),
    SemanticIdentity.BANK_ACCOUNT_NUMBER: (
        "bank_account", "bank_account_number", "account_number",
        "acc_number",
    ),
    SemanticIdentity.IFSC_CODE: (
        "ifsc", "ifsc_code", "branch_code",
    ),
    SemanticIdentity.PAN_NUMBER: (
        "pan", "pan_number", "pan_card",
    ),
    SemanticIdentity.GENDER: (
        "gender", "sex",
    ),
    SemanticIdentity.CASTE_CATEGORY: (
        "caste", "category", "caste_category", "social_status",
    ),
}


# ==============================================================================
# Sensitive Identities
# ==============================================================================

SENSITIVE_IDENTITIES: Set[SemanticIdentity] = frozenset({
    SemanticIdentity.AADHAAR_NUMBER,
    SemanticIdentity.PAN_NUMBER,
    SemanticIdentity.BANK_ACCOUNT_NUMBER,
    SemanticIdentity.IFSC_CODE,
})


# ==============================================================================
# Never-Auto-Map Patterns
# ==============================================================================
# Checked against raw id, name, and label attributes. Any match prevents
# automatic mapping regardless of field type or available user data.

NEVER_AUTO_MAP_PATTERN: re.Pattern = re.compile(
    r"(password|passwd|otp|one[_\s\-]?time[_\s\-]?pass|captcha|"
    r"verification[_\s\-]?code|auth[_\s\-]?token|secret|"
    r"security[_\s\-]?question|pin[_\s\-]?code|mpin)",
    re.IGNORECASE,
)

# Consent/agreement/declaration checkbox patterns.
CONSENT_CHECKBOX_PATTERN: re.Pattern = re.compile(
    r"(agree|consent|declaration|terms|undertaking|"
    r"i[_\s\-]?hereby|accept[_\s\-]?terms|affirm)",
    re.IGNORECASE,
)


# ==============================================================================
# Sentinel for Ambiguous User-Info Collisions
# ==============================================================================

_AMBIGUOUS_COLLISION = object()


# ==============================================================================
# User-Information Key Normalization
# ==============================================================================

def normalize_user_key(key: str) -> str:
    """
    Normalize a user_information key for deterministic matching.

    Transformations applied (in order):
      1. Strip leading/trailing whitespace.
      2. Lowercase.
      3. Remove apostrophes and periods.
      4. Replace hyphens, spaces, and runs of underscores with a single underscore.
      5. Strip leading/trailing underscores.

    Returns empty string if input is empty or whitespace-only.
    """
    if not key:
        return ""
    cleaned = key.strip().lower()
    cleaned = re.sub(r"['.]+", "", cleaned)
    cleaned = re.sub(r"[\s\-_]+", "_", cleaned)
    return cleaned.strip("_")


def build_normalized_user_info(
    user_information: Dict[str, Any],
) -> Dict[str, Tuple[str, Any]]:
    """
    Build a lookup from normalized keys to (original_key, value) pairs.

    If two original keys normalize to the same string with different values,
    the entry is marked with _AMBIGUOUS_COLLISION to prevent silent conflicts.

    Returns:
        Dict mapping normalized_key → (original_key, value).
    """
    grouped: Dict[str, List[Tuple[str, Any]]] = {}
    for orig_key, val in user_information.items():
        nk = normalize_user_key(orig_key)
        if not nk:
            continue
        if nk not in grouped:
            grouped[nk] = []
        grouped[nk].append((orig_key, val))

    result: Dict[str, Tuple[str, Any]] = {}
    for nk, entries in grouped.items():
        if len(entries) == 1:
            result[nk] = entries[0]
        else:
            # Multiple original keys normalize to the same key.
            # If all values are identical, treat as safe.
            distinct_values = {repr(e[1]) for e in entries}
            if len(distinct_values) == 1:
                result[nk] = entries[0]
            else:
                result[nk] = (entries[0][0], _AMBIGUOUS_COLLISION)

    return result


# ==============================================================================
# Value Lookup
# ==============================================================================

def lookup_value_for_identity(
    semantic_identity: SemanticIdentity,
    normalized_info: Dict[str, Tuple[str, Any]],
) -> Tuple[Optional[Any], Optional[str], MatchMethod]:
    """
    Look up a value from normalized user_information for a semantic identity.

    Checks approved keys in priority order. The first approved key is treated
    as EXACT_SEMANTIC; subsequent keys are APPROVED_ALIAS.

    Returns:
        (value, original_key, match_method).
        value is _AMBIGUOUS_COLLISION sentinel when user info is ambiguous.
    """
    approved_keys = SEMANTIC_IDENTITY_USER_KEYS.get(semantic_identity)
    if not approved_keys:
        return None, None, MatchMethod.NONE

    for idx, key in enumerate(approved_keys):
        nk = normalize_user_key(key)
        if nk in normalized_info:
            orig_key, value = normalized_info[nk]
            method = MatchMethod.EXACT_SEMANTIC if idx == 0 else MatchMethod.APPROVED_ALIAS
            return value, orig_key, method

    return None, None, MatchMethod.NONE


def lookup_value_by_field_identifier(
    target_field: Optional[str],
    normalized_info: Dict[str, Tuple[str, Any]],
) -> Tuple[Optional[Any], Optional[str], MatchMethod]:
    """
    Try direct key matching using the field's target_field identifier.

    Used as a last resort for UNKNOWN or COMMENTARY_FREE_TEXT semantic identity.
    """
    if not target_field:
        return None, None, MatchMethod.NONE

    nk = normalize_user_key(target_field)
    if nk in normalized_info:
        orig_key, value = normalized_info[nk]
        return value, orig_key, MatchMethod.DIRECT_KEY

    return None, None, MatchMethod.NONE


# ==============================================================================
# Field Safety Checks
# ==============================================================================

def is_field_never_auto_mappable(resolved: ResolvedFieldIdentity) -> bool:
    """
    Check if the field should never be automatically mapped.

    Matches password, OTP, CAPTCHA, auth-token, and similar patterns
    against raw id, name, and label attributes.
    """
    for attr in (resolved.raw_id, resolved.raw_name, resolved.raw_label):
        if attr and NEVER_AUTO_MAP_PATTERN.search(attr):
            return True
    return False


def is_consent_checkbox(resolved: ResolvedFieldIdentity) -> bool:
    """Check if a checkbox represents a consent/agreement/declaration."""
    for attr in (resolved.raw_label, resolved.raw_name, resolved.raw_id):
        if attr and CONSENT_CHECKBOX_PATTERN.search(attr):
            return True
    return False


# ==============================================================================
# Per-Type Value Validators
# ==============================================================================

def validate_text_value(value: Any) -> Tuple[bool, Optional[str], Any]:
    """
    Validate a value for a text input field.

    Returns (is_valid, reason, cleaned_value).
    """
    if value is None:
        return False, "Value is None", None
    str_val = str(value).strip()
    if not str_val:
        return False, "Value is empty after stripping whitespace", None
    return True, None, str_val


def validate_date_value(value: Any) -> Tuple[bool, Optional[str], Any]:
    """
    Validate and normalize a date value to ISO format (YYYY-MM-DD).

    Accepted unambiguous formats:
      - YYYY-MM-DD (ISO 8601)
      - DD/MM/YYYY or DD-MM-YYYY where DD > 12 (unambiguous day-first)
      - MM/DD/YYYY or MM-DD-YYYY where second component > 12 (unambiguous)

    Ambiguous cases where both components are ≤ 12 are rejected.

    Returns (is_valid, reason, normalized_iso_date).
    """
    if value is None:
        return False, "Date value is None", None

    str_val = str(value).strip()
    if not str_val:
        return False, "Date value is empty", None

    # ISO format: YYYY-MM-DD
    iso_match = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", str_val)
    if iso_match:
        y, m, d = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            return True, None, f"{y:04d}-{m:02d}-{d:02d}"
        return False, "Invalid date components in ISO format", None

    # Slash or hyphen separated: D/M/Y or M/D/Y
    dmy_match = re.match(r"^(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})$", str_val)
    if dmy_match:
        first = int(dmy_match.group(1))
        second = int(dmy_match.group(2))
        year = int(dmy_match.group(3))

        # first > 12 → must be day (DD/MM/YYYY)
        if first > 12:
            if 1 <= second <= 12 and 1 <= first <= 31:
                return True, None, f"{year:04d}-{second:02d}-{first:02d}"
            return False, "Invalid date components", None

        # second > 12 → second must be day (MM/DD/YYYY)
        if second > 12:
            if 1 <= first <= 12 and 1 <= second <= 31:
                return True, None, f"{year:04d}-{first:02d}-{second:02d}"
            return False, "Invalid date components", None

        # Both ≤ 12 → ambiguous (could be DD/MM or MM/DD)
        return (
            False,
            "Ambiguous date format: both components are 12 or less; "
            "cannot determine day vs month without additional context",
            None,
        )

    return False, "Unrecognized date format", None


def validate_select_value(
    value: Any,
    options: Optional[Sequence[Any]],
) -> Tuple[bool, Optional[str], Any]:
    """
    Validate a value against actual select/dropdown options from the DOM.

    Rules:
      - Only accept values matching actual supplied options.
      - Return the option's HTML 'value' attribute (never the label) when a match is found.
      - Match against option value, label, or trimmed/case-insensitive variants.
      - Never select a disabled option; if only disabled options match, fail validation.
      - If multiple distinct enabled options match, mark ambiguous.
      - Never invent dropdown options.

    Returns (is_valid, reason, matched_option_value).
    """
    if options is None or len(options) == 0:
        return (
            False,
            "No options supplied by DOM extractor; cannot validate select value",
            None,
        )

    if value is None:
        return False, "Select value is None", None

    str_val = str(value).strip()
    if not str_val:
        return False, "Select value is empty", None

    val_clean = str_val.lower()

    # Normalize options into SelectOption instances for consistent attribute access
    normalized_options: List[SelectOption] = []
    for opt in options:
        if isinstance(opt, SelectOption):
            normalized_options.append(opt)
        elif isinstance(opt, dict):
            val = str(opt.get("value", "")) if opt.get("value") is not None else ""
            lbl_raw = opt.get("label")
            lbl = str(lbl_raw) if lbl_raw is not None else val
            dis = bool(opt.get("disabled", False))
            normalized_options.append(SelectOption(value=val, label=lbl, disabled=dis))
        elif isinstance(opt, str):
            normalized_options.append(SelectOption(value=opt, label=opt, disabled=False))
        else:
            normalized_options.append(SelectOption(value=str(opt), label=str(opt), disabled=False))

    matching_enabled: List[SelectOption] = []
    matching_disabled: List[SelectOption] = []

    for opt in normalized_options:
        opt_val_clean = opt.value.strip().lower()
        opt_lbl_clean = opt.label.strip().lower()
        if val_clean == opt_val_clean or val_clean == opt_lbl_clean:
            if opt.disabled:
                matching_disabled.append(opt)
            else:
                matching_enabled.append(opt)

    if len(matching_enabled) == 1:
        return True, None, matching_enabled[0].value

    if len(matching_enabled) > 1:
        distinct_matches = {(opt.value, opt.label) for opt in matching_enabled}
        if len(distinct_matches) > 1:
            return (
                False,
                f"Ambiguous select: multiple enabled options match '{str_val}'",
                None,
            )
        return True, None, matching_enabled[0].value

    if len(matching_disabled) > 0:
        return (
            False,
            f"Matched dropdown option for '{str_val}' is disabled in the DOM",
            None,
        )

    return False, f"Value '{str_val}' does not match any supplied option", None


def validate_checkbox_value(
    value: Any,
    resolved: ResolvedFieldIdentity,
    user_information: Dict[str, Any],
) -> Tuple[bool, Optional[str], Any]:
    """
    Validate a value for a checkbox field.

    Consent/agreement/declaration checkboxes require explicit session
    confirmation via a specific consent key in user_information. A generic
    boolean value is NOT accepted as legal consent.

    Non-consent checkboxes accept boolean-like values.
    """
    if is_consent_checkbox(resolved):
        # Require explicit consent keyed to this specific field.
        consent_key = (
            f"consent_{resolved.target_field}" if resolved.target_field else None
        )
        confirmed_key = (
            f"{resolved.target_field}_confirmed" if resolved.target_field else None
        )

        for ck in (consent_key, confirmed_key):
            if ck and ck in user_information:
                cv = user_information[ck]
                if cv is True or str(cv).strip().lower() in ("true", "yes", "1"):
                    return True, None, True

        return (
            False,
            "Consent/agreement checkbox requires explicit session confirmation; "
            "generic values are not accepted as legal consent",
            None,
        )

    # Non-consent checkbox: accept boolean-like values.
    if value is None:
        return False, "Checkbox value is None", None

    if isinstance(value, bool):
        return True, None, value

    str_val = str(value).strip().lower()
    if str_val in ("true", "yes", "1", "on"):
        return True, None, True
    if str_val in ("false", "no", "0", "off"):
        return True, None, False

    return False, "Cannot interpret checkbox value as boolean", None


def validate_textarea_value(
    value: Any,
    semantic_identity: SemanticIdentity,
) -> Tuple[bool, Optional[str], Any]:
    """
    Validate a value for a textarea field.

    Stage A already routes structured textareas (non-commentary) to manual
    handling. Only COMMENTARY_FREE_TEXT or UNKNOWN textareas reach here.

    Sensitive personal information must never be placed into a free-text textarea.
    """
    if semantic_identity in SENSITIVE_IDENTITIES:
        return (
            False,
            "Sensitive information must not be placed into a free-text textarea",
            None,
        )

    if value is None:
        return False, "Textarea value is None", None

    str_val = str(value).strip()
    if not str_val:
        return False, "Textarea value is empty", None

    return True, None, str_val


def validate_value(
    value: Any,
    field_type: str,
    options: Optional[Sequence[Any]],
    semantic_identity: SemanticIdentity,
    resolved: ResolvedFieldIdentity,
    user_information: Dict[str, Any],
) -> Tuple[bool, Optional[str], Any]:
    """Dispatch value validation to the appropriate type-specific validator."""
    ft = field_type.strip().lower() if field_type else "text"

    if ft == "text":
        return validate_text_value(value)
    elif ft == "date":
        return validate_date_value(value)
    elif ft == "select":
        return validate_select_value(value, options)
    elif ft == "checkbox":
        return validate_checkbox_value(value, resolved, user_information)
    elif ft == "textarea":
        return validate_textarea_value(value, semantic_identity)
    else:
        return False, f"Unsupported field type '{ft}'", None


# ==============================================================================
# Prompt Builders
# ==============================================================================

def _build_missing_prompt(resolved: ResolvedFieldIdentity) -> str:
    label = resolved.raw_label or resolved.target_field or "this field"
    return f"Please provide your {label}."


def _build_ambiguous_prompt(resolved: ResolvedFieldIdentity) -> str:
    label = resolved.raw_label or resolved.target_field or "this field"
    return f"Multiple values are possible for {label}. Please clarify."


def _build_manual_prompt(resolved: ResolvedFieldIdentity) -> str:
    label = resolved.raw_label or resolved.target_field or "this field"
    return f"Please manually handle {label} on the form."


# ==============================================================================
# Confidence Aggregation
# ==============================================================================

def _compute_average_confidence(
    mappings: List[FormFieldMapping],
) -> Optional[float]:
    """Compute average confidence across suggested mappings with known confidence."""
    if not mappings:
        return None
    confidences = [m.confidence for m in mappings if m.confidence is not None]
    if not confidences:
        return None
    return round(sum(confidences) / len(confidences), 4)


# ==============================================================================
# Single-Field Mapping Decision
# ==============================================================================

def _process_single_field(
    resolved: ResolvedFieldIdentity,
    normalized_info: Dict[str, Tuple[str, Any]],
    user_information: Dict[str, Any],
) -> FormFieldMapping:
    """
    Process a single resolved field identity into a FormFieldMapping.

    Decision priority (mutually exclusive):
      1. Stage A manual-handling override → MANUAL_HANDLING
      2. Never-auto-map field (password/OTP/CAPTCHA) → MANUAL_HANDLING
      3. Semantic identity or direct-key value lookup
      4. Ambiguous user-info collision → AMBIGUOUS
      5. No value found → MISSING (or MANUAL_HANDLING if no target_field)
      6. Value validation failure → MISSING / AMBIGUOUS / MANUAL_HANDLING
      7. Validation passed → SUGGESTED
    """
    # --- Gate 1: Stage A already flagged for manual handling ---
    if resolved.status_override == FieldMappingStatus.MANUAL_HANDLING:
        return FormFieldMapping(
            target_field=resolved.target_field,
            field_id=resolved.field_id,
            value=None,
            status=FieldMappingStatus.MANUAL_HANDLING,
            field_type=resolved.field_type,
            selector=resolved.selector,
            label=resolved.raw_label,
            confidence=None,
            reasoning=f"Stage A routing: {resolved.reasoning}",
            clarification_prompt=_build_manual_prompt(resolved),
        )

    # --- Gate 2: Never-auto-map fields (password, OTP, CAPTCHA) ---
    if is_field_never_auto_mappable(resolved):
        return FormFieldMapping(
            target_field=resolved.target_field,
            field_id=resolved.field_id,
            value=None,
            status=FieldMappingStatus.MANUAL_HANDLING,
            field_type=resolved.field_type,
            selector=resolved.selector,
            label=resolved.raw_label,
            confidence=None,
            reasoning=(
                "Field identified as password, OTP, CAPTCHA, or authentication "
                "credential. Automatic mapping is prohibited."
            ),
            clarification_prompt="This field requires manual entry for security.",
        )

    # --- Gate 3: Semantic identity value lookup ---
    sem_id = resolved.semantic_identity
    value: Any = None
    matched_key: Optional[str] = None
    match_method = MatchMethod.NONE

    # Only look up via semantic identity if it's a recognized, non-conflict identity.
    if sem_id not in (
        SemanticIdentity.CONFLICT,
        SemanticIdentity.UNKNOWN,
        SemanticIdentity.COMMENTARY_FREE_TEXT,
    ):
        value, matched_key, match_method = lookup_value_for_identity(
            sem_id, normalized_info
        )

    # --- Gate 4: For UNKNOWN or COMMENTARY_FREE_TEXT, try direct key fallback ---
    if match_method == MatchMethod.NONE and sem_id in (
        SemanticIdentity.UNKNOWN,
        SemanticIdentity.COMMENTARY_FREE_TEXT,
    ):
        value, matched_key, match_method = lookup_value_by_field_identifier(
            resolved.target_field, normalized_info
        )

    # --- Gate 5: Ambiguous collision in user info ---
    if value is _AMBIGUOUS_COLLISION:
        return FormFieldMapping(
            target_field=resolved.target_field,
            field_id=resolved.field_id,
            value=None,
            status=FieldMappingStatus.AMBIGUOUS,
            field_type=resolved.field_type,
            selector=resolved.selector,
            label=resolved.raw_label,
            confidence=None,
            reasoning=(
                f"Multiple conflicting values found in user information "
                f"for key '{matched_key}'."
            ),
            clarification_prompt=_build_ambiguous_prompt(resolved),
        )

    # --- Gate 6: No value found ---
    if value is None or match_method == MatchMethod.NONE:
        # Defensive: if target_field is None, must use MANUAL_HANDLING
        if not resolved.target_field:
            return FormFieldMapping(
                target_field=None,
                field_id=None,
                value=None,
                status=FieldMappingStatus.MANUAL_HANDLING,
                field_type=resolved.field_type,
                selector=resolved.selector,
                label=resolved.raw_label,
                confidence=None,
                reasoning=(
                    f"No matching information found for '{sem_id.value}' "
                    f"and no target_field available."
                ),
                clarification_prompt=_build_manual_prompt(resolved),
            )
        return FormFieldMapping(
            target_field=resolved.target_field,
            field_id=resolved.field_id,
            value=None,
            status=FieldMappingStatus.MISSING,
            field_type=resolved.field_type,
            selector=resolved.selector,
            label=resolved.raw_label,
            confidence=None,
            reasoning=f"No matching information found for '{sem_id.value}'.",
            clarification_prompt=_build_missing_prompt(resolved),
        )

    # --- Gate 7: Value validation ---
    is_valid, validation_reason, cleaned_value = validate_value(
        value=value,
        field_type=resolved.field_type,
        options=resolved.candidate.options,
        semantic_identity=sem_id,
        resolved=resolved,
        user_information=user_information,
    )

    if not is_valid:
        reason_text = validation_reason or "Validation failed"

        # Route based on failure type
        if "ambiguous" in reason_text.lower():
            return FormFieldMapping(
                target_field=resolved.target_field,
                field_id=resolved.field_id,
                value=None,
                status=FieldMappingStatus.AMBIGUOUS,
                field_type=resolved.field_type,
                selector=resolved.selector,
                label=resolved.raw_label,
                confidence=None,
                reasoning=f"Value validation: {reason_text}",
                clarification_prompt=_build_ambiguous_prompt(resolved),
            )

        if "consent" in reason_text.lower():
            return FormFieldMapping(
                target_field=resolved.target_field,
                field_id=resolved.field_id,
                value=None,
                status=FieldMappingStatus.MANUAL_HANDLING,
                field_type=resolved.field_type,
                selector=resolved.selector,
                label=resolved.raw_label,
                confidence=None,
                reasoning=f"Consent validation: {reason_text}",
                clarification_prompt=(
                    "Please review and manually check this consent/agreement "
                    "checkbox on the form."
                ),
            )

        return FormFieldMapping(
            target_field=resolved.target_field,
            field_id=resolved.field_id,
            value=None,
            status=FieldMappingStatus.MISSING,
            field_type=resolved.field_type,
            selector=resolved.selector,
            label=resolved.raw_label,
            confidence=None,
            reasoning=f"Value validation: {reason_text}",
            clarification_prompt=_build_missing_prompt(resolved),
        )

    # --- Gate 8: Successful mapping ---
    confidence = {
        MatchMethod.EXACT_SEMANTIC: CONFIDENCE_EXACT_SEMANTIC,
        MatchMethod.APPROVED_ALIAS: CONFIDENCE_APPROVED_ALIAS,
        MatchMethod.DIRECT_KEY: CONFIDENCE_DIRECT_KEY,
    }.get(match_method)

    # Sensitive fields: redact actual values from reasoning strings.
    if sem_id in SENSITIVE_IDENTITIES:
        reason_detail = (
            f"Matched sensitive field '{sem_id.value}' via {match_method.value} "
            f"(key: '{matched_key}'). Value redacted from reasoning."
        )
    else:
        reason_detail = (
            f"Matched '{sem_id.value}' via {match_method.value} "
            f"(key: '{matched_key}')."
        )

    return FormFieldMapping(
        target_field=resolved.target_field,
        field_id=resolved.field_id,
        value=cleaned_value,
        status=FieldMappingStatus.SUGGESTED,
        field_type=resolved.field_type,
        selector=resolved.selector,
        label=resolved.raw_label,
        confidence=confidence,
        reasoning=reason_detail,
    )


# ==============================================================================
# Main Mapping Engine
# ==============================================================================

def map_resolved_fields(
    candidates: List[FormFieldCandidate],
    user_information: Dict[str, Any],
) -> FormMappingResponse:
    """
    Deterministic field-mapping engine.

    Takes form-field candidates and user_information, runs Stage A identity
    resolution, then matches, validates, and categorizes each mapping.

    This is the primary Stage B entry point, designed for later integration
    with the LLM-based reasoning pipeline.

    Args:
        candidates: List of FormFieldCandidate from DOM extractor.
        user_information: Citizen-provided information dictionary.

    Returns:
        FormMappingResponse with categorized mapping decisions.
    """
    if not candidates:
        return FormMappingResponse(
            status=AIResponseStatus.SUCCESS,
            ready_for_review=True,
            is_mock=False,
        )

    # Step 1: Run Stage A identity resolution
    resolved_identities = resolve_field_identities(candidates)

    # Step 2: Normalize user information keys
    normalized_info = build_normalized_user_info(user_information)

    # Step 3: Process each resolved identity into a mapping decision
    suggested_mappings: List[FormFieldMapping] = []
    missing_fields: List[FormFieldMapping] = []
    ambiguous_mappings: List[FormFieldMapping] = []
    manual_handling_list: List[FormFieldMapping] = []

    for resolved in resolved_identities:
        mapping = _process_single_field(resolved, normalized_info, user_information)

        if mapping.status == FieldMappingStatus.SUGGESTED:
            suggested_mappings.append(mapping)
        elif mapping.status == FieldMappingStatus.MISSING:
            missing_fields.append(mapping)
        elif mapping.status == FieldMappingStatus.AMBIGUOUS:
            ambiguous_mappings.append(mapping)
        elif mapping.status == FieldMappingStatus.MANUAL_HANDLING:
            manual_handling_list.append(mapping)

    # Step 4: Compute ready_for_review conservatively
    ready = (
        len(missing_fields) == 0
        and len(ambiguous_mappings) == 0
        and len(manual_handling_list) == 0
    )

    return FormMappingResponse(
        status=AIResponseStatus.SUCCESS,
        ready_for_review=ready,
        suggested_mappings=suggested_mappings,
        missing_fields=missing_fields,
        ambiguous_mappings=ambiguous_mappings,
        manual_handling=manual_handling_list,
        confidence=_compute_average_confidence(suggested_mappings),
        is_mock=False,
        processing_time_seconds=None,
    )


# ==============================================================================
# Contract V1 Reference-Aware Mapping Engine
# ==============================================================================

# Broad generic descriptor labels that must NEVER match an arbitrary semantic identity
_GENERIC_DESCRIPTOR_LABELS: Set[str] = {
    "profile",
    "document",
    "uploaded_document",
    "user_input",
    "information",
    "citizen",
    "data",
    "upload",
    "file",
    "general",
    "user_data",
}


def _get_descriptor_semantic_identity(desc: UserValueDescriptor) -> Optional[SemanticIdentity]:
    """
    Determine the SemanticIdentity of a UserValueDescriptor from its safe source_label.
    Does NOT inspect or require actual citizen values.
    """
    norm = normalize_user_key(desc.source_label)
    if not norm or norm in _GENERIC_DESCRIPTOR_LABELS:
        return None

    # Check against approved keys for each semantic identity
    for ident, approved_keys in SEMANTIC_IDENTITY_USER_KEYS.items():
        for ak in approved_keys:
            if normalize_user_key(ak) == norm:
                return ident

    # Fallback to token rules on source_label
    return classify_attribute_semantic_identity(desc.source_label)


def _is_type_compatible(field_type: str, data_type: Optional[str]) -> bool:
    """
    Verify whether descriptor data_type is compatible with field_type.
    If data_type is None, compatibility cannot be disproven -> True.
    """
    if not data_type:
        return True
    ft = field_type.strip().lower()
    dt = data_type.strip().lower()

    if ft == "date":
        return dt in ("date", "text", "string")
    if ft in ("select", "dropdown"):
        return dt in ("select", "dropdown", "text", "string", "choice")
    if ft == "checkbox":
        return dt in ("checkbox", "bool", "boolean", "text", "string")
    if ft in ("text", "textarea"):
        return dt not in ("binary", "file", "image")
    return True


def _process_single_v1_field(
    field: ContractV1Field,
    resolved: ResolvedFieldIdentity,
    user_values: List[UserValueDescriptor],
) -> FormFieldMapping:
    """
    Process a single ContractV1Field into a reference-aware FormFieldMapping.
    """
    # Gate 1: Pre-flagged manual handling in validation metadata
    if field.validation and field.validation.manual_handling:
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.MANUAL_HANDLING,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            reasoning="Pre-flagged for manual handling by validation metadata.",
            clarification_prompt=_build_manual_prompt(resolved),
        )

    # Gate 2: Unsupported control type
    if field.field_type.lower().strip() in UNSUPPORTED_FORM_FILLER_TYPES or not resolved.is_supported_control:
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.UNSUPPORTED,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            reasoning=f"Control type '{field.field_type}' is unsupported for automated execution.",
            clarification_prompt=_build_manual_prompt(resolved),
        )

    # Gate 3: Never-auto-map (passwords, OTPs, CAPTCHAs, MPINs, tokens)
    if is_field_never_auto_mappable(resolved):
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.UNSUPPORTED,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            reasoning="Field identified as password, OTP, CAPTCHA, or authentication credential. Automated mapping prohibited.",
            clarification_prompt="This field requires manual entry for security.",
        )

    # Gate 4: Consent / declaration checkbox (never infer consent)
    if is_consent_checkbox(resolved):
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.MANUAL_HANDLING,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            reasoning="Consent and declaration checkboxes require explicit user review; AI cannot infer consent.",
            clarification_prompt="Please review and manually check this consent/agreement checkbox on the form.",
        )

    # Gate 5: Cross-attribute semantic conflict
    sem_id = resolved.semantic_identity
    if sem_id == SemanticIdentity.CONFLICT:
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.AMBIGUOUS,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            reasoning=f"Field semantic identity conflict: {resolved.reasoning}",
            clarification_prompt=_build_ambiguous_prompt(resolved),
        )

    # Gate 6: Sensitive national & financial identifiers (Aadhaar, PAN, Bank, IFSC)
    # Under Contract V1 policy, sensitive fields must NEVER receive automatic value_ref mappings.
    # They must route directly to MANUAL_HANDLING with null references and redacted reasoning.
    label_sem_id = classify_attribute_semantic_identity(field.label)
    if sem_id in SENSITIVE_IDENTITIES or label_sem_id in SENSITIVE_IDENTITIES:
        target_sem_id = sem_id if sem_id in SENSITIVE_IDENTITIES else label_sem_id
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.MANUAL_HANDLING,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            reasoning=(
                f"Sensitive national/financial identifier '{target_sem_id.value}' prohibited "
                f"from automated mapping under privacy policy. Manual entry required."
            ),
            clarification_prompt=_build_manual_prompt(resolved),
        )

    # Gate 7: Match against available UserValueDescriptor descriptors
    matching_descriptors: List[Tuple[UserValueDescriptor, MatchMethod]] = []

    for uv in user_values:
        if not _is_type_compatible(field.field_type, uv.data_type):
            continue

        desc_sem_id = _get_descriptor_semantic_identity(uv)
        norm_label = normalize_user_key(uv.source_label)
        if desc_sem_id and desc_sem_id not in (SemanticIdentity.CONFLICT, SemanticIdentity.UNKNOWN):
            if desc_sem_id == sem_id:
                # Check whether source_label is exact primary key or approved alias
                approved_keys = SEMANTIC_IDENTITY_USER_KEYS.get(sem_id, ())
                primary_keys = [normalize_user_key(ak) for ak in approved_keys[:2]] if approved_keys else []
                if norm_label in primary_keys:
                    method = MatchMethod.EXACT_SEMANTIC
                else:
                    method = MatchMethod.APPROVED_ALIAS
                matching_descriptors.append((uv, method))
        elif (
            norm_label in {"address", "current_residence"}
            and (
                sem_id == SemanticIdentity.CURRENT_ADDRESS
                or normalize_user_key(field.label) in {"current_address", "current_residence", "address", "residential_address"}
            )
        ):
            matching_descriptors.append((uv, MatchMethod.APPROVED_ALIAS))
        elif sem_id in (SemanticIdentity.UNKNOWN, SemanticIdentity.COMMENTARY_FREE_TEXT):
            # Fallback to direct key matching between descriptor source_label and field_id/label
            norm_label = normalize_user_key(uv.source_label)
            if norm_label and norm_label in (normalize_user_key(field.field_id), normalize_user_key(field.label)):
                matching_descriptors.append((uv, MatchMethod.DIRECT_KEY))

    # Evaluate matches:
    if len(matching_descriptors) == 0:
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.MISSING_VALUE,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            reasoning=f"No matching user value descriptor found for '{sem_id.value}'.",
            clarification_prompt=_build_missing_prompt(resolved),
        )

    if len(matching_descriptors) > 1:
        candidate_refs = [desc.value_ref for desc, _ in matching_descriptors]
        return FormFieldMapping(
            target_field=field.field_id,
            field_id=field.field_id,
            value=None,
            value_ref=None,
            option_ref=None,
            status=FieldMappingStatus.AMBIGUOUS,
            field_type=field.field_type,
            label=field.label,
            confidence=None,
            candidate_values=candidate_refs,
            reasoning=f"Multiple user value descriptors match '{sem_id.value}': {candidate_refs}. Clarification required.",
            clarification_prompt=_build_ambiguous_prompt(resolved),
        )

    # Exactly 1 descriptor matched!
    matched_uv, match_method = matching_descriptors[0]
    confidence = {
        MatchMethod.EXACT_SEMANTIC: CONFIDENCE_EXACT_SEMANTIC,
        MatchMethod.APPROVED_ALIAS: CONFIDENCE_APPROVED_ALIAS,
        MatchMethod.DIRECT_KEY: CONFIDENCE_DIRECT_KEY,
    }.get(match_method, CONFIDENCE_APPROVED_ALIAS)

    # Dropdown / choice option reference resolution:
    # Under Contract V1, source labels describe data provenance, not citizen choices.
    # Therefore, option_ref must strictly remain None. Authoritative option resolution
    # is deferred to Member 3 during DOM interaction.
    option_ref: Optional[str] = None

    reason_text = (
        f"Matched '{sem_id.value}' via {match_method.value} "
        f"to reference '{matched_uv.value_ref}' (source: '{matched_uv.source_label}')."
    )

    return FormFieldMapping(
        target_field=field.field_id,
        field_id=field.field_id,
        value=None,  # STRICTLY None under Contract V1!
        value_ref=matched_uv.value_ref,
        option_ref=option_ref,
        status=FieldMappingStatus.MAPPED,
        field_type=field.field_type,
        label=field.label,
        confidence=confidence,
        reasoning=reason_text,
    )


def map_contract_v1_fields(
    request: ContractV1MappingRequest,
) -> FormMappingResponse:
    """
    Dedicated Contract V1 reference-aware mapping engine.

    Maps safe form-field metadata to opaque user-value references (UserValueDescriptor)
    without receiving, processing, or exposing actual citizen values.

    Contract Guarantees:
      - Never receives or returns actual citizen values; 'value' is strictly None on all mappings.
      - Returns proposals only with opaque 'field_id', 'value_ref', and optionally 'option_ref'.
      - Does not invent references: every returned ref exists in the request.
      - Never guesses dropdown options from generic descriptors (e.g. 'Profile Gender').
      - Consent and declaration checkboxes default to manual handling.
      - Password, OTP, CAPTCHA, PIN, and auth credential fields are flagged as unsupported.
      - Preserves canonical V1 statuses: 'mapped', 'missing_value', 'ambiguous', 'manual_handling', 'unsupported'.
      - ready_for_review is True conservatively ONLY when all fields are successfully mapped.

    Args:
        request: Validated ContractV1MappingRequest instance.

    Returns:
        FormMappingResponse containing categorized reference-aware mappings.
    """
    start_time = time.monotonic()

    if not isinstance(request, ContractV1MappingRequest):
        request = ContractV1MappingRequest.model_validate(request)

    if not request.fields:
        return FormMappingResponse(
            status=AIResponseStatus.SUCCESS,
            ready_for_review=True,
            suggested_mappings=[],
            missing_fields=[],
            ambiguous_mappings=[],
            manual_handling=[],
            all_mappings=[],
            confidence=None,
            is_mock=False,
            processing_time_seconds=round(time.monotonic() - start_time, 4),
        )

    # Step 1: Adapt ContractV1Field to FormFieldCandidate for Stage A identity resolution.
    # We pass field_id as id and label as label, with name=None, selector=None.
    candidates = [
        FormFieldCandidate(
            id=field.field_id,
            name=None,
            label=field.label,
            type=field.field_type,
            selector=None,
            required=field.required,
            options=None,
            value=None,
        )
        for field in request.fields
    ]
    resolved_identities = resolve_field_identities(candidates)
    resolved_by_id: Dict[str, ResolvedFieldIdentity] = {
        r.target_field or r.field_id or f"field_{idx}": r
        for idx, r in enumerate(resolved_identities)
    }

    # Step 2: Evaluate each field into a FormFieldMapping decision
    all_mappings: List[FormFieldMapping] = []

    for field in request.fields:
        resolved = resolved_by_id.get(field.field_id)
        if not resolved:
            resolved = ResolvedFieldIdentity(
                candidate=candidates[0],
                target_field=field.field_id,
                field_id=field.field_id,
                semantic_identity=SemanticIdentity.UNKNOWN,
                status_override=None,
                is_supported_control=True,
                reasoning="Direct fallback resolution.",
                raw_id=field.field_id,
                raw_name=None,
                raw_label=field.label,
                selector=None,
                field_type=field.field_type,
            )

        mapping = _process_single_v1_field(field, resolved, request.user_values)
        all_mappings.append(mapping)

    # Step 3: Categorize into canonical response buckets
    suggested_mappings: List[FormFieldMapping] = [
        m for m in all_mappings if m.status == FieldMappingStatus.MAPPED
    ]
    missing_fields: List[FormFieldMapping] = [
        m for m in all_mappings if m.status == FieldMappingStatus.MISSING_VALUE
    ]
    ambiguous_mappings: List[FormFieldMapping] = [
        m for m in all_mappings if m.status == FieldMappingStatus.AMBIGUOUS
    ]
    manual_handling: List[FormFieldMapping] = [
        m for m in all_mappings
        if m.status in (FieldMappingStatus.MANUAL_HANDLING, FieldMappingStatus.UNSUPPORTED)
    ]

    # Step 4: Conservative ready_for_review calculation
    ready = (
        len(missing_fields) == 0
        and len(ambiguous_mappings) == 0
        and len(manual_handling) == 0
        and len(suggested_mappings) == len(request.fields)
    )

    confidences = [m.confidence for m in suggested_mappings if m.confidence is not None]
    avg_confidence = round(sum(confidences) / len(confidences), 4) if confidences else None

    return FormMappingResponse(
        status=AIResponseStatus.SUCCESS,
        ready_for_review=ready,
        suggested_mappings=suggested_mappings,
        missing_fields=missing_fields,
        ambiguous_mappings=ambiguous_mappings,
        manual_handling=manual_handling,
        all_mappings=all_mappings,
        confidence=avg_confidence,
        is_mock=False,
        processing_time_seconds=round(time.monotonic() - start_time, 4),
    )
