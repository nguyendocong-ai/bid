from __future__ import annotations

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from src.db.models import Base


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

    return create_engine(database_url, future=True)


def build_session_factory(engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db(engine) -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_tbmt_hardware_columns(engine)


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
