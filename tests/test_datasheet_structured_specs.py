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


def test_extract_structured_datasheet_specs_does_not_truncate_icecat_next_data_at_default_limit() -> None:
    features = ",".join(
        f'{{"id":"{index}","name":"Field {index}","value":"Value {index}"}}'
        for index in range(1, 41)
    )
    entries = extract_structured_datasheet_specs(
        f'{{"props":{{"pageProps":{{"data":{{"featureGroups":[{{"id":"5","name":"Display","features":[{features}]}}]}}}}}}}}'
    )

    assert len(entries) == 40
    assert entries[0].normalized_label == "field_1"
    assert entries[-1].normalized_label == "field_40"


def test_extract_structured_datasheet_specs_reads_icecat_pdf_pipe_rows_without_default_truncation() -> None:
    entries = extract_structured_datasheet_specs(
        """
        Publication date: 15-APR-2026. Prints or copies of Information are only valid on the printed Publication date
        Brand : TP-Link Product code: INSIGHT S385(4MM)
        Performance | Audio
        Type * | IP security camera | Audio output channels | 1.0 channels
        Placement supported * | Outdoor | Audio formats supported | G.711 A-law
        Connectivity technology * | Wired | Sample rate | 8 kHz
        Maximum operating distance | 107 m | Built-in microphone | ✔
        Wide Dynamic Range (WDR) | ✔ | Number of microphones | 1
        Day/night mode | ✔ | Bit rate range | 0 - 64 Kbit/s
        Infrared (IR) cut-oﬀ ﬁlter | ✔ | Network
        Remote viewing | ✔
        Ethernet LAN * | ✔
        Dynamic range | 120 dB
        Networking standards | IEEE 802.3af, IEEE 802.3at
        Form factor * | Bullet
        Mounting type * | Wall
        Product colour * | White
        Housing material | Metal
        Protection features | Waterproof
        Live view | ✔
        International Protection (IP) code | IP67
        Weatherproof | ✔
        Compatible memory cards | MicroSD (TransFlash)
        Maximum memory card size | 512 GB
        Minimum illumination | 0 lx
        Lens viewing angle, horizontal | 91.5°
        Ethernet LAN (RJ-45) ports | 1
        Lens viewing angle, vertical | 46.1°
        DC-in jack | ✔
        Lens viewing angle, diagonal | 109.6°
        Tilt angle range | 0 - 90°
        Camera shutter speed | 1/3 to 1/10000
        Optical sensor size | 25.4 / 2.7 mm (1 / 2.7")
        Sensor type * | CMOS
        Detect distance | 107 m | Motion sensor | ✔
        Observe distance | 44 m
        Recognize distance | 21 m
        Fixed focal length | 4 mm | Web browser | ✔
        Video | Power source type * | DC, PoE
        Maximum resolution * | 3840 x 2160 pixels
        Video compression formats | H.264, H.264+, H.265, H.265+
        Disclaimer. The information published here (the "Information") is based on sources that can be considered reliable.
        """
    )

    payload = {entry.normalized_label: entry.value for entry in entries}
    assert len(entries) >= 35
    assert payload["wide_dynamic_range_wdr"] == "Yes"
    assert payload["minimum_illumination"] == "0 lx"
    assert payload["optical_sensor_size"] == '25.4 / 2.7 mm (1 / 2.7")'
    assert payload["fixed_focal_length"] == "4 mm"
    assert payload["power_source_type"] == "DC, PoE"
    assert payload["maximum_resolution"] == "3840 x 2160 pixels"
    assert payload["international_protection_ip_code"] == "IP67"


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


def test_extract_structured_datasheet_specs_reads_flattened_icecat_camera_fields_without_pipe_table() -> None:
    entries = extract_structured_datasheet_specs(
        """
        Width: 60 mm Publication date: 27-MAR-2026. Prints or copies of Information are only valid on the printed Publication date Video Total megapixels * 4 MP Video formats supported H.264 Video compression formats H.264
        IR Performance Type * IP security camera Placement supported * Indoor Connectivity technology * Wireless Wide Dynamic Range (WDR) ✔ Virtual assistant Amazon Alexa & Google Assistant Day/night mode ✔ Design; 3.6 mm
        3.6 mm Night vision Night vision * ✔ Night vision distance 10 m LED type IR Video Digital Wide Dynamic Range (DWDR) ✔ Audio Built-in speaker(s) ✔ Built-in microphone ✔ Network Wi-Fi * ✔ Wi-Fi standards 802.11b, 802.11g, Wi-Fi 4 (802.11n)
        """
    )

    payload = {entry.normalized_label: entry.value for entry in entries}
    assert payload["video_compression_formats"] == "H.264"
    assert payload["video_formats_supported"] == "H.264"
    assert payload["night_vision_distance"] == "10 m"
    assert payload["built_in_microphone"] == "Yes"


def test_extract_structured_datasheet_specs_reads_sparse_network_switch_text() -> None:
    entries = extract_structured_datasheet_specs(
        """
        Publication date: 27-MAR-2026. Prints or copies of Information are only valid on the printed Publication date
        Ernitec ELECTRA-U04-1GB-60W network switch
        Brand : Ernitec Product code: ELECTRA-U04-1GB-60W
        Product name : ELECTRA-U04-1GB-60W
        6 Port 1Gbit PoE Switch Unmanaged, 4x 10/100/1000Mbps, 1x1Gbit RJ45 + 1x1Gbit SFP, PoE 60W
        """
    )

    payload = {entry.normalized_label: entry.value for entry in entries}
    assert payload["ethernet_ports_quantity"] == "6"
    assert payload["switch_layer"] == "Unmanaged"


def test_extract_structured_datasheet_specs_reads_sparse_icecat_switch_module_rows() -> None:
    entries = extract_structured_datasheet_specs(
        """
        Publication date: 27-MAR-2026. Prints or copies of Information are only valid on the printed Publication date
        Allied Telesis XEM2-12XS v2 network switch module 10 Gigabit Ethernet, Gigabit Ethernet
        Brand : Allied Telesis Product code: XEM2-12XS V2
        Product name : XEM2-12XS v2
        The XEM2-12XS provides 12 x 1G/10G (SFP/SFP+) ports for long distance fiber connectivity.
        Network
        Ethernet interface type 10 Gigabit Ethernet, Gigabit Ethernet
        Ports & interfaces
        SFP+ module slots quantity 12
        """
    )

    payload = {entry.normalized_label: entry.value for entry in entries}
    assert payload["sfp_module_slots_quantity"] == "12"


def test_extract_structured_datasheet_specs_adds_switch_layer_for_generic_juniper_switch_rows() -> None:
    entries = extract_structured_datasheet_specs(
        """
        QFX5100-48S: Compact 1 U 10GbE data center access switch
        QFX5100-48T: Compact 1 U 10GbE data center access switch
        QFX5100-24Q: Compact 1 U high-density 40GbE data center
        QFX5100-24Q-AA: Compact 1U high-density data center switch
        QFX5100-96S: Compact 2 U high-density 10GbE aggregation
        Figure 1: QFX5100 at the access layer
        Figure 2: QFX5100 at the aggregation layer
        Figure 3: QFX5100 at the spine and leaf
        Product Description
        The QFX5100 line includes 10GbE and 40GbE fixed-configuration options with rich Layer 2,
        Layer 3, and MPLS features for data center switching architectures.
        """
    )

    payload = {entry.normalized_label: entry.value for entry in entries}
    assert payload["switch_layer"] == "L2/L3"


def test_extract_structured_datasheet_specs_keeps_switch_postpass_when_generic_rows_hit_limit() -> None:
    generic_rows = "\n".join(
        f"EX9200-{index}: Generic chassis row {index}" for index in range(1, 141)
    )
    entries = extract_structured_datasheet_specs(
        f"""
        EX9200 ETHERNET SWITCH
        DATASHEET
        {generic_rows}
        Product Description
        The EX9200 switch allows logical L2 networks over different L3 networks.
        """
    )

    payload = {entry.normalized_label: entry.value for entry in entries}
    assert payload["switch_layer"] == "L2/L3"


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
