from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from src.db.repository import TbmtHardwareRepository, TbmtInsertData, TbmtQueryFilters
from src.db.session import build_engine, build_session_factory, init_db


def _make_repo() -> TbmtHardwareRepository:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)
    session = session_factory()
    repo = TbmtHardwareRepository(session)
    repo.insert_record(
        TbmtInsertData(
            ma_tbmt="TBMT-001",
            title="Camera procurement",
            product_type="Camera",
            technical_spec_text="4MP 30fps 12V",
            matched_product_name="AXIS P3265",
            datasheet_url="https://axis.example/datasheet.pdf",
            suppliers="Camera: Axis, Hikvision",
            source_url="https://example.com/1",
        )
    )
    repo.insert_record(
        TbmtInsertData(
            ma_tbmt="TBMT-002",
            title="Switch procurement",
            product_type="Network switch",
            technical_spec_text="24 port 1Gbps",
            matched_product_name="C9200",
            datasheet_url=None,
            suppliers="Network switch: Cisco, HPE Aruba",
            source_url="https://example.com/2",
        )
    )
    repo.insert_record(
        TbmtInsertData(
            ma_tbmt="TBMT-003",
            title="Camera expansion",
            product_type="Camera",
            technical_spec_text="2MP 25fps",
            matched_product_name=None,
            datasheet_url=None,
            suppliers=None,
            source_url="https://example.com/3",
        )
    )
    return repo


def test_repository_list_records_with_filters() -> None:
    repo = _make_repo()
    items, total = repo.list_records(
        filters=TbmtQueryFilters(product_type="Camera"),
        page=1,
        page_size=10,
    )
    assert total == 2
    assert all(item.product_type == "Camera" for item in items)


def test_repository_pagination_and_get_by_id() -> None:
    repo = _make_repo()
    items, total = repo.list_records(filters=TbmtQueryFilters(), page=1, page_size=2)
    assert total == 3
    assert len(items) == 2

    detail = repo.get_by_id(items[0].id)
    assert detail is not None
    assert detail.ma_tbmt.startswith("TBMT-")
    assert "suppliers" in detail.to_dict()
