"""Trích văn bản từ file đính kèm và chọn backend phù hợp theo từng định dạng."""

from __future__ import annotations

from dataclasses import dataclass
import re
import shutil
import subprocess
import threading
import unicodedata
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable, Mapping

from src.files.camelot_pdf_extractor import CamelotPdfExtractor
from src.files.docx_structured_extractor import DocxStructuredExtractor
from src.files.isolated_pdf_backend import IsolatedPdfBackendExtractor
from src.files.mineru_pdf_extractor import MinerUPdfExtractor
from src.files.ocr import OcrExtractor, OcrUnavailableError
from src.files.pdfplumber_pdf_extractor import PdfPlumberPdfExtractor
from src.files.pdftotext_layout_extractor import PdfToTextLayoutExtractor
from src.files.procurement_table_extractor import ProcurementTablePdfExtractor
from src.files.structured_document import StructuredDocument
from src.files.surya_pdf_extractor import SuryaPdfExtractor


class UnsupportedFormatError(RuntimeError):
    """Bắn ra khi file đính kèm không thuộc định dạng đã hỗ trợ."""


@dataclass(frozen=True)
class OcrExtractionResult:
    text: str
    structured_document: StructuredDocument | None


class OcrResultCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._results: dict[str, OcrExtractionResult] = {}
        self._failures: dict[str, Exception] = {}

    def get_or_extract(
        self,
        *,
        key: str,
        extract_fn: Callable[[], OcrExtractionResult],
    ) -> OcrExtractionResult:
        with self._lock:
            cached_result = self._results.get(key)
            if cached_result is not None:
                return cached_result
            cached_failure = self._failures.get(key)
            if cached_failure is not None:
                raise cached_failure
            try:
                result = extract_fn()
            except Exception as exc:
                self._failures[key] = exc
                raise
            self._results[key] = result
            return result


INLINE_PDF_HIERARCHICAL_ITEM_PATTERN = re.compile(r"(?<=\S)\s+(\d{1,2}(?:\.\d{1,2}){1,2})(?=\s+[^\W\d_])", re.UNICODE)
BROKEN_VIETNAMESE_SYLLABLE_PATTERN = re.compile(
    r"\b(?P<head>[BCDGHKLMNPQRSTVXĐYbcdghklmnpqrstvxđy])\s+(?P<tail>[A-Za-zÀ-ỹ]{1,5})\b",
    re.UNICODE,
)
BLOCK_HEADER_NOISE_PHRASES: tuple[str, ...] = (
    "stt danh muc hang hoa thiet bi",
    "mo ta thong so ky thuat don vi tinh so luong",
    "stt ten hang hoa yeu cau ve ky thuat toi thieu dvt so luong",
    "stt ten hang hoa thong so ky thuat don vi tinh so luong",
)
INLINE_TABLE_HEADER_TOKEN_SEQUENCES: tuple[tuple[str, ...], ...] = (
    tuple("stt danh muc hang hoa thiet bi".split()),
    tuple("mo ta thong so ky thuat don vi tinh so luong".split()),
    tuple("stt danh muc hang hoa thiet bi mo ta thong so ky thuat don vi tinh so luong".split()),
    tuple("stt ten hang hoa yeu cau ve ky thuat toi thieu dvt so luong".split()),
    tuple("stt ten hang hoa thong so ky thuat don vi tinh so luong".split()),
)


def build_empty_extraction_error_message(
    *,
    file_suffix: str,
    extraction_details: Mapping[str, Any] | None,
) -> str | None:
    suffix = str(file_suffix or "").strip().lower()
    if suffix != ".pdf":
        return None

    details = dict(extraction_details or {})
    attempted_backends = [
        str(item or "").strip().lower()
        for item in (details.get("attempted_backends") or [])
        if str(item or "").strip()
    ]
    backend_failures = {
        str(key or "").strip().lower(): str(value or "").strip()
        for key, value in dict(details.get("backend_failures") or {}).items()
        if str(key or "").strip()
    }
    used_backend = str(details.get("used_backend") or "").strip().lower()

    ocr_failure = backend_failures.get("ocr", "")
    if "ocr" in attempted_backends and ocr_failure:
        detail = f" Detail: {ocr_failure}" if ocr_failure else ""
        return (
            "Could not extract text from uploaded file: "
            "PDF appears to be image-only/scanned or has no text layer, but OCR is unavailable. "
            "Install `pytesseract`, `pdf2image`, and system packages "
            f"`tesseract-ocr`, `tesseract-ocr-vie`, `poppler-utils`.{detail}"
        )

    if not used_backend and attempted_backends:
        failure_details = [
            f"{backend}: {backend_failures[backend]}"
            for backend in attempted_backends
            if backend_failures.get(backend)
        ]
        if failure_details:
            detail = "; ".join(failure_details)
            if len(detail) > 1200:
                detail = detail[-1200:]
            return (
                "Could not extract text from uploaded file: "
                "PDF extraction backend failed. "
                f"Detail: {detail}"
            )
        return (
            "Could not extract text from uploaded file: "
            "PDF may be image-only/scanned or use an unsupported layout."
        )
    return None


class DocumentTextExtractor:
    """Điều phối mọi backend trích xuất text cho PDF/Word/Excel/ZIP."""

    def __init__(
        self,
        logger,
        enable_ocr_fallback: bool = True,
        pdf_extraction_strategy: str = "plain",
        *,
        try_procurement_table_pdf: bool = False,
        try_pdfplumber_pdf: bool = False,
        pdfplumber_prefer_layout: bool = True,
        try_camelot_pdf: bool = True,
        camelot_flavor: str = "auto",
        try_docling_pdf: bool = False,
        try_mineru_pdf: bool = False,
        try_opendataloader_pdf: bool = False,
        try_surya_pdf: bool = False,
        try_pdftotext_layout_pdf: bool = False,
        docling_do_ocr: bool = False,
        docling_do_table_structure: bool = True,
        docling_document_timeout_seconds: float = 90.0,
        mineru_backend: str = "pipeline",
        mineru_timeout_seconds: float = 300.0,
        surya_timeout_seconds: float = 180.0,
        ocr_cache: OcrResultCache | None = None,
        ocr_cache_key: str | None = None,
        strict_pdf_backend: str | None = None,
    ) -> None:
        self._logger = logger
        self._enable_ocr_fallback = enable_ocr_fallback
        self._ocr_extractor = OcrExtractor(logger=logger) if enable_ocr_fallback else None
        self.last_extraction_details: dict[str, Any] = {}
        self.last_structured_document: StructuredDocument | None = None
        normalized_strategy = str(pdf_extraction_strategy or "plain").strip().lower()
        if normalized_strategy not in {"plain", "layout", "auto"}:
            raise ValueError("pdf_extraction_strategy must be one of: plain, layout, auto")
        self._pdf_extraction_strategy = normalized_strategy
        self._try_procurement_table_pdf = bool(try_procurement_table_pdf)
        self._try_pdfplumber_pdf = bool(try_pdfplumber_pdf)
        self._pdfplumber_prefer_layout = bool(pdfplumber_prefer_layout)
        self._try_camelot_pdf = bool(try_camelot_pdf)
        self._camelot_flavor = str(camelot_flavor or "auto").strip().lower()
        self._try_docling_pdf = bool(try_docling_pdf)
        self._try_mineru_pdf = bool(try_mineru_pdf)
        self._try_opendataloader_pdf = bool(try_opendataloader_pdf)
        self._try_surya_pdf = bool(try_surya_pdf)
        self._try_pdftotext_layout_pdf = bool(try_pdftotext_layout_pdf)
        self._docling_do_ocr = bool(docling_do_ocr)
        self._docling_do_table_structure = bool(docling_do_table_structure)
        self._docling_document_timeout_seconds = max(1.0, float(docling_document_timeout_seconds or 90.0))
        self._mineru_backend = str(mineru_backend or "pipeline").strip() or "pipeline"
        self._mineru_timeout_seconds = max(1.0, float(mineru_timeout_seconds or 300.0))
        self._surya_timeout_seconds = max(1.0, float(surya_timeout_seconds or 180.0))
        self._ocr_cache = ocr_cache
        self._ocr_cache_key = str(ocr_cache_key or "").strip()
        self._strict_pdf_backend = str(strict_pdf_backend or "").strip().lower() or None
        if self._strict_pdf_backend in {"layout", "pdftotext"}:
            self._strict_pdf_backend = "pdftotext_layout"
        elif self._strict_pdf_backend == "classic":
            self._strict_pdf_backend = "pypdf"

    def _should_stop_after_pdf_backend(self, backend: str) -> bool:
        return self._strict_pdf_backend == backend

    def extract_text(self, file_path: Path) -> str:
        # Luồng chính: nhận diện đuôi file, thử backend ưu tiên, rồi fallback dần.
        suffix = file_path.suffix.lower()
        self.last_extraction_details = {
            "file_path": str(file_path),
            "file_type": suffix.lstrip("."),
            "attempted_backends": [],
            "backend_failures": {},
            "used_backend": None,
        }
        self.last_structured_document = None
        if suffix == ".pdf":
            if self._try_procurement_table_pdf:
                self.last_extraction_details["attempted_backends"].append("procurement")
                try:
                    procurement_text = self._build_procurement_table_pdf_extractor().extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["procurement"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "procurement_table_pdf_extraction_failed",
                            extra={
                                "event": "procurement_table_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if procurement_text:
                        self.last_extraction_details["used_backend"] = "procurement"
                        self.last_extraction_details["text_length"] = len(procurement_text)
                        return self._normalize_text(procurement_text)
                if self._should_stop_after_pdf_backend("procurement"):
                    return ""
            if self._try_pdfplumber_pdf:
                self.last_extraction_details["attempted_backends"].append("pdfplumber")
                try:
                    pdfplumber_text = self._build_pdfplumber_pdf_extractor().extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["pdfplumber"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "pdfplumber_pdf_extraction_failed",
                            extra={
                                "event": "pdfplumber_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if pdfplumber_text:
                        self.last_extraction_details["used_backend"] = "pdfplumber"
                        self.last_extraction_details["text_length"] = len(pdfplumber_text)
                        return self._normalize_text(self._repair_pdf_text(pdfplumber_text))
                if self._should_stop_after_pdf_backend("pdfplumber"):
                    return ""
            if self._try_camelot_pdf:
                self.last_extraction_details["attempted_backends"].append("camelot")
                camelot_extractor = self._build_camelot_pdf_extractor()
                try:
                    camelot_text = camelot_extractor.extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["camelot"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "camelot_pdf_extraction_failed",
                            extra={
                                "event": "camelot_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if camelot_text:
                        self.last_structured_document = getattr(camelot_extractor, "last_structured_document", None)
                        self.last_extraction_details["used_backend"] = "camelot"
                        self.last_extraction_details["text_length"] = len(camelot_text)
                        if self.last_structured_document is not None:
                            self.last_extraction_details["structured_archetype"] = self.last_structured_document.archetype
                            self.last_extraction_details["structured_row_count"] = len(self.last_structured_document.rows)
                        return self._normalize_text(camelot_text)
                if self._should_stop_after_pdf_backend("camelot"):
                    return ""
            if self._try_pdftotext_layout_pdf:
                self.last_extraction_details["attempted_backends"].append("pdftotext_layout")
                pdftotext_extractor = self._build_pdftotext_layout_extractor()
                try:
                    pdftotext_layout_text = pdftotext_extractor.extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["pdftotext_layout"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "pdftotext_layout_pdf_extraction_failed",
                            extra={
                                "event": "pdftotext_layout_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if pdftotext_layout_text:
                        self.last_structured_document = getattr(pdftotext_extractor, "last_structured_document", None)
                        self.last_extraction_details["used_backend"] = "pdftotext_layout"
                        self.last_extraction_details["text_length"] = len(pdftotext_layout_text)
                        if self.last_structured_document is not None:
                            self.last_extraction_details["structured_archetype"] = self.last_structured_document.archetype
                            self.last_extraction_details["structured_row_count"] = len(self.last_structured_document.rows)
                        return self._normalize_text(pdftotext_layout_text)
                if self._should_stop_after_pdf_backend("pdftotext_layout"):
                    return ""
            if self._try_docling_pdf:
                self.last_extraction_details["attempted_backends"].append("docling")
                try:
                    docling_text = self._build_docling_pdf_extractor().extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["docling"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "docling_pdf_extraction_failed",
                            extra={
                                "event": "docling_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if docling_text:
                        self.last_extraction_details["used_backend"] = "docling"
                        self.last_extraction_details["text_length"] = len(docling_text)
                        return self._normalize_text(docling_text)
                if self._should_stop_after_pdf_backend("docling"):
                    return ""
            if self._try_opendataloader_pdf:
                self.last_extraction_details["attempted_backends"].append("opendataloader")
                opendataloader_extractor = self._build_opendataloader_pdf_extractor()
                try:
                    opendataloader_text = opendataloader_extractor.extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["opendataloader"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "opendataloader_pdf_extraction_failed",
                            extra={
                                "event": "opendataloader_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if opendataloader_text:
                        self.last_structured_document = getattr(opendataloader_extractor, "last_structured_document", None)
                        self.last_extraction_details["used_backend"] = "opendataloader"
                        self.last_extraction_details["text_length"] = len(opendataloader_text)
                        if self.last_structured_document is not None:
                            self.last_extraction_details["structured_archetype"] = self.last_structured_document.archetype
                            self.last_extraction_details["structured_row_count"] = len(self.last_structured_document.rows)
                        return self._normalize_text(opendataloader_text)
                if self._should_stop_after_pdf_backend("opendataloader"):
                    return ""
            if self._try_mineru_pdf:
                self.last_extraction_details["attempted_backends"].append("mineru")
                mineru_extractor = self._build_mineru_pdf_extractor()
                try:
                    mineru_text = mineru_extractor.extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["mineru"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "mineru_pdf_extraction_failed",
                            extra={
                                "event": "mineru_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if mineru_text:
                        self.last_structured_document = getattr(mineru_extractor, "last_structured_document", None)
                        self.last_extraction_details["used_backend"] = "mineru"
                        self.last_extraction_details["text_length"] = len(mineru_text)
                        if self.last_structured_document is not None:
                            self.last_extraction_details["structured_archetype"] = self.last_structured_document.archetype
                            self.last_extraction_details["structured_row_count"] = len(self.last_structured_document.rows)
                        return self._normalize_text(mineru_text)
                if self._should_stop_after_pdf_backend("mineru"):
                    return ""
            if self._try_surya_pdf:
                self.last_extraction_details["attempted_backends"].append("surya")
                try:
                    surya_text = self._build_surya_pdf_extractor().extract_text(file_path)
                except Exception as exc:
                    self.last_extraction_details["backend_failures"]["surya"] = str(exc)
                    if hasattr(self._logger, "warning"):
                        self._logger.warning(
                            "surya_pdf_extraction_failed",
                            extra={
                                "event": "surya_pdf_extraction_failed",
                                "file_path": str(file_path),
                                "error": str(exc),
                            },
                        )
                else:
                    if surya_text:
                        self.last_extraction_details["used_backend"] = "surya"
                        self.last_extraction_details["text_length"] = len(surya_text)
                        return self._normalize_text(self._repair_pdf_text(surya_text))
                if self._should_stop_after_pdf_backend("surya"):
                    return ""
            self.last_extraction_details["attempted_backends"].append("pypdf")
            text = self._extract_pdf_text(file_path)
            if text:
                self.last_extraction_details["used_backend"] = "pypdf"
                self.last_extraction_details["text_length"] = len(text)
                return self._normalize_text(text)
            if self._should_stop_after_pdf_backend("pypdf"):
                return ""
            if self._ocr_extractor is not None:
                self.last_extraction_details["attempted_backends"].append("ocr")
                try:
                    ocr_result = self._extract_pdf_with_ocr(file_path)
                    ocr_text = self._repair_pdf_text(ocr_result.text)
                    self.last_structured_document = ocr_result.structured_document
                    self.last_extraction_details["used_backend"] = "ocr"
                    self.last_extraction_details["text_length"] = len(ocr_text)
                    if self.last_structured_document is not None:
                        self.last_extraction_details["structured_archetype"] = self.last_structured_document.archetype
                        self.last_extraction_details["structured_row_count"] = len(self.last_structured_document.rows)
                    return self._normalize_text(ocr_text)
                except OcrUnavailableError as exc:
                    ocr_error = str(exc) or "OCR is unavailable"
                    self.last_extraction_details["backend_failures"]["ocr"] = ocr_error
                    self._logger.warning(
                        "ocr_unavailable",
                        extra={"event": "ocr_unavailable", "file_path": str(file_path), "error": ocr_error},
                    )
            return ""
        if suffix == ".docx":
            text = self._normalize_text(self._extract_docx_text(file_path))
            self.last_extraction_details["used_backend"] = "docx"
            self.last_extraction_details["text_length"] = len(text)
            if self.last_structured_document is not None:
                self.last_extraction_details["structured_archetype"] = self.last_structured_document.archetype
                self.last_extraction_details["structured_row_count"] = len(self.last_structured_document.rows)
            return text
        if suffix == ".doc":
            text = self._normalize_text(self._extract_doc_text(file_path))
            self.last_extraction_details["used_backend"] = "doc"
            self.last_extraction_details["text_length"] = len(text)
            return text
        if suffix == ".xlsx":
            text = self._normalize_text(self._extract_xlsx_text(file_path))
            self.last_extraction_details["used_backend"] = "xlsx"
            self.last_extraction_details["text_length"] = len(text)
            return text
        if suffix == ".xls":
            text = self._normalize_text(self._extract_xls_text(file_path))
            self.last_extraction_details["used_backend"] = "xls"
            self.last_extraction_details["text_length"] = len(text)
            return text
        if suffix == ".zip":
            text = self._normalize_text(self._extract_zip_text(file_path))
            self.last_extraction_details["used_backend"] = "zip"
            self.last_extraction_details["text_length"] = len(text)
            return text
        raise UnsupportedFormatError(f"Unsupported extension: {suffix}")

    @staticmethod
    def build_empty_extraction_error_message(
        *,
        file_suffix: str,
        extraction_details: Mapping[str, Any] | None,
    ) -> str | None:
        return build_empty_extraction_error_message(
            file_suffix=file_suffix,
            extraction_details=extraction_details,
        )

    def _extract_pdf_with_ocr(self, file_path: Path) -> OcrExtractionResult:
        if self._ocr_extractor is None:
            return OcrExtractionResult(text="", structured_document=None)

        def extract() -> OcrExtractionResult:
            text = self._ocr_extractor.extract_pdf(file_path)
            return OcrExtractionResult(
                text=text,
                structured_document=getattr(self._ocr_extractor, "last_structured_document", None),
            )

        if self._ocr_cache is not None and self._ocr_cache_key:
            return self._ocr_cache.get_or_extract(key=self._ocr_cache_key, extract_fn=extract)
        return extract()

    def _extract_pdf_text(self, file_path: Path) -> str:
        # PDF có nhiều backend nên chọn theo cấu hình trước khi rơi về pypdf.
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("pypdf is not installed") from exc

        reader = PdfReader(str(file_path))
        if self._pdf_extraction_strategy == "plain":
            return self._repair_pdf_text(self._extract_pdf_text_with_mode(reader, extraction_mode="plain"))
        if self._pdf_extraction_strategy == "layout":
            return self._repair_pdf_text(self._extract_pdf_text_with_mode(reader, extraction_mode="layout"))

        plain_pages = self._extract_pdf_pages_with_mode(reader, extraction_mode="plain")
        layout_pages = self._extract_pdf_pages_with_mode(reader, extraction_mode="layout")
        return self._select_best_pdf_page_candidates(
            plain_pages=plain_pages,
            layout_pages=layout_pages,
            file_path=file_path,
        )

    def _build_pdfplumber_pdf_extractor(self) -> PdfPlumberPdfExtractor:
        # pdfplumber thường hữu ích khi cần layout đọc được gần giống trang gốc.
        return PdfPlumberPdfExtractor(
            logger=self._logger,
            prefer_layout=self._pdfplumber_prefer_layout,
        )

    def _build_pdftotext_layout_extractor(self) -> PdfToTextLayoutExtractor:
        return PdfToTextLayoutExtractor(logger=self._logger)

    def _build_procurement_table_pdf_extractor(self) -> ProcurementTablePdfExtractor:
        return ProcurementTablePdfExtractor(logger=self._logger)

    def _build_camelot_pdf_extractor(self) -> CamelotPdfExtractor:
        return CamelotPdfExtractor(
            logger=self._logger,
            flavor=self._camelot_flavor,
        )

    def _build_docling_pdf_extractor(self) -> IsolatedPdfBackendExtractor:
        # Docling mạnh ở các file có bảng hoặc cấu trúc phức tạp.
        return IsolatedPdfBackendExtractor(
            logger=self._logger,
            backend="docling",
            timeout_seconds=self._docling_document_timeout_seconds + 30.0,
            docling_do_ocr=self._docling_do_ocr,
            docling_do_table_structure=self._docling_do_table_structure,
            docling_document_timeout_seconds=self._docling_document_timeout_seconds,
        )

    def _build_opendataloader_pdf_extractor(self) -> IsolatedPdfBackendExtractor:
        return IsolatedPdfBackendExtractor(
            logger=self._logger,
            backend="opendataloader",
            timeout_seconds=180.0,
        )

    def _build_mineru_pdf_extractor(self) -> MinerUPdfExtractor:
        return MinerUPdfExtractor(
            logger=self._logger,
            backend=self._mineru_backend,
            timeout_seconds=self._mineru_timeout_seconds,
        )

    def _build_surya_pdf_extractor(self) -> SuryaPdfExtractor:
        # Surya là backend OCR/layout khác để cứu các PDF khó đọc.
        return SuryaPdfExtractor(
            logger=self._logger,
            timeout_seconds=self._surya_timeout_seconds,
        )

    def _extract_pdf_pages_with_mode(self, reader, *, extraction_mode: str) -> list[str]:
        # Trích từng trang riêng để so điểm và chọn candidate tốt hơn.
        texts: list[str] = []
        for page in reader.pages:
            page_text = self._extract_pdf_page_text(page, extraction_mode=extraction_mode)
            texts.append(self._repair_pdf_text(page_text))
        return texts

    @staticmethod
    def _extract_pdf_page_text(page, *, extraction_mode: str) -> str:
        if extraction_mode == "layout":
            try:
                return page.extract_text(
                    extraction_mode="layout",
                    layout_mode_space_vertically=False,
                ) or ""
            except TypeError:
                try:
                    return page.extract_text(extraction_mode="layout") or ""
                except TypeError:
                    # Older pypdf releases do not support layout extraction kwargs.
                    # Fall back to plain text instead of crashing the upload flow.
                    return page.extract_text() or ""
        return page.extract_text() or ""

    def _extract_pdf_text_with_mode(self, reader, *, extraction_mode: str) -> str:
        # Ghép các trang đã làm sạch thành một chuỗi text liên tục.
        texts = [
            page_text.strip()
            for page_text in self._extract_pdf_pages_with_mode(
                reader,
                extraction_mode=extraction_mode,
            )
            if page_text.strip()
        ]
        return "\n".join(texts).strip()

    def _select_best_pdf_page_candidates(
        self,
        *,
        plain_pages: list[str],
        layout_pages: list[str],
        file_path: Path | None = None,
    ) -> str:
        # So sánh plain/layout theo từng trang rồi chọn candidate tốt hơn.
        max_pages = max(len(plain_pages), len(layout_pages))
        if max_pages <= 0:
            return ""

        selected_pages: list[str] = []
        for page_index in range(max_pages):
            plain_text = plain_pages[page_index] if page_index < len(plain_pages) else ""
            layout_text = layout_pages[page_index] if page_index < len(layout_pages) else ""
            selected = self._select_best_pdf_text_candidate(
                plain_text=plain_text,
                layout_text=layout_text,
                file_path=file_path,
                page_number=page_index + 1,
            )
            if selected.strip():
                selected_pages.append(selected.strip())
        return "\n".join(selected_pages).strip()

    def _select_best_pdf_text_candidate(
        self,
        *,
        plain_text: str,
        layout_text: str,
        file_path: Path | None = None,
        page_number: int | None = None,
    ) -> str:
        # Chấm điểm text bằng cấu trúc dòng/block để chọn bản PDF đọc tốt nhất.
        candidates = {
            "plain": str(plain_text or "").strip(),
            "layout": str(layout_text or "").strip(),
        }
        if candidates["plain"] and not candidates["layout"]:
            return candidates["plain"]
        if candidates["layout"] and not candidates["plain"]:
            return candidates["layout"]
        if not candidates["plain"] and not candidates["layout"]:
            return ""

        scored: list[tuple[int, int, int, str]] = []
        metrics_by_strategy: dict[str, dict[str, int]] = {}
        for strategy, candidate_text in candidates.items():
            score, metrics = self._score_pdf_text_candidate(candidate_text)
            metrics_by_strategy[strategy] = metrics
            scored.append((score, len(candidate_text), 1 if strategy == "layout" else 0, strategy))

        scored.sort(reverse=True)
        selected_strategy = scored[0][3]
        if hasattr(self._logger, "info"):
            try:
                self._logger.info(
                    "pdf_extraction_strategy_selected",
                    extra={
                        "event": "pdf_extraction_strategy_selected",
                        "file_path": str(file_path) if file_path is not None else None,
                        "page_number": page_number,
                        "selected_strategy": selected_strategy,
                        "plain_metrics": metrics_by_strategy.get("plain"),
                        "layout_metrics": metrics_by_strategy.get("layout"),
                    },
                )
            except Exception:
                pass
        return candidates[selected_strategy]

    @staticmethod
    def _score_pdf_text_candidate(text: str) -> tuple[int, dict[str, int]]:
        # Điểm cao khi text có cấu trúc hợp lý và ít noise header/table.
        candidate = str(text or "").strip()
        if not candidate:
            return -10_000, {
                "score": -10_000,
                "line_count": 0,
                "block_count": 0,
                "inline_header_hits": 0,
                "extra_marker_hits": 0,
                "noisy_block_hits": 0,
            }

        normalized_text = DocumentTextExtractor._normalize_text_for_match(candidate)
        lines = [line.strip() for line in candidate.splitlines() if line.strip()]
        inline_header_hits = sum(normalized_text.count(phrase) for phrase in BLOCK_HEADER_NOISE_PHRASES)
        overly_long_lines = sum(1 for line in lines if len(line) >= 240)

        score = len(lines)
        score -= inline_header_hits * 18
        score -= overly_long_lines * 2

        block_count = 0
        extra_marker_hits = 0
        noisy_block_hits = 0
        try:
            from src.ai.device_matcher import GENERIC_PRODUCT_TYPE, TbmtDeviceMatcher
            from src.ai.spec_extractor import TechnicalSpecExtractor

            spec_extractor = TechnicalSpecExtractor()
            extracted = spec_extractor.extract(candidate)
            technical_spec_text = str(extracted.technical_spec_text or candidate).strip()
            matcher = TbmtDeviceMatcher(spec_extractor=spec_extractor, product_matcher=None)
            blocks = matcher.extract_device_blocks(
                technical_spec_text=technical_spec_text,
                fallback_product_type=extracted.product_type or GENERIC_PRODUCT_TYPE,
            )
            block_count = len(blocks)
            score += block_count * 15
            for block in blocks:
                normalized_label = DocumentTextExtractor._normalize_text_for_match(block.label)
                normalized_block = DocumentTextExtractor._normalize_text_for_match(block.text)
                if any(phrase in normalized_label for phrase in BLOCK_HEADER_NOISE_PHRASES):
                    noisy_block_hits += 1
                    score -= 12
                if any(phrase in normalized_block for phrase in BLOCK_HEADER_NOISE_PHRASES):
                    noisy_block_hits += 1
                    score -= 8
                block_lines = [line.strip() for line in str(block.text or "").splitlines() if line.strip()]
                extra_markers = sum(
                    1
                    for line in block_lines[1:]
                    if re.match(r"^\d{1,2}(?:\.\d{1,2}){1,2}\s+", line)
                )
                extra_marker_hits += extra_markers
                score -= extra_markers * 15
        except Exception:
            score -= 5

        metrics = {
            "score": score,
            "line_count": len(lines),
            "block_count": block_count,
            "inline_header_hits": inline_header_hits,
            "extra_marker_hits": extra_marker_hits,
            "noisy_block_hits": noisy_block_hits,
        }
        return score, metrics

    def _extract_docx_text(self, file_path: Path) -> str:
        structured = self._build_docx_structured_extractor().extract_document(file_path)
        self.last_structured_document = structured
        return structured.to_text()

    def _build_docx_structured_extractor(self) -> DocxStructuredExtractor:
        return DocxStructuredExtractor(logger=self._logger)

    def extract_document(self, file_path: Path) -> StructuredDocument | None:
        suffix = file_path.suffix.lower()
        if suffix == ".docx":
            self._extract_docx_text(file_path)
            return self.last_structured_document
        self.extract_text(file_path)
        return self.last_structured_document

    def _extract_doc_text(self, file_path: Path) -> str:
        if zipfile.is_zipfile(file_path):
            try:
                return self._extract_docx_text(file_path)
            except Exception as exc:
                if hasattr(self._logger, "warning"):
                    self._logger.warning(
                        "docx_renamed_doc_extraction_failed",
                        extra={
                            "event": "docx_renamed_doc_extraction_failed",
                            "file_path": str(file_path),
                            "error": str(exc),
                        },
                    )

        antiword_path = shutil.which("antiword")
        if antiword_path is None:
            raise RuntimeError(
                "antiword is not installed or not available in PATH. "
                "Install antiword to extract legacy .doc files, or convert the file to .docx/.pdf and upload again."
            )

        # DOC cũ đi qua antiword vì đây là backend đơn giản và ổn định.
        result = subprocess.run(
            [antiword_path, str(file_path)],
            capture_output=True,
            check=False,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"antiword failed for {file_path}: {result.stderr.strip()}")
        return result.stdout.strip()

    def _extract_xlsx_text(self, file_path: Path) -> str:
        # XLSX được đọc sheet-by-sheet rồi flatten thành text dòng.
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("openpyxl is not installed") from exc

        workbook = load_workbook(filename=str(file_path), read_only=True, data_only=True)
        lines: list[str] = []
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                values = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
                if values:
                    lines.append(" | ".join(values))
        return "\n".join(lines)

    def _extract_xls_text(self, file_path: Path) -> str:
        # XLS cũ thường cần xls2csv để chuyển sang text.
        result = subprocess.run(
            ["xls2csv", str(file_path)],
            capture_output=True,
            check=False,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
        raise RuntimeError("xls2csv failed for .xls file; install xls2csv or convert file to .xlsx")

    def _extract_zip_text(self, file_path: Path) -> str:
        # ZIP có thể chứa nhiều file con, nên giải nén tạm và trích từng file hợp lệ.
        with TemporaryDirectory(prefix="tbmt_zip_") as tmp_dir:
            base_dir = Path(tmp_dir)
            texts: list[str] = []
            with zipfile.ZipFile(file_path) as archive:
                for member in archive.infolist():
                    if member.is_dir():
                        continue
                    if member.file_size > 20 * 1024 * 1024:
                        continue
                    if not self._is_safe_zip_member(member.filename):
                        continue
                    target_path = base_dir / member.filename
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as source, target_path.open("wb") as target:
                        target.write(source.read())
                    if target_path.suffix.lower() not in {".pdf", ".doc", ".docx", ".xls", ".xlsx"}:
                        continue
                    try:
                        extracted = self.extract_text(target_path)
                    except UnsupportedFormatError:
                        continue
                    if extracted.strip():
                        texts.append(extracted)
            return "\n".join(texts)

    @staticmethod
    def _normalize_text(text: str) -> str:
        # Chuẩn hóa line ending và khoảng trắng để downstream dễ parse hơn.
        text = re.sub(r"\r\n?", "\n", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = DocumentTextExtractor._repair_broken_vietnamese_syllables(text)
        return text.strip()

    @staticmethod
    def _repair_broken_vietnamese_syllables(text: str) -> str:
        # Ghép lại các âm tiết tiếng Việt bị tách kiểu "v à", "y êu" khi trích PDF.
        repaired = str(text or "")
        if not repaired:
            return ""

        def _join_if_broken(match: re.Match[str]) -> str:
            head = str(match.group("head") or "")
            tail = str(match.group("tail") or "")
            if not any(ord(char) > 127 for char in tail):
                return match.group(0)
            return f"{head}{tail}"

        while True:
            updated = BROKEN_VIETNAMESE_SYLLABLE_PATTERN.sub(_join_if_broken, repaired)
            if updated == repaired:
                return updated
            repaired = updated

    @staticmethod
    def _repair_pdf_text(text: str) -> str:
        # Sửa một số lỗi phổ biến của text PDF như header/table dính vào cùng dòng.
        if not text:
            return ""

        output_lines: list[str] = []
        for raw_line in str(text).splitlines():
            line = DocumentTextExtractor._strip_inline_table_header_tokens(raw_line)
            line = INLINE_PDF_HIERARCHICAL_ITEM_PATTERN.sub(r"\n\1", line)
            for segment in line.splitlines():
                cleaned = re.sub(r"\s+", " ", segment or "").strip()
                if cleaned:
                    output_lines.append(cleaned)
        return "\n".join(output_lines).strip()

    @staticmethod
    def _strip_inline_table_header_tokens(line: str) -> str:
        # Loại cụm header lặp lại ở đầu dòng để giảm noise khi PDF bị flatten.
        tokens = str(line or "").split()
        if not tokens:
            return ""

        raw_tokens = list(tokens)
        normalized_tokens = [DocumentTextExtractor._normalize_token_for_match(token) for token in raw_tokens]

        changed = True
        while changed and raw_tokens:
            changed = False
            for sequence in INLINE_TABLE_HEADER_TOKEN_SEQUENCES:
                seq_len = len(sequence)
                if seq_len <= 0 or seq_len > len(normalized_tokens):
                    continue
                for start_index in range(0, len(normalized_tokens) - seq_len + 1):
                    if tuple(normalized_tokens[start_index : start_index + seq_len]) != sequence:
                        continue
                    del raw_tokens[start_index : start_index + seq_len]
                    del normalized_tokens[start_index : start_index + seq_len]
                    changed = True
                    break
                if changed:
                    break

        return " ".join(raw_tokens).strip()

    @staticmethod
    def _normalize_token_for_match(token: str) -> str:
        # Normalization nhẹ để match token bảng mà không phụ thuộc dấu tiếng Việt.
        decomposed = unicodedata.normalize("NFD", str(token or ""))
        ascii_like = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
        ascii_like = ascii_like.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"[^a-z0-9]+", "", ascii_like.lower())

    @staticmethod
    def _normalize_text_for_match(value: str) -> str:
        # Normalization cho cả cụm text khi so khớp pattern noise/header.
        decomposed = unicodedata.normalize("NFD", str(value or ""))
        ascii_like = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
        ascii_like = ascii_like.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"[^a-z0-9]+", " ", ascii_like.lower()).strip()

    @staticmethod
    def _is_safe_zip_member(member_path: str) -> bool:
        # Chỉ giải nén member an toàn, tránh path traversal trong ZIP.
        normalized = member_path.replace("\\", "/")
        if normalized.startswith("/") or ".." in normalized.split("/"):
            return False
        return True
