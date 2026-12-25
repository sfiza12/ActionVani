























































"""
ActionVani – Browser Navigation Controller
Member 3: Backend & Browser Automation

This module handles safe and robust page navigation for Playwright browser automation.

Key Responsibilities:
  - Validates destination URLs against the SecurityPolicy before navigation.
  - Intercepts requests and HTTP redirects via Playwright request routing so that
    requests to unauthorised destinations are aborted BEFORE they are sent.
  - Sanitises URLs in NavigationResult errors, logs, and string representations
    to prevent exposure of passwords, tokens, Aadhaar, PAN, and OTP values.
  - Gracefully handles network errors, timeouts, and navigation aborts.
  - Returns structured, strongly-typed NavigationResult objects.
"""

import logging
from dataclasses import dataclass
import threading
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse
from weakref import WeakKeyDictionary, ref

from playwright.sync_api import (
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Response,
    Route,
    TimeoutError as PlaywrightTimeoutError,
)

from browser.security import (
    DisallowedDomainError,
    DisallowedRedirectError,
    DisallowedSchemeError,
    SecurityError,
    SecurityPolicy,
)

logger = logging.getLogger("actionvani.navigation")


@dataclass
class _ContextRouteState:
    owner: object
    policy: SecurityPolicy
    route_timeout_ms: int
    blocked_reason: str = ""
    handler: Optional[Callable[[Route], None]] = None


class BrowserContextOwnershipError(RuntimeError):
    """Raised when a navigation manager does not own the browser context."""


_CONTEXT_ROUTE_STATES: WeakKeyDictionary[BrowserContext, _ContextRouteState] = (
    WeakKeyDictionary()
)
_CONTEXT_ROUTE_STATES_LOCK = threading.RLock()


@dataclass
class NavigationResult:
    """
    Structured outcome of a navigation attempt.

    Fields:
        success: Whether the page successfully loaded.
        requested_url: The initial URL requested by the caller.
        final_url: The actual URL after any redirects.
        status_code: HTTP response status code (if available, e.g. 200, 404).
        title: Page title after loading.
        error_message: Sanitized human-readable error description if navigation failed.
        redirected: Whether the request underwent any redirection.
    """

    success: bool
    requested_url: str
    final_url: Optional[str] = None
    status_code: Optional[int] = None
    title: Optional[str] = None
    error_message: Optional[str] = None
    redirected: bool = False

    def __post_init__(self) -> None:
        """Ensure any error message has embedded credentials and tokens sanitized."""
        if self.error_message:
            self.error_message = SecurityPolicy.sanitize_text(self.error_message)

    @property
    def sanitized_requested_url(self) -> str:
        """Return the requested URL with any sensitive query values redacted."""
        return SecurityPolicy.sanitize_url(self.requested_url)

    @property
    def sanitized_final_url(self) -> Optional[str]:
        """Return the final destination URL with any sensitive query values redacted."""
        return SecurityPolicy.sanitize_url(self.final_url) if self.final_url else None

    def __str__(self) -> str:
        return (
            f"<NavigationResult success={self.success} status={self.status_code} "
            f"redirected={self.redirected}>"
        )

    def __repr__(self) -> str:
        return (
            f"NavigationResult(success={self.success}, status_code={self.status_code}, "
            f"redirected={self.redirected})"
        )


class NavigationManager:
    """
    Orchestrates safe browser navigation.

    Example:
        ```python
        nav = NavigationManager()
        result = nav.navigate(page, "https://services.india.gov.in")
        if result.success:
            print("Loaded page successfully.")
        else:
            print("Navigation failed.")
        ```
    """

    def __init__(
        self,
        security_policy: Optional[SecurityPolicy] = None,
        default_timeout_ms: int = 30000,
        *,
        context_owner: object | None = None,
    ) -> None:
        """
        Initialize the navigation controller.

        Args:
            security_policy: Optional custom SecurityPolicy. Uses default allowlist if None.
            default_timeout_ms: Maximum time in ms to wait for page load (default: 30s).
            context_owner: Stable identity shared by navigation managers that belong
                to the same BrowserManager/session. Defaults to this instance.
        """
        self.security_policy: SecurityPolicy = security_policy or SecurityPolicy()
        self.default_timeout_ms: int = default_timeout_ms
        self._context_owner = self if context_owner is None else context_owner

    def _ensure_context_route(self, page: Page, timeout_ms: int) -> _ContextRouteState:
        context = page.context
        with _CONTEXT_ROUTE_STATES_LOCK:
            state = _CONTEXT_ROUTE_STATES.get(context)
            if state is not None:
                if state.owner is not self._context_owner:
                    raise BrowserContextOwnershipError(
                        "Browser context is already owned by another navigation manager."
                    )
                state.route_timeout_ms = timeout_ms
                state.blocked_reason = ""
                return state

            state = _ContextRouteState(
                self._context_owner,
                self.security_policy,
                timeout_ms,
            )

            def handle_route(route: Route) -> None:
                self._handle_route(route, state)

            state.handler = handle_route
            context.route("**/*", handle_route)
            _CONTEXT_ROUTE_STATES[context] = state

            context_ref = ref(context)

            def forget_closed_context(*_args: object) -> None:
                closed_context = context_ref()
                if closed_context is None:
                    return
                with _CONTEXT_ROUTE_STATES_LOCK:
                    if _CONTEXT_ROUTE_STATES.get(closed_context) is state:
                        _CONTEXT_ROUTE_STATES.pop(closed_context, None)

            context.on("close", forget_closed_context)
            return state

    @staticmethod
    def _handle_route(route: Route, state: _ContextRouteState) -> None:
        req_url = route.request.url
        req_parsed = urlparse(req_url)
        req_scheme = (req_parsed.scheme or "").lower()

        if req_scheme == "file":
            if (
                not state.policy.allow_file_scheme
                or not state.policy.is_allowed_local_file_url(req_url)
            ):
                state.blocked_reason = "Navigation blocked: Local file target is not approved."
                logger.warning(state.blocked_reason)
                route.abort("accessdenied")
                return
            route.continue_()
            return

        if req_scheme == "about":
            route.continue_()
            return

        if req_scheme not in ("http", "https"):
            state.blocked_reason = f"Navigation blocked: Forbidden scheme '{req_scheme}'."
            logger.warning(state.blocked_reason)
            route.abort("accessdenied")
            return

        if not state.policy.is_url_allowed(req_url):
            if route.request.is_navigation_request():
                state.blocked_reason = (
                    "Navigation blocked: Destination origin is not in allowlist."
                )
            logger.warning("Blocked request before sending to an unapproved destination.")
            route.abort("accessdenied")
            return

        try:
            response = route.fetch(
                timeout=state.route_timeout_ms,
                max_redirects=0,
            )
        except Exception as exc:
            logger.debug("Route fetch failed (%s).", type(exc).__name__)
            route.abort("failed")
            return

        if response.status in (301, 302, 303, 307, 308):
            location = response.headers.get("location") or ""
            if location:
                target_url = urljoin(req_url, location)
                target_parsed = urlparse(target_url)
                target_scheme = (target_parsed.scheme or "").lower()

                if target_scheme in ("http", "https"):
                    if not state.policy.is_url_allowed(target_url):
                        state.blocked_reason = (
                            "Redirect blocked: Destination origin is not in allowlist."
                        )
                        logger.warning(
                            "Aborted a redirect before contacting an unapproved destination."
                        )
                        route.abort("accessdenied")
                        return
                elif target_scheme == "file":
                    if (
                        not state.policy.allow_file_scheme
                        or not state.policy.is_allowed_local_file_url(target_url)
                    ):
                        state.blocked_reason = (
                            "Redirect blocked: local file target is not approved."
                        )
                        logger.warning(state.blocked_reason)
                        route.abort("accessdenied")
                        return
                elif target_scheme != "about":
                    state.blocked_reason = (
                        f"Redirect blocked: Forbidden scheme '{target_scheme}'."
                    )
                    logger.warning(state.blocked_reason)
                    route.abort("accessdenied")
                    return

        route.fulfill(response=response)

    def navigate(
        self,
        page: Page,
        url: str,
        timeout_ms: Optional[int] = None,
        wait_until: str = "domcontentloaded",
    ) -> NavigationResult:
        """
        Navigate a page to the target URL with strict security and redirect checks.

        Args:
            page: Playwright Page object to navigate.
            url: The destination web address.
            timeout_ms: Milliseconds before navigation times out. Defaults to self.default_timeout_ms.
            wait_until: When to consider navigation succeeded ('domcontentloaded', 'load', 'networkidle').

        Returns:
            NavigationResult describing the outcome.
        """
        timeout = timeout_ms if timeout_ms is not None else self.default_timeout_ms
        sanitized_target = SecurityPolicy.sanitize_url(url)

        # 1. Pre-navigation Security Validation (before touching network or browser)
        try:
            self.security_policy.validate_url(url)
        except SecurityError as sec_err:
            logger.warning(
                "Security policy rejected a navigation request (%s).",
                type(sec_err).__name__,
            )
            return NavigationResult(
                success=False,
                requested_url=url,
                error_message=SecurityPolicy.sanitize_text(str(sec_err)),
            )

        logger.info("Navigating to requested destination (timeout: %dms).", timeout)
        route_state: Optional[_ContextRouteState] = None

        try:
            route_state = self._ensure_context_route(page, timeout)
            response: Optional[Response] = page.goto(
                url,
                timeout=timeout,
                wait_until=wait_until,
            )

        except PlaywrightTimeoutError:
            err_msg = "Navigation timed out while loading the requested page."
            logger.error("Navigation timed out (%s ms).", timeout)
            return NavigationResult(
                success=False,
                requested_url=url,
                error_message=err_msg,
            )

        except PlaywrightError as pw_err:
            if route_state is not None and route_state.blocked_reason:
                self._safe_reset_page(page)
                err_msg = route_state.blocked_reason
            else:
                err_msg = "Navigation failed while loading the requested page."
            logger.error("Navigation failed (%s).", type(pw_err).__name__)
            return NavigationResult(
                success=False,
                requested_url=url,
                error_message=err_msg,
            )

        assert route_state is not None
        if route_state.blocked_reason:
            self._safe_reset_page(page)
            return NavigationResult(
                success=False,
                requested_url=url,
                error_message=route_state.blocked_reason,
            )

        # 3. Post-navigation Final URL & Redirect Verification
        final_url = page.url
        sanitized_final = SecurityPolicy.sanitize_url(final_url)
        parsed_final = urlparse(final_url)

        if parsed_final.scheme not in ("file", "about"):
            if not self.security_policy.is_url_allowed(final_url):
                logger.error(
                    "Security violation: page landed on an unapproved origin. Resetting page."
                )
                self._safe_reset_page(page)
                return NavigationResult(
                    success=False,
                    requested_url=url,
                    final_url=final_url,
                    error_message=f"Disallowed redirect: Target domain '{parsed_final.hostname}' is not in allowlist.",
                )
        elif parsed_final.scheme == "file":
            if (
                not self.security_policy.allow_file_scheme
                or not self.security_policy.is_allowed_local_file_url(final_url)
            ):
                logger.error("Security violation: page landed on a disallowed local file.")
                self._safe_reset_page(page)
                return NavigationResult(
                    success=False,
                    requested_url=url,
                    final_url=final_url,
                    error_message="Disallowed redirect: local file target is not approved.",
                )

        status_code = response.status if response else None
        title = page.title()
        was_redirected = (final_url.rstrip("/") != url.rstrip("/"))

        logger.info(
            "Successfully navigated to the requested destination (status: %s).",
            status_code,
        )

        return NavigationResult(
            success=True,
            requested_url=url,
            final_url=final_url,
            status_code=status_code,
            title=title,
            redirected=was_redirected,
        )

    @staticmethod
    def _safe_reset_page(page: Page) -> None:
        """Safely reset a page to a blank canvas if an unapproved location was visited."""
        try:
            page.goto("about:blank")
        except Exception as e:
            logger.debug("Failed to reset page to about:blank (%s).", type(e).__name__)
