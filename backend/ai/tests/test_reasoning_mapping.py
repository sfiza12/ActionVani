"""
ActionVani – Stage B: Deterministic Field Mapping Tests.

Comprehensive unit tests covering all 36+ required scenarios from the
Stage B specification, plus additional edge-case and regression tests.

Test Organisation:
    TestUserKeyNormalization — Key normalization utility.
    TestValueValidation     — Per-type value validators.
    TestDeterministicMapping — Integration tests for map_resolved_fields().
"""

import pytest
from pydantic import ValidationError

from backend.ai.common.schemas import (
    AIResponseStatus,
    FieldMappingStatus,
    FormFieldCandidate,
    FormFieldMapping,
    FormMappingResponse,
    SelectOption,
)
from backend.ai.reasoning.identity import SemanticIdentity
from backend.ai.reasoning.mapping import (
    CONFIDENCE_APPROVED_ALIAS,
    CONFIDENCE_DIRECT_KEY,
    CONFIDENCE_EXACT_SEMANTIC,
    MatchMethod,
    _AMBIGUOUS_COLLISION,
    build_normalized_user_info,
    is_consent_checkbox,
    is_field_never_auto_mappable,
    lookup_value_by_field_identifier,
    lookup_value_for_identity,
    map_resolved_fields,
    normalize_user_key,
    validate_checkbox_value,
    validate_date_value,
    validate_select_value,
    validate_text_value,
    validate_textarea_value,
)


# ==============================================================================
# Helpers
# ==============================================================================

def _make_candidate(**kwargs) -> FormFieldCandidate:
    """Create a FormFieldCandidate with sensible defaults."""
    defaults = {
        "id": None, "name": None, "label": None,
        "type": "text", "selector": None, "required": False,
        "options": None, "value": None,
    }
    defaults.update(kwargs)
    return FormFieldCandidate(**defaults)


def _find_mapping(response: FormMappingResponse, target: str) -> FormFieldMapping:
    """Find a mapping by target_field across all categories."""
    for m in response.all_mappings:
        if m.target_field == target:
            return m
    raise AssertionError(f"No mapping found with target_field='{target}'")


# ==============================================================================
# 1. User Key Normalization Tests
# ==============================================================================

class TestUserKeyNormalization:
    """Tests for normalize_user_key() — Scenarios 14, 15."""

    def test_uppercase_lowercase(self):
        assert normalize_user_key("Full_Name") == "full_name"
        assert normalize_user_key("APPLICANT_NAME") == "applicant_name"

    def test_underscores_and_spaces(self):
        assert normalize_user_key("father name") == "father_name"
        assert normalize_user_key("father  name") == "father_name"
        assert normalize_user_key("father__name") == "father_name"

    def test_hyphens(self):
        assert normalize_user_key("father-name") == "father_name"
        assert normalize_user_key("date-of-birth") == "date_of_birth"

    def test_apostrophes_removed(self):
        assert normalize_user_key("father's_name") == "fathers_name"

    def test_periods_removed(self):
        assert normalize_user_key("mr.name") == "mrname"

    def test_empty_and_whitespace(self):
        assert normalize_user_key("") == ""
        assert normalize_user_key("   ") == ""

    def test_mixed_separators(self):
        assert normalize_user_key("Father's-Full Name") == "fathers_full_name"

    def test_build_normalized_user_info_basic(self):
        info = {"Full Name": "Priya", "DOB": "1990-01-15"}
        norm = build_normalized_user_info(info)
        assert "full_name" in norm
        assert norm["full_name"] == ("Full Name", "Priya")
        assert "dob" in norm

    def test_build_normalized_collision_different_values(self):
        """Two keys normalizing to the same string with different values → ambiguous."""
        info = {"Father Name": "Ramesh", "father_name": "Suresh"}
        norm = build_normalized_user_info(info)
        assert norm["father_name"][1] is _AMBIGUOUS_COLLISION

    def test_build_normalized_collision_same_values(self):
        """Two keys normalizing to same string with identical values → safe."""
        info = {"Father Name": "Ramesh", "father_name": "Ramesh"}
        norm = build_normalized_user_info(info)
        assert norm["father_name"][1] == "Ramesh"


# ==============================================================================
# 2. Value Validation Tests
# ==============================================================================

class TestValueValidation:
    """Tests for per-type value validators — Scenarios 10, 17–23, 30."""

    # --- Text ---
    def test_text_valid(self):
        ok, reason, val = validate_text_value("Priya Sharma")
        assert ok is True
        assert val == "Priya Sharma"

    def test_text_empty(self):
        ok, reason, _ = validate_text_value("")
        assert ok is False

    def test_text_none(self):
        ok, reason, _ = validate_text_value(None)
        assert ok is False

    def test_text_whitespace_only(self):
        ok, reason, _ = validate_text_value("   ")
        assert ok is False

    # --- Date (Scenario 20, 21) ---
    def test_date_iso_valid(self):
        ok, reason, val = validate_date_value("1990-01-15")
        assert ok is True
        assert val == "1990-01-15"

    def test_date_dmy_unambiguous(self):
        """DD > 12 → unambiguous DD/MM/YYYY."""
        ok, reason, val = validate_date_value("25/06/1990")
        assert ok is True
        assert val == "1990-06-25"

    def test_date_mdy_unambiguous(self):
        """Second component > 12 → unambiguous MM/DD/YYYY."""
        ok, reason, val = validate_date_value("06/25/1990")
        assert ok is True
        assert val == "1990-06-25"

    def test_date_ambiguous(self):
        """Both components ≤ 12 → ambiguous."""
        ok, reason, _ = validate_date_value("01/02/2023")
        assert ok is False
        assert "ambiguous" in reason.lower()

    def test_date_none(self):
        ok, reason, _ = validate_date_value(None)
        assert ok is False

    def test_date_empty(self):
        ok, reason, _ = validate_date_value("")
        assert ok is False

    def test_date_unrecognized_format(self):
        ok, reason, _ = validate_date_value("January 15, 1990")
        assert ok is False

    def test_date_hyphen_separator(self):
        ok, reason, val = validate_date_value("25-06-1990")
        assert ok is True
        assert val == "1990-06-25"

    # --- Select (Scenario 17, 18, 19) ---
    def test_select_exact_match(self):
        ok, reason, val = validate_select_value("Male", ["Male", "Female", "Other"])
        assert ok is True
        assert val == "Male"

    def test_select_case_insensitive_match(self):
        ok, reason, val = validate_select_value("male", ["Male", "Female", "Other"])
        assert ok is True
        assert val == "Male"

    def test_select_no_match(self):
        ok, reason, _ = validate_select_value("Nonbinary", ["Male", "Female", "Other"])
        assert ok is False

    def test_select_no_options(self):
        ok, reason, _ = validate_select_value("Male", None)
        assert ok is False
        assert "No options supplied" in reason

    def test_select_empty_options(self):
        ok, reason, _ = validate_select_value("Male", [])
        assert ok is False

    def test_select_ambiguous_multiple_matches(self):
        """Multiple options match case-insensitively → ambiguous."""
        ok, reason, _ = validate_select_value("general", ["General", "GENERAL"])
        assert ok is False
        assert "ambiguous" in reason.lower()

    def test_select_none_value(self):
        ok, reason, _ = validate_select_value(None, ["Male", "Female"])
        assert ok is False

    # --- Textarea (Scenario 30) ---
    def test_textarea_valid_commentary(self):
        ok, reason, val = validate_textarea_value("Some feedback", SemanticIdentity.COMMENTARY_FREE_TEXT)
        assert ok is True
        assert val == "Some feedback"

    def test_textarea_sensitive_identity_blocked(self):
        """Sensitive info must not be placed in textarea."""
        ok, reason, _ = validate_textarea_value("1234 5678 9012", SemanticIdentity.AADHAAR_NUMBER)
        assert ok is False
        assert "sensitive" in reason.lower()

    def test_textarea_none(self):
        ok, reason, _ = validate_textarea_value(None, SemanticIdentity.UNKNOWN)
        assert ok is False


# ==============================================================================
# 3. Deterministic Mapping Integration Tests
# ==============================================================================

class TestDeterministicMapping:
    """
    Integration tests for map_resolved_fields().
    Covers Scenarios 1–36+ from the specification.
    """

    # ------------------------------------------------------------------
    # Scenario 1: Exact applicant-name matching
    # ------------------------------------------------------------------
    def test_exact_applicant_name(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"applicant_name": "Priya Sharma"})
        assert len(result.suggested_mappings) == 1
        m = result.suggested_mappings[0]
        assert m.value == "Priya Sharma"
        assert m.confidence == CONFIDENCE_EXACT_SEMANTIC
        assert "exact_semantic" in m.reasoning

    # ------------------------------------------------------------------
    # Scenario 2: Approved applicant-name alias matching
    # ------------------------------------------------------------------
    def test_applicant_name_alias(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"full_name": "Priya Sharma"})
        assert len(result.suggested_mappings) == 1
        m = result.suggested_mappings[0]
        assert m.value == "Priya Sharma"
        assert m.confidence == CONFIDENCE_APPROVED_ALIAS
        assert "approved_alias" in m.reasoning

    # ------------------------------------------------------------------
    # Scenario 3: Father-name matching
    # ------------------------------------------------------------------
    def test_father_name_matching(self):
        candidates = [_make_candidate(id="father_name", name="father_name",
                                      label="Father Name", selector="#father_name")]
        result = map_resolved_fields(candidates, {"father_name": "Ramesh Kumar"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "Ramesh Kumar"

    # ------------------------------------------------------------------
    # Scenario 4: Mother-name matching
    # ------------------------------------------------------------------
    def test_mother_name_matching(self):
        candidates = [_make_candidate(id="mother_name", name="mother_name",
                                      label="Mother Name", selector="#mother_name")]
        result = map_resolved_fields(candidates, {"mother_name": "Sunita Devi"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "Sunita Devi"

    # ------------------------------------------------------------------
    # Scenario 5: Guardian-name matching
    # ------------------------------------------------------------------
    def test_guardian_name_matching(self):
        candidates = [_make_candidate(id="guardian_name", name="guardian_name",
                                      label="Guardian Name", selector="#guardian_name")]
        result = map_resolved_fields(candidates, {"guardian_name": "Suresh Babu"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "Suresh Babu"

    # ------------------------------------------------------------------
    # Scenario 6: Personal-income matching
    # ------------------------------------------------------------------
    def test_personal_income_matching(self):
        candidates = [_make_candidate(id="personal_income", name="personal_income",
                                      label="Personal Income", selector="#personal_income")]
        result = map_resolved_fields(candidates, {"personal_income": "250000"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "250000"

    # ------------------------------------------------------------------
    # Scenario 7: Family-income vs personal-income distinction
    # ------------------------------------------------------------------
    def test_family_vs_personal_income_distinction(self):
        """Family income field must NOT match personal_income key."""
        candidates = [
            _make_candidate(id="family_income", name="family_income",
                           label="Family Income", selector="#family_income"),
        ]
        result = map_resolved_fields(candidates, {"personal_income": "250000"})
        # Family income field should NOT pick up personal_income
        assert len(result.suggested_mappings) == 0
        assert len(result.missing_fields) == 1

    # ------------------------------------------------------------------
    # Scenario 8: Current vs permanent address distinction
    # ------------------------------------------------------------------
    def test_current_vs_permanent_address_distinction(self):
        """Permanent address field must NOT match current_address key and vice versa."""
        candidates = [
            _make_candidate(id="permanent_address", name="permanent_address",
                           label="Permanent Address", type="textarea",
                           selector="#permanent_address"),
        ]
        result = map_resolved_fields(candidates, {"current_address": "123 MG Road"})
        # Permanent address textarea with recognized structured identity goes to manual handling
        # (Stage A Case 3: structured textarea → manual handling)
        assert len(result.suggested_mappings) == 0

    # ------------------------------------------------------------------
    # Scenario 9: Missing user information
    # ------------------------------------------------------------------
    def test_missing_user_information(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", required=True,
                                      selector="#applicant_name")]
        result = map_resolved_fields(candidates, {})
        assert len(result.missing_fields) == 1
        assert result.missing_fields[0].status == FieldMappingStatus.MISSING

    # ------------------------------------------------------------------
    # Scenario 10: Empty values
    # ------------------------------------------------------------------
    def test_empty_string_value(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"applicant_name": ""})
        # Empty value fails text validation → missing
        assert len(result.suggested_mappings) == 0

    def test_none_value(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"applicant_name": None})
        assert len(result.suggested_mappings) == 0

    # ------------------------------------------------------------------
    # Scenario 11: Duplicate candidate values
    # ------------------------------------------------------------------
    def test_duplicate_user_info_keys_same_value(self):
        """Two keys normalising to same value with identical data → accepted."""
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(
            candidates, {"Full Name": "Priya", "full_name": "Priya"}
        )
        assert len(result.suggested_mappings) == 1

    # ------------------------------------------------------------------
    # Scenario 12: Multiple plausible matches (user info ambiguity)
    # ------------------------------------------------------------------
    def test_duplicate_user_info_keys_different_values(self):
        """Two keys normalising to same value with different data → ambiguous."""
        candidates = [_make_candidate(id="father_name", name="father_name",
                                      label="Father Name", selector="#father_name")]
        result = map_resolved_fields(
            candidates, {"Father Name": "Ramesh", "father_name": "Suresh"}
        )
        assert len(result.ambiguous_mappings) == 1

    # ------------------------------------------------------------------
    # Scenario 13: Conflicting information keys
    # ------------------------------------------------------------------
    def test_conflicting_field_attributes_stage_a(self):
        """Stage A CONFLICT → manual handling regardless of user data."""
        candidates = [_make_candidate(
            id="father_name", name="applicant_name",
            label="Father Name", selector="#father_name"
        )]
        result = map_resolved_fields(candidates, {"father_name": "Ramesh"})
        assert len(result.manual_handling) == 1
        assert "Stage A routing" in result.manual_handling[0].reasoning

    # ------------------------------------------------------------------
    # Scenario 14-15: Normalization (covered by TestUserKeyNormalization above)
    # Additional integration check:
    # ------------------------------------------------------------------
    def test_case_insensitive_key_matching(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"APPLICANT_NAME": "Priya"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "Priya"

    def test_space_underscore_key_normalization(self):
        candidates = [_make_candidate(id="father_name", name="father_name",
                                      label="Father Name", selector="#father_name")]
        result = map_resolved_fields(candidates, {"Father Name": "Ramesh"})
        assert len(result.suggested_mappings) == 1

    # ------------------------------------------------------------------
    # Scenario 16: Unsupported field types
    # ------------------------------------------------------------------
    def test_unsupported_radio_control(self):
        candidates = [_make_candidate(id="gender_radio", name="gender",
                                      label="Gender", type="radio",
                                      selector="#gender_radio")]
        result = map_resolved_fields(candidates, {"gender": "Male"})
        assert len(result.manual_handling) == 1
        assert result.manual_handling[0].status == FieldMappingStatus.MANUAL_HANDLING

    # ------------------------------------------------------------------
    # Scenario 17: Select matching actual options
    # ------------------------------------------------------------------
    def test_select_matching_options(self):
        candidates = [_make_candidate(
            id="gender", name="gender", label="Gender", type="select",
            selector="#gender", options=["Male", "Female", "Other"]
        )]
        result = map_resolved_fields(candidates, {"gender": "Male"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "Male"

    # ------------------------------------------------------------------
    # Scenario 18: Select value not in options
    # ------------------------------------------------------------------
    def test_select_value_not_in_options(self):
        candidates = [_make_candidate(
            id="gender", name="gender", label="Gender", type="select",
            selector="#gender", options=["Male", "Female", "Other"]
        )]
        result = map_resolved_fields(candidates, {"gender": "Nonbinary"})
        assert len(result.suggested_mappings) == 0
        # Should be missing (value validation failure, not ambiguous)
        assert len(result.missing_fields) == 1

    # ------------------------------------------------------------------
    # Scenario 19: Ambiguous select options
    # ------------------------------------------------------------------
    def test_ambiguous_select_options(self):
        candidates = [_make_candidate(
            id="caste_category", name="caste_category", label="Category",
            type="select", selector="#caste_category",
            options=["General", "GENERAL", "OBC", "SC", "ST"]
        )]
        result = map_resolved_fields(candidates, {"category": "general"})
        assert len(result.ambiguous_mappings) == 1

    # ------------------------------------------------------------------
    # Scenario 20-21: Date normalization and ambiguity
    # ------------------------------------------------------------------
    def test_date_iso_normalization(self):
        candidates = [_make_candidate(id="dob", name="dob", label="Date of Birth",
                                      type="date", selector="#dob")]
        result = map_resolved_fields(candidates, {"dob": "1990-01-15"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "1990-01-15"

    def test_date_ambiguous_format(self):
        candidates = [_make_candidate(id="dob", name="dob", label="Date of Birth",
                                      type="date", selector="#dob")]
        result = map_resolved_fields(candidates, {"dob": "01/02/2023"})
        # Both DD and MM are ≤ 12 → ambiguous
        assert len(result.ambiguous_mappings) == 1

    def test_date_unambiguous_dmy(self):
        candidates = [_make_candidate(id="dob", name="dob", label="Date of Birth",
                                      type="date", selector="#dob")]
        result = map_resolved_fields(candidates, {"date_of_birth": "25/06/1990"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "1990-06-25"

    # ------------------------------------------------------------------
    # Scenario 22: Checkbox without explicit consent
    # ------------------------------------------------------------------
    def test_checkbox_consent_without_explicit_confirmation(self):
        candidates = [_make_candidate(
            id="agreement", name="agreement",
            label="I agree to the terms and conditions",
            type="checkbox", selector="#agreement"
        )]
        # Generic true → rejected for consent checkbox
        result = map_resolved_fields(candidates, {"agreement": True})
        assert len(result.suggested_mappings) == 0
        assert len(result.manual_handling) == 1
        assert "consent" in result.manual_handling[0].reasoning.lower()

    # ------------------------------------------------------------------
    # Scenario 23: Checkbox with valid current-session consent
    # ------------------------------------------------------------------
    def test_checkbox_consent_with_explicit_confirmation(self):
        candidates = [_make_candidate(
            id="agreement", name="agreement",
            label="I agree to the terms and conditions",
            type="checkbox", selector="#agreement"
        )]
        # Explicit consent key
        result = map_resolved_fields(
            candidates, {"agreement": True, "consent_agreement": True}
        )
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value is True

    def test_non_consent_checkbox(self):
        """Non-consent checkbox accepts boolean values normally."""
        candidates = [_make_candidate(
            id="is_employed", name="is_employed",
            label="Currently Employed",
            type="checkbox", selector="#is_employed"
        )]
        result = map_resolved_fields(candidates, {"is_employed": True})
        assert len(result.suggested_mappings) == 1

    # ------------------------------------------------------------------
    # Scenario 24: Password field
    # ------------------------------------------------------------------
    def test_password_field_never_mapped(self):
        candidates = [_make_candidate(
            id="password", name="password",
            label="Password", type="text", selector="#password"
        )]
        result = map_resolved_fields(candidates, {"password": "secret123"})
        assert len(result.suggested_mappings) == 0
        assert len(result.manual_handling) == 1
        assert "password" in result.manual_handling[0].reasoning.lower()

    # ------------------------------------------------------------------
    # Scenario 25: OTP field
    # ------------------------------------------------------------------
    def test_otp_field_never_mapped(self):
        candidates = [_make_candidate(
            id="otp_input", name="otp", label="Enter OTP",
            type="text", selector="#otp_input"
        )]
        result = map_resolved_fields(candidates, {"otp": "123456"})
        assert len(result.suggested_mappings) == 0
        assert len(result.manual_handling) == 1

    # ------------------------------------------------------------------
    # Scenario 26: CAPTCHA field
    # ------------------------------------------------------------------
    def test_captcha_field_never_mapped(self):
        candidates = [_make_candidate(
            id="captcha_response", name="captcha",
            label="Enter CAPTCHA", type="text", selector="#captcha_response"
        )]
        result = map_resolved_fields(candidates, {"captcha": "xK7m2"})
        assert len(result.suggested_mappings) == 0
        assert len(result.manual_handling) == 1

    # ------------------------------------------------------------------
    # Scenario 27: Aadhaar and PAN handling
    # ------------------------------------------------------------------
    def test_aadhaar_field_mapped_with_redacted_reasoning(self):
        candidates = [_make_candidate(
            id="aadhaar_number", name="aadhaar_number",
            label="Aadhaar Number", type="text", selector="#aadhaar_number"
        )]
        result = map_resolved_fields(candidates, {"aadhaar_number": "123456789012"})
        assert len(result.suggested_mappings) == 1
        m = result.suggested_mappings[0]
        assert m.value == "123456789012"
        # Reasoning must NOT contain the actual value
        assert "123456789012" not in m.reasoning
        assert "redacted" in m.reasoning.lower()

    def test_pan_field_mapped_with_redacted_reasoning(self):
        candidates = [_make_candidate(
            id="pan_number", name="pan_number",
            label="PAN Number", type="text", selector="#pan_number"
        )]
        result = map_resolved_fields(candidates, {"pan_number": "ABCDE1234F"})
        assert len(result.suggested_mappings) == 1
        assert "ABCDE1234F" not in result.suggested_mappings[0].reasoning

    # ------------------------------------------------------------------
    # Scenario 28: Bank-account information handling
    # ------------------------------------------------------------------
    def test_bank_account_mapped_with_redacted_reasoning(self):
        candidates = [_make_candidate(
            id="bank_account_number", name="bank_account_number",
            label="Bank Account Number", type="text", selector="#bank_account_number"
        )]
        result = map_resolved_fields(candidates, {"bank_account_number": "9876543210"})
        assert len(result.suggested_mappings) == 1
        assert "9876543210" not in result.suggested_mappings[0].reasoning
        assert "redacted" in result.suggested_mappings[0].reasoning.lower()

    def test_ifsc_code_mapped_with_redacted_reasoning(self):
        candidates = [_make_candidate(
            id="ifsc_code", name="ifsc_code",
            label="IFSC Code", type="text", selector="#ifsc_code"
        )]
        result = map_resolved_fields(candidates, {"ifsc_code": "SBIN0001234"})
        assert len(result.suggested_mappings) == 1
        assert "SBIN0001234" not in result.suggested_mappings[0].reasoning

    # ------------------------------------------------------------------
    # Scenario 29: Sensitive values excluded from logs
    # ------------------------------------------------------------------
    def test_sensitive_values_not_in_reasoning(self):
        """Verify all sensitive mappings exclude actual values from reasoning."""
        candidates = [
            _make_candidate(id="aadhaar_number", name="aadhaar_number",
                           label="Aadhaar", type="text", selector="#aadhaar"),
            _make_candidate(id="pan_number", name="pan_number",
                           label="PAN", type="text", selector="#pan"),
            _make_candidate(id="bank_account_number", name="bank_account_number",
                           label="Account", type="text", selector="#bank"),
            _make_candidate(id="ifsc_code", name="ifsc_code",
                           label="IFSC", type="text", selector="#ifsc"),
        ]
        user_info = {
            "aadhaar_number": "111122223333",
            "pan_number": "ZZZZZ9999Z",
            "bank_account_number": "55556667778",
            "ifsc_code": "HDFC0001111",
        }
        result = map_resolved_fields(candidates, user_info)
        for m in result.suggested_mappings:
            # No actual value should appear in reasoning
            if m.value:
                assert str(m.value) not in m.reasoning

    # ------------------------------------------------------------------
    # Scenario 30: Textarea restrictions
    # ------------------------------------------------------------------
    def test_textarea_structured_identity_manual_handling(self):
        """Textarea with structured identity (e.g. Aadhaar) → manual handling (via Stage A)."""
        candidates = [_make_candidate(
            id="aadhaar_number", name="aadhaar_number",
            label="Aadhaar Number", type="textarea",
            selector="#aadhaar_number"
        )]
        result = map_resolved_fields(candidates, {"aadhaar_number": "123456789012"})
        assert len(result.manual_handling) == 1

    # ------------------------------------------------------------------
    # Scenario 31: Stage A semantic conflicts
    # ------------------------------------------------------------------
    def test_stage_a_conflict_routed_to_manual(self):
        """Stage A CONFLICT fields always go to manual handling."""
        candidates = [_make_candidate(
            id="father_name", name="applicant_name",
            label="Mother Name", selector="#field1"
        )]
        result = map_resolved_fields(candidates, {
            "father_name": "Ramesh", "applicant_name": "Priya",
            "mother_name": "Sunita",
        })
        assert len(result.manual_handling) == 1

    # ------------------------------------------------------------------
    # Scenario 32: Missing or unsafe field identifiers
    # ------------------------------------------------------------------
    def test_field_without_id_or_name(self):
        """Field with only label (no id/name) → manual handling (Stage A Case 5)."""
        candidates = [_make_candidate(label="Unknown Field", selector="div > input")]
        result = map_resolved_fields(candidates, {"unknown_field": "test"})
        assert len(result.manual_handling) == 1

    # ------------------------------------------------------------------
    # Scenario 33: Duplicate field identifiers
    # ------------------------------------------------------------------
    def test_duplicate_field_identifiers_across_candidates(self):
        """Two candidates sharing the same name → both enter manual handling (no unique id)."""
        candidates = [
            _make_candidate(name="address", label="Address 1", selector="#addr1"),
            _make_candidate(name="address", label="Address 2", selector="#addr2"),
        ]
        result = map_resolved_fields(candidates, {"address": "123 MG Road"})
        # Both fields lack a globally unique identifier → manual handling
        assert len(result.manual_handling) == 2

    # ------------------------------------------------------------------
    # Scenario 34: Multiple fields processed together
    # ------------------------------------------------------------------
    def test_multiple_fields_processed_together(self):
        candidates = [
            _make_candidate(id="applicant_name", name="applicant_name",
                           label="Full Name", selector="#applicant_name"),
            _make_candidate(id="father_name", name="father_name",
                           label="Father Name", selector="#father_name"),
            _make_candidate(id="dob", name="dob", label="Date of Birth",
                           type="date", selector="#dob"),
            _make_candidate(id="gender", name="gender", label="Gender",
                           type="select", selector="#gender",
                           options=["Male", "Female", "Other"]),
        ]
        user_info = {
            "applicant_name": "Priya Sharma",
            "father_name": "Ramesh Kumar",
            "dob": "1990-01-15",
            "gender": "Female",
        }
        result = map_resolved_fields(candidates, user_info)
        assert len(result.suggested_mappings) == 4
        assert result.ready_for_review is True

    # ------------------------------------------------------------------
    # Scenario 35: Empty field list
    # ------------------------------------------------------------------
    def test_empty_field_list(self):
        result = map_resolved_fields([], {"name": "Priya"})
        assert result.status == AIResponseStatus.SUCCESS
        assert result.ready_for_review is True
        assert len(result.all_mappings) == 0

    # ------------------------------------------------------------------
    # Scenario 36: Empty user-information dictionary
    # ------------------------------------------------------------------
    def test_empty_user_information(self):
        candidates = [
            _make_candidate(id="applicant_name", name="applicant_name",
                           label="Full Name", required=True, selector="#applicant_name"),
        ]
        result = map_resolved_fields(candidates, {})
        assert len(result.missing_fields) == 1
        assert result.ready_for_review is False

    # ------------------------------------------------------------------
    # Additional Edge Cases
    # ------------------------------------------------------------------
    def test_name_key_only_matches_applicant_name(self):
        """Generic 'name' key must map to APPLICANT_NAME, not FATHER_NAME."""
        candidates = [
            _make_candidate(id="applicant_name", name="applicant_name",
                           label="Full Name", selector="#applicant_name"),
            _make_candidate(id="father_name", name="father_name",
                           label="Father Name", selector="#father_name"),
        ]
        result = map_resolved_fields(candidates, {"name": "Priya Sharma"})
        suggested_targets = {m.target_field for m in result.suggested_mappings}
        assert "applicant_name" in suggested_targets
        assert "father_name" not in suggested_targets

    def test_ready_for_review_false_when_manual_handling_exists(self):
        candidates = [_make_candidate(
            id="gender_radio", name="gender", label="Gender",
            type="radio", selector="#gender_radio"
        )]
        result = map_resolved_fields(candidates, {"gender": "Male"})
        assert result.ready_for_review is False

    def test_ready_for_review_false_when_missing_exists(self):
        candidates = [_make_candidate(
            id="applicant_name", name="applicant_name",
            label="Full Name", required=True, selector="#applicant_name"
        )]
        result = map_resolved_fields(candidates, {})
        assert result.ready_for_review is False

    def test_confidence_scores_match_method(self):
        """Verify confidence score corresponds to match method."""
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        # Exact semantic
        result = map_resolved_fields(candidates, {"applicant_name": "Priya"})
        assert result.suggested_mappings[0].confidence == CONFIDENCE_EXACT_SEMANTIC

        # Approved alias
        result = map_resolved_fields(candidates, {"full_name": "Priya"})
        assert result.suggested_mappings[0].confidence == CONFIDENCE_APPROVED_ALIAS

    def test_result_count_equals_candidate_count(self):
        """Every candidate produces exactly one mapping decision."""
        candidates = [
            _make_candidate(id="applicant_name", name="applicant_name",
                           label="Full Name", selector="#applicant_name"),
            _make_candidate(id="dob", name="dob", label="DOB",
                           type="date", selector="#dob"),
            _make_candidate(id="gender_radio", name="gender", label="Gender",
                           type="radio", selector="#gender_radio"),
            _make_candidate(label="Unlabeled", selector="div > input"),
        ]
        result = map_resolved_fields(candidates, {"applicant_name": "Priya"})
        total = (
            len(result.suggested_mappings) + len(result.missing_fields)
            + len(result.ambiguous_mappings) + len(result.manual_handling)
        )
        assert total == len(candidates)

    def test_is_mock_flag_false(self):
        """Stage B results are NOT mock data."""
        result = map_resolved_fields([], {})
        assert result.is_mock is False

    def test_field_id_synchronized_with_target_field(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"applicant_name": "Priya"})
        m = result.suggested_mappings[0]
        assert m.target_field == m.field_id

    def test_selector_preserved(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"applicant_name": "Priya"})
        assert result.suggested_mappings[0].selector == "#applicant_name"

    def test_label_preserved(self):
        candidates = [_make_candidate(id="applicant_name", name="applicant_name",
                                      label="Full Name", selector="#applicant_name")]
        result = map_resolved_fields(candidates, {"applicant_name": "Priya"})
        assert result.suggested_mappings[0].label == "Full Name"

    def test_mpin_field_never_auto_mapped(self):
        candidates = [_make_candidate(id="mpin", name="mpin",
                                      label="Enter MPIN", type="text", selector="#mpin")]
        result = map_resolved_fields(candidates, {"mpin": "1234"})
        assert len(result.manual_handling) == 1

    def test_auth_token_field_never_auto_mapped(self):
        candidates = [_make_candidate(id="auth_token", name="auth_token",
                                      label="Token", type="text", selector="#auth_token")]
        result = map_resolved_fields(candidates, {"auth_token": "abc123"})
        assert len(result.manual_handling) == 1

    def test_apostrophe_key_normalization_in_integration(self):
        """Father's Name → fathers_name matches father_name alias."""
        candidates = [_make_candidate(id="father_name", name="father_name",
                                      label="Father Name", selector="#father_name")]
        result = map_resolved_fields(candidates, {"Father's Name": "Ramesh"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "Ramesh"

    def test_overall_confidence_average(self):
        """Overall confidence is the average of suggested mapping confidences."""
        candidates = [
            _make_candidate(id="applicant_name", name="applicant_name",
                           label="Full Name", selector="#applicant_name"),
            _make_candidate(id="father_name", name="father_name",
                           label="Father Name", selector="#father_name"),
        ]
        user_info = {
            "applicant_name": "Priya",    # exact → 0.95
            "fathers_name": "Ramesh",      # alias → 0.85
        }
        result = map_resolved_fields(candidates, user_info)
        assert len(result.suggested_mappings) == 2
        expected_avg = round((CONFIDENCE_EXACT_SEMANTIC + CONFIDENCE_APPROVED_ALIAS) / 2, 4)
        assert result.confidence == expected_avg

    def test_email_matching(self):
        candidates = [_make_candidate(id="email_id", name="email_id",
                                      label="Email Address", selector="#email_id")]
        result = map_resolved_fields(candidates, {"email": "priya@example.com"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "priya@example.com"

    def test_mobile_matching(self):
        candidates = [_make_candidate(id="mobile_number", name="mobile_number",
                                      label="Mobile Number", selector="#mobile_number")]
        result = map_resolved_fields(candidates, {"mobile": "9876543210"})
        assert len(result.suggested_mappings) == 1

    def test_alternate_mobile_does_not_match_primary(self):
        """Alternate mobile field must NOT match 'mobile' key (primary only)."""
        candidates = [_make_candidate(
            id="alternate_mobile", name="alternate_mobile",
            label="Alternate Mobile", selector="#alternate_mobile"
        )]
        result = map_resolved_fields(candidates, {"mobile": "9876543210"})
        # 'mobile' is a PRIMARY_MOBILE alias, not ALTERNATE_MOBILE
        assert len(result.suggested_mappings) == 0

    def test_annual_income_maps_to_family_income(self):
        """'annual_income' is an approved alias for FAMILY_INCOME."""
        candidates = [_make_candidate(
            id="family_income", name="family_income",
            label="Family Income", selector="#family_income"
        )]
        result = map_resolved_fields(candidates, {"annual_income": "500000"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "500000"


# ==============================================================================
# 5. Structured Dropdown Options Tests (Member 3 ↔ Member 4 Contract)
# ==============================================================================

class TestStructuredDropdownOptions:
    """
    Tests for structured dropdown option support:
    - SelectOption schema validation and backwards-compatibility
    - Option HTML value vs label matching
    - Disabled option exclusion
    - Ambiguity detection across multiple enabled matches
    - Integration through map_resolved_fields() and process_form_fields()
    """

    def test_schema_select_option_instantiation(self):
        opt = SelectOption(value="female", label="Female", disabled=False)
        assert opt.value == "female"
        assert opt.label == "Female"
        assert opt.disabled is False

        # Default disabled is False
        opt_default = SelectOption(value="male", label="Male")
        assert opt_default.disabled is False

    def test_form_field_candidate_normalizes_legacy_string_options(self):
        candidate = _make_candidate(
            name="gender",
            type="select",
            options=["Male", "Female", "Other"],
        )
        assert candidate.options is not None
        assert len(candidate.options) == 3
        assert all(isinstance(opt, SelectOption) for opt in candidate.options)
        assert candidate.options[0].value == "Male"
        assert candidate.options[0].label == "Male"
        assert candidate.options[0].disabled is False

    def test_form_field_candidate_normalizes_dict_options(self):
        candidate = _make_candidate(
            name="gender",
            type="select",
            options=[
                {"value": "female", "label": "Female", "disabled": False},
                {"value": "male", "label": "Male", "disabled": True},
            ],
        )
        assert candidate.options is not None
        assert len(candidate.options) == 2
        assert candidate.options[0].value == "female"
        assert candidate.options[0].label == "Female"
        assert candidate.options[0].disabled is False
        assert candidate.options[1].value == "male"
        assert candidate.options[1].label == "Male"
        assert candidate.options[1].disabled is True

    # --- Strict Schema Validation & Regression Tests (Cases 1-10) ---

    def test_schema_valid_option_disabled_false(self):
        """Case 1: Structured option with disabled=False."""
        candidate = _make_candidate(
            options=[{"value": "female", "label": "Female", "disabled": False}]
        )
        assert candidate.options is not None
        assert len(candidate.options) == 1
        assert candidate.options[0].value == "female"
        assert candidate.options[0].label == "Female"
        assert candidate.options[0].disabled is False

    def test_schema_valid_option_disabled_true(self):
        """Case 2: Structured option with disabled=True."""
        candidate = _make_candidate(
            options=[{"value": "female", "label": "Female", "disabled": True}]
        )
        assert candidate.options is not None
        assert len(candidate.options) == 1
        assert candidate.options[0].value == "female"
        assert candidate.options[0].label == "Female"
        assert candidate.options[0].disabled is True

    def test_schema_valid_option_disabled_omitted_defaults_to_false(self):
        """Case 3: Structured option with the disabled key omitted; default must be False."""
        candidate = _make_candidate(
            options=[{"value": "female", "label": "Female"}]
        )
        assert candidate.options is not None
        assert len(candidate.options) == 1
        assert candidate.options[0].value == "female"
        assert candidate.options[0].label == "Female"
        assert candidate.options[0].disabled is False

    def test_schema_valid_legacy_list_str_compatibility(self):
        """Case 4: Legacy List[str] compatibility."""
        candidate = _make_candidate(
            options=["female", "male"]
        )
        assert candidate.options is not None
        assert len(candidate.options) == 2
        assert candidate.options[0].value == "female"
        assert candidate.options[0].label == "female"
        assert candidate.options[0].disabled is False
        assert candidate.options[1].value == "male"
        assert candidate.options[1].label == "male"
        assert candidate.options[1].disabled is False

    def test_schema_valid_existing_select_option_instances(self):
        """Case 5: Existing SelectOption instances preserved."""
        opt1 = SelectOption(value="female", label="Female", disabled=False)
        opt2 = SelectOption(value="male", label="Male", disabled=True)
        candidate = _make_candidate(options=[opt1, opt2])
        assert candidate.options is not None
        assert len(candidate.options) == 2
        assert candidate.options[0] == opt1
        assert candidate.options[1] == opt2

    def test_schema_invalid_disabled_string_false_rejected(self):
        """Case 6: {'value': 'female', 'label': 'Female', 'disabled': 'false'} must be rejected."""
        with pytest.raises(ValidationError):
            _make_candidate(
                options=[{"value": "female", "label": "Female", "disabled": "false"}]
            )

    def test_schema_invalid_disabled_string_zero_rejected(self):
        """Case 7: {'value': 'female', 'label': 'Female', 'disabled': '0'} must be rejected."""
        with pytest.raises(ValidationError):
            _make_candidate(
                options=[{"value": "female", "label": "Female", "disabled": "0"}]
            )

    def test_schema_invalid_value_none_rejected(self):
        """Case 8: {'value': None, 'label': 'Female', 'disabled': False} must be rejected."""
        with pytest.raises(ValidationError):
            _make_candidate(
                options=[{"value": None, "label": "Female", "disabled": False}]
            )

    def test_schema_invalid_missing_value_rejected(self):
        """Case 9: {'label': 'Female', 'disabled': False} must be rejected because value is missing."""
        with pytest.raises(ValidationError):
            _make_candidate(
                options=[{"label": "Female", "disabled": False}]
            )

    def test_schema_invalid_missing_label_rejected(self):
        """Case 10: {'value': 'female', 'disabled': False} must be rejected because label is missing."""
        with pytest.raises(ValidationError):
            _make_candidate(
                options=[{"value": "female", "disabled": False}]
            )

    def test_matching_by_label_returns_html_value(self):
        options = [
            {"value": "female", "label": "Female", "disabled": False},
            {"value": "male", "label": "Male", "disabled": False},
        ]
        ok, reason, val = validate_select_value("Female", options)
        assert ok is True
        assert val == "female"  # MUST return HTML option value, not label!

    def test_matching_by_html_value_returns_html_value(self):
        options = [
            {"value": "female", "label": "Female", "disabled": False},
            {"value": "male", "label": "Male", "disabled": False},
        ]
        ok, reason, val = validate_select_value("female", options)
        assert ok is True
        assert val == "female"

    def test_case_insensitive_and_trimmed_matching(self):
        options = [
            {"value": "ka", "label": "Karnataka", "disabled": False},
            {"value": "mh", "label": "Maharashtra", "disabled": False},
        ]
        ok, reason, val = validate_select_value("   KARNATAKA   ", options)
        assert ok is True
        assert val == "ka"

        ok_val, _, val_res = validate_select_value("  KA  ", options)
        assert ok_val is True
        assert val_res == "ka"

    def test_disabled_option_never_selected(self):
        options = [
            {"value": "female", "label": "Female", "disabled": True},
        ]
        ok, reason, val = validate_select_value("Female", options)
        assert ok is False
        assert val is None
        assert "disabled" in reason.lower()

    def test_user_data_matching_only_disabled_option_fails_validation(self):
        candidate = _make_candidate(
            id="gender",
            name="gender",
            label="Gender",
            type="select",
            selector="#gender",
            options=[
                {"value": "female", "label": "Female", "disabled": True},
                {"value": "male", "label": "Male", "disabled": False},
            ],
        )
        result = map_resolved_fields([candidate], {"gender": "Female"})
        assert len(result.suggested_mappings) == 0
        missing = _find_mapping(result, "gender")
        assert missing.status == FieldMappingStatus.MISSING
        assert missing.value is None

    def test_enabled_option_selected_when_duplicate_label_has_disabled_variant(self):
        options = [
            {"value": "f_legacy", "label": "Female", "disabled": True},
            {"value": "f_active", "label": "Female", "disabled": False},
        ]
        ok, reason, val = validate_select_value("Female", options)
        assert ok is True
        assert val == "f_active"

    def test_ambiguous_options_multiple_enabled_matches(self):
        options = [
            {"value": "gen_1", "label": "General", "disabled": False},
            {"value": "gen_2", "label": "General", "disabled": False},
        ]
        ok, reason, val = validate_select_value("General", options)
        assert ok is False
        assert val is None
        assert "ambiguous" in reason.lower()

        # In map_resolved_fields, routes to AMBIGUOUS status
        candidate = _make_candidate(
            id="category",
            name="category",
            label="Category",
            type="select",
            selector="#category",
            options=options,
        )
        result = map_resolved_fields([candidate], {"category": "General"})
        assert len(result.suggested_mappings) == 0
        ambig = _find_mapping(result, "category")
        assert ambig.status == FieldMappingStatus.AMBIGUOUS
        assert ambig.clarification_prompt is not None

    def test_ambiguous_value_matches_one_label_matches_another(self):
        options = [
            {"value": "opt1", "label": "Yes", "disabled": False},
            {"value": "Yes", "label": "Affirmative", "disabled": False},
        ]
        ok, reason, val = validate_select_value("Yes", options)
        assert ok is False
        assert "ambiguous" in reason.lower()

    def test_legacy_list_of_strings_validated_and_mapped(self):
        candidate = _make_candidate(
            id="gender",
            name="gender",
            label="Gender",
            type="select",
            selector="#gender",
            options=["Male", "Female", "Other"],
        )
        result = map_resolved_fields([candidate], {"gender": "Female"})
        assert len(result.suggested_mappings) == 1
        assert result.suggested_mappings[0].value == "Female"

    def test_missing_or_empty_options_rejected(self):
        ok1, reason1, val1 = validate_select_value("Female", None)
        assert ok1 is False
        assert val1 is None

        ok2, reason2, val2 = validate_select_value("Female", [])
        assert ok2 is False
        assert val2 is None

        ok3, reason3, val3 = validate_select_value("", [{"value": "f", "label": "Female"}])
        assert ok3 is False

    def test_integration_process_form_fields_with_structured_options(self):
        from backend.ai.reasoning.process import process_form_fields

        dom_fields = [
            {
                "name": "gender",
                "id": "gender",
                "type": "select",
                "label": "Gender",
                "selector": "#gender",
                "options": [
                    {"value": "female", "label": "Female", "disabled": False},
                    {"value": "male", "label": "Male", "disabled": False},
                ],
            }
        ]
        user_info = {"gender": "Female"}

        resp = process_form_fields(dom_fields, user_info)
        assert resp["status"] == "success"
        assert len(resp["suggested_mappings"]) == 1
        mapping = resp["suggested_mappings"][0]
        assert mapping["target_field"] == "gender"
        assert mapping["field_id"] == "gender"
        assert mapping["value"] == "female"  # exact HTML option value!
        assert mapping["status"] == "suggested"
