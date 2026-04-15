"""Structure-aware DOCX extractor that preserves block order and procurement tables."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from src.files.structured_document import StructuredDocument, StructuredRow


class DocxStructuredExtractor:
    """Read DOCX in document order and export procurement tables as parser-friendly blocks."""

    def __init__(self, logger) -> None:
        self._logger = logger

    def extract_text(self, file_path: Path) -> str:
        return self.extract_document(file_path).to_text()

    def extract_document(self, file_path: Path) -> StructuredDocument:
        try:
            from docx import Document
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("python-docx is not installed") from exc

        doc = Document(str(file_path))
        rows: list[StructuredRow] = []
        detected_archetypes: set[str] = set()
        for kind, block in self._iter_docx_blocks(doc):
            if kind == "paragraph":
                text = str(getattr(block, "text", "") or "").strip()
                if text:
                    rows.append(StructuredRow(row_type="paragraph", text=text))
                continue

            table_document = self._extract_structured_table_document(block)
            if table_document is not None:
                rows.extend(table_document.rows)
                if table_document.archetype:
                    detected_archetypes.add(table_document.archetype)
                continue
            for row_text in self._extract_table_rows([block]):
                rows.append(StructuredRow(row_type="table_row", text=row_text))

        archetype = "plain_text"
        if "mixed_docx_tables" in detected_archetypes or len(detected_archetypes) > 1:
            archetype = "mixed_docx_tables"
        elif detected_archetypes:
            archetype = next(iter(detected_archetypes))

        document = StructuredDocument(
            source_format="docx",
            archetype=archetype,
            rows=tuple(rows),
            metadata={"file_path": str(file_path)},
        )
        exported = document.to_text()
        if exported and hasattr(self._logger, "info"):
            self._logger.info(
                "docx_structured_extraction_finished",
                extra={
                    "event": "docx_structured_extraction_finished",
                    "file_path": str(file_path),
                    "text_length": len(exported),
                    "archetype": archetype,
                    "row_count": len(rows),
                },
            )
        return document

    @staticmethod
    def _iter_docx_blocks(doc) -> list[tuple[str, object]]:
        try:
            from docx.document import Document as DocumentObject
            from docx.oxml.table import CT_Tbl
            from docx.oxml.text.paragraph import CT_P
            from docx.table import Table
            from docx.text.paragraph import Paragraph
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("python-docx is not installed") from exc

        if not isinstance(doc, DocumentObject):
            return []

        output: list[tuple[str, object]] = []
        body = getattr(getattr(doc, "element", None), "body", None)
        if body is None:
            return output

        for child in body.iterchildren():
            if isinstance(child, CT_P):
                output.append(("paragraph", Paragraph(child, doc)))
            elif isinstance(child, CT_Tbl):
                output.append(("table", Table(child, doc)))
        return output

    @staticmethod
    def _extract_table_rows(tables) -> list[str]:
        rows: list[str] = []
        for table in tables:
            for row in table.rows:
                seen_tcs: set[int] = set()
                values: list[str] = []
                for cell in row.cells:
                    tc_id = id(getattr(cell, "_tc", cell))
                    if tc_id in seen_tcs:
                        continue
                    seen_tcs.add(tc_id)
                    text = str(cell.text or "").strip()
                    if text:
                        values.append(text)
                if values:
                    rows.append(" | ".join(values))
        return rows

    def _extract_structured_table_document(self, table) -> StructuredDocument | None:
        rows: list[list[str]] = []
        for row in getattr(table, "rows", []):
            seen_tcs: set[int] = set()
            values: list[str] = []
            for cell in row.cells:
                tc_id = id(getattr(cell, "_tc", cell))
                if tc_id in seen_tcs:
                    continue
                seen_tcs.add(tc_id)
                values.append(str(cell.text or "").strip())
            if any(values):
                rows.append(values)
        if not rows:
            return None

        table_kind, col_map = self._detect_structured_table(rows)
        if table_kind is None or col_map is None:
            return None

        if table_kind == "technical_spec":
            items = self._extract_technical_spec_items(rows, col_map)
            archetype = "technical_spec_table"
        elif table_kind == "boq":
            items = self._extract_boq_items(rows, col_map)
            archetype = "boq_table"
        else:
            items = []
            archetype = "plain_text"

        if len(items) < 2:
            return None

        structured_rows: list[StructuredRow] = []
        for order, item in enumerate(items, start=1):
            label = str(item.get("label") or "").strip()
            index = str(item.get("index") or "").strip() or str(order)
            spec_lines = tuple(str(line or "").strip() for line in item.get("spec_lines", []))
            if not index or not label:
                continue
            structured_rows.append(
                StructuredRow(
                    row_type="device_item" if table_kind == "technical_spec" else "boq_item",
                    index=index,
                    label=label,
                    spec_lines=spec_lines,
                    section=str(item.get("section") or "").strip() or None,
                    unit=str(item.get("unit") or "").strip() or None,
                    quantity=str(item.get("quantity") or "").strip() or None,
                    metadata={"table_kind": table_kind},
                )
            )

        if len(structured_rows) < 2:
            return None
        return StructuredDocument(source_format="docx", archetype=archetype, rows=tuple(structured_rows))

    @classmethod
    def _detect_structured_table(cls, rows: list[list[str]]) -> tuple[str | None, dict[str, int] | None]:
        header_index: int | None = None
        for idx, row in enumerate(rows):
            normalized_cells = [cls._normalize_text(cell).lower() for cell in row if cell and cell.strip()]
            joined = " ".join(normalized_cells)
            _label_keywords = (
                "ten hang hoa", "ten thiet bi", "noi dung", "ten vat tu",
                "ten mat hang", "danh muc", "hang hoa dich vu", "ten goi thau",
            )
            _spec_keywords = (
                "yeu cau ky thuat", "thong so ky thuat", "mo ta ky thuat",
                "chi tieu ky thuat", "dac tinh ky thuat", "chat luong",
                "tieu chuan", "so luong",
            )
            has_index_header = (
                "stt" in joined
                or re.search(r"(^|\s)tt(\s|$)", joined) is not None
                or "hang muc so" in joined
            )
            if (
                has_index_header
                and any(kw in joined for kw in _label_keywords)
                and any(kw in joined for kw in _spec_keywords)
            ):
                header_index = idx
                break
        if header_index is None:
            return None, None

        data_rows = rows[header_index + 1 :]
        tt_col: int | None = None
        label_col: int | None = None
        spec_col: int | None = None
        header_joined = " ".join(
            cls._normalize_text(cell).lower() for cell in rows[header_index] if cell and cell.strip()
        )
        table_kind = "technical_spec"
        if "noi dung" in header_joined and "so luong" in header_joined:
            table_kind = "boq"

        for row in data_rows:
            for col_idx, cell in enumerate(row):
                if cls._is_procurement_index(cell):
                    tt_col = col_idx
                    break
            if tt_col is None:
                continue
            for col_idx in range(tt_col + 1, len(row)):
                cell = str(row[col_idx] or "").strip()
                if cell and not cls._is_procurement_index(cell):
                    label_col = col_idx
                    break
            if label_col is not None:
                for col_idx in range(label_col + 1, len(row)):
                    cell = str(row[col_idx] or "").strip()
                    if cell:
                        spec_col = col_idx
                        break
                if spec_col is None:
                    spec_col = label_col
                break

        if tt_col is None or label_col is None or spec_col is None:
            return None, None
        return table_kind, {"tt": tt_col, "label": label_col, "spec": spec_col, "header_index": header_index}

    def _extract_technical_spec_items(self, rows: list[list[str]], col_map: dict[str, int]) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        current_item: dict[str, object] | None = None
        for raw_row in rows[col_map["header_index"] + 1 :]:
            parsed = self._parse_procurement_row(raw_row, col_map, table_kind="technical_spec")
            if parsed is None:
                continue
            index, label, spec = parsed
            if self._is_procurement_index(index):
                if (
                    current_item is not None
                    and str(current_item.get("label") or "").strip()
                    and not self._should_skip_boq_label(str(current_item.get("label") or ""))
                ):
                    items.append(current_item)
                current_item = {
                    "index": index,
                    "label": label or self._derive_label_from_spec(spec),
                    "spec_lines": [],
                }
                if spec:
                    for line in self._split_spec_lines(spec):
                        self._append_spec_line(current_item, line)
            elif current_item is not None:
                if label and not str(current_item.get("label") or "").strip():
                    current_item["label"] = label
                if spec:
                    for line in self._split_spec_lines(spec):
                        self._append_spec_line(current_item, line)

        if (
            current_item is not None
            and str(current_item.get("label") or "").strip()
            and not self._should_skip_boq_label(str(current_item.get("label") or ""))
        ):
            items.append(current_item)
        return items

    def _extract_boq_items(self, rows: list[list[str]], col_map: dict[str, int]) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        current_section = ""
        next_index = 1
        for raw_row in rows[col_map["header_index"] + 1 :]:
            parsed = self._parse_procurement_row(raw_row, col_map, table_kind="boq")
            if parsed is None:
                current_section = self._extract_boq_section_label(raw_row) or current_section
                continue

            index, label, spec = parsed
            if not self._is_procurement_index(index):
                current_section = self._extract_boq_section_label(raw_row) or current_section
                continue
            if not label or self._should_skip_boq_label(label):
                continue

            item = {
                "index": str(next_index),
                "label": label,
                "spec_lines": [],
                "section": current_section,
                "unit": self._extract_boq_unit(raw_row, col_map),
                "quantity": self._extract_boq_quantity(raw_row, col_map),
            }
            next_index += 1
            items.append(item)
        return items

    @staticmethod
    def _parse_procurement_row(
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
            seen_spec_parts: set[str] = set()
            for col_idx, value in enumerate(values):
                if col_idx in {tt_col, label_col} or col_idx < spec_col or not value:
                    continue
                normalized_value = DocxStructuredExtractor._normalize_text(value).lower()
                normalized_label = DocxStructuredExtractor._normalize_text(label).lower()
                if normalized_value == normalized_label or normalized_value in {"yeu cau ky thuat", "thong so ky thuat"}:
                    continue
                if normalized_value in seen_spec_parts:
                    continue
                seen_spec_parts.add(normalized_value)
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
    def _is_procurement_index(value: str) -> bool:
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
    def _extract_boq_section_label(raw_row: list[str]) -> str:
        joined = " ".join(str(cell or "").strip() for cell in raw_row if str(cell or "").strip())
        compact = " ".join(joined.split())
        normalized = DocxStructuredExtractor._normalize_text(compact)
        if re.match(r"^\d+\s*[-–]", normalized):
            return compact
        return ""

    @staticmethod
    def _should_skip_boq_label(label: str) -> bool:
        normalized = DocxStructuredExtractor._normalize_text(label).lower()
        service_terms = (
            "cong kiem tra",
            "cong chay day",
            "cai dat lai he thong",
            "thay the va cai dat lai",
            "thi cong",
            "ban giao",
            "cau hinh",
        )
        return any(term in normalized for term in service_terms)

    @staticmethod
    def _normalize_text(value: str) -> str:
        collapsed = " ".join(str(value or "").split())
        decomposed = unicodedata.normalize("NFKD", collapsed)
        without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
        return without_accents

    @staticmethod
    def _extract_boq_unit(raw_row: list[str], col_map: dict[str, int]) -> str:
        values = [str(cell or "").strip() for cell in raw_row]
        label_col = int(col_map.get("label", 0))
        spec_col = int(col_map.get("spec", label_col))
        if spec_col > label_col and spec_col < len(values):
            return values[spec_col]
        return ""

    @staticmethod
    def _extract_boq_quantity(raw_row: list[str], col_map: dict[str, int]) -> str:
        values = [str(cell or "").strip() for cell in raw_row]
        spec_col = int(col_map.get("spec", 0))
        quantity_col = spec_col + 1
        if quantity_col < len(values):
            return values[quantity_col]
        return ""
