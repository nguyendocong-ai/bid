from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import hashlib
import importlib
import inspect
import json
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from src.ai.device_matcher import GENERIC_PRODUCT_TYPE, TbmtDeviceMatcher
from src.files.structured_document import StructuredDocument
from src.services.codex_cli_client import build_codex_cli_requirement_llm_parser
from src.services.deepseek_cli_client import build_deepseek_cli_requirement_llm_parser
from src.services.gemini_client import build_gemini_requirement_llm_parser
from src.services.datasheet_candidate_specs import resolve_candidate_datasheet_context
from src.services.datasheet_evidence import build_candidate_datasheet_spec_text
from src.services.datasheet_metadata import resolve_datasheet_display_product_name
from src.services.datasheet_url_utils import normalize_datasheet_url, normalize_match_text
from src.services.gemini_cli_client import build_gemini_cli_requirement_llm_parser
from src.services.ollama_client import build_ollama_requirement_llm_parser
from src.services.openrouter_client import build_openrouter_requirement_llm_parser
from src.services.requirement_matcher import RequirementMatcher
from src.services.requirement_parser import ParsedRequirementBlock, RequirementParseResult, TechnicalRequirementParser
from src.services.requirement_schema import RequirementSourceFile
from src.services.retrieval_domain_context import (
    cable_block_prefers_connector,
    cable_block_prefers_electrical_cable,
    cable_block_prefers_fiber_cable,
    cable_block_prefers_networking_cable,
)
from src.services.retrieval_service import DatasheetRetrievalResult

SUPPORTED_UPLOAD_SUFFIXES = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip"}
UPLOAD_REQUIREMENT_BLOCK_MAX_WORKERS = 4
XNK_SPEC_URL_PREFIX = "https://xnk.local/spec/"
_UPLOAD_NON_TECH_BLOCK_TERMS = (
    "chuong",
    "muc",
    "gioi thieu chung",
    "du toan mua sam",
    "goi thau",
    "chu dau tu",
)
_UPLOAD_SERVICE_BLOCK_TERMS = (
    "lap dat",
    "cai dat",
    "keo rai",
    "tich hop",
    "thi cong",
    "ban giao",
)
_UPLOAD_MARKDOWN_TABLE_LINE_PATTERN = re.compile(r"^\s*\|.*\|\s*$")
_UPLOAD_QUANTITY_ONLY_UNITS = (
    "may",
    "bo",
    "cai",
    "chiec",
    "m",
    "met",
    "tba",
    "cuon",
    "hop",
    "lo",
    "set",
    "goi",
)
_UPLOAD_QUANTITY_ONLY_LINE_PATTERN = re.compile(
    r"^(?:[-+*]\s*)?(?:(?:"
    + "|".join(re.escape(unit) for unit in _UPLOAD_QUANTITY_ONLY_UNITS)
    + r")\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?\s*(?:"
    + "|".join(re.escape(unit) for unit in _UPLOAD_QUANTITY_ONLY_UNITS)
    + r"))$",
    re.IGNORECASE,
)
_UPLOAD_TECHNICAL_DETAIL_TERMS = (
    "ac",
    "adapter",
    "awg",
    "bang thong",
    "bluetooth",
    "cache",
    "cat5",
    "cat6",
    "chieu dai",
    "chip",
    "cong",
    "cong suat",
    "cpu",
    "dc",
    "ddr",
    "do phan giai",
    "do sang",
    "duong kinh",
    "ethernet",
    "gb",
    "gbps",
    "ghz",
    "hdcp",
    "hdmi",
    "hz",
    "inch",
    "input",
    "lan",
    "loi",
    "mhz",
    "nguon",
    "nvme",
    "output",
    "pcie",
    "pvc",
    "ram",
    "rj45",
    "sata",
    "ssd",
    "tai trong",
    "tan so",
    "tieu chuan",
    "toc do",
    "type-c",
    "usb",
    "vga",
    "w",
    "wifi",
)
_UPLOAD_TECHNICAL_SECTION_DEVICE_TERMS = (
    "bo gop",
    "bo chuyen doi",
    "camera",
    "cap",
    "case",
    "day",
    "gia treo",
    "hat mang",
    "may in",
    "may tinh",
    "man hinh",
    "o cam",
    "printer",
    "rj45",
    "scanner",
    "server",
    "switch",
    "tivi",
)
_UPLOAD_ROMAN_HEADING_PATTERN = re.compile(
    r"^\s*(?P<roman>IX|IV|VIII|VII|VI|V|III|II|I|X)\.?\s+(?P<label>\S.{2,140})$",
    re.IGNORECASE,
)
SUPPORTED_UPLOAD_PDF_BACKENDS = {
    "pypdf",
    "pdftotext",
    "pdftotext_layout",
    "pdfplumber",
    "camelot",
    "docling",
    "mineru",
    "opendataloader",
    "surya",
    "hybrid",
    "procurement",
}


@dataclass(frozen=True)
class UploadRequirementSearchResult:
    request_id: str
    file_name: str
    file_size_bytes: int
    raw_text: str
    technical_spec_text: str
    display_technical_spec_text: str
    product_type: str
    requested_product_type: str | None
    supplier: str | None
    min_score: float
    top_k: int
    parse_confidence: float
    requirement_blocks: tuple[dict[str, Any], ...]
    device_rows: tuple[dict[str, Any], ...]
    items: tuple[dict[str, Any], ...]

    @property
    def total_devices(self) -> int:
        return len(self.device_rows)

    @property
    def total_items(self) -> int:
        return len(self.items)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "file_name": self.file_name,
            "file_size_bytes": self.file_size_bytes,
            "raw_text": self.raw_text,
            "technical_spec_text": self.technical_spec_text,
            "display_technical_spec_text": self.display_technical_spec_text,
            "product_type": self.product_type,
            "requested_product_type": self.requested_product_type,
            "supplier": self.supplier,
            "min_score": self.min_score,
            "top_k": self.top_k,
            "parse_confidence": self.parse_confidence,
            "total_devices": self.total_devices,
            "total_items": self.total_items,
            "requirement_blocks": list(self.requirement_blocks),
            "device_rows": list(self.device_rows),
            "items": list(self.items),
        }


@dataclass(frozen=True)
class UploadParseCandidate:
    backend: str
    parse_result: RequirementParseResult
    structured_document: StructuredDocument | None
    extraction_metadata: dict[str, Any]


@dataclass(frozen=True)
class UploadExtractionPayload:
    text: str
    structured_document: StructuredDocument | None
    extraction_metadata: dict[str, Any]


class UploadRequirementSearchUseCase:
    def __init__(
        self,
        *,
        settings: Any,
        session_factory: Any | None = None,
        logger: Any | None = None,
        parser: TechnicalRequirementParser | None = None,
        matcher: RequirementMatcher | None = None,
        persist_audit: bool = True,
        extract_text_fn: Callable[..., str] | None = None,
        search_fn: Callable[..., DatasheetRetrievalResult] | None = None,
        prefetch_datasheet_contents_fn: Callable[..., dict[str, str]] | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._logger = logger
        self._parser = parser or self._build_default_parser(settings=settings, logger=logger)
        self._matcher = matcher or RequirementMatcher()
        self._persist_audit = bool(persist_audit)
        self._extract_text_fn = extract_text_fn
        self._search_fn = search_fn
        self._prefetch_datasheet_contents_fn = prefetch_datasheet_contents_fn
        self._last_extracted_structured_document: StructuredDocument | None = None
        self._last_upload_extract_metadata: dict[str, Any] = {}

    def _log_info(self, event: str, **extra: Any) -> None:
        if self._logger is None or not hasattr(self._logger, "info"):
            return
        self._logger.info(event, extra={"event": event, **extra})

    @staticmethod
    def _elapsed_seconds(started_at: float) -> float:
        return round(time.perf_counter() - started_at, 4)

    @staticmethod
    def _build_default_parser(*, settings: Any, logger: Any | None) -> TechnicalRequirementParser:
        # Upload flow parser priority:
        # - Ollama local nếu có để tránh rate limit.
        # - DeepSeek CLI là provider CLI tùy chọn trước các remote API.
        # - Các provider còn lại dùng làm fallback/secondary khi được bật.
        codex_llm_parser = build_codex_cli_requirement_llm_parser(
            settings=settings,
            logger=logger,
        )
        local_llm_parser = build_ollama_requirement_llm_parser(
            settings=settings,
            logger=logger,
        )
        gemini_cli_llm_parser = build_gemini_cli_requirement_llm_parser(
            settings=settings,
            logger=logger,
        )
        deepseek_cli_llm_parser = build_deepseek_cli_requirement_llm_parser(
            settings=settings,
            logger=logger,
        )
        gemini_api_llm_parser = build_gemini_requirement_llm_parser(
            settings=settings,
            logger=logger,
        )
        openrouter_llm_parser = build_openrouter_requirement_llm_parser(
            settings=settings,
            logger=logger,
        )

        if gemini_api_llm_parser:
            gemini_api_llm_parser.max_existing_blocks_per_call = 4
        if openrouter_llm_parser:
            openrouter_llm_parser.max_existing_blocks_per_call = 2
        if local_llm_parser:
            local_llm_parser.max_existing_blocks_per_call = 1

        primary_llm_parser = (
            local_llm_parser
            or deepseek_cli_llm_parser
            or gemini_api_llm_parser
            or openrouter_llm_parser
            or gemini_cli_llm_parser
            or codex_llm_parser
        )
        
        # Các parser khác làm secondary nếu cần bổ sung
        secondary_llm_parser = next(
            (
                parser
                for parser in (
                    deepseek_cli_llm_parser,
                    openrouter_llm_parser,
                    gemini_api_llm_parser,
                    gemini_cli_llm_parser,
                    codex_llm_parser,
                )
                if parser is not None and parser is not primary_llm_parser
            ),
            None,
        )
        # Khi Codex là primary, không giới hạn missing_info_only —
        # cho phép Codex tự do làm sạch và tái cấu trúc toàn bộ spec text.
        primary_missing_info_only = False
        secondary_missing_info_only = secondary_llm_parser is not None
        return TechnicalRequirementParser(
            llm_parser=primary_llm_parser,
            llm_secondary_parser=secondary_llm_parser,
            llm_fallback_min_confidence=float(getattr(settings, "llm_fallback_min_confidence", 0.6) or 0.6),
            llm_enrichment_missing_info_only=primary_missing_info_only,
            secondary_llm_enrichment_missing_info_only=secondary_missing_info_only,
            logger=logger,
        )

    def execute(
        self,
        *,
        filename: str,
        content: bytes,
        content_type: str | None = None,
        pdf_backend: str | None = None,
        requested_product_type: str | None = None,
        supplier: str | None = None,
        min_score: float | None = None,
        top_k: int | None = None,
        request_id: str | None = None,
        extract_only: bool = False,
    ) -> UploadRequirementSearchResult:
        cleaned_name = self._sanitize_upload_filename(filename)
        file_bytes = content or b""
        if not file_bytes:
            raise ValueError("Uploaded file is empty")

        max_upload_bytes = int(getattr(self._settings, "max_attachment_size_bytes", 25 * 1024 * 1024))
        if len(file_bytes) > max_upload_bytes:
            max_size_mb = int(getattr(self._settings, "max_attachment_size_mb", max(1, max_upload_bytes // (1024 * 1024))))
            raise ValueError(f"Uploaded file is too large. Max size is {max_size_mb} MB.")

        source_file = RequirementSourceFile(
            name=cleaned_name,
            type=self._resolve_file_type(filename=cleaned_name, content_type=content_type),
            size_bytes=len(file_bytes),
        )
        resolved_pdf_backend = self._resolve_pdf_backend(pdf_backend)
        effective_request_id = (request_id or "").strip() or self._build_request_id(
            filename=cleaned_name,
            content=file_bytes,
        )
        total_started_at = time.perf_counter()
        self._log_info(
            "upload_requirement_search_started",
            request_id=effective_request_id,
            file_name=cleaned_name,
            file_size_bytes=len(file_bytes),
            file_type=source_file.type,
            requested_pdf_backend=resolved_pdf_backend,
            extract_only=bool(extract_only),
            requested_product_type=requested_product_type,
            supplier_present=bool(str(supplier or "").strip()),
        )
        try:
            parse_started_at = time.perf_counter()
            parse_result = self._extract_and_parse_upload(
                filename=cleaned_name,
                content=file_bytes,
                source_file=source_file,
                requested_product_type=requested_product_type,
                request_id=effective_request_id,
                resolved_pdf_backend=resolved_pdf_backend,
            )
            self._log_info(
                "upload_requirement_search_phase_timed",
                request_id=effective_request_id,
                phase="extract_parse",
                elapsed_seconds=self._elapsed_seconds(parse_started_at),
                block_count=len(parse_result.blocks),
                parse_confidence=parse_result.confidence,
                raw_text_chars=len(parse_result.raw_text or ""),
                technical_spec_chars=len(parse_result.technical_spec_text or ""),
            )

            effective_min_score = float(
                min_score
                if min_score is not None
                else getattr(self._settings, "vector_retrieval_min_score", 0.12)
            )
            effective_top_k = max(
                1,
                int(top_k if top_k is not None else getattr(self._settings, "vector_retrieval_top_k", 5)),
            )

            search_started_at = time.perf_counter()
            if extract_only:
                block_results = self._build_extract_only_block_results(parse_result=parse_result)
            else:
                block_results = self._search_requirement_blocks(
                    parse_result=parse_result,
                    supplier=supplier,
                    min_score=effective_min_score,
                    top_k=effective_top_k,
                )
            self._log_info(
                "upload_requirement_search_phase_timed",
                request_id=effective_request_id,
                phase="build_block_results" if extract_only else "search_blocks",
                elapsed_seconds=self._elapsed_seconds(search_started_at),
                block_count=len(parse_result.blocks),
                result_block_count=len(block_results),
                item_count=sum(len(item.get("items") or ()) for item in block_results),
                extract_only=bool(extract_only),
            )
            device_rows = tuple(item["device_row"] for item in block_results)
            flat_items = tuple(candidate for item in block_results for candidate in item["items"])

            requirement_blocks = tuple(self._serialize_requirement_block(block) for block in parse_result.blocks)
            result = UploadRequirementSearchResult(
                request_id=effective_request_id,
                file_name=cleaned_name,
                file_size_bytes=len(file_bytes),
                raw_text=parse_result.raw_text,
                technical_spec_text=parse_result.technical_spec_text,
                display_technical_spec_text=parse_result.display_technical_spec_text,
                product_type=parse_result.product_type,
                requested_product_type=requested_product_type,
                supplier=supplier,
                min_score=effective_min_score,
                top_k=effective_top_k,
                parse_confidence=parse_result.confidence,
                requirement_blocks=requirement_blocks,
                device_rows=device_rows,
                items=flat_items,
            )
            if not extract_only:
                persist_started_at = time.perf_counter()
                self._persist_requirement_search_audit(
                    result=result,
                    source_file=source_file,
                    requirement_blocks=requirement_blocks,
                    device_rows=device_rows,
                )
                self._log_info(
                    "upload_requirement_search_phase_timed",
                    request_id=effective_request_id,
                    phase="persist_audit",
                    elapsed_seconds=self._elapsed_seconds(persist_started_at),
                    block_count=len(requirement_blocks),
                    candidate_count=len(flat_items),
                )
            self._log_info(
                "upload_requirement_search_finished",
                request_id=effective_request_id,
                elapsed_seconds=self._elapsed_seconds(total_started_at),
                extract_only=bool(extract_only),
                total_devices=len(device_rows),
                total_items=len(flat_items),
                parse_confidence=parse_result.confidence,
            )
            return result
        except Exception as exc:
            self._log_info(
                "upload_requirement_search_failed",
                request_id=effective_request_id,
                elapsed_seconds=self._elapsed_seconds(total_started_at),
                error=str(exc),
            )
            raise

    def _extract_and_parse_upload(
        self,
        *,
        filename: str,
        content: bytes,
        source_file: RequirementSourceFile,
        requested_product_type: str | None,
        request_id: str,
        resolved_pdf_backend: str,
    ) -> RequirementParseResult:
        candidate_backends = self._build_pdf_candidate_backends(
            source_file=source_file,
            resolved_pdf_backend=resolved_pdf_backend,
        )
        ocr_cache, ocr_cache_key = self._build_upload_ocr_cache(
            source_file=source_file,
            content=content,
            candidate_backends=candidate_backends,
        )
        try:
            if self._should_parse_pdf_candidates_in_parallel(
                source_file=source_file,
                candidate_backends=candidate_backends,
            ):
                candidates = self._extract_and_parse_candidates_parallel(
                    filename=filename,
                    content=content,
                    source_file=source_file,
                    requested_product_type=requested_product_type,
                    request_id=request_id,
                    candidate_backends=candidate_backends,
                    ocr_cache=ocr_cache,
                    ocr_cache_key=ocr_cache_key,
                )
            else:
                candidates = self._extract_and_parse_candidates_sequential(
                    filename=filename,
                    content=content,
                    source_file=source_file,
                    requested_product_type=requested_product_type,
                    request_id=request_id,
                    candidate_backends=candidate_backends,
                    ocr_cache=ocr_cache,
                    ocr_cache_key=ocr_cache_key,
                )
        except Exception as exc:
            if source_file.type != "pdf" or resolved_pdf_backend != "hybrid":
                raise
            self._log_info(
                "upload_requirement_search_pdf_strict_candidates_failed_using_fallback",
                request_id=request_id,
                candidate_backends=list(candidate_backends),
                error=str(exc),
            )
            candidates = [
                self._extract_and_parse_candidate(
                    filename=filename,
                    content=content,
                    source_file=source_file,
                    requested_product_type=requested_product_type,
                    request_id=request_id,
                    backend="pypdf",
                    strict_pdf=False,
                    ocr_cache=ocr_cache,
                    ocr_cache_key=ocr_cache_key,
                )
            ]
        selected = self._select_best_parse_candidate(
            candidates=candidates,
            preferred_backend=resolved_pdf_backend,
        )
        self._apply_selected_parse_candidate(
            selected=selected,
            all_candidates=candidates,
            requested_backend=resolved_pdf_backend,
        )
        return selected.parse_result

    def _build_upload_ocr_cache(
        self,
        *,
        source_file: RequirementSourceFile,
        content: bytes,
        candidate_backends: tuple[str, ...],
    ) -> tuple[Any | None, str | None]:
        if source_file.type != "pdf" or len(candidate_backends) <= 1 or self._extract_text_fn is not None:
            return None, None
        from src.files.extractor import OcrResultCache

        content_hash = hashlib.sha256(content or b"").hexdigest()
        return OcrResultCache(), f"{source_file.type}:{content_hash}"

    def _extract_and_parse_candidates_sequential(
        self,
        *,
        filename: str,
        content: bytes,
        source_file: RequirementSourceFile,
        requested_product_type: str | None,
        request_id: str,
        candidate_backends: tuple[str, ...],
        ocr_cache: Any | None = None,
        ocr_cache_key: str | None = None,
    ) -> list[UploadParseCandidate]:
        candidates: list[UploadParseCandidate] = []
        failures_by_backend: dict[str, BaseException] = {}
        for backend in candidate_backends:
            candidate_started_at = time.perf_counter()
            try:
                candidate = self._extract_and_parse_candidate(
                    filename=filename,
                    content=content,
                    source_file=source_file,
                    requested_product_type=requested_product_type,
                    request_id=request_id,
                    backend=backend,
                    ocr_cache=ocr_cache,
                    ocr_cache_key=ocr_cache_key,
                )
            except Exception as exc:
                failures_by_backend[backend] = exc
                self._log_parse_candidate_failed(
                    request_id=request_id,
                    backend=backend,
                    started_at=candidate_started_at,
                    error=exc,
                )
                continue
            candidates.append(candidate)
            self._log_parse_candidate_timed(
                request_id=request_id,
                backend=backend,
                candidate=candidate,
                started_at=candidate_started_at,
            )
        if candidates and failures_by_backend:
            failure_payload = {
                backend: str(failures_by_backend[backend])
                for backend in candidate_backends
                if backend in failures_by_backend
            }
            candidates = [
                UploadParseCandidate(
                    backend=candidate.backend,
                    parse_result=candidate.parse_result,
                    structured_document=candidate.structured_document,
                    extraction_metadata={
                        **dict(candidate.extraction_metadata or {}),
                        "candidate_backend_failures": failure_payload,
                        "all_candidate_backends": list(candidate_backends),
                    },
                )
                for candidate in candidates
            ]
            self._log_info(
                "upload_requirement_search_parse_candidate_failures_ignored",
                request_id=request_id,
                failed_backends=list(failure_payload),
                successful_backends=[candidate.backend for candidate in candidates],
            )
        if candidates:
            return candidates
        for backend in candidate_backends:
            if backend in failures_by_backend:
                raise failures_by_backend[backend]
        raise ValueError("Could not extract text from uploaded file")

    def _extract_and_parse_candidates_parallel(
        self,
        *,
        filename: str,
        content: bytes,
        source_file: RequirementSourceFile,
        requested_product_type: str | None,
        request_id: str,
        candidate_backends: tuple[str, ...],
        ocr_cache: Any | None = None,
        ocr_cache_key: str | None = None,
    ) -> list[UploadParseCandidate]:
        max_workers = min(
            len(candidate_backends),
            max(
                1,
                int(
                    getattr(
                        self._settings,
                        "upload_pdf_candidate_max_workers",
                        len(candidate_backends),
                    )
                    or len(candidate_backends)
                ),
            ),
        )
        if max_workers <= 1:
            return self._extract_and_parse_candidates_sequential(
                filename=filename,
                content=content,
                source_file=source_file,
                requested_product_type=requested_product_type,
                request_id=request_id,
                candidate_backends=candidate_backends,
                ocr_cache=ocr_cache,
                ocr_cache_key=ocr_cache_key,
            )

        self._warm_pdf_parallel_candidate_imports(
            request_id=request_id,
            candidate_backends=candidate_backends,
        )

        candidates_by_backend: dict[str, UploadParseCandidate] = {}
        failures_by_backend: dict[str, BaseException] = {}
        started_by_backend = {backend: time.perf_counter() for backend in candidate_backends}
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="upload-pdf-parse") as executor:
            future_to_backend = {
                executor.submit(
                    self._extract_and_parse_candidate,
                    filename=filename,
                    content=content,
                    source_file=source_file,
                    requested_product_type=requested_product_type,
                    request_id=request_id,
                    backend=backend,
                    ocr_cache=ocr_cache,
                    ocr_cache_key=ocr_cache_key,
                ): backend
                for backend in candidate_backends
            }
            for future in as_completed(future_to_backend):
                backend = future_to_backend[future]
                candidate_started_at = started_by_backend[backend]
                try:
                    candidate = future.result()
                except Exception as exc:
                    failures_by_backend[backend] = exc
                    self._log_parse_candidate_failed(
                        request_id=request_id,
                        backend=backend,
                        started_at=candidate_started_at,
                        error=exc,
                    )
                    continue
                candidates_by_backend[backend] = candidate
                self._log_parse_candidate_timed(
                    request_id=request_id,
                    backend=backend,
                    candidate=candidate,
                    started_at=candidate_started_at,
                )

        successful_candidates = [
            candidates_by_backend[backend]
            for backend in candidate_backends
            if backend in candidates_by_backend
        ]
        if successful_candidates:
            if failures_by_backend:
                failure_payload = {
                    backend: str(failures_by_backend[backend])
                    for backend in candidate_backends
                    if backend in failures_by_backend
                }
                successful_candidates = [
                    UploadParseCandidate(
                        backend=candidate.backend,
                        parse_result=candidate.parse_result,
                        structured_document=candidate.structured_document,
                        extraction_metadata={
                            **dict(candidate.extraction_metadata or {}),
                            "candidate_backend_failures": failure_payload,
                            "all_candidate_backends": list(candidate_backends),
                        },
                    )
                    for candidate in successful_candidates
                ]
                self._log_info(
                    "upload_requirement_search_parse_candidate_failures_ignored",
                    request_id=request_id,
                    failed_backends=list(failure_payload),
                    successful_backends=[candidate.backend for candidate in successful_candidates],
                )
            return successful_candidates

        for backend in candidate_backends:
            if backend in failures_by_backend:
                raise failures_by_backend[backend]
        raise ValueError("Could not extract text from uploaded file")

    def _warm_pdf_parallel_candidate_imports(
        self,
        *,
        request_id: str,
        candidate_backends: tuple[str, ...],
    ) -> None:
        modules: list[str] = ["pypdf", "pypdf._utils"]
        backend_set = set(candidate_backends)
        if backend_set & {"procurement", "pdfplumber"}:
            modules.append("pdfplumber")
        if "camelot" in backend_set:
            modules.append("camelot")
        if "opendataloader" in backend_set:
            modules.append("opendataloader_pdf")

        seen: set[str] = set()
        for module_name in modules:
            if module_name in seen:
                continue
            seen.add(module_name)
            try:
                importlib.import_module(module_name)
            except Exception as exc:
                self._log_info(
                    "upload_requirement_search_pdf_parallel_import_warmup_failed",
                    request_id=request_id,
                    module=module_name,
                    error=str(exc),
                )

    def _log_parse_candidate_timed(
        self,
        *,
        request_id: str,
        backend: str,
        candidate: UploadParseCandidate,
        started_at: float,
    ) -> None:
        self._log_info(
            "upload_requirement_search_parse_candidate_timed",
            request_id=request_id,
            backend=backend,
            elapsed_seconds=self._elapsed_seconds(started_at),
            block_count=len(candidate.parse_result.blocks),
            parse_confidence=candidate.parse_result.confidence,
            text_length=int(candidate.extraction_metadata.get("text_length") or 0),
            structured_archetype=getattr(candidate.structured_document, "archetype", None),
            structured_row_count=len(getattr(candidate.structured_document, "rows", ()) or ()),
        )

    def _log_parse_candidate_failed(
        self,
        *,
        request_id: str,
        backend: str,
        started_at: float,
        error: BaseException,
    ) -> None:
        self._log_info(
            "upload_requirement_search_parse_candidate_failed",
            request_id=request_id,
            backend=backend,
            elapsed_seconds=self._elapsed_seconds(started_at),
            error=str(error),
        )

    def _should_parse_pdf_candidates_in_parallel(
        self,
        *,
        source_file: RequirementSourceFile,
        candidate_backends: tuple[str, ...],
    ) -> bool:
        if source_file.type != "pdf" or len(candidate_backends) <= 1:
            return False
        if self._extract_text_fn is not None:
            return False
        return bool(getattr(self._settings, "upload_pdf_candidate_parallel_enabled", True))

    def _extract_and_parse_candidate(
        self,
        *,
        filename: str,
        content: bytes,
        source_file: RequirementSourceFile,
        requested_product_type: str | None,
        request_id: str,
        backend: str,
        strict_pdf: bool = True,
        ocr_cache: Any | None = None,
        ocr_cache_key: str | None = None,
    ) -> UploadParseCandidate:
        extraction_payload = self._extract_uploaded_file_payload(
            filename=filename,
            content=content,
            pdf_backend=backend,
            strict_pdf_backend=backend if source_file.type == "pdf" and strict_pdf else None,
            capture_to_last=False,
            ocr_cache=ocr_cache,
            ocr_cache_key=ocr_cache_key,
        )
        extracted_text = extraction_payload.text
        if not extracted_text.strip():
            raise ValueError("Could not extract text from uploaded file")
        structured_document = extraction_payload.structured_document
        extraction_metadata = dict(extraction_payload.extraction_metadata)
        extraction_metadata["file_type"] = extraction_metadata.get("file_type") or source_file.type
        extraction_metadata["used_backend"] = extraction_metadata.get("used_backend") or backend
        extraction_metadata["attempted_backends"] = list(
            extraction_metadata.get("attempted_backends") or [backend]
        )
        extraction_metadata["backend_failures"] = dict(extraction_metadata.get("backend_failures") or {})
        extraction_metadata["text_length"] = int(extraction_metadata.get("text_length") or len(extracted_text))
        extraction_metadata["structured_archetype"] = getattr(structured_document, "archetype", None)
        extraction_metadata["structured_row_count"] = len(getattr(structured_document, "rows", ()) or ())
        parse_result = self._parser.parse_text(
            request_id=request_id,
            raw_text=extracted_text,
            source_file=source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
        )
        return UploadParseCandidate(
            backend=backend,
            parse_result=parse_result,
            structured_document=structured_document,
            extraction_metadata=extraction_metadata,
        )

    @staticmethod
    def _build_pdf_candidate_backends(
        *,
        source_file: RequirementSourceFile,
        resolved_pdf_backend: str,
    ) -> tuple[str, ...]:
        if source_file.type != "pdf":
            return (resolved_pdf_backend,)
        if resolved_pdf_backend == "hybrid":
            return (
                "pypdf",
                "pdftotext_layout",
                "pdfplumber",
                "procurement",
                "camelot",
                "docling",
                "opendataloader",
            )
        if resolved_pdf_backend == "opendataloader":
            return ("opendataloader", "pypdf")
        if resolved_pdf_backend == "mineru":
            return ("mineru", "pypdf")
        return (resolved_pdf_backend,)

    def _select_best_parse_candidate(
        self,
        *,
        candidates: list[UploadParseCandidate],
        preferred_backend: str,
    ) -> UploadParseCandidate:
        best_candidate: UploadParseCandidate | None = None
        best_score: float | None = None
        candidate_scores: list[tuple[str, float]] = []
        for candidate in candidates:
            score = self._score_parse_candidate(candidate)
            candidate_scores.append((candidate.backend, score))
            if best_candidate is None or best_score is None:
                best_candidate = candidate
                best_score = score
                continue
            if score > best_score + 1e-6:
                best_candidate = candidate
                best_score = score
                continue
            if abs(score - best_score) <= 1e-6 and candidate.backend == preferred_backend:
                best_candidate = candidate
                best_score = score

        if len(candidate_scores) > 1 and self._logger is not None and hasattr(self._logger, "info"):
            self._logger.info(
                "upload_requirement_search_pdf_backend_scored",
                extra={
                    "event": "upload_requirement_search_pdf_backend_scored",
                    "preferred_backend": preferred_backend,
                    "candidate_scores": [
                        {"backend": backend, "score": round(score, 4)}
                        for backend, score in candidate_scores
                    ],
                    "selected_backend": getattr(best_candidate, "backend", preferred_backend),
                },
            )
        if best_candidate is None:
            raise ValueError("Could not extract text from uploaded file")
        return best_candidate

    def _extract_uploaded_file_text(
        self,
        *,
        filename: str,
        content: bytes,
        pdf_backend: str | None = None,
    ) -> str:
        return self._extract_uploaded_file_payload(
            filename=filename,
            content=content,
            pdf_backend=pdf_backend,
            capture_to_last=True,
        ).text

    def _extract_uploaded_file_payload(
        self,
        *,
        filename: str,
        content: bytes,
        pdf_backend: str | None = None,
        strict_pdf_backend: str | None = None,
        capture_to_last: bool = True,
        ocr_cache: Any | None = None,
        ocr_cache_key: str | None = None,
    ) -> UploadExtractionPayload:
        if capture_to_last or self._extract_text_fn is not None:
            self._last_extracted_structured_document = None
            self._last_upload_extract_metadata = {}
        if self._extract_text_fn is not None:
            text = self._call_extract_text_fn(
                filename=filename,
                content=content,
                pdf_backend=pdf_backend,
            )
            metadata = dict(self._last_upload_extract_metadata)
            backend = str(pdf_backend or "").strip()
            if backend and not metadata:
                metadata = {"used_backend": backend, "attempted_backends": [backend], "backend_failures": {}}
            structured_document = self._last_extracted_structured_document
            payload = UploadExtractionPayload(
                text=str(text or ""),
                structured_document=structured_document,
                extraction_metadata=metadata,
            )
            if capture_to_last:
                self._last_extracted_structured_document = payload.structured_document
                self._last_upload_extract_metadata = dict(payload.extraction_metadata)
            return payload

        from src.files.extractor import (
            DocumentTextExtractor,
            UnsupportedFormatError,
            build_empty_extraction_error_message,
        )

        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED_UPLOAD_SUFFIXES:
            raise ValueError("Unsupported file type. Allowed: .pdf, .doc, .docx, .xls, .xlsx, .zip")
        resolved_pdf_backend = self._resolve_pdf_backend(pdf_backend)
        strict_pdf_backend_name = self._resolve_strict_pdf_backend(strict_pdf_backend)
        extractor_pdf_backend = strict_pdf_backend_name or resolved_pdf_backend
        if strict_pdf_backend_name:
            try_procurement_table_pdf = strict_pdf_backend_name == "procurement"
            try_pdfplumber_pdf = strict_pdf_backend_name == "pdfplumber"
            try_camelot_pdf = strict_pdf_backend_name == "camelot"
            try_docling_pdf = strict_pdf_backend_name == "docling"
            try_mineru_pdf = strict_pdf_backend_name == "mineru"
            try_opendataloader_pdf = strict_pdf_backend_name == "opendataloader"
            try_surya_pdf = strict_pdf_backend_name == "surya"
            try_pdftotext_layout_pdf = strict_pdf_backend_name == "pdftotext_layout"
        else:
            try_procurement_table_pdf = resolved_pdf_backend in {"procurement", "pdfplumber"}
            try_pdfplumber_pdf = resolved_pdf_backend in {"procurement", "pdfplumber"}
            try_camelot_pdf = resolved_pdf_backend == "camelot"
            try_docling_pdf = resolved_pdf_backend in {"docling", "hybrid"}
            try_mineru_pdf = resolved_pdf_backend == "mineru"
            try_opendataloader_pdf = resolved_pdf_backend == "opendataloader"
            try_surya_pdf = resolved_pdf_backend == "surya"
            try_pdftotext_layout_pdf = (
                resolved_pdf_backend
                in {
                    "opendataloader",
                    "procurement",
                    "pdfplumber",
                    "pdftotext",
                    "pdftotext_layout",
                    "hybrid",
                }
            )

        upload_dir = Path(getattr(self._settings, "download_dir", Path("."))) / "ui_uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                delete=False,
                dir=upload_dir,
                prefix="use_case_upload_",
                suffix=suffix,
            ) as handle:
                handle.write(content)
                temp_path = Path(handle.name)
            extractor = DocumentTextExtractor(
                logger=self._logger,
                enable_ocr_fallback=True,
                pdf_extraction_strategy="auto",
                try_procurement_table_pdf=try_procurement_table_pdf,
                try_pdfplumber_pdf=try_pdfplumber_pdf,
                try_camelot_pdf=try_camelot_pdf,
                try_docling_pdf=try_docling_pdf,
                try_mineru_pdf=try_mineru_pdf,
                try_opendataloader_pdf=try_opendataloader_pdf,
                try_surya_pdf=try_surya_pdf,
                try_pdftotext_layout_pdf=try_pdftotext_layout_pdf,
                strict_pdf_backend=strict_pdf_backend_name,
                ocr_cache=ocr_cache,
                ocr_cache_key=ocr_cache_key,
            )
            text = extractor.extract_text(temp_path)
            extraction_details = dict(getattr(extractor, "last_extraction_details", {}) or {})
            structured_document = getattr(extractor, "last_structured_document", None)
            metadata = {
                "file_type": suffix.lstrip("."),
                "used_backend": extraction_details.get("used_backend") or extractor_pdf_backend,
                "attempted_backends": list(extraction_details.get("attempted_backends") or [extractor_pdf_backend]),
                "backend_failures": dict(extraction_details.get("backend_failures") or {}),
                "text_length": int(extraction_details.get("text_length") or len(text)),
                "structured_archetype": getattr(structured_document, "archetype", None),
                "structured_row_count": len(getattr(structured_document, "rows", ()) or ()),
            }
            if not text.strip():
                empty_error = build_empty_extraction_error_message(
                    file_suffix=suffix,
                    extraction_details=extraction_details,
                )
                raise ValueError(empty_error or "Could not extract text from uploaded file")
            payload = UploadExtractionPayload(
                text=text,
                structured_document=structured_document,
                extraction_metadata=metadata,
            )
            if capture_to_last:
                self._last_extracted_structured_document = payload.structured_document
                self._last_upload_extract_metadata = dict(payload.extraction_metadata)
            return payload
        except (UnsupportedFormatError, RuntimeError) as exc:
            raise ValueError(f"Could not extract text from uploaded file: {exc}") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def _resolve_strict_pdf_backend(value: str | None) -> str | None:
        normalized = str(value or "").strip().lower()
        if not normalized:
            return None
        if normalized in {"classic", "pypdf"}:
            return "pypdf"
        if normalized in {"layout", "pdftotext"}:
            return "pdftotext_layout"
        if normalized not in SUPPORTED_UPLOAD_PDF_BACKENDS:
            raise ValueError(
                "strict_pdf_backend must be one of: pypdf, pdftotext_layout, pdfplumber, camelot, docling, mineru, opendataloader, surya, procurement"
            )
        if normalized == "hybrid":
            return None
        return normalized

    @staticmethod
    def _resolve_pdf_backend(value: str | None) -> str:
        normalized = str(value or "").strip().lower()
        if not normalized:
            return "hybrid"
        if normalized == "classic":
            return "pypdf"
        if normalized == "layout":
            return "pdftotext_layout"
        if normalized not in SUPPORTED_UPLOAD_PDF_BACKENDS:
            raise ValueError(
                "pdf_backend must be one of: pypdf, pdftotext_layout, pdfplumber, camelot, docling, mineru, opendataloader, surya, hybrid, procurement"
            )
        return normalized

    @staticmethod
    def _score_parse_candidate(candidate: UploadParseCandidate) -> float:
        return float(
            UploadRequirementSearchUseCase._score_parse_candidate_breakdown(candidate)[
                "computed_total"
            ]
        )

    @staticmethod
    def _score_parse_candidate_legacy(candidate: UploadParseCandidate) -> float:
        result = candidate.parse_result
        blocks = tuple(result.blocks)
        score = float(result.confidence or 0.0) * 20.0
        high_quality_blocks = tuple(
            block
            for block in blocks
            if not UploadRequirementSearchUseCase._is_low_quality_parse_candidate_block(block)
        )
        low_quality_block_count = max(0, len(blocks) - len(high_quality_blocks))

        score += min(len(high_quality_blocks), 12) * 8.0
        score -= low_quality_block_count * 10.0

        non_generic_count = sum(
            1
            for block in high_quality_blocks
            if str(block.product_type or "").strip() and str(block.product_type or "").strip() != GENERIC_PRODUCT_TYPE
        )
        score += min(non_generic_count, len(blocks)) * 3.0

        distinct_labels = {
            normalize_match_text(str(block.label or ""))
            for block in high_quality_blocks
            if normalize_match_text(str(block.label or ""))
        }
        score += min(len(distinct_labels), len(high_quality_blocks)) * 2.0

        concise_labels = sum(
            1
            for block in high_quality_blocks
            if UploadRequirementSearchUseCase._is_concise_technical_block_label(block.label)
        )
        score += concise_labels * 1.5

        structured_metadata = dict(getattr(candidate.structured_document, "metadata", {}) or {})
        extraction_metadata = dict(candidate.extraction_metadata or {})
        if (
            str(structured_metadata.get("extractor") or "").strip() == "pdftotext_layout"
            or str(extraction_metadata.get("used_backend") or "").strip() == "pdftotext_layout"
        ):
            row_count = len(getattr(candidate.structured_document, "rows", ()) or ())
            if row_count >= 3:
                # Ưu tiên cao hơn cho backend có khả năng giữ cấu trúc bảng (layout-aware).
                score += min(row_count, 40) * 8.0

        if UploadRequirementSearchUseCase._parse_result_has_non_technical_heading_block(result):
            score -= 80.0
        if blocks and UploadRequirementSearchUseCase._is_non_technical_block_label(blocks[0].label):
            score -= 50.0
        if len(blocks) <= 2 and UploadRequirementSearchUseCase._text_looks_like_markdown_table(result.raw_text):
            score -= 35.0
        if len(blocks) >= 3 and UploadRequirementSearchUseCase._text_looks_like_markdown_table(result.raw_text):
            score += 10.0

        return score

    @staticmethod
    def _score_parse_candidate_breakdown(candidate: UploadParseCandidate) -> dict[str, float | int]:
        result = candidate.parse_result
        blocks = tuple(result.blocks)
        high_quality_blocks = tuple(
            block
            for block in blocks
            if not UploadRequirementSearchUseCase._is_low_quality_parse_candidate_block(block)
        )
        low_quality_block_count = max(0, len(blocks) - len(high_quality_blocks))

        confidence_component = float(result.confidence or 0.0) * 20.0
        high_quality_bonus = min(len(high_quality_blocks), 12) * 8.0
        low_quality_penalty = -low_quality_block_count * 10.0

        non_generic_count = sum(
            1
            for block in high_quality_blocks
            if str(block.product_type or "").strip()
            and str(block.product_type or "").strip() != GENERIC_PRODUCT_TYPE
        )
        product_type_bonus = min(non_generic_count, len(blocks)) * 3.0

        distinct_labels = {
            normalize_match_text(str(block.label or ""))
            for block in high_quality_blocks
            if normalize_match_text(str(block.label or ""))
        }
        distinct_label_bonus = min(len(distinct_labels), len(high_quality_blocks)) * 2.0

        concise_label_count = sum(
            1
            for block in high_quality_blocks
            if UploadRequirementSearchUseCase._is_concise_technical_block_label(block.label)
        )
        concise_label_bonus = concise_label_count * 1.5

        technical_detail_blocks = tuple(
            block
            for block in high_quality_blocks
            if UploadRequirementSearchUseCase._parse_candidate_block_has_technical_detail(block)
        )
        technical_detail_bonus = min(len(technical_detail_blocks), 12) * 4.0
        sparse_detail_block_count = max(0, len(high_quality_blocks) - len(technical_detail_blocks))
        sparse_detail_penalty = -sparse_detail_block_count * 6.0

        technical_section_heading_count = UploadRequirementSearchUseCase._technical_spec_section_heading_count(
            result.raw_text
        )
        section_count_alignment_penalty = 0.0
        if technical_section_heading_count >= 3:
            section_count_alignment_penalty = -min(
                abs(len(high_quality_blocks) - technical_section_heading_count) * 6.0,
                90.0,
            )

        structured_metadata = dict(getattr(candidate.structured_document, "metadata", {}) or {})
        extraction_metadata = dict(candidate.extraction_metadata or {})
        row_count = len(getattr(candidate.structured_document, "rows", ()) or ())
        pdftotext_layout_bonus = 0.0
        if (
            str(structured_metadata.get("extractor") or "").strip() == "pdftotext_layout"
            or str(extraction_metadata.get("used_backend") or "").strip() == "pdftotext_layout"
        ) and row_count >= 3:
            pdftotext_layout_bonus = min(row_count, 40) * 8.0

        nontechnical_heading_penalty = (
            -80.0
            if UploadRequirementSearchUseCase._parse_result_has_non_technical_heading_block(result)
            else 0.0
        )
        first_label_penalty = (
            -50.0
            if blocks and UploadRequirementSearchUseCase._is_non_technical_block_label(blocks[0].label)
            else 0.0
        )
        markdown_low_penalty = (
            -35.0
            if len(blocks) <= 2 and UploadRequirementSearchUseCase._text_looks_like_markdown_table(result.raw_text)
            else 0.0
        )
        markdown_many_bonus = (
            10.0
            if len(blocks) >= 3 and UploadRequirementSearchUseCase._text_looks_like_markdown_table(result.raw_text)
            else 0.0
        )

        computed_total = sum(
            (
                confidence_component,
                high_quality_bonus,
                low_quality_penalty,
                product_type_bonus,
                distinct_label_bonus,
                concise_label_bonus,
                technical_detail_bonus,
                sparse_detail_penalty,
                section_count_alignment_penalty,
                pdftotext_layout_bonus,
                nontechnical_heading_penalty,
                first_label_penalty,
                markdown_low_penalty,
                markdown_many_bonus,
            )
        )
        return {
            "confidence": float(result.confidence or 0.0),
            "confidence_component": confidence_component,
            "block_count": len(blocks),
            "high_quality_block_count": len(high_quality_blocks),
            "high_quality_bonus": high_quality_bonus,
            "low_quality_block_count": low_quality_block_count,
            "low_quality_penalty": low_quality_penalty,
            "non_generic_block_count": non_generic_count,
            "product_type_bonus": product_type_bonus,
            "distinct_label_count": len(distinct_labels),
            "distinct_label_bonus": distinct_label_bonus,
            "concise_label_count": concise_label_count,
            "concise_label_bonus": concise_label_bonus,
            "technical_detail_block_count": len(technical_detail_blocks),
            "technical_detail_bonus": technical_detail_bonus,
            "sparse_detail_block_count": sparse_detail_block_count,
            "sparse_detail_penalty": sparse_detail_penalty,
            "technical_section_heading_count": technical_section_heading_count,
            "section_count_alignment_penalty": section_count_alignment_penalty,
            "structured_row_count": row_count,
            "pdftotext_layout_bonus": pdftotext_layout_bonus,
            "nontechnical_heading_penalty": nontechnical_heading_penalty,
            "first_label_penalty": first_label_penalty,
            "markdown_low_penalty": markdown_low_penalty,
            "markdown_many_bonus": markdown_many_bonus,
            "computed_total": computed_total,
        }

    @staticmethod
    def _is_low_quality_parse_candidate_block(block: ParsedRequirementBlock) -> bool:
        label = str(getattr(block, "label", "") or "").strip()
        product_type = str(getattr(block, "product_type", "") or "").strip() or GENERIC_PRODUCT_TYPE
        text = str(getattr(block, "display_technical_spec_text", "") or getattr(block, "technical_spec_text", "") or "").strip()
        normalized_label = UploadRequirementSearchUseCase._normalize_upload_score_text(label)

        if not label:
            return True
        if UploadRequirementSearchUseCase._is_quantity_only_parse_candidate_block(block):
            return True
        if UploadRequirementSearchUseCase._is_non_technical_block_label(label):
            return True
        if TbmtDeviceMatcher._looks_like_spec_continuation_label(label):
            return True
        if TbmtDeviceMatcher.should_exclude_device_block(
            label=label,
            text=text,
            product_type=product_type,
        ):
            return True
        if any(term in normalized_label for term in _UPLOAD_SERVICE_BLOCK_TERMS):
            return True
        if product_type == GENERIC_PRODUCT_TYPE and len(label.split()) >= 14:
            return True
        return False

    @staticmethod
    def _normalize_upload_score_text(value: object) -> str:
        return normalize_match_text(str(value or "")).replace("đ", "d").replace("Đ", "d")

    @staticmethod
    def _is_quantity_only_parse_candidate_block(block: ParsedRequirementBlock) -> bool:
        label = UploadRequirementSearchUseCase._normalize_upload_score_text(
            getattr(block, "label", "") or ""
        )
        text = str(
            getattr(block, "display_technical_spec_text", "")
            or getattr(block, "technical_spec_text", "")
            or ""
        )
        informative_lines: list[str] = []
        for raw_line in text.splitlines():
            normalized_line = UploadRequirementSearchUseCase._normalize_upload_score_text(raw_line)
            normalized_line = re.sub(r"^[-+*]\s*", "", normalized_line).strip()
            normalized_line = re.sub(r"^\d+\s+", "", normalized_line).strip()
            if not normalized_line or normalized_line == label:
                continue
            informative_lines.append(normalized_line)
        if not informative_lines:
            return False
        return all(
            _UPLOAD_QUANTITY_ONLY_LINE_PATTERN.fullmatch(line) is not None
            for line in informative_lines
        )

    @staticmethod
    def _parse_candidate_block_has_technical_detail(block: ParsedRequirementBlock) -> bool:
        if UploadRequirementSearchUseCase._is_quantity_only_parse_candidate_block(block):
            return False
        text = str(
            getattr(block, "display_technical_spec_text", "")
            or getattr(block, "technical_spec_text", "")
            or ""
        )
        normalized_text = UploadRequirementSearchUseCase._normalize_upload_score_text(text)
        normalized_lines = [
            UploadRequirementSearchUseCase._normalize_upload_score_text(line)
            for line in text.splitlines()
            if str(line or "").strip()
        ]
        useful_lines = [
            line
            for line in normalized_lines
            if line and _UPLOAD_QUANTITY_ONLY_LINE_PATTERN.fullmatch(line) is None
        ]
        useful_text = " ".join(useful_lines).strip() or normalized_text
        if len(useful_text) >= 80:
            return True
        if any(term in useful_text for term in _UPLOAD_TECHNICAL_DETAIL_TERMS):
            return True
        if len(useful_lines) >= 2 and re.search(r"\d", useful_text):
            return True
        return False

    @staticmethod
    def _technical_spec_section_heading_count(raw_text: str | None) -> int:
        headings: list[str] = []
        in_technical_table = False
        for raw_line in str(raw_text or "").splitlines():
            normalized_line = UploadRequirementSearchUseCase._normalize_upload_score_text(raw_line)
            if "bang thong so ky thuat" in normalized_line:
                in_technical_table = True
                continue
            if not in_technical_table:
                continue
            if normalized_line.startswith("1.3") or "cac yeu cau khac" in normalized_line:
                break
            match = _UPLOAD_ROMAN_HEADING_PATTERN.match(normalized_line)
            if not match:
                continue
            label = str(match.group("label") or "").strip()
            if not any(term in label for term in _UPLOAD_TECHNICAL_SECTION_DEVICE_TERMS):
                continue
            if label not in headings:
                headings.append(label)
        return len(headings)

    def _apply_selected_parse_candidate(
        self,
        *,
        selected: UploadParseCandidate,
        all_candidates: list[UploadParseCandidate],
        requested_backend: str,
    ) -> None:
        attempted_backends: list[str] = []
        backend_failures: dict[str, Any] = {}
        for candidate in all_candidates:
            metadata = dict(candidate.extraction_metadata or {})
            attempts = list(metadata.get("attempted_backends") or [candidate.backend])
            for backend in attempts:
                backend_text = str(backend or "").strip()
                if backend_text and backend_text not in attempted_backends:
                    attempted_backends.append(backend_text)
            for backend, error in dict(metadata.get("backend_failures") or {}).items():
                backend_key = str(backend or "").strip()
                if backend_key and backend_key not in backend_failures:
                    backend_failures[backend_key] = error
            for backend, error in dict(metadata.get("candidate_backend_failures") or {}).items():
                backend_key = str(backend or "").strip()
                if backend_key and backend_key not in backend_failures:
                    backend_failures[backend_key] = error

        merged_metadata = dict(selected.extraction_metadata or {})
        merged_metadata["file_type"] = merged_metadata.get("file_type") or "pdf"
        merged_metadata["used_backend"] = merged_metadata.get("used_backend") or selected.backend
        merged_metadata["attempted_backends"] = attempted_backends or [selected.backend]
        merged_metadata["backend_failures"] = backend_failures
        merged_metadata["evaluated_backends"] = list(
            merged_metadata.get("all_candidate_backends") or [candidate.backend for candidate in all_candidates]
        )
        merged_metadata.pop("all_candidate_backends", None)
        merged_metadata.pop("candidate_backend_failures", None)
        merged_metadata["selected_backend"] = selected.backend
        if len(all_candidates) > 1:
            merged_metadata["backend_selection_mode"] = "score_and_pick"
            merged_metadata["requested_backend"] = requested_backend
        merged_metadata["text_length"] = int(
            merged_metadata.get("text_length") or len(selected.parse_result.raw_text or "")
        )
        merged_metadata["structured_archetype"] = getattr(selected.structured_document, "archetype", None)
        merged_metadata["structured_row_count"] = len(getattr(selected.structured_document, "rows", ()) or ())

        self._last_extracted_structured_document = selected.structured_document
        self._last_upload_extract_metadata = merged_metadata
        callback_owner = getattr(self._extract_text_fn, "__self__", None)
        if callback_owner is not None:
            setattr(callback_owner, "_last_upload_structured_document", selected.structured_document)
            setattr(callback_owner, "_last_upload_extract_metadata", dict(merged_metadata))

    @staticmethod
    def _parse_result_has_non_technical_heading_block(parse_result: RequirementParseResult) -> bool:
        for block in parse_result.blocks:
            text = str(block.display_technical_spec_text or block.technical_spec_text or "")[:600]
            if UploadRequirementSearchUseCase._is_non_technical_block_label(block.label):
                return True
            if UploadRequirementSearchUseCase._contains_non_technical_heading_terms(text):
                return True
        return False

    @staticmethod
    def _contains_non_technical_heading_terms(value: str | None) -> bool:
        normalized = normalize_match_text(str(value or ""))
        if not normalized:
            return False
        return any(term in normalized for term in _UPLOAD_NON_TECH_BLOCK_TERMS)

    @staticmethod
    def _is_non_technical_block_label(value: str | None) -> bool:
        label = str(value or "").strip()
        if not label:
            return True
        if label.lstrip().startswith("#"):
            return True
        return UploadRequirementSearchUseCase._contains_non_technical_heading_terms(label)

    @staticmethod
    def _is_concise_technical_block_label(value: str | None) -> bool:
        label = str(value or "").strip()
        if not label or UploadRequirementSearchUseCase._is_non_technical_block_label(label):
            return False
        return 1 <= len(label.split()) <= 8

    @staticmethod
    def _text_looks_like_markdown_table(value: str | None) -> bool:
        text = str(value or "").strip()
        if not text:
            return False
        line_count = sum(1 for line in text.splitlines() if _UPLOAD_MARKDOWN_TABLE_LINE_PATTERN.match(line))
        return line_count >= 4

    def _call_extract_text_fn(
        self,
        *,
        filename: str,
        content: bytes,
        pdf_backend: str | None,
    ) -> str:
        if self._extract_text_fn is None:
            return ""
        supports_pdf_backend = False
        try:
            signature = inspect.signature(self._extract_text_fn)
        except (TypeError, ValueError):
            supports_pdf_backend = False
        else:
            supports_pdf_backend = "pdf_backend" in signature.parameters or any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                for parameter in signature.parameters.values()
            )
        if supports_pdf_backend:
            result = self._extract_text_fn(
                filename=filename,
                content=content,
                pdf_backend=pdf_backend,
            )
        else:
            result = self._extract_text_fn(filename=filename, content=content)

        self._capture_structured_document_from_extract_result(result=result)
        self._capture_extract_metadata_from_extract_result(result=result, pdf_backend=pdf_backend)
        if isinstance(result, dict):
            return str(result.get("text") or result.get("raw_text") or result.get("content") or "")
        return str(result or "")

    def _capture_structured_document_from_extract_result(self, *, result: Any) -> None:
        if isinstance(result, dict):
            candidate = result.get("structured_document")
            if isinstance(candidate, StructuredDocument):
                self._last_extracted_structured_document = candidate
            return

        callback_owner = getattr(self._extract_text_fn, "__self__", None)
        candidate = getattr(callback_owner, "_last_upload_structured_document", None)
        if isinstance(candidate, StructuredDocument):
            self._last_extracted_structured_document = candidate

    def _capture_extract_metadata_from_extract_result(self, *, result: Any, pdf_backend: str | None) -> None:
        if isinstance(result, dict):
            metadata = dict(result.get("extraction_metadata") or {})
            if metadata:
                self._last_upload_extract_metadata = metadata
                return

        callback_owner = getattr(self._extract_text_fn, "__self__", None)
        metadata = dict(getattr(callback_owner, "_last_upload_extract_metadata", {}) or {})
        if metadata:
            self._last_upload_extract_metadata = metadata
            return

        backend = str(pdf_backend or "").strip()
        if backend:
            self._last_upload_extract_metadata = {
                "used_backend": backend,
                "attempted_backends": [backend],
                "backend_failures": {},
            }

    def _search_requirement_blocks(
        self,
        *,
        parse_result: RequirementParseResult,
        supplier: str | None,
        min_score: float,
        top_k: int,
    ) -> tuple[dict[str, Any], ...]:
        blocks = list(parse_result.blocks)
        if not blocks:
            return ()

        def process_block(position: int, block: ParsedRequirementBlock) -> tuple[int, dict[str, Any]]:
            return position, self._search_requirement_block(
                block=block,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
                request_id=parse_result.request_id,
            )

        configured_max_workers = max(
            1,
            int(
                getattr(
                    self._settings,
                    "upload_requirement_block_max_workers",
                    UPLOAD_REQUIREMENT_BLOCK_MAX_WORKERS,
                )
                or UPLOAD_REQUIREMENT_BLOCK_MAX_WORKERS
            ),
        )
        max_workers = min(configured_max_workers, len(blocks))
        if max_workers <= 1:
            return tuple(process_block(position, block)[1] for position, block in enumerate(blocks))

        ordered_results: list[dict[str, Any] | None] = [None] * len(blocks)
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="upload-requirement-search") as executor:
            future_to_position = {
                executor.submit(process_block, position, block): position
                for position, block in enumerate(blocks)
            }
            for future in as_completed(future_to_position):
                position, payload = future.result()
                ordered_results[position] = payload
        return tuple(item for item in ordered_results if item is not None)

    def _resolve_final_spec_text_max_workers(self, candidate_count: int) -> int:
        if candidate_count <= 0:
            return 1
        configured = getattr(self._settings, "upload_requirement_final_spec_max_workers", 4)
        try:
            max_workers = int(configured or 1)
        except (TypeError, ValueError):
            max_workers = 1
        return min(max(1, max_workers), candidate_count)

    @staticmethod
    def _build_extract_only_block_results(
        *,
        parse_result: RequirementParseResult,
    ) -> tuple[dict[str, Any], ...]:
        output: list[dict[str, Any]] = []
        for block in parse_result.blocks:
            output.append(
                {
                    "device_row": {
                        "index": block.index,
                        "device_name": block.label,
                        "product_type": block.product_type,
                        "technical_spec_text": block.technical_spec_text,
                        "display_technical_spec_text": block.display_technical_spec_text,
                        "requirement_schema": block.schema.to_dict(),
                        **UploadRequirementSearchUseCase._build_block_llm_display_metadata(block),
                        "requirement_match_count": 0,
                        "datasheets": [],
                        "extract_only": True,
                    },
                    "items": [],
                }
            )
        return tuple(output)

    def _search_requirement_block(
        self,
        *,
        block: ParsedRequirementBlock,
        supplier: str | None,
        min_score: float,
        top_k: int,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        block_started_at = time.perf_counter()
        retrieval_top_k = max(1, int(top_k))
        if str(block.product_type or "").strip() in {"Video recorder", "Storage device"}:
            retrieval_top_k = max(retrieval_top_k, 20)
        elif str(block.product_type or "").strip() == "Camera":
            retrieval_top_k = max(retrieval_top_k, 10)
        retrieval_started_at = time.perf_counter()
        retrieval_result = self._search_datasheets_by_requirement_block(
            block=block,
            supplier=supplier,
            min_score=min_score,
            top_k=retrieval_top_k,
            request_id=request_id,
        )
        retrieval_elapsed_seconds = self._elapsed_seconds(retrieval_started_at)
        datasheet_content_map = dict(retrieval_result.datasheet_content_map)
        datasheet_raw_text_map = dict(retrieval_result.datasheet_raw_text_map)
        datasheet_structured_spec_map = dict(retrieval_result.datasheet_structured_spec_map)
        datasheet_normalized_spec_map = dict(retrieval_result.datasheet_normalized_spec_map)
        normalized_block_product_type = normalize_match_text(block.product_type)

        datasheet_urls = [
            item.datasheet_url
            for item in retrieval_result.matches
            if self._normalize_datasheet_url(item.datasheet_url)
        ]
        prefetch_elapsed_seconds = 0.0
        if self._prefetch_datasheet_contents_fn is not None:
            prefetch_started_at = time.perf_counter()
            datasheet_content_map = self._prefetch_datasheet_contents_fn(
                urls=datasheet_urls,
                datasheet_content_map=datasheet_content_map,
                datasheet_raw_text_map=datasheet_raw_text_map,
                datasheet_structured_spec_map=datasheet_structured_spec_map,
                datasheet_normalized_spec_map=datasheet_normalized_spec_map,
            )
            prefetch_elapsed_seconds = self._elapsed_seconds(prefetch_started_at)

        ranked_candidates: list[dict[str, Any]] = []
        candidate_evidence_map: dict[int, dict[str, Any]] = {}
        candidate_loop_started_at = time.perf_counter()
        for candidate_rank, match in enumerate(retrieval_result.matches, start=1):
            candidate_started_at = time.perf_counter()
            active_candidate_step = "normalize_url"
            step_started_at = time.perf_counter()
            normalized_url = ""
            context_elapsed_seconds = 0.0
            evaluate_elapsed_seconds = 0.0
            spec_text_elapsed_seconds = 0.0
            display_name_elapsed_seconds = 0.0
            quality_metadata_elapsed_seconds = 0.0
            try:
                normalized_url = self._normalize_datasheet_url(match.datasheet_url)
                self._log_info(
                    "upload_requirement_search_candidate_started",
                    request_id=request_id,
                    block_index=block.index,
                    block_label=block.label,
                    product_type=block.product_type,
                    candidate_rank=candidate_rank,
                    raw_match_count=len(retrieval_result.matches),
                    datasheet_url=match.datasheet_url,
                    normalized_url=normalized_url,
                    vector_key=match.vector_key,
                    candidate_product_type=match.product_type,
                    product_name=match.product_name,
                    supplier=match.supplier,
                    score=round(float(match.score or 0.0), 6),
                    stored_preview_text_chars=len(datasheet_content_map.get(normalized_url, "") or ""),
                    stored_raw_text_chars=len(datasheet_raw_text_map.get(normalized_url, "") or ""),
                    stored_structured_spec_count=len(datasheet_structured_spec_map.get(normalized_url, []) or []),
                    stored_normalized_spec_count=len(datasheet_normalized_spec_map.get(normalized_url, []) or []),
                )
                active_candidate_step = "resolve_context"
                step_started_at = time.perf_counter()
                candidate_context = resolve_candidate_datasheet_context(
                    datasheet_url=match.datasheet_url,
                    normalized_url=normalized_url,
                    product_type=(match.product_type or block.product_type or "").strip() or None,
                    datasheet_content_map=datasheet_content_map,
                    datasheet_raw_text_map=datasheet_raw_text_map,
                    datasheet_structured_spec_map=datasheet_structured_spec_map,
                    datasheet_normalized_spec_map=datasheet_normalized_spec_map,
                )
                context_elapsed_seconds = self._elapsed_seconds(step_started_at)

                active_candidate_step = "evaluate_match"
                step_started_at = time.perf_counter()
                evaluation = self._matcher.evaluate(
                    schema=block.schema,
                    candidate_normalized_specs=candidate_context.normalized_specs,
                )
                evaluation_payload = evaluation.to_dict()
                evaluation_payload["explicit_required_evidence_count"] = sum(
                    1
                    for detail in (evaluation_payload.get("details") or [])
                    if str(detail.get("status") or "").strip() in {"matched", "mismatched"}
                )
                evaluate_elapsed_seconds = self._elapsed_seconds(step_started_at)

                retrieval_spec_text = ""

                active_candidate_step = "resolve_display_name"
                step_started_at = time.perf_counter()
                display_product_name = resolve_datasheet_display_product_name(
                    product_name=match.product_name,
                    supplier=match.supplier,
                    datasheet_content=candidate_context.preview_text,
                )
                display_name_elapsed_seconds = self._elapsed_seconds(step_started_at)

                candidate_evidence_key = len(candidate_evidence_map) + 1
                candidate_evidence_map[candidate_evidence_key] = {
                    "technical_spec_text": block.display_technical_spec_text or block.technical_spec_text,
                    "datasheet_content": candidate_context.preview_text,
                    "datasheet_raw_text": candidate_context.raw_text,
                    "structured_specs": candidate_context.structured_specs,
                    "normalized_specs": candidate_context.normalized_specs,
                    "requirement_schema": block.schema,
                    "preview_text_chars": len(candidate_context.preview_text or ""),
                    "raw_text_chars": len(candidate_context.raw_text or ""),
                    "structured_spec_count": len(candidate_context.structured_specs or []),
                    "normalized_spec_count": len(candidate_context.normalized_specs or []),
                }
                candidate_payload = {
                    "vector_key": match.vector_key,
                    "product_type": match.product_type,
                    "supplier": match.supplier,
                    "product_name": display_product_name,
                    "datasheet_url": match.datasheet_url,
                    "source": "xnk" if self._is_xnk_spec_url(match.datasheet_url) else "datasheet",
                    "retrieval_spec_text": retrieval_spec_text,
                    "score": round(float(match.score or 0.0), 6),
                    "match": evaluation_payload,
                    "_candidate_evidence_key": candidate_evidence_key,
                    "_dahua_priority": self._dahua_candidate_priority(
                        datasheet_url=match.datasheet_url,
                        supplier=match.supplier,
                        product_name=display_product_name,
                        datasheet_content=" ".join(
                            value
                            for value in (
                                candidate_context.preview_text,
                                candidate_context.raw_text[:1200] if candidate_context.raw_text else "",
                            )
                            if value
                        ),
                    ),
                }
                if normalized_block_product_type == "camera":
                    active_candidate_step = "camera_quality_metadata"
                    step_started_at = time.perf_counter()
                    candidate_payload.update(
                        self._build_camera_candidate_quality_metadata(
                            candidate_product_type=match.product_type,
                            product_name=display_product_name,
                            datasheet_url=match.datasheet_url,
                            datasheet_content=candidate_context.preview_text,
                            raw_text=candidate_context.raw_text,
                            retrieval_spec_text=retrieval_spec_text,
                            structured_specs=candidate_context.structured_specs,
                            normalized_specs=candidate_context.normalized_specs,
                        )
                    )
                    quality_metadata_elapsed_seconds = self._elapsed_seconds(step_started_at)
                elif normalized_block_product_type == "cable":
                    active_candidate_step = "cable_quality_metadata"
                    step_started_at = time.perf_counter()
                    candidate_payload.update(
                        self._build_cable_candidate_quality_metadata(
                            candidate_product_type=match.product_type,
                            product_name=display_product_name,
                            datasheet_url=match.datasheet_url,
                            datasheet_content=candidate_context.preview_text,
                            raw_text=candidate_context.raw_text,
                            retrieval_spec_text=retrieval_spec_text,
                            structured_specs=candidate_context.structured_specs,
                            normalized_specs=candidate_context.normalized_specs,
                        )
                    )
                    quality_metadata_elapsed_seconds = self._elapsed_seconds(step_started_at)
                ranked_candidates.append(candidate_payload)
                self._log_info(
                    "upload_requirement_search_candidate_timed",
                    request_id=request_id,
                    block_index=block.index,
                    block_label=block.label,
                    product_type=block.product_type,
                    candidate_rank=candidate_rank,
                    raw_match_count=len(retrieval_result.matches),
                    datasheet_url=match.datasheet_url,
                    normalized_url=normalized_url,
                    vector_key=match.vector_key,
                    candidate_product_type=match.product_type,
                    product_name=display_product_name,
                    supplier=match.supplier,
                    score=round(float(match.score or 0.0), 6),
                    preview_text_chars=len(candidate_context.preview_text or ""),
                    raw_text_chars=len(candidate_context.raw_text or ""),
                    structured_spec_count=len(candidate_context.structured_specs or []),
                    normalized_spec_count=len(candidate_context.normalized_specs or []),
                    retrieval_spec_chars=len(retrieval_spec_text or ""),
                    spec_text_deferred=True,
                    matched_constraints=int(evaluation_payload.get("matched_constraints") or 0),
                    missing_constraints=int(evaluation_payload.get("missing_constraints") or 0),
                    mismatched_constraints=int(evaluation_payload.get("mismatched_constraints") or 0),
                    passed=bool(evaluation_payload.get("passed")),
                    fully_matched=bool(evaluation_payload.get("fully_matched")),
                    candidate_class=(
                        candidate_payload.get("_camera_candidate_class")
                        or candidate_payload.get("_cable_candidate_class")
                    ),
                    context_elapsed_seconds=context_elapsed_seconds,
                    evaluate_elapsed_seconds=evaluate_elapsed_seconds,
                    spec_text_elapsed_seconds=spec_text_elapsed_seconds,
                    display_name_elapsed_seconds=display_name_elapsed_seconds,
                    quality_metadata_elapsed_seconds=quality_metadata_elapsed_seconds,
                    elapsed_seconds=self._elapsed_seconds(candidate_started_at),
                )
            except Exception as exc:
                self._log_info(
                    "upload_requirement_search_candidate_failed",
                    request_id=request_id,
                    block_index=block.index,
                    block_label=block.label,
                    product_type=block.product_type,
                    candidate_rank=candidate_rank,
                    raw_match_count=len(retrieval_result.matches),
                    datasheet_url=match.datasheet_url,
                    normalized_url=normalized_url,
                    vector_key=match.vector_key,
                    candidate_product_type=match.product_type,
                    failed_step=active_candidate_step,
                    failed_step_elapsed_seconds=self._elapsed_seconds(step_started_at),
                    elapsed_seconds=self._elapsed_seconds(candidate_started_at),
                    error=str(exc),
                )
                raise

        candidate_loop_elapsed_seconds = self._elapsed_seconds(candidate_loop_started_at)
        postprocess_started_at = time.perf_counter()
        pre_filter_candidate_count = len(ranked_candidates)
        ranked_candidates.sort(
            key=lambda item: (
                bool(item["match"].get("fully_matched")),
                int(item["match"]["matched_constraints"]),
                int(item["match"].get("explicit_required_evidence_count") or 0),
                bool(item["match"]["passed"]),
                not bool(item["match"].get("has_unknown_constraints")),
                -int(item["match"]["missing_constraints"]),
                -int(item["match"]["mismatched_constraints"]),
                -int(item["match"]["exclusion_violations"]),
                float(item.get("_dahua_priority") or 0.0),
                float(item["match"]["soft_score"]),
                float(item["match"].get("evidence_quality") or 0.0),
                float(item["score"]),
            ),
            reverse=True,
        )
        sort_elapsed_seconds = self._elapsed_seconds(postprocess_started_at)
        document_filter_started_at = time.perf_counter()
        ranked_candidates = [
            item
            for item in ranked_candidates
            if self._is_document_like_datasheet_url(item.get("datasheet_url"))
        ]
        document_filter_elapsed_seconds = self._elapsed_seconds(document_filter_started_at)
        document_like_candidate_count = len(ranked_candidates)
        type_filter_started_at = time.perf_counter()
        if normalized_block_product_type == "camera":
            ranked_candidates = self._filter_camera_ranked_candidates(ranked_candidates)
        elif normalized_block_product_type == "cable":
            ranked_candidates = self._filter_cable_ranked_candidates(
                ranked_candidates,
                block_label=block.label,
                block_text=block.display_technical_spec_text or block.technical_spec_text,
            )
        type_filter_elapsed_seconds = self._elapsed_seconds(type_filter_started_at)
        type_filtered_candidate_count = len(ranked_candidates)
        alignment_filter_started_at = time.perf_counter()
        has_positive_constraint_alignment = any(
            max(0, int((item.get("match") or {}).get("matched_constraints") or 0)) > 0
            for item in ranked_candidates
        )
        if has_positive_constraint_alignment:
            positive_candidates = [
                item
                for item in ranked_candidates
                if (
                    max(0, int((item.get("match") or {}).get("matched_constraints") or 0)) > 0
                    or max(0, int((item.get("match") or {}).get("total_constraints") or 0)) == 0
                )
            ]
            if positive_candidates:
                ranked_candidates = positive_candidates
        alignment_filter_elapsed_seconds = self._elapsed_seconds(alignment_filter_started_at)
        aligned_candidate_count = len(ranked_candidates)
        ranked_candidates = ranked_candidates[: max(1, int(top_k))]
        postprocess_elapsed_seconds = self._elapsed_seconds(postprocess_started_at)

        final_spec_text_started_at = time.perf_counter()
        final_spec_max_workers = self._resolve_final_spec_text_max_workers(len(ranked_candidates))

        def build_final_spec_payload(final_candidate_rank: int, item: dict[str, Any]) -> dict[str, Any]:
            evidence_key = int(item.get("_candidate_evidence_key") or 0)
            evidence_payload = candidate_evidence_map.get(evidence_key)
            if evidence_payload is None:
                return {
                    "final_candidate_rank": final_candidate_rank,
                    "item": item,
                    "evidence_payload": None,
                    "retrieval_spec_text": item.get("retrieval_spec_text") or "",
                    "elapsed_seconds": 0.0,
                    "error": None,
                }
            candidate_spec_started_at = time.perf_counter()
            try:
                retrieval_spec_text = build_candidate_datasheet_spec_text(
                    technical_spec_text=str(evidence_payload.get("technical_spec_text") or ""),
                    datasheet_content=str(evidence_payload.get("datasheet_content") or ""),
                    datasheet_raw_text=str(evidence_payload.get("datasheet_raw_text") or ""),
                    structured_specs=evidence_payload.get("structured_specs"),
                    normalized_specs=evidence_payload.get("normalized_specs"),
                    requirement_schema=evidence_payload.get("requirement_schema"),
                )
            except Exception as exc:
                return {
                    "final_candidate_rank": final_candidate_rank,
                    "item": item,
                    "evidence_payload": evidence_payload,
                    "retrieval_spec_text": "",
                    "elapsed_seconds": self._elapsed_seconds(candidate_spec_started_at),
                    "error": exc,
                }
            return {
                "final_candidate_rank": final_candidate_rank,
                "item": item,
                "evidence_payload": evidence_payload,
                "retrieval_spec_text": retrieval_spec_text,
                "elapsed_seconds": self._elapsed_seconds(candidate_spec_started_at),
                "error": None,
            }

        def apply_final_spec_payload(payload: dict[str, Any]) -> None:
            item = payload["item"]
            evidence_payload = payload.get("evidence_payload")
            if evidence_payload is None:
                return
            error = payload.get("error")
            if error is not None:
                self._log_info(
                    "upload_requirement_search_candidate_spec_text_failed",
                    request_id=request_id,
                    block_index=block.index,
                    block_label=block.label,
                    product_type=block.product_type,
                    final_candidate_rank=payload["final_candidate_rank"],
                    datasheet_url=item.get("datasheet_url"),
                    vector_key=item.get("vector_key"),
                    product_name=item.get("product_name"),
                    elapsed_seconds=payload["elapsed_seconds"],
                    error=str(error),
                )
                raise error
            retrieval_spec_text = str(payload.get("retrieval_spec_text") or "")
            item["retrieval_spec_text"] = retrieval_spec_text
            self._log_info(
                "upload_requirement_search_candidate_spec_text_timed",
                request_id=request_id,
                block_index=block.index,
                block_label=block.label,
                product_type=block.product_type,
                final_candidate_rank=payload["final_candidate_rank"],
                datasheet_url=item.get("datasheet_url"),
                vector_key=item.get("vector_key"),
                product_name=item.get("product_name"),
                score=item.get("score"),
                preview_text_chars=int(evidence_payload.get("preview_text_chars") or 0),
                raw_text_chars=int(evidence_payload.get("raw_text_chars") or 0),
                structured_spec_count=int(evidence_payload.get("structured_spec_count") or 0),
                normalized_spec_count=int(evidence_payload.get("normalized_spec_count") or 0),
                retrieval_spec_chars=len(retrieval_spec_text),
                elapsed_seconds=payload["elapsed_seconds"],
            )

        if final_spec_max_workers <= 1 or len(ranked_candidates) <= 1:
            for final_candidate_rank, item in enumerate(ranked_candidates, start=1):
                apply_final_spec_payload(build_final_spec_payload(final_candidate_rank, item))
        else:
            with ThreadPoolExecutor(
                max_workers=final_spec_max_workers,
                thread_name_prefix="upload-final-spec",
            ) as executor:
                future_to_rank = {
                    executor.submit(build_final_spec_payload, final_candidate_rank, item): final_candidate_rank
                    for final_candidate_rank, item in enumerate(ranked_candidates, start=1)
                }
                for future in as_completed(future_to_rank):
                    apply_final_spec_payload(future.result())
        final_spec_text_elapsed_seconds = self._elapsed_seconds(final_spec_text_started_at)

        datasheets = [
            {
                "url": item["datasheet_url"],
                "datasheet_spec_text": item["retrieval_spec_text"],
                "source": item["source"],
                "score": item["score"],
                "supplier": item["supplier"],
                "product_name": item["product_name"],
                "vector_key": item["vector_key"],
                "match": item["match"],
            }
            for item in ranked_candidates
        ]
        flattened_items = [
            {
                "device_index": block.index,
                "device_name": block.label,
                "technical_spec_text": block.technical_spec_text,
                "display_technical_spec_text": block.display_technical_spec_text,
                "product_type": block.product_type,
                **{
                    key: value
                    for key, value in item.items()
                    if key not in {"_candidate_evidence_key", "_dahua_priority"}
                },
            }
            for item in ranked_candidates
        ]
        matched_count = sum(1 for item in ranked_candidates if item["match"]["passed"])
        self._log_info(
            "upload_requirement_search_block_timed",
            request_id=request_id,
            block_index=block.index,
            block_label=block.label,
            product_type=block.product_type,
            requested_top_k=top_k,
            effective_top_k=retrieval_top_k,
            retrieval_elapsed_seconds=retrieval_elapsed_seconds,
            live_prefetch_elapsed_seconds=prefetch_elapsed_seconds,
            raw_match_count=len(retrieval_result.matches),
            pre_filter_candidate_count=pre_filter_candidate_count,
            document_like_candidate_count=document_like_candidate_count,
            type_filtered_candidate_count=type_filtered_candidate_count,
            aligned_candidate_count=aligned_candidate_count,
            ranked_candidate_count=len(ranked_candidates),
            matched_count=matched_count,
            candidate_loop_elapsed_seconds=candidate_loop_elapsed_seconds,
            postprocess_elapsed_seconds=postprocess_elapsed_seconds,
            final_spec_text_elapsed_seconds=final_spec_text_elapsed_seconds,
            sort_elapsed_seconds=sort_elapsed_seconds,
            document_filter_elapsed_seconds=document_filter_elapsed_seconds,
            type_filter_elapsed_seconds=type_filter_elapsed_seconds,
            alignment_filter_elapsed_seconds=alignment_filter_elapsed_seconds,
            final_spec_max_workers=final_spec_max_workers,
            elapsed_seconds=self._elapsed_seconds(block_started_at),
        )
        return {
            "device_row": {
                "index": block.index,
                "device_name": block.label,
                "product_type": block.product_type,
                "technical_spec_text": block.technical_spec_text,
                "display_technical_spec_text": block.display_technical_spec_text,
                "requirement_schema": block.schema.to_dict(),
                **self._build_block_llm_display_metadata(block),
                "requirement_match_count": matched_count,
                "datasheets": datasheets,
            },
            "items": flattened_items,
        }

    def _search_datasheets_by_requirement_block(
        self,
        *,
        block: ParsedRequirementBlock,
        supplier: str | None,
        min_score: float,
        top_k: int,
        request_id: str | None = None,
    ) -> DatasheetRetrievalResult:
        if self._search_fn is not None:
            return self._search_fn(
                technical_spec=block.technical_spec_text,
                product_type=block.product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
                normalized_specs=block.normalized_specs,
            )

        if self._session_factory is None:
            raise ValueError("session_factory is required when search_fn is not provided")

        from src.ai.vector_index import SimpleVectorIndexer
        from src.db.repository import TbmtHardwareRepository
        from src.services.retrieval_service import DatasheetRetrievalService

        vector_indexer = SimpleVectorIndexer.from_settings(self._settings)
        with self._session_factory() as session:
            repository = TbmtHardwareRepository(session, settings=self._settings, logger=self._logger)
            retrieval_service = DatasheetRetrievalService(
                settings=self._settings,
                repository=repository,
                vector_indexer=vector_indexer,
                logger=self._logger,
            )
            return retrieval_service.search_datasheets_by_technical_spec(
                technical_spec=block.technical_spec_text,
                product_type=block.product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
                normalized_specs=block.normalized_specs,
                request_id=request_id,
                block_index=block.index,
            )

    def _persist_requirement_search_audit(
        self,
        *,
        result: UploadRequirementSearchResult,
        source_file: RequirementSourceFile,
        requirement_blocks: tuple[dict[str, Any], ...],
        device_rows: tuple[dict[str, Any], ...],
    ) -> None:
        if not self._persist_audit or self._session_factory is None:
            return

        from src.db.repository import (
            RequirementSearchAuditBlockInsertData,
            RequirementSearchAuditCandidateInsertData,
            RequirementSearchAuditInsertData,
            TbmtHardwareRepository,
        )

        run = RequirementSearchAuditInsertData(
            request_id=result.request_id,
            file_name=result.file_name,
            file_type=source_file.type,
            file_size_bytes=result.file_size_bytes,
            raw_text=result.raw_text,
            technical_spec_text=result.technical_spec_text,
            display_technical_spec_text=result.display_technical_spec_text,
            product_type=result.product_type,
            requested_product_type=result.requested_product_type,
            supplier=result.supplier,
            min_score=result.min_score,
            top_k=result.top_k,
            parse_confidence=result.parse_confidence,
            total_devices=result.total_devices,
            total_items=result.total_items,
        )

        block_payloads = list(requirement_blocks)
        block_rows = list(device_rows)
        device_rows_by_index = {
            int(item.get("index") or 0): item
            for item in block_rows
            if int(item.get("index") or 0) > 0
        }

        blocks: list[RequirementSearchAuditBlockInsertData] = []
        candidates: list[RequirementSearchAuditCandidateInsertData] = []
        for block in block_payloads:
            block_index = int(block.get("index") or 0)
            if block_index <= 0:
                continue
            device_row = device_rows_by_index.get(block_index, {})
            blocks.append(
                RequirementSearchAuditBlockInsertData(
                    request_id=result.request_id,
                    block_index=block_index,
                    device_name=str(block.get("label") or "").strip() or None,
                    product_type=str(block.get("product_type") or "").strip() or None,
                    technical_spec_text=str(block.get("technical_spec_text") or "").strip() or None,
                    display_technical_spec_text=str(block.get("display_technical_spec_text") or "").strip() or None,
                    matched_candidate_count=max(0, int(device_row.get("requirement_match_count") or 0)),
                    normalized_specs_json=json.dumps(
                        block.get("normalized_specs") or [],
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ),
                    requirement_schema_json=json.dumps(
                        block.get("schema") or {},
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ),
                )
            )

            for rank, candidate in enumerate(device_row.get("datasheets") or [], start=1):
                match_payload = dict(candidate.get("match") or {})
                candidates.append(
                    RequirementSearchAuditCandidateInsertData(
                        request_id=result.request_id,
                        block_index=block_index,
                        rank=rank,
                        datasheet_url=str(candidate.get("url") or "").strip() or None,
                        product_type=str(candidate.get("product_type") or block.get("product_type") or "").strip() or None,
                        supplier=str(candidate.get("supplier") or "").strip() or None,
                        product_name=str(candidate.get("product_name") or "").strip() or None,
                        vector_key=str(candidate.get("vector_key") or "").strip() or None,
                        source=str(candidate.get("source") or "").strip() or None,
                        score=float(candidate.get("score") or 0.0),
                        passed=bool(match_payload.get("passed")),
                        matched_constraints=max(0, int(match_payload.get("matched_constraints") or 0)),
                        missing_constraints=max(0, int(match_payload.get("missing_constraints") or 0)),
                        mismatched_constraints=max(0, int(match_payload.get("mismatched_constraints") or 0)),
                        exclusion_violations=max(0, int(match_payload.get("exclusion_violations") or 0)),
                        soft_score=float(match_payload.get("soft_score") or 0.0),
                        retrieval_spec_text=str(candidate.get("datasheet_spec_text") or "").strip() or None,
                        match_json=json.dumps(match_payload, ensure_ascii=True, separators=(",", ":")),
                    )
                )

        try:
            with self._session_factory() as session:
                repository = TbmtHardwareRepository(session)
                with session.begin():
                    repository.replace_requirement_search_audit(
                        run=run,
                        blocks=blocks,
                        candidates=candidates,
                        commit=False,
                    )
        except Exception:
            if self._logger is not None and hasattr(self._logger, "warning"):
                self._logger.warning(
                    "requirement_search_audit_persist_failed",
                    extra={
                        "event": "requirement_search_audit_persist_failed",
                        "request_id": result.request_id,
                    },
                )

    @staticmethod
    def _normalize_datasheet_url(value: str | None) -> str:
        return normalize_datasheet_url(value)

    @staticmethod
    def _is_xnk_spec_url(value: str | None) -> bool:
        return UploadRequirementSearchUseCase._normalize_datasheet_url(value).startswith(XNK_SPEC_URL_PREFIX)

    @staticmethod
    def _dahua_candidate_priority(
        *,
        datasheet_url: str | None,
        supplier: str | None,
        product_name: str | None,
        datasheet_content: str | None = None,
    ) -> float:
        from src.services.catalog_authority import CatalogAuthority

        if not CatalogAuthority().is_editable(
            datasheet_url=datasheet_url,
            supplier=supplier,
            product_name=product_name,
            datasheet_spec_text=datasheet_content,
        ):
            return 0.0
        return 1.0

    @staticmethod
    def _build_camera_candidate_quality_metadata(
        *,
        candidate_product_type: str | None,
        product_name: str | None,
        datasheet_url: str | None,
        datasheet_content: str | None,
        raw_text: str | None,
        retrieval_spec_text: str | None,
        structured_specs: list[dict[str, str]] | None,
        normalized_specs: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        normalized_fields = {
            str(item.get("field_name") or "").strip()
            for item in (normalized_specs or [])
            if isinstance(item, dict) and str(item.get("field_name") or "").strip()
        }
        structured_count = len([item for item in (structured_specs or []) if isinstance(item, dict)])
        signal_text = normalize_match_text(
            " ".join(
                value
                for value in (
                    product_name or "",
                    datasheet_url or "",
                    datasheet_content or "",
                    raw_text or "",
                    retrieval_spec_text or "",
                    UploadRequirementSearchUseCase._render_candidate_structured_specs(structured_specs),
                )
                if value
            )
        )
        title_text = normalize_match_text(
            " ".join(value for value in (candidate_product_type or "", product_name or "", datasheet_url or "") if value)
        )
        candidate_class = UploadRequirementSearchUseCase._classify_camera_candidate(
            candidate_product_type=candidate_product_type,
            title_text=title_text,
            signal_text=signal_text,
            structured_count=structured_count,
            normalized_fields=normalized_fields,
        )
        return {
            "_camera_candidate_class": candidate_class,
            "_camera_structured_count": structured_count,
            "_camera_normalized_count": len(normalized_fields),
        }

    @staticmethod
    def _filter_camera_ranked_candidates(ranked_candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        filtered = [
            item
            for item in ranked_candidates
            if str(item.get("_camera_candidate_class") or "").strip() not in {"accessory", "non_camera"}
        ]
        if not filtered:
            return []
        has_rich_camera_candidate = any(
            str(item.get("_camera_candidate_class") or "").strip() == "camera"
            and int(item.get("_camera_normalized_count") or 0) > 0
            for item in filtered
        )
        if has_rich_camera_candidate:
            rich_only = [
                item
                for item in filtered
                if str(item.get("_camera_candidate_class") or "").strip() != "thin_camera"
            ]
            if rich_only:
                return rich_only
        return filtered

    @staticmethod
    def _build_cable_candidate_quality_metadata(
        *,
        candidate_product_type: str | None,
        product_name: str | None,
        datasheet_url: str | None,
        datasheet_content: str | None,
        raw_text: str | None,
        retrieval_spec_text: str | None,
        structured_specs: list[dict[str, str]] | None,
        normalized_specs: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        normalized_fields = {
            str(item.get("field_name") or "").strip()
            for item in (normalized_specs or [])
            if isinstance(item, dict) and str(item.get("field_name") or "").strip()
        }
        structured_count = len([item for item in (structured_specs or []) if isinstance(item, dict)])
        signal_text = UploadRequirementSearchUseCase._build_cable_candidate_signal_text(
            product_name=product_name,
            datasheet_url=datasheet_url,
            datasheet_content=datasheet_content,
            raw_text=raw_text,
            retrieval_spec_text=retrieval_spec_text,
            structured_specs=structured_specs,
        )
        title_text = normalize_match_text(
            " ".join(value for value in (candidate_product_type or "", product_name or "", datasheet_url or "") if value)
        )
        candidate_class = UploadRequirementSearchUseCase._classify_cable_candidate(
            candidate_product_type=candidate_product_type,
            title_text=title_text,
            signal_text=signal_text,
            structured_count=structured_count,
            normalized_fields=normalized_fields,
        )
        return {
            "_cable_candidate_class": candidate_class,
            "_cable_structured_count": structured_count,
            "_cable_normalized_count": len(normalized_fields),
        }

    @staticmethod
    def _build_cable_candidate_signal_text(
        *,
        product_name: str | None,
        datasheet_url: str | None,
        datasheet_content: str | None,
        raw_text: str | None,
        retrieval_spec_text: str | None,
        structured_specs: list[dict[str, str]] | None,
    ) -> str:
        parts = (
            product_name or "",
            datasheet_url or "",
            UploadRequirementSearchUseCase._sanitize_cable_signal_source(datasheet_content),
            UploadRequirementSearchUseCase._sanitize_cable_signal_source(retrieval_spec_text),
            UploadRequirementSearchUseCase._sanitize_cable_signal_source(raw_text),
            UploadRequirementSearchUseCase._render_candidate_structured_specs(structured_specs),
        )
        return normalize_match_text(" ".join(value for value in parts if value))

    @staticmethod
    def _sanitize_cable_signal_source(value: str | None) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        machine_markers = (
            '{"props":{"pageprops"',
            '"initialdata"',
            '"__next_data__"',
            '"next_public_',
            '"pageprops"',
            '"dictionary"',
        )
        lowered = text.lower()
        for marker in machine_markers:
            position = lowered.find(marker)
            if position > 0:
                text = text[:position].strip()
                lowered = text.lower()
                break
        if text.count("{") >= 4 or text.count("}") >= 4:
            brace_cutoff = text.find("{")
            if brace_cutoff > 0:
                text = text[:brace_cutoff].strip()
        if len(text) > 2400:
            text = text[:2400].strip()
        return text

    @staticmethod
    def _filter_cable_ranked_candidates(
        ranked_candidates: list[dict[str, Any]],
        *,
        block_label: str | None,
        block_text: str | None,
    ) -> list[dict[str, Any]]:
        filtered = [
            item
            for item in ranked_candidates
            if str(item.get("_cable_candidate_class") or "").strip() != "non_cable"
        ]
        if not filtered:
            return []
        requested_kind = UploadRequirementSearchUseCase._classify_requested_cable_kind(
            block_label=block_label,
            block_text=block_text,
        )
        if requested_kind != "generic":
            requested_only = [
                item
                for item in filtered
                if str(item.get("_cable_candidate_class") or "").strip() == requested_kind
            ]
            if requested_only:
                filtered = requested_only
            else:
                fallback_classes = UploadRequirementSearchUseCase._fallback_cable_candidate_classes(requested_kind)
                compatible_only = [
                    item
                    for item in filtered
                    if str(item.get("_cable_candidate_class") or "").strip() in fallback_classes
                ]
                filtered = compatible_only
        has_rich_real_cable_candidate = any(
            str(item.get("_cable_candidate_class") or "").strip()
            in {"connector", "network_cable", "electrical_cable", "fiber_cable", "generic_cable"}
            and (
                int(item.get("_cable_normalized_count") or 0) > 0
                or int(item.get("_cable_structured_count") or 0) >= 6
            )
            for item in filtered
        )
        if has_rich_real_cable_candidate:
            rich_only = [
                item
                for item in filtered
                if str(item.get("_cable_candidate_class") or "").strip() != "thin_cable"
            ]
            if rich_only:
                return rich_only
        return filtered

    @staticmethod
    def _render_candidate_structured_specs(structured_specs: list[dict[str, str]] | None) -> str:
        parts: list[str] = []
        for item in structured_specs or []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            value = str(item.get("value") or "").strip()
            if label and value:
                parts.append(f"{label}: {value}")
            elif label:
                parts.append(label)
            elif value:
                parts.append(value)
        return "\n".join(parts)

    @staticmethod
    def _classify_camera_candidate(
        *,
        candidate_product_type: str | None,
        title_text: str,
        signal_text: str,
        structured_count: int,
        normalized_fields: set[str],
    ) -> str:
        normalized_type = normalize_match_text(candidate_product_type)
        if normalized_type == "camera accessory" or UploadRequirementSearchUseCase._camera_title_looks_like_accessory(title_text):
            return "accessory"
        has_device_signal = UploadRequirementSearchUseCase._camera_text_has_device_signal(
            signal_text=signal_text,
            normalized_fields=normalized_fields,
        )
        if (
            UploadRequirementSearchUseCase._camera_text_has_false_signal(signal_text)
            and not has_device_signal
            and not normalized_fields
        ):
            return "non_camera"
        if not normalized_fields and structured_count <= 8:
            return "thin_camera"
        return "camera"

    @staticmethod
    def _classify_requested_cable_kind(*, block_label: str | None, block_text: str | None) -> str:
        block_context = normalize_match_text(" ".join(value for value in (block_label or "", block_text or "") if value))
        if UploadRequirementSearchUseCase._electrical_request_prefers_power_cord(block_context):
            return "power_cord"
        if cable_block_prefers_connector(block_context):
            return "connector"
        if cable_block_prefers_fiber_cable(block_context):
            return "fiber_cable"
        if cable_block_prefers_electrical_cable(block_context):
            if UploadRequirementSearchUseCase._electrical_request_prefers_installation_wire(block_context):
                return "electrical_installation_cable"
            return "electrical_cable"
        if cable_block_prefers_networking_cable(block_context):
            return "network_cable"
        return "generic"

    @staticmethod
    def _fallback_cable_candidate_classes(requested_kind: str) -> tuple[str, ...]:
        normalized_kind = str(requested_kind or "").strip()
        if normalized_kind == "power_cord":
            return ("power_cord", "electrical_cable", "generic_cable")
        if normalized_kind == "electrical_installation_cable":
            return ("electrical_installation_cable", "electrical_cable", "generic_cable")
        if normalized_kind == "electrical_cable":
            return ("electrical_cable", "generic_cable")
        if normalized_kind == "fiber_cable":
            return ("fiber_cable", "generic_cable")
        if normalized_kind == "network_cable":
            return ("network_cable", "generic_cable")
        if normalized_kind == "connector":
            return ("connector",)
        return ()

    @staticmethod
    def _classify_cable_candidate(
        *,
        candidate_product_type: str | None,
        title_text: str,
        signal_text: str,
        structured_count: int,
        normalized_fields: set[str],
    ) -> str:
        normalized_type = normalize_match_text(candidate_product_type)
        if UploadRequirementSearchUseCase._cable_title_looks_like_accessory(title_text):
            return "non_cable"
        if UploadRequirementSearchUseCase._cable_text_has_fiber_signal(signal_text):
            return "fiber_cable"
        if UploadRequirementSearchUseCase._cable_text_has_network_signal(
            signal_text=signal_text,
            normalized_fields=normalized_fields,
        ):
            return "network_cable"
        if UploadRequirementSearchUseCase._cable_text_has_power_cord_signal(signal_text):
            return "power_cord"
        if UploadRequirementSearchUseCase._cable_text_has_installation_wire_signal(signal_text):
            return "electrical_installation_cable"
        if UploadRequirementSearchUseCase._cable_text_has_electrical_signal(signal_text):
            return "electrical_cable"
        if UploadRequirementSearchUseCase._cable_text_has_connector_signal(signal_text):
            return "connector"
        if UploadRequirementSearchUseCase._cable_text_has_false_signal(signal_text) or normalized_type in {
            "computer accessory",
            "network cabinet",
            "monitor",
            "camera",
            "camera accessory",
            "network switch",
            "media converter",
            "video converter",
        }:
            return "non_cable"
        if UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            ("coaxial cable", "coax cable", "coaxial", "rg59", "rg6", "75 ohm"),
        ):
            return "generic_cable"
        if not normalized_fields and structured_count <= 6:
            return "thin_cable"
        return "generic_cable"

    @staticmethod
    def _electrical_request_prefers_power_cord(block_context: str) -> bool:
        if not block_context:
            return False
        return UploadRequirementSearchUseCase._cable_signal_has_any(
            block_context,
            (
                "day nguon",
                "cap nguon",
                "power cord",
                "powercord",
                "iec60320",
                "c13",
                "c14",
                "c15",
                "c19",
                "c20",
            ),
        )

    @staticmethod
    def _electrical_request_prefers_installation_wire(block_context: str) -> bool:
        if not block_context:
            return False
        return UploadRequirementSearchUseCase._cable_signal_has_any(
            block_context,
            (
                "300/500v",
                "450/750v",
                "600/1000v",
                "ruot dong",
                "cach dien pvc",
                "vo ngoai pvc",
                "day dan",
                "loi dan",
                "tiet dien",
                "mat cat",
                "tcvn 6610",
                "iec 60227",
                "iec 60228",
                "mm2",
                "cv",
                "cvv",
                "cxv",
            ),
        )

    @staticmethod
    def _cable_title_looks_like_accessory(title_text: str) -> bool:
        if not title_text:
            return False
        return UploadRequirementSearchUseCase._cable_signal_has_any(
            title_text,
            (
                "cable tray",
                "tray accessory",
                "cable throughput",
                "airtight cable throughput",
                "cable management",
                "cable management pole",
                "cable lacing bar",
                "lacing bar",
                "rack accessory",
                "adapter cable",
                "travel charger",
                "charger",
                "docking station",
                "dock",
                "hub",
            ),
        )

    @staticmethod
    def _cable_signal_contains(signal_text: str, term: str) -> bool:
        normalized_signal = str(signal_text or "").strip()
        normalized_term = str(term or "").strip()
        if not normalized_signal or not normalized_term:
            return False
        return bool(
            re.search(
                rf"(?<![a-z0-9]){re.escape(normalized_term)}(?![a-z0-9])",
                normalized_signal,
            )
        )

    @staticmethod
    def _cable_signal_has_any(signal_text: str, terms: tuple[str, ...]) -> bool:
        return any(UploadRequirementSearchUseCase._cable_signal_contains(signal_text, term) for term in terms)

    @staticmethod
    def _cable_signal_count_terms(signal_text: str, terms: tuple[str, ...]) -> int:
        return sum(1 for term in terms if UploadRequirementSearchUseCase._cable_signal_contains(signal_text, term))

    @staticmethod
    def _cable_text_has_connector_signal(signal_text: str) -> bool:
        if not signal_text:
            return False
        if UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            (
                "networking cable",
                "network cable",
                "ethernet cable",
                "fiber optic cable",
                "fibre optic cable",
                "electrical cable",
                "power cable",
                "drop cable",
                "patch cable",
                "patch cord",
            ),
        ):
            return False
        return UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            (
                "keystone",
                "modular plug",
                "module plug",
                "ethernet jack",
                "network connector",
                "rj45 connector",
                "dau mang",
                "hat mang",
                "nhan mang",
                "8p8c",
                "8p/8c",
            ),
        )

    @staticmethod
    def _cable_text_has_network_signal(*, signal_text: str, normalized_fields: set[str]) -> bool:
        if not signal_text:
            return False
        if UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            ("usb-c", "usb c", "hdmi", "displayport", "power cord", "charger"),
        ):
            return False
        if normalized_fields.intersection({"cable_standard", "cable_shielding", "awg_wire_size"}):
            return True
        strong_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            (
                "networking cable",
                "network cable",
                "ethernet cable",
                "lan cable",
                "structured cabling",
                "cat5",
                "cat5e",
                "cat6",
                "cat6a",
            ),
        )
        support_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            (
                "utp",
                "ftp",
                "stp",
                "s/ftp",
                "f/utp",
                "u/utp",
                "awg",
                "twisted pair",
                "4 pair",
                "4 doi",
                "solid copper",
            ),
        )
        if strong_hits > 0:
            return True
        return support_hits >= 2 and UploadRequirementSearchUseCase._cable_signal_contains(signal_text, "cable")

    @staticmethod
    def _cable_text_has_electrical_signal(signal_text: str) -> bool:
        if not signal_text:
            return False
        if UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            ("power cord", "power plug", "c7 coupler", "c13 coupler", "c14 coupler", "usb-c", "hdmi"),
        ):
            return False
        strong_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            (
                "electrical cable",
                "electrical wire",
                "building wire",
                "copper conductor",
                "pvc insulated",
                "pvc sheathed",
                "300/500v",
                "450/750v",
                "600/1000v",
                "iec 60227",
                "iec 60228",
                "tcvn 6610",
            ),
        )
        support_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            ("wire", "cable", "conductor", "pvc", "sheath", "insulated", "voltage", "mm2"),
        )
        if strong_hits > 0:
            return True
        return support_hits >= 4 and UploadRequirementSearchUseCase._cable_signal_has_any(signal_text, ("wire", "cable"))

    @staticmethod
    def _cable_text_has_installation_wire_signal(signal_text: str) -> bool:
        if not signal_text:
            return False
        if UploadRequirementSearchUseCase._cable_text_has_power_cord_signal(signal_text):
            return False
        strong_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            (
                "cv",
                "cvv",
                "cxv",
                "building wire",
                "electrical wire",
                "pvc insulated cable",
                "pvc sheathed cable",
                "copper conductor",
                "copper wire",
                "300/500v",
                "450/750v",
                "600/1000v",
                "iec 60227",
                "iec 60228",
                "tcvn 6610",
            ),
        )
        support_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            (
                "wire",
                "cable",
                "conductor",
                "pvc",
                "sheath",
                "insulated",
                "voltage",
                "mm2",
                "ruot dong",
                "cach dien pvc",
                "vo ngoai pvc",
            ),
        )
        if strong_hits > 0:
            return True
        return support_hits >= 4 and UploadRequirementSearchUseCase._cable_signal_has_any(signal_text, ("wire", "cable"))

    @staticmethod
    def _cable_text_has_power_cord_signal(signal_text: str) -> bool:
        if not signal_text:
            return False
        if UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            (
                "powercord",
                "power cord",
                "power plug",
                "iec60320",
                "c7 coupler",
                "c13 coupler",
                "c14 coupler",
                "c15 coupler",
                "c19 coupler",
                "c20 coupler",
            ),
        ):
            return True
        has_power_signal = UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            ("power cable", "power cord", "powercord", "power plug"),
        )
        has_connectorized_signal = any(token in signal_text for token in ("m12", "m8", "m23", "7/8")) or (
            UploadRequirementSearchUseCase._cable_signal_has_any(
                signal_text,
                ("cordset", "cord set", "connectorized", "cable assembly"),
            )
        )
        return has_power_signal and has_connectorized_signal

    @staticmethod
    def _cable_text_has_fiber_signal(signal_text: str) -> bool:
        if not signal_text:
            return False
        if UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            (
                "media converter",
                "ethernet to fiber",
                "fiber to ethernet",
                "fibre to ethernet",
                "transceiver",
                "sfp",
                "qsfp",
                "serial attached scsi",
                "sas cable",
            ),
        ):
            return False
        strong_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            (
                "fiber optic cable",
                "fibre optic cable",
                "drop cable",
                "ftth",
                "single mode",
                "singlemode",
                "multimode",
                "multi mode",
                "os2",
                "om3",
                "om4",
                "g.652",
                "g.657",
                "gel-filled",
            ),
        )
        support_hits = UploadRequirementSearchUseCase._cable_signal_count_terms(
            signal_text,
            ("fiber", "fibre", "optic", "optical", "core", "simplex", "duplex", "lc", "sc", "fo"),
        )
        if strong_hits > 0:
            return True
        return support_hits >= 3 and UploadRequirementSearchUseCase._cable_signal_contains(signal_text, "cable")

    @staticmethod
    def _cable_text_has_false_signal(signal_text: str) -> bool:
        if not signal_text:
            return False
        return UploadRequirementSearchUseCase._cable_signal_has_any(
            signal_text,
            (
                "cable tray",
                "tray accessory",
                "cable throughput",
                "airtight cable throughput",
                "cable management",
                "cable management pole",
                "cable lacing bar",
                "lacing bar",
                "rack accessory",
                "goggles",
                "soundbar",
                "speaker",
                "projector",
                "door station",
                "indoor monitor",
                "monitor arm",
                "monitor stand",
                "travel charger",
                "charger",
                "charging cable",
                "docking station",
                "dock",
                "hub",
                "adapter",
                "adaptor",
                "power plug",
                "power cord",
                "c7 coupler",
                "c13 coupler",
                "c14 coupler",
                "usb-c",
                "usb c",
                "type-c",
                "hdmi",
                "displayport",
                "display port",
                "vga",
            ),
        )

    @staticmethod
    def _camera_title_looks_like_accessory(title_text: str) -> bool:
        if not title_text:
            return False
        return any(
            token in title_text
            for token in (
                "camera accessory",
                "security camera accessory",
                "surveillance camera accessory",
                "camera bracket",
                "junction box",
                "mounting box",
                "back box",
                "adapter plate",
                "wall mount",
                "ceiling mount",
                "pole mount",
                "camera mount",
                "housing",
                "enclosure",
                "bracket",
            )
        )

    @staticmethod
    def _camera_text_has_device_signal(*, signal_text: str, normalized_fields: set[str]) -> bool:
        if normalized_fields.intersection(
            {
                "sensor_format",
                "resolution",
                "min_illumination_lux",
                "focal_length_mm",
                "ir_range_m",
                "frame_rate_fps",
                "wdr_support",
                "poe_support",
                "protection_rating",
                "video_compression",
                "protocols",
                "analytics",
                "event_alarm",
            }
        ):
            return True
        if not signal_text:
            return False
        if any(
            token in signal_text
            for token in (
                "ip camera",
                "network camera",
                "security camera",
                "surveillance camera",
                "image sensor",
                "optical sensor size",
                "fixed focal length",
                "night vision",
                "video compression",
                "international protection",
                "wdr",
                "poe",
            )
        ):
            return True
        if re.search(r"\b\d+(?:[.,]\d+)?\s*mp\b", signal_text):
            return True
        return bool(re.search(r"\b\d{3,4}\s*x\s*\d{3,4}\b", signal_text))

    @staticmethod
    def _camera_text_has_false_signal(signal_text: str) -> bool:
        if not signal_text:
            return False
        return any(
            token in signal_text
            for token in (
                "thin client",
                "desktop pc",
                "mini pc",
                "tower pc",
                "all in one pc",
                "all-in-one pc",
                "workstation",
                "laptop",
                "notebook",
                "tablet",
                "smartphone",
                "mobile phone",
                "computer monitor",
                "commercial display",
                "interactive display",
                "display diagonal",
                "video management software",
                "management software",
                "licence",
                "license",
                "windows 11",
                "windows 10",
                "intel core",
                "ryzen",
                "rack server",
                "poweredge",
                "thinksystem",
            )
        )

    @staticmethod
    def _is_document_like_datasheet_url(value: str | None) -> bool:
        candidate = str(value or "").strip()
        if not candidate:
            return False
        suffix = Path(urlparse(candidate).path).suffix.lower()
        if suffix in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}:
            return False
        return True

    @staticmethod
    def _sanitize_upload_filename(value: str | None) -> str:
        name = Path((value or "").strip()).name
        normalized = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip(" .")
        return normalized or "upload"

    @staticmethod
    def _resolve_file_type(*, filename: str, content_type: str | None) -> str:
        suffix = Path(filename).suffix.lower().lstrip(".")
        if suffix:
            return suffix
        normalized_content_type = str(content_type or "").strip()
        if normalized_content_type:
            return normalized_content_type
        raise ValueError("Could not determine uploaded file type")

    @staticmethod
    def _build_request_id(*, filename: str, content: bytes) -> str:
        payload = f"{filename}:{hashlib.sha1(content).hexdigest()}".encode("utf-8")
        return f"upload-{hashlib.sha1(payload).hexdigest()[:12]}"

    @staticmethod
    def _serialize_requirement_block(block: ParsedRequirementBlock) -> dict[str, Any]:
        return {
            "index": block.index,
            "label": block.label,
            "product_type": block.product_type,
            "technical_spec_text": block.technical_spec_text,
            "display_technical_spec_text": block.display_technical_spec_text,
            "normalized_specs": [item.to_dict() for item in block.normalized_specs],
            "schema": block.schema.to_dict(),
        }

    @staticmethod
    def _build_block_llm_display_metadata(block: ParsedRequirementBlock) -> dict[str, Any]:
        schema_metadata = dict(getattr(block.schema, "metadata", {}) or {})
        parse_metadata = dict(schema_metadata.get("llm_parse_metadata") or {})
        response_metadata = dict(schema_metadata.get("llm_response_metadata") or {})

        provider = (
            str(schema_metadata.get("llm_provider") or "").strip()
            or str(parse_metadata.get("llm_provider") or "").strip()
            or str(response_metadata.get("llm_provider") or "").strip()
        )
        model = (
            str(schema_metadata.get("llm_model") or "").strip()
            or str(parse_metadata.get("llm_model") or "").strip()
            or str(response_metadata.get("llm_model") or "").strip()
        )
        output: dict[str, Any] = {}
        if provider:
            output["llm_provider"] = provider
        if model:
            output["llm_model"] = model
        if "llm_enrichment_applied" in schema_metadata:
            output["llm_enrichment_applied"] = bool(schema_metadata.get("llm_enrichment_applied"))
        parser_backend = str(schema_metadata.get("parser_backend") or "").strip()
        if parser_backend:
            output["parser_backend"] = parser_backend
        return output
