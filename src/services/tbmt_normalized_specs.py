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
from src.services.datasheet_structured_specs_codex import CodexDatasheetStructuredSpecsExtractor

TBMT_NORMALIZED_SPECS_VERSION = 6

# Các pattern bên dưới giúp bóc nhanh thông số quan trọng từ technical_spec_text.

_BULLET_PREFIX_PATTERN = re.compile(r"^\s*[-+•●◦▪‣*]+\s*")
_NUMBERED_PREFIX_PATTERN = re.compile(r"^\s*\d{1,2}(?:[.)]|\s+)")
_INLINE_SEPARATOR_PATTERN = re.compile(r"\s*[;|–—]\s*")
_LABELED_LINE_PATTERN = re.compile(r"^(?P<label>[^:\n]{2,80}):\s*(?P<value>.+)$")
_RESOLUTION_PATTERN = re.compile(r"\b\d{3,5}\s*[x×]\s*\d{3,5}\b", re.IGNORECASE)
_INCH_PATTERN = re.compile(r'\b\d{1,3}(?:[.,]\d+)?\s*(?:inches|inch|in|["”″])\b', re.IGNORECASE)
_BRIGHTNESS_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:nits?|cd/m2|cd/m\^2|cd/m²)\b", re.IGNORECASE)
_REFRESH_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*hz\b", re.IGNORECASE)
_PORT_QUANTITY_PATTERN = re.compile(r"\b(?P<count>\d+)\s*(?:x\s*)?(?P<port>hdmi|displayport|display port|usb-c|usb c)\b", re.IGNORECASE)
_COMPUTER_INLINE_LABEL_SPLIT_PATTERN = re.compile(
    r"\s+(?=(?:"
    r"O\s*cung|"
    r"Ổ\s*cứng|"
    r"Kết\s*nối\s*mạng|"
    r"Ket\s*noi\s*mang|"
    r"Bàn\s*phím,\s*chuột|"
    r"Ban\s*phim,\s*chuot|"
    r"Hệ\s*điều\s*hành|"
    r"He\s*dieu\s*hanh|"
    r"Bảo\s*hành|"
    r"Bao\s*hanh"
    r")\s*:)",
    re.IGNORECASE,
)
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
_CAMERA_COMPRESSION_PATTERN = re.compile(r"\b(?:h\.265[+]?|h\.264[+]?|mjpeg)\b", re.IGNORECASE)
_CAMERA_WDR_PATTERN = re.compile(r"\b(?:wdr|dwdr|chong nguoc sang|chống ngược sáng)\b", re.IGNORECASE)
_CAMERA_LENS_PATTERN = re.compile(r"\b(?:\d+(?:\.\d+)?\s*mm|ong kinh|ống kính)\b", re.IGNORECASE)
_CAMERA_ANALYTICS_PATTERN = re.compile(
    r"\b(?:phat hien con nguoi|phát hiện con người|phat hien khuon mat|phát hiện khuôn mặt|smd|tripwire|intrusion|analytics)\b",
    re.IGNORECASE,
)
_CABLE_STANDARD_PATTERN = re.compile(r"\bcat(?:egory)?\s*(5e|6a?|7)\b", re.IGNORECASE)
_CABLE_SHIELDING_PATTERN = re.compile(r"\b(?:u/utp|f/utp|s/ftp|sf/utp|u/ftp|ftp|utp|stp)\b", re.IGNORECASE)
_CABLE_AWG_PATTERN = re.compile(r"\b\d{1,2}(?:/\d{1,2})?\s*awg\b", re.IGNORECASE)
_CABLE_LENGTH_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:km|m)\b", re.IGNORECASE)
_SWITCH_PORT_LINE_PATTERN = re.compile(
    r"\b(?P<count>\d{1,3})\s*(?:x\s*)?(?:cong|ceng|port(?:s)?)\b",
    re.IGNORECASE,
)
_SWITCH_RATE_PATTERN = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:tbps|tbit/s|gbps|gbit/s|mbps|mbit/s)\b",
    re.IGNORECASE,
)
_SWITCH_POWER_W_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*w\b", re.IGNORECASE)
_SWITCH_MAC_TABLE_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:k|m|entries?)?\b", re.IGNORECASE)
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
    codex_extractor: CodexDatasheetStructuredSpecsExtractor | None = None,
) -> list[NormalizedDatasheetSpecEntry]:
    # TBMT không có structured specs sẵn, nên phải dựng pseudo-structured specs.
    normalized_type = str(product_type or "").strip()
    if not supports_normalized_specs(normalized_type):
        return []
    pseudo_structured_specs = build_tbmt_structured_specs(
        technical_spec_text=technical_spec_text,
        product_type=normalized_type,
        device_label=device_label,
        codex_extractor=codex_extractor,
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
    codex_extractor: CodexDatasheetStructuredSpecsExtractor | None = None,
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
        for chunk in _split_tbmt_line_chunks(line, product_type=normalized_product_type):
            compact_chunk = chunk.strip()
            if not compact_chunk:
                continue
            match = _LABELED_LINE_PATTERN.match(compact_chunk)
            if not match:
                continue
            add(match.group("label"), match.group("value"))

    # Nếu có Codex, trích xuất thêm các thông số mà regex có thể bỏ sót
    if codex_extractor is not None and (source_text or source_label):
        try:
            combined_raw = f"{source_label}\n{source_text}".strip()
            codex_outcome = codex_extractor.extract(
                datasheet_content=combined_raw,
                rule_entries=[],  # Ta muốn Codex trích xuất độc lập để bổ sung
                max_items=32,
            )
            for entry in codex_outcome.entries:
                add(entry.label, entry.value)
        except Exception:
            # Fallback im lặng nếu Codex lỗi ở bước này
            pass

    combined_context = "\n".join(value for value in (source_label, source_text) if value).strip()
    normalized_context = normalize_for_spec_match(combined_context)

    _add_common_labeled_alias_specs(
        add=add,
        entries=entries,
        product_type=normalized_product_type,
    )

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
    elif normalized_product_type == "Network switch":
        _add_synthetic_network_switch_specs(
            add=add,
            entries=entries,
            source_text=source_text,
            source_label=source_label,
            combined_context=combined_context,
        )
    elif normalized_product_type == "Cable":
        _add_synthetic_cable_specs(
            add=add,
            entries=entries,
            source_text=source_text,
            source_label=source_label,
            combined_context=combined_context,
        )
    elif normalized_product_type == "Computer":
        _add_synthetic_computer_specs(
            add=add,
            entries=entries,
            source_text=source_text,
            source_label=source_label,
            combined_context=combined_context,
        )

    # Nếu technical_spec không ghi rõ thì suy từ ngữ cảnh xung quanh.
    if not any(item["normalized_label"] in {"display_diagonal", "screen_size", "kich_co_man_hinh", "kich_thuoc_man_hinh"} for item in entries):
        if size_value := _extract_first_pattern(combined_context, _INCH_PATTERN):
            add("Display diagonal", size_value)

    if not any(item["normalized_label"] in {"display_resolution", "resolution", "native_resolution", "hd_type", "do_phan_giai"} for item in entries):
        resolution_value = _extract_contextual_resolution_value(combined_context) or _extract_resolution_name(normalized_context)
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


def _split_tbmt_line_chunks(line: str, *, product_type: str | None) -> list[str]:
    chunks = [chunk.strip() for chunk in _INLINE_SEPARATOR_PATTERN.split(line or "") if chunk and chunk.strip()]
    if normalize_for_spec_match(product_type or "") != "computer":
        return chunks

    split_chunks: list[str] = []
    for chunk in chunks:
        parts = [part.strip() for part in _COMPUTER_INLINE_LABEL_SPLIT_PATTERN.split(chunk) if part and part.strip()]
        split_chunks.extend(parts or [chunk])
    return split_chunks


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


def _add_common_labeled_alias_specs(
    *,
    add: Any,
    entries: list[dict[str, str]],
    product_type: str | None,
) -> None:
    existing_normalized_labels = {item["normalized_label"] for item in entries}
    normalized_product_type = normalize_for_spec_match(product_type or "")
    for item in list(entries):
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        label_text = normalize_for_spec_match(label).replace("_", " ")
        if (
            normalized_product_type == "monitor"
            and normalized_label in {"kich_co_man_hinh", "kich_thuoc_man_hinh", "display_diagonal"}
            and "display_diagonal" not in existing_normalized_labels
        ):
            add("Display diagonal", value)
            existing_normalized_labels.add("display_diagonal")
            continue
        if (
            label_text.startswith("do phan giai")
            or normalized_label in {"do_phan_giai", "do_phan_giai_toi_da", "resolution"}
        ) and "resolution" not in existing_normalized_labels:
            add("Resolution", value)
            existing_normalized_labels.add("resolution")


def _extract_contextual_resolution_value(source_text: str) -> str:
    candidate_lines = [
        str(line or "").strip()
        for line in str(source_text or "").splitlines()
        if str(line or "").strip()
    ]
    for line in candidate_lines:
        normalized_line = normalize_for_spec_match(line)
        if any(token in normalized_line for token in ("do phan giai", "resolution", "native resolution", "hd type")):
            return _extract_first_pattern(line, _RESOLUTION_PATTERN) or _extract_resolution_name(normalized_line)
    for line in candidate_lines:
        normalized_line = normalize_for_spec_match(line)
        if any(token in normalized_line for token in ("kich thuoc co chan", "kich thuoc khong chan", "dat ban", "treo tuong")):
            continue
        if resolution_value := _extract_first_pattern(line, _RESOLUTION_PATTERN):
            return resolution_value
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
    has_compression = any(label in {"video_compression", "compression_format"} for label in existing_normalized_labels)
    has_wdr = any(label in {"wide_dynamic_range", "wdr", "dwdr"} for label in existing_normalized_labels)
    has_lens = any(label in {"lens", "focal_length", "lens_type"} for label in existing_normalized_labels)
    has_analytics = any(label in {"analytics", "smart_features", "intelligent_features"} for label in existing_normalized_labels)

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

        if not has_compression and _CAMERA_COMPRESSION_PATTERN.search(line):
            add("Video compression", line)
            has_compression = True

        if not has_wdr and _CAMERA_WDR_PATTERN.search(line):
            add("Wide Dynamic Range (WDR)", line)
            has_wdr = True

        if not has_lens and _CAMERA_LENS_PATTERN.search(line):
            add("Lens", line)
            has_lens = True

        if not has_analytics and _CAMERA_ANALYTICS_PATTERN.search(line):
            add("Analytics", line)
            has_analytics = True

        if (
            has_resolution
            and has_sensor
            and has_ir_range
            and has_frame_rate
            and has_poe
            and has_protection
            and has_compression
            and has_wdr
            and has_lens
            and has_analytics
        ):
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

    if not has_compression and _CAMERA_COMPRESSION_PATTERN.search(combined_context):
        add("Video compression", _extract_first_pattern(combined_context, _CAMERA_COMPRESSION_PATTERN))

    if not has_wdr and _CAMERA_WDR_PATTERN.search(combined_context):
        add("Wide Dynamic Range (WDR)", "Yes")


def _add_synthetic_computer_specs(
    *,
    add: Any,
    entries: list[dict[str, str]],
    source_text: str,
    source_label: str,
    combined_context: str,
) -> None:
    existing_normalized_labels = {item["normalized_label"] for item in entries}
    has_cpu = any(label in {"cpu", "processor", "processor_model", "processor_family"} for label in existing_normalized_labels)
    has_memory = any(label in {"memory", "internal_memory", "ram"} for label in existing_normalized_labels)
    has_storage = any(label in {"storage_capacity", "total_storage_capacity", "capacity"} for label in existing_normalized_labels)
    has_graphics = any("graphics" in label or label == "gpu" for label in existing_normalized_labels)
    has_os = any(label in {"window", "operating_system", "operating_system_installed", "os"} for label in existing_normalized_labels)
    has_form_factor = any(label in {"form_factor", "chassis_type", "product_type", "type"} for label in existing_normalized_labels)
    has_power = any(label == "power" or "power supply" in label for label in existing_normalized_labels)

    candidate_lines = []
    for raw_line in combined_context.splitlines():
        cleaned_line = _clean_tbmt_line(raw_line)
        if cleaned_line:
            candidate_lines.append(cleaned_line)

    for item in list(entries):
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = normalize_for_spec_match(label).replace("_", " ")
        if not value:
            continue
        if not has_cpu and normalized_label in {"bo vi xu ly", "bo xu ly", "cpu"}:
            add("CPU", value)
            has_cpu = True
        elif not has_memory and normalized_label in {"bo nho", "memory", "ram"}:
            add("Memory", value)
            has_memory = True
        elif not has_storage and normalized_label in {"o cung", "storage", "hard disk"}:
            add("Storage capacity", value)
            has_storage = True
        elif not has_graphics and normalized_label in {"do hoa", "graphics", "graphic card"}:
            graphics_value = re.split(
                r"\s+(?=(?:Kết\s*nối\s*mạng|Ket\s*noi\s*mang|Bàn\s*phím,\s*chuột|Ban\s*phim,\s*chuot|Hệ\s*điều\s*hành|He\s*dieu\s*hanh)\s*:)",
                value,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip(" ,;.")
            if graphics_value:
                add("Graphics", graphics_value)
                has_graphics = True
        elif not has_os and normalized_label in {"he dieu hanh", "window", "operating system", "os"}:
            add("Operating system", value)
            has_os = True
        elif not has_form_factor and normalized_label in {"kieu dang", "form factor", "chassis type", "product type"}:
            add("Form factor", value)
            has_form_factor = True
        elif not has_power and normalized_label in {"nguon", "power"}:
            add("Power", value)
            has_power = True

    if not has_power:
        for line in candidate_lines:
            normalized_line = normalize_for_spec_match(line)
            if normalized_line.startswith("nguon ") and "w" in normalized_line:
                value = re.sub(r"^(?:nguồn|nguon)\s*", "", line, count=1, flags=re.IGNORECASE).strip(" -,:;.")
                if value:
                    add("Power", value)
                    has_power = True
                break

    if not has_cpu:
        for line in candidate_lines:
            normalized_line = normalize_for_spec_match(line)
            if normalized_line.startswith(("bo vi xu ly:", "bo xu ly:", "cpu:", "processor:")):
                add("CPU", line.split(":", 1)[1].strip())
                break

    if not has_memory:
        for line in candidate_lines:
            normalized_line = normalize_for_spec_match(line)
            if normalized_line.startswith(("bo nho:", "memory:", "ram:")):
                add("Memory", line.split(":", 1)[1].strip())
                break

    if not has_storage:
        for line in candidate_lines:
            normalized_line = normalize_for_spec_match(line)
            if normalized_line.startswith(
                (
                    "o cung:",
                    "storage:",
                    "hard disk:",
                    "hard disks:",
                    "hard drive:",
                    "hard drives:",
                )
            ):
                add("Storage capacity", line.split(":", 1)[1].strip())
                break


def _add_synthetic_network_switch_specs(
    *,
    add: Any,
    entries: list[dict[str, str]],
    source_text: str,
    source_label: str,
    combined_context: str,
) -> None:
    existing_normalized_labels = {item["normalized_label"] for item in entries}
    has_port_count = any(
        label in {
            "basic switching rj 45 ethernet ports quantity",
            "ethernet ports quantity",
            "serial ports quantity",
            "sfp module slots quantity",
            "installed sfp modules quantity",
            "installed sfp module quantity",
        }
        or label in {
            "basic_switching_rj_45_ethernet_ports_quantity",
            "ethernet_ports_quantity",
            "serial_ports_quantity",
            "sfp_module_slots_quantity",
            "installed_sfp_modules_quantity",
            "installed_sfp_module_quantity",
        }
        for label in existing_normalized_labels
    )
    has_switching_capacity = any(
        label in {"switching capacity", "capacity", "switching_capacity"}
        for label in existing_normalized_labels
    )
    has_mac_table = any(
        label in {"mac address table", "mac addresses per system", "mac_address_table", "mac_addresses_per_system"}
        for label in existing_normalized_labels
    )
    has_switch_layer = any(
        label in {"switch layer", "switch type", "switch_layer", "switch_type"}
        for label in existing_normalized_labels
    )
    has_poe_support = any(label in {"poe", "poe support", "poe_support"} for label in existing_normalized_labels)
    has_poe_standard = any(
        label in {"poe standard", "networking standards", "poe_standard", "networking_standards"}
        for label in existing_normalized_labels
    )
    has_uplink_port_count = any(
        label in {"uplink ports", "uplink ports quantity", "uplink_port_count", "uplink_ports_quantity"}
        for label in existing_normalized_labels
    )
    has_uplink_speed = any(
        label in {"uplink speed", "uplink rate", "sfp speed", "uplink_speed", "uplink_rate", "sfp_speed"}
        for label in existing_normalized_labels
    )
    has_poe_power_budget = any(
        label in {"poe power budget", "power budget", "poe budget", "poe_power_budget", "power_budget", "poe_budget"}
        for label in existing_normalized_labels
    )

    candidate_lines = []
    for raw_line in combined_context.splitlines():
        cleaned_line = _clean_tbmt_line(raw_line)
        if cleaned_line:
            candidate_lines.append(cleaned_line)

    for item in list(entries):
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = normalize_for_spec_match(label).replace("_", " ")
        normalized_value = normalize_for_spec_match(value)
        if not value:
            continue
        if not has_port_count and normalized_label in {
            "so cong",
            "so luong cong",
            "cong",
            "port",
            "ports",
            "so cong ket noi",
            "cong dich vu",
            "cong giao dien",
            "service ports",
        }:
            if port_count := _extract_switch_port_count_value(value):
                add("Basic switching RJ-45 Ethernet ports quantity", port_count)
                has_port_count = True
        elif not has_switching_capacity and normalized_label in {
            "kha nang chuyen mach",
            "cong suat chuyen mach",
            "switching capacity",
            "switch capacity",
            "backplane bandwidth",
        }:
            if switching_capacity := _extract_switch_rate_value(value):
                add("Switching capacity", switching_capacity)
                has_switching_capacity = True
        elif not has_mac_table and normalized_label in {
            "bang dia chi mac",
            "tong so dia chi mac",
            "mac address table",
            "mac table",
        }:
            if mac_table := _extract_switch_mac_table_value(f"{label} {value}"):
                add("MAC address table", mac_table)
                has_mac_table = True
        elif not has_switch_layer and normalized_label in {
            "switch layer",
            "switch type",
            "loai switch",
            "che do quan ly",
        }:
            if switch_layer := _extract_switch_layer_value(f"{label} {value}"):
                add("Switch layer", switch_layer)
                has_switch_layer = True
        elif not has_switch_layer and any(token in normalized_value for token in ("managed", "unmanaged", "l2", "l3")):
            if switch_layer := _extract_switch_layer_value(value):
                add("Switch layer", switch_layer)
                has_switch_layer = True
        if not has_poe_support and (
            "poe" in normalized_label
            or "power over ethernet" in normalized_label
            or any(token in normalized_value for token in ("poe", "802 3af", "802 3at", "802 3bt"))
        ):
            add("PoE", "PoE")
            has_poe_support = True
        if not has_poe_standard and (
            "poe" in normalized_label
            or normalized_label == "networking standards"
            or any(token in normalized_value for token in ("802 3af", "802 3at", "802 3bt"))
        ):
            if poe_standard := _extract_switch_poe_standard_value(value):
                add("PoE standard", poe_standard)
                has_poe_standard = True
        if not has_uplink_port_count and any(token in normalized_label for token in ("uplink", "combo", "sfp")):
            if uplink_ports := _extract_switch_port_count_value(value):
                add("Uplink ports", uplink_ports)
                has_uplink_port_count = True
        if not has_uplink_speed and any(token in normalized_label for token in ("uplink", "sfp")):
            if uplink_speed := _extract_switch_uplink_speed_value(value):
                add("Uplink speed", uplink_speed)
                has_uplink_speed = True
        if not has_poe_power_budget and (
            "power budget" in normalized_label
            or "poe budget" in normalized_label
            or ("poe" in normalized_label and "power" in normalized_label)
        ):
            if power_budget := _extract_switch_power_budget_value(value):
                add("PoE power budget", power_budget)
                has_poe_power_budget = True

    if not has_port_count:
        port_context = "\n".join(candidate_lines) or combined_context or source_label
        if port_count := _extract_switch_port_count_value(port_context):
            add("Basic switching RJ-45 Ethernet ports quantity", port_count)

    if not has_switching_capacity:
        capacity_context = _extract_switch_capacity_context(candidate_lines)
        if capacity_context and (switching_capacity := _extract_switch_rate_value(capacity_context)):
            add("Switching capacity", switching_capacity)

    if not has_mac_table:
        mac_context = _extract_switch_mac_context(candidate_lines) or combined_context
        if mac_table := _extract_switch_mac_table_value(mac_context):
            add("MAC address table", mac_table)

    if not has_switch_layer:
        switch_layer_context = "\n".join(candidate_lines) or combined_context or source_label
        if switch_layer := _extract_switch_layer_value(switch_layer_context):
            add("Switch layer", switch_layer)

    if not has_poe_support and "poe" in normalize_for_spec_match(combined_context):
        add("PoE", "PoE")
        has_poe_support = True

    if not has_poe_standard:
        poe_context = _extract_switch_poe_context(candidate_lines) or combined_context
        if poe_standard := _extract_switch_poe_standard_value(poe_context):
            add("PoE standard", poe_standard)
            has_poe_standard = True

    if not has_uplink_port_count:
        uplink_context = _extract_switch_uplink_context(candidate_lines)
        if uplink_context and (uplink_ports := _extract_switch_uplink_port_count_value(uplink_context)):
            add("Uplink ports", uplink_ports)
            has_uplink_port_count = True

    if not has_uplink_speed:
        uplink_context = _extract_switch_uplink_context(candidate_lines)
        if uplink_context and (uplink_speed := _extract_switch_uplink_speed_value(uplink_context)):
            add("Uplink speed", uplink_speed)
            has_uplink_speed = True

    if not has_poe_power_budget:
        power_context = _extract_switch_power_budget_context(candidate_lines) or combined_context
        power_budget = _extract_switch_power_budget_value(power_context)
        if not power_budget and power_context != combined_context:
            power_budget = _extract_switch_power_budget_value(combined_context)
        if power_budget:
            add("PoE power budget", power_budget)


def _add_synthetic_cable_specs(
    *,
    add: Any,
    entries: list[dict[str, str]],
    source_text: str,
    source_label: str,
    combined_context: str,
) -> None:
    existing_normalized_labels = {item["normalized_label"] for item in entries}
    has_standard = any(label in {"cable standard", "cable_standard"} for label in existing_normalized_labels)
    has_shielding = any(label in {"cable shielding", "cable_shielding"} for label in existing_normalized_labels)
    has_awg = any(label in {"awg wire size", "awg_wire_size"} for label in existing_normalized_labels)
    has_length = any(label in {"cable length", "length", "cable_length"} for label in existing_normalized_labels)
    has_cable_type = any(label in {"cable type", "cable_type"} for label in existing_normalized_labels)

    candidate_lines = []
    for raw_line in combined_context.splitlines():
        cleaned_line = _clean_tbmt_line(raw_line)
        if cleaned_line:
            candidate_lines.append(cleaned_line)

    for item in list(entries):
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = normalize_for_spec_match(label).replace("_", " ")
        if not value:
            continue
        if not has_standard and normalized_label in {"chuan cap", "tieu chuan", "cable standard"}:
            if cable_standard := _extract_cable_standard_value(value):
                add("Cable standard", cable_standard)
                has_standard = True
        elif not has_shielding and normalized_label in {
            "cau truc",
            "lop boc chong nhieu",
            "shielding",
            "cable shielding",
        }:
            if cable_shielding := _extract_cable_shielding_value(value):
                add("Cable shielding", cable_shielding)
                has_shielding = True
        elif not has_awg and normalized_label in {"tiet dien loi", "awg", "duong kinh loi"}:
            if awg_wire_size := _extract_cable_awg_value(value):
                add("AWG wire size", awg_wire_size)
                has_awg = True
        elif not has_length and normalized_label in {"chieu dai", "cable length", "length"}:
            if cable_length := _extract_cable_length_value(value):
                add("Cable length", cable_length)
                has_length = True
        elif not has_cable_type and normalized_label in {"loai cap", "loai day", "cable type", "ung dung"}:
            if cable_type := _extract_cable_type_value(value):
                add("Cable type", cable_type)
                has_cable_type = True

    cable_context = "\n".join(candidate_lines) or combined_context
    if not has_standard:
        if cable_standard := _extract_cable_standard_value(cable_context):
            add("Cable standard", cable_standard)
    if not has_shielding:
        if cable_shielding := _extract_cable_shielding_value(cable_context):
            add("Cable shielding", cable_shielding)
    if not has_awg:
        if awg_wire_size := _extract_cable_awg_value(cable_context):
            add("AWG wire size", awg_wire_size)
    if not has_length:
        if cable_length := _extract_cable_length_value(cable_context):
            add("Cable length", cable_length)
    if not has_cable_type:
        if cable_type := _extract_cable_type_value("\n".join(value for value in (source_label, cable_context) if value)):
            add("Cable type", cable_type)


def _extract_camera_resolution_value(source_text: str) -> str:
    megapixel_value = _extract_first_pattern(source_text, _CAMERA_MP_PATTERN)
    if megapixel_value:
        return re.sub(r"(?P<number>\d)(?P<unit>MP)\b", r"\g<number> \g<unit>", megapixel_value.upper())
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
    patterns = (
        r"\b(\d{1,3})\s*(?:-\s*)?(?:ch|channels?|kenh)\b(?:(?!\n).){0,32}\b(?:ip|camera|video)\b",
        r"\b(?:ip\s+camera|camera\s+ip|video|dau\s+ghi\s+hinh|so\s+kenh)\b(?:(?!\n).){0,32}\b(\d{1,3})\s*(?:ch|channels?|kenh)\b",
        r"\b(?:so\s+kenh)\s*(\d{1,3})\s*(?:ch|channels?|kenh)?\b",
    )
    for pattern in patterns:
        match = re.search(pattern, compact, re.IGNORECASE)
        if match:
            return f"{int(match.group(1))} channels"
    return ""


def _normalize_decimal_token(value: str) -> str:
    compact = str(value or "").strip()
    if not compact:
        return ""
    try:
        numeric = float(compact.replace(",", "."))
    except ValueError:
        return compact
    if abs(numeric - round(numeric)) <= 1e-9:
        return str(int(round(numeric)))
    rendered = f"{numeric:.3f}".rstrip("0").rstrip(".")
    return rendered


def _extract_switch_rate_value(source_text: str) -> str:
    match = _SWITCH_RATE_PATTERN.search(str(source_text or ""))
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group(0)).strip()


def _extract_switch_mac_table_value(source_text: str) -> str:
    normalized = normalize_for_spec_match(source_text)
    if "mac" not in normalized:
        return ""
    scoped_match = re.search(
        r"(?:mac(?: address)? table|bang dia chi mac|tong so dia chi mac)[^0-9]{0,16}(\d+(?:[.,]\d+)?)\s*([km])?\b",
        normalized,
        re.IGNORECASE,
    )
    if not scoped_match:
        return ""
    numeric = float(scoped_match.group(1).replace(",", "."))
    suffix = str(scoped_match.group(2) or "").strip().lower()
    if suffix == "k":
        numeric *= 1000.0
    elif suffix == "m":
        numeric *= 1_000_000.0
    return _normalize_decimal_token(str(numeric))


def _extract_switch_layer_value(source_text: str) -> str:
    lowered = normalize_for_spec_match(source_text)
    if "l2 l3" in lowered or ("layer 2" in lowered and "layer 3" in lowered):
        return "L2/L3"
    if "l2+" in lowered or "layer 2+" in lowered:
        return "L2+"
    if "l3" in lowered or "layer 3" in lowered:
        return "L3"
    if any(token in lowered for token in ("managed", "quan ly", "switch quan ly", "switch managed", "unmanaged", "khong quan ly")):
        return "L2"
    if "l2" in lowered or "layer 2" in lowered:
        return "L2"
    return ""


def _extract_switch_port_count_value(source_text: str) -> str:
    candidate_lines = [
        line.strip()
        for line in str(source_text or "").splitlines()
        if str(line or "").strip()
    ]
    best_value = ""
    best_score = -10**9
    for line in candidate_lines:
        normalized_line = normalize_for_spec_match(line)
        candidate_counts: list[int] = []
        for pattern, haystack in (
            (
                re.compile(
                    r"\b(\d{1,3})\s*(?:x|×|-)\s*(?=10/100|10/100/1000|1000base|gbe|gigabit|poe)",
                    re.IGNORECASE,
                ),
                line,
            ),
            (re.compile(r"\b(\d{1,3})\s*(?:-|\s)*(?:cong|ceng|ports?)\b", re.IGNORECASE), normalized_line),
            (re.compile(r"\b(\d{1,3})\s*(?:x|×|-)\s*(?=[0-9a-z])", re.IGNORECASE), line),
        ):
            for match in pattern.finditer(haystack):
                try:
                    candidate_counts.append(int(match.group(1)))
                except (TypeError, ValueError):
                    continue
        for count in candidate_counts:
            score = 0
            if any(token in normalized_line for token in ("rj45", "poe", "ethernet", "gbit", "gigabit", "base")):
                score += 4
            if "sfp" in normalized_line and not any(
                token in normalized_line for token in ("rj45", "poe", "ethernet", "base")
            ):
                score -= 4
            if any(token in normalized_line for token in ("quan ly", "dieu khien", "console", "management")):
                score -= 5
            if normalized_line.startswith(("so cong", "so luong cong", "cong")):
                score += 2
            score += min(count, 128)
            candidate = str(count)
            if score > best_score:
                best_score = score
                best_value = candidate
    return best_value


def _extract_switch_poe_standard_value(source_text: str) -> str:
    compact = str(source_text or "")
    if not compact:
        return ""
    normalized = normalize_for_spec_match(compact)
    standards: list[str] = []
    for suffix in re.findall(r"\b802[.\s]*3\s*(af|at|bt)\b", normalized, flags=re.IGNORECASE):
        standard = f"IEEE 802.3{suffix.lower()}"
        if standard not in standards:
            standards.append(standard)
    slash_match = re.search(r"\b802\s*[.]?\s*3\s*(af|at|bt)\s*/\s*(af|at|bt)\b", compact, flags=re.IGNORECASE)
    if slash_match:
        for suffix in (slash_match.group(1), slash_match.group(2)):
            standard = f"IEEE 802.3{suffix.lower()}"
            if standard not in standards:
                standards.append(standard)
    return ", ".join(standards)


def _extract_switch_uplink_port_count_value(source_text: str) -> str:
    best_value = ""
    best_score = -10**9
    for line in str(source_text or "").splitlines():
        normalized_line = normalize_for_spec_match(line)
        if not any(token in normalized_line for token in ("uplink", "sfp", "combo", "mo rong")):
            continue
        candidate = _extract_switch_port_count_value(line)
        if not candidate:
            continue
        try:
            count = int(candidate)
        except ValueError:
            continue
        score = 0
        if "uplink" in normalized_line:
            score += 8
        if any(token in normalized_line for token in ("sfp", "combo", "mo rong")):
            score += 4
        score += min(count, 32)
        if score > best_score:
            best_score = score
            best_value = candidate
    return best_value


def _extract_switch_uplink_speed_value(source_text: str) -> str:
    best_rate = ""
    best_score = -10**9
    for line in str(source_text or "").splitlines():
        normalized_line = normalize_for_spec_match(line)
        if not any(token in normalized_line for token in ("uplink", "sfp", "combo", "mo rong")):
            continue
        rate = _extract_switch_rate_value(line) or _extract_switch_base_rate_value(line)
        if not rate:
            continue
        parsed_rate = _switch_rate_to_mbps(rate)
        try:
            numeric_rate = float(parsed_rate) if parsed_rate else 0.0
        except ValueError:
            numeric_rate = 0.0
        score = int(numeric_rate)
        if "uplink" in normalized_line:
            score += 8
        if "sfp" in normalized_line:
            score += 6
        if score > best_score:
            best_score = score
            best_rate = rate
    return best_rate


def _extract_switch_base_rate_value(source_text: str) -> str:
    match = re.search(r"\b(\d{3,5})\s*base\s*[- ]?[a-z0-9]*\b", str(source_text or ""), re.IGNORECASE)
    if match:
        return f"{match.group(1)}Mbps"
    match = re.search(r"\b10\s*g(?:be|bps|bit/s)?\b", str(source_text or ""), re.IGNORECASE)
    if match:
        return "10Gbps"
    return ""


def _switch_rate_to_mbps(rate: str) -> str:
    match = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(tbps|tbit/s|gbps|gbit/s|mbps|mbit/s)\b", rate, re.IGNORECASE)
    if not match:
        return ""
    try:
        numeric = float(match.group(1).replace(",", "."))
    except ValueError:
        return ""
    unit = match.group(2).lower()
    if unit in {"tbps", "tbit/s"}:
        numeric *= 1024.0 * 1024.0
    elif unit in {"gbps", "gbit/s"}:
        numeric *= 1024.0
    return _normalize_decimal_token(str(numeric))


def _extract_switch_power_budget_value(source_text: str) -> str:
    values: list[float] = []
    for match in _SWITCH_POWER_W_PATTERN.finditer(str(source_text or "")):
        try:
            values.append(float(match.group(0)[:-1].strip().replace(",", ".")))
        except ValueError:
            continue
    if not values:
        return ""
    return f"{_normalize_decimal_token(str(max(values)))}W"


def _extract_switch_poe_context(candidate_lines: list[str]) -> str:
    return "\n".join(line for line in candidate_lines if "poe" in normalize_for_spec_match(line))


def _extract_switch_uplink_context(candidate_lines: list[str]) -> str:
    lines = [
        line
        for line in candidate_lines
        if any(token in normalize_for_spec_match(line) for token in ("uplink", "sfp", "combo", "mo rong"))
    ]
    return "\n".join(lines)


def _extract_switch_power_budget_context(candidate_lines: list[str]) -> str:
    lines = [
        line
        for line in candidate_lines
        if any(token in normalize_for_spec_match(line) for token in ("power", "nguon", "poe budget", "power budget"))
    ]
    return "\n".join(lines)


def _extract_switch_capacity_context(candidate_lines: list[str]) -> str:
    for line in candidate_lines:
        normalized_line = normalize_for_spec_match(line)
        if any(token in normalized_line for token in ("chuyen mach", "switching capacity", "switch capacity", "backplane")):
            return line
    return ""


def _extract_switch_mac_context(candidate_lines: list[str]) -> str:
    for line in candidate_lines:
        if "mac" in normalize_for_spec_match(line):
            return line
    return ""


def _extract_cable_standard_value(source_text: str) -> str:
    match = _CABLE_STANDARD_PATTERN.search(str(source_text or ""))
    if not match:
        return ""
    suffix = normalize_for_spec_match(match.group(1)).upper()
    return f"Cat{suffix}"


def _extract_cable_shielding_value(source_text: str) -> str:
    match = _CABLE_SHIELDING_PATTERN.search(str(source_text or ""))
    if not match:
        return ""
    return match.group(0).upper()


def _extract_cable_awg_value(source_text: str) -> str:
    match = _CABLE_AWG_PATTERN.search(str(source_text or ""))
    if not match:
        return ""
    return re.sub(r"\s*awg\b", "", match.group(0), flags=re.IGNORECASE).strip()


def _extract_cable_length_value(source_text: str) -> str:
    match = _CABLE_LENGTH_PATTERN.search(str(source_text or ""))
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group(0)).strip()


def _extract_cable_type_value(source_text: str) -> str:
    lowered = normalize_for_spec_match(source_text)
    if (
        any(token in lowered for token in ("cap quang", "day quang", "fiber", "single mode", "multimode"))
        or re.search(r"\b\d+\s*fo\b", lowered)
    ):
        return "Fiber optic cable"
    if any(token in lowered for token in ("cat5", "cat6", "cat7", "cap mang", "day mang", "ethernet", "lan", "utp", "ftp")):
        return "Copper networking cable"
    if any(token in lowered for token in ("day dien", "cap dien", "300 500v", "450 750v", "ruot dong", "power cable")):
        return "Power cable"
    return ""
