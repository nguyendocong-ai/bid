# TBMT Hardware Crawler

Dự án này xây dựng pipeline tự động chạy hằng ngày để crawl các bản ghi TBMT,
trích xuất thông số kỹ thuật phần cứng, và lưu kết quả hợp lệ vào một bảng duy nhất:
`tbmt_hardware`.

## Tính năng chính

- Crawl trang tìm kiếm bằng Playwright (từ khóa mặc định: `camera`)
- Bỏ qua bản ghi TBMT trùng theo khóa duy nhất `ma_tbmt`
- Tải tệp đính kèm và trích xuất văn bản (PDF, DOC/DOCX, XLS/XLSX, ZIP)
- Lọc bắt buộc chỉ giữ gói thầu phần cứng, có mã lý do bỏ qua
- Suy luận `product_type` và làm sạch `technical_spec`
- Retrieval theo vector theo hướng catalog-first: lấy top-k datasheet phù hợp cho từng thiết bị từ `technical_spec`
- Gợi ý nhà cung cấp theo loại thiết bị (tối đa 5 nhà cung cấp mỗi loại)
- Truy vấn datasheet có bổ sung cả `product_type` và supplier hints
- Trích xuất product profile và index vector vào bảng `product_vector_index`
- Build catalog datasheet theo `product_type + supplier`, sau đó retrieval theo `technical_spec`
- Xử lý lỗi theo từng item, lỗi 1 item không làm dừng toàn bộ run
- Logging có cấu trúc và thống kê tổng kết mỗi lần chạy
- Có cơ chế giảm bị phát hiện bot (ngẫu nhiên profile, pacing, block detection)
- Web UI + REST API để xem và lọc dữ liệu TBMT đã lưu

## Logging

- `TBMT_LOG_FORMAT=auto` (mặc định): hiển thị log dễ đọc trên terminal; nếu redirect ra file sẽ dùng JSON.
- `TBMT_LOG_FORMAT=pretty`: bắt buộc định dạng dễ đọc cho người.
- `TBMT_LOG_FORMAT=json`: bắt buộc định dạng JSON.
- `TBMT_LOG_LEVEL=INFO|DEBUG|WARNING|ERROR`: điều chỉnh mức độ chi tiết log.

## Tương thích tải tệp

- `TBMT_DOWNLOAD_PROXY_BASE_URL` (tùy chọn): cho phép downloader tải tệp thông qua proxy host nội bộ, giữ nguyên path/query.
- Nếu URL tải tệp có `fileId`, downloader sẽ thử thêm endpoint fallback:
  `/api/download/file/browser/public?fileId=...` trên cả proxy host và source host.
- `TBMT_KEEP_DOWNLOADED_FILES=true`: giữ lại tệp đã tải trong `TBMT_DOWNLOAD_DIR` thay vì xóa sau khi trích xuất.

## Web Search

- Tìm kiếm web cho product matching dùng DuckDuckGo HTML endpoint.
- `TBMT_WEB_SEARCH_PROVIDERS` giữ lại để tương thích ngược (mặc định: `duckduckgo`).
- `TBMT_WEB_SEARCH_RESULT_LIMIT` giới hạn số link tối đa mỗi query (mặc định: `10`).

## URL Seeding (Crawl4AI)

- Catalog crawler ho tro URL seeding de lay danh sach URL tu sitemap/Common Crawl truoc khi crawl UI.
- Seeding la optional; neu chua cai `crawl4ai` thi he thong se tu dong fallback ve crawl UI hien tai.
- Cai dat them de bat seeding: `pip install crawl4ai`.
- Bien cau hinh:
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_ENABLED` (mac dinh: `true`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_SOURCE` (mac dinh: `sitemap+cc`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_MAX_URLS` (mac dinh: `4000`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_LIVE_CHECK` (mac dinh: `false`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_PATTERN` (mac dinh: `*.pdf`)

## Vector Index

- `TBMT_VECTOR_INDEX_ENABLED=true|false`: bật/tắt vector index.
- `TBMT_VECTOR_EMBEDDING_DIMENSIONS`: kích thước hash-embedding (mặc định: `192`).
- `TBMT_VECTOR_CATALOG_ONLY_MATCHING=true|false`: bỏ qua crawl datasheet theo từng TBMT, chỉ retrieval từ catalog vectors.
- `TBMT_VECTOR_RETRIEVAL_TOP_K`: số kết quả datasheet trả về mỗi thiết bị (mặc định: `5`).
- `TBMT_VECTOR_RETRIEVAL_MIN_SCORE`: ngưỡng điểm retrieval (mặc định: `0.12`).
- Vector được lưu trong bảng `product_vector_index`.

## Bắt đầu nhanh

1. Cài dependencies:

```bash
pip install -e ".[dev]"
playwright install chromium
```

2. Cấu hình môi trường:

```bash
cp .env.example .env
```

3. Chạy pipeline một lần:

```bash
python -m src.main
```

4. Chạy API + UI server:

```bash
python -m src.main --serve
```

Mở trình duyệt tại: `http://127.0.0.1:8080`.

5. Backfill dữ liệu đã có (tính lại `product_type` và `suppliers`):

```bash
python -m src.main --backfill-product-types
```

6. Build catalog vector datasheet theo `product_type + supplier`:

```bash
python -m src.main --build-datasheet-catalog
```

7. Build catalog trước, sau đó chạy crawl TBMT trong 1 lệnh:

```bash
python -m src.main --build-catalog-first
```

Ghi chú:
- Catalog builder crawl các URL nội bộ trên website nhà cung cấp, sau đó lọc URL datasheet.
- Catalog builder cố gắng thu thập nhiều datasheet cho mỗi cặp `product_type + supplier`.
- Trong quá trình lọc URL, các datasheet URL đã có trong DB sẽ được bỏ qua tự động.
- Để tăng độ phủ, tăng các biến:
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR`
  - `TBMT_CATALOG_WEB_SEARCH_RESULT_LIMIT`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS`

Preset cấu hình gợi ý:
- Debug nhanh (ưu tiên tốc độ):
  - `TBMT_TIMEOUT_MS=3000`
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES=10`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR=5`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS=10`
- Crawl nhiều datasheet (ưu tiên độ phủ):
  - `TBMT_TIMEOUT_MS=15000`
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES=300`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR=20`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS=40`

## Cơ sở dữ liệu

Ứng dụng tự động tạo bảng bằng SQLAlchemy metadata khi khởi động.
Môi trường production nên dùng file migration:

- `src/db/migrations/001_create_tbmt_hardware.sql`

## API tìm datasheet

- Endpoint: `GET /datasheet/search`
- Query params:
  - `technical_spec` (bắt buộc)
  - `product_type` (tùy chọn)
  - `supplier` (tùy chọn)
  - `top_k` (tùy chọn, mặc định `5`, tối đa `20`)
  - `min_score` (tùy chọn, mặc định lấy từ `TBMT_VECTOR_RETRIEVAL_MIN_SCORE`)

Ví dụ:

```bash
curl "http://127.0.0.1:8080/datasheet/search?technical_spec=4mp%20poe%20camera&product_type=Camera&top_k=5"
```

## Scheduler (Cron)

Xem tại:

- `src/scheduler/cron.md`

## Báo cáo dự án

Tài liệu báo cáo được lưu trong:

- `docs/report`
