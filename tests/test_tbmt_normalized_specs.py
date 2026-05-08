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


def test_extract_normalized_tbmt_specs_monitor_prefers_labeled_resolution_over_physical_dimensions() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Màn hình Tivi 43 Inch + giá treo tivi\n"
            "- Kích cỡ màn hình: 43 inch\n"
            "- Độ phân giải: 4K\n"
            "- Kích thước có chân, đặt bàn: 964 x 629 x 266mm\n"
            "- Kích thước không chân, treo tường: 964 x 563 x 69mm\n"
        ),
        product_type="Monitor",
        device_label="Màn hình Tivi 43 Inch",
    )

    fields = {entry.field_name: entry.normalized_value for entry in entries}
    assert fields["screen_size_inch"] == "43"
    assert fields["resolution"] == "3840 x 2160"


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


def test_extract_normalized_tbmt_specs_video_recorder_infers_channels_from_ocr_label_order() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Đầu ghi hình Camera IP 16 kênh\n"
            "- Số kênh 16 kênh\n"
            "- Chuẩn nén hình ảnh H.265+/H265/H.264/MJPEG\n"
        ),
        product_type="Video recorder",
        device_label="Đầu ghi hình Camera IP 16 kênh",
    )

    fields = {entry.field_name: entry.normalized_value for entry in entries}
    assert fields["ip_camera_input_channels"] == "16"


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


def test_extract_normalized_tbmt_specs_network_switch_maps_vietnamese_labels_and_unlabeled_port_line() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Switch 8 cổng\n"
            "- 8 cổng 10/100/1000 PoE+ ports with 67W power budget\n"
            "- 2x Gigabit copper/SFP combo ports\n"
            "- Khả năng chuyển mạch: 20 Gbps\n"
            "- Bảng địa chỉ MAC: 16 K\n"
            "- Switch managed L2\n"
        ),
        product_type="Network switch",
        device_label="Switch 8 cổng",
    )

    fields = {entry.field_name: entry for entry in entries}
    assert fields["port_count"].normalized_value == "8"
    assert fields["switching_capacity_mbps"].normalized_value == "20480"
    assert fields["mac_table_entries"].normalized_value == "16000"
    assert fields["switch_layer"].normalized_value == "L2"


def test_extract_normalized_tbmt_specs_network_switch_prefers_main_port_count_over_uplink_expansion() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Switch POE\n"
            "- Switch PoE 24-cong 10/100Mbps IEEE 802.3af/802.3at\n"
            "- PoE Switch, mở rộng 2 cổng 1-port 10/100/1000Mbps\n"
            "- UPLINK RJ-45 hoặc tùy chọn cổng SFP 1000Base-X\n"
            "- để truyền dẫn khoảng cách Tích hợp nguồn cấp\n"
            "- xa\n"
            "- ,\n"
            "- 420W, dây điện châu Âu.\n"
        ),
        product_type="Network switch",
        device_label="Switch POE",
    )

    fields = {entry.field_name: entry.normalized_value for entry in entries}
    assert fields["port_count"] == "24"
    assert fields["poe_support"] == "true"
    assert fields["poe_standard"] == "IEEE 802.3af, IEEE 802.3at"
    assert fields["uplink_port_count"] == "2"
    assert fields["uplink_speed_mbps"] == "1000"
    assert fields["poe_power_budget_w"] == "420"
    assert "switching_capacity_mbps" not in fields


def test_extract_normalized_tbmt_specs_cable_maps_vietnamese_cat6_fields() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Cáp mạng Cat6 cuộn 305m\n"
            "- Chuẩn cáp: Category 6A\n"
            "- Cấu trúc: F/UTP (có lớp bọc chống nhiễu tổng)\n"
            "- Tiết diện lõi: 23AWG\n"
            "- Vỏ cáp: LSZH\n"
        ),
        product_type="Cable",
        device_label="Cáp mạng",
    )

    fields = {entry.field_name: entry for entry in entries}
    assert fields["cable_standard"].normalized_value == "Cat6A"
    assert fields["cable_shielding"].normalized_value == "F/UTP"
    assert fields["awg_wire_size"].normalized_value == "23"
    assert fields["cable_length_m"].normalized_value == "305"
    assert fields["cable_type"].normalized_value == "Copper"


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


def test_extract_normalized_tbmt_specs_computer_maps_desktop_bundle_fields() -> None:
    entries = extract_normalized_tbmt_specs(
        technical_spec_text=(
            "Bộ máy tính để bàn\n"
            "- Kiểu dáng: SLIM case nhỏ gọn, có quạt làm mát thùng máy.\n"
            "- Nguồn 250W công suất thực, AC input 145 -240V, 50/60 Hz\n"
            "- Bộ vi xử lý: Intel Pentium Gold G7400 bộ nhớ đệm 6M, 3,70 GHz\n"
            "- Bộ nhớ: 8GB DDR4; Ổ cứng: 512 GB SSD\n"
            "- Đồ hoạ: Tích hợp Intel UHD Graphics Kết nối mạng: Gigabit LAN Controller Bàn phím, chuột: CMS Kết nối USB\n"
            "- Hệ điều hành: Windows 11 bản quyền\n"
        ),
        product_type="Computer",
        device_label="Bộ máy tính để bàn",
    )

    fields = {entry.field_name: entry for entry in entries}
    assert fields["cpu_model"].normalized_value == "Intel Pentium Gold G7400 bộ nhớ đệm 6M, 3,70 GHz"
    assert fields["memory_ram_gb"].normalized_value == "8"
    assert fields["storage_capacity_gb"].normalized_value == "512"
    assert fields["storage_type"].normalized_value == "SSD"
    assert fields["graphics_model"].normalized_value == "Tích hợp Intel UHD Graphics"
    assert fields["operating_system"].normalized_value == "Windows 11 bản quyền"
    assert fields["form_factor"].normalized_value.startswith("SLIM case")
    assert fields["power_supply_w"].normalized_value == "250"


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
