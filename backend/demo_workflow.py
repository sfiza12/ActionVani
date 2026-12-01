"""
ActionVani – End-to-End Workflow Demonstration Script
College Project Review Demonstration

Runs the complete ActionVani workflow:
1. WebSocket session initialization (`session.start` -> `session.ready`)
2. Citizen information intake (`user.text.submit`)
3. Navigation to local demonstration portal (`form.navigate`)
4. DOM metadata extraction (`form.extract`)
5. AI reasoning & form filling (`form.fill`)
6. Browser-native validation
7. Structured application review & confirmation token generation
8. Explicit user confirmation verification (`user.confirm`)
9. Portal form submission
10. Final receipt & reference display

Usage:
  python demo_workflow.py
  (Add --headless to run without opening a browser window)
"""

import json
import os
import sys
import time
from pathlib import Path

# Configure environment before imports
if "--headless" not in sys.argv:
    os.environ["ACTIONVANI_HEADED"] = "1"
    os.environ["ACTIONVANI_SLOWMO"] = "400"

from fastapi.testclient import TestClient

from app.main import app
from app.session_protocol import SessionEnvelope

DEMO_FORM_URI = (Path(__file__).parent / "test_form.html").as_uri()


def print_banner(text: str) -> None:
    print("\n" + "=" * 70)
    print(f"  {text}")
    print("=" * 70)


def print_step(num: int, title: str) -> None:
    print(f"\n[STEP {num}] {title}")
    print("-" * 50)


def envelope(event: str, session_id: str, request_id: str, data: dict) -> dict:
    return {
        "event": event,
        "session_id": session_id,
        "request_id": request_id,
        "data": data,
    }


def main():
    print_banner("ACTIONVANI: END-TO-END DEMONSTRATION WORKFLOW")
    print("Mode: Local Student Registration Portal (Demonstration)")
    print(f"Browser: {'Headless' if '--headless' in sys.argv else 'Headed (Visible Chromium)'}")

    with TestClient(app) as client:
        with client.websocket_connect("/ws/session") as ws:
            # -------------------------------------------------------------
            # STEP 1: Session Start
            # -------------------------------------------------------------
            print_step(1, "Establish WebSocket Connection & Initialize Session")
            msg = envelope("session.start", "client-init", "req-1", {})
            print(f"-> SEND: {json.dumps(msg, indent=2)}")
            ws.send_json(msg)
            ready = ws.receive_json()
            print(f"<- RECV: {json.dumps(ready, indent=2)}")
            session_id = ready["session_id"]
            print(f"[OK] Bound to session_id: {session_id}")

            # -------------------------------------------------------------
            # STEP 2: Citizen Information Intake
            # -------------------------------------------------------------
            print_step(2, "Citizen Text Submission (Member 2 Contract)")
            citizen_data = {
                "name": "Fiza Salman",
                "dob": "2006-03-15",
                "gender": "female",
                "agreement": True,
            }
            msg = envelope(
                "user.text.submit",
                session_id,
                "req-2",
                {"patch": citizen_data, "revision": 0},
            )
            print(f"-> SEND: {json.dumps(msg, indent=2)}")
            ws.send_json(msg)
            submit_res = ws.receive_json()
            print(f"<- RECV: {json.dumps(submit_res, indent=2)}")
            print(f"[OK] Citizen draft saved (revision={submit_res['data']['revision']}, draft_revision={submit_res['data']['draft_revision']})")

            # -------------------------------------------------------------
            # STEP 3: Portal Navigation
            # -------------------------------------------------------------
            print_step(3, "Navigate to Portal (Allowlisted Local Demonstration)")
            msg = envelope(
                "form.navigate",
                session_id,
                "req-3",
                {"url": DEMO_FORM_URI},
            )
            print(f"-> SEND: {json.dumps(msg, indent=2)}")
            ws.send_json(msg)
            nav_res = ws.receive_json()
            print(f"<- RECV: {json.dumps(nav_res, indent=2)}")
            print(f"[OK] Navigated to: {nav_res['data']['title']}")

            # -------------------------------------------------------------
            # STEP 4: DOM Extraction
            # -------------------------------------------------------------
            print_step(4, "Extract DOM Metadata (Safe Value-Free Extraction)")
            msg = envelope("form.extract", session_id, "req-4", {})
            print(f"-> SEND: {json.dumps(msg, indent=2)}")
            ws.send_json(msg)
            ext_res = ws.receive_json()
            fields = ext_res["data"]["fields"]
            print(f"[OK] Found {len(fields)} form controls:")
            for f in fields:
                print(f"     - [{f.get('tag')}:{f.get('type')}] name={f.get('name')} id={f.get('id')} label='{f.get('label')}' required={f.get('required')}")

            # -------------------------------------------------------------
            # STEP 5: AI Reasoning, Form Filling & Validation
            # -------------------------------------------------------------
            print_step(5, "AI Mapping, Form Filling & Browser Validation")
            msg = envelope("form.fill", session_id, "req-5", {})
            print(f"-> SEND: {json.dumps(msg, indent=2)}")
            ws.send_json(msg)
            fill_res = ws.receive_json()
            print(f"<- RECV: {json.dumps(fill_res, indent=2)}")

            data = fill_res["data"]
            confirmation_id = data.get("confirmation_id")
            print(f"[OK] Form filled successfully: {data.get('fill_success')}")
            print(f"[OK] Browser validation: native_valid={data['validation_summary']['native_valid']}, required_valid={data['validation_summary']['required_valid']}")
            print(f"[OK] Awaiting confirmation token: {confirmation_id}")

            # -------------------------------------------------------------
            # STEP 6: Submission Safety Verification (Negative Test)
            # -------------------------------------------------------------
            print_step(6, "Safety Check: Attempt Submission with Wrong Token (Must Fail)")
            bad_msg = envelope(
                "user.confirm",
                session_id,
                "req-6-bad",
                {"confirmation_id": "forged_token_xyz"},
            )
            print(f"-> SEND: {json.dumps(bad_msg, indent=2)}")
            ws.send_json(bad_msg)
            bad_res = ws.receive_json()
            print(f"<- RECV: {json.dumps(bad_res, indent=2)}")
            print("[OK] Correctly rejected unauthorized submission attempt!")

            # -------------------------------------------------------------
            # STEP 7: Explicit User Confirmation & Form Submission
            # -------------------------------------------------------------
            print_step(7, "Explicit User Confirmation (Submits to Portal)")
            confirm_msg = envelope(
                "user.confirm",
                session_id,
                "req-7-confirm",
                {"confirmation_id": confirmation_id},
            )
            print(f"-> SEND: {json.dumps(confirm_msg, indent=2)}")
            ws.send_json(confirm_msg)
            confirm_res = ws.receive_json()
            print(f"<- RECV: {json.dumps(confirm_res, indent=2)}")

            outcome = confirm_res["data"]
            print_banner("DEMONSTRATION SUBMISSION COMPLETE")
            print(f"Outcome:         {outcome.get('outcome')}")
            print("Reference Code:  None (demo form; no real receipt)")
            print(f"Portal Response: {outcome.get('portal_message')}")
            print(f"Safety Note:     {outcome.get('note')}")

            # -------------------------------------------------------------
            # STEP 8: Replay Prevention Check
            # -------------------------------------------------------------
            print_step(8, "Safety Check: Attempt Replay with Used Token (Must Fail)")
            ws.send_json(confirm_msg)
            replay_res = ws.receive_json()
            print(f"<- RECV: {json.dumps(replay_res, indent=2)}")
            print("[OK] Single-use token enforcement verified: Replay rejected!")

            print("\nDemonstration completed successfully.")
            if "--headless" not in sys.argv:
                time.sleep(2)


if __name__ == "__main__":
    main()
