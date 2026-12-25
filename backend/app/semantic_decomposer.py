"""Generalized semantic decomposition of verified composite profile values."""

from __future__ import annotations

import re
from typing import Any

_INDIAN_STATES: tuple[str, ...] = (
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chhattisgarh",
    "Delhi",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jammu and Kashmir",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Ladakh",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Puducherry",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
)

_HOUSE_TOKEN_RE = re.compile(
    r"^(?:#\s*\d+[A-Za-z0-9/\-]*|(?:h\.?\s*no\.?|house\s*no\.?|door\s*no\.?|flat\s*no\.?|plot\s*no\.?|no\.?)\s*[:#\-]?\s*[A-Za-z0-9/\-]+)$",
    re.IGNORECASE,
)

_STREET_HINT_RE = re.compile(
    r"\b(?:cross|main|road|rd|street|st|lane|avenue|stage|phase|sector|block|layout|nagar|colony|extension|extn|vihar|puram)\b",
    re.IGNORECASE,
)

_PIN_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def decompose_address(
    raw_address: str | None,
    *,
    applicant_name: str | None = None,
) -> dict[str, str]:
    """Decompose a composite residential address into structured components.

    Never fabricates a missing PIN code or missing component.
    """
    if not isinstance(raw_address, str) or not raw_address.strip():
        return {}

    text = raw_address.strip()
    out: dict[str, str] = {}

    # Extract explicit 6-digit PIN code only if present
    if pm := _PIN_RE.search(text):
        out["pin_code"] = pm.group(1)
        text = _PIN_RE.sub("", text).strip(" ,;-")

    # Split on commas or semicolons
    raw_parts = [re.sub(r"\s+", " ", p).strip(" .,-;") for p in re.split(r"[,;]+", text)]
    parts = [p for p in raw_parts if p]

    # Strip leading applicant name if it matches the first segment
    if parts and applicant_name:
        if parts[0].casefold() == applicant_name.strip().casefold():
            parts = parts[1:]

    # Identify and extract state from segments; drop short trailing OCR noise *after* state
    remaining: list[str] = []
    saw_state = False
    for p in parts:
        matched_state = next(
            (st for st in _INDIAN_STATES if re.search(rf"\b{re.escape(st)}\b", p, re.IGNORECASE)),
            None,
        )
        if matched_state and "state" not in out:
            out["state"] = matched_state
            saw_state = True
            prefix = re.sub(rf"\b{re.escape(matched_state)}\b", "", p, flags=re.IGNORECASE).strip(" ,;-")
            if prefix and len(prefix) > 2:
                remaining.append(prefix)
        elif saw_state and len(p) <= 6 and not any(ch.isdigit() for ch in p):
            # Ignore short OCR trailing noise after the state segment (e.g. "Eanti")
            continue
        else:
            remaining.append(p)

    if not remaining:
        return out

    # Identify house number at the start
    if _HOUSE_TOKEN_RE.match(remaining[0]) or re.match(r"^(?:#|no\.?\s*)\d+", remaining[0], re.IGNORECASE):
        out["house_number"] = remaining[0]
        remaining = remaining[1:]

    if not remaining:
        return out

    # Tail segments typically hold district / city
    if len(remaining) >= 2:
        last = remaining[-1]
        prev = remaining[-2]
        if not _STREET_HINT_RE.search(prev) and (
            re.search(r"\b(?:urban|rural|district|dist\.?)\b", last, re.IGNORECASE)
            or prev.casefold() in last.casefold()
        ):
            out["district"] = re.sub(r"\bdistrict\b", "", last, flags=re.IGNORECASE).strip()
            out["city"] = prev
            remaining = remaining[:-2]
        else:
            out["city"] = last
            out["district"] = last
            remaining = remaining[:-1]
    elif len(remaining) == 1 and not _STREET_HINT_RE.search(remaining[0]):
        out["city"] = remaining[0]
        remaining = []

    if remaining:
        out["street"] = ", ".join(remaining)

    return out


def derive_admission_year(academic_year: str | None) -> str | None:
    """Deprecated unsafe inference: academic_year is not equivalent to admission_year."""
    return None


def normalize_course_year_to_semester(course_year: str | None) -> str | None:
    """Deprecated unsafe inference: course_year (e.g. 'First Year') is not equivalent to semester."""
    return None
