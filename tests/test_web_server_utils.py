from __future__ import annotations

import threading
import time
from datetime import datetime
from types import SimpleNamespace

from src.ai.device_matcher import DeviceSpecBlock
from src.db.repository import TbmtRecord
from src.services.datasheet_relevance import (
    _format_technical_spec_label,
    format_technical_spec_text_for_display,
    split_technical_spec_entries,
)
from src.web.server import TbmtRequestHandler, parse_date, parse_float, parse_positive_int
from src.services.datasheet_relevance import summarize_datasheet_content


class _FakeLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[str, dict]] = []
        self.warning_calls: list[tuple[str, dict]] = []
        self.exception_calls: list[tuple[str, dict]] = []

    def info(self, message: str, *, extra: dict | None = None) -> None:
        self.info_calls.append((message, extra or {}))

    def warning(self, message: str, *, extra: dict | None = None) -> None:
        self.warning_calls.append((message, extra or {}))

    def exception(self, message: str, *, extra: dict | None = None) -> None:
        self.exception_calls.append((message, extra or {}))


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


def test_serialize_tbmt_record_rederives_display_technical_spec_text_from_raw_source(monkeypatch) -> None:
    handler = object.__new__(TbmtRequestHandler)
    record = TbmtRecord(
        id=1,
        ma_tbmt="TBMT-001",
        title="Mua may tinh",
        product_type="Computer",
        technical_spec_text=(
            "25 Bo may tinh de ban\n"
            "- CPU: Intel Core i7.\n"
            "- He thong quan ly: ISO 9001:2015.\n"
            "- Duoc cong bo hop quy theo Thong tu 02/2024/TT-BTTTT."
        ),
        raw_extracted_text=(
            "25 Bo may tinh de ban\n"
            "- CPU: Intel Core i7.\n"
            "- He thong quan ly: ISO 9001:2015.\n"
            "- Duoc cong bo hop quy theo Thong tu 02/2024/TT-BTTTT."
        ),
        spec_extractor_version=0,
        matched_product_name=None,
        datasheet_url=None,
        suppliers=None,
        source_url="https://example.com/tbmt-001",
        created_at=datetime(2026, 3, 19, 8, 0, 0),
    )

    from src.ai.spec_extractor import TechnicalSpecExtractor

    monkeypatch.setattr(
        TechnicalSpecExtractor,
        "extract",
        lambda self, _raw_text: SimpleNamespace(technical_spec_text="25 Bo may tinh de ban\n- CPU: Intel Core i7."),
    )

    payload = handler._serialize_tbmt_record(record)

    assert payload["technical_spec_text"] == "25 Bo may tinh de ban\n- CPU: Intel Core i7."
    assert payload["display_technical_spec_text"] == "- CPU: Intel Core i7"


def test_serialize_tbmt_record_rederives_display_technical_spec_text_from_existing_spec_when_raw_missing(monkeypatch) -> None:
    handler = object.__new__(TbmtRequestHandler)
    record = TbmtRecord(
        id=2,
        ma_tbmt="TBMT-002",
        title="Mua may tinh",
        product_type="Computer",
        technical_spec_text="25 Bo may tinh de ban\n- CPU: Intel Core i7.\n- ISO 9001:2015.",
        raw_extracted_text=None,
        spec_extractor_version=0,
        matched_product_name=None,
        datasheet_url=None,
        suppliers=None,
        source_url="https://example.com/tbmt-002",
        created_at=datetime(2026, 3, 19, 8, 5, 0),
    )

    from src.ai.spec_extractor import TechnicalSpecExtractor

    monkeypatch.setattr(
        TechnicalSpecExtractor,
        "extract",
        lambda self, raw_text: SimpleNamespace(technical_spec_text=f"CLEAN::{raw_text.splitlines()[0]}"),
    )

    payload = handler._serialize_tbmt_record(record)

    assert payload["technical_spec_text"] == "CLEAN::25 Bo may tinh de ban"
    assert payload["display_technical_spec_text"] == "CLEAN::25 Bo may tinh de ban"


def test_do_get_ignores_client_disconnect_without_logging_internal_error() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(logger=logger)
    handler.client_address = ("127.0.0.1", 12345)
    handler.path = "/tbmt?sort_dir=desc&page=1&page_size=20"

    def _raise_disconnect(_query: str) -> None:
        raise ConnectionAbortedError(10053, "socket closed by client")

    handler._serve_tbmt_list = _raise_disconnect

    handler.do_GET()

    assert logger.exception_calls == []
    assert logger.info_calls
    assert logger.info_calls[0][0] == "api_client_disconnected"
    assert logger.info_calls[0][1]["path"] == "/tbmt"


def test_do_get_swallows_disconnect_while_sending_internal_error_response() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(logger=logger)
    handler.client_address = ("127.0.0.1", 12345)
    handler.path = "/tbmt?sort_dir=desc&page=1&page_size=20"

    def _raise_runtime(_query: str) -> None:
        raise RuntimeError("boom")

    def _raise_disconnect(_status_code, _payload) -> None:
        raise ConnectionAbortedError(10053, "socket closed by client")

    handler._serve_tbmt_list = _raise_runtime
    handler._send_json = _raise_disconnect

    handler.do_GET()

    assert len(logger.exception_calls) == 1
    assert logger.exception_calls[0][0] == "api_request_failed"
    assert logger.info_calls
    assert logger.info_calls[0][0] == "api_client_disconnected"


def test_prefetch_live_datasheet_contents_fetches_unique_urls_and_updates_map() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        logger=logger,
        live_datasheet_text_cache={},
    )
    fetched_urls: list[str] = []

    def _fake_fetch(url: str) -> str:
        fetched_urls.append(url)
        return f"text::{url.rsplit('/', 1)[-1]}"

    handler._fetch_live_datasheet_text = _fake_fetch

    content_map = handler._prefetch_live_datasheet_contents(
        urls=[
            "https://example.com/spec-a.pdf",
            "https://example.com/spec-a.pdf",
            "https://example.com/spec-b.pdf",
        ],
        datasheet_content_map={},
    )

    assert fetched_urls.count("https://example.com/spec-a.pdf") == 1
    assert fetched_urls.count("https://example.com/spec-b.pdf") == 1
    assert content_map["https://example.com/spec-a.pdf"] == "text::spec-a.pdf"
    assert content_map["https://example.com/spec-b.pdf"] == "text::spec-b.pdf"


def test_prefetch_live_datasheet_contents_uses_runtime_cache_without_refetch() -> None:
    logger = _FakeLogger()
    normalized_url = "https://example.com/spec-a.pdf"
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        logger=logger,
        live_datasheet_text_cache={normalized_url: "cached-live-text"},
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("fetch should not be called when runtime cache already has the datasheet text")

    handler._fetch_live_datasheet_text = _raise_if_called

    content_map = handler._prefetch_live_datasheet_contents(
        urls=["https://example.com/spec-a.pdf"],
        datasheet_content_map={},
    )

    assert content_map[normalized_url] == "cached-live-text"


def test_search_upload_device_blocks_runs_multiple_blocks_in_parallel_and_preserves_order() -> None:
    handler = object.__new__(TbmtRequestHandler)
    thread_ids: list[int] = []
    completion_order: list[str] = []
    lock = threading.Lock()
    delays = {
        "spec block 1": 0.09,
        "spec block 2": 0.03,
        "spec block 3": 0.01,
    }

    def _fake_search_datasheets_by_technical_spec(
        *,
        technical_spec: str,
        product_type: str | None,
        supplier: str | None,
        min_score: float,
        top_k: int,
    ) -> dict:
        time.sleep(delays[technical_spec])
        with lock:
            thread_ids.append(threading.get_ident())
            completion_order.append(technical_spec)
        return {
            "product_type": product_type or "Hardware equipment",
            "items": [
                {
                    "datasheet_url": f"https://example.com/{technical_spec.replace(' ', '-')}.pdf",
                    "retrieval_spec_text": f"matched::{technical_spec}",
                    "source": "datasheet",
                    "score": 0.9,
                    "supplier": supplier,
                    "product_name": technical_spec.upper(),
                    "vector_key": f"key::{technical_spec}",
                }
            ],
        }

    handler._search_datasheets_by_technical_spec = _fake_search_datasheets_by_technical_spec

    results = handler._search_upload_device_blocks(
        device_blocks=[
            DeviceSpecBlock(index=1, label="Device 1", text="spec block 1", product_type="Hardware equipment"),
            DeviceSpecBlock(index=2, label="Device 2", text="spec block 2", product_type="Camera"),
            DeviceSpecBlock(index=3, label="Device 3", text="spec block 3", product_type="Network switch"),
        ],
        requested_product_type="Monitor",
        supplier="Test Supplier",
        min_score=0.1,
        top_k=3,
        generic_product_type="Hardware equipment",
    )

    assert completion_order != ["spec block 1", "spec block 2", "spec block 3"]
    assert len(set(thread_ids)) >= 2
    assert [entry["device_row"]["index"] for entry in results] == [1, 2, 3]
    assert [entry["device_row"]["device_name"] for entry in results] == ["Device 1", "Device 2", "Device 3"]
    assert results[0]["device_row"]["product_type"] == "Monitor"
    assert results[1]["device_row"]["product_type"] == "Camera"
    assert results[2]["device_row"]["product_type"] == "Network switch"
    assert [item["device_index"] for entry in results for item in entry["items"]] == [1, 2, 3]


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

    assert 'Cam bien: 1/3" Progressive Scan CMOS' in extracted
    assert "Video Compression" in extracted
    assert "BLC, HLC, 3D DNR" in extracted
    assert "PoE" in extracted
    assert "IP67" in extracted
    assert "Warranty period" not in extracted


def test_is_xnk_spec_url() -> None:
    handler = object.__new__(TbmtRequestHandler)
    assert handler._is_xnk_spec_url("https://xnk.local/spec/camera") is True
    assert handler._is_xnk_spec_url("https://example.com/spec.pdf") is False


def test_parse_multipart_form_data_extracts_fields_and_file() -> None:
    body = (
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="product_type"\r\n\r\n'
        b"Camera\r\n"
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="top_k"\r\n\r\n'
        b"5\r\n"
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="file"; filename="yeu-cau.docx"\r\n'
        b"Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n"
        b"fake-docx-content\r\n"
        b"--boundary123--\r\n"
    )

    fields, files = TbmtRequestHandler._parse_multipart_form_data(
        content_type="multipart/form-data; boundary=boundary123",
        body=body,
    )

    assert fields == {"product_type": "Camera", "top_k": "5"}
    assert len(files) == 1
    assert files[0]["name"] == "file"
    assert files[0]["filename"] == "yeu-cau.docx"
    assert files[0]["content"] == b"fake-docx-content"


def test_sanitize_upload_filename_strips_paths() -> None:
    assert TbmtRequestHandler._sanitize_upload_filename("../tmp/spec.pdf") == "spec.pdf"
    assert TbmtRequestHandler._sanitize_upload_filename(r"..\\tmp\\thong-so.xlsx") == "thong-so.xlsx"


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


def test_extract_relevant_datasheet_specs_aligns_each_spec_line_and_leaves_missing_blank() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    2 May tinh giam sat
    - CPU: i7-12700 (2.1 GHz-4.9 GHz, 25 MB Cache, 12 Cores, 20 Threads).
    - Memory: Ram 8GBx2.
    - Hard Disks: 1TB SSDx1.
    - Graphic Card: UHD Graphics 770 (intergrated in i5-12500/ i7-12700).
    - Window: Windows 11 Pro/3 years PSP.
    """
    datasheet_text = """
    Processor: Intel Core i7-12700, 2.1 GHz base frequency, up to 4.9 GHz, 12 cores, 20 threads
    Internal memory: 16 GB DDR4-SDRAM
    Storage: 1 TB SSD
    Operating system: No OS installed
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Core i7-12700, 2.1 GHz base frequency, up to 4.9 GHz, 12 cores, 20 threads" in extracted
    assert "- Memory: 16 GB DDR4-SDRAM" in extracted
    assert "- Hard Disks: 1 TB SSD" in extracted
    assert "- Graphic Card:" in extracted
    assert "- Window:" in extracted


def test_extract_relevant_datasheet_specs_handles_flattened_icecat_summary_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - CPU: Intel Core 7 150U.
    - Memory: Ram 8GBx2.
    - Hard Disks: 1TB SSDx1.
    - Graphic Card: Intel Graphics.
    - Window: Windows 11 Pro.
    """
    datasheet_text = """
    ma_tbmt: ICECAT-CATALOG device_index: 5666 product_type: Computer supplier: MSI
    product_name: MSI Cubi NUC 1M Intel Core 7 150U Desktop PC, NUC, SFF, Mini Computer, HTPC, (16GB RAM, 1TB Storage, Windows 11 PRO), Intel Graphics/DDR5/Dual ThunderBolt 4/Dual HDMI/Dual LAN/WiFi 6E/BT 5.3/VESA
    icecat product: MSI Cubi NUC 1M Intel Core 7 150U Desktop PC, NUC, SFF, Mini Computer, HTPC, (16GB RAM, 1TB Storage, Windows 11 PRO), Intel Graphics/DDR5/Dual ThunderBolt 4/Dual HDMI/Dual LAN/WiFi 6E/BT 5.3/VESA
    summary: MSI Cubi NUC 1M Intel Core 7 150U Desktop PC, NUC, SFF, Mini Computer, HTPC, (16GB RAM, 1TB Storage, Windows 11 PRO), Intel Graphics/DDR5/Dual ThunderBolt 4/Dual HDMI/Dual LAN/WiFi 6E/BT 5.3/VESA. Processor family: Intel Core 7, Processor model: 150U. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM, Memory clock speed: 5200 MHz. Total storage capacity: 1 TB, Storage media: SSD, Card reader integrated. On-board graphics card model: Intel Graphics. Operating system installed: Windows 11 Pro. Power supply: 120 W.
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Core 7; 150U" in extracted
    assert "- Memory: 16 GB; DDR5-SDRAM; 5200 MHz" in extracted
    assert "- Hard Disks: 1 TB; SSD, Card reader integrated" in extracted
    assert "- Graphic Card: Intel Graphics" in extracted
    assert "- Window: Windows 11 Pro" in extracted
    assert "MSI Cubi NUC" not in extracted


def test_extract_relevant_datasheet_specs_enriches_cpu_and_appends_missing_graphics_and_window() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - CPU: Intel Core 7.
    - Memory: Ram 16GB DDR5.
    """
    datasheet_text = """
    summary: MSI Cubi NUC 1M. Processor family: Intel Core 7, Processor model: 150U. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. On-board graphics card model: Intel Graphics. Operating system installed: Windows 11 Pro.
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Core 7; 150U" in extracted
    assert "- Memory: 16 GB; DDR5-SDRAM" in extracted
    assert "- Graphic Card: Intel Graphics" in extracted
    assert "- Window: Windows 11 Pro" in extracted


def test_extract_relevant_datasheet_specs_formats_power_and_trims_storage_tail() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    CPU: E-2434 3.4 GHz
    Memory: 16GB DDR5
    Hard Disks: 4TB SATA x2 RAID 1
    Power 600 W Platinum 100 - 240 VAC or 240 VDC (Single / Dual power).
    Window: Win Svr 2019 Std/3 years PSP.
    Form Factor: 1U Rack
    Bao hanh: 12 thang.
    """
    datasheet_text = """
    summary: DELL PowerEdge R360. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz, Processor model: E-2414. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. Total storage capacity: 4 TB, HDD interface: SATA III. Ethernet LAN. Power supply: 600 W. Chassis type: Rack (1U)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "CPU: Intel Xeon E; E-2414; 2.6 GHz" in extracted
    assert "Memory: 16 GB; DDR5-SDRAM" in extracted
    assert "Hard Disks: 4 TB; SATA III" in extracted
    assert "Power: 600 W" in extracted
    assert "Window:" in extracted
    assert "Form Factor: Rack (1U)" in extracted
    assert "Bao hanh:" in extracted
    assert "Ethernet LAN" not in extracted


def test_extract_relevant_datasheet_specs_skips_product_summary_chunks() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Camera Bullet
    Do phan giai toi thieu 4MP
    Cam bien 1/2.7 CMOS
    """
    datasheet_text = """
    icecat product: TP-Link INSIGHT S385 Bullet IP security camera Outdoor 3840 x 2160 pixels Wall
    datasheet_spec: CMOS, Optical sensor size: 1 / 2.7"
    datasheet_spec: 3840 x 2160
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "1 / 2.7" in extracted
    assert "Icecat product:" not in extracted


def test_extract_relevant_datasheet_specs_keeps_camera_bullet_lines_and_skips_graphics_false_positive() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    + Camera Bullet (camere ong)
    ?Do phan giai toi thieu 2MP (1920x1080).
    ?Cam bien 1/2.7" CMOS, ho tro anh sang yeu.
    ?Chuan nen H.265/H.264+ tiet kiem bang thong.
    ?Ho tro: DWDR, 3DNR, HLC, BLC, Digital Watermarking.
    ?Ho tro nhan dien nguoi (Human Detection).
    ?Tich hop Micro thu am.
    ?Ho tro PoE hoac 12VDC.
    ?Canh bao: Tampering, mat mang, xung dot IP, truy cap trai phep.
    ?Chuan bao ve: IP67.
    ?Tam nhin IR/Warm Light >= 50m.
    ?Hoat dong ngoai troi, chiu moi truong nhiet do cao/thap.
    """
    datasheet_text = """
    + Camera Bullet (camere ong) TP-Link INSIGHT S385 Bullet IP security camera Outdoor 3840 x 2160 pixels Wall
    Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")
    Video compression formats H.264, H.264+, H.265, H.265+
    VBR, BLC/3D DNR/HLC/SmartIR, 120 dB, 12V DC +- 5%, Max. 10.5 W, 5.5 mm Coaxial Power Plug, PoE: 802.3af/at, class 0, Max. 11.5 W, IP67, 184 x 74 x 74 mm, 0.525 kg, White
    Built-in microphone yes
    Power source type: DC, PoE
    Supported graphics resolutions
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert 'Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")' in extracted
    assert "Video compression formats H.264, H.264+, H.265, H.265+" in extracted
    assert "Built-in microphone yes" in extracted
    assert "Power source type: DC, PoE" in extracted
    assert "?Canh bao:" in extracted
    assert "?Chuan bao ve:" in extracted
    assert "?Hong ngoai (IR):" in extracted
    assert "?Chong nguoc sang:" in extracted
    assert "Graphic Card" not in extracted
    assert "Supported graphics resolutions" not in extracted


def test_extract_relevant_datasheet_specs_shortens_bullet_camera_labels_to_field_names() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = (
        "\u2022\u0110\u1ed9 ph\u00e2n gi\u1ea3i t\u1ed1i thi\u1ec3u 2MP (1920\u00d71080).\n"
        "\u2022C\u1ea3m bi\u1ebfn 1/2.7\" CMOS, h\u1ed7 tr\u1ee3 \u00e1nh s\u00e1ng y\u1ebfu.\n"
        "\u2022Chu\u1ea9n n\u00e9n H.265/H.264+ ti\u1ebft ki\u1ec7m b\u0103ng th\u00f4ng.\n"
    )
    datasheet_text = """
    Max. Resolution 2304 x 1296 pixels
    Optical sensor size: 25.4 / 2.8 mm (1 / 2.8")
    Video compression formats H.264, H.265
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "\u2022\u0110\u1ed9 ph\u00e2n gi\u1ea3i: Max. Resolution 2304 x 1296 pixels" in extracted
    assert "\u2022C\u1ea3m bi\u1ebfn: Optical sensor size: 25.4 / 2.8 mm (1 / 2.8\")" in extracted
    assert "\u2022Chu\u1ea9n n\u00e9n: Video compression formats H.264, H.265" in extracted
    assert "\u2022C\u1ea3m bi\u1ebfn 1/2.7" not in extracted
    assert "\u2022Chu\u1ea9n n\u00e9n H.265/H.264+" not in extracted


def test_split_technical_spec_entries_strips_pipe_row_prefix_and_dedupes_tail_lines() -> None:
    technical_spec = (
        "1 | IR Fixed-Focal Dome Network Camera | IR Fixed-Focal Dome Network Camera | C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u 1/2.9\u201d 4MP PS CMOS, 4 MP (2688 \u00d71520) @25/30 fps,\n"
        "H\u1ed7 tr\u1ee3 chu\u1ea9n H.265, H.264 encoding\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, RTP, HTTP\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c tr\u00ecnh duy\u1ec7t IE, Chrome, Firefox\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, RTP, HTTP\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c tr\u00ecnh duy\u1ec7t IE, Chrome, Firefox.\n"
    )

    entries = split_technical_spec_entries(technical_spec)
    labels = [_format_technical_spec_label(entry) for entry in entries]

    assert entries[0].startswith("C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u")
    assert labels == [
        "C\u1ea3m bi\u1ebfn:",
        "Chu\u1ea9n n\u00e9n:",
        "Giao th\u1ee9c:",
        "Tr\u00ecnh duy\u1ec7t h\u1ed7 tr\u1ee3:",
    ]


def test_split_technical_spec_entries_shortens_mixed_camera_requirement_labels() -> None:
    technical_spec = (
        "C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u 1/2.9” 4MP PS CMOS, 4 MP (2688 \u00d71520) @25/30 fps,\n"
        "H\u1ed7 tr\u1ee3 chu\u1ea9n H.265, H.264 encoding\n"
        "WDR (\u2265120dB), Day/Night (ICR), 3D NR, ROI, AWB, AGC, BLC, HLC.\n"
        "H\u1ed7 tr\u1ee3 t\u1ed1i thi\u1ec3u Dual stream, 3.6 mm Fixed Lens v\u00e0 d\u1ea3i IR t\u1ed1i thi\u1ec3u 30 Mtr\n"
        "Micro t\u00edch h\u1ee3p, t\u1ed1i thi\u1ec3u 1 k\u00eanh Audio input v\u00e0 1 k\u00eanh Audio output.\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, DNS,RTCP, NTP, RTP, HTTP, HTTPS, TCP/IP, PPPoE, NFS, UDP, ICMP, SSL, DHCP, SMTP, RTSPS, ONVIF (Profie S, Profie G, Profie T); SFTP, NAS\u2026.\n"
        "Alarm event: Network disconnection, IP conflict, illegal access, Motion detection, Video tampering, Tripwire, Intrusion, Scene changing, Audio detection, External alarm, SMD, Security exception.\n"
        "H\u1ed7 tr\u1ee3 SDK, API, v\u00e0 \u0111\u00e1p \u1ee9ng c\u00e1c ti\u00eau chu\u1ea9n an to\u00e0n theo qui \u0111\u1ecbnh.\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c tr\u00ecnh duy\u1ec7t IE, Chrome, Firefox\n"
        "\u0110\u00e1p \u1ee9ng chu\u1ea9n IP67 & IK10, 12 VDC/PoE (802.3af)"
    )

    entries = split_technical_spec_entries(technical_spec)
    labels = [_format_technical_spec_label(entry) for entry in entries]

    assert labels == [
        "C\u1ea3m bi\u1ebfn:",
        "Chu\u1ea9n n\u00e9n:",
        "Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng:",
        "\u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1:",
        "Ch\u1ee9c n\u0103ng thu \u00e2m:",
        "Giao th\u1ee9c:",
        "Tinh nang phan tich:",
        "SDK/API:",
        "Tr\u00ecnh duy\u1ec7t h\u1ed7 tr\u1ee3:",
        "Ti\u00eau chu\u1ea9n b\u1ea3o v\u1ec7:",
    ]


def test_split_technical_spec_entries_keeps_non_redundant_pipe_table_rows() -> None:
    technical_spec = (
        "1 | \u0110\u1ea7u ghi h\u00ecnh | M\u00e3 hi\u1ec7u: DHI-NVR5208-EI | C\u00e1i | 1\n"
        "2 | Camera c\u1ed1 \u0111\u1ecbnh | DAHUA DHI-ITC413-PW4D-IZ1 | C\u00e1i | 2\n"
        "3 | Camera quay qu\u00e9t | DH-SD6CE225DB-HNY | C\u00e1i | 1"
    )

    entries = split_technical_spec_entries(technical_spec)
    formatted = format_technical_spec_text_for_display(technical_spec)

    assert entries == [technical_spec]
    assert formatted == technical_spec


def test_format_technical_spec_text_for_display_renders_short_labels_with_requirement_values() -> None:
    technical_spec = (
        "1 | IR Fixed-Focal Dome Network Camera | IR Fixed-Focal Dome Network Camera | C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u 1/2.9\u201d 4MP PS CMOS, 4 MP (2688 \u00d71520) @25/30 fps,\n"
        "H\u1ed7 tr\u1ee3 chu\u1ea9n H.265, H.264 encoding\n"
        "Micro t\u00edch h\u1ee3p, t\u1ed1i thi\u1ec3u 1 k\u00eanh Audio input v\u00e0 1 k\u00eanh Audio output.\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, RTP, HTTP\n"
        "Alarm event: Network disconnection, IP conflict, illegal access.\n"
        "\u0110\u00e1p \u1ee9ng chu\u1ea9n IP67 & IK10, 12 VDC/PoE (802.3af)"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "C\u1ea3m bi\u1ebfn: 1/2.9" in formatted
    assert "Chu\u1ea9n n\u00e9n: H.265, H.264 encoding" in formatted
    assert "Ch\u1ee9c n\u0103ng thu \u00e2m: t\u1ed1i thi\u1ec3u 1 k\u00eanh Audio input" in formatted
    assert "Giao th\u1ee9c: IPv6, IPv4, RTP, HTTP" in formatted
    assert "Tinh nang phan tich: Network disconnection, IP conflict, illegal access" in formatted
    assert "Ti\u00eau chu\u1ea9n b\u1ea3o v\u1ec7: IP67 & IK10, 12 VDC/PoE (802.3af)" in formatted
    assert formatted.count("Giao th\u1ee9c:") == 1


def test_format_technical_spec_text_for_display_splits_desktop_requirements_into_correct_labels() -> None:
    technical_spec = (
        "B\u1ed9 x\u1eed l\u00fd AMD RyzenTM 5 Pro 8600G (4.35 GHz up to 5.00GHz) ho\u1eb7c core i5 th\u1ebf h\u1ec7 14 tr\u1edf l\u00ean (t\u1ed1i thi\u1ec3u 14 core v\u00e0 20 lu\u1ed3ng, 5.00GHz)\n"
        "Ngu\u1ed3n t\u1ed1i thi\u1ec3u 300W\n"
        "Windows 11 Pro 64bit, English\n"
        "1x16 GB DDR5-5200MHz\n"
        "256 GB SSD M.2 PCIe Gen3x4\n"
        "Video Card AMD/ Gigabyte Radeon RX6400 4GB GDDR6\n"
        "Ports: 1 x displayport to HDMI adapter\n"
        "2.4GHz Wireless Combo Keyboard & Mouse,\n"
        "Monitor 23.8 inches: 1920 x 1080 100Hz, Anti-glare, 1 x HDMI and cable 1.8m, 1 x audio out, 16:9 ratio"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "CPU: AMD RyzenTM 5 Pro 8600G" in formatted
    assert "Power: t\u1ed1i thi\u1ec3u 300W" in formatted
    assert "Window: 11 Pro 64bit, English" in formatted
    assert "Memory: 1x16 GB DDR5-5200MHz" in formatted
    assert "Hard Disks: 256 GB SSD M.2 PCIe Gen3x4" in formatted
    assert "Graphic Card: AMD/ Gigabyte Radeon RX6400 4GB GDDR6" in formatted
    assert "Ports: 1 x displayport to HDMI adapter" in formatted
    assert "Power: B\u1ed9 x\u1eed l\u00fd AMD" not in formatted
    assert "Window: s 11 Pro" not in formatted


def test_format_technical_spec_text_for_display_splits_storage_requirements_into_correct_labels() -> None:
    technical_spec = (
        "O cung luu tru du lieu\n"
        "- Dung luong o cung: 10TB\n"
        "- Kich thuoc: 3.5Inch\n"
        "- Toc do quay: 7200rpm\n"
        "- Bo nho Cache: 256MB Chuan giao tiep: SATA3\n"
        "- Nhu cau su dung: Chuyen cho Camera\n"
        "- Tinh nang khac: Su dung cong nghe AllFrame ho tro len den 32 camera HD/kenh, hoat dong\n"
        "24/7. Toi uu hoa phuc vu cho muc dich luu tru giam sat/ DVR/ STB.\n"
        "- Bao hanh: 1 doi 1 trong 12 thang tai noi lap dat"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "- Dung luong o cung: 10TB" in formatted
    assert "- Kich thuoc: 3.5Inch" in formatted
    assert "- Toc do quay: 7200rpm" in formatted
    assert "- Bo nho Cache: 256MB" in formatted
    assert "- Chuan giao tiep: SATA3" in formatted
    assert "- Nhu cau su dung: Chuyen cho Camera" in formatted
    assert "- Tinh nang khac: Su dung cong nghe AllFrame" in formatted
    assert "- Bao hanh: 1 doi 1 trong 12 thang tai noi lap dat" in formatted


def test_extract_icecat_next_data_payload_strips_html_shell() -> None:
    html = """
    <!DOCTYPE html><html lang="en"><head>
    <script id="__NEXT_DATA__" type="application/json">
    {"props":{"pageProps":{"data":{"featureGroups":[
        {"features":[{"name":"Audio system","value":"2-way"},{"name":"Fixed focal length","value":"3.6 mm"}]}
    ]}}}}
    </script>
    </head><body><iframe src='https://www.googletagmanager.com/ns.html?id=GTM-TSBDZMFT'></iframe></body></html>
    """

    payload = TbmtRequestHandler._extract_icecat_next_data_payload(html)

    assert "Audio system" in payload
    assert "Fixed focal length" in payload
    assert "googletagmanager" not in payload
    assert "<iframe" not in payload


def test_extract_relevant_datasheet_specs_maps_hikvision_camera_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Do phan giai: Max. Resolution 1920 x 1080
    - Cam bien hinh anh:
    - Do nhay sang:
    - Do dai tieu cu: diagonal FOV: 62°
    - Hong ngoai (IR):
    - Toc do khung hinh: 60Hz: 30fps (640 x 480, 640 x 360, 320 x 240)
    - Chuan nen video:
    - Chong nguoc sang:
    - Chuc nang thu am:
    - Giao thuc:
    - Tieu chuan bao mat:
    - Tinh nang phan tich:
    """
    datasheet_text = """
    Image Sensor 1/2.8\" Progressive Scan CMOS
    Min. Illumination Color: 0.028 Lux @ (F2.0, AGC ON)
    WDR Digital WDR
    FOV
    6 mm: Horizontal FOV: 54°, vertical FOV: 31°, diagonal FOV: 62°
    IR Range Up to 30 m
    Max. Resolution 1920 x 1080
    Main Stream 50Hz: 25fps (1920 x 1080, 1280 x 960, 1280 x 720)
    60Hz: 30fps (640 x 480, 640 x 360, 320 x 240)
    Video Compression
    Main stream: H.265/H.264
    H.264+ Main stream supports
    H.265+ Main stream supports
    Protocols TCP/IP, ICMP, HTTP, HTTPS, FTP, DHCP, DNS, DDNS, RTP, RTSP
    API ONVIF (PROFILE S), ISAPI, SDK
    Security Password protection, complicated password, HTTPS encryption
    Smart Event Line crossing detection, 1 line configurable
    Basic Event Motion detection, video tampering alarm, exception (IP address conflict, illegal login)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Do phan giai: Max. Resolution 1920 x 1080" in extracted
    assert '- Cam bien hinh anh: 1/2.8" Progressive Scan CMOS' in extracted
    assert "- Do nhay sang: Color: 0.028 Lux @ (F2.0, AGC ON)" in extracted
    assert "- Do dai tieu cu: diagonal FOV: 62" in extracted
    assert "- Hong ngoai (IR): Up to 30 m" in extracted
    assert "- Toc do khung hinh: Main Stream 50Hz: 25fps (1920 x 1080, 1280 x 960, 1280 x 720); 60Hz: 30fps (640 x 480, 640 x 360, 320 x 240)" in extracted
    assert "- Chuan nen video: Main stream: H.265/H.264" in extracted
    assert "- Chong nguoc sang: Digital WDR" in extracted
    assert "- Chuc nang thu am:" in extracted
    assert "- Giao thuc: TCP/IP, ICMP, HTTP, HTTPS, FTP, DHCP, DNS, DDNS, RTP, RTSP; ONVIF (PROFILE S), ISAPI, SDK" in extracted
    assert "- Tieu chuan bao mat: Password protection, complicated password, HTTPS encryption" in extracted
    assert "- Tinh nang phan tich: Line crossing detection, 1 line configurable; Motion detection, video tampering alarm, exception (IP address conflict, illegal login)" in extracted


def test_extract_relevant_datasheet_specs_maps_hikvision_colorvu_camera_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Do phan giai: Max. Resolution 1920 x 1080
    - Cam bien hinh anh:
    - Do nhay sang: B/W: 0 Lux with IR
    - Do dai tieu cu: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    - Hong ngoai (IR): 0 Lux with IR
    - Toc do khung hinh:
    - Chuan nen video:
    - Chong nguoc sang:
    - Chuc nang thu am:
    - Giao thuc:
    - Tieu chuan bao mat:
    - Tinh nang phan tich:
    """
    datasheet_text = """
    Image Sensor 1/2.9" Progressive Scan CMOS
    Max. Resolution 1920 x 1080
    Min. Illumination Color: 0.005 Lux @ (F1.6, AGC ON), B/W: 0 Lux with IR
    Focal Length & FOV 2.8 mm, horizontal FOV 103, vertical FOV 56, diagonal FOV 121
    4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    Supplement Light Type IR, White Light
    Supplement Light Range Up to 30 m
    IR Wavelength 850 nm
    Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720)
    60 Hz: 30 fps (1920 x 1080, 1280 x 720)
    Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)
    60 Hz: 30 fps (640 x 480, 640 x 360)
    Video Compression Main stream: H.265+/H.265/H.264+/H.264,
    Sub-stream: H.265/H.264/MJPEG
    Region of Interest (ROI) 1 fixed region for main stream
    Built-in microphone for real-time audio security
    Protocols TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP
    Security Password protection, complicated password, watermark
    Wide Dynamic Range (WDR) Digital WDR
    Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception
    API Open Network Video Interface (Profile S), ISAPI, SDK
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Do phan giai: Max. Resolution 1920 x 1080" in extracted
    assert '- Cam bien hinh anh: 1/2.9" Progressive Scan CMOS' in extracted
    assert "- Do nhay sang: Color: 0.005 Lux @ (F1.6, AGC ON); 0 Lux with IR" in extracted
    assert "- Do dai tieu cu: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99" in extracted
    assert "- Hong ngoai (IR): 0 Lux with IR" in extracted
    assert "- Toc do khung hinh: Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720); 60 Hz: 30 fps (1920 x 1080, 1280 x 720); Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)" in extracted
    assert "- Chuan nen video: Video Compression: Main stream: H.265+/H.265/H.264+/H.264,; Sub-stream: H.265/H.264/MJPEG" in extracted
    assert "- Chong nguoc sang: Wide Dynamic Range (WDR) Digital WDR" in extracted
    assert "- Chuc nang thu am: Built-in microphone for real-time audio security" in extracted
    assert "- Giao thuc: TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP; Open Network Video Interface (Profile S), ISAPI, SDK" in extracted
    assert "- Tieu chuan bao mat: Password protection, complicated password, watermark" in extracted
    assert "- Tinh nang phan tich: Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception" in extracted
    assert "Region of Interest" not in extracted
    assert "compression technology" not in extracted


def test_extract_relevant_datasheet_specs_handles_vietnamese_labels_and_wrapped_hikvision_camera_pdf() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = (
        "- \u0110\u1ed9 ph\u00e2n gi\u1ea3i: Max. Resolution 1920 x 1080\n"
        "- C\u1ea3m bi\u1ebfn h\u00ecnh \u1ea3nh:\n"
        "- \u0110\u1ed9 nh\u1ea1y s\u00e1ng: B/W: 0 Lux with IR\n"
        "- \u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99\n"
        "- H\u1ed3ng ngo\u1ea1i (IR): 0 Lux with IR\n"
        "- T\u1ed1c \u0111\u1ed9 khung h\u00ecnh:\n"
        "- Chu\u1ea9n n\u00e9n video: Video Compression Main stream: H.265+/H.265/H.264+/H.264,; Sub-stream: H.265/H.264/MJPEG\n"
        "- Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng:\n"
        "- Ch\u1ee9c n\u0103ng thu \u00e2m:\n"
        "- Giao th\u1ee9c:\n"
        "- Ti\u00eau chu\u1ea9n b\u1ea3o m\u1eadt:\n"
        "- T\u00ednh n\u0103ng ph\u00e2n t\u00edch:\n"
    )
    datasheet_text = """
    Image Sensor 1/2.9" Progressive Scan CMOS
    Max. Resolution 1920 x 1080
    Min. Illumination Color: 0.005 Lux @ (F1.6, AGC ON), B/W: 0 Lux with IR
    Focal Length & FOV 2.8 mm, horizontal FOV 103, vertical FOV 56, diagonal FOV 121
    4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720)
    60 Hz: 30 fps (1920 x 1080, 1280 x 720)
    Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)
    Video Compression Main stream: H.265+/H.265/H.264+/H.264,
    Sub-stream: H.265/H.264/MJPEG
    Wide Dynamic Range (WDR) Digital WDR
    \uf06e Built-in microphone for real-time audio security
    Security
    Password protection, complicated password, watermark, basic and digest
    authentication for HTTP, WSSE and digest authentication for Open Network Video
    Interface, security audit log, host authentication (MAC address)
    API Open Network Video Interface (Profile S, Profile T, Profile G (only -F model supports)),
    ISAPI, SDK
    Protocols TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP, NTP, IGMP, IPv4, IPv6, UDP, QoS,
    FTP, SMTP
    Basic Event Motion detection (support alarm triggering by specified target types (human and
    vehicle)), video tampering alarm, exception
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- \u0110\u1ed9 ph\u00e2n gi\u1ea3i: Max. Resolution 1920 x 1080" in extracted
    assert '- C\u1ea3m bi\u1ebfn h\u00ecnh \u1ea3nh: 1/2.9" Progressive Scan CMOS' in extracted
    assert "- \u0110\u1ed9 nh\u1ea1y s\u00e1ng: Color: 0.005 Lux @ (F1.6, AGC ON); 0 Lux with IR" in extracted
    assert "- \u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99" in extracted
    assert "- H\u1ed3ng ngo\u1ea1i (IR): 0 Lux with IR" in extracted
    assert "- T\u1ed1c \u0111\u1ed9 khung h\u00ecnh: Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720); 60 Hz: 30 fps (1920 x 1080, 1280 x 720); Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)" in extracted
    assert "- Chu\u1ea9n n\u00e9n video: Video Compression: Main stream: H.265+/H.265/H.264+/H.264,; Sub-stream: H.265/H.264/MJPEG" in extracted
    assert "- Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng: Wide Dynamic Range (WDR) Digital WDR" in extracted
    assert "- Ch\u1ee9c n\u0103ng thu \u00e2m: Built-in microphone for real-time audio security" in extracted
    assert "FTP, SMTP" in extracted
    assert "ISAPI, SDK" in extracted
    assert "Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception" in extracted
    assert "\uf06e" not in extracted


def test_extract_relevant_datasheet_specs_reads_switch_fields_from_icecat_html_json() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Giao dien cong ket noi:
    - Tieu chuan PoE:
    - Power:
    - Kha nang chuyen mach (Switching):
    - Kha nang chuyen tiep (Forwarding):
    - Bang dia chi MAC:
    - Ho tro cac tinh nang co ban:
    """
    datasheet_text = """
    "name":"Basic switching RJ-45 Ethernet ports quantity","groupId":"12","type":"numerical","required":true,"rawValue":"48","description":"","value":"48"}
    {"name":"Basic switching RJ-45 Ethernet ports type","groupId":"12","type":"dropdown","required":true,"rawValue":"Gigabit Ethernet (10/100/1000)","description":"","value":"Gigabit Ethernet (10/100/1000)"}
    {"name":"SFP+ module slots quantity","groupId":"12","type":"numerical","required":false,"rawValue":"6","description":"","value":"6"}
    {"name":"Networking standards","groupId":"35","type":"multi_dropdown","required":true,"rawValue":"IEEE 802.11d,IEEE 802.1Q,IEEE 802.1p,IEEE 802.1w,IEEE 802.3,IEEE 802.3ab,IEEE 802.3ad,IEEE 802.3ae,IEEE 802.3af,IEEE 802.3at,IEEE 802.3az,IEEE 802.3u,IEEE 802.3x","description":"","value":"IEEE 802.11d, IEEE 802.1Q, IEEE 802.1p, IEEE 802.1w, IEEE 802.3, IEEE 802.3ab, IEEE 802.3ad, IEEE 802.3ae, IEEE 802.3af, IEEE 802.3at, IEEE 802.3az, IEEE 802.3u, IEEE 802.3x"}
    {"name":"Power over Ethernet (PoE)","groupId":"174","type":"y_n","required":true,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Total Power over Ethernet (PoE) budget","groupId":"174","type":"numerical","required":false,"rawValue":"450","description":"","value":"450 W"}
    {"name":"Power over Ethernet (PoE) power per port","groupId":"174","type":"numerical","required":false,"rawValue":"30","description":"","value":"30 W"}
    {"name":"Switching capacity","groupId":"62","type":"numerical","required":true,"rawValue":"216","description":"","value":"216 Gbit/s"}
    {"name":"Forwarding rate","groupId":"62","type":"numerical","required":false,"rawValue":"160.704","description":"","value":"160.704 Mpps"}
    {"name":"MAC address table","groupId":"62","type":"numerical","required":true,"rawValue":"32000","description":"","value":"32000 entries"}
    {"name":"Port mirroring","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"IGMP snooping","groupId":"75","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Management protocols","groupId":"34","type":"text","required":false,"rawValue":"SNMP","description":"","value":"SNMP"}
    {"name":"VLAN support","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Giao dien cong ket noi: 48; Gigabit Ethernet (10/100/1000); 6" in extracted
    assert "- Tieu chuan PoE: IEEE 802.3af; IEEE 802.3at" in extracted
    assert "- Power: 450 W; 30 W" in extracted
    assert "- Kha nang chuyen mach (Switching): 216 Gbit/s" in extracted
    assert "- Kha nang chuyen tiep (Forwarding): 160.704 Mpps" in extracted
    assert "- Bang dia chi MAC: 32000 entries" in extracted
    assert "- Ho tro cac tinh nang co ban: Port mirroring; IGMP snooping; SNMP; VLAN support" in extracted
    assert "Networking standards:" not in extracted
    assert "Power over Ethernet (PoE): Yes" not in extracted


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


def test_extract_relevant_datasheet_specs_reads_monitor_fields_from_icecat_next_data_html() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Kich thuoc:
    - Do phan giai:
    - Multiple inputs:
    """
    datasheet_text = '''
    <!DOCTYPE html><html lang="en"><head><script id="__NEXT_DATA__" type="application/json">
    {"props":{"pageProps":{"data":{"featureGroups":[
        {"id":"5","name":"Display","features":[
            {"id":"944","name":"Display diagonal","value":"61 cm (24\\")"},
            {"id":"1585","name":"Display resolution","value":"1920 x 1080 pixels"},
            {"id":"11424","name":"HD type","value":"Full HD"}
        ]},
        {"id":"12","name":"Ports & interfaces","features":[
            {"id":"3566","name":"HDMI ports quantity","value":"1"},
            {"id":"6611","name":"DisplayPorts quantity","value":"1"},
            {"id":"2323","name":"VGA (D-Sub) ports quantity","value":"1"},
            {"id":"2319","name":"DVI port","value":"Yes"}
        ]}
    ]}}}}</script></head><body class="ltr bg-icecat"></body></html>
    '''

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert '- Kich thuoc: 61 cm (24")' in extracted
    assert "- Do phan giai: Full HD; 1920 x 1080 pixels" in extracted
    assert "- Multiple inputs: HDMI 1; DisplayPort 1; VGA 1; DVI" in extracted
    assert "<!DOCTYPE html>" not in extracted
    assert "<html" not in extracted.lower()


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


def test_parse_device_spec_rows_splits_plus_prefixed_device_sections() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    b. Yeu cau ky thuat
    + Camera Bullet (camere ong)
    Do phan giai toi thieu 2MP
    + Camera Dome (camera ban cau)
    Chuan bao ve IP67 + IK08
    """

    rows = handler._parse_device_spec_rows(
        technical_spec_text=technical_spec,
        fallback_label="Camera",
    )

    assert [row["index"] for row in rows] == [1, 2]
    assert [row["device_name"] for row in rows] == [
        "Camera Bullet (camere ong)",
        "Camera Dome (camera ban cau)",
    ]


def test_parse_device_spec_rows_merges_wrapped_device_labels() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    10 Thiet bi Radar
    - Tan so lam viec: 60 den 64 GHz.
    11 Cham cong khuon
    mat
    - Man hinh cam ung: LCD 7 inch.
    12 Tu Ky thuat trung
    tam Tu rack 19 inches 42UD800
    146
    """

    rows = handler._parse_device_spec_rows(
        technical_spec_text=technical_spec,
        fallback_label="Hardware equipment",
    )

    assert [row["device_name"] for row in rows] == [
        "Thiet bi Radar",
        "Cham cong khuon mat",
        "Tu Ky thuat trung tam Tu rack 19 inches 42UD800",
    ]
    assert rows[1]["technical_spec_text"].startswith("11 Cham cong khuon mat\n- Man hinh cam ung: LCD 7 inch.")
    assert rows[2]["technical_spec_text"] == "12 Tu Ky thuat trung tam Tu rack 19 inches 42UD800"


def test_build_device_rows_falls_back_to_datasheet_summary_without_matching_chunks() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera dome
        Do phan giai 4MP
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Camera dome",
                "urls": ["https://example.com/spec.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/spec.pdf": """
            brand: TP-Link
            category: Camera
            summary: Bullet IP camera
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "Summary: Bullet IP camera" in datasheet_spec_text
    assert datasheet_spec_text != ""


def test_build_datasheet_spec_text_falls_back_to_summary_when_structured_match_is_empty() -> None:
    handler = object.__new__(TbmtRequestHandler)

    datasheet_spec_text = handler._build_datasheet_spec_text(
        technical_spec_text="Camera dome\nDo phan giai 4MP",
        datasheet_content="""
        brand: TP-Link
        category: Camera
        summary: Bullet IP camera
        """,
    )

    assert "Summary: Bullet IP camera" in datasheet_spec_text
    assert datasheet_spec_text != ""


def test_build_device_rows_extracts_structured_fields_from_flattened_icecat_summary() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Thiet bi may chu
        CPU: E-2434 3.4 GHz
        Memory: 16GB DDR5
        Hard Disks: 2TB SATA x2 RAID 1
        Form Factor: 1U Rack
        """,
        fallback_label="Server",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Thiet bi may chu",
                "urls": ["https://icecat.biz/rest/product-pdf?productId=121686358&lang=en"],
            }
        ],
        datasheet_content_map={
            "https://icecat.biz/rest/product-pdf?productid=121686358&lang=en": """
            ma_tbmt: ICECAT-CATALOG
            device_index: 11504
            device_label: Server | DELL
            product_type: Server
            supplier: DELL
            product_name: DELL PowerEdge R360 server 1.2 TB Rack (1U) Intel Xeon E E-2414 2.6 GHz 16 GB DDR5-SDRAM 600 W
            datasheet_url: https://icecat.biz/rest/product-pdf?productId=121686358&lang=en
            icecat product: DELL PowerEdge R360 server 1.2 TB Rack (1U) Intel Xeon E E-2414 2.6 GHz 16 GB DDR5-SDRAM 600 W
            brand: DELL
            category: N/A
            summary: DELL PowerEdge R360. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz, Processor model: E-2414. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. Total storage capacity: 1.2 TB, HDD size: 2.5", HDD interface: Serial Attached SCSI (SAS). Ethernet LAN. Power supply: 600 W. Chassis type: Rack (1U)
            source: https://icecat.biz/rest/product-pdf?productId=121686358&lang=en
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "CPU: Intel Xeon E; E-2414; 2.6 GHz" in datasheet_spec_text
    assert "Memory: 16 GB; DDR5-SDRAM" in datasheet_spec_text
    assert "Hard Disks: 1.2 TB" in datasheet_spec_text
    assert '2.5"' in datasheet_spec_text
    assert "Form Factor: Rack (1U)" in datasheet_spec_text


def test_build_device_rows_prefers_live_icecat_pdf_text_when_summary_only_is_stored() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )
    handler._fetch_live_datasheet_text = lambda url: """
    Processor family: Intel Xeon E
    Processor model: E-2434
    Internal memory: 16 GB
    Internal memory type: DDR5-SDRAM
    Total storage capacity: 4 TB
    HDD interface: SATA III
    Power supply: 700 W
    Operating system installed: Windows Server 2019 Standard
    Warranty period: 12 months
    Chassis type: Rack (1U)
    """

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Thiet bi may chu
        - CPU: E-2434 (3.4 GHz-5.0 GHz, 12 MB Cache, 4 Cores, 8 Threads).
        - Memory: Ram 16GB DDR5*1.
        - Hard Disks: 2T 7.2K SATAx2(RAID_1).
        Power 600 W Platinum 100 - 240 VAC or 240 VDC (Single / Dual power).
        - Window: Win Svr 2019 Std/3 years PSP.
        - Form Factor: 1U Rack.
        - Bao hanh: 12 thang.
        """,
        fallback_label="Server",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Thiet bi may chu",
                "urls": ["https://icecat.biz/rest/product-pdf?productId=122274803&lang=en"],
            }
        ],
        datasheet_content_map={
            "https://icecat.biz/rest/product-pdf?productid=122274803&lang=en": """
            ma_tbmt: ICECAT-CATALOG
            icecat product: DELL PowerEdge R260
            summary: DELL PowerEdge R260. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz.
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "- Window: Windows Server 2019 Standard" in datasheet_spec_text
    assert "- Bao hanh: 12 months" in datasheet_spec_text
    assert "- CPU: Intel Xeon E; E-2434" in datasheet_spec_text
    assert "- Memory: 16 GB; DDR5-SDRAM" in datasheet_spec_text


def test_build_device_rows_prefers_live_coc_icecat_html_when_stored_content_is_stale() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )
    handler._fetch_live_datasheet_text = lambda url: """
    {"name":"Basic switching RJ-45 Ethernet ports quantity","groupId":"12","type":"numerical","required":true,"rawValue":"48","description":"","value":"48"}
    {"name":"Basic switching RJ-45 Ethernet ports type","groupId":"12","type":"dropdown","required":true,"rawValue":"Gigabit Ethernet (10/100/1000)","description":"","value":"Gigabit Ethernet (10/100/1000)"}
    {"name":"SFP+ module slots quantity","groupId":"12","type":"numerical","required":false,"rawValue":"6","description":"","value":"6"}
    {"name":"Networking standards","groupId":"35","type":"multi_dropdown","required":true,"rawValue":"IEEE 802.11d,IEEE 802.1Q,IEEE 802.1p,IEEE 802.1w,IEEE 802.3,IEEE 802.3ab,IEEE 802.3ad,IEEE 802.3ae,IEEE 802.3af,IEEE 802.3at,IEEE 802.3az,IEEE 802.3u,IEEE 802.3x","description":"","value":"IEEE 802.11d, IEEE 802.1Q, IEEE 802.1p, IEEE 802.1w, IEEE 802.3, IEEE 802.3ab, IEEE 802.3ad, IEEE 802.3ae, IEEE 802.3af, IEEE 802.3at, IEEE 802.3az, IEEE 802.3u, IEEE 802.3x"}
    {"name":"Power over Ethernet (PoE)","groupId":"174","type":"y_n","required":true,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Total Power over Ethernet (PoE) budget","groupId":"174","type":"numerical","required":false,"rawValue":"450","description":"","value":"450 W"}
    {"name":"Power over Ethernet (PoE) power per port","groupId":"174","type":"numerical","required":false,"rawValue":"30","description":"","value":"30 W"}
    {"name":"Switching capacity","groupId":"62","type":"numerical","required":true,"rawValue":"216","description":"","value":"216 Gbit/s"}
    {"name":"Forwarding rate","groupId":"62","type":"numerical","required":false,"rawValue":"160.704","description":"","value":"160.704 Mpps"}
    {"name":"MAC address table","groupId":"62","type":"numerical","required":true,"rawValue":"32000","description":"","value":"32000 entries"}
    {"name":"Port mirroring","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"IGMP snooping","groupId":"75","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Management protocols","groupId":"34","type":"text","required":false,"rawValue":"SNMP","description":"","value":"SNMP"}
    {"name":"VLAN support","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    """

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Thiet bi chuyen mach
        - Giao dien cong ket noi:
        - Tieu chuan PoE:
        - Power:
        - Kha nang chuyen mach (Switching):
        - Kha nang chuyen tiep (Forwarding):
        - Bang dia chi MAC:
        - Ho tro cac tinh nang co ban:
        """,
        fallback_label="Network switch",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Thiet bi chuyen mach",
                "urls": ["https://coc.icecat.biz/a07a98c0-b3ec-440d-afd5-853dd3711624"],
            }
        ],
        datasheet_content_map={
            "https://coc.icecat.biz/a07a98c0-b3ec-440d-afd5-853dd3711624": """
            Networking standards: IEEE 802.11d, IEEE 802.1Q, IEEE 802.1p
            Power over Ethernet (PoE)
            Rack mounting
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "- Giao dien cong ket noi: 48; Gigabit Ethernet (10/100/1000); 6" in datasheet_spec_text
    assert "- Tieu chuan PoE: IEEE 802.3af; IEEE 802.3at" in datasheet_spec_text
    assert "- Power: 450 W; 30 W" in datasheet_spec_text
    assert "- Kha nang chuyen mach (Switching): 216 Gbit/s" in datasheet_spec_text
    assert "- Kha nang chuyen tiep (Forwarding): 160.704 Mpps" in datasheet_spec_text
    assert "- Bang dia chi MAC: 32000 entries" in datasheet_spec_text
    assert "- Ho tro cac tinh nang co ban: Port mirroring; IGMP snooping; SNMP; VLAN support" in datasheet_spec_text
    assert "Networking standards:" not in datasheet_spec_text


def test_build_device_rows_prefers_live_standard_pdf_when_stored_content_is_catalog_preview() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )
    handler._fetch_live_datasheet_text = lambda url: """
    Image Sensor 1/2.9" Progressive Scan CMOS
    Max. Resolution 1920 x 1080
    Min. Illumination Color: 0.005 Lux @ (F1.6, AGC ON), B/W: 0 Lux with IR
    4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720)
    60 Hz: 30 fps (1920 x 1080, 1280 x 720)
    Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)
    Video Compression Main stream: H.265+/H.265/H.264+/H.264,
    Sub-stream: H.265/H.264/MJPEG
    Built-in microphone for real-time audio security
    Protocols TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP
    Security Password protection, complicated password, watermark
    Wide Dynamic Range (WDR) Digital WDR
    Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception
    API Open Network Video Interface (Profile S), ISAPI, SDK
    """

    url = "https://www.hikvision.com/content/dam/hikvision/products/S000000001/S000000002/S000000003/S000000004/OFR010251/M000064177/SM000042451/Data_Sheet/DS-2CD1123G2-LIUF_Datasheet_20230914.pdf"
    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera
        - Do phan giai: Max. Resolution 1920 x 1080
        - Cam bien hinh anh:
        - Do nhay sang: B/W: 0 Lux with IR
        - Do dai tieu cu: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
        - Hong ngoai (IR): 0 Lux with IR
        - Toc do khung hinh:
        - Chuan nen video:
        - Chong nguoc sang:
        - Chuc nang thu am:
        - Giao thuc:
        - Tieu chuan bao mat:
        - Tinh nang phan tich:
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Camera",
                "urls": [url],
            }
        ],
        datasheet_content_map={
            url: """
            ma_tbmt: DATASHEET-CATALOG
            product_name: DS-2CD1123G2-LIU(F)
            datasheet_highlight: Max. Resolution 1920 x 1080
            datasheet_spec: Max. Resolution 1920 x 1080
            datasheet_spec: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
            datasheet_spec: Video Compression Main stream: H.265+/H.265/H.264+/H.264,
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert '- Cam bien hinh anh: 1/2.9" Progressive Scan CMOS' in datasheet_spec_text
    assert "- Toc do khung hinh: Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720); 60 Hz: 30 fps (1920 x 1080, 1280 x 720); Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)" in datasheet_spec_text
    assert "- Chuc nang thu am: Built-in microphone for real-time audio security" in datasheet_spec_text
    assert "- Giao thuc: TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP; Open Network Video Interface (Profile S), ISAPI, SDK" in datasheet_spec_text
    assert "- Tieu chuan bao mat: Password protection, complicated password, watermark" in datasheet_spec_text
    assert "ma_tbmt: DATASHEET-CATALOG" not in datasheet_spec_text


def test_extract_relevant_datasheet_specs_normalizes_live_pdf_table_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - CPU: E-2434 (3.4 GHz-5.0 GHz, 12 MB Cache, 4 Cores, 8 Threads).
    - Memory: Ram 16GB DDR5*1.
    - Hard Disks: 2T 7.2K SATAx2(RAID_1).
    Power 600 W Platinum 100 - 240 VAC or 240 VDC (Single / Dual power).
    - Window: Win Svr 2019 Std/3 years PSP.
    - Form Factor: 1U Rack.
    - Bao hanh: 12 thang.
    """
    datasheet_text = """
    summary: DELL PowerEdge R260. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz, Processor model: E-2414. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. Total storage capacity: 4 TB. Power supply: 700 W. Chassis type: Rack (1U)
    Processor family * Intel Xeon E
    Processor model:
    E-2414
    Processor frequency * 2.6 GHz
    Processor boost frequency 4.5 GHz
    Processor cores 4
    Processor threads 8
    Processor cache 12 MB
    Internal memory type * DDR5-SDRAM
    Internal memory * 16 GB
    Total storage capacity * 4 TB
    HDD capacity 2 TB
    Number of HDDs installed 2
    HDD interface SATA III
    HDD speed 7200 RPM
    Power supply * 700 W
    Redundant power supply (RPS) support * ×
    Operating system installed * ×
    Chassis type * Rack (1U)
    Warranty period 12 month(s)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Xeon E; E-2414; 2.6 GHz" in extracted
    assert "4.5 GHz boost" in extracted
    assert "Processor model:\n" not in extracted
    assert "- Memory: 16 GB; DDR5-SDRAM" in extracted
    assert "- Hard Disks: 4 TB; 2 TB" in extracted
    assert "SATA III" in extracted
    assert "7200 RPM" in extracted
    assert "2 HDDs" in extracted
    assert "Power: 700 W" in extracted
    assert "Operating system installed" not in extracted
    assert "Redundant power supply" not in extracted
    assert "Processor family *" not in extracted
    assert "Internal memory *" not in extracted
    assert "- Form Factor: Rack (1U)" in extracted
    assert "- Bao hanh: 12 month(s)" in extracted


def test_extract_relevant_datasheet_specs_aligns_storage_requirements_by_individual_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    O cung luu tru du lieu
    - Dung luong o cung: 10TB
    - Kich thuoc: 3.5Inch
    - Toc do quay: 7200rpm
    - Bo nho Cache: 256MB Chuan giao tiep: SATA3
    - Nhu cau su dung: Chuyen cho Camera
    - Tinh nang khac: Su dung cong nghe AllFrame ho tro len den 32 camera HD/kenh, hoat dong
    24/7. Toi uu hoa phuc vu cho muc dich luu tru giam sat/ DVR/ STB.
    - Bao hanh: 1 doi 1 trong 12 thang tai noi lap dat
    """
    datasheet_text = """
    HDD capacity: 10 TB
    HDD size: 3.5"
    HDD speed: 7200 RPM
    Buffer size: 256 MB
    HDD interface: SATA III
    Usage: Surveillance storage
    AllFrame technology supports workloads of up to 180 TB/year and up to 64 HD cameras; 24/7 operation for DVR/NVR systems
    Warranty period: 12 month(s)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Dung luong o cung: 10 TB" in extracted
    assert '- Kich thuoc: 3.5"' in extracted
    assert "- Toc do quay: 7200 RPM" in extracted
    assert "- Bo nho Cache: 256 MB" in extracted
    assert "- Chuan giao tiep: SATA III" in extracted
    assert "- Nhu cau su dung: Surveillance storage" in extracted
    assert "- Tinh nang khac: AllFrame technology" in extracted
    assert "24/7 operation" in extracted
    assert "- Bao hanh: 12 month(s)" in extracted


def test_build_device_rows_repairs_missing_row_from_datasheet_hints_and_skips_orphans() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        10 Thiet bi Radar
        - Tan so lam viec: 60 den 64 GHz.
        - Pham vi phat hien: 0,2 den 6 m.
        - Goc phat hien ngang, doc: -45 den 45, -30
        den 30.
        mat
        - Man hinh cam ung: LCD 7 inch.
        - Do phan giai: Ong kinh goc rong, 2 Mega pixel.
        hien mat na.
        16 Cap mang Cap mang UTP CAT6E
        17 Cap quang Cap quang Single Mode 8FO
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {"index": 10, "device_name": "Thiet bi Radar", "urls": ["https://example.com/radar.pdf"]},
            {"index": 11, "device_name": "Cham cong khuon", "urls": ["https://example.com/face.pdf"]},
            {"index": 12, "device_name": "Tu Ky thuat trung", "urls": ["https://example.com/rack.pdf"]},
            {"index": 16, "device_name": "Cap mang Cap mang UTP CAT6E", "urls": ["https://example.com/cat6e.pdf"]},
            {"index": 17, "device_name": "Cap quang Cap quang Single Mode 8FO", "urls": ["https://example.com/8fo.pdf"]},
        ],
        datasheet_content_map={},
    )

    assert [row["index"] for row in rows] == [10, 11, 12, 16, 17]
    assert rows[0]["device_name"] == "Thiet bi Radar"
    assert rows[0]["technical_spec_text"].endswith("- Goc phat hien ngang, doc: -45 den 45, -30\nden 30.")
    assert rows[0]["display_technical_spec_text"].startswith("- Tan so lam viec:")
    assert rows[1]["device_name"] == "Cham cong khuon mat"
    assert rows[1]["technical_spec_text"].startswith("11 Cham cong khuon mat\n- Man hinh cam ung: LCD 7 inch.")
    assert rows[1]["technical_spec_text"].endswith("- Do phan giai: Ong kinh goc rong, 2 Mega pixel.\nhien mat na.")
    assert rows[1]["display_technical_spec_text"].startswith("- Man hinh cam ung: LCD 7 inch.")
    assert rows[1]["datasheets"][0]["url"] == "https://example.com/face.pdf"
    assert rows[2]["device_name"] == "Tu Ky thuat trung"
    assert rows[2]["technical_spec_text"] == "12 Tu Ky thuat trung"
    assert rows[2]["display_technical_spec_text"] == "12 Tu Ky thuat trung"


def test_build_device_rows_preserves_section_order_and_does_not_reuse_datasheet_groups_after_index_reset() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler._resolve_datasheet_content = lambda **kwargs: ""
    handler._build_datasheet_spec_text = lambda **kwargs: ""

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera IP than tru 2MP Chiec 59
        - Do phan giai: 1920 x 1080
        2 Dau ghi hinh IP 32 kenh Chiec 2
        b/ NHA KTX 2 VA 3
        1 Camera IP than tru 2MP Chiec 38
        4 Thiet bi chuyen mach cho camera Chiec 3
        C He thong cap quang
        C.1 Tu sau thu vien vao phong may chu
        1 Tu be phoi quang ngoai troi ODF 96FO Cai 1
        2 Cap quang 96Fo singlemode met 85
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {"index": 1, "device_name": "Camera IP than tru 2MP Chiec 59", "urls": ["https://example.com/cam-a.pdf"]},
            {"index": 2, "device_name": "Dau ghi hinh IP 32 kenh Chiec 2", "urls": ["https://example.com/nvr-a.pdf"]},
        ],
        datasheet_content_map={},
    )

    assert [row["device_name"] for row in rows] == [
        "Camera IP than tru 2MP Chiec 59",
        "Dau ghi hinh IP 32 kenh Chiec 2",
        "Camera IP than tru 2MP Chiec 38",
        "Thiet bi chuyen mach cho camera Chiec 3",
        "Tu be phoi quang ngoai troi ODF 96FO Cai 1",
        "Cap quang 96Fo singlemode met 85",
    ]
    assert [row["index"] for row in rows] == [1, 2, 1, 4, 1, 2]
    assert rows[0]["datasheets"][0]["url"] == "https://example.com/cam-a.pdf"
    assert rows[1]["datasheets"][0]["url"] == "https://example.com/nvr-a.pdf"
    assert rows[2]["datasheets"] == []
    assert rows[4]["datasheets"] == []


def test_parse_datasheet_groups_preserves_repeated_indices_across_sections() -> None:
    handler = object.__new__(TbmtRequestHandler)

    groups = handler._parse_datasheet_groups(
        """
        1. Camera IP than tru 2MP Chiec 59: 1) https://example.com/cam-a-1.pdf ; 2) https://example.com/cam-a-2.pdf
        2. Dau ghi hinh IP 32 kenh Chiec 2: 1) https://example.com/nvr-a-1.pdf
        1. Camera IP than tru 2MP Chiec 38: 1) https://example.com/cam-b-1.pdf ; 2) https://example.com/cam-b-2.pdf
        4. Thiet bi chuyen mach cho camera Chiec 3: 1) https://example.com/sw-b-1.pdf
        1. Tu be phoi quang ngoai troi ODF 96FO Cai 1: 1) https://example.com/odf-c-1.pdf
        2. Cap quang 96Fo singlemode met 85: 1) https://example.com/fiber-c-1.pdf
        """
    )

    assert [(group["index"], group["device_name"], len(group["urls"])) for group in groups] == [
        (1, "Camera IP than tru 2MP Chiec 59", 2),
        (2, "Dau ghi hinh IP 32 kenh Chiec 2", 1),
        (1, "Camera IP than tru 2MP Chiec 38", 2),
        (4, "Thiet bi chuyen mach cho camera Chiec 3", 1),
        (1, "Tu be phoi quang ngoai troi ODF 96FO Cai 1", 1),
        (2, "Cap quang 96Fo singlemode met 85", 1),
    ]


def test_merge_duplicate_device_rows_groups_same_spec_and_preserves_first_position() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._merge_duplicate_device_rows(
        [
            {
                "index": 4,
                "device_name": "Cap quang 8Fo Singlemode luon ong xoan chon dat m 150",
                "technical_spec_text": "4 Cap quang 8Fo Singlemode luon ong xoan chon dat m 150",
                "display_technical_spec_text": "- Fiber OSP cable, PE, Gel-filled Central Tube, 8 fiber",
                "datasheets": [
                    {
                        "url": "https://example.com/fiber.pdf",
                        "datasheet_spec_text": "Datasheet spec A",
                    }
                ],
            },
            {
                "index": 4,
                "device_name": "Cap quang 8Fo Singlemode luon ong xoan chon dat m 250",
                "technical_spec_text": "4 Cap quang 8Fo Singlemode luon ong xoan chon dat m 250",
                "display_technical_spec_text": "- Fiber OSP cable, PE, Gel-filled Central Tube, 8 fiber",
                "datasheets": [
                    {
                        "url": "https://example.com/fiber.pdf",
                        "datasheet_spec_text": "Datasheet spec A",
                    }
                ],
            },
            {
                "index": 5,
                "device_name": "Day nhay quang doi SC-LC 3m",
                "technical_spec_text": "5 Day nhay quang doi SC-LC 3m",
                "display_technical_spec_text": "- Fiber Optic Patch Cord, Duplex, Singlemode",
                "datasheets": [
                    {
                        "url": "https://example.com/patch.pdf",
                        "datasheet_spec_text": "Datasheet spec B",
                    }
                ],
            },
        ]
    )

    assert len(rows) == 2
    assert rows[0]["device_name"] == "Cap quang 8Fo Singlemode luon ong xoan chon dat m 150"
    assert rows[0]["merged_count"] == 2
    assert rows[0]["merged_device_names"] == [
        "Cap quang 8Fo Singlemode luon ong xoan chon dat m 150",
        "Cap quang 8Fo Singlemode luon ong xoan chon dat m 250",
    ]
    assert rows[0]["merged_indexes"] == [4]
    assert rows[1]["device_name"] == "Day nhay quang doi SC-LC 3m"
    assert rows[1]["merged_count"] == 1


def test_parse_device_spec_rows_returns_empty_for_heading_only_text() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._parse_device_spec_rows(
        technical_spec_text="3. Yeu cau ky thuat cua goi thau:",
        fallback_label="Hardware equipment",
    )

    assert rows == []
