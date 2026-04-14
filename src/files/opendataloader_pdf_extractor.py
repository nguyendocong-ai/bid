"""OpenDataLoader backend for PDF extraction via its Python wrapper."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from src.files.pdf_structured_extractor import MarkdownPdfStructuredExtractor
from src.files.structured_document import StructuredDocument


class OpenDataLoaderPdfExtractor:
    """Run OpenDataLoader PDF and adapt Markdown tables for the requirement parser."""

    def __init__(
        self,
        logger,
        *,
        table_method: str = "cluster",
        reading_order: str = "xycut",
    ) -> None:
        self._logger = logger
        self._table_method = str(table_method or "cluster").strip() or "cluster"
        self._reading_order = str(reading_order or "xycut").strip() or "xycut"
        self.last_structured_document: StructuredDocument | None = None

    def extract_text(self, file_path: Path) -> str:
        document = self.extract_document(file_path)
        return document.to_text()

    def extract_document(self, file_path: Path) -> StructuredDocument:
        try:
            import opendataloader_pdf
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("opendataloader-pdf is not installed") from exc

        with TemporaryDirectory(prefix="opendataloader-pdf-") as temp_dir:
            opendataloader_pdf.convert(
                input_path=str(file_path),
                output_dir=temp_dir,
                format="markdown",
                table_method=self._table_method,
                reading_order=self._reading_order,
                quiet=True,
            )
            markdown_path = self._find_markdown_output(
                output_dir=Path(temp_dir),
                input_path=file_path,
            )
            if markdown_path is None:
                raise RuntimeError("opendataloader-pdf did not produce markdown output")
            markdown_text = markdown_path.read_text(encoding="utf-8", errors="ignore")

        document = MarkdownPdfStructuredExtractor().extract_document(markdown_text)
        self.last_structured_document = document
        exported = document.to_text()
        if exported and hasattr(self._logger, "info"):
            self._logger.info(
                "opendataloader_pdf_extraction_finished",
                extra={
                    "event": "opendataloader_pdf_extraction_finished",
                    "file_path": str(file_path),
                    "text_length": len(exported),
                    "table_method": self._table_method,
                    "reading_order": self._reading_order,
                    "structured_archetype": document.archetype,
                    "structured_row_count": len(document.rows),
                },
            )
        return document

    @staticmethod
    def _find_markdown_output(*, output_dir: Path, input_path: Path) -> Path | None:
        preferred = output_dir / f"{input_path.stem}.md"
        if preferred.exists():
            return preferred
        matches = sorted(output_dir.rglob("*.md"))
        if not matches:
            return None
        for candidate in matches:
            if candidate.stem == input_path.stem:
                return candidate
        return matches[0]
