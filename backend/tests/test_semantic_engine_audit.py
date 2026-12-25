"""Generalized semantic intelligence, option resolution, and live field-level audit tests."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import urllib.request
import uuid

import pymupdf
import pytest

from ai.ocr.service import extract_document_information
from app.conversational_resolver import resolve_dropdown_option
from app.profile_store import ProfileStore
from app.semantic_engine import resolve_section_fields, transform_value_for_field, FormFieldSpec
from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter


def _nssap_reachable() -> bool:
    try:
        with urllib.request.urlopen("http://localhost:3000", timeout=2) as resp:
            return resp.status < 500
    except Exception:
        return False


def test_unseen_form_label_and_unfamiliar_document_fact_resolution(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(db_path=tmp_path / "p.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    u = store.register_user(email="unseen@example.com", password="Password123!", full_name="Kiran Rao")
    uid = u["user_id"]
    doc = store.save_uploaded_document(
        user_id=uid,
        filename="hostel_bonafide.pdf",
        mime_type="application/pdf",
        raw_bytes=b"%PDF-1.4\n",
        category="academic",
        extraction={
            "document_type": "bonafide_certificate",
            "extracted_fields": {
                "full_name": {"value": "Kiran Rao"},
                "extra_blood_group": {"value": "O+"},
                "extra_hostel_block": {"value": "Block C"},
            },
        },
    )
    store.verify_document_fields(
        user_id=uid,
        document_id=doc["document_id"],
        corrected_fields={
            "full_name": "Kiran Rao",
            "extra_blood_group": "O+",
            "extra_hostel_block": "Block C",
        },
    )

    dom_fields = [
        {
            "id": "customBloodGroup",
            "name": "customBloodGroup",
            "type": "select",
            "tag": "select",
            "label": "Applicant Blood Group*",
            "required": True,
            "visible": True,
            "has_value": False,
            "options": [
                {"value": "", "label": "-- Select --", "disabled": False},
                {"value": "A+", "label": "A+", "disabled": False},
                {"value": "O+", "label": "O+", "disabled": False},
                {"value": "B+", "label": "B+", "disabled": False},
            ],
            "constraints": {},
        },
        {
            "id": "hostelBlockAllocated",
            "name": "hostelBlockAllocated",
            "type": "text",
            "tag": "input",
            "label": "Hostel Block*",
            "required": True,
            "visible": True,
            "has_value": False,
            "options": [],
            "constraints": {},
        },
    ]

    plan = resolve_section_fields(
        user_id=uid,
        dom_fields=dom_fields,
        session_values={},
        section_title="Section F: Current Education Details",
    )
    assert plan.resolved_values.get("customBloodGroup") == "O+"
    assert plan.resolved_values.get("hostelBlockAllocated") == "Block C"


def test_universal_option_resolution_and_ambiguity_rejection() -> None:
    state_opts = [
        {"value": "", "label": "-- Select State --", "disabled": False},
        {"value": "Karnataka", "label": "Karnataka", "disabled": False},
        {"value": "Maharashtra", "label": "Maharashtra", "disabled": False},
        {"value": "Kerala", "label": "Kerala", "disabled": False},
    ]
    assert resolve_dropdown_option("KA", state_opts).matched_value == "Karnataka"
    assert resolve_dropdown_option("KARNATAKA", state_opts).matched_value == "Karnataka"
    assert resolve_dropdown_option("MH", state_opts).matched_value == "Maharashtra"
    assert resolve_dropdown_option("Atlantis", state_opts).matched_value is None

    cat_opts = [
        {"value": "General", "label": "General", "disabled": False},
        {"value": "OBC", "label": "OBC", "disabled": False},
        {"value": "SC", "label": "SC", "disabled": False},
        {"value": "ST", "label": "ST", "disabled": False},
    ]
    assert resolve_dropdown_option("2A", cat_opts).matched_value == "OBC"

    res_opts = [
        {"value": "Pass", "label": "Pass", "disabled": False},
        {"value": "Fail", "label": "Fail", "disabled": False},
    ]
    assert resolve_dropdown_option("DISTINCTION", res_opts).matched_value == "Pass"


def test_value_transformations_preserve_identifiers_and_normalize_formats() -> None:
    pct_spec = FormFieldSpec(
        field_id="tenthPercentage",
        name="tenthPercentage",
        label="Percentage",
        placeholder="",
        description="",
        section_title="Section D",
        semantic_context="class_10",
        tag="input",
        input_type="number",
        required=True,
        disabled=False,
        read_only=False,
        visible=True,
        has_value=False,
        constraints={},
        options=[],
    )
    val, tx = transform_value_for_field("92.64%", pct_spec)
    assert val == "92.64"
    assert tx == "percentage"

    id_spec = FormFieldSpec(
        field_id="tenthRollNumber",
        name="tenthRollNumber",
        label="Roll Number",
        placeholder="",
        description="",
        section_title="Section D",
        semantic_context="class_10",
        tag="input",
        input_type="text",
        required=True,
        disabled=False,
        read_only=False,
        visible=True,
        has_value=False,
        constraints={},
        options=[],
    )
    id_val, _ = transform_value_for_field("004512", id_spec)
    assert id_val == "004512"


@pytest.mark.skipif(not _nssap_reachable(), reason="NSSAP localhost:3000 is not running")
def test_live_nssap_field_level_audit_across_sections_a_to_i(
    tmp_path: Path, monkeypatch
) -> None:
    """Run live NSSAP Sections A-I and emit complete machine-readable field-level audit."""
    monkeypatch.setenv("ACTIONVANI_DEMO_MODE", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")
    monkeypatch.setenv("ACTIONVANI_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_PLAYWRIGHT_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "0")

    store = ProfileStore(db_path=tmp_path / "audit.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.workflow_orchestrator.profile_store", store)

    uniq = uuid.uuid4().hex[:8]
    user = store.register_user(
        email=f"meera.audit.{uniq}@example.com",
        password="Password123!",
        full_name="Meera Nair",
    )
    uid = user["user_id"]
    token = user["token"]

    def _pdf(name: str, lines: list[str]) -> Path:
        p = tmp_path / name
        d = pymupdf.open()
        pg = d.new_page()
        y = 50
        for ln in lines:
            pg.insert_text((45, y), ln, fontsize=11)
            y += 18
        p.write_bytes(d.tobytes())
        d.close()
        return p

    specs = [
        ("aadhaar.pdf", "identity", [
            "Unique Identification Authority of India", "AADHAAR", "Meera Nair",
            "DOB: 09/11/2004", "Female",
            "Address: #7, MG Road, Kochi, Ernakulam, Kerala, 682016",
        ], {"full_name": "Meera Nair", "dob": "2004-11-09", "gender": "Female", "address": "#7, MG Road, Kochi, Ernakulam, Kerala, 682016"}),
        ("class_10_marksheet.pdf", "academic", [
            "Kerala Pareeksha Bhavan", "Secondary School Examination (Class X) Marks Statement",
            "Name: Meera Nair", "Mother Name: Lakshmi Nair", "Father Name: Suresh Nair",
            "Roll No.: KL202099881", "Total Marks: 585 / 600", "Percentage: 97.50%", "Year: 2020",
            "School: Govt Model HSS Kochi",
        ], {"full_name": "Meera Nair", "mother_name": "Lakshmi Nair", "father_name": "Suresh Nair", "board_university": "State Board", "roll_number": "KL202099881", "total_marks": "585", "max_marks": "600", "percentage": "97.50", "year_of_passing": "2020", "school_name": "Govt Model HSS Kochi", "result_status": "DISTINCTION"}),
        ("class_12_marksheet.pdf", "academic", [
            "Kerala DHSE", "Higher Secondary Certificate (Class XII) Marks Statement",
            "Name: Meera Nair", "Roll No.: KL122022441", "Total Marks: 570 / 600",
            "Percentage: 95.00%", "Year: 2022", "Stream: Science", "School: St Teresa HSS Kochi",
        ], {"full_name": "Meera Nair", "board_university": "State Board", "roll_number": "KL122022441", "total_marks": "570", "max_marks": "600", "percentage": "95.00", "year_of_passing": "2022", "stream": "Science", "school_name": "St Teresa HSS Kochi", "result_status": "Pass"}),
        ("bonafide_certificate.pdf", "academic", [
            "BONAFIDE CERTIFICATE", "Name: Meera Nair", "Institution: NIT Calicut",
            "Course: B.Tech Electronics", "1st Year", "Academic Year: 2024-2025", "USN: NITC24EC011",
        ], {"full_name": "Meera Nair", "institution_name": "NIT Calicut", "course_class": "B.Tech Electronics", "course_year": "1st Year", "academic_year": "2024-2025", "enrollment_number": "NITC24EC011"}),
        ("income_caste_certificate.pdf", "income", [
            "INCOME AND CASTE CERTIFICATE", "Name: Meera Nair", "Category: OBC",
            "Annual Income: 84000", "Certificate No.: KLINC20248811", "Issuing Authority: Tahsildar",
        ], {"full_name": "Meera Nair", "caste_category": "OBC", "annual_income": "84000", "certificate_number": "KLINC20248811", "issuing_authority": "Tahsildar"}),
        ("domicile_certificate.pdf", "domicile", [
            "DOMICILE CERTIFICATE", "Name: Meera Nair", "Domicile State: Kerala", "Certificate No.: KLDOM2024",
        ], {"full_name": "Meera Nair", "domicile_state": "Kerala", "certificate_number": "KLDOM2024"}),
    ]
    for fn, cat, lns, ver in specs:
        p = _pdf(fn, lns)
        saved = store.save_uploaded_document(
            user_id=uid, filename=fn, mime_type="application/pdf", raw_bytes=p.read_bytes(),
            category=cat, extraction=extract_document_information(str(p), category_hint=cat),
        )
        store.verify_document_fields(user_id=uid, document_id=saved["document_id"], corrected_fields=ver)

    fallbacks = {
        "mobileNumber": "9876543210",
        "emailAddress": f"meera.audit.{uniq}@example.com",
        "nationality": "Indian",
        "religion": "Hindu",
        "maritalStatus": "Single",
        "disabilityStatus": "No",
        "fatherOccupation": "Teacher",
        "fatherAnnualIncome": "84000",
        "motherOccupation": "Homemaker",
        "motherAnnualIncome": "0",
        "familyMembersCount": "4",
        "earningMembersCount": "1",
        "issueDate": "2024-06-15",
        "sameAsCommunication": "Yes",
        "permState": "Kerala",
        "commState": "Kerala",
        "currentSemester": "2",
        "admissionYear": "2024",
        "modeOfStudy": "Regular",
        "hostelOrDayScholar": "Hosteller",
        "previousExamMarks": "570 / 600",
        "previousExamPercentage": "95.00",
        "reasonForApplying": "Pursuing B.Tech Electronics and seeking merit-cum-means scholarship support.",
    }

    async def _run() -> dict:
        sstore = InMemorySessionStore()
        st = await sstore.create_session()
        sid = st.session_id
        router = WorkflowRouter(sstore)

        await router._handle_form_navigate(sid, "n", {"target_portal": "nssap", "auth_token": token}, note="")
        reg = await router._handle_portal_register(
            sid, "r",
            {"auth_token": token, "full_name": "Meera Nair", "username": f"meera.{uniq}", "email": f"meera.audit.{uniq}@example.com", "mobile": "9876543210", "password": "Password123!"},
        )
        assert reg["data"]["success"] is True

        audits_by_section: dict[str, list[dict]] = {}
        asked: list[dict] = []
        res = await router._handle_section_execute(sid, "s0", {"auth_token": token, "auto_continue": True})
        for step in range(85):
            sec = str(res["data"].get("section_title") or "")
            if res["data"].get("field_audit"):
                audits_by_section[sec] = res["data"]["field_audit"]
            wf = res["data"].get("workflow_state")
            if wf in ("WAIT_FOR_BANK_DETAILS", "WAIT_FOR_MANUAL_INTERVENTION"):
                break
            pq = res["data"].get("pending_question")
            if not pq:
                break
            fk = pq.get("field_key")
            asked.append({"section": sec, "field": fk, "label": pq.get("label")})
            ans = fallbacks.get(fk)
            if ans is None:
                qrs = pq.get("quick_replies") or pq.get("options") or []
                ans = qrs[0] if qrs else "Yes"
            res = await router._handle_section_answer(
                sid, f"a-{step}", {"auth_token": token, "question_id": pq["question_id"], "value": ans, "auto_continue": True}
            )
        return {"audits_by_section": audits_by_section, "asked": asked, "final_state": res["data"].get("workflow_state")}

    out = asyncio.run(_run())
    assert out["final_state"] in ("WAIT_FOR_BANK_DETAILS", "WAIT_FOR_MANUAL_INTERVENTION")
    assert len(out["audits_by_section"]) >= 7

    audit_path = Path(r"C:\Users\Priyanka Mandloi\.gemini\antigravity\brain\e5ca7693-3077-4729-be38-b9bfffb01994\scratch\nssap_field_audit_report.json")
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
