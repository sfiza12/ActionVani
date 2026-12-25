"""Focused tests for ActionVani x NSSAP Phase 2B: secure portal login, dashboard navigation, and Section A extraction."""

from __future__ import annotations

import http.server
import threading
import urllib.parse
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.profile_store import profile_store
from app.websocket import session_store


def _create_user_token(prefix: str) -> str:
    user = profile_store.register_user(
        full_name="Phase2B Student",
        email=f"{prefix}.{uuid.uuid4().hex[:8]}@example.com",
        password="SyntheticPassword123!",
    )
    return user["token"]


class _MockNssapAuthHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/login":
            html = """
            <html><body>
              <h1>Student Login</h1>
              <input id="loginUsername" name="username" type="text" />
              <input id="loginPassword" name="password" type="password" />
              <button type="submit" onclick="
                const u = document.getElementById('loginUsername').value;
                const p = document.getElementById('loginPassword').value;
                if (u === 'rahul.demo' && p === 'Demo@1234') {
                  window.location.href = '/dashboard';
                } else {
                  const d = document.createElement('div');
                  d.className = 'notice-box notice-box-error';
                  d.textContent = 'Login Error: Invalid username or password.';
                  document.body.appendChild(d);
                }
              ">Login</button>
            </body></html>
            """
        elif self.path == "/dashboard":
            html = """
            <html><body>
              <h1>Student Dashboard</h1>
              <button onclick="window.location.href='/apply'">Start New Application</button>
            </body></html>
            """
        elif self.path == "/apply":
            html = """
            <html><body>
              <h1 id="active-form-section-title">Section A: Personal Information</h1>
              <nav aria-label="Application form section navigation">
                <button aria-current="step">Personal</button>
              </nav>
              <label for="studentName">Student Full Name</label>
              <input id="studentName" name="studentName" type="text" required />
              <label for="dateOfBirth">Date of Birth</label>
              <input id="dateOfBirth" name="dateOfBirth" type="date" required />
              <label for="gender">Gender</label>
              <select id="gender" name="gender" required>
                <option value="">-- Select Gender --</option>
                <option value="Female">Female</option>
                <option value="Male">Male</option>
              </select>
            </body></html>
            """
        else:
            html = """
            <html><head><title>NSSAP</title></head><body>
              <h1>National Student Scholarship Assistance Portal</h1>
              <a href="/login">Student Login</a>
            </body></html>
            """
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def test_portal_login_auth_and_section_a_init(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockNssapAuthHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
        monkeypatch.setattr("browser.security.ALLOWED_DEMO_PORTAL_PORT", port)
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", f"http://127.0.0.1:{port}")

        token_a = _create_user_token("p2b-a")
        token_b = _create_user_token("p2b-b")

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

                # Unauthenticated portal.login is rejected
                ws.send_json(
                    {
                        "event": "portal.login",
                        "session_id": sid,
                        "request_id": "req-unauth",
                        "data": {"username": "rahul.demo", "password": "Demo@1234"},
                    }
                )
                unauth = ws.receive_json()
                assert unauth["event"] == "error"
                assert unauth["data"]["code"] == "unauthorized"

                # Navigate to NSSAP (homepage -> auto-advances to /login)
                ws.send_json(
                    {
                        "event": "form.navigate",
                        "session_id": sid,
                        "request_id": "req-nav",
                        "data": {"auth_token": token_a, "target_portal": "nssap"},
                    }
                )
                nav_res = ws.receive_json()
                assert nav_res["event"] == "form.navigate_result"
                assert nav_res["data"]["portal_state"] == "login"
                assert nav_res["data"]["requires_login"] is True

                # Cross-user session hijack rejected
                ws.send_json(
                    {
                        "event": "portal.login",
                        "session_id": sid,
                        "request_id": "req-hijack",
                        "data": {
                            "auth_token": token_b,
                            "username": "rahul.demo",
                            "password": "Demo@1234",
                        },
                    }
                )
                hijack = ws.receive_json()
                assert hijack["event"] == "error"
                assert hijack["data"]["code"] == "unauthorized"

                # Invalid portal credentials keep requires_login=True
                ws.send_json(
                    {
                        "event": "portal.login",
                        "session_id": sid,
                        "request_id": "req-bad-login",
                        "data": {
                            "auth_token": token_a,
                            "username": "rahul.demo",
                            "password": "WrongPassword!",
                        },
                    }
                )
                bad_res = ws.receive_json()
                assert bad_res["event"] == "portal.login_result"
                assert bad_res["data"]["success"] is False
                assert bad_res["data"]["requires_login"] is True

                # Valid portal credentials -> dashboard -> /apply -> Section A extracted
                ws.send_json(
                    {
                        "event": "portal.login",
                        "session_id": sid,
                        "request_id": "req-good-login",
                        "data": {
                            "auth_token": token_a,
                            "username": "rahul.demo",
                            "password": "Demo@1234",
                        },
                    }
                )
                good_res = ws.receive_json()
                assert good_res["event"] == "portal.login_result"
                assert good_res["data"]["success"] is True
                assert good_res["data"]["portal_state"] == "application_form"
                assert good_res["data"]["requires_login"] is False
                assert good_res["data"]["stop_after_init"] is True
                assert "Section A" in (good_res["data"].get("section_title") or "")
                assert len(good_res["data"]["fields"]) == 3
                assert good_res["data"]["progress"]["fields_discovered"] == 3

                # Verify password was never persisted in session draft
                import asyncio

                state = asyncio.run(session_store.get_session(sid))
                assert state is not None
                assert "Demo@1234" not in str(state.application_draft)
                assert "rahul.demo" not in str(state.application_draft)
    finally:
        server.shutdown()
        server.server_close()


def test_saved_draft_not_overwritten_without_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _SavedDraftHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/login":
                html = """
                <html><body>
                  <input id="loginUsername" /><input id="loginPassword" type="password" />
                  <button type="submit" onclick="window.location.href='/dashboard'">Login</button>
                </body></html>
                """
            elif self.path == "/dashboard":
                html = """
                <html><body>
                  <a href="/apply">Continue Saved Application</a>
                  <button onclick="window.location.href='/apply?fresh=1'">Start New Application</button>
                </body></html>
                """
            else:
                html = '<html><body><h1>National Student Scholarship Assistance Portal</h1><a href="/login">Student Login</a></body></html>'
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _SavedDraftHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
        monkeypatch.setattr("browser.security.ALLOWED_DEMO_PORTAL_PORT", port)
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", f"http://127.0.0.1:{port}")
        token = _create_user_token("p2b-draft")
        with TestClient(app) as client:
            with client.websocket_connect("/ws/session") as ws:
                ws.send_json({"event": "session.start", "session_id": "client-placeholder", "request_id": "r1", "data": {}})
                sid = ws.receive_json()["session_id"]
                ws.send_json({"event": "form.navigate", "session_id": sid, "request_id": "r2", "data": {"auth_token": token, "target_portal": "nssap"}})
                assert ws.receive_json()["event"] == "form.navigate_result"
                ws.send_json({"event": "portal.login", "session_id": sid, "request_id": "r3", "data": {"auth_token": token, "username": "rahul.demo", "password": "Demo@1234"}})
                res = ws.receive_json()
                assert res["event"] == "portal.login_result"
                assert res["data"]["portal_state"] == "dashboard_saved_draft"
                assert "saved scholarship draft" in res["data"]["portal_message"].lower()
    finally:
        server.shutdown()
        server.server_close()
