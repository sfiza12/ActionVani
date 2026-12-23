"""Conservative natural-language field extraction for multi-turn workflows.

Extracts supported non-sensitive citizen application fields (name, dob, gender)
from ordinary conversational sentences without inventing uncertain values or
allowing restricted credentials into the draft.
"""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from app.sensitive_data import contains_restricted_secret, is_sensitive_field_identifier

_MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

_NAME_PATTERNS = (
    re.compile(
        r"(?:correction\s*[:\-]?\s*|actually\s*,?\s*)?(?:my\s+name\s+is|i\s+am\s+called|full\s+name\s+is|name\s*(?:is|:))\s+([A-Za-z][A-Za-z.' ]{1,60}?)(?=\s*(?:,|;|\.(?:\s*$|\s+(?:and|my|i)\b)|(?:\band\b|\bdob\b|\bborn\b|\bdate\s+of\s+birth\b|\bgender\b|\bi\s+am\b|\bi'm\b|\bmy\s+dob\b|$)))",
        re.IGNORECASE,
    ),
)

_PLAIN_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z.' ]{1,55}$")
_NON_NAME_WORDS = {
    "yes", "no", "ok", "okay", "hello", "hi", "help", "apply", "scholarship",
    "ssp", "nsp", "eshram", "status", "cancel", "confirm", "submit", "male",
    "female", "other", "unknown", "maybe", "later", "skip", "none", "idk",
}

_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DMY_NUMERIC_RE = re.compile(r"\b(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})\b")
_DMY_WORD_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s+(\d{4})\b",
    re.IGNORECASE,
)
_MDY_WORD_RE = re.compile(
    r"\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b",
    re.IGNORECASE,
)

_GENDER_RE = re.compile(
    r"(?:gender\s*(?:is|:)\s*|i\s+am\s+|i'm\s+|sex\s*(?:is|:)\s*)?\b(female|male|other|woman|man)\b",
    re.IGNORECASE,
)

_SENSITIVE_WORD_RE = re.compile(
    r"\b(?:password|passwd|pwd|otp|mpin|pin(?!\s*code)|token|secret|aadhaar|aadhar|pan|ifsc|passport|bank\s+account|account\s+number|cvv)\b",
    re.IGNORECASE,
)

_WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    # Hindi & Kannada common numerals
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
    "ondu": 1, "eradu": 2, "mooru": 3, "nalku": 4, "aidu": 5,
    "ಒಂದು": 1, "ಎರಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4, "ಐದು": 5,
}

_ORDINAL_SEMESTER = {
    "1": "Semester 1 / Year 1", "1st": "Semester 1 / Year 1", "first": "Semester 1 / Year 1",
    "2": "Semester 2 / Year 1", "2nd": "Semester 2 / Year 1", "second": "Semester 2 / Year 1",
    "3": "Semester 3 / Year 2", "3rd": "Semester 3 / Year 2", "third": "Semester 3 / Year 2",
    "4": "Semester 4 / Year 2", "4th": "Semester 4 / Year 2", "fourth": "Semester 4 / Year 2",
    "5": "Semester 5 / Year 3", "5th": "Semester 5 / Year 3", "fifth": "Semester 5 / Year 3",
    "6": "Semester 6 / Year 3", "6th": "Semester 6 / Year 3", "sixth": "Semester 6 / Year 3",
    "7": "Semester 7 / Year 4", "7th": "Semester 7 / Year 4", "seventh": "Semester 7 / Year 4",
    "8": "Semester 8 / Year 4", "8th": "Semester 8 / Year 4", "eighth": "Semester 8 / Year 4",
}


def _parse_indian_amount(text: str) -> int | None:
    """Parse numeric or Indian-unit ('one lakh twenty thousand', '1.5 lakh') amounts."""
    low = text.casefold().replace(",", "")
    total = 0.0
    matched = False

    # Check lakh / lac / लाख / ಲಕ್ಷ
    lakh_m = re.search(
        r"(\d+(?:\.\d+)?|[a-z\u0900-\u097f\u0c80-\u0cff]+)\s*(?:lakh|lakhs|lac|lacs|लाख|ಲಕ್ಷ)",
        low,
    )
    if lakh_m:
        raw_num = lakh_m.group(1)
        val = float(raw_num) if re.match(r"^\d", raw_num) else float(_WORD_NUMBERS.get(raw_num, 0))
        if val > 0:
            total += val * 100000
            matched = True

    thou_m = re.search(
        r"(\d+(?:\.\d+)?|[a-z\u0900-\u097f\u0c80-\u0cff]+)\s*(?:thousand|hazar|hazaar|हजार|ಹಜಾರ್|ಸಾವಿರ)",
        low,
    )
    if thou_m:
        raw_num = thou_m.group(1)
        val = float(raw_num) if re.match(r"^\d", raw_num) else float(_WORD_NUMBERS.get(raw_num, 0))
        if val > 0:
            total += val * 1000
            matched = True

    if matched:
        return int(round(total))

    if num_m := re.search(r"(?:rs\.?|inr|rupees|₹)?\s*(\d{4,9})\b", low):
        return int(num_m.group(1))
    return None


def _parse_small_count(text: str) -> int | None:
    if m := re.search(r"\b(\d{1,2})\b", text):
        return int(m.group(1))
    for word in re.findall(r"[A-Za-z\u0900-\u097f\u0c80-\u0cff]+", text.casefold()):
        if word in _WORD_NUMBERS:
            return _WORD_NUMBERS[word]
    return None


def _valid_iso_date(year: int, month: int, day: int) -> str | None:
    if year < 1900 or year > datetime.now().year:
        return None
    try:
        dt = datetime(year, month, day)
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return None


def _extract_dob(text: str) -> str | None:
    if m := _ISO_DATE_RE.search(text):
        return _valid_iso_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if m := _DMY_NUMERIC_RE.search(text):
        return _valid_iso_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    if m := _DMY_WORD_RE.search(text):
        month = _MONTHS.get(m.group(2).casefold())
        if month is not None:
            return _valid_iso_date(int(m.group(3)), month, int(m.group(1)))
    if m := _MDY_WORD_RE.search(text):
        month = _MONTHS.get(m.group(1).casefold())
        if month is not None:
            return _valid_iso_date(int(m.group(3)), month, int(m.group(2)))
    return None


def _extract_gender(text: str, *, pending_field: str | None) -> str | None:
    m = _GENDER_RE.search(text)
    if not m:
        return None
    raw = m.group(1).casefold()
    # Require explicit gender context unless pending_field is gender or the word
    # is specifically male/female (avoid false positives on "other" in prose).
    if raw == "other" and pending_field != "gender" and "gender" not in text.casefold():
        return None
    return {"woman": "female", "man": "male"}.get(raw, raw)


def _extract_name(text: str, *, pending_field: str | None) -> str | None:
    for pattern in _NAME_PATTERNS:
        if m := pattern.search(text):
            cleaned = " ".join(m.group(1).strip().rstrip(".,;").split())
            if cleaned and cleaned.casefold() not in _NON_NAME_WORDS:
                return cleaned
    if pending_field == "name":
        cleaned = " ".join(text.strip().rstrip(".,;").split())
        words = cleaned.split()
        if (
            1 <= len(words) <= 4
            and _PLAIN_NAME_RE.match(cleaned)
            and all(w.casefold() not in _NON_NAME_WORDS for w in words)
        ):
            return cleaned
    return None


def extract_conversational_fields(
    text: str, *, pending_field: str | None = None
) -> dict[str, Any]:
    """Extract supported fields conservatively from natural language.

    Returns ``{"fields": dict, "sensitive": bool, "clarification_message": str | None}``.
    """
    clean = text.strip()
    if not clean:
        return {
            "fields": {},
            "sensitive": False,
            "clarification_message": "Please share your application details so I can continue.",
        }

    if contains_restricted_secret(clean) or _SENSITIVE_WORD_RE.search(clean):
        return {
            "fields": {},
            "sensitive": True,
            "clarification_message": None,
        }

    fields: dict[str, str] = {}
    if name := _extract_name(clean, pending_field=pending_field):
        fields["name"] = name
    if dob := _extract_dob(clean):
        fields["dob"] = dob
    if gender := _extract_gender(clean, pending_field=pending_field):
        fields["gender"] = gender

    low = clean.casefold()
    # Father / Mother occupation
    if m := re.search(
        r"\b(?:my\s+)?father(?:'s)?\s+(?:is\s+(?:a|an)\s+|occupation\s*(?:is|:)\s*|works\s+as\s+(?:a|an)\s+)([A-Za-z][A-Za-z ]{1,35}?)(?=\s*(?:,|;|\.|$|\band\b))",
        clean,
        re.IGNORECASE,
    ):
        fields["fatherOccupation"] = " ".join(m.group(1).split()).title()
    if m := re.search(
        r"\b(?:my\s+)?mother(?:'s)?\s+(?:is\s+(?:a|an)\s+|occupation\s*(?:is|:)\s*|works\s+as\s+(?:a|an)\s+)([A-Za-z][A-Za-z ]{1,35}?)(?=\s*(?:,|;|\.|$|\band\b))",
        clean,
        re.IGNORECASE,
    ):
        fields["motherOccupation"] = " ".join(m.group(1).split()).title()

    # Family / earning members count
    if re.search(r"\bfamily\s+members?\b|\bmembers?\s+in\s+(?:my|our)\s+family\b", low):
        if cnt := _parse_small_count(clean):
            fields["familyMembersCount"] = str(cnt)
    if re.search(r"\bearning\s+members?\b", low):
        if cnt := _parse_small_count(clean):
            fields["earningMembersCount"] = str(cnt)

    # Annual family income (e.g. "one lakh twenty thousand rupees")
    if re.search(r"\bincome\b|\blakh\b|\blac\b|\bthousand\b|लाख|ಲಕ್ಷ", low):
        if amt := _parse_indian_amount(clean):
            target_inc_key = (
                pending_field
                if pending_field in ("annualFamilyIncome", "totalAnnualFamilyIncome", "fatherAnnualIncome", "motherAnnualIncome")
                else "annual_family_income"
            )
            fields[target_inc_key] = str(amt)

    # Class 10 / 12 year of passing
    if m := re.search(
        r"(?:10th|tenth|sslc|ssc).*?\b((?:19|20)\d{2})\b",
        low,
    ):
        fields["tenthYearOfPassing"] = m.group(1)
    elif m := re.search(
        r"(?:12th|twelfth|puc|hsc).*?\b((?:19|20)\d{2})\b",
        low,
    ):
        fields["twelfthYearOfPassing"] = m.group(1)

    # Marks obtained out of maximum marks
    if m := re.search(
        r"\b(\d+(?:\.\d+)?)\s*(?:out\s+of|/)\s*(\d+(?:\.\d+)?)\b",
        low,
    ):
        obt, max_m = m.group(1), m.group(2)
        if "12th" in low or "twelfth" in low or (pending_field or "").startswith("twelfth"):
            fields["twelfthMarksObtained"] = obt
            fields["twelfthMaxMarks"] = max_m
        elif "10th" in low or "tenth" in low or (pending_field or "").startswith("tenth"):
            fields["tenthMarksObtained"] = obt
            fields["tenthMaxMarks"] = max_m
        else:
            fields["marks_obtained"] = obt
            fields["maximum_marks"] = max_m

    # Current semester
    if m := re.search(
        r"\b(1st|2nd|3rd|4th|5th|6th|7th|8th|first|second|third|fourth|fifth|sixth|seventh|eighth|[1-8])\s+sem(?:ester)?\b",
        low,
    ):
        if sem := _ORDINAL_SEMESTER.get(m.group(1)):
            fields["currentSemester"] = sem

    # CGPA
    if m := re.search(r"\bcgpa\s*(?:is|:)?\s*(\d+(?:\.\d+)?)\b", low):
        if (pending_field or "").startswith("twelfth") or "12th" in low or "twelfth" in low:
            fields["twelfthGradeOrCgpa"] = m.group(1)
        elif (pending_field or "").startswith("tenth") or "10th" in low or "tenth" in low:
            fields["tenthGradeOrCgpa"] = m.group(1)
        else:
            fields["cgpa"] = m.group(1)

    # Direct answer for an explicit non-sensitive pending_field
    if not fields and pending_field and pending_field not in ("name", "dob", "gender"):
        if not is_sensitive_field_identifier(pending_field):
            cleaned_direct = " ".join(clean.rstrip(".").split())
            if cleaned_direct and len(cleaned_direct) <= 200:
                fields[pending_field] = cleaned_direct

    # Safety filter on extracted keys (allow postal pin_code / *PinCode)
    fields = {
        k: v
        for k, v in fields.items()
        if (
            "pin_code" in k.casefold()
            or k.casefold().endswith("pincode")
            or not is_sensitive_field_identifier(k)
        )
        and v.strip()
    }

    if not fields:
        prompt_by_pending = {
            "name": "I could not read your name clearly. Please reply with your full name (for example: My name is Asha Rao).",
            "dob": "I could not read a valid date of birth. Please share it as DD Month YYYY or YYYY-MM-DD (for example: 23 April 2002).",
            "gender": "Please specify your gender as Male, Female, or Other.",
        }
        return {
            "fields": {},
            "sensitive": False,
            "clarification_message": prompt_by_pending.get(
                pending_field or "",
                "I did not recognize a field value in that message. Please share your name, date of birth, or gender.",
            ),
        }

    return {
        "fields": fields,
        "sensitive": False,
        "clarification_message": None,
    }
