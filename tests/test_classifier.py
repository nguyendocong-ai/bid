from __future__ import annotations

from src.ai.classifier import (
    NO_TECHNICAL_SPECIFICATION_FOUND,
    NON_HARDWARE_PROCUREMENT,
    HardwareClassifier,
)


def test_classifier_detects_hardware() -> None:
    classifier = HardwareClassifier()
    text = """
    Camera IP do phan giai 4MP.
    Kich thuoc 120 mm x 80 mm.
    Dien ap 12V, cong suat 10W.
    """
    result = classifier.classify(text)
    assert result.is_hardware is True


def test_classifier_rejects_service_content() -> None:
    classifier = HardwareClassifier()
    text = """
    Goi thau dich vu dao tao va tu van trien khai phan mem.
    Bao tri he thong cloud theo hop dong subscription.
    """
    result = classifier.classify(text)
    assert result.is_hardware is False
    assert result.reason_code == NON_HARDWARE_PROCUREMENT


def test_classifier_rejects_text_without_metrics() -> None:
    classifier = HardwareClassifier()
    text = "Thiet bi camera theo tieu chuan chung, khong neu ro thong so."
    result = classifier.classify(text)
    assert result.is_hardware is False
    assert result.reason_code == NO_TECHNICAL_SPECIFICATION_FOUND
