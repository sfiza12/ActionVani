"""
ActionVani – Form-Field Identity Resolution & Cross-Attribute Collision Detection.

Stage A Implementation for Member 4 (AI Processing).

Core Responsibilities:
    1. Semantic Identity Resolution: Evaluates HTML id, name, and label strictly
       independently. Never uses majority voting. Disagreements between recognized
       attributes produce SemanticIdentity.CONFLICT or UNKNOWN. Multiple matches
       within a single attribute produce SemanticIdentity.CONFLICT.
    2. Global Cross-Attribute Collision Detection: Ensures an authentic attribute
       is never selected if its normalized form collides with any attribute of any
       other candidate across the form.
    3. Field Identity Preservation: Retains ONLY authentic, globally unique HTML
       id or name attributes as target_field and field_id. Preserves priority: id
       first, then name. Never substitutes human-readable labels for DOM identifiers.
       Preserves Playwright selectors separately without fabrication.
    4. Unsupported Control Interception: Routes unsupported or invalid control
       types to manual_handling without automated mapping.
"""

from dataclasses import dataclass
from enum import Enum
import re
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from backend.ai.common.schemas import (
    FieldMappingStatus,
    FormFieldCandidate,
    SUPPORTED_FORM_FILLER_TYPES,
    UNSUPPORTED_FORM_FILLER_TYPES,
)


class SemanticIdentity(str, Enum):
    """
    Granular, non-overlapping semantic identities for form fields and citizen profile attributes.
    """

    # Distinct Person Names
    APPLICANT_NAME = "APPLICANT_NAME"
    FATHER_NAME = "FATHER_NAME"
    MOTHER_NAME = "MOTHER_NAME"
    GUARDIAN_NAME = "GUARDIAN_NAME"

    # Distinct Geographic Addresses
    PERMANENT_ADDRESS = "PERMANENT_ADDRESS"
    CURRENT_ADDRESS = "CURRENT_ADDRESS"

    # Distinct Financial Scopes
    PERSONAL_INCOME = "PERSONAL_INCOME"
    FAMILY_INCOME = "FAMILY_INCOME"

    # Distinct Temporal Dates
    DATE_OF_BIRTH = "DATE_OF_BIRTH"
    APPLICATION_DATE = "APPLICATION_DATE"

    # Distinct Contacts
    PRIMARY_MOBILE = "PRIMARY_MOBILE"
    ALTERNATE_MOBILE = "ALTERNATE_MOBILE"
    EMAIL_ADDRESS = "EMAIL_ADDRESS"

    # Sensitive National & Financial Identifiers
    AADHAAR_NUMBER = "AADHAAR_NUMBER"
    BANK_ACCOUNT_NUMBER = "BANK_ACCOUNT_NUMBER"
    IFSC_CODE = "IFSC_CODE"
    PAN_NUMBER = "PAN_NUMBER"

    # Demographics
    GENDER = "GENDER"
    CASTE_CATEGORY = "CASTE_CATEGORY"

    # Commentary & Free Text
    COMMENTARY_FREE_TEXT = "COMMENTARY_FREE_TEXT"

    # Conflict & Unrecognized States
    CONFLICT = "CONFLICT"
    UNKNOWN = "UNKNOWN"


# Regex to detect auto-generated dynamic IDs (ASP.NET, Angular, React GUIDs, etc.)
DYNAMIC_ID_PATTERN = re.compile(
    r"(ctl\d+[\$_]|contentplaceholder|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}\b|ext-gen\d+|ember\d+)",
    re.IGNORECASE,
)

# Curated regex rules mapping individual attribute text to semantic identities.
# Specific compound roles (e.g. Father, Mother, Alternate Mobile, Family Income)
# are ordered before generic roles (e.g. Applicant, Primary Mobile, Personal Income).
IDENTITY_TOKEN_RULES: Dict[SemanticIdentity, re.Pattern] = {
    SemanticIdentity.FATHER_NAME: re.compile(
        r"(father[\s_-]?name|father[\s_-]?full[\s_-]?name|father[\s_-]?guardian[\s_-]?name|ತಂದೆಯ[\s_-]?ಹೆಸರು|पिता[\s_-]?का[\s_-]?नाम|thande[\s_-]?hesaru|thandeya[\s_-]?hesaru)",
        re.IGNORECASE,
    ),
    SemanticIdentity.MOTHER_NAME: re.compile(
        r"(mother[\s_-]?name|mother[\s_-]?full[\s_-]?name|ತಾಯಿಯ[\s_-]?ಹೆಸರು|माता[\s_-]?का[\s_-]?नाम|thayi[\s_-]?hesaru|thayiya[\s_-]?hesaru)",
        re.IGNORECASE,
    ),
    SemanticIdentity.GUARDIAN_NAME: re.compile(
        r"(guardian[\s_-]?name|guardian[\s_-]?full[\s_-]?name)",
        re.IGNORECASE,
    ),
    SemanticIdentity.APPLICANT_NAME: re.compile(
        r"(applicant[\s_-]?name|candidate[\s_-]?name|student[\s_-]?name|full[\s_-]?name|citizen[\s_-]?name|your[\s_-]?name|ಅರ್ಜಿದಾರರ[\s_-]?ಹೆಸರು|nimma[\s_-]?hesaru|arjidarara[\s_-]?hesaru|(?<!ತಂದೆಯ\s)(?<!ತಾಯಿಯ\s)(?<!\S)ಹೆಸರು(?!\S)|(?<!thande[\s_-])(?<!thandeya[\s_-])(?<!thayi[\s_-])(?<!thayiya[\s_-])\bhesaru\b)",
        re.IGNORECASE,
    ),
    SemanticIdentity.PERMANENT_ADDRESS: re.compile(
        r"(permanent[\s_-]?addr|perm[\s_-]?address|permanent[\s_-]?residence|ಖಾಯಂ[\s_-]?ವಿಳಾಸ|ಸ್ಥಿರ[\s_-]?ವಿಳಾಸ|khayam[\s_-]?vilasa|sthira[\s_-]?vilasa)",
        re.IGNORECASE,
    ),
    SemanticIdentity.CURRENT_ADDRESS: re.compile(
        r"(current[\s_-]?addr|present[\s_-]?addr|communication[\s_-]?addr|postal[\s_-]?addr|residence[\s_-]?addr|ತಾತ್ಕಾಲಿಕ[\s_-]?ವಿಳಾಸ)",
        re.IGNORECASE,
    ),
    SemanticIdentity.FAMILY_INCOME: re.compile(
        r"(family[\s_-]?inc|annual[\s_-]?inc|household[\s_-]?inc|family[\s_-]?income|annual[\s_-]?income|total[\s_-]?family[\s_-]?income|ಕುಟುಂಬದ[\s_-]?ಆದಾಯ|वार्षिक[\s_-]?आय)",
        re.IGNORECASE,
    ),
    SemanticIdentity.PERSONAL_INCOME: re.compile(
        r"(personal[\s_-]?inc|applicant[\s_-]?inc|own[\s_-]?income|individual[\s_-]?income|personal[\s_-]?income|applicant[\s_-]?income)",
        re.IGNORECASE,
    ),
    SemanticIdentity.DATE_OF_BIRTH: re.compile(
        r"(\bdob\b|birth[\s_-]?date|date[\s_-]?of[\s_-]?birth|ಹುಟ್ಟಿದ[\s_-]?ದಿನಾಂಕ|जन्म[\s_-]?तिथि)",
        re.IGNORECASE,
    ),
    SemanticIdentity.APPLICATION_DATE: re.compile(
        r"(app[\s_-]?date|application[\s_-]?date|submission[\s_-]?date|applied[\s_-]?on)",
        re.IGNORECASE,
    ),
    SemanticIdentity.ALTERNATE_MOBILE: re.compile(
        r"(alt[\s_-]?mobile|alternate[\s_-]?phone|parent[\s_-]?mobile|guardian[\s_-]?mobile|emergency[\s_-]?contact|alternate[\s_-]?mobile)",
        re.IGNORECASE,
    ),
    SemanticIdentity.PRIMARY_MOBILE: re.compile(
        r"(primary[\s_-]?mobile|applicant[\s_-]?mobile|student[\s_-]?mobile|mobile[\s_-]?no|mobile[\s_-]?number|\bphone\b|\bcell\b|ಮೊಬೈಲ್)",
        re.IGNORECASE,
    ),
    SemanticIdentity.EMAIL_ADDRESS: re.compile(
        r"(email|email[\s_-]?id|e[\s_-]?mail)",
        re.IGNORECASE,
    ),
    SemanticIdentity.AADHAAR_NUMBER: re.compile(
        r"(aadhaar|\buid\b|aadhar|uidai|ಆಧಾರ್|आधार)",
        re.IGNORECASE,
    ),
    SemanticIdentity.BANK_ACCOUNT_NUMBER: re.compile(
        r"(bank[\s_-]?acc|account[\s_-]?no|acc[\s_-]?num|bank[\s_-]?account|ಖಾತೆ[\s_-]?ಸಂಖ್ಯೆ)",
        re.IGNORECASE,
    ),
    SemanticIdentity.IFSC_CODE: re.compile(
        r"(ifsc|ifsc[\s_-]?code|branch[\s_-]?code)",
        re.IGNORECASE,
    ),
    SemanticIdentity.PAN_NUMBER: re.compile(
        r"(\bpan\b|pan[\s_-]?no|pan[\s_-]?card)",
        re.IGNORECASE,
    ),
    SemanticIdentity.GENDER: re.compile(
        r"(gender|\bsex\b|ಲಿಂಗ|लिंग)",
        re.IGNORECASE,
    ),
    SemanticIdentity.CASTE_CATEGORY: re.compile(
        r"(caste|category|social[\s_-]?status|ಮೀಸಲಾತಿ|ವರ್ಗ|जाति)",
        re.IGNORECASE,
    ),
    # Conservative commentary patterns: avoids generic words like 'details', 'description', 'notes'
    SemanticIdentity.COMMENTARY_FREE_TEXT: re.compile(
        r"(comment|feedback|remarks|grievance|complaint|suggestion|additional[\s_-]?info|user[\s_-]?notes|free[\s_-]?text)",
        re.IGNORECASE,
    ),
}


def normalize_slug(text: Optional[str]) -> str:
    """
    Normalize text into lowercase alphanumeric tokens separated by underscores.
    Returns empty string if input contains no alphanumeric characters.
    """
    if not text:
        return ""
    cleaned = re.sub(r"[^\w\s-]", "", text.strip().lower())
    return re.sub(r"[\s-]+", "_", cleaned).strip("_")


def classify_attribute_semantic_identity(text: Optional[str]) -> Optional[SemanticIdentity]:
    """
    Evaluates a single attribute string independently against tokenized patterns.
    Returns None if text is empty, whitespace-only, or unrecognized.
    Returns SemanticIdentity.CONFLICT if the attribute text matches multiple
    distinct semantic identities (e.g. 'applicant_father_name').
    """
    if not text or not text.strip():
        return None
    cleaned = text.strip()

    matches: List[SemanticIdentity] = []
    for identity, pattern in IDENTITY_TOKEN_RULES.items():
        if pattern.search(cleaned):
            matches.append(identity)

    if not matches:
        return None

    unique_matches = set(matches)
    if len(unique_matches) > 1:
        # Attribute text contains multiple conflicting semantic patterns
        return SemanticIdentity.CONFLICT

    return matches[0]


def resolve_candidate_semantic_identity(
    candidate: FormFieldCandidate,
) -> Tuple[SemanticIdentity, str]:
    """
    Evaluates id, name, and label strictly independently.

    Rules:
      1. Evaluates id, name, and label independently without early overrides.
      2. If any attribute text internally matches multiple conflicting identities,
         SemanticIdentity.CONFLICT is returned.
      3. If recognized attributes disagree, SemanticIdentity.CONFLICT is returned
         (zero majority voting).
      4. Actual textarea controls without conflicting attributes are classified as
         COMMENTARY_FREE_TEXT.
      5. If all recognized attributes agree, that semantic identity is returned.
      6. If no attributes are recognized, SemanticIdentity.UNKNOWN is returned.
    """
    c_type = (candidate.type or "").strip().lower()
    c_id = candidate.id.strip() if candidate.id and candidate.id.strip() else None
    c_name = candidate.name.strip() if candidate.name and candidate.name.strip() else None
    c_label = candidate.label.strip() if candidate.label and candidate.label.strip() else None

    # Step 1: Evaluate id, name, and label independently
    id_id = classify_attribute_semantic_identity(c_id)
    name_id = classify_attribute_semantic_identity(c_name)
    label_id = classify_attribute_semantic_identity(c_label)

    recognized_map: Dict[str, SemanticIdentity] = {}
    if id_id:
        recognized_map["id"] = id_id
    if name_id:
        recognized_map["name"] = name_id
    if label_id:
        recognized_map["label"] = label_id

    # Step 2: Check if any individual attribute matched multiple conflicting identities
    for attr, ident in recognized_map.items():
        if ident == SemanticIdentity.CONFLICT:
            return (
                SemanticIdentity.CONFLICT,
                f"Attribute '{attr}' matches multiple conflicting semantic identities. Automatic mapping prohibited.",
            )

    # Step 3: Check for cross-attribute disagreement
    unique_identities = set(recognized_map.values())
    if len(unique_identities) > 1:
        details = ", ".join(f"{attr}='{ident.value}'" for attr, ident in recognized_map.items())
        return (
            SemanticIdentity.CONFLICT,
            f"Cross-attribute semantic conflict detected: {details}. Automatic mapping prohibited.",
        )

    # Step 4: For textarea controls, if no semantic identity was recognized, classify as free-text commentary.
    if c_type == "textarea" and not recognized_map:
        return (
            SemanticIdentity.COMMENTARY_FREE_TEXT,
            "Textarea control without recognized structured identity classified as free-text commentary.",
        )

    # Step 5: Unanimous agreement across all recognized attributes
    if len(unique_identities) == 1:
        agreed_identity = next(iter(unique_identities))
        sources = "+".join(recognized_map.keys())
        return (
            agreed_identity,
            f"Consistently identified as '{agreed_identity.value}' via {sources}.",
        )

    # Step 6: No recognized attributes
    return (
        SemanticIdentity.UNKNOWN,
        "No recognized semantic pattern found across id, name, or label.",
    )


@dataclass(frozen=True)
class ResolvedFieldIdentity:
    """
    Preserved identity representation for a single DOM field candidate.
    """

    candidate: FormFieldCandidate
    target_field: Optional[str]
    field_id: Optional[str]
    semantic_identity: SemanticIdentity
    status_override: Optional[FieldMappingStatus]
    is_supported_control: bool
    reasoning: str
    raw_id: Optional[str]
    raw_name: Optional[str]
    raw_label: Optional[str]
    selector: Optional[str]
    field_type: str

    def to_dict(self) -> Dict[str, Any]:
        """Convert resolution summary to a clean dictionary."""
        return {
            "target_field": self.target_field,
            "field_id": self.field_id,
            "semantic_identity": self.semantic_identity.value,
            "status_override": self.status_override.value if self.status_override else None,
            "is_supported_control": self.is_supported_control,
            "reasoning": self.reasoning,
            "raw_id": self.raw_id,
            "raw_name": self.raw_name,
            "raw_label": self.raw_label,
            "selector": self.selector,
            "field_type": self.field_type,
        }


def resolve_field_identities(
    candidates: List[Union[FormFieldCandidate, Dict[str, Any]]],
) -> List[ResolvedFieldIdentity]:
    """
    Performs global uniqueness-aware identity resolution across all candidate form fields.

    Key Guarantees:
      1. Uses ONLY authentic HTML 'id' or 'name' attributes as candidates for target_field
         and field_id. Priority: id first, then name.
      2. NEVER uses a human-readable label as a substitute for a DOM identifier.
      3. Rejects attributes that normalize to empty strings.
      4. Rejects attributes that collide cross-attribute against any other candidate's
         id, name, or label.
      5. Preserves original casing and characters in target_field / field_id.
      6. Preserves actual Playwright selector separately without fabricating selectors.
      7. Enforces identical uniqueness checks on supported and unsupported controls.
      8. Unsupported or unrecognized control types enter manual_handling.
      9. Semantic-conflict fields enter manual_handling. Their target_field and field_id
         retain the authentic identifier when it is globally unique, or are set to None
         when no safe unique id/name exists.
     10. Each candidate produces exactly ONE ResolvedFieldIdentity. The five decision
         branches are mutually exclusive, each followed by an explicit `continue`.
    """
    # Normalize inputs to FormFieldCandidate instances
    normalized_candidates: List[FormFieldCandidate] = []
    for item in candidates:
        if isinstance(item, FormFieldCandidate):
            normalized_candidates.append(item)
        elif isinstance(item, dict):
            normalized_candidates.append(FormFieldCandidate(**item))
        else:
            raise TypeError(f"Expected FormFieldCandidate or dict, got {type(item).__name__}")

    n = len(normalized_candidates)

    # -------------------------------------------------------------------------
    # STEP 1: Build per-candidate attribute sets for global collision check
    # -------------------------------------------------------------------------
    # candidate_slug_sets: contains normalized slugs of id, name, AND label
    # to prevent cross-attribute collisions across different fields.
    candidate_slug_sets: List[Set[str]] = []

    # candidate_raw_options: contains ONLY authentic 'id' and 'name' options.
    # Labels are strictly excluded from becoming target_field / field_id.
    candidate_raw_options: List[List[Tuple[str, str, str]]] = []

    for cand in normalized_candidates:
        slugs_for_this_cand: Set[str] = set()
        raw_options_for_this_cand: List[Tuple[str, str, str]] = []

        cid = cand.id.strip() if cand.id and cand.id.strip() else None
        cname = cand.name.strip() if cand.name and cand.name.strip() else None
        clabel = cand.label.strip() if cand.label and cand.label.strip() else None

        # Priority 1 Option: HTML ID attribute (dynamic IDs excluded from selection, but tracked)
        if cid:
            slug = normalize_slug(cid)
            if slug:
                slugs_for_this_cand.add(slug)
                if not DYNAMIC_ID_PATTERN.search(cid):
                    raw_options_for_this_cand.append((cid, slug, "id"))

        # Priority 2 Option: HTML Name attribute
        if cname:
            slug = normalize_slug(cname)
            if slug:
                slugs_for_this_cand.add(slug)
                raw_options_for_this_cand.append((cname, slug, "name"))

        # Label attribute: Tracked for global collision detection, but NEVER
        # added to raw_options_for_this_cand (labels are not DOM identifiers).
        if clabel:
            slug = normalize_slug(clabel)
            if slug:
                slugs_for_this_cand.add(slug)

        candidate_slug_sets.append(slugs_for_this_cand)
        candidate_raw_options.append(raw_options_for_this_cand)

    # -------------------------------------------------------------------------
    # STEP 2: Cross-Attribute Global Collision Verification
    # -------------------------------------------------------------------------
    chosen_authentic_identifiers: List[Optional[str]] = [None] * n

    for i in range(n):
        for raw_val, slug, source_type in candidate_raw_options[i]:
            # A slug is globally cross-attribute unique for candidate i iff
            # it does NOT appear in candidate_slug_sets[j] for any j != i.
            has_cross_collision = False
            for j in range(n):
                if i != j and slug in candidate_slug_sets[j]:
                    has_cross_collision = True
                    break

            if not has_cross_collision:
                chosen_authentic_identifiers[i] = raw_val
                break  # Accept highest-priority authentic identifier (id first, then name)

    # -------------------------------------------------------------------------
    # STEP 3: Semantic Identity Resolution & Status Determination
    # -------------------------------------------------------------------------
    results: List[ResolvedFieldIdentity] = []

    for i, cand in enumerate(normalized_candidates):
        # Determine field type: if type is omitted (None) assume 'text';
        # an explicit empty string indicates unknown/unrecognized and should be treated as unsupported.
        raw_type = "text" if cand.type is None else (cand.type).strip().lower()
        # an explicit empty string indicates unknown/unrecognized and should be treated as unsupported.

        is_supported = raw_type in SUPPORTED_FORM_FILLER_TYPES
        is_unsupported = raw_type in UNSUPPORTED_FORM_FILLER_TYPES

        # Semantic identity resolution
        sem_identity, sem_reasoning = resolve_candidate_semantic_identity(cand)

        chosen_id = chosen_authentic_identifiers[i]

        # ---- Mutually exclusive decision branches. Each appends exactly ONE
        #      ResolvedFieldIdentity and then `continue`s to the next candidate. ----

        # Case 1: Unsupported or unrecognised control type → manual handling
        if is_unsupported or not is_supported:
            results.append(
                ResolvedFieldIdentity(
                    candidate=cand,
                    target_field=chosen_id if chosen_id else None,
                    field_id=chosen_id if chosen_id else None,
                    semantic_identity=sem_identity,
                    status_override=FieldMappingStatus.MANUAL_HANDLING,
                    is_supported_control=False,
                    reasoning="Unsupported or unknown control type; routed to manual handling.",
                    raw_id=cand.id,
                    raw_name=cand.name,
                    raw_label=cand.label,
                    selector=cand.selector,
                    field_type=raw_type,
                )
            )
            continue

        # Case 2: Semantic conflict across candidate's own attributes → manual handling
        if sem_identity == SemanticIdentity.CONFLICT:
            results.append(
                ResolvedFieldIdentity(
                    candidate=cand,
                    target_field=chosen_id,
                    field_id=chosen_id,
                    semantic_identity=SemanticIdentity.CONFLICT,
                    status_override=FieldMappingStatus.MANUAL_HANDLING,
                    is_supported_control=True,
                    reasoning=f"{sem_reasoning} Flagged for manual handling to prevent incorrect mapping.",
                    raw_id=cand.id,
                    raw_name=cand.name,
                    raw_label=cand.label,
                    selector=cand.selector,
                    field_type=raw_type,
                )
            )
            continue

        # Case 3: Textarea with recognised structured identity (non-commentary) → manual handling
        if raw_type == "textarea" and sem_identity != SemanticIdentity.COMMENTARY_FREE_TEXT:
            results.append(
                ResolvedFieldIdentity(
                    candidate=cand,
                    target_field=chosen_id,
                    field_id=chosen_id,
                    semantic_identity=sem_identity,
                    status_override=FieldMappingStatus.MANUAL_HANDLING,
                    is_supported_control=True,
                    reasoning=(
                        f"Textarea control with structured identity '{sem_identity.value}' requires manual handling. {sem_reasoning}"
                    ),
                    raw_id=cand.id,
                    raw_name=cand.name,
                    raw_label=cand.label,
                    selector=cand.selector,
                    field_type=raw_type,
                )
            )
            continue

        # Case 4: Supported control with globally unique authentic identifier → normal mapping
        if chosen_id:
            results.append(
                ResolvedFieldIdentity(
                    candidate=cand,
                    target_field=chosen_id,
                    field_id=chosen_id,
                    semantic_identity=sem_identity,
                    status_override=None,  # Clean identity; eligible for downstream semantic mapping
                    reasoning=(
                        f"Established authentic unique identifier '{chosen_id}' (id first, then name). {sem_reasoning}"
                    ),
                    is_supported_control=True,
                    raw_id=cand.id,
                    raw_name=cand.name,
                    raw_label=cand.label,
                    selector=cand.selector,
                    field_type=raw_type,
                )
            )
            continue

        # Case 5: Supported control lacking safe/unique id or name → manual handling
        results.append(
            ResolvedFieldIdentity(
                candidate=cand,
                target_field=None,
                field_id=None,
                semantic_identity=sem_identity,
                status_override=FieldMappingStatus.MANUAL_HANDLING,
                is_supported_control=True,
                reasoning=(
                    "Field lacks a safe, authentic, and globally unique HTML id or name attribute. "
                    "Routed to manual_handling with target_field=None without substituting labels or fabricating identifiers."
                ),
                raw_id=cand.id,
                raw_name=cand.name,
                raw_label=cand.label,
                selector=cand.selector,
                field_type=raw_type,
            )
        )
        continue

    return results
