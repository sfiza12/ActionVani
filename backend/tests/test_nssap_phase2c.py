"""Focused Phase 2C test suite: field types, conditional DOM re-extraction, validation, and multi-section pause/resume."""

from __future__ import annotations

import http.server
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from app.main import app
from app.profile_store import profile_store
from browser.ai_adapter import _is_supported_field
from browser.dom_extractor import DOMExtractor
from browser.form_filler import FormFiller
from browser.validator import FormValidator


def _create_token(prefix: str = "p2c") -> str:
    user = profile_store.register_user(
        full_name="Phase2C Student",
        email=f"{prefix}.{uuid.uuid4().hex[:8]}@example.com",
        password="SyntheticPassword123!",
    )
    return user["token"]


# ---------------------------------------------------------------------------
# 1–13: Field Types, Constraints, Protection & Validation Alerts
# ---------------------------------------------------------------------------


def test_expanded_field_types_and_protections() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            _run_expanded_field_types_and_protections(page)
        finally:
            browser.close()


def _run_expanded_field_types_and_protections(page) -> None:
    page.set_content(
        """
        <html><body>
          <h1 id="active-form-section-title">Section A: Personal Information</h1>
          <form>
            <label for="age">Age</label>
            <input id="age" name="age" type="number" min="10" max="100" required />

            <label for="email">Email</label>
            <input id="email" name="email" type="email" required />

            <label for="phone">Phone</label>
            <input id="phone" name="phone" type="tel" required />

            <label for="dob">DOB</label>
            <input id="dob" name="dob" type="date" required />

            <label for="notes">Notes</label>
            <textarea id="notes" name="notes"></textarea>

            <label for="agree">Same as Communication</label>
            <input id="agree" name="sameAsComm" type="checkbox" />

            <label for="ro">Calculated</label>
            <input id="ro" name="calc" type="text" readonly value="90.00" />

            <label for="dis">Disabled</label>
            <input id="dis" name="disabledField" type="text" disabled />

            <label for="hid">Hidden</label>
            <input id="hid" name="hiddenField" type="text" style="display:none" />

            <label for="pwd">Password</label>
            <input id="pwd" name="password" type="password" />
          </form>
          <div role="alert">Sample portal alert</div>
        </body></html>
        """
    )

    fields = DOMExtractor(page).extract_fields()
    by_id = {f["id"]: f for f in fields}

    assert by_id["age"]["section_context"] == "Section A: Personal Information"
    assert by_id["hid"]["visible"] is False
    assert _is_supported_field(by_id["age"]) is True
    assert _is_supported_field(by_id["email"]) is True
    assert _is_supported_field(by_id["phone"]) is True
    assert _is_supported_field(by_id["hid"]) is False
    assert _is_supported_field(by_id["ro"]) is False
    assert _is_supported_field(by_id["dis"]) is False
    assert _is_supported_field(by_id["pwd"]) is False

    filler = FormFiller(page)
    # Invalid values are rejected before filling
    bad = filler.fill_fields(
        fields,
        {"age": 5, "email": "not-an-email", "phone": "abc"},
    )
    assert bad["success"] is False
    assert all(r["status"] == "invalid_value" for r in bad["results"])

    # Valid values including leading-zero tel and protected fields
    ok = filler.fill_fields(
        fields,
        {
            "age": "21",
            "email": "asha.rao@example.org",
            "phone": "0801234567",
            "dob": "2002-04-23",
            "notes": "Eligible applicant",
            "sameAsComm": True,
            "ro": "hack",
            "dis": "hack",
            "hid": "hack",
        },
    )
    statuses = {r["field"]: r["status"] for r in ok["results"]}
    assert statuses["age"] == "filled"
    assert statuses["email"] == "filled"
    assert statuses["phone"] == "filled"
    assert statuses["dob"] == "filled"
    assert statuses["notes"] == "filled"
    assert statuses["sameAsComm"] == "filled"
    assert statuses["ro"] == "read_only"
    assert statuses["dis"] == "disabled"
    assert statuses["hid"] == "hidden"
    assert page.locator("#phone").input_value() == "0801234567"

    val = FormValidator(page).validate(fields)
    assert val["valid"] is False
    assert "Sample portal alert" in val["portal_alerts"]


# ---------------------------------------------------------------------------
# 14–28: Multi-Section Loop, Conditional DOM, Pause/Resume & Security
# ---------------------------------------------------------------------------


class _MultiSectionMockHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/login":
            html = """
            <html><body>
              <input id="loginUsername" /><input id="loginPassword" type="password" />
              <button type="submit" onclick="window.location.href='/apply'">Login</button>
            </body></html>
            """
        elif self.path == "/apply":
            html = """
            <html><body>
              <h1 id="active-form-section-title">Section A: Personal Information</h1>
              <nav aria-label="Application form section navigation">
                <button aria-current="step">Personal</button>
                <button>Address</button>
                <button>Bank Details</button>
              </nav>
              <div id="alertHost"></div>
              <form id="appForm">
                <div id="secA">
                  <label for="studentName">Student Full Name</label>
                  <input id="studentName" name="studentName" type="text" required />

                  <label for="category">Category</label>
                  <select id="category" name="category" required onchange="
                    const wrap = document.getElementById('casteWrap');
                    if (this.value && this.value !== 'General') {
                      wrap.innerHTML = '<label for=\\'casteCommunity\\'>Caste / Community</label><input id=\\'casteCommunity\\' name=\\'casteCommunity\\' type=\\'text\\' required />';
                    } else {
                      wrap.innerHTML = '';
                    }
                  ">
                    <option value="">-- Select --</option>
                    <option value="General">General</option>
                    <option value="OBC">OBC</option>
                  </select>
                  <div id="casteWrap"></div>

                  <label for="annualFamilyIncome">Annual Family Income</label>
                  <input id="annualFamilyIncome" name="annualFamilyIncome" type="number" min="0" required />
                </div>

                <div id="secB" style="display:none">
                  <label for="contactEmail">Email Address</label>
                  <input id="contactEmail" name="contactEmail" type="email" required />

                  <label for="contactMobile">Mobile Number</label>
                  <input id="contactMobile" name="contactMobile" type="tel" required />
                </div>
              </form>
              <button id="saveBtn" type="button" onclick="
                const title = document.getElementById('active-form-section-title');
                const alertHost = document.getElementById('alertHost');
                alertHost.innerHTML = '';
                if (title.textContent.includes('Section A')) {
                  const inc = Number(document.getElementById('annualFamilyIncome').value || 0);
                  if (inc > 5000000) {
                    alertHost.innerHTML = '<div role=\\'alert\\' class=\\'notice-box-error\\'>Income exceeds demo scheme limit.</div>';
                    return;
                  }
                  document.getElementById('secA').style.display = 'none';
                  document.getElementById('secB').style.display = 'block';
                  title.textContent = 'Section B: Address and Contact Information';
                } else if (title.textContent.includes('Section B')) {
                  document.getElementById('secB').style.display = 'none';
                  title.textContent = 'Section H: Bank Account Details';
                }
              ">Save and Continue</button>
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


def test_multi_section_conditional_pause_resume_and_transition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MultiSectionMockHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
        monkeypatch.setattr("browser.security.ALLOWED_DEMO_PORTAL_PORT", port)
        monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", f"http://127.0.0.1:{port}")
        token = _create_token("p2c-loop")
        other_token = _create_token("p2c-other")

        with TestClient(app) as client:
            with client.websocket_connect("/ws/session") as ws:
                ws.send_json(
                    {
                        "event": "session.start",
                        "session_id": "client-placeholder",
                        "request_id": "r1",
                        "data": {},
                    }
                )
                sid = ws.receive_json()["session_id"]

                # Open & login
                ws.send_json(
                    {
                        "event": "form.navigate",
                        "session_id": sid,
                        "request_id": "r2",
                        "data": {"auth_token": token, "target_portal": "nssap"},
                    }
                )
                assert ws.receive_json()["event"] == "form.navigate_result"

                ws.send_json(
                    {
                        "event": "portal.login",
                        "session_id": sid,
                        "request_id": "r3",
                        "data": {
                            "auth_token": token,
                            "username": "rahul.demo",
                            "password": "Demo@1234",
                        },
                    }
                )
                assert ws.receive_json()["data"]["portal_state"] == "application_form"

                # Session ownership check
                ws.send_json(
                    {
                        "event": "section.execute",
                        "session_id": sid,
                        "request_id": "r-hijack",
                        "data": {"auth_token": other_token, "values": {}},
                    }
                )
                assert ws.receive_json()["data"]["code"] == "unauthorized"

                # Execute Section A: triggers conditional #casteCommunity (OBC) + missing casteCommunity pause!
                ws.send_json(
                    {
                        "event": "section.execute",
                        "session_id": sid,
                        "request_id": "r4",
                        "data": {
                            "auth_token": token,
                            "values": {
                                "studentName": "Asha Rao",
                                "category": "OBC",
                                "annualFamilyIncome": "6000000",  # triggers portal validation alert later
                            },
                        },
                    }
                )
                res_a = ws.receive_json()
                assert res_a["event"] == "section.execute_result"
                assert res_a["data"]["workflow_state"] == "WAIT_FOR_MISSING_INFORMATION"
                pending = res_a["data"]["pending_question"]
                assert pending["field_key"] == "casteCommunity"

                # Stale/wrong question_id rejected
                ws.send_json(
                    {
                        "event": "section.answer",
                        "session_id": sid,
                        "request_id": "r5-bad",
                        "data": {
                            "auth_token": token,
                            "question_id": "wrong-id",
                            "value": "Vokkaliga",
                        },
                    }
                )
                assert ws.receive_json()["data"]["code"] == "stale_pending_question"

                # Supply answer -> fills casteCommunity -> hits Save & Continue -> triggers portal alert!
                ws.send_json(
                    {
                        "event": "section.answer",
                        "session_id": sid,
                        "request_id": "r5",
                        "data": {
                            "auth_token": token,
                            "question_id": pending["question_id"],
                            "value": "Demo Community",
                        },
                    }
                )
                res_val = ws.receive_json()
                assert res_val["data"]["workflow_state"] == "VALIDATION_ERROR"
                assert "Income exceeds demo scheme limit" in res_val["data"]["portal_message"]
                assert res_val["data"]["advanced"] is False

                # Correct income -> advances cleanly to Section B!
                ws.send_json(
                    {
                        "event": "section.execute",
                        "session_id": sid,
                        "request_id": "r6",
                        "data": {
                            "auth_token": token,
                            "values": {"annualFamilyIncome": "120000"},
                        },
                    }
                )
                res_b = ws.receive_json()
                assert res_b["data"]["workflow_state"] == "SECTION_ADVANCED"
                assert res_b["data"]["advanced"] is True
                assert "Section B" in res_b["data"]["section_title"]
                assert "Section A: Personal Information" in res_b["data"]["completed_sections"]

                # Fill Section B (email + tel) -> advances -> pauses at Section H (Bank Details)!
                ws.send_json(
                    {
                        "event": "section.execute",
                        "session_id": sid,
                        "request_id": "r7",
                        "data": {
                            "auth_token": token,
                            "values": {
                                "contactEmail": "asha.rao@example.org",
                                "contactMobile": "9876543210",
                            },
                        },
                    }
                )
                res_h = ws.receive_json()
                assert res_h["data"]["workflow_state"] == "WAIT_FOR_MANUAL_INTERVENTION"
                assert "Bank" in res_h["data"]["section_title"]
    finally:
        server.shutdown()
        server.server_close()
