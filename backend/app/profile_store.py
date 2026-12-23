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
                """
            )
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


profile_store = ProfileStore()
