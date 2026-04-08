"""Bộ quy tắc chuẩn hóa thông số datasheet theo từng loại sản phẩm."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from src.services.datasheet_relevance import normalize_for_spec_match

# Version của schema chuẩn hóa để hash và dữ liệu lưu DB có thể đổi theo từng lần
# nâng cấp bộ quy tắc.
NORMALIZED_SPECS_VERSION = 1


# Mỗi datasheet được chuẩn hóa theo một schema riêng cho từng nhóm sản phẩm.
@dataclass(frozen=True)
class NormalizedSpecFieldDefinition:
    field_name: str
    display_label: str
    value_kind: str
    canonical_unit: str | None = None
    comparator: str = "exact"
    aliases: tuple[str, ...] = ()
    required: bool = False
    description: str = ""


@dataclass(frozen=True)
class NormalizedDatasheetSpecEntry:
    field_name: str
    display_label: str
    value: str
    normalized_value: str
    value_kind: str
    comparator: str
    unit: str | None = None
    source_label: str | None = None
    required: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return {key: value for key, value in payload.items() if value not in (None, "", False)}


# Schema chuẩn hóa theo từng nhóm sản phẩm. Mỗi nhóm chỉ giữ các field thật sự
# hữu ích cho việc match/relevance sau này.
MONITOR_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="screen_size_inch",
        display_label="Screen Size",
        value_kind="number",
        canonical_unit="inch",
        comparator="numeric_exactish",
        aliases=("screen size", "display size", "diagonal", "display diagonal", "panel size", "inch"),
        required=True,
        description="Primary panel diagonal used for direct size matching.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="resolution",
        display_label="Resolution",
        value_kind="enum",
        comparator="exact",
        aliases=("resolution", "native resolution", "max resolution", "display resolution", "uhd", "4k", "fhd", "qhd"),
        required=True,
        description="Canonical display resolution such as 3840 x 2160.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="brightness_nits",
        display_label="Brightness",
        value_kind="number",
        canonical_unit="nits",
        comparator="numeric_min",
        aliases=("brightness", "display brightness", "luminance", "cd/m2", "cd/m^2", "nits"),
        description="Panel brightness normalized to nits for threshold comparisons.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="refresh_rate_hz",
        display_label="Refresh Rate",
        value_kind="number",
        canonical_unit="Hz",
        comparator="numeric_min",
        aliases=("refresh rate", "vertical frequency", "native refresh", "hz"),
        description="Refresh capability used for video wall and desktop monitor checks.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="response_time_ms",
        display_label="Response Time",
        value_kind="number",
        canonical_unit="ms",
        comparator="numeric_max",
        aliases=("response time", "gtg", "ms"),
        description="Optional performance field for gaming or signage requirements.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="panel_type",
        display_label="Panel Type",
        value_kind="enum",
        comparator="token_overlap",
        aliases=("panel type", "display technology", "ips", "va", "tn", "oled"),
        description="Panel technology for image quality and use-case filtering.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="contrast_ratio",
        display_label="Contrast Ratio",
        value_kind="text",
        comparator="contains",
        aliases=("contrast ratio", "static contrast ratio"),
        description="Stored as text initially because vendor formats vary.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="aspect_ratio",
        display_label="Aspect Ratio",
        value_kind="enum",
        comparator="exact",
        aliases=("aspect ratio", "native aspect ratio"),
        description="Useful when wide-format monitors are requested explicitly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="hdmi_ports",
        display_label="HDMI Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("hdmi", "hdmi ports", "hdmi input", "inputs hdmi"),
        description="Count of HDMI inputs when the datasheet exposes them clearly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="displayport_ports",
        display_label="DisplayPort Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("displayport", "display port", "dp", "displayport input"),
        description="Count of DisplayPort inputs or outputs when relevant.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="usb_c_ports",
        display_label="USB-C Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("usb-c", "type-c", "usb c", "usb-c input"),
        description="Count of USB-C ports used in workstation and docking scenarios.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="vesa_mount",
        display_label="VESA Mount",
        value_kind="text",
        comparator="contains",
        aliases=("vesa", "vesa mount", "wall mount", "mounting"),
        description="Mounting pattern such as 100 x 100 mm.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="touch_support",
        display_label="Touch Support",
        value_kind="boolean",
        comparator="exact",
        aliases=("touch", "touchscreen", "touch support", "pcap", "multi-touch"),
        description="Boolean-friendly field for touch displays and kiosks.",
    ),
)

CAMERA_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="sensor_format",
        display_label="Sensor",
        value_kind="text",
        comparator="contains",
        aliases=("image sensor", "sensor", "cmos"),
        required=True,
        description="Sensor format such as 1/2.8 inch CMOS.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="resolution",
        display_label="Resolution",
        value_kind="enum",
        comparator="exact",
        aliases=("resolution", "max resolution", "4mp", "8mp", "2mp"),
        required=True,
        description="Canonical camera resolution or megapixel class.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="min_illumination_lux",
        display_label="Min Illumination",
        value_kind="number",
        canonical_unit="lux",
        comparator="numeric_max",
        aliases=("min illumination", "illumination", "lux", "do nhay sang"),
        description="Lowest usable illumination level in lux.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="focal_length_mm",
        display_label="Focal Length",
        value_kind="number",
        canonical_unit="mm",
        comparator="numeric_exactish",
        aliases=("lens", "focal length", "fixed lens", "do dai tieu cu"),
        description="Lens focal length when clearly exposed as a millimeter value.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="ir_range_m",
        display_label="IR Range",
        value_kind="number",
        canonical_unit="m",
        comparator="numeric_min",
        aliases=("ir range", "infrared", "hong ngoai", "smart ir"),
        description="Infrared illumination distance in meters.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="frame_rate_fps",
        display_label="Frame Rate",
        value_kind="number",
        canonical_unit="fps",
        comparator="numeric_min",
        aliases=("frame rate", "fps", "toc do khung hinh"),
        description="Maximum supported frame rate.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="wdr_support",
        display_label="WDR",
        value_kind="boolean",
        comparator="exact",
        aliases=("wdr", "wide dynamic range", "chong nguoc sang"),
        description="Whether the camera advertises WDR support.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="poe_support",
        display_label="PoE",
        value_kind="boolean",
        comparator="exact",
        aliases=("poe", "power over ethernet", "802.3af", "802.3at"),
        description="Whether the camera supports PoE power delivery.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="protection_rating",
        display_label="Protection",
        value_kind="text",
        comparator="contains",
        aliases=("protection", "ip66", "ip67", "ik10", "ik08"),
        description="Ingress and vandal ratings such as IP67 / IK10.",
    ),
)

SERVER_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="cpu_model",
        display_label="CPU",
        value_kind="text",
        comparator="contains",
        aliases=("cpu", "processor", "xeon", "epyc"),
        required=True,
        description="Primary processor family or model.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="memory_ram_gb",
        display_label="Memory",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("memory", "internal memory", "ram", "ddr4", "ddr5"),
        required=True,
        description="Installed memory normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_capacity_gb",
        display_label="Storage Capacity",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("total storage capacity", "storage capacity", "hdd", "ssd", "nvme"),
        description="Total storage capacity normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_type",
        display_label="Storage Type",
        value_kind="enum",
        comparator="token_overlap",
        aliases=("storage media", "ssd", "hdd", "nvme", "sas", "sata"),
        description="Primary storage medium such as SSD or HDD.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="form_factor",
        display_label="Form Factor",
        value_kind="text",
        comparator="contains",
        aliases=("form factor", "chassis type", "rack", "tower", "1u", "2u"),
        description="Server chassis form factor such as Rack (1U) or Tower.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="power_supply_w",
        display_label="Power Supply",
        value_kind="number",
        canonical_unit="W",
        comparator="numeric_min",
        aliases=("power supply", "power", "watt"),
        description="Nominal power supply capacity in watts.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="operating_system",
        display_label="Operating System",
        value_kind="text",
        comparator="contains",
        aliases=("operating system", "os", "windows server"),
        description="Installed or supported operating system.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="warranty_months",
        display_label="Warranty",
        value_kind="number",
        canonical_unit="months",
        comparator="numeric_min",
        aliases=("warranty", "warranty period", "bao hanh"),
        description="Warranty duration normalized to months.",
    ),
)


NORMALIZED_SPEC_SCHEMA_BY_PRODUCT_TYPE: dict[str, tuple[NormalizedSpecFieldDefinition, ...]] = {
    "Monitor": MONITOR_NORMALIZED_SPEC_FIELDS,
    "Camera": CAMERA_NORMALIZED_SPEC_FIELDS,
    "Server": SERVER_NORMALIZED_SPEC_FIELDS,
}


# Các pattern dùng chung để bóc tách số đo, đơn vị và các giá trị chuẩn hóa.
_NUMBER_PATTERN = re.compile(r"\d+(?:[.,]\d+)?")
_RESOLUTION_PATTERN = re.compile(r"(?P<width>\d{3,5})\s*[x×]\s*(?P<height>\d{3,5})", re.IGNORECASE)
_RATIO_PATTERN = re.compile(r"\b\d{1,3}\s*:\s*\d{1,3}\b")
_VESA_PATTERN = re.compile(r"\b\d{2,4}\s*[x×]\s*\d{2,4}\s*mm\b", re.IGNORECASE)
_PANEL_TYPE_TOKENS = ("ips", "va", "tn", "oled", "qled")
_SENSOR_PATTERN = re.compile(r"\b\d+\s*/\s*\d+(?:[.,]\d+)?\s*(?:inch|in\b|\"|”)?", re.IGNORECASE)
_MEGAPIXEL_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*mp\b", re.IGNORECASE)
_LUX_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*lux\b", re.IGNORECASE)
_MM_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*mm\b", re.IGNORECASE)
_METER_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:m|meter|met)\b", re.IGNORECASE)
_FPS_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*fps\b", re.IGNORECASE)
_DB_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*d[bB]\b")
_PROTECTION_TOKEN_PATTERN = re.compile(r"\b(?:IP\d{2,3}|IK\d{2})\b", re.IGNORECASE)
_CAPACITY_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(tb|gb|mb)\b", re.IGNORECASE)
_MULTIPLIED_CAPACITY_PATTERN = re.compile(r"(\d+)\s*x\s*(\d+(?:[.,]\d+)?)\s*(tb|gb|mb)\b", re.IGNORECASE)
_POWER_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*w\b", re.IGNORECASE)
_YEAR_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:years?|year\(s\)|nam|năm)\b", re.IGNORECASE)
_MONTH_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:months?|month\(s\)|thang|tháng)\b", re.IGNORECASE)
_RESOLUTION_NAME_MAP = {
    "full hd": "1920 x 1080",
    "fhd": "1920 x 1080",
    "uhd": "3840 x 2160",
    "4k": "3840 x 2160",
    "qhd": "2560 x 1440",
    "wqhd": "3440 x 1440",
    "hd": "1366 x 768",
    "8mp": "8 MP",
    "6mp": "6 MP",
    "5mp": "5 MP",
    "4mp": "4 MP",
    "3mp": "3 MP",
    "2mp": "2 MP",
}
_TRUE_TOKENS = ("yes", "supported", "true", "touch", "touchscreen", "pcap", "multi touch", "multi-touch")
_FALSE_TOKENS = ("no", "unsupported", "false", "non-touch", "non touch")


# Các helper public này là lớp API mỏng để những service khác lấy schema,
# kiểm tra khả năng hỗ trợ và serialize/deserialize dữ liệu chuẩn hóa.
def get_normalized_spec_fields(product_type: str | None) -> tuple[NormalizedSpecFieldDefinition, ...]:
    normalized_type = str(product_type or "").strip()
    if not normalized_type:
        return ()
    return NORMALIZED_SPEC_SCHEMA_BY_PRODUCT_TYPE.get(normalized_type, ())


def supports_normalized_specs(product_type: str | None) -> bool:
    return bool(get_normalized_spec_fields(product_type))


def list_normalized_field_names(product_type: str | None) -> tuple[str, ...]:
    return tuple(item.field_name for item in get_normalized_spec_fields(product_type))


def serialize_normalized_datasheet_specs(entries: list[NormalizedDatasheetSpecEntry]) -> str:
    return json.dumps([entry.to_dict() for entry in entries], ensure_ascii=True, separators=(",", ":"))


def deserialize_normalized_datasheet_specs(payload: str | None) -> list[dict[str, Any]]:
    if not payload:
        return []
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if not isinstance(decoded, list):
        return []
    output: list[dict[str, Any]] = []
    for item in decoded:
        if not isinstance(item, dict):
            continue
        field_name = str(item.get("field_name") or "").strip()
        display_label = str(item.get("display_label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_value = str(item.get("normalized_value") or "").strip()
        value_kind = str(item.get("value_kind") or "").strip()
        comparator = str(item.get("comparator") or "").strip()
        unit = str(item.get("unit") or "").strip() or None
        source_label = str(item.get("source_label") or "").strip() or None
        required = bool(item.get("required"))
        if not field_name or not display_label or not value or not normalized_value or not value_kind or not comparator:
            continue
        payload_item = {
            "field_name": field_name,
            "display_label": display_label,
            "value": value,
            "normalized_value": normalized_value,
            "value_kind": value_kind,
            "comparator": comparator,
        }
        if unit:
            payload_item["unit"] = unit
        if source_label:
            payload_item["source_label"] = source_label
        if required:
            payload_item["required"] = True
        output.append(payload_item)
    return output


def build_normalized_specs_content_hash(
    *,
    product_type: str | None,
    structured_specs: list[dict[str, str]] | None,
) -> str:
    # Hash này giúp phát hiện khi nội dung chuẩn hóa đổi mà không cần so sánh
    # từng field thủ công.
    payload = {
        "version": NORMALIZED_SPECS_VERSION,
        "product_type": str(product_type or "").strip(),
        "structured_specs": [
            {
                "label": str(item.get("label") or "").strip(),
                "value": str(item.get("value") or "").strip(),
                "normalized_label": str(item.get("normalized_label") or "").strip(),
            }
            for item in (structured_specs or [])
            if isinstance(item, dict)
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    import hashlib

    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def extract_normalized_structured_specs(
    *,
    product_type: str | None,
    structured_specs: list[dict[str, str]] | None,
) -> list[NormalizedDatasheetSpecEntry]:
    # Từ structured specs, chọn bộ extractor phù hợp với product_type.
    normalized_type = str(product_type or "").strip()
    entries = [item for item in (structured_specs or []) if isinstance(item, dict)]
    if not normalized_type or not entries or not supports_normalized_specs(normalized_type):
        return []
    if normalized_type == "Monitor":
        return _extract_monitor_normalized_specs(entries)
    if normalized_type == "Camera":
        return _extract_camera_normalized_specs(entries)
    if normalized_type == "Server":
        return _extract_server_normalized_specs(entries)
    return []


def extract_normalized_datasheet_specs(
    *,
    product_type: str | None,
    structured_specs: list[dict[str, str]] | None,
) -> list[NormalizedDatasheetSpecEntry]:
    # Datasheet đã ở dạng label/value có cấu trúc nên đi thẳng vào tầng
    # structured -> normalized dùng chung.
    return extract_normalized_structured_specs(
        product_type=product_type,
        structured_specs=structured_specs,
    )


# Ba hàm dưới đây là extractor chính cho từng nhóm thiết bị.
# Mỗi hàm duyệt structured specs, chấm điểm candidate và giữ kết quả tốt nhất
# cho từng field.
def _extract_monitor_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in MONITOR_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_value = normalize_for_spec_match(value)
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")

        if normalized_label in {"display_diagonal", "screen_size"} or "diagonal" in normalized_label_text:
            parsed = _parse_screen_size_inch(value)
            if parsed:
                add("screen_size_inch", value, parsed, source_label=label, priority=100)

        if normalized_label in {"display_resolution", "resolution", "native_resolution", "hd_type"} or "resolution" in normalized_label_text or "hd type" in normalized_label_text:
            parsed = _parse_resolution(value)
            if parsed:
                priority = 100 if _RESOLUTION_PATTERN.search(value) else 70
                add("resolution", value, parsed, source_label=label, priority=priority)

        if "brightness" in normalized_label_text or "luminance" in normalized_label_text:
            parsed = _parse_numeric_value(value, unit_tokens=("nits", "nit", "cd/m", "cd/m2", "cd/m^2"))
            if parsed:
                add("brightness_nits", value, parsed, unit="nits", source_label=label, priority=100)

        if "refresh" in normalized_label_text or normalized_label in {"vertical_frequency", "maximum_refresh_rate"}:
            parsed = _parse_numeric_value(value, unit_tokens=("hz",))
            if parsed:
                add("refresh_rate_hz", value, parsed, unit="Hz", source_label=label, priority=100)

        if "response_time" in normalized_label or normalized_label_text == "response time":
            parsed = _parse_numeric_value(value, unit_tokens=("ms",))
            if parsed:
                add("response_time_ms", value, parsed, unit="ms", source_label=label, priority=100)

        if normalized_label in {"panel_type", "display_technology", "display_type"} or "panel type" in normalized_label_text or "display technology" in normalized_label_text:
            parsed = _parse_panel_type(value)
            if parsed:
                add("panel_type", value, parsed, source_label=label, priority=100)

        if "contrast ratio" in normalized_label_text:
            parsed = _parse_ratio(value)
            if parsed:
                add("contrast_ratio", value, parsed, source_label=label, priority=100)

        if "aspect ratio" in normalized_label_text:
            parsed = _parse_ratio(value)
            if parsed:
                add("aspect_ratio", value, parsed, source_label=label, priority=100)

        if normalized_label in {"hdmi_ports_quantity", "hdmi_ports"} or normalized_label.startswith("hdmi"):
            parsed = _parse_port_count(value)
            if parsed:
                add("hdmi_ports", value, parsed, unit="ports", source_label=label, priority=100)

        if normalized_label in {"displayports_quantity", "displayport_ports_quantity", "displayport_ports"} or "displayport" in normalized_label_text:
            parsed = _parse_port_count(value)
            if parsed:
                add("displayport_ports", value, parsed, unit="ports", source_label=label, priority=100)

        if "usb c" in normalized_label_text or normalized_label in {"usb_type_c", "usb_c_ports"}:
            parsed = _parse_port_count(value)
            if parsed:
                add("usb_c_ports", value, parsed, unit="ports", source_label=label, priority=100)

        if "vesa" in normalized_label_text or "mount" in normalized_label_text:
            parsed = _parse_vesa_mount(value)
            if parsed:
                add("vesa_mount", value, parsed, source_label=label, priority=90)

        if "touch" in normalized_label_text or normalized_label == "touchscreen":
            parsed = _parse_boolean(value)
            if parsed is not None:
                add("touch_support", value, parsed, source_label=label, priority=100 if parsed == "true" else 80)

        if "ips" in normalized_value or "va" in normalized_value or "tn" in normalized_value or "oled" in normalized_value or "qled" in normalized_value:
            parsed = _parse_panel_type(value)
            if parsed:
                add("panel_type", value, parsed, source_label=label, priority=60)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_camera_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in CAMERA_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_value = normalize_for_spec_match(value)
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")

        if normalized_label in {"image_sensor", "sensor"} or "image sensor" in normalized_label_text or normalized_label_text == "cam bien":
            parsed = _parse_sensor_format(value)
            if parsed:
                add("sensor_format", value, parsed, source_label=label, priority=100)

        if normalized_label in {"resolution", "max_resolution"} or "resolution" in normalized_label_text or "do phan giai" in normalized_label_text:
            parsed = _parse_camera_resolution(value)
            if parsed:
                add("resolution", value, parsed, source_label=label, priority=100)

        if normalized_label in {"min_illumination"} or "illumination" in normalized_label_text or "do nhay sang" in normalized_label_text:
            parsed = _parse_lux_value(value)
            if parsed:
                add("min_illumination_lux", value, parsed, unit="lux", source_label=label, priority=100)

        if normalized_label in {"lens_fov", "focal_length"} or "focal" in normalized_label_text or "tieu cu" in normalized_label_text or "lens" in normalized_label_text:
            parsed = _parse_millimeter_value(value)
            if parsed:
                add("focal_length_mm", value, parsed, unit="mm", source_label=label, priority=90)

        if normalized_label in {"ir_range"} or normalized_label_text.startswith("ir") or "hong ngoai" in normalized_label_text:
            parsed = _parse_meter_value(value)
            if parsed:
                add("ir_range_m", value, parsed, unit="m", source_label=label, priority=100)

        if normalized_label in {"frame_rate"} or "frame rate" in normalized_label_text or "toc do khung hinh" in normalized_label_text:
            parsed = _parse_fps_value(value)
            if parsed:
                add("frame_rate_fps", value, parsed, unit="fps", source_label=label, priority=100)

        if normalized_label == "wdr" or "wdr" in normalized_label_text or "wide dynamic range" in normalized_value or "chong nguoc sang" in normalized_label_text:
            parsed = _parse_camera_boolean(value, truthy_tokens=("wdr", "digital wdr", "true", "yes"))
            if parsed is not None:
                add("wdr_support", value, parsed, source_label=label, priority=100 if parsed == "true" else 70)

        if normalized_label in {"poe_standard"} or "poe" in normalized_label_text or "power over ethernet" in normalized_value:
            parsed = _parse_camera_boolean(value, truthy_tokens=("poe", "802.3af", "802.3at", "802.3bt", "true", "yes"))
            if parsed is not None:
                add("poe_support", value, parsed, source_label=label, priority=100 if parsed == "true" else 70)

        if normalized_label in {"protection_rating"} or "protection" in normalized_label_text or "ip67" in normalized_value or "ik10" in normalized_value:
            parsed = _parse_protection_rating(value)
            if parsed:
                add("protection_rating", value, parsed, source_label=label, priority=100)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_server_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in SERVER_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")
        normalized_value = normalize_for_spec_match(value)

        if normalized_label == "cpu" or "processor" in normalized_label_text or normalized_label_text == "cpu":
            parsed = _parse_cpu_model(value)
            if parsed:
                priority = 100 if "model" in normalized_label_text or normalized_label == "cpu" else 70
                add("cpu_model", value, parsed, source_label=label, priority=priority)

        if normalized_label == "memory" or "memory" in normalized_label_text or normalized_label_text == "ram":
            if "maximum internal memory" in normalized_label_text or "supported memory" in normalized_label_text:
                pass
            else:
                parsed = _parse_capacity_gb(value)
                if parsed:
                    add("memory_ram_gb", value, parsed, unit="GB", source_label=label, priority=100)

        if (
            normalized_label in {"storage_capacity", "hard_disks"}
            or normalized_label_text in {"storage capacity", "hard disks", "storage media"}
            or "storage capacity" in normalized_label_text
            or "storage" in normalized_label_text
            or normalized_label_text in {"ssd", "hdd", "nvme"}
        ):
            parsed_capacity = _parse_capacity_gb(value)
            if parsed_capacity:
                priority = 100 if "total storage capacity" in normalized_label_text or normalized_label == "storage_capacity" else 70
                add("storage_capacity_gb", value, parsed_capacity, unit="GB", source_label=label, priority=priority)
            parsed_type = _parse_storage_type(value)
            if parsed_type:
                type_priority = 100 if "storage media" in normalized_label_text else 80
                add("storage_type", value, parsed_type, source_label=label, priority=type_priority)

        if normalized_label == "form_factor" or "form factor" in normalized_label_text or "chassis type" in normalized_label_text or "rack" in normalized_value or "tower" in normalized_value:
            parsed = _parse_form_factor(value)
            if parsed:
                add("form_factor", value, parsed, source_label=label, priority=100)

        if normalized_label == "power" or "power" in normalized_label_text:
            parsed = _parse_power_watts(value)
            if parsed:
                add("power_supply_w", value, parsed, unit="W", source_label=label, priority=100)

        if normalized_label == "window" or "operating system" in normalized_label_text or normalized_label_text == "os":
            parsed = _parse_operating_system(value)
            if parsed:
                add("operating_system", value, parsed, source_label=label, priority=100)

        if normalized_label == "warranty" or "warranty" in normalized_label_text or "bao hanh" in normalized_label_text:
            parsed = _parse_warranty_months(value)
            if parsed:
                add("warranty_months", value, parsed, unit="months", source_label=label, priority=100)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _parse_screen_size_inch(value: str) -> str:
    # Ưu tiên inch; nếu datasheet cho cm thì đổi sang inch để chuẩn hóa.
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""
    inch_match = re.search(r"(\d{1,3}(?:[.,]\d+)?)\s*(?:inch|in\b|\"|″)", compact, re.IGNORECASE)
    if inch_match:
        return _normalize_decimal(inch_match.group(1))
    cm_match = re.search(r"(\d{2,3}(?:[.,]\d+)?)\s*cm\b", compact, re.IGNORECASE)
    if cm_match:
        cm_value = float(cm_match.group(1).replace(",", "."))
        inches = round(cm_value / 2.54, 1)
        return _normalize_decimal(str(inches))
    return ""


def _parse_resolution(value: str) -> str:
    # Chấp nhận cả dạng 1920 x 1080 và tên thương mại như FHD/UHD.
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""
    match = _RESOLUTION_PATTERN.search(compact)
    if match:
        return f"{match.group('width')} x {match.group('height')}"
    lowered = normalize_for_spec_match(compact)
    for token, canonical in _RESOLUTION_NAME_MAP.items():
        if token in lowered:
            return canonical
    return ""


def _parse_camera_resolution(value: str) -> str:
    parsed = _parse_resolution(value)
    if parsed:
        return parsed
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = _MEGAPIXEL_PATTERN.search(compact)
    if not match:
        return ""
    return match.group(0).upper().replace(" ", "")


def _parse_numeric_value(value: str, *, unit_tokens: tuple[str, ...]) -> str:
    # Helper chung cho các field số có đơn vị đi kèm.
    compact = normalize_for_spec_match(value)
    if not compact:
        return ""
    if unit_tokens:
        for token in unit_tokens:
            token_pattern = re.escape(normalize_for_spec_match(token))
            match = re.search(rf"(\d+(?:[.,]\d+)?)\s*{token_pattern}", compact)
            if match:
                return _normalize_decimal(match.group(1))
    generic = _NUMBER_PATTERN.search(compact)
    if generic:
        return _normalize_decimal(generic.group(0))
    return ""


def _parse_sensor_format(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = _SENSOR_PATTERN.search(compact)
    if not match:
        return ""
    output = match.group(0).replace("”", '"')
    if not any(token in output.lower() for token in ('"', "inch", "in")):
        output = f'{output}"'
    return output.replace(" ", "")


def _parse_lux_value(value: str) -> str:
    # Lấy mức lux nhỏ nhất hợp lệ để ưu tiên độ nhạy sáng tốt hơn.
    numeric_values: list[float] = []
    for match in _LUX_PATTERN.finditer(value or ""):
        try:
            numeric_values.append(float(match.group(1).replace(",", ".")))
        except ValueError:
            continue
    if not numeric_values:
        return ""
    positive_values = [item for item in numeric_values if item > 0]
    target = min(positive_values) if positive_values else min(numeric_values)
    return _normalize_decimal(str(target))


def _parse_millimeter_value(value: str) -> str:
    match = _MM_PATTERN.search(value or "")
    if not match:
        return ""
    return _normalize_decimal(match.group(1))


def _parse_meter_value(value: str) -> str:
    # Với khoảng IR, chọn giá trị lớn nhất vì đó là tầm hỗ trợ tối đa.
    numeric_values: list[float] = []
    for match in _METER_PATTERN.finditer(value or ""):
        try:
            numeric_values.append(float(match.group(1).replace(",", ".")))
        except ValueError:
            continue
    if not numeric_values:
        return ""
    return _normalize_decimal(str(max(numeric_values)))


def _parse_fps_value(value: str) -> str:
    match = _FPS_PATTERN.search(value or "")
    if match:
        return _normalize_decimal(match.group(1))
    return _parse_numeric_value(value, unit_tokens=())


def _parse_ratio(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = _RATIO_PATTERN.search(compact)
    return match.group(0).replace(" ", "") if match else ""


def _parse_panel_type(value: str) -> str:
    lowered = normalize_for_spec_match(value)
    for token in _PANEL_TYPE_TOKENS:
        if token in lowered:
            return token.upper() if token != "oled" else "OLED"
    return ""


def _parse_port_count(value: str) -> str:
    compact = normalize_for_spec_match(value)
    if not compact:
        return ""
    if compact in {"yes", "supported"}:
        return "1"
    match = _NUMBER_PATTERN.search(compact)
    return _normalize_decimal(match.group(0)) if match else ""


def _parse_vesa_mount(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = _VESA_PATTERN.search(compact)
    if match:
        return match.group(0).replace("×", "x")
    return ""


def _parse_boolean(value: str) -> str | None:
    lowered = normalize_for_spec_match(value)
    if any(token in lowered for token in _TRUE_TOKENS):
        return "true"
    if any(token in lowered for token in _FALSE_TOKENS):
        return "false"
    return None


def _parse_camera_boolean(value: str, *, truthy_tokens: tuple[str, ...]) -> str | None:
    parsed = _parse_boolean(value)
    if parsed is not None:
        return parsed
    lowered = normalize_for_spec_match(value)
    if any(normalize_for_spec_match(token) in lowered for token in truthy_tokens):
        return "true"
    if _DB_PATTERN.search(value or ""):
        return "true"
    return None


def _parse_protection_rating(value: str) -> str:
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _PROTECTION_TOKEN_PATTERN.finditer(value or ""):
        token = match.group(0).upper()
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return ", ".join(tokens)


def _parse_cpu_model(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    return compact


def _parse_capacity_gb(value: str) -> str:
    # Hỗ trợ cả cụm kiểu "2 x 1 TB" lẫn giá trị đơn lẻ.
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""

    total_gb = 0.0
    matched = False
    for match in _MULTIPLIED_CAPACITY_PATTERN.finditer(compact):
        try:
            count = float(match.group(1))
            amount = float(match.group(2).replace(",", "."))
        except ValueError:
            continue
        total_gb += count * _capacity_to_gb(amount, match.group(3))
        matched = True

    if not matched:
        unit_matches = list(_CAPACITY_PATTERN.finditer(compact))
        if not unit_matches:
            return ""
        if len(unit_matches) == 1:
            amount = float(unit_matches[0].group(1).replace(",", "."))
            total_gb = _capacity_to_gb(amount, unit_matches[0].group(2))
        else:
            values = [
                _capacity_to_gb(float(match.group(1).replace(",", ".")), match.group(2))
                for match in unit_matches
            ]
            total_gb = max(values)

    return _normalize_decimal(str(total_gb))


def _capacity_to_gb(amount: float, unit: str) -> float:
    normalized_unit = normalize_for_spec_match(unit)
    if normalized_unit == "tb":
        return amount * 1024.0
    if normalized_unit == "mb":
        return amount / 1024.0
    return amount


def _parse_storage_type(value: str) -> str:
    lowered = normalize_for_spec_match(value)
    if "nvme" in lowered:
        return "NVMe"
    if "ssd" in lowered:
        return "SSD"
    if "hdd" in lowered:
        return "HDD"
    if "sas" in lowered:
        return "SAS"
    if "sata" in lowered:
        return "SATA"
    return ""


def _parse_form_factor(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    return compact


def _parse_power_watts(value: str) -> str:
    numeric_values: list[float] = []
    for match in _POWER_PATTERN.finditer(value or ""):
        try:
            numeric_values.append(float(match.group(1).replace(",", ".")))
        except ValueError:
            continue
    if not numeric_values:
        return ""
    return _normalize_decimal(str(max(numeric_values)))


def _parse_operating_system(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    return compact


def _parse_warranty_months(value: str) -> str:
    for pattern, multiplier in ((_MONTH_PATTERN, 1.0), (_YEAR_PATTERN, 12.0)):
        match = pattern.search(value or "")
        if not match:
            continue
        try:
            numeric = float(match.group(1).replace(",", "."))
        except ValueError:
            continue
        return _normalize_decimal(str(numeric * multiplier))
    return ""


def _normalize_decimal(value: str) -> str:
    cleaned = str(value or "").strip().replace(",", ".")
    try:
        numeric = float(cleaned)
    except ValueError:
        return ""
    if numeric.is_integer():
        return str(int(numeric))
    return str(round(numeric, 2)).rstrip("0").rstrip(".")
