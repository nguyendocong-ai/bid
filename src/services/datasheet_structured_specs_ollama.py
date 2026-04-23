from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

from src.services.datasheet_structured_specs import (
    StructuredDatasheetSpecEntry,
    coerce_structured_datasheet_spec_entries,
    extract_structured_datasheet_specs,
    merge_structured_datasheet_spec_entries,
)
from src.services.ollama_client import OllamaRequirementLLMClient


class DatasheetStructuredSpecsLLMClient(Protocol):
    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """Return a JSON-like mapping produced by the LLM."""


@dataclass(frozen=True)
class StructuredDatasheetSpecExtractionOutcome:
    entries: tuple[StructuredDatasheetSpecEntry, ...]
    source: str
    ollama_attempted: bool = False
    ollama_applied: bool = False
    ollama_error: str | None = None


class OllamaDatasheetStructuredSpecsExtractor:
    SYSTEM_PROMPT = """
You extract concrete technical specification rows from datasheet text.
Return one JSON object only.
Never add markdown fences.
Only extract explicit label/value rows grounded in the provided text.
Do not invent values.
Do not include product name, supplier, URLs, publication dates, brand names, category names, marketing slogans, summaries, source metadata, or generic prose unless they are actual technical specs.
Prefer short labels that appear in the text.
Keep values concise and literal.
""".strip()

    def __init__(
        self,
        *,
        llm_client: DatasheetStructuredSpecsLLMClient,
        logger: Any | None = None,
        min_rule_entries: int = 3,
        max_excerpt_chars: int = 4200,
        min_input_chars: int = 80,
        max_rule_entry_hints: int = 8,
    ) -> None:
        self._llm_client = llm_client
        self._logger = logger
        self._min_rule_entries = max(1, int(min_rule_entries or 3))
        self._max_excerpt_chars = max(1200, int(max_excerpt_chars or 4200))
        self._min_input_chars = max(40, int(min_input_chars or 80))
        self._max_rule_entry_hints = max(0, int(max_rule_entry_hints or 8))

    @property
    def content_hash_profile(self) -> str:
        return "rule+ollama"

    def should_attempt(
        self,
        *,
        datasheet_content: str | None,
        rule_entries: Sequence[StructuredDatasheetSpecEntry] | None,
    ) -> bool:
        if len(tuple(rule_entries or ())) >= self._min_rule_entries:
            return False
        return len(str(datasheet_content or "").strip()) >= self._min_input_chars

    def extract(
        self,
        *,
        datasheet_content: str,
        rule_entries: Sequence[StructuredDatasheetSpecEntry] | None = None,
        max_items: int = 32,
    ) -> StructuredDatasheetSpecExtractionOutcome:
        baseline_entries = tuple(
            entry
            for entry in (
                tuple(rule_entries)
                if rule_entries is not None
                else tuple(extract_structured_datasheet_specs(datasheet_content, max_items=max_items))
            )
            if isinstance(entry, StructuredDatasheetSpecEntry)
        )
        if not self.should_attempt(datasheet_content=datasheet_content, rule_entries=baseline_entries):
            return StructuredDatasheetSpecExtractionOutcome(
                entries=baseline_entries,
                source="rule",
            )

        payload = self._llm_client.generate_json(
            system_prompt=self.SYSTEM_PROMPT,
            user_prompt=self._build_user_prompt(
                datasheet_content=datasheet_content,
                max_items=max_items,
                rule_entries=baseline_entries,
            ),
            schema_hint={
                "type": "object",
                "required": ["entries"],
                "properties": {
                    "entries": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["label", "value"],
                            "properties": {
                                "label": {"type": "string"},
                                "value": {"type": "string"},
                            },
                        },
                    }
                },
            },
        )
        llm_entries = tuple(
            coerce_structured_datasheet_spec_entries(
                payload.get("entries") if isinstance(payload, Mapping) else (),
                max_items=max_items,
            )
        )
        merged_entries = tuple(
            merge_structured_datasheet_spec_entries(
                baseline_entries,
                llm_entries,
                max_items=max_items,
            )
        )
        if len(merged_entries) <= len(baseline_entries):
            return StructuredDatasheetSpecExtractionOutcome(
                entries=baseline_entries,
                source="rule",
                ollama_attempted=True,
            )
        return StructuredDatasheetSpecExtractionOutcome(
            entries=merged_entries,
            source="ollama" if not baseline_entries else "rule+ollama",
            ollama_attempted=True,
            ollama_applied=True,
        )

    def _build_user_prompt(
        self,
        *,
        datasheet_content: str,
        max_items: int,
        rule_entries: Sequence[StructuredDatasheetSpecEntry],
    ) -> str:
        rule_hints = [
            {"label": entry.label, "value": entry.value}
            for entry in tuple(rule_entries)[: self._max_rule_entry_hints]
        ]
        return (
            "{\n"
            f'  "max_items": {max(1, int(max_items or 32))},\n'
            f'  "existing_rule_entries": {json.dumps(rule_hints, ensure_ascii=True, separators=(",", ":"))},\n'
            f'  "datasheet_excerpt": {self._to_json_string(self._build_excerpt(datasheet_content))},\n'
            '  "response_contract": {"entries": [{"label": "string", "value": "string"}]}\n'
            "}"
        )

    def _build_excerpt(self, datasheet_content: str | None) -> str:
        lines = [line.strip() for line in str(datasheet_content or "").splitlines() if line.strip()]
        if not lines:
            return ""
        selected: list[str] = []
        seen: set[str] = set()

        def _append(line: str) -> None:
            cleaned = " ".join(str(line or "").split())
            if not cleaned or cleaned in seen:
                return
            seen.add(cleaned)
            selected.append(cleaned)

        for line in lines[:12]:
            _append(line)
        for line in lines[12:]:
            lowered = line.lower()
            if ":" in line or "|" in line:
                _append(line)
            elif any(token in lowered for token in ("resolution", "brightness", "display", "ports", "sensor", "memory", "power", "lens", "hdmi")):
                _append(line)
            if len("\n".join(selected)) >= self._max_excerpt_chars or len(selected) >= 48:
                break

        excerpt = "\n".join(selected).strip()
        if len(excerpt) > self._max_excerpt_chars:
            excerpt = excerpt[: self._max_excerpt_chars].rstrip()
        return excerpt

    @staticmethod
    def _to_json_string(value: str | None) -> str:
        escaped = str(value or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'


def extract_structured_datasheet_specs_with_fallback(
    datasheet_content: str | None,
    *,
    max_items: int = 32,
    ollama_extractor: OllamaDatasheetStructuredSpecsExtractor | None = None,
) -> StructuredDatasheetSpecExtractionOutcome:
    rule_entries = tuple(extract_structured_datasheet_specs(datasheet_content, max_items=max_items))
    if ollama_extractor is None:
        return StructuredDatasheetSpecExtractionOutcome(entries=rule_entries, source="rule")

    should_attempt = ollama_extractor.should_attempt(
        datasheet_content=datasheet_content,
        rule_entries=rule_entries,
    )
    if not should_attempt:
        return StructuredDatasheetSpecExtractionOutcome(entries=rule_entries, source="rule")

    try:
        return ollama_extractor.extract(
            datasheet_content=str(datasheet_content or ""),
            rule_entries=rule_entries,
            max_items=max_items,
        )
    except Exception as exc:
        return StructuredDatasheetSpecExtractionOutcome(
            entries=rule_entries,
            source="rule",
            ollama_attempted=True,
            ollama_error=str(exc),
        )


def build_ollama_datasheet_structured_specs_extractor(
    *,
    settings: Any,
    logger: Any | None = None,
) -> OllamaDatasheetStructuredSpecsExtractor | None:
    model = str(getattr(settings, "ollama_model", "") or "").strip()
    enabled = bool(getattr(settings, "datasheet_structured_specs_ollama_enabled", False))
    if not enabled or not model:
        return None

    raw_max_tokens = getattr(settings, "ollama_max_tokens", 384)
    try:
        max_tokens = int(raw_max_tokens or 384)
    except (TypeError, ValueError):
        max_tokens = 384
    max_tokens = min(max(96, max_tokens), 384)

    client = OllamaRequirementLLMClient(
        model=model,
        base_url=str(getattr(settings, "ollama_base_url", "http://127.0.0.1:11434") or "http://127.0.0.1:11434"),
        timeout_seconds=float(getattr(settings, "ollama_timeout_seconds", 45.0) or 45.0),
        max_tokens=max_tokens,
        num_ctx=getattr(settings, "ollama_num_ctx", 4096),
        logger=logger,
    )
    return OllamaDatasheetStructuredSpecsExtractor(
        llm_client=client,
        logger=logger,
        min_rule_entries=int(getattr(settings, "datasheet_structured_specs_ollama_min_rule_entries", 3) or 3),
    )
