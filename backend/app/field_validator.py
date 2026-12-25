"""Centralized semantic field validation and draft sanitization."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping, Sequence

from app.conversational_resolver import filter_selectable_options, resolve_dropdown_option
from app.sensitive_data import is_sensitive_field_identifier

_PLACEHOLDER_VALUES = frozenset({
    "na", "n/a", "n.a.", "none", "null", "nil", "-", "--", "---", "unknown",
    "not applicable", "not available", "tbd",
})

_NON_PERSON_NAME_KEYWORDS = (
    "school", "college", "institution", "university", "board", "bank", "branch",
    "scheme", "course", "department", "stream", "village", "city", "district",
    "state", "street", "taluk", "tehsil", "caste", "community",
)

_INSTRUCTION_RE = re.compile(
    r"\b(?:use\s+(?:my\s+|the\s+)?(?:uploaded|saved)\s+documents?|check\s+my\s+documents|"
    r"already\s+provided|please\s+continue|why\s+do\s+you\s+need)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FieldValidationResult:
    valid: bool
    normalized_value: Any
    semantic_type: str
    error_message: str | None = None


def classify_semantic_field(
    field_key: str,
    *,
    label: str = "",
    field_type: str = "text",
) -> str:
    fk = str(field_key or "").strip().lower()
    lbl = str(label or "").strip().lower()
    combined = f"{fk} {lbl}"

    if "occupation" in combined:
        return "occupation"
    if "annualincome" in fk or "annual_income" in fk or "familyincome" in fk or "income" in combined:
        if "certificatenumber" in fk or "certificate_number" in fk or "issuedate" in fk or "issue_date" in fk or "authority" in fk:
            pass
        else:
            return "income"
    if "earningmembers" in fk or "earning_members" in fk or "earning members" in lbl:
        return "earning_members"
    if "familymembers" in fk or "family_members" in fk or "family members" in lbl:
        return "family_members"
    if "pincode" in fk or "pin_code" in fk or "postal" in combined:
        return "pincode"
    if field_type == "tel" or "mobile" in fk or "phone" in fk:
        return "phone"
    if field_type == "email" or "email" in fk:
        return "email"
    if field_type == "date" or "date" in fk or "dob" in fk or "birth" in combined:
        return "date"
    if "percent" in combined:
        return "percentage"
    if "certificatenumber" in fk or "certificate_number" in fk:
        return "certificate_number"
    if (
        "name" in fk
        and not any(non_p in combined for non_p in _NON_PERSON_NAME_KEYWORDS)
    ):
        return "person_name"
    if field_type == "number" or "marks" in fk or "fee" in fk or "amount" in fk or "year" in fk:
        return "numeric"
    if field_type == "checkbox":
        return "boolean"
    return "text"


def is_placeholder_value(value: Any) -> bool:
    if value is None:
        return True
    s = str(value).strip().lower()
    return not s or s in _PLACEHOLDER_VALUES


def validate_field_value(
    field_key: str,
    value: Any,
    *,
    label: str = "",
    field_type: str = "text",
    constraints: Mapping[str, Any] | None = None,
    options: Sequence[Mapping[str, Any]] | None = None,
    context_values: Mapping[str, Any] | None = None,
    allow_na: bool = False,
) -> FieldValidationResult:
    """Validate and normalize *value* against the semantic rules for *field_key*."""
    sem_type = classify_semantic_field(field_key, label=label, field_type=field_type)
    cons = dict(constraints or {})
    ctx = dict(context_values or {})
    friendly = label.rstrip("*").strip() or field_key

    if value is None:
        return FieldValidationResult(False, None, sem_type, f"Please provide a valid value for {friendly}.")

    if sem_type == "boolean":
        if isinstance(value, bool):
            return FieldValidationResult(True, value, sem_type)
        low = str(value).strip().lower()
        if low in {"true", "yes", "1", "on", "checked"}:
            return FieldValidationResult(True, True, sem_type)
        if low in {"false", "no", "0", "off", "unchecked"}:
            return FieldValidationResult(True, False, sem_type)
        return FieldValidationResult(False, None, sem_type, f"Please answer Yes or No for {friendly}.")

    raw_str = str(value).strip()
    if not raw_str or (not allow_na and raw_str.lower() in _PLACEHOLDER_VALUES):
        return FieldValidationResult(
            False, None, sem_type, f"'{raw_str or 'empty'}' is not a valid value for {friendly}."
        )

    if sem_type == "occupation":
        # Reject purely numeric values, monetary amounts, dates, or short punctuation
        cleaned = re.sub(r"^(?:occupation\s*(?:is|:|=)\s*)", "", raw_str, flags=re.IGNORECASE).strip()
        if not cleaned or cleaned.lower() in _PLACEHOLDER_VALUES:
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid occupation (for example, Agriculture, Homemaker, or Private Service) for {friendly}.")
        if re.fullmatch(r"[\d,.\s₹$+-]+", cleaned) or re.search(r"\b(?:rs\.?|inr|₹)\s*\d+", cleaned, re.IGNORECASE):
            return FieldValidationResult(False, None, sem_type, f"Occupation cannot be a number or income amount. Please enter a valid occupation for {friendly}.")
        if re.fullmatch(r"\d{1,4}[/\-.]\d{1,2}[/\-.]\d{1,4}", cleaned):
            return FieldValidationResult(False, None, sem_type, f"Occupation cannot be a date. Please enter a valid occupation for {friendly}.")
        if len(re.findall(r"[A-Za-z]", cleaned)) < 2:
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid occupation for {friendly}.")
        if _INSTRUCTION_RE.search(cleaned):
            return FieldValidationResult(False, None, sem_type, f"Please provide a valid occupation for {friendly}.")
        return FieldValidationResult(True, cleaned, sem_type)

    if sem_type == "person_name":
        if re.fullmatch(r"[\d,.\s₹$+-]+", raw_str) or len(re.findall(r"[A-Za-z]", raw_str)) < 2:
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid name for {friendly}.")
        if _INSTRUCTION_RE.search(raw_str):
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid name for {friendly}.")
        return FieldValidationResult(True, raw_str, sem_type)

    if sem_type == "income":
        cleaned_num = re.sub(r"(?:rs\.?|inr|₹|,|\s)", "", raw_str, flags=re.IGNORECASE)
        if not re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned_num):
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid non-negative annual income for {friendly}.")
        num = float(cleaned_num)
        if num < 0:
            return FieldValidationResult(False, None, sem_type, f"{friendly} cannot be negative.")
        norm = str(int(round(num))) if num == int(num) else str(round(num, 2))
        return FieldValidationResult(True, norm, sem_type)

    if sem_type in {"family_members", "earning_members"}:
        cleaned_num = re.sub(r"[,\s]", "", raw_str)
        if not re.fullmatch(r"-?\d+(?:\.0+)?", cleaned_num):
            return FieldValidationResult(False, None, sem_type, f"Please enter a whole number for {friendly}.")
        num_int = int(float(cleaned_num))
        min_v = int(float(cons["min"])) if cons.get("min") is not None and str(cons["min"]).strip() != "" else (1 if sem_type == "family_members" else 0)
        max_v = int(float(cons["max"])) if cons.get("max") is not None and str(cons["max"]).strip() != "" else (30 if sem_type == "family_members" else 20)
        if num_int < min_v or num_int > max_v:
            return FieldValidationResult(False, None, sem_type, f"{friendly} must be between {min_v} and {max_v}.")
        if sem_type == "earning_members":
            fam_raw = ctx.get("familyMembersCount")
            if fam_raw is not None and str(fam_raw).strip() != "":
                try:
                    fam_int = int(float(str(fam_raw).strip()))
                    if num_int > fam_int:
                        return FieldValidationResult(
                            False,
                            None,
                            sem_type,
                            f"Number of earning members ({num_int}) cannot exceed total family members ({fam_int}).",
                        )
                except ValueError:
                    pass
        return FieldValidationResult(True, str(num_int), sem_type)

    if sem_type == "numeric":
        cleaned_num = re.sub(r"(?:rs\.?|inr|₹|,|\s)", "", raw_str, flags=re.IGNORECASE)
        if not re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned_num):
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid number for {friendly}.")
        num = float(cleaned_num)
        min_v = cons.get("min")
        max_v = cons.get("max")
        if min_v is not None and str(min_v).strip() != "" and num < float(min_v):
            return FieldValidationResult(False, None, sem_type, f"{friendly} must be at least {min_v}.")
        if max_v is not None and str(max_v).strip() != "" and num > float(max_v):
            return FieldValidationResult(False, None, sem_type, f"{friendly} must be at most {max_v}.")
        norm = str(int(num)) if num == int(num) else str(round(num, 2))
        return FieldValidationResult(True, norm, sem_type)

    if sem_type == "percentage":
        cleaned_num = raw_str.replace("%", "").strip()
        if not re.fullmatch(r"\d+(?:\.\d+)?", cleaned_num):
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid percentage for {friendly}.")
        num = float(cleaned_num)
        if num < 0 or num > 100:
            return FieldValidationResult(False, None, sem_type, f"{friendly} must be between 0 and 100.")
        norm = str(int(num)) if num == int(num) else f"{num:.2f}".rstrip("0").rstrip(".")
        return FieldValidationResult(True, norm, sem_type)

    if sem_type == "date":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_str):
            return FieldValidationResult(False, None, sem_type, f"Please provide a valid date (YYYY-MM-DD) for {friendly}.")
        return FieldValidationResult(True, raw_str, sem_type)

    if sem_type == "certificate_number":
        if len(raw_str) < 4 or not re.search(r"[A-Za-z0-9]", raw_str):
            return FieldValidationResult(False, None, sem_type, f"Please enter a valid certificate number for {friendly}.")
        return FieldValidationResult(True, raw_str, sem_type)

    if options:
        selectable = filter_selectable_options(options)
        if selectable:
            opt_res = resolve_dropdown_option(raw_str, selectable)
            if opt_res.matched_value is None:
                return FieldValidationResult(
                    False,
                    None,
                    "dropdown",
                    f"'{raw_str}' is not a valid option for {friendly}.",
                )
            return FieldValidationResult(True, opt_res.matched_value, "dropdown")

    return FieldValidationResult(True, raw_str, sem_type)


def revalidate_application_draft(
    draft: Mapping[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Sanitize a persisted draft dict, removing semantically invalid values."""
    cleaned: dict[str, Any] = {}
    removed: list[str] = []
    for k, v in draft.items():
        key = str(k).strip()
        if not key or is_sensitive_field_identifier(key):
            continue
        res = validate_field_value(key, v, context_values=draft)
        if res.valid:
            cleaned[key] = res.normalized_value
        else:
            removed.append(key)
    return cleaned, removed
