from __future__ import annotations

import argparse
import asyncio
import json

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
    parser.add_argument("--host", help="API bind host (default from env)", default=None)
    parser.add_argument("--port", type=int, help="API bind port (default from env)", default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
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
