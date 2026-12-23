"""Non-expensive AI runtime readiness & preflight inspection."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def check_ai_readiness() -> dict[str, Any]:
    """Check model weight and cache availability without loading heavy models or exposing paths."""
    # 1. EasyOCR local weights
    easyocr_dir = Path.home() / ".EasyOCR" / "model"
    expected_ocr = (
        "craft_mlt_25k.pth",
        "english_g2.pth",
        "devanagari.pth",
        "kannada.pth",
    )
    ocr_missing = [name for name in expected_ocr if not (easyocr_dir / name).is_file()]
    ocr_status = "ready" if not ocr_missing else "unavailable"

    # 2. Intent model (local classification head + MuRIL HF cache)
    head_path = (
        Path(__file__).resolve().parent.parent
        / "ai"
        / "intent"
        / "weights"
        / "intent_head_weights.npz"
    )
    head_ready = head_path.is_file()
    muril_cached = False
    try:
        from huggingface_hub import try_to_load_from_cache

        muril_cached = bool(
            try_to_load_from_cache("google/muril-base-cased", "config.json")
        )
    except Exception:
        muril_cached = False
    intent_status = (
        "ready"
        if (head_ready and muril_cached)
        else ("download_required" if head_ready else "unavailable")
    )

    # 3. Whisper speech models (HF cache)
    whisper_en_cached = False
    whisper_kn_cached = False
    try:
        from huggingface_hub import try_to_load_from_cache

        whisper_en_cached = bool(
            try_to_load_from_cache("openai/whisper-small", "config.json")
        )
        whisper_kn_cached = bool(
            try_to_load_from_cache("vasista22/whisper-kannada-medium", "config.json")
        )
    except Exception:
        pass
    speech_status = (
        "ready"
        if (whisper_en_cached and whisper_kn_cached)
        else ("partial_cache" if (whisper_en_cached or whisper_kn_cached) else "download_required")
    )

    # 4. Ollama local conversational LLM status (distinguishes cached/reachable vs live inference)
    import os
    import requests
    from app.conversational_reasoner import conversational_reasoner

    ollama_url = os.environ.get("ACTIONVANI_OLLAMA_URL", "http://127.0.0.1:11434").strip().rstrip("/")
    ollama_model = os.environ.get("ACTIONVANI_OLLAMA_MODEL", "llama3:latest").strip()
    ollama_reachable = False
    model_installed = False
    try:
        resp = requests.get(f"{ollama_url}/api/tags", timeout=1.5)
        if resp.status_code == 200:
            ollama_reachable = True
            names = [m.get("name", "") for m in resp.json().get("models", []) if isinstance(m, dict)]
            model_installed = ollama_model in names or any(n.split(":")[0] == ollama_model.split(":")[0] for n in names)
    except Exception:
        pass

    return {
        "backend_server": "ready",
        "models": {
            "ocr": {
                "status": ocr_status,
                "engine": "easyocr+pymupdf",
                "missing_weights": ocr_missing,
            },
            "intent": {
                "status": intent_status,
                "model_id": "google/muril-base-cased",
                "head_weights_present": head_ready,
                "encoder_cached": muril_cached,
            },
            "speech": {
                "status": speech_status,
                "primary_model_id": "openai/whisper-small",
                "kannada_model_id": "vasista22/whisper-kannada-medium",
                "primary_cached": whisper_en_cached,
                "kannada_cached": whisper_kn_cached,
            },
            "conversational_llm": {
                "status": "ready" if (ollama_reachable and model_installed) else "unavailable",
                "provider": "ollama",
                "model_id": ollama_model,
                "ollama_reachable": ollama_reachable,
                "model_installed": model_installed,
                "conversational_llm_enabled": conversational_reasoner.is_llm_enabled(),
                "last_inference_succeeded": conversational_reasoner.last_llm_inference_ok,
                "last_inference_latency_ms": conversational_reasoner.last_llm_latency_ms,
                "last_inference_error": conversational_reasoner.last_llm_error,
            },
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(check_ai_readiness(), indent=2))
