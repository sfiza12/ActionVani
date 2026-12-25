# ActionVani — End-to-End Demonstration Guide (Stages 6B–6F)

## 1. Architecture Overview

- **Android App (`mobile_app/`)**: Flutter UI + `SessionService` (single WebSocket client) + `WorkflowController` + `CredentialVault` / `BiometricService` + `TtsService` / `VoiceInputService` / `DocumentOcrService` / `ReceiptService`.
- **Backend (`backend/`)**: FastAPI (`GET /`, `GET /health`, `WS /ws/session`, `POST /api/intent/classify`, `POST /api/speech/transcribe`, `POST /api/ocr/extract`, `GET /api/receipts/{submission_id}`).
- **Browser Automation (`backend/browser/`)**: Headless Playwright Chromium running exclusively on the backend host (`test_form.html` and `demo_scholarship_form.html`). The browser is never shown to the Android user.
- **AI Modules (`backend/ai/`)**: Intent classification, Contract V1 form reasoning (`process_contract_v1`), speech transcription, and document OCR (with honest `is_mock: true` fallback when ML weights/packages are absent).

## 2. Backend Start Command

From `backend/`:

```powershell
.\.venv-test\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Verify health:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

## 3. Flutter Run & Build Commands

From `mobile_app/`:

- **Android Emulator** (uses default `ws://10.0.2.2:8000/ws/session`):
  ```powershell
  flutter run
  ```
- **Physical Android Device** (replace `<LAN_IP>` with your PC's local IP):
  ```powershell
  flutter run --dart-define=ACTIONVANI_BACKEND_URL=ws://<LAN_IP>:8000/ws/session
  ```
- **Debug APK Build**:
  ```powershell
  flutter build apk --debug --no-pub
  ```

## 4. Environment Variables

- **Flutter**: `ACTIONVANI_BACKEND_URL` (compile-time `--dart-define`, defaults to `ws://10.0.2.2:8000/ws/session`). HTTP endpoints automatically derive `http://<host>:<port>` from this URL.
- **Backend (optional AI mock toggle)**: `ACTIONVANI_USE_MOCK_AI=true` (automatically falls back to Member 4's deterministic mock modules when `torch`/`transformers`/`easyocr` are not installed in `.venv-test`).

## 5. Local Test Forms & Sample Test Data

- **Primary WebSocket Demo Fixture**: `backend/test_form.html` (`name`, `dob`, `gender`, `agreement` checkbox).
- **Extended Scholarship Demo Fixture**: `backend/demo_scholarship_form.html` (`name`, `dob`, `address`, `gender`, `study_mode` radio, `agreement` checkbox).
- **Sample Citizen Input**:
  - Natural language: `I want to apply for a scholarship`
  - Structured details: `name: Asha Rao, dob: 2002-04-23, gender: female`

## 6. Supported Languages

- **UI & TTS Locale Routing**: English (`en-IN`), Hindi (`hi-IN`), Kannada (`kn-IN`) via Android `TextToSpeech` (requires device TTS voice data installed).
- **Speech/Intent Fallback**: Keyword intent & deterministic mock transcription support English, Hindi, and Kannada samples when full Whisper/MuRIL weights are not loaded.

## 7. Demonstration Sequence

1. Launch the ActionVani Android app and unlock locally (demo login or Biometric unlock).
2. Type or speak `"I want to apply for a scholarship"` -> `intent.classify` identifies `scholarship_application`.
3. Provide details (`name: Asha Rao, dob: 2002-04-23, gender: female`) or upload a document via **Upload Document (OCR)** and review extracted fields.
4. Watch the **Live Workflow Activity** feed update from real backend events (`user.text.submit` -> `form.navigate` -> `form.extract` -> `form.fill`).
5. Open **Review Application**, edit any field if needed, and explicitly confirm (`user.confirm`).
6. View the status on **Application Status** and download the local demonstration acknowledgement on **My Receipts** (`/api/receipts/{submission_id}`).

## 8. Known Limitations

- **Credentials & Auth**: Local `CredentialVault` secrets remain on Android and are never injected into remote Playwright; passwords, OTPs, PINs, tokens, Aadhaar, PAN, IFSC, passport, and bank details are blocked from `user.text.submit`, AI prompts, and TTS.
- **ML Models in `.venv-test`**: Heavy ML packages (`torch`, `transformers`, `easyocr`, `pymupdf`) are not installed in `.venv-test`, so intent/speech/OCR run in honest `is_mock: true` fallback mode unless executed in an ML-equipped environment.
- **Manual Form Controls**: Checkboxes marked `manual_handling` (e.g. `agreement` in `test_form.html`) keep `ready_for_review: false` until manual confirmation support is added.
- **Physical Device Verification**: Verified via automated backend `pytest`, Flutter `flutter test` / `flutter analyze`, and Android debug APK build; physical-device audio/TTS/biometric testing still requires a connected Android device.
