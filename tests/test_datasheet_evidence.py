from src.services import datasheet_evidence
from src.services.datasheet_evidence import (
    build_datasheet_relevance_corpus,
    build_preferred_datasheet_spec_text,
    dedupe_datasheet_spec_labels,
)


def test_build_preferred_datasheet_spec_text_falls_back_from_normalized_to_structured_and_raw() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="Monitor 27 inch\nBrightness: 500 nits\nResolution: 3840 x 2160",
        datasheet_content="summary: Professional display",
        datasheet_raw_text="Brightness: 500 nits\nResolution: 3840 x 2160\nContrast ratio: 1000:1",
        structured_specs=[{"label": "Screen size", "value": "27 inch", "normalized_label": "screen_size"}],
        normalized_specs={"refresh_rate_hz": "60"},
    )

    assert "Brightness: 500 nits" in datasheet_spec_text
    assert "Resolution: 3840 x 2160" in datasheet_spec_text
    assert "Refresh rate" not in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_prefers_primary_structured_evidence_before_raw_text() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="Monitor 27 inch\nBrightness: 500 nits\nResolution: 3840 x 2160",
        datasheet_content="summary: Professional display",
        datasheet_raw_text="Brightness: 450 nits\nResolution: 1920 x 1080\nContrast ratio: 1000:1",
        structured_specs=[
            {"label": "Screen size", "value": "27 inch", "normalized_label": "screen_size"},
            {"label": "Brightness", "value": "500 nits", "normalized_label": "brightness"},
            {"label": "Resolution", "value": "3840 x 2160", "normalized_label": "resolution"},
        ],
    )

    assert "Brightness: 500 nits" in datasheet_spec_text
    assert "Resolution: 3840 x 2160" in datasheet_spec_text
    assert "Brightness: 450 nits" not in datasheet_spec_text
    assert "Resolution: 1920 x 1080" not in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_orders_lines_by_technical_spec(monkeypatch) -> None:
    monkeypatch.setattr(
        datasheet_evidence,
        "_extract_datasheet_spec_lines",
        lambda **kwargs: [
            "- Resolution: 3840 x 2160",
            "- Brightness: 500 nits",
            "- Refresh rate: 60 Hz",
        ],
    )
    monkeypatch.setattr(
        datasheet_evidence,
        "_has_sufficient_extracted_evidence",
        lambda **kwargs: True,
    )

    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="Monitor 27 inch\nBrightness: 500 nits\nResolution: 3840 x 2160\nRefresh rate: 60 Hz",
        structured_specs=[{"label": "Resolution", "value": "3840 x 2160"}],
    )

    assert datasheet_spec_text.splitlines() == [
        "- Brightness: 500 nits",
        "- Resolution: 3840 x 2160",
        "- Refresh rate: 60 Hz",
    ]


def test_build_datasheet_relevance_corpus_combines_sparse_layers_in_priority_order() -> None:
    corpus = build_datasheet_relevance_corpus(
        datasheet_content="summary: Preview only",
        datasheet_raw_text="Brightness: 500 nits\nHDMI: 2",
        structured_specs=[{"label": "Resolution", "value": "3840 x 2160", "normalized_label": "resolution"}],
        normalized_specs={"screen_size_inch": "27"},
        max_total_chars=400,
    )

    first_section, second_section, third_section = corpus.split("\n\n", 2)
    assert "screen size inch: 27" in first_section.lower()
    assert "Resolution: 3840 x 2160" in second_section
    assert "Brightness: 500 nits" in third_section
    assert "summary: Preview only" in corpus


def test_build_preferred_datasheet_spec_text_does_not_append_graphic_card_for_camera_power_lines() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="""
        + Camera Bullet (camere ong)
        ?Do phan giai toi thieu 2MP (1920x1080).
        ?Cam bien 1/2.7" CMOS, ho tro anh sang yeu.
        ?Chuan nen H.265/H.264+ tiet kiem bang thong.
        ?Ho tro PoE hoac 12VDC.
        ?Nguon cap 12VDC/PoE.
        ?Tich hop Micro thu am.
        ?Chuan bao ve: IP67.
        ?Tam nhin IR/Warm Light >= 50m.
        """,
        structured_specs=[
            {"label": "Audio output channels", "value": "1.0 channels", "normalized_label": "audio_output_channels"},
            {"label": "Image sensor number", "value": "1", "normalized_label": "image_sensor_number"},
            {"label": "Optical sensor size", "value": '25.4 / 2.7 mm (1 / 2.7")', "normalized_label": "optical_sensor_size"},
            {"label": "Maximum resolution", "value": "3840 x 2160 pixels", "normalized_label": "maximum_resolution"},
            {"label": "Supported graphics resolutions", "value": "1280 x 720 (HD 720), 1920 x 1080", "normalized_label": "supported_graphics_resolutions"},
            {"label": "Built-in microphone", "value": "Yes", "normalized_label": "built_in_microphone"},
            {"label": "Power source type", "value": "DC, PoE", "normalized_label": "power_source_type"},
            {"label": "International Protection (IP) code", "value": "IP67", "normalized_label": "international_protection_ip_code"},
            {"label": "Night vision distance", "value": "50 m", "normalized_label": "night_vision_distance"},
            {"label": "LED type", "value": "IR/Warm Light", "normalized_label": "led_type"},
        ],
        normalized_specs={
            "sensor_format": '1/2.7"',
            "resolution": "3840 x 2160",
            "ir_range_m": "50",
            "protection_rating": "IP67",
        },
    )

    assert "Graphic Card" not in datasheet_spec_text
    assert "Supported graphics resolutions" not in datasheet_spec_text
    assert "1.0 channels" not in datasheet_spec_text
    assert "number: 1" not in datasheet_spec_text
    assert "m: 50" not in datasheet_spec_text
    assert "Max. Resolution 3840 x 2160 pixels" in datasheet_spec_text
    assert 'Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")' in datasheet_spec_text
    assert "Built-in microphone: Yes" in datasheet_spec_text
    assert "50 m" in datasheet_spec_text
    assert "Power: DC, PoE" in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_strips_icecat_app_shell_tail() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="""
        Màn hình quan sát
        - Kích thước 27 inch
        - Độ phân giải 3840 x 2160
        """,
        datasheet_content=(
            'Display diagonal: 68.6 cm (27")","rtb":[],"story":null,"videos":[],"tour3d":[{"ID":"x"}],'
            '"related":[{"id":0,"productName":"Monitor arm"}],"cocLink":null,"multimedia":[{"id":"m"}],"reviews":[]}}'
        ),
    )

    assert '68.6 cm (27")' in datasheet_spec_text
    assert '"tour3d":' not in datasheet_spec_text
    assert '"related":' not in datasheet_spec_text
    assert '"multimedia":' not in datasheet_spec_text
    assert '"rtb":' not in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_keeps_only_ip_codes_from_icecat_protection_marketing() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="""
        Camera giám sát
        - Tiêu chuẩn bảo vệ:
        """,
        datasheet_content=(
            r'Reliable IP67 for stable outdoor performance","Flexible Management and; '
            r'\u003cb\u003ePoE \u0026 IP67; \u003c/b\u003eOutdoor PoE connection makes your wiring remarkably easy. '
            r'Reliable IP67 enables stable outdoor performance'
        ),
    )

    assert "- Tiêu chuẩn bảo vệ: IP67" in datasheet_spec_text
    assert "Reliable IP67" not in datasheet_spec_text
    assert "Outdoor PoE connection" not in datasheet_spec_text
    assert "Flexible Management" not in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_strips_icecat_json_noise_from_supported_video_formats() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="""
        Camera giám sát
        - Chuẩn nén:
        """,
        datasheet_content=(
            'H.265: 3 kbps–20480 kbps","description":"","value":"H.264: 3 kbps–20480 kbps; '
            'Video compression formats H.264, H.265; Video formats supported: H.264, H.264B, H.265'
        ),
    )

    assert "- Chuẩn nén: Video compression formats H.264, H.265; Video formats supported: H.264, H.264B, H.265" in datasheet_spec_text
    assert 'description":"","value":"' not in datasheet_spec_text
    assert "20480 kbps" not in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_recomputes_flattened_icecat_camera_specs_from_raw_text() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="""
        Camera giám sát
        - Chuẩn nén:
        - Chống ngược sáng:
        - Hồng ngoại (IR):
        - Chức năng thu âm:
        """,
        datasheet_raw_text="""
        Width: 60 mm Publication date: 27-MAR-2026. Prints or copies of Information are only valid on the printed Publication date Video Total megapixels * 4 MP Video formats supported H.264 Video compression formats H.264
        IR Performance Type * IP security camera Placement supported * Indoor Connectivity technology * Wireless Wide Dynamic Range (WDR) ✔ Virtual assistant Amazon Alexa & Google Assistant Day/night mode ✔ Design; 3.6 mm
        3.6 mm Night vision Night vision * ✔ Night vision distance 10 m LED type IR Video Digital Wide Dynamic Range (DWDR) ✔ Audio Built-in speaker(s) ✔ Built-in microphone ✔ Network Wi-Fi * ✔ Wi-Fi standards 802.11b, 802.11g, Wi-Fi 4 (802.11n)
        """,
    )

    assert "- Chuẩn nén: Video compression formats H.264; Video formats supported: H.264" in datasheet_spec_text
    assert "- Chống ngược sáng: Wide Dynamic Range (WDR)" in datasheet_spec_text
    assert "- Hồng ngoại (IR): 10 m" in datasheet_spec_text
    assert "- Chức năng thu âm: Built-in microphone: Yes" in datasheet_spec_text
    assert "Publication date" not in datasheet_spec_text
    assert "Prints or copies of Information" not in datasheet_spec_text
    assert "Amazon Alexa" not in datasheet_spec_text
    assert "Wi-Fi standards" not in datasheet_spec_text


def test_dedupe_datasheet_spec_labels_dedupes_storage_device_overlay_fields() -> None:
    deduped = dedupe_datasheet_spec_labels(
        """
        - Dung lượng ổ cứng: 10 TB; 10240
        - Kích thước: 3.5"
        - Tốc độ quay: 7200 RPM
        - Bộ nhớ Cache: 256 MB
        - Chuẩn giao tiếp: transfer rate: 6 Gbit/s; SATA
        - Tính năng khác: Yes
        - Storage Capacity: 10 TB
        - Interface: Serial ATA
        - Drive Form Factor: 3.5"
        - Spindle Speed: 7200 RPM
        """
    )

    assert "- Dung lượng ổ cứng: 10 TB" in deduped
    assert "- Kích thước: 3.5\"" in deduped
    assert "- Tốc độ quay: 7200 RPM" in deduped
    assert "- Bộ nhớ Cache: 256 MB" in deduped
    assert "- Chuẩn giao tiếp: transfer rate: 6 Gbit/s; Serial ATA" in deduped
    assert "10240" not in deduped
    assert "Storage Capacity:" not in deduped
    assert "Drive Form Factor:" not in deduped
    assert "Spindle Speed:" not in deduped
    assert "- Tính năng khác: Yes" not in deduped
