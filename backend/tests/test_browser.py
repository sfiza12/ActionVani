"""
ActionVani – Browser Automation & Security Tests
Member 3: Backend & Browser Automation

Automated tests for Playwright browser management, navigation, and security controls.
Tests run completely offline using local servers and test fixtures, with zero external dependencies.

Run these tests with:
    pytest tests/test_browser.py -v
"""

import http.server
import logging
import os
from pathlib import Path
import subprocess
import stat
import threading
import time
from urllib.parse import urlparse
import pytest
from playwright.sync_api import BrowserContext, Error as PlaywrightError, Page, Route

from browser import (
    BrowserManager,
    BrowserManagerError,
    BrowserContextOwnershipError,
    DEFAULT_ALLOWED_DOMAINS,
    DisallowedDomainError,
    DisallowedRedirectError,
    DisallowedSchemeError,
    NavigationManager,
    NavigationResult,
    SecurityError,
    SecurityPolicy,
)
import browser.security as browser_security
import browser.navigation as browser_navigation

# Path to the local test HTML form fixture
FIXTURE_FORM_PATH = Path(__file__).parent.parent / "test_form.html"


def _start_html_server(html: str):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("localhost", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://localhost:{server.server_port}/"


def _observe_context_routes(monkeypatch, observed_urls):
    original_route = BrowserContext.route

    def route_with_observer(context, pattern, handler, **kwargs):
        def observed_handler(route):
            observed_urls.append(route.request.url)
            return handler(route)

        return original_route(context, pattern, observed_handler, **kwargs)

    monkeypatch.setattr(BrowserContext, "route", route_with_observer)


# ===========================================================================
# 1. Security Policy Unit Tests
# ===========================================================================

def test_security_policy_default_domains():
    """Verify defaults allow government domains, not local network services."""
    policy = SecurityPolicy()
    assert "*.gov.in" in policy.allowed_domains
    assert "*.nic.in" in policy.allowed_domains
    assert "localhost" not in policy.allowed_domains
    assert "127.0.0.1" not in policy.allowed_domains
    assert "::1" not in policy.allowed_domains


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/",
        "http://127.0.0.1:8000/",
        "http://[::1]:8000/",
    ],
)
def test_security_policy_blocks_loopback_by_default(url):
    with pytest.raises(DisallowedDomainError):
        SecurityPolicy().validate_url(url)


def test_security_policy_domain_matching():
    """Verify domain allowlist correctly matches exact and wildcard domains."""
    policy = SecurityPolicy(allowed_domains=["localhost", "*.gov.in", "example.com"])

    # Allowed domains
    assert policy.is_domain_allowed("localhost")
    assert policy.is_domain_allowed("services.india.gov.in")
    assert policy.is_domain_allowed("passport.gov.in")
    assert policy.is_domain_allowed("example.com")

    # Disallowed domains
    assert not policy.is_domain_allowed("malicious-site.com")
    assert not policy.is_domain_allowed("fakegov.in")  # Doesn't end in .gov.in
    assert not policy.is_domain_allowed("sub.example.com")  # No wildcard for example.com
    assert not policy.is_domain_allowed(None)
    assert not policy.is_domain_allowed("")


def test_security_policy_valid_http_url():
    """Validate approved http/https URLs pass validation."""
    policy = SecurityPolicy(allowed_domains=["*.gov.in"])
    url = "https://services.india.gov.in/service/search"
    assert policy.validate_url(url) == url


def test_security_policy_blocks_disallowed_domain():
    """Validate unapproved domain URLs raise DisallowedDomainError."""
    policy = SecurityPolicy(allowed_domains=["*.gov.in"])
    with pytest.raises(DisallowedDomainError) as exc_info:
        policy.validate_url("https://unapproved-portal.org/login")
    assert "unapproved-portal.org" in str(exc_info.value)


def test_security_policy_blocks_dangerous_schemes():
    """Validate javascript:, data:, and vbscript: schemes are blocked."""
    policy = SecurityPolicy()

    with pytest.raises(DisallowedSchemeError):
        policy.validate_url("javascript:alert(1)")

    with pytest.raises(DisallowedSchemeError):
        policy.validate_url("data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==")

    with pytest.raises(DisallowedSchemeError):
        policy.validate_url("vbscript:msgbox(1)")


def test_security_policy_file_scheme_control():
    """Verify file:// scheme is DISABLED by default and must be explicitly enabled."""
    # 1. Default policy MUST block file:// URLs for production security
    default_policy = SecurityPolicy()
    assert default_policy.allow_file_scheme is False
    with pytest.raises(DisallowedSchemeError):
        default_policy.validate_url(FIXTURE_FORM_PATH.as_uri())

    # 2. Explicitly enabling file:// allows local testing fixtures
    test_policy = SecurityPolicy(allow_file_scheme=True)
    assert test_policy.allow_file_scheme is True
    assert test_policy.validate_url(FIXTURE_FORM_PATH.as_uri()) == FIXTURE_FORM_PATH.as_uri()


def test_demo_file_policy_allows_only_exact_canonical_fixture():
    policy = SecurityPolicy(
        allow_file_scheme=True,
        allowed_local_file=FIXTURE_FORM_PATH,
    )
    assert policy.validate_url(FIXTURE_FORM_PATH.resolve().as_uri()) == FIXTURE_FORM_PATH.resolve().as_uri()


def test_demo_file_policy_rejects_different_local_file(tmp_path):
    other_file = tmp_path / "other.html"
    other_file.write_text("<html><body>other</body></html>", encoding="utf-8")
    policy = SecurityPolicy(
        allow_file_scheme=True,
        allowed_local_file=FIXTURE_FORM_PATH,
    )

    with pytest.raises(DisallowedSchemeError):
        policy.validate_url(other_file.resolve().as_uri())


def test_demo_file_policy_rejects_parent_traversal_outside_fixture():
    outside_file = (FIXTURE_FORM_PATH.parent.parent / "test_form.html").resolve()
    policy = SecurityPolicy(
        allow_file_scheme=True,
        allowed_local_file=FIXTURE_FORM_PATH,
    )

    with pytest.raises(DisallowedSchemeError):
        policy.validate_url(outside_file.as_uri())


def test_demo_file_policy_rejects_encoded_alternate_spelling(tmp_path):
    other_file = tmp_path / "bypass.html"
    other_file.write_text("<html><body>bypass</body></html>", encoding="utf-8")
    other_uri = other_file.resolve().as_uri()
    encoded_uri = other_uri.replace("bypass", "%62ypass")
    policy = SecurityPolicy(
        allow_file_scheme=True,
        allowed_local_file=FIXTURE_FORM_PATH,
    )

    with pytest.raises(DisallowedSchemeError):
        policy.validate_url(encoded_uri)


def test_demo_file_policy_rejects_unc_network_file_url():
    policy = SecurityPolicy(
        allow_file_scheme=True,
        allowed_local_file=FIXTURE_FORM_PATH,
    )

    with pytest.raises(DisallowedSchemeError):
        policy.validate_url("file://server/share/test_form.html")


def test_security_policy_rejects_symlink_substitution_of_canonical_fixture(
    tmp_path, monkeypatch
):
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir()
    outside_file = tmp_path / "outside.html"
    outside_file.write_text("<html>outside</html>", encoding="utf-8")
    fixture = backend_dir / "test_form.html"
    try:
        fixture.symlink_to(outside_file)
    except OSError as exc:
        pytest.skip(f"File symlinks are unavailable on this platform: {exc}")

    monkeypatch.setattr(
        browser_security,
        "_canonical_demo_fixture_path",
        lambda: fixture,
    )
    policy = SecurityPolicy(
        allow_file_scheme=True,
        allowed_local_file=fixture,
    )

    assert policy.allowed_local_file is None
    with pytest.raises(DisallowedSchemeError):
        policy.validate_url(fixture.as_uri())


def test_security_policy_rejects_junction_substitution_of_canonical_fixture(
    tmp_path, monkeypatch
):
    if os.name != "nt":
        pytest.skip("Windows junctions are only supported on Windows.")

    backend_dir = tmp_path / "backend"
    backend_dir.mkdir()
    target_dir = tmp_path / "outside"
    target_dir.mkdir()
    (target_dir / "test_form.html").write_text(
        "<html>outside</html>",
        encoding="utf-8",
    )
    junction = backend_dir / "linked-backend"
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(target_dir)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"Could not create a junction in this environment: {result.stderr}")

    fixture = junction / "test_form.html"
    monkeypatch.setattr(
        browser_security,
        "_canonical_demo_fixture_path",
        lambda: fixture,
    )
    policy = SecurityPolicy(
        allow_file_scheme=True,
        allowed_local_file=fixture,
    )

    attributes = os.lstat(junction).st_file_attributes
    assert attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    assert policy.allowed_local_file is None
    with pytest.raises(DisallowedSchemeError):
        policy.validate_url(fixture.as_uri())


def test_security_policy_url_sanitization():
    """
    Verify sensitive parameters (passwords, tokens, Aadhaar, PAN, OTP, PIN)
    and Basic Auth netloc credentials are all redacted.
    """
    url = (
        "https://admin:SuperSecretPassword@services.gov.in/auth"
        "?token=abc123token"
        "&password=UserPassword99"
        "&aadhaar=123456789012"
        "&pan=ABCDE1234F"
        "&otp=987654"
        "&pin=4321"
        "&applicant_name=Priya"
        "&state=Delhi"
    )
    sanitized = SecurityPolicy.sanitize_url(url)

    # Sensitive values must be completely redacted
    assert "SuperSecretPassword" not in sanitized
    assert "abc123token" not in sanitized
    assert "UserPassword99" not in sanitized
    assert "123456789012" not in sanitized
    assert "ABCDE1234F" not in sanitized
    assert "987654" not in sanitized
    assert "4321" not in sanitized

    # Redacted markers must be present
    assert "[REDACTED]" in sanitized
    assert "admin:[REDACTED]@" in sanitized

    # Non-sensitive parameters must be preserved
    assert "applicant_name=Priya" in sanitized
    assert "state=Delhi" in sanitized


def test_navigation_result_sanitizes_errors_and_strings():
    """Verify NavigationResult string representations and error messages never expose credentials."""
    raw_error = "Failed connecting to https://portal.gov.in/login?password=my_pwd&token=sec_tok&aadhaar=999988887777"
    result = NavigationResult(
        success=False,
        requested_url="https://portal.gov.in/login?password=my_pwd&token=sec_tok&aadhaar=999988887777",
        error_message=raw_error,
        title="Private page title selector=#sensitive-field",
    )

    # 1. Error message sanitized
    assert "my_pwd" not in (result.error_message or "")
    assert "sec_tok" not in (result.error_message or "")
    assert "999988887777" not in (result.error_message or "")

    # 2. str(result) and repr(result) sanitized
    str_repr = str(result)
    assert "my_pwd" not in str_repr
    assert "sec_tok" not in str_repr
    assert "999988887777" not in str_repr

    full_repr = repr(result)
    assert "my_pwd" not in full_repr
    assert "sec_tok" not in full_repr
    assert "999988887777" not in full_repr
    assert "Private page title" not in str_repr
    assert "Private page title" not in full_repr


def test_browser_manager_launch_exception_is_not_logged_or_forwarded(monkeypatch, caplog):
    class BrokenPlaywright:
        def start(self):
            raise RuntimeError(
                "Private Value selector=#private-selector https://private.example/path"
            )

    monkeypatch.setattr("browser.browser_manager.sync_playwright", lambda: BrokenPlaywright())
    manager = BrowserManager(headless=True)
    with caplog.at_level(logging.DEBUG, logger="actionvani.browser"):
        with pytest.raises(BrowserManagerError) as error:
            manager.start()

    protected = ("Private Value", "private-selector", "private.example")
    assert str(error.value) == "Could not launch the browser."
    assert all(item not in caplog.text for item in protected)


# ===========================================================================
# 2. BrowserManager Lifecycle & Resource Cleanup Tests
# ===========================================================================

def test_browser_manager_launch_and_close():
    """Verify browser starts in headless mode and cleans up completely."""
    bm = BrowserManager(headless=True)
    assert not bm.is_running

    bm.start()
    assert bm.is_running

    page = bm.new_page()
    assert page is not None
    assert not page.is_closed()

    bm.close()
    assert not bm.is_running
    assert page.is_closed()


def test_browser_manager_context_manager():
    """Verify BrowserManager functions correctly as a Python context manager."""
    with BrowserManager(headless=True) as bm:
        assert bm.is_running
        page = bm.new_page()
        page.goto("about:blank")
        assert page.title() == ""

    # After exiting the with block, browser should be cleanly closed
    assert not bm.is_running


def test_browser_manager_multiple_close_is_safe():
    """Verify calling close() multiple times does not raise exceptions."""
    bm = BrowserManager(headless=True)
    bm.start()
    bm.close()
    # Second and third calls should be completely safe no-ops
    bm.close()
    bm.close()
    assert not bm.is_running


# ===========================================================================
# 3. Navigation & Redirect Security Tests
# ===========================================================================

def test_navigation_to_local_fixture_form():
    """Verify safe navigation to the local test form when file:// is explicitly enabled."""
    with BrowserManager(headless=True) as bm:
        page = bm.new_page()
        policy = SecurityPolicy(
            allow_file_scheme=True,
            allowed_local_file=FIXTURE_FORM_PATH,
        )
        nav = NavigationManager(security_policy=policy)

        result = nav.navigate(page, FIXTURE_FORM_PATH.as_uri())

        assert result.success is True
        assert result.error_message is None
        assert result.title == "ActionVani Test Form"
        assert result.final_url == FIXTURE_FORM_PATH.as_uri()


def test_navigation_to_local_fixture_form_blocked_by_default():
    """Verify navigation to file:// is blocked by default in production configuration."""
    with BrowserManager(headless=True) as bm:
        page = bm.new_page()
        # Default NavigationManager has allow_file_scheme=False
        nav = NavigationManager()

        result = nav.navigate(page, FIXTURE_FORM_PATH.as_uri())

        assert result.success is False
        assert "file://" in (result.error_message or "").lower()


class _CapturingContext:
    def __init__(self):
        self.handler = None
        self.route_count = 0
        self.close_handler = None

    def route(self, _pattern, handler):
        self.route_count += 1
        self.handler = handler

    def on(self, event, handler):
        assert event == "close"
        self.close_handler = handler

    def close(self):
        if self.close_handler:
            self.close_handler()


class _CapturingPage:
    def __init__(self):
        self.context = _CapturingContext()
        self.url = "about:blank"

    def goto(self, url, **_kwargs):
        self.url = url
        return type("Response", (), {"status": 200})()

    def title(self):
        return "Test Page"


class _CapturingRoute:
    def __init__(self, url):
        self.request = type("Request", (), {"url": url})()
        self.aborted = False
        self.continued = False
        self.fulfilled = False

    def abort(self, _reason):
        self.aborted = True

    def continue_(self):
        self.continued = True

    def fetch(self, **_kwargs):
        return type("Response", (), {"status": 200, "headers": {}})()

    def fulfill(self, **_kwargs):
        self.fulfilled = True


def test_navigation_blocked_domain_before_network():
    """Verify navigating to an unapproved domain fails before any request is made."""
    with BrowserManager(headless=True) as bm:
        page = bm.new_page()
        policy = SecurityPolicy(allowed_domains=["*.gov.in"])
        nav = NavigationManager(security_policy=policy)

        result = nav.navigate(page, "https://malicious-bank.com/transfer")

        assert result.success is False
        assert "malicious-bank.com" in (result.error_message or "")
        # Ensure browser page was not navigated to the disallowed site
        assert page.url != "https://malicious-bank.com/transfer"


def test_navigation_interceptor_allows_exact_fixture_subrequest():
    page = _CapturingPage()
    policy = SecurityPolicy(
        allowed_domains=["localhost"],
        allow_file_scheme=True,
        allowed_local_file=FIXTURE_FORM_PATH,
    )
    nav = NavigationManager(security_policy=policy)

    result = nav.navigate(page, "http://localhost:8000/page")
    route = _CapturingRoute(FIXTURE_FORM_PATH.as_uri())
    page.context.handler(route)

    assert result.success is True
    assert route.continued is True
    assert route.aborted is False


def test_navigation_interceptor_blocks_different_local_file_subrequest(tmp_path):
    other_file = tmp_path / "other.html"
    other_file.write_text("<html><body>other</body></html>", encoding="utf-8")

    page = _CapturingPage()
    policy = SecurityPolicy(
        allowed_domains=["localhost"],
        allow_file_scheme=True,
        allowed_local_file=FIXTURE_FORM_PATH,
    )
    nav = NavigationManager(security_policy=policy)

    nav.navigate(page, "http://localhost:8000/page")
    route = _CapturingRoute(other_file.resolve().as_uri())
    page.context.handler(route)

    assert route.aborted is True
    assert route.continued is False


def test_navigation_redirect_to_unapproved_local_file_blocked(tmp_path):
    other_file = tmp_path / "redirected.html"
    other_file.write_text("<html><body>redirected</body></html>", encoding="utf-8")

    class RedirectHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", other_file.resolve().as_uri())
            self.end_headers()
        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("localhost", 0), RedirectHandler)
    port = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        with BrowserManager(headless=True) as bm:
            page = bm.new_page()
            policy = SecurityPolicy(
                allowed_domains=["localhost"],
                allow_file_scheme=True,
                allowed_local_file=FIXTURE_FORM_PATH,
            )
            nav = NavigationManager(security_policy=policy)

            result = nav.navigate(page, f"http://localhost:{port}/redirect-to-file")

            assert result.success is False
            assert "local file" in (result.error_message or "").lower()
            assert page.url != other_file.resolve().as_uri()
    finally:
        server.shutdown()
        server.server_close()


def test_navigation_interceptor_blocks_local_file_in_non_demo_mode():
    page = _CapturingPage()
    nav = NavigationManager(
        security_policy=SecurityPolicy(allowed_domains=["localhost"])
    )

    nav.navigate(page, "http://localhost:8000/page")
    route = _CapturingRoute(FIXTURE_FORM_PATH.as_uri())
    page.context.handler(route)

    assert route.aborted is True
    assert route.continued is False


def _assert_page_lifecycle_blocks_file_navigation(
    html: str,
    target_file: Path,
    monkeypatch,
    *,
    trigger_link: bool = False,
) -> None:
    target_url = target_file.resolve().as_uri()
    server, thread, page_url = _start_html_server(html.replace("{target}", target_url))
    intercepted_urls = []
    _observe_context_routes(monkeypatch, intercepted_urls)
    try:
        with BrowserManager(headless=True) as bm:
            page = bm.new_page()
            policy = SecurityPolicy(
                allowed_domains=["localhost"],
                allow_file_scheme=True,
                allowed_local_file=FIXTURE_FORM_PATH,
            )
            nav = NavigationManager(security_policy=policy)
            result = nav.navigate(page, page_url)
            assert result.success is True

            if trigger_link:
                page.locator("#navigate").click()
            page.wait_for_timeout(800)

            assert page.url == page_url
            assert page.title() == "attempted"
            if target_url not in intercepted_urls:
                pytest.skip(
                    "Chromium prevented the file navigation before Playwright routing; "
                    "the captured-route unit test covers the policy handler."
                )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_page_lifecycle_blocks_delayed_javascript_file_navigation(tmp_path, monkeypatch):
    other_file = tmp_path / "delayed.html"
    other_file.write_text("<html><body>delayed</body></html>", encoding="utf-8")
    html = (
        "<html><head><title>not attempted</title><script>"
        "setTimeout(() => { document.title = 'attempted'; location.href = '{target}'; }, 250);"
        "</script></head><body>start</body></html>"
    )
    with monkeypatch.context() as patch:
        _assert_page_lifecycle_blocks_file_navigation(html, other_file, patch)


def test_page_lifecycle_blocks_link_file_navigation(tmp_path, monkeypatch):
    other_file = tmp_path / "link.html"
    other_file.write_text("<html><body>link</body></html>", encoding="utf-8")
    html = (
        "<html><head><title>not attempted</title></head><body>"
        "<a id='navigate' onclick=\"document.title='attempted'\" "
        "href='{target}'>open</a></body></html>"
    )
    with monkeypatch.context() as patch:
        _assert_page_lifecycle_blocks_file_navigation(
            html,
            other_file,
            patch,
            trigger_link=True,
        )


def test_page_lifecycle_blocks_meta_refresh_file_navigation(tmp_path, monkeypatch):
    other_file = tmp_path / "refresh.html"
    other_file.write_text("<html><body>refresh</body></html>", encoding="utf-8")
    html = (
        "<html><head><title>not attempted</title>"
        "<script>setTimeout(() => { document.title = 'attempted'; }, 100);</script>"
        "<meta http-equiv='refresh' content='0.3;url={target}'></head>"
        "<body>start</body></html>"
    )
    with monkeypatch.context() as patch:
        _assert_page_lifecycle_blocks_file_navigation(html, other_file, patch)


def test_context_route_guards_new_pages_and_cleans_up_on_context_close():
    page = _CapturingPage()
    nav = NavigationManager(
        security_policy=SecurityPolicy(allowed_domains=["localhost"])
    )
    assert nav.navigate(page, "http://localhost:8000/first").success
    assert nav.navigate(page, "http://localhost:8000/second").success
    assert page.context.route_count == 1
    assert page.context in browser_navigation._CONTEXT_ROUTE_STATES

    route = _CapturingRoute(FIXTURE_FORM_PATH.as_uri())
    page.context.handler(route)
    assert route.aborted is True
    assert route.continued is False

    page.context.close()
    assert page.context not in browser_navigation._CONTEXT_ROUTE_STATES


def test_independent_contexts_keep_demo_file_policy_isolated():
    demo_page = _CapturingPage()
    regular_page = _CapturingPage()
    demo_owner = object()
    regular_owner = object()
    demo_nav = NavigationManager(
        security_policy=SecurityPolicy(
            allowed_domains=["localhost"],
            allow_file_scheme=True,
            allowed_local_file=FIXTURE_FORM_PATH,
        ),
        context_owner=demo_owner,
    )
    regular_nav = NavigationManager(
        security_policy=SecurityPolicy(allowed_domains=["localhost"]),
        context_owner=regular_owner,
    )

    assert demo_nav.navigate(demo_page, "http://localhost/demo").success
    assert regular_nav.navigate(regular_page, "http://localhost/regular").success
    assert demo_page.context is not regular_page.context

    demo_route = _CapturingRoute(FIXTURE_FORM_PATH.as_uri())
    regular_route = _CapturingRoute(FIXTURE_FORM_PATH.as_uri())
    demo_page.context.handler(demo_route)
    regular_page.context.handler(regular_route)

    assert demo_route.continued is True
    assert regular_route.aborted is True


def test_cross_owner_context_reuse_is_rejected_without_replacing_policy():
    page = _CapturingPage()
    demo_owner = object()
    demo_nav = NavigationManager(
        security_policy=SecurityPolicy(
            allowed_domains=["localhost"],
            allow_file_scheme=True,
            allowed_local_file=FIXTURE_FORM_PATH,
        ),
        context_owner=demo_owner,
    )
    assert demo_nav.navigate(page, "http://localhost/demo").success
    original_handler = page.context.handler

    other_owner_nav = NavigationManager(
        security_policy=SecurityPolicy(allowed_domains=["localhost"]),
        context_owner=object(),
    )
    with pytest.raises(BrowserContextOwnershipError):
        other_owner_nav.navigate(page, "http://localhost/other")

    route = _CapturingRoute(FIXTURE_FORM_PATH.as_uri())
    original_handler(route)
    assert route.continued is True
    assert page.context.handler is original_handler


def test_same_context_owner_can_reuse_navigation_route():
    page = _CapturingPage()
    owner = object()
    first_nav = NavigationManager(
        security_policy=SecurityPolicy(allowed_domains=["localhost"]),
        context_owner=owner,
    )
    second_nav = NavigationManager(
        security_policy=SecurityPolicy(allowed_domains=["localhost"]),
        context_owner=owner,
    )

    assert first_nav.navigate(page, "http://localhost/first").success
    assert second_nav.navigate(page, "http://localhost/second").success
    assert page.context.route_count == 1


def test_browser_manager_rejects_context_owned_by_another_manager():
    class _ConnectedBrowser:
        @staticmethod
        def is_connected():
            return True

    manager = BrowserManager()
    manager._is_running = True
    manager._browser = _ConnectedBrowser()
    foreign_context = _CapturingContext()

    with pytest.raises(BrowserManagerError, match="not owned"):
        manager.new_page(context=foreign_context)

    manager._is_running = False
    manager._browser = None


def test_context_route_blocks_file_navigation_in_new_page(tmp_path):
    other_file = tmp_path / "popup.html"
    other_file.write_text("<html><body>popup</body></html>", encoding="utf-8")
    server, thread, page_url = _start_html_server("<html><body>base</body></html>")
    try:
        with BrowserManager(headless=True) as bm:
            page = bm.new_page()
            assert NavigationManager(
                security_policy=SecurityPolicy(
                    allowed_domains=["localhost"],
                    allow_file_scheme=True,
                    allowed_local_file=FIXTURE_FORM_PATH,
                )
            ).navigate(page, page_url).success

            popup = page.context.new_page()
            try:
                popup.goto(other_file.resolve().as_uri())
            except PlaywrightError:
                pass

            assert popup.url != other_file.resolve().as_uri()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_context_route_blocks_delayed_http_navigation_for_page_lifetime():
    unauthorized_requests = []

    class UnauthorizedHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            unauthorized_requests.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"not allowed")

        def log_message(self, *args):
            pass

    unauthorized_server = http.server.HTTPServer(
        ("127.0.0.1", 0),
        UnauthorizedHandler,
    )
    unauthorized_port = unauthorized_server.server_port
    unauthorized_thread = threading.Thread(
        target=unauthorized_server.serve_forever,
        daemon=True,
    )
    unauthorized_thread.start()
    html = (
        "<html><head><script>"
        f"setTimeout(() => {{ location.href = 'http://127.0.0.1:{unauthorized_port}/late'; }}, 250);"
        "</script></head><body>start</body></html>"
    )
    approved_server, approved_thread, approved_url = _start_html_server(html)

    try:
        with BrowserManager(headless=True) as bm:
            page = bm.new_page()
            nav = NavigationManager(
                security_policy=SecurityPolicy(allowed_domains=["localhost"])
            )
            result = nav.navigate(page, approved_url)
            assert result.success is True
            page.wait_for_timeout(800)
            assert page.url in (approved_url, "chrome-error://chromewebdata/")
            assert unauthorized_requests == []
    finally:
        approved_server.shutdown()
        approved_server.server_close()
        approved_thread.join(timeout=2)
        unauthorized_server.shutdown()
        unauthorized_server.server_close()
        unauthorized_thread.join(timeout=2)


def test_browser_manager_context_close_cleans_navigation_route_state():
    server, thread, page_url = _start_html_server("<html>safe</html>")
    manager = BrowserManager(headless=True)
    try:
        manager.start()
        page = manager.new_page()
        context = page.context
        result = NavigationManager(
            security_policy=SecurityPolicy(allowed_domains=["localhost"])
        ).navigate(page, page_url)
        assert result.success is True
        assert context in browser_navigation._CONTEXT_ROUTE_STATES

        manager.close()

        assert context not in browser_navigation._CONTEXT_ROUTE_STATES
    finally:
        manager.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_navigation_redirect_to_disallowed_domain_blocked():
    """
    Verify that an approved starting URL cannot redirect to an unapproved domain.
    Ensures the request to the unauthorised destination is aborted BEFORE it is sent,
    and proves that the unauthorised destination receives ZERO requests.
    """
    unauthorised_requests = []

    class ApprovedHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            # Send HTTP 302 redirecting to the unauthorised destination
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{unauthorised_port}/steal-data")
            self.end_headers()
        def log_message(self, *args): pass

    class UnauthorisedHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            unauthorised_requests.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"unauthorised content")
        def log_message(self, *args): pass

    # Setup approved server on localhost
    approved_server = http.server.HTTPServer(("localhost", 0), ApprovedHandler)
    approved_port = approved_server.server_port
    threading.Thread(target=approved_server.serve_forever, daemon=True).start()

    # Setup unauthorised server on 127.0.0.1
    unauthorised_server = http.server.HTTPServer(("127.0.0.1", 0), UnauthorisedHandler)
    unauthorised_port = unauthorised_server.server_port
    threading.Thread(target=unauthorised_server.serve_forever, daemon=True).start()

    try:
        with BrowserManager(headless=True) as bm:
            page = bm.new_page()

            # Allow 'localhost', but explicitly NOT '127.0.0.1'
            policy = SecurityPolicy(allowed_domains=["localhost"])
            nav = NavigationManager(security_policy=policy)

            result = nav.navigate(page, f"http://localhost:{approved_port}/safe-portal")

            # 1. Navigation must fail
            assert result.success is False
            assert "Redirect blocked" in (result.error_message or "") or "not in allowlist" in (result.error_message or "")

            # 2. CRITICAL: The unauthorised destination received ZERO requests
            assert len(unauthorised_requests) == 0, (
                f"Security breach: Unauthorised destination received requests: {unauthorised_requests}"
            )

            # 3. Page did not land on the unauthorised location
            assert "steal-data" not in page.url
    finally:
        approved_server.shutdown()
        unauthorised_server.shutdown()


def test_navigation_timeout_handling():
    """Verify slow/hanging pages fail gracefully on timeout without crashing."""
    class SlowHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(2)
            self.send_response(200)
            self.end_headers()
        def log_message(self, *args): pass

    slow_server = http.server.HTTPServer(("127.0.0.1", 0), SlowHandler)
    slow_port = slow_server.server_port
    threading.Thread(target=slow_server.serve_forever, daemon=True).start()

    try:
        with BrowserManager(headless=True) as bm:
            page = bm.new_page()
            nav = NavigationManager(
                security_policy=SecurityPolicy(allowed_domains=["127.0.0.1"]),
                default_timeout_ms=500,
            )

            result = nav.navigate(page, f"http://127.0.0.1:{slow_port}/slow-portal", timeout_ms=500)

            assert result.success is False
            assert "timed out" in (result.error_message or "").lower()
    finally:
        slow_server.shutdown()
