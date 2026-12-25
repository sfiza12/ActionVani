"""
ActionVani – PDF Document Processing (Digital & Scanned).

Responsibilities:
  - Inspects PDF files using PyMuPDF (fitz).
  - Handles encrypted, password-protected, and corrupted PDFs safely.
  - Enforces a 5-page processing cap and explicitly reports truncation.
  - Performs robust per-page digital text vs. scanned page classification.
  - Extracts native digital text directly (assigns confidence=None, not 1.0).
  - Rasterizes scanned pages to high-resolution (200 DPI) images for OCR.
  - Zero PII logging.
"""

import logging
import os
import string
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pymupdf  # PyMuPDF 2.1

from backend.ai.common.exceptions import AIFileError, AIInputError

logger = logging.getLogger(__name__)

# PDF file size limit (20 MB)
MAX_PDF_FILE_SIZE_BYTES = 20 * 1024 * 1024

# Maximum pages to process per PDF (Mandatory correction 3)
MAX_PDF_PAGES = int(os.getenv("ACTIONVANI_OCR_MAX_PAGES", "5"))

# Printable ASCII + common Indic Unicode ranges
_PRINTABLE_SET = set(string.printable)


@dataclass
class PageExtractionResult:
    """Represents text or image data extracted from a single PDF page."""

    page_number: int  # 1-indexed
    is_digital: bool  # True if native text was extracted, False if scanned
    raw_text: str = ""
    # List of (bbox, text, confidence) where confidence is None for digital text
    text_blocks: List[Dict[str, Any]] = field(default_factory=list)
    # Rasterized image buffer (H, W, 3) if page is scanned and requires OCR
    rasterized_image: Optional[np.ndarray] = None


@dataclass
class PDFProcessingResult:
    """Aggregated extraction result for an entire PDF document."""

    pages: List[PageExtractionResult]
    total_pages: int
    processed_pages: int
    is_truncated: bool
    truncation_notice: Optional[str] = None


def validate_pdf_path(pdf_path: str) -> str:
    """
    Validate that pdf_path is a valid non-empty string pointing to an existing PDF file.

    Raises:
        AIInputError: If path is not a string or is empty.
        AIFileError: If file does not exist, is empty, exceeds 20 MB, or lacks .pdf extension.
    """
    if not isinstance(pdf_path, str) or not pdf_path.strip():
        raise AIInputError(
            message="pdf_path must be a non-empty string.",
            details={"parameter": "pdf_path"},
        )

    clean_path = pdf_path.strip()
    _, ext = os.path.splitext(clean_path.lower())

    if ext != ".pdf":
        raise AIFileError(
            message=f"Unsupported document file extension '{ext}'. Expected '.pdf'.",
            details={"extension": ext, "expected": ".pdf"},
        )

    if not os.path.exists(clean_path):
        raise AIFileError(
            message=f"PDF file does not exist: '{clean_path}'.",
            details={"path": clean_path},
        )

    if not os.path.isfile(clean_path):
        raise AIFileError(
            message=f"Path is not a regular file: '{clean_path}'.",
            details={"path": clean_path},
        )

    file_size = os.path.getsize(clean_path)
    if file_size == 0:
        raise AIFileError(
            message=f"PDF file is empty (0 bytes): '{clean_path}'.",
            details={"path": clean_path, "file_size": 0},
        )

    if file_size > MAX_PDF_FILE_SIZE_BYTES:
        raise AIFileError(
            message=(
                f"PDF file size ({file_size / (1024 * 1024):.2f} MB) exceeds "
                f"the 20 MB limit."
            ),
            details={"path": clean_path, "file_size_bytes": file_size},
        )

    return clean_path


def _is_page_digital_text(page: pymupdf.Page) -> Tuple[bool, str]:
    """
    Robust per-page determination of whether a PDF page contains native digital text
    or is a scanned document / image.

    Criteria (Mandatory correction 6):
      - Character count of stripped text.
      - Word count and token density.
      - Ratio of printable/meaningful characters vs gibberish.
      - Presence of embedded raster images.

    Returns:
        Tuple of (is_digital: bool, cleaned_text: str)
    """
    raw_text = page.get_text("text") or ""
    clean_text = raw_text.strip()
    char_count = len(clean_text)

    # If completely empty, definitely scanned / blank
    if char_count == 0:
        return False, ""

    words = [w for w in clean_text.split() if w]
    word_count = len(words)

    # Check printable ratio
    printable_count = sum(1 for c in clean_text if c in _PRINTABLE_SET or ord(c) > 127)
    printable_ratio = (printable_count / char_count) if char_count > 0 else 0.0

    images = page.get_images()
    has_large_image = len(images) > 0

    # Strong digital indicators:
    # 1. At least 60 non-whitespace characters
    # 2. At least 8 distinct whitespace-delimited words
    # 3. High printable ratio (> 85%)
    if char_count >= 60 and word_count >= 8 and printable_ratio >= 0.85:
        # Check if text is just a repeating watermark overlay on a scanned form
        # (e.g. "CONFIDENTIAL" or page number repeated)
        unique_words = set(words)
        if len(unique_words) >= 5:
            return True, clean_text

    # If text is very sparse (< 40 chars) or few words and images exist, treat as scanned
    if has_large_image:
        return False, clean_text

    # Fallback: if moderate text exists (> 30 chars, >= 5 words) with high printable ratio, treat as digital
    if char_count >= 30 and word_count >= 5 and printable_ratio >= 0.85:
        return True, clean_text

    return False, clean_text


def _render_page_to_numpy(page: pymupdf.Page, dpi: int = 200) -> np.ndarray:
    """
    Render a PDF page to a high-resolution RGB NumPy array for visual OCR.
    """
    pix = page.get_pixmap(dpi=dpi)
    # PyMuPDF pixmap buffer to numpy array
    img_array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
        pix.height, pix.width, pix.n
    )

    # Ensure 3-channel RGB
    if pix.n == 4:  # RGBA
        img_array = img_array[:, :, :3]
    elif pix.n == 1:  # Grayscale
        img_array = np.stack([img_array[:, :, 0]] * 3, axis=-1)

    return np.ascontiguousarray(img_array)


def process_pdf(pdf_path: str) -> PDFProcessingResult:
    """
    Process a PDF file, extracting digital text directly and rasterizing scanned pages.

    Args:
        pdf_path: Path to the local PDF file.

    Returns:
        PDFProcessingResult: Extracted text and image pages with truncation info.

    Raises:
        AIFileError: If file is missing, empty, encrypted, or corrupted.
    """
    clean_path = validate_pdf_path(pdf_path)

    try:
        doc = pymupdf.open(clean_path)
    except Exception as exc:
        raise AIFileError(
            message=f"Failed to open PDF file '{clean_path}': corrupted or unreadable format.",
            details={"path": clean_path, "error": str(exc)},
        ) from exc

    try:
        # Check encryption (Mandatory requirement)
        if doc.is_encrypted:
            raise AIFileError(
                message="PDF document is encrypted or password-protected and cannot be processed.",
                details={"path": clean_path, "encrypted": True},
            )

        total_pages = doc.page_count
        if total_pages == 0:
            raise AIFileError(
                message=f"PDF document has 0 pages: '{clean_path}'.",
                details={"path": clean_path, "page_count": 0},
            )

        # Enforce page limit (Mandatory correction 3)
        is_truncated = total_pages > MAX_PDF_PAGES
        pages_to_process = min(total_pages, MAX_PDF_PAGES)
        truncation_notice = None
        if is_truncated:
            truncation_notice = (
                f"Document exceeded the {MAX_PDF_PAGES}-page processing limit; "
                f"only the first {MAX_PDF_PAGES} of {total_pages} pages were processed."
            )
            logger.warning("PDF processing: %s (path: %s)", truncation_notice, clean_path)

        page_results: List[PageExtractionResult] = []

        for page_idx in range(pages_to_process):
            page_num = page_idx + 1
            page = doc.load_page(page_idx)

            is_digital, clean_text = _is_page_digital_text(page)

            if is_digital:
                # Extract text blocks with bounding boxes: (x0, y0, x1, y1, text, block_no, block_type)
                blocks_raw = page.get_text("blocks")
                text_blocks = []
                for b in blocks_raw:
                    if len(b) >= 5 and b[4].strip():
                        text_blocks.append(
                            {
                                "text": b[4].strip(),
                                "bbox": [float(b[0]), float(b[1]), float(b[2]), float(b[3])],
                                "confidence": None,  # Mandatory correction 1: None for digital text
                            }
                        )

                page_results.append(
                    PageExtractionResult(
                        page_number=page_num,
                        is_digital=True,
                        raw_text=clean_text,
                        text_blocks=text_blocks,
                        rasterized_image=None,
                    )
                )
            else:
                # Scanned page: rasterize to image for downstream visual OCR
                rasterized = _render_page_to_numpy(page, dpi=200)
                page_results.append(
                    PageExtractionResult(
                        page_number=page_num,
                        is_digital=False,
                        raw_text="",
                        text_blocks=[],
                        rasterized_image=rasterized,
                    )
                )

        return PDFProcessingResult(
            pages=page_results,
            total_pages=total_pages,
            processed_pages=pages_to_process,
            is_truncated=is_truncated,
            truncation_notice=truncation_notice,
        )

    finally:
        doc.close()
