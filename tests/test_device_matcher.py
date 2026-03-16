from __future__ import annotations

from dataclasses import dataclass

from src.ai.device_matcher import TbmtDeviceMatcher
from src.ai.product_matcher import ProductMatchResult


@dataclass(frozen=True)
class _SpecResult:
    product_type: str


class _FakeSpecExtractor:
    def extract(self, text: str) -> _SpecResult:
        lowered = (text or "").lower()
        if "camera" in lowered:
            return _SpecResult(product_type="Camera")
        if "switch" in lowered:
            return _SpecResult(product_type="Network switch")
        return _SpecResult(product_type="Hardware equipment")


class _AlwaysGenericSpecExtractor:
    def extract(self, text: str) -> _SpecResult:
        return _SpecResult(product_type="Hardware equipment")


class _FakeProductMatcher:
    def match(
        self,
        product_type: str,
        technical_spec_text: str,
        supplier_hints: tuple[str, ...] | list[str] | None = None,
    ) -> ProductMatchResult:
        if product_type == "Camera":
            return ProductMatchResult(
                matched_product_name="AXIS P3265-LVE",
                datasheet_url="https://www.axis.com/products/axis-p3265-lve",
            )
        if product_type == "Network switch":
            return ProductMatchResult(
                matched_product_name="Cisco Catalyst 9200",
                datasheet_url="https://www.cisco.com/c/en/us/products/switches/catalyst-9200-series-switches/",
            )
        return ProductMatchResult(matched_product_name=None, datasheet_url=None)


def test_device_matcher_extracts_item_blocks_from_table_text() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_FakeSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 | Camera IP Dome | Chiec | 74
    -Do phan giai: 4MP
    2 | Gigabit Smart Switch | Chiec | 17
    -Cong mang: 8xRJ45
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 2
    assert blocks[0].index == 1
    assert blocks[0].label == "Camera IP Dome"
    assert blocks[0].product_type == "Camera"
    assert blocks[1].index == 2
    assert blocks[1].label == "Gigabit Smart Switch"
    assert blocks[1].product_type == "Network switch"


def test_device_matcher_extracts_blocks_from_numbered_text_without_pipe() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_FakeSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Thiet bi may chu
    CPU: Xeon
    2 Man hinh giam sat
    Kich thuoc 65 inch
    3 Switch Access PoE
    24 cong PoE
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 3
    assert blocks[0].index == 1
    assert blocks[0].product_type == "Server"
    assert blocks[1].index == 2
    assert blocks[1].product_type == "Monitor"
    assert blocks[2].index == 3
    assert blocks[2].product_type == "Network switch"


def test_device_matcher_formats_multi_device_match_output() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_FakeSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 | Camera IP Dome | Chiec | 74
    -Do phan giai: 4MP
    2 | Gigabit Smart Switch | Chiec | 17
    -Cong mang: 8xRJ45
    """.strip()

    matches = matcher.match_devices(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )
    product_names = TbmtDeviceMatcher.format_matched_product_names(matches)
    datasheets = TbmtDeviceMatcher.format_datasheet_urls(matches)

    assert product_names is not None
    assert "1. Camera IP Dome: AXIS P3265-LVE" in product_names
    assert "2. Gigabit Smart Switch: Cisco Catalyst 9200" in product_names
    assert datasheets is not None
    assert "1. Camera IP Dome: https://www.axis.com/products/axis-p3265-lve" in datasheets
    assert "2. Gigabit Smart Switch: https://www.cisco.com/c/en/us/products/switches/catalyst-9200-series-switches/" in datasheets


def test_device_matcher_falls_back_to_single_block_when_no_item_rows() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_FakeSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    Camera IP Dome 4MP
    -Do phan giai: 4MP
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 1
    assert blocks[0].index == 1
    assert blocks[0].product_type == "Camera"


def test_device_matcher_fallback_label_skips_generic_technical_heading() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    b. Yeu cau ky thuat
    + Camera Bullet (camere ong)
    Do phan giai toi thieu 2MP
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 1
    assert blocks[0].label == "Camera Bullet (camere ong)"
    assert blocks[0].product_type == "Camera"


def test_device_matcher_infers_product_type_from_label_even_if_global_fallback_is_camera() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 | O cung | Chiec | 12
    Chuan ket noi: SATA 3 (6Gb/s)
    2 | Thiet bi chuyen mach 8 cong POE | Chiec | 17
    Cong mang: 8xRJ45
    3 | Cap mang Category 6 UTP Cable, 4-Pair, 23AWG | Met | 3850
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 3
    assert blocks[0].product_type == "Storage device"
    assert blocks[1].product_type == "Network switch"
    assert blocks[2].product_type == "Cable"


def test_device_matcher_does_not_force_camera_fallback_for_unknown_numbered_items() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Radar thong minh
    Tam do 6m
    2 Bo dieu khien
    Cong RS485
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 2
    assert blocks[0].product_type == "Hardware equipment"
    assert blocks[1].product_type == "Hardware equipment"


def test_device_matcher_classifies_cabinet_converter_and_conduit_without_camera_fallback() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    16 | Tu mang 19\" 15U | Chiec | 4
    Chuan rack 19 inch
    17 | Tu mang 19\" 10U | Chiec | 14
    Cua truoc la cua canh luoi
    18 | Bo chuyen doi HDMI sang IP | Bo | 3
    HDMI over IP
    19 | Ong bao ve day | Met | 1000
    Duong kinh ngoai 25 mm
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 4
    assert blocks[0].product_type == "Network cabinet"
    assert blocks[1].product_type == "Network cabinet"
    assert blocks[2].product_type == "Video converter"
    assert blocks[3].product_type == "Cable"


def test_device_matcher_does_not_force_monitoring_pc_into_server_type() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Máy tính giám sát
    CPU Intel Core i7
    2 Đầu ghi hình 64 kênh
    Hỗ trợ 8 x 8TB HDD
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 2
    assert blocks[0].product_type == "Computer"
    assert blocks[1].product_type == "Storage device"


def test_device_matcher_excludes_service_and_software_rows_from_numbered_items() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Camera dome
    Do phan giai 4MP
    2 Khac phuc he thong
    Bao dam ket noi van hanh
    3 Cau hinh, tich hop
    Ket noi voi he thong hien huu
    4 Phan mem VMS - Chuc nang
    Quan ly tap trung
    5 Phan mem HRM
    Dong bo du lieu
    6 Thi cong va cau hinh, ban giao he thong
    Trien khai va nghiem thu
    7 Switch Access PoE
    24 cong PoE
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.index for block in blocks] == [1, 7]
    assert [block.label for block in blocks] == ["Camera dome", "Switch Access PoE"]
    assert [block.product_type for block in blocks] == ["Camera", "Network switch"]


def test_device_matcher_keeps_hardware_items_with_installation_language() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    14 ODF trung tam Lap dat, han noi ODF cap soi quang, loai ODF
    Day nhay quang single mode
    15 Cap quang Single Mode 8FO
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.index for block in blocks] == [14, 15]
    assert all(block.product_type == "Cable" for block in blocks)


def test_device_matcher_excludes_accessory_package_rows() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Camera dome
    Do phan giai 4MP
    2 Vat tu phu Goi vat tu phu can thiet lap dat camera
    Cung cap vat tu phu tro lap dat
    3 Switch Access PoE
    24 cong PoE
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.index for block in blocks] == [1, 3]
    assert [block.product_type for block in blocks] == ["Camera", "Network switch"]


def test_device_matcher_treats_heading_only_spec_as_empty() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())

    blocks = matcher.extract_device_blocks(
        technical_spec_text="3. Yeu cau ky thuat cua goi thau:",
        fallback_product_type="Hardware equipment",
    )

    assert blocks == []


def test_summarize_product_types_returns_unique_ordered_summary() -> None:
    summary = TbmtDeviceMatcher.summarize_product_types(
        [
            "Camera",
            "Network switch",
            "Camera",
            "Cable",
        ],
        fallback_product_type="Camera",
    )
    assert summary == "Camera, Network switch, Cable"


def test_format_suppliers_by_product_type_limits_to_five_names() -> None:
    suppliers = TbmtDeviceMatcher.format_suppliers_by_product_type(
        ["Camera", "Network switch", "Camera"],
        max_suppliers_per_type=5,
    )

    assert suppliers is not None
    assert "Camera: Axis, Hikvision, Dahua, Bosch, Hanwha Vision" in suppliers
    assert "Network switch: Cisco, HPE Aruba, Juniper, MikroTik, Ruijie" in suppliers


def test_format_suppliers_by_product_type_uses_discovered_supplier_hints() -> None:
    suppliers = TbmtDeviceMatcher.format_suppliers_by_product_type(
        ["Camera", "Network switch"],
        max_suppliers_per_type=3,
        supplier_hints_by_product_type={
            "Camera": ("Hikvision", "Axis"),
            "Network switch": ("Cisco",),
        },
    )

    assert suppliers is not None
    assert "Camera: Hikvision, Axis" in suppliers
    assert "Network switch: Cisco" in suppliers
