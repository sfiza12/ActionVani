"""
ActionVani – Form-Field Identity Resolution Tests.

Stage A Test Suite for Member 4 (AI Processing).

Verifies:
    1. A field with only a label receives no target_field or field_id (never substitutes label for DOM identifier).
    2. A colliding id correctly falls back to a unique authentic name.
    3. A unique label cannot rescue a field with no safe id or name.
    4. Commentary-like name vs sensitive label produces SemanticIdentity.CONFLICT and manual_handling.
    5. Generic words such as 'details' or 'description' do not automatically classify structured fields as commentary.
    6. Multiple semantic matches within one attribute produce SemanticIdentity.CONFLICT (no silent first match).
    7. Consistent attributes identifying the same person resolve cleanly.
    8. Conflicting applicant/father/guardian/income attributes produce SemanticIdentity.CONFLICT.
    9. Global cross-attribute collisions across candidates (id vs name, name vs label).
    10. Unsupported and unrecognized controls (radio, select-multiple, custom) are routed to manual_handling.
    11. Authentic casing and Playwright selectors are preserved separately without fabrication.
"""

import sys
from pathlib import Path

# Ensure repository root is on sys.path for direct pytest invocation
_REPO_ROOT = str(Path(__file__).resolve().parents[3])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import pytest

from backend.ai.common.schemas import (
    FieldMappingStatus,
    FormFieldCandidate,
    SUPPORTED_FORM_FILLER_TYPES,
    UNSUPPORTED_FORM_FILLER_TYPES,
)
from backend.ai.reasoning.identity import (
    SemanticIdentity,
    classify_attribute_semantic_identity,
    normalize_slug,
    resolve_candidate_semantic_identity,
    resolve_field_identities,
)


class TestSemanticIdentityResolution:
    """Tests for single-candidate semantic identity classification and conflict detection."""

    def test_consistent_attributes_same_person(self):
        """Attributes agreeing on father_name resolve cleanly to FATHER_NAME."""
        cand = FormFieldCandidate(
            id="txt_father",
            name="father_name",
            label="Father Name",
            type="text",
            selector="#txt_father",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.FATHER_NAME
        assert "Consistently identified" in reasoning

    def test_consistent_kannada_and_hindi_labels(self):
        """Kannada and Hindi localized labels resolve to expected identities."""
        cand_kn = FormFieldCandidate(
            id="cand_1",
            name="f_name",
            label="ತಂದೆಯ ಹೆಸರು",
            type="text",
            selector="#cand_1",
        )
        identity_kn, _ = resolve_candidate_semantic_identity(cand_kn)
        assert identity_kn == SemanticIdentity.FATHER_NAME

        cand_hi = FormFieldCandidate(
            id="cand_2",
            name="dob_hi",
            label="जन्म तिथि",
            type="text",
            selector="#cand_2",
        )
        identity_hi, _ = resolve_candidate_semantic_identity(cand_hi)
        assert identity_hi == SemanticIdentity.DATE_OF_BIRTH

    def test_conflicting_applicant_father_attributes(self):
        """id='father_name' with label='Applicant Name' triggers CONFLICT (no majority voting)."""
        cand = FormFieldCandidate(
            id="father_name",
            name="father_name",
            label="Applicant Name",
            type="text",
            selector="#father_name",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.CONFLICT
        assert "Cross-attribute semantic conflict detected" in reasoning

    def test_conflicting_applicant_guardian_mobile(self):
        """name='guardian_mobile' with label='Applicant Mobile' triggers CONFLICT."""
        cand = FormFieldCandidate(
            id="txt_mobile",
            name="guardian_mobile",
            label="Applicant Mobile",
            type="text",
            selector="#txt_mobile",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.CONFLICT

    def test_conflicting_personal_and_family_income(self):
        """id='family_income' with label='Personal Income' triggers CONFLICT."""
        cand = FormFieldCandidate(
            id="family_income",
            name="income_val",
            label="Personal Income",
            type="text",
            selector="#family_income",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.CONFLICT

    def test_commentary_name_vs_sensitive_label_produces_conflict(self):
        """Commentary-like name with sensitive label produces CONFLICT (never silently swallowed)."""
        cand = FormFieldCandidate(
            id="fld_1",
            name="user_feedback_comment",
            label="Bank Account Number",
            type="text",
            selector="#fld_1",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.CONFLICT
        assert "Cross-attribute semantic conflict detected" in reasoning

    def test_textarea_without_conflicts_classified_as_commentary(self):
        """Textarea control type without conflicting attributes resolves to COMMENTARY_FREE_TEXT."""
        cand = FormFieldCandidate(
            id="txt_comment_box",
            name="comments",
            label="Additional Feedback",
            type="textarea",
            selector="#txt_comment_box",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.COMMENTARY_FREE_TEXT
        # When all attributes unanimously match COMMENTARY_FREE_TEXT, the
        # unanimous-agreement path fires (not the textarea-fallback path).
        assert "COMMENTARY_FREE_TEXT" in reasoning

    def test_textarea_unrecognized_attributes_classified_as_commentary(self):
        """Textarea with no recognized attribute patterns falls back to COMMENTARY_FREE_TEXT via Step 4."""
        cand = FormFieldCandidate(
            id="txt_misc_01",
            name="misc_field",
            label="Other Information",
            type="textarea",
            selector="#txt_misc_01",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.COMMENTARY_FREE_TEXT
        assert "Textarea control without recognized structured identity" in reasoning

    def test_textarea_with_conflicting_attributes_produces_conflict(self):
        """Textarea control with conflicting attributes still detects and records CONFLICT."""
        cand = FormFieldCandidate(
            id="txt_aadhaar",
            name="aadhaar_number",
            label="General Feedback",
            type="textarea",
            selector="#txt_aadhaar",
        )
        identity, _ = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.CONFLICT

    def test_generic_words_do_not_force_commentary(self):
        """Generic words like 'details' or 'description' do not automatically force commentary."""
        cand_details = FormFieldCandidate(
            id="txt_bank_details",
            name="bank_details",
            label="Bank Details",
            type="text",
            selector="#txt_bank_details",
        )
        identity, _ = resolve_candidate_semantic_identity(cand_details)
        # Should NOT be classified as COMMENTARY_FREE_TEXT
        assert identity != SemanticIdentity.COMMENTARY_FREE_TEXT

        cand_app_details = FormFieldCandidate(
            id="applicant_details",
            name="applicant_details",
            label="Applicant Details",
            type="text",
            selector="#applicant_details",
        )
        identity_app, _ = resolve_candidate_semantic_identity(cand_app_details)
        assert identity_app != SemanticIdentity.COMMENTARY_FREE_TEXT

    def test_multiple_semantic_matches_within_single_attribute_produce_conflict(self):
        """Attribute containing multiple conflicting patterns (e.g. applicant_name and father_name) produces CONFLICT."""
        attr_result = classify_attribute_semantic_identity("applicant_name_father_name")
        assert attr_result == SemanticIdentity.CONFLICT

        income_result = classify_attribute_semantic_identity("personal_income_family_income")
        assert income_result == SemanticIdentity.CONFLICT

        cand = FormFieldCandidate(
            id="cand_confused",
            name="applicant_name_father_name",
            label="Name",
            type="text",
            selector="#cand_confused",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.CONFLICT
        assert "matches multiple conflicting semantic identities" in reasoning

    def test_unknown_identity_when_unrecognized(self):
        """Unrecognized attributes produce SemanticIdentity.UNKNOWN."""
        cand = FormFieldCandidate(
            id="custom_ctl_182",
            name="val_code",
            label="Reference Code",
            type="text",
            selector="#custom_ctl_182",
        )
        identity, reasoning = resolve_candidate_semantic_identity(cand)
        assert identity == SemanticIdentity.UNKNOWN
        assert "No recognized semantic pattern" in reasoning


class TestBrowserFieldIdentityResolution:
    """Tests for DOM field identity, cross-attribute uniqueness, and unsupported controls."""

    def test_only_label_receives_no_target_field(self):
        """A field with only a label receives target_field=None and field_id=None (labels never substitute)."""
        cand = FormFieldCandidate(
            id=None,
            name=None,
            label="Applicant Full Name",
            type="text",
            selector="form div.name-field input",
        )
        resolved = resolve_field_identities([cand])[0]

        assert resolved.target_field is None
        assert resolved.field_id is None
        assert resolved.status_override == FieldMappingStatus.MANUAL_HANDLING
        assert resolved.raw_label == "Applicant Full Name"
        assert resolved.selector == "form div.name-field input"
        assert "without substituting labels" in resolved.reasoning

    def test_unique_label_cannot_rescue_missing_id_and_name(self):
        """A unique label cannot rescue a field when id and name are empty or invalid."""
        cand = FormFieldCandidate(
            id="---",
            name="   ",
            label="Extremely Unique Form Label 2026",
            type="text",
            selector="#some_selector",
        )
        resolved = resolve_field_identities([cand])[0]

        assert resolved.target_field is None
        assert resolved.field_id is None
        assert resolved.status_override == FieldMappingStatus.MANUAL_HANDLING

    def test_colliding_id_falls_back_to_unique_name(self):
        """When an id collides cross-attribute, the candidate correctly falls back to its unique authentic name."""
        cand_a = FormFieldCandidate(
            id="phone",
            name="applicant_phone",
            label="Mobile Number",
            type="text",
            selector="input#phone",
        )
        cand_b = FormFieldCandidate(
            id="txt_phone_sec",
            name="phone",
            label="Phone Number",
            type="text",
            selector="input#txt_phone_sec",
        )

        resolved = resolve_field_identities([cand_a, cand_b])
        assert len(resolved) == 2

        # Cand A cannot use id='phone' because Cand B has name='phone'. Cand A uses unique name='applicant_phone'.
        assert resolved[0].target_field == "applicant_phone"
        assert resolved[0].field_id == "applicant_phone"
        assert resolved[0].status_override is None

        # Cand B cannot use name='phone' because Cand A has id='phone'. Cand B uses unique id='txt_phone_sec'.
        assert resolved[1].target_field == "txt_phone_sec"
        assert resolved[1].field_id == "txt_phone_sec"
        assert resolved[1].status_override is None

    def test_dynamic_aspnet_id_skipped_in_favor_of_authentic_name(self):
        """Dynamic ASP.NET ID is skipped; resolver selects clean authentic name."""
        cand = FormFieldCandidate(
            id="ctl00$ContentPlaceHolder1$txtAadhaar_189283",
            name="aadhaar_number",
            label="Aadhaar Card No",
            type="text",
            selector="#ctl00_txtAadhaar",
        )
        resolved = resolve_field_identities([cand])[0]
        assert resolved.target_field == "aadhaar_number"
        assert resolved.field_id == "aadhaar_number"
        assert resolved.raw_id == "ctl00$ContentPlaceHolder1$txtAadhaar_189283"
        assert resolved.selector == "#ctl00_txtAadhaar"

    def test_authentic_casing_preserved(self):
        """Authentic raw casing is strictly preserved in target_field."""
        cand = FormFieldCandidate(
            id="Applicant_Full_Name_Official",
            name="Applicant_Full_Name_Official",
            label="Applicant Full Name",
            type="text",
            selector="#Applicant_Full_Name_Official",
        )
        resolved = resolve_field_identities([cand])[0]
        assert resolved.target_field == "Applicant_Full_Name_Official"
        assert resolved.field_id == "Applicant_Full_Name_Official"

    def test_duplicate_names_both_enter_manual_handling(self):
        """Fields with duplicate names and no unique id both get target_field=None and manual_handling."""
        cand_1 = FormFieldCandidate(
            id=None,
            name="mobile_no",
            label="Mobile 1",
            type="text",
            selector="form:nth-child(1) input",
        )
        cand_2 = FormFieldCandidate(
            id=None,
            name="mobile_no",
            label="Mobile 2",
            type="text",
            selector="form:nth-child(2) input",
        )

        resolved = resolve_field_identities([cand_1, cand_2])
        for res in resolved:
            assert res.target_field is None
            assert res.field_id is None
            assert res.status_override == FieldMappingStatus.MANUAL_HANDLING
            assert "without substituting labels or fabricating identifiers" in res.reasoning

    def test_unsupported_radio_with_unique_id_routed_to_manual_handling(self):
        """Unsupported radio control with unique ID enters manual_handling with authentic ID."""
        cand_m = FormFieldCandidate(
            id="opt_gender_male",
            name="gender",
            label="Male",
            type="radio",
            selector="#opt_gender_male",
        )
        cand_f = FormFieldCandidate(
            id="opt_gender_female",
            name="gender",
            label="Female",
            type="radio",
            selector="#opt_gender_female",
        )

        resolved = resolve_field_identities([cand_m, cand_f])
        assert resolved[0].is_supported_control is False
        assert resolved[0].status_override == FieldMappingStatus.MANUAL_HANDLING
        assert resolved[0].target_field == "opt_gender_male"
        assert resolved[0].field_id == "opt_gender_male"

        assert resolved[1].is_supported_control is False
        assert resolved[1].status_override == FieldMappingStatus.MANUAL_HANDLING
        assert resolved[1].target_field == "opt_gender_female"
        assert resolved[1].field_id == "opt_gender_female"

    def test_unsupported_radio_with_colliding_name_and_no_id_manual_handling(self):
        """Unsupported radio controls sharing non-unique name and no ID get target_field=None."""
        cand_1 = FormFieldCandidate(
            id=None,
            name="gender",
            label="Male",
            type="radio",
            selector="input:nth-child(1)",
        )
        cand_2 = FormFieldCandidate(
            id=None,
            name="gender",
            label="Female",
            type="radio",
            selector="input:nth-child(2)",
        )

        resolved = resolve_field_identities([cand_1, cand_2])
        assert resolved[0].target_field is None
        assert resolved[0].field_id is None
        assert resolved[0].status_override == FieldMappingStatus.MANUAL_HANDLING

        assert resolved[1].target_field is None
        assert resolved[1].field_id is None
        assert resolved[1].status_override == FieldMappingStatus.MANUAL_HANDLING

    def test_textarea_aadhaar_structured_identity_manual_handling(self):
        """Textarea with Aadhaar identifier must be manual_handling with proper semantic identity."""
        cand = FormFieldCandidate(
            id="aadhaar_txt",
            name="aadhaar_number",
            label="Aadhaar Card Number",
            type="textarea",
            selector="#aadhaar_txt",
        )
        resolved = resolve_field_identities([cand])[0]
        assert resolved.semantic_identity == SemanticIdentity.AADHAAR_NUMBER
        assert resolved.status_override == FieldMappingStatus.MANUAL_HANDLING
        assert resolved.target_field == "aadhaar_txt" or resolved.target_field == "aadhaar_number"
        assert resolved.is_supported_control is True

    def test_textarea_pan_structured_identity_manual_handling(self):
        """Textarea with PAN identifier must be manual_handling with proper semantic identity."""
        cand = FormFieldCandidate(
            id="pan_txt",
            name="pan_number",
            label="PAN Card No",
            type="textarea",
            selector="#pan_txt",
        )
        resolved = resolve_field_identities([cand])[0]
        assert resolved.semantic_identity == SemanticIdentity.PAN_NUMBER
        assert resolved.status_override == FieldMappingStatus.MANUAL_HANDLING
        assert resolved.target_field in ("pan_txt", "pan_number")
        assert resolved.is_supported_control is True

    def test_textarea_bank_account_structured_identity_manual_handling(self):
        """Textarea with Bank Account identifier must be manual_handling with proper semantic identity."""
        cand = FormFieldCandidate(
            id="bank_acc_txt",
            name="bank_account_number",
            label="Bank Account No",
            type="textarea",
            selector="#bank_acc_txt",
        )
        resolved = resolve_field_identities([cand])[0]
        assert resolved.semantic_identity == SemanticIdentity.BANK_ACCOUNT_NUMBER
        assert resolved.status_override == FieldMappingStatus.MANUAL_HANDLING
        assert resolved.target_field in ("bank_acc_txt", "bank_account_number")
        assert resolved.is_supported_control is True

    def test_textarea_ordinary_commentary(self):
        """Textarea with no recognized structure should be COMMENTARY_FREE_TEXT and manual handling not required (no status override)."""
        cand = FormFieldCandidate(
            id="txt_comment",
            name="user_comment",
            label="Additional Feedback",
            type="textarea",
            selector="#txt_comment",
        )
        resolved = resolve_field_identities([cand])[0]
        assert resolved.semantic_identity == SemanticIdentity.COMMENTARY_FREE_TEXT
        assert resolved.status_override is None
        assert resolved.target_field == "txt_comment"
        assert resolved.is_supported_control is True

    def test_textarea_conflicting_attributes_manual_handling(self):
        """Textarea with conflicting attributes should produce exactly one CONFLICT manual_handling result."""
        cand = FormFieldCandidate(
            id="txt_aadhaar",
            name="aadhaar_number",
            label="Bank Account Number",
            type="textarea",
            selector="#txt_aadhaar",
        )
        results = resolve_field_identities([cand])
        assert len(results) == 1, f"Expected exactly 1 result, got {len(results)}"
        resolved = results[0]
        assert resolved.semantic_identity == SemanticIdentity.CONFLICT
        assert resolved.status_override == FieldMappingStatus.MANUAL_HANDLING
        # target_field can be any safe identifier (id or name) if unique
        assert resolved.target_field in ("txt_aadhaar", "aadhaar_number")
        assert resolved.is_supported_control is True

    def test_missing_or_unrecognized_control_type_routed_to_manual_handling(self):
        """Missing or unrecognized control type is treated as unsupported and routed to manual_handling."""
        cand_none = FormFieldCandidate(
            id="custom_fld",
            name="custom_name",
            label="Custom Field",
            type="",
            selector="#custom_fld",
        )
        cand_custom = FormFieldCandidate(
            id="color_picker",
            name="theme_color",
            label="Color",
            type="custom-color-picker",
            selector="#color_picker",
        )

        resolved = resolve_field_identities([cand_none, cand_custom])
        assert len(resolved) == 2

        assert resolved[0].is_supported_control is False
        assert resolved[0].status_override == FieldMappingStatus.MANUAL_HANDLING

        assert resolved[1].is_supported_control is False
        assert resolved[1].status_override == FieldMappingStatus.MANUAL_HANDLING

    def test_semantic_conflict_forces_manual_handling(self):
        """Candidate with internal attribute semantic conflict enters manual_handling even with unique ID."""
        cand = FormFieldCandidate(
            id="unique_father_id",
            name="father_name",
            label="Applicant Full Name",
            type="text",
            selector="#unique_father_id",
        )
        resolved = resolve_field_identities([cand])[0]
        assert resolved.semantic_identity == SemanticIdentity.CONFLICT
        assert resolved.status_override == FieldMappingStatus.MANUAL_HANDLING
        assert "Cross-attribute semantic conflict" in resolved.reasoning

    def test_dict_input_compatibility(self):
        """resolve_field_identities seamlessly accepts plain dictionaries."""
        raw_dict = {
            "id": "student_name",
            "name": "student_name",
            "label": "Full Name",
            "type": "text",
            "selector": "#student_name",
        }
        resolved = resolve_field_identities([raw_dict])[0]
        assert resolved.target_field == "student_name"
        assert resolved.field_id == "student_name"
        assert resolved.semantic_identity == SemanticIdentity.APPLICANT_NAME
        assert resolved.status_override is None
        assert resolved.is_supported_control is True

    def test_conflicting_text_field_produces_single_result(self):
        """A conflicting ordinary text field must produce exactly ONE manual-handling result."""
        cand = FormFieldCandidate(
            id="father_name",
            name="applicant_name",
            label="Father Name",
            type="text",
            selector="#father_name",
        )
        results = resolve_field_identities([cand])
        assert len(results) == 1, f"Expected 1 result, got {len(results)}"
        r = results[0]
        assert r.semantic_identity == SemanticIdentity.CONFLICT
        assert r.status_override == FieldMappingStatus.MANUAL_HANDLING
        assert r.is_supported_control is True

    def test_multi_field_result_count_equals_candidate_count(self):
        """resolve_field_identities must produce exactly one result per candidate, never more."""
        candidates = [
            FormFieldCandidate(id="applicant_name", name="applicant_name", label="Full Name", type="text", selector="#applicant_name"),
            FormFieldCandidate(id="txt_aadhaar", name="aadhaar_number", label="Bank Account Number", type="textarea", selector="#txt_aadhaar"),
            FormFieldCandidate(id="gender_radio", name="gender", label="Gender", type="radio", selector="#gender_radio"),
            FormFieldCandidate(id="txt_comment", name="user_comment", label="Additional Feedback", type="textarea", selector="#txt_comment"),
            FormFieldCandidate(id=None, name=None, label="Unlabeled", type="text", selector="div > input"),
        ]
        results = resolve_field_identities(candidates)
        assert len(results) == len(candidates), (
            f"Expected {len(candidates)} results (one per candidate), got {len(results)}"
        )
