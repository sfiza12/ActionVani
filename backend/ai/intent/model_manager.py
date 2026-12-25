"""
ActionVani – Intent Classification Model Manager.

Provides a thread-safe, lazy-loading singleton for multilingual intent classification models.
Manages GPU VRAM on RTX 4050 (6 GB budget) with controlled CPU fallback.

Architecture:
  - Primary multilingual encoder: 'google/muril-base-cased' (Multilingual Representations for Indian Languages)
  - Attention-weighted mean pooling over non-padding token embeddings + L2 normalization + scaling
  - Calibrated multinomial linear projection head over the 6 agreed intents
"""

import logging
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

from backend.ai.common.config import ai_config
from backend.ai.common.exceptions import AIModelUnavailableError, AIProcessingError

logger = logging.getLogger(__name__)

MURIL_MODEL_ID = "google/muril-base-cased"
WEIGHTS_PATH = Path(__file__).resolve().parent / "weights" / "intent_head_weights.npz"


class IntentModelManager:
    """
    Thread-safe singleton managing the lifecycle of the MuRIL intent model
    and calibrated classification projection head.
    Guarantees models are loaded on-demand, reused across requests,
    and safeguarded against GPU memory exhaustion.
    """

    _instance: Optional["IntentModelManager"] = None
    _lock = threading.Lock()

    def __new__(cls) -> "IntentModelManager":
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

        # Model and tokenizer cache
        self._tokenizer: Optional[AutoTokenizer] = None
        self._model: Optional[AutoModel] = None

        # Calibrated head parameters (tensors on active device)
        self._head_weights: Optional[torch.Tensor] = None
        self._head_bias: Optional[torch.Tensor] = None
        self._classes: List[str] = []
        self._scale: float = 10.0
        self._threshold_tau: float = 0.25
        self._margin_delta: float = 0.05

        self._initialized = True

    def _resolve_device(self) -> str:
        """Resolve target device dynamically from config or PyTorch."""
        configured = getattr(ai_config.intent, "device", "auto")
        if isinstance(configured, str):
            configured = configured.lower().strip()
            if configured in ("cuda", "cpu"):
                if configured == "cuda" and not torch.cuda.is_available():
                    logger.warning("CUDA requested for intent classification but not available. Falling back to CPU.")
                    return "cpu"
                return configured

        return "cuda" if torch.cuda.is_available() else "cpu"

    @property
    def device(self) -> str:
        """Current active execution device ('cuda' or 'cpu')."""
        return self._device

    @property
    def dtype(self) -> torch.dtype:
        """PyTorch tensor data type."""
        return self._dtype

    @property
    def classes(self) -> List[str]:
        """List of target intent class names."""
        return self._classes

    @property
    def threshold_tau(self) -> float:
        """Calibrated minimum probability threshold."""
        return self._threshold_tau

    @property
    def margin_delta(self) -> float:
        """Calibrated minimum top-2 margin."""
        return self._margin_delta

    @property
    def scale(self) -> float:
        """Embedding scale factor."""
        return self._scale

    def _load_head_weights(self) -> None:
        """Load calibrated projection head weights onto target device."""
        if not WEIGHTS_PATH.exists():
            raise AIModelUnavailableError(
                message=f"Intent head weights file not found at: {WEIGHTS_PATH}",
                details={"weights_path": str(WEIGHTS_PATH)},
            )

        data = np.load(WEIGHTS_PATH)
        weights_np = data["weights"]  # shape (6, 768)
        bias_np = data["bias"]        # shape (6,)

        self._head_weights = torch.tensor(weights_np, dtype=self._dtype, device=self._device)
        self._head_bias = torch.tensor(bias_np, dtype=self._dtype, device=self._device)
        self._classes = [str(c) for c in data["classes"]]
        self._scale = float(data.get("scale", 10.0))
        self._threshold_tau = float(data.get("threshold_tau", 0.25))
        self._margin_delta = float(data.get("margin_delta", 0.05))

    def get_model(self) -> Tuple[AutoTokenizer, AutoModel, torch.Tensor, torch.Tensor]:
        """
        Retrieve or lazy-load the MuRIL model, tokenizer, and head weights.

        Returns:
            Tuple of (tokenizer, model, head_weights, head_bias).

        Raises:
            AIModelUnavailableError: If model cannot be loaded onto GPU or CPU.
        """
        with self._model_lock:
            if self._model is not None and self._tokenizer is not None and self._head_weights is not None:
                return self._tokenizer, self._model, self._head_weights, self._head_bias

            model_id = getattr(ai_config.intent, "model_id", MURIL_MODEL_ID) or MURIL_MODEL_ID
            logger.info("Lazy-loading intent model '%s' onto device '%s'...", model_id, self._device)

            try:
                self._tokenizer = AutoTokenizer.from_pretrained(model_id)
                self._model = AutoModel.from_pretrained(
                    model_id,
                    dtype=self._dtype,
                    low_cpu_mem_usage=True,
                )
                self._model.to(self._device)
                self._model.eval()

                self._load_head_weights()
                logger.info("Successfully loaded '%s' and calibrated classification head.", model_id)
                return self._tokenizer, self._model, self._head_weights, self._head_bias

            except torch.cuda.OutOfMemoryError as oom_err:
                logger.error("CUDA Out-of-Memory loading intent model '%s'. Attempting CPU fallback.", model_id)
                torch.cuda.empty_cache()
                return self._fallback_to_cpu(model_id, str(oom_err))

            except Exception as e:
                if self._device == "cuda":
                    logger.warning("Failed to load intent model '%s' on CUDA (%s). Retrying on CPU.", model_id, e)
                    return self._fallback_to_cpu(model_id, str(e))

                raise AIModelUnavailableError(
                    message=f"Failed to load intent model '{model_id}': {e}",
                    details={"model_id": model_id, "error": str(e)},
                ) from e

    def _fallback_to_cpu(
        self, model_id: str, original_error: str
    ) -> Tuple[AutoTokenizer, AutoModel, torch.Tensor, torch.Tensor]:
        """Attempt loading intent model onto CPU after GPU allocation failure."""
        try:
            self._device = "cpu"
            self._dtype = torch.float32

            self._tokenizer = AutoTokenizer.from_pretrained(model_id)
            self._model = AutoModel.from_pretrained(
                model_id,
                dtype=torch.float32,
                low_cpu_mem_usage=True,
            )
            self._model.to("cpu")
            self._model.eval()

            self._load_head_weights()
            logger.info("Loaded intent model '%s' on CPU fallback successfully.", model_id)
            return self._tokenizer, self._model, self._head_weights, self._head_bias

        except Exception as cpu_err:
            raise AIModelUnavailableError(
                message=f"Intent model '{model_id}' failed on both GPU and CPU: {cpu_err}",
                details={"model_id": model_id, "gpu_error": original_error, "cpu_error": str(cpu_err)},
            ) from cpu_err

    def unload_models(self) -> None:
        """Unload cached models and release memory."""
        with self._model_lock:
            self._tokenizer = None
            self._model = None
            self._head_weights = None
            self._head_bias = None
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            logger.info("Unloaded intent models and freed memory.")


# Global singleton accessor
intent_model_manager = IntentModelManager()
