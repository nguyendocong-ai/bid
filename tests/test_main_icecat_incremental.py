from __future__ import annotations

from collections import deque
import json

import pytest

pytest.importorskip("sqlalchemy")

from src.db.models import ProductVectorIndex
from src.db.session import build_engine, build_session_factory, init_db
from src.main import (
    _format_missing_dependency_message,
    _load_icecat_items_for_index,
    build_icecat_catalog,
)
from src.services import icecat_catalog
from src.services.icecat_catalog import IcecatRawCatalogItem


def _make_item(*, product_id: str, product_name: str, datasheet_url: str, spec_text: str) -> IcecatRawCatalogItem:
    return IcecatRawCatalogItem(
        product_id=product_id,
        brand="Acme",
        category="Computer Monitors",
        product_name=product_name,
        datasheet_url=datasheet_url,
        spec_text=spec_text,
    )


def test_build_icecat_catalog_incremental_appends_without_deleting(monkeypatch, tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'icecat.db').as_posix()}"
    monkeypatch.setenv("TBMT_DATABASE_URL", database_url)
    monkeypatch.setenv("TBMT_VECTOR_EMBEDDING_DIMENSIONS", "64")

    run_payloads = deque(
        [
            [
                _make_item(
                    product_id="100",
                    product_name="Acme UltraView 100",
                    datasheet_url="https://icecat.biz/rest/product-pdf?productId=100&lang=en",
                    spec_text="27 inch monitor full hd",
                ),
                _make_item(
                    product_id="200",
                    product_name="Acme UltraView 200",
                    datasheet_url="https://icecat.biz/rest/product-pdf?productId=200&lang=en",
                    spec_text="32 inch monitor 4k",
                ),
            ],
            [
                _make_item(
                    product_id="200",
                    product_name="Acme UltraView 200 Rev2",
                    datasheet_url="https://icecat.biz/rest/product-pdf?productId=200&lang=en",
                    spec_text="32 inch monitor 4k usb-c",
                ),
                _make_item(
                    product_id="300",
                    product_name="Acme UltraView 300",
                    datasheet_url="https://icecat.biz/rest/product-pdf?productId=300&lang=en",
                    spec_text="43 inch monitor 4k",
                ),
            ],
        ]
    )

    def fake_crawl_open_icecat_catalog_raw(**kwargs):  # noqa: ANN003
        items = run_payloads.popleft()
        return {
            "source": "Open Icecat",
            "items": items,
            "items_count": len(items),
            "entries_scanned": len(items),
            "entries_fetch_failed": 0,
            "entries_parse_failed": 0,
            "entries_unclassified": 0,
            "entries_filtered_by_keyword": 0,
            "entries_filtered_by_rule": 0,
            "index_entries_total": len(items),
            "index_entries_limit": len(items),
            "index_entries_truncated": False,
        }

    monkeypatch.setattr(icecat_catalog, "crawl_open_icecat_catalog_raw", fake_crawl_open_icecat_catalog_raw)

    first_result = build_icecat_catalog(
        incremental_mode=False,
        max_products=10,
        max_index_entries=10,
        timeout_seconds=5,
        max_workers=1,
    )
    second_result = build_icecat_catalog(
        incremental_mode=True,
        max_products=10,
        max_index_entries=10,
        timeout_seconds=5,
        max_workers=1,
    )

    assert first_result["items_indexed"] == 2
    assert first_result["rows_deleted_before_rebuild"] == 0
    assert isinstance(first_result["crawl_elapsed_seconds"], float)
    assert isinstance(first_result["classify_elapsed_seconds"], float)
    assert isinstance(first_result["index_elapsed_seconds"], float)
    assert first_result["crawl_elapsed_seconds"] >= 0
    assert first_result["classify_elapsed_seconds"] >= 0
    assert first_result["index_elapsed_seconds"] >= 0
    assert isinstance(first_result["elapsed_seconds"], float)
    assert first_result["elapsed_seconds"] >= 0
    assert second_result["incremental_mode"] is True
    assert second_result["rows_deleted_before_rebuild"] == 0
    assert second_result["existing_rows_before_append"] == 2
    assert second_result["existing_items_reused"] == 1
    assert second_result["new_items_appended"] == 1
    assert second_result["vector_rows_upserted"] == 2
    assert isinstance(second_result["crawl_elapsed_seconds"], float)
    assert isinstance(second_result["classify_elapsed_seconds"], float)
    assert isinstance(second_result["index_elapsed_seconds"], float)
    assert second_result["crawl_elapsed_seconds"] >= 0
    assert second_result["classify_elapsed_seconds"] >= 0
    assert second_result["index_elapsed_seconds"] >= 0
    assert isinstance(second_result["elapsed_seconds"], float)
    assert second_result["elapsed_seconds"] >= 0

    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        rows = (
            session.query(ProductVectorIndex)
            .filter(ProductVectorIndex.ma_tbmt == "ICECAT-CATALOG")
            .order_by(ProductVectorIndex.device_index.asc())
            .all()
        )
        assert len(rows) == 3
        assert [row.device_index for row in rows] == [1, 2, 3]
        assert rows[0].product_name == "Acme UltraView 100"
        assert rows[1].product_name == "Acme UltraView 200 Rev2"
        assert rows[2].product_name == "Acme UltraView 300"
        assert rows[1].datasheet_url == "https://icecat.biz/rest/product-pdf?productId=200&lang=en"
    engine.dispose()


def test_load_icecat_items_for_index_auto_classifies_when_classified_missing(tmp_path) -> None:
    raw_path = tmp_path / "icecat_raw_items.json"
    classified_path = tmp_path / "icecat_catalog_items.json"
    raw_payload = {
        "source": "Open Icecat",
        "items": [
            {
                "product_id": "100",
                "brand": "Acme",
                "category": "Computer Monitors",
                "product_name": "Acme UltraView 100",
                "datasheet_url": "https://icecat.biz/rest/product-pdf?productId=100&lang=en",
                "spec_text": "27 inch monitor full hd",
            }
        ],
    }
    raw_path.write_text(json.dumps(raw_payload), encoding="utf-8")

    classify_result, items = _load_icecat_items_for_index(
        classified_input_path=str(classified_path),
        raw_input_path=str(raw_path),
        classified_output_path=str(classified_path),
    )

    assert classify_result is not None
    assert classify_result["items_count"] == 1
    assert len(items) == 1
    assert items[0].product_type == "Monitor"
    assert classified_path.is_file()


def test_load_icecat_items_for_index_raises_clear_error_when_no_input_files(tmp_path) -> None:
    classified_path = tmp_path / "missing_classified.json"
    raw_path = tmp_path / "missing_raw.json"

    with pytest.raises(FileNotFoundError) as exc_info:
        _load_icecat_items_for_index(
            classified_input_path=str(classified_path),
            raw_input_path=str(raw_path),
            classified_output_path=str(classified_path),
        )

    message = str(exc_info.value)
    assert "Khong tim thay file Icecat de index" in message
    assert "--crawl-icecat-raw" in message
    assert "--classify-icecat" in message


def test_format_missing_dependency_message_for_external_module() -> None:
    exc = ModuleNotFoundError("No module named 'sqlalchemy'")
    exc.name = "sqlalchemy"

    message = _format_missing_dependency_message(exc)

    assert message is not None
    assert "sqlalchemy" in message
    assert "bidding-env" in message
