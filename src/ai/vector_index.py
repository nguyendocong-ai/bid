from __future__ import annotations

import json
import math
import re
import zlib
from dataclasses import dataclass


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


class SimpleVectorIndexer:
    def __init__(self, dimensions: int = 192) -> None:
        self._dimensions = max(32, int(dimensions))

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
