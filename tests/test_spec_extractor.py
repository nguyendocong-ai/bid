from __future__ import annotations

from src.ai.spec_extractor import TechnicalSpecExtractor


def test_spec_extractor_prefers_item_table_section_and_drops_deployment_rows() -> None:
    raw_text = """
    Muc 1. Yeu cau ky thuat
    STT | Mo ta hang hoa | DVT | So luong
    1 | Camera IP Dome (lap dat trong nha) | Chiec | 74
    Camera IP Dome 4MP
    -Do phan giai: 4MP (2560x1440)
    -AI thong minh: phan loai nguoi va phuong tien
    -Chung chi: CE
    2 | Dau ghi hinh 32 kenh | Bo | 3
    -Bang thong: In/Out >= 320 Mbps
    Toa nha | Vi tri bo tri lap dat | So luong | Hang hoa
    Nha A | Khu vuc hanh lang | 11 | - 9 Camera IP Dome 4MP
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "1 | Camera IP Dome (lap dat trong nha) | Chiec | 74" in result.technical_spec_text
    assert "-AI thong minh: phan loai nguoi va phuong tien" in result.technical_spec_text
    assert "-Chung chi: CE" in result.technical_spec_text
    assert "Nha A | Khu vuc hanh lang | 11 | - 9 Camera IP Dome 4MP" not in result.technical_spec_text


def test_spec_extractor_expands_context_around_signal_lines() -> None:
    raw_text = """
    Camera IP Dome 4MP
    -Do phan giai: 4MP (2560x1440)
    -AI thong minh: phan loai nguoi va phuong tien
    -Cloud mien phi: xem live va playback
    -Chuan: ONVIF, IP67
    -Nguon: 12V DC hoac PoE
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "-AI thong minh: phan loai nguoi va phuong tien" in result.technical_spec_text
    assert "-Cloud mien phi: xem live va playback" in result.technical_spec_text
    assert "-Chuan: ONVIF, IP67" in result.technical_spec_text


def test_spec_extractor_infers_camera_with_vietnamese_diacritics() -> None:
    raw_text = """
    Camera IP Dome 4MP
    -Độ phân giải: 4MP (2560x1440)
    -Ống kính: 2.8 mm
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert result.product_type == "Camera"


def test_spec_extractor_keeps_only_technical_requirement_section() -> None:
    raw_text = """
    1. Thoi gian thuc hien goi thau: 365 ngay
    2. Muc tieu cong viec:
    Dich vu phai duoc lap dat va dua vao su dung.
    3. Yeu cau ky thuat cua goi thau:
    a. Yeu cau chung
    + So luong : 822 Camera
    + He thong hoat dong 24/7.
    b. Yeu cau ky thuat
    + Camera Bullet
    -Do phan giai toi thieu 2MP (1920x1080)
    -Chuan nen H.265/H.264+
    -Ho tro PoE hoac 12VDC
    c. Yeu cau khac
    + Cung cap tu rack va tivi giam sat
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "b. Yeu cau ky thuat" in result.technical_spec_text
    assert "-Do phan giai toi thieu 2MP (1920x1080)" in result.technical_spec_text
    assert "-Ho tro PoE hoac 12VDC" in result.technical_spec_text
    assert "Muc tieu cong viec" not in result.technical_spec_text
    assert "a. Yeu cau chung" not in result.technical_spec_text
    assert "c. Yeu cau khac" not in result.technical_spec_text
