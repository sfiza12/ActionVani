# ActionVani M3 Final Security Audit

**Date:** 2026-11-30
**Repository/branch:** `sfiza12/ActionVani`, `feature/member-3-backend-browser`
**Audited HEAD:** `56f51ff3a4d4499c04b8d546200759e574527132`
**Method:** Source review of the pre-publication M3 working tree, focused M3 tests, and an independent read-only security review. M1/M2/M4 sources were inspected read-only; no cross-branch code was executed. The published file scope excludes temporary WebSocket receive logging in `backend/app/session_manager.py` and its tests in `backend/tests/test_websocket.py`.

## Executive assessment

The M3 implementation has strong controls for the local demonstration: strict
envelope validation, server-owned session IDs, per-session browser workers,
context-level navigation routing, safe local fixture checks, private M3 mapping
references, form validation, single-use submission authorization and
confirmation-time browser-state revalidation.

The backend is **not production-ready**. It has no WebSocket authentication or
Origin policy, uses a broad government-domain wildcard, keeps session/draft
state in memory, and relies on heuristic sensitive-data detection. Browser
submission is intentionally fixture-only. The M3-to-M4 V1 path is not yet
connected to the latest M4 entry point.

## Findings table

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟡 MEDIUM | `backend/browser/security.py`; `backend/browser/navigation.py` | 32-38; 245-281 | **Resolved:** the default navigation allowlist formerly included loopback hosts, allowing browser-mediated access to local HTTP services. Loopback was removed from defaults; local tests must opt in explicitly. | 9/10 |
| 2 | 🟡 MEDIUM | `backend/app/session_manager.py` | 54-60 | **Unresolved deployment blocker:** the WebSocket is accepted without authentication or Origin authorization. Any reachable client can create an anonymous session and request browser work within the host allowlist. Do not expose publicly until identity/access controls are designed. | 9/10 |
| 3 | ⚪ LOW | `backend/browser/security.py` | 89-118; 239-260 | **Residual race:** symlink/reparse checks fail closed at validation time, but the local fixture can theoretically be replaced between the final path check and Chromium's later file open (TOCTOU). The local actor must already be able to modify the repository path. | 8/10 |
| 4 | ⚪ LOW | `backend/app/sensitive_data.py` | 1-7; 23-61 | **Residual limitation:** credential and sensitive-field checks are heuristic. Arbitrary secret values under benign keys cannot be identified reliably. They are defense in depth, not a guarantee of zero retention or secret detection. | 9/10 |

The first finding was fixed in this audit. Findings 2-4 remain documented
limitations; changing them safely requires deployment/identity decisions or a
stronger typed data model and threat-model agreement.

## Finding 1 — Loopback navigation through the browser

**Severity:** Medium
**Status:** Fixed and covered by tests.

Before remediation, `DEFAULT_ALLOWED_DOMAINS` contained `localhost`,
`127.0.0.1` and `::1`. `NavigationManager._handle_route()` uses
`route.fetch()` for HTTP(S) destinations after allowlist validation. A client
able to invoke `form.navigate` could therefore ask the browser to contact local
services. The independent review classified this as browser-mediated SSRF.

**Remediation:** Removed all loopback hosts from the default allowlist.
Production defaults retain the existing government suffix policy. Tests that
use local HTTP servers now explicitly configure the test hostname/IP. The
allowlist was narrowed; no domains were added.

**Regression coverage:** `test_security_policy_blocks_loopback_by_default`
rejects localhost, IPv4 loopback and IPv6 loopback. Existing local navigation
tests explicitly opt in to their test host.

**Residual risk:** `*.gov.in` and `*.nic.in` remain broad. Domain checks do not
pin DNS answers or enforce deployment network egress restrictions; those need
an approved production portal/network policy.

## Finding 2 — Unauthenticated WebSocket

**Severity:** Medium, conditional on network exposure
**Status:** Unresolved; requires team/deployment design.

`SessionManager.handle_connection()` accepts the WebSocket before requiring
identity. No auth dependency, Origin allowlist, tenant binding or rate limit is
present in the endpoint path. The current demo runs locally, but a network-
exposed instance would allow anonymous session creation and browser actions
against the configured host allowlist.

No authentication behavior was invented in this audit. The product/team must
decide identity provider, token transport, Origin policy, authorization scope,
rate limits and deployment TLS/binding before the backend is exposed beyond
controlled development.

## Finding 3 — Local fixture check/open race

**Severity:** Low
**Status:** Mitigated, residual TOCTOU remains.

`_contains_reparse_point()` checks path components using `lstat` and Windows
reparse-point attributes, and `_is_safe_fixture()` requires the one canonical
fixture path. The URL is checked before navigation. These checks do not pin an
open file handle through Chromium's later file access; a local actor capable of
replacing the fixture/path after validation may race the check.

**Verification limitation:** On this Windows host, the symlink creation test
was skipped because `WinError 1314` reported that the required privilege was
not held. Three page-driven file-navigation cases were skipped because
Chromium stopped the navigation before Playwright routing. Captured-route
tests separately exercise the allow/deny route handler. The existing junction
test passed as part of the backend suite.

## Finding 4 — Heuristic sensitive-data checks

**Severity:** Low
**Status:** Known limitation.

`backend/app/sensitive_data.py` recognizes known key tokens and common secret
formats. A generic value cannot be reliably classified as a credential from
its content alone. Draft values are held in process memory; the implementation
does not establish zero retention, encryption at rest, or complete PII
discovery.

The current M3 reasoner boundary is more restrictive: actual citizen values,
DOM selectors and raw option values are held outside the reasoner request and
M3 validates returned opaque references before filling. The latest M4 V1
callable is not wired into the router. M4's legacy `process_form_fields`
contract accepts raw fields and `user_information`; it must not be wired to the
M3 adapter as a substitute for V1.

## Verified controls

### WebSocket and session

- `SessionEnvelope` uses strict types, forbids extra keys and rejects blank IDs.
- JSON parsing rejects non-standard `NaN`/infinity constants.
- `session.start` creates a server ID; follow-up frames must use that ID.
- Unknown event returns a structured `unsupported_event`; malformed envelopes,
  mismatched IDs and invalid message order close with static policy code `1008`.
- Temporary metadata-only receive diagnostics were present in the broader
  pre-publication working tree, but their source and tests are excluded from
  this publication. This commit does not add or claim those logging behaviors.
- There is no application-level request-ID deduplication. No durable resume or
  backend session recovery is implemented.
- No explicit application frame-size limit is configured; deployment should
  verify ASGI server limits and apply a documented resource policy.

### Browser navigation and isolation

- Default host allowlist is `*.gov.in`, `gov.in`, `*.nic.in`, `nic.in`; loopback
  access is explicit-only.
- HTTP(S) requests and redirect targets are checked by the context route before
  continuing; managed contexts block service workers.
- File access defaults off. Demo file access is limited to the exact repository
  fixture with symlink/reparse checks.
- Each `BrowserManager` owns a stable private token. `NavigationManager` binds
  the route state to that token; another owner cannot replace its route policy.
  `BrowserManager.new_page(context=...)` refuses a context not created by that
  manager. Same-owner context reuse remains supported; context close removes
  route-state ownership and Playwright disposes the context routes.
- The default application path creates distinct orchestrators/managers per
  server-created session. A conflicting `demo_mode` for an already active
  orchestrator is rejected with a stable `session_configuration_conflict`.

### DOM, AI and form filling

- DOM labels and mapping descriptors are sanitized/minimized before leaving M3.
- Opaque field/value/option refs are scoped to session/request/draft/DOM state.
- M3 independently validates field/value/option ownership, current DOM and
  supported controls. AI-supplied actual values do not become fill values.
- Unsupported, disabled, read-only, sensitive, multi-select and consent controls
  are not automatically filled.
- HTML required/native validity is checked. This is not government-specific
  rule validation.

### Confirmation and submission

- A server-owned confirmation token is consumed atomically and is single-use.
- The submission path requires a private authorization capability created only
  after token consumption.
- Draft/DOM state is fingerprinted and revalidated immediately before the click.
- Automatic submission is restricted to `backend/test_form.html`; the result
  returns `reference: null`. No live portal or official receipt was tested.

## Cross-member security and compatibility risks

- **M2 handshake mismatch:** M2 sends a client-generated session ID and its
  current `SessionService` does not adopt the server-issued `session.ready`
  ID. Its real-backend echo test sends a non-`session.start` first event, while
  M3 closes that connection. M2 needs to wait for and persist the backend ID.
- **Reconnect semantics:** M2's retry starts a new session; M3 has no backend
  recovery endpoint. Do not represent that as restoring a previous browser
  workflow.
- **Review edits:** M1's current review edits are local state and its confirm
  button is not connected to the backend. Before integration, require a server
  draft update, remapping/revalidation and fresh confirmation snapshot.
- **M4 contract:** Latest M4 exposes `process_contract_v1` using opaque V1
  fields/values/options. M3's adapter shape/status translation appears
  compatible by static inspection, but M3 `WorkflowRouter` still uses the M3
  fallback. No M4 code was imported, executed or cross-branch integration
  tested.
- **Audio/documents:** M4's Python functions accept file paths; M3 has no upload
  endpoint. Audio encoding/size and document transport specifications are
  unresolved. Do not invent transport or credential protocols.

## Verification

| Command | Actual result |
|---|---|
| `python -m pytest tests/test_websocket.py tests/test_session_store.py tests/test_workflow.py tests/test_browser.py tests/test_form_automation.py tests/test_ai_adapter.py -q` | 184 passed, 4 skipped, 43 warnings. |
| `python -m pytest tests/ -q` | 196 passed, 4 skipped, 48 warnings; 0 failed. |
| `python -m pytest tests/test_browser.py -q -rs -k "symlink or junction or page_lifecycle"` | 1 passed, 4 skipped, 37 deselected; skip reasons documented above. |
| `python -m compileall -q app browser tests` | Passed. |
| `python -m pip check` | No broken requirements found. |
| `git diff --check` | Passed; line-ending conversion warnings only. |
| `python -m ruff --version` | Ruff is not installed; no tooling was installed. |

Warnings were FastAPI/Starlette deprecations under the installed Python 3.14
environment. Full tests used local fixtures; no real government portal, M1/M2
mobile client or M4 reasoner was exercised.
These test results came from the broader pre-publication working tree, which
included the excluded `session_manager.py` and `test_websocket.py` changes.
They are not an isolated test run of only the published file list.

## Changes made by this audit

- `backend/browser/security.py`: removed loopback from the default allowlist.
- `backend/browser/navigation.py`: bind route state to a stable context owner and reject cross-owner reuse.
- `backend/browser/browser_manager.py`: stable owner token and reject foreign contexts.
- `backend/app/workflow_orchestrator.py`: pass manager ownership through navigation and reject active demo-mode conflicts.
- `backend/app/workflow_router.py`: return explicit configuration-conflict error.
- `backend/browser/__init__.py`: export the ownership exception.
- `backend/tests/test_browser.py`, `backend/tests/test_workflow.py`: regression coverage and explicit test-only loopback policy.
- `backend/app/main.py`, `backend/README.md`: correct stale claims about active workflow, AI integration and security guarantees.
- `ACTIONVANI_M3_FINAL_HANDOVER_REPORT.md`, this report.

No Flutter/M1, M2, or M4 implementation file was modified. Pre-existing changes
were preserved. This report documents the audit before the separately
authorized publication operation; the published scope excludes the temporary
WebSocket logging changes and is limited to the approved 19 files listed in the
handover report.
