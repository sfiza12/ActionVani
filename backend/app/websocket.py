"""WebSocket routes for the ActionVani backend."""

from fastapi import APIRouter, WebSocket

from app.session_manager import SessionManager
from app.session_store import InMemorySessionStore

router = APIRouter(tags=["WebSocket"])
session_store = InMemorySessionStore()
session_manager = SessionManager(session_store)


@router.websocket("/ws/session")
async def session_socket(websocket: WebSocket) -> None:
    """Create a session and handle its connection-scoped envelopes."""
    await session_manager.handle_connection(websocket)
