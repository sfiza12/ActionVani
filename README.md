# ActionVani

**ActionVani** is a document-aware, conversational AI execution agent that helps citizens complete multi-section government-service applications through natural voice and text interaction on **Android** and **Web**, using a FastAPI + Playwright backend to inspect and fill live web forms.

## Live Links & Release

| Resource | URL |
| :--- | :--- |
| **ActionVani Live Web App (Primary Demo)** | https://web-sigma-five-gmxwi9dxx2.vercel.app |
| **NSSAP Demonstration Portal** | https://nssap-portal.vercel.app |
| **Android APK Direct Download (`v1.0.0`)** | https://github.com/sfiza12/ActionVani/releases/download/v1.0.0/ActionVani-v1.0.0.apk |
| **GitHub Release Page** | https://github.com/sfiza12/ActionVani/releases/tag/v1.0.0 |
| **Backend Health Check** | https://mountains-showcase-drinks-cingular.trycloudflare.com/health |

> **Demonstration Scope & Hosting Notice:** ActionVani targets the **National Student Scholarship Assistance Portal (NSSAP)** demonstration application (`https://nssap-portal.vercel.app`); no real government applications are filed. Because the full AI + Playwright stack peaks at **1,498.2 MB RAM** (exceeding 512 MB free cloud tiers), the FastAPI backend is exposed via a zero-cost **Cloudflare Tunnel** (`trycloudflare.com`), which requires the host laptop to remain online during live evaluation.

---

## Problem Statement

Citizens applying for government scholarships and welfare schemes face multi-page web portals with inconsistent field labels, strict format rules, repetitive data entry across documents, complex document upload constraints, and accessibility barriers on mobile devices. Existing chatbots only answer static questions or extract OCR text without executing end-to-end form completion.

## Proposed Solution

ActionVani separates **user interaction** (an accessible Flutter Android app with voice/text input, document vault, expanded review, and mobile CAPTCHA) from **autonomous browser execution** (a FastAPI backend combining PyMuPDF/EasyOCR, a centralized `SemanticEngine` + `FieldValidator`, Llama 3 8B via Ollama, and Playwright):

1. **Authenticated Document Vault**: Citizens upload documents once; ActionVani classifies, extracts, and stores user-verified facts with provenance.
2. **Semantic Form Discovery & Filling**: Playwright inspects live DOM inputs, `SemanticEngine` + `CandidateResolver` + `FieldValidator` resolve and normalize values, and `FormFiller` verifies React DOM readback.
3. **Human-in-the-Loop Security Gates**: Restricted banking uses a dedicated secure dialog; CAPTCHA is captured live from the portal and solved manually on the phone; Applicant Declaration and final submission require explicit user confirmation.
4. **Acknowledgement & Receipt Tracking**: Post-submission reference numbers, portal status, and genuine acknowledgement PDFs are persisted per user.

---

## Key Features

- **Voice & Text Interaction**: English primary workflow with preserved multilingual scaffolding (Hindi, Kannada) via Whisper speech recognition, MuRIL intent classification, and Flutter TTS.
- **Document Intelligence**: Native PDF extraction (PyMuPDF) and scanned/image OCR (EasyOCR) with layout-aware preprocessing and user review.
- **Generalized Semantic Engine**: Hybrid deterministic + Llama 3 8B (Ollama) section-level resolution with centralized validation (`field_validator.py`), guardian relationship inference, and dynamic dropdown matching.
- **Mobile-Only Final Workflow**: Section I document checklist with per-slot upload/retry, expanded section-wise Application Review with **Read Summary Aloud**, live portal CAPTCHA PNG delivery + refresh on mobile, explicit declaration & submission consent, and receipt download.
- **Strict Identity & Security Isolation**: Separate ActionVani user accounts and NSSAP portal accounts; raw bank account numbers and secrets never enter LLM prompts, persistent drafts, or logs.

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Mobile App** | Flutter (Dart), Drift/SQLite local cache, WebSocket (`SessionService`), MethodChannel document/audio services, `flutter_tts` |
| **Backend API & Orchestration** | Python 3.11, FastAPI, Uvicorn, WebSockets, SQLite (`profile_store.py`, `receipt_store.py`), `WorkflowRouter`, `WorkflowOrchestrator` |
| **AI & Document Pipeline** | PyMuPDF (`fitz`), EasyOCR, Whisper (`backend/ai/speech/`), MuRIL (`backend/ai/intent/`), Llama 3 8B via Ollama (`backend/ai/reasoning/`) |
| **Browser Automation** | Playwright (Chromium, isolated per-session browser contexts), `dom_extractor.py`, `form_filler.py`, `nssap_portal.py` |
| **Demo Portal** | React + TypeScript + Vite ([`nssap-portal/`](nssap-portal/)) deployed on Vercel |

---

## System Architecture

```mermaid
flowchart LR
    User["Citizen (Android Phone)"] <-->|"WebSocket /ws/session & HTTP /api/*"| API["FastAPI Backend (main.py / api_routes.py)"]
    API <--> Router["WorkflowRouter & SessionStore"]
    Router <--> Store[("SQLite: profile_store & receipt_store")]
    Router <--> Orch["WorkflowOrchestrator (Single-Thread Playwright Executor)"]
    Orch <--> Semantic["SemanticEngine, CandidateResolver & FieldValidator"]
    Semantic <--> Ollama["Ollama (Llama 3 8B)"]
    API <--> AI["Whisper STT · MuRIL Intent · PyMuPDF + EasyOCR"]
    Orch <-->|"Playwright DOM & File Upload"| NSSAP["NSSAP Demo Portal (nssap-portal.vercel.app)"]
```

---

## Repository Structure

```text
ActionVani/
├── backend/
│   ├── ai/                  # Common schemas, Whisper speech, MuRIL intent, PyMuPDF/EasyOCR, Ollama reasoning
│   ├── app/                 # FastAPI app, WorkflowRouter, WorkflowOrchestrator, SemanticEngine, FieldValidator, stores
│   ├── browser/             # Playwright BrowserManager, DOMExtractor, FormFiller, NSSAP adapter, security policy
│   └── tests/               # Backend unit, integration, security, and live Playwright E2E tests
├── mobile_app/
│   ├── android/             # Android manifest & localhost network_security_config.xml
│   ├── lib/                 # Flutter UI screens, overlays (bank, CAPTCHA, password), services, WorkflowController
│   └── test/                # Flutter unit and widget integration tests
├── docs/                    # Architecture, implementation status, testing, research reference, deployment, roadmap
├── evaluation/              # Evaluation reports and benchmark artifacts
├── nssap-portal/            # React + TypeScript + Vite NSSAP demonstration portal
├── backend/Dockerfile       # Production container image (Playwright + PyTorch CPU + EasyOCR + Whisper)
├── render.yaml              # Render Blueprint (requires >= 2 GB RAM plan for full AI + Chromium stack)
├── .env.example             # Environment variable template
└── README.md
```

---

## Quick Start (Local Development)

### 1. Start the NSSAP Demonstration Portal
From the separate NSSAP repository (`national-student-scholarship-assistance-portal-(nssap)`):
```powershell
npm install
npm run dev
```
Runs at `http://localhost:3000`.

### 2. Start the ActionVani Backend (Visible Demonstration Mode)
From `ActionVani\backend`:
```powershell
$env:PYTHONPATH = (Resolve-Path ..).Path
$env:ACTIONVANI_HEADED = "1"
$env:ACTIONVANI_HEADLESS = "0"
$env:ACTIONVANI_PLAYWRIGHT_HEADLESS = "0"
$env:ACTIONVANI_DEMO_MODE = "1"
$env:ACTIONVANI_DEMO_PORTAL_ENABLED = "1"
$env:ACTIONVANI_DEMO_PORTAL_URL = "https://nssap-portal.vercel.app"
$env:ACTIONVANI_DEMO_PORTAL_ALLOWED_HOSTS = "nssap-portal.vercel.app"
$env:ACTIONVANI_PUBLIC_BACKEND_ORIGIN = "https://mountains-showcase-drinks-cingular.trycloudflare.com"
$env:ACTIONVANI_CORS_ORIGINS = "https://web-sigma-five-gmxwi9dxx2.vercel.app,https://nssap-portal.vercel.app,http://localhost:3000"
$env:ACTIONVANI_DEMO_SUBMISSION_ENABLED = "1"
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Verify health: `GET http://127.0.0.1:8000/health` -> `{"status":"ok","message":"ActionVani backend is running."}`.

### 3. Build & Install the Android Release APK (ADB Reverse)
From `ActionVani\mobile_app`:
```powershell
flutter build apk --release --dart-define=ACTIONVANI_BACKEND_URL=ws://127.0.0.1:8000/ws/session --dart-define=ACTIONVANI_ALLOW_PLAINTEXT_DEV=true
adb install -r build\app\outputs\flutter-apk\app-release.apk
adb reverse tcp:8000 tcp:8000
```

See [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md) for full setup and troubleshooting.

---

## Demonstration Workflow

1. **ActionVani Account & Document Vault**: Register/log into ActionVani; upload and review synthetic documents (Aadhaar, marksheets, income/caste/bonafide certificates, passbook, photo, signature).
2. **Service Request**: Speak or type `"Apply for my scholarship."`.
3. **NSSAP Portal Authentication**: Log into or register an NSSAP account on the portal.
4. **Autonomous Sections A–G**: ActionVani extracts live DOM fields, resolves candidates semantically, fills and verifies values, and asks only for genuinely missing/conflicting inputs.
5. **Section H (Bank Details)**: Prefills verified non-credential passbook metadata into the secure phone dialog; user enters/selects a fictional account number; ActionVani fills, attaches passbook, verifies masked readback, and advances.
6. **Section I (Document Upload)**: Displays a slot-by-slot checklist, auto-attaches matching vault documents, and provides per-slot upload/retry on mobile.
7. **Preview, Mobile CAPTCHA & Submission**: Displays expanded section summaries with **Read Summary Aloud**, delivers the live portal CAPTCHA PNG to the phone, requires explicit declaration & submission consent, and saves the `AVSCH-...` reference and acknowledgement PDF.

---

## Known Limitations

- **Multi-Platform Deployment**: ActionVani runs on both Android (`ActionVani-v1.0.0.apk`) and Flutter Web (`https://web-sigma-five-gmxwi9dxx2.vercel.app`), sharing the same FastAPI + Playwright + AI backend.
- **Demonstration Target Only**: Configured for the NSSAP demonstration portal (`https://nssap-portal.vercel.app` or local `http://localhost:3000`); external portals are blocked by security policy.
- **Tunnel Availability**: The zero-cost Cloudflare Tunnel backend (`https://mountains-showcase-drinks-cingular.trycloudflare.com`) requires the host laptop to remain online; containerized deployment (`backend/Dockerfile` / `render.yaml`) requires >= 2 GB RAM (measured peak: **1,498.2 MB** for PyTorch + EasyOCR + Chromium).
- **Web vs. Android**: Browser microphone capture uses `MediaRecorder` (`audio/webm`) and PDF downloads use browser Blob downloads (`Downloads`).

## Contributors

- **Priyanka Mandloi** (`priyankamandloi2006@gmail.com`)
- **S Fiza** (`1dt24cs227@dsatm.edu.in`)

For detailed status, see [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) and [docs/FUTURE_ROADMAP.md](docs/FUTURE_ROADMAP.md).
