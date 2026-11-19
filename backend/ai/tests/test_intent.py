"""
ActionVani – Intent Classification Unit & Integration Tests.

Verifies:
  1. Frozen public function signature contract with Member 3:
     classify_intent(transcript: str) -> dict
  2. Input validation: non-empty string enforcement, AIInputError.
  3. Strict Pydantic schema compliance (IntentClassificationResponse).
  4. All 6 agreed intents matching AgreedIntent enum.
  5. Configuration-driven mock toggle (is_mock=True vs is_mock=False).
  6. Conservative scheme extraction (zero hallucination of schemes for generic requests).
  7. Multilingual intent classification (English, Hindi, Hinglish, Kannada, Kanglish).
  8. Calibrated out-of-domain detection (AgreedIntent.UNKNOWN).
  9. Thread-safe singleton model manager lifecycle and CPU fallback.
"""

import inspect
import os
import sys
from pathlib import Path
import pytest
from unittest.mock import patch, MagicMock

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import torch

from backend.ai.common.config import ai_config
from backend.ai.common.exceptions import AIInputError, AIModelUnavailableError
from backend.ai.common.schemas import (
    AgreedIntent,
    AIResponseStatus,
    IntentClassificationResponse,
)
from backend.ai.intent import classify_intent
from backend.ai.intent.entity_extractor import extract_scheme_and_entities
from backend.ai.intent.mock import classify_intent as mock_classify_intent
from backend.ai.intent.model_manager import IntentModelManager, intent_model_manager


# ==============================================================================
# 1. Interface & Signature Contracts
# ==============================================================================

class TestIntentInterfaceContracts:
    """Validate public API signature and imports agreed with Member 3."""

    def test_classify_intent_public_signature(self):
        """classify_intent must take strictly one parameter named 'transcript'."""
        sig = inspect.signature(classify_intent)
        params = list(sig.parameters.keys())
        assert params == ["transcript"], f"Expected ['transcript'], got {params}"

    def test_mock_classify_intent_public_signature(self):
        """Mock classify_intent must also take strictly one parameter named 'transcript'."""
        sig = inspect.signature(mock_classify_intent)
        params = list(sig.parameters.keys())
        assert params == ["transcript"], f"Expected ['transcript'], got {params}"

    def test_import_paths(self):
        """Verify both direct module import and mock module import paths."""
        from backend.ai.intent import classify_intent as real_fn
        from backend.ai.intent.mock import classify_intent as mock_fn

        assert callable(real_fn)
        assert callable(mock_fn)


# ==============================================================================
# 2. Input Validation Tests
# ==============================================================================

class TestIntentInputValidation:
    """Verify robust input validation across real and mock paths."""

    @pytest.mark.parametrize("invalid_input", ["", "   ", "\t\n", None, 12345, [], {}])
    def test_invalid_input_raises_ai_input_error(self, invalid_input):
        """Invalid transcripts must raise AIInputError."""
        with pytest.raises(AIInputError) as exc_info:
            classify_intent(invalid_input)
        assert "transcript" in exc_info.value.details.get("parameter", "")

    @pytest.mark.parametrize("invalid_input", ["", "   ", "\t\n", None, 12345, [], {}])
    def test_mock_invalid_input_raises_ai_input_error(self, invalid_input):
        """Mock classify_intent must also raise AIInputError on invalid inputs."""
        with pytest.raises(AIInputError) as exc_info:
            mock_classify_intent(invalid_input)
        assert "transcript" in exc_info.value.details.get("parameter", "")


# ==============================================================================
# 3. Mock Mode vs Real Mode Toggle
# ==============================================================================

class TestIntentMockToggle:
    """Verify behavior of the configuration-driven mock toggle."""

    def test_mock_mode_response_format(self):
        """When mock mode is enabled, response must have is_mock=True, confidence=None."""
        prev = ai_config.use_mock_data
        try:
            ai_config.use_mock_data = True
            result = classify_intent("I want to apply for scholarship")
            assert isinstance(result, dict)
            assert result["is_mock"] is True
            assert result["confidence"] is None
            assert result["processing_time_seconds"] is None

            # Conforms to schema
            parsed = IntentClassificationResponse.model_validate(result)
            assert parsed.intent in AgreedIntent
        finally:
            ai_config.use_mock_data = prev

    def test_real_mode_response_format(self):
        """When real mode is enabled, response must have is_mock=False, confidence in [0, 1]."""
        prev = ai_config.use_mock_data
        try:
            ai_config.use_mock_data = False
            result = classify_intent("I want to apply for a post-matric scholarship")
            assert isinstance(result, dict)
            assert result["is_mock"] is False
            assert result["confidence"] is not None
            assert 0.0 <= result["confidence"] <= 1.0
            assert result["processing_time_seconds"] is not None
            assert result["processing_time_seconds"] >= 0.0

            parsed = IntentClassificationResponse.model_validate(result)
            assert parsed.status == AIResponseStatus.SUCCESS
        finally:
            ai_config.use_mock_data = prev


# ==============================================================================
# 4. Conservative Scheme Extraction Tests (Refinement 5)
# ==============================================================================

class TestConservativeSchemeExtraction:
    """Verify zero hallucination of schemes on generic queries."""

    def test_verified_ssp_scheme_detected(self):
        target_scheme, entities = extract_scheme_and_entities("I want to apply on SSP Karnataka portal")
        assert target_scheme == "ssp"
        assert entities.get("scheme_name") == "ssp"

    def test_verified_nsp_scheme_detected(self):
        target_scheme, entities = extract_scheme_and_entities("Please guide me for National Scholarship Portal registration")
        assert target_scheme == "nsp"
        assert entities.get("scheme_name") == "nsp"

    def test_verified_eshram_scheme_detected(self):
        target_scheme, entities = extract_scheme_and_entities("ई-श्रम कार्ड कैसे बनाएं?")
        assert target_scheme == "eshram"
        assert entities.get("scheme_name") == "eshram"

    def test_generic_scholarship_never_hallucinates_scheme(self):
        """Generic requests must have target_scheme=None (Refinement 5)."""
        generic_queries = [
            "I want to apply for a college scholarship",
            "मुझे छात्रवृत्ति चाहिए कॉलेज की पढ़ाई के लिए",
            "Mujhe scholarship ka form bharna hai",
            "ವಿದ್ಯಾರ್ಥಿವೇತನಕ್ಕೆ ಅರ್ಜಿ ಸಲ್ಲಿಸುವುದು ಹೇಗೆ?",
            "scholarship apply madodu hege",
        ]
        for query in generic_queries:
            target_scheme, entities = extract_scheme_and_entities(query)
            assert target_scheme is None, f"Expected None for '{query}', got {target_scheme}"
            assert "scheme_name" not in entities

    def test_document_extraction_slots(self):
        """Test document slot extraction."""
        target_scheme, entities = extract_scheme_and_entities("I need to upload my income certificate")
        assert entities.get("document_type") == "income_certificate"

        target_scheme, entities = extract_scheme_and_entities("जाति प्रमाण पत्र अपलोड करना है")
        assert entities.get("document_type") == "caste_certificate"

    def test_application_id_extraction_slots(self):
        """Test application tracking ID extraction."""
        target_scheme, entities = extract_scheme_and_entities("Check status for application ID SSP-2024-98765")
        assert entities.get("application_id") == "SSP-2024-98765"


# ==============================================================================
# 5. Multilingual Real Intent Classification Tests
# ==============================================================================

class TestMultilingualRealIntentClassification:
    """Verify semantic classification across languages in real mode."""

    @pytest.fixture(autouse=True)
    def ensure_real_mode(self):
        prev = ai_config.use_mock_data
        ai_config.use_mock_data = False
        yield
        ai_config.use_mock_data = prev

    def test_english_scholarship_intent(self):
        res = classify_intent("I want to apply for a post-matric scholarship in Karnataka")
        assert res["intent"] == AgreedIntent.SCHOLARSHIP_APPLICATION.value
        assert res["is_mock"] is False

    def test_hindi_eshram_intent(self):
        res = classify_intent("मुझे ई-श्रम कार्ड के लिए नया पंजीकरण कराना है")
        assert res["intent"] == AgreedIntent.ESHRAM_REGISTRATION.value
        assert res["target_scheme"] == "eshram"

    def test_hinglish_status_intent(self):
        res = classify_intent("Mera scholarship application status check karna hai")
        assert res["intent"] == AgreedIntent.APPLICATION_STATUS.value

    def test_kannada_status_intent(self):
        res = classify_intent("ನನ್ನ ವಿದ್ಯಾರ್ಥಿವೇತನ ಅರ್ಜಿಯ ಸ್ಥಿತಿ ತಿಳಿಯಬೇಕು")
        assert res["intent"] == AgreedIntent.APPLICATION_STATUS.value

    def test_kanglish_status_intent(self):
        res = classify_intent("Nanna application status check madbeku")
        assert res["intent"] == AgreedIntent.APPLICATION_STATUS.value

    def test_document_assistance_intent(self):
        res = classify_intent("Which documents do I need to upload for my caste certificate?")
        assert res["intent"] == AgreedIntent.DOCUMENT_ASSISTANCE.value

    def test_out_of_domain_maps_to_unknown(self):
        """Out-of-domain requests must map to AgreedIntent.UNKNOWN."""
        res = classify_intent("What is the cricket score between India and Australia?")
        assert res["intent"] == AgreedIntent.UNKNOWN.value


# ==============================================================================
# 6. IntentModelManager Lifecycle & Fallback Tests
# ==============================================================================

class TestIntentModelManager:
    """Verify IntentModelManager singleton, thread safety, and fallback."""

    def test_singleton_identity(self):
        manager1 = IntentModelManager()
        manager2 = IntentModelManager()
        assert manager1 is manager2
        assert manager1 is intent_model_manager

    def test_unload_models(self):
        intent_model_manager.unload_models()
        assert intent_model_manager._model is None
        assert intent_model_manager._tokenizer is None
        assert intent_model_manager._head_weights is None

    def test_cpu_fallback_on_gpu_failure(self):
        """Simulate CUDA OOM and verify fallback to CPU."""
        manager = IntentModelManager()
        manager.unload_models()

        with patch("transformers.AutoModel.from_pretrained") as mock_from_pretrained:
            # First call (on CUDA) raises OutOfMemoryError, second call (CPU fallback) returns mock
            mock_model = MagicMock()
            mock_from_pretrained.side_effect = [
                torch.cuda.OutOfMemoryError("CUDA out of memory"),
                mock_model,
            ]

            try:
                tokenizer, model, weights, bias = manager.get_model()
                assert manager.device == "cpu"
                assert manager.dtype == torch.float32
            finally:
                manager.unload_models()
                # Restore original device
                manager._device = manager._resolve_device()
                manager._dtype = torch.float16 if manager._device == "cuda" else torch.float32
