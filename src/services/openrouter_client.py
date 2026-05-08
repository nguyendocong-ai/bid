import json
import logging
import requests
from typing import Any, Mapping, Sequence
from .llm_requirement_parser import RequirementLLMClient

class OpenRouterApiError(Exception):
    """Base class for OpenRouter API errors."""
    pass

class OpenRouterRequirementLLMClient(RequirementLLMClient):
    provider_name = "openrouter"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "google/gemini-flash-1.5-free",
        base_url: str = "https://openrouter.ai/api/v1",
        site_url: str = "http://127.0.0.1:8080",
        app_name: str = "TBMT Hardware Crawler",
        timeout_seconds: float = 60.0,
        max_tokens: int = 4096,
        logger: Any | None = None,
    ) -> None:
        self._api_key = str(api_key or "").strip()
        self._model = str(model or "google/gemini-flash-1.5-free").strip()
        self._base_url = str(base_url or "https://openrouter.ai/api/v1").strip().rstrip("/")
        self._site_url = str(site_url or "http://127.0.0.1:8080").strip()
        self._app_name = str(app_name or "TBMT Hardware Crawler").strip()
        self._timeout_seconds = float(timeout_seconds or 60.0)
        self._max_tokens = int(max_tokens or 2048)
        self._logger = logger

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        
        actual_user_prompt = user_prompt
        if schema_hint:
            actual_user_prompt += f"\n\nIMPORTANT: Return results ONLY in valid JSON format following this schema:\n{json.dumps(schema_hint, ensure_ascii=False)}"
        
        messages.append({"role": "user", "content": actual_user_prompt})

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": self._max_tokens,
        }

        try:
            response = requests.post(
                f"{self._base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "HTTP-Referer": self._site_url,
                    "X-Title": self._app_name,
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self._timeout_seconds,
            )
            try:
                response.raise_for_status()
            except requests.HTTPError as exc:
                print(f"\n--- [DEBUG] OPENROUTER ERROR RESPONSE ---")
                print(response.text)
                print(f"--- [DEBUG] END ---\n")
                raise exc
            
            data = response.json()
            content = self._extract_content(data)
            return self._parse_json_content(content)
        except Exception as exc:
            if schema_hint is not None:
                if self._logger:
                    self._logger.warning(
                        "openrouter_retry_without_json_schema",
                        extra={"event": "openrouter_retry_without_json_schema", "error": str(exc)},
                    )
                return self.generate_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    schema_hint=None,
                )
            if self._logger:
                self._logger.error(f"OpenRouter request failed: {str(exc)}")
            raise OpenRouterApiError(f"OpenRouter request failed: {str(exc)}") from exc

    def _extract_content(self, payload: Mapping[str, Any]) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise OpenRouterApiError("OpenRouter response did not contain choices")
        
        message = choices[0].get("message", {})
        content = message.get("content")
        
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and "text" in item:
                    parts.append(item["text"])
            return "\n".join(parts)
        
        raise OpenRouterApiError("OpenRouter response content is missing or invalid")

    def _parse_json_content(self, content: str) -> Mapping[str, Any]:
        cleaned = str(content or "").strip()
        
        if "```" in cleaned:
            import re
            match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
            if match:
                cleaned = match.group(1).strip()
            else:
                cleaned = cleaned.replace("```json", "").replace("```", "").strip()

        try:
            parsed = json.loads(cleaned)
            if not isinstance(parsed, Mapping):
                raise ValueError("Response JSON must be an object")
            return parsed
        except (json.JSONDecodeError, ValueError) as exc:
            if self._logger:
                self._logger.error(f"OpenRouter JSON parse failed: {str(exc)}")
            raise OpenRouterApiError("OpenRouter model response was not valid JSON") from exc

def build_openrouter_requirement_llm_parser(settings: Any, logger: Any | None = None):
    from .llm_requirement_parser import LlmRequirementParser
    
    api_key = getattr(settings, "openrouter_api_key", None)
    if not api_key:
        return None
        
    client = OpenRouterRequirementLLMClient(
        api_key=api_key,
        model=getattr(settings, "openrouter_model", "google/gemini-flash-1.5-free"),
        base_url=getattr(settings, "openrouter_base_url", "https://openrouter.ai/api/v1"),
        site_url=getattr(settings, "openrouter_site_url", "http://127.0.0.1:8080"),
        app_name=getattr(settings, "openrouter_app_name", "TBMT Hardware Crawler"),
        timeout_seconds=float(getattr(settings, "openrouter_timeout_seconds", 60.0)),
        max_tokens=int(getattr(settings, "openrouter_max_tokens", 2048)),
        logger=logger,
    )
    return LlmRequirementParser(llm_client=client, logger=logger)
