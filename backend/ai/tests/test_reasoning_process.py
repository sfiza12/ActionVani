"""
ActionVani – Stage 4: Contract V1 Pipeline Integration Tests.

Tests for process_contract_v1() and regression verification of process_form_fields().

Coverage:
  Contract V1 Integration (TC-V1-01..TC-V1-20):
    - Correct dispatch to map_contract_v1_fields()
    - Privacy guarantees: value=None, option_ref=None, sensitive → manual_handling
    - Reference integrity: value_ref in request, no invented refs
    - Status categorization: mapped, missing_value, ambiguous, unsupported, manual_handling
    - ready_for_review conservative semantics
    - Empty request handling
    - Malformed request rejection (wrong type, duplicate refs, unsafe metadata)
    - Error response safety (no citizen value leakage)
    - is_mock=False, processing_time_seconds populated
    - Stage C NOT invoked for V1

  Legacy Regression (TC-LEG-01..TC-LEG-08):
    - Legacy process_form_fields() still accepts list/dict format
    - Legacy pipeline still maps raw citizen values
    - Legacy Stage C fallback still wired
    - Legacy mock mode unchanged
    - process_contract_v1() does not alter legacy mapping decisions

All tests are independent. No live Ollama required.
"""

import time
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from backend.ai.common.exceptions import AIInputError, AIProcessingError
from backend.ai.common.schemas import (
    AIResponseStatus,
    ContractV1Field,
    ContractV1MappingRequest,
    ContractV1Option,
    FieldMappingStatus,
    FieldValidationMetadata,
    FormFieldMapping,
    UserValueDescriptor,
)
from backend.ai.reasoning.process import process_contract_v1, process_form_fields


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_v1_request(
    fields=None,
    user_values=None,
) -> ContractV1MappingRequest:
    """Build a minimal valid ContractV1MappingRequest."""
    return ContractV1MappingRequest(
        fields=fields or [],
        user_values=user_values or [],
    )


def _assert_v1_response_shape(result: dict) -> None:
    """Assert that a dict is a well-formed FormMappingResponse."""
    assert isinstance(result, dict)
    assert "status" in result
    assert "ready_for_review" in result
    assert "suggested_mappings" in result
    assert "missing_fields" in result
    assert "ambiguous_mappings" in result
    assert "manual_handling" in result
    assert "all_mappings" in result
    assert "is_mock" in result
    assert "processing_time_seconds" in result


# ===========================================================================
# CONTRACT V1 INTEGRATION TESTS (TC-V1-01..TC-V1-20)
# ===========================================================================


class TestContractV1Integration:

    # TC-V1-01: Valid ContractV1MappingRequest is correctly dispatched
    def test_tc_v1_01_valid_request_dispatched(self):
        """TC-V1-01: Valid ContractV1MappingRequest returns a well-formed response."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(field_id="f_name", label="Full Name", field_type="text")
            ],
            user_values=[
                UserValueDescriptor(value_ref="v_name", source_label="Profile Full Name")
            ],
        )
        result = process_contract_v1(req)
        _assert_v1_response_shape(result)
        assert result["is_mock"] is False
        assert result["processing_time_seconds"] is not None

    # TC-V1-02: process_contract_v1 dispatches to map_contract_v1_fields (not map_resolved_fields)
    def test_tc_v1_02_dispatches_to_map_contract_v1_fields(self):
        """TC-V1-02: map_contract_v1_fields is called; map_resolved_fields is not."""
        req = _make_v1_request(
            fields=[ContractV1Field(field_id="f_name", label="Full Name", field_type="text")],
            user_values=[UserValueDescriptor(value_ref="v_name", source_label="Full Name")],
        )
        with patch("backend.ai.reasoning.process.map_contract_v1_fields", wraps=__import__(
            "backend.ai.reasoning.mapping", fromlist=["map_contract_v1_fields"]
        ).map_contract_v1_fields) as mock_v1, \
             patch("backend.ai.reasoning.process.map_resolved_fields") as mock_legacy:
            process_contract_v1(req)
            assert mock_v1.called
            mock_legacy.assert_not_called()

    # TC-V1-03: Stage C is NOT invoked for Contract V1
    def test_tc_v1_03_stage_c_not_invoked(self):
        """TC-V1-03: Stage C LLM fallback is never called for a Contract V1 request."""
        req = _make_v1_request(
            fields=[ContractV1Field(field_id="f_dob", label="Date of Birth", field_type="date")],
            user_values=[],  # deliberately empty → missing_value → Stage C would normally trigger
        )
        with patch("backend.ai.reasoning.process.StageCEngine") as mock_stage_c_cls:
            process_contract_v1(req)
            mock_stage_c_cls.assert_not_called()

    # TC-V1-04: Response schema is correct (all top-level fields populated)
    def test_tc_v1_04_response_schema_complete(self):
        """TC-V1-04: Response contains all expected FormMappingResponse keys."""
        req = _make_v1_request(
            fields=[ContractV1Field(field_id="f_name", label="Full Name", field_type="text")],
            user_values=[UserValueDescriptor(value_ref="v_name", source_label="Profile Full Name")],
        )
        result = process_contract_v1(req)
        _assert_v1_response_shape(result)
        # Verify specific key types
        assert isinstance(result["suggested_mappings"], list)
        assert isinstance(result["missing_fields"], list)
        assert isinstance(result["ambiguous_mappings"], list)
        assert isinstance(result["manual_handling"], list)
        assert isinstance(result["all_mappings"], list)
        assert isinstance(result["ready_for_review"], bool)

    # TC-V1-05: value=None for every V1 mapping
    def test_tc_v1_05_all_mappings_value_none(self):
        """TC-V1-05: Under Contract V1, every mapping has value=None (no citizen values)."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(field_id="f_name", label="Full Name", field_type="text"),
                ContractV1Field(field_id="f_dob", label="Date of Birth", field_type="date"),
                ContractV1Field(field_id="f_pass", label="Password", field_type="text"),
            ],
            user_values=[
                UserValueDescriptor(value_ref="v_name", source_label="Profile Full Name"),
            ],
        )
        result = process_contract_v1(req)
        for m in result["all_mappings"]:
            assert m["value"] is None, f"Expected value=None on {m['target_field']}, got {m['value']!r}"

    # TC-V1-06: value_ref is strictly request-originated (or None)
    def test_tc_v1_06_value_ref_originates_in_request(self):
        """TC-V1-06: Every returned value_ref exists in the original request's user_values."""
        req = _make_v1_request(
            fields=[ContractV1Field(field_id="f_name", label="Full Name", field_type="text")],
            user_values=[UserValueDescriptor(value_ref="v_name_unique_99", source_label="Profile Full Name")],
        )
        result = process_contract_v1(req)
        allowed_refs = {"v_name_unique_99"}
        for m in result["all_mappings"]:
            if m["value_ref"] is not None:
                assert m["value_ref"] in allowed_refs, (
                    f"Invented ref '{m['value_ref']}' not from request user_values"
                )

    # TC-V1-07: option_ref is always None (M3 performs authoritative option resolution)
    def test_tc_v1_07_option_ref_always_none(self):
        """TC-V1-07: option_ref is None for every V1 mapping (no option guessing)."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(
                    field_id="f_gender",
                    label="Gender",
                    field_type="select",
                    options=[
                        ContractV1Option(option_ref="opt_male", label="Male"),
                        ContractV1Option(option_ref="opt_female", label="Female"),
                    ],
                )
            ],
            user_values=[
                UserValueDescriptor(value_ref="v_gen", source_label="Profile Gender", data_type="select")
            ],
        )
        result = process_contract_v1(req)
        for m in result["all_mappings"]:
            assert m.get("option_ref") is None, (
                f"option_ref must be None, got {m.get('option_ref')!r}"
            )

    # TC-V1-08: Sensitive fields remain manual_handling after pipeline integration
    def test_tc_v1_08_sensitive_fields_route_to_manual_handling(self):
        """TC-V1-08: Aadhaar, PAN, Bank, IFSC → manual_handling; value_ref=None; value=None."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(field_id="f_aadhaar", label="Aadhaar Number", field_type="text"),
                ContractV1Field(field_id="f_pan", label="PAN Card Number", field_type="text"),
                ContractV1Field(field_id="f_bank", label="Bank Account Number", field_type="text"),
                ContractV1Field(field_id="f_ifsc", label="IFSC Code", field_type="text"),
            ],
            user_values=[
                UserValueDescriptor(value_ref="v_aadh", source_label="Aadhaar Number"),
                UserValueDescriptor(value_ref="v_pan", source_label="PAN Card"),
                UserValueDescriptor(value_ref="v_bank", source_label="Bank Account"),
                UserValueDescriptor(value_ref="v_ifsc", source_label="IFSC Code"),
            ],
        )
        result = process_contract_v1(req)
        assert len(result["suggested_mappings"]) == 0
        assert len(result["manual_handling"]) == 4
        assert result["ready_for_review"] is False
        for m in result["manual_handling"]:
            assert m["status"] == FieldMappingStatus.MANUAL_HANDLING.value
            assert m["value_ref"] is None
            assert m["value"] is None
            assert m.get("option_ref") is None
            # Ensure no value references leaked into reasoning
            for ref in ("v_aadh", "v_pan", "v_bank", "v_ifsc"):
                assert ref not in m["reasoning"]

    # TC-V1-09: Missing fields retain missing_value status
    def test_tc_v1_09_missing_fields_retain_status(self):
        """TC-V1-09: Fields with no matching descriptor produce missing_value status."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(field_id="f_dob", label="Date of Birth", field_type="date")
            ],
            user_values=[],
        )
        result = process_contract_v1(req)
        assert len(result["missing_fields"]) == 1
        assert result["missing_fields"][0]["status"] == FieldMappingStatus.MISSING_VALUE.value
        assert result["ready_for_review"] is False

    # TC-V1-10: Ambiguous fields retain ambiguous status
    def test_tc_v1_10_ambiguous_fields_retain_status(self):
        """TC-V1-10: Multiple matching descriptors for one field yield ambiguous status."""
        req = _make_v1_request(
            fields=[ContractV1Field(field_id="f_name", label="Full Name", field_type="text")],
            user_values=[
                UserValueDescriptor(value_ref="v_name_a", source_label="Profile Full Name"),
                UserValueDescriptor(value_ref="v_name_b", source_label="Candidate Name"),
            ],
        )
        result = process_contract_v1(req)
        assert len(result["ambiguous_mappings"]) == 1
        assert result["ambiguous_mappings"][0]["status"] == FieldMappingStatus.AMBIGUOUS.value
        assert result["ready_for_review"] is False

    # TC-V1-11: Unsupported fields retain unsupported status
    def test_tc_v1_11_unsupported_fields_retain_status(self):
        """TC-V1-11: Password/OTP/CAPTCHA fields → unsupported, in manual_handling bucket."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(field_id="f_pass", label="Password", field_type="text")
            ],
            user_values=[
                UserValueDescriptor(value_ref="v_cred", source_label="Password")
            ],
        )
        result = process_contract_v1(req)
        assert len(result["suggested_mappings"]) == 0
        assert len(result["manual_handling"]) == 1
        assert result["manual_handling"][0]["status"] == FieldMappingStatus.UNSUPPORTED.value
        assert result["ready_for_review"] is False

    # TC-V1-12: Manual-handling fields retain manual_handling status (pre-flagged)
    def test_tc_v1_12_manual_handling_fields_retain_status(self):
        """TC-V1-12: Fields pre-flagged with validation.manual_handling=True route correctly."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(
                    field_id="f_custom",
                    label="Custom Upload",
                    field_type="text",
                    validation=FieldValidationMetadata(manual_handling=True),
                )
            ],
            user_values=[],
        )
        result = process_contract_v1(req)
        assert len(result["manual_handling"]) == 1
        assert result["manual_handling"][0]["status"] == FieldMappingStatus.MANUAL_HANDLING.value

    # TC-V1-13: ready_for_review is conservative
    def test_tc_v1_13_ready_for_review_conservative(self):
        """TC-V1-13: ready_for_review=True only when all fields are MAPPED with no issues."""
        # Partial: one field not covered
        req_partial = _make_v1_request(
            fields=[
                ContractV1Field(field_id="f_name", label="Full Name", field_type="text"),
                ContractV1Field(field_id="f_dob", label="Date of Birth", field_type="date"),
            ],
            user_values=[
                UserValueDescriptor(value_ref="v_name", source_label="Profile Full Name")
            ],
        )
        result_partial = process_contract_v1(req_partial)
        assert result_partial["ready_for_review"] is False

        # Complete: all fields covered
        req_complete = _make_v1_request(
            fields=[ContractV1Field(field_id="f_name", label="Full Name", field_type="text")],
            user_values=[UserValueDescriptor(value_ref="v_name", source_label="Profile Full Name")],
        )
        result_complete = process_contract_v1(req_complete)
        assert result_complete["ready_for_review"] is True

    # TC-V1-14: all_mappings contains every mapping exactly once
    def test_tc_v1_14_all_mappings_contains_every_mapping(self):
        """TC-V1-14: all_mappings is the union of all categorized mappings."""
        req = _make_v1_request(
            fields=[
                ContractV1Field(field_id="f_name", label="Full Name", field_type="text"),
                ContractV1Field(field_id="f_dob", label="Date of Birth", field_type="date"),
                ContractV1Field(field_id="f_pass", label="Password", field_type="text"),
            ],
            user_values=[
                UserValueDescriptor(value_ref="v_name", source_label="Profile Full Name")
            ],
        )
        result = process_contract_v1(req)
        all_field_ids = {m["target_field"] for m in result["all_mappings"]}
        assert all_field_ids == {"f_name", "f_dob", "f_pass"}
        # Total in categorized buckets must match all_mappings
        categorized_count = (
            len(result["suggested_mappings"])
            + len(result["missing_fields"])
            + len(result["ambiguous_mappings"])
            + len(result["manual_handling"])
        )
        assert categorized_count == len(result["all_mappings"])

    # TC-V1-15: Empty Contract V1 request is handled cleanly
    def test_tc_v1_15_empty_request_handled_cleanly(self):
        """TC-V1-15: Empty Contract V1 request returns empty response with ready_for_review=True."""
        req = _make_v1_request(fields=[], user_values=[])
        result = process_contract_v1(req)
        _assert_v1_response_shape(result)
        assert result["ready_for_review"] is True
        assert len(result["all_mappings"]) == 0
        assert result["status"] == AIResponseStatus.SUCCESS.value

    # TC-V1-16: Malformed request (wrong type) is rejected with AIInputError
    def test_tc_v1_16_wrong_type_raises_input_error(self):
        """TC-V1-16: Passing a list raises AIInputError; a string also raises AIInputError."""
        with pytest.raises(AIInputError) as exc_info:
            process_contract_v1([{"field_id": "f1"}])
        assert "list" in str(exc_info.value).lower()

        with pytest.raises(AIInputError):
            process_contract_v1("not_a_request")  # type: ignore[arg-type]

    # TC-V1-17: Duplicate field references are rejected
    def test_tc_v1_17_duplicate_field_id_rejected(self):
        """TC-V1-17: Duplicate field_ids in request raise AIInputError (via schema validation)."""
        with pytest.raises(AIInputError):
            process_contract_v1({
                "fields": [
                    {"field_id": "f_name", "label": "Full Name", "field_type": "text"},
                    {"field_id": "f_name", "label": "Full Name Dupe", "field_type": "text"},
                ],
                "user_values": [],
            })

    # TC-V1-18: Duplicate value_refs are rejected
    def test_tc_v1_18_duplicate_value_ref_rejected(self):
        """TC-V1-18: Duplicate value_refs in user_values raise AIInputError."""
        with pytest.raises(AIInputError):
            process_contract_v1({
                "fields": [
                    {"field_id": "f_name", "label": "Full Name", "field_type": "text"},
                ],
                "user_values": [
                    {"value_ref": "v_dup", "source_label": "Full Name"},
                    {"value_ref": "v_dup", "source_label": "Full Name Dupe"},
                ],
            })

    # TC-V1-19: Unsafe metadata is rejected (schema-level safeguards)
    def test_tc_v1_19_unsafe_metadata_rejected(self):
        """TC-V1-19: Forbidden metadata keys and extra request-level keys are rejected.

        ContractV1MappingRequest uses extra='forbid', so unknown top-level keys raise AIInputError.
        ContractV1Field.metadata validator rejects sensitive/DOM keys like 'password', 'selector'.
        Note: extra keys on ContractV1Field itself are silently ignored (Pydantic default) —
        the privacy boundary is enforced at ContractV1MappingRequest level and in metadata validation.
        """
        # Undeclared key at top-level request object (ContractV1MappingRequest has extra='forbid')
        with pytest.raises(AIInputError):
            process_contract_v1({
                "fields": [],
                "user_values": [],
                "selector": "this_key_is_not_in_the_schema",  # extra at request level — forbidden!
            })

        # Sensitive/DOM key inside metadata dict on a field (metadata safety validator)
        with pytest.raises(AIInputError):
            process_contract_v1({
                "fields": [
                    {
                        "field_id": "f_name",
                        "label": "Full Name",
                        "field_type": "text",
                        "metadata": {"password": "should_be_rejected"},  # sensitive key — forbidden!
                    }
                ],
                "user_values": [],
            })

    # TC-V1-20: Error responses do not leak sensitive information
    def test_tc_v1_20_error_does_not_leak_sensitive_info(self):
        """TC-V1-20: AIInputError messages do not echo raw citizen data."""
        try:
            process_contract_v1({
                "fields": [
                    {"field_id": "f_name", "label": "Full Name", "field_type": "text"},
                    {"field_id": "f_name", "label": "Duplicate", "field_type": "text"},
                ],
                "user_values": [
                    {"value_ref": "v_secret_aadhaar_123456789012", "source_label": "Aadhaar"}
                ],
            })
        except AIInputError as exc:
            # Error message must not contain the raw value_ref or any sensitive token
            error_text = str(exc)
            assert "v_secret_aadhaar_123456789012" not in error_text
            assert "123456789012" not in error_text

    # TC-V1-DICT: dict input is accepted when validly structured
    def test_tc_v1_dict_input_accepted(self):
        """Dict representation of ContractV1MappingRequest is accepted and dispatched."""
        result = process_contract_v1({
            "fields": [
                {"field_id": "f_name", "label": "Full Name", "field_type": "text"}
            ],
            "user_values": [
                {"value_ref": "v_name", "source_label": "Profile Full Name"}
            ],
        })
        _assert_v1_response_shape(result)
        assert len(result["suggested_mappings"]) == 1
        assert result["suggested_mappings"][0]["value_ref"] == "v_name"
        assert result["suggested_mappings"][0]["value"] is None


# ===========================================================================
# LEGACY REGRESSION TESTS (TC-LEG-01..TC-LEG-08)
# ===========================================================================


class TestLegacyRegression:

    # TC-LEG-01: Legacy request format still accepted
    def test_tc_leg_01_legacy_format_accepted(self, monkeypatch):
        """TC-LEG-01: process_form_fields still accepts list/dict field format."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        monkeypatch.setenv("AI_USE_MOCK", "false")
        monkeypatch.setenv("ACTIONVANI_AI_USE_MOCK", "false")

        fields = [
            {"name": "full_name", "id": "full_name", "label": "Full Name",
             "type": "text", "selector": "#full_name", "required": True}
        ]
        user_info = {"full_name": "Priya Sharma"}
        result = process_form_fields(fields, user_info)
        assert isinstance(result, dict)
        assert "status" in result
        assert "suggested_mappings" in result
        assert result["is_mock"] is False

    # TC-LEG-02: Legacy mapping still uses raw citizen values
    def test_tc_leg_02_legacy_preserves_raw_values(self, monkeypatch):
        """TC-LEG-02: Legacy pipeline returns actual citizen values in suggested_mappings."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        monkeypatch.setenv("AI_USE_MOCK", "false")
        monkeypatch.setenv("ACTIONVANI_AI_USE_MOCK", "false")

        fields = [
            {"name": "full_name", "id": "full_name", "label": "Full Name",
             "type": "text", "selector": "#full_name"}
        ]
        user_info = {"full_name": "Priya Sharma"}
        result = process_form_fields(fields, user_info)
        # Legacy path DOES return actual citizen value (unlike Contract V1)
        suggested = result["suggested_mappings"]
        assert len(suggested) == 1
        assert suggested[0]["value"] == "Priya Sharma"

    # TC-LEG-03: Legacy Stage C fallback is still wired
    def test_tc_leg_03_legacy_stage_c_wired(self, monkeypatch):
        """TC-LEG-03: Stage C is imported and reachable in the legacy pipeline path."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        monkeypatch.setenv("AI_USE_MOCK", "false")
        monkeypatch.setenv("ACTIONVANI_AI_USE_MOCK", "false")

        # Verify process.py imports StageCEngine (legacy wiring is in place)
        import backend.ai.reasoning.process as process_module
        assert hasattr(process_module, "StageCEngine"), (
            "StageCEngine must be importable from process module (legacy Stage C wiring)"
        )

        # Verify Stage C config flag is accessible (determines whether it runs)
        from backend.ai.common.config import ai_config
        # Stage C enabled flag must be a boolean
        assert isinstance(ai_config.reasoning.stage_c_enabled, bool)

        # Verify that for a fully-resolved legacy request, Stage C is not called
        # (it's only triggered when there are unresolved fields)
        fields = [
            {"name": "full_name", "id": "full_name", "label": "Full Name",
             "type": "text", "selector": "#full_name", "required": True}
        ]
        user_info = {"full_name": "Priya Sharma"}
        with patch("backend.ai.reasoning.process.StageCEngine") as mock_stage_c_cls:
            result = process_form_fields(fields, user_info)
            # For a fully resolved field, Stage C is never instantiated
            mock_stage_c_cls.assert_not_called()
        assert result["is_mock"] is False

    # TC-LEG-04: Legacy mock mode is unchanged
    def test_tc_leg_04_legacy_mock_mode_unchanged(self, monkeypatch):
        """TC-LEG-04: Mock mode still returns is_mock=True for legacy requests."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "true")
        fields = [
            {"name": "name", "id": "name", "label": "Full Name",
             "type": "text", "selector": "#name", "required": True}
        ]
        user_info = {"full_name": "Priya Sharma"}
        result = process_form_fields(fields, user_info)
        assert result["is_mock"] is True
        assert result["processing_time_seconds"] is None

    # TC-LEG-05: Legacy response format remains compatible
    def test_tc_leg_05_legacy_response_format_compatible(self, monkeypatch):
        """TC-LEG-05: Legacy response dict has all expected FormMappingResponse keys."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        monkeypatch.setenv("AI_USE_MOCK", "false")

        fields = [
            {"name": "full_name", "id": "full_name", "label": "Full Name",
             "type": "text", "selector": "#full_name"}
        ]
        result = process_form_fields(fields, {"full_name": "Priya"})
        for key in ("status", "ready_for_review", "suggested_mappings",
                    "missing_fields", "ambiguous_mappings", "manual_handling",
                    "all_mappings", "is_mock", "processing_time_seconds"):
            assert key in result, f"Missing key: {key}"

    # TC-LEG-06: process_form_fields still raises AIInputError for wrong types
    def test_tc_leg_06_legacy_input_validation_preserved(self):
        """TC-LEG-06: Legacy input validation still raises AIInputError for wrong types."""
        with pytest.raises(AIInputError):
            process_form_fields("not a list", {})
        with pytest.raises(AIInputError):
            process_form_fields([], "not a dict")

    # TC-LEG-07: Contract V1 dispatch does NOT alter legacy mapping decisions
    def test_tc_leg_07_v1_does_not_affect_legacy_decisions(self, monkeypatch):
        """TC-LEG-07: Calling process_contract_v1 has no side-effect on subsequent legacy calls."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        monkeypatch.setenv("AI_USE_MOCK", "false")
        monkeypatch.setenv("ACTIONVANI_AI_USE_MOCK", "false")

        # Call V1 first
        v1_result = process_contract_v1(
            _make_v1_request(
                fields=[ContractV1Field(field_id="f_name", label="Full Name", field_type="text")],
                user_values=[UserValueDescriptor(value_ref="v_name", source_label="Profile Full Name")],
            )
        )
        assert v1_result["suggested_mappings"][0]["value"] is None  # V1: no citizen value

        # Then call legacy
        legacy_result = process_form_fields(
            [{"name": "full_name", "id": "full_name", "label": "Full Name",
              "type": "text", "selector": "#full_name"}],
            {"full_name": "Priya Sharma"},
        )
        # Legacy still returns actual citizen value
        assert legacy_result["suggested_mappings"][0]["value"] == "Priya Sharma"

    # TC-LEG-08: target_field and field_id synchronized in V1 response
    def test_tc_leg_08_v1_target_field_synced(self):
        """TC-LEG-08: target_field and field_id are equal and match request field_id."""
        req = _make_v1_request(
            fields=[ContractV1Field(field_id="f_dob_unique", label="Date of Birth", field_type="date")],
            user_values=[],
        )
        result = process_contract_v1(req)
        for m in result["all_mappings"]:
            assert m["target_field"] == "f_dob_unique"
            assert m["field_id"] == "f_dob_unique"
