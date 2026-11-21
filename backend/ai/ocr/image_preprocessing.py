"""
ActionVani – OCR Image Preprocessing & Validation.

Responsibilities:
  - Validates document image files (existence, extension, size, resolution).
  - Enforces decompression bomb and maximum pixel limits (rejects rather than downscales).
  - Handles corrupted and unreadable image files safely.
  - Corrects EXIF rotation and converts images to RGB NumPy arrays for OCR processing.
  - Applies conservative low-resolution upscaling (2× Lanczos) for small images whose
    minimum dimension is below UPSCALE_MIN_DIMENSION_THRESHOLD, improving CRAFT text
    detector performance on card-sized scans (e.g. 457 × 317 px Aadhaar-style images).
  - Composites RGBA / transparent images onto a white background before RGB conversion.
  - Zero PII logging.
"""

import logging
import os
from typing import Tuple

import numpy as np
from PIL import Image, ImageOps

from backend.ai.common.exceptions import AIFileError, AIInputError

# ---------------------------------------------------------------------------
# Low-resolution upscaling configuration
# ---------------------------------------------------------------------------
#
# Phase 2B: If the minimum image dimension (min of width, height) is below this
# threshold, the image is upscaled 2× using Lanczos resampling before recognition.
#
# Rationale: EasyOCR's CRAFT text detector performs best when character glyph
# heights are ~24–32 px.  On typical government identity cards (457 × 317 px),
# body text glyphs are only 6–9 px, causing stroke confusion.  2× Lanczos
# upscaling raises glyph heights to ~14–18 px, significantly reducing
# misrecognition (e.g. digit '8' read as '3').
#
# Conservative threshold choice:
#   - The failing image is 457 × 317 px (min = 317).
#   - The existing test suite uses images as small as 10 × 10 px (created
#     purely for validation logic – not OCR quality).  To avoid bloating
#     those in-memory arrays, the threshold is set to 400 px so that only
#     real-world small documents are upscaled.
#   - Images with min_dim ≥ 400 px are already large enough for CRAFT and
#     are left unchanged.
#   - The post-upscale pixel count is re-validated against MAX_IMAGE_PIXELS.
#
# This constant is intentionally not configurable via env-var; changing it
# should be done deliberately with a code review.
UPSCALE_MIN_DIMENSION_THRESHOLD: int = 400

# Upscale factor applied when min dimension is below the threshold.
UPSCALE_FACTOR: int = 2

logger = logging.getLogger(__name__)

# Supported image file extensions
SUPPORTED_IMAGE_EXTENSIONS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tiff",
    ".tif",
    ".webp",
)

# File size limit (20 MB)
MAX_IMAGE_FILE_SIZE_BYTES = 20 * 1024 * 1024

# Resolution limit: 25 Megapixels (e.g. 5000 x 5000)
# Mandatory correction: images exceeding this limit are rejected to prevent memory exhaustion
MAX_IMAGE_PIXELS = int(os.getenv("ACTIONVANI_OCR_MAX_PIXELS", "25000000"))

# Configure PIL decompression bomb ceiling
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS * 2


def validate_image_path(image_path: str) -> str:
    """
    Validate that image_path is a valid non-empty string with a supported extension.

    Args:
        image_path: Local filesystem path to the image.

    Returns:
        str: Cleaned, absolute or normalized path.

    Raises:
        AIInputError: If path is not a string or is empty.
        AIFileError: If file does not exist, is not a file, or has unsupported extension.
    """
    if not isinstance(image_path, str) or not image_path.strip():
        raise AIInputError(
            message="image_path must be a non-empty string.",
            details={"parameter": "image_path"},
        )

    clean_path = image_path.strip()
    _, ext = os.path.splitext(clean_path.lower())

    if ext not in SUPPORTED_IMAGE_EXTENSIONS:
        raise AIFileError(
            message=(
                f"Unsupported image file extension '{ext}'. "
                f"Supported: {', '.join(SUPPORTED_IMAGE_EXTENSIONS)}."
            ),
            details={"extension": ext, "supported": list(SUPPORTED_IMAGE_EXTENSIONS)},
        )

    if not os.path.exists(clean_path):
        raise AIFileError(
            message=f"Image file does not exist: '{clean_path}'.",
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
            message=f"Image file is empty (0 bytes): '{clean_path}'.",
            details={"path": clean_path, "file_size": 0},
        )

    if file_size > MAX_IMAGE_FILE_SIZE_BYTES:
        raise AIFileError(
            message=(
                f"Image file size ({file_size / (1024 * 1024):.2f} MB) exceeds "
                f"the 20 MB limit."
            ),
            details={"path": clean_path, "file_size_bytes": file_size},
        )

    return clean_path


def get_image_dimensions(image_path: str) -> Tuple[int, int]:
    """
    Safely inspect image dimensions (width, height) without decoding all pixels.

    Raises:
        AIFileError: If file is corrupted or dimensions exceed MAX_IMAGE_PIXELS.
    """
    try:
        with Image.open(image_path) as img:
            width, height = img.size
    except Exception as exc:
        raise AIFileError(
            message=f"Corrupted or invalid image file: '{image_path}'.",
            details={"path": image_path, "error": str(exc)},
        ) from exc

    total_pixels = width * height
    if total_pixels > MAX_IMAGE_PIXELS:
        raise AIFileError(
            message=(
                f"Image resolution ({width}x{height} = {total_pixels:,} pixels) "
                f"exceeds maximum allowed limit of {MAX_IMAGE_PIXELS:,} pixels."
            ),
            details={
                "width": width,
                "height": height,
                "total_pixels": total_pixels,
                "max_pixels": MAX_IMAGE_PIXELS,
            },
        )

    return width, height


def _composite_rgba_on_white(img: Image.Image) -> Image.Image:
    """
    Composite an RGBA / transparent image onto a white RGB background.

    This prevents transparent regions from collapsing to black (or garbage
    values) when the image is later converted to RGB, which could confuse the
    OCR text detector.

    Args:
        img: A Pillow image in any mode.

    Returns:
        Image.Image: Pillow image in RGBA mode composited onto white,
                     ready for final .convert("RGB").
    """
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])  # alpha channel as mask
        return background
    return img


def _apply_conservative_upscaling(img: Image.Image) -> Image.Image:
    """
    Apply 2× Lanczos upscaling when the minimum image dimension is below
    UPSCALE_MIN_DIMENSION_THRESHOLD.

    Post-upscale pixel count is verified against MAX_IMAGE_PIXELS to guard
    against accidental memory exhaustion.  If the upscaled image would
    exceed the limit it is returned at the original size (upscaling is
    silently skipped so the pipeline can still run, albeit at lower quality).

    Args:
        img: A Pillow image (after EXIF correction, before RGB conversion).

    Returns:
        Image.Image: Upscaled image, or the original image if upscaling is
                     not applicable or would exceed the pixel limit.
    """
    w, h = img.size
    min_dim = min(w, h)
    if min_dim >= UPSCALE_MIN_DIMENSION_THRESHOLD:
        return img  # Already large enough — no upscaling needed.

    new_w = w * UPSCALE_FACTOR
    new_h = h * UPSCALE_FACTOR

    if new_w * new_h > MAX_IMAGE_PIXELS:
        logger.warning(
            "Upscaling skipped: %dx%d → %dx%d would exceed MAX_IMAGE_PIXELS (%d). "
            "Proceeding with original dimensions.",
            w, h, new_w, new_h, MAX_IMAGE_PIXELS,
        )
        return img

    logger.debug(
        "Applying 2× Lanczos upscaling: %dx%d → %dx%d (min_dim %d < threshold %d).",
        w, h, new_w, new_h, min_dim, UPSCALE_MIN_DIMENSION_THRESHOLD,
    )
    return img.resize((new_w, new_h), Image.LANCZOS)


def load_and_preprocess_image(image_path: str) -> np.ndarray:
    """
    Load an image, correct EXIF orientation, composite transparency, apply
    conservative low-resolution upscaling, convert to RGB, and return as a
    NumPy array.

    Changes from Phase 2A audit:
      - RGBA / transparent images are composited onto a white background
        before RGB conversion to prevent artefacts.
      - Images whose minimum dimension is below UPSCALE_MIN_DIMENSION_THRESHOLD
        (400 px) are upscaled 2× with Lanczos resampling.  This improves
        CRAFT glyph detection on small government-card scans without
        modifying larger documents.

    Args:
        image_path: Local filesystem path to the image.

    Returns:
        np.ndarray: RGB image buffer with shape (H, W, 3) and uint8 dtype.

    Raises:
        AIFileError: If loading, validation, or format conversion fails.
    """
    clean_path = validate_image_path(image_path)
    # Check dimensions and corruption before decoding
    get_image_dimensions(clean_path)

    try:
        with Image.open(clean_path) as img:
            # 1. Correct EXIF orientation (preserves existing behaviour)
            transposed = ImageOps.exif_transpose(img)

            # 2. Composite transparency onto white background (Phase 2B)
            composited = _composite_rgba_on_white(transposed)

            # 3. Conservative 2× Lanczos upscaling for low-resolution images (Phase 2B)
            upscaled = _apply_conservative_upscaling(composited)

            # 4. Final RGB conversion (handles Palette, Grayscale, etc.)
            rgb_img = upscaled.convert("RGB")
            arr = np.array(rgb_img, dtype=np.uint8)
            return arr
    except AIFileError:
        raise
    except Exception as exc:
        raise AIFileError(
            message=f"Failed to decode image file '{clean_path}': {exc}",
            details={"path": clean_path, "error_type": type(exc).__name__},
        ) from exc
