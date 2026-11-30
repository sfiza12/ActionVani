"""Tests for the standalone in-memory session store."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.session_models import SessionStatus, SessionUpdate
from app.session_store import (
    DEFAULT_IDLE_TIMEOUT,
    InMemorySessionStore,
    SessionConflictError,
    SessionNotFoundError,
)


class FakeClock:
    def __init__(self) -> None:
        self.current = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, duration: timedelta) -> None:
        self.current += duration


def test_session_ids_are_unique_server_generated_and_not_caller_supplied():
    async def scenario():
        store = InMemorySessionStore()
        with pytest.raises(TypeError):
            store.create_session(session_id="caller-selected")

        sessions = await asyncio.gather(*(store.create_session() for _ in range(12)))
        ids = [session.session_id for session in sessions]
        assert len(set(ids)) == len(ids)
        assert all(len(session_id) >= 32 for session_id in ids)

    asyncio.run(scenario())


def test_session_creation_and_retrieval_return_independent_copies():
    async def scenario():
        clock = FakeClock()
        store = InMemorySessionStore(clock=clock)
        source_draft = {"profile": {"city": "Delhi"}}
        created = await store.create_session(
            workflow_step="collecting",
            application_draft=source_draft,
        )

        assert created.status == SessionStatus.ACTIVE
        assert created.created_at == clock.current
        assert created.last_activity_at == clock.current
        assert created.expires_at == clock.current + DEFAULT_IDLE_TIMEOUT

        source_draft["profile"]["city"] = "Changed from input"
        created.application_draft["profile"]["city"] = "Changed outside store"
        retrieved = await store.get_session(created.session_id)
        assert retrieved is not None
        assert retrieved.application_draft == {"profile": {"city": "Delhi"}}
        retrieved.application_draft["profile"]["city"] = "Changed again"
        reread = await store.get_session(created.session_id)
        assert reread is not None
        assert reread.application_draft == {"profile": {"city": "Delhi"}}

    asyncio.run(scenario())


def test_sessions_are_isolated_from_each_other():
    async def scenario():
        store = InMemorySessionStore()
        first = await store.create_session(application_draft={"city": "Delhi"})
        second = await store.create_session(application_draft={"city": "Pune"})

        await store.update_session(
            first.session_id,
            SessionUpdate(application_draft_patch={"city": "Jaipur"}),
            expected_revision=0,
        )

        updated_first = await store.get_session(first.session_id)
        unchanged_second = await store.get_session(second.session_id)
        assert updated_first is not None and updated_first.application_draft["city"] == "Jaipur"
        assert unchanged_second is not None and unchanged_second.application_draft["city"] == "Pune"

    asyncio.run(scenario())


def test_partial_update_preserves_other_fields_and_advances_revisions():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(
            workflow_step="collecting",
            application_draft={"name": "Example", "city": "Delhi"},
        )

        updated = await store.update_session(
            session.session_id,
            SessionUpdate(
                workflow_step="review",
                application_draft_patch={"city": "Jaipur"},
            ),
            expected_revision=0,
        )

        assert updated.workflow_step == "review"
        assert updated.application_draft == {"name": "Example", "city": "Jaipur"}
        assert updated.revision == 1
        assert updated.draft_revision == 1

    asyncio.run(scenario())


def test_stale_revision_cannot_overwrite_newer_session_data():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"city": "Delhi"})
        await store.update_session(
            session.session_id,
            SessionUpdate(application_draft_patch={"city": "Jaipur"}),
            expected_revision=0,
        )

        with pytest.raises(SessionConflictError):
            await store.update_session(
                session.session_id,
                SessionUpdate(application_draft_patch={"city": "Mumbai"}),
                expected_revision=0,
            )

        current = await store.get_session(session.session_id)
        assert current is not None
        assert current.application_draft["city"] == "Jaipur"
        assert current.revision == 1

    asyncio.run(scenario())


def test_duplicate_draft_patch_is_idempotent():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Fiza"})

        repeated = await store.update_session(
            session.session_id,
            SessionUpdate(application_draft_patch={"name": "Fiza"}),
            expected_revision=0,
        )

        assert repeated.application_draft == {"name": "Fiza"}
        assert repeated.revision == 0
        assert repeated.draft_revision == 0

    asyncio.run(scenario())


def test_repeated_changed_drafts_return_latest_revisions():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Fiza"})

        second = await store.update_session(
            session.session_id,
            SessionUpdate(application_draft_patch={"dob": "2006-03-15"}),
            expected_revision=0,
        )
        assert second.revision == 1
        assert second.draft_revision == 1

        third = await store.update_session(
            session.session_id,
            SessionUpdate(application_draft_patch={"gender": "female"}),
            expected_revision=second.revision,
        )
        assert third.revision == 2
        assert third.draft_revision == 2

        with pytest.raises(SessionConflictError):
            await store.update_session(
                session.session_id,
                SessionUpdate(application_draft_patch={"agreement": True}),
                expected_revision=second.revision,
            )

    asyncio.run(scenario())


def test_deletion_removes_session_and_is_idempotent():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session()

        assert await store.delete_session(session.session_id) is True
        assert await store.get_session(session.session_id) is None
        assert await store.delete_session(session.session_id) is False

    asyncio.run(scenario())


def test_expiry_uses_injected_clock_and_cleanup_removes_idle_sessions():
    async def scenario():
        clock = FakeClock()
        store = InMemorySessionStore(
            idle_timeout=timedelta(minutes=5),
            clock=clock,
        )
        expires_by_read = await store.create_session()
        expires_by_cleanup = await store.create_session()

        clock.advance(timedelta(minutes=4))
        refreshed = await store.get_session(expires_by_read.session_id)
        assert refreshed is not None
        assert refreshed.expires_at == clock.current + timedelta(minutes=5)

        clock.advance(timedelta(minutes=5, seconds=1))
        assert await store.get_session(expires_by_read.session_id) is None
        assert await store.cleanup_expired() == 1
        assert await store.get_session(expires_by_cleanup.session_id) is None

    asyncio.run(scenario())


def test_session_ids_snapshot_isolated_and_active_only():
    async def scenario():
        clock = FakeClock()
        store = InMemorySessionStore(
            idle_timeout=timedelta(minutes=5),
            clock=clock,
        )
        first = await store.create_session()
        second = await store.create_session()

        assert await store.session_ids() == {
            first.session_id,
            second.session_id,
        }

        clock.advance(timedelta(minutes=6))
        await store.cleanup_expired()
        assert await store.session_ids() == set()

    asyncio.run(scenario())


def test_concurrent_updates_are_serialized_and_stale_writer_conflicts():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"left": 0, "right": 0})

        async def update(key: str, value: int):
            try:
                return await store.update_session(
                    session.session_id,
                    SessionUpdate(application_draft_patch={key: value}),
                    expected_revision=0,
                )
            except SessionConflictError as error:
                return error

        results = await asyncio.gather(update("left", 1), update("right", 1))
        successes = [result for result in results if not isinstance(result, Exception)]
        conflicts = [result for result in results if isinstance(result, SessionConflictError)]
        current = await store.get_session(session.session_id)

        assert len(successes) == 1
        assert len(conflicts) == 1
        assert current is not None
        assert current.revision == 1
        assert sum(current.application_draft.values()) == 1

    asyncio.run(scenario())


def test_draft_change_invalidates_confirmation_for_previous_draft_revision():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Example"})
        waiting = await store.create_pending_confirmation(
            session.session_id,
            expected_revision=0,
        )

        assert waiting.status == SessionStatus.AWAITING_CONFIRMATION
        assert waiting.pending_confirmation is not None
        assert waiting.pending_confirmation.draft_revision == waiting.draft_revision

        updated = await store.update_session(
            session.session_id,
            SessionUpdate(application_draft_patch={"name": "Updated example"}),
            expected_revision=waiting.revision,
        )

        assert updated.draft_revision == waiting.draft_revision + 1
        assert updated.pending_confirmation is None
        assert updated.status == SessionStatus.ACTIVE

    asyncio.run(scenario())


def test_submission_authorization_is_bound_to_session_revision_and_single_use():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Example"})
        waiting = await store.create_pending_confirmation(
            session.session_id, expected_revision=session.revision
        )
        _state, authorization = await store.consume_pending_confirmation_for_submission(
            session.session_id,
            confirmation_id=waiting.pending_confirmation.confirmation_id,
            expected_draft_revision=session.draft_revision,
        )

        assert authorization.consume("another-session", session.draft_revision) is False
        assert authorization.consume(session.session_id, session.draft_revision) is True
        assert authorization.consume(session.session_id, session.draft_revision) is False

    asyncio.run(scenario())


def test_submission_authorization_is_revoked_by_draft_or_status_change():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session(application_draft={"name": "Example"})
        waiting = await store.create_pending_confirmation(
            session.session_id, expected_revision=session.revision
        )
        consumed, authorization = await store.consume_pending_confirmation_for_submission(
            session.session_id,
            confirmation_id=waiting.pending_confirmation.confirmation_id,
        )
        updated = await store.update_session(
            session.session_id,
            SessionUpdate(application_draft_patch={"name": "Changed"}),
            expected_revision=consumed.revision,
        )
        assert updated.draft_revision == session.draft_revision + 1
        assert authorization.consume(session.session_id, updated.draft_revision) is False

        # A distinct authorization is also revoked by any later workflow state change.
        waiting = await store.create_pending_confirmation(
            session.session_id, expected_revision=updated.revision
        )
        consumed, second_authorization = await store.consume_pending_confirmation_for_submission(
            session.session_id,
            confirmation_id=waiting.pending_confirmation.confirmation_id,
        )
        await store.update_session(
            session.session_id,
            SessionUpdate(status=SessionStatus.CANCELLED),
            expected_revision=consumed.revision,
        )
        assert second_authorization.consume(session.session_id, updated.draft_revision) is False

    asyncio.run(scenario())


def test_submission_authorization_expires_with_its_session():
    async def scenario():
        clock = FakeClock()
        store = InMemorySessionStore(idle_timeout=timedelta(seconds=30), clock=clock)
        session = await store.create_session()
        waiting = await store.create_pending_confirmation(
            session.session_id, expected_revision=session.revision
        )
        _state, authorization = await store.consume_pending_confirmation_for_submission(
            session.session_id,
            confirmation_id=waiting.pending_confirmation.confirmation_id,
        )
        clock.advance(timedelta(seconds=31))
        assert authorization.consume(session.session_id, session.draft_revision) is False

    asyncio.run(scenario())


def test_deleting_session_revokes_outstanding_submission_authorization():
    async def scenario():
        store = InMemorySessionStore()
        session = await store.create_session()
        waiting = await store.create_pending_confirmation(
            session.session_id, expected_revision=session.revision
        )
        _state, authorization = await store.consume_pending_confirmation_for_submission(
            session.session_id,
            confirmation_id=waiting.pending_confirmation.confirmation_id,
        )
        assert await store.delete_session(session.session_id) is True
        assert authorization.consume(session.session_id, session.draft_revision) is False

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "credential_key",
    [
        "password",
        "otp",
        "pin",
        "access_token",
        "authSecret",
        "api_key",
        "private_key",
        "passcode",
        "totp",
    ],
)
def test_application_draft_rejects_credential_fields_recursively(credential_key: str):
    async def scenario():
        store = InMemorySessionStore()
        with pytest.raises(ValueError, match="cannot contain credentials"):
            await store.create_session(
                application_draft={"nested": {credential_key: "not stored"}}
            )

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "misleading_value",
    [
        "Authorization: Bearer synthetic-secret-token-123456789",
        "OTP: 839214",
        "Password: synthetic-secret-value",
        "API key=synthetic-key-value",
        "session token: synthetic-session-secret",
        "CAPTCHA response: synthetic-captcha-value",
        "cookie: session=synthetic-session-secret",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.signaturevalue123",
        "-----BEGIN PRIVATE KEY-----",
    ],
)
def test_application_draft_rejects_recognized_secrets_under_generic_keys(misleading_value):
    with pytest.raises(ValueError, match="cannot contain credential-like values"):
        from app.session_models import validate_application_draft

        validate_application_draft({"notes": misleading_value})


def test_expired_or_unknown_session_cannot_be_updated():
    async def scenario():
        clock = FakeClock()
        store = InMemorySessionStore(idle_timeout=timedelta(minutes=1), clock=clock)
        session = await store.create_session()
        clock.advance(timedelta(minutes=1))

        with pytest.raises(SessionNotFoundError):
            await store.update_session(
                session.session_id,
                SessionUpdate(workflow_step="review"),
                expected_revision=0,
            )
        assert await store.get_session(session.session_id) is None

    asyncio.run(scenario())
