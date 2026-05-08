"""Shared adapter to flatten Markdown procurement tables into parser-friendly text."""

from __future__ import annotations

import re
import unicodedata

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
CONTINUATION_PREFIX = "__PROCUREMENT_CONTINUATION__:"


class ProcurementMarkdownTableAdapter:
    """Convert Markdown tables into flat procurement text blocks."""

    @staticmethod
    def normalize_text(text: str) -> str:
        normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        normalized = re.sub(r"\n{3,}", "\n\n", normalized)
        return normalized.strip()

    @staticmethod
    def clean_markdown_layout(text: str) -> str:
        """Merge split markdown tables and fix misplaced <br> tags while keeping table structure."""
        if not text:
            return ""
        
        # 1. Nối các bảng bị ngắt trang (Merge split tables)
        # Tìm kiếm dải phân cách trang (---) theo sau là dòng tiêu đề bảng và dòng định dạng (|---|---|)
        table_divider_pattern = re.compile(
            r'\n{2,}---\n{2,}\|[^|\n]+\|[^|\n]+\|.*?\n\|(?:[\s:-]+\|)+\n',
            re.IGNORECASE
        )
        cleaned = table_divider_pattern.sub('\n', text)
        
        # 2. Sửa lỗi thẻ <br> sai chỗ trong bảng
        # Nếu theo sau <br> là bullet point (- hoặc + hoặc *) thì giữ nguyên, ngược lại thay bằng khoảng trắng
        def fix_br(match):
            next_char = match.group(1)
            if next_char in ['-', '+', '*']:
                return '<br>' + next_char
            else:
                return ' ' + next_char

        cleaned = re.sub(r'(?i)<br\s*/?>\s*(.)', fix_br, cleaned)
        
        # 3. Nối văn bản (Un-wrap text) bị gãy dòng bên ngoài bảng
        lines = cleaned.split('\n')
        new_lines = []
        for line in lines:
            if new_lines and len(line) > 0 and line[0].islower() and new_lines[-1].strip() and new_lines[-1].strip()[-1] not in ['.', ':', ';', '!', '?']:
                new_lines[-1] = new_lines[-1] + ' ' + line.strip()
            else:
                new_lines.append(line)
                
        return '\n'.join(new_lines)

    @classmethod
    def adapt(cls, text: str) -> str:
        if not text:
            return ""

        # Tiền xử lý để nối các bảng và dọn dẹp các ký tự ngắt dòng thừa
        cleaned_text = cls.clean_markdown_layout(text)

        output_lines: list[str] = []
        blank_pending = False
        raw_lines = str(cleaned_text).replace("\r\n", "\n").replace("\r", "\n").splitlines()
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
                    if converted_line.startswith(CONTINUATION_PREFIX):
                        cls._append_continuation_line(
                            output_lines=output_lines,
                            continuation=converted_line.removeprefix(CONTINUATION_PREFIX),
                        )
                        blank_pending = False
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

        return cls.normalize_text("\n".join(output_lines))

    @classmethod
    def _append_continuation_line(cls, *, output_lines: list[str], continuation: str) -> None:
        cleaned = cls.normalize_text(continuation)
        if not cleaned:
            return
        if output_lines and output_lines[-1] == "":
            output_lines.pop()
            if output_lines:
                output_lines.append(cleaned)
                output_lines.append("")
                return
        output_lines.append(cleaned)

    @classmethod
    def _convert_markdown_table_block(cls, table_lines: list[str]) -> list[str]:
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
        leading_continuations: list[str] = []

        def flush_current() -> None:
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
                for fragment in cls._split_detail_fragments(detail):
                    normalized = cls._normalize_for_match(fragment)
                    if not normalized or normalized in seen_details:
                        continue
                    seen_details.add(normalized)
                    output_lines.append(fragment)
            output_lines.append("")
            current_marker = ""
            current_label = ""
            current_details = []

        for row in rows[1:]:
            if cls._looks_like_procurement_header(row):
                continue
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
                    current_details.extend(cls._split_detail_fragments(spec))
                continue

            continuation_values = cls._split_detail_fragments(spec or label)
            if not current_marker:
                leading_continuations.extend(continuation_values)
                continue
            current_details.extend(continuation_values)

        flush_current()
        prefixed_leading = [f"{CONTINUATION_PREFIX}{value}" for value in leading_continuations if value]
        if output_lines and output_lines[-1] == "":
            output_lines.pop()
        return prefixed_leading + output_lines

    @staticmethod
    def _looks_like_markdown_table_line(line: str) -> bool:
        stripped = str(line or "").strip()
        return stripped.startswith("|") and stripped.count("|") >= 2

    @staticmethod
    def _is_markdown_table_delimiter_line(line: str) -> bool:
        return bool(MARKDOWN_TABLE_DELIMITER_PATTERN.match(str(line or "").strip()))

    @staticmethod
    def _flatten_markdown_table_line(line: str) -> str:
        stripped = str(line or "").strip().strip("|")
        if not stripped:
            return ""
        cells = [ProcurementMarkdownTableAdapter._normalize_cell_text(cell) for cell in stripped.split("|")]
        cells = [cell for cell in cells if cell]
        return " | ".join(cells).strip()

    @staticmethod
    def _split_markdown_row(line: str) -> list[str]:
        stripped = str(line or "").strip().strip("|")
        if not stripped:
            return []
        return [ProcurementMarkdownTableAdapter._normalize_cell_text(cell) for cell in stripped.split("|")]

    @classmethod
    def _looks_like_procurement_header(cls, cells: list[str]) -> bool:
        normalized_cells = [cls._normalize_for_match(cell) for cell in cells]
        has_index = any(cell in {"stt", "tt"} for cell in normalized_cells)
        has_label = any(
            "danh muc" in cell
            or "hang hoa thiet bi" in cell
            or "ten hang hoa" in cell
            or "ten hang hoa dich vu" in cell
            for cell in normalized_cells
        )
        has_spec = any(
            "mo ta" in cell
            or "thong so ky thuat" in cell
            or "yeu cau ky thuat" in cell
            for cell in normalized_cells
        )
        return has_index and has_label and has_spec

    @classmethod
    def _resolve_procurement_columns(cls, header: list[str]) -> dict[str, int | None]:
        column_map: dict[str, int | None] = {
            "index": None,
            "label": None,
            "spec": None,
            "unit": None,
            "qty": None,
        }
        for position, value in enumerate(header):
            normalized = cls._normalize_for_match(value)
            if column_map["index"] is None and normalized in {"stt", "tt"}:
                column_map["index"] = position
                continue
            if column_map["label"] is None and (
                "danh muc" in normalized
                or "hang hoa thiet bi" in normalized
                or "ten hang hoa" in normalized
                or "ten hang hoa dich vu" in normalized
            ):
                column_map["label"] = position
                continue
            if column_map["spec"] is None and (
                "mo ta" in normalized
                or "thong so ky thuat" in normalized
                or "yeu cau ky thuat" in normalized
            ):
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
        if index is None or index < 0 or index >= len(row):
            return ""
        return ProcurementMarkdownTableAdapter._normalize_cell_text(row[index] or "")

    @staticmethod
    def _normalize_cell_text(value: str) -> str:
        normalized = re.sub(r"(?i)<br\s*/?>", "\n", str(value or ""))
        normalized = re.sub(r"[ \t]+", " ", normalized)
        normalized = re.sub(r"\n{3,}", "\n\n", normalized)
        return normalized.strip()

    @classmethod
    def _split_detail_fragments(cls, value: str) -> list[str]:
        normalized = cls._normalize_cell_text(value)
        if not normalized:
            return []
        return [
            fragment.strip(" -|")
            for fragment in normalized.splitlines()
            if fragment.strip(" -|")
        ]

    @staticmethod
    def _is_procurement_item_marker(value: str) -> bool:
        return bool(PROCUREMENT_ITEM_MARKER_PATTERN.match(str(value or "").strip()))

    @classmethod
    def _is_procurement_section_heading(cls, *, marker: str, label: str, spec: str) -> bool:
        if not marker or spec:
            return False
        normalized_label = cls._normalize_for_match(label)
        return normalized_label in GENERIC_PROCUREMENT_SECTION_LABELS

    @classmethod
    def _build_procurement_header_line(cls, *, marker: str, label: str, detail_lines: list[str]) -> str:
        cleaned_label = re.sub(r"\s+", " ", label or "").strip(" -|")
        if cleaned_label and len(cleaned_label.split()) <= 1 and detail_lines:
            hint = cls._build_spec_hint(detail_lines[0])
            if hint:
                cleaned_label = f"{cleaned_label} {hint}".strip()
        return f"{marker} {cleaned_label}".strip()

    @staticmethod
    def _build_spec_hint(value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value or "").strip(" -|")
        if not cleaned:
            return ""
        before_colon = cleaned.split(":", 1)[0].strip()
        if before_colon and len(before_colon.split()) <= 8:
            return before_colon
        return " ".join(cleaned.split()[:8]).strip()

    @staticmethod
    def _normalize_for_match(value: str) -> str:
        decomposed = unicodedata.normalize("NFD", str(value or ""))
        ascii_like = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
        ascii_like = ascii_like.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"[^a-z0-9]+", " ", ascii_like.lower()).strip()
