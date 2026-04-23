from __future__ import annotations

import json
import math
import re
import zlib
from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

import requests


TOKEN_PATTERN = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class ProductVectorDocument:
    vector_key: str
    device_index: int
    product_type: str
    supplier: str | None
    product_name: str | None
    datasheet_url: str | None
    content: str
    embedding_json: str


class EmbeddingProvider(Protocol):
    dimensions: int

    def embed_text(self, text: str) -> list[float]:
        ...

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        ...


class HashEmbeddingProvider:
    def __init__(self, dimensions: int = 192) -> None:
        self._dimensions = max(32, int(dimensions))

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed_text(self, text: str) -> list[float]:
        vector = [0.0] * self._dimensions
        tokens = TOKEN_PATTERN.findall((text or "").lower())
        if not tokens:
            return vector

        for token in tokens:
            index = zlib.crc32(token.encode("utf-8")) % self._dimensions
            vector[index] += 1.0

        length = math.sqrt(sum(value * value for value in vector))
        if length == 0:
            return vector
        return [value / length for value in vector]

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_text(text) for text in texts]


class OllamaEmbeddingProvider:
    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        timeout_seconds: float = 45.0,
        dimensions: int | None = None,
        session: requests.Session | None = None,
    ) -> None:
        normalized_model = str(model or "").strip()
        if not normalized_model:
            raise ValueError("Ollama embedding model is required")

        self._model = normalized_model
        self._base_url = str(base_url or "http://127.0.0.1:11434").rstrip("/")
        self._timeout_seconds = max(3.0, float(timeout_seconds or 45.0))
        normalized_dimensions = None if dimensions is None else int(dimensions)
        self._dimensions = normalized_dimensions if normalized_dimensions is not None and normalized_dimensions > 0 else None
        self._session = session or requests.Session()

    @property
    def dimensions(self) -> int:
        return int(self._dimensions or 0)

    def embed_text(self, text: str) -> list[float]:
        payload: dict[str, Any] = {
            "model": self._model,
            "input": str(text or ""),
            "truncate": True,
        }
        # The official Ollama embed API accepts `dimensions`, but not every model
        # necessarily needs or supports a custom output size, so omit it by default.
        if self._dimensions is not None:
            payload["dimensions"] = int(self._dimensions)

        response_payload = self._post_embed_payload(payload)
        embeddings = response_payload.get("embeddings")
        if not isinstance(embeddings, list) or not embeddings:
            raise ValueError("Ollama embedding response did not contain embeddings")
        first_embedding = embeddings[0]
        if not isinstance(first_embedding, list):
            raise ValueError("Ollama embedding response format is invalid")

        output: list[float] = []
        for item in first_embedding:
            try:
                output.append(float(item))
            except (TypeError, ValueError):
                continue
        return output

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        normalized_inputs = [str(text or "") for text in texts]
        if not normalized_inputs:
            return []
        payload: dict[str, Any] = {
            "model": self._model,
            "input": normalized_inputs,
            "truncate": True,
        }
        if self._dimensions is not None:
            payload["dimensions"] = int(self._dimensions)

        response_payload = self._post_embed_payload(payload)
        embeddings = response_payload.get("embeddings")
        if not isinstance(embeddings, list) or not embeddings:
            raise ValueError("Ollama embedding response did not contain embeddings")

        output: list[list[float]] = []
        for embedding in embeddings:
            if not isinstance(embedding, list):
                raise ValueError("Ollama embedding response format is invalid")
            parsed_embedding: list[float] = []
            for item in embedding:
                try:
                    parsed_embedding.append(float(item))
                except (TypeError, ValueError):
                    continue
            output.append(parsed_embedding)
        return output

    def _post_embed_payload(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        url = f"{self._base_url}/api/embed"
        try:
            response = self._session.post(url, json=dict(payload), timeout=self._timeout_seconds)
        except requests.Timeout as exc:
            raise ValueError(
                f"Ollama embedding request timed out after {self._timeout_seconds:g}s for model {self._model}"
            ) from exc
        except requests.RequestException as exc:
            raise ValueError(f"Ollama embedding request failed: {exc}") from exc

        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            body = ""
            try:
                body = response.text.strip()
            except Exception:
                body = ""
            message = f"Ollama embedding request returned HTTP {response.status_code}"
            if body:
                message = f"{message}: {body}"
            raise ValueError(message) from exc

        try:
            response_payload = response.json()
        except ValueError as exc:
            raise ValueError("Ollama embedding response was not valid JSON") from exc
        if not isinstance(response_payload, Mapping):
            raise ValueError("Ollama embedding response JSON must be an object")
        return response_payload


class SimpleVectorIndexer:
    def __init__(self, dimensions: int = 192, *, provider: EmbeddingProvider | None = None) -> None:
        self._provider = provider or HashEmbeddingProvider(dimensions)
        self._dimensions = max(32, int(getattr(self._provider, "dimensions", dimensions)))

    @classmethod
    def from_settings(cls, settings: Any) -> "SimpleVectorIndexer":
        dimensions = max(32, int(getattr(settings, "vector_embedding_dimensions", 192)))
        provider_name = str(getattr(settings, "vector_embedding_provider", "hash") or "hash").strip().lower()
        if provider_name in {"hash", "simple_hash", "local_hash"}:
            return cls(dimensions=dimensions, provider=HashEmbeddingProvider(dimensions))
        if provider_name == "ollama":
            return cls(
                dimensions=dimensions,
                provider=OllamaEmbeddingProvider(
                    model=str(getattr(settings, "vector_embedding_model", "") or "").strip(),
                    base_url=str(
                        getattr(settings, "vector_embedding_base_url", None)
                        or getattr(settings, "ollama_base_url", "http://127.0.0.1:11434")
                        or "http://127.0.0.1:11434"
                    ).strip(),
                    timeout_seconds=float(
                        getattr(settings, "vector_embedding_timeout_seconds", None)
                        or getattr(settings, "ollama_timeout_seconds", 45.0)
                        or 45.0
                    ),
                    dimensions=None,
                ),
            )
        raise ValueError(f"Unsupported vector embedding provider: {provider_name}")

    def build_document(
        self,
        *,
        ma_tbmt: str,
        device_index: int,
        device_label: str,
        product_type: str,
        supplier: str | None,
        product_name: str | None,
        datasheet_url: str | None,
        product_profile_text: str | None = None,
    ) -> ProductVectorDocument:
        vector_key = self._build_vector_key(
            ma_tbmt=ma_tbmt,
            device_index=device_index,
            product_type=product_type,
            product_name=product_name,
            datasheet_url=datasheet_url,
        )
        lines = [
            f"ma_tbmt: {ma_tbmt}",
            f"device_index: {device_index}",
            f"device_label: {device_label or 'N/A'}",
            f"product_type: {product_type or 'N/A'}",
            f"supplier: {supplier or 'N/A'}",
            f"product_name: {product_name or 'N/A'}",
            f"datasheet_url: {datasheet_url or 'N/A'}",
        ]
        if product_profile_text:
            lines.append(product_profile_text)
        content = "\n".join(lines)
        embedding_json = self._to_embedding_json(self.embed_text(content))
        return ProductVectorDocument(
            vector_key=vector_key,
            device_index=device_index,
            product_type=product_type,
            supplier=supplier,
            product_name=product_name,
            datasheet_url=datasheet_url,
            content=content,
            embedding_json=embedding_json,
        )

    def embed_text(self, text: str) -> list[float]:
        return list(self._provider.embed_text(text))

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if hasattr(self._provider, "embed_texts"):
            return [list(item) for item in self._provider.embed_texts(texts)]
        return [self.embed_text(text) for text in texts]

    @staticmethod
    def _to_embedding_json(values: list[float]) -> str:
        rounded = [round(value, 6) for value in values]
        return json.dumps(rounded, ensure_ascii=True, separators=(",", ":"))

    @staticmethod
    def _build_vector_key(
        *,
        ma_tbmt: str,
        device_index: int,
        product_type: str,
        product_name: str | None,
        datasheet_url: str | None,
    ) -> str:
        stable_name = (product_name or "").strip().lower()
        stable_url = (datasheet_url or "").strip().lower()
        if stable_url:
            identity = stable_url
        elif stable_name:
            identity = stable_name
        else:
            identity = "unknown"
        return f"{ma_tbmt}:{device_index}:{product_type.strip().lower()}:{identity}"[:255]
