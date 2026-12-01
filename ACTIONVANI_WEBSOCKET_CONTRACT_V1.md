# ActionVani — Shared WebSocket Contract V1

**Contract status:** Draft for team approval

**Scope:** Existing controlled local demonstration workflow

**Audience:** Member 1 Flutter UI, Member 2 mobile services, Member 3 backend/browser automation, and Member 4 AI processing

**Audit basis:** Actual workspace implementation and [ACTIONVANI_TASK_5_1_CONTRACT_AUDIT.md](C:/ActionVani/ACTIONVANI_TASK_5_1_CONTRACT_AUDIT.md)

**Date:** 28 November 2026

**Source-code modification:** None

---

## 1. Document Purpose and Scope

This document defines the communication contract currently implemented for the local ActionVani demo.

It does not approve real-government submission, live AI inference, or official receipt behavior.

For the local demo:

- `form.confirm_result.reference` is nullable.
- The submission is against [test_form.html](C:/ActionVani/backend/test_form.html).
- A successful demo response does not represent a real government acknowledgement.
- A real acknowledgement reference must never be fabricated.

No separate Integration Guide or member-specific development-guide Markdown file was found in the current workspace. This contract therefore reflects source code and the available project documentation, not undocumented team approval.

---

## 2. Contract Version and Approval Status

**Contract:** ActionVani WebSocket Contract V1

**Status:** Approved-for-review draft

**Approval evidence:** Code currently implements the four-key envelope and the workflow events listed below. This is implementation evidence, not team approval of every event.

### Event classification

The following are approved-for-review existing workflow events:

- `session.start`
- `session.ready`
- `user.text.submit`
- `user.text.submit_result`
- `form.navigate`
- `form.navigate_result`
- `form.extract`
- `form.extract_result`
- `form.fill`
- `form.fill_result`
- `user.confirm`
- `form.confirm_result`
- `error`

The backend router currently accepts `form.validate` and returns
`form.validation_result`. The current Flutter implementation does not send
`form.validate`, so it is not a Flutter client request in the current demo.
These events remain outside the current Flutter client request flow and are
not formally approved as client-contract events:

- `form.validate`
- `form.validation_result`

The following are not approved and are not implemented:

- Cancellation
- Application status
- Receipt retrieval
- PDF acknowledgement transfer
- Audio upload
- Speech routing
- Intent routing
- OCR upload and routing
- Password transport
- CAPTCHA transport
- OTP transport
- WebSocket reconnection/session recovery

---

## 3. Four-Key Envelope

Every WebSocket text frame is a JSON object with exactly four keys.

```json
{
  "event": "event.name",
  "session_id": "session-id",
  "request_id": "request-id",
  "data": {}
}
```

### Field rules

| Field | Type | Required | Rules |
|---|---|---|---|
| `event` | string | Yes | Nonblank |
| `session_id` | string | Yes | Nonblank after `session.start` |
| `request_id` | string | Yes | Nonblank and unique for each pending request |
| `data` | JSON value, normally object | Yes | Event-specific; backend extra envelope keys are forbidden |

Sources:

- [session_protocol.py](C:/ActionVani/backend/app/session_protocol.py)
- [session_models.dart](C:/ActionVani/mobile_app/lib/services/session_models.dart)

The backend closes malformed frames with WebSocket policy code `1008`.

Malformed Flutter frames are rejected as `FormatException` and reported by the Member 2 parse-error stream.

---

## 4. Session and Request ID Ownership

### Session IDs

`session.start` uses the client placeholder:

```json
"session_id": "client-init"
```

The backend ignores that client-supplied value and generates a cryptographically random server-owned session ID.

The returned `session.ready.session_id` must be used for all subsequent envelopes.

The backend rejects:

- A second `session.start`.
- `session.ready` from a client.
- A mismatched associated session ID.
- An expired or unknown session.

Source: [session_manager.py](C:/ActionVani/backend/app/session_manager.py).

### Request IDs

Flutter generates request IDs as `req-1`, `req-2`, and subsequent sequential values.

The server must echo the incoming request ID in its response.

The Flutter `_sendAndAwait` implementation pairs one response with one pending request using `request_id`.

Source: [actionvani_service.dart](C:/ActionVani/mobile_app/lib/services/actionvani_service.dart).

---

## 5. Revision and Draft Semantics

### Session revision

`revision` is the optimistic overall session revision.

Every changing session state update advances it. Duplicate text patches do not advance it.

`user.text.submit` requires `data.revision` and applies the patch only if it equals the backend's current session revision.

### Draft revision

`draft_revision` advances only when the application draft actually changes.

An exact duplicate patch is idempotent:

- It returns the current revision.
- It does not advance `draft_revision`.
- It does not invalidate a valid confirmation token.

### Confirmation draft binding

A confirmation token is bound to `draft_revision`.

Any changed draft patch:

- Invalidates the pending confirmation.
- Returns the session to `ACTIVE`.
- Requires a new fill/confirmation cycle.

Confirmation may include `expected_draft_revision`; it must match the token's draft revision.

Sources:

- [session_store.py](C:/ActionVani/backend/app/session_store.py)
- [session_models.py](C:/ActionVani/backend/app/session_models.py)
- [workflow_router.py](C:/ActionVani/backend/app/workflow_router.py)

---

## 6. Complete Event Matrix

| Event | Direction | Required data | Response | Status |
|---|---|---|---|---|
| `session.start` | Client -> Server | `{}` | `session.ready` | Approved-for-review implementation |
| `session.ready` | Server -> Client | `status`, `workflow_step`, `revision`, `draft_revision` | N/A | Approved-for-review implementation |
| `user.text.submit` | Client -> Server | `patch` or `field`/`value`, `revision` | `user.text.submit_result` or `error` | Approved-for-review implementation |
| `user.text.submit_result` | Server -> Client | `revision`, `draft_revision`, `draft_changed`, `idempotent` | N/A | Approved-for-review implementation |
| `form.navigate` | Client -> Server | `url` optional | `form.navigate_result` or `error` | Approved-for-review demo event; not yet team-approved |
| `form.navigate_result` | Server -> Client | `success`, `url`, `final_url`, `status_code`, `title`, `error`, `_note` | N/A | Approved-for-review demo response |
| `form.extract` | Client -> Server | `{}` | `form.extract_result` or `error` | Approved-for-review demo event; not yet team-approved |
| `form.extract_result` | Server -> Client | `success`, `field_count`, `fields`, `_note` | N/A | Approved-for-review demo response |
| `form.fill` | Client -> Server | `{}` | `form.fill_result` or `error` | Approved-for-review demo event; not yet team-approved |
| `form.fill_result` | Server -> Client | Readiness, fill, validation and optional confirmation fields | N/A | Approved-for-review demo response |
| `user.confirm` | Client -> Server | `confirmation_id`; optional `expected_draft_revision` | `form.confirm_result` or `error` | Approved-for-review implementation |
| `form.confirm_result` | Server -> Client | `outcome`, nullable `reference`, `portal_message`, `submission_id`, `note` | N/A | Local demo only |
| `error` | Server -> Client | `code`, `message` | N/A | Verified |
| `form.validate` | Backend-router-accepted inbound event; not sent by Flutter | `{}` | `form.validation_result` | Not a Flutter client request in the current demo; not formally approved |
| `form.validation_result` | Server -> requester, only in response to `form.validate` | Validation state | N/A | Backend response; not part of the current Flutter request flow |

---

## 7. Payload Schemas and Examples

### 7.1 `session.start`

Direction: Client -> Server

Required `data`:

```json
{}
```

Example:

```json
{
  "event": "session.start",
  "session_id": "client-init",
  "request_id": "req-1",
  "data": {}
}
```

Expected response:

```json
{
  "event": "session.ready",
  "session_id": "<server-generated>",
  "request_id": "req-1",
  "data": {
    "status": "active",
    "workflow_step": "created",
    "revision": 0,
    "draft_revision": 0
  }
}
```

---

### 7.2 `session.ready`

Direction: Server -> Client

Required data fields:

| Field | Type |
|---|---|
| `status` | string enum-compatible session status |
| `workflow_step` | string |
| `revision` | nonnegative integer |
| `draft_revision` | nonnegative integer |

The `session_id` must be treated as server-owned and reused.

---

### 7.3 `user.text.submit`

Direction: Client -> Server

Batch form:

```json
{
  "event": "user.text.submit",
  "session_id": "<server-session-id>",
  "request_id": "req-2",
  "data": {
    "patch": {
      "name": "Priyanka Sharma",
      "dob": "1998-05-15",
      "gender": "female",
      "agreement": true
    },
    "revision": 0
  }
}
```

Single-field form:

```json
{
  "event": "user.text.submit",
  "session_id": "<server-session-id>",
  "request_id": "req-3",
  "data": {
    "field": "name",
    "value": "Priyanka Sharma",
    "revision": 1
  }
}
```

Rules:

- `revision` is required.
- `revision` must be an integer.
- Batch and single-field forms cannot be mixed.
- Credential-like keys are rejected.
- Circular, non-JSON, and nonfinite data are rejected.

Relevant errors:

- `missing_revision`
- `invalid_revision`
- `invalid_payload`
- `invalid_draft`
- `stale_revision`
- `session_not_found`

---

### 7.4 `user.text.submit_result`

Direction: Server -> Client

Required fields:

| Field | Type |
|---|---|
| `revision` | nonnegative integer |
| `draft_revision` | nonnegative integer |
| `draft_changed` | boolean |
| `idempotent` | boolean |

Example changed patch:

```json
{
  "event": "user.text.submit_result",
  "session_id": "<server-session-id>",
  "request_id": "req-2",
  "data": {
    "revision": 1,
    "draft_revision": 1,
    "draft_changed": true,
    "idempotent": false
  }
}
```

Example duplicate patch:

```json
{
  "event": "user.text.submit_result",
  "session_id": "<server-session-id>",
  "request_id": "req-3",
  "data": {
    "revision": 1,
    "draft_revision": 1,
    "draft_changed": false,
    "idempotent": true
  }
}
```

The client must update both revisions and clear a pending confirmation on `draft_changed: true`.

---

### 7.5 `form.navigate`

Direction: Client -> Server

Optional data:

| Field | Type | Required |
|---|---|---|
| `url` | string | No |

Example:

```json
{
  "event": "form.navigate",
  "session_id": "<server-session-id>",
  "request_id": "req-4",
  "data": {
    "url": "file:///C:/ActionVani/backend/test_form.html"
  }
}
```

If `url` is omitted, the backend defaults to the local test form in demo mode.

This event is currently used by Flutter but is not yet team-approved as an official client contract.

---

### 7.6 `form.navigate_result`

Direction: Server -> Client

The current result is:

| Field | Type |
|---|---|
| `success` | boolean |
| `url` | string, sanitized |
| `final_url` | string or null |
| `status_code` | integer or null |
| `title` | string or null |
| `error` | string or null |
| `_note` | proposed-event note |

Example:

```json
{
  "event": "form.navigate_result",
  "session_id": "<server-session-id>",
  "request_id": "req-4",
  "data": {
    "success": true,
    "url": "file:///C:/ActionVani/backend/test_form.html",
    "final_url": "file:///C:/ActionVani/backend/test_form.html",
    "status_code": 200,
    "title": "ActionVani Test Form",
    "error": null,
    "_note": "PROPOSED EVENT – not yet part of the official client contract."
  }
}
```

---

### 7.7 `form.extract`

Direction: Client -> Server

Required data:

```json
{}
```

Example:

```json
{
  "event": "form.extract",
  "session_id": "<server-session-id>",
  "request_id": "req-5",
  "data": {}
}
```

This event is currently used by Flutter but remains proposed for official adoption.

---

### 7.8 `form.extract_result`

Direction: Server -> Client

| Field | Type |
|---|---|
| `success` | boolean |
| `field_count` | integer |
| `fields` | array of value-free DOM field metadata |
| `_note` | proposed-event note |

Example:

```json
{
  "event": "form.extract_result",
  "session_id": "<server-session-id>",
  "request_id": "req-5",
  "data": {
    "success": true,
    "field_count": 9,
    "fields": [],
    "_note": "PROPOSED EVENT – not yet part of the official client contract."
  }
}
```

Extracted field records may contain:

- `id`
- `name`
- `type`
- `tag`
- `label`
- `placeholder`
- `required`
- `disabled`
- `read_only`
- `multiple`
- `selector`
- `options`

Live field values are deliberately excluded.

---

### 7.9 `form.fill`

Direction: Client -> Server

Required data:

```json
{}
```

Example:

```json
{
  "event": "form.fill",
  "session_id": "<server-session-id>",
  "request_id": "req-6",
  "data": {}
}
```

The backend:

1. Loads the session application draft.
2. Calls `process_form_fields` through the current Member 4 mock or fallback.
3. Independently validates the AI response.
4. Fills supported fields.
5. Validates browser-native and required-field state.
6. Issues a confirmation token only if all readiness conditions pass.

This event is currently used by Flutter but remains proposed for official adoption.

---

### 7.10 `form.fill_result`

Direction: Server -> Client

Required fields:

| Field | Type |
|---|---|
| `ai_status` | string |
| `ai_issues` | array |
| `fill_success` | boolean |
| `fill_results` | array |
| `validation_ok` | boolean |
| `validation_summary` | object |
| `ready_for_review` | boolean |
| `_note` | string |
| `_ai_note` | string |

Conditional fields:

| Field | Type | Required when |
|---|---|---|
| `confirmation_id` | string | Ready for review |
| `revision` | nonnegative integer | Ready for review |
| `draft_revision` | nonnegative integer | Ready for review |
| `confirmation_warning` | string | Token issuance failed |

Ready example:

```json
{
  "event": "form.fill_result",
  "session_id": "<server-session-id>",
  "request_id": "req-6",
  "data": {
    "ai_status": "ok",
    "ai_issues": [],
    "fill_success": true,
    "fill_results": [],
    "validation_ok": true,
    "validation_summary": {
      "native_valid": true,
      "required_valid": true
    },
    "ready_for_review": true,
    "_note": "PROPOSED EVENT – not yet part of the official client contract.",
    "_ai_note": "AI mapping used: Member 4 deterministic mock AI.",
    "confirmation_id": "<server-confirmation-token>",
    "revision": 2,
    "draft_revision": 1
  }
}
```

Not-ready example:

```json
{
  "event": "form.fill_result",
  "session_id": "<server-session-id>",
  "request_id": "req-6",
  "data": {
    "ai_status": "partial",
    "ai_issues": [],
    "fill_success": false,
    "fill_results": [],
    "validation_ok": false,
    "validation_summary": {
      "native_valid": false,
      "required_valid": false
    },
    "ready_for_review": false,
    "_note": "PROPOSED EVENT – not yet part of the official client contract.",
    "_ai_note": "AI mapping used: Member 4 deterministic mock AI."
  }
}
```

Flutter must not enter `awaitingConfirmation` unless all of these are true:

- `ready_for_review == true`
- `validation_ok == true`
- `confirmation_id` is a nonblank string

---

### 7.11 `user.confirm`

Direction: Client -> Server

Required field:

| Field | Type |
|---|---|
| `confirmation_id` | nonblank string |

Optional field:

| Field | Type |
|---|---|
| `expected_draft_revision` | nonnegative integer |

Example:

```json
{
  "event": "user.confirm",
  "session_id": "<server-session-id>",
  "request_id": "req-7",
  "data": {
    "confirmation_id": "<server-confirmation-token>",
    "expected_draft_revision": 1
  }
}
```

The backend revalidates:

- AI mapping readiness.
- Fill success.
- Browser native validity.
- Required-field validity.
- Exact requested values.

It then atomically consumes the token and submits.

Invalid or replayed tokens return `error`.

---

### 7.12 `form.confirm_result`

Direction: Server -> Client

Required fields:

| Field | Type |
|---|---|
| `outcome` | string, currently `"submitted"` |
| `reference` | string or null |
| `portal_message` | string or null |
| `submission_id` | string |
| `note` | string |

Local demo example:

```json
{
  "event": "form.confirm_result",
  "session_id": "<server-session-id>",
  "request_id": "req-7",
  "data": {
    "outcome": "submitted",
    "reference": null,
    "portal_message": "Registration submitted successfully!",
    "submission_id": "<demo-submission-id>",
    "note": "DEMONSTRATION ONLY – this is a local test form submission. No actual government portal was accessed."
  }
}
```

`reference` must remain `null` unless an actual portal returns a verified acknowledgement reference.

---

### 7.13 `error`

Direction: Server -> Client

Required fields:

| Field | Type |
|---|---|
| `code` | nonblank string |
| `message` | string |

Example:

```json
{
  "event": "error",
  "session_id": "<server-session-id>",
  "request_id": "req-7",
  "data": {
    "code": "invalid_confirmation",
    "message": "Invalid or missing confirmation token."
  }
}
```

Submission-failure errors may include:

| Field | Type |
|---|---|
| `retry_allowed` | boolean |
| `retry_action` | string |
| `replay_allowed` | boolean |
| `reason` | string |

The replaying token must remain unusable after a submission attempt.

Unknown events currently return:

```json
{
  "event": "error",
  "session_id": "<server-session-id>",
  "request_id": "<request-id>",
  "data": {
    "code": "unsupported_event",
    "message": "Event '<event>' is not supported."
  }
}
```

---

## 8. Structured Error Contract

Malformed envelopes received by the backend are not returned as application `error` events. They close the connection with WebSocket code `1008`.

Application-level errors use `event: "error"` and machine-readable `data.code`.

Verified or implemented code families include:

- `invalid_payload`
- `missing_revision`
- `invalid_revision`
- `invalid_draft`
- `session_not_found`
- `stale_revision`
- `invalid_confirmation`
- `not_ready_for_confirmation`
- `unsupported_event`
- `navigation_error`
- `extraction_error`
- `ai_map_error`
- `fill_error`
- `validation_error`
- `submission_not_confirmed`
- `submission_not_supported`

Flutter must:

- Convert `error` to `ActionVaniBackendException`.
- Store `code` and `message`.
- Enter error workflow state.
- Never call a success callback or submit-success UI action.
- Never fabricate a reference.

---

## 9. Confirmation and Submission Lifecycle

```text
AI mapping
  -> independent DOM/AI validation
  -> fill supported fields
  -> browser validation
  -> ready_for_review
  -> issue confirmation token
  -> citizen confirmation
  -> backend revalidation
  -> atomic token consumption
  -> browser submit attempt
  -> demo or verified portal result
```

### Readiness rules

A confirmation token is issued only when:

- AI mapping reports `ready_for_review: true`.
- Fill success is complete.
- Browser native validation succeeds.
- Required fields are satisfied.
- Requested values match browser values.

AI readiness never independently authorizes submission.

The backend remains authoritative.

### Token lifecycle

1. Server creates a random token.
2. Token binds to the current `draft_revision`.
3. Session becomes `AWAITING_CONFIRMATION`.
4. Draft modification invalidates the token.
5. Duplicate/unchanged patches do not invalidate it.
6. Confirmation verifies readiness, token, and draft revision.
7. Token is consumed atomically.
8. Replay is rejected.

Local demo submission has no real receipt.

---

## 10. Security and Data Ownership

### Ownership

- Backend owns session state.
- Backend owns overall revision and draft revision.
- Backend owns browser validation.
- Backend owns confirmation token issuance.
- Backend owns confirmation consumption.
- Backend owns Playwright submit authority.
- Flutter owns UI presentation and optional local demo state only.

### AI boundary

- AI receives DOM metadata and opaque citizen-value tokens.
- AI cannot generate unrestricted CSS selectors.
- AI cannot directly execute browser actions.
- AI cannot independently authorize submission.
- AI cannot invent citizen information.
- Live AI must preserve this schema and validation boundary.

### Credential boundary

- Passwords, OTPs, PINs, tokens, secret values and similar fields must not enter `application_draft`.
- Credentials must not enter AI prompts.
- Credentials must not appear in logs or browser metadata.
- CAPTCHA and OTP remain human-controlled.
- The team must decide whether credentials are entered directly into a visible browser or through a future protected credential channel.

---

## 11. Member-Wise Responsibilities

### Member 1

- Present conversation and captured fields.
- Present review state only after a valid backend fill response.
- Implement local cancellation UI but not a WebSocket cancellation contract until approved.
- Correct demo receipt/status presentation.
- Handle `reference: null`.
- Ensure confirmation failures do not appear successful.
- Do not modify backend draft behavior until the team decision is made.

### Member 2

- Preserve the four-key envelope.
- Preserve server-owned session IDs.
- Propagate latest revisions.
- Reject malformed and unexpected responses.
- Convert `error` responses to backend exceptions.
- Require expected success events.
- Implement reconnection only after team approval.
- Implement no credential, CAPTCHA, OTP or receipt event without an approved contract.

### Member 3

- Keep session, revision and token authority.
- Keep form fill/validate operations internally authoritative.
- Keep real-government submission disabled until a verified portal exists.
- Keep `reference: null` for demo completion.
- Formalize proposed `form.*` events only after Member 1/2 approval.
- Keep unknown event responses structured.

### Member 4

- Preserve public AI function interfaces.
- Preserve Pydantic response structures.
- Keep deterministic mocks distinct from live model implementations.
- Never output arbitrary browser selectors or executable actions.
- Keep missing, ambiguous and manual-handling states explicit.

---

## 12. Deferred Event Contracts

The following are not implemented and not approved:

| Deferred area | Required approval |
|---|---|
| Cancellation | Member 1 + Member 2 + Member 3 |
| Application status | Member 1 + Member 2 + Member 3 |
| Real receipt | Member 2 + Member 3 |
| PDF acknowledgement | Member 2 + Member 3 |
| Audio upload | Member 1 + Member 2 + Member 4 |
| Speech transcription routing | Member 2 + Member 3 + Member 4 |
| Intent routing | Member 2 + Member 3 + Member 4 |
| OCR upload/routing | Member 1 + Member 2 + Member 3 + Member 4 |
| Password transport | Member 1 + Member 2 + Member 3 |
| CAPTCHA transport | Member 1 + Member 2 + Member 3 |
| OTP transport | Member 1 + Member 2 + Member 3 |
| Reconnection/recovery | Member 2 + Member 3 |

No event or payload should be added for these areas without a separately approved contract.

---

## 13. Unresolved Decision Register

| ID | Question | Responsible members | Current implementation | Recommended option | Approval status | Consequence |
|---|---|---|---|---|---|---|
| D-01 | Formal approval of `form.navigate`, `form.extract`, `form.fill`, and `form.validate` | M1, M2, M3 | Flutter sends three navigation/extraction/fill events; fill includes validation | Approve `form.navigate`, `form.extract`, `form.fill`; keep `form.validate` internal | NOT APPROVED | Event contract remains demo-only |
| D-02 | Whether review edits update the backend draft | M1, M2, M3 | Flutter review edits only update the local UI map | Explicitly submit changed fields through `user.text.submit` and latest revision | NOT APPROVED | Confirmation could validate an edited draft that differs from backend state |
| D-03 | Cancellation event and behavior | M1, M2, M3 | Cancel only closes UI | Add team-approved cancellation event after an event name and state model are agreed | NOT APPROVED | Session/browser state may remain active |
| D-04 | Password/CAPTCHA/OTP architecture | M1, M2, M3 | UI dialogs exist; no transport exists | Human-entered challenge remains in the visible browser/UI; no credential in draft or AI | NOT APPROVED | Real portal interaction cannot safely handle credentials |
| D-05 | Status ownership and stage definitions | M1, M2, M3 | Flutter derives local status; backend has no status event | Define status event and stage enum after a verified submission contract | NOT APPROVED | Status may be invented or stale |
| D-06 | Real receipt and acknowledgement contract | M1, M2, M3 | Demo returns `reference: null`; Member 1 shows demo data | Return only verified portal fields; reject fabrication | NOT APPROVED | Official receipt claims could be false |
| D-07 | PDF acknowledgement transfer | M1, M2, M3 | Placeholder Flutter actions | Define verified file URL/storage/size/checksum contract | NOT APPROVED | PDF retrieval remains unavailable |
| D-08 | Audio transport | M1, M2, M4 | Microphone UI callback/no WebSocket audio event | Choose upload, streaming, or file reference after format and privacy decisions | NOT APPROVED | Voice AI workflow remains unavailable |
| D-09 | Intent routing | M2, M3, M4 | Mock `classify_intent` exists but is not called | Add approved event or internal pipeline after live/mock contract decision | NOT APPROVED | Speech transcript may not route to a scheme |
| D-10 | OCR upload transport | M1, M2, M3, M4 | Mock OCR exists but is not called | Define upload metadata, transport, privacy and result payload | NOT APPROVED | Document extraction remains unavailable |
| D-11 | WebSocket reconnection/session recovery | M2, M3 | No automatic reconnect; session survives socket disconnect | Define reconnect, resume and replay rules | NOT APPROVED | Disconnection loses active client state |
| D-12 | Whether duplicate patch is always idempotent | M2, M3 | Exact duplicate patch does not change draft or revision | Preserve idempotency; add team-approved request IDs only if deduplication is extended | NOT APPROVED but implementation is established | A change would risk invalidating tokens unnecessarily |

---

## 14. Compatibility and Regression Checklist

The contract should remain compatible if all of the following tests pass:

- Envelope missing or extra keys is rejected.
- Blank event/session/request strings are rejected.
- Session start uses a server-generated ID.
- Session-ready response returns revisions.
- Repeated text submissions use latest session revision.
- Duplicate patches are idempotent.
- Changed patches advance draft revision.
- Changed drafts invalidate pending confirmation.
- Confirmation requires a token.
- Confirmation binds to the latest draft revision.
- Stale draft revision is rejected.
- Replay of consumed token is rejected.
- AI contradiction with browser validation cannot issue confirmation.
- Not-ready fill cannot enter Flutter awaiting-confirmation state.
- Malformed fill/confirmation responses enter error state.
- Structured backend errors propagate code and message.
- Unexpected success events enter error state.
- Unknown events return `unsupported_event`.
- Demo submission returns `reference: null`.
- No real-government status or receipt is fabricated.
- Password, OTP and credential fields are excluded from drafts.

Actual verification evidence:

- Complete backend/AI suite was 237 tests passed.
- Flutter suite was 16 tests passed.
- Flutter analysis reported no issues.
- The local demo workflow completed with confirmation replay rejection.

---

## 15. Versioning and Change-Control Rules

For every contract change:

1. Update this document first.
2. Record the changed event and version.
3. Coordinate Member 2 and Member 3.
4. Coordinate Member 4 if AI data structures change.
5. Coordinate Member 1 if UI states or callbacks change.
6. Preserve the four-key envelope unless all members approve a separate breaking change.
7. Preserve confirmation replay and draft invalidation.
8. Add regression tests for old and new payload variants.
9. Keep demo and real-government semantics separate.
10. Never mark a proposed event approved solely because source code implements it.

---

## 16. Member 1 UI Contract Corrections

These are separate implementation tasks, not part of this contract document:

1. Remove `AV-PENDING-2026` fallback status values.
2. Do not present local demo submission as a government-submitted application.
3. Handle `reference: null` without generating `AV-<timestamp>`.
4. Decide whether review edits update the backend draft.
5. Ensure confirmation errors do not display success.
6. Separate demo receipts from genuine acknowledgements.

No Member 1 source file was changed while creating this contract.

---

## 17. Discrepancies Between Task 5.1 and Current Source

Task 5.1 was conservative in its event classification, but the current source requires these corrections:

1. **Flutter now rejects malformed and unexpected responses.**

   Task 5.1 described the principal error mismatch. Current [actionvani_service.dart](C:/ActionVani/mobile_app/lib/services/actionvani_service.dart) now:

   - Throws structured `ActionVaniBackendException` values for `error`.
   - Validates the expected success event.
   - Requires readiness and confirmation fields before entering awaiting-confirmation state.
   - Requires `outcome == "submitted"` before entering submitted state.
   - Does not generate a receipt reference for `reference: null`.

2. **Unknown events now return a structured backend error.**

   [workflow_router.py](C:/ActionVani/backend/app/workflow_router.py) no longer echoes unknown events. It returns `code: "unsupported_event"` in an `error` envelope.

3. **Duplicate draft patches are implemented as idempotent changes.**

   Current [session_store.py](C:/ActionVani/backend/app/session_store.py) increments revision/draft revision only for a state/draft change. Duplicate text patches do not invalidate confirmation.

4. **The active AI reasoner is a deterministic mock.**

   [reasoning/mock.py](C:/ActionVani/backend/ai/reasoning/mock.py) returns deterministic mock mappings. [workflow_router.py](C:/ActionVani/backend/app/workflow_router.py) invokes this mock or a fallback. No live Llama/Ollama reasoning implementation is currently active.

5. **The backend has an authoritative confirmation revalidation gate.**

   [workflow_router.py](C:/ActionVani/backend/app/workflow_router.py) and [workflow_orchestrator.py](C:/ActionVani/backend/app/workflow_orchestrator.py) recheck fill and browser validation immediately before consuming a confirmation token.

6. **The Member 1 review screen still contains UI-only behavior.**

   [application_review_screen.dart](C:/ActionVani/mobile_app/lib/ui/screens/application_review_screen.dart) still shows success after the callback returns and does not itself inspect structured backend success/error fields. This is a remaining Member 1 implementation correction.

7. **Local demo references remain nullable.**

   [workflow_orchestrator.py](C:/ActionVani/backend/app/workflow_orchestrator.py) returns `reference: null`; the Flutter code no longer adds a timestamp receipt for that demo result.

---

## 18. Final Source Verification

The following actual files were verified against this contract:

- [session_protocol.py](C:/ActionVani/backend/app/session_protocol.py)
- [session_manager.py](C:/ActionVani/backend/app/session_manager.py)
- [session_store.py](C:/ActionVani/backend/app/session_store.py)
- [session_models.py](C:/ActionVani/backend/app/session_models.py)
- [workflow_router.py](C:/ActionVani/backend/app/workflow_router.py)
- [workflow_orchestrator.py](C:/ActionVani/backend/app/workflow_orchestrator.py)
- [session_models.dart](C:/ActionVani/mobile_app/lib/services/session_models.dart)
- [websocket_client.dart](C:/ActionVani/mobile_app/lib/services/websocket_client.dart)
- [actionvani_service.dart](C:/ActionVani/mobile_app/lib/services/actionvani_service.dart)
- [reasoning/mock.py](C:/ActionVani/backend/ai/reasoning/mock.py)
- [schemas.py](C:/ActionVani/backend/ai/common/schemas.py)
- [application_review_screen.dart](C:/ActionVani/mobile_app/lib/ui/screens/application_review_screen.dart)
- [main_navigation_screen.dart](C:/ActionVani/mobile_app/lib/ui/screens/main_navigation_screen.dart)
- [application_status_screen.dart](C:/ActionVani/mobile_app/lib/ui/screens/application_status_screen.dart)
- [receipts_screen.dart](C:/ActionVani/mobile_app/lib/ui/screens/receipts_screen.dart)

No Python, Dart, AI, UI or existing documentation source was modified.
