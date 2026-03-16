from __future__ import annotations

import argparse
import asyncio
import json
import os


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


def backfill_product_types(logger=None) -> dict:
    from sqlalchemy import select

    from src.ai.device_matcher import DeviceMatch, TbmtDeviceMatcher
    from src.ai.product_matcher import ProductMatcher
    from src.ai.spec_extractor import TechnicalSpecExtractor
    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.models import TbmtHardware
    from src.db.repository import TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.pipeline import TbmtPipeline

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
    retrieval_top_k = max(1, int(settings.vector_retrieval_top_k))
    retrieval_min_score = float(settings.vector_retrieval_min_score)
    quality_min_score = float(settings.vector_url_quality_min_score)
    quality_weight = float(settings.vector_url_quality_weight)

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
                    "retrieval_top_k": retrieval_top_k,
                    "retrieval_min_score": retrieval_min_score,
                },
            )
        for row in rows:
            technical_spec_text = (row.technical_spec_text or "").strip()
            if not technical_spec_text:
                continue
            fallback = spec_extractor.extract(technical_spec_text).product_type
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
            has_changes = False
            if row.product_type != product_type_summary:
                row.product_type = product_type_summary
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
                query_text = TbmtPipeline.build_vector_query_text(
                    block_label=block.label,
                    block_text=block.text,
                    product_type=block.product_type,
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
                    technical_spec_text=block.text,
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
    from pathlib import Path

    from src.ai.product_matcher import ProductMatcher, SUPPLIER_HINTS_BY_PRODUCT_TYPE
    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.files.downloader import FileDownloadError, FileDownloader
    from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError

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
        if len(normalized) > 12000:
            return normalized[:12000]
        return normalized

    pair_total = 0
    pair_with_urls = 0
    candidate_urls_total = 0
    skipped_known_urls = 0
    skipped_extract_failed = 0
    datasheet_found_urls = 0
    vector_rows_upserted = 0
    product_type_filter_set = {
        value.strip().lower() for value in (product_types_filter or ()) if value.strip()
    }
    supplier_filter_set = {
        value.strip().lower() for value in (suppliers_filter or ()) if value.strip()
    }

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        rows: list[ProductVectorInsertData] = []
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
                datasheet_urls = product_matcher.search_datasheets_by_product_type(
                    product_type=product_type,
                    supplier_hints=(supplier,),
                    excluded_urls=known_datasheet_urls,
                    max_results=max_datasheets_per_pair,
                )
                if not datasheet_urls:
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
                for datasheet_url in datasheet_urls:
                    normalized_url = (datasheet_url or "").strip().rstrip("/").lower()
                    if not normalized_url or normalized_url in known_datasheet_urls:
                        skipped_known_urls += 1
                        continue
                    datasheet_text = extract_datasheet_text(datasheet_url)
                    if not datasheet_text:
                        skipped_extract_failed += 1
                        continue
                    datasheet_found_urls += 1
                    profile = product_matcher.build_product_profile(
                        product_type=product_type,
                        matched_product_name=None,
                        datasheet_url=datasheet_url,
                        datasheet_text=datasheet_text,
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
                    known_datasheet_urls.add(normalized_url)

        if rows:
            vector_rows_upserted = repository.upsert_product_vectors(rows)

    engine.dispose()
    result = {
        "total_pairs": pair_total,
        "pairs_with_candidate_urls": pair_with_urls,
        "candidate_datasheet_urls": candidate_urls_total,
        "skipped_known_urls": skipped_known_urls,
        "skipped_extract_failed": skipped_extract_failed,
        "datasheet_found_urls": datasheet_found_urls,
        "vector_rows_upserted": vector_rows_upserted,
    }
    if catalog_logger is not None:
        catalog_logger.info(
            "catalog_build_completed",
            extra={"event": "catalog_build_completed", **result},
        )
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
) -> dict:
    from sqlalchemy import delete

    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.models import ProductVectorIndex
    from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.icecat_catalog import crawl_open_icecat_catalog

    settings = Settings.from_env()
    icecat_logger = logger
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    vector_indexer = SimpleVectorIndexer(dimensions=settings.vector_embedding_dimensions)

    crawl_result = crawl_open_icecat_catalog(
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
    )
    raw_items = list(crawl_result.pop("items", []))
    items = _dedupe_icecat_items(raw_items)
    items.sort(key=lambda item: (item.product_type, item.product_id, item.datasheet_url))

    vector_rows_upserted = 0
    rows_deleted_before_rebuild = 0
    with session_factory() as session:
        delete_result = session.execute(
            delete(ProductVectorIndex).where(ProductVectorIndex.ma_tbmt == "ICECAT-CATALOG")
        )
        rows_deleted_before_rebuild = int(delete_result.rowcount or 0)
        session.commit()
        repository = TbmtHardwareRepository(session)
        rows: list[ProductVectorInsertData] = []
        for index, item in enumerate(items, start=1):
            supplier = (item.brand or "").strip() or None
            category = (item.category or "").strip()
            label_tail = supplier or "Icecat"
            if category:
                label_tail = f"{label_tail} | {category}"
            document = vector_indexer.build_document(
                ma_tbmt="ICECAT-CATALOG",
                device_index=index,
                device_label=f"{item.product_type} | {label_tail}",
                product_type=item.product_type,
                supplier=supplier,
                product_name=item.product_name,
                datasheet_url=item.datasheet_url,
                product_profile_text=item.spec_text,
            )
            rows.append(
                ProductVectorInsertData(
                    vector_key=document.vector_key,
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
        **crawl_result,
        "items_before_dedup": len(raw_items),
        "items_indexed": len(items),
        "rows_deleted_before_rebuild": rows_deleted_before_rebuild,
        "vector_rows_upserted": vector_rows_upserted,
    }
    if icecat_logger is not None:
        icecat_logger.info(
            "icecat_catalog_build_completed",
            extra={"event": "icecat_catalog_build_completed", **result},
        )
    return result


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

    settings = Settings.from_env()
    settings.download_dir.mkdir(parents=True, exist_ok=True)
    run_logger = logger if logger is not None else setup_logger(settings.log_level, settings.log_format)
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

    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        runtime = PipelineRuntime(settings=settings, repository=repository, logger=run_logger)
        pipeline = TbmtPipeline(runtime=runtime)
        metrics = await pipeline.run(keyword=keyword)
        output = metrics.to_dict()
        if catalog_result is not None:
            output["catalog"] = catalog_result
        return output


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="TBMT hardware crawler")
    parser.add_argument("--keyword", help="Override search keyword", default=None)
    parser.add_argument("--serve", action="store_true", help="Run API + UI server")
    parser.add_argument(
        "--backfill-product-types",
        action="store_true",
        help="Recompute product_type and suppliers summary for existing records in DB",
    )
    parser.add_argument(
        "--build-datasheet-catalog",
        action="store_true",
        help="Crawl datasheet by product_type + supplier and index extracted specs into vector DB",
    )
    parser.add_argument(
        "--build-icecat-catalog",
        action="store_true",
        help="Crawl Open Icecat product specs and index extracted profiles into vector DB",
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
    parser.add_argument("--host", help="API bind host (default from env)", default=None)
    parser.add_argument("--port", type=int, help="API bind port (default from env)", default=None)
    return parser.parse_args()


def main() -> None:
    from src.config import Settings
    from src.services.logging_service import setup_logger

    settings = Settings.from_env()
    args = parse_args()
    logger = setup_logger(settings.log_level, settings.log_format)
    catalog_product_types = _parse_filter_values(args.catalog_product_type)
    catalog_suppliers = _parse_filter_values(args.catalog_supplier)
    icecat_category_keywords = _parse_filter_values(args.icecat_category_keyword)
    xnk_crawl_result: dict | None = None

    if args.backfill_product_types:
        result = backfill_product_types(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.build_datasheet_catalog:
        result = build_datasheet_catalog(
            logger=logger,
            product_types_filter=catalog_product_types,
            suppliers_filter=catalog_suppliers,
        )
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
        )
        print(json.dumps(result, ensure_ascii=True))
        return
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

    if args.serve:
        from src.web.server import run_web_server

        run_web_server(settings=settings, logger=logger, host=args.host, port=args.port)
        return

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
    main()
