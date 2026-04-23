from __future__ import annotations

import csv
import json

from sqlalchemy import select

from src.db.models import (
    DatasheetMetadata,
    DatasheetNormalizedSpec,
    DatasheetStructuredSpec,
    ProductVectorIndex,
)
from src.db.repository import (
    DatasheetMetadataInsertData,
    DatasheetNormalizedSpecInsertData,
    DatasheetStructuredSpecInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorInsertData,
    TbmtHardwareRepository,
)
from src.db.session import build_engine, build_session_factory, init_db
from src.use_cases.workflows import backfill_datasheet_metadata, backfill_datasheet_normalized_specs


def test_backfill_datasheet_metadata_reclassifies_video_recorder_and_syncs_vector_rows(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-nvr",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Storage device",
                    supplier="Dahua",
                    product_name="WizSense NVR4108HS-EI",
                    datasheet_url="https://example.com/nvr.pdf",
                    content="summary nvr",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/nvr.pdf",
                    raw_text=(
                        "Icecat product: WizSense NVR4108HS-EI\n"
                        "Summary: Network video recorder with 8-channel IP video input\n"
                    ),
                )
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/nvr.pdf",
                    product_type="Storage device",
                    entry_count=1,
                    specs_json='[{"label":"Video input channels","value":"8 channels","normalized_label":"video_input_channels"}]',
                )
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/nvr.pdf",
                    product_type="Storage device",
                    entry_count=1,
                    specs_json='[{"field_name":"ip_camera_input_channels","value":"8 channels"}]',
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["metadata_written"] == 1
    assert result["reclassified_urls"] == 1
    assert result["vector_rows_synced"] == 1
    assert result["structured_rows_synced"] == 1
    assert result["normalized_rows_synced"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()
        structured = session.execute(select(DatasheetStructuredSpec)).scalar_one()
        normalized = session.execute(select(DatasheetNormalizedSpec)).scalar_one()

    assert metadata.product_type == "Video recorder"
    assert vector.product_type == "Video recorder"
    assert structured.product_type == "Video recorder"
    assert normalized.product_type == "Video recorder"


def test_backfill_datasheet_metadata_uses_compact_header_for_camera_inference(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-axis-cam",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS P3287-L V Dome Camera",
                    datasheet_url="https://example.com/axis-camera.pdf",
                    content="summary axis camera",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/axis-camera.pdf",
                    raw_text=(
                        "Datasheet\n"
                        "AXIS P3287-L V Dome Camera\n"
                        "Indoor 5 MP AI-powered dome with audio analytics\n"
                        "Camera\n"
                        "Image sensor\n"
                        "1/2.8 progressive scan RGB CMOS\n"
                        + ("\n".join(["mounting angle reference text"] * 200))
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["metadata_written"] == 1
    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()

    assert metadata.product_type == "Camera"


def test_backfill_datasheet_metadata_reclassifies_server_brochure_to_monitor(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-signage",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="Toshiba",
                    product_name="BRILLIANTLY",
                    datasheet_url="https://example.com/signage.pdf",
                    content="summary signage",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/signage.pdf",
                    raw_text=(
                        "BRILLIANTLY\n"
                        "IMAGINED.\n"
                        "FLAWLESSLY\n"
                        "EXECUTED.\n"
                        "TOSHIBA ELLUMINA DIGITAL SIGNAGE SERVICES\n"
                        "Content Manager makes organizing, scheduling and managing your content simple.\n"
                        "Cloud or server-based,\n"
                        "single display or networked solution.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1
    assert result["vector_rows_synced"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Monitor"
    assert vector.product_type == "Monitor"


def test_backfill_datasheet_metadata_infers_video_intercom_subtype_and_camera_capability(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-video-intercom",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Dahua",
                    product_name="Dahua Technology 2-wire IP Villa Door Station & Indoor Monitor Display",
                    datasheet_url="https://example.com/video-intercom.pdf",
                    content="summary video intercom",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/video-intercom.pdf",
                    raw_text=(
                        "Dahua Technology 2-wire IP Villa Door Station & Indoor Monitor Display\n"
                        "2-wire IP Villa Door Station\n"
                        "CMOS low illumination 2MP HD colorful 160 degree fisheye camera\n"
                        "Video intercom function\n"
                        "Access control function that supports for two locks\n"
                        "IP Indoor Monitor\n"
                        "7 inch TFT capacitive touch screen\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()

    assert metadata.product_type == "Monitor"
    assert metadata.product_subtype == "video_intercom"
    assert "video_intercom" in (metadata.capabilities_json or "")
    assert "access_control" in (metadata.capabilities_json or "")
    assert "camera_capture" in (metadata.capabilities_json or "")
    assert "Camera" in (metadata.secondary_product_types_json or "")


def test_backfill_datasheet_metadata_reclassifies_monitor_camera_with_camera_section(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-axis-radar-camera",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Axis",
                    product_name="AXISQ1686-DLERadar-VideoFusionCamera",
                    datasheet_url="https://example.com/axis-radar-camera.pdf",
                    content="summary axis radar camera",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/axis-radar-camera.pdf",
                    raw_text=(
                        "Datasheet\n"
                        "AXISQ1686-DLERadar-VideoFusionCamera\n"
                        "AXIS Q1686-DLE Radar-Video Fusion Camera\n"
                        "Monitor traffic and identify hazardous vehicles 24/7\n"
                        "Camera\n"
                        "Image sensor\n"
                        "1/1.8 progressive scan RGB CMOS\n"
                        "Lens\n"
                        "Varifocal tele lens\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera"
    assert vector.product_type == "Camera"


def test_backfill_datasheet_metadata_reclassifies_panoramic_camera_out_of_accessory(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-axis-pan",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera accessory",
                    supplier="Axis",
                    product_name="AXISP4705-PLVEPanoramicCamera",
                    datasheet_url="https://example.com/axis-pan.pdf",
                    content="summary axis panoramic camera",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/axis-pan.pdf",
                    raw_text=(
                        "Datasheet\n"
                        "AXISP4705-PLVEPanoramicCamera\n"
                        "AXIS P4705-PL VE Panoramic Camera\n"
                        "Camera\n"
                        "Image sensor\n"
                        "2 x 1/2.8 progressive scan RGB CMOS\n"
                        "Lens\n"
                        "Varifocal, 3.3-8.1 mm\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera"
    assert vector.product_type == "Camera"


def test_backfill_datasheet_metadata_keeps_camera_when_body_mentions_camera_mount(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-axis-q3819",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera accessory",
                    supplier="Axis",
                    product_name="AXISQ3819-PVENetworkCamera",
                    datasheet_url="https://example.com/axis-q3819.pdf",
                    content="summary axis q3819 camera",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/axis-q3819.pdf",
                    raw_text=(
                        "Datasheet\n"
                        "AXISQ3819-PVENetworkCamera\n"
                        "AXIS Q3819-PVE Panoramic Camera\n"
                        "Panoramic camera for seamless, 180° coverage\n"
                        "It is possible to mount two cameras back-to-back using AXIS T94V01C Dual Camera Mount.\n"
                        "Camera\n"
                        "Image sensor\n"
                        "4 x 5 MP 1/2.5 progressive scan RGB CMOS\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera"
    assert vector.product_type == "Camera"


def test_backfill_datasheet_metadata_keeps_camera_when_monitor_is_used_as_verb(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-axis-radar-current-camera",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXISQ1686-DLERadar-VideoFusionCamera",
                    datasheet_url="https://example.com/axis-radar-current-camera.pdf",
                    content="summary axis radar current camera",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/axis-radar-current-camera.pdf",
                    raw_text=(
                        "Datasheet\n"
                        "AXISQ1686-DLERadar-VideoFusionCamera\n"
                        "AXIS Q1686-DLE Radar-Video Fusion Camera\n"
                        "Monitor traffic and identify hazardous vehicles 24/7\n"
                        "Camera\n"
                        "Image sensor\n"
                        "1/1.8 progressive scan RGB CMOS\n"
                        "Lens\n"
                        "Varifocal tele lens\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera"
    assert vector.product_type == "Camera"


def test_backfill_datasheet_metadata_keeps_digital_camera_out_of_monitor_bucket(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-kidizoom-camera",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="VTech",
                    product_name="VTech KidiZoom 519954 Children's digital camera",
                    datasheet_url="https://example.com/kidizoom-camera.pdf",
                    content="summary kidizoom camera",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/kidizoom-camera.pdf",
                    raw_text=(
                        "VTech KidiZoom 519954 Children's digital camera\n"
                        "Product type * Children's digital camera\n"
                        "Display\n"
                        "Built-in display\n"
                        "Display type LCD\n"
                        "Display diagonal 6.1 cm (2.4\")\n"
                        "Camera\n"
                        "Built-in camera\n"
                        "Front camera resolution (numeric) 5 MP\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera"
    assert vector.product_type == "Camera"


def test_backfill_datasheet_metadata_keeps_video_baby_monitor_as_monitor(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-baby-monitor",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="VTech",
                    product_name="VTech DM1211 video baby monitor 75 m Radio White",
                    datasheet_url="https://example.com/baby-monitor.pdf",
                    content="summary baby monitor",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/baby-monitor.pdf",
                    raw_text=(
                        "VTech DM1211 video baby monitor 75 m Radio White\n"
                        "Enhanced Range Digital Audio Baby Monitor\n"
                        "DECT 6.0 digital technology\n"
                        "Night light on baby unit\n"
                        "Two-way, talk-back intercom\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Monitor"
    assert metadata.product_subtype == "baby_monitor"
    assert sorted(json.loads(metadata.capabilities_json or "[]")) == [
        "audio_monitoring",
        "two_way_audio",
        "video_monitoring",
    ]
    assert vector.product_type == "Monitor"


def test_backfill_datasheet_normalized_specs_deletes_generic_monitor_rows_for_baby_monitor_subtype(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-baby-monitor-normalized",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="VTech",
                    product_name="VTech RM5764HD Smart Wi-Fi Video Baby Monitor",
                    datasheet_url="https://example.com/baby-monitor-normalized.pdf",
                    content="summary baby monitor normalized",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/baby-monitor-normalized.pdf",
                    raw_text=(
                        "VTech RM5764HD Smart Wi-Fi Video Baby Monitor\n"
                        "5 inch parent unit display\n"
                        "Two-way talk and remote soothing sounds\n"
                    ),
                )
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/baby-monitor-normalized.pdf",
                    product_type="Monitor",
                    entry_count=2,
                    specs_json=(
                        '[{"label":"Display diagonal","value":"12.7 cm (5\\")","normalized_label":"display_diagonal"},'
                        '{"label":"Display resolution","value":"1280 x 720 pixels","normalized_label":"display_resolution"}]'
                    ),
                )
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/baby-monitor-normalized.pdf",
                    product_type="Monitor",
                    entry_count=2,
                    specs_json=(
                        '[{"field_name":"screen_size_inch","value":"12.7 cm (5\\")"},'
                        '{"field_name":"resolution","value":"1280 x 720 pixels"}]'
                    ),
                    content_hash="legacy-generic-monitor-hash",
                )
            ]
        )

    metadata_result = backfill_datasheet_metadata()
    normalized_result = backfill_datasheet_normalized_specs()

    assert metadata_result["metadata_written"] == 1
    assert normalized_result["skipped_composite_subtype"] == 1
    assert normalized_result["stale_deleted"] == 1
    assert normalized_result["normalized_written"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        normalized = session.execute(select(DatasheetNormalizedSpec)).scalar_one_or_none()

    assert metadata.product_subtype == "baby_monitor"
    assert normalized is None


def test_backfill_datasheet_metadata_reclassifies_camera_nvr_to_video_recorder(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-nvr",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Panasonic",
                    product_name="64CH Network Video Recorder",
                    datasheet_url="https://example.com/panasonic-nvr.pdf",
                    content="summary recorder",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/panasonic-nvr.pdf",
                    raw_text=(
                        "64CH Network Video Recorder\n"
                        "The Panasonic 64-Channel NVR is a high-performance, scalable video management solution.\n"
                        "Supporting up to 64 high-definition IP camera inputs.\n"
                        "It features simultaneous 16-channel playback.\n"
                    ),
                )
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/panasonic-nvr.pdf",
                    product_type="Camera",
                    entry_count=1,
                    specs_json='[{"label":"Ethernet LAN (RJ-45) ports","value":"2","normalized_label":"ethernet_lan_rj_45_ports"}]',
                )
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/panasonic-nvr.pdf",
                    product_type="Camera",
                    entry_count=1,
                    specs_json='[{"field_name":"ethernet_ports","value":"2"}]',
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1
    assert result["vector_rows_synced"] == 1
    assert result["structured_rows_synced"] == 1
    assert result["normalized_rows_synced"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()
        structured = session.execute(select(DatasheetStructuredSpec)).scalar_one()
        normalized = session.execute(select(DatasheetNormalizedSpec)).scalar_one()

    assert metadata.product_type == "Video recorder"
    assert vector.product_type == "Video recorder"
    assert structured.product_type == "Video recorder"
    assert normalized.product_type == "Video recorder"


def test_backfill_datasheet_metadata_keeps_camera_surveillance_kit_as_camera(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-surveillance-kit",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Dahua",
                    product_name="KIT/XVR1B04-I/4-HFW1239CN-A-LED-0280B video surveillance kit Wired 4 channels",
                    datasheet_url="https://example.com/surveillance-kit.pdf",
                    content="summary surveillance kit",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/surveillance-kit.pdf",
                    raw_text=(
                        "KIT/XVR1B04-I/4-HFW1239CN-A-LED-0280B video surveillance kit Wired 4 channels\n"
                        "24/7 color imaging, Max. 30 fps@1080p.\n"
                        "Smart Light+.\n"
                        "Built-in Mic.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera"
    assert vector.product_type == "Camera"


def test_backfill_datasheet_normalized_specs_deletes_stale_rows_after_camera_reclassification(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-stale-recorder",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Panasonic",
                    product_name="64CH Network Video Recorder",
                    datasheet_url="https://example.com/stale-recorder.pdf",
                    content="summary recorder",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/stale-recorder.pdf",
                    raw_text=(
                        "64CH Network Video Recorder\n"
                        "Supporting up to 64 high-definition IP camera inputs.\n"
                        "It features simultaneous 16-channel playback.\n"
                    ),
                )
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/stale-recorder.pdf",
                    product_type="Camera",
                    entry_count=1,
                    specs_json='[{"label":"Ethernet LAN (RJ-45) ports","value":"2","normalized_label":"ethernet_lan_rj_45_ports"}]',
                )
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/stale-recorder.pdf",
                    product_type="Camera",
                    entry_count=1,
                    specs_json='[{"field_name":"ethernet_ports","value":"2"}]',
                    content_hash="legacy-normalized",
                )
            ]
        )

    metadata_result = backfill_datasheet_metadata()
    normalized_result = backfill_datasheet_normalized_specs()

    assert metadata_result["reclassified_urls"] == 1
    assert normalized_result["empty_normalized"] == 1
    assert normalized_result["stale_deleted"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        normalized = session.execute(select(DatasheetNormalizedSpec)).scalar_one_or_none()

    assert metadata.product_type == "Video recorder"
    assert normalized is None


def test_backfill_datasheet_metadata_deletes_stale_normalized_rows_for_media_converter_reclassification(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-stale-media-converter",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="TP-Link",
                    product_name="TP-Link Omada 10/100 Mbps WDM Media Converter",
                    datasheet_url="https://example.com/stale-media-converter.pdf",
                    content="summary stale media converter",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/stale-media-converter.pdf",
                    raw_text=(
                        "TP-Link Omada 10/100 Mbps WDM Media Converter\n"
                        "Single-mode fiber uplink with copper Ethernet media conversion.\n"
                    ),
                )
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/stale-media-converter.pdf",
                    product_type="Server",
                    entry_count=1,
                    specs_json='[{"label":"Height","value":"44 mm","normalized_label":"height"}]',
                )
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/stale-media-converter.pdf",
                    product_type="Server",
                    entry_count=1,
                    specs_json='[{"field_name":"height_mm","value":"44"}]',
                    content_hash="legacy-server-normalized",
                )
            ]
        )

    metadata_result = backfill_datasheet_metadata()

    assert metadata_result["reclassified_urls"] == 1
    assert metadata_result["normalized_rows_synced"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        normalized = session.execute(select(DatasheetNormalizedSpec)).scalar_one_or_none()

    assert metadata.product_type == "Media converter"
    assert normalized is None


def test_backfill_datasheet_normalized_specs_deletes_rows_when_product_type_lacks_schema(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_datasheet_metadata(
            [
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/unsupported-media-converter.pdf",
                    product_type="Media converter",
                    supplier="TP-Link",
                    product_name="TP-Link Omada 10/100 Mbps WDM Media Converter",
                )
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/unsupported-media-converter.pdf",
                    product_type="Media converter",
                    entry_count=1,
                    specs_json='[{"label":"Maximum data transfer rate","value":"100 Mbit/s","normalized_label":"maximum_data_transfer_rate"}]',
                )
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/unsupported-media-converter.pdf",
                    product_type="Server",
                    entry_count=1,
                    specs_json='[{"field_name":"height_mm","value":"44"}]',
                    content_hash="legacy-unsupported-schema",
                )
            ]
        )

    normalized_result = backfill_datasheet_normalized_specs()

    assert normalized_result["skipped_missing_schema"] == 1
    assert normalized_result["stale_deleted"] == 1
    assert normalized_result["normalized_written"] == 0

    with session_factory() as session:
        normalized = session.execute(select(DatasheetNormalizedSpec)).scalar_one_or_none()

    assert normalized is None


def test_backfill_datasheet_metadata_reclassifies_camera_usb_cable_to_cable(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-cable",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Vivolink",
                    product_name="Vivolink PROUSBCMM10OP USB cable USB 3.2 Gen 2 10 m USB C Black",
                    datasheet_url="https://example.com/usb-cable.pdf",
                    content="summary usb cable",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/usb-cable.pdf",
                    raw_text=(
                        "Vivolink PROUSBCMM10OP USB cable USB 3.2 Gen 2 10 m USB C Black\n"
                        "Cable length 10 m\n"
                        "Connector 1 USB C\n"
                        "Connector 2 USB C\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Cable"
    assert vector.product_type == "Cable"


def test_backfill_datasheet_metadata_reclassifies_camera_monitor_to_monitor(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-monitor",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="MSI",
                    product_name="MSI Pro MP242PMG 23.8 Inch Monitor",
                    datasheet_url="https://example.com/msi-monitor.pdf",
                    content="summary monitor",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/msi-monitor.pdf",
                    raw_text=(
                        "MSI Pro MP242PMG 23.8 Inch Monitor\n"
                        "FHD (1920 x 1080), 120Hz, IPS\n"
                        "Built-in speakers, webcam, VESA\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Monitor"
    assert vector.product_type == "Monitor"


def test_backfill_datasheet_metadata_reclassifies_camera_audio_amplifier_to_camera_accessory(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-amplifier",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS C8210 Network Audio Amplifier",
                    datasheet_url="https://example.com/audio-amplifier.pdf",
                    content="summary audio amplifier",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/audio-amplifier.pdf",
                    raw_text=(
                        "AXIS C8210 Network Audio Amplifier\n"
                        "Audio amplifier with network connectivity and I/O relay support.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera accessory"
    assert vector.product_type == "Camera accessory"


def test_backfill_datasheet_metadata_reclassifies_camera_microphone_to_camera_accessory(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-microphone",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Sony",
                    product_name="Sony ECM-S1 Black Digital camera microphone",
                    datasheet_url="https://example.com/camera-microphone.pdf",
                    content="summary camera microphone",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/camera-microphone.pdf",
                    raw_text=(
                        "Sony ECM-S1 Black Digital camera microphone\n"
                        "Streaming microphone with wired and wireless connectivity.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera accessory"
    assert vector.product_type == "Camera accessory"


def test_backfill_datasheet_metadata_reclassifies_camera_power_adapter_to_camera_accessory(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-power-adapter",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Vultech",
                    product_name="Vultech Security VS-ALIM1A-DK power adapter/inverter Indoor Black",
                    datasheet_url="https://example.com/security-power-adapter.pdf",
                    content="summary power adapter",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/security-power-adapter.pdf",
                    raw_text=(
                        "Vultech Security VS-ALIM1A-DK power adapter/inverter Indoor Black\n"
                        "Purpose: Security camera\n"
                        "Power supply type: Indoor\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera accessory"
    assert vector.product_type == "Camera accessory"


def test_backfill_datasheet_metadata_reclassifies_camera_webcam_to_computer_accessory(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-webcam",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="HP",
                    product_name="HP 435 FHD Webcam",
                    datasheet_url="https://example.com/webcam.pdf",
                    content="summary webcam",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/webcam.pdf",
                    raw_text=(
                        "HP 435 FHD Webcam\n"
                        "USB webcam with integrated microphone and lens cover.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Computer accessory"
    assert vector.product_type == "Computer accessory"


def test_backfill_datasheet_metadata_reclassifies_camera_battery_to_camera_accessory(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-battery",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="CoreParts",
                    product_name="CoreParts MBXCAM-BA546 camera/camcorder battery",
                    datasheet_url="https://example.com/camera-battery.pdf",
                    content="summary camera battery",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/camera-battery.pdf",
                    raw_text=(
                        "CoreParts MBXCAM-BA546 camera/camcorder battery\n"
                        "Rechargeable replacement battery for camcorder devices.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera accessory"
    assert vector.product_type == "Camera accessory"


def test_backfill_datasheet_metadata_keeps_camera_accessory_microphone_as_accessory(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-microphone-accessory",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera accessory",
                    supplier="Sony",
                    product_name="Sony ECM-S1 Black Digital camera microphone",
                    datasheet_url="https://example.com/camera-microphone-accessory.pdf",
                    content="summary camera microphone accessory",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/camera-microphone-accessory.pdf",
                    raw_text=(
                        "Sony ECM-S1 Black Digital camera microphone\n"
                        "Streaming microphone with wired and wireless connectivity.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera accessory"
    assert vector.product_type == "Camera accessory"


def test_backfill_datasheet_metadata_keeps_camera_accessory_battery_grip_as_accessory(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-cam-battery-grip-accessory",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera accessory",
                    supplier="Canon",
                    product_name="Canon BG-R20 Digital camera battery grip Black",
                    datasheet_url="https://example.com/camera-battery-grip-accessory.pdf",
                    content="summary camera battery grip accessory",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/camera-battery-grip-accessory.pdf",
                    raw_text=(
                        "Canon BG-R20 Digital camera battery grip Black\n"
                        "Dedicated battery grip for EOS R cameras.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera accessory"
    assert vector.product_type == "Camera accessory"


def test_backfill_datasheet_metadata_reclassifies_skyhawk_drive_out_of_video_recorder(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-skyhawk",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Video recorder",
                    supplier="Seagate",
                    product_name='Seagate SkyHawk ST4000VX015 internal hard drive 4 TB 256 MB 3.5" Serial ATA III',
                    datasheet_url="https://example.com/skyhawk.pdf",
                    content="summary skyhawk",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/skyhawk.pdf",
                    raw_text=(
                        'Seagate SkyHawk ST4000VX015 internal hard drive 4 TB 256 MB 3.5" Serial ATA III\n'
                        "4TB, SATA 6Gb/s, 180MB/s\n"
                        "Features\n"
                        "HDD capacity * 4 TB\n"
                        'HDD size * 3.5"\n'
                        "Interface * Serial ATA III\n"
                        "Component for * Digital video recorder (DVR)\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Storage device"
    assert vector.product_type == "Storage device"


def test_backfill_datasheet_metadata_keeps_storage_brochure_as_storage_device(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-skyhawk-storage-current",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Storage device",
                    supplier="Seagate",
                    product_name="Best-Fit Applications",
                    datasheet_url="https://example.com/skyhawk-storage-current.pdf",
                    content="summary skyhawk storage current",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/skyhawk-storage-current.pdf",
                    raw_text=(
                        "Best-Fit Applications\n"
                        "Network video recorders (NVR)\n"
                        "Embedded surveillance DVRs\n"
                        "(SDVR)\n"
                        "3.5 HARD DRIVE DATA SHEET\n"
                        "Seagate Surveillance-Specialized Storage\n"
                        "SkyHawk\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Storage device"
    assert vector.product_type == "Storage device"


def test_backfill_datasheet_metadata_reclassifies_storage_device_axis_camera_to_camera(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-storage-axis-camera",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Storage device",
                    supplier="Axis",
                    product_name="AXIS P1388-BE Box Camera",
                    datasheet_url="https://example.com/storage-axis-camera.pdf",
                    content="summary axis camera",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/storage-axis-camera.pdf",
                    raw_text=(
                        "AXIS P1388-BE Box Camera\n"
                        "With 8 MP resolution, a 1/1.8 sensor, Lightfinder 2.0, and Forensic WDR.\n"
                        "Lens and image sensor optimized for outdoor surveillance.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Camera"
    assert vector.product_type == "Camera"


def test_backfill_datasheet_metadata_reclassifies_best_fit_applications_brochure_to_storage(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-skyhawk-brochure",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Video recorder",
                    supplier="Seagate",
                    product_name="Best-Fit Applications",
                    datasheet_url="https://example.com/skyhawk-brochure.pdf",
                    content="summary skyhawk brochure",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/skyhawk-brochure.pdf",
                    raw_text=(
                        "Best-Fit Applications\n"
                        "Network video recorders (NVR)\n"
                        "Embedded surveillance DVRs\n"
                        "(SDVR)\n"
                        "3.5 HARD DRIVE DATA SHEET\n"
                        "Seagate Surveillance-Specialized Storage\n"
                        "SkyHawk\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Storage device"
    assert vector.product_type == "Storage device"


def test_backfill_datasheet_metadata_reclassifies_power_supply_server_to_computer_accessory(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-psu",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="Chieftec",
                    product_name="Chieftec EON power supply unit 600 W 20+4 pin ATX ATX Black",
                    datasheet_url="https://example.com/psu.pdf",
                    content="summary psu",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/psu.pdf",
                    raw_text=(
                        "Chieftec EON power supply unit 600 W 20+4 pin ATX ATX Black\n"
                        "Chieftec EON\n"
                        "Power supply unit (PSU) form factor: ATX\n"
                        "Purpose: PC/Server\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Computer accessory"
    assert vector.product_type == "Computer accessory"


def test_backfill_datasheet_metadata_reclassifies_server_service_to_service(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-server-service",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="Juniper",
                    product_name="GOVERNMENT ADVANCED CARE",
                    datasheet_url="https://example.com/server-service.pdf",
                    content="summary government advanced care",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/server-service.pdf",
                    raw_text=(
                        "GOVERNMENT ADVANCED CARE\n"
                        "SERVICES DATASHEET\n"
                        "Service description and technical support for government organizations.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Service"
    assert vector.product_type == "Service"


def test_backfill_datasheet_metadata_reclassifies_server_access_point_to_network_appliance(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-server-access-point",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="Juniper",
                    product_name="JUNIPER AP21 ACCESS POINT",
                    datasheet_url="https://example.com/server-access-point.pdf",
                    content="summary juniper access point",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/server-access-point.pdf",
                    raw_text=(
                        "JUNIPER AP21 ACCESS POINT\n"
                        "High-performance Wi-Fi and Bluetooth LE wireless access point.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Network appliance"
    assert vector.product_type == "Network appliance"


def test_backfill_datasheet_metadata_reclassifies_server_media_converter_to_media_converter(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-server-media-converter",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="TP-Link",
                    product_name="TP-Link Omada 10/100 Mbps WDM Media Converter",
                    datasheet_url="https://example.com/server-media-converter.pdf",
                    content="summary media converter",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/server-media-converter.pdf",
                    raw_text=(
                        "TP-Link Omada 10/100 Mbps WDM Media Converter\n"
                        "Single-mode fiber uplink with copper Ethernet media conversion.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Media converter"
    assert vector.product_type == "Media converter"


def test_backfill_datasheet_metadata_reclassifies_server_fibre_connector_to_cable(
    monkeypatch,
    tmp_path,
) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-server-fibre-connector",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="Legrand",
                    product_name="Legrand 205KKF9GA-50E-K fibre optic connector LC Male",
                    datasheet_url="https://example.com/server-fibre-connector.pdf",
                    content="summary fibre connector",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/server-fibre-connector.pdf",
                    raw_text=(
                        "Legrand 205KKF9GA-50E-K fibre optic connector LC Male\n"
                        "Fiber optic connector for structured cabling installations.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Cable"
    assert vector.product_type == "Cable"


def test_backfill_datasheet_metadata_reclassifies_usb_hub_server_to_computer_accessory(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-usb-hub",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="Nanocable",
                    product_name="Nanocable USB-C Hub to 3xUSB3.0/F + 1xUSB-C/F Aluminum 10 cm, Gray",
                    datasheet_url="https://example.com/usb-hub.pdf",
                    content="summary usb hub",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/usb-hub.pdf",
                    raw_text=(
                        "Nanocable USB-C Hub to 3xUSB3.0/F + 1xUSB-C/F Aluminum 10 cm, Gray\n"
                        "USB hub with three USB 3.0 ports and one USB-C downstream port.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Computer accessory"
    assert vector.product_type == "Computer accessory"


def test_backfill_datasheet_metadata_uses_ollama_tiebreak_for_ambiguous_server_adapter(monkeypatch, tmp_path) -> None:
    class _StubOllamaClassifier:
        def classify(self, **kwargs):  # noqa: ANN003
            return type(
                "StubClassification",
                (),
                {
                    "product_type": "Computer accessory",
                    "confidence": 0.92,
                    "reason": "multiport adapter with USB downstream ports",
                },
            )()

    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")
    monkeypatch.setattr(
        "src.services.datasheet_metadata_ollama.build_ollama_datasheet_metadata_classifier",
        lambda **_kwargs: _StubOllamaClassifier(),
    )

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-usb-adapter",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="ACME",
                    product_name="ACME USB4 Multiport Adapter",
                    datasheet_url="https://example.com/multiport-adapter.pdf",
                    content="summary adapter",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/multiport-adapter.pdf",
                    raw_text=(
                        "ACME USB4 Multiport Adapter\n"
                        "Multiport adapter with 3 x USB-A downstream ports and 1 x USB-C downstream port.\n"
                        "Designed for laptops and tablets.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1
    assert result["ollama_candidate_urls"] == 1
    assert result["ollama_requests"] == 1
    assert result["ollama_applied"] == 1
    assert result["ollama_failures"] == 0

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Computer accessory"
    assert vector.product_type == "Computer accessory"


def test_backfill_datasheet_metadata_writes_audit_files_for_rule_and_ollama_decisions(monkeypatch, tmp_path) -> None:
    class _StubOllamaClassifier:
        def classify(self, **kwargs):  # noqa: ANN003
            return type(
                "StubClassification",
                (),
                {
                    "product_type": "Computer accessory",
                    "confidence": 0.92,
                    "reason": "multiport adapter with USB downstream ports",
                },
            )()

    database_path = tmp_path / "catalog.db"
    audit_dir = tmp_path / "audit"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")
    monkeypatch.setattr(
        "src.services.datasheet_metadata_ollama.build_ollama_datasheet_metadata_classifier",
        lambda **_kwargs: _StubOllamaClassifier(),
    )

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-usb-adapter",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="ACME",
                    product_name="ACME USB4 Multiport Adapter",
                    datasheet_url="https://example.com/multiport-adapter.pdf",
                    content="summary adapter",
                    embedding="[0.1,0.2]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-axis-radar-camera",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=2,
                    product_type="Monitor",
                    supplier="Axis",
                    product_name="AXIS Q1686-DLE Radar-Video Fusion Camera",
                    datasheet_url="https://example.com/axis-radar-camera.pdf",
                    content="summary axis radar camera",
                    embedding="[0.1,0.2]",
                ),
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/multiport-adapter.pdf",
                    raw_text=(
                        "ACME USB4 Multiport Adapter\n"
                        "Multiport adapter with 3 x USB-A downstream ports and 1 x USB-C downstream port.\n"
                        "Designed for laptops and tablets.\n"
                    ),
                ),
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/axis-radar-camera.pdf",
                    raw_text=(
                        "Datasheet\n"
                        "AXIS Q1686-DLE Radar-Video Fusion Camera\n"
                        "Monitor traffic and identify hazardous vehicles 24/7\n"
                        "Camera\n"
                        "Image sensor\n"
                        "1/1.8 progressive scan RGB CMOS\n"
                        "Lens\n"
                        "Varifocal tele lens\n"
                    ),
                ),
            ]
        )

    result = backfill_datasheet_metadata(audit_output_dir=audit_dir)

    assert result["audit_record_count"] == 2
    assert result["audit_write_error"] is None
    assert result["audit_jsonl_path"] is not None
    assert result["audit_csv_path"] is not None

    with open(result["audit_jsonl_path"], encoding="utf-8") as handle:
        jsonl_rows = [json.loads(line) for line in handle.read().splitlines() if line.strip()]
    with open(result["audit_csv_path"], encoding="utf-8", newline="") as handle:
        csv_rows = list(csv.DictReader(handle))

    assert len(jsonl_rows) == 2
    assert len(csv_rows) == 2

    by_url = {row["datasheet_url"]: row for row in jsonl_rows}
    adapter_row = by_url["https://example.com/multiport-adapter.pdf"]
    axis_row = by_url["https://example.com/axis-radar-camera.pdf"]

    assert adapter_row["decision_source"] == "ollama"
    assert adapter_row["ollama_candidate"] is True
    assert adapter_row["ollama_product_type"] == "Computer accessory"
    assert adapter_row["stored_product_type"] == "Computer accessory"
    assert adapter_row["reclassified"] is True

    assert axis_row["decision_source"] == "rule"
    assert axis_row["ollama_candidate"] is True
    assert axis_row["ollama_product_type"] == "Computer accessory"
    assert axis_row["stored_product_type"] == "Camera"
    assert axis_row["reclassified"] is True

    csv_by_url = {row["datasheet_url"]: row for row in csv_rows}
    assert csv_by_url["https://example.com/multiport-adapter.pdf"]["decision_source"] == "ollama"
    assert csv_by_url["https://example.com/axis-radar-camera.pdf"]["stored_product_type"] == "Camera"


def test_backfill_datasheet_metadata_reclassifies_console_server_to_network_switch(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-console",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Server",
                    supplier="ATEN",
                    product_name="ATEN SN0116CO-AXA-U console server RJ-45/Mini-USB",
                    datasheet_url="https://example.com/console-server.pdf",
                    content="summary console server",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/console-server.pdf",
                    raw_text=(
                        "ATEN SN0116CO-AXA-U console server RJ-45/Mini-USB\n"
                        "Serial console access for out-of-band management\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Network switch"
    assert vector.product_type == "Network switch"


def test_backfill_datasheet_metadata_reclassifies_network_switch_powercord_to_cable(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-switch-cable",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Network switch",
                    supplier="ACT",
                    product_name="ACT Powercord C14 - C15 (angled right) IEC60320 black 0.6 m",
                    datasheet_url="https://example.com/powercord.pdf",
                    content="summary switch cable",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/powercord.pdf",
                    raw_text=(
                        "ACT Powercord C14 - C15 (angled right) IEC60320 black 0.6 m\n"
                        "Computer power cord with IEC C14 and IEC C15 connectors\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Cable"
    assert vector.product_type == "Cable"


def test_backfill_datasheet_metadata_reclassifies_network_switch_nic_to_computer_accessory(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-switch-nic",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Network switch",
                    supplier="InLine",
                    product_name="InLine Dual 10-Gigabit network card, 2x RJ45 10Gb/s, PCIe x8, incl. LP bracket",
                    datasheet_url="https://example.com/network-card.pdf",
                    content="summary network card",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/network-card.pdf",
                    raw_text=(
                        "InLine Dual 10-Gigabit network card, 2x RJ45 10Gb/s, PCIe x8, incl. LP bracket\n"
                        "PCIe network adapter with dual RJ45 Ethernet ports\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Computer accessory"
    assert vector.product_type == "Computer accessory"


def test_backfill_datasheet_metadata_reclassifies_network_switch_router_to_network_appliance(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-switch-router",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Network switch",
                    supplier="Juniper",
                    product_name="SSR1000 LINE OF ROUTERS",
                    datasheet_url="https://example.com/router.pdf",
                    content="summary router",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/router.pdf",
                    raw_text=(
                        "SSR1000 LINE OF ROUTERS\n"
                        "Secure WAN edge router and routing platform for branch deployments\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Network appliance"
    assert vector.product_type == "Network appliance"


def test_backfill_datasheet_metadata_reclassifies_network_switch_software_to_service(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-switch-service",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Network switch",
                    supplier="Juniper",
                    product_name="CONTRAIL SERVICE",
                    datasheet_url="https://example.com/service.pdf",
                    content="summary service orchestration",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/service.pdf",
                    raw_text=(
                        "CONTRAIL SERVICE\n"
                        "Service orchestration software for automated network operations\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Service"
    assert vector.product_type == "Service"


def test_backfill_datasheet_metadata_reclassifies_network_switch_networking_cable_to_cable(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-switch-networking-cable",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Network switch",
                    supplier="Legrand",
                    product_name="Legrand 032849 networking cable Yellow 500 m Cat7 S/FTP (S-STP)",
                    datasheet_url="https://example.com/networking-cable.pdf",
                    content="summary networking cable",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/networking-cable.pdf",
                    raw_text=(
                        "Legrand 032849 networking cable Yellow 500 m Cat7 S/FTP (S-STP)\n"
                        "Category 7 installation cable for structured cabling\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Cable"
    assert vector.product_type == "Cable"


def test_backfill_datasheet_metadata_reclassifies_network_switch_deployment_service_to_service(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-switch-deployment-service",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Network switch",
                    supplier="Juniper",
                    product_name="JUNIPER CAMPUS AND BRANCH",
                    datasheet_url="https://example.com/deployment-service.pdf",
                    content="summary campus deployment service",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/deployment-service.pdf",
                    raw_text=(
                        "JUNIPER CAMPUS AND BRANCH\n"
                        "Campus and branch deployment service for AI-driven enterprise rollouts\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Service"
    assert vector.product_type == "Service"


def test_backfill_datasheet_metadata_reclassifies_network_switch_application_aware_overview_to_service(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-switch-application-aware",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Network switch",
                    supplier="Juniper",
                    product_name="Product Overview",
                    datasheet_url="https://example.com/application-aware.pdf",
                    content="summary junos application aware",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/application-aware.pdf",
                    raw_text=(
                        "Data Sheet\n"
                        "Product Overview\n"
                        "Junos Application Aware extends the ability to identify applications and take specific actions on them.\n"
                    ),
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["reclassified_urls"] == 1

    with session_factory() as session:
        metadata = session.execute(select(DatasheetMetadata)).scalar_one()
        vector = session.execute(select(ProductVectorIndex)).scalar_one()

    assert metadata.product_type == "Service"
    assert vector.product_type == "Service"
