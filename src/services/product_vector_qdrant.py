"""Qdrant-backed search and sync helpers for product vectors."""

from __future__ import annotations

import uuid
from typing import Any

from src.db.repository import ProductVectorMatch
from src.services.product_vector_search import ProductVectorSearchService


def product_vector_payload(row: Any) -> dict[str, str | None]:
    return {
        "vector_key": str(getattr(row, "vector_key", "") or ""),
        "ma_tbmt": str(getattr(row, "ma_tbmt", "") or ""),
        "product_type": str(getattr(row, "product_type", "") or ""),
        "supplier": getattr(row, "supplier", None),
        "product_name": getattr(row, "product_name", None),
        "datasheet_url": getattr(row, "datasheet_url", None),
    }


def product_vector_point_id(vector_key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"tbmt-product-vector:{vector_key}"))


class QdrantProductVectorSearchBackend:
    def __init__(
        self,
        *,
        url: str,
        collection: str,
        timeout_seconds: float,
        client: Any | None = None,
    ) -> None:
        self._url = url
        self._collection = collection
        self._timeout_seconds = timeout_seconds
        self._client = client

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
        if not query_embedding:
            return []

        normalized_product_type = " ".join((product_type or "").split()).strip()
        product_types = (
            ProductVectorSearchService._expand_product_type_scope(normalized_product_type)
            if normalized_product_type
            else None
        )
        normalized_supplier = (supplier or "").strip().lower() or None
        limit = max(1, int(top_k))
        search_limit = limit
        if normalized_supplier:
            # Supplier matching preserves the old SQLite substring behavior, so it is
            # applied after Qdrant search. Over-fetch only for that post-filter case.
            search_limit = max(limit * 4, 25)

        points = self._search_points(
            query_embedding=query_embedding,
            product_types=product_types,
            exclude_icecat=exclude_icecat,
            limit=search_limit,
        )

        matches: list[ProductVectorMatch] = []
        allowed_product_types = set(product_types or ())
        for point in points:
            payload = dict(getattr(point, "payload", None) or {})
            score = float(getattr(point, "score", 0.0) or 0.0)
            if score < float(min_score):
                continue
            if exclude_icecat and str(payload.get("ma_tbmt") or "") == "ICECAT-CATALOG":
                continue
            row_product_type = str(payload.get("product_type") or "")
            if allowed_product_types and row_product_type not in allowed_product_types:
                continue
            row_supplier = payload.get("supplier")
            if normalized_supplier and normalized_supplier not in str(row_supplier or "").lower():
                continue
            matches.append(
                ProductVectorMatch(
                    vector_key=str(payload.get("vector_key") or ""),
                    product_type=row_product_type,
                    supplier=str(row_supplier) if row_supplier is not None else None,
                    product_name=payload.get("product_name"),
                    datasheet_url=payload.get("datasheet_url"),
                    score=score,
                )
            )
            if len(matches) >= limit:
                break
        return matches

    def _search_points(
        self,
        *,
        query_embedding: list[float],
        product_types: tuple[str, ...] | None,
        exclude_icecat: bool,
        limit: int,
    ) -> list[Any]:
        client = self._get_client()
        query_filter = self._build_filter(product_types=product_types, exclude_icecat=exclude_icecat)
        if hasattr(client, "search"):
            return list(
                client.search(
                    collection_name=self._collection,
                    query_vector=query_embedding,
                    query_filter=query_filter,
                    limit=limit,
                    with_payload=True,
                )
            )
        response = client.query_points(
            collection_name=self._collection,
            query=query_embedding,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        )
        return list(getattr(response, "points", response) or [])

    def _build_filter(self, *, product_types: tuple[str, ...] | None, exclude_icecat: bool) -> Any | None:
        try:
            from qdrant_client import models
        except ModuleNotFoundError:
            if self._client is not None:
                return {
                    "product_types": tuple(product_types or ()),
                    "exclude_ma_tbmt": "ICECAT-CATALOG" if exclude_icecat else None,
                }
            raise

        must: list[Any] = []
        must_not: list[Any] = []
        if product_types:
            if len(product_types) == 1:
                must.append(
                    models.FieldCondition(
                        key="product_type",
                        match=models.MatchValue(value=product_types[0]),
                    )
                )
            else:
                must.append(
                    models.FieldCondition(
                        key="product_type",
                        match=models.MatchAny(any=list(product_types)),
                    )
                )
        if exclude_icecat:
            must_not.append(
                models.FieldCondition(
                    key="ma_tbmt",
                    match=models.MatchValue(value="ICECAT-CATALOG"),
                )
            )
        if not must and not must_not:
            return None
        return models.Filter(must=must or None, must_not=must_not or None)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        from qdrant_client import QdrantClient

        self._client = QdrantClient(url=self._url, timeout=self._timeout_seconds)
        return self._client
