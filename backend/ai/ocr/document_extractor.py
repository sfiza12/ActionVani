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
    # Aadhaar — requires at least one authoritative keyword; a bare 12-digit
    # number is NOT a sufficient signal (handled separately in extraction logic).
    (
        [
            # English
            "aadhaar", "aadhar", "unique identification authority", "uidai",
            "mera aadhaar", "government of india",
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
            "income certificate", "annual income", "income cert", "tahsildar",
            "आय प्रमाण पत्र", "आय प्रमाणपत्र", "वार्षिक आय", "सकल आय",
            "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ", "ಆದಾಯ ಪ್ರಮಾಣ ಪತ್ರ", "ವಾರ್ಷಿಕ ಆದಾಯ",
        ],
        DocumentType.INCOME_CERTIFICATE,
    ),
    # Caste Certificate
    (
        [
            "caste certificate", "community certificate", "social status",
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
            "marks card", "marksheet", "mark sheet", "board of secondary", "university",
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
        "name of applicant", "applicant name", "candidate name", "student name",
        "citizen name", "name", "full name",
        # Hindi
        "आवेदक का नाम", "प्रार्थी का नाम", "छात्र का नाम", "नाम", "पूरा नाम",
        # Kannada
        "ಅರ್ಜಿದಾರರ ಹೆಸರು", "ಅಭ್ಯರ್ಥಿಯ ಹೆಸರು", "ಹೆಸರು", "ಪೂರ್ಣ ಹೆಸರು",
    ],
    "father_name": [
        # English
        "father's name", "father name", "father / husband", "guardian name", "parent name",
        # Hindi
        "पिता का नाम", "अभिभावक का नाम", "पति का नाम", "पिता / पति का नाम",
        # Kannada
        "ತಂದೆಯ ಹೆಸರು", "ಪಾಲಕರ ಹೆಸರು", "ಗಂಡನ ಹೆಸರು", "ತಂದೆ / ಪತಿ ಹೆಸರು",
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


def normalize_id_number(raw_value: str) -> Optional[str]:
    """
    Normalize identification / Aadhaar numbers.
    Masks middle digits if Aadhaar-like 12-digit number (XXXX XXXX 1234).
    """
    digits = re.sub(r"\D", "", raw_value)
    if len(digits) == 12:
        return f"XXXX XXXX {digits[-4:]}"
    if len(raw_value.strip()) >= 4:
        return raw_value.strip()
    return None


def normalize_name(raw_value: str) -> Optional[str]:
    """
    Normalize personal names: strips colons, prefixes, punctuation.
    """
    first_line = raw_value.splitlines()[0] if raw_value else ""
    clean = re.sub(r"^[:\-\s]+", "", first_line).strip()
    # Remove trailing label words if present
    clean = re.sub(r"(?i)\b(shri|smt|mr|mrs|ms|dr)\.?\s*", "", clean).strip()
    # Reject if it contains pure digits or is too short
    if len(clean) >= 2 and not clean.replace(" ", "").isdigit():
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


class DocumentInformationExtractor:
    """
    Extracts structured fields from OCR text blocks or digital PDF text.
    """

    def classify_document_type(self, full_text: str) -> DocumentType:
        """
        Classify document category based on multilingual keyword frequency.
        """
        lower_text = full_text.lower()
        best_doc_type = DocumentType.OTHER
        max_matches = 0

        for keywords, doc_type in DOCUMENT_TYPE_KEYWORDS:
            matches = sum(1 for kw in keywords if kw.lower() in lower_text)
            if matches > max_matches:
                max_matches = matches
                best_doc_type = doc_type

        return best_doc_type

    def extract(
        self,
        full_text: str,
        text_blocks: List[Dict[str, Any]],
        document_type_hint: Optional[DocumentType] = None,
    ) -> ExtractionResult:
        """
        Extract structured information from recognized document content.

        Args:
            full_text: Complete assembled text from the document.
            text_blocks: List of recognized blocks with 'text', 'bbox', and 'confidence'.
            document_type_hint: Optional pre-classified document type hint.

        Returns:
            ExtractionResult: Structured fields, unreadable fields, and review flag.
        """
        doc_type = document_type_hint or self.classify_document_type(full_text)
        extracted_fields: Dict[str, ExtractedField] = {}
        unreadable_fields: List[str] = []
        requires_review = False
        visual_confidences: List[float] = []

        # Target fields to extract based on document type
        target_fields = ["applicant_name", "date_of_birth", "id_number", "year_of_birth"]
        if doc_type == DocumentType.INCOME_CERTIFICATE:
            target_fields = ["applicant_name", "father_name", "annual_income", "certificate_number", "date_of_issue"]
        elif doc_type == DocumentType.CASTE_CERTIFICATE:
            target_fields = ["applicant_name", "father_name", "certificate_number", "date_of_issue"]

        for target in target_fields:
            anchors = FIELD_ANCHORS.get(target, [])
            matched_value: Optional[str] = None
            matched_conf: Optional[float] = None
            matched_bbox: Optional[List[float]] = None
            anchor_found = False

            # --- Attempt 1: Spatial Bounding-Box Matching (if boxes present) ---
            if text_blocks and any(b.get("bbox") is not None for b in text_blocks):
                for idx, block in enumerate(text_blocks):
                    block_text_lower = block["text"].lower()
                    for anchor in anchors:
                        if anchor in block_text_lower:
                            anchor_found = True
                            # Check if the block itself has both anchor and value (e.g. "Name: Rahul")
                            parts = re.split(re.escape(anchor) + r"[\s:.\-]+", block["text"], flags=re.IGNORECASE)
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
                        if anchor in line_lower:
                            anchor_found = True
                            # Case A: Value on same line after delimiter
                            parts = re.split(re.escape(anchor) + r"[\s:.\-]+", line, flags=re.IGNORECASE)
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

        avg_conf = (sum(visual_confidences) / len(visual_confidences)) if visual_confidences else None
        if avg_conf is not None:
            avg_conf = round(avg_conf, 4)

        return ExtractionResult(
            document_type=doc_type,
            extracted_fields=extracted_fields,
            unreadable_fields=unreadable_fields,
            requires_user_review=requires_review or len(unreadable_fields) > 0,
            average_confidence=avg_conf,
        )

    def _normalize_field(self, field_type: str, candidate: str) -> Optional[str]:
        """Apply targeted semantic validation based on field type."""
        if field_type == "annual_income":
            return normalize_income(candidate)
        elif field_type in ("date_of_birth", "date_of_issue"):
            return normalize_date(candidate)
        elif field_type == "year_of_birth":
            # Labelled Year of Birth: return as a plain year string, never a full date.
            return normalize_year_of_birth(candidate)
        elif field_type in ("applicant_name", "father_name"):
            return normalize_name(candidate)
        elif field_type in ("certificate_number", "id_number"):
            return normalize_id_number(candidate)
        return candidate.strip() if candidate.strip() else None


# Global extractor instance
document_extractor = DocumentInformationExtractor()
