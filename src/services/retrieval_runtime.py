from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from src.services.datasheet_compatibility_runtime import (
    build_pipeline_datasheet_compatibility_runtime,
)
from src.services.datasheet_match_fallbacks import (
    augment_monitor_keyword_terms,
    candidate_pool_sizes,
    collect_keyword_fallback_matches,
    collect_server_workstation_fallback_matches,
    estimate_rerank_candidate_target,
    estimate_scoped_candidate_pool_limit,
    should_force_keyword_fallback_for_large_monitor,
    should_keep_expanding_scoped_monitor_pool,
)
from src.services.datasheet_match_policy import (
    dedupe_ranked_matches,
    filter_disabled_sources,
    select_pre_rerank_candidates,
)
from src.services.datasheet_url_utils import (
    is_xnk_spec_url,
    normalize_datasheet_url,
    normalize_match_text,
    score_datasheet_url_quality,
)
from src.services.retrieval_domain_context import (
    extract_max_display_inches,
)
from src.services.vector_match_compatibility import (
    filter_incompatible_matches,
)


@dataclass(frozen=True)
class RetrievalRuntime:
    is_xnk_spec_url_fn: Callable[[str | None], bool]
    filter_incompatible_matches_fn: Callable[..., list[Any]]
    within_type_score_fn: Callable[..., int]
    camera_subtype_score_fn: Callable[..., int]
    candidate_pool_sizes_fn: Callable[[int, int], list[int]]
    estimate_rerank_candidate_target_fn: Callable[..., int]
    estimate_scoped_candidate_pool_limit_fn: Callable[..., int]
    should_keep_expanding_scoped_monitor_pool_fn: Callable[..., bool]
    should_force_keyword_fallback_for_large_monitor_fn: Callable[..., bool]
    collect_keyword_fallback_matches_fn: Callable[..., list[Any]]
    collect_server_workstation_fallback_matches_fn: Callable[..., list[Any]]
    filter_disabled_sources_fn: Callable[..., list[Any]]
    dedupe_ranked_matches_fn: Callable[[list[Any]], list[Any]]
    select_pre_rerank_candidates_fn: Callable[..., list[Any]]


def build_pipeline_retrieval_runtime() -> RetrievalRuntime:
    from src.services.pipeline import TbmtPipeline

    compatibility_runtime = build_pipeline_datasheet_compatibility_runtime()
    within_type_score_fn = compatibility_runtime.within_type_score_fn
    camera_subtype_score_fn = compatibility_runtime.camera_subtype_score_fn

    return RetrievalRuntime(
        is_xnk_spec_url_fn=is_xnk_spec_url,
        filter_incompatible_matches_fn=lambda **kwargs: filter_incompatible_matches(
            is_vector_match_compatible_fn=TbmtPipeline._is_vector_match_compatible,
            **kwargs,
        ),
        within_type_score_fn=within_type_score_fn,
        camera_subtype_score_fn=camera_subtype_score_fn,
        candidate_pool_sizes_fn=candidate_pool_sizes,
        estimate_rerank_candidate_target_fn=lambda **kwargs: estimate_rerank_candidate_target(
            normalize_text_fn=normalize_match_text,
            extract_max_display_inches_fn=lambda text: extract_max_display_inches(
                text,
                normalize_text_fn=normalize_match_text,
            ),
            **kwargs,
        ),
        estimate_scoped_candidate_pool_limit_fn=lambda **kwargs: estimate_scoped_candidate_pool_limit(
            normalize_text_fn=normalize_match_text,
            extract_max_display_inches_fn=lambda text: extract_max_display_inches(
                text,
                normalize_text_fn=normalize_match_text,
            ),
            **kwargs,
        ),
        should_keep_expanding_scoped_monitor_pool_fn=lambda **kwargs: should_keep_expanding_scoped_monitor_pool(
            normalize_text_fn=normalize_match_text,
            extract_max_display_inches_fn=lambda text: extract_max_display_inches(
                text,
                normalize_text_fn=normalize_match_text,
            ),
            score_within_type_fn=within_type_score_fn,
            **kwargs,
        ),
        should_force_keyword_fallback_for_large_monitor_fn=lambda **kwargs: should_force_keyword_fallback_for_large_monitor(
            normalize_text_fn=normalize_match_text,
            extract_max_display_inches_fn=lambda text: extract_max_display_inches(
                text,
                normalize_text_fn=normalize_match_text,
            ),
            monitor_candidate_is_device_fn=TbmtPipeline._monitor_candidate_is_device,
            **kwargs,
        ),
        collect_keyword_fallback_matches_fn=lambda **kwargs: collect_keyword_fallback_matches(
            block_has_sparse_specs_fn=TbmtPipeline._block_has_sparse_specs,
            extract_keyword_search_terms_fn=TbmtPipeline._extract_keyword_search_terms,
            augment_monitor_keyword_terms_fn=lambda **augment_kwargs: augment_monitor_keyword_terms(
                normalize_text_fn=normalize_match_text,
                extract_max_display_inches_fn=lambda text: extract_max_display_inches(
                    text,
                    normalize_text_fn=normalize_match_text,
                ),
                **augment_kwargs,
            ),
            filter_incompatible_matches_fn=lambda **compat_kwargs: filter_incompatible_matches(
                is_vector_match_compatible_fn=TbmtPipeline._is_vector_match_compatible,
                **compat_kwargs,
            ),
            filter_disabled_sources_fn=lambda **filter_kwargs: filter_disabled_sources(
                is_xnk_spec_url_fn=is_xnk_spec_url,
                **filter_kwargs,
            ),
            dedupe_ranked_matches_fn=lambda matches: dedupe_ranked_matches(
                matches,
                normalize_match_text_fn=normalize_match_text,
                normalize_datasheet_url_fn=normalize_datasheet_url,
            ),
            select_pre_rerank_candidates_fn=lambda **select_kwargs: select_pre_rerank_candidates(
                normalize_match_text_fn=normalize_match_text,
                within_type_score_fn=within_type_score_fn,
                camera_subtype_score_fn=camera_subtype_score_fn,
                url_quality_fn=score_datasheet_url_quality,
                **select_kwargs,
            ),
            **kwargs,
        ),
        collect_server_workstation_fallback_matches_fn=lambda **kwargs: collect_server_workstation_fallback_matches(
            normalize_text_fn=normalize_match_text,
            server_block_allows_workstation_fallback_fn=TbmtPipeline._server_block_allows_workstation_fallback,
            candidate_pool_sizes_fn=candidate_pool_sizes,
            filter_incompatible_matches_fn=lambda **compat_kwargs: filter_incompatible_matches(
                is_vector_match_compatible_fn=TbmtPipeline._is_vector_match_compatible,
                **compat_kwargs,
            ),
            filter_disabled_sources_fn=lambda **filter_kwargs: filter_disabled_sources(
                is_xnk_spec_url_fn=is_xnk_spec_url,
                **filter_kwargs,
            ),
            dedupe_ranked_matches_fn=lambda matches: dedupe_ranked_matches(
                matches,
                normalize_match_text_fn=normalize_match_text,
                normalize_datasheet_url_fn=normalize_datasheet_url,
            ),
            select_pre_rerank_candidates_fn=lambda **select_kwargs: select_pre_rerank_candidates(
                normalize_match_text_fn=normalize_match_text,
                within_type_score_fn=within_type_score_fn,
                camera_subtype_score_fn=camera_subtype_score_fn,
                url_quality_fn=score_datasheet_url_quality,
                **select_kwargs,
            ),
            **kwargs,
        ),
        filter_disabled_sources_fn=lambda **kwargs: filter_disabled_sources(
            is_xnk_spec_url_fn=is_xnk_spec_url,
            **kwargs,
        ),
        dedupe_ranked_matches_fn=lambda matches: dedupe_ranked_matches(
            matches,
            normalize_match_text_fn=normalize_match_text,
            normalize_datasheet_url_fn=normalize_datasheet_url,
        ),
        select_pre_rerank_candidates_fn=lambda **kwargs: select_pre_rerank_candidates(
            normalize_match_text_fn=normalize_match_text,
            within_type_score_fn=within_type_score_fn,
            camera_subtype_score_fn=camera_subtype_score_fn,
            url_quality_fn=score_datasheet_url_quality,
            **kwargs,
        ),
    )
