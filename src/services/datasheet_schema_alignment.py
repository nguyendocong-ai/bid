from __future__ import annotations

import re
from typing import Any, Callable


_SCHEMA_NUMBER_PATTERN = re.compile(r"-?\d+(?:[.,]\d+)?")
_SCHEMA_TOKEN_PATTERN = re.compile(r"[a-z0-9]+")


def normalized_spec_entry_value(item: Any, key: str) -> str:
    if isinstance(item, dict):
        value = item.get(key)
    else:
        value = getattr(item, key, None)
    return str(value or "").strip()


def normalized_spec_entry_bool(item: Any, key: str) -> bool:
    if isinstance(item, dict):
        value = item.get(key)
    else:
        value = getattr(item, key, None)
    if isinstance(value, bool):
        return value
    normalized = str(value or "").strip().lower()
    return normalized in {"1", "true", "yes", "required", "must"}


def parse_first_numeric_value(value: str) -> float | None:
    match = _SCHEMA_NUMBER_PATTERN.search(str(value or ""))
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", "."))
    except ValueError:
        return None


def schema_values_match(
    *,
    comparator: str,
    required_value: str,
    candidate_value: str,
    normalize_text_fn: Callable[[str | None], str],
) -> bool:
    normalized_required = normalize_text_fn(required_value)
    normalized_candidate = normalize_text_fn(candidate_value)
    if not normalized_required or not normalized_candidate:
        return False

    normalized_comparator = normalize_text_fn(comparator) or "exact"
    if normalized_comparator in {"numeric_min", "numeric_max", "numeric_exactish"}:
        required_number = parse_first_numeric_value(normalized_required)
        candidate_number = parse_first_numeric_value(normalized_candidate)
        if required_number is None or candidate_number is None:
            return False
        if normalized_comparator == "numeric_min":
            return candidate_number + 1e-9 >= required_number
        if normalized_comparator == "numeric_max":
            return candidate_number <= required_number + 1e-9
        tolerance = max(0.5, abs(required_number) * 0.15)
        return abs(candidate_number - required_number) <= tolerance

    if normalized_comparator == "contains":
        if normalized_required in normalized_candidate:
            return True
        required_tokens = {token for token in _SCHEMA_TOKEN_PATTERN.findall(normalized_required) if len(token) >= 2}
        candidate_tokens = {token for token in _SCHEMA_TOKEN_PATTERN.findall(normalized_candidate) if len(token) >= 2}
        return bool(required_tokens) and required_tokens.issubset(candidate_tokens)

    if normalized_comparator == "token_overlap":
        required_tokens = {token for token in _SCHEMA_TOKEN_PATTERN.findall(normalized_required) if len(token) >= 2}
        candidate_tokens = {token for token in _SCHEMA_TOKEN_PATTERN.findall(normalized_candidate) if len(token) >= 2}
        return bool(required_tokens and candidate_tokens and required_tokens.intersection(candidate_tokens))

    return normalized_required == normalized_candidate


def score_normalized_schema_alignment(
    *,
    required_specs: list[Any] | None,
    candidate_specs: list[Any] | None,
    product_type: str | None = None,
    normalize_text_fn: Callable[[str | None], str],
    allow_reject: bool = False,
) -> tuple[int, int, int, bool]:
    required_items = [item for item in (required_specs or []) if item is not None]
    candidate_items = [item for item in (candidate_specs or []) if item is not None]
    if not required_items or not candidate_items:
        return 0, 0, 0, False

    required_by_field: dict[str, dict[str, Any]] = {}
    for item in required_items:
        field_name = normalized_spec_entry_value(item, "field_name")
        normalized_value = normalized_spec_entry_value(item, "normalized_value") or normalized_spec_entry_value(item, "value")
        comparator = normalized_spec_entry_value(item, "comparator")
        if not field_name or not normalized_value:
            continue
        required_by_field[field_name] = {
            "value": normalized_value,
            "comparator": comparator or "exact",
            "required": normalized_spec_entry_bool(item, "required"),
        }

    candidate_by_field: dict[str, dict[str, Any]] = {}
    for item in candidate_items:
        field_name = normalized_spec_entry_value(item, "field_name")
        normalized_value = normalized_spec_entry_value(item, "normalized_value") or normalized_spec_entry_value(item, "value")
        comparator = normalized_spec_entry_value(item, "comparator")
        if not field_name or not normalized_value:
            continue
        candidate_by_field[field_name] = {
            "value": normalized_value,
            "comparator": comparator or "exact",
        }

    if not required_by_field or not candidate_by_field:
        return 0, 0, 0, False

    matched = 0
    mismatched = 0
    missing_required = 0
    mismatched_required = 0
    matched_required = 0
    score = 0
    for field_name, required_entry in required_by_field.items():
        candidate_entry = candidate_by_field.get(field_name)
        is_required = bool(required_entry.get("required"))
        if candidate_entry is None:
            if is_required:
                missing_required += 1
                score -= 8
            continue

        comparator = required_entry["comparator"] or candidate_entry["comparator"] or "exact"
        if schema_values_match(
            comparator=comparator,
            required_value=required_entry["value"],
            candidate_value=candidate_entry["value"],
            normalize_text_fn=normalize_text_fn,
        ):
            matched += 1
            score += 6 if is_required else 4
            if is_required:
                matched_required += 1
        else:
            mismatched += 1
            score -= 12 if is_required else 5
            if is_required:
                mismatched_required += 1

    if matched >= 2:
        score += 1
    if matched == 0 and (mismatched > 0 or missing_required > 0):
        score -= 2
    required_failures = missing_required + mismatched_required
    should_reject = bool(allow_reject and required_failures >= 2)

    normalized_product_type = normalize_text_fn(product_type)
    if allow_reject and normalized_product_type == "monitor":
        if {
            "resolution",
            "screen_size_inch",
        }.issubset(required_by_field.keys()) and not (
            ("resolution" in candidate_by_field) or ("screen_size_inch" in candidate_by_field)
        ):
            should_reject = True

    if matched_required == 0 and required_failures > 0:
        score -= 2
    return score, matched, mismatched, should_reject
