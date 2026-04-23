from __future__ import annotations

from types import SimpleNamespace

from src.services.datasheet_metadata_ollama import (
    DatasheetMetadataClassification,
    OllamaDatasheetMetadataClassifier,
    build_ollama_datasheet_metadata_classifier,
)


class _StubLLMClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls: list[dict[str, object]] = []

    def generate_json(self, *, system_prompt: str, user_prompt: str, schema_hint=None):  # noqa: ANN001
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "schema_hint": schema_hint,
            }
        )
        return self.payload


def test_datasheet_metadata_ollama_classifier_returns_high_confidence_result() -> None:
    client = _StubLLMClient(
        {
            "product_type": "Computer accessory",
            "confidence": 0.91,
            "reason": "USB hub / dock class product",
        }
    )
    classifier = OllamaDatasheetMetadataClassifier(
        llm_client=client,
        min_confidence=0.8,
    )

    result = classifier.classify(
        current_product_type="Server",
        rule_product_type="Server",
        product_name="USB-C dock",
        supplier="ACME",
        raw_text="USB-C dock with HDMI and USB-A ports",
        allowed_product_types=("Server", "Computer accessory"),
    )

    assert isinstance(result, DatasheetMetadataClassification)
    assert result.product_type == "Computer accessory"
    assert result.confidence == 0.91
    assert len(client.calls) == 1
    assert '"allowed_product_types": ["Server", "Computer accessory"]' in str(client.calls[0]["user_prompt"])


def test_datasheet_metadata_ollama_classifier_ignores_low_confidence_result() -> None:
    client = _StubLLMClient(
        {
            "product_type": "Camera",
            "confidence": 0.55,
            "reason": "too uncertain",
        }
    )
    classifier = OllamaDatasheetMetadataClassifier(
        llm_client=client,
        min_confidence=0.8,
    )

    result = classifier.classify(
        current_product_type="Monitor",
        rule_product_type="Monitor",
        product_name="Video fusion unit",
        supplier="Axis",
        raw_text="Camera\nImage sensor\nLens",
        allowed_product_types=("Monitor", "Camera"),
    )

    assert result is None


def test_build_ollama_datasheet_metadata_classifier_uses_settings_defaults() -> None:
    settings = SimpleNamespace(
        datasheet_ollama_enabled=True,
        datasheet_ollama_min_confidence=0.85,
        ollama_model="qwen3:4b",
        ollama_base_url="http://127.0.0.1:11435",
        ollama_timeout_seconds=12,
        ollama_max_tokens=1024,
        ollama_num_ctx=2048,
    )

    classifier = build_ollama_datasheet_metadata_classifier(
        settings=settings,
        logger=None,
    )

    assert isinstance(classifier, OllamaDatasheetMetadataClassifier)
    assert getattr(classifier, "_min_confidence") == 0.85
    client = getattr(classifier, "_llm_client")
    assert getattr(client, "_model") == "qwen3:4b"
    assert getattr(client, "_base_url") == "http://127.0.0.1:11435"
    assert getattr(client, "_max_tokens") == 256
    assert getattr(client, "_num_ctx") == 2048
