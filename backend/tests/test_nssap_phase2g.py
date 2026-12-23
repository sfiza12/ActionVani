from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from app.banking_service import is_encrypted_transport
from app.main import app
from app.profile_store import ProfileStore
from app.receipt_store import DemoReceiptStore
from app.session_store import InMemorySessionStore
from app.workflow_orchestrator import WorkflowOrchestrator, is_nssap_demo_submission_enabled
from app.workflow_router import WorkflowRouter


def test_trusted_proxy_header_hardening(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACTIONVANI_TRUSTED_PROXIES", raising=False)
    # Untrusted client-supplied x-forwarded-proto must be rejected
    assert (
        is_encrypted_transport(
            scheme="ws",
            headers={"x-forwarded-proto": "https"},
            client_host="10.36.227.50",
        )
        is False
    )

    monkeypatch.setenv("ACTIONVANI_TRUSTED_PROXIES", "127.0.0.1,10.0.0.5")
    assert (
        is_encrypted_transport(
            scheme="ws",
            headers={"x-forwarded-proto": "https"},
            client_host="10.36.227.50",
        )
        is False
    )
    assert (
        is_encrypted_transport(
            scheme="ws",
            headers={"x-forwarded-proto": "https"},
            client_host="127.0.0.1",
        )
        is True
    )


def test_portal_receipt_store_integrity_and_cross_user_isolation(tmp_path: Path) -> None:
    store = DemoReceiptStore(
        db_path=tmp_path / "r.db",
        receipt_dir=tmp_path / "pdfs",
    )

    with pytest.raises(ValueError, match="not a valid PDF"):
        store.save_portal_pdf_receipt(
            receipt_id="AVSCH-2026-000001",
            user_id="user-a",
            session_id="sess-1",
            portal_id="nssap",
            reference_number="AVSCH-2026-000001",
            pdf_bytes=b"NOT A PDF FILE CONTENT",
        )

    with pytest.raises(ValueError, match="Invalid receipt_id"):
        store.save_portal_pdf_receipt(
            receipt_id="../escape",
            user_id="user-a",
            session_id="sess-1",
            portal_id="nssap",
            reference_number="AVSCH-2026-000001",
            pdf_bytes=b"%PDF-1.4\nvalid-pdf-bytes",
        )

    rec = store.save_portal_pdf_receipt(
        receipt_id="AVSCH-2026-000001",
        user_id="user-a",
        session_id="sess-1",
        portal_id="nssap",
        reference_number="AVSCH-2026-000001",
        pdf_bytes=b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF",
        filename="nssap_ack.pdf",
    )
    assert rec.file_size > 16
    assert len(rec.checksum_sha256) == 64
    assert store.get_portal_receipt(receipt_id="AVSCH-2026-000001", user_id="user-a") is not None
    # Cross-user access must be rejected
    assert store.get_portal_receipt(receipt_id="AVSCH-2026-000001", user_id="user-b") is None
    assert len(store.list_user_receipts("user-a")) == 1
    assert len(store.list_user_receipts("user-b")) == 0


def test_authenticated_receipt_download_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pstore = ProfileStore(db_path=tmp_path / "p.db", upload_dir=tmp_path / "u")
    user_a = pstore.register_user(full_name="User A", email="ua@example.com", password="Password123!")
    user_b = pstore.register_user(full_name="User B", email="ub@example.com", password="Password123!")
    tok_a = pstore.login_user(email="ua@example.com", password="Password123!")["token"]
    tok_b = pstore.login_user(email="ub@example.com", password="Password123!")["token"]

    rstore = DemoReceiptStore(db_path=tmp_path / "r.db", receipt_dir=tmp_path / "pdfs")
    rstore.save_portal_pdf_receipt(
        receipt_id="AVSCH-2026-000777",
        user_id=user_a["user_id"],
        session_id="sess-a",
        portal_id="nssap",
        reference_number="AVSCH-2026-000777",
        pdf_bytes=b"%PDF-1.4\nhello-receipt\n%%EOF",
    )

    import app.api_routes as ar

    monkeypatch.setattr(ar, "profile_store", pstore)
    monkeypatch.setattr(ar, "receipt_store", rstore)

    client = TestClient(app)
    assert client.get("/api/portal-receipts").status_code == 401
    assert (
        client.get(
            "/api/portal-receipts/AVSCH-2026-000777/download",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).status_code
        == 404
    )
    ok_resp = client.get(
        "/api/portal-receipts/AVSCH-2026-000777/download",
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.content.startswith(b"%PDF-1.4")


@pytest.mark.asyncio
async def test_submission_blocked_when_disabled_or_unconfirmed_and_single_use_enforced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.delenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", raising=False)
    assert is_nssap_demo_submission_enabled() is False

    store = InMemorySessionStore()
    state = await store.create_session()
    router = WorkflowRouter(store)
    router._session_users[state.session_id] = "user-2g"

    # Without confirmation_id -> rejected
    r_no_conf = await router._handle_submission_execute(
        state.session_id, "r1", {"confirmed": True}
    )
    assert r_no_conf["event"] == "error"
    assert r_no_conf["data"]["code"] == "invalid_confirmation"

    # Mint single-use confirmation bound to session & revision
    conf_state = await store.create_pending_confirmation(
        state.session_id, expected_revision=state.revision
    )
    cid = conf_state.pending_confirmation.confirmation_id  # type: ignore[union-attr]

    # With demo submission flag still disabled -> blocked inside orchestrator
    orch = WorkflowOrchestrator(state.session_id)
    import app.workflow_router as wr

    monkeypatch.setattr(
        wr,
        "get_or_create_orchestrator",
        lambda sid: orch if sid == state.session_id else WorkflowOrchestrator(sid),
    )

    r_disabled = await router._handle_submission_execute(
        state.session_id,
        "r2",
        {"confirmed": True, "confirmation_id": cid, "draft_revision": conf_state.draft_revision},
    )
    assert r_disabled["event"] == "error"
    assert r_disabled["data"]["code"] == "demo_submission_disabled"

    # Replay of already-consumed confirmation_id -> rejected
    r_replay = await router._handle_submission_execute(
        state.session_id,
        "r3",
        {"confirmed": True, "confirmation_id": cid, "draft_revision": conf_state.draft_revision},
    )
    assert r_replay["event"] == "error"
    assert r_replay["data"]["code"] == "submission_not_authorized"


@pytest.mark.asyncio
async def test_guarded_submission_and_retry_download_without_resubmission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "1")
    assert is_nssap_demo_submission_enabled() is True

    store = InMemorySessionStore()
    state = await store.create_session()
    conf_state = await store.create_pending_confirmation(
        state.session_id, expected_revision=state.revision
    )
    cid = conf_state.pending_confirmation.confirmation_id  # type: ignore[union-attr]

    router = WorkflowRouter(store)
    router._session_users[state.session_id] = "user-2g"
    orch = WorkflowOrchestrator(state.session_id)

    submit_calls = 0

    async def _fake_submit(*, user_id: str, authorization, draft_revision: int):
        nonlocal submit_calls
        submit_calls += 1
        assert authorization.consume(state.session_id, draft_revision) is True
        return {
            "success": True,
            "workflow_state": "SUBMISSION_SUCCESS",
            "reference_number": "AVSCH-2026-991122",
            "portal_status": "Submitted",
            "receipt_id": None,
            "acknowledgement_available": False,
            "portal_message": "Your application was submitted successfully, but I couldn't download the acknowledgement.",
        }

    async def _fake_retry(*, user_id: str):
        return {
            "success": True,
            "workflow_state": "SUBMISSION_SUCCESS",
            "reference_number": "AVSCH-2026-991122",
            "receipt_id": "AVSCH-2026-991122",
            "filename": "AVSCH-2026-991122.pdf",
            "checksum_sha256": "abc123",
            "acknowledgement_available": True,
            "portal_message": "Acknowledgement PDF downloaded and saved securely.",
        }

    monkeypatch.setattr(orch, "execute_nssap_demo_submission", _fake_submit)
    monkeypatch.setattr(orch, "retry_nssap_acknowledgement_download", _fake_retry)

    import app.workflow_router as wr

    monkeypatch.setattr(
        wr,
        "get_or_create_orchestrator",
        lambda sid: orch if sid == state.session_id else WorkflowOrchestrator(sid),
    )

    sub_resp = await router._handle_submission_execute(
        state.session_id,
        "r1",
        {"confirmed": True, "confirmation_id": cid, "draft_revision": conf_state.draft_revision},
    )
    assert sub_resp["event"] == "submission.result"
    assert sub_resp["data"]["reference_number"] == "AVSCH-2026-991122"
    assert sub_resp["data"]["acknowledgement_available"] is False
    assert submit_calls == 1

    # Retry download must NOT resubmit
    dl_resp = await router._handle_receipt_retry_download(state.session_id, "r2", {})
    assert dl_resp["event"] == "receipt.download_result"
    assert dl_resp["data"]["acknowledgement_available"] is True
    assert dl_resp["data"]["receipt_id"] == "AVSCH-2026-991122"
    assert submit_calls == 1
