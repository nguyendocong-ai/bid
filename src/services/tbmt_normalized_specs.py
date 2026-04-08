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

TBMT_NORMALIZED_SPECS_VERSION = 1

# Các pattern bên dưới giúp bóc nhanh thông số quan trọng từ technical_spec_text.

_BULLET_PREFIX_PATTERN = re.compile(r"^\s*[-+•●◦▪‣*]+\s*")
_NUMBERED_PREFIX_PATTERN = re.compile(r"^\s*\d{1,2}(?:[.)]|\s+)")
_INLINE_SEPARATOR_PATTERN = re.compile(r"\s*[;|]\s*")
_LABELED_LINE_PATTERN = re.compile(r"^(?P<label>[^:\n]{2,80}):\s*(?P<value>.+)$")
_RESOLUTION_PATTERN = re.compile(r"\b\d{3,5}\s*[x×]\s*\d{3,5}\b", re.IGNORECASE)
_INCH_PATTERN = re.compile(r"\b\d{1,3}(?:[.,]\d+)?\s*(?:inch|in|\"|”)\b", re.IGNORECASE)
_BRIGHTNESS_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:nits?|cd/m2|cd/m\^2|cd/m²)\b", re.IGNORECASE)
_REFRESH_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*hz\b", re.IGNORECASE)
_PORT_QUANTITY_PATTERN = re.compile(r"\b(?P<count>\d+)\s*(?:x\s*)?(?P<port>hdmi|displayport|display port|usb-c|usb c)\b", re.IGNORECASE)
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
    del product_type
    source_text = str(technical_spec_text or "").strip()
    source_label = str(device_label or "").strip()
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
