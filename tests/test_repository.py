from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import inspect, text

from src.db.models import (
    Base,
    DatasheetMetadata,
    DatasheetNormalizedSpec,
    DatasheetStructuredSpec,
    DatasheetTextCache,
    ProductVectorIndex,
    TbmtHardware,
    TbmtNormalizedSpec,
)
from src.db.repository import (
    DatasheetMetadataInsertData,
    DatasheetNormalizedSpecInsertData,
    DatasheetPdfExportInsertData,
    DatasheetSpecOverrideEventInsertData,
    DatasheetSpecOverrideInsertData,
    DatasheetStructuredSpecInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorInsertData,
    TbmtHardwareRepository,
    TbmtInsertData,
    TbmtNormalizedSpecInsertData,
)
from src.db.session import build_engine, build_session_factory, init_db, init_db_for_web_server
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
    assert "datasheet_text_cache" in inspect(engine).get_table_names()
    assert "datasheet_metadata" in inspect(engine).get_table_names()
    metadata_columns = {column["name"] for column in inspect(engine).get_columns("datasheet_metadata")}
    assert "product_subtype" in metadata_columns
    assert "capabilities_json" in metadata_columns
    assert "secondary_product_types_json" in metadata_columns
    assert "datasheet_structured_specs" in inspect(engine).get_table_names()
    assert "datasheet_normalized_specs" in inspect(engine).get_table_names()
    assert "tbmt_normalized_specs" in inspect(engine).get_table_names()


def test_init_db_auto_adds_datasheet_metadata_composite_columns() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE datasheet_metadata (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  normalized_url VARCHAR(2048) UNIQUE NOT NULL,
                  datasheet_url TEXT NOT NULL,
                  product_type VARCHAR(255) NULL,
                  supplier VARCHAR(255) NULL,
                  product_name TEXT NULL,
                  model_hint VARCHAR(255) NULL,
                  source_kind VARCHAR(64) NULL,
                  content_hash VARCHAR(64) NULL,
                  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
    init_db(engine)
    metadata_columns = {column["name"] for column in inspect(engine).get_columns("datasheet_metadata")}
    assert "product_subtype" in metadata_columns
    assert "capabilities_json" in metadata_columns
    assert "secondary_product_types_json" in metadata_columns


def test_init_db_auto_adds_datasheet_spec_override_pdf_anchor_columns() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE datasheet_spec_overrides (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  normalized_url VARCHAR(2048) NOT NULL,
                  datasheet_url TEXT NOT NULL,
                  field_name VARCHAR(255) NOT NULL,
                  display_label TEXT NULL,
                  value TEXT NULL,
                  normalized_value TEXT NULL,
                  unit VARCHAR(64) NULL,
                  value_kind VARCHAR(64) NULL,
                  comparator VARCHAR(64) NULL,
                  source_label TEXT NULL,
                  source_text TEXT NULL,
                  old_value TEXT NULL,
                  old_normalized_value TEXT NULL,
                  note TEXT NULL,
                  is_deleted BOOLEAN NOT NULL DEFAULT 0,
                  revision INTEGER NOT NULL DEFAULT 1,
                  source_kind VARCHAR(64) NULL,
                  confidence FLOAT NULL,
                  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )

    init_db(engine)
    override_columns = {column["name"] for column in inspect(engine).get_columns("datasheet_spec_overrides")}
    assert "page_number" in override_columns
    assert "text_anchor" in override_columns
    assert "rects_json" in override_columns

    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_datasheet_spec_overrides(
            [
                DatasheetSpecOverrideInsertData(
                    datasheet_url="https://example.com/camera.pdf",
                    field_name="resolution",
                    value="4MP",
                    page_number=2,
                    text_anchor="Resolution",
                    rects_json="[{}]",
                )
            ]
        )

        override_map = repo.get_datasheet_spec_override_map(["https://example.com/camera.pdf"])
        override = override_map["https://example.com/camera.pdf"][0]
        assert override.page_number == 2
        assert override.text_anchor == "Resolution"
        assert override.rects_json == "[{}]"


def test_init_db_for_web_server_skips_create_all_when_schema_is_ready(monkeypatch) -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)

    def _unexpected_create_all(*args, **kwargs):
        raise AssertionError("create_all should not run when schema is already ready")

    monkeypatch.setattr(Base.metadata, "create_all", _unexpected_create_all)
    result = init_db_for_web_server(engine)
    assert result["fast_path"] is True
    assert result["missing_table_count"] == 0
    assert result["missing_legacy_column_count"] == 0


def test_init_db_for_web_server_falls_back_to_full_bootstrap_when_schema_is_incomplete() -> None:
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

    result = init_db_for_web_server(engine)
    assert result["fast_path"] is False
    assert result["bootstrap_seconds"] >= 0
    columns = {column["name"] for column in inspect(engine).get_columns("tbmt_hardware")}
    assert "raw_extracted_text" in columns
    assert "spec_extractor_version" in columns
    assert "suppliers" in columns
    assert "datasheet_normalized_specs" in inspect(engine).get_table_names()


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


def test_repository_upserts_and_reads_datasheet_raw_text_cache() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    raw_text="RAW TEXT A",
                )
            ]
        )
        assert inserted == 1

        updated = repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/spec-a.pdf/",
                    raw_text="RAW TEXT A v2",
                )
            ]
        )
        assert updated == 1

        rows = session.query(DatasheetTextCache).all()
        assert len(rows) == 1
        assert rows[0].normalized_url == "https://example.com/spec-a.pdf"

        raw_map = repo.get_datasheet_raw_text_map(["https://example.com/spec-a.pdf"], max_chars=12000)
    assert raw_map == {"https://example.com/spec-a.pdf": "RAW TEXT A v2"}


def test_repository_reads_datasheet_raw_text_cache_in_batches() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserts = [
            DatasheetTextCacheInsertData(
                datasheet_url=f"https://example.com/spec-{index}.pdf",
                raw_text=f"RAW {index}",
            )
            for index in range(1105)
        ]
        inserted = repo.upsert_datasheet_text_cache(inserts)
        assert inserted == 1105

        raw_map = repo.get_datasheet_raw_text_map(
            [f"https://example.com/spec-{index}.pdf" for index in range(1105)],
            max_chars=0,
        )

    assert len(raw_map) == 1105
    assert raw_map["https://example.com/spec-0.pdf"] == "RAW 0"
    assert raw_map["https://example.com/spec-1104.pdf"] == "RAW 1104"


def test_repository_dedupes_localized_icecat_html_urls_in_datasheet_cache() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08",
                    raw_text="RAW TEXT A",
                )
            ]
        )
        assert inserted == 1

        updated = repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://coc.icecat.biz/en/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08/",
                    raw_text="RAW TEXT B",
                )
            ]
        )
        assert updated == 1

        rows = session.query(DatasheetTextCache).all()
        assert len(rows) == 1
        assert rows[0].normalized_url == "https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08"

        raw_map = repo.get_datasheet_raw_text_map(
            ["https://coc.icecat.biz/vi/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08"],
            max_chars=12000,
        )

    assert raw_map == {"https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08": "RAW TEXT B"}


def test_repository_reads_normalized_specs_for_localized_icecat_html_url() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08",
                    specs_json=(
                        '[{"field_name":"resolution","display_label":"Resolution","value":"2880 x 1620 pixels",'
                        '"normalized_value":"2880 x 1620 pixels","value_kind":"enum","comparator":"exact"}]'
                    ),
                    product_type="Camera",
                    entry_count=1,
                    source_kind="backfill_structured_specs",
                    content_hash="norm-hash-4b15",
                )
            ]
        )
        assert inserted == 1

        spec_map = repo.get_datasheet_normalized_spec_map(
            ["https://coc.icecat.biz/en/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08/"]
        )

    assert spec_map == {
        "https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08": [
            {
                "field_name": "resolution",
                "display_label": "Resolution",
                "value": "2880 x 1620 pixels",
                "normalized_value": "2880 x 1620 pixels",
                "value_kind": "enum",
                "comparator": "exact",
            }
        ]
    }


def test_repository_expands_video_recorder_scope_to_storage_device() -> None:
    assert TbmtHardwareRepository._expand_product_type_scope("Video recorder") == (
        "Video recorder",
        "Storage device",
    )


def test_repository_expands_measurement_instrument_scope_to_related_catalog_types() -> None:
    assert TbmtHardwareRepository._expand_product_type_scope("Measurement instrument") == (
        "Measurement instrument",
        "Camera",
        "Electrical equipment",
        "PCB & electronic board",
    )


def test_repository_expands_computer_accessory_scope_to_computer() -> None:
    assert TbmtHardwareRepository._expand_product_type_scope("Computer accessory") == (
        "Computer accessory",
        "Computer",
    )


def test_repository_upserts_and_prefers_datasheet_metadata_table() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="META-VEC-1",
                    ma_tbmt="TBMT-META",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="Short camera name",
                    datasheet_url="https://example.com/camera.pdf",
                    content="camera spec",
                    embedding="[0.1,0.2,0.3]",
                )
            ]
        )
        inserted = repo.upsert_datasheet_metadata(
            [
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/camera.pdf",
                    product_type="Camera",
                    product_subtype="surveillance_camera",
                    supplier="Axis Communications",
                    product_name="AXIS P3265-LVE Outdoor Dome Camera",
                    model_hint="P3265-LVE",
                    capabilities=("camera_capture", "night_vision"),
                    secondary_product_types=("Camera accessory",),
                    source_kind="vendor_catalog",
                    content_hash="abc123",
                )
            ]
        )
        assert inserted == 1

        rows = session.query(DatasheetMetadata).all()
        assert len(rows) == 1
        assert rows[0].product_subtype == "surveillance_camera"
        assert rows[0].model_hint == "P3265-LVE"
        assert rows[0].capabilities_json == '["camera_capture", "night_vision"]'
        assert rows[0].secondary_product_types_json == '["Camera accessory"]'
        assert rows[0].source_kind == "vendor_catalog"
        assert rows[0].content_hash == "abc123"

        metadata_map = repo.get_datasheet_metadata_map(["https://example.com/camera.pdf"])

    assert metadata_map == {
        "https://example.com/camera.pdf": {
            "product_name": "AXIS P3265-LVE Outdoor Dome Camera",
            "supplier": "Axis Communications",
            "product_subtype": "surveillance_camera",
            "capabilities": ["camera_capture", "night_vision"],
            "secondary_product_types": ["Camera accessory"],
        }
    }


def test_repository_lists_original_datasheet_urls_and_cached_raw_text_urls() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="URLS-1",
                    ma_tbmt="TBMT-URLS",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec A",
                    datasheet_url="https://Example.com/Spec-A.pdf",
                    content="summary a",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.insert_record(
            TbmtInsertData(
                ma_tbmt="TBMT-URLS-2",
                title="Spec list",
                product_type="Monitor",
                technical_spec_text="spec",
                matched_product_name=None,
                datasheet_url="https://Example.com/Spec-B.pdf https://example.com/spec-a.pdf",
                source_url="https://example.com/tbmt",
            )
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/spec-b.pdf",
                    raw_text="RAW TEXT B",
                )
            ]
        )

        assert repo.list_datasheet_urls() == [
            "https://Example.com/Spec-A.pdf",
            "https://Example.com/Spec-B.pdf",
        ]
        assert repo.list_cached_datasheet_raw_text_urls() == {"https://example.com/spec-b.pdf"}


def test_repository_lists_datasheet_metadata_seed_items_from_vectors() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="SEED-1",
                    ma_tbmt="TBMT-SEED",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://example.com/camera.pdf",
                    content="camera spec",
                    embedding="[0.1,0.2]",
                ),
                ProductVectorInsertData(
                    vector_key="SEED-2",
                    ma_tbmt="TBMT-SEED",
                    device_index=2,
                    product_type="Camera",
                    supplier="",
                    product_name="AXIS P3265-LVE Outdoor Dome Camera",
                    datasheet_url="https://example.com/camera.pdf",
                    content="camera spec 2",
                    embedding="[0.3,0.4]",
                ),
            ]
        )

        items = repo.list_datasheet_metadata_seed_items()

    assert items == [
        DatasheetMetadataInsertData(
            datasheet_url="https://example.com/camera.pdf",
            product_type="Camera",
            supplier="Axis",
            product_name="AXIS P3265-LVE Outdoor Dome Camera",
            model_hint=None,
            source_kind="vector_index",
            content_hash=None,
        )
    ]


def test_repository_upserts_and_reads_datasheet_structured_specs() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    entry_count=2,
                    specs_json='[{"label":"Brightness","value":"500 nits","normalized_label":"brightness"}]',
                    source_kind="vendor_catalog",
                    content_hash="hash-a",
                )
            ]
        )
        assert inserted == 1

        updated = repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf/",
                    product_type="Monitor",
                    entry_count=1,
                    specs_json='[{"label":"Resolution","value":"3840 x 2160","normalized_label":"resolution"}]',
                    source_kind="backfill_raw_text",
                    content_hash="hash-b",
                )
            ]
        )
        assert updated == 1

        rows = session.query(DatasheetStructuredSpec).all()
        assert len(rows) == 1
        assert rows[0].content_hash == "hash-b"
        assert rows[0].entry_count == 1

        spec_map = repo.get_datasheet_structured_spec_map(["https://example.com/spec-a.pdf"])
        hash_map = repo.list_datasheet_structured_spec_hashes()

    assert spec_map == {
        "https://example.com/spec-a.pdf": [
            {
                "label": "Resolution",
                "value": "3840 x 2160",
                "normalized_label": "resolution",
            }
        ]
    }
    assert hash_map == {"https://example.com/spec-a.pdf": "hash-b"}


def test_repository_upserts_and_reads_datasheet_normalized_specs() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    entry_count=2,
                    specs_json='[{"field_name":"screen_size_inch","display_label":"Screen Size","value":"27 inch","normalized_value":"27","value_kind":"number","comparator":"numeric_exactish","unit":"inch"}]',
                    source_kind="backfill_structured_specs",
                    content_hash="norm-hash-a",
                )
            ]
        )
        assert inserted == 1

        updated = repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf/",
                    product_type="Monitor",
                    entry_count=1,
                    specs_json='[{"field_name":"resolution","display_label":"Resolution","value":"3840 x 2160","normalized_value":"3840 x 2160","value_kind":"enum","comparator":"exact"}]',
                    source_kind="vendor_catalog",
                    content_hash="norm-hash-b",
                )
            ]
        )
        assert updated == 1

        rows = session.query(DatasheetNormalizedSpec).all()
        assert len(rows) == 1
        assert rows[0].content_hash == "norm-hash-b"
        assert rows[0].entry_count == 1

        spec_map = repo.get_datasheet_normalized_spec_map(["https://example.com/spec-a.pdf"])
        hash_map = repo.list_datasheet_normalized_spec_hashes()

    assert spec_map == {
        "https://example.com/spec-a.pdf": [
            {
                "field_name": "resolution",
                "display_label": "Resolution",
                "value": "3840 x 2160",
                "normalized_value": "3840 x 2160",
                "value_kind": "enum",
                "comparator": "exact",
            }
        ]
    }
    assert hash_map == {"https://example.com/spec-a.pdf": "norm-hash-b"}


def test_repository_replaces_and_reads_tbmt_normalized_specs() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.replace_tbmt_normalized_specs(
            ma_tbmt="TBMT-001",
            items=[
                TbmtNormalizedSpecInsertData(
                    ma_tbmt="TBMT-001",
                    device_index=1,
                    device_label="Monitor 27 inch",
                    product_type="Monitor",
                    technical_spec_text="Brightness: 300 nits",
                    entry_count=1,
                    specs_json='[{"field_name":"brightness_nits","display_label":"Brightness","value":"300 nits","normalized_value":"300","value_kind":"number","comparator":"numeric_min","unit":"nits"}]',
                    source_kind="tbmt_device_block",
                    content_hash="tbmt-hash-a",
                )
            ],
        )
        assert inserted == 1

        updated = repo.replace_tbmt_normalized_specs(
            ma_tbmt="TBMT-001",
            items=[
                TbmtNormalizedSpecInsertData(
                    ma_tbmt="TBMT-001",
                    device_index=2,
                    device_label="Monitor 32 inch",
                    product_type="Monitor",
                    technical_spec_text="Resolution: 3840 x 2160",
                    entry_count=1,
                    specs_json='[{"field_name":"resolution","display_label":"Resolution","value":"3840 x 2160","normalized_value":"3840 x 2160","value_kind":"enum","comparator":"exact"}]',
                    source_kind="tbmt_device_block",
                    content_hash="tbmt-hash-b",
                )
            ],
        )
        assert updated == 1

        rows = session.query(TbmtNormalizedSpec).order_by(TbmtNormalizedSpec.device_index.asc()).all()
        assert len(rows) == 1
        assert rows[0].device_index == 2
        assert rows[0].content_hash == "tbmt-hash-b"

        spec_map = repo.get_tbmt_normalized_spec_map("TBMT-001")

    assert spec_map == {
        2: [
            {
                "field_name": "resolution",
                "display_label": "Resolution",
                "value": "3840 x 2160",
                "normalized_value": "3840 x 2160",
                "value_kind": "enum",
                "comparator": "exact",
            }
        ]
    }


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


def test_repository_get_datasheet_metadata_map_returns_product_name_and_supplier() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="META-1",
                    ma_tbmt="TBMT-META",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3265-LVE",
                    datasheet_url="https://example.com/camera.pdf",
                    content="camera spec",
                    embedding="[0.1,0.2,0.3]",
                ),
                ProductVectorInsertData(
                    vector_key="META-2",
                    ma_tbmt="TBMT-META",
                    device_index=2,
                    product_type="Camera",
                    supplier="",
                    product_name="AXIS P3265-LVE Outdoor Dome Camera",
                    datasheet_url="https://example.com/camera.pdf",
                    content="camera spec v2",
                    embedding="[0.2,0.2,0.2]",
                ),
            ]
        )

        metadata_map = repo.get_datasheet_metadata_map(["https://example.com/camera.pdf"])

    assert metadata_map == {
        "https://example.com/camera.pdf": {
            "product_name": "AXIS P3265-LVE Outdoor Dome Camera",
            "supplier": "Axis",
        }
    }


def test_repository_get_datasheet_metadata_map_returns_composite_metadata_fields() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_datasheet_metadata(
            [
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/baby-monitor.pdf",
                    product_type="Monitor",
                    product_subtype="baby_monitor",
                    supplier="VTech",
                    product_name="VTech DM1211 video baby monitor",
                    capabilities=("video_monitoring", "two_way_audio"),
                    secondary_product_types=("Camera",),
                )
            ]
        )

        metadata_map = repo.get_datasheet_metadata_map(["https://example.com/baby-monitor.pdf"])

    assert metadata_map == {
        "https://example.com/baby-monitor.pdf": {
            "product_name": "VTech DM1211 video baby monitor",
            "supplier": "VTech",
            "product_subtype": "baby_monitor",
            "capabilities": ["video_monitoring", "two_way_audio"],
            "secondary_product_types": ["Camera"],
        }
    }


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


def test_repository_search_product_vector_matches_expands_camera_accessory_scope_to_camera() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        indexer = SimpleVectorIndexer(dimensions=64)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="VEC-CAM-MOUNT-AXIS",
                    ma_tbmt="CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS T91G61 Wall Mount",
                    datasheet_url="https://www.axis.com/t91g61.pdf",
                    content="camera wall mount bracket outdoor",
                    embedding=SimpleVectorIndexer._to_embedding_json(
                        indexer.embed_text("camera wall mount bracket outdoor")
                    ),
                ),
            ]
        )

        results = repo.search_product_vector_matches(
            query_embedding=indexer.embed_text("camera wall mount bracket outdoor"),
            product_type="Camera accessory",
            min_score=0.0,
            top_k=5,
        )

        assert len(results) == 1
        assert results[0].product_name == "AXIS T91G61 Wall Mount"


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
def test_repository_upserts_and_reads_datasheet_spec_overrides() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    url = "https://example.com/camera.pdf"
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.upsert_datasheet_spec_overrides(
            [
                DatasheetSpecOverrideInsertData(
                    datasheet_url=url,
                    field_name="resolution",
                    display_label="Resolution",
                    value="4MP",
                    normalized_value="4MP",
                    revision=1,
                    source_kind="manual",
                )
            ]
        )
        assert inserted == 1

        override_map = repo.get_datasheet_spec_override_map([url])
        assert "https://example.com/camera.pdf" in override_map
        overrides = override_map["https://example.com/camera.pdf"]
        assert len(overrides) == 1
        assert overrides[0].field_name == "resolution"
        assert overrides[0].value == "4MP"


def test_repository_merges_effective_datasheet_normalized_specs() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    url = "https://example.com/camera.pdf"
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)

        # 1. Thêm generated spec
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url=url,
                    specs_json='[{"field_name":"resolution","display_label":"Resolution","value":"2MP"}]',
                )
            ]
        )

        # 2. Thêm override cho resolution và thêm field mới
        repo.upsert_datasheet_spec_overrides(
            [
                DatasheetSpecOverrideInsertData(
                    datasheet_url=url,
                    field_name="resolution",
                    display_label="Resolution",
                    value="4MP",
                    normalized_value="4MP",
                ),
                DatasheetSpecOverrideInsertData(
                    datasheet_url=url,
                    field_name="new_field",
                    display_label="New Field",
                    value="New Value",
                ),
            ]
        )

        # 3. Thêm tombstone xóa một generated spec khác (giả sử có)
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url=url,
                    specs_json='[{"field_name":"resolution","display_label":"Resolution","value":"2MP"},{"field_name":"to_delete","display_label":"To Delete","value":"Old"}]',
                )
            ]
        )
        repo.upsert_datasheet_spec_overrides(
            [
                DatasheetSpecOverrideInsertData(
                    datasheet_url=url,
                    field_name="to_delete",
                    is_deleted=True,
                )
            ]
        )

        effective_map = repo.get_effective_datasheet_normalized_spec_map([url])
        specs = effective_map["https://example.com/camera.pdf"]

        assert specs["resolution"]["value"] == "4MP"
        assert specs["new_field"]["value"] == "New Value"
        assert "to_delete" not in specs


def test_repository_inserts_and_lists_datasheet_spec_override_events() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    url = "https://example.com/camera.pdf"
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.insert_datasheet_spec_override_events(
            [
                DatasheetSpecOverrideEventInsertData(
                    datasheet_url=url,
                    field_name="resolution",
                    action="upsert",
                    revision=1,
                    new_payload_json='{"value":"4MP"}',
                ),
                DatasheetSpecOverrideEventInsertData(
                    datasheet_url=url,
                    field_name="resolution",
                    action="upsert",
                    revision=2,
                    previous_payload_json='{"value":"4MP"}',
                    new_payload_json='{"value":"8MP"}',
                ),
            ]
        )
        assert inserted == 2

        events = repo.list_datasheet_spec_override_events(url)
        assert len(events) == 2
        assert events[0].revision == 2
        assert events[1].revision == 1


def test_repository_manages_datasheet_pdf_exports() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    url = "https://example.com/camera.pdf"
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        export_id = repo.insert_datasheet_pdf_export(
            DatasheetPdfExportInsertData(
                datasheet_url=url,
                override_revision=1,
                exported_file_name="camera_v1.pdf",
                pdf_bytes=b"PDF CONTENT",
                pdf_size_bytes=11,
                pdf_mime_type="application/pdf",
            )
        )
        assert export_id > 0

        exports = repo.list_datasheet_pdf_exports(url)
        assert len(exports) == 1
        assert exports[0].exported_file_name == "camera_v1.pdf"
        # list_datasheet_pdf_exports không nên có pdf_bytes
        assert not hasattr(exports[0], "pdf_bytes")

        blob_record = repo.get_datasheet_pdf_export(export_id)
        assert blob_record is not None
        assert blob_record.pdf_bytes == b"PDF CONTENT"

        latest = repo.get_latest_datasheet_pdf_export(url)
        assert latest is not None
        assert latest.id == export_id


def test_repository_gets_next_datasheet_spec_revision() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)

    url = "https://example.com/camera.pdf"
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        assert repo.get_next_datasheet_spec_revision(url) == 1

        repo.upsert_datasheet_spec_overrides(
            [
                DatasheetSpecOverrideInsertData(
                    datasheet_url=url,
                    field_name="f1",
                    revision=5,
                )
            ]
        )
        assert repo.get_next_datasheet_spec_revision(url) == 6
