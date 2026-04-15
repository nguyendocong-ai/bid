from __future__ import annotations

import json
from typing import Any, Mapping

import requests

from src.services.llm_requirement_parser import LlmRequirementParser


class OpenRouterApiError(RuntimeError):
    """Raised when OpenRouter returns an error or malformed payload."""


class OpenRouterRequirementLLMClient:
    def __init__(
        self,
        *,
        api_key: str,
        model: str | None = None,
        base_url: str = "https://openrouter.ai/api/v1",
        timeout_seconds: float = 90.0,
        max_tokens: int | None = 2048,
        http_referer: str | None = None,
        app_name: str | None = None,
        enable_response_healing: bool = True,
        logger: Any | None = None,
        session: requests.Session | None = None,
    ) -> None:
        normalized_key = str(api_key or "").strip()
        if not normalized_key:
            raise ValueError("OpenRouter API key is required")

        self._api_key = normalized_key
        self._model = str(model or "").strip() or None
        self._base_url = str(base_url or "https://openrouter.ai/api/v1").rstrip("/")
        self._timeout_seconds = max(5.0, float(timeout_seconds or 90.0))
        normalized_max_tokens = None if max_tokens is None else int(max_tokens)
        self._max_tokens = normalized_max_tokens if normalized_max_tokens is not None and normalized_max_tokens > 0 else None
        self._http_referer = str(http_referer or "").strip() or None
        self._app_name = str(app_name or "").strip() or None
        self._enable_response_healing = bool(enable_response_healing)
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
        use_json_schema = schema_hint is not None and self._json_schema_supported is not False
        primary_payload = self._build_payload(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_hint=schema_hint,
            use_json_schema=use_json_schema,
        )
        try:
            payload = self._execute_request(primary_payload)
        except OpenRouterApiError:
            if schema_hint is None or not use_json_schema:
                raise
            self._json_schema_supported = False
            fallback_payload = self._build_payload(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema_hint=None,
                use_json_schema=False,
            )
            self._log_retry_without_json_schema()
            return self._execute_request(fallback_payload)
        if use_json_schema:
            self._json_schema_supported = True
        return payload

    def _build_payload(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None,
        use_json_schema: bool,
    ) -> dict[str, Any]:
        messages = []
        if str(system_prompt or "").strip():
            messages.append({"role": "system", "content": str(system_prompt).strip()})
        messages.append({"role": "user", "content": str(user_prompt or "").strip()})

        payload: dict[str, Any] = {
            "messages": messages,
            "stream": False,
            "temperature": 0,
        }
        if self._model is not None:
            payload["model"] = self._model
        if self._max_tokens is not None:
            payload["max_tokens"] = self._max_tokens

        if use_json_schema and schema_hint is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "technical_requirement_schema",
                    "strict": False,
                    "schema": dict(schema_hint),
                },
            }
            payload["structured_outputs"] = True
        else:
            payload["response_format"] = {"type": "json_object"}

        if self._enable_response_healing:
            payload["plugins"] = [{"id": "response-healing"}]

        return payload

    def _execute_request(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._http_referer is not None:
            headers["HTTP-Referer"] = self._http_referer
        if self._app_name is not None:
            # OpenRouter docs currently show both X-Title and X-OpenRouter-Title in different places.
            headers["X-Title"] = self._app_name
            headers["X-OpenRouter-Title"] = self._app_name

        try:
            response = self._session.post(
                url,
                headers=headers,
                json=dict(payload),
                timeout=self._timeout_seconds,
            )
        except requests.Timeout as exc:
            model_suffix = f" for model {self._model}" if self._model is not None else ""
            raise OpenRouterApiError(
                f"OpenRouter request timed out after {self._timeout_seconds:g}s{model_suffix}"
            ) from exc
        except requests.RequestException as exc:
            raise OpenRouterApiError(f"OpenRouter request failed: {exc}") from exc

        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            body = ""
            try:
                body = response.text.strip()
            except Exception:
                body = ""
            message = f"OpenRouter returned HTTP {response.status_code}"
            if body:
                message = f"{message}: {body}"
            raise OpenRouterApiError(message) from exc

        try:
            payload_json = response.json()
        except ValueError as exc:
            raise OpenRouterApiError("OpenRouter returned invalid JSON") from exc

        content = self._extract_content(payload_json)
        return self._parse_json_content(content)

    @staticmethod
    def _extract_content(payload: Mapping[str, Any]) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise OpenRouterApiError("OpenRouter response did not contain choices")
        first_choice = choices[0]
        if not isinstance(first_choice, Mapping):
            raise OpenRouterApiError("OpenRouter response choice is invalid")
        message = first_choice.get("message")
        if not isinstance(message, Mapping):
            raise OpenRouterApiError("OpenRouter response did not contain a message")
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, Mapping):
                    text = item.get("text")
                    if isinstance(text, str) and text.strip():
                        parts.append(text)
            if parts:
                return "\n".join(parts).strip()
        raise OpenRouterApiError("OpenRouter response did not contain text content")

    @staticmethod
    def _parse_json_content(content: str) -> Mapping[str, Any]:
        cleaned = str(content or "").strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise OpenRouterApiError("OpenRouter model response was not valid JSON") from exc
        if not isinstance(parsed, Mapping):
            raise OpenRouterApiError("OpenRouter model response JSON must be an object")
        return parsed

    def _log_retry_without_json_schema(self) -> None:
        if self._logger is None or not hasattr(self._logger, "warning"):
            return
        self._logger.warning(
            "openrouter_retry_without_json_schema",
            extra={"event": "openrouter_retry_without_json_schema"},
        )


def build_openrouter_requirement_llm_parser(
    *,
    settings: Any,
    logger: Any | None = None,
) -> LlmRequirementParser | None:
    api_key = str(getattr(settings, "openrouter_api_key", "") or "").strip()
    enabled = bool(getattr(settings, "llm_openrouter_enabled", bool(api_key)))
    if not enabled or not api_key:
        return None

    client = OpenRouterRequirementLLMClient(
        api_key=api_key,
        model=str(getattr(settings, "openrouter_model", "") or "").strip() or None,
        base_url=str(getattr(settings, "openrouter_base_url", "https://openrouter.ai/api/v1") or "https://openrouter.ai/api/v1"),
        timeout_seconds=float(getattr(settings, "openrouter_timeout_seconds", 90.0) or 90.0),
        max_tokens=int(getattr(settings, "openrouter_max_tokens", 2048) or 2048),
        http_referer=str(getattr(settings, "openrouter_site_url", "") or "").strip() or None,
        app_name=str(getattr(settings, "openrouter_app_name", "") or "").strip() or None,
        enable_response_healing=bool(getattr(settings, "openrouter_enable_response_healing", True)),
        logger=logger,
    )
    return LlmRequirementParser(
        llm_client=client,
        logger=logger,
        max_existing_blocks_per_call=max(
            1,
            int(getattr(settings, "openrouter_max_existing_blocks_per_call", 6) or 6),
        ),
        max_failed_existing_block_chunks=getattr(
            settings,
            "openrouter_max_failed_existing_block_chunks",
            1,
        ),
    )
