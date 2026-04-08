"""Backend Docling để trích xuất PDF có bảng hoặc layout phức tạp."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

# Docling đôi khi export ra markdown table; pattern này giúp nhận diện delimiter.
MARKDOWN_TABLE_DELIMITER_PATTERN = re.compile(
    r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$"
)
PROCUREMENT_ITEM_MARKER_PATTERN = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,2})$")
GENERIC_PROCUREMENT_SECTION_LABELS = {
    "thiet bi chinh",
    "vat tu thi cong",
    "hang muc",
    "hang muc ha tang",
    "phan mem",
}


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
        # Chuẩn hóa line ending để downstream đọc ổn định hơn.
        normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        normalized = re.sub(r"\n{3,}", "\n\n", normalized)
        return normalized.strip()

    @classmethod
    def _adapt_markdown_tables_to_procurement_text(cls, text: str) -> str:
        # Biến markdown table sang text phẳng để pipeline procurement dễ parse.
        if not text:
            return ""

        output_lines: list[str] = []
        blank_pending = False
        raw_lines = str(text).replace("\r\n", "\n").replace("\r", "\n").splitlines()
        index = 0
        while index < len(raw_lines):
            stripped = raw_lines[index].strip()
            if not stripped:
                blank_pending = True
                index += 1
                continue

            if cls._looks_like_markdown_table_line(stripped) or cls._is_markdown_table_delimiter_line(stripped):
                table_lines: list[str] = []
                while index < len(raw_lines):
                    candidate = raw_lines[index].strip()
                    if not candidate:
                        break
                    if not (
                        cls._looks_like_markdown_table_line(candidate)
                        or cls._is_markdown_table_delimiter_line(candidate)
                    ):
                        break
                    table_lines.append(candidate)
                    index += 1

                converted_table_lines = cls._convert_markdown_table_block(table_lines)
                for converted_line in converted_table_lines:
                    if not converted_line:
                        blank_pending = True
                        continue
                    if blank_pending and output_lines and output_lines[-1] != "":
                        output_lines.append("")
                    output_lines.append(converted_line)
                    blank_pending = False
                continue

            if blank_pending and output_lines and output_lines[-1] != "":
                output_lines.append("")
            output_lines.append(stripped)
            blank_pending = False
            index += 1

        return cls._normalize_text("\n".join(output_lines))

    @classmethod
    def _convert_markdown_table_block(cls, table_lines: list[str]) -> list[str]:
        # Nếu bảng trông giống bảng procurement thì convert theo kiểu chuyên dụng.
        rows = [
            cls._split_markdown_row(line)
            for line in table_lines
            if cls._looks_like_markdown_table_line(line) and not cls._is_markdown_table_delimiter_line(line)
        ]
        rows = [row for row in rows if row]
        if not rows:
            return []

        if cls._looks_like_procurement_header(rows[0]):
            converted = cls._convert_procurement_markdown_rows(rows)
            if converted:
                return converted

        return [cls._flatten_markdown_table_line(line) for line in table_lines if cls._looks_like_markdown_table_line(line)]

    @classmethod
    def _convert_procurement_markdown_rows(cls, rows: list[list[str]]) -> list[str]:
        # Dùng cột marker/label/spec để dựng lại block mua sắm dễ đọc hơn.
        if len(rows) < 2:
            return []

        header = rows[0]
        column_map = cls._resolve_procurement_columns(header)
        if column_map["index"] is None or column_map["label"] is None or column_map["spec"] is None:
            return []

        output_lines: list[str] = []
        current_marker = ""
        current_label = ""
        current_details: list[str] = []

        def flush_current() -> None:
            # Gom nhiều dòng chi tiết vào một mục header duy nhất.
            nonlocal current_marker, current_label, current_details
            if not current_marker or not current_label:
                current_marker = ""
                current_label = ""
                current_details = []
                return
            header_line = cls._build_procurement_header_line(
                marker=current_marker,
                label=current_label,
                detail_lines=current_details,
            )
            output_lines.append(header_line)
            seen_details: set[str] = set()
            for detail in current_details:
                normalized = cls._normalize_for_match(detail)
                if not normalized or normalized in seen_details:
                    continue
                seen_details.add(normalized)
                output_lines.append(detail)
            output_lines.append("")
            current_marker = ""
            current_label = ""
            current_details = []

        for row in rows[1:]:
            marker = cls._safe_row_cell(row, column_map["index"])
            label = cls._safe_row_cell(row, column_map["label"])
            spec = cls._safe_row_cell(row, column_map["spec"])

            if cls._is_procurement_section_heading(marker=marker, label=label, spec=spec):
                flush_current()
                continue

            if marker and cls._is_procurement_item_marker(marker):
                if current_marker and marker != current_marker:
                    flush_current()
                if not current_marker:
                    current_marker = marker
                    current_label = label or spec or f"Item {marker}"
                if spec:
                    current_details.append(spec)
                continue

            if not current_marker:
                continue
            continuation = spec or label
            if continuation:
                current_details.append(continuation)

        flush_current()
        if output_lines and output_lines[-1] == "":
            output_lines.pop()
        return output_lines

    @staticmethod
    def _looks_like_markdown_table_line(line: str) -> bool:
        # Chỉ cần có pipe và đủ số cột là coi như một dòng table.
        stripped = str(line or "").strip()
        return stripped.startswith("|") and stripped.count("|") >= 2

    @staticmethod
    def _is_markdown_table_delimiter_line(line: str) -> bool:
        return bool(MARKDOWN_TABLE_DELIMITER_PATTERN.match(str(line or "").strip()))

    @staticmethod
    def _flatten_markdown_table_line(line: str) -> str:
        # Khi không chắc là procurement table thì chỉ flatten các cột thành một dòng.
        stripped = str(line or "").strip().strip("|")
        if not stripped:
            return ""
        cells = [re.sub(r"\s+", " ", cell).strip() for cell in stripped.split("|")]
        cells = [cell for cell in cells if cell]
        return " | ".join(cells).strip()

    @staticmethod
    def _split_markdown_row(line: str) -> list[str]:
        # Split row thành list cell sạch để các bước sau dễ xử lý.
        stripped = str(line or "").strip().strip("|")
        if not stripped:
            return []
        return [re.sub(r"\s+", " ", cell).strip() for cell in stripped.split("|")]

    @classmethod
    def _looks_like_procurement_header(cls, cells: list[str]) -> bool:
        # Header procurement thường có đủ STT / danh mục / mô tả thông số.
        normalized_cells = [cls._normalize_for_match(cell) for cell in cells]
        has_index = any(cell == "stt" for cell in normalized_cells)
        has_label = any("danh muc" in cell or "hang hoa thiet bi" in cell for cell in normalized_cells)
        has_spec = any("mo ta" in cell or "thong so ky thuat" in cell for cell in normalized_cells)
        return has_index and has_label and has_spec

    @classmethod
    def _resolve_procurement_columns(cls, header: list[str]) -> dict[str, int | None]:
        # Map tên cột sang index thật để đọc các row phía dưới.
        column_map: dict[str, int | None] = {
            "index": None,
            "label": None,
            "spec": None,
            "unit": None,
            "qty": None,
        }
        for position, value in enumerate(header):
            normalized = cls._normalize_for_match(value)
            if column_map["index"] is None and normalized == "stt":
                column_map["index"] = position
                continue
            if column_map["label"] is None and ("danh muc" in normalized or "hang hoa thiet bi" in normalized):
                column_map["label"] = position
                continue
            if column_map["spec"] is None and ("mo ta" in normalized or "thong so ky thuat" in normalized):
                column_map["spec"] = position
                continue
            if column_map["unit"] is None and "don vi" in normalized:
                column_map["unit"] = position
                continue
            if column_map["qty"] is None and "so luong" in normalized:
                column_map["qty"] = position
        return column_map

    @staticmethod
    def _safe_row_cell(row: list[str], index: int | None) -> str:
        # Đọc cell an toàn, tránh out-of-range khi bảng lệch cột.
        if index is None or index < 0 or index >= len(row):
            return ""
        return re.sub(r"\s+", " ", row[index] or "").strip()

    @staticmethod
    def _is_procurement_item_marker(value: str) -> bool:
        return bool(PROCUREMENT_ITEM_MARKER_PATTERN.match(str(value or "").strip()))

    @classmethod
    def _is_procurement_section_heading(cls, *, marker: str, label: str, spec: str) -> bool:
        # Các heading chung như "hạng mục", "vật tư thi công" không phải item thật.
        if not marker or spec:
            return False
        normalized_label = cls._normalize_for_match(label)
        return normalized_label in GENERIC_PROCUREMENT_SECTION_LABELS

    @classmethod
    def _build_procurement_header_line(cls, *, marker: str, label: str, detail_lines: list[str]) -> str:
        # Ghép marker + label để có header ngắn gọn nhưng vẫn đủ ngữ cảnh.
        cleaned_label = re.sub(r"\s+", " ", label or "").strip(" -|")
        if cleaned_label and len(cleaned_label.split()) <= 1 and detail_lines:
            hint = cls._build_spec_hint(detail_lines[0])
            if hint:
                cleaned_label = f"{cleaned_label} {hint}".strip()
        return f"{marker} {cleaned_label}".strip()

    @staticmethod
    def _build_spec_hint(value: str) -> str:
        # Lấy một phần đầu của spec để bổ sung vào header khi label quá chung.
        cleaned = re.sub(r"\s+", " ", value or "").strip(" -|")
        if not cleaned:
            return ""
        before_colon = cleaned.split(":", 1)[0].strip()
        if before_colon and len(before_colon.split()) <= 8:
            return before_colon
        return " ".join(cleaned.split()[:8]).strip()

    @staticmethod
    def _normalize_for_match(value: str) -> str:
        # Normalize nhẹ để so khớp label/table header mà không phụ thuộc dấu.
        decomposed = unicodedata.normalize("NFD", str(value or ""))
        ascii_like = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
        ascii_like = ascii_like.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"[^a-z0-9]+", " ", ascii_like.lower()).strip()
