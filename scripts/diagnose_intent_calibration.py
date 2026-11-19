"""
Diagnostic script for MuRIL intent classification calibration.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import torch
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, f1_score
from transformers import AutoModel, AutoTokenizer

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE = torch.float16 if DEVICE == "cuda" else torch.float32

DATASET_DIR = ROOT / "datasets" / "evaluation" / "intent"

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
    token_embeddings = model_output[0]
    input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
    sum_embeddings = torch.sum(token_embeddings * input_mask_expanded, 1)
    sum_mask = torch.clamp(input_mask_expanded.sum(1), min=1e-9)
    pooled = sum_embeddings / sum_mask
    norm = torch.norm(pooled, p=2, dim=1, keepdim=True).clamp(min=1e-12)
    return pooled / norm


def extract_embeddings(texts, tokenizer, model, batch_size=16):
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
            pooled = mean_pooling(outputs, encoded["attention_mask"])
            embeddings.append(pooled.cpu().numpy())
    return np.vstack(embeddings)


def main():
    train_data = load_dataset("train.json")
    val_data = load_dataset("val.json")
    test_data = load_dataset("test.json")

    print(f"Loaded: train={len(train_data)}, val={len(val_data)}, test={len(test_data)}", flush=True)

    print("Loading MuRIL on", DEVICE, "...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained("google/muril-base-cased")
    model = AutoModel.from_pretrained("google/muril-base-cased", dtype=DTYPE).to(DEVICE)

    train_texts = [d["text"] for d in train_data]
    train_labels = np.array([LABEL_TO_ID[d["intent"]] for d in train_data])

    val_texts = [d["text"] for d in val_data]
    val_labels = np.array([LABEL_TO_ID[d["intent"]] for d in val_data])

    test_texts = [d["text"] for d in test_data]
    test_labels = np.array([LABEL_TO_ID[d["intent"]] for d in test_data])

    print("Extracting embeddings...", flush=True)
    X_train_raw = extract_embeddings(train_texts, tokenizer, model)
    X_val_raw = extract_embeddings(val_texts, tokenizer, model)
    X_test_raw = extract_embeddings(test_texts, tokenizer, model)

    for scale in [1.0, 5.0, 10.0, 15.0]:
        X_train = X_train_raw * scale
        X_val = X_val_raw * scale
        X_test = X_test_raw * scale

        clf = LogisticRegression(C=1.0, max_iter=500, random_state=42)
        clf.fit(X_train, train_labels)

        train_acc = clf.score(X_train, train_labels)
        val_acc = clf.score(X_val, val_labels)
        test_acc = clf.score(X_test, test_labels)

        probs_val = clf.predict_proba(X_val)
        max_p_val = np.max(probs_val, axis=1)

        print(
            f"Scale={scale:<4} | Train: {train_acc*100:.1f}% | Val: {val_acc*100:.1f}% | Test: {test_acc*100:.1f}% | Mean Prob: {np.mean(max_p_val):.3f} [min: {np.min(max_p_val):.3f}, max: {np.max(max_p_val):.3f}]",
            flush=True,
        )

    # Let's inspect best C in detail
    best_clf = LogisticRegression(C=10.0, max_iter=500, random_state=42)
    best_clf.fit(X_train, train_labels)

    val_preds = best_clf.predict(X_val)
    print("\n--- VALIDATION REPORT (C=10.0, raw argmax) ---", flush=True)
    print(classification_report(val_labels, val_preds, target_names=LABELS), flush=True)

    probs_val = best_clf.predict_proba(X_val)

    # Test threshold tau and margin delta sweep
    print("\n--- THRESHOLD & MARGIN SWEEP (C=10.0 on Val) ---", flush=True)
    for tau in [0.0, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.60]:
        for delta in [0.0, 0.05, 0.10, 0.15]:
            preds = []
            for prob_vec in probs_val:
                sorted_probs = np.sort(prob_vec)[::-1]
                top1_idx = int(np.argmax(prob_vec))
                top1_prob = sorted_probs[0]
                top2_prob = sorted_probs[1] if len(sorted_probs) > 1 else 0.0

                if top1_prob < tau or (top1_prob - top2_prob) < delta:
                    preds.append(LABEL_TO_ID["unknown"])
                else:
                    preds.append(top1_idx)

            macro_f1 = f1_score(val_labels, preds, average="macro")
            acc = np.mean(np.array(preds) == val_labels)
            if macro_f1 > 0.80 or tau == 0.0:
                print(f"tau={tau:.2f}, delta={delta:.2f} -> Val Acc: {acc*100:.1f}%, Macro F1: {macro_f1*100:.2f}%", flush=True)


if __name__ == "__main__":
    main()
