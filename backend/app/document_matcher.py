"""Phase 2E: Intelligent matching of user-vault documents to live portal upload slots."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Mapping, Sequence


_TENTH_PATTERN = re.compile(
    r"(?:\b(?:10th|tenth|ssc|sslc|matric|class\s*10|class\s*x|x\s*marksheet)\b|10th_marksheet|tenthmarksheet)",
    re.IGNORECASE,
)
_TWELFTH_PATTERN = re.compile(
    r"(?:\b(?:12th|twelfth|hsc|puc|intermediate|class\s*12|class\s*xii|xii\s*marksheet)\b|12th_marksheet|twelfthmarksheet)",
    re.IGNORECASE,
)

_SLOT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "photograph": ("photograph", "passport photo", "student photo", "photo", "portrait"),
    "signature": ("signature", "sign"),
    "tenthMarksheet": ("10th", "tenth", "sslc", "ssc", "matric", "class 10"),
    "twelfthMarksheet": ("12th", "twelfth", "hsc", "puc", "intermediate", "class 12"),
    "incomeCertificate": ("income certificate", "income_certificate", "income"),
    "casteCertificate": ("caste certificate", "caste_certificate", "community certificate", "caste", "ews"),
    "domicileCertificate": ("domicile", "residence certificate", "nativity"),
    "bonafideCertificate": ("bonafide", "study certificate", "enrollment certificate"),
    "collegeIdCard": ("college id", "college_id", "student id", "student_id", "id card", "identity card"),
    "bankPassbook": ("bank passbook", "passbook", "bank_passbook"),
    "disabilityCertificate": ("disability", "udid", "pwd certificate", "handicap"),
}


@dataclass(frozen=True)
class MatchedDocumentUpload:
    slot_key: str
    selector: str
    label: str
    document_id: str
    filename: str
    file_path: str


@dataclass(frozen=True)
class MissingDocumentSlot:
    slot_key: str
    label: str
    required: bool
    conditional_note: str | None = None
    reason: str = "missing"


@dataclass(frozen=True)
class AmbiguousDocumentSlot:
    slot_key: str
    label: str
    candidate_document_ids: tuple[str, ...]
    candidate_filenames: tuple[str, ...]
    prompt: str


@dataclass
class DocumentMatchPlan:
    matched: list[MatchedDocumentUpload] = field(default_factory=list)
    missing: list[MissingDocumentSlot] = field(default_factory=list)
    ambiguous: list[AmbiguousDocumentSlot] = field(default_factory=list)
    skipped_conditional: list[str] = field(default_factory=list)


def _doc_searchable_text(doc: Mapping[str, Any]) -> str:
    fields = doc.get("fields") or {}
    if not isinstance(fields, Mapping):
        fields = {}
    safe_field_parts = [
        str(fields.get("course_class") or ""),
        str(fields.get("exam_level") or ""),
        str(fields.get("academic_level") or ""),
        str(fields.get("board_university") or ""),
        str(fields.get("certificate_type") or ""),
    ]
    raw = " ".join(
        [
            str(doc.get("document_type") or ""),
            str(doc.get("category") or ""),
            str(doc.get("filename") or ""),
            *safe_field_parts,
        ]
    ).casefold()
    return re.sub(r"[_\-]+", " ", raw)


def classify_vault_document_slot(doc: Mapping[str, Any]) -> tuple[str | None, bool]:
    """
    Map a vault document to a canonical NSSAP slot key.

    Returns (slot_key, is_ambiguous).
    Strictly separates Class 10 and Class 12 marksheets so they are never confused.
    """
    text = _doc_searchable_text(doc)
    doc_type = str(doc.get("document_type") or "").strip().casefold()

    # Strict 10th vs 12th disambiguation
    is_tenth = bool(_TENTH_PATTERN.search(text))
    is_twelfth = bool(_TWELFTH_PATTERN.search(text))
    if is_tenth and not is_twelfth:
        return "tenthMarksheet", False
    if is_twelfth and not is_tenth:
        return "twelfthMarksheet", False
    if "marksheet" in text or "mark_sheet" in text or "marks" in doc_type:
        return None, True

    # Restricted bank passbook pathway: must explicitly indicate passbook
    if any(kw in text for kw in _SLOT_KEYWORDS["bankPassbook"]):
        return "bankPassbook", False

    for slot_key in (
        "photograph",
        "signature",
        "incomeCertificate",
        "casteCertificate",
        "domicileCertificate",
        "bonafideCertificate",
        "collegeIdCard",
        "disabilityCertificate",
    ):
        if any(kw in text for kw in _SLOT_KEYWORDS[slot_key]):
            return slot_key, False

    return None, False


def is_slot_required(
    slot_key: str,
    *,
    dom_required: bool,
    session_values: Mapping[str, Any],
) -> bool:
    """Evaluate required + conditional rules for NSSAP Section I slots."""
    if slot_key == "casteCertificate":
        cat = str(session_values.get("category") or "").strip().casefold()
        if not cat:
            return dom_required
        return cat != "general"
    if slot_key == "disabilityCertificate":
        dis = str(session_values.get("disabilityStatus") or "").strip().casefold()
        if not dis:
            return dom_required
        return dis in ("yes", "true", "1")
    return dom_required


def _extension_allowed(filename: str, accept: str) -> bool:
    if not accept or not accept.strip():
        return True
    allowed = [e.strip().casefold() for e in accept.split(",") if e.strip()]
    if not allowed:
        return True
    low = filename.casefold()
    return any(low.endswith(ext) for ext in allowed)


def match_documents_to_slots(
    *,
    slots: Sequence[Mapping[str, Any]],
    documents: Sequence[Mapping[str, Any]],
    file_path_resolver: Any,
    session_values: Mapping[str, Any],
) -> DocumentMatchPlan:
    """Match user-owned vault documents to live portal document upload slots."""
    plan = DocumentMatchPlan()

    # Pre-classify vault docs once
    classified: list[tuple[Mapping[str, Any], str | None, bool]] = []
    for doc in documents:
        slot, ambiguous = classify_vault_document_slot(doc)
        classified.append((doc, slot, ambiguous))

    for slot in slots:
        slot_key = str(slot.get("slot_key") or "").strip()
        selector = str(slot.get("selector") or f"#doc_upload_{slot_key}").strip()
        label = str(slot.get("label") or slot_key).strip()
        accept = str(slot.get("accept") or ".pdf,.jpg,.jpeg,.png")
        max_size_kb = int(slot.get("max_size_kb") or 2048)
        dom_required = bool(slot.get("required", True))
        conditional_note = slot.get("conditional_note")
        already_attached = bool(slot.get("attached"))

        if already_attached:
            continue

        req = is_slot_required(
            slot_key,
            dom_required=dom_required,
            session_values=session_values,
        )
        if not req:
            plan.skipped_conditional.append(slot_key)
            continue

        exact_candidates = [
            doc for (doc, c_slot, is_amb) in classified
            if c_slot == slot_key and not is_amb
        ]

        valid_candidates: list[tuple[Mapping[str, Any], Path]] = []
        for doc in exact_candidates:
            doc_id = str(doc.get("document_id") or "")
            fpath = file_path_resolver(doc_id) if doc_id else None
            if fpath is None or not Path(fpath).is_file():
                continue
            p = Path(fpath)
            convertible_image_pdf = (
                slot_key in {"photograph", "signature"}
                and p.suffix.casefold() == ".pdf"
                and any(ext in accept.casefold() for ext in (".jpg", ".jpeg", ".png"))
            )
            if not convertible_image_pdf:
                if not _extension_allowed(p.name, accept):
                    continue
                if p.stat().st_size > max_size_kb * 1024:
                    continue
            valid_candidates.append((doc, p))

        if len(valid_candidates) == 1:
            doc, p = valid_candidates[0]
            plan.matched.append(
                MatchedDocumentUpload(
                    slot_key=slot_key,
                    selector=selector,
                    label=label,
                    document_id=str(doc["document_id"]),
                    filename=p.name,
                    file_path=str(p),
                )
            )
            continue

        if len(valid_candidates) > 1:
            plan.ambiguous.append(
                AmbiguousDocumentSlot(
                    slot_key=slot_key,
                    label=label,
                    candidate_document_ids=tuple(str(d["document_id"]) for d, _ in valid_candidates),
                    candidate_filenames=tuple(p.name for _, p in valid_candidates),
                    prompt=f"I found multiple files for {label}. Which one should I attach?",
                )
            )
            continue

        # Check ambiguous generic marksheets if this is 10th or 12th marksheet
        if slot_key in ("tenthMarksheet", "twelfthMarksheet"):
            amb_marks = [
                doc for (doc, _, is_amb) in classified
                if is_amb and file_path_resolver(str(doc.get("document_id") or "")) is not None
            ]
            if amb_marks:
                plan.ambiguous.append(
                    AmbiguousDocumentSlot(
                        slot_key=slot_key,
                        label=label,
                        candidate_document_ids=tuple(str(d["document_id"]) for d in amb_marks),
                        candidate_filenames=tuple(str(d.get("filename") or d["document_id"]) for d in amb_marks),
                        prompt=f"Please confirm which marksheet belongs to {label}, or upload your {label}.",
                    )
                )
                continue

        plan.missing.append(
            MissingDocumentSlot(
                slot_key=slot_key,
                label=label,
                required=True,
                conditional_note=str(conditional_note) if conditional_note else None,
            )
        )

    return plan


def format_missing_document_question(slot: MissingDocumentSlot) -> str:
    clean_lbl = re.sub(r"^\d+\.\s*", "", slot.label).strip()
    if slot.conditional_note:
        return f"Please upload your {clean_lbl} ({slot.conditional_note})."
    return f"Please upload your {clean_lbl} so I can attach it to your application."
