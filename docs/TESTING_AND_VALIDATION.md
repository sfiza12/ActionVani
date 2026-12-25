# ActionVani — Testing & Validation Report

*All results below were executed directly against the `v1.0-functional-baseline` codebase.*

---

## 1. Test Commands

### Full Backend Regression Suite
```powershell
cd "C:\Users\Priyanka Mandloi\OneDrive\Documents\ActionVani\ActionVani"
.\.venv\Scripts\python.exe -m pytest backend/tests -q
```

### Targeted Live Playwright E2E & Integration Suites
```powershell
cd "C:\Users\Priyanka Mandloi\OneDrive\Documents\ActionVani\ActionVani"
.\.venv\Scripts\python.exe -m pytest backend/tests/test_section_c_reliability.py backend/tests/test_section_h_banking.py backend/tests/test_final_workflow_mobile_e2e.py -v -s
```

### Full Flutter Test Suite & Static Analysis
```powershell
cd "C:\Users\Priyanka Mandloi\OneDrive\Documents\ActionVani\ActionVani\mobile_app"
flutter test
flutter analyze --no-fatal-infos
```

---

## 2. Current Observed Test Results

| Suite | Command | Result | Duration | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Backend Full Regression** | `.\.venv\Scripts\python.exe -m pytest backend/tests -q` | **366 passed, 3 skipped, 0 failed** | `265.17s` (`0:04:25`) | 3 skipped when optional external/conditional preconditions apply |
| **Flutter Full Test Suite** | `flutter test` | **138 passed, 0 failed** | `~40s` | Covers `WorkflowController`, `SensitiveInput`, `CaptchaDialog`, `ApplicationReviewScreen`, auth, receipts, and sync faults |
| **Section H Banking + 3x Live E2E** | `pytest backend/tests/test_section_h_banking.py -v` | **4 passed, 0 failed** | `18.19s` | Includes 3 consecutive live Section H -> Section I Playwright runs |
| **Final Workflow + 3x Live E2E** | `pytest backend/tests/test_final_workflow_mobile_e2e.py -v -s` | **3 passed, 0 failed** | `41.63s` | Includes 3 consecutive live Section H -> I -> Preview -> CAPTCHA -> Declaration -> Submit -> Acknowledgement PDF runs |

---

## 3. Baseline Performance Measurements (Live E2E)

Recorded during `test_live_three_consecutive_final_workflow_e2e_runs` (`Section H -> Section I -> Preview -> Mobile CAPTCHA -> Declaration -> Final Submission -> Acknowledgement PDF` against `http://localhost:3000`):
- **Run 1**: `12.56s`
- **Run 2**: `12.61s`
- **Run 3**: `12.08s`

*(Latency optimization across OCR, Ollama inference, and browser transitions is scheduled for `enhancement/v2`.)*

---

## 4. Physical-Device Verification Status & Limitations

- **Verified on Samsung Galaxy A13 (`RZ8T40FTQLK`) over USB ADB (`ws://127.0.0.1:8000/ws/session`)**:
  - Release APK connectivity over ADB reverse (`tcp:8000`).
  - End-to-end progression through earlier sections and banking.
  - Live portal CAPTCHA display and verification directly on the phone.
- **Known Limitation / Remaining Unverified Edge Cases**:
  - Physical Android Section I document upload edge cases remain under investigation and are scheduled in `enhancement/v2`.
  - Backend Playwright E2E tests use synthetic applicant documents and simulate human CAPTCHA reading from the live `.captcha-display` element.
