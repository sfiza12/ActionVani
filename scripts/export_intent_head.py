"""
ActionVani – Export Calibrated Intent Classification Head Weights.

Trains calibrated logistic regression head on balanced multilingual datasets
and exports the linear projection weights (coef_, intercept_, classes_) to .npz.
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
from transformers import AutoModel, AutoTokenizer

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE = torch.float16 if DEVICE == "cuda" else torch.float32

DATASET_DIR = ROOT / "datasets" / "evaluation" / "intent"
WEIGHTS_DIR = ROOT / "backend" / "ai" / "intent" / "weights"
WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)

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
EMBEDDING_SCALE = 10.0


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
    return np.vstack(embeddings) * EMBEDDING_SCALE


def main():
    with open(DATASET_DIR / "train.json", "r", encoding="utf-8") as f:
        train_data = json.load(f)
    with open(DATASET_DIR / "val.json", "r", encoding="utf-8") as f:
        val_data = json.load(f)

    all_data = train_data + val_data
    texts = [d["text"] for d in all_data]
    labels = np.array([LABEL_TO_ID[d["intent"]] for d in all_data])

    print(f"Loading MuRIL to extract embeddings for {len(texts)} samples on {DEVICE}...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained("google/muril-base-cased")
    model = AutoModel.from_pretrained("google/muril-base-cased", dtype=DTYPE).to(DEVICE)

    X = extract_embeddings(texts, tokenizer, model)
    print(f"Extracted embeddings of shape {X.shape}. Fitting LogisticRegression...", flush=True)

    clf = LogisticRegression(C=1.0, max_iter=500, random_state=42)
    clf.fit(X, labels)

    out_file = WEIGHTS_DIR / "intent_head_weights.npz"
    np.savez_compressed(
        out_file,
        weights=clf.coef_,
        bias=clf.intercept_,
        classes=np.array(LABELS),
        scale=EMBEDDING_SCALE,
        threshold_tau=0.25,
        margin_delta=0.05,
    )

    print(f"Saved calibrated intent head weights to: {out_file}", flush=True)


if __name__ == "__main__":
    main()
