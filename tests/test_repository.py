from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from src.db.models import ProductVectorIndex
from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository, TbmtInsertData
from src.db.session import build_engine, build_session_factory, init_db
from src.ai.vector_index import SimpleVectorIndexer


def test_repository_duplicate_gate() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        payload = TbmtInsertData(
            ma_tbmt="TBMT-001",
            title="Mua camera",
            product_type="Camera",
            technical_spec_text="Do phan giai 4MP, 12V",
            matched_product_name=None,
            datasheet_url=None,
            source_url="https://example.com/tbmt-001",
        )
        assert repo.insert_record(payload) is True
        assert repo.exists_ma_tbmt("TBMT-001") is True
        assert repo.insert_record(payload) is False


def test_repository_upserts_product_vectors() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="TBMT-001:1:camera:axis-p3265",
                    ma_tbmt="TBMT-001",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://www.axis.com/datasheet.pdf",
                    content="camera axis p3265",
                    embedding="[0.1,0.2,0.3]",
                )
            ]
        )
        assert inserted == 1

        updated = repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="TBMT-001:1:camera:axis-p3265",
                    ma_tbmt="TBMT-001",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://www.axis.com/datasheet-v2.pdf",
                    content="camera axis p3265 v2",
                    embedding="[0.2,0.2,0.2]",
                )
            ]
        )
        assert updated == 1
        rows = session.query(ProductVectorIndex).all()
        assert len(rows) == 1
        assert rows[0].datasheet_url == "https://www.axis.com/datasheet-v2.pdf"


def test_repository_finds_best_vector_match_by_similarity() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        indexer = SimpleVectorIndexer(dimensions=64)

        vector_a = indexer.embed_text("camera dome 4mp poe axis p3265")
        vector_b = indexer.embed_text("switch layer2 24 port cisco catalyst")
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="VEC-A",
                    ma_tbmt="TBMT-A",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://www.axis.com/datasheet.pdf",
                    content="camera spec",
                    embedding=SimpleVectorIndexer._to_embedding_json(vector_a),
                ),
                ProductVectorInsertData(
                    vector_key="VEC-B",
                    ma_tbmt="TBMT-B",
                    device_index=1,
                    product_type="Network switch",
                    supplier="Cisco",
                    product_name="Catalyst 9200",
                    datasheet_url="https://www.cisco.com/datasheet.pdf",
                    content="switch spec",
                    embedding=SimpleVectorIndexer._to_embedding_json(vector_b),
                ),
            ]
        )

        query = indexer.embed_text("camera ip dome 4mp poe")
        match = repo.find_best_product_vector_match(
            query_embedding=query,
            product_type="Camera",
            min_score=0.0,
            fallback_without_product_type=False,
        )

        assert match is not None
        assert match.product_name == "AXIS P3265-LVE"
        assert match.datasheet_url == "https://www.axis.com/datasheet.pdf"
