from __future__ import annotations

import hashlib
import time
from pathlib import Path

from src.use_cases.workflows import _append_url_cache_file, _load_url_cache_file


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
    from src.services.datasheet_metadata import infer_datasheet_metadata_enrichment
    from src.services.datasheet_normalized_specs import (
        build_normalized_specs_content_hash,
        extract_normalized_structured_specs,
        serialize_normalized_datasheet_specs,
        supports_normalized_specs,
    )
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
    vector_indexer = SimpleVectorIndexer.from_settings(settings)
    datasheet_downloader = FileDownloader(
        target_dir=settings.download_dir,
        max_file_size_bytes=settings.max_attachment_size_bytes,
        timeout_seconds=max(5, settings.timeout_ms // 1000),
        logger=catalog_logger,
    )
    datasheet_extractor = DocumentTextExtractor(logger=catalog_logger, enable_ocr_fallback=True)
    structured_specs_ollama_extractor = build_ollama_datasheet_structured_specs_extractor(
        settings=settings,
        logger=catalog_logger,
    )
    structured_specs_deepseek_extractor = build_deepseek_cli_datasheet_structured_specs_extractor(
        settings=settings,
        logger=catalog_logger,
    )
    structured_specs_hash_profile = (
        structured_specs_deepseek_extractor.content_hash_profile
        if structured_specs_deepseek_extractor is not None
        else (
            structured_specs_ollama_extractor.content_hash_profile
            if structured_specs_ollama_extractor is not None
            else "rule"
        )
    )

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
                    metadata_enrichment = infer_datasheet_metadata_enrichment(
                        product_type=profile.product_type,
                        product_name=profile.product_name,
                        datasheet_content=datasheet_text,
                    )
                    metadata_rows.append(
                        DatasheetMetadataInsertData(
                            datasheet_url=profile.datasheet_url or datasheet_url,
                            product_type=profile.product_type,
                            product_subtype=metadata_enrichment.product_subtype,
                            supplier=profile.supplier or supplier,
                            product_name=profile.product_name,
                            model_hint=profile.model_hint,
                            capabilities=metadata_enrichment.capabilities,
                            secondary_product_types=metadata_enrichment.secondary_product_types,
                            source_kind="vendor_catalog",
                            content_hash=hashlib.sha256(datasheet_text.encode("utf-8")).hexdigest(),
                        )
                    )
                    if structured_specs_deepseek_extractor is not None:
                        structured_outcome = extract_structured_datasheet_specs_with_deepseek_fallback(
                            datasheet_text,
                            deepseek_extractor=structured_specs_deepseek_extractor,
                        )
                        if structured_outcome.deepseek_error and catalog_logger is not None:
                            catalog_logger.warning(
                                "datasheet_structured_specs_deepseek_cli_extraction_failed",
                                extra={
                                    "event": "datasheet_structured_specs_deepseek_cli_extraction_failed",
                                    "datasheet_url": profile.datasheet_url or datasheet_url,
                                    "product_name": profile.product_name,
                                    "product_type": profile.product_type,
                                    "error": structured_outcome.deepseek_error,
                                },
                            )
                    else:
                        structured_outcome = extract_structured_datasheet_specs_with_fallback(
                            datasheet_text,
                            ollama_extractor=structured_specs_ollama_extractor,
                        )
                        if structured_outcome.ollama_error and catalog_logger is not None:
                            catalog_logger.warning(
                                "datasheet_structured_specs_ollama_extraction_failed",
                                extra={
                                    "event": "datasheet_structured_specs_ollama_extraction_failed",
                                    "datasheet_url": profile.datasheet_url or datasheet_url,
                                    "product_name": profile.product_name,
                                    "product_type": profile.product_type,
                                    "error": structured_outcome.ollama_error,
                                },
                            )
                    structured_specs = list(structured_outcome.entries)
                    if structured_specs:
                        structured_spec_dicts = [entry.to_dict() for entry in structured_specs]
                        structured_spec_rows.append(
                            DatasheetStructuredSpecInsertData(
                                datasheet_url=profile.datasheet_url or datasheet_url,
                                product_type=profile.product_type,
                                entry_count=len(structured_specs),
                                specs_json=serialize_structured_datasheet_specs(structured_specs),
                                source_kind="vendor_catalog",
                                content_hash=build_structured_specs_content_hash(
                                    datasheet_text,
                                    extraction_profile=structured_specs_hash_profile,
                                ),
                            )
                        )
                        if supports_normalized_specs(profile.product_type):
                            normalized_specs = extract_normalized_structured_specs(
                                product_type=profile.product_type,
                                product_subtype=metadata_enrichment.product_subtype,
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
                                            product_subtype=metadata_enrichment.product_subtype,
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
        session.rollback()
        with session.begin():
            if rows:
                vector_rows_upserted = repository.upsert_product_vectors(rows, commit=False)
            if raw_text_rows:
                repository.upsert_datasheet_text_cache(raw_text_rows, commit=False)
            if metadata_rows:
                repository.upsert_datasheet_metadata(metadata_rows, commit=False)
            if structured_spec_rows:
                repository.upsert_datasheet_structured_specs(structured_spec_rows, commit=False)
            if normalized_spec_rows:
                repository.upsert_datasheet_normalized_specs(normalized_spec_rows, commit=False)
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
