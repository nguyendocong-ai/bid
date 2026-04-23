from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.ai.vector_index import HashEmbeddingProvider, OllamaEmbeddingProvider, SimpleVectorIndexer


def test_vector_indexer_builds_stable_vector_document() -> None:
    indexer = SimpleVectorIndexer(dimensions=64)
    document = indexer.build_document(
        ma_tbmt="TBMT-001",
        device_index=1,
        device_label="Camera IP Dome",
        product_type="Camera",
        supplier="Axis",
        product_name="AXIS P3265-LVE",
        datasheet_url="https://www.axis.com/datasheet.pdf",
        product_profile_text="model_hint: P3265-LVE",
    )

    assert document.vector_key.startswith("TBMT-001:1:camera:")
    assert "supplier: Axis" in document.content
    assert document.embedding_json.startswith("[")
    assert document.embedding_json.endswith("]")


def test_vector_indexer_returns_zero_vector_for_empty_text() -> None:
    indexer = SimpleVectorIndexer(dimensions=32)
    vector = indexer.embed_text("")
    assert len(vector) == 32
    assert all(value == 0.0 for value in vector)


def test_vector_indexer_uses_injected_embedding_provider() -> None:
    class _DummyProvider:
        dimensions = 3

        def embed_text(self, text: str) -> list[float]:
            assert text == "provider text"
            return [0.5, 0.25, 0.25]

    indexer = SimpleVectorIndexer(provider=_DummyProvider())

    assert indexer.embed_text("provider text") == [0.5, 0.25, 0.25]


def test_vector_indexer_embed_texts_uses_provider_batch_when_available() -> None:
    class _DummyProvider:
        dimensions = 3

        def embed_text(self, text: str) -> list[float]:
            raise AssertionError("embed_text should not be called when batch API exists")

        def embed_texts(self, texts) -> list[list[float]]:
            assert list(texts) == ["first", "second"]
            return [[0.9, 0.05, 0.05], [0.2, 0.3, 0.5]]

    indexer = SimpleVectorIndexer(provider=_DummyProvider())

    assert indexer.embed_texts(["first", "second"]) == [
        [0.9, 0.05, 0.05],
        [0.2, 0.3, 0.5],
    ]


def test_vector_indexer_from_settings_uses_hash_provider_by_default() -> None:
    settings = SimpleNamespace(vector_embedding_dimensions=24, vector_embedding_provider="hash")

    indexer = SimpleVectorIndexer.from_settings(settings)

    assert isinstance(indexer._provider, HashEmbeddingProvider)
    assert len(indexer.embed_text("camera poe 4mp")) == 32


def test_vector_indexer_from_settings_rejects_unknown_provider() -> None:
    settings = SimpleNamespace(vector_embedding_dimensions=64, vector_embedding_provider="unknown")

    with pytest.raises(ValueError, match="Unsupported vector embedding provider"):
        SimpleVectorIndexer.from_settings(settings)


def test_ollama_embedding_provider_calls_embed_endpoint() -> None:
    class _Response:
        status_code = 200
        text = ""

        @staticmethod
        def raise_for_status() -> None:
            return None

        @staticmethod
        def json() -> dict[str, object]:
            return {"embeddings": [[0.1, 0.2, 0.3]]}

    class _Session:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object], float]] = []

        def post(self, url: str, *, json: dict[str, object], timeout: float):
            self.calls.append((url, json, timeout))
            return _Response()

    session = _Session()
    provider = OllamaEmbeddingProvider(
        model="embeddinggemma",
        base_url="http://127.0.0.1:11434",
        timeout_seconds=12,
        session=session,
    )

    embedding = provider.embed_text("camera poe 4mp")

    assert embedding == [0.1, 0.2, 0.3]
    assert session.calls == [
        (
            "http://127.0.0.1:11434/api/embed",
            {
                "model": "embeddinggemma",
                "input": "camera poe 4mp",
                "truncate": True,
            },
            12.0,
        )
    ]


def test_ollama_embedding_provider_calls_embed_endpoint_for_batch_inputs() -> None:
    class _Response:
        status_code = 200
        text = ""

        @staticmethod
        def raise_for_status() -> None:
            return None

        @staticmethod
        def json() -> dict[str, object]:
            return {"embeddings": [[0.1, 0.2], [0.3, 0.4]]}

    class _Session:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object], float]] = []

        def post(self, url: str, *, json: dict[str, object], timeout: float):
            self.calls.append((url, json, timeout))
            return _Response()

    session = _Session()
    provider = OllamaEmbeddingProvider(
        model="embeddinggemma",
        base_url="http://127.0.0.1:11434",
        timeout_seconds=7,
        session=session,
    )

    embeddings = provider.embed_texts(["monitor 4k", "camera 4mp"])

    assert embeddings == [[0.1, 0.2], [0.3, 0.4]]
    assert session.calls == [
        (
            "http://127.0.0.1:11434/api/embed",
            {
                "model": "embeddinggemma",
                "input": ["monitor 4k", "camera 4mp"],
                "truncate": True,
            },
            7.0,
        )
    ]


def test_vector_indexer_from_settings_builds_ollama_provider() -> None:
    settings = SimpleNamespace(
        vector_embedding_dimensions=192,
        vector_embedding_provider="ollama",
        vector_embedding_model="embeddinggemma",
        vector_embedding_base_url="http://127.0.0.1:11434",
        vector_embedding_timeout_seconds=9.0,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_timeout_seconds=45.0,
    )

    indexer = SimpleVectorIndexer.from_settings(settings)

    assert isinstance(indexer._provider, OllamaEmbeddingProvider)
