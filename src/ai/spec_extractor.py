from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


LEGAL_NOISE_PATTERNS = [
    re.compile(r"^\s*can cu\b", re.IGNORECASE),
    re.compile(r"^\s*quyet dinh\b", re.IGNORECASE),
    re.compile(r"^\s*thong tu\b", re.IGNORECASE),
    re.compile(r"^\s*dieu\s+\d+", re.IGNORECASE),
]

TECH_SECTION_STRICT_START_PATTERN = re.compile(
    r"^\s*b[\.\)]\s*(yeu\s*cau|thong\s*so|dac\s*tinh)\s*ky\s*thuat\b",
    re.IGNORECASE,
)
TECH_SECTION_START_PATTERN = re.compile(
    r"(yeu\s*cau|thong\s*so|dac\s*tinh)\s*ky\s*thuat\b",
    re.IGNORECASE,
)
SECTION_HEADING_PATTERN = re.compile(r"^\s*[a-z]\s*[\.\)]\s+", re.IGNORECASE)
NON_TECH_SECTION_HEADING_PATTERN = re.compile(
    r"^\s*[a-z]\s*[\.\)]\s*(yeu\s*cau\s*chung|yeu\s*cau\s*khac|muc\s*tieu|pham\s*vi)\b",
    re.IGNORECASE,
)
NON_TECH_LINE_PATTERNS = [
    re.compile(r"^\s*\d+\.\s*(muc\s*tieu|pham\s*vi)\b", re.IGNORECASE),
    re.compile(r"^\s*thoi\s*gian\s*thuc\s*hien\b", re.IGNORECASE),
    re.compile(r"^\s*muc\s*tieu\s*cong\s*viec\b", re.IGNORECASE),
    re.compile(r"^\s*dich\s*vu\s*phai\b", re.IGNORECASE),
    re.compile(r"^\s*nha\s*thau\s*phai\b", re.IGNORECASE),
]

SPEC_SIGNAL_PATTERN = re.compile(
    r"(\d+(\.\d+)?\s?(mm|cm|m|kg|w|v|mp|fps|hz|ghz|gb|tb))|"
    r"(kich thuoc|trong luong|do phan giai|cong suat|dien ap|so luong|port)",
    re.IGNORECASE,
)
TABLE_ITEM_HEADER_PATTERN = re.compile(r"^\s*stt\s*\|", re.IGNORECASE)
TABLE_ITEM_ROW_PATTERN = re.compile(r"^\s*\d+\s*\|")
DEPLOYMENT_TABLE_HEADER_PATTERN = re.compile(r"\|\s*vi\s*tri\s*bo\s*tri[^|]*\|", re.IGNORECASE)
DEPLOYMENT_ROW_HINT_PATTERN = re.compile(
    r"^\s*(nha\s+[a-z0-9]|khoa|toa\s+nha)\b.*\|.*(khu\s*vuc|hanh\s*lang)",
    re.IGNORECASE,
)

PRODUCT_TYPE_RULES = [
    ("Camera", {"camera", "do phan giai", "fps", "ong kinh"}),
    ("Server", {"server", "cpu", "ram", "rack"}),
    ("Computer", {"desktop", "workstation", "mini pc", "thin client", "all-in-one", "all in one"}),
    ("Network switch", {"switch", "port", "uplink"}),
    ("Monitor", {"monitor", "inch", "display"}),
    ("Storage device", {"ssd", "hdd", "storage", "tb", "nvme"}),
    ("Cable", {"cable", "cat5", "cat6", "cat6a", "coaxial"}),
    ("Medical device", {"medical", "benh vien", "imaging", "x-ray"}),
    ("Electrical equipment", {"voltage", "cong suat", "dien", "aptomat"}),
]


@dataclass(frozen=True)
class SpecExtractionResult:
    product_type: str
    technical_spec_text: str


class TechnicalSpecExtractor:
    def extract(self, raw_text: str) -> SpecExtractionResult:
        lines = [line.strip() for line in (raw_text or "").splitlines() if line.strip()]
        filtered = [line for line in lines if not self._is_legal_noise(line)]
        technical_section = self._extract_explicit_technical_section(filtered)
        if technical_section:
            candidate_lines = technical_section
        else:
            item_section = self._extract_item_section(filtered)
            if item_section:
                candidate_lines = item_section
            else:
                candidate_lines = self._extract_signal_lines_with_context(filtered)
                if not candidate_lines:
                    candidate_lines = filtered[:15]

        candidate_lines = [line for line in candidate_lines if not self._is_non_tech_line(line)]
        deduped = self._dedupe_preserve_order(candidate_lines)
        technical_spec_text = "\n".join(deduped).strip()
        product_type = self._infer_product_type(technical_spec_text or raw_text)

        return SpecExtractionResult(
            product_type=product_type,
            technical_spec_text=technical_spec_text,
        )

    @staticmethod
    def _is_legal_noise(line: str) -> bool:
        lowered = TechnicalSpecExtractor._normalize_for_match(line)
        return any(pattern.search(lowered) for pattern in LEGAL_NOISE_PATTERNS)

    def _extract_explicit_technical_section(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        normalized_lines = [self._normalize_for_match(line) for line in lines]

        start_index = next(
            (
                idx
                for idx, normalized in enumerate(normalized_lines)
                if TECH_SECTION_STRICT_START_PATTERN.search(normalized)
            ),
            -1,
        )
        if start_index < 0:
            start_index = next(
                (
                    idx
                    for idx, normalized in enumerate(normalized_lines)
                    if TECH_SECTION_START_PATTERN.search(normalized) and "yeu cau chung" not in normalized
                ),
                -1,
            )
        if start_index < 0:
            return []

        output: list[str] = []
        for idx in range(start_index, len(lines)):
            normalized = normalized_lines[idx]
            if idx > start_index and DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized):
                break
            if idx > start_index and self._is_non_tech_section_heading(normalized):
                break
            if idx > start_index and SECTION_HEADING_PATTERN.search(normalized):
                if not TECH_SECTION_START_PATTERN.search(normalized):
                    break
            if self._is_deployment_row(lines[idx]):
                continue
            output.append(lines[idx])
        return output

    def _extract_item_section(self, lines: list[str]) -> list[str]:
        header_index = next(
            (
                idx
                for idx, line in enumerate(lines)
                if TABLE_ITEM_HEADER_PATTERN.search(self._normalize_for_match(line))
            ),
            -1,
        )
        if header_index < 0:
            return []

        start_index = -1
        for idx in range(header_index + 1, len(lines)):
            if TABLE_ITEM_ROW_PATTERN.search(self._normalize_for_match(lines[idx])):
                start_index = idx
                break
        if start_index < 0:
            return []

        end_index = len(lines)
        for idx in range(start_index, len(lines)):
            normalized_line = self._normalize_for_match(lines[idx])
            if DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized_line):
                end_index = idx
                break

        section: list[str] = []
        for line in lines[start_index:end_index]:
            if self._is_deployment_row(line):
                continue
            section.append(line)
        return section

    def _extract_signal_lines_with_context(self, lines: list[str]) -> list[str]:
        candidate_indices: set[int] = set()
        for idx, line in enumerate(lines):
            if SPEC_SIGNAL_PATTERN.search(self._normalize_for_match(line)):
                for context_idx in range(max(0, idx - 2), min(len(lines), idx + 3)):
                    candidate_indices.add(context_idx)

        if not candidate_indices:
            return []

        output: list[str] = []
        for idx in sorted(candidate_indices):
            line = lines[idx]
            if self._is_deployment_row(line):
                continue
            output.append(line)
        return output

    @staticmethod
    def _is_non_tech_section_heading(normalized_line: str) -> bool:
        return bool(NON_TECH_SECTION_HEADING_PATTERN.search(normalized_line))

    @staticmethod
    def _is_non_tech_line(line: str) -> bool:
        normalized = TechnicalSpecExtractor._normalize_for_match(line)
        if TechnicalSpecExtractor._is_non_tech_section_heading(normalized):
            return True
        return any(pattern.search(normalized) for pattern in NON_TECH_LINE_PATTERNS)

    @staticmethod
    def _is_deployment_row(line: str) -> bool:
        return bool(DEPLOYMENT_ROW_HINT_PATTERN.search(TechnicalSpecExtractor._normalize_for_match(line)))

    @staticmethod
    def _dedupe_preserve_order(items: list[str]) -> list[str]:
        seen: set[str] = set()
        output: list[str] = []
        for item in items:
            normalized = re.sub(r"\s+", " ", item.lower()).strip()
            if normalized in seen:
                continue
            seen.add(normalized)
            output.append(item)
        return output

    @staticmethod
    def _infer_product_type(text: str) -> str:
        lowered = TechnicalSpecExtractor._normalize_for_match(text)
        best_type = "Hardware equipment"
        best_score = 0
        for candidate, tokens in PRODUCT_TYPE_RULES:
            score = sum(1 for token in tokens if token in lowered)
            if score > best_score:
                best_type = candidate
                best_score = score
        return best_type

    @staticmethod
    def _normalize_for_match(text: str) -> str:
        if not text:
            return ""
        normalized = unicodedata.normalize("NFD", text)
        without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        collapsed = re.sub(r"\s+", " ", without_marks)
        return collapsed.strip().lower()
