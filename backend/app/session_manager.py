"""Session-aware handling of individual ActionVani WebSocket connections."""

import json
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.session_protocol import SessionEnvelope
from app.session_store import InMemorySessionStore


def _reject_non_json_constant(value: str) -> None:
    """Reject JavaScript-style NaN/Infinity tokens, which are not JSON values."""
    raise ValueError(f"Invalid JSON constant: {value}")


class SessionManager:
    """Bind each connection to one stored session and delegate to the workflow router.

    Session state survives a socket disconnect and expires through the store's
    normal idle-timeout behavior.
    """

    def __init__(
        self,
        session_store: InMemorySessionStore | None = None,
        workflow_router: Any | None = None,
    ) -> None:
        self.session_store = session_store or InMemorySessionStore()
        self._custom_router = workflow_router
        self._router_cache: tuple[InMemorySessionStore, Any] | None = None

    @property
    def workflow_router(self) -> Any:
        if self._custom_router is not None:
            return self._custom_router
        if self._router_cache is not None and self._router_cache[0] is self.session_store:
            return self._router_cache[1]
        from app.workflow_router import WorkflowRouter

        router = WorkflowRouter(self.session_store)
        self._router_cache = (self.session_store, router)
        return router

    async def handle_connection(self, websocket: WebSocket) -> None:
        """Start one session per connection, then handle its envelopes.

        Invalid payloads use a provisional WebSocket policy-violation close
        (1008). The close reason is static so it cannot expose message contents.
        """
        await websocket.accept()
        associated_session_id: str | None = None

        try:
            while True:
                try:
                    message = await websocket.receive()
                except WebSocketDisconnect:
                    return

                if message.get("type") == "websocket.disconnect":
                    return

                text = message.get("text")
                if not isinstance(text, str):
                    await self._close_invalid(websocket)
                    return

                try:
                    payload: Any = json.loads(text, parse_constant=_reject_non_json_constant)
                    envelope = SessionEnvelope.model_validate(payload)
                except (json.JSONDecodeError, ValueError, ValidationError, TypeError):
                    await self._close_invalid(websocket)
                    return

                if associated_session_id is None:
                    if envelope.event != "session.start":
                        await self._close_invalid(websocket)
                        return

                    # The envelope's required session_id is only a placeholder for
                    # session.start. The store always creates the real ID itself.
                    session = await self.session_store.create_session()
                    associated_session_id = session.session_id
                    await websocket.send_json({
                        "event": "session.ready",
                        "session_id": associated_session_id,
                        "request_id": envelope.request_id,
                        "data": {
                            "status": session.status.value,
                            "workflow_step": session.workflow_step,
                            "revision": session.revision,
                            "draft_revision": session.draft_revision,
                        },
                    })
                    continue

                # A connection cannot start a second session, nor can a client send
                # the server-only readiness event as a subsequent request.
                if envelope.event in {"session.start", "session.ready"}:
                    await self._close_invalid(websocket)
                    return

                if envelope.session_id != associated_session_id:
                    await self._close_invalid(websocket)
                    return

                # This also rejects an expired session and refreshes its idle timeout.
                if await self.session_store.get_session(associated_session_id) is None:
                    await self._close_invalid(websocket)
                    return

                reply = await self.workflow_router.handle_envelope(websocket, envelope)
                if reply is not None:
                    await websocket.send_json(reply)
        finally:
            if associated_session_id is not None:
                from app.workflow_orchestrator import close_orchestrator

                await close_orchestrator(associated_session_id)
                close_session = getattr(
                    self.workflow_router, "close_session", None
                )
                if callable(close_session):
                    close_session(associated_session_id)

    @staticmethod
    async def _close_invalid(websocket: WebSocket) -> None:
        await websocket.close(code=1008, reason="Invalid session message.")
