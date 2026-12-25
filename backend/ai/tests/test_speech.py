"""
ActionVani – Speech Submodule Unit & Integration Tests.

Validates:
  1. Audio file validation (empty paths, missing files, empty files, unsupported extensions).
  2. Audio preprocessing (mono conversion, 16 kHz resampling, duration calculation).
  3. SpeechModelManager singleton behavior, device resolution, and CPU fallback.
  4. Acoustic language detection across English, Hindi, and Kannada.
  5. Mock vs. Real mode dispatching via configuration and environment variables.
  6. Schema compliance via TranscriptionResponse model_validate().
  7. Real model transcription against existing dataset audio fixtures.
"""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import soundfile as sf
import torch

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.ai.common.exceptions import (
    AIFileError,
    AIInputError,
    AIModelUnavailableError,
)
from backend.ai.common.schemas import (
    AIResponseStatus,
    SupportedLanguage,
    TranscriptionResponse,
)
from backend.ai.speech.audio_utils import (
    SUPPORTED_AUDIO_EXTENSIONS,
    TARGET_SAMPLE_RATE,
    load_and_preprocess_audio,
    validate_audio_path,
)
from backend.ai.speech.model_manager import (
    PRIMARY_MODEL_ID,
    SpeechModelManager,
    speech_model_manager,
)
from backend.ai.speech.service import (
    _is_mock_mode,
    detect_audio_language,
    transcribe_audio,
)


# ==============================================================================
# Fixtures
# ==============================================================================

@pytest.fixture
def temp_wav_file(tmp_path):
    """Create a temporary valid 16kHz mono WAV file with 1 second of silence."""
    wav_path = tmp_path / "valid_test.wav"
    sample_rate = 16000
    data = np.zeros(sample_rate, dtype=np.float32)
    sf.write(str(wav_path), data, sample_rate)
    return str(wav_path)


@pytest.fixture
def temp_stereo_wav_file(tmp_path):
    """Create a temporary stereo 16kHz WAV file."""
    wav_path = tmp_path / "stereo_test.wav"
    sample_rate = 16000
    data = np.zeros((sample_rate, 2), dtype=np.float32)
    sf.write(str(wav_path), data, sample_rate)
    return str(wav_path)


@pytest.fixture
def temp_empty_file(tmp_path):
    """Create a 0-byte file with a supported audio extension."""
    empty_path = tmp_path / "empty_audio.wav"
    empty_path.write_bytes(b"")
    return str(empty_path)


# ==============================================================================
# 1. Audio Validation Tests
# ==============================================================================

class TestAudioValidation:
    """Tests for validate_audio_path() and audio file checks."""

    def test_non_string_path_raises_input_error(self):
        with pytest.raises(AIInputError):
            validate_audio_path(12345)

    def test_empty_string_path_raises_input_error(self):
        with pytest.raises(AIInputError):
            validate_audio_path("")

    def test_whitespace_path_raises_input_error(self):
        with pytest.raises(AIInputError):
            validate_audio_path("   \n\t  ")

    def test_unsupported_extension_raises_file_error(self):
        with pytest.raises(AIFileError) as exc_info:
            validate_audio_path("audio.txt")
        assert "Unsupported audio file extension" in exc_info.value.message

    def test_missing_file_raises_file_error(self):
        with pytest.raises(AIFileError) as exc_info:
            validate_audio_path("non_existent_recording.wav")
        assert "not found" in exc_info.value.message

    def test_empty_file_raises_file_error(self, temp_empty_file):
        with pytest.raises(AIFileError) as exc_info:
            validate_audio_path(temp_empty_file)
        assert "empty (0 bytes)" in exc_info.value.message

    def test_valid_audio_path_returns_resolved_path(self, temp_wav_file):
        resolved = validate_audio_path(temp_wav_file)
        assert resolved.exists()
        assert resolved.suffix == ".wav"


# ==============================================================================
# 2. Audio Preprocessing Tests
# ==============================================================================

class TestAudioPreprocessing:
    """Tests for load_and_preprocess_audio()."""

    def test_load_mono_16k_wav(self, temp_wav_file):
        audio_data, duration = load_and_preprocess_audio(temp_wav_file)
        assert isinstance(audio_data, np.ndarray)
        assert audio_data.dtype == np.float32
        assert audio_data.ndim == 1
        assert len(audio_data) == TARGET_SAMPLE_RATE
        assert duration == 1.0

    def test_load_stereo_converts_to_mono(self, temp_stereo_wav_file):
        audio_data, duration = load_and_preprocess_audio(temp_stereo_wav_file)
        assert audio_data.ndim == 1
        assert len(audio_data) == TARGET_SAMPLE_RATE

    def test_load_real_dataset_audio_mp4(self):
        eng_audio = REPO_ROOT / "datasets/audio/english/eng_audio.mp4"
        if not eng_audio.exists():
            pytest.skip("Dataset audio not found.")

        audio_data, duration = load_and_preprocess_audio(str(eng_audio))
        assert audio_data.ndim == 1
        assert duration > 5.0
        assert len(audio_data) == int(duration * TARGET_SAMPLE_RATE) or abs(len(audio_data) - duration * TARGET_SAMPLE_RATE) < 100


# ==============================================================================
# 3. Model Manager Tests
# ==============================================================================

class TestSpeechModelManager:
    """Tests for SpeechModelManager singleton and device controls."""

    def test_singleton_identity(self):
        m1 = SpeechModelManager()
        m2 = SpeechModelManager()
        assert m1 is m2
        assert m1 is speech_model_manager

    def test_device_resolution(self):
        manager = SpeechModelManager()
        assert manager.device in ("cuda", "cpu")
        if torch.cuda.is_available():
            assert manager.device == "cuda"
            assert manager.dtype == torch.float16
        else:
            assert manager.device == "cpu"
            assert manager.dtype == torch.float32

    def test_cpu_fallback_on_gpu_failure(self):
        manager = SpeechModelManager()
        test_model_id = "test-fallback-model"
        original_device = manager._device
        original_dtype = manager._dtype

        try:
            with patch("transformers.AutoModelForSpeechSeq2Seq.from_pretrained") as mock_model_load:
                mock_model_instance = MagicMock()
                # First call on CUDA raises OutOfMemoryError, fallback call on CPU succeeds
                mock_model_load.side_effect = [
                    torch.cuda.OutOfMemoryError("CUDA out of memory"),
                    mock_model_instance,
                ]
                with patch("transformers.AutoProcessor.from_pretrained") as mock_proc:
                    mock_proc.return_value = MagicMock()
                    proc, model = manager.get_model(test_model_id)
                    assert model is mock_model_instance
                    assert manager.device == "cpu"
        finally:
            manager._device = original_device
            manager._dtype = original_dtype
            manager._loaded_models.pop(test_model_id, None)


# ==============================================================================
# 4. Mock vs. Real Mode Dispatcher Tests
# ==============================================================================

class TestSpeechDispatcher:
    """Tests for configuration toggle and transcribe_audio() interface."""

    def test_mock_mode_via_env_var(self, monkeypatch, temp_wav_file):
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "true")
        assert _is_mock_mode() is True

        result = transcribe_audio(temp_wav_file)
        assert result["is_mock"] is True
        assert result["confidence"] is None
        assert result["processing_time_seconds"] is None
        assert result["status"] == "success"
        validated = TranscriptionResponse.model_validate(result)
        assert validated.is_mock is True

    def test_mock_mode_uses_filename_heuristics(self, monkeypatch):
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "true")

        res_en = transcribe_audio("recording_en.wav")
        assert res_en["language"] == "en"

        res_hi = transcribe_audio("sample.hin.mp3")
        assert res_hi["language"] == "hi"

        res_kn = transcribe_audio("audio.kan.wav")
        assert res_kn["language"] == "kn"

    def test_invalid_path_in_any_mode_raises_input_error(self):
        with pytest.raises(AIInputError):
            transcribe_audio("")

    def test_unsupported_extension_in_any_mode_raises_file_error(self):
        with pytest.raises(AIFileError):
            transcribe_audio("document.docx")

    def test_frozen_public_signature_introspection(self):
        """
        Verify that transcribe_audio strictly conforms to the frozen public contract:
            transcribe_audio(audio_path: str) -> dict
        Rejects extra parameters or non-standard signatures.
        """
        import inspect

        sig = inspect.signature(transcribe_audio)
        param_names = list(sig.parameters.keys())

        # Strictly one parameter named 'audio_path'
        assert param_names == ["audio_path"]
        param = sig.parameters["audio_path"]
        assert param.default == inspect.Parameter.empty
        assert param.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD
        assert param.annotation in (str, "str")
        assert sig.return_annotation in (dict, "dict")

        # Calling with unexpected extra keyword arguments must raise TypeError
        with pytest.raises(TypeError):
            transcribe_audio("sample.wav", language="en")  # type: ignore

    def test_member3_import_contract(self):
        """Verify Member 3's agreed import paths for transcribe_audio."""
        from backend.ai.speech import transcribe_audio as public_fn
        from backend.ai.speech.mock import transcribe_audio as mock_fn

        assert callable(public_fn)
        assert callable(mock_fn)


# ==============================================================================
# 5. Real Inference Integration Tests (GPU / Model weights)
# ==============================================================================

class TestRealSpeechInference:
    """End-to-end integration tests using actual models on sample recordings."""

    @pytest.fixture(autouse=True)
    def enable_real_mode(self, monkeypatch):
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")

    def test_english_transcription_fidelity(self):
        eng_audio = REPO_ROOT / "datasets/audio/english/eng_audio.mp4"
        if not eng_audio.exists():
            pytest.skip("English audio fixture not present.")

        result = transcribe_audio(str(eng_audio))
        assert result["is_mock"] is False
        assert result["status"] == "success"
        assert result["language"] == "en"
        assert result["processing_time_seconds"] is not None
        assert result["duration_seconds"] is not None
        assert "scholarship" in result["text"].lower()

        # Validate against strict Pydantic model
        validated = TranscriptionResponse.model_validate(result)
        assert validated.is_mock is False
        assert validated.status == AIResponseStatus.SUCCESS

    def test_hindi_transcription_fidelity(self):
        hin_audio = REPO_ROOT / "datasets/processed_audio/hindi/hindi_test.wav"
        if not hin_audio.exists():
            pytest.skip("Hindi audio fixture not present.")

        result = transcribe_audio(str(hin_audio))
        assert result["is_mock"] is False
        assert result["language"] == "hi"
        assert len(result["text"]) > 0

    def test_kannada_transcription_fidelity(self):
        kan_audio = REPO_ROOT / "datasets/audio/kannada/kan_audio.mp4"
        if not kan_audio.exists():
            pytest.skip("Kannada audio fixture not present.")

        result = transcribe_audio(str(kan_audio))
        assert result["is_mock"] is False
        assert result["language"] == "kn"
        # Should transcribe actual Kannada characters, not repetitive loop
        assert "ಸರ್ಕಾರಿ" in result["text"] or "ವಿದ್ಯಾರ್ಥಿ" in result["text"] or "ಅರ್ಜಿ" in result["text"]
