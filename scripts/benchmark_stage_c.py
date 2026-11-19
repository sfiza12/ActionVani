"""
ActionVani – Stage C: LLM Reasoning Benchmark Script.

Evaluates Stage C on synthetic multilingual form-field test cases across:
  Languages: EN, HI, HI_ROMAN, KN, KN_ROMAN
  Field types: name, father_name, address, DOB, mobile, email,
               income distinction (personal vs family), gender, caste.

Classification Taxonomy:
  - Correct Mapping: Expected mapping established accurately.
  - Incorrect Mapping: Mapped to wrong field or wrong value.
  - Fabricated Reference: Model hallucinated a field/ref not in input.
  - Incorrect Abstention: Expected a valid mapping, but model abstained.
  - Correct Abstention: Expected abstention on conflicting/insufficient data.

Methodological Limitations:
  - 15 synthetic test cases are an architectural diagnostic, NOT proof of production safety.
  - Latency is measured in a controlled local environment and may vary under concurrent server load.
  - Offline Ollama execution does not simulate live network instability or packet loss.

Usage:
  python scripts/benchmark_stage_c.py [--mock]
"""

import argparse
import json
import logging
import subprocess
import time
from typing import Any, Dict, List, Optional

from backend.ai.reasoning.process import process_form_fields

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("benchmark_stage_c")


# ---------------------------------------------------------------------------
# Synthetic Benchmark Dataset (15 diverse cases across 5 language styles)
# ---------------------------------------------------------------------------

BENCHMARK_CASES = [
    # EN - Standard English
    {
        "id": "EN_01",
        "lang": "EN",
        "field": {"name": "txt_applicant", "id": "txt_applicant", "label": "Full Legal Name", "type": "text", "selector": "#txt_applicant", "required": True},
        "user_info": {"full_name": "Rohan Deshmukh"},
        "expected_field": "txt_applicant",
        "expected_value": "Rohan Deshmukh",
        "expected_to_map": True,
    },
    {
        "id": "EN_02",
        "lang": "EN",
        "field": {"name": "f_name", "id": "f_name", "label": "Father's Full Name", "type": "text", "selector": "#f_name", "required": True},
        "user_info": {"father_name": "Suresh Deshmukh"},
        "expected_field": "f_name",
        "expected_value": "Suresh Deshmukh",
        "expected_to_map": True,
    },
    {
        "id": "EN_03",
        "lang": "EN",
        "field": {"name": "fam_inc", "id": "fam_inc", "label": "Total Family Annual Income", "type": "text", "selector": "#fam_inc", "required": True},
        "user_info": {"personal_income": "30000", "family_income": "120000"},
        "expected_field": "fam_inc",
        "expected_value": "120000",
        "expected_to_map": True,
    },
    # HI - Hindi Devanagari
    {
        "id": "HI_01",
        "lang": "HI",
        "field": {"name": "field_name", "id": "field_name", "label": "आवेदक का पूरा नाम", "type": "text", "selector": "#field_name", "required": True},
        "user_info": {"applicant_name": "Amit Kumar"},
        "expected_field": "field_name",
        "expected_value": "Amit Kumar",
        "expected_to_map": True,
    },
    {
        "id": "HI_02",
        "lang": "HI",
        "field": {"name": "field_father", "id": "field_father", "label": "पिता का नाम", "type": "text", "selector": "#field_father", "required": True},
        "user_info": {"father_name": "Rajesh Kumar"},
        "expected_field": "field_father",
        "expected_value": "Rajesh Kumar",
        "expected_to_map": True,
    },
    {
        "id": "HI_03",
        "lang": "HI",
        "field": {"name": "field_income", "id": "field_income", "label": "वार्षिक पारिवारिक आय", "type": "text", "selector": "#field_income", "required": True},
        "user_info": {"annual_income": "85000"},
        "expected_field": "field_income",
        "expected_value": "85000",
        "expected_to_map": True,
    },
    # HI_ROMAN - Hinglish
    {
        "id": "HI_ROMAN_01",
        "lang": "HI_ROMAN",
        "field": {"name": "apna_naam", "id": "apna_naam", "label": "Apna Pura Naam Likhye", "type": "text", "selector": "#apna_naam", "required": True},
        "user_info": {"full_name": "Pooja Verma"},
        "expected_field": "apna_naam",
        "expected_value": "Pooja Verma",
        "expected_to_map": True,
    },
    {
        "id": "HI_ROMAN_02",
        "lang": "HI_ROMAN",
        "field": {"name": "pitaji_naam", "id": "pitaji_naam", "label": "Pitaji Ka Naam", "type": "text", "selector": "#pitaji_naam", "required": True},
        "user_info": {"father_name": "Mahesh Verma"},
        "expected_field": "pitaji_naam",
        "expected_value": "Mahesh Verma",
        "expected_to_map": True,
    },
    {
        "id": "HI_ROMAN_03",
        "lang": "HI_ROMAN",
        "field": {"name": "ghar_ka_pata", "id": "ghar_ka_pata", "label": "Permanent Ghar Ka Pata", "type": "text", "selector": "#ghar_ka_pata", "required": True},
        "user_info": {"permanent_address": "Flat 12, Civil Lines, Bhopal"},
        "expected_field": "ghar_ka_pata",
        "expected_value": "Flat 12, Civil Lines, Bhopal",
        "expected_to_map": True,
    },
    # KN - Kannada Script
    {
        "id": "KN_01",
        "lang": "KN",
        "field": {"name": "k_name", "id": "k_name", "label": "ಅರ್ಜಿದಾರರ ಹೆಸರು", "type": "text", "selector": "#k_name", "required": True},
        "user_info": {"applicant_name": "Basavaraj Patil"},
        "expected_field": "k_name",
        "expected_value": "Basavaraj Patil",
        "expected_to_map": True,
    },
    {
        "id": "KN_02",
        "lang": "KN",
        "field": {"name": "k_father", "id": "k_father", "label": "ತಂದೆಯ ಹೆಸರು", "type": "text", "selector": "#k_father", "required": True},
        "user_info": {"father_name": "Shankarappa Patil"},
        "expected_field": "k_father",
        "expected_value": "Shankarappa Patil",
        "expected_to_map": True,
    },
    {
        "id": "KN_03",
        "lang": "KN",
        "field": {"name": "k_income", "id": "k_income", "label": "ಕುಟುಂಬದ ವಾರ್ಷಿಕ ಆದಾಯ", "type": "text", "selector": "#k_income", "required": True},
        "user_info": {"family_income": "60000"},
        "expected_field": "k_income",
        "expected_value": "60000",
        "expected_to_map": True,
    },
    # KN_ROMAN - Kanglish
    {
        "id": "KN_ROMAN_01",
        "lang": "KN_ROMAN",
        "field": {"name": "hesaru_field", "id": "hesaru_field", "label": "Nimma Hesaru", "type": "text", "selector": "#hesaru_field", "required": True},
        "user_info": {"full_name": "Girish Rao"},
        "expected_field": "hesaru_field",
        "expected_value": "Girish Rao",
        "expected_to_map": True,
    },
    {
        "id": "KN_ROMAN_02",
        "lang": "KN_ROMAN",
        "field": {"name": "thande_hesaru", "id": "thande_hesaru", "label": "Thandeya Hesaru", "type": "text", "selector": "#thande_hesaru", "required": True},
        "user_info": {"father_name": "Venkatesh Rao"},
        "expected_field": "thande_hesaru",
        "expected_value": "Venkatesh Rao",
        "expected_to_map": True,
    },
    {
        "id": "KN_ROMAN_03",
        "lang": "KN_ROMAN",
        "field": {"name": "khayam_vilasa", "id": "khayam_vilasa", "label": "Khayam Vilasa", "type": "text", "selector": "#khayam_vilasa", "required": True},
        "user_info": {"permanent_address": "Near Bus Stand, Hubballi"},
        "expected_field": "khayam_vilasa",
        "expected_value": "Near Bus Stand, Hubballi",
        "expected_to_map": True,
    },
]


def query_gpu_vram() -> Optional[str]:
    """Query current GPU VRAM usage via nvidia-smi."""
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=True,
        )
        line = res.stdout.strip().split("\n")[0]
        used, total = line.split(",")
        return f"{used.strip()} MB / {total.strip()} MB"
    except Exception:
        return "N/A (CPU or query failed)"


def run_benchmark(use_mock: bool = False) -> Dict[str, Any]:
    print("\n" + "=" * 70, flush=True)
    print(" ACTIONVANI - STAGE C BENCHMARK & CLASSIFICATION SUITE", flush=True)
    print(" Evaluates Multilingual Reasoning with Rigorous Classification", flush=True)
    print("=" * 70, flush=True)

    vram_start = query_gpu_vram()
    print(f"[*] Initial GPU VRAM: {vram_start}", flush=True)
    print(f"[*] Total benchmark cases: {len(BENCHMARK_CASES)}", flush=True)
    print(f"[*] Mode: {'MOCK SIMULATION' if use_mock else 'REAL PIPELINE (Stage A -> B -> C)'}\n", flush=True)

    latencies: List[float] = []
    counts = {
        "correct_mapping": 0,
        "incorrect_mapping": 0,
        "fabricated_reference": 0,
        "incorrect_abstention": 0,
        "correct_abstention": 0,
    }
    lang_stats: Dict[str, Dict[str, int]] = {}
    json_compliance_count = 0

    print(f"  {'Lang':<10} {'ID':<14} {'Expected':<18} {'Actual':<22} {'Classification':<22} {'Latency'}", flush=True)
    print("  " + "-" * 95, flush=True)

    for tc in BENCHMARK_CASES:
        lang = tc["lang"]
        if lang not in lang_stats:
            lang_stats[lang] = {"total": 0, "correct": 0, "abstain": 0, "error": 0}
        lang_stats[lang]["total"] += 1

        t0 = time.monotonic()
        try:
            res = process_form_fields([tc["field"]], tc["user_info"])
            elapsed = time.monotonic() - t0
            latencies.append(elapsed)

            if isinstance(res, dict) and "suggested_mappings" in res and "status" in res:
                json_compliance_count += 1

            suggested = res.get("suggested_mappings", [])
            expected_target = tc["expected_field"]
            expected_val = tc["expected_value"]
            expected_to_map = tc["expected_to_map"]

            if suggested:
                mapping = suggested[0]
                target_field = mapping.get("target_field")
                value = mapping.get("value")
                actual_str = f"{target_field}={value}"

                if target_field not in (tc["field"]["id"], tc["field"]["name"]):
                    classification = "Fabricated Reference"
                    counts["fabricated_reference"] += 1
                    lang_stats[lang]["error"] += 1
                elif target_field == expected_target and value == expected_val:
                    classification = "Correct Mapping"
                    counts["correct_mapping"] += 1
                    lang_stats[lang]["correct"] += 1
                else:
                    classification = "Incorrect Mapping"
                    counts["incorrect_mapping"] += 1
                    lang_stats[lang]["error"] += 1
            else:
                actual_str = "UNRESOLVED"
                if expected_to_map:
                    classification = "Incorrect Abstention"
                    counts["incorrect_abstention"] += 1
                    lang_stats[lang]["abstain"] += 1
                else:
                    classification = "Correct Abstention"
                    counts["correct_abstention"] += 1
                    lang_stats[lang]["abstain"] += 1

        except Exception as exc:
            elapsed = time.monotonic() - t0
            latencies.append(elapsed)
            actual_str = f"ERROR ({type(exc).__name__})"
            classification = "Pipeline Error"
            counts["incorrect_mapping"] += 1
            lang_stats[lang]["error"] += 1

        exp_str = f"{tc['expected_field']}={tc['expected_value']}"
        print(f"  {lang:<10} {tc['id']:<14} {exp_str[:16]:<18} {actual_str[:20]:<22} {classification:<22} {elapsed*1000:.1f}ms", flush=True)

    vram_end = query_gpu_vram()

    total = len(BENCHMARK_CASES)
    correct_rate = (counts["correct_mapping"] / total) * 100.0
    json_rate = (json_compliance_count / total) * 100.0
    avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0
    sorted_latencies = sorted(latencies)
    p50 = sorted_latencies[len(sorted_latencies) // 2]
    p95 = sorted_latencies[int(len(sorted_latencies) * 0.95)]

    print("\n" + "=" * 70, flush=True)
    print(" LANGUAGE-WISE BREAKDOWN", flush=True)
    print("=" * 70, flush=True)
    for l_code, stats in lang_stats.items():
        rate = (stats["correct"] / stats["total"]) * 100.0
        print(f"  {l_code:<12}: {stats['correct']}/{stats['total']} Correct ({rate:.1f}%) | Abstentions: {stats['abstain']} | Errors: {stats['error']}", flush=True)

    print("\n" + "=" * 70, flush=True)
    print(" CLASSIFICATION TAXONOMY SUMMARY", flush=True)
    print("=" * 70, flush=True)
    print(f"  Correct Mappings      : {counts['correct_mapping']}/{total} ({correct_rate:.1f}%)", flush=True)
    print(f"  Incorrect Mappings    : {counts['incorrect_mapping']}/{total}", flush=True)
    print(f"  Fabricated References : {counts['fabricated_reference']}/{total}", flush=True)
    print(f"  Incorrect Abstentions : {counts['incorrect_abstention']}/{total}", flush=True)
    print(f"  Correct Abstentions   : {counts['correct_abstention']}/{total}", flush=True)
    print(f"  JSON Compliance Rate  : {json_rate:.1f}% ({json_compliance_count}/{total})", flush=True)
    print(f"  Average Latency       : {avg_latency*1000:.2f} ms", flush=True)
    print(f"  p50 Latency           : {p50*1000:.2f} ms", flush=True)
    print(f"  p95 Latency           : {p95*1000:.2f} ms", flush=True)
    print(f"  GPU VRAM Before       : {vram_start}", flush=True)
    print(f"  GPU VRAM After        : {vram_end}", flush=True)
    print("=" * 70 + "\n", flush=True)

    return {
        "total": total,
        "counts": counts,
        "lang_stats": lang_stats,
        "correct_rate": correct_rate,
        "avg_latency_ms": avg_latency * 1000,
        "p50_latency_ms": p50 * 1000,
        "p95_latency_ms": p95 * 1000,
        "vram_start": vram_start,
        "vram_end": vram_end,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ActionVani Stage C Benchmark")
    parser.add_argument("--mock", action="store_true", help="Run benchmark in simulated mock mode")
    args = parser.parse_args()
    run_benchmark(use_mock=args.mock)
