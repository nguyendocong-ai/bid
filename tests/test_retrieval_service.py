from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")

from src.ai.vector_index import SimpleVectorIndexer
from src.db.repository import (
    DatasheetNormalizedSpecInsertData,
    DatasheetStructuredSpecInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorMatch,
    ProductVectorInsertData,
    TbmtHardwareRepository,
)
from src.db.session import build_engine, build_session_factory, init_db
from src.services.datasheet_match_policy import (
    rerank_matches_by_datasheet_relevance,
    select_pre_rerank_candidates,
)
from src.services.datasheet_schema_alignment import score_normalized_schema_alignment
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


def test_retrieval_service_merges_preferred_dahua_supplier_pool() -> None:
    class _Repository:
        def __init__(self) -> None:
            self.suppliers: list[str | None] = []

        def search_product_vector_matches(
            self,
            *,
            query_embedding,
            product_type=None,
            supplier=None,
            min_score=0.0,
            top_k=5,
            exclude_icecat=False,
        ):
            self.suppliers.append(supplier)
            if supplier == "Dahua":
                return [
                    ProductVectorMatch(
                        vector_key="vec-dahua-html",
                        product_type="Camera",
                        supplier="Dahua Technology",
                        product_name="Dahua Product Page",
                        datasheet_url="https://example.com/dahua-camera.html",
                        score=0.99,
                    ),
                    ProductVectorMatch(
                        vector_key="vec-dahua",
                        product_type="Camera",
                        supplier="Dahua Technology",
                        product_name="Dahua DH-IPC-HFW1230S-S5 Camera",
                        datasheet_url="https://example.com/dahua-camera.pdf",
                        score=0.45,
                    )
                ]
            return [
                ProductVectorMatch(
                    vector_key="vec-acme",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera 4MP",
                    datasheet_url="https://example.com/acme-camera.pdf",
                    score=0.99,
                )
            ]

        def get_datasheet_content_map(self, urls, max_chars=6000):
            return {url: "IP camera 4MP PoE" for url in urls}

        def get_datasheet_raw_text_map(self, urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, urls):
            return {}

        def get_datasheet_normalized_spec_map(self, urls):
            return {}

    class _Indexer:
        @staticmethod
        def embed_text(text: str) -> list[float]:
            return [1.0, 0.0]

    repository = _Repository()
    service = DatasheetRetrievalService(
        settings=SimpleNamespace(
            vector_retrieval_top_k=5,
            vector_retrieval_min_score=0.0,
            vector_url_quality_min_score=0.35,
            vector_url_quality_weight=0.35,
            vector_strict_product_type_matching=True,
            xnk_retrieval_enabled=True,
        ),
        repository=repository,
        vector_indexer=_Indexer(),
    )

    result = service.search_datasheets_by_technical_spec(
        technical_spec="Camera IP 4MP PoE",
        product_type="Camera",
        supplier=None,
        min_score=0.0,
        top_k=1,
    )

    assert "Dahua" in repository.suppliers
    assert [item.supplier for item in result.matches] == ["Dahua Technology"]
    assert [item.datasheet_url for item in result.matches] == ["https://example.com/dahua-camera.pdf"]


def test_retrieval_service_logs_detailed_retrieval_stages() -> None:
    class _Repository:
        def search_product_vector_matches(
            self,
            *,
            query_embedding,
            product_type=None,
            supplier=None,
            min_score=0.0,
            top_k=5,
            exclude_icecat=False,
        ):
            if supplier == "Dahua":
                return []
            return [
                ProductVectorMatch(
                    vector_key="vec-camera",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Network Camera 4MP",
                    datasheet_url="https://example.com/acme-camera.pdf",
                    score=0.98,
                )
            ]

        def get_datasheet_content_map(self, urls, max_chars=6000):
            return {url: "Camera IP 4MP PoE datasheet" for url in urls}

        def get_datasheet_raw_text_map(self, urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, urls):
            return {}

        def get_datasheet_normalized_spec_map(self, urls):
            return {}

    class _Indexer:
        @staticmethod
        def embed_text(text: str) -> list[float]:
            return [1.0, 0.0]

    class _Logger:
        def __init__(self) -> None:
            self.events: list[dict[str, object]] = []

        def info(self, message: str, *, extra: dict[str, object]) -> None:
            self.events.append(dict(extra))

    logger = _Logger()
    service = DatasheetRetrievalService(
        settings=SimpleNamespace(
            vector_retrieval_top_k=5,
            vector_retrieval_min_score=0.0,
            vector_url_quality_min_score=0.35,
            vector_url_quality_weight=0.35,
            vector_strict_product_type_matching=True,
            xnk_retrieval_enabled=True,
        ),
        repository=_Repository(),
        vector_indexer=_Indexer(),
        logger=logger,
    )

    result = service.search_datasheets_by_technical_spec(
        technical_spec="Camera IP 4MP PoE",
        product_type="Camera",
        supplier=None,
        min_score=0.0,
        top_k=1,
        request_id="req-detail",
        block_index=2,
    )

    assert result.matches
    detail_events = [
        event
        for event in logger.events
        if event.get("event") == "datasheet_retrieval_candidate_collect_detail"
    ]
    stages = {event.get("stage") for event in detail_events}
    assert {
        "compatible_start",
        "scoped_vector_search",
        "scoped_filter_incompatible",
        "scoped_dedupe",
        "pre_rerank_select",
        "preferred_dahua_vector_search",
    } <= stages
    assert all(event.get("request_id") == "req-detail" for event in detail_events)
    rerank_events = [
        event
        for event in logger.events
        if event.get("event") == "datasheet_retrieval_rerank_timed"
    ]
    assert rerank_events
    assert rerank_events[-1]["input_count"] >= 1
    assert rerank_events[-1]["output_count"] >= 1
    detail_timing_events = [
        event
        for event in logger.events
        if event.get("event") == "datasheet_retrieval_rerank_detail_timed"
    ]
    assert detail_timing_events
    assert "load_maps_elapsed_seconds" in detail_timing_events[-1]
    assert "relevance_elapsed_seconds" in detail_timing_events[-1]


def test_retrieval_service_applies_pre_rerank_limit() -> None:
    class _Repository:
        def search_product_vector_matches(
            self,
            *,
            query_embedding,
            product_type=None,
            supplier=None,
            min_score=0.0,
            top_k=5,
            exclude_icecat=False,
        ):
            return [
                ProductVectorMatch(
                    vector_key=f"vec-{index}",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name=f"ACME Monitor {index}",
                    datasheet_url=f"https://example.com/monitor-{index}.pdf",
                    score=1.0 - index * 0.01,
                )
                for index in range(15)
            ]

        def get_datasheet_content_map(self, urls, max_chars=6000):
            return {url: "Monitor 4K HDMI datasheet" for url in urls}

        def get_datasheet_raw_text_map(self, urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, urls):
            return {}

        def get_datasheet_normalized_spec_map(self, urls):
            return {}

    class _Indexer:
        @staticmethod
        def embed_text(text: str) -> list[float]:
            return [1.0, 0.0]

    class _Logger:
        def __init__(self) -> None:
            self.events: list[dict[str, object]] = []

        def info(self, message: str, *, extra: dict[str, object]) -> None:
            self.events.append(dict(extra))

    logger = _Logger()
    service = DatasheetRetrievalService(
        settings=SimpleNamespace(
            vector_retrieval_top_k=10,
            vector_retrieval_min_score=0.0,
            vector_url_quality_min_score=0.35,
            vector_url_quality_weight=0.35,
            vector_strict_product_type_matching=True,
            vector_pre_rerank_limit=4,
            xnk_retrieval_enabled=True,
        ),
        repository=_Repository(),
        vector_indexer=_Indexer(),
        logger=logger,
    )

    result = service.search_datasheets_by_technical_spec(
        technical_spec="Monitor 4K HDMI",
        product_type="Monitor",
        supplier="ACME",
        min_score=0.0,
        top_k=10,
        request_id="req-limit",
        block_index=3,
    )

    assert len(result.matches) == 4
    limit_events = [
        event
        for event in logger.events
        if event.get("event") == "datasheet_retrieval_candidate_collect_detail"
        and event.get("stage") == "pre_rerank_hard_limit"
    ]
    assert limit_events
    assert limit_events[-1]["input_count"] == 10
    assert limit_events[-1]["output_count"] == 4
    rerank_events = [
        event
        for event in logger.events
        if event.get("event") == "datasheet_retrieval_rerank_timed"
    ]
    assert rerank_events[-1]["pre_limit_count"] == 10
    assert rerank_events[-1]["input_count"] == 4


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


def test_select_pre_rerank_candidates_keeps_negative_compatibility_candidates_as_penalty() -> None:
    matches = [
        SimpleNamespace(
            product_name="Server A",
            supplier="ACME",
            datasheet_url="https://example.com/server-a.pdf",
            score=0.9,
        ),
        SimpleNamespace(
            product_name="Server B",
            supplier="ACME",
            datasheet_url="https://example.com/server-b.pdf",
            score=0.8,
        ),
        SimpleNamespace(
            product_name="Server C",
            supplier="ACME",
            datasheet_url="https://example.com/server-c.pdf",
            score=0.7,
        ),
    ]

    scores_by_url = {
        "https://example.com/server-a.pdf": -2,
        "https://example.com/server-b.pdf": 0,
        "https://example.com/server-c.pdf": 2,
    }

    selected = select_pre_rerank_candidates(
        matches=matches,
        technical_spec_text="Server rack 2U",
        product_type="Server",
        limit=3,
        normalize_match_text_fn=lambda value: str(value or "").strip().lower(),
        within_type_score_fn=lambda **kwargs: scores_by_url[kwargs["match"].datasheet_url],
        camera_subtype_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
    )

    assert [item.datasheet_url for item in selected] == [
        "https://example.com/server-c.pdf",
        "https://example.com/server-b.pdf",
        "https://example.com/server-a.pdf",
    ]


def test_select_pre_rerank_candidates_prioritizes_dahua_matches() -> None:
    matches = [
        SimpleNamespace(
            product_name="ACME Camera 4MP",
            supplier="ACME",
            datasheet_url="https://example.com/acme-camera.pdf",
            score=0.99,
        ),
        SimpleNamespace(
            product_name="Dahua DH-IPC-HFW1230S-S5 Camera",
            supplier="Dahua Technology",
            datasheet_url="https://example.com/dahua-camera.pdf",
            score=0.55,
        ),
    ]

    selected = select_pre_rerank_candidates(
        matches=matches,
        technical_spec_text="Camera IP 4MP PoE",
        product_type="Camera",
        limit=5,
        normalize_match_text_fn=lambda value: str(value or "").strip().lower(),
        within_type_score_fn=lambda **kwargs: 0,
        camera_subtype_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
    )

    assert [item.supplier for item in selected] == ["Dahua Technology", "ACME"]


def test_select_pre_rerank_candidates_does_not_prioritize_non_pdf_dahua_sources() -> None:
    matches = [
        SimpleNamespace(
            product_name="ACME Camera 4MP",
            supplier="ACME",
            datasheet_url="https://example.com/acme-camera.pdf",
            score=0.99,
        ),
        SimpleNamespace(
            product_name="Dahua DH-IPC-HFW1230S-S5 Camera",
            supplier="Dahua Technology",
            datasheet_url="https://example.com/dahua-camera.html",
            score=0.55,
        ),
    ]

    selected = select_pre_rerank_candidates(
        matches=matches,
        technical_spec_text="Camera IP 4MP PoE",
        product_type="Camera",
        limit=5,
        normalize_match_text_fn=lambda value: str(value or "").strip().lower(),
        within_type_score_fn=lambda **kwargs: 0,
        camera_subtype_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
    )

    assert [item.datasheet_url for item in selected] == [
        "https://example.com/acme-camera.pdf",
        "https://example.com/dahua-camera.html",
    ]


def test_rerank_matches_by_datasheet_relevance_applies_schema_penalty_without_rejecting_candidate() -> None:
    matches = [
        SimpleNamespace(
            product_name="Monitor Match",
            supplier="ACME",
            product_type="Monitor",
            datasheet_url="https://example.com/match.pdf",
            score=0.6,
        ),
        SimpleNamespace(
            product_name="Monitor Mismatch",
            supplier="ACME",
            product_type="Monitor",
            datasheet_url="https://example.com/mismatch.pdf",
            score=0.95,
        ),
    ]
    normalized_specs = [
        {
            "field_name": "resolution",
            "value": "3840 x 2160",
            "normalized_value": "3840 x 2160",
            "comparator": "exact",
            "required": True,
        },
        {
            "field_name": "screen_size_inch",
            "value": '55"',
            "normalized_value": '55"',
            "comparator": "numeric_exactish",
            "required": True,
        },
    ]

    class _Repository:
        def get_datasheet_content_map(self, urls, max_chars=6000):
            return {url: "" for url in urls}

        def get_datasheet_raw_text_map(self, urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, urls):
            return {}

        def get_datasheet_normalized_spec_map(self, urls):
            return {
                "https://example.com/match.pdf": [
                    {
                        "field_name": "resolution",
                        "value": "3840 x 2160",
                        "normalized_value": "3840 x 2160",
                        "comparator": "exact",
                    },
                    {
                        "field_name": "screen_size_inch",
                        "value": '55"',
                        "normalized_value": '55"',
                        "comparator": "numeric_exactish",
                    },
                ],
                "https://example.com/mismatch.pdf": [
                    {
                        "field_name": "resolution",
                        "value": "1920 x 1080",
                        "normalized_value": "1920 x 1080",
                        "comparator": "exact",
                    }
                ],
            }

    reranked = rerank_matches_by_datasheet_relevance(
        repository=_Repository(),
        technical_spec_text='Man hinh 55" 4K',
        product_type="Monitor",
        matches=matches,
        normalized_specs=normalized_specs,
        normalize_datasheet_url_fn=lambda url: str(url or "").strip().lower(),
        build_relevance_corpus_fn=lambda **kwargs: "",
        within_type_score_fn=lambda **kwargs: 0,
        camera_subtype_score_fn=lambda **kwargs: 0,
        schema_alignment_fn=lambda **kwargs: score_normalized_schema_alignment(
            normalize_text_fn=lambda value: str(value or "").strip().lower(),
            **kwargs,
        ),
        relevance_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
    )

    assert [item.datasheet_url for item in reranked] == [
        "https://example.com/match.pdf",
        "https://example.com/mismatch.pdf",
    ]


def test_rerank_matches_by_datasheet_relevance_prioritizes_dahua_matches() -> None:
    matches = [
        SimpleNamespace(
            product_name="ACME Camera 4MP",
            supplier="ACME",
            product_type="Camera",
            datasheet_url="https://example.com/acme-camera.pdf",
            score=0.99,
        ),
        SimpleNamespace(
            product_name="Dahua DH-IPC-HFW1230S-S5 Camera",
            supplier="Dahua Technology",
            product_type="Camera",
            datasheet_url="https://example.com/dahua-camera.pdf",
            score=0.55,
        ),
    ]

    class _Repository:
        def get_datasheet_content_map(self, urls, max_chars=6000):
            return {url: "IP camera 4MP PoE" for url in urls}

        def get_datasheet_raw_text_map(self, urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, urls):
            return {}

        def get_datasheet_normalized_spec_map(self, urls):
            return {}

    reranked = rerank_matches_by_datasheet_relevance(
        repository=_Repository(),
        technical_spec_text="Camera IP 4MP PoE",
        product_type="Camera",
        matches=matches,
        normalized_specs=[],
        normalize_datasheet_url_fn=lambda url: str(url or "").strip().lower(),
        build_relevance_corpus_fn=lambda **kwargs: str(kwargs.get("datasheet_content") or ""),
        within_type_score_fn=lambda **kwargs: 0,
        camera_subtype_score_fn=lambda **kwargs: 0,
        schema_alignment_fn=lambda **kwargs: (0, 0, 0, False),
        relevance_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
        vector_score_weight=3.0,
    )

    assert [item.supplier for item in reranked] == ["Dahua Technology", "ACME"]


def test_rerank_matches_by_datasheet_relevance_does_not_prioritize_non_pdf_dahua_sources() -> None:
    matches = [
        SimpleNamespace(
            product_name="ACME Camera 4MP",
            supplier="ACME",
            product_type="Camera",
            datasheet_url="https://example.com/acme-camera.pdf",
            score=0.99,
        ),
        SimpleNamespace(
            product_name="Dahua DH-IPC-HFW1230S-S5 Camera",
            supplier="Dahua Technology",
            product_type="Camera",
            datasheet_url="https://example.com/dahua-camera.html",
            score=0.55,
        ),
    ]

    class _Repository:
        def get_datasheet_content_map(self, urls, max_chars=6000):
            return {url: "IP camera 4MP PoE" for url in urls}

        def get_datasheet_raw_text_map(self, urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, urls):
            return {}

        def get_datasheet_normalized_spec_map(self, urls):
            return {}

    reranked = rerank_matches_by_datasheet_relevance(
        repository=_Repository(),
        technical_spec_text="Camera IP 4MP PoE",
        product_type="Camera",
        matches=matches,
        normalized_specs=[],
        normalize_datasheet_url_fn=lambda url: str(url or "").strip().lower(),
        build_relevance_corpus_fn=lambda **kwargs: str(kwargs.get("datasheet_content") or ""),
        within_type_score_fn=lambda **kwargs: 0,
        camera_subtype_score_fn=lambda **kwargs: 0,
        schema_alignment_fn=lambda **kwargs: (0, 0, 0, False),
        relevance_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
        vector_score_weight=3.0,
    )

    assert [item.datasheet_url for item in reranked] == [
        "https://example.com/acme-camera.pdf",
        "https://example.com/dahua-camera.html",
    ]


def test_rerank_matches_by_datasheet_relevance_uses_external_reranker_signal() -> None:
    matches = [
        SimpleNamespace(
            product_name="Monitor Base Winner",
            supplier="ACME",
            product_type="Monitor",
            datasheet_url="https://example.com/base-winner.pdf",
            score=0.95,
        ),
        SimpleNamespace(
            product_name="Monitor Rerank Winner",
            supplier="ACME",
            product_type="Monitor",
            datasheet_url="https://example.com/rerank-winner.pdf",
            score=0.70,
        ),
    ]

    class _Repository:
        def get_datasheet_content_map(self, urls, max_chars=6000):
            return {url: f"preview for {url}" for url in urls}

        def get_datasheet_raw_text_map(self, urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, urls):
            return {}

        def get_datasheet_normalized_spec_map(self, urls):
            return {}

    class _Reranker:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def score_candidates(self, **kwargs):
            self.calls.append(kwargs)
            return {
                "https://example.com/base-winner.pdf": 0.10,
                "https://example.com/rerank-winner.pdf": 0.95,
            }

    reranker = _Reranker()
    reranked = rerank_matches_by_datasheet_relevance(
        repository=_Repository(),
        technical_spec_text='Man hinh 55" 4K',
        product_type="Monitor",
        matches=matches,
        normalized_specs=[],
        normalize_datasheet_url_fn=lambda url: str(url or "").strip().lower(),
        build_relevance_corpus_fn=lambda **kwargs: str(kwargs.get("datasheet_content") or ""),
        within_type_score_fn=lambda **kwargs: 0,
        camera_subtype_score_fn=lambda **kwargs: 0,
        schema_alignment_fn=lambda **kwargs: (0, 0, 0, False),
        relevance_score_fn=lambda **kwargs: 0,
        url_quality_fn=lambda **kwargs: 0.0,
        datasheet_reranker=reranker,
        reranker_top_n=2,
        reranker_weight=20.0,
        schema_score_weight=1.0,
        relevance_score_weight=1.0,
        quality_score_weight=2.0,
        vector_score_weight=3.0,
    )

    assert [item.datasheet_url for item in reranked] == [
        "https://example.com/rerank-winner.pdf",
        "https://example.com/base-winner.pdf",
    ]
    assert len(reranker.calls) == 1
    candidates = reranker.calls[0]["candidates"]
    assert [item.datasheet_url for item in candidates] == [
        "https://example.com/base-winner.pdf",
        "https://example.com/rerank-winner.pdf",
    ]
