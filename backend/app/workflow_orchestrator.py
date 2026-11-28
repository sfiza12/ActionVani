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
import logging
import os
import secrets
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError, Page

from browser.browser_manager import BrowserManager, BrowserManagerError
from browser.dom_extractor import DOMExtractor
from browser.form_filler import FormFiller
from browser.navigation import NavigationManager, NavigationResult
from browser.security import SecurityPolicy
from browser.validator import FormValidator

logger = logging.getLogger("actionvani.orchestrator")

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
        result = await orch.submit(confirmation_id, session_store, revision)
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
        self._ai_result: dict[str, Any] = {}
        self._validation_result: dict[str, Any] = {}
        self._fill_result: dict[str, Any] = {}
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
    ) -> dict[str, Any]:
        """Run the AI adapter and store validated mappings as transient state."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(
            self._sync_ai_map, user_information, reasoning_function, response_model
        )

    async def fill(self, values: dict[str, Any] | None = None) -> dict[str, Any]:
        """Fill the form with AI-suggested values (or supplied override)."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_fill, values)

    async def validate(self, values: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run browser-native validation on the current page."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_validate, values)

    async def ready_for_submission(self) -> dict[str, Any]:
        """Revalidate AI, fill, browser, and required-field readiness immediately before confirmation."""
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_ready_for_submission)

    async def submit(self) -> dict[str, Any]:
        """Submit the form.  Must only be called after a confirmed token was consumed.

        Never call this directly from the WebSocket handler without first calling
        session_store.consume_pending_confirmation().
        """
        if not self._accept_new:
            return self._error("orchestrator_shutdown", "Orchestrator is shutting down.")
        return await self._run_on_executor(self._sync_submit)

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
                security = SecurityPolicy(allow_file_scheme=True)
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
        self._dom_fields = []
        self._ai_result = {}
        self._validation_result = {}
        self._fill_result = {}
        self._portal_state_ready = False
        self._demo_submission_allowed = False

    @staticmethod
    def _is_approved_demo_url(url: str) -> bool:
        """Return True only for the repository's local demo form URL."""
        return str(url).strip().rstrip("/").casefold() == _DEMO_FORM_URI.rstrip("/").casefold()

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
            if self._demo_mode and url.startswith("file://"):
                # Allow local demo file navigation.
                security = SecurityPolicy(allow_file_scheme=True)
            else:
                security = SecurityPolicy()

            page = self._ensure_browser()
            nav = NavigationManager(security_policy=security)

            try:
                result: NavigationResult = nav.navigate(page, url)
            except Exception as exc:
                if _is_browser_crash(exc, self._browser_manager or BrowserManager()):
                    self.resource_health = "degraded"
                    page = self._recover_browser()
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
                "error": result.error_message,
            }
        except PlaywrightError as exc:
            return self._error("navigation_error", str(exc))
        except Exception as exc:
            return self._error("navigation_error", str(exc))

    def _sync_extract(self) -> dict[str, Any]:
        try:
            def _do_extract(page: Page) -> dict[str, Any]:
                extractor = DOMExtractor(page)
                fields = extractor.extract_fields()
                self._dom_fields = fields
                return {"success": True, "field_count": len(fields), "fields": fields}

            return self._execute_playwright(_do_extract)
        except Exception as exc:
            return self._error("extraction_error", str(exc))

    def _sync_ai_map(
        self,
        user_information: dict[str, Any],
        reasoning_function: Any,
        response_model: Any,
    ) -> dict[str, Any]:
        """Run DOMAIAdapter on the executor thread (safe – no active asyncio loop here)."""
        try:
            from browser.ai_adapter import DOMAIAdapter

            if not self._dom_fields:
                return self._error(
                    "no_dom_fields",
                    "Extract form fields before running AI mapping.",
                )

            adapter = DOMAIAdapter(
                reasoning_function=reasoning_function,
                response_model=response_model,
            )
            result = adapter.adapt(self._dom_fields, user_information)
            self._ai_result = result
            return result
        except Exception as exc:
            return self._error("ai_map_error", str(exc))

    def _sync_fill(self, values: dict[str, Any] | None) -> dict[str, Any]:
        """Fill the form.  Uses AI-suggested values when *values* is None."""
        fill_values = values if values is not None else self._ai_result.get("values", {})
        if not fill_values:
            return self._error("no_fill_values", "No field values available to fill.")

        try:
            def _do_fill(page: Page) -> dict[str, Any]:
                filler = FormFiller(page)
                result = filler.fill_fields(self._dom_fields, fill_values)
                self._fill_result = result
                return result

            return self._execute_playwright(_do_fill)
        except Exception as exc:
            return self._error("fill_error", str(exc))

    def _sync_validate(self, values: dict[str, Any] | None) -> dict[str, Any]:
        check_values = values if values is not None else self._ai_result.get("values", {})
        try:
            def _do_validate(page: Page) -> dict[str, Any]:
                validator = FormValidator(page)
                result = validator.validate(self._dom_fields, check_values or {})
                self._validation_result = result
                return result

            return self._execute_playwright(_do_validate)
        except Exception as exc:
            return self._error("validation_error", str(exc))

    def _sync_ready_for_submission(self) -> dict[str, Any]:
        """Return a backend-authoritative readiness decision and recheck the browser."""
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

    def _sync_submit(self) -> dict[str, Any]:
        """Click the submit button and capture the outcome.

        This method is ONLY reached after session_store.consume_pending_confirmation
        has already been called by the WorkflowRouter.  It MUST NOT submit
        automatically based on AI output alone.
        """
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

                submit_btn = page.locator("button[type='submit'], input[type='submit']")
                count = submit_btn.count()
                if count == 0:
                    return self._error("no_submit_button", "No submit button found on the page.")

                submit_btn.first.click()
                result_text: str = ""
                try:
                    page.wait_for_function(
                        "() => document.querySelector('#result')?.textContent?.trim().length > 0",
                        timeout=3000,
                    )
                    result_text = page.locator("#result").inner_text()
                except Exception:
                    return self._error(
                        "submission_not_confirmed",
                        "The demo form did not confirm a completed submission.",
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
            return result

        except Exception as exc:
            self._submission_tracker.finish(sub_id, success=False)
            return self._error("submit_error", str(exc))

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
        if session_id not in _ACTIVE_ORCHESTRATORS:
            _ACTIVE_ORCHESTRATORS[session_id] = WorkflowOrchestrator(
                session_id, demo_mode=demo_mode, headless=headless
            )
        return _ACTIVE_ORCHESTRATORS[session_id]


async def close_orchestrator(session_id: str) -> None:
    """Shut down and remove the orchestrator for *session_id*."""
    with _ORCHESTRATORS_LOCK:
        orch = _ACTIVE_ORCHESTRATORS.pop(session_id, None)
    if orch is not None:
        await orch.shutdown()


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
