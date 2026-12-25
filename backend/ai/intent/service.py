"""
ActionVani – Intent Classification Service.

Core implementation of classify_intent() providing both real MuRIL-based
multilingual intent classification and deterministic mock execution controlled by configuration.

Contract:
    classify_intent(transcript: str) -> dict

Features:
  - Multilingual semantic intent classification across English, Hindi, Kannada,
    Hinglish, Kanglish, and noisy ASR transcriptions.
  - Model routing via thread-safe IntentModelManager (RTX 4050 6 GB VRAM budget).
  - Attention-weighted mean pooling over MuRIL token embeddings.
  - Calibrated probability projection over the 6 agreed intents.
  - Conservative slot and verified scheme extraction (zero hallucination).
  - Configuration-driven mock toggle preserving is_mock accuracy.
"""

import logging
import os
import time
from typing import Optional

import torch

from backend.ai.common.config import ai_config
from backend.ai.common.exceptions import (
    AIError,
    AIInputError,
    AIProcessingError,
)
from backend.ai.common.schemas import (
    AgreedIntent,
    AIResponseStatus,
    IntentClassificationResponse,
)
from backend.ai.intent.entity_extractor import extract_scheme_and_entities
from backend.ai.intent.mock import classify_intent as mock_classify_intent
from backend.ai.intent.model_manager import intent_model_manager

logger = logging.getLogger(__name__)


def _is_mock_mode() -> bool:
    """
    Determine whether mock mode is currently enabled via configuration
    or environment variables.
    """
    if ai_config.use_mock_data:
        return True

    env_mock = os.getenv("ACTIONVANI_USE_MOCK_AI", "") or os.getenv("AI_USE_MOCK", "")
    return env_mock.strip().lower() in ("true", "1", "yes", "on")


def _mean_pooling(model_output, attention_mask: torch.Tensor) -> torch.Tensor:
    """
    Mean pooling over token embeddings taking attention_mask into account.
    Avoids [CLS] token degradation for sentence-level semantic representations.
    """
    token_embeddings = model_output[0]
    input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
    sum_embeddings = torch.sum(token_embeddings * input_mask_expanded, 1)
    sum_mask = torch.clamp(input_mask_expanded.sum(1), min=1e-9)
    pooled = sum_embeddings / sum_mask
    norm = torch.norm(pooled, p=2, dim=1, keepdim=True).clamp(min=1e-12)
    return pooled / norm


def classify_intent(transcript: str) -> dict:
    """
    Classify the intent of a citizen's spoken transcript or typed text.

    Public integration contract with Member 3. Signature is frozen.

    Args:
        transcript: Transcribed or typed citizen text. Must be a non-empty string.

    Returns:
        dict: IntentClassificationResponse-compliant dictionary.

    Raises:
        AIInputError: If transcript is not a non-empty string.
        AIProcessingError: If classification fails during inference.
    """
    # --- 1. Input Validation ---
    if not isinstance(transcript, str) or not transcript.strip():
        raise AIInputError(
            message="transcript must be a non-empty string.",
            details={"parameter": "transcript"},
        )

    clean_text = transcript.strip()

    # --- 2. Mock Dispatcher ---
    if _is_mock_mode():
        return mock_classify_intent(clean_text)

    # --- 3. Real AI Inference ---
    start_time = time.perf_counter()

    try:
        tokenizer, model, head_weights, head_bias = intent_model_manager.get_model()
        device = intent_model_manager.device
        classes = intent_model_manager.classes

        # Tokenize input utterance
        encoded = tokenizer(
            clean_text,
            padding=True,
            truncation=True,
            max_length=128,
            return_tensors="pt",
        ).to(device)

        with torch.inference_mode():
            outputs = model(**encoded)
            pooled_norm = _mean_pooling(outputs, encoded["attention_mask"])
            scaled_emb = pooled_norm * intent_model_manager.scale

            # Calibrated multinomial linear projection
            logits = torch.matmul(scaled_emb.to(head_weights.dtype), head_weights.T) + head_bias
            probs = torch.softmax(logits, dim=-1)[0]

        # Top-1 and Top-2 calibrated decision rule
        sorted_probs, sorted_indices = torch.sort(probs, descending=True)
        top1_prob = float(sorted_probs[0].item())
        top2_prob = float(sorted_probs[1].item()) if len(sorted_probs) > 1 else 0.0
        top1_idx = int(sorted_indices[0].item())

        tau = intent_model_manager.threshold_tau
        delta = intent_model_manager.margin_delta

        # Assign UNKNOWN if below confidence threshold or narrow top-2 margin
        if top1_prob < tau or (top1_prob - top2_prob) < delta:
            assigned_intent = AgreedIntent.UNKNOWN
        else:
            raw_class_name = classes[top1_idx] if top1_idx < len(classes) else "unknown"
            assigned_intent = AgreedIntent(raw_class_name)

        # Conservative slot & scheme extraction (zero hallucination)
        target_scheme, entities = extract_scheme_and_entities(clean_text)

        processing_time = round(time.perf_counter() - start_time, 3)

        response = IntentClassificationResponse(
            status=AIResponseStatus.SUCCESS,
            intent=assigned_intent,
            target_scheme=target_scheme,
            confidence=round(top1_prob, 3),
            entities=entities,
            is_mock=False,
            processing_time_seconds=processing_time,
            error_message=None,
        )

        return response.model_dump()

    except AIError:
        raise
    except Exception as e:
        logger.exception("Unexpected error in real intent classification: %s", e)
        raise AIProcessingError(
            message=f"Intent classification failed: {e}",
            details={"transcript": clean_text, "error": str(e)},
        ) from e
