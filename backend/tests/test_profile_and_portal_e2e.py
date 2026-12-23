"""End-to-end tests for persistent user auth, document vault, profile preload, and demo portal upload."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.main import app
from app.profile_store import ProfileStore
import app.api_routes as api_routes_module
import app.workflow_router as workflow_router_module
from app.session_protocol import SessionEnvelope
from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter


def _use_isolated_store(tmp_path: Path, monkeypatch) -> ProfileStore:
    store = ProfileStore(
        db_path=tmp_path / "profiles.db",
        upload_dir=tmp_path / "uploads",
    )
    monkeypatch.setattr(api_routes_module, "profile_store", store)
    monkeypatch.setattr(workflow_router_module, "profile_store", store)
    return store


def test_auth_document_vault_isolation_and_conflict_detection(tmp_path: Path, monkeypatch) -> None:
    _use_isolated_store(tmp_path, monkeypatch)
    monkeypatch.setattr(
        api_routes_module,
        "extract_uploaded_document",
        lambda _path: {
            "status": "success",
            "extracted_fields": {
                "name": "Asha Rao",
                "dob": "2002-04-23",
                "gender": "female",
            },
            "is_mock": False,
            "confidence": 0.92,
            "source_page": 1,
        },
    )

    client = TestClient(app)

    # Unauthenticated access is rejected.
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/documents").status_code == 401

    # Register user A.
    reg_a = client.post(
        "/api/auth/register",
        json={
            "email": "asha@example.com",
            "full_name": "Asha Rao",
            "password": "StrongPassword123",
        },
    )
    assert reg_a.status_code == 200
    token_a = reg_a.json()["token"]
    assert reg_a.json()["email"] == "asha@example.com"

    # Duplicate email returns 409.
    dup = client.post(
        "/api/auth/register",
        json={
            "email": "asha@example.com",
            "full_name": "Asha Rao",
            "password": "StrongPassword123",
        },
    )
    assert dup.status_code == 409

    # Wrong password returns 401; valid login returns token.
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "wrong"},
    )
    assert bad_login.status_code == 401

    ok_login = client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "StrongPassword123"},
    )
    assert ok_login.status_code == 200
    headers_a = {"Authorization": f"Bearer {ok_login.json()['token']}"}

    # Upload first document for user A.
    up1 = client.post(
        "/api/documents/upload",
        headers={
            **headers_a,
            "X-Filename": "id_card.png",
            "X-Document-Category": "identity",
        },
        content=b"\x89PNG\r\n\x1a\nfake-image-bytes",
    )
    assert up1.status_code == 200
    doc1_id = up1.json()["document_id"]
    assert up1.json()["verified"] is False
    assert up1.json()["fields"]["full_name"]["value"] == "Asha Rao"

    # Verify & correct field.
    ver1 = client.put(
        f"/api/documents/{doc1_id}/verify",
        headers=headers_a,
        json={"corrected_fields": {"full_name": "Asha R. Rao", "address": "Bengaluru"}},
    )
    assert ver1.status_code == 200
    assert ver1.json()["verified"] is True
    assert ver1.json()["fields"]["full_name"]["value"] == "Asha R. Rao"

    # Upload second document with conflicting name to verify conflict detection.
    monkeypatch.setattr(
        api_routes_module,
        "extract_uploaded_document",
        lambda _path: {
            "status": "success",
            "extracted_fields": {"full_name": "Asha Sharma"},
            "is_mock": False,
            "confidence": 0.88,
            "source_page": 1,
        },
    )
    up2 = client.post(
        "/api/documents/upload",
        headers={
            **headers_a,
            "X-Filename": "marksheet.png",
            "X-Document-Category": "academic",
        },
        content=b"\x89PNG\r\n\x1a\nsecond-image-bytes",
    )
    assert up2.status_code == 200
    doc2_id = up2.json()["document_id"]

    profile = client.get("/api/profile?scheme=ssp", headers=headers_a)
    assert profile.status_code == 200
    pdata = profile.json()
    assert pdata["fields"]["address"]["value"] == "Bengaluru"
    assert "full_name" in pdata["conflicts"]

    # Register user B and confirm user isolation on user A's documents.
    reg_b = client.post(
        "/api/auth/register",
        json={
            "email": "bharat@example.com",
            "full_name": "Bharat",
            "password": "StrongPassword123",
        },
    )
    assert reg_b.status_code == 200
    headers_b = {"Authorization": f"Bearer {reg_b.json()['token']}"}
    assert client.delete(f"/api/documents/{doc1_id}", headers=headers_b).status_code == 404
    assert (
        client.put(
            f"/api/documents/{doc1_id}/verify",
            headers=headers_b,
            json={"corrected_fields": {"name": "Tampered"}},
        ).status_code
        == 404
    )

    # User A can delete doc2.
    assert client.delete(f"/api/documents/{doc2_id}", headers=headers_a).status_code == 200
    assert len(client.get("/api/documents", headers=headers_a).json()["documents"]) == 1
    assert token_a != ok_login.json()["token"]


def test_demo_scholarship_portal_route_has_file_upload_input() -> None:
    client = TestClient(app)
    resp = client.get("/demo/scholarship")
    assert resp.status_code == 200
    assert 'id="supporting_document"' in resp.text
    assert 'type="file"' in resp.text


def test_profile_preload_and_playwright_document_upload_e2e(tmp_path: Path, monkeypatch) -> None:
    store_profile = _use_isolated_store(tmp_path, monkeypatch)
    user = store_profile.register_user(
        email="priyanka@example.com",
        full_name="Priyanka Mandloi",
        password="StrongPassword123",
    )
    doc = store_profile.save_uploaded_document(
        user_id=user["user_id"],
        filename="bonafide.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n%fake-demo-pdf",
        category="academic",
        extraction={
            "extracted_fields": {
                "name": "Priyanka Mandloi",
                "dob": "2002-04-23",
                "gender": "female",
                "address": "Indore, MP",
            },
            "is_mock": False,
            "confidence": 0.95,
            "source_page": 1,
        },
    )
    store_profile.verify_document_fields(
        user_id=user["user_id"],
        document_id=doc["document_id"],
        corrected_fields={
            "name": "Priyanka Mandloi",
            "dob": "2002-04-23",
            "gender": "female",
            "address": "Indore, MP",
        },
    )

    async def scenario() -> dict[str, Any]:
        session_store = InMemorySessionStore()
        session = await session_store.create_session()
        router = WorkflowRouter(session_store)
        sid = session.session_id

        try:
            preload_resp = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate(
                    {
                        "event": "profile.preload",
                        "session_id": sid,
                        "request_id": "req-preload",
                        "data": {"auth_token": user["token"], "scheme": "ssp"},
                    }
                ),
            )
            assert preload_resp["event"] == "profile.preload_result"
            assert set(preload_resp["data"]["preloaded_fields"]) >= {
                "name",
                "dob",
                "gender",
                "address",
            }

            nav_resp = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate(
                    {
                        "event": "form.navigate",
                        "session_id": sid,
                        "request_id": "req-nav",
                        "data": {},
                    }
                ),
            )
            assert nav_resp["event"] == "form.navigate_result"

            extract_resp = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate(
                    {
                        "event": "form.extract",
                        "session_id": sid,
                        "request_id": "req-extract",
                        "data": {},
                    }
                ),
            )
            assert extract_resp["event"] == "form.extract_result"
            assert extract_resp["data"]["progress"]["fields_discovered"] >= 5

            fill_resp = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate(
                    {
                        "event": "form.fill",
                        "session_id": sid,
                        "request_id": "req-fill",
                        "data": {},
                    }
                ),
            )
            assert fill_resp["event"] == "form.fill_result"
            assert fill_resp["data"]["progress"]["documents_uploaded"] == 1
            assert fill_resp["data"]["progress"]["fields_filled"] >= 3
            assert "name" not in fill_resp["data"]["missing_fields"]
            return fill_resp
        finally:
            await workflow_router_module.close_orchestrator(sid)

    result = asyncio.run(scenario())
    assert result["data"]["fill_success"] is True


def test_ocr_separates_mother_father_and_student_name() -> None:
    import importlib.util

    mod_path = Path(__file__).resolve().parents[1] / "ai" / "ocr" / "document_extractor.py"
    spec = importlib.util.spec_from_file_location("av_document_extractor_test", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    document_extractor = mod.document_extractor

    sample_text = (
        "BOARD OF SECONDARY EDUCATION\n"
        "Mother's Name: Sunita Devi\n"
        "Father's Name: Ramesh Mandloi\n"
        "Student Name: Priyanka Mandloi\n"
        "Date of Birth: 23/04/2002\n"
    )
    res = document_extractor.extract(full_text=sample_text, text_blocks=[])
    assert res.extracted_fields["full_name"].value == "Priyanka Mandloi"
    assert res.extracted_fields["mother_name"].value == "Sunita Devi"
    assert res.extracted_fields["father_name"].value == "Ramesh Mandloi"
    assert res.extracted_fields["date_of_birth"].value == "23/04/2002"


def test_scheme_requirements_endpoint_and_status_check(tmp_path: Path, monkeypatch) -> None:
    store_profile = _use_isolated_store(tmp_path, monkeypatch)
    user = store_profile.register_user(
        email="req@example.com",
        full_name="Priyanka Mandloi",
        password="StrongPassword123",
    )
    doc = store_profile.save_uploaded_document(
        user_id=user["user_id"],
        filename="id.png",
        mime_type="image/png",
        raw_bytes=b"\x89PNG\r\n\x1a\nfake",
        category="identity",
        extraction={"extracted_fields": {"name": "Priyanka Mandloi", "dob": "2002-04-23"}},
    )
    store_profile.verify_document_fields(
        user_id=user["user_id"],
        document_id=doc["document_id"],
        corrected_fields={"name": "Priyanka Mandloi", "dob": "2002-04-23"},
    )

    client = TestClient(app)
    resp = client.get(
        "/api/schemes/ssp/requirements",
        headers={"Authorization": f"Bearer {user['token']}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    statuses = {r["draft_key"]: r["status"] for r in body["requirements"]}
    assert statuses["name"] == "available_verified"
    assert statuses["dob"] == "available_verified"
    assert statuses["study_mode"] == "missing"

    async def check_status() -> dict[str, Any]:
        session_store = InMemorySessionStore()
        session = await session_store.create_session()
        router = WorkflowRouter(session_store)
        return await router.handle_envelope(
            None,
            SessionEnvelope.model_validate(
                {
                    "event": "application.status_check",
                    "session_id": session.session_id,
                    "request_id": "req-status",
                    "data": {},
                }
            ),
        )

    status_resp = asyncio.run(check_status())
    assert status_resp["event"] == "application.status_result"
    assert "in progress" in status_resp["data"]["message"].lower()


def test_complete_28_step_document_first_acceptance_journey(tmp_path: Path, monkeypatch) -> None:
    import importlib.util

    mod_path = Path(__file__).resolve().parents[1] / "ai" / "ocr" / "document_extractor.py"
    spec = importlib.util.spec_from_file_location("av_document_extractor_e2e", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    extractor = mod.document_extractor

    db_path = tmp_path / "profiles.db"
    upload_dir = tmp_path / "uploads"
    store1 = ProfileStore(db_path=db_path, upload_dir=upload_dir)
    monkeypatch.setattr(api_routes_module, "profile_store", store1)
    monkeypatch.setattr(workflow_router_module, "profile_store", store1)

    client = TestClient(app)
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "e2e@example.com",
            "full_name": "Account Holder",
            "password": "StrongPassword123",
        },
    )
    assert reg.status_code == 200
    token = reg.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    synthetic_docs = [
        (
            "marksheet.png",
            "academic",
            "BOARD OF SECONDARY EDUCATION\n"
            "Marks Card\n"
            "Mother's Name: Sunita Devi\n"
            "Father's Name: Ramesh Mandloi\n"
            "Student Name: Priyanka Mandloi\n"
            "Date of Birth: 23/04/2002\n"
            "Registration No: REG2024001\n"
            "Roll No: 12345\n"
            "Total Marks: 480\n"
            "Percentage: 96%\n"
            "Result: PASS\n",
        ),
        (
            "income.png",
            "income",
            "INCOME CERTIFICATE\n"
            "Applicant Name: Priyanka Mandloi\n"
            "Annual Income: 85000\n"
            "Certificate No: INC202601\n",
        ),
        (
            "caste.png",
            "caste",
            "CASTE CERTIFICATE\n"
            "Applicant Name: Priyanka Mandloi\n"
            "Caste: OBC\n"
            "Certificate No: CST202602\n",
        ),
        (
            "passbook.png",
            "bank",
            "BANK PASSBOOK\n"
            "Account Holder: Priyanka Mandloi\n"
            "Bank Name: State Bank of India\n"
            "IFSC Code: SBIN0001234\n"
            "Account No: 123456789012\n",
        ),
    ]

    uploaded_ids: list[str] = []
    for fname, cat, text in synthetic_docs:
        res = extractor.extract(full_text=text, text_blocks=[])
        monkeypatch.setattr(
            api_routes_module,
            "extract_uploaded_document",
            lambda _p, _res=res: {
                "status": "success",
                "document_type": _res.document_type.value,
                "extracted_fields": {
                    k: {"field_name": k, "value": v.value, "confidence": 0.94}
                    for k, v in _res.extracted_fields.items()
                },
                "is_mock": False,
                "confidence": 0.94,
            },
        )
        up = client.post(
            "/api/documents/upload",
            headers={**headers, "X-Filename": fname, "X-Document-Category": cat},
            content=f"synthetic-{fname}".encode("utf-8"),
        )
        assert up.status_code == 200
        if fname == "passbook.png":
            # OCR masks account_number to last 4 digits; sensitive keys are excluded from profile_fields.
            assert res.extracted_fields["account_number"].value == "XXXX9012"
        uploaded_ids.append(up.json()["document_id"])

    # Simulate backend restart with a fresh ProfileStore pointing to the same SQLite DB & disk dir.
    store2 = ProfileStore(db_path=db_path, upload_dir=upload_dir)
    monkeypatch.setattr(api_routes_module, "profile_store", store2)
    monkeypatch.setattr(workflow_router_module, "profile_store", store2)

    listed = client.get("/api/documents", headers=headers).json()["documents"]
    assert len(listed) == 4
    preview = client.get(f"/api/documents/{uploaded_ids[0]}/file", headers=headers)
    assert preview.status_code == 200
    assert preview.content == b"synthetic-marksheet.png"

    # Verify fields (name, dob, gender, address) across profile without mother/father confusion.
    ver = client.put(
        f"/api/documents/{uploaded_ids[0]}/verify",
        headers=headers,
        json={
            "corrected_fields": {
                "name": "Priyanka Mandloi",
                "dob": "2002-04-23",
                "gender": "female",
                "address": "Indore, MP",
            }
        },
    )
    assert ver.status_code == 200

    profile_data = client.get("/api/profile?scheme=ssp", headers=headers).json()
    assert profile_data["fields"]["full_name"]["value"] == "Priyanka Mandloi"
    assert profile_data["fields"]["mother_name"]["value"] == "Sunita Devi"
    assert profile_data["fields"]["father_name"]["value"] == "Ramesh Mandloi"
    assert profile_data["fields"]["bank_name"]["value"] == "State Bank of India"
    assert "account_number" not in profile_data["fields"]

    # Run full Playwright workflow: preload -> navigate -> extract -> fill (missing study_mode)
    # -> user provides study_mode -> fill -> consent -> edit invalidates consent -> re-fill -> consent -> confirm.
    async def run_workflow() -> dict[str, Any]:
        session_store = InMemorySessionStore()
        session = await session_store.create_session()
        router = WorkflowRouter(session_store)
        sid = session.session_id
        try:
            preload = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "profile.preload",
                    "session_id": sid,
                    "request_id": "r1",
                    "data": {"auth_token": token, "scheme": "ssp"},
                }),
            )
            assert preload["event"] == "profile.preload_result"
            assert "name" in preload["data"]["preloaded_fields"]

            await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.navigate",
                    "session_id": sid,
                    "request_id": "r2",
                    "data": {},
                }),
            )
            await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.extract",
                    "session_id": sid,
                    "request_id": "r3",
                    "data": {},
                }),
            )
            fill1 = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.fill",
                    "session_id": sid,
                    "request_id": "r4",
                    "data": {},
                }),
            )
            assert fill1["data"]["progress"]["documents_uploaded"] == 4
            assert fill1["data"]["progress"]["fields_filled"] >= 2
            assert fill1["data"]["ready_for_review"] is False

            # User supplies missing study_mode and resumes without restarting session.
            sub_mode = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "user.text.submit",
                    "session_id": sid,
                    "request_id": "r5",
                    "data": {
                        "patch": {"study_mode": "regular"},
                        "revision": fill1["data"].get("revision") or preload["data"]["revision"],
                    },
                }),
            )
            assert sub_mode["event"] == "user.text.submit_result"

            fill2 = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.fill",
                    "session_id": sid,
                    "request_id": "r6",
                    "data": {},
                }),
            )
            assert fill2["event"] == "form.fill_result"

            consent1 = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "user.consent",
                    "session_id": sid,
                    "request_id": "r7",
                    "data": {"confirmed": True, "revision": sub_mode["data"]["revision"]},
                }),
            )
            assert consent1["event"] == "user.consent_result"
            old_conf_id = consent1["data"]["confirmation_id"]
            old_draft_rev = consent1["data"]["draft_revision"]

            # User edits address -> old confirmation must be rejected!
            edit_addr = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "user.text.submit",
                    "session_id": sid,
                    "request_id": "r8",
                    "data": {
                        "patch": {"address": "Bengaluru, KA"},
                        "revision": consent1["data"]["revision"],
                    },
                }),
            )
            stale_confirm = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "user.confirm",
                    "session_id": sid,
                    "request_id": "r9",
                    "data": {
                        "confirmation_id": old_conf_id,
                        "expected_draft_revision": old_draft_rev,
                    },
                }),
            )
            assert stale_confirm["event"] == "error"

            # Re-fill, re-consent, and confirm!
            await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.fill",
                    "session_id": sid,
                    "request_id": "r10",
                    "data": {},
                }),
            )
            consent2 = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "user.consent",
                    "session_id": sid,
                    "request_id": "r11",
                    "data": {"confirmed": True, "revision": edit_addr["data"]["revision"]},
                }),
            )
            assert consent2["data"]["ready_for_review"] is True
            confirm2 = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "user.confirm",
                    "session_id": sid,
                    "request_id": "r12",
                    "data": {
                        "confirmation_id": consent2["data"]["confirmation_id"],
                        "expected_draft_revision": consent2["data"]["draft_revision"],
                    },
                }),
            )
            return confirm2
        finally:
            await workflow_router_module.close_orchestrator(sid)

    final_confirm = asyncio.run(run_workflow())
    assert final_confirm["event"] == "form.confirm_result"
    assert final_confirm["data"]["outcome"] == "submitted"
    assert "local demonstration" in final_confirm["data"]["portal_message"].lower()


def test_phase10_ocr_error_recovery_and_partial_batch_isolation(tmp_path: Path, monkeypatch) -> None:
    _use_isolated_store(tmp_path, monkeypatch)
    client = TestClient(app)

    reg = client.post(
        "/api/auth/register",
        json={
            "email": "recovery@example.com",
            "full_name": "Priyanka Mandloi",
            "password": "StrongPassword123",
        },
    )
    assert reg.status_code == 200
    headers = {"Authorization": f"Bearer {reg.json()['token']}"}

    # Unsupported extension & empty payload return 400 cleanly.
    bad_ext = client.post(
        "/api/documents/upload",
        headers={**headers, "X-Filename": "malware.exe"},
        content=b"1234",
    )
    assert bad_ext.status_code == 400
    empty_file = client.post(
        "/api/documents/upload",
        headers={**headers, "X-Filename": "empty.png"},
        content=b"",
    )
    assert empty_file.status_code == 400

    # Simulate OCR failure on one corrupted PDF while valid docs succeed independently.
    def _ocr_with_one_failure(path: str) -> dict[str, Any]:
        if path.endswith("corrupt.pdf"):
            return {
                "status": "failed",
                "document_type": "other",
                "extracted_fields": {},
                "confidence": None,
                "is_mock": False,
                "manual_review_required": True,
                "fallback_reason": None,
                "ocr_engine": "easyocr",
                "ocr_status": "failed",
                "extraction_status": "failed",
                "page_count": 0,
                "processing_duration_ms": 5,
                "error_details": "Corrupted PDF header",
            }
        return {
            "status": "success",
            "document_type": "marks_card",
            "extracted_fields": {
                "full_name": {"field_name": "full_name", "value": "Priyanka Mandloi", "confidence": 0.96},
                "mother_name": {"field_name": "mother_name", "value": "Sunita Devi", "confidence": 0.95},
            },
            "confidence": 0.95,
            "is_mock": False,
            "ocr_engine": "easyocr",
            "ocr_status": "completed",
            "extraction_status": "completed",
            "page_count": 1,
            "processing_duration_ms": 12,
        }

    monkeypatch.setattr(api_routes_module, "extract_uploaded_document", _ocr_with_one_failure)

    fail_up = client.post(
        "/api/documents/upload",
        headers={**headers, "X-Filename": "corrupt.pdf", "X-Document-Category": "academic"},
        content=b"%PDF-corrupted",
    )
    assert fail_up.status_code == 200
    assert fail_up.json()["ocr_status"] == "failed"
    assert fail_up.json()["error_details"] == "Corrupted PDF header"

    ok_up = client.post(
        "/api/documents/upload",
        headers={**headers, "X-Filename": "valid_marksheet.png", "X-Document-Category": "academic"},
        content=b"\x89PNG\r\n\x1a\nvalid",
    )
    assert ok_up.status_code == 200
    assert ok_up.json()["ocr_status"] == "completed"
    assert ok_up.json()["fields"]["full_name"]["value"] == "Priyanka Mandloi"

    docs = client.get("/api/documents", headers=headers).json()["documents"]
    assert len(docs) == 2


def test_phase7_profile_autofill_without_user_text_submit_and_id_validation(tmp_path: Path, monkeypatch) -> None:
    import importlib.util

    mod_path = Path(__file__).resolve().parents[1] / "ai" / "ocr" / "document_extractor.py"
    spec = importlib.util.spec_from_file_location("av_document_extractor_p7", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.normalize_id_number("Please enter your Aadhaar number") is None
    assert mod.normalize_id_number("N/A") is None
    assert mod.normalize_id_number("123456") == "123456"

    store_profile = _use_isolated_store(tmp_path, monkeypatch)
    user = store_profile.register_user(
        email="autofill@example.com",
        full_name="Priyanka Mandloi",
        password="StrongPassword123",
    )
    doc = store_profile.save_uploaded_document(
        user_id=user["user_id"],
        filename="marksheet.png",
        mime_type="image/png",
        raw_bytes=b"\x89PNG\r\n\x1a\nfake",
        category="academic",
        extraction={
            "document_type": "marks_card",
            "extracted_fields": {
                "full_name": "Priyanka Mandloi",
                "dob": "23/04/2002",
                "gender": "female",
                "address": "Indore, MP",
            },
            "is_mock": False,
            "confidence": 0.95,
        },
    )

    async def scenario() -> None:
        session_store = InMemorySessionStore()
        session = await session_store.create_session()
        router = WorkflowRouter(session_store)
        sid = session.session_id
        try:
            await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.navigate",
                    "session_id": sid,
                    "request_id": "nav-1",
                    "data": {},
                }),
            )
            await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.extract",
                    "session_id": sid,
                    "request_id": "ext-1",
                    "data": {},
                }),
            )

            # 1. Unverified fields must NOT return missing_citizen_info error; they prompt verification.
            unverified_fill = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.fill",
                    "session_id": sid,
                    "request_id": "fill-unverified",
                    "data": {"auth_token": user["token"]},
                }),
            )
            assert unverified_fill["event"] == "form.fill_result"
            assert "verification" in unverified_fill["data"]["next_question"].lower()

            # 2. Once verified, form.fill auto-loads saved profile without manual user.text.submit!
            store_profile.verify_document_fields(
                user_id=user["user_id"],
                document_id=doc["document_id"],
                corrected_fields={
                    "full_name": "Priyanka Mandloi",
                    "dob": "23/04/2002",
                    "gender": "female",
                    "address": "Indore, MP",
                },
            )
            verified_fill = await router.handle_envelope(
                None,
                SessionEnvelope.model_validate({
                    "event": "form.fill",
                    "session_id": sid,
                    "request_id": "fill-verified",
                    "data": {"auth_token": user["token"]},
                }),
            )
            assert verified_fill["event"] == "form.fill_result"
            assert verified_fill["data"]["fill_success"] is True
            assert verified_fill["data"]["progress"]["fields_filled"] >= 4
            assert verified_fill["data"]["progress"]["documents_uploaded"] == 1
        finally:
            await workflow_router_module.close_orchestrator(sid)

    asyncio.run(scenario())
