"""
ActionVani – FastAPI Backend
Member 3: Backend Foundation

This is the main entry point for the ActionVani backend server.
It exposes two HTTP endpoints and the session workflow WebSocket:

  GET /         → General project information
  GET /health   → Health check to confirm the server is running
  WS /ws/session → Create an in-memory session and dispatch validated workflow envelopes

Browser automation is connected for the local demo fixture. Speech, intent,
OCR upload, durable session recovery, and live portal submission are not exposed.
"""

import asyncio
from contextlib import asynccontextmanager
import os
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api_routes import demo_router, router as api_router
from app.models import HealthResponse, InfoResponse
from app.websocket import router as websocket_router
from app.workflow_orchestrator import (
    close_all_orchestrators,
    close_inactive_orchestrators,
)
from app.websocket import session_manager


async def _cleanup_idle_resources(store: Any) -> None:
    """Periodically remove expired sessions and their browser resources."""
    while True:
        await asyncio.sleep(60)
        await store.cleanup_expired()
        active_ids = await store.session_ids()
        await close_inactive_orchestrators(active_ids)


@asynccontextmanager
async def lifespan(application: FastAPI):
    store = session_manager.session_store
    cleanup_task = asyncio.create_task(_cleanup_idle_resources(store))
    try:
        yield
    finally:
        cleanup_task.cancel()
        await asyncio.gather(cleanup_task, return_exceptions=True)
        await close_all_orchestrators()

# ---------------------------------------------------------------------------
# App initialisation
# ---------------------------------------------------------------------------
# FastAPI() creates the web application object.
# Every endpoint (URL route) is registered on this object.
# ---------------------------------------------------------------------------
app = FastAPI(
    title="ActionVani Backend",
    description=(
        "FastAPI session workflow and controlled local browser demo. "
        "Speech, intent, OCR upload, durable recovery, and live portal submission "
        "are not currently exposed."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(websocket_router)
app.include_router(api_router)
app.include_router(demo_router)

_cors_raw = os.environ.get("ACTIONVANI_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
_cors_origins = [o.strip() for o in _cors_raw.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Root endpoint – GET /
# ---------------------------------------------------------------------------
# When someone visits http://localhost:8000/ this function runs.
# It returns a JSON response with basic project information.
# `response_model=InfoResponse` means FastAPI will validate the response
# against the InfoResponse Pydantic model before sending it.
# ---------------------------------------------------------------------------
@app.get("/", response_model=InfoResponse, tags=["General"])
def root() -> InfoResponse:
    """Return basic information about the ActionVani backend."""
    return InfoResponse(
        project="ActionVani (IndicAgent)",
        description=(
            "Voice-driven agentic execution engine for Digital India public services."
        ),
        version="0.1.0",
        status="running",
        docs_url="/docs",
    )


# ---------------------------------------------------------------------------
# Health endpoint – GET /health
# ---------------------------------------------------------------------------
# This endpoint is used to check that the server is alive.
# Automated tools, CI pipelines, and mobile clients can call this endpoint
# to confirm the backend is reachable before starting a session.
# ---------------------------------------------------------------------------
@app.get("/health", response_model=HealthResponse, tags=["Health"])
def health_check() -> HealthResponse:
    """Return the current health status of the backend server."""
    return HealthResponse(status="ok", message="ActionVani backend is running.")

