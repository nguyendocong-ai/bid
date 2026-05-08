"""Bộ trích xuất quy tắc để biến văn bản thô lộn xộn thành thông số kỹ thuật có cấu trúc."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Bộ trích xuất dựa trên rule này biến văn bản thô lộn xộn thành thông số kỹ thuật có cấu trúc.
TECHNICAL_SPEC_EXTRACTOR_VERSION = 12


# Các mẫu rác pháp lý/hành chính cần loại khỏi phần thông số kỹ thuật.
LEGAL_NOISE_PATTERNS = [
    re.compile(r"^\s*can cu\b", re.IGNORECASE),
    re.compile(r"^\s*quyet dinh\b", re.IGNORECASE),
    re.compile(r"^\s*thong tu\b", re.IGNORECASE),
    re.compile(r"^\s*dieu\s+\d+", re.IGNORECASE),
]

# Mẫu để nhận diện nội dung marketing/quảng bá cần lọc bỏ.
MARKETING_TEXT_PATTERNS = [
    re.compile(r"feeling\s+protected", re.IGNORECASE),
    re.compile(r"from\s+the\s+bios\s+to\s+the\s+browser", re.IGNORECASE),
    re.compile(r"security\s+suite", re.IGNORECASE),
    re.compile(r"wolf\s+security", re.IGNORECASE),
]

# Mẫu nhận diện thông số thừa/lặp hoặc bị đặt nhầm chỗ.
REDUNDANT_SPEC_PATTERNS = [
    re.compile(r"^\s*\d+\s+GB\s+memory;\s*(memory\s+|discrete|storage)", re.IGNORECASE),
    re.compile(r"hp\s+z2\s+mini.*(?:i7|ryzen|xeon).*(?:windows|pro)", re.IGNORECASE),
    re.compile(r"nút\s+nhấn\s+chuột,?\s+Số\s+nút\s+đa\s+phương\s+tiện", re.IGNORECASE),
]

TECH_SECTION_STRICT_START_PATTERN = re.compile(
    r"^\s*b[\.\)]\s*(yeu\s*cau|thong\s*so|dac\s*tinh)\s*ky\s*thuat\b",
    re.IGNORECASE,
)
TECH_SECTION_START_PATTERN = re.compile(
    r"(yeu\s*cau|thong\s*so|dac\s*tinh)\s*ky\s*thuat\b",
    re.IGNORECASE,
)
# Nhóm pattern dùng để nhận diện section kỹ thuật và các heading có thể cắt vùng dữ liệu.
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
SECTION_MARKER_PREFIX_PATTERN = re.compile(
    r"^\s*(?:muc\s+\d+|[a-z](?:\.\d+)?|\d{1,2}(?:\.\d+){0,2})\s*[\.\)]?\s*",
    re.IGNORECASE,
)
NON_TECH_SECTION_KEYWORD_TERMS = (
    "gioi thieu",
    "thong tin chung",
    "tong quan",
    "tong quat",
    "muc tieu",
    "pham vi",
    "can cu",
    "su can thiet",
    "du toan",
    "mua sam",
    "goi thau",
    "thong tin goi thau",
    "gia goi thau",
    "tong muc dau tu",
    "co cau chi phi",
    "chi phi",
    "phuong phap tinh",
    "danh gia",
    "tong ket",
    "ket luan",
    "hien trang",
    "thuc trang",
    "co so lap",
    "thoi gian",
    "tien do",
    "dia diem",
    "hinh thuc lua chon",
    "phuong thuc lua chon",
    "nang luc",
    "kinh nghiem",
    "tai chinh",
    "nhan su",
    "hop dong",
    "tam ung",
    "thanh toan",
    "nghiem thu",
    "bao hanh",
    "bao tri",
    "dao tao",
    "van chuyen",
    "lap dat",
    "to chuc thuc hien",
    "yeu cau chung",
    "yeu cau khac",
)
TECH_SECTION_KEYWORD_TERMS = (
    "yeu cau ky thuat",
    "thong so ky thuat",
    "dac tinh ky thuat",
    "tieu chuan ky thuat",
    "yeu cau ve ky thuat",
    "yeu cau cu the",
    "thong so toi thieu",
    "cau hinh",
)
ITEM_SECTION_KEYWORD_TERMS = (
    "danh muc hang hoa",
    "danh muc thiet bi",
    "ten hang hoa",
    "ten vat tu",
    "mo ta hang hoa",
    "hang muc so",
    "quy cach",
    "thong so ky thuat va cac tieu chuan",
)
REPORT_SECTION_KEYWORD_TERMS = (
    "danh gia hien trang",
    "danh gia",
    "hien trang",
    "ten dang nhap",
    "dang nhap",
    "mat khau",
    "quan tri he thong",
    "quy hoach mang",
)
REPORT_ADMIN_LINE_TERMS = (
    "danh gia hien trang",
    "hien trang",
    "ten dang nhap",
    "dang nhap",
    "mat khau",
    "admin/",
    "quan tri he thong",
)
IP_ADDRESS_PATTERN = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
NON_TECH_CONTEXT_TERMS = (
    "gioi thieu",
    "muc tieu",
    "pham vi",
    "can cu",
    "du toan",
    "mua sam",
    "goi thau",
    "danh gia",
    "hien trang",
    "thuc trang",
    "thoi gian",
    "tien do",
    "dia diem",
    "hop dong",
    "thanh toan",
    "nha thau",
)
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
ROMAN_OUTLINE_ITEM_HEADER_PATTERN = re.compile(r"^\s*([ivxlcdm]{1,6})\.?\s+(.+?)\s*$", re.IGNORECASE)

# Nhóm pattern cho tín hiệu kỹ thuật mạnh và bảng item/dòng index đi kèm.
SPEC_SIGNAL_PATTERN = re.compile(
    r"(\d+(\.\d+)?\s?(mm|cm|m|kg|w|v|mp|fps|hz|ghz|gb|tb))|"
    r"(kich thuoc|trong luong|do phan giai|cong suat|dien ap|so luong|port)",
    re.IGNORECASE,
)
TABLE_ITEM_HEADER_PATTERN = re.compile(r"^\s*\|?\s*(?:stt|tt|hang\s*muc\s*so)\s*\|", re.IGNORECASE)
TABLE_ITEM_ROW_PATTERN = re.compile(r"^\s*\|?\s*(?:\d{1,2}(?:\.\d{1,2}){0,2}|[ivxlcdm]+)\s*\|", re.IGNORECASE)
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
    "lap dat",
    "cai dat",
    "keo rai",
    "keo day",
    "thi cong",
    "khac phuc he thong",
    "cau hinh",
    "tich hop",
    "phan mem",
    "dao tao",
    "ban giao",
    "bao tri",
    "van chuyen",
    "chay thu",
    "vat tu phu",
    "goi vat tu phu",
)
ROMAN_OUTLINE_ITEM_SIGNAL_TERMS = (
    "case",
    "chuot",
    "ban phim",
    "may tinh",
    "man hinh",
    "monitor",
    "tivi",
    "hdmi",
    "vga",
    "bo gop",
    "gia treo",
    "o cam",
    "cap mang",
    "hat mang",
    "rj45",
    "switch",
    "camera",
    "server",
    "odf",
    "cap quang",
    "day dien",
)
ROMAN_OUTLINE_FALSE_START_TERMS = (
    "hang san xuat",
    "xuat xu",
    "ma hieu",
    "nhan cong",
    "lap dat",
    "cai dat",
    "hieu chinh",
    "tong quan",
    "loai san pham",
    "hien thi",
    "video engine",
    "am thanh",
    "smart service",
    "smart feature",
    "ket noi",
    "kha nang truy cap",
    "power",
    "phu kien",
    "he dieu hanh",
    "cpu",
    "chip xu ly",
    "bo nho",
    "ram",
    "o cung",
    "do hoa",
    "toc do",
    "tan so",
    "dung luong",
    "nguon",
    "cong giao tiep",
)
ITEM_LABEL_MATCH_IGNORE_TOKENS = {
    "cai",
    "chiec",
    "bo",
    "goi",
    "met",
    "m",
    "inch",
    "inches",
    "kg",
    "w",
    "kw",
    "v",
    "a",
}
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
# Từ khóa ưu tiên và trừ điểm cho block item đánh số.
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

# Dùng các tín hiệu trong text đã chuẩn hóa để suy ra `product_type` cuối cùng.
PRODUCT_TYPE_RULES = [
    ("Biometric terminal", {"cham cong", "khuon mat", "van tay", "biometric", "attendance", "access control"}),
    ("Camera", {"camera", "do phan giai", "fps", "ong kinh"}),
    ("Server", {"server", "cpu", "ram", "rack"}),
    (
        "Computer",
        {
            "desktop",
            "workstation",
            "mini pc",
            "thin client",
            "all-in-one",
            "all in one",
            "may tinh xach tay",
            "xach tay",
            "laptop",
            "notebook",
            "may vi tinh",
            "may tinh de ban",
        },
    ),
    ("Photocopier", {"may photocopy", "photocopy", "photocopier", "copier", "toc do copy"}),
    ("Printer", {"may in", "printer", "in den trang", "in mau", "toc do in"}),
    ("Scanner", {"may scan", "may quet", "scanner", "toc do quet"}),
    ("Network switch", {"switch", "port", "uplink"}),
    ("Monitor", {"monitor", "inch", "display"}),
    ("Storage device", {"ssd", "hdd", "storage", "tb", "nvme"}),
    ("Cable", {"cable", "cat5", "cat6", "cat6a", "coaxial", "single mode", "cap quang", "fo"}),
    ("Medical device", {"medical", "benh vien", "imaging", "x-ray"}),
    ("Electrical equipment", {"voltage", "cong suat", "dien", "aptomat"}),
]


@dataclass(frozen=True)
class SpecExtractionResult:
    # Kết quả cuối cùng gồm loại sản phẩm suy ra và phần thông số kỹ thuật đã lọc.
    product_type: str
    technical_spec_text: str


@dataclass(frozen=True)
class CandidateSection:
    # Section ứng viên sau khi tách tài liệu, kèm nhãn phân loại và điểm dùng để route.
    kind: str
    lines: tuple[str, ...]
    heading_score: int
    specificity_score: int
    retain: bool


@dataclass(frozen=True)
class SectionAnalysisResult:
    # Ảnh chụp nhanh kết quả phân tích section để extractor/router tái sử dụng.
    sections: tuple[CandidateSection, ...]
    retained_lines: tuple[str, ...]
    preferred_archetype: str


class TechnicalSpecExtractor:
    """Bộ rule chính để tách, lọc và chuẩn hóa phần thông số kỹ thuật từ text thô."""

    def analyze_sections(self, raw_text: str) -> SectionAnalysisResult:
        # Chuẩn hóa text đầu vào rồi phân tích section trước khi route sang extractor cụ thể.
        lines = [line.strip() for line in (raw_text or "").splitlines() if line.strip()]
        lines = [line for line in lines if not self._is_marketing_text(line)]
        lines = [line for line in lines if not self._is_redundant_spec(line)]
        filtered = [line for line in lines if not self._is_legal_noise(line)]
        return self._analyze_candidate_sections(filtered)

    # Tách phần thông số kỹ thuật chính từ raw text bằng bộ rule nhiều lớp.
    def extract(self, raw_text: str) -> SpecExtractionResult:
        section_analysis = self.analyze_sections(raw_text)
        candidate_lines = self._extract_candidate_lines(section_analysis=section_analysis)

        # Chuẩn hóa lại các dòng cuối cùng: merge header bị gãy, bỏ block service, gộp wrap.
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

    def _extract_candidate_lines(self, *, section_analysis: SectionAnalysisResult) -> list[str]:
        filtered = list(section_analysis.retained_lines)
        if not filtered:
            return []

        preferred_archetype = str(section_analysis.preferred_archetype or "").strip()
        if preferred_archetype == "item_table":
            candidate_lines = self._extract_item_table_candidate(
                self._collect_section_lines_for_kinds(
                    section_analysis=section_analysis,
                    kinds={"item_table", "item_section", "technical_section", "mixed_technical"},
                )
            )
            if candidate_lines:
                return candidate_lines

        if preferred_archetype == "numbered_items":
            candidate_lines = self._extract_numbered_items_candidate(
                self._collect_section_lines_for_kinds(
                    section_analysis=section_analysis,
                    kinds={"numbered_items", "mixed_items"},
                )
            )
            if candidate_lines:
                return candidate_lines

        if preferred_archetype == "material_items":
            candidate_lines = self._extract_material_items_candidate(
                self._collect_section_lines_for_kinds(
                    section_analysis=section_analysis,
                    kinds={"material_items", "mixed_items"},
                )
            )
            if candidate_lines:
                return candidate_lines

        if preferred_archetype in {"technical_section", "mixed_technical"}:
            candidate_lines = self._extract_technical_section_candidate(
                self._collect_section_lines_for_kinds(
                    section_analysis=section_analysis,
                    kinds={"technical_section", "mixed_technical"},
                )
            )
            if candidate_lines:
                return candidate_lines

        return self._extract_default_candidate_lines(filtered, preferred_archetype=preferred_archetype)

    def _collect_section_lines_for_kinds(
        self,
        *,
        section_analysis: SectionAnalysisResult,
        kinds: set[str],
    ) -> list[str]:
        lines: list[str] = []
        for section in section_analysis.sections:
            if not section.retain or section.kind not in kinds:
                continue
            lines.extend(section.lines)
        return lines or list(section_analysis.retained_lines)

    def _extract_item_table_candidate(self, lines: list[str]) -> list[str]:
        item_section = self._extract_item_section(lines)
        if not item_section:
            return []
        embedded_technical_lines = self._extract_embedded_technical_subsection(item_section)
        if embedded_technical_lines:
            return self._trim_item_candidate_tail(embedded_technical_lines)
        return self._trim_item_candidate_tail(item_section)

    def _extract_numbered_items_candidate(self, lines: list[str]) -> list[str]:
        prepared_lines = self._merge_multiline_numbered_item_headers(lines)
        numbered_section = self._trim_item_candidate_tail(self._extract_numbered_item_section(prepared_lines))
        roman_outline_blocks = self._extract_roman_outline_item_blocks(prepared_lines)
        merged_candidate = self._merge_numbered_summary_with_roman_detail(
            summary_lines=numbered_section,
            roman_outline_blocks=roman_outline_blocks,
        )
        if merged_candidate:
            return self._trim_item_candidate_tail(merged_candidate)
        roman_outline_candidate = self._serialize_roman_outline_item_blocks(roman_outline_blocks)
        return self._select_best_numbered_item_candidate(numbered_section, roman_outline_candidate)

    def _extract_material_items_candidate(self, lines: list[str]) -> list[str]:
        prepared_lines = self._merge_multiline_numbered_item_headers(lines)
        material_section = self._extract_material_item_section(prepared_lines)
        if material_section:
            return self._trim_item_candidate_tail(material_section)
        numbered_section = self._extract_numbered_item_section(prepared_lines)
        return self._trim_item_candidate_tail(numbered_section)

    def _extract_technical_section_candidate(self, lines: list[str]) -> list[str]:
        return self._extract_explicit_technical_section(lines)

    def _trim_item_candidate_tail(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        output: list[str] = []
        for idx, line in enumerate(lines):
            normalized = self._normalize_for_match(line)
            if idx > 0 and (
                NOTE_START_PATTERN.search(normalized)
                or DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized)
                or (
                    SECTION_BREAK_PATTERN.search(normalized)
                    and not TECH_SECTION_START_PATTERN.search(normalized)
                )
                or self._is_non_tech_section_heading(normalized)
            ):
                break
            output.append(line)
        return output

    def _extract_default_candidate_lines(
        self,
        filtered: list[str],
        *,
        preferred_archetype: str,
    ) -> list[str]:
        technical_section = self._extract_explicit_technical_section(filtered)
        item_section = self._extract_item_section(filtered)
        material_item_section = self._extract_material_item_section(filtered)
        numbered_item_section = self._extract_numbered_item_section(filtered)
        best_item_section = self._select_best_item_section(item_section, material_item_section, numbered_item_section)
        if self._should_route_to_item_section(
            technical_section=technical_section,
            item_section=best_item_section,
            preferred_archetype=preferred_archetype,
        ):
            return best_item_section
        if self._is_meaningful_section(technical_section):
            return technical_section
        if best_item_section:
            return best_item_section
        candidate_lines = self._extract_signal_lines_with_context(filtered)
        if candidate_lines:
            return candidate_lines
        return filtered[:15]

    def _prune_non_technical_sections(self, lines: list[str]) -> list[str]:
        # Tách tài liệu thành các khối section/intro/item để loại cả đoạn không phải technical spec.
        return list(self._analyze_candidate_sections(lines).retained_lines)

    def _analyze_candidate_sections(self, lines: list[str]) -> SectionAnalysisResult:
        if not lines:
            return SectionAnalysisResult(sections=(), retained_lines=(), preferred_archetype="empty")

        if len(lines) < 3:
            section = self._build_candidate_section(lines, force_retain=True)
            return SectionAnalysisResult(
                sections=(section,),
                retained_lines=tuple(lines),
                preferred_archetype=self._select_preferred_section_archetype([section]),
            )

        split_sections = self._split_candidate_sections(lines)
        if not split_sections:
            split_sections = [lines]

        force_retain = len(split_sections) <= 1
        analyzed_sections = [
            self._build_candidate_section(section, force_retain=force_retain)
            for section in split_sections
        ]
        retained: list[str] = []
        for section in analyzed_sections:
            if section.retain:
                retained.extend(section.lines)
        if not retained:
            retained = list(lines)

        return SectionAnalysisResult(
            sections=tuple(analyzed_sections),
            retained_lines=tuple(retained),
            preferred_archetype=self._select_preferred_section_archetype(analyzed_sections),
        )

    def _build_candidate_section(
        self,
        section: list[str],
        *,
        force_retain: bool = False,
    ) -> CandidateSection:
        heading_score = self._classify_candidate_section_heading(self._normalize_for_match(section[0])) if section else 0
        specificity_score = self._score_section_specificity(section)
        retain = force_retain or not self._should_exclude_candidate_section(section)
        kind = self._classify_candidate_section_kind(
            section,
            heading_score=heading_score,
            specificity_score=specificity_score,
        )
        return CandidateSection(
            kind=kind,
            lines=tuple(section),
            heading_score=heading_score,
            specificity_score=specificity_score,
            retain=retain,
        )

    def _classify_candidate_section_kind(
        self,
        section: list[str],
        *,
        heading_score: int,
        specificity_score: int,
    ) -> str:
        if not section:
            return "empty"

        normalized_lines = [self._normalize_for_match(line) for line in section]
        report_hits = sum(1 for line in section if self._looks_like_report_or_admin_line(line))
        numbered_headers = sum(
            1 for line in section if self._parse_numbered_item_header(line, next_expected_index=None) is not None
        )
        roman_headers = sum(
            1 for line in section if self._parse_roman_outline_item_header(line, next_expected_index=None) is not None
        )

        if any(TABLE_ITEM_HEADER_PATTERN.search(line) for line in normalized_lines):
            return "item_table"
        if any(TABLE_ITEM_ROW_PATTERN.search(line) for line in normalized_lines):
            return "item_table" if self._section_has_item_signals(section) else "table"
        if numbered_headers + roman_headers >= 2:
            return "numbered_items"
        if any(self._looks_like_material_item_line(line) for line in section):
            return "material_items"
        if report_hits >= 2:
            return "report_admin"
        if heading_score >= 2:
            return "technical_section"
        if heading_score == 1:
            return "item_section"
        if heading_score <= -2:
            return "non_technical"
        if self._section_has_item_signals(section):
            return "mixed_items"
        if specificity_score >= 6:
            return "mixed_technical"
        return "plain_text"

    def _select_preferred_section_archetype(self, sections: list[CandidateSection]) -> str:
        archetype_weights = {
            "item_table": 60,
            "numbered_items": 50,
            "material_items": 45,
            "item_section": 35,
            "technical_section": 30,
            "mixed_items": 25,
            "mixed_technical": 20,
            "table": 10,
            "plain_text": 5,
            "non_technical": -40,
            "report_admin": -60,
            "empty": -100,
        }
        best_kind = "plain_text"
        best_score: int | None = None
        for section in sections:
            score = archetype_weights.get(section.kind, 0) + section.specificity_score
            if not section.retain:
                score -= 15
            if best_score is None or score > best_score:
                best_kind = section.kind
                best_score = score
        return best_kind

    def _split_candidate_sections(self, lines: list[str]) -> list[list[str]]:
        sections: list[list[str]] = []
        current: list[str] = []

        for line in lines:
            if current and self._should_start_new_section_before_line(current=current, line=line):
                sections.append(current)
                current = []
            current.append(line)

        if current:
            sections.append(current)
        return sections

    def _should_start_new_section_before_line(self, *, current: list[str], line: str) -> bool:
        if self._is_candidate_section_heading_line(line):
            return True
        if not self._is_candidate_item_section_start(line):
            return False
        if self._section_has_item_signals(current):
            return False

        heading_class = self._classify_candidate_section_heading(self._normalize_for_match(current[0]))
        return heading_class <= 0

    def _is_candidate_section_heading_line(self, line: str) -> bool:
        stripped = str(line or "").strip()
        if not stripped or stripped.startswith(("-", "+", "*", "•", "|")):
            return False

        normalized = self._normalize_for_match(stripped)
        if not normalized or len(normalized.split()) > 20:
            return False
        if TABLE_ITEM_HEADER_PATTERN.search(normalized) or TABLE_ITEM_ROW_PATTERN.search(normalized):
            return False
        if self._parse_numbered_item_header(stripped, next_expected_index=None) is not None:
            return False
        if self._looks_like_material_item_line(stripped):
            return False
        if SPEC_SIGNAL_PATTERN.search(normalized) or MODEL_HINT_PATTERN.search(normalized):
            return False
        return self._classify_candidate_section_heading(normalized) != 0

    def _is_candidate_item_section_start(self, line: str) -> bool:
        normalized = self._normalize_for_match(line)
        if not normalized:
            return False
        if TABLE_ITEM_HEADER_PATTERN.search(normalized) or TABLE_ITEM_ROW_PATTERN.search(normalized):
            return True
        if self._looks_like_candidate_numbered_item_start(line):
            return True
        return self._looks_like_material_item_line(line)

    def _section_has_item_signals(self, lines: list[str]) -> bool:
        for line in lines:
            normalized = self._normalize_for_match(line)
            if TABLE_ITEM_HEADER_PATTERN.search(normalized) or TABLE_ITEM_ROW_PATTERN.search(normalized):
                return True
            if self._parse_numbered_item_header(line, next_expected_index=None) is not None:
                return True
            if self._parse_roman_outline_item_header(line, next_expected_index=None) is not None:
                return True
            if self._looks_like_material_item_line(line):
                return True
        return False

    def _should_exclude_candidate_section(self, section: list[str]) -> bool:
        if not section:
            return False

        heading_class = self._classify_candidate_section_heading(self._normalize_for_match(section[0]))
        specificity = self._score_section_specificity(section)
        if heading_class > 0:
            return False
        if heading_class <= -3:
            return True

        report_hits = sum(1 for line in section if self._looks_like_report_or_admin_line(line))
        if report_hits >= 2:
            return True
        if report_hits >= 1 and self._looks_like_numbered_narrative_line(section[0]):
            return True
        if self._section_has_item_signals(section):
            return False
        if specificity >= 10:
            return False
        if heading_class < 0:
            return True

        non_tech_context_hits = sum(
            1
            for line in section[: min(4, len(section))]
            if self._looks_like_non_technical_context_line(line)
        )
        return specificity <= 0 and non_tech_context_hits >= min(2, len(section))

    def _classify_candidate_section_heading(self, normalized_line: str) -> int:
        heading = self._strip_section_marker_prefix(normalized_line)
        if not heading:
            return 0
        if SPECIFIC_TECH_SECTION_START_PATTERN.search(heading) or TECH_SECTION_STRICT_START_PATTERN.search(heading):
            return 3
        if TECH_SECTION_START_PATTERN.search(heading) and "yeu cau chung" not in heading:
            return 3
        if any(term in heading for term in TECH_SECTION_KEYWORD_TERMS):
            return 2
        if any(term in heading for term in REPORT_SECTION_KEYWORD_TERMS):
            return -3
        if any(term in heading for term in ITEM_SECTION_KEYWORD_TERMS):
            return 1
        if self._is_non_tech_section_heading(heading):
            return -3
        if any(term in heading for term in NON_TECH_SECTION_KEYWORD_TERMS):
            return -2
        return 0

    def _looks_like_candidate_numbered_item_start(self, line: str) -> bool:
        parsed = self._parse_numbered_item_header(line, next_expected_index=None)
        if parsed is None:
            parsed = self._parse_roman_outline_item_header(line, next_expected_index=None)
        if parsed is None:
            return False

        _, label = parsed
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*")
        if not cleaned:
            return False

        normalized = self._normalize_for_match(cleaned)
        if not normalized:
            return False
        if any(char in cleaned for char in ",;") or cleaned.endswith("."):
            return False
        if len(cleaned.split()) > 10:
            return False
        if normalized.startswith(("nha ", "phong ", "toa nha ", "khu vuc ", "tang ")):
            return False
        if any(term in normalized for term in NUMBERED_ITEM_REPORT_PENALTY_TERMS):
            return False
        return True

    def _looks_like_numbered_narrative_line(self, line: str) -> bool:
        parsed = self._parse_numbered_item_header(line, next_expected_index=None)
        if parsed is None:
            return False
        _, label = parsed
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*")
        if not cleaned:
            return False
        return any(char in cleaned for char in ",;") or cleaned.endswith(".") or len(cleaned.split()) > 10

    @staticmethod
    def _strip_section_marker_prefix(normalized_line: str) -> str:
        return SECTION_MARKER_PREFIX_PATTERN.sub("", normalized_line or "").strip()

    def _looks_like_non_technical_context_line(self, line: str) -> bool:
        normalized = self._normalize_for_match(line)
        if not normalized:
            return False
        if self._is_non_tech_line(line):
            return True
        if TECH_SECTION_START_PATTERN.search(normalized):
            return False
        if SPEC_SIGNAL_PATTERN.search(normalized) or MODEL_HINT_PATTERN.search(normalized):
            return False
        return any(term in normalized for term in NON_TECH_CONTEXT_TERMS)

    def _looks_like_report_or_admin_line(self, line: str) -> bool:
        normalized = self._normalize_for_match(line)
        if not normalized:
            return False
        if any(term in normalized for term in REPORT_ADMIN_LINE_TERMS):
            return True
        return bool(IP_ADDRESS_PATTERN.search(line or ""))

    @staticmethod
    def _is_legal_noise(line: str) -> bool:
        # Nhận diện dòng pháp lý/hành chính để loại khỏi technical spec.
        lowered = TechnicalSpecExtractor._normalize_for_match(line)
        return any(pattern.search(lowered) for pattern in LEGAL_NOISE_PATTERNS)

    def _extract_explicit_technical_section(self, lines: list[str]) -> list[str]:
        # Tìm section kỹ thuật được khai báo rõ ràng trong tài liệu.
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
        # Bóc section dạng bảng item: header cột + các dòng row bên dưới.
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
                # Chấm điểm để lọc bỏ các bảng rác, nhưng giữ lại tất cả bảng có điểm dương.
                score = self._score_item_table_candidate(lines[header_index], section)
                if score > 0:
                    candidates.append((score, section))

        if not candidates:
            return []
        
        # Thay vì chọn cái tốt nhất, ta gộp tất cả các bảng có ý nghĩa theo thứ tự xuất hiện.
        all_lines: list[str] = []
        for _, section in candidates:
            all_lines.extend(section)
        return all_lines

    def _extract_material_item_section(self, lines: list[str]) -> list[str]:
        # Xử lý các section vật tư/phụ tùng, thường là danh sách item có tín hiệu kỹ thuật.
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
        # Tìm các block đánh số liên tiếp và giữ block nào có khả năng là hardware/spec.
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
                    or ROMAN_OUTLINE_ITEM_HEADER_PATTERN.match(line or "")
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
        
        # Gộp tất cả các chuỗi đánh số có ý nghĩa.
        all_lines: list[str] = []
        for section in candidates:
            all_lines.extend(section)
        return all_lines

    def _extract_roman_outline_item_blocks(self, lines: list[str]) -> list[list[str]]:
        if not lines:
            return []

        groups: list[list[list[str]]] = []
        current_group: list[list[str]] = []
        current_block: list[str] | None = None
        current_index: int | None = None

        def flush_block() -> None:
            nonlocal current_block
            if current_block:
                current_group.append(current_block)
                current_block = None

        def flush_group() -> None:
            nonlocal current_group
            if len(current_group) >= 2:
                groups.append(current_group)
            current_group = []

        for line in lines:
            normalized = self._normalize_for_match(line)
            parsed = self._parse_roman_outline_item_header(
                line,
                next_expected_index=None if current_index is None else current_index + 1,
            )
            if parsed is not None:
                parsed_index, parsed_label = parsed
                if current_index is not None and parsed_index <= current_index:
                    flush_block()
                    flush_group()
                else:
                    flush_block()
                current_index = parsed_index
                current_block = [f"{parsed_index} {parsed_label}".strip()]
                continue

            if current_block is None:
                continue

            if self._is_page_number_line(line):
                continue
            if (
                DEPLOYMENT_TABLE_HEADER_PATTERN.search(normalized)
                or NOTE_START_PATTERN.search(normalized)
                or (
                    SECTION_BREAK_PATTERN.search(normalized)
                    and not TECH_SECTION_START_PATTERN.search(normalized)
                )
            ):
                flush_block()
                flush_group()
                current_index = None
                continue

            current_block.append(line)

        flush_block()
        flush_group()
        if not groups:
            return []
        groups.sort(key=self._score_roman_outline_group, reverse=True)
        return groups[0]

    def _merge_numbered_summary_with_roman_detail(
        self,
        *,
        summary_lines: list[str],
        roman_outline_blocks: list[list[str]],
    ) -> list[str]:
        if not summary_lines or not roman_outline_blocks:
            return []

        summary_blocks = self._split_numbered_item_blocks(summary_lines)
        if not summary_blocks:
            return []

        filtered_summary_blocks = [
            block
            for block in summary_blocks
            if block and not self._should_exclude_numbered_item_block(block[0])
        ]
        if not filtered_summary_blocks:
            return []

        used_roman_indexes: set[int] = set()
        merged_lines: list[str] = []
        matched_count = 0

        for block in filtered_summary_blocks:
            merged_lines.extend(block)
            summary_label = block[0]
            best_score = 0
            best_index = -1
            for idx, roman_block in enumerate(roman_outline_blocks):
                if idx in used_roman_indexes:
                    continue
                roman_label = roman_block[0] if roman_block else ""
                score = self._score_item_label_match(summary_label, roman_label)
                if score > best_score:
                    best_score = score
                    best_index = idx
            if best_index < 0 or best_score < 3:
                continue
            used_roman_indexes.add(best_index)
            roman_lines = self._build_roman_detail_lines(
                summary_label=summary_label,
                roman_block=roman_outline_blocks[best_index],
            )
            if roman_lines:
                merged_lines.extend(roman_lines)
            matched_count += 1

        if matched_count < 2:
            return []
        if len(merged_lines) <= len(summary_lines):
            return []
        return merged_lines

    def _select_best_numbered_item_candidate(self, *candidates: list[str]) -> list[str]:
        # Gộp tất cả các ứng viên có tín hiệu kỹ thuật thay vì chỉ chọn một.
        merged: list[str] = []
        for candidate in candidates:
            if not candidate:
                continue
            score = self._score_numbered_item_candidate(candidate)
            if score > 5:
                merged.extend(candidate)
        return merged or (candidates[0] if candidates and candidates[0] else [])

    def _split_numbered_item_blocks(self, lines: list[str]) -> list[list[str]]:
        blocks: list[list[str]] = []
        current: list[str] = []
        current_index: int | None = None

        for line in lines:
            parsed = self._parse_numbered_item_header(
                line,
                next_expected_index=None if current_index is None else current_index + 1,
            )
            if parsed is not None:
                if current:
                    blocks.append(current)
                current = [line]
                current_index = parsed[0]
                continue
            if current:
                current.append(line)
        if current:
            blocks.append(current)
        return blocks

    @staticmethod
    def _serialize_roman_outline_item_blocks(blocks: list[list[str]]) -> list[str]:
        output: list[str] = []
        for block in blocks:
            output.extend(block)
        return output

    def _score_roman_outline_group(self, blocks: list[list[str]]) -> int:
        if not blocks:
            return 0
        score = len(blocks) * 12
        for block in blocks:
            score += self._score_section_specificity(block)
            score += sum(1 for line in block[1:] if ":" in line or SPEC_SIGNAL_PATTERN.search(self._normalize_for_match(line)))
        return score

    def _extract_signal_lines_with_context(self, lines: list[str]) -> list[str]:
        # Lấy vài dòng xung quanh các tín hiệu kỹ thuật mạnh khi không có section rõ ràng.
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
        # Loại các block đánh số nhưng thực ra là dịch vụ/triển khai/vận hành, không phải spec phần cứng.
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
            # Đẩy block hiện tại qua bộ lọc trước khi chuyển sang block tiếp theo.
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
        # Gộp các header item bị xuống dòng thành một dòng để parser không bị tách vụn.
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
        # Gộp các dòng spec bị wrap ở cuối câu hoặc thiếu ngữ cảnh.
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
        # Kiểm tra section có đủ "thịt" kỹ thuật hay chỉ là heading/header rỗng.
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

    def _should_route_to_item_section(
        self,
        *,
        technical_section: list[str],
        item_section: list[str],
        preferred_archetype: str,
    ) -> bool:
        if self._should_prefer_item_section(
            technical_section=technical_section,
            item_section=item_section,
        ):
            return True
        if preferred_archetype not in {"item_table", "numbered_items", "material_items", "mixed_items"}:
            return False
        if not self._is_meaningful_section(item_section):
            return False
        technical_score = self._score_section_specificity(technical_section)
        item_score = self._score_section_specificity(item_section)
        if not self._is_meaningful_section(technical_section):
            return True
        return item_score >= technical_score

    def _should_prefer_item_section(self, *, technical_section: list[str], item_section: list[str]) -> bool:
        # Chọn item section khi nó có tín hiệu kỹ thuật mạnh hơn technical section.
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
        # Chấm điểm section theo tín hiệu kỹ thuật: row bảng, model code, spec signal, keyword.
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
        # Chấm điểm block numbered item để tránh nhầm sang báo cáo/nhân công/dự toán.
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

        service_header_hits = sum(
            1
            for _, label in parsed_headers[:8]
            if self._should_exclude_numbered_item_block(label)
        )
        score -= min(120, service_header_hits * 35)
        if service_header_hits >= max(2, len(parsed_headers) // 2):
            score -= 40

        report_hits = sum(
            1
            for line in section
            if any(term in self._normalize_for_match(line) for term in NUMBERED_ITEM_REPORT_PENALTY_TERMS)
        )
        score -= min(60, report_hits * 4)
        return score

    def _score_item_table_candidate(self, header_line: str, section: list[str]) -> int:
        # Chấm điểm bảng item dựa trên header cột và nội dung hàng.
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
        # Thay vì chọn 1, ta gộp tất cả các section có nội dung kỹ thuật đáng kể.
        merged: list[str] = []
        for section in sections:
            if not section:
                continue
            score = self._score_section_specificity(section)
            if score > 5:  # Chỉ gộp nếu section có độ dày kỹ thuật nhất định
                merged.extend(section)
        return merged or (sections[0] if sections and sections[0] else [])

    @staticmethod
    def _is_table_index_guide_row(line: str) -> bool:
        # Nhận diện dòng hướng dẫn index trong bảng để không đưa vào output.
        normalized = TechnicalSpecExtractor._normalize_for_match(line)
        if not TABLE_INDEX_GUIDE_ROW_PATTERN.search(normalized):
            return False
        parts = [part.strip() for part in normalized.split("|") if part.strip()]
        if len(parts) < 3:
            return False
        return all(re.fullmatch(r"[\dx=]+", part) for part in parts)

    @staticmethod
    def _parse_numbered_item_header(line: str, *, next_expected_index: int | None = None) -> tuple[int, str] | None:
        # Parse header item đánh số từ cả dòng text thường và dòng bảng pipe-delimited.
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
    def _parse_roman_outline_item_header(
        line: str,
        *,
        next_expected_index: int | None = None,
    ) -> tuple[int, str] | None:
        match = ROMAN_OUTLINE_ITEM_HEADER_PATTERN.match(line or "")
        if match is None:
            return None
        index = TechnicalSpecExtractor._roman_numeral_to_int((match.group(1) or "").strip())
        label = re.sub(r"\s+", " ", match.group(2) or "").strip()
        compacted_label = TechnicalSpecExtractor._compact_roman_outline_label(label)
        if TechnicalSpecExtractor._is_probable_roman_outline_item_label(
            index,
            compacted_label,
            next_expected_index=next_expected_index,
        ):
            return index, label
        return None

    @staticmethod
    def _is_probable_numbered_item_label(index: int, label: str, *, next_expected_index: int | None = None) -> bool:
        # Chỉ giữ label đánh số khi nó đủ giống một hạng mục kỹ thuật/hardware.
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
    def _is_probable_roman_outline_item_label(
        index: int,
        label: str,
        *,
        next_expected_index: int | None = None,
    ) -> bool:
        if index <= 0 or index > 30:
            return False
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*")
        if not cleaned or len(cleaned) < 3:
            return False
        if len(cleaned.split()) > 12 or any(char in cleaned for char in ";,"):
            return False
        normalized = TechnicalSpecExtractor._normalize_for_match(cleaned)
        if next_expected_index is not None and index > next_expected_index + 3 and not any(
            term in normalized for term in ROMAN_OUTLINE_ITEM_SIGNAL_TERMS
        ):
            return False
        if not re.search(r"[a-z]", normalized):
            return False
        if TECH_SECTION_START_PATTERN.search(normalized):
            return False
        if any(normalized.startswith(term) for term in ROMAN_OUTLINE_FALSE_START_TERMS):
            return False
        if any(term in normalized for term in ROMAN_OUTLINE_ITEM_SIGNAL_TERMS):
            return True
        return len(cleaned.split()) <= 6 and ":" not in cleaned and not cleaned.endswith(".")

    @staticmethod
    def _roman_numeral_to_int(value: str) -> int:
        cleaned = str(value or "").strip().upper()
        if not cleaned:
            return 0

        roman_values = {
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
        for char in reversed(cleaned):
            current = roman_values.get(char, 0)
            if current < previous:
                total -= current
            else:
                total += current
                previous = current
        return total

    @staticmethod
    def _compact_roman_outline_label(label: str) -> str:
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*")
        if not cleaned:
            return cleaned

        words = cleaned.split()
        normalized_words = [TechnicalSpecExtractor._normalize_for_match(word) for word in words]
        cut_marker_sequences = (
            ("ket", "noi"),
            ("ho", "tro"),
            ("do", "phan", "giai"),
            ("input",),
            ("output",),
            ("nguon",),
            ("hinh", "anh"),
        )
        for idx in range(1, len(normalized_words)):
            suffix = tuple(normalized_words[idx : idx + 3])
            if any(suffix[: len(marker)] == marker for marker in cut_marker_sequences):
                candidate = " ".join(words[:idx]).strip(" -:+*")
                if len(candidate.split()) >= 2:
                    return candidate
        return cleaned

    @staticmethod
    def _should_exclude_numbered_item_block(label: str) -> bool:
        # Loại block numbered item nếu nhãn cho thấy đó là dịch vụ/hành chính.
        normalized = TechnicalSpecExtractor._normalize_for_match(label)
        if not normalized:
            return False
        strong_prefix_terms = (
            "cong kiem tra",
            "cong chay day",
            "thuc hien lap dat",
            "lap dat",
            "cai dat",
            "keo rai",
            "keo day",
            "thi cong",
            "ban giao",
            "dao tao",
            "van chuyen",
            "chay thu",
        )
        strong_service_terms = (
            "nhan cong",
            "khac phuc he thong",
            "cau hinh",
            "tich hop",
            "phan mem",
            "bao tri",
            "vat tu phu",
            "goi vat tu phu",
        )
        if any(normalized.startswith(term) for term in strong_prefix_terms):
            return True
        if any(term in normalized for term in strong_service_terms):
            return True
        return any(term in normalized for term in NON_HARDWARE_ITEM_TERMS) and not any(
            signal in normalized for signal in (*NUMBERED_ITEM_SIGNAL_TERMS, *ROMAN_OUTLINE_ITEM_SIGNAL_TERMS)
        )

    def _clean_numbered_item_block(self, lines: list[str]) -> list[str]:
        # Dọn block numbered item: bỏ phần compliance/boilerplate và giữ phần kỹ thuật.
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

    def _score_item_label_match(self, left_label: str, right_label: str) -> int:
        left_tokens = self._tokenize_item_label_for_match(left_label)
        right_tokens = self._tokenize_item_label_for_match(right_label)
        if not left_tokens or not right_tokens:
            return 0

        left_text = " ".join(left_tokens)
        right_text = " ".join(right_tokens)
        shared_tokens = set(left_tokens).intersection(right_tokens)
        score = len(shared_tokens)
        if left_text == right_text:
            score += 8
        elif left_text in right_text or right_text in left_text:
            score += 5
        if left_tokens[:2] == right_tokens[:2]:
            score += 2
        return score

    def _build_roman_detail_lines(self, *, summary_label: str, roman_block: list[str]) -> list[str]:
        if not roman_block:
            return []

        detail_lines: list[str] = []
        roman_header = re.sub(r"^\d+\s+", "", roman_block[0]).strip()
        summary_header = re.sub(r"^\d+\s+", "", summary_label).strip()
        if roman_header:
            normalized_roman = self._normalize_for_match(roman_header)
            normalized_summary = self._normalize_for_match(summary_header)
            roman_tokens = set(self._tokenize_item_label_for_match(roman_header))
            summary_tokens = set(self._tokenize_item_label_for_match(summary_header))
            if (
                normalized_roman
                and normalized_roman != normalized_summary
                and not (roman_tokens and summary_tokens and roman_tokens.issubset(summary_tokens))
            ):
                detail_lines.append(roman_header)
        detail_lines.extend(
            cleaned_line
            for line in roman_block[1:]
            if (cleaned_line := self._normalize_roman_detail_line(line))
        )
        return detail_lines

    @staticmethod
    def _normalize_roman_detail_line(line: str) -> str:
        stripped = str(line or "").strip()
        if not stripped or TechnicalSpecExtractor._is_page_number_line(stripped):
            return ""
        if stripped.startswith("+"):
            return f"- {stripped.lstrip('+').strip()}".strip()
        if stripped.startswith(("-", "*", "•")):
            return stripped
        if re.match(r"^\d{1,2}(?:\.\d+){1,2}\s+.+$", stripped):
            return f"- {stripped}".strip()

        numbered_match = re.match(r"^\d{1,2}\s+(.+)$", stripped)
        if numbered_match is not None:
            return f"- {numbered_match.group(1).strip()}".strip()

        section_match = re.match(r"^[A-Za-z]\s+(.+)$", stripped)
        if section_match is not None and ":" in section_match.group(1):
            return f"- {section_match.group(1).strip()}".strip()
        if section_match is not None and len(section_match.group(1).split()) <= 12:
            return f"- {section_match.group(1).strip()}".strip()
        return stripped

    def _tokenize_item_label_for_match(self, value: str) -> list[str]:
        normalized = self._normalize_for_match(value)
        if not normalized:
            return []
        normalized = re.sub(r"^\d+\s+", "", normalized)
        return [
            token
            for token in re.split(r"\s+", normalized)
            if token
            and not token.isdigit()
            and token not in ITEM_LABEL_MATCH_IGNORE_TOKENS
        ]

    def _extract_embedded_technical_subsection(self, lines: list[str]) -> list[str]:
        # Một số block item chứa cả subsection kỹ thuật bên trong, cần tách ra riêng.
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
        # Giữ phần identity của dòng bảng item để tránh mang theo toàn bộ cột phụ.
        parts = [part.strip() for part in (line or "").split("|")]
        if len(parts) < 2:
            return line
        return " | ".join(part for part in parts[:2] if part).strip()

    @staticmethod
    def _is_numbered_item_compliance_line(normalized_line: str) -> bool:
        # Nhận diện các dòng compliance/chứng chỉ trong block đánh số.
        return any(pattern.search(normalized_line) for pattern in NUMBERED_ITEM_COMPLIANCE_START_PATTERNS)

    @staticmethod
    def _is_numbered_item_boilerplate_break_line(normalized_line: str) -> bool:
        # Nhận diện dòng boilerplate để cắt block numbered item khi bắt đầu chuyển sang phần khác.
        return any(pattern.search(normalized_line) for pattern in NUMBERED_ITEM_BOILERPLATE_BREAK_PATTERNS)

    @staticmethod
    def _is_numbered_item_resume_line(normalized_line: str) -> bool:
        # Nhận diện dòng có thể nối lại block numbered item sau đoạn compliance ngắn.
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
        # Dòng vật tư/phụ tùng thường có số thứ tự + keyword hardware rõ ràng.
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
        # Nhận diện heading thuộc phần không kỹ thuật.
        return bool(NON_TECH_SECTION_HEADING_PATTERN.search(normalized_line))

    @staticmethod
    def _is_non_tech_line(line: str) -> bool:
        # Lọc các dòng thuộc phần mục tiêu/đánh giá/tổng kết thay vì technical spec.
        normalized = TechnicalSpecExtractor._normalize_for_match(line)
        if TechnicalSpecExtractor._is_non_tech_section_heading(normalized):
            return True
        return any(pattern.search(normalized) for pattern in NON_TECH_LINE_PATTERNS)

    @staticmethod
    def _is_deployment_row(line: str) -> bool:
        # Bỏ các dòng mô tả vị trí triển khai vì thường không phải spec phần cứng.
        return bool(DEPLOYMENT_ROW_HINT_PATTERN.search(TechnicalSpecExtractor._normalize_for_match(line)))

    @staticmethod
    def _is_page_number_line(line: str) -> bool:
        # Loại số trang đơn lẻ.
        return bool(PAGE_NUMBER_LINE_PATTERN.match(line or ""))

    @staticmethod
    def _parse_standalone_numbered_index(line: str) -> int | None:
        # Parse chỉ số đánh số đứng một mình, ví dụ "1", "2", "10".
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
        # Xác định dòng nào có thể là phần nối tiếp của header đánh số trước đó.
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
        if any(term in normalized for term in NON_HARDWARE_ITEM_TERMS):
            return False
        if SECTION_HEADING_PATTERN.search(normalized):
            return False
        if TechnicalSpecExtractor._parse_numbered_item_header(stripped, next_expected_index=None) is not None:
            return False
        if TechnicalSpecExtractor._parse_roman_outline_item_header(stripped, next_expected_index=None) is not None:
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
        # Xác định dòng hiện tại có phải là phần nối tiếp của dòng trước hay không.
        previous = (previous_line or "").strip()
        current = (current_line or "").strip()
        if not previous or not current:
            return False

        # Dấu hiệu mạnh: Dòng trước kết thúc bằng các ký tự nối tiếp
        if previous.endswith((",", ":", ";", "(", "[", "/", "-", "+")):
            # Trừ trường hợp dòng sau là một mục đánh số mới (ví dụ "1. ", "2) ")
            if re.match(r"^\d{1,2}[\.\)]\s", current):
                return False
            return True
            
        # Dấu hiệu mạnh: Dòng trước có dấu ngoặc đơn chưa đóng
        if "(" in previous and ")" not in previous[previous.rfind("("):]:
            return True

        # Kiểm tra nội dung dòng hiện tại (bỏ qua bullet)
        content_no_bullet = re.sub(r"^[\s\-\+\*•]+", "", current).strip()
        if not content_no_bullet:
            return False

        # Nếu dòng trước kết thúc bằng dấu kết thúc câu, tuyệt đối không gộp
        if previous.endswith((".", "!", "?")):
            return False

        # Nếu dòng hiện tại bắt đầu bằng chữ thường, số, hoặc dấu mở ngoặc, khả năng cao là nối tiếp
        if content_no_bullet[0].islower() or content_no_bullet[0].isdigit() or content_no_bullet[0] in "([":
            # Tránh gộp nếu dòng hiện tại chứa từ khóa chỉ phía (sau/trước) cho cổng kết nối
            normalized_current = TechnicalSpecExtractor._normalize_for_match(content_no_bullet)
            if any(term in normalized_current for term in (
                "phia sau", "mat sau", "sau man hinh", "phia truoc", "mat truoc", "truoc man hinh",
                "cong ket noi", "ket noi phia", "ket noi mat",
                "phan tich", "analytics", "phat hien", "bao ve vanh dai", "hang rao ao", "tripwire", "intrusion"
            )):
                return False
            return True

        # Trường hợp chữ Viết Hoa (như RJ45, RS485, HDMI): 
        # Chỉ gộp nếu dòng hiện tại KHÔNG có dấu hai chấm ":" ở gần đầu (dấu hiệu của nhãn mới)
        if content_no_bullet[0].isupper():
            # Nếu có dấu hai chấm trong 40 ký tự đầu, khả năng cao là nhãn mới (ví dụ "Nguồn: 12V")
            # Tăng từ 20 lên 40 để bắt được các nhãn dài như "Cổng ra tín hiệu video HDMI/VGA:"
            first_part = content_no_bullet[:40]
            if ":" in first_part:
                return False
            return True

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
        if current.startswith("- ") and re.match(r"^-\s*\d", current):
            return True

        if current[:1].islower():
            return True
        if previous.endswith((",", ":", ";", "(", "/")):
            return True
        if re.search(r"\b\d+\s*$", previous):
            return True
        if len(current.split()) <= 10 and ":" not in current:
            # If the current line starts with an accessory-related term, it's likely a new field, not a continuation.
            if any(term in normalized_current for term in ("nut nhan chuot", "ban phim", "chuot", "mouse", "keyboard")):
                return False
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
        # Ghép hai dòng spec wrap thành một dòng hoàn chỉnh.
        previous = (previous_line or "").strip()
        current = (current_line or "").strip()
        if not previous:
            return current
        if not current:
            return previous

        # Loại bỏ bullet/dấu gạch nối ở đầu dòng nối (do wrap line sinh ra)
        # Chỉ xóa nếu nội dung phía sau bắt đầu bằng chữ thường hoặc số (dấu hiệu nối tiếp câu)
        line_content = current.lstrip("-+*• ").strip()
        if line_content and (line_content[0].islower() or line_content[0].isdigit()) and not previous.endswith("-"):
            current = line_content
        elif "(" in previous and ")" not in previous[previous.rfind("("):]:
            # Trường hợp đặc biệt: đang trong ngoặc đơn thì cũng xóa bullet dư thừa
            current = line_content

        if previous.endswith(("-", "/", "(")):
            separator = ""
        else:
            separator = " "
        return f"{previous}{separator}{current}".strip()

    @staticmethod
    def _dedupe_preserve_order(items: list[str]) -> list[str]:
        """Loại trùng và spec thừa nhưng vẫn giữ nguyên thứ tự xuất hiện."""
        seen: set[str] = set()
        seen_values: dict[str, str] = {}
        output: list[str] = []

        for item in items:
            # Bỏ marketing text.
            if TechnicalSpecExtractor._is_marketing_text(item):
                continue

            # Bỏ spec lặp/boilerplate.
            if TechnicalSpecExtractor._is_redundant_spec(item):
                continue

            # Dọn từng dòng để bỏ phần lặp nội bộ trong cùng một spec.
            item = TechnicalSpecExtractor._clean_spec_line(item)
            item = TechnicalSpecExtractor._fix_duplicate_leading_chars(item)
            item = TechnicalSpecExtractor._cleanup_merged_labels(item)

            normalized = re.sub(r"\s+", " ", item.lower()).strip()

            # Loại trùng tuyệt đối.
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

            # Loại các spec chồng lắp quá nhiều với spec đã có.
            if TechnicalSpecExtractor._is_duplicate_value(normalized, seen_values):
                continue

            seen_values[normalized] = item
            output.append(item)

        return output

    @staticmethod
    def _is_marketing_text(line: str) -> bool:
        """Phát hiện và lọc text marketing/quảng bá."""
        if not line:
            return False
        lowered = line.lower()
        return any(pattern.search(lowered) for pattern in MARKETING_TEXT_PATTERNS)

    @staticmethod
    def _is_redundant_spec(line: str) -> bool:
        """Phát hiện spec thừa hoặc spec bị đặt sai chỗ."""
        if not line:
            return False

        lowered = line.lower()

        # Mô tả sản phẩm đầy đủ bị nhét vào một field.
        if re.search(r"(?:hp|dell|lenovo)\s+(?:z2|precision|thinkpad).*(?:windows|pro)", lowered):
            return True

        # Các dòng quá dài và nhiều dấu chấm phẩy thường là mô tả copy từ nơi khác.
        word_count = len(line.split())
        semicolon_count = line.count(";")
        if word_count > 80 and semicolon_count > 5:
            return True
        
        return any(pattern.search(lowered) for pattern in REDUNDANT_SPEC_PATTERNS)

    @staticmethod
    def _clean_spec_line(line: str) -> str:
        """
        Dọn spec lặp trong cùng một dòng.
        Ví dụ: "512 GB; SSD; 512 GB SSD storage" -> "512 GB SSD storage"
        """
        if not line or ";" not in line:
            return line

        parts = [part.strip() for part in line.split(";") if part.strip()]
        if len(parts) < 2:
            return line

        # Lấy các pattern số + đơn vị để nhận diện phần trùng nội bộ.
        all_values = {}
        for part in parts:
            matches = re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", part.lower())
            for num, unit in matches:
                key = f"{num}{unit}"
                if key not in all_values:
                    all_values[key] = set()
                all_values[key].add(part.lower())

        # Giữ phần dài hơn nếu hai parts chỉ là biến thể của nhau.
        seen_parts = set()
        cleaned_parts = []

        for part in parts:
            part_lower = part.lower()

            # Bỏ phần thừa nếu đã có part dài hơn bao trùm nó.
            is_redundant = False
            for other_part in parts:
                other_lower = other_part.lower()
                if other_lower != part_lower and part_lower in other_lower:
                    is_redundant = True
                    break

            if not is_redundant and part_lower not in seen_parts:
                cleaned_parts.append(part)
                seen_parts.add(part_lower)

        # Ưu tiên chuỗi mô tả đầy đủ hơn.
        if cleaned_parts:
            return "; ".join(cleaned_parts)

        return line

    @staticmethod
    def _cleanup_merged_labels(line: str) -> str:
        """
        Tách các nhãn bị dính vào nhau hoặc dính vào giá trị.
        Ví dụ: "18Mb Cache Bộ nhớ trong (RAM)" -> "18Mb Cache; Bộ nhớ trong (RAM)"
        """
        if not line:
            return line
        
        # Danh sách các nhãn quan trọng. Sắp xếp từ dài đến ngắn để tránh khớp nhầm nhãn con.
        sticky_labels = sorted([
            "Bộ nhớ trong", "Dung lượng RAM", "Loại RAM", "Tốc độ Bus", "Hỗ trợ RAM",
            "Bộ nhớ RAM", "Vi xử lý",
            "Ổ cứng", "Dung lượng ổ cứng", "Loại ổ cứng", "Đồ họa", "Kết nối",
            "Cổng giao tiếp", "Hệ điều hành", "Kích thước", "Trọng lượng",
            "Tốc độ CPU", "Số lõi CPU", "Số luồng", "Bộ nhớ đệm", "Tần số turbo",
            "Màn hình", "Độ phân giải", "Tần số quét", "Độ sáng", "Tỉ lệ tương phản",
            "Công suất", "Điện áp", "Cường độ dòng điện", "Chuẩn kết nối",
        ], key=len, reverse=True)
        
        current = line
        # Bản đồ lưu trữ các nhãn đã xử lý để khôi phục sau.
        placeholders = {}
        
        # Nhãn dính vào các ký tự phân cách cần tránh (không nên tách nếu đã có dấu này).
        # Ví dụ: ": Bộ nhớ" hoặc "; Bộ nhớ"
        
        for i, label in enumerate(sticky_labels):
            ci_label = "".join(f"[{c.lower()}{c.upper()}]" if c.isalpha() else re.escape(c) for c in label)
            
            # Tạo placeholder duy nhất cho nhãn này.
            placeholder = f"__LB_{i}__"
            
            # 1. Tìm và tách nhãn dính vào ký tự thường/số/ngoặc đóng phía trước.
            # Ta dùng regex để tìm và thay thế bằng placeholder kèm dấu phân cách.
            def _sub_with_sep(match):
                prefix = match.group(1)
                placeholders[placeholder] = label # Lưu đúng case của label gốc hoặc label tìm được
                # Ta giữ lại nội dung gốc của label từ match để không làm thay đổi hoa thường nguyên bản quá nhiều
                placeholders[placeholder] = match.group(2)
                return f"{prefix}; {placeholder}"

            # Tách dính vào ký tự thường/số
            pattern = re.compile(rf"([^\s\:\;\-\+\*\(\/])\s*({ci_label})")
            current = pattern.sub(_sub_with_sep, current)
            
            # Tách dính vào dấu đóng ngoặc
            pattern_paren = re.compile(rf"(\))\s*({ci_label})")
            current = pattern_paren.sub(_sub_with_sep, current)
            
            # 2. Khóa các nhãn đã có sẵn phân cách hoặc ở đầu dòng để không bị nhãn ngắn hơn chiếm dụng.
            if placeholder not in placeholders:
                # Nếu chưa được tách ở bước trên, ta vẫn cần "khóa" nó nếu nó xuất hiện bình thường.
                def _lock_label(match):
                    placeholders[placeholder] = match.group(0)
                    return placeholder
                current = re.sub(rf"(?i){re.escape(label)}", _lock_label, current)

        # Khôi phục các nhãn từ placeholder.
        for placeholder, original in placeholders.items():
            current = current.replace(placeholder, original)

        return current

    @staticmethod
    def _fix_duplicate_leading_chars(line: str) -> str:
        """
        Sửa lỗi lặp chữ cái đầu do PDF merge (BBộ -> Bộ, DĐồ -> Đồ).
        """
        if not line:
            return line
        
        import unicodedata

        def _is_base_char(base: str, marked: str) -> bool:
            """Kiểm tra xem base có phải là ký tự gốc của marked không (A vs À)."""
            if not marked or not base:
                return False
            # Khử dấu của marked để so sánh với base
            norm_marked = unicodedata.normalize("NFKD", marked)
            return norm_marked.startswith(base)

        def _fix_match(match):
            prefix = match.group(1)
            c1 = match.group(2)
            c2 = match.group(3)
            
            # Chỉ xóa c1 nếu nó là base char của c2 (DĐồ -> Đồ) 
            # hoặc nếu c1 == c2 (BBộ -> Bộ)
            if c1 == c2 or _is_base_char(c1, c2):
                return prefix + c2
            return match.group(0)

        # Chữ cái in hoa có dấu trong tiếng Việt.
        v_marked = "ÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝĂĐĨŨƠƯẠẢẤẦẨẪẬẮẰẲẴẶẸẺẼẾỀỂỄỆỊỌỎỐỒỔỖỘỚỜỞỠỢỤỦỨỪỬỮỰỲỴỶỸ"
        
        # Xử lý cả hai trường hợp: lặp chính xác (BB) hoặc lặp base (DĐ)
        # Sử dụng lookahead (?![A-Z]) để tránh SSD, CPU...
        pattern = rf"(^|;|\s+)([A-Z])([A-Z{v_marked}])(?![A-Z])"
        return re.sub(pattern, _fix_match, line)
        
        return line

    @staticmethod
    def _is_duplicate_value(normalized_new: str, seen_values: dict[str, str]) -> bool:
        """
        Phát hiện khi một spec mới thực chất là trùng hoặc là superset của spec đã có.
        Ví dụ: "16 gb memory" bao trùm "16 gb" hoặc "memory: 16 gb".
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
        # Suy ra `product_type` bằng cách đếm số tín hiệu phù hợp trong text đã chuẩn hóa.
        lowered = TechnicalSpecExtractor._normalize_for_match(text)
        if any(token in lowered for token in ("may tinh xach tay", "laptop", "notebook", "ultrabook", "macbook")):
            return "Computer"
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
        # Chuẩn hóa text để so khớp rule-based: bỏ dấu, gộp khoảng trắng và đưa về chữ thường.
        if not text:
            return ""
        normalized = unicodedata.normalize("NFD", text)
        without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        collapsed = re.sub(r"\s+", " ", without_marks)
        return collapsed.strip().lower()
