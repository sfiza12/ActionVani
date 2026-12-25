# ActionVani — Project Context & Knowledge Base

## 1. Objectives & Motivation

Government scholarship and welfare portals require applicants to navigate multi-section forms, interpret domain-specific labels, normalize dates and identifiers, upload size/format-restricted documents, and complete security verification. Citizens with limited digital literacy or mobile-only access frequently stall or abandon applications.

**ActionVani** solves this by acting as a **reusable, document-aware, conversational execution agent**:
- The **Flutter Android application** is the citizen's sole interaction surface.
- The **FastAPI + AI + Playwright backend** acts as invisible execution infrastructure that understands documents, maps facts to live web forms, executes verified actions, and pauses cleanly whenever human judgment, missing data, CAPTCHA, or explicit consent is required.

> **Important Context:** The **NSSAP** portal (`http://localhost:3000`) is a locally developed React/TypeScript demonstration target used because official government portals do not provide authorized integration access.

---

## 2. Complete System Architecture

1. **Mobile Presentation & Client Layer (`mobile_app/`)**:
   - `WorkflowController` (`lib/services/workflow_controller.dart`) manages WebSocket correlation, `workflow_seq` ordering, `draft_revision` tracking, pending questions, document checklists, preview blocks, CAPTCHA state, and submission outcomes.
   - `SessionService` (`lib/services/session_service.dart`) maintains the persistent WebSocket connection (`/ws/session`) with automatic reconnection and state reconciliation.
   - `SensitiveInput` (`lib/services/sensitive_input.dart`) redacts real secrets/identifiers in UI text while permitting legitimate banking questions and instructions.
2. **Backend Control & Persistence Layer (`backend/app/`)**:
   - `main.py` & `api_routes.py`: HTTP endpoints for health, auth, document upload/listing/verification, receipts, and WebSocket upgrade.
   - `WorkflowRouter` (`workflow_router.py`): Authoritative state machine coordinating `SessionStore`, `profile_store` (SQLite), `receipt_store` (SQLite), `DialogueStateManager`, and `WorkflowOrchestrator`.
   - `WorkflowOrchestrator` (`workflow_orchestrator.py`): Single-thread Playwright executor managing isolated browser contexts, DOM extraction, form filling, banking, document upload, preview extraction, CAPTCHA capture, guarded submission, and PDF receipt download.
3. **AI & Document Intelligence Layer (`backend/ai/` & `backend/app/`)**:
   - **OCR & PDF (`backend/ai/ocr/`)**: `pdf_processor.py` (PyMuPDF native text), `engine.py` (EasyOCR), `image_preprocessing.py`, and `document_extractor.py` (label-value extraction, table parsing, classification).
   - **Speech (`backend/ai/speech/`)**: Whisper transcription service (`service.py`, `model_manager.py`).
   - **Intent (`backend/ai/intent/`)**: MuRIL intent classification (`service.py`, `entity_extractor.py`).
   - **Reasoning (`backend/ai/reasoning/` & `backend/app/`)**: Ollama Llama 3 8B client (`llm_client.py`), `SemanticEngine` (`semantic_engine.py`), `CandidateResolver` (`candidate_resolver.py`), `FieldValidator` (`field_validator.py`), `SemanticInputProcessor` (`semantic_input.py`), and `ConversationalReasoner` (`conversational_reasoner.py`).

---

## 3. Core Pipelines

### A. Document-Processing Pipeline
1. User uploads a PDF/JPG/PNG via `POST /api/documents/upload`.
2. `document_extractor.py` selects PyMuPDF native text extraction (when reliable) or EasyOCR with adaptive preprocessing, preserving original files and source provenance.
3. Extracted fields and unfamiliar meaningful labels are stored in `profile_store` (SQLite) per authenticated `user_id` with `verified` flags and user correction history.
4. If OCR yields zero fields (e.g., `photograph` or `signature`), `api_routes.py` safely falls back without failing the upload.

### B. Semantic Reasoning & Field-Mapping Pipeline
1. `dom_extractor.py` inspects live inputs (ID, label, placeholder, section heading, type, required flag, dropdown options).
2. `candidate_resolver.py` & `semantic_engine.py` run layered retrieval: previously confirmed answers -> verified profile -> verified document facts -> semantic aliases -> lexical similarity -> bounded section-level Llama 3 reasoning (without exposing restricted secrets).
3. `field_validator.py` enforces deterministic semantic rules before values enter drafts or Playwright (e.g., rejecting numeric values in occupation/bank/branch fields, accepting `0` for mother's income, enforcing `earningMembers <= familyMembers`, validating IFSC/account numbers, and resolving guardian occupation from verified father/mother relationships).
4. `form_filler.py` populates React-controlled inputs and reads back actual DOM values to confirm persistence.

### C. End-to-End Workflow (Stages A–K)
- **A–B**: ActionVani account auth & document onboarding/verification.
- **C–D**: Natural service request (`"Apply for my scholarship."`) & separate NSSAP portal login/registration.
- **E–F**: Application draft initialization (Resume / Start from Scratch) & autonomous Section A–G completion via backend-owned section loop.
- **G (Section H)**: Restricted banking via `BankDetailsDialog` (prefilled with verified non-credential passbook metadata) -> Playwright fill, passbook attach, masked readback, auto-advance to Section I.
- **H (Section I)**: Live slot discovery -> vault auto-matching -> mobile checklist with per-slot upload/retry -> Playwright attachment verification.
- **I–K**: Live DOM Preview extraction -> expanded mobile review + TTS -> live portal CAPTCHA PNG sent to mobile -> manual CAPTCHA verification -> explicit Applicant Declaration -> explicit Final Submission confirmation -> `AVSCH-...` reference & acknowledgement PDF saved to `receipt_store`.

---

## 4. Key Architectural & Design Decisions

1. **Separated Identity Systems**: ActionVani `user_id` owns documents, OCR facts, receipts, and conversation state; NSSAP credentials own only the portal session. Portal login/registration never overwrites ActionVani document ownership.
2. **Authoritative Backend Loop (`workflow_seq`)**: `WorkflowRouter` owns section transitions and emits monotonically increasing `workflow_seq` numbers so stale mobile/network responses cannot overwrite newer state.
3. **Restricted Banking Isolation**: Account numbers are never persisted in `application_draft`, LLM prompts, or logs. Plaintext local demo banking (`ws://127.0.0.1:8000`) is strictly gated to `localhost:3000` / `127.0.0.1:3000` when `ACTIONVANI_DEMO_PORTAL_ENABLED=1` and `ACTIONVANI_ALLOW_SYNTHETIC_BANKING=1`.
4. **Release Local-Dev Connectivity**: `AndroidManifest.xml` uses `network_security_config.xml` (`cleartextTrafficPermitted="false"` globally, `true` only for `127.0.0.1` and `localhost`), paired with `--dart-define=ACTIONVANI_ALLOW_PLAINTEXT_DEV=true` for USB ADB reverse development.
5. **Human-in-the-Loop Submission Safeguards**: CAPTCHA is never auto-solved; `Confirm Submission` requires `ACTIONVANI_DEMO_SUBMISSION_ENABLED=1`, verified preview fingerprint, verified CAPTCHA, accepted declaration, and single-use `confirmation_id` bound to `draft_revision`.

---

## 5. NSSAP Demonstration Portal Preservation

- **Location**: Local-only Git repository (`national-student-scholarship-assistance-portal-(nssap)`), kept separate from ActionVani and not published to any public remote.
- **Preserved Commit & Tag**: Commit `2eb8180` (`feat(nssap): implement persistent applicant authentication and application ownership`), local tag `v1.0-nssap-baseline`.
- **Portal Structure**: React + TypeScript + Vite (`http://localhost:3000`) implementing Sections A–G (`PersonalDetails`, `AddressDetails`, `FamilyDetails`, `AcademicDetails`, `CurrentEducation`, `ScholarshipDetails`), Section H (`BankDetails`), Section I (`DocumentUpload`), `ApplicationPreview`, `CaptchaPage`, and `AcknowledgementPage`.

---

## 6. Known Defects & Next Milestone Focus

- Some document upload edge cases on physical Android devices require further hardening (deferred to `enhancement/v2`).
- Latency optimization across OCR, Ollama inference, and Playwright transitions is deferred to `enhancement/v2`.
