from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.services.datasheet_reranker import (
    DatasheetRerankCandidate,
    OllamaDatasheetReranker,
    build_datasheet_reranker,
)


def test_build_datasheet_reranker_returns_none_when_disabled() -> None:
    settings = SimpleNamespace(vector_rerank_enabled=False)

    assert build_datasheet_reranker(settings=settings) is None


def test_build_datasheet_reranker_builds_ollama_reranker_from_settings() -> None:
    settings = SimpleNamespace(
        vector_rerank_enabled=True,
        vector_rerank_provider="ollama",
        vector_rerank_model="qwen2.5:7b",
        vector_rerank_base_url="http://127.0.0.1:11435",
        vector_rerank_timeout_seconds=21.0,
        vector_rerank_max_tokens=333,
        vector_rerank_num_ctx=3072,
        vector_rerank_max_content_chars=2800,
        ollama_model="fallback-model",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_timeout_seconds=45.0,
        ollama_max_tokens=256,
        ollama_num_ctx=4096,
    )

    reranker = build_datasheet_reranker(settings=settings)

    assert isinstance(reranker, OllamaDatasheetReranker)
    client = getattr(reranker, "_client")
    assert getattr(client, "_model") == "qwen2.5:7b"
    assert getattr(client, "_base_url") == "http://127.0.0.1:11435"
    assert getattr(client, "_timeout_seconds") == 21.0
    assert getattr(client, "_max_tokens") == 333
    assert getattr(client, "_num_ctx") == 3072
    assert getattr(reranker, "_max_content_chars") == 2800


def test_build_datasheet_reranker_rejects_unknown_provider() -> None:
    settings = SimpleNamespace(
        vector_rerank_enabled=True,
        vector_rerank_provider="unknown",
        vector_rerank_model="qwen2.5:7b",
    )

    with pytest.raises(ValueError, match="Unsupported datasheet rerank provider"):
        build_datasheet_reranker(settings=settings)


def test_ollama_datasheet_reranker_scores_candidates_and_truncates_content() -> None:
    class _FakeClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def generate_json(self, *, system_prompt: str, user_prompt: str, schema_hint):
            self.calls.append(
                {
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                    "schema_hint": schema_hint,
                }
            )
            return {"score": 0.82}

    fake_client = _FakeClient()
    reranker = OllamaDatasheetReranker(client=fake_client, max_content_chars=40)

    scores = reranker.score_candidates(
        technical_spec_text='Man hinh 55" 4K',
        product_type="Monitor",
        normalized_specs=[
            {
                "field_name": "resolution",
                "normalized_value": "3840 x 2160",
                "comparator": "exact",
                "required": True,
            }
        ],
        candidates=[
            DatasheetRerankCandidate(
                datasheet_url="https://example.com/monitor.pdf",
                product_type="Monitor",
                supplier="ACME",
                product_name="ACME Vision 55",
                datasheet_content="A" * 120,
            )
        ],
    )

    assert scores == {"https://example.com/monitor.pdf": 0.82}
    assert len(fake_client.calls) == 1
    user_prompt = str(fake_client.calls[0]["user_prompt"])
    assert "resolution: 3840 x 2160 (exact) [important]" in user_prompt
    assert "A" * 40 in user_prompt
    assert "A" * 41 not in user_prompt
