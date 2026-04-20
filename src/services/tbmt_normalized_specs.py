"""Chuẩn hóa technical_spec của TBMT thành dạng gần giống datasheet để match."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from src.services.datasheet_normalized_specs import (
    NormalizedDatasheetSpecEntry,
    extract_normalized_structured_specs,
    serialize_normalized_datasheet_specs,
    supports_normalized_specs,
)
from src.services.datasheet_relevance import normalize_for_spec_match, strip_trailing_table_header_noise

TBMT_NORMALIZED_SPECS_VERSION = 2

# Các pattern bên dưới giúp bóc nhanh thông số quan trọng từ technical_spec_text.

_BULLET_PREFIX_PATTERN = re.compile(r"^\s*[-+•●◦▪‣*]+\s*")
_NUMBERED_PREFIX_PATTERN = re.compile(r"^\s*\d{1,2}(?:[.)]|\s+)")
_INLINE_SEPARATOR_PATTERN = re.compile(r"\s*[;|]\s*")
_LABELED_LINE_PATTERN = re.compile(r"^(?P<label>[^:\n]{2,80}):\s*(?P<value>.+)$")
_RESOLUTION_PATTERN = re.compile(r"\b\d{3,5}\s*[x×]\s*\d{3,5}\b", re.IGNORECASE)
_INCH_PATTERN = re.compile(r'\b\d{1,3}(?:[.,]\d+)?\s*(?:inch|in|["”″])\b', re.IGNORECASE)
_BRIGHTNESS_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:nits?|cd/m2|cd/m\^2|cd/m²)\b", re.IGNORECASE)
_REFRESH_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*hz\b", re.IGNORECASE)
_PORT_QUANTITY_PATTERN = re.compile(r"\b(?P<count>\d+)\s*(?:x\s*)?(?P<port>hdmi|displayport|display port|usb-c|usb c)\b", re.IGNORECASE)
_STORAGE_DRIVE_SIZE_PATTERN = re.compile(r'\b(2\.5|3\.5)\s*(?:inch|in|["”″])\b', re.IGNORECASE)
_STORAGE_RPM_PATTERN = re.compile(r"\b\d{4,5}\s*rpm\b", re.IGNORECASE)
_STORAGE_CAPACITY_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:tb|gb|pb)\b", re.IGNORECASE)
_STORAGE_INTERFACE_PATTERN = re.compile(
    r"\b(?:sata(?:\s*(?:iii|ii|iv|3|6gb/s))?|sas|nvme|m\.2|pcie|usb(?:\s*3(?:\.\d+)?)?|thunderbolt)\b",
    re.IGNORECASE,
)
_CAMERA_MP_PATTERN = re.compile(r"\b\d{1,2}\s*(?:mp|megapixel(?:s)?)\b", re.IGNORECASE)
_CAMERA_SENSOR_PATTERN = re.compile(r'\b\d+\s*/\s*\d+(?:[.,]\d+)?\s*(?:inch|in|["”″])?\b', re.IGNORECASE)
_CAMERA_DISTANCE_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*m\b", re.IGNORECASE)
_CAMERA_FPS_PATTERN = re.compile(
    r"(?:@\s*)?(?P<value>\d+(?:[.,]\d+)?(?:\s*/\s*\d+(?:[.,]\d+)?)?)\s*fps\b",
    re.IGNORECASE,
)
_CAMERA_PROTECTION_PATTERN = re.compile(r"\b(?:IP\d{2,3}|IK\d{2})\b", re.IGNORECASE)
_TRUE_TOUCH_TERMS = ("touch", "touchscreen", "cam ung", "cảm ứng", "multi-touch", "multi touch")
_FALSE_TOUCH_TERMS = ("khong cam ung", "không cảm ứng", "non-touch", "non touch")
_RESOLUTION_NAME_MAP = {
    "full hd": "1920 x 1080",
    "fhd": "1920 x 1080",
    "uhd": "3840 x 2160",
    "4k": "3840 x 2160",
    "qhd": "2560 x 1440",
    "wqhd": "3440 x 1440",
}


def build_tbmt_normalized_specs_content_hash(
    *,
    product_type: str | None,
    device_label: str | None,
    technical_spec_text: str | None,
) -> str:
    # Hash theo version + nội dung đầu vào để biết khi nào phải tính lại.
    payload = {
        "version": TBMT_NORMALIZED_SPECS_VERSION,
        "product_type": str(product_type or "").strip(),
        "device_label": str(device_label or "").strip(),
        "technical_spec_text": str(technical_spec_text or "").strip(),
    }
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def extract_normalized_tbmt_specs(
    *,
    technical_spec_text: str | None,
    product_type: str | None,
    device_label: str | None = None,
) -> list[NormalizedDatasheetSpecEntry]:
    # TBMT không có structured specs sẵn, nên phải dựng pseudo-structured specs.
    normalized_type = str(product_type or "").strip()
    if not supports_normalized_specs(normalized_type):
        return []
    pseudo_structured_specs = build_tbmt_structured_specs(
        technical_spec_text=technical_spec_text,
        product_type=normalized_type,
        device_label=device_label,
    )
    if not pseudo_structured_specs:
        return []
    return extract_normalized_structured_specs(
        product_type=normalized_type,
        structured_specs=pseudo_structured_specs,
    )


def serialize_normalized_tbmt_specs(entries: list[NormalizedDatasheetSpecEntry]) -> str:
    return serialize_normalized_datasheet_specs(entries)


def build_normalized_tbmt_query_text(
    *,
    technical_spec_text: str | None,
    normalized_specs: list[dict[str, str]] | list[NormalizedDatasheetSpecEntry] | None,
) -> str:
    # Nếu normalized specs đã bao phủ technical_spec_text thì giữ nguyên,
    # còn thiếu thì ghép thêm để retrieval có thêm tín hiệu.
    base_text = str(technical_spec_text or "").strip()
    rendered = _render_normalized_tbmt_specs(normalized_specs)
    if not rendered:
        return base_text
    compact_rendered = normalize_for_spec_match(rendered)
    compact_base = normalize_for_spec_match(base_text)
    if compact_rendered and compact_rendered in compact_base:
        return base_text
    if not base_text:
        return rendered
    return f"{base_text}\n{rendered}".strip()


def build_tbmt_structured_specs(
    *,
    technical_spec_text: str | None,
    product_type: str | None,
    device_label: str | None = None,
) -> list[dict[str, str]]:
    # Bước này dựng lại danh sách label/value đơn giản để dùng chung với
    # extractor chuẩn hóa datasheet.
    source_text = str(technical_spec_text or "").strip()
    source_label = str(device_label or "").strip()
    normalized_product_type = str(product_type or "").strip()
    if not source_text and not source_label:
        return []

    entries: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(label: str, value: str) -> None:
        cleaned_label = _clean_tbmt_label(label)
        cleaned_value = _clean_tbmt_value(value)
        if not cleaned_label or not cleaned_value:
            return
        normalized_label = normalize_for_spec_match(cleaned_label)
        if not normalized_label:
            return
        signature = (normalized_label, cleaned_value.lower())
        if signature in seen:
            return
        seen.add(signature)
        entries.append(
            {
                "label": cleaned_label,
                "value": cleaned_value,
                "normalized_label": normalized_label,
            }
        )

    for raw_line in source_text.splitlines():
        line = _clean_tbmt_line(raw_line)
        if not line:
            continue
        for chunk in _INLINE_SEPARATOR_PATTERN.split(line):
            compact_chunk = chunk.strip()
            if not compact_chunk:
                continue
            match = _LABELED_LINE_PATTERN.match(compact_chunk)
            if not match:
                continue
            add(match.group("label"), match.group("value"))

    combined_context = "\n".join(value for value in (source_label, source_text) if value).strip()
    normalized_context = normalize_for_spec_match(combined_context)

    if normalized_product_type == "Video recorder":
        existing_normalized_labels = {item["normalized_label"] for item in entries}
        if not any(
            label in {
                "video input channels",
                "ip video input",
                "maximum number of ip cameras",
                "max number of cameras",
            }
            for label in existing_normalized_labels
        ):
            recorder_channel_value = _extract_tbmt_video_input_channels(source_label)
            if not recorder_channel_value:
                recorder_channel_value = _extract_tbmt_video_input_channels(source_text)
            if recorder_channel_value:
                add("Video input channels", recorder_channel_value)

    if normalized_product_type == "Storage device":
        _add_synthetic_storage_device_specs(
            add=add,
            entries=entries,
            source_text=source_text,
            source_label=source_label,
            combined_context=combined_context,
            normalized_context=normalized_context,
        )
    elif normalized_product_type == "Camera":
        _add_synthetic_camera_specs(
            add=add,
            entries=entries,
            source_text=source_text,
            source_label=source_label,
            combined_context=combined_context,
        )

    # Nếu technical_spec không ghi rõ thì suy từ ngữ cảnh xung quanh.
    if not any(item["normalized_label"] in {"display_diagonal", "screen_size"} for item in entries):
        if size_value := _extract_first_pattern(combined_context, _INCH_PATTERN):
            add("Display diagonal", size_value)

    if not any(item["normalized_label"] in {"display_resolution", "resolution", "native_resolution", "hd_type"} for item in entries):
        resolution_value = _extract_first_pattern(combined_context, _RESOLUTION_PATTERN) or _extract_resolution_name(normalized_context)
        if resolution_value:
            add("Resolution", resolution_value)

    if not any("brightness" in item["normalized_label"] or "luminance" in item["normalized_label"] for item in entries):
        if brightness_value := _extract_first_pattern(combined_context, _BRIGHTNESS_PATTERN):
            add("Brightness", brightness_value)

    if not any("refresh" in item["normalized_label"] for item in entries):
        if refresh_value := _extract_first_pattern(combined_context, _REFRESH_PATTERN):
            add("Refresh rate", refresh_value)

    port_entries = {
        "hdmi": "HDMI ports quantity",
        "displayport": "DisplayPorts quantity",
        "display port": "DisplayPorts quantity",
        "usb-c": "USB Type-C",
        "usb c": "USB Type-C",
    }
    existing_normalized_labels = {item["normalized_label"] for item in entries}
    for match in _PORT_QUANTITY_PATTERN.finditer(combined_context):
        port_token = normalize_for_spec_match(match.group("port")).replace("_", " ")
        if port_token not in port_entries:
            continue
        synthetic_label = port_entries[port_token]
        normalized_label = normalize_for_spec_match(synthetic_label)
        if normalized_label in existing_normalized_labels:
            continue
        add(synthetic_label, match.group("count"))
        existing_normalized_labels.add(normalized_label)

    touch_normalized_labels = {item["normalized_label"] for item in entries}
    if "touchscreen" not in touch_normalized_labels:
        if any(token in normalized_context for token in _FALSE_TOUCH_TERMS):
            add("Touchscreen", "No")
        elif any(token in normalized_context for token in _TRUE_TOUCH_TERMS):
            add("Touchscreen", "Yes")

    return entries


def _render_normalized_tbmt_specs(
    normalized_specs: list[dict[str, str]] | list[NormalizedDatasheetSpecEntry] | None,
) -> str:
    # Render lại normalized specs thành text phẳng để append vào query.
    lines: list[str] = []
    for item in normalized_specs or []:
        if isinstance(item, NormalizedDatasheetSpecEntry):
            label = str(item.display_label or "").strip()
            value = str(item.value or "").strip()
        elif isinstance(item, dict):
            label = str(item.get("display_label") or item.get("field_name") or "").strip()
            value = str(item.get("value") or item.get("display_value") or item.get("normalized_value") or "").strip()
        else:
            continue
        if label and value:
            lines.append(f"{label}: {value}")
    return "\n".join(lines)


def _clean_tbmt_line(value: str) -> str:
    # Bỏ bullet/number prefix để mỗi dòng nhìn như một spec sạch.
    candidate = str(value or "").strip()
    if not candidate:
        return ""
    candidate = _BULLET_PREFIX_PATTERN.sub("", candidate)
    candidate = _NUMBERED_PREFIX_PATTERN.sub("", candidate)
    return re.sub(r"\s+", " ", candidate).strip(" -:")


def _clean_tbmt_label(value: str) -> str:
    candidate = re.sub(r"\s+", " ", str(value or "").strip())
    candidate = candidate.strip(" -:")
    if not candidate or len(candidate) < 2:
        return ""
    return candidate


def _clean_tbmt_value(value: str) -> str:
    # Loại noise ở cuối dòng, nhất là header/table artifact.
    candidate = strip_trailing_table_header_noise(value)
    candidate = re.sub(r"\s+", " ", str(candidate or "").strip())
    candidate = candidate.strip(" -:")
    if not candidate:
        return ""
    return candidate


def _extract_first_pattern(source_text: str, pattern: re.Pattern[str]) -> str:
    match = pattern.search(source_text or "")
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group(0)).strip()


def _extract_resolution_name(normalized_text: str) -> str:
    # Hỗ trợ tên thương mại như FHD/UHD để khỏi phụ thuộc đúng format số.
    compact = normalize_for_spec_match(normalized_text)
    for token, canonical in _RESOLUTION_NAME_MAP.items():
        if normalize_for_spec_match(token) in compact:
            return canonical
    return ""


def _add_synthetic_storage_device_specs(
    *,
    add: Any,
    entries: list[dict[str, str]],
    source_text: str,
    source_label: str,
    combined_context: str,
    normalized_context: str,
) -> None:
    existing_normalized_labels = {item["normalized_label"] for item in entries}

    for item in list(entries):
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = normalize_for_spec_match(label).replace("_", " ")
        if not value:
            continue
        if normalized_label in {"dung luong", "dung luong o cung"}:
            add("Storage capacity", value)
        elif normalized_label in {"kich thuoc", "kich co"} and _STORAGE_DRIVE_SIZE_PATTERN.search(value):
            add("Storage drive size", _extract_first_pattern(value, _STORAGE_DRIVE_SIZE_PATTERN) or value)
        elif normalized_label in {"toc do quay", "toc do quay vong"} and _STORAGE_RPM_PATTERN.search(value):
            add("RPM", _extract_first_pattern(value, _STORAGE_RPM_PATTERN) or value)
        elif normalized_label in {"chuan giao tiep", "giao tiep", "giao dien", "ket noi"}:
            add("Interface", value)

    if not any(
        label in {"storage_capacity", "total_installed_storage_capacity", "hdd_capacity", "maximum_storage_capacity"}
        for label in existing_normalized_labels
    ):
        if capacity_value := _extract_storage_capacity_value(source_text or combined_context):
            add("Storage capacity", capacity_value)

    if not any(label in {"hdd_size", "storage_drive_size", "storage_drive_sizes"} for label in existing_normalized_labels):
        if size_value := _extract_first_pattern(combined_context, _STORAGE_DRIVE_SIZE_PATTERN):
            add("Storage drive size", size_value)

    if not any(label == "hdd_speed" or "rpm" in label for label in existing_normalized_labels):
        if rpm_value := _extract_first_pattern(combined_context, _STORAGE_RPM_PATTERN):
            add("RPM", rpm_value)

    if not any(label in {"interface", "supported_storage_drive_interfaces", "hdd_interface"} for label in existing_normalized_labels):
        if interface_value := _extract_storage_interface_value(source_text or combined_context):
            add("Interface", interface_value)

    if "allframe" in normalized_context or "cho camera" in normalized_context or "chuyen cho camera" in normalized_context:
        add("Use case", "Surveillance camera storage")
    elif source_label and normalize_for_spec_match(source_label).startswith("o cung"):
        add("Use case", "Internal hard drive")


def _add_synthetic_camera_specs(
    *,
    add: Any,
    entries: list[dict[str, str]],
    source_text: str,
    source_label: str,
    combined_context: str,
) -> None:
    existing_normalized_labels = {item["normalized_label"] for item in entries}
    has_resolution = any(label in {"resolution", "max_resolution"} for label in existing_normalized_labels)
    has_sensor = any(label in {"image_sensor", "sensor", "optical_sensor_size", "sensor_size", "sensor_type"} for label in existing_normalized_labels)
    has_ir_range = any(label in {"ir_range", "detect_distance", "night_vision_distance"} for label in existing_normalized_labels)
    has_frame_rate = any(label in {"frame_rate"} or "fps" in label for label in existing_normalized_labels)
    has_poe = any(label in {"poe_standard", "power_source_type", "networking_standards"} for label in existing_normalized_labels)
    has_protection = any(label == "protection_rating" for label in existing_normalized_labels)

    candidate_lines = []
    for raw_line in combined_context.splitlines():
        cleaned_line = _clean_tbmt_line(raw_line)
        if cleaned_line:
            candidate_lines.append(cleaned_line)

    for line in candidate_lines:
        normalized_line = normalize_for_spec_match(line)
        if not has_resolution and (
            "do phan giai" in normalized_line
            or "resolution" in normalized_line
        ) and (_CAMERA_MP_PATTERN.search(line) or _RESOLUTION_PATTERN.search(line)):
            resolution_value = _extract_camera_resolution_value(line)
            if resolution_value:
                add("Resolution", resolution_value)
                has_resolution = True

        if not has_sensor and (
            "cam bien" in normalized_line
            or "image sensor" in normalized_line
            or "sensor" in normalized_line
            or "cmos" in normalized_line
            or "ccd" in normalized_line
        ) and (_CAMERA_SENSOR_PATTERN.search(line) or "cmos" in normalized_line or "ccd" in normalized_line):
            sensor_value = _extract_camera_sensor_value(line)
            if sensor_value:
                add("Image sensor", sensor_value)
                has_sensor = True

        if not has_frame_rate and (
            "fps" in normalized_line
            or "toc do khung hinh" in normalized_line
            or "frame rate" in normalized_line
        ):
            frame_rate_value = _extract_camera_frame_rate_value(line)
            if frame_rate_value:
                add("Frame rate", frame_rate_value)
                has_frame_rate = True

        if not has_ir_range and (
            "tam nhin ban dem" in normalized_line
            or "hong ngoai" in normalized_line
            or normalized_line.startswith("ir")
        ) and _CAMERA_DISTANCE_PATTERN.search(line):
            add("Night vision distance", line)
            has_ir_range = True

        if not has_poe and "poe" in normalized_line:
            add("Power source type", line)
            has_poe = True

        if not has_protection and _CAMERA_PROTECTION_PATTERN.search(line):
            add("Protection", line)
            has_protection = True

        if has_resolution and has_sensor and has_ir_range and has_frame_rate and has_poe and has_protection:
            break

    if not has_resolution:
        if resolution_value := _extract_camera_resolution_value(combined_context):
            add("Resolution", resolution_value)

    if not has_sensor and (
        _CAMERA_SENSOR_PATTERN.search(combined_context)
        or any(token in normalize_for_spec_match(combined_context) for token in ("cmos", "ccd"))
    ):
        if sensor_value := _extract_camera_sensor_value(combined_context):
            add("Image sensor", sensor_value)

    if not has_frame_rate:
        if frame_rate_value := _extract_camera_frame_rate_value(combined_context):
            add("Frame rate", frame_rate_value)

    if not has_ir_range:
        lowered = normalize_for_spec_match(combined_context)
        if any(token in lowered for token in ("tam nhin ban dem", "hong ngoai", "night vision", "infrared")) and _CAMERA_DISTANCE_PATTERN.search(combined_context):
            add("Night vision distance", combined_context)

    if not has_poe and "poe" in normalize_for_spec_match(combined_context):
        add("Power source type", "PoE")

    if not has_protection and _CAMERA_PROTECTION_PATTERN.search(combined_context):
        add("Protection", " ".join(match.group(0) for match in _CAMERA_PROTECTION_PATTERN.finditer(combined_context)))


def _extract_camera_resolution_value(source_text: str) -> str:
    megapixel_value = _extract_first_pattern(source_text, _CAMERA_MP_PATTERN)
    if megapixel_value:
        return megapixel_value
    return _extract_first_pattern(source_text, _RESOLUTION_PATTERN)


def _extract_camera_sensor_value(source_text: str) -> str:
    sensor_ratio = _extract_first_pattern(source_text, _CAMERA_SENSOR_PATTERN)
    if sensor_ratio:
        return sensor_ratio.replace("”", '"').replace("″", '"')
    normalized = normalize_for_spec_match(source_text)
    for token in ("progressive scan cmos", "back illuminated cmos", "cmos", "ccd", "exmor", "mos"):
        if token in normalized:
            return token.upper() if token in {"cmos", "ccd", "mos"} else token.title()
    return ""


def _extract_camera_frame_rate_value(source_text: str) -> str:
    match = _CAMERA_FPS_PATTERN.search(source_text or "")
    if not match:
        return ""
    value = re.sub(r"\s+", " ", str(match.group("value") or "").strip())
    return f"{value} fps" if value else ""


def _extract_storage_capacity_value(source_text: str) -> str:
    candidate = str(source_text or "")
    labeled_match = re.search(
        r"(?:dung\s+luong(?:\s+o\s+cung)?|capacity)\s*:\s*([^\n;]+)",
        normalize_for_spec_match(candidate),
        re.IGNORECASE,
    )
    if labeled_match:
        extracted = _extract_first_pattern(labeled_match.group(1), _STORAGE_CAPACITY_PATTERN)
        if extracted:
            return extracted
    return _extract_first_pattern(candidate, _STORAGE_CAPACITY_PATTERN)


def _extract_storage_interface_value(source_text: str) -> str:
    candidate = str(source_text or "")
    explicit_match = re.search(
        r"(?:chuẩn?\s+giao\s+tiếp|chuan\s+giao\s+tiep|giao\s+tiếp|giao\s+tiep|giao\s+diện|giao\s+dien|interface)\s*:\s*([^\n;]+)",
        candidate,
        re.IGNORECASE,
    )
    if explicit_match:
        extracted = _extract_first_pattern(explicit_match.group(1), _STORAGE_INTERFACE_PATTERN)
        if extracted:
            return extracted
    return _extract_first_pattern(candidate, _STORAGE_INTERFACE_PATTERN)


def _extract_tbmt_video_input_channels(source_text: str) -> str:
    compact = normalize_for_spec_match(source_text)
    if not compact:
        return ""
    match = re.search(
        r"\b(\d{1,3})\s*(?:-\s*)?(?:ch|channels?|kenh)\b(?:(?!\n).){0,32}\b(?:ip|camera|video)\b",
        compact,
        re.IGNORECASE,
    )
    if not match:
        return ""
    return f"{int(match.group(1))} channels"
