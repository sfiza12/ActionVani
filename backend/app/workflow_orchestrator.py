"""Per-session workflow orchestrator for ActionVani Milestone 2.

Responsibilities:
- Owns one ThreadPoolExecutor(max_workers=1) so all synchronous Playwright
  calls run on the same worker thread (required by playwright.sync_api).
- Keeps transient portal state (DOM metadata, extracted fields, portal
  mappings, validation results) in memory only – never persisted in SessionState.
- application_draft (citizen information) lives exclusively in
  InMemorySessionStore and is never cleared here.
- Implements safe browser crash detection and recovery inside the existing
  worker thread (no nested executor submissions).
- Idempotent, race-safe shutdown: waits for in-flight futures, closes the
  browser on the same thread, then shuts down the executor.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError, Page

from app.banking_service import (
    mask_account_number,
    validate_banking_payload,
)
from app.conversational_resolver import (
    filter_selectable_options,
    format_field_acknowledgement,
    format_friendly_validation_error,
    format_natural_question,
    resolve_dropdown_option,
)
from app.document_matcher import (
    format_missing_document_question,
    match_documents_to_slots,
)
from app.profile_store import profile_store
from app.sensitive_data import contains_restricted_secret
from app.receipt_store import receipt_store


def is_nssap_demo_submission_enabled() -> bool:
    """Explicit default-off guard for guarded NSSAP demonstration submission."""
    portal_on = os.getenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
    sub_on = os.getenv("ACTIONVANI_DEMO_SUBMISSION_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
    return portal_on and sub_on
from app.sensitive_data import is_sensitive_field_identifier
from app.session_store import _SubmissionAuthorization
from browser.browser_manager import BrowserManager, BrowserManagerError
from browser.dom_extractor import DOMExtractor
from browser.form_filler import FormFiller
from browser.navigation import NavigationManager, NavigationResult
from browser.nssap_portal import (
    advance_nssap_section,
    detect_nssap_portal_state,
    get_active_section_info,
    navigate_dashboard_to_application,
    navigate_homepage_to_login_or_apply,
    perform_nssap_login,
)
from browser.security import SecurityError, SecurityPolicy, get_demo_portal_config
from browser.validator import FormValidator

logger = logging.getLogger("actionvani.orchestrator")


class OrchestratorConfigurationError(ValueError):
    """Raised when an active session is requested with conflicting settings."""


# Local demo form path.  Used only when allow_file_scheme is True (demo mode).
_DEMO_FORM_PATH = Path(__file__).parent.parent / "demo_scholarship_form.html"
_DEMO_FORM_URI = _DEMO_FORM_PATH.resolve().as_uri()

# How long to wait for in-flight futures during shutdown before giving up.
_SHUTDOWN_GRACE_SECONDS = 15.0


def _is_browser_crash(exc: Exception, browser_manager: BrowserManager) -> bool:
    """Return True when the exception indicates a genuine browser disconnection.

    Ordinary Playwright errors (locator not found, navigation timeout, invalid
    selector) must NOT trigger a full browser restart.
    """
    if not isinstance(exc, PlaywrightError):
        return False
    # Primary signal: the BrowserManager itself reports disconnection.
    if not browser_manager.is_running:
        return True
    # Secondary: Playwright error message mentions closed/disconnected browser.
    msg = str(exc).lower()
    return any(
        phrase in msg
        for phrase in (
            "browser has been closed",
            "browser disconnected",
            "target closed",
            "connection closed",
        )
    )


class SubmissionTracker:
    """Thread-safe in-memory tracker for submission outcomes.

    A submission_id is generated *before* the browser submit action.
    After a successful submit the id is marked as 'success'.
    After a confirmed failure it is marked as 'failed'.
    If neither happens (crash / unknown) the id stays as 'in_progress'.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: dict[str, str] = {}  # submission_id -> status

    def start(self) -> str:
        sub_id = secrets.token_urlsafe(16)
        with self._lock:
            self._records[sub_id] = "in_progress"
        return sub_id

    def finish(self, sub_id: str, *, success: bool) -> None:
        with self._lock:
            if sub_id in self._records:
                self._records[sub_id] = "success" if success else "failed"

    def status(self, sub_id: str) -> str | None:
        with self._lock:
            return self._records.get(sub_id)

    def any_in_progress(self) -> bool:
        with self._lock:
            return any(v == "in_progress" for v in self._records.values())


class WorkflowOrchestrator:
    """Single-session orchestrator that runs browser automation on a dedicated thread.

    Usage::

        orch = WorkflowOrchestrator(session_id, demo_mode=True)
        # All public methods are async – awaitable from FastAPI handlers.
        result = await orch.navigate(url)
        result = await orch.extract()
        result = await orch.ai_map(user_info, reasoning_fn)
        result = await orch.fill(values)
        result = await orch.validate(values)
        result = await orch.request_confirmation(session_store, revision)
        result = await orch.submit(submission_authorization)
        await orch.shutdown()
    """

    def __init__(
        self,
        session_id: str,
        *,
        demo_mode: bool = False,
        headless: bool = True,
    ) -> None:
        self._session_id = session_id
        self._demo_mode = demo_mode
        self._headless = self._resolve_headless_mode(headless)

        # Executor: single thread, all Playwright calls go here.
        self._executor: ThreadPoolExecutor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"orch-{session_id[:8]}",
        )
        # Track in-flight asyncio-wrapped futures so shutdown can wait.
        self._inflight: set[asyncio.Future[Any]] = set()
        self._inflight_lock = threading.Lock()

        # Shutdown state
        self._accept_new = True
        self._shutdown_done = False
        self._shutdown_lock = asyncio.Lock()

        # Browser resources (created lazily on first use, on executor thread)
        self._browser_manager: BrowserManager | None = None
        self._page: Page | None = None

        # Transient portal state (never touches SessionState.application_draft)
        self._dom_fields: list[dict[str, Any]] = []
        self._dom_revision = 0
        self._ai_result: dict[str, Any] = {}
        self._ai_adapter: Any = None
        self._ai_request_id: str | None = None
        self._ai_draft_revision: int | None = None
        self._validation_result: dict[str, Any] = {}
        self._fill_result: dict[str, Any] = {}
        self._reviewed_form_fingerprint: str | None = None
        self._reviewed_draft_revision: int | None = None
        self._reviewed_dom_revision: int | None = None
        self._active_captcha_challenge_id: str | None = None
        self._form_state_key = secrets.token_bytes(32)
        self._portal_state_ready = False
        self._completed_sections: list[str] = []
        self._pending_question: dict[str, Any] | None = None
        self._section_state: str = "IDLE"

        # Submission safety
        self._submission_tracker = SubmissionTracker()
        self._active_submission_id: str | None = None
        self._demo_submission_allowed = False
        self._nssap_review_confirmed: bool = False
        self._nssap_preview_fingerprint: str | None = None
        self._nssap_captcha_verified: bool = False
        self._nssap_declaration_accepted: bool = False
        self._nssap_submission_in_flight: bool = False
        self._nssap_submission_result: dict[str, Any] | None = None

        # Resource health (independent of session workflow status)
        self.resource_health: str = "ok"  # ok | degraded | failed

    # ------------------------------------------------------------------
    # Public async API
    # ------------------------------------------------------------------

    async def navigate(
        self, url: str, *, advance_to_login: bool = False
    ) -> dict[str, Any]:
        """Navigate the browser to *url* and reset transient portal state."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_navigate, url, advance_to_login
        )

    async def portal_login(
        self, *, username: str, password: str
    ) -> dict[str, Any]:
        """Authenticate on the active NSSAP portal, open /apply, and extract Section A."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_portal_login, username, password)

    async def execute_section_step(
        self, *, values: dict[str, Any], advance: bool = True
    ) -> dict[str, Any]:
        """Run the multi-section discover->extract->fill->reextract->validate->advance loop."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_execute_section_step, dict(values), advance
        )

    async def resume_pending_question(
        self,
        *,
        question_id: str,
        value: Any,
        all_values: dict[str, Any],
        advance: bool = True,
    ) -> dict[str, Any]:
        """Correlate a user answer to the active pending question and resume execution."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_resume_pending_question,
            question_id,
            value,
            dict(all_values),
            advance,
        )

    async def inspect_document_slots(self) -> dict[str, Any]:
        """Inspect live document upload slots on the active portal page."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_inspect_document_slots)

    def _sync_inspect_document_slots(self) -> dict[str, Any]:
        def _do_inspect(page: Page) -> dict[str, Any]:
            slots = page.evaluate(
                """() => {
                    const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
                    return inputs.map((el, idx) => {
                        const rawId = el.id || '';
                        let slotKey = rawId.startsWith('doc_upload_') ? rawId.slice('doc_upload_'.length) : (rawId || `file_${idx}`);
                        if (rawId === 'bankPassbookInlineUpload') slotKey = 'bankPassbook';
                        const card = el.closest('.file-upload-row') || el.closest('.file-upload-card') || el.closest('.form-field') || el.parentElement;
                        const lblEl = card ? card.querySelector('label, .file-upload-label, strong') : null;
                        const label = lblEl ? lblEl.innerText.trim() : slotKey;
                        const cardText = card ? (card.innerText || '') : '';
                        const attached = /remove/i.test(cardText) || (el.files && el.files.length > 0);
                        const required = el.required || (label.includes('*') && !/optional|conditional/i.test(cardText));
                        let maxSizeKb = 2048;
                        const kbMatch = cardText.match(/max\\s+(\\d+)\\s*kb/i);
                        const mbMatch = cardText.match(/max\\s+(\\d+)\\s*mb/i);
                        if (kbMatch) maxSizeKb = parseInt(kbMatch[1], 10);
                        else if (mbMatch) maxSizeKb = parseInt(mbMatch[1], 10) * 1024;
                        return {
                            slot_key: slotKey,
                            selector: rawId ? `#${rawId}` : 'input[type="file"]',
                            label,
                            accept: el.accept || '.pdf,.jpg,.jpeg,.png',
                            max_size_kb: maxSizeKb,
                            required: Boolean(required),
                            attached: Boolean(attached),
                        };
                    });
                }"""
            ) or []
            return {"success": True, "slots": slots}

        try:
            return self._execute_playwright(_do_inspect)
        except Exception:
            return self._error("inspect_error", "Could not inspect portal document slots.")

    async def execute_document_uploads(
        self,
        *,
        user_id: str,
        session_values: dict[str, Any],
    ) -> dict[str, Any]:
        """Match vault documents to live portal slots, attach via Playwright, and report missing/ambiguous items."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_execute_document_uploads, user_id, session_values
        )

    def _invalidate_nssap_review_and_consent(self) -> None:
        """Invalidate prior preview, review, CAPTCHA, and declaration when NSSAP data changes."""
        self._nssap_review_confirmed = False
        self._nssap_captcha_verified = False
        self._nssap_declaration_accepted = False
        self._nssap_preview_fingerprint = None

    def _prepare_portal_upload_path(
        self,
        file_path: str,
        *,
        accept: str | None = None,
        max_size_kb: int | None = None,
        slot_key: str = "",
    ) -> str:
        """Convert PDF image documents (e.g. photo/signature) to JPG when portal rejects PDF."""
        src = Path(file_path)
        if not src.is_file() or src.suffix.lower() != ".pdf":
            return file_path
        acc_low = str(accept or "").lower()
        allows_pdf = ".pdf" in acc_low or not acc_low
        allows_jpg = any(ext in acc_low for ext in (".jpg", ".jpeg", ".png"))
        if allows_pdf and slot_key not in {"photograph", "signature"}:
            return file_path
        if not allows_jpg and slot_key not in {"photograph", "signature"}:
            return file_path
        try:
            import tempfile
            import pymupdf

            doc = pymupdf.open(str(src))
            try:
                page = doc[0]
                pix = page.get_pixmap(dpi=150)
                out_dir = Path(tempfile.gettempdir()) / "actionvani_portal_uploads"
                out_dir.mkdir(parents=True, exist_ok=True)
                out_path = out_dir / f"{src.stem}.jpg"
                pix.save(str(out_path))
                limit_bytes = int(max_size_kb or 300) * 1024
                if out_path.stat().st_size > limit_bytes:
                    pix_small = page.get_pixmap(dpi=96)
                    pix_small.save(str(out_path))
                return str(out_path)
            finally:
                doc.close()
        except Exception:
            logger.debug("Could not rasterize PDF upload %s for image-only slot", src.name)
            return file_path

    def _sync_execute_document_uploads(
        self, user_id: str, session_values: dict[str, Any]
    ) -> dict[str, Any]:
        self._invalidate_nssap_review_and_consent()
        inspected = self._sync_inspect_document_slots()
        if not inspected.get("success"):
            return inspected
        slots = inspected.get("slots") or []
        if not slots:
            return {
                "success": False,
                "workflow_state": "NO_DOCUMENT_SLOTS",
                "portal_message": "Document upload slots are not currently visible on the portal page.",
                "matched_uploads": [],
                "missing_documents": [],
                "ambiguous_documents": [],
                "pending_document": None,
            }

        user_docs = profile_store.list_documents(user_id)
        plan = match_documents_to_slots(
            slots=slots,
            documents=user_docs,
            file_path_resolver=lambda doc_id: profile_store.get_document_file_path(
                user_id=user_id, document_id=doc_id
            ),
            session_values=session_values,
        )

        slot_meta = {str(s.get("slot_key") or ""): s for s in slots}
        matched_uploads: list[dict[str, Any]] = []
        failed_uploads: list[dict[str, Any]] = []
        status_by_slot: dict[str, dict[str, Any]] = {}

        for s in slots:
            sk = str(s.get("slot_key") or "")
            if s.get("attached"):
                item_info = {
                    "slot_key": sk,
                    "label": str(s.get("label") or sk),
                    "document_id": None,
                    "filename": None,
                    "acknowledged": True,
                }
                matched_uploads.append(item_info)
                status_by_slot[sk] = {"status": "uploaded_verified", "reason": None}

        for item in plan.matched:
            s_info = slot_meta.get(item.slot_key, {})
            upload_path = self._prepare_portal_upload_path(
                item.file_path,
                accept=s_info.get("accept"),
                max_size_kb=s_info.get("max_size_kb"),
                slot_key=item.slot_key,
            )
            p_up = Path(upload_path)
            allowed_exts = [
                ext.strip().lower()
                for ext in str(s_info.get("accept") or ".pdf,.jpg,.jpeg,.png").split(",")
                if ext.strip()
            ]
            max_kb = int(s_info.get("max_size_kb") or 2048)
            if not p_up.is_file():
                reason = "This document could not be read. Please select another file."
                failed_uploads.append({"slot_key": item.slot_key, "label": item.label, "reason": reason})
                status_by_slot[item.slot_key] = {"status": "failed", "reason": reason, "filename": item.filename}
                continue
            if allowed_exts and p_up.suffix.lower() not in allowed_exts:
                exts_label = ", ".join(e.lstrip(".").upper() for e in allowed_exts)
                reason = f"Please upload a {exts_label} file."
                failed_uploads.append({"slot_key": item.slot_key, "label": item.label, "reason": reason})
                status_by_slot[item.slot_key] = {"status": "failed", "reason": reason, "filename": item.filename}
                continue
            if p_up.stat().st_size > max_kb * 1024:
                reason = f"This file exceeds the permitted size ({max_kb} KB)."
                failed_uploads.append({"slot_key": item.slot_key, "label": item.label, "reason": reason})
                status_by_slot[item.slot_key] = {"status": "failed", "reason": reason, "filename": item.filename}
                continue

            up_res = self._sync_upload_document_file(upload_path, selector=item.selector)
            if up_res.get("success") and up_res.get("acknowledged"):
                matched_uploads.append(
                    {
                        "slot_key": item.slot_key,
                        "label": item.label,
                        "document_id": item.document_id,
                        "filename": item.filename,
                        "acknowledged": True,
                    }
                )
                status_by_slot[item.slot_key] = {
                    "status": "uploaded_verified",
                    "document_id": item.document_id,
                    "filename": item.filename,
                    "reason": None,
                }
            else:
                reason = str(up_res.get("error") or "Portal did not acknowledge attachment.")
                failed_uploads.append(
                    {
                        "slot_key": item.slot_key,
                        "label": item.label,
                        "reason": reason,
                    }
                )
                status_by_slot[item.slot_key] = {
                    "status": "failed",
                    "document_id": item.document_id,
                    "filename": item.filename,
                    "reason": reason,
                }

        for a in plan.ambiguous:
            status_by_slot.setdefault(
                a.slot_key,
                {"status": "ambiguous", "reason": a.prompt},
            )
        for m in plan.missing:
            status_by_slot.setdefault(
                m.slot_key,
                {"status": "missing", "reason": m.conditional_note or "Required document missing."},
            )

        document_checklist: list[dict[str, Any]] = []
        for s in slots:
            sk = str(s.get("slot_key") or "")
            st = status_by_slot.get(sk, {})
            document_checklist.append(
                {
                    "slot_key": sk,
                    "label": str(s.get("label") or sk),
                    "required": bool(s.get("required", True)),
                    "accept": str(s.get("accept") or ".pdf,.jpg,.jpeg,.png"),
                    "max_size_kb": int(s.get("max_size_kb") or 2048),
                    "status": st.get("status") or ("uploaded_verified" if s.get("attached") else "missing"),
                    "document_id": st.get("document_id"),
                    "filename": st.get("filename"),
                    "reason": st.get("reason"),
                }
            )

        if plan.ambiguous:
            amb = plan.ambiguous[0]
            return {
                "success": True,
                "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
                "section_title": "Section I: Document Upload",
                "portal_message": amb.prompt,
                "matched_uploads": matched_uploads,
                "document_checklist": document_checklist,
                "missing_documents": [
                    {"slot_key": m.slot_key, "label": m.label, "conditional_note": m.conditional_note}
                    for m in plan.missing
                ],
                "ambiguous_documents": [
                    {
                        "slot_key": a.slot_key,
                        "label": a.label,
                        "candidate_document_ids": list(a.candidate_document_ids),
                        "candidate_filenames": list(a.candidate_filenames),
                    }
                    for a in plan.ambiguous
                ],
                "pending_document": {
                    "slot_key": amb.slot_key,
                    "label": amb.label,
                    "ambiguous": True,
                    "candidate_document_ids": list(amb.candidate_document_ids),
                    "candidate_filenames": list(amb.candidate_filenames),
                },
            }

        if plan.missing or failed_uploads:
            first_missing = plan.missing[0] if plan.missing else None
            msg = (
                format_missing_document_question(first_missing)
                if first_missing is not None
                else f"Please re-upload {failed_uploads[0]['label']} ({failed_uploads[0]['reason']})."
            )
            pending_slot = (
                {"slot_key": first_missing.slot_key, "label": first_missing.label, "ambiguous": False}
                if first_missing is not None
                else {"slot_key": failed_uploads[0]["slot_key"], "label": failed_uploads[0]["label"], "ambiguous": False}
            )
            return {
                "success": True,
                "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
                "section_title": "Section I: Document Upload",
                "portal_message": msg,
                "matched_uploads": matched_uploads,
                "document_checklist": document_checklist,
                "missing_documents": [
                    {"slot_key": m.slot_key, "label": m.label, "conditional_note": m.conditional_note}
                    for m in plan.missing
                ],
                "ambiguous_documents": [],
                "pending_document": pending_slot,
            }

        return {
            "success": True,
            "workflow_state": "DOCUMENTS_READY",
            "section_title": "Section I: Document Upload",
            "portal_message": f"All {len(matched_uploads)} required document(s) have been attached and verified on the portal.",
            "matched_uploads": matched_uploads,
            "document_checklist": document_checklist,
            "missing_documents": [],
            "ambiguous_documents": [],
            "pending_document": None,
        }

    async def execute_restricted_banking(
        self,
        *,
        user_id: str,
        bank_values: dict[str, Any],
        session_values: dict[str, Any],
    ) -> dict[str, Any]:
        """Fill Section H banking via restricted Playwright controls, attach passbook, advance to Section I, and auto-run Section I."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_execute_restricted_banking, user_id, bank_values, session_values
        )

    def _sync_execute_restricted_banking(
        self,
        user_id: str,
        bank_values: dict[str, Any],
        session_values: dict[str, Any],
    ) -> dict[str, Any]:
        self._invalidate_nssap_review_and_consent()
        val_res = validate_banking_payload(bank_values, auto_confirm=True)
        if not val_res.valid:
            first_err = next(iter(val_res.errors.values()))
            return {
                "success": False,
                "workflow_state": "BANK_VALIDATION_ERROR",
                "portal_message": first_err,
                "validation_errors": [{"field": k, "message": v} for k, v in val_res.errors.items()],
            }

        try:
            page = self._ensure_browser()
            security = self._build_security_policy()
            if not security.is_url_allowed(page.url or ""):
                return self._error("navigation_not_allowed", "Banking is only permitted on an approved origin.")
            section_info = get_active_section_info(page)
            section_title = str(section_info.get("section_title") or "")
            if "section h" not in section_title.lower() and page.locator("#bankAccountHolderName").count() == 0:
                return self._error("wrong_section", "Section H bank details screen is not currently active.")

            b = val_res.sanitized
            page.locator("#bankAccountHolderName").fill(b["accountHolderName"])
            page.locator("#bankName").fill(b["bankName"])
            page.locator("#branchName").fill(b["branchName"])
            page.locator("#bankIfscCode").fill(b["ifscCode"])
            page.locator("#bankAccountNumber").fill(b["accountNumber"])
            page.locator("#bankConfirmAccountNumber").fill(b["confirmAccountNumber"])
            page.locator("#bankAccountType").select_option(b["accountType"])
            page.locator("#bankBranchAddress").fill(b["branchAddress"])

            # Verify all filled Section H values via DOM readback without exposing account numbers
            readback_checks = [
                ("accountHolderName", "#bankAccountHolderName", b["accountHolderName"], False),
                ("bankName", "#bankName", b["bankName"], False),
                ("branchName", "#branchName", b["branchName"], False),
                ("ifscCode", "#bankIfscCode", b["ifscCode"], True),
                ("accountNumber", "#bankAccountNumber", b["accountNumber"], False),
                ("confirmAccountNumber", "#bankConfirmAccountNumber", b["confirmAccountNumber"], False),
                ("accountType", "#bankAccountType", b["accountType"], False),
                ("branchAddress", "#bankBranchAddress", b["branchAddress"], False),
            ]
            readback_errors: list[dict[str, str]] = []
            masked_readback: dict[str, str] = {}
            for field_name, selector, expected, upper_cmp in readback_checks:
                actual = page.locator(selector).input_value().strip()
                norm_actual = actual.upper() if upper_cmp else actual
                norm_expected = expected.upper() if upper_cmp else expected
                if norm_actual != norm_expected:
                    readback_errors.append(
                        {"field": field_name, "message": f"Portal value mismatch for {field_name}."}
                    )
                if "AccountNumber" in field_name or "accountNumber" in field_name:
                    masked_readback[field_name] = mask_account_number(actual)
                else:
                    masked_readback[field_name] = actual
            if readback_errors:
                return {
                    "success": False,
                    "workflow_state": "BANK_VALIDATION_ERROR",
                    "portal_message": "Could not verify one or more entered bank details on the portal.",
                    "validation_errors": readback_errors,
                }

            # Match and attach bank passbook via #bankPassbookInlineUpload
            passbook_slot = [
                {
                    "slot_key": "bankPassbook",
                    "selector": "#bankPassbookInlineUpload",
                    "label": "Bank Passbook Upload (First Page)",
                    "accept": ".pdf,.jpg,.jpeg,.png",
                    "max_size_kb": 2048,
                    "required": True,
                    "attached": page.locator("#bankPassbookInlineUpload").locator("..").locator("..").locator(".file-attached-summary").count() > 0,
                }
            ]
            if not passbook_slot[0]["attached"]:
                user_docs = profile_store.list_documents(user_id)
                plan = match_documents_to_slots(
                    slots=passbook_slot,
                    documents=user_docs,
                    file_path_resolver=lambda doc_id: profile_store.get_document_file_path(
                        user_id=user_id, document_id=doc_id
                    ),
                    session_values=session_values,
                )
                if plan.ambiguous:
                    amb = plan.ambiguous[0]
                    return {
                        "success": True,
                        "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
                        "portal_message": amb.prompt,
                        "pending_document": {
                            "slot_key": "bankPassbook",
                            "label": "Bank Passbook Upload (First Page)",
                            "ambiguous": True,
                            "candidate_document_ids": list(amb.candidate_document_ids),
                            "candidate_filenames": list(amb.candidate_filenames),
                        },
                    }
                if plan.missing or not plan.matched:
                    return {
                        "success": True,
                        "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
                        "portal_message": "Please upload your Bank Passbook (First Page) so I can attach it.",
                        "pending_document": {
                            "slot_key": "bankPassbook",
                            "label": "Bank Passbook Upload (First Page)",
                            "ambiguous": False,
                        },
                    }
                up = self._sync_upload_document_file(plan.matched[0].file_path, selector="#bankPassbookInlineUpload")
                if not up.get("acknowledged"):
                    return {
                        "success": False,
                        "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
                        "portal_message": up.get("error") or "The portal did not acknowledge your Bank Passbook. Please upload another valid file.",
                        "pending_document": {
                            "slot_key": "bankPassbook",
                            "label": "Bank Passbook Upload (First Page)",
                            "ambiguous": False,
                        },
                    }

            adv = advance_nssap_section(page)
            if not adv.get("advanced"):
                return {
                    "success": False,
                    "workflow_state": "BANK_VALIDATION_ERROR",
                    "portal_message": "Please check your bank details and passbook on the portal before continuing.",
                    "validation_errors": adv.get("validation_errors") or [],
                }

            if section_title not in self._completed_sections:
                self._completed_sections.append(section_title)

            # Automatically execute Section I document matching & uploads
            new_section_title = str(
                get_active_section_info(page).get("section_title") or "Section I: Document Upload"
            )
            doc_res = self._sync_execute_document_uploads(user_id, session_values)
            masked = mask_account_number(b["accountNumber"])
            prefix = f"Bank account details ({masked}) and passbook saved. "
            doc_res["portal_message"] = prefix + str(doc_res.get("portal_message") or "")
            doc_res["masked_account"] = masked
            doc_res["masked_readback"] = masked_readback
            doc_res["previous_section"] = section_title
            doc_res["completed_sections"] = list(self._completed_sections)
            doc_res["section_title"] = str(
                get_active_section_info(page).get("section_title") or new_section_title
            )
            return doc_res
        except Exception:
            logger.exception("Section H banking step failed")
            return self._error("banking_error", "Could not complete Section H banking step.")

    async def monitor_section_h_completion(
        self,
        *,
        user_id: str,
        session_values: dict[str, Any],
    ) -> dict[str, Any]:
        """Check whether manual Section H entry finished or advance into Section I."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_monitor_section_h_completion, user_id, session_values
        )

    def _sync_monitor_section_h_completion(
        self, user_id: str, session_values: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            page = self._ensure_browser()
            section_info = get_active_section_info(page)
            section_title = str(section_info.get("section_title") or "")
            if "section i" in section_title.lower() or "document upload" in section_title.lower():
                doc_res = self._sync_execute_document_uploads(user_id, session_values)
                doc_res["section_title"] = section_title
                return doc_res

            if "section h" in section_title.lower() or page.locator("#bankAccountHolderName").count() > 0:
                passbook_attached = (
                    page.locator("#bankPassbookInlineUpload")
                    .locator("..")
                    .locator("..")
                    .locator(".file-attached-summary")
                    .count()
                    > 0
                )
                if not passbook_attached:
                    passbook_slot = [
                        {
                            "slot_key": "bankPassbook",
                            "selector": "#bankPassbookInlineUpload",
                            "label": "Bank Passbook Upload (First Page)",
                            "accept": ".pdf,.jpg,.jpeg,.png",
                            "max_size_kb": 2048,
                            "required": True,
                            "attached": False,
                        }
                    ]
                    user_docs = profile_store.list_documents(user_id)
                    plan = match_documents_to_slots(
                        slots=passbook_slot,
                        documents=user_docs,
                        file_path_resolver=lambda doc_id: profile_store.get_document_file_path(
                            user_id=user_id, document_id=doc_id
                        ),
                        session_values=session_values,
                    )
                    if plan.matched and not plan.ambiguous:
                        self._sync_upload_document_file(
                            plan.matched[0].file_path,
                            selector="#bankPassbookInlineUpload",
                        )
                adv = advance_nssap_section(page)
                if adv.get("advanced"):
                    if section_title not in self._completed_sections:
                        self._completed_sections.append(section_title)
                    doc_res = self._sync_execute_document_uploads(user_id, session_values)
                    doc_res["section_title"] = str(get_active_section_info(page).get("section_title") or "Section I: Document Upload")
                    return doc_res
                return {
                    "success": False,
                    "workflow_state": "WAIT_FOR_BANK_DETAILS",
                    "section_title": section_title,
                    "portal_message": "Section H bank details or passbook are still incomplete in the browser. Please complete them and tap Check Again.",
                    "validation_errors": adv.get("validation_errors") or [],
                }

            return {
                "success": False,
                "workflow_state": "WAIT_FOR_BANK_DETAILS",
                "section_title": section_title,
                "portal_message": "Waiting for Section H bank details in the browser.",
            }
        except Exception:
            return self._error("banking_error", "Could not inspect Section H browser status.")

    async def resume_active_workflow(
        self,
        *,
        user_id: str,
        session_values: dict[str, Any],
    ) -> dict[str, Any]:
        """Inspect actual browser section state and resume execution safely."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_resume_active_workflow, user_id, session_values
        )

    def _sync_resume_active_workflow(
        self, user_id: str, session_values: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            page = self._ensure_browser()
            section_info = get_active_section_info(page)
            section_title = str(section_info.get("section_title") or "")
            low = section_title.lower()
            if "section h" in low or page.locator("#bankAccountHolderName").count() > 0:
                return self._sync_monitor_section_h_completion(user_id, session_values)
            if "section i" in low or "document upload" in low:
                doc_res = self._sync_execute_document_uploads(user_id, session_values)
                if doc_res.get("workflow_state") in {"PREVIEW_READY", "WAIT_FOR_PREVIEW"}:
                    return self._sync_extract_application_preview()
                return doc_res
            if "preview" in low or page.locator("#reviewConfirmedCheckbox").count() > 0:
                return self._sync_extract_application_preview()
            from app.candidate_resolver import build_section_candidate_values

            cand = build_section_candidate_values(
                user_id=user_id,
                session_values=dict(session_values),
                section_title=section_title,
            )
            merged_vals = dict(cand.resolved_values)
            merged_vals.update(session_values)
            return self._sync_execute_section_step(
                merged_vals,
                advance=True,
            )
        except Exception:
            logger.exception("Failed to resume active workflow")
            return self._error("resume_error", "Could not resume the active application section.")

    async def extract_application_preview(self) -> dict[str, Any]:
        """Advance from Section I (if needed) to Preview and extract rendered DOM summary."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_extract_application_preview)

    def _sync_extract_application_preview(self) -> dict[str, Any]:
        try:
            page = self._ensure_browser()
            title_text = str(get_active_section_info(page).get("section_title") or "")
            if "preview" not in title_text.lower():
                btn = page.locator('button:has-text("Save and Preview Application")').first
                if btn.count() > 0:
                    btn.click()
                    page.wait_for_function(
                        "() => (document.querySelector('#active-form-section-title')?.innerText || '').toLowerCase().includes('preview')",
                        timeout=4000,
                    )
                    title_text = str(get_active_section_info(page).get("section_title") or "")

            if "preview" not in title_text.lower() and page.locator("#reviewConfirmedCheckbox").count() == 0:
                return {
                    "success": False,
                    "workflow_state": "WAIT_FOR_MISSING_DOCUMENT",
                    "portal_message": "Could not open Application Preview yet. Please ensure all required documents are attached.",
                }

            blocks = page.evaluate(
                """() => {
                    return Array.from(document.querySelectorAll('.preview-block')).map(block => {
                        const heading = block.querySelector('.preview-block-title')?.innerText?.trim() || 'Section';
                        const rows = Array.from(block.querySelectorAll('tbody tr')).map(tr => {
                            const k = tr.querySelector('th')?.innerText?.trim() || '';
                            const v = tr.querySelector('td')?.innerText?.trim() || '';
                            return { label: k, value: v };
                        });
                        return { title: heading, rows };
                    });
                }"""
            ) or []
            self._nssap_preview_fingerprint = hashlib.sha256(
                json.dumps(blocks, sort_keys=True).encode("utf-8")
            ).hexdigest()
            sanitized_blocks = self._sanitize_preview_blocks(blocks)
            missing_warnings: list[str] = []
            for blk in sanitized_blocks:
                sec_name = str(blk.get("title") or "Section")
                for r in blk.get("rows") or []:
                    v = str(r.get("value") or "").strip()
                    if not v or v in {"—", "-", "Not Specified", "Pending"}:
                        missing_warnings.append(f"{sec_name}: {r.get('label', 'Field')} is missing or unverified.")
            return {
                "success": True,
                "workflow_state": "WAIT_FOR_REVIEW_CONFIRMATION",
                "section_title": title_text or "Application Preview & Verification",
                "preview_blocks": sanitized_blocks,
                "missing_warnings": missing_warnings,
                "portal_message": "I've opened the Application Preview. Please review your details and confirm when you're ready to proceed to CAPTCHA verification.",
            }
        except Exception:
            return self._error("preview_error", "Could not extract application preview from the portal.")

    @staticmethod
    def _sanitize_preview_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Mask banking/sensitive values on the backend before WebSocket serialization."""
        sanitized: list[dict[str, Any]] = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            rows_out: list[dict[str, str]] = []
            for row in block.get("rows") or []:
                if not isinstance(row, dict):
                    continue
                label = str(row.get("label") or "")
                val = str(row.get("value") or "")
                low = label.lower()
                if any(tok in low for tok in ("confirm account", "re-enter account", "reenter account")):
                    masked_val = "[MASKED]" if val else ""
                elif "account" in low and any(c.isdigit() for c in val):
                    digits = "".join(c for c in val if c.isdigit())
                    masked_val = mask_account_number(digits) if digits else "[MASKED]"
                elif "ifsc" in low and val:
                    masked_val = f"{val[:4]}XXXX{val[-3:]}" if len(val) >= 7 else "[MASKED]"
                elif any(tok in low for tok in ("password", "pin", "otp", "secret", "token", "aadhaar", "pan")):
                    masked_val = "[REDACTED]" if val else ""
                elif contains_restricted_secret(val):
                    masked_val = "[REDACTED]"
                else:
                    masked_val = val
                rows_out.append({"label": label, "value": masked_val})
            sanitized.append({
                "title": str(block.get("title") or "Section"),
                "rows": rows_out,
            })
        return sanitized

    async def confirm_application_review(self, *, confirmed: bool) -> dict[str, Any]:
        """Check #reviewConfirmedCheckbox only after explicit user approval and proceed to CAPTCHA."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_confirm_application_review, confirmed)

    def _sync_confirm_application_review(self, confirmed: bool) -> dict[str, Any]:
        if not confirmed:
            return {
                "success": True,
                "workflow_state": "WAIT_FOR_REVIEW_CONFIRMATION",
                "portal_message": "Review paused. Let me know if you want to edit any section or confirm when ready.",
            }
        try:
            page = self._ensure_browser()
            cb = page.locator("#reviewConfirmedCheckbox")
            if cb.count() == 0:
                return self._error("wrong_section", "Application Preview review checkbox is not visible.")
            if not cb.is_checked():
                cb.check()
            self._nssap_review_confirmed = True
            self._nssap_captcha_verified = False
            self._nssap_declaration_accepted = False
            btn = page.locator('button:has-text("Proceed to CAPTCHA & Submission")').first
            if btn.count() > 0:
                btn.click()
                page.wait_for_function(
                    "() => Boolean(document.querySelector('#captchaAnswerInput'))",
                    timeout=4000,
                )
            captcha_payload = self._capture_captcha_challenge(page)
            return {
                "success": True,
                "workflow_state": "WAIT_FOR_MANUAL_CAPTCHA",
                "section_title": "CAPTCHA Verification & Final Submission",
                "captcha_challenge_id": captcha_payload.get("captcha_challenge_id"),
                "captcha_image_base64": captcha_payload.get("captcha_image_base64"),
                "portal_message": "Review confirmed. Please enter the CAPTCHA code shown on your phone.",
            }
        except Exception:
            return self._error("review_confirm_error", "Could not confirm application review.")

    def _capture_captcha_challenge(self, page: Page) -> dict[str, Any]:
        """Capture the live portal CAPTCHA element as base64 PNG with a fresh challenge_id."""
        import base64 as _b64

        challenge_id = secrets.token_urlsafe(12)
        self._active_captcha_challenge_id = challenge_id
        b64_img = ""
        try:
            cap_el = page.locator(".captcha-display").first
            if cap_el.count() == 0:
                cap_el = page.locator(".captcha-row").first
            if cap_el.count() > 0 and cap_el.is_visible():
                png_bytes = cap_el.screenshot(type="png")
                b64_img = _b64.b64encode(png_bytes).decode("ascii")
        except Exception:
            b64_img = ""
        return {
            "captcha_challenge_id": challenge_id,
            "captcha_image_base64": b64_img,
        }

    async def refresh_captcha_challenge(self) -> dict[str, Any]:
        """Click the portal Refresh Challenge button and return the updated CAPTCHA image."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_refresh_captcha_challenge)

    def _sync_refresh_captcha_challenge(self) -> dict[str, Any]:
        try:
            page = self._ensure_browser()
            if page.locator("#captchaAnswerInput").count() == 0:
                return self._error("wrong_section", "CAPTCHA verification screen is not currently active.")
            ref_btn = page.locator('button:has-text("Refresh Challenge")').first
            if ref_btn.count() > 0:
                ref_btn.click()
                page.wait_for_timeout(150)
            inp = page.locator("#captchaAnswerInput")
            if inp.count() > 0:
                inp.fill("")
            self._nssap_captcha_verified = False
            captcha_payload = self._capture_captcha_challenge(page)
            return {
                "success": True,
                "workflow_state": "WAIT_FOR_MANUAL_CAPTCHA",
                "section_title": "CAPTCHA Verification & Final Submission",
                "captcha_challenge_id": captcha_payload.get("captcha_challenge_id"),
                "captcha_image_base64": captcha_payload.get("captcha_image_base64"),
                "portal_message": "CAPTCHA refreshed. Please enter the new characters shown.",
            }
        except Exception:
            return self._error("captcha_refresh_error", "Could not refresh CAPTCHA on the portal.")

    async def submit_manual_captcha_verification(
        self, *, challenge_answer: str, challenge_id: str | None = None
    ) -> dict[str, Any]:
        """Enter user-provided manual CAPTCHA answer, verify in browser, and STOP before final declaration/submission."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_submit_manual_captcha_verification, challenge_answer, challenge_id
        )

    def _sync_submit_manual_captcha_verification(
        self, challenge_answer: str, challenge_id: str | None = None
    ) -> dict[str, Any]:
        clean = str(challenge_answer or "").strip()
        if not clean:
            return {
                "success": False,
                "workflow_state": "WAIT_FOR_MANUAL_CAPTCHA",
                "portal_message": "Please enter the CAPTCHA characters displayed on your screen.",
            }
        try:
            page = self._ensure_browser()
            inp = page.locator("#captchaAnswerInput")
            if inp.count() == 0:
                return self._error("wrong_section", "CAPTCHA verification screen is not currently active.")
            if (
                challenge_id
                and self._active_captcha_challenge_id
                and challenge_id != self._active_captcha_challenge_id
            ):
                fresh = self._capture_captcha_challenge(page)
                return {
                    "success": False,
                    "workflow_state": "WAIT_FOR_MANUAL_CAPTCHA",
                    "captcha_verified": False,
                    "captcha_challenge_id": fresh.get("captcha_challenge_id"),
                    "captcha_image_base64": fresh.get("captcha_image_base64"),
                    "portal_message": "This CAPTCHA challenge expired or was refreshed. Please enter the updated characters.",
                }
            inp.fill(clean)
            page.locator('button:has-text("Verify")').first.click()
            page.wait_for_timeout(150)

            success_box = page.locator(".notice-box-success")
            if success_box.count() > 0 and success_box.first.is_visible():
                self._nssap_captcha_verified = True
                self._active_captcha_challenge_id = None
                decl_el = page.locator(".declaration-text")
                decl_text = decl_el.first.inner_text().strip() if decl_el.count() > 0 else ""
                # Phase 2F/2G safety boundary: NEVER auto-check #finalDeclarationCheckbox or click Confirm Submission here.
                return {
                    "success": True,
                    "workflow_state": "READY_FOR_FINAL_DECLARATION",
                    "section_title": "CAPTCHA Verification & Final Submission",
                    "captcha_verified": True,
                    "declaration_text": decl_text,
                    "declaration_accepted": False,
                    "final_submission_disabled": not is_nssap_demo_submission_enabled(),
                    "portal_message": (
                        "CAPTCHA verified. Please review and explicitly accept the Applicant Declaration before final submission."
                    ),
                }

            err_box = page.locator(".notice-box-error")
            err_msg = (
                err_box.first.inner_text().strip()
                if err_box.count() > 0 and err_box.first.is_visible()
                else "CAPTCHA did not match. Please try again or refresh."
            )
            fresh = self._capture_captcha_challenge(page)
            return {
                "success": False,
                "workflow_state": "WAIT_FOR_MANUAL_CAPTCHA",
                "captcha_verified": False,
                "captcha_challenge_id": fresh.get("captcha_challenge_id"),
                "captcha_image_base64": fresh.get("captcha_image_base64"),
                "portal_message": err_msg,
            }
        except Exception:
            return self._error("captcha_error", "Could not verify CAPTCHA on the portal.")

    async def extract_final_declaration(self) -> dict[str, Any]:
        """Extract actual final declaration text from the NSSAP DOM after human CAPTCHA verification."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_extract_final_declaration)

    def _sync_extract_final_declaration(self) -> dict[str, Any]:
        if not self._nssap_review_confirmed or not self._nssap_captcha_verified:
            return self._error(
                "declaration_not_ready",
                "Application review and human CAPTCHA verification must be completed first.",
            )
        try:
            page = self._ensure_browser()
            cb = page.locator("#finalDeclarationCheckbox")
            if cb.count() == 0:
                return self._error("wrong_section", "Final declaration screen is not currently active.")
            decl_el = page.locator(".declaration-text")
            decl_text = decl_el.first.inner_text().strip() if decl_el.count() > 0 else ""
            if not decl_text:
                return self._error("declaration_missing", "Could not read final declaration text from the portal.")
            return {
                "success": True,
                "workflow_state": "READY_FOR_FINAL_DECLARATION",
                "declaration_text": decl_text,
                "declaration_accepted": bool(cb.is_checked()),
                "portal_message": "Please read the Applicant Declaration and explicitly accept it to continue.",
            }
        except Exception:
            return self._error("declaration_error", "Could not inspect final declaration on the portal.")

    async def accept_final_declaration(self, *, accepted: bool) -> dict[str, Any]:
        """Check #finalDeclarationCheckbox only after explicit user acceptance (never submits)."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_accept_final_declaration, accepted)

    def _sync_accept_final_declaration(self, accepted: bool) -> dict[str, Any]:
        if not accepted:
            self._nssap_declaration_accepted = False
            return {
                "success": True,
                "workflow_state": "READY_FOR_FINAL_DECLARATION",
                "declaration_accepted": False,
                "portal_message": "Final declaration was not accepted. Submission has not been started.",
            }
        if not self._nssap_review_confirmed or not self._nssap_captcha_verified:
            return self._error(
                "declaration_not_ready",
                "Review confirmation and human CAPTCHA verification are required before accepting the declaration.",
            )
        try:
            page = self._ensure_browser()
            cb = page.locator("#finalDeclarationCheckbox")
            if cb.count() == 0:
                return self._error("wrong_section", "Final declaration checkbox is not visible.")
            if not cb.is_checked():
                cb.check()
            if not cb.is_checked():
                return self._error("declaration_error", "Could not verify final declaration acceptance.")
            self._nssap_declaration_accepted = True
            return {
                "success": True,
                "workflow_state": "WAIT_FOR_FINAL_SUBMISSION_CONSENT",
                "declaration_accepted": True,
                "portal_message": "Your application is ready. Are you sure you want to submit it?",
            }
        except Exception:
            return self._error("declaration_error", "Could not accept final declaration on the portal.")

    async def execute_nssap_demo_submission(
        self,
        *,
        user_id: str,
        authorization: _SubmissionAuthorization | None,
        draft_revision: int,
    ) -> dict[str, Any]:
        """Execute guarded NSSAP demonstration submission with single-use authorization and real PDF capture."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        if not isinstance(authorization, _SubmissionAuthorization):
            return self._error("submission_not_authorized", "Valid final submission authorization is required.")
        return await self._run_on_executor(
            self._sync_execute_nssap_demo_submission,
            user_id,
            authorization,
            draft_revision,
        )

    def _sync_execute_nssap_demo_submission(
        self,
        user_id: str,
        authorization: _SubmissionAuthorization,
        draft_revision: int,
    ) -> dict[str, Any]:
        if self._nssap_submission_result is not None:
            if self._nssap_submission_result.get("success"):
                return self._error("duplicate_submission", "This application has already been submitted.")
            if self._nssap_submission_result.get("workflow_state") == "SUBMISSION_OUTCOME_UNKNOWN":
                return self._error(
                    "submission_outcome_unknown_latched",
                    "A previous submission attempt had an unknown outcome. Please verify the portal status and reset before retrying.",
                )
        if self._nssap_submission_in_flight:
            return self._error("submission_in_progress", "Submission is already in progress.")

        if not is_nssap_demo_submission_enabled():
            return self._error(
                "demo_submission_disabled",
                "Demonstration submission is disabled (set ACTIONVANI_DEMO_SUBMISSION_ENABLED=1).",
            )
        if not self._nssap_review_confirmed or not self._nssap_captcha_verified or not self._nssap_declaration_accepted or not self._nssap_preview_fingerprint:
            return self._error(
                "prerequisites_incomplete",
                "Review confirmation, human CAPTCHA verification, and final declaration acceptance are all required.",
            )

        try:
            page = self._ensure_browser()
            security = self._build_security_policy()
            if not security.is_url_allowed(page.url or ""):
                return self._error("origin_not_allowed", "Submission is only permitted on the configured NSSAP origin.")

            # Verify live application preview blocks have not changed since review confirmation
            live_blocks = page.evaluate(
                """() => {
                    return Array.from(document.querySelectorAll('.preview-block')).map(block => {
                        const heading = block.querySelector('.preview-block-title')?.innerText?.trim() || 'Section';
                        const rows = Array.from(block.querySelectorAll('tbody tr')).map(tr => {
                            const k = tr.querySelector('th')?.innerText?.trim() || '';
                            const v = tr.querySelector('td')?.innerText?.trim() || '';
                            return { label: k, value: v };
                        });
                        return { title: heading, rows };
                    });
                }"""
            ) or []
            if live_blocks:
                live_fp = hashlib.sha256(
                    json.dumps(live_blocks, sort_keys=True).encode("utf-8")
                ).hexdigest()
                if not hmac.compare_digest(live_fp, self._nssap_preview_fingerprint or ""):
                    self._invalidate_nssap_review_and_consent()
                    return self._error(
                        "review_state_changed",
                        "Application details changed after review. Please re-open Preview and confirm again.",
                    )

            submit_btn = page.locator('button:has-text("Confirm Submission")').first
            if submit_btn.count() == 0 or submit_btn.is_disabled():
                return self._error(
                    "submit_control_unavailable",
                    "Portal Confirm Submission button is disabled or unavailable.",
                )

            if not authorization.consume(self._session_id, draft_revision):
                return self._error(
                    "submission_not_authorized",
                    "Submission authorization is invalid, expired, or already used.",
                )

            self._nssap_submission_in_flight = True
            submit_btn.click()

            try:
                page.wait_for_selector(".receipt-card", state="visible", timeout=8000)
            except Exception:
                if page.locator(".receipt-card").count() == 0:
                    err_box = page.locator(".notice-box-error")
                    if err_box.count() > 0 and err_box.first.is_visible():
                        return {
                            "success": False,
                            "workflow_state": "SUBMISSION_FAILED",
                            "portal_message": err_box.first.inner_text().strip(),
                        }
                    unknown_outcome = {
                        "success": False,
                        "workflow_state": "SUBMISSION_OUTCOME_UNKNOWN",
                        "portal_message": "I couldn't confirm whether the portal received your application. Please check the current status before allowing another submission.",
                    }
                    self._nssap_submission_result = unknown_outcome
                    return unknown_outcome

            ref_info = page.evaluate(
                """() => {
                    const card = document.querySelector('.receipt-card');
                    if (!card) return null;
                    const text = card.innerText || '';
                    const m = text.match(/AVSCH-\\d{4}-[A-Z0-9]+/i);
                    const rows = Array.from(card.querySelectorAll('tr'));
                    let refCell = '';
                    let statusCell = '';
                    for (const tr of rows) {
                        const th = tr.querySelector('th')?.innerText?.trim().toLowerCase() || '';
                        const td = tr.querySelector('td')?.innerText?.trim() || '';
                        if (th.includes('reference number')) refCell = td;
                        if (th.includes('application status')) statusCell = td;
                        if (th.includes('scholarship scheme')) schemeCell = td;
                        if (th.includes('submission date')) dateCell = td;
                    }
                    return {
                        referenceNumber: (m ? m[0] : refCell).trim(),
                        status: statusCell || 'Submitted',
                        scholarshipName: schemeCell || 'NSSAP Scholarship Application',
                        submittedAt: dateCell || '',
                    };
                }"""
            ) or {}
            ref_no = str(ref_info.get("referenceNumber") or "").strip()
            if not ref_no:
                unknown_outcome = {
                    "success": False,
                    "workflow_state": "SUBMISSION_OUTCOME_UNKNOWN",
                    "portal_message": "Portal acknowledgement page opened, but no reference number could be extracted.",
                }
                self._nssap_submission_result = unknown_outcome
                return unknown_outcome

            receipt_id = re.sub(r"[^A-Za-z0-9_-]", "_", ref_no)[:64]
            capture = self._capture_nssap_pdf_download(page, user_id=user_id, receipt_id=receipt_id, reference_number=ref_no)
            outcome = {
                "success": True,
                "workflow_state": "SUBMISSION_SUCCESS",
                "reference_number": ref_no,
                "portal_status": ref_info.get("status") or "Submitted",
                "scholarship_name": ref_info.get("scholarshipName") or "NSSAP Scholarship Application",
                "submitted_at": ref_info.get("submittedAt") or "",
                "receipt_id": capture.get("receipt_id"),
                "acknowledgement_available": bool(capture.get("available")),
                "filename": capture.get("filename"),
                "checksum_sha256": capture.get("checksum_sha256"),
                "portal_message": (
                    "Your scholarship application has been submitted successfully. "
                    "I've received your application reference number and saved your acknowledgement."
                    if capture.get("available")
                    else "Your application was submitted successfully, but I couldn't download the acknowledgement. You can retry downloading it without submitting again."
                ),
            }
            self._nssap_submission_result = outcome
            return outcome
        except Exception:
            logger.exception("Guarded NSSAP submission failed")
            if self._nssap_submission_in_flight:
                unknown_outcome = {
                    "success": False,
                    "workflow_state": "SUBMISSION_OUTCOME_UNKNOWN",
                    "portal_message": "Submission click occurred, but receipt verification failed. Please check the portal status before retrying.",
                }
                self._nssap_submission_result = unknown_outcome
                return unknown_outcome
            return self._error("submission_error", "Could not complete NSSAP submission.")
        finally:
            self._nssap_submission_in_flight = False

    def _capture_nssap_pdf_download(
        self, page: Page, *, user_id: str, receipt_id: str, reference_number: str
    ) -> dict[str, Any]:
        dl_btn = page.locator('button:has-text("Download Acknowledgement as PDF")').first
        if dl_btn.count() == 0:
            return {"available": False}
        try:
            with page.expect_download(timeout=8000) as dl_info:
                dl_btn.click()
            download = dl_info.value
            dl_path = download.path()
            if not dl_path or not Path(dl_path).is_file():
                return {"available": False}
            pdf_bytes = Path(dl_path).read_bytes()
            rec = receipt_store.save_portal_pdf_receipt(
                receipt_id=receipt_id,
                user_id=user_id,
                session_id=self._session_id,
                portal_id="nssap",
                reference_number=reference_number,
                pdf_bytes=pdf_bytes,
                filename=download.suggested_filename or f"{reference_number}.pdf",
            )
            return {
                "available": True,
                "receipt_id": rec.receipt_id,
                "filename": rec.filename,
                "checksum_sha256": rec.checksum_sha256,
            }
        except Exception:
            logger.exception("NSSAP acknowledgement PDF capture failed")
            return {"available": False}

    async def retry_nssap_acknowledgement_download(
        self, *, user_id: str
    ) -> dict[str, Any]:
        """Retry downloading the acknowledgement PDF from the receipt page without resubmitting."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_retry_nssap_acknowledgement_download, user_id)

    def _sync_retry_nssap_acknowledgement_download(self, user_id: str) -> dict[str, Any]:
        if not self._nssap_submission_result or not self._nssap_submission_result.get("reference_number"):
            return self._error("no_submission", "No submitted application is available for acknowledgement download.")
        ref_no = str(self._nssap_submission_result["reference_number"])
        receipt_id = re.sub(r"[^A-Za-z0-9_-]", "_", ref_no)[:64]
        try:
            page = self._ensure_browser()
            capture = self._capture_nssap_pdf_download(
                page,
                user_id=user_id,
                receipt_id=receipt_id,
                reference_number=ref_no,
            )
            if not capture.get("available"):
                return {
                    "success": False,
                    "workflow_state": "SUBMISSION_SUCCESS",
                    "reference_number": ref_no,
                    "acknowledgement_available": False,
                    "portal_message": "Still could not download the acknowledgement PDF. Please try again.",
                }
            return {
                "success": True,
                "workflow_state": "SUBMISSION_SUCCESS",
                "reference_number": ref_no,
                "receipt_id": capture.get("receipt_id"),
                "filename": capture.get("filename"),
                "checksum_sha256": capture.get("checksum_sha256"),
                "acknowledgement_available": True,
                "portal_message": "Acknowledgement PDF downloaded and saved securely.",
            }
        except Exception:
            return self._error("download_error", "Could not retry acknowledgement download.")

    async def extract(self) -> dict[str, Any]:
        """Extract DOM field metadata from the current page."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_extract)

    async def ai_map(
        self,
        user_information: dict[str, Any],
        reasoning_function: Any,
        *,
        response_model: Any = None,
        request_id: str | None = None,
        draft_revision: int = 0,
        task_type: str = "form_mapping",
        language: str | None = None,
    ) -> dict[str, Any]:
        """Run the AI adapter and store validated mappings as transient state."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_ai_map,
            user_information,
            reasoning_function,
            response_model,
            request_id,
            draft_revision,
            task_type,
            language,
        )

    async def fill(self, values: dict[str, Any] | None = None, *, draft_revision: int | None = None) -> dict[str, Any]:
        """Fill only values produced by the validated AI adapter boundary."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        if values is not None:
            return self._error("unvalidated_values_not_allowed", "Only validated adapter values may reach FormFiller.")
        return await self._run_on_executor(self._sync_fill, draft_revision)

    async def validate(self, values: dict[str, Any] | None = None, *, draft_revision: int | None = None) -> dict[str, Any]:
        """Run browser-native validation against the adapter's private values."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        if values is not None:
            return self._error("unvalidated_values_not_allowed", "Only validated adapter values may be validated.")
        return await self._run_on_executor(self._sync_validate, draft_revision)

    async def invalidate_ai_mapping(self) -> None:
        """Invalidate field/value references after application draft changes."""
        if self._accept_new:
            await self._run_on_executor(self._clear_ai_mapping)

    async def ready_for_submission(self) -> dict[str, Any]:
        """Revalidate AI, fill, browser, and required-field readiness immediately before confirmation."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_ready_for_submission)

    async def capture_confirmation_state(self, *, draft_revision: int) -> dict[str, Any]:
        """Record a private form-state fingerprint for the review confirmation."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_capture_confirmation_state, draft_revision)

    async def confirm_manual_consent(
        self,
        *,
        confirmed: bool,
        draft_revision: int,
    ) -> dict[str, Any]:
        """Apply explicit user consent to manual consent checkboxes and revalidate."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        if confirmed is not True:
            return self._error("consent_required", "Explicit user consent is required.")
        return await self._run_on_executor(
            self._sync_confirm_manual_consent, draft_revision
        )

    def _sync_confirm_manual_consent(self, draft_revision: int) -> dict[str, Any]:
        if not self._mapping_is_current(draft_revision):
            return self._error(
                "stale_mapping_references",
                "The form or draft changed; run mapping again.",
            )
        if not bool(self._fill_result.get("success", False)):
            return self._error(
                "fill_not_ready",
                "Supported form fields must be filled before confirming consent.",
            )

        def _check_consent(page: Page) -> dict[str, Any]:
            if not self._live_dom_matches(page):
                return self._error(
                    "stale_mapping_references",
                    "The form changed; run mapping again.",
                )
            for field in self._dom_fields:
                if str(field.get("type", "")).casefold() != "checkbox":
                    continue
                ident = " ".join(
                    str(field.get(k) or "") for k in ("id", "name", "label")
                ).casefold()
                if any(tok in ident for tok in ("agree", "consent", "terms", "confirm")):
                    selector = field.get("selector")
                    if isinstance(selector, str) and selector.strip():
                        locator = page.locator(selector)
                        if locator.count() == 1:
                            locator.check()
            self._ai_result["ready_for_review"] = True
            return {"success": True}

        step = self._execute_playwright(_check_consent)
        if not step.get("success"):
            return step
        return self._sync_validate(draft_revision)

    async def upload_document_file(
        self,
        file_path: str | list[str],
        selector: str | None = None,
    ) -> dict[str, Any]:
        """Attach approved local document file(s) to a file input on the page."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_upload_document_file, file_path, selector
        )

    def _sync_upload_document_file(
        self, file_path: str | list[str], selector: str | None = None
    ) -> dict[str, Any]:
        raw_list = [file_path] if isinstance(file_path, str) else list(file_path)
        valid_paths = [
            Path(p) for p in raw_list if isinstance(p, str) and Path(p).is_file()
        ]
        if not valid_paths:
            return self._error("document_not_found", "Supporting document file was not found.")

        def _do_upload(page: Page) -> dict[str, Any]:
            if selector and isinstance(selector, str) and selector.strip():
                locator = page.locator(selector)
            else:
                locator = page.locator('input[type="file"]')
            if locator.count() == 0:
                return {
                    "success": False,
                    "uploaded": False,
                    "reason": "no_file_input",
                }
            first_input = locator.first
            supports_multiple = bool(
                first_input.evaluate("el => Boolean(el.multiple)")
            )
            paths_to_attach = (
                [str(p) for p in valid_paths]
                if supports_multiple
                else [str(valid_paths[0])]
            )
            first_input.set_input_files(paths_to_attach)
            expected_name = valid_paths[0].name
            try:
                page.wait_for_function(
                    """([sel, expected]) => {
                        const el = document.querySelector(sel);
                        if (!el) return false;
                        const nssapRow = el.closest('.file-upload-row') || el.closest('.file-upload-card');
                        if (!nssapRow) {
                            return Boolean(el.files && el.files.length > 0);
                        }
                        if (nssapRow.querySelector('.file-progress-wrap')) return false;
                        const err = nssapRow.querySelector('.field-error-text[role="alert"], .file-upload-error, [role="alert"]');
                        if (err && err.innerText.trim()) return true;
                        const summary = nssapRow.querySelector('.file-attached-summary .file-attached-name');
                        if (summary && summary.innerText.includes(expected)) return true;
                        const text = nssapRow.innerText || '';
                        return text.includes(expected) && /remove/i.test(text);
                    }""",
                    arg=[selector or 'input[type="file"]', expected_name],
                    timeout=2500,
                )
            except Exception:
                pass
            ack = first_input.evaluate(
                """el => {
                    const files = Array.from(el.files || []).map(f => f.name);
                    const nssapRow = el.closest('.file-upload-row') || el.closest('.file-upload-card');
                    const row = nssapRow || el.closest('.form-field') || el.parentElement;
                    const errEl = row ? row.querySelector('.field-error-text[role="alert"], .file-upload-error, [role="alert"]') : null;
                    const errText = errEl ? (errEl.innerText || '').trim() : '';
                    const summaryName = nssapRow ? nssapRow.querySelector('.file-attached-summary .file-attached-name') : null;
                    const attachedName = summaryName ? (summaryName.innerText || '').trim() : '';
                    const rowText = nssapRow ? (nssapRow.innerText || '') : '';
                    const hasAttachedUi = nssapRow
                        ? (Boolean(attachedName) || (/remove/i.test(rowText) && files.some(n => rowText.includes(n))))
                        : (files.length > 0);
                    return {
                        files,
                        acknowledged: Boolean(hasAttachedUi) && !errText,
                        attachedName: attachedName || (files[0] || ''),
                        portalError: errText || null,
                    };
                }"""
            ) or {}
            attached_names = ack.get("files") or []
            portal_error = ack.get("portalError")
            acknowledged = bool(ack.get("acknowledged")) and not bool(portal_error)
            return {
                "success": acknowledged,
                "uploaded": acknowledged,
                "acknowledged": acknowledged,
                "uploaded_count": len(attached_names) if acknowledged else 0,
                "filename": ack.get("attachedName") or expected_name,
                "filenames": attached_names,
                "error": portal_error,
            }

        try:
            return self._execute_playwright(_do_upload)
        except Exception:
            return self._error("upload_error", "Could not attach document to the portal form.")

    async def submit(
        self,
        authorization: _SubmissionAuthorization | None = None,
    ) -> dict[str, Any]:
        """Submit only with a store-issued, single-use confirmation capability."""
        if not isinstance(authorization, _SubmissionAuthorization):
            return self._error(
                "submission_not_authorized",
                "A valid user confirmation is required before submission.",
            )
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_submit, authorization)

    async def shutdown(self) -> None:
        """Idempotent, race-safe shutdown: wait for in-flight ops then close the browser."""
        async with self._shutdown_lock:
            if self._shutdown_done:
                return
            self._accept_new = False
            self._shutdown_done = True

        # Wait for all in-flight futures.
        with self._inflight_lock:
            pending = set(self._inflight)

        if pending:
            logger.info(
                "Orchestrator[%s]: waiting for %d in-flight operations (grace=%ss).",
                self._session_id[:8],
                len(pending),
                _SHUTDOWN_GRACE_SECONDS,
            )
            done, still_running = await asyncio.wait(
                pending, timeout=_SHUTDOWN_GRACE_SECONDS
            )
            if still_running:
                logger.warning(
                    "Orchestrator[%s]: %d operation(s) still running after grace period. "
                    "Browser cleanup deferred; executor will exit when thread finishes.",
                    self._session_id[:8],
                    len(still_running),
                )
                self.resource_health = "degraded"
                # We do NOT close the browser while operations are running.
                # The executor thread will keep the browser alive until its task ends.
                return

        # All operations finished – close the browser on the same executor thread.
        close_future = self._executor.submit(self._sync_close_browser)
        try:
            await asyncio.wrap_future(close_future)
        except Exception as exc:
            logger.warning(
                "Orchestrator[%s]: browser close raised %s.", self._session_id[:8], type(exc).__name__
            )

        self._executor.shutdown(wait=False)
        logger.info("Orchestrator[%s]: shut down.", self._session_id[:8])

    # ------------------------------------------------------------------
    # Executor submission helper
    # ------------------------------------------------------------------

    async def _run_on_executor(self, fn: Any, *args: Any) -> dict[str, Any]:
        """Submit *fn* to the single-thread executor and track the future."""
        concurrent_future: Future[dict[str, Any]] = self._executor.submit(fn, *args)
        async_future: asyncio.Future[dict[str, Any]] = asyncio.wrap_future(concurrent_future)

        with self._inflight_lock:
            self._inflight.add(async_future)

        def _remove_on_done(f: asyncio.Future[Any]) -> None:
            with self._inflight_lock:
                self._inflight.discard(f)

        async_future.add_done_callback(_remove_on_done)

        try:
            return await async_future
        except Exception as exc:
            logger.error(
                "Orchestrator[%s]: executor task raised %s.",
                self._session_id[:8],
                type(exc).__name__,
            )
            return self._error("executor_error", "The browser operation could not be completed.")

    # ------------------------------------------------------------------
    # Synchronous methods – run exclusively on the executor thread
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_headless_mode(default_headless: bool) -> bool:
        if os.environ.get("ACTIONVANI_HEADED", "").strip().lower() in ("1", "true", "yes", "on"):
            return False
        for key in ("ACTIONVANI_HEADLESS", "ACTIONVANI_PLAYWRIGHT_HEADLESS"):
            val = os.environ.get(key, "").strip().lower()
            if val in ("0", "false", "no", "off"):
                return False
            if val in ("1", "true", "yes", "on"):
                return True
        return default_headless

    def _build_security_policy(self, url: Optional[str] = None) -> SecurityPolicy:
        demo_portal = get_demo_portal_config()
        allowed_origins: list[tuple[str, str, int]] = []
        if demo_portal.enabled and demo_portal.origin is not None:
            allowed_origins.append(demo_portal.origin)
        pub_backend = os.environ.get("ACTIONVANI_PUBLIC_BACKEND_ORIGIN", "").strip()
        if pub_backend:
            from browser.security import _parse_exact_origin
            parsed_be = _parse_exact_origin(pub_backend)
            if parsed_be is not None and parsed_be not in allowed_origins:
                allowed_origins.append(parsed_be)
        effective_origins = allowed_origins or None
        if self._demo_mode:
            legacy_test_form = Path(__file__).parent.parent / "test_form.html"
            use_legacy = False
            if isinstance(url, str) and url.strip():
                try:
                    resolved_target = SecurityPolicy.resolve_local_file_url(url)
                    if resolved_target is not None and os.path.normcase(
                        os.path.abspath(os.fspath(resolved_target))
                    ) == os.path.normcase(os.path.abspath(os.fspath(legacy_test_form))):
                        use_legacy = True
                except SecurityError:
                    pass
            return SecurityPolicy(
                allow_file_scheme=True,
                allowed_local_file=legacy_test_form if use_legacy else _DEMO_FORM_PATH,
                allowed_origins=effective_origins,
            )
        return SecurityPolicy(allowed_origins=effective_origins)

    def _ensure_browser(self) -> Page:
        """Return the current page, starting the browser lazily if needed."""
        if self._browser_manager is None or not self._browser_manager.is_running:
            slow_mo = int(os.environ.get("ACTIONVANI_SLOWMO", "0"))
            self._browser_manager = BrowserManager(headless=self._headless, slow_mo=slow_mo)
            self._browser_manager.start()
            self._page = self._browser_manager.new_page()

        assert self._page is not None
        return self._page

    def bind_user(self, user_id: str | None) -> None:
        """Bind this orchestrator's isolated BrowserContext to *user_id*."""
        clean = str(user_id or "").strip() or None
        existing = getattr(self, "_owner_user_id", None)
        if existing and clean and existing != clean:
            self.reset_isolated_context()
        self._owner_user_id = clean

    def reset_isolated_context(self) -> None:
        """Close current page/context and create a fresh isolated BrowserContext."""
        if self._browser_manager is not None and self._browser_manager.is_running:
            for ctx in list(self._browser_manager._contexts):
                try:
                    ctx.close()
                except Exception:
                    pass
            self._browser_manager._contexts.clear()
            self._browser_manager._pages.clear()
            self._page = self._browser_manager.new_page()

    async def portal_register(
        self,
        *,
        full_name: str,
        username: str,
        email: str,
        mobile: str,
        password: str,
    ) -> dict[str, Any]:
        """Register a new NSSAP portal account via real Playwright UI interactions."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor,
            self._sync_portal_register,
            full_name,
            username,
            email,
            mobile,
            password,
        )

    def _sync_portal_register(
        self,
        full_name: str,
        username: str,
        email: str,
        mobile: str,
        password: str,
    ) -> dict[str, Any]:
        try:
            demo_portal = get_demo_portal_config()
            if not demo_portal.enabled or not demo_portal.origin:
                return self._error(
                    "navigation_not_allowed",
                    "Demo portal is not enabled.",
                )
            page = self._ensure_browser()
            reg_url = f"{demo_portal.url.rstrip('/')}/register"
            page.goto(reg_url, wait_until="domcontentloaded")
            page.wait_for_timeout(400)
            page.fill("input#regFullName, input#fullName, input[name='fullName']", full_name)
            page.fill("input#regUsername, input#username, input[name='username']", username)
            page.fill("input#regEmail, input#email, input[name='email']", email)
            page.fill("input#regMobile, input#mobile, input[name='mobile']", mobile)
            page.fill("input#regPassword, input#password, input[name='password']", password)
            page.fill("input#regConfirmPassword, input#confirmPassword, input[name='confirmPassword']", password)
            terms = page.locator("input#regAcceptedTerms, input#acceptedTerms, input[name='acceptedTerms'], input[type='checkbox']").first
            if terms.count() > 0 and not terms.is_checked():
                terms.check()
            page.locator("button[type='submit']").first.click()
            page.wait_for_timeout(900)
            if "/dashboard" in (page.url or "") or "/apply" in (page.url or ""):
                try:
                    page.wait_for_selector('button:has-text("Start New Application")', timeout=3000)
                except PlaywrightTimeoutError:
                    pass
                portal_info = navigate_dashboard_to_application(page, allow_overwrite_draft=True)
                fields: list[dict[str, Any]] = []
                if portal_info.state == "application_form":
                    ext = self._sync_extract()
                    if ext.get("success"):
                        fields = ext.get("fields", [])
                section_title = portal_info.section_title or "Section A: Personal Information"
                return {
                    "success": True,
                    "portal_state": portal_info.state,
                    "requires_login": False,
                    "section_title": section_title,
                    "fields": fields,
                    "portal_message": (
                        f"Registered and signed into NSSAP as {username}. {section_title} is ready ({len(fields)} fields discovered)."
                        if portal_info.state == "application_form"
                        else f"Registered and signed into NSSAP as {username}."
                    ),
                }
            alert_text = ""
            alerts = page.locator(".field-error-text, .alert-error, [role='alert']")
            if alerts.count() > 0:
                alert_text = " ".join(
                    alerts.nth(i).inner_text().strip()
                    for i in range(min(alerts.count(), 4))
                    if alerts.nth(i).inner_text().strip()
                )
            if any(k in alert_text.lower() for k in ("already exists", "already registered", "taken")):
                return self._error(
                    "username_already_exists",
                    "That NSSAP username is already registered. Please sign in with your existing NSSAP account instead.",
                )
            return self._error(
                "portal_register_failed",
                alert_text or "Portal registration did not reach the dashboard. Check username/password requirements.",
            )
        except Exception as exc:
            return self._error("portal_register_failed", f"Portal registration error: {exc}")

    async def reset_and_start_fresh_application(self) -> dict[str, Any]:
        """Reset any existing NSSAP portal draft legitimately and open fresh Section A."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_reset_and_start_fresh_application)

    def _sync_reset_and_start_fresh_application(self) -> dict[str, Any]:
        try:
            demo_portal = get_demo_portal_config()
            if not demo_portal.enabled or not demo_portal.origin:
                return self._error("navigation_not_allowed", "Demo portal is not enabled.")
            self._pending_question = None
            self._completed_sections.clear()
            self._dom_fields = []
            self._dom_revision = 0
            self._section_state = "IDLE"
            self._invalidate_nssap_review_and_consent()

            page = self._ensure_browser()
            dash_url = f"{demo_portal.url.rstrip('/')}/dashboard"
            page.goto(dash_url, wait_until="domcontentloaded")
            page.wait_for_timeout(500)
            portal_info = detect_nssap_portal_state(page)
            if portal_info.requires_login or portal_info.state == "login":
                return {
                    "success": False,
                    "portal_state": "login",
                    "requires_login": True,
                    "portal_message": "Please sign in or register on NSSAP to start a fresh application.",
                    "fields": [],
                }
            # Click 'Start New Application' which legitimately deletes unsubmitted server draft & opens Section A
            start_btn = page.locator('button:has-text("Start New Application")').first
            if start_btn.count() > 0:
                start_btn.click()
                try:
                    page.wait_for_selector("#active-form-section-title", timeout=5000)
                except PlaywrightTimeoutError:
                    pass
            else:
                portal_info = navigate_dashboard_to_application(page, allow_overwrite_draft=True)
            portal_info = detect_nssap_portal_state(page)
            fields: list[dict[str, Any]] = []
            if portal_info.state == "application_form":
                ext = self._sync_extract()
                if ext.get("success"):
                    fields = ext.get("fields", [])
            return {
                "success": portal_info.state == "application_form",
                "portal_state": portal_info.state,
                "requires_login": portal_info.requires_login,
                "section_title": portal_info.section_title or "Section A: Personal Information",
                "fields": fields,
                "portal_message": (
                    f"Started a fresh scholarship application ({len(fields)} fields ready)."
                    if portal_info.state == "application_form"
                    else portal_info.message
                ),
            }
        except Exception as exc:
            logger.exception("Failed to start fresh NSSAP application")
            return self._error("restart_error", f"Could not start fresh application: {exc}")

    async def resume_existing_portal_application(self) -> dict[str, Any]:
        """Restore an authenticated applicant's saved NSSAP draft section."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_resume_existing_portal_application)

    def _sync_resume_existing_portal_application(self) -> dict[str, Any]:
        try:
            demo_portal = get_demo_portal_config()
            if not demo_portal.enabled or not demo_portal.origin:
                return self._error("navigation_not_allowed", "Demo portal is not enabled.")
            page = self._ensure_browser()
            cur_info = detect_nssap_portal_state(page)
            if cur_info.requires_login or cur_info.state == "login":
                return {
                    "success": False,
                    "portal_state": "login",
                    "requires_login": True,
                    "portal_message": "Please sign in to NSSAP to resume your application.",
                    "fields": [],
                }
            if cur_info.state != "application_form":
                dash_url = f"{demo_portal.url.rstrip('/')}/dashboard"
                page.goto(dash_url, wait_until="domcontentloaded")
                page.wait_for_timeout(500)
                cont_link = page.locator('a:has-text("Continue Saved Application")').first
                if cont_link.count() > 0:
                    cont_link.click()
                else:
                    start_btn = page.locator('button:has-text("Start New Application")').first
                    if start_btn.count() > 0:
                        start_btn.click()
                try:
                    page.wait_for_selector("#active-form-section-title", timeout=5000)
                except PlaywrightTimeoutError:
                    pass
                cur_info = detect_nssap_portal_state(page)
            fields: list[dict[str, Any]] = []
            if cur_info.state == "application_form":
                ext = self._sync_extract()
                if ext.get("success"):
                    fields = ext.get("fields", [])
            return {
                "success": cur_info.state == "application_form",
                "portal_state": cur_info.state,
                "requires_login": cur_info.requires_login,
                "section_title": cur_info.section_title,
                "fields": fields,
                "portal_message": cur_info.message,
            }
        except Exception as exc:
            logger.exception("Failed to resume existing NSSAP application")
            return self._error("resume_error", f"Could not resume saved application: {exc}")

    def _recover_browser(self) -> Page:
        """Restart Chromium after a genuine crash (runs on executor thread)."""
        logger.warning(
            "Orchestrator[%s]: recovering from browser crash.", self._session_id[:8]
        )
        if self._browser_manager is not None:
            self._browser_manager.close()

        self._browser_manager = BrowserManager(headless=self._headless)
        self._browser_manager.start()
        self._page = self._browser_manager.new_page()

        # Clear only transient portal state – application_draft stays in the store.
        self._clear_portal_state()
        self.resource_health = "ok"
        logger.info(
            "Orchestrator[%s]: browser recovered, transient state cleared.",
            self._session_id[:8],
        )
        return self._page

    def _clear_portal_state(self) -> None:
        """Clear only transient portal data; application_draft is untouched."""
        self._dom_revision += 1
        self._dom_fields = []
        self._clear_ai_mapping()
        self._validation_result = {}
        self._fill_result = {}
        self._portal_state_ready = False
        self._demo_submission_allowed = False
        self._pending_question = None
        self._section_state = "IDLE"
        self._nssap_review_confirmed = False
        self._nssap_preview_fingerprint = None
        self._nssap_captcha_verified = False
        self._nssap_declaration_accepted = False
        self._nssap_submission_in_flight = False
        self._nssap_submission_result = None

    @staticmethod
    def _is_approved_demo_url(url: str) -> bool:
        """Return True for the repository's local demo scholarship or test form URL."""
        if not isinstance(url, str):
            return False
        for candidate in (
            _DEMO_FORM_PATH,
            Path(__file__).parent.parent / "test_form.html",
        ):
            policy = SecurityPolicy(
                allow_file_scheme=True,
                allowed_local_file=candidate,
            )
            try:
                resolved = SecurityPolicy.resolve_local_file_url(url)
                if resolved is not None and policy.is_allowed_local_file_url(url):
                    return True
            except SecurityError:
                continue
        return False

    def _execute_playwright(self, fn: Any, *args: Any) -> Any:
        """Call *fn* inside the executor, detect crashes and recover once."""
        try:
            page = self._ensure_browser()
            return fn(page, *args)
        except Exception as exc:
            if _is_browser_crash(exc, self._browser_manager or BrowserManager()):
                self.resource_health = "degraded"
                try:
                    page = self._recover_browser()
                    return fn(page, *args)
                except Exception as retry_exc:
                    self.resource_health = "failed"
                    raise retry_exc
            raise

    def _sync_navigate(
        self, url: str, advance_to_login: bool = False
    ) -> dict[str, Any]:
        try:
            if not isinstance(url, str) or not url.strip():
                return self._error("navigation_not_allowed", "The requested page could not be opened.")

            security = self._build_security_policy(url)

            try:
                security.validate_url(url)
            except SecurityError:
                return self._error(
                    "navigation_not_allowed",
                    "Navigation to the requested URL is not permitted by security policy.",
                )

            page = self._ensure_browser()
            nav = NavigationManager(
                security_policy=security,
                context_owner=self._browser_manager.context_owner,
            )

            try:
                result: NavigationResult = nav.navigate(page, url)
            except Exception as exc:
                if _is_browser_crash(exc, self._browser_manager or BrowserManager()):
                    self.resource_health = "degraded"
                    page = self._recover_browser()
                    nav = NavigationManager(
                        security_policy=security,
                        context_owner=self._browser_manager.context_owner,
                    )
                    result = nav.navigate(page, url)
                else:
                    raise

            portal_state: Optional[str] = None
            requires_login = False
            portal_message: Optional[str] = None
            is_demo_portal = False

            if result.success:
                # Clear transient portal state after successful navigation.
                self._clear_portal_state()
                self._portal_state_ready = True
                self._demo_submission_allowed = (
                    self._demo_mode
                    and self._is_approved_demo_url(result.final_url or "")
                )
                demo_portal = get_demo_portal_config()
                if demo_portal.enabled and security.is_origin_allowed(
                    result.final_url or url
                ):
                    is_demo_portal = True
                    portal_info = detect_nssap_portal_state(page)
                    if advance_to_login and portal_info.state == "homepage":
                        portal_info = navigate_homepage_to_login_or_apply(page)
                    elif advance_to_login and portal_info.state == "dashboard":
                        portal_info = navigate_dashboard_to_application(page)
                    portal_state = portal_info.state
                    requires_login = portal_info.requires_login
                    portal_message = portal_info.message
                    section_title = portal_info.section_title
                    extracted_fields: list[dict[str, Any]] = []
                    if portal_state == "application_form":
                        ext = self._sync_extract()
                        if ext.get("success"):
                            extracted_fields = ext.get("fields", [])
                    if portal_state == "loading_failure":
                        return {
                            "success": False,
                            "url": result.sanitized_requested_url,
                            "final_url": result.sanitized_final_url,
                            "status_code": result.status_code,
                            "title": result.title,
                            "portal_state": portal_state,
                            "requires_login": False,
                            "portal_message": portal_message,
                            "is_demo_portal": True,
                            "error": portal_message,
                        }

            payload = {
                "success": result.success,
                "url": result.sanitized_requested_url,
                "final_url": result.sanitized_final_url,
                "status_code": result.status_code,
                "title": result.title,
                "error": None if result.success else "The requested page could not be opened.",
            }
            if is_demo_portal:
                payload.update(
                    {
                        "is_demo_portal": True,
                        "portal_state": portal_state,
                        "requires_login": requires_login,
                        "portal_message": portal_message,
                        "section_title": section_title,
                        "fields": extracted_fields,
                    }
                )
            return payload
        except PlaywrightError as exc:
            return self._error("navigation_error", "The requested page could not be opened.")
        except Exception as exc:
            return self._error("navigation_error", "The requested page could not be opened.")

    def _sync_portal_login(self, username: str, password: str) -> dict[str, Any]:
        try:
            demo_portal = get_demo_portal_config()
            if not demo_portal.enabled:
                return self._error(
                    "navigation_not_allowed",
                    "Demo portal is not enabled.",
                )

            page = self._ensure_browser()
            security = self._build_security_policy()
            if not security.is_origin_allowed(page.url or ""):
                return self._error(
                    "navigation_not_allowed",
                    "Portal login is only permitted on the configured demo portal.",
                )

            portal_info = perform_nssap_login(
                page, username=username, password=password
            )
            if portal_info.requires_login or portal_info.state == "login":
                return {
                    "success": False,
                    "portal_state": portal_info.state,
                    "requires_login": True,
                    "portal_message": portal_info.message,
                    "fields": [],
                }

            if portal_info.state == "dashboard":
                portal_info = navigate_dashboard_to_application(page)

            fields: list[dict[str, Any]] = []
            if portal_info.state == "application_form":
                ext = self._sync_extract()
                if ext.get("success"):
                    fields = ext.get("fields", [])

            section_title = portal_info.section_title or "Section A: Personal Information"
            msg = (
                f"Signed in to the scholarship portal. {section_title} is ready ({len(fields)} fields discovered)."
                if portal_info.state == "application_form"
                else portal_info.message
            )
            return {
                "success": True,
                "portal_state": portal_info.state,
                "requires_login": portal_info.requires_login,
                "portal_message": msg,
                "section_title": section_title,
                "fields": fields,
            }
        except PlaywrightError:
            return self._error("navigation_error", "Portal sign-in failed.")
        except Exception:
            return self._error("navigation_error", "Portal sign-in failed.")

    def _sync_extract(self) -> dict[str, Any]:
        try:
            def _do_extract(page: Page) -> dict[str, Any]:
                extractor = DOMExtractor(page)
                fields = extractor.extract_fields()
                self._dom_revision += 1
                self._clear_ai_mapping()
                self._dom_fields = fields
                return {"success": True, "field_count": len(fields), "fields": fields}

            return self._execute_playwright(_do_extract)
        except Exception as exc:
            return self._error("extraction_error", "The page fields could not be inspected.")

    @staticmethod
    def _dom_signature(fields: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        return [
            (
                f.get("id"),
                f.get("name"),
                f.get("type"),
                bool(f.get("disabled")),
                bool(f.get("read_only")),
                f.get("visible"),
            )
            for f in fields
        ]

    @staticmethod
    def _is_manual_or_restricted_section(section_title: str | None) -> bool:
        if not section_title:
            return False
        low = section_title.casefold()
        return any(
            kw in low
            for kw in (
                "bank",
                "document upload",
                "preview",
                "captcha",
                "declaration",
                "acknowledgement",
            )
        )

    @staticmethod
    def _normalize_token(raw: Any) -> str:
        import re as _re
        text = str(raw or "").strip()
        text = _re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
        return _re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")

    def _match_values_to_fields(
        self, fields: list[dict[str, Any]], values: dict[str, Any]
    ) -> dict[str, Any]:
        """Resolve structured input values to currently valid, non-sensitive DOM fields."""
        norm_values: dict[str, Any] = {}
        for k, v in values.items():
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            norm_k = self._normalize_token(k)
            norm_values[norm_k] = v

        # Minimal safe aliases for verified ActionVani profile & NL keys
        alias_map = {
            "student_name": ("full_name", "name", "applicant_name", "student_full_name"),
            "date_of_birth": ("dob", "date_of_birth"),
            "contact_email": ("email", "email_address"),
            "contact_mobile": ("mobile", "phone", "mobile_number"),
            "comm_pin_code": ("pincode", "pin_code"),
            "annual_family_income": ("annual_income", "annual_family_income"),
            "total_annual_family_income": ("annual_income", "annual_family_income"),
            "father_occupation": ("father_occupation",),
            "mother_occupation": ("mother_occupation",),
            "family_members_count": ("family_members_count",),
            "earning_members_count": ("earning_members_count",),
            "tenth_year_of_passing": ("tenth_year_of_passing",),
            "twelfth_year_of_passing": ("twelfth_year_of_passing",),
            "current_semester": ("current_semester",),
        }

        # Context-aware academic aliases (never cross-contaminate 10th vs 12th)
        section_ctx = str(
            (fields[0].get("section_context") if fields else "") or ""
        ).casefold()
        if "10th" in section_ctx:
            alias_map["tenth_marks_obtained"] = ("marks_obtained", "tenth_marks_obtained")
            alias_map["tenth_max_marks"] = ("maximum_marks", "tenth_max_marks")
            alias_map["tenth_grade_or_cgpa"] = ("cgpa", "tenth_grade_or_cgpa")
        elif "12th" in section_ctx:
            alias_map["twelfth_marks_obtained"] = ("marks_obtained", "twelfth_marks_obtained")
            alias_map["twelfth_max_marks"] = ("maximum_marks", "twelfth_max_marks")
            alias_map["twelfth_grade_or_cgpa"] = ("cgpa", "twelfth_grade_or_cgpa")

        patch: dict[str, Any] = {}
        for f in fields:
            if (
                f.get("disabled")
                or f.get("read_only")
                or f.get("visible") is False
                or f.get("type") in ("file", "password", "hidden", "radio")
            ):
                continue
            fid = str(f.get("id") or "").strip()
            fname = str(f.get("name") or "").strip()
            flabel = str(f.get("label") or "").strip()
            if any(is_sensitive_field_identifier(x) for x in (fid, fname, flabel) if x):
                continue
            if any(
                kw in f"{fid} {fname} {flabel}".casefold()
                for kw in ("consent", "declaration", "agree", "captcha", "reviewconfirmed")
            ):
                continue

            target_key = fid or fname
            if not target_key:
                continue

            candidates = [
                self._normalize_token(fid),
                self._normalize_token(fname),
                self._normalize_token(flabel.rstrip("*").strip()),
            ]
            for alias_target, alias_sources in alias_map.items():
                if self._normalize_token(fid) == alias_target or self._normalize_token(fname) == alias_target:
                    candidates.extend(alias_sources)

            for cand in candidates:
                if cand and cand in norm_values:
                    val = norm_values[cand]
                    if str(f.get("type") or "").lower() == "checkbox" and not isinstance(val, bool):
                        s_val = str(val).strip().lower()
                        if s_val in {"true", "yes", "1", "checked", "on", "हाँ", "हां", "ಹೌದು"}:
                            val = True
                        elif s_val in {"false", "no", "0", "unchecked", "off", "नहीं", "ಇಲ್ಲ", "ಬೇಡ"}:
                            val = False
                    patch[target_key] = val
                    break
        return patch

    def _sync_resume_pending_question(
        self,
        question_id: str,
        value: Any,
        all_values: dict[str, Any],
        advance: bool,
    ) -> dict[str, Any]:
        pending = self._pending_question
        if pending is None or pending.get("question_id") != question_id:
            return self._error(
                "stale_pending_question",
                "No matching pending question is active.",
            )
        field_key = str(pending.get("field_key") or "")
        field_label = str(pending.get("label") or field_key)
        raw_options = pending.get("raw_options") or []
        quick_replies = pending.get("quick_replies") or pending.get("options") or []

        resolved_value = value
        display_value = value
        if raw_options and isinstance(value, str):
            res = resolve_dropdown_option(value, raw_options)
            if res.matched_value is None:
                clarify_msg = format_friendly_validation_error(
                    "unsupported option",
                    field_key=field_key,
                    options=quick_replies,
                )
                self._section_state = "CLARIFICATION_REQUIRED"
                return {
                    "success": False,
                    "workflow_state": "CLARIFICATION_REQUIRED",
                    "section_title": pending.get("section_title"),
                    "portal_message": clarify_msg,
                    "pending_question": pending,
                    "fields": self._dom_fields,
                    "filled_fields": [],
                    "missing_fields": [field_key] if field_key else [],
                    "validation_errors": [],
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }
            resolved_value = res.matched_value
            display_value = res.matched_label or res.matched_value

        merged = dict(all_values)
        if field_key:
            merged[field_key] = resolved_value
        self._pending_question = None
        ack = format_field_acknowledgement(
            label=field_label,
            value=display_value,
            field_key=field_key,
        )
        res = self._sync_execute_section_step(
            merged,
            advance,
            prefix_ack=ack,
            active_field_fallback=pending,
        )
        return res

    def _sync_execute_section_step(
        self,
        values: dict[str, Any],
        advance: bool = True,
        *,
        prefix_ack: str | None = None,
        active_field_fallback: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._invalidate_nssap_review_and_consent()
        try:
            page = self._ensure_browser()
            security = self._build_security_policy()
            if not security.is_url_allowed(page.url or ""):
                return self._error(
                    "navigation_not_allowed",
                    "Section execution is only permitted on an approved origin.",
                )

            self._section_state = "DISCOVER_SECTION"
            section_info = get_active_section_info(page)
            section_title = str(section_info.get("section_title") or "Active Form")
            section_index = section_info.get("step_index")

            if "section h" in section_title.lower() or "bank account" in section_title.lower():
                self._section_state = "WAIT_FOR_BANK_DETAILS"
                return {
                    "success": True,
                    "workflow_state": "WAIT_FOR_BANK_DETAILS",
                    "section_title": section_title,
                    "section_index": section_index,
                    "portal_message": (
                        "I've completed your personal and academic information. "
                        "I now need the bank account details required for receiving your scholarship."
                    ),
                    "fields": [],
                    "filled_fields": [],
                    "missing_fields": [],
                    "validation_errors": [],
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }

            if self._is_manual_or_restricted_section(section_title):
                is_bank_sec = "bank" in str(section_title or "").casefold()
                target_state = "WAIT_FOR_BANK_DETAILS" if is_bank_sec else "WAIT_FOR_MANUAL_INTERVENTION"
                self._section_state = target_state
                ext = self._sync_extract()
                fields = ext.get("fields", []) if ext.get("success") else []
                return {
                    "success": True,
                    "workflow_state": target_state,
                    "section_title": section_title,
                    "section_index": section_index,
                    "portal_message": (
                        f"Now at {section_title}. Please confirm your bank passbook details and enter your fictional account number using the Bank Details button below."
                        if is_bank_sec
                        else f"Paused at {section_title}. This section requires manual or later-phase handling."
                    ),
                    "fields": fields,
                    "filled_fields": [],
                    "missing_fields": [],
                    "validation_errors": [],
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }

            self._section_state = "EXTRACT_FIELDS"
            ext = self._sync_extract()
            if not ext.get("success"):
                return ext
            fields = ext.get("fields", [])

            field_audit: list[dict[str, Any]] = []
            try:
                from app.field_validator import revalidate_application_draft
                from app.semantic_engine import resolve_section_fields

                clean_values, _ = revalidate_application_draft(values)
                sem_plan = resolve_section_fields(
                    user_id=getattr(self, "_owner_user_id", None),
                    dom_fields=fields,
                    session_values=clean_values,
                    section_title=section_title,
                )
                merged_sem = dict(sem_plan.resolved_values)
                for vk, vv in clean_values.items():
                    if vv is not None and str(vv).strip():
                        merged_sem[vk] = vv
                values = merged_sem
                field_audit = [d.to_audit_dict() for d in sem_plan.decisions]
                self._last_field_audit = field_audit
            except Exception:
                self._last_field_audit = []
                logger.debug("Semantic engine section resolution fallback", exc_info=True)

            portal_account_notice: str | None = None
            target_student_name = str(values.get("studentName") or values.get("full_name") or "").strip()
            if target_student_name:
                try:
                    existing_portal_name = page.evaluate(
                        """() => {
                            const el = document.querySelector('input#studentName, input[name="studentName"]');
                            return el ? String(el.value || '').trim() : '';
                        }"""
                    )
                    if (
                        isinstance(existing_portal_name, str)
                        and existing_portal_name.strip()
                        and existing_portal_name.strip().casefold() != target_student_name.casefold()
                    ):
                        name_field = next(
                            (
                                f for f in fields
                                if str(f.get("id") or f.get("name") or "").strip() == "studentName"
                            ),
                            None,
                        )
                        if name_field and (name_field.get("disabled") or name_field.get("read_only")):
                            portal_account_notice = (
                                f"Portal account mismatch: signed into '{existing_portal_name}' "
                                f"while your verified documents are for '{target_student_name}'."
                            )
                        else:
                            portal_account_notice = (
                                f"The portal was pre-filled with '{existing_portal_name}'. "
                                f"Updated applicant name to '{target_student_name}' from your verified documents."
                            )
                except Exception:
                    pass

            filled_names: list[str] = []
            fill_failures: list[dict[str, Any]] = []
            all_requested: dict[str, Any] = {}

            # Bounded conditional re-extraction & fill loop (max 3 passes)
            for _ in range(3):
                self._section_state = "FILL_SUPPORTED_FIELDS"
                patch = self._match_values_to_fields(fields, values)
                new_patch = {k: v for k, v in patch.items() if k not in all_requested}
                if new_patch.get("sameAsCommunication") is True:
                    # Fill communication fields and check sameAsCommunication first;
                    # avoid filling perm* fields that become disabled by the portal.
                    new_patch = {
                        k: v for k, v in new_patch.items() if not k.startswith("perm")
                    }
                if not new_patch:
                    break

                fill_res = FormFiller(page).fill_fields(fields, new_patch)
                all_requested.update(new_patch)
                for item in fill_res.get("results", []):
                    fname = str(item.get("field") or "")
                    if item.get("status") == "filled" and item.get("verified"):
                        if fname not in filled_names:
                            filled_names.append(fname)
                    elif item.get("status") == "invalid_value":
                        fill_failures.append(
                            {
                                "field": fname,
                                "message": str(item.get("message") or "Invalid value."),
                            }
                        )

                self._section_state = "REEXTRACT_IF_DOM_CHANGED"
                refreshed = DOMExtractor(page).extract_fields()
                if self._dom_signature(refreshed) != self._dom_signature(fields):
                    self._dom_revision += 1
                    self._clear_ai_mapping()
                    self._dom_fields = refreshed
                    fields = refreshed
                else:
                    self._dom_fields = refreshed
                    fields = refreshed
                    break

            if fill_failures:
                first_fail = fill_failures[0]
                failed_key = str(first_fail.get("field") or "")
                failed_field = next(
                    (
                        f for f in fields
                        if str(f.get("id") or f.get("name") or "").strip() == failed_key
                        or str(f.get("label") or "").strip() == failed_key
                    ),
                    None,
                )
                selectable_opts = (
                    filter_selectable_options(failed_field.get("options", []))
                    if failed_field
                    else []
                )
                if failed_field and selectable_opts:
                    fkey = str(failed_field.get("id") or failed_field.get("name") or failed_key)
                    flabel = str(failed_field.get("label") or fkey).rstrip("*").strip()
                    option_labels = [o["label"] for o in selectable_opts]
                    attempted_val = str(all_requested.get(fkey) or "").strip()
                    qid = f"q_{self._dom_revision}_{fkey}"
                    self._pending_question = {
                        "question_id": qid,
                        "section_title": section_title,
                        "field_key": fkey,
                        "label": flabel,
                        "type": str(failed_field.get("type") or "select"),
                        "options": option_labels,
                        "raw_options": selectable_opts,
                        "quick_replies": option_labels[:8] if len(option_labels) >= 2 else [],
                        "constraints": failed_field.get("constraints") or {},
                    }
                    self._section_state = "WAIT_FOR_MISSING_INFORMATION"
                    msg = (
                        f"Your document lists '{attempted_val}' for {flabel}, which is not an option on this portal. "
                        f"Please choose one: {', '.join(option_labels)}."
                        if attempted_val
                        else f"Please choose a valid option for {flabel}: {', '.join(option_labels)}."
                    )
                    return {
                        "success": True,
                        "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                        "section_title": section_title,
                        "section_index": section_index,
                        "portal_message": msg,
                        "portal_account_notice": portal_account_notice,
                        "pending_question": self._pending_question,
                        "fields": fields,
                        "filled_fields": filled_names,
                        "missing_fields": [fkey],
                        "validation_errors": [],
                        "advanced": False,
                        "completed_sections": list(self._completed_sections),
                    }

                self._section_state = "VALIDATION_ERROR"
                friendly = format_friendly_validation_error(
                    first_fail["message"],
                    field_key=failed_key,
                )
                if active_field_fallback is not None:
                    self._pending_question = active_field_fallback
                return {
                    "success": False,
                    "workflow_state": "VALIDATION_ERROR",
                    "section_title": section_title,
                    "section_index": section_index,
                    "portal_message": friendly,
                    "portal_account_notice": portal_account_notice,
                    "pending_question": self._pending_question,
                    "fields": fields,
                    "filled_fields": filled_names,
                    "missing_fields": [],
                    "validation_errors": fill_failures,
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }

            self._section_state = "VALIDATE_SECTION"
            val = FormValidator(page).validate(fields, requested_values=all_requested)
            validation_errors: list[dict[str, Any]] = []
            if not filled_names:
                for alert in val.get("portal_alerts", []):
                    validation_errors.append({"field": section_title, "message": alert})
            for inv in val.get("invalid_fields", []):
                if (
                    inv.get("valid") is False
                    and inv.get("message")
                    and not inv.get("required_missing")
                ):
                    validation_errors.append(
                        {
                            "field": str(inv.get("label") or inv.get("id") or "field"),
                            "message": str(inv["message"]),
                        }
                    )

            if validation_errors:
                self._section_state = "VALIDATION_ERROR"
                friendly = format_friendly_validation_error(
                    validation_errors[0]["message"],
                    field_key=validation_errors[0].get("field", ""),
                )
                if active_field_fallback is not None:
                    self._pending_question = active_field_fallback
                return {
                    "success": False,
                    "workflow_state": "VALIDATION_ERROR",
                    "section_title": section_title,
                    "section_index": section_index,
                    "portal_message": friendly,
                    "pending_question": self._pending_question,
                    "fields": fields,
                    "filled_fields": filled_names,
                    "missing_fields": [],
                    "validation_errors": validation_errors,
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }

            # Check missing required fields (visible, enabled, non-readonly, non-file, empty)
            missing_list: list[dict[str, Any]] = []
            for f in fields:
                if (
                    f.get("required")
                    and not f.get("disabled")
                    and not f.get("read_only")
                    and f.get("visible") is not False
                    and f.get("type") not in ("file", "password", "hidden")
                    and not f.get("has_value")
                ):
                    fkey = str(f.get("id") or f.get("name") or "")
                    if not fkey or is_sensitive_field_identifier(fkey):
                        continue
                    raw_opts = f.get("options", [])
                    selectable_opts = filter_selectable_options(raw_opts)
                    option_labels = [o["label"] for o in selectable_opts]
                    missing_list.append(
                        {
                            "field_key": fkey,
                            "label": str(f.get("label") or fkey),
                            "type": str(f.get("type") or "text"),
                            "options": option_labels,
                            "raw_options": selectable_opts,
                            "quick_replies": (
                                option_labels if 2 <= len(option_labels) <= 6 else []
                            ),
                            "constraints": f.get("constraints") or {},
                        }
                    )

            if missing_list:
                first_missing = missing_list[0]
                qid = f"q_{self._dom_revision}_{first_missing['field_key']}"
                self._pending_question = {
                    "question_id": qid,
                    "section_title": section_title,
                    **first_missing,
                }
                self._section_state = "WAIT_FOR_MISSING_INFORMATION"
                question_text = format_natural_question(
                    field_key=first_missing["field_key"],
                    label=first_missing["label"],
                    field_type=first_missing["type"],
                    options=first_missing["options"],
                )
                full_msg = f"{prefix_ack} {question_text}".strip() if prefix_ack else question_text
                return {
                    "success": True,
                    "workflow_state": "WAIT_FOR_MISSING_INFORMATION",
                    "section_title": section_title,
                    "section_index": section_index,
                    "portal_message": full_msg,
                    "pending_question": self._pending_question,
                    "fields": fields,
                    "filled_fields": filled_names,
                    "missing_fields": [m["field_key"] for m in missing_list],
                    "validation_errors": [],
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }

            self._pending_question = None
            if not advance:
                self._section_state = "SECTION_READY"
                return {
                    "success": True,
                    "workflow_state": "SECTION_READY",
                    "section_title": section_title,
                    "section_index": section_index,
                    "portal_message": f"{section_title} validated ({len(filled_names)} fields filled).",
                    "fields": fields,
                    "filled_fields": filled_names,
                    "missing_fields": [],
                    "validation_errors": [],
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }

            self._section_state = "ADVANCE_SECTION"
            trans = advance_nssap_section(page)
            if not trans.get("advanced"):
                alerts = [str(a) for a in (trans.get("alerts") or []) if str(a).strip()]
                if alerts:
                    self._section_state = "VALIDATION_ERROR"
                    return {
                        "success": False,
                        "workflow_state": "VALIDATION_ERROR",
                        "section_title": section_title,
                        "section_index": section_index,
                        "portal_message": alerts[0],
                        "fields": fields,
                        "filled_fields": filled_names,
                        "missing_fields": [],
                        "validation_errors": [
                            {"field": section_title, "message": a} for a in alerts
                        ],
                        "advanced": False,
                        "completed_sections": list(self._completed_sections),
                    }
                self._section_state = "SECTION_READY"
                return {
                    "success": True,
                    "workflow_state": "SECTION_READY",
                    "section_title": section_title,
                    "section_index": section_index,
                    "portal_message": f"Remained on {section_title}.",
                    "fields": fields,
                    "filled_fields": filled_names,
                    "missing_fields": [],
                    "validation_errors": [],
                    "advanced": False,
                    "completed_sections": list(self._completed_sections),
                }

            if section_title not in self._completed_sections:
                self._completed_sections.append(section_title)

            next_sec = trans.get("section") or {}
            next_title = str(next_sec.get("section_title") or "Next Section")
            next_index = next_sec.get("step_index")
            next_ext = self._sync_extract()
            next_fields = next_ext.get("fields", []) if next_ext.get("success") else []

            if self._is_manual_or_restricted_section(next_title):
                is_bank_next = "bank" in next_title.casefold()
                target_state = "WAIT_FOR_BANK_DETAILS" if is_bank_next else "WAIT_FOR_MANUAL_INTERVENTION"
                self._section_state = target_state
                next_state = target_state
                msg = (
                    f"Completed {section_title}. Now at {next_title}. Please confirm your passbook details and enter your fictional account number using the Bank Details button below."
                    if is_bank_next
                    else f"Completed {section_title}. Paused at {next_title} (manual/later-phase handling required)."
                )
            else:
                self._section_state = "SECTION_ADVANCED"
                next_state = "SECTION_ADVANCED"
                msg = f"Completed {section_title}. Moved to {next_title} ({len(next_fields)} fields discovered)."

            return {
                "success": True,
                "workflow_state": next_state,
                "previous_section": section_title,
                "section_title": next_title,
                "section_index": next_index,
                "portal_message": msg,
                "fields": next_fields,
                "filled_fields": filled_names,
                "missing_fields": [],
                "validation_errors": [],
                "advanced": True,
                "completed_sections": list(self._completed_sections),
            }
        except PlaywrightError:
            return self._error("navigation_error", "Section execution failed.")
        except Exception:
            return self._error("navigation_error", "Section execution failed.")

    def _sync_ai_map(
        self,
        user_information: dict[str, Any],
        reasoning_function: Any,
        response_model: Any,
        request_id: str | None,
        draft_revision: int,
        task_type: str,
        language: str | None,
    ) -> dict[str, Any]:
        """Run DOMAIAdapter on the executor thread (safe – no active asyncio loop here)."""
        try:
            from browser.ai_adapter import DOMAIAdapter

            # A failed new reasoning attempt must never leave an older mapping
            # available to a later fill request.
            self._clear_ai_mapping()

            if not self._dom_fields:
                return self._error(
                    "no_dom_fields",
                    "Extract form fields before running AI mapping.",
                )

            live_fields = self._execute_playwright(lambda page: DOMExtractor(page).extract_fields())
            if live_fields != self._dom_fields:
                self._dom_revision += 1
                self._clear_ai_mapping()
                self._dom_fields = live_fields

            adapter = DOMAIAdapter(
                reasoning_function=reasoning_function,
                response_model=response_model,
                session_id=self._session_id,
                request_id=request_id,
                draft_revision=draft_revision,
                dom_revision=self._dom_revision,
                task_type=task_type,
                language=language,
            )
            result = adapter.adapt(self._dom_fields, user_information)
            self._ai_adapter = adapter
            self._ai_result = result
            self._ai_request_id = request_id or adapter._request_id
            self._ai_draft_revision = draft_revision
            # Actual user values remain in this orchestrator's private result and
            # never leave it through the router response.
            return {
                key: result.get(key)
                for key in ("status", "request", "response", "ready_for_review", "issues")
            }
        except Exception as exc:
            return self._error("ai_map_error", "The form mapping could not be completed safely.")

    def _clear_ai_mapping(self) -> None:
        if self._ai_adapter is not None:
            self._ai_adapter.invalidate()
        self._ai_adapter = None
        self._ai_result = {}
        self._ai_request_id = None
        self._ai_draft_revision = None
        self._clear_reviewed_form_state()

    def _clear_reviewed_form_state(self) -> None:
        self._reviewed_form_fingerprint = None
        self._reviewed_draft_revision = None
        self._reviewed_dom_revision = None

    def _mapping_is_current(self, draft_revision: int | None) -> bool:
        if self._ai_adapter is None or self._ai_request_id is None or self._ai_draft_revision is None:
            return False
        expected_draft_revision = self._ai_draft_revision if draft_revision is None else draft_revision
        return self._ai_adapter.is_current(
            session_id=self._session_id,
            request_id=self._ai_request_id,
            draft_revision=expected_draft_revision,
            dom_revision=self._dom_revision,
            dom_fields=self._dom_fields,
        )

    @staticmethod
    def _structural_dom_signature(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Strip volatile value/validation state so filling values does not look like a DOM structure change."""
        return [
            {k: v for k, v in field.items() if k not in ("has_value", "validation_error")}
            for field in fields
        ]

    def _live_dom_matches(self, page: Page) -> bool:
        """Invalidate private refs if the live page no longer matches extracted DOM."""
        live_fields = DOMExtractor(page).extract_fields()
        if self._structural_dom_signature(live_fields) == self._structural_dom_signature(self._dom_fields):
            return True
        self._dom_revision += 1
        self._clear_ai_mapping()
        self._dom_fields = live_fields
        return False

    def _sync_fill(self, draft_revision: int | None) -> dict[str, Any]:
        """Fill only a current, independently validated reference resolution."""
        self._clear_reviewed_form_state()
        if not self._mapping_is_current(draft_revision):
            self._clear_ai_mapping()
            return self._error("stale_mapping_references", "The form or draft changed; run mapping again.")
        fill_values = self._ai_result.get("values", {})
        if not fill_values:
            return self._error("no_fill_values", "No field values available to fill.")

        try:
            def _do_fill(page: Page) -> dict[str, Any]:
                if not self._live_dom_matches(page):
                    return self._error("stale_mapping_references", "The form changed; run mapping again.")
                filler = FormFiller(page)
                result = filler.fill_fields(self._dom_fields, fill_values)
                self._fill_result = result
                return result

            return self._execute_playwright(_do_fill)
        except Exception as exc:
            return self._error("fill_error", "The form fields could not be filled safely.")

    def _sync_validate(self, draft_revision: int | None) -> dict[str, Any]:
        if not self._mapping_is_current(draft_revision):
            self._clear_ai_mapping()
            return self._error("stale_mapping_references", "The form or draft changed; run mapping again.")
        check_values = self._ai_result.get("values", {})
        try:
            def _do_validate(page: Page) -> dict[str, Any]:
                if not self._live_dom_matches(page):
                    return self._error("stale_mapping_references", "The form changed; run mapping again.")
                validator = FormValidator(page)
                result = validator.validate(self._dom_fields, check_values or {})
                self._validation_result = result
                return result

            return self._execute_playwright(_do_validate)
        except Exception as exc:
            return self._error("validation_error", "The form could not be validated.")

    def _sync_ready_for_submission(self) -> dict[str, Any]:
        """Return a backend-authoritative readiness decision and recheck the browser."""
        if not self._mapping_is_current(self._ai_draft_revision):
            self._clear_ai_mapping()
            return {
                "ready": False,
                "reason": "The form or draft changed; run mapping again.",
                "validation": self._validation_result,
            }
        ai_ready = bool(self._ai_result.get("ready_for_review", False))
        fill_ready = bool(self._fill_result.get("success", False))

        if not ai_ready:
            return {
                "ready": False,
                "reason": "AI mapping is not ready for review.",
                "validation": self._validation_result,
            }
        if not fill_ready:
            return {
                "ready": False,
                "reason": "The form fill did not complete successfully.",
                "validation": self._validation_result,
            }

        check_values = self._ai_result.get("values", {})
        try:
            def _do_validate(page: Page) -> dict[str, Any]:
                if not self._live_dom_matches(page):
                    return {
                        "valid": False,
                        "native_valid": False,
                        "required_valid": False,
                        "values_match_requested": False,
                    }
                validator = FormValidator(page)
                result = validator.validate(self._dom_fields, check_values or {})
                self._validation_result = result
                return result

            validation = self._execute_playwright(_do_validate)
        except Exception:
            return {
                "ready": False,
                "reason": "Browser validation could not be completed.",
                "validation": {"valid": False},
            }

        ready = (
            bool(validation.get("valid", False))
            and bool(validation.get("native_valid", False))
            and bool(validation.get("required_valid", False))
            and bool(validation.get("values_match_requested", True))
        )
        return {
            "ready": ready,
            "reason": None if ready else "Browser validation is not complete.",
            "validation": validation,
        }

    def _sync_capture_confirmation_state(self, draft_revision: int) -> dict[str, Any]:
        """Capture a private snapshot only after fresh browser validation succeeds."""
        self._clear_reviewed_form_state()
        if not self._mapping_is_current(draft_revision):
            return self._error("stale_mapping_references", "The form or draft changed; run mapping again.")
        try:
            def _capture(page: Page) -> dict[str, Any]:
                if not self._live_dom_matches(page):
                    return self._error("stale_mapping_references", "The form changed; run mapping again.")
                before = self._form_state_fingerprint(page)
                if before is None:
                    return self._error("browser_state_unavailable", "The form state could not be verified.")
                readiness = self._sync_ready_for_submission()
                if not readiness.get("ready", False):
                    return self._error("browser_not_ready", "The form is not ready for confirmation.")
                current_page = self._ensure_browser()
                after = self._form_state_fingerprint(current_page)
                if after is None or before != after:
                    return self._error("browser_state_changed", "The form changed during confirmation preparation.")
                self._reviewed_form_fingerprint = after
                self._reviewed_draft_revision = draft_revision
                self._reviewed_dom_revision = self._dom_revision
                return {"success": True, "ready": True}

            return self._execute_playwright(_capture)
        except Exception:
            self._clear_reviewed_form_state()
            return self._error("browser_state_unavailable", "The form state could not be verified.")

    def _form_state_fingerprint(self, page: Page) -> str | None:
        """HMAC the live control state without returning or logging its values."""
        states: list[dict[str, Any]] = []
        try:
            metadata = DOMExtractor(page).extract_fields()
            if self._structural_dom_signature(metadata) != self._structural_dom_signature(self._dom_fields):
                return None
            for field_record in self._dom_fields:
                selector = field_record.get("selector")
                if not isinstance(selector, str) or not selector.strip():
                    return None
                locator = page.locator(selector)
                if locator.count() != 1:
                    return None
                state = locator.evaluate(
                    """el => {
                        const tag = el.tagName.toLowerCase();
                        const type = String(el.type || '').toLowerCase();
                        const checkable = type === 'checkbox' || type === 'radio';
                        return {
                            tag,
                            type,
                            value: type === 'file' ? (el.files ? el.files.length : 0) : String(el.value ?? ''),
                            checked: checkable ? Boolean(el.checked) : null,
                            selected: tag === 'select'
                                ? Array.from(el.selectedOptions).map(option => String(option.value))
                                : [],
                            disabled: Boolean(el.disabled),
                            read_only: Boolean(el.readOnly),
                            required: Boolean(el.required),
                            min: el.getAttribute('min'),
                            max: el.getAttribute('max'),
                            step: el.getAttribute('step'),
                            min_length: el.getAttribute('minlength'),
                            max_length: el.getAttribute('maxlength'),
                            pattern: el.getAttribute('pattern')
                        };
                    }"""
                )
                states.append(state)
            payload = json.dumps(
                {"metadata": metadata, "states": states},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            return hmac.new(self._form_state_key, payload, hashlib.sha256).hexdigest()
        except Exception:
            return None

    def _sync_submit(self, authorization: _SubmissionAuthorization) -> dict[str, Any]:
        """Consume authorization, revalidate the reviewed state, then submit demo only."""
        draft_revision = self._reviewed_draft_revision
        if (
            draft_revision is None
            or self._reviewed_dom_revision != self._dom_revision
            or not authorization.consume(self._session_id, draft_revision)
        ):
            return self._error(
                "submission_not_authorized",
                "The confirmation is missing, stale, or already used.",
            )

        sub_id = self._submission_tracker.start()
        self._active_submission_id = sub_id

        try:
            def _do_submit(page: Page) -> dict[str, Any]:
                if (
                    not self._demo_mode
                    or not self._demo_submission_allowed
                    or not self._is_approved_demo_url(page.url)
                ):
                    return self._error(
                        "submission_not_supported",
                        "Automatic submission is only enabled for the approved local demo form.",
                    )
                if (
                    not self._mapping_is_current(draft_revision)
                    or self._reviewed_form_fingerprint is None
                    or not self._live_dom_matches(page)
                ):
                    return self._error("submission_state_changed", "The reviewed form state is no longer current.")

                before = self._form_state_fingerprint(page)
                if before is None or not hmac.compare_digest(before, self._reviewed_form_fingerprint):
                    return self._error("submission_state_changed", "The form changed after review.")

                validator = FormValidator(page)
                validation = validator.validate(
                    self._dom_fields,
                    self._ai_result.get("values", {}),
                )
                if not (
                    validation.get("valid")
                    and validation.get("native_valid")
                    and validation.get("required_valid")
                    and validation.get("values_match_requested")
                ):
                    return self._error("submission_state_changed", "The reviewed form no longer passes validation.")

                after = self._form_state_fingerprint(page)
                if after is None or not hmac.compare_digest(after, self._reviewed_form_fingerprint):
                    return self._error("submission_state_changed", "The form changed during final validation.")

                submit_btn = page.locator("button[type='submit'], input[type='submit']")
                if submit_btn.count() == 0:
                    return self._error("no_submit_button", "No submit button found on the local demo form.")

                # Validation, fingerprint comparison, and the click run in this
                # single serialized Playwright worker callback.
                submit_btn.first.click()
                self._clear_reviewed_form_state()
                try:
                    page.wait_for_function(
                        "() => document.querySelector('#result')?.textContent?.trim().length > 0",
                        timeout=3000,
                    )
                    result_text = page.locator("#result").inner_text()
                except Exception:
                    return self._error(
                        "submission_not_confirmed",
                        "The local demo form did not confirm completion.",
                    )

                return {
                    "success": True,
                    "outcome": "submitted",
                    "portal_message": result_text or "Submission completed.",
                    "submission_id": sub_id,
                    "reference": None,
                    "note": (
                        "DEMONSTRATION ONLY – this is a local test form submission. "
                        "No actual government portal was accessed."
                    ),
                }

            result = self._execute_playwright(_do_submit)
            self._submission_tracker.finish(sub_id, success=result.get("success", False))
            if not result.get("success"):
                self._clear_reviewed_form_state()
            return result

        except Exception:
            self._submission_tracker.finish(sub_id, success=False)
            self._clear_reviewed_form_state()
            return self._error("submit_error", "The local demo submission could not be completed.")

    def _sync_close_browser(self) -> None:
        """Close the browser; runs on the executor thread."""
        if self._browser_manager is not None:
            self._browser_manager.close()
            self._browser_manager = None
            self._page = None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _error(code: str, message: str) -> dict[str, Any]:
        return {"success": False, "error_code": code, "error": message}


# Registry mapping session_id -> WorkflowOrchestrator.
# WorkflowRouter uses this to find the correct orchestrator per session.
_ACTIVE_ORCHESTRATORS: dict[str, WorkflowOrchestrator] = {}
_ORCHESTRATORS_LOCK = threading.Lock()


def get_or_create_orchestrator(
    session_id: str, *, demo_mode: bool = True, headless: bool = True
) -> WorkflowOrchestrator:
    """Return the orchestrator for *session_id*, creating one if needed."""
    with _ORCHESTRATORS_LOCK:
        orchestrator = _ACTIVE_ORCHESTRATORS.get(session_id)
        if orchestrator is None:
            orchestrator = WorkflowOrchestrator(
                session_id, demo_mode=demo_mode, headless=headless
            )
            _ACTIVE_ORCHESTRATORS[session_id] = orchestrator
        elif orchestrator._demo_mode != demo_mode:
            raise OrchestratorConfigurationError(
                "An active session cannot change its demo-mode configuration."
            )
        return orchestrator


async def close_orchestrator(session_id: str) -> None:
    """Shut down and remove the orchestrator for *session_id*."""
    with _ORCHESTRATORS_LOCK:
        orch = _ACTIVE_ORCHESTRATORS.pop(session_id, None)
    if orch is not None:
        await orch.shutdown()


async def invalidate_orchestrator_ai_mapping(session_id: str) -> None:
    """Clear mapping refs for an existing session without creating an orchestrator."""
    with _ORCHESTRATORS_LOCK:
        orch = _ACTIVE_ORCHESTRATORS.get(session_id)
    if orch is not None:
        await orch.invalidate_ai_mapping()


async def close_inactive_orchestrators(active_session_ids: set[str]) -> None:
    """Close browser resources whose sessions are no longer active."""
    with _ORCHESTRATORS_LOCK:
        inactive_ids = [
            session_id
            for session_id in _ACTIVE_ORCHESTRATORS
            if session_id not in active_session_ids
        ]
    for session_id in inactive_ids:
        await close_orchestrator(session_id)


async def close_all_orchestrators() -> None:
    """Close every active orchestrator during application shutdown."""
    with _ORCHESTRATORS_LOCK:
        session_ids = list(_ACTIVE_ORCHESTRATORS)
    for session_id in session_ids:
        await close_orchestrator(session_id)
