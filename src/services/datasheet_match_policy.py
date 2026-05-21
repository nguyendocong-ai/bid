from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any, Callable, Sequence

from src.services.catalog_authority import CatalogAuthority
from src.services.datasheet_candidate_specs import resolve_candidate_datasheet_context
from src.services.datasheet_reranker import DatasheetRerankCandidate


@dataclass(frozen=True)
class _RerankSignal:
    item: Any
    index: int
    url: str
    normalized_url: str
    datasheet_content: str
    within_type_score: int
    camera_subtype_score: int
    schema_score: int
    relevance_score: int
    quality_score: float
    vector_score: float
    dahua_priority: float


_CATALOG_AUTHORITY = CatalogAuthority()
_DAHUA_RERANK_SCORE_BONUS = 4.0


def score_editable_dahua_pdf_priority(item: Any, *, datasheet_content: str | None = None) -> float:
    if not _CATALOG_AUTHORITY.is_editable(
        datasheet_url=getattr(item, "datasheet_url", None),
        supplier=getattr(item, "supplier", None),
        product_name=getattr(item, "product_name", None),
        datasheet_spec_text=datasheet_content,
    ):
        return 0.0
    return 1.0


def prioritize_editable_dahua_pdf_matches(matches: Sequence[Any]) -> list[Any]:
    candidates = list(matches or [])
    if len(candidates) <= 1:
        return candidates
    scored = [
        (score_editable_dahua_pdf_priority(item), -index, item)
        for index, item in enumerate(candidates)
    ]
    if not any(priority > 0.0 for priority, _, _ in scored):
        return candidates
    scored.sort(key=lambda value: (value[0], value[1]), reverse=True)
    return [item for _, _, item in scored]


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
    soft_scoring_enabled: bool = True,
) -> list[Any]:
    candidates = list(matches or [])
    if not candidates:
        return []
    bounded_limit = max(1, int(limit))
    normalized_type = normalize_match_text_fn(product_type)
    if normalized_type == "video recorder":
        bounded_limit = max(bounded_limit, 16)
    has_dahua_priority = any(score_editable_dahua_pdf_priority(item) > 0.0 for item in candidates)
    if len(candidates) <= bounded_limit and normalized_type not in {
        "server",
        "computer",
        "video converter",
        "video recorder",
        "media converter",
        "network switch",
        "fiber enclosure",
        "conduit",
    } and not has_dahua_priority:
        return candidates

    scored_items: list[tuple[int, int, float, float, float, int, Any]] = []
    for index, item in enumerate(candidates):
        within_type_score = within_type_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content="",
        )
        if not soft_scoring_enabled and within_type_score < 0:
            continue
        camera_subtype_score = camera_subtype_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content="",
        )
        if not soft_scoring_enabled and camera_subtype_score < 0:
            continue
        quality_score = url_quality_fn(
            url=(getattr(item, "datasheet_url", "") or "").strip(),
            supplier=getattr(item, "supplier", None),
            product_type=product_type,
        )
        dahua_priority = score_editable_dahua_pdf_priority(item)
        vector_score = float(getattr(item, "score", 0.0) or 0.0)
        scored_items.append(
            (
                within_type_score,
                camera_subtype_score,
                dahua_priority,
                quality_score,
                vector_score,
                -index,
                item,
            )
        )

    if not scored_items:
        return prioritize_editable_dahua_pdf_matches(candidates)[:bounded_limit]

    scored_items.sort(
        key=lambda value: (value[0], value[1], value[2], value[3], value[4], value[5]),
        reverse=True,
    )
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
    datasheet_reranker: Any | None = None,
    reranker_top_n: int = 0,
    reranker_weight: float = 0.0,
    schema_score_weight: float = 1.0,
    relevance_score_weight: float = 1.0,
    quality_score_weight: float = 2.0,
    vector_score_weight: float = 3.0,
    soft_scoring_enabled: bool = True,
    timing_callback: Callable[[dict[str, Any]], None] | None = None,
) -> list[Any]:
    started_at = time.perf_counter()
    timings: dict[str, float] = {
        "load_maps_elapsed_seconds": 0.0,
        "build_corpus_elapsed_seconds": 0.0,
        "within_type_elapsed_seconds": 0.0,
        "camera_subtype_elapsed_seconds": 0.0,
        "schema_elapsed_seconds": 0.0,
        "relevance_elapsed_seconds": 0.0,
        "quality_elapsed_seconds": 0.0,
        "dahua_priority_elapsed_seconds": 0.0,
        "base_sort_elapsed_seconds": 0.0,
        "external_reranker_elapsed_seconds": 0.0,
        "final_sort_elapsed_seconds": 0.0,
    }

    def emit_timing(*, input_count: int, output_count: int, skipped_reason: str | None = None) -> None:
        if timing_callback is None:
            return
        payload = {
            **timings,
            "input_count": input_count,
            "output_count": output_count,
            "skipped_reason": skipped_reason,
            "elapsed_seconds": round(time.perf_counter() - started_at, 4),
        }
        timing_callback(payload)

    if not matches:
        emit_timing(input_count=0, output_count=0, skipped_reason="no_matches")
        return list(matches)
    normalized_product_type = str(product_type or "").strip().lower()

    urls = [
        (getattr(item, "datasheet_url", "") or "").strip()
        for item in matches
        if (getattr(item, "datasheet_url", "") or "").strip()
    ]
    if not urls:
        output = prioritize_editable_dahua_pdf_matches(matches)
        emit_timing(input_count=len(matches), output_count=len(output), skipped_reason="no_urls")
        return output

    load_maps_started_at = time.perf_counter()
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
    timings["load_maps_elapsed_seconds"] = round(time.perf_counter() - load_maps_started_at, 4)
    if not any((content_map, raw_text_map, structured_spec_map, normalized_spec_map)):
        output = prioritize_editable_dahua_pdf_matches(matches)
        emit_timing(input_count=len(matches), output_count=len(output), skipped_reason="no_evidence_maps")
        return output

    scored_items: list[_RerankSignal] = []
    for index, item in enumerate(matches):
        url = (getattr(item, "datasheet_url", "") or "").strip()
        normalized = normalize_datasheet_url_fn(url)
        candidate_context = resolve_candidate_datasheet_context(
            datasheet_url=url,
            normalized_url=normalized,
            product_type=(getattr(item, "product_type", None) or product_type or "").strip() or None,
            datasheet_content_map=content_map,
            datasheet_raw_text_map=raw_text_map,
            datasheet_structured_spec_map=structured_spec_map,
            datasheet_normalized_spec_map=normalized_spec_map,
        )
        score_started_at = time.perf_counter()
        datasheet_content = build_relevance_corpus_fn(
            datasheet_content=candidate_context.preview_text,
            datasheet_raw_text=candidate_context.raw_text,
            structured_specs=candidate_context.structured_specs,
            normalized_specs=candidate_context.normalized_specs,
        )
        timings["build_corpus_elapsed_seconds"] += time.perf_counter() - score_started_at
        score_started_at = time.perf_counter()
        within_type_score = within_type_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content=datasheet_content,
        )
        timings["within_type_elapsed_seconds"] += time.perf_counter() - score_started_at
        if normalized_product_type == "storage device" and within_type_score < 0:
            continue
        if not soft_scoring_enabled and within_type_score < 0:
            continue
        score_started_at = time.perf_counter()
        camera_subtype_score = camera_subtype_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=item,
            datasheet_content=datasheet_content,
        )
        timings["camera_subtype_elapsed_seconds"] += time.perf_counter() - score_started_at
        if not soft_scoring_enabled and camera_subtype_score < 0:
            continue
        score_started_at = time.perf_counter()
        schema_score, _, _, schema_reject = schema_alignment_fn(
            required_specs=normalized_specs,
            candidate_specs=candidate_context.normalized_specs,
            product_type=product_type,
        )
        timings["schema_elapsed_seconds"] += time.perf_counter() - score_started_at
        if not soft_scoring_enabled and schema_reject:
            continue
        score_started_at = time.perf_counter()
        relevance_score = relevance_score_fn(
            technical_spec_text=technical_spec_text,
            datasheet_content=datasheet_content,
        )
        timings["relevance_elapsed_seconds"] += time.perf_counter() - score_started_at
        score_started_at = time.perf_counter()
        quality_score = url_quality_fn(
            url=url,
            supplier=getattr(item, "supplier", None),
            product_type=product_type,
        )
        timings["quality_elapsed_seconds"] += time.perf_counter() - score_started_at
        vector_score = float(getattr(item, "score", 0.0) or 0.0)
        score_started_at = time.perf_counter()
        dahua_priority = score_editable_dahua_pdf_priority(item, datasheet_content=datasheet_content)
        timings["dahua_priority_elapsed_seconds"] += time.perf_counter() - score_started_at
        scored_items.append(
            _RerankSignal(
                item=item,
                index=index,
                url=url,
                normalized_url=normalized,
                datasheet_content=datasheet_content,
                within_type_score=within_type_score,
                camera_subtype_score=camera_subtype_score,
                schema_score=schema_score,
                relevance_score=relevance_score,
                quality_score=quality_score,
                vector_score=vector_score,
                dahua_priority=dahua_priority,
            )
        )

    if not scored_items:
        output = prioritize_editable_dahua_pdf_matches(matches)
        emit_timing(input_count=len(matches), output_count=len(output), skipped_reason="no_scored_items")
        return output

    sort_started_at = time.perf_counter()
    base_ranked = sorted(
        scored_items,
        key=lambda value: _base_rerank_sort_key(value),
        reverse=True,
    )
    timings["base_sort_elapsed_seconds"] = round(time.perf_counter() - sort_started_at, 4)
    reranker_scores: dict[str, float] = {}
    normalized_top_n = max(0, int(reranker_top_n or 0))
    if datasheet_reranker is not None and normalized_top_n > 0:
        rerank_candidates = [
            value
            for value in base_ranked[:normalized_top_n]
            if value.normalized_url or value.url
        ]
        if rerank_candidates:
            reranker_started_at = time.perf_counter()
            raw_scores = datasheet_reranker.score_candidates(
                technical_spec_text=technical_spec_text,
                product_type=product_type,
                normalized_specs=normalized_specs,
                candidates=[
                    DatasheetRerankCandidate(
                        datasheet_url=value.url,
                        product_type=getattr(value.item, "product_type", None) or product_type,
                        supplier=getattr(value.item, "supplier", None),
                        product_name=getattr(value.item, "product_name", None),
                        datasheet_content=value.datasheet_content,
                    )
                    for value in rerank_candidates
                ],
            )
            timings["external_reranker_elapsed_seconds"] = round(time.perf_counter() - reranker_started_at, 4)
            reranker_scores = {
                str(url or "").strip().lower(): float(score or 0.0)
                for url, score in dict(raw_scores or {}).items()
                if str(url or "").strip()
            }

    sort_started_at = time.perf_counter()
    ranked = sorted(
        scored_items,
        key=lambda value: _final_rerank_sort_key(
            value,
            reranker_scores=reranker_scores,
            reranker_weight=reranker_weight,
            schema_score_weight=schema_score_weight,
            relevance_score_weight=relevance_score_weight,
            quality_score_weight=quality_score_weight,
            vector_score_weight=vector_score_weight,
        ),
        reverse=True,
    )
    timings["final_sort_elapsed_seconds"] = round(time.perf_counter() - sort_started_at, 4)
    for key, value in list(timings.items()):
        timings[key] = round(float(value), 4)
    output = [value.item for value in ranked]
    emit_timing(input_count=len(matches), output_count=len(output))
    return output


def _base_rerank_sort_key(value: _RerankSignal) -> tuple[int, int, int, int, float, float, float, int]:
    return (
        value.within_type_score,
        value.camera_subtype_score,
        value.schema_score,
        value.relevance_score,
        value.dahua_priority,
        value.quality_score,
        value.vector_score,
        -value.index,
    )


def _final_rerank_sort_key(
    value: _RerankSignal,
    *,
    reranker_scores: dict[str, float],
    reranker_weight: float,
    schema_score_weight: float,
    relevance_score_weight: float,
    quality_score_weight: float,
    vector_score_weight: float,
) -> tuple[int, int, float, float, float, int, int, float, float, int]:
    reranker_score = reranker_scores.get((value.normalized_url or value.url).strip().lower(), 0.0)
    blended_score = (
        value.schema_score * float(schema_score_weight)
        + value.relevance_score * float(relevance_score_weight)
        + value.quality_score * float(quality_score_weight)
        + value.vector_score * float(vector_score_weight)
        + reranker_score * float(reranker_weight)
        + value.dahua_priority * _DAHUA_RERANK_SCORE_BONUS
    )
    return (
        value.within_type_score,
        value.camera_subtype_score,
        blended_score,
        value.dahua_priority,
        reranker_score,
        value.schema_score,
        value.relevance_score,
        value.quality_score,
        value.vector_score,
        -value.index,
    )
