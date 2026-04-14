# Cấu Trúc `pipeline.py` Sau Refactor

Tài liệu này mô tả hình dạng hiện tại của luồng retrieval và các module mới đã được tách ra khỏi `src/services/pipeline.py`.

Mục tiêu của đợt refactor này không phải đổi behavior nghiệp vụ, mà là:

- làm `pipeline.py` quay về vai trò orchestration
- tách policy và domain rules sang module riêng
- giảm mức độ "god file" của `pipeline.py`
- giữ interface cũ của `TbmtPipeline` để tránh vỡ call site

## 1. Hình Dạng Mới

```text
src/services/
  pipeline.py
  retrieval_service.py
  retrieval_runtime.py
  retrieval_domain_context.py
  datasheet_compatibility_runtime.py
  vector_match_compatibility.py
  vector_match_gate.py
  datasheet_url_utils.py
  vector_query_builder.py
  datasheet_match_policy.py
  datasheet_match_fallbacks.py
  datasheet_schema_alignment.py
  datasheet_compatibility.py
  datasheet_compatibility_rules.py
```

## 2. Vai Trò Từng Module

### `src/services/pipeline.py`

Giữ các trách nhiệm orchestration:

- `run()`
- `_process_one()`
- wiring dependencies giữa crawler, files, repository, retrieval service
- transaction-level flow cho từng TBMT
- glue code và một phần domain heuristics còn chưa tách hết

`pipeline.py` không còn là nơi giữ toàn bộ utility, query building, compatibility orchestration và leaf rules như trước.

### `src/services/retrieval_service.py`

Giữ service build match cho từng device block:

- build `DeviceMatch`
- gọi vector search / rerank flow
- gọi trực tiếp các retrieval modules đã tách khi có thể
- nhận `RetrievalRuntime` để gom các callback retrieval còn lại thành một boundary rõ ràng

### `src/services/retrieval_runtime.py`

Giữ object runtime để gom các callback retrieval còn đang lấy từ `TbmtPipeline`:

- `RetrievalRuntime`
- `build_pipeline_retrieval_runtime`

Module này chủ yếu giữ dependency injection cho retrieval thành một object có tên rõ ràng thay vì rải khắp `retrieval_service.py`. Sau các bước refactor gần đây, module này đã dùng trực tiếp nhiều retrieval modules phổ thông hơn, và phần wiring `within_type`/`camera_subtype` đã được đẩy sang `datasheet_compatibility_runtime.py`.

### `src/services/datasheet_compatibility_runtime.py`

Giữ runtime riêng cho compatibility scoring:

- `DatasheetCompatibilityRuntime`
- `build_pipeline_datasheet_compatibility_runtime`

Module này gom:

- handler map cho `within_type`
- runtime wiring cho `camera_subtype`

Điểm chính là compatibility runtime không còn được dựng inline trong cả `pipeline.py` lẫn `retrieval_runtime.py`. Điều đó làm cho boundary giữa orchestration, compatibility dispatcher và leaf heuristics rõ hơn.

### `src/services/retrieval_domain_context.py`

Giữ các helper domain hẹp phục vụ query/context inference:

- `extract_max_display_inches`
- `extract_cable_fiber_alias_groups`
- `extract_fiber_core_count`
- `cable_block_prefers_*`
- `camera_block_prefers_accessory`
- `computer_accessory_block_prefers_accessory`
- `biometric_block_prefers_terminal`
- `infer_target_type_from_block_context`

Module này tách các helper query-domain khỏi `pipeline.py` để cả `pipeline` và `retrieval_service` dùng lại.

### `src/services/vector_match_compatibility.py`

Giữ lớp filter mỏng cho candidate compatibility:

- `filter_incompatible_matches`

Module này giúp tách lớp lọc candidate khỏi `pipeline.py`, để runtime và pipeline cùng gọi một implementation chung.

### `src/services/vector_match_gate.py`

Giữ gate compatibility chính cho vector candidate:

- `is_vector_match_compatible`

Module này đã kéo phần decision tree lớn ra khỏi `pipeline.py`. Nó vẫn nhận callback/domain constants từ `pipeline.py`, nên hiện là một boundary tách logic chứ chưa phải tách hoàn toàn khỏi leaf heuristics.

### `src/services/datasheet_url_utils.py`

Nhóm helper mức thấp:

- `normalize_match_text`
- `normalize_datasheet_url`
- `is_xnk_spec_url`
- `score_datasheet_url_quality`
- `format_ranked_datasheet_urls`

Đây là lớp utility dùng chung cho pipeline, retrieval, web và audit/debug output.

### `src/services/vector_query_builder.py`

Giữ logic build query cho retrieval:

- `build_vector_query_text`
- `build_vector_query_aliases`
- `clean_vector_query_part`
- `extract_keyword_search_terms`
- `block_has_sparse_specs`

Module này giờ giữ cả query text builder lẫn alias builder. Các helper domain thấp-level vẫn do `pipeline.py` truyền vào dưới dạng callback để tránh phải di chuyển toàn bộ heuristic cùng một lúc.

### `src/services/datasheet_match_policy.py`

Giữ orchestration của candidate policy:

- `filter_disabled_sources`
- `dedupe_ranked_matches`
- `select_pre_rerank_candidates`
- `rerank_matches_by_datasheet_relevance`

Module này không sở hữu toàn bộ domain heuristics; nó nhận callback từ `pipeline.py`.

### `src/services/datasheet_match_fallbacks.py`

Giữ retrieval fallback flow và candidate pool heuristics:

- `collect_compatible_vector_matches`
- `collect_keyword_fallback_matches`
- `collect_server_workstation_fallback_matches`
- `candidate_pool_sizes`
- `estimate_scoped_candidate_pool_limit`
- `estimate_rerank_candidate_target`
- `should_keep_expanding_scoped_monitor_pool`
- `should_force_keyword_fallback_for_large_monitor`
- `augment_monitor_keyword_terms`
- `is_large_monitor_request`

Module này tách phần fallback orchestration ra khỏi `pipeline.py`, nhưng vẫn nhận callback để giữ behavior cũ.

### `src/services/datasheet_schema_alignment.py`

Giữ logic so khớp normalized specs:

- `normalized_spec_entry_value`
- `normalized_spec_entry_bool`
- `parse_first_numeric_value`
- `schema_values_match`
- `score_normalized_schema_alignment`

Đây là phần rule tương đối "pure" và dễ test độc lập.

### `src/services/datasheet_compatibility.py`

Giữ compatibility dispatcher:

- `score_within_type_compatibility`
- `score_camera_subtype_compatibility`

Dispatcher này nhận handler map từ `pipeline.py`, sau đó route đến leaf rules phù hợp theo `product_type`.

### `src/services/datasheet_compatibility_rules.py`

Giữ các leaf rules theo từng nhóm thiết bị.

Hiện module này đã chứa các rule chính cho:

- `monitor`
- `camera`
- `server`
- `computer`
- `switch`
- `storage`
- `video recorder`
- `video converter`
- `media converter`
- `conduit`
- `network cabinet`
- `fiber enclosure`
- `cable`

## 3. Dependency Graph Sau Refactor

```text
src/main.py
  -> src/use_cases/pipeline_run.py
    -> src/services/pipeline.py

src/services/pipeline.py
  -> src/crawler/*
  -> src/files/*
  -> src/db/repository.py
  -> src/services/retrieval_service.py

src/services/retrieval_service.py
  -> src/services/retrieval_runtime.py
  -> src/services/retrieval_domain_context.py
  -> src/services/datasheet_compatibility_runtime.py
  -> src/services/vector_match_compatibility.py
  -> src/services/vector_match_gate.py
  -> src/services/vector_query_builder.py
  -> src/services/datasheet_url_utils.py
  -> src/services/datasheet_match_policy.py
  -> src/services/datasheet_match_fallbacks.py
  -> src/services/datasheet_schema_alignment.py
  -> src/services/datasheet_compatibility.py
    -> src/services/datasheet_compatibility_rules.py
```

Điểm quan trọng:

- `pipeline.py` vẫn là application orchestrator
- policy và rules đã được kéo thành dependency riêng
- `retrieval_service.py` không còn kéo rải rác nhiều method từ `TbmtPipeline`; phần phụ thuộc còn lại đã được gom vào `retrieval_runtime.py`
- `retrieval_runtime.py` hiện đã dùng trực tiếp `vector_match_compatibility.py` và nhiều retrieval helpers phổ thông; phần wiring compatibility được chuyển tiếp sang `datasheet_compatibility_runtime.py`
- `datasheet_compatibility_runtime.py` là chỗ tập trung để dựng handler map compatibility thay vì để logic đó tồn tại song song trong `pipeline.py` và `retrieval_runtime.py`
- phần refactor giữ mô hình `modular monolith`, chưa tách service runtime

## 4. Call Graph Cấp Cao Của `_process_one()`

```text
_process_one(result, metrics)
  -> detail_crawler.fetch_detail(...)
  -> downloader.download(...)
  -> extractor.extract_text(...)
  -> classifier.classify(raw_text)
  -> spec_extractor.extract(raw_text)
  -> _enrich_spec_with_xnk(...)
  -> device_matcher.extract_device_blocks(...)
  -> product_matcher.discover_suppliers_by_product_type(...)
  -> _extract_tbmt_normalized_specs_by_block(...)
  -> repository.replace_tbmt_normalized_specs(...)
  -> _upsert_product_vectors(...)
  -> _retrieve_vector_matches(...)
  -> repository.upsert_record_by_ma_tbmt(...)
```

Luồng này cho thấy `pipeline.py` hiện tập trung vào điều phối các stage của một TBMT, thay vì sở hữu mọi chi tiết của retrieval internals.

## 5. Call Graph Của Retrieval

```text
_retrieve_vector_matches(device_blocks)
  -> retrieval_service.build_device_match(...)
    -> build vector query
    -> embed query
    -> datasheet_match_fallbacks.collect_compatible_vector_matches(...)
    -> rerank matches
    -> return DeviceMatch
```

Chi tiết luồng candidate:

```text
_collect_compatible_vector_matches(...)
  -> datasheet_match_fallbacks.py
    -> repository.search_product_vector_matches(...)
    -> _filter_incompatible_matches(...)
      -> vector_match_compatibility.py
      -> vector_match_gate.py
      -> datasheet_compatibility_runtime.py
      -> datasheet_compatibility.py
      -> datasheet_compatibility_rules.py
    -> _filter_disabled_sources(...)
      -> datasheet_match_policy.py
      -> datasheet_url_utils.py
    -> _dedupe_ranked_matches(...)
      -> datasheet_match_policy.py
    -> _select_pre_rerank_candidates(...)
      -> datasheet_match_policy.py
    -> keyword fallback nếu cần
    -> workstation fallback nếu cần
    -> unscoped fallback nếu strict matching tắt
```

Rerank sâu:

```text
_rerank_matches_by_datasheet_relevance(...)
  -> datasheet_match_policy.py
  -> datasheet_schema_alignment.py
  -> datasheet_compatibility.py
  -> datasheet_url_utils.py
  -> datasheet_relevance.py
```

## 6. Phân Ranh Giới Sau Refactor

### Orchestration

- `src/services/pipeline.py`

### Match Policy

- `src/services/datasheet_match_policy.py`
- `src/services/datasheet_match_fallbacks.py`
- `src/services/retrieval_runtime.py`

### Domain Rules

- `src/services/datasheet_compatibility_runtime.py`
- `src/services/datasheet_compatibility.py`
- `src/services/datasheet_compatibility_rules.py`
- `src/services/datasheet_schema_alignment.py`
- `src/services/vector_match_gate.py`

### Helper / Infrastructure-facing Support

- `src/services/retrieval_domain_context.py`
- `src/services/vector_match_compatibility.py`
- `src/services/datasheet_url_utils.py`
- `src/services/vector_query_builder.py`
- `src/services/retrieval_service.py`

## 7. Lợi Ích Đạt Được

- `pipeline.py` nhỏ hơn và dễ đọc hơn.
- Query building, alias building, URL scoring, schema scoring và compatibility rules có nơi ở rõ ràng.
- Retrieval fallback flow và candidate pool heuristics có boundary riêng.
- `retrieval_service.py` đã dùng trực tiếp các retrieval modules phổ thông thay vì đi vòng qua nhiều wrapper của `TbmtPipeline`.
- Các callback retrieval còn lại đã được gom vào `retrieval_runtime.py`, nên dependency injection rõ hơn.
- Handler map `within_type` và runtime `camera_subtype` đã có module riêng, không còn dựng song song trong `pipeline.py` và `retrieval_runtime.py`.
- Compatibility gate của vector match đã có module riêng, không còn nằm nguyên khối trong `pipeline.py`.
- Các helper query-domain đã có module riêng, không còn nằm lẫn trong orchestrator.
- Leaf rule theo từng device có thể test và refactor theo nhóm mà không phải mở file orchestrator.
- Rủi ro chỉnh một rule nhỏ làm ảnh hưởng toàn bộ call graph đã giảm bớt.

## 8. Phần Còn Lại Trong `pipeline.py`

Hiện `src/services/pipeline.py` vẫn còn:

- orchestration chính của pipeline
- transaction flow của từng TBMT
- một số helper/glue code thấp-level
- leaf heuristics domain-specific thực sự còn lại
- một số wrapper tương thích để giữ interface `TbmtPipeline` ổn định trong khi call site cũ chưa bị xóa hết

Nói ngắn gọn: file này đã bớt vai trò "god file", nhưng chưa hoàn toàn mỏng.

## 9. Hướng Refactor Tiếp Theo

Các bước tiếp theo hợp lý nhất:

1. Tách tiếp leaf heuristics mà `datasheet_compatibility_runtime.py` và `vector_match_gate.py` vẫn phải lấy từ `TbmtPipeline`.
2. Đẩy thêm low-level compatibility helper sang module rules nếu chúng còn tăng nhanh.
3. Xóa dần các wrapper compatibility/retrieval còn giữ lại trong `pipeline.py` khi call site đã dùng runtime/module trực tiếp.
4. Nếu runtime còn phình ra, tách tiếp rõ hơn giữa retrieval policy runtime và pipeline runtime.

## 10. Ghi Chú Về Chiến Lược Refactor

Đợt refactor này theo chiến lược:

- không đổi public behavior có chủ đích
- giữ interface cũ của `TbmtPipeline`
- tách dần theo PR nhỏ
- dùng test hiện có để khóa behavior

Đây là hướng phù hợp cho repo hiện tại vì codebase vẫn là một modular monolith, và complexity chính nằm ở domain heuristics chứ không phải ở distributed runtime.
