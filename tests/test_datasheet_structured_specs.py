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


def test_extract_structured_datasheet_specs_reads_icecat_next_data_payload() -> None:
    entries = extract_structured_datasheet_specs(
        """
        {"props":{"pageProps":{"data":{"featureGroups":[
            {"id":"5","name":"Display","features":[
                {"id":"944","name":"Display diagonal","value":"61 cm (24\\")"},
                {"id":"1585","name":"Display resolution","value":"1920 x 1080 pixels"},
                {"id":"11424","name":"HD type","value":"Full HD"}
            ]},
            {"id":"12","name":"Ports & interfaces","features":[
                {"id":"3566","name":"HDMI ports quantity","value":"1"},
                {"id":"6611","name":"DisplayPorts quantity","value":"1"},
                {"id":"2319","name":"DVI port","value":true}
            ]}
        ]}}}}
        """
    )

    assert [entry.normalized_label for entry in entries] == [
        "display_diagonal",
        "display_resolution",
        "hd_type",
        "hdmi_ports_quantity",
        "displayports_quantity",
        "dvi_port",
    ]
    assert [entry.value for entry in entries] == [
        '61 cm (24")',
        "1920 x 1080 pixels",
        "Full HD",
        "1",
        "1",
        "Yes",
    ]


def test_extract_structured_datasheet_specs_reads_flattened_axis_style_fields() -> None:
    entries = extract_structured_datasheet_specs(
        """
        AXIS P3905-R Network Camera Camera Image sensor 1/2.8” Progressive scan RGB CMOS
        Lens 3.6 mm, F2.0 Horizontal field of view 87° Vertical field of view 47°
        Minimum illumination Color: 0.2 lux Shutter time 1/28000 s to 2 s
        """
    )

    normalized_labels = [entry.normalized_label for entry in entries]
    for expected in (
        "image_sensor",
        "lens",
        "horizontal_field_of_view",
        "vertical_field_of_view",
        "minimum_illumination",
        "shutter_time",
    ):
        assert expected in normalized_labels


def test_extract_structured_datasheet_specs_reads_flattened_lg_ops_fields() -> None:
    entries = extract_structured_datasheet_specs(
        """
        Specifications Model Name OPSP-5LENA CPU Intel Core i5-1340P
        Cores/Threads 12 (P x 4 + E x 8) Memory DDR4 16GB Graphics Intel Iris Xe Graphics
        Storage 256GB NVMe SSD LAN (RJ45) 1
        """
    )

    normalized_labels = [entry.normalized_label for entry in entries]
    for expected in (
        "model_name",
        "cpu",
        "cores_threads",
        "memory",
        "graphics",
        "storage",
        "lan_rj45",
    ):
        assert expected in normalized_labels


def test_extract_structured_datasheet_specs_reads_monitor_energy_label_summary() -> None:
    entries = extract_structured_datasheet_specs(
        "33 kWh/1000h 45 kWh/1000h 3840 px 2160px 80 cm 32″ HP, Inc. HP 732pk (HSD-0124-A)"
    )

    assert [entry.normalized_label for entry in entries] == [
        "energy_consumption_sdr",
        "energy_consumption_hdr",
        "display_resolution",
        "display_diagonal",
    ]
    assert [entry.value for entry in entries] == [
        "33 kWh/1000h",
        "45 kWh/1000h",
        "3840 x 2160 px",
        "80 cm (32 in)",
    ]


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
