from __future__ import annotations

"""Công cụ chuyển dữ liệu datasheet sang dạng evidence để server/UI và retrieval dùng lại."""

import re
from typing import Any

from src.services.datasheet_relevance import (
    extract_relevant_datasheet_specs,
    normalize_for_spec_match,
    split_technical_spec_entries,
    summarize_datasheet_content,
)


_REPEATED_LABEL_PATTERN = re.compile(
    r"^(?P<prefix>-\s*)?(?P<label>[^:\n]+):\s+(?P=label):\s+(?P<rest>.+)$",
    re.IGNORECASE,
)
_LABELED_LINE_PATTERN = re.compile(
    r"^(?P<prefix>[-+•?]\s*)?(?P<label>[^:\n]+):\s*(?P<value>.+)$",
    re.IGNORECASE,
)
_LOW_SIGNAL_FRAGMENT_PATTERN = re.compile(r"^(?:with|and|or|va|voi|n/?a|none|null|\W*)$", re.IGNORECASE)
# Một số label có thể kéo theo từ khóa nhiễu riêng, nên cần lọc theo ngữ cảnh.
_LABEL_REJECT_TERMS: dict[str, tuple[str, ...]] = {
    "cpu": ("graphics", "gpu", "nvidia", "radeon", "ssd", "hdd", "storage", "windows", "operating system", "ddr", "dimm"),
    "memory": ("graphics", "gpu", "nvidia", "radeon", "ssd", "hdd", "storage", "processor", "cpu", "cores", "threads", "cache", "windows", "operating system"),
    "hard disks": ("graphics", "gpu", "nvidia", "radeon", "processor", "cpu", "cores", "threads", "windows", "operating system", "ddr", "dimm"),
    "graphic card": ("ssd", "hdd", "storage", "processor", "cpu", "windows", "operating system"),
    "window": ("processor", "cpu", "ghz", "cores", "threads", "cache", "ssd", "hdd", "storage", "graphics", "gpu", "dimm", "ddr"),
    "form factor": ("processor", "cpu", "ghz", "windows", "graphics", "ssd", "hdd", "storage"),
    "power": ("processor", "cpu", "windows", "graphics", "ssd", "hdd", "storage"),
}
_PREFERRED_CONSTRAINT_DISPLAY_LABELS: dict[str, str] = {
    "sensor_format": "Cảm biến",
    "resolution": "Độ phân giải",
    "focal_length_mm": "Tiêu cự",
    "focal_length": "Tiêu cự",
    "ir_range_m": "Hồng ngoại (IR)",
    "ir_range": "Hồng ngoại (IR)",
    "frame_rate_fps": "Tốc độ khung hình",
    "frame_rate": "Tốc độ khung hình",
    "video_compression": "Chuẩn nén",
    "wdr_support": "Chống ngược sáng",
    "audio_function": "Chức năng thu âm",
    "protocols": "Giao thức",
    "supported_network_protocols": "Giao thức",
    "poe_support": "PoE",
    "protection_rating": "Tiêu chuẩn bảo vệ",
}
_CAMERA_CONSTRAINT_SEMANTIC_KEYS = {
    "sensor_format",
    "resolution",
    "focal_length",
    "video_compression",
    "wdr_support",
    "audio_function",
    "ir_range",
    "frame_rate",
    "protocols",
    "poe_support",
    "protection_rating",
}
_CANDIDATE_RAW_EVIDENCE_CHAR_LIMIT = 8000
_RAW_EVIDENCE_TOKEN_PATTERN = re.compile(r"[a-z0-9][a-z0-9/_+\-\.]{2,}", re.IGNORECASE)
_RAW_EVIDENCE_NUMERIC_PATTERN = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mp|fps|hz|khz|mhz|ghz|gb|tb|mb|mm|cm|m|kg|w|kw|v|a|inch|in|lux|db|%)\b",
    re.IGNORECASE,
)
_RAW_EVIDENCE_STOPWORDS = {
    "camera",
    "network",
    "fixed",
    "focal",
    "bullet",
    "dome",
    "product",
    "type",
    "device",
    "minimum",
    "min",
    "max",
    "support",
    "supported",
    "ho",
    "tro",
    "toi",
    "thieu",
    "kenh",
    "hang",
    "hoa",
    "thiet",
    "bi",
    "yeu",
    "cau",
    "thong",
    "so",
}


def render_normalized_datasheet_specs(normalized_specs: Any) -> str:
    """Render normalized specs thành text nhiều dòng theo dạng `label: value`."""
    lines: list[str] = []
    for label, value in _iter_normalized_spec_pairs(normalized_specs):
        lines.append(f"{label}: {value}")
    return "\n".join(lines)


def render_structured_datasheet_specs(structured_specs: list[dict[str, str]] | None) -> str:
    """Render structured specs thành text nhiều dòng để UI/relevance dùng lại."""
    lines: list[str] = []
    for item in structured_specs or []:
        label = _clean_spec_label(
            item.get("label")
            or item.get("field_name")
            or item.get("normalized_label")
            or ""
        )
        value = _clean_spec_value(item.get("value") or item.get("normalized_value") or "")
        if not label or not value:
            continue
        lines.append(f"{label}: {value}")
    return "\n".join(lines)


def dedupe_datasheet_spec_labels(value: str) -> str:
    """Gộp các dòng spec trùng label, đồng thời giữ nguyên thứ tự xuất hiện gốc."""
    output: list[str] = []
    ordered_items: list[tuple[str, str]] = []
    labeled_entries: dict[str, dict[str, Any]] = {}
    seen_unlabeled: set[str] = set()
    for raw_line in (value or "").splitlines():
        line = raw_line.rstrip()
        match = _REPEATED_LABEL_PATTERN.match(line)
        if match:
            prefix = match.group("prefix") or ""
            label = match.group("label").strip()
            rest = match.group("rest").strip()
            line = f"{prefix}{label}: {rest}"
        labeled_match = _LABELED_LINE_PATTERN.match(line.strip())
        if not labeled_match:
            signature = re.sub(r"\s+", " ", line).strip().lower()
            if signature and signature not in seen_unlabeled:
                seen_unlabeled.add(signature)
                ordered_items.append(("text", line))
            continue

        prefix = labeled_match.group("prefix") or ""
        label = labeled_match.group("label").strip()
        value_text = labeled_match.group("value").strip()
        label_key = _semantic_label_key(label, value_text=value_text)
        if not label_key or not value_text:
            signature = re.sub(r"\s+", " ", line).strip().lower()
            if signature and signature not in seen_unlabeled:
                seen_unlabeled.add(signature)
                ordered_items.append(("text", line))
            continue

        entry = labeled_entries.get(label_key)
        if entry is None:
            entry = {"prefix": prefix, "label": label, "label_key": label_key, "fragments": []}
            labeled_entries[label_key] = entry
            ordered_items.append(("label", label_key))
        for fragment in _split_value_fragments(value_text):
            cleaned_fragment = _clean_fragment(fragment)
            if not cleaned_fragment:
                continue
            nested_labeled_match = _LABELED_LINE_PATTERN.match(cleaned_fragment)
            if nested_labeled_match and label_key in {"video_compression"}:
                nested_label = nested_labeled_match.group("label").strip()
                nested_value = nested_labeled_match.group("value").strip()
                nested_label_key = _semantic_label_key(nested_label, value_text=nested_value)
                if nested_label_key == label_key:
                    cleaned_fragment = _clean_fragment(nested_value)
                    if not cleaned_fragment:
                        continue
            if not _fragment_is_allowed_for_label(label_key, cleaned_fragment):
                continue
            _append_unique_fragment(entry["fragments"], cleaned_fragment)

    for item_type, payload in ordered_items:
        if item_type == "text":
            output.append(payload)
            continue
        entry = labeled_entries.get(payload)
        if not entry:
            continue
        fragments = _postprocess_fragments_for_label(
            str(entry.get("label_key") or payload),
            entry.get("fragments") or [],
        )
        if not fragments:
            continue
        prefix = str(entry.get("prefix") or "")
        label = str(entry.get("label") or "").strip()
        output.append(f"{prefix}{label}: {'; '.join(fragments)}")
    return "\n".join(output).strip()


def build_preferred_datasheet_spec_text(
    *,
    technical_spec_text: str,
    datasheet_content: str = "",
    datasheet_raw_text: str = "",
    structured_specs: list[dict[str, str]] | None = None,
    normalized_specs: Any = None,
    max_raw_evidence_chars: int | None = None,
) -> str:
    """Chọn phiên bản spec tốt nhất theo thứ tự: relevance extraction -> summary fallback."""
    effective_structured_specs = _ensure_runtime_structured_specs(
        structured_specs=structured_specs,
        datasheet_raw_text=datasheet_raw_text,
        datasheet_content=datasheet_content,
    )
    effective_normalized_specs = normalized_specs
    if _looks_like_low_quality_candidate_specs(
        structured_specs=effective_structured_specs,
        normalized_specs=normalized_specs,
    ):
        effective_structured_specs = None
        effective_normalized_specs = None
    evidence_raw_text = _build_bounded_raw_evidence(
        technical_spec_text=technical_spec_text,
        datasheet_raw_text=datasheet_raw_text,
        max_chars=max_raw_evidence_chars,
    )
    evidence_sources = _collect_evidence_sources(
        datasheet_content=datasheet_content,
        datasheet_raw_text=evidence_raw_text,
        structured_specs=effective_structured_specs,
        normalized_specs=effective_normalized_specs,
    )
    if not evidence_sources:
        return ""

    normalized_technical_spec = (technical_spec_text or "").strip()
    if normalized_technical_spec:
        primary_sources = _collect_primary_evidence_sources(
            structured_specs=effective_structured_specs,
            normalized_specs=effective_normalized_specs,
        )
        primary_extracted = _extract_datasheet_spec_lines(
            technical_spec_text=normalized_technical_spec,
            evidence_sources=primary_sources,
            combined_evidence="",
        )
        if _has_sufficient_extracted_evidence(
            technical_spec_text=normalized_technical_spec,
            extracted_lines=primary_extracted,
        ):
            return _finalize_datasheet_spec_text(
                technical_spec_text=normalized_technical_spec,
                value="\n".join(primary_extracted),
            )

        fallback_extracted = _extract_datasheet_spec_lines(
            technical_spec_text=normalized_technical_spec,
            evidence_sources=evidence_sources,
            combined_evidence=build_datasheet_relevance_corpus(
                datasheet_content=datasheet_content,
                datasheet_raw_text=evidence_raw_text,
                structured_specs=effective_structured_specs,
                normalized_specs=effective_normalized_specs,
                max_total_chars=16000,
                max_raw_chars=12000,
                max_content_chars=6000,
            ),
            initial_lines=primary_extracted,
        )
        if fallback_extracted:
            return _finalize_datasheet_spec_text(
                technical_spec_text=normalized_technical_spec,
                value="\n".join(fallback_extracted),
            )

    for source in evidence_sources:
        summary = summarize_datasheet_content(source)
        if summary:
            return _finalize_datasheet_spec_text(
                technical_spec_text=normalized_technical_spec,
                value=summary,
            )
    return ""


def build_candidate_datasheet_spec_text(
    *,
    technical_spec_text: str,
    datasheet_content: str = "",
    datasheet_raw_text: str = "",
    structured_specs: list[dict[str, str]] | None = None,
    normalized_specs: Any = None,
    requirement_schema: Any = None,
) -> str:
    effective_normalized_specs = normalized_specs
    if _looks_like_low_quality_candidate_specs(
        structured_specs=structured_specs,
        normalized_specs=normalized_specs,
    ):
        effective_normalized_specs = None
    value = build_preferred_datasheet_spec_text(
        technical_spec_text=technical_spec_text,
        datasheet_content=datasheet_content,
        datasheet_raw_text=datasheet_raw_text,
        structured_specs=structured_specs,
        normalized_specs=effective_normalized_specs,
        max_raw_evidence_chars=_CANDIDATE_RAW_EVIDENCE_CHAR_LIMIT,
    )
    if requirement_schema is None:
        return value
    if not _should_apply_camera_schema_pruning(requirement_schema):
        with_missing_constraints = _append_missing_constraint_spec_lines(
            spec_text=value,
            schema=requirement_schema,
            candidate_normalized_specs=effective_normalized_specs,
        )
        return with_missing_constraints or value
    pruned_value = _prune_low_signal_camera_candidate_lines(
        spec_text=value,
        schema=requirement_schema,
        candidate_normalized_specs=effective_normalized_specs,
    )
    with_missing_constraints = _append_missing_constraint_spec_lines(
        spec_text=pruned_value,
        schema=requirement_schema,
        candidate_normalized_specs=effective_normalized_specs,
    )
    pruned_to_schema = _prune_camera_candidate_lines_to_schema(
        spec_text=with_missing_constraints,
        schema=requirement_schema,
    )
    return pruned_to_schema or with_missing_constraints or pruned_value or value


def _normalize_constraint_field_semantic_key(field_name: str) -> str:
    normalized = str(field_name or "").strip().lower()
    if normalized in {"ir_range_m", "ir_range"}:
        return "ir_range"
    if normalized in {"frame_rate_fps", "frame_rate"}:
        return "frame_rate"
    if normalized in {"focal_length_mm", "focal_length"}:
        return "focal_length"
    if normalized in {"protocols", "supported_network_protocols"}:
        return "protocols"
    return normalized


def _schema_camera_constraint_semantic_keys(schema: Any) -> set[str]:
    output: set[str] = set()
    for constraint in (
        *(getattr(schema, "must_have", ()) or ()),
        *(getattr(schema, "should_have", ()) or ()),
    ):
        field_name = _normalize_constraint_field_semantic_key(getattr(constraint, "field", "") or "")
        if field_name in _CAMERA_CONSTRAINT_SEMANTIC_KEYS:
            output.add(field_name)
    return output


def _should_apply_camera_schema_pruning(schema: Any) -> bool:
    constraint_keys: set[str] = set()
    for constraint in (
        *(getattr(schema, "must_have", ()) or ()),
        *(getattr(schema, "should_have", ()) or ()),
    ):
        field_name = _normalize_constraint_field_semantic_key(getattr(constraint, "field", "") or "")
        if field_name:
            constraint_keys.add(field_name)
    return bool(constraint_keys) and constraint_keys <= _CAMERA_CONSTRAINT_SEMANTIC_KEYS


def _prune_low_signal_camera_candidate_lines(
    *,
    spec_text: str,
    schema: Any,
    candidate_normalized_specs: Any,
) -> str:
    lines = [line.rstrip() for line in str(spec_text or "").splitlines() if str(line or "").strip()]
    if not lines:
        return ""

    schema_camera_keys = _schema_camera_constraint_semantic_keys(schema)
    if not schema_camera_keys:
        return "\n".join(lines).strip()

    available_keys = {
        _normalize_constraint_field_semantic_key(str(item.get("field_name") or "").strip())
        for item in (candidate_normalized_specs or [])
        if isinstance(item, dict) and str(item.get("field_name") or "").strip()
    }
    cleanable_keys = schema_camera_keys & available_keys
    if not cleanable_keys:
        return "\n".join(lines).strip()

    output: list[str] = []
    for line in lines:
        line_keys = _collect_existing_constraint_semantic_keys(line) & cleanable_keys
        if line_keys and any(_is_low_signal_camera_schema_line(line, semantic_key=key) for key in line_keys):
            continue
        output.append(line)
    return "\n".join(output).strip()


def _prune_camera_candidate_lines_to_schema(*, spec_text: str, schema: Any) -> str:
    lines = [line.rstrip() for line in str(spec_text or "").splitlines() if str(line or "").strip()]
    if not lines:
        return ""

    allowed_keys = _schema_camera_constraint_semantic_keys(schema)
    if not allowed_keys:
        return "\n".join(lines).strip()

    output: list[str] = []
    for line in lines:
        semantic_keys = _collect_existing_constraint_semantic_keys(line)
        camera_keys = semantic_keys & _CAMERA_CONSTRAINT_SEMANTIC_KEYS
        if camera_keys:
            if any(_is_low_signal_camera_schema_line(line, semantic_key=key) for key in camera_keys):
                continue
            if camera_keys & allowed_keys:
                output.append(line)
            continue

        if _LABELED_LINE_PATTERN.match(str(line or "").strip()) is not None:
            continue
        if _infer_constraint_semantic_keys_from_text(line) & allowed_keys:
            output.append(line)
    return dedupe_datasheet_spec_labels("\n".join(output).strip())


def _is_low_signal_camera_schema_line(line: str, *, semantic_key: str) -> bool:
    candidate = str(line or "").strip()
    if not candidate:
        return False

    normalized = normalize_for_spec_match(candidate)
    match = _LABELED_LINE_PATTERN.match(candidate)
    if semantic_key == "sensor_format":
        return (
            normalized.startswith("1/")
            and (
                "sensor:" in normalized
                or "optical sensor size:" in normalized
                or "progressive cmos" in normalized
            )
        )
    if semantic_key == "audio_function":
        return "audio i/o:" in normalized or "audio system:" in normalized
    if semantic_key == "poe_support":
        if "ethernet lan" in normalized and "poe" in normalized:
            return True
        if "power source type" in normalized and match is not None:
            normalized_label = normalize_for_spec_match(match.group("label") or "")
            if normalized_label not in {"power", "poe", "power source type", "power over ethernet (poe)"}:
                return True
    return False


def _ensure_runtime_structured_specs(
    *,
    structured_specs: list[dict[str, str]] | None,
    datasheet_raw_text: str,
    datasheet_content: str,
) -> list[dict[str, str]] | None:
    existing = [dict(item) for item in (structured_specs or []) if isinstance(item, dict)]
    if existing:
        return existing

    source_text = str(datasheet_raw_text or "").strip()
    if not source_text or _looks_like_catalog_preview_text(source_text):
        return existing

    from src.services.datasheet_structured_specs import extract_structured_datasheet_specs

    recomputed = [entry.to_dict() for entry in extract_structured_datasheet_specs(source_text)]
    return recomputed or existing


def _looks_like_catalog_preview_text(value: str) -> bool:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return False
    preview_prefixes = (
        "ma_tbmt:",
        "device_index:",
        "device_label:",
        "product_type:",
        "supplier:",
        "product_name:",
        "datasheet_url:",
        "summary:",
        "icecat product:",
        "brand:",
        "category:",
        "source:",
    )
    return any(prefix in normalized for prefix in preview_prefixes)


def _looks_like_low_quality_candidate_specs(
    *,
    structured_specs: list[dict[str, str]] | None,
    normalized_specs: Any,
) -> bool:
    entries = [item for item in (structured_specs or []) if isinstance(item, dict)]
    if not entries:
        return False

    for item in entries:
        label = str(item.get("label") or item.get("normalized_label") or "").strip().lower()
        value = str(item.get("value") or item.get("normalized_value") or "").strip().lower()
        if label.startswith('{"name"') or '"groupid":' in value or '"rawvalue":' in value or '"value":' in value:
            return True

    suspicious_markers = (
        "max. resolution",
        "main stream",
        "video compression",
        "protocols",
        "security",
        "wide dynamic range",
        "motion detection",
    )
    embedded_field_markers = (
        "processor family:",
        "processor frequency:",
        "processor model:",
        "internal memory",
        "total storage capacity:",
        "hdd size:",
        "hdd interface:",
        "chassis type:",
        "source:",
    )
    for item in entries:
        value = str(item.get("value") or item.get("normalized_value") or "").strip()
        normalized_value = value.lower()
        if len(value) < 180:
            continue
        marker_count = sum(1 for marker in suspicious_markers if marker in normalized_value)
        if marker_count >= 2:
            return True
    embedded_marker_hits = 0
    for item in entries:
        value = str(item.get("value") or item.get("normalized_value") or "").strip().lower()
        if any(marker in value for marker in embedded_field_markers):
            embedded_marker_hits += 1
    if embedded_marker_hits >= 2:
        return True

    normalized_pairs = _iter_normalized_spec_pairs(normalized_specs)
    if not normalized_pairs:
        return False
    suspicious_value_count = 0
    for _label, value in normalized_pairs:
        lowered = str(value or "").lower()
        if '"groupid":' in lowered or '"rawvalue":' in lowered or '"value":' in lowered:
            suspicious_value_count += 1
    return suspicious_value_count > 0 and suspicious_value_count >= max(1, len(normalized_pairs) // 2)


def _build_bounded_raw_evidence(
    *,
    technical_spec_text: str,
    datasheet_raw_text: str,
    max_chars: int | None,
) -> str:
    normalized_raw_text = _normalize_text(datasheet_raw_text)
    if not normalized_raw_text:
        return ""

    limit = int(max_chars or 0)
    if limit <= 0 or len(normalized_raw_text) <= limit:
        return normalized_raw_text

    keyword_tokens, numeric_tokens = _raw_evidence_query_tokens(technical_spec_text)
    if not keyword_tokens and not numeric_tokens:
        return normalized_raw_text[:limit].strip()

    scored_chunks: list[tuple[int, int, str]] = []
    for index, chunk in enumerate(_split_raw_evidence_chunks(normalized_raw_text)):
        normalized_chunk = normalize_for_spec_match(chunk)
        if not normalized_chunk:
            continue
        keyword_hits = sum(1 for token in keyword_tokens if _raw_evidence_token_in_text(normalized_chunk, token))
        numeric_hits = sum(1 for token in numeric_tokens if token in normalized_chunk)
        if numeric_hits <= 0 and keyword_hits < 2:
            continue
        score = numeric_hits * 6 + min(12, keyword_hits)
        if ":" in chunk or "|" in chunk:
            score += 2
        if len(chunk) > 500:
            score -= 1
        if score <= 0:
            continue
        scored_chunks.append((score, index, chunk))

    if not scored_chunks:
        return normalized_raw_text[:limit].strip()

    scored_chunks.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    selected: list[tuple[int, str]] = []
    selected_chars = 0
    for _score, index, chunk in scored_chunks:
        cleaned_chunk = chunk[:limit].strip()
        if not cleaned_chunk:
            continue
        projected_chars = selected_chars + len(cleaned_chunk) + (2 if selected else 0)
        if projected_chars > limit and selected:
            continue
        selected.append((index, cleaned_chunk))
        selected_chars = projected_chars
        if selected_chars >= limit:
            break

    if not selected:
        return normalized_raw_text[:limit].strip()

    selected.sort(key=lambda item: item[0])
    return "\n".join(chunk for _index, chunk in selected)[:limit].strip()


def _raw_evidence_query_tokens(technical_spec_text: str) -> tuple[set[str], set[str]]:
    normalized_spec = normalize_for_spec_match(" ".join(split_technical_spec_entries(technical_spec_text)))
    if not normalized_spec:
        return set(), set()

    keyword_tokens = {
        token.strip().lower()
        for token in _RAW_EVIDENCE_TOKEN_PATTERN.findall(normalized_spec)
        if token and token.strip() and token.strip().lower() not in _RAW_EVIDENCE_STOPWORDS
    }
    numeric_tokens = {
        re.sub(r"\s+", " ", token).strip().lower()
        for token in _RAW_EVIDENCE_NUMERIC_PATTERN.findall(normalized_spec)
        if token and token.strip()
    }
    resolution_tokens = {
        re.sub(r"\s+", " ", token).strip().lower()
        for token in re.findall(r"\b\d{3,5}\s*[x×]\s*\d{3,5}\b", normalized_spec, flags=re.IGNORECASE)
        if token and token.strip()
    }
    numeric_tokens.update(resolution_tokens)
    return keyword_tokens, numeric_tokens


def _split_raw_evidence_chunks(value: str) -> list[str]:
    chunks: list[str] = []
    for raw_line in str(value or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line or "").strip()
        if not line:
            continue
        if len(line) <= 600:
            chunks.append(line)
            continue
        parts = [part.strip() for part in re.split(r"(?<=[\.;:])\s+", line) if part and part.strip()]
        chunks.extend(parts or [line])
    return [chunk for chunk in chunks if len(chunk) >= 8]


def _raw_evidence_token_in_text(normalized_text: str, token: str) -> bool:
    normalized_token = str(token or "").strip().lower()
    if not normalized_token:
        return False
    if re.fullmatch(r"[a-z0-9]+", normalized_token):
        return f" {normalized_token} " in f" {normalized_text} "
    return normalized_token in normalized_text


def build_datasheet_relevance_corpus(
    *,
    datasheet_content: str = "",
    datasheet_raw_text: str = "",
    structured_specs: list[dict[str, str]] | None = None,
    normalized_specs: Any = None,
    max_total_chars: int = 12000,
    max_raw_chars: int = 8000,
    max_content_chars: int = 4000,
) -> str:
    """Ghép nhiều lớp evidence thành corpus ngắn gọn để relevance extractor chấm điểm."""
    normalized_content = _normalize_text(datasheet_content, limit=max_content_chars)
    normalized_raw_text = _normalize_text(datasheet_raw_text, limit=max_raw_chars)
    evidence_sources = _collect_evidence_sources(
        datasheet_content=normalized_content,
        datasheet_raw_text=normalized_raw_text,
        structured_specs=structured_specs,
        normalized_specs=normalized_specs,
    )
    if not evidence_sources:
        return ""

    output: list[str] = []
    remaining = max(1, int(max_total_chars))
    for source in evidence_sources:
        if remaining <= 0:
            break
        chunk = source[:remaining].strip()
        if not chunk:
            continue
        output.append(chunk)
        remaining -= len(chunk)
        if remaining > 2:
            remaining -= 2
    return "\n\n".join(output).strip()


def _iter_normalized_spec_pairs(normalized_specs: Any) -> list[tuple[str, str]]:
    # Normalize đầu vào về danh sách `label, value` thống nhất, bất kể data gốc là dict hay list.
    if not normalized_specs:
        return []

    if isinstance(normalized_specs, dict):
        if isinstance(normalized_specs.get("items"), list):
            return _iter_normalized_spec_pairs(normalized_specs.get("items"))
        output: list[tuple[str, str]] = []
        for raw_label, raw_value in normalized_specs.items():
            if raw_value is None:
                continue
            if isinstance(raw_value, dict):
                value = (
                    raw_value.get("normalized_value")
                    or raw_value.get("value")
                    or raw_value.get("display_value")
                    or raw_value.get("raw_value")
                    or ""
                )
            else:
                value = raw_value
            label = _clean_spec_label(str(raw_label))
            cleaned_value = _clean_spec_value(str(value or ""))
            if label and cleaned_value:
                output.append((label, cleaned_value))
        return output

    output: list[tuple[str, str]] = []
    for item in normalized_specs:
        if not isinstance(item, dict):
            continue
        label = _clean_spec_label(
            str(
                item.get("display_label")
                or item.get("field_name")
                or item.get("normalized_label")
                or item.get("label")
                or ""
            )
        )
        value = _clean_spec_value(
            str(
                item.get("display_value")
                or item.get("normalized_value")
                or item.get("value")
                or item.get("raw_value")
                or ""
            )
        )
        if label and value:
            output.append((label, value))
    return output


def _collect_evidence_sources(
    *,
    datasheet_content: str,
    datasheet_raw_text: str,
    structured_specs: list[dict[str, str]] | None,
    normalized_specs: Any,
) -> list[str]:
    # Ưu tiên nguồn đã cấu trúc hơn, nhưng vẫn giữ raw text để có fallback khi extraction thiếu.
    rendered_normalized = render_normalized_datasheet_specs(normalized_specs)
    rendered_structured = render_structured_datasheet_specs(structured_specs)
    candidates = (
        rendered_normalized,
        rendered_structured,
        datasheet_raw_text,
        datasheet_content,
    )
    output: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized_candidate = _normalize_text(candidate)
        if not normalized_candidate:
            continue
        signature = re.sub(r"\s+", " ", normalized_candidate).strip().lower()
        if signature in seen:
            continue
        seen.add(signature)
        output.append(normalized_candidate)
    return output


def _collect_primary_evidence_sources(
    *,
    structured_specs: list[dict[str, str]] | None,
    normalized_specs: Any,
) -> list[str]:
    rendered_structured = render_structured_datasheet_specs(structured_specs)
    rendered_normalized = render_normalized_datasheet_specs(normalized_specs)
    output: list[str] = []
    seen: set[str] = set()
    for candidate in (rendered_structured, rendered_normalized):
        normalized_candidate = _normalize_text(candidate)
        if not normalized_candidate:
            continue
        signature = re.sub(r"\s+", " ", normalized_candidate).strip().lower()
        if signature in seen:
            continue
        seen.add(signature)
        output.append(normalized_candidate)
    return output


def _clean_spec_label(value: str) -> str:
    # Dọn label về dạng ngắn gọn, bỏ khoảng trắng và ký tự trang trí ở mép.
    cleaned = re.sub(r"\s+", " ", str(value or "").strip())
    cleaned = cleaned.strip(" -:|")
    if not cleaned:
        return ""
    if "_" in cleaned and " " not in cleaned:
        cleaned = cleaned.replace("_", " ")
    return cleaned


def _clean_spec_value(value: str) -> str:
    # Dọn value nhưng không can thiệp quá sâu để tránh làm mất thông tin đo đạc.
    cleaned = re.sub(r"\s+", " ", str(value or "").strip())
    return cleaned.strip(" -:|")


def _normalize_text(value: str, *, limit: int | None = None) -> str:
    # Chuẩn hóa text đầu vào trước khi so khớp/ghép source.
    cleaned = re.sub(r"\r\n?", "\n", str(value or "").strip())
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    if limit is not None and limit > 0 and len(cleaned) > limit:
        cleaned = cleaned[:limit]
    return cleaned.strip()


def _extend_unique_extracted_lines(output: list[str], seen: set[str], extracted: str) -> None:
    # Giữ các dòng trích xuất theo thứ tự gốc nhưng bỏ trùng giữa nhiều nguồn evidence.
    for raw_line in (extracted or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        signature = re.sub(r"\s+", " ", line).strip().lower()
        if signature in seen:
            continue
        seen.add(signature)
        output.append(line)


def _append_missing_constraint_spec_lines(
    *,
    spec_text: str,
    schema: Any,
    candidate_normalized_specs: Any,
) -> str:
    lines = [line.rstrip() for line in str(spec_text or "").splitlines() if str(line or "").strip()]
    normalized_existing: set[str] = set()
    for line in lines:
        normalized_existing.update(_collect_existing_constraint_semantic_keys(line))
    by_field: dict[str, dict[str, Any]] = {}
    for item in candidate_normalized_specs or []:
        if not isinstance(item, dict):
            continue
        field_name = str(item.get("field_name") or "").strip()
        if field_name and field_name not in by_field:
            by_field[field_name] = item

    for constraint in (
        *(getattr(schema, "must_have", ()) or ()),
        *(getattr(schema, "should_have", ()) or ()),
    ):
        field_name = str(getattr(constraint, "field", "") or "").strip()
        if not field_name:
            continue
        candidate = by_field.get(field_name)
        if candidate is None:
            continue
        display_label = _preferred_constraint_display_label(
            field_name=field_name,
            constraint_description=getattr(constraint, "description", ""),
            candidate_display_label=candidate.get("display_label"),
        )
        display_value = str(
            candidate.get("display_value")
            or candidate.get("value")
            or candidate.get("normalized_value")
            or ""
        ).strip()
        if not display_label or not display_value:
            continue
        normalized_label = _normalize_constraint_label_for_display(display_label, value_text=display_value)
        if normalized_label in normalized_existing:
            continue
        lines.append(f"- {display_label}: {display_value}")
        normalized_existing.add(normalized_label)
    return dedupe_datasheet_spec_labels("\n".join(lines).strip())


def _normalize_constraint_label_for_display(value: str, *, value_text: str = "") -> str:
    candidate = str(value or "").strip()
    if not candidate:
        return ""
    candidate = re.sub(r"^\s*[-+•●◦▪‣*]+\s*", "", candidate)
    candidate = candidate.split(":", 1)[0]
    candidate = re.sub(r"\s+", " ", candidate).strip()
    semantic_key = _semantic_label_key(candidate, value_text=value_text)
    return semantic_key or candidate.lower()


def _preferred_constraint_display_label(
    *,
    field_name: str,
    constraint_description: Any,
    candidate_display_label: Any,
) -> str:
    description = str(constraint_description or "").strip()
    mapped_label = _PREFERRED_CONSTRAINT_DISPLAY_LABELS.get(str(field_name or "").strip(), "")
    if description and normalize_for_spec_match(description) != normalize_for_spec_match(candidate_display_label or ""):
        return description
    if mapped_label:
        return mapped_label
    if description:
        return description
    candidate = str(candidate_display_label or "").strip()
    return candidate or str(field_name or "").strip()


def _collect_existing_constraint_semantic_keys(line: str) -> set[str]:
    candidate = str(line or "").strip()
    if not candidate:
        return set()

    output: set[str] = set()
    labeled_match = _LABELED_LINE_PATTERN.match(candidate)
    analysis_text = candidate
    if labeled_match:
        label = labeled_match.group("label")
        value_text = labeled_match.group("value")
        output.add(_normalize_constraint_label_for_display(label, value_text=value_text))
        analysis_text = f"{label}: {value_text}"
    else:
        normalized_label = _normalize_constraint_label_for_display(candidate)
        if normalized_label:
            output.add(normalized_label)

    output.update(_infer_constraint_semantic_keys_from_text(analysis_text))
    output.discard("")
    return output


def _infer_constraint_semantic_keys_from_text(value: str) -> set[str]:
    normalized = normalize_for_spec_match(value)
    if not normalized:
        return set()

    output: set[str] = set()
    if (
        "resolution" in normalized
        or "do phan giai" in normalized
        or re.search(r"\b\d{3,5}\s*[x×]\s*\d{3,5}\b", normalized)
        or re.search(r"\b\d+(?:[.,]\d+)?\s*mp\b", normalized)
    ):
        output.add("resolution")
    if (
        "cam bien" in normalized
        or "sensor" in normalized
        or "cmos" in normalized
        or re.search(r"\b1\s*/\s*\d(?:[.,]\d+)?\s*\"", value)
    ):
        output.add("sensor_format")
    if "focal length" in normalized or "tieu cu" in normalized or "lens/fov" in normalized or "fov" in normalized:
        output.add("focal_length")
    if (
        "video compression" in normalized
        or "compression formats" in normalized
        or "chuan nen" in normalized
        or "h 264" in normalized
        or "h 265" in normalized
    ):
        output.add("video_compression")
    if "wdr" in normalized or "wide dynamic range" in normalized or "chong nguoc sang" in normalized:
        output.add("wdr_support")
    if "microphone" in normalized or "thu am" in normalized or "tich hop mic" in normalized:
        output.add("audio_function")
    if (
        "ir range" in normalized
        or "hong ngoai" in normalized
        or "night vision distance" in normalized
        or "detect distance" in normalized
        or ("ir" in normalized and re.search(r"\b\d+(?:[.,]\d+)?\s*m\b", normalized))
    ):
        output.add("ir_range")
    if "frame rate" in normalized or "toc do khung hinh" in normalized or "fps" in normalized:
        output.add("frame_rate")
    if (
        "giao thuc" in normalized
        or "protocol" in normalized
        or "tcp/ip" in normalized
        or "rtsp" in normalized
        or "http" in normalized
        or "onvif" in normalized
    ):
        output.add("protocols")
    if "poe" in normalized or "802.3af" in normalized or "802.3at" in normalized or "power source type" in normalized:
        output.add("poe_support")
    if "protection" in normalized or "ip67" in normalized or "ik10" in normalized or "ik08" in normalized:
        output.add("protection_rating")
    return output


def _finalize_datasheet_spec_text(*, technical_spec_text: str, value: str) -> str:
    deduped = dedupe_datasheet_spec_labels(value)
    deduped = re.sub(r"\bFrame rate:", "Frame Rate:", deduped)
    deduped = re.sub(r"\bMaximum resolution:\s*", "Max. Resolution ", deduped, flags=re.IGNORECASE)
    return _reorder_datasheet_spec_text_by_technical_order(
        technical_spec_text=technical_spec_text,
        value=deduped,
    )


def _reorder_datasheet_spec_text_by_technical_order(*, technical_spec_text: str, value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""

    ordered_label_keys = _extract_technical_spec_label_order(technical_spec_text)
    if len(ordered_label_keys) < 2:
        return text

    blocks = _split_datasheet_output_blocks(text)
    if len(blocks) < 2:
        return text

    order_index = {label_key: index for index, label_key in enumerate(ordered_label_keys)}
    matched_buckets: list[list[str]] = [[] for _ in ordered_label_keys]
    unmatched_blocks: list[str] = []

    for block in blocks:
        block_label_key = _extract_datasheet_block_label_key(block)
        if block_label_key is None or block_label_key not in order_index:
            unmatched_blocks.append(block)
            continue
        matched_buckets[order_index[block_label_key]].append(block)

    output: list[str] = []
    for bucket in matched_buckets:
        output.extend(bucket)
    output.extend(unmatched_blocks)
    return "\n".join(output).strip()


def _extract_technical_spec_label_order(technical_spec_text: str) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    entries = split_technical_spec_entries(technical_spec_text)
    fallback_entries = _technical_spec_nonempty_lines(technical_spec_text)
    if len(fallback_entries) > len(entries):
        entries = fallback_entries
    for entry in entries:
        match = _LABELED_LINE_PATTERN.match(str(entry or "").strip())
        if not match:
            continue
        label_key = _normalize_label_key(match.group("label") or "")
        if not label_key or label_key in seen:
            continue
        seen.add(label_key)
        ordered.append(label_key)
    return ordered


def _technical_spec_nonempty_lines(technical_spec_text: str) -> list[str]:
    return [
        re.sub(r"\s+", " ", line).strip()
        for line in str(technical_spec_text or "").splitlines()
        if str(line or "").strip()
    ]


def _split_datasheet_output_blocks(value: str) -> list[str]:
    blocks: list[str] = []
    current_lines: list[str] = []
    for raw_line in str(value or "").splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            if current_lines:
                blocks.append("\n".join(current_lines).strip())
                current_lines = []
            continue

        is_new_labeled_line = _LABELED_LINE_PATTERN.match(line.strip()) is not None
        if current_lines and is_new_labeled_line:
            blocks.append("\n".join(current_lines).strip())
            current_lines = [line]
            continue

        current_lines.append(line)

    if current_lines:
        blocks.append("\n".join(current_lines).strip())
    return [block for block in blocks if block]


def _extract_datasheet_block_label_key(block: str) -> str | None:
    first_line = next((line.strip() for line in str(block or "").splitlines() if line.strip()), "")
    if not first_line:
        return None
    match = _LABELED_LINE_PATTERN.match(first_line)
    if match is None:
        return None
    label_key = _normalize_label_key(match.group("label") or "")
    return label_key or None


def _extract_datasheet_spec_lines(
    *,
    technical_spec_text: str,
    evidence_sources: list[str],
    combined_evidence: str = "",
    initial_lines: list[str] | None = None,
) -> list[str]:
    extracted_lines: list[str] = list(initial_lines or [])
    seen_extracted_lines: set[str] = {
        re.sub(r"\s+", " ", line).strip().lower()
        for line in extracted_lines
        if line and line.strip()
    }
    if combined_evidence:
        extracted = extract_relevant_datasheet_specs(technical_spec_text, combined_evidence)
        _extend_unique_extracted_lines(extracted_lines, seen_extracted_lines, extracted)
        _extend_unique_extracted_lines(
            extracted_lines,
            seen_extracted_lines,
            "\n".join(
                _extract_direct_labeled_evidence_lines(
                    technical_spec_text=technical_spec_text,
                    evidence_text=combined_evidence,
                )
            ),
        )
    for source in evidence_sources:
        extracted = extract_relevant_datasheet_specs(technical_spec_text, source)
        _extend_unique_extracted_lines(extracted_lines, seen_extracted_lines, extracted)
        _extend_unique_extracted_lines(
            extracted_lines,
            seen_extracted_lines,
            "\n".join(
                _extract_direct_labeled_evidence_lines(
                    technical_spec_text=technical_spec_text,
                    evidence_text=source,
                )
            ),
        )
    return extracted_lines


def _extract_direct_labeled_evidence_lines(*, technical_spec_text: str, evidence_text: str) -> list[str]:
    requested_label_keys = {
        _normalize_label_key(match.group("label") or "")
        for entry in _technical_spec_nonempty_lines(technical_spec_text)
        for match in [_LABELED_LINE_PATTERN.match(entry.strip())]
        if match is not None and _normalize_label_key(match.group("label") or "")
    }
    if not requested_label_keys:
        return []

    output: list[str] = []
    for line in str(evidence_text or "").splitlines():
        cleaned_line = line.strip()
        if not cleaned_line:
            continue
        match = _LABELED_LINE_PATTERN.match(cleaned_line)
        if match is None:
            continue
        label_key = _normalize_label_key(match.group("label") or "")
        if label_key in requested_label_keys:
            output.append(cleaned_line)
    return output


def _has_sufficient_extracted_evidence(*, technical_spec_text: str, extracted_lines: list[str]) -> bool:
    if not extracted_lines:
        return False
    expected_entries = split_technical_spec_entries(technical_spec_text)
    expected_count = max(len(expected_entries), len(_technical_spec_nonempty_lines(technical_spec_text)))
    if expected_count <= 1:
        return True
    extracted_count = len(extracted_lines)
    required_count = min(expected_count, max(2, (expected_count + 1) // 2))
    return extracted_count >= required_count


def _normalize_label_key(value: str) -> str:
    # Key chuẩn để gom các label cùng nghĩa nhưng khác spacing/casing.
    cleaned = re.sub(r"\s+", " ", str(value or "").strip()).strip(" -:|").lower()
    return cleaned


def _semantic_label_key(label: str, *, value_text: str = "") -> str:
    # Một số label khác ngôn ngữ nhưng cùng nghĩa nên cần chung key để tránh lặp.
    raw_key = _normalize_label_key(label)
    normalized_label = normalize_for_spec_match(label)
    normalized_value = normalize_for_spec_match(value_text)
    if not normalized_label:
        return raw_key
    label_core = normalized_label.rstrip(":").strip()

    if "dung luong o cung" in label_core or label_core == "storage capacity":
        return "storage_capacity"
    if (
        label_core in {
            "drive form factor",
            "drive size",
            "display size",
            "screen size",
        }
        or (
            label_core in {"kich thuoc", "kich co", "size"}
            and (
                '"' in value_text
                or "inch" in normalized_value
                or re.search(r"\b\d+(?:[.,]\d+)?\s*(?:in|inch)\b", normalized_value)
            )
        )
    ):
        return "size"
    if "toc do quay" in label_core or label_core in {"spindle speed", "rotation speed"}:
        return "spindle_speed"
    if "bo nho cache" in label_core or label_core in {"cache", "buffer size", "buffer"}:
        return "cache"
    if "chuan giao tiep" in label_core or label_core in {"interface", "hdd interface", "storage drive interface"}:
        return "interface"
    if "tinh nang khac" in label_core or label_core in {"other features", "features"}:
        return "storage_features"
    if label_core.startswith("do phan giai") or label_core in {
        "resolution",
        "maximum resolution",
        "max resolution",
        "max. resolution",
        "display resolution",
    }:
        return "resolution"
    if (
        "cam bien" in label_core
        or "optical sensor size" in label_core
        or label_core in {
            "image sensor",
            "sensor",
            "sensor type",
            "sensor size",
            "optical sensor size",
        }
    ):
        return "sensor_format"
    if (
        label_core.startswith("hong ngoai")
        or label_core in {
            "ir",
            "ir range",
            "night vision distance",
            "detect distance",
        }
    ):
        return "ir_range"
    if "toc do khung hinh" in label_core or label_core == "frame rate" or "fps" in label_core:
        return "frame_rate"
    if (
        "loai ong kinh" in label_core
        or "tieu cu" in label_core
        or "fov" in label_core
        or "focal length" in label_core
        or label_core in {
            "lens",
            "lens/fov",
            "focal length",
            "fixed focal length",
            "focal length & fov",
        }
    ):
        return "focal_length"
    if (
        "chuan nen" in label_core
        or label_core in {
            "video compression",
            "video compression formats",
        }
        or "h 264" in label_core
        or "h 265" in label_core
    ):
        return "video_compression"
    if (
        "chong nguoc sang" in label_core
        or label_core == "wdr"
        or "wide dynamic range" in label_core
    ):
        return "wdr_support"
    if (
        "thu am" in label_core
        or "microphone" in label_core
        or "audio system" in label_core
        or "audio i/o" in label_core
        or label_core in {"audio", "built in microphone", "built-in microphone"}
    ):
        return "audio_function"
    if (
        "giao thuc" in label_core
        or label_core in {
            "protocol",
            "protocols",
            "network protocols",
            "supported network protocols",
        }
    ):
        return "protocols"
    if "power source type" in label_core and "poe" in normalized_value:
        return "poe_support"
    if label_core in {"poe", "power over ethernet", "power over ethernet (poe)"}:
        return "poe_support"
    if label_core == "power" and "poe" in normalized_value:
        return "poe_support"
    if (
        "chuan bao ve" in label_core
        or "protection" in label_core
        or label_core in {"ip code", "international protection (ip) code"}
        or "ip67" in normalized_value
        or "ik10" in normalized_value
        or "ik08" in normalized_value
    ):
        return "protection_rating"
    return raw_key


def _split_value_fragments(value: str) -> list[str]:
    # Tách value thành các mảnh nhỏ hơn để lọc nhiễu và ghép lại an toàn hơn.
    fragments = [part.strip() for part in re.split(r"\s*;\s*", str(value or "").strip()) if part.strip()]
    return fragments or [str(value or "").strip()]


def _clean_fragment(value: str) -> str:
    # Chuẩn hóa từng fragment và loại các mảnh quá yếu.
    cleaned = re.sub(r"\s+", " ", str(value or "").strip())
    cleaned = cleaned.strip(" -:|,")
    if not cleaned:
        return ""
    if _LOW_SIGNAL_FRAGMENT_PATTERN.match(cleaned):
        return ""
    return cleaned


def _fragment_is_allowed_for_label(label_key: str, fragment: str) -> bool:
    # Mỗi label có thể kéo theo một số từ khóa nhiễu riêng, nên chặn theo ngữ cảnh label.
    normalized = re.sub(r"\s+", " ", fragment).strip().lower()
    reject_terms = _LABEL_REJECT_TERMS.get(label_key, ())
    if reject_terms and any(term in normalized for term in reject_terms):
        return False
    return True


def _append_unique_fragment(fragments: list[str], candidate: str) -> None:
    # Giữ fragment ngắn gọn nhất nhưng vẫn đủ thông tin khi nhiều mảnh mô tả cùng một giá trị.
    normalized_candidate = re.sub(r"\s+", " ", candidate).strip().lower()
    for index, existing in enumerate(fragments):
        normalized_existing = re.sub(r"\s+", " ", existing).strip().lower()
        if normalized_existing == normalized_candidate:
            return
        if normalized_candidate in normalized_existing:
            return
        if normalized_existing in normalized_candidate:
            fragments[index] = candidate
            return
    fragments.append(candidate)


def _postprocess_fragments_for_label(label_key: str, fragments: list[str]) -> list[str]:
    processed = [
        cleaned
        for fragment in (fragments or [])
        if (cleaned := _sanitize_fragment_for_label(label_key, fragment))
    ]
    if not processed:
        return []

    if label_key == "storage_capacity":
        processed = _drop_unitless_numeric_fragments_when_unit_present(
            processed,
            unit_tokens=("tb", "gb", "mb", "pb", "byte"),
        )
    elif label_key == "spindle_speed":
        processed = _drop_unitless_numeric_fragments_when_unit_present(
            processed,
            unit_tokens=("rpm",),
        )
    elif label_key == "interface":
        processed = _dedupe_interface_fragments(processed)
    elif label_key == "storage_features":
        processed = _drop_boolean_only_fragments(processed)
    elif label_key in {"wdr_support", "poe_support", "audio_function"}:
        processed = _drop_boolean_only_fragments_when_descriptive_present(processed)
    if label_key == "audio_function":
        processed = _drop_low_signal_audio_fragments_when_microphone_present(processed)

    return processed


def _sanitize_fragment_for_label(label_key: str, fragment: str) -> str:
    candidate = _clean_fragment(fragment)
    if not candidate:
        return ""

    nested_labeled_match = _LABELED_LINE_PATTERN.match(candidate)
    if nested_labeled_match and label_key in {"video_compression", "poe_support"}:
        nested_label = nested_labeled_match.group("label").strip()
        nested_value = nested_labeled_match.group("value").strip()
        nested_label_key = _semantic_label_key(nested_label, value_text=nested_value)
        if nested_label_key == label_key:
            candidate = _clean_fragment(nested_value)
            if not candidate:
                return ""

    if label_key == "poe_support":
        return _sanitize_poe_fragment(candidate)
    if label_key == "audio_function":
        return _sanitize_audio_fragment(candidate)
    return candidate


def _sanitize_poe_fragment(fragment: str) -> str:
    candidate = _clean_fragment(fragment)
    if not candidate:
        return ""

    repeated_match = re.match(
        r"^(?P<prefix>.+?)\s+(?P<label>power source type|power over ethernet(?:\s*\(poe\))?):\s*(?P<value>.+)$",
        candidate,
        re.IGNORECASE,
    )
    if repeated_match is None:
        return candidate

    prefix = _clean_fragment(repeated_match.group("prefix") or "")
    nested_value = _clean_fragment(repeated_match.group("value") or "")
    if not prefix:
        return nested_value
    if not nested_value:
        return prefix

    prefix_normalized = _normalize_poe_fragment(prefix)
    value_normalized = _normalize_poe_fragment(nested_value)
    if prefix_normalized and prefix_normalized == value_normalized:
        return nested_value if len(nested_value) <= len(prefix) else prefix

    nested_boolean = normalize_for_spec_match(nested_value) in {"yes", "true", "co"}
    prefix_boolean = normalize_for_spec_match(prefix) in {"yes", "true", "co"}
    if nested_boolean and not prefix_boolean:
        return prefix
    if prefix_boolean and not nested_boolean:
        return nested_value
    return candidate


def _normalize_poe_fragment(value: str) -> str:
    normalized = normalize_for_spec_match(value)
    normalized = normalized.replace("12vdc", "dc").replace("24vdc", "dc")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def _sanitize_audio_fragment(fragment: str) -> str:
    candidate = _clean_fragment(fragment)
    if not candidate:
        return ""

    repeated_match = re.match(r"^audio i/o:\s*(?P<value>.+)$", candidate, re.IGNORECASE)
    if repeated_match is not None:
        candidate = _clean_fragment(repeated_match.group("value") or "")
        if not candidate:
            return ""
    return candidate


def _drop_unitless_numeric_fragments_when_unit_present(
    fragments: list[str],
    *,
    unit_tokens: tuple[str, ...],
) -> list[str]:
    normalized_fragments = [normalize_for_spec_match(fragment) for fragment in fragments]
    has_unitful_fragment = any(any(token in normalized for token in unit_tokens) for normalized in normalized_fragments)
    if not has_unitful_fragment:
        return fragments

    output: list[str] = []
    for fragment, normalized in zip(fragments, normalized_fragments):
        if re.fullmatch(r"\d+(?:[.,]\d+)?", normalized):
            continue
        output.append(fragment)
    return output or fragments


def _drop_boolean_only_fragments(fragments: list[str]) -> list[str]:
    output = [
        fragment
        for fragment in fragments
        if normalize_for_spec_match(fragment) not in {"yes", "no", "true", "false"}
    ]
    return output


def _drop_boolean_only_fragments_when_descriptive_present(fragments: list[str]) -> list[str]:
    boolean_tokens = {"yes", "no", "true", "false"}
    normalized_fragments = [normalize_for_spec_match(fragment) for fragment in fragments]
    has_descriptive_fragment = any(normalized not in boolean_tokens for normalized in normalized_fragments)
    if not has_descriptive_fragment:
        return fragments
    return [
        fragment
        for fragment, normalized in zip(fragments, normalized_fragments)
        if normalized not in boolean_tokens
    ]


def _drop_low_signal_audio_fragments_when_microphone_present(fragments: list[str]) -> list[str]:
    normalized_fragments = [normalize_for_spec_match(fragment) for fragment in fragments]
    has_microphone_fragment = any(
        "microphone" in normalized or "thu am" in normalized
        for normalized in normalized_fragments
    )
    if not has_microphone_fragment:
        return fragments

    output: list[str] = []
    for fragment, normalized in zip(fragments, normalized_fragments):
        if normalized.startswith("audio system:"):
            continue
        if re.fullmatch(r"\d+(?:[.,]\d+)?\s*channels?", normalized):
            continue
        if re.fullmatch(r"\d+(?:[.,]\d+)?(?:\s*|-)way", normalized):
            continue
        output.append(fragment)
    return output or fragments


def _dedupe_interface_fragments(fragments: list[str]) -> list[str]:
    equivalent_groups: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("serial ata", ("serial ata", "sata")),
        ("serial attached scsi", ("serial attached scsi", "sas")),
        ("pcie", ("pci express", "pcie")),
    )

    output: list[str] = []
    group_indexes: dict[str, int] = {}
    for fragment in fragments:
        normalized = normalize_for_spec_match(fragment)
        group_key = next(
            (
                canonical
                for canonical, variants in equivalent_groups
                if any(variant in normalized for variant in variants)
            ),
            "",
        )
        if not group_key:
            output.append(fragment)
            continue
        existing_index = group_indexes.get(group_key)
        if existing_index is None:
            group_indexes[group_key] = len(output)
            output.append(fragment)
            continue
        existing_fragment = output[existing_index]
        existing_normalized = normalize_for_spec_match(existing_fragment)
        if len(normalized) > len(existing_normalized):
            output[existing_index] = fragment
    return output
