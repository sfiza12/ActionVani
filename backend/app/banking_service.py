"""Phase 2F: Restricted banking validation, masking, and transport-security policy.

Banking data is strictly isolated from ordinary AI prompts, natural-language
extractors, general form drafts, and debug logs.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import re
from typing import Any, Mapping
from urllib.parse import urlparse


_IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_ACCT_NUM_RE = re.compile(r"^\d{9,18}$")
_NUMERIC_ONLY_RE = re.compile(r"^[\d\s.,/-]+$")

BANKING_FIELD_IDS: frozenset[str] = frozenset(
    {
        "bankAccountHolderName",
        "bankName",
        "branchName",
        "bankIfscCode",
        "bankAccountNumber",
        "bankConfirmAccountNumber",
        "bankAccountType",
        "bankBranchAddress",
        "bankPassbookInlineUpload",
    }
)

_FORBIDDEN_BANK_KEYS: frozenset[str] = frozenset(
    {
        "upi_pin",
        "upipin",
        "atm_pin",
        "atmpin",
        "cvv",
        "card_cvv",
        "netbanking_password",
        "internet_banking_password",
        "password",
        "pin",
        "otp",
    }
)


def is_synthetic_demo_banking_allowed() -> bool:
    """Explicit opt-in for synthetic demo banking fixtures in local development."""
    demo_enabled = os.getenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    allow_synth = os.getenv("ACTIONVANI_ALLOW_SYNTHETIC_BANKING", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    return demo_enabled and allow_synth


_APPROVED_SYNTHETIC_ACCOUNTS: frozenset[str] = frozenset(
    {
        "123456789012",
        "000012345678",
        "000000000001",
    }
)


def is_demo_portal_origin(portal_url: str | None) -> bool:
    """Return True only for the allowlisted local NSSAP demonstration portal origin."""
    if os.getenv("ACTIONVANI_DEMO_PORTAL_ENABLED", "").strip().lower() not in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return False
    target = str(portal_url or os.getenv("NSSAP_BASE_URL", "http://localhost:3000")).strip()
    if not target:
        return False
    try:
        parsed = urlparse(target)
    except Exception:
        return False
    host = (parsed.hostname or "").strip().lower()
    if host not in {"localhost", "127.0.0.1", "10.0.2.2"}:
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    configured = os.getenv("NSSAP_BASE_URL", "http://localhost:3000").strip()
    try:
        cfg_port = urlparse(configured).port or 3000
    except Exception:
        cfg_port = 3000
    return parsed.scheme in {"http", "https"} and port in {3000, cfg_port}


def is_approved_synthetic_banking_fixture(bank_values: Mapping[str, Any]) -> bool:
    """Only explicitly approved backend synthetic account fixtures may use plaintext demo banking."""
    acct = str(
        bank_values.get("accountNumber")
        or bank_values.get("account_number")
        or bank_values.get("bankAccountNumber")
        or ""
    ).strip()
    return acct in _APPROVED_SYNTHETIC_ACCOUNTS


def is_demo_banking_permitted(
    bank_values: Mapping[str, Any], *, portal_url: str | None = None
) -> bool:
    """Gate plaintext demo banking strictly to the allowlisted local NSSAP demo portal."""
    if not (
        bool(bank_values.get("is_synthetic_demo"))
        and is_synthetic_demo_banking_allowed()
        and is_demo_portal_origin(portal_url)
    ):
        return False
    return is_approved_synthetic_banking_fixture(bank_values) or bool(
        bank_values.get("demo_dialog")
    )


def _trusted_proxies() -> frozenset[str]:
    raw = os.getenv("ACTIONVANI_TRUSTED_PROXIES", "")
    return frozenset(p.strip().lower() for p in raw.split(",") if p.strip())


def is_encrypted_transport(
    *,
    scheme: str | None = None,
    headers: Mapping[str, str] | None = None,
    client_host: str | None = None,
) -> bool:
    """Return True only when transport is encrypted (wss:// or from a configured trusted proxy)."""
    if scheme and scheme.strip().lower() in ("wss", "https"):
        return True
    if headers and client_host:
        proxies = _trusted_proxies()
        if client_host.strip().lower() in proxies:
            proto = str(headers.get("x-forwarded-proto") or "").strip().lower()
            if proto == "https":
                return True
    return False


def mask_account_number(account_number: str) -> str:
    clean = str(account_number or "").strip()
    if len(clean) <= 4:
        return "*" * len(clean)
    return ("*" * (len(clean) - 4)) + clean[-4:]


@dataclass(frozen=True)
class BankingValidationResult:
    valid: bool
    sanitized: dict[str, str]
    errors: dict[str, str]


def validate_banking_payload(
    data: Mapping[str, Any], *, auto_confirm: bool = False
) -> BankingValidationResult:
    """Validate Section H banking fields while preserving leading zeros."""
    errors: dict[str, str] = {}
    for raw_k in data.keys():
        norm_k = str(raw_k).strip().lower()
        if norm_k in _FORBIDDEN_BANK_KEYS:
            errors[raw_k] = "Credential or PIN fields must never be requested or submitted."

    holder = str(
        data.get("accountHolderName")
        or data.get("account_holder_name")
        or data.get("bankAccountHolderName")
        or ""
    ).strip()
    bank_name = str(data.get("bankName") or data.get("bank_name") or "").strip()
    branch_name = str(data.get("branchName") or data.get("branch_name") or "").strip()
    ifsc = str(
        data.get("ifscCode") or data.get("ifsc_code") or data.get("bankIfscCode") or ""
    ).strip().upper()
    account_no = str(
        data.get("accountNumber")
        or data.get("account_number")
        or data.get("bankAccountNumber")
        or ""
    ).strip()
    confirm_no = str(
        data.get("confirmAccountNumber")
        or data.get("confirm_account_number")
        or data.get("bankConfirmAccountNumber")
        or ""
    ).strip()
    if auto_confirm and not confirm_no and account_no:
        confirm_no = account_no
    account_type = str(
        data.get("accountType")
        or data.get("account_type")
        or data.get("bankAccountType")
        or "Savings"
    ).strip()
    branch_address = str(
        data.get("branchAddress")
        or data.get("branch_address")
        or data.get("bankBranchAddress")
        or ""
    ).strip()

    if len(holder) < 2 or _NUMERIC_ONLY_RE.fullmatch(holder):
        errors["accountHolderName"] = "Account holder name must be a valid non-numeric name."
    if len(bank_name) < 2 or _NUMERIC_ONLY_RE.fullmatch(bank_name):
        errors["bankName"] = "Bank name must be a valid non-numeric bank name."
    if len(branch_name) < 2 or _NUMERIC_ONLY_RE.fullmatch(branch_name):
        errors["branchName"] = "Branch name must be a valid non-numeric branch name."
    if not _IFSC_RE.fullmatch(ifsc):
        errors["ifscCode"] = "IFSC code must be 11 characters (4 letters, 0, then 6 alphanumeric)."
    if not _ACCT_NUM_RE.fullmatch(account_no):
        errors["accountNumber"] = "Account number must be 9 to 18 digits."
    if confirm_no != account_no:
        errors["confirmAccountNumber"] = "Account number and confirmation must match."
    if account_type not in ("Savings", "Other"):
        errors["accountType"] = "Account type must be Savings or Other."
    if len(branch_address) < 3:
        errors["branchAddress"] = "Bank branch address is required."

    return BankingValidationResult(
        valid=len(errors) == 0,
        sanitized={
            "accountHolderName": holder,
            "bankName": bank_name,
            "branchName": branch_name,
            "ifscCode": ifsc,
            "accountNumber": account_no,  # Preserves leading zeros
            "confirmAccountNumber": confirm_no,
            "accountType": account_type,
            "branchAddress": branch_address,
        },
        errors=errors,
    )
