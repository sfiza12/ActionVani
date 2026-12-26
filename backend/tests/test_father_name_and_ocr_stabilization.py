"""Regression tests for father's name OCR extraction, noise filtering, and semantic resolution."""

from __future__ import annotations

from pathlib import Path
import sys
import uuid

import pymupdf
import pytest

from ai.ocr.document_extractor import normalize_name
from ai.ocr.service import extract_document_information
from app.candidate_resolver import build_section_candidate_values, resolve_pending_field_candidates
from app.conversational_resolver import resolve_dropdown_option
from app.profile_store import ProfileStore


_SAMPLE_DOCS = Path(__file__).resolve().parents[2] / "sample documents"


def test_normalize_name_rejects_ocr_garbage_and_preserves_valid_names() -> None:
    assert normalize_name("RAMESH SHARMA") == "RAMESH SHARMA"
    assert normalize_name("Shri Ramesh Sharma") == "Ramesh Sharma"
    assert normalize_name("PRIYA SHARMA D/O RAMESH SHARMA") == "PRIYA SHARMA"

    # Corrupted OCR / hex / sentence / garbled single-char tokens must be rejected
    assert normalize_name("52444 35 30 3] 30 32") is None
    assert normalize_name("SHARMA (Mother Name) is a resident of #42,3RD CROSS") is None
    assert normalize_name("spodab B c") is None
    assert normalize_name("RE") is None
    assert normalize_name("HI") is None


def test_class10_marks_card_extracts_father_name_and_board() -> None:
    pdf_path = _SAMPLE_DOCS / "sample class 10 marks card.pdf"
    if not pdf_path.is_file():
        pytest.skip("Sample Class 10 marks card PDF not present.")
    res = extract_document_information(str(pdf_path))
    fields = res.get("extracted_fields") or {}
    assert fields.get("father_name", {}).get("value") == "RAMESH SHARMA"
    assert fields.get("mother_name", {}).get("value") == "SUNITA SHARMA"
    assert "Karnataka" in str(fields.get("board_university", {}).get("value") or "")


def test_conversational_resolver_maps_caste_iiib_and_distinction() -> None:
    cat_opts = [
        {"value": "", "label": "-- Select Category --"},
        {"value": "General", "label": "General"},
        {"value": "OBC", "label": "OBC"},
        {"value": "SC", "label": "SC"},
        {"value": "ST", "label": "ST"},
        {"value": "EWS", "label": "EWS"},
    ]
    res_cat = resolve_dropdown_option("IIIB", cat_opts)
    assert res_cat.matched_value == "OBC"

    res_opts = [
        {"value": "Passed", "label": "Passed"},
        {"value": "Passed with Distinction", "label": "Passed with Distinction"},
        {"value": "Compartment Cleared", "label": "Compartment Cleared"},
    ]
    res_dist = resolve_dropdown_option("DISTINCTION", res_opts)
    assert res_dist.matched_value == "Passed with Distinction"


def test_candidate_resolver_avoids_cross_certificate_conflict_and_reprocesses_safely(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(
        db_path=tmp_path / "reg.db",
        upload_dir=tmp_path / "uploads",
    )
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    user = store.register_user(
        email=f"reg.{uuid.uuid4().hex[:8]}@example.com",
        password="Password123!",
        full_name="Priya Sharma",
    )
    uid = user["user_id"]

    def _pdf(name: str, lines: list[str]) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page()
        y = 60
        for ln in lines:
            page.insert_text((50, y), ln, fontsize=11)
            y += 20
        b = doc.tobytes()
        doc.close()
        return b

    # Upload verified Income Certificate and Caste Certificate with different certificate numbers
    inc_res = store.save_uploaded_document(
        user_id=uid,
        filename="income.pdf",
        mime_type="application/pdf",
        raw_bytes=_pdf(
            "income.pdf",
            [
                "INCOME CERTIFICATE",
                "Name: Priya Sharma",
                "Father Name: Ramesh Sharma",
                "Mother Name: Sunita Sharma",
                "Certificate No: RD5019267530582",
                "Annual Income: Rs 96000",
                "Issuing Authority: Yeshwanthpura Hobli",
                "Date of Issue: 12/06/2026",
            ],
        ),
        category="income",
        extraction={
            "document_type": "income_certificate",
            "extracted_fields": {
                "full_name": {"value": "Priya Sharma", "confidence": None},
                "father_name": {"value": "Ramesh Sharma", "confidence": None},
                "mother_name": {"value": "Sunita Sharma", "confidence": None},
                "certificate_number": {"value": "RD5019267530582", "confidence": None},
                "annual_income": {"value": "96000", "confidence": None},
                "issuing_authority": {"value": "Yeshwanthpura Hobli", "confidence": None},
                "date_of_issue": {"value": "12/06/2026", "confidence": None},
            },
        },
    )
    store.verify_document_fields(user_id=uid, document_id=inc_res["document_id"], corrected_fields={})

    caste_res = store.save_uploaded_document(
        user_id=uid,
        filename="caste.pdf",
        mime_type="application/pdf",
        raw_bytes=_pdf(
            "caste.pdf",
            [
                "CASTE CERTIFICATE",
                "Name: Priya Sharma",
                "Father Name: Ramesh Sharma",
                "Certificate No: RD0038912045112",
                "Issuing Authority: Nadakacheri",
                "Date of Issue: 12/06/2026",
            ],
        ),
        category="caste",
        extraction={
            "document_type": "caste_certificate",
            "extracted_fields": {
                "full_name": {"value": "Priya Sharma", "confidence": None},
                "father_name": {"value": "Ramesh Sharma", "confidence": None},
                "certificate_number": {"value": "RD0038912045112", "confidence": None},
                "issuing_authority": {"value": "Nadakacheri", "confidence": None},
                "date_of_issue": {"value": "12/06/2026", "confidence": None},
            },
        },
    )
    store.verify_document_fields(user_id=uid, document_id=caste_res["document_id"], corrected_fields={})

    fam = build_section_candidate_values(
        user_id=uid,
        session_values={},
        section_title="Section C: Family and Income Details",
    )
    assert fam.resolved_values.get("familyFatherName") == "Ramesh Sharma"
    assert fam.resolved_values.get("incomeCertificateNumber") == "RD5019267530582"
    assert fam.resolved_values.get("issuingAuthority") == "Yeshwanthpura Hobli"
    assert not any(c.get("field") == "incomeCertificateNumber" for c in fam.conflicts)

    # Also ensure allow_reextract=True invokes reprocess_document with extractor_fn without TypeError
    unver_doc = store.save_uploaded_document(
        user_id=uid,
        filename="bonafide.pdf",
        mime_type="application/pdf",
        raw_bytes=_pdf(
            "bonafide.pdf",
            [
                "BONAFIDE CERTIFICATE",
                "This is to certify that Priya Sharma D/O Ramesh Sharma",
                "is a bonafide student of Government Engineering College Bengaluru",
            ],
        ),
        category="bonafide",
        extraction={"document_type": "bonafide_certificate", "extracted_fields": {}},
    )
    cand = resolve_pending_field_candidates(
        user_id=uid,
        pending_field="fatherName",
        section_title="Section A: Personal Information",
        session_values={},
        allow_reextract=True,
    )
    assert cand.get("verified_value") == "Ramesh Sharma"
    assert unver_doc["document_id"]
