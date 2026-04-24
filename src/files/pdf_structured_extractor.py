"""Structured PDF extraction helpers for Markdown-oriented backends."""

from __future__ import annotations

from dataclasses import replace
import re
import unicodedata

from src.files.structured_document import StructuredDocument, StructuredRow


MARKDOWN_TABLE_DELIMITER_PATTERN = re.compile(
    r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$"
)
MARKDOWN_IMAGE_PATTERN = re.compile(r"!\[[^\]]*\]\([^)]*\)")


class MarkdownPdfStructuredExtractor:
    """Convert PDF backend Markdown into structured rows for downstream parsing."""

    def extract_document(self, markdown_text: str) -> StructuredDocument:
        raw_lines = str(markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").splitlines()
        rows: list[StructuredRow] = []
        detected_archetypes: set[str] = set()
        index = 0

        while index < len(raw_lines):
            raw_line = raw_lines[index].strip()
            if not raw_line:
                index += 1
                continue

            if self._looks_like_markdown_table_line(raw_line) or self._is_markdown_table_delimiter_line(raw_line):
                table_lines: list[str] = []
                while index < len(raw_lines):
                    candidate = raw_lines[index].strip()
                    if not candidate:
                        break
                    if not (
                        self._looks_like_markdown_table_line(candidate)
                        or self._is_markdown_table_delimiter_line(candidate)
                    ):
                        break
                    table_lines.append(candidate)
                    index += 1
                table_document = self._parse_markdown_table(table_lines)
                if table_document is not None:
                    rows = self._merge_leading_table_continuations(
                        existing_rows=rows,
                        table_document=table_document,
                    )
                    rows.extend(table_document.rows)
                    detected_archetypes.add(table_document.archetype)
                    continue

            line = self._strip_markdown_images(raw_line)
            if not line:
                index += 1
                continue
            rows.append(StructuredRow(row_type="paragraph", text=line))
            index += 1

        archetype = "plain_text"
        if len(detected_archetypes) > 1:
            archetype = "mixed_pdf_tables"
        elif detected_archetypes:
            archetype = next(iter(detected_archetypes))
        return StructuredDocument(source_format="pdf", archetype=archetype, rows=tuple(rows))

    def _parse_markdown_table(self, table_lines: list[str]) -> StructuredDocument | None:
        rows = [
            self._split_markdown_row(line)
            for line in table_lines
            if self._looks_like_markdown_table_line(line) and not self._is_markdown_table_delimiter_line(line)
        ]
        rows = [row for row in rows if row]
        if len(rows) < 2:
            return None

        table_kind, col_map = self._detect_structured_table(rows)
        if table_kind is None or col_map is None:
            return None

        if table_kind == "technical_spec":
            items, leading_continuation_lines = self._extract_technical_spec_items(rows, col_map)
            archetype = "technical_spec_table"
        else:
            items = self._extract_boq_items(rows, col_map)
            leading_continuation_lines = []
            archetype = "boq_table"

        metadata = {
            "leading_continuation_lines": tuple(leading_continuation_lines),
            "continuation_row_type": "device_item" if table_kind == "technical_spec" else "boq_item",
        }

        if len(items) < 1 and not leading_continuation_lines:
            return None

        structured_rows: list[StructuredRow] = []
        for order, item in enumerate(items, start=1):
            label = str(item.get("label") or "").strip()
            index = str(item.get("index") or "").strip() or str(order)
            if not label:
                continue
            structured_rows.append(
                StructuredRow(
                    row_type="device_item" if table_kind == "technical_spec" else "boq_item",
                    index=index,
                    label=label,
                    spec_lines=tuple(str(line or "").strip() for line in item.get("spec_lines", [])),
                    section=str(item.get("section") or "").strip() or None,
                    unit=str(item.get("unit") or "").strip() or None,
                    quantity=str(item.get("quantity") or "").strip() or None,
                    metadata={"table_kind": table_kind},
                )
            )
        if len(structured_rows) < 1:
            return StructuredDocument(
                source_format="pdf",
                archetype=archetype,
                rows=(),
                metadata=metadata,
            )
        return StructuredDocument(
            source_format="pdf",
            archetype=archetype,
            rows=tuple(structured_rows),
            metadata=metadata,
        )

    @staticmethod
    def _looks_like_markdown_table_line(line: str) -> bool:
        stripped = str(line or "").strip()
        return stripped.startswith("|") and stripped.count("|") >= 2

    @staticmethod
    def _is_markdown_table_delimiter_line(line: str) -> bool:
        return bool(MARKDOWN_TABLE_DELIMITER_PATTERN.match(str(line or "").strip()))

    @staticmethod
    def _split_markdown_row(line: str) -> list[str]:
        stripped = str(line or "").strip().strip("|")
        if not stripped:
            return []
        return [MarkdownPdfStructuredExtractor._normalize_cell_text(cell) for cell in stripped.split("|")]

    @staticmethod
    def _strip_markdown_images(value: str) -> str:
        without_images = MARKDOWN_IMAGE_PATTERN.sub(" ", str(value or ""))
        return re.sub(r"\s+", " ", without_images).strip()

    @classmethod
    def _detect_structured_table(cls, rows: list[list[str]]) -> tuple[str | None, dict[str, int] | None]:
        header = rows[0]
        normalized_header = [cls._normalize_text(cell).lower() for cell in header]
        joined = " ".join(normalized_header)
        _label_keywords = (
            "ten hang hoa", "ten hang hoa dich vu", "ten thiet bi",
            "noi dung", "danh muc", "ten vat tu", "ten mat hang",
            "hang hoa dich vu", "ten goi thau",
        )
        if not (
            ("stt" in joined or re.search(r"(^|\s)tt(\s|$)", joined) is not None)
            and any(kw in joined for kw in _label_keywords)
        ):
            return None, None

        column_map: dict[str, int | None] = {"tt": None, "label": None, "spec": None}
        _label_col_keywords = (
            "ten hang hoa", "ten hang hoa dich vu", "ten thiet bi",
            "noi dung", "danh muc", "ten vat tu", "ten mat hang",
            "hang hoa dich vu", "ten goi thau",
        )
        _spec_col_keywords = (
            "yeu cau ky thuat", "thong so ky thuat", "mo ta ky thuat",
            "chi tieu ky thuat", "dac tinh ky thuat",
        )
        for position, value in enumerate(header):
            normalized = cls._normalize_text(value).lower()
            if column_map["tt"] is None and normalized in {"stt", "tt"}:
                column_map["tt"] = position
            elif column_map["label"] is None and any(kw in normalized for kw in _label_col_keywords):
                column_map["label"] = position
            elif column_map["spec"] is None and any(kw in normalized for kw in _spec_col_keywords):
                column_map["spec"] = position

        if column_map["tt"] is None or column_map["label"] is None:
            return None, None
        if column_map["spec"] is None:
            column_map["spec"] = min(len(header) - 1, int(column_map["label"]) + 1)

        table_kind = "technical_spec"
        if "noi dung" in joined and "so luong" in joined:
            table_kind = "boq"
        return table_kind, {"tt": int(column_map["tt"]), "label": int(column_map["label"]), "spec": int(column_map["spec"])}

    def _extract_technical_spec_items(
        self,
        rows: list[list[str]],
        col_map: dict[str, int],
    ) -> tuple[list[dict[str, object]], list[str]]:
        items: list[dict[str, object]] = []
        current_item: dict[str, object] | None = None
        leading_continuation_lines: list[str] = []
        for raw_row in rows[1:]:
            parsed = self._parse_table_row(raw_row, col_map, table_kind="technical_spec")
            if parsed is None:
                continue
            index, label, spec = parsed
            if self._is_item_index(index):
                if current_item is not None and str(current_item.get("label") or "").strip():
                    items.append(current_item)
                current_item = {
                    "index": index,
                    "label": label or self._derive_label_from_spec(spec),
                    "spec_lines": [],
                }
                if spec:
                    for line in self._split_spec_lines(spec):
                        self._append_spec_line(current_item, line)
                continue
            if current_item is None:
                leading_value = ""
                if label and spec:
                    leading_value = f"{label} {spec}".strip()
                else:
                    leading_value = spec or label
                for line in self._split_spec_lines(leading_value):
                    if line and line not in leading_continuation_lines:
                        leading_continuation_lines.append(line)
                continue
            if current_item is not None:
                if label and not str(current_item.get("label") or "").strip():
                    current_item["label"] = label
                if spec:
                    for line in self._split_spec_lines(spec):
                        self._append_spec_line(current_item, line)
        if current_item is not None and str(current_item.get("label") or "").strip():
            items.append(current_item)
        return items, leading_continuation_lines

    @staticmethod
    def _merge_leading_table_continuations(
        *,
        existing_rows: list[StructuredRow],
        table_document: StructuredDocument,
    ) -> list[StructuredRow]:
        leading_lines = [
            str(line or "").strip()
            for line in table_document.metadata.get("leading_continuation_lines", ())
            if str(line or "").strip()
        ]
        if not leading_lines or not existing_rows:
            return existing_rows

        expected_row_type = str(table_document.metadata.get("continuation_row_type") or "").strip()
        if not expected_row_type and table_document.rows:
            expected_row_type = table_document.rows[0].row_type
        if not expected_row_type:
            return existing_rows

        for position in range(len(existing_rows) - 1, -1, -1):
            previous_row = existing_rows[position]
            if previous_row.row_type != expected_row_type:
                continue
            merged_spec_lines = list(previous_row.spec_lines)
            seen = {MarkdownPdfStructuredExtractor._normalize_text(line).lower() for line in merged_spec_lines if line}
            for line in leading_lines:
                normalized = MarkdownPdfStructuredExtractor._normalize_text(line).lower()
                if not normalized or normalized in seen:
                    continue
                seen.add(normalized)
                merged_spec_lines.append(line)
            existing_rows[position] = replace(previous_row, spec_lines=tuple(merged_spec_lines))
            break
        return existing_rows

    def _extract_boq_items(self, rows: list[list[str]], col_map: dict[str, int]) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        current_section = ""
        next_index = 1
        for raw_row in rows[1:]:
            parsed = self._parse_table_row(raw_row, col_map, table_kind="boq")
            if parsed is None:
                current_section = self._extract_boq_section_label(raw_row) or current_section
                continue
            index, label, spec = parsed
            if not self._is_item_index(index):
                current_section = self._extract_boq_section_label(raw_row) or current_section
                continue
            if not label or self._should_skip_boq_label(label):
                continue
            items.append(
                {
                    "index": str(next_index),
                    "label": label,
                    "spec_lines": (),
                    "section": current_section,
                    "unit": self._extract_boq_unit(raw_row, col_map),
                    "quantity": self._extract_boq_quantity(raw_row, col_map),
                }
            )
            next_index += 1
        return items

    def _parse_table_row(
        self,
        raw_row: list[str],
        col_map: dict[str, int],
        *,
        table_kind: str,
    ) -> tuple[str, str, str] | None:
        if not raw_row:
            return None
        values = [str(cell or "").strip() for cell in raw_row]
        tt_col = col_map["tt"]
        label_col = col_map["label"]
        spec_col = col_map["spec"]
        if max(tt_col, label_col, spec_col) >= len(values):
            return None
        index = values[tt_col]
        label = values[label_col]
        spec_parts: list[str] = []
        if table_kind == "technical_spec":
            seen: set[str] = set()
            for col_idx, value in enumerate(values):
                if col_idx in {tt_col, label_col} or col_idx < spec_col or not value:
                    continue
                normalized_value = self._normalize_text(value).lower()
                normalized_label = self._normalize_text(label).lower()
                if normalized_value == normalized_label:
                    continue
                if normalized_value in {"yeu cau ky thuat", "thong so ky thuat"} or normalized_value in seen:
                    continue
                seen.add(normalized_value)
                spec_parts.append(value)
        else:
            for col_idx, value in enumerate(values):
                if col_idx in {tt_col, label_col} or col_idx < spec_col or not value:
                    continue
                spec_parts.append(value)
        spec = " ".join(part for part in spec_parts if part).strip()
        if not any((index, label, spec)):
            return None
        return index, label, spec

    @staticmethod
    def _extract_boq_section_label(raw_row: list[str]) -> str:
        joined = " ".join(str(cell or "").strip() for cell in raw_row if str(cell or "").strip())
        compact = " ".join(joined.split())
        normalized = MarkdownPdfStructuredExtractor._normalize_text(compact).lower()
        if re.match(r"^\d+\s*[-–]", normalized):
            return compact
        return ""

    @staticmethod
    def _should_skip_boq_label(label: str) -> bool:
        normalized = MarkdownPdfStructuredExtractor._normalize_text(label).lower()
        return any(
            term in normalized
            for term in (
                "cong kiem tra",
                "cong chay day",
                "cai dat lai he thong",
                "thay the va cai dat lai",
                "thi cong",
                "ban giao",
                "cau hinh",
            )
        )

    @staticmethod
    def _extract_boq_unit(raw_row: list[str], col_map: dict[str, int]) -> str:
        values = [str(cell or "").strip() for cell in raw_row]
        spec_col = int(col_map.get("spec", 0))
        if spec_col < len(values):
            return values[spec_col]
        return ""

    @staticmethod
    def _extract_boq_quantity(raw_row: list[str], col_map: dict[str, int]) -> str:
        values = [str(cell or "").strip() for cell in raw_row]
        quantity_col = int(col_map.get("spec", 0)) + 1
        if quantity_col < len(values):
            return values[quantity_col]
        return ""

    @staticmethod
    def _is_item_index(value: str) -> bool:
        return bool(re.fullmatch(r"\d{1,2}(?:\.\d{1,2}){0,2}", str(value or "").strip()))

    @staticmethod
    def _derive_label_from_spec(spec: str) -> str:
        cleaned = re.sub(r"\s+", " ", str(spec or "").replace("\n", " ")).strip(" -|")
        if not cleaned:
            return ""
        before_colon = cleaned.split(":", 1)[0].strip()
        if before_colon and len(before_colon.split()) <= 6:
            return before_colon
        return " ".join(cleaned.split()[:6]).strip()

    @staticmethod
    def _split_spec_lines(spec: str) -> list[str]:
        raw = str(spec or "").replace("<br>", "\n").replace("<br/>", "\n").replace("<br />", "\n")
        parts = [re.sub(r"\s+", " ", chunk).strip(" -|") for chunk in re.split(r"[\n;]+", raw)]
        return [part for part in parts if part]

    @staticmethod
    def _append_spec_line(item: dict[str, object], line: str) -> None:
        cleaned = re.sub(r"\s+", " ", str(line or "")).strip(" -|")
        if not cleaned:
            return
        spec_lines = item.setdefault("spec_lines", [])
        if not isinstance(spec_lines, list):
            spec_lines = []
            item["spec_lines"] = spec_lines
        if cleaned not in spec_lines:
            spec_lines.append(cleaned)

    @staticmethod
    def _normalize_text(value: str) -> str:
        collapsed = " ".join(str(value or "").split())
        decomposed = unicodedata.normalize("NFKD", collapsed)
        without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
        return without_accents

    @staticmethod
    def _normalize_cell_text(value: str) -> str:
        return MarkdownPdfStructuredExtractor._strip_markdown_images(str(value or "").replace("\n", " "))
