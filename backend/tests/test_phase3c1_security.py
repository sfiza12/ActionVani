"""Phase 3C.1 security, authentication lifecycle, and demo-isolation tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.ai_bridge import classify_user_intent
from app.main import app
from app.profile_store import ProfileStore
from app.receipt_store import receipt_store
from app.workflow_orchestrator import WorkflowOrchestrator


def test_signup_password_policy_duplicate_login_logout_and_cross_user_isolation(
    tmp_path: Path, monkeypatch
) -> None:
    db_path = tmp_path / "profiles.db"
    up_dir = tmp_path / "uploads"
    isolated_store = ProfileStore(db_path=db_path, upload_dir=up_dir)
    monkeypatch.setattr("app.api_routes.profile_store", isolated_store)
    monkeypatch.setattr("app.profile_store.profile_store", isolated_store)

    with TestClient(app) as client:
        # Short password (<8) rejected consistently with Flutter signup policy
        short_pw = client.post(
            "/api/auth/register",
            json={"email": "a@example.com", "full_name": "Account A", "password": "short"},
        )
        assert short_pw.status_code in (400, 422)

        # Create Account A
        reg_a = client.post(
            "/api/auth/register",
            json={"email": "A@Example.com", "full_name": "Account A", "password": "Password123"},
        )
        assert reg_a.status_code == 200
        a_data = reg_a.json()
        a_tok = a_data["token"]
        assert a_data["email"] == "a@example.com"

        # Duplicate account rejected
        dup = client.post(
            "/api/auth/register",
            json={"email": "a@example.com", "full_name": "Account A2", "password": "Password123"},
        )
        assert dup.status_code == 409

        # Upload synthetic document to Account A
        up_a = client.post(
            "/api/documents/upload",
            content=b"%PDF-1.4\n%synthetic-a",
            headers={
                "Authorization": f"Bearer {a_tok}",
                "X-Filename": "income_a.pdf",
                "X-Document-Category": "income",
            },
        )
        assert up_a.status_code == 200
        doc_a_id = up_a.json()["document_id"]

        # Create owned receipt for Account A
        rec_a = receipt_store.create_demo_receipt(
            submission_id="sub_3c1_owned_a",
            portal_message="Submitted",
            note="Test",
            user_id=a_data["user_id"],
        )
        assert rec_a is not None

        # Logout revokes Account A token
        out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {a_tok}"})
        assert out.status_code == 200
        assert out.json()["logged_out"] is True
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {a_tok}"}).status_code == 401
        assert client.get("/api/documents", headers={"Authorization": f"Bearer {a_tok}"}).status_code == 401

        # Invalid password rejected
        bad_login = client.post(
            "/api/auth/login",
            json={"email": "a@example.com", "password": "WrongPassword"},
        )
        assert bad_login.status_code == 401

        # Create Account B and verify cross-user isolation
        reg_b = client.post(
            "/api/auth/register",
            json={"email": "b@example.com", "full_name": "Account B", "password": "Password123"},
        )
        assert reg_b.status_code == 200
        b_tok = reg_b.json()["token"]
        assert client.get("/api/documents", headers={"Authorization": f"Bearer {b_tok}"}).json()["documents"] == []
        assert client.delete(f"/api/documents/{doc_a_id}", headers={"Authorization": f"Bearer {b_tok}"}).status_code == 404
        assert client.get("/api/receipts/sub_3c1_owned_a", headers={"Authorization": f"Bearer {b_tok}"}).status_code == 404

        # Log back into Account A and verify persistent documents & receipts remain
        login_a = client.post(
            "/api/auth/login",
            json={"email": "a@example.com", "password": "Password123"},
        )
        assert login_a.status_code == 200
        a_tok_2 = login_a.json()["token"]
        assert a_tok_2 != a_tok
        docs_a = client.get("/api/documents", headers={"Authorization": f"Bearer {a_tok_2}"}).json()["documents"]
        assert len(docs_a) == 1
        assert docs_a[0]["document_id"] == doc_a_id
        assert client.get("/api/receipts/sub_3c1_owned_a", headers={"Authorization": f"Bearer {a_tok_2}"}).status_code == 200


def test_token_expiry_and_legacy_plaintext_migration(tmp_path: Path) -> None:
    db_path = tmp_path / "migrate.db"
    up_dir = tmp_path / "up"

    # Create legacy schema with plaintext token row
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE users (
                user_id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE auth_tokens (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE documents (
                document_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                category TEXT NOT NULL,
                document_type TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                processing_status TEXT NOT NULL,
                is_mock INTEGER NOT NULL DEFAULT 1,
                extracted_fields_json TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE profile_fields (
                user_id TEXT NOT NULL,
                field_key TEXT NOT NULL,
                field_value TEXT NOT NULL,
                confidence REAL,
                source_document_id TEXT,
                source_page INTEGER DEFAULT 1,
                verified INTEGER NOT NULL DEFAULT 0,
                conflict_flag INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, field_key)
            );
            """
        )
        conn.execute(
            "INSERT INTO users VALUES ('u_leg', 'legacy@example.com', 'Legacy User', 'salt:hash', '2099-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO auth_tokens VALUES ('legacy-raw-token', 'u_leg', '2099-01-01T00:00:00+00:00')"
        )

    store = ProfileStore(db_path=db_path, upload_dir=up_dir)
    # Migrated legacy token still authenticates, but raw token is no longer stored in DB
    user = store.authenticate_token("legacy-raw-token")
    assert user is not None and user["user_id"] == "u_leg"
    with sqlite3.connect(db_path) as conn:
        raw_rows = conn.execute("SELECT token FROM auth_tokens").fetchall()
        assert raw_rows[0][0] != "legacy-raw-token"

    # Expired token is rejected
    expired_store = ProfileStore(db_path=tmp_path / "exp.db", upload_dir=up_dir, token_ttl_seconds=-10)
    reg = expired_store.register_user(email="exp@example.com", full_name="Expired", password="Password123")
    assert expired_store.authenticate_token(reg["token"]) is None


def test_preview_banking_redaction_and_nssap_invalidation() -> None:
    blocks: list[dict[str, Any]] = [
        {
            "title": "Section H — Bank Details",
            "rows": [
                {"label": "Account Holder Name", "value": "Asha Rao"},
                {"label": "Bank Account Number", "value": "123456789012"},
                {"label": "Confirm Account Number", "value": "123456789012"},
                {"label": "IFSC Code", "value": "SBIN0001234"},
            ],
        }
    ]
    sanitized = WorkflowOrchestrator._sanitize_preview_blocks(blocks)
    rows = {r["label"]: r["value"] for r in sanitized[0]["rows"]}
    assert rows["Account Holder Name"] == "Asha Rao"
    assert "123456789012" not in rows["Bank Account Number"]
    assert rows["Bank Account Number"].endswith("9012")
    assert rows["Confirm Account Number"] == "[MASKED]"
    assert rows["IFSC Code"] == "SBINXXXX234"

    orch = WorkflowOrchestrator("3c1-invalidation")
    orch._nssap_review_confirmed = True
    orch._nssap_captcha_verified = True
    orch._nssap_declaration_accepted = True
    orch._nssap_preview_fingerprint = "abc123"
    orch._invalidate_nssap_review_and_consent()
    assert orch._nssap_review_confirmed is False
    assert orch._nssap_captcha_verified is False
    assert orch._nssap_declaration_accepted is False
    assert orch._nssap_preview_fingerprint is None


def test_no_silent_intent_mock_fallback_in_live_mode(monkeypatch) -> None:
    monkeypatch.delenv("ACTIONVANI_USE_MOCK_AI", raising=False)
    monkeypatch.delenv("AI_USE_MOCK", raising=False)

    def _boom(_transcript: str) -> dict[str, Any]:
        raise RuntimeError("MuRIL unavailable offline")

    monkeypatch.setattr("backend.ai.intent.service.classify_intent", _boom)
    res = classify_user_intent("I want to apply for a scholarship")
    assert res["status"] == "failed"
    assert res["is_mock"] is False
    assert res["confidence"] is None
    assert "unavailable" in res["error_message"].lower()
