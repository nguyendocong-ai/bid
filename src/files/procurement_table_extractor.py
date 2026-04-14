from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata


HEADER_REQUIRED_TERMS = (
    "tt",
    "ten hang hoa dich vu",
    "yeu cau ky thuat",
)
INDEX_PATTERN = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,2}$")


@dataclass(frozen=True)
class ProcurementTableItem:
    index: str
    label: str
    spec_lines: tuple[str, ...]

    def to_text_block(self) -> str:
        lines = [f"{self.index} {self.label}".strip()]
        seen: set[str] = set()
        for line in self.spec_lines:
            cleaned = ProcurementTablePdfExtractor._clean_text(line)
            if not cleaned:
                continue
            normalized = ProcurementTablePdfExtractor._normalize_for_match(cleaned)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            lines.append(cleaned if cleaned.startswith("-") else f"- {cleaned}")
        return "\n".join(lines).strip()


class ProcurementTablePdfExtractor:
    def __init__(
        self,
        logger,
        *,
        row_tolerance: float = 3.0,
        word_x_tolerance: float = 2.0,
        word_y_tolerance: float = 3.0,
        min_item_count: int = 3,
    ) -> None:
        self._logger = logger
        self._row_tolerance = float(row_tolerance)
        self._word_x_tolerance = float(word_x_tolerance)
        self._word_y_tolerance = float(word_y_tolerance)
        self._min_item_count = max(1, int(min_item_count))

    def extract_text(self, file_path: Path) -> str:
        try:
            import pdfplumber
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("pdfplumber is not installed") from exc

        # Thử find_tables() trước — xử lý đúng merged cells.
        table_result = self._extract_via_find_tables(file_path)
        if table_result:
            return table_result

        # Fallback: word clustering cũ.
        items: list[ProcurementTableItem] = []
        current_item: dict[str, object] | None = None
        last_boundaries: tuple[float, float] | None = None
        recognized_page_count = 0

        with pdfplumber.open(str(file_path)) as document:
            for page_number, page in enumerate(getattr(document, "pages", []), start=1):
                rows, boundaries, has_header = self._extract_page_rows(
                    page,
                    fallback_boundaries=last_boundaries,
                )
                if boundaries is not None:
                    last_boundaries = boundaries
                if not rows:
                    continue
                if has_header:
                    recognized_page_count += 1
                current_item = self._consume_rows(rows=rows, items=items, current_item=current_item)

        if current_item is not None and str(current_item.get("label") or "").strip():
            items.append(self._build_item(current_item))

        if len(items) < self._min_item_count:
            return ""

        exported = "\n\n".join(item.to_text_block() for item in items if item.label.strip()).strip()
        if exported and hasattr(self._logger, "info"):
            self._logger.info(
                "procurement_table_pdf_extraction_finished",
                extra={
                    "event": "procurement_table_pdf_extraction_finished",
                    "file_path": str(file_path),
                    "item_count": len(items),
                    "recognized_page_count": recognized_page_count,
                    "text_length": len(exported),
                },
            )
        return exported

    def _extract_via_find_tables(self, file_path: Path) -> str:
        """Trích xuất bảng procurement bằng pdfplumber find_tables() — đúng merged cells."""
        import pdfplumber

        items: list[ProcurementTableItem] = []
        current_item: dict[str, object] | None = None

        with pdfplumber.open(str(file_path)) as document:
            for page in getattr(document, "pages", []):
                if not hasattr(page, "find_tables"):
                    return ""
                tables = page.find_tables()
                for table in tables:
                    raw_rows = table.extract()
                    if not raw_rows:
                        continue
                    col_map = self._detect_column_map(raw_rows)
                    if col_map is None:
                        continue
                    for raw_row in raw_rows:
                        parsed = self._parse_table_row(raw_row, col_map)
                        if parsed is None:
                            continue
                        index, label, spec = parsed
                        if self._is_item_index(index):
                            if current_item is not None and str(current_item.get("label") or "").strip():
                                items.append(self._build_item(current_item))
                            current_item = {
                                "index": index,
                                "label": label or self._derive_label_from_spec(spec),
                                "spec_lines": [],
                            }
                            if spec:
                                for line in self._rejoin_wrapped_lines(spec):
                                    self._append_spec_line(current_item, line)
                        elif current_item is not None and spec:
                            for line in self._rejoin_wrapped_lines(spec):
                                self._append_spec_line(current_item, line)
                            if label and not str(current_item.get("label") or "").strip():
                                current_item["label"] = self._clean_text(label)

        if current_item is not None and str(current_item.get("label") or "").strip():
            items.append(self._build_item(current_item))

        if len(items) < self._min_item_count:
            return ""

        exported = "\n\n".join(item.to_text_block() for item in items if item.label.strip()).strip()
        if exported and hasattr(self._logger, "info"):
            self._logger.info(
                "procurement_table_pdf_extraction_finished",
                extra={
                    "event": "procurement_table_pdf_extraction_finished",
                    "file_path": str(file_path),
                    "item_count": len(items),
                    "text_length": len(exported),
                    "method": "find_tables",
                },
            )
        return exported

    @classmethod
    def _detect_column_map(cls, rows: list[list[str | None]]) -> dict[str, int] | None:
        """Tìm vị trí cột TT, label, spec từ header + data rows.

        Header cells thường bị dịch vì merged columns, nên sau khi nhận diện
        header ta dùng data rows thực tế để xác nhận vị trí cột chính xác.
        """
        has_header = False
        for row in rows:
            joined = " ".join(str(cell or "") for cell in row)
            normalized = cls._normalize_for_match(joined)
            if all(term in normalized for term in HEADER_REQUIRED_TERMS):
                has_header = True
                break
        if not has_header:
            return None

        # Tìm cột TT và label từ data rows (rows có index number).
        tt_col: int | None = None
        label_col: int | None = None
        spec_col: int | None = None
        for row in rows:
            for col_idx, cell in enumerate(row):
                cell_text = str(cell or "").strip()
                if not cell_text:
                    continue
                if INDEX_PATTERN.match(cell_text) and tt_col is None:
                    tt_col = col_idx
                    break
            if tt_col is not None:
                # Tìm label: cell đầu tiên sau TT có text không phải số.
                for col_idx in range(tt_col + 1, len(row)):
                    cell_text = str(row[col_idx] or "").strip()
                    if cell_text and not INDEX_PATTERN.match(cell_text):
                        label_col = col_idx
                        break
                break

        if tt_col is None:
            return None

        # Spec luôn là cell cuối cùng có content.
        ncols = max(len(row) for row in rows) if rows else 0
        spec_col = ncols - 1 if ncols > 0 else None

        if spec_col is None or spec_col <= (label_col or tt_col):
            return None
        if label_col is None:
            label_col = tt_col + 1 if tt_col + 1 < spec_col else tt_col

        return {"tt": tt_col, "label": label_col, "spec": spec_col}

    @classmethod
    def _parse_table_row(
        cls,
        raw_row: list[str | None],
        col_map: dict[str, int],
    ) -> tuple[str, str, str] | None:
        """Trích TT, label, spec từ một row theo col_map. Trả None nếu là header."""
        if not raw_row:
            return None

        def _cell(idx: int) -> str:
            if idx < 0 or idx >= len(raw_row):
                return ""
            return str(raw_row[idx] or "").strip()

        # Thu thập tt từ các cell trước label (có thể bị split do merged cols)
        tt_idx = col_map["tt"]
        label_idx = col_map["label"]
        spec_idx = col_map["spec"]

        tt_parts = [_cell(i) for i in range(tt_idx, label_idx)]
        tt = " ".join(part for part in tt_parts if part).strip()

        label = _cell(label_idx)
        # Label có thể trải qua nhiều cell giữa label_idx+1 .. spec_idx-1
        for i in range(label_idx + 1, spec_idx):
            extra = _cell(i)
            if extra and extra != label:
                label = f"{label} {extra}".strip()

        spec = _cell(spec_idx)

        # Skip header rows
        row_text = cls._normalize_for_match(f"{tt} {label} {spec}")
        if all(term in row_text for term in HEADER_REQUIRED_TERMS):
            return None

        # Normalize label: replace \n with space
        label = cls._clean_text(label.replace("\n", " "))

        return tt, label, spec

    def _extract_page_rows(
        self,
        page,
        *,
        fallback_boundaries: tuple[float, float] | None,
    ) -> tuple[list[dict[str, str]], tuple[float, float] | None, bool]:
        words = page.extract_words(
            x_tolerance=self._word_x_tolerance,
            y_tolerance=self._word_y_tolerance,
            keep_blank_chars=False,
            use_text_flow=False,
        )
        if not words:
            return [], fallback_boundaries, False

        clustered_rows = self._cluster_words_into_rows(words)
        header_position, boundaries = self._find_header_boundaries(clustered_rows)
        has_header = header_position is not None and boundaries is not None
        if has_header:
            rows_to_process = clustered_rows[(header_position or 0) + 1 :]
        elif fallback_boundaries is not None:
            boundaries = fallback_boundaries
            rows_to_process = [
                row
                for row in clustered_rows
                if row and float(row[0].get("top") or 0.0) >= 60.0
            ]
        else:
            return [], None, False

        extracted_rows: list[dict[str, str]] = []
        for row_words in rows_to_process:
            row = self._split_row_by_boundaries(row_words, boundaries)
            normalized_row = self._normalize_for_match(" ".join(value for value in row.values() if value))
            if not normalized_row:
                continue
            if all(term in normalized_row for term in HEADER_REQUIRED_TERMS):
                continue
            extracted_rows.append(row)
        return extracted_rows, boundaries, has_header

    def _consume_rows(
        self,
        *,
        rows: list[dict[str, str]],
        items: list[ProcurementTableItem],
        current_item: dict[str, object] | None,
    ) -> dict[str, object] | None:
        current = current_item
        for row in rows:
            index = str(row.get("index") or "").strip()
            label = str(row.get("label") or "").strip()
            spec = str(row.get("spec") or "").strip()

            if self._is_item_index(index):
                if current is not None and str(current.get("label") or "").strip():
                    items.append(self._build_item(current))
                current = {
                    "index": index,
                    "label": label or self._derive_label_from_spec(spec),
                    "spec_lines": [],
                }
                if spec:
                    self._append_spec_line(current, spec)
                continue

            if current is None:
                continue

            if label and spec:
                if not str(current.get("label") or "").strip():
                    current["label"] = label
                    self._append_spec_line(current, spec)
                    continue
                self._append_spec_line(current, f"{label} {spec}")
                continue

            if label and not spec:
                if not str(current.get("label") or "").strip():
                    current["label"] = label
                elif self._should_extend_label(current_label=str(current.get("label") or ""), addition=label):
                    current["label"] = self._clean_text(f"{current.get('label', '')} {label}")
                else:
                    self._append_spec_line(current, label)
                continue

            if spec:
                self._append_spec_line(current, spec)
        return current

    def _find_header_boundaries(
        self,
        rows: list[list[dict[str, object]]],
    ) -> tuple[int | None, tuple[float, float] | None]:
        for position, row_words in enumerate(rows):
            row_text = self._normalize_for_match(self._join_words(row_words))
            if not row_text:
                continue
            if not all(term in row_text for term in HEADER_REQUIRED_TERMS):
                continue

            tt_words = [word for word in row_words if self._normalize_for_match(str(word.get("text") or "")) == "tt"]
            spec_words = [
                word
                for word in row_words
                if self._normalize_for_match(str(word.get("text") or "")) in {"yeu", "cau", "ky", "thuat"}
            ]
            if not tt_words or not spec_words:
                continue

            tt_end = max(float(word.get("x1") or 0.0) for word in tt_words)
            spec_start = min(float(word.get("x0") or 0.0) for word in spec_words)
            label_words = [
                word
                for word in row_words
                if float(word.get("x0") or 0.0) > tt_end and float(word.get("x1") or 0.0) < spec_start
            ]
            if not label_words:
                continue

            label_start = min(float(word.get("x0") or 0.0) for word in label_words)
            label_end = max(float(word.get("x1") or 0.0) for word in label_words)
            index_boundary = (tt_end + label_start) / 2.0
            spec_gap = max(0.0, spec_start - label_end)
            label_boundary = label_end + min(18.0, max(8.0, spec_gap * 0.10))
            return position, (index_boundary, label_boundary)
        return None, None

    def _cluster_words_into_rows(self, words: list[dict[str, object]]) -> list[list[dict[str, object]]]:
        sorted_words = sorted(
            words,
            key=lambda word: (round(float(word.get("top") or 0.0), 2), float(word.get("x0") or 0.0)),
        )
        rows: list[list[dict[str, object]]] = []
        current_row: list[dict[str, object]] = []
        current_top: float | None = None
        for word in sorted_words:
            word_text = str(word.get("text") or "").strip()
            if not word_text:
                continue
            word_top = float(word.get("top") or 0.0)
            if current_top is None or abs(word_top - current_top) <= self._row_tolerance:
                current_row.append(word)
                if current_top is None:
                    current_top = word_top
                else:
                    current_top = (current_top + word_top) / 2.0
                continue
            rows.append(sorted(current_row, key=lambda item: float(item.get("x0") or 0.0)))
            current_row = [word]
            current_top = word_top
        if current_row:
            rows.append(sorted(current_row, key=lambda item: float(item.get("x0") or 0.0)))
        return rows

    def _split_row_by_boundaries(
        self,
        row_words: list[dict[str, object]],
        boundaries: tuple[float, float] | None,
    ) -> dict[str, str]:
        index_words: list[dict[str, object]] = []
        label_words: list[dict[str, object]] = []
        spec_words: list[dict[str, object]] = []

        index_boundary, label_boundary = boundaries or (0.0, 0.0)
        for word in row_words:
            x_center = (float(word.get("x0") or 0.0) + float(word.get("x1") or 0.0)) / 2.0
            if x_center < index_boundary:
                index_words.append(word)
            elif x_center < label_boundary:
                label_words.append(word)
            else:
                spec_words.append(word)

        return {
            "index": self._clean_text(self._join_words(index_words)),
            "label": self._clean_text(self._join_words(label_words)),
            "spec": self._clean_text(self._join_words(spec_words)),
        }

    def _build_item(self, payload: dict[str, object]) -> ProcurementTableItem:
        spec_lines = tuple(str(item) for item in payload.get("spec_lines") or [])
        return ProcurementTableItem(
            index=str(payload.get("index") or "").strip(),
            label=self._clean_text(str(payload.get("label") or "").strip()),
            spec_lines=spec_lines,
        )

    @staticmethod
    def _join_words(words: list[dict[str, object]]) -> str:
        text = " ".join(str(word.get("text") or "").strip() for word in words if str(word.get("text") or "").strip())
        text = re.sub(r"\s+([,.;:)\]])", r"\1", text)
        text = re.sub(r"([(\[])\s+", r"\1", text)
        text = re.sub(r"\s+([/%])", r"\1", text)
        text = re.sub(r"\s{2,}", " ", text)
        return text.strip()

    @staticmethod
    def _clean_text(value: str) -> str:
        cleaned = re.sub(r"\s+", " ", str(value or "")).strip(" -|")
        cleaned = cleaned.replace("Ổcứng", "Ổ cứng")
        cleaned = cleaned.replace("WOWOrchestra", "WOW Orchestra")
        return cleaned.strip()

    @staticmethod
    def _normalize_for_match(value: str) -> str:
        decomposed = unicodedata.normalize("NFD", str(value or ""))
        ascii_like = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
        ascii_like = ascii_like.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"[^a-z0-9]+", " ", ascii_like.lower()).strip()

    @staticmethod
    def _is_item_index(value: str) -> bool:
        return bool(INDEX_PATTERN.match(str(value or "").strip()))

    @staticmethod
    def _rejoin_wrapped_lines(cell_text: str) -> list[str]:
        """Nối các dòng tiếp nối (wrap do chiều rộng cột) vào dòng spec phía trước.

        Dòng bắt đầu bằng ``- `` hoặc ``+ `` được coi là spec line mới.
        Dòng khác được nối vào dòng trước đó bằng khoảng trắng.
        """
        raw_lines = cell_text.split("\n")
        merged: list[str] = []
        for raw in raw_lines:
            stripped = raw.strip()
            if not stripped:
                continue
            is_new_item = stripped.startswith("- ") or stripped.startswith("+ ") or re.match(r"^\d+[\.\)]\s", stripped)
            if is_new_item or not merged:
                merged.append(stripped)
            else:
                merged[-1] = merged[-1] + " " + stripped
        return merged

    @classmethod
    def _append_spec_line(cls, current: dict[str, object], value: str) -> None:
        cleaned = cls._clean_text(value)
        if not cleaned:
            return
        spec_lines = list(current.get("spec_lines") or [])
        if spec_lines and cls._normalize_for_match(spec_lines[-1]) == cls._normalize_for_match(cleaned):
            return
        spec_lines.append(cleaned)
        current["spec_lines"] = spec_lines

    @classmethod
    def _derive_label_from_spec(cls, spec: str) -> str:
        cleaned = cls._clean_text(spec)
        if not cleaned:
            return ""
        prefix = cleaned.split(":", 1)[0].strip()
        if prefix and len(prefix.split()) <= 8:
            return prefix
        return " ".join(cleaned.split()[:8]).strip()

    @classmethod
    def _should_extend_label(cls, *, current_label: str, addition: str) -> bool:
        normalized_current = cls._normalize_for_match(current_label)
        normalized_addition = cls._normalize_for_match(addition)
        if not normalized_addition:
            return False
        if len(normalized_addition.split()) > 5:
            return False
        if any(token in normalized_addition for token in ("bao hanh", "kich thuoc", "chat lieu", "cong suat")):
            return False
        return len(normalized_current.split()) <= 5
