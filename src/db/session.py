from __future__ import annotations

import time

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from src.db.models import Base

_TBMT_HARDWARE_REQUIRED_COLUMNS = frozenset({"suppliers", "raw_extracted_text", "spec_extractor_version"})
_DATASHEET_METADATA_REQUIRED_COLUMNS = frozenset(
    {"product_subtype", "capabilities_json", "secondary_product_types_json"}
)
_DATASHEET_SPEC_OVERRIDE_REQUIRED_COLUMNS = frozenset({"page_number", "text_anchor", "rects_json"})


def build_engine(database_url: str):
    if database_url.startswith("sqlite"):
        # SQLite defaults are conservative for single-process usage and can
        # produce transient "database is locked" errors under concurrent reads/writes.
        # We relax these for web/API concurrency.
        connect_args = {
            "check_same_thread": False,
            "timeout": 30.0,
        }
        engine = create_engine(database_url, future=True, connect_args=connect_args)

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:  # pragma: no cover - runtime hook
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA busy_timeout=30000")
            finally:
                cursor.close()

        return engine

    return create_engine(
        database_url,
        future=True,
        pool_size=15,
        max_overflow=25,
        pool_timeout=60,
    )


def build_session_factory(engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db(engine) -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_tbmt_hardware_columns(engine)
    _ensure_datasheet_metadata_columns(engine)
    _ensure_datasheet_spec_override_columns(engine)


def init_db_for_web_server(engine) -> dict[str, object]:
    # Fast path cho web server: với SQLite đã có đủ schema thì tránh gọi create_all()
    # ở mỗi lần boot để giảm startup latency.
    started_at = time.perf_counter()
    schema_metrics: dict[str, object] = {
        "database_kind": engine.dialect.name,
        "fast_path": False,
        "schema_check_seconds": 0.0,
        "bootstrap_seconds": 0.0,
        "required_table_count": len(Base.metadata.tables),
        "existing_table_count": 0,
        "missing_table_count": 0,
        "missing_legacy_column_count": 0,
    }

    if engine.dialect.name == "sqlite":
        schema_started_at = time.perf_counter()
        schema_state = _inspect_sqlite_web_schema(engine)
        schema_metrics.update(schema_state)
        schema_metrics["schema_check_seconds"] = round(time.perf_counter() - schema_started_at, 4)
        if bool(schema_state.get("is_ready")):
            schema_metrics["fast_path"] = True
            schema_metrics["init_db_seconds"] = round(time.perf_counter() - started_at, 4)
            schema_metrics.pop("is_ready", None)
            return schema_metrics

    bootstrap_started_at = time.perf_counter()
    init_db(engine)
    schema_metrics["bootstrap_seconds"] = round(time.perf_counter() - bootstrap_started_at, 4)
    schema_metrics["init_db_seconds"] = round(time.perf_counter() - started_at, 4)
    schema_metrics.pop("is_ready", None)
    return schema_metrics


def _inspect_sqlite_web_schema(engine) -> dict[str, object]:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    required_tables = set(Base.metadata.tables.keys())
    missing_tables = sorted(required_tables - existing_tables)

    missing_columns: list[str] = []
    if "tbmt_hardware" in existing_tables:
        existing_columns = {column["name"] for column in inspector.get_columns("tbmt_hardware")}
        missing_columns.extend(sorted(_TBMT_HARDWARE_REQUIRED_COLUMNS - existing_columns))
    else:
        missing_columns.extend(sorted(f"tbmt_hardware.{value}" for value in _TBMT_HARDWARE_REQUIRED_COLUMNS))

    if "datasheet_metadata" in existing_tables:
        metadata_columns = {column["name"] for column in inspector.get_columns("datasheet_metadata")}
        missing_columns.extend(
            sorted(
                f"datasheet_metadata.{value}"
                for value in (_DATASHEET_METADATA_REQUIRED_COLUMNS - metadata_columns)
            )
        )
    else:
        missing_columns.extend(
            sorted(f"datasheet_metadata.{value}" for value in _DATASHEET_METADATA_REQUIRED_COLUMNS)
        )

    if "datasheet_spec_overrides" in existing_tables:
        override_columns = {column["name"] for column in inspector.get_columns("datasheet_spec_overrides")}
        missing_columns.extend(
            sorted(
                f"datasheet_spec_overrides.{value}"
                for value in (_DATASHEET_SPEC_OVERRIDE_REQUIRED_COLUMNS - override_columns)
            )
        )
    else:
        missing_columns.extend(
            sorted(f"datasheet_spec_overrides.{value}" for value in _DATASHEET_SPEC_OVERRIDE_REQUIRED_COLUMNS)
        )

    return {
        "is_ready": not missing_tables and not missing_columns,
        "existing_table_count": len(existing_tables),
        "missing_table_count": len(missing_tables),
        "missing_tables": missing_tables,
        "missing_legacy_column_count": len(missing_columns),
        "missing_legacy_columns": missing_columns,
    }


def _ensure_tbmt_hardware_columns(engine) -> None:
    inspector = inspect(engine)
    if "tbmt_hardware" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("tbmt_hardware")}
    alter_statements: list[str] = []

    if "suppliers" not in existing_columns:
        alter_statements.append("ALTER TABLE tbmt_hardware ADD COLUMN suppliers TEXT")
    if "raw_extracted_text" not in existing_columns:
        alter_statements.append("ALTER TABLE tbmt_hardware ADD COLUMN raw_extracted_text TEXT")
    if "spec_extractor_version" not in existing_columns:
        alter_statements.append(
            "ALTER TABLE tbmt_hardware ADD COLUMN spec_extractor_version INTEGER NOT NULL DEFAULT 0"
        )

    if not alter_statements:
        return

    with engine.begin() as connection:
        for statement in alter_statements:
            connection.execute(text(statement))


def _ensure_datasheet_metadata_columns(engine) -> None:
    inspector = inspect(engine)
    if "datasheet_metadata" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("datasheet_metadata")}
    alter_statements: list[str] = []

    if "product_subtype" not in existing_columns:
        alter_statements.append("ALTER TABLE datasheet_metadata ADD COLUMN product_subtype VARCHAR(255)")
    if "capabilities_json" not in existing_columns:
        alter_statements.append("ALTER TABLE datasheet_metadata ADD COLUMN capabilities_json TEXT")
    if "secondary_product_types_json" not in existing_columns:
        alter_statements.append("ALTER TABLE datasheet_metadata ADD COLUMN secondary_product_types_json TEXT")

    if not alter_statements:
        return

    with engine.begin() as connection:
        for statement in alter_statements:
            connection.execute(text(statement))


def _ensure_datasheet_spec_override_columns(engine) -> None:
    inspector = inspect(engine)
    if "datasheet_spec_overrides" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("datasheet_spec_overrides")}
    alter_statements: list[str] = []

    if "page_number" not in existing_columns:
        alter_statements.append("ALTER TABLE datasheet_spec_overrides ADD COLUMN page_number INTEGER")
    if "text_anchor" not in existing_columns:
        alter_statements.append("ALTER TABLE datasheet_spec_overrides ADD COLUMN text_anchor TEXT")
    if "rects_json" not in existing_columns:
        alter_statements.append("ALTER TABLE datasheet_spec_overrides ADD COLUMN rects_json TEXT")

    if not alter_statements:
        return

    with engine.begin() as connection:
        for statement in alter_statements:
            connection.execute(text(statement))
