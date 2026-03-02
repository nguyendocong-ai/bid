from __future__ import annotations

import argparse
import asyncio
import json


def backfill_product_types() -> dict:
    import logging
    from pathlib import Path

    from sqlalchemy import select

    from src.ai.device_matcher import DeviceMatch, TbmtDeviceMatcher
    from src.ai.product_matcher import ProductMatcher
    from src.ai.spec_extractor import TechnicalSpecExtractor
    from src.ai.vector_index import SimpleVectorIndexer
    from src.config import Settings
    from src.db.models import TbmtHardware
    from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.files.downloader import FileDownloadError, FileDownloader
    from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError

    settings = Settings.from_env()
    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    spec_extractor = TechnicalSpecExtractor()
    product_matcher = ProductMatcher(
        enable_web_search=settings.web_search_enabled,
        supplier_site_search_enabled=settings.supplier_site_search_enabled,
        supplier_site_search_headless=settings.headless,
        supplier_site_search_timeout_ms=settings.timeout_ms,
        supplier_site_search_max_result_links=settings.supplier_site_max_result_links,
        search_providers=settings.web_search_providers,
        search_result_limit=settings.web_search_result_limit,
    )
    device_matcher = TbmtDeviceMatcher(
        spec_extractor=spec_extractor,
        product_matcher=product_matcher,
    )
    vector_indexer = SimpleVectorIndexer(dimensions=settings.vector_embedding_dimensions)
    backfill_logger = logging.getLogger("tbmt.backfill")
    datasheet_downloader = FileDownloader(
        target_dir=settings.download_dir,
        max_file_size_bytes=settings.max_attachment_size_bytes,
        timeout_seconds=max(5, settings.timeout_ms // 1000),
        logger=backfill_logger,
    )
    datasheet_extractor = DocumentTextExtractor(logger=backfill_logger, enable_ocr_fallback=True)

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

    def is_retrieval_product_type_match(expected_product_type: str | None, matched_product_type: str | None) -> bool:
        expected = " ".join((expected_product_type or "").split()).strip().lower()
        matched = " ".join((matched_product_type or "").split()).strip().lower()
        return bool(expected and matched and expected == matched)

    total = 0
    updated = 0
    vector_rows_upserted = 0

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        rows = session.execute(select(TbmtHardware).order_by(TbmtHardware.id.asc())).scalars().all()
        total = len(rows)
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
            suppliers = TbmtDeviceMatcher.format_suppliers_by_product_type(
                [block.product_type for block in blocks]
            )
            has_changes = False
            if row.product_type != product_type_summary:
                row.product_type = product_type_summary
                has_changes = True
            if row.suppliers != suppliers:
                row.suppliers = suppliers
                has_changes = True
            unique_product_types: list[str] = []
            seen_types: set[str] = set()
            for block in blocks:
                product_type = (block.product_type or "").strip()
                if not product_type or product_type in seen_types:
                    continue
                seen_types.add(product_type)
                unique_product_types.append(product_type)

            if not settings.vector_index_enabled:
                if has_changes:
                    updated += 1
                continue

            row_vector_rows: list[ProductVectorInsertData] = []
            for index, product_type in enumerate(unique_product_types, start=1):
                supplier_hints = product_matcher.supplier_hints_for_product_type(product_type)
                datasheet_url = product_matcher.search_datasheet_by_product_type(
                    product_type=product_type,
                    supplier_hints=supplier_hints,
                )
                if not datasheet_url:
                    continue
                datasheet_text = extract_datasheet_text(datasheet_url)
                if not datasheet_text:
                    continue
                profile = product_matcher.build_product_profile(
                    product_type=product_type,
                    matched_product_name=None,
                    datasheet_url=datasheet_url,
                    datasheet_text=datasheet_text,
                    supplier_hints=supplier_hints,
                )
                document = vector_indexer.build_document(
                    ma_tbmt=row.ma_tbmt,
                    device_index=index,
                    device_label=product_type,
                    product_type=profile.product_type,
                    supplier=profile.supplier,
                    product_name=profile.product_name,
                    datasheet_url=profile.datasheet_url,
                    product_profile_text=profile.summary_text,
                )
                row_vector_rows.append(
                    ProductVectorInsertData(
                        vector_key=document.vector_key,
                        ma_tbmt=row.ma_tbmt,
                        device_index=document.device_index,
                        product_type=document.product_type,
                        supplier=document.supplier,
                        product_name=document.product_name,
                        datasheet_url=document.datasheet_url,
                        content=document.content,
                        embedding=document.embedding_json,
                    )
                )
            if row_vector_rows:
                vector_rows_upserted += repository.upsert_product_vectors(row_vector_rows)

            retrieved_matches: list[DeviceMatch] = []
            for block in blocks:
                query_embedding = vector_indexer.embed_text(block.text)
                matched = repository.find_best_product_vector_match(
                    query_embedding=query_embedding,
                    product_type=block.product_type,
                    min_score=0.12,
                    fallback_without_product_type=True,
                )
                if matched is not None and not is_retrieval_product_type_match(
                    expected_product_type=block.product_type,
                    matched_product_type=matched.product_type,
                ):
                    matched = None
                retrieved_matches.append(
                    DeviceMatch(
                        index=block.index,
                        label=block.label,
                        product_type=block.product_type,
                        matched_product_name=matched.product_name if matched is not None else None,
                        datasheet_url=matched.datasheet_url if matched is not None else None,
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
    return {
        "total_records": total,
        "updated_records": updated,
        "vector_rows_upserted": vector_rows_upserted,
    }


async def run_once(keyword: str | None = None) -> dict:
    from src.config import Settings
    from src.db.repository import TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db
    from src.services.logging_service import setup_logger
    from src.services.pipeline import PipelineRuntime, TbmtPipeline

    settings = Settings.from_env()
    settings.download_dir.mkdir(parents=True, exist_ok=True)
    logger = setup_logger(settings.log_level, settings.log_format)

    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repository = TbmtHardwareRepository(session)
        runtime = PipelineRuntime(settings=settings, repository=repository, logger=logger)
        pipeline = TbmtPipeline(runtime=runtime)
        metrics = await pipeline.run(keyword=keyword)
        return metrics.to_dict()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="TBMT hardware crawler")
    parser.add_argument("--keyword", help="Override search keyword", default=None)
    parser.add_argument("--serve", action="store_true", help="Run API + UI server")
    parser.add_argument(
        "--backfill-product-types",
        action="store_true",
        help="Recompute product_type and suppliers summary for existing records in DB",
    )
    parser.add_argument("--host", help="API bind host (default from env)", default=None)
    parser.add_argument("--port", type=int, help="API bind port (default from env)", default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.backfill_product_types:
        result = backfill_product_types()
        print(json.dumps(result, ensure_ascii=True))
        return

    if args.serve:
        from src.config import Settings
        from src.services.logging_service import setup_logger
        from src.web.server import run_web_server

        settings = Settings.from_env()
        logger = setup_logger(settings.log_level, settings.log_format)
        run_web_server(settings=settings, logger=logger, host=args.host, port=args.port)
        return

    metrics = asyncio.run(run_once(keyword=args.keyword))
    print(json.dumps(metrics, ensure_ascii=True))


if __name__ == "__main__":
    main()
