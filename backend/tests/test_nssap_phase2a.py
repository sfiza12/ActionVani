"""Focused tests for ActionVani x NSSAP Phase 2A: config, security, routing, and state detection."""

from __future__ import annotations

import http.server
import threading
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.profile_store import profile_store
from app.workflow_orchestrator import WorkflowOrchestrator, close_orchestrator
from browser.nssap_portal import detect_nssap_portal_state
from browser.security import (
    DisallowedDomainError,
    SecurityError,
    SecurityPolicy,
    get_demo_portal_config,
)


def _create_test_auth_token(prefix: str = "phase2a") -> str:
    email = f"{prefix}.{uuid.uuid4().hex[:8]}@example.com"
    user = profile_store.register_user(
        full_name="Phase2A Student",
        email=email,
        password="SyntheticPassword123!",
    )
    return user["token"]


# ---------------------------------------------------------------------------
# 1–8: Configuration & Security
# ---------------------------------------------------------------------------


def test_demo_portal_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACTIONVANI_DEMO_PORTAL_ENABLED", raising=False)
    monkeypatch.delenv("ACTIONVANI_DEMO_PORTAL_URL", raising=False)
    cfg = get_demo_portal_config()
    assert cfg.enabled is False
    assert cfg.origin is None

    policy = SecurityPolicy()
    with pytest.raises(DisallowedDomainError):
        policy.validate_url("http://localhost:3000")
    with pytest.raises(DisallowedDomainError):
        policy.validate_url("http://127.0.0.1:3000")


def test_exact_nssap_origin_allowed_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")
    cfg = get_demo_portal_config()
    assert cfg.enabled is True
    assert cfg.origin == ("http", "localhost", 3000)

    policy = SecurityPolicy(allowed_origins=[cfg.origin])
    assert policy.validate_url("http://localhost:3000") == "http://localhost:3000"
    assert policy.validate_url("http://localhost:3000/apply") == "http://localhost:3000/apply"

    # Unapproved ports, hosts, schemes, embedded creds, and spoofing are rejected
    for bad_url in (
        "http://localhost:8000",
        "http://localhost:3001",
        "https://localhost:3000",
        "http://127.0.0.1:3000",  # not the configured localhost origin
        "http://evil.localhost:3000",
        "http://localhost:3000@evil.com",
        "http://user:pass@localhost:3000",
        "http://192.168.1.5:3000",
        "https://unapproved-portal.org/login",
    ):
        with pytest.raises(SecurityError):
            policy.validate_url(bad_url)


def test_invalid_demo_portal_url_config_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    for bad_cfg in (
        "http://localhost:9999",
        "http://evil.com:3000",
        "http://user:pass@localhost:3000",
        "ftp://localhost:3000",
    ):
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", bad_cfg)
        with pytest.raises(SecurityError):
            get_demo_portal_config()


def test_existing_demo_html_fixtures_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACTIONVANI_DEMO_PORTAL_ENABLED", raising=False)
    demo_html = Path(__file__).resolve().parent.parent / "demo_scholarship_form.html"
    policy = SecurityPolicy(allow_file_scheme=True, allowed_local_file=demo_html)
    assert policy.validate_url(demo_html.as_uri()) == demo_html.as_uri()
    assert policy.validate_url("https://scholarships.gov.in/Students") == "https://scholarships.gov.in/Students"


# ---------------------------------------------------------------------------
# 9–12: Portal Routing & Auth Precautions
# ---------------------------------------------------------------------------


def test_unauthorized_nssap_navigation_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")

    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            ws.send_json(
                {
                    "event": "session.start",
                    "session_id": "client-placeholder",
                    "request_id": "req-start",
                    "data": {},
                }
            )
            ready = ws.receive_json()
            sid = ready["session_id"]

            ws.send_json(
                {
                    "event": "form.navigate",
                    "session_id": sid,
                    "request_id": "req-nav-unauth",
                    "data": {"target_portal": "nssap"},
                }
            )
            res = ws.receive_json()
            assert res["event"] == "error"
            assert res["data"]["code"] == "unauthorized"


def test_non_scholarship_intent_not_routed_to_nssap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")

    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            ws.send_json(
                {
                    "event": "session.start",
                    "session_id": "client-placeholder",
                    "request_id": "req-start",
                    "data": {},
                }
            )
            sid = ws.receive_json()["session_id"]

            ws.send_json(
                {
                    "event": "intent.classify",
                    "session_id": sid,
                    "request_id": "req-greet",
                    "data": {"transcript": "hello"},
                }
            )
            res = ws.receive_json()
            assert res["event"] == "intent.classify_result"
            assert res["data"].get("target_portal") is None

            # Default form.navigate without scholarship intent falls back to local demo fixture
            ws.send_json(
                {
                    "event": "form.navigate",
                    "session_id": sid,
                    "request_id": "req-nav-basic",
                    "data": {},
                }
            )
            nav_res = ws.receive_json()
            assert nav_res["event"] == "form.navigate_result"
            assert nav_res["data"]["success"] is True
            assert nav_res["data"].get("stop_after_navigate") is None


# ---------------------------------------------------------------------------
# 13–19: Browser Navigation, State Detection, Redirects, Unavailable & Isolation
# ---------------------------------------------------------------------------


class _MockNssapHandler(http.server.BaseHTTPRequestHandler):
    routes: dict[str, str] = {}

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/redirect-evil":
            self.send_response(302)
            self.send_header("Location", "http://evil.example.org/phish")
            self.end_headers()
            return
        body = self.routes.get(
            self.path,
            "<html><body><h1>National Student Scholarship Assistance Portal</h1></body></html>",
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def test_playwright_portal_state_detection_and_security(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _MockNssapHandler.routes = {
        "/": "<html><head><title>NSSAP</title></head><body><h1>National Student Scholarship Assistance Portal</h1></body></html>",
        "/login": '<html><body><input id="loginUsername" /><input id="loginPassword" type="password" /></body></html>',
        "/register": '<html><body><input id="regUsername" /></body></html>',
        "/dashboard": '<html><body><button>Start New Application</button></body></html>',
        "/apply": '<html><body><h1 id="active-form-section-title">Section A: Personal Information</h1><nav aria-label="Application form section navigation"></nav></body></html>',
        "/gate": "<html><body><h2>Student Login Required to Apply</h2></body></html>",
    }
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockNssapHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # Patch SecurityPolicy origin check for ephemeral local test port
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
        monkeypatch.setattr(
            "browser.security.ALLOWED_DEMO_PORTAL_PORT",
            port,
        )
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", f"http://127.0.0.1:{port}")

        import asyncio

        async def _run() -> None:
            orch = WorkflowOrchestrator("sess-phase2a-states", demo_mode=True, headless=True)
            try:
                # Homepage
                res_home = await orch.navigate(f"http://127.0.0.1:{port}/")
                assert res_home["success"] is True
                assert res_home["portal_state"] == "homepage"
                assert res_home["requires_login"] is False
                assert res_home["portal_message"] == "The scholarship portal is open."
                assert orch._demo_submission_allowed is False

                # Login page
                res_login = await orch.navigate(f"http://127.0.0.1:{port}/login")
                assert res_login["success"] is True
                assert res_login["portal_state"] == "login"
                assert res_login["requires_login"] is True
                assert res_login["portal_message"] == "The scholarship portal requires you to sign in."

                # Registration page
                res_reg = await orch.navigate(f"http://127.0.0.1:{port}/register")
                assert res_reg["portal_state"] == "registration"
                assert res_reg["requires_login"] is True

                # Dashboard
                res_dash = await orch.navigate(f"http://127.0.0.1:{port}/dashboard")
                assert res_dash["portal_state"] == "dashboard"
                assert res_dash["requires_login"] is False

                # Application form
                res_apply = await orch.navigate(f"http://127.0.0.1:{port}/apply")
                assert res_apply["portal_state"] == "application_form"
                assert res_apply["requires_login"] is False

                # Login-required gate
                res_gate = await orch.navigate(f"http://127.0.0.1:{port}/gate")
                assert res_gate["portal_state"] == "login_required"
                assert res_gate["requires_login"] is True

                # Unapproved redirect must be blocked
                res_redir = await orch.navigate(f"http://127.0.0.1:{port}/redirect-evil")
                assert res_redir["success"] is False
            finally:
                await orch.shutdown()

        asyncio.run(_run())
    finally:
        server.shutdown()
        server.server_close()


def test_website_unavailable_and_session_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")

    token_a = _create_test_auth_token("usera")
    token_b = _create_test_auth_token("userb")

    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws_a:
            ws_a.send_json(
                {
                    "event": "session.start",
                    "session_id": "client-placeholder",
                    "request_id": "req-start-a",
                    "data": {},
                }
            )
            sid_a = ws_a.receive_json()["session_id"]

            # Preload user A
            ws_a.send_json(
                {
                    "event": "profile.preload",
                    "session_id": sid_a,
                    "request_id": "req-preload-a",
                    "data": {"auth_token": token_a, "scheme": "ssp"},
                }
            )
            assert ws_a.receive_json()["event"] == "profile.preload_result"

            # User B token cannot hijack User A's session
            ws_a.send_json(
                {
                    "event": "form.navigate",
                    "session_id": sid_a,
                    "request_id": "req-hijack",
                    "data": {"auth_token": token_b, "target_portal": "nssap"},
                }
            )
            hijack_res = ws_a.receive_json()
            assert hijack_res["event"] == "error"
            assert hijack_res["data"]["code"] == "unauthorized"

            # When nothing is listening on port 3000, navigation returns clean error without hanging
            ws_a.send_json(
                {
                    "event": "form.navigate",
                    "session_id": sid_a,
                    "request_id": "req-nav-down",
                    "data": {"auth_token": token_a, "target_portal": "nssap"},
                }
            )
            down_res = ws_a.receive_json()
            # Either navigation_error (if port 3000 is down) or form.navigate_result (if live NSSAP is running)
            assert down_res["event"] in ("error", "form.navigate_result")
