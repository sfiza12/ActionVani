"""
ActionVani – EasyOCR Text Recognition Engine.

Responsibilities:
  - Executes text detection and recognition on preprocessed image arrays.
  - Formats EasyOCR polygon outputs into standardized axis-aligned bounding boxes [x1, y1, x2, y2].
  - Preserves exact visual OCR confidence scores reported by the neural network.
  - Orders text blocks by visual reading order (top-to-bottom, left-to-right).
  - Handles blank, low-contrast, and zero-detection images safely.
  - Zero PII logging.
"""

from dataclasses import dataclass
import logging
from typing import Any, Dict, List, Optional, Union

import numpy as np

from backend.ai.common.exceptions import AIProcessingError
from backend.ai.ocr.model_manager import ocr_model_manager

logger = logging.getLogger(__name__)


@dataclass
class OCREngineResult:
    """Standardized output from the OCR recognition engine."""

    raw_text: str
    text_blocks: List[Dict[str, Any]]
    average_confidence: Optional[float]


def _polygon_to_bbox(polygon: List[List[Union[int, float]]]) -> List[float]:
    """
    Convert a 4-point EasyOCR polygon [[x1,y1], [x2,y2], [x3,y3], [x4,y4]]
    into an axis-aligned bounding box [min_x, min_y, max_x, max_y].
    """
    xs = [float(p[0]) for p in polygon]
    ys = [float(p[1]) for p in polygon]
    return [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)]


def run_ocr(
    image: np.ndarray,
    language_hint: str = "en",
    force_cpu: bool = False,
) -> OCREngineResult:
    """
    Execute OCR on a NumPy image array using the appropriate EasyOCR Reader.

    Args:
        image: RGB NumPy array of shape (H, W, 3) and uint8 dtype.
        language_hint: Language code ('en', 'hi', 'kn').
        force_cpu: Force CPU execution if True.

    Returns:
        OCREngineResult: Aggregated recognized text, bounding boxes, and visual confidences.

    Raises:
        AIProcessingError: If recognition fails unexpectedly.
    """
    if not isinstance(image, np.ndarray) or image.size == 0:
        return OCREngineResult(raw_text="", text_blocks=[], average_confidence=None)

    # Normalize language code
    lang = language_hint.lower() if language_hint in ("en", "hi", "kn") else "en"

    try:
        with ocr_model_manager.acquire_reader(lang_code=lang, force_cpu=force_cpu) as reader:
            # EasyOCR readtext returns: [ (polygon, text, confidence), ... ]
            raw_detections = reader.readtext(image)
    except Exception as exc:
        err_msg = str(exc)
        logger.error("OCR engine execution failed for language '%s': %s", lang, err_msg)
        raise AIProcessingError(
            message=f"OCR recognition engine failed: {err_msg}",
            details={"language": lang, "error_type": type(exc).__name__},
        ) from exc

    if not raw_detections:
        return OCREngineResult(raw_text="", text_blocks=[], average_confidence=None)

    text_blocks: List[Dict[str, Any]] = []
    confidences: List[float] = []

    for item in raw_detections:
        if len(item) < 3:
            continue
        polygon, text, conf = item[0], item[1], item[2]
        clean_text = str(text).strip()
        if not clean_text:
            continue

        bbox = _polygon_to_bbox(polygon)
        visual_conf = round(float(conf), 4)
        confidences.append(visual_conf)

        text_blocks.append(
            {
                "text": clean_text,
                "bbox": bbox,
                "confidence": visual_conf,  # Visual OCR confidence
            }
        )

    # Sort text blocks in visual reading order: top-to-bottom (y1), then left-to-right (x1)
    text_blocks.sort(key=lambda b: (round(b["bbox"][1] / 15.0), b["bbox"][0]))

    full_text = "\n".join(b["text"] for b in text_blocks)
    avg_conf = (sum(confidences) / len(confidences)) if confidences else None
    if avg_conf is not None:
        avg_conf = round(avg_conf, 4)

    return OCREngineResult(
        raw_text=full_text,
        text_blocks=text_blocks,
        average_confidence=avg_conf,
    )
