from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from src.db.repository import TbmtHardwareRepository, TbmtInsertData
from src.db.session import build_engine, build_session_factory, init_db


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
