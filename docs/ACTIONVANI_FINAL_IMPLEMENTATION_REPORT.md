# ActionVani — Final Technical & Implementation Report

**Repository:** `ActionVani` (`integration/actionvani-demo`)  
**Companion Portal:** `national-student-scholarship-assistance-portal-(nssap)` (`main`)

---

## 1. Project Overview & Objectives
ActionVani is a multilingual, voice-first AI execution agent for Android that helps citizens complete digital scholarship applications through natural conversation (English, Hindi, Kannada), verified document intelligence, and headed Playwright browser automation against NSSAP.

---

## 2. System Architecture & Technology Stack

```
+-----------------------+      HTTPS + WSS (/ws/session)      +-------------------------+
| Flutter Android App   | <---------------------------------> | FastAPI + WebSocket     |
| - Auth / Biometrics   |      {event, session_id,            | - WorkflowRouter        |
| - LanguagePrefs (i18n)|       request_id, data}             | - SessionStore          |
| - Document Vault      |                                     | - DialogueStateManager  |
| - Home / Voice / TTS  |                                     +------------+------------+
| - Tracking / Receipts |                                                  |
+-----------------------+                                                  v
                                                              +-------------------------+
+-----------------------+                                     | Hybrid AI Pipeline      |
| SQLite (ProfileStore) | <---------------------------------> | - Whisper Small (EN/HI) |
| - users, auth_tokens  |                                     | - Whisper Kannada Med   |
| - documents, fields   |                                     | - MuRIL Intent Classifier|
| - portal_accounts     |                                     | - EasyOCR + PyMuPDF     |
| - applications        |                                     | - Llama 3 8B (Ollama)   |
+-----------------------+                                     | - SemanticInputProcessor|
                                                              | - SemanticDecomposer    |
                                                              +------------+------------+
                                                                           |
                                                                           v
                                                              +-------------------------+
                                                              | Playwright (Headed)     |
                                                              | Per-user BrowserContext |
                                                              | -> NSSAP (localhost:3000|
                                                              |    Vite + Portal Plugin)|
                                                              +-------------------------+
```

---

## 3. Production Screen-Functionality Matrix

| Screen / Module | File | Real Backend Integration | Status |
| :--- | :--- | :--- | :--- |
| Login & Signup | `lib/ui/screens/auth_screen.dart` | `/api/auth/login`, `/api/auth/register`, `/api/auth/me`, `BiometricService` | Implemented & Tested |
| Main Navigation | `lib/ui/screens/main_navigation_screen.dart` | `IndexedStack` (Chat, Documents, Activity, Profile), `SessionService` | Implemented & Tested |
| Home & Conversation | `lib/ui/screens/home_screen.dart` | WebSocket workflow (`WorkflowController`), `/api/speech/transcribe`, `/api/documents/upload`, Android TTS | Implemented & Tested |
| Document Vault & Batch Upload | `lib/ui/screens/document_profile_screen.dart` | `/api/documents/upload`, `/verify`, `/reprocess`, `/category`, `/file`, `DELETE`, structured profile | Implemented & Tested |
| Personal Information | `lib/ui/screens/personal_info_screen.dart` | `GET /api/profile`, `PUT /api/profile` (`user_confirmed` provenance) | Implemented & Tested |
| Application Tracking | `lib/ui/screens/application_status_screen.dart` | `GET /api/applications` + live `WorkflowController` state | Implemented & Tested |
| Receipts & PDF Download | `lib/ui/screens/receipts_screen.dart` | `GET /api/portal-receipts`, `GET /api/portal-receipts/{id}/download` | Implemented & Tested |
| Profile, Portal & Language | `lib/ui/screens/profile_screen.dart` | `/api/portal/account`, `BiometricService`, `LanguagePreferencesService`, `BackendConnectionCard` | Implemented & Tested |
| Theme & Shared UI | `lib/ui/theme/app_theme.dart`, `lib/ui/widgets/shared_components.dart` | Material 3 blue-grey tokens, `AppHumanLabel`, `AppStatusBadge`, `AppStatePanel` | Implemented & Tested |
| Localization Strings | `lib/l10n/app_strings.dart`, `lib/services/language_service.dart` | Persistent `en` / `hi` / `kn` preference + `session.language` WebSocket sync | Implemented & Tested |

### Remaining Unavailable / Guarded Features
- **Password Reset & OTP:** Intentionally absent (not mocked).
- **In-App CAPTCHA Image Stream:** `CaptchaDialog` prompts manual verification in the headed browser without streaming portal CAPTCHA pixels.
- **NSSAP Production Hosting Note:** NSSAP's server-side authentication and draft persistence (`/api/nssap/*`) run inside `server/nssapPortalPlugin.ts` (`configureServer` / `configurePreviewServer`); static `vite build` files alone without Vite preview or an equivalent Node backend will not serve `/api/nssap/*`.

---

## 4. Security & Privacy Controls
- **Authentication & Ownership:** Bearer token hashing (`auth_tokens`), token revocation on logout, strict `user_id` ownership checks on documents, categories, profiles, portal accounts, applications, and receipts.
- **Isolated Browser Contexts:** Each authenticated applicant runs in an isolated Playwright `BrowserContext` (`_session_users[sid]`). Universal `rahul.demo` fallback is disabled.
- **Restricted Data & LLM Bypass:** `sensitive_data.py` blocks Aadhaar/PAN/passwords/OTPs/account numbers/IFSC codes from conversational LLM reasoning and masks banking details in previews.
- **Explicit Consent & Human Checkpoints:** Manual CAPTCHA is never automated; final submission requires explicit preview review, declaration acceptance, single-use authorization token, and `ACTIONVANI_DEMO_SUBMISSION_ENABLED=1` (defaults to `0`).

---

## 5. Reliable Startup & Shutdown (`scripts/start_dev.ps1`)
1. **Start all services:** Run `.\scripts\start_dev.ps1` from `ActionVani\`:
   - Starts NSSAP Vite server on `http://localhost:3000`.
   - Starts Ollama on `http://127.0.0.1:11434`.
   - Starts FastAPI backend on `http://127.0.0.1:8000` with `ACTIONVANI_CONVERSATIONAL_LLM=1`, `ACTIONVANI_USE_MOCK_AI=0`, `ACTIONVANI_USE_MOCK_SPEECH=0`, `ACTIONVANI_PLAYWRIGHT_HEADLESS=0`, `ACTIONVANI_DEMO_PORTAL_ENABLED=1`, `ACTIONVANI_DEMO_SUBMISSION_ENABLED=0`.
   - Configures `adb reverse tcp:8000 tcp:8000` and launches the app when a device is attached.
2. **Stop safely:** Stop `uvicorn`, Vite (`node`), and `ollama` processes cleanly (do not kill mid-SQLite write).
