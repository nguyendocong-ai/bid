from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import Any, Sequence

from src.services.datasheet_structured_specs import (
    StructuredDatasheetSpecEntry,
    extract_structured_datasheet_specs,
)
from src.services.datasheet_structured_specs_ollama import OllamaDatasheetStructuredSpecsExtractor
from src.services.deepseek_cli_client import DeepSeekCliRequirementLLMClient


@dataclass(frozen=True)
class DeepSeekStructuredDatasheetSpecExtractionOutcome:
    entries: tuple[StructuredDatasheetSpecEntry, ...]
    source: str
    deepseek_attempted: bool = False
    deepseek_applied: bool = False
    deepseek_error: str | None = None


class DeepSeekDatasheetStructuredSpecsExtractor(OllamaDatasheetStructuredSpecsExtractor):
    @property
    def content_hash_profile(self) -> str:
        return "rule+deepseek_cli"

    def extract(
        self,
        *,
        datasheet_content: str,
        rule_entries: Sequence[StructuredDatasheetSpecEntry] | None = None,
        max_items: int = 32,
    ) -> DeepSeekStructuredDatasheetSpecExtractionOutcome:
        outcome = super().extract(
            datasheet_content=datasheet_content,
            rule_entries=rule_entries,
            max_items=max_items,
        )
        return DeepSeekStructuredDatasheetSpecExtractionOutcome(
            entries=outcome.entries,
            source=str(outcome.source or "rule").replace("ollama", "deepseek_cli"),
            deepseek_attempted=bool(outcome.ollama_attempted),
            deepseek_applied=bool(outcome.ollama_applied),
            deepseek_error=outcome.ollama_error,
        )


def extract_structured_datasheet_specs_with_deepseek_fallback(
    datasheet_content: str | None,
    *,
    max_items: int = 32,
    deepseek_extractor: DeepSeekDatasheetStructuredSpecsExtractor | None = None,
) -> DeepSeekStructuredDatasheetSpecExtractionOutcome:
    rule_entries = tuple(extract_structured_datasheet_specs(datasheet_content, max_items=max_items))
    if deepseek_extractor is None:
        return DeepSeekStructuredDatasheetSpecExtractionOutcome(entries=rule_entries, source="rule")

    should_attempt = deepseek_extractor.should_attempt(
        datasheet_content=datasheet_content,
        rule_entries=rule_entries,
    )
    if not should_attempt:
        return DeepSeekStructuredDatasheetSpecExtractionOutcome(entries=rule_entries, source="rule")

    try:
        return deepseek_extractor.extract(
            datasheet_content=str(datasheet_content or ""),
            rule_entries=rule_entries,
            max_items=max_items,
        )
    except Exception as exc:
        return DeepSeekStructuredDatasheetSpecExtractionOutcome(
            entries=rule_entries,
            source="rule",
            deepseek_attempted=True,
            deepseek_error=str(exc),
        )


def build_deepseek_cli_datasheet_structured_specs_extractor(
    *,
    settings: Any,
    logger: Any | None = None,
) -> DeepSeekDatasheetStructuredSpecsExtractor | None:
    enabled = bool(getattr(settings, "datasheet_structured_specs_deepseek_cli_enabled", False))
    if not enabled:
        return None
    extra_args = getattr(settings, "deepseek_cli_extra_args", ())
    if isinstance(extra_args, str):
        extra_args = tuple(shlex.split(extra_args))

    client = DeepSeekCliRequirementLLMClient(
        command=str(getattr(settings, "deepseek_cli_command", "deepseek") or "deepseek"),
        model=str(getattr(settings, "deepseek_cli_model", "") or "").strip() or None,
        cwd=str(getattr(settings, "deepseek_cli_cwd", "") or "").strip() or None,
        timeout_seconds=float(getattr(settings, "deepseek_cli_timeout_seconds", 90.0) or 90.0),
        prompt_mode=str(getattr(settings, "deepseek_cli_prompt_mode", "stdin") or "stdin"),
        model_arg=str(getattr(settings, "deepseek_cli_model_arg", "--model") or "").strip() or None,
        extra_args=tuple(extra_args or ()),
        logger=logger,
    )
    return DeepSeekDatasheetStructuredSpecsExtractor(
        llm_client=client,
        logger=logger,
        min_rule_entries=int(getattr(settings, "datasheet_structured_specs_deepseek_cli_min_rule_entries", 3) or 3),
    )
