"""
ActionVani – Speech Pipeline Benchmark & Evaluation Script.

Evaluates:
  - English, Hindi, and Kannada speech recognition quality.
  - Word Error Rate (WER) and Character Error Rate (CER).
  - Inference latency per language.
  - Peak GPU memory usage on RTX 4050.
"""

import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import torch

from backend.ai.speech.service import transcribe_audio

# Ground-truth reference transcripts for datasets/audio recordings
BENCHMARK_SAMPLES = [
    {
        "language": "en",
        "audio_path": str(ROOT / "datasets/audio/english/eng_audio.mp4"),
        "reference": "I want to apply for a government scholarship. Please help me complete the application.",
    },
    {
        "language": "hi",
        "audio_path": str(ROOT / "datasets/processed_audio/hindi/hindi_test.wav"),
        "reference": "मुझे सरकारी छात्रवृत्ति के लिए आवेदन करना है कृपया आवेदन भरने में मेरी मदद कीजिए",
    },
    {
        "language": "kn",
        "audio_path": str(ROOT / "datasets/audio/kannada/kan_audio.mp4"),
        "reference": "ನಾನು ಸರ್ಕಾರಿ ವಿದ್ಯಾರ್ಥಿ ವೇತನಕ್ಕೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಬೇಕು ದಯವಿಟ್ಟು ಅರ್ಜಿ ತುಂಬಲು ಸಹಾಯ ಮಾಡಿ",
    },
]


def levenshtein_distance(seq1, seq2):
    """Compute Levenshtein edit distance between two sequences."""
    n1, n2 = len(seq1), len(seq2)
    dp = [[0] * (n2 + 1) for _ in range(n1 + 1)]

    for i in range(n1 + 1):
        dp[i][0] = i
    for j in range(n2 + 1):
        dp[0][j] = j

    for i in range(1, n1 + 1):
        for j in range(1, n2 + 1):
            cost = 0 if seq1[i - 1] == seq2[j - 1] else 1
            dp[i][j] = min(
                dp[i - 1][j] + 1,       # Deletion
                dp[i][j - 1] + 1,       # Insertion
                dp[i - 1][j - 1] + cost  # Substitution
            )

    return dp[n1][n2]


def compute_wer(hypothesis: str, reference: str) -> float:
    """Compute Word Error Rate (WER)."""
    hyp_words = hypothesis.strip().lower().split()
    ref_words = reference.strip().lower().split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    dist = levenshtein_distance(hyp_words, ref_words)
    return round(dist / len(ref_words), 4)


def compute_cer(hypothesis: str, reference: str) -> float:
    """Compute Character Error Rate (CER)."""
    hyp_chars = [c for c in hypothesis.strip().lower() if not c.isspace()]
    ref_chars = [c for c in reference.strip().lower() if not c.isspace()]
    if not ref_chars:
        return 0.0 if not hyp_chars else 1.0
    dist = levenshtein_distance(hyp_chars, ref_chars)
    return round(dist / len(ref_chars), 4)


def normalize_unicode(text: str) -> str:
    """Canonical Unicode NFC normalization."""
    return unicodedata.normalize("NFC", text.strip())


def normalize_punctuation(text: str) -> str:
    """Remove standard and Indic punctuation (periods, commas, danda, etc.)."""
    cleaned = re.sub(r"[.,?!:;।॥\-\"\']+", "", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def run_benchmark():
    print("=" * 70)
    print("ACTIONVANI SPEECH RECOGNITION BENCHMARK (PHASE 1 - VERIFICATION)")
    print("=" * 70)

    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
        print(f"Device: CUDA ({torch.cuda.get_device_name(0)})")
    else:
        print("Device: CPU")

    results = []

    # Ensure mock mode is OFF for benchmarking
    os.environ["ACTIONVANI_USE_MOCK_AI"] = "false"

    for sample in BENCHMARK_SAMPLES:
        lang = sample["language"]
        audio_path = sample["audio_path"]
        ref_text = sample["reference"]

        print(f"\n--- Evaluating Language: {lang.upper()} ---")
        print(f"File: {Path(audio_path).name}")

        try:
            start = time.perf_counter()
            # Call exact frozen public signature: transcribe_audio(audio_path: str)
            response = transcribe_audio(audio_path)
            total_time = round(time.perf_counter() - start, 2)

            hyp_raw = response["text"]

            # 1. Raw Metrics
            raw_wer = compute_wer(hyp_raw, ref_text)
            raw_cer = compute_cer(hyp_raw, ref_text)

            # 2. Unicode Normalized (NFC) Metrics
            hyp_nfc = normalize_unicode(hyp_raw)
            ref_nfc = normalize_unicode(ref_text)
            nfc_wer = compute_wer(hyp_nfc, ref_nfc)
            nfc_cer = compute_cer(hyp_nfc, ref_nfc)

            # 3. Punctuation Normalized Metrics
            hyp_punct = normalize_punctuation(hyp_nfc)
            ref_punct = normalize_punctuation(ref_nfc)
            punct_wer = compute_wer(hyp_punct, ref_punct)
            punct_cer = compute_cer(hyp_punct, ref_punct)

            entry = {
                "language": lang,
                "file": Path(audio_path).name,
                "detected_language": response.get("language"),
                "duration_seconds": response.get("duration_seconds"),
                "processing_time_seconds": response.get("processing_time_seconds"),
                "total_elapsed_seconds": total_time,
                "hypothesis_raw": hyp_raw,
                "reference": ref_text,
                "raw_metrics": {"wer": raw_wer, "cer": raw_cer},
                "unicode_nfc_metrics": {"wer": nfc_wer, "cer": nfc_cer},
                "punct_normalized_metrics": {"wer": punct_wer, "cer": punct_cer},
                "status": "success",
            }

            print(f"Hypothesis: {hyp_raw}")
            print(f"Reference:  {ref_text}")
            print(f"Detected:   {response.get('language')}")
            print(f"Inference Latency: {response.get('processing_time_seconds')}s (Audio Duration: {response.get('duration_seconds')}s)")
            print(f"  • Raw:                  WER: {raw_wer * 100:.2f}% | CER: {raw_cer * 100:.2f}%")
            print(f"  • Unicode NFC:          WER: {nfc_wer * 100:.2f}% | CER: {nfc_cer * 100:.2f}%")
            print(f"  • Punctuation-Stripped: WER: {punct_wer * 100:.2f}% | CER: {punct_cer * 100:.2f}%")

        except Exception as e:
            entry = {
                "language": lang,
                "file": Path(audio_path).name,
                "status": "failed",
                "error": str(e),
            }
            print(f"FAILED: {e}")

        results.append(entry)

    peak_vram_gb = 0.0
    if torch.cuda.is_available():
        peak_vram_gb = round(torch.cuda.max_memory_allocated(0) / (1024**3), 2)
        print(f"\nPeak GPU Memory Allocated: {peak_vram_gb} GB / 6.0 GB")

    output_dir = ROOT / "datasets" / "evaluation" / "speech" / "benchmark"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "speech_phase1_benchmark.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(
            {"results": results, "peak_gpu_vram_gb": peak_vram_gb},
            f,
            ensure_ascii=False,
            indent=2,
        )

    print(f"\nBenchmark report saved to: {output_file}")
    print("=" * 70)
    return results, peak_vram_gb


if __name__ == "__main__":
    run_benchmark()
