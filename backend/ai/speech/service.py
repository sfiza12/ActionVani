"""
ActionVani – Speech Recognition Service.

Core implementation of transcribe_audio() providing both real Whisper ASR inference
and deterministic mock execution controlled by configuration.

Contract:
    transcribe_audio(audio_path: str, language: Optional[str] = None) -> dict

Features:
  - Audio file validation (path, existence, extension, non-empty).
  - Preprocessing (FFmpeg / soundfile, mono conversion, 16,000 Hz resampling).
  - Acoustic language identification across supported Indic languages (en, hi, kn).
  - Model routing:
      - 'openai/whisper-small' for English and Hindi.
      - 'vasista22/whisper-kannada-medium' for Kannada.
  - VRAM-conscious memory management (6 GB budget).
  - Controlled CPU fallback.
  - Configuration-driven mock toggle preserving is_mock accuracy.
"""

import os
import time
from typing import Optional

import torch

from backend.ai.common.config import ai_config
from backend.ai.common.exceptions import (
    AIError,
    AIFileError,
    AIInputError,
    AIProcessingError,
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
    KANNADA_MODEL_ID,
    PRIMARY_MODEL_ID,
    speech_model_manager,
)


def _is_mock_mode() -> bool:
    """
    Determine whether mock mode is currently enabled via configuration
    or environment variables.
    """
    if ai_config.use_mock_data:
        return True

    env_mock = os.getenv("ACTIONVANI_USE_MOCK_AI", "") or os.getenv("AI_USE_MOCK", "")
    return env_mock.strip().lower() in ("true", "1", "yes", "on")


def detect_audio_language(
    processor, model, input_features: torch.Tensor
) -> SupportedLanguage:
    """
    Acoustically identify the language (en, hi, kn) from Whisper input features.

    Uses decoder start token logits to compute the highest probability language
    token among the supported languages.

    Args:
        processor: Whisper AutoProcessor.
        model: Whisper AutoModelForSpeechSeq2Seq.
        input_features: Preprocessed mel-spectrogram tensor on target device.

    Returns:
        SupportedLanguage: One of SupportedLanguage.EN, .HI, .KN.
    """
    device = input_features.device

    # Token IDs for supported regional languages in Whisper tokenizer
    candidate_langs = [SupportedLanguage.EN, SupportedLanguage.HI, SupportedLanguage.KN]
    lang_token_ids = {
        lang: processor.tokenizer.convert_tokens_to_ids(f"<|{lang.value}|>")
        for lang in candidate_langs
    }

    try:
        decoder_start_id = model.config.decoder_start_token_id
        dec_input = torch.tensor([[decoder_start_id]], device=device)

        with torch.inference_mode():
            out = model(input_features, decoder_input_ids=dec_input)
            logits = out.logits[0, -1]

        scores = {lang: logits[tid].item() for lang, tid in lang_token_ids.items() if tid is not None}
        best_lang = max(scores, key=scores.get)
        return best_lang
    except Exception:
        # Fall back to English if acoustic detection fails
        return SupportedLanguage.EN


def transcribe_audio(audio_path: str, language: Optional[str] = None) -> dict:
    """
    Transcribe vernacular citizen speech into text.

    Agreed frozen integration contract with Member 3:
        transcribe_audio(audio_path: str, language: Optional[str] = None) -> dict

    Args:
        audio_path: Path string to the audio or video recording.
        language: Optional language hint ('en', 'hi', 'kn').

    Returns:
        dict: TranscriptionResponse-compliant dictionary.

    Raises:
        AIInputError: If audio_path is not a valid non-empty string.
        AIFileError: If file has an unsupported extension or does not exist.
        AIProcessingError: If real model inference fails.
    """
    return _transcribe_audio_internal(audio_path=audio_path, language=language)


def _transcribe_audio_internal(audio_path: str, language: Optional[str] = None) -> dict:
    """
    Internal speech transcription implementation supporting optional language guidance
    for benchmarking and evaluation without altering the public integration contract.

    Args:
        audio_path: Path string to the audio or video recording.
        language: Optional language hint ('en', 'hi', 'kn').
                  If omitted, language is detected acoustically.

    Returns:
        dict: TranscriptionResponse-compliant dictionary.

    Raises:
        AIInputError: If audio_path is not a valid non-empty string.
        AIFileError: If file has an unsupported extension or does not exist.
        AIProcessingError: If real model inference fails.
    """
    # --------------------------------------------------------------------------
    # 1. Input Validation
    # --------------------------------------------------------------------------
    if not isinstance(audio_path, str) or not audio_path.strip():
        raise AIInputError(
            message="audio_path must be a non-empty string.",
            details={"parameter": "audio_path"},
        )

    clean_path = audio_path.strip()

    # Extension validation (common to both mock and real modes)
    _, ext = os.path.splitext(clean_path.lower())
    if ext not in SUPPORTED_AUDIO_EXTENSIONS:
        raise AIFileError(
            message=f"Unsupported audio file extension '{ext}'. Supported: {', '.join(SUPPORTED_AUDIO_EXTENSIONS)}.",
            details={"extension": ext, "supported": list(SUPPORTED_AUDIO_EXTENSIONS)},
        )

    # --------------------------------------------------------------------------
    # 2. Mock Mode Dispatch
    # --------------------------------------------------------------------------
    if _is_mock_mode():
        from backend.ai.speech.mock import transcribe_audio as mock_transcribe

        return mock_transcribe(clean_path)

    # --------------------------------------------------------------------------
    # 3. Real Audio Preprocessing
    # --------------------------------------------------------------------------
    audio_data, duration_seconds = load_and_preprocess_audio(clean_path)

    # --------------------------------------------------------------------------
    # 4. Language Resolution & Model Routing
    # --------------------------------------------------------------------------
    target_language: Optional[SupportedLanguage] = None
    if language is not None:
        target_language = SupportedLanguage.normalize(language)

    # Load primary model for initial processing and language detection
    primary_processor, primary_model = speech_model_manager.get_model(PRIMARY_MODEL_ID)
    device = speech_model_manager.device
    dtype = speech_model_manager.dtype

    inputs = primary_processor(
        audio_data,
        sampling_rate=TARGET_SAMPLE_RATE,
        return_tensors="pt",
    )
    input_features = inputs.input_features.to(device=device, dtype=dtype)

    # Detect language acoustically if not explicitly provided
    if target_language is None:
        target_language = detect_audio_language(primary_processor, primary_model, input_features)

    # Select model based on resolved language
    # For Kannada, use the specialized vasista22/whisper-kannada-medium
    # For English and Hindi, use openai/whisper-small
    if target_language == SupportedLanguage.KN:
        active_model_id = KANNADA_MODEL_ID
        active_processor, active_model = speech_model_manager.get_model(KANNADA_MODEL_ID)

        # Re-prepare features if processor differs
        inputs_kn = active_processor(
            audio_data,
            sampling_rate=TARGET_SAMPLE_RATE,
            return_tensors="pt",
        )
        features = inputs_kn.input_features.to(device=device, dtype=dtype)
    else:
        active_model_id = PRIMARY_MODEL_ID
        active_processor, active_model = primary_processor, primary_model
        features = input_features

    # --------------------------------------------------------------------------
    # 5. Model Inference & Decoding
    # --------------------------------------------------------------------------
    start_time = time.perf_counter()

    try:
        forced_decoder_ids = active_processor.get_decoder_prompt_ids(
            language=target_language.value,
            task="transcribe",
        )
        active_model.generation_config.forced_decoder_ids = forced_decoder_ids
        active_model.generation_config.max_length = None

        with torch.inference_mode():
            generated_ids = active_model.generate(
                features,
                max_new_tokens=256,
            )

        elapsed = time.perf_counter() - start_time

        transcription = active_processor.batch_decode(
            generated_ids,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        )[0].strip()

    except Exception as e:
        raise AIProcessingError(
            message=f"Speech transcription failed during model inference: {e}",
            details={"model_id": active_model_id, "language": target_language.value, "error": str(e)},
        ) from e

    # --------------------------------------------------------------------------
    # 6. Response Construction & Validation
    # --------------------------------------------------------------------------
    response = TranscriptionResponse(
        status=AIResponseStatus.SUCCESS,
        text=transcription,
        language=target_language,
        confidence=None,
        duration_seconds=duration_seconds,
        processing_time_seconds=round(elapsed, 2),
        is_mock=False,
        error_message=None,
    )

    return response.model_dump()
