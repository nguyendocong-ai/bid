import json
import logging
import requests
from typing import Any, Mapping, Sequence
from .llm_requirement_parser import RequirementLLMClient

class GeminiApiError(Exception):
    """Base class for Gemini API errors."""
    pass

class GeminiRequirementLLMClient(RequirementLLMClient):
    provider_name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-1.5-flash",
        timeout_seconds: float = 60.0,
        logger: Any | None = None,
    ) -> None:
        self._api_key = str(api_key or "").strip()
        self._model = str(model or "gemini-1.5-flash").strip()
        self._timeout_seconds = float(timeout_seconds or 60.0)
        self._logger = logger
        self._base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        # URL format: /v1beta/models/{model}:generateContent
        url = f"{self._base_url}/{self._model}:generateContent?key={self._api_key}"
        
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": user_prompt}
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            }
        }

        if system_prompt:
            # Gemini 1.5+ supports system_instruction
            payload["system_instruction"] = {
                "parts": [{"text": system_prompt}]
            }

        if self._logger:
            self._logger.info(f"gemini_api_request_started | model={self._model}")

        # if schema_hint:
        #     # Gemini hỗ trợ response_schema để ép format chuẩn 100%
        #     payload["generationConfig"]["response_schema"] = self._convert_to_gemini_schema(schema_hint)

        import time
        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = requests.post(
                    url,
                    headers={"Content-Type": "application/json"},
                    json=payload,
                    timeout=self._timeout_seconds,
                )
                if response.status_code == 429:
                    if self._logger:
                        self._logger.warning(f"Gemini API rate limited (429), retrying in 5s... (attempt {attempt+1}/{max_retries})")
                    time.sleep(5)
                    continue
                    
                response.raise_for_status()
                break # Success
            except requests.HTTPError as exc:
                if response.status_code != 429 or attempt == max_retries - 1:
                    print(f"\n--- [DEBUG] GEMINI API ERROR RESPONSE ---")
                    print(response.text)
                    print(f"--- [DEBUG] END ---\n")
                    raise exc
                time.sleep(5)
            except Exception as exc:
                if self._logger:
                    self._logger.error(f"Gemini API request failed: {str(exc)}")
                raise GeminiApiError(f"Gemini API request failed: {str(exc)}") from exc
        
        try:
            data = response.json()
            return self._extract_json_from_response(data)
        except Exception as exc:
            raise GeminiApiError(f"Failed to parse Gemini response: {str(exc)}")

    def _convert_to_gemini_schema(self, schema: Mapping[str, Any]) -> dict[str, Any]:
        # Chuyển đổi từ JSON Schema đơn giản sang format Gemini mong muốn
        # Đây là bản rút gọn, Gemini yêu cầu OpenAI-like schema
        return dict(schema)

    def _extract_json_from_response(self, data: Mapping[str, Any]) -> Mapping[str, Any]:
        candidates = data.get("candidates", [])
        if not candidates:
            raise GeminiApiError("Gemini response did not contain candidates")
        
        text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
        if not text:
            raise GeminiApiError("Gemini response text is empty")

        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            if self._logger:
                self._logger.error(f"Gemini JSON parse failed. Raw text: {text}")
            raise GeminiApiError("Gemini returned invalid JSON") from exc

def build_gemini_requirement_llm_parser(settings: Any, logger: Any | None = None):
    from .llm_requirement_parser import LlmRequirementParser
    
    api_key = getattr(settings, "gemini_api_key", None)
    if not api_key:
        return None
        
    client = GeminiRequirementLLMClient(
        api_key=api_key,
        model=getattr(settings, "gemini_model", "gemini-1.5-flash"),
        logger=logger,
    )
    return LlmRequirementParser(llm_client=client, logger=logger)
