from __future__ import annotations

import requests
from types import SimpleNamespace

from src.services.llm_requirement_parser import LlmRequirementParser
from src.services.ollama_client import (
    OllamaApiError,
    OllamaRequirementLLMClient,
    build_ollama_requirement_llm_parser,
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

    def post(self, url, *, json=None, timeout=None):
        self.calls.append(
            {
                "url": url,
                "json": dict(json or {}),
                "timeout": timeout,
            }
        )
        if not self._responses:
            raise AssertionError("No fake responses left")
        return self._responses.pop(0)


def test_ollama_client_posts_generate_request_and_parses_json() -> None:
    session = _FakeSession(
        [
            _FakeResponse(
                status_code=200,
                json_payload={
                    "response": '{"technical_spec_text":"spec","product_type":"Monitor","blocks":[{"index":1,"label":"Monitor","technical_spec_text":"spec"}]}'
                },
            )
        ]
    )
    client = OllamaRequirementLLMClient(
        model="qwen3:4b",
        base_url="http://127.0.0.1:11434",
        num_ctx=8192,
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
    assert call["url"] == "http://127.0.0.1:11434/api/generate"
    assert call["json"]["model"] == "qwen3:4b"
    assert call["json"]["think"] is False
    assert call["json"]["format"] == {"type": "object"}
    assert call["json"]["options"]["num_predict"] == 2048
    assert call["json"]["options"]["num_ctx"] == 8192


def test_ollama_client_retries_without_json_schema_after_http_error() -> None:
    session = _FakeSession(
        [
            _FakeResponse(status_code=400, text="unsupported format"),
            _FakeResponse(
                status_code=200,
                json_payload={
                    "response": '{"technical_spec_text":"spec","blocks":[{"index":1,"label":"Item 1","technical_spec_text":"spec"}]}'
                },
            ),
        ]
    )
    client = OllamaRequirementLLMClient(
        model="qwen3:4b",
        session=session,
    )

    payload = client.generate_json(
        system_prompt="sys",
        user_prompt="user",
        schema_hint={"type": "object"},
    )

    assert payload["technical_spec_text"] == "spec"
    assert len(session.calls) == 2
    assert session.calls[0]["json"]["format"] == {"type": "object"}
    assert session.calls[1]["json"]["format"] == "json"


def test_ollama_client_raises_clear_timeout_error() -> None:
    class _TimeoutSession:
        def post(self, url, *, json=None, timeout=None):
            raise requests.ReadTimeout("timed out")

    client = OllamaRequirementLLMClient(
        model="qwen3:4b",
        timeout_seconds=12,
        session=_TimeoutSession(),
    )

    try:
        client.generate_json(system_prompt="sys", user_prompt="user")
        assert False, "Expected timeout to raise OllamaApiError"
    except OllamaApiError as exc:
        assert str(exc) == "Ollama request timed out after 12s for model qwen3:4b"


def test_build_ollama_requirement_llm_parser_uses_local_safe_defaults() -> None:
    settings = SimpleNamespace(
        llm_ollama_enabled=True,
        ollama_model="qwen2.5:7b",
        ollama_base_url="http://127.0.0.1:11435",
        ollama_timeout_seconds=30,
        ollama_max_tokens=256,
        ollama_num_ctx=2048,
        llm_ollama_allowed_fields=("resolution", "port_count"),
    )

    parser = build_ollama_requirement_llm_parser(settings=settings, logger=None)

    assert isinstance(parser, LlmRequirementParser)
    assert getattr(parser, "_existing_block_local_safe_mode") is True
    assert getattr(parser, "_allowed_existing_block_fields") == ("resolution", "port_count")
    assert getattr(parser, "_max_existing_blocks_per_call") == 1
    client = getattr(parser, "_llm_client")
    assert getattr(client, "_model") == "qwen2.5:7b"
    assert getattr(client, "_base_url") == "http://127.0.0.1:11435"
    assert getattr(client, "_max_tokens") == 256
    assert getattr(client, "_num_ctx") == 2048
