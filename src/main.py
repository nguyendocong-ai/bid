from __future__ import annotations

import argparse
import asyncio
import json


def _parse_filter_values(raw: str | None) -> tuple[str, ...] | None:
    if raw is None:
        return None
    parts = tuple(part.strip() for part in raw.split(",") if part.strip())
    return parts or None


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
        supplier_site_search_enabled=False,
        supplier_site_search_min_action_delay_ms=settings.min_action_delay_ms,
        supplier_site_search_max_action_delay_ms=settings.max_action_delay_ms,
        supplier_site_search_locale=settings.locale,
        supplier_site_search_timezone_id=settings.timezone_id,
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
            for block in blocks:
                query_embedding = vector_indexer.embed_text(block.text)
                matches = repository.search_product_vector_matches(
                    query_embedding=query_embedding,
                    product_type=block.product_type,
                    min_score=retrieval_min_score,
                    top_k=retrieval_top_k,
                )
                matched = matches[0] if matches else None
                retrieved_matches.append(
                    DeviceMatch(
                        index=block.index,
                        label=block.label,
                        product_type=block.product_type,
                        matched_product_name=matched.product_name if matched is not None else None,
                        datasheet_url=TbmtPipeline._format_ranked_datasheet_urls(
                            matches=matches,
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
    parser.add_argument("--host", help="API bind host (default from env)", default=None)
    parser.add_argument("--port", type=int, help="API bind port (default from env)", default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    from src.config import Settings
    from src.services.logging_service import setup_logger

    settings = Settings.from_env()
    logger = setup_logger(settings.log_level, settings.log_format)
    catalog_product_types = _parse_filter_values(args.catalog_product_type)
    catalog_suppliers = _parse_filter_values(args.catalog_supplier)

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
