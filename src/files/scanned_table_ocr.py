"""OCR helper for scanned PDFs that contain ruled technical-spec tables."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from src.files.structured_document import StructuredDocument, StructuredRow


@dataclass(frozen=True)
class OcrWord:
    left: int
    top: int
    width: int
    height: int
    text: str
    confidence: float


@dataclass
class OcrTableRow:
    index: str
    label: str
    spec: str
    page_number: int
    y1: int
    y2: int


@dataclass(frozen=True)
class ScannedTableOcrResult:
    text: str
    structured_document: StructuredDocument


class ScannedTableOcrExtractor:
    """Reconstruct simple ruled tables from OCR word coordinates."""

    def __init__(self, logger: Any | None = None) -> None:
        self._logger = logger

    def extract(self, images: Sequence[Any], pytesseract_module: Any) -> ScannedTableOcrResult | None:
        try:
            import cv2
            import numpy as np
        except ImportError:
            return None

        rows: list[OcrTableRow] = []
        for page_number, image in enumerate(images, start=1):
            grid = self._detect_table_grid(image=image, cv2=cv2, np=np)
            if grid is None:
                continue
            horizontal_lines, vertical_lines = grid
            page_words = self._ocr_words(image=image, pytesseract_module=pytesseract_module)
            if not page_words:
                continue
            rows.extend(
                self._extract_rows_from_page(
                    words=page_words,
                    horizontal_lines=horizontal_lines,
                    vertical_lines=vertical_lines,
                    page_number=page_number,
                )
            )

        merged_rows = self._merge_rows(rows)
        device_rows, ignored_rows = self._filter_main_equipment_rows(merged_rows)
        structured_rows = tuple(
            self._to_structured_row(row, fallback_index=position)
            for position, row in enumerate(device_rows, start=1)
            if row.label and row.spec
        )
        if not structured_rows:
            return None

        document = StructuredDocument(
            source_format="pdf",
            archetype="ocr_technical_spec_table",
            rows=structured_rows,
            metadata={
                "ocr_backend": "tesseract_table_grid",
                "row_count": len(structured_rows),
                "raw_row_count": len(merged_rows),
                "ignored_auxiliary_row_count": len(ignored_rows),
                "ignored_auxiliary_indexes": [row.index for row in ignored_rows if row.index],
            },
        )
        text = document.to_text().strip()
        if len(text) < 500:
            return None
        return ScannedTableOcrResult(text=text, structured_document=document)

    @staticmethod
    def _detect_table_grid(*, image: Any, cv2: Any, np: Any) -> tuple[list[int], list[int]] | None:
        rgb_image = np.array(image)
        if rgb_image.ndim < 2:
            return None
        gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY) if rgb_image.ndim == 3 else rgb_image
        _, threshold = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

        height, width = threshold.shape[:2]
        horizontal_kernel_width = max(50, width // 26)
        vertical_kernel_height = max(50, height // 36)
        horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (horizontal_kernel_width, 1))
        vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, vertical_kernel_height))
        horizontal = cv2.morphologyEx(threshold, cv2.MORPH_OPEN, horizontal_kernel, iterations=1)
        vertical = cv2.morphologyEx(threshold, cv2.MORPH_OPEN, vertical_kernel, iterations=1)

        horizontal_counts = horizontal.sum(axis=1) / 255
        vertical_counts = vertical.sum(axis=0) / 255
        horizontal_positions = [index for index, value in enumerate(horizontal_counts) if value > width * 0.22]
        vertical_positions = [index for index, value in enumerate(vertical_counts) if value > height * 0.16]
        horizontal_lines = [position for position, _ in ScannedTableOcrExtractor._group_positions(horizontal_positions)]
        vertical_lines = [position for position, _ in ScannedTableOcrExtractor._group_positions(vertical_positions)]

        if len(horizontal_lines) < 2 or len(vertical_lines) < 4:
            return None
        return horizontal_lines, vertical_lines[:4]

    @staticmethod
    def _group_positions(positions: Iterable[int], *, gap: int = 3) -> list[tuple[int, int]]:
        groups: list[list[int]] = []
        for position in positions:
            if not groups or position - groups[-1][1] > gap:
                groups.append([position, position])
            else:
                groups[-1][1] = position
        return [((start + end) // 2, end - start + 1) for start, end in groups]

    @staticmethod
    def _ocr_words(*, image: Any, pytesseract_module: Any) -> list[OcrWord]:
        # Tối ưu ảnh đầu vào bằng OpenCV trước khi OCR
        processed_image = image
        try:
            import cv2
            import numpy as np
            from PIL import Image
            rgb_image = np.array(image)
            if rgb_image.ndim >= 2:
                gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY) if rgb_image.ndim == 3 else rgb_image
                # Dùng Otsu Thresholding để khử nhiễu nền và làm rõ nét chữ
                _, binarized = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                processed_image = Image.fromarray(binarized)
        except Exception:
            pass

        data = pytesseract_module.image_to_data(
            processed_image,
            lang="vie+eng",
            config="--psm 6 -c preserve_interword_spaces=1",
            output_type=pytesseract_module.Output.DICT,
        )
        words: list[OcrWord] = []
        texts = data.get("text", [])
        for index, raw_text in enumerate(texts):
            text = str(raw_text or "").strip()
            if not text:
                continue
            confidence = ScannedTableOcrExtractor._coerce_confidence(data.get("conf", [])[index])
            if confidence < 15:
                continue
            words.append(
                OcrWord(
                    left=int(data.get("left", [])[index]),
                    top=int(data.get("top", [])[index]),
                    width=int(data.get("width", [])[index]),
                    height=int(data.get("height", [])[index]),
                    text=text,
                    confidence=confidence,
                )
            )
        return words

    @staticmethod
    def _coerce_confidence(value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return -1.0

    def _extract_rows_from_page(
        self,
        *,
        words: Sequence[OcrWord],
        horizontal_lines: Sequence[int],
        vertical_lines: Sequence[int],
        page_number: int,
    ) -> list[OcrTableRow]:
        left, stt_right, name_right, right = vertical_lines[:4]
        rows: list[OcrTableRow] = []
        for y1, y2 in zip(horizontal_lines, horizontal_lines[1:]):
            if y2 - y1 < 40:
                continue
            index_text = self._clean_index(self._cell_text(words, left, stt_right, y1, y2))
            label = self._clean_cell_text(self._cell_text(words, stt_right, name_right, y1, y2))
            spec = self._clean_cell_text(self._cell_text(words, name_right, right, y1, y2))
            combined = " ".join(part for part in (index_text, label, spec) if part).lower()
            if self._looks_like_header_row(combined):
                continue
            if not any((index_text, label, spec)):
                continue
            rows.append(OcrTableRow(index=index_text, label=label, spec=spec, page_number=page_number, y1=y1, y2=y2))
        return rows

    @staticmethod
    def _cell_text(words: Sequence[OcrWord], x1: int, x2: int, y1: int, y2: int) -> str:
        items = [
            word
            for word in words
            if x1 <= word.left + word.width / 2 <= x2 and y1 <= word.top + word.height / 2 <= y2
        ]
        if not items:
            return ""

        items.sort(key=lambda item: (item.top, item.left))
        lines: list[str] = []
        current_line: list[OcrWord] = []
        current_top: float | None = None
        for word in items:
            if current_top is None or abs(word.top - current_top) <= 18:
                current_line.append(word)
                current_top = float(word.top) if current_top is None else current_top * 0.7 + float(word.top) * 0.3
                continue
            lines.append(ScannedTableOcrExtractor._join_line(current_line))
            current_line = [word]
            current_top = float(word.top)
        if current_line:
            lines.append(ScannedTableOcrExtractor._join_line(current_line))
        return "\n".join(line for line in lines if line).strip()

    @staticmethod
    def _join_line(words: Sequence[OcrWord]) -> str:
        return " ".join(word.text for word in sorted(words, key=lambda item: item.left)).strip()

    @staticmethod
    def _clean_index(value: str) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        normalized = text.replace("I", "1").replace("l", "1")
        digit_match = re.search(r"\d{1,3}", normalized)
        if digit_match:
            return digit_match.group(0)
        if re.fullmatch(r"[\s|]{1,3}", text):
            return "1" * text.count("|")
        return ""

    @staticmethod
    def _clean_cell_text(value: str) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        # Khử các đường kẻ dọc do OCR nhận nhầm thành ký tự | hoặc ¡
        text = re.sub(r"[|¡_]", "", text)
        cleaned_lines = []
        for line in text.splitlines():
            cleaned_line = re.sub(r"\s+", " ", line).strip()
            if not cleaned_line:
                continue
            if re.fullmatch(r"[\\-]+", cleaned_line):
                continue
            cleaned_lines.append(cleaned_line)
        return "\n".join(cleaned_lines).strip()

    @staticmethod
    def _looks_like_header_row(value: str) -> bool:
        normalized = re.sub(r"\s+", " ", value or "").strip().lower()
        return bool(
            len(normalized) < 140
            and ("tt" in normalized or "stt" in normalized)
            and ("ten" in normalized or "tên" in normalized or "hang" in normalized or "hàng" in normalized)
            and ("thong" in normalized or "thông" in normalized)
        )

    def _merge_rows(self, rows: Sequence[OcrTableRow]) -> list[OcrTableRow]:
        merged: list[OcrTableRow] = []
        next_index = 1
        for row in rows:
            index = row.index
            label = row.label
            spec = row.spec
            if not index and merged and self._is_continuation_row(label=label, spec=spec):
                previous = merged[-1]
                previous.label = " ".join(part for part in (previous.label, label) if part).strip()
                previous.spec = "\n".join(part for part in (previous.spec, spec) if part).strip()
                continue
            if not index and label:
                index = str(next_index)
            if index:
                try:
                    next_index = max(next_index, int(index) + 1)
                except ValueError:
                    pass
            merged.append(
                OcrTableRow(
                    index=index,
                    label=label,
                    spec=spec,
                    page_number=row.page_number,
                    y1=row.y1,
                    y2=row.y2,
                )
            )
        return merged

    @staticmethod
    def _is_continuation_row(*, label: str, spec: str) -> bool:
        normalized_label = re.sub(r"\s+", " ", str(label or "").strip().lower())
        if not normalized_label:
            return True
        if normalized_label in {"ngoài trời", "ngoai troi"}:
            return True
        return len(spec or "") > 120 and not normalized_label

    def _filter_main_equipment_rows(self, rows: Sequence[OcrTableRow]) -> tuple[list[OcrTableRow], list[OcrTableRow]]:
        device_rows: list[OcrTableRow] = []
        ignored_rows: list[OcrTableRow] = []
        for row in rows:
            if self._should_keep_main_equipment_row(row):
                device_rows.append(row)
            else:
                ignored_rows.append(row)
        return device_rows, ignored_rows

    @classmethod
    def _should_keep_main_equipment_row(cls, row: OcrTableRow) -> bool:
        label_text = cls._normalize_for_keyword_match(row.label)
        spec_text = cls._normalize_for_keyword_match(row.spec)
        combined_text = " ".join(part for part in (label_text, spec_text) if part).strip()
        if not combined_text:
            return False
        if cls._contains_any(label_text, cls._DISPLAY_LABEL_KEYWORDS):
            return True
        if " tivi " in f" {label_text} " and cls._contains_any(combined_text, cls._DISPLAY_SPEC_KEYWORDS):
            return True
        if cls._has_auxiliary_signal(label_text, combined_text):
            return False
        if cls._contains_any(label_text, cls._MAIN_EQUIPMENT_LABEL_KEYWORDS):
            return True
        return cls._contains_any(combined_text, cls._MAIN_EQUIPMENT_STRONG_KEYWORDS)

    @staticmethod
    def _normalize_for_keyword_match(value: str) -> str:
        text = str(value or "").lower().replace("đ", "d")
        text = unicodedata.normalize("NFKD", text)
        text = "".join(char for char in text if not unicodedata.combining(char))
        text = re.sub(r"[^0-9a-z]+", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _contains_any(value: str, keywords: Sequence[str]) -> bool:
        padded = f" {value} "
        return any(f" {keyword} " in padded for keyword in keywords)

    @staticmethod
    def _has_auxiliary_signal(label_text: str, combined_text: str) -> bool:
        if ScannedTableOcrExtractor._contains_any(label_text, ScannedTableOcrExtractor._AUXILIARY_LABEL_KEYWORDS):
            return True
        if ScannedTableOcrExtractor._contains_any(combined_text, ScannedTableOcrExtractor._AUXILIARY_STRONG_KEYWORDS):
            return True
        return bool(
            ("tiep" in combined_text and "dia" in combined_text)
            or ("chong" in combined_text and "set" in combined_text)
            or ("cat" in combined_text and "set" in combined_text)
        )

    @staticmethod
    def _to_structured_row(row: OcrTableRow, *, fallback_index: int | None = None) -> StructuredRow:
        normalized_label = ScannedTableOcrExtractor._normalize_equipment_label(row.label, spec=row.spec)
        spec_lines = tuple(
            ScannedTableOcrExtractor._normalize_ocr_spec_line(line, device_label=normalized_label)
            for line in row.spec.splitlines()
            if line.strip()
        )
        return StructuredRow(
            row_type="device_item",
            index=str(fallback_index) if fallback_index is not None else (row.index or None),
            label=normalized_label,
            spec_lines=spec_lines,
            metadata={
                "source": "ocr_table",
                "page_number": row.page_number,
                "y1": row.y1,
                "y2": row.y2,
                "original_index": row.index,
                "original_label": row.label,
            },
        )

    @classmethod
    def _normalize_equipment_label(cls, label: str, *, spec: str = "") -> str:
        text = cls._clean_cell_text(label)
        text = re.sub(r"\bIp\b", "IP", text)
        text = re.sub(r"\bHdd\b", "HDD", text, flags=re.IGNORECASE)
        text = re.sub(r"\s+", " ", text).strip()
        normalized = cls._normalize_for_keyword_match(f"{text} {spec}")
        label_normalized = cls._normalize_for_keyword_match(text)

        if ("hdd" in normalized or "sata" in normalized or "wd hdd" in normalized) and not any(
            token in label_normalized for token in ("camera", "dau ghi", "switch", "man hinh", "tivi")
        ):
            return "Ổ cứng HDD"

        if "switch" in label_normalized and re.search(r"[§s]\s*(?:cong|cổng)\b", text, flags=re.IGNORECASE):
            text = re.sub(r"[§s]\s*(?=(?:cong|cổng)\b)", "8 ", text, flags=re.IGNORECASE)

        if "dau ghi" in label_normalized and ("camera ip" in normalized or "ip camera" in normalized):
            channel_match = re.search(r"\b(\d{1,3})\s*(?:kenh|kênh)\b", normalized)
            if channel_match:
                return f"Đầu ghi hình Camera IP {channel_match.group(1)} kênh"
            return "Đầu ghi hình Camera IP"

        return text

    @staticmethod
    def _normalize_ocr_spec_line(line: str, *, device_label: str = "") -> str:
        text = re.sub(r"\s+", " ", str(line or "").strip())
        if not text:
            return ""
        text = re.sub(r"\bIp\b", "IP", text)
        text = re.sub(r"\bHdd\b", "HDD", text, flags=re.IGNORECASE)
        text = re.sub(r"\bI(?=\s*,\s*\d|\s*\.\s*\d)", "1", text)
        text = re.sub(r"(?<=\d)I(?=\d)", "1", text)
        text = ScannedTableOcrExtractor._normalize_network_port_word(text)
        text = ScannedTableOcrExtractor._reconcile_switch_main_port_count_ocr(
            text,
            device_label=device_label,
        )
        return text

    @staticmethod
    def _normalize_network_port_word(text: str) -> str:
        def replace_port_word(match: re.Match[str]) -> str:
            return f"{match.group('count')}{match.group('sep')}cổng"

        normalized = re.sub(
            r"\b(?P<count>\d{1,3})(?P<sep>\s*[-–—]?\s*)(?:công|cong|céng|ceng)\b",
            replace_port_word,
            text,
            flags=re.IGNORECASE,
        )
        return re.sub(
            r"\b(?:công|cong|céng|ceng)\s+(?=(?:sfp|rj-?45|1000base|10g|poe)\b)",
            "cổng ",
            normalized,
            flags=re.IGNORECASE,
        )

    @classmethod
    def _reconcile_switch_main_port_count_ocr(cls, text: str, *, device_label: str) -> str:
        label_port_count = cls._extract_switch_label_port_count(device_label)
        if label_port_count is None or label_port_count > 12:
            return text

        normalized_line = cls._normalize_for_keyword_match(text)
        if not normalized_line.startswith(("trang bi ", "duoc trang bi ", "equipped ")):
            return text
        if not any(token in normalized_line for token in ("gbps", "gbit", "10g", "toc do", "hieu suat cao")):
            return text
        if any(
            token in normalized_line
            for token in ("poe", "uplink", "sfp", "combo", "mo rong", "console", "management", "quan ly")
        ):
            return text

        match = re.search(r"\b(?P<count>0?\d{1,2})(?P<sep>\s*[-–—]?\s*)cổng\b", text, flags=re.IGNORECASE)
        if not match:
            return text
        try:
            line_port_count = int(match.group("count"))
        except ValueError:
            return text
        if line_port_count == label_port_count:
            return text

        count_token = match.group("count")
        if not count_token.startswith("0"):
            return text
        replacement_count = f"{label_port_count:0{len(count_token)}d}"
        return f"{text[:match.start('count')]}{replacement_count}{text[match.end('count'):]}"

    @classmethod
    def _extract_switch_label_port_count(cls, device_label: str) -> int | None:
        normalized_label = cls._normalize_for_keyword_match(device_label)
        if "switch" not in normalized_label:
            return None
        match = re.search(r"\b(\d{1,2})\s*(?:cong|ports?)\b", normalized_label, flags=re.IGNORECASE)
        if not match:
            return None
        try:
            return int(match.group(1))
        except ValueError:
            return None

    _MAIN_EQUIPMENT_LABEL_KEYWORDS = (
        "camera",
        "dau ghi",
        "nvr",
        "hdd",
        "o cung",
        "switch",
        "poe",
        "man hinh",
        "tivi",
        "monitor",
    )
    _DISPLAY_LABEL_KEYWORDS = (
        "man hinh",
        "monitor",
    )
    _DISPLAY_SPEC_KEYWORDS = (
        "kich co man hinh",
        "do phan giai",
        "lcd",
        "led",
    )
    _MAIN_EQUIPMENT_STRONG_KEYWORDS = (
        "progressive scan cmos",
        "h 265",
        "ip67 ik10",
        "wd hdd",
        "sata",
        "7200rpm",
        "poe switch",
        "ieee 802 3af",
        "ieee 802 3at",
    )
    _AUXILIARY_LABEL_KEYWORDS = (
        "day",
        "cap",
        "ong",
        "tiep dia",
        "chong set",
        "cat set",
        "tuyen k set",
        "thiet bi cat set",
        "he thong tiep dia",
        "hop ky",
        "tu rack",
        "rack",
        "gia treo",
        "phu kien",
        "thanh nguon",
        "hdpe",
        "pvc",
        "hdmi",
    )
    _AUXILIARY_STRONG_KEYWORDS = (
        "coc dong",
        "day dan tiep dia",
        "thiet bi chong set",
        "thiet bi cat set",
        "lan truyen",
        "pvc",
        "hdpe",
        "cap hdmi",
        "gia treo",
        "thanh nguon",
    )
