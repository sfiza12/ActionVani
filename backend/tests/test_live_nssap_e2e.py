"""Live production-path E2E verification against local NSSAP (localhost:3000)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import urllib.request
import uuid

import pymupdf
import pytest

from ai.ocr.service import extract_document_information
from app.profile_store import ProfileStore
from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter


def _nssap_reachable() -> bool:
    try:
        with urllib.request.urlopen("http://localhost:3000", timeout=2) as resp:
            return resp.status < 500
    except Exception:
        return False


def _make_pdf(path: Path, lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for ln in lines:
        page.insert_text((50, y), ln, fontsize=11)
        y += 20
    data = doc.tobytes()
    doc.close()
    path.write_bytes(data)
    return data


def _make_image_pdf(path: Path, label: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    page.draw_rect(pymupdf.Rect(20, 20, 180, 180), color=(0.2, 0.4, 0.8), fill=(0.9, 0.95, 1.0))
    page.insert_text((40, 100), label, fontsize=12)
    data = doc.tobytes()
    doc.close()
    path.write_bytes(data)
    return data


@pytest.mark.skipif(not _nssap_reachable(), reason="NSSAP localhost:3000 is not running")
def test_live_nssap_full_workflow_new_applicant_to_preview(tmp_path: Path, monkeypatch) -> None:
    """Run genuine production pipeline from signup -> docs -> register -> Sections A-I -> Preview."""
    monkeypatch.setenv("ACTIONVANI_DEMO_MODE", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")
    monkeypatch.setenv("ACTIONVANI_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_PLAYWRIGHT_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "0")

    store = ProfileStore(
        db_path=tmp_path / "live_e2e.db",
        upload_dir=tmp_path / "uploads",
    )
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    monkeypatch.setattr("app.workflow_orchestrator.profile_store", store)

    uniq = uuid.uuid4().hex[:8]
    user = store.register_user(
        email=f"arjun.e2e.{uniq}@example.com",
        password="Password123!",
        full_name="Arjun Verma",
    )
    uid = user["user_id"]
    token = user["token"]

    doc_specs = [
        (
            "aadhaar.pdf",
            "identity",
            [
                "Unique Identification Authority of India",
                "AADHAAR",
                "Arjun Verma",
                "DOB: 22/03/2005",
                "Male",
                "Address: #18, MG Road, Pune, Pune, Maharashtra, 411001",
            ],
            {
                "full_name": "Arjun Verma",
                "dob": "2005-03-22",
                "gender": "Male",
                "address": "#18, MG Road, Pune, Pune, Maharashtra, 411001",
            },
        ),
        (
            "class_10_marksheet.pdf",
            "academic",
            [
                "Maharashtra State Board of Secondary Education",
                "Secondary School Examination (Class X) Marks Statement",
                "Name: Arjun Verma",
                "Mother Name: Kavita Verma",
                "Father Name: Rajesh Verma",
                "Roll No.: MH10004512",
                "Total Marks: 540 / 600",
                "Percentage: 90.00%",
                "Year: 2021",
                "School: Modern High School Pune",
            ],
            {
                "full_name": "Arjun Verma",
                "mother_name": "Kavita Verma",
                "father_name": "Rajesh Verma",
                "board_university": "Maharashtra State Board of Secondary Education",
                "roll_number": "MH10004512",
                "total_marks": "540",
                "max_marks": "600",
                "percentage": "90.00",
                "year_of_passing": "2021",
                "school_name": "Modern High School Pune",
            },
        ),
        (
            "class_12_marksheet.pdf",
            "academic",
            [
                "Maharashtra State Board of Secondary and Higher Secondary Education",
                "Higher Secondary Certificate (Class XII) Marks Statement",
                "Name: Arjun Verma",
                "Roll No.: MH12008899",
                "Total Marks: 510 / 600",
                "Percentage: 85.00%",
                "Year: 2023",
                "Stream: Science",
                "School: Fergusson Junior College Pune",
            ],
            {
                "full_name": "Arjun Verma",
                "board_university": "Maharashtra State Board of Secondary and Higher Secondary Education",
                "roll_number": "MH12008899",
                "total_marks": "510",
                "max_marks": "600",
                "percentage": "85.00",
                "year_of_passing": "2023",
                "stream": "Science",
                "school_name": "Fergusson Junior College Pune",
            },
        ),
        (
            "bonafide_certificate.pdf",
            "academic",
            [
                "BONAFIDE CERTIFICATE",
                "Name: Arjun Verma",
                "Institution: College of Engineering Pune",
                "Course: B.Tech Computer Engineering",
                "Academic Year: 2024-2025",
                "USN: COEP24CS019",
            ],
            {
                "full_name": "Arjun Verma",
                "institution_name": "College of Engineering Pune",
                "course_class": "B.Tech Computer Engineering",
                "academic_year": "2024-2025",
                "enrollment_number": "COEP24CS019",
            },
        ),
        (
            "college_id_card.pdf",
            "academic",
            [
                "STUDENT IDENTITY CARD",
                "Name: Arjun Verma",
                "College of Engineering Pune",
                "Registration No.: COEP24CS019",
            ],
            {
                "full_name": "Arjun Verma",
                "institution_name": "College of Engineering Pune",
                "registration_number": "COEP24CS019",
            },
        ),
        (
            "income_certificate.pdf",
            "income",
            [
                "INCOME CERTIFICATE",
                "Name: Arjun Verma",
                "Annual Family Income: Rs. 120000",
                "Certificate No.: MHINC2024001122",
            ],
            {
                "full_name": "Arjun Verma",
                "annual_income": "120000",
                "certificate_number": "MHINC2024001122",
            },
        ),
        (
            "domicile_certificate.pdf",
            "domicile",
            [
                "DOMICILE CERTIFICATE (SYNTHETIC TEST)",
                "Name: Arjun Verma",
                "Domicile State: Maharashtra",
                "Certificate No.: MHDOM2024009911",
            ],
            {
                "full_name": "Arjun Verma",
                "domicile_state": "Maharashtra",
                "certificate_number": "MHDOM2024009911",
            },
        ),
        (
            "bank_passbook.pdf",
            "bank",
            [
                "BANK PASSBOOK",
                "Bank: State Bank of India",
                "Branch: PUNE MAIN BRANCH",
                "IFSC: SBIN0000454",
                "Name: Arjun Verma",
            ],
            {
                "full_name": "Arjun Verma",
                "bank_name": "State Bank of India",
                "branch_name": "PUNE MAIN BRANCH",
                "ifsc_code": "SBIN0000454",
            },
        ),
    ]

    for fname, cat, lines, verified_fields in doc_specs:
        p = tmp_path / fname
        raw = _make_pdf(p, lines)
        saved = store.save_uploaded_document(
            user_id=uid,
            filename=fname,
            mime_type="application/pdf",
            raw_bytes=raw,
            category=cat,
            extraction=extract_document_information(str(p), category_hint=cat),
        )
        store.verify_document_fields(
            user_id=uid,
            document_id=saved["document_id"],
            corrected_fields=verified_fields,
        )

    for img_name, img_cat, label in (
        ("student_photograph.pdf", "photograph", "PHOTO"),
        ("signature.pdf", "signature", "SIGN"),
    ):
        p = tmp_path / img_name
        raw = _make_image_pdf(p, label)
        store.save_uploaded_document(
            user_id=uid,
            filename=img_name,
            mime_type="application/pdf",
            raw_bytes=raw,
            category=img_cat,
            extraction=extract_document_information(str(p), category_hint=img_cat),
        )

    # Synthetic answers only for fields genuinely not present in documents
    fallback_answers = {
        "mobileNumber": "9876543210",
        "email": f"arjun.e2e.{uniq}@example.com",
        "category": "General",
        "nationality": "Indian",
        "religion": "Hindu",
        "maritalStatus": "Single",
        "disabilityStatus": "No",
        "fatherOccupation": "Farmer",
        "fatherAnnualIncome": "120000",
        "motherOccupation": "Homemaker",
        "motherAnnualIncome": "0",
        "annualFamilyIncome": "120000",
        "totalAnnualFamilyIncome": "120000",
        "familyMembersCount": "4",
        "earningMembersCount": "1",
        "issuingAuthority": "Tahsildar",
        "issueDate": "2024-06-15",
        "sameAsCommunication": "Yes",
        "permState": "Maharashtra",
        "commState": "Maharashtra",
        "courseYear": "1",
        "semester": "2",
        "admissionYear": "2024",
        "admissionType": "Regular",
        "hostellerDayScholar": "Day Scholar",
        "scholarshipType": "Post Matric Scholarship",
        "tuitionFee": "45000",
        "otherFee": "5000",
        "receivingOtherScholarship": "No",
        "tenthBoardType": "State Board",
        "twelfthBoardType": "State Board",
        "tenthPassingMonth": "May",
        "twelfthPassingMonth": "May",
        "tenthResultStatus": "Pass",
        "twelfthResultStatus": "Pass",
        "institutionType": "Government",
        "institutionState": "Maharashtra",
        "institutionDistrict": "Pune",
        "courseLevel": "Undergraduate",
        "courseDurationYears": "4",
        "modeOfStudy": "Full-Time",
        "previousYearPercentage": "85",
        "previousExamMarks": "510 / 600",
        "previousExamPercentage": "85.00",
        "attendancePercentage": "92",
        "scholarshipCategory": "Post-Matric Scholarship",
        "schemeName": "Post-Matric Merit Scholarship",
        "academicSession": "2024-2025",
        "feeReceiptNumber": "FEE-2024-8812",
        "annualTuitionFee": "45000",
        "otherAcademicFee": "5000",
        "hostelMessFee": "0",
        "isRenewal": "Fresh",
        "reasonForApplying": "Pursuing B.Tech Computer Engineering and need financial assistance for tuition.",
    }

    async def _run() -> dict:
        sess_store = InMemorySessionStore()
        state = await sess_store.create_session()
        sid = state.session_id
        router = WorkflowRouter(sess_store)
        asked_questions: list[str] = []

        nav = await router._handle_form_navigate(
            sid,
            "r-nav",
            {"target_portal": "nssap", "auth_token": token},
            note="",
        )
        assert nav["data"]["success"] is True

        reg = await router._handle_portal_register(
            sid,
            "r-reg",
            {
                "auth_token": token,
                "full_name": "Arjun Verma",
                "username": f"arjun.{uniq}",
                "email": f"arjun.e2e.{uniq}@example.com",
                "mobile": "9876543210",
                "password": "Password123!",
            },
        )
        assert reg["data"]["success"] is True

        res = await router._handle_section_execute(
            sid,
            "r-sec-start",
            {"auth_token": token, "auto_continue": True},
        )

        for step in range(80):
            wf_state = res["data"].get("workflow_state")
            if wf_state in (
                "WAIT_FOR_BANK_DETAILS",
                "WAIT_FOR_MANUAL_INTERVENTION",
                "DOCUMENTS_READY",
                "WAIT_FOR_PREVIEW_REVIEW",
            ):
                break
            pq = res["data"].get("pending_question")
            if not pq:
                break
            fkey = pq.get("field_key")
            asked_questions.append(str(fkey))
            ans = fallback_answers.get(fkey)
            if ans is None:
                # Pick first quick reply or dropdown option if available
                qrs = pq.get("quick_replies") or pq.get("options") or []
                ans = qrs[0] if qrs else "Yes"
            res = await router._handle_section_answer(
                sid,
                f"r-ans-{step}",
                {
                    "auth_token": token,
                    "question_id": pq["question_id"],
                    "value": ans,
                    "auto_continue": True,
                },
            )

        assert res["data"].get("workflow_state") in (
            "WAIT_FOR_BANK_DETAILS",
            "WAIT_FOR_MANUAL_INTERVENTION",
        ), f"Stopped at {res['data']}"

        # Simulate legitimate manual browser entry for restricted Section H banking
        from app.workflow_router import get_or_create_orchestrator

        orch = get_or_create_orchestrator(sid)

        def _fill_manual_bank(page):
            page.locator("#bankAccountHolderName").fill("Arjun Verma")
            page.locator("#bankName").fill("State Bank of India")
            page.locator("#branchName").fill("PUNE MAIN BRANCH")
            page.locator("#bankIfscCode").fill("SBIN0000454")
            page.locator("#bankAccountNumber").fill("001234567890")
            page.locator("#bankConfirmAccountNumber").fill("001234567890")
            page.locator("#bankAccountType").select_option("Savings")
            page.locator("#bankBranchAddress").fill("MG Road, Pune")

        await orch._run_on_executor(lambda: orch._execute_playwright(_fill_manual_bank))

        bank_res = await router._handle_workflow_control(
            sid,
            "r-bank-done",
            {
                "text": "I completed the bank details.",
                "auth_token": token,
            },
        )
        assert bank_res["data"]["success"] is True, f"Bank check failed: {bank_res['data']}"

        if bank_res["data"].get("workflow_state") != "DOCUMENTS_READY":
            doc_res = await router._handle_documents_execute(
                sid, "r-docs", {"auth_token": token}
            )
            assert doc_res["data"]["success"] is True, f"Docs failed: {doc_res['data']}"

        preview_res = await router._handle_preview_fetch(
            sid, "r-prev", {"auth_token": token}
        )
        return {
            "bank_res": bank_res["data"],
            "preview_res": preview_res,
            "asked_questions": asked_questions,
        }

    out = asyncio.run(_run())
    assert out["preview_res"]["event"] == "preview.result", f"Preview failed: {out['preview_res']} | bank_res={out['bank_res']}"
    assert out["preview_res"]["data"]["success"] is True
    assert out["preview_res"]["data"].get("preview_blocks")
    # Verify DOB and Class 10/12 roll numbers were autofilled without asking!
    assert "dateOfBirth" not in out["asked_questions"]
    assert "tenthRollNumber" not in out["asked_questions"]
    assert "twelfthRollNumber" not in out["asked_questions"]
