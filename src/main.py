from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys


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
        "--reindex-product-vectors",
        action="store_true",
        help="Recompute embeddings for existing product_vector_index rows using current vector embedding settings",
    )
    parser.add_argument(
        "--sync-qdrant-vectors",
        action="store_true",
        help="Sync existing product_vector_index rows from SQLite into the configured Qdrant collection",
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
        "--backfill-datasheet-metadata-audit",
        action="store_true",
        help="Write datasheet metadata reclassification decisions to JSONL and CSV audit files",
    )
    parser.add_argument(
        "--backfill-datasheet-metadata-audit-dir",
        default=_env_str("TBMT_DATASHEET_METADATA_AUDIT_DIR", "./tmp/audit"),
        help="Directory for datasheet metadata audit exports (env: TBMT_DATASHEET_METADATA_AUDIT_DIR)",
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
        "--apply-requirement-parser-labels",
        action="store_true",
        help="Load parser classification labels from a JSON file and persist them into requirement search audit",
    )
    parser.add_argument(
        "--parser-labels-input",
        default=None,
        help="Path to parser label JSON file used with --apply-requirement-parser-labels",
    )
    parser.add_argument(
        "--report-requirement-parser-metrics",
        action="store_true",
        help="Report parser precision metrics from requirement search audit",
    )
    parser.add_argument(
        "--requirement-request-id",
        default=None,
        help="Optional request_id scope for requirement parser labels or metrics report",
    )
    parser.add_argument(
        "--requirement-block-index",
        type=int,
        default=None,
        help="Optional default block index when applying parser labels from JSON",
    )
    parser.add_argument(
        "--parser-report-top-fields",
        type=int,
        default=10,
        help="Maximum number of parser fields to include in the metrics report",
    )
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
    parser.add_argument(
        "--build-local-catalog",
        action="store_true",
        help="Build product catalog from local files in a directory",
    )
    parser.add_argument(
        "--local-catalog-dir",
        default=None,
        help="Directory path containing PDF datasheets for local catalog build",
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
    logger = setup_logger(
        settings.log_level,
        settings.log_format,
        log_file=settings.log_file,
        file_max_bytes=settings.log_file_max_bytes,
        file_backup_count=settings.log_file_backup_count,
    )
    catalog_product_types = _parse_filter_values(args.catalog_product_type)
    catalog_suppliers = _parse_filter_values(args.catalog_supplier)
    icecat_category_keywords = _parse_filter_values(args.icecat_category_keyword)
    xnk_crawl_result: dict | None = None

    # Nhóm backfill cho dữ liệu TBMT đã có.
    if args.backfill_product_types or args.backfill_derived_fields:
        from src.use_cases.workflows import backfill_derived_fields

        result = backfill_derived_fields(
            logger=logger,
            only_outdated=bool(args.backfill_derived_fields and not args.backfill_product_types),
        )
        print(json.dumps(result, ensure_ascii=True))
        return

    # Build catalog datasheet nội bộ theo product_type + supplier.
    if args.build_datasheet_catalog:
        from src.use_cases.datasheet_catalog import build_datasheet_catalog

        result = build_datasheet_catalog(
            logger=logger,
            product_types_filter=catalog_product_types,
            suppliers_filter=catalog_suppliers,
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.build_local_catalog:
        if not args.local_catalog_dir:
            raise SystemExit("--local-catalog-dir is required with --build-local-catalog")
        from src.use_cases.local_catalog import build_local_catalog

        result = build_local_catalog(
            directory_path=args.local_catalog_dir,
            logger=logger,
            incremental_mode=args.icecat_incremental_mode,  # Reuse icecat flag for consistency
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.reindex_product_vectors:
        from src.use_cases.workflows import reindex_product_vectors

        result = reindex_product_vectors(
            logger=logger,
            product_types_filter=catalog_product_types,
            suppliers_filter=catalog_suppliers,
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.sync_qdrant_vectors:
        from src.use_cases.workflows import sync_qdrant_product_vectors

        result = sync_qdrant_product_vectors(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return

    # Nhóm backfill dữ liệu datasheet để UI/retrieval tái sử dụng:
    # raw text cache -> metadata -> structured specs.
    if args.backfill_datasheet_text_cache:
        from src.use_cases.workflows import backfill_datasheet_text_cache

        result = backfill_datasheet_text_cache(
            logger=logger,
            batch_count=args.datasheet_text_cache_batch_count,
            batch_index=args.datasheet_text_cache_batch_index,
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_text_cache_parallel:
        from src.use_cases.workflows import backfill_datasheet_text_cache_parallel

        result = backfill_datasheet_text_cache_parallel(
            logger=logger,
            batch_count=args.datasheet_text_cache_batch_count or 4,
            parallel_workers=args.datasheet_text_cache_parallel_workers,
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_metadata:
        from src.use_cases.workflows import backfill_datasheet_metadata

        result = backfill_datasheet_metadata(
            logger=logger,
            audit_output_dir=(
                args.backfill_datasheet_metadata_audit_dir
                if args.backfill_datasheet_metadata_audit
                else None
            ),
        )
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_structured_specs:
        from src.use_cases.workflows import backfill_datasheet_structured_specs

        result = backfill_datasheet_structured_specs(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_datasheet_normalized_specs:
        from src.use_cases.workflows import backfill_datasheet_normalized_specs

        result = backfill_datasheet_normalized_specs(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return
    if args.backfill_tbmt_normalized_specs:
        from src.use_cases.workflows import backfill_tbmt_normalized_specs

        result = backfill_tbmt_normalized_specs(logger=logger)
        print(json.dumps(result, ensure_ascii=True))
        return

    # Nhóm Icecat có thể chạy tách bước hoặc chạy full flow.
    if args.apply_requirement_parser_labels or args.report_requirement_parser_metrics:
        from src.use_cases.requirement_parser_audit import (
            apply_requirement_parser_labels,
            build_requirement_parser_metrics_report,
        )

        apply_result: dict | None = None
        if args.apply_requirement_parser_labels:
            if not args.parser_labels_input:
                raise SystemExit("--parser-labels-input is required with --apply-requirement-parser-labels")
            apply_result = apply_requirement_parser_labels(
                input_path=args.parser_labels_input,
                request_id=args.requirement_request_id,
                block_index=args.requirement_block_index,
            )
        if args.report_requirement_parser_metrics:
            report_result = build_requirement_parser_metrics_report(
                request_id=args.requirement_request_id,
                top_fields=args.parser_report_top_fields,
            )
            if apply_result is not None:
                print(json.dumps({"apply": apply_result, "report": report_result}, ensure_ascii=True))
            else:
                print(json.dumps(report_result, ensure_ascii=True))
            return
        print(json.dumps(apply_result or {}, ensure_ascii=True))
        return

    if args.crawl_icecat_raw:
        from src.use_cases.icecat_workflows import _crawl_icecat_raw_items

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
        from src.use_cases.icecat_workflows import _classify_icecat_catalog_items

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
        from src.use_cases.icecat_workflows import (
            _index_icecat_catalog_items,
            _load_icecat_items_for_index,
        )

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
        from src.use_cases.icecat_catalog import build_icecat_catalog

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
    from src.use_cases.pipeline_run import run_once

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
