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
import secrets
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError, Page

from app.session_store import _SubmissionAuthorization
from browser.browser_manager import BrowserManager, BrowserManagerError
from browser.dom_extractor import DOMExtractor
from browser.form_filler import FormFiller
from browser.navigation import NavigationManager, NavigationResult
from browser.security import SecurityError, SecurityPolicy
from browser.validator import FormValidator

logger = logging.getLogger("actionvani.orchestrator")


class OrchestratorConfigurationError(ValueError):
    """Raised when an active session is requested with conflicting settings."""


# Local demo form path.  Used only when allow_file_scheme is True (demo mode).
_DEMO_FORM_PATH = Path(__file__).parent.parent / "test_form.html"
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
        self._headless = False if os.environ.get("ACTIONVANI_HEADED") == "1" else headless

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
        self._form_state_key = secrets.token_bytes(32)
        self._portal_state_ready = False

        # Submission safety
        self._submission_tracker = SubmissionTracker()
        self._active_submission_id: str | None = None
        self._demo_submission_allowed = False

        # Resource health (independent of session workflow status)
        self.resource_health: str = "ok"  # ok | degraded | failed

    # ------------------------------------------------------------------
    # Public async API
    # ------------------------------------------------------------------

    async def navigate(self, url: str) -> dict[str, Any]:
        """Navigate the browser to *url* and reset transient portal state."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_navigate, url)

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
                "Orchestrator[%s]: browser close raised %s.", self._session_id[:8], exc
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

    def _ensure_browser(self) -> Page:
        """Return the current page, starting the browser lazily if needed."""
        if self._browser_manager is None or not self._browser_manager.is_running:
            slow_mo = int(os.environ.get("ACTIONVANI_SLOWMO", "0"))
            self._browser_manager = BrowserManager(headless=self._headless, slow_mo=slow_mo)
            if self._demo_mode:
                security = SecurityPolicy(
                    allow_file_scheme=True,
                    allowed_local_file=_DEMO_FORM_PATH,
                )
            else:
                security = SecurityPolicy()
            self._browser_manager.start()
            self._page = self._browser_manager.new_page()

        assert self._page is not None
        return self._page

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

    @staticmethod
    def _is_approved_demo_url(url: str) -> bool:
        """Return True only for the repository's local demo form URL."""
        if not isinstance(url, str):
            return False
        policy = SecurityPolicy(
            allow_file_scheme=True,
            allowed_local_file=_DEMO_FORM_PATH,
        )
        try:
            resolved = SecurityPolicy.resolve_local_file_url(url)
            return resolved is not None and policy.is_allowed_local_file_url(url)
        except SecurityError:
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

    def _sync_navigate(self, url: str) -> dict[str, Any]:
        try:
            if not isinstance(url, str) or not url.strip():
                return self._error("navigation_not_allowed", "The requested page could not be opened.")

            if self._demo_mode:
                security = SecurityPolicy(
                    allow_file_scheme=True,
                    allowed_local_file=_DEMO_FORM_PATH,
                )
            else:
                security = SecurityPolicy()

            try:
                security.validate_url(url)
            except SecurityError:
                return self._error(
                    "navigation_not_allowed",
                    "Local file navigation is restricted to the approved demo fixture.",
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

            if result.success:
                # Clear transient portal state after successful navigation.
                self._clear_portal_state()
                self._portal_state_ready = True
                self._demo_submission_allowed = (
                    self._demo_mode
                    and self._is_approved_demo_url(result.final_url or "")
                )

            return {
                "success": result.success,
                "url": result.sanitized_requested_url,
                "final_url": result.sanitized_final_url,
                "status_code": result.status_code,
                "title": result.title,
                "error": None if result.success else "The requested page could not be opened.",
            }
        except PlaywrightError as exc:
            return self._error("navigation_error", "The requested page could not be opened.")
        except Exception as exc:
            return self._error("navigation_error", "The requested page could not be opened.")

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

    def _live_dom_matches(self, page: Page) -> bool:
        """Invalidate private refs if the live page no longer matches extracted DOM."""
        live_fields = DOMExtractor(page).extract_fields()
        if live_fields == self._dom_fields:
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
            if metadata != self._dom_fields:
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
