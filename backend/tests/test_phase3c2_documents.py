"""Phase 3C.2 document intelligence, OCR normalization, academic isolation, and security tests."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.candidate_resolver import build_section_candidate_values
from app.main import app
from app.profile_store import ProfileStore
from app.workflow_orchestrator import WorkflowOrchestrator
from app.workflow_router import WorkflowRouter
from app.session_protocol import SessionEnvelope
from app.session_store import InMemorySessionStore
from backend.ai.common.schemas import DocumentType
from backend.ai.ocr.document_extractor import document_extractor


def test_ocr_key_normalization_and_academic_year_vs_passing_year(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(db_path=tmp_path / "p.db", upload_dir=tmp_path / "up")
    monkeypatch.setattr("app.profile_store.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    user = store.register_user(
        email="norm@example.com", full_name="Norm User", password="Password123"
    )
    uid = user["user_id"]

    # Class 10 uses extractor keys (max_marks, total_marks, institution_name, year_of_passing)
    d10 = store.save_uploaded_document(
        user_id=uid,
        filename="10th_marks.png",
        mime_type="image/png",
        raw_bytes=b"\x89PNG\r\n\x1a\n10",
        category="academic",
        extraction={
            "document_type": "marks_card",
            "academic_level": "class_10",
            "is_mock": False,
            "extracted_fields": {
                "board_university": {"value": "KSEEB", "confidence": 0.9},
                "roll_number": {"value": "20220845192", "confidence": 0.9},
                "max_marks": {"value": "625", "confidence": 0.9},
                "total_marks": {"value": "579", "confidence": 0.9},
                "year_of_passing": {"value": "2022", "confidence": 0.9},
                "institution_name": {"value": "Vijayanagar High School", "confidence": 0.9},
            },
        },
    )
    # Class 12 uses distinct marks & school
    d12 = store.save_uploaded_document(
        user_id=uid,
        filename="12th_marks.png",
        mime_type="image/png",
        raw_bytes=b"\x89PNG\r\n\x1a\n12",
        category="academic",
        extraction={
            "document_type": "marks_card",
            "academic_level": "class_12",
            "is_mock": False,
            "extracted_fields": {
                "board_university": {"value": "KSEAB", "confidence": 0.9},
                "roll_number": {"value": "20249203258", "confidence": 0.9},
                "max_marks": {"value": "600", "confidence": 0.9},
                "total_marks": {"value": "512", "confidence": 0.9},
                "year_of_passing": {"value": "2024", "confidence": 0.9},
                "institution_name": {"value": "St Francis PU College", "confidence": 0.9},
            },
        },
    )
    # Bonafide has academic_year (must NOT become year_of_passing) + registration_number
    dbon = store.save_uploaded_document(
        user_id=uid,
        filename="bonafide.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4 bon",
        category="bonafide",
        extraction={
            "document_type": "bonafide_certificate",
            "academic_level": "current_education",
            "is_mock": False,
            "extracted_fields": {
                "institution_name": {"value": "Government Engineering College", "confidence": 0.9},
                "course_class": {"value": "B.E. CSE", "confidence": 0.9},
                "registration_number": {"value": "1GE24CS084", "confidence": 0.9},
                "academic_year": {"value": "2024-2025", "confidence": 0.9},
                "semester": {"value": "1st Year", "confidence": 0.9},
            },
        },
    )

    # Unverified OCR must NOT auto-fill
    pre_10 = build_section_candidate_values(
        user_id=uid, session_values={}, section_title="Class 10 Details"
    )
    assert pre_10.resolved_values == {}
    assert len(pre_10.unverified_candidates) >= 1

    # Verify all three documents -> no false conflicts between Class 10, 12, and current education
    for doc_id in (d10["document_id"], d12["document_id"], dbon["document_id"]):
        store.verify_document_fields(user_id=uid, document_id=doc_id, corrected_fields={})

    profile = store.get_profile_for_scheme(user_id=uid, scheme="ssp")
    assert profile["conflicts"] == []

    res_10 = build_section_candidate_values(
        user_id=uid, session_values={}, section_title="Class 10 Details"
    )
    assert res_10.resolved_values["tenthMaxMarks"] == "625"
    assert res_10.resolved_values["tenthMarksObtained"] == "579"
    assert res_10.resolved_values["tenthSchoolName"] == "Vijayanagar High School"
    assert res_10.resolved_values["tenthYearOfPassing"] == "2022"

    res_12 = build_section_candidate_values(
        user_id=uid, session_values={}, section_title="Class 12 Details"
    )
    assert res_12.resolved_values["twelfthMaxMarks"] == "600"
    assert res_12.resolved_values["twelfthMarksObtained"] == "512"
    assert res_12.resolved_values["twelfthSchoolName"] == "St Francis PU College"
    assert res_12.resolved_values["twelfthYearOfPassing"] == "2024"

    res_cur = build_section_candidate_values(
        user_id=uid, session_values={}, section_title="Current Education"
    )
    assert res_cur.resolved_values["institutionName"] == "Government Engineering College"
    assert res_cur.resolved_values["enrollmentNumber"] == "1GE24CS084"
    assert res_cur.resolved_values["academicYear"] == "2024-2025"
    assert "tenthYearOfPassing" not in res_cur.resolved_values


def test_category_hint_propagation_and_mismatch_detection() -> None:
    res = document_extractor.extract(
        "Government of India\nUnique Identification Authority of India\nPriya Sharma\nDOB: 14/08/2006\nFEMALE",
        [],
        category_hint="income",
    )
    assert res.document_type == DocumentType.AADHAAR
    assert res.category_mismatch is True
    assert res.expected_category == "income"
    assert res.requires_user_review is True
    assert "does not match" in (res.category_mismatch_message or "")

    # Domicile & Bonafide & College ID extraction
    dom = document_extractor.extract(
        "Domicile Certificate\nCertificate No: DOM/2025/991\nName: Asha Rao\nAddress: #12 MG Road, Mysuru, Karnataka 570001\nDate: 10/01/2025",
        [],
    )
    assert dom.document_type == DocumentType.DOMICILE_CERTIFICATE
    assert dom.extracted_fields["certificate_number"].value == "DOM/2025/991"


def test_persistent_storage_legacy_fallback_and_ai_readiness(tmp_path: Path) -> None:
    store = ProfileStore(db_path=tmp_path / "p.db", upload_dir=tmp_path / "persistent_up")
    assert "persistent_up" in str(store._upload_dir)

    user = store.register_user(email="pers@example.com", full_name="Pers", password="Password123")
    doc = store.save_uploaded_document(
        user_id=user["user_id"],
        filename="inc.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\nhello",
        category="income",
        extraction={"document_type": "income_certificate", "is_mock": False, "extracted_fields": {"annual_income": "96000"}},
    )
    # Restart recovery
    store2 = ProfileStore(db_path=tmp_path / "p.db", upload_dir=tmp_path / "persistent_up")
    path = store2.get_document_file_path(user_id=user["user_id"], document_id=doc["document_id"])
    assert path is not None and path.is_file()

    # Cross-user isolation
    user_b = store2.register_user(email="other@example.com", full_name="Other", password="Password123")
    assert store2.get_document_file_path(user_id=user_b["user_id"], document_id=doc["document_id"]) is None

    with TestClient(app) as client:
        ready = client.get("/api/ai/readiness")
        assert ready.status_code == 200
        body = ready.json()
        assert body["backend_server"] == "ready"
        assert "ocr" in body["models"] and "intent" in body["models"] and "speech" in body["models"]


def test_synthetic_banking_client_flag_rejected_for_non_fixture_over_plaintext(
    monkeypatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_ALLOW_SYNTHETIC_BANKING", "1")

    async def _run() -> dict[str, Any]:
        store = InMemorySessionStore()
        session = await store.create_session()
        router = WorkflowRouter(store)
        router._session_users[session.session_id] = "usr_test"
        router._session_transport_encrypted[session.session_id] = False
        return await router.handle_envelope(
            None,
            SessionEnvelope.model_validate(
                {
                    "event": "bank.submit",
                    "session_id": session.session_id,
                    "request_id": "r-bank",
                    "data": {
                        "is_synthetic_demo": True,
                        "bankAccountHolderName": "Real Person",
                        "bankName": "State Bank of India",
                        "branchName": "Main",
                        "bankIfscCode": "SBIN0004128",
                        "bankAccountNumber": "98765432109876",  # Non-fixture arbitrary account
                        "bankConfirmAccountNumber": "98765432109876",
                        "bankAccountType": "Savings",
                    },
                }
            ),
        )

    import asyncio

    resp = asyncio.run(_run())
    assert resp["event"] == "bank.submit_result"
    assert resp["data"]["success"] is False
    assert resp["data"]["requires_manual_browser"] is True


def test_real_demonstration_pdfs_upload_verify_and_resolve(tmp_path: Path, monkeypatch) -> None:
    sample_dir = Path(__file__).resolve().parents[2] / "sample documents"
    if not sample_dir.is_dir():
        return  # Skip gracefully only if sample documents dir is absent in CI

    store = ProfileStore(db_path=tmp_path / "demo_e2e.db", upload_dir=tmp_path / "demo_up")
    monkeypatch.setattr("app.api_routes.profile_store", store)
    monkeypatch.setattr("app.profile_store.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    with TestClient(app) as client:
        reg = client.post(
            "/api/auth/register",
            json={"email": "priya.demo@example.com", "full_name": "Priya Sharma", "password": "Password123"},
        )
        assert reg.status_code == 200
        tok = reg.json()["token"]
        uid = reg.json()["user_id"]
        headers = {"Authorization": f"Bearer {tok}"}

        uploads = [
            ("sample Aadhar card.pdf", "identity"),
            ("sample class 10 marks card.pdf", "academic"),
            ("sample class 12 marks card.pdf", "academic"),
            ("sample bonafide certificate.pdf", "bonafide"),
            ("sample income and caste certificate.pdf", "income"),
        ]
        for fname, cat in uploads:
            fpath = sample_dir / fname
            up = client.post(
                "/api/documents/upload",
                content=fpath.read_bytes(),
                headers={**headers, "X-Filename": fname, "X-Document-Category": cat},
            )
            assert up.status_code == 200
            doc_id = up.json()["document_id"]
            ver = client.put(
                f"/api/documents/{doc_id}/verify",
                headers=headers,
                json={"corrected_fields": {}},
            )
            assert ver.status_code == 200

        p_res = build_section_candidate_values(user_id=uid, session_values={}, section_title="Personal Details")
        assert "priya" in str(p_res.resolved_values.get("studentName", "")).lower()
        assert p_res.resolved_values.get("gender") == "Female"

        c10 = build_section_candidate_values(user_id=uid, session_values={}, section_title="Class 10 Details")
        assert c10.resolved_values.get("tenthYearOfPassing") == "2022"
        assert c10.resolved_values.get("tenthMaxMarks") == "625"

        c12 = build_section_candidate_values(user_id=uid, session_values={}, section_title="Class 12 Details")
        assert c12.resolved_values.get("twelfthYearOfPassing") == "2024"
        assert c12.resolved_values.get("twelfthMaxMarks") == "600"
        assert c12.resolved_values.get("twelfthMarksObtained") == "512"

        cur = build_section_candidate_values(user_id=uid, session_values={}, section_title="Current Education")
        assert cur.resolved_values.get("enrollmentNumber") == "1GE24CS084"
        assert cur.resolved_values.get("academicYear") == "2024-2025"

        fam = build_section_candidate_values(user_id=uid, session_values={}, section_title="Family & Income Details")
        assert fam.resolved_values.get("totalAnnualFamilyIncome") == "96000"
