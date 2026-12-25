"""Tests for the /ws/session lifecycle and four-key envelope protocol."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.session_store import InMemorySessionStore
from app.websocket import session_manager


class _TrackingStore(InMemorySessionStore):
    def __init__(self) -> None:
        super().__init__()
        self.created_for_test: dict[str, Any] = {}
        self.deleted_for_test: set[str] = set()

    async def create_session(self, **kwargs):
        state = await super().create_session(**kwargs)
        self.created_for_test[state.session_id] = state
        return state

    async def delete_session(self, session_id: str) -> bool:
        self.deleted_for_test.add(session_id)
        return await super().delete_session(session_id)


@pytest.fixture
def websocket_client(monkeypatch: pytest.MonkeyPatch):
    store = _TrackingStore()
    monkeypatch.setattr(session_manager, "session_store", store)
    with TestClient(app) as client:
        yield client, store


def _envelope(
    event: str,
    session_id: str,
    request_id: str = "request-1",
    data: Any = None,
) -> dict[str, Any]:
    return {
        "event": event,
        "session_id": session_id,
        "request_id": request_id,
        "data": {} if data is None else data,
    }


def _start_session(websocket, request_id: str = "start-request") -> dict[str, Any]:
    websocket.send_json(
        _envelope("session.start", "client-placeholder", request_id, {})
    )
    return websocket.receive_json()


def test_session_start_returns_generated_id_and_binds_connection(websocket_client):
    client, store = websocket_client
    with client.websocket_connect("/ws/session") as websocket:
        ready = _start_session(websocket)
        assert ready == {
            "event": "session.ready",
            "session_id": ready["session_id"],
            "request_id": "start-request",
            "data": {
                "status": "active",
                "workflow_step": "created",
                "revision": 0,
                "draft_revision": 0,
            },
        }
        assert ready["session_id"] != "client-placeholder"

        follow_up = _envelope(
            "application.status",
            ready["session_id"],
            "follow-up-1",
            {"message": "hello", "items": [1, True, None]},
        )
        websocket.send_json(follow_up)
        unexpected = websocket.receive_json()
        assert unexpected["event"] == "error"
        assert unexpected["data"]["code"] == "unsupported_event"

    # The start payload is not persisted as application data.
    session = store.created_for_test[ready["session_id"]]
    assert session.application_draft == {}


def test_client_text_test_returns_ack_without_storing_message(websocket_client):
    client, store = websocket_client
    message = "Hello ActionVaani, testing backend connection."
    with client.websocket_connect("/ws/session") as websocket:
        ready = _start_session(websocket)
        request = _envelope(
            "client.text.test",
            ready["session_id"],
            "text-test-1",
            {"text": message},
        )
        websocket.send_json(request)
        response = websocket.receive_json()

    assert response == {
        "event": "client.text.test_result",
        "session_id": ready["session_id"],
        "request_id": "text-test-1",
        "data": {"message": "Message received successfully by ActionVani backend."},
    }
    assert store.created_for_test[ready["session_id"]].application_draft == {}


@pytest.mark.parametrize("data", [None, {}, {"text": "  "}, {"text": "x" * 501}])
def test_client_text_test_rejects_invalid_payload(websocket_client, data):
    client, _ = websocket_client
    with client.websocket_connect("/ws/session") as websocket:
        ready = _start_session(websocket)
        websocket.send_json(
            _envelope("client.text.test", ready["session_id"], "bad-text", data)
        )
        response = websocket.receive_json()

    assert response["event"] == "error"
    assert response["request_id"] == "bad-text"
    assert response["data"]["code"] == "invalid_payload"


def test_multiple_websocket_connections_have_independent_sessions(websocket_client):
    client, _ = websocket_client
    with client.websocket_connect("/ws/session") as first, client.websocket_connect(
        "/ws/session"
    ) as second:
        first_ready = _start_session(first, "start-first")
        second_ready = _start_session(second, "start-second")
        first_id = first_ready["session_id"]
        second_id = second_ready["session_id"]
        assert first_id != second_id

        first_message = _envelope("application.status", first_id, "first", {"owner": "first"})
        second_message = _envelope("application.status", second_id, "second", {"owner": "second"})
        first.send_json(first_message)
        second.send_json(second_message)
        first_error = first.receive_json()
        second_error = second.receive_json()
        assert first_error["event"] == "error"
        assert first_error["data"]["code"] == "unsupported_event"
        assert second_error["event"] == "error"
        assert second_error["data"]["code"] == "unsupported_event"


@pytest.mark.parametrize(
    "raw_message",
    [
        "{not-json",
        '{"event":"application.status","session_id":"s1","request_id":"r1"}',
        '{"event":"application.status","session_id":"s1","request_id":"r1","data":null,"extra":true}',
        '{"event":"  ","session_id":"s1","request_id":"r1","data":null}',
        '{"event":"application.status","session_id":"s1","request_id":"r1","data":NaN}',
    ],
    ids=["malformed-json", "missing-data", "unexpected-field", "blank-event", "non-finite-json"],
)
def test_malformed_message_closes_connection_safely(websocket_client, raw_message: str):
    client, _ = websocket_client
    with client.websocket_connect("/ws/session") as websocket:
        _start_session(websocket)
        websocket.send_text(raw_message)
        with pytest.raises(WebSocketDisconnect) as error:
            websocket.receive_json()

    assert error.value.code == 1008


def test_connection_rejects_message_before_session_start(websocket_client):
    client, _ = websocket_client
    with client.websocket_connect("/ws/session") as websocket:
        websocket.send_json(_envelope("application.status", "unknown-session"))
        with pytest.raises(WebSocketDisconnect) as error:
            websocket.receive_json()

    assert error.value.code == 1008


@pytest.mark.parametrize("event", ["session.start", "session.ready"])
def test_connection_rejects_invalid_post_start_event(websocket_client, event: str):
    client, _ = websocket_client
    with client.websocket_connect("/ws/session") as websocket:
        ready = _start_session(websocket)
        websocket.send_json(_envelope(event, ready["session_id"]))
        with pytest.raises(WebSocketDisconnect) as error:
            websocket.receive_json()

    assert error.value.code == 1008


def test_connection_rejects_mismatched_session_id(websocket_client):
    client, _ = websocket_client
    with client.websocket_connect("/ws/session") as websocket:
        _start_session(websocket)
        websocket.send_json(_envelope("application.status", "not-associated"))
        with pytest.raises(WebSocketDisconnect) as error:
            websocket.receive_json()

    assert error.value.code == 1008


def test_disconnect_preserves_session_and_ignores_start_data(websocket_client):
    client, store = websocket_client
    with client.websocket_connect("/ws/session") as websocket:
        websocket.send_json(
            _envelope(
                "session.start",
                "untrusted-client-id",
                "start-request",
                {"password": "must-not-be-stored"},
            )
        )
        ready = websocket.receive_json()

    session_id = ready["session_id"]
    assert session_id != "untrusted-client-id"
    assert "must-not-be-stored" not in json.dumps(ready)
    assert store.created_for_test[session_id].application_draft == {}
    assert session_id not in store.deleted_for_test


def test_expired_session_is_rejected_on_follow_up_message(monkeypatch: pytest.MonkeyPatch):
    current_time = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    store = InMemorySessionStore(
        idle_timeout=timedelta(minutes=5), clock=lambda: current_time[0]
    )
    monkeypatch.setattr(session_manager, "session_store", store)
    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as websocket:
            ready = _start_session(websocket)
            current_time[0] += timedelta(minutes=6)
            websocket.send_json(
                _envelope("application.status", ready["session_id"])
            )
            with pytest.raises(WebSocketDisconnect) as error:
                websocket.receive_json()

    assert error.value.code == 1008
