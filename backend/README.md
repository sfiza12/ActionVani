# ActionVani Backend

Member 3's Python backend foundation for ActionVani (IndicAgent). The backend provides a FastAPI application, stateful WebSocket session orchestration, isolated Playwright browser automation, DOM metadata extraction, form filling, HTML validation, and an AI adapter connecting Member 4's reasoning schemas.

---

## Architecture Overview

```text
backend/
├── app/
│   ├── main.py                  # FastAPI HTTP application and router registration
│   ├── models.py                # HTTP response models (/health)
│   ├── session_models.py        # Pydantic models for session state and updates
│   ├── session_protocol.py      # Strict 4-key JSON envelope validation (SessionEnvelope)
│   ├── session_store.py         # InMemorySessionStore with atomic confirmation locking
│   ├── session_manager.py       # WebSocket connection lifecycle and routing delegate
│   ├── websocket.py             # WS /ws/session route
│   ├── workflow_orchestrator.py # ThreadPoolExecutor-isolated Playwright pipeline
│   └── workflow_router.py       # Event router connecting WebSocket to Orchestrator & AI
├── browser/
│   ├── browser_manager.py       # Chromium lifecycle, isolated contexts, page creation
│   ├── navigation.py            # NavigationManager with URL validation and redirect checks
│   ├── security.py              # SecurityPolicy (allowlists, file:// gating, URL sanitization)
│   ├── dom_extractor.py         # Value-free DOM extractor for inputs, selects, and textareas
│   ├── form_filler.py           # Field filling and verification for supported controls
│   ├── validator.py             # FormValidator checking native and required validity
│   └── ai_adapter.py            # DOMAIAdapter bridging DOM metadata to AI reasoning
├── ai/                          # Member 4 AI processing schemas, mocks, and unit tests
│   ├── common/                  # Schemas (FormMappingResponse, SelectOption, FormFieldCandidate)
│   ├── reasoning/               # process_form_fields deterministic reasoning mock
│   ├── speech/                  # transcribe_audio mock
│   ├── intent/                  # classify_intent mock
│   └── ocr/                     # extract_document_information mock
├── tests/                       # Backend test suite (pytest)
│   ├── test_health.py
│   ├── test_browser.py
│   ├── test_form_automation.py
│   ├── test_websocket.py
│   ├── test_session_store.py
│   ├── test_ai_adapter.py
│   └── test_workflow.py
├── test_form.html               # Offline browser test fixture (student registration form)
├── demo_workflow.py             # Standalone 8-step end-to-end demonstration script
├── requirements.txt             # Pinned Python dependencies
└── README.md
```

---

## Setup and Installation

From the repository's `backend/` directory in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
playwright install chromium
```

---

## Running Tests

Run the full backend and AI test suite (222 tests):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ ai/tests/ -v
```

---

## Starting the Backend Server

Start the FastAPI HTTP and WebSocket server on `http://127.0.0.1:8000`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- **Root API:** `http://127.0.0.1:8000/`
- **Health Check:** `http://127.0.0.1:8000/health`
- **Interactive OpenAPI Docs:** `http://127.0.0.1:8000/docs`
- **WebSocket Endpoint:** `ws://127.0.0.1:8000/ws/session`

---

## Running the End-to-End Demonstration

To run the complete 8-step automated demonstration showing live form navigation, DOM extraction, AI reasoning, form filling, browser validation, and single-use confirmation submission:

```powershell
# Headed mode (visible browser window):
.\.venv\Scripts\python.exe demo_workflow.py

# Headless mode (no browser window):
.\.venv\Scripts\python.exe demo_workflow.py --headless
```

---

## WebSocket Protocol Specification

The WebSocket endpoint enforces the strict 4-key JSON envelope:

```json
{
  "event": "event.name",
  "session_id": "session-123",
  "request_id": "req-456",
  "data": {}
}
```

### Supported Events:

1. **`session.start`** (Client -> Server):
   - Requests session initialization. Returns `session.ready` with active `session_id`.
2. **`user.text.submit`** (Client -> Server):
   - Merges citizen data into `application_draft` and increments `draft_revision`.
3. **`form.navigate`** (Client -> Server):
   - Navigates Playwright to the portal URL (defaults to `test_form.html`).
4. **`form.extract`** (Client -> Server):
   - Extracts all input, select, and textarea fields from the DOM without reading values.
5. **`form.fill`** (Client -> Server):
   - Invokes Member 4 AI reasoning (`process_form_fields`), maps fields, fills form, validates controls, and issues a pending `confirmation_id`.
6. **`user.confirm`** (Client -> Server):
   - Atomically verifies and consumes the confirmation token, then clicks submit. Replay attempts are rejected.

---

## Security & Safety Invariants

1. **No Sensitive Data Leaks:** Passwords, OTPs, and Aadhaar numbers are never logged or stored in plain session records.
2. **Value-Free DOM Extraction:** `DOMExtractor` extracts control definitions and options; it deliberately never reads or returns live values entered into webpage fields.
3. **Explicit Confirmation Required:** Applications can never be submitted without an active, unconsumed confirmation token issued by the backend.
4. **Single-Use Confirmation Tokens:** `consume_pending_confirmation` verifies and clears tokens atomically under a lock. Replaying a used token fails immediately.
5. **Human-Controlled Security Challenges:** CAPTCHA and OTP solving are deliberately kept under human user control.
6. **Domain Allowlisting:** `SecurityPolicy` limits Playwright navigation to approved government domains and local test fixtures.
