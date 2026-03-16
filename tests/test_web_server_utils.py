from __future__ import annotations

from src.web.server import TbmtRequestHandler, parse_date, parse_float, parse_positive_int
from src.services.datasheet_relevance import summarize_datasheet_content


def test_parse_positive_int_clamps_range() -> None:
    assert parse_positive_int("0", default=10, minimum=1) == 1
    assert parse_positive_int("200", default=10, minimum=1, maximum=100) == 100
    assert parse_positive_int("abc", default=7, minimum=1) == 7


def test_parse_date_parses_yyyy_mm_dd() -> None:
    result = parse_date("2026-02-26")
    assert result is not None
    assert result.year == 2026
    assert result.month == 2
    assert result.day == 26


def test_parse_float_clamps_range() -> None:
    assert parse_float("0.9", default=0.1, minimum=0.0, maximum=1.0) == 0.9
    assert parse_float("-1", default=0.1, minimum=0.0, maximum=1.0) == 0.0
    assert parse_float("3", default=0.1, minimum=0.0, maximum=1.0) == 1.0
    assert parse_float("abc", default=0.25, minimum=0.0, maximum=1.0) == 0.25


def test_extract_relevant_datasheet_specs_matches_related_technical_lines() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Do phan giai toi thieu 2MP (1920x1080)
    Cam bien 1/2.7 CMOS
    Chuan nen H.265/H.264+
    Ho tro DWDR, 3DNR, HLC, BLC
    Ho tro PoE hoac 12VDC
    Chuan bao ve IP67
    """
    datasheet_text = """
    Image Sensor 1/3" Progressive Scan CMOS
    Video Compression: Main stream: H.265+/H.265/H.264+/H.264, Sub-stream: H.265/H.264/MJPEG
    Image Enhancement BLC, HLC, 3D DNR
    Power Supply 12 VDC +/- 25%, PoE (802.3af)
    Protection Level IP67
    Warranty period: 24 months
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "Image Sensor" in extracted
    assert "Video Compression" in extracted
    assert "Image Enhancement" in extracted
    assert "PoE" in extracted
    assert "IP67" in extracted
    assert "Warranty period" not in extracted


def test_is_xnk_spec_url() -> None:
    handler = object.__new__(TbmtRequestHandler)
    assert handler._is_xnk_spec_url("https://xnk.local/spec/camera") is True
    assert handler._is_xnk_spec_url("https://example.com/spec.pdf") is False


def test_extract_relevant_datasheet_specs_supports_server_style_specs() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    CPU: E-2434 3.4 GHz
    Memory: 16GB DDR5
    Hard Disks: 2TB SATA x2 RAID 1
    Form Factor: 1U Rack
    """
    datasheet_text = """
    Summary: Rack server with multi-core CPU support
    Memory: DDR5 ECC support up to 128 GB
    Storage: 2 x SATA / RAID 1 supported
    Form factor: 1U rackmount chassis
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "DDR5" in extracted
    assert "RAID" in extracted
    assert "1U rackmount chassis" in extracted


def test_summarize_datasheet_content_skips_metadata_and_keeps_summary_lines() -> None:
    datasheet_text = """
    ma_tbmt: XNK-HS6-SPEC-HINTS
    device_index: 5005
    product_type: Server
    Summary: Rack server; ECC RAM; RAID support
    HS6 evidence: 847150 (Processing units for automatic data processing machines)
    Source: https://xnk.local/spec/hs6/847150/server
    """

    summary = summarize_datasheet_content(datasheet_text)

    assert "Summary: Rack server" in summary
    assert "HS6 evidence:" in summary
    assert "ma_tbmt:" not in summary


def test_extract_relevant_datasheet_specs_cleans_flattened_monitor_content() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Man hinh giam sat
    - Kich thuoc: 65-inch
    - Do phan giai: 4K Monitor (3840 x 2160)
    - Multiple inputs: HDMI, USB, VGA, Display Port
    """
    datasheet_text = """
    ma_tbmt: 27/01/2026 device_index: 2 device_label: Monitor product_type: Monitor supplier: LG product_name: 47LS33A/35A/53A/55A
    datasheet_url: https://www.lg.com/gr/download/resources/CT32004442/CT32004442_409.pdf
    datasheet_highlight: SuperSign embedded player with RJ45 interface allows easy content transfer and
    datasheet_highlight: No RJ45 interface.
    datasheet_spec: RJ45 port and Ethernet cable
    datasheet_spec: Native Resolution
    datasheet_spec: HDMI / USB / VGA / DisplayPort
    datasheet_spec: 55 inch : 330nit / 65 inch : 350nit
    datasheet_spec: 3840 x 2160 UHD
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "HDMI / USB / VGA / DisplayPort" in extracted
    assert "65 inch : 350nit" in extracted
    assert "3840 x 2160 UHD" in extracted
    assert "RJ45 port and Ethernet cable" not in extracted
    assert "No RJ45 interface" not in extracted
    assert "datasheet_spec:" not in extracted


def test_summarize_datasheet_content_handles_flattened_labeled_chunks() -> None:
    datasheet_text = """
    ma_tbmt: ICECAT-CATALOG device_index: 1 product_type: Monitor supplier: Samsung
    product_name: LS57CG950NLXZX datasheet_url: https://example.com/spec.pdf
    brand: Samsung
    category: Monitor
    datasheet_spec: 57 inch dual UHD panel
    datasheet_highlight: HDMI 2.1 and DisplayPort 1.4
    """

    summary = summarize_datasheet_content(datasheet_text)

    assert "Brand: Samsung" in summary
    assert "Category: Monitor" in summary
    assert "57 inch dual UHD panel" in summary
    assert "ma_tbmt:" not in summary


def test_parse_device_spec_rows_excludes_service_and_software_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    1 Camera dome
    Do phan giai 4MP
    2 Khac phuc he thong
    Bao dam ket noi van hanh
    3 Cau hinh, tich hop
    Ket noi voi he thong hien huu
    4 Phan mem VMS - Chuc nang
    Quan ly tap trung
    5 Switch Access PoE
    24 cong PoE
    """

    rows = handler._parse_device_spec_rows(
        technical_spec_text=technical_spec,
        fallback_label="Camera",
    )

    assert [row["index"] for row in rows] == [1, 5]
    assert [row["device_name"] for row in rows] == ["Camera dome", "Switch Access PoE"]


def test_parse_device_spec_rows_returns_empty_for_heading_only_text() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._parse_device_spec_rows(
        technical_spec_text="3. Yeu cau ky thuat cua goi thau:",
        fallback_label="Hardware equipment",
    )

    assert rows == []
