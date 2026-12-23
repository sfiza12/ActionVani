"""Phase 5 backend tests: personal info profile editing, document category update, and application tracking."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api_routes import router
from app.profile_store import ProfileStore


def _make_client(tmp_path, monkeypatch) -> tuple[TestClient, ProfileStore]:
    store = ProfileStore(db_path=tmp_path / "p5.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.api_routes.profile_store", store)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app), store


def test_update_profile_enforces_provenance_and_blocks_sensitive_fields(tmp_path, monkeypatch):
    client, store = _make_client(tmp_path, monkeypatch)
    reg = client.post(
        "/api/auth/register",
        json={"email": "priya.p5@example.com", "full_name": "Priya", "password": "StrongPass!23"},
    )
    assert reg.status_code == 200
    token = reg.json()["token"]
    uid = reg.json()["user_id"]

    resp = client.put(
        "/api/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "account_full_name": "Priya Sharma",
            "fields": {
                "full_name": "Priya Sharma",
                "mobile": "9876543210",
                "email": "attacker@evil.com",
                "accountNumber": "123456789012",
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "full_name" in body["updated_keys"]
    assert "mobile" in body["updated_keys"]
    assert "email" in body["rejected_keys"]
    assert "accountNumber" in body["rejected_keys"]
    assert body["profile"]["fields"]["full_name"]["value"] == "Priya Sharma"
    assert body["profile"]["fields"]["mobile"]["value"] == "9876543210"
    assert "accountNumber" not in body["profile"]["fields"]

    # Confirm user-confirmed provenance stored in DB
    with store._connect() as conn:
        row = conn.execute(
            "SELECT source_document_id, verified FROM profile_fields WHERE user_id = ? AND field_key = 'full_name'",
            (uid,),
        ).fetchone()
        assert row is not None
        assert row["source_document_id"] == "user_confirmed"
        assert row["verified"] == 1


def test_update_document_category_and_list_applications_isolated_per_user(tmp_path, monkeypatch):
    client, store = _make_client(tmp_path, monkeypatch)
    u1 = client.post(
        "/api/auth/register",
        json={"email": "u1@example.com", "full_name": "User One", "password": "StrongPass!23"},
    ).json()
    u2 = client.post(
        "/api/auth/register",
        json={"email": "u2@example.com", "full_name": "User Two", "password": "StrongPass!23"},
    ).json()

    doc = store.save_uploaded_document(
        user_id=u1["user_id"],
        filename="doc1.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="other",
        extraction={"document_type": "aadhaar", "extracted_fields": {}},
    )
    patch_ok = client.patch(
        f"/api/documents/{doc['document_id']}/category",
        headers={"Authorization": f"Bearer {u1['token']}"},
        json={"category": "identity"},
    )
    assert patch_ok.status_code == 200
    assert patch_ok.json()["category"] == "identity"

    patch_forbidden = client.patch(
        f"/api/documents/{doc['document_id']}/category",
        headers={"Authorization": f"Bearer {u2['token']}"},
        json={"category": "academic"},
    )
    assert patch_forbidden.status_code == 404

    store.upsert_application_record(
        application_id=f"{u1['user_id']}:nssap:s1",
        user_id=u1["user_id"],
        current_section="Section B: Address and Contact Information",
        completed_sections=["Section A"],
        missing_fields=["commPinCode"],
        workflow_state="WAIT_FOR_MISSING_INFORMATION",
        status_message="Waiting for PIN code.",
    )
    apps_u1 = client.get("/api/applications", headers={"Authorization": f"Bearer {u1['token']}"})
    apps_u2 = client.get("/api/applications", headers={"Authorization": f"Bearer {u2['token']}"})
    assert apps_u1.status_code == 200
    assert len(apps_u1.json()["applications"]) == 1
    assert apps_u1.json()["applications"][0]["current_section"] == "Section B: Address and Contact Information"
    assert apps_u2.json()["applications"] == []
