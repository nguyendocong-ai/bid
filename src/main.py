from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import urlparse


def _parse_filter_values(raw: str | None) -> tuple[str, ...] | None:
    if raw is None:
        return None
    parts = tuple(part.strip() for part in raw.split(",") if part.strip())
    return parts or None


def _env_int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_str(name: str, default: str) -> str:
    raw = (os.getenv(name) or "").strip()
    return raw or default


def _env_optional_str(name: str) -> str | None:
    raw = (os.getenv(name) or "").strip()
    return raw or None


def _env_bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "y", "on"}:
        return True
    if raw in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _format_missing_dependency_message(exc: ModuleNotFoundError) -> str | None:
    missing_name = (getattr(exc, "name", "") or "").strip()
    if not missing_name or missing_name.startswith("src"):
        return None
    interpreter = sys.executable or "python"
    return (
        f"Thieu dependency Python `{missing_name}` trong interpreter hien tai: `{interpreter}`. "
        "Hay chay bang `./bidding-env/Scripts/python -m src.main ...` "
        "hoac cai dependency vao interpreter nay truoc khi chay."
    )


def _load_url_cache_file(path_value: str | None) -> set[str]:
    cache_path = Path((path_value or "").strip())
    if not str(cache_path):
        return set()
    try:
        content = cache_path.read_text(encoding="utf-8")
    except OSError:
        return set()
    output: set[str] = set()
    for raw_line in content.splitlines():
        normalized = raw_line.strip().rstrip("/").lower()
        if normalized:
            output.add(normalized)
    return output


def _append_url_cache_file(path_value: str | None, urls: set[str]) -> int:
    cache_path = Path((path_value or "").strip())
    if not str(cache_path):
        return 0
    normalized_urls = {value.strip().rstrip("/").lower() for value in urls if value and value.strip()}
    if not normalized_urls:
        return 0
    existing = _load_url_cache_file(str(cache_path))
    pending = sorted(value for value in normalized_urls if value not in existing)
    if not pending:
        return 0
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with cache_path.open("a", encoding="utf-8") as handle:
        for value in pending:
            handle.write(f"{value}\n")
    return len(pending)


def _write_url_cache_file(path_value: str | None, urls: set[str]) -> int:
    cache_path = Path((path_value or "").strip())
    if not str(cache_path):
        return 0
    normalized_urls = sorted({value.strip().rstrip("/").lower() for value in urls if value and value.strip()})
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(normalized_urls)
    if payload:
        payload = f"{payload}\n"
    cache_path.write_text(payload, encoding="utf-8")
    return len(normalized_urls)


def _extract_json_result_from_output(raw_output: str) -> dict | None:
    for raw_line in reversed((raw_output or "").splitlines()):
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


ICECAT_NEXT_DATA_SCRIPT_PATTERN = re.compile(
    r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(?P<payload>.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
XNK_SPEC_URL_PREFIX = "https://xnk.local/spec/"
ICECAT_MEDIA_ASSET_SUFFIXES = {".mp4", ".mov", ".avi", ".wmv", ".m4v", ".webm"}


def _should_stream_parallel_batch_line(line: str) -> bool:
    normalized = (line or "").strip()
    if not normalized:
        return False
    if normalized.startswith("{") and normalized.endswith("}"):
        return False

    lowered = normalized.lower()
    if any(
        marker in lowered
        for marker in (
            "datasheet_text_cache_backfill_started",
            "datasheet_text_cache_backfill_completed",
        )
    ):
        return False
    if any(
        marker in lowered
        for marker in (
            "datasheet_text_cache_backfill_progress",
            " warning ",
            " error ",
            " traceback",
            "exception",
        )
    ):
        return True
    return False


def _normalize_url_host(value: str | None) -> str:
    candidate = (value or "").strip()
    if not candidate:
        return ""
    host = (urlparse(candidate).netloc or "").strip().lower()
    return host[4:] if host.startswith("www.") else host


def _is_icecat_html_page_url(value: str | None) -> bool:
    candidate = (value or "").strip()
    if not candidate:
        return False
    parsed = urlparse(candidate)
    host = (parsed.netloc or "").strip().lower()
    path = (parsed.path or "").strip().rstrip("/").lower()
    return host == "coc.icecat.biz" and bool(path)


def _is_synthetic_xnk_datasheet_url(value: str | None) -> bool:
    candidate = (value or "").strip().lower()
    return bool(candidate) and candidate.startswith(XNK_SPEC_URL_PREFIX)


def _is_icecat_media_asset_url(value: str | None) -> bool:
    candidate = (value or "").strip()
    if not candidate:
        return False
    parsed = urlparse(candidate)
    host = (parsed.netloc or "").strip().lower()
    path = (parsed.path or "").strip().lower()
    suffix = Path(path).suffix.lower()
    return host == "objects.icecat.biz" and suffix in ICECAT_MEDIA_ASSET_SUFFIXES


def _should_skip_datasheet_text_backfill_url(value: str | None) -> bool:
    return _is_synthetic_xnk_datasheet_url(value) or _is_icecat_media_asset_url(value)


def _should_retry_failed_backfill_url(value: str | None) -> bool:
    return _is_icecat_html_page_url(value)


def _extract_icecat_next_data_payload(html_text: str) -> str:
    match = ICECAT_NEXT_DATA_SCRIPT_PATTERN.search(html_text or "")
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group("payload") or "").strip()


def _parse_parallel_batch_progress_line(line: str) -> dict | None:
    normalized = (line or "").strip()
    if not normalized or "datasheet_text_cache_backfill_progress" not in normalized:
        return None

    if normalized.startswith("{") and normalized.endswith("}"):
        try:
            parsed = json.loads(normalized)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict) and parsed.get("event") == "datasheet_text_cache_backfill_progress":
            return {
                "batch_index": int(parsed.get("batch_index") or 0),
                "batch_count": int(parsed.get("batch_count") or 0),
                "processed_urls": int(parsed.get("processed_urls") or 0),
                "pending_urls": int(parsed.get("pending_urls") or 0),
                "progress_pct": float(parsed.get("progress_pct") or 0.0),
                "urls_per_second": float(parsed.get("urls_per_second") or 0.0),
                "cached_written": int(parsed.get("cached_written") or 0),
                "extract_failed": int(parsed.get("extract_failed") or 0),
                "elapsed_seconds": float(parsed.get("elapsed_seconds") or 0.0),
            }

    def _extract_number(field_name: str) -> float | None:
        match = re.search(rf"{re.escape(field_name)}=([0-9]+(?:\.[0-9]+)?)", normalized)
        if match is None:
            return None
        try:
            return float(match.group(1))
        except ValueError:
            return None

    batch_index = _extract_number("batch_index")
    if batch_index is None:
        batch_index = _extract_number("batch")
    if batch_index is None:
        return None

    return {
        "batch_index": int(batch_index),
        "batch_count": int(_extract_number("batch_count") or 0),
        "processed_urls": int(_extract_number("processed_urls") or 0),
        "pending_urls": int(_extract_number("pending_urls") or 0),
        "progress_pct": float(_extract_number("progress_pct") or 0.0),
        "urls_per_second": float(_extract_number("urls_per_second") or 0.0),
        "cached_written": int(_extract_number("cached_written") or 0),
        "extract_failed": int(_extract_number("extract_failed") or 0),
        "elapsed_seconds": float(_extract_number("elapsed_seconds") or 0.0),
    }


def _format_parallel_backfill_summary(
    *,
    completed_batches: int,
    total_batches: int,
    running_batches: int,
    succeeded_batches: int,
    failed_batches: int,
    elapsed_seconds: float,
    batch_progress: dict[int, dict],
) -> str:
    reporting_batches = len(batch_progress)
    processed_urls = sum(int(item.get("processed_urls") or 0) for item in batch_progress.values())
    pending_urls = sum(int(item.get("pending_urls") or 0) for item in batch_progress.values())
    urls_per_second = round(sum(float(item.get("urls_per_second") or 0.0) for item in batch_progress.values()), 2)
    progress_pct = round((processed_urls / pending_urls) * 100, 2) if pending_urls else 0.0
    remaining_urls = max(0, pending_urls - processed_urls)
    eta_minutes = round((remaining_urls / urls_per_second) / 60, 2) if urls_per_second > 0 else 0.0
    silent_batches = sorted(index for index in range(1, total_batches + 1) if index not in batch_progress)

    parts = [
        "[dtc summary]",
        f"completed_batches={completed_batches}/{total_batches}",
        f"running_batches={running_batches}",
        f"succeeded={succeeded_batches}",
        f"failed={failed_batches}",
        f"reporting_batches={reporting_batches}/{total_batches}",
        f"processed_urls={processed_urls}/{pending_urls}",
        f"progress_pct={progress_pct}",
        f"urls_per_second={urls_per_second}",
        f"eta_minutes={eta_minutes}",
    ]
    if silent_batches:
        parts.append(f"silent_batches={','.join(str(value) for value in silent_batches)}")
    parts.append(f"elapsed_seconds={round(elapsed_seconds, 2)}")
    return " ".join(parts)


def backfill_product_types(logger=None) -> dict:
    return backfill_derived_fields(logger=logger, only_outdated=False)


def backfill_derived_fields(logger=None, *, only_outdated: bool = True) -> dict:
    from sqlalchemy import select

    from src.ai.device_matcher import DeviceMatch, TbmtDeviceMatcher
    from src.ai.product_matcher import ProductMatcher
    from src.ai.spec_extractor import TECHNICAL_SPEC_EXTRACTOR_VERSION, TechnicalSpecExtractor
    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.models import TbmtHardware
    from src.db.repository import TbmtHardwareRepository, TbmtNormalizedSpecInsertData
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.pipeline import TbmtPipeline
    from src.services.tbmt_normalized_specs import (
        build_normalized_tbmt_query_text,
        build_tbmt_normalized_specs_content_hash,
        extract_normalized_tbmt_specs,
        serialize_normalized_tbmt_specs,
    )

    settings = Settings.from_env()
    backfill_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    spec_extractor = TechnicalSpecExtractor()
    product_matcher = ProductMatcher(
        enable_web_search=settings.web_search_enabled,
        enable_supplier_discovery_web_search=settings.web_search_supplier_discovery_enabled,
        enable_datasheet_web_search=settings.web_search_datasheet_enabled,
        supplier_site_search_enabled=False,
        supplier_site_search_min_action_delay_ms=settings.min_action_delay_ms,
        supplier_site_search_max_action_delay_ms=settings.max_action_delay_ms,
        supplier_site_search_locale=settings.locale,
        supplier_site_search_timezone_id=settings.timezone_id,
        supplier_site_seed_only_mode=settings.supplier_site_seed_only_mode,
        supplier_site_seed_cache_enabled=settings.supplier_site_seed_cache_enabled,
        supplier_site_seed_cache_file=settings.supplier_site_seed_cache_file,
        logger=backfill_logger,
        search_providers=settings.web_search_providers,
        search_result_limit=settings.web_search_result_limit,
    )
    device_matcher = TbmtDeviceMatcher(
        spec_extractor=spec_extractor,
        product_matcher=product_matcher,
    )
    vector_indexer = SimpleVectorIndexer(dimensions=settings.vector_embedding_dimensions)

    total = 0
    updated = 0
    skipped_no_source_text = 0
    skipped_current_version = 0
    bootstrapped_source_text_count = 0
    retrieval_top_k = max(1, int(settings.vector_retrieval_top_k))
    retrieval_min_score = float(settings.vector_retrieval_min_score)
    quality_min_score = float(settings.vector_url_quality_min_score)
    quality_weight = float(settings.vector_url_quality_weight)
    current_spec_version = int(TECHNICAL_SPEC_EXTRACTOR_VERSION)

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        rows = session.execute(select(TbmtHardware).order_by(TbmtHardware.id.asc())).scalars().all()
        total = len(rows)
        if backfill_logger is not None:
            backfill_logger.info(
                "backfill_started",
                extra={
                    "event": "backfill_started",
                    "total_records": total,
                    "only_outdated": only_outdated,
                    "current_spec_version": current_spec_version,
                    "retrieval_top_k": retrieval_top_k,
                    "retrieval_min_score": retrieval_min_score,
                },
            )
        for row in rows:
            stored_source_text = (getattr(row, "raw_extracted_text", None) or "").strip()
            source_text = stored_source_text or (row.technical_spec_text or "").strip()
            if not source_text:
                skipped_no_source_text += 1
                continue
            row_spec_version = int(getattr(row, "spec_extractor_version", 0) or 0)
            if only_outdated and stored_source_text and row_spec_version >= current_spec_version:
                skipped_current_version += 1
                continue
            spec_result = spec_extractor.extract(source_text)
            technical_spec_text = (spec_result.technical_spec_text or "").strip()
            if not technical_spec_text:
                skipped_no_source_text += 1
                continue
            fallback = spec_result.product_type
            blocks = device_matcher.extract_device_blocks(
                technical_spec_text=technical_spec_text,
                fallback_product_type=fallback,
            )
            product_type_summary = TbmtDeviceMatcher.summarize_product_types(
                [block.product_type for block in blocks],
                fallback_product_type=fallback,
            )
            supplier_hints_by_product_type: dict[str, tuple[str, ...]] = {}
            for block in blocks:
                product_type = (block.product_type or "").strip()
                if not product_type or product_type in supplier_hints_by_product_type:
                    continue
                supplier_hints_by_product_type[product_type] = product_matcher.discover_suppliers_by_product_type(
                    product_type=product_type,
                )
            suppliers = TbmtDeviceMatcher.format_suppliers_by_product_type(
                [block.product_type for block in blocks],
                supplier_hints_by_product_type=supplier_hints_by_product_type,
            )
            normalized_specs_by_block: dict[int, list] = {}
            normalized_tbmt_items: list[TbmtNormalizedSpecInsertData] = []
            for block in blocks:
                block_index = int(getattr(block, "index", 0) or 0)
                block_text = str(getattr(block, "text", "") or "").strip()
                block_label = str(getattr(block, "label", "") or "").strip()
                product_type = str(getattr(block, "product_type", "") or "").strip()
                normalized_specs = extract_normalized_tbmt_specs(
                    technical_spec_text=block_text,
                    product_type=product_type,
                    device_label=block_label,
                )
                normalized_specs_by_block[block_index] = normalized_specs
                if not normalized_specs:
                    continue
                normalized_tbmt_items.append(
                    TbmtNormalizedSpecInsertData(
                        ma_tbmt=row.ma_tbmt,
                        device_index=block_index,
                        device_label=block_label or None,
                        product_type=product_type or None,
                        technical_spec_text=block_text or None,
                        entry_count=len(normalized_specs),
                        specs_json=serialize_normalized_tbmt_specs(normalized_specs),
                        source_kind="backfill_derived_fields",
                        content_hash=build_tbmt_normalized_specs_content_hash(
                            product_type=product_type,
                            device_label=block_label,
                            technical_spec_text=block_text,
                        ),
                    )
                )
            repository.replace_tbmt_normalized_specs(
                ma_tbmt=row.ma_tbmt,
                items=normalized_tbmt_items,
            )
            has_changes = False
            if (getattr(row, "raw_extracted_text", None) or "").strip() != source_text:
                if not stored_source_text:
                    bootstrapped_source_text_count += 1
                row.raw_extracted_text = source_text
                has_changes = True
            if row.technical_spec_text != technical_spec_text:
                row.technical_spec_text = technical_spec_text
                has_changes = True
            if row.product_type != product_type_summary:
                row.product_type = product_type_summary
                has_changes = True
            if int(getattr(row, "spec_extractor_version", 0) or 0) != current_spec_version:
                row.spec_extractor_version = current_spec_version
                has_changes = True
            if row.suppliers != suppliers:
                row.suppliers = suppliers
                has_changes = True

            if not settings.vector_index_enabled:
                if has_changes:
                    updated += 1
                continue

            retrieved_matches: list[DeviceMatch] = []
            xnk_retrieval_enabled = bool(getattr(settings, "xnk_retrieval_enabled", True))
            strict_product_type_matching = bool(
                getattr(settings, "vector_strict_product_type_matching", True)
            )
            for block in blocks:
                normalized_specs = normalized_specs_by_block.get(int(getattr(block, "index", 0) or 0), [])
                effective_block_text = build_normalized_tbmt_query_text(
                    technical_spec_text=block.text,
                    normalized_specs=normalized_specs,
                )
                query_text = TbmtPipeline.build_vector_query_text(
                    block_label=block.label,
                    block_text=block.text,
                    product_type=block.product_type,
                    normalized_specs=normalized_specs,
                )
                query_embedding = vector_indexer.embed_text(query_text)
                matches = TbmtPipeline._collect_compatible_vector_matches(
                    repository=repository,
                    query_embedding=query_embedding,
                    product_type=block.product_type,
                    block_label=block.label,
                    block_text=block.text,
                    min_score=retrieval_min_score,
                    top_k=retrieval_top_k,
                    xnk_retrieval_enabled=xnk_retrieval_enabled,
                    strict_product_type_matching=strict_product_type_matching,
                )
                matches = TbmtPipeline._filter_disabled_sources(
                    matches=matches,
                    xnk_retrieval_enabled=xnk_retrieval_enabled,
                )
                matches = TbmtPipeline._rerank_matches_by_datasheet_relevance(
                    repository=repository,
                    technical_spec_text=effective_block_text,
                    product_type=block.product_type,
                    matches=matches,
                )
                display_matches = matches[:retrieval_top_k]
                matched = display_matches[0] if display_matches else None
                retrieved_matches.append(
                    DeviceMatch(
                        index=block.index,
                        label=block.label,
                        product_type=block.product_type,
                        matched_product_name=matched.product_name if matched is not None else None,
                        datasheet_url=TbmtPipeline._format_ranked_datasheet_urls(
                            matches=display_matches,
                            product_type=block.product_type,
                            min_quality_score=quality_min_score,
                            quality_weight=quality_weight,
                        ),
                    )
                )

            matched_product_name = TbmtDeviceMatcher.format_matched_product_names(retrieved_matches)
            datasheet_summary = TbmtDeviceMatcher.format_datasheet_urls(retrieved_matches)
            if row.matched_product_name != matched_product_name:
                row.matched_product_name = matched_product_name
                has_changes = True
            if row.datasheet_url != datasheet_summary:
                row.datasheet_url = datasheet_summary
                has_changes = True

            if has_changes:
                updated += 1

        session.commit()

    engine.dispose()
    result = {
        "total_records": total,
        "updated_records": updated,
        "skipped_no_source_text": skipped_no_source_text,
        "skipped_current_version": skipped_current_version,
        "bootstrapped_source_text_count": bootstrapped_source_text_count,
        "spec_extractor_version": current_spec_version,
        "only_outdated": only_outdated,
        "vector_rows_upserted": 0,
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "backfill_completed",
            extra={"event": "backfill_completed", **result},
        )
    return result


def build_datasheet_catalog(
    logger=None,
    *,
    product_types_filter: tuple[str, ...] | None = None,
    suppliers_filter: tuple[str, ...] | None = None,
) -> dict:
    started_at = time.perf_counter()
    from src.ai.product_matcher import ProductMatcher, SUPPLIER_HINTS_BY_PRODUCT_TYPE
    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.repository import (
        DatasheetMetadataInsertData,
        DatasheetNormalizedSpecInsertData,
        DatasheetStructuredSpecInsertData,
        DatasheetTextCacheInsertData,
        ProductVectorInsertData,
        TbmtHardwareRepository,
    )
    from src.db.session import build_engine, build_session_factory, init_db
    from src.files.downloader import FileDownloadError, FileDownloader
    from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError
    from src.services.datasheet_normalized_specs import (
        build_normalized_specs_content_hash,
        extract_normalized_datasheet_specs,
        serialize_normalized_datasheet_specs,
        supports_normalized_specs,
    )
    from src.services.datasheet_structured_specs import (
        extract_structured_datasheet_specs,
        serialize_structured_datasheet_specs,
    )

    settings = Settings.from_env()
    catalog_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    product_matcher = ProductMatcher(
        enable_web_search=settings.web_search_enabled,
        enable_supplier_discovery_web_search=settings.web_search_supplier_discovery_enabled,
        enable_datasheet_web_search=settings.web_search_datasheet_enabled,
        supplier_site_search_enabled=settings.supplier_site_search_enabled,
        supplier_site_search_headless=settings.headless,
        supplier_site_search_timeout_ms=settings.timeout_ms,
        supplier_site_search_max_result_links=max(
            settings.supplier_site_max_result_links,
            settings.catalog_supplier_site_max_result_links,
        ),
        supplier_site_search_max_crawl_pages=settings.supplier_site_max_crawl_pages,
        supplier_site_search_min_action_delay_ms=settings.min_action_delay_ms,
        supplier_site_search_max_action_delay_ms=settings.max_action_delay_ms,
        supplier_site_search_locale=settings.locale,
        supplier_site_search_timezone_id=settings.timezone_id,
        supplier_site_url_seeding_enabled=settings.supplier_site_url_seeding_enabled,
        supplier_site_url_seeding_source=settings.supplier_site_url_seeding_source,
        supplier_site_url_seeding_max_urls=settings.supplier_site_url_seeding_max_urls,
        supplier_site_url_seeding_live_check=settings.supplier_site_url_seeding_live_check,
        supplier_site_url_seeding_pattern=settings.supplier_site_url_seeding_pattern,
        supplier_site_seed_only_mode=settings.supplier_site_seed_only_mode,
        supplier_site_seed_cache_enabled=settings.supplier_site_seed_cache_enabled,
        supplier_site_seed_cache_file=settings.supplier_site_seed_cache_file,
        logger=catalog_logger,
        timeout_seconds=max(4, min(6, settings.timeout_ms // 1000)),
        search_retry_attempts=1,
        search_min_interval_seconds=0.1,
        search_providers=settings.web_search_providers,
        search_result_limit=max(
            settings.web_search_result_limit,
            settings.catalog_web_search_result_limit,
        ),
    )
    vector_indexer = SimpleVectorIndexer(dimensions=settings.vector_embedding_dimensions)
    datasheet_downloader = FileDownloader(
        target_dir=settings.download_dir,
        max_file_size_bytes=settings.max_attachment_size_bytes,
        timeout_seconds=max(5, settings.timeout_ms // 1000),
        logger=catalog_logger,
    )
    datasheet_extractor = DocumentTextExtractor(logger=catalog_logger, enable_ocr_fallback=True)

    def extract_datasheet_text(datasheet_url: str) -> str | None:
        downloaded_path: Path | None = None
        try:
            downloaded = datasheet_downloader.download(datasheet_url)
            downloaded_path = downloaded.path
        except FileDownloadError:
            return None

        try:
            text = datasheet_extractor.extract_text(downloaded.path)
        except UnsupportedFormatError:
            return None
        except Exception:
            return None
        finally:
            if downloaded_path is not None and not settings.keep_downloaded_files:
                downloaded_path.unlink(missing_ok=True)

        normalized = (text or "").strip()
        if not normalized:
            return None
        return normalized

    pair_total = 0
    pair_with_urls = 0
    candidate_urls_total = 0
    skipped_known_urls = 0
    skipped_failed_cached = 0
    skipped_extract_failed = 0
    datasheet_found_urls = 0
    vector_rows_upserted = 0
    search_elapsed_total = 0.0
    extract_elapsed_total = 0.0
    prepare_elapsed_total = 0.0
    index_elapsed_total = 0.0
    failed_url_cache_enabled = bool(settings.catalog_failed_datasheet_url_cache_enabled)
    failed_datasheet_urls = (
        _load_url_cache_file(settings.catalog_failed_datasheet_url_cache_file)
        if failed_url_cache_enabled
        else set()
    )
    initial_failed_datasheet_url_count = len(failed_datasheet_urls)
    new_failed_datasheet_urls: set[str] = set()
    product_type_filter_set = {
        value.strip().lower() for value in (product_types_filter or ()) if value.strip()
    }
    supplier_filter_set = {
        value.strip().lower() for value in (suppliers_filter or ()) if value.strip()
    }

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        rows: list[ProductVectorInsertData] = []
        raw_text_rows: list[DatasheetTextCacheInsertData] = []
        metadata_rows: list[DatasheetMetadataInsertData] = []
        structured_spec_rows: list[DatasheetStructuredSpecInsertData] = []
        normalized_spec_rows: list[DatasheetNormalizedSpecInsertData] = []
        known_datasheet_urls = repository.list_known_datasheet_urls()
        device_index = 0
        max_datasheets_per_pair = max(1, int(settings.catalog_max_datasheets_per_pair))
        total_pairs = 0
        for product_type, suppliers in SUPPLIER_HINTS_BY_PRODUCT_TYPE.items():
            if product_type_filter_set and product_type.lower() not in product_type_filter_set:
                continue
            for supplier in suppliers:
                if supplier_filter_set and supplier.lower() not in supplier_filter_set:
                    continue
                total_pairs += 1
        if catalog_logger is not None:
            catalog_logger.info(
                "catalog_build_started",
                extra={
                    "event": "catalog_build_started",
                    "total_pairs": total_pairs,
                    "known_datasheet_urls": len(known_datasheet_urls),
                    "known_failed_datasheet_urls": initial_failed_datasheet_url_count,
                    "failed_url_cache_enabled": failed_url_cache_enabled,
                    "max_datasheets_per_pair": max_datasheets_per_pair,
                    "product_types_filter": list(product_types_filter or ()),
                    "suppliers_filter": list(suppliers_filter or ()),
                },
            )

        for product_type, suppliers in SUPPLIER_HINTS_BY_PRODUCT_TYPE.items():
            if product_type_filter_set and product_type.lower() not in product_type_filter_set:
                continue
            for supplier in suppliers:
                if supplier_filter_set and supplier.lower() not in supplier_filter_set:
                    continue
                pair_total += 1
                pair_started_at = time.perf_counter()
                pair_progress_pct = round((pair_total / total_pairs) * 100, 2) if total_pairs else 100.0
                if catalog_logger is not None:
                    catalog_logger.info(
                        "catalog_pair_started",
                        extra={
                            "event": "catalog_pair_started",
                            "pair_index": pair_total,
                            "total_pairs": total_pairs,
                            "pair_progress_pct": pair_progress_pct,
                            "product_type": product_type,
                            "supplier": supplier,
                        },
                    )
                pair_skipped_known = 0
                pair_skipped_failed_cached = 0
                pair_skipped_extract_failed = 0
                pair_datasheet_found = 0
                pair_rows_prepared = 0
                search_started_at = time.perf_counter()
                datasheet_urls = product_matcher.search_datasheets_by_product_type(
                    product_type=product_type,
                    supplier_hints=(supplier,),
                    excluded_urls=known_datasheet_urls | failed_datasheet_urls,
                    max_results=max_datasheets_per_pair,
                )
                pair_search_elapsed = time.perf_counter() - search_started_at
                search_elapsed_total += pair_search_elapsed
                if not datasheet_urls:
                    if catalog_logger is not None:
                        catalog_logger.info(
                            "catalog_pair_completed",
                            extra={
                                "event": "catalog_pair_completed",
                                "pair_index": pair_total,
                                "total_pairs": total_pairs,
                                "pair_progress_pct": pair_progress_pct,
                                "product_type": product_type,
                                "supplier": supplier,
                                "candidate_count": 0,
                                "datasheet_found_count": 0,
                                "rows_prepared": 0,
                                "skipped_known_urls": 0,
                                "skipped_failed_cached": 0,
                                "skipped_extract_failed": 0,
                                "search_elapsed_seconds": round(pair_search_elapsed, 2),
                                "extract_elapsed_seconds": 0.0,
                                "prepare_elapsed_seconds": 0.0,
                                "pair_elapsed_seconds": round(time.perf_counter() - pair_started_at, 2),
                            },
                        )
                    continue
                if catalog_logger is not None:
                    catalog_logger.info(
                        "catalog_pair_candidates_found",
                        extra={
                            "event": "catalog_pair_candidates_found",
                            "pair_index": pair_total,
                            "product_type": product_type,
                            "supplier": supplier,
                            "candidate_count": len(datasheet_urls),
                        },
                    )
                pair_with_urls += 1
                candidate_urls_total += len(datasheet_urls)
                pair_extract_elapsed = 0.0
                pair_prepare_elapsed = 0.0
                for datasheet_url in datasheet_urls:
                    normalized_url = (datasheet_url or "").strip().rstrip("/").lower()
                    if not normalized_url or normalized_url in known_datasheet_urls:
                        skipped_known_urls += 1
                        pair_skipped_known += 1
                        continue
                    if normalized_url in failed_datasheet_urls:
                        skipped_failed_cached += 1
                        pair_skipped_failed_cached += 1
                        continue
                    extract_started_at = time.perf_counter()
                    datasheet_text = extract_datasheet_text(datasheet_url)
                    extract_elapsed = time.perf_counter() - extract_started_at
                    extract_elapsed_total += extract_elapsed
                    pair_extract_elapsed += extract_elapsed
                    if not datasheet_text:
                        skipped_extract_failed += 1
                        pair_skipped_extract_failed += 1
                        failed_datasheet_urls.add(normalized_url)
                        new_failed_datasheet_urls.add(normalized_url)
                        continue
                    datasheet_found_urls += 1
                    pair_datasheet_found += 1
                    prepare_started_at = time.perf_counter()
                    profile_datasheet_text = datasheet_text[:12000] if len(datasheet_text) > 12000 else datasheet_text
                    profile = product_matcher.build_product_profile(
                        product_type=product_type,
                        matched_product_name=None,
                        datasheet_url=datasheet_url,
                        datasheet_text=profile_datasheet_text,
                        supplier_hints=(supplier,),
                    )
                    device_index += 1
                    document = vector_indexer.build_document(
                        ma_tbmt="DATASHEET-CATALOG",
                        device_index=device_index,
                        device_label=f"{product_type} | {supplier}",
                        product_type=profile.product_type,
                        supplier=profile.supplier or supplier,
                        product_name=profile.product_name,
                        datasheet_url=profile.datasheet_url,
                        product_profile_text=profile.summary_text,
                    )
                    rows.append(
                        ProductVectorInsertData(
                            vector_key=document.vector_key,
                            ma_tbmt="DATASHEET-CATALOG",
                            device_index=document.device_index,
                            product_type=document.product_type,
                            supplier=document.supplier,
                            product_name=document.product_name,
                            datasheet_url=document.datasheet_url,
                            content=document.content,
                            embedding=document.embedding_json,
                        )
                    )
                    raw_text_rows.append(
                        DatasheetTextCacheInsertData(
                            datasheet_url=profile.datasheet_url or datasheet_url,
                            raw_text=datasheet_text,
                        )
                    )
                    metadata_rows.append(
                        DatasheetMetadataInsertData(
                            datasheet_url=profile.datasheet_url or datasheet_url,
                            product_type=profile.product_type,
                            supplier=profile.supplier or supplier,
                            product_name=profile.product_name,
                            model_hint=profile.model_hint,
                            source_kind="vendor_catalog",
                            content_hash=hashlib.sha256(datasheet_text.encode("utf-8")).hexdigest(),
                        )
                    )
                    structured_specs = extract_structured_datasheet_specs(datasheet_text)
                    if structured_specs:
                        structured_spec_dicts = [entry.to_dict() for entry in structured_specs]
                        structured_spec_rows.append(
                            DatasheetStructuredSpecInsertData(
                                datasheet_url=profile.datasheet_url or datasheet_url,
                                product_type=profile.product_type,
                                entry_count=len(structured_specs),
                                specs_json=serialize_structured_datasheet_specs(structured_specs),
                                source_kind="vendor_catalog",
                                content_hash=hashlib.sha256(datasheet_text.encode("utf-8")).hexdigest(),
                            )
                        )
                        if supports_normalized_specs(profile.product_type):
                            normalized_specs = extract_normalized_datasheet_specs(
                                product_type=profile.product_type,
                                structured_specs=structured_spec_dicts,
                            )
                            if normalized_specs:
                                normalized_spec_rows.append(
                                    DatasheetNormalizedSpecInsertData(
                                        datasheet_url=profile.datasheet_url or datasheet_url,
                                        product_type=profile.product_type,
                                        entry_count=len(normalized_specs),
                                        specs_json=serialize_normalized_datasheet_specs(normalized_specs),
                                        source_kind="vendor_catalog",
                                        content_hash=build_normalized_specs_content_hash(
                                            product_type=profile.product_type,
                                            structured_specs=structured_spec_dicts,
                                        ),
                                    )
                                )
                    prepare_elapsed = time.perf_counter() - prepare_started_at
                    prepare_elapsed_total += prepare_elapsed
                    pair_prepare_elapsed += prepare_elapsed
                    pair_rows_prepared += 1
                    known_datasheet_urls.add(normalized_url)
                if catalog_logger is not None:
                    catalog_logger.info(
                        "catalog_pair_completed",
                        extra={
                            "event": "catalog_pair_completed",
                            "pair_index": pair_total,
                            "total_pairs": total_pairs,
                            "pair_progress_pct": pair_progress_pct,
                            "product_type": product_type,
                            "supplier": supplier,
                            "candidate_count": len(datasheet_urls),
                            "datasheet_found_count": pair_datasheet_found,
                            "rows_prepared": pair_rows_prepared,
                            "skipped_known_urls": pair_skipped_known,
                            "skipped_failed_cached": pair_skipped_failed_cached,
                            "skipped_extract_failed": pair_skipped_extract_failed,
                            "search_elapsed_seconds": round(pair_search_elapsed, 2),
                            "extract_elapsed_seconds": round(pair_extract_elapsed, 2),
                            "prepare_elapsed_seconds": round(pair_prepare_elapsed, 2),
                            "pair_elapsed_seconds": round(time.perf_counter() - pair_started_at, 2),
                        },
                    )

        if catalog_logger is not None:
            catalog_logger.info(
                "catalog_index_started",
                extra={
                    "event": "catalog_index_started",
                    "rows_prepared": len(rows),
                },
            )
        index_started_at = time.perf_counter()
        if rows:
            vector_rows_upserted = repository.upsert_product_vectors(rows)
        if raw_text_rows:
            repository.upsert_datasheet_text_cache(raw_text_rows)
        if metadata_rows:
            repository.upsert_datasheet_metadata(metadata_rows)
        if structured_spec_rows:
            repository.upsert_datasheet_structured_specs(structured_spec_rows)
        if normalized_spec_rows:
            repository.upsert_datasheet_normalized_specs(normalized_spec_rows)
        index_elapsed_total = time.perf_counter() - index_started_at
        if catalog_logger is not None:
            catalog_logger.info(
                "catalog_index_completed",
                extra={
                    "event": "catalog_index_completed",
                    "rows_prepared": len(rows),
                    "vector_rows_upserted": vector_rows_upserted,
                    "index_elapsed_seconds": round(index_elapsed_total, 2),
                },
            )

    engine.dispose()
    failed_urls_cached = (
        _append_url_cache_file(settings.catalog_failed_datasheet_url_cache_file, new_failed_datasheet_urls)
        if failed_url_cache_enabled
        else 0
    )
    result = {
        "total_pairs": pair_total,
        "pairs_with_candidate_urls": pair_with_urls,
        "candidate_datasheet_urls": candidate_urls_total,
        "skipped_known_urls": skipped_known_urls,
        "skipped_failed_cached": skipped_failed_cached,
        "skipped_extract_failed": skipped_extract_failed,
        "datasheet_found_urls": datasheet_found_urls,
        "vector_rows_upserted": vector_rows_upserted,
        "failed_url_cache_enabled": failed_url_cache_enabled,
        "known_failed_datasheet_urls": initial_failed_datasheet_url_count,
        "new_failed_datasheet_urls": len(new_failed_datasheet_urls),
        "failed_urls_cached": failed_urls_cached,
        "search_elapsed_seconds": round(search_elapsed_total, 2),
        "extract_elapsed_seconds": round(extract_elapsed_total, 2),
        "prepare_elapsed_seconds": round(prepare_elapsed_total, 2),
        "index_elapsed_seconds": round(index_elapsed_total, 2),
        "elapsed_seconds": round(time.perf_counter() - started_at, 2),
    }
    if catalog_logger is not None:
        catalog_logger.info(
            "catalog_build_completed",
            extra={"event": "catalog_build_completed", **result},
        )
    return result


def _slice_backfill_batch(
    items: list[str],
    *,
    batch_count: int | None = None,
    batch_index: int | None = None,
) -> tuple[list[str], int, int]:
    ordered = list(items or [])
    if batch_count is None and batch_index is None:
        total = len(ordered)
        if total <= 0:
            return [], 0, 0
        return ordered, 1, 1

    resolved_batch_count = int(batch_count or 1)
    resolved_batch_index = int(batch_index or 1)
    if resolved_batch_count <= 0:
        raise ValueError("batch_count must be >= 1")
    if resolved_batch_index <= 0:
        raise ValueError("batch_index must be >= 1")
    if resolved_batch_index > resolved_batch_count:
        raise ValueError("batch_index must be between 1 and batch_count")
    total = len(ordered)
    if total <= 0:
        return [], resolved_batch_index, resolved_batch_count

    base_size = total // resolved_batch_count
    remainder = total % resolved_batch_count
    start = (resolved_batch_index - 1) * base_size + min(resolved_batch_index - 1, remainder)
    size = base_size + (1 if resolved_batch_index <= remainder else 0)
    end = start + size
    return ordered[start:end], resolved_batch_index, resolved_batch_count


def backfill_datasheet_text_cache(
    logger=None,
    *,
    batch_count: int | None = None,
    batch_index: int | None = None,
) -> dict:
    started_at = time.perf_counter()
    from src.config import Settings
    from src.db.repository import DatasheetTextCacheInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.files.downloader import FileDownloadError, FileDownloader
    from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError

    settings = Settings.from_env()
    backfill_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    datasheet_downloader = FileDownloader(
        target_dir=settings.download_dir,
        max_file_size_bytes=settings.max_attachment_size_bytes,
        timeout_seconds=max(5, settings.timeout_ms // 1000),
        logger=backfill_logger,
    )
    datasheet_extractor = DocumentTextExtractor(logger=backfill_logger, enable_ocr_fallback=True)

    def extract_datasheet_text(datasheet_url: str) -> str | None:
        if _is_icecat_html_page_url(datasheet_url):
            timeout_seconds = max(5, settings.timeout_ms // 1000)
            user_agent = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/123.0 Safari/537.36"
            )
            try:
                request = urllib.request.Request(
                    datasheet_url,
                    headers={"User-Agent": user_agent},
                )
                with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                    charset = response.headers.get_content_charset() or "utf-8"
                    html_text = response.read().decode(charset, errors="replace")
            except Exception:
                return None

            normalized_html = (_extract_icecat_next_data_payload(html_text) or html_text or "").strip()
            return normalized_html or None

        downloaded_path: Path | None = None
        try:
            downloaded = datasheet_downloader.download(datasheet_url)
            downloaded_path = downloaded.path
        except FileDownloadError:
            return None

        try:
            text = datasheet_extractor.extract_text(downloaded.path)
        except UnsupportedFormatError:
            return None
        except Exception:
            return None
        finally:
            if downloaded_path is not None and not settings.keep_downloaded_files:
                downloaded_path.unlink(missing_ok=True)

        normalized = (text or "").strip()
        if not normalized:
            return None
        return normalized

    failed_url_cache_enabled = bool(settings.catalog_failed_datasheet_url_cache_enabled)
    failed_datasheet_urls = (
        _load_url_cache_file(settings.catalog_failed_datasheet_url_cache_file)
        if failed_url_cache_enabled
        else set()
    )
    purged_failed_cache_urls = 0
    if failed_url_cache_enabled and failed_datasheet_urls:
        unsupported_failed_urls = {
            value for value in failed_datasheet_urls if _should_skip_datasheet_text_backfill_url(value)
        }
        if unsupported_failed_urls:
            failed_datasheet_urls.difference_update(unsupported_failed_urls)
            _write_url_cache_file(
                settings.catalog_failed_datasheet_url_cache_file,
                failed_datasheet_urls,
            )
            purged_failed_cache_urls = len(unsupported_failed_urls)
    initial_failed_datasheet_url_count = len(failed_datasheet_urls)
    new_failed_datasheet_urls: set[str] = set()

    total_urls = 0
    selected_urls = 0
    pending_urls = 0
    processed_urls = 0
    skipped_existing = 0
    skipped_failed_cached = 0
    skipped_unsupported_source = 0
    extract_failed = 0
    cached_written = 0
    progress_log_interval = 10
    progress_log_time_interval_seconds = 60.0
    last_progress_log_elapsed = 0.0

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        datasheet_urls = repository.list_datasheet_urls()
        total_urls = len(datasheet_urls)
        datasheet_urls, resolved_batch_index, resolved_batch_count = _slice_backfill_batch(
            datasheet_urls,
            batch_count=batch_count,
            batch_index=batch_index,
        )
        cached_urls = repository.list_cached_datasheet_raw_text_urls()
        selected_urls = len(datasheet_urls)
        skipped_existing = sum(
            1
            for value in datasheet_urls
            if repository._normalize_datasheet_url(value) in cached_urls
        )
        pending_urls = max(0, selected_urls - skipped_existing)

        if backfill_logger is not None:
            backfill_logger.info(
                "datasheet_text_cache_backfill_started",
                extra={
                    "event": "datasheet_text_cache_backfill_started",
                    "total_urls": total_urls,
                    "selected_urls": selected_urls,
                    "pending_urls": pending_urls,
                    "skipped_existing": skipped_existing,
                    "batch_index": resolved_batch_index,
                    "batch_count": resolved_batch_count,
                    "failed_url_cache_enabled": failed_url_cache_enabled,
                    "known_failed_datasheet_urls": initial_failed_datasheet_url_count,
                    "purged_failed_cache_urls": purged_failed_cache_urls,
                },
            )
            backfill_logger.info(
                "datasheet_text_cache_backfill_progress",
                extra={
                    "event": "datasheet_text_cache_backfill_progress",
                    "total_urls": total_urls,
                    "selected_urls": selected_urls,
                    "pending_urls": pending_urls,
                    "processed_urls": 0,
                    "progress_pct": 0.0,
                    "batch_index": resolved_batch_index,
                    "batch_count": resolved_batch_count,
                    "cached_written": 0,
                    "extract_failed": 0,
                    "skipped_failed_cached": 0,
                    "skipped_unsupported_source": 0,
                    "urls_per_second": 0.0,
                    "elapsed_seconds": 0.0,
                },
            )

        buffer: list[DatasheetTextCacheInsertData] = []
        for datasheet_url in datasheet_urls:
            normalized_url = repository._normalize_datasheet_url(datasheet_url)
            if not normalized_url or normalized_url in cached_urls:
                continue
            if _should_skip_datasheet_text_backfill_url(datasheet_url):
                skipped_unsupported_source += 1
                processed_urls += 1
                continue
            if normalized_url in failed_datasheet_urls and not _should_retry_failed_backfill_url(datasheet_url):
                skipped_failed_cached += 1
                processed_urls += 1
                continue

            datasheet_text = extract_datasheet_text(datasheet_url)
            processed_urls += 1
            if not datasheet_text:
                extract_failed += 1
                failed_datasheet_urls.add(normalized_url)
                new_failed_datasheet_urls.add(normalized_url)
            else:
                buffer.append(
                    DatasheetTextCacheInsertData(
                        datasheet_url=datasheet_url,
                        raw_text=datasheet_text,
                    )
                )
                cached_urls.add(normalized_url)

            should_flush = len(buffer) >= 10
            if should_flush:
                cached_written += repository.upsert_datasheet_text_cache(buffer)
                buffer = []

            elapsed = time.perf_counter() - started_at
            should_log_progress = (
                processed_urls <= 3
                or processed_urls % progress_log_interval == 0
                or processed_urls == pending_urls
                or (elapsed - last_progress_log_elapsed) >= progress_log_time_interval_seconds
            )
            if should_log_progress and backfill_logger is not None:
                rate = round(processed_urls / elapsed, 2) if elapsed > 0 else 0.0
                progress_pct = round((processed_urls / pending_urls) * 100, 2) if pending_urls else 100.0
                backfill_logger.info(
                    "datasheet_text_cache_backfill_progress",
                    extra={
                        "event": "datasheet_text_cache_backfill_progress",
                        "total_urls": total_urls,
                        "selected_urls": selected_urls,
                        "pending_urls": pending_urls,
                        "processed_urls": processed_urls,
                        "progress_pct": progress_pct,
                        "batch_index": resolved_batch_index,
                        "batch_count": resolved_batch_count,
                        "cached_written": cached_written,
                        "extract_failed": extract_failed,
                        "skipped_failed_cached": skipped_failed_cached,
                        "skipped_unsupported_source": skipped_unsupported_source,
                        "urls_per_second": rate,
                        "elapsed_seconds": round(elapsed, 2),
                    },
                )
                last_progress_log_elapsed = elapsed

        if buffer:
            cached_written += repository.upsert_datasheet_text_cache(buffer)

    failed_urls_cached = 0
    if failed_url_cache_enabled and new_failed_datasheet_urls:
        failed_urls_cached = _append_url_cache_file(
            settings.catalog_failed_datasheet_url_cache_file,
            new_failed_datasheet_urls,
        )

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": total_urls,
        "selected_urls": selected_urls,
        "pending_urls": pending_urls,
        "processed_urls": processed_urls,
        "skipped_existing": skipped_existing,
        "skipped_failed_cached": skipped_failed_cached,
        "skipped_unsupported_source": skipped_unsupported_source,
        "extract_failed": extract_failed,
        "cached_written": cached_written,
        "batch_index": resolved_batch_index if total_urls else max(1, int(batch_index or 1)),
        "batch_count": resolved_batch_count if total_urls else max(1, int(batch_count or 1)),
        "failed_url_cache_enabled": failed_url_cache_enabled,
        "known_failed_datasheet_urls": initial_failed_datasheet_url_count,
        "purged_failed_cache_urls": purged_failed_cache_urls,
        "new_failed_datasheet_urls": len(new_failed_datasheet_urls),
        "failed_urls_cached": failed_urls_cached,
        "elapsed_seconds": elapsed_seconds,
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "datasheet_text_cache_backfill_completed",
            extra={"event": "datasheet_text_cache_backfill_completed", **result},
        )
    engine.dispose()
    return result


def backfill_datasheet_text_cache_parallel(
    logger=None,
    *,
    batch_count: int = 4,
    parallel_workers: int | None = None,
) -> dict:
    from src.config import Settings

    started_at = time.perf_counter()
    settings = Settings.from_env()
    backfill_logger = logger

    resolved_batch_count = int(batch_count or 1)
    if resolved_batch_count <= 0:
        raise ValueError("batch_count must be >= 1")

    resolved_parallel_workers = int(parallel_workers or resolved_batch_count)
    if resolved_parallel_workers <= 0:
        raise ValueError("parallel_workers must be >= 1")
    resolved_parallel_workers = min(resolved_parallel_workers, resolved_batch_count)

    if resolved_batch_count == 1 and resolved_parallel_workers == 1:
        result = backfill_datasheet_text_cache(logger=logger, batch_count=1, batch_index=1)
        result["parallel_workers"] = 1
        result["completed_batches"] = 1
        result["failed_batches"] = 0
        result["batch_log_dir"] = ""
        result["batches"] = []
        return result

    base_download_dir = settings.download_dir
    base_failed_cache_file = settings.catalog_failed_datasheet_url_cache_file
    initial_failed_urls = (
        _load_url_cache_file(base_failed_cache_file)
        if settings.catalog_failed_datasheet_url_cache_enabled
        else set()
    )
    parallel_log_dir = base_download_dir.parent / "datasheet_text_cache_parallel_logs"
    parallel_log_dir.mkdir(parents=True, exist_ok=True)
    console_lock = threading.Lock()
    batch_progress_by_index: dict[int, dict] = {}

    if backfill_logger is not None:
        backfill_logger.info(
            "datasheet_text_cache_parallel_started",
            extra={
                "event": "datasheet_text_cache_parallel_started",
                "batch_count": resolved_batch_count,
                "parallel_workers": resolved_parallel_workers,
                "download_dir": str(base_download_dir),
                "failed_url_cache_enabled": settings.catalog_failed_datasheet_url_cache_enabled,
            },
        )

    def _run_parallel_batch(batch_index: int) -> dict:
        batch_download_dir = base_download_dir.parent / f"{base_download_dir.name}-b{batch_index:02d}"
        batch_failed_cache_file = (
            Path(base_failed_cache_file).with_name(
                f"{Path(base_failed_cache_file).stem}.b{batch_index:02d}{Path(base_failed_cache_file).suffix or '.txt'}"
            )
            if settings.catalog_failed_datasheet_url_cache_enabled and base_failed_cache_file
            else None
        )
        if batch_failed_cache_file is not None:
            _write_url_cache_file(str(batch_failed_cache_file), initial_failed_urls)

        env = os.environ.copy()
        env["TBMT_DOWNLOAD_DIR"] = str(batch_download_dir)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        if batch_failed_cache_file is not None:
            env["TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_FILE"] = str(batch_failed_cache_file)

        command = [
            sys.executable,
            "-m",
            "src.main",
            "--backfill-datasheet-text-cache",
            "--datasheet-text-cache-batch-count",
            str(resolved_batch_count),
            "--datasheet-text-cache-batch-index",
            str(batch_index),
        ]
        batch_started_at = time.perf_counter()
        with console_lock:
            print(
                f"==> Datasheet text cache batch {batch_index}/{resolved_batch_count} started "
                f"(download_dir={batch_download_dir})",
                flush=True,
            )

        process = subprocess.Popen(
            command,
            cwd=str(Path.cwd()),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        log_path = parallel_log_dir / f"batch-{batch_index:02d}-of-{resolved_batch_count:02d}.log"
        captured_lines: list[str] = []
        with log_path.open("w", encoding="utf-8") as log_handle:
            if process.stdout is not None:
                for raw_line in process.stdout:
                    line = raw_line.rstrip("\r\n")
                    captured_lines.append(line)
                    log_handle.write(line + "\n")
                    progress_payload = _parse_parallel_batch_progress_line(line)
                    if progress_payload is not None:
                        with console_lock:
                            batch_progress_by_index[batch_index] = progress_payload
                    if _should_stream_parallel_batch_line(line):
                        with console_lock:
                            print(f"[dtc {batch_index}/{resolved_batch_count}] {line}", flush=True)
            returncode = process.wait()

        elapsed = round(time.perf_counter() - batch_started_at, 2)
        combined_output = "\n".join(line for line in captured_lines if line.strip()).strip()
        with console_lock:
            print(
                f"<== Datasheet text cache batch {batch_index}/{resolved_batch_count} completed "
                f"(returncode={returncode}, elapsed_seconds={elapsed})",
                flush=True,
            )

        payload = _extract_json_result_from_output(combined_output)
        if isinstance(payload, dict):
            with console_lock:
                batch_progress_by_index.setdefault(
                    batch_index,
                    {
                        "batch_index": batch_index,
                        "batch_count": resolved_batch_count,
                        "processed_urls": int(payload.get("processed_urls") or 0),
                        "pending_urls": int(payload.get("pending_urls") or 0),
                        "progress_pct": 100.0 if int(payload.get("pending_urls") or 0) == int(payload.get("processed_urls") or 0) else float(payload.get("progress_pct") or 0.0),
                        "urls_per_second": 0.0,
                        "cached_written": int(payload.get("cached_written") or 0),
                        "extract_failed": int(payload.get("extract_failed") or 0),
                        "elapsed_seconds": float(payload.get("elapsed_seconds") or 0.0),
                    },
                )
        return {
            "batch_index": batch_index,
            "returncode": returncode,
            "elapsed_seconds": elapsed,
            "log_path": str(log_path),
            "download_dir": str(batch_download_dir),
            "failed_cache_file": str(batch_failed_cache_file) if batch_failed_cache_file is not None else "",
            "result": payload,
            "stdout": combined_output,
            "stderr": "",
        }

    batch_runs: list[dict] = []
    completed_batches = 0
    succeeded_batches = 0
    failed_batch_count = 0
    heartbeat_interval_seconds = 15.0
    with ThreadPoolExecutor(max_workers=resolved_parallel_workers, thread_name_prefix="dtc-parallel") as executor:
        future_map = {
            executor.submit(_run_parallel_batch, batch_index): batch_index
            for batch_index in range(1, resolved_batch_count + 1)
        }
        pending_futures = set(future_map)
        while pending_futures:
            done_futures, pending_futures = wait(
                pending_futures,
                timeout=heartbeat_interval_seconds,
                return_when=FIRST_COMPLETED,
            )
            if not done_futures:
                with console_lock:
                    print(
                        _format_parallel_backfill_summary(
                            completed_batches=completed_batches,
                            total_batches=resolved_batch_count,
                            running_batches=len(pending_futures),
                            succeeded_batches=succeeded_batches,
                            failed_batches=failed_batch_count,
                            elapsed_seconds=time.perf_counter() - started_at,
                            batch_progress=batch_progress_by_index,
                        ),
                        flush=True,
                    )
                continue

            for future in done_futures:
                batch_run = future.result()
                batch_runs.append(batch_run)
                completed_batches += 1
                if batch_run["returncode"] == 0 and isinstance(batch_run.get("result"), dict):
                    succeeded_batches += 1
                else:
                    failed_batch_count += 1
                with console_lock:
                    print(
                        _format_parallel_backfill_summary(
                            completed_batches=completed_batches,
                            total_batches=resolved_batch_count,
                            running_batches=len(pending_futures),
                            succeeded_batches=succeeded_batches,
                            failed_batches=failed_batch_count,
                            elapsed_seconds=time.perf_counter() - started_at,
                            batch_progress=batch_progress_by_index,
                        ),
                        flush=True,
                    )
                if backfill_logger is not None:
                    backfill_logger.info(
                        "datasheet_text_cache_parallel_batch_completed",
                        extra={
                            "event": "datasheet_text_cache_parallel_batch_completed",
                            "batch_index": batch_run["batch_index"],
                            "batch_count": resolved_batch_count,
                            "returncode": batch_run["returncode"],
                            "elapsed_seconds": batch_run["elapsed_seconds"],
                            "log_path": batch_run["log_path"],
                        },
                    )

    batch_runs.sort(key=lambda item: item["batch_index"])

    failed_batches = [item["batch_index"] for item in batch_runs if item["returncode"] != 0 or not item["result"]]
    successful_results = [item["result"] for item in batch_runs if item["returncode"] == 0 and isinstance(item["result"], dict)]

    merged_failed_urls = set()
    if settings.catalog_failed_datasheet_url_cache_enabled:
        for batch_run in batch_runs:
            batch_cache_file = batch_run.get("failed_cache_file")
            if batch_cache_file:
                merged_failed_urls.update(_load_url_cache_file(batch_cache_file))
    merged_failed_url_count = (
        _append_url_cache_file(base_failed_cache_file, merged_failed_urls)
        if settings.catalog_failed_datasheet_url_cache_enabled and merged_failed_urls
        else 0
    )

    first_result = successful_results[0] if successful_results else {}
    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": int(first_result.get("total_urls") or 0),
        "selected_urls": sum(int(item.get("selected_urls") or 0) for item in successful_results),
        "pending_urls": sum(int(item.get("pending_urls") or 0) for item in successful_results),
        "processed_urls": sum(int(item.get("processed_urls") or 0) for item in successful_results),
        "skipped_existing": sum(int(item.get("skipped_existing") or 0) for item in successful_results),
        "skipped_failed_cached": sum(int(item.get("skipped_failed_cached") or 0) for item in successful_results),
        "skipped_unsupported_source": sum(int(item.get("skipped_unsupported_source") or 0) for item in successful_results),
        "extract_failed": sum(int(item.get("extract_failed") or 0) for item in successful_results),
        "cached_written": sum(int(item.get("cached_written") or 0) for item in successful_results),
        "batch_count": resolved_batch_count,
        "parallel_workers": resolved_parallel_workers,
        "completed_batches": len(successful_results),
        "failed_batches": len(failed_batches),
        "failed_batch_indices": failed_batches,
        "batch_log_dir": str(parallel_log_dir),
        "failed_urls_cached": merged_failed_url_count,
        "purged_failed_cache_urls": sum(int(item.get("purged_failed_cache_urls") or 0) for item in successful_results),
        "elapsed_seconds": elapsed_seconds,
        "batches": [
            {
                "batch_index": item["batch_index"],
                "returncode": item["returncode"],
                "elapsed_seconds": item["elapsed_seconds"],
                "log_path": item["log_path"],
            }
            for item in batch_runs
        ],
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "datasheet_text_cache_parallel_completed",
            extra={"event": "datasheet_text_cache_parallel_completed", **result},
        )
    return result


def backfill_datasheet_metadata(logger=None) -> dict:
    started_at = time.perf_counter()
    from src.ai.product_matcher import ProductMatcher
    from src.config import Settings
    from src.db.repository import DatasheetMetadataInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db

    settings = Settings.from_env()
    backfill_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    product_matcher = ProductMatcher(
        enable_web_search=False,
        enable_supplier_discovery_web_search=False,
        enable_datasheet_web_search=False,
        supplier_site_search_enabled=False,
        logger=backfill_logger,
    )

    total_urls = 0
    with_raw_text = 0
    without_raw_text = 0
    metadata_written = 0

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        seed_items = repository.list_datasheet_metadata_seed_items()
        total_urls = len(seed_items)
        raw_text_map = repository.get_datasheet_raw_text_map(
            [item.datasheet_url for item in seed_items],
            max_chars=0,
        )

        if backfill_logger is not None:
            backfill_logger.info(
                "datasheet_metadata_backfill_started",
                extra={
                    "event": "datasheet_metadata_backfill_started",
                    "total_urls": total_urls,
                    "urls_with_raw_text": len(raw_text_map),
                },
            )

        metadata_rows: list[DatasheetMetadataInsertData] = []
        for item in seed_items:
            normalized_url = repository._normalize_datasheet_url(item.datasheet_url)
            raw_text = raw_text_map.get(normalized_url, "")
            if raw_text:
                with_raw_text += 1
                profile = product_matcher.build_product_profile(
                    product_type=item.product_type or "Device",
                    matched_product_name=item.product_name,
                    datasheet_url=item.datasheet_url,
                    datasheet_text=raw_text,
                    supplier_hints=(item.supplier,) if item.supplier else None,
                )
                metadata_rows.append(
                    DatasheetMetadataInsertData(
                        datasheet_url=item.datasheet_url,
                        product_type=profile.product_type or item.product_type,
                        supplier=profile.supplier or item.supplier,
                        product_name=profile.product_name or item.product_name,
                        model_hint=profile.model_hint or item.model_hint,
                        source_kind="backfill_raw_text",
                        content_hash=hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
                    )
                )
                continue

            without_raw_text += 1
            metadata_rows.append(
                DatasheetMetadataInsertData(
                    datasheet_url=item.datasheet_url,
                    product_type=item.product_type,
                    supplier=item.supplier,
                    product_name=item.product_name,
                    model_hint=item.model_hint,
                    source_kind=item.source_kind or "vector_index",
                    content_hash=item.content_hash,
                )
            )

        if metadata_rows:
            metadata_written = repository.upsert_datasheet_metadata(metadata_rows)

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": total_urls,
        "urls_with_raw_text": with_raw_text,
        "urls_without_raw_text": without_raw_text,
        "metadata_written": metadata_written,
        "elapsed_seconds": elapsed_seconds,
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "datasheet_metadata_backfill_completed",
            extra={"event": "datasheet_metadata_backfill_completed", **result},
        )
    engine.dispose()
    return result


def backfill_datasheet_structured_specs(logger=None) -> dict:
    started_at = time.perf_counter()
    from src.config import Settings
    from src.db.repository import DatasheetStructuredSpecInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.datasheet_structured_specs import (
        extract_structured_datasheet_specs,
        serialize_structured_datasheet_specs,
    )

    settings = Settings.from_env()
    backfill_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    total_urls = 0
    processed_urls = 0
    skipped_missing_raw_text = 0
    skipped_unchanged = 0
    structured_written = 0
    empty_specs = 0
    progress_log_interval = 25

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        metadata_items = repository.list_datasheet_metadata_items()
        if not metadata_items:
            metadata_items = repository.list_datasheet_metadata_seed_items()
        total_urls = len(metadata_items)
        raw_text_map = repository.get_datasheet_raw_text_map(
            [item.datasheet_url for item in metadata_items],
            max_chars=0,
        )
        existing_hashes = repository.list_datasheet_structured_spec_hashes()

        if backfill_logger is not None:
            backfill_logger.info(
                "datasheet_structured_specs_backfill_started",
                extra={
                    "event": "datasheet_structured_specs_backfill_started",
                    "total_urls": total_urls,
                    "urls_with_raw_text": len(raw_text_map),
                    "existing_structured_specs": len(existing_hashes),
                },
            )

        buffer: list[DatasheetStructuredSpecInsertData] = []
        for item in metadata_items:
            normalized_url = repository._normalize_datasheet_url(item.datasheet_url)
            if not normalized_url:
                continue
            raw_text = raw_text_map.get(normalized_url, "")
            if not raw_text:
                skipped_missing_raw_text += 1
                continue

            content_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            if existing_hashes.get(normalized_url) == content_hash:
                skipped_unchanged += 1
                processed_urls += 1
                continue

            specs = extract_structured_datasheet_specs(raw_text)
            processed_urls += 1
            if not specs:
                empty_specs += 1
            else:
                buffer.append(
                    DatasheetStructuredSpecInsertData(
                        datasheet_url=item.datasheet_url,
                        product_type=item.product_type,
                        entry_count=len(specs),
                        specs_json=serialize_structured_datasheet_specs(specs),
                        source_kind="backfill_raw_text",
                        content_hash=content_hash,
                    )
                )

            if len(buffer) >= 10:
                structured_written += repository.upsert_datasheet_structured_specs(buffer)
                buffer = []

            should_log_progress = (
                processed_urls % progress_log_interval == 0
                or processed_urls == max(0, total_urls - skipped_missing_raw_text)
            )
            if should_log_progress and backfill_logger is not None:
                elapsed = time.perf_counter() - started_at
                rate = round(processed_urls / elapsed, 2) if elapsed > 0 else 0.0
                progress_pct = round((processed_urls / total_urls) * 100, 2) if total_urls else 100.0
                backfill_logger.info(
                    "datasheet_structured_specs_backfill_progress",
                    extra={
                        "event": "datasheet_structured_specs_backfill_progress",
                        "total_urls": total_urls,
                        "processed_urls": processed_urls,
                        "progress_pct": progress_pct,
                        "skipped_missing_raw_text": skipped_missing_raw_text,
                        "skipped_unchanged": skipped_unchanged,
                        "empty_specs": empty_specs,
                        "structured_written": structured_written,
                        "urls_per_second": rate,
                        "elapsed_seconds": round(elapsed, 2),
                    },
                )

        if buffer:
            structured_written += repository.upsert_datasheet_structured_specs(buffer)

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": total_urls,
        "processed_urls": processed_urls,
        "skipped_missing_raw_text": skipped_missing_raw_text,
        "skipped_unchanged": skipped_unchanged,
        "empty_specs": empty_specs,
        "structured_written": structured_written,
        "elapsed_seconds": elapsed_seconds,
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "datasheet_structured_specs_backfill_completed",
            extra={"event": "datasheet_structured_specs_backfill_completed", **result},
        )
    engine.dispose()
    return result


def backfill_datasheet_normalized_specs(logger=None) -> dict:
    started_at = time.perf_counter()
    from src.config import Settings
    from src.db.repository import DatasheetNormalizedSpecInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.datasheet_normalized_specs import (
        build_normalized_specs_content_hash,
        extract_normalized_datasheet_specs,
        serialize_normalized_datasheet_specs,
        supports_normalized_specs,
    )

    settings = Settings.from_env()
    backfill_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    total_urls = 0
    candidate_urls = 0
    processed_urls = 0
    skipped_missing_schema = 0
    skipped_missing_structured = 0
    skipped_unchanged = 0
    normalized_written = 0
    empty_normalized = 0
    progress_log_interval = 500
    last_logged_processed = 0
    last_logged_elapsed = 0.0

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        metadata_items = repository.list_datasheet_metadata_items()
        if not metadata_items:
            metadata_items = repository.list_datasheet_metadata_seed_items()
        total_urls = len(metadata_items)
        structured_spec_map = repository.get_datasheet_structured_spec_map(
            [item.datasheet_url for item in metadata_items],
        )
        existing_hashes = repository.list_datasheet_normalized_spec_hashes()

        if backfill_logger is not None:
            backfill_logger.info(
                "datasheet_normalized_specs_backfill_started",
                extra={
                    "event": "datasheet_normalized_specs_backfill_started",
                    "total_urls": total_urls,
                    "urls_with_structured_specs": len(structured_spec_map),
                    "existing_normalized_specs": len(existing_hashes),
                },
            )

        buffer: list[DatasheetNormalizedSpecInsertData] = []
        for item in metadata_items:
            normalized_url = repository._normalize_datasheet_url(item.datasheet_url)
            if not normalized_url:
                continue

            if not supports_normalized_specs(item.product_type):
                skipped_missing_schema += 1
                continue
            candidate_urls += 1

            structured_specs = structured_spec_map.get(normalized_url, [])
            if not structured_specs:
                skipped_missing_structured += 1
                continue

            content_hash = build_normalized_specs_content_hash(
                product_type=item.product_type,
                structured_specs=structured_specs,
            )
            if existing_hashes.get(normalized_url) == content_hash:
                skipped_unchanged += 1
                processed_urls += 1
                continue

            normalized_specs = extract_normalized_datasheet_specs(
                product_type=item.product_type,
                structured_specs=structured_specs,
            )
            processed_urls += 1
            if not normalized_specs:
                empty_normalized += 1
            else:
                buffer.append(
                    DatasheetNormalizedSpecInsertData(
                        datasheet_url=item.datasheet_url,
                        product_type=item.product_type,
                        entry_count=len(normalized_specs),
                        specs_json=serialize_normalized_datasheet_specs(normalized_specs),
                        source_kind="backfill_structured_specs",
                        content_hash=content_hash,
                    )
                )

            if len(buffer) >= 25:
                normalized_written += repository.upsert_datasheet_normalized_specs(buffer)
                buffer = []

            elapsed = time.perf_counter() - started_at
            should_log_progress = (
                backfill_logger is not None
                and processed_urls > 0
                and (processed_urls - last_logged_processed) >= progress_log_interval
                and (elapsed - last_logged_elapsed) >= 1.0
            )
            if should_log_progress and backfill_logger is not None:
                rate = round(processed_urls / elapsed, 2) if elapsed > 0 else 0.0
                progress_pct = round((processed_urls / candidate_urls) * 100, 2) if candidate_urls else 100.0
                backfill_logger.info(
                    "datasheet_normalized_specs_backfill_progress",
                    extra={
                        "event": "datasheet_normalized_specs_backfill_progress",
                        "total_urls": total_urls,
                        "candidate_urls": candidate_urls,
                        "processed_urls": processed_urls,
                        "progress_pct": progress_pct,
                        "skipped_missing_schema": skipped_missing_schema,
                        "skipped_missing_structured": skipped_missing_structured,
                        "skipped_unchanged": skipped_unchanged,
                        "empty_normalized": empty_normalized,
                        "normalized_written": normalized_written,
                        "urls_per_second": rate,
                        "elapsed_seconds": round(elapsed, 2),
                    },
                )
                last_logged_processed = processed_urls
                last_logged_elapsed = elapsed

        if buffer:
            normalized_written += repository.upsert_datasheet_normalized_specs(buffer)

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": total_urls,
        "candidate_urls": candidate_urls,
        "processed_urls": processed_urls,
        "skipped_missing_schema": skipped_missing_schema,
        "skipped_missing_structured": skipped_missing_structured,
        "skipped_unchanged": skipped_unchanged,
        "empty_normalized": empty_normalized,
        "normalized_written": normalized_written,
        "elapsed_seconds": elapsed_seconds,
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "datasheet_normalized_specs_backfill_completed",
            extra={"event": "datasheet_normalized_specs_backfill_completed", **result},
        )
    engine.dispose()
    return result


def backfill_tbmt_normalized_specs(logger=None) -> dict:
    started_at = time.perf_counter()
    from sqlalchemy import select

    from src.ai.device_matcher import TbmtDeviceMatcher
    from src.ai.spec_extractor import TechnicalSpecExtractor
    from src.config import Settings
    from src.db.models import TbmtHardware
    from src.db.repository import TbmtHardwareRepository, TbmtNormalizedSpecInsertData
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.tbmt_normalized_specs import (
        build_tbmt_normalized_specs_content_hash,
        extract_normalized_tbmt_specs,
        serialize_normalized_tbmt_specs,
    )

    settings = Settings.from_env()
    backfill_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    device_matcher = TbmtDeviceMatcher(
        spec_extractor=TechnicalSpecExtractor(),
        product_matcher=None,
    )

    total_records = 0
    processed_records = 0
    candidate_blocks = 0
    skipped_missing_spec = 0
    skipped_missing_schema = 0
    empty_normalized = 0
    normalized_written = 0
    progress_log_interval = 25

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        rows = session.execute(select(TbmtHardware).order_by(TbmtHardware.id.asc())).scalars().all()
        total_records = len(rows)

        if backfill_logger is not None:
            backfill_logger.info(
                "tbmt_normalized_specs_backfill_started",
                extra={
                    "event": "tbmt_normalized_specs_backfill_started",
                    "total_records": total_records,
                },
            )

        for row in rows:
            technical_spec_text = str(getattr(row, "technical_spec_text", "") or "").strip()
            fallback_product_type = str(getattr(row, "product_type", "") or "").strip()
            if not technical_spec_text:
                skipped_missing_spec += 1
                continue

            blocks = device_matcher.extract_device_blocks(
                technical_spec_text=technical_spec_text,
                fallback_product_type=fallback_product_type,
            )
            block_items: list[TbmtNormalizedSpecInsertData] = []
            for block in blocks:
                product_type = str(getattr(block, "product_type", "") or "").strip()
                block_text = str(getattr(block, "text", "") or "").strip()
                block_label = str(getattr(block, "label", "") or "").strip()
                if not product_type:
                    skipped_missing_schema += 1
                    continue
                candidate_blocks += 1
                normalized_specs = extract_normalized_tbmt_specs(
                    technical_spec_text=block_text,
                    product_type=product_type,
                    device_label=block_label,
                )
                if not normalized_specs:
                    empty_normalized += 1
                    continue
                block_items.append(
                    TbmtNormalizedSpecInsertData(
                        ma_tbmt=row.ma_tbmt,
                        device_index=int(getattr(block, "index", 0) or 0),
                        device_label=block_label or None,
                        product_type=product_type or None,
                        technical_spec_text=block_text or None,
                        entry_count=len(normalized_specs),
                        specs_json=serialize_normalized_tbmt_specs(normalized_specs),
                        source_kind="backfill_tbmt_specs",
                        content_hash=build_tbmt_normalized_specs_content_hash(
                            product_type=product_type,
                            device_label=block_label,
                            technical_spec_text=block_text,
                        ),
                    )
                )

            normalized_written += repository.replace_tbmt_normalized_specs(
                ma_tbmt=row.ma_tbmt,
                items=block_items,
            )
            processed_records += 1

            if backfill_logger is not None and processed_records % progress_log_interval == 0:
                elapsed = time.perf_counter() - started_at
                rate = round(processed_records / elapsed, 2) if elapsed > 0 else 0.0
                progress_pct = round((processed_records / total_records) * 100, 2) if total_records else 100.0
                backfill_logger.info(
                    "tbmt_normalized_specs_backfill_progress",
                    extra={
                        "event": "tbmt_normalized_specs_backfill_progress",
                        "total_records": total_records,
                        "processed_records": processed_records,
                        "progress_pct": progress_pct,
                        "candidate_blocks": candidate_blocks,
                        "skipped_missing_spec": skipped_missing_spec,
                        "skipped_missing_schema": skipped_missing_schema,
                        "empty_normalized": empty_normalized,
                        "normalized_written": normalized_written,
                        "records_per_second": rate,
                        "elapsed_seconds": round(elapsed, 2),
                    },
                )

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_records": total_records,
        "processed_records": processed_records,
        "candidate_blocks": candidate_blocks,
        "skipped_missing_spec": skipped_missing_spec,
        "skipped_missing_schema": skipped_missing_schema,
        "empty_normalized": empty_normalized,
        "normalized_written": normalized_written,
        "elapsed_seconds": elapsed_seconds,
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "tbmt_normalized_specs_backfill_completed",
            extra={"event": "tbmt_normalized_specs_backfill_completed", **result},
        )
    engine.dispose()
    return result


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
    from pathlib import Path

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
    from pathlib import Path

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
        if not incremental_mode:
            delete_result = session.execute(
                delete(ProductVectorIndex).where(ProductVectorIndex.ma_tbmt == "ICECAT-CATALOG")
            )
            rows_deleted_before_rebuild = int(delete_result.rowcount or 0)
            session.commit()

        identity_state = _build_existing_icecat_identity_state(existing_icecat_rows)
        repository = TbmtHardwareRepository(session)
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
            vector_rows_upserted = repository.upsert_product_vectors(rows)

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
    from pathlib import Path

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
    identity_to_row: dict[str, object] = {}
    max_device_index = 0
    for row in rows:
        max_device_index = max(max_device_index, int(getattr(row, "device_index", 0) or 0))
        identity = _normalize_icecat_identity(
            datasheet_url=getattr(row, "datasheet_url", None),
            product_name=getattr(row, "product_name", None),
        )
        if not identity or identity in identity_to_row:
            continue
        identity_to_row[identity] = row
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
            int(getattr(existing_row, "device_index", 0) or 0),
            (getattr(existing_row, "vector_key", "") or "").strip() or None,
            True,
        )
    if identity and identity in new_index_by_identity:
        return int(new_index_by_identity[identity]), None, False
    next_index = int(identity_state["max_device_index"]) + 1
    identity_state["max_device_index"] = next_index
    if identity:
        new_index_by_identity[identity] = next_index
    return next_index, None, False


async def run_once(
    keyword: str | None = None,
    build_catalog_first: bool = False,
    logger=None,
    catalog_product_types: tuple[str, ...] | None = None,
    catalog_suppliers: tuple[str, ...] | None = None,
) -> dict:
    from src.config import Settings
    from src.db.repository import TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.logging_service import setup_logger
    from src.services.pipeline import PipelineRuntime, TbmtPipeline

    # Đây là helper chạy pipeline đúng 1 lần.
    # `main()` sẽ gọi hàm này ở nhánh mặc định khi không có cờ CLI đặc biệt nào khác.
    settings = Settings.from_env()
    settings.download_dir.mkdir(parents=True, exist_ok=True)
    run_logger = logger if logger is not None else setup_logger(settings.log_level, settings.log_format)

    # Có thể chọn build catalog trước rồi mới crawl TBMT.
    # Cách này giúp retrieval dùng ngay vector catalog mới tạo trong cùng một lần chạy.
    catalog_result: dict | None = None
    if build_catalog_first:
        catalog_result = build_datasheet_catalog(
            logger=run_logger,
            product_types_filter=catalog_product_types,
            suppliers_filter=catalog_suppliers,
        )
        run_logger.info(
            "catalog_build_completed_before_pipeline",
            extra={"event": "catalog_build_completed_before_pipeline", **catalog_result},
        )

    # Khởi tạo DB engine/session cho lần chạy hiện tại.
    # Repository được truyền vào runtime để pipeline thao tác với dữ liệu đã lưu.
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)

        # `PipelineRuntime` gom các dependency chính của pipeline vào một object duy nhất,
        # sau đó `TbmtPipeline` dùng runtime này để chạy toàn bộ luồng nghiệp vụ.
        runtime = PipelineRuntime(settings=settings, repository=repository, logger=run_logger)
        pipeline = TbmtPipeline(runtime=runtime)
        metrics = await pipeline.run(keyword=keyword)
        output = metrics.to_dict()

        # Nếu có build catalog ở đầu run, trả kèm summary để caller thấy cả 2 kết quả.
        if catalog_result is not None:
            output["catalog"] = catalog_result
        return output


def parse_args() -> argparse.Namespace:
    # Hàm này khai báo toàn bộ giao diện CLI của chương trình.
    # `main()` sẽ đọc object `args` trả về từ đây để quyết định chạy flow nào.
    parser = argparse.ArgumentParser(description="TBMT hardware crawler")

    # Nhóm chạy chung:
    # - chạy pipeline mặc định
    # - override keyword
    # - mở web UI/API server
    parser.add_argument("--keyword", help="Override search keyword", default=None)
    parser.add_argument("--serve", action="store_true", help="Run API + UI server")

    # Nhóm backfill dữ liệu TBMT và dữ liệu datasheet đã có trong DB:
    # dùng khi muốn tính lại field dẫn xuất hoặc làm giàu cache/metadata/spec.
    parser.add_argument(
        "--backfill-product-types",
        action="store_true",
        help="Recompute all derived TBMT fields for existing records in DB",
    )
    parser.add_argument(
        "--backfill-derived-fields",
        action="store_true",
        help="Recompute only outdated TBMT derived fields using stored source text and parser version",
    )
    parser.add_argument(
        "--build-datasheet-catalog",
        action="store_true",
        help="Crawl datasheet by product_type + supplier and index extracted specs into vector DB",
    )
    parser.add_argument(
        "--backfill-datasheet-text-cache",
        action="store_true",
        help="Download/extract raw datasheet text for existing datasheet URLs and persist it for UI reuse",
    )
    parser.add_argument(
        "--backfill-datasheet-text-cache-parallel",
        action="store_true",
        help="Run datasheet text cache backfill in parallel child processes using deterministic batches",
    )
    parser.add_argument(
        "--datasheet-text-cache-batch-count",
        type=int,
        default=None,
        help="Split datasheet text cache backfill into N deterministic batches",
    )
    parser.add_argument(
        "--datasheet-text-cache-batch-index",
        type=int,
        default=None,
        help="Run only batch K (1-based) for datasheet text cache backfill",
    )
    parser.add_argument(
        "--datasheet-text-cache-parallel-workers",
        type=int,
        default=None,
        help="Maximum child processes to run at once for parallel datasheet text cache backfill",
    )
    parser.add_argument(
        "--backfill-datasheet-metadata",
        action="store_true",
        help="Backfill datasheet metadata from existing vector rows and persisted raw text",
    )
    parser.add_argument(
        "--backfill-datasheet-structured-specs",
        action="store_true",
        help="Backfill structured datasheet specs from persisted raw text cache",
    )
    parser.add_argument(
        "--backfill-datasheet-normalized-specs",
        action="store_true",
        help="Backfill normalized datasheet specs from persisted structured specs",
    )
    parser.add_argument(
        "--backfill-tbmt-normalized-specs",
        action="store_true",
        help="Backfill normalized TBMT specs from persisted technical spec text",
    )

    # Nhóm build catalog:
    # gồm catalog datasheet nội bộ và catalog Open Icecat để phục vụ retrieval.
    parser.add_argument(
        "--build-icecat-catalog",
        action="store_true",
        help="Crawl Open Icecat product specs and index extracted profiles into vector DB",
    )
    parser.add_argument(
        "--crawl-icecat-raw",
        action="store_true",
        help="Crawl Open Icecat and save parsed raw items without classification",
    )
    parser.add_argument(
        "--classify-icecat",
        action="store_true",
        help="Classify previously crawled Icecat raw items into product_type-specific records",
    )
    parser.add_argument(
        "--index-icecat",
        action="store_true",
        help="Index previously classified Icecat records into product_vector_index",
    )
    parser.add_argument(
        "--build-catalog-first",
        action="store_true",
        help="Build datasheet catalog first, then run TBMT crawl and retrieve top-k datasheet from vector DB",
    )
    parser.add_argument(
        "--catalog-product-type",
        default=None,
        help="Optional product_type filter (comma-separated) for catalog build, e.g. Camera",
    )
    parser.add_argument(
        "--catalog-supplier",
        default=None,
        help="Optional supplier filter (comma-separated) for catalog build, e.g. Axis",
    )

    # Các option `icecat-*` là tham số cấu hình cho flow Open Icecat:
    # auth, input/output file, cache, giới hạn crawl và chế độ incremental/full rebuild.
    parser.add_argument(
        "--icecat-username",
        default=_env_optional_str("TBMT_ICECAT_USERNAME"),
        help="Open Icecat username (env: TBMT_ICECAT_USERNAME)",
    )
    parser.add_argument(
        "--icecat-password",
        default=_env_optional_str("TBMT_ICECAT_PASSWORD"),
        help="Open Icecat password (env: TBMT_ICECAT_PASSWORD)",
    )
    parser.add_argument(
        "--icecat-language",
        default=_env_str("TBMT_ICECAT_LANGUAGE", "EN"),
        help="Open Icecat language code for feed path (env: TBMT_ICECAT_LANGUAGE)",
    )
    parser.add_argument(
        "--icecat-index-url",
        default=_env_optional_str("TBMT_ICECAT_INDEX_URL"),
        help="Optional Open Icecat index URL (env: TBMT_ICECAT_INDEX_URL)",
    )
    parser.add_argument(
        "--icecat-index-input",
        default=_env_optional_str("TBMT_ICECAT_INDEX_INPUT"),
        help="Optional local Icecat index file path (env: TBMT_ICECAT_INDEX_INPUT)",
    )
    parser.add_argument(
        "--icecat-raw-input",
        default=_env_str("TBMT_ICECAT_RAW_INPUT", "./tmp/icecat_raw_items.json"),
        help="Path to Icecat raw-items JSON file (env: TBMT_ICECAT_RAW_INPUT)",
    )
    parser.add_argument(
        "--icecat-raw-output",
        default=_env_str("TBMT_ICECAT_RAW_OUTPUT", "./tmp/icecat_raw_items.json"),
        help="Output path for Icecat raw-items JSON file (env: TBMT_ICECAT_RAW_OUTPUT)",
    )
    parser.add_argument(
        "--icecat-classified-input",
        default=_env_str("TBMT_ICECAT_CLASSIFIED_INPUT", "./tmp/icecat_catalog_items.json"),
        help="Path to classified Icecat catalog JSON file (env: TBMT_ICECAT_CLASSIFIED_INPUT)",
    )
    parser.add_argument(
        "--icecat-classified-output",
        default=_env_str("TBMT_ICECAT_CLASSIFIED_OUTPUT", "./tmp/icecat_catalog_items.json"),
        help="Output path for classified Icecat catalog JSON file (env: TBMT_ICECAT_CLASSIFIED_OUTPUT)",
    )
    parser.add_argument(
        "--icecat-max-products",
        type=int,
        default=_env_int("TBMT_ICECAT_MAX_PRODUCTS", 200),
        help="Maximum classified Icecat products to fetch/index (env: TBMT_ICECAT_MAX_PRODUCTS)",
    )
    parser.add_argument(
        "--icecat-max-index-entries",
        type=int,
        default=_env_int("TBMT_ICECAT_MAX_INDEX_ENTRIES", 200000),
        help="Maximum index entries to parse from Open Icecat index (env: TBMT_ICECAT_MAX_INDEX_ENTRIES)",
    )
    parser.add_argument(
        "--icecat-timeout-seconds",
        type=int,
        default=_env_int("TBMT_ICECAT_TIMEOUT_SECONDS", 30),
        help="Timeout in seconds for Icecat requests (env: TBMT_ICECAT_TIMEOUT_SECONDS)",
    )
    parser.add_argument(
        "--icecat-max-workers",
        type=int,
        default=_env_int("TBMT_ICECAT_MAX_WORKERS", 8),
        help="Maximum concurrent Icecat product fetch workers (env: TBMT_ICECAT_MAX_WORKERS)",
    )
    parser.add_argument(
        "--icecat-cache-enabled",
        type=_env_bool,
        default=_env_bool("TBMT_ICECAT_CACHE_ENABLED", True),
        help="Enable local Icecat cache for index/product XML reuse (env: TBMT_ICECAT_CACHE_ENABLED)",
    )
    parser.add_argument(
        "--icecat-cache-dir",
        default=_env_str("TBMT_ICECAT_CACHE_DIR", "./tmp/icecat_cache"),
        help="Directory for Icecat cache files (env: TBMT_ICECAT_CACHE_DIR)",
    )
    parser.add_argument(
        "--icecat-index-cache-ttl-seconds",
        type=int,
        default=_env_int("TBMT_ICECAT_INDEX_CACHE_TTL_SECONDS", 86400),
        help="TTL for cached Icecat index downloads in seconds (env: TBMT_ICECAT_INDEX_CACHE_TTL_SECONDS)",
    )
    parser.add_argument(
        "--icecat-category-keyword",
        default=_env_optional_str("TBMT_ICECAT_CATEGORY_KEYWORD"),
        help="Optional keyword filter for Icecat category/name/path (comma-separated)",
    )
    icecat_incremental_default = _env_bool("TBMT_ICECAT_INCREMENTAL_MODE", False)
    parser.add_argument(
        "--icecat-incremental",
        dest="icecat_incremental_mode",
        action="store_true",
        help="Append/update Icecat rows without deleting the existing ICECAT-CATALOG first (env: TBMT_ICECAT_INCREMENTAL_MODE)",
    )
    parser.add_argument(
        "--icecat-full-rebuild",
        dest="icecat_incremental_mode",
        action="store_false",
        help="Delete existing ICECAT-CATALOG rows before rebuilding",
    )
    parser.set_defaults(icecat_incremental_mode=icecat_incremental_default)

    # Nhóm XNK / UN Comtrade:
    # - crawl dữ liệu raw
    # - build spec hint từ dữ liệu XNK
    # - cấu hình query và output cho flow này
    parser.add_argument(
        "--crawl-xnk",
        action="store_true",
        help="Crawl raw XNK data from UN Comtrade API",
    )
    parser.add_argument(
        "--xnk-api-key",
        default=_env_optional_str("TBMT_XNK_COMTRADE_API_KEY"),
        help="UN Comtrade subscription key (or set TBMT_XNK_COMTRADE_API_KEY)",
    )
    parser.add_argument(
        "--xnk-year",
        type=int,
        default=_env_int("TBMT_XNK_YEAR", 2024),
        help="XNK year (period) to crawl from UN Comtrade (env: TBMT_XNK_YEAR)",
    )
    parser.add_argument(
        "--xnk-reporter-code",
        default=_env_str("TBMT_XNK_REPORTER_CODE", "704"),
        help="Reporter code for UN Comtrade (env: TBMT_XNK_REPORTER_CODE; Vietnam is 704)",
    )
    parser.add_argument(
        "--xnk-flow-code",
        default=_env_str("TBMT_XNK_FLOW_CODE", "M"),
        help="Trade flow code: M (import) or X (export) (env: TBMT_XNK_FLOW_CODE)",
    )
    parser.add_argument(
        "--xnk-partner-code",
        default=_env_str("TBMT_XNK_PARTNER_CODE", "0"),
        help="Partner code for UN Comtrade (env: TBMT_XNK_PARTNER_CODE; 0 = World)",
    )
    parser.add_argument(
        "--xnk-cmd-code",
        default=_env_str("TBMT_XNK_CMD_CODE", "AG6"),
        help="Commodity code for UN Comtrade (env: TBMT_XNK_CMD_CODE; AG6 for HS-level rows, TOTAL gives aggregate rows)",
    )
    parser.add_argument(
        "--xnk-crawl-output",
        default=_env_optional_str("TBMT_XNK_CRAWL_OUTPUT"),
        help="Output path for crawled raw XNK data (env: TBMT_XNK_CRAWL_OUTPUT)",
    )
    parser.add_argument(
        "--xnk-max-records",
        type=int,
        default=_env_int("TBMT_XNK_MAX_RECORDS", 2500),
        help="Max records per page when crawling UN Comtrade (env: TBMT_XNK_MAX_RECORDS)",
    )
    parser.add_argument(
        "--xnk-max-pages",
        type=int,
        default=_env_int("TBMT_XNK_MAX_PAGES", 20),
        help="Max pages to crawl from UN Comtrade (env: TBMT_XNK_MAX_PAGES)",
    )
    xnk_include_desc_default = _env_bool("TBMT_XNK_INCLUDE_DESC", True)
    parser.add_argument(
        "--xnk-include-desc",
        dest="xnk_include_desc",
        action="store_true",
        help="Request Comtrade to include code descriptions in payload (env: TBMT_XNK_INCLUDE_DESC)",
    )
    parser.add_argument(
        "--xnk-no-include-desc",
        dest="xnk_include_desc",
        action="store_false",
        help="Disable Comtrade code descriptions in payload",
    )
    parser.set_defaults(xnk_include_desc=xnk_include_desc_default)
    parser.add_argument(
        "--build-xnk-spec",
        action="store_true",
        help="Build technical spec hints from XNK/Comtrade source file",
    )
    parser.add_argument(
        "--xnk-input",
        default=_env_str("TBMT_XNK_INPUT", "raw/un_comtrade/vietnam_trade_2024.json"),
        help="Path to XNK source file (JSON or XML) (env: TBMT_XNK_INPUT)",
    )
    parser.add_argument(
        "--xnk-output",
        default=_env_str("TBMT_XNK_OUTPUT", "./tmp/xnk_spec_hints.json"),
        help="Output path for extracted XNK spec hints (env: TBMT_XNK_OUTPUT)",
    )
    parser.add_argument(
        "--xnk-top-k",
        type=int,
        default=_env_int("TBMT_XNK_TOP_K", 20),
        help="Maximum product_type hints to keep from XNK source (env: TBMT_XNK_TOP_K)",
    )
    parser.add_argument(
        "--xnk-hs6-top-k",
        type=int,
        default=_env_int("TBMT_XNK_HS6_TOP_K", 5000),
        help="Maximum HS6-level hints to keep from XNK source (env: TBMT_XNK_HS6_TOP_K)",
    )

    # Host/port chỉ có ý nghĩa khi đi cùng `--serve`.
    parser.add_argument("--host", help="API bind host (default from env)", default=None)
    parser.add_argument("--port", type=int, help="API bind port (default from env)", default=None)
    return parser.parse_args()


def main() -> None:
    from src.config import Settings
    from src.services.logging_service import setup_logger

    # Thứ tự trong `main()` rất quan trọng:
    # mỗi nhánh CLI đặc biệt sẽ chạy xong rồi `return` ngay.
    # Nếu không rơi vào nhánh nào bên dưới, chương trình mới chạy pipeline mặc định.
    settings = Settings.from_env()
    args = parse_args()
    logger = setup_logger(settings.log_level, settings.log_format)
    catalog_product_types = _parse_filter_values(args.catalog_product_type)
    catalog_suppliers = _parse_filter_values(args.catalog_supplier)
    icecat_category_keywords = _parse_filter_values(args.icecat_category_keyword)
    xnk_crawl_result: dict | None = None

    # Nhóm backfill cho dữ liệu TBMT đã có.
    if args.backfill_product_types or args.backfill_derived_fields:
        result = backfill_derived_fields(
            logger=logger,
            only_outdated=bool(args.backfill_derived_fields and not args.backfill_product_types),
        )
        print(json.dumps(result, ensure_ascii=True))
        return

    # Build catalog datasheet nội bộ theo product_type + supplier.
    if args.build_datasheet_catalog:
        result = build_datasheet_catalog(
            logger=logger,
            product_types_filter=catalog_product_types,
            suppliers_filter=catalog_suppliers,
        )
        print(json.dumps(result, ensure_ascii=True))
        return

    # Nhóm backfill dữ liệu datasheet để UI/retrieval tái sử dụng:
    # raw text cache -> metadata -> structured specs.
    if args.backfill_datasheet_text_cache:
        result = backfill_datasheet_text_cache(
            logger=logger,
            batch_count=args.datasheet_text_cache_batch_count,
            batch_index=args.datasheet_text_cache_batch_index,
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_text_cache_parallel:
        result = backfill_datasheet_text_cache_parallel(
            logger=logger,
            batch_count=args.datasheet_text_cache_batch_count or 4,
            parallel_workers=args.datasheet_text_cache_parallel_workers,
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_metadata:
        result = backfill_datasheet_metadata(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_structured_specs:
        result = backfill_datasheet_structured_specs(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_normalized_specs:
        result = backfill_datasheet_normalized_specs(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_tbmt_normalized_specs:
        result = backfill_tbmt_normalized_specs(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return

    # Nhóm Icecat có thể chạy tách bước hoặc chạy full flow.
    if args.crawl_icecat_raw:
        result, _ = _crawl_icecat_raw_items(
            username=args.icecat_username,
            password=args.icecat_password,
            language=args.icecat_language,
            index_url=args.icecat_index_url,
            index_input_path=args.icecat_index_input,
            max_products=args.icecat_max_products,
            max_index_entries=args.icecat_max_index_entries,
            timeout_seconds=args.icecat_timeout_seconds,
            max_workers=args.icecat_max_workers,
            cache_enabled=args.icecat_cache_enabled,
            cache_dir=args.icecat_cache_dir,
            index_cache_ttl_seconds=args.icecat_index_cache_ttl_seconds,
            category_keywords=icecat_category_keywords,
            output_path=args.icecat_raw_output,
            logger=logger,
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.classify_icecat:
        try:
            result, _ = _classify_icecat_catalog_items(
                raw_items=None,
                input_path=args.icecat_raw_input,
                output_path=args.icecat_classified_output,
                logger=logger,
            )
        except FileNotFoundError as exc:
            raise SystemExit(str(exc)) from exc
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.index_icecat:
        try:
            classify_result, items = _load_icecat_items_for_index(
                classified_input_path=args.icecat_classified_input,
                raw_input_path=args.icecat_raw_input,
                classified_output_path=args.icecat_classified_output,
                logger=logger,
            )
        except FileNotFoundError as exc:
            raise SystemExit(str(exc)) from exc
        result = _index_icecat_catalog_items(
            items=items,
            incremental_mode=args.icecat_incremental_mode,
            logger=logger,
        )
        if classify_result is not None:
            result = {"classify": classify_result, **result}
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.build_icecat_catalog:
        result = build_icecat_catalog(
            logger=logger,
            username=args.icecat_username,
            password=args.icecat_password,
            language=args.icecat_language,
            index_url=args.icecat_index_url,
            index_input_path=args.icecat_index_input,
            max_products=args.icecat_max_products,
            max_index_entries=args.icecat_max_index_entries,
            timeout_seconds=args.icecat_timeout_seconds,
            max_workers=args.icecat_max_workers,
            cache_enabled=args.icecat_cache_enabled,
            cache_dir=args.icecat_cache_dir,
            index_cache_ttl_seconds=args.icecat_index_cache_ttl_seconds,
            category_keywords=icecat_category_keywords,
            incremental_mode=args.icecat_incremental_mode,
        )
        print(json.dumps(result, ensure_ascii=True))
        return

    # Nhóm XNK/Comtrade:
    # có thể chỉ crawl raw, chỉ build spec, hoặc crawl rồi build spec trong cùng một lần chạy.
    if args.crawl_xnk:
        from src.services.xnk_crawler import crawl_un_comtrade

        default_xnk_input = "raw/un_comtrade/vietnam_trade_2024.json"
        if args.xnk_crawl_output:
            raw_output_path = args.xnk_crawl_output
        elif args.xnk_input and args.xnk_input != default_xnk_input:
            raw_output_path = args.xnk_input
        else:
            raw_output_path = f"raw/un_comtrade/vietnam_trade_{int(args.xnk_year)}.json"
        xnk_api_key = (args.xnk_api_key or os.getenv("TBMT_XNK_COMTRADE_API_KEY") or "").strip()
        xnk_crawl_result = crawl_un_comtrade(
            api_key=xnk_api_key,
            period=int(args.xnk_year),
            output_path=raw_output_path,
            reporter_code=str(args.xnk_reporter_code),
            flow_code=str(args.xnk_flow_code),
            partner_code=str(args.xnk_partner_code),
            cmd_code=str(args.xnk_cmd_code),
            max_records=int(args.xnk_max_records),
            max_pages=int(args.xnk_max_pages),
            include_desc=bool(args.xnk_include_desc),
        )
        if not args.build_xnk_spec:
            print(json.dumps({"crawl": xnk_crawl_result}, ensure_ascii=True))
            return
    if args.build_xnk_spec:
        from src.services.xnk_spec import build_xnk_spec_hints

        xnk_input_path = (
            xnk_crawl_result["output_path"] if xnk_crawl_result is not None else args.xnk_input
        )
        result = build_xnk_spec_hints(
            input_path=xnk_input_path,
            output_path=args.xnk_output,
            top_k=args.xnk_top_k,
            hs6_top_k=args.xnk_hs6_top_k,
        )
        if xnk_crawl_result is not None:
            print(json.dumps({"crawl": xnk_crawl_result, "spec": result}, ensure_ascii=True))
        else:
            print(json.dumps(result, ensure_ascii=True))
        return

    # Nếu có `--serve` thì mở web server thay vì chạy pipeline crawl.
    if args.serve:
        from src.web.server import run_web_server

        run_web_server(settings=settings, logger=logger, host=args.host, port=args.port)
        return

    # Đây là nhánh mặc định:
    # không có cờ đặc biệt nào ở trên thì chạy pipeline TBMT một lần.
    metrics = asyncio.run(
        run_once(
            keyword=args.keyword,
            build_catalog_first=args.build_catalog_first,
            logger=logger,
            catalog_product_types=catalog_product_types,
            catalog_suppliers=catalog_suppliers,
        )
    )
    print(json.dumps(metrics, ensure_ascii=True))


if __name__ == "__main__":
    try:
        main()
    except ModuleNotFoundError as exc:
        message = _format_missing_dependency_message(exc)
        if message is None:
            raise
        raise SystemExit(message) from exc
