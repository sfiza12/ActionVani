"""Comprehensive end-to-end integration and generalization tests for ActionVani."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import pymupdf
import pytest

from ai.ocr.document_extractor import document_extractor
from ai.ocr.service import extract_document_information
from app.candidate_resolver import (
    build_section_candidate_values,
    resolve_pending_field_candidates,
)
from app.profile_store import ProfileStore
from app.session_store import InMemorySessionStore
from app.workflow_commands import parse_workflow_command
from app.workflow_router import WorkflowRouter

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SAMPLE_DOCS = _REPO_ROOT / "sample documents"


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


def test_aadhaar_pin_and_unfamiliar_label_preservation() -> None:
    res = extract_document_information(str(_SAMPLE_DOCS / "sample Aadhar card.pdf"))
    addr = (res.get("extracted_fields") or {}).get("address", {}).get("value", "")
    assert "560040" in addr

    custom = document_extractor.extract(
        full_text=(
            "BONAFIDE CERTIFICATE\n"
            "Name: Arjun Verma\n"
            "Blood Group: O+\n"
            "Hostel Block: Block C\n"
            "Academic Year: 2024-2025\n"
        ),
        text_blocks=[],
    )
    assert custom.extracted_fields.get("extra_blood_group").value == "O+"
    assert custom.extracted_fields.get("extra_hostel_block").value == "Block C"


def test_portal_login_binds_user_id_when_session_unbound(tmp_path: Path, monkeypatch) -> None:
    store = ProfileStore(db_path=str(tmp_path / "p.db"))
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    monkeypatch.setattr(
        "app.workflow_router.get_demo_portal_config",
        lambda: MagicMock(enabled=True, origin="http://localhost:3000", url="http://localhost:3000"),
    )
    user = store.register_user(
        email="alice@example.com", password="Password123!", full_name="Alice Test"
    )

    async def _run() -> dict:
        sess_store = InMemorySessionStore()
        state = await sess_store.create_session()
        router = WorkflowRouter(sess_store)
        mock_orch = MagicMock()
        mock_orch.portal_login = AsyncMock(
            return_value={
                "success": True,
                "portal_state": "application_form",
                "requires_login": False,
                "section_title": "Section A: Personal Information",
                "fields": [],
            }
        )
        with patch("app.workflow_router.get_or_create_orchestrator", return_value=mock_orch):
            out = await router._handle_portal_login(
                state.session_id,
                "req-login",
                {
                    "username": "alice.nssap",
                    "password": "Password123!",
                    "auth_token": user["token"],
                },
            )
            mock_orch.bind_user.assert_called_with(user["user_id"])
            return out

    out = asyncio.run(_run())
    assert out["data"]["success"] is True
    linked = store.get_portal_account(
        user_id=user["user_id"], portal_origin="http://localhost:3000"
    )
    assert linked is not None
    assert linked["portal_username"] == "alice.nssap"


def test_contextual_use_uploaded_docs_during_dob_unverified_and_confirm(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(
        db_path=tmp_path / "p.db",
        upload_dir=tmp_path / "uploads",
    )
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    user = store.register_user(
        email="priya.unverified@example.com",
        password="Password123!",
        full_name="Priya Sharma",
    )
    uid = user["user_id"]
    raw_pdf = _make_pdf(
        tmp_path / "aadhaar.pdf",
        [
            "Unique Identification Authority of India",
            "AADHAAR",
            "Priya Sharma",
            "DOB: 14/08/2006",
            "Female",
            "Address: #42, Vijayanagar, Bengaluru, Karnataka 560040",
        ],
    )
    store.save_uploaded_document(
        user_id=uid,
        filename="aadhaar.pdf",
        mime_type="application/pdf",
        raw_bytes=raw_pdf,
        category="identity",
        extraction=extract_document_information(str(tmp_path / "aadhaar.pdf")),
    )

    assert parse_workflow_command("Use the uploaded documents information.")["action"] == "use_uploaded_docs"

    async def _run() -> tuple[dict, dict]:
        sess_store = InMemorySessionStore()
        state = await sess_store.create_session()
        sid = state.session_id
        router = WorkflowRouter(sess_store)
        router._session_users[sid] = uid

        mock_orch = MagicMock()
        mock_orch._section_state = "WAIT_FOR_MISSING_INFORMATION"
        mock_orch._dom_fields = []
        mock_orch._completed_sections = []
        mock_orch._pending_question = {
            "question_id": "q_dob",
            "section_title": "Section A: Personal Information",
            "field_key": "dateOfBirth",
            "label": "Date of Birth",
            "type": "date",
            "quick_replies": [],
        }
        mock_orch.resume_pending_question = AsyncMock(
            return_value={
                "success": True,
                "workflow_state": "SECTION_ADVANCED",
                "section_title": "Section B: Parent & Family Details",
                "portal_message": "Section A completed.",
                "fields": [],
                "filled_fields": ["dateOfBirth"],
                "missing_fields": [],
                "validation_errors": [],
                "advanced": True,
                "completed_sections": ["Section A: Personal Information"],
            }
        )
        with patch("app.workflow_router.get_or_create_orchestrator", return_value=mock_orch):
            res1 = await router._handle_section_answer(
                sid,
                "req-1",
                {
                    "question_id": "q_dob",
                    "value": "Use the uploaded documents information.",
                },
            )
            res2 = await router._handle_section_answer(
                sid,
                "req-2",
                {
                    "question_id": "q_dob",
                    "value": "Confirm",
                },
            )
            return res1, res2

    res1, res2 = asyncio.run(_run())
    assert res1["event"] == "section.execute_result"
    assert res1["data"]["pending_question"]["suggested_candidate"] == "2006-08-14"
    assert "2006-08-14" in res1["data"]["pending_question"]["quick_replies"]
    assert "Please provide a valid date" not in str(res1)

    assert res2["event"] == "section.execute_result"
    assert res2["data"]["workflow_state"] == "SECTION_ADVANCED"


def test_independent_applicants_generalization_and_isolation(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(
        db_path=tmp_path / "p.db",
        upload_dir=tmp_path / "uploads",
    )
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    applicants = [
        {
            "email": "arjun.verma@example.com",
            "name": "Arjun Verma",
            "dob": "2005-03-22",
            "roll10": "004512",
            "board10": "Maharashtra State Board of Secondary Education",
            "marks10": "540",
            "max10": "600",
        },
        {
            "email": "meera.nair@example.com",
            "name": "Meera Nair",
            "dob": "2004-11-09",
            "roll10": "KL202099881",
            "board10": "Kerala Pareeksha Bhavan",
            "marks10": "585",
            "max10": "600",
        },
    ]
    user_ids: list[str] = []
    for app in applicants:
        u = store.register_user(
            email=app["email"], password="Password123!", full_name=app["name"]
        )
        uid = u["user_id"]
        user_ids.append(uid)
        pdf_path = tmp_path / f"{uid}_10th.pdf"
        raw = _make_pdf(
            pdf_path,
            [
                app["board10"],
                "Secondary School Examination (Class X) Marks Statement",
                f"Name: {app['name']}",
                f"Date of Birth: {app['dob']}",
                f"Roll No.: {app['roll10']}",
                f"Total Marks: {app['marks10']} / {app['max10']}",
                "Year: 2021",
            ],
        )
        saved = store.save_uploaded_document(
            user_id=uid,
            filename="class_10_marks.pdf",
            mime_type="application/pdf",
            raw_bytes=raw,
            category="academic",
            extraction=extract_document_information(str(pdf_path)),
        )
        store.verify_document_fields(
            user_id=uid,
            document_id=saved["document_id"],
            corrected_fields={
                "full_name": app["name"],
                "dob": app["dob"],
                "roll_number": app["roll10"],
                "board_university": app["board10"],
                "total_marks": app["marks10"],
                "max_marks": app["max10"],
            },
        )

    c0_a = build_section_candidate_values(
        user_id=user_ids[0],
        session_values={},
        section_title="Section A: Personal Information",
    )
    c0_d = build_section_candidate_values(
        user_id=user_ids[0],
        session_values={},
        section_title="Section D: Class 10 Academic Details",
    )
    c1_a = build_section_candidate_values(
        user_id=user_ids[1],
        session_values={},
        section_title="Section A: Personal Information",
    )
    c1_d = build_section_candidate_values(
        user_id=user_ids[1],
        session_values={},
        section_title="Section D: Class 10 Academic Details",
    )

    assert c0_a.resolved_values["dateOfBirth"] == "2005-03-22"
    assert c0_d.resolved_values["tenthRollNumber"] == "004512"
    assert c1_a.resolved_values["dateOfBirth"] == "2004-11-09"
    assert c1_d.resolved_values["tenthRollNumber"] == "KL202099881"
    assert c0_d.resolved_values["tenthRollNumber"] != c1_d.resolved_values["tenthRollNumber"]
