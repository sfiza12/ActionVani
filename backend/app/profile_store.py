"""Persistent SQLite user authentication, document vault, and extracted profile store.

Strictly isolates documents and profile fields per authenticated user_id,
hashes passwords with PBKDF2-HMAC-SHA256, tracks OCR provenance (source document,
page, confidence), detects cross-document conflicts, and never exposes raw
server filesystem paths or sensitive credentials.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.sensitive_data import contains_restricted_secret, is_sensitive_field_identifier

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")

_SCHEME_REQUIREMENTS: dict[str, dict[str, Any]] = {
    "ssp": {
        "name": "State Scholarship Portal (Demo)",
        "required_fields": ["name", "dob", "gender"],
        "optional_fields": ["address", "annual_income", "caste"],
        "required_documents": ["income_certificate"],
    },
    "ssp_demo": {
        "name": "State Scholarship Portal (Demo)",
        "required_fields": ["name", "dob", "gender"],
        "optional_fields": ["address", "annual_income", "caste"],
        "required_documents": ["income_certificate"],
    },
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_password(password: str, salt: bytes | None = None) -> str:
    actual_salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), actual_salt, 200_000)
    return f"{actual_salt.hex()}:{digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return hmac.compare_digest(actual, expected)


_DEFAULT_TOKEN_TTL_SECONDS = int(
    os.environ.get("ACTIONVANI_TOKEN_TTL_SECONDS", str(7 * 24 * 3600))
)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


_ACADEMIC_SCOPED_KEYS: frozenset[str] = frozenset(
    {
        "board_university",
        "roll_number",
        "registration_number",
        "enrollment_number",
        "total_marks",
        "max_marks",
        "marks_obtained",
        "maximum_marks",
        "percentage",
        "result_status",
        "institution_name",
        "school_name",
        "college_name",
        "year_of_passing",
        "academic_year",
        "course_class",
        "semester",
        "stream",
    }
)


def _infer_academic_level_for_store(
    *,
    doc_type: str,
    category: str,
    filename: str,
    fields: dict[str, Any],
    explicit_level: str | None = None,
) -> str | None:
    if explicit_level in ("class_10", "class_12", "current_education"):
        return explicit_level
    bu_val = fields.get("board_university")
    bu_str = str(bu_val.get("value") if isinstance(bu_val, dict) else bu_val or "")
    cc_val = fields.get("course_class")
    cc_str = str(cc_val.get("value") if isinstance(cc_val, dict) else cc_val or "")
    combined = f"{doc_type} {category} {filename} {bu_str} {cc_str}".casefold()
    if any(k in combined for k in ("10th", "class 10", "class_10", "sslc", "ssc", "kseeb", "secondary education examination")):
        return "class_10"
    if any(k in combined for k in ("12th", "class 12", "class_12", "puc", "hsc", "kseab", "examination and assessment", "pre-university", "higher secondary")):
        return "class_12"
    if doc_type in ("bonafide_certificate", "college_id") or category in ("bonafide", "college_id") or any(
        k in combined for k in ("bonafide", "college_id", "bachelor", "b.e", "b.tech", "semester", "current_education")
    ):
        return "current_education"
    return None


_RESTRICTED_BANK_PROFILE_KEYS: frozenset[str] = frozenset(
    {
        "account_holder_name",
        "branch_name",
        "ifsc_code",
        "account_number",
        "bank_account_number",
        "bank_ifsc_code",
        "bank_branch_address",
    }
)


def _profile_field_key_for_doc(field_key: str, academic_level: str | None) -> str:
    if academic_level and field_key in _ACADEMIC_SCOPED_KEYS:
        return f"{academic_level}.{field_key}"
    return field_key


class ProfileStore:
    def __init__(
        self,
        *,
        db_path: Path | None = None,
        upload_dir: Path | None = None,
        token_ttl_seconds: int | None = None,
    ) -> None:
        self._token_ttl_seconds = (
            token_ttl_seconds
            if token_ttl_seconds is not None
            else _DEFAULT_TOKEN_TTL_SECONDS
        )
        self._db_path = db_path or Path(
            os.environ.get(
                "ACTIONVANI_PROFILE_DB",
                str(Path(__file__).resolve().parent.parent / "actionvani_profiles.db"),
            )
        )
        default_upload_dir = (
            Path(__file__).resolve().parent.parent / "uploaded_documents"
        ).resolve()
        self._upload_dir = (
            upload_dir
            or Path(
                os.environ.get(
                    "ACTIONVANI_UPLOAD_DIR",
                    str(default_upload_dir),
                )
            )
        ).resolve()
        self._legacy_temp_upload_dir = (
            Path(tempfile.gettempdir()) / "actionvani_user_docs"
        ).resolve()
        self._upload_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    full_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_tokens (
                    token TEXT PRIMARY KEY,
                    token_hash TEXT,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT,
                    revoked_at TEXT
                );
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    category TEXT NOT NULL,
                    document_type TEXT NOT NULL,
                    storage_path TEXT NOT NULL,
                    processing_status TEXT NOT NULL,
                    is_mock INTEGER NOT NULL DEFAULT 1,
                    extracted_fields_json TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS profile_fields (
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    field_key TEXT NOT NULL,
                    field_value TEXT NOT NULL,
                    confidence REAL,
                    source_document_id TEXT,
                    source_page INTEGER DEFAULT 1,
                    verified INTEGER NOT NULL DEFAULT 0,
                    conflict_flag INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, field_key)
                );
                CREATE TABLE IF NOT EXISTS portal_accounts (
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    portal_origin TEXT NOT NULL,
                    portal_username TEXT NOT NULL,
                    account_label TEXT NOT NULL DEFAULT '',
                    linked_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, portal_origin)
                );
                CREATE TABLE IF NOT EXISTS applications (
                    application_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    portal_origin TEXT NOT NULL DEFAULT '',
                    portal_name TEXT NOT NULL DEFAULT 'NSSAP Scholarship Portal',
                    scheme TEXT NOT NULL DEFAULT 'scholarship',
                    current_section TEXT NOT NULL DEFAULT '',
                    completed_sections_json TEXT NOT NULL DEFAULT '[]',
                    missing_fields_json TEXT NOT NULL DEFAULT '[]',
                    workflow_state TEXT NOT NULL DEFAULT 'IN_PROGRESS',
                    reference_number TEXT,
                    receipt_id TEXT,
                    status_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS nssap_portal_accounts (
                    username TEXT PRIMARY KEY,
                    student_id TEXT NOT NULL,
                    full_name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    mobile TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    academic_year TEXT NOT NULL DEFAULT '2026-27',
                    registered_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS nssap_portal_sessions (
                    token_hash TEXT PRIMARY KEY,
                    username TEXT NOT NULL REFERENCES nssap_portal_accounts(username) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                """
            )
            self._seed_default_nssap_demo_accounts(conn)
            existing_cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(documents)").fetchall()
            }
            migrations = {
                "file_size": "INTEGER NOT NULL DEFAULT 0",
                "ocr_engine": "TEXT NOT NULL DEFAULT 'unknown'",
                "ocr_status": "TEXT NOT NULL DEFAULT 'completed'",
                "extraction_status": "TEXT NOT NULL DEFAULT 'completed'",
                "page_count": "INTEGER NOT NULL DEFAULT 1",
                "processing_duration_ms": "INTEGER NOT NULL DEFAULT 0",
                "error_details": "TEXT",
            }
            for col, col_def in migrations.items():
                if col not in existing_cols:
                    conn.execute(f"ALTER TABLE documents ADD COLUMN {col} {col_def}")

            token_cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(auth_tokens)").fetchall()
            }
            for col, col_def in {
                "token_hash": "TEXT",
                "expires_at": "TEXT",
                "revoked_at": "TEXT",
            }.items():
                if col not in token_cols:
                    conn.execute(f"ALTER TABLE auth_tokens ADD COLUMN {col} {col_def}")

            # Safely migrate legacy plaintext auth_tokens rows to hashed + expiring tokens.
            legacy_rows = conn.execute(
                "SELECT token, created_at, expires_at FROM auth_tokens WHERE token_hash IS NULL OR token_hash = ''"
            ).fetchall()
            for row in legacy_rows:
                raw_or_hash = row["token"]
                t_hash = _hash_token(raw_or_hash)
                exp = row["expires_at"]
                if not exp:
                    try:
                        created_dt = datetime.fromisoformat(str(row["created_at"]))
                        if created_dt.tzinfo is None:
                            created_dt = created_dt.replace(tzinfo=timezone.utc)
                    except Exception:
                        created_dt = datetime.now(timezone.utc)
                    exp = (
                        created_dt + timedelta(seconds=self._token_ttl_seconds)
                    ).isoformat()
                conn.execute(
                    "UPDATE auth_tokens SET token = ?, token_hash = ?, expires_at = ? WHERE token = ?",
                    (t_hash, t_hash, exp, raw_or_hash),
                )

    def _issue_token_expiry(self) -> str:
        return (
            datetime.now(timezone.utc) + timedelta(seconds=self._token_ttl_seconds)
        ).isoformat()

    def register_user(self, *, email: str, full_name: str, password: str) -> dict[str, Any]:
        clean_email = email.strip().lower()
        clean_name = full_name.strip()
        if not _EMAIL_RE.match(clean_email):
            raise ValueError("Please provide a valid email address.")
        if not clean_name:
            raise ValueError("Full name is required.")
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")

        user_id = f"usr_{secrets.token_hex(8)}"
        pw_hash = _hash_password(password)
        token = secrets.token_urlsafe(32)
        token_hash = _hash_token(token)
        now = _now_iso()
        expires_at = self._issue_token_expiry()
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO users (user_id, email, full_name, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user_id, clean_email, clean_name, pw_hash, now),
                )
                conn.execute(
                    "INSERT INTO auth_tokens (token, token_hash, user_id, created_at, expires_at, revoked_at) VALUES (?, ?, ?, ?, ?, NULL)",
                    (token_hash, token_hash, user_id, now, expires_at),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("An account with this email already exists.") from exc

        return {
            "user_id": user_id,
            "email": clean_email,
            "full_name": clean_name,
            "token": token,
        }

    def login_user(self, *, email: str, password: str) -> dict[str, Any]:
        clean_email = email.strip().lower()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, email, full_name, password_hash FROM users WHERE email = ?",
                (clean_email,),
            ).fetchone()
            if row is None or not _verify_password(password, row["password_hash"]):
                raise PermissionError("Invalid email or password.")
            token = secrets.token_urlsafe(32)
            token_hash = _hash_token(token)
            conn.execute(
                "INSERT INTO auth_tokens (token, token_hash, user_id, created_at, expires_at, revoked_at) VALUES (?, ?, ?, ?, ?, NULL)",
                (token_hash, token_hash, row["user_id"], _now_iso(), self._issue_token_expiry()),
            )
            return {
                "user_id": row["user_id"],
                "email": row["email"],
                "full_name": row["full_name"],
                "token": token,
            }

    def authenticate_token(self, token: str | None) -> dict[str, str] | None:
        if not token or not token.strip():
            return None
        token_hash = _hash_token(token.strip())
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.user_id, u.email, u.full_name, t.expires_at, t.revoked_at
                FROM auth_tokens t
                JOIN users u ON u.user_id = t.user_id
                WHERE t.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            if row["revoked_at"] is not None:
                return None
            expires_raw = row["expires_at"]
            if not expires_raw:
                return None
            try:
                expires_dt = datetime.fromisoformat(str(expires_raw))
                if expires_dt.tzinfo is None:
                    expires_dt = expires_dt.replace(tzinfo=timezone.utc)
            except Exception:
                return None
            if expires_dt <= datetime.now(timezone.utc):
                return None
            return {
                "user_id": row["user_id"],
                "email": row["email"],
                "full_name": row["full_name"],
            }

    def revoke_token(self, token: str | None) -> bool:
        if not token or not token.strip():
            return False
        token_hash = _hash_token(token.strip())
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE auth_tokens SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                (_now_iso(), token_hash),
            )
            return cur.rowcount > 0

    def save_uploaded_document(
        self,
        *,
        user_id: str,
        filename: str,
        mime_type: str,
        raw_bytes: bytes,
        category: str,
        extraction: dict[str, Any],
    ) -> dict[str, Any]:
        doc_id = f"doc_{secrets.token_hex(6)}"
        safe_name = _SAFE_FILENAME_RE.sub("_", Path(filename).name) or "document"
        user_dir = self._upload_dir / user_id
        user_dir.mkdir(parents=True, exist_ok=True)
        storage_path = user_dir / f"{doc_id}_{safe_name}"
        storage_path.write_bytes(raw_bytes)

        doc_type = str(extraction.get("document_type") or category or "other")
        raw_fields = extraction.get("extracted_fields") or {}
        structured_fields: dict[str, dict[str, Any]] = {}
        if isinstance(raw_fields, dict):
            for key, item in raw_fields.items():
                if isinstance(item, dict):
                    val = str(item.get("value") or "").strip()
                    conf = item.get("confidence")
                    src_page = item.get("source_page", 1)
                else:
                    val = str(item or "").strip()
                    conf = extraction.get("confidence")
                    src_page = extraction.get("source_page", 1)
                if not val or is_sensitive_field_identifier(key) or contains_restricted_secret(val):
                    continue
                norm_key = {"date_of_birth": "dob", "name": "full_name"}.get(key, key)
                if norm_key == "dob":
                    m = re.fullmatch(r"\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\s*", val)
                    if m:
                        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                        if 1 <= mo <= 12 and 1 <= d <= 31:
                            val = f"{y:04d}-{mo:02d}-{d:02d}"
                structured_fields[norm_key] = {
                    "value": val,
                    "confidence": conf,
                    "source_page": src_page,
                    "source_document_id": doc_id,
                }

        now = _now_iso()
        is_mock = 1 if extraction.get("is_mock", True) else 0
        status = str(extraction.get("status") or "completed")
        if status == "success":
            status = "completed"
        file_size = len(raw_bytes)
        ocr_engine = str(extraction.get("ocr_engine") or ("mock" if is_mock else "easyocr"))
        ocr_status = str(extraction.get("ocr_status") or ("mock" if is_mock else "completed"))
        extraction_status = str(
            extraction.get("extraction_status")
            or ("failed" if status == "failed" else ("completed" if structured_fields else "review_required"))
        )
        page_count = int(extraction.get("page_count") or 1)
        duration_ms = int(extraction.get("processing_duration_ms") or 0)
        error_details = extraction.get("error_details")

        academic_level = _infer_academic_level_for_store(
            doc_type=doc_type,
            category=category,
            filename=safe_name,
            fields=structured_fields,
            explicit_level=extraction.get("academic_level"),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    document_id, user_id, filename, mime_type, category, document_type,
                    storage_path, processing_status, is_mock, extracted_fields_json, verified, created_at,
                    file_size, ocr_engine, ocr_status, extraction_status, page_count, processing_duration_ms, error_details
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    user_id,
                    safe_name,
                    mime_type,
                    category,
                    doc_type,
                    str(storage_path),
                    status,
                    is_mock,
                    json.dumps(structured_fields),
                    now,
                    file_size,
                    ocr_engine,
                    ocr_status,
                    extraction_status,
                    page_count,
                    duration_ms,
                    error_details,
                ),
            )
            for raw_field_key, meta in structured_fields.items():
                if raw_field_key in _RESTRICTED_BANK_PROFILE_KEYS:
                    continue
                field_key = _profile_field_key_for_doc(raw_field_key, academic_level)
                existing = conn.execute(
                    "SELECT field_value FROM profile_fields WHERE user_id = ? AND field_key = ?",
                    (user_id, field_key),
                ).fetchone()
                conflict = (
                    1
                    if existing is not None
                    and existing["field_value"].strip().casefold()
                    != str(meta["value"]).strip().casefold()
                    else 0
                )
                conn.execute(
                    """
                    INSERT INTO profile_fields (
                        user_id, field_key, field_value, confidence, source_document_id,
                        source_page, verified, conflict_flag, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                    ON CONFLICT(user_id, field_key) DO UPDATE SET
                        conflict_flag = excluded.conflict_flag,
                        field_value = CASE WHEN profile_fields.verified = 1 THEN profile_fields.field_value ELSE excluded.field_value END,
                        confidence = CASE WHEN profile_fields.verified = 1 THEN profile_fields.confidence ELSE excluded.confidence END,
                        source_document_id = CASE WHEN profile_fields.verified = 1 THEN profile_fields.source_document_id ELSE excluded.source_document_id END,
                        updated_at = excluded.updated_at
                    """,
                    (
                        user_id,
                        field_key,
                        str(meta["value"]),
                        meta.get("confidence"),
                        doc_id,
                        int(meta.get("source_page") or 1),
                        conflict,
                        now,
                    ),
                )

        return {
            "document_id": doc_id,
            "filename": safe_name,
            "mime_type": mime_type,
            "file_size": file_size,
            "category": category,
            "document_type": doc_type,
            "academic_level": academic_level,
            "secondary_document_types": extraction.get("secondary_document_types", []),
            "category_mismatch": bool(extraction.get("category_mismatch", False)),
            "expected_category": extraction.get("expected_category"),
            "detected_document_type": extraction.get("detected_document_type"),
            "category_mismatch_message": extraction.get("category_mismatch_message"),
            "processing_status": status,
            "ocr_engine": ocr_engine,
            "ocr_status": ocr_status,
            "extraction_status": extraction_status,
            "page_count": page_count,
            "processing_duration_ms": duration_ms,
            "error_details": error_details,
            "is_mock": bool(is_mock),
            "fields": structured_fields,
            "verified": False,
            "created_at": now,
        }

    def list_documents(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT document_id, filename, mime_type, category, document_type,
                       processing_status, is_mock, extracted_fields_json, verified, created_at,
                       file_size, ocr_engine, ocr_status, extraction_status, page_count,
                       processing_duration_ms, error_details
                FROM documents
                WHERE user_id = ?
                ORDER BY created_at DESC
                """,
                (user_id,),
            ).fetchall()
            return [
                {
                    "document_id": r["document_id"],
                    "filename": r["filename"],
                    "mime_type": r["mime_type"],
                    "file_size": r["file_size"],
                    "category": r["category"],
                    "document_type": r["document_type"],
                    "processing_status": r["processing_status"],
                    "ocr_engine": r["ocr_engine"],
                    "ocr_status": r["ocr_status"],
                    "extraction_status": r["extraction_status"],
                    "page_count": r["page_count"],
                    "processing_duration_ms": r["processing_duration_ms"],
                    "error_details": r["error_details"],
                    "is_mock": bool(r["is_mock"]),
                    "fields": json.loads(r["extracted_fields_json"]),
                    "verified": bool(r["verified"]),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def verify_document_fields(
        self,
        *,
        user_id: str,
        document_id: str,
        corrected_fields: dict[str, Any],
    ) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE document_id = ? AND user_id = ?",
                (document_id, user_id),
            ).fetchone()
            if row is None:
                raise KeyError("Document not found.")

            existing_fields = json.loads(row["extracted_fields_json"])
            academic_level = _infer_academic_level_for_store(
                doc_type=str(row["document_type"] or ""),
                category=str(row["category"] or ""),
                filename=str(row["filename"] or ""),
                fields=existing_fields,
            )
            now = _now_iso()
            for raw_k, raw_v in corrected_fields.items():
                val = str(raw_v).strip()
                if not val or is_sensitive_field_identifier(raw_k) or contains_restricted_secret(val):
                    continue
                k = {"date_of_birth": "dob", "name": "full_name"}.get(str(raw_k), str(raw_k))
                if k == "dob":
                    m = re.fullmatch(r"\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\s*", val)
                    if m:
                        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                        if 1 <= mo <= 12 and 1 <= d <= 31:
                            val = f"{y:04d}-{mo:02d}-{d:02d}"
                existing_fields[k] = {
                    "value": val,
                    "confidence": 1.0,
                    "source_page": 1,
                    "source_document_id": document_id,
                }
                if k in _RESTRICTED_BANK_PROFILE_KEYS:
                    continue
                scoped_k = _profile_field_key_for_doc(k, academic_level)
                conn.execute(
                    """
                    INSERT INTO profile_fields (
                        user_id, field_key, field_value, confidence, source_document_id,
                        source_page, verified, conflict_flag, updated_at
                    ) VALUES (?, ?, ?, 1.0, ?, 1, 1, 0, ?)
                    ON CONFLICT(user_id, field_key) DO UPDATE SET
                        field_value = excluded.field_value,
                        confidence = 1.0,
                        source_document_id = excluded.source_document_id,
                        verified = 1,
                        conflict_flag = 0,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, scoped_k, val, document_id, now),
                )

            conn.execute(
                "UPDATE documents SET verified = 1, extracted_fields_json = ? WHERE document_id = ? AND user_id = ?",
                (json.dumps(existing_fields), document_id, user_id),
            )
            return {
                "document_id": document_id,
                "verified": True,
                "fields": existing_fields,
            }

    def delete_document(self, *, user_id: str, document_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT storage_path FROM documents WHERE document_id = ? AND user_id = ?",
                (document_id, user_id),
            ).fetchone()
            if row is None:
                return False
            path = Path(row["storage_path"])
            conn.execute(
                "DELETE FROM documents WHERE document_id = ? AND user_id = ?",
                (document_id, user_id),
            )
            conn.execute(
                "DELETE FROM profile_fields WHERE user_id = ? AND source_document_id = ?",
                (user_id, document_id),
            )
        if path.is_file():
            path.unlink(missing_ok=True)
        return True

    def get_profile_for_scheme(self, *, user_id: str, scheme: str = "ssp") -> dict[str, Any]:
        spec = _SCHEME_REQUIREMENTS.get(scheme, _SCHEME_REQUIREMENTS["ssp"])
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT field_key, field_value, confidence, source_document_id, source_page, verified, conflict_flag
                FROM profile_fields
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchall()
            fields = {
                r["field_key"]: {
                    "value": r["field_value"],
                    "confidence": r["confidence"],
                    "source_document_id": r["source_document_id"],
                    "source_page": r["source_page"],
                    "verified": bool(r["verified"]),
                    "conflict": bool(r["conflict_flag"]),
                }
                for r in rows
            }
        missing = [f for f in spec["required_fields"] if f not in fields]
        conflicts = [k for k, v in fields.items() if v["conflict"]]
        docs = self.list_documents(user_id)
        return {
            "scheme": scheme,
            "scheme_name": spec["name"],
            "fields": fields,
            "missing_required_fields": missing,
            "conflicts": conflicts,
            "documents": docs,
        }

    def get_document_file_path(self, *, user_id: str, document_id: str) -> Path | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT storage_path FROM documents WHERE document_id = ? AND user_id = ?",
                (document_id, user_id),
            ).fetchone()
            if row is None:
                return None
            p = Path(row["storage_path"]).resolve()
            if p.is_file() and (
                p.is_relative_to(self._upload_dir)
                or p.is_relative_to(self._legacy_temp_upload_dir)
            ):
                return p
            legacy = (self._legacy_temp_upload_dir / user_id / p.name).resolve()
            if legacy.is_file() and legacy.is_relative_to(self._legacy_temp_upload_dir):
                return legacy
            return None

    def reprocess_document(
        self,
        *,
        user_id: str,
        document_id: str,
        extractor_fn: Any,
    ) -> dict[str, Any]:
        """Re-extract an existing uploaded document without silently overwriting verified profile data."""
        file_path = self.get_document_file_path(user_id=user_id, document_id=document_id)
        if file_path is None:
            raise KeyError("Document file not found.")

        with self._connect() as conn:
            row = conn.execute(
                "SELECT filename, category, document_type, extracted_fields_json, verified "
                "FROM documents WHERE document_id = ? AND user_id = ?",
                (document_id, user_id),
            ).fetchone()
            if row is None:
                raise KeyError("Document not found.")

            old_doc_type = str(row["document_type"] or "")
            old_fields = json.loads(row["extracted_fields_json"] or "{}")
            was_verified = bool(row["verified"])

        extraction = extractor_fn(str(file_path), str(row["category"] or "general"))
        new_doc_type = str(extraction.get("document_type") or old_doc_type)
        raw_new = extraction.get("extracted_fields") or {}

        merged_fields: dict[str, dict[str, Any]] = {}
        changed_fields: list[dict[str, Any]] = []
        new_fields: list[dict[str, Any]] = []
        unchanged_fields: list[str] = []

        if isinstance(raw_new, dict):
            for k, item in raw_new.items():
                if not isinstance(item, dict):
                    continue
                new_val = str(item.get("value") or "").strip()
                if not new_val:
                    continue
                old_item = old_fields.get(k) if isinstance(old_fields, dict) else None
                old_val = (
                    str(old_item.get("value") or "").strip()
                    if isinstance(old_item, dict)
                    else ""
                )
                entry = {
                    "value": new_val,
                    "confidence": item.get("confidence", 0.8),
                    "source_page": item.get("source_page", 1),
                    "source_document_id": document_id,
                }
                if old_val and old_val != new_val:
                    entry["previous_value"] = old_val
                    changed_fields.append({"field": k, "old_value": old_val, "new_value": new_val})
                elif not old_val:
                    new_fields.append({"field": k, "new_value": new_val})
                else:
                    unchanged_fields.append(k)
                merged_fields[k] = entry

        # Preserve any previously verified non-noise fields not re-emitted unless superseded
        if isinstance(old_fields, dict):
            for k, old_item in old_fields.items():
                if (
                    not str(k).startswith("extra_")
                    and k not in merged_fields
                    and isinstance(old_item, dict)
                    and old_item.get("value")
                ):
                    merged_fields[k] = dict(old_item)

        has_changes = bool(changed_fields or new_fields or (new_doc_type != old_doc_type))
        requires_review = has_changes or not was_verified

        academic_level = _infer_academic_level_for_store(
            doc_type=new_doc_type,
            category=str(row["category"] or "general"),
            filename=str(row["filename"] or ""),
            fields=merged_fields,
            explicit_level=extraction.get("academic_level"),
        )
        now = _now_iso()

        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET document_type = ?, extracted_fields_json = ?, verified = ? "
                "WHERE document_id = ? AND user_id = ?",
                (
                    new_doc_type,
                    json.dumps(merged_fields),
                    0 if has_changes else int(was_verified),
                    document_id,
                    user_id,
                ),
            )
            if has_changes:
                conn.execute(
                    "UPDATE profile_fields SET verified = 0 "
                    "WHERE user_id = ? AND source_document_id = ?",
                    (user_id, document_id),
                )
                for raw_fk, meta in merged_fields.items():
                    if raw_fk in _RESTRICTED_BANK_PROFILE_KEYS or str(raw_fk).startswith("extra_"):
                        continue
                    fk = _profile_field_key_for_doc(raw_fk, academic_level)
                    conn.execute(
                        """
                        INSERT INTO profile_fields (
                            user_id, field_key, field_value, confidence, source_document_id,
                            source_page, verified, conflict_flag, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?)
                        ON CONFLICT(user_id, field_key) DO UPDATE SET
                            field_value = CASE
                                WHEN profile_fields.verified = 1 THEN profile_fields.field_value
                                WHEN profile_fields.source_document_id = excluded.source_document_id THEN excluded.field_value
                                ELSE profile_fields.field_value
                            END,
                            confidence = CASE
                                WHEN profile_fields.verified = 1 THEN profile_fields.confidence
                                WHEN profile_fields.source_document_id = excluded.source_document_id THEN excluded.confidence
                                ELSE profile_fields.confidence
                            END,
                            updated_at = excluded.updated_at
                        """,
                        (
                            user_id,
                            fk,
                            str(meta["value"]),
                            meta.get("confidence"),
                            document_id,
                            int(meta.get("source_page") or 1),
                            now,
                        ),
                    )

        return {
            "document_id": document_id,
            "filename": str(row["filename"]),
            "old_document_type": old_doc_type,
            "new_document_type": new_doc_type,
            "changed_fields": changed_fields,
            "new_fields": new_fields,
            "unchanged_fields": unchanged_fields,
            "requires_user_review": requires_review,
            "verified_profile_preserved": True,
        }

    def reprocess_user_documents(
        self,
        *,
        user_id: str,
        extractor_fn: Any,
    ) -> dict[str, Any]:
        docs = self.list_documents(user_id)
        results = []
        for d in docs:
            try:
                results.append(
                    self.reprocess_document(
                        user_id=user_id,
                        document_id=d["document_id"],
                        extractor_fn=extractor_fn,
                    )
                )
            except Exception as exc:
                results.append(
                    {
                        "document_id": d["document_id"],
                        "filename": d.get("filename"),
                        "error": str(exc),
                        "requires_user_review": False,
                    }
                )
        return {
            "total": len(results),
            "needs_review": sum(1 for r in results if r.get("requires_user_review")),
            "results": results,
        }

    def link_portal_account(
        self,
        *,
        user_id: str,
        portal_origin: str,
        portal_username: str,
        account_label: str = "",
    ) -> dict[str, Any]:
        clean_origin = portal_origin.strip().rstrip("/")
        clean_user = portal_username.strip()
        if not clean_origin or not clean_user:
            raise ValueError("portal_origin and portal_username are required.")
        now = _now_iso()
        with self._connect() as conn:
            existing_owner = conn.execute(
                "SELECT user_id FROM portal_accounts "
                "WHERE portal_origin = ? AND LOWER(portal_username) = LOWER(?) AND user_id != ?",
                (clean_origin, clean_user, user_id),
            ).fetchone()
            if existing_owner is not None and not clean_user.lower().endswith(".demo"):
                raise ValueError(
                    "This portal account is already linked to another ActionVani user."
                )
            conn.execute(
                """
                INSERT INTO portal_accounts (user_id, portal_origin, portal_username, account_label, linked_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, portal_origin) DO UPDATE SET
                    portal_username = excluded.portal_username,
                    account_label = excluded.account_label,
                    linked_at = excluded.linked_at
                """,
                (user_id, clean_origin, clean_user, account_label.strip(), now),
            )
        return {
            "user_id": user_id,
            "portal_origin": clean_origin,
            "portal_username": clean_user,
            "account_label": account_label.strip(),
            "linked_at": now,
        }

    def get_portal_account(self, *, user_id: str, portal_origin: str) -> dict[str, Any] | None:
        clean_origin = portal_origin.strip().rstrip("/")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, portal_origin, portal_username, account_label, linked_at "
                "FROM portal_accounts WHERE user_id = ? AND portal_origin = ?",
                (user_id, clean_origin),
            ).fetchone()
            return dict(row) if row is not None else None

    def unlink_portal_account(self, *, user_id: str, portal_origin: str) -> bool:
        clean_origin = portal_origin.strip().rstrip("/")
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM portal_accounts WHERE user_id = ? AND portal_origin = ?",
                (user_id, clean_origin),
            )
            return cur.rowcount > 0

    def update_document_category(
        self, *, user_id: str, document_id: str, category: str
    ) -> dict[str, Any]:
        clean_cat = (category or "").strip()
        if not clean_cat:
            raise ValueError("Category cannot be empty.")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE documents SET category = ? WHERE document_id = ? AND user_id = ?",
                (clean_cat, document_id, user_id),
            )
            if cur.rowcount == 0:
                raise KeyError("Document not found.")
            return {"document_id": document_id, "category": clean_cat}

    def update_profile_fields(
        self,
        *,
        user_id: str,
        updates: dict[str, Any],
        account_full_name: str | None = None,
    ) -> dict[str, Any]:
        """Update editable applicant profile fields with user_confirmed provenance."""
        protected_keys = {"user_id", "email", "password", "password_hash", "token"}
        now = _now_iso()
        updated_keys: list[str] = []
        rejected_keys: list[str] = []
        with self._connect() as conn:
            if account_full_name is not None and account_full_name.strip():
                conn.execute(
                    "UPDATE users SET full_name = ? WHERE user_id = ?",
                    (account_full_name.strip(), user_id),
                )
            for raw_k, raw_v in (updates or {}).items():
                k = str(raw_k).strip()
                val = str(raw_v or "").strip()
                if not k or k.lower() in protected_keys:
                    if k:
                        rejected_keys.append(k)
                    continue
                if is_sensitive_field_identifier(k) or contains_restricted_secret(val) or k in _RESTRICTED_BANK_PROFILE_KEYS:
                    rejected_keys.append(k)
                    continue
                if not val:
                    continue
                conn.execute(
                    """
                    INSERT INTO profile_fields (
                        user_id, field_key, field_value, confidence, source_document_id,
                        source_page, verified, conflict_flag, updated_at
                    ) VALUES (?, ?, ?, 1.0, 'user_confirmed', 1, 1, 0, ?)
                    ON CONFLICT(user_id, field_key) DO UPDATE SET
                        field_value = excluded.field_value,
                        confidence = 1.0,
                        source_document_id = 'user_confirmed',
                        verified = 1,
                        conflict_flag = 0,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, k, val, now),
                )
                updated_keys.append(k)
        return {
            "updated_keys": updated_keys,
            "rejected_keys": rejected_keys,
            "updated_at": now,
        }

    def upsert_application_record(
        self,
        *,
        application_id: str,
        user_id: str,
        portal_origin: str = "",
        portal_name: str = "NSSAP Scholarship Portal",
        scheme: str = "scholarship",
        current_section: str = "",
        completed_sections: list[str] | None = None,
        missing_fields: list[str] | None = None,
        workflow_state: str = "IN_PROGRESS",
        reference_number: str | None = None,
        receipt_id: str | None = None,
        status_message: str = "",
    ) -> dict[str, Any]:
        now = _now_iso()
        completed_json = json.dumps(list(completed_sections or []))
        missing_json = json.dumps(list(missing_fields or []))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO applications (
                    application_id, user_id, portal_origin, portal_name, scheme,
                    current_section, completed_sections_json, missing_fields_json,
                    workflow_state, reference_number, receipt_id, status_message, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(application_id) DO UPDATE SET
                    portal_origin = CASE WHEN excluded.portal_origin != '' THEN excluded.portal_origin ELSE applications.portal_origin END,
                    portal_name = CASE WHEN excluded.portal_name != '' THEN excluded.portal_name ELSE applications.portal_name END,
                    scheme = CASE WHEN excluded.scheme != '' THEN excluded.scheme ELSE applications.scheme END,
                    current_section = excluded.current_section,
                    completed_sections_json = excluded.completed_sections_json,
                    missing_fields_json = excluded.missing_fields_json,
                    workflow_state = excluded.workflow_state,
                    reference_number = COALESCE(excluded.reference_number, applications.reference_number),
                    receipt_id = COALESCE(excluded.receipt_id, applications.receipt_id),
                    status_message = excluded.status_message,
                    updated_at = excluded.updated_at
                WHERE applications.user_id = excluded.user_id
                """,
                (
                    application_id,
                    user_id,
                    portal_origin,
                    portal_name,
                    scheme,
                    current_section,
                    completed_json,
                    missing_json,
                    workflow_state,
                    reference_number,
                    receipt_id,
                    status_message,
                    now,
                ),
            )
        return {"application_id": application_id, "workflow_state": workflow_state, "updated_at": now}

    def list_applications(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM applications WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "application_id": r["application_id"],
                        "user_id": r["user_id"],
                        "portal_origin": r["portal_origin"],
                        "portal_name": r["portal_name"],
                        "scheme": r["scheme"],
                        "current_section": r["current_section"],
                        "completed_sections": json.loads(r["completed_sections_json"] or "[]"),
                        "missing_fields": json.loads(r["missing_fields_json"] or "[]"),
                        "workflow_state": r["workflow_state"],
                        "reference_number": r["reference_number"],
                        "receipt_id": r["receipt_id"],
                        "status_message": r["status_message"],
                        "updated_at": r["updated_at"],
                    }
                )
            return out

    # ------------------------------------------------------------------
    # Persistent NSSAP Demonstration Portal Auth
    # ------------------------------------------------------------------

    @staticmethod
    def _seed_default_nssap_demo_accounts(conn: sqlite3.Connection) -> None:
        seeds = (
            ("rahul.demo", "STU-DEMO-001", "Rahul Kumar (Demo)", "rahul.demo@nssap.example.org", "9876543210", "Demo@1234", "2026-08-01T09:30:00.000Z"),
            ("ananya.demo", "STU-DEMO-002", "Ananya Sharma (Demo)", "ananya.demo@nssap.example.org", "9123456780", "Demo@1234", "2026-08-02T11:15:00.000Z"),
        )
        for uname, sid, fname, email, mob, pwd, reg_at in seeds:
            row = conn.execute(
                "SELECT username FROM nssap_portal_accounts WHERE username = ?",
                (uname,),
            ).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO nssap_portal_accounts (
                        username, student_id, full_name, email, mobile, password_hash, academic_year, registered_at
                    ) VALUES (?, ?, ?, ?, ?, ?, '2026-27', ?)
                    """,
                    (uname, sid, fname, email, mob, _hash_password(pwd), reg_at),
                )

    @staticmethod
    def _row_to_nssap_student(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["student_id"],
            "fullName": row["full_name"],
            "username": row["username"],
            "email": row["email"],
            "mobile": row["mobile"],
            "academicYear": row["academic_year"],
            "registeredAt": row["registered_at"],
        }

    def register_nssap_portal_account(
        self,
        *,
        full_name: str,
        username: str,
        email: str,
        mobile: str,
        password: str,
        confirm_password: str | None = None,
        accepted_terms: bool = True,
    ) -> dict[str, Any]:
        errors: dict[str, str] = {}
        clean_name = " ".join(str(full_name or "").split()).strip()
        clean_user = str(username or "").strip().lower()
        clean_email = str(email or "").strip().lower()
        clean_mobile = str(mobile or "").strip()

        if len(clean_name) < 3:
            errors["fullName"] = "Enter your full name (minimum 3 characters)."
        if not re.fullmatch(r"[a-zA-Z0-9._-]{4,24}", clean_user):
            errors["username"] = "Username must be 4–24 characters using letters, numbers, dots, underscores, or hyphens."
        if not _EMAIL_RE.match(clean_email):
            errors["email"] = "Enter a valid email address."
        if not re.fullmatch(r"[6-9]\d{9}", clean_mobile):
            errors["mobile"] = "Enter a valid 10-digit mobile number starting with 6–9."
        if len(password or "") < 8 or not re.search(r"[A-Z]", password) or not re.search(r"[a-z]", password) or not re.search(r"\d", password):
            errors["password"] = "Password must be at least 8 characters with uppercase, lowercase, and a digit."
        if confirm_password is not None and password != confirm_password:
            errors["confirmPassword"] = "Passwords do not match."
        if not accepted_terms:
            errors["acceptedTerms"] = "You must accept the demonstration Terms and Conditions."

        if errors:
            return {"success": False, "errors": errors}

        now = _now_iso()
        student_id = f"STU-{secrets.token_hex(4).upper()}"
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT username FROM nssap_portal_accounts WHERE username = ?",
                (clean_user,),
            ).fetchone()
            if existing is not None:
                return {
                    "success": False,
                    "errors": {"username": "This username is already registered in demo accounts. Choose another."},
                }
            conn.execute(
                """
                INSERT INTO nssap_portal_accounts (
                    username, student_id, full_name, email, mobile, password_hash, academic_year, registered_at
                ) VALUES (?, ?, ?, ?, ?, ?, '2026-27', ?)
                """,
                (clean_user, student_id, clean_name, clean_email, clean_mobile, _hash_password(password), now),
            )
            row = conn.execute(
                "SELECT * FROM nssap_portal_accounts WHERE username = ?",
                (clean_user,),
            ).fetchone()
            raw_token = secrets.token_urlsafe(32)
            conn.execute(
                "INSERT INTO nssap_portal_sessions (token_hash, username, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (_hash_token(raw_token), clean_user, now, self._issue_token_expiry()),
            )
        assert row is not None
        return {
            "success": True,
            "student": self._row_to_nssap_student(row),
            "session_token": raw_token,
        }

    def login_nssap_portal_account(self, *, username: str, password: str) -> dict[str, Any]:
        clean_user = str(username or "").strip().lower()
        if not clean_user or not password:
            return {"success": False, "error": "Please enter both your username and password."}

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM nssap_portal_accounts WHERE username = ? OR lower(email) = ?",
                (clean_user, clean_user),
            ).fetchone()
            if row is None:
                return {
                    "success": False,
                    "error": 'Demo account not found. Register a new account or use "rahul.demo" (password: Demo@1234).',
                }
            if not _verify_password(password, str(row["password_hash"])):
                return {"success": False, "error": "Incorrect password for this demonstration account."}
            raw_token = secrets.token_urlsafe(32)
            now = _now_iso()
            conn.execute(
                "INSERT INTO nssap_portal_sessions (token_hash, username, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (_hash_token(raw_token), str(row["username"]), now, self._issue_token_expiry()),
            )
        return {
            "success": True,
            "student": self._row_to_nssap_student(row),
            "session_token": raw_token,
        }

    def get_nssap_portal_session_student(self, raw_token: str | None) -> dict[str, Any] | None:
        if not raw_token or not raw_token.strip():
            return None
        th = _hash_token(raw_token.strip())
        now = _now_iso()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT a.*
                FROM nssap_portal_sessions s
                JOIN nssap_portal_accounts a ON a.username = s.username
                WHERE s.token_hash = ? AND s.expires_at > ?
                """,
                (th, now),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_nssap_student(row)

    def logout_nssap_portal_session(self, raw_token: str | None) -> None:
        if not raw_token or not raw_token.strip():
            return
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM nssap_portal_sessions WHERE token_hash = ?",
                (_hash_token(raw_token.strip()),),
            )


profile_store = ProfileStore()
