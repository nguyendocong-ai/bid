# Repo Overview

Tài liệu này tóm tắt kiến trúc và workflow chính của repo `tbmt-hardware-crawler`.
Mục tiêu của file là giúp người mới vào dự án nhanh chóng trả lời 3 câu hỏi:

- Repo này giải quyết bài toán gì?
- Luồng dữ liệu chạy qua những thành phần nào?
- Khi nào cần dùng lệnh, module, hoặc bảng dữ liệu nào?

Tài liệu này bổ sung cho `README.md`. `README.md` phù hợp cho setup và runbook chi tiết,
còn file này tập trung vào bức tranh tổng quan của repo.

## 1. Repo này làm gì?

Repo này tự động thu thập và xử lý các gói thầu mua sắm có yếu tố phần cứng từ hệ thống TBMT,
sau đó:

- crawl danh sách và chi tiết TBMT
- tải các file thông số kỹ thuật đính kèm
- trích xuất text từ PDF, DOCX, XLSX, ZIP, có OCR fallback
- lọc bỏ các gói không phải hardware hoặc không có thông số kỹ thuật hợp lệ
- chuẩn hóa `technical_spec_text` và nhận diện `product_type`
- tìm datasheet và nhà cung cấp phù hợp
- index/retrieve vector từ nguồn catalog để tăng chất lượng matching
- lưu kết quả vào DB và cung cấp UI/API để tra cứu

Ngoài luồng crawl TBMT chính, repo còn có thêm 2 nguồn bổ sung:

- Open Icecat: dùng để build catalog sản phẩm/datasheet có cấu trúc
- UN Comtrade (XNK): dùng để tạo `technical_spec` hint theo nhóm hàng hóa

## 2. Kiến trúc tổng quan

```text
TBMT website
  -> src/crawler
  -> src/files
  -> src/ai + src/services/pipeline.py
  -> src/db
  -> SQLite/PostgreSQL
  -> src/web (UI + API)

Open Icecat
  -> src/services/icecat_catalog.py
  -> product_vector_index

UN Comtrade
  -> src/services/xnk_crawler.py
  -> src/services/xnk_spec.py
  -> product_vector_index / technical spec hints
```

### Các khối chức năng chính

- `src/crawler/`: Playwright crawler cho search/detail TBMT, popup handling, anti-detection, selector logic.
- `src/files/`: download file, extract text, OCR, định tuyến theo định dạng tài liệu.
- `src/ai/`: classifier, spec extractor, device matcher, product matcher, simple vector indexer.
- `src/services/`: orchestration và nghiệp vụ cấp cao nhất, gồm pipeline TBMT, catalog builder, Icecat, XNK, logging, metrics.
- `src/db/`: SQLAlchemy model, session, repository, migration.
- `src/web/`: HTTP server thuần Python và trang UI tĩnh để xem/lọc kết quả.

## 3. Luồng xử lý chính

### Luồng `python -m src.main`

Đây là entrypoint mặc định của repo. Về mặt nghiệp vụ, nó chạy theo thứ tự sau:

1. Tìm danh sách TBMT theo từ khóa cấu hình.
2. Mở từng TBMT để lấy `ma_tbmt`, metadata và link tài liệu kỹ thuật.
3. Tải các file đính kèm về thư mục tạm.
4. Trích xuất text từ file và ghép thành `raw_extracted_text`.
5. Classify gói thầu để loại bỏ non-hardware hoặc nội dung không đủ thông số.
6. Rút gọn/nội suy thành `technical_spec_text`.
7. Tách block thiết bị, suy ra `product_type`, gợi ý `suppliers`.
8. Match datasheet và retrieve vector candidates từ `product_vector_index`.
9. Lưu kết quả vào bảng `tbmt_hardware`.
10. Ghi metrics và structured log cho toàn bộ run.

### Luồng build catalog datasheet

Lệnh `--build-datasheet-catalog` không crawl TBMT. Nó đi theo cặp:

- `product_type + supplier`
- tìm datasheet trên website nhà cung cấp hoặc web search
- tải và trích xuất nội dung
- vector hóa và upsert vào `product_vector_index`

Luồng này giúp pipeline TBMT ưu tiên catalog-first matching thay vì đoán từ từng hồ sơ riêng lẻ.

### Luồng Open Icecat

Luồng Icecat có thể chạy 1 lần hoặc tách 3 bước:

1. `--crawl-icecat-raw`
2. `--classify-icecat`
3. `--index-icecat`

Hoặc dùng 1 lệnh tổng `--build-icecat-catalog`.

Mục đích là đưa một kho sản phẩm chuẩn hóa vào `product_vector_index`, giúp retrieval mạnh hơn
với các nhóm như Camera, Monitor, Server, Switch, Storage, Cable.

### Luồng XNK / Comtrade

Luồng XNK cũng có thể chạy riêng hoặc liên hợp:

1. `--crawl-xnk` để lấy dữ liệu raw từ UN Comtrade
2. `--build-xnk-spec` để sinh file hint `technical_spec`

Hint XNK được dùng để:

- bổ sung `technical_spec_text` khi TBMT quá ngắn
- đưa thêm vector hint vào `product_vector_index`
- mở rộng taxonomy cho các nhóm ngoài hardware CNTT truyền thống

## 4. Model dữ liệu

Repo hiện tại tập trung vào 2 bảng chính.

### `tbmt_hardware`

Bảng kết quả nghiệp vụ cuối cùng cho từng TBMT đã qua xử lý.

- `ma_tbmt`: khóa duy nhất để dedupe
- `title`: tên gói thầu/TBMT
- `product_type`: loại thiết bị đã tổng hợp
- `raw_extracted_text`: text gốc sau khi extract file
- `technical_spec_text`: text đã được làm sạch và sử dụng cho matching
- `spec_extractor_version`: phiên bản parser để backfill có kiểm soát
- `matched_product_name`: tên sản phẩm match được nếu có
- `datasheet_url`: URL datasheet liên quan
- `suppliers`: gợi ý nhà cung cấp
- `source_url`: link về TBMT gốc
- `created_at`: thời điểm lưu bản ghi

### `product_vector_index`

Bảng catalog/retrieval phục vụ matching.

- `vector_key`: khóa duy nhất của vector row
- `ma_tbmt`: nguồn sinh vector, có thể là TBMT, ICECAT, XNK, hoặc catalog item
- `device_index`: vị trí block thiết bị
- `product_type`, `supplier`, `product_name`
- `datasheet_url`
- `content`: nội dung text dùng để embed/retrieve
- `embedding`: vector đã serialise

## 5. Các entrypoint quan trọng

- `src/main.py`: entrypoint CLI và switchboard cho các workflow.
- `src/services/pipeline.py`: luồng TBMT chính, nối các thành phần crawler, extractor, matcher, repository.
- `src/config.py`: đọc `.env` và định nghĩa `Settings`.
- `src/web/server.py`: API + static UI.
- `src/services/icecat_catalog.py`: crawl/classify/index Open Icecat.
- `src/services/xnk_crawler.py`: lấy dữ liệu từ UN Comtrade API.
- `src/services/xnk_spec.py`: biến raw XNK thành hint có thể dùng trong pipeline.

## 6. Cấu trúc thư mục dễ nhớ

```text
src/
  ai/          logic classify, extract, match, vector
  crawler/     Playwright crawler và anti-detection
  db/          models, repository, session, migration
  files/       download, extract, OCR
  services/    pipeline và các luồng nghiệp vụ
  web/         web server và static UI
tests/         unit tests theo từng module/chức năng
docs/          kế hoạch, báo cáo, tài liệu tổng quan
raw/           dữ liệu raw sinh ra từ crawl/import
tmp/           cache, download, output tạm
scripts/       script hỗ trợ, ví dụ Icecat stepwise
```

## 7. Workflow vận hành thường gặp

### Setup nhanh

```bash
pip install -e ".[dev]"
playwright install chromium
```

### Chạy crawl TBMT 1 lần

```bash
python -m src.main
```

### Mở web UI/API

```bash
python -m src.main --serve
```

### Backfill dữ liệu cũ trong DB

```bash
python -m src.main --backfill-derived-fields
```

### Build catalog datasheet

```bash
python -m src.main --build-datasheet-catalog
```

### Build Icecat catalog

```bash
python -m src.main --build-icecat-catalog
```

### Crawl + build XNK hints

```bash
python -m src.main --crawl-xnk --build-xnk-spec
```

### Chạy test

```bash
pytest
```

## 8. Nhóm cấu hình quan trọng

Biến môi trường được tập trung trong `src/config.py` và `.env.example`.
Để dễ nhớ, có thể chia thành 6 nhóm:

- Crawl TBMT: `TBMT_BASE_URL`, `TBMT_SEARCH_KEYWORD`, `TBMT_TIMEOUT_MS`, `TBMT_HEADLESS`.
- Download và extract: `TBMT_DOWNLOAD_DIR`, `TBMT_MAX_ATTACHMENT_SIZE_MB`, `TBMT_KEEP_DOWNLOADED_FILES`.
- Web search / supplier search: `TBMT_WEB_SEARCH_*`, `TBMT_SUPPLIER_SITE_*`.
- Vector retrieval: `TBMT_VECTOR_*`.
- XNK enrichment: `TBMT_XNK_*`.
- Web server: `TBMT_API_HOST`, `TBMT_API_PORT`, `TBMT_API_DEFAULT_PAGE_SIZE`.

Mặc định DB là SQLite:

```env
TBMT_DATABASE_URL=sqlite:///./tbmt_hardware.db
```

Repo vẫn được tổ chức theo kiểu dễ nâng cấp sang DB khác thông qua SQLAlchemy nếu cần.

## 9. Test coverage hiện có

Test suite trong `tests/` đang bao phủ khá tốt các khối rủi ro cao:

- crawler utility và selector behavior
- downloader / fallback download URL
- spec extraction và hardware classification
- device matcher và product matcher
- vector retrieval, repository query, DB migration
- Icecat ingestion
- XNK crawl và XNK spec builder
- web server utility và datasheet summarisation

Điều này cho thấy repo đang ưu tiên khả năng lặp lại kết quả và giảm hồi quy cho logic matching.

## 10. Gợi ý cho người mới vào repo

Nếu cần onboard nhanh, thứ tự đọc hợp lý là:

1. `README.md` để biết cách setup và lệnh run chi tiết.
2. `src/main.py` để thấy các workflow được support.
3. `src/services/pipeline.py` để nắm luồng nghiệp vụ chính.
4. `src/config.py` để biết project được điều khiển bởi env nào.
5. `tests/` để xem các case nghiệp vụ mà hệ thống đang bảo vệ.

Nếu cần debug một TBMT cụ thể, thường sẽ phải nhìn cùng lúc 4 điểm:

- log output
- `tbmt_hardware`
- `product_vector_index`
- file hint/cache trong `tmp/` hoặc `raw/`
