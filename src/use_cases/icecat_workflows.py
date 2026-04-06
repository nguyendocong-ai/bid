from __future__ import annotations

import json
import time
from pathlib import Path


def _crawl_icecat_raw_items(
    *,
    username: str | None,
    password: str | None,
    language: str,
    index_url: str | None,
    index_input_path: str | None,
    max_products: int,
    max_index_entries: int,
    timeout_seconds: int,
    max_workers: int,
    category_keywords: tuple[str, ...] | None,
    cache_enabled: bool,
    cache_dir: str | None,
    index_cache_ttl_seconds: int,
    output_path: str | None,
    logger=None,
) -> tuple[dict, list]:
    from src.services.icecat_catalog import crawl_open_icecat_catalog_raw, serialize_icecat_raw_item

    started_at = time.perf_counter()
    crawl_result = crawl_open_icecat_catalog_raw(
        username=username,
        password=password,
        language=language,
        index_url=index_url,
        index_input_path=index_input_path,
        max_products=max_products,
        max_index_entries=max_index_entries,
        timeout_seconds=timeout_seconds,
        max_workers=max_workers,
        category_keywords=category_keywords,
        cache_enabled=cache_enabled,
        cache_dir=cache_dir,
        index_cache_ttl_seconds=index_cache_ttl_seconds,
        logger=logger,
    )
    raw_items = list(crawl_result.pop("items", []))
    output_file = (output_path or "").strip()
    if output_file:
        payload = {
            **crawl_result,
            "items_count": len(raw_items),
            "elapsed_seconds": round(time.perf_counter() - started_at, 2),
            "items": [serialize_icecat_raw_item(item) for item in raw_items],
        }
        _write_json_file(Path(output_file), payload)
    summary = {
        **crawl_result,
        "items_count": len(raw_items),
        "output_path": output_file,
        "elapsed_seconds": round(time.perf_counter() - started_at, 2),
    }
    if logger is not None:
        logger.info(
            "icecat_crawl_completed",
            extra={"event": "icecat_crawl_completed", **summary},
        )
    return summary, raw_items


def _classify_icecat_catalog_items(
    *,
    raw_items: list | None = None,
    input_path: str | None = None,
    output_path: str | None = None,
    logger=None,
) -> tuple[dict, list]:
    from src.services.icecat_catalog import (
        classify_open_icecat_catalog_items,
        deserialize_icecat_raw_item,
        serialize_icecat_catalog_item,
    )

    source_payload: dict[str, object] = {}
    normalized_input_path = (input_path or "").strip()
    started_at = time.perf_counter()
    if logger is not None:
        logger.info(
            "icecat_classify_started",
            extra={
                "event": "icecat_classify_started",
                "input_path": normalized_input_path,
                "raw_items_provided": raw_items is not None,
                "output_path": (output_path or "").strip(),
            },
        )
    if raw_items is None:
        if not normalized_input_path:
            raise FileNotFoundError(
                "Khong tim thay file raw Icecat. "
                "Hay chay `python -m src.main --crawl-icecat-raw` truoc, "
                "hoac dung `python -m src.main --build-icecat-catalog`."
            )
        input_file = Path(normalized_input_path)
        if not input_file.is_file():
            raise FileNotFoundError(
                "Khong tim thay file raw Icecat tai "
                f"`{input_file.as_posix()}`. "
                "Hay chay `python -m src.main --crawl-icecat-raw` truoc, "
                "hoac dung `python -m src.main --build-icecat-catalog`."
            )
        payload = json.loads(input_file.read_text(encoding="utf-8"))
        source_payload = {key: value for key, value in payload.items() if key != "items"}
        raw_items = [
            item
            for item in (deserialize_icecat_raw_item(entry) for entry in payload.get("items", []))
            if item is not None
        ]

    classify_result = classify_open_icecat_catalog_items(list(raw_items or []))
    items = list(classify_result.pop("items", []))
    output_file = (output_path or "").strip()
    if output_file:
        payload = {
            **source_payload,
            **classify_result,
            "elapsed_seconds": round(time.perf_counter() - started_at, 2),
            "items": [serialize_icecat_catalog_item(item) for item in items],
        }
        _write_json_file(Path(output_file), payload)
    summary = {
        **source_payload,
        **classify_result,
        "items_count": len(items),
        "output_path": output_file,
        "elapsed_seconds": round(time.perf_counter() - started_at, 2),
    }
    if logger is not None:
        logger.info(
            "icecat_classify_completed",
            extra={"event": "icecat_classify_completed", **summary},
        )
    return summary, items


def _index_icecat_catalog_items(*, items: list, incremental_mode: bool, logger=None) -> dict:
    from sqlalchemy import delete

    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.models import ProductVectorIndex
    from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db

    settings = Settings.from_env()
    started_at = time.perf_counter()
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    vector_indexer = SimpleVectorIndexer(dimensions=settings.vector_embedding_dimensions)

    items = _dedupe_icecat_items(list(items))
    items.sort(key=lambda item: (item.product_type, item.product_id, item.datasheet_url))

    vector_rows_upserted = 0
    rows_deleted_before_rebuild = 0
    existing_rows_before_append = 0
    existing_items_reused = 0
    new_items_appended = 0
    if logger is not None:
        logger.info(
            "icecat_index_started",
            extra={
                "event": "icecat_index_started",
                "items_received": len(items),
                "incremental_mode": bool(incremental_mode),
            },
        )
    with session_factory() as session:
        existing_icecat_rows = (
            session.query(ProductVectorIndex)
            .filter(ProductVectorIndex.ma_tbmt == "ICECAT-CATALOG")
            .order_by(ProductVectorIndex.device_index.asc(), ProductVectorIndex.id.asc())
            .all()
        )
        existing_rows_before_append = len(existing_icecat_rows)
        identity_state = _build_existing_icecat_identity_state(existing_icecat_rows)
        repository = TbmtHardwareRepository(session)
        session.rollback()
        with session.begin():
            if not incremental_mode:
                delete_result = session.execute(
                    delete(ProductVectorIndex).where(ProductVectorIndex.ma_tbmt == "ICECAT-CATALOG")
                )
                rows_deleted_before_rebuild = int(delete_result.rowcount or 0)

            rows: list[ProductVectorInsertData] = []
            for index, item in enumerate(items, start=1):
                if incremental_mode:
                    device_index, existing_vector_key, was_existing = _assign_icecat_incremental_identity(
                        item=item,
                        identity_state=identity_state,
                    )
                    if was_existing:
                        existing_items_reused += 1
                    else:
                        new_items_appended += 1
                else:
                    device_index = index
                    existing_vector_key = None
                supplier = (item.brand or "").strip() or None
                category = (item.category or "").strip()
                label_tail = supplier or "Icecat"
                if category:
                    label_tail = f"{label_tail} | {category}"
                document = vector_indexer.build_document(
                    ma_tbmt="ICECAT-CATALOG",
                    device_index=device_index,
                    device_label=f"{item.product_type} | {label_tail}",
                    product_type=item.product_type,
                    supplier=supplier,
                    product_name=item.product_name,
                    datasheet_url=item.datasheet_url,
                    product_profile_text=item.spec_text,
                )
                rows.append(
                    ProductVectorInsertData(
                        vector_key=existing_vector_key or document.vector_key,
                        ma_tbmt="ICECAT-CATALOG",
                        device_index=document.device_index,
                        product_type=document.product_type,
                        supplier=document.supplier,
                        product_name=document.product_name,
                        datasheet_url=document.datasheet_url,
                        content=document.content,
                        embedding=document.embedding_json,
                    )
                )
            if rows:
                vector_rows_upserted = repository.upsert_product_vectors(rows, commit=False)

    engine.dispose()
    result = {
        "items_indexed": len(items),
        "incremental_mode": bool(incremental_mode),
        "existing_rows_before_append": existing_rows_before_append,
        "existing_items_reused": existing_items_reused,
        "new_items_appended": new_items_appended,
        "rows_deleted_before_rebuild": rows_deleted_before_rebuild,
        "vector_rows_upserted": vector_rows_upserted,
        "elapsed_seconds": round(time.perf_counter() - started_at, 2),
    }
    if logger is not None:
        logger.info(
            "icecat_index_completed",
            extra={"event": "icecat_index_completed", **result},
        )
    return result


def _write_json_file(path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_icecat_items_for_index(
    *,
    classified_input_path: str | None,
    raw_input_path: str | None,
    classified_output_path: str | None,
    logger=None,
) -> tuple[dict | None, list]:
    from src.services.icecat_catalog import deserialize_icecat_catalog_item

    normalized_classified_path = (classified_input_path or "").strip()
    if normalized_classified_path:
        classified_file = Path(normalized_classified_path)
        if classified_file.is_file():
            payload = json.loads(classified_file.read_text(encoding="utf-8"))
            items = [
                item
                for item in (
                    deserialize_icecat_catalog_item(entry) for entry in payload.get("items", [])
                )
                if item is not None
            ]
            return None, items

    normalized_raw_path = (raw_input_path or "").strip()
    if normalized_raw_path and Path(normalized_raw_path).is_file():
        classify_result, items = _classify_icecat_catalog_items(
            raw_items=None,
            input_path=normalized_raw_path,
            output_path=classified_output_path,
            logger=logger,
        )
        return classify_result, items

    attempted_paths: list[str] = []
    if normalized_classified_path:
        attempted_paths.append(f"classified={Path(normalized_classified_path).as_posix()}")
    if normalized_raw_path:
        attempted_paths.append(f"raw={Path(normalized_raw_path).as_posix()}")
    attempted_text = ", ".join(attempted_paths) if attempted_paths else "khong co path nao duoc cau hinh"
    raise FileNotFoundError(
        "Khong tim thay file Icecat de index. "
        "Hay chay `python -m src.main --crawl-icecat-raw` roi "
        "`python -m src.main --classify-icecat`, "
        "hoac dung `python -m src.main --build-icecat-catalog`. "
        f"Da thu: {attempted_text}."
    )


def _dedupe_icecat_items(items: list) -> list:
    deduped: dict[tuple[str, str], object] = {}
    for item in items:
        product_type = (getattr(item, "product_type", "") or "").strip().lower()
        datasheet_url = (getattr(item, "datasheet_url", "") or "").strip().lower()
        product_id = (getattr(item, "product_id", "") or "").strip().lower()
        identity = datasheet_url or product_id
        if not identity:
            continue
        key = (product_type, identity)
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = item
            continue
        existing_score = len((getattr(existing, "spec_text", "") or "").strip())
        candidate_score = len((getattr(item, "spec_text", "") or "").strip())
        if candidate_score > existing_score:
            deduped[key] = item
    return list(deduped.values())


def _normalize_icecat_identity(*, datasheet_url: str | None, product_name: str | None) -> str:
    normalized_url = (datasheet_url or "").strip().lower()
    if normalized_url:
        return normalized_url
    normalized_name = (product_name or "").strip().lower()
    if normalized_name:
        return normalized_name
    return ""


def _build_existing_icecat_identity_state(rows) -> dict[str, object]:
    identity_to_row: dict[str, dict[str, object]] = {}
    max_device_index = 0
    for row in rows:
        device_index = int(getattr(row, "device_index", 0) or 0)
        max_device_index = max(max_device_index, device_index)
        identity = _normalize_icecat_identity(
            datasheet_url=getattr(row, "datasheet_url", None),
            product_name=getattr(row, "product_name", None),
        )
        if not identity or identity in identity_to_row:
            continue
        identity_to_row[identity] = {
            "device_index": device_index,
            "vector_key": (getattr(row, "vector_key", "") or "").strip() or None,
        }
    return {
        "identity_to_row": identity_to_row,
        "max_device_index": max_device_index,
        "new_index_by_identity": {},
    }


def _assign_icecat_incremental_identity(*, item, identity_state: dict[str, object]) -> tuple[int, str | None, bool]:
    identity = _normalize_icecat_identity(
        datasheet_url=getattr(item, "datasheet_url", None),
        product_name=getattr(item, "product_name", None),
    )
    identity_to_row = identity_state["identity_to_row"]
    new_index_by_identity = identity_state["new_index_by_identity"]
    existing_row = identity_to_row.get(identity) if identity else None
    if existing_row is not None:
        return (
            int(existing_row.get("device_index", 0) or 0),
            str(existing_row.get("vector_key", "") or "").strip() or None,
            True,
        )
    if identity and identity in new_index_by_identity:
        return int(new_index_by_identity[identity]), None, False
    next_index = int(identity_state["max_device_index"]) + 1
    identity_state["max_device_index"] = next_index
    if identity:
        new_index_by_identity[identity] = next_index
    return next_index, None, False


