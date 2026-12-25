"""Section H Bank Details automation, security, and live E2E regression tests."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import pytest

from app.banking_service import (
    is_demo_banking_permitted,
    is_demo_portal_origin,
    mask_account_number,
    validate_banking_payload,
)
from app.profile_store import profile_store
from app.session_store import InMemorySessionStore
from app.workflow_orchestrator import WorkflowOrchestrator, get_or_create_orchestrator
from app.workflow_router import WorkflowRouter


def _nssap_live() -> bool:
    try:
        with urlopen("http://localhost:3000", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def test_demo_portal_banking_allowlisted_only_for_local_nssap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_ALLOW_SYNTHETIC_BANKING", "1")

    assert is_demo_portal_origin("http://localhost:3000") is True
    assert is_demo_portal_origin("http://127.0.0.1:3000") is True
    assert is_demo_portal_origin("https://scholarships.gov.in") is False
    assert is_demo_portal_origin("https://example.com/bank") is False

    payload = {
        "is_synthetic_demo": True,
        "accountHolderName": "PRIYA SHARMA",
        "bankName": "State Bank of India",
        "branchName": "Vijayanagar Branch",
        "ifscCode": "SBIN0004128",
        "accountNumber": "000012345678",
        "confirmAccountNumber": "000012345678",
        "accountType": "Savings",
        "branchAddress": "Vijayanagar, Bengaluru",
    }
    assert is_demo_banking_permitted(payload, portal_url="http://localhost:3000") is True
    assert is_demo_banking_permitted(payload, portal_url="https://scholarships.gov.in") is False


def test_banking_validation_rules_leading_zeros_ifsc_and_auto_confirm() -> None:
    # Leading zeros preserved + auto_confirm populates confirmAccountNumber
    res = validate_banking_payload(
        {
            "accountHolderName": "PRIYA SHARMA",
            "bankName": "State Bank of India",
            "branchName": "Vijayanagar Branch",
            "ifscCode": "sbin0004128",
            "accountNumber": "000012345678",
            "accountType": "Savings",
            "branchAddress": "Vijayanagar, Bengaluru",
        },
        auto_confirm=True,
    )
    assert res.valid is True
    assert res.sanitized["accountNumber"] == "000012345678"
    assert res.sanitized["confirmAccountNumber"] == "000012345678"
    assert res.sanitized["ifscCode"] == "SBIN0004128"
    assert mask_account_number(res.sanitized["accountNumber"]) == "********5678"

    # Reject short/long/non-digit account numbers
    bad_acct = validate_banking_payload(
        {
            "accountHolderName": "PRIYA SHARMA",
            "bankName": "State Bank of India",
            "branchName": "Vijayanagar",
            "ifscCode": "SBIN0004128",
            "accountNumber": "12345",
            "confirmAccountNumber": "12345",
            "accountType": "Savings",
            "branchAddress": "Bengaluru",
        }
    )
    assert bad_acct.valid is False
    assert "accountNumber" in bad_acct.errors

    # Reject invalid IFSC
    bad_ifsc = validate_banking_payload(
        {
            "accountHolderName": "PRIYA SHARMA",
            "bankName": "State Bank of India",
            "branchName": "Vijayanagar",
            "ifscCode": "INVALID123",
            "accountNumber": "000012345678",
            "confirmAccountNumber": "000012345678",
            "accountType": "Savings",
            "branchAddress": "Bengaluru",
        }
    )
    assert bad_ifsc.valid is False
    assert "ifscCode" in bad_ifsc.errors

    # Reject purely numeric bank/branch/holder names
    bad_names = validate_banking_payload(
        {
            "accountHolderName": "96000",
            "bankName": "123456",
            "branchName": "7890",
            "ifscCode": "SBIN0004128",
            "accountNumber": "000012345678",
            "confirmAccountNumber": "000012345678",
            "accountType": "Savings",
            "branchAddress": "Bengaluru",
        }
    )
    assert bad_names.valid is False
    assert "accountHolderName" in bad_names.errors
    assert "bankName" in bad_names.errors
    assert "branchName" in bad_names.errors


@pytest.mark.asyncio
async def test_router_prefills_verified_passbook_metadata_and_masks_sensitive_ids(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_ALLOW_SYNTHETIC_BANKING", "1")

    user_id = "usr-sec-h-prefill"
    sample_docs = [
        {
            "document_id": "doc-passbook-1",
            "filename": "sample bank passbook.pdf",
            "document_type": "bank_passbook",
            "category": "bank_passbook",
            "verified": True,
            "fields": {
                "account_holder_name": {"value": "PRIYA SHARMA"},
                "bank_name": {"value": "State Bank of India"},
                "branch_name": {"value": "VIJAYANAGAR BRANCH"},
                "ifsc_code": {"value": "SBIN0004128"},
                "branch_address": {"value": "Vijayanagar, Bengaluru"},
            },
        }
    ]
    monkeypatch.setattr(profile_store, "list_documents", lambda uid: sample_docs if uid == user_id else [])

    store = InMemorySessionStore()
    state = await store.create_session()
    router = WorkflowRouter(store)
    router._session_users[state.session_id] = user_id
    router._session_transport_encrypted[state.session_id] = False

    prefill = router._get_verified_bank_prefill(user_id)
    assert prefill["accountHolderName"] == "PRIYA SHARMA"
    assert prefill["bankName"] == "State Bank of India"
    assert prefill["branchName"] == "VIJAYANAGAR BRANCH"
    assert prefill["ifscCode"] == "SBIN0004128"
    assert "accountNumber" not in prefill

    # External portal rejected even with is_synthetic_demo=True
    ext_resp = await router._handle_bank_submit(
        state.session_id,
        "req-ext",
        {
            "is_synthetic_demo": True,
            "portal_url": "https://scholarships.gov.in",
            "accountNumber": "000012345678",
        },
    )
    assert ext_resp["data"]["success"] is False
    assert ext_resp["data"]["requires_manual_browser"] is True

    # Mock orchestrator execution for local demo portal and verify no raw account number in draft/response
    orch = get_or_create_orchestrator(state.session_id)

    async def _fake_exec_bank(*, user_id: str, bank_values: dict[str, Any], session_values: dict[str, Any]) -> dict[str, Any]:
        assert bank_values["accountHolderName"] == "PRIYA SHARMA"
        assert bank_values["accountNumber"] == "000012345678"
        assert bank_values["confirmAccountNumber"] == "000012345678"
        return {
            "success": True,
            "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
            "section_title": "Section I: Document Upload",
            "previous_section": "Section H: Bank Account Details",
            "portal_message": "Bank account details (********5678) and passbook saved.",
            "masked_account": "********5678",
            "masked_readback": {
                "accountHolderName": "PRIYA SHARMA",
                "accountNumber": "********5678",
                "confirmAccountNumber": "********5678",
            },
            "matched_uploads": [{"slot_key": "bankPassbook", "document_id": "doc-passbook-1"}],
            "missing_documents": [],
            "ambiguous_documents": [],
        }

    monkeypatch.setattr(orch, "execute_restricted_banking", _fake_exec_bank)
    ok_resp = await router._handle_bank_submit(
        state.session_id,
        "req-ok",
        {
            "is_synthetic_demo": True,
            "portal_url": "http://localhost:3000",
            "accountNumber": "000012345678",
        },
    )
    assert ok_resp["data"]["success"] is True
    assert ok_resp["data"]["section_title"] == "Section I: Document Upload"
    assert ok_resp["data"]["masked_account"] == "********5678"
    assert "000012345678" not in str(ok_resp)
    latest_state = await store.get_session(state.session_id)
    assert latest_state is not None
    assert "000012345678" not in str(latest_state.application_draft)


@pytest.mark.skipif(not _nssap_live(), reason="NSSAP dev server not running on localhost:3000")
@pytest.mark.asyncio
async def test_live_nssap_section_h_three_consecutive_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Execute 3 consecutive live Playwright Section H -> Section I runs on localhost:3000."""
    import uuid

    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_ALLOW_SYNTHETIC_BANKING", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "0")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")

    pdf_path = tmp_path / "demo_passbook.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n")

    user = profile_store.register_user(
        email=f"sec_h_live_{uuid.uuid4().hex[:8]}@example.com",
        password="Password123!",
        full_name="PRIYA SHARMA",
    )
    user_id = user["user_id"]
    token = user["token"]

    docs = [
        {
            "document_id": "doc-pb-live",
            "filename": "demo_passbook.pdf",
            "document_type": "bank_passbook",
            "category": "bank_passbook",
            "verified": True,
            "fields": {
                "account_holder_name": {"value": "PRIYA SHARMA"},
                "bank_name": {"value": "State Bank of India"},
                "branch_name": {"value": "VIJAYANAGAR BRANCH"},
                "ifsc_code": {"value": "SBIN0004128"},
            },
        }
    ]
    monkeypatch.setattr(profile_store, "list_documents", lambda uid: docs if uid == user_id else [])
    monkeypatch.setattr(
        profile_store,
        "get_document_file_path",
        lambda *, user_id, document_id: pdf_path if document_id == "doc-pb-live" else None,
    )

    for run_idx in range(1, 4):
        sstore = InMemorySessionStore()
        st = await sstore.create_session()
        sid = st.session_id
        router = WorkflowRouter(sstore)
        uniq = uuid.uuid4().hex[:6]

        await router._handle_form_navigate(
            sid, "n", {"target_portal": "nssap", "auth_token": token}, note=""
        )
        reg = await router._handle_portal_register(
            sid,
            "r",
            {
                "auth_token": token,
                "full_name": "Priya Sharma",
                "username": f"priya.h.{run_idx}.{uniq}",
                "email": f"sec_h_{run_idx}_{uniq}@example.com",
                "mobile": "9876543210",
                "password": "Password123!",
            },
        )
        assert reg["data"]["success"] is True

        orch = get_or_create_orchestrator(sid)

        def _goto_sec_h() -> None:
            page = orch._ensure_browser()
            if "/apply" not in (page.url or ""):
                page.goto("http://localhost:3000/apply", wait_until="networkidle")
            if page.locator("#bankAccountHolderName").count() == 0:
                bank_tab = page.locator("button:has-text('Bank')").first
                bank_tab.click()
            page.wait_for_selector("#bankAccountHolderName", timeout=5000)

        await orch._run_on_executor(_goto_sec_h)

        res = await orch.execute_restricted_banking(
            user_id=user_id,
            bank_values={
                "accountHolderName": "PRIYA SHARMA",
                "bankName": "State Bank of India",
                "branchName": "VIJAYANAGAR BRANCH",
                "ifscCode": "SBIN0004128",
                "accountNumber": "000012345678",
                "confirmAccountNumber": "000012345678",
                "accountType": "Savings",
                "branchAddress": "Vijayanagar, Bengaluru",
            },
            session_values={},
        )
        try:
            assert res.get("masked_account") == "********5678", f"Run {run_idx} failed: {res}"
            assert res.get("masked_readback", {}).get("accountNumber") == "********5678"
            assert "section i" in str(res.get("section_title") or "").lower(), f"Run {run_idx}: {res}"
        finally:
            await orch.shutdown()
