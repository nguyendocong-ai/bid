from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from src.services.datasheet_relevance import normalize_for_spec_match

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
STRUCTURED_SPEC_CONTENT_PREFIXES = ("datasheet_spec:", "datasheet_highlight:")
FIELD_CHUNK_PATTERN = re.compile(
    r"(^|(?<=[\.,;])\s+)(?P<label>(?!https?\b)[A-Za-z][A-Za-z0-9()./+\-& ]{0,60}?):\s*"
)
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
    text = _normalize_datasheet_content(datasheet_content)
    if not text:
        return []

    output: list[StructuredDatasheetSpecEntry] = []
    seen: set[tuple[str, str]] = set()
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
            if len(output) >= max(1, int(max_items)):
                return output
    return output


def serialize_structured_datasheet_specs(entries: list[StructuredDatasheetSpecEntry]) -> str:
    return json.dumps([entry.to_dict() for entry in entries], ensure_ascii=True, separators=(",", ":"))


def deserialize_structured_datasheet_specs(payload: str | None) -> list[dict[str, str]]:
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
    cleaned = re.sub(r"\s+", " ", (chunk or "").strip()).strip(" -:|")
    if not cleaned or ":" not in cleaned:
        return None
    label, value = (part.strip() for part in cleaned.split(":", 1))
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


def _normalize_label(label: str) -> str:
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
