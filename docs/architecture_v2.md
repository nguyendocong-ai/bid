# Định Hướng Kiến Trúc Và Tái Cấu Trúc V2

Tài liệu này tóm tắt hình dạng hiện tại của codebase và đề xuất một lộ trình tái cấu trúc thực tế. Mục tiêu là giúp dự án đi từ trạng thái “chạy được” sang “dễ mở rộng và dễ bảo trì”.

## 1. Kiến Trúc Hiện Tại

Project hiện đang là một modular monolith xoay quanh pipeline xử lý TBMT.

```text
Website TBMT
  -> src/crawler/
  -> src/files/
  -> src/ai/
  -> src/services/pipeline.py
  -> src/db/repository.py
  -> SQLite / PostgreSQL
  -> src/web/server.py

Open Icecat
  -> src/services/icecat_catalog.py
  -> product_vector_index

UN Comtrade / XNK
  -> src/services/xnk_crawler.py
  -> src/services/xnk_spec.py
  -> product_vector_index / spec hints
```

### Từng lớp đang làm gì

- `src/main.py`: bộ điều phối CLI cho crawl, backfill, build catalog, Icecat, XNK và `--serve`.
- `src/services/pipeline.py`: service nghiệp vụ chính cho orchestration TBMT, retrieval, rerank, enrichment và upsert.
- `src/db/repository.py`: lớp persistence kèm khá nhiều helper cho query, normalize và dựng read model.
- `src/web/server.py`: lớp HTTP, nhưng cũng đang ôm cả orchestration retrieval và shaping dữ liệu cho UI.
- `src/config.py`: object cấu hình trung tâm và phần nạp `.env`.
- `src/db/models.py`: mô hình dữ liệu cho TBMT, normalized specs, vector index và các bảng cache.

## 2. Điểm Tốt Đã Có

- Repo đã được chia theo năng lực: `ai`, `crawler`, `files`, `db`, `services`, `web`.
- Mô hình dữ liệu khớp với các stage thật của pipeline.
- Bộ test đủ rộng để bảo vệ nhiều rule quan trọng.
- `Settings.from_env()` tạo một nguồn cấu hình duy nhất cho runtime.
- Cách bootstrap riêng cho SQLite khá thực dụng và giúp local dev đơn giản.

## 3. Rủi Ro Kiến Trúc Chính

- `src/main.py` quá lớn so với vai trò entrypoint. Nó đang giống application layer hơn là một bộ dispatch.
- `src/services/pipeline.py` là một service quá nặng. Nó đang trộn orchestration, retrieval policy, filtering, reranking và điều phối persistence.
- `src/web/server.py` đang lặp lại một phần luồng retrieval thay vì dùng lại một service chung.
- `src/db/repository.py` không chỉ là repository. Nó còn ôm dedupe policy, normalize URL, helper ranking và nhiều hàm dựng read model.
- Ranh giới transaction chưa rõ vì nhiều method trong repository tự `commit()` trực tiếp.
- Việc tiến hóa schema đang dựa vào `create_all()` và vài chỗ `ALTER TABLE` thủ công. Cách này ổn cho hiện tại, nhưng sẽ khó giữ sạch khi schema lớn dần.

## 4. Hình Dạng V2 Đề Xuất

Bước tiếp theo an toàn nhất không phải rewrite toàn bộ, mà là tách bớt trách nhiệm.

```text
entrypoints/
  bộ điều phối CLI
  khởi động web

application/
  use case pipeline TBMT
  use case build datasheet catalog
  các use case backfill
  use case retrieval

infrastructure/
  db session / repository
  crawler
  file extraction
  web server

domain / rules
  classification
  chuẩn hóa spec
  compatibility cho retrieval
  product matching
```

### Hành vi mục tiêu sau refactor

- CLI chỉ parse args và dispatch use case.
- Web handler chỉ validate request và format response.
- Logic retrieval dùng chung nằm trong một service cho cả CLI lẫn web.
- Repository chỉ tập trung vào SQL và persistence, không ôm scoring policy.
- Các rule domain trở thành pure function tái sử dụng được khi có thể.

## 5. Lộ Trình Tái Cấu Trúc Theo PR

### PR 1: Tách shared retrieval service

Phạm vi:

- Đưa vector search chung, compatibility filter, rerank và assembly content map vào một service.
- Cho cả `src/services/pipeline.py` và `src/web/server.py` cùng gọi service đó.
- Trạng thái: đã được triển khai trong `src/services/retrieval_service.py`.
- Trạng thái: các helper retrieval đã tiếp tục được tách khỏi `src/services/pipeline.py` sang các module chuyên biệt:
  - `src/services/datasheet_url_utils.py`
  - `src/services/vector_query_builder.py`
  - `src/services/datasheet_match_policy.py`
  - `src/services/datasheet_match_fallbacks.py`
  - `src/services/retrieval_domain_context.py`
  - `src/services/retrieval_runtime.py`
  - `src/services/datasheet_compatibility_runtime.py`
  - `src/services/vector_match_compatibility.py`
  - `src/services/vector_match_gate.py`
  - `src/services/datasheet_schema_alignment.py`
  - `src/services/datasheet_compatibility.py`
  - `src/services/datasheet_compatibility_rules.py`

Lợi ích:

- Loại bỏ logic bị lặp.
- Dễ test retrieval behavior ở một chỗ duy nhất.

File đích gợi ý:

- `src/services/retrieval_service.py`

### PR 2: Làm gọn repository

Phạm vi:

- Giữ các method persistence trong `src/db/repository.py`.
- Chuyển ranking và fallback policy sang `src/services/product_vector_search.py`.
- Giảm số method trong repository tự sở hữu `commit()`.
- Trạng thái: phần tách vector search/ranking đã có, và ownership transaction theo batch hiện bao phủ catalog build, TBMT pipeline, Icecat indexing và các workflow backfill còn lại.

Lợi ích:

- Ranh giới transaction rõ hơn.
- Dễ ghép các workflow nhiều bước ở service layer.
- Search behavior có thể tái sử dụng mà không kéo policy vào repository.
- Caller có thể quyết định khi nào batch nên commit thay vì để từng method tự commit.

### PR 3: Tách `main.py` thành các module use case

Phạm vi:

- Giữ phần parse argument trong `main.py`.
- Đưa từng workflow sang module use case riêng:
  - TBMT run
  - backfill workflows
  - build datasheet catalog
  - build Icecat catalog
  - XNK workflows
- Trạng thái: `run_once` đã chuyển sang `src/use_cases/pipeline_run.py`, `build_datasheet_catalog` nằm ở `src/use_cases/datasheet_catalog.py`, `build_icecat_catalog` nằm ở `src/use_cases/icecat_catalog.py`, và các helper Icecat đã ở `src/use_cases/icecat_workflows.py`. `src/main.py` chỉ import lại để giữ tương thích CLI. Các helper backfill còn lại vẫn nằm trong `src/use_cases/workflows.py`.

Lợi ích:

- Entry point nhỏ hơn.
- Giảm rủi ro khi thêm một mode CLI mới.

### PR 4: Giảm độ dính giữa web và service

Phạm vi:

- Giữ `src/web/server.py` tập trung vào parse request, shape response và phục vụ HTML.
- Tái sử dụng application services cho retrieval và enrichment.
- Trang thai: upload requirement flow da duoc dua vao `src/use_cases/upload_requirement_search.py`, va `src/web/server.py` da goi use case nay thay vi tu orchestration extract/parse/retrieve inline.
- Trang thai: requirement matching core da duoc tach vao `src/services/requirement_matcher.py`, va `src/use_cases/upload_requirement_search.py` gio chi con dieu phoi.
- Trang thai: requirement search audit da duoc persist vao DB de truy lai file upload, requirement blocks va candidate pass/fail.
- Trang thai: co the gan `relevant datasheet URLs` cho tung block audit de tinh `candidate_recall` va `final_recall` truoc/sau matcher.
- Trang thai: `src/services/requirement_matcher.py` hien danh gia tat ca normalized spec cung mot `field`, chon evidence tot nhat thay vi chi lay gia tri dau tien, va giu lai metadata cua evidence de giai thich ket qua.
- Trang thai: upload requirement ranking hien uu tien them `evidence_quality` truoc khi so den vector score, va UI upload da hien metadata evidence (`actual_display_label`, `actual_source_label`) de giai thich vi sao candidate duoc chon.
- Trang thai: `src/services/requirement_parser.py` hien coi technical spec trich xuat duoc la `must_have` theo mac dinh; `should_have` chi mo cho truong hop uu tien thuong hieu/nha san xuat rat ro, va `exclusions` chi dung khi co cau loai tru minh bach.
- Trang thai: parser da duoc dieu chinh sat hon voi domain hien tai, noi ho so ky thuat chu yeu la tap dieu kien can dat thay vi danh sach soft preference.
- Trang thai: da co storage cho parser feedback labels theo tung constraint/block, va repository da tinh duoc `precision` tong quan, theo block, theo field, va theo predicted classification.
- Trang thai: CLI da ho tro nap parser labels tu file JSON va in requirement parser metrics report truc tiep tu DB audit.
- Trang thai: web server da ho tro `POST /requirement/parser-labels`, `GET /requirement/parser-metrics`, va `GET /requirement/parser-metrics/ui` de review parser quality ngay tren browser/API.

Lợi ích:

- API behavior khớp hơn với CLI behavior.
- Dễ test endpoint server mà không phải mô phỏng lại logic nghiệp vụ trong handler.

### PR 5: Dọn chiến lược migration

Phạm vi:

- Giữ `init_db()` cho bootstrap local nếu thật sự cần.
- Thêm migration path thật cho schema evolution thay vì chỉ dùng `create_all()` cộng vài lệnh `ALTER TABLE` thủ công.

Lợi ích:

- Thay đổi schema an toàn hơn.
- Bảo trì dài hạn tốt hơn.

## 6. Thứ Tự Ưu Tiên Thực Tế

1. Shared retrieval service.
2. Làm gọn repository và dọn transaction.
3. Tách use case của CLI.
4. Đơn giản hóa web handler.
5. Dọn chiến lược migration.

## 7. Những Thứ Cần Giữ Lại

- Các thư mục domain hiện có.
- Bộ test hiện tại.
- Trải nghiệm local thân thiện với SQLite.
- Semantics của model dữ liệu hiện tại.
- Cơ chế retry và resilience hiện có ở những chỗ thật sự hữu ích.

## 8. Bước Tiếp Theo Khuyến Nghị

Bước refactor thực tế tiếp theo là tách các flow `build_*` còn lại và default pipeline flow thành những module riêng, rồi xóa các implementation inline cũ khỏi `main.py`.

## 9. Tài Liệu Bổ Sung

- Cấu trúc `pipeline.py` sau đợt refactor retrieval/policy/rules được mô tả tại [pipeline_refactor_overview.md](/home/mq/data_disk2T/cong/projects/bidding/docs/pipeline_refactor_overview.md).
