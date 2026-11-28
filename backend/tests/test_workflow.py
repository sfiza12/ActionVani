"""Tests for ActionVani Milestone 2: Controlled Workflow Event Dispatch.

Covers:
- Session store confirmation consumption (atomic, single-use, revision safety).
- WorkflowRouter user text submission (optimistic concurrency, credential rejection).
- WorkflowRouter event dispatch and internal proposed events.
- WorkflowOrchestrator browser automation (navigation, extraction, AI mapping, filling, validation, submission).
- End-to-end WebSocket demonstration workflow with user confirmation.
- Submission safety (rejection of duplicate / stale confirmations, no submit without confirmation).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.session_models import SessionStatus, SessionUpdate
from app.session_protocol import SessionEnvelope
from app.session_store import (
    InMemorySessionStore,
    SessionConflictError,
    SessionNotFoundError,
)
from app.websocket import session_manager
from app.workflow_orchestrator import (
    WorkflowOrchestrator,
    close_all_orchestrators,
    close_orchestrator,
    get_or_create_orchestrator,
)
from app.workflow_router import WorkflowRouter

_DEMO_FORM_PATH = Path(__file__).parent.parent / "test_form.html"


def _envelope(
    event: str,
    session_id: str,
    request_id: str = "req-1",
    data: Any = None,
) -> dict[str, Any]:
    return {
        "event": event,
        "session_id": session_id,
        "request_id": request_id,
        "data": {} if data is None else data,
    }


def _start_session(websocket, request_id: str = "start-req") -> dict[str, Any]:
    websocket.send_json(_envelope("session.start", "placeholder-id", request_id, {}))
    return websocket.receive_json()


# ==============================================================================
# 1. SessionStore: consume_pending_confirmation Unit Tests
# ==============================================================================


def test_consume_pending_confirmation_happy_path():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session()
        sid = session.session_id

        # 1. Create a confirmation token
        state_awaiting = await store.create_pending_confirmation(sid, expected_revision=0)
        assert state_awaiting.status == SessionStatus.AWAITING_CONFIRMATION
        assert state_awaiting.pending_confirmation is not None
        cid = state_awaiting.pending_confirmation.confirmation_id
        assert state_awaiting.revision == 1

        # 2. Consume the token
        state_consumed = await store.consume_pending_confirmation(
            sid,
            confirmation_id=cid,
            expected_draft_revision=state_awaiting.draft_revision,
        )
        assert state_consumed.status == SessionStatus.ACTIVE
        assert state_consumed.pending_confirmation is None
        assert state_consumed.revision == 2
        assert state_consumed.draft_revision == 0

    asyncio.run(scenario())


def test_consume_pending_confirmation_rejects_when_not_awaiting():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session()
        with pytest.raises(SessionConflictError, match="not awaiting confirmation"):
            await store.consume_pending_confirmation(
                session.session_id, confirmation_id="any-token"
            )

    asyncio.run(scenario())


def test_consume_pending_confirmation_rejects_wrong_token():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session()
        await store.create_pending_confirmation(session.session_id, expected_revision=0)

        with pytest.raises(SessionConflictError, match="Invalid or missing confirmation token"):
            await store.consume_pending_confirmation(
                session.session_id, confirmation_id="wrong-token"
            )

    asyncio.run(scenario())


def test_consume_pending_confirmation_is_strictly_single_use():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session()
        state = await store.create_pending_confirmation(session.session_id, expected_revision=0)
        cid = state.pending_confirmation.confirmation_id

        # First consumption succeeds
        await store.consume_pending_confirmation(session.session_id, confirmation_id=cid)

        # Second consumption fails
        with pytest.raises(SessionConflictError):
            await store.consume_pending_confirmation(session.session_id, confirmation_id=cid)

    asyncio.run(scenario())


def test_consume_pending_confirmation_rejects_draft_revision_mismatch():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session()
        state = await store.create_pending_confirmation(session.session_id, expected_revision=0)
        cid = state.pending_confirmation.confirmation_id

        with pytest.raises(SessionConflictError, match="different draft revision"):
            await store.consume_pending_confirmation(
                session.session_id,
                confirmation_id=cid,
                expected_draft_revision=999,
            )

    asyncio.run(scenario())


# ==============================================================================
# 2. WorkflowRouter: user.text.submit Tests
# ==============================================================================


def test_router_user_text_submit_single_field_updates_store():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()
        sid = session.session_id

        envelope = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            sid,
            "req-submit-1",
            {"field": "name", "value": "Fiza Salman", "revision": 0},
        ))

        response = await router.handle_envelope(None, envelope)
        assert response["event"] == "user.text.submit_result"
        assert response["data"]["revision"] == 1
        assert response["data"]["draft_revision"] == 1

        updated = await store.get_session(sid)
        assert updated.application_draft == {"name": "Fiza Salman"}

    asyncio.run(scenario())


def test_router_user_text_submit_batch_patch():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()
        sid = session.session_id

        envelope = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            sid,
            "req-batch-1",
            {
                "patch": {"name": "Fiza", "dob": "2006-03-15", "gender": "female"},
                "revision": 0,
            },
        ))

        response = await router.handle_envelope(None, envelope)
        assert response["event"] == "user.text.submit_result"
        assert response["data"]["revision"] == 1

        updated = await store.get_session(sid)
        assert updated.application_draft == {
            "name": "Fiza",
            "dob": "2006-03-15",
            "gender": "female",
        }

    asyncio.run(scenario())


def test_router_duplicate_draft_patch_is_idempotent():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session(application_draft={"name": "Fiza"})

        envelope = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-duplicate",
            {"patch": {"name": "Fiza"}, "revision": 0},
        ))

        response = await router.handle_envelope(None, envelope)
        assert response["data"]["revision"] == 0
        assert response["data"]["draft_revision"] == 0
        assert response["data"]["draft_changed"] is False
        assert response["data"]["idempotent"] is True

    asyncio.run(scenario())


def test_router_repeated_draft_changes_use_latest_revision():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()

        first = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-first",
            {"patch": {"name": "Fiza"}, "revision": 0},
        ))
        first_response = await router.handle_envelope(None, first)
        assert first_response["data"]["revision"] == 1
        assert first_response["data"]["draft_revision"] == 1

        second = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-second",
            {"patch": {"dob": "2006-03-15"}, "revision": 1},
        ))
        second_response = await router.handle_envelope(None, second)
        assert second_response["data"]["revision"] == 2
        assert second_response["data"]["draft_revision"] == 2

        stale = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-stale",
            {"patch": {"agreement": True}, "revision": 1},
        ))
        stale_response = await router.handle_envelope(None, stale)
        assert stale_response["data"]["code"] == "stale_revision"

    asyncio.run(scenario())


def test_confirmation_is_bound_to_latest_accepted_draft_revision():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()

        first = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-name",
            {"patch": {"name": "Fiza"}, "revision": 0},
        ))
        await router.handle_envelope(None, first)

        second = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-dob",
            {"patch": {"dob": "2006-03-15"}, "revision": 1},
        ))
        await router.handle_envelope(None, second)

        awaiting = await store.create_pending_confirmation(
            session.session_id,
            expected_revision=2,
        )
        confirmation_id = awaiting.pending_confirmation.confirmation_id

        consumed = await store.consume_pending_confirmation(
            session.session_id,
            confirmation_id=confirmation_id,
            expected_draft_revision=awaiting.draft_revision,
        )
        assert consumed.draft_revision == 2
        assert consumed.pending_confirmation is None

        with pytest.raises(SessionConflictError):
            await store.consume_pending_confirmation(
                session.session_id,
                confirmation_id=confirmation_id,
                expected_draft_revision=2,
            )

    asyncio.run(scenario())


def test_router_user_text_submit_rejects_missing_revision():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()

        envelope = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-no-rev",
            {"field": "name", "value": "Fiza"},  # missing 'revision'
        ))

        response = await router.handle_envelope(None, envelope)
        assert response["event"] == "error"
        assert response["data"]["code"] == "missing_revision"

    asyncio.run(scenario())


def test_router_user_text_submit_rejects_stale_revision():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()

        envelope = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-stale",
            {"field": "name", "value": "Fiza", "revision": 42},  # current is 0
        ))

        response = await router.handle_envelope(None, envelope)
        assert response["event"] == "error"
        assert response["data"]["code"] == "stale_revision"

    asyncio.run(scenario())


def test_router_user_text_submit_rejects_credential_keys():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()

        envelope = SessionEnvelope.model_validate(_envelope(
            "user.text.submit",
            session.session_id,
            "req-pw",
            {"field": "password", "value": "supersecret", "revision": 0},
        ))

        response = await router.handle_envelope(None, envelope)
        assert response["event"] == "error"
        assert response["data"]["code"] == "invalid_draft"

    asyncio.run(scenario())


# ==============================================================================
# 3. WorkflowOrchestrator: Browser Automation Unit Tests
# ==============================================================================


def test_orchestrator_lifecycle_and_form_workflow():
    async def scenario():
        orch = WorkflowOrchestrator("test-orch-session", demo_mode=True, headless=True)
        try:
            # 1. Navigate to demo form
            nav_res = await orch.navigate(_DEMO_FORM_PATH.as_uri())
            assert nav_res["success"] is True
            assert "ActionVani Test Form" in (nav_res["title"] or "")

            # 2. Extract fields
            ext_res = await orch.extract()
            assert ext_res["success"] is True
            assert ext_res["field_count"] >= 4
            field_names = [f.get("name") for f in ext_res["fields"]]
            assert "name" in field_names
            assert "dob" in field_names
            assert "gender" in field_names
            assert "agreement" in field_names

            # 3. AI mapping
            from app.workflow_router import _DemoResponseSchema, _make_fallback_reasoning

            citizen_data = {
                "name": "Fiza Salman",
                "dob": "2006-03-15",
                "gender": "female",
                "agreement": True,
            }
            reasoning_fn = _make_fallback_reasoning(citizen_data)
            ai_res = await orch.ai_map(citizen_data, reasoning_fn, response_model=_DemoResponseSchema)
            assert ai_res["status"] in ("ok", "partial")
            assert "name" in ai_res["values"]

            # 4. Fill form
            fill_res = await orch.fill(ai_res["values"])
            assert fill_res["success"] is True

            # 5. Validate form
            val_res = await orch.validate(ai_res["values"])
            assert val_res["required_valid"] is True
            assert val_res["native_valid"] is True

            # 6. Submit (simulate confirmed submission)
            sub_res = await orch.submit()
            assert sub_res["success"] is True
            assert sub_res["outcome"] == "submitted"
            assert "Registration submitted successfully!" in sub_res["portal_message"]
            assert sub_res["reference"] is None
        finally:
            await orch.shutdown()

    asyncio.run(scenario())


def test_orchestrator_shutdown_is_idempotent():
    async def scenario():
        orch = WorkflowOrchestrator("test-shutdown-session", demo_mode=True, headless=True)
        await orch.navigate(_DEMO_FORM_PATH.as_uri())
        # Call shutdown twice; must not raise
        await orch.shutdown()
        await orch.shutdown()

    asyncio.run(scenario())


def test_orchestrator_rejects_submission_outside_demo_mode():
    async def scenario():
        orch = WorkflowOrchestrator("test-live-session", demo_mode=False, headless=True)
        result = await orch.submit()
        assert result["success"] is False
        assert result["error_code"] == "submission_not_supported"
        assert "reference" not in result
        await orch.shutdown()

    asyncio.run(scenario())


def test_demo_submission_permission_is_bound_to_exact_approved_url():
    assert WorkflowOrchestrator._is_approved_demo_url(_DEMO_FORM_PATH.resolve().as_uri())
    assert not WorkflowOrchestrator._is_approved_demo_url(
        "https://services.india.gov.in/application"
    )
    assert not WorkflowOrchestrator._is_approved_demo_url(
        "http://127.0.0.1:8000/not-the-demo-form"
    )

    async def scenario():
        orch = WorkflowOrchestrator("test-unapproved-demo-session", demo_mode=True)
        result = await orch.submit()
        assert result["success"] is False
        assert result["error_code"] == "submission_not_supported"
        assert "reference" not in result
        await orch.shutdown()

    asyncio.run(scenario())


def test_application_shutdown_closes_all_active_browser_resources():
    async def scenario():
        orch = get_or_create_orchestrator(
            "test-lifespan-shutdown",
            demo_mode=True,
            headless=True,
        )
        nav = await orch.navigate(_DEMO_FORM_PATH.as_uri())
        assert nav["success"] is True
        from app.workflow_orchestrator import _ACTIVE_ORCHESTRATORS

        await close_all_orchestrators()

        assert "test-lifespan-shutdown" not in _ACTIVE_ORCHESTRATORS
        assert orch._browser_manager is None
        assert orch._page is None
        assert orch._shutdown_done is True

    asyncio.run(scenario())


def test_form_fill_ready_for_review_requires_successful_browser_validation(monkeypatch):
    async def scenario(validate_valid: bool):
        store = InMemorySessionStore()
        session = await store.create_session(
            application_draft={"name": "Fiza", "agreement": True}
        )

        class FakeOrchestrator:
            async def ai_map(self, **kwargs):
                return {
                    "status": "ok",
                    "ready_for_review": True,
                    "values": {"name": "Fiza", "agreement": True},
                    "issues": [],
                }

            async def fill(self, values):
                return {
                    "success": True,
                    "results": [
                        {"field": "name", "status": "filled", "verified": True},
                        {"field": "agreement", "status": "filled", "verified": True},
                    ],
                }

            async def validate(self, values):
                return {
                    "valid": validate_valid,
                    "native_valid": validate_valid,
                    "required_valid": validate_valid,
                }

        import app.workflow_router as workflow_router_module

        monkeypatch.setattr(
            workflow_router_module,
            "_MEMBER4_AI_AVAILABLE",
            False,
        )
        monkeypatch.setattr(
            workflow_router_module,
            "get_or_create_orchestrator",
            lambda *args, **kwargs: FakeOrchestrator(),
        )

        router = WorkflowRouter(store)
        envelope = SessionEnvelope.model_validate(_envelope(
            "form.fill",
            session.session_id,
            "req-fill",
            {},
        ))
        response = await router.handle_envelope(None, envelope)
        return response

    import asyncio

    successful = asyncio.run(scenario(True))
    assert successful["data"]["ready_for_review"] is True
    assert successful["data"]["validation_ok"] is True
    assert "confirmation_id" in successful["data"]

    failed = asyncio.run(scenario(False))
    assert failed["data"]["ready_for_review"] is False
    assert failed["data"]["validation_ok"] is False
    assert "confirmation_id" not in failed["data"]


def test_missing_confirmation_id_is_rejected_before_confirmation():
    async def scenario():
        store = InMemorySessionStore()
        router = WorkflowRouter(store)
        session = await store.create_session()

        envelope = SessionEnvelope.model_validate(_envelope(
            "user.confirm",
            session.session_id,
            "req-missing-confirmation",
            {},
        ))
        response = await router.handle_envelope(None, envelope)
        assert response["event"] == "error"
        assert response["data"]["code"] == "invalid_payload"

    asyncio.run(scenario())


def test_confirmation_rejects_ai_ready_but_browser_not_ready(monkeypatch):
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Fiza"})
        awaiting = await store.create_pending_confirmation(
            session.session_id,
            expected_revision=0,
        )
        confirmation_id = awaiting.pending_confirmation.confirmation_id

        class ContradictoryOrchestrator:
            async def ready_for_submission(self):
                return {
                    "ready": False,
                    "reason": "Browser validation is not complete.",
                    "validation": {
                        "valid": False,
                        "native_valid": True,
                        "required_valid": False,
                        "values_match_requested": False,
                    },
                }

        import app.workflow_router as workflow_router_module

        monkeypatch.setattr(
            workflow_router_module,
            "get_or_create_orchestrator",
            lambda *args, **kwargs: ContradictoryOrchestrator(),
        )

        router = WorkflowRouter(store)
        envelope = SessionEnvelope.model_validate(_envelope(
            "user.confirm",
            session.session_id,
            "req-ai-ready-browser-not-ready",
            {
                "confirmation_id": confirmation_id,
                "expected_draft_revision": awaiting.draft_revision,
            },
        ))
        response = await router.handle_envelope(None, envelope)
        assert response["event"] == "error"
        assert response["data"]["code"] == "not_ready_for_confirmation"

        current = await store.get_session(session.session_id)
        assert current is not None
        assert current.status == SessionStatus.AWAITING_CONFIRMATION
        assert current.pending_confirmation is not None

    asyncio.run(scenario())


def test_confirmation_after_draft_modification_invalidates_previous_token():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Fiza"})
        awaiting = await store.create_pending_confirmation(
            session.session_id,
            expected_revision=0,
        )
        confirmation_id = awaiting.pending_confirmation.confirmation_id

        modified = await store.update_session(
            session.session_id,
            SessionUpdate(application_draft_patch={"name": "Fiza Updated"}),
            expected_revision=awaiting.revision,
        )
        assert modified.status == SessionStatus.ACTIVE
        assert modified.pending_confirmation is None

        with pytest.raises(SessionConflictError):
            await store.consume_pending_confirmation(
                session.session_id,
                confirmation_id=confirmation_id,
                expected_draft_revision=modified.draft_revision,
            )

    asyncio.run(scenario())


def test_submission_failure_consumes_token_and_blocks_replay(monkeypatch):
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Fiza"})
        awaiting = await store.create_pending_confirmation(
            session.session_id,
            expected_revision=0,
        )
        confirmation_id = awaiting.pending_confirmation.confirmation_id

        class FailedSubmissionOrchestrator:
            async def ready_for_submission(self):
                return {
                    "ready": True,
                    "reason": None,
                    "validation": {"valid": True},
                }

            async def submit(self):
                return {
                    "success": False,
                    "error_code": "submission_not_confirmed",
                    "error": "The form did not confirm a completed submission.",
                }

        import app.workflow_router as workflow_router_module

        monkeypatch.setattr(
            workflow_router_module,
            "get_or_create_orchestrator",
            lambda *args, **kwargs: FailedSubmissionOrchestrator(),
        )

        router = WorkflowRouter(store)
        envelope = SessionEnvelope.model_validate(_envelope(
            "user.confirm",
            session.session_id,
            "req-confirm-failure",
            {"confirmation_id": confirmation_id},
        ))
        response = await router.handle_envelope(None, envelope)

        assert response["event"] == "error"
        assert response["data"]["code"] == "submission_not_confirmed"
        assert response["data"]["retry_allowed"] is False
        assert response["data"]["replay_allowed"] is False
        assert response["data"]["retry_action"] == "form.fill"

        replay = SessionEnvelope.model_validate(_envelope(
            "user.confirm",
            session.session_id,
            "req-confirm-replay",
            {"confirmation_id": confirmation_id},
        ))
        replay_response = await router.handle_envelope(None, replay)
        assert replay_response["data"]["code"] == "invalid_confirmation"

        current = await store.get_session(session.session_id)
        assert current is not None
        assert current.pending_confirmation is None
        assert current.status == SessionStatus.ACTIVE

    asyncio.run(scenario())


# ==============================================================================
# 4. End-to-End WebSocket Demonstration Workflow
# ==============================================================================


def test_websocket_end_to_end_demonstration_workflow(monkeypatch):
    """Full demonstration sequence:
    1. Connect WebSocket.
    2. Start session (session.start -> session.ready).
    3. Submit citizen info (user.text.submit -> user.text.submit_result).
    4. Navigate to demonstration portal (form.navigate -> form.navigate_result).
    5. Extract form metadata (form.extract -> form.extract_result).
    6. Fill form with AI reasoning & validate (form.fill -> form.fill_result + confirmation_id).
    7. User confirms submission (user.confirm -> form.confirm_result with receipt reference).
    8. Attempt re-submitting with consumed token is rejected.
    """
    store = InMemorySessionStore()
    monkeypatch.setattr(session_manager, "session_store", store)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            # Step 1: Start session
            ws.send_json(_envelope("session.start", "client-temp", "req-start"))
            ready = ws.receive_json()
            assert ready["event"] == "session.ready"
            sid = ready["session_id"]

            # Step 2: Submit citizen information
            ws.send_json(_envelope(
                "user.text.submit",
                sid,
                "req-info",
                {
                    "patch": {
                        "name": "Fiza Salman",
                        "dob": "2006-03-15",
                        "gender": "female",
                        "agreement": True,
                    },
                    "revision": 0,
                },
            ))
            info_res = ws.receive_json()
            assert info_res["event"] == "user.text.submit_result"
            assert info_res["data"]["revision"] == 1

            # Step 3: Navigate to demo portal
            ws.send_json(_envelope(
                "form.navigate",
                sid,
                "req-nav",
                {"url": _DEMO_FORM_PATH.as_uri()},
            ))
            nav_res = ws.receive_json()
            assert nav_res["event"] == "form.navigate_result"
            assert nav_res["data"]["success"] is True

            # Step 4: Extract form controls
            ws.send_json(_envelope("form.extract", sid, "req-ext"))
            ext_res = ws.receive_json()
            assert ext_res["event"] == "form.extract_result"
            assert ext_res["data"]["field_count"] >= 4

            # Step 5: Fill form with AI suggestions & prepare confirmation
            ws.send_json(_envelope("form.fill", sid, "req-fill", {}))
            fill_res = ws.receive_json()
            assert fill_res["event"] == "form.fill_result"
            assert fill_res["data"]["fill_success"] is True
            assert "confirmation_id" in fill_res["data"]
            cid = fill_res["data"]["confirmation_id"]
            assert cid is not None

            # Step 6: Attempt invalid confirmation token
            ws.send_json(_envelope(
                "user.confirm",
                sid,
                "req-bad-confirm",
                {"confirmation_id": "invalid-token-123"},
            ))
            bad_confirm_res = ws.receive_json()
            assert bad_confirm_res["event"] == "error"
            assert bad_confirm_res["data"]["code"] == "invalid_confirmation"

            # Step 7: Confirm with valid token -> Submits form
            ws.send_json(_envelope(
                "user.confirm",
                sid,
                "req-confirm",
                {"confirmation_id": cid},
            ))
            confirm_res = ws.receive_json()
            assert confirm_res["event"] == "form.confirm_result"
            assert confirm_res["data"]["outcome"] == "submitted"
            assert "Registration submitted successfully!" in confirm_res["data"]["portal_message"]
            assert confirm_res["data"]["reference"] is None
            assert "DEMONSTRATION ONLY" in confirm_res["data"]["note"]

            # Step 8: Duplicate confirmation attempt is rejected
            ws.send_json(_envelope(
                "user.confirm",
                sid,
                "req-dup-confirm",
                {"confirmation_id": cid},
            ))
            dup_res = ws.receive_json()
            assert dup_res["event"] == "error"
            assert dup_res["data"]["code"] == "invalid_confirmation"
