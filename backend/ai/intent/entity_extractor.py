"""
ActionVani – Multilingual Intent Entity & Slot Extractor.

Conservative slot extraction for government welfare schemes and public portals.
Strictly zero hallucination of specific schemes from generic citizen requests.
"""

import re
from typing import Any, Dict, Optional, Tuple

# Explicitly verified scheme patterns.
# Only match when the citizen mentions a specific portal or scheme by name.
# Generic requests (e.g. "I want a scholarship", "छात्रवृत्ति चाहिए") must NEVER map to a scheme.
VERIFIED_SCHEME_PATTERNS = [
    # State Scholarship Portal (Karnataka)
    (
        re.compile(
            r"\b(ssp|state\s+scholarship\s+portal|ssp\s+karnataka|ಕರ್ನಾಟಕ\s+ವಿದ್ಯಾರ್ಥಿವೇತನ|ಎಸ್\.?ಎಸ್\.?ಪಿ|ಎಸ್‌ಎಸ್‌ಪಿ)\b",
            re.IGNORECASE,
        ),
        "ssp",
    ),
    # National Scholarship Portal
    (
        re.compile(
            r"\b(nsp|national\s+scholarship\s+portal|राष्ट्रीय\s+छात्रवृत्ति\s+पोर्टल|ಎನ್\.?ಎಸ್\.?ಪಿ)\b",
            re.IGNORECASE,
        ),
        "nsp",
    ),
    # e-Shram Portal
    (
        re.compile(
            r"\b(eshram|e-shram|e\s+shram|ई-श्रम|ईश्रम|ಇ-ಶ್ರಮ್|ಇಶ್ರಮ್|ishram)\b",
            re.IGNORECASE,
        ),
        "eshram",
    ),
    # PM Kisan
    (
        re.compile(
            r"\b(pm\s*kisan|pm-kisan|pmkisan|पीएम\s+किसान|ಪಿಎಂ\s+ಕಿಸಾನ್)\b",
            re.IGNORECASE,
        ),
        "pm_kisan",
    ),
    # Aadhaar Services
    (
        re.compile(
            r"\b(aadhaar|aadhar|uidai|आधार|ಆಧಾರ್)\b",
            re.IGNORECASE,
        ),
        "aadhaar",
    ),
    # Ration Card / PDS
    (
        re.compile(
            r"\b(ration\s+card|ration|राशन\s+कार्ड|ಪಡಿತರ\s+ಚೀಟಿ)\b",
            re.IGNORECASE,
        ),
        "ration_card",
    ),
]

# Document type recognition
DOCUMENT_PATTERNS = [
    (
        re.compile(
            r"\b(income\s+certificate|आय\s+प्रमाण\s*पत्र|ಆದಾಯ\s+ಪ್ರಮಾಣಪತ್ರ|aadaaya\s+pramanapatra)\b",
            re.IGNORECASE,
        ),
        "income_certificate",
    ),
    (
        re.compile(
            r"\b(caste\s+certificate|जाति\s+प्रमाण\s*पत्र|ಜಾತಿ\s+ಪ್ರಮಾಣಪತ್ರ|jaati\s+pramanapatra)\b",
            re.IGNORECASE,
        ),
        "caste_certificate",
    ),
    (
        re.compile(
            r"\b(domicile\s+certificate|निवास\s+प्रमाण\s*पत्र|ವಾಸಸ್ಥಳ\s+ಪ್ರಮಾಣಪತ್ರ)\b",
            re.IGNORECASE,
        ),
        "domicile_certificate",
    ),
    (
        re.compile(
            r"\b(marks\s*card|marksheet|अंक\s+तालिका|ಅಂಕಪಟ್ಟಿ|ankapatti)\b",
            re.IGNORECASE,
        ),
        "marks_card",
    ),
    (
        re.compile(
            r"\b(bank\s+passbook|passbook|पासबुक|ಪಾಸ್‌ಬುಕ್)\b",
            re.IGNORECASE,
        ),
        "bank_passbook",
    ),
    (
        re.compile(
            r"\b(aadhaar\s+card|aadhar\s+card|आधार\s+कार्ड|ಆಧಾರ್\s+ಕಾರ್ಡ್)\b",
            re.IGNORECASE,
        ),
        "aadhaar_card",
    ),
]

# Application tracking ID pattern (alphanumeric sequences 8-20 chars long, or numbers prefixed with ID/No)
APP_ID_PATTERN = re.compile(
    r"\b(?:application\s*(?:id|number|no\.?)|ack(?:nowledgement)?\s*(?:id|no\.?)|tracking\s*id|आवेदन\s*क्रमांक)\s*[:#-]?\s*([A-Za-z0-9\-_]{6,25})\b",
    re.IGNORECASE,
)


def extract_scheme_and_entities(transcript: str) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    Extract verified target scheme and domain slots from citizen transcript.

    Strict Constraints:
      - Returns target_scheme ONLY if explicitly matched by a verified scheme pattern.
      - Returns None if the utterance is a generic service or scholarship inquiry.
      - Never invents or assumes an unverified scheme.

    Args:
        transcript: Cleaned citizen transcript text.

    Returns:
        Tuple of (target_scheme_or_None, entities_dict).
    """
    entities: Dict[str, Any] = {}
    target_scheme: Optional[str] = None

    # 1. Scheme Detection (strictly conservative)
    for pattern, scheme in VERIFIED_SCHEME_PATTERNS:
        if pattern.search(transcript):
            target_scheme = scheme
            entities["scheme_name"] = scheme
            break

    # 2. Document Extraction
    for pattern, doc_type in DOCUMENT_PATTERNS:
        if pattern.search(transcript):
            entities["document_type"] = doc_type
            break

    # 3. Application ID / Tracking Number
    app_id_match = APP_ID_PATTERN.search(transcript)
    if app_id_match:
        entities["application_id"] = app_id_match.group(1).strip()

    # 4. State / Region Slot
    if re.search(r"\b(karnataka|ಕರ್ನಾಟಕ|कर्नाटक)\b", transcript, re.IGNORECASE):
        entities["state"] = "karnataka"

    return target_scheme, entities
