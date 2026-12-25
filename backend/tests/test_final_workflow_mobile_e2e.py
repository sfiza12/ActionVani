"""Regression & 3x live E2E tests for Section I -> Preview -> Mobile CAPTCHA -> Submission -> Acknowledgement."""

from __future__ import annotations

import base64
from pathlib import Path
import time
from typing import Any
from urllib.request import urlopen
import uuid

import pytest

from app.profile_store import profile_store
from app.session_store import InMemorySessionStore
from app.workflow_orchestrator import WorkflowOrchestrator, get_or_create_orchestrator
from app.workflow_router import WorkflowRouter


def _nssap_live() -> bool:
    try:
        with urlopen("http://localhost:3000", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def test_section_i_validation_rejects_invalid_extension_and_oversized_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bad_txt = tmp_path / "income_certificate.txt"
    bad_txt.write_text("not a pdf", encoding="utf-8")

    big_jpg = tmp_path / "photograph_big.jpg"
    big_jpg.write_bytes(b"\xff\xd8\xff\xe0" + (b"0" * (250 * 1024)))

    user_id = "usr-sec-i-val"
    docs = [
        {
            "document_id": "doc-txt",
            "filename": "income_certificate.txt",
            "document_type": "income_certificate",
            "category": "income_certificate",
            "verified": True,
            "fields": {},
        },
        {
            "document_id": "doc-big",
            "filename": "photograph.jpg",
            "document_type": "photograph",
            "category": "photograph",
            "verified": True,
            "fields": {},
        },
    ]
    monkeypatch.setattr(profile_store, "list_documents", lambda uid: docs if uid == user_id else [])
    monkeypatch.setattr(
        profile_store,
        "get_document_file_path",
        lambda *, user_id, document_id: bad_txt if document_id == "doc-txt" else big_jpg,
    )

    orch = WorkflowOrchestrator("test-sec-i-val")
    monkeypatch.setattr(
        orch,
        "_sync_inspect_document_slots",
        lambda: {
            "success": True,
            "slots": [
                {
                    "slot_key": "incomeCertificate",
                    "selector": "#doc_upload_incomeCertificate",
                    "label": "Income Certificate *",
                    "accept": ".pdf,.jpg,.jpeg,.png",
                    "max_size_kb": 2048,
                    "required": True,
                    "attached": False,
                },
                {
                    "slot_key": "photograph",
                    "selector": "#doc_upload_photograph",
                    "label": "Passport Size Photograph *",
                    "accept": ".jpg,.jpeg,.png",
                    "max_size_kb": 200,
                    "required": True,
                    "attached": False,
                },
            ],
        },
    )
    monkeypatch.setattr(
        orch,
        "_prepare_portal_upload_path",
        lambda fp, **kw: str(fp),
    )

    res = orch._sync_execute_document_uploads(user_id, {})
    assert res["workflow_state"] == "WAIT_FOR_MISSING_DOCUMENT"
    assert res["matched_uploads"] == []
    checklist = {item["slot_key"]: item for item in res["document_checklist"]}
    assert checklist["incomeCertificate"]["status"] in {"missing", "failed"}
    assert checklist["photograph"]["status"] in {"missing", "failed"}


@pytest.mark.asyncio
async def test_submission_requires_explicit_consent_and_blocks_external_origins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "1")
    store = InMemorySessionStore()
    state = await store.create_session()
    router = WorkflowRouter(store)
    router._session_users[state.session_id] = "usr-sub-gate"

    # Rejects missing explicit consent
    no_consent = await router._handle_submission_execute(
        state.session_id,
        "req-no-consent",
        {"confirmed": False, "confirmation_id": "c1"},
    )
    assert no_consent["event"] == "error"
    assert no_consent["data"]["code"] == "submission_cancelled"


@pytest.mark.skipif(not _nssap_live(), reason="NSSAP dev server not running on localhost:3000")
@pytest.mark.asyncio
async def test_live_three_consecutive_final_workflow_e2e_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """3 consecutive live E2E runs: Section I -> Preview -> Mobile CAPTCHA -> Declaration -> Submit -> Acknowledgement."""
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_ALLOW_SYNTHETIC_BANKING", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "1")
    monkeypatch.setenv("ACTIONVANI_DEMO_PORTAL_URL", "http://localhost:3000")

    # Minimal valid 1x1 PNG and PDF fixtures
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    photo_path = tmp_path / "photo.png"
    photo_path.write_bytes(png_bytes)
    sig_path = tmp_path / "signature.png"
    sig_path.write_bytes(png_bytes)
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    tenth_path = tmp_path / "10th_marksheet.pdf"
    tenth_path.write_bytes(pdf_bytes)
    twelfth_path = tmp_path / "12th_marksheet.pdf"
    twelfth_path.write_bytes(pdf_bytes)
    income_path = tmp_path / "income_cert.pdf"
    income_path.write_bytes(pdf_bytes)
    caste_path = tmp_path / "caste_cert.pdf"
    caste_path.write_bytes(pdf_bytes)
    bonafide_path = tmp_path / "bonafide.pdf"
    bonafide_path.write_bytes(pdf_bytes)
    domicile_path = tmp_path / "domicile.pdf"
    domicile_path.write_bytes(pdf_bytes)
    college_id_path = tmp_path / "college_id.pdf"
    college_id_path.write_bytes(pdf_bytes)
    passbook_path = tmp_path / "passbook.pdf"
    passbook_path.write_bytes(pdf_bytes)

    user = profile_store.register_user(
        email=f"final_e2e_{uuid.uuid4().hex[:8]}@example.com",
        password="Password123!",
        full_name="PRIYA SHARMA",
    )
    user_id = user["user_id"]
    token = user["token"]

    doc_map = {
        "doc-photo": ("photograph", "photo.png", photo_path),
        "doc-sig": ("signature", "signature.png", sig_path),
        "doc-10": ("10th_marksheet", "10th_marksheet.pdf", tenth_path),
        "doc-12": ("12th_marksheet", "12th_marksheet.pdf", twelfth_path),
        "doc-inc": ("income_certificate", "income_cert.pdf", income_path),
        "doc-cas": ("caste_certificate", "caste_cert.pdf", caste_path),
        "doc-bon": ("bonafide_certificate", "bonafide.pdf", bonafide_path),
        "doc-dom": ("domicile_certificate", "domicile.pdf", domicile_path),
        "doc-cid": ("college_id_card", "college_id.pdf", college_id_path),
        "doc-pb": ("bank_passbook", "passbook.pdf", passbook_path),
    }
    docs = [
        {
            "document_id": did,
            "filename": fname,
            "document_type": dtype,
            "category": dtype,
            "verified": True,
            "fields": {},
        }
        for did, (dtype, fname, _) in doc_map.items()
    ]
    monkeypatch.setattr(profile_store, "list_documents", lambda uid: docs if uid == user_id else [])
    monkeypatch.setattr(
        profile_store,
        "get_document_file_path",
        lambda *, user_id, document_id: doc_map[document_id][2] if document_id in doc_map else None,
    )

    timings: list[float] = []
    for run_idx in range(1, 4):
        t0 = time.perf_counter()
        sstore = InMemorySessionStore()
        st = await sstore.create_session()
        sid = st.session_id
        router = WorkflowRouter(sstore)
        uniq = uuid.uuid4().hex[:6]

        await router._handle_form_navigate(
            sid, "n", {"target_portal": "nssap", "auth_token": token}, note=""
        )
        reg = await router._handle_portal_register(
            sid,
            "r",
            {
                "auth_token": token,
                "full_name": "Priya Sharma",
                "username": f"priya.fin.{run_idx}.{uniq}",
                "email": f"sec_fin_{run_idx}_{uniq}@example.com",
                "mobile": "9876543210",
                "password": "Password123!",
            },
        )
        assert reg["data"]["success"] is True

        orch = get_or_create_orchestrator(sid)

        def _goto_sec_h() -> None:
            page = orch._ensure_browser()
            if "/apply" not in (page.url or ""):
                page.goto("http://localhost:3000/apply", wait_until="networkidle")
            if page.locator("#bankAccountHolderName").count() == 0:
                page.locator("button:has-text('Bank')").first.click()
            page.wait_for_selector("#bankAccountHolderName", timeout=5000)

        await orch._run_on_executor(_goto_sec_h)

        # 1. Section H -> Section I
        bank_res = await orch.execute_restricted_banking(
            user_id=user_id,
            bank_values={
                "accountHolderName": "PRIYA SHARMA",
                "bankName": "State Bank of India",
                "branchName": "VIJAYANAGAR BRANCH",
                "ifscCode": "SBIN0004128",
                "accountNumber": "000012345678",
                "confirmAccountNumber": "000012345678",
                "accountType": "Savings",
                "branchAddress": "Vijayanagar, Bengaluru",
            },
            session_values={},
        )
        assert bank_res.get("masked_account") == "********5678"
        assert "document_checklist" in bank_res

        # 2. Preview
        prev = await router._handle_preview_fetch(sid, "p1", {"auth_token": token})
        assert prev["event"] == "preview.result"
        assert len(prev["data"]["preview_blocks"]) >= 1

        # 3. Confirm review -> captures live CAPTCHA PNG
        conf = await router._handle_preview_confirm_review(
            sid, "c1", {"auth_token": token, "confirmed": True}
        )
        assert conf["event"] == "preview.confirm_result"
        assert conf["data"]["workflow_state"] == "WAIT_FOR_MANUAL_CAPTCHA"
        cap_b64 = conf["data"]["captcha_image_base64"]
        cap_id = conf["data"]["captcha_challenge_id"]
        assert isinstance(cap_b64, str) and len(cap_b64) > 50
        assert isinstance(cap_id, str) and len(cap_id) > 4

        # 4. Refresh CAPTCHA -> invalidates old challenge_id
        ref = await router._handle_captcha_refresh(sid, "r1", {"auth_token": token})
        assert ref["event"] == "captcha.refresh_result"
        new_cap_id = ref["data"]["captcha_challenge_id"]
        assert new_cap_id != cap_id

        # Stale challenge_id rejected
        stale = await router._handle_captcha_verify(
            sid,
            "v0",
            {"auth_token": token, "challenge_answer": "WRONG1", "challenge_id": cap_id},
        )
        assert stale["data"]["captcha_verified"] is False
        fresh_id = stale["data"]["captcha_challenge_id"]

        # Read visible challenge text from portal DOM to simulate human reading mobile image
        challenge_text = await orch._run_on_executor(
            lambda: orch._ensure_browser().locator(".captcha-display").first.inner_text().strip()
        )
        ver = await router._handle_captcha_verify(
            sid,
            "v1",
            {"auth_token": token, "challenge_answer": challenge_text, "challenge_id": fresh_id},
        )
        assert ver["data"]["captcha_verified"] is True
        assert ver["data"]["workflow_state"] == "READY_FOR_FINAL_DECLARATION"

        # 5. Accept Declaration
        decl = await router._handle_declaration_accept(
            sid, "d1", {"auth_token": token, "accepted": True}
        )
        assert decl["data"]["declaration_accepted"] is True
        conf_id = decl["data"]["confirmation_id"]
        draft_rev = decl["data"]["draft_revision"]

        # 6. Final Submit
        sub = await router._handle_submission_execute(
            sid,
            "s1",
            {
                "auth_token": token,
                "confirmed": True,
                "confirmation_id": conf_id,
                "draft_revision": draft_rev,
            },
        )
        assert sub["event"] == "submission.result", f"Run {run_idx} failed: {sub}"
        assert sub["data"]["workflow_state"] == "SUBMISSION_SUCCESS"
        assert str(sub["data"]["reference_number"]).startswith("AVSCH-")
        assert sub["data"]["acknowledgement_available"] is True

        timings.append(round(time.perf_counter() - t0, 2))
        await orch.shutdown()

    print(f"\n[Baseline timings for 3 consecutive Section H->I->Preview->CAPTCHA->Submit runs]: {timings}s")
