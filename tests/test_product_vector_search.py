from __future__ import annotations

from src.ai.vector_index import SimpleVectorIndexer
from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository
from src.db.session import build_engine, build_session_factory, init_db
from src.services.product_vector_search import ProductVectorSearchService


def test_product_vector_search_service_ranks_keyword_and_fallback_matches() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        indexer = SimpleVectorIndexer(dimensions=64)
        repository.upsert_product_vectors(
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

        service = ProductVectorSearchService(repository=repository)

        vector_results = service.search_product_vector_matches(
            query_embedding=indexer.embed_text("camera ip dome poe 4mp"),
            product_type="Camera",
            min_score=0.0,
            top_k=2,
        )
        assert len(vector_results) == 2
        assert vector_results[0].score >= vector_results[1].score
        assert vector_results[0].product_type == "Camera"

        keyword_results = service.search_product_vector_matches_by_keyword(
            keywords=["axis"],
            product_type="Camera",
            top_k=5,
        )
        assert len(keyword_results) == 1
        assert keyword_results[0].supplier == "Axis"

        fallback_match = service.find_best_product_vector_match(
            query_embedding=indexer.embed_text("camera ip dome poe 4mp"),
            product_type="Storage device",
            min_score=0.0,
            fallback_without_product_type=True,
        )
        assert fallback_match is not None
        assert fallback_match.product_name == "AXIS P3265-LVE"
