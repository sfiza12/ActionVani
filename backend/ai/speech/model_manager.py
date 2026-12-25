"""
ActionVani – Speech Model Manager.

Provides a thread-safe, lazy-loading singleton for Whisper speech recognition models.
Manages GPU VRAM on RTX 4050 (6 GB budget) with controlled CPU fallback.

Models:
  - Primary multilingual (English & Hindi): 'openai/whisper-small'
  - Kannada-tuned: 'vasista22/whisper-kannada-medium'
"""

import logging
import threading
from typing import Optional, Tuple

import torch
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

from backend.ai.common.config import ai_config
from backend.ai.common.exceptions import AIModelUnavailableError, AIProcessingError

logger = logging.getLogger(__name__)

PRIMARY_MODEL_ID = "openai/whisper-small"
KANNADA_MODEL_ID = "vasista22/whisper-kannada-medium"


class SpeechModelManager:
    """
    Thread-safe singleton managing the lifecycle of Whisper ASR models.
    Guarantees models are loaded on-demand, reused across requests,
    and safeguarded against GPU memory exhaustion.
    """

    _instance: Optional["SpeechModelManager"] = None
    _lock = threading.Lock()

    def __new__(cls) -> "SpeechModelManager":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return

        self._model_lock = threading.Lock()
        self._device = self._resolve_device()
        self._dtype = torch.float16 if self._device == "cuda" else torch.float32

        # Model and processor caches: {model_id: (processor, model)}
        self._loaded_models = {}
        self._initialized = True

    def _resolve_device(self) -> str:
        """Resolve target device dynamically from config or PyTorch."""
        configured = ai_config.speech.device.lower().strip()
        if configured in ("cuda", "cpu"):
            if configured == "cuda" and not torch.cuda.is_available():
                logger.warning("CUDA requested in config but not available. Falling back to CPU.")
                return "cpu"
            return configured

        # 'auto' mode
        return "cuda" if torch.cuda.is_available() else "cpu"

    @property
    def device(self) -> str:
        """Current active execution device ('cuda' or 'cpu')."""
        return self._device

    @property
    def dtype(self) -> torch.dtype:
        """PyTorch tensor data type."""
        return self._dtype

    def get_model(
        self, model_id: Optional[str] = None
    ) -> Tuple[AutoProcessor, AutoModelForSpeechSeq2Seq]:
        """
        Retrieve or lazy-load the requested Whisper model and processor.

        Args:
            model_id: Hugging Face model identifier. Defaults to PRIMARY_MODEL_ID.

        Returns:
            Tuple of (processor, model).

        Raises:
            AIModelUnavailableError: If model cannot be loaded onto GPU or CPU.
        """
        target_model_id = model_id or PRIMARY_MODEL_ID

        with self._model_lock:
            if target_model_id in self._loaded_models:
                return self._loaded_models[target_model_id]

            logger.info("Lazy-loading ASR model '%s' onto device '%s'...", target_model_id, self._device)

            try:
                processor = AutoProcessor.from_pretrained(target_model_id)
                model = AutoModelForSpeechSeq2Seq.from_pretrained(
                    target_model_id,
                    dtype=self._dtype,
                    low_cpu_mem_usage=True,
                )
                model.to(self._device)
                model.eval()

                self._loaded_models[target_model_id] = (processor, model)
                logger.info("Successfully loaded '%s' into memory.", target_model_id)
                return processor, model

            except torch.cuda.OutOfMemoryError as oom_err:
                logger.error("CUDA Out-of-Memory loading '%s'. Attempting CPU fallback.", target_model_id)
                torch.cuda.empty_cache()
                return self._fallback_to_cpu(target_model_id, str(oom_err))

            except Exception as e:
                # If failure occurred on CUDA, attempt CPU fallback
                if self._device == "cuda":
                    logger.warning("Failed to load '%s' on CUDA (%s). Retrying on CPU.", target_model_id, e)
                    return self._fallback_to_cpu(target_model_id, str(e))

                raise AIModelUnavailableError(
                    message=f"Failed to load speech model '{target_model_id}': {e}",
                    details={"model_id": target_model_id, "error": str(e)},
                ) from e

    def _fallback_to_cpu(
        self, model_id: str, original_error: str
    ) -> Tuple[AutoProcessor, AutoModelForSpeechSeq2Seq]:
        """Attempt loading model onto CPU after GPU allocation failure."""
        try:
            self._device = "cpu"
            self._dtype = torch.float32

            processor = AutoProcessor.from_pretrained(model_id)
            model = AutoModelForSpeechSeq2Seq.from_pretrained(
                model_id,
                dtype=torch.float32,
                low_cpu_mem_usage=True,
            )
            model.to("cpu")
            model.eval()

            self._loaded_models[model_id] = (processor, model)
            logger.info("Loaded '%s' on CPU fallback successfully.", model_id)
            return processor, model

        except Exception as cpu_err:
            raise AIModelUnavailableError(
                message=f"Speech model '{model_id}' failed on both GPU and CPU: {cpu_err}",
                details={"model_id": model_id, "gpu_error": original_error, "cpu_error": str(cpu_err)},
            ) from cpu_err

    def unload_models(self) -> None:
        """Unload cached models and release GPU memory."""
        with self._model_lock:
            self._loaded_models.clear()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            logger.info("Unloaded all speech models and freed GPU cache.")


# Global singleton accessor
speech_model_manager = SpeechModelManager()
