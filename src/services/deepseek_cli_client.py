from __future__ import annotations

import json
import re
import shlex
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from src.services.llm_requirement_parser import LlmRequirementParser, RequirementLLMClient


class DeepSeekCliApiError(RuntimeError):
    """Raised when the DeepSeek CLI cannot return a valid JSON object."""


class DeepSeekCliRequirementLLMClient(RequirementLLMClient):
    provider_name = "deepseek_cli"

    def __init__(
        self,
        *,
        command: str = "deepseek",
        model: str | None = None,
        cwd: str | Path | None = None,
        timeout_seconds: float = 90.0,
        prompt_mode: str = "stdin",
        model_arg: str | None = "--model",
        extra_args: Sequence[str] | None = None,
        logger: Any | None = None,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        normalized_command = str(command or "deepseek").strip() or "deepseek"
        command_parts = shlex.split(normalized_command)
        if not command_parts:
            command_parts = ["deepseek"]

        self._command = normalized_command
        self._command_parts = tuple(command_parts)
        self._model = str(model or "").strip() or None
        self._cwd = Path(cwd).resolve() if cwd else None
        self._timeout_seconds = max(1.0, float(timeout_seconds or 90.0))
        normalized_prompt_mode = str(prompt_mode or "stdin").strip().lower()
        self._prompt_mode = normalized_prompt_mode if normalized_prompt_mode in {"stdin", "arg"} else "stdin"
        self._model_arg = str(model_arg or "").strip() or None
        self._extra_args = tuple(str(arg) for arg in (extra_args or ()) if str(arg).strip())
        self._logger = logger
        self._runner = runner or subprocess.run

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        prompt = self._build_prompt(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_hint=schema_hint,
        )
        args = self._build_command_args(prompt=prompt)
        stdin_value = prompt if self._prompt_mode == "stdin" else None
        kwargs: dict[str, Any] = {
            "input": stdin_value,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "timeout": self._timeout_seconds,
            "check": False,
        }
        if self._cwd is not None:
            kwargs["cwd"] = str(self._cwd)

        if self._logger is not None:
            self._logger.info(
                "deepseek_cli_request_started",
                extra={
                    "event": "deepseek_cli_request_started",
                    "model": self._model,
                    "prompt_mode": self._prompt_mode,
                },
            )

        try:
            result = self._runner(args, **kwargs)
        except FileNotFoundError as exc:
            raise DeepSeekCliApiError(f"DeepSeek CLI command not found: {self._command_parts[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise DeepSeekCliApiError(
                f"DeepSeek CLI timed out after {self._timeout_seconds:g}s"
            ) from exc

        returncode = int(getattr(result, "returncode", 0) or 0)
        if returncode != 0:
            stderr = str(getattr(result, "stderr", "") or "").strip()
            stdout = str(getattr(result, "stdout", "") or "").strip()
            detail = stderr or stdout or "no error output"
            raise DeepSeekCliApiError(f"DeepSeek CLI exited with status {returncode}: {detail}")

        output = str(getattr(result, "stdout", "") or "").strip()
        if not output:
            raise DeepSeekCliApiError("DeepSeek CLI returned empty stdout")
        return self._parse_json_content(output)

    def _build_command_args(self, *, prompt: str) -> list[str]:
        args = list(self._command_parts)
        if self._model and self._model_arg:
            args.extend([self._model_arg, self._model])
        args.extend(self._extra_args)
        if self._prompt_mode == "arg":
            args.append(prompt)
        return args

    @staticmethod
    def _build_prompt(
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None,
    ) -> str:
        parts = []
        cleaned_system = str(system_prompt or "").strip()
        cleaned_user = str(user_prompt or "").strip()
        if cleaned_system:
            parts.append(f"SYSTEM INSTRUCTIONS:\n{cleaned_system}")
        if cleaned_user:
            parts.append(f"USER INPUT:\n{cleaned_user}")
        if schema_hint is not None:
            parts.append(
                "JSON SCHEMA:\n"
                f"{json.dumps(dict(schema_hint), ensure_ascii=False, indent=2)}"
            )
        parts.append("Return exactly one valid JSON object. Do not include markdown fences or explanations.")
        return "\n\n".join(parts).strip()

    @staticmethod
    def _parse_json_content(content: str) -> Mapping[str, Any]:
        cleaned = str(content or "").strip()
        cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()

        fenced_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
        candidates = [cleaned]
        if fenced_match:
            candidates.insert(0, fenced_match.group(1).strip())

        decoder = json.JSONDecoder()
        for candidate in candidates:
            parsed = DeepSeekCliRequirementLLMClient._try_parse_mapping(candidate)
            if parsed is not None:
                return parsed
            for index, char in enumerate(candidate):
                if char not in "{[":
                    continue
                try:
                    parsed_value, _ = decoder.raw_decode(candidate[index:])
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed_value, Mapping):
                    return parsed_value

        raise DeepSeekCliApiError("DeepSeek CLI response was not a valid JSON object")

    @staticmethod
    def _try_parse_mapping(value: str) -> Mapping[str, Any] | None:
        try:
            parsed = json.loads(str(value or "").strip())
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, Mapping) else None


def build_deepseek_cli_requirement_llm_parser(
    *,
    settings: Any,
    logger: Any | None = None,
) -> LlmRequirementParser | None:
    enabled = bool(getattr(settings, "llm_deepseek_cli_enabled", False))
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
    return LlmRequirementParser(
        llm_client=client,
        logger=logger,
        max_existing_blocks_per_call=max(
            1,
            int(getattr(settings, "deepseek_cli_max_existing_blocks_per_call", 2) or 2),
        ),
        max_failed_existing_block_chunks=getattr(
            settings,
            "deepseek_cli_max_failed_existing_block_chunks",
            1,
        ),
    )
