from __future__ import annotations

import time
from pathlib import Path

from src.config import Settings
from src.db.repository import TbmtHardwareRepository
from src.db.session import build_engine, build_session_factory, init_db
from src.services.local_catalog_builder import LocalCatalogBuilder
from src.services.logging_service import setup_logger


def build_local_catalog(
    directory_path: str | Path,
    *,
    logger=None,
    incremental_mode: bool = True
) -> dict:
    started_at = time.perf_counter()
    settings = Settings.from_env()
    
    if logger is None:
        logger = setup_logger(
            settings.log_level,
            settings.log_format,
            log_file=settings.log_file,
            file_max_bytes=settings.log_file_max_bytes,
            file_backup_count=settings.log_file_backup_count,
        )
    
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    
    builder = LocalCatalogBuilder(settings, logger=logger)
    
    items = builder.process_directory(directory_path)
    
    if not items:
        return {
            "status": "completed",
            "items_found": 0,
            "vector_rows_upserted": 0,
            "elapsed_seconds": round(time.perf_counter() - started_at, 2)
        }
    
    # Get current max index for LOCAL-CATALOG
    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        # We don't have a direct "get_max_device_index" for a specific ma_tbmt in repository yet,
        # but we can just use 0 and let upsert handle it if we want full rebuild,
        # or we could implement a helper.
        # For simplicity, if not incremental, we'll delete first.
        
        if not incremental_mode:
            from sqlalchemy import delete
            from src.db.models import ProductVectorIndex
            session.execute(
                delete(ProductVectorIndex).where(ProductVectorIndex.ma_tbmt == "LOCAL-CATALOG")
            )
            session.commit()
            start_index = 1
        else:
            # Simple way to get next index
            from src.db.models import ProductVectorIndex
            from sqlalchemy import func
            max_idx = session.query(func.max(ProductVectorIndex.device_index)).filter(
                ProductVectorIndex.ma_tbmt == "LOCAL-CATALOG"
            ).scalar() or 0
            start_index = max_idx + 1

    vector_rows, text_rows, metadata_rows, structured_rows, normalized_rows = builder.build_insert_data(
        items, start_index=start_index
    )
    
    upserted_count = 0
    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        with session.begin():
            if vector_rows:
                upserted_count = repository.upsert_product_vectors(vector_rows, commit=False)
            if text_rows:
                repository.upsert_datasheet_text_cache(text_rows, commit=False)
            if metadata_rows:
                repository.upsert_datasheet_metadata(metadata_rows, commit=False)
    
    return {
        "status": "completed",
        "items_processed": len(items),
        "vector_rows_upserted": upserted_count,
        "elapsed_seconds": round(time.perf_counter() - started_at, 2)
    }
