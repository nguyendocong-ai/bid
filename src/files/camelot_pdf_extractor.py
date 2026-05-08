"""Camelot backend for PDF table extraction.

Camelot dùng đường kẻ (lattice) hoặc whitespace (stream) để nhận dạng bảng,
trả về DataFrame cho từng bảng. Backend này parse DataFrame trực tiếp thành
StructuredRow thay vì đi qua Markdown intermediary — giữ được cấu trúc
xuống dòng trong spec cell mà Markdown table format không cho phép.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from src.files.structured_document import StructuredDocument, StructuredRow


_MIN_TABLE_ACCURACY = 50.0
_MIN_TABLE_ROWS = 2

_LABEL_COL_KEYWORDS = (
    "ten hang hoa", "ten hang hoa dich vu", "ten thiet bi",
    "noi dung", "danh muc", "ten vat tu", "ten mat hang",
    "hang hoa dich vu", "ten goi thau",
)
_SPEC_COL_KEYWORDS = (
    "yeu cau ky thuat", "thong so ky thuat", "mo ta ky thuat",
    "chi tieu ky thuat", "dac tinh ky thuat",
)


class CamelotPdfExtractor:
    """Trích bảng từ PDF qua camelot, ưu tiên lattice rồi fallback stream."""

    def __init__(
        self,
        logger,
        *,
        flavor: str = "auto",
        min_accuracy: float = _MIN_TABLE_ACCURACY,
    ) -> None:
        self._logger = logger
        normalized_flavor = str(flavor or "auto").strip().lower()
        if normalized_flavor not in {"lattice", "stream", "auto"}:
            raise ValueError("flavor must be one of: lattice, stream, auto")
        self._flavor = normalized_flavor
        self._min_accuracy = max(0.0, float(min_accuracy))
        self.last_structured_document: StructuredDocument | None = None

    def extract_text(self, file_path: Path) -> str:
        document = self.extract_document(file_path)
        return document.to_text()

    def extract_document(self, file_path: Path) -> StructuredDocument:
        try:
            import camelot
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("Required dependencies (camelot-py, pypdf) are not installed") from exc

        reader = PdfReader(str(file_path))
        page_count = len(reader.pages)
        
        all_rows: list[StructuredRow] = []
        detected_archetypes: set[str] = set()
        
        # Persistent state for table parsing across pages
        parsing_state = {
            "current_item": None,
            "next_order": 1,
            "last_spec_col_map": None,
            "last_spec_col_count": None,
        }

        for page_idx in range(1, page_count + 1):
            # 1. Extract paragraphs for this page
            page_paragraphs = self._extract_page_paragraphs(reader, page_idx)
            all_rows.extend(page_paragraphs)
            
            # 2. Extract tables for this page
            tables = self._read_page_tables(camelot, file_path, page_idx)
            page_table_rows, page_archetypes = self._tables_to_structured_rows(tables, parsing_state)
            
            all_rows.extend(page_table_rows)
            detected_archetypes.update(page_archetypes)

        archetype = "plain_text"
        if "technical_spec_table" in detected_archetypes:
            archetype = "technical_spec_table"
        elif "boq_table" in detected_archetypes:
            archetype = "boq_table"
        elif detected_archetypes:
            archetype = next(iter(detected_archetypes))

        document = StructuredDocument(
            source_format="pdf",
            archetype=archetype,
            rows=tuple(all_rows),
        )
        self.last_structured_document = document

        exported = document.to_text()
        if hasattr(self._logger, "info"):
            self._logger.info(
                "camelot_pdf_extraction_finished",
                extra={
                    "event": "camelot_pdf_extraction_finished",
                    "file_path": str(file_path),
                    "text_length": len(exported),
                    "page_count": page_count,
                    "flavor_used": self._flavor,
                    "structured_archetype": archetype,
                    "structured_row_count": len(all_rows),
                },
            )
        return document

    # ------------------------------------------------------------------
    # Camelot I/O
    # ------------------------------------------------------------------

    def _read_page_tables(self, camelot, file_path: Path, page_idx: int) -> list:
        pages_str = str(page_idx)
        if self._flavor == "lattice":
            return self._read_with_flavor(camelot, file_path, "lattice", pages_str)
        if self._flavor == "stream":
            return self._read_with_flavor(camelot, file_path, "stream", pages_str)

        lattice_tables = self._read_with_flavor(camelot, file_path, "lattice", pages_str)
        good_lattice = [t for t in lattice_tables if t.accuracy >= self._min_accuracy]
        if good_lattice:
            return good_lattice

        stream_tables = self._read_with_flavor(camelot, file_path, "stream", pages_str)
        good_stream = [t for t in stream_tables if t.accuracy >= self._min_accuracy]
        return good_stream or lattice_tables or stream_tables

    def _read_with_flavor(self, camelot, file_path: Path, flavor: str, pages: str = "all") -> list:
        try:
            return list(camelot.read_pdf(str(file_path), flavor=flavor, pages=pages))
        except Exception as exc:
            if hasattr(self._logger, "warning"):
                self._logger.warning(
                    "camelot_read_failed",
                    extra={
                        "event": "camelot_read_failed",
                        "file_path": str(file_path),
                        "flavor": flavor,
                        "pages": pages,
                        "error": str(exc),
                    },
                )
            return []

    # ------------------------------------------------------------------
    # DataFrame → StructuredRow
    # ------------------------------------------------------------------

    def _tables_to_structured_rows(
        self, tables: list, state: dict
    ) -> tuple[list[StructuredRow], set[str]]:
        all_rows: list[StructuredRow] = []
        archetypes: set[str] = set()

        for table in tables:
            if table.accuracy < self._min_accuracy:
                continue
            raw_rows = table.df.values.tolist()
            if len(raw_rows) < _MIN_TABLE_ROWS:
                continue

            str_rows = [[str(cell or "").strip() for cell in row] for row in raw_rows]
            col_count = len(str_rows[0])
            
            table_kind, col_map = self._detect_table_kind(str_rows)
            
            # Nếu không tìm thấy header nhưng cấu trúc cột khớp với bảng spec trước đó, dùng lại col_map
            if table_kind is None and state.get("last_spec_col_map") and col_count == state.get("last_spec_col_count"):
                table_kind = "technical_spec"
                col_map = state["last_spec_col_map"].copy()
                col_map["header_idx"] = -1 # Không có header, bắt đầu từ dòng đầu

            if table_kind is None or col_map is None:
                # Bảng không có header nhận biết được — render dạng paragraph
                for row in str_rows:
                    text = " | ".join(c for c in row if c)
                    if text:
                        all_rows.append(StructuredRow(row_type="paragraph", text=text))
                continue

            if table_kind == "technical_spec":
                state["last_spec_col_map"] = col_map
                state["last_spec_col_count"] = col_count
                rows = self._parse_spec_table(str_rows, col_map, state)
                archetypes.add("technical_spec_table")
            else:
                rows = self._parse_boq_table(str_rows, col_map, state)
                archetypes.add("boq_table")
            all_rows.extend(rows)

        return all_rows, archetypes

    @classmethod
    def _detect_table_kind(
        cls, rows: list[list[str]]
    ) -> tuple[str | None, dict[str, int] | None]:
        """Tìm header row và map TT/label/spec column index."""
        header_idx: int | None = None
        for idx, row in enumerate(rows):
            joined = " ".join(cls._normalize(cell).lower() for cell in row if cell.strip())
            has_index = "stt" in joined or re.search(r"(^|\s)tt(\s|$)", joined)
            has_label = any(kw in joined for kw in _LABEL_COL_KEYWORDS)
            has_spec_or_qty = any(kw in joined for kw in _SPEC_COL_KEYWORDS) or "so luong" in joined
            if has_index and has_label and has_spec_or_qty:
                header_idx = idx
                break
        if header_idx is None:
            return None, None

        header = rows[header_idx]
        col_map: dict[str, int | None] = {"tt": None, "label": None, "spec": None}
        for pos, cell in enumerate(header):
            norm = cls._normalize(cell).lower()
            if col_map["tt"] is None and norm in {"stt", "tt", "stt.", "tt."}:
                col_map["tt"] = pos
            elif col_map["label"] is None and any(kw in norm for kw in _LABEL_COL_KEYWORDS):
                col_map["label"] = pos
            elif col_map["spec"] is None and any(kw in norm for kw in _SPEC_COL_KEYWORDS):
                col_map["spec"] = pos

        if col_map["tt"] is None or col_map["label"] is None:
            return None, None
        if col_map["spec"] is None:
            tt = int(col_map["tt"])
            label = int(col_map["label"])
            col_map["spec"] = min(len(header) - 1, label + 1) if label + 1 != tt else label

        joined_header = " ".join(cls._normalize(c).lower() for c in header if c.strip())
        table_kind = "boq" if ("noi dung" in joined_header and "so luong" in joined_header) else "technical_spec"
        return table_kind, {
            "tt": int(col_map["tt"]),
            "label": int(col_map["label"]),
            "spec": int(col_map["spec"]),
            "header_idx": header_idx,
        }

    def _parse_spec_table(
        self, rows: list[list[str]], col_map: dict[str, int], state: dict
    ) -> list[StructuredRow]:
        tt_col = col_map["tt"]
        label_col = col_map["label"]
        spec_col = col_map["spec"]
        header_idx = col_map["header_idx"]

        items: list[StructuredRow] = []
        current = state.get("current_item")
        next_order = state.get("next_order", 1)

        for raw_row in rows[header_idx + 1:]:
            values = [str(c or "").strip() for c in raw_row]
            if max(tt_col, label_col, spec_col) >= len(values):
                continue

            index_raw = self._clean_inline(values[tt_col])
            label_raw = self._clean_inline(values[label_col])

            if self._is_index(index_raw):
                if current is not None:
                    items.append(self._build_spec_row(current, next_order))
                    next_order += 1
                spec_lines = self._extract_spec_lines(values, spec_col, tt_col, label_col)
                current = {
                    "index": index_raw,
                    "label": label_raw or self._derive_label_from_spec_lines(spec_lines),
                    "spec_lines": list(spec_lines),
                }
            elif current is not None:
                # Continuation row — thêm spec, cập nhật label nếu chưa có
                if label_raw and not current["label"]:
                    current["label"] = label_raw
                current["spec_lines"].extend(
                    self._extract_spec_lines(values, spec_col, tt_col, label_col)
                )

        state["current_item"] = current
        state["next_order"] = next_order
        return items

    def _parse_boq_table(
        self, rows: list[list[str]], col_map: dict[str, int], state: dict
    ) -> list[StructuredRow]:
        tt_col = col_map["tt"]
        label_col = col_map["label"]
        header_idx = col_map["header_idx"]

        items: list[StructuredRow] = []
        next_order = state.get("next_order", 1)

        for raw_row in rows[header_idx + 1:]:
            values = [str(c or "").strip() for c in raw_row]
            if max(tt_col, label_col) >= len(values):
                continue
            index_raw = self._clean_inline(values[tt_col])
            label_raw = self._clean_inline(values[label_col])
            if not self._is_index(index_raw) or not label_raw:
                continue
            items.append(
                StructuredRow(
                    row_type="boq_item",
                    index=str(next_order),
                    label=label_raw,
                    spec_lines=(),
                    metadata={"table_kind": "boq"},
                )
            )
            next_order += 1
            
        state["next_order"] = next_order
        return items

    def _extract_spec_lines(
        self,
        values: list[str],
        spec_col: int,
        tt_col: int,
        label_col: int,
    ) -> list[str]:
        """Lấy tất cả cột spec và split theo newline trong cell."""
        seen: set[str] = set()
        result: list[str] = []
        for col_idx, raw_cell in enumerate(values):
            if col_idx in {tt_col, label_col} or col_idx < spec_col:
                continue
            if not raw_cell:
                continue
            norm_label = self._normalize(values[label_col]).lower() if label_col < len(values) else ""
            for line in self._split_cell_lines(raw_cell):
                cleaned = line.strip(" -|")
                if not cleaned:
                    continue
                norm = self._normalize(cleaned).lower()
                if norm == norm_label or norm in {"yeu cau ky thuat", "thong so ky thuat"}:
                    continue
                if norm in seen:
                    continue
                seen.add(norm)
                result.append(cleaned)
        return result

    # ------------------------------------------------------------------
    # Plain text fallback
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_page_paragraphs(reader, page_idx: int) -> list[StructuredRow]:
        """Lấy các đoạn văn từ một trang cụ thể."""
        try:
            if page_idx < 1 or page_idx > len(reader.pages):
                return []
            page = reader.pages[page_idx - 1]
            rows: list[StructuredRow] = []
            for line in (page.extract_text() or "").splitlines():
                stripped = re.sub(r"\s+", " ", line).strip()
                # Tăng giới hạn lên 400 để tránh bỏ lỡ các thông số kỹ thuật dài không nằm trong bảng
                if stripped and len(stripped) <= 400:
                    rows.append(StructuredRow(row_type="paragraph", text=stripped))
            return rows
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_spec_row(current: dict, order: int) -> StructuredRow:
        label = str(current.get("label") or "").strip()
        index = str(current.get("index") or order)
        return StructuredRow(
            row_type="device_item",
            index=index,
            label=label,
            spec_lines=tuple(dict.fromkeys(current.get("spec_lines", []))),
            metadata={"table_kind": "technical_spec"},
        )

    @staticmethod
    def _split_cell_lines(cell: str) -> list[str]:
        """Split cell theo newline; collapse multi-space; merge word-wrap fragments.

        Camelot word-wraps text trong cell theo chiều rộng cột, nên một bullet
        point có thể bị tách thành nhiều dòng không có dấu '-' ở đầu. Logic:
        - Dòng bắt đầu bằng '-' hoặc số thứ tự → bullet mới
        - Dòng khác → nối tiếp vào bullet trước (word-wrap fragment)
        """
        raw_lines: list[str] = []
        for raw_line in str(cell or "").splitlines():
            cleaned = re.sub(r"[ \t]+", " ", raw_line).strip()
            if cleaned:
                raw_lines.append(cleaned)

        if not raw_lines:
            return []

        merged: list[str] = []
        for line in raw_lines:
            is_bullet = bool(re.match(r"^[-–•]|^\d{1,2}[.)]\s", line))
            if is_bullet or not merged:
                merged.append(line)
            else:
                # word-wrap: nối vào dòng trước, thêm space nếu cần
                prev = merged[-1]
                sep = "" if prev.endswith("-") else " "
                merged[-1] = prev + sep + line
        return merged

    @staticmethod
    def _clean_inline(value: str) -> str:
        """Collapse tất cả whitespace (kể cả newline) thành dấu cách đơn."""
        return re.sub(r"\s+", " ", str(value or "").replace("\n", " ")).strip()

    @staticmethod
    def _is_index(value: str) -> bool:
        return bool(re.fullmatch(r"\d{1,2}(?:\.\d{1,2}){0,2}", str(value or "").strip()))

    @staticmethod
    def _derive_label_from_spec_lines(spec_lines: list[str]) -> str:
        if not spec_lines:
            return ""
        first = spec_lines[0].strip(" -|")
        before_colon = first.split(":", 1)[0].strip()
        if before_colon and len(before_colon.split()) <= 6:
            return before_colon
        return " ".join(first.split()[:6]).strip()

    @staticmethod
    def _normalize(value: str) -> str:
        collapsed = " ".join(str(value or "").split())
        decomposed = unicodedata.normalize("NFKD", collapsed)
        return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
