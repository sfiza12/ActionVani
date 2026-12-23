"""Bridge between FastAPI routes/WebSocket handlers and Member 4's AI modules.

Uses the real Member 4 service implementations when their ML dependencies are
installed, and falls back to Member 4's deterministic mock modules when running
in lightweight environments (honestly preserving ``is_mock=True``).
"""

from __future__ import annotations

import importlib.util
import logging
import os
from pathlib import Path
import re
import sys
from typing import Any

from app.sensitive_data import contains_restricted_secret

_repo_root = Path(__file__).resolve().parents[2]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))


def _load_mock_module(subpkg: str):
    """Load backend/ai/<subpkg>/mock.py directly so __init__.py does not pull ML deps."""
    mod_name = f"backend.ai.{subpkg}.mock"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    mock_path = _repo_root / "backend" / "ai" / subpkg / "mock.py"
    spec = importlib.util.spec_from_file_location(mod_name, mock_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load {mock_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module

logger = logging.getLogger("actionvani.ai_bridge")


def _enum_val(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    return getattr(value, "value", value)


_NEGATED_SCHOLARSHIP_PATTERN = re.compile(
    r"(?:\b(?:don't|do\s+not|not|never|no|cancel|stop|skip)\s+(?:want\s+to\s+|need\s+to\s+|like\s+to\s+)?"
    r"(?:apply|applying|scholarship|nsp|nssap|ssp)\b|"
    r"(?:^|[\s,])(?:नहीं|मत|ना|रद्द|रोको|बंद)(?:[\s,.!?]|$)|"
    r"(?:^|[\s,])(?:ಬೇಡ|ಇಲ್ಲ|ನಿಲ್ಲಿಸು|ರದ್ದು|ವಜಾ)(?:[\s,.!?]|$))",
    re.IGNORECASE,
)

_SCHOLARSHIP_DOMAIN_PATTERN = re.compile(
    r"(?:\b(?:scholarship|scholarships|nsp|nssap|ssp|national\s+scholarship\s+portal)\b|"
    r"छात्रवृत्ति|स्कॉलरशिप|एनएसपी|ವಿದ್ಯಾರ್ಥಿವೇತನ|ಸ್ಕಾಲರ್‌?ಶಿಪ್|ಎನ್‌?ಎಸ್‌?ಪಿ)",
    re.IGNORECASE,
)


def _intent_mock_allowed() -> bool:
    return os.getenv("ACTIONVANI_USE_MOCK_AI", "").strip().lower() in ("1", "true", "yes", "on") or (
        os.getenv("AI_USE_MOCK", "").strip().lower() in ("1", "true", "yes", "on")
    )


def classify_user_intent(transcript: str) -> dict[str, Any]:
    """Classify citizen intent from text without silent mock fallback in live mode."""
    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("transcript must be a non-empty string.")
    if contains_restricted_secret(transcript):
        raise ValueError("Sensitive credentials cannot be sent to intent classification.")

    fallback_reason: str | None = None
    try:
        from backend.ai.intent.service import classify_intent as real_classify

        result = real_classify(transcript)
    except (ImportError, ModuleNotFoundError) as exc:
        if not _intent_mock_allowed():
            return {
                "status": "failed",
                "intent": "unknown",
                "target_scheme": None,
                "confidence": None,
                "is_mock": False,
                "clarification_required": False,
                "fallback_reason": f"ML intent model unavailable ({exc.name}).",
                "error_message": "Intent recognition is temporarily unavailable. Please try again.",
            }
        mock_mod = _load_mock_module("intent")
        fallback_reason = f"ML intent model unavailable ({exc.name}); using explicit mock mode."
        result = mock_mod.classify_intent(transcript)
    except Exception as exc:
        if not _intent_mock_allowed():
            return {
                "status": "failed",
                "intent": "unknown",
                "target_scheme": None,
                "confidence": None,
                "is_mock": False,
                "clarification_required": False,
                "fallback_reason": f"Intent model unavailable ({type(exc).__name__}).",
                "error_message": "Intent recognition is temporarily unavailable. Please try again.",
            }
        mock_mod = _load_mock_module("intent")
        fallback_reason = f"Intent model fallback ({type(exc).__name__})."
        result = mock_mod.classify_intent(transcript)

    intent = str(_enum_val(result.get("intent"), "unknown"))
    target_scheme = _enum_val(result.get("target_scheme"))
    confidence = result.get("confidence")

    has_negation = bool(_NEGATED_SCHOLARSHIP_PATTERN.search(transcript))
    has_scholarship_domain = bool(_SCHOLARSHIP_DOMAIN_PATTERN.search(transcript))
    if has_negation:
        intent = "unknown"
        clarification_required = True
    elif has_scholarship_domain and (
        intent == "scholarship_application"
        or target_scheme in {"nsp", "ssp"}
        or (
            (intent in {"unknown", "general_government_service"} or confidence < 0.6)
            and re.search(
                r"\b(?:nsp|nssap|national\s+scholarship\s+portal|scholarship)\b|"
                r"छात्रवृत्ति|स्कॉलरशिप|एनएसपी|ವಿದ್ಯಾರ್ಥಿವೇತನ|ಸ್ಕಾಲರ್‌?ಶಿಪ್|ಎನ್‌?ಎಸ್‌?ಪಿ",
                transcript,
                re.IGNORECASE,
            )
        )
    ):
        intent = "scholarship_application"
        clarification_required = False
    else:
        clarification_required = intent == "unknown" or (
            isinstance(confidence, (int, float)) and confidence < 0.5
        )

    return {
        "status": _enum_val(result.get("status"), "success"),
        "intent": intent,
        "target_scheme": target_scheme,
        "confidence": confidence,
        "is_mock": bool(result.get("is_mock", True)),
        "clarification_required": clarification_required,
        "fallback_reason": fallback_reason,
    }


def _live_speech_mock_disabled() -> bool:
    return (
        os.getenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
        or os.getenv("ACTIONVANI_DISABLE_MOCK_SPEECH", "").strip().lower() in ("1", "true", "yes", "on")
    )


def transcribe_uploaded_audio(
    audio_path: str, language: str | None = None
) -> dict[str, Any]:
    """Transcribe an uploaded audio file via Member 4's speech module."""
    fallback_reason: str | None = None
    try:
        from backend.ai.speech.service import transcribe_audio as real_transcribe

        result = real_transcribe(audio_path, language=language)
    except (ImportError, ModuleNotFoundError) as exc:
        if _live_speech_mock_disabled():
            logger.exception("Whisper speech dependency unavailable in live mode: %s", exc)
            return {
                "status": "failed",
                "transcript": "",
                "detected_language": language or "en",
                "confidence": None,
                "is_mock": False,
                "fallback_reason": None,
                "error_message": f"Speech recognition model unavailable ({exc.name}).",
            }
        mock_mod = _load_mock_module("speech")
        fallback_reason = f"Speech model unavailable ({exc.name}); using deterministic mock."
        result = mock_mod.transcribe_audio(audio_path)
    except Exception as exc:
        logger.exception("Speech transcription failed: %s", exc)
        return {
            "status": "failed",
            "transcript": "",
            "detected_language": language or "en",
            "confidence": None,
            "is_mock": False,
            "fallback_reason": None,
            "error_message": f"Speech transcription failed ({type(exc).__name__}): {str(exc)[:200]}",
        }

    return {
        "status": _enum_val(result.get("status"), "success"),
        "transcript": str(result.get("transcript") or result.get("text") or ""),
        "detected_language": _enum_val(
            result.get("detected_language") or result.get("language"),
            language or "en",
        ),
        "confidence": result.get("confidence"),
        "is_mock": bool(result.get("is_mock", True)),
        "fallback_reason": fallback_reason,
    }


def extract_uploaded_document(
    document_path: str,
    *,
    category_hint: str | None = None,
) -> dict[str, Any]:
    """Extract structured fields from an uploaded document via Member 4's OCR module."""
    import time

    start_t = time.monotonic()
    fallback_reason: str | None = None
    error_details: str | None = None
    try:
        from backend.ai.ocr.service import (
            extract_document_information as real_extract,
        )

        result = real_extract(document_path, category_hint=category_hint)
    except (ImportError, ModuleNotFoundError) as exc:
        if not _intent_mock_allowed():
            duration_ms = int((time.monotonic() - start_t) * 1000)
            return {
                "status": "failed",
                "document_type": "other",
                "extracted_fields": {},
                "confidence": None,
                "is_mock": False,
                "manual_review_required": True,
                "fallback_reason": f"OCR engine unavailable ({exc.name}).",
                "ocr_engine": "easyocr",
                "ocr_status": "failed",
                "extraction_status": "failed",
                "page_count": 0,
                "processing_duration_ms": duration_ms,
                "error_details": f"OCR engine unavailable ({exc.name}).",
            }
        mock_mod = _load_mock_module("ocr")
        fallback_reason = f"OCR engine unavailable ({exc.name}); using explicit mock mode."
        result = mock_mod.extract_document_information(document_path)
    except Exception as exc:
        duration_ms = int((time.monotonic() - start_t) * 1000)
        return {
            "status": "failed",
            "document_type": "other",
            "extracted_fields": {},
            "confidence": None,
            "is_mock": False,
            "manual_review_required": True,
            "fallback_reason": None,
            "ocr_engine": "easyocr",
            "ocr_status": "failed",
            "extraction_status": "failed",
            "page_count": 0,
            "processing_duration_ms": duration_ms,
            "error_details": f"{type(exc).__name__}: {str(exc)[:200]}",
        }

    duration_ms = int((time.monotonic() - start_t) * 1000)
    raw_fields = result.get("extracted_fields") or {}
    safe_fields: dict[str, dict[str, Any]] = {}
    if isinstance(raw_fields, dict):
        for key, item in raw_fields.items():
            if not isinstance(item, dict):
                continue
            val = str(item.get("value") or "")
            if contains_restricted_secret(val):
                continue
            safe_fields[str(key)] = {
                "field_name": str(item.get("field_name") or key),
                "value": val,
                "confidence": item.get("confidence"),
            }

    is_mock = bool(result.get("is_mock", True))
    status_val = str(_enum_val(result.get("status"), "success"))
    ocr_status = "mock" if is_mock else ("failed" if status_val == "error" else "completed")
    extraction_status = (
        "failed"
        if status_val == "error"
        else ("completed" if safe_fields else "review_required")
    )

    return {
        "status": status_val,
        "document_type": _enum_val(result.get("document_type"), "other"),
        "extracted_fields": safe_fields,
        "confidence": result.get("confidence"),
        "is_mock": is_mock,
        "manual_review_required": True,
        "fallback_reason": fallback_reason,
        "ocr_engine": "mock" if is_mock else "easyocr",
        "ocr_status": ocr_status,
        "extraction_status": extraction_status,
        "page_count": int(result.get("page_count") or 1),
        "processing_duration_ms": duration_ms,
        "error_details": error_details or result.get("error_message"),
        "academic_level": result.get("academic_level"),
        "secondary_document_types": result.get("secondary_document_types", []),
        "category_mismatch": bool(result.get("category_mismatch", False)),
        "expected_category": result.get("expected_category"),
        "detected_document_type": result.get("detected_document_type"),
        "category_mismatch_message": result.get("category_mismatch_message"),
    }
