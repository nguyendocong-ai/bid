from __future__ import annotations

import json

import fitz

from src.services.datasheet_editable_fields import build_editable_datasheet_specs


def _make_pdf_with_text(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), text, fontsize=10)
    result = doc.tobytes()
    doc.close()
    return result


def _make_pdf_with_table_rows(rows: list[tuple[str, list[str]]]) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 100
    for label, value_lines in rows:
        page.insert_text((80, y), label, fontsize=10)
        line_y = y
        for value_line in value_lines:
            page.insert_text((240, line_y), value_line, fontsize=10)
            line_y += 13
        y = max(y + 18, line_y + 5)
    result = doc.tobytes()
    doc.close()
    return result


def test_build_editable_datasheet_specs_adds_missing_structured_fields() -> None:
    specs = build_editable_datasheet_specs(
        structured_specs=[
            {
                "label": "Resolution",
                "value": "2688 x 1520",
                "normalized_label": "resolution",
            },
            {
                "label": "Video Compression",
                "value": "H.265; H.264",
                "normalized_label": "video_compression",
            },
            {
                "label": "Audio",
                "value": "Built-in Mic",
                "normalized_label": "audio_function",
            },
        ],
        existing_specs={"resolution": {"value": "2688 x 1520"}},
        deleted_field_names={"audio_function"},
    )

    assert set(specs) == {"video_compression"}
    assert specs["video_compression"]["display_label"] == "Video Compression"
    assert specs["video_compression"]["old_value"] == "H.265; H.264"
    assert specs["video_compression"]["source_kind"] == "editable_extract"


def test_build_editable_datasheet_specs_resolves_unique_pdf_anchor() -> None:
    pdf_bytes = _make_pdf_with_text("Power Supply: 12 VDC")

    specs = build_editable_datasheet_specs(
        structured_specs=[
            {
                "label": "Power Supply",
                "value": "12 VDC",
                "normalized_label": "power_supply",
            }
        ],
        pdf_bytes=pdf_bytes,
    )

    assert specs["power_supply"]["page_number"] == 1
    rects = json.loads(specs["power_supply"]["rects_json"])
    assert len(rects) == 1
    assert len(rects[0]) == 4


def test_build_editable_datasheet_specs_resolves_ambiguous_pdf_anchor_near_label() -> None:
    pdf_bytes = _make_pdf_with_text("Power Supply: 12 VDC\nBackup Power: 12 VDC")

    specs = build_editable_datasheet_specs(
        structured_specs=[
            {
                "label": "Power Supply",
                "value": "12 VDC",
                "normalized_label": "power_supply",
            }
        ],
        pdf_bytes=pdf_bytes,
    )

    assert specs["power_supply"]["pdf_anchor_status"] == "unique"
    assert "rects_json" in specs["power_supply"]
    candidates = specs["power_supply"]["pdf_anchor_candidates"]
    assert len(candidates) == 2
    assert {candidate["page_number"] for candidate in candidates} == {1}
    assert all(candidate["rects_json"] for candidate in candidates)
    assert any("Power Supply" in candidate["snippet"] for candidate in candidates)


def test_build_editable_datasheet_specs_marks_unlabeled_ambiguous_pdf_anchor_unresolved() -> None:
    pdf_bytes = _make_pdf_with_text("Power Supply: 12 VDC\nBackup Power: 12 VDC")

    specs = build_editable_datasheet_specs(
        structured_specs=[
            {
                "label": "Voltage",
                "value": "12 VDC",
                "normalized_label": "voltage",
            }
        ],
        pdf_bytes=pdf_bytes,
    )

    assert specs["voltage"]["pdf_anchor_status"] == "unresolved"
    assert "rects_json" not in specs["voltage"]
    assert len(specs["voltage"]["pdf_anchor_candidates"]) == 2


def test_build_editable_datasheet_specs_recomputes_from_raw_text() -> None:
    specs = build_editable_datasheet_specs(
        raw_text="datasheet_spec: Frame Rate: 30fps\ndatasheet_spec: IR Distance: 50 m",
    )

    assert specs["frame_rate"]["value"] == "30fps"
    assert specs["ir_distance"]["value"] == "50 m"


def test_build_editable_datasheet_specs_reads_html_dahua_tables() -> None:
    specs = build_editable_datasheet_specs(
        raw_text=(
            "Camera\n"
            "<table>"
            "<tr><td>Image Sensor</td><td>1/2.8&quot; STARVIS</td></tr>"
            "<tr><td>RAM</td><td>1GB</td></tr>"
            "</table>"
        ),
    )

    assert specs["camera_image_sensor"]["value"] == '1/2.8" STARVIS'
    assert specs["camera_ram"]["value"] == "1GB"


def test_build_editable_datasheet_specs_reads_html_dori_rowspan_table() -> None:
    specs = build_editable_datasheet_specs(
        raw_text=(
            "Lens\n"
            "<table>"
            "<tr><td rowspan=\"2\">DORI Distance</td><td>Detect</td><td>Observe</td>"
            "<td>Recognize</td><td>Identify</td></tr>"
            "<tr><td>2540 m(8333.33 ft)</td><td>1016 m(3333.33 ft)</td>"
            "<td>508 m(1666.67 ft)</td><td>254 m(833.33 ft)</td></tr>"
            "</table>"
        ),
    )

    assert specs["lens_dori_distance"]["value"] == (
        "Detect: 2540 m (8333.33 ft); Observe: 1016 m (3333.33 ft); "
        "Recognize: 508 m (1666.67 ft); Identify: 254 m (833.33 ft)"
    )


def test_build_editable_datasheet_specs_reads_layout_dahua_tables() -> None:
    specs = build_editable_datasheet_specs(
        raw_text=(
            "Camera\n"
            "Image Sensor\n"
            "1/2.8\" STARVIS CMOS\n"
            "Effective Pixels\n"
            "4MP\n"
            "Video\n"
            "Compression\n"
            "H.265/H.264\n"
        ),
    )

    assert specs["camera_image_sensor"]["value"] == '1/2.8" STARVIS CMOS'
    assert specs["camera_effective_pixels"]["value"] == "4MP"
    assert specs["video_compression"]["value"] == "H.265/H.264"


def test_build_editable_datasheet_specs_reads_inline_layout_rows_and_continuations() -> None:
    specs = build_editable_datasheet_specs(
        raw_text=(
            "Technical Specification\n"
            "Camera\n"
            "Image Sensor 1/2.8\" STARVIS CMOS\n"
            "Power\n"
            "Power Supply DC 12V/3A\n"
            "PoE+ (802.3at)\n"
        ),
    )

    assert specs["camera_image_sensor"]["value"] == '1/2.8" STARVIS CMOS'
    assert specs["power_power_supply"]["value"] == "DC 12V/3A PoE+ (802.3at)"


def test_build_editable_datasheet_specs_reads_built_in_ir_feature() -> None:
    specs = build_editable_datasheet_specs(
        raw_text="· Built-in IR LED, max IR distance: 30 m",
    )

    assert specs["built_in_ir_led_max_ir_distance"]["value"] == "30 m"


def test_build_editable_datasheet_specs_reads_layout_dori_table() -> None:
    specs = build_editable_datasheet_specs(
        raw_text=(
            "Lens\n"
            "DORI Distance\n"
            "Detect\n"
            "Observe\n"
            "Recognize\n"
            "Identify\n"
            "2540 m\n"
            "(8333.33 ft)\n"
            "1016 m\n"
            "(3333.33 ft)\n"
            "508 m\n"
            "(1666.67 ft)\n"
            "254 m\n"
            "(833.33 ft)\n"
        ),
    )

    assert specs["lens_dori_distance"]["value"] == (
        "Detect: 2540 m (8333.33 ft); Observe: 1016 m (3333.33 ft); "
        "Recognize: 508 m (1666.67 ft); Identify: 254 m (833.33 ft)"
    )


def test_build_editable_datasheet_specs_resolves_multiline_table_value_rect() -> None:
    pdf_bytes = _make_pdf_with_table_rows(
        [
            ("Power Supply", ["DC 12V/3A", "PoE+ (802.3at)"]),
            ("Power Consumption", ["13W", "21W (IR on)"]),
        ]
    )

    specs = build_editable_datasheet_specs(
        structured_specs=[
            {
                "label": "Power - Power Supply",
                "value": "DC 12V/3A PoE+ (802.3at)",
                "normalized_label": "power_power_supply",
            }
        ],
        pdf_bytes=pdf_bytes,
    )

    assert specs["power_power_supply"]["pdf_anchor_status"] == "unique"
    rects = json.loads(specs["power_power_supply"]["rects_json"])
    assert len(rects) == 1


def test_build_editable_datasheet_specs_resolves_built_in_ir_feature_anchor() -> None:
    pdf_bytes = _make_pdf_with_text(
        "Built-in IR LED, max IR distance: 30 m\nIR Distance\n30 m (98.43 ft)"
    )

    specs = build_editable_datasheet_specs(
        raw_text="Built-in IR LED, max IR distance: 30 m",
        pdf_bytes=pdf_bytes,
    )

    spec = specs["built_in_ir_led_max_ir_distance"]
    assert spec["pdf_anchor_status"] == "unique"
    assert spec["old_value"] == "30 m"
    assert spec["page_number"] == 1
