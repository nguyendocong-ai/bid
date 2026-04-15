from __future__ import annotations

from types import SimpleNamespace

import requests

from src.services.llm_requirement_parser import LlmRequirementParser
from src.services.openrouter_client import (
    OpenRouterApiError,
    OpenRouterRequirementLLMClient,
    build_openrouter_requirement_llm_parser,
)


class _FakeResponse:
    def __init__(self, *, status_code: int, json_payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._json_payload = json_payload
        self.text = text

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            from requests import HTTPError

            raise HTTPError(f"{self.status_code} error")

    def json(self):
        return self._json_payload


class _FakeSession:
    def __init__(self, responses) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def post(self, url, *, headers=None, json=None, timeout=None):
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers or {}),
                "json": dict(json or {}),
                "timeout": timeout,
            }
        )
        if not self._responses:
            raise AssertionError("No fake responses left")
        return self._responses.pop(0)


def test_openrouter_client_posts_chat_completion_request_and_parses_json() -> None:
    session = _FakeSession(
        [
            _FakeResponse(
                status_code=200,
                json_payload={
                    "choices": [
                        {
                            "message": {
                                "content": '{"technical_spec_text":"spec","product_type":"Monitor","blocks":[{"index":1,"label":"Monitor","technical_spec_text":"spec"}]}'
                            }
                        }
                    ]
                },
            )
        ]
    )
    client = OpenRouterRequirementLLMClient(
        api_key="or-key",
        model="openai/gpt-4o-mini",
        http_referer="https://example.com",
        app_name="TBMT",
        session=session,
    )

    payload = client.generate_json(
        system_prompt="sys",
        user_prompt="user",
        schema_hint={"type": "object"},
    )

    assert payload["product_type"] == "Monitor"
    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer or-key"
    assert call["headers"]["HTTP-Referer"] == "https://example.com"
    assert call["headers"]["X-Title"] == "TBMT"
    assert call["headers"]["X-OpenRouter-Title"] == "TBMT"
    assert call["json"]["model"] == "openai/gpt-4o-mini"
    assert call["json"]["max_tokens"] == 2048
    assert call["json"]["response_format"]["type"] == "json_schema"
    assert call["json"]["plugins"] == [{"id": "response-healing"}]


def test_openrouter_client_retries_without_json_schema_after_http_error() -> None:
    session = _FakeSession(
        [
            _FakeResponse(status_code=400, text="unsupported response_format"),
            _FakeResponse(
                status_code=200,
                json_payload={
                    "choices": [
                        {
                            "message": {
                                "content": '{"technical_spec_text":"spec","blocks":[{"index":1,"label":"Item 1","technical_spec_text":"spec"}]}'
                            }
                        }
                    ]
                },
            ),
        ]
    )
    client = OpenRouterRequirementLLMClient(
        api_key="or-key",
        session=session,
    )

    payload = client.generate_json(
        system_prompt="sys",
        user_prompt="user",
        schema_hint={"type": "object"},
    )

    assert payload["technical_spec_text"] == "spec"
    assert len(session.calls) == 2
    assert session.calls[0]["json"]["response_format"]["type"] == "json_schema"
    assert session.calls[1]["json"]["response_format"]["type"] == "json_object"
    assert "structured_outputs" not in session.calls[1]["json"]


def test_openrouter_client_skips_json_schema_after_first_schema_failure() -> None:
    session = _FakeSession(
        [
            _FakeResponse(status_code=400, text="unsupported response_format"),
            _FakeResponse(
                status_code=200,
                json_payload={
                    "choices": [
                        {
                            "message": {
                                "content": '{"technical_spec_text":"spec-1","blocks":[{"index":1,"label":"Item 1","technical_spec_text":"spec-1"}]}'
                            }
                        }
                    ]
                },
            ),
            _FakeResponse(
                status_code=200,
                json_payload={
                    "choices": [
                        {
                            "message": {
                                "content": '{"technical_spec_text":"spec-2","blocks":[{"index":2,"label":"Item 2","technical_spec_text":"spec-2"}]}'
                            }
                        }
                    ]
                },
            ),
        ]
    )
    client = OpenRouterRequirementLLMClient(api_key="or-key", session=session)

    first_payload = client.generate_json(
        system_prompt="sys",
        user_prompt="user-1",
        schema_hint={"type": "object"},
    )
    second_payload = client.generate_json(
        system_prompt="sys",
        user_prompt="user-2",
        schema_hint={"type": "object"},
    )

    assert first_payload["technical_spec_text"] == "spec-1"
    assert second_payload["technical_spec_text"] == "spec-2"
    assert len(session.calls) == 3
    assert session.calls[0]["json"]["response_format"]["type"] == "json_schema"
    assert session.calls[1]["json"]["response_format"]["type"] == "json_object"
    assert session.calls[2]["json"]["response_format"]["type"] == "json_object"


def test_openrouter_client_raises_clear_timeout_error() -> None:
    class _TimeoutSession:
        def post(self, url, *, headers=None, json=None, timeout=None):
            raise requests.ReadTimeout("timed out")

    client = OpenRouterRequirementLLMClient(
        api_key="or-key",
        model="openai/gpt-oss-120b:free",
        timeout_seconds=12,
        session=_TimeoutSession(),
    )

    try:
        client.generate_json(system_prompt="sys", user_prompt="user")
        assert False, "Expected timeout to raise OpenRouterApiError"
    except OpenRouterApiError as exc:
        assert str(exc) == "OpenRouter request timed out after 12s for model openai/gpt-oss-120b:free"


def test_openrouter_client_allows_max_tokens_override() -> None:
    session = _FakeSession(
        [
            _FakeResponse(
                status_code=200,
                json_payload={
                    "choices": [
                        {
                            "message": {
                                "content": '{"technical_spec_text":"spec","blocks":[{"index":1,"label":"Item 1","technical_spec_text":"spec"}]}'
                            }
                        }
                    ]
                },
            )
        ]
    )
    client = OpenRouterRequirementLLMClient(
        api_key="or-key",
        max_tokens=1024,
        session=session,
    )

    client.generate_json(system_prompt="sys", user_prompt="user")

    assert session.calls[0]["json"]["max_tokens"] == 1024


def test_build_openrouter_requirement_llm_parser_uses_settings() -> None:
    settings = SimpleNamespace(
        llm_openrouter_enabled=True,
        openrouter_api_key="or-key",
        openrouter_model="openai/gpt-4o-mini",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_site_url="https://example.com",
        openrouter_app_name="TBMT",
        openrouter_timeout_seconds=45,
        openrouter_max_tokens=1024,
        openrouter_max_existing_blocks_per_call=2,
        openrouter_max_failed_existing_block_chunks=3,
        openrouter_enable_response_healing=True,
    )

    parser = build_openrouter_requirement_llm_parser(settings=settings, logger=None)

    assert isinstance(parser, LlmRequirementParser)
    assert getattr(parser, "_max_existing_blocks_per_call") == 2
    assert getattr(parser, "_max_failed_existing_block_chunks") == 3
    assert getattr(getattr(parser, "_llm_client"), "_max_tokens") == 1024
