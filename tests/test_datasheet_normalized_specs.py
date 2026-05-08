from __future__ import annotations

from src.services.datasheet_normalized_specs import (
    build_normalized_specs_content_hash,
    deserialize_normalized_datasheet_specs,
    extract_normalized_datasheet_specs,
    extract_normalized_structured_specs,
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
    assert payload["screen_size_inch"].required is True
    assert payload["resolution"].required is True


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


def test_extract_normalized_datasheet_specs_monitor_supports_split_aspect_ratio_labels() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Monitor",
        structured_specs=[
            {"label": "Native aspect ratio 16", "value": "9", "normalized_label": "native_aspect_ratio_16"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["aspect_ratio"].normalized_value == "16:9"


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
    assert payload["resolution"].normalized_value == "4 MP"
    assert payload["min_illumination_lux"].normalized_value == "0.01"
    assert payload["focal_length_mm"].normalized_value == "2.8"
    assert payload["ir_range_m"].normalized_value == "30"
    assert payload["frame_rate_fps"].normalized_value == "30"
    assert payload["wdr_support"].normalized_value == "true"
    assert payload["poe_support"].normalized_value == "true"
    assert payload["protection_rating"].normalized_value == "IP67, IK10"


def test_extract_normalized_datasheet_specs_camera_maps_compression_audio_and_protocols() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {"label": "Video Compression", "value": "H.265+/H.265/H.264+/H.264", "normalized_label": "video_compression"},
            {"label": "Built-in microphone", "value": "Yes", "normalized_label": "built_in_microphone"},
            {"label": "Protocols", "value": "TCP/IP, HTTP, HTTPS, RTP, RTSP, ONVIF", "normalized_label": "protocols"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["video_compression"].normalized_value == "H.265+, H.265, H.264+, H.264"
    assert payload["audio_function"].normalized_value == "true"
    assert payload["protocols"].normalized_value == "TCP/IP, HTTP, HTTPS, RTP, RTSP, ONVIF"


def test_extract_normalized_datasheet_specs_camera_supports_icecat_style_fallbacks() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {"label": "Sensor type", "value": "CMOS.", "normalized_label": "sensor_type"},
            {"label": "Minimum illumination", "value": "0.0003 lx", "normalized_label": "minimum_illumination"},
            {"label": "Night vision distance", "value": "30 m", "normalized_label": "night_vision_distance"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["sensor_format"].normalized_value == "CMOS"
    assert payload["min_illumination_lux"].normalized_value == "0.0003"
    assert payload["ir_range_m"].normalized_value == "30"


def test_extract_normalized_datasheet_specs_camera_supports_icecat_pdf_pipe_entries() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {"label": "Optical sensor size", "value": '25.4 / 2.7 mm (1 / 2.7")', "normalized_label": "optical_sensor_size"},
            {"label": "Maximum resolution", "value": "3840 x 2160 pixels", "normalized_label": "maximum_resolution"},
            {"label": "Minimum illumination", "value": "0 lx", "normalized_label": "minimum_illumination"},
            {"label": "Fixed focal length", "value": "4 mm", "normalized_label": "fixed_focal_length"},
            {"label": "Detect distance", "value": "107 m", "normalized_label": "detect_distance"},
            {"label": "Wide Dynamic Range (WDR)", "value": "Yes", "normalized_label": "wide_dynamic_range_wdr"},
            {"label": "Power source type", "value": "DC, PoE", "normalized_label": "power_source_type"},
            {"label": "International Protection (IP) code", "value": "IP67", "normalized_label": "international_protection_ip_code"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["sensor_format"].normalized_value == '1/2.7"'
    assert payload["resolution"].normalized_value == "3840 x 2160"
    assert payload["min_illumination_lux"].normalized_value == "0"
    assert payload["focal_length_mm"].normalized_value == "4"
    assert payload["ir_range_m"].normalized_value == "107"
    assert payload["wdr_support"].normalized_value == "true"
    assert payload["poe_support"].normalized_value == "true"
    assert payload["protection_rating"].normalized_value == "IP67"


def test_extract_normalized_datasheet_specs_camera_supports_marketing_stream_and_night_vision_labels() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {"label": "Color Night Vision", "value": "0.0001 lux @F1.0, AGC ON", "normalized_label": "color_night_vision"},
            {"label": "Mainstream 60Hz", "value": "4MP/2K/1080P (1~30fps)", "normalized_label": "mainstream_60hz"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["min_illumination_lux"].normalized_value == "0.0001"
    assert payload["resolution"].normalized_value == "4 MP"
    assert payload["frame_rate_fps"].normalized_value == "30"


def test_extract_normalized_datasheet_specs_camera_maps_fov_and_icecat_ir_distance() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {"label": "Horizontal FOV", "value": "85.5°", "normalized_label": "horizontal_fov"},
            {"label": "Vertical FOV", "value": "63.7°", "normalized_label": "vertical_fov"},
            {"label": "Diagonal FOV", "value": "110.7°", "normalized_label": "diagonal_fov"},
            {
                "label": "Built-in IR LED max IR distance",
                "value": "30 m",
                "normalized_label": "built_in_ir_led_max_ir_distance",
            },
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["horizontal_fov_deg"].normalized_value == "85.5"
    assert payload["vertical_fov_deg"].normalized_value == "63.7"
    assert payload["diagonal_fov_deg"].normalized_value == "110.7"
    assert payload["ir_range_m"].normalized_value == "30"


def test_extract_normalized_datasheet_specs_camera_extracts_resolution_from_embedded_value() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {
                "label": "Display diagonal",
                "value": '6.1 cm (2.4") Camera Built-in camera Front camera resolution (numeric) 5 MP',
                "normalized_label": "display_diagonal",
            },
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["resolution"].normalized_value == "5 MP"


def test_extract_normalized_datasheet_specs_camera_maps_storage_capacity_from_memory_labels() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Camera",
        structured_specs=[
            {
                "label": "memory",
                "value": "up to 32 GB with Micro SD (card not included)",
                "normalized_label": "memory",
            },
            {
                "label": "memory card size",
                "value": "32 GB",
                "normalized_label": "memory_card_size",
            },
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["storage_capacity_gb"].normalized_value == "32"


def test_extract_normalized_datasheet_specs_server_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Server",
        structured_specs=[
            {"label": "Processor model", "value": "Intel Xeon E-2414", "normalized_label": "processor_model"},
            {"label": "Internal memory", "value": "32 GB DDR5-SDRAM", "normalized_label": "internal_memory"},
            {"label": "Total storage capacity", "value": "1.92 TB", "normalized_label": "total_storage_capacity"},
            {"label": "Storage media", "value": "SSD", "normalized_label": "storage_media"},
            {"label": "Chassis type", "value": "Rack (1U)", "normalized_label": "chassis_type"},
            {"label": "Power supply", "value": "600 W", "normalized_label": "power_supply"},
            {"label": "Operating system installed", "value": "Windows Server 2022", "normalized_label": "operating_system_installed"},
            {"label": "Warranty period", "value": "3 year(s)", "normalized_label": "warranty_period"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["cpu_model"].normalized_value == "Intel Xeon E-2414"
    assert payload["memory_ram_gb"].normalized_value == "32"
    assert payload["storage_capacity_gb"].normalized_value == "1966.08"
    assert payload["storage_type"].normalized_value == "SSD"
    assert payload["form_factor"].normalized_value == "Rack (1U)"
    assert payload["power_supply_w"].normalized_value == "600"
    assert payload["operating_system"].normalized_value == "Windows Server 2022"
    assert payload["warranty_months"].normalized_value == "36"


def test_extract_normalized_datasheet_specs_server_supports_supported_blob_fallback() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Server",
        structured_specs=[
            {
                "label": "Supported",
                "value": '8 HDD & SSD Serial ATA II, Serial ATA III","Intel® Core™ i7 Intel UHD Graphics 770","64',
                "normalized_label": "supported",
            },
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["cpu_model"].normalized_value == "Intel® Core™ i7"
    assert payload["storage_type"].normalized_value == "SSD"


def test_extract_normalized_datasheet_specs_computer_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Computer",
        structured_specs=[
            {"label": "Processor model", "value": "Intel Core i7-13700T", "normalized_label": "processor_model"},
            {"label": "Internal memory", "value": "16 GB DDR5-SDRAM", "normalized_label": "internal_memory"},
            {"label": "Total storage capacity", "value": "1 TB", "normalized_label": "total_storage_capacity"},
            {"label": "Storage media", "value": "SSD", "normalized_label": "storage_media"},
            {"label": "Discrete graphics card model", "value": "NVIDIA GeForce RTX 4060", "normalized_label": "discrete_graphics_card_model"},
            {"label": "Operating system installed", "value": "Windows 11 Pro", "normalized_label": "operating_system_installed"},
            {"label": "Chassis type", "value": "SFF", "normalized_label": "chassis_type"},
            {"label": "Power supply", "value": "300 W", "normalized_label": "power_supply"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["cpu_model"].normalized_value == "Intel Core i7-13700T"
    assert payload["memory_ram_gb"].normalized_value == "16"
    assert payload["storage_capacity_gb"].normalized_value == "1024"
    assert payload["storage_type"].normalized_value == "SSD"
    assert payload["graphics_model"].normalized_value == "NVIDIA GeForce RTX 4060"
    assert payload["operating_system"].normalized_value == "Windows 11 Pro"
    assert payload["form_factor"].normalized_value == "SFF"
    assert payload["power_supply_w"].normalized_value == "300"
    assert payload["cpu_model"].required is True
    assert payload["memory_ram_gb"].required is True


def test_extract_normalized_datasheet_specs_computer_supports_graphics_and_storage_fallbacks() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Computer",
        structured_specs=[
            {"label": "Integrated", "value": "Intel® UHD Graphics 770", "normalized_label": "integrated"},
            {"label": "Internal", "value": 'Two 2.5" M.2 or one 3.5" SATA', "normalized_label": "internal"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["graphics_model"].normalized_value == "Intel® UHD Graphics 770"
    assert payload["storage_type"].normalized_value == "SATA"


def test_extract_normalized_datasheet_specs_computer_ignores_processor_frequency_and_keeps_family() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Computer",
        structured_specs=[
            {
                "label": "ASUS PN52-S7128AD. Processor frequency",
                "value": "3.2 GHz",
                "normalized_label": "asus_pn52_s7128ad_processor_frequency",
            },
            {
                "label": "Processor family",
                "value": "AMD Ryzen™ 7",
                "normalized_label": "processor_family",
            },
            {"label": "Internal memory", "value": "16 GB", "normalized_label": "internal_memory"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["cpu_model"].normalized_value == "AMD Ryzen™ 7"
    assert payload["cpu_model"].source_label == "Processor family"


def test_extract_normalized_datasheet_specs_computer_sanitizes_processor_model_trailing_internal() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Computer",
        structured_specs=[
            {"label": "Processor family", "value": "Intel® Core™ i7", "normalized_label": "processor_family"},
            {"label": "Processor model", "value": "i7-14700. Internal", "normalized_label": "processor_model"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["cpu_model"].normalized_value == "Intel® Core™ i7 i7-14700"
    assert payload["cpu_model"].source_label == "Processor model"


def test_extract_normalized_datasheet_specs_video_converter_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Video converter",
        structured_specs=[
            {"label": "Ethernet Wavelength", "value": '1310 nm","Hot-swap Hot-Plug support","', "normalized_label": "ethernet_wavelength"},
            {"label": "Maximum data transfer rate", "value": "10000 Mbit/s", "normalized_label": "maximum_data_transfer_rate"},
            {"label": "Interface type", "value": "SFP+", "normalized_label": "interface_type"},
            {"label": "Fiber optic connector", "value": "RJ-45", "normalized_label": "fiber_optic_connector"},
            {"label": "Maximum transfer distance", "value": "30 m", "normalized_label": "maximum_transfer_distance"},
            {"label": "Ethernet interface type", "value": "10 Gigabit Ethernet", "normalized_label": "ethernet_interface_type"},
            {"label": "SFP transceiver type", "value": "Copper", "normalized_label": "sfp_transceiver_type"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["wavelength_nm"].normalized_value == "1310"
    assert payload["data_rate_mbps"].normalized_value == "10000"
    assert payload["interface_type"].normalized_value == "SFP+"
    assert payload["connector_type"].normalized_value == "RJ-45"
    assert payload["max_distance_m"].normalized_value == "30"
    assert payload["ethernet_interface"].normalized_value == "10 Gigabit Ethernet"
    assert payload["transceiver_type"].normalized_value == "Copper"


def test_extract_normalized_datasheet_specs_storage_device_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Storage device",
        structured_specs=[
            {"label": "storage capacity", "value": "24 TB Number of storage drives", "normalized_label": "storage_capacity"},
            {"label": "Interface", "value": "Serial ATA III", "normalized_label": "interface"},
            {"label": "HDD size", "value": '3.5"', "normalized_label": "hdd_size"},
            {"label": "HDD speed", "value": "7200 RPM, Storage drive buffer", "normalized_label": "hdd_speed"},
            {"label": "Data transfer rate", "value": "5 Gbit/s.", "normalized_label": "data_transfer_rate"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["storage_capacity_gb"].normalized_value == "24576"
    assert payload["interface_type"].normalized_value == "SATA"
    assert payload["drive_form_factor"].normalized_value == '3.5"'
    assert payload["spindle_speed_rpm"].normalized_value == "7200"
    assert payload["data_rate_mbps"].normalized_value == "5120"


def test_extract_normalized_datasheet_specs_storage_device_supports_capacity_and_usb_fallbacks() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Storage device",
        structured_specs=[
            {"label": "Capacity", "value": "5 TB White", "normalized_label": "capacity"},
            {"label": "USB", "value": "USB 3.0 interface", "normalized_label": "usb"},
            {"label": "Speed", "value": "171 MB/s", "normalized_label": "speed"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["storage_capacity_gb"].normalized_value == "5120"
    assert payload["interface_type"].normalized_value == "USB"
    assert payload["data_rate_mbps"].normalized_value == "1368"


def test_extract_normalized_datasheet_specs_storage_device_supports_ssd_specific_labels() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Storage device",
        structured_specs=[
            {"label": "SSD form factor", "value": '2.5"', "normalized_label": "ssd_form_factor"},
            {"label": "SSD capacity", "value": "8 TB", "normalized_label": "ssd_capacity"},
            {"label": "USB connector", "value": "USB Type-A / USB Type-C", "normalized_label": "usb_connector"},
            {"label": "Read speed", "value": "448 MB/s", "normalized_label": "read_speed"},
            {"label": "Write speed", "value": "444 MB/s", "normalized_label": "write_speed"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["storage_capacity_gb"].normalized_value == "8192"
    assert payload["drive_form_factor"].normalized_value == '2.5"'
    assert payload["interface_type"].normalized_value == "USB"
    assert payload["data_rate_mbps"].normalized_value == "3584"


def test_extract_normalized_datasheet_specs_video_recorder_maps_bandwidth_frame_rate_and_output_resolution() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Video recorder",
        structured_specs=[
            {"label": "Incoming", "value": "64Mbps", "normalized_label": "incoming"},
            {"label": "Outgoing", "value": "64Mbps", "normalized_label": "outgoing"},
            {"label": "Frame Rate NTSC", "value": "30fps", "normalized_label": "frame_rate_ntsc"},
            {"label": "PAL", "value": "25fps", "normalized_label": "pal"},
            {
                "label": "HDMI × 1",
                "value": "3840×2160@30fps/1920×1080/1280×1024/1024×768",
                "normalized_label": "hdmi_1",
            },
            {
                "label": "VGA",
                "value": "1920×1080/1280×1024/1024×768",
                "normalized_label": "vga",
            },
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["incoming_bandwidth_mbps"].normalized_value == "64"
    assert payload["outgoing_bandwidth_mbps"].normalized_value == "64"
    assert payload["frame_rate_fps"].normalized_value == "30"
    assert payload["max_output_resolution"].normalized_value == "3840 x 2160"


def test_extract_normalized_datasheet_specs_video_recorder_maps_channels_and_raid() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Video recorder",
        structured_specs=[
            {"label": "Video input channels", "value": "64 channels", "normalized_label": "video_input_channels"},
            {"label": "RAID levels", "value": "0, 1, 5, 6, 10", "normalized_label": "raid_levels"},
            {"label": "Maximum storage capacity", "value": "320 TB", "normalized_label": "maximum_storage_capacity"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["ip_camera_input_channels"].normalized_value == "64"
    assert payload["raid_support"].normalized_value == "0/1/5/6/10"
    assert payload["storage_capacity_gb"].normalized_value == "327680"


def test_extract_normalized_datasheet_specs_cable_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Cable",
        structured_specs=[
            {"label": "Connector 1", "value": "HDMI Type A (Standard), Connector 1", "normalized_label": "connector_1"},
            {"label": "Connector 2", "value": "HDMI Type D (Micro)", "normalized_label": "connector_2"},
            {"label": "Cable length", "value": "3 m", "normalized_label": "cable_length"},
            {"label": "Cable type", "value": "DAC", "normalized_label": "cable_type"},
            {"label": "Ethernet interface type", "value": "40 Gigabit Ethernet", "normalized_label": "ethernet_interface_type"},
            {"label": "Data transfer rate", "value": "40 Gbit/s", "normalized_label": "data_transfer_rate"},
            {"label": "AWG wire size", "value": "28/30", "normalized_label": "awg_wire_size"},
            {"label": "Cable standard", "value": "Cat6", "normalized_label": "cable_standard"},
            {"label": "Cable shielding", "value": "U/UTP (UTP)", "normalized_label": "cable_shielding"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["connector_1"].normalized_value == "HDMI Type A (Standard)"
    assert payload["connector_2"].normalized_value == "HDMI Type D (Micro)"
    assert payload["cable_length_m"].normalized_value == "3"
    assert payload["cable_type"].normalized_value == "DAC"
    assert payload["ethernet_interface"].normalized_value == "40 Gigabit Ethernet"
    assert payload["data_rate_mbps"].normalized_value == "40960"
    assert payload["awg_wire_size"].normalized_value == "28/30"
    assert payload["cable_standard"].normalized_value == "Cat6"
    assert payload["cable_shielding"].normalized_value == "U/UTP (UTP)"


def test_extract_normalized_datasheet_specs_cable_falls_back_to_interface_and_rate_labels() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Cable",
        structured_specs=[
            {"label": "Fiber optic connector", "value": "LC", "normalized_label": "fiber_optic_connector"},
            {"label": "Interface type", "value": "SFP+", "normalized_label": "interface_type"},
            {"label": "Rate", "value": "10000 Mbit/s", "normalized_label": "rate"},
            {"label": "Length", "value": "3 m", "normalized_label": "length"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["connector_1"].normalized_value == "LC"
    assert payload["cable_type"].normalized_value == "SFP+"
    assert payload["data_rate_mbps"].normalized_value == "10000"
    assert payload["cable_length_m"].normalized_value == "3"


def test_extract_normalized_datasheet_specs_network_switch_maps_core_fields() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Network switch",
        structured_specs=[
            {"label": "Switch layer", "value": "L2/L3. Basic switching RJ-45 Ethernet", "normalized_label": "switch_layer"},
            {"label": "Basic switching RJ-45 Ethernet ports quantity", "value": "48.", "normalized_label": "basic_switching_rj_45_ethernet_ports_quantity"},
            {"label": "Switching capacity", "value": "96 Gbit/s.", "normalized_label": "switching_capacity"},
            {"label": "MAC address table", "value": "8000 entries", "normalized_label": "mac_address_table"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["switch_layer"].normalized_value == "L2/L3"
    assert payload["port_count"].normalized_value == "48"
    assert payload["switching_capacity_mbps"].normalized_value == "98304"
    assert payload["mac_table_entries"].normalized_value == "8000"


def test_extract_normalized_datasheet_specs_network_switch_supports_mac_table_k_suffix() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Network switch",
        structured_specs=[
            {"label": "MAC address table", "value": "16 K", "normalized_label": "mac_address_table"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["mac_table_entries"].normalized_value == "16000"


def test_extract_normalized_datasheet_specs_network_switch_supports_flattened_management_and_console_labels() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Network switch",
        structured_specs=[
            {
                "label": "Management",
                "value": "features Switch type * Unmanaged Ports & interfaces Basic switching RJ-45 Ethernet ports quantity * 5 Basic switching RJ-45 Ethernet ports type * Gigabit Ethernet (10/100/1000)",
                "normalized_label": "management",
            },
            {"label": "capacity", "value": "10 Gbit/s", "normalized_label": "capacity"},
            {"label": "Serial ports quantity", "value": "16", "normalized_label": "serial_ports_quantity"},
            {
                "label": "IPv4 and IPv6 routing support",
                "value": "IPv4 and IPv6 Layer 3 routing",
                "normalized_label": "ipv4_and_ipv6_routing_support",
            },
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["port_count"].normalized_value == "5"
    assert payload["switching_capacity_mbps"].normalized_value == "10240"
    assert payload["switch_layer"].normalized_value == "L3"


def test_extract_normalized_datasheet_specs_network_switch_supports_switch_type_and_sfp_slot_fallbacks() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Network switch",
        structured_specs=[
            {"label": "Switch type", "value": "Unmanaged", "normalized_label": "switch_type"},
            {"label": "SFP+ module slots quantity", "value": "12", "normalized_label": "sfp_module_slots_quantity"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["switch_layer"].normalized_value == "L2"
    assert payload["port_count"].normalized_value == "12"


def test_extract_normalized_datasheet_specs_network_switch_prefers_leading_port_count_over_later_sfp_quantity() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Network switch",
        structured_specs=[
            {
                "label": "Basic switching RJ-45 Ethernet ports quantity",
                "value": "24 Basic switching RJ-45 Ethernet ports type * Gigabit Ethernet (10/100/1000) Combo SFP ports quantity 4",
                "normalized_label": "basic_switching_rj_45_ethernet_ports_quantity",
            }
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["port_count"].normalized_value == "24"


def test_extract_normalized_datasheet_specs_network_switch_maps_poe_uplink_and_power_budget() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Network switch",
        structured_specs=[
            {"label": "PoE standard", "value": "IEEE 802.3af/802.3at", "normalized_label": "poe_standard"},
            {"label": "Uplink ports", "value": "2 cổng", "normalized_label": "uplink_ports"},
            {"label": "Uplink speed", "value": "1000Base-X", "normalized_label": "uplink_speed"},
            {"label": "PoE power budget", "value": "420W", "normalized_label": "poe_power_budget"},
        ],
    )

    payload = {entry.field_name: entry for entry in entries}
    assert payload["poe_support"].normalized_value == "true"
    assert payload["poe_standard"].normalized_value == "IEEE 802.3af, IEEE 802.3at"
    assert payload["uplink_port_count"].normalized_value == "2"
    assert payload["uplink_speed_mbps"].normalized_value == "1000"
    assert payload["poe_power_budget_w"].normalized_value == "420"


def test_extract_normalized_structured_specs_matches_datasheet_wrapper() -> None:
    structured_specs = [
        {"label": "Display diagonal", "value": '68.6 cm (27")', "normalized_label": "display_diagonal"},
        {"label": "Display resolution", "value": "3840 x 2160 pixels", "normalized_label": "display_resolution"},
    ]

    shared = extract_normalized_structured_specs(product_type="Monitor", structured_specs=structured_specs)
    datasheet = extract_normalized_datasheet_specs(product_type="Monitor", structured_specs=structured_specs)

    assert [item.to_dict() for item in shared] == [item.to_dict() for item in datasheet]


def test_extract_normalized_structured_specs_skips_generic_monitor_schema_for_composite_subtypes() -> None:
    structured_specs = [
        {"label": "Display diagonal", "value": '12.7 cm (5")', "normalized_label": "display_diagonal"},
        {"label": "Display resolution", "value": "1280 x 720 pixels", "normalized_label": "display_resolution"},
    ]

    assert extract_normalized_structured_specs(
        product_type="Monitor",
        product_subtype="baby_monitor",
        structured_specs=structured_specs,
    ) == []
    assert extract_normalized_datasheet_specs(
        product_type="Monitor",
        product_subtype="video_intercom",
        structured_specs=structured_specs,
    ) == []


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


def test_build_normalized_specs_content_hash_changes_with_product_subtype() -> None:
    structured_specs = [
        {"label": "Display diagonal", "value": '12.7 cm (5")', "normalized_label": "display_diagonal"},
    ]

    default_hash = build_normalized_specs_content_hash(
        product_type="Monitor",
        structured_specs=structured_specs,
    )
    composite_hash = build_normalized_specs_content_hash(
        product_type="Monitor",
        product_subtype="baby_monitor",
        structured_specs=structured_specs,
    )

    assert default_hash != composite_hash


def test_supports_normalized_specs_is_monitor_first() -> None:
    assert supports_normalized_specs("Monitor") is True
    assert supports_normalized_specs("Camera") is True
    assert supports_normalized_specs("Server") is True
    assert supports_normalized_specs("Computer") is True
    assert supports_normalized_specs("Video converter") is True
    assert supports_normalized_specs("Storage device") is True
    assert supports_normalized_specs("Video recorder") is True
    assert supports_normalized_specs("Cable") is True
    assert supports_normalized_specs("Network switch") is True


def test_serialize_normalized_datasheet_specs_includes_required_only_when_true() -> None:
    entries = extract_normalized_datasheet_specs(
        product_type="Monitor",
        structured_specs=[
            {"label": "Display diagonal", "value": '68.6 cm (27")', "normalized_label": "display_diagonal"},
            {"label": "Display brightness", "value": "350 cd/m2", "normalized_label": "display_brightness"},
        ],
    )

    payload = serialize_normalized_datasheet_specs(entries)
    decoded = deserialize_normalized_datasheet_specs(payload)
    by_field = {item["field_name"]: item for item in decoded}

    assert by_field["screen_size_inch"].get("required") is True
    assert "required" not in by_field["brightness_nits"]
