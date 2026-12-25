"""Phase 4D tests: generalized semantic decomposition and grouped NL answers."""

from __future__ import annotations

from app.candidate_resolver import build_section_candidate_values
from app.nl_extractor import extract_conversational_fields
from app.profile_store import ProfileStore
from app.semantic_decomposer import (
    decompose_address,
    derive_admission_year,
    normalize_course_year_to_semester,
)
from app.semantic_input import semantic_input_processor


def test_decompose_address_without_fabricating_missing_pincode():
    parts = decompose_address(
        "Priya Sharma, #42, 3rd Cross, Vijayanagar 2nd Stage, Bengaluru, Bengaluru Urban, Karnataka, Eanti",
        applicant_name="Priya Sharma",
    )
    assert parts["house_number"] == "#42"
    assert "3rd Cross" in parts["street"]
    assert parts["city"] == "Bengaluru"
    assert parts["district"] == "Bengaluru Urban"
    assert parts["state"] == "Karnataka"
    assert "pin_code" not in parts  # Never fabricated!


def test_decompose_address_with_explicit_pincode():
    parts = decompose_address(
        "H.No 14, MG Road, Shivaji Nagar, Pune, Maharashtra 411005"
    )
    assert parts["house_number"] == "H.No 14"
    assert "MG Road" in parts["street"]
    assert parts["city"] == "Pune"
    assert parts["state"] == "Maharashtra"
    assert parts["pin_code"] == "411005"


def test_grouped_nl_answer_extraction():
    grouped = semantic_input_processor.extract_grouped_fields(
        "Our PIN code is 560040, father's occupation is Engineer and mother is Homemaker, family members is 4",
        pending_field="commPinCode",
    )
    assert grouped["commPinCode"] == "560040"
    assert grouped["fatherOccupation"] == "Engineer"
    assert grouped["motherOccupation"] == "Homemaker"
    assert grouped["familyMembersCount"] == "4"


def test_candidate_resolver_decomposes_address_and_family_and_education(tmp_path, monkeypatch):
    store = ProfileStore(db_path=tmp_path / "p4d.db", upload_dir=tmp_path / "uploads")
    user = store.register_user(email="priya@example.com", password="StrongPass!23", full_name="Priya Sharma")
    doc = store.save_uploaded_document(
        user_id=user["user_id"],
        filename="aadhaar.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="identity",
        extraction={
            "document_type": "aadhaar",
            "extracted_fields": {
                "full_name": {"value": "Priya Sharma", "confidence": 0.95},
                "address": {
                    "value": "Priya Sharma, #42, 3rd Cross, Vijayanagar, Bengaluru, Bengaluru Urban, Karnataka",
                    "confidence": 0.9,
                },
                "father_name": {"value": "Ramesh Sharma", "confidence": 0.95},
                "annual_income": {"value": "96000", "confidence": 0.95},
                "course_year": {"value": "Ist Year", "confidence": 0.9},
                "academic_year": {"value": "2024-2025", "confidence": 0.9},
            },
        },
    )
    store.verify_document_fields(
        user_id=user["user_id"],
        document_id=doc["document_id"],
        corrected_fields={
            "full_name": "Priya Sharma",
            "address": "Priya Sharma, #42, 3rd Cross, Vijayanagar, Bengaluru, Bengaluru Urban, Karnataka",
            "father_name": "Ramesh Sharma",
            "annual_income": "96000",
            "course_year": "Ist Year",
            "academic_year": "2024-2025",
        },
    )
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    addr_res = build_section_candidate_values(
        user_id=user["user_id"], session_values={}, section_title="Section B: Address & Contact"
    )
    assert addr_res.resolved_values["commHouseNumber"] == "#42"
    assert addr_res.resolved_values["commVillageCity"] == "Bengaluru"
    assert addr_res.resolved_values["commState"] == "Karnataka"
    assert addr_res.resolved_values["contactEmail"] == "priya@example.com"
    assert "commPinCode" not in addr_res.resolved_values

    fam_res = build_section_candidate_values(
        user_id=user["user_id"], session_values={}, section_title="Section C: Family Information"
    )
    assert fam_res.resolved_values["familyFatherName"] == "Ramesh Sharma"
    assert fam_res.resolved_values["totalAnnualFamilyIncome"] == "96000"

    edu_res = build_section_candidate_values(
        user_id=user["user_id"], session_values={}, section_title="Section F: Current Education"
    )
    # Phase 5 (3B): Do NOT infer Semester 1 from "Ist Year" or admissionYear from "2024-2025"
    assert "currentSemester" not in edu_res.resolved_values
    assert "admissionYear" not in edu_res.resolved_values
    assert derive_admission_year("2024-2025") is None
    assert normalize_course_year_to_semester("Ist Year") is None


def test_explicit_semester_and_admission_year_are_populated(tmp_path, monkeypatch):
    store = ProfileStore(db_path=tmp_path / "p5_edu.db", upload_dir=tmp_path / "uploads_edu")
    user = store.register_user(email="priya2@example.com", password="StrongPass!23", full_name="Priya Sharma")
    doc = store.save_uploaded_document(
        user_id=user["user_id"],
        filename="bonafide.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="education",
        extraction={
            "document_type": "bonafide_certificate",
            "extracted_fields": {
                "current_semester": {"value": "Semester 2", "confidence": 0.95},
                "admission_year": {"value": "2023", "confidence": 0.95},
            },
        },
    )
    store.verify_document_fields(
        user_id=user["user_id"],
        document_id=doc["document_id"],
        corrected_fields={
            "current_semester": "Semester 2",
            "admission_year": "2023",
        },
    )
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    edu_res = build_section_candidate_values(
        user_id=user["user_id"], session_values={}, section_title="Section F: Current Education"
    )
    assert edu_res.resolved_values["currentSemester"] == "Semester 2"
    assert edu_res.resolved_values["admissionYear"] == "2023"


def test_grouped_same_as_communication_returns_bool():
    grouped = semantic_input_processor.extract_grouped_fields(
        "Taluk is Bengaluru North, PIN code is 560040, and permanent address is the same",
        pending_field="commTaluk",
    )
    assert grouped["commTaluk"] == "Bengaluru North"
    assert grouped["commPinCode"] == "560040"
    assert grouped["sameAsCommunication"] is True


def test_pin_code_is_not_treated_as_sensitive_atm_pin():
    res = extract_conversational_fields("My PIN code is 560040", pending_field="commPinCode")
    assert res.get("sensitive") is False
    grouped = semantic_input_processor.extract_grouped_fields(
        "My PIN code is 560040", pending_field="commPinCode"
    )
    assert grouped.get("commPinCode") == "560040"

