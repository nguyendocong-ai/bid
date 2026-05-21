from __future__ import annotations

import json
import re
from html import unescape
from typing import Any, Iterable, Mapping, Sequence

from src.services.datasheet_relevance import normalize_for_spec_match
from src.services.datasheet_structured_specs import extract_structured_datasheet_specs


_SKIP_FIELD_NAMES = {
    "brand",
    "category",
    "datasheet_domain",
    "datasheet_url",
    "device_index",
    "device_label",
    "hs6_evidence",
    "icecat_product",
    "ma_tbmt",
    "model_hint",
    "product_name",
    "product_type",
    "source",
    "summary",
    "supplier",
}

_TECHNICAL_SECTIONS = {
    "camera",
    "lens",
    "ptz",
    "general intelligence",
    "artificial intelligence",
    "video",
    "audio",
    "network",
    "certification",
    "port",
    "power",
    "environment",
    "structure",
}
_STOP_SECTIONS = {
    "accessories",
    "dimensions",
    "included:",
    "optional:",
    "ordering information",
}
_TABLE_FIELD_LABELS = (
    "4g frequency band",
    "4g network type",
    "alarm port",
    "audio in",
    "audio out",
    "bit rate control",
    "bit rate",
    "blc",
    "browser",
    "casing",
    "certifications",
    "close focus distance",
    "compression",
    "day/night",
    "digital zoom",
    "dori distance",
    "edge storage",
    "effective pixels",
    "electronic defog",
    "electronic image stabilization",
    "electronic shutter speed",
    "ethernet",
    "event trigger",
    "field of view",
    "flip",
    "focal length",
    "focus control",
    "gain control",
    "general intelligence",
    "gross weight",
    "hlc",
    "idle motion",
    "image sensor",
    "ingress protection",
    "interoperability",
    "ir distance",
    "ir leds number",
    "ir on/off control",
    "iris control",
    "management software",
    "manual control speed",
    "max. aperture",
    "max. resolution",
    "min. illumination",
    "motion detection",
    "net weight",
    "noise reduction",
    "operating humidity",
    "operating temperature",
    "optical zoom",
    "pan/tilt range",
    "pattern number",
    "perimeter protection",
    "power consumption",
    "power supply",
    "power-off memory",
    "preset speed",
    "presets",
    "privacy masking",
    "protocol",
    "ram",
    "region of interest",
    "resolution",
    "rom",
    "scanning number",
    "scanning system",
    "smart phone",
    "smd",
    "speed adjustment",
    "streaming capability",
    "streaming method",
    "tour",
    "user/host",
    "video metadata",
    "wdr",
    "white balance",
)
_TABLE_FIELD_LABELS_BY_NORM = {
    re.sub(
        r"\s+",
        " ",
        re.sub(
            r"[^a-z0-9. ]+",
            " ",
            normalize_for_spec_match(label).replace("/", " "),
        ),
    ).strip(): label
    for label in _TABLE_FIELD_LABELS
}


def build_editable_datasheet_specs(
    *,
    structured_specs: Sequence[Mapping[str, Any]] | None = None,
    raw_text: str | None = None,
    content_preview: str | None = None,
    existing_specs: Mapping[str, Any] | None = None,
    deleted_field_names: Iterable[str] | None = None,
    pdf_bytes: bytes | None = None,
    max_fields: int = 512,
) -> dict[str, dict[str, Any]]:
    """Build UI-editable datasheet fields beyond the normalized matching schema.

    The output deliberately uses the same dict shape as normalized specs so the
    editor can render and save it without a separate UI path. PDF anchors are
    best-effort: when a value is found exactly once in the source PDF, page and
    rect metadata are included; otherwise the old value is still retained so
    export can attempt its normal unique-anchor search later.
    """

    existing_field_names = {
        str(field_name or "").strip()
        for field_name in (existing_specs or {}).keys()
        if str(field_name or "").strip()
    }
    deleted = {
        str(field_name or "").strip()
        for field_name in (deleted_field_names or ())
        if str(field_name or "").strip()
    }
    blocked_field_names = existing_field_names | deleted | _SKIP_FIELD_NAMES

    entries = _collect_structured_entries(
        structured_specs=structured_specs,
        raw_text=raw_text,
        content_preview=content_preview,
        max_fields=max_fields,
    )
    if not entries:
        return {}

    output: dict[str, dict[str, Any]] = {}
    used_field_names = set(blocked_field_names)
    seen_signatures: set[tuple[str, str]] = set()
    effective_max = max(1, int(max_fields or 512))
    pdf_doc = None
    pdf_open_failed = False
    pdf_pages_by_page: dict[int, Any] = {}
    pdf_textpages_by_page: dict[int, Any] = {}
    pdf_label_rects_by_page: dict[int, list[Any]] = {}
    if pdf_bytes:
        try:
            import fitz

            pdf_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            pdf_pages_by_page = {
                page_index: pdf_doc.load_page(page_index)
                for page_index in range(len(pdf_doc))
            }
            pdf_textpages_by_page = _collect_pdf_textpages_by_page(pdf_pages_by_page)
            pdf_label_rects_by_page = _collect_known_label_rects_by_page(
                pdf_pages_by_page,
                textpages_by_page=pdf_textpages_by_page,
            )
        except Exception:
            pdf_doc = None
            pdf_open_failed = True

    try:
        for entry in entries:
            label = str(entry.get("label") or "").strip()
            value = _clean_value(entry.get("value"))
            field_name = _field_name_for_entry(entry)
            if not label or not value or not field_name:
                continue
            if field_name in _SKIP_FIELD_NAMES:
                continue
            if field_name in blocked_field_names:
                continue
            if _looks_like_non_editable_value(value):
                continue

            signature = (field_name, value.lower())
            if signature in seen_signatures:
                continue
            seen_signatures.add(signature)

            unique_field_name = _unique_field_name(field_name, used_field_names)
            used_field_names.add(unique_field_name)
            anchor = _resolve_pdf_anchor(
                pdf_doc=pdf_doc,
                pages_by_page=pdf_pages_by_page,
                pdf_bytes_supplied=bool(pdf_bytes),
                pdf_open_failed=pdf_open_failed,
                textpages_by_page=pdf_textpages_by_page,
                label_rects_by_page=pdf_label_rects_by_page,
                label=label,
                value=value,
            )
            output[unique_field_name] = {
                "field_name": unique_field_name,
                "display_label": label,
                "value": value,
                "normalized_value": value,
                "value_kind": "text",
                "comparator": "contains",
                "source_label": label,
                "source_text": f"{label}: {value}",
                "old_value": value,
                "old_normalized_value": value,
                "source_kind": "editable_extract",
                "confidence": 1.0,
                **anchor,
            }
            if len(output) >= effective_max:
                break
    finally:
        if pdf_doc is not None:
            pdf_doc.close()

    return output


def _collect_structured_entries(
    *,
    structured_specs: Sequence[Mapping[str, Any]] | None,
    raw_text: str | None,
    content_preview: str | None,
    max_fields: int,
) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    seen_labels: set[str] = set()
    effective_max = max(1, int(max_fields or 512))

    def append_items(items: Sequence[Mapping[str, Any]] | None) -> None:
        for item in items or []:
            if not isinstance(item, Mapping):
                continue
            label = str(item.get("label") or "").strip()
            value = _clean_value(item.get("value"))
            normalized_label = str(item.get("normalized_label") or "").strip()
            if not label or not value:
                continue
            if not normalized_label:
                normalized_label = _normalize_field_name(label)
            key = (normalized_label, value.lower())
            if not normalized_label or normalized_label in seen_labels or key in seen:
                continue
            seen.add(key)
            seen_labels.add(normalized_label)
            output.append(
                {
                    "label": label,
                    "value": value,
                    "normalized_label": normalized_label,
                }
            )
            if len(output) >= effective_max:
                return

    table_entry_count = 0
    if len(output) < effective_max:
        for text in (raw_text, content_preview):
            source_text = str(text or "").strip()
            if not source_text:
                continue
            before_source_count = len(output)
            append_items(_extract_dahua_feature_entries(source_text, max_items=effective_max))
            if len(output) >= effective_max:
                break
            append_items(_extract_html_table_entries(source_text, max_items=effective_max))
            if len(output) >= effective_max:
                break
            append_items(_extract_layout_table_entries(source_text, max_items=effective_max))
            if len(output) >= effective_max:
                break
            if len(output) > before_source_count:
                break
        table_entry_count = len(output)
    append_items(structured_specs)
    if len(output) < effective_max and table_entry_count < 20:
        for text in (raw_text, content_preview):
            source_text = str(text or "").strip()
            if not source_text:
                continue
            parsed = [
                entry.to_dict()
                for entry in extract_structured_datasheet_specs(
                    source_text,
                    max_items=effective_max,
                )
            ]
            append_items(parsed)
            if len(output) >= effective_max:
                break
    return output


def _extract_dahua_feature_entries(text: str, *, max_items: int) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    patterns = (
        re.compile(
            r"built[-\s]*in\s+ir\s+led\s*,?\s*max\.?\s*ir\s+distance\s*[:：]\s*"
            r"(?P<value>[^;\n\r|]+)",
            re.IGNORECASE,
        ),
    )
    for pattern in patterns:
        for match in pattern.finditer(text or ""):
            value = _clean_value(match.group("value"))
            if not value:
                continue
            value_match = re.search(
                r"\d+(?:\.\d+)?\s*(?:m|ft)\b(?:\s*\([^)]*\))?",
                value,
                flags=re.IGNORECASE,
            )
            if value_match:
                value = _clean_value(value_match.group(0))
            output.append(
                {
                    "label": "Built-in IR LED Max IR Distance",
                    "value": value,
                    "normalized_label": "built_in_ir_led_max_ir_distance",
                }
            )
            if len(output) >= max_items:
                return output
    return output


def _extract_html_table_entries(text: str, *, max_items: int) -> list[dict[str, str]]:
    if "<table" not in text.lower() or "<td" not in text.lower():
        return []
    output: list[dict[str, str]] = []
    table_pattern = re.compile(r"<table\b[^>]*>(?P<body>.*?)</table>", re.IGNORECASE | re.DOTALL)
    row_pattern = re.compile(r"<tr\b[^>]*>(?P<body>.*?)</tr>", re.IGNORECASE | re.DOTALL)
    cell_pattern = re.compile(r"<t[dh]\b[^>]*>(?P<body>.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)

    for match in table_pattern.finditer(text):
        if len(output) >= max_items:
            break
        section = _section_before(text, match.start())
        if section in _STOP_SECTIONS:
            continue
        rows = [
            [
                _clean_html_cell(cell_match.group("body"))
                for cell_match in cell_pattern.finditer(row_match.group("body"))
            ]
            for row_match in row_pattern.finditer(match.group("body"))
        ]
        row_index = 0
        while row_index < len(rows):
            cells = rows[row_index]
            cells = [cell for cell in cells if cell and cell != "-"]
            if len(cells) < 2:
                row_index += 1
                continue
            label = cells[0]
            if _line_norm(label) == "dori distance" and row_index + 1 < len(rows):
                next_cells = [cell for cell in rows[row_index + 1] if cell and cell != "-"]
                dori_value = _format_dori_distance_value([*cells[1:], *next_cells])
                if dori_value:
                    entry = _entry_from_label_value(
                        section=section,
                        label=label,
                        value=dori_value,
                    )
                    if entry:
                        output.append(entry)
                        if len(output) >= max_items:
                            break
                    row_index += 2
                    continue
            value = " ".join(cells[1:])
            if _is_table_header_row(label, value):
                row_index += 1
                continue
            entry = _entry_from_label_value(section=section, label=label, value=value)
            if entry:
                output.append(entry)
                if len(output) >= max_items:
                    break
            row_index += 1
    return output


def _extract_layout_table_entries(text: str, *, max_items: int) -> list[dict[str, str]]:
    normalized_text = re.sub(r"\r\n?", "\n", text or "")
    if not normalized_text.strip():
        return []

    raw_lines = [
        re.sub(r"\s+", " ", line).strip()
        for line in normalized_text.splitlines()
    ]
    lines = [line for line in raw_lines if line]
    output: list[dict[str, str]] = []
    section = ""
    inside_technical_specs = False
    index = 0
    while index < len(lines) and len(output) < max_items:
        line = lines[index]
        line_norm = _line_norm(line)
        if _is_stop_section(line_norm):
            break
        if line_norm.startswith("technical specification"):
            inside_technical_specs = True
            index += 1
            continue
        if line_norm in _TECHNICAL_SECTIONS:
            inside_technical_specs = True
            section = line_norm
            index += 1
            continue
        if not inside_technical_specs:
            index += 1
            continue
        if _skip_layout_line(line, line_norm):
            index += 1
            continue

        label, value = _split_known_label_value(line)
        consumed = 1
        if label and not value:
            value_parts: list[str] = []
            lookahead = index + 1
            while lookahead < len(lines):
                next_line = lines[lookahead]
                next_norm = _line_norm(next_line)
                if _is_stop_section(next_norm):
                    break
                if next_norm in _TECHNICAL_SECTIONS:
                    break
                next_label, _next_value = _split_known_label_value(next_line)
                if next_label:
                    break
                if _skip_layout_line(next_line, next_norm):
                    lookahead += 1
                    consumed += 1
                    continue
                value_parts.append(next_line)
                lookahead += 1
                consumed += 1
                value_limit = 12 if _line_norm(label) == "dori distance" else 4
                if len(value_parts) >= value_limit:
                    break
            value = " ".join(value_parts)
            if _line_norm(label) == "dori distance":
                value = _format_dori_distance_value(value_parts) or _format_dori_distance_flat_value(value) or value
        elif label and value:
            value_parts = [value]
            lookahead = index + 1
            while lookahead < len(lines):
                next_line = lines[lookahead]
                next_norm = _line_norm(next_line)
                if _is_stop_section(next_norm):
                    break
                if next_norm in _TECHNICAL_SECTIONS:
                    break
                next_label, _next_value = _split_known_label_value(next_line)
                if next_label:
                    break
                if _skip_layout_line(next_line, next_norm):
                    lookahead += 1
                    consumed += 1
                    continue
                value_parts.append(next_line)
                lookahead += 1
                consumed += 1
                value_limit = 12 if _line_norm(label) == "dori distance" else 4
                if len(value_parts) >= value_limit:
                    break
            value = " ".join(value_parts)
            if _line_norm(label) == "dori distance":
                value = _format_dori_distance_flat_value(value) or _format_dori_distance_value(value_parts) or value

        if label and value:
            entry = _entry_from_label_value(section=section, label=label, value=value)
            if entry:
                output.append(entry)
        index += consumed
    return output


def _split_known_label_value(line: str) -> tuple[str, str]:
    line_norm = _line_norm(line)
    for normalized_label, canonical_label in sorted(
        _TABLE_FIELD_LABELS_BY_NORM.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):
        if line_norm == normalized_label:
            return canonical_label, ""
        if line_norm.startswith(normalized_label + " "):
            value = re.sub(
                _label_prefix_pattern(canonical_label),
                "",
                line,
                count=1,
                flags=re.IGNORECASE,
            ).strip()
            if not value:
                value = re.sub(
                    rf"^\s*{re.escape(canonical_label)}\s*",
                    "",
                    line,
                    flags=re.IGNORECASE,
                ).strip()
            return canonical_label, value
    return "", ""


def _label_prefix_pattern(label: str) -> str:
    tokens = re.findall(r"[a-z0-9]+", str(label or "").lower())
    if not tokens:
        return r"^\s*$"
    separator = r"[\s/_.\-–—]*"
    return r"^\s*" + separator.join(re.escape(token) for token in tokens) + r"\b\s*[:\-–—]?\s*"


def _entry_from_label_value(*, section: str, label: str, value: str) -> dict[str, str] | None:
    clean_label = _clean_value(label)
    clean_value = _clean_value(value)
    if not clean_label or not clean_value or _looks_like_non_editable_value(clean_value):
        return None
    if _is_table_header_row(clean_label, clean_value):
        return None
    display_label = clean_label
    normalized_label_source = clean_label
    if section and section in _TECHNICAL_SECTIONS:
        section_title = section.title()
        display_label = f"{section_title} - {clean_label}"
        normalized_label_source = f"{section} {clean_label}"
    return {
        "label": display_label,
        "value": clean_value,
        "normalized_label": _normalize_field_name(normalized_label_source),
    }


def _section_before(text: str, position: int) -> str:
    prefix = text[:position]
    candidates = [
        _strip_tags(line).strip(" #")
        for line in re.split(r"\n+", prefix[-1200:])
        if _strip_tags(line).strip(" #")
    ]
    for candidate in reversed(candidates[-12:]):
        normalized = _line_norm(candidate)
        if normalized in _TECHNICAL_SECTIONS or normalized in _STOP_SECTIONS:
            return normalized
    return ""


def _clean_html_cell(value: str) -> str:
    cleaned = re.sub(r"<br\s*/?>", " ", value or "", flags=re.IGNORECASE)
    cleaned = _strip_tags(cleaned)
    cleaned = unescape(cleaned)
    cleaned = cleaned.replace("\\(", "").replace("\\)", "")
    cleaned = re.sub(r"\\text\{([^}]*)\}", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _strip_tags(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value or "")


def _line_norm(value: str) -> str:
    normalized = normalize_for_spec_match(value)
    normalized = normalized.replace("/", " ")
    normalized = re.sub(r"[^a-z0-9. ]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def _is_stop_section(line_norm: str) -> bool:
    return line_norm in _STOP_SECTIONS


def _skip_layout_line(line: str, line_norm: str) -> bool:
    if not line_norm:
        return True
    if "|" in str(line or ""):
        return True
    if "dahuasecurity.com" in line_norm or line_norm.startswith("lite ai series"):
        return True
    if line_norm.startswith("technical specification"):
        return True
    if re.fullmatch(r"page\s+\d+", line_norm):
        return True
    return False


def _is_table_header_row(label: str, value: str) -> bool:
    normalized = f"{_line_norm(label)} {_line_norm(value)}".strip()
    return normalized in {
        "type model description",
        "detect observe recognize identify",
        "ceiling mount junction mount power box mount",
        "pole mount corner mount parapet mount",
    }


def _format_dori_distance_value(parts: Sequence[str]) -> str:
    cleaned = [_clean_value(part) for part in parts if _clean_value(part)]
    if len(cleaned) < 8:
        if len(cleaned) == 1:
            return _format_dori_distance_flat_value(cleaned[0])
        return ""
    headings = [_line_norm(part) for part in cleaned[:4]]
    if headings != ["detect", "observe", "recognize", "identify"]:
        return _format_dori_distance_flat_value(" ".join(cleaned))

    values: list[str] = []
    index = 4
    while index < len(cleaned):
        current = cleaned[index]
        if index + 1 < len(cleaned) and cleaned[index + 1].startswith("("):
            current = f"{current} {cleaned[index + 1]}"
            index += 2
        else:
            index += 1
        values.append(current)
        if len(values) >= 4:
            break
    if len(values) < 4:
        return ""
    return _format_dori_pairs(values)


def _format_dori_distance_flat_value(value: str) -> str:
    text = _clean_value(value)
    if not re.match(r"^detect\s+observe\s+recognize\s+identify\b", text, flags=re.IGNORECASE):
        return ""
    rest = re.sub(
        r"^detect\s+observe\s+recognize\s+identify\s*",
        "",
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    values = re.findall(r"\d+(?:\.\d+)?\s*m\s*\([^)]*ft\)", rest, flags=re.IGNORECASE)
    if len(values) < 4:
        return ""
    return _format_dori_pairs(values[:4])


def _format_dori_pairs(values: Sequence[str]) -> str:
    if len(values) < 4:
        return ""
    cleaned_values = [re.sub(r"\s+", " ", value).strip() for value in values[:4]]
    cleaned_values = [re.sub(r"\s*\(", " (", value) for value in cleaned_values]
    return "; ".join(
        f"{heading}: {value}"
        for heading, value in zip(("Detect", "Observe", "Recognize", "Identify"), cleaned_values)
    )


def _field_name_for_entry(entry: Mapping[str, Any]) -> str:
    normalized_label = str(entry.get("normalized_label") or "").strip()
    if normalized_label:
        normalized_label = re.sub(r"[^a-z0-9_]+", "_", normalized_label.lower())
        normalized_label = re.sub(r"_+", "_", normalized_label).strip("_")
        if normalized_label:
            return normalized_label[:120]
    return _normalize_field_name(str(entry.get("label") or ""))


def _normalize_field_name(label: str) -> str:
    normalized = normalize_for_spec_match(label)
    normalized = normalized.replace("/", " ")
    normalized = re.sub(r"[^a-z0-9 ]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        return ""
    return normalized.replace(" ", "_")[:120].strip("_")


def _unique_field_name(field_name: str, used_field_names: set[str]) -> str:
    if field_name not in used_field_names:
        return field_name
    for index in range(2, 1000):
        candidate = f"{field_name}_{index}"
        if candidate not in used_field_names:
            return candidate
    return field_name


def _clean_value(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).strip(" -:|")


def _looks_like_non_editable_value(value: str) -> bool:
    lowered = value.strip().lower()
    if not lowered or lowered in {"n/a", "na", "none", "not available", "-", "?"}:
        return True
    if lowered.startswith(("http://", "https://")):
        return True
    return len(value) > 500


def _resolve_pdf_anchor(
    *,
    pdf_doc: Any,
    pages_by_page: Mapping[int, Any],
    pdf_bytes_supplied: bool,
    pdf_open_failed: bool,
    textpages_by_page: Mapping[int, Any],
    label_rects_by_page: Mapping[int, Sequence[Any]],
    label: str,
    value: str,
) -> dict[str, Any]:
    if not pdf_bytes_supplied or not value:
        return {}
    if pdf_open_failed or pdf_doc is None:
        return {"pdf_anchor_status": "unresolved"}

    matches: list[tuple[int, list[Any]]] = []
    anchor_candidates: list[dict[str, Any]] = []
    if len(value) <= 320:
        for page_index, page in pages_by_page.items():
            rects: list[Any] = []
            for variant in _pdf_search_variants(value):
                found = _search_pdf_page(
                    page=page,
                    text=variant,
                    textpage=textpages_by_page.get(page_index),
                )
                if found:
                    rects = found
                    break
            if rects:
                matches.append((page_index, rects))

        total = sum(len(rects) for _, rects in matches)
        if total == 1:
            page_index, rects = matches[0]
            return _pdf_anchor_payload(page_index=page_index, rect=rects[0], value=value)
        if total > 1:
            anchor_candidates = _pdf_anchor_candidates(
                pages_by_page=pages_by_page,
                textpages_by_page=textpages_by_page,
                matches=matches,
                label=label,
                value=value,
            )

    anchored_rect = _resolve_pdf_anchor_near_label(
        pdf_doc=pdf_doc,
        pages_by_page=pages_by_page,
        textpages_by_page=textpages_by_page,
        label_rects_by_page=label_rects_by_page,
        matches=matches,
        label=label,
        value=value,
    )
    if anchored_rect is None:
        payload = {"pdf_anchor_status": "unresolved"}
        if anchor_candidates:
            payload["pdf_anchor_candidates"] = anchor_candidates
        return payload
    page_index, rect = anchored_rect
    return _pdf_anchor_payload(
        page_index=page_index,
        rect=rect,
        value=value,
        candidates=anchor_candidates,
    )


def _pdf_anchor_payload(
    *,
    page_index: int,
    rect: Any,
    value: str,
    candidates: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    payload = {
        "pdf_anchor_status": "unique",
        "page_number": page_index + 1,
        "text_anchor": value,
        "rects_json": _pdf_rects_json(rect),
    }
    if candidates:
        payload["pdf_anchor_candidates"] = list(candidates)
    return payload


def _pdf_anchor_candidates(
    *,
    pages_by_page: Mapping[int, Any],
    textpages_by_page: Mapping[int, Any],
    matches: Sequence[tuple[int, Sequence[Any]]],
    label: str,
    value: str,
    max_candidates: int = 12,
) -> list[dict[str, Any]]:
    label_terms = _pdf_label_terms(label)
    candidates: list[tuple[tuple[float, float, float, float], dict[str, Any]]] = []

    for page_index, value_rects in matches:
        page = pages_by_page.get(page_index)
        if page is None:
            continue
        label_rects = (
            _find_pdf_label_rects(
                page=page,
                label_terms=label_terms,
                textpage=textpages_by_page.get(page_index),
            )
            if label_terms
            else []
        )
        for rect in value_rects:
            score = _best_pdf_label_score(label_rects, rect)
            sort_score = score if score is not None else 1_000_000.0
            candidates.append((
                (sort_score, float(page_index), float(rect.y0), float(rect.x0)),
                {
                    "page_number": page_index + 1,
                    "text_anchor": value,
                    "rects_json": _pdf_rects_json(rect),
                    "snippet": _pdf_rect_snippet(page, rect, value),
                    "match_score": round(float(score), 3) if score is not None else None,
                },
            ))

    candidates.sort(key=lambda item: item[0])
    return [payload for _, payload in candidates[:max(1, int(max_candidates or 12))]]


def _best_pdf_label_score(label_rects: Sequence[Any], value_rect: Any) -> float | None:
    best: float | None = None
    for label_rect in label_rects:
        score = _pdf_label_value_score(label_rect, value_rect)
        if score is None:
            continue
        if best is None or score < best:
            best = score
    return best


def _pdf_rects_json(rect: Any) -> str:
    return json.dumps(
        [[rect.x0, rect.y0, rect.x1, rect.y1]],
        ensure_ascii=True,
        separators=(",", ":"),
    )


def _pdf_rect_snippet(page: Any, rect: Any, value: str) -> str:
    try:
        words = page.get_text("words")
    except Exception:
        return value
    if not words:
        return value

    center_y = (float(rect.y0) + float(rect.y1)) / 2
    tolerance = max(float(rect.height) * 1.5, 7.0)
    x_min = float(rect.x0) - 220.0
    x_max = float(rect.x1) + 260.0
    selected: list[tuple[float, float, str]] = []
    for word in words:
        if len(word) < 5:
            continue
        x0, y0, x1, y1, text = word[:5]
        word_center_y = (float(y0) + float(y1)) / 2
        if abs(word_center_y - center_y) > tolerance:
            continue
        if float(x1) < x_min or float(x0) > x_max:
            continue
        selected.append((float(y0), float(x0), str(text)))

    if not selected:
        return value
    selected.sort(key=lambda item: (round(item[0] / 3.0), item[1]))
    snippet = _clean_value(" ".join(item[2] for item in selected))
    if not snippet:
        return value
    if len(snippet) > 180:
        return snippet[:177].rstrip() + "..."
    return snippet


def _resolve_pdf_anchor_near_label(
    *,
    pdf_doc: Any,
    pages_by_page: Mapping[int, Any],
    textpages_by_page: Mapping[int, Any],
    label_rects_by_page: Mapping[int, Sequence[Any]],
    matches: Sequence[tuple[int, Sequence[Any]]],
    label: str,
    value: str,
) -> tuple[int, Any] | None:
    label_terms = _pdf_label_terms(label)
    if not label_terms:
        return None

    if matches:
        best: tuple[float, int, Any] | None = None
        for page_index, value_rects in matches:
            page = pages_by_page.get(page_index) or pdf_doc[page_index]
            label_rects = _find_pdf_label_rects(
                page=page,
                label_terms=label_terms,
                textpage=textpages_by_page.get(page_index),
            )
            if not label_rects:
                continue
            for label_rect in label_rects:
                for value_rect in value_rects:
                    score = _pdf_label_value_score(label_rect, value_rect)
                    if score is None:
                        continue
                    if best is None or score < best[0]:
                        best = (score, page_index, value_rect)
        if best is not None:
            return best[1], best[2]

    for page_index, page in pages_by_page.items():
        label_rects = _find_pdf_label_rects(
            page=page,
            label_terms=label_terms,
            textpage=textpages_by_page.get(page_index),
        )
        if not label_rects:
            continue
        known_label_rects = list(label_rects_by_page.get(page_index, ()))
        for label_rect in label_rects:
            value_rect = _table_value_rect_for_label(
                page=page,
                label_rect=label_rect,
                known_label_rects=known_label_rects,
                expected_value=value,
            )
            if value_rect is not None:
                return page_index, value_rect
    return None


def _collect_pdf_textpages_by_page(pages_by_page: Mapping[int, Any]) -> dict[int, Any]:
    return {page_index: page.get_textpage() for page_index, page in pages_by_page.items()}


def _collect_known_label_rects_by_page(
    pages_by_page: Mapping[int, Any],
    *,
    textpages_by_page: Mapping[int, Any],
) -> dict[int, list[Any]]:
    output: dict[int, list[Any]] = {}
    terms: list[str] = []
    for label in _TABLE_FIELD_LABELS:
        for term in _pdf_label_terms(label):
            if term not in terms:
                terms.append(term)

    for page_index, page in pages_by_page.items():
        rects: list[Any] = []
        textpage = textpages_by_page.get(page_index)
        for term in terms:
            rects.extend(_search_pdf_page(page=page, text=term, textpage=textpage))
        output[page_index] = _dedupe_rects(rects)
    return output


def _find_pdf_label_rects(
    *,
    page: Any,
    label_terms: Sequence[str],
    textpage: Any | None,
) -> list[Any]:
    rects: list[Any] = []
    for term in label_terms:
        rects.extend(_search_pdf_page(page=page, text=term, textpage=textpage))
    return _dedupe_rects(rects)


def _search_pdf_page(*, page: Any, text: str, textpage: Any | None) -> list[Any]:
    if textpage is None:
        return page.search_for(text)
    return page.search_for(text, textpage=textpage)


def _pdf_label_terms(label: str) -> tuple[str, ...]:
    raw = str(label or "").strip()
    if not raw:
        return ()
    candidates = [raw]
    if " - " in raw:
        candidates.append(raw.rsplit(" - ", 1)[-1])
    if "|" in raw:
        candidates.extend(part.strip() for part in raw.split("|"))
    if _normalize_field_name(raw) == "built_in_ir_led_max_ir_distance":
        candidates.extend(
            (
                "Built-in IR LED",
                "max IR distance",
                "IR Distance",
            )
        )

    output: list[str] = []
    for candidate in candidates:
        candidate = _clean_value(candidate)
        if len(candidate) >= 2 and candidate not in output:
            output.append(candidate)
    return tuple(output)


def _dedupe_rects(rects: Sequence[Any]) -> list[Any]:
    output: list[Any] = []
    seen: set[tuple[int, int, int, int]] = set()
    for rect in rects:
        key = (
            round(float(rect.x0) * 10),
            round(float(rect.y0) * 10),
            round(float(rect.x1) * 10),
            round(float(rect.y1) * 10),
        )
        if key in seen:
            continue
        seen.add(key)
        output.append(rect)
    return output


def _pdf_label_value_score(label_rect: Any, value_rect: Any) -> float | None:
    label_center_y = (label_rect.y0 + label_rect.y1) / 2
    value_center_y = (value_rect.y0 + value_rect.y1) / 2
    vertical_distance = abs(label_center_y - value_center_y)
    max_row_height = max(label_rect.height, value_rect.height, 1.0)
    vertical_gap = max(0.0, max(label_rect.y0, value_rect.y0) - min(label_rect.y1, value_rect.y1))
    same_row = vertical_distance <= max_row_height * 1.8 or vertical_gap <= max_row_height * 0.35
    if not same_row and vertical_distance > 42:
        return None

    horizontal_distance = max(0.0, value_rect.x0 - label_rect.x1)
    right_side_penalty = 0.0 if value_rect.x0 >= label_rect.x0 else 80.0
    inline_penalty = 50.0 if horizontal_distance < 8.0 else 0.0
    return vertical_distance * 4.0 + horizontal_distance * 0.02 + right_side_penalty + inline_penalty


def _table_value_rect_for_label(
    *,
    page: Any,
    label_rect: Any,
    known_label_rects: Sequence[Any],
    expected_value: str,
) -> Any | None:
    try:
        import fitz
    except Exception:
        return None

    words = page.get_text("words")
    if not words:
        return None

    row_height = max(float(label_rect.height), 6.0)
    value_x_min = float(label_rect.x1) + 8.0
    y_min = float(label_rect.y0) - row_height * 0.75
    y_max = _next_label_y(label_rect=label_rect, known_label_rects=known_label_rects)
    if y_max is None:
        y_max = float(label_rect.y1) + row_height * 4.2
    else:
        y_max = max(float(label_rect.y1), y_max - 1.0)

    selected: list[tuple[float, float, float, float, str]] = []
    for word in words:
        if len(word) < 5:
            continue
        x0, y0, x1, y1, text = word[:5]
        if float(x0) < value_x_min:
            continue
        if float(y1) < y_min or float(y0) > y_max:
            continue
        selected.append((float(x0), float(y0), float(x1), float(y1), str(text)))

    if not selected:
        return None

    selected.sort(key=lambda item: (round(item[1] / 3.0), item[0]))
    selected_text = _clean_value(" ".join(item[4] for item in selected))
    if not _pdf_selected_text_matches_expected(selected_text, expected_value):
        return None

    rect = fitz.Rect(selected[0][0], selected[0][1], selected[0][2], selected[0][3])
    for x0, y0, x1, y1, _text in selected[1:]:
        rect |= fitz.Rect(x0, y0, x1, y1)
    return rect


def _next_label_y(*, label_rect: Any, known_label_rects: Sequence[Any]) -> float | None:
    candidates = [
        float(rect.y0)
        for rect in known_label_rects
        if float(rect.y0) > float(label_rect.y0) + 1.0
        and abs(float(rect.x0) - float(label_rect.x0)) <= 36.0
    ]
    return min(candidates) if candidates else None


def _pdf_selected_text_matches_expected(selected_text: str, expected_value: str) -> bool:
    selected_norm = _pdf_compare_norm(selected_text)
    expected_norm = _pdf_compare_norm(expected_value)
    if not selected_norm or not expected_norm:
        return False
    if selected_norm in expected_norm or expected_norm in selected_norm:
        return True

    expected_tokens = [token for token in expected_norm.split() if len(token) >= 2]
    if not expected_tokens:
        return False
    selected_token_set = set(selected_norm.split())
    matched = sum(1 for token in expected_tokens if token in selected_token_set)
    threshold = 1 if len(expected_tokens) <= 2 else max(2, int(len(expected_tokens) * 0.6))
    return matched >= threshold


def _pdf_compare_norm(value: str) -> str:
    normalized = normalize_for_spec_match(value)
    normalized = normalized.replace("/", " ")
    normalized = re.sub(r"[^a-z0-9.]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def _pdf_search_variants(value: str) -> tuple[str, ...]:
    variants = [value]
    collapsed = re.sub(r"\s+", " ", value).strip()
    if collapsed != value:
        variants.append(collapsed)
    unit_spaceless = re.sub(
        r"(\d)\s+(dB|fps|mm|m|lux|MP|kg|W|V|A|Hz|ms|ft|in)\b",
        r"\1\2",
        collapsed,
        flags=re.IGNORECASE,
    )
    if unit_spaceless not in variants:
        variants.append(unit_spaceless)
    unit_spaced = re.sub(
        r"(\d)(dB|fps|mm|m|lux|MP|kg|W|V|A|Hz|ms|ft|in)\b",
        r"\1 \2",
        collapsed,
        flags=re.IGNORECASE,
    )
    if unit_spaced not in variants:
        variants.append(unit_spaced)
    dash_normalized = collapsed.replace("\u2013", "-").replace("\u2014", "-")
    if dash_normalized not in variants:
        variants.append(dash_normalized)
    return tuple(variant for variant in variants if variant)
