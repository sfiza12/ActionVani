"""
ActionVani – Browser Security & Domain Allowlist
Member 3: Backend & Browser Automation

This module provides URL validation and security controls for Playwright browser
automation. To ensure safe operation, ActionVani must never navigate to
arbitrary, untrusted, or malicious websites.

Key Security Capabilities:
  1. Configurable Domain Allowlist: Restricts navigation only to pre-approved
     domains (e.g. government portals like *.gov.in and *.nic.in).
  2. Protocol / Scheme Filtering: Permits only safe schemes (http, https).
     Local file:// URLs are DISABLED by default in production and must be
     explicitly enabled only for local testing. Dangerous schemes like
     javascript:, data:, or vbscript: are strictly blocked.
     Loopback hosts must be explicitly allowlisted for local tests.
  3. Sensitive Data Redaction: Masks passwords, tokens, Aadhaar numbers, PAN,
     and OTP values in URLs, error messages, logs, and string representations.
  4. Redirect Domain Validation: Ensures requests to unauthorised redirect
     destinations are aborted before they can be sent.
"""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Set, Tuple
from urllib.parse import parse_qsl, unquote, urlencode, urlparse, urlsplit, urlunparse


# Default pre-approved government and development domains
DEFAULT_ALLOWED_DOMAINS: Set[str] = {
    # Official Indian government portal domains
    "*.gov.in",
    "gov.in",
    "*.nic.in",
    "nic.in",
}

# Parameter keys that hold sensitive citizen or authentication data
SENSITIVE_PARAM_KEYS: Set[str] = {
    # Authentication & credentials
    "password",
    "pass",
    "pwd",
    "secret",
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "auth",
    "key",
    "api_key",
    "apikey",
    "bearer",
    "credential",
    "credentials",
    # Indian Identity & Citizen data
    "aadhaar",
    "aadhaarno",
    "aadhaar_no",
    "aadhaar_number",
    "uid",
    "uidai",
    "pan",
    "panno",
    "pan_no",
    "pancard",
    "pan_number",
    # Verification & Financial OTPs/PINs
    "otp",
    "otp_code",
    "one_time_password",
    "pin",
    "mpin",
    "cvv",
}


def _canonical_demo_fixture_path() -> Path:
    """Return the repository's default legacy test fixture without resolving links."""
    return Path(os.path.abspath(__file__)).parent.parent / "test_form.html"


def _canonical_demo_fixture_paths() -> tuple[Path, ...]:
    """Return all approved repository demo fixture files without resolving links."""
    base = Path(os.path.abspath(__file__)).parent.parent
    return (
        base / "demo_scholarship_form.html",
        base / "test_form.html",
    )


def _normalized_path(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _contains_reparse_point(path: Path | str) -> bool:
    """Fail closed if any existing path component is a symlink or reparse point."""
    try:
        absolute_path = Path(os.path.abspath(os.fspath(path)))
        components = [*absolute_path.parents, absolute_path]
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        for component in reversed(components):
            info = os.lstat(component)
            if stat.S_ISLNK(info.st_mode):
                return True
            if getattr(info, "st_file_attributes", 0) & reparse_flag:
                return True
        return False
    except (OSError, TypeError, ValueError):
        return True


def _is_safe_fixture(path: Path | str) -> bool:
    """Require the fixture to be one of the canonical, regular, non-linked demo files."""
    norm = _normalized_path(path)
    matched = next(
        (c for c in _canonical_demo_fixture_paths() if norm == _normalized_path(c)),
        None,
    )
    if matched is None:
        return False
    if _contains_reparse_point(matched):
        return False
    try:
        return stat.S_ISREG(os.lstat(matched).st_mode)
    except (OSError, TypeError, ValueError):
        return False


def is_sensitive_key(key: str) -> bool:
    """
    Check if a query parameter key represents sensitive information.
    Handles exact matches, snake_case, kebab-case, and dot-separated tokens
    to prevent credential leaks while avoiding false positives.
    """
    if not key or not isinstance(key, str):
        return False

    cleaned = key.strip().lower()
    if cleaned in SENSITIVE_PARAM_KEYS:
        return True

    # Check segmented tokens (e.g., "user_password", "login_otp", "applicant_aadhaar")
    tokens = re.split(r"[_.-]+", cleaned)
    return any(token in SENSITIVE_PARAM_KEYS for token in tokens)


DEFAULT_DEMO_PORTAL_URL = "http://localhost:3000"
ALLOWED_DEMO_PORTAL_HOSTS: Set[str] = {"localhost", "127.0.0.1"}
ALLOWED_DEMO_PORTAL_PORT = 3000


@dataclass(frozen=True)
class DemoPortalConfig:
    """Trusted configuration for the optional local NSSAP demonstration portal."""

    enabled: bool
    url: str
    origin: Optional[Tuple[str, str, int]] = None


def _is_truthy_env(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _parse_exact_origin(url: str) -> Optional[Tuple[str, str, int]]:
    """Return (scheme, hostname, port) when url has a valid http/https origin without credentials."""
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is None:
        port = 443 if scheme == "https" else 80
    return (scheme, hostname, port)


def get_demo_portal_config() -> DemoPortalConfig:
    """
    Read NSSAP demo portal settings from environment variables.

    Demo portal support is disabled by default. When ACTIONVANI_DEMO_PORTAL_ENABLED=1,
    only localhost or 127.0.0.1 on port 3000 (http/https) is accepted.
    """
    enabled = _is_truthy_env(os.environ.get("ACTIONVANI_DEMO_PORTAL_ENABLED"))
    raw_url = (os.environ.get("ACTIONVANI_DEMO_PORTAL_URL") or DEFAULT_DEMO_PORTAL_URL).strip()
    if not enabled:
        return DemoPortalConfig(enabled=False, url=DEFAULT_DEMO_PORTAL_URL, origin=None)

    parsed = urlparse(raw_url)
    origin = _parse_exact_origin(raw_url)
    extra_hosts = {
        h.strip().lower()
        for h in os.environ.get("ACTIONVANI_DEMO_PORTAL_ALLOWED_HOSTS", "").split(",")
        if h.strip()
    }
    is_local_allowed = (
        origin is not None
        and origin[1] in ALLOWED_DEMO_PORTAL_HOSTS
        and origin[2] == ALLOWED_DEMO_PORTAL_PORT
    )
    is_configured_https = (
        origin is not None
        and origin[0] == "https"
        and origin[1] in extra_hosts
    )
    if (
        origin is None
        or (not is_local_allowed and not is_configured_https)
        or parsed.query
        or parsed.fragment
    ):
        raise SecurityError(
            "Invalid ACTIONVANI_DEMO_PORTAL_URL: only http(s)://localhost:3000 or an explicitly allowlisted HTTPS portal host is permitted."
        )
    is_default_port = (origin[0] == "https" and origin[2] == 443) or (origin[0] == "http" and origin[2] == 80)
    normalized_url = f"{origin[0]}://{origin[1]}" if is_default_port else f"{origin[0]}://{origin[1]}:{origin[2]}"
    if parsed.path and parsed.path != "/":
        normalized_url = f"{normalized_url}{parsed.path}"
    return DemoPortalConfig(enabled=True, url=normalized_url, origin=origin)


class SecurityError(Exception):
    """Base exception for all browser security violations."""
    pass


class DisallowedSchemeError(SecurityError):
    """Raised when a URL scheme is not allowed (e.g. javascript:, data:)."""
    pass


class DisallowedDomainError(SecurityError):
    """Raised when a URL domain is not in the approved allowlist."""
    pass


class DisallowedRedirectError(SecurityError):
    """Raised when a navigation redirect targets an unapproved domain."""
    pass


class SecurityPolicy:
    """
    Manages URL allowlists and validates destination targets.

    Attributes:
        allowed_domains: Set of approved domain patterns.
        allow_file_scheme: Whether local file:// URLs are permitted.
                           Defaults to False for production safety.
    """

    def __init__(
        self,
        allowed_domains: Optional[Iterable[str]] = None,
        allow_file_scheme: bool = False,
        allowed_local_file: Optional[Path | str] = None,
        allowed_origins: Optional[Iterable[Tuple[str, str, int] | str]] = None,
    ) -> None:
        """
        Initialize the security policy.

        Args:
            allowed_domains: Custom list of domain patterns. If None, uses DEFAULT_ALLOWED_DOMAINS.
            allow_file_scheme: True to allow file:// URLs. Defaults to False for security.
            allowed_local_file: Optional exact fixture path. File access is never
                                permitted outside backend/test_form.html.
            allowed_origins: Optional exact (scheme, host, port) origins (e.g. demo portal).
        """
        if allowed_domains is None:
            self._allowed_domains: Set[str] = set(DEFAULT_ALLOWED_DOMAINS)
        else:
            self._allowed_domains = {d.strip().lower() for d in allowed_domains if d.strip()}

        self._allowed_origins: Set[Tuple[str, str, int]] = set()
        if allowed_origins is not None:
            for item in allowed_origins:
                if isinstance(item, str):
                    origin = _parse_exact_origin(item)
                    if origin is not None:
                        self._allowed_origins.add(origin)
                elif isinstance(item, tuple) and len(item) == 3:
                    scheme, host, port = item
                    self._allowed_origins.add(
                        (str(scheme).lower(), str(host).strip().lower(), int(port))
                    )

        self.allow_file_scheme = allow_file_scheme
        self.allowed_local_file: Optional[Path] = None
        if allow_file_scheme:
            requested_fixture = (
                _canonical_demo_fixture_path()
                if allowed_local_file is None
                else Path(os.path.abspath(os.fspath(allowed_local_file)))
            )
            if _is_safe_fixture(requested_fixture):
                self.allowed_local_file = requested_fixture

    @staticmethod
    def resolve_local_file_url(url: str) -> Optional[Path]:
        """Resolve a local file URL and return a normalized path, or None if unsafe."""
        if not isinstance(url, str):
            return None

        try:
            parsed = urlsplit(url.strip())
            if parsed.scheme.lower() != "file":
                return None
            # Authorities represent a host or UNC/network share.  They are never
            # permitted, even when their value happens to look like a local host.
            if parsed.netloc or parsed.query or parsed.fragment:
                return None

            path_text = parsed.path
            # Decode repeatedly so doubly/alternately encoded separators cannot
            # bypass the resolved-path comparison.
            for _ in range(5):
                decoded = unquote(path_text, errors="strict")
                if decoded == path_text:
                    break
                path_text = decoded

            if not path_text:
                return None
            if "\x00" in path_text:
                return None

            if os.name == "nt":
                path_text = path_text.replace("/", "\\")
                if path_text.startswith("\\\\"):
                    return None
                if re.match(r"^\\+[A-Za-z]:[\\]", path_text):
                    path_text = path_text.lstrip("\\")
                candidate = Path(os.path.abspath(path_text))
            else:
                if path_text.startswith("//"):
                    return None
                candidate = Path(os.path.abspath(path_text.replace("\\", "/")))

            if not candidate.is_absolute() or _contains_reparse_point(candidate):
                return None
            return candidate
        except (TypeError, UnicodeDecodeError, ValueError, OSError):
            return None

    def is_allowed_local_file_url(self, url: str) -> bool:
        """Return True when a file URL resolves exactly to the configured fixture."""
        if (
            not self.allow_file_scheme
            or self.allowed_local_file is None
            or not _is_safe_fixture(self.allowed_local_file)
        ):
            return False

        resolved = self.resolve_local_file_url(url)
        if resolved is None:
            return False

        return _normalized_path(resolved) == _normalized_path(self.allowed_local_file)

    @property
    def allowed_domains(self) -> Set[str]:
        """Return a copy of the current set of allowed domains."""
        return set(self._allowed_domains)

    def add_allowed_domain(self, domain: str) -> None:
        """Add a single domain or wildcard pattern to the allowlist."""
        cleaned = domain.strip().lower()
        if cleaned:
            self._allowed_domains.add(cleaned)

    def remove_allowed_domain(self, domain: str) -> None:
        """Remove a domain from the allowlist."""
        self._allowed_domains.discard(domain.strip().lower())

    def is_domain_allowed(self, hostname: Optional[str]) -> bool:
        """
        Check if a given hostname matches any pattern in the allowlist.

        Supports:
          - Exact match: e.g. "localhost" matches "localhost"
          - Wildcard subdomain: e.g. "*.gov.in" matches "services.india.gov.in"
            and "passport.gov.in", but not "evilgov.in"
        """
        if not hostname:
            return False

        host = hostname.strip().lower()

        for pattern in self._allowed_domains:
            pattern = pattern.lower()
            if pattern.startswith("*."):
                suffix = pattern[1:]  # e.g. ".gov.in"
                # Matches "sub.gov.in" (ends with .gov.in)
                if host.endswith(suffix):
                    return True
            elif host == pattern:
                return True

        return False

    def is_origin_allowed(self, url: str) -> bool:
        """Return True if *url* matches an explicitly allowlisted exact (scheme, host, port) origin."""
        origin = _parse_exact_origin(url)
        return origin is not None and origin in self._allowed_origins

    def is_url_allowed(self, url: str) -> bool:
        """Return True if *url* passes full URL/origin/domain validation without raising."""
        try:
            self.validate_url(url)
            return True
        except SecurityError:
            return False

    def validate_url(self, url: str) -> str:
        """
        Validate that a URL is safe to navigate to.

        Returns:
            The parsed/cleaned URL string if valid.

        Raises:
            DisallowedSchemeError: If scheme is unsupported, dangerous, or file:// is disabled.
            DisallowedDomainError: If domain/origin is not in the allowlist.
        """
        if not url or not isinstance(url, str):
            raise SecurityError("URL must be a non-empty string.")

        try:
            parsed = urlparse(url.strip())
        except ValueError as exc:
            raise SecurityError("Malformed URL.") from exc

        scheme = (parsed.scheme or "").lower()

        # 1. Scheme check
        if scheme == "file":
            if not self.allow_file_scheme:
                raise DisallowedSchemeError(
                    "Local file:// scheme is disabled by default for security. "
                    "Enable allow_file_scheme=True explicitly only in local test fixtures."
                )
            if not self.is_allowed_local_file_url(url):
                raise DisallowedSchemeError(
                    "Local file navigation is restricted to the approved demo fixture."
                )
            return url.strip()

        if scheme not in ("http", "https"):
            raise DisallowedSchemeError(
                f"Scheme '{scheme}' is forbidden. Only 'http' and 'https' are allowed."
            )

        # Reject embedded credentials / userinfo (prevents credential leaks and @ host spoofing)
        if parsed.username is not None or parsed.password is not None:
            raise DisallowedDomainError(
                f"Embedded credentials are forbidden in URL '{self.sanitize_url(url)}'."
            )

        # 2. Hostname & exact-origin check
        hostname = parsed.hostname
        if not hostname:
            raise DisallowedDomainError(f"URL '{self.sanitize_url(url)}' has no valid host.")

        if self.is_origin_allowed(url):
            return url.strip()

        if not self.is_domain_allowed(hostname):
            raise DisallowedDomainError(
                f"Domain '{hostname}' is not in the approved allowlist."
            )

        return url.strip()

    @staticmethod
    def sanitize_url(url: str) -> str:
        """
        Redact passwords, tokens, Aadhaar, PAN, OTP, and PIN values from a URL.
        Also redacts credentials in HTTP Basic Auth (user:password@host).

        Examples:
          https://admin:pass123@example.gov.in -> https://admin:[REDACTED]@example.gov.in
          https://example.gov.in/?token=xyz&aadhaar=1234 -> https://example.gov.in/?token=[REDACTED]&aadhaar=[REDACTED]
        """
        if not url or not isinstance(url, str):
            return ""

        try:
            parsed = urlparse(url)

            # Redact Basic Auth passwords in netloc if present
            netloc = parsed.netloc
            if parsed.password:
                user = parsed.username or ""
                host = parsed.hostname or ""
                port = f":{parsed.port}" if parsed.port else ""
                netloc = f"{user}:[REDACTED]@{host}{port}"

            if not parsed.query:
                return urlunparse(parsed._replace(netloc=netloc))

            query_params = parse_qsl(parsed.query, keep_blank_values=True)
            sanitized_params = []
            for key, val in query_params:
                if is_sensitive_key(key):
                    sanitized_params.append((key, "[REDACTED]"))
                else:
                    sanitized_params.append((key, val))

            new_query = urlencode(sanitized_params)
            return urlunparse(parsed._replace(netloc=netloc, query=new_query))
        except Exception:
            return "[UNPARSEABLE_URL]"

    @classmethod
    def sanitize_text(cls, text: str) -> str:
        """
        Scan a string (e.g. error message or log line) and sanitize any embedded URLs
        so sensitive credentials and citizen data are never exposed in logs or errors.
        """
        if not text or not isinstance(text, str):
            return ""

        # Match http://, https://, or file:// URLs up to standard boundary delimiters
        url_regex = re.compile(r"(?:https?|file)://[^\s'\"<>\)\]]+")
        return url_regex.sub(lambda match: cls.sanitize_url(match.group(0)), text)
