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
