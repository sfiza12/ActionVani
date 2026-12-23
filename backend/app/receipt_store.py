"""Controlled local demonstration receipt/acknowledgement store.

Generates verifiable local acknowledgement artifacts only after a valid
confirmed demo submission, and securely stores genuine portal-generated
PDF acknowledgements (Phase 2G) with user ownership & integrity checks.
Never fabricates government reference numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any

_VALID_SUBMISSION_ID = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_RECEIPT_DIR = Path(tempfile.gettempdir()) / "actionvani_demo_receipts"
_PORTAL_RECEIPT_DIR = (Path(__file__).resolve().parent.parent / "portal_receipts").resolve()
_PORTAL_RECEIPT_DB = (Path(__file__).resolve().parent.parent / "actionvani_receipts.db").resolve()


@dataclass(frozen=True)
class DemoReceiptRecord:
    submission_id: str
    portal_message: str
    note: str
    created_at: str
    file_path: Path
    user_id: str | None = None


@dataclass(frozen=True)
class PortalReceiptRecord:
    receipt_id: str
    user_id: str
    session_id: str
    portal_id: str
    reference_number: str
    submitted_at: str
    filename: str
    file_size: int
    checksum_sha256: str
    retrieval_status: str
    file_path: Path


class DemoReceiptStore:
    def __init__(
        self,
        *,
        db_path: Path | None = None,
        receipt_dir: Path | None = None,
    ) -> None:
        self._records: dict[str, DemoReceiptRecord] = {}
        self._db_path = (db_path or _PORTAL_RECEIPT_DB).resolve()
        self._portal_dir = (receipt_dir or _PORTAL_RECEIPT_DIR).resolve()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS portal_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    portal_id TEXT NOT NULL,
                    reference_number TEXT NOT NULL,
                    submitted_at TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    checksum_sha256 TEXT NOT NULL,
                    retrieval_status TEXT NOT NULL,
                    file_path TEXT NOT NULL
                )
                """
            )

    def create_demo_receipt(
        self,
        *,
        submission_id: str,
        portal_message: str,
        note: str,
        user_id: str | None = None,
    ) -> DemoReceiptRecord | None:
        if not _VALID_SUBMISSION_ID.match(submission_id):
            return None
        _RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
        created_at = datetime.now(timezone.utc).isoformat()
        file_path = _RECEIPT_DIR / f"{submission_id}_acknowledgement.txt"
        content = (
            "ActionVani Local Demonstration Acknowledgement\n"
            "==============================================\n"
            f"Submission ID : {submission_id}\n"
            "Official Ref  : Not issued (local demonstration only)\n"
            f"Timestamp UTC : {created_at}\n"
            f"Status        : {portal_message}\n"
            f"Note          : {note}\n"
        )
        file_path.write_text(content, encoding="utf-8")
        record = DemoReceiptRecord(
            submission_id=submission_id,
            portal_message=portal_message,
            note=note,
            created_at=created_at,
            file_path=file_path,
            user_id=user_id,
        )
        self._records[submission_id] = record
        return record

    def get_receipt(
        self, submission_id: str, *, user_id: str | None = None
    ) -> DemoReceiptRecord | None:
        if not _VALID_SUBMISSION_ID.match(submission_id):
            return None
        record = self._records.get(submission_id)
        if record is None or not record.file_path.is_file():
            return None
        if record.user_id is not None and record.user_id != user_id:
            return None
        return record

    def save_portal_pdf_receipt(
        self,
        *,
        receipt_id: str,
        user_id: str,
        session_id: str,
        portal_id: str,
        reference_number: str,
        pdf_bytes: bytes,
        filename: str = "acknowledgement.pdf",
    ) -> PortalReceiptRecord:
        if not _VALID_SUBMISSION_ID.match(receipt_id):
            raise ValueError("Invalid receipt_id.")
        if not user_id or not user_id.strip():
            raise ValueError("Authenticated user_id is required.")
        if not reference_number or not reference_number.strip():
            raise ValueError("Actual portal reference_number is required.")
        if not isinstance(pdf_bytes, (bytes, bytearray)) or len(pdf_bytes) < 16:
            raise ValueError("Acknowledgement PDF is empty.")
        if not bytes(pdf_bytes).lstrip().startswith(b"%PDF-"):
            raise ValueError("Captured file is not a valid PDF document.")

        safe_user = re.sub(r"[^A-Za-z0-9_-]", "_", user_id.strip())
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name) or "acknowledgement.pdf"
        if not safe_name.lower().endswith(".pdf"):
            safe_name = f"{safe_name}.pdf"

        user_dir = (self._portal_dir / safe_user).resolve()
        if not str(user_dir).startswith(str(self._portal_dir)):
            raise ValueError("Invalid receipt storage directory.")
        user_dir.mkdir(parents=True, exist_ok=True)

        dest = (user_dir / f"{receipt_id}_{safe_name}").resolve()
        if not str(dest).startswith(str(user_dir)):
            raise ValueError("Directory traversal rejected.")

        raw = bytes(pdf_bytes)
        dest.write_bytes(raw)
        checksum = hashlib.sha256(raw).hexdigest()
        submitted_at = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO portal_receipts (
                    receipt_id, user_id, session_id, portal_id, reference_number,
                    submitted_at, filename, file_size, checksum_sha256,
                    retrieval_status, file_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receipt_id,
                    user_id.strip(),
                    session_id,
                    portal_id,
                    reference_number.strip(),
                    submitted_at,
                    safe_name,
                    len(raw),
                    checksum,
                    "available",
                    str(dest),
                ),
            )

        return PortalReceiptRecord(
            receipt_id=receipt_id,
            user_id=user_id.strip(),
            session_id=session_id,
            portal_id=portal_id,
            reference_number=reference_number.strip(),
            submitted_at=submitted_at,
            filename=safe_name,
            file_size=len(raw),
            checksum_sha256=checksum,
            retrieval_status="available",
            file_path=dest,
        )

    def get_portal_receipt(
        self, *, receipt_id: str, user_id: str
    ) -> PortalReceiptRecord | None:
        if not _VALID_SUBMISSION_ID.match(receipt_id) or not user_id.strip():
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM portal_receipts WHERE receipt_id = ? AND user_id = ?",
                (receipt_id, user_id.strip()),
            ).fetchone()
        if row is None:
            return None
        fpath = Path(row["file_path"]).resolve()
        if not str(fpath).startswith(str(self._portal_dir)) or not fpath.is_file():
            return None
        return PortalReceiptRecord(
            receipt_id=row["receipt_id"],
            user_id=row["user_id"],
            session_id=row["session_id"],
            portal_id=row["portal_id"],
            reference_number=row["reference_number"],
            submitted_at=row["submitted_at"],
            filename=row["filename"],
            file_size=int(row["file_size"]),
            checksum_sha256=row["checksum_sha256"],
            retrieval_status=row["retrieval_status"],
            file_path=fpath,
        )

    def list_user_receipts(self, user_id: str) -> list[dict[str, Any]]:
        if not user_id.strip():
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT receipt_id, session_id, portal_id, reference_number,
                       submitted_at, filename, file_size, checksum_sha256,
                       retrieval_status
                FROM portal_receipts
                WHERE user_id = ?
                ORDER BY submitted_at DESC
                """,
                (user_id.strip(),),
            ).fetchall()
        return [
            {
                "receipt_id": r["receipt_id"],
                "session_id": r["session_id"],
                "portal_id": r["portal_id"],
                "reference_number": r["reference_number"],
                "submitted_at": r["submitted_at"],
                "filename": r["filename"],
                "file_size": int(r["file_size"]),
                "checksum_sha256": r["checksum_sha256"],
                "retrieval_status": r["retrieval_status"],
            }
            for r in rows
        ]


receipt_store = DemoReceiptStore()
