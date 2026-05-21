"""Extract procurement-style PDF tables with the external `pdftotext -layout` tool."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import unicodedata

from src.files.poppler import find_poppler_binary
from src.files.structured_document import StructuredDocument, StructuredRow


ITEM_INDEX_PATTERN = re.compile(r"^\s*(?P<index>\d{1,2})\s+(?P<rest>.+?)\s*$")
UNIT_QUANTITY_PATTERN = re.compile(
    r"^(?P<label>.+?)\s{2,}(?P<unit>Mét|Met|Chiếc|Chiec|Bộ|Bo|Cái|Cai|Cuộn|Cuon|Bộ)\s+(?P<quantity>\d+[A-Za-z0-9./,-]*)\b(?P<note>.*)$",
    re.IGNORECASE,
)
TABLE_HEADER_PATTERN = re.compile(r"\bSTT\b.*\bDanh\s+Mục\b.*\bĐVT\b.*\bSL\b", re.IGNORECASE)
TABLE_STOP_PATTERN = re.compile(r"^\s*Ghi\s*chú\s*:", re.IGNORECASE)
BOQ_HEADER_PATTERN = re.compile(
    r"\bSTT\b.*\bTên\s+vật\s+tư\s+thiết\s+bị\b.*\bĐơn\s+vị\b.*\bKhối\s+lượng\b",
    re.IGNORECASE,
)
BOQ_ROW_PATTERN = re.compile(
    r"^\s*(?P<index>\d{1,2})\s+(?P<label>.+?)\s{2,}(?P<unit>[A-Za-zÀ-ỹ0-9./-]+)\s+(?P<quantity>\d+[A-Za-z0-9./,-]*)\s*$",
    re.IGNORECASE,
)
TECHNICAL_HEADER_PATTERN = re.compile(
    r"\bTT\b.*\bHạng\s+mục\s+yêu\s+cầu\b.*\bYêu\s+cầu\s+kỹ\s+thuật\b",
    re.IGNORECASE,
)
ROMAN_SECTION_PATTERN = re.compile(r"^\s*(?P<marker>[IVXLCDM]{1,6})\.?\s+(?P<rest>\S.*)$", re.IGNORECASE)
FIELD_ROW_PATTERN = re.compile(r"^\s*(?P<marker>[A-Z][\.\)]|\d{1,2}[\.\)]|[a-z][\.\)])\s+(?P<rest>\S.*)$")
TECHNICAL_STOP_PATTERN = re.compile(r"^(?:1\.3\.|Mục\s+2\.|Muc\s+2\.)", re.IGNORECASE)
TECHNICAL_IGNORED_FIELD_LABELS = {
    "hang san xuat",
    "xuat xu",
    "ma hieu",
}
TECHNICAL_IGNORED_FIELD_VALUES = {
    "nha thau chao",
}
TECHNICAL_SPEC_COLUMN_START = 60


@dataclass(frozen=True)
class _LayoutItem:
    index: str
    label: str
    unit: str | None
    quantity: str | None
    spec_lines: tuple[str, ...]
    note: str | None = None


@dataclass(frozen=True)
class _BoqItem:
    index: str
    label: str
    unit: str | None
    quantity: str | None
    section: str | None = None


@dataclass
class _TechnicalField:
    marker: str
    label: str
    spec_lines: list[str]


@dataclass
class _TechnicalSection:
    marker: str
    label: str
    spec_lines: list[str]
    subitems: list[_LayoutItem]


class PdfToTextLayoutExtractor:
    """Use poppler's layout-preserving text output to recover simple procurement rows.

    This fills a gap between plain pypdf text and heavier table libraries. It is not a
    full table engine; it targets common Vietnamese bidding tables whose row starts
    have `STT`, item label, unit, and quantity columns.
    """

    def __init__(self, logger=None, *, min_item_count: int = 3, timeout_seconds: float = 30.0) -> None:
        self._logger = logger
        self._min_item_count = max(1, int(min_item_count))
        self._timeout_seconds = max(1.0, float(timeout_seconds or 30.0))
        self.last_structured_document: StructuredDocument | None = None

    def extract_text(self, file_path: Path) -> str:
        document = self.extract_document(file_path)
        self.last_structured_document = document
        if len([row for row in document.rows if row.row_type == "device_item"]) < self._min_item_count:
            return ""
        return document.to_text()

    def extract_document(self, file_path: Path) -> StructuredDocument:
        text = self._run_pdftotext(file_path)
        document = self.extract_document_from_text(text)
        self.last_structured_document = document
        return document

    def extract_document_from_text(self, text: str) -> StructuredDocument:
        lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").splitlines()
        table_lines = self._slice_table_lines(lines)
        items = self._parse_table_lines(table_lines)
        if not items:
            document = self._extract_boq_technical_spec_document(lines)
            if document is not None:
                return document
        rows = tuple(
            StructuredRow(
                row_type="device_item",
                index=item.index,
                label=item.label,
                unit=item.unit,
                quantity=item.quantity,
                spec_lines=item.spec_lines,
                metadata={
                    "source": "pdftotext_layout",
                    "note": item.note,
                    "preserve_item_boundary": True,
                },
            )
            for item in items
        )
        return StructuredDocument(
            source_format="pdf",
            archetype="technical_spec_table",
            rows=rows,
            metadata={
                "extractor": "pdftotext_layout",
                "layout_profile": "stt_danh_muc",
                "item_count": len(rows),
            },
        )

    @classmethod
    def _extract_boq_technical_spec_document(cls, lines: list[str]) -> StructuredDocument | None:
        boq_items = cls._parse_boq_items(lines)
        technical_sections = cls._parse_technical_sections(lines)
        if not technical_sections:
            return None

        candidate_rows: list[StructuredRow] = []
        hardware_boq_items = [
            item
            for item in boq_items
            if cls._normalize_for_match(item.section) in {"vat tu thiet bi", ""}
        ]
        if hardware_boq_items:
            for item in hardware_boq_items:
                matched = cls._find_best_technical_item(item.label, technical_sections)
                if matched is None:
                    continue
                candidate_rows.append(
                    StructuredRow(
                        row_type="device_item",
                        index=item.index,
                        label=item.label,
                        unit=item.unit,
                        quantity=item.quantity,
                        spec_lines=matched.spec_lines,
                        metadata={
                            "source": "pdftotext_layout",
                            "layout_profile": "boq_technical_spec",
                            "technical_section": matched.label,
                            "preserve_item_boundary": True,
                        },
                    )
                )
        else:
            for position, section in enumerate(technical_sections, start=1):
                candidate_rows.append(
                    StructuredRow(
                        row_type="device_item",
                        index=str(position),
                        label=section.label,
                        spec_lines=tuple(section.spec_lines),
                        metadata={
                            "source": "pdftotext_layout",
                            "layout_profile": "technical_spec_only",
                            "technical_section": section.label,
                            "preserve_item_boundary": True,
                        },
                    )
                )

        if not candidate_rows:
            return None
        return StructuredDocument(
            source_format="pdf",
            archetype="technical_spec_table",
            rows=tuple(candidate_rows),
            metadata={
                "extractor": "pdftotext_layout",
                "layout_profile": "boq_technical_spec",
                "item_count": len(candidate_rows),
                "boq_item_count": len(boq_items),
                "technical_section_count": len(technical_sections),
            },
        )

    @classmethod
    def _parse_boq_items(cls, lines: list[str]) -> list[_BoqItem]:
        start_index: int | None = None
        for position, line in enumerate(lines):
            if BOQ_HEADER_PATTERN.search(cls._clean_text(line)):
                start_index = position + 1
                break
        if start_index is None:
            return []

        items: list[_BoqItem] = []
        current_section: str | None = None
        for raw_line in lines[start_index:]:
            cleaned = cls._clean_text(raw_line.replace("\f", " "))
            if not cleaned:
                continue
            if TECHNICAL_HEADER_PATTERN.search(cleaned) or cls._normalize_for_match(cleaned).startswith("thuc hien chia se"):
                break
            if cls._is_page_number_line(cleaned):
                continue

            section_match = ROMAN_SECTION_PATTERN.match(cleaned)
            if section_match is not None and BOQ_ROW_PATTERN.match(cleaned) is None:
                current_section = cls._clean_text(section_match.group("rest"))
                continue

            row_match = BOQ_ROW_PATTERN.match(raw_line.replace("\f", " "))
            if row_match is None:
                continue
            items.append(
                _BoqItem(
                    index=cls._clean_text(row_match.group("index")),
                    label=cls._clean_text(row_match.group("label")),
                    unit=cls._clean_text(row_match.group("unit")) or None,
                    quantity=cls._clean_text(row_match.group("quantity")) or None,
                    section=current_section,
                )
            )
        return items

    @classmethod
    def _parse_technical_sections(cls, lines: list[str]) -> list[_TechnicalSection]:
        start_index: int | None = None
        for position, line in enumerate(lines):
            if TECHNICAL_HEADER_PATTERN.search(cls._clean_text(line)):
                start_index = position + 1
                break
        if start_index is None:
            return []

        sections: list[_TechnicalSection] = []
        current_section: _TechnicalSection | None = None
        current_field: _TechnicalField | None = None
        current_section_label_continuable = False
        expected_section_number = 1

        def flush_field() -> None:
            nonlocal current_field
            if current_section is None or current_field is None:
                current_field = None
                return
            cls._append_field_to_section(current_section, current_field)
            current_field = None

        line_queue = list(lines[start_index:])
        while line_queue:
            raw_line = line_queue.pop(0)
            line = raw_line.replace("\f", " ")
            cleaned = cls._clean_text(line)
            if not cleaned:
                continue
            if cls._is_page_number_line(cleaned) or TECHNICAL_HEADER_PATTERN.search(cleaned):
                continue
            if TECHNICAL_STOP_PATTERN.match(cleaned):
                break

            # Handle lines starting with + or - as continuations immediately
            if cleaned.startswith(("+", "-")):
                if current_field is not None:
                    current_field.spec_lines.append(cleaned)
                elif current_section is not None:
                    current_section.spec_lines.append(cleaned)
                continue

            # Detect and handle multiple markers on the same line (e.g. "I. Item A   II. Item B" or "1. Item A   2. Item B")
            if "   " in line:
                # Use searching versions of the patterns
                mid_line_roman_pattern = re.compile(r"\s{3,}(?P<marker>[IVXLCDM]{1,6})\.?\s+(?P<rest>\S.*)", re.IGNORECASE)
                mid_line_field_pattern = re.compile(r"\s{3,}(?P<marker>[A-Z]|\d{1,2}|[a-z])\s+(?P<rest>\S.*)")
                
                match = mid_line_roman_pattern.search(line) or mid_line_field_pattern.search(line)
                if match:
                    first_part = line[:match.start()].rstrip()
                    second_part = match.group().strip()
                    if first_part:
                        line = first_part
                        cleaned = cls._clean_text(line)
                        line_queue.insert(0, second_part)
                    else:
                        line = second_part
                        cleaned = cls._clean_text(line)

            roman_match = ROMAN_SECTION_PATTERN.match(line)
            if roman_match is not None:
                marker = cls._clean_text(roman_match.group("marker")).upper()
                section_number = cls._roman_to_int(marker)
                if section_number == expected_section_number:
                    flush_field()
                    label, same_line_spec = cls._split_label_and_spec(roman_match.group("rest"))
                    current_section = _TechnicalSection(
                        marker=marker,
                        label=label,
                        spec_lines=[],
                        subitems=[],
                    )
                    sections.append(current_section)
                    current_section_label_continuable = bool(same_line_spec)
                    expected_section_number += 1
                    if same_line_spec:
                        current_section.spec_lines.append(same_line_spec)
                    continue

            if current_section is None:
                continue

            field_match = FIELD_ROW_PATTERN.match(line)
            if field_match is not None:
                marker = cls._clean_text(field_match.group("marker"))
                rest = field_match.group("rest")
                label, same_line_spec = cls._split_label_and_spec(rest)
                if cls._looks_like_field_marker(marker):
                    flush_field()
                    current_field = _TechnicalField(
                        marker=marker,
                        label=label,
                        spec_lines=[same_line_spec] if same_line_spec else [],
                    )
                    current_section_label_continuable = False
                    continue

            left, right = cls._split_technical_columns(line)
            if (
                current_field is None
                and current_section_label_continuable
                and cls._looks_like_label_continuation(left=left, right=right, raw_line=line)
            ):
                current_section.label = cls._clean_text(f"{current_section.label} {left}")
                if right:
                    current_section.spec_lines.append(right)
                continue

            if current_field is not None and cls._looks_like_label_continuation(left=left, right=right, raw_line=line):
                current_field.label = cls._clean_text(f"{current_field.label} {left}")
                if right:
                    current_field.spec_lines.append(right)
                continue

            current_section_label_continuable = False
            if current_field is None and left and right:
                cls._append_plain_field_to_section(current_section, label=left, value=right)
                continue

            spec_line = right if right and not left else cleaned
            if current_field is not None:
                current_field.spec_lines.append(spec_line)
            elif spec_line:
                current_section.spec_lines.append(spec_line)

        flush_field()
        return [
            section
            for section in sections
            if section.label and (section.spec_lines or section.subitems)
        ]

    @classmethod
    def _append_field_to_section(cls, section: _TechnicalSection, field: _TechnicalField) -> None:
        label = cls._clean_text(field.label)
        spec_lines = cls._normalize_spec_lines(field.spec_lines)
        if not label:
            return
        normalized_label = cls._normalize_for_match(label)
        normalized_values = {cls._normalize_for_match(line) for line in spec_lines}
        if normalized_label in TECHNICAL_IGNORED_FIELD_LABELS and normalized_values <= TECHNICAL_IGNORED_FIELD_VALUES:
            return

        item = _LayoutItem(
            index="",
            label=label,
            unit=None,
            quantity=None,
            spec_lines=tuple(cls._format_field_spec_lines(label=label, spec_lines=spec_lines)),
        )
        if cls._is_promoted_subitem(label):
            section.subitems.append(item)
            return
        section.spec_lines.extend(item.spec_lines)

    @classmethod
    def _append_plain_field_to_section(cls, section: _TechnicalSection, *, label: str, value: str) -> None:
        cleaned_label = cls._clean_text(label)
        cleaned_value = cls._clean_text(value)
        if not cleaned_label or not cleaned_value:
            return
        normalized_label = cls._normalize_for_match(cleaned_label)
        normalized_value = cls._normalize_for_match(cleaned_value)
        if normalized_label in TECHNICAL_IGNORED_FIELD_LABELS and normalized_value in TECHNICAL_IGNORED_FIELD_VALUES:
            return
        section.spec_lines.extend(
            cls._format_field_spec_lines(
                label=cleaned_label,
                spec_lines=[cleaned_value],
            )
        )

    @classmethod
    def _find_best_technical_item(
        cls,
        label: str,
        sections: list[_TechnicalSection],
    ) -> _LayoutItem | None:
        candidates: list[_LayoutItem] = []
        for section in sections:
            candidates.append(
                _LayoutItem(
                    index=section.marker,
                    label=section.label,
                    unit=None,
                    quantity=None,
                    spec_lines=tuple(cls._normalize_spec_lines(section.spec_lines)),
                )
            )
            candidates.extend(section.subitems)

        best: tuple[float, _LayoutItem] | None = None
        for candidate in candidates:
            score = cls._score_label_match(label, candidate.label)
            if score <= 0:
                continue
            if best is None or score > best[0]:
                best = (score, candidate)
        if best is None or best[0] < 0.45:
            return None
        return best[1]

    @classmethod
    def _score_label_match(cls, left: str, right: str) -> float:
        left_normalized = cls._normalize_for_match(left)
        right_normalized = cls._normalize_for_match(right)
        if not left_normalized or not right_normalized:
            return 0.0
        if left_normalized == right_normalized:
            return 2.0
        if left_normalized in right_normalized or right_normalized in left_normalized:
            return 1.6
        left_tokens = set(left_normalized.split())
        right_tokens = set(right_normalized.split())
        if not left_tokens or not right_tokens:
            return 0.0
        overlap = left_tokens & right_tokens
        if not overlap:
            return 0.0
        return len(overlap) / max(len(left_tokens), len(right_tokens))

    @classmethod
    def _split_label_and_spec(cls, value: str) -> tuple[str, str]:
        cleaned = str(value or "").rstrip()
        parts = re.split(r"\s{2,}", cleaned, maxsplit=1)
        label = cls._clean_text(parts[0] if parts else cleaned)
        spec = cls._clean_text(parts[1] if len(parts) > 1 else "")
        return label, spec

    @classmethod
    def _split_technical_columns(cls, line: str) -> tuple[str, str]:
        raw = str(line or "").rstrip()
        stripped = raw.strip()
        leading_spaces = len(raw) - len(raw.lstrip(" "))
        
        # Nếu dòng bắt đầu bằng + hoặc - thì ưu tiên coi là spec line.
        if stripped.startswith(("+", "-")):
            return "", cls._clean_text(raw)

        # Nếu dòng chỉ chứa số (ví dụ: số lượng 16, 160 bị nhảy dòng), 
        # ta coi đó là nội dung thông số thay vì nhãn thiết bị mới.
        if stripped.isdigit() and len(stripped) >= 1:
            return "", cls._clean_text(raw)

        if leading_spaces >= 20:
            return "", cls._clean_text(raw)
        separated = re.match(r"^\s*(?P<left>\S(?:.*?\S)?)\s{2,}(?P<right>\S.*)$", raw)
        if separated is not None:
            left = cls._clean_text(separated.group("left"))
            right = cls._clean_text(separated.group("right"))
            # Trust the split if the left part is within reason or there is a very wide gap
            if len(left) <= TECHNICAL_SPEC_COLUMN_START or "    " in raw: # 4 spaces
                return left, right
        
        if len(raw) <= TECHNICAL_SPEC_COLUMN_START:
            return cls._clean_text(raw), ""
        
        # If no clear gap was found, treat as a single column instead of blindly cutting.
        # This prevents splitting long labels into garbage columns.
        return cls._clean_text(raw), ""

    @classmethod
    def _looks_like_field_marker(cls, marker: str) -> bool:
        cleaned = cls._clean_text(marker)
        if re.fullmatch(r"\d{1,2}[\.\)]", cleaned):
            return True
        if re.fullmatch(r"[A-Za-z][\.\)]", cleaned):
            return True
        return False

    @classmethod
    def _looks_like_label_continuation(cls, *, left: str, right: str, raw_line: str) -> bool:
        if not left or not right:
            return False
        leading_spaces = len(str(raw_line or "")) - len(str(raw_line or "").lstrip(" "))
        if leading_spaces >= 20:
            return False
        normalized_left = cls._normalize_for_match(left)
        if not normalized_left or normalized_left in {"va", "hoac"}:
            return False
        if len(normalized_left.split()) > 4:
            return False
        if re.search(r"[:;,.]$", left):
            return False
        return True

    @classmethod
    def _format_field_spec_lines(cls, *, label: str, spec_lines: list[str]) -> list[str]:
        output: list[str] = []
        for line in spec_lines:
            cleaned = cls._clean_text(line)
            if not cleaned:
                continue
            if cleaned.startswith(("+", "-", "–")):
                output.append(f"{label}: {cleaned}".strip())
            elif ":" in cleaned[:40]:
                output.append(f"{label}: {cleaned}".strip())
            else:
                output.append(f"{label}: {cleaned}".strip())
        return cls._normalize_spec_lines(output)

    @classmethod
    def _is_promoted_subitem(cls, label: str) -> bool:
        normalized = cls._normalize_for_match(label)
        # Identify common accessories that should be treated as separate items
        return any(term in normalized for term in ("chuot", "ban phim", "mouse", "keyboard", "tai nghe", "headset"))

    @staticmethod
    def _roman_to_int(value: str | None) -> int | None:
        numerals = {
            "I": 1,
            "V": 5,
            "X": 10,
            "L": 50,
            "C": 100,
            "D": 500,
            "M": 1000,
        }
        total = 0
        previous = 0
        cleaned = str(value or "").strip().upper()
        if not cleaned:
            return None
        for char in reversed(cleaned):
            current = numerals.get(char)
            if current is None:
                return None
            if current < previous:
                total -= current
            else:
                total += current
                previous = current
        return total

    def _run_pdftotext(self, file_path: Path) -> str:
        try:
            completed = subprocess.run(
                [find_poppler_binary("pdftotext"), "-layout", str(file_path), "-"],
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=self._timeout_seconds,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("pdftotext is not installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("pdftotext timed out") from exc

        if completed.returncode != 0:
            stderr = (completed.stderr or "").strip()
            raise RuntimeError(stderr or f"pdftotext failed with exit code {completed.returncode}")
        return completed.stdout or ""

    @classmethod
    def _slice_table_lines(cls, lines: list[str]) -> list[str]:
        start_index: int | None = None
        for position, line in enumerate(lines):
            if TABLE_HEADER_PATTERN.search(cls._clean_text(line)):
                start_index = position + 1
                break
        if start_index is None:
            return []

        output: list[str] = []
        for line in lines[start_index:]:
            cleaned = cls._clean_text(line)
            if TABLE_STOP_PATTERN.match(cleaned):
                break
            output.append(line)
        return output

    @classmethod
    def _parse_table_lines(cls, lines: list[str]) -> list[_LayoutItem]:
        items: list[_LayoutItem] = []
        current: dict[str, object] | None = None
        expected_index = 1

        def flush_current() -> None:
            nonlocal current
            if current is None:
                return
            label = cls._clean_text(str(current.get("label") or ""))
            if not label:
                current = None
                return
            spec_lines = tuple(cls._normalize_spec_lines(list(current.get("spec_lines") or [])))
            items.append(
                _LayoutItem(
                    index=str(current.get("index") or ""),
                    label=label,
                    unit=cls._clean_text(str(current.get("unit") or "")) or None,
                    quantity=cls._clean_text(str(current.get("quantity") or "")) or None,
                    spec_lines=spec_lines,
                    note=cls._clean_text(str(current.get("note") or "")) or None,
                )
            )
            current = None

        for raw_line in lines:
            line = raw_line.replace("\f", " ")
            cleaned = cls._clean_text(line)
            if not cleaned or TABLE_HEADER_PATTERN.search(cleaned):
                continue
            if TABLE_STOP_PATTERN.match(cleaned):
                break

            indexed = ITEM_INDEX_PATTERN.match(line)
            if indexed is not None:
                index_value = int(indexed.group("index"))
                rest = indexed.group("rest")
                parsed_header = cls._parse_item_header(rest)
                if index_value == expected_index and parsed_header is not None:
                    flush_current()
                    current = cls._new_current_item(index_value, parsed_header)
                    expected_index = index_value + 1
                    continue
                if current is not None and index_value == int(current.get("index") or -1):
                    cls._append_spec_line(current, rest)
                    continue
                if index_value == expected_index and current is None:
                    current = {
                        "index": str(index_value),
                        "label": cls._derive_label_from_spec(rest),
                        "unit": "",
                        "quantity": "",
                        "note": "",
                        "spec_lines": [],
                    }
                    cls._append_spec_line(current, rest)
                    expected_index = index_value + 1
                    continue

            parsed_header = cls._parse_item_header(line)
            if parsed_header is not None and expected_index >= 1:
                flush_current()
                current = cls._new_current_item(expected_index, parsed_header)
                expected_index += 1
                continue

            if current is not None:
                cls._append_spec_line(current, cleaned)

        flush_current()
        return items

    @classmethod
    def _new_current_item(cls, index_value: int, header: dict[str, str]) -> dict[str, object]:
        spec_lines: list[str] = []
        initial_spec = cls._clean_text(header.get("initial_spec"))
        if initial_spec:
            spec_lines.append(initial_spec)
        return {
            "index": str(index_value),
            "label": cls._clean_text(header.get("label")),
            "unit": cls._clean_text(header.get("unit")),
            "quantity": cls._clean_text(header.get("quantity")),
            "note": cls._clean_text(header.get("note")),
            "spec_lines": spec_lines,
        }

    @classmethod
    def _parse_item_header(cls, value: str) -> dict[str, str] | None:
        cleaned = str(value or "").rstrip()
        match = UNIT_QUANTITY_PATTERN.match(cleaned)
        if match is None:
            return None

        label = cls._clean_text(match.group("label"))
        initial_spec = ""
        for marker in (" – ", " - "):
            if marker in label:
                label_part, spec_part = label.split(marker, 1)
                label = cls._clean_text(label_part)
                initial_spec = f"- {cls._clean_text(spec_part)}".strip()
                break
        if not label:
            return None
        return {
            "label": label,
            "unit": cls._clean_text(match.group("unit")),
            "quantity": cls._clean_text(match.group("quantity")),
            "note": cls._clean_text(match.group("note")),
            "initial_spec": initial_spec,
        }

    @classmethod
    def _append_spec_line(cls, current: dict[str, object], value: str) -> None:
        cleaned = cls._clean_text(value)
        if not cleaned:
            return
        spec_lines = current.setdefault("spec_lines", [])
        if isinstance(spec_lines, list):
            spec_lines.append(cleaned)

    @classmethod
    def _normalize_spec_lines(cls, lines: list[str]) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        for line in lines:
            cleaned = cls._clean_text(line)
            if not cleaned:
                continue
            normalized = cls._normalize_for_match(cleaned)
            if normalized in seen:
                continue
            seen.add(normalized)
            output.append(cleaned)
        return output

    @classmethod
    def _derive_label_from_spec(cls, value: str) -> str:
        cleaned = cls._clean_text(value)
        if not cleaned:
            return "Item"
        return cleaned[:80].strip()

    @staticmethod
    def _clean_text(value: str | None) -> str:
        text = unicodedata.normalize("NFKC", str(value or ""))
        text = text.replace("\u00a0", " ")
        text = re.sub(r"\s+", " ", text).strip()
        return text

    @classmethod
    def _is_page_number_line(cls, value: str | None) -> bool:
        cleaned = cls._clean_text(value)
        return bool(re.fullmatch(r"\d{2,4}", cleaned))

    @staticmethod
    def _normalize_for_match(value: str | None) -> str:
        text = PdfToTextLayoutExtractor._clean_text(value).lower()
        normalized = unicodedata.normalize("NFD", text)
        normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
        return re.sub(r"[^0-9a-z]+", " ", normalized).strip()
