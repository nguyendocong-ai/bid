from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")

from src.ai.vector_index import SimpleVectorIndexer
from src.db.repository import (
    DatasheetNormalizedSpecInsertData,
    DatasheetStructuredSpecInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorInsertData,
    TbmtHardwareRepository,
)
from src.db.session import build_engine, build_session_factory, init_db
from src.services.datasheet_match_policy import select_pre_rerank_candidates
from src.services.retrieval_service import DatasheetRetrievalService


def test_retrieval_service_searches_and_loads_datasheet_maps() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)
    indexer = SimpleVectorIndexer(dimensions=64)
    datasheet_url = "https://example.com/axis-p3265.pdf"

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="VECTOR-1",
                    ma_tbmt="CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url=datasheet_url,
                    content="camera dome 4mp poe axis",
                    embedding=SimpleVectorIndexer._to_embedding_json(
                        indexer.embed_text("camera dome 4mp poe axis")
                    ),
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url=datasheet_url,
                    raw_text="RAW TEXT A",
                )
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url=datasheet_url,
                    product_type="Camera",
                    entry_count=1,
                    specs_json='[{"label":"Resolution","value":"4 MP","normalized_label":"resolution"}]',
                    source_kind="vendor_catalog",
                    content_hash="hash-structured",
                )
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url=datasheet_url,
                    product_type="Camera",
                    entry_count=1,
                    specs_json='[{"field_name":"resolution","display_label":"Resolution","value":"4 MP","normalized_value":"4 MP","value_kind":"enum","comparator":"exact"}]',
                    source_kind="vendor_catalog",
                    content_hash="hash-normalized",
                )
            ]
        )

        service = DatasheetRetrievalService(
            settings=SimpleNamespace(
                vector_retrieval_top_k=5,
                vector_retrieval_min_score=0.0,
                vector_url_quality_min_score=0.35,
                vector_url_quality_weight=0.35,
                vector_strict_product_type_matching=True,
                xnk_retrieval_enabled=True,
            ),
            repository=repo,
            vector_indexer=indexer,
        )

        result = service.search_datasheets_by_technical_spec(
            technical_spec="Camera 4MP PoE",
            product_type="Camera",
            supplier=None,
            min_score=0.0,
            top_k=3,
        )
        device_match = service.build_device_match(
            index=1,
            label="Camera block",
            technical_spec_text="Camera 4MP PoE",
            product_type="Camera",
            normalized_specs=[],
        )

    assert result.product_type == "Camera"
    assert result.requested_product_type == "Camera"
    assert result.matches
    assert result.matches[0].datasheet_url == datasheet_url
    assert result.datasheet_content_map[datasheet_url]
    assert result.datasheet_raw_text_map[datasheet_url] == "RAW TEXT A"
    assert result.datasheet_structured_spec_map[datasheet_url][0]["normalized_label"] == "resolution"
    assert result.datasheet_normalized_spec_map[datasheet_url][0]["field_name"] == "resolution"
    assert device_match.product_type == "Camera"
    assert device_match.matched_product_name == "AXIS P3265-LVE"
    assert datasheet_url in (device_match.datasheet_url or "")


def test_select_pre_rerank_candidates_keeps_wider_pool_for_video_recorders() -> None:
    matches = [
        SimpleNamespace(
            product_name=f"Recorder {index}",
            supplier="ACME",
            datasheet_url=f"https://example.com/{index}.pdf",
            score=1.0 - index * 0.01,
        )
        for index in range(20)
    ]

    selected = select_pre_rerank_candidates(
        matches=matches,
        technical_spec_text="Dau ghi hinh 64 kenh camera IP",
        product_type="Video recorder",
        limit=5,
        normalize_match_text_fn=lambda value: str(value or "").strip().lower(),
        within_type_score_fn=lambda **kwargs: 0,
        camera_subtype_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
    )

    assert len(selected) == 16
