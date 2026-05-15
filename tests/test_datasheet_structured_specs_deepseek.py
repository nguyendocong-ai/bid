from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Mapping

from src.services.datasheet_structured_specs import StructuredDatasheetSpecEntry
from src.services.datasheet_structured_specs_deepseek import (
    DeepSeekDatasheetStructuredSpecsExtractor,
    build_deepseek_cli_datasheet_structured_specs_extractor,
    extract_structured_datasheet_specs_with_deepseek_fallback,
)


class _StubLLMClient:
    provider_name = "deepseek_cli"

    def __init__(self, payload: Mapping[str, Any]) -> None:
        self.payload = payload
        self.calls: list[dict[str, Any]] = []

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "schema_hint": schema_hint,
            }
        )
        return self.payload


def test_deepseek_datasheet_extractor_merges_grounded_entries() -> None:
    client = _StubLLMClient(
        {
            "entries": [
                {"label": "Resolution", "value": "3840 x 2160"},
                {"label": "Brightness", "value": "500 nits"},
            ]
        }
    )
    extractor = DeepSeekDatasheetStructuredSpecsExtractor(
        llm_client=client,
        min_rule_entries=3,
        min_input_chars=10,
    )

    outcome = extractor.extract(
        datasheet_content="Display specs\nResolution: 3840 x 2160\nBrightness: 500 nits",
        rule_entries=(),
        max_items=8,
    )

    assert outcome.source == "deepseek_cli"
    assert outcome.deepseek_attempted is True
    assert outcome.deepseek_applied is True
    assert [entry.label for entry in outcome.entries] == ["Resolution", "Brightness"]
    assert '"response_contract"' in client.calls[0]["user_prompt"]


def test_deepseek_datasheet_fallback_returns_rule_entries_when_llm_fails() -> None:
    class _FailingExtractor(DeepSeekDatasheetStructuredSpecsExtractor):
        def extract(self, **kwargs):  # noqa: ANN003
            raise RuntimeError("boom")

    extractor = _FailingExtractor(
        llm_client=_StubLLMClient({}),
        min_rule_entries=3,
        min_input_chars=10,
    )

    outcome = extract_structured_datasheet_specs_with_deepseek_fallback(
        "Resolution: 1920 x 1080\nDisplay interface: HDMI input and VGA input",
        deepseek_extractor=extractor,
    )

    assert outcome.source == "rule"
    assert outcome.deepseek_attempted is True
    assert outcome.deepseek_error == "boom"
    assert outcome.entries == (
        StructuredDatasheetSpecEntry(
            label="Resolution",
            value="1920 x 1080",
            normalized_label="resolution",
        ),
        StructuredDatasheetSpecEntry(
            label="Display interface",
            value="HDMI input and VGA input",
            normalized_label="display_interface",
        ),
    )


def test_build_deepseek_cli_datasheet_structured_specs_extractor_uses_settings(tmp_path) -> None:
    settings = SimpleNamespace(
        datasheet_structured_specs_deepseek_cli_enabled=True,
        datasheet_structured_specs_deepseek_cli_min_rule_entries=4,
        deepseek_cli_command="deepseek chat",
        deepseek_cli_model="deepseek-chat",
        deepseek_cli_cwd=str(tmp_path),
        deepseek_cli_timeout_seconds=45,
        deepseek_cli_prompt_mode="stdin",
        deepseek_cli_model_arg="--model",
        deepseek_cli_extra_args=("--json",),
    )

    extractor = build_deepseek_cli_datasheet_structured_specs_extractor(
        settings=settings,
        logger=None,
    )

    assert isinstance(extractor, DeepSeekDatasheetStructuredSpecsExtractor)
    assert extractor.content_hash_profile == "rule+deepseek_cli"
    assert getattr(extractor, "_min_rule_entries") == 4
    client = getattr(extractor, "_llm_client")
    assert getattr(client, "_command") == "deepseek chat"
    assert getattr(client, "_model") == "deepseek-chat"
    assert getattr(client, "_extra_args") == ("--json",)
