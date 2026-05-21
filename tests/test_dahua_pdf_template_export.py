from __future__ import annotations

from src.services.dahua_pdf_template_export import (
    render_dahua_template_pdf,
    resolve_dahua_template_variant_name,
)


def test_resolve_dahua_template_variant_name_detects_wizsense_camera() -> None:
    variant = resolve_dahua_template_variant_name(
        datasheet_url="https://www.dahuasecurity.com/asset/upload/SD5A432XA-HNR_datasheet.pdf",
        metadata={"supplier": "Dahua", "product_type": "Camera", "product_name": "DH-SD5A432XA-HNR"},
        raw_text="DH-SD5A432XA-HNR\n4MP 32x Starlight IR WizSense Network PTZ Camera",
    )

    assert variant == "camera_wizsense"


def test_resolve_dahua_template_variant_name_keeps_camera_when_text_mentions_recorders() -> None:
    variant = resolve_dahua_template_variant_name(
        datasheet_url="https://www.dahuasecurity.com/asset/upload/DH-SD49425XB-HNR-G_Datasheet.pdf",
        metadata={"supplier": "Dahua", "product_type": "Camera", "product_name": "DH-SD49425XB-HNR-G"},
        raw_text=(
            "Lite AI Series | DH-SD49425XB-HNR-G\n"
            "4MP 25x Starlight IR PTZ AI Network Camera\n"
            "This camera is compatible with Dahua network video recorders."
        ),
    )

    assert variant == "camera"


def test_resolve_dahua_template_variant_name_detects_monitor() -> None:
    variant = resolve_dahua_template_variant_name(
        datasheet_url="https://material.dahuasecurity.com/uploads/DHI-LS550UCM-EF_Datasheet.pdf",
        metadata={"supplier": "Dahua", "product_type": "Monitor"},
        raw_text="Essential Series | DHI-LS550UCM-EF\n55'' FHD Video Wall Display Unit",
    )

    assert variant == "monitor"


def test_resolve_dahua_template_variant_name_detects_video_recorder() -> None:
    variant = resolve_dahua_template_variant_name(
        datasheet_url="https://www.dahuasecurity.com/asset/upload/DH-XVR1B04-08_datasheet.pdf",
        metadata={"supplier": "Dahua", "product_type": "Video recorder"},
        raw_text="DH-XVR1B04/08\nDigital Video Recorder",
    )

    assert variant == "video_recorder"


def test_render_dahua_template_pdf_ignores_non_dahua_url() -> None:
    result = render_dahua_template_pdf(
        datasheet_url="https://example.com/test.pdf",
        source_pdf_bytes=b"%PDF-1.7\n",
        metadata={},
        raw_text="",
        overrides=[],
    )

    assert result is None
