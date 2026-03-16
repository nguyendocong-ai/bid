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
