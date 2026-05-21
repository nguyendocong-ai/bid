from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

from src.files.poppler import find_poppler_bin_dir
from src.files.scanned_table_ocr import ScannedTableOcrExtractor
from src.files.structured_document import StructuredDocument


class OcrUnavailableError(RuntimeError):
    """Raised when OCR dependencies are not available."""


class OcrExtractor:
    def __init__(self, logger) -> None:
        self._logger = logger
        self.last_structured_document: StructuredDocument | None = None

    def extract_pdf(self, file_path: Path) -> str:
        self.last_structured_document = None
        try:
            import pytesseract
            from pdf2image import convert_from_path
            from pdf2image.exceptions import PDFInfoNotInstalledError
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise OcrUnavailableError("OCR dependencies missing: install pytesseract and pdf2image") from exc

        self._configure_tesseract(pytesseract)

        try:
            poppler_bin_dir = find_poppler_bin_dir("pdfinfo")
            convert_kwargs: dict[str, Any] = {"dpi": 400}
            if poppler_bin_dir is not None:
                convert_kwargs["poppler_path"] = str(poppler_bin_dir)
            images = convert_from_path(str(file_path), **convert_kwargs)
        except PDFInfoNotInstalledError as exc:
            raise OcrUnavailableError("Poppler is not installed or not on PATH") from exc

        table_result = self._extract_scanned_table_text(images=images, pytesseract_module=pytesseract)
        if table_result:
            return table_result

        texts: list[str] = []
        for image in images:
            try:
                text = pytesseract.image_to_string(image, lang="vie+eng")
            except pytesseract.TesseractNotFoundError as exc:
                raise OcrUnavailableError("Tesseract binary is not installed or not on PATH") from exc
            except pytesseract.TesseractError as exc:
                if self._is_tesseract_data_error(exc):
                    raise OcrUnavailableError(f"Tesseract language data is unavailable: {exc}") from exc
                raise
            if text:
                texts.append(text)

        joined = "\n".join(texts).strip()
        self._logger.info(
            "ocr_finished",
            extra={"event": "ocr_finished", "file_path": str(file_path), "text_length": len(joined)},
        )
        return joined

    def _extract_scanned_table_text(self, *, images: list[Any], pytesseract_module: Any) -> str:
        try:
            table_result = ScannedTableOcrExtractor(logger=self._logger).extract(
                images=images,
                pytesseract_module=pytesseract_module,
            )
        except Exception as exc:
            if hasattr(self._logger, "warning"):
                self._logger.warning(
                    "ocr_table_extraction_failed",
                    extra={"event": "ocr_table_extraction_failed", "error": str(exc)},
                )
            return ""
        if table_result is None:
            return ""
        self.last_structured_document = table_result.structured_document
        if hasattr(self._logger, "info"):
            self._logger.info(
                "ocr_table_finished",
                extra={
                    "event": "ocr_table_finished",
                    "text_length": len(table_result.text),
                    "row_count": len(table_result.structured_document.rows),
                },
            )
        return table_result.text

    @staticmethod
    def _configure_tesseract(pytesseract_module: Any) -> None:
        tesseract_cmd = os.environ.get("TBMT_TESSERACT_CMD") or shutil.which("tesseract")
        if not tesseract_cmd:
            executable_name = "tesseract.exe" if os.name == "nt" else "tesseract"
            for candidate in OcrExtractor._tesseract_binary_candidates(executable_name):
                if candidate.exists():
                    tesseract_cmd = str(candidate)
                    break
        if tesseract_cmd and hasattr(pytesseract_module, "pytesseract"):
            pytesseract_module.pytesseract.tesseract_cmd = tesseract_cmd

        tbmt_tessdata_prefix = os.environ.get("TBMT_TESSDATA_PREFIX")
        if tbmt_tessdata_prefix:
            os.environ["TESSDATA_PREFIX"] = tbmt_tessdata_prefix
            return
        if os.environ.get("TESSDATA_PREFIX"):
            return

        for candidate in OcrExtractor._tessdata_candidates(tesseract_cmd):
            if (candidate / "vie.traineddata").exists() or (candidate / "eng.traineddata").exists():
                os.environ["TESSDATA_PREFIX"] = str(candidate)
                return

    @staticmethod
    def _tesseract_binary_candidates(executable_name: str) -> tuple[Path, ...]:
        candidates = [
            Path(sys.prefix) / ("Scripts" if os.name == "nt" else "bin") / executable_name,
        ]
        if os.name == "nt":
            for env_name, fallback in (
                ("ProgramFiles", r"C:\Program Files"),
                ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            ):
                base_dir = os.environ.get(env_name) or fallback
                candidates.append(Path(base_dir) / "Tesseract-OCR" / executable_name)
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Programs" / "Tesseract-OCR" / executable_name)
        return tuple(candidates)

    @staticmethod
    def _tessdata_candidates(tesseract_cmd: str | None) -> tuple[Path, ...]:
        candidates: list[Path] = []
        if tesseract_cmd:
            candidates.append(Path(tesseract_cmd).parent / "tessdata")
        candidates.extend(
            (
                Path(sys.prefix) / "share" / "tessdata",
                Path(sys.prefix) / "share" / "tesseract-ocr" / "4.00" / "tessdata",
            )
        )
        return tuple(candidates)

    @staticmethod
    def _is_tesseract_data_error(exc: Exception) -> bool:
        message = str(exc).lower()
        return any(
            marker in message
            for marker in (
                "error opening data file",
                "failed loading language",
                "tessdata_prefix",
                "could not initialize tesseract",
            )
        )
