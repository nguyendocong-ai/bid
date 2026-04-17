from __future__ import annotations

from typing import Any, Callable, Sequence

from src.services.datasheet_normalized_specs import extract_normalized_datasheet_specs


def filter_disabled_sources(
    *,
    matches: Sequence[Any],
    xnk_retrieval_enabled: bool,
    is_xnk_spec_url_fn: Callable[[str | None], bool],
) -> list[Any]:
    if xnk_retrieval_enabled:
        return list(matches)
    return [
        item
        for item in matches
        if not is_xnk_spec_url_fn(getattr(item, "datasheet_url", None))
    ]


def dedupe_ranked_matches(
    matches: Sequence[Any],
    *,
    normalize_match_text_fn: Callable[[str | None], str],
    normalize_datasheet_url_fn: Callable[[str | None], str],
) -> list[Any]:
    if not matches:
        return []
    deduped: list[Any] = []
    seen: set[str] = set()
    for item in matches:
        product_name = normalize_match_text_fn(getattr(item, "product_name", "") or "")
        supplier = normalize_match_text_fn(getattr(item, "supplier", "") or "")
        normalized_url = normalize_datasheet_url_fn(getattr(item, "datasheet_url", None))
        identity = f"name:{supplier}|{product_name}" if product_name else f"url:{normalized_url}"
        if not identity or identity in seen:
            continue
        seen.add(identity)
        if normalized_url:
            seen.add(f"url:{normalized_url}")
        deduped.append(item)
    return deduped


def select_pre_rerank_candidates(
    *,
    matches: Sequence[Any],
    technical_spec_text: str,
    product_type: str | None,
    limit: int,
    normalize_match_text_fn: Callable[[str | None], str],
    within_type_score_fn: Callable[..., int],
    camera_subtype_score_fn: Callable[..., int],
    url_quality_fn: Callable[..., float],
) -> list[Any]:
    candidates = list(matches or [])
    if not candidates:
        return []
    bounded_limit = max(1, int(limit))
    normalized_type = normalize_match_text_fn(product_type)
    if normalized_type == "video recorder":
        bounded_limit = max(bounded_limit, 16)
    if len(candidates) <= bounded_limit and normalized_type not in {
        "server",
        "computer",
        "video converter",
        "video recorder",
        "media converter",
        "network switch",
        "fiber enclosure",
        "conduit",
    }:
        return candidates

    scored_items: list[tuple[int, int, float, float, int, Any]] = []
    for index, item in enumerate(candidates):
        within_type_score = within_type_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content="",
        )
        if within_type_score < 0:
            continue
        camera_subtype_score = camera_subtype_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content="",
        )
        if camera_subtype_score < 0:
            continue
        quality_score = url_quality_fn(
            url=(getattr(item, "datasheet_url", "") or "").strip(),
            supplier=getattr(item, "supplier", None),
            product_type=product_type,
        )
        vector_score = float(getattr(item, "score", 0.0) or 0.0)
        scored_items.append(
            (within_type_score, camera_subtype_score, quality_score, vector_score, -index, item)
        )

    if not scored_items:
        return candidates[:bounded_limit]

    scored_items.sort(key=lambda value: (value[0], value[1], value[2], value[3], value[4]), reverse=True)
    return [item[-1] for item in scored_items[: min(bounded_limit, len(scored_items))]]


def rerank_matches_by_datasheet_relevance(
    *,
    repository: Any,
    technical_spec_text: str,
    product_type: str | None,
    matches: Sequence[Any],
    normalized_specs: list[Any] | None = None,
    normalize_datasheet_url_fn: Callable[[str | None], str],
    build_relevance_corpus_fn: Callable[..., str],
    within_type_score_fn: Callable[..., int],
    camera_subtype_score_fn: Callable[..., int],
    schema_alignment_fn: Callable[..., tuple[int, int, int, bool]],
    relevance_score_fn: Callable[..., int],
    url_quality_fn: Callable[..., float],
) -> list[Any]:
    if not matches:
        return list(matches)

    urls = [
        (getattr(item, "datasheet_url", "") or "").strip()
        for item in matches
        if (getattr(item, "datasheet_url", "") or "").strip()
    ]
    if not urls:
        return list(matches)

    content_map = (
        repository.get_datasheet_content_map(urls, max_chars=6000)
        if hasattr(repository, "get_datasheet_content_map")
        else {}
    )
    raw_text_map = (
        repository.get_datasheet_raw_text_map(urls, max_chars=12000)
        if hasattr(repository, "get_datasheet_raw_text_map")
        else {}
    )
    structured_spec_map = (
        repository.get_datasheet_structured_spec_map(urls)
        if hasattr(repository, "get_datasheet_structured_spec_map")
        else {}
    )
    normalized_spec_map = (
        repository.get_datasheet_normalized_spec_map(urls)
        if hasattr(repository, "get_datasheet_normalized_spec_map")
        else {}
    )
    if not any((content_map, raw_text_map, structured_spec_map, normalized_spec_map)):
        return list(matches)

    scored_items: list[tuple[int, int, int, int, float, float, int, Any]] = []
    for index, item in enumerate(matches):
        url = (getattr(item, "datasheet_url", "") or "").strip()
        normalized = normalize_datasheet_url_fn(url)
        candidate_product_type = (getattr(item, "product_type", None) or product_type or "").strip() or None
        candidate_normalized_specs = _resolve_runtime_candidate_normalized_specs(
            product_type=candidate_product_type,
            structured_specs=structured_spec_map.get(normalized, []),
            stored_specs=normalized_spec_map.get(normalized, []),
        )
        datasheet_content = build_relevance_corpus_fn(
            datasheet_content=content_map.get(normalized, ""),
            datasheet_raw_text=raw_text_map.get(normalized, ""),
            structured_specs=structured_spec_map.get(normalized, []),
            normalized_specs=candidate_normalized_specs,
        )
        within_type_score = within_type_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content=datasheet_content,
        )
        if within_type_score < 0:
            continue
        camera_subtype_score = camera_subtype_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content=datasheet_content,
        )
        if camera_subtype_score < 0:
            continue
        schema_score, _, _, schema_reject = schema_alignment_fn(
            required_specs=normalized_specs,
            candidate_specs=candidate_normalized_specs,
            product_type=product_type,
        )
        if schema_reject:
            continue
        relevance_score = relevance_score_fn(
            technical_spec_text=technical_spec_text,
            datasheet_content=datasheet_content,
        )
        quality_score = url_quality_fn(
            url=url,
            supplier=getattr(item, "supplier", None),
            product_type=product_type,
        )
        vector_score = float(getattr(item, "score", 0.0) or 0.0)
        scored_items.append(
            (
                within_type_score,
                camera_subtype_score,
                schema_score,
                relevance_score,
                quality_score,
                vector_score,
                -index,
                item,
            )
        )

    if not scored_items:
        return list(matches)

    scored_items.sort(
        key=lambda value: (value[0], value[1], value[2], value[3], value[4], value[5], value[6]),
        reverse=True,
    )
    return [item[-1] for item in scored_items]


def _resolve_runtime_candidate_normalized_specs(
    *,
    product_type: str | None,
    structured_specs: Sequence[dict[str, str]] | None,
    stored_specs: Sequence[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    live_entries = extract_normalized_datasheet_specs(
        product_type=product_type,
        structured_specs=list(structured_specs or []),
    )
    live_specs = [_normalized_entry_to_runtime_payload(item) for item in live_entries]
    if not live_specs:
        return [dict(item) for item in (stored_specs or []) if isinstance(item, dict)]
    if not stored_specs:
        return live_specs

    merged: list[dict[str, Any]] = []
    seen_fields: set[str] = set()
    for item in live_specs:
        field_name = str(item.get("field_name") or "").strip()
        if not field_name or field_name in seen_fields:
            continue
        seen_fields.add(field_name)
        merged.append(item)
    for item in stored_specs or []:
        if not isinstance(item, dict):
            continue
        field_name = str(item.get("field_name") or "").strip()
        if not field_name or field_name in seen_fields:
            continue
        seen_fields.add(field_name)
        merged.append(dict(item))
    return merged


def _normalized_entry_to_runtime_payload(item: Any) -> dict[str, Any]:
    payload = item.to_dict() if hasattr(item, "to_dict") else dict(item)
    if payload.get("value") and not payload.get("display_value"):
        payload["display_value"] = payload["value"]
    return payload
