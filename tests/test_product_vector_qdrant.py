from __future__ import annotations

import json
from types import SimpleNamespace

from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository
from src.db.session import build_engine, build_session_factory, init_db
from src.services.product_vector_qdrant import QdrantProductVectorSearchBackend


class FakeQdrantClient:
    def __init__(self, points):
        self.points = points
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        return self.points


def test_qdrant_backend_maps_filters_and_returns_product_vector_matches() -> None:
    points = [
        SimpleNamespace(
            score=0.91,
            payload={
                "vector_key": "cam-axis",
                "ma_tbmt": "CATALOG",
                "product_type": "Camera",
                "supplier": "Axis Communications",
                "product_name": "AXIS P3265-LVE",
                "datasheet_url": "https://axis.example/ds.pdf",
            },
        ),
        SimpleNamespace(
            score=0.89,
            payload={
                "vector_key": "cam-other",
                "ma_tbmt": "CATALOG",
                "product_type": "Camera",
                "supplier": "Other",
                "product_name": "Other camera",
                "datasheet_url": "https://other.example/ds.pdf",
            },
        ),
        SimpleNamespace(
            score=0.88,
            payload={
                "vector_key": "icecat",
                "ma_tbmt": "ICECAT-CATALOG",
                "product_type": "Camera",
                "supplier": "Axis",
                "product_name": "Icecat camera",
                "datasheet_url": "https://icecat.example/ds.pdf",
            },
        ),
        SimpleNamespace(
            score=0.87,
            payload={
                "vector_key": "switch",
                "ma_tbmt": "CATALOG",
                "product_type": "Network switch",
                "supplier": "Axis",
                "product_name": "Switch",
                "datasheet_url": "https://switch.example/ds.pdf",
            },
        ),
    ]
    client = FakeQdrantClient(points)
    backend = QdrantProductVectorSearchBackend(
        url="http://127.0.0.1:6333",
        collection="product_vectors",
        timeout_seconds=10,
        client=client,
    )

    matches = backend.search_product_vector_matches(
        query_embedding=[0.1, 0.2, 0.3],
        product_type="Camera",
        supplier="Axis",
        min_score=0.12,
        top_k=5,
        exclude_icecat=True,
    )

    assert [match.vector_key for match in matches] == ["cam-axis"]
    assert matches[0].product_type == "Camera"
    assert matches[0].supplier == "Axis Communications"
    call = client.calls[0]
    assert call["collection_name"] == "product_vectors"
    assert call["query_vector"] == [0.1, 0.2, 0.3]
    assert call["query_filter"] is not None
    assert call["with_payload"] is True
    assert call["limit"] == 25


def test_qdrant_backend_does_not_overfetch_for_qdrant_native_filters() -> None:
    client = FakeQdrantClient([])
    backend = QdrantProductVectorSearchBackend(
        url="http://127.0.0.1:6333",
        collection="product_vectors",
        timeout_seconds=10,
        client=client,
    )

    backend.search_product_vector_matches(
        query_embedding=[0.1, 0.2, 0.3],
        product_type="Camera",
        supplier=None,
        min_score=0.12,
        top_k=120,
        exclude_icecat=True,
    )

    assert client.calls[0]["limit"] == 120


def test_repository_falls_back_to_sqlite_when_qdrant_raises(monkeypatch) -> None:
    class RaisingQdrantBackend:
        def __init__(self, **kwargs):
            pass

        def search_product_vector_matches(self, **kwargs):
            raise RuntimeError("qdrant offline")

    warnings = []

    class FakeLogger:
        def warning(self, message, *, extra=None):
            warnings.append((message, extra or {}))

    import src.services.product_vector_qdrant as qdrant_module

    monkeypatch.setattr(qdrant_module, "QdrantProductVectorSearchBackend", RaisingQdrantBackend)

    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repository = TbmtHardwareRepository(
            session,
            settings=SimpleNamespace(
                vector_search_backend="qdrant",
                qdrant_url="http://127.0.0.1:6333",
                qdrant_collection="product_vectors",
                qdrant_timeout_seconds=10,
            ),
            logger=FakeLogger(),
        )
        repository.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="cam-axis",
                    ma_tbmt="CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://axis.example/ds.pdf",
                    content="camera axis",
                    embedding=json.dumps([1.0, 0.0, 0.0]),
                )
            ]
        )

        matches = repository.search_product_vector_matches(
            query_embedding=[1.0, 0.0, 0.0],
            product_type="Camera",
            min_score=0.0,
            top_k=1,
        )

    assert [match.vector_key for match in matches] == ["cam-axis"]
    assert warnings
    assert warnings[0][0] == "product_vector_qdrant_search_failed_fallback_sqlite"
    assert warnings[0][1]["error"] == "qdrant offline"
