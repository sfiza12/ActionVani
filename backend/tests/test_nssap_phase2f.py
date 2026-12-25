from __future__ import annotations

import pytest

from app.ai_bridge import classify_user_intent
from app.banking_service import (
    is_encrypted_transport,
    mask_account_number,
    validate_banking_payload,
)
from app.session_store import InMemorySessionStore
from app.workflow_orchestrator import WorkflowOrchestrator
from app.workflow_router import WorkflowRouter
from browser.form_filler import FormFiller


def test_banking_validation_preserves_leading_zeros_and_rejects_pins() -> None:
    res = validate_banking_payload(
        {
            "accountHolderName": "Priyanka Mandloi",
            "bankName": "Demo National Bank",
            "branchName": "Vidya Nagar",
            "ifscCode": "DEMO0001234",
            "accountNumber": "001234567890",
            "confirmAccountNumber": "001234567890",
            "accountType": "Savings",
            "branchAddress": "12 MG Road, Bengaluru",
        }
    )
    assert res.valid is True
    assert res.sanitized["accountNumber"] == "001234567890"
    assert mask_account_number(res.sanitized["accountNumber"]) == "********7890"

    bad = validate_banking_payload(
        {
            "accountHolderName": "Priyanka",
            "bankName": "Demo Bank",
            "branchName": "Main",
            "ifscCode": "BAD",
            "accountNumber": "123456789",
            "confirmAccountNumber": "987654321",
            "upi_pin": "1234",
            "branchAddress": "Road 1",
        }
    )
    assert bad.valid is False
    assert "upi_pin" in bad.errors
    assert "ifscCode" in bad.errors
    assert "confirmAccountNumber" in bad.errors


def test_transport_security_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACTIONVANI_TRUSTED_PROXIES", raising=False)
    assert is_encrypted_transport(scheme="ws") is False
    assert is_encrypted_transport(scheme="wss") is True
    assert is_encrypted_transport(scheme="ws", headers={"x-forwarded-proto": "https"}) is False
    monkeypatch.setenv("ACTIONVANI_TRUSTED_PROXIES", "127.0.0.1")
    assert (
        is_encrypted_transport(
            scheme="ws",
            headers={"x-forwarded-proto": "https"},
            client_host="127.0.0.1",
        )
        is True
    )


def test_form_filler_blocks_restricted_banking_fields() -> None:
    class _DummyPage:
        pass

    filler = FormFiller(_DummyPage())  # type: ignore[arg-type]
    fields = [
        {"id": "bankAccountNumber", "name": "bankAccountNumber", "label": "Account Number", "type": "text"}
    ]
    out = filler.fill_fields(fields, {"bankAccountNumber": "123456789012"})
    assert out["results"][0]["status"] == "restricted_banking_field"
    assert out["results"][0]["verified"] is False


def test_negative_scholarship_intent_does_not_start_application() -> None:
    for q in (
        "I don't want to apply for a scholarship.",
        "Cancel scholarship application.",
        "No scholarship please.",
    ):
        res = classify_user_intent(q)
        assert res["intent"] != "scholarship_application"
        assert res["clarification_required"] is True


@pytest.mark.asyncio
async def test_router_rejects_plaintext_real_banking_and_offers_manual_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.delenv("ACTIONVANI_ALLOW_SYNTHETIC_BANKING", raising=False)
    store = InMemorySessionStore()
    state = await store.create_session()
    router = WorkflowRouter(store)
    router._session_users[state.session_id] = "user-2f"
    router._session_transport_encrypted[state.session_id] = False

    resp = await router._handle_bank_submit(
        state.session_id,
        "req-bank-1",
        {
            "accountHolderName": "Priyanka Mandloi",
            "bankName": "Demo Bank",
            "branchName": "Main",
            "ifscCode": "DEMO0001234",
            "accountNumber": "001234567890",
            "confirmAccountNumber": "001234567890",
            "accountType": "Savings",
            "branchAddress": "Bengaluru",
        },
    )
    assert resp["event"] == "bank.submit_result"
    assert resp["data"]["success"] is False
    assert resp["data"]["requires_manual_browser"] is True
    assert resp["data"]["workflow_state"] == "WAIT_FOR_BANK_DETAILS"


@pytest.mark.asyncio
async def test_router_preview_confirm_and_captcha_stop_before_submission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = InMemorySessionStore()
    state = await store.create_session()
    router = WorkflowRouter(store)
    router._session_users[state.session_id] = "user-2f"

    orch = WorkflowOrchestrator(state.session_id)

    async def _fake_preview():
        return {
            "success": True,
            "workflow_state": "WAIT_FOR_REVIEW_CONFIRMATION",
            "section_title": "Application Preview & Verification",
            "preview_blocks": [
                {"title": "Section H: Bank Account Details", "rows": [{"label": "Account Number", "value": "********7890"}]}
            ],
            "portal_message": "Preview ready.",
        }

    async def _fake_confirm(*, confirmed: bool):
        assert confirmed is True
        return {
            "success": True,
            "workflow_state": "WAIT_FOR_MANUAL_CAPTCHA",
            "section_title": "CAPTCHA Verification & Final Submission",
            "portal_message": "Please enter CAPTCHA.",
        }

    async def _fake_captcha(*, challenge_answer: str):
        assert challenge_answer == "ABC234"
        return {
            "success": True,
            "workflow_state": "READY_FOR_FINAL_SUBMISSION",
            "section_title": "CAPTCHA Verification & Final Submission",
            "captcha_verified": True,
            "declaration_accepted": False,
            "final_submission_disabled": True,
            "portal_message": "CAPTCHA verified. Final declaration and submission remain disabled.",
        }

    monkeypatch.setattr(orch, "extract_application_preview", _fake_preview)
    monkeypatch.setattr(orch, "confirm_application_review", _fake_confirm)
    monkeypatch.setattr(orch, "submit_manual_captcha_verification", _fake_captcha)

    import app.workflow_router as wr

    monkeypatch.setattr(
        wr,
        "get_or_create_orchestrator",
        lambda sid: orch if sid == state.session_id else WorkflowOrchestrator(sid),
    )

    prev = await router._handle_preview_fetch(state.session_id, "r1", {})
    assert prev["event"] == "preview.result"
    assert prev["data"]["workflow_state"] == "WAIT_FOR_REVIEW_CONFIRMATION"

    conf = await router._handle_preview_confirm_review(
        state.session_id, "r2", {"confirmed": True}
    )
    assert conf["event"] == "preview.confirm_result"
    assert conf["data"]["workflow_state"] == "WAIT_FOR_MANUAL_CAPTCHA"

    cap = await router._handle_captcha_verify(
        state.session_id, "r3", {"challenge_answer": "ABC234"}
    )
    assert cap["event"] == "captcha.verify_result"
    assert cap["data"]["workflow_state"] == "READY_FOR_FINAL_SUBMISSION"
    assert cap["data"]["captcha_verified"] is True
    assert cap["data"]["declaration_accepted"] is False
    assert cap["data"]["final_submission_disabled"] is True
