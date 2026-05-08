from __future__ import annotations

import asyncio
from types import SimpleNamespace

from src.crawler.search import SearchResult
from src.services.metrics import RunMetrics
from src.services.pipeline import TbmtPipeline


class _CapturingLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[str, dict]] = []

    def info(self, event: str, *args, **kwargs) -> None:
        self.info_calls.append((event, dict(kwargs.get("extra") or {})))


class _UnexpectedDetailCrawler:
    async def fetch_detail(self, *args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("detail crawler should not run when TBMT document extraction is disabled")


def test_process_one_skips_tbmt_file_download_and_extraction_when_disabled() -> None:
    pipeline = object.__new__(TbmtPipeline)
    logger = _CapturingLogger()
    pipeline._settings = SimpleNamespace(tbmt_auto_document_extraction_enabled=False)
    pipeline._logger = logger
    pipeline._detail_crawler = _UnexpectedDetailCrawler()
    pipeline._downloader = SimpleNamespace(
        download=lambda _url: (_ for _ in ()).throw(
            AssertionError("downloader should not run when TBMT document extraction is disabled")
        )
    )
    pipeline._extractor = SimpleNamespace(
        extract_text=lambda _path: (_ for _ in ()).throw(
            AssertionError("extractor should not run when TBMT document extraction is disabled")
        )
    )
    metrics = RunMetrics.start()

    asyncio.run(
        pipeline._process_one(
            result=SearchResult(
                ma_tbmt="TBMT-DISABLED-001",
                title="Goi thau camera",
                detail_url="https://example.com/tbmt-disabled-001",
            ),
            metrics=metrics,
        ),
    )

    assert metrics.skipped_no_technical_spec == 1
    assert logger.info_calls == [
        (
            "tbmt_auto_document_extraction_disabled",
            {
                "event": "tbmt_auto_document_extraction_disabled",
                "ma_tbmt": "TBMT-DISABLED-001",
                "detail_url": "https://example.com/tbmt-disabled-001",
            },
        )
    ]
