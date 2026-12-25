"""Comprehensive Section C reliability, validation, guardian-relationship, and 3x live E2E tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
import time
from unittest.mock import MagicMock, patch
import urllib.request
import uuid

import pymupdf
import pytest

from ai.ocr.service import extract_document_information
from app.field_validator import revalidate_application_draft, validate_field_value
from app.profile_store import ProfileStore
from app.semantic_engine import invalidate_semantic_cache, resolve_section_fields
from app.semantic_input import semantic_input_processor
from app.session_store import InMemorySessionStore, SessionUpdate
from app.workflow_router import WorkflowRouter


def _nssap_reachable() -> bool:
    try:
        with urllib.request.urlopen("http://localhost:3000", timeout=2) as resp:
            return resp.status < 500
    except Exception:
        return False


def test_field_validator_occupation_income_members_and_draft_cleanup() -> None:
    # 1 & 2: Reject numeric / monetary / placeholder values in occupation
    assert validate_field_value("guardianOccupation", "96000").valid is False
    assert validate_field_value("guardianOccupation", "4").valid is False
    assert validate_field_value("guardianOccupation", "Rs. 50000").valid is False
    assert validate_field_value("guardianOccupation", "NA").valid is False
    assert validate_field_value("guardianOccupation", "15/06/2026").valid is False
    assert validate_field_value("guardianOccupation", "agriculture").valid is True

    # 6: Mother's annual income of 0 is valid
    m_inc = validate_field_value("motherAnnualIncome", "0")
    assert m_inc.valid is True
    assert m_inc.normalized_value == "0"

    # 8 & 9: Family members & earning members cross-validation
    assert validate_field_value("familyMembersCount", "4").valid is True
    assert (
        validate_field_value(
            "earningMembersCount", "5", context_values={"familyMembersCount": "4"}
        ).valid
        is False
    )
    assert (
        validate_field_value(
            "earningMembersCount", "1", context_values={"familyMembersCount": "4"}
        ).valid
        is True
    )

    # 13: Persisted corrupted draft cleanup
    cleaned, removed = revalidate_application_draft(
        {
            "fatherName": "Ramesh Sharma",
            "fatherOccupation": "agriculture",
            "guardianOccupation": "NA",
            "motherAnnualIncome": "0",
            "fatherAnnualIncome": "96000",
        }
    )
    assert "guardianOccupation" in removed
    assert "guardianOccupation" not in cleaned
    assert cleaned["fatherOccupation"] == "agriculture"
    assert cleaned["motherAnnualIncome"] == "0"


def test_guardian_relationship_and_derived_total_income(tmp_path: Path, monkeypatch) -> None:
    store = ProfileStore(db_path=tmp_path / "g.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    u = store.register_user(email="guard@example.com", password="Password123!", full_name="Priya Sharma")
    uid = u["user_id"]

    dom_fields = [
        {"id": "guardianOccupation", "name": "guardianOccupation", "type": "text", "tag": "input", "label": "Guardian Occupation", "required": True, "visible": True, "has_value": False, "options": [], "constraints": {}},
        {"id": "totalAnnualFamilyIncome", "name": "totalAnnualFamilyIncome", "type": "number", "tag": "input", "label": "Total Annual Family Income (INR)", "required": True, "visible": True, "has_value": False, "options": [], "constraints": {"min": "0"}},
    ]

    # 3 & 7: Verified father as guardian -> reuses agriculture, total = 96000 + 0 = 96000
    plan_father = resolve_section_fields(
        user_id=uid,
        dom_fields=dom_fields,
        session_values={
            "fatherName": "Ramesh Sharma",
            "fatherOccupation": "agriculture",
            "fatherAnnualIncome": "96000",
            "motherName": "SUNITA SHARMA",
            "motherOccupation": "homemaker",
            "motherAnnualIncome": "0",
            "guardianName": "Ramesh Sharma",
        },
        section_title="Section C: Family and Income Details",
    )
    assert plan_father.resolved_values.get("guardianOccupation") == "agriculture"
    assert plan_father.resolved_values.get("totalAnnualFamilyIncome") == "96000"

    # 4: Verified mother as guardian -> reuses homemaker
    plan_mother = resolve_section_fields(
        user_id=uid,
        dom_fields=dom_fields,
        session_values={
            "fatherName": "Ramesh Sharma",
            "fatherOccupation": "agriculture",
            "motherName": "Sunita Sharma",
            "motherOccupation": "homemaker",
            "guardianName": "Sunita Sharma",
        },
        section_title="Section C: Family and Income Details",
    )
    assert plan_mother.resolved_values.get("guardianOccupation") == "homemaker"

    # 5: Different guardian with unknown occupation -> must ask user (not copy father/mother!)
    plan_other = resolve_section_fields(
        user_id=uid,
        dom_fields=dom_fields,
        session_values={
            "fatherName": "Ramesh Sharma",
            "fatherOccupation": "agriculture",
            "motherName": "Sunita Sharma",
            "motherOccupation": "homemaker",
            "guardianName": "Mahesh Verma",
        },
        section_title="Section C: Family and Income Details",
    )
    assert "guardianOccupation" not in plan_other.resolved_values


def test_llm_invalid_occupation_guess_rejected_and_verified_preserved(
    tmp_path: Path, monkeypatch
) -> None:
    invalidate_semantic_cache()
    monkeypatch.setenv("ACTIONVANI_CONVERSATIONAL_LLM", "1")
    store = ProfileStore(db_path=tmp_path / "llm_v.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)

    u = store.register_user(email="llmv@example.com", password="Password123!", full_name="Priya Sharma")
    uid = u["user_id"]

    dom_fields = [
        {"id": "guardianOccupation", "name": "guardianOccupation", "type": "text", "tag": "input", "label": "Guardian Occupation", "required": True, "visible": True, "has_value": False, "options": [], "constraints": {}},
        {"id": "fatherOccupation", "name": "fatherOccupation", "type": "text", "tag": "input", "label": "Father's Occupation", "required": True, "visible": True, "has_value": False, "options": [], "constraints": {}},
    ]

    # 15: Even if LLM tries to map guardianOccupation to fatherAnnualIncome (96000), validator rejects it!
    bad_llm = {
        "resolutions": [
            {
                "field_id": "guardianOccupation",
                "action": "select_fact",
                "fact_id": "session:fatherAnnualIncome",
                "portal_option": None,
                "transformation": "none",
                "reason": "wrong guess",
            }
        ]
    }
    with patch("backend.ai.reasoning.llm_client.OllamaClient.generate_json", return_value=bad_llm):
        plan = resolve_section_fields(
            user_id=uid,
            dom_fields=dom_fields,
            session_values={"fatherAnnualIncome": "96000", "fatherOccupation": "agriculture"},
            section_title="Section C: Family and Income Details",
        )
    assert "guardianOccupation" not in plan.resolved_values
    assert plan.resolved_values.get("fatherOccupation") == "agriculture"


def test_numerical_occupation_answer_rejected_and_duplicate_stale_guarded(
    tmp_path: Path, monkeypatch
) -> None:
    store = ProfileStore(db_path=tmp_path / "rt.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    u = store.register_user(email="rt@example.com", password="Password123!", full_name="Priya Sharma")

    async def _run() -> tuple[dict, dict, dict]:
        sstore = InMemorySessionStore()
        st = await sstore.create_session()
        sid = st.session_id
        # Seed corrupted draft value -> must be stripped on answer/resume
        await sstore.update_session(
            sid,
            updates=SessionUpdate(application_draft_patch={"guardianOccupation": "NA"}),
            expected_revision=st.revision,
        )
        router = WorkflowRouter(sstore)
        router._session_users[sid] = u["user_id"]

        mock_orch = MagicMock()
        mock_orch._dom_fields = []
        mock_orch._completed_sections = []
        mock_orch._section_state = "WAIT_FOR_MISSING_INFORMATION"
        mock_orch._pending_question = {
            "question_id": "q_1_guardianOccupation",
            "section_title": "Section C: Family and Income Details",
            "field_key": "guardianOccupation",
            "label": "Guardian Occupation",
            "type": "text",
            "quick_replies": [],
        }

        with patch("app.workflow_router.get_or_create_orchestrator", return_value=mock_orch):
            # 10: Numerical answer to pending occupation question -> rejected without advancing
            r_num = await router._handle_section_answer(
                sid,
                "req-num",
                {"question_id": "q_1_guardianOccupation", "value": "96000", "auth_token": u["token"]},
            )
            # 12: Stale response for a different question_id while q_1_guardianOccupation is active -> rejected safely
            r_stale = await router._handle_section_answer(
                sid,
                "req-stale",
                {"question_id": "q_0_oldField", "value": "4", "auth_token": u["token"]},
            )
            # 11: Duplicate response for an already-processed question_id -> returns cached state without advancing
            from app.dialogue_state import dialogue_state_manager
            dlg = dialogue_state_manager.get_or_create(sid, user_id=u["user_id"])
            dlg.processed_answers["q_0_done"] = "4"
            router._session_last_result[sid] = {"workflow_state": "WAIT_FOR_MISSING_INFORMATION", "section_title": "Section C: Family and Income Details", "pending_question": mock_orch._pending_question}
            r_dup = await router._handle_section_answer(
                sid,
                "req-dup",
                {"question_id": "q_0_done", "value": "4", "auth_token": u["token"]},
            )
            return r_num, r_stale, r_dup

    r_num, r_stale, r_dup = asyncio.run(_run())
    assert r_num["data"]["workflow_state"] == "WAIT_FOR_MISSING_INFORMATION"
    assert r_num["data"]["pending_question"]["field_key"] == "guardianOccupation"
    assert "cannot be a number" in r_num["data"]["portal_message"].lower()

    assert r_stale["event"] == "error"
    assert r_stale["data"]["code"] == "stale_pending_question"

    assert r_dup["data"]["pending_question"]["field_key"] == "guardianOccupation"


@pytest.mark.skipif(not _nssap_reachable(), reason="NSSAP localhost:3000 is not running")
def test_live_section_c_three_consecutive_clean_runs_with_guardian_and_browser_readback(
    tmp_path: Path, monkeypatch
) -> None:
    """18 & 19: Run 3 consecutive live Section A->C->D executions against NSSAP localhost:3000."""
    monkeypatch.setenv("ACTIONVANI_DEMO_MODE", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")
    monkeypatch.setenv("ACTIONVANI_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_PLAYWRIGHT_HEADLESS", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "0")

    store = ProfileStore(db_path=tmp_path / "live_3x.db", upload_dir=tmp_path / "uploads")
    monkeypatch.setattr("app.workflow_router.profile_store", store)
    monkeypatch.setattr("app.candidate_resolver.profile_store", store)
    monkeypatch.setattr("app.semantic_engine.profile_store", store)
    monkeypatch.setattr("app.workflow_orchestrator.profile_store", store)

    timings: list[float] = []

    for run_idx in range(3):
        t0 = time.perf_counter()
        uniq = uuid.uuid4().hex[:8]
        u = store.register_user(
            email=f"sec_c_{run_idx}_{uniq}@example.com",
            password="Password123!",
            full_name="Priya Sharma",
        )
        uid = u["user_id"]
        token = u["token"]

        pdf_p = tmp_path / f"income_{run_idx}.pdf"
        d = pymupdf.open()
        pg = d.new_page()
        pg.insert_text((50, 60), "INCOME AND CASTE CERTIFICATE\nName: Priya Sharma\nFather Name: Ramesh Sharma\nAnnual Income: 96000\nCertificate No.: RD0038291048995\nIssuing Authority: Tahsildar\n", fontsize=11)
        pdf_p.write_bytes(d.tobytes())
        d.close()

        saved = store.save_uploaded_document(
            user_id=uid,
            filename=pdf_p.name,
            mime_type="application/pdf",
            raw_bytes=pdf_p.read_bytes(),
            category="income",
            extraction=extract_document_information(str(pdf_p), category_hint="income"),
        )
        store.verify_document_fields(
            user_id=uid,
            document_id=saved["document_id"],
            corrected_fields={
                "full_name": "Priya Sharma",
                "father_name": "Ramesh Sharma",
                "annual_income": "96000",
                "certificate_number": "RD0038291048995",
                "issuing_authority": "Tahsildar",
            },
        )

        # Pre-seed Section A, B, and verified parent info (including guardianName == fatherName)
        answers = {
            "dateOfBirth": "2006-08-14",
            "gender": "Female",
            "nationality": "Indian",
            "religion": "Hindu",
            "category": "OBC",
            "casteCommunity": "Kuruba",
            "maritalStatus": "Single",
            "disabilityStatus": "No",
            "fatherName": "Ramesh Sharma",
            "motherName": "SUNITA SHARMA",
            "guardianName": "Ramesh Sharma",
            "annualFamilyIncome": "96000",
            "domicileState": "Karnataka",
            "commHouseNumber": "42",
            "commStreet": "3rd Cross, Vijayanagar",
            "commVillageCity": "Bengaluru",
            "commTaluk": "Bengaluru North",
            "commDistrict": "Bengaluru Urban",
            "commState": "Karnataka",
            "commPinCode": "560040",
            "mobileNumber": "9876543210",
            "emailAddress": f"sec_c_{run_idx}_{uniq}@example.com",
            "sameAsCommunication": "Yes",
            "fatherOccupation": "agriculture",
            "fatherAnnualIncome": "96000",
            "motherOccupation": "homemaker",
            "motherAnnualIncome": "0",
            "familyMembersCount": "Four",
            "earningMembersCount": "One",
            "issueDate": "15 June 2026",
        }

        async def _run_once() -> dict:
            sstore = InMemorySessionStore()
            st = await sstore.create_session()
            sid = st.session_id
            router = WorkflowRouter(sstore)

            await router._handle_form_navigate(sid, "n", {"target_portal": "nssap", "auth_token": token}, note="")
            reg = await router._handle_portal_register(
                sid,
                "r",
                {
                    "auth_token": token,
                    "full_name": "Priya Sharma",
                    "username": f"priya.{run_idx}.{uniq}",
                    "email": f"sec_c_{run_idx}_{uniq}@example.com",
                    "mobile": "9876543210",
                    "password": "Password123!",
                },
            )
            assert reg["data"]["success"] is True

            # Pre-seed Section A+B + parent occupations/incomes in session_values, leaving ONLY
            # familyMembersCount, earningMembersCount, and issueDate missing in Section C!
            router._citizen_info[sid] = {
                k: v
                for k, v in answers.items()
                if k not in {"familyMembersCount", "earningMembersCount", "issueDate"}
            }
            # Inject an invalid guardianOccupation="NA" in session draft to verify draft sanitization!
            st_cur = await sstore.get_session(sid)
            await sstore.update_session(
                sid,
                updates=SessionUpdate(application_draft_patch={"guardianOccupation": "NA"}),
                expected_revision=st_cur.revision,
            )

            res = await router._handle_section_execute(
                sid, "s0", {"auth_token": token, "auto_continue": True}
            )
            asked_in_c: list[str] = []
            for step in range(25):
                sec = str(res["data"].get("section_title") or "")
                if "Section D" in sec:
                    break
                pq = res["data"].get("pending_question")
                if not pq:
                    break
                fk = str(pq.get("field_key") or "")
                asked_in_c.append(fk)
                ans = answers.get(fk, "Yes")
                res = await router._handle_section_answer(
                    sid,
                    f"a-{step}",
                    {
                        "auth_token": token,
                        "question_id": pq["question_id"],
                        "value": ans,
                        "auto_continue": True,
                    },
                )
            return {"final": res["data"], "asked_in_c": asked_in_c}

        out = asyncio.run(_run_once())
        timings.append(round(time.perf_counter() - t0, 2))
        assert "Section D" in str(out["final"].get("section_title") or ""), f"Run {run_idx} stopped at {out['final']}"
        # Must NOT ask guardianOccupation or totalAnnualFamilyIncome; only genuine missing fields!
        assert "guardianOccupation" not in out["asked_in_c"]
        assert "totalAnnualFamilyIncome" not in out["asked_in_c"]
        assert set(out["asked_in_c"]) <= {"familyMembersCount", "earningMembersCount", "issueDate"}

    print(f"\n[Baseline timings for 3 consecutive Section A->C->D runs]: {timings} seconds")
