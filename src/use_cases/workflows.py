from __future__ import annotations

import argparse
import asyncio
import csv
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

from src.services.datasheet_url_utils import canonicalize_icecat_html_page_url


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


def _write_jsonl_records(path: Path, rows: list[dict[str, object]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=True))
            handle.write("\n")
    return len(rows)


def _stringify_csv_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=True)
    return str(value)


def _write_csv_records(
    path: Path,
    *,
    fieldnames: tuple[str, ...],
    rows: list[dict[str, object]],
) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: _stringify_csv_value(row.get(field)) for field in fieldnames})
    return len(rows)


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
ICECAT_NON_TEXT_ASSET_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".zip"}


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


def _is_icecat_non_text_asset_url(value: str | None) -> bool:
    candidate = (value or "").strip()
    if not candidate:
        return False
    parsed = urlparse(candidate)
    host = (parsed.netloc or "").strip().lower()
    path = (parsed.path or "").strip().lower()
    suffix = Path(path).suffix.lower()
    return host == "objects.icecat.biz" and suffix in ICECAT_NON_TEXT_ASSET_SUFFIXES


def _should_skip_datasheet_text_backfill_url(value: str | None) -> bool:
    return (
        _is_synthetic_xnk_datasheet_url(value)
        or _is_icecat_media_asset_url(value)
        or _is_icecat_non_text_asset_url(value)
    )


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
    from src.services.datasheet_reranker import build_datasheet_reranker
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
    vector_indexer = SimpleVectorIndexer.from_settings(settings)
    datasheet_reranker = build_datasheet_reranker(settings=settings, logger=backfill_logger)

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
        row_snapshots = [
            {
                "row": row,
                "ma_tbmt": row.ma_tbmt,
                "raw_extracted_text": (getattr(row, "raw_extracted_text", None) or "").strip(),
                "technical_spec_text": (getattr(row, "technical_spec_text", None) or "").strip(),
                "spec_extractor_version": int(getattr(row, "spec_extractor_version", 0) or 0),
                "product_type": (getattr(row, "product_type", None) or "").strip(),
                "matched_product_name": getattr(row, "matched_product_name", None),
                "datasheet_url": getattr(row, "datasheet_url", None),
                "suppliers": getattr(row, "suppliers", None),
            }
            for row in rows
        ]
        total = len(row_snapshots)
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
        session.rollback()
        with session.begin():
            for snapshot in row_snapshots:
                row = snapshot["row"]
                stored_source_text = snapshot["raw_extracted_text"]
                source_text = stored_source_text or snapshot["technical_spec_text"]
                if not source_text:
                    skipped_no_source_text += 1
                    continue
                row_spec_version = int(snapshot["spec_extractor_version"] or 0)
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
                            ma_tbmt=snapshot["ma_tbmt"],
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
                    ma_tbmt=snapshot["ma_tbmt"],
                    items=normalized_tbmt_items,
                    commit=False,
                )
                has_changes = False
                if snapshot["raw_extracted_text"] != source_text:
                    if not stored_source_text:
                        bootstrapped_source_text_count += 1
                    row.raw_extracted_text = source_text
                    has_changes = True
                if snapshot["technical_spec_text"] != technical_spec_text:
                    row.technical_spec_text = technical_spec_text
                    has_changes = True
                if snapshot["product_type"] != product_type_summary:
                    row.product_type = product_type_summary
                    has_changes = True
                if row_spec_version != current_spec_version:
                    row.spec_extractor_version = current_spec_version
                    has_changes = True
                if snapshot["suppliers"] != suppliers:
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
                        normalized_specs=normalized_specs,
                        datasheet_reranker=datasheet_reranker,
                        reranker_top_n=int(getattr(settings, "vector_rerank_top_n", 0) or 0),
                        reranker_weight=float(getattr(settings, "vector_rerank_weight", 0.0) or 0.0),
                        schema_score_weight=float(getattr(settings, "vector_schema_score_weight", 1.0) or 1.0),
                        relevance_score_weight=float(getattr(settings, "vector_relevance_score_weight", 1.0) or 1.0),
                        quality_score_weight=float(getattr(settings, "vector_quality_score_weight", 2.0) or 2.0),
                        vector_score_weight=float(getattr(settings, "vector_similarity_score_weight", 3.0) or 3.0),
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
                if snapshot["matched_product_name"] != matched_product_name:
                    row.matched_product_name = matched_product_name
                    has_changes = True
                if snapshot["datasheet_url"] != datasheet_summary:
                    row.datasheet_url = datasheet_summary
                    has_changes = True

                if has_changes:
                    updated += 1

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
            request_url = canonicalize_icecat_html_page_url(datasheet_url) or datasheet_url
            try:
                request = urllib.request.Request(
                    request_url,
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

        session.rollback()
        with session.begin():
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
                    cached_written += repository.upsert_datasheet_text_cache(buffer, commit=False)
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
                cached_written += repository.upsert_datasheet_text_cache(buffer, commit=False)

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


def reindex_product_vectors(
    logger=None,
    *,
    product_types_filter: tuple[str, ...] | None = None,
    suppliers_filter: tuple[str, ...] | None = None,
) -> dict:
    started_at = time.perf_counter()
    from sqlalchemy import func, or_, select

    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.models import ProductVectorIndex
    from src.db.session import build_engine, build_session_factory, init_db

    settings = Settings.from_env()
    backfill_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    vector_indexer = SimpleVectorIndexer.from_settings(settings)

    normalized_product_types = tuple(
        str(value or "").strip()
        for value in (product_types_filter or ())
        if str(value or "").strip()
    )
    normalized_suppliers = tuple(
        str(value or "").strip()
        for value in (suppliers_filter or ())
        if str(value or "").strip()
    )

    total_rows = 0
    selected_rows = 0
    reindexed_rows = 0
    unchanged_rows = 0
    skipped_empty_content = 0
    failed_rows = 0
    failed_vector_keys: list[str] = []
    batch_size = 128
    progress_log_interval = 500

    with session_factory() as session:
        total_rows = int(session.execute(select(func.count()).select_from(ProductVectorIndex)).scalar_one() or 0)

        stmt = select(ProductVectorIndex).order_by(ProductVectorIndex.id.asc())
        if normalized_product_types:
            if len(normalized_product_types) == 1:
                stmt = stmt.where(ProductVectorIndex.product_type == normalized_product_types[0])
            else:
                stmt = stmt.where(ProductVectorIndex.product_type.in_(normalized_product_types))
        if normalized_suppliers:
            supplier_clauses = [
                ProductVectorIndex.supplier.ilike(f"%{supplier}%")
                for supplier in normalized_suppliers
            ]
            stmt = stmt.where(or_(*supplier_clauses))

        rows = session.execute(stmt).scalars().all()
        selected_rows = len(rows)
        if backfill_logger is not None:
            backfill_logger.info(
                "product_vector_reindex_started",
                extra={
                    "event": "product_vector_reindex_started",
                    "total_rows": total_rows,
                    "selected_rows": selected_rows,
                    "product_types_filter": list(normalized_product_types),
                    "suppliers_filter": list(normalized_suppliers),
                    "embedding_provider": getattr(settings, "vector_embedding_provider", "hash"),
                    "embedding_model": getattr(settings, "vector_embedding_model", None),
                },
            )

        pending_rows: list[ProductVectorIndex] = []
        pending_texts: list[str] = []
        target_embedding_dimensions = 0
        try:
            probe_embedding = vector_indexer.embed_text("__tbmt_reindex_probe__")
            target_embedding_dimensions = len(probe_embedding)
        except Exception:
            target_embedding_dimensions = 0

        def _record_failure(row: ProductVectorIndex, exc: Exception) -> None:
            nonlocal failed_rows
            failed_rows += 1
            if len(failed_vector_keys) < 5:
                failed_vector_keys.append(str(getattr(row, "vector_key", "") or ""))
            if backfill_logger is not None:
                backfill_logger.warning(
                    "product_vector_reindex_failed",
                    extra={
                        "event": "product_vector_reindex_failed",
                        "vector_key": getattr(row, "vector_key", None),
                        "product_type": getattr(row, "product_type", None),
                        "supplier": getattr(row, "supplier", None),
                        "error": str(exc),
                    },
                )

        def _apply_embedding(row: ProductVectorIndex, embedding: list[float]) -> None:
            nonlocal unchanged_rows, reindexed_rows
            if not embedding:
                raise ValueError("Embedding provider returned an empty vector")
            embedding_json = SimpleVectorIndexer._to_embedding_json(list(embedding))
            if str(getattr(row, "embedding", "") or "").strip() == embedding_json:
                unchanged_rows += 1
                return
            row.embedding = embedding_json
            reindexed_rows += 1

        def _flush_batch() -> None:
            if not pending_rows:
                return
            try:
                embeddings = vector_indexer.embed_texts(pending_texts)
                if len(embeddings) != len(pending_rows):
                    raise ValueError(
                        f"Embedding provider returned {len(embeddings)} vectors for {len(pending_rows)} rows"
                    )
                for row, embedding in zip(pending_rows, embeddings):
                    try:
                        _apply_embedding(row, embedding)
                    except Exception as exc:
                        _record_failure(row, exc)
            except Exception:
                for row, text in zip(pending_rows, pending_texts):
                    try:
                        _apply_embedding(row, vector_indexer.embed_text(text))
                    except Exception as exc:
                        _record_failure(row, exc)
            finally:
                pending_rows.clear()
                pending_texts.clear()
                session.commit()

        for index, row in enumerate(rows, start=1):
            content = str(getattr(row, "content", "") or "")
            if not content.strip():
                skipped_empty_content += 1
            else:
                if target_embedding_dimensions > 0:
                    try:
                        current_embedding_dimensions = len(json.loads(str(getattr(row, "embedding", "") or "[]")))
                    except (TypeError, ValueError):
                        current_embedding_dimensions = 0
                    if current_embedding_dimensions == target_embedding_dimensions:
                        unchanged_rows += 1
                        if index % progress_log_interval == 0:
                            _flush_batch()
                            if backfill_logger is not None:
                                backfill_logger.info(
                                    "product_vector_reindex_progress",
                                    extra={
                                        "event": "product_vector_reindex_progress",
                                        "processed_rows": index,
                                        "selected_rows": selected_rows,
                                        "reindexed_rows": reindexed_rows,
                                        "unchanged_rows": unchanged_rows,
                                        "skipped_empty_content": skipped_empty_content,
                                        "failed_rows": failed_rows,
                                    },
                                )
                        continue
                pending_rows.append(row)
                pending_texts.append(content)
                if len(pending_rows) >= batch_size:
                    _flush_batch()

            if index % progress_log_interval == 0:
                _flush_batch()
                if backfill_logger is not None:
                    backfill_logger.info(
                        "product_vector_reindex_progress",
                        extra={
                            "event": "product_vector_reindex_progress",
                            "processed_rows": index,
                            "selected_rows": selected_rows,
                            "reindexed_rows": reindexed_rows,
                            "unchanged_rows": unchanged_rows,
                            "skipped_empty_content": skipped_empty_content,
                            "failed_rows": failed_rows,
                        },
                    )

        _flush_batch()
        if backfill_logger is not None:
            backfill_logger.info(
                "product_vector_reindex_progress",
                extra={
                    "event": "product_vector_reindex_progress",
                    "processed_rows": selected_rows,
                    "selected_rows": selected_rows,
                    "reindexed_rows": reindexed_rows,
                    "unchanged_rows": unchanged_rows,
                    "skipped_empty_content": skipped_empty_content,
                    "failed_rows": failed_rows,
                },
            )

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_rows": total_rows,
        "selected_rows": selected_rows,
        "reindexed_rows": reindexed_rows,
        "unchanged_rows": unchanged_rows,
        "skipped_empty_content": skipped_empty_content,
        "failed_rows": failed_rows,
        "failed_vector_keys": failed_vector_keys,
        "product_types_filter": list(normalized_product_types),
        "suppliers_filter": list(normalized_suppliers),
        "embedding_provider": str(getattr(settings, "vector_embedding_provider", "hash") or "hash"),
        "embedding_model": getattr(settings, "vector_embedding_model", None),
        "elapsed_seconds": elapsed_seconds,
    }
    if backfill_logger is not None:
        backfill_logger.info(
            "product_vector_reindex_completed",
            extra={"event": "product_vector_reindex_completed", **result},
        )
    return result


def sync_qdrant_product_vectors(logger=None, *, batch_size: int = 256) -> dict:
    started_at = time.perf_counter()
    from sqlalchemy import func, select

    from src.config import Settings
    from src.db.models import ProductVectorIndex
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.product_vector_qdrant import product_vector_payload, product_vector_point_id
    from src.services.product_vector_search import ProductVectorSearchService

    try:
        from qdrant_client import QdrantClient, models
    except ModuleNotFoundError as exc:
        raise RuntimeError("Missing dependency `qdrant-client`; install project dependencies first.") from exc

    settings = Settings.from_env()
    sync_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    client = QdrantClient(url=settings.qdrant_url, timeout=settings.qdrant_timeout_seconds)
    resolved_batch_size = max(1, int(batch_size))

    total_rows = 0
    selected_rows = 0
    upserted_rows = 0
    skipped_empty_embedding = 0
    skipped_bad_embedding = 0
    failed_rows = 0
    failed_vector_keys: list[str] = []
    dimension = 0

    def _ensure_collection(vector_size: int) -> bool:
        try:
            exists = bool(client.collection_exists(settings.qdrant_collection))
        except AttributeError:
            try:
                client.get_collection(settings.qdrant_collection)
                exists = True
            except Exception:
                exists = False
        if exists:
            return False
        client.create_collection(
            collection_name=settings.qdrant_collection,
            vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
        )
        return True

    def _flush(points: list) -> None:
        if not points:
            return
        client.upsert(collection_name=settings.qdrant_collection, points=points)
        points.clear()

    collection_created = False
    pending_points: list = []
    with session_factory() as session:
        total_rows = int(session.execute(select(func.count()).select_from(ProductVectorIndex)).scalar_one() or 0)
        rows = session.execute(select(ProductVectorIndex).order_by(ProductVectorIndex.id.asc())).scalars().all()
        selected_rows = len(rows)
        if sync_logger is not None:
            sync_logger.info(
                "qdrant_product_vector_sync_started",
                extra={
                    "event": "qdrant_product_vector_sync_started",
                    "total_rows": total_rows,
                    "selected_rows": selected_rows,
                    "qdrant_url": settings.qdrant_url,
                    "qdrant_collection": settings.qdrant_collection,
                },
            )

        for index, row in enumerate(rows, start=1):
            embedding = ProductVectorSearchService._parse_embedding(str(getattr(row, "embedding", "") or ""))
            if not embedding:
                skipped_empty_embedding += 1
                continue
            if dimension <= 0:
                dimension = len(embedding)
                collection_created = _ensure_collection(dimension)
            if len(embedding) != dimension:
                skipped_bad_embedding += 1
                if len(failed_vector_keys) < 5:
                    failed_vector_keys.append(str(getattr(row, "vector_key", "") or ""))
                continue
            vector_key = str(getattr(row, "vector_key", "") or "")
            if not vector_key:
                skipped_bad_embedding += 1
                continue
            try:
                pending_points.append(
                    models.PointStruct(
                        id=product_vector_point_id(vector_key),
                        vector=embedding,
                        payload=product_vector_payload(row),
                    )
                )
                upserted_rows += 1
                if len(pending_points) >= resolved_batch_size:
                    _flush(pending_points)
            except Exception as exc:
                failed_rows += 1
                if len(failed_vector_keys) < 5:
                    failed_vector_keys.append(vector_key)
                if sync_logger is not None:
                    sync_logger.warning(
                        "qdrant_product_vector_sync_row_failed",
                        extra={
                            "event": "qdrant_product_vector_sync_row_failed",
                            "vector_key": vector_key,
                            "error": str(exc),
                        },
                    )

            if index % 1000 == 0 and sync_logger is not None:
                sync_logger.info(
                    "qdrant_product_vector_sync_progress",
                    extra={
                        "event": "qdrant_product_vector_sync_progress",
                        "processed_rows": index,
                        "selected_rows": selected_rows,
                        "upserted_rows": upserted_rows,
                        "skipped_empty_embedding": skipped_empty_embedding,
                        "skipped_bad_embedding": skipped_bad_embedding,
                        "failed_rows": failed_rows,
                    },
                )
        _flush(pending_points)

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_rows": total_rows,
        "selected_rows": selected_rows,
        "upserted_rows": upserted_rows,
        "skipped_empty_embedding": skipped_empty_embedding,
        "skipped_bad_embedding": skipped_bad_embedding,
        "failed_rows": failed_rows,
        "failed_vector_keys": failed_vector_keys,
        "qdrant_url": settings.qdrant_url,
        "qdrant_collection": settings.qdrant_collection,
        "collection_created": collection_created,
        "embedding_dimension": dimension,
        "elapsed_seconds": elapsed_seconds,
    }
    if sync_logger is not None:
        sync_logger.info("qdrant_product_vector_sync_completed", extra={"event": "qdrant_product_vector_sync_completed", **result})
    return result


def backfill_datasheet_metadata(
    logger=None,
    *,
    audit_output_dir: str | Path | None = None,
) -> dict:
    started_at = time.perf_counter()
    from src.ai.product_matcher import ProductMatcher
    from src.config import Settings
    from src.db.models import DatasheetNormalizedSpec, DatasheetStructuredSpec, ProductVectorIndex
    from src.db.repository import DatasheetMetadataInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.datasheet_metadata import infer_datasheet_metadata_enrichment
    from src.services.datasheet_metadata_ollama import build_ollama_datasheet_metadata_classifier
    from src.services.datasheet_normalized_specs import supports_normalized_specs
    from src.services.datasheet_url_utils import normalize_datasheet_url, normalize_match_text
    from sqlalchemy import select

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
    ollama_classifier = build_ollama_datasheet_metadata_classifier(
        settings=settings,
        logger=backfill_logger,
    )

    total_urls = 0
    with_raw_text = 0
    without_raw_text = 0
    metadata_written = 0
    reclassified_urls = 0
    vector_rows_synced = 0
    structured_rows_synced = 0
    normalized_rows_synced = 0
    ollama_candidate_urls = 0
    ollama_requests = 0
    ollama_applied = 0
    ollama_failures = 0
    audit_record_count = 0
    audit_jsonl_path: str | None = None
    audit_csv_path: str | None = None
    audit_write_error: str | None = None
    audit_fieldnames = (
        "datasheet_url",
        "normalized_url",
        "supplier",
        "product_name",
        "current_product_type",
        "rule_product_type",
        "ollama_candidate",
        "ollama_allowed_product_types",
        "ollama_product_type",
        "ollama_confidence",
        "ollama_reason",
        "ollama_applied",
        "decision_source",
        "final_product_type",
        "stored_product_type",
        "reclassified",
        "raw_text_excerpt",
    )
    audit_rows: list[dict[str, object]] = []

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        seed_items = repository.list_datasheet_metadata_seed_items()
        existing_metadata_by_url = {
            normalize_datasheet_url(item.datasheet_url): item
            for item in repository.list_datasheet_metadata_items()
            if normalize_datasheet_url(item.datasheet_url)
        }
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
        vector_rows_by_url: dict[str, list[ProductVectorIndex]] = {}
        structured_rows_by_url: dict[str, list[DatasheetStructuredSpec]] = {}
        normalized_rows_by_url: dict[str, list[DatasheetNormalizedSpec]] = {}
        for row in session.execute(select(ProductVectorIndex)).scalars().all():
            normalized = normalize_datasheet_url(getattr(row, "datasheet_url", None))
            if normalized:
                vector_rows_by_url.setdefault(normalized, []).append(row)
        for row in session.execute(select(DatasheetStructuredSpec)).scalars().all():
            normalized = normalize_datasheet_url(getattr(row, "datasheet_url", None))
            if normalized:
                structured_rows_by_url.setdefault(normalized, []).append(row)
        for row in session.execute(select(DatasheetNormalizedSpec)).scalars().all():
            normalized = normalize_datasheet_url(getattr(row, "datasheet_url", None))
            if normalized:
                normalized_rows_by_url.setdefault(normalized, []).append(row)

        def _build_inference_text(raw_text: str) -> str:
            lines = [line.strip() for line in str(raw_text or "").splitlines() if line.strip()]
            if not lines:
                return ""
            return "\n".join(lines[:40])[:2400]

        def _build_ollama_candidate_product_types(
            *,
            current_product_type: str | None,
            rule_product_type: str | None,
        ) -> tuple[str, ...]:
            normalized_current = normalize_match_text(current_product_type)
            normalized_rule = normalize_match_text(rule_product_type)
            candidate_groups = {
                "server": (
                    "Server",
                    "Computer accessory",
                    "Electrical equipment",
                    "Cable",
                    "Monitor",
                    "Camera",
                    "Storage device",
                    "Network switch",
                    "Service",
                ),
                "monitor": (
                    "Monitor",
                    "Camera",
                    "Camera accessory",
                    "Computer accessory",
                    "Computer",
                    "Service",
                ),
                "camera": (
                    "Camera",
                    "Camera accessory",
                    "Video recorder",
                    "Monitor",
                    "Storage device",
                    "Computer accessory",
                    "Cable",
                ),
                "storage device": (
                    "Storage device",
                    "Video recorder",
                    "Server",
                    "Network appliance",
                    "Computer accessory",
                ),
                "network switch": (
                    "Network switch",
                    "Network appliance",
                    "Service",
                    "Computer accessory",
                    "Media converter",
                    "Cable",
                ),
                "service": (
                    "Service",
                    "Network switch",
                    "Network appliance",
                    "Computer accessory",
                    "Monitor",
                    "Camera",
                    "Storage device",
                ),
            }
            candidates: list[str] = []
            for value in (rule_product_type, current_product_type):
                cleaned = str(value or "").strip()
                if cleaned and cleaned not in candidates:
                    candidates.append(cleaned)
            for group_key in (normalized_current, normalized_rule):
                for value in candidate_groups.get(group_key, ()):
                    if value not in candidates:
                        candidates.append(value)
            return tuple(candidates)

        def _should_try_ollama_datasheet_reclassification(
            *,
            current_product_type: str | None,
            rule_product_type: str | None,
            product_name: str | None,
            raw_text: str,
        ) -> bool:
            if ollama_classifier is None:
                return False
            normalized_current = normalize_match_text(current_product_type)
            normalized_rule = normalize_match_text(rule_product_type)
            compact_text = _build_inference_text(raw_text)
            signal_text = normalize_match_text(" ".join(value for value in (product_name or "", compact_text) if value))
            if not signal_text:
                return False
            if normalized_current in {"", "device", "hardware equipment"}:
                return True
            if normalized_rule and normalized_rule != normalized_current:
                return True

            conflict_terms_by_type: dict[str, tuple[str, ...]] = {
                "server": (
                    "usb hub",
                    "usb-c hub",
                    "usb c hub",
                    "multiport adapter",
                    "adapter",
                    "port expander",
                    "dock",
                    "docking station",
                    "port replicator",
                    "travel adapter",
                    "power strip",
                    "socket strip",
                    "camera",
                    "image sensor",
                    "monitor",
                    "display",
                    "headset",
                ),
                "monitor": (
                    "camera",
                    "image sensor",
                    "lens",
                    "progressive scan",
                    "network camera",
                    "surveillance camera",
                    "video fusion camera",
                ),
                "camera": (
                    "commercial display",
                    "digital signage",
                    "power strip",
                    "travel adapter",
                    "usb hub",
                    "dock",
                    "network video recorder",
                    "video recorder",
                    "nvr",
                    "dvr",
                    "xvr",
                ),
                "storage device": (
                    "video recorder",
                    "network video recorder",
                    "ip camera inputs",
                    "simultaneous playback",
                    "nvr",
                    "dvr",
                    "xvr",
                ),
                "network switch": (
                    "subscription",
                    "software",
                    "service",
                    "router",
                    "firewall",
                ),
            }
            return any(
                token in signal_text
                for token in conflict_terms_by_type.get(normalized_current, ())
            )

        def _merge_rule_and_ollama_product_type(
            *,
            current_product_type: str | None,
            rule_product_type: str | None,
            llm_product_type: str | None,
        ) -> str | None:
            normalized_current = normalize_match_text(current_product_type)
            normalized_rule = normalize_match_text(rule_product_type)
            normalized_llm = normalize_match_text(llm_product_type)
            if not normalized_llm:
                return rule_product_type
            if normalized_rule and normalized_llm == normalized_rule:
                return rule_product_type
            if normalized_rule and normalized_rule != normalized_current:
                return rule_product_type
            return llm_product_type or rule_product_type

        def _refine_product_type_from_raw_text(
            *,
            current_product_type: str | None,
            product_name: str | None,
            raw_text: str,
        ) -> str | None:
            normalized_current = normalize_match_text(current_product_type)
            compact_text = _build_inference_text(raw_text)
            compact_lines = [line.strip() for line in compact_text.splitlines() if line.strip()]
            normalized_compact_lines = [normalize_match_text(line) for line in compact_lines[:12]]
            header_text = normalize_match_text(
                " ".join(value for value in ((product_name or "").strip(), " ".join(compact_lines[:4])) if value)
            )
            signal_text = normalize_match_text(" ".join(value for value in (product_name or "", compact_text) if value))

            if not signal_text:
                return current_product_type

            camera_accessory_tokens = (
                "security camera accessory",
                "surveillance camera accessory",
                "camera accessory",
                "camera junction box",
                "junction box",
                "pendant bracket",
                "mount adapter",
                "camera mount",
                "mounting box",
                "back box",
                "ceiling mount",
                "wall mount",
            )
            camera_accessory_signal = any(
                token in header_text
                for token in camera_accessory_tokens
            )
            camera_specific_signal = any(
                token in header_text
                for token in (
                    "digital camera",
                    "children's digital camera",
                    "childrens digital camera",
                    "ip camera",
                    "network camera",
                    "security camera",
                    "surveillance camera",
                    "dome camera",
                    "bullet camera",
                    "turret camera",
                    "ptz camera",
                    "license plate camera",
                    "panoramic camera",
                    "fisheye camera",
                    "multidirectional camera",
                    "thermal camera",
                    "box camera",
                )
            )
            camera_input_signal = any(
                token in signal_text
                for token in (
                    "ip camera input",
                    "ip camera inputs",
                    "network camera input",
                    "network camera inputs",
                )
            )
            camera_spec_signal = any(
                token in signal_text
                for token in (
                    "built-in camera",
                    "built in camera",
                    "front camera resolution",
                    "rear camera resolution",
                    "camera resolution",
                    "image sensor",
                    "minimum illumination",
                    "day/night",
                    "forensic wdr",
                    "lightfinder",
                    "varifocal",
                    "focal length",
                    "lens",
                )
            )
            camera_section_signal = "camera" in normalized_compact_lines and camera_spec_signal
            camera_device_signal = (
                (camera_specific_signal and not camera_input_signal)
                or ("camera" in header_text and camera_spec_signal)
                or camera_section_signal
            )
            application_brochure_signal = "best-fit applications" in header_text or "best fit applications" in header_text
            recorder_model_signal = bool(re.search(r"\b(?:nvr|dvr|xvr)[a-z0-9-]{0,}\b", header_text))
            recorder_header_phrase_signal = any(
                token in header_text
                for token in (
                    "network video recorder",
                    "digital video recorder",
                    "video recorder",
                    "ip video input",
                )
            )
            strong_video_recorder_signal = recorder_model_signal or (
                recorder_header_phrase_signal and not application_brochure_signal
            )
            recorder_capability_signal = any(
                token in signal_text
                for token in (
                    "simultaneous playback",
                    "incoming bandwidth",
                    "recording bandwidth",
                    "outgoing bandwidth",
                    "video input channels",
                    "ip camera inputs",
                    "supports ip cameras",
                    "ai by recorder",
                    "playback of up to",
                    "supports hdcvi",
                )
            )
            video_recorder_signal = strong_video_recorder_signal or any(
                token in signal_text
                for token in (
                    "network video recorder",
                    "digital video recorder",
                    "video recorder",
                    "ip video input",
                    "nvr",
                    "dvr",
                    "xvr",
                )
            )
            surveillance_kit_signal = any(
                token in signal_text
                for token in (
                    "video surveillance kit",
                    "surveillance kit",
                )
            )
            strong_storage_drive_signal = any(
                token in header_text
                for token in (
                    "internal hard drive",
                    "hard drive",
                    "hdd",
                    "ssd",
                    "storage drive",
                    "enterprise hard drives",
                    "surveillance drive",
                    "skyhawk",
                    "exos",
                    "ironwolf",
                    "wd purple",
                    "ultrastar",
                    "serial ata",
                    "nvme",
                )
            )
            storage_appliance_signal = any(
                token in signal_text
                for token in (
                    "network attached storage",
                    "media player",
                    "network folder",
                    "free disk space",
                    "dlna",
                )
            ) or bool(re.search(r"\bnas\b", header_text))
            storage_drive_signal = any(
                token in signal_text
                for token in (
                    "hard drive",
                    "hdd",
                    "ssd",
                    "storage drive",
                    "storage array",
                    "diskstation",
                    "rackstation",
                    "enterprise hard drives",
                    "surveillance drive",
                    "skyhawk",
                    "ultrastar",
                    "wd purple",
                    "network attached storage",
                    "media player",
                    "network folder",
                    "free disk space",
                    "dlna",
                )
            ) or bool(re.search(r"\bnas\b", header_text))
            network_card_signal = any(
                token in header_text
                for token in (
                    "network card",
                    "network adapter",
                    "ethernet adapter",
                    "nic",
                    "pcie x8",
                    "pcie x4",
                    "pcie x16",
                )
            )
            cable_signal = any(
                token in header_text
                for token in (
                    "networking cable",
                    "powercord",
                    "power cord",
                    "power cable",
                    "patch cable",
                    "ethernet cable",
                    "network cable",
                    "ac power cable",
                    "computer power cord",
                    "monitor power cable",
                    "iec c13",
                    "iec c14",
                    "nema 5-15p",
                    "cat6",
                    "cat6a",
                    "cat7",
                    "s/ftp",
                    "s-stp",
                    "rj45",
                    "hdmi",
                    "displayport",
                    "usb cable",
                    "fibre optic connector",
                    "fiber optic connector",
                    "pendant cord",
                )
            ) and not network_card_signal
            webcam_signal = "webcam" in header_text
            camera_power_accessory_signal = any(
                token in header_text
                for token in (
                    "camera/camcorder battery",
                    "camera battery",
                    "camcorder battery",
                    "battery grip",
                    "camera flash",
                    "camcorder flash",
                )
            )
            camera_integration_accessory_signal = any(
                token in header_text
                for token in (
                    "reader with keypad",
                    "relay module",
                    "relay expansion module",
                    "i/o relay",
                    "io relay",
                    "network audio amplifier",
                    "audio amplifier",
                    "microphone",
                    "power adapter",
                    "adapter/inverter",
                )
            )
            security_sensor_signal = any(
                token in signal_text
                for token in (
                    "detection method",
                    "detection range",
                    "transmission frequency",
                    "transmission range free space",
                    "enrolling method",
                    "anti-rf interference",
                    "anti rf interference",
                    "anti-electromagnetic interference",
                    "anti electromagnetic interference",
                    "alarm output",
                    "pir detector",
                    "wireless detector",
                )
            )
            computer_component_signal = any(
                token in header_text
                for token in (
                    "power supply unit",
                    "redundant power supply",
                    "power supply",
                    "psu",
                    "motherboard",
                    "mainboard",
                    "micro atx",
                    "micro-atx",
                    "mini-itx",
                    "atx motherboard",
                    "lga 1700",
                    "socket am5",
                    "socket am4",
                )
            )
            computer_accessory_signal = any(
                token in header_text
                for token in (
                    "usb hub",
                    "usb-c hub",
                    "usb c hub",
                    "docking station",
                    "usb-c dock",
                    "usb c dock",
                    "thunderbolt dock",
                    "port replicator",
                )
            )
            electrical_equipment_signal = any(
                token in header_text
                for token in (
                    "travel adapter",
                    "universal travel adapter",
                    "power strip",
                    "socket strip",
                    "extension lead",
                    "extension cord",
                )
            )
            monitor_signal = bool(re.search(r"\bmonitor\b", header_text)) or any(
                token in signal_text
                for token in (
                    "computer monitor",
                    "commercial display",
                    "digital signage",
                    "interactive display",
                    "signage display",
                    "display diagonal",
                    "professional display",
                )
            )
            video_intercom_signal = any(
                token in signal_text
                for token in (
                    "video intercom",
                    "door station",
                    "villa door station",
                    "door phone",
                    "indoor monitor",
                    "indoor monitor display",
                    "access control",
                )
            )
            network_switch_signal = any(
                token in signal_text
                for token in (
                    "network switch",
                    "ethernet switch",
                    "switches datasheet",
                    "wired assurance",
                    "virtual chassis",
                    "layer 2",
                    "layer 3",
                    "poe++",
                )
            )
            network_appliance_signal = any(
                token in signal_text
                for token in (
                    "console server",
                    "serial console",
                    "out-of-band management",
                )
            )
            wireless_access_point_signal = any(
                token in header_text
                for token in (
                    "access point",
                    "wireless access point",
                    "wifi access point",
                    "wi-fi access point",
                )
            )
            router_signal = any(
                token in header_text
                for token in (
                    "wireless router",
                    "vpn router",
                    "router",
                    "routers datasheet",
                    "line of routers",
                    "metro routers",
                    "routing platform",
                    "routing engine",
                )
            )
            firewall_signal = any(
                token in header_text
                for token in (
                    "firewall",
                    "threat prevention",
                    "security gateway",
                    "security appliance",
                    "utm appliance",
                )
            )
            media_converter_signal = any(
                token in signal_text
                for token in (
                    "media converter",
                    "network transceiver module",
                    "transceiver module",
                    "transceiver",
                    "sfp",
                    "sfp+",
                    "qsfp",
                    "qsfp+",
                    "gbic",
                )
            ) and not network_switch_signal
            service_header_signal = any(
                token in header_text
                for token in (
                    "ai data center",
                    "campus and branch",
                    "contrail service",
                    "service overview",
                    "care services",
                    "care service",
                    "deployment service",
                    "premium onboarding",
                    "onboarding service",
                    "new customer onboarding",
                    "training credits",
                    "training",
                    "resident consultant",
                    "network services",
                    "resident engineer service",
                    "active assurance",
                    "cloud enablement",
                    "service management",
                    "healthbot",
                    "paragon",
                    "sky enterprise",
                    "application aware",
                    "subscriber aware",
                    "vpn site secure",
                    "containerized routing",
                    "routing protocol daemon",
                    "mist ",
                    "software",
                )
            )
            service_override_signal = any(
                token in signal_text
                for token in (
                    "application aware",
                    "subscriber aware",
                    "vpn site secure",
                    "network services",
                    "sky enterprise",
                    "containerized routing",
                    "routing protocol daemon",
                )
            )
            service_software_signal = (
                service_header_signal
                or service_override_signal
                or (
                    any(
                        token in signal_text
                        for token in (
                            "contrail service",
                            "service orchestration",
                            "orchestration",
                            "healthbot",
                            "software advantage",
                            "care software",
                            "active assurance",
                            "junos space",
                            "authorization service",
                            "assessment",
                            "return material",
                            "software",
                            "subscription",
                        )
                    )
                    and not network_switch_signal
                )
            )
            computer_signal = any(
                token in signal_text
                for token in (
                    "desktop pc",
                    "all-in-one pc",
                    "all in one pc",
                    "thin client",
                    "mini pc",
                    "workstation",
                    "intel core",
                    "windows 11",
                    "windows 10",
                    "ryzen",
                )
            )
            server_false_signal = any(
                token in signal_text
                for token in (
                    "console server",
                    "power supply unit",
                    "20+4 pin atx",
                    "atx power supply",
                    "power cord",
                    "power cable",
                    "motherboard",
                    "mainboard",
                    "micro atx",
                    "micro-atx",
                    "mini-itx",
                )
            )
            server_signal = any(
                token in signal_text
                for token in (
                    "rack server",
                    "tower server",
                    "blade server",
                    "poweredge",
                    "proliant",
                    "thinksystem",
                    "xeon",
                    "ecc memory",
                )
            )

            if normalized_current in {"", "device", "hardware equipment"}:
                if video_intercom_signal:
                    return "Monitor"
                if camera_accessory_signal:
                    return "Camera accessory"
                if camera_device_signal:
                    return "Camera"
                if cable_signal:
                    return "Cable"
                if application_brochure_signal and storage_drive_signal:
                    return "Storage device"
                if strong_video_recorder_signal and not strong_storage_drive_signal:
                    return "Video recorder"
                if strong_storage_drive_signal:
                    return "Storage device"
                if electrical_equipment_signal:
                    return "Electrical equipment"
                if monitor_signal:
                    return "Monitor"
                if network_switch_signal or network_appliance_signal:
                    return "Network switch"
                if storage_drive_signal:
                    return "Storage device"
                if computer_accessory_signal or computer_component_signal:
                    return "Computer accessory"
                if computer_signal:
                    return "Computer"
                if server_signal and not server_false_signal:
                    return "Server"
                return current_product_type

            if normalized_current == "storage device":
                if camera_accessory_signal:
                    return "Camera accessory"
                if camera_device_signal:
                    return "Camera"
                if application_brochure_signal and (storage_drive_signal or storage_appliance_signal):
                    return current_product_type
                if strong_storage_drive_signal or storage_drive_signal or storage_appliance_signal:
                    return current_product_type
                if strong_video_recorder_signal and not strong_storage_drive_signal:
                    return "Video recorder"
                return current_product_type
            if normalized_current == "video recorder":
                if application_brochure_signal and storage_drive_signal:
                    return "Storage device"
                if strong_storage_drive_signal and not strong_video_recorder_signal:
                    return "Storage device"
                return current_product_type
            if normalized_current == "monitor":
                if video_intercom_signal:
                    return current_product_type
                if camera_accessory_signal:
                    return "Camera accessory"
                if camera_device_signal:
                    return "Camera"
                return current_product_type
            if normalized_current == "camera":
                if camera_accessory_signal and not camera_device_signal:
                    return "Camera accessory"
                if cable_signal:
                    return "Cable"
                if application_brochure_signal and (storage_drive_signal or storage_appliance_signal):
                    return "Storage device"
                if strong_storage_drive_signal or storage_drive_signal or storage_appliance_signal:
                    return "Storage device"
                if monitor_signal and not camera_device_signal:
                    return "Monitor"
                if webcam_signal:
                    return "Computer accessory"
                if camera_power_accessory_signal:
                    return "Camera accessory"
                if camera_integration_accessory_signal:
                    return "Camera accessory"
                if security_sensor_signal and not camera_device_signal:
                    return "Camera accessory"
                if network_switch_signal or network_appliance_signal:
                    return "Network switch"
                if computer_component_signal:
                    return "Computer accessory"
                if computer_signal:
                    return "Computer"
                if (
                    not surveillance_kit_signal
                    and not camera_device_signal
                    and (
                        recorder_header_phrase_signal
                        or (recorder_model_signal and recorder_capability_signal)
                    )
                ):
                    return "Video recorder"
                return current_product_type
            if normalized_current == "camera accessory":
                if (
                    camera_accessory_signal
                    or camera_power_accessory_signal
                    or camera_integration_accessory_signal
                ):
                    return current_product_type
                if camera_device_signal and not camera_accessory_signal:
                    return "Camera"
                return current_product_type
            if normalized_current == "server":
                if server_false_signal or not server_signal:
                    if service_header_signal or service_software_signal:
                        return "Service"
                    if cable_signal:
                        return "Cable"
                    if electrical_equipment_signal:
                        return "Electrical equipment"
                    if computer_accessory_signal or computer_component_signal:
                        return "Computer accessory"
                    if monitor_signal:
                        return "Monitor"
                    if media_converter_signal:
                        return "Media converter"
                    if router_signal or firewall_signal or wireless_access_point_signal:
                        return "Network appliance"
                    if network_switch_signal or network_appliance_signal:
                        return "Network switch"
                    if camera_accessory_signal:
                        return "Camera accessory"
                    if camera_device_signal:
                        return "Camera"
                    if strong_video_recorder_signal and not strong_storage_drive_signal:
                        return "Video recorder"
                    if application_brochure_signal and storage_drive_signal:
                        return "Storage device"
                    if storage_drive_signal:
                        return "Storage device"
                    if computer_signal:
                        return "Computer"
                return current_product_type
            if normalized_current == "network switch":
                if cable_signal:
                    return "Cable"
                if network_card_signal or computer_component_signal:
                    return "Computer accessory"
                if service_header_signal or service_software_signal:
                    return "Service"
                if router_signal or firewall_signal:
                    return "Network appliance"
                return current_product_type
            if normalized_current == "service":
                if service_header_signal or service_software_signal:
                    return current_product_type
                if cable_signal:
                    return "Cable"
                if router_signal or firewall_signal:
                    return "Network appliance"
                if network_switch_signal:
                    return "Network switch"
                if media_converter_signal:
                    return "Media converter"
                if camera_accessory_signal:
                    return "Camera accessory"
                if camera_device_signal:
                    return "Camera"
                if monitor_signal:
                    return "Monitor"
                if network_card_signal or computer_component_signal:
                    return "Computer accessory"
                if computer_signal:
                    return "Computer"
                if storage_drive_signal:
                    return "Storage device"
                if strong_video_recorder_signal:
                    return "Video recorder"
                return current_product_type
            if normalized_current == "network appliance":
                if router_signal or firewall_signal:
                    return current_product_type
                if service_header_signal or service_software_signal:
                    return "Service"
                if network_switch_signal:
                    return "Network switch"
                if cable_signal:
                    return "Cable"
                if media_converter_signal:
                    return "Media converter"
                if network_card_signal or computer_component_signal:
                    return "Computer accessory"
                return current_product_type
            if normalized_current == "cable":
                if cable_signal:
                    return current_product_type
                if media_converter_signal:
                    return "Media converter"
                if network_switch_signal:
                    return "Network switch"
                if camera_accessory_signal:
                    return "Camera accessory"
                if camera_device_signal:
                    return "Camera"
                if monitor_signal:
                    return "Monitor"
                if network_card_signal or computer_component_signal:
                    return "Computer accessory"
                if computer_signal:
                    return "Computer"
                return current_product_type
            return current_product_type

        for item in seed_items:
            normalized_url = repository._normalize_datasheet_url(item.datasheet_url)
            existing_item = existing_metadata_by_url.get(normalized_url)
            current_product_type = (
                str(item.product_type or "").strip()
                or str(getattr(existing_item, "product_type", "") or "").strip()
                or None
            )
            current_supplier = (
                str(getattr(existing_item, "supplier", "") or "").strip()
                or str(item.supplier or "").strip()
                or None
            )
            current_product_name = (
                str(getattr(existing_item, "product_name", "") or "").strip()
                or str(item.product_name or "").strip()
                or None
            )
            current_model_hint = (
                str(getattr(existing_item, "model_hint", "") or "").strip()
                or str(item.model_hint or "").strip()
                or None
            )
            raw_text = raw_text_map.get(normalized_url, "")
            if raw_text:
                with_raw_text += 1
                rule_product_type = _refine_product_type_from_raw_text(
                    current_product_type=current_product_type,
                    product_name=current_product_name,
                    raw_text=raw_text,
                )
                effective_product_type = rule_product_type
                ollama_candidate = _should_try_ollama_datasheet_reclassification(
                    current_product_type=current_product_type,
                    rule_product_type=rule_product_type,
                    product_name=current_product_name,
                    raw_text=raw_text,
                )
                allowed_product_types: tuple[str, ...] = ()
                llm_result = None
                ollama_applied_this_item = False
                if ollama_candidate:
                    ollama_candidate_urls += 1
                    allowed_product_types = _build_ollama_candidate_product_types(
                        current_product_type=current_product_type,
                        rule_product_type=rule_product_type,
                    )
                    try:
                        ollama_requests += 1
                        llm_result = ollama_classifier.classify(
                            current_product_type=current_product_type,
                            rule_product_type=rule_product_type,
                            product_name=current_product_name,
                            supplier=current_supplier,
                            raw_text=raw_text,
                            allowed_product_types=allowed_product_types,
                        ) if ollama_classifier is not None else None
                    except Exception as exc:
                        ollama_failures += 1
                        if backfill_logger is not None:
                            backfill_logger.warning(
                                "datasheet_metadata_ollama_classification_failed",
                                extra={
                                    "event": "datasheet_metadata_ollama_classification_failed",
                                    "datasheet_url": item.datasheet_url,
                                    "product_name": current_product_name,
                                    "current_product_type": current_product_type,
                                    "rule_product_type": rule_product_type,
                                    "error": str(exc),
                                },
                            )
                        llm_result = None
                    merged_product_type = _merge_rule_and_ollama_product_type(
                        current_product_type=current_product_type,
                        rule_product_type=rule_product_type,
                        llm_product_type=(llm_result.product_type if llm_result is not None else None),
                    )
                    if normalize_match_text(merged_product_type) != normalize_match_text(rule_product_type):
                        ollama_applied += 1
                        ollama_applied_this_item = True
                    effective_product_type = merged_product_type
                profile = product_matcher.build_product_profile(
                    product_type=effective_product_type or current_product_type or "Device",
                    matched_product_name=current_product_name,
                    datasheet_url=item.datasheet_url,
                    datasheet_text=raw_text,
                    supplier_hints=(current_supplier,) if current_supplier else None,
                )
                stored_product_type = effective_product_type or profile.product_type or current_product_type
                stored_supplier = profile.supplier or current_supplier
                stored_product_name = profile.product_name or current_product_name
                stored_model_hint = profile.model_hint or current_model_hint
                metadata_enrichment = infer_datasheet_metadata_enrichment(
                    product_type=stored_product_type,
                    product_name=stored_product_name,
                    datasheet_content=raw_text,
                )
                reclassified_this_item = bool(
                    stored_product_type
                    and str(stored_product_type or "").strip().lower()
                    != str(current_product_type or "").strip().lower()
                )
                if reclassified_this_item:
                    reclassified_urls += 1
                metadata_rows.append(
                    DatasheetMetadataInsertData(
                        datasheet_url=item.datasheet_url,
                        product_type=stored_product_type,
                        product_subtype=metadata_enrichment.product_subtype,
                        supplier=stored_supplier,
                        product_name=stored_product_name,
                        model_hint=stored_model_hint,
                        capabilities=metadata_enrichment.capabilities,
                        secondary_product_types=metadata_enrichment.secondary_product_types,
                        source_kind="backfill_raw_text",
                        content_hash=hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
                    )
                )
                if audit_output_dir is not None and (
                    ollama_candidate
                    or normalize_match_text(rule_product_type) != normalize_match_text(current_product_type)
                    or normalize_match_text(stored_product_type) != normalize_match_text(current_product_type)
                ):
                    decision_source = "existing"
                    if normalize_match_text(rule_product_type) != normalize_match_text(current_product_type):
                        decision_source = "rule"
                    if ollama_applied_this_item:
                        decision_source = "ollama"
                    audit_rows.append(
                        {
                            "datasheet_url": item.datasheet_url,
                            "normalized_url": normalized_url,
                            "supplier": current_supplier,
                            "product_name": current_product_name,
                            "current_product_type": current_product_type,
                            "rule_product_type": rule_product_type,
                            "ollama_candidate": ollama_candidate,
                            "ollama_allowed_product_types": list(allowed_product_types),
                            "ollama_product_type": (
                                llm_result.product_type
                                if llm_result is not None
                                else None
                            ),
                            "ollama_confidence": (
                                round(float(llm_result.confidence), 4)
                                if llm_result is not None
                                else None
                            ),
                            "ollama_reason": (
                                llm_result.reason
                                if llm_result is not None
                                else None
                            ),
                            "ollama_applied": ollama_applied_this_item,
                            "decision_source": decision_source,
                            "final_product_type": effective_product_type,
                            "stored_product_type": stored_product_type,
                            "reclassified": reclassified_this_item,
                            "raw_text_excerpt": _build_inference_text(raw_text)[:1200],
                        }
                    )
                continue

            without_raw_text += 1
            fallback_enrichment = infer_datasheet_metadata_enrichment(
                product_type=current_product_type,
                product_name=current_product_name,
                datasheet_content="",
            )
            metadata_rows.append(
                DatasheetMetadataInsertData(
                    datasheet_url=item.datasheet_url,
                    product_type=current_product_type,
                    product_subtype=(
                        getattr(existing_item, "product_subtype", None)
                        or fallback_enrichment.product_subtype
                    ),
                    supplier=current_supplier,
                    product_name=current_product_name,
                    model_hint=current_model_hint,
                    capabilities=(
                        getattr(existing_item, "capabilities", ())
                        or fallback_enrichment.capabilities
                    ),
                    secondary_product_types=(
                        getattr(existing_item, "secondary_product_types", ())
                        or fallback_enrichment.secondary_product_types
                    ),
                    source_kind=(
                        str(getattr(existing_item, "source_kind", "") or "").strip()
                        or item.source_kind
                        or "vector_index"
                    ),
                    content_hash=(
                        str(getattr(existing_item, "content_hash", "") or "").strip()
                        or item.content_hash
                    ),
                )
            )

        if metadata_rows:
            session.rollback()
            with session.begin():
                metadata_written = repository.upsert_datasheet_metadata(metadata_rows, commit=False)
                metadata_by_url = {
                    normalize_datasheet_url(item.datasheet_url): item
                    for item in metadata_rows
                    if normalize_datasheet_url(item.datasheet_url)
                }
                for normalized_url, item in metadata_by_url.items():
                    supports_item_normalized_specs = supports_normalized_specs(item.product_type)
                    for row in structured_rows_by_url.get(normalized_url, []):
                        if row.product_type != item.product_type:
                            row.product_type = item.product_type
                            structured_rows_synced += 1
                    for row in normalized_rows_by_url.get(normalized_url, []):
                        if not supports_item_normalized_specs:
                            session.delete(row)
                            continue
                        if row.product_type != item.product_type:
                            row.product_type = item.product_type
                            normalized_rows_synced += 1
                    for row in vector_rows_by_url.get(normalized_url, []):
                        row_changed = False
                        if item.product_type and row.product_type != item.product_type:
                            row.product_type = item.product_type
                            row_changed = True
                        if item.supplier and row.supplier != item.supplier:
                            row.supplier = item.supplier
                            row_changed = True
                        if item.product_name and row.product_name != item.product_name:
                            row.product_name = item.product_name
                            row_changed = True
                        if row_changed:
                            vector_rows_synced += 1

    if audit_output_dir is not None:
        audit_record_count = len(audit_rows)
        audit_dir = Path(audit_output_dir)
        timestamp_suffix = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
        jsonl_file = audit_dir / f"datasheet_metadata_backfill_audit-{timestamp_suffix}.jsonl"
        csv_file = audit_dir / f"datasheet_metadata_backfill_audit-{timestamp_suffix}.csv"
        try:
            _write_jsonl_records(jsonl_file, audit_rows)
            _write_csv_records(
                csv_file,
                fieldnames=audit_fieldnames,
                rows=audit_rows,
            )
            audit_jsonl_path = str(jsonl_file.resolve())
            audit_csv_path = str(csv_file.resolve())
            if backfill_logger is not None:
                backfill_logger.info(
                    "datasheet_metadata_backfill_audit_written",
                    extra={
                        "event": "datasheet_metadata_backfill_audit_written",
                        "audit_record_count": audit_record_count,
                        "audit_jsonl_path": audit_jsonl_path,
                        "audit_csv_path": audit_csv_path,
                    },
                )
        except OSError as exc:
            audit_write_error = str(exc)
            if backfill_logger is not None:
                backfill_logger.warning(
                    "datasheet_metadata_backfill_audit_write_failed",
                    extra={
                        "event": "datasheet_metadata_backfill_audit_write_failed",
                        "audit_record_count": audit_record_count,
                        "audit_output_dir": str(audit_dir),
                        "error": audit_write_error,
                    },
                )

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": total_urls,
        "urls_with_raw_text": with_raw_text,
        "urls_without_raw_text": without_raw_text,
        "metadata_written": metadata_written,
        "reclassified_urls": reclassified_urls,
        "vector_rows_synced": vector_rows_synced,
        "structured_rows_synced": structured_rows_synced,
        "normalized_rows_synced": normalized_rows_synced,
        "ollama_candidate_urls": ollama_candidate_urls,
        "ollama_requests": ollama_requests,
        "ollama_applied": ollama_applied,
        "ollama_failures": ollama_failures,
        "audit_record_count": audit_record_count,
        "audit_jsonl_path": audit_jsonl_path,
        "audit_csv_path": audit_csv_path,
        "audit_write_error": audit_write_error,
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
    from src.services.datasheet_structured_specs_ollama import (
        build_ollama_datasheet_structured_specs_extractor,
        extract_structured_datasheet_specs_with_fallback,
    )
    from src.services.datasheet_structured_specs_deepseek import (
        build_deepseek_cli_datasheet_structured_specs_extractor,
        extract_structured_datasheet_specs_with_deepseek_fallback,
    )
    from src.services.datasheet_structured_specs import (
        build_structured_specs_content_hash,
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
    ollama_candidate_urls = 0
    ollama_requests = 0
    ollama_applied = 0
    ollama_failures = 0
    deepseek_candidate_urls = 0
    deepseek_requests = 0
    deepseek_applied = 0
    deepseek_failures = 0
    structured_written = 0
    empty_specs = 0
    progress_log_interval = 25
    deepseek_extractor = build_deepseek_cli_datasheet_structured_specs_extractor(
        settings=settings,
        logger=backfill_logger,
    )
    ollama_extractor = build_ollama_datasheet_structured_specs_extractor(
        settings=settings,
        logger=backfill_logger,
    )
    extraction_profile = (
        deepseek_extractor.content_hash_profile
        if deepseek_extractor is not None
        else (
            ollama_extractor.content_hash_profile
            if ollama_extractor is not None
            else "rule"
        )
    )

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

        session.rollback()
        with session.begin():
            buffer: list[DatasheetStructuredSpecInsertData] = []
            for item in metadata_items:
                normalized_url = repository._normalize_datasheet_url(item.datasheet_url)
                if not normalized_url:
                    continue
                raw_text = raw_text_map.get(normalized_url, "")
                if not raw_text:
                    skipped_missing_raw_text += 1
                    continue

                content_hash = build_structured_specs_content_hash(
                    raw_text,
                    extraction_profile=extraction_profile,
                )
                if existing_hashes.get(normalized_url) == content_hash:
                    skipped_unchanged += 1
                    processed_urls += 1
                    continue

                if deepseek_extractor is not None:
                    outcome = extract_structured_datasheet_specs_with_deepseek_fallback(
                        raw_text,
                        deepseek_extractor=deepseek_extractor,
                    )
                    if outcome.deepseek_attempted:
                        deepseek_candidate_urls += 1
                        deepseek_requests += 1
                    if outcome.deepseek_applied:
                        deepseek_applied += 1
                    if outcome.deepseek_error:
                        deepseek_failures += 1
                        if backfill_logger is not None:
                            backfill_logger.warning(
                                "datasheet_structured_specs_deepseek_cli_extraction_failed",
                                extra={
                                    "event": "datasheet_structured_specs_deepseek_cli_extraction_failed",
                                    "datasheet_url": item.datasheet_url,
                                    "product_name": getattr(item, "product_name", None),
                                    "product_type": item.product_type,
                                    "error": outcome.deepseek_error,
                                },
                            )
                else:
                    outcome = extract_structured_datasheet_specs_with_fallback(
                        raw_text,
                        ollama_extractor=ollama_extractor,
                    )
                    if outcome.ollama_attempted:
                        ollama_candidate_urls += 1
                        ollama_requests += 1
                    if outcome.ollama_applied:
                        ollama_applied += 1
                    if outcome.ollama_error:
                        ollama_failures += 1
                        if backfill_logger is not None:
                            backfill_logger.warning(
                                "datasheet_structured_specs_ollama_extraction_failed",
                                extra={
                                    "event": "datasheet_structured_specs_ollama_extraction_failed",
                                    "datasheet_url": item.datasheet_url,
                                    "product_name": getattr(item, "product_name", None),
                                    "product_type": item.product_type,
                                    "error": outcome.ollama_error,
                                },
                            )
                specs = list(outcome.entries)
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
                    structured_written += repository.upsert_datasheet_structured_specs(buffer, commit=False)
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
                            "ollama_candidate_urls": ollama_candidate_urls,
                            "ollama_requests": ollama_requests,
                            "ollama_applied": ollama_applied,
                            "ollama_failures": ollama_failures,
                            "deepseek_candidate_urls": deepseek_candidate_urls,
                            "deepseek_requests": deepseek_requests,
                            "deepseek_applied": deepseek_applied,
                            "deepseek_failures": deepseek_failures,
                            "empty_specs": empty_specs,
                            "structured_written": structured_written,
                            "urls_per_second": rate,
                            "elapsed_seconds": round(elapsed, 2),
                        },
                    )

            if buffer:
                structured_written += repository.upsert_datasheet_structured_specs(buffer, commit=False)

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": total_urls,
        "processed_urls": processed_urls,
        "skipped_missing_raw_text": skipped_missing_raw_text,
        "skipped_unchanged": skipped_unchanged,
        "ollama_candidate_urls": ollama_candidate_urls,
        "ollama_requests": ollama_requests,
        "ollama_applied": ollama_applied,
        "ollama_failures": ollama_failures,
        "deepseek_candidate_urls": deepseek_candidate_urls,
        "deepseek_requests": deepseek_requests,
        "deepseek_applied": deepseek_applied,
        "deepseek_failures": deepseek_failures,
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
    from src.db.models import DatasheetNormalizedSpec
    from src.db.repository import DatasheetNormalizedSpecInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.datasheet_normalized_specs import (
        blocks_normalized_specs,
        build_normalized_specs_content_hash,
        extract_normalized_structured_specs,
        serialize_normalized_datasheet_specs,
        supports_normalized_specs,
    )
    from sqlalchemy import select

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
    skipped_composite_subtype = 0
    normalized_written = 0
    empty_normalized = 0
    stale_deleted = 0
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

        session.rollback()
        with session.begin():
            buffer: list[DatasheetNormalizedSpecInsertData] = []
            for item in metadata_items:
                normalized_url = repository._normalize_datasheet_url(item.datasheet_url)
                if not normalized_url:
                    continue
                product_subtype = getattr(item, "product_subtype", None)

                if not supports_normalized_specs(item.product_type):
                    skipped_missing_schema += 1
                    existing_row = session.execute(
                        select(DatasheetNormalizedSpec).where(DatasheetNormalizedSpec.normalized_url == normalized_url)
                    ).scalar_one_or_none()
                    if existing_row is not None:
                        session.delete(existing_row)
                        stale_deleted += 1
                        existing_hashes.pop(normalized_url, None)
                    continue
                candidate_urls += 1

                structured_specs = structured_spec_map.get(normalized_url, [])
                if not structured_specs:
                    skipped_missing_structured += 1
                    continue

                content_hash = build_normalized_specs_content_hash(
                    product_type=item.product_type,
                    product_subtype=product_subtype,
                    structured_specs=structured_specs,
                )
                if existing_hashes.get(normalized_url) == content_hash:
                    skipped_unchanged += 1
                    processed_urls += 1
                    continue

                if blocks_normalized_specs(
                    product_type=item.product_type,
                    product_subtype=product_subtype,
                ):
                    skipped_composite_subtype += 1
                    processed_urls += 1
                    existing_row = session.execute(
                        select(DatasheetNormalizedSpec).where(DatasheetNormalizedSpec.normalized_url == normalized_url)
                    ).scalar_one_or_none()
                    if existing_row is not None:
                        session.delete(existing_row)
                        stale_deleted += 1
                        existing_hashes.pop(normalized_url, None)
                    continue

                normalized_specs = extract_normalized_structured_specs(
                    product_type=item.product_type,
                    product_subtype=product_subtype,
                    structured_specs=structured_specs,
                )
                processed_urls += 1
                if not normalized_specs:
                    empty_normalized += 1
                    existing_row = session.execute(
                        select(DatasheetNormalizedSpec).where(DatasheetNormalizedSpec.normalized_url == normalized_url)
                    ).scalar_one_or_none()
                    if existing_row is not None:
                        session.delete(existing_row)
                        stale_deleted += 1
                        existing_hashes.pop(normalized_url, None)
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
                    normalized_written += repository.upsert_datasheet_normalized_specs(buffer, commit=False)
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
                            "skipped_composite_subtype": skipped_composite_subtype,
                            "empty_normalized": empty_normalized,
                            "normalized_written": normalized_written,
                            "stale_deleted": stale_deleted,
                            "urls_per_second": rate,
                            "elapsed_seconds": round(elapsed, 2),
                        },
                    )
                    last_logged_processed = processed_urls
                    last_logged_elapsed = elapsed

            if buffer:
                normalized_written += repository.upsert_datasheet_normalized_specs(buffer, commit=False)

    elapsed_seconds = round(time.perf_counter() - started_at, 2)
    result = {
        "total_urls": total_urls,
        "candidate_urls": candidate_urls,
        "processed_urls": processed_urls,
        "skipped_missing_schema": skipped_missing_schema,
        "skipped_missing_structured": skipped_missing_structured,
        "skipped_unchanged": skipped_unchanged,
        "skipped_composite_subtype": skipped_composite_subtype,
        "empty_normalized": empty_normalized,
        "normalized_written": normalized_written,
        "stale_deleted": stale_deleted,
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
        rows = session.execute(
            select(
                TbmtHardware.ma_tbmt,
                TbmtHardware.technical_spec_text,
                TbmtHardware.product_type,
            ).order_by(TbmtHardware.id.asc())
        ).all()
        total_records = len(rows)

        if backfill_logger is not None:
            backfill_logger.info(
                "tbmt_normalized_specs_backfill_started",
                extra={
                    "event": "tbmt_normalized_specs_backfill_started",
                    "total_records": total_records,
                },
            )

        session.rollback()
        with session.begin():
            for ma_tbmt, technical_spec_text_value, fallback_product_type_value in rows:
                technical_spec_text = str(technical_spec_text_value or "").strip()
                fallback_product_type = str(fallback_product_type_value or "").strip()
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
                            ma_tbmt=ma_tbmt,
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
                    ma_tbmt=ma_tbmt,
                    items=block_items,
                    commit=False,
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
