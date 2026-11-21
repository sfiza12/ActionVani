"""
ActionVani – EasyOCR Thread-Safe Model Lifecycle Manager.

Responsibilities:
  - Manages lazy loading of EasyOCR reader instances.
  - Enforces a Single Active GPU Reader lifecycle with thread-safe reference counting.
  - Never unloads an OCR reader while an active inference request is executing.
  - Explicitly controls weight downloads: checks local cache before loading.
    Raises AIModelUnavailableError if weights are missing and download is disabled.
  - Provides automatic CPU fallback if CUDA out-of-memory or initialization errors occur.
  - Zero model loading occurs on module import.
"""

from contextlib import contextmanager
import gc
import logging
import os
import threading
from typing import Any, Dict, Generator, List, Optional, Set

from backend.ai.common.exceptions import AIModelUnavailableError, AIProcessingError

logger = logging.getLogger(__name__)

# Supported reader language combinations (ISO 639 codes)
# Note: EasyOCR requires separate readers for Devanagari and Kannada scripts
READER_LANGUAGE_CONFIGS: Dict[str, List[str]] = {
    "en": ["en"],
    "hi": ["hi", "en"],
    "kn": ["kn", "en"],
}

# Mapping from language code to required weight filenames in ~/.EasyOCR/model/
#
# Verified against EasyOCR v1.7.x config (easyocr.config.recognition_models):
#   - 'en'  → gen2['english_g2']  → filename: 'english_g2.pth'    (unchanged)
#   - 'hi'  → gen1['devanagari_g1'] → filename: 'devanagari.pth'  (corrected: was 'devanagari_g1.pth')
#   - 'kn'  → gen2['kannada_g2']  → filename: 'kannada.pth'       (corrected: was 'kannada_g2.pth')
#
# Verification method:
#   import easyocr.config as c
#   {k: v['filename'] for grp in c.recognition_models.values() for k, v in grp.items()
#    if any(x in k for x in ('english', 'devanagari', 'kannada'))}
EXPECTED_MODEL_WEIGHTS: Dict[str, List[str]] = {
    "en": ["craft_mlt_25k.pth", "english_g2.pth"],
    "hi": ["craft_mlt_25k.pth", "devanagari.pth"],
    "kn": ["craft_mlt_25k.pth", "kannada.pth"],
}


class ModelManager:
    """
    Thread-safe model lifecycle manager for EasyOCR.

    Guarantees:
      1. At most ONE EasyOCR reader is resident in GPU memory at any time.
      2. Thread-safe reader checkout via contextmanager: active readers are never
         unloaded or replaced while in use by another thread.
      3. Missing weights raise AIModelUnavailableError when downloads are disabled,
         preventing any EasyOCR reader construction or network requests.
      4. Automatic fallback to CPU if CUDA OOM occurs.
    """

    def __init__(self, download_enabled: Optional[bool] = None) -> None:
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._active_lang: Optional[str] = None
        self._active_reader: Optional[Any] = None
        self._active_device: Optional[str] = None
        self._active_users: int = 0
        self._storage_dir: Optional[str] = os.getenv("EASYOCR_MODULE_PATH") or os.path.expanduser("~/.EasyOCR")
        self.download_enabled: Optional[bool] = download_enabled

    def _is_download_enabled(self, explicit_override: Optional[bool] = None) -> bool:
        """
        Resolve whether downloads are allowed.
        Precedence:
          1. Explicit parameter passed to acquire_reader.
          2. Instance-level attribute self.download_enabled.
          3. Environment variable ACTIONVANI_OCR_DOWNLOAD_ENABLED.
          4. Default: False (safe by default, zero network downloads).
        """
        if explicit_override is not None:
            return explicit_override
        if self.download_enabled is not None:
            return self.download_enabled
        env_val = os.getenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "").strip().lower()
        return env_val in ("true", "1", "yes")

    def _get_model_dir(self) -> str:
        """
        Return the exact directory containing model weight files.
        EasyOCR's model_storage_directory expects the direct folder where .pth
        files reside (e.g. ~/.EasyOCR/model).
        """
        if not self._storage_dir:
            return ""
        norm = os.path.normpath(self._storage_dir)
        if os.path.basename(norm).lower() == "model":
            return norm
        sub_model = os.path.join(norm, "model")
        if os.path.isdir(sub_model):
            return sub_model
        return sub_model

    def _are_weights_present(self, lang_code: str) -> bool:
        """
        Check if both required detection and recognition model weights exist
        locally in the model storage directory.
        """
        model_dir = self._get_model_dir()
        if not model_dir or not os.path.isdir(model_dir):
            return False
        required_files = EXPECTED_MODEL_WEIGHTS.get(lang_code, ["craft_mlt_25k.pth"])
        for fname in required_files:
            fpath = os.path.join(model_dir, fname)
            if not os.path.isfile(fpath) or os.path.getsize(fpath) == 0:
                return False
        return True

    def _instantiate_reader(self, lang_code: str, use_gpu: bool, download_enabled: bool) -> Any:
        """
        Instantiate an EasyOCR Reader with the specified language and device.

        Raises:
            AIModelUnavailableError: If weights are missing and download is disabled,
                                     or if easyocr package fails to initialize.
        """
        import easyocr

        lang_list = READER_LANGUAGE_CONFIGS.get(lang_code, ["en"])
        model_dir = self._get_model_dir()

        # Check weights before attempting to load (Mandatory correction: zero network calls)
        if not download_enabled and not self._are_weights_present(lang_code):
            raise AIModelUnavailableError(
                message=(
                    f"EasyOCR model weights for language '{lang_code}' ({lang_list}) "
                    f"are not installed locally in '{model_dir}'. "
                    "Automatic model downloading is disabled in this environment."
                ),
                details={
                    "language": lang_code,
                    "lang_list": lang_list,
                    "storage_dir": model_dir,
                    "download_enabled": False,
                },
            )

        try:
            reader = easyocr.Reader(
                lang_list=lang_list,
                gpu=use_gpu,
                model_storage_directory=model_dir,
                download_enabled=download_enabled,
                verbose=False,
            )
            return reader
        except FileNotFoundError as exc:
            # EasyOCR raises FileNotFoundError when weights are missing and download_enabled=False
            raise AIModelUnavailableError(
                message=f"EasyOCR model weights missing for '{lang_code}': {exc}",
                details={"language": lang_code, "gpu": use_gpu, "error": str(exc)},
            ) from exc
        except easyocr.utils.EasyOCRError as exc:
            raise AIModelUnavailableError(
                message=f"EasyOCR initialization failed for '{lang_code}': {exc}",
                details={"language": lang_code, "gpu": use_gpu},
            ) from exc
        except Exception as exc:
            err_msg = str(exc).lower()
            if "out of memory" in err_msg or "cuda" in err_msg:
                raise
            raise AIModelUnavailableError(
                message=f"Failed to load OCR model for '{lang_code}': {exc}",
                details={"language": lang_code, "error_type": type(exc).__name__},
            ) from exc

    def _unload_active_reader_locked(self) -> None:
        """
        Unload the currently active reader and reclaim GPU/system memory.
        Must be called while holding self._lock and when self._active_users == 0.
        """
        if self._active_reader is not None:
            logger.info("Unloading OCR reader for language '%s'.", self._active_lang)
            del self._active_reader
            self._active_reader = None
            self._active_lang = None
            self._active_device = None

            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except ImportError:
                pass

    @contextmanager
    def acquire_reader(
        self,
        lang_code: str = "en",
        force_cpu: bool = False,
        download_enabled: Optional[bool] = None,
    ) -> Generator[Any, None, None]:
        """
        Thread-safe context manager to acquire the reader for a specified language.

        Guarantees:
          - If another language reader is currently active and in use, this thread
            waits on the condition variable until active users drop to 0.
          - The reader reference cannot be unloaded or replaced while checked out.
          - Automatically handles CUDA OOM fallback to CPU.

        Args:
            lang_code: Language identifier ('en', 'hi', 'kn').
            force_cpu: When True, initializes on CPU regardless of CUDA availability.
            download_enabled: When set, overrides environment and instance download policy.

        Yields:
            EasyOCR Reader instance.
        """
        clean_lang = lang_code.strip().lower() if isinstance(lang_code, str) else "en"
        norm_lang = clean_lang if clean_lang in READER_LANGUAGE_CONFIGS else "en"
        resolved_download = self._is_download_enabled(download_enabled)

        target_device = "cpu"
        if not force_cpu:
            try:
                import torch

                if torch.cuda.is_available():
                    target_device = "cuda"
            except ImportError:
                target_device = "cpu"

        with self._lock:
            # If the current reader is for a different language or device, wait until unused
            while (
                self._active_reader is not None
                and (self._active_lang != norm_lang or self._active_device != target_device)
                and self._active_users > 0
            ):
                self._condition.wait()

            # If switching reader or not loaded yet
            if self._active_reader is None or self._active_lang != norm_lang or self._active_device != target_device:
                self._unload_active_reader_locked()

                use_gpu = target_device == "cuda"
                try:
                    logger.info("Initializing OCR reader for '%s' on %s.", norm_lang, target_device)
                    self._active_reader = self._instantiate_reader(
                        lang_code=norm_lang,
                        use_gpu=use_gpu,
                        download_enabled=resolved_download,
                    )
                    self._active_lang = norm_lang
                    self._active_device = target_device
                except Exception as exc:
                    err_str = str(exc).lower()
                    if use_gpu and ("out of memory" in err_str or "cuda" in err_str or "oom" in err_str):
                        logger.warning(
                            "CUDA OOM / error loading OCR reader for '%s'. Falling back to CPU.",
                            norm_lang,
                        )
                        self._unload_active_reader_locked()
                        self._active_reader = self._instantiate_reader(
                            lang_code=norm_lang,
                            use_gpu=False,
                            download_enabled=resolved_download,
                        )
                        self._active_lang = norm_lang
                        self._active_device = "cpu"
                    else:
                        raise

            # Increment checked-out user count
            self._active_users += 1
            reader_to_use = self._active_reader

        try:
            yield reader_to_use
        finally:
            with self._lock:
                self._active_users -= 1
                if self._active_users == 0:
                    # Notify any waiting threads that reader can now be switched
                    self._condition.notify_all()

    def unload(self) -> None:
        """Explicitly unload any active reader and reclaim memory (e.g. for testing)."""
        with self._lock:
            while self._active_users > 0:
                self._condition.wait()
            self._unload_active_reader_locked()


# Global singleton instance
ocr_model_manager = ModelManager()
