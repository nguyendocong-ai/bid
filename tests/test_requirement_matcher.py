from __future__ import annotations

from typing import Any

from src.services.requirement_matcher import RequirementMatcher
from src.services.requirement_schema import RequirementConstraint, RequirementSchema


def _candidate_entry(
    *,
    field_name: str,
    value: Any,
    normalized_value: Any | None = None,
    display_label: str | None = None,
    source_label: str | None = None,
    unit: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "field_name": field_name,
        "value": value,
        "normalized_value": value if normalized_value is None else normalized_value,
    }
    if display_label is not None:
        payload["display_label"] = display_label
    if source_label is not None:
        payload["source_label"] = source_label
    if unit is not None:
        payload["unit"] = unit
    return payload


def test_requirement_matcher_passes_hard_constraints_and_scores_soft_preferences() -> None:
    matcher = RequirementMatcher()
    schema = RequirementSchema(
        request_id="req-1",
        device_type="Monitor",
        must_have=(
            RequirementConstraint(field="screen_size_inch", op="eq", value=27, unit="inch"),
            RequirementConstraint(field="brightness_nits", op="gte", value=350, unit="nits"),
        ),
        should_have=(
            RequirementConstraint(field="panel_type", op="contains", value="ips", weight=0.6),
            RequirementConstraint(field="refresh_rate_hz", op="gte", value=75, unit="Hz", weight=0.4),
        ),
    )

    result = matcher.evaluate(
        schema=schema,
        candidate_normalized_specs=[
            _candidate_entry(field_name="screen_size_inch", value="27 inch", normalized_value="27"),
            _candidate_entry(field_name="brightness_nits", value="400 nits", normalized_value="400"),
            _candidate_entry(field_name="panel_type", value="IPS Black", normalized_value="ips black"),
            _candidate_entry(field_name="refresh_rate_hz", value="75 Hz", normalized_value="75"),
        ],
    )

    assert result.passed is True
    assert result.fully_matched is True
    assert result.has_unknown_constraints is False
    assert result.matched_constraints == 2
    assert result.missing_constraints == 0
    assert result.mismatched_constraints == 0
    assert result.exclusion_violations == 0
    assert result.soft_score == 1.0
    assert result.evidence_quality > 0.0
    assert {item.status for item in result.details} >= {"matched", "soft_matched"}


def test_requirement_matcher_reports_missing_mismatch_and_exclusion_violation() -> None:
    matcher = RequirementMatcher()
    schema = RequirementSchema(
        request_id="req-2",
        device_type="Monitor",
        must_have=(
            RequirementConstraint(field="resolution", op="eq", value="3840 x 2160"),
            RequirementConstraint(field="brightness_nits", op="gte", value=350, unit="nits"),
        ),
        exclusions=(
            RequirementConstraint(field="panel_type", op="contains", value="tn"),
        ),
    )

    result = matcher.evaluate(
        schema=schema,
        candidate_normalized_specs=[
            _candidate_entry(field_name="resolution", value="1920 x 1080"),
            _candidate_entry(field_name="panel_type", value="TN"),
        ],
    )

    assert result.passed is False
    assert result.fully_matched is False
    assert result.matched_constraints == 0
    assert result.missing_constraints == 1
    assert result.mismatched_constraints == 1
    assert result.exclusion_violations == 1
    assert result.total_constraints == 3
    assert {item.status for item in result.details} >= {"missing", "mismatched", "violation"}


def test_requirement_matcher_supports_between_regex_and_exists() -> None:
    matcher = RequirementMatcher()
    schema = RequirementSchema(
        request_id="req-3",
        device_type="Server",
        must_have=(
            RequirementConstraint(field="warranty_months", op="between", value=(24, 36)),
            RequirementConstraint(field="operating_system", op="regex", value=r"windows\s+server"),
            RequirementConstraint(field="cpu_model", op="exists", value=True),
        ),
    )

    result = matcher.evaluate(
        schema=schema,
        candidate_normalized_specs=[
            _candidate_entry(field_name="warranty_months", value="36 months", normalized_value="36"),
            _candidate_entry(field_name="operating_system", value="Windows Server 2022"),
            _candidate_entry(field_name="cpu_model", value="Intel Xeon Silver 4410Y"),
        ],
    )

    assert result.passed is True
    assert result.fully_matched is True
    assert result.matched_constraints == 3
    assert result.missing_constraints == 0
    assert result.mismatched_constraints == 0


def test_requirement_matcher_applies_regex_to_normalized_candidate_text() -> None:
    matcher = RequirementMatcher()
    schema = RequirementSchema(
        request_id="req-cpu-regex",
        device_type="Computer",
        must_have=(
            RequirementConstraint(
                field="cpu_model",
                op="regex",
                value=r"(?:\b8600g\b|\b(?:core\s*i5\b.*\bi5[- ]?(?:1[4-9]|[2-9]\d)\d{3}[a-z]{0,2}|\bi5[- ]?(?:1[4-9]|[2-9]\d)\d{3}[a-z]{0,2})\b)",
            ),
        ),
    )

    result = matcher.evaluate(
        schema=schema,
        candidate_normalized_specs=[
            _candidate_entry(field_name="cpu_model", value="Intel® Core™ i5 i5-14500"),
        ],
    )

    assert result.passed is True
    assert result.fully_matched is True
    assert result.matched_constraints == 1
    assert result.mismatched_constraints == 0


def test_requirement_matcher_treats_missing_as_unknown_instead_of_immediate_failure() -> None:
    matcher = RequirementMatcher()
    schema = RequirementSchema(
        request_id="req-4",
        device_type="Monitor",
        must_have=(
            RequirementConstraint(field="resolution", op="eq", value="3840 x 2160"),
            RequirementConstraint(field="brightness_nits", op="gte", value=350, unit="nits"),
        ),
    )

    result = matcher.evaluate(
        schema=schema,
        candidate_normalized_specs=[
            _candidate_entry(field_name="resolution", value="3840 x 2160"),
        ],
    )

    assert result.passed is True
    assert result.fully_matched is False
    assert result.has_unknown_constraints is True
    assert result.matched_constraints == 1
    assert result.missing_constraints == 1
    assert result.mismatched_constraints == 0


def test_requirement_matcher_uses_best_candidate_when_field_has_multiple_values() -> None:
    matcher = RequirementMatcher()
    schema = RequirementSchema(
        request_id="req-5",
        device_type="Monitor",
        must_have=(
            RequirementConstraint(field="brightness_nits", op="gte", value=350, unit="nits"),
        ),
    )

    result = matcher.evaluate(
        schema=schema,
        candidate_normalized_specs=[
            _candidate_entry(
                field_name="brightness_nits",
                value="300 nits typical",
                normalized_value="300",
                display_label="Brightness",
                source_label="Marketing highlight",
                unit="nits",
            ),
            _candidate_entry(
                field_name="brightness_nits",
                value="400 nits",
                normalized_value="400",
                display_label="Brightness",
                source_label="Panel specification",
                unit="nits",
            ),
        ],
    )

    assert result.passed is True
    assert result.matched_constraints == 1
    assert result.mismatched_constraints == 0
    detail = next(item for item in result.details if item.field == "brightness_nits")
    assert detail.status == "matched"
    assert detail.actual_value == "400 nits"
    assert detail.actual_normalized_value == "400"
    assert detail.actual_source_label == "Panel specification"
    assert detail.actual_display_label == "Brightness"
    assert detail.actual_unit == "nits"
    assert result.evidence_quality >= 0.95


def test_requirement_matcher_preserves_boolean_candidate_values() -> None:
    matcher = RequirementMatcher()
    schema = RequirementSchema(
        request_id="req-6",
        device_type="Camera",
        must_have=(
            RequirementConstraint(field="poe_support", op="eq", value=True),
        ),
    )

    result = matcher.evaluate(
        schema=schema,
        candidate_normalized_specs=[
            _candidate_entry(
                field_name="poe_support",
                value="PoE",
                normalized_value=True,
                display_label="PoE",
                source_label="Connectivity",
            ),
        ],
    )

    assert result.passed is True
    detail = next(item for item in result.details if item.field == "poe_support")
    assert detail.status == "matched"
    assert detail.actual_value == "PoE"
    assert detail.actual_normalized_value is True
    assert result.evidence_quality > 0.0
