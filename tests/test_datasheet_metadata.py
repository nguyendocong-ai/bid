from __future__ import annotations

from src.services.datasheet_metadata import infer_datasheet_metadata_enrichment


def test_infer_datasheet_metadata_enrichment_expands_baby_monitor_signals() -> None:
    metadata = infer_datasheet_metadata_enrichment(
        product_type="Monitor",
        product_name="VTech RM5764HD Smart Wi-Fi Baby Monitor",
        datasheet_content=(
            "Infrared night vision\n"
            "Sound detection mode\n"
            "Two-way talk\n"
        ),
    )

    assert metadata.product_subtype == "baby_monitor"
    assert sorted(metadata.capabilities) == [
        "audio_monitoring",
        "two_way_audio",
        "video_monitoring",
    ]
    assert metadata.secondary_product_types == ("Camera",)


def test_infer_datasheet_metadata_enrichment_expands_video_intercom_signals() -> None:
    metadata = infer_datasheet_metadata_enrichment(
        product_type="Monitor",
        product_name="2-wire IP Indoor Station",
        datasheet_content=(
            "2-wire outdoor station\n"
            "7 inch touchscreen indoor station\n"
            "RFID card reader for door opening\n"
            "Wide-angle lens and image sensor\n"
            "Noise suppression microphone and speaker\n"
        ),
    )

    assert metadata.product_subtype == "video_intercom"
    assert "video_intercom" in metadata.capabilities
    assert "access_control" in metadata.capabilities
    assert "camera_capture" in metadata.capabilities
    assert "touch_display" in metadata.capabilities
    assert "two_way_audio" in metadata.capabilities
    assert metadata.secondary_product_types == ("Camera",)


def test_infer_datasheet_metadata_enrichment_infers_surveillance_camera() -> None:
    metadata = infer_datasheet_metadata_enrichment(
        product_type="Camera",
        product_name="AXIS Q3538-LVE Dome Network Camera",
        datasheet_content=(
            "Outdoor dome IP camera\n"
            "Color night vision with IR illumination\n"
            "WDR and audio input/output\n"
        ),
    )

    assert metadata.product_subtype == "surveillance_camera"
    assert "camera_capture" in metadata.capabilities
    assert "night_vision" in metadata.capabilities
