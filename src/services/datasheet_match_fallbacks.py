from __future__ import annotations

import re
from typing import Any, Callable, Sequence


def candidate_pool_sizes(start: int, limit: int) -> list[int]:
    output: list[int] = []
    current = max(1, int(start))
    ceiling = max(current, int(limit))
    while True:
        output.append(current)
        if current >= ceiling:
            break
        next_size = min(ceiling, current * 2)
        if next_size == current:
            break
        current = next_size
    return output


def is_large_monitor_request(
    *,
    product_type: str | None,
    block_label: str,
    block_text: str,
    normalize_text_fn: Callable[[str | None], str],
    extract_max_display_inches_fn: Callable[[str], float | None],
) -> bool:
    if normalize_text_fn(product_type) != "monitor":
        return False
    requested_size = extract_max_display_inches_fn(" ".join(value for value in (block_label, block_text) if value))
    return requested_size is not None and requested_size >= 50.0


def estimate_scoped_candidate_pool_limit(
    *,
    product_type: str | None,
    block_label: str,
    block_text: str,
    candidate_pool_k: int,
    normalize_text_fn: Callable[[str | None], str],
    extract_max_display_inches_fn: Callable[[str], float | None],
) -> int:
    limit = max(candidate_pool_k, 120)
    if is_large_monitor_request(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        normalize_text_fn=normalize_text_fn,
        extract_max_display_inches_fn=extract_max_display_inches_fn,
    ):
        requested_size = extract_max_display_inches_fn(" ".join(value for value in (block_label, block_text) if value))
        if requested_size is not None and requested_size >= 60.0:
            return max(limit, 1200)
        if requested_size is not None and requested_size >= 55.0:
            return max(limit, 800)
        return max(limit, 500)
    return limit


def estimate_rerank_candidate_target(
    *,
    product_type: str | None,
    block_label: str,
    block_text: str,
    top_k: int,
    normalize_text_fn: Callable[[str | None], str],
    extract_max_display_inches_fn: Callable[[str], float | None],
) -> int:
    target = max(max(1, int(top_k)) * 4, 12)
    normalized_type = normalize_text_fn(product_type)
    if normalized_type in {"server", "computer"}:
        target = max(target, 18)
    if is_large_monitor_request(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        normalize_text_fn=normalize_text_fn,
        extract_max_display_inches_fn=extract_max_display_inches_fn,
    ):
        target = max(target, 24)
    return target


def should_keep_expanding_scoped_monitor_pool(
    *,
    product_type: str | None,
    block_label: str,
    block_text: str,
    matches: Sequence[Any],
    normalize_text_fn: Callable[[str | None], str],
    extract_max_display_inches_fn: Callable[[str], float | None],
    score_within_type_fn: Callable[..., int],
) -> bool:
    if not is_large_monitor_request(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        normalize_text_fn=normalize_text_fn,
        extract_max_display_inches_fn=extract_max_display_inches_fn,
    ):
        return False
    requested_size = extract_max_display_inches_fn(" ".join(value for value in (block_label, block_text) if value))
    if requested_size is None:
        return False
    minimum_acceptable_size = max(40.0, requested_size - 12.0)
    for item in matches:
        within_type_score = score_within_type_fn(
            technical_spec_text=" ".join(value for value in (block_label, block_text) if value),
            product_type=product_type,
            match=item,
            datasheet_content="",
        )
        if within_type_score < 0:
            continue
        candidate_text = normalize_text_fn(
            " ".join(
                value
                for value in (
                    getattr(item, "product_name", "") or "",
                    getattr(item, "datasheet_url", "") or "",
                )
                if value
            )
        )
        candidate_size = extract_max_display_inches_fn(candidate_text)
        if candidate_size is not None and candidate_size >= minimum_acceptable_size:
            return False
    return True


def should_force_keyword_fallback_for_large_monitor(
    *,
    product_type: str | None,
    block_label: str,
    block_text: str,
    matches: Sequence[Any],
    normalize_text_fn: Callable[[str | None], str],
    extract_max_display_inches_fn: Callable[[str], float | None],
    monitor_candidate_is_device_fn: Callable[[str], bool],
) -> bool:
    if not is_large_monitor_request(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        normalize_text_fn=normalize_text_fn,
        extract_max_display_inches_fn=extract_max_display_inches_fn,
    ):
        return False
    requested_size = extract_max_display_inches_fn(" ".join(value for value in (block_label, block_text) if value))
    if requested_size is None or requested_size < 70:
        return False
    minimum_acceptable_size = max(50.0, requested_size - 12.0)
    for item in matches or []:
        candidate_text = normalize_text_fn(
            " ".join(
                value
                for value in (
                    getattr(item, "product_name", "") or "",
                    getattr(item, "datasheet_url", "") or "",
                )
                if value
            )
        )
        if not monitor_candidate_is_device_fn(candidate_text):
            continue
        candidate_size = extract_max_display_inches_fn(candidate_text)
        if candidate_size is not None and candidate_size >= minimum_acceptable_size:
            return False
    return True


def augment_monitor_keyword_terms(
    *,
    keywords: list[str],
    product_type: str | None,
    block_label: str | None,
    block_text: str | None,
    normalize_text_fn: Callable[[str | None], str],
    extract_max_display_inches_fn: Callable[[str], float | None],
) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()

    def add(value: str) -> None:
        candidate = " ".join((value or "").split()).strip()
        lowered = candidate.lower()
        if not candidate or lowered in seen:
            return
        output.append(candidate)
        seen.add(lowered)

    for value in keywords:
        add(value)

    block_context = " ".join(value for value in (block_label, block_text) if value)
    normalized_type = normalize_text_fn(product_type)
    if normalized_type == "storage device":
        normalized_context = normalize_text_fn(block_context)
        for match in re.finditer(r"\b\d+(?:[.,]\d+)?\s*(?:tb|gb|pb)\b", block_context, re.IGNORECASE):
            add(match.group(0))
        for match in re.finditer(r"\b\d{4,5}\s*rpm\b", block_context, re.IGNORECASE):
            add(match.group(0))
        for match in re.finditer(r'\b(?:2\.5|3\.5)\s*(?:inch|in|["”″])\b', block_context, re.IGNORECASE):
            add(match.group(0).replace("”", '"').replace("″", '"'))
        if "sata" in normalized_context:
            add("SATA")
        if "sas" in normalized_context:
            add("SAS")
        if "allframe" in normalized_context:
            add("AllFrame")
        if any(token in normalized_context for token in ("camera", "surveillance", "dvr", "nvr", "cho camera", "chuyen cho camera")):
            add("surveillance hard drive")
            add("camera")
        add("hard drive")
        return output[:10]

    if normalized_type != "monitor":
        return output[:8]

    requested_size = extract_max_display_inches_fn(block_context)
    if requested_size is not None:
        rounded = int(round(requested_size))
        add(f'{rounded}"')
        add(f"{rounded} inch")
        add(f"{rounded} inch monitor")
        add(f"{rounded} inch commercial display")
        add(f"{rounded} inch digital signage")

    if "3840 x 2160" in block_context:
        add("3840 x 2160")
        add("4k ultra hd")

    add("computer monitor")
    return output[:8]


def collect_keyword_fallback_matches(
    *,
    repository: Any,
    product_type: str | None,
    block_label: str,
    block_text: str,
    top_k: int,
    xnk_retrieval_enabled: bool,
    limit: int,
    force: bool = False,
    block_has_sparse_specs_fn: Callable[..., bool],
    extract_keyword_search_terms_fn: Callable[..., list[str]],
    augment_monitor_keyword_terms_fn: Callable[..., list[str]],
    filter_incompatible_matches_fn: Callable[..., list[Any]],
    filter_disabled_sources_fn: Callable[..., list[Any]],
    dedupe_ranked_matches_fn: Callable[[Sequence[Any]], list[Any]],
    select_pre_rerank_candidates_fn: Callable[..., list[Any]],
    exclude_icecat: bool = False,
) -> list[Any]:
    if not force and not block_has_sparse_specs_fn(block_label=block_label, block_text=block_text):
        return []

    search_by_keyword = getattr(repository, "search_product_vector_matches_by_keyword", None)
    if not callable(search_by_keyword):
        return []

    keywords = extract_keyword_search_terms_fn(block_label=block_label, block_text=block_text)
    keywords = augment_monitor_keyword_terms_fn(
        keywords=keywords,
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
    )
    if not keywords:
        return []

    effective_top_k = max(max(1, int(top_k)), int(limit))
    keyword_matches = list(
        search_by_keyword(
            keywords=keywords,
            product_type=product_type,
            top_k=effective_top_k,
            exclude_icecat=exclude_icecat,
        )
    )
    if not keyword_matches and (product_type or "").strip():
        keyword_matches = list(
            search_by_keyword(
                keywords=keywords,
                product_type=None,
                top_k=effective_top_k,
                exclude_icecat=exclude_icecat,
            )
        )
    if not keyword_matches:
        return []

    filtered = filter_incompatible_matches_fn(
        matches=keyword_matches,
        block_label=block_label,
        block_text=block_text,
        product_type=product_type,
    )
    filtered = filter_disabled_sources_fn(
        matches=filtered,
        xnk_retrieval_enabled=xnk_retrieval_enabled,
    )
    filtered = dedupe_ranked_matches_fn(filtered)
    return select_pre_rerank_candidates_fn(
        matches=filtered,
        technical_spec_text=" ".join(value for value in (block_label, block_text) if value),
        product_type=product_type,
        limit=limit,
    )


def collect_server_workstation_fallback_matches(
    *,
    repository: Any,
    query_embedding: Sequence[float],
    product_type: str | None,
    block_label: str,
    block_text: str,
    min_score: float,
    xnk_retrieval_enabled: bool,
    candidate_pool_k: int,
    max_candidate_pool_k: int,
    rerank_candidate_target: int,
    normalize_text_fn: Callable[[str | None], str],
    server_block_allows_workstation_fallback_fn: Callable[[str], bool],
    candidate_pool_sizes_fn: Callable[[int, int], list[int]],
    filter_incompatible_matches_fn: Callable[..., list[Any]],
    filter_disabled_sources_fn: Callable[..., list[Any]],
    dedupe_ranked_matches_fn: Callable[[Sequence[Any]], list[Any]],
    select_pre_rerank_candidates_fn: Callable[..., list[Any]],
    exclude_icecat: bool = False,
) -> list[Any]:
    normalized_type = normalize_text_fn(product_type)
    block_context = normalize_text_fn(" ".join(value for value in (block_label, block_text) if value))
    if normalized_type != "server" or not server_block_allows_workstation_fallback_fn(block_context):
        return []

    fallback_filtered: list[Any] = []
    for pool_size in candidate_pool_sizes_fn(candidate_pool_k, max_candidate_pool_k):
        fallback_matches = list(
            repository.search_product_vector_matches(
                query_embedding=query_embedding,
                product_type="Computer",
                min_score=min_score,
                top_k=pool_size,
                exclude_icecat=exclude_icecat,
            )
        )
        fallback_filtered = filter_incompatible_matches_fn(
            matches=fallback_matches,
            block_label=block_label,
            block_text=block_text,
            product_type=product_type,
        )
        fallback_filtered = filter_disabled_sources_fn(
            matches=fallback_filtered,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
        )
        fallback_filtered = dedupe_ranked_matches_fn(fallback_filtered)
        if len(fallback_filtered) >= rerank_candidate_target or len(fallback_matches) < pool_size:
            break
    return select_pre_rerank_candidates_fn(
        matches=fallback_filtered,
        technical_spec_text=" ".join(value for value in (block_label, block_text) if value),
        product_type=product_type,
        limit=rerank_candidate_target,
    )


def collect_compatible_vector_matches(
    *,
    repository: Any,
    query_embedding: Sequence[float],
    product_type: str | None,
    block_label: str,
    block_text: str,
    min_score: float,
    top_k: int,
    xnk_retrieval_enabled: bool,
    strict_product_type_matching: bool,
    normalize_text_fn: Callable[[str | None], str],
    candidate_pool_sizes_fn: Callable[[int, int], list[int]],
    estimate_rerank_candidate_target_fn: Callable[..., int],
    estimate_scoped_candidate_pool_limit_fn: Callable[..., int],
    should_keep_expanding_scoped_monitor_pool_fn: Callable[..., bool],
    should_force_keyword_fallback_for_large_monitor_fn: Callable[..., bool],
    collect_keyword_fallback_matches_fn: Callable[..., list[Any]],
    collect_server_workstation_fallback_matches_fn: Callable[..., list[Any]],
    filter_incompatible_matches_fn: Callable[..., list[Any]],
    filter_disabled_sources_fn: Callable[..., list[Any]],
    dedupe_ranked_matches_fn: Callable[[Sequence[Any]], list[Any]],
    select_pre_rerank_candidates_fn: Callable[..., list[Any]],
    exclude_icecat: bool = False,
) -> list[Any]:
    candidate_pool_k = max(max(1, int(top_k)), 25)
    rerank_candidate_target = estimate_rerank_candidate_target_fn(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        top_k=top_k,
    )
    max_candidate_pool_k = estimate_scoped_candidate_pool_limit_fn(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        candidate_pool_k=candidate_pool_k,
    )
    filtered: list[Any] = []

    for pool_size in candidate_pool_sizes_fn(candidate_pool_k, max_candidate_pool_k):
        scoped_matches = list(
            repository.search_product_vector_matches(
                query_embedding=query_embedding,
                product_type=product_type,
                min_score=min_score,
                top_k=pool_size,
                exclude_icecat=exclude_icecat,
            )
        )
        filtered = filter_incompatible_matches_fn(
            matches=scoped_matches,
            block_label=block_label,
            block_text=block_text,
            product_type=product_type,
        )
        filtered = filter_disabled_sources_fn(
            matches=filtered,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
        )
        filtered = dedupe_ranked_matches_fn(filtered)
        needs_deeper_scan = should_keep_expanding_scoped_monitor_pool_fn(
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            matches=filtered,
        )
        if (len(filtered) >= rerank_candidate_target and not needs_deeper_scan) or len(scoped_matches) < pool_size:
            break

    filtered = select_pre_rerank_candidates_fn(
        matches=filtered,
        technical_spec_text=" ".join(value for value in (block_label, block_text) if value),
        product_type=product_type,
        limit=rerank_candidate_target,
    )
    if _is_storage_drive_request(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        normalize_text_fn=normalize_text_fn,
    ):
        keyword_fallback = collect_keyword_fallback_matches_fn(
            repository=repository,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            top_k=top_k,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            limit=rerank_candidate_target,
            force=True,
            exclude_icecat=exclude_icecat,
        )
        if keyword_fallback:
            merged = dedupe_ranked_matches_fn([*filtered, *keyword_fallback])
            filtered = select_pre_rerank_candidates_fn(
                matches=merged,
                technical_spec_text=" ".join(value for value in (block_label, block_text) if value),
                product_type=product_type,
                limit=rerank_candidate_target,
            )
    if should_force_keyword_fallback_for_large_monitor_fn(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        matches=filtered,
    ):
        keyword_fallback = collect_keyword_fallback_matches_fn(
            repository=repository,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            top_k=top_k,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            limit=rerank_candidate_target,
            force=True,
        )
        if keyword_fallback:
            return keyword_fallback
    if not filtered:
        keyword_fallback = collect_keyword_fallback_matches_fn(
            repository=repository,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            top_k=top_k,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            limit=rerank_candidate_target,
            exclude_icecat=exclude_icecat,
        )
        if keyword_fallback:
            return keyword_fallback
    if not filtered:
        workstation_fallback = collect_server_workstation_fallback_matches_fn(
            repository=repository,
            query_embedding=query_embedding,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            min_score=min_score,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            candidate_pool_k=candidate_pool_k,
            max_candidate_pool_k=max_candidate_pool_k,
            rerank_candidate_target=rerank_candidate_target,
            exclude_icecat=exclude_icecat,
        )
        if workstation_fallback:
            return workstation_fallback
    if filtered or not (product_type or "").strip() or strict_product_type_matching:
        return filtered

    fallback_filtered: list[Any] = []
    fallback_pool_start = max(candidate_pool_k * 2, 40)
    fallback_pool_max = max(fallback_pool_start, 160)
    for pool_size in candidate_pool_sizes_fn(fallback_pool_start, fallback_pool_max):
        fallback_matches = list(
            repository.search_product_vector_matches(
                query_embedding=query_embedding,
                product_type=None,
                min_score=min_score,
                top_k=pool_size,
                exclude_icecat=exclude_icecat,
            )
        )
        deduped: list[Any] = []
        seen_keys: set[str] = set()
        for item in fallback_matches:
            key = (getattr(item, "vector_key", "") or "").strip()
            if not key:
                key = normalize_text_fn(
                    " ".join(
                        value
                        for value in (
                            getattr(item, "product_type", "") or "",
                            getattr(item, "product_name", "") or "",
                            getattr(item, "datasheet_url", "") or "",
                        )
                        if value
                    )
                )
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append(item)
        fallback_filtered = filter_incompatible_matches_fn(
            matches=deduped,
            block_label=block_label,
            block_text=block_text,
            product_type=product_type,
        )
        fallback_filtered = filter_disabled_sources_fn(
            matches=fallback_filtered,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
        )
        fallback_filtered = dedupe_ranked_matches_fn(fallback_filtered)
        if len(fallback_filtered) >= rerank_candidate_target or len(fallback_matches) < pool_size:
            break
    return select_pre_rerank_candidates_fn(
        matches=fallback_filtered,
        technical_spec_text=" ".join(value for value in (block_label, block_text) if value),
        product_type=product_type,
        limit=rerank_candidate_target,
    )


def _is_storage_drive_request(
    *,
    product_type: str | None,
    block_label: str,
    block_text: str,
    normalize_text_fn: Callable[[str | None], str],
) -> bool:
    if normalize_text_fn(product_type) != "storage device":
        return False
    block_context = normalize_text_fn(" ".join(value for value in (block_label, block_text) if value))
    return any(
        token in block_context
        for token in (
            "o cung",
            "hard drive",
            "hdd",
            "ssd",
            "3.5inch",
            "2.5inch",
            "rpm",
            "cache",
            "allframe",
            "sata",
            "sas",
        )
    )
