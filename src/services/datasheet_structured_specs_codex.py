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
from src.services.codex_client import CodexLLMClient


@dataclass(frozen=True)
class StructuredDatasheetSpecExtractionOutcome:
    entries: tuple[StructuredDatasheetSpecEntry, ...]
    source: str
    codex_attempted: bool = False
    codex_applied: bool = False
    codex_error: str | None = None


class CodexDatasheetStructuredSpecsExtractor:
    SYSTEM_PROMPT = """
You are a technical data extractor. You extract concrete technical specification rows from hardware datasheet text.
Return one JSON object with a key "entries" containing an array of objects with "label" and "value" keys.
Rules:
1. Only extract explicit label/value rows grounded in the provided text.
2. Do not invent values.
3. Do not include product name, supplier, URLs, publication dates, brand names, or marketing slogans.
4. Prefer short labels that appear in the text.
5. Keep values concise and literal.
6. Vietnamese text is preferred for labels if present in the source.
""".strip()

    def __init__(
        self,
        *,
        llm_client: CodexLLMClient,
        logger: Any | None = None,
        min_rule_entries: int = 3,
        max_excerpt_chars: int = 8000, # Codex (GPT-4o/5.5) can handle more context
        min_input_chars: int = 80,
    ) -> None:
        self._llm_client = llm_client
        self._logger = logger
        self._min_rule_entries = max(1, int(min_rule_entries or 3))
        self._max_excerpt_chars = max(1200, int(max_excerpt_chars or 8000))
        self._min_input_chars = max(40, int(min_input_chars or 80))

    @property
    def content_hash_profile(self) -> str:
        return "rule+codex"

    def should_attempt(
        self,
        *,
        datasheet_content: str | None,
        rule_entries: Sequence[StructuredDatasheetSpecEntry] | None,
    ) -> bool:
        if len(tuple(rule_entries or ())) >= self._min_rule_entries:
            # Nếu quy tắc regex đã trích xuất đủ nhiều thì có thể không cần gọi AI (tùy cấu hình)
            # Tuy nhiên AI thường cho chất lượng tốt hơn nên ta có thể hạ thấp ngưỡng này
            pass
        return len(str(datasheet_content or "").strip()) >= self._min_input_chars

    def extract(
        self,
        *,
        datasheet_content: str,
        rule_entries: Sequence[StructuredDatasheetSpecEntry] | None = None,
        max_items: int = 64,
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

        try:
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

            if not llm_entries:
                return StructuredDatasheetSpecExtractionOutcome(
                    entries=baseline_entries,
                    source="rule",
                    codex_attempted=True,
                )

            return StructuredDatasheetSpecExtractionOutcome(
                entries=merged_entries,
                source="codex" if not baseline_entries else "rule+codex",
                codex_attempted=True,
                codex_applied=True,
            )
            
        except Exception as exc:
            if self._logger:
                self._logger.error(
                    "codex_extraction_failed",
                    extra={"event": "codex_extraction_failed", "error": str(exc)}
                )
            return StructuredDatasheetSpecExtractionOutcome(
                entries=baseline_entries,
                source="rule",
                codex_attempted=True,
                codex_error=str(exc),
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
            for entry in tuple(rule_entries)[:10]
        ]
        return (
            "{\n"
            f'  "max_items": {max(1, int(max_items or 32))},\n'
            f'  "existing_rule_entries_count": {len(rule_hints)},\n'
            f'  "datasheet_excerpt": {json.dumps(self._build_excerpt(datasheet_content), ensure_ascii=False)},\n'
            '  "task": "Extract all technical specifications from the excerpt as structured label/value pairs."\n'
            "}"
        )

    def _build_excerpt(self, datasheet_content: str | None) -> str:
        # Tương tự Ollama nhưng có thể lấy nhiều hơn nếu Codex hỗ trợ context lớn
        lines = [line.strip() for line in str(datasheet_content or "").splitlines() if line.strip()]
        if not lines:
            return ""
        
        selected: list[str] = []
        current_len = 0
        for line in lines:
            if current_len + len(line) > self._max_excerpt_chars:
                break
            selected.append(line)
            current_len += len(line) + 1
        
        return "\n".join(selected).strip()


def build_codex_datasheet_structured_specs_extractor(
    *,
    settings: Any,
    logger: Any | None = None,
) -> CodexDatasheetStructuredSpecsExtractor | None:
    enabled = bool(getattr(settings, "codex_cli_enabled", False))
    script_path = str(getattr(settings, "codex_prompt_script_path", "") or "").strip()
    
    if not enabled or not script_path:
        return None

    client = CodexLLMClient(
        prompt_script_path=script_path,
        model=getattr(settings, "codex_model_override", None),
        cwd=getattr(settings, "project_root", None),
        timeout_seconds=int(getattr(settings, "codex_timeout_seconds", 120) or 120),
        logger=logger,
    )
    
    return CodexDatasheetStructuredSpecsExtractor(
        llm_client=client,
        logger=logger,
        min_rule_entries=int(getattr(settings, "codex_min_rule_entries", 3) or 3),
    )


def extract_structured_datasheet_specs_with_codex_fallback(
    datasheet_content: str | None,
    *,
    max_items: int = 32,
    codex_extractor: CodexDatasheetStructuredSpecsExtractor | None = None,
) -> StructuredDatasheetSpecExtractionOutcome:
    rule_entries = tuple(extract_structured_datasheet_specs(datasheet_content, max_items=max_items))
    if codex_extractor is None:
        return StructuredDatasheetSpecExtractionOutcome(entries=rule_entries, source="rule")

    should_attempt = codex_extractor.should_attempt(
        datasheet_content=datasheet_content,
        rule_entries=rule_entries,
    )
    if not should_attempt:
        return StructuredDatasheetSpecExtractionOutcome(entries=rule_entries, source="rule")

    try:
        return codex_extractor.extract(
            datasheet_content=str(datasheet_content or ""),
            rule_entries=rule_entries,
            max_items=max_items,
        )
    except Exception as exc:
        return StructuredDatasheetSpecExtractionOutcome(
            entries=rule_entries,
            source="rule",
            codex_attempted=True,
            codex_error=str(exc),
        )
