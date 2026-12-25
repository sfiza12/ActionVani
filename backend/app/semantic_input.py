"""Unified semantic input normalization and validation layer for ActionVani."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.conversational_resolver import resolve_dropdown_option

_INDIC_DIGIT_TRANS = str.maketrans("०१२३४५६७८९೦೧೨೩೪೫೬೭೮೯", "01234567890123456789")


def normalize_indic_digits(text: str) -> str:
    return (text or "").translate(_INDIC_DIGIT_TRANS)


_UNITS: dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    # Hindi units & common two-digit words
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
    "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15,
    "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19, "बीस": 20,
    "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पैंतालीस": 45, "पचास": 50,
    "साठ": 60, "सत्तर": 70, "पचहत्तर": 75, "अस्सी": 80, "नब्बे": 90,
    "छियानवे": 96, "निन्यानवे": 99,
    # Transliterated Hindi/Kannada units
    "ek": 1, "do": 2, "teen": 3, "chaar": 4, "paanch": 5, "pachas": 50,
    "ondu": 1, "eradu": 2, "mooru": 3, "naalku": 4, "aidu": 5,
    # Kannada units & common compound numbers
    "ಸೊನ್ನೆ": 0, "ಒಂದು": 1, "ಎರಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4, "ಐದು": 5,
    "ಆರು": 6, "ಏಳು": 7, "ಎಂಟು": 8, "ಒಂಬತ್ತು": 9, "ಹತ್ತು": 10,
    "ಹನ್ನೊಂದು": 11, "ಹನ್ನೆರಡು": 12, "ಹದಿಮೂರು": 13, "ಹದಿನಾಲ್ಕು": 14, "ಹದಿನೈದು": 15,
    "ಹದಿನಾರು": 16, "ಹದಿನೇಳು": 17, "ಹದಿನೆಂಟು": 18, "ಹತ್ತೊಂಬತ್ತು": 19,
    "ಇಪ್ಪತ್ತು": 20, "ಮೂವತ್ತು": 30, "ನಲವತ್ತು": 40, "ಐವತ್ತು": 50,
    "ಅರವತ್ತು": 60, "ಎಪ್ಪತ್ತು": 70, "ಎಂಬತ್ತು": 80, "ತೊಂಬತ್ತು": 90,
    "ತೊಂಬತ್ತಾರು": 96, "ತೊಂಬತ್ತೈದು": 95,
}
_TENS: dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALES: dict[str, int] = {
    "hundred": 100,
    "thousand": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "million": 1_000_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    # Hindi & Kannada scales
    "सौ": 100, "हजार": 1_000, "हज़ार": 1_000, "लाख": 100_000, "करोड़": 10_000_000,
    "hazar": 1_000, "hazaar": 1_000, "lakh_hi": 100_000, "crore_hi": 10_000_000,
    "ನೂರು": 100, "ಸಾವಿರ": 1_000, "ಲಕ್ಷ": 100_000, "ಕೋಟಿ": 10_000_000,
}

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
    # Hindi months
    "जनवरी": 1, "फरवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5, "जून": 6,
    "जुलाई": 7, "अगस्त": 8, "सितंबर": 9, "सितम्बर": 9, "अक्टूबर": 10, "नवंबर": 11, "नवम्बर": 11, "दिसंबर": 12, "दिसम्बर": 12,
    # Kannada months
    "ಜನವರಿ": 1, "ಫೆಬ್ರವರಿ": 2, "ಮಾರ್ಚ್": 3, "ಏಪ್ರಿಲ್": 4, "ಮೇ": 5, "ಜೂನ್": 6,
    "ಜುಲೈ": 7, "ಆಗಸ್ಟ್": 8, "ಸೆಪ್ಟೆಂಬರ್": 9, "ಅಕ್ಟೋಬರ್": 10, "ನವೆಂಬರ್": 11, "ಡಿಸೆಂಬರ್": 12,
}

_LEADING_ZERO_SENSITIVE_KEYS = (
    "pin", "pincode", "postal", "zip", "phone", "mobile", "tel", "contact",
    "account", "roll", "enroll", "enrol", "registration", "regno",
    "certificate", "cert", "ifsc", "aadhaar", "aadhar", "pan", "udid",
)

_MARKS_RATIO_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:out\s+of|/)\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE)
_NUM_TOKEN_RE = re.compile(r"(?:₹|rs\.?|inr)?\s*([+-]?\d[\d,]*(?:\.\d+)?)\s*(%|percent|per\s+cent)?", re.IGNORECASE)


@dataclass(frozen=True)
class SemanticParseResult:
    raw_text: str
    interpreted_value: Any
    canonical_value: str | None
    semantic_type: str
    valid: bool
    error_message: str | None = None
    ambiguous: bool = False
    extra_fields: dict[str, str] | None = None
    source: str = "semantic_input_processor"


def _words_to_number(text: str) -> float | None:
    """Convert English/Hindi/Kannada number-word phrases (including Indian lakh/crore) to float."""
    cleaned = re.sub(r"[-,]", " ", normalize_indic_digits(text).lower())
    stop_words = {
        "and", "rupees", "rupee", "rs", "inr", "only", "is", "are", "my", "the", "a", "an",
        "रुपये", "रुपए", "रुपया", "मात्र", "है", "मेरी", "मेरा", "और",
        "ರೂಪಾಯಿ", "ರೂಪಾಯಿಗಳು", "ಮಾತ್ರ", "ಆಗಿದೆ", "ನನ್ನ", "ಮತ್ತು",
    }
    tokens = [t for t in cleaned.split() if t not in stop_words]
    # Find contiguous runs of number words
    num_words = set(_UNITS) | set(_TENS) | set(_SCALES)
    best_val: float | None = None
    current = 0
    total = 0
    saw_word = False

    def _flush():
        nonlocal best_val, current, total, saw_word
        if saw_word:
            best_val = float(total + current)
        current = 0
        total = 0
        saw_word = False

    for tok in tokens:
        if tok in _UNITS:
            current += _UNITS[tok]
            saw_word = True
        elif tok in _TENS:
            current += _TENS[tok]
            saw_word = True
        elif tok in {"hundred", "सौ", "ನೂರು"}:
            current = (current or 1) * 100
            saw_word = True
        elif tok in _SCALES:
            scale = _SCALES[tok]
            total += (current or 1) * scale
            current = 0
            saw_word = True
        elif re.fullmatch(r"\d+(?:\.\d+)?", tok) and not saw_word:
            # e.g., "1.5 lakh"
            current = float(tok)
            saw_word = True
        else:
            if saw_word:
                _flush()
                if best_val is not None:
                    return best_val
    if saw_word:
        _flush()
    return best_val


def _parse_date_canonical(text: str) -> str | None:
    s = normalize_indic_digits(text).strip()
    if m := re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", s):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif m := re.search(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b", s):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif m := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([^\s\d.,/\\-]+),?\s+(\d{4})\b", s):
        d, mo_s, y = int(m.group(1)), m.group(2).lower(), int(m.group(3))
        mo = _MONTHS.get(mo_s, 0)
    elif m := re.search(r"\b([^\s\d.,/\\-]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", s):
        mo_s, d, y = m.group(1).lower(), int(m.group(2)), int(m.group(3))
        mo = _MONTHS.get(mo_s, 0)
    else:
        return None
    if y < 1900 or y > datetime.now().year + 5 or not (1 <= mo <= 12):
        return None
    try:
        return datetime(y, mo, d).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _is_leading_zero_sensitive(field_key: str, field_label: str, field_type: str) -> bool:
    if field_type in {"tel", "email", "password"}:
        return True
    combined = f"{field_key} {field_label}".lower()
    return any(tok in combined for tok in _LEADING_ZERO_SENSITIVE_KEYS)


def _format_num(val: float, *, prefer_int: bool) -> str:
    if prefer_int or val.is_integer():
        return str(int(round(val)))
    return f"{val:.2f}".rstrip("0").rstrip(".")


class SemanticInputProcessor:
    """Authoritative backend semantic parser & validator for user answers."""

    def parse_for_field(
        self,
        raw_text: str,
        *,
        field_key: str = "",
        field_label: str = "",
        field_type: str = "text",
        raw_options: list[dict[str, str]] | None = None,
        constraints: dict[str, Any] | None = None,
        context_values: Mapping[str, Any] | None = None,
    ) -> SemanticParseResult:
        text = normalize_indic_digits(raw_text or "").strip()
        if not text:
            return SemanticParseResult(
                raw_text=raw_text,
                interpreted_value=None,
                canonical_value=None,
                semantic_type=field_type,
                valid=False,
                error_message="Please enter a non-empty value.",
            )

        fk_low = field_key.lower()
        lbl_low = field_label.lower()
        cons = constraints or {}

        # 1. Enumerated / select dropdown
        if raw_options:
            opt_res = resolve_dropdown_option(text, raw_options)
            if opt_res.matched_value is not None:
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=opt_res.matched_label or opt_res.matched_value,
                    canonical_value=opt_res.matched_value,
                    semantic_type="enum",
                    valid=True,
                )
            labels = [o.get("label") or o.get("value") or "" for o in raw_options if o.get("value")]
            return SemanticParseResult(
                raw_text=raw_text,
                interpreted_value=None,
                canonical_value=None,
                semantic_type="enum",
                valid=False,
                ambiguous=bool(opt_res.ambiguous_labels),
                error_message=f"Please choose one of the available options: {', '.join(labels[:6])}.",
            )

        # 2. Leading-zero-sensitive identifiers (PIN code, phone, account/roll/cert numbers)
        # Never treat date fields (e.g. "Income Certificate Issue Date") as identifiers.
        is_date_target = field_type == "date" or "date" in fk_low or "dob" in fk_low or "birth" in lbl_low
        if not is_date_target and _is_leading_zero_sensitive(field_key, field_label, field_type):
            if "pin" in fk_low or "postal" in fk_low or "zip" in fk_low or "pin" in lbl_low:
                digits = re.sub(r"[\s\-]", "", text)
                m = re.search(r"(?<!\d)(\d{6})(?!\d)", digits)
                if not m:
                    return SemanticParseResult(
                        raw_text=raw_text,
                        interpreted_value=None,
                        canonical_value=None,
                        semantic_type="pincode",
                        valid=False,
                        error_message="Please provide a valid 6-digit PIN code.",
                    )
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=m.group(1),
                    canonical_value=m.group(1),
                    semantic_type="pincode",
                    valid=True,
                )
            if field_type == "tel" or "phone" in fk_low or "mobile" in fk_low:
                digits = re.sub(r"[\s\-()]", "", text)
                m = re.search(r"(\+?91)?(\d{10})\b", digits)
                if m:
                    num = m.group(2)
                    return SemanticParseResult(
                        raw_text=raw_text,
                        interpreted_value=num,
                        canonical_value=num,
                        semantic_type="phone",
                        valid=True,
                    )
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=None,
                    canonical_value=None,
                    semantic_type="phone",
                    valid=False,
                    error_message="Please provide a valid 10-digit mobile number.",
                )
            # Other identifiers: preserve leading zeros verbatim
            cleaned_id = re.sub(
                r"^(?:my\s+)?(?:roll|enrollment|registration|certificate|account)\s*(?:number|no\.?|id)?\s*(?:is|:)?\s*",
                "",
                text,
                flags=re.IGNORECASE,
            ).strip()
            return SemanticParseResult(
                raw_text=raw_text,
                interpreted_value=cleaned_id,
                canonical_value=cleaned_id,
                semantic_type="identifier",
                valid=bool(cleaned_id),
            )

        # 3. Date fields
        if field_type == "date" or "date" in fk_low or "dob" in fk_low or "birth" in lbl_low:
            iso = _parse_date_canonical(text)
            if iso:
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=iso,
                    canonical_value=iso,
                    semantic_type="date",
                    valid=True,
                )
            return SemanticParseResult(
                raw_text=raw_text,
                interpreted_value=None,
                canonical_value=None,
                semantic_type="date",
                valid=False,
                error_message="Please provide a valid date (for example, 14 August 2006 or 14/08/2006).",
            )

        # 4. Marks ratio ("579 out of 625" / "579/625")
        if ratio_m := _MARKS_RATIO_RE.search(text):
            obtained = float(ratio_m.group(1))
            maximum = float(ratio_m.group(2))
            if maximum > 0 and ("percent" in fk_low or "percent" in lbl_low):
                pct = round((obtained / maximum) * 100.0, 2)
                cval = _format_num(pct, prefer_int=False)
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=pct,
                    canonical_value=cval,
                    semantic_type="percentage",
                    valid=True,
                    extra_fields={"marks_obtained": _format_num(obtained, prefer_int=True), "max_marks": _format_num(maximum, prefer_int=True)},
                )
            if "max" in fk_low or "total" in fk_low and "obtained" not in fk_low:
                chosen = maximum
            else:
                chosen = obtained
            if field_type == "number" or "mark" in fk_low or "score" in fk_low:
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=chosen,
                    canonical_value=_format_num(chosen, prefer_int=True),
                    semantic_type="marks",
                    valid=True,
                    extra_fields={"marks_obtained": _format_num(obtained, prefer_int=True), "max_marks": _format_num(maximum, prefer_int=True)},
                )

        # 5. Numeric / Currency / Percentage / Year fields
        is_numeric_target = (
            field_type == "number"
            or any(k in fk_low for k in ("income", "percent", "marks", "score", "amount", "fee", "year", "cgpa", "gpa", "members"))
        )
        if is_numeric_target:
            is_pct = "percent" in fk_low or "percent" in lbl_low or "%" in text
            is_currency = "income" in fk_low or "amount" in fk_low or "fee" in fk_low or "₹" in text or "rupee" in text.lower()
            sem_type = "percentage" if is_pct else ("currency" if is_currency else "number")
            prefer_int = is_currency or "year" in fk_low or "members" in fk_low

            nums = [m.group(1).replace(",", "") for m in _NUM_TOKEN_RE.finditer(text)]
            # Filter out empty matches
            nums = [n for n in nums if n and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", n)]
            parsed_val: float | None = None

            if len(nums) == 1:
                parsed_val = float(nums[0])
                # Handle "96 thousand" / "1.5 lakh" mixed digit+word
                if re.search(r"\b(?:thousand|k)\b", text, re.IGNORECASE) and parsed_val < 1000:
                    parsed_val *= 1_000
                elif re.search(r"\b(?:lakh|lakhs|lac|lacs)\b", text, re.IGNORECASE) and parsed_val < 1000:
                    parsed_val *= 100_000
                elif re.search(r"\b(?:crore|crores)\b", text, re.IGNORECASE) and parsed_val < 1000:
                    parsed_val *= 10_000_000
            elif len(nums) > 1:
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=None,
                    canonical_value=None,
                    semantic_type=sem_type,
                    valid=False,
                    ambiguous=True,
                    error_message=f"I found multiple numbers ({', '.join(nums[:3])}). Please state the exact single value for {field_label or field_key}.",
                )
            else:
                parsed_val = _words_to_number(text)

            if parsed_val is None:
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=None,
                    canonical_value=None,
                    semantic_type=sem_type,
                    valid=False,
                    error_message=f"Please enter a valid number for {field_label or field_key}.",
                )

            min_v = cons.get("min")
            max_v = cons.get("max")
            if min_v is not None and str(min_v).strip() != "" and parsed_val < float(min_v):
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=parsed_val,
                    canonical_value=None,
                    semantic_type=sem_type,
                    valid=False,
                    error_message=f"{field_label or field_key} must be at least {min_v}.",
                )
            if max_v is not None and str(max_v).strip() != "" and parsed_val > float(max_v):
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=parsed_val,
                    canonical_value=None,
                    semantic_type=sem_type,
                    valid=False,
                    error_message=f"{field_label or field_key} must be at most {max_v}.",
                )

            cval = _format_num(parsed_val, prefer_int=prefer_int)
            from app.field_validator import validate_field_value

            fval = validate_field_value(
                field_key,
                cval,
                label=field_label,
                field_type=field_type,
                constraints=cons,
                context_values=context_values,
            )
            if not fval.valid:
                return SemanticParseResult(
                    raw_text=raw_text,
                    interpreted_value=parsed_val,
                    canonical_value=None,
                    semantic_type=sem_type,
                    valid=False,
                    error_message=fval.error_message,
                )
            return SemanticParseResult(
                raw_text=raw_text,
                interpreted_value=parsed_val,
                canonical_value=str(fval.normalized_value),
                semantic_type=sem_type,
                valid=True,
            )

        # 6. General text (strip conversational filler only lightly) and validate semantically
        cleaned_text = re.sub(
            r"^(?:my\s+(?:name|father'?s?\s+name|mother'?s?\s+name|address|email)\s+is\s+|it\s+is\s+|i\s+am\s+)",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        cand_text = cleaned_text or text
        from app.field_validator import validate_field_value

        fval = validate_field_value(
            field_key,
            cand_text,
            label=field_label,
            field_type=field_type,
            constraints=cons,
            context_values=context_values,
        )
        if not fval.valid:
            return SemanticParseResult(
                raw_text=raw_text,
                interpreted_value=None,
                canonical_value=None,
                semantic_type=fval.semantic_type,
                valid=False,
                error_message=fval.error_message,
            )
        return SemanticParseResult(
            raw_text=raw_text,
            interpreted_value=fval.normalized_value,
            canonical_value=fval.normalized_value,
            semantic_type=fval.semantic_type,
            valid=True,
        )

    def extract_grouped_fields(
        self,
        raw_text: str,
        *,
        pending_field: str | None = None,
    ) -> dict[str, Any]:
        """Extract multiple explicitly mentioned fields from a single grouped NL utterance."""
        text = normalize_indic_digits(raw_text or "").strip()
        if not text:
            return {}
        found: dict[str, Any] = {}

        if m := re.search(r"(?:\b(?:pin\s*code|pincode|postal\s*code|pin)\b|पिन\s*कोड|ಪಿನ್\s*ಕೋಡ್)\s*(?:is|है|ಆಗಿದೆ|:|=)?\s*(\d{6})\b", text, re.IGNORECASE):
            found["commPinCode"] = m.group(1)
            found["pinCode"] = m.group(1)

        if m := re.search(r"\b(?:mobile|phone|contact)\s*(?:number|no\.?)?\s*(?:is|:|=)?\s*(?:\+?91[\s\-]?)?([6-9]\d{9})\b", text, re.IGNORECASE):
            found["contactMobile"] = m.group(1)

        if m := re.search(r"\b(?:taluk|tehsil|block)\s*(?:is|:|=)?\s*([A-Za-z][A-Za-z\s]{1,35}?)(?:,|;|\band\b|$)", text, re.IGNORECASE):
            found["commTaluk"] = m.group(1).strip()

        if m := re.search(r"\bfather(?:'s)?\s+occupation\s*(?:is|:|=)?\s*([A-Za-z][A-Za-z\s]{1,35}?)(?:,|;|\band\b|$)", text, re.IGNORECASE):
            found["fatherOccupation"] = m.group(1).strip()

        if m := re.search(r"\bmother(?:'s)?\s+occupation\s*(?:is|:|=)?\s*([A-Za-z][A-Za-z\s]{1,35}?)(?:,|;|\band\b|$)", text, re.IGNORECASE):
            found["motherOccupation"] = m.group(1).strip()
        elif m := re.search(r"\bmother\s+is\s+(?:a\s+)?(homemaker|housewife|teacher|farmer|doctor|engineer|business|self[- ]employed)\b", text, re.IGNORECASE):
            found["motherOccupation"] = m.group(1).strip().title()

        if m := re.search(r"\b(?:family\s+members|total\s+members|members\s+in\s+family)\s*(?:is|are|:|=)?\s*(\d{1,2})\b", text, re.IGNORECASE):
            found["familyMembersCount"] = m.group(1)

        if m := re.search(r"\b(?:earning\s+members)\s*(?:is|are|:|=)?\s*(\d{1,2})\b", text, re.IGNORECASE):
            found["earningMembersCount"] = m.group(1)

        if re.search(
            r"\b(?:permanent\s+address\s+is\s+(?:the\s+)?same|same\s+as\s+communication)\b|"
            r"स्थायी\s+पता\s+(?:भी\s+)?(?:यही|समान|एक\s+ही)|"
            r"ಶಾಶ್ವತ\s+ವಿಳಾಸ(?:ವೂ)?\s+(?:ಇದೇ|ಒಂದೇ)",
            text,
            re.IGNORECASE,
        ):
            found["sameAsCommunication"] = True

        if pending_field and pending_field in found:
            # Keep pending_field too
            pass
        return found


semantic_input_processor = SemanticInputProcessor()
