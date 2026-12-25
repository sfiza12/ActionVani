"""Phase 4C tests: restricted-utterance LLM bypass, portal account ownership, context isolation."""

from __future__ import annotations

import pytest

from app.conversational_reasoner import ConversationalReasoner, ReasoningContext
from app.profile_store import ProfileStore
from app.workflow_orchestrator import WorkflowOrchestrator


def test_restricted_utterances_bypass_llm_completely(monkeypatch):
    monkeypatch.setenv("ACTIONVANI_CONVERSATIONAL_LLM", "1")
    reasoner = ConversationalReasoner()

    # 1. Sensitive pending field (password / accountNumber)
    dec_pw = reasoner.reason(
        ReasoningContext(
            user_message="MyPass@1234",
            workflow_phase="WAIT_FOR_MISSING_INFORMATION",
            pending_field="loginPassword",
            expected_type="password",
        )
    )
    assert dec_pw.provider == "deterministic_restricted_bypass"
    assert reasoner.llm_invocation_count == 0

    # 2. Embedded Aadhaar number in utterance
    dec_aadhaar = reasoner.reason(
        ReasoningContext(
            user_message="My aadhaar is 1234 5678 9012",
            workflow_phase="WAIT_FOR_MISSING_INFORMATION",
            pending_field="studentName",
            expected_type="text",
        )
    )
    assert dec_aadhaar.provider == "deterministic_restricted_bypass"
    assert reasoner.llm_invocation_count == 0

    # 3. Embedded IFSC code in utterance
    dec_ifsc = reasoner.reason(
        ReasoningContext(
            user_message="Use IFSC SBIN0001234",
            workflow_phase="WAIT_FOR_MISSING_INFORMATION",
            pending_field="annualFamilyIncome",
            expected_type="number",
        )
    )
    assert dec_ifsc.provider == "deterministic_restricted_bypass"
    assert reasoner.llm_invocation_count == 0


def test_portal_account_rejects_cross_user_hijack(tmp_path):
    store = ProfileStore(db_path=tmp_path / "p4c.db", upload_dir=tmp_path / "uploads")
    u1 = store.register_user(email="a@example.com", password="StrongPass!23", full_name="Applicant A")
    u2 = store.register_user(email="b@example.com", password="StrongPass!23", full_name="Applicant B")

    store.link_portal_account(
        user_id=u1["user_id"],
        portal_origin="http://localhost:3000",
        portal_username="priya.nssap.2026",
    )
    with pytest.raises(ValueError, match="already linked"):
        store.link_portal_account(
            user_id=u2["user_id"],
            portal_origin="http://localhost:3000",
            portal_username="priya.nssap.2026",
        )


def test_orchestrator_user_binding_and_context_reset():
    orch = WorkflowOrchestrator("sess-iso-1", headless=True)
    orch.bind_user("usr_A")
    assert orch._owner_user_id == "usr_A"
    orch.bind_user("usr_B")
    assert orch._owner_user_id == "usr_B"
