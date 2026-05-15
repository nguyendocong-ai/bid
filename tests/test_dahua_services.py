from __future__ import annotations

import pytest
from src.services.dahua_datasheet_detection import DahuaDatasheetDetector
from src.services.dahua_datasheet_auto_draft import DahuaDatasheetAutoDraftService
from src.config import Settings


def test_dahua_detector():
    detector = DahuaDatasheetDetector()

    # Match by metadata supplier
    res = detector.detect(metadata_supplier="Dahua Technology")
    assert res.is_dahua_datasheet is True
    assert res.confidence == 1.0

    # Match by URL
    res = detector.detect(datasheet_url="https://www.dahuasecurity.com/download/spec.pdf")
    assert res.is_dahua_datasheet is True
    assert res.confidence >= 0.95

    # Match by product name prefix
    res = detector.detect(product_name="DH-IPC-HFW1230S-S5")
    assert res.is_dahua_datasheet is True
    assert res.confidence >= 0.9

    # No match
    res = detector.detect(metadata_supplier="Hikvision", product_name="DS-2CD1023G2-LIU")
    assert res.is_dahua_datasheet is False
    assert res.confidence == 0.0


def test_dahua_auto_draft():
    # Mock settings
    class MockSettings:
        datasheet_auto_draft_min_confidence = 0.9

    service = DahuaDatasheetAutoDraftService(settings=MockSettings())

    generated_specs = {
        "resolution": {
            "display_label": "Resolution",
            "value": "2688 × 1520"
        },
        "product_name": {
            "display_label": "Product Name",
            "value": "DH-SD49425XB-HNR-G"
        },
        "frame_rate_fps": {
            "display_label": "Frame Rate",
            "value": "30fps"
        },
        "wdr_support": {
            "display_label": "WDR",
            "value": "supported"
        }
    }

    result = service.generate_draft(generated_specs=generated_specs)

    assert len(result.proposed_changes) == 4
    
    changes_map = {c.field_name: c.new_value for c in result.proposed_changes}
    assert changes_map["product_name"] == "DH-SD49425XB-HNR-AA"
    assert changes_map["resolution"] == "2688 x 1520"
    assert changes_map["frame_rate_fps"] == "30 fps"
    assert changes_map["wdr_support"] == "Support"
    assert {c["field_name"] for c in result.patch_candidates} == {
        "product_name",
        "resolution",
        "frame_rate_fps",
    }
