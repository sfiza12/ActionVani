# ActionVani M3 Final Backend Handover

**Audit date:** 2026-11-30
**Scope:** Read-only M1/M2/M4 branch inspection; M3 source review, safe M3-only remediation, tests and handover.
**Readiness:** Suitable for a controlled local demonstration and further isolated integration work; **not production-ready**.

## 1. Executive summary

The M3 backend has a FastAPI application, a strict four-key WebSocket envelope, server-generated in-memory sessions, workflow routing, a per-session Playwright orchestrator, DOM extraction, supported-field filling, native browser validation, reference-based M3 mapping checks, and a single-use explicit-confirmation path. Automatic submission is intentionally limited to the exact local fixture `backend/test_form.html`; it does not submit a government application or create an official reference.

This audit made three narrow security/consistency changes:

- Bound each browser context's navigation route to one stable manager/session owner; reject cross-owner context reuse and reject passing a foreign context to `BrowserManager.new_page()`.
- Reject a request to reuse an active session ID with a conflicting `demo_mode`, returning `session_configuration_conflict`.
- Removed `localhost`, `127.0.0.1`, and `::1` from the default navigation allowlist to prevent browser-mediated access to local services. Tests that need loopback now explicitly allow their local test host.

**Publication scope:** The published M3 implementation excludes the temporary WebSocket receive-logging changes in `backend/app/session_manager.py` and their tests in `backend/tests/test_websocket.py`. Those changes remain local and are not part of this handoff. Test results below were collected on the broader pre-publication working tree, which included those excluded changes; they are not an isolated run of the exact published file set.

## 2. Repository and branch details

- Repository: `sfiza12/ActionVani`
- Branch at start and finish: `feature/member-3-backend-browser`
- Audit HEAD before publication: `56f51ff3a4d4499c04b8d546200759e574527132`
- The read-only audit phase preceded the separately authorized publication operation; it did not itself switch, merge, rebase, cherry-pick, stage, commit, or push.
- `git fetch origin` was run because the supplied task expressly authorized fetching remote refs for read-only inspection. It refreshed M2 and M4 remote-tracking refs only.
- No cross-branch tests or live government-portal tests were run.

### Remote revisions inspected

| Member | Ref examined | Revision and relevant evidence |
|---|---|---|
| M1 | `origin/feature/member-1-flutter-ui` | `051167b1b0036d09be8817633101633d677c7d8b`, “Complete Member 1 Flutter frontend UI”. UI source and review/state screens were read. The branch has only a `.gitkeep` under `mobile_app/lib/services/`; its UI remains a demo. |
| M2 | `origin/feature/member-2-mobile-services` | Current tip `74ff18a73c23591cfa670471d55ca6ac76d8fc2d`, “Websocket validation and real backend testing”. Inspected WebSocket/session, configuration, Drift, credential vault, biometric service and associated tests. Also reviewed commits `3a74a6e66bd144beb4fdbf081c072726e531e825` (reconnection), `a71ce3c817ee134ab6585c5003e6e54c5bbd6b02` (central endpoint), `1503ae4ad4ee22cc7969887171e70cfd43bfb386` (SessionService/Drift), `fb0544f845b68eed68c64a890e244b4301d25c5d` (duplicate IDs), `8b70fcb1f82962865e55f867d0f17ab8e5ec6167` (secure storage), and `0f3f338afaf9cd506f4d652585f6d1211502bde7` (biometrics). |
| M4 | `origin/feature/member-4-ai-processing` | Current tip `579d2331778940be934be346fe8cf5ddd0e3990f`, “feat(actionvani): implement privacy-safe contract v1 ai mapping”. Inspected schemas, Contract V1 mapping entry point, mapping implementation and speech/intent/OCR callable signatures. M4 code was read through Git only; it was not imported or executed. |

### Source guides

The repository contains the root project `README.md`, `backend/README.md`, and existing contract/audit reports. The seven named Project Brief/Master/Integration/member development guides were not present in the workspace file listing. The supplied task checklist and current source were used; this report does not claim compliance with unavailable guides or undocumented team approvals.

### Pre-existing worktree state

The following tracked changes already existed at the beginning of this audit and were preserved. Attribution is not inferred from filenames:

```text
backend/app/session_manager.py
backend/app/session_models.py
backend/app/session_store.py
backend/app/workflow_orchestrator.py
backend/app/workflow_router.py
backend/browser/ai_adapter.py
backend/browser/browser_manager.py
backend/browser/dom_extractor.py
backend/browser/navigation.py
backend/browser/security.py
backend/tests/test_ai_adapter.py
backend/tests/test_browser.py
backend/tests/test_session_store.py
backend/tests/test_websocket.py
backend/tests/test_workflow.py
```

The session-manager and WebSocket-test changes include the previously delivered temporary diagnostics. Pre-existing untracked entries were also preserved:

```text
ACTIONVANI_AI_MAPPING_CONTRACT_V1.md
ACTIONVANI_AUDIT_REPORT.md
ACTIONVANI_M3_BROWSER_CONTEXT_ISOLATION_REVIEW.md
ACTIONVANI_M3_FILE_INTERCEPTION_FIX_REPORT.md
ACTIONVANI_M3_FILE_INTERCEPTION_HARDENING_REPORT.md
ACTIONVANI_M3_FILE_INTERCEPTION_INDEPENDENT_REVIEW.md
ACTIONVANI_M3_FILE_NAVIGATION_CODE_REVIEW.md
ACTIONVANI_M3_FILE_NAVIGATION_SECURITY_REPORT.md
ACTIONVANI_M3_FRONTEND_ALIGNMENT_AUDIT.md
ACTIONVANI_M3_M4_V1_COMPATIBILITY_REPORT.md
ACTIONVANI_M3_SECURITY_REMEDIATION_REPORT.md
ACTIONVANI_M3_SECURITY_REVIEW.md
ACTIONVANI_TASK_2_COMPATIBILITY_AUDIT.md
ACTIONVANI_TASK_5_1_CONTRACT_AUDIT.md
MEMBER_3_LATEST_COMPATIBILITY_AUDIT.md
MEMBER_4_COMPLETE_TECHNICAL_AUDIT.md
backend/ai/README.md
backend/ai/__init__.py
backend/ai/common/
backend/ai/intent/
backend/ai/ocr/
backend/ai/reasoning/
backend/ai/requirements.txt
backend/ai/speech/
backend/ai/tests/
backend/app/sensitive_data.py
mobile_app/.gitignore
mobile_app/.metadata
mobile_app/README.md
mobile_app/analysis_options.yaml
mobile_app/android/
mobile_app/ios/
mobile_app/lib/main.dart
mobile_app/lib/services/actionvani_service.dart
mobile_app/lib/services/session_models.dart
mobile_app/lib/services/websocket_client.dart
mobile_app/lib/ui/overlays/
mobile_app/lib/ui/screens/
mobile_app/lib/ui/widgets/
mobile_app/linux/
mobile_app/macos/
mobile_app/pubspec.lock
mobile_app/pubspec.yaml
mobile_app/test/
mobile_app/web/
mobile_app/windows/
```

## 3. Final backend architecture

1. `backend/app/main.py` creates the FastAPI app, exposes `/` and `/health`, registers `/ws/session`, and runs periodic cleanup for expired in-memory sessions and inactive orchestrators.
2. `backend/app/websocket.py` delegates each accepted WebSocket to `SessionManager`.
3. `backend/app/session_manager.py` parses strict envelopes, creates a server-generated session on `session.start`, binds the connection to that ID, and closes invalid/out-of-sequence messages with code `1008`. The temporary receive-logging changes are excluded from this publication.
4. `backend/app/session_store.py` owns in-memory session/draft state, revisions, pending confirmation and submission authorization.
5. `backend/app/workflow_router.py` validates workflow payloads, returns stable public errors, dispatches events and enforces the confirmation flow.
6. `backend/app/workflow_orchestrator.py` keeps transient portal state per session and serializes synchronous Playwright work on a dedicated worker.
7. `backend/browser/` contains the browser manager, allowlist and file policy, context-lifetime navigation interception, DOM extraction, field filling, browser validation and the private M3 mapping adapter.
8. The browser flow is currently a controlled local demonstration. M4 reasoning is not wired into the live router; the current reasoner is an M3 deterministic fallback.

## 4. Implemented, partial and deferred

### Implemented for the local prototype

- Strict four-field envelope (`event`, `session_id`, `request_id`, `data`) with extra-field rejection.
- Server-generated session IDs; a `session.start` placeholder is ignored.
- Request ID propagation in responses; session and draft revision checks.
- Browser route enforcement for the life of a context, service-worker blocking, redirect checks, and exact-fixture local file checks.
- Distinct manager owner tokens for contexts; cross-owner reuse fails, same-owner repeated navigation reuses the route, and closing a context removes route registry ownership.
- Value-minimized M3-to-reasoner requests using opaque references; M3 validates reference ownership and current DOM/draft revisions before filling.
- Supported control filling, native/required checks, one-use confirmation authorization, browser-state fingerprinting, and final revalidation for the local fixture.
- Safe diagnostics for WebSocket message metadata and fixed malformed/invalid-envelope messages.

### Partial or prototype-only

- WebSocket `form.navigate`, `form.extract`, `form.fill`, and `form.validate` are accepted by M3 for the demo; the first three return a note that these events are proposed and not yet the official shared client contract. `form.validate` is also outside the current Flutter request flow.
- Domain allowlisting uses broad `*.gov.in` and `*.nic.in` patterns rather than an approved portal-specific list.
- Draft credential checks and sensitive-field detection are heuristic. Ordinary citizen data is held in process memory; no server-side durable persistence or encryption is established.
- Browser validation is HTML/native validation, not government-specific business validation.
- `backend/README.md` and `backend/app/main.py` now describe the actual M3 demo boundary rather than implying active M4/audio integration.

### Deferred

- Production identity, WebSocket authentication, Origin policy, rate limiting, deployment TLS and network egress controls.
- Durable backend session/browser workflow recovery.
- Actual M4 reasoner wiring and team-approved V1 runtime integration.
- Speech/audio, intent, OCR/document upload, credentials transfer, status lookup, receipt retrieval and live portal submission.
- Shared backend/mobile schema or synchronization design.

## 5. WebSocket contract currently implemented by M3

Every client frame is a JSON object with exactly four keys:

```json
{"event":"event.name","session_id":"id","request_id":"request-id","data":{}}
```

### Incoming

| Event | Actual behavior |
|---|---|
| `session.start` | First message only. Creates a session with a server-generated ID and returns `session.ready`. |
| `user.text.submit` | Applies a validated draft patch using optimistic session revision checks. |
| `user.confirm` | Requires an active backend confirmation, consumes a one-use capability, then invokes local-demo-only submission. |
| `form.navigate` | Accepted as a proposed demo event; subject to navigation policy. |
| `form.extract` | Accepted as a proposed demo event; response is filtered metadata. |
| `form.fill` | Accepted as a proposed demo event; uses M3's deterministic fallback and independent validation. |
| `form.validate` | Accepted internally, but not part of the current Flutter request flow. |
| Other events | `error` with `unsupported_event`. Invalid envelopes, invalid order or session mismatch close with `1008`. |

### Outgoing

`session.ready`, `user.text.submit_result`, `form.navigate_result`,
`form.extract_result`, `form.fill_result`, `form.validation_result`,
`form.confirm_result`, and structured `error` events. Request IDs are echoed.
The backend does not implement general request-ID deduplication.

**Publication note:** This commit does not add WebSocket receive diagnostics. Metadata-only receive logging and its focused tests were present in the local pre-publication working tree, but the changes in `backend/app/session_manager.py` and `backend/tests/test_websocket.py` are intentionally excluded.

## 6. M1/M2/M4 compatibility matrix

| Member | Status | What was verified | M3 compatibility / required action |
|---|---|---|---|
| M1 | **Not integrated** | Latest M1 branch is a Flutter UI demo. `applicationDetails` edits the local `ApplicationDraft`; its confirmation button says submission will be connected later. No active M1 service implementation exists on that branch. | No live M1-to-M3 confirmation currently occurs. Before integration, M1 must not display local-only edits as backend-reviewed values; it must send edits through an approved draft-update flow and wait for a new backend review/confirmation token. M3 must continue submitting only its validated current draft. |
| M2 | **Incompatible at handshake; reconnection is new-session only** | Endpoint path `/ws/session` and four-key envelope match. M2 uses a client-generated session ID, sends `session.start`, marks its local DB row active before receiving `session.ready`, and its `SessionService` does not adopt the server-returned ID. M2's real-backend connection test also sends an arbitrary `test.connection` event without first starting a session and expects an echo. | M3 ignores the client ID, returns a different server ID, and rejects non-start first messages. A later M2 request using its generated ID will be rejected. M2 must wait for `session.ready`, use its returned `session_id`, and revise the echo test to exercise the real protocol. Its bounded reconnect creates a new backend session; no server recovery is promised. |
| M2 local database/security | **Partially compatible, not shared persistence** | Drift stores a unique session ID, timestamps and status. `CredentialVault` delegates to `flutter_secure_storage`; `BiometricService` delegates to `local_auth`. | These are client-side services only. No server credential-transfer protocol exists; credentials must not be added to general draft payloads. Drift is not a backend database and does not restore Playwright state. |
| M4 | **Schema-compatible by source inspection; not integrated or runtime-verified** | Latest M4 exposes `process_contract_v1(request)` and `ContractV1MappingRequest` with opaque fields, user-value refs and option refs. Its result has reference statuses including `mapped`, `missing_value` and `unsupported`; M3's adapter translates those statuses and validates refs. | The router still calls the M3 fallback; it does not call `process_contract_v1`. M4 code was not imported/executed or cross-branch tested. Team must approve the exact request/response contract and wire the entry point deliberately. |

### M4 speech, intent and OCR

The latest M4 source exposes internal Python functions including
`transcribe_audio(audio_path)`, `classify_intent(transcript)`, and
`extract_document_information(document_path)`. M3 exposes no corresponding
HTTP/WebSocket upload or routing endpoint. M4 must confirm codecs, sample rate,
channels, file size, metadata and preprocessing before an audio interface is
designed. Do not invent binary WebSocket transport or `user.audio.submit`.

## 7. Browser automation and submission

- Default navigation hosts are `*.gov.in`, `gov.in`, `*.nic.in`, and `nic.in`. Loopback hosts are no longer in the default allowlist; local tests explicitly configure them.
- `file://` is disabled unless explicitly enabled, and then is constrained to the repository's exact `backend/test_form.html`. Path components are checked for symlinks/reparse points. The existing report records a residual filesystem TOCTOU window because Chromium opens the file after the check.
- Context routes intercept HTTP(S), redirects, popups/new pages in the context; managed contexts block service workers. Context owner identity cannot be replaced by another manager.
- Extraction is intended to collect field metadata without reading current text/date values. Unsupported, ambiguous, sensitive and consent controls remain manual.
- Native form constraints and required fields are checked; they do not prove portal-specific validity.
- Submission consumes a backend capability, validates the current reviewed state again and is limited to the local fixture. No official receipt/reference is generated (`reference: null`).

## 8. Security summary

The detailed findings, evidence and residual risks are in
[`ACTIONVANI_M3_FINAL_SECURITY_AUDIT.md`](./ACTIONVANI_M3_FINAL_SECURITY_AUDIT.md).
The only code-level vulnerability found by the delegated source review was
browser-mediated loopback access through the default allowlist; that default
was removed and regression-tested. Remaining blockers include the absence of
authentication/origin policy for a network-exposed WebSocket, heuristic secret
classification, broad government-domain patterns, in-memory state, and the
documented local-file check/open race.

## 9. Test and static-check results

Executed from `backend/`:

| Command | Result |
|---|---|
| `python -m pytest tests/test_websocket.py tests/test_session_store.py tests/test_workflow.py tests/test_browser.py tests/test_form_automation.py tests/test_ai_adapter.py -q` | **184 passed, 4 skipped, 43 warnings** in 47.44s. |
| `python -m pytest tests/ -q` | **196 passed, 4 skipped, 48 warnings** in 47.58s. Full backend suite; no failures/errors. |
| `python -m pytest tests/test_browser.py -q -rs -k "symlink or junction or page_lifecycle"` | **1 passed, 4 skipped, 37 deselected**. One symlink test requires privileges unavailable on this Windows host; three page-driven file navigations are blocked by Chromium before the route handler, which is independently exercised by captured-route tests. |
| `python -m compileall -q app browser tests` | Passed. |
| `python -m pip check` | `No broken requirements found.` This checks the active Python environment, not M4 deployment compatibility. |
| `git diff --check` | Passed; Git emitted line-ending conversion warnings only. |
| `python -m ruff --version` | Not available (`No module named ruff`); no package was installed. |

The successful full suite collected 200 backend tests. Warnings are deprecations
from the installed Python 3.14 / FastAPI / Starlette stack. No Flutter tests,
M4 tests, M4 reasoner, live portals or cross-branch integrations were run.
These results describe the broader pre-publication working tree, including the
excluded WebSocket logging changes. They do not establish an isolated test run
of only the published file list.

## 10. Known limitations and decisions required

1. **Session recovery:** M3 state is process-memory only. A WebSocket disconnect closes the browser orchestrator; the session record may remain until idle expiry, but there is no resume token/API. M2 reconnect starts a new session. Backend restart loses sessions and browser state.
2. **Browser crash/restart:** Crash recovery clears transient DOM/mapping/review state. It is not restoration of the previous portal session.
3. **Live portals:** Only local fixtures were tested. Government portals, anti-automation controls and business rules remain unverified.
4. **Audio:** M4 must provide encoding/container, sample rate, channel count, size limit, language metadata and preprocessing requirements. Team must approve multipart HTTP vs another transport.
5. **Credential transfer:** M2 has client secure storage, but there is no safe, approved credential transfer/authentication protocol. Do not send passwords, OTPs, cookies or tokens through `user.text.submit`.
6. **Documents and receipts:** No backend upload, OCR routing, official PDF receipt retrieval or status polling endpoint is implemented.
7. **Review integrity:** M1's current demo edits locally and its confirm action is not wired to M3. Before connection, the approved service flow must apply edits to the server draft, rerun mapping/fill/validation and issue a new confirmation snapshot.
8. **Database:** M2's Drift database is client-local session metadata. No shared backend schema or durable server persistence is approved.
9. **Security/deployment:** Product owner/M2/M3 must decide identity, authorization, allowed origins, rate limits, deployment binding/TLS, egress restrictions and production portal allowlisting before public exposure.
10. **Contract approval:** M1/M2/M3 must approve whether the `form.*` demo events become public contract events. M3 should not silently replace them with guide examples.
11. **M4 integration:** M3/M4 must approve and test a version-pinned `process_contract_v1` adapter integration without passing actual values or raw DOM identifiers to M4.

## 11. Handover instructions

From PowerShell:

```powershell
Set-Location C:\ActionVani\backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another PowerShell window:

```powershell
Set-Location C:\ActionVani\backend
python -m pytest tests/ -q
```

`backend/test_form.html` is the only approved automatic-submission fixture.
`backend/demo_workflow.py` runs the local demonstration. Do not use a live
government URL as an acceptance test and do not infer official completion from
the local fixture result.

## 12. Files changed by this audit

M3 implementation, tests and directly related documentation changed:

```text
backend/README.md
backend/app/main.py
backend/app/workflow_orchestrator.py
backend/app/workflow_router.py
backend/browser/__init__.py
backend/browser/browser_manager.py
backend/browser/navigation.py
backend/browser/security.py
backend/tests/test_browser.py
backend/tests/test_workflow.py
ACTIONVANI_M3_FINAL_HANDOVER_REPORT.md
ACTIONVANI_M3_FINAL_SECURITY_AUDIT.md
```

The pre-existing modifications and untracked files listed above were preserved.
No M1, M2 or M4 source file was modified.

## 13. Approved publication scope

The handoff is limited to these 19 files:

```text
backend/README.md
backend/app/main.py
backend/app/session_models.py
backend/app/session_store.py
backend/app/sensitive_data.py
backend/app/workflow_orchestrator.py
backend/app/workflow_router.py
backend/browser/__init__.py
backend/browser/ai_adapter.py
backend/browser/browser_manager.py
backend/browser/dom_extractor.py
backend/browser/navigation.py
backend/browser/security.py
backend/tests/test_ai_adapter.py
backend/tests/test_browser.py
backend/tests/test_session_store.py
backend/tests/test_workflow.py
ACTIONVANI_M3_FINAL_HANDOVER_REPORT.md
ACTIONVANI_M3_FINAL_SECURITY_AUDIT.md
```

The two WebSocket logging files named above, all M1/M2/M4 files, and unrelated,
generated, cached, local-data, credential, and intermediate audit files are
excluded.
