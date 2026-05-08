from __future__ import annotations

import re

from src.ai.device_matcher import DeviceSpecBlock
from src.ai.spec_extractor import SpecExtractionResult
from src.files.structured_document import StructuredDocument, StructuredRow
from src.services.datasheet_relevance import normalize_for_spec_match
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


def test_technical_requirement_parser_keeps_monitor_connector_display_text_together() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-monitor-connectors",
        raw_text=(
            "Cổng kết nối của màn hình: cổng kết nối - phía sau màn hình: RJ45x1, "
            "USB type A x 2, - HDMI x 1, Audio out. - Cổng kết nối phía trước màn hình: "
            "TOUCH - USB, TYPE-C, HDMI, USB type A"
        ),
    )

    assert result.product_type == "Monitor"
    assert "Cổng kết nối phía sau màn hình: RJ45 x 1, USB type A x 2, HDMI x 1, Audio out" in result.display_technical_spec_text
    assert "Cổng kết nối phía trước màn hình: TOUCH USB, TYPE-C, HDMI, USB type A" in result.display_technical_spec_text
    assert "\nCổng\n" not in f"\n{result.display_technical_spec_text}\n"
    assert "\nkết nối của\n" not in f"\n{result.display_technical_spec_text}\n"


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


def test_technical_requirement_parser_splits_computer_bundle_with_monitor_component() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-computer-bundle",
        raw_text="""
        1 Bộ máy tính để bàn
        - Bộ vi xử lý: Intel Core i7-14700
        - Bộ nhớ: 16GB DDR5
        - 512 GB SSD
        - Monitor 23.8 inches: 1920 x 1080 100Hz, Anti-glare, 1 x HDMI
        """,
    )

    assert [block.index for block in result.blocks] == [1, 2]
    assert [block.product_type for block in result.blocks] == ["Computer", "Monitor"]
    assert result.blocks[0].label == "Bộ máy tính để bàn"
    assert result.blocks[1].label in {"Màn hình", "Monitor"}

    computer_fields = {item.field for item in result.blocks[0].schema.must_have}
    monitor_fields = {item.field for item in result.blocks[1].schema.must_have}

    assert "cpu_model" in computer_fields
    assert "screen_size_inch" not in computer_fields
    assert "screen_size_inch" in monitor_fields
    assert "resolution" in monitor_fields
    assert result.blocks[0].schema.request_id == "req-computer-bundle#device-1"
    assert result.blocks[1].schema.request_id == "req-computer-bundle#device-2"


def test_technical_requirement_parser_does_not_split_laptop_into_separate_monitor_bundle() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-laptop",
        raw_text="""
        1 Máy tính xách tay loại 1 Máy tính xách tay
        - Bộ xử lý: 10 cores
        - Màn hình 15.6 inch FHD
        - Bộ nhớ trong 16GB DDR5
        - Ổ cứng 512GB SSD
        """,
    )

    assert [block.index for block in result.blocks] == [1]
    assert result.blocks[0].product_type == "Computer"


def test_technical_requirement_parser_ignores_introductory_procurement_sections() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-procurement-intro",
        raw_text="""
        1. Gioi thieu chung ve du toan mua sam goi thau
        Noi dung nay mo ta thong tin chung va pham vi mua sam.
        2. Thong tin goi thau
        Goi thau duoc thuc hien tai Ha Noi.
        3. Yeu cau ky thuat
        1 May in den trang
        - Toc do in 40 trang/phut
        - Kho giay A4
        """,
    )

    assert [block.index for block in result.blocks] == [1]
    assert result.blocks[0].label == "May in den trang"
    assert result.blocks[0].product_type == "Printer"


def test_requirement_parser_prefers_filtered_parse_candidate_over_noisy_source_candidate(monkeypatch) -> None:
    parser = TechnicalRequirementParser()
    raw_text = """
    CHUONG V. YEU CAU VE KY THUAT
    1.1. Gioi thieu chung ve du toan mua sam goi thau
    1 May in den trang
    - Toc do in 40 trang/phut
    """.strip()
    filtered_text = """
    1 May in den trang
    - Toc do in 40 trang/phut
    """.strip()

    monkeypatch.setattr(
        parser._spec_extractor,
        "extract",
        lambda text: SpecExtractionResult(product_type="Printer", technical_spec_text=filtered_text),
    )

    def _normalize_multiline(value: str) -> str:
        return "\n".join(line.strip() for line in str(value or "").splitlines() if line.strip())

    def fake_extract_device_blocks(*, technical_spec_text: str, fallback_product_type: str):
        normalized_text = _normalize_multiline(technical_spec_text)
        if normalized_text == _normalize_multiline(filtered_text):
            return [
                DeviceSpecBlock(
                    index=1,
                    label="May in den trang",
                    text=filtered_text,
                    product_type="Printer",
                )
            ]
        if normalized_text == _normalize_multiline(raw_text):
            return [
                DeviceSpecBlock(
                    index=1,
                    label="# CHUONG V. YEU CAU VE KY THUAT",
                    text=raw_text,
                    product_type="Printer",
                )
            ]
        raise AssertionError(f"unexpected technical_spec_text: {technical_spec_text}")

    monkeypatch.setattr(parser._device_matcher, "extract_device_blocks", fake_extract_device_blocks)

    result = parser.parse_text(
        request_id="req-candidate-filtered",
        raw_text=raw_text,
    )

    assert result.technical_spec_text == filtered_text
    assert [block.label for block in result.blocks] == ["May in den trang"]


def test_requirement_parser_prefers_filtered_candidate_when_source_has_fragmented_spec_labels(monkeypatch) -> None:
    parser = TechnicalRequirementParser()
    raw_text = """
    1 Case may tinh dong bo May 20
    + 4Tb: loai sata (chuyen camera)
    3 Tong quan
    Video Engine Hinh anh: Crystal Processor 4K
    10 Hat mang RJ45 cai 126
    """.strip()
    filtered_text = """
    1 Case may tinh dong bo May 20
    - CPU: Intel Core i5
    3 Man hinh Tivi Cai 20
    - Do phan giai: 4K
    10 Hat mang RJ45 cai 126
    - Dau noi ma vang 24K
    """.strip()

    monkeypatch.setattr(
        parser._spec_extractor,
        "extract",
        lambda text: SpecExtractionResult(product_type="Computer", technical_spec_text=filtered_text),
    )
    monkeypatch.setattr(
        parser,
        "_post_process_device_blocks",
        lambda *, device_blocks, fallback_product_type: device_blocks,
    )

    def _normalize_multiline(value: str) -> str:
        return "\n".join(line.strip() for line in str(value or "").splitlines() if line.strip())

    filtered_blocks = [
        DeviceSpecBlock(
            index=1,
            label="Case may tinh dong bo May 20",
            text="""
            1 Case may tinh dong bo May 20
            - CPU: Intel Core i5
            """.strip(),
            product_type="Computer",
        ),
        DeviceSpecBlock(
            index=3,
            label="Man hinh Tivi Cai 20",
            text="""
            3 Man hinh Tivi Cai 20
            - Do phan giai: 4K
            """.strip(),
            product_type="Monitor",
        ),
        DeviceSpecBlock(
            index=10,
            label="Hat mang RJ45 cai 126",
            text="""
            10 Hat mang RJ45 cai 126
            - Dau noi ma vang 24K
            """.strip(),
            product_type="Cable",
        ),
    ]
    noisy_source_blocks = [
        *filtered_blocks,
        DeviceSpecBlock(
            index=2,
            label="4Tb: loai sata (chuyen camera)",
            text="+ 4Tb: loai sata (chuyen camera)",
            product_type="Camera",
        ),
        DeviceSpecBlock(
            index=4,
            label="Tong quan",
            text="3 Tong quan\nVideo Engine Hinh anh: Crystal Processor 4K",
            product_type="Hardware equipment",
        ),
        DeviceSpecBlock(
            index=5,
            label="Video Engine Hinh anh: Crystal Processor 4K",
            text="Video Engine Hinh anh: Crystal Processor 4K",
            product_type="Monitor",
        ),
    ]

    def fake_extract_device_blocks(*, technical_spec_text: str, fallback_product_type: str):
        normalized_text = _normalize_multiline(technical_spec_text)
        if normalized_text == _normalize_multiline(filtered_text):
            return list(filtered_blocks)
        if normalized_text == _normalize_multiline(raw_text):
            return list(noisy_source_blocks)
        raise AssertionError(f"unexpected technical_spec_text: {technical_spec_text}")

    monkeypatch.setattr(parser._device_matcher, "extract_device_blocks", fake_extract_device_blocks)

    result = parser.parse_text(
        request_id="req-candidate-fragmented-source",
        raw_text=raw_text,
    )

    assert result.technical_spec_text == filtered_text
    assert [block.label for block in result.blocks] == [
        "Case may tinh dong bo May 20",
        "Man hinh Tivi Cai 20",
        "Hat mang RJ45 cai 126",
    ]


def test_requirement_parser_prefers_structured_document_candidate_over_noisy_text_candidates(monkeypatch) -> None:
    parser = TechnicalRequirementParser()
    raw_text = """
    CHUONG V. YEU CAU VE KY THUAT
    1.1. Gioi thieu chung ve du toan mua sam goi thau
    1 May in den trang
    - Toc do in 40 trang/phut
    """.strip()
    structured_document = StructuredDocument(
        source_format="docx",
        archetype="technical_spec_table",
        rows=(
            StructuredRow(
                row_type="device_item",
                index="1",
                label="May in den trang",
                spec_lines=("Toc do in 40 trang/phut",),
            ),
        ),
    )

    monkeypatch.setattr(
        parser._spec_extractor,
        "extract",
        lambda text: SpecExtractionResult(product_type="Printer", technical_spec_text=raw_text),
    )
    monkeypatch.setattr(
        parser._device_matcher,
        "extract_device_blocks",
        lambda **kwargs: [
            DeviceSpecBlock(
                index=1,
                label="# CHUONG V. YEU CAU VE KY THUAT",
                text=raw_text,
                product_type="Printer",
            )
        ],
    )

    result = parser.parse_text(
        request_id="req-candidate-structured",
        raw_text=raw_text,
        structured_document=structured_document,
    )

    assert [block.label for block in result.blocks] == ["May in den trang"]
    assert result.technical_spec_text == "May in den trang\nToc do in 40 trang/phut"


def test_technical_requirement_parser_enriches_unlabeled_computer_block_from_display_text() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-computer-monitoring",
        raw_text="""
        1 Bộ máy tính theo dõi hệ thống
        - Bộ xử lý AMD RyzenTM 5 Pro 8600G (4.35 GHz up to 5.00GHz) hoặc core i5 thế hệ 14 trở lên (tối thiểu 14 core và 20 luồng, 5.00GHz)
        - Nguồn tối thiểu 300W
        - Windows 11 Pro 64bit, English
        - 1x16 GB DDR5-5200MHz
        - 256 GB SSD M.2 PCIe Gen3x4
        - Video Card AMD/ Gigabyte Radeon RX6400 4GB GDDR6
        - Ports: 1 x displayport to HDMI adapter
        - 2.4GHz Wireless Combo Keyboard & Mouse
        """,
    )

    assert len(result.blocks) == 1
    block = result.blocks[0]
    must_have = {item.field: item for item in block.schema.must_have}

    assert block.product_type == "Computer"
    assert must_have["cpu_model"].op == "regex"
    assert "8600g" in must_have["cpu_model"].value.lower()
    assert "i5" in must_have["cpu_model"].value.lower()
    assert re.search(
        must_have["cpu_model"].value,
        normalize_for_spec_match("Intel® Core™ i5 i5-14500"),
        re.IGNORECASE,
    )
    assert must_have["memory_ram_gb"].value == 16
    assert must_have["storage_capacity_gb"].value == 256
    assert must_have["graphics_model"].value == "AMD/ Gigabyte Radeon RX6400 4GB GDDR6"
    assert must_have["operating_system"].value == "11 Pro 64bit, English"
    assert must_have["power_supply_w"].value == 300


def test_technical_requirement_parser_builds_multiple_camera_constraints_from_unlabeled_lines() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-camera",
        raw_text="""
        2 Camera giám sát
        - Độ phân giải 4MP @1/2.9" CMOS cảm biến hình ảnh
        - Tiêu cự: 3.6mm
        - Tầm nhìn ban đêm : 50m hồng ngoại, 50m đèn trợ sáng
        - 12VDC, PoE
        - Kim loại, IP67
        """,
        requested_product_type="Camera",
        source_file=RequirementSourceFile(name="camera.pdf", type="application/pdf"),
    )

    assert len(result.blocks) == 1
    block = result.blocks[0]
    must_have = {item.field: item for item in block.schema.must_have}
    should_have = {item.field: item for item in block.schema.should_have}

    assert block.product_type == "Camera"
    assert {item.field for item in block.schema.must_have} == {
        "resolution",
        "sensor_format",
        "focal_length_mm",
        "ir_range_m",
    }
    assert must_have["resolution"].value == "4 MP"
    assert must_have["sensor_format"].value == '1/2.9"'
    assert must_have["focal_length_mm"].value == 3.6
    assert must_have["ir_range_m"].value == 50
    assert {item.field for item in block.schema.should_have} == {
        "poe_support",
        "protection_rating",
    }
    assert should_have["poe_support"].value is True
    assert should_have["poe_support"].weight == 0.45
    assert should_have["protection_rating"].value == "IP67"
    assert should_have["protection_rating"].weight == 0.45


def test_technical_requirement_parser_extracts_frame_rate_from_compound_camera_sensor_line() -> None:
    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-camera-compound",
        raw_text="""
        1 Camera giám sát
        - Cảm biến: 1/2.9" 4MP PS CMOS, 4 MP (2688 x 1520) @25/30 fps
        """,
        requested_product_type="Camera",
        source_file=RequirementSourceFile(name="camera-compound.pdf", type="application/pdf"),
    )

    assert len(result.blocks) == 1
    block = result.blocks[0]
    must_have = {item.field: item for item in block.schema.must_have}
    should_have = {item.field: item for item in block.schema.should_have}

    assert must_have["resolution"].value == "4 MP"
    assert must_have["sensor_format"].value == '1/2.9"'
    assert should_have["frame_rate_fps"].value == 30
    assert should_have["frame_rate_fps"].weight == 0.3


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


def test_requirement_parser_post_process_splits_nested_multi_item_block() -> None:
    parser = TechnicalRequirementParser()

    blocks = parser._post_process_device_blocks(
        device_blocks=[
            DeviceSpecBlock(
                index=1,
                label="Man hinh 27 inch",
                text="""
                1 Man hinh 27 inch
                - Do phan giai: 1920 x 1080
                2 Man hinh 32 inch
                - Do phan giai: 3840 x 2160
                """.strip(),
                product_type="Monitor",
            )
        ],
        fallback_product_type="Monitor",
    )

    assert [block.index for block in blocks] == [1, 2]
    assert [block.label for block in blocks] == ["Man hinh 27 inch", "Man hinh 32 inch"]


def test_requirement_parser_post_process_merges_low_quality_continuation_block() -> None:
    parser = TechnicalRequirementParser()

    blocks = parser._post_process_device_blocks(
        device_blocks=[
            DeviceSpecBlock(
                index=1,
                label="Switch Access PoE",
                text="""
                1 Switch Access PoE
                - Cong uplink: 2xSFP
                """.strip(),
                product_type="Network switch",
            ),
            DeviceSpecBlock(
                index=2,
                label="cong PoE",
                text="""
                2 cong PoE
                - Toc do chuyen mach: 52 Gbps
                """.strip(),
                product_type="Hardware equipment",
            ),
        ],
        fallback_product_type="Network switch",
    )

    assert len(blocks) == 1
    assert blocks[0].label == "Switch Access PoE"
    assert "- Toc do chuyen mach: 52 Gbps" in blocks[0].text


def test_requirement_parser_merge_device_blocks_does_not_prefer_spec_continuation_fallback() -> None:
    merged = TechnicalRequirementParser._merge_device_blocks(
        primary_blocks=[
            DeviceSpecBlock(
                index=3,
                label="Chay phu de va phien dich ngoai ngu tren man hinh",
                text="3 Chay phu de va phien dich ngoai ngu tren man hinh",
                product_type="Monitor",
            )
        ],
        fallback_blocks=[
            DeviceSpecBlock(
                index=3,
                label="trieu mau",
                text="3 trieu mau",
                product_type="Monitor",
            )
        ],
    )

    assert len(merged) == 1
    assert merged[0].label == "Chay phu de va phien dich ngoai ngu tren man hinh"


def test_requirement_parser_post_process_keeps_frequency_range_with_previous_block() -> None:
    parser = TechnicalRequirementParser()

    blocks = parser._post_process_device_blocks(
        device_blocks=[
            DeviceSpecBlock(
                index=10,
                label="Thiet bi ban toc do (gom radar + den tro sang)",
                text="""
                10 Thiet bi ban toc do (gom radar + den tro sang)
                24.05 den 24.25 GHz, so luong doi tuong phat hien toi da 64)
                11 Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z
                """.strip(),
                product_type="Measurement instrument",
            )
        ],
        fallback_product_type="Measurement instrument",
    )

    assert [block.index for block in blocks] == [10, 11]
    assert blocks[0].label == "Thiet bi ban toc do (gom radar + den tro sang)"
    assert "24.05 den 24.25 GHz" in blocks[0].text
    assert blocks[1].label == "Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z"


def test_requirement_parser_post_process_splits_late_item_header_and_merges_fragment_to_previous_block() -> None:
    parser = TechnicalRequirementParser()

    blocks = parser._post_process_device_blocks(
        device_blocks=[
            DeviceSpecBlock(
                index=2,
                label="May vi tinh de ban",
                text="""
                2 May vi tinh de ban
                Vi xu ly: Intel Core i5
                Man hinh ASUS VY249HGR
                Kich thuoc man hinh 23.8 inch
                Do phan giai Full HD
                Mau sac hien thi
                """.strip(),
                product_type="Computer",
            ),
            DeviceSpecBlock(
                index=3,
                label="trieu mau",
                text="""
                16.7 trieu mau
                Do tuong phan max 3000 : 1
                Tan so quet 120Hz
                3 May tinh xach tay loai 1
                May tinh xach tay
                Bo xu ly (10 cores, up to 5.00 GHz)
                Man hinh 15.6 inch FHD
                Bo nho trong 16GB DDR5
                """.strip(),
                product_type="Computer",
            ),
            DeviceSpecBlock(
                index=4,
                label="May tinh xach tay loai 2",
                text="""
                4 May tinh xach tay loai 2
                Bo xu ly (10 cores, up to 4.6 GHz)
                Bo nho trong 16GB DDR5
                Man hinh 15.6 inch FHD
                """.strip(),
                product_type="Computer",
            ),
        ],
        fallback_product_type="Computer",
    )

    assert [block.label for block in blocks] == [
        "May vi tinh de ban",
        "Monitor",
        "May tinh xach tay loai 1",
        "May tinh xach tay loai 2",
    ]
    assert [block.product_type for block in blocks] == [
        "Computer",
        "Monitor",
        "Computer",
        "Computer",
    ]
    assert "16.7 trieu mau" in blocks[1].text
    assert "3 May tinh xach tay loai 1" not in blocks[1].text
    assert "3 May tinh xach tay loai 1" in blocks[2].text


def test_requirement_parser_post_process_prefers_monitor_split_over_false_parallel_port_split() -> None:
    parser = TechnicalRequirementParser()

    blocks = parser._post_process_device_blocks(
        device_blocks=[
            DeviceSpecBlock(
                index=2,
                label="May vi tinh de ban",
                text="""
                2 May vi tinh de ban
                Vi xu ly: Intel Core i5
                Cong ket noi Mat truoc: 1 x Headphone
                1 x Parallel port
                Man hinh ASUS VY249HGR
                Kich thuoc man hinh 23.8 inch
                Do phan giai Full HD
                Tan so quet 120Hz
                """.strip(),
                product_type="Computer",
            )
        ],
        fallback_product_type="Computer",
    )

    assert [block.label for block in blocks] == [
        "May vi tinh de ban",
        "Monitor",
    ]
    assert all(block.label != "x Parallel port" for block in blocks)


def test_requirement_parser_can_parse_structured_document_directly() -> None:
    parser = TechnicalRequirementParser()
    structured_document = StructuredDocument(
        source_format="docx",
        archetype="technical_spec_table",
        rows=(
            StructuredRow(
                row_type="device_item",
                index="1",
                label="Man hinh 27 inch",
                spec_lines=("Do phan giai: 3840 x 2160", "Do sang: 350 nits"),
            ),
            StructuredRow(
                row_type="device_item",
                index="2",
                label="Switch 8 cong",
                spec_lines=("So cong: 8xRJ45",),
            ),
        ),
    )

    result = parser.parse_structured_document(
        request_id="req-structured",
        structured_document=structured_document,
    )

    assert [block.label for block in result.blocks] == ["Man hinh 27 inch", "Switch 8 cong"]
    assert result.blocks[0].product_type == "Monitor"
    assert result.blocks[1].product_type == "Network switch"


def test_requirement_parser_prefers_device_items_over_boq_items_in_mixed_structured_document() -> None:
    parser = TechnicalRequirementParser()
    structured_document = StructuredDocument(
        source_format="docx",
        archetype="mixed_docx_tables",
        rows=(
            StructuredRow(
                row_type="boq_item",
                index="1",
                label="Camera IP",
                section="1- Nut giao A",
                unit="Cai",
                quantity="1",
            ),
            StructuredRow(
                row_type="device_item",
                index="5",
                label="Cap mang",
                spec_lines=("Chuan cap: Category 6A", "Bang thong: 500 MHz"),
            ),
            StructuredRow(
                row_type="device_item",
                index="6",
                label="Switch 8 cong",
                spec_lines=("So cong: 8xRJ45",),
            ),
        ),
    )

    result = parser.parse_structured_document(
        request_id="req-mixed-structured",
        structured_document=structured_document,
    )

    assert [block.label for block in result.blocks] == ["Cap mang", "Switch 8 cong"]
    assert "Vi tri lap dat" not in result.technical_spec_text
    assert "Chuan cap: Category 6A" in result.technical_spec_text
