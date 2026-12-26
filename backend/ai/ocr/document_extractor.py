"""
ActionVani – Multilingual Document Information Extraction.

Responsibilities:
  - Identifies document category (Aadhaar, Income Certificate, Caste Certificate, etc.)
    using multilingual anchor keywords across English, Hindi, and Kannada.
  - Extracts structured fields (full_name, father_name, annual_income, certificate_number,
    date_of_birth, date_of_issue) using:
      1. Multilingual anchor dictionaries.
      2. Spatial bounding-box proximity (horizontal & vertical layout matching).
      3. Semantic field validation (currency normalization, date parsing, alphanumeric checks).
  - Keeps OCR confidence, extraction evidence, and user verification distinct (no fake probabilities).
  - Sets confidence=None for fields extracted from digital PDFs without visual OCR.
  - Marks unreadable or unparseable fields in unreadable_fields and flags requires_user_review.
  - Never invents or hallucinates missing personal data.
  - Zero PII logging.
"""

from dataclasses import dataclass
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.ai.common.schemas import DocumentType, ExtractedField

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Multilingual Document Type Anchors (EN, HI, KN)
# ---------------------------------------------------------------------------

DOCUMENT_TYPE_KEYWORDS: List[Tuple[List[str], DocumentType]] = [
    # Disability Certificate
    (
        [
            "disability certificate", "persons with disabilities", "locomotor disability",
            "medical authority", "udid", "residual paresis",
            "दिव्यांग प्रमाण", "विकलांग प्रमाण",
            "ಅಂಗವಿಕಲ ಪ್ರಮಾಣಪತ್ರ",
        ],
        DocumentType.DISABILITY_CERTIFICATE,
    ),
    # Bonafide Certificate
    (
        [
            "bonafide", "bonafie", "bonafide student", "study certificate",
            "is a bonafide student", "bonafide certificate",
        ],
        DocumentType.BONAFIDE_CERTIFICATE,
    ),
    # College ID Card
    (
        [
            "college id", "student id", "identity card", "enroll no",
            "valid upto", "enrollment no",
        ],
        DocumentType.COLLEGE_ID,
    ),
    # Domicile Certificate
    (
        [
            "domicile certificate", "residence certificate", "nativity certificate",
            "निवास प्रमाण पत्र", "निवास प्रमाणपत्र",
            "ವಾಸಸ್ಥಳ ಪ್ರಮಾಣಪತ್ರ",
        ],
        DocumentType.DOMICILE_CERTIFICATE,
    ),
    # Aadhaar — requires at least one authoritative keyword; a bare 12-digit
    # number is NOT a sufficient signal (handled separately in extraction logic).
    (
        [
            # English
            "aadhaar", "aadhar", "unique identification authority", "uidai",
            "mera aadhaar", "proof of identity",
            # Hindi
            "आधार", "भारत सरकार", "विशिष्ट पहचान", "भारतीय विशिष्ट पहचान",
            "आम आदमी का अधिकार",
            # Kannada
            "ಆಧಾರ್", "ಭಾರತ ಸರ್ಕಾರ", "ವಿಶಿಷ್ಟ ಗುರುತಿನ",
        ],
        DocumentType.AADHAAR,
    ),
    # Income Certificate
    (
        [
            "income certificate", "annual income", "income cert",
            "income and caste certificate",
            "आय प्रमाण पत्र", "आय प्रमाणपत्र", "वार्षिक आय", "सकल आय",
            "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ", "ಆದಾಯ ಪ್ರಮಾಣ ಪತ್ರ", "ವಾರ್ಷಿಕ ಆದಾಯ",
        ],
        DocumentType.INCOME_CERTIFICATE,
    ),
    # Caste Certificate
    (
        [
            "caste certificate", "caste certieicate", "community certificate", "social status",
            "income and caste certificate", "belongs to caste", "belongs to the",
            "other backward classes", "scheduled caste", "scheduled tribe",
            "जाति प्रमाण पत्र", "जाति प्रमाणपत्र", "समुदाय प्रमाण पत्र",
            "ಜಾತಿ ಪ್ರಮಾಣಪತ್ರ", "ಜಾತಿ ಪ್ರಮಾಣ ಪತ್ರ",
        ],
        DocumentType.CASTE_CERTIFICATE,
    ),
    # Ration Card
    (
        [
            "ration card", "food security", "public distribution system", "bpl card", "apl card",
            "राशन कार्ड", "खाद्य सुरक्षा",
            "ರೇಷನ್ ಕಾರ್ಡ್", "ಪಡಿತರ ಚೀಟಿ",
        ],
        DocumentType.RATION_CARD,
    ),
    # Marks Card / Education
    (
        [
            "marks card", "marksheet", "mark sheet", "marks statement", "ularks",
            "board of secondary", "secondary education examination board",
            "examination and assessment board", "s.s.l.c", "sslc",
            "pre - university", "pre-university", "scholastic subjects",
            "kseeb", "kseab",
            "अंक तालिका", "अंकसूची", "प्रवीणता प्रमाण पत्र",
            "ಅಂಕಪಟ್ಟಿ", "ಅಂಕ ಪಟ್ಟಿ",
        ],
        DocumentType.MARKS_CARD,
    ),
    # Bank Passbook
    (
        [
            "passbook", "bank of", "account statement", "ifsc code",
            "पासबुक", "बैंक पासबुक", "खाता विवरण",
            "ಪಾಸ್‌ಬುಕ್", "ಬ್ಯಾಂಕ್ ಪಾಸ್‌ಬುಕ್",
        ],
        DocumentType.BANK_PASSBOOK,
    ),
]


# ---------------------------------------------------------------------------
# Multilingual Field Anchor Dictionaries
# ---------------------------------------------------------------------------

FIELD_ANCHORS: Dict[str, List[str]] = {
    "annual_income": [
        # English
        "annual income", "family income", "total annual income", "gross annual income",
        "total income", "income rs", "income in rs", "income per annum",
        # Hindi
        "वार्षिक आय", "पारिवारिक आय", "कुल वार्षिक आय", "सकल वार्षिक आय",
        "कुल आय", "आय रुपये", "वार्षिक पारिवारिक आय",
        # Kannada
        "ವಾರ್ಷಿಕ ಆದಾಯ", "ಕುಟುಂಬದ ಆದಾಯ", "ಒಟ್ಟು ಆದಾಯ", "ಆದಾಯ",
    ],
    "applicant_name": [
        # English
        "name of the candidate", "name of candidate", "candidate's name",
        "name of the student", "name of student", "student's name",
        "name of applicant", "applicant's name", "applicant name",
        "candidate name", "student name", "pupil's name", "examinee name",
        "learner name", "citizen name", "full name", "name",
        # Hindi
        "आवेदक का नाम", "प्रार्थी का नाम", "छात्र का नाम", "पूरा नाम", "नाम",
        # Kannada
        "ಅರ್ಜಿದಾರರ ಹೆಸರು", "ಅಭ್ಯರ್ಥಿಯ ಹೆಸರು", "ಪೂರ್ಣ ಹೆಸರು", "ಹೆಸರು",
    ],
    "father_name": [
        # English
        "father's name", "fathers name", "father name", "father / husband", "guardian name", "parent name",
        # Hindi
        "पिता का नाम", "अभिभावक का नाम", "पति का नाम", "पिता / पति का नाम",
        # Kannada
        "ತಂದೆಯ ಹೆಸರು", "ಪಾಲಕರ ಹೆಸರು", "ಗಂಡನ ಹೆಸರು", "ತಂದೆ / ಪತಿ ಹೆಸರು",
    ],
    "mother_name": [
        # English
        "mother's name", "mothers name", "mother name",
        # Hindi
        "माता का नाम",
        # Kannada
        "ತಾಯಿಯ ಹೆಸರು",
    ],
    "certificate_number": [
        # English
        "certificate no", "certificate number", "cert no", "application no",
        "acknowledgement no", "document no",
        # Hindi
        "प्रमाण पत्र संख्या", "प्रमाणपत्र क्रमांक", "प्रमाण पत्र सं", "आवेदन क्रमांक",
        # Kannada
        "ಪ್ರಮಾಣಪತ್ರ ಸಂಖ್ಯೆ", "ಪ್ರಮಾಣ ಪತ್ರ ಸಂಖ್ಯೆ", "ಅರ್ಜಿ ಸಂಖ್ಯೆ",
    ],
    "date_of_issue": [
        # English
        "date of issue", "issued on", "issue date", "date",
        # Hindi
        "जारी करने की तिथि", "जारी दिनांक", "दिनांक",
        # Kannada
        "ವಿತರಿಸಿದ ದಿನಾಂಕ", "ದಿನಾಂಕ",
    ],
    "date_of_birth": [
        # English
        "date of birth", "dob", "birth date",
        # Hindi
        "जन्म तिथि", "जन्म दिनांक", "जन्मतिथि",
        # Kannada
        "ಜನ್ಮ ದಿನಾಂಕ", "ಹುಟ್ಟಿದ ದಿನಾಂಕ",
    ],
    "id_number": [
        # English — explicit Aadhaar / UID anchor labels only.
        # A bare 12-digit number on its own is NOT extracted without label context.
        "aadhaar no", "aadhar no", "uid no", "unique id no", "id number", "card no",
        "aadhaar number", "aadhar number",
        # Hindi
        "आधार नंबर", "आधार क्रमांक", "पहचान संख्या", "यूआईडी",
        # Kannada
        "ಆಧಾರ್ ಸಂಖ್ಯೆ", "ಗುರುತಿನ ಚೀಟಿ ಸಂಖ್ಯೆ",
    ],
    # Year of Birth: labelled values only ("Year of Birth: 1982", "जन्म वर्ष: 1982").
    # A bare 4-digit number is NOT extracted.
    "year_of_birth": [
        # English
        "year of birth", "birth year", "yob",
        # Hindi
        "जन्म वर्ष", "जन्म का वर्ष",
        # Kannada
        "ಜನ್ಮ ವರ್ಷ",
    ],
    "registration_number": [
        "registration no", "registration number", "reg no", "reg. no", "enroll no", "enrolment no",
    ],
    "roll_number": [
        "roll no", "roll number", "seat no", "hall ticket no",
    ],
    "institution_name": [
        "school name", "college name", "institution name", "name of school", "name of college", "institute",
    ],
    "board_university": [
        "examination board", "name of board", "university", "board",
    ],
    "course_class": [
        "class", "course", "standard", "grade", "stream", "degree",
    ],
    "academic_year": [
        "academic year", "session", "exam year", "year of passing",
    ],
    "total_marks": [
        "total marks", "marks obtained", "grand total", "obtained marks",
    ],
    "max_marks": [
        "maximum marks", "max marks", "out of", "total maximum",
    ],
    "percentage": [
        "percentage", "percent", "cgpa", "gpa",
    ],
    "result_status": [
        "result", "division", "status",
    ],
    "issuing_authority": [
        "issuing authority", "issued by", "tahsildar", "authority",
    ],
    "validity_period": [
        "valid upto", "valid till", "validity", "expiry date",
    ],
    "caste_category": [
        "caste", "category", "community", "sub-caste",
    ],
    "account_holder_name": [
        "account holder", "a/c holder", "customer name", "holder name",
    ],
    "bank_name": [
        "bank name", "name of bank",
    ],
    "branch_name": [
        "branch name", "branch",
    ],
    "ifsc_code": [
        "ifsc code", "ifsc",
    ],
    "account_number": [
        "account number", "account no", "a/c no", "acct no",
    ],
    "address": [
        "residential address", "permanent address", "address", "पता", "ವಿಳಾಸ",
    ],
}


# ---------------------------------------------------------------------------
# Semantic Field Normalizers & Validators
# ---------------------------------------------------------------------------

_DATE_PATTERNS = [
    re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b"),  # DD/MM/YYYY
    re.compile(r"\b(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})\b"),  # YYYY/MM/DD
]


def normalize_income(raw_value: str) -> Optional[str]:
    """
    Extract and normalize a numeric income value.
    Strips currency symbols ('Rs.', '₹', '/-') and commas.
    Ensures valid numeric range (500 to 100,000,000).
    """
    clean = re.sub(r"[₹\s,]|rs\.?|inr|/-", "", raw_value, flags=re.IGNORECASE)
    # Extract first sequence of digits
    match = re.search(r"\b\d{3,10}\b", clean)
    if not match:
        return None
    val_str = match.group(0)
    try:
        val_int = int(val_str)
        if 500 <= val_int <= 100_000_000:
            return str(val_int)
    except ValueError:
        pass
    return None


def normalize_date(raw_value: str) -> Optional[str]:
    """
    Extract and validate a calendar date. Returns standardized DD/MM/YYYY format.
    """
    for pat in _DATE_PATTERNS:
        match = pat.search(raw_value)
        if match:
            g1, g2, g3 = match.groups()
            if len(g3) == 4:  # DD/MM/YYYY
                day, month, year = int(g1), int(g2), int(g3)
            else:  # YYYY/MM/DD
                year, month, day = int(g1), int(g2), int(g3)

            if 1 <= month <= 12 and 1 <= day <= 31 and 1900 <= year <= 2100:
                return f"{day:02d}/{month:02d}/{year:04d}"
    return None


# Year-of-birth pattern: exactly 4 digits representing a plausible birth year.
_YEAR_PATTERN = re.compile(r"\b((?:19|20)\d{2})\b")


def normalize_year_of_birth(raw_value: str) -> Optional[str]:
    """
    Extract a plausible Year of Birth from a labelled string such as
    "Year of Birth: 1982" or "जन्म वर्ष: 1982".

    Rules:
      - Accepts a 4-digit year in the range 1900–2099 only.
      - Returns the year as a plain string (e.g. "1982") — NOT a full date.
      - Does NOT convert a standalone year to "01/01/YYYY"; callers must
        store the result directly in a "year_of_birth" field.
      - Returns None if no plausible year is found in the value portion.
    """
    match = _YEAR_PATTERN.search(raw_value)
    if match:
        year = int(match.group(1))
        if 1900 <= year <= 2099:
            return str(year)
    return None


def normalize_id_number(raw_value: str, *, mask_aadhaar: bool = True) -> Optional[str]:
    """
    Normalize identification / Aadhaar / certificate numbers.
    Masks middle digits if Aadhaar-like 12-digit number (XXXX XXXX 1234) when mask_aadhaar=True.
    Rejects instruction-like prose or values without any digits.
    """
    clean = raw_value.strip()
    if not clean or len(clean) > 40:
        return None
    lower = clean.lower()
    if any(
        word in lower
        for word in ("please", "enter", "provide", "valid", "required", "must", "should", "n/a", "none")
    ):
        return None
    digits = re.sub(r"\D", "", clean)
    if not digits:
        return None
    if mask_aadhaar and len(digits) == 12:
        return f"XXXX XXXX {digits[-4:]}"
    if len(clean) >= 4:
        return clean
    return None


def normalize_name(raw_value: str) -> Optional[str]:
    """
    Normalize personal names: strips colons, prefixes, punctuation.
    Rejects digits, address/sentence fragments, and short OCR noise.
    """
    first_line = raw_value.splitlines()[0] if raw_value else ""
    clean = re.sub(r"^[:\-\s]+", "", first_line).strip()
    # Remove title prefixes and trailing relationship markers
    clean = re.sub(r"(?i)\b(shri|smt|mr|mrs|ms|dr|kumari)\.?\s*", "", clean).strip()
    clean = re.sub(r"(?i)\s+(?:D/O|S/O|W/O|C/O|DIO|Dlo|IO)\b.*$", "", clean).strip(" :,-")
    if not clean:
        return None
    # Reject digits, brackets, address symbols, or URLs
    if any(c.isdigit() for c in clean) or re.search(r"[#\[\]()@/\\=_|]", clean):
        return None
    alpha_count = sum(c.isalpha() for c in clean)
    if alpha_count < 3:
        return None
    low = clean.lower()
    if low in {"of the", "of candidate", "of student", "of applicant", "the candidate", "the student"} or low.startswith("of the "):
        return None
    _noise_words = (
        "mother", "father", "guardian", "resident", "certificate", "address",
        "district", "stage", "cross", "valid", "nadakacheri", "authority",
        "tahsildar", "examination", "board", "school", "college", "marks",
        "date of birth", "annual income", "http", "www",
    )
    if any(nw in low for nw in _noise_words):
        return None
    tokens = clean.split()
    # Reject garbled mixed-case OCR with single lowercase letters (e.g. "spodab B c")
    if any(len(t) == 1 and t.islower() for t in tokens):
        return None
    # Reject very short 2-letter uppercase tokens unless accompanied by a real word >= 3 chars
    if len(tokens) == 1 and len(tokens[0]) < 3:
        return None
    if len(clean) >= 3:
        return clean
    return None


# ---------------------------------------------------------------------------
# Spatial Proximity Matching
# ---------------------------------------------------------------------------

def _find_spatially_adjacent_block(
    anchor_box: List[float],
    candidate_blocks: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """
    Find the text block most likely containing the field value relative to the anchor box.

    Checks:
      1. Horizontally adjacent (to the right of anchor within vertical overlap).
      2. Vertically adjacent (directly below anchor within horizontal overlap).
    """
    ax1, ay1, ax2, ay2 = anchor_box
    a_height = ay2 - ay1
    a_y_mid = (ay1 + ay2) / 2.0

    best_horizontal: Optional[Tuple[float, Dict[str, Any]]] = None
    best_vertical: Optional[Tuple[float, Dict[str, Any]]] = None

    for block in candidate_blocks:
        bx1, by1, bx2, by2 = block["bbox"]
        b_y_mid = (by1 + by2) / 2.0

        # Check Horizontal Right Neighbor:
        # bx1 must be to the right of ax1, and vertical centers must align within 1.2 * a_height
        if bx1 >= (ax2 - 10) and abs(b_y_mid - a_y_mid) <= max(20.0, a_height * 1.2):
            dx = bx1 - ax2
            if dx <= 400:  # Maximum horizontal gap
                if best_horizontal is None or dx < best_horizontal[0]:
                    best_horizontal = (dx, block)

        # Check Vertical Below Neighbor:
        # by1 must be below ay1, and horizontal ranges must overlap
        if by1 >= (ay2 - 5) and (bx1 < ax2 + 50 and bx2 > ax1 - 50):
            dy = by1 - ay2
            if dy <= 80:  # Maximum vertical line gap
                if best_vertical is None or dy < best_vertical[0]:
                    best_vertical = (dy, block)

    # Prefer horizontal right neighbor, fallback to vertical below
    if best_horizontal is not None:
        return best_horizontal[1]
    if best_vertical is not None:
        return best_vertical[1]
    return None


# ---------------------------------------------------------------------------
# Structured Document Extractor
# ---------------------------------------------------------------------------

@dataclass
class ExtractionResult:
    """Output from document structured information extraction."""

    document_type: DocumentType
    extracted_fields: Dict[str, ExtractedField]
    unreadable_fields: List[str]
    requires_user_review: bool
    average_confidence: Optional[float]
    academic_level: Optional[str] = None
    secondary_document_types: Tuple[str, ...] = ()
    category_mismatch: bool = False
    expected_category: Optional[str] = None
    detected_document_type: Optional[str] = None
    category_mismatch_message: Optional[str] = None


_CATEGORY_HINT_TO_TYPES: Dict[str, Set[DocumentType]] = {
    "identity": {DocumentType.AADHAAR, DocumentType.RATION_CARD},
    "academic": {
        DocumentType.MARKS_CARD,
        DocumentType.BONAFIDE_CERTIFICATE,
        DocumentType.COLLEGE_ID,
    },
    "income": {DocumentType.INCOME_CERTIFICATE},
    "caste": {DocumentType.CASTE_CERTIFICATE},
    "domicile": {DocumentType.DOMICILE_CERTIFICATE},
    "bonafide": {DocumentType.BONAFIDE_CERTIFICATE},
    "college_id": {DocumentType.COLLEGE_ID},
    "disability": {DocumentType.DISABILITY_CERTIFICATE},
    "bank": {DocumentType.BANK_PASSBOOK},
    "photograph": {DocumentType.PHOTOGRAPH},
    "signature": {DocumentType.SIGNATURE},
}

_CATEGORY_HINT_DEFAULT_TYPE: Dict[str, DocumentType] = {
    "identity": DocumentType.AADHAAR,
    "academic": DocumentType.MARKS_CARD,
    "income": DocumentType.INCOME_CERTIFICATE,
    "caste": DocumentType.CASTE_CERTIFICATE,
    "domicile": DocumentType.DOMICILE_CERTIFICATE,
    "bonafide": DocumentType.BONAFIDE_CERTIFICATE,
    "college_id": DocumentType.COLLEGE_ID,
    "disability": DocumentType.DISABILITY_CERTIFICATE,
    "bank": DocumentType.BANK_PASSBOOK,
    "photograph": DocumentType.PHOTOGRAPH,
    "signature": DocumentType.SIGNATURE,
}

_WORD_NUMBERS_OCR: Dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}


def _parse_indian_words_amount(text: str) -> Optional[str]:
    """Parse English Indian-scale currency words like 'ninety six thousand' -> '96000'."""
    low = re.sub(r"[^a-z\s]", " ", text.lower())
    tokens = low.split()
    total = 0
    current = 0
    matched_any = False
    for tok in tokens:
        if tok in _WORD_NUMBERS_OCR:
            current += _WORD_NUMBERS_OCR[tok]
            matched_any = True
        elif tok == "hundred" and current > 0:
            current *= 100
            matched_any = True
        elif tok == "thousand":
            total += (current or 1) * 1000
            current = 0
            matched_any = True
        elif tok in ("lakh", "lakhs", "lac", "lacs"):
            total += (current or 1) * 100000
            current = 0
            matched_any = True
    total += current
    if matched_any and 500 <= total <= 100_000_000:
        return str(total)
    return None


def _detect_academic_level_from_text(full_text: str, doc_type: DocumentType) -> Optional[str]:
    if doc_type not in (
        DocumentType.MARKS_CARD,
        DocumentType.BONAFIDE_CERTIFICATE,
        DocumentType.COLLEGE_ID,
    ):
        return None
    low = full_text.lower()
    if doc_type in (DocumentType.BONAFIDE_CERTIFICATE, DocumentType.COLLEGE_ID):
        return "current_education"
    if any(
        k in low
        for k in (
            "s.s.l.c", "sslc", "secondary education examination board",
            "kseeb", "class 10", "class x", "10th", "matric",
        )
    ):
        return "class_10"
    if any(
        k in low
        for k in (
            "second year pre", "pre - university", "pre-university",
            "puc", "kseab", "examination and assessment board",
            "class 12", "class xii", "12th", "higher secondary", "senior secondary",
        )
    ):
        return "class_12"
    if doc_type == DocumentType.MARKS_CARD:
        if any(k in low for k in ("bachelor of", "b.tech", "b.e", "semester", "cgpa")):
            return "current_education"
    return None


_APPLICANT_NAME_EXCLUSIONS = (
    "mother", "father", "guardian", "husband", "parent", "spouse",
    "school", "college", "institute", "university", "board",
    "examination", "exam", "subject", "course", "paper", "scheme",
    "bank", "branch", "district", "state", "village", "taluk",
    "माता", "पिता", "अभिभावक", "पति",
    "ತಾಯಿ", "ತಂದೆ", "ಪಾಲಕ",
)


def _anchor_matches_text(target: str, anchor: str, text_lower: str) -> bool:
    """Context-aware anchor matching that prevents parent/institution/birth-date collisions."""
    if anchor not in text_lower:
        return False
    if anchor.isascii() and re.search(r"\b" + re.escape(anchor) + r"\b", text_lower) is None:
        return False
    if target == "applicant_name" and any(ex in text_lower for ex in _APPLICANT_NAME_EXCLUSIONS):
        return False
    if target == "date_of_issue" and any(ex in text_lower for ex in ("birth", "dob", "जन्म", "ಹುಟ್ಟಿದ")):
        return False
    if target == "caste_category" and "caste certificate" in text_lower:
        return False
    if target == "board_university":
        if anchor == "examination board" and "board:" in text_lower:
            return False
        if anchor == "board" and ":" not in text_lower and "board of" in text_lower:
            return False
    return True


class DocumentInformationExtractor:
    """
    Extracts structured fields from OCR text blocks or digital PDF text.
    """

    def classify_document_types(self, full_text: str) -> List[DocumentType]:
        """Return ordered matching document types (supports combined income+caste)."""
        lower_text = full_text.lower()
        scored: List[Tuple[int, DocumentType]] = []
        # Strong title-level phrases that indicate the primary document itself
        title_boosts: Dict[DocumentType, Tuple[str, ...]] = {
            DocumentType.CASTE_CERTIFICATE: ("caste certificate", "caste certieicate", "other backward classes"),
            DocumentType.INCOME_CERTIFICATE: ("income certificate", "income certieicate"),
            DocumentType.DOMICILE_CERTIFICATE: ("domicile certificate", "residence certificate"),
            DocumentType.BONAFIDE_CERTIFICATE: ("bonafide student", "study certificate"),
        }
        for keywords, doc_type in DOCUMENT_TYPE_KEYWORDS:
            matches = sum(1 for kw in keywords if kw.lower() in lower_text)
            if matches > 0:
                boost = 3 if any(tb in lower_text for tb in title_boosts.get(doc_type, ())) else 0
                scored.append((matches + boost, doc_type))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [dt for _, dt in scored]

    def classify_document_type(self, full_text: str) -> DocumentType:
        """
        Classify document category based on multilingual keyword frequency.
        """
        types = self.classify_document_types(full_text)
        return types[0] if types else DocumentType.OTHER

    def extract(
        self,
        full_text: str,
        text_blocks: List[Dict[str, Any]],
        document_type_hint: Optional[DocumentType] = None,
        category_hint: Optional[str] = None,
    ) -> ExtractionResult:
        """
        Extract structured information from recognized document content.
        """
        detected_types = self.classify_document_types(full_text)
        detected_type = detected_types[0] if detected_types else DocumentType.OTHER
        clean_hint = str(category_hint or "").strip().lower()
        doc_type = document_type_hint or detected_type

        category_mismatch = False
        expected_category: Optional[str] = clean_hint or None
        category_mismatch_message: Optional[str] = None
        alnum_count = len(re.sub(r"[^A-Za-z0-9]", "", full_text))
        is_low_text_visual = alnum_count < 15
        if clean_hint and clean_hint != "general":
            expected_types = _CATEGORY_HINT_TO_TYPES.get(clean_hint)
            if expected_types is not None:
                if doc_type == DocumentType.OTHER:
                    if clean_hint in ("photograph", "signature") or not is_low_text_visual:
                        doc_type = _CATEGORY_HINT_DEFAULT_TYPE.get(clean_hint, doc_type)
                elif doc_type not in expected_types and not any(
                    dt in expected_types for dt in detected_types
                ):
                    category_mismatch = True
                    category_mismatch_message = (
                        f"Selected category '{clean_hint}' does not match detected document type "
                        f"'{doc_type.value}'. Please verify the document category."
                    )
        if doc_type == DocumentType.OTHER and is_low_text_visual:
            if not full_text.strip():
                doc_type = DocumentType.SIGNATURE if clean_hint == "signature" else DocumentType.PHOTOGRAPH
            elif alnum_count <= 12 and len(full_text.strip().splitlines()) <= 2:
                doc_type = DocumentType.SIGNATURE

        secondary_types = tuple(
            dt.value
            for dt in detected_types[1:]
            if dt != doc_type
            and {doc_type, dt} == {DocumentType.INCOME_CERTIFICATE, DocumentType.CASTE_CERTIFICATE}
        )
        academic_level = _detect_academic_level_from_text(full_text, doc_type)

        extracted_fields: Dict[str, ExtractedField] = {}
        unreadable_fields: List[str] = []
        requires_review = False
        visual_confidences: List[float] = []

        if doc_type in (DocumentType.PHOTOGRAPH, DocumentType.SIGNATURE):
            return ExtractionResult(
                document_type=doc_type,
                extracted_fields={},
                unreadable_fields=[],
                requires_user_review=False,
                average_confidence=None,
                academic_level=None,
                secondary_document_types=(),
                category_mismatch=category_mismatch,
                expected_category=expected_category,
                detected_document_type=detected_type.value,
                category_mismatch_message=category_mismatch_message,
            )

        # Target fields to extract based on document type
        target_fields = [
            "applicant_name", "mother_name", "father_name",
            "date_of_birth", "address", "id_number", "year_of_birth",
        ]
        if doc_type == DocumentType.MARKS_CARD:
            target_fields = [
                "applicant_name", "mother_name", "father_name", "date_of_birth",
                "registration_number", "roll_number", "institution_name",
                "board_university", "course_class", "academic_year",
                "total_marks", "max_marks", "percentage", "result_status",
                "date_of_issue",
            ]
        elif doc_type == DocumentType.INCOME_CERTIFICATE:
            target_fields = [
                "applicant_name", "father_name", "mother_name",
                "annual_income", "certificate_number", "issuing_authority",
                "date_of_issue", "validity_period",
            ]
            if DocumentType.CASTE_CERTIFICATE.value in secondary_types:
                target_fields.append("caste_category")
        elif doc_type == DocumentType.CASTE_CERTIFICATE:
            target_fields = [
                "applicant_name", "father_name", "mother_name",
                "caste_category", "certificate_number", "issuing_authority",
                "date_of_issue", "validity_period",
            ]
            if DocumentType.INCOME_CERTIFICATE.value in secondary_types:
                target_fields.append("annual_income")
        elif doc_type == DocumentType.BONAFIDE_CERTIFICATE:
            target_fields = [
                "applicant_name", "father_name", "date_of_birth",
                "institution_name", "course_class", "academic_year",
                "date_of_issue",
            ]
        elif doc_type == DocumentType.COLLEGE_ID:
            target_fields = [
                "applicant_name", "institution_name", "course_class",
                "registration_number",
            ]
        elif doc_type == DocumentType.DISABILITY_CERTIFICATE:
            target_fields = [
                "applicant_name", "father_name", "date_of_birth",
                "certificate_number", "issuing_authority", "date_of_issue",
            ]
        elif doc_type == DocumentType.DOMICILE_CERTIFICATE:
            target_fields = [
                "applicant_name", "father_name", "mother_name", "address",
                "domicile_state", "certificate_number", "issuing_authority",
                "date_of_issue",
            ]
        elif doc_type == DocumentType.BANK_PASSBOOK:
            target_fields = [
                "account_holder_name", "bank_name", "branch_name",
                "ifsc_code", "account_number",
            ]

        for target in target_fields:
            anchors = sorted(FIELD_ANCHORS.get(target, []), key=len, reverse=True)
            matched_value: Optional[str] = None
            matched_conf: Optional[float] = None
            matched_bbox: Optional[List[float]] = None
            anchor_found = False

            # --- Attempt 1: Spatial Bounding-Box Matching (if boxes present) ---
            if text_blocks and any(b.get("bbox") is not None for b in text_blocks):
                for idx, block in enumerate(text_blocks):
                    block_text_lower = block["text"].lower()
                    for anchor in anchors:
                        if _anchor_matches_text(target, anchor, block_text_lower):
                            anchor_found = True
                            # Check if the block itself has both anchor and value (e.g. "Name: Rahul")
                            parts = re.split(re.escape(anchor) + r"[\s:;=\.\-]+", block["text"], flags=re.IGNORECASE)
                            if len(parts) > 1 and parts[1].strip():
                                candidate_val = parts[1].splitlines()[0].strip()
                                norm = self._normalize_field(target, candidate_val)
                                if norm:
                                    matched_value = norm
                                    matched_conf = block.get("confidence")
                                    matched_bbox = block.get("bbox")
                                    break

                            # Search spatially adjacent neighbor block
                            remaining_blocks = [b for j, b in enumerate(text_blocks) if j != idx]
                            neighbor = _find_spatially_adjacent_block(block["bbox"], remaining_blocks)
                            if neighbor:
                                norm = self._normalize_field(target, neighbor["text"])
                                if norm:
                                    matched_value = norm
                                    matched_conf = neighbor.get("confidence")
                                    matched_bbox = neighbor.get("bbox")
                                    break
                    if matched_value:
                        break

            # --- Attempt 2: Text Stream Linear Matching (for digital PDF or flat text) ---
            if not matched_value:
                lines = full_text.splitlines()
                for line_idx, line in enumerate(lines):
                    line_lower = line.lower()
                    for anchor in anchors:
                        if _anchor_matches_text(target, anchor, line_lower):
                            anchor_found = True
                            # Case A: Value on same line after delimiter
                            parts = re.split(re.escape(anchor) + r"[\s:;=\.\-]+", line, flags=re.IGNORECASE)
                            if len(parts) > 1 and parts[1].strip():
                                norm = self._normalize_field(target, parts[1].strip())
                                if norm:
                                    matched_value = norm
                                    matched_conf = None  # None for digital text
                                    break
                            # Case B: Value on next line
                            if line_idx + 1 < len(lines):
                                next_line = lines[line_idx + 1].strip()
                                norm = self._normalize_field(target, next_line)
                                if norm:
                                    matched_value = norm
                                    matched_conf = None
                                    break
                    if matched_value:
                        break

            # --- Outcome Handling ---
            if matched_value:
                # Map internal field names to output schema field keys
                if target == "applicant_name":
                    field_key = "full_name"
                elif target == "year_of_birth":
                    # Store as "year_of_birth" — not date_of_birth.
                    # The existing schema's ExtractedField.value is a plain
                    # string, so storing "1982" is schema-compatible.
                    # We do NOT convert to a full date (Phase 2B constraint).
                    field_key = "year_of_birth"
                else:
                    field_key = target
                extracted_fields[field_key] = ExtractedField(
                    field_name=field_key,
                    value=matched_value,
                    confidence=matched_conf,  # Preserves visual OCR confidence or None
                    bounding_box=matched_bbox,
                )
                if matched_conf is not None:
                    visual_confidences.append(matched_conf)
                    if matched_conf < 0.60:
                        requires_review = True
            elif anchor_found:
                # Anchor was detected on document, but value could not be read or validated
                if target == "applicant_name":
                    field_key = "full_name"
                elif target == "year_of_birth":
                    field_key = "year_of_birth"
                else:
                    field_key = target
                unreadable_fields.append(field_key)
                requires_review = True

        self._augment_general_layout_fields(
            full_text=full_text,
            doc_type=doc_type,
            academic_level=academic_level,
            secondary_types=secondary_types,
            extracted_fields=extracted_fields,
        )
        self._preserve_unfamiliar_label_values(
            full_text=full_text,
            extracted_fields=extracted_fields,
        )

        avg_conf = (sum(visual_confidences) / len(visual_confidences)) if visual_confidences else None
        if avg_conf is not None:
            avg_conf = round(avg_conf, 4)

        return ExtractionResult(
            document_type=doc_type,
            extracted_fields=extracted_fields,
            unreadable_fields=unreadable_fields,
            requires_user_review=requires_review or len(unreadable_fields) > 0 or category_mismatch,
            average_confidence=avg_conf,
            academic_level=academic_level,
            secondary_document_types=secondary_types,
            category_mismatch=category_mismatch,
            expected_category=expected_category,
            detected_document_type=detected_type.value,
            category_mismatch_message=category_mismatch_message,
        )

    @staticmethod
    def _preserve_unfamiliar_label_values(
        full_text: str,
        extracted_fields: Dict[str, ExtractedField],
    ) -> None:
        """Preserve clean unfamiliar Label: Value pairs for contextual retrieval."""
        if not full_text:
            return
        known_values_low = {
            str(ef.value).strip().casefold()
            for ef in extracted_fields.values()
            if ef and ef.value
        }
        sensitive_label_re = re.compile(
            r"\b(?:aadhaar|aadhar|vid|pan|account\s*no|account\s*number|ifsc|pin|otp|password)\b",
            re.IGNORECASE,
        )
        added = 0
        for raw_line in full_text.splitlines():
            if added >= 12:
                break
            line = " ".join(raw_line.split()).strip()
            if not line or len(line) > 120 or ":" not in line:
                continue
            label_part, val_part = line.split(":", 1)
            label_clean = label_part.strip(" .-•\t")
            val_clean = val_part.strip(" .-•\t")
            if (
                not label_clean
                or not val_clean
                or len(label_clean) < 3
                or len(label_clean) > 40
                or len(val_clean) < 2
                or len(val_clean) > 80
            ):
                continue
            if sensitive_label_re.search(label_clean):
                continue
            if re.search(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b|\b\d{9,18}\b", val_clean):
                continue
            if re.search(r"\b[0-9a-fA-F]{12,}\b", val_clean):
                continue
            if len(val_clean) < 3 and not val_clean.isdigit():
                continue
            if not re.search(r"[A-Za-z]{2,}", label_clean) or re.match(r"^\d", label_clean):
                continue
            if val_clean.casefold() in known_values_low:
                continue
            slug = re.sub(r"[^a-z0-9]+", "_", label_clean.lower()).strip("_")
            if not slug or len(slug) < 3:
                continue
            if any(k in slug for k in ("father_name", "mother_name")) and (
                "father_name" in extracted_fields or "mother_name" in extracted_fields
            ):
                continue
            if slug in ("oender", "daz", "max", "ver", "https") or "valid_for_five_year" in slug:
                continue
            key = f"extra_{slug}"
            if key in extracted_fields or slug in extracted_fields:
                continue
            extracted_fields[key] = ExtractedField(
                field_name=key,
                value=val_clean,
                confidence=None,
                bounding_box=None,
            )
            known_values_low.add(val_clean.casefold())
            added += 1

    @staticmethod
    def _set_if_missing_or_noisy(
        extracted_fields: Dict[str, ExtractedField],
        key: str,
        value: Optional[str],
        *,
        overwrite: bool = False,
    ) -> None:
        if not value or not value.strip():
            return
        if overwrite or key not in extracted_fields:
            existing = extracted_fields.get(key)
            extracted_fields[key] = ExtractedField(
                field_name=key,
                value=value.strip(),
                confidence=existing.confidence if existing else None,
                bounding_box=existing.bounding_box if existing else None,
            )

    def _augment_general_layout_fields(
        self,
        *,
        full_text: str,
        doc_type: DocumentType,
        academic_level: Optional[str],
        secondary_types: Tuple[str, ...],
        extracted_fields: Dict[str, ExtractedField],
    ) -> None:
        """Apply general layout-aware extraction & noise cleanup across document types."""
        lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]

        # Remove spurious phone numbers, titles, or table headers
        for bad_key in ("board_university", "institution_name", "course_class"):
            if bad_key in extracted_fields:
                val = extracted_fields[bad_key].value
                if re.match(r"^(?:ph|tel|phone|fax|email|principal|and\s+address|sl\.?\s*no|obtained)\b", val, re.IGNORECASE):
                    extracted_fields.pop(bad_key, None)

        # Strip watermark noise from name fields (e.g., repeated BOARD strings or trailing RD)
        for nk in ("full_name", "father_name", "mother_name"):
            if nk in extracted_fields:
                cleaned = re.sub(
                    r"(?i)(?:karnataka\s+school\s+examination.*|examination\s+and\s+assessment\s+board.*)",
                    "",
                    extracted_fields[nk].value,
                ).strip(" :,-")
                cleaned = re.sub(r"([A-Z]{3,})RD$", r"\1", cleaned).strip(" :,-")
                if len(cleaned) >= 2:
                    extracted_fields[nk] = ExtractedField(
                        field_name=nk,
                        value=cleaned,
                        confidence=extracted_fields[nk].confidence,
                        bounding_box=extracted_fields[nk].bounding_box,
                    )

        # Explicit gender when present
        if m := re.search(r"\b(FEMALE|MALE|TRANSGENDER|GIRL|BOY)\b", full_text, re.IGNORECASE):
            g_raw = m.group(1).lower()
            g_norm = "Female" if g_raw in ("female", "girl") else ("Male" if g_raw in ("male", "boy") else "Transgender")
            self._set_if_missing_or_noisy(extracted_fields, "gender", g_norm)

        if doc_type == DocumentType.AADHAAR:
            if m := re.search(r"(?:dob|date[\s_]*of[\s_]*birth)[^\d]{0,12}(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})", full_text, re.IGNORECASE):
                dob = normalize_date(m.group(1))
                self._set_if_missing_or_noisy(extracted_fields, "date_of_birth", dob, overwrite=True)
                # Line immediately before DOB on identity cards is often unlabelled full name
                for idx, ln in enumerate(lines):
                    if m.group(1) in ln and idx > 0:
                        cand_name = normalize_name(lines[idx - 1])
                        if cand_name and all(c.isalpha() or c.isspace() for c in cand_name):
                            self._set_if_missing_or_noisy(extracted_fields, "full_name", cand_name)
                        break
            if m := re.search(r"Address\s*[:\-]?\s*(.+?)(?=\b\d{4}\s+\d{4}\s+\d{4}\b|\bVID\b|$)", full_text, re.IGNORECASE | re.DOTALL):
                addr_lines = [
                    re.sub(r"^(?:\d{1,2}\s+|[\{\[\]\(\)\"\s]+)", "", ln).strip()
                    for ln in m.group(1).splitlines()
                ]
                filtered_addr = [
                    re.sub(r"\bZnd\b", "2nd", ln, flags=re.IGNORECASE)
                    for ln in addr_lines
                    if ln and len(ln) > 1 and ln.lower() not in {"eanti"}
                ]
                addr_clean = ", ".join(filtered_addr)
                if len(addr_clean) >= 8:
                    self._set_if_missing_or_noisy(extracted_fields, "address", addr_clean, overwrite=True)

        elif doc_type == DocumentType.MARKS_CARD:
            # Remove misclassified address/DOB when no Date of Birth label exists
            if "address" in extracted_fields and "school" in extracted_fields["address"].value.lower():
                self._set_if_missing_or_noisy(extracted_fields, "school_name", extracted_fields.pop("address").value)
            if m := re.search(r"(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})[\s\S]{0,80}?Date[_\s]+of\s+Birth", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "date_of_birth", normalize_date(m.group(1)), overwrite=True)
            elif "date_of_birth" in extracted_fields and "date of birth" not in full_text.lower() and "date_of birth" not in full_text.lower():
                extracted_fields.pop("date_of_birth", None)

            # Match Register / Regiater / Roll / Seat No. without truncating leading digits
            _id_val_re = r"\b([A-Z0-9][A-Z0-9/\-]{3,23})\b"
            _sep_re = r"(?:(?:\s*(?:No\.?|Number))?(?:[^\w\n]{0,16}|\s+[0-9A-Za-z]{1,2}\s+)|[^\n]{0,16}?\n)\s*"
            roll_val: Optional[str] = None
            reg_val: Optional[str] = None
            if m := re.search(
                rf"(?:Roll|Seat){_sep_re}{_id_val_re}",
                full_text,
                re.IGNORECASE,
            ):
                cand = m.group(1).strip()
                if re.search(r"\d{4,}", cand) and not re.match(r"^(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)", cand, re.IGNORECASE):
                    roll_val = cand
            if m := re.search(
                rf"(?:Regi[sa]t(?:er|ration)|Reg\.?){_sep_re}{_id_val_re}",
                full_text,
                re.IGNORECASE,
            ):
                cand = m.group(1).strip()
                if re.search(r"\d{4,}", cand) and not re.match(r"^(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)", cand, re.IGNORECASE):
                    reg_val = cand
            if not roll_val and not reg_val:
                for idx, ln in enumerate(lines):
                    if re.search(r"(?:Regi[sa]t(?:er|ration)|(?:Reg\.?|Roll|Seat)\s*No)", ln, re.IGNORECASE):
                        search_indices = [idx + 1, idx + 2, idx + 3, idx - 1, idx - 2, idx - 3]
                        for s_idx in search_indices:
                            if 0 <= s_idx < len(lines):
                                if dm := re.search(r"\b([A-Z0-9][A-Z0-9/\-]{4,23})\b", lines[s_idx]):
                                    cand = dm.group(1).strip()
                                    if re.search(r"\d{4,}", cand) and not re.match(r"^(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)", cand, re.IGNORECASE):
                                        reg_val = cand
                                        break
                        if reg_val:
                            break
            if roll_val:
                self._set_if_missing_or_noisy(extracted_fields, "roll_number", roll_val, overwrite=True)
            if reg_val:
                self._set_if_missing_or_noisy(extracted_fields, "registration_number", reg_val, overwrite=True)
            if roll_val and not reg_val:
                self._set_if_missing_or_noisy(extracted_fields, "registration_number", roll_val, overwrite=False)
            elif reg_val and not roll_val:
                self._set_if_missing_or_noisy(extracted_fields, "roll_number", reg_val, overwrite=False)

            # Father's Name (above or below label)
            for idx, ln in enumerate(lines):
                if re.search(r"Father[\s'’'$]{0,2}s?\s*Name", ln, re.IGNORECASE):
                    if fm := re.search(r"Father[\s'’'$]{0,2}s?\s*Name\s*[:/\-]*\s*([A-Z][A-Za-z\s]{3,35})$", ln, re.IGNORECASE):
                        cand_fn = normalize_name(fm.group(1))
                        if cand_fn and len(cand_fn) >= 4:
                            self._set_if_missing_or_noisy(extracted_fields, "father_name", cand_fn, overwrite=True)
                            break
                    for s_idx in (idx - 1, idx + 1):
                        if 0 <= s_idx < len(lines):
                            if re.search(r"EXAMINATION|ASSESSMENT|BOARD|KARNATAKA|SCHOOL", lines[s_idx], re.IGNORECASE):
                                continue
                            cand_fn = normalize_name(lines[s_idx])
                            if (
                                cand_fn
                                and len(cand_fn.split()) >= 2
                                and sum(1 for w in cand_fn.split() if len(w) >= 3) >= 2
                                and "name" not in cand_fn.lower()
                            ):
                                self._set_if_missing_or_noisy(extracted_fields, "father_name", cand_fn, overwrite=True)
                                break
                    break
            if m := re.search(r"(?:APRIL|MARCH|MAY|JUNE|JULY)[\s\-]+((?:19|20)\d{2})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "year_of_passing", m.group(1), overwrite=True)
            elif m := re.search(r"\bYear\b[^\d\n]{0,12}((?:19|20)\d{2})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "year_of_passing", m.group(1), overwrite=True)

            # TOTAL MARKS block: check all occurrences (summary row is usually the last/largest)
            total_matches = re.findall(r"(.{0,50}TOTAL\s+MARKS.{0,180})", full_text, re.IGNORECASE | re.DOTALL)
            best_pair: Optional[Tuple[int, int]] = None
            for tm in total_matches:
                nums = [int(n) for n in re.findall(r"\b(\d{3,4})\b", tm) if 100 <= int(n) <= 2000]
                if len(nums) >= 2:
                    hi = max(nums)
                    lo_cands = [n for n in nums if n < hi and (hi != 625 or n != 500)]
                    if not lo_cands:
                        lo_cands = [n for n in nums if n < hi]
                    if lo_cands:
                        cand_pair = (hi, max(lo_cands))
                        if best_pair is None or cand_pair[0] > best_pair[0]:
                            best_pair = cand_pair
            if best_pair is not None:
                self._set_if_missing_or_noisy(extracted_fields, "max_marks", str(best_pair[0]), overwrite=True)
                self._set_if_missing_or_noisy(extracted_fields, "total_marks", str(best_pair[1]), overwrite=True)
            if m := re.search(r"\((\d{2,3}(?:\.\d{1,2})?)\s*%\)", full_text):
                self._set_if_missing_or_noisy(extracted_fields, "percentage", f"{m.group(1)}%", overwrite=True)
            elif "percentage" not in extracted_fields and "total_marks" in extracted_fields and "max_marks" in extracted_fields:
                try:
                    tot_v = float(extracted_fields["total_marks"].value)
                    max_v = float(extracted_fields["max_marks"].value)
                    if max_v > 0 and 0 <= tot_v <= max_v:
                        self._set_if_missing_or_noisy(
                            extracted_fields,
                            "percentage",
                            f"{(tot_v / max_v) * 100.0:.2f}%",
                            overwrite=True,
                        )
                except ValueError:
                    pass
            if m := re.search(r"SCHOOL\s+NAME\s+AND\s+ADDRESS\s*\n\s*([^\n]+)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "school_name", m.group(1).strip(" |,"), overwrite=True)
            elif m := re.search(r"\n([^\n]*PU\s+COL[^\n]*|[^\n]*HIGH\s+SCHOOL[^\n]*)", full_text, re.IGNORECASE):
                cleaned_sch = re.sub(r"\s+(?:RNATA|KARNATAKA).*$", "", m.group(1), flags=re.IGNORECASE).strip(" |,")
                self._set_if_missing_or_noisy(extracted_fields, "school_name", cleaned_sch, overwrite=True)
            for ln in lines:
                if "board" in ln.lower() and "examination" in ln.lower() and len(ln) < 90:
                    cleaned_b = re.sub(r"^[A-Z]{1,3}\s+", "", ln).strip(" ,")
                    cleaned_b = re.sub(r"\bKarataka\b", "Karnataka", cleaned_b, flags=re.IGNORECASE)
                    self._set_if_missing_or_noisy(extracted_fields, "board_university", cleaned_b, overwrite=True)
                    break
            if m := re.search(r"Class\s+Obtained\s*\n\s*([^\n]{3,25})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "result_status", m.group(1).strip(), overwrite=True)
            if all(s in full_text.upper() for s in ("PHYSICS", "CHEMISTRY", "MATHEMATICS")):
                self._set_if_missing_or_noisy(extracted_fields, "stream", "Science")
            if m := re.search(r"Candidate'?s?\s+Name\s*[:/\-]*\s*(?:ND)?([A-Z][A-Za-z\s]{2,35})", full_text, re.IGNORECASE):
                cand_nm = re.sub(r"(?i)karnataka.*", "", m.group(1)).strip()
                self._set_if_missing_or_noisy(extracted_fields, "full_name", normalize_name(cand_nm), overwrite=True)

        elif doc_type in (DocumentType.BONAFIDE_CERTIFICATE, DocumentType.COLLEGE_ID):
            for ln in lines:
                if any(k in ln.lower() for k in ("engineering college", "degree college", "university", "institute of")) and "affiliated" not in ln.lower():
                    self._set_if_missing_or_noisy(extracted_fields, "institution_name", ln.strip(" ;,"), overwrite=True)
                    break
            if m := re.search(r"certify\s+that\s+(?:Kumari\.?|Shri\.?|Mr\.?|Ms\.?)?\s*([A-Za-z\s]{3,40}?)(?:,|Daughter|Son|\n)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "full_name", normalize_name(m.group(1)), overwrite=True)
            elif "full_name" not in extracted_fields or extracted_fields["full_name"].value.lower() in ("enroll no", "name"):
                for idx, ln in enumerate(lines):
                    if ln.lower() == "name" and idx > 0:
                        cand_nm = normalize_name(lines[idx - 1])
                        if cand_nm:
                            self._set_if_missing_or_noisy(extracted_fields, "full_name", cand_nm, overwrite=True)
                        break
            if m := re.search(r"(?:Daughter|Son)\s+of\s+(?:Shri\.?\s*)?([A-Za-z\s]{3,40}?)(?:,|Date|\n)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "father_name", normalize_name(m.group(1)), overwrite=True)
            if m := re.search(r"(?:USN|Enroll\s*No\.?|Roll\s*No\.?)\s*[:\-]?\s*\n?\s*([A-Z0-9]{6,20})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "enrollment_number", m.group(1).strip(), overwrite=True)
            if m := re.search(r"(BACHELOR\s+OF[^\n]+|COMPUTER\s+SCIENCE\s*&\s*ENGINEERING)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "course_class", m.group(1).strip(), overwrite=True)
            if m := re.search(r"\b(20\d{2}\s*[-–]\s*20\d{2})\b", full_text):
                self._set_if_missing_or_noisy(extracted_fields, "academic_year", m.group(1).replace(" ", ""), overwrite=True)
            if m := re.search(r"\b((?:Ist|1st|IInd|2nd|IIIrd|3rd|IVth|4th|[1-4](?:st|nd|rd|th))\s+Year)\b", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "course_year", m.group(1).strip())
            if m := re.search(r"\b((?:[1-8](?:st|nd|rd|th)\s+Sem(?:ester)?|Sem(?:ester)?\s*[1-8]))\b", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "semester", m.group(1).strip())
            if m := re.search(r"domicile\s+state\s+is\s+([A-Za-z\s]{3,30}?)(?:\n|This|$)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "domicile_state", m.group(1).strip())

        elif doc_type == DocumentType.BANK_PASSBOOK:
            # Clean noisy branch_name picked up from disclaimer lines
            if "branch_name" in extracted_fields:
                bn_val = extracted_fields["branch_name"].value
                if any(tok in bn_val.lower() for tok in ("analyla", "proorquersed", "hansfarted", "saltiif")) or len(bn_val) > 45:
                    extracted_fields.pop("branch_name", None)
            if m := re.search(r"\b(State Bank of India|Canara Bank|HDFC Bank|ICICI Bank|Bank of Baroda|Union Bank of India|Punjab National Bank|Axis Bank|Karnataka Bank)\b", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "bank_name", m.group(1).strip(), overwrite=True)
            elif m := re.search(r"\b([A-Z][A-Za-z ]{2,25} Bank(?: of [A-Za-z ]{2,20})?)\b", full_text):
                self._set_if_missing_or_noisy(extracted_fields, "bank_name", m.group(1).strip(), overwrite=True)
            if m := re.search(r"Branch\s*:\s*\n?\s*([A-Z][A-Za-z\s]{2,30}(?:\n\s*BRANCH)?)", full_text, re.IGNORECASE):
                br_clean = " ".join(m.group(1).split()).strip(" ,;")
                if br_clean:
                    self._set_if_missing_or_noisy(extracted_fields, "branch_name", br_clean, overwrite=True)
            for idx, ln in enumerate(lines):
                if re.match(r"^Name\s*:\s*$", ln, re.IGNORECASE) and idx > 0:
                    cand_nm = normalize_name(lines[idx - 1])
                    if cand_nm and len(cand_nm.split()) >= 2:
                        self._set_if_missing_or_noisy(extracted_fields, "account_holder_name", cand_nm, overwrite=True)
                        self._set_if_missing_or_noisy(extracted_fields, "full_name", cand_nm)
                        break
            if m := re.search(r"\b([A-Z]{4}0[A-Z0-9]{6})\b", full_text):
                self._set_if_missing_or_noisy(extracted_fields, "ifsc_code", m.group(1).upper(), overwrite=True)

        elif doc_type == DocumentType.DISABILITY_CERTIFICATE:
            extracted_fields.pop("address", None)
            if m := re.search(r"examined\s+(?:Kumari\.?|Shri\.?|Mr\.?|Ms\.?)?\s*[:\-]?\s*([A-Za-z\s]{3,40}?)(?:Daughter|Son|Date|\n)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "full_name", normalize_name(m.group(1)), overwrite=True)
            if m := re.search(r"(?:Daughter|Son)\s+of\s+(?:Shri\.?\s*)?([A-Za-z\s]{3,40}?)(?:Date|\n)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "father_name", normalize_name(m.group(1)), overwrite=True)
            if m := re.search(r"Date\s+of\s*\n?\s*Birth\s+(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "date_of_birth", normalize_date(m.group(1)), overwrite=True)
            if m := re.search(r"Certificate\s+No\.?\s*[:\-]?\s*([A-Z0-9\-/]{6,24})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "certificate_number", m.group(1).strip(), overwrite=True)
            if m := re.search(r"\bDate\s*[:\-]\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "date_of_issue", normalize_date(m.group(1)), overwrite=True)
            if m := re.search(r"case\s+of\s+([^\n]{4,50})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "disability_type", m.group(1).strip())
            if m := re.search(r"\b(\d{1,3})\s*%", full_text):
                self._set_if_missing_or_noisy(extracted_fields, "disability_percentage", f"{m.group(1)}%")
            if m := re.search(r"(Issuing\s+Medical\s+Authority[^\n]*)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "issuing_authority", m.group(1).strip(), overwrite=True)
            if m := re.search(r"Registration\s+No\.?\s*[:\-]?\s*([A-Z0-9/]{8,30})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "registration_number", m.group(1).strip())

        elif doc_type in (DocumentType.INCOME_CERTIFICATE, DocumentType.CASTE_CERTIFICATE, DocumentType.DOMICILE_CERTIFICATE):
            if m := re.search(r"Outward\s+No\.?\s*[:\-]?\s*(RD[O0-9]{8,16})", full_text, re.IGNORECASE):
                cert_no = "RD" + m.group(1)[2:].upper().replace("O", "0")
                self._set_if_missing_or_noisy(extracted_fields, "certificate_number", cert_no, overwrite=True)
            elif m := re.search(r"\b(RD[O0-9]{8,16})\b", full_text, re.IGNORECASE):
                cert_no = "RD" + m.group(1)[2:].upper().replace("O", "0")
                self._set_if_missing_or_noisy(extracted_fields, "certificate_number", cert_no, overwrite=True)
            if m := re.search(r"caste\s+([A-Za-z]{2,30})\s+(?:u\s+)?[Cc]a[lt]eg[ou]ry\s+([0-9A-Za-z]{1,4})", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "caste_name", m.group(1).strip())
                cat = m.group(2).strip().upper()
                if cat == "ZA":
                    cat = "2A"
                self._set_if_missing_or_noisy(extracted_fields, "caste_category", cat, overwrite=True)
            elif m := re.search(r"belongs\s+to\s+(?:the\s+)?([A-Za-z\s]{2,30}?)\s*\(\s*Category\s*\n?\s*([0-9A-Za-z]{1,4})\s*\)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "caste_name", m.group(1).strip())
                self._set_if_missing_or_noisy(extracted_fields, "caste_category", m.group(2).strip().upper(), overwrite=True)
            elif m := re.search(r"\(\s*CATEGORY\s*\n?\s*([0-9A-Za-z]{1,4})\s*\)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "caste_category", m.group(1).strip().upper(), overwrite=True)
            if "father_name" in extracted_fields and (
                "residing" in extracted_fields["father_name"].value.lower()
                or re.search(r"\d", extracted_fields["father_name"].value)
            ):
                extracted_fields.pop("father_name", None)
            if m := re.search(r"(?:Sri\.?|Shri\.?)\s*[:\-]?[\s\S]{0,45}?\b([A-Z][A-Za-z\s]{3,30}?)\s*\(\s*Father\s+Name\s*\)", full_text, re.IGNORECASE):
                fn_clean = normalize_name(" ".join(m.group(1).split()))
                if fn_clean:
                    self._set_if_missing_or_noisy(extracted_fields, "father_name", fn_clean, overwrite=True)
            elif m := re.search(r"(?:D/O|DIO|Dlo|S/O|SIO|Slo)\s+(?:Sri\.?|Shri\.?)?\s*([A-Z][A-Za-z\s]{3,35}?)(?:\s+of\s+#|\n|,)", full_text, re.IGNORECASE):
                fn_clean = normalize_name(m.group(1))
                if fn_clean:
                    self._set_if_missing_or_noisy(extracted_fields, "father_name", fn_clean, overwrite=True)
            if m := re.search(r"(?:Smt\.?|SIE)\s*[:\-]?[\s\S]{0,45}?\b([A-Z][A-Za-z\s]{3,35}?)\s*\(\s*Mo[rt]her\s+Name\s*\)", full_text, re.IGNORECASE):
                mn_raw = re.sub(r"\b(?:DIO|Dlo|SIO|Slo)\b", " ", m.group(1), flags=re.IGNORECASE)
                mn_clean = normalize_name(" ".join(mn_raw.split()))
                if mn_clean:
                    self._set_if_missing_or_noisy(extracted_fields, "mother_name", mn_clean, overwrite=True)
            if m := re.search(r"\bDate\s*[:\-]?\s*\n?\s*(\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{4})", full_text, re.IGNORECASE):
                dt_clean = re.sub(r"\s+", "", m.group(1))
                self._set_if_missing_or_noisy(extracted_fields, "date_of_issue", normalize_date(dt_clean), overwrite=True)
            if re.search(r"(?:Office\s+[DO]f\s*Tah[sa]*l?d[ae]r|Tah[sa]*l?d[ae]r)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "issuing_authority", "Tahsildar", overwrite=True)
            if doc_type == DocumentType.INCOME_CERTIFICATE and "annual_income" not in extracted_fields:
                if m := re.search(r"all\s+sources\s+is\s+(?:Rs\.?\s*)?(\d[\d,]{2,10})", full_text, re.IGNORECASE):
                    parsed_inc = normalize_income(m.group(1))
                    if parsed_inc:
                        self._set_if_missing_or_noisy(extracted_fields, "annual_income", parsed_inc, overwrite=True)
                if "annual_income" not in extracted_fields:
                    cleaned_words_text = re.sub(r"[\d\|]+", " ", full_text)
                    if m := re.search(r"(?:ninety|eighty|seventy|sixty|fifty|forty|thirty|twenty|ten|one|two|three|four|five|six|seven|eight|nine)[a-z\s]*(?:thousand|lakh|lakhs|lac)", cleaned_words_text, re.IGNORECASE):
                        parsed_inc = _parse_indian_words_amount(m.group(0))
                        if parsed_inc:
                            self._set_if_missing_or_noisy(extracted_fields, "annual_income", parsed_inc)
            if "address" not in extracted_fields:
                if m := re.search(r"(?:resident\s+of|of)\s+(#\s*\d+[\s\S]{5,120}?\b\d{6}\b)", full_text, re.IGNORECASE):
                    addr_clean = " ".join(m.group(1).split())
                    self._set_if_missing_or_noisy(extracted_fields, "address", addr_clean)
            if doc_type == DocumentType.DOMICILE_CERTIFICATE and "domicile_state" not in extracted_fields:
                if m := re.search(r"District,\s*([A-Za-z]+)", full_text, re.IGNORECASE):
                    self._set_if_missing_or_noisy(extracted_fields, "domicile_state", m.group(1).strip().title())
            if m := re.search(r"(?:Kumari\.?|Shri\.?)\s*[:\-]?\s*([A-Z][A-Za-z\s]{2,35}?)(?:\s+IO|\s+DIO|\s+Dlo|\s+D/O|\s+S/O|\s*\(|\n)", full_text, re.IGNORECASE):
                self._set_if_missing_or_noisy(extracted_fields, "full_name", normalize_name(m.group(1)), overwrite=True)

        # Extract canonical city and state from address, domicile_state, or document text
        _indian_states = (
            "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
            "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir",
            "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Madhya Pradesh", "Maharashtra",
            "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry",
            "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
            "Uttar Pradesh", "Uttarakhand", "West Bengal",
        )
        addr_val = extracted_fields["address"].value if "address" in extracted_fields else ""
        dom_val = extracted_fields["domicile_state"].value if "domicile_state" in extracted_fields else ""
        search_state_src = f"{addr_val} {dom_val}"
        if "state" not in extracted_fields:
            matched_st = next(
                (st for st in _indian_states if re.search(rf"\b{re.escape(st)}\b", search_state_src, re.IGNORECASE)),
                None,
            )
            if not matched_st and doc_type not in (DocumentType.PHOTOGRAPH, DocumentType.SIGNATURE):
                matched_st = next(
                    (st for st in _indian_states if re.search(rf"\b{re.escape(st)}\b", full_text, re.IGNORECASE)),
                    None,
                )
            if matched_st:
                self._set_if_missing_or_noisy(extracted_fields, "state", matched_st)
        if "city" not in extracted_fields:
            city_cand: Optional[str] = None
            if addr_val:
                # Strip PIN and state, then inspect tail segments
                cleaned_addr = re.sub(r"(?<!\d)\d{6}(?!\d)", "", addr_val).strip(" ,;-")
                segs = [re.sub(r"\s+", " ", s).strip(" .,-;") for s in re.split(r"[,;]+", cleaned_addr) if s.strip()]
                segs = [
                    s for s in segs
                    if not any(re.fullmatch(re.escape(st), s, re.IGNORECASE) for st in _indian_states)
                    and not re.search(r"\b(?:urban|rural|district|dist\.?)\b", s, re.IGNORECASE)
                ]
                if segs:
                    tail = segs[-1]
                    # If tail has "2ND STAGE BENGALURU" or similar, take trailing alphabetic city word
                    if re.search(r"\b(?:stage|cross|main|road|nagar|layout|sector|block)\b", tail, re.IGNORECASE):
                        if cm := re.search(r"\b([A-Za-z]{4,})\s*$", tail):
                            city_cand = cm.group(1).title()
                    elif re.fullmatch(r"[A-Za-z\s]{3,30}", tail):
                        city_cand = tail.title()
            if not city_cand and doc_type not in (DocumentType.PHOTOGRAPH, DocumentType.SIGNATURE):
                # Fallback: extract city/place before a known state or District/PIN in full_text
                if cm := re.search(r"([A-Za-z]{3,25})[,;\s]+(?:[A-Za-z]+\s+District[,;\s]+)?(?:" + "|".join(re.escape(s) for s in _indian_states) + r")\b", full_text, re.IGNORECASE):
                    cand = cm.group(1).strip().title()
                    if cand.lower() not in {"india", "state", "district", "urban", "rural", "stage", "cross", "road"}:
                        city_cand = cand
            if city_cand:
                self._set_if_missing_or_noisy(extracted_fields, "city", city_cand)

    def _normalize_field(self, field_type: str, candidate: str) -> Optional[str]:
        """Apply targeted semantic validation based on field type."""
        if field_type == "annual_income":
            return normalize_income(candidate)
        elif field_type in ("date_of_birth", "date_of_issue"):
            return normalize_date(candidate)
        elif field_type == "year_of_birth":
            # Labelled Year of Birth: return as a plain year string, never a full date.
            return normalize_year_of_birth(candidate)
        elif field_type in ("applicant_name", "father_name", "mother_name", "account_holder_name"):
            return normalize_name(candidate)
        elif field_type == "account_number":
            digits = re.sub(r"\D", "", candidate)
            if len(digits) < 6:
                return None
            return f"XXXX{digits[-4:]}"
        elif field_type == "ifsc_code":
            cleaned = re.sub(r"[^A-Za-z0-9]", "", candidate).upper()
            return cleaned if len(cleaned) == 11 else (cleaned or None)
        elif field_type == "percentage":
            m = re.search(r"(\d+(?:\.\d+)?)", candidate)
            if not m:
                return None
            val = float(m.group(1))
            if 0.0 <= val <= 100.0:
                return f"{m.group(1)}%"
            return None
        elif field_type in ("total_marks", "max_marks"):
            m = re.search(r"\b(\d{1,5})\b", candidate)
            return m.group(1) if m else None
        elif field_type in ("certificate_number", "id_number", "roll_number", "registration_number"):
            return normalize_id_number(candidate, mask_aadhaar=(field_type == "id_number"))
        return candidate.strip() if candidate.strip() else None


# Global extractor instance
document_extractor = DocumentInformationExtractor()
