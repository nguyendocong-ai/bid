from src.services import datasheet_evidence
from src.services.datasheet_evidence import (
    build_candidate_datasheet_spec_text,
    build_datasheet_relevance_corpus,
    build_preferred_datasheet_spec_text,
    dedupe_datasheet_spec_labels,
)
from src.services.requirement_schema import RequirementConstraint, RequirementSchema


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


def test_build_candidate_datasheet_spec_text_bounds_large_raw_evidence(monkeypatch) -> None:
    captured_lengths: list[int] = []

    def fake_extract_relevant(technical_spec_text: str, datasheet_content: str, *, max_chunks: int = 8) -> str:
        captured_lengths.append(len(datasheet_content))
        return ""

    monkeypatch.setattr(datasheet_evidence, "extract_relevant_datasheet_specs", fake_extract_relevant)
    raw_text = "\n".join(
        [f"Marketing catalogue page {index} generic product information" for index in range(2500)]
        + ["Maximum resolution: 2688 x 1520 pixels", "Built-in IR LED, max. IR distance: 50 m"]
    )

    build_candidate_datasheet_spec_text(
        technical_spec_text="""
        Camera
        - Resolution: 2688 x 1520
        - IR range: 50 m
        """,
        datasheet_raw_text=raw_text,
        structured_specs=[{"label": "Maximum resolution", "value": "2688 x 1520 pixels"}],
    )

    assert captured_lengths
    assert max(captured_lengths) < len(raw_text)
    assert max(captured_lengths) <= 12000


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
    assert "Power source type: DC, PoE" in datasheet_spec_text


def test_build_candidate_datasheet_spec_text_dedupes_semantic_camera_constraint_aliases() -> None:
    datasheet_spec_text = build_candidate_datasheet_spec_text(
        technical_spec_text="""
        Camera giám sát
        - Cảm biến:
        - Độ phân giải:
        - Tầm xa hồng ngoại:
        - Tốc độ khung hình:
        - Power:
        - PoE:
        - Tiêu chuẩn bảo vệ:
        """,
        datasheet_raw_text="""
        Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")
        Maximum resolution: 2880 x 1620 pixels
        Detect distance: 120 m
        Frame rate: 30 fps
        Power consumption (max): 10.7 W
        Power source type: DC, PoE
        International Protection (IP) code: IP67
        """,
        normalized_specs=[
            {"field_name": "sensor_format", "display_label": "Sensor", "display_value": '25.4 / 2.7 mm (1 / 2.7")'},
            {"field_name": "resolution", "display_label": "Resolution", "display_value": "2880 x 1620 pixels"},
            {"field_name": "ir_range_m", "display_label": "IR Range", "display_value": "120 m"},
            {"field_name": "frame_rate_fps", "display_label": "Frame Rate", "display_value": "30 fps"},
            {"field_name": "poe_support", "display_label": "PoE", "display_value": "DC, PoE"},
            {"field_name": "protection_rating", "display_label": "Protection", "display_value": "IP67"},
        ],
        requirement_schema=RequirementSchema(
            request_id="camera-1",
            confidence=1,
            must_have=(
                RequirementConstraint(field="sensor_format", op="contains", value='1/2.7"', description="Cảm biến"),
                RequirementConstraint(field="resolution", op="eq", value="2880 x 1620", description="Độ phân giải"),
                RequirementConstraint(field="ir_range_m", op="gte", value="120", description="Tầm xa hồng ngoại"),
                RequirementConstraint(field="frame_rate_fps", op="gte", value="30", description="Tốc độ khung hình"),
                RequirementConstraint(field="poe_support", op="eq", value="true", description="PoE"),
                RequirementConstraint(field="protection_rating", op="contains", value="IP67", description="Tiêu chuẩn bảo vệ"),
            ),
        ),
    )

    assert '- Cảm biến: Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")' in datasheet_spec_text
    assert "- Độ phân giải: Max. Resolution 2880 x 1620 pixels" in datasheet_spec_text
    assert "- Tốc độ khung hình: Frame Rate: 30 fps" in datasheet_spec_text
    assert "- Power: 10.7 W; DC, PoE" in datasheet_spec_text
    assert "- Tầm xa hồng ngoại: 120 m" in datasheet_spec_text
    assert "- Tiêu chuẩn bảo vệ: IP67" in datasheet_spec_text
    assert "- Sensor:" not in datasheet_spec_text
    assert "- Resolution:" not in datasheet_spec_text
    assert "- Frame Rate:" not in datasheet_spec_text
    assert "- PoE:" not in datasheet_spec_text
    assert "- Protection:" not in datasheet_spec_text


def test_build_candidate_datasheet_spec_text_dedupes_camera_focal_length_and_media_aliases() -> None:
    datasheet_spec_text = build_candidate_datasheet_spec_text(
        technical_spec_text="""
        Camera giám sát
        - Cảm biến hình ảnh:
        - Độ phân giải tối đa:
        - Loại ống kính:
        - Tiêu cự & FOV:
        - Chuẩn nén:
        - Chống ngược sáng:
        - Chức năng thu âm:
        """,
        datasheet_raw_text="""
        Optical sensor size: 25.4 / 2.8 mm (1 / 2.8")
        Maximum resolution: 1920 x 1080 pixels
        Fixed focal length: 2.8 mm
        Video compression formats: H.264H, H.265
        Wide Dynamic Range (WDR): Yes
        Built-in microphone: Yes
        """,
        normalized_specs=[
            {"field_name": "sensor_format", "display_label": "Sensor", "display_value": '25.4 / 2.8 mm (1 / 2.8")'},
            {"field_name": "resolution", "display_label": "Resolution", "display_value": "1920 x 1080 pixels"},
            {"field_name": "focal_length_mm", "display_label": "Focal Length", "display_value": "2.8 mm"},
            {"field_name": "video_compression", "display_label": "Video Compression", "display_value": "H.264H, H.265"},
            {"field_name": "wdr_support", "display_label": "WDR", "display_value": "Yes"},
            {"field_name": "audio_function", "display_label": "Audio", "display_value": "Built-in microphone: Yes"},
        ],
        requirement_schema=RequirementSchema(
            request_id="camera-2",
            confidence=1,
            must_have=(
                RequirementConstraint(field="sensor_format", op="contains", value='1/2.8"', description="Cảm biến hình ảnh"),
                RequirementConstraint(field="resolution", op="eq", value="1920 x 1080", description="Độ phân giải tối đa"),
                RequirementConstraint(field="focal_length_mm", op="gte", value="2.8", description="Tiêu cự & FOV"),
                RequirementConstraint(field="video_compression", op="contains", value="H.265", description="Chuẩn nén"),
                RequirementConstraint(field="wdr_support", op="eq", value="true", description="Chống ngược sáng"),
                RequirementConstraint(field="audio_function", op="contains", value="microphone", description="Chức năng thu âm"),
            ),
        ),
    )

    assert '- Cảm biến hình ảnh: Optical sensor size: 25.4 / 2.8 mm (1 / 2.8")' in datasheet_spec_text
    assert "- Độ phân giải tối đa: Max. Resolution 1920 x 1080 pixels" in datasheet_spec_text
    assert "- Loại ống kính: Fixed focal length: 2.8 mm" in datasheet_spec_text
    assert "- Chuẩn nén: Video compression formats H.264H, H.265" in datasheet_spec_text
    assert "- Chống ngược sáng: Wide Dynamic Range (WDR)" in datasheet_spec_text
    assert "- Chức năng thu âm: Built-in microphone: Yes" in datasheet_spec_text
    assert "- Sensor:" not in datasheet_spec_text
    assert "- Resolution:" not in datasheet_spec_text
    assert "- Focal Length:" not in datasheet_spec_text
    assert "- Video Compression:" not in datasheet_spec_text
    assert "- WDR:" not in datasheet_spec_text
    assert "- Audio:" not in datasheet_spec_text
    assert "- Tiêu cự & FOV:" not in datasheet_spec_text


def test_build_candidate_datasheet_spec_text_dedupes_when_existing_lines_embed_multiple_camera_semantics() -> None:
    datasheet_spec_text = build_candidate_datasheet_spec_text(
        technical_spec_text="""
        - Độ phân giải: 4MP @1/2.9" CMOS cảm biến hình ảnh
        - Tốc độ khung hình: 30 fps
        12VDC, PoE
        - Tiêu chuẩn bảo vệ: IP67
        """,
        datasheet_raw_text="""
        Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")
        Maximum resolution: 2880 x 1620 pixels
        Detect distance: 120 m
        Frame rate: 30 fps
        Power source type: DC, PoE
        International Protection (IP) code: IP67
        """,
        normalized_specs=[
            {"field_name": "sensor_format", "display_label": "Sensor", "display_value": '25.4 / 2.7 mm (1 / 2.7")'},
            {"field_name": "resolution", "display_label": "Resolution", "display_value": "2880 x 1620 pixels"},
            {"field_name": "ir_range_m", "display_label": "IR Range", "display_value": "120 m"},
            {"field_name": "frame_rate_fps", "display_label": "Frame Rate", "display_value": "30 fps"},
            {"field_name": "poe_support", "display_label": "PoE", "display_value": "DC, PoE"},
            {"field_name": "protection_rating", "display_label": "Protection", "display_value": "IP67"},
        ],
        requirement_schema=RequirementSchema(
            request_id="camera-3",
            confidence=1,
            must_have=(
                RequirementConstraint(field="sensor_format", op="contains", value='1/2.7"', description="Cảm biến"),
                RequirementConstraint(field="resolution", op="eq", value="2880 x 1620", description="Độ phân giải"),
                RequirementConstraint(field="ir_range_m", op="gte", value="120", description="Hồng ngoại (IR)"),
                RequirementConstraint(field="frame_rate_fps", op="gte", value="30", description="Tốc độ khung hình"),
                RequirementConstraint(field="poe_support", op="eq", value="true", description="PoE"),
                RequirementConstraint(field="protection_rating", op="contains", value="IP67", description="Tiêu chuẩn bảo vệ"),
            ),
        ),
    )

    assert "- Độ phân giải: Max. Resolution 2880 x 1620 pixels" in datasheet_spec_text
    assert "- Tốc độ khung hình: Frame Rate: 30 fps" in datasheet_spec_text
    assert "- PoE: DC, PoE" in datasheet_spec_text
    assert "- Tiêu chuẩn bảo vệ: IP67" in datasheet_spec_text
    assert '- Cảm biến: 25.4 / 2.7 mm (1 / 2.7")' in datasheet_spec_text
    assert "- Hồng ngoại (IR): 120 m" in datasheet_spec_text
    assert "12VDC, PoE Power source type: DC, PoE" not in datasheet_spec_text
    assert "- Sensor:" not in datasheet_spec_text
    assert "- Resolution:" not in datasheet_spec_text
    assert "- Frame Rate:" not in datasheet_spec_text
    assert "- Protection:" not in datasheet_spec_text


def test_build_candidate_datasheet_spec_text_dedupes_resolution_when_existing_image_line_already_mentions_it() -> None:
    datasheet_spec_text = build_candidate_datasheet_spec_text(
        technical_spec_text="""
        Hình ảnh: Độ phân giải 5MP
        - Tốc độ khung hình: 30 fps
        - Cảm biến: Tích hợp cảm biến Hình ảnh chất lượng cao
        - Tiêu chuẩn bảo vệ: IP67
        - Power: Điện áp 12VDC, PoE, công suất 12W
        """,
        datasheet_raw_text="""
        Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")
        Maximum resolution: 2880 x 1620 pixels
        Frame rate: 30 fps
        Power consumption (max): 10.7 W
        Power source type: DC, PoE
        International Protection (IP) code: IP67
        """,
        normalized_specs=[
            {"field_name": "sensor_format", "display_label": "Sensor", "display_value": '25.4 / 2.7 mm (1 / 2.7")'},
            {"field_name": "resolution", "display_label": "Resolution", "display_value": "2880 x 1620 pixels"},
            {"field_name": "frame_rate_fps", "display_label": "Frame Rate", "display_value": "30 fps"},
            {"field_name": "poe_support", "display_label": "PoE", "display_value": "DC, PoE"},
            {"field_name": "protection_rating", "display_label": "Protection", "display_value": "IP67"},
        ],
        requirement_schema=RequirementSchema(
            request_id="camera-4",
            confidence=1,
            must_have=(
                RequirementConstraint(field="sensor_format", op="contains", value='1/2.7"', description="Cảm biến"),
                RequirementConstraint(field="resolution", op="eq", value="2880 x 1620", description="Độ phân giải"),
                RequirementConstraint(field="frame_rate_fps", op="gte", value="30", description="Tốc độ khung hình"),
                RequirementConstraint(field="poe_support", op="eq", value="true", description="PoE"),
                RequirementConstraint(field="protection_rating", op="contains", value="IP67", description="Tiêu chuẩn bảo vệ"),
            ),
        ),
    )

    assert "Hình ảnh:" in datasheet_spec_text
    assert "- Cảm biến: Optical sensor size: 25.4 / 2.7 mm (1 / 2.7\")" in datasheet_spec_text
    assert "- Resolution:" not in datasheet_spec_text
    assert "- Sensor:" not in datasheet_spec_text
    assert "- PoE:" not in datasheet_spec_text
    assert "- Protection:" not in datasheet_spec_text


def test_build_candidate_datasheet_spec_text_prunes_low_signal_camera_noise_and_rebuilds_clean_lines() -> None:
    datasheet_spec_text = build_candidate_datasheet_spec_text(
        technical_spec_text="""
        Camera giám sát
        - Cảm biến:
        - Độ phân giải:
        - Chức năng thu âm:
        - PoE:
        """,
        datasheet_raw_text="""
        1/1.8" Progressive CMOS Sensor: 25.4 / 1.8 mm (1 / 1.8")
        1/1.8" Progressive CMOS Optical sensor size: 25.4 / 1.8 mm (1 / 1.8")
        Max. Resolution 2688 x 1520 pixels
        Built-in microphone: Yes
        Audio I/O: Audio system: 2-way
        12VDC, PoE Power source type: DC, PoE
        Min Illumination: 0.0005 lx
        Browser supported: Yes
        """,
        normalized_specs=[
            {"field_name": "sensor_format", "display_label": "Sensor", "display_value": '25.4 / 1.8 mm (1 / 1.8")'},
            {"field_name": "resolution", "display_label": "Resolution", "display_value": "2688 x 1520 pixels"},
            {"field_name": "audio_function", "display_label": "Audio", "display_value": "Built-in microphone: Yes; 2-way"},
            {"field_name": "poe_support", "display_label": "PoE", "display_value": "DC, PoE"},
        ],
        requirement_schema=RequirementSchema(
            request_id="camera-noise-cleanup",
            confidence=1,
            must_have=(
                RequirementConstraint(field="sensor_format", op="contains", value='1/1.8"', description="Cảm biến"),
                RequirementConstraint(field="resolution", op="eq", value="2688 x 1520", description="Độ phân giải"),
                RequirementConstraint(field="audio_function", op="eq", value="true", description="Chức năng thu âm"),
                RequirementConstraint(field="poe_support", op="eq", value="true", description="PoE"),
            ),
        ),
    )

    assert '- Cảm biến: 25.4 / 1.8 mm (1 / 1.8")' in datasheet_spec_text
    assert "- Độ phân giải: 2688 x 1520 pixels" in datasheet_spec_text
    assert "- Chức năng thu âm: Built-in microphone: Yes" in datasheet_spec_text
    assert "- PoE: DC, PoE" in datasheet_spec_text
    assert 'Progressive CMOS Sensor:' not in datasheet_spec_text
    assert 'Progressive CMOS Optical sensor size:' not in datasheet_spec_text
    assert "Audio I/O:" not in datasheet_spec_text
    assert "Audio system:" not in datasheet_spec_text
    assert "2-way" not in datasheet_spec_text
    assert "12VDC, PoE Power source type: DC, PoE" not in datasheet_spec_text
    assert "Min Illumination:" not in datasheet_spec_text
    assert "Browser supported:" not in datasheet_spec_text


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
