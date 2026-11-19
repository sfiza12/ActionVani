"""
ActionVani – Intent Model Candidate Benchmarking & Calibration.

Benchmarks candidate encoders:
  - Candidate 1: google/muril-base-cased (Mean Pooling + Calibrated Softmax)
  - Candidate 2: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
  - Candidate 3: ai4bharat/indic-bert

Measures:
  - Accuracy, Precision, Recall, Macro F1, Weighted F1.
  - Probability calibration and top-2 margin on validation set.
  - Per-intent and per-language metrics (including noisy ASR).
  - Actual inference latency (ms) and peak GPU memory (GB).
"""

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import torch
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from transformers import AutoModel, AutoTokenizer

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE = torch.float16 if DEVICE == "cuda" else torch.float32

DATASET_DIR = ROOT / "datasets" / "evaluation" / "intent"
OUTPUT_DIR = DATASET_DIR / "benchmark"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CANDIDATES = [
    {
        "name": "MuRIL (google/muril-base-cased) [Mean Pooling]",
        "model_id": "google/muril-base-cased",
        "pooling": "mean",
    },
    {
        "name": "MuRIL (google/muril-base-cased) [[CLS] Token Baseline]",
        "model_id": "google/muril-base-cased",
        "pooling": "cls",
    },
    {
        "name": "Multilingual MiniLM (paraphrase-multilingual-MiniLM-L12-v2) [Mean Pooling]",
        "model_id": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        "pooling": "mean",
    },
]

LABELS = [
    "scholarship_application",
    "application_status",
    "document_assistance",
    "eshram_registration",
    "general_government_service",
    "unknown",
]
LABEL_TO_ID = {l: i for i, l in enumerate(LABELS)}
ID_TO_LABEL = {i: l for i, l in enumerate(LABELS)}


def load_dataset(filename):
    with open(DATASET_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


def mean_pooling(model_output, attention_mask):
    """
    Mean pooling over token embeddings taking attention_mask into account.
    Avoids [CLS] degradation for sentence-level semantic representations.
    """
    token_embeddings = model_output[0]  # First element of model_output contains all token embeddings
    input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
    sum_embeddings = torch.sum(token_embeddings * input_mask_expanded, 1)
    sum_mask = torch.clamp(input_mask_expanded.sum(1), min=1e-9)
    pooled = sum_embeddings / sum_mask
    # L2 normalize
    norm = torch.norm(pooled, p=2, dim=1, keepdim=True).clamp(min=1e-12)
    return pooled / norm


def cls_pooling(model_output):
    """
    [CLS] token representation (token 0) normalized.
    Used as an unpooled baseline to demonstrate the impact of pooling.
    """
    token_embeddings = model_output[0]
    cls_token = token_embeddings[:, 0]
    norm = torch.norm(cls_token, p=2, dim=1, keepdim=True).clamp(min=1e-12)
    return cls_token / norm


EMBEDDING_SCALE = 10.0


def extract_embeddings(texts, tokenizer, model, pooling="mean", batch_size=16):
    embeddings = []
    model.eval()

    for i in range(0, len(texts), batch_size):
        batch_texts = texts[i : i + batch_size]
        encoded = tokenizer(
            batch_texts,
            padding=True,
            truncation=True,
            max_length=128,
            return_tensors="pt",
        ).to(DEVICE)

        with torch.inference_mode():
            outputs = model(**encoded)
            if pooling == "cls":
                pooled = cls_pooling(outputs)
            else:
                pooled = mean_pooling(outputs, encoded["attention_mask"])
            embeddings.append(pooled.cpu().numpy())

    return np.vstack(embeddings) * EMBEDDING_SCALE


def calibrate_threshold_and_margin(clf, X_val, y_val):
    """
    Calibrate optimal confidence threshold tau and top-2 margin delta on validation set.
    """
    probs = clf.predict_proba(X_val)
    best_f1 = -1.0
    best_params = (0.40, 0.10)

    # Threshold grid search
    for tau in [0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55]:
        for delta in [0.05, 0.10, 0.15, 0.20]:
            preds = []
            for prob_vec in probs:
                sorted_probs = np.sort(prob_vec)[::-1]
                top1_idx = int(np.argmax(prob_vec))
                top1_prob = sorted_probs[0]
                top2_prob = sorted_probs[1] if len(sorted_probs) > 1 else 0.0

                # Conservative unknown assignment if low confidence or narrow margin
                if top1_prob < tau or (top1_prob - top2_prob) < delta:
                    preds.append(LABEL_TO_ID["unknown"])
                else:
                    preds.append(top1_idx)

            macro_f1 = f1_score(y_val, preds, average="macro")
            if macro_f1 > best_f1:
                best_f1 = macro_f1
                best_params = (tau, delta)

    return best_params[0], best_params[1], best_f1


def evaluate_candidate(candidate_info, train_data, val_data, test_data):
    name = candidate_info["name"]
    model_id = candidate_info["model_id"]
    pooling = candidate_info.get("pooling", "mean")
    print("\n" + "=" * 70)
    print(f"BENCHMARKING CANDIDATE: {name}")
    print("=" * 70)

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()

    # Load tokenizer and model
    print(f"Loading {model_id} on {DEVICE}...")
    load_start = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModel.from_pretrained(model_id, dtype=DTYPE).to(DEVICE)
    load_time = round(time.perf_counter() - load_start, 2)
    print(f"Loaded in {load_time}s.")

    # Prepare datasets
    train_texts = [d["text"] for d in train_data]
    train_labels = [LABEL_TO_ID[d["intent"]] for d in train_data]

    val_texts = [d["text"] for d in val_data]
    val_labels = [LABEL_TO_ID[d["intent"]] for d in val_data]

    test_texts = [d["text"] for d in test_data]
    test_labels = [LABEL_TO_ID[d["intent"]] for d in test_data]

    # Extract embeddings
    print(f"Extracting embeddings (pooling={pooling}) for train, val, test...")
    X_train = extract_embeddings(train_texts, tokenizer, model, pooling=pooling)
    X_val = extract_embeddings(val_texts, tokenizer, model, pooling=pooling)
    X_test = extract_embeddings(test_texts, tokenizer, model, pooling=pooling)

    # Train calibrated logistic head
    clf = LogisticRegression(C=1.0, max_iter=500, solver="lbfgs", random_state=42)
    clf.fit(X_train, train_labels)

    # Calibrate threshold and margin on validation set
    tau, delta, val_f1 = calibrate_threshold_and_margin(clf, X_val, val_labels)
    print(f"Validation Calibration: Optimal Threshold tau={tau}, Top-2 Margin delta={delta} (Val Macro F1: {val_f1*100:.2f}%)")

    # Evaluate on test set with latency timing
    test_probs = clf.predict_proba(X_test)
    test_preds = []
    latencies = []

    for idx, text in enumerate(test_texts):
        # Single-item inference latency measurement
        t0 = time.perf_counter()
        encoded = tokenizer(text, return_tensors="pt").to(DEVICE)
        with torch.inference_mode():
            out = model(**encoded)
            if pooling == "cls":
                emb = cls_pooling(out).cpu().numpy() * EMBEDDING_SCALE
            else:
                emb = mean_pooling(out, encoded["attention_mask"]).cpu().numpy() * EMBEDDING_SCALE
            prob = clf.predict_proba(emb)[0]
        latencies.append((time.perf_counter() - t0) * 1000.0)

        # Calibrated decision rule
        sorted_probs = np.sort(prob)[::-1]
        top1_idx = int(np.argmax(prob))
        top1_prob = sorted_probs[0]
        top2_prob = sorted_probs[1] if len(sorted_probs) > 1 else 0.0

        if top1_prob < tau or (top1_prob - top2_prob) < delta:
            test_preds.append(LABEL_TO_ID["unknown"])
        else:
            test_preds.append(top1_idx)

    # Calculate test metrics
    acc = float(np.mean(np.array(test_preds) == np.array(test_labels)))
    macro_f1 = float(f1_score(test_labels, test_preds, average="macro"))
    weighted_f1 = float(f1_score(test_labels, test_preds, average="weighted"))
    per_class_f1 = f1_score(test_labels, test_preds, average=None)

    # Per-language accuracy
    lang_results = {}
    for lang in ["en", "hi", "hi_roman", "kn", "kn_roman", "noisy_asr"]:
        indices = [i for i, d in enumerate(test_data) if d.get("language") == lang]
        if indices:
            sub_acc = float(np.mean(np.array(test_preds)[indices] == np.array(test_labels)[indices]))
            lang_results[lang] = round(sub_acc * 100, 2)

    # Hardware stats
    peak_vram_gb = 0.0
    if torch.cuda.is_available():
        peak_vram_gb = round(torch.cuda.max_memory_allocated(0) / (1024**3), 2)

    avg_latency_ms = round(float(np.mean(latencies)), 2)
    p95_latency_ms = round(float(np.percentile(latencies, 95)), 2)

    report = {
        "candidate": name,
        "model_id": model_id,
        "pooling_strategy": pooling,
        "calibrated_params": {"threshold_tau": tau, "margin_delta": delta},
        "test_metrics": {
            "overall_accuracy": round(acc * 100, 2),
            "macro_f1": round(macro_f1 * 100, 2),
            "weighted_f1": round(weighted_f1 * 100, 2),
            "per_intent_f1": {ID_TO_LABEL[i]: round(float(per_class_f1[i]) * 100, 2) for i in range(len(LABELS))},
            "per_language_accuracy": lang_results,
        },
        "hardware_metrics": {
            "avg_latency_ms": avg_latency_ms,
            "p95_latency_ms": p95_latency_ms,
            "peak_vram_gb": peak_vram_gb,
        },
    }

    print("\n--- TEST SET RESULTS ---")
    print(f"Overall Accuracy: {acc*100:.2f}% | Macro F1: {macro_f1*100:.2f}% | Weighted F1: {weighted_f1*100:.2f}%")
    print("Per-intent F1 scores:")
    for intent_name, score in report["test_metrics"]["per_intent_f1"].items():
        print(f"  • {intent_name:<28}: {score:.2f}%")
    print("\nPer-language accuracy:")
    for lang_code, score in lang_results.items():
        print(f"  • {lang_code:<12}: {score:.2f}%")
    print(f"\nLatency: avg={avg_latency_ms}ms, p95={p95_latency_ms}ms | Peak VRAM: {peak_vram_gb} GB")

    # Clean up model from GPU
    del model
    del tokenizer
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    return report


def main():
    train_data = load_dataset("train.json")
    val_data = load_dataset("val.json")
    test_data = load_dataset("test.json")

    print(f"Loaded: train={len(train_data)}, val={len(val_data)}, test={len(test_data)}")

    all_reports = []
    for cand in CANDIDATES:
        try:
            rep = evaluate_candidate(cand, train_data, val_data, test_data)
            all_reports.append(rep)
        except Exception as e:
            print(f"Error evaluating {cand['name']}: {e}")

    out_file = OUTPUT_DIR / "candidate_benchmark_results.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(all_reports, f, ensure_ascii=False, indent=2)

    print(f"\nAll candidate benchmarks saved to: {out_file}")


if __name__ == "__main__":
    main()
