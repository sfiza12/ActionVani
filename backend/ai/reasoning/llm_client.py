"""
ActionVani – Ollama HTTP Client for Stage C LLM Reasoning.

Thin HTTP wrapper around the Ollama /api/generate endpoint.
Never logs actual personal values. Never includes values in prompts.
"""

import json
import logging
from typing import Any, Dict

import requests

from backend.ai.common.exceptions import AIModelUnavailableError, AIProcessingError

logger = logging.getLogger(__name__)


class OllamaClient:
    """
    Thin HTTP client for the local Ollama API (/api/generate).

    Uses JSON mode (format="json") and temperature=0 for deterministic output.
    Raises AIModelUnavailableError on connection failure, AIProcessingError on
    timeout, bad JSON, or unexpected response schema.
    """

    def __init__(self, base_url: str, model: str, timeout: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._endpoint = f"{self._base_url}/api/generate"

    @property
    def model(self) -> str:
        return self._model

    def generate_json(self, prompt: str) -> Dict[str, Any]:
        """
        Call Ollama /api/generate with format="json" and stream=False.

        Args:
            prompt: Full prompt text (must NOT contain actual personal values).

        Returns:
            Parsed JSON dict from Ollama's 'response' field.

        Raises:
            AIModelUnavailableError: If Ollama daemon is not reachable.
            AIProcessingError: On timeout, bad JSON, missing 'response' key,
                               or response that is not a JSON object.
        """
        payload = {
            "model": self._model,
            "prompt": prompt,
            "format": "json",
            "stream": False,
            "options": {
                "temperature": 0,
                "num_predict": 512,
            },
        }

        try:
            resp = requests.post(
                self._endpoint,
                json=payload,
                timeout=self._timeout,
            )
        except requests.exceptions.ConnectionError as exc:
            raise AIModelUnavailableError(
                message=(
                    f"Ollama daemon is not reachable at {self._base_url}. "
                    "Start the Ollama service and retry."
                ),
                details={"endpoint": self._endpoint},
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise AIProcessingError(
                message=(
                    f"Ollama request timed out after {self._timeout}s. "
                    "Consider increasing ACTIONVANI_REASONING_TIMEOUT."
                ),
                details={"timeout_seconds": self._timeout},
            ) from exc
        except requests.exceptions.RequestException as exc:
            raise AIProcessingError(
                message="Ollama HTTP request failed.",
                details={"error_type": type(exc).__name__},
            ) from exc

        if resp.status_code != 200:
            raise AIProcessingError(
                message=f"Ollama returned HTTP {resp.status_code}.",
                details={"status_code": resp.status_code},
            )

        try:
            outer = resp.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIProcessingError(
                message="Ollama response is not valid JSON.",
                details={},
            ) from exc

        raw_text = outer.get("response", "")
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise AIProcessingError(
                message="Ollama 'response' field is missing or empty.",
                details={},
            )

        try:
            parsed = json.loads(raw_text)
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIProcessingError(
                message="Ollama 'response' content is not valid JSON.",
                details={},
            ) from exc

        if not isinstance(parsed, dict):
            raise AIProcessingError(
                message="Ollama response JSON is not a dict object.",
                details={"type_received": type(parsed).__name__},
            )

        return parsed
