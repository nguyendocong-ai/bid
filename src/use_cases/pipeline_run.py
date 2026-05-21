from __future__ import annotations

import asyncio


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
    from src.use_cases.datasheet_catalog import build_datasheet_catalog
    from src.services.logging_service import setup_logger
    from src.services.pipeline import PipelineRuntime, TbmtPipeline

    # Đây là helper chạy pipeline đúng 1 lần.
    # `main()` sẽ gọi hàm này ở nhánh mặc định khi không có cờ CLI đặc biệt nào khác.
    settings = Settings.from_env()
    settings.download_dir.mkdir(parents=True, exist_ok=True)
    run_logger = logger if logger is not None else setup_logger(
        settings.log_level,
        settings.log_format,
        log_file=settings.log_file,
        file_max_bytes=settings.log_file_max_bytes,
        file_backup_count=settings.log_file_backup_count,
    )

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
