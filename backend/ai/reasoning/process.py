"""
ActionVani – Full Stage A → B → C Pipeline.

This is the REAL process_form_fields() implementation.
Pipeline:
  Stage A: resolve_field_identities() — semantic identity resolution
  Stage B: map_resolved_fields()      — deterministic field mapping
  Stage C: StageCEngine.run()         — LLM fallback for unresolved fields

Contract (frozen, identical to mock.py):
    process_form_fields(fields: list, user_information: dict) -> dict

Calling convention:
    - Stage B SUGGESTED mappings are NEVER overwritten by Stage C.
    - If Stage C is disabled or Ollama is unavailable, Stage B result is returned unchanged.
    - is_mock is always False.
    - processing_time_seconds is always measured.
    - all_mappings is auto-synced by FormMappingResponse validator.
"""

import logging
import os
import time
from typing import Any, Dict, List, Set

from backend.ai.common.config import ai_config
from backend.ai.common.exceptions import AIInputError, AIModelUnavailableError, AIProcessingError
from backend.ai.common.schemas import (
    AIResponseStatus,
    FormFieldCandidate,
    FormFieldMapping,
    FormMappingResponse,
)
from backend.ai.reasoning.identity import resolve_field_identities
from backend.ai.reasoning.llm_client import OllamaClient
from backend.ai.reasoning.mapping import map_resolved_fields
from backend.ai.reasoning.stage_c import StageCEngine

logger = logging.getLogger(__name__)


def _is_mock_mode() -> bool:
    """
    Determine whether mock mode is currently enabled via configuration
    or environment variables.
    """
    if ai_config.use_mock_data:
        return True

    env_mock = os.getenv("ACTIONVANI_USE_MOCK_AI", "") or os.getenv("AI_USE_MOCK", "") or os.getenv("ACTIONVANI_AI_USE_MOCK", "")
    return env_mock.strip().lower() in ("true", "1", "yes", "on")


def process_form_fields(fields: list, user_information: dict) -> dict:
    """
    Full Stage A → B → C pipeline for form-field mapping.

    Resolves form fields using:
    1. Stage A: Semantic identity resolution (deterministic regex/token matching).
    2. Stage B: Deterministic field mapping against user_information.
    3. Stage C: LLM-based fallback reasoning for MISSING/AMBIGUOUS fields.

    Args:
        fields: List of dicts or FormFieldCandidate objects from Member 3's
                Playwright DOM extractor.
        user_information: Dictionary of citizen-provided information.

    Returns:
        dict: FormMappingResponse-compliant dictionary with is_mock=False
              and processing_time_seconds measured.

    Raises:
        AIInputError: If fields is not a list or user_information is not a dict.
    """
    # --- Input Validation ---
    if not isinstance(fields, list):
        raise AIInputError(
            message="fields must be a list of form field metadata dictionaries.",
            details={"parameter": "fields", "received_type": type(fields).__name__},
        )
    if not isinstance(user_information, dict):
        raise AIInputError(
            message="user_information must be a dictionary of citizen-provided data.",
            details={"parameter": "user_information", "received_type": type(user_information).__name__},
        )

    # --- Mock Mode Dispatch ---
    if _is_mock_mode():
        from backend.ai.reasoning.mock import process_form_fields as mock_process

        return mock_process(fields=fields, user_information=user_information)

    start_time = time.monotonic()
    cfg = ai_config.reasoning

    # --- Parse candidates ---
    candidates: List[FormFieldCandidate] = []
    for raw in fields:
        if isinstance(raw, dict):
            try:
                candidates.append(FormFieldCandidate(**raw))
            except Exception as exc:
                logger.warning("Stage A/B: skipping invalid field dict: %s", exc)
                continue
        elif isinstance(raw, FormFieldCandidate):
            candidates.append(raw)

    if not candidates:
        response = FormMappingResponse(
            status=AIResponseStatus.SUCCESS,
            ready_for_review=True,
            is_mock=False,
            processing_time_seconds=round(time.monotonic() - start_time, 4),
        )
        return response.model_dump()

    # --- Stage A: Resolve semantic identities ---
    resolved_identities = resolve_field_identities(candidates)

    # --- Stage B: Deterministic mapping ---
    stage_b_response: FormMappingResponse = map_resolved_fields(
        candidates=candidates,
        user_information=user_information,
    )

    # Collect target_fields already SUGGESTED by Stage B
    existing_suggested: Set[str] = {
        m.target_field
        for m in stage_b_response.suggested_mappings
        if m.target_field
    }

    # --- Stage C: LLM Fallback ---
    if not cfg.stage_c_enabled:
        logger.debug("Stage C is disabled (ACTIONVANI_STAGE_C_ENABLED=false).")
        return _finalize(stage_b_response, start_time)

    has_unresolved = bool(
        stage_b_response.missing_fields or stage_b_response.ambiguous_mappings
    )
    if not has_unresolved:
        logger.debug("Stage C: no unresolved fields; skipping LLM call.")
        return _finalize(stage_b_response, start_time)

    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        timeout=cfg.timeout_seconds,
    )
    engine = StageCEngine(client=client, config=cfg)

    try:
        new_suggested, still_missing, still_ambiguous = engine.run(
            missing_fields=stage_b_response.missing_fields,
            ambiguous_mappings=stage_b_response.ambiguous_mappings,
            resolved_identities=resolved_identities,
            user_information=user_information,
            existing_suggested=existing_suggested,
        )
    except (AIModelUnavailableError, AIProcessingError) as exc:
        logger.warning(
            "Stage C failed (%s); returning Stage B result unchanged.",
            type(exc).__name__,
        )
        return _finalize(stage_b_response, start_time)
    except Exception:
        logger.error("Stage C unexpected error; returning Stage B result unchanged.")
        return _finalize(stage_b_response, start_time)

    # --- Merge Stage B + Stage C results ---
    final_suggested = stage_b_response.suggested_mappings + new_suggested
    final_missing = still_missing
    final_ambiguous = still_ambiguous
    final_manual = stage_b_response.manual_handling

    # Overall confidence: average of non-None confidences
    confidences = [
        m.confidence for m in final_suggested if m.confidence is not None
    ]
    overall_confidence = (sum(confidences) / len(confidences)) if confidences else None

    all_resolved = (
        len(final_missing) == 0
        and len(final_ambiguous) == 0
        and len(final_manual) == 0
    )
    overall_status = (
        AIResponseStatus.SUCCESS
        if all_resolved
        else AIResponseStatus.PARTIAL
    )

    response = FormMappingResponse(
        status=overall_status,
        ready_for_review=all_resolved,
        suggested_mappings=final_suggested,
        missing_fields=final_missing,
        ambiguous_mappings=final_ambiguous,
        manual_handling=final_manual,
        confidence=overall_confidence,
        is_mock=False,
        processing_time_seconds=round(time.monotonic() - start_time, 4),
    )
    return response.model_dump()


def _finalize(response: FormMappingResponse, start_time: float) -> dict:
    """Stamp processing_time_seconds and is_mock=False on a Stage B response dict."""
    data = response.model_dump()
    data["is_mock"] = False
    data["processing_time_seconds"] = round(time.monotonic() - start_time, 4)
    return data
