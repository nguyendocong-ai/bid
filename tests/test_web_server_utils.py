from __future__ import annotations

from types import SimpleNamespace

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

    assert "CMOS" in extracted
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
    assert "?Tam nhin IR/Warm Light >= 50m." in extracted
    assert "?Hoat dong ngoai troi, chiu moi truong nhiet do cao/thap." in extracted
    assert "Graphic Card" not in extracted
    assert "Supported graphics resolutions" not in extracted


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
    assert "- Giao thuc: Protocols: TCP/IP, ICMP, HTTP, HTTPS, FTP, DHCP, DNS, DDNS, RTP, RTSP; API: ONVIF (PROFILE S), ISAPI, SDK" in extracted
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
    assert "- Giao thuc: Protocols: TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP; API: Open Network Video Interface (Profile S), ISAPI, SDK" in extracted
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


def test_build_device_rows_keeps_datasheet_spec_empty_without_matching_chunks() -> None:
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
    assert rows[0]["datasheets"][0]["datasheet_spec_text"] == ""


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
    assert "- Giao thuc: Protocols: TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP; API: Open Network Video Interface (Profile S), ISAPI, SDK" in datasheet_spec_text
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
    assert rows[1]["device_name"] == "Cham cong khuon mat"
    assert rows[1]["technical_spec_text"].startswith("11 Cham cong khuon mat\n- Man hinh cam ung: LCD 7 inch.")
    assert rows[1]["technical_spec_text"].endswith("- Do phan giai: Ong kinh goc rong, 2 Mega pixel.\nhien mat na.")
    assert rows[1]["datasheets"][0]["url"] == "https://example.com/face.pdf"
    assert rows[2]["device_name"] == "Tu Ky thuat trung"
    assert rows[2]["technical_spec_text"] == "12 Tu Ky thuat trung"


def test_parse_device_spec_rows_returns_empty_for_heading_only_text() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._parse_device_spec_rows(
        technical_spec_text="3. Yeu cau ky thuat cua goi thau:",
        fallback_label="Hardware equipment",
    )

    assert rows == []
