from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path

from src.ai.classifier import (
    HARDWARE_CONFIRMED,
    NO_TECHNICAL_SPECIFICATION_FOUND,
    NON_HARDWARE_PROCUREMENT,
    HardwareClassifier,
)
from src.ai.product_matcher import ProductMatcher
from src.ai.spec_extractor import TechnicalSpecExtractor
from src.config import Settings
from src.crawler.detail import TbmtDetailCrawler
from src.crawler.guard import CrawlBlockedError
from src.crawler.popup import PopupCloseError
from src.crawler.search import SearchResult, TbmtSearchCrawler
from src.db.repository import TbmtHardwareRepository, TbmtInsertData
from src.files.downloader import FileDownloadError, FileDownloader
from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError
from src.crawler.anti_detection import random_delay_ms
from src.services.metrics import RunMetrics


@dataclass
class PipelineRuntime:
    settings: Settings
    repository: TbmtHardwareRepository
    logger: any


class TbmtPipeline:
    def __init__(self, runtime: PipelineRuntime) -> None:
        self._settings = runtime.settings
        self._repository = runtime.repository
        self._logger = runtime.logger

        self._search_crawler = TbmtSearchCrawler(
            base_url=self._settings.base_url,
            timeout_ms=self._settings.timeout_ms,
            headless=self._settings.headless,
            max_results=min(self._settings.max_results, self._settings.max_tbmt_per_run),
            locale=self._settings.locale,
            timezone_id=self._settings.timezone_id,
            min_action_delay_ms=self._settings.min_action_delay_ms,
            max_action_delay_ms=self._settings.max_action_delay_ms,
            logger=self._logger,
        )
        self._detail_crawler = TbmtDetailCrawler(
            base_url=self._settings.base_url,
            timeout_ms=self._settings.timeout_ms,
            headless=self._settings.headless,
            locale=self._settings.locale,
            timezone_id=self._settings.timezone_id,
            min_action_delay_ms=self._settings.min_action_delay_ms,
            max_action_delay_ms=self._settings.max_action_delay_ms,
            logger=self._logger,
        )
        self._downloader = FileDownloader(
            target_dir=self._settings.download_dir,
            max_file_size_bytes=self._settings.max_attachment_size_bytes,
            timeout_seconds=max(5, self._settings.timeout_ms // 1000),
            logger=self._logger,
        )
        self._extractor = DocumentTextExtractor(logger=self._logger, enable_ocr_fallback=True)
        self._classifier = HardwareClassifier()
        self._spec_extractor = TechnicalSpecExtractor()
        self._product_matcher = ProductMatcher(enable_web_search=self._settings.web_search_enabled, logger=self._logger)

    async def run(self, keyword: str | None = None) -> RunMetrics:
        metrics = RunMetrics.start()
        query = keyword or self._settings.search_keyword
        self._logger.info("crawl_start", extra={"event": "crawl_start", "keyword": query})
        try:
            search_results = await self._search_crawler.search(query)
        except PopupCloseError as exc:
            metrics.popup_close_failures += 1
            self._logger.warning(
                "crawl_stopped_popup_failure",
                extra={"event": "crawl_stopped_popup_failure", "error": str(exc)},
            )
            self._logger.info("crawl_summary", extra={"event": "crawl_summary", **metrics.to_dict()})
            return metrics
        except CrawlBlockedError as exc:
            metrics.detection_block_events += 1
            self._logger.warning(
                "crawl_stopped_detection_block",
                extra={"event": "crawl_stopped_detection_block", "error": str(exc)},
            )
            self._logger.info("crawl_summary", extra={"event": "crawl_summary", **metrics.to_dict()})
            return metrics

        metrics.popup_detected_events += self._search_crawler.last_popup_detected_events
        metrics.popup_close_failures += self._search_crawler.last_popup_close_failures
        metrics.total_found = len(search_results)

        for index, result in enumerate(search_results):
            if index >= self._settings.max_tbmt_per_run:
                break
            if index > 0:
                delay_ms = random_delay_ms(
                    self._settings.min_tbmt_page_delay_ms,
                    self._settings.max_tbmt_page_delay_ms,
                )
                await asyncio.sleep(delay_ms / 1000.0)
            try:
                await self._process_one(result=result, metrics=metrics)
            except CrawlBlockedError as exc:
                metrics.detection_block_events += 1
                self._logger.warning(
                    "crawl_stopped_detection_block",
                    extra={
                        "event": "crawl_stopped_detection_block",
                        "ma_tbmt": result.ma_tbmt,
                        "error": str(exc),
                    },
                )
                break
            except Exception as exc:  # pragma: no cover - catches unpredictable runtime errors
                metrics.error_count += 1
                self._logger.exception(
                    "tbmt_processing_error",
                    extra={"event": "tbmt_processing_error", "ma_tbmt": result.ma_tbmt, "error": str(exc)},
                )

        self._logger.info("crawl_summary", extra={"event": "crawl_summary", **metrics.to_dict()})
        return metrics

    async def _process_one(self, result: SearchResult, metrics: RunMetrics) -> None:
        if self._repository.exists_ma_tbmt(result.ma_tbmt):
            metrics.skipped_duplicate += 1
            self._logger.info(
                "tbmt_skipped_duplicate",
                extra={"event": "tbmt_skipped_duplicate", "ma_tbmt": result.ma_tbmt},
            )
            return

        try:
            detail = await self._detail_crawler.fetch_detail(
                detail_url=result.detail_url,
                expected_ma_tbmt=result.ma_tbmt,
            )
        except PopupCloseError as exc:
            metrics.popup_close_failures += 1
            self._logger.warning(
                "tbmt_skipped_popup_close_failed",
                extra={"event": "tbmt_skipped_popup_close_failed", "ma_tbmt": result.ma_tbmt, "error": str(exc)},
            )
            return

        metrics.popup_detected_events += detail.popup_detected_events
        metrics.popup_close_failures += detail.popup_close_failures
        if not detail.technical_document_urls:
            metrics.skipped_no_technical_spec += 1
            self._logger.info(
                "tbmt_skipped_no_tech_file",
                extra={"event": "tbmt_skipped_no_tech_file", "ma_tbmt": result.ma_tbmt},
            )
            return

        text_chunks: list[str] = []
        temporary_files: list[Path] = []

        for document_url in detail.technical_document_urls:
            try:
                downloaded = self._downloader.download(document_url)
                temporary_files.append(downloaded.path)
            except FileDownloadError as exc:
                self._logger.warning(
                    "document_download_failed",
                    extra={
                        "event": "document_download_failed",
                        "ma_tbmt": result.ma_tbmt,
                        "document_url": document_url,
                        "error": str(exc),
                    },
                )
                continue

            try:
                text = self._extractor.extract_text(downloaded.path)
            except UnsupportedFormatError:
                self._logger.info(
                    "document_skipped_unsupported_format",
                    extra={
                        "event": "document_skipped_unsupported_format",
                        "ma_tbmt": result.ma_tbmt,
                        "document_url": document_url,
                    },
                )
                continue
            except Exception as exc:
                self._logger.warning(
                    "text_extraction_failed",
                    extra={
                        "event": "text_extraction_failed",
                        "ma_tbmt": result.ma_tbmt,
                        "document_url": document_url,
                        "error": str(exc),
                    },
                )
                continue

            if text.strip():
                text_chunks.append(text)

        self._cleanup_temporary_files(temporary_files)

        if not text_chunks:
            metrics.skipped_no_technical_spec += 1
            self._logger.info(
                "tbmt_skipped_no_extracted_text",
                extra={"event": "tbmt_skipped_no_extracted_text", "ma_tbmt": result.ma_tbmt},
            )
            return

        raw_text = "\n\n".join(text_chunks)
        classification = self._classifier.classify(raw_text)
        if not classification.is_hardware:
            if classification.reason_code == NON_HARDWARE_PROCUREMENT:
                metrics.skipped_non_hardware += 1
            elif classification.reason_code == NO_TECHNICAL_SPECIFICATION_FOUND:
                metrics.skipped_no_technical_spec += 1
            else:
                metrics.error_count += 1
            self._logger.info(
                "tbmt_skipped_by_classifier",
                extra={
                    "event": "tbmt_skipped_by_classifier",
                    "ma_tbmt": result.ma_tbmt,
                    "reason_code": classification.reason_code,
                    "hardware_score": classification.hardware_score,
                    "service_score": classification.service_score,
                    "metric_hits": classification.metric_hits,
                },
            )
            return

        if classification.reason_code != HARDWARE_CONFIRMED:
            metrics.error_count += 1
            return

        spec_result = self._spec_extractor.extract(raw_text)
        if not spec_result.technical_spec_text.strip():
            metrics.skipped_no_technical_spec += 1
            self._logger.info(
                "tbmt_skipped_empty_spec_after_extraction",
                extra={"event": "tbmt_skipped_empty_spec_after_extraction", "ma_tbmt": result.ma_tbmt},
            )
            return

        product_match = self._product_matcher.match(
            product_type=spec_result.product_type,
            technical_spec_text=spec_result.technical_spec_text,
        )

        inserted = self._repository.insert_record(
            TbmtInsertData(
                ma_tbmt=result.ma_tbmt,
                title=result.title,
                product_type=spec_result.product_type,
                technical_spec_text=spec_result.technical_spec_text,
                matched_product_name=product_match.matched_product_name,
                datasheet_url=product_match.datasheet_url,
                source_url=result.detail_url,
            )
        )
        if inserted:
            metrics.success_count += 1
            self._logger.info(
                "tbmt_processed_success",
                extra={
                    "event": "tbmt_processed_success",
                    "ma_tbmt": result.ma_tbmt,
                    "product_type": spec_result.product_type,
                    "matched_product_name": product_match.matched_product_name,
                },
            )
        else:
            metrics.skipped_duplicate += 1
            self._logger.info(
                "tbmt_skipped_duplicate_on_insert",
                extra={"event": "tbmt_skipped_duplicate_on_insert", "ma_tbmt": result.ma_tbmt},
            )

    def _cleanup_temporary_files(self, files: list[Path]) -> None:
        for file_path in files:
            try:
                if file_path.exists():
                    os.remove(file_path)
            except OSError:
                self._logger.warning(
                    "cleanup_failed",
                    extra={"event": "cleanup_failed", "file_path": str(file_path)},
                )
