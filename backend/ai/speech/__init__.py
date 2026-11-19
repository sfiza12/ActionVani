"""
ActionVani – Speech Processing Submodule.

Provides speech transcription (ASR) for English, Hindi, and Kannada.
Exports the public transcribe_audio() interface conforming to Member 3 integration contracts.
"""

from backend.ai.speech.service import transcribe_audio

__all__ = ["transcribe_audio"]
