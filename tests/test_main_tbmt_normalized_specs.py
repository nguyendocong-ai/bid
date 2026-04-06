from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select

from src.db.models import TbmtNormalizedSpec
from src.db.repository import TbmtHardwareRepository, TbmtInsertData
from src.db.session import build_engine, build_session_factory, init_db
from src.main import backfill_tbmt_normalized_specs


def test_backfill_tbmt_normalized_specs_persists_monitor_rows(monkeypatch, tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'tbmt-normalized.db').as_posix()}"
    monkeypatch.setenv("TBMT_DATABASE_URL", database_url)

    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.insert_record(
            TbmtInsertData(
                ma_tbmt="TBMT-NORM-001",
                title="Mua man hinh",
                product_type="Monitor",
                technical_spec_text=(
                    "1 Man hinh chuyen dung\n"
                    "- Kich thuoc: 27 inch\n"
                    "- Do phan giai: 3840 x 2160\n"
                    "- Do sang: 500 nits\n"
                    "- Ket noi: 2 x HDMI, 1 x USB-C"
                ),
                matched_product_name=None,
                datasheet_url=None,
                source_url="https://example.com/tbmt-norm-001",
                raw_extracted_text=(
                    "1 Man hinh chuyen dung\n"
                    "- Kich thuoc: 27 inch\n"
                    "- Do phan giai: 3840 x 2160\n"
                    "- Do sang: 500 nits\n"
                    "- Ket noi: 2 x HDMI, 1 x USB-C"
                ),
                spec_extractor_version=1,
            )
        )
        assert inserted is True
    engine.dispose()

    result = backfill_tbmt_normalized_specs()

    assert result["total_records"] == 1
    assert result["processed_records"] == 1
    assert result["candidate_blocks"] >= 1
    assert result["normalized_written"] == 1
    assert result["empty_normalized"] == 0

    engine = build_engine(database_url)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        rows = session.execute(
            select(TbmtNormalizedSpec).where(TbmtNormalizedSpec.ma_tbmt == "TBMT-NORM-001")
        ).scalars().all()

    assert len(rows) == 1
    assert rows[0].product_type == "Monitor"
    assert rows[0].entry_count > 0
    assert "screen_size_inch" in (rows[0].specs_json or "")
    assert "brightness_nits" in (rows[0].specs_json or "")
    engine.dispose()


def test_backfill_tbmt_normalized_specs_persists_camera_rows(monkeypatch, tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'tbmt-camera-normalized.db').as_posix()}"
    monkeypatch.setenv("TBMT_DATABASE_URL", database_url)

    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.insert_record(
            TbmtInsertData(
                ma_tbmt="TBMT-NORM-CAM-001",
                title="Mua camera ip",
                product_type="Camera",
                technical_spec_text=(
                    "1 Camera IP\n"
                    "- Cam bien: 1/2.8\" Progressive Scan CMOS\n"
                    "- Do phan giai: 4 MP\n"
                    "- Do nhay sang: 0.005 Lux\n"
                    "- Do dai tieu cu: 2.8 mm\n"
                    "- Hong ngoai (IR): 30 m\n"
                    "- Toc do khung hinh: 30 fps\n"
                    "- Chong nguoc sang: 120 dB WDR\n"
                    "- Tieu chuan bao ve: IP67 & IK10\n"
                    "- Tieu chuan PoE: IEEE 802.3af"
                ),
                matched_product_name=None,
                datasheet_url=None,
                source_url="https://example.com/tbmt-norm-camera-001",
                raw_extracted_text=(
                    "1 Camera IP\n"
                    "- Cam bien: 1/2.8\" Progressive Scan CMOS\n"
                    "- Do phan giai: 4 MP\n"
                    "- Do nhay sang: 0.005 Lux\n"
                    "- Do dai tieu cu: 2.8 mm\n"
                    "- Hong ngoai (IR): 30 m\n"
                    "- Toc do khung hinh: 30 fps\n"
                    "- Chong nguoc sang: 120 dB WDR\n"
                    "- Tieu chuan bao ve: IP67 & IK10\n"
                    "- Tieu chuan PoE: IEEE 802.3af"
                ),
                spec_extractor_version=1,
            )
        )
        assert inserted is True
    engine.dispose()

    result = backfill_tbmt_normalized_specs()

    assert result["total_records"] == 1
    assert result["processed_records"] == 1
    assert result["candidate_blocks"] >= 1
    assert result["normalized_written"] == 1
    assert result["empty_normalized"] == 0

    engine = build_engine(database_url)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        rows = session.execute(
            select(TbmtNormalizedSpec).where(TbmtNormalizedSpec.ma_tbmt == "TBMT-NORM-CAM-001")
        ).scalars().all()

    assert len(rows) == 1
    assert rows[0].product_type == "Camera"
    assert rows[0].entry_count > 0
    assert "sensor_format" in (rows[0].specs_json or "")
    assert "poe_support" in (rows[0].specs_json or "")
    assert "protection_rating" in (rows[0].specs_json or "")
    engine.dispose()


def test_backfill_tbmt_normalized_specs_persists_server_rows(monkeypatch, tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{(tmp_path / 'tbmt-server-normalized.db').as_posix()}"
    monkeypatch.setenv("TBMT_DATABASE_URL", database_url)

    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        inserted = repo.insert_record(
            TbmtInsertData(
                ma_tbmt="TBMT-NORM-SRV-001",
                title="Mua may chu rack",
                product_type="Server",
                technical_spec_text=(
                    "1 May chu rack\n"
                    "- CPU: Intel Xeon Silver 4310\n"
                    "- Memory: 64 GB DDR4\n"
                    "- Hard Disks: 2 x 480 GB SSD\n"
                    "- Form Factor: Rack 2U\n"
                    "- Power: 800 W\n"
                    "- Bao hanh: 36 thang"
                ),
                matched_product_name=None,
                datasheet_url=None,
                source_url="https://example.com/tbmt-norm-server-001",
                raw_extracted_text=(
                    "1 May chu rack\n"
                    "- CPU: Intel Xeon Silver 4310\n"
                    "- Memory: 64 GB DDR4\n"
                    "- Hard Disks: 2 x 480 GB SSD\n"
                    "- Form Factor: Rack 2U\n"
                    "- Power: 800 W\n"
                    "- Bao hanh: 36 thang"
                ),
                spec_extractor_version=1,
            )
        )
        assert inserted is True
    engine.dispose()

    result = backfill_tbmt_normalized_specs()

    assert result["total_records"] == 1
    assert result["processed_records"] == 1
    assert result["candidate_blocks"] >= 1
    assert result["normalized_written"] == 1
    assert result["empty_normalized"] == 0

    engine = build_engine(database_url)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        rows = session.execute(
            select(TbmtNormalizedSpec).where(TbmtNormalizedSpec.ma_tbmt == "TBMT-NORM-SRV-001")
        ).scalars().all()

    assert len(rows) == 1
    assert rows[0].product_type == "Server"
    assert rows[0].entry_count > 0
    assert "cpu_model" in (rows[0].specs_json or "")
    assert "memory_ram_gb" in (rows[0].specs_json or "")
    assert "storage_capacity_gb" in (rows[0].specs_json or "")
    assert "warranty_months" in (rows[0].specs_json or "")
    engine.dispose()
