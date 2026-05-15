"""Tìm sản phẩm/datasheet từ vector embedding và fallback keyword."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from src.db.repository import ProductVectorMatch


class ProductVectorSearchService:
    # Lớp này bao bọc truy vấn vector để service khác không phải biết chi tiết DB.
    def __init__(self, *, repository: Any) -> None:
        self._repository = repository

    def find_best_product_vector_match(
        self,
        *,
        query_embedding: list[float],
        product_type: str | None = None,
        min_score: float = 0.12,
        fallback_without_product_type: bool = True,
        exclude_icecat: bool = False,
    ) -> ProductVectorMatch | None:
        # Thử match theo product_type trước, rồi mới rơi về scope rộng hơn nếu cần.
        scoped = self.search_product_vector_matches(
            query_embedding=query_embedding,
            product_type=product_type,
            supplier=None,
            min_score=min_score,
            top_k=1,
            exclude_icecat=exclude_icecat,
        )
        if scoped:
            return scoped[0]

        if product_type and fallback_without_product_type:
            fallback = self.search_product_vector_matches(
                query_embedding=query_embedding,
                product_type=None,
                supplier=None,
                min_score=min_score,
                top_k=1,
                exclude_icecat=exclude_icecat,
            )
            if fallback:
                return fallback[0]
        return None

    def search_product_vector_matches(
        self,
        *,
        query_embedding: list[float],
        product_type: str | None = None,
        supplier: str | None = None,
        min_score: float = 0.12,
        top_k: int = 5,
        exclude_icecat: bool = False,
    ) -> list[ProductVectorMatch]:
        # Đây là đường search vector thuần: lấy embedding từ DB rồi chấm cosine.
        if not query_embedding:
            return []

        normalized_product_type = (product_type or "").strip()
        product_types = self._expand_product_type_scope(normalized_product_type) if normalized_product_type else None
        normalized_supplier = (supplier or "").strip() or None
        rows = self._repository.list_product_vector_rows(
            product_types=product_types,
            supplier=normalized_supplier,
            exclude_ma_tbmt="ICECAT-CATALOG" if exclude_icecat else None,
        )
        if not rows:
            return []

        matches: list[ProductVectorMatch] = []
        for row in rows:
            embedding = self._parse_embedding(getattr(row, "embedding", ""))
            if not embedding:
                continue
            score = self._cosine_similarity(query_embedding, embedding)
            if score < float(min_score):
                continue
            matches.append(
                ProductVectorMatch(
                    vector_key=row.vector_key,
                    product_type=row.product_type,
                    supplier=row.supplier,
                    product_name=row.product_name,
                    datasheet_url=row.datasheet_url,
                    score=score,
                )
            )

        if not matches:
            return []

        matches.sort(key=lambda value: value.score, reverse=True)
        return matches[: max(1, int(top_k))]

    def search_product_vector_matches_by_keyword(
        self,
        *,
        keywords: list[str],
        product_type: str | None = None,
        supplier: str | None = None,
        top_k: int = 5,
        exclude_icecat: bool = False,
    ) -> list[ProductVectorMatch]:
        # Khi embedding không đủ mạnh, dùng keyword để giữ lại tín hiệu dự phòng.
        normalized_keywords = [str(keyword or "").strip() for keyword in keywords if str(keyword or "").strip()]
        if not normalized_keywords:
            return []

        normalized_product_type = (product_type or "").strip()
        product_types = self._expand_product_type_scope(normalized_product_type) if normalized_product_type else None
        normalized_supplier = (supplier or "").strip() or None
        rows = self._repository.list_product_vector_rows(
            product_types=product_types,
            supplier=normalized_supplier,
            keywords=normalized_keywords,
            exclude_ma_tbmt="ICECAT-CATALOG" if exclude_icecat else None,
        )
        if not rows:
            return []

        matches: list[ProductVectorMatch] = []
        for row in rows:
            score = self._keyword_match_score(
                keywords=normalized_keywords,
                product_name=row.product_name,
                content=row.content,
                datasheet_url=row.datasheet_url,
            )
            if score <= 0.0:
                continue
            matches.append(
                ProductVectorMatch(
                    vector_key=row.vector_key,
                    product_type=row.product_type,
                    supplier=row.supplier,
                    product_name=row.product_name,
                    datasheet_url=row.datasheet_url,
                    score=score,
                )
            )

        if not matches:
            return []

        matches.sort(key=lambda value: value.score, reverse=True)
        return matches[: max(1, int(top_k))]

    @staticmethod
    def _expand_product_type_scope(product_type: str) -> tuple[str, ...]:
        # Một số nhóm sản phẩm có thể match chéo nhau nên mở rộng scope có kiểm soát.
        normalized = " ".join((product_type or "").split()).strip()
        if normalized == "Biometric terminal":
            return ("Biometric terminal", "Camera", "Electrical equipment", "Measurement instrument")
        if normalized == "Measurement instrument":
            return ("Measurement instrument", "Camera", "Electrical equipment", "PCB & electronic board")
        if normalized == "Camera accessory":
            return ("Camera accessory", "Camera")
        if normalized == "Computer accessory":
            return ("Computer accessory", "Computer")
        if normalized == "Media converter":
            return ("Media converter", "Video converter")
        if normalized == "Video converter":
            return ("Video converter", "Media converter")
        if normalized == "Video recorder":
            return ("Video recorder", "Storage device")
        if normalized == "Transceiver module":
            return ("Transceiver module", "Network switch")
        if normalized == "Fiber enclosure":
            return ("Fiber enclosure", "Network cabinet", "Cable")
        if normalized == "Conduit":
            return ("Conduit", "Cable")
        return (normalized,)

    @staticmethod
    def _keyword_match_score(
        *,
        keywords: list[str],
        product_name: str | None,
        content: str | None,
        datasheet_url: str | None,
    ) -> float:
        # Ưu tiên keyword xuất hiện trong tên sản phẩm, rồi mới đến content/URL.
        haystack_name = str(product_name or "")
        haystack_content = str(content or "")
        haystack_url = str(datasheet_url or "")
        haystack = " ".join(part for part in (haystack_name, haystack_content, haystack_url) if part).lower()
        if not haystack:
            return 0.0

        score = 0.0
        lowered_name = haystack_name.lower()
        lowered_url = haystack_url.lower()
        for keyword in keywords:
            lowered_keyword = keyword.lower()
            if lowered_keyword not in haystack:
                continue
            score += 1.0
            if lowered_keyword in lowered_name:
                score += 1.5
                if re.search(rf"(?<![a-z0-9]){re.escape(lowered_keyword)}(?![a-z0-9])", lowered_name):
                    score += 1.0
            if lowered_keyword in lowered_url:
                score += 0.5
        return score

    @staticmethod
    def _parse_embedding(value: str) -> list[float]:
        # Embedding được lưu dưới dạng JSON list số thực.
        try:
            parsed = json.loads(value or "[]")
        except (TypeError, ValueError):
            return []
        if not isinstance(parsed, list):
            return []
        output: list[float] = []
        for item in parsed:
            try:
                output.append(float(item))
            except (TypeError, ValueError):
                continue
        return output

    @staticmethod
    def _cosine_similarity(left: list[float], right: list[float]) -> float:
        # Chấm cosine similarity cơ bản cho vector embedding.
        if not left or not right:
            return 0.0
        size = min(len(left), len(right))
        if size <= 0:
            return 0.0
        dot = 0.0
        norm_left = 0.0
        norm_right = 0.0
        for index in range(size):
            x = float(left[index])
            y = float(right[index])
            dot += x * y
            norm_left += x * x
            norm_right += y * y
        if norm_left <= 0.0 or norm_right <= 0.0:
            return 0.0
        return dot / (math.sqrt(norm_left) * math.sqrt(norm_right))
