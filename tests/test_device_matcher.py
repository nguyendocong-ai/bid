from __future__ import annotations

from dataclasses import dataclass

from src.ai.device_matcher import TbmtDeviceMatcher
from src.ai.product_matcher import ProductMatchResult
from src.ai.spec_extractor import TechnicalSpecExtractor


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
    assert blocks[0].label == "Thiet bi may chu"
    assert blocks[0].product_type == "Server"
    assert blocks[1].index == 2
    assert blocks[1].label == "Man hinh giam sat"
    assert blocks[1].product_type == "Monitor"
    assert blocks[2].index == 3
    assert blocks[2].label == "Switch Access PoE"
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


def test_device_matcher_splits_plus_prefixed_device_sections() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    b. Yeu cau ky thuat
    + Camera Bullet (camere ong)
    Do phan giai toi thieu 2MP
    + Camera Dome (camera ban cau)
    Chuan bao ve IP67 + IK08
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.index for block in blocks] == [1, 2]
    assert [block.label for block in blocks] == [
        "Camera Bullet (camere ong)",
        "Camera Dome (camera ban cau)",
    ]
    assert [block.product_type for block in blocks] == ["Camera", "Camera"]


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


def test_device_matcher_merges_wrapped_numbered_item_labels_and_drops_page_numbers() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    8 Camera Bullet trong
    nha
    - Do phan giai: 4 megapixel.
    9 Camera Bullet ngoai
    troi
    - Do phan giai: 5 megapixel.
    10 Thiet bi Radar
    - Tan so lam viec: 60 den 64 GHz.
    11 Cham cong khuon
    mat
    - Man hinh cam ung: LCD 7 inch.
    12 Tu Ky thuat trung
    tam Tu rack 19 inches 42UD800
    146
    14 ODF trung tam Lap dat, han noi ODF cap soi quang, loai ODF
    48FO
    15 ODF nhanh Lap dat, han noi ODF cap soi quang, loai ODF
    8FO
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [8, 9, 10, 11, 12, 14, 15]
    assert blocks[0].label == "Camera Bullet trong nha"
    assert blocks[1].label == "Camera Bullet ngoai troi"
    assert blocks[3].label == "Cham cong khuon mat"
    assert blocks[3].text.startswith("11 Cham cong khuon mat\n- Man hinh cam ung: LCD 7 inch.")
    assert blocks[4].label == "Tu Ky thuat trung tam Tu rack 19 inches 42UD800"
    assert blocks[4].text == "12 Tu Ky thuat trung tam Tu rack 19 inches 42UD800"
    assert blocks[5].label.endswith("48FO")
    assert blocks[6].label.endswith("8FO")
    assert all("146" not in block.text for block in blocks)


def test_device_matcher_does_not_split_inline_measurement_value_as_hierarchical_item() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    5 Bo may tinh theo doi he thong
    - Monitor 23.8 inches: 1920 x 1080 100Hz, Anti-glare
    6 Thiet bi chuyen mach
    - So cong: 24
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [5, 6]
    assert blocks[0].label == "Bo may tinh theo doi he thong"
    assert "23.8 inches" in blocks[0].text
    assert blocks[1].label == "Thiet bi chuyen mach"


def test_device_matcher_does_not_split_usb_versions_audio_channels_or_color_depth() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    2 May vi tinh de ban
    Audio High Definition 7.1 Channel Audio
    Co cong nghe khu on khi hop truc tuyen
    2x USB 3.2 Gen 1 Type-A
    1x USB 3.2 Gen 2*2 Type-C
    3 Man hinh
    Mau sac hien thi 16.7 trieu mau
    Cong ket noi HDMI
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [2, 3]
    assert [block.label for block in blocks] == ["May vi tinh de ban", "Man hinh"]
    assert "7.1 Channel Audio" in blocks[0].text
    assert "USB 3.2 Gen 1 Type-A" in blocks[0].text
    assert "16.7 trieu mau" in blocks[1].text


def test_device_matcher_keeps_hdmi_audio_detail_inside_current_block_before_next_item() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    6 Bo gop man hinh HDMI 1-3 Chiec 26 Bo gop man hinh 1-3 Ket noi dung chung tat ca cac thiet bi dau vao HDMI voi cac thiet bi dau ra HDMI Hinh anh sac net do phan giai cao 4K x 2K Ho tro HDMI 1.4 Input: HDMI x 1 Output: HDMI x 3 Nguon: DC 5V/1A Ho tro trinh chieu 3D Ho tro HDCP 2.2 Ho tro am thanh - 7.1 va 5.1 192KHz 24bit. Ho tro cap HDMI dau vao co do dai toi da 15m, cap dau ra co do dai toi da 25m.
    7 Gia treo Tivi Chiec 20
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [6, 7]
    assert blocks[0].label == "Bo gop"
    assert "Input: HDMI x 1" in blocks[0].text
    assert "Output: HDMI x 3" in blocks[0].text
    assert "7.1 va" in blocks[0].text
    assert "5.1 192KHz 24bit." in blocks[0].text
    assert blocks[1].label == "Gia treo Tivi Chiec 20"


def test_device_matcher_does_not_split_scanner_usb_gen1x1_line_as_new_item() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    6 May Scan tai lieu
    Cong giao tiep: USB
    3.2 Gen1x1 / USB
    2.0, EEE802.11b/g/n, 10Base-T/100Base-TX/1000Base-T
    7 May photocopy
    Toc do in 55 trang/phut
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [6, 7]
    assert [block.label for block in blocks] == ["May Scan tai lieu", "May photocopy"]
    assert "3.2 Gen1x1 / USB" in blocks[0].text


def test_device_matcher_compacts_laptop_label_before_embedded_spec_fields() -> None:
    candidate = TbmtDeviceMatcher._parse_item_row_candidate(
        "3 May tinh xach tay loai 1 May tinh xach tay Bo xu ly 10 cores Man hinh 15.6 inch Chiec 4",
        next_implicit_index=3,
    )

    assert candidate is not None
    assert candidate.label == "May tinh xach tay loai 1 May tinh xach tay"


def test_device_matcher_does_not_split_security_bullets_or_misclassify_mat_cap_as_cable() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    2 May vi tinh de ban
    Bao Mat:
    + Chong mat cap phan cung voi khe khoa Kensington Lock va Loop Lock
    + Tao mat khau BIOS phan cap Admin va User
    3 Man hinh
    Kich thuoc 27 inch
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [2, 3]
    assert [block.label for block in blocks] == ["May vi tinh de ban", "Man hinh"]
    assert "Kensington Lock" in blocks[0].text
    assert "Tao mat khau BIOS" in blocks[0].text


def test_device_matcher_merges_wrapped_uppercase_hierarchical_item_labels() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1.1 Thiet bi xu ly
    AI Khuon mat
    Intel Core Ultra 9 285 (36 MB cache, 24 cores)
    Windows 11 Pro
    1.2 May tinh khai thac
    Intel Core Ultra 7 265K (30 MB cache, 20 cores)
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [1, 2]
    assert blocks[0].label == "Thiet bi xu ly AI Khuon mat"
    assert blocks[1].label == "May tinh khai thac"


def test_device_matcher_splits_marker_only_hierarchical_rows_and_skips_table_headers() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1.7 Camera phan tich hinh anh
    Camera IP nhan dang khuon mat
    Cam bien hinh anh: >= 1/3 inch CMOS
    STT
    Danh muc
    hang hoa thiet
    bi
    Mo ta Thong so ky thuat Don vi
    tinh So luong
    Ho tro tinh nang iA (Intelligent Auto).
    1.8
    Thiet bi Swing
    Barrier va canh
    cua chan rong 650mm
    Mot bo:
    1.9
    Thiet bi Swing
    Barrier va canh
    cua chan rong 900mm
    Mot bo:
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [1, 2, 3]
    assert blocks[0].label == "Camera phan tich hinh anh"
    assert "STT" not in blocks[0].text
    assert "Danh muc" not in blocks[0].text
    assert blocks[1].label.startswith("Thiet bi Swing")
    assert "650mm" in blocks[1].label
    assert blocks[2].label.startswith("Thiet bi Swing")
    assert "900mm" in blocks[2].label


def test_device_matcher_resets_at_subsection_headings_with_restarted_indices() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Camera IP than tru 2MP Chiec 59
    - Do phan giai: 1920 x 1080
    2 Dau ghi hinh IP 32 kenh Chiec 2
    - Bang thong vao: 256 Mbps
    b/ NHA KTX 2 VA 3
    1 Camera IP than tru 2MP Chiec 38
    4 Thiet bi chuyen mach cho camera Chiec 3
    C He thong cap quang
    C.1 Tu sau thu vien vao
    phong may chu
    1 Tu be phoi quang ngoai troi ODF 96FO Cai 1
    - Kich thuoc: 1035 x 560 x 310 mm
    2 Cap quang 96Fo singlemode met 85
    C.2 Tu tu sau thu vien
    den nha C5
    1 Bo chuyen doi mach mang Chiec 1
    - Giao dien: 24 cong Ethernet 10/100/1000
    2 Thiet bi chuyen doi tin hieu quang Chiec 1
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [1, 2, 1, 4, 1, 2, 1, 2]
    assert [block.label for block in blocks] == [
        "Camera IP than tru 2MP Chiec 59",
        "Dau ghi hinh IP 32 kenh Chiec 2",
        "Camera IP than tru 2MP Chiec 38",
        "Thiet bi chuyen mach cho camera Chiec 3",
        "Tu be phoi quang ngoai troi ODF 96FO Cai 1",
        "Cap quang 96Fo singlemode met 85",
        "Bo chuyen doi mach mang Chiec 1",
        "Thiet bi chuyen doi tin hieu quang Chiec 1",
    ]


def test_device_matcher_prefers_storage_switch_and_cable_signals_over_camera_keyword() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 O cung camera 6TB Chiec 4
    2 Thiet bi chuyen mach cho camera Chiec 5
    3 Day nhay quang doi SC-LC 3m tu ODF den switch soi 2
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.product_type for block in blocks] == [
        "Storage device",
        "Network switch",
        "Cable",
    ]


def test_device_matcher_accepts_large_index_gap_for_strong_hardware_headers() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    10 Thiet bi Radar
    - Tan so lam viec: 60 den 64 GHz.
    mat
    - Man hinh cam ung: LCD 7 inch.
    16 Cap mang Cap mang UTP CAT6E
    17 Cap quang Cap quang Single Mode 8FO
    18 Cap nguon Lap dat day dan 2 ruot - 2x4mm2
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [10, 16, 17, 18]
    assert blocks[1].label == "Cap mang Cap mang UTP CAT6E"
    assert blocks[2].label == "Cap quang Cap quang Single Mode 8FO"
    assert blocks[3].label == "Cap nguon Lap dat day dan 2 ruot - 2x4mm2"


def test_device_matcher_splits_inline_hierarchical_headers_without_treating_decimal_values_as_items() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Thiet bi chinh 1.1 Camera Dome IP Cai 56 Do phan giai >= 1920x1080 1.2 Camera Bullet IP Cai 84
    3.4 Router Fixed LAN Port >= 4 x GbE RJ-45 NAT Throughput >= 8.5 Gbps VPN Performance >= 2.5 Gbps 3.5 Module quang SFP Cai 2 3.6 Cap quang Singlemode Met 204
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [1, 2, 3, 4, 5]
    assert [block.label for block in blocks] == [
        "Camera Dome IP",
        "Camera Bullet IP",
        "Router",
        "Module quang SFP",
        "Cap quang Singlemode",
    ]
    assert [block.product_type for block in blocks[-2:]] == ["Transceiver module", "Cable"]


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
    assert blocks[1].product_type == "Video recorder"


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


def test_device_matcher_excludes_labor_rows_even_if_label_mentions_hardware() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    19 Tu rack 10u
    Kich thuoc 60 x 54 x 50 cm
    20 Nhan cong lap mat camera
    Bao dam chat luong
    21 Nhan cong keo day quang
    Bao dam chat luong
    22 Nhan cong han quang - Bao dam chat luong
    23 Tu rack 6u
    Kich thuoc 30 x 54 x 50 cm
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.index for block in blocks] == [19, 23]
    assert [block.label for block in blocks] == ["Tu rack 10u", "Tu rack 6u"]
    assert all(block.product_type == "Network cabinet" for block in blocks)


def test_device_matcher_treats_heading_only_spec_as_empty() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())

    blocks = matcher.extract_device_blocks(
        technical_spec_text="3. Yeu cau ky thuat cua goi thau:",
        fallback_product_type="Hardware equipment",
    )

    assert blocks == []


def test_device_matcher_trims_compliance_and_tender_boilerplate_from_desktop_block() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    19 Bo luu dien UPS
    - Cong suat: 1000VA
    20 Bo may tinh de ban
    - CPU: Intel Pentium Gold G7400
    - He thong quan ly: ISO 9001:2015; ISO 14001:
    2015; ISO/IEC 17025:2017;
    - ISO/IEC 27001:2013; ISO 45001:2018.
    - Duoc cong bo hop quy theo Thong tu
    02/2024/TT-BTTTT ngay 29/3/2024 cua Bo
    Thong tin va Truyen thong.
    Dap ung Thong tu so 40/2020/TT-BTTTT cua
    Bo Thong tin va Truyen thong.
    Bao hanh: 12 thang tai don vi su dung
    - Bat ky thuong hieu, ky ma hieu, xuat xu (neu co) trong bang yeu cau ky thuat
    la de minh hoa cac tieu chuan chat luong.
    2.3. Cac yeu cau khac
    + Nha thau tien hanh chay thu on dinh.
    21 Man hinh 24 inch
    - Do phan giai: Full HD
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [19, 20, 21]
    desktop_block = blocks[1]
    assert desktop_block.label == "Bo may tinh de ban"
    assert desktop_block.product_type == "Computer"
    assert "- CPU: Intel Pentium Gold G7400" in desktop_block.text
    assert "Bao hanh: 12 thang tai don vi su dung" in desktop_block.text
    assert "ISO 9001:2015" not in desktop_block.text
    assert "Duoc cong bo hop quy" not in desktop_block.text
    assert "Dap ung Thong tu so 40/2020/TT-BTTTT" not in desktop_block.text
    assert "Bat ky thuong hieu" not in desktop_block.text
    assert "2.3. Cac yeu cau khac" not in desktop_block.text


def test_device_matcher_splits_hierarchical_ups_block_and_skips_duplicate_wrapped_label() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1.4 Man hinh hien thi 55 Inch
    Man hinh hien thi
    Kich co man hinh: 55 inch
    Do phan giai: 4K (Ultra HD)
    Den nen LED vien (Edge LED), Tam nen VA LCD
    1.5 Bo Luu Dien UPS 10KVA/10KW Dang Rack Bo 1
    Dai dien ap: 110-288Vac
    Tan so 40/70Hz
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [1, 2]
    assert blocks[0].label == "Man hinh hien thi 55 Inch"
    assert blocks[0].product_type == "Monitor"
    assert "\nMan hinh hien thi\n" not in blocks[0].text
    assert "1.5 Bo Luu Dien UPS" not in blocks[0].text
    assert blocks[1].label == "Bo Luu Dien UPS 10KVA/10KW Dang Rack"
    assert blocks[1].text.startswith("1.5 Bo Luu Dien UPS 10KVA/10KW Dang Rack Bo 1")


def test_device_matcher_compacts_plain_numbered_item_labels_with_table_header_noise() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    16 O cung HDD Dung luong: 8TB Cai 5 STT Danh muc hang hoa thiet bi
    Toc do quay: 7200 RPM
    Thoi gian trung binh giua cac lan hong hoc (MTBF, hours) >= 2.000.000 gio
    17 Converter Bo chuyen doi quang dien 1 cong >= 10 / 100 / >= 1000Mbps Gigabit Ethernet
    Khoang cach truyen cap quang: >= 20km
    So loi quang Su dung 2 loi quang de truyen tin hieu.
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [16, 17]
    assert blocks[0].label == "O cung HDD Dung luong: 8TB"
    assert "STT Danh muc hang hoa thiet bi" not in blocks[0].label
    assert blocks[0].product_type == "Storage device"
    assert blocks[1].label.startswith("Converter Bo chuyen doi quang dien")
    assert blocks[1].product_type == "Media converter"


def test_device_matcher_splits_inline_hierarchical_rows_after_decimal_spec_value() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1.6 O cung HDD Dung luong: 8TB Cai 5 STT Danh muc hang hoa thiet bi Mo ta Thong so ky thuat Don vi tinh So luong 8TB Toc do quay o cung (RPM) >= 7200 RPM Thoi gian trung binh giua cac lan hong hoc (MTBF, hours) >= 2.000.000 gio Gio bat nguon moi nam (Power-On Hours per Year) >= 8,760 Bytes per Sector >= 512 Non-recoverable Read Errors per Bits Read: 1 sector per 10E15 Toc do truyen lien tuc OD >= 255MB/s Do tre trung binh (ms) <= 4.16 1.7 Converter Bo chuyen doi quang dien 1 cong >= 10/ >= 100/ >= 1000Mbps Gigabit Ethernet. Cai 16 Khoang cach truyen cap quang: >= 20km. So loi quang Su dung 2 loi quang de truyen tin hieu. Ket noi cong mang RJ45. Cong ket noi quang SC. Buoc song quang 1310nm. Loai tin hieu Single-Mode. Toc do truyen du lieu 10/100/1000 Mbps Gigabit Ethernet. 1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC Bo 1 Pha: Mot pha vao, mot pha ra
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [1, 2, 3]
    assert blocks[0].label == "O cung HDD Dung luong: 8TB"
    assert "1.7 Converter" not in blocks[0].text
    assert "1.8 Bo luu dien" not in blocks[0].text
    assert blocks[1].label.startswith("Converter Bo chuyen doi quang dien")
    assert blocks[1].product_type == "Media converter"
    assert blocks[2].label == "Bo luu dien Dien ap dau vao: 110VAC-288VAC"


def test_device_matcher_compacts_unicode_hierarchical_label_and_splits_following_converter() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1.6 \u1ed4 c\u1ee9ng HDD Dung l\u01b0\u1ee3ng: 8TB C\u00e1i 5 STT Danh m\u1ee5c h\u00e0ng h\u00f3a thi\u1ebft b\u1ecb T\u1ed1c \u0111\u1ed9 quay \u1ed5 c\u1ee9ng (RPM) \u2265 7200 RPM Th\u1eddi gian trung b\u00ecnh gi\u1eefa c\u00e1c l\u1ea7n h\u1ecfng h\u00f3c (MTBF, hours) \u2265 2.000.000 gi\u1edd Gi\u1edd b\u1eadt ngu\u1ed3n m\u1ed7i n\u0103m (Power-On Hours per Year) \u2265 8,760 Bytes per Sector \u2265 512 Non-recoverable Read Errors per Bits Read: 1 sector per 10E15 T\u1ed1c \u0111\u1ed9 truy\u1ec1n li\u00ean t\u1ee5c OD \u2265 255MB/s \u0110\u1ed9 tr\u1ec5 trung b\u00ecnh (ms) \u2264 4.16 1.7 Converter B\u1ed9 chuy\u1ec3n \u0111\u1ed5i quang \u0111i\u1ec7n 1 c\u1ed5ng \u2265 10/ \u2265 100/ \u2265 1000Mbps Gigabit Ethernet Kho\u1ea3ng c\u00e1ch truy\u1ec1n c\u00e1p quang: \u2265 20km.
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Hardware equipment",
    )

    assert [block.index for block in blocks] == [1, 2]
    assert blocks[0].label == "\u1ed4 c\u1ee9ng HDD Dung l\u01b0\u1ee3ng: 8TB"
    assert "STT Danh m\u1ee5c h\u00e0ng h\u00f3a thi\u1ebft b\u1ecb" not in blocks[0].label
    assert blocks[0].text.splitlines()[0] == "1.6 \u1ed4 c\u1ee9ng HDD Dung l\u01b0\u1ee3ng: 8TB"
    assert "STT Danh m\u1ee5c h\u00e0ng h\u00f3a thi\u1ebft b\u1ecb" not in blocks[0].text
    assert "1.7 Converter" not in blocks[0].text
    assert blocks[1].label.startswith("Converter B\u1ed9 chuy\u1ec3n \u0111\u1ed5i quang \u0111i\u1ec7n")
    assert blocks[1].product_type == "Media converter"


def test_device_matcher_does_not_split_hierarchical_continuation_spec_line() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    1 Dau ghi hinh
    2.4 Ho tro 16 o cung moi o 20TB
    2 Camera giam sat
    Do phan giai 4MP
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.index for block in blocks] == [1, 2]
    assert blocks[0].label == "Dau ghi hinh"
    assert "Ho tro 16 o cung moi o 20TB" in blocks[0].text
    assert blocks[1].label == "Camera giam sat"


def test_device_matcher_does_not_treat_three_level_hierarchical_section_as_item() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    5 Man hinh quan sat
    9.1.2 Up-mix WOW Orchestra
    6 Switch 16 port
    16 cong toc do 10/100/1000 Mbps
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert [block.index for block in blocks] == [5, 6]
    assert "9.1.2 Up-mix WOW Orchestra" in blocks[0].text
    assert blocks[1].label == "Switch 16 port"


def test_device_matcher_does_not_treat_gen1_ports_continuation_as_item() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    25 Bo may tinh de ban
    26 Gen1 ports (2 ports at mid-board, 2 at back panel)
    Bo nho: 8GB DDR4
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Computer",
    )

    assert len(blocks) == 1
    assert blocks[0].product_type == "Computer"
    assert blocks[0].label == "Bo may tinh de ban"
    assert "Gen1 ports" in blocks[0].text


def test_device_matcher_compacts_label_before_non_technical_suffix() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    15 Thanh gia bat camera Bang sat, thiet ke phu hop lap camera ngoai troi
    Bao hanh: 12 thang
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Camera",
    )

    assert len(blocks) == 1
    assert blocks[0].label == "Thanh gia bat camera"


def test_device_matcher_does_not_parse_weight_value_as_hierarchical_item() -> None:
    assert TbmtDeviceMatcher._parse_item_row("23.5 kg Gia treo", next_implicit_index=6) is None


def test_device_matcher_does_not_treat_frequency_range_line_as_hierarchical_item() -> None:
    matcher = TbmtDeviceMatcher(spec_extractor=_AlwaysGenericSpecExtractor(), product_matcher=_FakeProductMatcher())
    text = """
    10 Thiet bi ban toc do (gom radar + den tro sang)
    24.05 den 24.25 GHz, so luong doi tuong phat hien toi da 64)
    11 Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z
    """.strip()

    blocks = matcher.extract_device_blocks(
        technical_spec_text=text,
        fallback_product_type="Measurement instrument",
    )

    assert [block.index for block in blocks] == [10, 11]
    assert blocks[0].label == "Thiet bi ban toc do (gom radar + den tro sang)"
    assert "24.05 den 24.25 GHz" in blocks[0].text
    assert blocks[1].label == "Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z"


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


def test_extract_device_blocks_infers_biometric_terminal_for_face_attendance_rows() -> None:
    matcher = TbmtDeviceMatcher(
        spec_extractor=TechnicalSpecExtractor(),
        product_matcher=None,
    )

    blocks = matcher.extract_device_blocks(
        technical_spec_text="""
        11 Cham cong khuon mat
        - Man hinh cam ung: LCD 7 inch
        - Ho tro nhan dang: Mot nguoi va nhieu nguoi
        - Luu tru: Dung luong 10.000 khuon mat, 10.000 dau van tay
        """.strip(),
        fallback_product_type="Hardware equipment",
    )

    assert len(blocks) == 1
    assert blocks[0].label == "Cham cong khuon mat"
    assert blocks[0].product_type == "Biometric terminal"


def test_extract_device_blocks_keeps_swing_barrier_as_generic_hardware() -> None:
    matcher = TbmtDeviceMatcher(
        spec_extractor=TechnicalSpecExtractor(),
        product_matcher=None,
    )

    blocks = matcher.extract_device_blocks(
        technical_spec_text="""
        1.8 Thiet bi Swing Barrier va canh cua chan rong 650mm, tao thanh 2 loi vao/ra
        Mot bo:
        - Thanh trai, thanh giua, thanh phai
        - Bo dieu khien truy cap va dau doc the tich hop
        - Mo-dun nhan dang khuon mat tich hop
        """.strip(),
        fallback_product_type="Hardware equipment",
    )

    assert len(blocks) == 1
    assert blocks[0].label.startswith("Thiet bi Swing Barrier")
    assert blocks[0].product_type == "Hardware equipment"


def test_extract_device_blocks_prefers_computer_for_ai_face_processing_workstation() -> None:
    matcher = TbmtDeviceMatcher(
        spec_extractor=TechnicalSpecExtractor(),
        product_matcher=None,
    )

    blocks = matcher.extract_device_blocks(
        technical_spec_text="""
        1.1 Thiet bi xu ly
        AI Khuon mat
        Intel Core Ultra 9 285 (36 MB cache, 24 cores, 24 threads, 1.9 GHz to 5.7 GHz, 65W)
        Windows 11 Pro
        32GB: 2 x 16 GB, DDR5, 5600 MT/s, non-ECC
        NVIDIA RTX 2000 ADA, 16 GB GDDR6
        1TB SSD TLC with DRAM M.2 2280 PCIe Gen4
        """.strip(),
        fallback_product_type="Hardware equipment",
    )

    assert len(blocks) == 1
    assert blocks[0].label == "Thiet bi xu ly AI Khuon mat"
    assert blocks[0].product_type == "Computer"


def test_extract_device_blocks_prefers_computer_over_storage_when_desktop_block_contains_hard_disk_line() -> None:
    matcher = TbmtDeviceMatcher(
        spec_extractor=TechnicalSpecExtractor(),
        product_matcher=None,
    )

    blocks = matcher.extract_device_blocks(
        technical_spec_text="""
        1.2 May tinh khai thac
        - CPU: Intel Core Ultra 7 265K (30 MB cache, 20 cores, 20 threads, 3.3 GHz to 5.5 GHz, 125W)
        - Window: 11 Pro
        16GB: 2 x 8 GB, DDR5, 5600 MT/s, non-ECC
        NVIDIA A400, 4 GB GDDR6, 4 mDP to DP adapters
        - Hard Disks: 2 TB, 7200 RPM, 3.5-inch, SATA, HDD
        Dell Pro Max Tower T2 with 500W (80 Plus Platinum) PSU
        """.strip(),
        fallback_product_type="Hardware equipment",
    )

    assert len(blocks) == 1
    assert blocks[0].label == "May tinh khai thac"
    assert blocks[0].product_type == "Computer"


def test_infer_product_type_from_label_treats_hat_mang_lan_as_cable_connector() -> None:
    assert TbmtDeviceMatcher._infer_product_type_from_label("Hat mang LAN") == "Cable"


def test_infer_product_type_from_label_keeps_real_fiber_enclosure_rows_narrow() -> None:
    assert (
        TbmtDeviceMatcher._infer_product_type_from_label("Tu be phoi quang ngoai troi ODF 96FO")
        == "Fiber enclosure"
    )


def test_infer_product_type_from_label_treats_swing_barrier_as_generic_hardware() -> None:
    assert (
        TbmtDeviceMatcher._infer_product_type_from_label(
            "Thiet bi Swing Barrier va canh cua chan rong 650mm, tao thanh 2 loi vao/ra"
        )
        == "Hardware equipment"
    )


def test_infer_product_type_from_label_treats_ai_face_processing_label_as_computer() -> None:
    assert TbmtDeviceMatcher._infer_product_type_from_label("Thiet bi xu ly AI Khuon mat") == "Computer"


def test_infer_product_type_from_label_treats_laptop_printer_scanner_and_photocopier_as_office_devices() -> None:
    assert TbmtDeviceMatcher._infer_product_type_from_label("May tinh xach tay loai 1") == "Computer"
    assert TbmtDeviceMatcher._infer_product_type_from_label("May in den trang") == "Printer"
    assert TbmtDeviceMatcher._infer_product_type_from_label("May Scan tai lieu") == "Scanner"
    assert TbmtDeviceMatcher._infer_product_type_from_label("May photocopy") == "Photocopier"


def test_infer_product_type_from_label_treats_dau_ghi_as_video_recorder() -> None:
    assert TbmtDeviceMatcher._infer_product_type_from_label("Dau ghi hinh IP 32 kenh") == "Video recorder"


def test_infer_product_type_from_label_treats_speed_radar_parts_as_measurement_instrument() -> None:
    assert TbmtDeviceMatcher._infer_product_type_from_label(
        "Thiet bi ban toc do (gom radar + den tro sang)"
    ) == "Measurement instrument"
    assert TbmtDeviceMatcher._infer_product_type_from_label(
        "Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z"
    ) == "Measurement instrument"
    assert TbmtDeviceMatcher._infer_product_type_from_label(
        "Bo mach Cam Bien va bo mach chinh cho Camera do toc do DAS-LPR393-RAD-IR8Z"
    ) == "Measurement instrument"


def test_infer_product_type_from_label_treats_docking_station_as_computer_accessory() -> None:
    assert TbmtDeviceMatcher._infer_product_type_from_label(
        "Thunderbolt 4 Docking Station"
    ) == "Computer accessory"


def test_infer_product_type_from_label_treats_screen_mount_as_computer_accessory() -> None:
    assert TbmtDeviceMatcher._infer_product_type_from_label(
        "Back-to-back screen mount, Engage One/VESA 0,8 m cable"
    ) == "Computer accessory"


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
