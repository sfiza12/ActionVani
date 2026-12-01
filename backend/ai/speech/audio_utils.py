"""
ActionVani – Speech Audio Utilities.

Handles audio file validation, decoding, channel conversion to mono,
and resampling to the 16,000 Hz standard expected by Whisper ASR models.

Supported formats: .wav, .mp3, .mp4, .flac, .ogg, .webm, .m4a.
"""

import os
import subprocess
from pathlib import Path
from typing import Tuple

import imageio_ffmpeg
import numpy as np
import soundfile as sf

from backend.ai.common.exceptions import AIFileError, AIInputError

# Supported audio and media container extensions
SUPPORTED_AUDIO_EXTENSIONS = (
    ".wav",
    ".mp3",
    ".mp4",
    ".flac",
    ".ogg",
    ".webm",
    ".m4a",
)

TARGET_SAMPLE_RATE = 16000


def validate_audio_path(audio_path: str) -> Path:
    """
    Validate that the provided audio path is a valid non-empty string,
    points to an existing file with a supported extension, and is non-empty.

    Args:
        audio_path: Path string to the audio file.

    Returns:
        Path: Resolved Path object.

    Raises:
        AIInputError: If audio_path is not a valid non-empty string.
        AIFileError: If the file does not exist, has an unsupported extension,
                     or has zero size.
    """
    if not isinstance(audio_path, str) or not audio_path.strip():
        raise AIInputError(
            message="audio_path must be a non-empty string.",
            details={"parameter": "audio_path"},
        )

    clean_path = Path(audio_path.strip()).resolve()

    _, ext = os.path.splitext(clean_path.name.lower())
    if ext not in SUPPORTED_AUDIO_EXTENSIONS:
        raise AIFileError(
            message=f"Unsupported audio file extension '{ext}'. Supported: {', '.join(SUPPORTED_AUDIO_EXTENSIONS)}.",
            details={"extension": ext, "supported": list(SUPPORTED_AUDIO_EXTENSIONS)},
        )

    if not clean_path.exists():
        raise AIFileError(
            message=f"Audio file not found at path: {clean_path}",
            details={"path": str(clean_path)},
        )

    if clean_path.stat().st_size == 0:
        raise AIFileError(
            message=f"Audio file is empty (0 bytes): {clean_path}",
            details={"path": str(clean_path)},
        )

    return clean_path


def convert_media_to_pcm16_wav(input_path: Path) -> Tuple[np.ndarray, int]:
    """
    Convert arbitrary audio/video media (e.g. .mp4, .webm, .m4a, .mp3)
    into 16kHz mono float32 numpy array using FFmpeg via imageio-ffmpeg.

    Args:
        input_path: Validated Path to media file.

    Returns:
        Tuple of (numpy float32 audio array, sample_rate).

    Raises:
        AIFileError: If FFmpeg conversion fails or produces empty output.
    """
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    # Run FFmpeg to decode audio stream into raw 16-bit PCM s16le stdout
    command = [
        ffmpeg_exe,
        "-y",
        "-i", str(input_path),
        "-vn",                 # Disable video recording
        "-ac", "1",            # Force mono
        "-ar", str(TARGET_SAMPLE_RATE),  # 16,000 Hz
        "-f", "s16le",         # Raw PCM signed 16-bit little-endian
        "-",                   # Output to pipe (stdout)
    ]

    try:
        process = subprocess.run(
            command,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.decode("utf-8", errors="replace") if e.stderr else str(e)
        raise AIFileError(
            message=f"Failed to decode audio file using FFmpeg: {input_path.name}",
            details={"ffmpeg_error": err_msg[:300]},
        ) from e

    raw_bytes = process.stdout
    if not raw_bytes:
        raise AIFileError(
            message=f"Decoded audio stream is empty for: {input_path.name}",
            details={"path": str(input_path)},
        )

    # Convert raw 16-bit PCM bytes to float32 normalized between -1.0 and 1.0
    audio_int16 = np.frombuffer(raw_bytes, dtype=np.int16)
    audio_float32 = audio_int16.astype(np.float32) / 32768.0

    return audio_float32, TARGET_SAMPLE_RATE


def load_and_preprocess_audio(audio_path: str) -> Tuple[np.ndarray, float]:
    """
    Load an audio file, convert it to 16 kHz mono float32, and compute its duration.

    Args:
        audio_path: Path string to the audio file.

    Returns:
        Tuple of:
            - audio_data: 1D numpy array of float32 values sampled at 16,000 Hz.
            - duration_seconds: Float representing duration in seconds.

    Raises:
        AIInputError: If audio_path is invalid.
        AIFileError: If the file cannot be read, decoded, or is empty.
    """
    validated_path = validate_audio_path(audio_path)
    ext = validated_path.suffix.lower()

    # For standard uncompressed WAV files, try fast soundfile read first
    if ext == ".wav":
        try:
            data, sr = sf.read(str(validated_path), dtype="float32")
            if data.size == 0:
                raise AIFileError(
                    message=f"Audio file is empty: {validated_path.name}",
                    details={"path": str(validated_path)},
                )

            # Convert multi-channel to mono
            if data.ndim > 1:
                data = data.mean(axis=1)

            # If sample rate matches target, we are done
            if sr == TARGET_SAMPLE_RATE:
                duration = len(data) / TARGET_SAMPLE_RATE
                return data, round(duration, 3)

            # If sample rate differs, fall through to FFmpeg resampling
        except Exception:
            # Fall back to FFmpeg if soundfile encounters unusual headers/codecs
            pass

    # Use FFmpeg pipeline for video containers (.mp4, .webm), compressed audio (.mp3, .m4a),
    # or WAV files requiring resampling
    audio_data, sr = convert_media_to_pcm16_wav(validated_path)

    if audio_data.size == 0:
        raise AIFileError(
            message=f"Decoded audio data is empty: {validated_path.name}",
            details={"path": str(validated_path)},
        )

    duration = len(audio_data) / sr
    return audio_data, round(duration, 3)
