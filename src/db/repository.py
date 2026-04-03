from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from src.db.models import (
    DatasheetMetadata,
    DatasheetNormalizedSpec,
    DatasheetStructuredSpec,
    DatasheetTextCache,
    ProductVectorIndex,
    TbmtHardware,
    TbmtNormalizedSpec,
)

URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)


# Các dataclass bên dưới đóng vai trò DTO:
# tách phần dữ liệu vào/ra khỏi ORM row để service layer gọi repository rõ ràng hơn.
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
class DatasheetTextCacheInsertData:
    datasheet_url: str
    raw_text: str


@dataclass(frozen=True)
class DatasheetMetadataInsertData:
    datasheet_url: str
    product_type: str | None = None
    supplier: str | None = None
    product_name: str | None = None
    model_hint: str | None = None
    source_kind: str | None = None
    content_hash: str | None = None


@dataclass(frozen=True)
class DatasheetStructuredSpecInsertData:
    datasheet_url: str
    specs_json: str
    product_type: str | None = None
    entry_count: int = 0
    source_kind: str | None = None
    content_hash: str | None = None


@dataclass(frozen=True)
class DatasheetNormalizedSpecInsertData:
    datasheet_url: str
    specs_json: str
    product_type: str | None = None
    entry_count: int = 0
    source_kind: str | None = None
    content_hash: str | None = None


@dataclass(frozen=True)
class TbmtNormalizedSpecInsertData:
    ma_tbmt: str
    device_index: int
    specs_json: str
    device_label: str | None = None
    product_type: str | None = None
    technical_spec_text: str | None = None
    entry_count: int = 0
    source_kind: str | None = None
    content_hash: str | None = None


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

    @staticmethod
    def _is_sqlite_locked_error(exc: OperationalError) -> bool:
        message = str(exc).lower()
        return "sqlite" in message and "database is locked" in message

    def _execute_scalars_all_with_retry(self, stmt, *, max_attempts: int = 3):
        # SQLite local có thể bị lock ngắn hạn khi nhiều luồng/process cùng đọc/ghi.
        # Với read query, repository tự retry vài lần để giảm lỗi ngẫu nhiên.
        delay_seconds = 0.12
        for attempt in range(1, max_attempts + 1):
            try:
                return self._session.execute(stmt).scalars().all()
            except OperationalError as exc:
                if not self._is_sqlite_locked_error(exc) or attempt >= max_attempts:
                    raise
                # Reset transactional state before retrying the same read query.
                self._session.rollback()
                time.sleep(delay_seconds)
                delay_seconds *= 2

    def _execute_all_with_retry(self, stmt, *, max_attempts: int = 3):
        # Bản tương tự cho các query trả về `.all()` thay vì `.scalars().all()`.
        delay_seconds = 0.12
        for attempt in range(1, max_attempts + 1):
            try:
                return self._session.execute(stmt).all()
            except OperationalError as exc:
                if not self._is_sqlite_locked_error(exc) or attempt >= max_attempts:
                    raise
                self._session.rollback()
                time.sleep(delay_seconds)
                delay_seconds *= 2

    @staticmethod
    def _normalize_tbmt_spec_key(ma_tbmt: str | None, device_index: int | None) -> str:
        # Key chuẩn cho normalized specs của từng device trong 1 TBMT.
        # Dùng để replace/upsert ổn định theo cặp `ma_tbmt + device_index`.
        normalized_ma_tbmt = str(ma_tbmt or "").strip()
        if not normalized_ma_tbmt:
            return ""
        try:
            normalized_index = int(device_index or 0)
        except (TypeError, ValueError):
            return ""
        if normalized_index <= 0:
            return ""
        return f"{normalized_ma_tbmt.lower()}::{normalized_index}"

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
        # Hợp nhất URL datasheet đã biết từ cả vector index và bản ghi TBMT,
        # phục vụ dedupe trước khi crawl/build thêm catalog.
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

    def list_datasheet_urls(self) -> list[str]:
        # Trả về danh sách raw URL nhưng vẫn dedupe theo normalized URL,
        # để các bước backfill còn giữ được URL gốc nếu cần tải lại.
        output: list[str] = []
        seen: set[str] = set()

        vector_stmt = select(ProductVectorIndex.datasheet_url).where(ProductVectorIndex.datasheet_url.is_not(None))
        for (value,) in self._session.execute(vector_stmt).all():
            raw_url = str(value or "").strip()
            normalized = self._normalize_datasheet_url(raw_url)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(raw_url)

        tbmt_stmt = select(TbmtHardware.datasheet_url).where(TbmtHardware.datasheet_url.is_not(None))
        for (value,) in self._session.execute(tbmt_stmt).all():
            text = str(value or "").strip()
            if not text:
                continue
            for candidate in URL_PATTERN.findall(text):
                raw_url = str(candidate or "").strip()
                normalized = self._normalize_datasheet_url(raw_url)
                if not normalized or normalized in seen:
                    continue
                seen.add(normalized)
                output.append(raw_url)

        return output

    def list_cached_datasheet_raw_text_urls(self) -> set[str]:
        rows = self._session.execute(select(DatasheetTextCache.normalized_url)).all()
        output: set[str] = set()
        for (value,) in rows:
            normalized = self._normalize_datasheet_url(value)
            if normalized:
                output.add(normalized)
        return output

    def list_datasheet_structured_spec_hashes(self) -> dict[str, str]:
        rows = self._session.execute(
            select(DatasheetStructuredSpec.normalized_url, DatasheetStructuredSpec.content_hash)
        ).all()
        output: dict[str, str] = {}
        for normalized_url, content_hash in rows:
            normalized = self._normalize_datasheet_url(normalized_url)
            if normalized and content_hash:
                output[normalized] = str(content_hash).strip()
        return output

    def list_datasheet_normalized_spec_hashes(self) -> dict[str, str]:
        rows = self._session.execute(
            select(DatasheetNormalizedSpec.normalized_url, DatasheetNormalizedSpec.content_hash)
        ).all()
        output: dict[str, str] = {}
        for normalized_url, content_hash in rows:
            normalized = self._normalize_datasheet_url(normalized_url)
            if normalized and content_hash:
                output[normalized] = str(content_hash).strip()
        return output

    def get_tbmt_normalized_spec_map(self, ma_tbmt: str) -> dict[int, list[dict[str, str]]]:
        from src.services.datasheet_normalized_specs import deserialize_normalized_datasheet_specs

        # Lấy normalized specs của từng device row trong 1 TBMT,
        # dùng cho UI hoặc các bước enrich về sau.
        normalized_ma_tbmt = str(ma_tbmt or "").strip()
        if not normalized_ma_tbmt:
            return {}

        stmt = (
            select(
                TbmtNormalizedSpec.device_index,
                TbmtNormalizedSpec.specs_json,
            )
            .where(TbmtNormalizedSpec.ma_tbmt == normalized_ma_tbmt)
            .order_by(asc(TbmtNormalizedSpec.device_index))
        )
        rows = self._execute_all_with_retry(stmt)
        output: dict[int, list[dict[str, str]]] = {}
        for device_index, specs_json in rows:
            try:
                normalized_index = int(device_index or 0)
            except (TypeError, ValueError):
                continue
            if normalized_index <= 0:
                continue
            specs = deserialize_normalized_datasheet_specs(specs_json)
            if specs:
                output[normalized_index] = specs
        return output

    def list_datasheet_metadata_seed_items(self) -> list[DatasheetMetadataInsertData]:
        # Seed metadata được rút từ vector index khi bảng metadata chuyên dụng còn chưa đầy đủ.
        stmt = (
            select(
                ProductVectorIndex.datasheet_url,
                ProductVectorIndex.product_type,
                ProductVectorIndex.supplier,
                ProductVectorIndex.product_name,
            )
            .where(ProductVectorIndex.datasheet_url.is_not(None))
            .order_by(ProductVectorIndex.id.asc())
        )
        rows = self._session.execute(stmt).all()
        output: dict[str, DatasheetMetadataInsertData] = {}
        for raw_url, product_type, supplier, product_name in rows:
            normalized = self._normalize_datasheet_url(raw_url)
            if not normalized:
                continue
            candidate = DatasheetMetadataInsertData(
                datasheet_url=str(raw_url or "").strip(),
                product_type=str(product_type or "").strip() or None,
                supplier=str(supplier or "").strip() or None,
                product_name=str(product_name or "").strip() or None,
                source_kind="vector_index",
            )
            existing = output.get(normalized)
            if existing is None:
                output[normalized] = candidate
                continue
            output[normalized] = DatasheetMetadataInsertData(
                datasheet_url=existing.datasheet_url or candidate.datasheet_url,
                product_type=existing.product_type or candidate.product_type,
                supplier=existing.supplier or candidate.supplier,
                product_name=(
                    candidate.product_name
                    if (candidate.product_name and len(candidate.product_name) > len(existing.product_name or ""))
                    else existing.product_name
                ),
                model_hint=existing.model_hint or candidate.model_hint,
                source_kind=existing.source_kind or candidate.source_kind,
                content_hash=existing.content_hash or candidate.content_hash,
            )
        return list(output.values())

    def list_datasheet_metadata_items(self) -> list[DatasheetMetadataInsertData]:
        # Đọc trực tiếp từ bảng metadata đã persist.
        stmt = (
            select(
                DatasheetMetadata.datasheet_url,
                DatasheetMetadata.product_type,
                DatasheetMetadata.supplier,
                DatasheetMetadata.product_name,
                DatasheetMetadata.model_hint,
                DatasheetMetadata.source_kind,
                DatasheetMetadata.content_hash,
            )
            .order_by(DatasheetMetadata.id.asc())
        )
        rows = self._session.execute(stmt).all()
        output: list[DatasheetMetadataInsertData] = []
        for datasheet_url, product_type, supplier, product_name, model_hint, source_kind, content_hash in rows:
            raw_url = str(datasheet_url or "").strip()
            if not raw_url:
                continue
            output.append(
                DatasheetMetadataInsertData(
                    datasheet_url=raw_url,
                    product_type=str(product_type or "").strip() or None,
                    supplier=str(supplier or "").strip() or None,
                    product_name=str(product_name or "").strip() or None,
                    model_hint=str(model_hint or "").strip() or None,
                    source_kind=str(source_kind or "").strip() or None,
                    content_hash=str(content_hash or "").strip() or None,
                )
            )
        return output

    def get_datasheet_content_map(self, urls: list[str], max_chars: int = 600) -> dict[str, str]:
        # Content preview ngắn gọn lấy từ `product_vector_index`.
        # Mục tiêu là đủ để rerank, không phải full raw text.
        normalized_targets = {
            normalized
            for value in urls
            if (normalized := self._normalize_datasheet_url(value))
        }
        if not normalized_targets:
            return {}

        normalized_column = func.lower(func.rtrim(func.trim(ProductVectorIndex.datasheet_url), "/"))
        output: dict[str, str] = {}
        for batch in self._iter_query_batches(normalized_targets):
            stmt = (
                select(ProductVectorIndex.datasheet_url, ProductVectorIndex.content)
                .where(ProductVectorIndex.datasheet_url.is_not(None))
                .where(normalized_column.in_(batch))
            )
            rows = self._execute_all_with_retry(stmt)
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

    def get_datasheet_raw_text_map(self, urls: list[str], max_chars: int = 12000) -> dict[str, str]:
        # Raw text cache là nguồn đầy đủ hơn content preview,
        # thường dùng cho backfill, rerank sâu và parse structured specs.
        normalized_targets = {
            normalized
            for value in urls
            if (normalized := self._normalize_datasheet_url(value))
        }
        if not normalized_targets:
            return {}

        output: dict[str, str] = {}
        for batch in self._iter_query_batches(normalized_targets):
            stmt = (
                select(
                    DatasheetTextCache.normalized_url,
                    DatasheetTextCache.raw_text,
                )
                .where(DatasheetTextCache.normalized_url.in_(batch))
            )

            rows = self._execute_all_with_retry(stmt)
            for normalized_url, raw_text in rows:
                normalized = self._normalize_datasheet_url(normalized_url)
                if normalized not in normalized_targets:
                    continue
                text = str(raw_text or "").strip()
                if not text:
                    continue
                if max_chars > 0 and len(text) > max_chars:
                    text = text[:max_chars]
                existing = output.get(normalized)
                if existing is None or len(text) > len(existing):
                    output[normalized] = text
        return output

    def get_datasheet_metadata_map(self, urls: list[str]) -> dict[str, dict[str, str]]:
        # Ưu tiên đọc metadata từ bảng chuyên dụng; nếu thiếu thì fallback sang vector index.
        normalized_targets = {
            normalized
            for value in urls
            if (normalized := self._normalize_datasheet_url(value))
        }
        if not normalized_targets:
            return {}

        output: dict[str, dict[str, str]] = {}

        for batch in self._iter_query_batches(normalized_targets):
            metadata_stmt = (
                select(
                    DatasheetMetadata.normalized_url,
                    DatasheetMetadata.product_name,
                    DatasheetMetadata.supplier,
                )
                .where(DatasheetMetadata.normalized_url.in_(batch))
            )
            metadata_rows = self._execute_all_with_retry(metadata_stmt)
            for normalized_url, product_name, supplier in metadata_rows:
                normalized = self._normalize_datasheet_url(normalized_url)
                if normalized not in normalized_targets:
                    continue
                output[normalized] = {
                    "product_name": str(product_name or "").strip(),
                    "supplier": str(supplier or "").strip(),
                }

        remaining_targets = [value for value in normalized_targets if value not in output]
        if not remaining_targets:
            return output

        normalized_column = func.lower(func.rtrim(func.trim(ProductVectorIndex.datasheet_url), "/"))
        remaining_target_set = set(remaining_targets)
        for batch in self._iter_query_batches(remaining_targets):
            stmt = (
                select(
                    ProductVectorIndex.datasheet_url,
                    ProductVectorIndex.product_name,
                    ProductVectorIndex.supplier,
                )
                .where(ProductVectorIndex.datasheet_url.is_not(None))
                .where(normalized_column.in_(batch))
            )

            rows = self._execute_all_with_retry(stmt)
            for raw_url, product_name, supplier in rows:
                normalized = self._normalize_datasheet_url(raw_url)
                if normalized not in remaining_target_set:
                    continue

                candidate_name = str(product_name or "").strip()
                candidate_supplier = str(supplier or "").strip()
                existing = output.get(normalized)
                if existing is None:
                    output[normalized] = {
                        "product_name": candidate_name,
                        "supplier": candidate_supplier,
                    }
                    continue

                if candidate_name and len(candidate_name) > len(existing.get("product_name", "")):
                    existing["product_name"] = candidate_name
                if candidate_supplier and not existing.get("supplier"):
                    existing["supplier"] = candidate_supplier

        return output

    def get_datasheet_structured_spec_map(self, urls: list[str]) -> dict[str, list[dict[str, str]]]:
        from src.services.datasheet_structured_specs import deserialize_structured_datasheet_specs

        # Structured specs là bản parse có cấu trúc từ raw text,
        # giúp UI và relevance scorer đọc spec chính xác hơn.
        normalized_targets = {
            normalized
            for value in urls
            if (normalized := self._normalize_datasheet_url(value))
        }
        if not normalized_targets:
            return {}

        output: dict[str, list[dict[str, str]]] = {}
        for batch in self._iter_query_batches(normalized_targets):
            stmt = (
                select(
                    DatasheetStructuredSpec.normalized_url,
                    DatasheetStructuredSpec.specs_json,
                )
                .where(DatasheetStructuredSpec.normalized_url.in_(batch))
            )
            rows = self._execute_all_with_retry(stmt)
            for normalized_url, specs_json in rows:
                normalized = self._normalize_datasheet_url(normalized_url)
                if normalized not in normalized_targets:
                    continue
                specs = deserialize_structured_datasheet_specs(specs_json)
                if specs:
                    output[normalized] = specs
        return output

    def get_datasheet_normalized_spec_map(self, urls: list[str]) -> dict[str, list[dict[str, str]]]:
        from src.services.datasheet_normalized_specs import deserialize_normalized_datasheet_specs

        # Normalized specs là lớp chuẩn hóa sâu hơn structured specs,
        # thường dùng khi cần so khớp theo field thay vì chỉ theo text tự do.
        normalized_targets = {
            normalized
            for value in urls
            if (normalized := self._normalize_datasheet_url(value))
        }
        if not normalized_targets:
            return {}

        output: dict[str, list[dict[str, str]]] = {}
        for batch in self._iter_query_batches(normalized_targets):
            stmt = (
                select(
                    DatasheetNormalizedSpec.normalized_url,
                    DatasheetNormalizedSpec.specs_json,
                )
                .where(DatasheetNormalizedSpec.normalized_url.in_(batch))
            )
            rows = self._execute_all_with_retry(stmt)
            for normalized_url, specs_json in rows:
                normalized = self._normalize_datasheet_url(normalized_url)
                if normalized not in normalized_targets:
                    continue
                specs = deserialize_normalized_datasheet_specs(specs_json)
                if specs:
                    output[normalized] = specs
        return output

    def upsert_datasheet_metadata(self, items: list[DatasheetMetadataInsertData]) -> int:
        if not items:
            return 0

        # Upsert theo normalized URL để nhiều biến thể cùng một link không sinh duplicate row.
        deduped: dict[str, DatasheetMetadataInsertData] = {}
        for item in items:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            if not normalized_url:
                continue
            raw_url = str(item.datasheet_url or "").strip()
            if not raw_url:
                continue
            product_type = str(item.product_type or "").strip() or None
            supplier = str(item.supplier or "").strip() or None
            product_name = str(item.product_name or "").strip() or None
            model_hint = str(item.model_hint or "").strip() or None
            source_kind = str(item.source_kind or "").strip() or None
            content_hash = str(item.content_hash or "").strip() or None
            existing = deduped.get(normalized_url)
            if existing is None:
                deduped[normalized_url] = DatasheetMetadataInsertData(
                    datasheet_url=raw_url,
                    product_type=product_type,
                    supplier=supplier,
                    product_name=product_name,
                    model_hint=model_hint,
                    source_kind=source_kind,
                    content_hash=content_hash,
                )
                continue
            deduped[normalized_url] = DatasheetMetadataInsertData(
                datasheet_url=existing.datasheet_url or raw_url,
                product_type=existing.product_type or product_type,
                supplier=existing.supplier or supplier,
                product_name=(
                    product_name
                    if (product_name and len(product_name) > len(existing.product_name or ""))
                    else existing.product_name
                ),
                model_hint=existing.model_hint or model_hint,
                source_kind=existing.source_kind or source_kind,
                content_hash=existing.content_hash or content_hash,
            )

        if not deduped:
            return 0

        for normalized_url, item in deduped.items():
            row = self._session.execute(
                select(DatasheetMetadata).where(DatasheetMetadata.normalized_url == normalized_url)
            ).scalar_one_or_none()
            if row is None:
                row = DatasheetMetadata(
                    normalized_url=normalized_url,
                    datasheet_url=item.datasheet_url,
                    product_type=item.product_type,
                    supplier=item.supplier,
                    product_name=item.product_name,
                    model_hint=item.model_hint,
                    source_kind=item.source_kind,
                    content_hash=item.content_hash,
                )
                self._session.add(row)
            else:
                row.datasheet_url = item.datasheet_url
                row.product_type = item.product_type or row.product_type
                row.supplier = item.supplier or row.supplier
                if item.product_name and len(item.product_name) > len(row.product_name or ""):
                    row.product_name = item.product_name
                row.model_hint = item.model_hint or row.model_hint
                row.source_kind = item.source_kind or row.source_kind
                row.content_hash = item.content_hash or row.content_hash

        try:
            self._session.commit()
            return len(deduped)
        except IntegrityError:
            self._session.rollback()
            return 0

    def upsert_datasheet_structured_specs(self, items: list[DatasheetStructuredSpecInsertData]) -> int:
        if not items:
            return 0

        # Mỗi normalized URL chỉ giữ 1 snapshot structured specs mới nhất.
        deduped: dict[str, DatasheetStructuredSpecInsertData] = {}
        for item in items:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            raw_url = str(item.datasheet_url or "").strip()
            specs_json = str(item.specs_json or "").strip()
            if not normalized_url or not raw_url or not specs_json:
                continue
            deduped[normalized_url] = DatasheetStructuredSpecInsertData(
                datasheet_url=raw_url,
                specs_json=specs_json,
                product_type=str(item.product_type or "").strip() or None,
                entry_count=max(0, int(item.entry_count or 0)),
                source_kind=str(item.source_kind or "").strip() or None,
                content_hash=str(item.content_hash or "").strip() or None,
            )

        if not deduped:
            return 0

        for normalized_url, item in deduped.items():
            row = self._session.execute(
                select(DatasheetStructuredSpec).where(DatasheetStructuredSpec.normalized_url == normalized_url)
            ).scalar_one_or_none()
            if row is None:
                row = DatasheetStructuredSpec(
                    normalized_url=normalized_url,
                    datasheet_url=item.datasheet_url,
                    product_type=item.product_type,
                    entry_count=item.entry_count,
                    specs_json=item.specs_json,
                    source_kind=item.source_kind,
                    content_hash=item.content_hash,
                )
                self._session.add(row)
            else:
                row.datasheet_url = item.datasheet_url
                row.product_type = item.product_type or row.product_type
                row.entry_count = item.entry_count
                row.specs_json = item.specs_json
                row.source_kind = item.source_kind or row.source_kind
                row.content_hash = item.content_hash or row.content_hash

        try:
            self._session.commit()
            return len(deduped)
        except IntegrityError:
            self._session.rollback()
            return 0

    def upsert_datasheet_normalized_specs(self, items: list[DatasheetNormalizedSpecInsertData]) -> int:
        if not items:
            return 0

        # Tương tự structured specs nhưng cho lớp spec đã normalize sâu hơn.
        deduped: dict[str, DatasheetNormalizedSpecInsertData] = {}
        for item in items:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            raw_url = str(item.datasheet_url or "").strip()
            specs_json = str(item.specs_json or "").strip()
            if not normalized_url or not raw_url or not specs_json:
                continue
            deduped[normalized_url] = DatasheetNormalizedSpecInsertData(
                datasheet_url=raw_url,
                specs_json=specs_json,
                product_type=str(item.product_type or "").strip() or None,
                entry_count=max(0, int(item.entry_count or 0)),
                source_kind=str(item.source_kind or "").strip() or None,
                content_hash=str(item.content_hash or "").strip() or None,
            )

        if not deduped:
            return 0

        for normalized_url, item in deduped.items():
            row = self._session.execute(
                select(DatasheetNormalizedSpec).where(DatasheetNormalizedSpec.normalized_url == normalized_url)
            ).scalar_one_or_none()
            if row is None:
                row = DatasheetNormalizedSpec(
                    normalized_url=normalized_url,
                    datasheet_url=item.datasheet_url,
                    product_type=item.product_type,
                    entry_count=item.entry_count,
                    specs_json=item.specs_json,
                    source_kind=item.source_kind,
                    content_hash=item.content_hash,
                )
                self._session.add(row)
            else:
                row.datasheet_url = item.datasheet_url
                row.product_type = item.product_type or row.product_type
                row.entry_count = item.entry_count
                row.specs_json = item.specs_json
                row.source_kind = item.source_kind or row.source_kind
                row.content_hash = item.content_hash or row.content_hash

        try:
            self._session.commit()
            return len(deduped)
        except IntegrityError:
            self._session.rollback()
            return 0

    def replace_tbmt_normalized_specs(self, *, ma_tbmt: str, items: list[TbmtNormalizedSpecInsertData]) -> int:
        # Với normalized specs của TBMT, repository chọn chiến lược replace toàn bộ theo `ma_tbmt`
        # để trạng thái DB phản ánh đúng snapshot mới nhất sau mỗi lần parse.
        normalized_ma_tbmt = str(ma_tbmt or "").strip()
        if not normalized_ma_tbmt:
            return 0

        deduped: dict[str, TbmtNormalizedSpecInsertData] = {}
        for item in items:
            normalized_key = self._normalize_tbmt_spec_key(
                item.ma_tbmt or normalized_ma_tbmt,
                item.device_index,
            )
            specs_json = str(item.specs_json or "").strip()
            if not normalized_key or not specs_json:
                continue
            deduped[normalized_key] = TbmtNormalizedSpecInsertData(
                ma_tbmt=normalized_ma_tbmt,
                device_index=max(1, int(item.device_index or 0)),
                specs_json=specs_json,
                device_label=str(item.device_label or "").strip() or None,
                product_type=str(item.product_type or "").strip() or None,
                technical_spec_text=str(item.technical_spec_text or "").strip() or None,
                entry_count=max(0, int(item.entry_count or 0)),
                source_kind=str(item.source_kind or "").strip() or None,
                content_hash=str(item.content_hash or "").strip() or None,
            )

        existing_rows = self._execute_scalars_all_with_retry(
            select(TbmtNormalizedSpec).where(TbmtNormalizedSpec.ma_tbmt == normalized_ma_tbmt)
        )
        existing_by_key = {row.normalized_key: row for row in existing_rows}
        keep_keys = set(deduped)

        for row in existing_rows:
            if row.normalized_key not in keep_keys:
                self._session.delete(row)

        for normalized_key, item in deduped.items():
            row = existing_by_key.get(normalized_key)
            if row is None:
                row = TbmtNormalizedSpec(
                    normalized_key=normalized_key,
                    ma_tbmt=normalized_ma_tbmt,
                    device_index=item.device_index,
                    device_label=item.device_label,
                    product_type=item.product_type,
                    technical_spec_text=item.technical_spec_text,
                    entry_count=item.entry_count,
                    specs_json=item.specs_json,
                    source_kind=item.source_kind,
                    content_hash=item.content_hash,
                )
                self._session.add(row)
            else:
                row.device_index = item.device_index
                row.device_label = item.device_label
                row.product_type = item.product_type
                row.technical_spec_text = item.technical_spec_text
                row.entry_count = item.entry_count
                row.specs_json = item.specs_json
                row.source_kind = item.source_kind or row.source_kind
                row.content_hash = item.content_hash or row.content_hash

        try:
            self._session.commit()
            return len(deduped)
        except IntegrityError:
            self._session.rollback()
            return 0

    def upsert_product_vectors(self, items: list[ProductVectorInsertData]) -> int:
        if not items:
            return 0

        # Vector rows dùng `vector_key` làm identity chính.
        # Nếu cùng key xuất hiện nhiều lần trong một batch, item cuối cùng sẽ thắng.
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

    def upsert_datasheet_text_cache(self, items: list[DatasheetTextCacheInsertData]) -> int:
        if not items:
            return 0

        # Raw text cache được dedupe theo normalized URL để tránh tải/lưu trùng cùng một datasheet.
        deduped: dict[str, DatasheetTextCacheInsertData] = {}
        for item in items:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            raw_text = str(item.raw_text or "").strip()
            if not normalized_url or not raw_text:
                continue
            deduped[normalized_url] = DatasheetTextCacheInsertData(
                datasheet_url=item.datasheet_url,
                raw_text=raw_text,
            )
        if not deduped:
            return 0

        for normalized_url, item in deduped.items():
            row = self._session.execute(
                select(DatasheetTextCache).where(DatasheetTextCache.normalized_url == normalized_url)
            ).scalar_one_or_none()
            if row is None:
                row = DatasheetTextCache(
                    normalized_url=normalized_url,
                    datasheet_url=item.datasheet_url.strip(),
                    raw_text=item.raw_text,
                )
                self._session.add(row)
            else:
                row.datasheet_url = item.datasheet_url.strip()
                row.raw_text = item.raw_text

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

        # Đây là bước search vector "thô":
        # lọc theo product_type/supplier trước, sau đó mới tính cosine similarity ở Python.
        stmt = select(ProductVectorIndex)
        normalized_product_type = (product_type or "").strip()
        if normalized_product_type:
            scoped_product_types = self._expand_product_type_scope(normalized_product_type)
            if len(scoped_product_types) == 1:
                stmt = stmt.where(ProductVectorIndex.product_type == scoped_product_types[0])
            else:
                stmt = stmt.where(ProductVectorIndex.product_type.in_(scoped_product_types))

        normalized_supplier = (supplier or "").strip()
        if normalized_supplier:
            stmt = stmt.where(ProductVectorIndex.supplier.ilike(f"%{normalized_supplier}%"))

        rows = self._execute_scalars_all_with_retry(stmt)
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

    def search_product_vector_matches_by_keyword(
        self,
        *,
        keywords: list[str],
        product_type: str | None = None,
        supplier: str | None = None,
        top_k: int = 5,
    ) -> list[ProductVectorMatch]:
        normalized_keywords = [str(keyword or "").strip() for keyword in keywords if str(keyword or "").strip()]
        if not normalized_keywords:
            return []

        # Fallback search theo keyword khi không dùng embedding hoặc muốn tìm nhanh theo text.
        stmt = select(ProductVectorIndex)
        normalized_product_type = (product_type or "").strip()
        if normalized_product_type:
            scoped_product_types = self._expand_product_type_scope(normalized_product_type)
            if len(scoped_product_types) == 1:
                stmt = stmt.where(ProductVectorIndex.product_type == scoped_product_types[0])
            else:
                stmt = stmt.where(ProductVectorIndex.product_type.in_(scoped_product_types))

        normalized_supplier = (supplier or "").strip()
        if normalized_supplier:
            stmt = stmt.where(ProductVectorIndex.supplier.ilike(f"%{normalized_supplier}%"))

        keyword_clauses = []
        for keyword in normalized_keywords:
            like_pattern = f"%{keyword}%"
            keyword_clauses.extend(
                (
                    ProductVectorIndex.product_name.ilike(like_pattern),
                    ProductVectorIndex.content.ilike(like_pattern),
                    ProductVectorIndex.datasheet_url.ilike(like_pattern),
                )
            )
        if keyword_clauses:
            stmt = stmt.where(or_(*keyword_clauses))

        rows = self._execute_scalars_all_with_retry(stmt)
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
        # Một số product_type được mở rộng scope để retrieval linh hoạt hơn
        # giữa các nhóm gần nhau về nghiệp vụ.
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
        # Normalize tối giản: trim + bỏ slash cuối + lowercase.
        # Đây là nền tảng cho gần như mọi thao tác dedupe trong repository.
        candidate = (value or "").strip()
        if not candidate:
            return ""
        return candidate.rstrip("/").lower()

    @staticmethod
    def _iter_query_batches(
        values: list[str] | set[str] | tuple[str, ...],
        *,
        batch_size: int = 900,
    ):
        # Chia nhỏ tập giá trị để tránh query `IN (...)` quá dài.
        ordered = list(dict.fromkeys(values))
        if not ordered:
            return
        size = max(1, int(batch_size))
        for offset in range(0, len(ordered), size):
            yield ordered[offset : offset + size]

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
        # Query chính cho web UI:
        # vừa trả danh sách record theo page, vừa trả tổng số item để phân trang.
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
