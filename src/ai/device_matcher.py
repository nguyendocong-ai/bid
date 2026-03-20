from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from src.ai.product_matcher import ProductMatchResult


GENERIC_PRODUCT_TYPE = "Hardware equipment"
DEFAULT_SUPPLIER_LIMIT = 5
SUPPLIER_HINTS_BY_PRODUCT_TYPE: dict[str, tuple[str, ...]] = {
    "Camera": ("Axis", "Hikvision", "Dahua", "Bosch", "Hanwha Vision"),
    "Network switch": ("Cisco", "HPE Aruba", "Juniper", "MikroTik", "Ruijie"),
    "Server": ("Dell", "HPE", "Lenovo", "Supermicro", "Fujitsu"),
    "Computer": ("Dell", "HP", "Lenovo", "ASUS", "Acer"),
    "Monitor": ("LG", "Samsung", "Dell", "Sony", "Panasonic"),
    "Storage device": ("Seagate", "Western Digital", "Toshiba", "Synology", "QNAP"),
    "Cable": ("CommScope", "Corning", "Belden", "Panduit", "Legrand"),
    "Network cabinet": ("APC", "Rittal", "Legrand", "Schneider Electric", "Dintek"),
    "Video converter": ("Kramer", "ATEN", "Crestron", "WyreStorm", "Aurora Multimedia"),
}
ITEM_ROW_PIPE_PATTERN = re.compile(r"^\s*(\d+)\s*\|\s*([^|]+)\|")
ITEM_ROW_TEXT_PATTERN = re.compile(r"^\s*(\d{1,2})\s+(.+?)\s*$")
ITEM_ROW_PLUS_PATTERN = re.compile(r"^\s*\+\s*(.+?)\s*$")
PAGE_NUMBER_LINE_PATTERN = re.compile(r"^\s*\d{2,4}\s*$")
NON_ITEM_LABEL_PATTERN = re.compile(
    r"^(yeu\s*cau|cac\s*yeu\s*cau|chuc\s*nang|giai\s*phap|phuong\s*phap|dong\s*bo|bao\s*hanh)\b",
    re.IGNORECASE,
)
NON_DEVICE_SERVICE_TERMS = (
    "nhan cong",
    "thuc hien lap dat",
    "khac phuc he thong",
    "cau hinh",
    "tich hop",
    "phan mem",
    "vat tu phu",
    "goi vat tu phu",
    "thi cong",
    "ban giao",
    "dao tao",
    "huong dan",
    "chuyen giao",
    "bao tri",
    "bao hanh",
)
DEVICE_BLOCK_COMPLIANCE_START_PATTERNS = (
    re.compile(r"^\s*-?\s*he\s*thong\s*quan\s*ly\b", re.IGNORECASE),
    re.compile(r"^\s*-?\s*duoc\s*cong\s*bo\s*hop\s*quy\b", re.IGNORECASE),
    re.compile(r"^\s*dap\s*ung\s*thong\s*tu\b", re.IGNORECASE),
    re.compile(r"^\s*-?\s*iso(?:/iec)?\s*(?:9001|14001|17025|27001|45001)\b", re.IGNORECASE),
)
DEVICE_BLOCK_BOILERPLATE_BREAK_PATTERNS = (
    re.compile(r"^\s*-\s*bat\s*ky\s*thuong\s*hieu\b", re.IGNORECASE),
    re.compile(r"^\s*-\s*trong\s*yeu\s*cau\s*ve\s*ky\s*thuat\b", re.IGNORECASE),
    re.compile(r"^\s*-\s*khi\s*lap\s*danh\s*sach\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\d+\.\s*cac\s*yeu\s*cau\s*khac\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s*ban\s*ve\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s*kiem\s*tra\s*va\s*thu\s*nghiem\b", re.IGNORECASE),
)
DEVICE_BLOCK_RESUME_FIELD_PATTERN = re.compile(r"^[a-z][a-z0-9 /()\"'.,+-]{0,60}:", re.IGNORECASE)
SECTION_HEADING_START_PATTERNS = (
    re.compile(r"^\s*[a-z]\s*/\s+\S", re.IGNORECASE),
    re.compile(r"^\s*[a-z]\.(?:\d+)?(?:\s+\S.*)?$", re.IGNORECASE),
    re.compile(r"^\s*[a-z]\s+he\s*thong\b", re.IGNORECASE),
)
HARDWARE_SIGNAL_TERMS = (
    "camera",
    "switch",
    "chuyen mach",
    "server",
    "may chu",
    "may tinh",
    "desktop",
    "workstation",
    "mini pc",
    "thin client",
    "man hinh",
    "monitor",
    "tv",
    "tivi",
    "dau ghi",
    "nvr",
    "dvr",
    "storage",
    "o cung",
    "ssd",
    "hdd",
    "nas",
    "odf",
    "cap ",
    "cap quang",
    "cap mang",
    "day nhay quang",
    "module quang",
    "sfp",
    "rack",
    "tu mang",
    "tu ky thuat",
    "cabinet",
    "radar",
    "ong luon mem",
)
LARGE_GAP_ITEM_SIGNAL_TERMS = (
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
    "cap nguon",
    "day nhay quang",
    "module quang",
    "ong luon mem",
    "ong nhua luon",
)
LARGE_GAP_SPEC_PREFIXES = {
    "cong",
    "port",
    "do",
    "tan",
    "kich",
    "bo",
    "cpu",
    "ram",
    "hdd",
    "ssd",
    "power",
    "incoming",
    "outgoing",
    "audio",
    "video",
}


@dataclass(frozen=True)
class DeviceSpecBlock:
    index: int
    label: str
    text: str
    product_type: str


@dataclass(frozen=True)
class DeviceMatch:
    index: int
    label: str
    product_type: str
    matched_product_name: str | None
    datasheet_url: str | None


class TbmtDeviceMatcher:
    def __init__(self, spec_extractor, product_matcher) -> None:
        self._spec_extractor = spec_extractor
        self._product_matcher = product_matcher

    def match_devices(self, technical_spec_text: str, fallback_product_type: str) -> list[DeviceMatch]:
        blocks = self.extract_device_blocks(
            technical_spec_text=technical_spec_text,
            fallback_product_type=fallback_product_type,
        )
        cache: dict[str, ProductMatchResult] = {}
        output: list[DeviceMatch] = []

        for block in blocks:
            cache_key = self._cache_key(block)
            if cache_key not in cache:
                cache[cache_key] = self._product_matcher.match(
                    product_type=block.product_type,
                    technical_spec_text=block.text,
                    supplier_hints=SUPPLIER_HINTS_BY_PRODUCT_TYPE.get(block.product_type, ()),
                )
            matched = cache[cache_key]
            output.append(
                DeviceMatch(
                    index=block.index,
                    label=block.label,
                    product_type=block.product_type,
                    matched_product_name=matched.matched_product_name,
                    datasheet_url=matched.datasheet_url,
                )
            )
        return output

    def extract_device_blocks(self, technical_spec_text: str, fallback_product_type: str) -> list[DeviceSpecBlock]:
        lines = [
            line.strip()
            for line in (technical_spec_text or "").splitlines()
            if line.strip() and not self._is_page_number_line(line)
        ]
        if not lines:
            return []

        blocks: list[DeviceSpecBlock] = []
        current_index: int | None = None
        current_label = ""
        current_lines: list[str] = []

        def flush_current() -> None:
            nonlocal current_index, current_label, current_lines
            if current_index is None or not current_lines:
                return
            cleaned_lines = self._clean_block_lines(current_lines)
            if not cleaned_lines:
                current_index = None
                current_label = ""
                current_lines = []
                return
            block_text = "\n".join(cleaned_lines).strip()
            product_type = self._resolve_product_type(
                block_text,
                current_label,
                fallback_product_type,
                use_global_fallback=False,
            )
            if self.should_exclude_device_block(
                label=current_label,
                text=block_text,
                product_type=product_type,
            ):
                current_index = None
                current_label = ""
                current_lines = []
                return
            blocks.append(
                DeviceSpecBlock(
                    index=current_index,
                    label=current_label or f"Item {current_index}",
                    text=block_text,
                    product_type=product_type,
                )
            )
            current_index = None
            current_label = ""
            current_lines = []

        for line in lines:
            if self._is_section_heading_line(line):
                flush_current()
                continue

            parsed = self._parse_item_row(
                line,
                next_implicit_index=1 if current_index is None else current_index + 1,
            )
            if parsed is not None and current_index is None and parsed[0] > 20:
                parsed = None
            if parsed is not None and current_index is not None:
                parsed_index = parsed[0]
                # Ignore numeric spec lines that accidentally look like item headers
                # (e.g., "24 cong PoE") by enforcing near-sequential indices.
                if parsed_index <= current_index:
                    parsed = None
                elif parsed_index > current_index + 3 and not self._should_accept_large_index_gap(
                    current_index=current_index,
                    next_index=parsed_index,
                    label=parsed[1],
                ):
                    parsed = None
            if parsed is not None:
                flush_current()
                current_index, current_label = parsed
                current_lines = [line]
                continue
            if current_lines:
                if current_index is not None and self._should_merge_wrapped_item_label(
                    current_lines=current_lines,
                    line=line,
                ):
                    current_label = self._merge_wrapped_item_label(current_label, line)
                    current_lines[0] = f"{current_index} {current_label}".strip()
                    continue
                current_lines.append(line)

        flush_current()
        if blocks:
            return blocks

        fallback_text = "\n".join(lines).strip()
        if self.is_non_meaningful_technical_spec_text(fallback_text):
            return []
        return [
            DeviceSpecBlock(
                index=1,
                label=self._infer_fallback_label(lines, fallback_product_type),
                text=fallback_text,
                product_type=self._resolve_product_type(
                    fallback_text,
                    self._infer_fallback_label(lines, fallback_product_type),
                    fallback_product_type,
                    use_global_fallback=True,
                ),
            )
        ]

    @staticmethod
    def format_matched_product_names(device_matches: list[DeviceMatch]) -> str | None:
        if not device_matches:
            return None
        lines = [
            f"{match.index}. {match.label}: {match.matched_product_name or 'N/A'}"
            for match in device_matches
        ]
        return "\n".join(lines)

    @staticmethod
    def format_datasheet_urls(device_matches: list[DeviceMatch]) -> str | None:
        if not device_matches:
            return None
        lines = [
            f"{match.index}. {match.label}: {match.datasheet_url or 'N/A'}"
            for match in device_matches
        ]
        return "\n".join(lines)

    @staticmethod
    def summarize_product_types(product_types: list[str], fallback_product_type: str) -> str:
        unique_types: list[str] = []
        seen: set[str] = set()
        for value in product_types:
            product_type = (value or "").strip()
            if not product_type or product_type in seen:
                continue
            seen.add(product_type)
            unique_types.append(product_type)

        if not unique_types:
            return (fallback_product_type or GENERIC_PRODUCT_TYPE).strip()

        summary = ", ".join(unique_types)
        if len(summary) <= 255:
            return summary

        clipped: list[str] = []
        for product_type in unique_types:
            candidate = ", ".join(clipped + [product_type])
            if len(candidate) > 255:
                break
            clipped.append(product_type)
        if clipped:
            return ", ".join(clipped)
        return unique_types[0][:255]

    @staticmethod
    def format_suppliers_by_product_type(
        product_types: list[str],
        max_suppliers_per_type: int = DEFAULT_SUPPLIER_LIMIT,
        supplier_hints_by_product_type: dict[str, tuple[str, ...]] | None = None,
    ) -> str | None:
        unique_types: list[str] = []
        seen: set[str] = set()
        for value in product_types:
            product_type = (value or "").strip()
            if not product_type or product_type in seen:
                continue
            seen.add(product_type)
            unique_types.append(product_type)

        lines: list[str] = []
        max_count = max(1, int(max_suppliers_per_type))
        for product_type in unique_types:
            supplier_hints = (
                tuple((supplier_hints_by_product_type or {}).get(product_type, ()))
                or SUPPLIER_HINTS_BY_PRODUCT_TYPE.get(product_type, ())
            )
            suppliers = []
            seen_suppliers: set[str] = set()
            for value in supplier_hints:
                supplier = " ".join((value or "").split()).strip()
                if not supplier:
                    continue
                key = supplier.lower()
                if key in seen_suppliers:
                    continue
                seen_suppliers.add(key)
                suppliers.append(supplier)
            if not suppliers:
                continue
            supplier_text = ", ".join(suppliers[:max_count])
            lines.append(f"{product_type}: {supplier_text}")

        if not lines:
            return None
        return "\n".join(lines)

    def _resolve_product_type(
        self,
        text: str,
        label: str,
        fallback_product_type: str,
        *,
        use_global_fallback: bool,
    ) -> str:
        label_inferred = self._infer_product_type_from_label(label)
        if label_inferred:
            return label_inferred

        inferred = self._spec_extractor.extract(text).product_type
        if inferred and inferred != GENERIC_PRODUCT_TYPE:
            return inferred

        if use_global_fallback and fallback_product_type and fallback_product_type != GENERIC_PRODUCT_TYPE:
            return fallback_product_type
        return inferred or GENERIC_PRODUCT_TYPE

    @staticmethod
    def _parse_item_row(line: str, *, next_implicit_index: int | None = None) -> tuple[int, str] | None:
        pipe_match = ITEM_ROW_PIPE_PATTERN.match(line or "")
        if pipe_match is not None:
            index = int(pipe_match.group(1))
            label = re.sub(r"\s+", " ", pipe_match.group(2)).strip()
            if TbmtDeviceMatcher._is_probable_item_label(index, label):
                return index, label
            return None

        text_match = ITEM_ROW_TEXT_PATTERN.match(line or "")
        if text_match is not None:
            index = int(text_match.group(1))
            label = re.sub(r"\s+", " ", text_match.group(2)).strip()
            if TbmtDeviceMatcher._is_probable_item_label(index, label):
                return index, label

        if next_implicit_index is None:
            return None

        plus_match = ITEM_ROW_PLUS_PATTERN.match(line or "")
        if plus_match is None:
            return None
        label = re.sub(r"\s+", " ", plus_match.group(1)).strip()
        if not TbmtDeviceMatcher._is_probable_plus_item_label(label):
            return None
        return next_implicit_index, label

    @staticmethod
    def _is_probable_item_label(index: int, label: str) -> bool:
        if index <= 0 or index > 99:
            return False
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*â€¢")
        if not cleaned or len(cleaned) < 3:
            return False
        if NON_ITEM_LABEL_PATTERN.search(TbmtDeviceMatcher._normalize_text(cleaned)):
            return False
        if not re.search(r"[A-Za-zÀ-ỹà-ỹ]", cleaned):
            return False
        return True

    @staticmethod
    def _is_probable_plus_item_label(label: str) -> bool:
        cleaned = TbmtDeviceMatcher._sanitize_fallback_label(label)
        if not cleaned or TbmtDeviceMatcher._is_generic_heading_label(cleaned):
            return False
        if cleaned.endswith((".", ";", ":")):
            return False
        if len(cleaned.split()) > 14:
            return False

        normalized = TbmtDeviceMatcher._normalize_text(cleaned)
        if NON_ITEM_LABEL_PATTERN.search(normalized):
            return False
        if not re.search(r"[a-z]", normalized):
            return False

        inferred = TbmtDeviceMatcher._infer_product_type_from_label(cleaned)
        if inferred and inferred != GENERIC_PRODUCT_TYPE:
            return True
        return any(term in normalized for term in HARDWARE_SIGNAL_TERMS)

        if not re.search(r"[A-Za-zÃ€-á»¹Ã -á»¹]", cleaned):
            return False
        return False

    @staticmethod
    def _should_merge_wrapped_item_label(*, current_lines: list[str], line: str) -> bool:
        if len(current_lines) != 1:
            return False

        cleaned = re.sub(r"\s+", " ", line or "").strip()
        if not cleaned:
            return False
        if TbmtDeviceMatcher._is_page_number_line(cleaned):
            return False
        if cleaned[0] in "-+*•":
            return False
        if ITEM_ROW_PIPE_PATTERN.match(cleaned) or ITEM_ROW_TEXT_PATTERN.match(cleaned):
            return False
        if ":" in cleaned:
            return False

        if cleaned[0].islower():
            return True

        parts = cleaned.split()
        return len(parts) == 1 and any(char.isdigit() for char in cleaned)

    @staticmethod
    def _merge_wrapped_item_label(label: str, continuation: str) -> str:
        merged = f"{label or ''} {continuation or ''}"
        return re.sub(r"\s+", " ", merged).strip()

    @staticmethod
    def _should_accept_large_index_gap(*, current_index: int, next_index: int, label: str) -> bool:
        if next_index <= current_index + 3 or next_index > 99:
            return False

        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return False

        first_token = normalized.split()[0]
        if first_token in LARGE_GAP_SPEC_PREFIXES:
            return False

        return any(term in normalized for term in LARGE_GAP_ITEM_SIGNAL_TERMS)

    def _clean_block_lines(self, lines: list[str]) -> list[str]:
        if not lines:
            return []

        cleaned: list[str] = [lines[0]]
        skipping_compliance = False

        for line in lines[1:]:
            normalized = self._normalize_text(line)
            if self._is_device_block_boilerplate_break_line(normalized):
                break

            if skipping_compliance:
                if self._is_device_block_resume_line(normalized):
                    skipping_compliance = False
                else:
                    continue

            if self._is_device_block_compliance_line(normalized):
                skipping_compliance = True
                continue

            cleaned.append(line)

        return cleaned

    @staticmethod
    def _is_device_block_compliance_line(normalized_line: str) -> bool:
        return any(pattern.search(normalized_line) for pattern in DEVICE_BLOCK_COMPLIANCE_START_PATTERNS)

    @staticmethod
    def _is_device_block_boilerplate_break_line(normalized_line: str) -> bool:
        return any(pattern.search(normalized_line) for pattern in DEVICE_BLOCK_BOILERPLATE_BREAK_PATTERNS)

    @staticmethod
    def _is_device_block_resume_line(normalized_line: str) -> bool:
        stripped = normalized_line.strip(" -+*")
        if not stripped:
            return False
        if stripped.startswith("bao hanh"):
            return True
        if TbmtDeviceMatcher._is_device_block_compliance_line(normalized_line):
            return False
        if TbmtDeviceMatcher._is_device_block_boilerplate_break_line(normalized_line):
            return False
        return bool(DEVICE_BLOCK_RESUME_FIELD_PATTERN.match(stripped))

    @staticmethod
    def _is_section_heading_line(line: str) -> bool:
        normalized = TbmtDeviceMatcher._normalize_text(line)
        if not normalized:
            return False
        return any(pattern.match(normalized) for pattern in SECTION_HEADING_START_PATTERNS)

    @staticmethod
    def _infer_fallback_label(lines: list[str], fallback_product_type: str) -> str:
        for line in lines:
            if "|" in line:
                continue
            cleaned = TbmtDeviceMatcher._sanitize_fallback_label(line)
            if not cleaned:
                continue
            if TbmtDeviceMatcher._is_generic_heading_label(cleaned):
                continue
            if cleaned:
                return cleaned[:160]
        return fallback_product_type or "Device"

    @staticmethod
    def _sanitize_fallback_label(line: str) -> str:
        cleaned = re.sub(r"\s+", " ", line or "").strip()
        if not cleaned:
            return ""
        cleaned = re.sub(r"^[+\-*•]+", "", cleaned).strip()
        cleaned = re.sub(r"^\d+\s*[\.\)]\s*", "", cleaned)
        cleaned = re.sub(r"^[a-z]\s*[\.\)]\s+", "", cleaned, flags=re.IGNORECASE)
        cleaned = cleaned.strip(" -:+*•")
        return cleaned

    @staticmethod
    def _is_generic_heading_label(label: str) -> bool:
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return True
        normalized = re.sub(r"^[a-z]\s*[\.\)]\s+", "", normalized, flags=re.IGNORECASE)
        generic_prefixes = (
            "yeu cau ky thuat",
            "thong so ky thuat",
            "dac tinh ky thuat",
            "yeu cau ve ky thuat",
            "technical requirement",
            "technical requirements",
            "technical specification",
            "specification",
        )
        return normalized.startswith(generic_prefixes)

    @staticmethod
    def _cache_key(block: DeviceSpecBlock) -> str:
        normalized = re.sub(r"\s+", " ", block.text).strip().lower()[:600]
        return f"{block.product_type}::{normalized}"

    @staticmethod
    def should_exclude_device_block(*, label: str, text: str, product_type: str) -> bool:
        normalized_label = TbmtDeviceMatcher._normalize_text(label)
        if not normalized_label:
            return False
        service_hits = {term for term in NON_DEVICE_SERVICE_TERMS if term in normalized_label}
        if not service_hits:
            return False
        strong_service_hits = {
            "nhan cong",
            "thuc hien lap dat",
            "khac phuc he thong",
            "cau hinh",
            "tich hop",
            "phan mem",
            "vat tu phu",
            "goi vat tu phu",
            "thi cong",
            "ban giao",
            "dao tao",
            "huong dan",
            "chuyen giao",
            "bao tri",
            "bao hanh",
        }
        if service_hits.intersection(strong_service_hits):
            return True
        has_hardware_signal_in_label = any(term in normalized_label for term in HARDWARE_SIGNAL_TERMS)
        if has_hardware_signal_in_label:
            return False
        return bool(NON_ITEM_LABEL_PATTERN.search(normalized_label))

    @staticmethod
    def is_non_meaningful_technical_spec_text(text: str | None) -> bool:
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        if not lines:
            return True

        meaningful_lines: list[str] = []
        for line in lines:
            cleaned = TbmtDeviceMatcher._sanitize_fallback_label(line)
            if not cleaned:
                continue
            if TbmtDeviceMatcher._is_generic_heading_label(cleaned):
                continue
            meaningful_lines.append(cleaned)

        if not meaningful_lines:
            return True

        if len(meaningful_lines) == 1 and TbmtDeviceMatcher.should_exclude_device_block(
            label=meaningful_lines[0],
            text="\n".join(lines),
            product_type=GENERIC_PRODUCT_TYPE,
        ):
            return True

        return False

    @staticmethod
    def _infer_product_type_from_label(label: str) -> str | None:
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return None

        if any(
            token in normalized
            for token in (
                "tu mang",
                "tu ky thuat",
                "tu rack",
                "rack 19",
                "network cabinet",
                "cabinet",
            )
        ):
            return "Network cabinet"
        if any(
            token in normalized
            for token in (
                "phan mem",
                "vms",
                "hrm",
                "dao tao",
                "tich hop",
                "khac phuc he thong",
            )
        ):
            return GENERIC_PRODUCT_TYPE
        if any(
            token in normalized
            for token in (
                "hdmi sang ip",
                "hdmi over ip",
                "bo chuyen doi hdmi",
                "video encoder",
                "video decoder",
            )
        ):
            return "Video converter"
        if any(
            token in normalized
            for token in (
                "ong bao ve day",
                "ong luon day",
                "ong luon mem",
                "ong nhua luon",
                "conduit",
                "trunking",
            )
        ):
            return "Cable"
        if any(token in normalized for token in ("dau ghi", "nvr", "dvr")):
            return "Storage device"
        if any(token in normalized for token in ("o cung", "storage", "hdd", "ssd", "nas")):
            return "Storage device"
        if any(token in normalized for token in ("odf", "day nhay quang", "module quang", "cap quang")):
            return "Cable"
        if any(token in normalized for token in ("cap", "cable", "quang", "fiber", "om3", "utp", "cat")):
            return "Cable"
        if any(
            token in normalized
            for token in ("switch", "chuyen mach", "poe", "sfp", "mach mang", "mang 24 cong ethernet")
        ):
            return "Network switch"
        if any(
            token in normalized
            for token in (
                "may tinh giam sat",
                "bo may tinh",
                "desktop",
                "workstation",
                "mini pc",
                "all-in-one",
                "all in one",
                "thin client",
                "pc",
            )
        ):
            return "Computer"
        if any(token in normalized for token in ("server", "may chu")):
            return "Server"
        if any(token in normalized for token in ("man hinh", "monitor", "tivi", "tv")):
            return "Monitor"
        if any(token in normalized for token in ("camera", "dome", "than")):
            return "Camera"
        return None

    @staticmethod
    def _normalize_text(text: str) -> str:
        if not text:
            return ""
        normalized = unicodedata.normalize("NFD", text)
        without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"\s+", " ", without_marks).strip().lower()

    @staticmethod
    def _is_page_number_line(text: str) -> bool:
        return bool(PAGE_NUMBER_LINE_PATTERN.match(text or ""))
