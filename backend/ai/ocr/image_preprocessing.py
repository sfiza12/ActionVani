"""
ActionVani – OCR Image Preprocessing & Validation.

Responsibilities:
  - Validates document image files (existence, extension, size, resolution).
  - Enforces decompression bomb and maximum pixel limits (rejects rather than downscales).
  - Handles corrupted and unreadable image files safely.
  - Corrects EXIF rotation and converts images to RGB NumPy arrays for OCR processing.
  - Zero PII logging.
"""

import logging
import os
from typing import Tuple

import numpy as np
from PIL import Image, ImageOps

from backend.ai.common.exceptions import AIFileError, AIInputError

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


def load_and_preprocess_image(image_path: str) -> np.ndarray:
    """
    Load an image, correct EXIF orientation, convert to RGB, and return as a NumPy array.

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
            # Apply EXIF rotation if present
            transposed = ImageOps.exif_transpose(img)
            # Convert to RGB (handles RGBA, Palette, Grayscale, etc.)
            rgb_img = transposed.convert("RGB")
            arr = np.array(rgb_img, dtype=np.uint8)
            return arr
    except AIFileError:
        raise
    except Exception as exc:
        raise AIFileError(
            message=f"Failed to decode image file '{clean_path}': {exc}",
            details={"path": clean_path, "error_type": type(exc).__name__},
        ) from exc
