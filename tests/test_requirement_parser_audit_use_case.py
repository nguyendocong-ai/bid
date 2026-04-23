from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

from src.db.repository import ProductVectorMatch, TbmtHardwareRepository
from src.db.session import build_engine, build_session_factory, init_db
from src.main import parse_args
from src.services.retrieval_service import DatasheetRetrievalResult
from src.use_cases.requirement_parser_audit import (
    apply_requirement_parser_label_payload,
    apply_requirement_parser_labels,
    build_requirement_parser_metrics_report,
)
from src.use_cases.upload_requirement_search import UploadRequirementSearchUseCase


def _normalized_entry(
    *,
    field_name: str,
    value: str,
    normalized_value: str | None = None,
    comparator: str = "exact",
    value_kind: str = "text",
    display_label: str | None = None,
    unit: str | None = None,
) -> dict[str, str]:
    payload = {
        "field_name": field_name,
        "display_label": display_label or field_name,
        "value": value,
        "normalized_value": normalized_value or value,
        "value_kind": value_kind,
        "comparator": comparator,
    }
    if unit is not None:
        payload["unit"] = unit
    return payload


def test_requirement_parser_audit_use_case_applies_labels_and_builds_report(tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'parser-audit-use-case.db').as_posix()}"
    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    settings = SimpleNamespace(
        database_url=database_url,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

    def fake_search_fn(**kwargs) -> DatasheetRetrievalResult:
        return DatasheetRetrievalResult(
            technical_spec=kwargs["technical_spec"],
            effective_technical_spec=kwargs["technical_spec"],
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=list(kwargs["normalized_specs"]),
            matches=[
                ProductVectorMatch(
                    vector_key="vec-pass",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor 27",
                    datasheet_url="https://example.com/pass.pdf",
                    score=0.91,
                ),
            ],
            datasheet_content_map={
                "https://example.com/pass.pdf": (
                    "Screen Size: 27 inch\n"
                    "Resolution: 3840 x 2160\n"
                    "Refresh Rate: 75 Hz\n"
                    "Panel Type: IPS"
                ),
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={
                "https://example.com/pass.pdf": [
                    _normalized_entry(
                        field_name="screen_size_inch",
                        value="27 inch",
                        normalized_value="27",
                        comparator="numeric_exactish",
                        value_kind="number",
                        display_label="Screen Size",
                        unit="inch",
                    ),
                    _normalized_entry(
                        field_name="resolution",
                        value="3840 x 2160",
                        normalized_value="3840 x 2160",
                        comparator="exact",
                        value_kind="enum",
                        display_label="Resolution",
                    ),
                    _normalized_entry(
                        field_name="refresh_rate_hz",
                        value="75 Hz",
                        normalized_value="75",
                        comparator="numeric_min",
                        value_kind="number",
                        display_label="Refresh Rate",
                        unit="Hz",
                    ),
                    _normalized_entry(
                        field_name="panel_type",
                        value="IPS",
                        normalized_value="IPS",
                        comparator="token_overlap",
                        value_kind="enum",
                        display_label="Panel Type",
                    ),
                ],
            },
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        session_factory=session_factory,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )
    result = use_case.execute(
        filename="spec.docx",
        content=(
            "1 Man hinh 27 inch\n"
            "- Do phan giai: 3840 x 2160\n"
            "- De xuat tan so quet: 75 Hz\n"
            "- Khong chap nhan tam nen: TN\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
        supplier="ACME",
        request_id="req-parser-audit-cli-001",
    )

    labels_path = tmp_path / "parser_labels.json"
    labels_path.write_text(
        json.dumps(
            {
                "request_id": result.request_id,
                "block_index": 1,
                "labels": [
                    {"constraint_index": 1, "expected_classification": "must_have"},
                    {"constraint_index": 2, "expected_classification": "must_have"},
                    {
                        "constraint_index": 3,
                        "expected_classification": "must_have",
                        "note": "Refresh rate nay phai la hard minimum",
                    },
                    {"constraint_index": 4, "expected_classification": "exclusions"},
                ],
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )

    apply_result = apply_requirement_parser_labels(
        input_path=str(labels_path),
        settings=settings,
        session_factory=session_factory,
    )
    report = build_requirement_parser_metrics_report(
        request_id=result.request_id,
        top_fields=2,
        settings=settings,
        session_factory=session_factory,
    )

    assert apply_result["applied_label_count"] == 4
    assert apply_result["request_count"] == 1
    assert apply_result["requests"][0]["request_id"] == result.request_id
    assert apply_result["requests"][0]["precision"] == 1.0

    assert report["request_id"] == result.request_id
    assert report["precision"] == 1.0
    assert report["labeled_constraint_count"] == 4
    assert {item["field_name"] for item in report["focus_fields"]} == {"panel_type", "refresh_rate_hz"}
    assert all(item["precision"] == 1.0 for item in report["focus_fields"])

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        snapshot = repository.get_requirement_search_snapshot(result.request_id)

    assert snapshot is not None
    assert snapshot["parser_metrics"]["precision"] == 1.0
    assert snapshot["blocks"][0]["parser_labels"][2]["field_name"] == "refresh_rate_hz"


def test_requirement_parser_audit_use_case_accepts_in_memory_payload(tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'parser-audit-payload.db').as_posix()}"
    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    settings = SimpleNamespace(
        database_url=database_url,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

    def fake_search_fn(**kwargs) -> DatasheetRetrievalResult:
        return DatasheetRetrievalResult(
            technical_spec=kwargs["technical_spec"],
            effective_technical_spec=kwargs["technical_spec"],
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=list(kwargs["normalized_specs"]),
            matches=[
                ProductVectorMatch(
                    vector_key="vec-pass",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor 27",
                    datasheet_url="https://example.com/pass.pdf",
                    score=0.91,
                ),
            ],
            datasheet_content_map={},
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={
                "https://example.com/pass.pdf": [
                    _normalized_entry(
                        field_name="screen_size_inch",
                        value="27 inch",
                        normalized_value="27",
                        comparator="numeric_exactish",
                        value_kind="number",
                        display_label="Screen Size",
                        unit="inch",
                    ),
                    _normalized_entry(
                        field_name="resolution",
                        value="3840 x 2160",
                        normalized_value="3840 x 2160",
                        comparator="exact",
                        value_kind="enum",
                        display_label="Resolution",
                    ),
                ],
            },
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        session_factory=session_factory,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )
    result = use_case.execute(
        filename="spec.docx",
        content=(
            "1 Man hinh 27 inch\n"
            "- Do phan giai: 3840 x 2160\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
        supplier="ACME",
        request_id="req-parser-audit-payload-001",
    )

    apply_result = apply_requirement_parser_label_payload(
        payload={
            "request_id": result.request_id,
            "block_index": 1,
            "labels": [
                {"constraint_index": 1, "expected_classification": "must_have"},
                {"constraint_index": 2, "expected_classification": "must_have"},
            ],
        },
        settings=settings,
        session_factory=session_factory,
    )
    report = build_requirement_parser_metrics_report(
        request_id=result.request_id,
        settings=settings,
        session_factory=session_factory,
    )

    assert apply_result["input_path"] is None
    assert apply_result["applied_label_count"] == 2
    assert report["precision"] == 1.0
    assert report["labeled_constraint_count"] == 2


def test_parse_args_supports_requirement_parser_audit_flags(monkeypatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "prog",
            "--apply-requirement-parser-labels",
            "--parser-labels-input",
            "labels.json",
            "--report-requirement-parser-metrics",
            "--requirement-request-id",
            "req-001",
            "--requirement-block-index",
            "2",
            "--parser-report-top-fields",
            "7",
        ],
    )

    args = parse_args()

    assert args.apply_requirement_parser_labels is True
    assert args.parser_labels_input == "labels.json"
    assert args.report_requirement_parser_metrics is True
    assert args.requirement_request_id == "req-001"
    assert args.requirement_block_index == 2
    assert args.parser_report_top_fields == 7


def test_parse_args_supports_datasheet_metadata_audit_flags(monkeypatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "prog",
            "--backfill-datasheet-metadata",
            "--backfill-datasheet-metadata-audit",
            "--backfill-datasheet-metadata-audit-dir",
            "./tmp/custom-audit",
        ],
    )

    args = parse_args()

    assert args.backfill_datasheet_metadata is True
    assert args.backfill_datasheet_metadata_audit is True
    assert args.backfill_datasheet_metadata_audit_dir == "./tmp/custom-audit"


def test_parse_args_supports_reindex_product_vectors_flag(monkeypatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "prog",
            "--reindex-product-vectors",
            "--catalog-product-type",
            "Monitor,Camera",
            "--catalog-supplier",
            "Dell,Axis",
        ],
    )

    args = parse_args()

    assert args.reindex_product_vectors is True
    assert args.catalog_product_type == "Monitor,Camera"
    assert args.catalog_supplier == "Dell,Axis"
