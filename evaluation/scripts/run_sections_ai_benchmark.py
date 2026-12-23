"""Live headed Playwright benchmark across NSSAP Sections A-I using the 10 synthetic documents."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["ACTIONVANI_DEMO_PORTAL_ENABLED"] = "1"
os.environ["ACTIONVANI_NSSAP_DEMO_MODE"] = "1"
os.environ["ACTIONVANI_PLAYWRIGHT_HEADLESS"] = "0"
os.environ["ACTIONVANI_DEMO_SUBMISSION_ENABLED"] = "0"

from backend.ai.ocr.service import extract_document_information
from app.profile_store import ProfileStore
from app.session_store import InMemorySessionStore
from app.workflow_router import WorkflowRouter, get_or_create_orchestrator
import app.candidate_resolver as cr
import app.workflow_router as wr


async def main() -> None:
    t_start = time.perf_counter()
    sample_dir = ROOT / "sample documents"
    pdfs = sorted(sample_dir.glob("*.pdf"))
    tmp_dir = ROOT / "evaluation" / "results" / "tmp_run"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    store = ProfileStore(db_path=tmp_dir / f"bench_{uuid.uuid4().hex[:6]}.db", upload_dir=tmp_dir / "uploads")
    cr.profile_store = store
    wr.profile_store = store

    suffix = uuid.uuid4().hex[:6]
    user = store.register_user(email=f"priya.bench.{suffix}@example.com", password="StrongPass!23", full_name="Priya Sharma")
    uid = user["user_id"]

    # 1. Process & verify all 10 synthetic sample PDFs
    doc_metrics = []
    for pdf in pdfs:
        t0 = time.perf_counter()
        ext = extract_document_information(str(pdf))
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        raw_fields = ext.get("extracted_fields") or {}
        clean_fields = {
            k: (v.get("value") if isinstance(v, dict) else v)
            for k, v in raw_fields.items()
            if (isinstance(v, dict) and v.get("value")) or (isinstance(v, str) and v.strip())
        }
        # Map category from filename
        name_low = pdf.name.lower()
        cat = "identity" if "aadhar" in name_low or "photo" in name_low or "signature" in name_low else (
            "income" if "income" in name_low else (
                "banking" if "bank" in name_low else (
                    "disability" if "disability" in name_low else "academic"
                )
            )
        )
        saved = store.save_uploaded_document(
            user_id=uid,
            filename=pdf.name,
            mime_type="application/pdf",
            raw_bytes=pdf.read_bytes(),
            category=cat,
            extraction=ext,
        )
        if clean_fields:
            store.verify_document_fields(user_id=uid, document_id=saved["document_id"], corrected_fields=clean_fields)
        doc_metrics.append({
            "filename": pdf.name,
            "detected_type": str(getattr(ext.get("document_type"), "value", ext.get("document_type"))),
            "field_count": len(clean_fields),
            "latency_ms": dt_ms,
        })

    # 2. Run NSSAP workflow A-I
    sstore = InMemorySessionStore()
    sess = await sstore.create_session()
    sid = sess.session_id
    router = WorkflowRouter(sstore)
    router._session_users[sid] = uid
    orch = get_or_create_orchestrator(sid)

    section_stats = []
    try:
        reg = await router._handle_portal_register(
            sid,
            "req_reg",
            {
                "full_name": "Priya Sharma",
                "username": f"priya.bench.{suffix}",
                "email": f"priya.bench.{suffix}@example.com",
                "mobile": "9876543210",
                "password": "StrongPass!23",
            },
        )
        assert reg["data"]["success"] is True

        def _open_apply():
            page = orch._ensure_browser()
            page.goto("http://localhost:3000/apply", wait_until="domcontentloaded")
            page.wait_for_timeout(600)

        await asyncio.get_running_loop().run_in_executor(orch._executor, _open_apply)

        # Synthetic user-assisted answers for genuinely missing fields across A-G
        fallback_answers = {
            "motherName": "SUNITA SHARMA",
            "category": "General",
            "casteCommunity": "General",
            "commTaluk": "Bengaluru North",
            "commPinCode": "560040",
            "permVillageCity": "Bengaluru",
            "permState": "Karnataka",
            "permPinCode": "560040",
            "sameAsCommunication": "permanent address is the same",
            "incomeCertificateNumber": "RD0038291048995",
            "issuingAuthority": "Tahsildar",
            "issueDate": "2025-05-10",
            "fatherOccupation": "Engineer",
            "fatherAnnualIncome": "96000",
            "motherOccupation": "Homemaker",
            "motherAnnualIncome": "0",
            "familyMembersCount": "4",
            "earningMembersCount": "1",
            "tenthBoard": "KSEAB",
            "tenthSchoolName": "Govt High School",
            "tenthPassingYear": "2022",
            "tenthRollNumber": "202210456",
            "tenthMarksObtained": "540",
            "tenthMaxMarks": "625",
            "tenthPercentage": "86.4",
            "twelfthBoard": "DPUE Karnataka",
            "twelfthSchoolName": "National PU College",
            "twelfthPassingYear": "2024",
            "twelfthRollNumber": "202412789",
            "twelfthMarksObtained": "550",
            "twelfthMaxMarks": "600",
            "twelfthPercentage": "91.6",
            "currentSemester": "Semester 1",
            "admissionYear": "2024",
            "previousExamMarks": "550",
            "previousExamPercentage": "91.6",
            "reasonForApplying": "Need financial support for undergraduate engineering tuition.",
        }

        for step in range(40):
            res = await router._handle_section_execute(sid, f"exec_{step}", {"advance": True})
            d = res["data"]
            wf_state = d.get("workflow_state")
            sec_title = d.get("section_title") or ""
            section_stats.append({
                "step": step,
                "section": sec_title,
                "workflow_state": wf_state,
                "filled_count": len(d.get("filled_fields") or []),
                "missing_count": len(d.get("missing_fields") or []),
                "filled_fields": d.get("filled_fields") or [],
                "missing_fields": d.get("missing_fields") or [],
            })
            if wf_state in {"WAIT_FOR_BANK_DETAILS", "WAIT_FOR_MANUAL_INTERVENTION"}:
                break
            pq = d.get("pending_question")
            if not pq:
                if wf_state != "SECTION_ADVANCED":
                    break
                continue
            fkey = pq.get("field_key") or ""
            ans = fallback_answers.get(fkey)
            if fkey == "commTaluk":
                ans = "Taluk is Bengaluru North, PIN code is 560040, and permanent address is the same"
            if ans is None:
                # Pick first quick reply if dropdown
                qrs = pq.get("quick_replies") or []
                ans = qrs[0] if qrs else "Verified Value"
            ans_res = await router._handle_section_answer(
                sid, f"ans_{step}", {"question_id": pq["question_id"], "value": ans, "advance": True}
            )
            ad = ans_res["data"]
            if ad.get("workflow_state") in {"WAIT_FOR_BANK_DETAILS", "WAIT_FOR_MANUAL_INTERVENTION"}:
                section_stats.append({
                    "step": f"{step}_ans",
                    "section": ad.get("section_title") or "",
                    "workflow_state": ad.get("workflow_state"),
                    "filled_count": len(ad.get("filled_fields") or []),
                    "missing_count": len(ad.get("missing_fields") or []),
                    "filled_fields": ad.get("filled_fields") or [],
                    "missing_fields": ad.get("missing_fields") or [],
                })
                break

        # Section H banking & Section I documents inspection
        bank_res = await router._handle_bank_submit(
            sid,
            "req_bank",
            {
                "accountHolderName": "PRIYA SHARMA",
                "bankName": "State Bank of India",
                "branchName": "Vijayanagar Branch",
                "accountNumber": "12345678901",
                "confirmAccountNumber": "12345678901",
                "ifscCode": "SBIN0001234",
                "accountType": "Savings",
                "branchAddress": "Bengaluru",
            },
        )
        doc_exec = await router._handle_documents_execute(sid, "req_docs", {})
        prev_res = await router._handle_preview_fetch(sid, "req_prev", {})

        report = {
            "total_duration_sec": round(time.perf_counter() - t_start, 2),
            "documents": doc_metrics,
            "sections_trace": section_stats,
            "bank_result_state": bank_res.get("data", {}).get("workflow_state"),
            "documents_execute_state": doc_exec.get("data", {}).get("workflow_state"),
            "matched_uploads": doc_exec.get("data", {}).get("matched_uploads") or [],
            "missing_documents": doc_exec.get("data", {}).get("missing_documents") or [],
            "preview_state": prev_res.get("data", {}).get("workflow_state"),
            "preview_blocks_count": len(prev_res.get("data", {}).get("preview_blocks") or []),
        }
        out_path = ROOT / "evaluation" / "results" / "sections_ai_benchmark.json"
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
    finally:
        await orch.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
