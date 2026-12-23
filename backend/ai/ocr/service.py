"""
ActionVani – Real OCR & Document Information Extraction Service.

Pipeline:
  1. Input validation (path string, existence, file extension, 20 MB size limit).
  2. Mock-mode dispatch: returns deterministic mock if mock mode is active.
  3. Format routing:
     - PDF: pdf_processor (digital text extraction + scanned page rasterization, 5-page cap).
     - Images: image_preprocessing (decompression bomb check, 25 MP limit, EXIF orientation,
               conservative 2× Lanczos upscaling for small images).
  4. Recognition: engine.run_ocr on scanned pages or direct images.
  5. Bilingual fallback (Phase 2B):
     - If the initial English result is classified as OTHER or has low confidence,
       and Hindi-English weights are locally available, the Hindi-English reader is
       attempted.  The result with better classification or more extracted fields is
       selected.  Phase 1 manual-review conditions are applied to whichever result is
       chosen.  If the bilingual attempt fails, the original English result is preserved.
  6. Information Extraction: document_extractor (multilingual anchors, spatial layout, semantic validation).
  7. Return DocumentExtractionResponse with measured execution time and is_mock=False.

Guarantees:
  - Frozen signature: extract_document_information(document_path: str) -> dict
  - Never logs personal document contents (zero PII logging).
  - Digital PDF text confidence is None, not 1.0 (never fabricated).
  - Truncated PDFs explicitly report truncation notice.
  - Bilingual fallback never downloads models automatically.
  - Bilingual fallback failure preserves the original English result.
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
from backend.ai.ocr.model_manager import ocr_model_manager
from backend.ai.ocr.pdf_processor import process_pdf, validate_pdf_path

logger = logging.getLogger(__name__)

# Complete list of supported document extensions
SUPPORTED_EXTENSIONS = SUPPORTED_IMAGE_EXTENSIONS + (".pdf",)

# ---------------------------------------------------------------------------
# Bilingual fallback configuration
# ---------------------------------------------------------------------------
#
# Phase 2B: When initial English OCR returns DocumentType.OTHER or has
# confidence below the confidence threshold, the pipeline checks whether the
# Hindi-English reader weights are available locally.  If they are, a second
# OCR pass is attempted with the Hindi-English reader.
#
# The "better" result is selected using the following scoring heuristic:
#   1. A known document type (not OTHER) scores +2.
#   2. Each extracted structured field scores +1.
#   3. A higher average OCR confidence (up to +1 fractional point) is added.
#
# If the bilingual attempt raises ANY exception (missing weights, CUDA OOM,
# EasyOCR initialization failure), the original English result is used and the
# exception is logged at WARNING level — it is never propagated to the caller.
#
# This avoids keeping both readers in GPU memory simultaneously: the model
# manager's existing single-active-reader lifecycle ensures the English reader
# is unloaded before the Hindi-English reader is loaded.
#
# No automatic model downloads are performed; the check uses the model
# manager's existing _are_weights_present() method.

_BILINGUAL_FALLBACK_LANG = "hi"  # Hindi-English reader key in model_manager


def _score_ocr_result(
    full_text: str,
    extracted_fields: dict,
    document_type: "DocumentType",
    avg_confidence: Optional[float],
) -> float:
    """
    Compute a simple scalar score for comparing two OCR results.

    Higher is better.  The score is not a probability; it is a comparison
    heuristic only and must not be surfaced to the user.
    """
    from backend.ai.common.schemas import DocumentType as DT  # local to avoid circular
    score = 0.0
    if document_type != DT.OTHER:
        score += 2.0
    score += len(extracted_fields)
    if avg_confidence is not None:
        score += avg_confidence  # adds up to 1.0
    return score


def _run_bilingual_fallback_if_beneficial(
    image_array: "Any",
    en_full_text: str,
    en_text_blocks: "List[Dict[str, Any]]",
    en_avg_confidence: Optional[float],
    conf_threshold: float,
    preferred_fallback_lang: Optional[str] = None,
) -> "Optional[tuple]":
    """
    Attempt a bilingual Hindi-English OCR pass when the English result is
    likely to be insufficient.

    Returns:
        (full_text, text_blocks, avg_confidence) tuple from the bilingual
        pass if it scores better than the English result, otherwise None.

    Never raises: any exception is caught, logged, and returns None.
    """
    from backend.ai.common.schemas import DocumentType as DT  # avoid circular import

    # Pre-classify the English result to decide whether fallback is worth trying
    en_extraction = document_extractor.extract(
        full_text=en_full_text, text_blocks=en_text_blocks
    )
    en_is_weak = (
        en_extraction.document_type == DT.OTHER
        or (en_avg_confidence is not None and en_avg_confidence < conf_threshold)
    )

    if not en_is_weak:
        logger.debug("Bilingual fallback skipped: English OCR result is sufficiently reliable.")
        return None

    fallback_lang = (
        preferred_fallback_lang
        if preferred_fallback_lang in {"hi", "kn"}
        else _BILINGUAL_FALLBACK_LANG
    )

    # Check whether bilingual weights are locally available (no downloads)
    if not ocr_model_manager._are_weights_present(fallback_lang):
        logger.debug(
            "Bilingual fallback skipped: %s weights not present locally.",
            fallback_lang,
        )
        return None

    logger.info(
        "English OCR produced weak result (doc_type=%s, conf=%s). "
        "Attempting %s-en bilingual fallback.",
        en_extraction.document_type,
        en_avg_confidence,
        fallback_lang,
    )

    try:
        bi_ocr_res = run_ocr(image=image_array, language_hint=fallback_lang)
    except Exception as exc:
        logger.warning(
            "Bilingual OCR fallback failed (%s: %s). Retaining English result.",
            type(exc).__name__,
            exc,
        )
        return None

    # Compare the two results using the scoring heuristic
    bi_extraction = document_extractor.extract(
        full_text=bi_ocr_res.raw_text or "",
        text_blocks=bi_ocr_res.text_blocks,
    )

    en_score = _score_ocr_result(
        en_full_text,
        en_extraction.extracted_fields,
        en_extraction.document_type,
        en_avg_confidence,
    )
    bi_score = _score_ocr_result(
        bi_ocr_res.raw_text or "",
        bi_extraction.extracted_fields,
        bi_extraction.document_type,
        bi_ocr_res.average_confidence,
    )

    logger.debug(
        "OCR result scores — English: %.3f | Bilingual: %.3f", en_score, bi_score
    )

    if bi_score > en_score:
        logger.info(
            "Bilingual result selected (score %.3f > %.3f).",
            bi_score,
            en_score,
        )
        return (
            bi_ocr_res.raw_text or "",
            bi_ocr_res.text_blocks,
            bi_ocr_res.average_confidence,
        )

    logger.debug("English result retained (score %.3f >= bilingual %.3f).", en_score, bi_score)
    return None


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


def extract_document_information(
    document_path: str,
    *,
    category_hint: Optional[str] = None,
    language_hint: Optional[str] = None,
) -> dict:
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
    default_lang = (language_hint or ai_config.default_language or "en").strip().lower()
    if default_lang not in {"en", "hi", "kn"}:
        default_lang = "en"

    # Resolve confidence threshold before the try block so it is available
    # in the bilingual fallback helper inside the image branch.
    conf_threshold = 0.50
    if hasattr(ai_config, "ocr") and ai_config.ocr is not None:
        if getattr(ai_config.ocr, "confidence_threshold", None) is not None:
            conf_threshold = float(ai_config.ocr.confidence_threshold)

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

            # --- Phase 2B: Bilingual fallback for uncertain English results ---
            # Only attempted for image paths (not PDFs, which may mix digital text
            # and rasterized pages with complex state to re-process).
            fallback = _run_bilingual_fallback_if_beneficial(
                image_array=image_array,
                en_full_text=ocr_res.raw_text or "",
                en_text_blocks=ocr_res.text_blocks,
                en_avg_confidence=ocr_res.average_confidence,
                conf_threshold=conf_threshold,
            )
            if fallback is not None:
                # Replace English result with the superior bilingual result
                bi_text, bi_blocks, bi_conf = fallback
                full_text_parts = [bi_text] if bi_text else []
                aggregated_blocks = bi_blocks
                visual_confidences = [bi_conf] if bi_conf is not None else []

        combined_text = "\n\n".join(full_text_parts).strip()

        # --- Structured Information Extraction ---
        extraction_res = document_extractor.extract(
            full_text=combined_text,
            text_blocks=aggregated_blocks,
            category_hint=category_hint,
        )

        overall_avg_conf = (
            (sum(visual_confidences) / len(visual_confidences))
            if visual_confidences
            else extraction_res.average_confidence
        )

        # Resolve confidence threshold safely from configuration (default 0.50)
        # NOTE: conf_threshold is now computed before the try block; this comment
        # is retained for documentation purposes only.

        # Condition D: Low overall OCR confidence (None is preserved and not treated as zero)
        is_low_confidence = (
            overall_avg_conf is not None and overall_avg_conf < conf_threshold
        )

        is_visual_artifact = extraction_res.document_type in (
            DocumentType.PHOTOGRAPH,
            DocumentType.SIGNATURE,
        )
        # Condition E: No structured fields extracted (not applicable to visual-only photos/signatures)
        has_no_extracted_fields = (not is_visual_artifact) and (
            len(extraction_res.extracted_fields) == 0
        )

        # Condition F: Unknown document type (DocumentType.OTHER)
        is_unknown_doc_type = extraction_res.document_type == DocumentType.OTHER
        is_category_mismatch = bool(getattr(extraction_res, "category_mismatch", False))

        # Unified manual review decision across all safety conditions (A through G)
        requires_review = (
            extraction_res.requires_user_review  # Condition A: Extractor requested review
            or truncation_notice is not None     # Condition B: PDF truncation
            or len(extraction_res.unreadable_fields) > 0  # Condition C: Unreadable fields
            or is_low_confidence                 # Condition D: Low overall OCR confidence
            or has_no_extracted_fields           # Condition E: No structured fields extracted
            or is_unknown_doc_type               # Condition F: Unknown document type
            or is_category_mismatch              # Condition G: Category hint disagrees with content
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
        out = response.model_dump()
        out["academic_level"] = getattr(extraction_res, "academic_level", None)
        out["secondary_document_types"] = getattr(
            extraction_res, "secondary_document_types", []
        )
        out["category_mismatch"] = is_category_mismatch
        out["expected_category"] = getattr(extraction_res, "expected_category", None)
        out["detected_document_type"] = getattr(
            extraction_res, "detected_document_type", extraction_res.document_type.value
        )
        out["category_mismatch_message"] = getattr(
            extraction_res, "category_mismatch_message", None
        )
        return out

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
