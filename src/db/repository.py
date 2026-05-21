from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Mapping, Sequence

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from src.db.models import (
    DatasheetMetadata,
    DatasheetNormalizedSpec,
    DatasheetPdfExport,
    DatasheetSpecOverride,
    DatasheetSpecOverrideEvent,
    RequirementSearchAudit,
    RequirementSearchAuditBlock,
    RequirementSearchAuditCandidate,
    RequirementSearchAuditParserLabel,
    RequirementSearchAuditRelevantCandidate,
    DatasheetStructuredSpec,
    DatasheetTextCache,
    ProductVectorIndex,
    TbmtHardware,
    TbmtNormalizedSpec,
)
from src.services.datasheet_url_utils import normalize_datasheet_url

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
    product_subtype: str | None = None
    supplier: str | None = None
    product_name: str | None = None
    model_hint: str | None = None
    capabilities: tuple[str, ...] = ()
    secondary_product_types: tuple[str, ...] = ()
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
class RequirementSearchAuditInsertData:
    request_id: str
    file_name: str
    file_type: str | None = None
    file_size_bytes: int = 0
    raw_text: str | None = None
    technical_spec_text: str | None = None
    display_technical_spec_text: str | None = None
    product_type: str | None = None
    requested_product_type: str | None = None
    supplier: str | None = None
    min_score: float = 0.0
    top_k: int = 0
    parse_confidence: float = 0.0
    total_devices: int = 0
    total_items: int = 0


@dataclass(frozen=True)
class RequirementSearchAuditBlockInsertData:
    request_id: str
    block_index: int
    device_name: str | None = None
    product_type: str | None = None
    technical_spec_text: str | None = None
    display_technical_spec_text: str | None = None
    matched_candidate_count: int = 0
    normalized_specs_json: str = "[]"
    requirement_schema_json: str = "{}"


@dataclass(frozen=True)
class RequirementSearchAuditCandidateInsertData:
    request_id: str
    block_index: int
    rank: int
    datasheet_url: str | None = None
    product_type: str | None = None
    supplier: str | None = None
    product_name: str | None = None
    vector_key: str | None = None
    source: str | None = None
    score: float = 0.0
    passed: bool = False
    matched_constraints: int = 0
    missing_constraints: int = 0
    mismatched_constraints: int = 0
    exclusion_violations: int = 0
    soft_score: float = 0.0
    retrieval_spec_text: str | None = None
    match_json: str = "{}"


@dataclass(frozen=True)
class RequirementSearchRelevantCandidateInsertData:
    request_id: str
    block_index: int
    datasheet_url: str


@dataclass(frozen=True)
class DatasheetSpecOverrideInsertData:
    datasheet_url: str
    field_name: str
    display_label: str | None = None
    value: str | None = None
    normalized_value: str | None = None
    unit: str | None = None
    value_kind: str | None = None
    comparator: str | None = None
    source_label: str | None = None
    source_text: str | None = None
    old_value: str | None = None
    old_normalized_value: str | None = None
    note: str | None = None
    is_deleted: bool = False
    revision: int = 1
    source_kind: str | None = None
    confidence: float | None = None
    page_number: int | None = None
    text_anchor: str | None = None
    rects_json: str | None = None


@dataclass(frozen=True)
class DatasheetSpecOverrideRecord:
    id: int
    normalized_url: str
    datasheet_url: str
    field_name: str
    display_label: str | None
    value: str | None
    normalized_value: str | None
    unit: str | None
    value_kind: str | None
    comparator: str | None
    source_label: str | None
    source_text: str | None
    old_value: str | None
    old_normalized_value: str | None
    note: str | None
    is_deleted: bool
    revision: int
    source_kind: str | None
    confidence: float | None
    page_number: int | None
    text_anchor: str | None
    rects_json: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class DatasheetSpecOverrideEventInsertData:
    datasheet_url: str
    field_name: str
    action: str
    revision: int
    previous_payload_json: str | None = None
    new_payload_json: str | None = None
    source_kind: str | None = None
    confidence: float | None = None
    actor: str | None = None
    request_id: str | None = None


@dataclass(frozen=True)
class DatasheetSpecOverrideEventRecord:
    id: int
    normalized_url: str
    datasheet_url: str
    field_name: str
    action: str
    revision: int
    previous_payload_json: str | None
    new_payload_json: str | None
    source_kind: str | None
    confidence: float | None
    actor: str | None
    request_id: str | None
    created_at: datetime


@dataclass(frozen=True)
class DatasheetPdfExportInsertData:
    datasheet_url: str
    override_revision: int
    exported_file_name: str
    source_pdf_url: str | None = None
    source_pdf_hash: str | None = None
    exported_file_path: str | None = None
    pdf_bytes: bytes | None = None
    pdf_size_bytes: int | None = None
    pdf_mime_type: str | None = None
    patch_manifest_json: str | None = None
    filename_mutation_strategy: str | None = None


@dataclass(frozen=True)
class DatasheetPdfExportRecord:
    id: int
    normalized_url: str
    datasheet_url: str
    source_pdf_url: str | None
    source_pdf_hash: str | None
    override_revision: int
    exported_file_name: str
    exported_file_path: str | None
    pdf_size_bytes: int | None
    pdf_mime_type: str | None
    patch_manifest_json: str | None
    filename_mutation_strategy: str | None
    created_at: datetime


@dataclass(frozen=True)
class DatasheetPdfExportBlobRecord(DatasheetPdfExportRecord):
    pdf_bytes: bytes | None = None


@dataclass(frozen=True)
class RequirementSearchParserLabelInsertData:
    request_id: str
    block_index: int
    constraint_index: int
    expected_classification: str
    field_name: str | None = None
    predicted_classification: str | None = None
    note: str | None = None
    constraint_payload_json: str | None = None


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
    def __init__(self, session: Session, *, settings: Any | None = None, logger: Any | None = None) -> None:
        self._session = session
        self._settings = settings
        self._logger = logger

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

    @staticmethod
    def _normalize_requirement_search_request_id(request_id: str | None) -> str:
        return str(request_id or "").strip()

    @staticmethod
    def _decode_json_payload(payload: str | None, *, default):
        raw = str(payload or "").strip()
        if not raw:
            return default
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return default

    @staticmethod
    def _normalize_string_sequence(values: Sequence[str] | None) -> tuple[str, ...]:
        output: list[str] = []
        for value in values or ():
            cleaned = str(value or "").strip()
            if cleaned and cleaned not in output:
                output.append(cleaned)
        return tuple(output)

    @classmethod
    def _decode_string_sequence_payload(cls, payload: str | None) -> tuple[str, ...]:
        decoded = cls._decode_json_payload(payload, default=[])
        if not isinstance(decoded, list):
            return ()
        return cls._normalize_string_sequence(
            [value for value in decoded if isinstance(value, str)]
        )

    @classmethod
    def _encode_string_sequence_payload(cls, values: Sequence[str] | None) -> str | None:
        normalized = cls._normalize_string_sequence(values)
        if not normalized:
            return None
        return json.dumps(list(normalized), ensure_ascii=True)

    @staticmethod
    def _normalize_requirement_constraint_classification(
        value: str | None,
        *,
        allow_ignore: bool = False,
    ) -> str:
        normalized = re.sub(r"[\s-]+", "_", str(value or "").strip().lower())
        aliases = {
            "must": "must_have",
            "must_have": "must_have",
            "hard": "must_have",
            "required": "must_have",
            "required_constraint": "must_have",
            "should": "should_have",
            "should_have": "should_have",
            "soft": "should_have",
            "soft_preference": "should_have",
            "preferred": "should_have",
            "preference": "should_have",
            "exclude": "exclusions",
            "exclusion": "exclusions",
            "exclusions": "exclusions",
            "forbidden": "exclusions",
        }
        if allow_ignore:
            aliases.update(
                {
                    "ignore": "ignore",
                    "ignored": "ignore",
                    "drop": "ignore",
                    "skip": "ignore",
                    "false_positive": "ignore",
                    "not_a_constraint": "ignore",
                }
            )
        candidate = aliases.get(normalized, normalized)
        allowed = {"must_have", "should_have", "exclusions"}
        if allow_ignore:
            allowed.add("ignore")
        return candidate if candidate in allowed else ""

    @staticmethod
    def _extract_requirement_schema_constraints(schema_payload: Mapping[str, object] | object) -> list[dict[str, object]]:
        if not isinstance(schema_payload, Mapping):
            return []

        buckets = {
            "must_have": list(schema_payload.get("must_have") or []),
            "should_have": list(schema_payload.get("should_have") or []),
            "exclusions": list(schema_payload.get("exclusions") or []),
        }
        metadata = schema_payload.get("metadata") if isinstance(schema_payload.get("metadata"), Mapping) else {}
        classification_details = list(metadata.get("constraint_classification") or []) if isinstance(metadata, Mapping) else []
        bucket_offsets = {key: 0 for key in buckets}
        constraints: list[dict[str, object]] = []

        for detail in classification_details:
            if not isinstance(detail, Mapping):
                continue
            classification = TbmtHardwareRepository._normalize_requirement_constraint_classification(
                str(detail.get("classification") or ""),
            )
            if classification not in buckets:
                continue
            bucket = buckets[classification]
            offset = bucket_offsets[classification]
            payload = bucket[offset] if offset < len(bucket) and isinstance(bucket[offset], Mapping) else {}
            bucket_offsets[classification] = offset + 1
            constraints.append(
                {
                    "constraint_index": len(constraints) + 1,
                    "field_name": str(detail.get("field") or payload.get("field") or "").strip(),
                    "predicted_classification": classification,
                    "context_lines": list(detail.get("context_lines") or []),
                    "constraint_payload": dict(payload) if isinstance(payload, Mapping) else {},
                }
            )

        for classification in ("must_have", "should_have", "exclusions"):
            bucket = buckets[classification]
            offset = bucket_offsets[classification]
            while offset < len(bucket):
                payload = bucket[offset]
                offset += 1
                constraints.append(
                    {
                        "constraint_index": len(constraints) + 1,
                        "field_name": (
                            str(payload.get("field") or "").strip() if isinstance(payload, Mapping) else ""
                        ),
                        "predicted_classification": classification,
                        "context_lines": [],
                        "constraint_payload": dict(payload) if isinstance(payload, Mapping) else {},
                    }
                )
            bucket_offsets[classification] = offset

        return constraints

    def exists_ma_tbmt(self, ma_tbmt: str) -> bool:
        stmt = select(TbmtHardware.id).where(TbmtHardware.ma_tbmt == ma_tbmt)
        return self._session.execute(stmt).first() is not None

    def insert_record(self, item: TbmtInsertData, *, commit: bool = True) -> bool:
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
        if commit:
            try:
                self._session.commit()
                return True
            except IntegrityError:
                self._session.rollback()
                return False
        self._session.flush()
        return True

    def upsert_record_by_ma_tbmt(self, item: TbmtInsertData, *, commit: bool = True) -> str:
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

        if commit:
            try:
                self._session.commit()
                return action
            except IntegrityError:
                self._session.rollback()
                return "failed"
        self._session.flush()
        return action

    def close(self) -> None:
        self._session.close()

    def begin(self):
        return self._session.begin()

    def replace_requirement_search_audit(
        self,
        *,
        run: RequirementSearchAuditInsertData,
        blocks: list[RequirementSearchAuditBlockInsertData],
        candidates: list[RequirementSearchAuditCandidateInsertData],
        commit: bool = True,
    ) -> dict[str, int]:
        request_id = self._normalize_requirement_search_request_id(run.request_id)
        file_name = str(run.file_name or "").strip()
        if not request_id or not file_name:
            return {"runs": 0, "blocks": 0, "candidates": 0}

        row = self._session.execute(
            select(RequirementSearchAudit).where(RequirementSearchAudit.request_id == request_id)
        ).scalar_one_or_none()
        if row is None:
            row = RequirementSearchAudit(
                request_id=request_id,
                file_name=file_name,
                file_type=str(run.file_type or "").strip() or None,
                file_size_bytes=max(0, int(run.file_size_bytes or 0)),
                raw_text=str(run.raw_text or "").strip() or None,
                technical_spec_text=str(run.technical_spec_text or "").strip() or None,
                display_technical_spec_text=str(run.display_technical_spec_text or "").strip() or None,
                product_type=str(run.product_type or "").strip() or None,
                requested_product_type=str(run.requested_product_type or "").strip() or None,
                supplier=str(run.supplier or "").strip() or None,
                min_score=float(run.min_score or 0.0),
                top_k=max(0, int(run.top_k or 0)),
                parse_confidence=max(0.0, float(run.parse_confidence or 0.0)),
                total_devices=max(0, int(run.total_devices or 0)),
                total_items=max(0, int(run.total_items or 0)),
            )
            self._session.add(row)
        else:
            row.file_name = file_name
            row.file_type = str(run.file_type or "").strip() or None
            row.file_size_bytes = max(0, int(run.file_size_bytes or 0))
            row.raw_text = str(run.raw_text or "").strip() or None
            row.technical_spec_text = str(run.technical_spec_text or "").strip() or None
            row.display_technical_spec_text = str(run.display_technical_spec_text or "").strip() or None
            row.product_type = str(run.product_type or "").strip() or None
            row.requested_product_type = str(run.requested_product_type or "").strip() or None
            row.supplier = str(run.supplier or "").strip() or None
            row.min_score = float(run.min_score or 0.0)
            row.top_k = max(0, int(run.top_k or 0))
            row.parse_confidence = max(0.0, float(run.parse_confidence or 0.0))
            row.total_devices = max(0, int(run.total_devices or 0))
            row.total_items = max(0, int(run.total_items or 0))

        existing_blocks = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditBlock).where(RequirementSearchAuditBlock.request_id == request_id)
        )
        for block_row in existing_blocks:
            self._session.delete(block_row)

        existing_candidates = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditCandidate).where(RequirementSearchAuditCandidate.request_id == request_id)
        )
        for candidate_row in existing_candidates:
            self._session.delete(candidate_row)

        existing_parser_labels = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditParserLabel).where(RequirementSearchAuditParserLabel.request_id == request_id)
        )
        for label_row in existing_parser_labels:
            self._session.delete(label_row)

        deduped_blocks: dict[int, RequirementSearchAuditBlockInsertData] = {}
        for item in blocks:
            if self._normalize_requirement_search_request_id(item.request_id) != request_id:
                continue
            try:
                block_index = int(item.block_index or 0)
            except (TypeError, ValueError):
                continue
            if block_index <= 0:
                continue
            deduped_blocks[block_index] = RequirementSearchAuditBlockInsertData(
                request_id=request_id,
                block_index=block_index,
                device_name=str(item.device_name or "").strip() or None,
                product_type=str(item.product_type or "").strip() or None,
                technical_spec_text=str(item.technical_spec_text or "").strip() or None,
                display_technical_spec_text=str(item.display_technical_spec_text or "").strip() or None,
                matched_candidate_count=max(0, int(item.matched_candidate_count or 0)),
                normalized_specs_json=str(item.normalized_specs_json or "").strip() or "[]",
                requirement_schema_json=str(item.requirement_schema_json or "").strip() or "{}",
            )

        for item in deduped_blocks.values():
            self._session.add(
                RequirementSearchAuditBlock(
                    request_id=request_id,
                    block_index=item.block_index,
                    device_name=item.device_name,
                    product_type=item.product_type,
                    technical_spec_text=item.technical_spec_text,
                    display_technical_spec_text=item.display_technical_spec_text,
                    matched_candidate_count=item.matched_candidate_count,
                    normalized_specs_json=item.normalized_specs_json,
                    requirement_schema_json=item.requirement_schema_json,
                )
            )

        deduped_candidates: dict[tuple[int, int, str, str], RequirementSearchAuditCandidateInsertData] = {}
        for item in candidates:
            if self._normalize_requirement_search_request_id(item.request_id) != request_id:
                continue
            try:
                block_index = int(item.block_index or 0)
                rank = int(item.rank or 0)
            except (TypeError, ValueError):
                continue
            if block_index <= 0 or rank <= 0:
                continue
            datasheet_url = str(item.datasheet_url or "").strip()
            vector_key = str(item.vector_key or "").strip()
            dedupe_key = (block_index, rank, datasheet_url.lower(), vector_key)
            deduped_candidates[dedupe_key] = RequirementSearchAuditCandidateInsertData(
                request_id=request_id,
                block_index=block_index,
                rank=rank,
                datasheet_url=datasheet_url or None,
                product_type=str(item.product_type or "").strip() or None,
                supplier=str(item.supplier or "").strip() or None,
                product_name=str(item.product_name or "").strip() or None,
                vector_key=vector_key or None,
                source=str(item.source or "").strip() or None,
                score=float(item.score or 0.0),
                passed=bool(item.passed),
                matched_constraints=max(0, int(item.matched_constraints or 0)),
                missing_constraints=max(0, int(item.missing_constraints or 0)),
                mismatched_constraints=max(0, int(item.mismatched_constraints or 0)),
                exclusion_violations=max(0, int(item.exclusion_violations or 0)),
                soft_score=float(item.soft_score or 0.0),
                retrieval_spec_text=str(item.retrieval_spec_text or "").strip() or None,
                match_json=str(item.match_json or "").strip() or "{}",
            )

        for item in deduped_candidates.values():
            self._session.add(
                RequirementSearchAuditCandidate(
                    request_id=request_id,
                    block_index=item.block_index,
                    rank=item.rank,
                    datasheet_url=item.datasheet_url,
                    product_type=item.product_type,
                    supplier=item.supplier,
                    product_name=item.product_name,
                    vector_key=item.vector_key,
                    source=item.source,
                    score=item.score,
                    passed=1 if item.passed else 0,
                    matched_constraints=item.matched_constraints,
                    missing_constraints=item.missing_constraints,
                    mismatched_constraints=item.mismatched_constraints,
                    exclusion_violations=item.exclusion_violations,
                    soft_score=item.soft_score,
                    retrieval_spec_text=item.retrieval_spec_text,
                    match_json=item.match_json,
                )
            )

        if commit:
            try:
                self._session.commit()
            except IntegrityError:
                self._session.rollback()
                return {"runs": 0, "blocks": 0, "candidates": 0}
        else:
            self._session.flush()

        return {
            "runs": 1,
            "blocks": len(deduped_blocks),
            "candidates": len(deduped_candidates),
        }

    def replace_requirement_search_relevant_candidates(
        self,
        *,
        request_id: str,
        block_index: int,
        items: list[RequirementSearchRelevantCandidateInsertData] | list[str],
        commit: bool = True,
    ) -> int:
        normalized_request_id = self._normalize_requirement_search_request_id(request_id)
        try:
            normalized_block_index = int(block_index or 0)
        except (TypeError, ValueError):
            normalized_block_index = 0
        if not normalized_request_id or normalized_block_index <= 0:
            return 0

        existing_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditRelevantCandidate).where(
                RequirementSearchAuditRelevantCandidate.request_id == normalized_request_id,
                RequirementSearchAuditRelevantCandidate.block_index == normalized_block_index,
            )
        )
        for row in existing_rows:
            self._session.delete(row)

        deduped: dict[str, RequirementSearchRelevantCandidateInsertData] = {}
        for item in items:
            if isinstance(item, str):
                candidate = RequirementSearchRelevantCandidateInsertData(
                    request_id=normalized_request_id,
                    block_index=normalized_block_index,
                    datasheet_url=item,
                )
            else:
                candidate = item
            normalized_url = self._normalize_datasheet_url(candidate.datasheet_url)
            raw_url = str(candidate.datasheet_url or "").strip()
            if (
                self._normalize_requirement_search_request_id(candidate.request_id) != normalized_request_id
                or int(candidate.block_index or 0) != normalized_block_index
                or not normalized_url
                or not raw_url
            ):
                continue
            deduped[normalized_url] = RequirementSearchRelevantCandidateInsertData(
                request_id=normalized_request_id,
                block_index=normalized_block_index,
                datasheet_url=raw_url,
            )

        for normalized_url, item in deduped.items():
            self._session.add(
                RequirementSearchAuditRelevantCandidate(
                    request_id=normalized_request_id,
                    block_index=normalized_block_index,
                    normalized_url=normalized_url,
                    datasheet_url=item.datasheet_url,
                )
            )

        if commit:
            try:
                self._session.commit()
            except IntegrityError:
                self._session.rollback()
                return 0
        else:
            self._session.flush()
        return len(deduped)

    def replace_requirement_search_parser_labels(
        self,
        *,
        request_id: str,
        block_index: int,
        items: list[RequirementSearchParserLabelInsertData],
        commit: bool = True,
    ) -> int:
        normalized_request_id = self._normalize_requirement_search_request_id(request_id)
        try:
            normalized_block_index = int(block_index or 0)
        except (TypeError, ValueError):
            normalized_block_index = 0
        if not normalized_request_id or normalized_block_index <= 0:
            return 0

        existing_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditParserLabel).where(
                RequirementSearchAuditParserLabel.request_id == normalized_request_id,
                RequirementSearchAuditParserLabel.block_index == normalized_block_index,
            )
        )
        for row in existing_rows:
            self._session.delete(row)

        block_row = self._session.execute(
            select(RequirementSearchAuditBlock).where(
                RequirementSearchAuditBlock.request_id == normalized_request_id,
                RequirementSearchAuditBlock.block_index == normalized_block_index,
            )
        ).scalar_one_or_none()
        block_constraints: dict[int, dict[str, object]] = {}
        if block_row is not None:
            schema_payload = self._decode_json_payload(block_row.requirement_schema_json, default={})
            block_constraints = {
                int(item.get("constraint_index") or 0): item
                for item in self._extract_requirement_schema_constraints(schema_payload)
                if int(item.get("constraint_index") or 0) > 0
            }

        deduped: dict[int, RequirementSearchParserLabelInsertData] = {}
        for item in items:
            candidate_request_id = self._normalize_requirement_search_request_id(item.request_id)
            try:
                candidate_block_index = int(item.block_index or 0)
                constraint_index = int(item.constraint_index or 0)
            except (TypeError, ValueError):
                continue
            if (
                candidate_request_id != normalized_request_id
                or candidate_block_index != normalized_block_index
                or constraint_index <= 0
            ):
                continue

            predicted = block_constraints.get(constraint_index, {})
            predicted_classification = self._normalize_requirement_constraint_classification(
                item.predicted_classification or str(predicted.get("predicted_classification") or ""),
            )
            expected_classification = self._normalize_requirement_constraint_classification(
                item.expected_classification,
                allow_ignore=True,
            )
            field_name = str(item.field_name or predicted.get("field_name") or "").strip()
            payload_json = str(item.constraint_payload_json or "").strip()
            if not payload_json:
                payload_json = json.dumps(
                    predicted.get("constraint_payload") or {},
                    ensure_ascii=True,
                    separators=(",", ":"),
                )
            if not predicted_classification or not expected_classification or not field_name:
                continue

            deduped[constraint_index] = RequirementSearchParserLabelInsertData(
                request_id=normalized_request_id,
                block_index=normalized_block_index,
                constraint_index=constraint_index,
                field_name=field_name,
                predicted_classification=predicted_classification,
                expected_classification=expected_classification,
                note=str(item.note or "").strip() or None,
                constraint_payload_json=payload_json,
            )

        for item in deduped.values():
            self._session.add(
                RequirementSearchAuditParserLabel(
                    request_id=normalized_request_id,
                    block_index=normalized_block_index,
                    constraint_index=item.constraint_index,
                    field_name=item.field_name or "",
                    predicted_classification=item.predicted_classification or "",
                    expected_classification=item.expected_classification,
                    is_correct=1 if item.predicted_classification == item.expected_classification else 0,
                    note=item.note,
                    constraint_payload_json=str(item.constraint_payload_json or "").strip() or "{}",
                )
            )

        if commit:
            try:
                self._session.commit()
            except IntegrityError:
                self._session.rollback()
                return 0
        else:
            self._session.flush()
        return len(deduped)

    def get_requirement_parser_metrics(self, request_id: str | None = None) -> dict[str, object] | None:
        normalized_request_id = self._normalize_requirement_search_request_id(request_id) if request_id is not None else ""

        block_stmt = select(RequirementSearchAuditBlock)
        label_stmt = select(RequirementSearchAuditParserLabel)
        if normalized_request_id:
            block_stmt = block_stmt.where(RequirementSearchAuditBlock.request_id == normalized_request_id)
            label_stmt = label_stmt.where(RequirementSearchAuditParserLabel.request_id == normalized_request_id)

        block_rows = self._execute_scalars_all_with_retry(
            block_stmt.order_by(
                RequirementSearchAuditBlock.request_id.asc(),
                RequirementSearchAuditBlock.block_index.asc(),
                RequirementSearchAuditBlock.id.asc(),
            )
        )
        label_rows = self._execute_scalars_all_with_retry(
            label_stmt.order_by(
                RequirementSearchAuditParserLabel.request_id.asc(),
                RequirementSearchAuditParserLabel.block_index.asc(),
                RequirementSearchAuditParserLabel.constraint_index.asc(),
                RequirementSearchAuditParserLabel.id.asc(),
            )
        )
        if not block_rows and not label_rows:
            return None

        predicted_by_block: dict[tuple[str, int], list[dict[str, object]]] = {}
        predicted_total = 0
        predicted_by_field: dict[str, int] = {}
        predicted_by_classification: dict[str, int] = {}
        request_ids: set[str] = set()

        for block in block_rows:
            block_key = (str(block.request_id or "").strip(), int(block.block_index))
            request_ids.add(block_key[0])
            schema_payload = self._decode_json_payload(block.requirement_schema_json, default={})
            constraints = self._extract_requirement_schema_constraints(schema_payload)
            predicted_by_block[block_key] = constraints
            predicted_total += len(constraints)
            for item in constraints:
                field_name = str(item.get("field_name") or "").strip()
                classification = str(item.get("predicted_classification") or "").strip()
                if field_name:
                    predicted_by_field[field_name] = predicted_by_field.get(field_name, 0) + 1
                if classification:
                    predicted_by_classification[classification] = predicted_by_classification.get(classification, 0) + 1

        by_field: dict[str, dict[str, object]] = {}
        by_classification: dict[str, dict[str, object]] = {}
        by_block: dict[tuple[str, int], dict[str, object]] = {}
        labeled_total = 0
        correct_total = 0

        for row in label_rows:
            request_key = str(row.request_id or "").strip()
            block_index_key = int(row.block_index)
            block_key = (request_key, block_index_key)
            request_ids.add(request_key)
            labeled_total += 1
            correct = bool(row.is_correct)
            if correct:
                correct_total += 1

            field_bucket = by_field.setdefault(
                row.field_name,
                {
                    "field_name": row.field_name,
                    "predicted_constraint_count": predicted_by_field.get(row.field_name, 0),
                    "labeled_constraint_count": 0,
                    "correct_constraint_count": 0,
                    "predicted_classifications": {},
                    "expected_classifications": {},
                    "confusion_pairs": {},
                },
            )
            field_bucket["labeled_constraint_count"] = int(field_bucket["labeled_constraint_count"]) + 1
            if correct:
                field_bucket["correct_constraint_count"] = int(field_bucket["correct_constraint_count"]) + 1
            predicted_map = dict(field_bucket["predicted_classifications"])
            predicted_map[row.predicted_classification] = int(predicted_map.get(row.predicted_classification, 0)) + 1
            field_bucket["predicted_classifications"] = predicted_map
            expected_map = dict(field_bucket["expected_classifications"])
            expected_map[row.expected_classification] = int(expected_map.get(row.expected_classification, 0)) + 1
            field_bucket["expected_classifications"] = expected_map
            confusion_map = dict(field_bucket["confusion_pairs"])
            confusion_key = f"{row.predicted_classification}->{row.expected_classification}"
            confusion_map[confusion_key] = int(confusion_map.get(confusion_key, 0)) + 1
            field_bucket["confusion_pairs"] = confusion_map

            classification_bucket = by_classification.setdefault(
                row.predicted_classification,
                {
                    "predicted_classification": row.predicted_classification,
                    "predicted_constraint_count": predicted_by_classification.get(row.predicted_classification, 0),
                    "labeled_constraint_count": 0,
                    "correct_constraint_count": 0,
                },
            )
            classification_bucket["labeled_constraint_count"] = int(classification_bucket["labeled_constraint_count"]) + 1
            if correct:
                classification_bucket["correct_constraint_count"] = int(
                    classification_bucket["correct_constraint_count"]
                ) + 1

            block_bucket = by_block.setdefault(
                block_key,
                {
                    "request_id": request_key,
                    "block_index": block_index_key,
                    "predicted_constraint_count": len(predicted_by_block.get(block_key, [])),
                    "labeled_constraint_count": 0,
                    "correct_constraint_count": 0,
                },
            )
            block_bucket["labeled_constraint_count"] = int(block_bucket["labeled_constraint_count"]) + 1
            if correct:
                block_bucket["correct_constraint_count"] = int(block_bucket["correct_constraint_count"]) + 1

        for bucket in by_field.values():
            labeled_count = int(bucket["labeled_constraint_count"])
            correct_count = int(bucket["correct_constraint_count"])
            bucket["precision"] = round(correct_count / labeled_count, 4) if labeled_count > 0 else None
            bucket["unlabeled_constraint_count"] = max(
                0,
                int(bucket["predicted_constraint_count"]) - labeled_count,
            )

        for bucket in by_classification.values():
            labeled_count = int(bucket["labeled_constraint_count"])
            correct_count = int(bucket["correct_constraint_count"])
            bucket["precision"] = round(correct_count / labeled_count, 4) if labeled_count > 0 else None
            bucket["unlabeled_constraint_count"] = max(
                0,
                int(bucket["predicted_constraint_count"]) - labeled_count,
            )

        for bucket in by_block.values():
            labeled_count = int(bucket["labeled_constraint_count"])
            correct_count = int(bucket["correct_constraint_count"])
            bucket["precision"] = round(correct_count / labeled_count, 4) if labeled_count > 0 else None
            bucket["unlabeled_constraint_count"] = max(
                0,
                int(bucket["predicted_constraint_count"]) - labeled_count,
            )

        precision = round(correct_total / labeled_total, 4) if labeled_total > 0 else None
        result: dict[str, object] = {
            "request_id": normalized_request_id or None,
            "request_count": len(request_ids),
            "predicted_constraint_count": predicted_total,
            "labeled_constraint_count": labeled_total,
            "unlabeled_constraint_count": max(0, predicted_total - labeled_total),
            "correct_constraint_count": correct_total,
            "precision": precision,
            "by_field": sorted(by_field.values(), key=lambda item: str(item.get("field_name") or "")),
            "by_classification": sorted(
                by_classification.values(),
                key=lambda item: str(item.get("predicted_classification") or ""),
            ),
        }
        if normalized_request_id:
            result["blocks"] = sorted(
                by_block.values(),
                key=lambda item: int(item.get("block_index") or 0),
            )
        return result

    def get_requirement_search_metrics(self, request_id: str) -> dict[str, object] | None:
        normalized_request_id = self._normalize_requirement_search_request_id(request_id)
        if not normalized_request_id:
            return None

        block_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditBlock)
            .where(RequirementSearchAuditBlock.request_id == normalized_request_id)
            .order_by(RequirementSearchAuditBlock.block_index.asc(), RequirementSearchAuditBlock.id.asc())
        )
        if not block_rows:
            return None

        candidate_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditCandidate)
            .where(RequirementSearchAuditCandidate.request_id == normalized_request_id)
            .order_by(
                RequirementSearchAuditCandidate.block_index.asc(),
                RequirementSearchAuditCandidate.rank.asc(),
                RequirementSearchAuditCandidate.id.asc(),
            )
        )
        relevant_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditRelevantCandidate)
            .where(RequirementSearchAuditRelevantCandidate.request_id == normalized_request_id)
            .order_by(
                RequirementSearchAuditRelevantCandidate.block_index.asc(),
                RequirementSearchAuditRelevantCandidate.id.asc(),
            )
        )

        candidate_urls_by_block: dict[int, set[str]] = {}
        final_urls_by_block: dict[int, set[str]] = {}
        for item in candidate_rows:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            if not normalized_url:
                continue
            candidate_urls_by_block.setdefault(int(item.block_index), set()).add(normalized_url)
            if bool(item.passed):
                final_urls_by_block.setdefault(int(item.block_index), set()).add(normalized_url)

        relevant_urls_by_block: dict[int, set[str]] = {}
        relevant_raw_urls_by_block: dict[int, list[str]] = {}
        for item in relevant_rows:
            block_key = int(item.block_index)
            relevant_urls_by_block.setdefault(block_key, set()).add(item.normalized_url)
            relevant_raw_urls_by_block.setdefault(block_key, []).append(item.datasheet_url)

        block_metrics: list[dict[str, object]] = []
        expected_total = 0
        retrieved_total = 0
        final_total = 0
        labeled_block_count = 0

        for block in block_rows:
            block_index = int(block.block_index)
            expected_urls = relevant_urls_by_block.get(block_index, set())
            expected_count = len(expected_urls)
            retrieved_urls = candidate_urls_by_block.get(block_index, set())
            final_urls = final_urls_by_block.get(block_index, set())
            retrieved_relevant = len(expected_urls.intersection(retrieved_urls))
            final_relevant = len(expected_urls.intersection(final_urls))

            candidate_recall = None
            final_recall = None
            if expected_count > 0:
                labeled_block_count += 1
                expected_total += expected_count
                retrieved_total += retrieved_relevant
                final_total += final_relevant
                candidate_recall = round(retrieved_relevant / expected_count, 4)
                final_recall = round(final_relevant / expected_count, 4)

            block_metrics.append(
                {
                    "block_index": block_index,
                    "device_name": block.device_name,
                    "expected_relevant_count": expected_count,
                    "expected_relevant_urls": relevant_raw_urls_by_block.get(block_index, []),
                    "retrieved_relevant_count": retrieved_relevant,
                    "final_relevant_count": final_relevant,
                    "candidate_recall": candidate_recall,
                    "final_recall": final_recall,
                }
            )

        overall_candidate_recall = None
        overall_final_recall = None
        if expected_total > 0:
            overall_candidate_recall = round(retrieved_total / expected_total, 4)
            overall_final_recall = round(final_total / expected_total, 4)

        return {
            "request_id": normalized_request_id,
            "labeled_block_count": labeled_block_count,
            "expected_relevant_count": expected_total,
            "retrieved_relevant_count": retrieved_total,
            "final_relevant_count": final_total,
            "candidate_recall": overall_candidate_recall,
            "final_recall": overall_final_recall,
            "blocks": block_metrics,
        }

    def get_requirement_search_snapshot(self, request_id: str) -> dict[str, object] | None:
        normalized_request_id = self._normalize_requirement_search_request_id(request_id)
        if not normalized_request_id:
            return None

        row = self._session.execute(
            select(RequirementSearchAudit).where(RequirementSearchAudit.request_id == normalized_request_id)
        ).scalar_one_or_none()
        if row is None:
            return None

        block_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditBlock)
            .where(RequirementSearchAuditBlock.request_id == normalized_request_id)
            .order_by(RequirementSearchAuditBlock.block_index.asc(), RequirementSearchAuditBlock.id.asc())
        )
        candidate_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditCandidate)
            .where(RequirementSearchAuditCandidate.request_id == normalized_request_id)
            .order_by(
                RequirementSearchAuditCandidate.block_index.asc(),
                RequirementSearchAuditCandidate.rank.asc(),
                RequirementSearchAuditCandidate.id.asc(),
            )
        )
        parser_label_rows = self._execute_scalars_all_with_retry(
            select(RequirementSearchAuditParserLabel)
            .where(RequirementSearchAuditParserLabel.request_id == normalized_request_id)
            .order_by(
                RequirementSearchAuditParserLabel.block_index.asc(),
                RequirementSearchAuditParserLabel.constraint_index.asc(),
                RequirementSearchAuditParserLabel.id.asc(),
            )
        )
        metrics = self.get_requirement_search_metrics(normalized_request_id) or {}
        metrics_by_block = {
            int(item.get("block_index") or 0): item
            for item in metrics.get("blocks", [])
            if int(item.get("block_index") or 0) > 0
        }
        parser_metrics = self.get_requirement_parser_metrics(normalized_request_id) or {}
        parser_metrics_by_block = {
            int(item.get("block_index") or 0): item
            for item in parser_metrics.get("blocks", [])
            if int(item.get("block_index") or 0) > 0
        }
        parser_labels_by_block: dict[int, list[dict[str, object]]] = {}
        for item in parser_label_rows:
            parser_labels_by_block.setdefault(int(item.block_index), []).append(
                {
                    "constraint_index": item.constraint_index,
                    "field_name": item.field_name,
                    "predicted_classification": item.predicted_classification,
                    "expected_classification": item.expected_classification,
                    "is_correct": bool(item.is_correct),
                    "note": item.note,
                    "constraint_payload": self._decode_json_payload(item.constraint_payload_json, default={}),
                    "created_at": item.created_at.isoformat(),
                }
            )

        return {
            "request_id": row.request_id,
            "file_name": row.file_name,
            "file_type": row.file_type,
            "file_size_bytes": row.file_size_bytes,
            "raw_text": row.raw_text,
            "technical_spec_text": row.technical_spec_text,
            "display_technical_spec_text": row.display_technical_spec_text,
            "product_type": row.product_type,
            "requested_product_type": row.requested_product_type,
            "supplier": row.supplier,
            "min_score": row.min_score,
            "top_k": row.top_k,
            "parse_confidence": row.parse_confidence,
            "total_devices": row.total_devices,
            "total_items": row.total_items,
            "created_at": row.created_at.isoformat(),
            "metrics": {
                "labeled_block_count": metrics.get("labeled_block_count", 0),
                "expected_relevant_count": metrics.get("expected_relevant_count", 0),
                "retrieved_relevant_count": metrics.get("retrieved_relevant_count", 0),
                "final_relevant_count": metrics.get("final_relevant_count", 0),
                "candidate_recall": metrics.get("candidate_recall"),
                "final_recall": metrics.get("final_recall"),
            },
            "parser_metrics": {
                "predicted_constraint_count": parser_metrics.get("predicted_constraint_count", 0),
                "labeled_constraint_count": parser_metrics.get("labeled_constraint_count", 0),
                "unlabeled_constraint_count": parser_metrics.get("unlabeled_constraint_count", 0),
                "correct_constraint_count": parser_metrics.get("correct_constraint_count", 0),
                "precision": parser_metrics.get("precision"),
                "by_field": parser_metrics.get("by_field", []),
                "by_classification": parser_metrics.get("by_classification", []),
            },
            "blocks": [
                {
                    "block_index": item.block_index,
                    "device_name": item.device_name,
                    "product_type": item.product_type,
                    "technical_spec_text": item.technical_spec_text,
                    "display_technical_spec_text": item.display_technical_spec_text,
                    "matched_candidate_count": item.matched_candidate_count,
                    "normalized_specs": self._decode_json_payload(item.normalized_specs_json, default=[]),
                    "requirement_schema": self._decode_json_payload(item.requirement_schema_json, default={}),
                    "metrics": metrics_by_block.get(int(item.block_index), {}),
                    "parser_metrics": parser_metrics_by_block.get(int(item.block_index), {}),
                    "parser_labels": parser_labels_by_block.get(int(item.block_index), []),
                    "created_at": item.created_at.isoformat(),
                }
                for item in block_rows
            ],
            "candidates": [
                {
                    "block_index": item.block_index,
                    "rank": item.rank,
                    "datasheet_url": item.datasheet_url,
                    "product_type": item.product_type,
                    "supplier": item.supplier,
                    "product_name": item.product_name,
                    "vector_key": item.vector_key,
                    "source": item.source,
                    "score": item.score,
                    "passed": bool(item.passed),
                    "matched_constraints": item.matched_constraints,
                    "missing_constraints": item.missing_constraints,
                    "mismatched_constraints": item.mismatched_constraints,
                    "exclusion_violations": item.exclusion_violations,
                    "soft_score": item.soft_score,
                    "retrieval_spec_text": item.retrieval_spec_text,
                    "match": self._decode_json_payload(item.match_json, default={}),
                    "created_at": item.created_at.isoformat(),
                }
                for item in candidate_rows
            ],
        }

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
                product_subtype=existing.product_subtype or candidate.product_subtype,
                supplier=existing.supplier or candidate.supplier,
                product_name=(
                    candidate.product_name
                    if (candidate.product_name and len(candidate.product_name) > len(existing.product_name or ""))
                    else existing.product_name
                ),
                model_hint=existing.model_hint or candidate.model_hint,
                capabilities=self._normalize_string_sequence(existing.capabilities + candidate.capabilities),
                secondary_product_types=self._normalize_string_sequence(
                    existing.secondary_product_types + candidate.secondary_product_types
                ),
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
                DatasheetMetadata.product_subtype,
                DatasheetMetadata.supplier,
                DatasheetMetadata.product_name,
                DatasheetMetadata.model_hint,
                DatasheetMetadata.capabilities_json,
                DatasheetMetadata.secondary_product_types_json,
                DatasheetMetadata.source_kind,
                DatasheetMetadata.content_hash,
            )
            .order_by(DatasheetMetadata.id.asc())
        )
        rows = self._session.execute(stmt).all()
        output: list[DatasheetMetadataInsertData] = []
        for (
            datasheet_url,
            product_type,
            product_subtype,
            supplier,
            product_name,
            model_hint,
            capabilities_json,
            secondary_product_types_json,
            source_kind,
            content_hash,
        ) in rows:
            raw_url = str(datasheet_url or "").strip()
            if not raw_url:
                continue
            output.append(
                DatasheetMetadataInsertData(
                    datasheet_url=raw_url,
                    product_type=str(product_type or "").strip() or None,
                    product_subtype=str(product_subtype or "").strip() or None,
                    supplier=str(supplier or "").strip() or None,
                    product_name=str(product_name or "").strip() or None,
                    model_hint=str(model_hint or "").strip() or None,
                    capabilities=self._decode_string_sequence_payload(capabilities_json),
                    secondary_product_types=self._decode_string_sequence_payload(secondary_product_types_json),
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

    def get_datasheet_metadata_map(self, urls: list[str]) -> dict[str, dict[str, Any]]:
        # Ưu tiên đọc metadata từ bảng chuyên dụng; nếu thiếu thì fallback sang vector index.
        normalized_targets = {
            normalized
            for value in urls
            if (normalized := self._normalize_datasheet_url(value))
        }
        if not normalized_targets:
            return {}

        output: dict[str, dict[str, Any]] = {}

        for batch in self._iter_query_batches(normalized_targets):
            metadata_stmt = (
                select(
                    DatasheetMetadata.normalized_url,
                    DatasheetMetadata.product_type,
                    DatasheetMetadata.product_name,
                    DatasheetMetadata.supplier,
                    DatasheetMetadata.product_subtype,
                    DatasheetMetadata.capabilities_json,
                    DatasheetMetadata.secondary_product_types_json,
                )
                .where(DatasheetMetadata.normalized_url.in_(batch))
            )
            metadata_rows = self._execute_all_with_retry(metadata_stmt)
            for (
                normalized_url,
                product_type,
                product_name,
                supplier,
                product_subtype,
                capabilities_json,
                secondary_product_types_json,
            ) in metadata_rows:
                normalized = self._normalize_datasheet_url(normalized_url)
                if normalized not in normalized_targets:
                    continue
                output[normalized] = {
                    "product_type": str(product_type or "").strip(),
                    "product_name": str(product_name or "").strip(),
                    "supplier": str(supplier or "").strip(),
                    "product_subtype": str(product_subtype or "").strip() or None,
                    "capabilities": list(self._decode_string_sequence_payload(capabilities_json)),
                    "secondary_product_types": list(
                        self._decode_string_sequence_payload(secondary_product_types_json)
                    ),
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

    def upsert_datasheet_metadata(self, items: list[DatasheetMetadataInsertData], *, commit: bool = True) -> int:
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
            product_subtype = str(item.product_subtype or "").strip() or None
            supplier = str(item.supplier or "").strip() or None
            product_name = str(item.product_name or "").strip() or None
            model_hint = str(item.model_hint or "").strip() or None
            capabilities = self._normalize_string_sequence(item.capabilities)
            secondary_product_types = self._normalize_string_sequence(item.secondary_product_types)
            source_kind = str(item.source_kind or "").strip() or None
            content_hash = str(item.content_hash or "").strip() or None
            existing = deduped.get(normalized_url)
            if existing is None:
                deduped[normalized_url] = DatasheetMetadataInsertData(
                    datasheet_url=raw_url,
                    product_type=product_type,
                    product_subtype=product_subtype,
                    supplier=supplier,
                    product_name=product_name,
                    model_hint=model_hint,
                    capabilities=capabilities,
                    secondary_product_types=secondary_product_types,
                    source_kind=source_kind,
                    content_hash=content_hash,
                )
                continue
            deduped[normalized_url] = DatasheetMetadataInsertData(
                datasheet_url=existing.datasheet_url or raw_url,
                product_type=existing.product_type or product_type,
                product_subtype=product_subtype or existing.product_subtype,
                supplier=existing.supplier or supplier,
                product_name=(
                    product_name
                    if (product_name and len(product_name) > len(existing.product_name or ""))
                    else existing.product_name
                ),
                model_hint=existing.model_hint or model_hint,
                capabilities=self._normalize_string_sequence(existing.capabilities + capabilities),
                secondary_product_types=self._normalize_string_sequence(
                    existing.secondary_product_types + secondary_product_types
                ),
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
                    product_subtype=item.product_subtype,
                    supplier=item.supplier,
                    product_name=item.product_name,
                    model_hint=item.model_hint,
                    capabilities_json=self._encode_string_sequence_payload(item.capabilities),
                    secondary_product_types_json=self._encode_string_sequence_payload(item.secondary_product_types),
                    source_kind=item.source_kind,
                    content_hash=item.content_hash,
                )
                self._session.add(row)
            else:
                row.datasheet_url = item.datasheet_url
                row.product_type = item.product_type
                row.product_subtype = item.product_subtype
                row.supplier = item.supplier
                if item.product_name and len(item.product_name) > len(row.product_name or ""):
                    row.product_name = item.product_name
                elif not item.product_name:
                    row.product_name = None
                row.model_hint = item.model_hint or row.model_hint
                row.capabilities_json = self._encode_string_sequence_payload(item.capabilities)
                row.secondary_product_types_json = self._encode_string_sequence_payload(item.secondary_product_types)
                row.source_kind = item.source_kind or row.source_kind
                row.content_hash = item.content_hash or row.content_hash

        if commit:
            try:
                self._session.commit()
                return len(deduped)
            except IntegrityError:
                self._session.rollback()
                return 0
        self._session.flush()
        return len(deduped)

    def upsert_datasheet_structured_specs(
        self,
        items: list[DatasheetStructuredSpecInsertData],
        *,
        commit: bool = True,
    ) -> int:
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

        if commit:
            try:
                self._session.commit()
                return len(deduped)
            except IntegrityError:
                self._session.rollback()
                return 0
        self._session.flush()
        return len(deduped)

    def upsert_datasheet_normalized_specs(
        self,
        items: list[DatasheetNormalizedSpecInsertData],
        *,
        commit: bool = True,
    ) -> int:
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

        if commit:
            try:
                self._session.commit()
                return len(deduped)
            except IntegrityError:
                self._session.rollback()
                return 0
        self._session.flush()
        return len(deduped)

    def replace_tbmt_normalized_specs(
        self,
        *,
        ma_tbmt: str,
        items: list[TbmtNormalizedSpecInsertData],
        commit: bool = True,
    ) -> int:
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

        if commit:
            try:
                self._session.commit()
                return len(deduped)
            except IntegrityError:
                self._session.rollback()
                return 0
        self._session.flush()
        return len(deduped)

    def upsert_product_vectors(self, items: list[ProductVectorInsertData], *, commit: bool = True) -> int:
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

        if commit:
            try:
                self._session.commit()
                return len(deduped)
            except IntegrityError:
                self._session.rollback()
                return 0
        self._session.flush()
        return len(deduped)

    def upsert_datasheet_text_cache(self, items: list[DatasheetTextCacheInsertData], *, commit: bool = True) -> int:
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

        if commit:
            try:
                self._session.commit()
                return len(deduped)
            except IntegrityError:
                self._session.rollback()
                return 0
        self._session.flush()
        return len(deduped)

    def commit(self) -> bool:
        try:
            self._session.commit()
            return True
        except IntegrityError:
            self._session.rollback()
            return False

    def list_product_vector_rows(
        self,
        *,
        product_types: Sequence[str] | None = None,
        supplier: str | None = None,
        keywords: Sequence[str] | None = None,
        exclude_ma_tbmt: str | None = None,
    ) -> list[ProductVectorIndex]:
        stmt = select(ProductVectorIndex).order_by(ProductVectorIndex.id.asc())

        normalized_product_types = [
            str(product_type or "").strip()
            for product_type in (product_types or [])
            if str(product_type or "").strip()
        ]
        if normalized_product_types:
            if len(normalized_product_types) == 1:
                stmt = stmt.where(ProductVectorIndex.product_type == normalized_product_types[0])
            else:
                stmt = stmt.where(ProductVectorIndex.product_type.in_(normalized_product_types))

        normalized_supplier = (supplier or "").strip()
        if normalized_supplier:
            stmt = stmt.where(ProductVectorIndex.supplier.ilike(f"%{normalized_supplier}%"))

        if exclude_ma_tbmt:
            stmt = stmt.where(ProductVectorIndex.ma_tbmt != exclude_ma_tbmt)

        normalized_keywords = [
            str(keyword or "").strip()
            for keyword in (keywords or [])
            if str(keyword or "").strip()
        ]
        if normalized_keywords:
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

        return self._execute_scalars_all_with_retry(stmt)

    @staticmethod
    def _expand_product_type_scope(product_type: str) -> tuple[str, ...]:
        from src.services.product_vector_search import ProductVectorSearchService

        return ProductVectorSearchService._expand_product_type_scope(product_type)

    def find_best_product_vector_match(
        self,
        *,
        query_embedding: list[float],
        product_type: str | None = None,
        min_score: float = 0.12,
        fallback_without_product_type: bool = True,
        exclude_icecat: bool = False,
    ) -> ProductVectorMatch | None:
        from src.services.product_vector_search import ProductVectorSearchService

        return ProductVectorSearchService(repository=self).find_best_product_vector_match(
            query_embedding=query_embedding,
            product_type=product_type,
            min_score=min_score,
            fallback_without_product_type=fallback_without_product_type,
            exclude_icecat=exclude_icecat,
        )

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
        from src.services.product_vector_search import ProductVectorSearchService

        sqlite_service = ProductVectorSearchService(repository=self)
        if self._vector_search_backend_name() != "qdrant":
            return sqlite_service.search_product_vector_matches(
                query_embedding=query_embedding,
                product_type=product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
                exclude_icecat=exclude_icecat,
            )

        try:
            from src.services.product_vector_qdrant import QdrantProductVectorSearchBackend

            return QdrantProductVectorSearchBackend(
                url=self._qdrant_url(),
                collection=self._qdrant_collection(),
                timeout_seconds=self._qdrant_timeout_seconds(),
            ).search_product_vector_matches(
                query_embedding=query_embedding,
                product_type=product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
                exclude_icecat=exclude_icecat,
            )
        except Exception as exc:
            logger = self._logger
            if logger is not None:
                logger.warning(
                    "product_vector_qdrant_search_failed_fallback_sqlite",
                    extra={
                        "event": "product_vector_qdrant_search_failed_fallback_sqlite",
                        "error": str(exc),
                        "qdrant_url": self._qdrant_url(),
                        "qdrant_collection": self._qdrant_collection(),
                    },
                )

        return sqlite_service.search_product_vector_matches(
            query_embedding=query_embedding,
            product_type=product_type,
            supplier=supplier,
            min_score=min_score,
            top_k=top_k,
            exclude_icecat=exclude_icecat,
        )

    def _vector_search_backend_name(self) -> str:
        value = getattr(self._settings, "vector_search_backend", None)
        if value is None:
            value = os.getenv("TBMT_VECTOR_SEARCH_BACKEND", "sqlite")
        return str(value or "sqlite").strip().lower() or "sqlite"

    def _qdrant_url(self) -> str:
        value = getattr(self._settings, "qdrant_url", None)
        if value is None:
            value = os.getenv("TBMT_QDRANT_URL", "http://127.0.0.1:6333")
        return str(value or "http://127.0.0.1:6333").strip() or "http://127.0.0.1:6333"

    def _qdrant_collection(self) -> str:
        value = getattr(self._settings, "qdrant_collection", None)
        if value is None:
            value = os.getenv("TBMT_QDRANT_COLLECTION", "product_vectors")
        return str(value or "product_vectors").strip() or "product_vectors"

    def _qdrant_timeout_seconds(self) -> float:
        value = getattr(self._settings, "qdrant_timeout_seconds", None)
        if value is None:
            value = os.getenv("TBMT_QDRANT_TIMEOUT_SECONDS", "10")
        try:
            return float(value)
        except (TypeError, ValueError):
            return 10.0

    def search_product_vector_matches_by_keyword(
        self,
        *,
        keywords: list[str],
        product_type: str | None = None,
        supplier: str | None = None,
        top_k: int = 5,
        exclude_icecat: bool = False,
    ) -> list[ProductVectorMatch]:
        from src.services.product_vector_search import ProductVectorSearchService

        return ProductVectorSearchService(repository=self).search_product_vector_matches_by_keyword(
            keywords=keywords,
            product_type=product_type,
            supplier=supplier,
            top_k=top_k,
            exclude_icecat=exclude_icecat,
        )

    @staticmethod
    def _normalize_datasheet_url(value: str | None) -> str:
        return normalize_datasheet_url(value)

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
    def get_datasheet_spec_override_map(self, urls: list[str]) -> dict[str, list[DatasheetSpecOverrideRecord]]:
        normalized_urls = [self._normalize_datasheet_url(u) for u in urls if u]
        if not normalized_urls:
            return {}
        stmt = select(DatasheetSpecOverride).where(DatasheetSpecOverride.normalized_url.in_(normalized_urls))
        rows = self._execute_scalars_all_with_retry(stmt)
        result: dict[str, list[DatasheetSpecOverrideRecord]] = {}
        for row in rows:
            record = DatasheetSpecOverrideRecord(
                id=row.id,
                normalized_url=row.normalized_url,
                datasheet_url=row.datasheet_url,
                field_name=row.field_name,
                display_label=row.display_label,
                value=row.value,
                normalized_value=row.normalized_value,
                unit=row.unit,
                value_kind=row.value_kind,
                comparator=row.comparator,
                source_label=row.source_label,
                source_text=row.source_text,
                old_value=row.old_value,
                old_normalized_value=row.old_normalized_value,
                note=row.note,
                is_deleted=row.is_deleted,
                revision=row.revision,
                source_kind=row.source_kind,
                confidence=row.confidence,
                page_number=row.page_number,
                text_anchor=row.text_anchor,
                rects_json=row.rects_json,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            if record.normalized_url not in result:
                result[record.normalized_url] = []
            result[record.normalized_url].append(record)
        return result

    def upsert_datasheet_spec_overrides(
        self, items: list[DatasheetSpecOverrideInsertData], *, commit: bool = True
    ) -> int:
        if not items:
            return 0
        count = 0
        for item in items:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            if not normalized_url or not item.field_name:
                continue
            stmt = select(DatasheetSpecOverride).where(
                DatasheetSpecOverride.normalized_url == normalized_url,
                DatasheetSpecOverride.field_name == item.field_name,
            )
            row = self._session.execute(stmt).scalar_one_or_none()
            if row is None:
                row = DatasheetSpecOverride(
                    normalized_url=normalized_url,
                    datasheet_url=item.datasheet_url,
                    field_name=item.field_name,
                )
                self._session.add(row)

            row.display_label = item.display_label
            row.value = item.value
            row.normalized_value = item.normalized_value
            row.unit = item.unit
            row.value_kind = item.value_kind
            row.comparator = item.comparator
            row.source_label = item.source_label
            row.source_text = item.source_text
            row.old_value = item.old_value
            row.old_normalized_value = item.old_normalized_value
            row.note = item.note
            row.is_deleted = item.is_deleted
            row.revision = item.revision
            row.source_kind = item.source_kind
            row.confidence = item.confidence
            row.page_number = item.page_number
            row.text_anchor = item.text_anchor
            row.rects_json = item.rects_json
            count += 1

        if commit:
            try:
                self._session.commit()
            except IntegrityError:
                self._session.rollback()
                return 0
        else:
            self._session.flush()
        return count

    def insert_datasheet_spec_override_events(
        self, items: list[DatasheetSpecOverrideEventInsertData], *, commit: bool = True
    ) -> int:
        if not items:
            return 0
        count = 0
        for item in items:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            if not normalized_url or not item.field_name:
                continue
            row = DatasheetSpecOverrideEvent(
                normalized_url=normalized_url,
                datasheet_url=item.datasheet_url,
                field_name=item.field_name,
                action=item.action,
                revision=item.revision,
                previous_payload_json=item.previous_payload_json,
                new_payload_json=item.new_payload_json,
                source_kind=item.source_kind,
                confidence=item.confidence,
                actor=item.actor,
                request_id=item.request_id,
            )
            self._session.add(row)
            count += 1
        if commit:
            try:
                self._session.commit()
            except IntegrityError:
                self._session.rollback()
                return 0
        else:
            self._session.flush()
        return count

    def list_datasheet_spec_override_events(
        self, datasheet_url: str
    ) -> list[DatasheetSpecOverrideEventRecord]:
        normalized_url = self._normalize_datasheet_url(datasheet_url)
        if not normalized_url:
            return []
        stmt = (
            select(DatasheetSpecOverrideEvent)
            .where(DatasheetSpecOverrideEvent.normalized_url == normalized_url)
            .order_by(desc(DatasheetSpecOverrideEvent.created_at), desc(DatasheetSpecOverrideEvent.id))
        )
        rows = self._execute_scalars_all_with_retry(stmt)
        return [
            DatasheetSpecOverrideEventRecord(
                id=row.id,
                normalized_url=row.normalized_url,
                datasheet_url=row.datasheet_url,
                field_name=row.field_name,
                action=row.action,
                revision=row.revision,
                previous_payload_json=row.previous_payload_json,
                new_payload_json=row.new_payload_json,
                source_kind=row.source_kind,
                confidence=row.confidence,
                actor=row.actor,
                request_id=row.request_id,
                created_at=row.created_at,
            )
            for row in rows
        ]

    def insert_datasheet_pdf_export(self, item: DatasheetPdfExportInsertData, *, commit: bool = True) -> int:
        normalized_url = self._normalize_datasheet_url(item.datasheet_url)
        if not normalized_url:
            return 0
        row = DatasheetPdfExport(
            normalized_url=normalized_url,
            datasheet_url=item.datasheet_url,
            source_pdf_url=item.source_pdf_url,
            source_pdf_hash=item.source_pdf_hash,
            override_revision=item.override_revision,
            exported_file_name=item.exported_file_name,
            exported_file_path=item.exported_file_path,
            pdf_bytes=item.pdf_bytes,
            pdf_size_bytes=item.pdf_size_bytes,
            pdf_mime_type=item.pdf_mime_type,
            patch_manifest_json=item.patch_manifest_json,
            filename_mutation_strategy=item.filename_mutation_strategy,
        )
        self._session.add(row)
        if commit:
            try:
                self._session.commit()
                return row.id
            except IntegrityError:
                self._session.rollback()
                return 0
        else:
            self._session.flush()
            return row.id

    def list_datasheet_pdf_exports(self, datasheet_url: str) -> list[DatasheetPdfExportRecord]:
        normalized_url = self._normalize_datasheet_url(datasheet_url)
        if not normalized_url:
            return []
        # Không load pdf_bytes để tiết kiệm memory
        stmt = (
            select(
                DatasheetPdfExport.id,
                DatasheetPdfExport.normalized_url,
                DatasheetPdfExport.datasheet_url,
                DatasheetPdfExport.source_pdf_url,
                DatasheetPdfExport.source_pdf_hash,
                DatasheetPdfExport.override_revision,
                DatasheetPdfExport.exported_file_name,
                DatasheetPdfExport.exported_file_path,
                DatasheetPdfExport.pdf_size_bytes,
                DatasheetPdfExport.pdf_mime_type,
                DatasheetPdfExport.patch_manifest_json,
                DatasheetPdfExport.filename_mutation_strategy,
                DatasheetPdfExport.created_at,
            )
            .where(DatasheetPdfExport.normalized_url == normalized_url)
            .order_by(desc(DatasheetPdfExport.created_at), desc(DatasheetPdfExport.id))
        )
        rows = self._execute_all_with_retry(stmt)
        return [
            DatasheetPdfExportRecord(
                id=r.id,
                normalized_url=r.normalized_url,
                datasheet_url=r.datasheet_url,
                source_pdf_url=r.source_pdf_url,
                source_pdf_hash=r.source_pdf_hash,
                override_revision=r.override_revision,
                exported_file_name=r.exported_file_name,
                exported_file_path=r.exported_file_path,
                pdf_size_bytes=r.pdf_size_bytes,
                pdf_mime_type=r.pdf_mime_type,
                patch_manifest_json=r.patch_manifest_json,
                filename_mutation_strategy=r.filename_mutation_strategy,
                created_at=r.created_at,
            )
            for r in rows
        ]

    def get_datasheet_pdf_export(self, export_id: int) -> DatasheetPdfExportBlobRecord | None:
        stmt = select(DatasheetPdfExport).where(DatasheetPdfExport.id == export_id)
        row = self._session.execute(stmt).scalar_one_or_none()
        if row is None:
            return None
        return DatasheetPdfExportBlobRecord(
            id=row.id,
            normalized_url=row.normalized_url,
            datasheet_url=row.datasheet_url,
            source_pdf_url=row.source_pdf_url,
            source_pdf_hash=row.source_pdf_hash,
            override_revision=row.override_revision,
            exported_file_name=row.exported_file_name,
            exported_file_path=row.exported_file_path,
            pdf_size_bytes=row.pdf_size_bytes,
            pdf_mime_type=row.pdf_mime_type,
            patch_manifest_json=row.patch_manifest_json,
            filename_mutation_strategy=row.filename_mutation_strategy,
            created_at=row.created_at,
            pdf_bytes=row.pdf_bytes,
        )

    def get_latest_datasheet_pdf_export(self, datasheet_url: str) -> DatasheetPdfExportBlobRecord | None:
        normalized_url = self._normalize_datasheet_url(datasheet_url)
        if not normalized_url:
            return None
        stmt = (
            select(DatasheetPdfExport)
            .where(DatasheetPdfExport.normalized_url == normalized_url)
            .order_by(desc(DatasheetPdfExport.created_at))
            .limit(1)
        )
        row = self._session.execute(stmt).scalar_one_or_none()
        if row is None:
            return None
        return DatasheetPdfExportBlobRecord(
            id=row.id,
            normalized_url=row.normalized_url,
            datasheet_url=row.datasheet_url,
            source_pdf_url=row.source_pdf_url,
            source_pdf_hash=row.source_pdf_hash,
            override_revision=row.override_revision,
            exported_file_name=row.exported_file_name,
            exported_file_path=row.exported_file_path,
            pdf_size_bytes=row.pdf_size_bytes,
            pdf_mime_type=row.pdf_mime_type,
            patch_manifest_json=row.patch_manifest_json,
            filename_mutation_strategy=row.filename_mutation_strategy,
            created_at=row.created_at,
            pdf_bytes=row.pdf_bytes,
        )

    def get_next_datasheet_spec_revision(self, datasheet_url: str) -> int:
        normalized_url = self._normalize_datasheet_url(datasheet_url)
        if not normalized_url:
            return 1
        stmt = select(func.max(DatasheetSpecOverride.revision)).where(
            DatasheetSpecOverride.normalized_url == normalized_url
        )
        current_max = self._session.execute(stmt).scalar() or 0
        return current_max + 1

    def get_generated_datasheet_normalized_spec_map(self, urls: list[str]) -> dict[str, dict[str, Any]]:
        normalized_urls = [self._normalize_datasheet_url(u) for u in urls if u]
        if not normalized_urls:
            return {}
        stmt = select(DatasheetNormalizedSpec).where(
            DatasheetNormalizedSpec.normalized_url.in_(normalized_urls)
        )
        rows = self._execute_scalars_all_with_retry(stmt)
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            specs_list = self._decode_json_payload(row.specs_json, default=[])
            if not isinstance(specs_list, list):
                specs_list = []
            specs_dict = {
                str(s.get("field_name") or "").strip(): s
                for s in specs_list
                if isinstance(s, dict) and s.get("field_name")
            }
            result[row.normalized_url] = specs_dict
        return result

    def get_effective_datasheet_normalized_spec_map(self, urls: list[str]) -> dict[str, dict[str, Any]]:
        # 1. Đọc generated specs
        generated_map = self.get_generated_datasheet_normalized_spec_map(urls)
        # 2. Đọc overrides
        override_map = self.get_datasheet_spec_override_map(urls)

        result: dict[str, dict[str, Any]] = {}
        # Kết hợp urls để đảm bảo xử lý hết
        all_urls = {self._normalize_datasheet_url(u) for u in urls if u}

        for n_url in all_urls:
            specs = dict(generated_map.get(n_url) or {})
            overrides = override_map.get(n_url) or []

            # 3. Apply overrides
            for ovr in overrides:
                if ovr.is_deleted:
                    # 4. Tombstone xóa generated field
                    if ovr.field_name in specs:
                        del specs[ovr.field_name]
                else:
                    # 5. Override thắng generated hoặc append field mới
                    specs[ovr.field_name] = {
                        "field_name": ovr.field_name,
                        "display_label": ovr.display_label,
                        "value": ovr.value,
                        "normalized_value": ovr.normalized_value,
                        "unit": ovr.unit,
                        "value_kind": ovr.value_kind,
                        "comparator": ovr.comparator,
                        "source_label": ovr.source_label,
                        "source_text": ovr.source_text,
                        "note": ovr.note,
                        "page_number": ovr.page_number,
                        "text_anchor": ovr.text_anchor,
                        "rects_json": ovr.rects_json,
                        "revision": ovr.revision,
                        "is_override": True,
                    }
            result[n_url] = specs
        return result
