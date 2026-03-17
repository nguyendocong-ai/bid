from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select

from src.ai.product_matcher import ProductMatcher
from src.ai.spec_extractor import TECHNICAL_SPEC_EXTRACTOR_VERSION
from src.db.models import TbmtHardware
from src.db.repository import TbmtHardwareRepository, TbmtInsertData
from src.db.session import build_engine, build_session_factory, init_db
from src.main import backfill_derived_fields


def test_backfill_derived_fields_reextracts_from_stored_source_text(monkeypatch, tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'backfill.db').as_posix()}"
    monkeypatch.setenv("TBMT_DATABASE_URL", database_url)
    monkeypatch.setenv("TBMT_VECTOR_INDEX_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setattr(
        ProductMatcher,
        "discover_suppliers_by_product_type",
        lambda self, product_type: (),
    )

    raw_text = """
    2. Yeu cau ky thuat
    2.2 Yeu cau cu the
    23 Khac phuc he thong
    Camera cu
    24 Cau hinh, tich hop, huong dan, dao tao
    Cau hinh, tich hop, dao tao su dung
    25 Phan mem VMS - Chuc nang:
    + Quan ly truy cap: Quan ly quyen kiem soat truy cap
    26 Phan mem HRM
    + Cap nhat vao danh sach phong ban
    27 Camera Dome
    - Do phan giai: 2 megapixel
    - Cam bien hinh anh: 1/2.7 Progressive Scan CMOS
    """.strip()

    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.insert_record(
            TbmtInsertData(
                ma_tbmt="TBMT-BACKFILL-001",
                title="Mua camera",
                product_type="Hardware equipment",
                technical_spec_text=(
                    "25 Phan mem VMS - Chuc nang:\n"
                    "+ Quan ly truy cap: Quan ly quyen kiem soat truy cap\n"
                    "26 Phan mem HRM\n"
                    "+ Cap nhat vao danh sach phong ban\n"
                    "27 Camera Dome\n"
                    "- Do phan giai: 2 megapixel"
                ),
                matched_product_name=None,
                datasheet_url=None,
                source_url="https://example.com/tbmt-backfill-001",
                raw_extracted_text=raw_text,
                spec_extractor_version=0,
            )
        )
        assert inserted is True
    engine.dispose()

    result = backfill_derived_fields(only_outdated=True)

    assert result["updated_records"] == 1
    assert result["spec_extractor_version"] == TECHNICAL_SPEC_EXTRACTOR_VERSION

    engine = build_engine(database_url)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        row = session.execute(
            select(TbmtHardware).where(TbmtHardware.ma_tbmt == "TBMT-BACKFILL-001")
        ).scalar_one()
        assert row.product_type == "Camera"
        assert row.spec_extractor_version == TECHNICAL_SPEC_EXTRACTOR_VERSION
        assert row.raw_extracted_text == raw_text
        assert "25 Phan mem VMS - Chuc nang:" not in row.technical_spec_text
        assert "Quan ly truy cap: Quan ly quyen kiem soat truy cap" not in row.technical_spec_text
        assert "26 Phan mem HRM" not in row.technical_spec_text
        assert "Cap nhat vao danh sach phong ban" not in row.technical_spec_text
        assert "27 Camera Dome" in row.technical_spec_text
    engine.dispose()
