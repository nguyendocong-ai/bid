from __future__ import annotations

import time

from src.use_cases.icecat_workflows import (
    _classify_icecat_catalog_items,
    _crawl_icecat_raw_items,
    _index_icecat_catalog_items,
)


def build_icecat_catalog(
    logger=None,
    *,
    username: str | None = None,
    password: str | None = None,
    language: str = "EN",
    index_url: str | None = None,
    index_input_path: str | None = None,
    max_products: int = 200,
    max_index_entries: int = 200000,
    timeout_seconds: int = 30,
    max_workers: int = 8,
    category_keywords: tuple[str, ...] | None = None,
    cache_enabled: bool = True,
    cache_dir: str | None = "./tmp/icecat_cache",
    index_cache_ttl_seconds: int = 86400,
    incremental_mode: bool = False,
) -> dict:
    started_at = time.perf_counter()
    if logger is not None:
        logger.info(
            "icecat_catalog_build_started",
            extra={
                "event": "icecat_catalog_build_started",
                "language": language,
                "max_products": max_products,
                "max_index_entries": max_index_entries,
                "timeout_seconds": timeout_seconds,
                "max_workers": max_workers,
                "cache_enabled": cache_enabled,
                "cache_dir": cache_dir or "",
                "index_cache_ttl_seconds": index_cache_ttl_seconds,
                "category_keywords": list(category_keywords or ()),
                "incremental_mode": bool(incremental_mode),
            },
        )
    crawl_started_at = time.perf_counter()
    crawl_result, raw_items = _crawl_icecat_raw_items(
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
        output_path=None,
        logger=logger,
    )
    crawl_elapsed_seconds = round(time.perf_counter() - crawl_started_at, 2)
    classify_started_at = time.perf_counter()
    classify_result, items = _classify_icecat_catalog_items(
        raw_items=raw_items,
        output_path=None,
        logger=logger,
    )
    classify_elapsed_seconds = round(time.perf_counter() - classify_started_at, 2)
    index_started_at = time.perf_counter()
    index_result = _index_icecat_catalog_items(
        items=items,
        incremental_mode=incremental_mode,
        logger=logger,
    )
    index_elapsed_seconds = round(time.perf_counter() - index_started_at, 2)
    result = {
        **crawl_result,
        **classify_result,
        **index_result,
        "crawl_elapsed_seconds": crawl_elapsed_seconds,
        "classify_elapsed_seconds": classify_elapsed_seconds,
        "index_elapsed_seconds": index_elapsed_seconds,
        "elapsed_seconds": round(time.perf_counter() - started_at, 2),
    }
    if logger is not None:
        logger.info(
            "icecat_catalog_build_completed",
            extra={"event": "icecat_catalog_build_completed", **result},
        )
    return result
