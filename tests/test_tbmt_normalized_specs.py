from __future__ import annotations

from src.services.tbmt_normalized_specs import (
    build_normalized_tbmt_query_text,
    build_tbmt_normalized_specs_content_hash,
    build_tbmt_structured_specs,
    extract_normalized_tbmt_specs,
)


def test_build_tbmt_structured_specs_extracts_labeled_monitor_lines() -> None:
    structured_specs = build_tbmt_structured_specs(
        technical_spec_text="""
        1 Man hinh giam sat 27 inch
        - Do phan giai: 3840 x 2160
        - Do sang: 350 nits
        - Tan so quet: 60 Hz
        """,
        product_type="Monitor",
        device_label="Man hinh giam sat",
    )

    assert {"label": "Do phan giai", "value": "3840 x 2160", "normalized_label": "do phan giai"} in structured_specs
    assert {"label": "Do sang", "value": "350 nits", "normalized_label": "do sang"} in structured_specs


def test_extract_normalized_tbmt_specs_monitor_adds_synthetic_screen_size_and_resolution() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text="Man hinh 27 inch UHD, 2 x HDMI, cam ung",
        product_type="Monitor",
        device_label="Man hinh hien thi",
    )

    fields = {entry.field_name: entry.normalized_value for entry in entries}
    assert fields["screen_size_inch"] == "27"
    assert fields["resolution"] == "3840 x 2160"
    assert fields["hdmi_ports"] == "2"
    assert fields["touch_support"] == "true"


def test_build_normalized_tbmt_query_text_appends_rendered_normalized_specs() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text="Monitor 27 inch\nDo sang: 500 nits",
        product_type="Monitor",
        device_label="Monitor",
    )

    query_text = build_normalized_tbmt_query_text(
        technical_spec_text="Monitor 27 inch\nDo sang: 500 nits",
        normalized_specs=entries,
    )

    assert "Screen Size: 27 inch" in query_text
    assert "Brightness: 500 nits" in query_text


def test_extract_normalized_tbmt_specs_video_recorder_infers_ip_camera_input_channels_from_title() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Đầu ghi hình 64 kênh camera IP 3U 16HDD\n"
            "- Chuẩn nén: H.265+\n"
            "- RAID: 0/1/5/6/10\n"
        ),
        product_type="Video recorder",
        device_label="Đầu ghi hình",
    )

    fields = {entry.field_name: entry for entry in entries}
    assert fields["ip_camera_input_channels"].normalized_value == "64"
    assert fields["raid_support"].normalized_value == "0/1/5/6/10"


def test_extract_normalized_tbmt_specs_storage_device_maps_vietnamese_drive_specs() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Ổ cứng lưu trữ dữ liệu\n"
            "- Dung lượng ổ cứng: 10TB\n"
            "- Kích thước: 3.5Inch\n"
            "- Tốc độ quay: 7200rpm\n"
            "- Bộ nhớ Cache: 256MB Chuẩn giao tiếp: SATA3\n"
            "- Nhu cầu sử dụng: Chuyên cho Camera\n"
            "- Tính năng khác: Sử dụng công nghệ AllFrame hỗ trợ lên đến 32 camera HD/kênh, hoạt động 24/7.\n"
        ),
        product_type="Storage device",
        device_label="Ổ cứng lưu trữ dữ liệu",
    )

    fields = {entry.field_name: entry for entry in entries}
    assert fields["storage_capacity_gb"].normalized_value == "10240"
    assert fields["drive_form_factor"].normalized_value == '3.5"'
    assert fields["spindle_speed_rpm"].normalized_value == "7200"
    assert fields["interface_type"].normalized_value == "SATA"


def test_extract_normalized_tbmt_specs_camera_maps_unlabeled_core_lines() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Camera giám sát\n"
            '- Độ phân giải 4MP @1/2.9" CMOS cảm biến hình ảnh\n'
            "- Tiêu cự: 3.6mm\n"
            "- Tầm nhìn ban đêm : 50m hồng ngoại, 50m đèn trợ sáng\n"
            "- 12VDC, PoE\n"
            "- Kim loại, IP67\n"
        ),
        product_type="Camera",
        device_label="Camera giám sát",
    )

    fields = {entry.field_name: entry for entry in entries}
    assert fields["resolution"].normalized_value == "4 MP"
    assert fields["sensor_format"].normalized_value == '1/2.9"'
    assert fields["focal_length_mm"].normalized_value == "3.6"
    assert fields["ir_range_m"].normalized_value == "50"
    assert fields["poe_support"].normalized_value == "true"
    assert fields["protection_rating"].normalized_value == "IP67"


def test_extract_normalized_tbmt_specs_camera_splits_compound_sensor_line() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Camera giám sát\n"
            '- Cảm biến: 1/2.9" 4MP PS CMOS, 4 MP (2688 x 1520) @25/30 fps\n'
        ),
        product_type="Camera",
        device_label="Camera giám sát",
    )

    fields = {entry.field_name: entry for entry in entries}
    assert fields["sensor_format"].normalized_value == '1/2.9"'
    assert fields["resolution"].normalized_value == "4 MP"
    assert fields["frame_rate_fps"].normalized_value == "30"


def test_build_tbmt_structured_specs_strips_trailing_table_header_noise() -> None:
    structured_specs = build_tbmt_structured_specs(
        technical_spec_text=(
            "Man hinh giam sat\n"
            "- Multiple inputs: HDMI, USB, VGA, Display Port. 146 TT Ten hang hoa/dich vu Yeu cau ky thuat\n"
        ),
        product_type="Monitor",
        device_label="Man hinh giam sat",
    )

    assert {
        "label": "Multiple inputs",
        "value": "HDMI, USB, VGA, Display Port",
        "normalized_label": "multiple inputs",
    } in structured_specs


def test_build_tbmt_structured_specs_strips_trailing_table_header_noise_with_row_prefix() -> None:
    structured_specs = build_tbmt_structured_specs(
        technical_spec_text=(
            "Man hinh giam sat\n"
            "- Multiple inputs: HDMI, USB, VGA, Display Port. 146 TT Tên hàng hóa/dịch vụ Yêu cầu kỹ thuật\n"
        ),
        product_type="Monitor",
        device_label="Man hinh giam sat",
    )

    assert {
        "label": "Multiple inputs",
        "value": "HDMI, USB, VGA, Display Port",
        "normalized_label": "multiple inputs",
    } in structured_specs


def test_tbmt_normalized_specs_content_hash_changes_with_text() -> None:
    hash_a = build_tbmt_normalized_specs_content_hash(
        product_type="Monitor",
        device_label="Monitor",
        technical_spec_text="Brightness: 300 nits",
    )
    hash_b = build_tbmt_normalized_specs_content_hash(
        product_type="Monitor",
        device_label="Monitor",
        technical_spec_text="Brightness: 500 nits",
    )

    assert hash_a != hash_b
