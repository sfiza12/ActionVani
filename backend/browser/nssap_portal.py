"""
ActionVani – NSSAP Portal State Detection
Phase 2A: Minimal, read-only DOM + URL state detection for the local NSSAP portal.

This module isolates NSSAP-specific DOM selectors from the general-purpose
Playwright browser engine (`browser_manager.py`, `navigation.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError


@dataclass(frozen=True)
class PortalStateResult:
    """Structured result of inspecting the active NSSAP page."""

    state: str
    requires_login: bool
    message: str
    section_title: Optional[str] = None


def _is_visible(page: Page, selector: str) -> bool:
    try:
        locator = page.locator(selector).first
        return locator.count() > 0 and locator.is_visible()
    except Exception:
        return False


def _safe_text(page: Page, selector: str) -> Optional[str]:
    try:
        locator = page.locator(selector).first
        if locator.count() > 0 and locator.is_visible():
            text = (locator.inner_text() or "").strip()
            return text or None
    except Exception:
        pass
    return None


def detect_nssap_portal_state(page: Page, timeout_ms: int = 5000) -> PortalStateResult:
    """
    Wait for the NSSAP React SPA to render and classify its current state
    using live visible DOM evidence combined with the URL path.
    """
    try:
        page.wait_for_function(
            "() => Boolean(document.body && (document.body.innerText.trim().length > 0 || document.querySelector('input, button, form')))",
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        return PortalStateResult(
            state="loading_failure",
            requires_login=False,
            message="The scholarship portal did not finish loading.",
        )
    except Exception:
        return PortalStateResult(
            state="loading_failure",
            requires_login=False,
            message="The scholarship portal could not be inspected.",
        )

    path = (urlparse(page.url or "").path or "/").rstrip("/") or "/"

    if path == "/login":
        try:
            page.wait_for_selector("#loginUsername", state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            pass
    elif path == "/register":
        try:
            page.wait_for_selector("#regUsername", state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            pass
    elif path == "/dashboard":
        try:
            page.locator('button:has-text("Start New Application")').or_(
                page.locator('a:has-text("Continue Saved Application")')
            ).or_(page.get_by_text("Student Login Required")).first.wait_for(
                state="visible", timeout=timeout_ms
            )
        except PlaywrightTimeoutError:
            pass
    elif path == "/apply":
        try:
            page.locator("#active-form-section-title").or_(
                page.get_by_text("Student Login Required")
            ).first.wait_for(state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            pass

    # 1. Active scholarship application form (/apply when authenticated)
    if _is_visible(page, "#active-form-section-title") and (
        page.locator('nav[aria-label="Application form section navigation"]').count() > 0
    ):
        section_title = _safe_text(page, "#active-form-section-title")
        return PortalStateResult(
            state="application_form",
            requires_login=False,
            message="The scholarship portal is open.",
            section_title=section_title,
        )

    # 2. Student login page (/login)
    if _is_visible(page, "#loginUsername") and _is_visible(page, "#loginPassword"):
        return PortalStateResult(
            state="login",
            requires_login=True,
            message="The scholarship portal requires you to sign in.",
        )

    # 3. Registration page (/register)
    if _is_visible(page, "#regUsername"):
        return PortalStateResult(
            state="registration",
            requires_login=True,
            message="The scholarship portal requires you to sign in.",
        )

    # 4. Login-required gate (e.g. /dashboard or /apply when unauthenticated)
    if _is_visible(page, "text=Student Login Required"):
        return PortalStateResult(
            state="login_required",
            requires_login=True,
            message="The scholarship portal requires you to sign in.",
        )

    # 5. Student dashboard (/dashboard when authenticated)
    if path == "/dashboard" and (
        _is_visible(page, 'button:has-text("Start New Application")')
        or _is_visible(page, 'a:has-text("Continue Saved Application")')
    ):
        return PortalStateResult(
            state="dashboard",
            requires_login=False,
            message="The scholarship portal is open.",
        )

    # 6. Portal homepage (/)
    if path == "/" and _is_visible(
        page, "text=National Student Scholarship Assistance Portal"
    ):
        return PortalStateResult(
            state="homepage",
            requires_login=False,
            message="The scholarship portal is open.",
        )

    return PortalStateResult(
        state="unknown",
        requires_login=False,
        message="The scholarship portal is open.",
    )


def navigate_homepage_to_login_or_apply(
    page: Page, timeout_ms: int = 5000
) -> PortalStateResult:
    """From the NSSAP homepage, click Student Login (or Apply/Dashboard link) cleanly."""
    for selector in (
        'a[href="/login"]',
        'button:has-text("Apply for Scholarship")',
        'a[href="/dashboard"]',
    ):
        if _is_visible(page, selector):
            page.locator(selector).first.click()
            break
    return detect_nssap_portal_state(page, timeout_ms=timeout_ms)


def perform_nssap_login(
    page: Page,
    *,
    username: str,
    password: str,
    timeout_ms: int = 5000,
) -> PortalStateResult:
    """
    Fill NSSAP Student Login form (#loginUsername, #loginPassword) and submit.
    Credentials are never logged or stored by this helper.
    """
    state = detect_nssap_portal_state(page, timeout_ms=timeout_ms)
    if state.state in ("homepage", "login_required", "registration"):
        if _is_visible(page, 'a[href="/login"]'):
            page.locator('a[href="/login"]').first.click()
            state = detect_nssap_portal_state(page, timeout_ms=timeout_ms)

    if state.state in ("dashboard", "application_form"):
        return state

    if not (_is_visible(page, "#loginUsername") and _is_visible(page, "#loginPassword")):
        return PortalStateResult(
            state=state.state,
            requires_login=True,
            message="Could not locate the portal login form.",
        )

    page.locator("#loginUsername").first.fill(username)
    page.locator("#loginPassword").first.fill(password)

    submit_btn = page.locator('button[type="submit"]').first
    if submit_btn.count() > 0:
        submit_btn.click()

    # Wait briefly for either dashboard navigation or login error banner
    try:
        page.wait_for_function(
            """() => Boolean(
                document.querySelector('.notice-box-error') ||
                document.querySelector('button') && document.body.innerText.includes('Start New Application') ||
                document.querySelector('#active-form-section-title')
            )""",
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        pass

    if _is_visible(page, ".notice-box-error"):
        return PortalStateResult(
            state="login",
            requires_login=True,
            message="Portal login failed. Please check your username and password and try again.",
        )

    return detect_nssap_portal_state(page, timeout_ms=timeout_ms)


def navigate_dashboard_to_application(
    page: Page,
    timeout_ms: int = 5000,
    *,
    allow_overwrite_draft: bool = False,
) -> PortalStateResult:
    """
    From the NSSAP Student Dashboard, open the scholarship application (/apply).
    Never clicks 'Start New Application' if a saved draft exists unless
    allow_overwrite_draft=True is explicitly approved.
    """
    has_saved_draft = _is_visible(page, 'a:has-text("Continue Saved Application")')
    if has_saved_draft and not allow_overwrite_draft:
        return PortalStateResult(
            state="dashboard_saved_draft",
            requires_login=False,
            message=(
                "A saved scholarship draft already exists on the portal. "
                "Approve continuing or starting fresh before proceeding."
            ),
        )

    for selector in (
        'button:has-text("Start New Application")',
        'a:has-text("Continue Saved Application")',
    ):
        if _is_visible(page, selector):
            page.locator(selector).first.click()
            break

    try:
        page.wait_for_selector("#active-form-section-title", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        pass

    return detect_nssap_portal_state(page, timeout_ms=timeout_ms)


def get_active_section_info(page: Page) -> dict[str, object]:
    """Inspect active NSSAP section title, stepper index, navigation buttons, and alerts."""
    try:
        info = page.evaluate(
            """() => {
                const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                const titleEl = document.getElementById('active-form-section-title');
                const sectionTitle = titleEl ? clean(titleEl.textContent) : null;

                const nav = document.querySelector('nav[aria-label="Application form section navigation"]');
                const buttons = nav ? Array.from(nav.querySelectorAll('button')) : [];
                let stepIndex = -1;
                let stepLabel = null;
                const steps = buttons.map((btn, idx) => {
                    const label = clean(btn.textContent);
                    const isCurrent = btn.getAttribute('aria-current') === 'step';
                    if (isCurrent) {
                        stepIndex = idx;
                        stepLabel = label;
                    }
                    return { index: idx, label, active: isCurrent };
                });

                const navButtons = Array.from(document.querySelectorAll('button'))
                    .map((btn) => ({
                        text: clean(btn.textContent),
                        disabled: Boolean(btn.disabled),
                    }))
                    .filter((b) => [
                        'Previous',
                        'Save as Draft',
                        'Save and Continue',
                        'Save and Preview Application',
                        'Proceed to CAPTCHA & Submission',
                        'Confirm Submission',
                    ].includes(b.text));

                const alerts = Array.from(document.querySelectorAll(
                    '[role="alert"], .notice-box-error, .field-error, .invalid-feedback'
                ))
                    .filter((el) => el.offsetWidth > 0 || el.offsetHeight > 0 || el.getClientRects().length > 0)
                    .map((el) => clean(el.innerText || el.textContent))
                    .filter(Boolean);

                return {
                    section_title: sectionTitle,
                    step_index: stepIndex,
                    step_label: stepLabel,
                    total_steps: steps.length,
                    nav_buttons: navButtons,
                    alerts: alerts,
                };
            }"""
        )
        return dict(info) if isinstance(info, dict) else {}
    except Exception:
        return {}


def advance_nssap_section(page: Page, timeout_ms: int = 4000) -> dict[str, object]:
    """
    Click the ordinary section-advance button ('Save and Continue' or
    'Save and Preview Application') and verify whether the active section changed.
    Never clicks consent or final submission controls.
    """
    before = get_active_section_info(page)
    before_title = before.get("section_title")
    before_idx = before.get("step_index")

    target_btn = None
    for label in ("Save and Continue", "Save and Preview Application"):
        loc = page.locator(f'button:has-text("{label}")').first
        if loc.count() > 0 and loc.is_visible():
            if loc.is_disabled():
                return {
                    "advanced": False,
                    "reason": "button_disabled",
                    "section": before,
                    "alerts": before.get("alerts") or [],
                }
            target_btn = loc
            break

    if target_btn is None:
        return {
            "advanced": False,
            "reason": "button_not_found",
            "section": before,
            "alerts": before.get("alerts") or [],
        }

    target_btn.click()

    try:
        page.wait_for_function(
            """(prev) => {
                const titleEl = document.getElementById('active-form-section-title');
                const curTitle = titleEl ? titleEl.textContent.replace(/\\s+/g, ' ').trim() : null;
                const activeBtn = document.querySelector('nav[aria-label="Application form section navigation"] button[aria-current="step"]');
                const curLabel = activeBtn ? activeBtn.textContent.replace(/\\s+/g, ' ').trim() : null;
                const alertEl = document.querySelector('[role="alert"], .notice-box-error, .field-error');
                const hasAlert = Boolean(alertEl && (alertEl.offsetWidth > 0 || alertEl.offsetHeight > 0 || alertEl.getClientRects().length > 0));
                return (curTitle && curTitle !== prev.title) || (curLabel && curLabel !== prev.label) || hasAlert;
            }""",
            arg={"title": before_title, "label": before.get("step_label")},
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        pass

    after = get_active_section_info(page)
    transitioned = (
        after.get("section_title") != before_title
        or after.get("step_index") != before_idx
    )
    return {
        "advanced": transitioned,
        "previous_section": before_title,
        "section": after,
        "alerts": after.get("alerts") or [],
    }
