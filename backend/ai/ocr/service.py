"""
ActionVani – Real OCR & Document Information Extraction Service.

Pipeline:
  1. Input validation (path string, existence, file extension, 20 MB size limit).
  2. Mock-mode dispatch: returns deterministic mock if mock mode is active.
  3. Format routing:
     - PDF: pdf_processor (digital text extraction + scanned page rasterization, 5-page cap).
     - Images: image_preprocessing (decompression bomb check, 25 MP limit, EXIF orientation).
  4. Recognition: engine.run_ocr on scanned pages or direct images.
  5. Information Extraction: document_extractor (multilingual anchors, spatial layout, semantic validation).
  6. Return DocumentExtractionResponse with measured execution time and is_mock=False.

Guarantees:
  - Frozen signature: extract_document_information(document_path: str) -> dict
  - Never logs personal document contents (zero PII logging).
  - Digital PDF text confidence is None, not 1.0 (never fabricated).
  - Truncated PDFs explicitly report truncation notice.
"""

import logging
import os
import time
from typing import Any, Dict, List, Optional

from backend.ai.common.config import ai_config
from backend.ai.common.exceptions import (
    AIFileError,
    AIInputError,
    AIModelUnavailableError,
    AIProcessingError,
)
from backend.ai.common.schemas import (
    AIResponseStatus,
    DocumentExtractionResponse,
    DocumentType,
    ExtractedField,
)
from backend.ai.ocr.document_extractor import document_extractor
from backend.ai.ocr.engine import run_ocr
from backend.ai.ocr.image_preprocessing import (
    SUPPORTED_IMAGE_EXTENSIONS,
    load_and_preprocess_image,
    validate_image_path,
)
from backend.ai.ocr.pdf_processor import process_pdf, validate_pdf_path

logger = logging.getLogger(__name__)

# Complete list of supported document extensions
SUPPORTED_EXTENSIONS = SUPPORTED_IMAGE_EXTENSIONS + (".pdf",)


def _is_mock_mode() -> bool:
    """Check if mock mode is enabled via config or environment variables."""
    if ai_config.use_mock_data:
        return True
    env_mock = (
        os.getenv("ACTIONVANI_USE_MOCK_AI", "")
        or os.getenv("AI_USE_MOCK", "")
        or os.getenv("ACTIONVANI_AI_USE_MOCK", "")
    )
    return env_mock.strip().lower() in ("true", "1", "yes", "on")


def extract_document_information(document_path: str) -> dict:
    """
    Public integration entrypoint for document OCR and structured information extraction.

    Conforms strictly to Member 3 integration contract:
        extract_document_information(document_path: str) -> dict

    Args:
        document_path: Path string to the local document image or PDF file.

    Returns:
        dict: DocumentExtractionResponse-compliant dictionary.

    Raises:
        AIInputError: If document_path is not a non-empty string.
        AIFileError: If file is missing, empty, exceeds 20 MB, or has an unsupported extension.
        AIModelUnavailableError: If OCR model weights are missing and download is disabled.
    """
    # --- Input Validation ---
    if not isinstance(document_path, str) or not document_path.strip():
        raise AIInputError(
            message="document_path must be a non-empty string.",
            details={"parameter": "document_path"},
        )

    clean_path = document_path.strip()
    _, ext = os.path.splitext(clean_path.lower())

    if ext not in SUPPORTED_EXTENSIONS:
        raise AIFileError(
            message=(
                f"Unsupported document file extension '{ext}'. "
                f"Supported: {', '.join(SUPPORTED_EXTENSIONS)}."
            ),
            details={"extension": ext, "supported": list(SUPPORTED_EXTENSIONS)},
        )

    # --- Mock Mode Dispatch ---
    if _is_mock_mode():
        from backend.ai.ocr.mock import extract_document_information as mock_extract

        return mock_extract(document_path=clean_path)

    start_time = time.monotonic()

    # Verify file exists and is not empty before processing
    if not os.path.exists(clean_path):
        raise AIFileError(
            message=f"Document file does not exist: '{clean_path}'.",
            details={"path": clean_path},
        )
    if os.path.getsize(clean_path) == 0:
        raise AIFileError(
            message=f"Document file is empty (0 bytes): '{clean_path}'.",
            details={"path": clean_path, "file_size": 0},
        )

    full_text_parts: List[str] = []
    aggregated_blocks: List[Dict[str, Any]] = []
    visual_confidences: List[float] = []
    truncation_notice: Optional[str] = None
    default_lang = ai_config.default_language or "en"

    try:
        # --- PDF Processing Branch ---
        if ext == ".pdf":
            pdf_result = process_pdf(clean_path)
            if pdf_result.is_truncated and pdf_result.truncation_notice:
                truncation_notice = pdf_result.truncation_notice

            for page in pdf_result.pages:
                if page.is_digital:
                    # Digital text page
                    if page.raw_text:
                        full_text_parts.append(page.raw_text)
                    aggregated_blocks.extend(page.text_blocks)
                elif page.rasterized_image is not None:
                    # Scanned page requiring visual OCR
                    ocr_res = run_ocr(
                        image=page.rasterized_image,
                        language_hint=default_lang,
                    )
                    if ocr_res.raw_text:
                        full_text_parts.append(ocr_res.raw_text)
                    aggregated_blocks.extend(ocr_res.text_blocks)
                    if ocr_res.average_confidence is not None:
                        visual_confidences.append(ocr_res.average_confidence)

        # --- Image Processing Branch ---
        else:
            image_array = load_and_preprocess_image(clean_path)
            ocr_res = run_ocr(
                image=image_array,
                language_hint=default_lang,
            )
            if ocr_res.raw_text:
                full_text_parts.append(ocr_res.raw_text)
            aggregated_blocks.extend(ocr_res.text_blocks)
            if ocr_res.average_confidence is not None:
                visual_confidences.append(ocr_res.average_confidence)

        combined_text = "\n\n".join(full_text_parts).strip()

        # --- Structured Information Extraction ---
        extraction_res = document_extractor.extract(
            full_text=combined_text,
            text_blocks=aggregated_blocks,
        )

        overall_avg_conf = (
            (sum(visual_confidences) / len(visual_confidences))
            if visual_confidences
            else extraction_res.average_confidence
        )

        # Resolve confidence threshold safely from configuration (default 0.50)
        conf_threshold = 0.50
        if hasattr(ai_config, "ocr") and ai_config.ocr is not None:
            if getattr(ai_config.ocr, "confidence_threshold", None) is not None:
                conf_threshold = float(ai_config.ocr.confidence_threshold)

        # Condition D: Low overall OCR confidence (None is preserved and not treated as zero)
        is_low_confidence = (
            overall_avg_conf is not None and overall_avg_conf < conf_threshold
        )

        # Condition E: No structured fields extracted
        has_no_extracted_fields = len(extraction_res.extracted_fields) == 0

        # Condition F: Unknown document type (DocumentType.OTHER)
        is_unknown_doc_type = extraction_res.document_type == DocumentType.OTHER

        # Unified manual review decision across all safety conditions (A through F)
        requires_review = (
            extraction_res.requires_user_review  # Condition A: Extractor requested review
            or truncation_notice is not None     # Condition B: PDF truncation
            or len(extraction_res.unreadable_fields) > 0  # Condition C: Unreadable fields
            or is_low_confidence                 # Condition D: Low overall OCR confidence
            or has_no_extracted_fields           # Condition E: No structured fields extracted
            or is_unknown_doc_type               # Condition F: Unknown document type
        )

        elapsed = round(time.monotonic() - start_time, 4)

        status = AIResponseStatus.PARTIAL if requires_review else AIResponseStatus.SUCCESS

        response = DocumentExtractionResponse(
            status=status,
            document_type=extraction_res.document_type,
            extracted_text=combined_text,
            raw_text=combined_text,
            extracted_fields=extraction_res.extracted_fields,
            unreadable_fields=extraction_res.unreadable_fields,
            requires_user_review=requires_review,
            confidence=overall_avg_conf,
            is_mock=False,
            processing_time_seconds=elapsed,
            error_message=truncation_notice,
        )
        return response.model_dump()

    except (AIInputError, AIFileError, AIModelUnavailableError):
        # Explicit contract errors are re-raised
        raise
    except Exception as exc:
        logger.error("Document extraction failed for '%s': %s", clean_path, exc)
        elapsed = round(time.monotonic() - start_time, 4)
        response = DocumentExtractionResponse(
            status=AIResponseStatus.ERROR,
            document_type=DocumentType.OTHER,
            extracted_text="",
            raw_text="",
            extracted_fields={},
            unreadable_fields=[],
            requires_user_review=True,
            confidence=None,
            is_mock=False,
            processing_time_seconds=elapsed,
            error_message=f"Document extraction processing error: {exc}",
        )
        return response.model_dump()
