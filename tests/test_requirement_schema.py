from __future__ import annotations

import pytest

from src.services.requirement_schema import (
    RequirementBudget,
    RequirementConstraint,
    RequirementEvidence,
    RequirementSchema,
    RequirementSourceFile,
)


def test_requirement_schema_from_dict_normalizes_and_round_trips() -> None:
    schema = RequirementSchema.from_dict(
        {
            "request_id": " req-001 ",
            "source_file": {
                "name": " requirement.PDF ",
                "type": "application/pdf",
                "path": "./uploads/spec.PDF",
                "size_bytes": "1234",
                "page_count": "12",
            },
            "device_type": "Monitor",
            "context": "Office",
            "quantity": "10",
            "budget": {"value": "5,000,000", "currency": "vnd"},
            "must_have": [
                {"field_name": "Screen Size", "operator": ">=", "value": "27", "unit": "Inch"},
            ],
            "should_have": [
                {"field": "Refresh rate", "op": "gte", "value": 75, "unit": "hz", "weight": "0.6"},
            ],
            "exclusions": [
                {"field": "Panel type", "op": "not in", "value": ["TN"]},
            ],
            "missing_info": [" price ceiling "],
            "confidence": "0.9",
            "parser_version": 3,
        }
    )

    assert schema.request_id == "req-001"
    assert schema.device_type == "Monitor"
    assert schema.context == "Office"
    assert schema.quantity == 10
    assert schema.confidence == 0.9
    assert schema.metadata == {"parser_version": 3}
    assert schema.source_file == RequirementSourceFile(
        name="requirement.PDF",
        type="pdf",
        path="./uploads/spec.PDF",
        size_bytes=1234,
        page_count=12,
        metadata={},
    )
    assert schema.budget == RequirementBudget(max_value=5_000_000, currency="VND")
    assert schema.must_have == (
        RequirementConstraint(field="screen_size", op="gte", value="27", unit="Inch"),
    )
    assert schema.should_have == (
        RequirementConstraint(field="refresh_rate", op="gte", value=75, unit="hz", weight=0.6),
    )
    assert schema.exclusions == (
        RequirementConstraint(field="panel_type", op="not_in", value=["TN"]),
    )
    assert schema.missing_info == ("price ceiling",)

    payload = schema.to_dict()
    assert payload["source_file"]["type"] == "pdf"
    assert payload["source_file"]["size_bytes"] == 1234
    assert payload["budget"]["max_value"] == 5_000_000
    assert payload["must_have"][0]["field"] == "screen_size"
    assert payload["must_have"][0]["op"] == "gte"
    assert payload["should_have"][0]["weight"] == 0.6
    assert payload["exclusions"][0]["op"] == "not_in"
    assert payload["metadata"] == {"parser_version": 3}

    assert RequirementSchema.from_dict(payload) == schema


def test_requirement_schema_can_be_created_without_budget() -> None:
    schema = RequirementSchema.from_dict(
        {
            "request_id": "req-no-budget",
            "device_type": "Camera",
            "must_have": [
                {"field": "resolution", "op": "gte", "value": "1920x1080"},
            ],
        }
    )

    assert schema.request_id == "req-no-budget"
    assert schema.budget is None
    assert schema.must_have[0].field == "resolution"
    assert schema.to_dict()["budget"] is None


def test_requirement_evidence_normalizes_status_and_field() -> None:
    evidence = RequirementEvidence.from_dict(
        {
            "field_name": "Screen Size",
            "value": "27 inch",
            "source": "datasheet",
            "status": "VERIFIED",
            "confidence": "1",
        }
    )

    assert evidence.field == "screen_size"
    assert evidence.status == "verified"
    assert evidence.confidence == 1.0
    assert evidence.to_dict()["field"] == "screen_size"


@pytest.mark.parametrize("bad_confidence", [-0.1, 1.1])
def test_requirement_schema_rejects_invalid_confidence(bad_confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence must be between 0 and 1"):
        RequirementSchema(request_id="req-1", confidence=bad_confidence)


def test_requirement_constraint_rejects_invalid_operator_and_weight() -> None:
    with pytest.raises(ValueError, match="Unsupported operator"):
        RequirementConstraint(field="price", op="approximately", value=1)

    with pytest.raises(ValueError, match="weight must be between 0 and 1"):
        RequirementConstraint(field="price", op="gte", value=1, weight=1.2)
