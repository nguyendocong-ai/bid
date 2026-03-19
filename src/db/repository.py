from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import asc, desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db.models import ProductVectorIndex, TbmtHardware

URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)


@dataclass(frozen=True)
class TbmtInsertData:
    ma_tbmt: str
    title: str
    product_type: str
    technical_spec_text: str
    matched_product_name: str | None
    datasheet_url: str | None
    source_url: str
    raw_extracted_text: str | None = None
    spec_extractor_version: int = 0
    suppliers: str | None = None


@dataclass(frozen=True)
class ProductVectorInsertData:
    vector_key: str
    ma_tbmt: str
    device_index: int
    product_type: str
    supplier: str | None
    product_name: str | None
    datasheet_url: str | None
    content: str
    embedding: str


@dataclass(frozen=True)
class ProductVectorMatch:
    vector_key: str
    product_type: str
    supplier: str | None
    product_name: str | None
    datasheet_url: str | None
    score: float


@dataclass(frozen=True)
class TbmtQueryFilters:
    ma_tbmt: str | None = None
    product_type: str | None = None
    matched_product_name: str | None = None
    from_date: datetime | None = None
    to_date: datetime | None = None


@dataclass(frozen=True)
class TbmtRecord:
    id: int
    ma_tbmt: str
    title: str
    product_type: str
    technical_spec_text: str
    raw_extracted_text: str | None
    spec_extractor_version: int
    matched_product_name: str | None
    datasheet_url: str | None
    suppliers: str | None
    source_url: str
    created_at: datetime

    def to_dict(self) -> dict[str, str | int | None]:
        return {
            "id": self.id,
            "ma_tbmt": self.ma_tbmt,
            "title": self.title,
            "product_type": self.product_type,
            "technical_spec_text": self.technical_spec_text,
            "spec_extractor_version": self.spec_extractor_version,
            "matched_product_name": self.matched_product_name,
            "datasheet_url": self.datasheet_url,
            "suppliers": self.suppliers,
            "source_url": self.source_url,
            "created_at": self.created_at.isoformat(),
        }


class TbmtHardwareRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def exists_ma_tbmt(self, ma_tbmt: str) -> bool:
        stmt = select(TbmtHardware.id).where(TbmtHardware.ma_tbmt == ma_tbmt)
        return self._session.execute(stmt).first() is not None

    def insert_record(self, item: TbmtInsertData) -> bool:
        if self.exists_ma_tbmt(item.ma_tbmt):
            return False
        row = TbmtHardware(
            ma_tbmt=item.ma_tbmt,
            title=item.title,
            product_type=item.product_type,
            raw_extracted_text=item.raw_extracted_text,
            technical_spec_text=item.technical_spec_text,
            spec_extractor_version=int(item.spec_extractor_version),
            matched_product_name=item.matched_product_name,
            datasheet_url=item.datasheet_url,
            suppliers=item.suppliers,
            source_url=item.source_url,
        )
        self._session.add(row)
        try:
            self._session.commit()
            return True
        except IntegrityError:
            self._session.rollback()
            return False

    def upsert_record_by_ma_tbmt(self, item: TbmtInsertData) -> str:
        row = self._session.execute(
            select(TbmtHardware).where(TbmtHardware.ma_tbmt == item.ma_tbmt)
        ).scalar_one_or_none()
        action = "updated"
        if row is None:
            row = TbmtHardware(
                ma_tbmt=item.ma_tbmt,
                title=item.title,
                product_type=item.product_type,
                raw_extracted_text=item.raw_extracted_text,
                technical_spec_text=item.technical_spec_text,
                spec_extractor_version=int(item.spec_extractor_version),
                matched_product_name=item.matched_product_name,
                datasheet_url=item.datasheet_url,
                suppliers=item.suppliers,
                source_url=item.source_url,
            )
            self._session.add(row)
            action = "inserted"
        else:
            row.title = item.title
            row.product_type = item.product_type
            row.raw_extracted_text = item.raw_extracted_text
            row.technical_spec_text = item.technical_spec_text
            row.spec_extractor_version = int(item.spec_extractor_version)
            row.matched_product_name = item.matched_product_name
            row.datasheet_url = item.datasheet_url
            row.suppliers = item.suppliers
            row.source_url = item.source_url

        try:
            self._session.commit()
            return action
        except IntegrityError:
            self._session.rollback()
            return "failed"

    def close(self) -> None:
        self._session.close()

    def list_known_datasheet_urls(self) -> set[str]:
        urls: set[str] = set()

        vector_stmt = select(ProductVectorIndex.datasheet_url).where(ProductVectorIndex.datasheet_url.is_not(None))
        vector_rows = self._session.execute(vector_stmt).all()
        for (value,) in vector_rows:
            normalized = self._normalize_datasheet_url(value)
            if normalized:
                urls.add(normalized)

        tbmt_stmt = select(TbmtHardware.datasheet_url).where(TbmtHardware.datasheet_url.is_not(None))
        tbmt_rows = self._session.execute(tbmt_stmt).all()
        for (value,) in tbmt_rows:
            text = (value or "").strip()
            if not text:
                continue
            for candidate in URL_PATTERN.findall(text):
                normalized = self._normalize_datasheet_url(candidate)
                if normalized:
                    urls.add(normalized)
        return urls

    def get_datasheet_content_map(self, urls: list[str], max_chars: int = 600) -> dict[str, str]:
        normalized_targets = {
            normalized
            for value in urls
            if (normalized := self._normalize_datasheet_url(value))
        }
        if not normalized_targets:
            return {}

        normalized_column = func.lower(func.rtrim(func.trim(ProductVectorIndex.datasheet_url), "/"))
        stmt = (
            select(ProductVectorIndex.datasheet_url, ProductVectorIndex.content)
            .where(ProductVectorIndex.datasheet_url.is_not(None))
            .where(normalized_column.in_(list(normalized_targets)))
        )

        rows = self._session.execute(stmt).all()
        output: dict[str, str] = {}
        for raw_url, content in rows:
            normalized = self._normalize_datasheet_url(raw_url)
            if normalized not in normalized_targets:
                continue
            preview = self._compact_content_preview(content, max_chars=max_chars)
            if not preview:
                continue
            existing = output.get(normalized)
            if existing is None or len(preview) > len(existing):
                output[normalized] = preview
        return output

    def upsert_product_vectors(self, items: list[ProductVectorInsertData]) -> int:
        if not items:
            return 0

        deduped: dict[str, ProductVectorInsertData] = {}
        for item in items:
            if not item.vector_key.strip():
                continue
            deduped[item.vector_key] = item
        if not deduped:
            return 0

        for item in deduped.values():
            row = self._session.execute(
                select(ProductVectorIndex).where(ProductVectorIndex.vector_key == item.vector_key)
            ).scalar_one_or_none()
            if row is None:
                row = ProductVectorIndex(
                    vector_key=item.vector_key,
                    ma_tbmt=item.ma_tbmt,
                    device_index=item.device_index,
                    product_type=item.product_type,
                    supplier=item.supplier,
                    product_name=item.product_name,
                    datasheet_url=item.datasheet_url,
                    content=item.content,
                    embedding=item.embedding,
                )
                self._session.add(row)
            else:
                row.ma_tbmt = item.ma_tbmt
                row.device_index = item.device_index
                row.product_type = item.product_type
                row.supplier = item.supplier
                row.product_name = item.product_name
                row.datasheet_url = item.datasheet_url
                row.content = item.content
                row.embedding = item.embedding

        try:
            self._session.commit()
            return len(deduped)
        except IntegrityError:
            self._session.rollback()
            return 0

    def find_best_product_vector_match(
        self,
        *,
        query_embedding: list[float],
        product_type: str | None = None,
        min_score: float = 0.12,
        fallback_without_product_type: bool = True,
    ) -> ProductVectorMatch | None:
        scoped = self.search_product_vector_matches(
            query_embedding=query_embedding,
            product_type=product_type,
            supplier=None,
            min_score=min_score,
            top_k=1,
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
    ) -> list[ProductVectorMatch]:
        if not query_embedding:
            return []

        stmt = select(ProductVectorIndex)
        normalized_product_type = (product_type or "").strip()
        if normalized_product_type:
            stmt = stmt.where(ProductVectorIndex.product_type == normalized_product_type)

        normalized_supplier = (supplier or "").strip()
        if normalized_supplier:
            stmt = stmt.where(ProductVectorIndex.supplier.ilike(f"%{normalized_supplier}%"))

        rows = self._session.execute(stmt).scalars().all()
        if not rows:
            return []

        matches: list[ProductVectorMatch] = []
        for row in rows:
            embedding = self._parse_embedding(row.embedding)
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
        limit = max(1, int(top_k))
        return matches[:limit]

    def _find_best_from_scope(
        self,
        *,
        query_embedding: list[float],
        product_type: str | None,
    ) -> ProductVectorMatch | None:
        stmt = select(ProductVectorIndex)
        if product_type:
            stmt = stmt.where(ProductVectorIndex.product_type == product_type)
        rows = self._session.execute(stmt).scalars().all()
        if not rows:
            return None

        best_match: ProductVectorMatch | None = None
        for row in rows:
            embedding = self._parse_embedding(row.embedding)
            if not embedding:
                continue
            score = self._cosine_similarity(query_embedding, embedding)
            if best_match is None or score > best_match.score:
                best_match = ProductVectorMatch(
                    vector_key=row.vector_key,
                    product_type=row.product_type,
                    supplier=row.supplier,
                    product_name=row.product_name,
                    datasheet_url=row.datasheet_url,
                    score=score,
                )
        return best_match

    @staticmethod
    def _parse_embedding(value: str) -> list[float]:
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

    @staticmethod
    def _normalize_datasheet_url(value: str | None) -> str:
        candidate = (value or "").strip()
        if not candidate:
            return ""
        return candidate.rstrip("/").lower()

    @staticmethod
    def _compact_content_preview(value: str | None, max_chars: int = 600) -> str:
        collapsed = re.sub(r"\s+", " ", (value or "")).strip()
        if not collapsed:
            return ""

        limit = max(80, int(max_chars))
        if len(collapsed) <= limit:
            return collapsed
        return f"{collapsed[:limit].rstrip()}..."

    def get_by_id(self, item_id: int) -> TbmtRecord | None:
        stmt = select(TbmtHardware).where(TbmtHardware.id == item_id)
        row = self._session.execute(stmt).scalar_one_or_none()
        if row is None:
            return None
        return self._to_record(row)

    def list_records(
        self,
        filters: TbmtQueryFilters,
        page: int,
        page_size: int,
        sort_direction: str = "desc",
    ) -> tuple[list[TbmtRecord], int]:
        page = max(1, page)
        page_size = max(1, page_size)

        row_stmt = select(TbmtHardware)
        count_stmt = select(func.count(TbmtHardware.id))

        conditions = self._build_filter_conditions(filters)
        if conditions:
            row_stmt = row_stmt.where(*conditions)
            count_stmt = count_stmt.where(*conditions)

        order_clause = desc(TbmtHardware.created_at) if sort_direction.lower() != "asc" else asc(TbmtHardware.created_at)
        row_stmt = row_stmt.order_by(order_clause).offset((page - 1) * page_size).limit(page_size)

        rows = self._session.execute(row_stmt).scalars().all()
        total_items = int(self._session.execute(count_stmt).scalar_one() or 0)
        return [self._to_record(row) for row in rows], total_items

    @staticmethod
    def _build_filter_conditions(filters: TbmtQueryFilters) -> list:
        conditions = []
        if filters.ma_tbmt:
            conditions.append(TbmtHardware.ma_tbmt.ilike(f"%{filters.ma_tbmt.strip()}%"))
        if filters.product_type:
            conditions.append(TbmtHardware.product_type.ilike(f"%{filters.product_type.strip()}%"))
        if filters.matched_product_name:
            conditions.append(TbmtHardware.matched_product_name.ilike(f"%{filters.matched_product_name.strip()}%"))
        if filters.from_date:
            conditions.append(TbmtHardware.created_at >= filters.from_date)
        if filters.to_date:
            inclusive_end = filters.to_date + timedelta(days=1)
            conditions.append(TbmtHardware.created_at < inclusive_end)
        return conditions

    @staticmethod
    def _to_record(row: TbmtHardware) -> TbmtRecord:
        return TbmtRecord(
            id=row.id,
            ma_tbmt=row.ma_tbmt,
            title=row.title,
            product_type=row.product_type,
            technical_spec_text=row.technical_spec_text,
            raw_extracted_text=getattr(row, "raw_extracted_text", None),
            spec_extractor_version=int(getattr(row, "spec_extractor_version", 0) or 0),
            matched_product_name=row.matched_product_name,
            datasheet_url=row.datasheet_url,
            suppliers=row.suppliers,
            source_url=row.source_url,
            created_at=row.created_at,
        )
