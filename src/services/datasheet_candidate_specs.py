from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Callable, Mapping, Sequence

from src.services.datasheet_normalized_specs import (
    extract_cpu_model_from_datasheet_text,
    extract_normalized_datasheet_specs,
)
from src.services.datasheet_relevance import normalize_for_spec_match
from src.services.datasheet_structured_specs import extract_structured_datasheet_specs

_CPU_FREQUENCY_ONLY_PATTERN = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:ghz|mhz)\b", re.IGNORECASE)
_CPU_SIGNAL_PATTERN = re.compile(
    r"\b(?:intel|amd|xeon|epyc|ryzen|threadripper|core\s*i[3579]|core\s+ultra|celeron|pentium|atom|athlon)\b",
    re.IGNORECASE,
)
_CPU_MODEL_TOKEN_PATTERN = re.compile(
    r"\b(?:i[3579]-\d{4,5}[a-z]{0,2}|[a-z]+-\d{4,5}[a-z]{0,2}|[1-9]\d{3,4}[a-z]{0,2})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CandidateDatasheetContext:
    normalized_url: str
    preview_text: str
    raw_text: str
    structured_specs: list[dict[str, str]]
    normalized_specs: list[dict[str, Any]]


def extract_live_candidate_normalized_specs(
    *,
    product_type: str | None,
    structured_specs: Sequence[dict[str, str]] | None,
) -> list[dict[str, Any]]:
    live_entries = extract_normalized_datasheet_specs(
        product_type=product_type,
        structured_specs=list(structured_specs or []),
    )
    live_specs: list[dict[str, Any]] = []
    for item in live_entries:
        payload = item.to_dict() if hasattr(item, "to_dict") else dict(item)
        if payload.get("value") and not payload.get("display_value"):
            payload["display_value"] = payload["value"]
        live_specs.append(payload)
    return live_specs


def merge_candidate_normalized_specs(
    *,
    live_specs: Sequence[dict[str, Any]] | None,
    stored_specs: Sequence[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen_fields: set[str] = set()
    for item in live_specs or []:
        if not isinstance(item, dict):
            continue
        field_name = str(item.get("field_name") or "").strip()
        if not field_name or field_name in seen_fields:
            continue
        seen_fields.add(field_name)
        merged.append(dict(item))
    for item in stored_specs or []:
        if not isinstance(item, dict):
            continue
        field_name = str(item.get("field_name") or "").strip()
        if not field_name or field_name in seen_fields:
            continue
        seen_fields.add(field_name)
        merged.append(dict(item))
    return merged


def resolve_candidate_normalized_specs(
    *,
    product_type: str | None,
    structured_specs: Sequence[dict[str, str]] | None,
    stored_specs: Sequence[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    live_specs = extract_live_candidate_normalized_specs(
        product_type=product_type,
        structured_specs=structured_specs,
    )
    if not live_specs:
        return [dict(item) for item in (stored_specs or []) if isinstance(item, dict)]
    if not stored_specs:
        return live_specs
    return merge_candidate_normalized_specs(
        live_specs=live_specs,
        stored_specs=stored_specs,
    )


def should_prefer_recomputed_candidate_specs(
    *,
    stored_structured_specs: Sequence[dict[str, str]] | None,
    stored_live_specs: Sequence[dict[str, Any]] | None,
    recomputed_structured_specs: Sequence[dict[str, str]] | None,
    recomputed_live_specs: Sequence[dict[str, Any]] | None,
) -> bool:
    stored_structured_count = len(stored_structured_specs or [])
    stored_live_count = len(stored_live_specs or [])
    recomputed_structured_count = len(recomputed_structured_specs or [])
    recomputed_live_count = len(recomputed_live_specs or [])
    if recomputed_live_count > stored_live_count:
        return True
    if recomputed_live_count <= 0:
        return False
    if stored_live_count <= 0 and recomputed_structured_count > stored_structured_count:
        return True
    if (
        recomputed_live_count == stored_live_count
        and recomputed_structured_count >= 24
        and stored_structured_count <= 16
    ):
        return True
    return False


def resolve_candidate_runtime_specs(
    *,
    product_type: str | None,
    raw_text: str | None,
    structured_specs: Sequence[dict[str, str]] | None,
    stored_specs: Sequence[dict[str, Any]] | None,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    stored_structured_specs = [dict(item) for item in (structured_specs or []) if isinstance(item, dict)]
    stored_live_specs = extract_live_candidate_normalized_specs(
        product_type=product_type,
        structured_specs=stored_structured_specs,
    )
    best_structured_specs = stored_structured_specs
    best_live_specs = stored_live_specs

    raw_payload = str(raw_text or "").strip()
    if raw_payload:
        recomputed_structured_specs = [
            entry.to_dict() for entry in extract_structured_datasheet_specs(raw_payload)
        ]
        recomputed_live_specs = extract_live_candidate_normalized_specs(
            product_type=product_type,
            structured_specs=recomputed_structured_specs,
        )
        if should_prefer_recomputed_candidate_specs(
            stored_structured_specs=stored_structured_specs,
            stored_live_specs=stored_live_specs,
            recomputed_structured_specs=recomputed_structured_specs,
            recomputed_live_specs=recomputed_live_specs,
        ):
            best_structured_specs = recomputed_structured_specs
            best_live_specs = recomputed_live_specs

    merged_specs = merge_candidate_normalized_specs(
        live_specs=best_live_specs,
        stored_specs=stored_specs,
    )
    merged_specs = _apply_cpu_model_raw_text_fallback(
        product_type=product_type,
        raw_text=raw_payload,
        normalized_specs=merged_specs,
    )
    return best_structured_specs, merged_specs


def resolve_candidate_datasheet_context(
    *,
    datasheet_url: str | None,
    normalized_url: str,
    product_type: str | None,
    datasheet_content_map: Mapping[str, str] | None = None,
    datasheet_raw_text_map: Mapping[str, str] | None = None,
    datasheet_structured_spec_map: Mapping[str, Sequence[dict[str, str]]] | None = None,
    datasheet_normalized_spec_map: Mapping[str, Sequence[dict[str, Any]]] | None = None,
    resolve_datasheet_content_fn: Callable[..., str] | None = None,
) -> CandidateDatasheetContext:
    normalized_key = str(normalized_url or "").strip()
    preview_text = str((datasheet_content_map or {}).get(normalized_key, "") or "")
    persisted_raw_text = str((datasheet_raw_text_map or {}).get(normalized_key, "") or "")
    stored_structured_specs = list((datasheet_structured_spec_map or {}).get(normalized_key, []) or [])
    stored_normalized_specs = list((datasheet_normalized_spec_map or {}).get(normalized_key, []) or [])

    structured_specs, normalized_specs = resolve_candidate_runtime_specs(
        product_type=product_type,
        raw_text=persisted_raw_text,
        structured_specs=stored_structured_specs,
        stored_specs=stored_normalized_specs,
    )

    raw_text = persisted_raw_text or (preview_text if (structured_specs or normalized_specs) else "")
    if not raw_text and not structured_specs and not normalized_specs and resolve_datasheet_content_fn is not None:
        raw_text = str(
            resolve_datasheet_content_fn(
                url=datasheet_url,
                datasheet_content_map=dict(datasheet_content_map or {}),
                datasheet_raw_text_map=dict(datasheet_raw_text_map or {}),
            )
            or ""
        ).strip()
        if raw_text:
            structured_specs, normalized_specs = resolve_candidate_runtime_specs(
                product_type=product_type,
                raw_text=raw_text,
                structured_specs=stored_structured_specs,
                stored_specs=stored_normalized_specs,
            )

    return CandidateDatasheetContext(
        normalized_url=normalized_key,
        preview_text=preview_text,
        raw_text=raw_text,
        structured_specs=structured_specs,
        normalized_specs=normalized_specs,
    )


def _apply_cpu_model_raw_text_fallback(
    *,
    product_type: str | None,
    raw_text: str | None,
    normalized_specs: Sequence[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    output = [dict(item) for item in (normalized_specs or []) if isinstance(item, dict)]
    fallback_cpu = extract_cpu_model_from_datasheet_text(
        product_type=product_type,
        raw_text=raw_text,
    )
    if not fallback_cpu:
        return output

    existing_index: int | None = None
    for index, item in enumerate(output):
        if str(item.get("field_name") or "").strip() != "cpu_model":
            continue
        existing_index = index
        if not _should_upgrade_cpu_model_spec(item=item, fallback_cpu=fallback_cpu):
            return output
        break

    payload = {
        "field_name": "cpu_model",
        "display_label": "CPU",
        "value": fallback_cpu,
        "normalized_value": fallback_cpu,
        "value_kind": "text",
        "comparator": "contains",
        "source_label": "raw_text_fallback",
        "required": True,
    }
    if existing_index is None:
        output.insert(0, payload)
    else:
        output[existing_index] = payload
    return output


def _is_weak_cpu_model_spec(item: Mapping[str, Any]) -> bool:
    value = str(item.get("normalized_value") or item.get("value") or "").strip()
    normalized = normalize_for_spec_match(value)
    if not normalized:
        return True
    if _CPU_FREQUENCY_ONLY_PATTERN.fullmatch(normalized):
        return True
    return not (_CPU_SIGNAL_PATTERN.search(normalized) or _CPU_MODEL_TOKEN_PATTERN.search(normalized))


def _should_upgrade_cpu_model_spec(*, item: Mapping[str, Any], fallback_cpu: str) -> bool:
    if _is_weak_cpu_model_spec(item):
        return True

    existing_value = str(item.get("normalized_value") or item.get("value") or "").strip()
    normalized_existing = normalize_for_spec_match(existing_value)
    normalized_fallback = normalize_for_spec_match(fallback_cpu)
    if not normalized_existing or not normalized_fallback:
        return False
    if normalized_existing == normalized_fallback:
        return False
    if (
        normalized_existing in normalized_fallback
        and not _CPU_MODEL_TOKEN_PATTERN.search(normalized_existing)
        and _CPU_MODEL_TOKEN_PATTERN.search(normalized_fallback)
    ):
        return True
    return False
