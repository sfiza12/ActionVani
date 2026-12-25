"""
ActionVani – Intent Classification Submodule.

Provides multilingual intent classification and conservative slot extraction
for English, Hindi, Kannada, Hinglish, and Kanglish.
Exports the public classify_intent() interface conforming to Member 3 integration contracts.
"""

from backend.ai.intent.service import classify_intent

__all__ = ["classify_intent"]
