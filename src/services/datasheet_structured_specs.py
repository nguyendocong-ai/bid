"""Tách datasheet thô thành các cặp label/value có cấu trúc để chuẩn hóa tiếp."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass

from src.services.datasheet_relevance import normalize_for_spec_match

STRUCTURED_SPECS_VERSION = 7

# Những dòng này thuộc metadata vận hành hoặc mô tả chung, không phải spec thật.
STRUCTURED_SPEC_SKIP_PREFIXES = (
    "ma_tbmt:",
    "device_index:",
    "device_label:",
    "product_type:",
    "supplier:",
    "product_name:",
    "model_hint:",
    "datasheet_url:",
    "datasheet_domain:",
    "summary:",
    "hs6 evidence:",
    "icecat product:",
    "brand:",
    "category:",
    "source:",
)
# Nhiều nguồn nhồi thêm tiền tố để gắn nhãn vùng content.
STRUCTURED_SPEC_CONTENT_PREFIXES = ("datasheet_spec:", "datasheet_highlight:")
# Pattern chính để tách một dòng thành nhiều cặp label/value khi data bị dính.
FIELD_CHUNK_PATTERN = re.compile(
    r"(^|(?<=[\.,;])\s+)(?P<label>(?!https?\b)[A-Za-z][A-Za-z0-9()./+\-& ]{0,60}?):\s*"
)
# Value quá chung chung thì không tạo ra structured spec.
FIELD_VALUE_STOPWORDS = {"n/a", "na", "not available", "none", "-", "?"}
FIELD_LABEL_FALLBACK_PATTERN = re.compile(
    r"\b(?P<label>(?!https?\b)[A-Za-z][A-Za-z0-9()./+\-&]*(?: [A-Za-z][A-Za-z0-9()./+\-&]*){0,2}):\s*"
)
FIELD_LABEL_TOKENS = {
    "audio",
    "bandwidth",
    "battery",
    "brightness",
    "capacity",
    "clock",
    "codec",
    "color",
    "compression",
    "connector",
    "connectivity",
    "contrast",
    "cores",
    "cpu",
    "depth",
    "diagonal",
    "display",
    "distance",
    "ethernet",
    "family",
    "factor",
    "fan",
    "focal",
    "form",
    "frequency",
    "graphics",
    "hard",
    "hdmi",
    "height",
    "host",
    "image",
    "input",
    "inputs",
    "interface",
    "internal",
    "lan",
    "length",
    "lens",
    "management",
    "max",
    "maximum",
    "media",
    "memory",
    "model",
    "module",
    "mount",
    "native",
    "network",
    "operating",
    "output",
    "outputs",
    "panel",
    "placement",
    "port",
    "ports",
    "power",
    "processor",
    "protocol",
    "protocols",
    "quantity",
    "rack",
    "range",
    "rate",
    "refresh",
    "resolution",
    "rotation",
    "screen",
    "sensor",
    "size",
    "speed",
    "ssd",
    "standard",
    "standards",
    "storage",
    "stream",
    "streams",
    "supply",
    "switching",
    "technology",
    "temperature",
    "threads",
    "throughput",
    "time",
    "total",
    "touch",
    "type",
    "usb",
    "version",
    "video",
    "vga",
    "viewing",
    "voltage",
    "warranty",
    "weight",
    "width",
    "wireless",
}
ENERGY_LABEL_CONSUMPTION_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*kWh/1000h\b", re.IGNORECASE)
ENERGY_LABEL_RESOLUTION_PATTERN = re.compile(r"\b(?P<width>\d{3,5})\s*px\s+(?P<height>\d{3,5})\s*px\b", re.IGNORECASE)
ENERGY_LABEL_DIAGONAL_PATTERN = re.compile(r"\b(?P<cm>\d{2,3})\s*cm\s+(?P<inch>\d{2,3}(?:[.,]\d+)?)\s*[\"″]")
# Các label hay bị flatten thành một chuỗi dài; pattern này giúp gắp lại từng
# cụm label/value riêng biệt.
KNOWN_FLATTENED_SPEC_LABELS = (
    "Horizontal field of view",
    "Vertical field of view",
    "Transmission Range(Free Space)",
    "Standard Battery Life",
    "Operation Temperature",
    "Storage Temperature",
    "Operation Humidity",
    "Dimension(WxHxD)",
    "Power Consumption",
    "Application Scenario",
    "Mounting Method",
    "Mounting Height",
    "Screen Size",
    "Display resolution",
    "Display diagonal",
    "HDMI ports quantity",
    "DisplayPorts quantity",
    "Model Name",
    "Cores/Threads",
    "Audio out",
    "Mic in",
    "LAN (RJ45)",
    "HDMI Out",
    "DP Out",
    "USB Type-C",
    "Operation System",
    "Dimensions (in)",
    "Weight (lbs)",
    "Battery Type",
    "Power Supply",
    "Typical Voltage",
    "Transmission Method",
    "Transmission Frequency",
    "Transmission Security",
    "Enrolling Method",
    "Detection Method",
    "Detection Range",
    "Detection Angle",
    "Detection Zones",
    "Detectable Speed",
    "White Light Filter",
    "LED Indicator",
    "Alarm Output",
    "Total megapixels",
    "Video formats supported",
    "Video compression formats",
    "Wide Dynamic Range (WDR)",
    "Digital Wide Dynamic Range (DWDR)",
    "Virtual assistant",
    "Day/night mode",
    "Night vision distance",
    "LED type",
    "Built-in speaker(s)",
    "Built-in microphone",
    "Wi-Fi standards",
    "Switch type",
    "Switch layer",
    "Ethernet ports quantity",
    "Basic switching RJ-45 Ethernet ports quantity",
    "SFP module slots quantity",
    "SFP+ module slots quantity",
    "Installed SFP modules quantity",
    "Installed SFP+ modules quantity",
    "MAC address table",
    "Switching capacity",
    "Backplane bandwidth",
    "Placement supported",
    "Connectivity technology",
    "Fixed focal length",
    "Image sensor",
    "Lens",
    "Minimum illumination",
    "Shutter speed",
    "Shutter time",
    "Capacity",
    "Length",
    "Width",
    "Depth",
    "Dimensions",
    "Weight",
    "CPU",
    "Memory",
    "Graphics",
    "Storage",
    "USB",
    "Connectors",
    "Wiring",
    "Mounting",
    "Enclosure",
    "Server Options",
    "AI Acceleration",
    "Networking",
    "Management",
    "Software",
    "Service",
    "Model",
    "Available Model",
)
KNOWN_FLATTENED_SECTION_LABELS = (
    "IR Performance",
    "Night vision",
    "Video",
    "Audio",
    "Network",
    "Design",
)
KNOWN_FLATTENED_SECTION_LABEL_KEYS = {
    normalize_for_spec_match(label).replace("/", " ").strip()
    for label in KNOWN_FLATTENED_SECTION_LABELS
    if normalize_for_spec_match(label)
}
KNOWN_FLATTENED_SPEC_LABEL_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?P<label>"
    + "|".join(
        re.escape(label)
        for label in sorted(
            (*KNOWN_FLATTENED_SPEC_LABELS, *KNOWN_FLATTENED_SECTION_LABELS),
            key=len,
            reverse=True,
        )
    )
    + r")(?:\s*[:*]\s*|\s+)",
    re.IGNORECASE,
)
# Một số label chỉ là metadata của hệ thống nên cần loại bỏ khi parse.
STRUCTURED_SPEC_SKIP_LABELS = {
    "ma_tbmt",
    "device_index",
    "device_label",
    "product_type",
    "supplier",
    "product_name",
    "model_hint",
    "datasheet_url",
    "datasheet_domain",
    "summary",
    "hs6_evidence",
    "icecat_product",
    "brand",
    "category",
    "source",
}
ICECAT_NEXT_DATA_MIN_ITEMS = 128
ICECAT_PDF_MIN_ITEMS = 128
NETWORK_SWITCH_MIN_ITEMS = 128
ICECAT_PDF_SECTION_LABELS = {
    "performance",
    "design",
    "camera",
    "image_sensor",
    "audio",
    "network",
    "storage",
    "ports_interfaces",
    "security",
    "lens_system",
    "night_vision",
    "video",
    "management_features",
    "power",
    "operational_conditions",
    "weight_dimensions",
    "packaging_data",
    "packaging_content",
}
STRUCTURED_SPEC_BOOLEAN_VALUE_MAP = {
    "✔": "Yes",
    "✓": "Yes",
    "×": "No",
    "✗": "No",
    "✘": "No",
}


@dataclass(frozen=True)
class StructuredDatasheetSpecEntry:
    label: str
    value: str
    normalized_label: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def extract_structured_datasheet_specs(
    datasheet_content: str | None,
    *,
    max_items: int = 32,
) -> list[StructuredDatasheetSpecEntry]:
    # Ưu tiên đọc theo luồng: normalize -> Icecat special case -> dòng thường
    # -> flattened fallback -> energy-label fallback.
    text = _normalize_datasheet_content(datasheet_content)
    if not text:
        return []
    effective_max_items = _resolve_structured_spec_max_items(text, max_items=max_items)

    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()
    icecat_entries = _extract_icecat_next_data_entries(text, max_items=effective_max_items)
    if icecat_entries:
        return icecat_entries
    icecat_pdf_entries = _extract_icecat_pdf_pipe_table_entries(text, max_items=effective_max_items)
    if icecat_pdf_entries:
        return icecat_pdf_entries

    switch_like_text = _looks_like_network_switch_text(text)

    for raw_line in text.splitlines():
        cleaned_line = _strip_content_prefixes(raw_line)
        if not cleaned_line:
            continue
        lowered = cleaned_line.lower()
        if any(lowered.startswith(prefix) for prefix in STRUCTURED_SPEC_SKIP_PREFIXES):
            continue
        for chunk in _split_field_chunks(cleaned_line):
            entry = _parse_structured_spec_entry(chunk)
            if entry is None:
                continue
            key = (entry.normalized_label, entry.value.lower())
            if key in seen:
                continue
            seen.add(key)
            output.append(entry)
            if len(output) >= effective_max_items:
                if switch_like_text and not _has_network_switch_core_entries(output):
                    break
                return output
    if len(output) <= 8:
        flattened_entries = _extract_known_flattened_entries(text, max_items=effective_max_items)
        for entry in flattened_entries:
            key = (entry.normalized_label, entry.value.lower())
            if key in seen:
                continue
            seen.add(key)
            output.append(entry)
            if len(output) >= effective_max_items:
                return output
    if not _has_network_switch_core_entries(output):
        sparse_network_switch_entries = _extract_sparse_network_switch_entries(text, max_items=effective_max_items)
        for entry in sparse_network_switch_entries:
            key = (entry.normalized_label, entry.value.lower())
            if key in seen:
                continue
            seen.add(key)
            output.append(entry)
            if len(output) >= effective_max_items:
                return output
    if not output:
        return _extract_energy_label_monitor_entries(text, max_items=effective_max_items)
    return output


def coerce_structured_datasheet_spec_entries(
    items,
    *,
    max_items: int = 32,
) -> list[StructuredDatasheetSpecEntry]:
    effective_max_items = max(1, int(max_items or 32))
    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        if not label or not value:
            continue
        entry = _parse_structured_spec_entry(f"{label}: {value}")
        if entry is None:
            continue
        key = (entry.normalized_label, entry.value.lower())
        if key in seen:
            continue
        seen.add(key)
        output.append(entry)
        if len(output) >= effective_max_items:
            break
    return output


def merge_structured_datasheet_spec_entries(
    primary_entries,
    secondary_entries,
    *,
    max_items: int = 32,
) -> list[StructuredDatasheetSpecEntry]:
    effective_max_items = max(1, int(max_items or 32))
    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()
    for entry in tuple(primary_entries or ()) + tuple(secondary_entries or ()):
        if not isinstance(entry, StructuredDatasheetSpecEntry):
            continue
        key = (entry.normalized_label, entry.value.lower())
        if key in seen:
            continue
        seen.add(key)
        output.append(entry)
        if len(output) >= effective_max_items:
            break
    return output


def build_structured_specs_content_hash(
    datasheet_content: str | None,
    *,
    extraction_profile: str = "rule",
) -> str:
    payload = {
        "version": STRUCTURED_SPECS_VERSION,
        "extraction_profile": str(extraction_profile or "rule").strip() or "rule",
        "datasheet_content": str(datasheet_content or "").strip(),
    }
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def serialize_structured_datasheet_specs(entries: list[StructuredDatasheetSpecEntry]) -> str:
    return json.dumps([entry.to_dict() for entry in entries], ensure_ascii=True, separators=(",", ":"))


def deserialize_structured_datasheet_specs(payload: str | None) -> list[dict[str, str]]:
    # Dữ liệu trong DB được lưu dưới dạng JSON list các dict label/value.
    if not payload:
        return []
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if not isinstance(decoded, list):
        return []
    output: list[dict[str, str]] = []
    for item in decoded:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value or not normalized_label:
            continue
        output.append(
            {
                "label": label,
                "value": value,
                "normalized_label": normalized_label,
            }
        )
    return output


def _normalize_datasheet_content(datasheet_content: str | None) -> str:
    # Chuẩn hóa xuống một format text ổn định trước khi tách spec.
    text = (datasheet_content or "").strip()
    if not text:
        return ""
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def _strip_content_prefixes(line: str) -> str:
    cleaned = re.sub(r"\s+", " ", (line or "").strip())
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    for prefix in STRUCTURED_SPEC_CONTENT_PREFIXES:
        if lowered.startswith(prefix):
            return cleaned[len(prefix) :].strip()
    return cleaned


def _split_field_chunks(line: str) -> list[str]:
    # Một số dòng có nhiều cặp "label: value" nên phải tách thành nhiều chunk.
    cleaned = re.sub(r"\s+", " ", (line or "").strip())
    if cleaned.count(":") < 2:
        return [cleaned] if cleaned else []

    matches = list(FIELD_CHUNK_PATTERN.finditer(cleaned))
    parts: list[str] = []
    if len(matches) > 1:
        for index, match in enumerate(matches):
            label = re.sub(r"\s+", " ", match.group("label") or "").strip()
            if not label:
                continue
            body_start = match.end()
            body_end = matches[index + 1].start() if index + 1 < len(matches) else len(cleaned)
            body = cleaned[body_start:body_end].strip(" \t,;")
            parts.append(f"{label}: {body}".strip() if body else f"{label}:")
    if len(parts) > 1:
        return parts

    first_label, remainder = (part.strip() for part in cleaned.split(":", 1))
    first_label = _trim_field_label(first_label)
    if not first_label or len(first_label.split()) > 3:
        return [cleaned]

    parts = []
    current_label = first_label
    remaining = remainder.strip()
    while remaining:
        match = FIELD_LABEL_FALLBACK_PATTERN.search(remaining)
        if match is None:
            parts.append(f"{current_label}: {remaining}".strip())
            break
        raw_label = re.sub(r"\s+", " ", match.group("label") or "").strip()
        trimmed_label = _trim_field_label(raw_label)
        adjusted_start = match.start()
        adjusted_end = match.end()
        if trimmed_label and trimmed_label != raw_label:
            raw_segment = remaining[match.start() : match.end()]
            trimmed_pattern = f"{trimmed_label}:"
            offset = raw_segment.find(trimmed_pattern)
            if offset >= 0:
                adjusted_start = match.start() + offset
                adjusted_end = adjusted_start + len(trimmed_pattern)
                while adjusted_end < len(remaining) and remaining[adjusted_end].isspace():
                    adjusted_end += 1
        value = remaining[:adjusted_start].strip(" \t,;")
        if value:
            parts.append(f"{current_label}: {value}".strip())
        current_label = trimmed_label or raw_label
        remaining = remaining[adjusted_end:].strip()
    return parts or [cleaned]


def _parse_structured_spec_entry(chunk: str) -> StructuredDatasheetSpecEntry | None:
    # Mỗi chunk phải đủ sạch thì mới giữ lại thành một spec có cấu trúc.
    cleaned = re.sub(r"\s+", " ", (chunk or "").strip()).strip(" -:|")
    if not cleaned or ":" not in cleaned:
        return None
    label, value = (part.strip() for part in cleaned.split(":", 1))
    label = _clean_structured_spec_label(label)
    value = _normalize_structured_spec_value(value)
    if not label or not value:
        return None
    if len(label) > 80 or len(value) > 400:
        return None
    normalized_value = normalize_for_spec_match(value)
    if not normalized_value or normalized_value in FIELD_VALUE_STOPWORDS:
        return None
    normalized_label = _normalize_label(label)
    if not normalized_label:
        return None
    if normalized_label in STRUCTURED_SPEC_SKIP_LABELS:
        return None
    return StructuredDatasheetSpecEntry(
        label=label,
        value=value,
        normalized_label=normalized_label,
    )


def _resolve_structured_spec_max_items(datasheet_content: str, *, max_items: int) -> int:
    resolved = max(1, int(max_items))
    if _looks_like_icecat_pdf_text(datasheet_content):
        return max(resolved, ICECAT_PDF_MIN_ITEMS)
    if _looks_like_network_switch_text(datasheet_content):
        return max(resolved, NETWORK_SWITCH_MIN_ITEMS)
    return resolved


def _looks_like_icecat_pdf_text(datasheet_content: str) -> bool:
    lowered = (datasheet_content or "").lower()
    if "publication date:" not in lowered or "product code:" not in lowered:
        return False
    if "catalog object cloud" in lowered or "disclaimer. the information published here" in lowered:
        return True
    return " | " in datasheet_content


def _looks_like_network_switch_text(datasheet_content: str) -> bool:
    lowered = (datasheet_content or "").lower()
    return bool(re.search(r"\b(?:network|ethernet)\s+switch(?:es)?\b", lowered)) or "line of switches" in lowered


def _extract_icecat_pdf_pipe_table_entries(
    datasheet_content: str,
    *,
    max_items: int,
) -> list[StructuredDatasheetSpecEntry]:
    if not _looks_like_icecat_pdf_text(datasheet_content) or "|" not in datasheet_content:
        return []

    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()
    for raw_line in datasheet_content.splitlines():
        cleaned_line = _strip_content_prefixes(raw_line)
        if "|" not in cleaned_line:
            continue
        cells = [
            re.sub(r"\s+", " ", cell).strip(" \t-")
            for cell in cleaned_line.split("|")
            if re.sub(r"\s+", " ", cell).strip(" \t-")
        ]
        if len(cells) < 2:
            continue
        while len(cells) >= 2 and len(cells) % 2 == 1 and _is_icecat_pdf_section_label(cells[0]):
            cells = cells[1:]
        while len(cells) >= 2 and len(cells) % 2 == 1 and _is_icecat_pdf_section_label(cells[-1]):
            cells = cells[:-1]
        if len(cells) < 2:
            continue
        for index in range(0, len(cells) - 1, 2):
            label = cells[index]
            value = cells[index + 1]
            if _is_icecat_pdf_section_label(label) or _is_icecat_pdf_section_label(value):
                continue
            entry = _parse_structured_spec_entry(f"{label}: {value}")
            if entry is None:
                continue
            key = (entry.normalized_label, entry.value.lower())
            if key in seen:
                continue
            seen.add(key)
            output.append(entry)
            if len(output) >= max(1, int(max_items)):
                return output
    return output


def _extract_icecat_next_data_entries(
    datasheet_content: str,
    *,
    max_items: int,
) -> list[StructuredDatasheetSpecEntry]:
    # Icecat trả JSON/Next.js payload riêng nên cần đường parse đặc biệt.
    stripped = (datasheet_content or "").strip()
    if not stripped.startswith("{") or '"pageProps"' not in stripped or '"featureGroups"' not in stripped:
        return []
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return []

    page_props = payload.get("props", {}).get("pageProps", {})
    if not isinstance(page_props, dict):
        return []
    data = page_props.get("data")
    if not isinstance(data, dict):
        return []

    feature_groups = data.get("featureGroups")
    if not isinstance(feature_groups, list):
        feature_groups = []

    output: list[StructuredDatasheetSpecEntry] = []
    effective_max_items = max(max(1, int(max_items)), ICECAT_NEXT_DATA_MIN_ITEMS)
    seen: set[tuple[str, str]] = set()
    for group in feature_groups:
        if not isinstance(group, dict):
            continue
        features = group.get("features")
        if not isinstance(features, list):
            continue
        for feature in features:
            if not isinstance(feature, dict):
                continue
            label = _normalize_icecat_scalar(feature.get("name"))
            value = _normalize_icecat_scalar(feature.get("value")) or _normalize_icecat_scalar(feature.get("rawValue"))
            if not label or not value:
                continue
            entry = _parse_structured_spec_entry(f"{label}: {value}")
            if entry is None:
                continue
            key = (entry.normalized_label, entry.value.lower())
            if key in seen:
                continue
            seen.add(key)
            output.append(entry)
            if len(output) >= effective_max_items:
                return output
    if output:
        return output

    general = data.get("general")
    if isinstance(general, dict):
        for label, key in (
            ("Product name", "title"),
            ("Model", "name"),
            ("Brand", "brandName"),
            ("Series", "series"),
            ("Product family", "familyName"),
        ):
            value = _normalize_icecat_scalar(general.get(key))
            if not value:
                continue
            entry = _parse_structured_spec_entry(f"{label}: {value}")
            if entry is None:
                continue
            key_tuple = (entry.normalized_label, entry.value.lower())
            if key_tuple in seen:
                continue
            seen.add(key_tuple)
            output.append(entry)
            if len(output) >= effective_max_items:
                return output
    return output


def _normalize_icecat_scalar(value) -> str:
    # Icecat payload có thể là scalar, list hoặc dict lồng nhau.
    if value is None:
        return ""
    if isinstance(value, str):
        return re.sub(r"\s+", " ", value).strip()
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        parts = [_normalize_icecat_scalar(item) for item in value]
        cleaned = [item for item in parts if item]
        return ", ".join(cleaned)
    if isinstance(value, dict):
        for key in ("value", "rawValue", "name", "label", "title", "text"):
            normalized = _normalize_icecat_scalar(value.get(key))
            if normalized:
                return normalized
    return ""


def _is_icecat_pdf_section_label(value: str) -> bool:
    normalized = _normalize_label(value)
    return normalized in ICECAT_PDF_SECTION_LABELS


def _extract_known_flattened_entries(
    datasheet_content: str,
    *,
    max_items: int,
) -> list[StructuredDatasheetSpecEntry]:
    # Fallback cho các datasheet bị dồn thành một chuỗi label/value liên tiếp.
    compact = re.sub(r"\s+", " ", (datasheet_content or "").strip())
    if not compact:
        return []
    matches = list(KNOWN_FLATTENED_SPEC_LABEL_PATTERN.finditer(compact))
    if len(matches) < 2:
        return []

    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()
    for index, match in enumerate(matches):
        label = re.sub(r"\s+", " ", match.group("label") or "").strip()
        if not label:
            continue
        body_start = match.end()
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(compact)
        normalized_label = _normalize_label(label)
        if normalized_label in KNOWN_FLATTENED_SECTION_LABEL_KEYS:
            continue
        value = _strip_flattened_section_label_noise(compact[body_start:body_end].strip(" \t,;:-"))
        if not value:
            continue
        entry = _parse_structured_spec_entry(f"{label}: {value}")
        if entry is None:
            continue
        key = (entry.normalized_label, entry.value.lower())
        if key in seen:
            continue
        seen.add(key)
        output.append(entry)
        if len(output) >= max(1, int(max_items)):
            return output
    return output


def _strip_flattened_section_label_noise(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(value or "").strip()).strip(" \t,;:-")
    if not cleaned:
        return ""

    previous = None
    while cleaned and cleaned != previous:
        previous = cleaned
        for section_label in KNOWN_FLATTENED_SECTION_LABELS:
            cleaned = re.sub(
                rf"^\s*{re.escape(section_label)}\s*[:;,-]?\s*",
                "",
                cleaned,
                flags=re.IGNORECASE,
            ).strip(" \t,;:-")
            cleaned = re.sub(
                rf"\s+{re.escape(section_label)}\s*$",
                "",
                cleaned,
                flags=re.IGNORECASE,
            ).strip(" \t,;:-")
    return cleaned


def _extract_sparse_network_switch_entries(
    datasheet_content: str,
    *,
    max_items: int,
) -> list[StructuredDatasheetSpecEntry]:
    compact = re.sub(r"\s+", " ", (datasheet_content or "").strip())
    if not compact:
        return []
    lowered = compact.lower()
    if not re.search(r"\b(?:ethernet\s+)?switch(?:es)?\b", lowered) and "line of switches" not in lowered:
        return []

    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()

    def append_entry(label: str, value: str) -> None:
        entry = _parse_structured_spec_entry(f"{label}: {value}")
        if entry is None:
            return
        key = (entry.normalized_label, entry.value.lower())
        if key in seen:
            return
        seen.add(key)
        output.append(entry)

    switch_layer = _infer_sparse_switch_layer(compact)
    if switch_layer:
        append_entry("Switch layer", switch_layer)
    port_count = _infer_sparse_switch_port_count(compact)
    if port_count:
        append_entry("Ethernet ports quantity", port_count)
    switching_capacity = _infer_sparse_switching_capacity(compact)
    if switching_capacity:
        append_entry("Switching capacity", switching_capacity)
    return output[: max(1, int(max_items))]


def _infer_sparse_switch_layer(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    lowered = compact.lower()
    if "l2/l3" in lowered or (re.search(r"\bl2\b", lowered) and re.search(r"\bl3\b", lowered)) or ("layer 2" in lowered and "layer 3" in lowered):
        return "L2/L3"
    if "l2+" in lowered or "layer 2+" in lowered:
        return "L2+"
    if "layer 3" in lowered or re.search(r"\bl3\b", lowered):
        return "L3"
    if "unmanaged" in lowered:
        return "Unmanaged"
    if "managed" in lowered:
        return "Managed"
    return ""


def _infer_sparse_switch_port_count(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()

    quantity_match = re.search(
        r"(?:basic switching rj-45 ethernet ports quantity|ethernet ports quantity|sfp\+? module slots quantity)[^0-9]{0,12}(\d{1,3})",
        compact,
        re.IGNORECASE,
    )
    if quantity_match:
        return quantity_match.group(1)

    port_title_match = re.search(r"\b(\d{1,3})\s*(?:-| )?port\b[^.]{0,80}\bswitch\b", compact, re.IGNORECASE)
    if port_title_match:
        return port_title_match.group(1)

    copper_counts = [
        int(match.group(1))
        for match in re.finditer(
            r"\b(\d{1,3})\s*[x×]\s*(?:10/100/1000(?:base-t|mbps)?|10/100(?:base-t|mbps)?|gigabit ethernet|gigabit|rj45|poe\+\+|poe\+|poe)\b",
            compact,
            re.IGNORECASE,
        )
    ]
    if copper_counts:
        total = sum(copper_counts)
        if 1 <= total <= 256:
            return str(total)

    module_match = re.search(r"\b(?:xem\d?[- ])?(\d{1,3})xs\b", compact, re.IGNORECASE)
    if module_match:
        return module_match.group(1)
    return ""


def _infer_sparse_switching_capacity(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = re.search(
        r"(?:switching capacity|switch capacity|backplane bandwidth)[^0-9]{0,12}(\d+(?:[.,]\d+)?)\s*(Tbit/s|Tbps|Gbit/s|Gbps|Mbit/s|Mbps)",
        compact,
        re.IGNORECASE,
    )
    if not match:
        return ""
    numeric = match.group(1).replace(",", ".")
    unit = match.group(2)
    return f"{numeric} {unit}"


def _has_network_switch_core_entries(entries: list[StructuredDatasheetSpecEntry]) -> bool:
    return any(
        entry.normalized_label
        in {
            "switch_type",
            "switch_layer",
            "ethernet_ports_quantity",
            "basic_switching_rj_45_ethernet_ports_quantity",
            "sfp_module_slots_quantity",
            "mac_address_table",
            "switching_capacity",
            "backplane_bandwidth",
        }
        for entry in entries
    )


def _extract_energy_label_monitor_entries(
    datasheet_content: str,
    *,
    max_items: int,
) -> list[StructuredDatasheetSpecEntry]:
    # Một số nhãn năng lượng tách theo format riêng, nên cần fallback riêng.
    compact = re.sub(r"\s+", " ", (datasheet_content or "").strip())
    if not compact:
        return []

    consumptions = [match.group(0).strip() for match in ENERGY_LABEL_CONSUMPTION_PATTERN.finditer(compact)]
    resolution_match = ENERGY_LABEL_RESOLUTION_PATTERN.search(compact)
    diagonal_match = ENERGY_LABEL_DIAGONAL_PATTERN.search(compact)

    candidates: list[str] = []
    if consumptions:
        candidates.append(f"Energy consumption (SDR): {consumptions[0]}")
        if len(consumptions) > 1 and consumptions[1] != consumptions[0]:
            candidates.append(f"Energy consumption (HDR): {consumptions[1]}")
    if resolution_match is not None:
        candidates.append(
            f"Display resolution: {resolution_match.group('width')} x {resolution_match.group('height')} px"
        )
    if diagonal_match is not None:
        candidates.append(
            f"Display diagonal: {diagonal_match.group('cm')} cm ({diagonal_match.group('inch')} in)"
        )

    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()
    for candidate in candidates:
        entry = _parse_structured_spec_entry(candidate)
        if entry is None:
            continue
        key = (entry.normalized_label, entry.value.lower())
        if key in seen:
            continue
        seen.add(key)
        output.append(entry)
        if len(output) >= max(1, int(max_items)):
            return output
    return output


def _clean_structured_spec_label(label: str) -> str:
    cleaned = re.sub(r"\s+", " ", (label or "").strip()).strip(" -:|")
    cleaned = re.sub(r"\s*\*\s*$", "", cleaned).strip()
    return cleaned


def _normalize_structured_spec_value(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", (value or "").strip()).strip(" -:|")
    return STRUCTURED_SPEC_BOOLEAN_VALUE_MAP.get(cleaned, cleaned)


def _normalize_label(label: str) -> str:
    # Label cuối cùng được đưa về snake_case đơn giản để downstream dùng lại.
    normalized = normalize_for_spec_match(label)
    if not normalized:
        return ""
    normalized = normalized.replace("/", " ")
    normalized = re.sub(r"[^a-z0-9 ]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized or len(normalized) > 80:
        return ""
    return normalized.replace(" ", "_")


def _trim_field_label(label: str) -> str:
    words = [word for word in re.split(r"\s+", (label or "").strip()) if word]
    if not words:
        return ""
    trimmed = [words[-1]]
    for word in reversed(words[:-1]):
        if len(trimmed) >= 3:
            break
        if not _looks_like_field_label_token(word):
            break
        trimmed.insert(0, word)
    return " ".join(trimmed).strip()


def _looks_like_field_label_token(token: str) -> bool:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "", token or "").strip()
    if not cleaned or cleaned.isdigit():
        return False
    lowered = cleaned.lower()
    if lowered in FIELD_LABEL_TOKENS:
        return True
    if cleaned.isupper() and len(cleaned) <= 8:
        return True
    return False
