from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

TECHNICAL_SPEC_EXTRACTOR_VERSION = 8


LEGAL_NOISE_PATTERNS = [
    re.compile(r"^\s*can cu\b", re.IGNORECASE),
    re.compile(r"^\s*quyet dinh\b", re.IGNORECASE),
    re.compile(r"^\s*thong tu\b", re.IGNORECASE),
    re.compile(r"^\s*dieu\s+\d+", re.IGNORECASE),
]

# Patterns to detect marketing/promotional text that should be filtered out
MARKETING_TEXT_PATTERNS = [
    re.compile(r"feeling\s+protected", re.IGNORECASE),
    re.compile(r"from\s+the\s+bios\s+to\s+the\s+browser", re.IGNORECASE),
    re.compile(r"security\s+suite", re.IGNORECASE),
    re.compile(r"wolf\s+security", re.IGNORECASE),
]

# Patterns to detect redundant/boilerplate tech specs (misplaced or duplicative)
REDUNDANT_SPEC_PATTERNS = [
    re.compile(r"^\s*\d+\s+GB\s+memory;\s*(memory\s+|discrete|storage)", re.IGNORECASE),
    re.compile(r"hp\s+z2\s+mini.*(?:i7|ryzen|xeon).*(?:windows|pro)", re.IGNORECASE),
]

TECH_SECTION_STRICT_START_PATTERN = re.compile(
    r"^\s*b[\.\)]\s*(yeu\s*cau|thong\s*so|dac\s*tinh)\s*ky\s*thuat\b",
    re.IGNORECASE,
)
TECH_SECTION_START_PATTERN = re.compile(
    r"(yeu\s*cau|thong\s*so|dac\s*tinh)\s*ky\s*thuat\b",
    re.IGNORECASE,
)
SPECIFIC_TECH_SECTION_START_PATTERN = re.compile(
    r"(yeu\s*cau\s*ky\s*thuat\s*(cu\s*the|chi\s*tiet|toi\s*thieu))\b",
    re.IGNORECASE,
)
SECTION_HEADING_PATTERN = re.compile(r"^\s*[a-z]\s*[\.\)]\s+", re.IGNORECASE)
SLASH_SECTION_HEADING_PATTERN = re.compile(r"^\s*[a-z]\s*/\s+\S", re.IGNORECASE)
ALPHANUMERIC_SECTION_HEADING_PATTERN = re.compile(r"^\s*[a-z]\.\d+(?:\s+\S.*)?$", re.IGNORECASE)
PLAIN_SECTION_HEADING_PATTERN = re.compile(r"^\s*[a-z]\s+he\s*thong\b", re.IGNORECASE)
NON_TECH_SECTION_HEADING_PATTERN = re.compile(
    r"^\s*[a-z]\s*[\.\)]\s*(yeu\s*cau\s*chung|yeu\s*cau\s*khac|muc\s*tieu|pham\s*vi|danh\s*gia|tong\s*ket|ket\s*luan|hien\s*trang|thuc\s*trang)\b",
    re.IGNORECASE,
)
NON_TECH_LINE_PATTERNS = [
    re.compile(r"^\s*\d+\.\s*(muc\s*tieu|pham\s*vi)\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s*(danh\s*gia|tong\s*ket|ket\s*luan|hien\s*trang|thuc\s*trang)\b", re.IGNORECASE),
    re.compile(r"^\s*thoi\s*gian\s*thuc\s*hien\b", re.IGNORECASE),
    re.compile(r"^\s*muc\s*tieu\s*cong\s*viec\b", re.IGNORECASE),
    re.compile(r"^\s*danh\s*gia\s*chung\b", re.IGNORECASE),
    re.compile(r"^\s*dich\s*vu\s*phai\b", re.IGNORECASE),
    re.compile(r"^\s*nha\s*thau\s*phai\b", re.IGNORECASE),
]
MATERIAL_SECTION_PATTERN = re.compile(
    r"(chi\s*phi|danh\s*muc|bang\s*ke).*(vat\s*tu|phu\s*tung|hang\s*hoa)|vat\s*tu\s*phu\s*tung",
    re.IGNORECASE,
)
SECTION_BREAK_PATTERN = re.compile(
    r"^\s*(?:\d+|[a-z])[\.\)]\s*(yeu\s*cau|thong\s*so|dac\s*tinh|muc\s*tieu|pham\s*vi|yeu\s*cau\s*chung|yeu\s*cau\s*khac|danh\s*gia|tong\s*ket|ket\s*luan|hien\s*trang|thuc\s*trang)\b",
    re.IGNORECASE,
)
NUMBERED_ITEM_LINE_PATTERN = re.compile(r"^\s*\d{1,3}\s*(?:[\.\)]\s+|\s+).+")
MODEL_HINT_PATTERN = re.compile(r"\b[a-z]{1,8}[-_ ]?\d[a-z0-9-]{2,}\b", re.IGNORECASE)

SPEC_SIGNAL_PATTERN = re.compile(
    r"(\d+(\.\d+)?\s?(mm|cm|m|kg|w|v|mp|fps|hz|ghz|gb|tb))|"
    r"(kich thuoc|trong luong|do phan giai|cong suat|dien ap|so luong|port)",
    re.IGNORECASE,
)
TABLE_ITEM_HEADER_PATTERN = re.compile(r"^\s*(?:stt|tt|hang\s*muc\s*so)\s*\|", re.IGNORECASE)
TABLE_ITEM_ROW_PATTERN = re.compile(r"^\s*\d+\s*\|")
TABLE_INDEX_GUIDE_ROW_PATTERN = re.compile(r"^\s*(?:[\dx=]+\s*\|\s*)+[\dx=]+\s*$", re.IGNORECASE)
NUMBERED_ITEM_HEADER_PATTERN = re.compile(r"^\s*(\d{1,2})\s+(.+?)\s*$")
PAGE_NUMBER_LINE_PATTERN = re.compile(r"^\s*\d{2,4}\s*$")
GENERIC_SECTION_HEADER_PATTERN = re.compile(r"^\s*muc\s+\d+\.", re.IGNORECASE)
NOTE_START_PATTERN = re.compile(r"^\s*ghi\s*chu\s*:?", re.IGNORECASE)
HEADER_CONTINUATION_SIGNAL_PATTERN = re.compile(
    r"(\b(chiec|cai|bo|tui|thung|met|cuon|soi|cuộn)\b|\bcat\d\b|\bd\d{1,3}\b|\b\d+\s*(mp|u|fo|awg)\b)",
    re.IGNORECASE,
)
MEASUREMENT_PREFIX_PATTERN = re.compile(
    r"^(mm|cm|m|km|inch|in|fps|hz|khz|mhz|ghz|gb|tb|mb|kb|w|kw|v|kv|a|ma|lux|kg|g|awg)\b",
    re.IGNORECASE,
)
DEPLOYMENT_TABLE_HEADER_PATTERN = re.compile(r"\|\s*vi\s*tri\s*bo\s*tri[^|]*\|", re.IGNORECASE)
DEPLOYMENT_ROW_HINT_PATTERN = re.compile(
    r"^\s*(nha\s+[a-z0-9]|khoa|toa\s+nha)\b.*\|.*(khu\s*vuc|hanh\s*lang)",
    re.IGNORECASE,
)
NON_HARDWARE_ITEM_TERMS = (
    "nhan cong",
    "cong kiem tra",
    "cong chay day",
    "thuc hien lap dat",
    "thi cong",
    "khac phuc he thong",
    "cau hinh",
    "tich hop",
    "phan mem",
    "dao tao",
    "ban giao",
    "bao tri",
    "vat tu phu",
    "goi vat tu phu",
)
NUMBERED_ITEM_COMPLIANCE_START_PATTERNS = (
    re.compile(r"^\s*-?\s*he\s*thong\s*quan\s*ly\b", re.IGNORECASE),
    re.compile(r"^\s*-?\s*duoc\s*cong\s*bo\s*hop\s*quy\b", re.IGNORECASE),
    re.compile(r"^\s*dap\s*ung\s*thong\s*tu\b", re.IGNORECASE),
    re.compile(r"^\s*-?\s*iso(?:/iec)?\s*(?:9001|14001|17025|27001|45001)\b", re.IGNORECASE),
)
NUMBERED_ITEM_BOILERPLATE_BREAK_PATTERNS = (
    re.compile(r"^\s*-\s*bat\s*ky\s*thuong\s*hieu\b", re.IGNORECASE),
    re.compile(r"^\s*-\s*trong\s*yeu\s*cau\s*ve\s*ky\s*thuat\b", re.IGNORECASE),
    re.compile(r"^\s*-\s*khi\s*lap\s*danh\s*sach\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\d+\.\s*cac\s*yeu\s*cau\s*khac\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s*ban\s*ve\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s*kiem\s*tra\s*va\s*thu\s*nghiem\b", re.IGNORECASE),
)
NUMBERED_ITEM_RESUME_FIELD_PATTERN = re.compile(r"^[a-z][a-z0-9 /()\"'.,+-]{0,60}:", re.IGNORECASE)
NUMBERED_ITEM_SIGNAL_TERMS = (
    "camera",
    "switch",
    "server",
    "may chu",
    "may tinh",
    "man hinh",
    "monitor",
    "dau ghi",
    "radar",
    "cham cong",
    "tu ky thuat",
    "tu rack",
    "rack",
    "odf",
    "cap mang",
    "cap quang",
    "day nhay quang",
    "module quang",
    "ong luon",
    "ong nhua luon",
    "aptomat",
    "o dien",
    "day dien",
    "vat tu phu",
    "khac phuc he thong",
    "cau hinh",
    "tich hop",
    "phan mem",
    "dao tao",
    "nhan cong",
)
NUMBERED_ITEM_HEADER_PRIORITY_TERMS = (
    "thiet bi",
    "camera",
    "dau ghi",
    "switch",
    "server",
    "may chu",
    "may tinh",
    "man hinh",
    "monitor",
    "radar",
    "odf",
    "cap quang",
    "cap mang",
    "module quang",
)
NUMBERED_ITEM_REPORT_PENALTY_TERMS = (
    "danh gia",
    "hien trang",
    "tinh trang",
    "tong ket",
    "ket luan",
    "dang nhap",
    "mat khau",
    "tai khoan",
    "camera an ninh",
)

PRODUCT_TYPE_RULES = [
    ("Biometric terminal", {"cham cong", "khuon mat", "van tay", "biometric", "attendance", "access control"}),
    ("Camera", {"camera", "do phan giai", "fps", "ong kinh"}),
    ("Server", {"server", "cpu", "ram", "rack"}),
    ("Computer", {"desktop", "workstation", "mini pc", "thin client", "all-in-one", "all in one"}),
    ("Network switch", {"switch", "port", "uplink"}),
    ("Monitor", {"monitor", "inch", "display"}),
    ("Storage device", {"ssd", "hdd", "storage", "tb", "nvme"}),
    ("Cable", {"cable", "cat5", "cat6", "cat6a", "coaxial", "single mode", "cap quang", "fo"}),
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
        
        # First pass: filter out obvious junk
        lines = [line for line in lines if not self._is_marketing_text(line)]
        lines = [line for line in lines if not self._is_redundant_spec(line)]
        
        filtered = [line for line in lines if not self._is_legal_noise(line)]
        technical_section = self._extract_explicit_technical_section(filtered)
        item_section = self._extract_item_section(filtered)
        material_item_section = self._extract_material_item_section(filtered)
        numbered_item_section = self._extract_numbered_item_section(filtered)
        best_item_section = self._select_best_item_section(item_section, material_item_section, numbered_item_section)
        if self._should_prefer_item_section(
            technical_section=technical_section,
            item_section=best_item_section,
        ):
            candidate_lines = best_item_section
        elif self._is_meaningful_section(technical_section):
            candidate_lines = technical_section
        elif best_item_section:
            candidate_lines = best_item_section
        else:
            candidate_lines = self._extract_signal_lines_with_context(filtered)
            if not candidate_lines:
                candidate_lines = filtered[:15]

        candidate_lines = self._merge_multiline_numbered_item_headers(candidate_lines)
        candidate_lines = self._filter_numbered_service_blocks(candidate_lines)
        candidate_lines = self._merge_wrapped_spec_lines(candidate_lines)
        candidate_lines = [line for line in candidate_lines if not self._is_page_number_line(line)]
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

        specific_start_index = next(
            (
                idx
                for idx in range(start_index + 1, len(lines))
                if SPECIFIC_TECH_SECTION_START_PATTERN.search(normalized_lines[idx])
            ),
            -1,
        )
        if specific_start_index >= 0:
            start_index = specific_start_index

        output: list[str] = []
        for idx in range(start_index, len(lines)):
            normalized = normalized_lines[idx]
            if idx > start_index and GENERIC_SECTION_HEADER_PATTERN.search(normalized):
                break
            if idx > start_index and NOTE_START_PATTERN.search(normalized):
                break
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
        candidates: list[tuple[int, list[str]]] = []
        for header_index, line in enumerate(lines):
            normalized_header = self._normalize_for_match(line)
            if not TABLE_ITEM_HEADER_PATTERN.search(normalized_header):
                continue

            start_index = -1
            for idx in range(header_index + 1, len(lines)):
                normalized_line = self._normalize_for_match(lines[idx])
                if TABLE_ITEM_HEADER_PATTERN.search(normalized_line):
                    break
                if TABLE_ITEM_ROW_PATTERN.search(normalized_line):
                    start_index = idx
                    break
            if start_index < 0:
                continue

            end_index = len(lines)
            for idx in range(start_index, len(lines)):
                normalized_line = self._normalize_for_match(lines[idx])
                if idx > start_index and TABLE_ITEM_HEADER_PATTERN.search(normalized_line):
                    end_index = idx
                    break
                if DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized_line):
                    end_index = idx
                    break
                if normalized_line == "tong cong":
                    end_index = idx
                    break

            section: list[str] = []
            for line in lines[start_index:end_index]:
                if self._is_deployment_row(line):
                    continue
                if self._is_table_index_guide_row(line):
                    continue
                section.append(line)
            if section:
                candidates.append((self._score_item_table_candidate(lines[header_index], section), section))

        if not candidates:
            return []
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def _extract_material_item_section(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        normalized_lines = [self._normalize_for_match(line) for line in lines]
        start_index = next(
            (
                idx
                for idx, normalized in enumerate(normalized_lines)
                if MATERIAL_SECTION_PATTERN.search(normalized)
            ),
            -1,
        )
        if start_index < 0:
            return []

        output: list[str] = []
        current_item_active = False
        for idx in range(start_index + 1, len(lines)):
            line = lines[idx]
            normalized = normalized_lines[idx]
            if current_item_active and SECTION_BREAK_PATTERN.search(normalized):
                break
            if self._looks_like_material_item_line(line):
                output.append(line)
                current_item_active = True
                continue
            if not current_item_active:
                continue
            if self._is_non_tech_line(line):
                continue
            if TABLE_ITEM_HEADER_PATTERN.search(normalized):
                break
            if DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized):
                break
            if SECTION_BREAK_PATTERN.search(normalized):
                break
            if SPEC_SIGNAL_PATTERN.search(normalized) or MODEL_HINT_PATTERN.search(normalized):
                output.append(line)
                continue
            if NUMBERED_ITEM_LINE_PATTERN.search(normalized):
                break
        return output

    def _extract_numbered_item_section(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        candidates: list[list[str]] = []
        idx = 0
        while idx < len(lines):
            parsed = self._parse_numbered_item_header(lines[idx], next_expected_index=None)
            if parsed is None:
                idx += 1
                continue

            current_index = parsed[0]
            header_count = 1
            section: list[str] = [lines[idx]]
            idx += 1

            while idx < len(lines):
                line = lines[idx]
                normalized = self._normalize_for_match(line)

                if header_count >= 2 and (
                    TABLE_ITEM_HEADER_PATTERN.search(normalized)
                    or DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized)
                    or SECTION_BREAK_PATTERN.search(normalized)
                ):
                    break

                parsed = self._parse_numbered_item_header(
                    line,
                    next_expected_index=current_index + 1,
                )
                if parsed is not None:
                    current_index = parsed[0]
                    header_count += 1
                    section.append(line)
                    idx += 1
                    continue

                unexpected_header = self._parse_numbered_item_header(
                    line,
                    next_expected_index=None,
                )
                if (
                    header_count >= 2
                    and unexpected_header is not None
                    and (unexpected_header[0] <= current_index or unexpected_header[0] > current_index + 3)
                ):
                    break
                if self._is_deployment_row(line) or self._is_non_tech_line(line):
                    idx += 1
                    continue

                section.append(line)
                idx += 1

            candidate_score = self._score_numbered_item_candidate(section)
            if header_count >= 2 and candidate_score > 0:
                candidates.append(section)

        if not candidates:
            return []
        candidates.sort(key=self._score_numbered_item_candidate, reverse=True)
        return candidates[0]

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

    def _filter_numbered_service_blocks(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        preamble: list[str] = []
        filtered_blocks: list[str] = []
        current_index: int | None = None
        current_label = ""
        current_lines: list[str] = []
        detected_headers = 0
        cleaned_any_block = False

        def flush_current() -> None:
            nonlocal current_index, current_label, current_lines, cleaned_any_block
            if current_index is None or not current_lines:
                return
            cleaned_block = self._clean_numbered_item_block(current_lines)
            if cleaned_block != current_lines:
                cleaned_any_block = True
            if not self._should_exclude_numbered_item_block(current_label):
                filtered_blocks.extend(cleaned_block)
            current_index = None
            current_label = ""
            current_lines = []

        for line in lines:
            parsed = self._parse_numbered_item_header(
                line,
                next_expected_index=None if current_index is None else current_index + 1,
            )
            if parsed is not None and current_index is not None:
                parsed_index = parsed[0]
                if parsed_index <= current_index or parsed_index > current_index + 3:
                    parsed = None
            if parsed is not None:
                detected_headers += 1
                flush_current()
                current_index, current_label = parsed
                current_lines = [line]
                continue
            if current_lines:
                current_lines.append(line)
            else:
                preamble.append(line)

        flush_current()
        if (detected_headers < 2 and not cleaned_any_block) or not filtered_blocks:
            return lines
        return filtered_blocks

    def _merge_multiline_numbered_item_headers(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        output: list[str] = []
        idx = 0
        while idx < len(lines):
            line = lines[idx]
            parsed = self._parse_numbered_item_header(line, next_expected_index=None)
            standalone_index = self._parse_standalone_numbered_index(line)
            if parsed is None and standalone_index is None:
                output.append(line)
                idx += 1
                continue

            merged_parts = [line.strip()]
            allow_descriptor_only = standalone_index is not None and parsed is None
            idx += 1
            while idx < len(lines):
                continuation = lines[idx]
                if not self._looks_like_numbered_item_header_continuation(
                    continuation,
                    allow_descriptor_only=allow_descriptor_only,
                ):
                    break
                merged_parts.append(continuation.strip())
                idx += 1

            merged_line = " ".join(part for part in merged_parts if part).strip()
            output.append(merged_line)

        return output

    def _merge_wrapped_spec_lines(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        merged: list[str] = []
        for line in lines:
            stripped = (line or "").strip()
            if not stripped:
                continue
            if not merged:
                merged.append(stripped)
                continue

            previous = merged[-1]
            if self._looks_like_wrapped_spec_continuation(previous, stripped):
                merged[-1] = self._merge_wrapped_spec_line(previous, stripped)
                continue

            merged.append(stripped)

        return merged

    def _is_meaningful_section(self, lines: list[str]) -> bool:
        if not lines:
            return False
        normalized_lines = [self._normalize_for_match(line) for line in lines if line.strip()]
        if not normalized_lines:
            return False
        if len(normalized_lines) == 1 and TECH_SECTION_START_PATTERN.search(normalized_lines[0]):
            return False
        if any(TABLE_ITEM_ROW_PATTERN.search(line) for line in normalized_lines):
            return True
        if any(self._looks_like_material_item_line(line) for line in lines):
            return True
        if any(SPEC_SIGNAL_PATTERN.search(line) for line in normalized_lines[1:]):
            return True
        return len(normalized_lines) > 1

    def _should_prefer_item_section(self, *, technical_section: list[str], item_section: list[str]) -> bool:
        if not item_section:
            return False
        item_score = self._score_section_specificity(item_section)
        if item_score <= 0:
            return False
        technical_score = self._score_section_specificity(technical_section)
        if not self._is_meaningful_section(technical_section):
            return True
        normalized_technical = [self._normalize_for_match(line) for line in technical_section]
        if item_score >= 12 and any(
            any(
                token in line
                for token in (
                    "cac yeu to",
                    "phuong phap tinh",
                    "ten cong viec",
                    "tong gia tri",
                    "chi phi vat tu",
                )
            )
            for line in normalized_technical
        ):
            return True
        return item_score > technical_score

    def _score_section_specificity(self, lines: list[str]) -> int:
        if not lines:
            return 0
        score = 0
        for line in lines:
            normalized = self._normalize_for_match(line)
            if TABLE_ITEM_ROW_PATTERN.search(normalized):
                score += 2
            if MODEL_HINT_PATTERN.search(normalized):
                score += 3
            if SPEC_SIGNAL_PATTERN.search(normalized):
                score += 1
            if any(
                token in normalized
                for token in (
                    "camera",
                    "cap quang",
                    "single mode",
                    "switch",
                    "server",
                    "monitor",
                    "odf",
                    "module quang",
                )
            ):
                score += 1
        return score

    def _score_numbered_item_candidate(self, section: list[str]) -> int:
        score = self._score_section_specificity(section)
        if not section:
            return score

        parsed_headers = [
            parsed
            for line in section
            if (parsed := self._parse_numbered_item_header(line, next_expected_index=None)) is not None
        ]
        if not parsed_headers:
            return score

        first_label = parsed_headers[0][1]
        normalized_first_label = self._normalize_for_match(first_label)
        if any(term in normalized_first_label for term in NUMBERED_ITEM_HEADER_PRIORITY_TERMS):
            score += 18
        if len(first_label.split()) > 12 or any(char in first_label for char in ",;"):
            score -= 45
        if normalized_first_label.startswith(("tong so", "ty le", "nha ", "phong ")):
            score -= 20

        header_bonus = sum(
            6
            for _, label in parsed_headers[:6]
            if any(term in self._normalize_for_match(label) for term in NUMBERED_ITEM_HEADER_PRIORITY_TERMS)
        )
        score += header_bonus

        report_hits = sum(
            1
            for line in section
            if any(term in self._normalize_for_match(line) for term in NUMBERED_ITEM_REPORT_PENALTY_TERMS)
        )
        score -= min(60, report_hits * 4)
        return score

    def _score_item_table_candidate(self, header_line: str, section: list[str]) -> int:
        normalized_header = self._normalize_for_match(header_line)
        score = self._score_section_specificity(section)
        if "ten vat tu" in normalized_header:
            score += 30
        if "ten hang hoa" in normalized_header or "hang hoa/dich vu" in normalized_header:
            score += 30
        if "quy cach" in normalized_header or "danh diem" in normalized_header:
            score += 20
        if "thong so ky thuat" in normalized_header or "tieu chuan" in normalized_header:
            score += 35
        if "nha san xuat" in normalized_header or "xuat xu" in normalized_header:
            score += 10
        if "ten cong viec" in normalized_header:
            score -= 30
        if "cac yeu to" in normalized_header or "phuong phap tinh" in normalized_header:
            score -= 40

        for line in section:
            normalized_line = self._normalize_for_match(line)
            if any(
                token in normalized_line
                for token in (
                    "tong gia tri",
                    "thue ggt",
                    "bang chu",
                    "chi phi",
                    "he so",
                    "phuong phap tinh",
                )
            ):
                score -= 3
        return score

    def _select_best_item_section(self, *sections: list[str]) -> list[str]:
        best_section: list[str] = []
        best_score = -1
        for section in sections:
            score = self._score_section_specificity(section)
            if score > best_score:
                best_section = section
                best_score = score
        return best_section

    @staticmethod
    def _is_table_index_guide_row(line: str) -> bool:
        normalized = TechnicalSpecExtractor._normalize_for_match(line)
        if not TABLE_INDEX_GUIDE_ROW_PATTERN.search(normalized):
            return False
        parts = [part.strip() for part in normalized.split("|") if part.strip()]
        if len(parts) < 3:
            return False
        return all(re.fullmatch(r"[\dx=]+", part) for part in parts)

    @staticmethod
    def _parse_numbered_item_header(line: str, *, next_expected_index: int | None = None) -> tuple[int, str] | None:
        pipe_match = TABLE_ITEM_ROW_PATTERN.match(line or "")
        if pipe_match is not None:
            parts = [part.strip() for part in (line or "").split("|")]
            if len(parts) >= 2:
                try:
                    index = int(parts[0].strip())
                except ValueError:
                    return None
                label = parts[1].strip()
                if TechnicalSpecExtractor._is_probable_numbered_item_label(
                    index,
                    label,
                    next_expected_index=next_expected_index,
                ):
                    return index, label
            return None

        text_match = NUMBERED_ITEM_HEADER_PATTERN.match(line or "")
        if text_match is None:
            return None
        index = int(text_match.group(1))
        label = re.sub(r"\s+", " ", text_match.group(2)).strip()
        if TechnicalSpecExtractor._is_probable_numbered_item_label(
            index,
            label,
            next_expected_index=next_expected_index,
        ):
            return index, label
        return None

    @staticmethod
    def _is_probable_numbered_item_label(index: int, label: str, *, next_expected_index: int | None = None) -> bool:
        if index <= 0 or index > 99:
            return False
        if next_expected_index is not None and index > next_expected_index + 3:
            return False
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*")
        if not cleaned or len(cleaned) < 3:
            return False
        if cleaned.lower().startswith(("mpbs", "gbps")):
            return False
        if MEASUREMENT_PREFIX_PATTERN.match(cleaned):
            return False
        normalized = TechnicalSpecExtractor._normalize_for_match(cleaned)
        if not re.search(r"[a-z]", normalized):
            return False
        if TECH_SECTION_START_PATTERN.search(normalized):
            return False
        if next_expected_index is None and index > 30 and not any(
            term in normalized for term in NUMBERED_ITEM_SIGNAL_TERMS
        ):
            return False
        return True

    @staticmethod
    def _should_exclude_numbered_item_block(label: str) -> bool:
        normalized = TechnicalSpecExtractor._normalize_for_match(label)
        if not normalized:
            return False
        return any(term in normalized for term in NON_HARDWARE_ITEM_TERMS)

    def _clean_numbered_item_block(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        embedded_technical_lines = self._extract_embedded_technical_subsection(lines)
        if embedded_technical_lines:
            lines = embedded_technical_lines

        cleaned: list[str] = [lines[0]]
        skipping_compliance = False

        for line in lines[1:]:
            normalized = self._normalize_for_match(line)
            if self._is_numbered_item_boilerplate_break_line(normalized):
                break

            if skipping_compliance:
                if self._is_numbered_item_resume_line(normalized):
                    skipping_compliance = False
                else:
                    continue

            if self._is_numbered_item_compliance_line(normalized):
                skipping_compliance = True
                continue

            cleaned.append(line)

        return cleaned

    def _extract_embedded_technical_subsection(self, lines: list[str]) -> list[str]:
        if len(lines) < 2:
            return []

        normalized_lines = [self._normalize_for_match(line) for line in lines]
        start_index = next(
            (
                idx
                for idx, normalized in enumerate(normalized_lines[1:], start=1)
                if TECH_SECTION_STRICT_START_PATTERN.search(normalized)
            ),
            -1,
        )
        if start_index < 0:
            return []

        output: list[str] = []
        header_identity = self._trim_pipe_row_to_item_identity(lines[0])
        if header_identity:
            output.append(header_identity)

        for idx in range(start_index, len(lines)):
            normalized = normalized_lines[idx]
            if idx > start_index and self._is_non_tech_section_heading(normalized):
                break
            if idx > start_index and SECTION_HEADING_PATTERN.search(normalized):
                if not TECH_SECTION_START_PATTERN.search(normalized):
                    break
            output.append(lines[idx])

        return output

    @staticmethod
    def _trim_pipe_row_to_item_identity(line: str) -> str:
        parts = [part.strip() for part in (line or "").split("|")]
        if len(parts) < 2:
            return line
        return " | ".join(part for part in parts[:2] if part).strip()

    @staticmethod
    def _is_numbered_item_compliance_line(normalized_line: str) -> bool:
        return any(pattern.search(normalized_line) for pattern in NUMBERED_ITEM_COMPLIANCE_START_PATTERNS)

    @staticmethod
    def _is_numbered_item_boilerplate_break_line(normalized_line: str) -> bool:
        return any(pattern.search(normalized_line) for pattern in NUMBERED_ITEM_BOILERPLATE_BREAK_PATTERNS)

    @staticmethod
    def _is_numbered_item_resume_line(normalized_line: str) -> bool:
        stripped = normalized_line.strip(" -+*")
        if not stripped:
            return False
        if stripped.startswith("bao hanh"):
            return True
        if TechnicalSpecExtractor._is_numbered_item_compliance_line(normalized_line):
            return False
        if TechnicalSpecExtractor._is_numbered_item_boilerplate_break_line(normalized_line):
            return False
        return bool(NUMBERED_ITEM_RESUME_FIELD_PATTERN.match(stripped))

    @staticmethod
    def _looks_like_material_item_line(line: str) -> bool:
        normalized = TechnicalSpecExtractor._normalize_for_match(line)
        if not NUMBERED_ITEM_LINE_PATTERN.search(normalized):
            return False
        if TECH_SECTION_START_PATTERN.search(normalized):
            return False
        if SECTION_BREAK_PATTERN.search(normalized):
            return False
        return bool(
            MODEL_HINT_PATTERN.search(normalized)
            or any(
                token in normalized
                for token in (
                    "camera",
                    "cap quang",
                    "single mode",
                    "switch",
                    "server",
                    "monitor",
                    "module quang",
                    "odf",
                    "vat tu",
                    "phu tung",
                )
            )
        )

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
    def _is_page_number_line(line: str) -> bool:
        return bool(PAGE_NUMBER_LINE_PATTERN.match(line or ""))

    @staticmethod
    def _parse_standalone_numbered_index(line: str) -> int | None:
        stripped = (line or "").strip()
        if not re.fullmatch(r"\d{1,2}", stripped):
            return None
        value = int(stripped)
        if value <= 0 or value > 99:
            return None
        return value

    @staticmethod
    def _looks_like_numbered_item_header_continuation(
        line: str,
        *,
        allow_descriptor_only: bool = False,
    ) -> bool:
        stripped = (line or "").strip()
        if not stripped:
            return False
        if stripped.startswith(("-", "+", "*", "•")):
            return False
        normalized = TechnicalSpecExtractor._normalize_for_match(stripped)
        if GENERIC_SECTION_HEADER_PATTERN.search(normalized):
            return False
        if NOTE_START_PATTERN.search(normalized):
            return False
        if DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized):
            return False
        if TechnicalSpecExtractor._is_non_tech_section_heading(normalized):
            return False
        if SECTION_HEADING_PATTERN.search(normalized):
            return False
        if TechnicalSpecExtractor._parse_numbered_item_header(stripped, next_expected_index=None) is not None:
            return False
        if TechnicalSpecExtractor._parse_standalone_numbered_index(stripped) is not None:
            return False
        if TABLE_ITEM_HEADER_PATTERN.search(normalized):
            return False
        if len(stripped) > 80 and ":" in stripped:
            return False
        if allow_descriptor_only:
            return True
        return bool(HEADER_CONTINUATION_SIGNAL_PATTERN.search(normalized))

    @staticmethod
    def _looks_like_wrapped_spec_continuation(previous_line: str, current_line: str) -> bool:
        previous = (previous_line or "").strip()
        current = (current_line or "").strip()
        if not previous or not current:
            return False
        if current.startswith(("-", "+", "*", "â€¢")):
            return False

        normalized_current = TechnicalSpecExtractor._normalize_for_match(current)
        normalized_previous = TechnicalSpecExtractor._normalize_for_match(previous)
        if not normalized_current:
            return False
        if TechnicalSpecExtractor._is_page_number_line(current):
            return False
        if GENERIC_SECTION_HEADER_PATTERN.search(normalized_current):
            return False
        if NOTE_START_PATTERN.search(normalized_current):
            return False
        if DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized_current):
            return False
        if TechnicalSpecExtractor._is_non_tech_section_heading(normalized_current):
            return False
        if SLASH_SECTION_HEADING_PATTERN.search(normalized_current):
            return False
        if ALPHANUMERIC_SECTION_HEADING_PATTERN.search(normalized_current):
            return False
        if PLAIN_SECTION_HEADING_PATTERN.search(normalized_current):
            return False
        if TechnicalSpecExtractor._parse_numbered_item_header(current, next_expected_index=None) is not None:
            return False
        if TechnicalSpecExtractor._parse_standalone_numbered_index(current) is not None:
            return False
        if TABLE_ITEM_HEADER_PATTERN.search(normalized_current):
            return False

        if current[:1].islower():
            return True
        if previous.endswith((",", ":", ";", "(", "/")):
            return True
        if re.search(r"\b\d+\s*$", previous):
            return True
        if len(current.split()) <= 10 and ":" not in current:
            return True
        return any(
            normalized_current.startswith(prefix)
            for prefix in (
                "awg",
                "cmos",
                "hdmi/vga",
                "usb type",
                "giay:",
                "byte)",
                "cong suat",
                "(lacp",
                "lacp",
                "adapter",
                "providing",
                "phong ",
                "den ",
                "kien",
                "kω)",
                "ko)",
            )
        )

    @staticmethod
    def _merge_wrapped_spec_line(previous_line: str, current_line: str) -> str:
        previous = (previous_line or "").strip()
        current = (current_line or "").strip()
        if not previous:
            return current
        if not current:
            return previous
        if previous.endswith(("-", "/", "(")):
            separator = ""
        else:
            separator = " "
        return f"{previous}{separator}{current}".strip()

    @staticmethod
    def _dedupe_preserve_order(items: list[str]) -> list[str]:
        """Remove duplicates and redundant specs while preserving order."""
        seen: set[str] = set()
        seen_values: dict[str, str] = {}
        output: list[str] = []
        
        for item in items:
            # Filter out pure marketing text
            if TechnicalSpecExtractor._is_marketing_text(item):
                continue
            
            # Filter out redundant/boilerplate specs
            if TechnicalSpecExtractor._is_redundant_spec(item):
                continue
            
            # Clean up individual line (remove redundant parts within the line)
            item = TechnicalSpecExtractor._clean_spec_line(item)
            
            normalized = re.sub(r"\s+", " ", item.lower()).strip()

            # Exact match dedup
            if normalized in seen:
                continue
            seen.add(normalized)

            preserve_as_header = (
                TechnicalSpecExtractor._parse_numbered_item_header(item, next_expected_index=None) is not None
                or TechnicalSpecExtractor._parse_standalone_numbered_index(item) is not None
            )
            if preserve_as_header:
                seen = {normalized}
                seen_values = {}
                output.append(item)
                continue
             
            # Check for overlapping specs (e.g., "16 GB" appears in both "16 GB memory" and "16 GB")
            if TechnicalSpecExtractor._is_duplicate_value(normalized, seen_values):
                continue
            
            seen_values[normalized] = item
            output.append(item)
        
        return output

    @staticmethod
    def _is_marketing_text(line: str) -> bool:
        """Detect and filter marketing/promotional text."""
        if not line:
            return False
        lowered = line.lower()
        return any(pattern.search(lowered) for pattern in MARKETING_TEXT_PATTERNS)

    @staticmethod
    def _is_redundant_spec(line: str) -> bool:
        """Detect redundant or misplaced specs."""
        if not line:
            return False
        lowered = line.lower()
        
        # Full product description embedded in a field (e.g., in Hard Disks)
        if re.search(r"(?:hp|dell|lenovo)\s+(?:z2|precision|thinkpad).*(?:windows|pro)", lowered):
            return True
        
        # Specs clearly copied from somewhere else (very long single-field entries)
        word_count = len(line.split())
        semicolon_count = line.count(";")
        if word_count > 30 and semicolon_count > 3:
            return True
        
        return any(pattern.search(lowered) for pattern in REDUNDANT_SPEC_PATTERNS)

    @staticmethod
    def _clean_spec_line(line: str) -> str:
        """
        Clean up redundant specs within a single line.
        E.g., "512 GB; SSD; 512 GB SSD storage" -> "512 GB SSD storage"
        """
        if not line or ";" not in line:
            return line
        
        parts = [part.strip() for part in line.split(";") if part.strip()]
        if len(parts) < 2:
            return line
        
        # Extract all numeric+unit patterns
        all_values = {}
        for part in parts:
            # Find numeric values with units
            matches = re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", part.lower())
            for num, unit in matches:
                key = f"{num}{unit}"
                if key not in all_values:
                    all_values[key] = set()
                all_values[key].add(part.lower())
        
        # Filter out parts that are subsumed by longer parts with the same values
        seen_parts = set()
        cleaned_parts = []
        
        for part in parts:
            part_lower = part.lower()
            
            # Skip if this part is redundant (e.g., "SSD" when we already have "512 GB SSD storage")
            is_redundant = False
            for other_part in parts:
                other_lower = other_part.lower()
                if other_lower != part_lower and part_lower in other_lower:
                    # This part is a substring of another part
                    is_redundant = True
                    break
            
            if not is_redundant and part_lower not in seen_parts:
                cleaned_parts.append(part)
                seen_parts.add(part_lower)
        
        # Prefer longer/more complete specs
        if cleaned_parts:
            return "; ".join(cleaned_parts)
        
        return line

    @staticmethod
    def _is_duplicate_value(normalized_new: str, seen_values: dict[str, str]) -> bool:
        """
        Detect if a new normalized spec is essentially a duplicate/superset of an existing one.
        E.g., "16 gb memory" is a superset of "16 gb" or "memory: 16 gb"
        """
        if len(normalized_new) > 20:
            return False

        for existing_norm in seen_values.keys():
            if normalized_new == existing_norm:
                return True
            if normalized_new in existing_norm:
                return True

        return False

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
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        collapsed = re.sub(r"\s+", " ", without_marks)
        return collapsed.strip().lower()
