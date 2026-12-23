"""Phase 2D tests: candidate provenance, academic level isolation, conflict handling, and NL extraction."""

from __future__ import annotations

import uuid

from app.candidate_resolver import (
    build_section_candidate_values,
    decompose_address,
    detect_academic_level,
)
from app.nl_extractor import extract_conversational_fields
from app.profile_store import profile_store


def test_nl_extractor_multitopic_and_code_mixed() -> None:
    r1 = extract_conversational_fields("My father is a farmer.")
    assert r1["fields"]["fatherOccupation"] == "Farmer"

    r2 = extract_conversational_fields("There are five members in my family.")
    assert r2["fields"]["familyMembersCount"] == "5"

    r3 = extract_conversational_fields("I passed my tenth standard in 2022.")
    assert r3["fields"]["tenthYearOfPassing"] == "2022"

    r4 = extract_conversational_fields("I scored 560 out of 625.")
    assert r4["fields"]["marks_obtained"] == "560"
    assert r4["fields"]["maximum_marks"] == "625"

    r5 = extract_conversational_fields("I am currently in my fifth semester.")
    assert r5["fields"]["currentSemester"] == "Semester 5 / Year 3"

    r6 = extract_conversational_fields(
        "My annual family income is one lakh twenty thousand rupees."
    )
    assert r6["fields"]["annual_family_income"] == "120000"

    r7 = extract_conversational_fields("मेरा income 1.5 लाख है")
    assert r7["fields"]["annual_family_income"] == "150000"

    # Sensitive values remain blocked
    r_sec = extract_conversational_fields("My password is SecretValue123")
    assert r_sec["sensitive"] is True
    assert r_sec["fields"] == {}


def test_address_decomposition_is_conservative() -> None:
    parts = decompose_address("#12, MG Road, Bengaluru, Karnataka 560001")
    assert parts["commHouseNumber"] == "12"
    assert parts["commState"] == "Karnataka"
    assert parts["commPinCode"] == "560001"
    assert "commTaluk" not in parts


def test_academic_context_isolation_and_conflict_detection() -> None:
    user = profile_store.register_user(
        full_name="Context Isolation Student",
        email=f"p2d.{uuid.uuid4().hex[:8]}@example.com",
        password="SyntheticPassword123!",
    )
    uid = user["user_id"]

    doc10 = profile_store.save_uploaded_document(
        user_id=uid,
        filename="class_10_sslc_marksheet.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="academic",
        extraction={
            "status": "success",
            "document_type": "marks_card",
            "extracted_fields": {
                "course_class": {"value": "Class 10 SSLC", "confidence": 0.9},
                "board_university": {"value": "KSEEB", "confidence": 0.9},
                "roll_number": {"value": "10ROLL001", "confidence": 0.9},
                "marks_obtained": {"value": "560", "confidence": 0.9},
                "maximum_marks": {"value": "625", "confidence": 0.9},
            },
        },
    )

    # Unverified OCR must NOT auto-fill
    res_unverified = build_section_candidate_values(
        user_id=uid,
        session_values={},
        section_title="Section D: 10th Standard Academic Details",
    )
    assert "tenthMarksObtained" not in res_unverified.resolved_values
    assert len(res_unverified.unverified_candidates) > 0

    # Verify Class 10 and Class 12 separately
    profile_store.verify_document_fields(
        user_id=uid,
        document_id=doc10["document_id"],
        corrected_fields={
            "course_class": "Class 10 SSLC",
            "board_university": "KSEEB",
            "roll_number": "10ROLL001",
            "marks_obtained": "560",
            "maximum_marks": "625",
        },
    )

    doc12 = profile_store.save_uploaded_document(
        user_id=uid,
        filename="class_12_puc_marksheet.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="academic",
        extraction={
            "status": "success",
            "document_type": "marks_card",
            "extracted_fields": {
                "course_class": {"value": "Class 12 PUC", "confidence": 0.9},
                "board_university": {"value": "DPUE", "confidence": 0.9},
                "roll_number": {"value": "12ROLL999", "confidence": 0.9},
                "marks_obtained": {"value": "480", "confidence": 0.9},
                "maximum_marks": {"value": "500", "confidence": 0.9},
            },
        },
    )
    profile_store.verify_document_fields(
        user_id=uid,
        document_id=doc12["document_id"],
        corrected_fields={
            "course_class": "Class 12 PUC",
            "board_university": "DPUE",
            "roll_number": "12ROLL999",
            "marks_obtained": "480",
            "maximum_marks": "500",
        },
    )

    assert detect_academic_level({"filename": "class_10_sslc.pdf"}) == "class_10"
    assert detect_academic_level({"filename": "class_12_puc.pdf"}) == "class_12"
    assert detect_academic_level({"category": "bonafide", "filename": "bonafide.pdf"}) == "current_education"

    res_10 = build_section_candidate_values(
        user_id=uid,
        session_values={},
        section_title="Section D: 10th Standard Academic Details",
    )
    assert res_10.resolved_values["tenthMarksObtained"] == "560"
    assert res_10.resolved_values["tenthRollNumber"] == "10ROLL001"
    assert "twelfthMarksObtained" not in res_10.resolved_values

    res_12 = build_section_candidate_values(
        user_id=uid,
        session_values={},
        section_title="Section E: 12th Standard Academic Details",
    )
    assert res_12.resolved_values["twelfthMarksObtained"] == "480"
    assert res_12.resolved_values["twelfthRollNumber"] == "12ROLL999"
    assert "tenthMarksObtained" not in res_12.resolved_values

    # Conflicting verified Class 10 document triggers conflict instead of silent pick
    doc10_dup = profile_store.save_uploaded_document(
        user_id=uid,
        filename="class_10_dup.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="academic",
        extraction={
            "status": "success",
            "document_type": "marks_card",
            "extracted_fields": {
                "course_class": {"value": "Class 10 SSLC", "confidence": 0.9},
                "marks_obtained": {"value": "590", "confidence": 0.9},
            },
        },
    )
    profile_store.verify_document_fields(
        user_id=uid,
        document_id=doc10_dup["document_id"],
        corrected_fields={"course_class": "Class 10 SSLC", "marks_obtained": "590"},
    )
    res_conflict = build_section_candidate_values(
        user_id=uid,
        session_values={},
        section_title="Section D: 10th Standard Academic Details",
    )
    assert any(c["field"] == "tenthMarksObtained" for c in res_conflict.conflicts)
    assert "tenthMarksObtained" not in res_conflict.resolved_values
