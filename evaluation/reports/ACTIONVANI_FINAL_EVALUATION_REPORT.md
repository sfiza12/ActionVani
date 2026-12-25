# ActionVani — Final Evaluation Report (Phase 7)

## 1. Methodology & Reproducibility
- **Dataset:** `evaluation/datasets/multilingual_eval_dataset.json` (132 reviewed utterances: 40 EN, 40 HI, 40 KN, 12 Mixed Hinglish/Kanglish).
- **Dataset SHA-256:** `6aa60b8b6fb006db3e88f4bf1383674bcbf14d838117b43b876e35c5c0a0af80`
- **Reproducible Scripts:**
  - `evaluation/scripts/run_phase7_eval.py` -> outputs `evaluation/results/phase7_metrics.json`
  - `evaluation/scripts/run_sections_ai_benchmark.py` -> outputs `evaluation/results/sections_ai_benchmark.json`
- **Note:** Real human-recorded Hindi/Kannada speech audio WER remains pending native-speaker recordings; synthetic silence verified model loading/routing (`openai/whisper-small` EN/HI, `vasista22/whisper-kannada-medium` KN, `is_mock=False`) and is not reported as speech-recognition accuracy.

---

## 2. MuRIL Intent Classification (Raw vs. Hybrid)

| Configuration | Accuracy | Macro Precision | Macro Recall | Macro F1 | Weighted F1 | p50 Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Raw MuRIL (`google/muril-base-cased` + head)** | 90.91% | 0.6237 | 0.6071 | 0.6110 | 0.9162 | 48.51 ms |
| **Hybrid (`ai_bridge.classify_user_intent`)** | 100.0% | 1.0000 | 1.0000 | 1.0000 | 1.0000 | — |

### Per-Language Breakdown
- **English (`n=16`):** Raw MuRIL `93.75%` | Hybrid `100.0%`
- **Hindi (`n=16`):** Raw MuRIL `93.75%` | Hybrid `100.0%`
- **Kannada (`n=16`):** Raw MuRIL `93.75%` | Hybrid `100.0%`
- **Mixed (`n=7`):** Raw MuRIL `71.43%` | Hybrid `100.0%`

---

## 3. Semantic Input Processing & Conversational Reasoning
- **SemanticInputProcessor (`n=62` EN/HI/KN/Mixed):** `100.0%` canonical value accuracy (`0.04 ms` p50 latency).
- **Invalid Input Rejection (`n=4` malformed dates, PIN, mobile, text-as-number):** `100.0%` rejected cleanly.
- **Deterministic Reasoner + Multilingual Security Bypasses (`n=15`):** `100.0%` action accuracy.
- **Live Llama 3 8B (`llama3:latest` via Ollama) Comparison (`ACTIONVANI_CONVERSATIONAL_LLM=1`):**
  - English complex field correction: `action=correct_answer` (`Sunita Devi`), `18,606 ms` cold latency.
  - Hindi complex correction: `action=no_action` (`6,627 ms` warm latency).
  - Kannada complex correction: `action=no_action` (`3,041 ms` warm latency).
  - **Finding:** Deterministic multilingual fast paths are essential for reliable Hindi/Kannada form execution; Llama 3 contributes structured handling primarily on English complex corrections.

---

## 4. Document Intelligence (10 Synthetic PDFs, Live Pipeline)

| Synthetic Document | Detected Type | Extracted Fields | Latency (ms) |
| :--- | :--- | :---: | :---: |
| `sample Aadhar card.pdf` | `aadhaar` | 4 | 21,616.56 |
| `sample bank passbook.pdf` | `bank_passbook` | 2 | 9,280.58 |
| `sample bonafide certificate.pdf` | `bonafide_certificate` | 9 | 5,843.71 |
| `sample class 10 marks card.pdf` | `marks_card` | 10 | 13,759.60 |
| `sample class 12 marks card.pdf` | `marks_card` | 9 | 17,670.23 |
| `sample college ID card.pdf` | `college_id` | 5 | 2,599.54 |
| `sample disability certificate.pdf` | `disability_certificate` | 9 | 5,455.08 |
| `sample income and caste certificate.pdf` | `caste_certificate` | 5 | 20,650.84 |
| `sample signature.pdf` | `signature` | 0 | 215.38 |
| `sample student photograph.pdf` | `photograph` | 0 | 189.65 |

---

## 5. Live Headed Playwright Automation Metrics (NSSAP)

| Section | Initial Auto-Filled | Initial Missing | Final Populated | Live Result |
| :--- | :---: | :---: | :---: | :--- |
| **Section A: Personal Information** | 9 | 1 (`motherName`) | 9 + interactive (`category`, `casteCommunity`) | Advanced to Section B |
| **Section B: Address & Contact** | 9 (decomposed) | 5 (`commTaluk`, PIN, `perm*`) | 9 + grouped (`commTaluk`, `commPinCode`, `sameAsCommunication`) | Advanced to Section C |
| **Section C: Family & Income** | 5 | 1 (`incomeCertificateNumber`) | 11 | Advanced to Section D |
| **Section D: 10th Standard Academics** | 5 | 2 | 6 | Advanced to Section E |
| **Section E: 12th Standard Academics** | 6 | 1 | 6+ | Advanced to Section F |
| **Section F: Current Education** | 4 | 1 | 8 | Reached `previousExamMarks` prompt |

- **Live Multilingual Workflow Verification:** `en` (Section A) -> `session.language` (`hi`, preserved `q_1_category`, answered `"सामान्य"`) -> Section B (`kn` / `hi` Devanagari PIN `"५६००४०"` + `"स्थायी पता भी यही है"`) -> Advanced to **Section C**.
- **GPU & VRAM Snapshot (RTX 4050 Laptop GPU):** `27%` utilization, `1,664 MiB / 6,141 MiB` VRAM used.
- **Manual Baseline Comparison:** Direct end-to-end timed manual-vs-assisted human participant trials remain part of physical user acceptance testing and are not fabricated here.

---

## 6. Final Regression & Build Summary
- **Backend (`pytest backend/tests -q --tb=short`):** **329 passed, 3 skipped, 0 failed** (`279.22s`).
- **Flutter (`flutter test --no-pub`):** **133 passed, 0 failed**.
- **Flutter Analyzer (`flutter analyze --no-pub`):** **0 errors, 0 warnings** (49 info notices).
- **NSSAP (`npx tsc --noEmit && npm run build`):** Passed.
- **Multi-ABI APK:** `mobile_app/build/app/outputs/flutter-apk/app-debug.apk` (`202,946,443` bytes, ABIs: `arm64-v8a`, `armeabi-v7a`, `x86_64`, SHA-256: `AFD4966E51D82E3046431C49E858597F5CFA1C5BA8C1E895B3CD77F6CDECEB7B`).

