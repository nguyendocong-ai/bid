from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, LargeBinary, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for SQLAlchemy models."""


class TbmtHardware(Base):
    __tablename__ = "tbmt_hardware"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ma_tbmt: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    product_type: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    technical_spec_text: Mapped[str] = mapped_column(Text, nullable=False)
    spec_extractor_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    matched_product_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    datasheet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    suppliers: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class TbmtNormalizedSpec(Base):
    __tablename__ = "tbmt_normalized_specs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    ma_tbmt: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    device_index: Mapped[int] = mapped_column(Integer, nullable=False)
    device_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    technical_spec_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    specs_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class ProductVectorIndex(Base):
    __tablename__ = "product_vector_index"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    vector_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    ma_tbmt: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    device_index: Mapped[int] = mapped_column(Integer, nullable=False)
    product_type: Mapped[str] = mapped_column(String(255), nullable=False)
    supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    product_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    datasheet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class DatasheetTextCache(Base):
    __tablename__ = "datasheet_text_cache"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_url: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class DatasheetMetadata(Base):
    __tablename__ = "datasheet_metadata"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_url: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    product_subtype: Mapped[str | None] = mapped_column(String(255), nullable=True)
    supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    product_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_hint: Mapped[str | None] = mapped_column(String(255), nullable=True)
    capabilities_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    secondary_product_types_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class DatasheetStructuredSpec(Base):
    __tablename__ = "datasheet_structured_specs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_url: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    specs_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class DatasheetNormalizedSpec(Base):
    __tablename__ = "datasheet_normalized_specs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_url: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    specs_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class RequirementSearchAudit(Base):
    __tablename__ = "requirement_search_audit"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    technical_spec_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_technical_spec_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    min_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    top_k: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    parse_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    total_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    total_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class RequirementSearchAuditBlock(Base):
    __tablename__ = "requirement_search_audit_blocks"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    block_index: Mapped[int] = mapped_column(Integer, nullable=False)
    device_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    technical_spec_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_technical_spec_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    matched_candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    normalized_specs_json: Mapped[str] = mapped_column(Text, nullable=False)
    requirement_schema_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class RequirementSearchAuditCandidate(Base):
    __tablename__ = "requirement_search_audit_candidates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    block_index: Mapped[int] = mapped_column(Integer, nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    datasheet_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    product_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    vector_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    matched_constraints: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    missing_constraints: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    mismatched_constraints: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    exclusion_violations: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    soft_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    retrieval_spec_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class RequirementSearchAuditRelevantCandidate(Base):
    __tablename__ = "requirement_search_audit_relevant_candidates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    block_index: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class RequirementSearchAuditParserLabel(Base):
    __tablename__ = "requirement_search_audit_parser_labels"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    block_index: Mapped[int] = mapped_column(Integer, nullable=False)
    constraint_index: Mapped[int] = mapped_column(Integer, nullable=False)
    field_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    predicted_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    expected_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    is_correct: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    constraint_payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}", server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )


class DatasheetSpecOverride(Base):
    __tablename__ = "datasheet_spec_overrides"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    field_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    display_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    value_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comparator: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    old_normalized_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    source_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text_anchor: Mapped[str | None] = mapped_column(Text, nullable=True)
    rects_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("normalized_url", "field_name", name="uq_datasheet_spec_overrides_url_field"),
        Index("idx_datasheet_spec_overrides_url_rev", "normalized_url", "revision"),
    )


class DatasheetSpecOverrideEvent(Base):
    __tablename__ = "datasheet_spec_override_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    field_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)  # upsert, delete
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_datasheet_spec_override_events_url_rev", "normalized_url", "revision"),
        Index("idx_datasheet_spec_override_events_url_field", "normalized_url", "field_name"),
    )


class DatasheetPdfExport(Base):
    __tablename__ = "datasheet_pdf_exports"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    datasheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_pdf_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_pdf_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    override_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    exported_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    exported_file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    pdf_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pdf_mime_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    patch_manifest_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    filename_mutation_strategy: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_datasheet_pdf_exports_url_rev", "normalized_url", "override_revision"),
    )
