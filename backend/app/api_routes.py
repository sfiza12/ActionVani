"""HTTP endpoints for intent classification, speech STT, document OCR, and receipts."""

from __future__ import annotations

import inspect
import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from app.ai_bridge import (
    classify_user_intent,
    extract_uploaded_document,
    transcribe_uploaded_audio,
)
from app.ai_readiness import check_ai_readiness
from app.profile_store import profile_store
from app.receipt_store import receipt_store
from app.requirement_engine import evaluate_requirements

router = APIRouter(prefix="/api", tags=["Workflow Media & AI"])
demo_router = APIRouter(tags=["Demo Portal"])

_DEMO_FORM_PATH = Path(__file__).resolve().parent.parent / "demo_scholarship_form.html"

_ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".mp4", ".ogg", ".webm", ".flac"}
_ALLOWED_DOC_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".pdf"}
_MAX_AUDIO_BYTES = 15 * 1024 * 1024
_MAX_DOC_BYTES = 20 * 1024 * 1024


def _extract_bearer_token(
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None),
) -> str:
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif x_auth_token:
        token = x_auth_token.strip()
    if not token:
        raise HTTPException(status_code=401, detail="Authentication token required.")
    return token


def _require_authenticated_user(
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None),
) -> dict[str, str]:
    token = _extract_bearer_token(authorization, x_auth_token)
    user = profile_store.authenticate_token(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session token.")
    return user


class IntentClassifyRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=1000)


@router.post("/intent/classify")
def classify_intent_endpoint(
    payload: IntentClassifyRequest,
    _user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    try:
        return classify_user_intent(payload.transcript)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/speech/transcribe")
async def transcribe_speech_endpoint(
    request: Request,
    x_filename: str = Header(default="audio.wav"),
    x_language: str | None = Header(default=None),
    _user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    filename = Path(x_filename or "audio.wav").name
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_AUDIO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported audio format '{ext}'.",
        )

    raw_bytes = await request.body()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio payload is empty.")
    if len(raw_bytes) > _MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio payload exceeds 15 MB limit.")

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=f"_{filename}", prefix="av_speech_"
        ) as tmp:
            tmp.write(raw_bytes)
            tmp_path = tmp.name
        res = transcribe_uploaded_audio(tmp_path, language=x_language)
        if res.get("status") == "failed":
            raise HTTPException(
                status_code=422,
                detail=str(
                    res.get("error_message")
                    or "Could not transcribe the audio recording. Please try speaking again."
                ),
            )
        return res
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


@router.get("/ai/readiness")
def ai_readiness_endpoint() -> dict[str, Any]:
    return check_ai_readiness()


@router.post("/ocr/extract")
async def extract_ocr_endpoint(
    request: Request,
    x_filename: str = Header(default="document.png"),
    x_document_category: str = Header(default="general"),
    _user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    filename = Path(x_filename or "document.png").name
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_DOC_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported document format '{ext}'.",
        )

    raw_bytes = await request.body()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded document payload is empty.")
    if len(raw_bytes) > _MAX_DOC_BYTES:
        raise HTTPException(status_code=413, detail="Document payload exceeds 20 MB limit.")

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=f"_{filename}", prefix="av_ocr_"
        ) as tmp:
            tmp.write(raw_bytes)
            tmp_path = tmp.name
        if "category_hint" in inspect.signature(extract_uploaded_document).parameters:
            return extract_uploaded_document(tmp_path, category_hint=x_document_category)
        return extract_uploaded_document(tmp_path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


@router.get("/receipts/{submission_id}")
def download_demo_receipt(
    submission_id: str,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> FileResponse:
    record = receipt_store.get_receipt(submission_id, user_id=user["user_id"])
    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Acknowledgement artifact not found for this submission.",
        )
    return FileResponse(
        path=record.file_path,
        media_type="text/plain",
        filename=f"{record.submission_id}_acknowledgement.txt",
    )


@router.get("/portal-receipts")
def list_user_portal_receipts(
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None),
) -> dict[str, Any]:
    user = _require_authenticated_user(authorization, x_auth_token)
    return {"receipts": receipt_store.list_user_receipts(user["user_id"])}


@router.get("/portal-receipts/{receipt_id}/download")
def download_user_portal_receipt(
    receipt_id: str,
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None),
) -> FileResponse:
    user = _require_authenticated_user(authorization, x_auth_token)
    record = receipt_store.get_portal_receipt(
        receipt_id=receipt_id,
        user_id=user["user_id"],
    )
    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Receipt not found or not accessible for this user.",
        )
    return FileResponse(
        path=record.file_path,
        media_type="application/pdf",
        filename=record.filename,
    )


# ---------------------------------------------------------------------------
# Demo Scholarship Portal (Controlled Local Demonstration Target)
# ---------------------------------------------------------------------------


@demo_router.get("/demo/scholarship", response_class=HTMLResponse)
def serve_demo_scholarship_portal() -> HTMLResponse:
    if not _DEMO_FORM_PATH.exists():
        raise HTTPException(status_code=404, detail="Demo scholarship form not found.")
    return HTMLResponse(content=_DEMO_FORM_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Persistent User Auth & Document-Driven Profile Vault
# ---------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    full_name: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=8, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=200)


class DocumentVerifyRequest(BaseModel):
    corrected_fields: dict[str, str] = Field(default_factory=dict)


@router.post("/auth/register")
def register_user_endpoint(payload: RegisterRequest) -> dict[str, Any]:
    try:
        return profile_store.register_user(
            email=payload.email,
            full_name=payload.full_name,
            password=payload.password,
        )
    except ValueError as exc:
        detail = str(exc)
        status_code = 409 if "already exists" in detail.lower() else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc


@router.post("/auth/login")
def login_user_endpoint(payload: LoginRequest) -> dict[str, Any]:
    try:
        return profile_store.login_user(
            email=payload.email,
            password=payload.password,
        )
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@router.get("/auth/me")
def current_user_endpoint(
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, str]:
    return user


@router.post("/auth/logout")
def logout_user_endpoint(
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None),
) -> dict[str, bool]:
    token = _extract_bearer_token(authorization, x_auth_token)
    revoked = profile_store.revoke_token(token)
    if not revoked:
        raise HTTPException(status_code=401, detail="Invalid or already revoked session token.")
    return {"logged_out": True}


@router.post("/documents/upload")
async def upload_profile_document_endpoint(
    request: Request,
    x_filename: str = Header(default="document.png"),
    x_document_category: str = Header(default="general"),
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    filename = Path(x_filename or "document.png").name
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_DOC_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported document format '{ext}'.",
        )

    raw_bytes = await request.body()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded document payload is empty.")
    if len(raw_bytes) > _MAX_DOC_BYTES:
        raise HTTPException(status_code=413, detail="Document payload exceeds 20 MB limit.")

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=f"_{filename}", prefix="av_vault_ocr_"
        ) as tmp:
            tmp.write(raw_bytes)
            tmp_path = tmp.name
        try:
            if "category_hint" in inspect.signature(extract_uploaded_document).parameters:
                extraction = extract_uploaded_document(
                    tmp_path, category_hint=x_document_category
                )
            else:
                extraction = extract_uploaded_document(tmp_path)
        except Exception:
            extraction = {
                "document_type": x_document_category or "general",
                "fields": {},
                "ocr_status": "skipped_or_empty",
            }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)

    return profile_store.save_uploaded_document(
        user_id=user["user_id"],
        filename=filename,
        mime_type=request.headers.get("content-type", "application/octet-stream"),
        raw_bytes=raw_bytes,
        category=x_document_category,
        extraction=extraction,
    )


@router.get("/documents")
def list_profile_documents_endpoint(
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    docs = profile_store.list_documents(user["user_id"])
    return {"documents": docs}


class DocumentCategoryUpdateRequest(BaseModel):
    category: str = Field(..., min_length=1, max_length=64)


class ProfileUpdateRequest(BaseModel):
    account_full_name: str | None = Field(default=None, max_length=120)
    fields: dict[str, Any] = Field(default_factory=dict)


@router.patch("/documents/{document_id}/category")
def update_document_category_endpoint(
    document_id: str,
    payload: DocumentCategoryUpdateRequest,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    try:
        return profile_store.update_document_category(
            user_id=user["user_id"],
            document_id=document_id,
            category=payload.category,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/documents/{document_id}/verify")
def verify_profile_document_endpoint(
    document_id: str,
    payload: DocumentVerifyRequest,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    try:
        return profile_store.verify_document_fields(
            user_id=user["user_id"],
            document_id=document_id,
            corrected_fields=payload.corrected_fields,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/documents/{document_id}")
def delete_profile_document_endpoint(
    document_id: str,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    deleted = profile_store.delete_document(
        user_id=user["user_id"],
        document_id=document_id,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {"deleted": True, "document_id": document_id}


@router.get("/documents/{document_id}/file")
def download_profile_document_file_endpoint(
    document_id: str,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> FileResponse:
    file_path = profile_store.get_document_file_path(
        user_id=user["user_id"],
        document_id=document_id,
    )
    if file_path is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return FileResponse(path=str(file_path), filename=file_path.name)


@router.post("/documents/{document_id}/reprocess")
def reprocess_single_document_endpoint(
    document_id: str,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    from ai.ocr.service import extract_document_information

    try:
        return profile_store.reprocess_document(
            user_id=user["user_id"],
            document_id=document_id,
            extractor_fn=lambda p, cat: extract_document_information(p, category_hint=cat),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/documents/reprocess")
def reprocess_all_documents_endpoint(
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    from ai.ocr.service import extract_document_information

    return profile_store.reprocess_user_documents(
        user_id=user["user_id"],
        extractor_fn=lambda p, cat: extract_document_information(p, category_hint=cat),
    )


class PortalAccountLinkRequest(BaseModel):
    portal_origin: str = "http://localhost:3000"
    portal_username: str
    account_label: str = ""


@router.get("/portal/account")
def get_portal_account_endpoint(
    portal_origin: str = "http://localhost:3000",
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    linked = profile_store.get_portal_account(
        user_id=user["user_id"],
        portal_origin=portal_origin,
    )
    return {"linked": linked is not None, "account": linked}


@router.post("/portal/account")
def link_portal_account_endpoint(
    payload: PortalAccountLinkRequest,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    try:
        acct = profile_store.link_portal_account(
            user_id=user["user_id"],
            portal_origin=payload.portal_origin,
            portal_username=payload.portal_username,
            account_label=payload.account_label,
        )
        return {"linked": True, "account": acct}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/portal/account")
def unlink_portal_account_endpoint(
    portal_origin: str = "http://localhost:3000",
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    removed = profile_store.unlink_portal_account(
        user_id=user["user_id"],
        portal_origin=portal_origin,
    )
    return {"unlinked": removed}


@router.get("/profile")
def get_verified_profile_endpoint(
    scheme: str = "ssp",
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    return profile_store.get_profile_for_scheme(
        user_id=user["user_id"],
        scheme=scheme,
    )


@router.put("/profile")
def update_verified_profile_endpoint(
    payload: ProfileUpdateRequest,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    result = profile_store.update_profile_fields(
        user_id=user["user_id"],
        updates=payload.fields,
        account_full_name=payload.account_full_name,
    )
    summary = profile_store.get_profile_for_scheme(user_id=user["user_id"], scheme="ssp")
    return {**result, "profile": summary}


@router.get("/applications")
def list_user_applications_endpoint(
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    return {"applications": profile_store.list_applications(user["user_id"])}


@router.get("/schemes/{scheme}/requirements")
def get_scheme_requirements_endpoint(
    scheme: str,
    user: dict[str, str] = Depends(_require_authenticated_user),
) -> dict[str, Any]:
    summary = profile_store.get_profile_for_scheme(
        user_id=user["user_id"],
        scheme=scheme,
    )
    return evaluate_requirements(scheme=scheme, profile_summary=summary)


# ---------------------------------------------------------------------------
# Persistent NSSAP Demonstration Portal Auth Endpoints
# ---------------------------------------------------------------------------


class NssapLoginRequest(BaseModel):
    username: str
    password: str


class NssapRegisterRequest(BaseModel):
    fullName: str
    username: str
    email: str
    mobile: str
    password: str
    confirmPassword: str | None = None
    acceptedTerms: bool = True


def _extract_nssap_token(request: Request) -> str | None:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("nssap_session")


@router.get("/nssap/me")
def nssap_me_endpoint(request: Request) -> dict[str, Any]:
    tok = _extract_nssap_token(request)
    student = profile_store.get_nssap_portal_session_student(tok)
    if student is None:
        return {"authenticated": False, "student": None}
    return {"authenticated": True, "student": student}


@router.post("/nssap/login")
def nssap_login_endpoint(payload: NssapLoginRequest) -> dict[str, Any]:
    res = profile_store.login_nssap_portal_account(
        username=payload.username,
        password=payload.password,
    )
    if not res.get("success"):
        raise HTTPException(status_code=401, detail=res.get("error") or "Invalid credentials.")
    return res


@router.post("/nssap/register")
def nssap_register_endpoint(payload: NssapRegisterRequest) -> dict[str, Any]:
    res = profile_store.register_nssap_portal_account(
        full_name=payload.fullName,
        username=payload.username,
        email=payload.email,
        mobile=payload.mobile,
        password=payload.password,
        confirm_password=payload.confirmPassword,
        accepted_terms=payload.acceptedTerms,
    )
    if not res.get("success"):
        return {"success": False, "errors": res.get("errors") or {}}
    return res


@router.post("/nssap/logout")
def nssap_logout_endpoint(request: Request) -> dict[str, Any]:
    profile_store.logout_nssap_portal_session(_extract_nssap_token(request))
    return {"success": True}
