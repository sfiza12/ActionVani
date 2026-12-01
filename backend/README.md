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

Run the M3 backend test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -q
```

`backend/ai/` is owned by Member 4. Do not treat its tests or availability as
part of the isolated M3 backend suite.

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
   - Requests session initialization. The server generates and returns the active
     `session_id` in `session.ready`; the client placeholder is ignored.
2. **`user.text.submit`** (Client -> Server):
   - Merges citizen data into `application_draft` and increments `draft_revision`.
3. **`form.navigate`** (Client -> Server):
   - Navigates Playwright subject to the backend allowlist. This event is currently
     accepted for the demo but is not yet a formally approved shared client contract.
4. **`form.extract`** (Client -> Server):
   - Returns filtered field metadata. This event is currently accepted for the demo
     but is not yet a formally approved shared client contract.
5. **`form.fill`** (Client -> Server):
   - Uses the injected M3 demo reasoner by default, validates opaque mappings,
     fills supported controls and checks browser-native validation. It does not
     currently invoke Member 4's reasoner.
6. **`form.validate`** (Client -> Server):
   - Accepted by the backend, but not part of the current Flutter request flow.
7. **`user.confirm`** (Client -> Server):
   - Atomically consumes a backend-issued one-use authorization and revalidates
     the local fixture before simulated submission. Replay attempts are rejected.

The backend also returns `error` envelopes for unsupported events and structured
workflow failures. Malformed or out-of-sequence messages close with WebSocket
policy code `1008`.

---

## Security & Safety Invariants

1. **Sensitive-data minimization:** The backend avoids logging request bodies and
   uses heuristic checks for known credentials. Ordinary draft information is
   held in process memory; this is not a zero-retention or encryption guarantee.
2. **Value-free AI mapping request:** M3 sends opaque field/value/option references
   to the injected reasoner, not actual citizen values. The session draft itself
   remains in process memory.
3. **Explicit confirmation:** The workflow requires a backend-issued, single-use
   authorization and fresh validation before the local fixture can be submitted.
4. **Local-only submission:** Automatic submission is limited to the exact
   `backend/test_form.html` fixture. It does not submit a government application
   or produce an official receipt.
5. **Security challenges:** CAPTCHA and OTP controls are not automated.
6. **Navigation policy:** The default allowlist is `*.gov.in` and `*.nic.in`;
   loopback hosts require explicit configuration (used by local tests), and the
   one approved local fixture requires explicit file-scheme enablement.
7. **Deployment status:** The WebSocket endpoint currently has no authentication
   or origin policy. Do not expose it as a production service without an approved
   identity, access-control, and deployment design.
