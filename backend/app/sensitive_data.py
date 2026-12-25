"""Conservative, local-only checks for restricted draft data.

These checks are defense in depth. A generic string cannot reliably be
identified as a password or secret from its contents alone; callers must not
use them as a substitute for typed input and explicit credential handling.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any


_RESTRICTED_KEY_TOKENS = {
    "auth", "authorization", "bearer", "captcha", "cookie", "cookies",
    "credential", "credentials", "csrf", "hcaptcha", "mfa", "mpin",
    "oauth", "otp", "passcode", "passphrase", "password", "passwd",
    "pin", "pwd", "recaptcha", "secret", "token", "totp",
    "xsrf",
}
_RESTRICTED_KEY_COMPOUNDS = {
    "accesskey", "accesssecret", "apikey", "authcookie", "clientkey",
    "clientsecret", "cookieheader", "privatekey", "refreshkey",
    "sessioncookie", "sessionid", "sessionkey", "sessionsecret",
    "sessiontoken", "setcookie",
}
_SENSITIVE_FIELD_COMPOUNDS = {
    "accountnumber", "bankaccount", "drivinglicence", "drivinglicense",
    "nationalid", "rationcard", "socialsecuritynumber", "voterid",
}
_RESTRICTED_VALUE_PATTERNS = tuple(re.compile(pattern) for pattern in (
    r"(?i)\b(?:authorization\s*[:=]\s*)?(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}",
    r"(?i)\b(?:password|passcode|passphrase|pin|mpin|otp|one[- ]time\s+(?:password|code)|verification\s+code|captcha(?:\s+response)?|cookie|set-cookie|session\s+(?:id|key|token|secret)|access\s+token|api\s+key|client\s+secret|auth(?:entication)?\s+token|secret|token)\s*[:=]\s*\S+",
    r"\beyJ[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{7,}\b",
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{16,}|AKIA[0-9A-Z]{16})\b",
    r"(?i)\b(?:set-cookie|cookie)\s*:\s*[^\r\n]+",
))


def normalize_identifier(value: Any) -> str:
    """Normalize a key or field label for comparisons without logging it."""
    raw = str(value).strip()
    raw = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw)
    return re.sub(r"[^a-z0-9]+", "_", raw.casefold()).strip("_")


def is_restricted_key(value: Any) -> bool:
    """Return whether a key names a credential, CAPTCHA, or auth artifact."""
    normalized = normalize_identifier(value)
    tokens = set(normalized.split("_"))
    compact = normalized.replace("_", "")
    if "pin_code" in normalized or compact.endswith("pincode"):
        tokens.discard("pin")
    if tokens & _RESTRICTED_KEY_TOKENS or compact in _RESTRICTED_KEY_COMPOUNDS:
        return True
    if "session" in tokens and tokens & {"id", "key", "secret", "token", "cookie"}:
        return True
    if "verification" in tokens and tokens & {"code", "number", "token"}:
        return True
    if {"api", "key"}.issubset(tokens) or {"client", "key"}.issubset(tokens):
        return True
    return False


def is_sensitive_field_identifier(value: Any) -> bool:
    """Recognize restricted controls and common government identity fields."""
    normalized = normalize_identifier(value)
    compact = normalized.replace("_", "")
    tokens = set(normalized.split("_"))
    if is_restricted_key(value) or compact in _SENSITIVE_FIELD_COMPOUNDS:
        return True
    if tokens & {"aadhaar", "aadhar", "ifsc", "pan", "passport", "uid"}:
        return True
    return bool({"bank", "account"}.issubset(tokens))


def contains_restricted_secret(value: Any) -> bool:
    """Detect known credential formats without returning the matched text."""
    if isinstance(value, str):
        return any(pattern.search(value) is not None for pattern in _RESTRICTED_VALUE_PATTERNS)
    if isinstance(value, Mapping):
        return any(
            is_restricted_key(key) or contains_restricted_secret(child)
            for key, child in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(contains_restricted_secret(child) for child in value)
    return False
