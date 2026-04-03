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
