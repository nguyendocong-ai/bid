from __future__ import annotations

from src.ai.vector_index import SimpleVectorIndexer
from src.db.repository import (
    DatasheetMetadataInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorInsertData,
    TbmtHardwareRepository,
    TbmtInsertData,
)
from src.db.session import build_engine, build_session_factory, init_db


def test_repository_can_stage_multiple_writes_inside_one_transaction() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    datasheet_url = "https://example.com/axis-p3265-lve.pdf"

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        with session.begin():
            assert (
                repository.upsert_record_by_ma_tbmt(
                    TbmtInsertData(
                        ma_tbmt="TBMT-TRANSACTION",
                        title="Mua camera",
                        product_type="Camera",
                        technical_spec_text="4MP, POE",
                        matched_product_name="AXIS P3265-LVE",
                        datasheet_url=datasheet_url,
                        source_url="https://example.com/tbmt",
                    ),
                    commit=False,
                )
                == "inserted"
            )
            assert (
                repository.upsert_product_vectors(
                    [
                        ProductVectorInsertData(
                            vector_key="TX-VEC-1",
                            ma_tbmt="TBMT-TRANSACTION",
                            device_index=1,
                            product_type="Camera",
                            supplier="Axis",
                            product_name="AXIS P3265-LVE",
                            datasheet_url=datasheet_url,
                            content="camera dome 4mp poe axis",
                            embedding=SimpleVectorIndexer._to_embedding_json(
                                SimpleVectorIndexer(dimensions=64).embed_text("camera dome 4mp poe axis")
                            ),
                        )
                    ],
                    commit=False,
                )
                == 1
            )
            assert (
                repository.upsert_datasheet_text_cache(
                    [DatasheetTextCacheInsertData(datasheet_url=datasheet_url, raw_text="datasheet raw text")],
                    commit=False,
                )
                == 1
            )
            assert (
                repository.upsert_datasheet_metadata(
                    [
                        DatasheetMetadataInsertData(
                            datasheet_url=datasheet_url,
                            product_type="Camera",
                            supplier="Axis",
                            product_name="AXIS P3265-LVE",
                            source_kind="transaction_test",
                        )
                    ],
                    commit=False,
                )
                == 1
            )

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        assert repository.exists_ma_tbmt("TBMT-TRANSACTION") is True

        matches = repository.search_product_vector_matches(
            query_embedding=SimpleVectorIndexer(dimensions=64).embed_text("camera dome 4mp poe axis"),
            product_type="Camera",
            min_score=0.0,
            top_k=1,
        )
        assert len(matches) == 1
        assert matches[0].product_name == "AXIS P3265-LVE"

        assert repository.get_datasheet_raw_text_map([datasheet_url]) == {
            datasheet_url: "datasheet raw text",
        }
        assert repository.get_datasheet_metadata_map([datasheet_url]) == {
            datasheet_url: {
                "product_name": "AXIS P3265-LVE",
                "supplier": "Axis",
                "product_subtype": None,
                "capabilities": [],
                "secondary_product_types": [],
            }
        }
