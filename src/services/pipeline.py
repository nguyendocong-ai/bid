from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from src.ai.classifier import (
    HARDWARE_CONFIRMED,
    NO_TECHNICAL_SPECIFICATION_FOUND,
    NON_HARDWARE_PROCUREMENT,
    HardwareClassifier,
)
from src.ai.device_matcher import DeviceMatch, TbmtDeviceMatcher
from src.ai.product_matcher import ProductMatcher
from src.ai.spec_extractor import TechnicalSpecExtractor
from src.ai.vector_index import SimpleVectorIndexer
from src.config import Settings
from src.crawler.detail import TbmtDetailCrawler
from src.crawler.guard import CrawlBlockedError
from src.crawler.popup import PopupCloseError
from src.crawler.search import SearchResult, TbmtSearchCrawler
from src.db.repository import ProductVectorInsertData, TbmtHardwareRepository, TbmtInsertData
from src.files.downloader import FileDownloadError, FileDownloader
from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError
from src.crawler.anti_detection import random_delay_ms
from src.services.metrics import RunMetrics


@dataclass
class PipelineRuntime:
    settings: Settings
    repository: TbmtHardwareRepository
    logger: any


_DATASHEET_POSITIVE_HINTS = (
    "datasheet",
    "data-sheet",
    "data_sheet",
    "spec",
    "specification",
    "technical",
    "catalog",
    "catalogue",
)
_DATASHEET_NEGATIVE_HINTS = (
    "manual",
    "user-guide",
    "quickstart",
    "quick-start",
    "warranty",
    "certificate",
    "certification",
    "declaration",
    "compliance",
    "firmware",
    "driver",
    "blog",
    "news",
    "privacy",
    "terms",
    "contact",
    "support",
)
_MODEL_TOKEN_PATTERN = re.compile(r"\b[a-z]{1,6}[-_ ]?\d{2,}[a-z0-9-]{0,}\b", re.IGNORECASE)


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
            origin_url=self._settings.base_url,
            referer_url=f"{self._settings.base_url.rstrip('/')}/",
            download_proxy_base_url=self._settings.download_proxy_base_url,
        )
        self._datasheet_downloader = FileDownloader(
            target_dir=self._settings.download_dir,
            max_file_size_bytes=self._settings.max_attachment_size_bytes,
            timeout_seconds=max(5, self._settings.timeout_ms // 1000),
            logger=self._logger,
        )
        self._extractor = DocumentTextExtractor(logger=self._logger, enable_ocr_fallback=True)
        self._classifier = HardwareClassifier()
        self._spec_extractor = TechnicalSpecExtractor()
        self._product_matcher = ProductMatcher(
            enable_web_search=self._settings.web_search_enabled,
            supplier_site_search_enabled=self._settings.supplier_site_search_enabled,
            supplier_site_search_headless=self._settings.headless,
            supplier_site_search_timeout_ms=self._settings.timeout_ms,
            supplier_site_search_max_result_links=self._settings.supplier_site_max_result_links,
            supplier_site_search_max_crawl_pages=self._settings.supplier_site_max_crawl_pages,
            supplier_site_search_min_action_delay_ms=self._settings.min_action_delay_ms,
            supplier_site_search_max_action_delay_ms=self._settings.max_action_delay_ms,
            supplier_site_search_locale=self._settings.locale,
            supplier_site_search_timezone_id=self._settings.timezone_id,
            supplier_site_url_seeding_enabled=self._settings.supplier_site_url_seeding_enabled,
            supplier_site_url_seeding_source=self._settings.supplier_site_url_seeding_source,
            supplier_site_url_seeding_max_urls=self._settings.supplier_site_url_seeding_max_urls,
            supplier_site_url_seeding_live_check=self._settings.supplier_site_url_seeding_live_check,
            supplier_site_url_seeding_pattern=self._settings.supplier_site_url_seeding_pattern,
            logger=self._logger,
            search_providers=self._settings.web_search_providers,
            search_result_limit=self._settings.web_search_result_limit,
        )
        self._device_matcher = TbmtDeviceMatcher(
            spec_extractor=self._spec_extractor,
            product_matcher=self._product_matcher,
        )
        self._vector_indexer = SimpleVectorIndexer(dimensions=self._settings.vector_embedding_dimensions)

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
        metrics.total_found = (
            self._search_crawler.last_reported_total_found
            if self._search_crawler.last_reported_total_found is not None
            else len(search_results)
        )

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

        if self._settings.keep_downloaded_files:
            self._logger.info(
                "temporary_files_kept",
                extra={
                    "event": "temporary_files_kept",
                    "ma_tbmt": result.ma_tbmt,
                    "count": len(temporary_files),
                },
            )
        else:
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

        device_blocks = self._device_matcher.extract_device_blocks(
            technical_spec_text=spec_result.technical_spec_text,
            fallback_product_type=spec_result.product_type,
        )
        product_type_summary = TbmtDeviceMatcher.summarize_product_types(
            [item.product_type for item in device_blocks],
            fallback_product_type=spec_result.product_type,
        )
        supplier_hints_by_product_type: dict[str, tuple[str, ...]] = {}
        for item in device_blocks:
            product_type = (item.product_type or "").strip()
            if not product_type or product_type in supplier_hints_by_product_type:
                continue
            supplier_hints_by_product_type[product_type] = self._product_matcher.discover_suppliers_by_product_type(
                product_type=product_type,
            )
        suppliers = TbmtDeviceMatcher.format_suppliers_by_product_type(
            [item.product_type for item in device_blocks],
            supplier_hints_by_product_type=supplier_hints_by_product_type,
        )
        vector_count = self._upsert_product_vectors(
            ma_tbmt=result.ma_tbmt,
            device_blocks=device_blocks,
        )
        device_matches = self._retrieve_vector_matches(device_blocks)
        matched_product_name = TbmtDeviceMatcher.format_matched_product_names(device_matches)
        datasheet_url = TbmtDeviceMatcher.format_datasheet_urls(device_matches)
        self._logger.info(
            "device_matching_completed",
            extra={
                "event": "device_matching_completed",
                "ma_tbmt": result.ma_tbmt,
                "device_count": len(device_matches),
                "matched_count": sum(1 for item in device_matches if item.matched_product_name),
                "datasheet_count": sum(1 for item in device_matches if item.datasheet_url),
            },
        )

        upsert_action = self._repository.upsert_record_by_ma_tbmt(
            TbmtInsertData(
                ma_tbmt=result.ma_tbmt,
                title=result.title,
                product_type=product_type_summary,
                technical_spec_text=spec_result.technical_spec_text,
                matched_product_name=matched_product_name,
                datasheet_url=datasheet_url,
                suppliers=suppliers,
                source_url=result.detail_url,
            )
        )
        if upsert_action != "failed":
            metrics.success_count += 1
            self._logger.info(
                "tbmt_processed_success",
                extra={
                    "event": "tbmt_processed_success",
                    "ma_tbmt": result.ma_tbmt,
                    "product_type": product_type_summary,
                    "matched_product_name": matched_product_name,
                    "vector_indexed_count": vector_count,
                    "db_action": upsert_action,
                },
            )
        else:
            metrics.error_count += 1
            self._logger.warning(
                "tbmt_upsert_failed",
                extra={"event": "tbmt_upsert_failed", "ma_tbmt": result.ma_tbmt},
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

    def _upsert_product_vectors(self, ma_tbmt: str, device_blocks) -> int:
        if not self._settings.vector_index_enabled:
            return 0
        unique_product_types: list[str] = []
        seen: set[str] = set()
        for block in device_blocks:
            product_type = (block.product_type or "").strip()
            if not product_type or product_type in seen:
                continue
            seen.add(product_type)
            unique_product_types.append(product_type)

        vector_rows: list[ProductVectorInsertData] = []
        for index, product_type in enumerate(unique_product_types, start=1):
            supplier_hints = self._product_matcher.supplier_hints_for_product_type(product_type)
            datasheet_url = self._product_matcher.search_datasheet_by_product_type(
                product_type=product_type,
                supplier_hints=supplier_hints,
            )
            if not datasheet_url:
                continue
            datasheet_text = self._extract_datasheet_text(
                ma_tbmt=ma_tbmt,
                product_type=product_type,
                datasheet_url=datasheet_url,
            )
            if not datasheet_text:
                continue
            profile = self._product_matcher.build_product_profile(
                product_type=product_type,
                matched_product_name=None,
                datasheet_url=datasheet_url,
                datasheet_text=datasheet_text,
                supplier_hints=supplier_hints,
            )
            document = self._vector_indexer.build_document(
                ma_tbmt=ma_tbmt,
                device_index=index,
                device_label=product_type,
                product_type=profile.product_type,
                supplier=profile.supplier,
                product_name=profile.product_name,
                datasheet_url=profile.datasheet_url,
                product_profile_text=profile.summary_text,
            )
            vector_rows.append(
                ProductVectorInsertData(
                    vector_key=document.vector_key,
                    ma_tbmt=ma_tbmt,
                    device_index=document.device_index,
                    product_type=document.product_type,
                    supplier=document.supplier,
                    product_name=document.product_name,
                    datasheet_url=document.datasheet_url,
                    content=document.content,
                    embedding=document.embedding_json,
                )
            )

        if not vector_rows:
            return 0
        upserted_count = self._repository.upsert_product_vectors(vector_rows)
        self._logger.info(
            "product_vector_indexed",
            extra={
                "event": "product_vector_indexed",
                "ma_tbmt": ma_tbmt,
                "rows": upserted_count,
            },
        )
        return upserted_count

    def _retrieve_vector_matches(self, device_blocks) -> list[DeviceMatch]:
        output: list[DeviceMatch] = []
        retrieval_top_k = max(1, int(self._settings.vector_retrieval_top_k))
        retrieval_min_score = float(self._settings.vector_retrieval_min_score)
        quality_min_score = float(self._settings.vector_url_quality_min_score)
        quality_weight = float(self._settings.vector_url_quality_weight)
        for block in device_blocks:
            query_embedding = self._vector_indexer.embed_text(block.text)
            matches = self._repository.search_product_vector_matches(
                query_embedding=query_embedding,
                product_type=block.product_type,
                min_score=retrieval_min_score,
                top_k=retrieval_top_k,
            )
            matched = matches[0] if matches else None
            ranked_urls = self._format_ranked_datasheet_urls(
                matches=matches,
                product_type=block.product_type,
                min_quality_score=quality_min_score,
                quality_weight=quality_weight,
            )
            output.append(
                DeviceMatch(
                    index=block.index,
                    label=block.label,
                    product_type=block.product_type,
                    matched_product_name=matched.product_name if matched is not None else None,
                    datasheet_url=ranked_urls,
                )
            )
        return output

    @staticmethod
    def _format_ranked_datasheet_urls(
        *,
        matches,
        product_type: str | None,
        min_quality_score: float,
        quality_weight: float,
    ) -> str | None:
        if not matches:
            return None
        safe_weight = min(max(float(quality_weight), 0.0), 1.0)
        _ = min(max(float(min_quality_score), 0.0), 1.0)

        scored: list[tuple[float, float, float, str, str | None]] = []
        for item in matches:
            url = (item.datasheet_url or "").strip()
            if not url:
                continue
            quality_score = TbmtPipeline._score_datasheet_url_quality(
                url=url,
                supplier=item.supplier,
                product_type=product_type,
            )
            combined_score = (1.0 - safe_weight) * float(item.score) + safe_weight * quality_score
            scored.append((combined_score, quality_score, float(item.score), url, item.supplier))

        if not scored:
            return None

        scored.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)

        lines = []
        for index, item in enumerate(scored, start=1):
            _, quality_score, vector_score, url, supplier = item
            supplier_text = f" | supplier={supplier.strip()}" if (supplier or "").strip() else ""
            lines.append(
                f"{index}) {url} [score={vector_score:.3f} | quality={quality_score:.3f}{supplier_text}]"
            )
        return " ; ".join(lines)

    @staticmethod
    def _score_datasheet_url_quality(
        *,
        url: str,
        supplier: str | None,
        product_type: str | None,
    ) -> float:
        candidate = (url or "").strip()
        if not candidate:
            return 0.0

        parsed = urlparse(candidate)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return 0.0

        lowered = candidate.lower()
        compact = re.sub(r"[^a-z0-9]+", "", lowered)
        score = 0.12

        if ".pdf" in lowered:
            score += 0.34

        positive_hits = sum(1 for hint in _DATASHEET_POSITIVE_HINTS if hint in lowered)
        score += min(0.30, 0.10 * positive_hits)

        if _MODEL_TOKEN_PATTERN.search(lowered):
            score += 0.10

        normalized_supplier = re.sub(r"[^a-z0-9]+", "", (supplier or "").lower())
        if normalized_supplier and len(normalized_supplier) >= 3 and normalized_supplier in compact:
            score += 0.10

        product_tokens = [token for token in re.split(r"[^a-z0-9]+", (product_type or "").lower()) if len(token) >= 4]
        if any(token in compact for token in product_tokens):
            score += 0.05

        negative_hits = sum(1 for hint in _DATASHEET_NEGATIVE_HINTS if hint in lowered)
        score -= min(0.42, 0.14 * negative_hits)

        if parsed.query.count("=") >= 6:
            score -= 0.05

        if score < 0.0:
            return 0.0
        if score > 1.0:
            return 1.0
        return score

    def _extract_datasheet_text(self, *, ma_tbmt: str, product_type: str, datasheet_url: str) -> str | None:
        downloaded_path: Path | None = None
        try:
            downloaded = self._datasheet_downloader.download(datasheet_url)
            downloaded_path = downloaded.path
        except FileDownloadError as exc:
            self._logger.info(
                "datasheet_download_failed",
                extra={
                    "event": "datasheet_download_failed",
                    "ma_tbmt": ma_tbmt,
                    "product_type": product_type,
                    "datasheet_url": datasheet_url,
                    "error": str(exc),
                },
            )
            return None

        try:
            text = self._extractor.extract_text(downloaded.path)
        except UnsupportedFormatError:
            self._logger.info(
                "datasheet_unsupported_format",
                extra={
                    "event": "datasheet_unsupported_format",
                    "ma_tbmt": ma_tbmt,
                    "product_type": product_type,
                    "datasheet_url": datasheet_url,
                },
            )
            return None
        except Exception as exc:
            self._logger.warning(
                "datasheet_text_extraction_failed",
                extra={
                    "event": "datasheet_text_extraction_failed",
                    "ma_tbmt": ma_tbmt,
                    "product_type": product_type,
                    "datasheet_url": datasheet_url,
                    "error": str(exc),
                },
            )
            return None
        finally:
            if downloaded_path is not None and not self._settings.keep_downloaded_files:
                self._cleanup_temporary_files([downloaded_path])

        normalized = (text or "").strip()
        if not normalized:
            return None
        if len(normalized) > 12000:
            return normalized[:12000]
        return normalized
