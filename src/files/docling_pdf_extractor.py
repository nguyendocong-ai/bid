"""Backend Docling để trích xuất PDF có bảng hoặc layout phức tạp."""

from __future__ import annotations

from pathlib import Path

from src.files.markdown_table_adapter import ProcurementMarkdownTableAdapter


class DoclingPdfExtractor:
    """Bọc Docling để xuất text từ PDF theo cấu hình OCR/table structure."""

    def __init__(
        self,
        logger,
        *,
        do_ocr: bool = False,
        do_table_structure: bool = True,
        document_timeout_seconds: float = 90.0,
    ) -> None:
        self._logger = logger
        self._do_ocr = bool(do_ocr)
        self._do_table_structure = bool(do_table_structure)
        self._document_timeout_seconds = max(1.0, float(document_timeout_seconds or 90.0))

    def extract_text(self, file_path: Path) -> str:
        # Convert PDF bằng Docling, rồi normalize và sửa lại markdown table nếu cần.
        try:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions, TableStructureOptions
            from docling.document_converter import DocumentConverter, PdfFormatOption
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("docling is not installed") from exc

        pipeline_options = PdfPipelineOptions()
        pipeline_options.do_ocr = self._do_ocr
        pipeline_options.do_table_structure = self._do_table_structure
        if hasattr(pipeline_options, "document_timeout"):
            pipeline_options.document_timeout = self._document_timeout_seconds

        if self._do_table_structure:
            try:
                table_structure_options = TableStructureOptions(do_cell_matching=True)
            except TypeError:
                table_structure_options = TableStructureOptions()
                if hasattr(table_structure_options, "do_cell_matching"):
                    table_structure_options.do_cell_matching = True
            pipeline_options.table_structure_options = table_structure_options

        converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
            }
        )
        result = converter.convert(str(file_path))
        document = getattr(result, "document", None)
        if document is None:
            return ""

        exported = ""
        # Ưu tiên text export; nếu không có thì fallback sang markdown export.
        if hasattr(document, "export_to_text"):
            exported = str(document.export_to_text() or "")
        if not exported.strip() and hasattr(document, "export_to_markdown"):
            exported = str(document.export_to_markdown() or "")
        exported = self._normalize_text(exported)
        exported = self._adapt_markdown_tables_to_procurement_text(exported)
        if exported and hasattr(self._logger, "info"):
            self._logger.info(
                "docling_pdf_extraction_finished",
                extra={
                    "event": "docling_pdf_extraction_finished",
                    "file_path": str(file_path),
                    "text_length": len(exported),
                    "docling_do_ocr": self._do_ocr,
                    "docling_do_table_structure": self._do_table_structure,
                },
            )
        return exported

    @staticmethod
    def _normalize_text(text: str) -> str:
        return ProcurementMarkdownTableAdapter.normalize_text(text)

    @classmethod
    def _adapt_markdown_tables_to_procurement_text(cls, text: str) -> str:
        return ProcurementMarkdownTableAdapter.adapt(text)
