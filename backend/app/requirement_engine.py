"""Application Requirement Engine for scheme-specific profile matching."""

from __future__ import annotations

from typing import Any

_SCHEME_DEFINITIONS: dict[str, dict[str, Any]] = {
    "ssp": {
        "scheme": "ssp",
        "scheme_name": "Karnataka SSP Post-Matric Scholarship (Demonstration Schema)",
        "portal_mode": "controlled_demonstration",
        "requirements": [
            {
                "field": "applicant.full_name",
                "draft_key": "name",
                "label": "Full Name",
                "required": True,
                "source_preference": "verified_profile",
            },
            {
                "field": "applicant.date_of_birth",
                "draft_key": "dob",
                "label": "Date of Birth",
                "required": True,
                "source_preference": "verified_profile",
            },
            {
                "field": "applicant.gender",
                "draft_key": "gender",
                "label": "Gender",
                "required": True,
                "source_preference": "verified_profile_or_user",
            },
            {
                "field": "applicant.address",
                "draft_key": "address",
                "label": "Residential Address",
                "required": True,
                "source_preference": "verified_profile_or_user",
            },
            {
                "field": "application.study_mode",
                "draft_key": "study_mode",
                "label": "Study Mode",
                "required": True,
                "source_preference": "user",
            },
            {
                "field": "applicant.mother_name",
                "draft_key": "mother_name",
                "label": "Mother's Name",
                "required": False,
                "source_preference": "verified_profile",
            },
            {
                "field": "applicant.father_name",
                "draft_key": "father_name",
                "label": "Father's Name",
                "required": False,
                "source_preference": "verified_profile",
            },
            {
                "field": "documents.supporting_document",
                "draft_key": "supporting_document",
                "label": "Supporting Document",
                "required": False,
                "source_preference": "verified_document",
            },
        ],
    },
}


def evaluate_requirements(
    *,
    scheme: str,
    profile_summary: dict[str, Any],
    portal_fields: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Classify each scheme requirement against the user's stored profile."""
    spec = _SCHEME_DEFINITIONS.get(scheme.lower(), _SCHEME_DEFINITIONS["ssp"])
    stored_fields = profile_summary.get("fields") or {}
    conflicts = set(profile_summary.get("conflicts") or [])
    documents = profile_summary.get("documents") or []

    portal_labels = {
        str(f.get("label") or "").casefold()
        for f in (portal_fields or [])
        if isinstance(f, dict)
    }

    evaluated: list[dict[str, Any]] = []
    missing_mandatory: list[str] = []
    conflicting_fields: list[str] = []

    for req in spec["requirements"]:
        draft_key = req["draft_key"]
        required = bool(req["required"])

        if draft_key == "supporting_document":
            status = "available_verified" if documents else ("missing" if required else "not_applicable")
            evaluated.append({**req, "status": status})
            continue

        if portal_fields is not None and not required and req["label"].casefold() not in portal_labels:
            if draft_key not in stored_fields:
                evaluated.append({**req, "status": "not_applicable"})
                continue

        meta = stored_fields.get(draft_key) or (
            stored_fields.get("full_name") if draft_key == "name" else None
        )
        if draft_key in conflicts or (draft_key == "name" and "full_name" in conflicts):
            status = "conflicting"
            conflicting_fields.append(draft_key)
        elif isinstance(meta, dict):
            val = str(meta.get("value") or "").strip()
            if not val:
                status = "invalid"
                if required:
                    missing_mandatory.append(draft_key)
            elif meta.get("verified"):
                status = "available_verified"
            else:
                status = "available_unverified"
                if required:
                    missing_mandatory.append(draft_key)
        else:
            status = "missing" if required else "not_applicable"
            if required:
                missing_mandatory.append(draft_key)

        evaluated.append({**req, "status": status})

    return {
        "scheme": spec["scheme"],
        "scheme_name": spec["scheme_name"],
        "portal_mode": spec["portal_mode"],
        "requirements": evaluated,
        "missing_mandatory": missing_mandatory,
        "conflicting_fields": conflicting_fields,
    }
