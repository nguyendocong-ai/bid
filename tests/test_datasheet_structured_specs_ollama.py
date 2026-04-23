from __future__ import annotations

from types import SimpleNamespace

from src.services.datasheet_structured_specs import StructuredDatasheetSpecEntry
from src.services.datasheet_structured_specs_ollama import (
    OllamaDatasheetStructuredSpecsExtractor,
    build_ollama_datasheet_structured_specs_extractor,
    extract_structured_datasheet_specs_with_fallback,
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


def test_extract_structured_datasheet_specs_with_fallback_merges_valid_ollama_entries() -> None:
    client = _StubLLMClient(
        {
            "entries": [
                {"label": "Resolution", "value": "3840 x 2160 pixels"},
                {"label": "HDMI ports quantity", "value": "2"},
            ]
        }
    )
    extractor = OllamaDatasheetStructuredSpecsExtractor(
        llm_client=client,
        min_rule_entries=3,
        min_input_chars=20,
    )

    outcome = extract_structured_datasheet_specs_with_fallback(
        "Brightness 500 nits and a 3840 x 2160 panel with 2 HDMI inputs",
        ollama_extractor=extractor,
    )

    assert outcome.source == "ollama"
    assert outcome.ollama_attempted is True
    assert outcome.ollama_applied is True
    assert [entry.normalized_label for entry in outcome.entries] == [
        "resolution",
        "hdmi_ports_quantity",
    ]
    assert '"existing_rule_entries": []' in str(client.calls[0]["user_prompt"])


def test_ollama_structured_specs_extractor_keeps_rule_entries_when_payload_is_not_additive() -> None:
    client = _StubLLMClient(
        {
            "entries": [
                {"label": "Brightness", "value": "500 nits"},
                {"label": "Product Name", "value": "Sony display"},
            ]
        }
    )
    extractor = OllamaDatasheetStructuredSpecsExtractor(
        llm_client=client,
        min_rule_entries=3,
        min_input_chars=20,
    )
    rule_entries = (
        StructuredDatasheetSpecEntry(
            label="Brightness",
            value="500 nits",
            normalized_label="brightness",
        ),
    )

    outcome = extractor.extract(
        datasheet_content="Sony display brochure with brightness 500 nits and marketing overview text",
        rule_entries=rule_entries,
    )

    assert outcome.source == "rule"
    assert outcome.ollama_attempted is True
    assert outcome.ollama_applied is False
    assert outcome.entries == rule_entries


def test_build_ollama_datasheet_structured_specs_extractor_uses_settings_defaults() -> None:
    settings = SimpleNamespace(
        datasheet_structured_specs_ollama_enabled=True,
        datasheet_structured_specs_ollama_min_rule_entries=4,
        ollama_model="qwen3:4b",
        ollama_base_url="http://127.0.0.1:11435",
        ollama_timeout_seconds=12,
        ollama_max_tokens=1024,
        ollama_num_ctx=2048,
    )

    extractor = build_ollama_datasheet_structured_specs_extractor(
        settings=settings,
        logger=None,
    )

    assert isinstance(extractor, OllamaDatasheetStructuredSpecsExtractor)
    assert getattr(extractor, "_min_rule_entries") == 4
    client = getattr(extractor, "_llm_client")
    assert getattr(client, "_model") == "qwen3:4b"
    assert getattr(client, "_base_url") == "http://127.0.0.1:11435"
    assert getattr(client, "_max_tokens") == 384
    assert getattr(client, "_num_ctx") == 2048
