# Lộ Trình Làm Việc Với Repo

Tài liệu này là checklist học repo trong 10 ngày, bám đúng codebase hiện tại.
Mục tiêu là giúp bạn đi từ mức "chạy được repo" tới mức "tự sửa bug nhỏ có test"
và bắt đầu nhận task vừa ở `pipeline`, `db`, hoặc `web`.

## Cách dùng

- Mỗi ngày dành khoảng 2-3 giờ.
- Không cần đọc toàn bộ repo trong một lần.
- Mỗi ngày chỉ làm 4 việc:
  - đọc 1-2 file chính
  - đọc 1 file test liên quan
  - chạy 1-2 lệnh thật
  - ghi chú lại những gì bạn hiểu

Nếu có thời gian ít hơn, vẫn giữ đúng thứ tự ngày. Chậm hơn không sao, miễn là không nhảy cóc.

## Chuẩn bị trước khi bắt đầu

Đảm bảo bạn có thể dùng các lệnh sau:

```powershell
.\bidding-env\Scripts\python -m pip install -e ".[dev]"
.\bidding-env\Scripts\playwright install chromium
.\bidding-env\Scripts\python -m pytest -q
```

Nếu môi trường của bạn không dùng `bidding-env`, thay bằng interpreter Python bạn đang dùng cho repo.

## Ngày 1: Chạy được repo

Mục tiêu: mở được UI và xác nhận project chạy trên máy bạn.

Đọc:

- `README.md`

Chạy:

```powershell
.\bidding-env\Scripts\python -m src.main --serve
```

Làm:

- mở `http://127.0.0.1:8080`
- bấm thử filter, paging, upload nếu có dữ liệu
- ghi lại mọi lỗi setup hoặc thiếu dependency

Hoàn thành khi:

- UI mở được
- bạn biết repo này có web UI/API
- bạn biết lệnh `--serve` hoạt động

## Ngày 2: Hiểu entry point

Mục tiêu: biết repo hỗ trợ những mode chạy nào.

Đọc:

- `src/main.py`
- `src/config.py`

Tập trung vào:

- `parse_args()`
- `main()`

Bạn cần liệt kê được các mode chính:

- chạy crawl mặc định
- `--serve`
- `--backfill-product-types`
- `--backfill-derived-fields`
- `--build-datasheet-catalog`
- `--build-icecat-catalog`
- `--crawl-xnk`
- `--build-xnk-spec`

Bài tập:

- tự viết sơ đồ text: "lệnh nào gọi flow nào"
- mở `.env.example` và đánh dấu 10 biến bạn thấy quan trọng nhất

Hoàn thành khi:

- nhìn một lệnh CLI là bạn biết nó đi vào nhánh nào trong code

## Ngày 3: Hiểu pipeline chính

Mục tiêu: nắm luồng xử lý TBMT end-to-end.

Đọc:

- `src/services/pipeline.py`

Tập trung vào:

- `TbmtPipeline.__init__`
- `run`
- `_process_one`
- `_enrich_spec_with_xnk`
- `_upsert_product_vectors`
- `_retrieve_vector_matches`

Bài tập:

- tự vẽ lại luồng:
  - search crawler
  - detail crawler
  - download file
  - extract text
  - classify
  - extract spec
  - device blocks
  - vector retrieval
  - upsert DB

Hoàn thành khi:

- bạn giải thích được một TBMT đi qua hệ thống như thế nào

## Ngày 4: Hiểu dữ liệu và persistence

Mục tiêu: biết dữ liệu được lưu ở đâu và update thế nào.

Đọc:

- `src/db/models.py`
- `src/db/repository.py`
- `src/db/session.py`

Tập trung vào:

- `TbmtHardware`
- `ProductVectorIndex`
- `upsert_record_by_ma_tbmt`
- `upsert_product_vectors`

Chạy:

```powershell
.\bidding-env\Scripts\python -m pytest tests/test_repository.py -q
```

Bài tập:

- tự trả lời:
  - `ma_tbmt` dùng để làm gì
  - khi rerun thì record nào bị update
  - `product_vector_index` dùng để làm gì

Hoàn thành khi:

- bạn hiểu repo này không chỉ crawl, mà còn lưu tri thức để retrieval lại

## Ngày 5: Hiểu test theo chức năng

Mục tiêu: biết file test nào bảo vệ vùng nào.

Đọc:

- `tests/test_repository.py`
- `tests/test_product_matcher.py`
- `tests/test_pipeline_xnk_enrichment.py`
- `tests/test_web_server_utils.py`

Chạy:

```powershell
.\bidding-env\Scripts\python -m pytest tests/test_product_matcher.py -q
.\bidding-env\Scripts\python -m pytest tests/test_web_server_utils.py -q
```

Bài tập:

- với mỗi file test, ghi 1 dòng:
  - file này bảo vệ logic gì

Hoàn thành khi:

- bạn biết sửa vùng nào thì phải mở test nào trước

## Ngày 6: Hiểu web/API

Mục tiêu: biết dữ liệu đi từ API ra UI như thế nào.

Đọc:

- `src/web/server.py`
- `src/web/static/index.html`

Chạy:

```powershell
.\bidding-env\Scripts\python -m src.main --serve
```

Bài tập:

- xác định:
  - API nào trả dữ liệu cho bảng chính
  - API nào phục vụ upload search
  - dữ liệu nào được render ở UI

Hoàn thành khi:

- bạn hiểu UI đang đọc dữ liệu nào từ server

## Ngày 7: Làm một sửa nhỏ ở UI hoặc API

Mục tiêu: hoàn thành một thay đổi nhỏ từ đầu đến cuối.

Gợi ý task:

- sửa text hiển thị
- sửa màu/trạng thái/nhãn
- sửa format dữ liệu
- sửa lỗi filter/paging nhỏ

Quy trình:

1. Mở file chính của vùng sửa.
2. Mở test liên quan nếu có.
3. Sửa nhỏ, đúng chỗ.
4. Chạy lại test vùng web.
5. Chạy `--serve` để kiểm tra tay.

Chạy:

```powershell
.\bidding-env\Scripts\python -m pytest tests/test_web_server_utils.py -q
```

Hoàn thành khi:

- có một thay đổi nhỏ nhưng hoàn chỉnh

## Ngày 8: Làm một sửa nhỏ ở DB hoặc normalization

Mục tiêu: bắt đầu sửa vùng nghiệp vụ ổn định hơn.

Gợi ý task:

- normalize URL
- sửa query filter
- sửa dedupe/upsert edge case
- cải thiện log cho repository/backfill

Chạy:

```powershell
.\bidding-env\Scripts\python -m pytest tests/test_repository.py -q
```

Hoàn thành khi:

- bạn sửa được một logic nhỏ mà không phá upsert

## Ngày 9: Đọc sâu retrieval

Mục tiêu: hiểu phần khó nhất của repo.

Đọc:

- `src/services/pipeline.py`

Tập trung vào:

- `_collect_compatible_vector_matches`
- `_rerank_matches_by_datasheet_relevance`
- `_is_vector_match_compatible`
- `build_vector_query_text`

Đọc kèm:

- `tests/test_pipeline_xnk_enrichment.py`

Bài tập:

- ghi lại bằng lời của bạn:
  - vì sao không thể chỉ lấy top-k vector score
  - tại sao phải có compatibility filter
  - tại sao phải rerank theo datasheet content

Hoàn thành khi:

- bạn hiểu retrieval ở repo này là multi-stage, không phải chỉ là similarity search đơn giản

## Ngày 10: Sửa một bug nhỏ trong pipeline

Mục tiêu: hoàn thành một thay đổi thật trong vùng trung tâm của repo.

Gợi ý task:

- sửa một branch log/skip
- sửa một edge case retrieval nhỏ
- thêm test cho fallback cụ thể
- cải thiện formatting hoặc điều kiện guard

Quy trình:

1. Chọn bug nhỏ, không refactor rộng.
2. Mở test liên quan trước.
3. Nếu cần, thêm hoặc sửa test.
4. Chạy test đúng vùng.
5. Chạy lại flow thật nếu task có ảnh hưởng tới UI hoặc DB.

Chạy:

```powershell
.\bidding-env\Scripts\python -m pytest tests/test_pipeline_xnk_enrichment.py -q
.\bidding-env\Scripts\python -m pytest tests/test_product_matcher.py -q
```

Hoàn thành khi:

- bạn sửa được một bug nhỏ ở `pipeline` có test đi kèm

## Checklist mỗi khi nhận task

Trước khi sửa:

- task thuộc `main`, `pipeline`, `db`, `web`, hay `ai`
- file chính của vùng đó là file nào
- test nào đang bảo vệ vùng đó
- input/output của đoạn code đó là gì

Sau khi sửa:

- chạy test đúng vùng
- nếu có UI thì chạy `--serve`
- nếu có DB thì nghĩ đến dedupe, upsert, rerun
- đọc log để chắc không sinh lỗi mới

## Các lệnh bạn sẽ dùng nhiều nhất

```powershell
.\bidding-env\Scripts\python -m src.main
.\bidding-env\Scripts\python -m src.main --serve
.\bidding-env\Scripts\python -m src.main --backfill-derived-fields
.\bidding-env\Scripts\python -m src.main --build-datasheet-catalog
.\bidding-env\Scripts\python -m pytest -q
.\bidding-env\Scripts\python -m pytest tests/test_repository.py -q
.\bidding-env\Scripts\python -m pytest tests/test_web_server_utils.py -q
.\bidding-env\Scripts\python -m pytest tests/test_product_matcher.py -q
.\bidding-env\Scripts\python -m pytest tests/test_pipeline_xnk_enrichment.py -q
```

## Mẫu ghi chú mỗi ngày

Bạn có thể dùng mẫu ngắn này:

```text
Ngay:
File da doc:
Lenh da chay:
Toi da hieu them dieu gi:
Cho nao con mo ho:
Task nho tiep theo:
```

## Sau 10 ngày, bạn nên tự làm được gì

- chạy được repo mà không phải hỏi lại lệnh cơ bản
- trace được dữ liệu từ `src/main.py` tới DB và UI
- sửa được bug nhỏ có test
- review được thay đổi vừa trong `pipeline`, `db`, hoặc `web`
