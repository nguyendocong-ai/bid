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
) -> str:
    """Chọn phiên bản spec tốt nhất theo thứ tự: relevance extraction -> summary fallback."""
    effective_structured_specs = _ensure_runtime_structured_specs(
        structured_specs=structured_specs,
        datasheet_raw_text=datasheet_raw_text,
        datasheet_content=datasheet_content,
    )
    evidence_sources = _collect_evidence_sources(
        datasheet_content=datasheet_content,
        datasheet_raw_text=datasheet_raw_text,
        structured_specs=effective_structured_specs,
        normalized_specs=normalized_specs,
    )
    if not evidence_sources:
        return ""

    normalized_technical_spec = (technical_spec_text or "").strip()
    if normalized_technical_spec:
        primary_sources = _collect_primary_evidence_sources(
            structured_specs=effective_structured_specs,
            normalized_specs=normalized_specs,
        )
        primary_extracted = _extract_datasheet_spec_lines(
            technical_spec_text=normalized_technical_spec,
            evidence_sources=primary_sources,
            combined_evidence=build_datasheet_relevance_corpus(
                datasheet_content="",
                datasheet_raw_text="",
                structured_specs=effective_structured_specs,
                normalized_specs=normalized_specs,
                max_total_chars=16000,
                max_raw_chars=12000,
                max_content_chars=6000,
            ),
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
                datasheet_raw_text=datasheet_raw_text,
                structured_specs=effective_structured_specs,
                normalized_specs=normalized_specs,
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
    value = build_preferred_datasheet_spec_text(
        technical_spec_text=technical_spec_text,
        datasheet_content=datasheet_content,
        datasheet_raw_text=datasheet_raw_text,
        structured_specs=structured_specs,
        normalized_specs=normalized_specs,
    )
    if requirement_schema is None:
        return value
    return _append_missing_constraint_spec_lines(
        spec_text=value,
        schema=requirement_schema,
        candidate_normalized_specs=normalized_specs,
    )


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
    return _collect_evidence_sources(
        datasheet_content="",
        datasheet_raw_text="",
        structured_specs=structured_specs,
        normalized_specs=normalized_specs,
    )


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
    normalized_existing = {_normalize_constraint_label_for_display(line) for line in lines}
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
        display_label = str(candidate.get("display_label") or getattr(constraint, "description", "") or field_name).strip()
        display_value = str(
            candidate.get("display_value")
            or candidate.get("value")
            or candidate.get("normalized_value")
            or ""
        ).strip()
        if not display_label or not display_value:
            continue
        normalized_label = _normalize_constraint_label_for_display(display_label)
        if normalized_label in normalized_existing:
            continue
        lines.append(f"- {display_label}: {display_value}")
        normalized_existing.add(normalized_label)
    return dedupe_datasheet_spec_labels("\n".join(lines).strip())


def _normalize_constraint_label_for_display(value: str) -> str:
    candidate = str(value or "").strip()
    if not candidate:
        return ""
    candidate = re.sub(r"^\s*[-+•●◦▪‣*]+\s*", "", candidate)
    candidate = candidate.split(":", 1)[0]
    candidate = re.sub(r"\s+", " ", candidate).strip().lower()
    return candidate


def _finalize_datasheet_spec_text(*, technical_spec_text: str, value: str) -> str:
    deduped = dedupe_datasheet_spec_labels(value)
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
    for entry in split_technical_spec_entries(technical_spec_text):
        match = _LABELED_LINE_PATTERN.match(str(entry or "").strip())
        if not match:
            continue
        label_key = _normalize_label_key(match.group("label") or "")
        if not label_key or label_key in seen:
            continue
        seen.add(label_key)
        ordered.append(label_key)
    return ordered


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
    for source in evidence_sources:
        extracted = extract_relevant_datasheet_specs(technical_spec_text, source)
        _extend_unique_extracted_lines(extracted_lines, seen_extracted_lines, extracted)
    return extracted_lines


def _has_sufficient_extracted_evidence(*, technical_spec_text: str, extracted_lines: list[str]) -> bool:
    if not extracted_lines:
        return False
    expected_entries = split_technical_spec_entries(technical_spec_text)
    expected_count = len(expected_entries)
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

    if "dung luong o cung" in normalized_label or normalized_label == "storage capacity":
        return "storage_capacity"
    if (
        normalized_label in {"drive form factor", "drive size", "display size", "screen size"}
        or (
            normalized_label in {"kich thuoc", "kich co", "size"}
            and (
                '"' in value_text
                or "inch" in normalized_value
                or re.search(r"\b\d+(?:[.,]\d+)?\s*(?:in|inch)\b", normalized_value)
            )
        )
    ):
        return "size"
    if "toc do quay" in normalized_label or normalized_label in {"spindle speed", "rotation speed"}:
        return "spindle_speed"
    if "bo nho cache" in normalized_label or normalized_label in {"cache", "buffer size", "buffer"}:
        return "cache"
    if "chuan giao tiep" in normalized_label or normalized_label in {"interface", "hdd interface", "storage drive interface"}:
        return "interface"
    if "tinh nang khac" in normalized_label or normalized_label in {"other features", "features"}:
        return "storage_features"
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
    processed = list(fragments or [])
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

    return processed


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
