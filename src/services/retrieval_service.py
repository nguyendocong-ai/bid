"""Dịch technical_spec của TBMT thành luồng retrieval và map dữ liệu hỗ trợ."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Sequence

from src.ai.device_matcher import DeviceMatch, TbmtDeviceMatcher
from src.db.repository import ProductVectorMatch
from src.services.datasheet_match_fallbacks import (
    collect_compatible_vector_matches,
)
from src.services.datasheet_match_policy import (
    dedupe_ranked_matches,
    filter_disabled_sources,
    rerank_matches_by_datasheet_relevance,
    select_pre_rerank_candidates,
)
from src.services.datasheet_reranker import build_datasheet_reranker
from src.services.datasheet_relevance import score_datasheet_relevance
from src.services.datasheet_schema_alignment import score_normalized_schema_alignment
from src.services.dahua_datasheet_detection import DahuaDatasheetDetector
from src.services.retrieval_domain_context import (
    CABLE_FIBER_TERMS,
    cable_block_prefers_electrical_cable,
    cable_block_prefers_connector,
    cable_block_prefers_networking_cable,
    extract_cable_fiber_alias_groups,
    extract_fiber_core_count,
    extract_max_display_inches,
    infer_target_type_from_block_context,
)
from src.services.retrieval_runtime import build_pipeline_retrieval_runtime
from src.services.datasheet_url_utils import (
    format_ranked_datasheet_urls,
    normalize_datasheet_url,
    normalize_match_text,
    score_datasheet_url_quality,
)
from src.services.tbmt_normalized_specs import (
    build_normalized_tbmt_query_text,
    extract_normalized_tbmt_specs,
)
from src.services.vector_query_builder import (
    build_vector_query_aliases,
    build_vector_query_text,
)
from src.services.datasheet_evidence import build_datasheet_relevance_corpus

@dataclass(frozen=True)
class DatasheetRetrievalResult:
    technical_spec: str
    effective_technical_spec: str
    product_type: str | None
    requested_product_type: str | None
    supplier: str | None
    min_score: float
    top_k: int
    normalized_specs: list[Any]
    matches: list[ProductVectorMatch]
    datasheet_content_map: dict[str, str] = field(default_factory=dict)
    datasheet_raw_text_map: dict[str, str] = field(default_factory=dict)
    datasheet_structured_spec_map: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    datasheet_normalized_spec_map: dict[str, list[dict[str, str]]] = field(default_factory=dict)


class DatasheetRetrievalService:
    # Service này là lớp điều phối: chuẩn hóa spec, search vector, rồi nạp thêm
    # các map hỗ trợ để UI và pipeline dùng lại.
    def __init__(self, *, settings: Any, repository: Any, vector_indexer: Any) -> None:
        self._settings = settings
        self._repository = repository
        self._vector_indexer = vector_indexer
        self._datasheet_reranker = build_datasheet_reranker(settings=settings)

    def build_device_match(
        self,
        *,
        index: int,
        label: str,
        technical_spec_text: str,
        product_type: str | None,
        normalized_specs: Sequence[Any] | None = None,
    ) -> DeviceMatch:
        # Dùng khi cần match một block TBMT đơn lẻ để hiển thị nhanh.
        result = self._build_search_result(
            technical_spec=technical_spec_text,
            product_type=product_type,
            supplier=None,
            min_score=float(getattr(self._settings, "vector_retrieval_min_score", 0.12)),
            top_k=max(1, int(getattr(self._settings, "vector_retrieval_top_k", 5))),
            block_label=label,
            block_text=technical_spec_text,
            normalized_specs=normalized_specs,
        )
        display_matches = result.matches[: result.top_k]
        matched = display_matches[0] if display_matches else None
        quality_min_score = float(getattr(self._settings, "vector_url_quality_min_score", 0.35))
        quality_weight = float(getattr(self._settings, "vector_url_quality_weight", 0.35))
        ranked_urls = format_ranked_datasheet_urls(
            matches=display_matches,
            product_type=product_type,
            min_quality_score=quality_min_score,
            quality_weight=quality_weight,
        )
        return DeviceMatch(
            index=index,
            label=label,
            product_type=str(product_type or ""),
            matched_product_name=matched.product_name if matched is not None else None,
            datasheet_url=ranked_urls,
        )

    def search_datasheets_by_technical_spec(
        self,
        *,
        technical_spec: str,
        product_type: str | None,
        supplier: str | None,
        min_score: float,
        top_k: int,
        normalized_specs: Sequence[Any] | None = None,
    ) -> DatasheetRetrievalResult:
        # Đây là API chính cho luồng tìm datasheet từ technical_spec thô.
        result = self._build_search_result(
            technical_spec=technical_spec,
            product_type=product_type,
            supplier=supplier,
            min_score=min_score,
            top_k=top_k,
            block_label=technical_spec,
            block_text=technical_spec,
            normalized_specs=normalized_specs,
        )
        return replace(result, **self._load_supporting_maps(result.matches))

    def _build_search_result(
        self,
        *,
        technical_spec: str,
        product_type: str | None,
        supplier: str | None,
        min_score: float,
        top_k: int,
        block_label: str | None,
        block_text: str | None,
        normalized_specs: Sequence[Any] | None,
    ) -> DatasheetRetrievalResult:
        # Chuẩn hóa input trước, sau đó mới đi vào vector retrieval.
        effective_product_type = product_type or TbmtDeviceMatcher._infer_product_type_from_label(technical_spec)
        normalized_spec_items = self._resolve_normalized_specs(
            technical_spec=technical_spec,
            product_type=effective_product_type,
            normalized_specs=normalized_specs,
        )
        effective_technical_spec = build_normalized_tbmt_query_text(
            technical_spec_text=technical_spec,
            normalized_specs=normalized_spec_items,
        )
        query_text = build_vector_query_text(
            block_label=block_label or technical_spec,
            block_text=block_text or technical_spec,
            product_type=effective_product_type,
            normalized_query_text=build_normalized_tbmt_query_text(
                technical_spec_text="",
                normalized_specs=normalized_spec_items,
            ),
            aliases=build_vector_query_aliases(
                product_type=effective_product_type,
                block_label=block_label or technical_spec,
                block_text=block_text or technical_spec,
                normalize_text_fn=normalize_match_text,
                extract_max_display_inches_fn=lambda text: extract_max_display_inches(
                    text,
                    normalize_text_fn=normalize_match_text,
                ),
                cable_block_prefers_connector_fn=cable_block_prefers_connector,
                cable_block_prefers_electrical_cable_fn=cable_block_prefers_electrical_cable,
                cable_block_prefers_networking_cable_fn=cable_block_prefers_networking_cable,
                extract_cable_fiber_alias_groups_fn=lambda text: extract_cable_fiber_alias_groups(
                    text,
                    normalize_text_fn=normalize_match_text,
                ),
                extract_fiber_core_count_fn=lambda text: extract_fiber_core_count(
                    text,
                    normalize_text_fn=normalize_match_text,
                ),
                infer_target_type_from_block_context_fn=infer_target_type_from_block_context,
                cable_fiber_terms=CABLE_FIBER_TERMS,
            ),
            normalize_text_fn=normalize_match_text,
        )
        query_embedding = self._vector_indexer.embed_text(query_text)
        matches = self._collect_ranked_matches(
            effective_technical_spec=effective_technical_spec,
            effective_product_type=effective_product_type,
            block_label=block_label or technical_spec,
            block_text=block_text or technical_spec,
            supplier=supplier,
            query_embedding=query_embedding,
            min_score=min_score,
            top_k=top_k,
            normalized_specs=normalized_spec_items,
        )
        return DatasheetRetrievalResult(
            technical_spec=technical_spec,
            effective_technical_spec=effective_technical_spec,
            product_type=effective_product_type,
            requested_product_type=product_type,
            supplier=supplier,
            min_score=min_score,
            top_k=max(1, int(top_k)),
            normalized_specs=list(normalized_spec_items),
            matches=matches,
        )

    def _collect_ranked_matches(
        self,
        *,
        effective_technical_spec: str,
        effective_product_type: str | None,
        block_label: str,
        block_text: str,
        supplier: str | None,
        query_embedding: list[float],
        min_score: float,
        top_k: int,
        normalized_specs: Sequence[Any],
    ) -> list[ProductVectorMatch]:
        # Có supplier thì search hẹp hơn, không có thì dùng luồng compatible
        # match rộng hơn của pipeline.
        # Detect if this is likely a Dahua product to enforce "no Icecat" policy for Dahua.
        detector = DahuaDatasheetDetector()
        detection = detector.detect(
            supplier=supplier,
            product_name=block_label or block_text,
            datasheet_spec_text=block_text,
        )
        exclude_icecat = detection.is_dahua_datasheet

        runtime = build_pipeline_retrieval_runtime()
        xnk_retrieval_enabled = bool(getattr(self._settings, "xnk_retrieval_enabled", True))
        strict_product_type_matching = bool(getattr(self._settings, "vector_strict_product_type_matching", True))
        effective_top_k = max(1, int(top_k))
        if supplier:
            search_top_k = max(effective_top_k, 25)
            matches = list(
                self._repository.search_product_vector_matches(
                    query_embedding=query_embedding,
                    product_type=effective_product_type,
                    supplier=supplier,
                    min_score=min_score,
                    top_k=search_top_k,
                    exclude_icecat=exclude_icecat,
                )
            )
            matches = runtime.filter_incompatible_matches_fn(
                matches=matches,
                block_label=block_label,
                block_text=block_text,
                product_type=effective_product_type,
            )
            matches = filter_disabled_sources(
                matches=matches,
                xnk_retrieval_enabled=xnk_retrieval_enabled,
                is_xnk_spec_url_fn=runtime.is_xnk_spec_url_fn,
            )
            matches = dedupe_ranked_matches(
                matches,
                normalize_match_text_fn=normalize_match_text,
                normalize_datasheet_url_fn=normalize_datasheet_url,
            )
            matches = select_pre_rerank_candidates(
                matches=matches,
                technical_spec_text=effective_technical_spec,
                product_type=effective_product_type,
                limit=max(effective_top_k, 8),
                normalize_match_text_fn=normalize_match_text,
                within_type_score_fn=runtime.within_type_score_fn,
                camera_subtype_score_fn=runtime.camera_subtype_score_fn,
                url_quality_fn=score_datasheet_url_quality,
            )
        else:
            matches = collect_compatible_vector_matches(
                repository=self._repository,
                query_embedding=query_embedding,
                product_type=effective_product_type,
                block_label=block_label,
                block_text=block_text,
                min_score=min_score,
                top_k=effective_top_k,
                xnk_retrieval_enabled=xnk_retrieval_enabled,
                strict_product_type_matching=strict_product_type_matching,
                normalize_text_fn=normalize_match_text,
                candidate_pool_sizes_fn=runtime.candidate_pool_sizes_fn,
                estimate_rerank_candidate_target_fn=runtime.estimate_rerank_candidate_target_fn,
                estimate_scoped_candidate_pool_limit_fn=runtime.estimate_scoped_candidate_pool_limit_fn,
                should_keep_expanding_scoped_monitor_pool_fn=runtime.should_keep_expanding_scoped_monitor_pool_fn,
                should_force_keyword_fallback_for_large_monitor_fn=runtime.should_force_keyword_fallback_for_large_monitor_fn,
                collect_keyword_fallback_matches_fn=runtime.collect_keyword_fallback_matches_fn,
                collect_server_workstation_fallback_matches_fn=runtime.collect_server_workstation_fallback_matches_fn,
                filter_incompatible_matches_fn=runtime.filter_incompatible_matches_fn,
                filter_disabled_sources_fn=runtime.filter_disabled_sources_fn,
                dedupe_ranked_matches_fn=runtime.dedupe_ranked_matches_fn,
                select_pre_rerank_candidates_fn=runtime.select_pre_rerank_candidates_fn,
                exclude_icecat=exclude_icecat,
            )

        matches = rerank_matches_by_datasheet_relevance(
            repository=self._repository,
            technical_spec_text=effective_technical_spec,
            product_type=effective_product_type,
            matches=matches,
            normalized_specs=list(normalized_specs),
            normalize_datasheet_url_fn=normalize_datasheet_url,
            build_relevance_corpus_fn=build_datasheet_relevance_corpus,
            within_type_score_fn=runtime.within_type_score_fn,
            camera_subtype_score_fn=runtime.camera_subtype_score_fn,
            schema_alignment_fn=lambda **kwargs: score_normalized_schema_alignment(
                normalize_text_fn=normalize_match_text,
                **kwargs,
            ),
            relevance_score_fn=score_datasheet_relevance,
            url_quality_fn=score_datasheet_url_quality,
            datasheet_reranker=self._datasheet_reranker,
            reranker_top_n=int(getattr(self._settings, "vector_rerank_top_n", 0) or 0),
            reranker_weight=float(getattr(self._settings, "vector_rerank_weight", 0.0) or 0.0),
            schema_score_weight=float(getattr(self._settings, "vector_schema_score_weight", 1.0) or 1.0),
            relevance_score_weight=float(getattr(self._settings, "vector_relevance_score_weight", 1.0) or 1.0),
            quality_score_weight=float(getattr(self._settings, "vector_quality_score_weight", 2.0) or 2.0),
            vector_score_weight=float(getattr(self._settings, "vector_similarity_score_weight", 3.0) or 3.0),
        )
        return dedupe_ranked_matches(
            matches,
            normalize_match_text_fn=normalize_match_text,
            normalize_datasheet_url_fn=normalize_datasheet_url,
        )[:effective_top_k]

    def _load_supporting_maps(self, matches: Sequence[ProductVectorMatch]) -> dict[str, dict[str, Any]]:
        # Lấy thêm content/raw/spec maps cho các URL đã được match.
        urls = []
        seen: set[str] = set()
        for match in matches:
            normalized = normalize_datasheet_url(match.datasheet_url)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            urls.append(normalized)

        if not urls:
            return {
                "datasheet_content_map": {},
                "datasheet_raw_text_map": {},
                "datasheet_structured_spec_map": {},
                "datasheet_normalized_spec_map": {},
            }

        content_map = self._repository.get_datasheet_content_map(urls, max_chars=6000)
        raw_text_map = self._repository.get_datasheet_raw_text_map(urls, max_chars=0)
        structured_spec_map = self._repository.get_datasheet_structured_spec_map(urls)
        normalized_spec_map = self._repository.get_datasheet_normalized_spec_map(urls)
        return {
            "datasheet_content_map": content_map,
            "datasheet_raw_text_map": raw_text_map,
            "datasheet_structured_spec_map": structured_spec_map,
            "datasheet_normalized_spec_map": normalized_spec_map,
        }

    @staticmethod
    def _resolve_normalized_specs(
        *,
        technical_spec: str,
        product_type: str | None,
        normalized_specs: Sequence[Any] | None,
    ) -> list[Any]:
        # Nếu caller đã chuẩn bị normalized specs thì dùng luôn, không tính lại.
        if normalized_specs is not None:
            return list(normalized_specs)
        return extract_normalized_tbmt_specs(
            technical_spec_text=technical_spec,
            product_type=product_type,
            device_label=technical_spec,
        )
