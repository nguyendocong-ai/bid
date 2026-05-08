from __future__ import annotations

import json
import subprocess
from typing import Any, Mapping

from src.services.llm_requirement_parser import LlmRequirementParser, RequirementLLMClient

class GeminiCliRequirementLLMClient(RequirementLLMClient):
    provider_name = "gemini_cli"

    def __init__(
        self,
        *,
        command: str = "gemini",
        model: str | None = None,
        logger: Any | None = None,
    ) -> None:
        self._command = str(command or "gemini").strip()
        self._model = str(model or "").strip() or None
        self._logger = logger

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        combined_prompt = f"{system_prompt}\n\n{user_prompt}"
        if schema_hint:
            schema_str = json.dumps(schema_hint, ensure_ascii=False, indent=2)
            combined_prompt += f"\n\nReturn results following this JSON schema:\n{schema_str}"
        
        combined_prompt += "\n\nIMPORTANT: Return ONLY the raw JSON object. No markdown, no explanations."

        cmd = [self._command, combined_prompt]
        if self._model:
            # Tùy thuộc vào gemini-cli, có thể là --model hoặc -m
            cmd.extend(["--model", self._model])

        if self._logger:
            self._logger.info("gemini_cli_request_started", extra={"model": self._model})

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                encoding="utf-8"
            )
            output = result.stdout.strip()
            return self._parse_json_content(output)
        except subprocess.CalledProcessError as exc:
            error_msg = exc.stderr.strip() or str(exc)
            if self._logger:
                self._logger.error(f"Gemini CLI failed: {error_msg}")
            raise RuntimeError(f"Gemini CLI failed: {error_msg}") from exc

    def _parse_json_content(self, content: str) -> Mapping[str, Any]:
        cleaned = str(content or "").strip()
        # Loại bỏ markdown code blocks nếu có
        if "```" in cleaned:
            import re
            match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
            if match:
                cleaned = match.group(1).strip()
            else:
                cleaned = cleaned.replace("```json", "").replace("```", "").strip()

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError as exc:
            if self._logger:
                self._logger.error(f"Gemini CLI returned invalid JSON. Content:\n{cleaned}")
            raise ValueError("Gemini CLI response was not valid JSON") from exc

def build_gemini_cli_requirement_llm_parser(
    *,
    settings: Any,
    logger: Any | None = None,
) -> LlmRequirementParser | None:
    enabled = bool(getattr(settings, "llm_gemini_cli_enabled", False))
    if not enabled:
        return None

    client = GeminiCliRequirementLLMClient(
        command=str(getattr(settings, "gemini_cli_command", "gemini")),
        model=str(getattr(settings, "gemini_cli_model", "") or "").strip() or None,
        logger=logger,
    )
    return LlmRequirementParser(
        llm_client=client,
        logger=logger,
        max_existing_blocks_per_call=1, # Gemini thường handle tốt 1 block chất lượng cao
    )
