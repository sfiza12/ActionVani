"""Candidate-information layer with source provenance, context isolation, and conflict detection.

Phase 2D: Keeps Class 10, Class 12, Current Education, Personal, Family, and
Address candidates strictly separated so fields like marks_obtained, roll_number,
father_name, or certificate issue_date never overwrite unrelated contexts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from app.profile_store import profile_store
from app.semantic_decomposer import (
    decompose_address as _semantic_decompose_address,
    derive_admission_year,
    normalize_course_year_to_semester,
)
from app.sensitive_data import is_sensitive_field_identifier


@dataclass(frozen=True)
class CandidateValue:
    canonical_field: str
    value: Any
    semantic_context: str
    source_type: str  # user_session_answer | verified_document | verified_profile | unverified_ocr
    verified: bool
    source_document_id: str | None = None
    document_type: str | None = None
    confidence: float | None = None
    user_corrected: bool = False
    academic_level: str | None = None
    sensitive: bool = False


@dataclass
class CandidateResolutionResult:
    resolved_values: dict[str, Any] = field(default_factory=dict)
    candidates: list[CandidateValue] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    unverified_candidates: list[dict[str, Any]] = field(default_factory=list)


_INDIAN_STATES = (
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram",
    "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
    "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Delhi", "Jammu and Kashmir", "Ladakh", "Puducherry",
)


def detect_academic_level(doc: dict[str, Any]) -> str | None:
    """Classify an academic/education document as class_10, class_12, or current_education."""
    doc_type = str(doc.get("document_type") or "").casefold()
    category = str(doc.get("category") or "").casefold()
    filename = str(doc.get("filename") or "").casefold()
    extracted = doc.get("fields") or doc.get("extracted_fields") or {}
    course_class = ""
    board = ""
    if isinstance(extracted, dict):
        cc = extracted.get("course_class")
        course_class = str(cc.get("value") if isinstance(cc, dict) else cc or "").casefold()
        bu = extracted.get("board_university")
        board = str(bu.get("value") if isinstance(bu, dict) else bu or "").casefold()

    combined = f"{doc_type} {category} {filename} {course_class} {board}"

    if any(k in combined for k in ("10th", "class 10", "class_10", "sslc", "ssc", "matric", "kseeb", "secondary education examination")):
        return "class_10"
    if any(k in combined for k in ("12th", "class 12", "class_12", "puc", "hsc", "higher secondary", "senior secondary", "intermediate", "kseab", "examination and assessment")):
        return "class_12"
    if any(
        k in combined
        for k in (
            "bonafide", "college_id", "college id", "b.tech", "b.e", "b.sc",
            "b.com", "b.a", "bca", "mca", "m.sc", "semester", "degree", "diploma",
            "current_education", "university", "bachelor of",
        )
    ) or category in ("college_id", "bonafide") or doc_type in ("bonafide_certificate", "college_id"):
        return "current_education"
    return None


def section_to_context(section_title: str | None) -> str:
    low = str(section_title or "").casefold()
    if "personal" in low:
        return "personal"
    if "address" in low or "contact" in low:
        return "address"
    if "family" in low or "income" in low:
        return "family"
    if any(k in low for k in ("10th", "class 10", "class_10", "sslc")):
        return "class_10"
    if any(k in low for k in ("12th", "class 12", "class_12", "puc", "hsc")):
        return "class_12"
    if "current education" in low:
        return "current_education"
    if "scholarship" in low:
        return "scholarship"
    return "general"


def decompose_address(raw_address: str) -> dict[str, str]:
    """Conservatively extract unambiguous address parts without fabricating missing ones."""
    text = " ".join(str(raw_address or "").split())
    if not text:
        return {}
    out: dict[str, str] = {}
    if m := re.search(r"\b(\d{6})\b", text):
        out["commPinCode"] = m.group(1)
    low = text.casefold()
    for state in _INDIAN_STATES:
        if re.search(rf"\b{re.escape(state.casefold())}\b", low):
            out["commState"] = state
            break
    if m := re.match(r"^(?:#|No\.?\s*)?([A-Za-z0-9/\-]{1,12})\s*,\s*(.+)$", text):
        out["commHouseNumber"] = m.group(1).strip()
    return out


def _doc_field_value(extracted: dict[str, Any], key: str) -> tuple[str | None, float | None, bool]:
    meta = extracted.get(key)
    if meta is None:
        return None, None, False
    if isinstance(meta, dict):
        val = meta.get("value")
        conf = meta.get("confidence")
        ver = bool(meta.get("verified"))
        return (str(val).strip() if val is not None and str(val).strip() else None), conf, ver
def _normalize_canonical_date(raw_val: str) -> str:
    """Normalize DD/MM/YYYY, DD-MM-YYYY, YYYY-MM-DD, or '14 August 2006' to YYYY-MM-DD."""
    s = " ".join(str(raw_val or "").strip().split())
    if not s:
        return ""
    if m := re.fullmatch(r"(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})", s):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    if m := re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", s):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    months = {
        "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
        "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
        "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
        "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    }
    if m := re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+),?\s+(\d{4})", s):
        d, m_name, y = int(m.group(1)), m.group(2).casefold(), int(m.group(3))
        if m_name in months and 1 <= d <= 31:
            return f"{y:04d}-{months[m_name]:02d}-{d:02d}"
    return s


_FRIENDLY_FIELD_LABELS: dict[str, str] = {
    "dateOfBirth": "date of birth",
    "studentName": "student name",
    "gender": "gender",
    "fatherName": "father's name",
    "motherName": "mother's name",
    "category": "category",
    "annualFamilyIncome": "annual family income",
    "disabilityStatus": "disability status",
    "disabilityPercentage": "disability percentage",
}


def _doc_field_value_any(
    extracted: dict[str, Any], *keys: str
) -> tuple[str | None, float | None, bool]:
    for key in keys:
        val, conf, ver = _doc_field_value(extracted, key)
        if val:
            return val, conf, ver
    return None, None, False


def build_section_candidate_values(
    *,
    user_id: str | None,
    session_values: dict[str, Any],
    section_title: str | None,
    target_scheme: str = "ssp",
) -> CandidateResolutionResult:
    """
    Build context-isolated candidate values for the active NSSAP section.

    Priority:
      1. Explicit session_values (user answers / corrections in current session)
      2. Verified level-appropriate documents in ProfileStore
      3. Verified non-conflicting profile fields in ProfileStore
    Unverified OCR fields are never auto-filled.
    """
    result = CandidateResolutionResult()
    context = section_to_context(section_title)

    # 1. Session-supplied answers/corrections (highest priority for active session)
    for key, val in session_values.items():
        if val is None or (isinstance(val, str) and not val.strip()):
            continue
        if is_sensitive_field_identifier(key):
            continue
        result.resolved_values[key] = val
        result.candidates.append(
            CandidateValue(
                canonical_field=key,
                value=val,
                semantic_context=context,
                source_type="user_session_answer",
                verified=True,
                user_corrected=True,
            )
        )

    if not user_id:
        return result

    profile = profile_store.get_profile_for_scheme(user_id=user_id, scheme=target_scheme)
    docs = profile.get("documents", [])
    profile_fields = profile.get("fields", {})

    # 2. Level-isolated document extraction (only verified docs auto-fill)
    level_values: dict[str, tuple[Any, str, str]] = {}  # canonical_field -> (value, doc_id, filename)
    conflict_candidates: dict[str, list[dict[str, str]]] = {}
    for doc in docs:
        doc_id = str(doc.get("document_id") or "")
        doc_name = str(doc.get("filename") or doc_id)
        doc_type = str(doc.get("document_type") or "")
        doc_verified = bool(doc.get("verified"))
        extracted = doc.get("fields") or doc.get("extracted_fields") or {}
        if not isinstance(extracted, dict):
            continue
        acad_level = detect_academic_level(doc)

        def _consider(
            target_key: str,
            source_keys: str | tuple[str, ...],
            target_ctx: str,
        ) -> None:
            if target_ctx != context:
                return
            keys_tuple = (source_keys,) if isinstance(source_keys, str) else source_keys
            val, conf, f_ver = _doc_field_value_any(extracted, *keys_tuple)
            if not val or is_sensitive_field_identifier(target_key):
                return
            if target_key in ("dateOfBirth",):
                val = _normalize_canonical_date(val)
            elif target_key == "disabilityPercentage":
                digits = re.sub(r"\D", "", str(val))
                if not digits:
                    return
                val = digits
            is_verified = doc_verified or f_ver
            cand = CandidateValue(
                canonical_field=target_key,
                value=val,
                semantic_context=target_ctx,
                source_type="verified_document" if is_verified else "unverified_ocr",
                verified=is_verified,
                source_document_id=doc_id,
                document_type=doc_type,
                confidence=conf,
                academic_level=acad_level,
            )
            result.candidates.append(cand)
            if not is_verified:
                result.unverified_candidates.append(
                    {"field": target_key, "document_id": doc_id, "document_type": doc_type}
                )
                return
            if target_key in session_values and str(session_values.get(target_key) or "").strip():
                return
            if target_key in level_values:
                prev_val, prev_id, prev_name = level_values[target_key]
                same_val = str(prev_val).strip().casefold() == str(val).strip().casefold()
                if not same_val:
                    entries = conflict_candidates.setdefault(
                        target_key,
                        [{"value": str(prev_val), "source_document": prev_name, "document_id": prev_id}],
                    )
                    if not any(e["value"].casefold() == str(val).casefold() for e in entries):
                        entries.append({"value": str(val), "source_document": doc_name, "document_id": doc_id})
                    friendly = _FRIENDLY_FIELD_LABELS.get(target_key, target_key)
                    choices_desc = " or ".join(
                        f"{e['value']} (from {e['source_document']})" for e in entries
                    )
                    existing_conflict = next(
                        (c for c in result.conflicts if c.get("field") == target_key), None
                    )
                    msg = f"I found different values for your {friendly} in your verified documents: {choices_desc}. Which one is correct?"
                    if existing_conflict is not None:
                        existing_conflict["candidates"] = entries
                        existing_conflict["message"] = msg
                    else:
                        result.conflicts.append(
                            {
                                "field": target_key,
                                "context": target_ctx,
                                "candidates": entries,
                                "message": msg,
                            }
                        )
                    result.resolved_values.pop(target_key, None)
                    return
                return
            level_values[target_key] = (val, doc_id, doc_name)
            result.resolved_values.setdefault(target_key, val)

        if context == "class_10" and acad_level == "class_10":
            _consider("tenthBoardName", "board_university", "class_10")
            _consider("tenthRollNumber", ("roll_number", "registration_number"), "class_10")
            _consider("tenthMaxMarks", ("maximum_marks", "max_marks"), "class_10")
            _consider("tenthMarksObtained", ("marks_obtained", "total_marks"), "class_10")
            _consider("tenthYearOfPassing", "year_of_passing", "class_10")
            _consider("tenthSchoolName", ("school_name", "institution_name"), "class_10")
            _consider("tenthResultStatus", "result_status", "class_10")
        elif context == "class_12" and acad_level == "class_12":
            _consider("twelfthBoard", "board_university", "class_12")
            _consider("twelfthRollNumber", ("roll_number", "registration_number"), "class_12")
            _consider("twelfthMaxMarks", ("maximum_marks", "max_marks"), "class_12")
            _consider("twelfthMarksObtained", ("marks_obtained", "total_marks"), "class_12")
            _consider("twelfthYearOfPassing", "year_of_passing", "class_12")
            _consider("twelfthSchoolName", ("school_name", "institution_name"), "class_12")
            _consider("twelfthStream", "stream", "class_12")
            _consider("twelfthResultStatus", "result_status", "class_12")
        elif context == "current_education" and acad_level == "current_education":
            _consider("institutionName", ("college_name", "institution_name"), "current_education")
            _consider("courseName", ("course_class", "course_name"), "current_education")
            _consider("enrollmentNumber", ("enrollment_number", "registration_number", "roll_number"), "current_education")
            _consider("academicYear", "academic_year", "current_education")
            _consider("currentSemester", ("semester", "current_semester"), "current_education")
        elif context == "family":
            # Never confuse certificate issue_date with dob, or total income with individual income
            _consider("familyFatherName", "father_name", "family")
            _consider("familyMotherName", "mother_name", "family")
            _consider("totalAnnualFamilyIncome", "annual_income", "family")
            _consider("incomeCertificateNumber", "certificate_number", "family")
            _consider("issueDate", "date_of_issue", "family")
        elif context == "personal":
            _consider("studentName", ("full_name", "applicant_name"), "personal")
            _consider("dateOfBirth", ("dob", "date_of_birth"), "personal")
            _consider("gender", "gender", "personal")
            _consider("fatherName", "father_name", "personal")
            _consider("motherName", "mother_name", "personal")
            _consider("category", ("category", "caste_category"), "personal")
            _consider("casteCommunity", "caste_name", "personal")
            _consider("annualFamilyIncome", "annual_income", "personal")
            _consider("domicileState", "domicile_state", "personal")
            _consider("disabilityPercentage", "disability_percentage", "personal")
            if (
                doc_verified
                and (
                    doc_type == "disability_certificate"
                    or _doc_field_value_any(extracted, "disability_type", "disability_percentage")[0]
                )
            ):
                result.resolved_values.setdefault("disabilityStatus", "Yes")
        elif context == "address":
            _consider("contactEmail", "email", "address")
            _consider("contactMobile", "phone", "address")
            raw_addr, _, addr_ver = _doc_field_value(extracted, "address")
            if raw_addr and (doc_verified or addr_ver):
                for part_k, part_v in decompose_address(raw_addr).items():
                    result.resolved_values.setdefault(part_k, part_v)

    # 3. Verified profile fields (only for non-level-ambiguous fields; respect conflicts)
    if context in ("personal", "address", "family"):
        safe_profile_map = {
            "personal": {
                "full_name": "studentName",
                "dob": "dateOfBirth",
                "gender": "gender",
                "father_name": "fatherName",
                "mother_name": "motherName",
                "category": "category",
                "annual_income": "annualFamilyIncome",
            },
            "address": {
                "email": "contactEmail",
                "phone": "contactMobile",
                "pincode": "commPinCode",
            },
            "family": {
                "father_name": "familyFatherName",
                "mother_name": "familyMotherName",
                "annual_income": "totalAnnualFamilyIncome",
                "certificate_number": "incomeCertificateNumber",
                "date_of_issue": "issueDate",
            },
        }
        for pkey, target_key in safe_profile_map.get(context, {}).items():
            meta = profile_fields.get(pkey)
            if not isinstance(meta, dict):
                continue
            if meta.get("conflict"):
                result.conflicts.append(
                    {
                        "field": target_key,
                        "context": context,
                        "message": f"Profile conflict on {pkey}. Please confirm the correct value.",
                    }
                )
                continue
            if not meta.get("verified"):
                continue
            val = str(meta.get("value") or "").strip()
            if val and not is_sensitive_field_identifier(target_key):
                result.resolved_values.setdefault(target_key, val)

        if context == "address":
            addr_meta = profile_fields.get("address")
            if isinstance(addr_meta, dict) and addr_meta.get("verified") and not addr_meta.get("conflict"):
                name_meta = profile_fields.get("full_name")
                applicant_name = str(name_meta.get("value") or "") if isinstance(name_meta, dict) else None
                parts = _semantic_decompose_address(
                    str(addr_meta.get("value") or ""),
                    applicant_name=applicant_name,
                )
                addr_target_map = {
                    "house_number": ("commHouseNumber", "house_number"),
                    "street": ("commStreet", "street"),
                    "city": ("commVillageCity", "city"),
                    "district": ("commDistrict", "district"),
                    "state": ("commState", "state"),
                    "pin_code": ("commPinCode", "pin_code"),
                }
                for sk, (nssap_k, gen_k) in addr_target_map.items():
                    if parts.get(sk):
                        result.resolved_values.setdefault(nssap_k, parts[sk])
                        result.resolved_values.setdefault(gen_k, parts[sk])
                # Also supply email from authenticated user record if available
                with profile_store._connect() as conn:
                    urow = conn.execute(
                        "SELECT email FROM users WHERE user_id = ?",
                        (user_id,),
                    ).fetchone()
                    if urow and urow["email"]:
                        result.resolved_values.setdefault("contactEmail", str(urow["email"]))

        if context == "family":
            for src_k, dst_k in (
                ("father_name", "familyFatherName"),
                ("mother_name", "familyMotherName"),
                ("annual_income", "totalAnnualFamilyIncome"),
                ("certificate_number", "incomeCertificateNumber"),
                ("issuing_authority", "issuingAuthority"),
                ("date_of_issue", "issueDate"),
            ):
                m = profile_fields.get(src_k)
                if isinstance(m, dict) and m.get("verified") and not m.get("conflict") and m.get("value"):
                    val = str(m["value"]).strip()
                    if src_k == "date_of_issue":
                        val = _normalize_canonical_date(val) or val
                    result.resolved_values.setdefault(dst_k, val)

    if context == "current_education":
        # Only populate semester and admission year from explicitly supported fields
        # (never infer Semester 1 from "Ist Year" or admissionYear from "2024-2025").
        sem_meta = (
            profile_fields.get("current_semester")
            or profile_fields.get("semester")
            or profile_fields.get("current_education_semester")
        )
        if isinstance(sem_meta, dict) and sem_meta.get("verified") and not sem_meta.get("conflict") and sem_meta.get("value"):
            result.resolved_values.setdefault("currentSemester", str(sem_meta["value"]).strip())
        adm_meta = (
            profile_fields.get("admission_year")
            or profile_fields.get("year_of_admission")
            or profile_fields.get("current_education_admission_year")
        )
        if isinstance(adm_meta, dict) and adm_meta.get("verified") and not adm_meta.get("conflict") and adm_meta.get("value"):
            result.resolved_values.setdefault("admissionYear", str(adm_meta["value"]).strip())
        # Derive institution state/district from verified address if not explicitly set
        addr_meta = profile_fields.get("address")
        if isinstance(addr_meta, dict) and addr_meta.get("verified") and addr_meta.get("value"):
            parts = _semantic_decompose_address(str(addr_meta["value"]))
            if parts.get("state"):
                result.resolved_values.setdefault("institutionState", parts["state"])
            if parts.get("city"):
                result.resolved_values.setdefault("institutionDistrict", parts["city"])

    return result
