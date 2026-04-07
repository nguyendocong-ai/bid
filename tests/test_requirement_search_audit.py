from __future__ import annotations

from types import SimpleNamespace

from src.db.repository import (
    ProductVectorMatch,
    RequirementSearchParserLabelInsertData,
    TbmtHardwareRepository,
)
from src.db.session import build_engine, build_session_factory, init_db
from src.services.retrieval_service import DatasheetRetrievalResult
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


def test_upload_requirement_search_persists_audit_snapshot(tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'requirement-search.db').as_posix()}"
    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    settings = SimpleNamespace(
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
                ProductVectorMatch(
                    vector_key="vec-fail",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor 24",
                    datasheet_url="https://example.com/fail.pdf",
                    score=0.81,
                ),
            ],
            datasheet_content_map={
                "https://example.com/pass.pdf": "Screen Size: 27 inch\nResolution: 3840 x 2160",
                "https://example.com/fail.pdf": "Screen Size: 24 inch\nResolution: 3840 x 2160",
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
                        comparator="exact",
                        value_kind="enum",
                        display_label="Resolution",
                    ),
                ],
                "https://example.com/fail.pdf": [
                    _normalized_entry(
                        field_name="screen_size_inch",
                        value="24 inch",
                        normalized_value="24",
                        comparator="numeric_exactish",
                        value_kind="number",
                        display_label="Screen Size",
                        unit="inch",
                    ),
                    _normalized_entry(
                        field_name="resolution",
                        value="3840 x 2160",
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
            "YEU CAU KY THUAT\n"
            "1 Man hinh giam sat 27 inch\n"
            "- Do phan giai: 3840 x 2160\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
        supplier="ACME",
        request_id="req-audit-001",
    )

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        snapshot = repository.get_requirement_search_snapshot(result.request_id)

    assert snapshot is not None
    assert snapshot["request_id"] == "req-audit-001"
    assert snapshot["file_name"] == "spec.docx"
    assert snapshot["product_type"] == "Monitor"
    assert snapshot["requested_product_type"] == "Monitor"
    assert snapshot["supplier"] == "ACME"
    assert snapshot["total_devices"] == 1
    assert snapshot["total_items"] == 2
    assert len(snapshot["blocks"]) == 1
    assert snapshot["blocks"][0]["block_index"] == 1
    assert snapshot["blocks"][0]["requirement_schema"]["device_type"] == "Monitor"
    assert snapshot["blocks"][0]["normalized_specs"]
    assert len(snapshot["candidates"]) == 2
    assert snapshot["candidates"][0]["rank"] == 1
    assert snapshot["candidates"][0]["passed"] is True
    assert snapshot["candidates"][1]["passed"] is False
    assert snapshot["candidates"][0]["match"]["matched_constraints"] >= 1


def test_requirement_search_metrics_distinguish_candidate_and_final_recall(tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'requirement-metrics.db').as_posix()}"
    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    settings = SimpleNamespace(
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
                ProductVectorMatch(
                    vector_key="vec-relevant-but-failed",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor UHD",
                    datasheet_url="https://example.com/relevant-but-failed.pdf",
                    score=0.84,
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
                "https://example.com/relevant-but-failed.pdf": [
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
                        value="UHD",
                        normalized_value="uhd",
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
        request_id="req-metric-001",
    )

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        assert repository.replace_requirement_search_relevant_candidates(
            request_id=result.request_id,
            block_index=1,
            items=[
                "https://example.com/pass.pdf",
                "https://example.com/relevant-but-failed.pdf",
            ],
        ) == 2
        snapshot = repository.get_requirement_search_snapshot(result.request_id)

    assert snapshot is not None
    assert snapshot["metrics"]["expected_relevant_count"] == 2
    assert snapshot["metrics"]["retrieved_relevant_count"] == 2
    assert snapshot["metrics"]["final_relevant_count"] == 1
    assert snapshot["metrics"]["candidate_recall"] == 1.0
    assert snapshot["metrics"]["final_recall"] == 0.5
    assert snapshot["blocks"][0]["metrics"]["candidate_recall"] == 1.0
    assert snapshot["blocks"][0]["metrics"]["final_recall"] == 0.5
    assert snapshot["blocks"][0]["metrics"]["expected_relevant_urls"] == [
        "https://example.com/pass.pdf",
        "https://example.com/relevant-but-failed.pdf",
    ]


def test_requirement_search_parser_labels_produce_precision_metrics_by_field(tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'requirement-parser-metrics.db').as_posix()}"
    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    settings = SimpleNamespace(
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
        request_id="req-parser-metric-001",
    )

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        assert repository.replace_requirement_search_parser_labels(
            request_id=result.request_id,
            block_index=1,
            items=[
                RequirementSearchParserLabelInsertData(
                    request_id=result.request_id,
                    block_index=1,
                    constraint_index=1,
                    expected_classification="must_have",
                ),
                RequirementSearchParserLabelInsertData(
                    request_id=result.request_id,
                    block_index=1,
                    constraint_index=2,
                    expected_classification="must_have",
                ),
                RequirementSearchParserLabelInsertData(
                    request_id=result.request_id,
                    block_index=1,
                    constraint_index=3,
                    expected_classification="must_have",
                    note="Soft cue nay thuc te can la hard minimum",
                ),
                RequirementSearchParserLabelInsertData(
                    request_id=result.request_id,
                    block_index=1,
                    constraint_index=4,
                    expected_classification="exclusions",
                ),
            ],
        ) == 4
        parser_metrics = repository.get_requirement_parser_metrics(result.request_id)
        snapshot = repository.get_requirement_search_snapshot(result.request_id)

    assert parser_metrics is not None
    assert parser_metrics["predicted_constraint_count"] == 4
    assert parser_metrics["labeled_constraint_count"] == 4
    assert parser_metrics["correct_constraint_count"] == 4
    assert parser_metrics["precision"] == 1.0
    assert parser_metrics["blocks"][0]["block_index"] == 1
    assert parser_metrics["blocks"][0]["precision"] == 1.0

    field_metrics = {item["field_name"]: item for item in parser_metrics["by_field"]}
    assert field_metrics["refresh_rate_hz"]["precision"] == 1.0
    assert field_metrics["refresh_rate_hz"]["confusion_pairs"] == {"must_have->must_have": 1}
    assert field_metrics["panel_type"]["precision"] == 1.0

    classification_metrics = {
        item["predicted_classification"]: item for item in parser_metrics["by_classification"]
    }
    assert classification_metrics["must_have"]["precision"] == 1.0
    assert classification_metrics["exclusions"]["precision"] == 1.0
    assert "should_have" not in classification_metrics

    assert snapshot is not None
    assert snapshot["parser_metrics"]["precision"] == 1.0
    assert snapshot["blocks"][0]["parser_metrics"]["precision"] == 1.0
    assert len(snapshot["blocks"][0]["parser_labels"]) == 4
    assert snapshot["blocks"][0]["parser_labels"][2]["field_name"] == "refresh_rate_hz"
    assert snapshot["blocks"][0]["parser_labels"][2]["is_correct"] is True
    assert snapshot["blocks"][0]["parser_labels"][2]["note"] == "Soft cue nay thuc te can la hard minimum"
