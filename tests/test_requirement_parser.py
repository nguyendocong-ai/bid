from __future__ import annotations

from src.services.datasheet_normalized_specs import NormalizedDatasheetSpecEntry
from src.services.requirement_parser import TechnicalRequirementParser
from src.services.requirement_schema import RequirementSourceFile


def test_technical_requirement_parser_builds_schema_from_single_monitor_block() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-monitor",
        raw_text="""
        YEU CAU KY THUAT
        1 Man hinh giam sat 27 inch
        - Do phan giai: 3840 x 2160
        - Do sang: 350 nits
        - Tan so quet: 60 Hz
        """,
        requested_product_type="Monitor",
        source_file=RequirementSourceFile(name="spec.pdf", type="application/pdf"),
    )

    assert result.request_id == "req-monitor"
    assert result.product_type == "Monitor"
    assert result.source_file == RequirementSourceFile(name="spec.pdf", type="pdf")
    assert len(result.blocks) == 1

    block = result.blocks[0]
    assert block.index == 1
    assert block.product_type == "Monitor"
    assert block.schema.request_id == "req-monitor"
    assert block.schema.device_type == "Monitor"
    assert block.schema.confidence > 0.0

    constraints = {item.field: item for item in block.schema.must_have}
    assert constraints["screen_size_inch"].op == "eq"
    assert constraints["screen_size_inch"].value == 27
    assert constraints["screen_size_inch"].unit == "inch"
    assert constraints["resolution"].op == "eq"
    assert constraints["resolution"].value == "3840 x 2160"
    assert constraints["brightness_nits"].op == "gte"
    assert constraints["brightness_nits"].value == 350
    assert constraints["refresh_rate_hz"].op == "gte"
    assert constraints["refresh_rate_hz"].value == 60
    assert block.schema.metadata["block_index"] == 1
    assert block.schema.metadata["normalized_specs"]


def test_technical_requirement_parser_splits_multiple_device_blocks() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-multi",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 1920 x 1080
        2 Man hinh 32 inch
        - Do phan giai: 3840 x 2160
        """,
        requested_product_type="Monitor",
    )

    assert [block.index for block in result.blocks] == [1, 2]
    assert [block.schema.request_id for block in result.blocks] == [
        "req-multi#device-1",
        "req-multi#device-2",
    ]

    first_constraints = {item.field: item.value for item in result.blocks[0].schema.must_have}
    second_constraints = {item.field: item.value for item in result.blocks[1].schema.must_have}

    assert first_constraints["screen_size_inch"] == 27
    assert first_constraints["resolution"] == "1920 x 1080"
    assert second_constraints["screen_size_inch"] == 32
    assert second_constraints["resolution"] == "3840 x 2160"


def test_technical_requirement_parser_uses_requested_product_type_for_generic_blocks() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-override",
        raw_text="""
        1 Thiet bi
        - Do phan giai: 1920 x 1080
        - Do sang: 300 nits
        """,
        requested_product_type="Monitor",
    )

    assert len(result.blocks) == 1

    block = result.blocks[0]
    assert block.product_type == "Monitor"
    assert block.schema.device_type == "Monitor"
    assert {item.field for item in block.schema.must_have} >= {"resolution", "brightness_nits"}


def test_technical_requirement_parser_keeps_soft_cue_technical_specs_as_must_have() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-soft",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        - Uu tien tan so quet: 75 Hz
        """,
        requested_product_type="Monitor",
    )

    block = result.blocks[0]
    must_have = {item.field: item for item in block.schema.must_have}

    assert must_have["refresh_rate_hz"].op == "gte"
    assert must_have["refresh_rate_hz"].value == 75
    assert not block.schema.exclusions
    assert not block.schema.should_have
    assert block.schema.metadata["constraint_classification"][-1]["classification"] == "must_have"


def test_technical_requirement_parser_keeps_additional_soft_cues_on_specs_as_must_have() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-soft-extra",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        - De xuat tan so quet: 75 Hz
        - Nen co do sang: 350 nits
        """,
        requested_product_type="Monitor",
    )

    block = result.blocks[0]
    must_have = {item.field: item for item in block.schema.must_have}

    assert must_have["refresh_rate_hz"].value == 75
    assert must_have["brightness_nits"].value == 350
    assert not block.schema.should_have


def test_technical_requirement_parser_only_uses_should_have_for_explicit_brand_preferences() -> None:
    parser = TechnicalRequirementParser()

    must_have, should_have, exclusions, classification_details = parser._classify_constraints(
        normalized_specs=(
            NormalizedDatasheetSpecEntry(
                field_name="brand",
                display_label="Brand",
                value="LG",
                normalized_value="LG",
                value_kind="enum",
                comparator="exact",
                source_label="Thuong hieu",
            ),
        ),
        technical_spec_text="- Uu tien thuong hieu: LG",
    )

    assert not must_have
    assert not exclusions
    assert should_have[0].field == "brand"
    assert should_have[0].value == "LG"
    assert should_have[0].weight == 0.6
    assert classification_details[0]["classification"] == "should_have"


def test_technical_requirement_parser_classifies_exclusion_constraints_conservatively() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-exclusion",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        - Khong chap nhan tam nen: TN
        - Tan so quet: 60 Hz
        """,
        requested_product_type="Monitor",
    )

    block = result.blocks[0]
    must_have_fields = {item.field for item in block.schema.must_have}
    exclusions = {item.field: item for item in block.schema.exclusions}

    assert "panel_type" not in must_have_fields
    assert exclusions["panel_type"].op == "contains"
    assert exclusions["panel_type"].value == "TN"
    assert "refresh_rate_hz" in must_have_fields
    assert not block.schema.should_have
    assert any(
        item["field"] == "panel_type" and item["classification"] == "exclusions"
        for item in block.schema.metadata["constraint_classification"]
    )


def test_technical_requirement_parser_recognizes_additional_exclusion_cues() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-exclusion-extra",
        raw_text="""
        1 Man hinh 27 inch
        - Khong duoc phep tam nen: TN
        - Loai bo cong nghe: CRT
        """,
        requested_product_type="Monitor",
    )

    block = result.blocks[0]
    exclusion_fields = {item.field for item in block.schema.exclusions}

    assert "panel_type" in exclusion_fields
    assert any(
        item["field"] == "panel_type" and item["classification"] == "exclusions"
        for item in block.schema.metadata["constraint_classification"]
    )


def test_technical_requirement_parser_keeps_minimum_requirements_as_must_have() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-minimum",
        raw_text="""
        1 Man hinh 27 inch
        - Do sang toi thieu: 500 nits
        """,
        requested_product_type="Monitor",
    )

    block = result.blocks[0]
    must_have = {item.field: item for item in block.schema.must_have}

    assert must_have["brightness_nits"].op == "gte"
    assert must_have["brightness_nits"].value == 500
    assert not block.schema.should_have
    assert not block.schema.exclusions
