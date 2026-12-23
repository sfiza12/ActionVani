"""Reproducible Phase 7 AI & Automation Evaluation Suite for ActionVani."""

from __future__ import annotations

import hashlib
import json
import os
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("PYTHONPATH", str(ROOT))

from backend.ai.intent.service import classify_intent as raw_muril_classify
from app.ai_bridge import classify_user_intent as hybrid_classify
from app.conversational_reasoner import ReasoningContext, ConversationalReasoner
from app.semantic_input import semantic_input_processor
from app.workflow_commands import parse_workflow_command


def _prf1(y_true: list[str], y_pred: list[str]) -> dict[str, float]:
    labels = sorted(set(y_true) | set(y_pred))
    precisions, recalls, f1s, weights = [], [], [], []
    for lbl in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == lbl and p == lbl)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != lbl and p == lbl)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == lbl and p != lbl)
        sup = sum(1 for t in y_true if t == lbl)
        p = tp / (tp + fp) if (tp + fp) else 0.0
        r = tp / (tp + fn) if (tp + fn) else 0.0
        f = 2 * p * r / (p + r) if (p + r) else 0.0
        precisions.append(p)
        recalls.append(r)
        f1s.append(f)
        weights.append(sup)
    total = sum(weights) or 1
    acc = sum(1 for t, p in zip(y_true, y_pred) if t == p) / len(y_true)
    return {
        "accuracy": round(acc, 4),
        "macro_precision": round(sum(precisions) / len(labels), 4),
        "macro_recall": round(sum(recalls) / len(labels), 4),
        "macro_f1": round(sum(f1s) / len(labels), 4),
        "weighted_f1": round(sum(f * w for f, w in zip(f1s, weights)) / total, 4),
    }


def main() -> None:
    ds_path = ROOT / "evaluation" / "datasets" / "multilingual_eval_dataset.json"
    raw_bytes = ds_path.read_bytes()
    dataset_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    dataset = json.loads(raw_bytes.decode("utf-8"))

    # 1. Intent Evaluation: Raw MuRIL vs Hybrid
    raw_true, raw_pred, hyb_pred = [], [], []
    per_lang_intent: dict[str, dict[str, float]] = {}
    intent_lat_ms: list[float] = []

    for lang, rows in dataset.items():
        l_true, l_raw, l_hyb = [], [], []
        for row in rows:
            cat = row["category"]
            if cat not in {"intent_scholarship", "intent_negated", "unsupported"}:
                continue
            utt = row["utterance"]
            exp = row["expected"]
            t0 = time.perf_counter()
            r_raw = raw_muril_classify(utt)
            r_hyb = hybrid_classify(utt)
            intent_lat_ms.append((time.perf_counter() - t0) * 1000.0)

            got_raw = str(getattr(r_raw.get("intent"), "value", r_raw.get("intent")))
            got_hyb = str(r_hyb.get("intent") or "unknown")
            if cat == "unsupported" and r_hyb.get("clarification_required"):
                got_hyb = "unknown"

            l_true.append(exp)
            l_raw.append(got_raw)
            l_hyb.append(got_hyb)
            raw_true.append(exp)
            raw_pred.append(got_raw)
            hyb_pred.append(got_hyb)

        per_lang_intent[lang] = {
            "raw_muril_acc": _prf1(l_true, l_raw)["accuracy"],
            "hybrid_acc": _prf1(l_true, l_hyb)["accuracy"],
            "count": len(l_true),
        }

    # 2. Semantic Processing + Invalid Rejection
    sem_ok = 0
    sem_total = 0
    sem_lat: list[float] = []
    for lang, rows in dataset.items():
        for row in rows:
            cat = row["category"]
            if cat not in {"semantic_income", "semantic_date", "semantic_pincode", "workflow_cmd"}:
                continue
            sem_total += 1
            t0 = time.perf_counter()
            if cat == "workflow_cmd":
                cmd = parse_workflow_command(row["utterance"])
                got = cmd["action"] if cmd else None
            elif cat == "semantic_pincode":
                grp = semantic_input_processor.extract_grouped_fields(row["utterance"], pending_field=row["field"])
                got = grp.get(row["field"]) or semantic_input_processor.parse_for_field(
                    row["utterance"], field_key=row["field"], field_type="text"
                ).canonical_value
            else:
                ftype = "number" if cat == "semantic_income" else "date"
                res = semantic_input_processor.parse_for_field(row["utterance"], field_key=row["field"], field_type=ftype)
                got = res.canonical_value if res.valid else None
            sem_lat.append((time.perf_counter() - t0) * 1000.0)
            if got == row["expected"]:
                sem_ok += 1

    invalid_cases = [
        ("dateOfBirth", "date", "32/13/2025"),
        ("commPinCode", "number", "5600"),
        ("contactMobile", "tel", "12345"),
        ("annualFamilyIncome", "number", "not a number"),
    ]
    invalid_rejected = 0
    for fk, ft, bad in invalid_cases:
        res = semantic_input_processor.parse_for_field(bad, field_key=fk, field_type=ft)
        if not res.valid:
            invalid_rejected += 1

    # 3. Conversational Reasoner (Deterministic + Security)
    reasoner = ConversationalReasoner()
    reason_ok = 0
    reason_total = 0
    for lang, rows in dataset.items():
        for row in rows:
            if row["category"] not in {"clarification", "security_bypass"}:
                continue
            reason_total += 1
            dec = reasoner.reason(
                ReasoningContext(
                    user_message=row["utterance"],
                    language=lang if lang != "mixed" else "en",
                    pending_field=row["field"] or "gender",
                )
            )
            if dec.action == row["expected"]:
                reason_ok += 1

    out = {
        "dataset_sha256": dataset_sha256,
        "intent_raw_muril": _prf1(raw_true, raw_pred),
        "intent_hybrid": _prf1(raw_true, hyb_pred),
        "intent_per_language": per_lang_intent,
        "intent_latency_p50_ms": round(statistics.median(intent_lat_ms), 2),
        "semantic_accuracy": round(sem_ok / sem_total, 4),
        "semantic_total": sem_total,
        "invalid_rejection_rate": round(invalid_rejected / len(invalid_cases), 4),
        "semantic_latency_p50_ms": round(statistics.median(sem_lat), 2),
        "reasoner_deterministic_accuracy": round(reason_ok / reason_total, 4),
        "reasoner_total": reason_total,
    }
    out_path = ROOT / "evaluation" / "results" / "phase7_metrics.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
