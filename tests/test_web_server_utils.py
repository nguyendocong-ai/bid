from __future__ import annotations

from src.web.server import TbmtRequestHandler, parse_date, parse_float, parse_positive_int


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
