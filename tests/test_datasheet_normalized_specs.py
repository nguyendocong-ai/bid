from __future__ import annotations

from src.services.datasheet_normalized_specs import (
    build_normalized_specs_content_hash,
    deserialize_normalized_datasheet_specs,
    extract_normalized_datasheet_specs,
    serialize_normalized_datasheet_specs,
    supports_normalized_specs,
)


def test_extract_normalized_datasheet_specs_monitor_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Monitor",
        structured_specs=[
            {"label": 'Display diagonal', "value": '68.6 cm (27")', "normalized_label": "display_diagonal"},
            {"label": "Display resolution", "value": "3840 x 2160 pixels", "normalized_label": "display_resolution"},
            {"label": "Display brightness", "value": "350 cd/m2", "normalized_label": "display_brightness"},
            {"label": "Refresh rate", "value": "60 Hz", "normalized_label": "refresh_rate"},
            {"label": "HDMI ports quantity", "value": "2", "normalized_label": "hdmi_ports_quantity"},
            {"label": "DisplayPorts quantity", "value": "1", "normalized_label": "displayports_quantity"},
            {"label": "USB Type-C", "value": "1", "normalized_label": "usb_type_c"},
            {"label": "VESA mounting", "value": "100 x 100 mm", "normalized_label": "vesa_mounting"},
            {"label": "Panel type", "value": "IPS", "normalized_label": "panel_type"},
            {"label": "Touchscreen", "value": "Yes", "normalized_label": "touchscreen"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["screen_size_inch"].normalized_value == "27"
    assert payload["resolution"].normalized_value == "3840 x 2160"
    assert payload["brightness_nits"].normalized_value == "350"
    assert payload["refresh_rate_hz"].normalized_value == "60"
    assert payload["hdmi_ports"].normalized_value == "2"
    assert payload["displayport_ports"].normalized_value == "1"
    assert payload["usb_c_ports"].normalized_value == "1"
    assert payload["vesa_mount"].normalized_value == "100 x 100 mm"
    assert payload["panel_type"].normalized_value == "IPS"
    assert payload["touch_support"].normalized_value == "true"


def test_extract_normalized_datasheet_specs_monitor_falls_back_to_named_resolution_tokens() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Monitor",
        structured_specs=[
            {"label": "HD type", "value": "Full HD", "normalized_label": "hd_type"},
            {"label": "Display diagonal", "value": "24 inch", "normalized_label": "display_diagonal"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["resolution"].normalized_value == "1920 x 1080"
    assert payload["screen_size_inch"].normalized_value == "24"


def test_extract_normalized_datasheet_specs_camera_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {"label": "Image Sensor", "value": '1/2.8" Progressive Scan CMOS', "normalized_label": "image_sensor"},
            {"label": "Resolution", "value": "4 MP", "normalized_label": "resolution"},
            {"label": "Min. Illumination", "value": "Color: 0.005 Lux @ (F1.6, AGC ON), B/W: 0 Lux with IR", "normalized_label": "min_illumination"},
            {"label": "Lens/FOV", "value": "2.8 mm", "normalized_label": "lens_fov"},
            {"label": "IR", "value": "Up to 30 m", "normalized_label": "ir_range"},
            {"label": "Frame Rate", "value": "30 fps", "normalized_label": "frame_rate"},
            {"label": "WDR", "value": "120 dB true WDR", "normalized_label": "wdr"},
            {"label": "Protection", "value": "IP67 & IK10", "normalized_label": "protection_rating"},
            {"label": "PoE", "value": "IEEE 802.3af", "normalized_label": "poe_standard"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["sensor_format"].normalized_value == '1/2.8"'
    assert payload["resolution"].normalized_value == "4MP"
    assert payload["min_illumination_lux"].normalized_value == "0.01"
    assert payload["focal_length_mm"].normalized_value == "2.8"
    assert payload["ir_range_m"].normalized_value == "30"
    assert payload["frame_rate_fps"].normalized_value == "30"
    assert payload["wdr_support"].normalized_value == "true"
    assert payload["poe_support"].normalized_value == "true"
    assert payload["protection_rating"].normalized_value == "IP67, IK10"


def test_normalized_datasheet_specs_roundtrip_and_hash_are_stable() -> None:
    structured_specs = [
        {"label": "Display resolution", "value": "3840 x 2160 pixels", "normalized_label": "display_resolution"},
        {"label": "Brightness", "value": "500 nits", "normalized_label": "brightness"},
    ]
    entries = extract_normalized_datasheet_specs(product_type="Monitor", structured_specs=structured_specs)

    payload = serialize_normalized_datasheet_specs(entries)
    decoded = deserialize_normalized_datasheet_specs(payload)
    hash_a = build_normalized_specs_content_hash(product_type="Monitor", structured_specs=structured_specs)
    hash_b = build_normalized_specs_content_hash(product_type="Monitor", structured_specs=list(structured_specs))

    assert len(decoded) == 2
    assert decoded[0]["field_name"]
    assert hash_a == hash_b


def test_supports_normalized_specs_is_monitor_first() -> None:
    assert supports_normalized_specs("Monitor") is True
    assert supports_normalized_specs("Camera") is True
