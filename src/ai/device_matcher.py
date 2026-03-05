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
    "Monitor": ("LG", "Samsung", "Dell", "Sony", "Panasonic"),
    "Storage device": ("Seagate", "Western Digital", "Toshiba", "Synology", "QNAP"),
    "Cable": ("CommScope", "Corning", "Belden", "Panduit", "Legrand"),
    "Network cabinet": ("APC", "Rittal", "Legrand", "Schneider Electric", "Dintek"),
    "Video converter": ("Kramer", "ATEN", "Crestron", "WyreStorm", "Aurora Multimedia"),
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
        lines = [line.strip() for line in (technical_spec_text or "").splitlines() if line.strip()]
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
            block_text = "\n".join(current_lines).strip()
            product_type = self._resolve_product_type(block_text, current_label, fallback_product_type)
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
            parsed = self._parse_item_row(line)
            if parsed is not None:
                flush_current()
                current_index, current_label = parsed
                current_lines = [line]
                continue
            if current_lines:
                current_lines.append(line)

        flush_current()
        if blocks:
            return blocks

        fallback_text = "\n".join(lines).strip()
        return [
            DeviceSpecBlock(
                index=1,
                label=self._infer_fallback_label(lines, fallback_product_type),
                text=fallback_text,
                product_type=self._resolve_product_type(
                    fallback_text,
                    self._infer_fallback_label(lines, fallback_product_type),
                    fallback_product_type,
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
            suppliers = SUPPLIER_HINTS_BY_PRODUCT_TYPE.get(product_type, ())
            if not suppliers:
                continue
            supplier_text = ", ".join(suppliers[:max_count])
            lines.append(f"{product_type}: {supplier_text}")

        if not lines:
            return None
        return "\n".join(lines)

    def _resolve_product_type(self, text: str, label: str, fallback_product_type: str) -> str:
        label_inferred = self._infer_product_type_from_label(label)
        if label_inferred:
            return label_inferred

        inferred = self._spec_extractor.extract(text).product_type
        if inferred and inferred != GENERIC_PRODUCT_TYPE:
            return inferred

        if fallback_product_type and fallback_product_type != GENERIC_PRODUCT_TYPE:
            return fallback_product_type
        return fallback_product_type

    @staticmethod
    def _parse_item_row(line: str) -> tuple[int, str] | None:
        parts = [part.strip() for part in line.split("|")]
        if len(parts) < 2:
            return None
        if not parts[0].isdigit():
            return None
        label = re.sub(r"\s+", " ", parts[1]).strip()
        if not label:
            return None
        return int(parts[0]), label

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
    def _infer_product_type_from_label(label: str) -> str | None:
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return None

        if any(
            token in normalized
            for token in (
                "tu mang",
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
                "conduit",
                "trunking",
            )
        ):
            return "Cable"
        if any(token in normalized for token in ("camera", "dome", "than")):
            return "Camera"
        if any(token in normalized for token in ("switch", "chuyen mach", "poe", "sfp")):
            return "Network switch"
        if any(token in normalized for token in ("server",)):
            return "Server"
        if any(token in normalized for token in ("man hinh", "monitor", "tivi", "tv")):
            return "Monitor"
        if any(token in normalized for token in ("o cung", "storage", "hdd", "ssd", "nas")):
            return "Storage device"
        if any(token in normalized for token in ("cap", "cable", "quang", "fiber", "om3", "utp", "cat")):
            return "Cable"
        return None

    @staticmethod
    def _normalize_text(text: str) -> str:
        if not text:
            return ""
        normalized = unicodedata.normalize("NFD", text)
        without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"\s+", " ", without_marks).strip().lower()
