from __future__ import annotations

import re
import subprocess
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from src.files.ocr import OcrExtractor, OcrUnavailableError


class UnsupportedFormatError(RuntimeError):
    """Raised when attachment format is unsupported."""


class DocumentTextExtractor:
    def __init__(self, logger, enable_ocr_fallback: bool = True) -> None:
        self._logger = logger
        self._enable_ocr_fallback = enable_ocr_fallback
        self._ocr_extractor = OcrExtractor(logger=logger) if enable_ocr_fallback else None

    def extract_text(self, file_path: Path) -> str:
        suffix = file_path.suffix.lower()
        if suffix == ".pdf":
            text = self._extract_pdf_text(file_path)
            if text:
                return self._normalize_text(text)
            if self._ocr_extractor is not None:
                try:
                    return self._normalize_text(self._ocr_extractor.extract_pdf(file_path))
                except OcrUnavailableError:
                    self._logger.warning(
                        "ocr_unavailable",
                        extra={"event": "ocr_unavailable", "file_path": str(file_path)},
                    )
            return ""
        if suffix == ".docx":
            return self._normalize_text(self._extract_docx_text(file_path))
        if suffix == ".doc":
            return self._normalize_text(self._extract_doc_text(file_path))
        if suffix == ".xlsx":
            return self._normalize_text(self._extract_xlsx_text(file_path))
        if suffix == ".xls":
            return self._normalize_text(self._extract_xls_text(file_path))
        if suffix == ".zip":
            return self._normalize_text(self._extract_zip_text(file_path))
        raise UnsupportedFormatError(f"Unsupported extension: {suffix}")

    def _extract_pdf_text(self, file_path: Path) -> str:
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("pypdf is not installed") from exc

        reader = PdfReader(str(file_path))
        texts: list[str] = []
        for page in reader.pages:
            page_text = page.extract_text() or ""
            if page_text.strip():
                texts.append(page_text)
        return "\n".join(texts).strip()

    def _extract_docx_text(self, file_path: Path) -> str:
        try:
            from docx import Document
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("python-docx is not installed") from exc

        doc = Document(str(file_path))
        parts = [paragraph.text.strip() for paragraph in doc.paragraphs if paragraph.text.strip()]
        parts.extend(self._extract_docx_table_rows(doc.tables))
        return "\n".join(parts)

    def _extract_docx_table_rows(self, tables) -> list[str]:
        rows: list[str] = []
        for table in tables:
            for row in table.rows:
                values = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
                if values:
                    rows.append(" | ".join(values))
        return rows

    def _extract_doc_text(self, file_path: Path) -> str:
        result = subprocess.run(
            ["antiword", str(file_path)],
            capture_output=True,
            check=False,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"antiword failed for {file_path}: {result.stderr.strip()}")
        return result.stdout.strip()

    def _extract_xlsx_text(self, file_path: Path) -> str:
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
        text = re.sub(r"\r\n?", "\n", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @staticmethod
    def _is_safe_zip_member(member_path: str) -> bool:
        normalized = member_path.replace("\\", "/")
        if normalized.startswith("/") or ".." in normalized.split("/"):
            return False
        return True
