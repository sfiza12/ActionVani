# ActionVani — Technical Architecture

## 1. Component Architecture

```mermaid
flowchart TB
    subgraph Mobile["Flutter Android App (mobile_app/)"]
        UI["Screens & Overlays\n(home_screen, bank_details_dialog, captcha_dialog)"]
        WC["WorkflowController"]
        SS["SessionService (WebSocket)"]
        MS["AuthProfileService / DocumentOcrService (HTTP)"]
        SI["SensitiveInput Filter"]
        UI <--> WC
        WC <--> SS
        UI <--> MS
        WC --> SI
    end

    subgraph Backend["FastAPI Backend (backend/)"]
        AR["api_routes.py (REST) & websocket.py (WS)"]
        WR["WorkflowRouter (State & Auth Owner)"]
        PS[("SQLite: profile_store.py & receipt_store.py")]
        SE["SemanticEngine, CandidateResolver & FieldValidator"]
        WO["WorkflowOrchestrator (1-Thread Playwright Executor)"]
        AR <--> WR
        WR <--> PS
        WR <--> SE
        WR <--> WO
    end

    subgraph Browser["Playwright + Target Portal"]
        DE["DOMExtractor & FormFiller"]
        NSSAP["NSSAP Portal (localhost:3000)"]
        WO <--> DE
        DE <--> NSSAP
    end

    SS <-->|"ws://127.0.0.1:8000/ws/session"| AR
    MS <-->|"http://127.0.0.1:8000/api/*"| AR
```

---

## 2. Communication Protocols & Contracts

### REST Endpoints (`backend/app/api_routes.py`)
- `GET /health`: Backend readiness check.
- `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`: ActionVani user authentication (Bearer token).
- `POST /api/documents/upload`: Raw-body upload with `X-Filename` and `X-Document-Category`; runs OCR safely (non-fatal on empty/image-only files) and saves to `profile_store`.
- `GET /api/documents`, `POST /api/documents/{id}/verify`, `PATCH /api/documents/{id}/category`, `DELETE /api/documents/{id}`: Document vault management.
- `GET /api/portal-receipts`, `GET /api/portal-receipts/{id}/download`: Authenticated receipt listing and PDF download.

### WebSocket Events (`backend/app/workflow_router.py` <-> `WorkflowController`)
Every envelope carries `{ "event", "session_id", "request_id", "data" }`:
- **Session & Navigation**: `session.start` -> `session.started`; `form.navigate` -> `form.navigate_result`; `workflow.state_sync` -> `workflow.state_result`.
- **Portal Auth**: `portal.login` / `portal.register` -> `portal.auth_result`; `application.init_choice` -> `section.execute_result`.
- **Section Loop**: `section.execute` / `section.answer` -> `section.execute_result` (includes `workflow_seq`, `workflow_state`, `pending_question`, `bank_prefill`, `demo_portal_banking_allowed`).
- **Section H & I**: `bank.submit` / `bank.manual_check` -> `bank.submit_result`; `documents.execute` -> `documents.execute_result` (includes `document_checklist`).
- **Review, CAPTCHA & Submission**:
  - `preview.fetch` -> `preview.result` (`preview_blocks`, `missing_warnings`, `draft_revision`)
  - `preview.confirm_review` -> `preview.confirm_result` (`captcha_challenge_id`, `captcha_image_base64`)
  - `captcha.refresh` -> `captcha.refresh_result` (`captcha_challenge_id`, `captcha_image_base64`)
  - `captcha.verify` -> `captcha.verify_result` (`captcha_verified`, `declaration_text`)
  - `declaration.accept` -> `declaration.accept_result` (`confirmation_id`, `draft_revision`)
  - `submission.execute` -> `submission.result` (`reference_number`, `portal_status`, `scholarship_name`, `submitted_at`, `receipt_id`, `acknowledgement_available`)

---

## 3. Final-Stage Sequence Diagram

```mermaid
sequenceDiagram
    participant Phone as Flutter App
    participant Router as WorkflowRouter
    participant Orch as WorkflowOrchestrator
    participant NSSAP as NSSAP Portal

    Phone->>Router: bank.submit (demo_dialog, masked/temp)
    Router->>Orch: execute_restricted_banking()
    Orch->>NSSAP: Fill Section H + attach passbook + readback + advance
    NSSAP-->>Orch: Section I DOM
    Orch->>NSSAP: Inspect slots + auto-attach vault docs
    Orch-->>Router: bank.submit_result (document_checklist)
    Router-->>Phone: Show Section I checklist / DOCUMENTS_READY

    Phone->>Router: preview.fetch
    Orch->>NSSAP: Click Save & Preview + scrape .preview-block
    Router-->>Phone: preview.result (masked preview_blocks, draft_revision)

    Phone->>Router: preview.confirm_review (confirmed=true)
    Orch->>NSSAP: Check #reviewConfirmedCheckbox + Proceed
    Orch->>NSSAP: Screenshot .captcha-display (PNG)
    Router-->>Phone: preview.confirm_result (captcha_image_base64, challenge_id)

    Phone->>Router: captcha.verify (answer, challenge_id)
    Orch->>NSSAP: Fill #captchaAnswerInput + Click Verify
    Router-->>Phone: captcha.verify_result (READY_FOR_FINAL_DECLARATION)

    Phone->>Router: declaration.accept (accepted=true)
    Router-->>Phone: declaration.accept_result (confirmation_id, draft_revision)

    Phone->>Router: submission.execute (confirmed=true, confirmation_id, draft_revision)
    Orch->>NSSAP: Click Confirm Submission + capture PDF receipt
    Router-->>Phone: submission.result (AVSCH-..., receipt_id)
```

---

## 4. Workflow State Machine

Key `workflow_state` values coordinated between `WorkflowOrchestrator`, `WorkflowRouter`, and `WorkflowController`:
- `WAIT_FOR_PORTAL_LOGIN` -> `IN_PROGRESS` / `SECTION_ADVANCED` -> `WAIT_FOR_MISSING_INFORMATION` / `VALIDATION_ERROR`
- `WAIT_FOR_BANK_DETAILS` (Section H) -> `WAIT_FOR_MISSING_DOCUMENT` / `DOCUMENTS_READY` (Section I)
- `WAIT_FOR_REVIEW_CONFIRMATION` (Preview) -> `WAIT_FOR_MANUAL_CAPTCHA` -> `READY_FOR_FINAL_DECLARATION`
- `WAIT_FOR_FINAL_SUBMISSION_CONSENT` -> `SUBMISSION_SUCCESS` / `SUBMISSION_FAILED` / `SUBMISSION_OUTCOME_UNKNOWN`

---

## 5. Security Boundaries & Error Recovery

- **Transport & Origin Policy**: `banking_service.py` (`is_demo_portal_origin`, `is_demo_banking_permitted`) restricts plaintext demo banking strictly to `localhost:3000` / `127.0.0.1:3000` / `10.0.2.2:3000`. External origins require `wss://` and are blocked from demo submission exceptions.
- **Data Isolation**: `sensitive_data.py` and `_sanitize_preview_blocks()` mask account numbers/IFSCs and redact tokens/Aadhaar/PAN before WebSocket serialization or logging.
- **Concurrence & Stale Protection**: `WorkflowRouter` tracks `workflow_seq`, `pending_question.question_id`, `captcha_challenge_id`, and single-use `_SubmissionAuthorization` bound to `(session_id, draft_revision)`.
- **Android Network Security**: `mobile_app/android/app/src/main/res/xml/network_security_config.xml` sets `cleartextTrafficPermitted="false"` globally and enables cleartext only for `127.0.0.1` and `localhost`.
