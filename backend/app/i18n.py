"""Backend response and prompt localization for English (en), Hindi (hi), and Kannada (kn)."""

from __future__ import annotations

import re
from typing import Any

SUPPORTED_LANGUAGES = ("en", "hi", "kn")


def normalize_language(lang: str | None) -> str:
    raw = (lang or "").strip().lower()
    if raw.startswith("hi") or "hindi" in raw or "हिन्द" in raw:
        return "hi"
    if raw.startswith("kn") or "kannada" in raw or "ಕನ್ನಡ" in raw:
        return "kn"
    return "en"


_FIELD_LABELS: dict[str, dict[str, str]] = {
    "studentName": {
        "en": "applicant name",
        "hi": "आवेदक का नाम",
        "kn": "ಅರ್ಜಿದಾರರ ಹೆಸರು",
    },
    "full_name": {
        "en": "full name",
        "hi": "पूरा नाम",
        "kn": "ಪೂರ್ಣ ಹೆಸರು",
    },
    "dateOfBirth": {
        "en": "date of birth",
        "hi": "जन्म तिथि",
        "kn": "ಜನ್ಮ ದಿನಾಂಕ",
    },
    "gender": {
        "en": "gender",
        "hi": "लिंग",
        "kn": "ಲಿಂಗ",
    },
    "nationality": {
        "en": "nationality",
        "hi": "राष्ट्रीयता",
        "kn": "ರಾಷ್ಟ್ರೀಯತೆ",
    },
    "maritalStatus": {
        "en": "marital status",
        "hi": "वैवाहिक स्थिति",
        "kn": "ವೈವಾಹಿಕ ಸ್ಥಿತಿ",
    },
    "category": {
        "en": "social category",
        "hi": "सामाजिक वर्ग (Category)",
        "kn": "ಸಾಮಾಜಿಕ ವರ್ಗ (Category)",
    },
    "casteCommunity": {
        "en": "caste / community",
        "hi": "जाति / समुदाय",
        "kn": "ಜಾತಿ / ಸಮುದಾಯ",
    },
    "disabilityStatus": {
        "en": "disability status",
        "hi": "दिव्यांगता स्थिति",
        "kn": "ಅಂಗವಿಕಲತೆ ಸ್ಥಿತಿ",
    },
    "disabilityPercentage": {
        "en": "disability percentage",
        "hi": "दिव्यांगता प्रतिशत",
        "kn": "ಅಂಗವಿಕಲತೆ ಶೇಕಡಾವಾರು",
    },
    "fatherName": {
        "en": "father's name",
        "hi": "पिता का नाम",
        "kn": "ತಂದೆಯ ಹೆಸರು",
    },
    "motherName": {
        "en": "mother's name",
        "hi": "माता का नाम",
        "kn": "ತಾಯಿಯ ಹೆಸರು",
    },
    "annualFamilyIncome": {
        "en": "annual family income",
        "hi": "वार्षिक पारिवारिक आय",
        "kn": "ವಾರ್ಷಿಕ ಕುಟುಂಬ ಆದಾಯ",
    },
    "totalAnnualFamilyIncome": {
        "en": "total annual family income",
        "hi": "कुल वार्षिक पारिवारिक आय",
        "kn": "ಒಟ್ಟು ವಾರ್ಷಿಕ ಕುಟುಂಬ ಆದಾಯ",
    },
    "domicileState": {
        "en": "domicile state",
        "hi": "निवास राज्य",
        "kn": "ನಿವಾಸ ರಾಜ್ಯ",
    },
    "commHouseNumber": {
        "en": "house / door number",
        "hi": "मकान / दरवाज़ा संख्या",
        "kn": "ಮನೆ / ಬಾಗಿಲು ಸಂಖ್ಯೆ",
    },
    "commStreet": {
        "en": "street / locality",
        "hi": "गली / मोहल्ला",
        "kn": "ಬೀದಿ / ಪ್ರದೇಶ",
    },
    "commVillageCity": {
        "en": "village / city",
        "hi": "गाँव / शहर",
        "kn": "ಗ್ರಾಮ / ನಗರ",
    },
    "commTaluk": {
        "en": "taluk / tehsil",
        "hi": "तालुक / तहसील",
        "kn": "ತಾಲೂಕು",
    },
    "commDistrict": {
        "en": "district",
        "hi": "जिला",
        "kn": "ಜಿಲ್ಲೆ",
    },
    "commState": {
        "en": "state",
        "hi": "राज्य",
        "kn": "ರಾಜ್ಯ",
    },
    "commPinCode": {
        "en": "PIN code",
        "hi": "पिन कोड",
        "kn": "ಪಿನ್ ಕೋಡ್",
    },
    "contactMobile": {
        "en": "mobile number",
        "hi": "मोबाइल नंबर",
        "kn": "ಮೊಬೈಲ್ ಸಂಖ್ಯೆ",
    },
    "contactEmail": {
        "en": "email address",
        "hi": "ईमेल पता",
        "kn": "ಇಮೇಲ್ ವಿಳಾಸ",
    },
    "sameAsCommunication": {
        "en": "whether permanent address is the same",
        "hi": "क्या स्थायी पता वर्तमान पते के समान है",
        "kn": "ಶಾಶ್ವತ ವಿಳಾಸವು ಪ್ರಸ್ತುತ ವಿಳಾಸದಂತೆಯೇ ಇದೆಯೇ",
    },
    "incomeCertificateNumber": {
        "en": "income certificate number",
        "hi": "आय प्रमाण पत्र संख्या",
        "kn": "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ ಸಂಖ್ಯೆ",
    },
    "issuingAuthority": {
        "en": "issuing authority",
        "hi": "जारी करने वाला अधिकारी",
        "kn": "ನೀಡುವ ಪ್ರಾಧಿಕಾರ",
    },
    "issueDate": {
        "en": "certificate issue date",
        "hi": "प्रमाण पत्र जारी होने की तिथि",
        "kn": "ಪ್ರಮಾಣಪತ್ರ ನೀಡಿದ ದಿನಾಂಕ",
    },
    "fatherOccupation": {
        "en": "father's occupation",
        "hi": "पिता का व्यवसाय",
        "kn": "ತಂದೆಯ ಉದ್ಯೋಗ",
    },
    "motherOccupation": {
        "en": "mother's occupation",
        "hi": "माता का व्यवसाय",
        "kn": "ತಾಯಿಯ ಉದ್ಯೋಗ",
    },
    "familyMembersCount": {
        "en": "number of family members",
        "hi": "परिवार के सदस्यों की संख्या",
        "kn": "ಕುಟುಂಬದ ಸದಸ್ಯರ ಸಂಖ್ಯೆ",
    },
    "currentSemester": {
        "en": "current semester",
        "hi": "वर्तमान सेमेस्टर",
        "kn": "ಪ್ರಸ್ತುತ ಸೆಮಿಸ್ಟರ್",
    },
    "admissionYear": {
        "en": "admission year",
        "hi": "प्रवेश वर्ष",
        "kn": "ಪ್ರವೇಶ ವರ್ಷ",
    },
}

_OPTION_LABELS: dict[str, dict[str, str]] = {
    "Yes": {"hi": "हाँ (Yes)", "kn": "ಹೌದು (Yes)"},
    "No": {"hi": "नहीं (No)", "kn": "ಇಲ್ಲ (No)"},
    "Male": {"hi": "पुरुष (Male)", "kn": "ಪುರುಷ (Male)"},
    "Female": {"hi": "महिला (Female)", "kn": "ಮಹಿಳೆ (Female)"},
    "Other": {"hi": "अन्य (Other)", "kn": "ಇತರೆ (Other)"},
    "Single": {"hi": "अविवाहित (Single)", "kn": "ಅವಿವಾಹಿತ (Single)"},
    "Unmarried": {"hi": "अविवाहित (Unmarried)", "kn": "ಅವಿವಾಹಿತ (Unmarried)"},
    "Married": {"hi": "विवाहित (Married)", "kn": "ವಿವಾಹಿತ (Married)"},
}

_TEMPLATES: dict[str, dict[str, str]] = {
    "welcome": {
        "en": "Hello! Tell me how I can help with your application today.",
        "hi": "नमस्ते! बताइए आज मैं आपके आवेदन में कैसे मदद कर सकता हूँ।",
        "kn": "ನಮಸ್ಕಾರ! ಇಂದು ನಿಮ್ಮ ಅರ್ಜಿಗೆ ನಾನು ಹೇಗೆ ಸಹಾಯ ಮಾಡಬಹುದು ಎಂದು ತಿಳಿಸಿ.",
    },
    "ask_question": {
        "en": "Please tell me your {label}.",
        "hi": "कृपया अपनी {label} बताएं।",
        "kn": "ದಯವಿಟ್ಟು ನಿಮ್ಮ {label} ತಿಳಿಸಿ.",
    },
    "ask_question_options": {
        "en": "Please choose your {label}: {options}.",
        "hi": "कृपया {label} चुनें: {options}।",
        "kn": "ದಯವಿಟ್ಟು {label} ಆಯ್ಕೆಮಾಡಿ: {options}.",
    },
    "ack_value": {
        "en": "Got it — {label} recorded as {value}.",
        "hi": "समझ गया — {label} को {value} के रूप में दर्ज कर लिया है।",
        "kn": "ಸರಿ — {label} ಅನ್ನು {value} ಎಂದು ದಾಖಲಿಸಲಾಗಿದೆ.",
    },
    "conflict_prompt": {
        "en": "I found different values for {label} in your verified documents: {values}. Which one is correct?",
        "hi": "आपके सत्यापित दस्तावेज़ों में {label} के लिए अलग-अलग मान मिले: {values}। इनमें से कौन-सा सही है?",
        "kn": "ನಿಮ್ಮ ಪರಿಶೀಲಿಸಿದ ದಾಖಲೆಗಳಲ್ಲಿ {label} ಗಾಗಿ ವಿಭಿನ್ನ ಮೌಲ್ಯಗಳು ಕಂಡುಬಂದಿವೆ: {values}. ಇದರಲ್ಲಿ ಯಾವುದು ಸರಿ?",
    },
    "validation_error": {
        "en": "That doesn't look valid for {label}. {hint}",
        "hi": "{label} के लिए यह मान सही नहीं लगता। {hint}",
        "kn": "{label} ಗಾಗಿ ಇದು ಸರಿಯಾದ ಮೌಲ್ಯವಲ್ಲ. {hint}",
    },
    "portal_login_required": {
        "en": "Please sign in to your NSSAP portal account to continue.",
        "hi": "आगे बढ़ने के लिए कृपया अपने NSSAP पोर्टल खाते में लॉगिन करें।",
        "kn": "ಮುಂದುವರಿಯಲು ದಯವಿಟ್ಟು ನಿಮ್ಮ NSSAP ಪೋರ್ಟಲ್ ಖಾತೆಗೆ ಲಾಗಿನ್ ಮಾಡಿ.",
    },
    "bank_details_required": {
        "en": "I have completed the earlier sections. Now please enter your bank account details securely.",
        "hi": "पिछले अनुभाग पूरे हो गए हैं। अब कृपया अपना बैंक खाता विवरण सुरक्षित रूप से दर्ज करें।",
        "kn": "ಹಿಂದಿನ ವಿಭಾಗಗಳು ಪೂರ್ಣಗೊಂಡಿವೆ. ಈಗ ದಯವಿಟ್ಟು ನಿಮ್ಮ ಬ್ಯಾಂಕ್ ಖಾತೆ ವಿವರಗಳನ್ನು ಸುರಕ್ಷಿತವಾಗಿ ನಮೂದಿಸಿ.",
    },
    "captcha_required": {
        "en": "Please complete the manual CAPTCHA check in the browser to continue.",
        "hi": "आगे बढ़ने के लिए कृपया ब्राउज़र में मैन्युअल CAPTCHA सत्यापन पूरा करें।",
        "kn": "ಮುಂದುವರಿಯಲು ದಯವಿಟ್ಟು ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಮ್ಯಾನ್ಯುವಲ್ CAPTCHA ಪರಿಶೀಲನೆಯನ್ನು ಪೂರ್ಣಗೊಳಿಸಿ.",
    },
    "review_ready": {
        "en": "Your application preview is ready. Please review the details and confirm.",
        "hi": "आपके आवेदन का पूर्वावलोकन तैयार है। कृपया विवरण जांचें और पुष्टि करें।",
        "kn": "ನಿಮ್ಮ ಅರ್ಜಿಯ ಪೂರ್ವವೀಕ್ಷಣೆ ಸಿದ್ಧವಾಗಿದೆ. ದಯವಿಟ್ಟು ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ದೃಢೀಕರಿಸಿ.",
    },
    "submission_success": {
        "en": "Your application has been submitted. Reference number: {reference}.",
        "hi": "आपका आवेदन सफलतापूर्वक जमा हो गया है। संदर्भ संख्या: {reference}।",
        "kn": "ನಿಮ್ಮ ಅರ್ಜಿಯನ್ನು ಯಶಸ್ವಿಯಾಗಿ ಸಲ್ಲಿಸಲಾಗಿದೆ. ಉಲ್ಲೇಖ ಸಂಖ್ಯೆ: {reference}.",
    },
    "workflow_paused": {
        "en": "Your application is paused. You can resume anytime.",
        "hi": "आपका आवेदन रोक दिया गया है। आप कभी भी फिर से शुरू कर सकते हैं।",
        "kn": "ನಿಮ್ಮ ಅರ್ಜಿಯನ್ನು ವಿರಾಮಗೊಳಿಸಲಾಗಿದೆ. ನೀವು ಯಾವಾಗ ಬೇಕಾದರೂ ಮುಂದುವರಿಸಬಹುದು.",
    },
    "workflow_cancelled": {
        "en": "Your current application session has been cancelled. Your uploaded documents are safe.",
        "hi": "वर्तमान आवेदन सत्र रद्द कर दिया गया है। आपके अपलोड किए गए दस्तावेज़ सुरक्षित हैं।",
        "kn": "ಪ್ರಸ್ತುತ ಅರ್ಜಿ ಅಧಿವೇಶನವನ್ನು ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ. ನಿಮ್ಮ ಅಪ್‌ಲೋಡ್ ಮಾಡಿದ ದಾಖಲೆಗಳು ಸುರಕ್ಷಿತವಾಗಿವೆ.",
    },
    "workflow_restarted": {
        "en": "Started a fresh application conversation.",
        "hi": "नया आवेदन संवाद शुरू किया गया है।",
        "kn": "ಹೊಸ ಅರ್ಜಿ ಸಂಭಾಷಣೆಯನ್ನು ಪ್ರಾರಂಭಿಸಲಾಗಿದೆ.",
    },
    "language_updated": {
        "en": "Language set to English.",
        "hi": "भाषा हिन्दी पर सेट की गई है।",
        "kn": "ಭಾಷೆಯನ್ನು ಕನ್ನಡಕ್ಕೆ ಹೊಂದಿಸಲಾಗಿದೆ.",
    },
    "clarify_scholarship": {
        "en": "Would you like me to help you apply for the NSSAP scholarship?",
        "hi": "क्या आप चाहते हैं कि मैं NSSAP छात्रवृत्ति आवेदन में आपकी मदद करूँ?",
        "kn": "NSSAP ವಿದ್ಯಾರ್ಥಿವೇತನ ಅರ್ಜಿಗೆ ನಾನು ನಿಮಗೆ ಸಹಾಯ ಮಾಡಬೇಕೆ?",
    },
    "sensitive_blocked": {
        "en": "Please do not type passwords, PINs, OTPs, or bank account numbers in chat. Use the secure dialog when prompted.",
        "hi": "कृपया चैट में पासवर्ड, पिन, ओटीपी या बैंक खाता संख्या न लिखें। पूछे जाने पर सुरक्षित डायलॉग का उपयोग करें।",
        "kn": "ದಯವಿಟ್ಟು ಚಾಟ್‌ನಲ್ಲಿ ಪಾಸ್‌ವರ್ಡ್, ಪಿನ್, ಓಟಿಪಿ ಅಥವಾ ಬ್ಯಾಂಕ್ ಖಾತೆ ಸಂಖ್ಯೆಯನ್ನು ನಮೂದಿಸಬೇಡಿ. ಕೇಳಿದಾಗ ಸುರಕ್ಷಿತ ಫಾರ್ಮ್ ಬಳಸಿ.",
    },
}


def localized_field_label(
    field_key: str,
    language: str = "en",
    *,
    fallback_label: str = "",
) -> str:
    lang = normalize_language(language)
    clean_key = (field_key or "").strip()
    if clean_key in _FIELD_LABELS:
        return _FIELD_LABELS[clean_key].get(lang) or _FIELD_LABELS[clean_key]["en"]
    for k, labels in _FIELD_LABELS.items():
        if k.lower() == clean_key.lower():
            return labels.get(lang) or labels["en"]
    if fallback_label.strip():
        return fallback_label.strip().rstrip("*").strip()
    # Humanize camelCase / snake_case
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", clean_key).replace("_", " ")
    return spaced.strip().lower() or "field"


def localized_option_label(canonical_value: str, language: str = "en") -> str:
    lang = normalize_language(language)
    val = (canonical_value or "").strip()
    if lang == "en" or not val:
        return val
    for opt_key, mapping in _OPTION_LABELS.items():
        if opt_key.casefold() == val.casefold():
            return mapping.get(lang, val)
    return val


def t(key: str, language: str = "en", **kwargs: Any) -> str:
    lang = normalize_language(language)
    entry = _TEMPLATES.get(key) or {}
    tmpl = entry.get(lang) or entry.get("en") or key
    try:
        return tmpl.format(**kwargs)
    except Exception:
        return tmpl
