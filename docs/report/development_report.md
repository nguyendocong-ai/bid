# Báo Cáo Phát Triển - TBMT Hardware Crawler

Ngày: 2026-02-26

## 1) Mục Tiêu Của Đợt Phát Triển Này

Phát triển chương trình theo kế hoạch đã xây dựng lại trong `docs/plan/implementation_plan.md`,
tập trung vào:
- tăng độ ổn định crawler (popup + chống phát hiện bot + xử lý bị chặn),
- triển khai API/UI để duyệt dữ liệu,
- hỗ trợ lọc/phân trang ở lớp repository,
- cập nhật test và chạy xác minh.

## 2) Các Hạng Mục Đã Triển Khai

### 2.1 Tăng Cứng Crawler Và Chống Phát Hiện Bot

Đã triển khai các module mới:
- `src/crawler/anti_detection.py`
- `src/crawler/popup.py`
- `src/crawler/guard.py`

Đã tích hợp vào luồng crawler:
- `src/crawler/search.py`
- `src/crawler/detail.py`
- `src/services/pipeline.py`

Các hành vi đã triển khai:
- Ngẫu nhiên hóa hồ sơ phiên:
  - User-Agent ngẫu nhiên
  - viewport thực tế
  - ngữ cảnh locale/timezone
  - script ẩn dấu webdriver
- Nhịp thao tác giống người dùng:
  - độ trễ thao tác ngẫu nhiên
  - cuộn trang dần trước khi parse
  - thời gian chờ ngẫu nhiên giữa các trang chi tiết TBMT
- Xử lý popup (bắt buộc):
  - phát hiện dialog/overlay/modal
  - đóng popup theo fallback role/text/button
  - ghi log `popup_detected`, `popup_closed`, `popup_close_failed`
  - bỏ qua item/page nếu không đóng được popup
- Phát hiện bị chặn/captcha:
  - phát hiện tín hiệu chặn trong nội dung trang
  - kích hoạt điều kiện dừng và kết thúc crawl theo hướng an toàn
  - ghi log các sự kiện detection-block

### 2.2 Mở Rộng Pipeline Và Metrics

Đã cập nhật:
- `src/services/pipeline.py`
- `src/services/metrics.py`

Các điều khiển runtime mới:
- giới hạn số TBMT xử lý mỗi lần chạy (`max_tbmt_per_run`)
- jitter giữa các trang TBMT
- hành vi dừng khi phát hiện bị chặn

Các trường metrics mới:
- `detection_block_events`
- `popup_detected_events`
- `popup_close_failures`

### 2.3 Nâng Cấp Product Matching

Đã cập nhật:
- `src/ai/product_matcher.py`

Các cải tiến:
- luồng web search tùy chọn (`duckduckgo html endpoint`) có fallback an toàn
- ưu tiên domain chính thức theo nhóm sản phẩm
- phát hiện URL có khả năng là datasheet
- xử lý bền vững khi web search không khả dụng (không làm vỡ pipeline)

### 2.4 Lớp Truy Vấn CSDL Cho API/UI

Đã cập nhật:
- `src/db/repository.py`

Đã bổ sung:
- `TbmtQueryFilters`
- DTO `TbmtRecord` với `to_dict()`
- hỗ trợ endpoint danh sách:
  - bộ lọc (`ma_tbmt`, `product_type`, `matched_product_name`, khoảng ngày)
  - phân trang (`page`, `page_size`)
  - sắp xếp theo `created_at` tăng/giảm
- lấy chi tiết bản ghi theo `id`

### 2.5 Web API + Web UI

Đã triển khai:
- `src/web/server.py`
- `src/web/static/index.html`
- `src/web/__init__.py`

Các route API đã có:
- `GET /tbmt`
- `GET /tbmt/{id}`
- `GET /health`

Các tính năng UI đã có:
- lọc theo `ma_tbmt`, `product_type`, `matched_product_name`
- lọc theo khoảng ngày
- phân trang phía server
- sắp xếp theo `created_at`
- rút gọn technical spec và có chế độ mở rộng xem đầy đủ
- mở datasheet ở tab mới

### 2.6 Cập Nhật Runtime Và Cấu Hình

Đã cập nhật:
- `src/config.py`
- `src/main.py`
- `.env.example`
- `README.md`

Các bổ sung chính:
- biến môi trường cho anti-detection và pacing
- bật/tắt web search
- cấu hình host/port/page-size cho API
- chế độ chạy server: `python -m src.main --serve`

## 3) Kết Quả Xác Minh Và Test

Đã thực thi ngày 2026-02-26:
- `python3 -m compileall src tests` -> PASS
- `pytest -q` -> `16 passed, 2 skipped`

Các test mới đã thêm:
- `tests/test_popup_handler.py`
- `tests/test_guard.py`
- `tests/test_product_matcher.py`
- `tests/test_repository_query.py`
- `tests/test_web_server_utils.py`

Các test hiện có vẫn được giữ và pass:
- `tests/test_selectors.py`
- `tests/test_classifier.py`
- `tests/test_repository.py`
- `tests/test_extractor_routing.py`

## 4) Mức Độ Đáp Ứng So Với Kế Hoạch

Đã hiện thực trong code:
- yêu cầu xử lý popup
- nền tảng chiến lược chống phát hiện bot (stealth + pacing + dừng an toàn)
- kiểm soát số request mỗi lần chạy
- phát hiện bị chặn/captcha và ghi log
- API/UI có lọc + phân trang + endpoint chi tiết
- mở rộng logging metrics cho sự kiện popup/block

Vẫn cần tăng cứng trước production:
1. Hiệu chỉnh thực tế theo portal thật cho popup/selectors trên các biến thể DOM.
2. Nâng chất lượng search provider và xếp hạng độ tin cậy cho product matching.
3. Test tích hợp end-to-end với trang/tài liệu TBMT thật.
4. Checklist triển khai cho các binary ngoài (`antiword`, `xls2csv`, bộ OCR).

## 5) Kết Quả Cuối Cùng

Codebase hiện đã bám sát kế hoạch triển khai đã xây dựng lại ở mức thực tế,
có thể chạy được, bao gồm tăng cứng crawler, cung cấp API/UI và độ phủ test được cập nhật.
