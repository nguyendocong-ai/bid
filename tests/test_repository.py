from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import inspect, text

from src.db.models import ProductVectorIndex, TbmtHardware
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


def test_repository_upsert_record_by_ma_tbmt_updates_existing_row() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        first = TbmtInsertData(
            ma_tbmt="TBMT-UPSERT-001",
            title="Mua camera lan 1",
            product_type="Camera",
            technical_spec_text="4MP",
            matched_product_name="Model A",
            datasheet_url="https://example.com/a.pdf",
            source_url="https://example.com/tbmt-001",
            raw_extracted_text="Thong so goc 4MP",
            spec_extractor_version=1,
            suppliers="Axis",
        )
        second = TbmtInsertData(
            ma_tbmt="TBMT-UPSERT-001",
            title="Mua camera lan 2",
            product_type="Camera",
            technical_spec_text="8MP",
            matched_product_name="Model B",
            datasheet_url="https://example.com/b.pdf",
            source_url="https://example.com/tbmt-001-v2",
            raw_extracted_text="Thong so goc 8MP",
            spec_extractor_version=2,
            suppliers="Hikvision",
        )

        assert repo.upsert_record_by_ma_tbmt(first) == "inserted"
        assert repo.upsert_record_by_ma_tbmt(second) == "updated"

        rows = session.query(TbmtHardware).all()
        assert len(rows) == 1
        assert rows[0].title == "Mua camera lan 2"
        assert rows[0].technical_spec_text == "8MP"
        assert rows[0].raw_extracted_text == "Thong so goc 8MP"
        assert rows[0].spec_extractor_version == 2
        assert rows[0].matched_product_name == "Model B"
        assert rows[0].datasheet_url == "https://example.com/b.pdf"
        assert rows[0].suppliers == "Hikvision"


def test_init_db_auto_adds_raw_source_and_spec_version_columns() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE tbmt_hardware (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  ma_tbmt VARCHAR(128) UNIQUE NOT NULL,
                  title TEXT NOT NULL,
                  product_type VARCHAR(255) NOT NULL,
                  technical_spec_text TEXT NOT NULL,
                  matched_product_name VARCHAR(255) NULL,
                  datasheet_url TEXT NULL,
                  source_url TEXT NOT NULL,
                  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
    init_db(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("tbmt_hardware")}
    assert "raw_extracted_text" in columns
    assert "spec_extractor_version" in columns
    assert "suppliers" in columns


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


def test_repository_search_product_vector_matches_ranked_top_k() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        indexer = SimpleVectorIndexer(dimensions=64)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="VEC-CAM-AXIS",
                    ma_tbmt="CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://www.axis.com/datasheet.pdf",
                    content="camera dome 4mp poe axis",
                    embedding=SimpleVectorIndexer._to_embedding_json(
                        indexer.embed_text("camera dome 4mp poe axis p3265")
                    ),
                ),
                ProductVectorInsertData(
                    vector_key="VEC-CAM-HIK",
                    ma_tbmt="CATALOG",
                    device_index=2,
                    product_type="Camera",
                    supplier="Hikvision",
                    product_name="DS-2CD2143G2-I",
                    datasheet_url="https://www.hikvision.com/datasheet.pdf",
                    content="camera dome 4mp poe hikvision",
                    embedding=SimpleVectorIndexer._to_embedding_json(
                        indexer.embed_text("camera dome 4mp poe hikvision ds-2cd2143")
                    ),
                ),
                ProductVectorInsertData(
                    vector_key="VEC-SW-CISCO",
                    ma_tbmt="CATALOG",
                    device_index=3,
                    product_type="Network switch",
                    supplier="Cisco",
                    product_name="Catalyst 9200",
                    datasheet_url="https://www.cisco.com/datasheet.pdf",
                    content="switch layer2 24 port",
                    embedding=SimpleVectorIndexer._to_embedding_json(
                        indexer.embed_text("switch layer2 24 port gigabit cisco catalyst")
                    ),
                ),
            ]
        )

        results = repo.search_product_vector_matches(
            query_embedding=indexer.embed_text("camera ip dome poe 4mp"),
            min_score=0.0,
            top_k=2,
        )

        assert len(results) == 2
        assert results[0].score >= results[1].score
        assert results[0].product_type == "Camera"


def test_repository_search_product_vector_matches_filter_product_type_and_supplier() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        indexer = SimpleVectorIndexer(dimensions=64)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="VEC-CAM-AXIS",
                    ma_tbmt="CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://www.axis.com/datasheet.pdf",
                    content="camera axis",
                    embedding=SimpleVectorIndexer._to_embedding_json(indexer.embed_text("camera axis dome poe")),
                ),
                ProductVectorInsertData(
                    vector_key="VEC-CAM-HIK",
                    ma_tbmt="CATALOG",
                    device_index=2,
                    product_type="Camera",
                    supplier="Hikvision",
                    product_name="DS-2CD2143G2-I",
                    datasheet_url="https://www.hikvision.com/datasheet.pdf",
                    content="camera hikvision",
                    embedding=SimpleVectorIndexer._to_embedding_json(indexer.embed_text("camera hikvision dome poe")),
                ),
            ]
        )

        results = repo.search_product_vector_matches(
            query_embedding=indexer.embed_text("camera dome poe"),
            product_type="Camera",
            supplier="axis",
            min_score=0.0,
            top_k=5,
        )

        assert len(results) == 1
        assert results[0].supplier == "Axis"


def test_repository_list_known_datasheet_urls_reads_vector_and_tbmt_sources() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.insert_record(
            TbmtInsertData(
                ma_tbmt="TBMT-001",
                title="Mua camera",
                product_type="Camera",
                technical_spec_text="4MP, POE",
                matched_product_name="AXIS P3265-LVE",
                datasheet_url=(
                    "1. Camera A: https://www.axis.com/dam/public/1a/2b/a.pdf\n"
                    "2. Camera B: https://www.hikvision.com/data/b.pdf"
                ),
                source_url="https://example.com/tbmt-001",
            )
        )
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="VEC-CAM-AXIS",
                    ma_tbmt="CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://www.axis.com/dam/public/1a/2b/a.pdf",
                    content="camera axis",
                    embedding="[0.1,0.2,0.3]",
                )
            ]
        )

        urls = repo.list_known_datasheet_urls()

        assert "https://www.axis.com/dam/public/1a/2b/a.pdf" in urls
        assert "https://www.hikvision.com/data/b.pdf" in urls
