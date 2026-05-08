from __future__ import annotations

import json
from typing import Any, Mapping

import requests

from src.services.llm_requirement_parser import LlmRequirementParser

DEFAULT_OLLAMA_REQUIREMENT_ALLOWED_FIELDS: tuple[str, ...] = (
    "sensor_format",
    "resolution",
    "frame_rate_fps",
    "focal_length_mm",
    "ir_range_m",
    "video_compression",
    "wdr_support",
    "audio_function",
    "protocols",
    "poe_support",
    "protection_rating",
    "screen_size_inch",
    "port_count",
    "dimensions",
)


class OllamaApiError(RuntimeError):
    """Raised when Ollama returns an error or malformed payload."""


class OllamaRequirementLLMClient:
    provider_name = "ollama"

    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        timeout_seconds: float = 90.0,
        max_tokens: int | None = 2048,
        num_ctx: int | None = None,
        logger: Any | None = None,
        session: requests.Session | None = None,
    ) -> None:
        normalized_model = str(model or "").strip()
        if not normalized_model:
            raise ValueError("Ollama model is required")

        self._model = normalized_model
        self._base_url = str(base_url or "http://127.0.0.1:11434").rstrip("/")
        self._timeout_seconds = max(5.0, float(timeout_seconds or 90.0))
        normalized_max_tokens = None if max_tokens is None else int(max_tokens)
        self._max_tokens = normalized_max_tokens if normalized_max_tokens is not None and normalized_max_tokens > 0 else None
        normalized_num_ctx = None if num_ctx is None else int(num_ctx)
        self._num_ctx = normalized_num_ctx if normalized_num_ctx is not None and normalized_num_ctx > 0 else None
        self._logger = logger
        self._session = session or requests.Session()
        self._json_schema_supported: bool | None = None

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        primary_payload = {
            "model": self._model,
            "prompt": str(user_prompt or "").strip(),
            "stream": False,
            "options": {
                "temperature": 0,
                "num_predict": -1,
                "num_ctx": self._num_ctx,
            },
        }
        if self._should_disable_thinking():
            primary_payload["think"] = False
        if str(system_prompt or "").strip():
            primary_payload["system"] = str(system_prompt).strip()

        return self._execute_request(primary_payload)

    def _build_payload(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None,
        use_json_schema: bool,
    ) -> dict[str, Any]:
        options: dict[str, Any] = {"temperature": 0}
        if self._max_tokens is not None:
            options["num_predict"] = self._max_tokens
        if self._num_ctx is not None:
            options["num_ctx"] = self._num_ctx

        payload: dict[str, Any] = {
            "model": self._model,
            "prompt": str(user_prompt or "").strip(),
            "stream": False,
            "options": options,
        }
        if self._should_disable_thinking():
            payload["think"] = False
        if str(system_prompt or "").strip():
            payload["system"] = str(system_prompt).strip()

        if use_json_schema and schema_hint is not None:
            payload["format"] = dict(schema_hint)
        else:
            payload["format"] = "json"

        return payload

    def _execute_request(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        url = f"{self._base_url}/api/generate"

        try:
            response = self._session.post(
                url,
                json=dict(payload),
                timeout=self._timeout_seconds,
            )
        except requests.Timeout as exc:
            raise OllamaApiError(
                f"Ollama request timed out after {self._timeout_seconds:g}s for model {self._model}"
            ) from exc
        except requests.RequestException as exc:
            raise OllamaApiError(f"Ollama request failed: {exc}") from exc

        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            body = ""
            try:
                body = response.text.strip()
            except Exception:
                body = ""
            message = f"Ollama returned HTTP {response.status_code}"
            if body:
                message = f"{message}: {body}"
            raise OllamaApiError(message) from exc

        try:
            payload_json = response.json()
        except ValueError as exc:
            raise OllamaApiError("Ollama returned invalid JSON") from exc
        if not isinstance(payload_json, Mapping):
            raise OllamaApiError("Ollama response JSON must be an object")

        content = payload_json.get("response")
        if not isinstance(content, str) or not content.strip():
            raise OllamaApiError("Ollama response did not contain text content")
        return self._parse_json_content(content)

    @staticmethod
    def _parse_json_content(content: str) -> Mapping[str, Any]:
        cleaned = str(content or "").strip()
        
        # Loại bỏ các thẻ suy nghĩ <think>...</think> nếu có
        import re
        cleaned = re.sub(r'<think>.*?</think>', '', cleaned, flags=re.DOTALL).strip()

        # Loại bỏ các comment kiểu C (// hoặc /* */) mà AI hay tự ý thêm vào
        cleaned = re.sub(r'//.*?\n', '\n', cleaned)
        cleaned = re.sub(r'/\*.*?\*/', '', cleaned, flags=re.DOTALL)

        # Tìm kiếm khối JSON bằng Regex (đề phòng AI nói leo)
        json_match = re.search(r'(\{.*\}|\[.*\])', cleaned, re.DOTALL)
        if json_match:
            cleaned = json_match.group(0)
        elif cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            # Fallback cuối cùng: thử tìm cặp ngoặc nhọn
            try:
                start = cleaned.find('{')
                end = cleaned.rfind('}')
                if start != -1 and end != -1:
                    parsed = json.loads(cleaned[start:end+1])
                else:
                    raise exc
            except Exception:
                # Hiện nhiều hơn để debug
                raise OllamaApiError(f"Ollama model response was not valid JSON. Content: {cleaned[:1000]}...") from exc
        
        # Nếu AI bao bọc kết quả trong một key (ví dụ "response_contract" hoặc "result")
        if isinstance(parsed, Mapping) and len(parsed) == 1:
            key = list(parsed.keys())[0]
            if isinstance(parsed[key], Mapping) and "blocks" in parsed[key]:
                parsed = parsed[key]

        if not isinstance(parsed, Mapping):
            raise OllamaApiError(f"Ollama model response JSON must be an object. Got: {type(parsed)}")
        return parsed

    def _log_retry_without_json_schema(self) -> None:
        if self._logger is None or not hasattr(self._logger, "warning"):
            return
        self._logger.warning(
            "ollama_retry_without_json_schema",
            extra={"event": "ollama_retry_without_json_schema"},
        )

    def _should_disable_thinking(self) -> bool:
        return self._model.lower().startswith("qwen3")


def build_ollama_requirement_llm_parser(
    *,
    settings: Any,
    logger: Any | None = None,
) -> LlmRequirementParser | None:
    model = str(getattr(settings, "ollama_model", "") or "").strip()
    enabled = bool(getattr(settings, "llm_ollama_enabled", bool(model)))
    if not enabled or not model:
        return None

    raw_allowed_fields = getattr(settings, "llm_ollama_allowed_fields", ()) or ()
    allowed_fields = tuple(
        dict.fromkeys(
            str(field or "").strip().lower()
            for field in raw_allowed_fields
            if str(field or "").strip()
        )
    ) or DEFAULT_OLLAMA_REQUIREMENT_ALLOWED_FIELDS

    client = OllamaRequirementLLMClient(
        model=model,
        base_url=str(getattr(settings, "ollama_base_url", "http://127.0.0.1:11434") or "http://127.0.0.1:11434"),
        timeout_seconds=float(getattr(settings, "ollama_timeout_seconds", 60.0) or 60.0),
        max_tokens=int(getattr(settings, "ollama_max_tokens", 4096) or 4096),
        num_ctx=getattr(settings, "ollama_num_ctx", 8192),
        logger=logger,
    )
    return LlmRequirementParser(
        llm_client=client,
        logger=logger,
        max_existing_blocks_per_call=1,
        existing_block_local_safe_mode=False, # Tắt safe mode để prompt gọn nhẹ hơn
    )
