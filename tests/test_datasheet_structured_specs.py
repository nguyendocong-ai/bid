from __future__ import annotations

from src.services.datasheet_structured_specs import (
    deserialize_structured_datasheet_specs,
    extract_structured_datasheet_specs,
    serialize_structured_datasheet_specs,
)


def test_extract_structured_datasheet_specs_extracts_key_value_lines() -> None:
    entries = extract_structured_datasheet_specs(
        """
        Product Name: Sony BRAVIA FW-98BZ53L professional display
        Brightness: 500 nits
        Resolution: 3840 x 2160
        HDMI ports quantity: 4
        """
    )

    assert len(entries) == 3
    assert entries[0].label == "Brightness"
    assert entries[0].value == "500 nits"
    assert entries[0].normalized_label == "brightness"
    assert entries[1].normalized_label == "resolution"
    assert entries[2].normalized_label == "hdmi_ports_quantity"


def test_extract_structured_datasheet_specs_splits_flattened_field_chunks() -> None:
    entries = extract_structured_datasheet_specs(
        "Processor family: Intel Xeon Processor cores: 8 Internal memory: 16 GB"
    )

    assert [entry.normalized_label for entry in entries] == [
        "processor_family",
        "processor_cores",
        "internal_memory",
    ]
    assert [entry.value for entry in entries] == ["Intel Xeon", "8", "16 GB"]


def test_extract_structured_datasheet_specs_skips_metadata_and_dedupes() -> None:
    entries = extract_structured_datasheet_specs(
        """
        product_type: Monitor
        datasheet_url: https://example.com/spec.pdf
        datasheet_spec: Brightness: 500 nits
        Brightness: 500 nits
        """
    )

    assert len(entries) == 1
    assert entries[0].normalized_label == "brightness"


def test_serialize_and_deserialize_structured_datasheet_specs_roundtrip() -> None:
    entries = extract_structured_datasheet_specs("Brightness: 500 nits\nResolution: 3840 x 2160")

    payload = serialize_structured_datasheet_specs(entries)
    decoded = deserialize_structured_datasheet_specs(payload)

    assert decoded == [
        {
            "label": "Brightness",
            "value": "500 nits",
            "normalized_label": "brightness",
        },
        {
            "label": "Resolution",
            "value": "3840 x 2160",
            "normalized_label": "resolution",
        },
    ]
