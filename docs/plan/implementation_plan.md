# Kế Hoạch Triển Khai Theo Quy Tắc - TBMT Hardware Crawler

Kế hoạch này được xây dựng lại trực tiếp từ `rules.md` và là tài liệu chuẩn để thực hiện theo đúng thứ tự triển khai, tiêu chí nghiệm thu và kiểm tra tuân thủ.

## 1) Mục Tiêu

Xây dựng crawler TBMT tự động chạy hằng ngày với các yêu cầu:
- Tìm kiếm từ khóa `camera` trên Hệ thống Mạng đấu thầu quốc gia.
- Xử lý từng TBMT độc lập, không làm sập toàn bộ phiên chạy.
- Chỉ giữ lại các gói mua sắm phần cứng hữu hình có thông số kỹ thuật.
- Suy luận loại sản phẩm, ghép sản phẩm thực tế, lưu URL datasheet.
- Lưu kết quả vào một bảng `tbmt_hardware` và bỏ qua bản ghi trùng.
- Cung cấp Web UI + REST API để lọc và xem bản ghi.
- Áp dụng hành vi chống phát hiện bot để giảm rủi ro bị chặn.

## 2) Các Ràng Buộc Cố Định Từ Quy Tắc

- Lịch chạy: 1 lần/ngày qua cron.
- Tự động hóa trình duyệt: ưu tiên Playwright, mặc định chạy headless.
- Chỉ insert khi toàn bộ điều kiện kiểm tra đều đạt.
- Bắt buộc xử lý popup trước khi tương tác trang.

## 3) Bảng Truy Vết Quy Tắc -> Hạng Mục Triển Khai

| Mục Quy Tắc | Yêu Cầu Bắt Buộc | Hạng Mục Triển Khai |
|---|---|---|
| 1-2 | Pipeline hằng ngày, cô lập lỗi theo item | `services/pipeline.py`, cron entry, try/except theo từng item |
| 3 | Một bảng `tbmt_hardware`, unique `ma_tbmt` | `db/models.py`, SQL migration, cổng chặn trùng ở repository |
| 4.1 | Thứ tự ưu tiên selector + log fallback | `crawler/selectors.py`, chuỗi retry selector |
| 4.2 | Luồng tìm kiếm với từ khóa `camera` | `crawler/search.py` |
| 4.3 | Phát hiện và đóng popup/modal (bắt buộc) | mới `crawler/popup.py`, tích hợp vào search/detail |
| 5 | Parse trang chi tiết + tìm tệp đính kèm | `crawler/detail.py` |
| 6 | Trích xuất văn bản PDF/DOC/DOCX + OCR | `files/extractor.py`, `files/ocr.py` |
| 7 | Bộ lọc chỉ phần cứng với mã lý do | `ai/classifier.py` |
| 8 | Suy luận và kiểm tra `product_type` | `ai/spec_extractor.py` |
| 9 | Trích xuất `technical_spec_text` đã làm sạch | `ai/spec_extractor.py` |
| 10 | Ghép sản phẩm thương mại bằng web search | `ai/product_matcher.py` với adapter search provider |
| 11 | Trích xuất URL datasheet chính thức trực tiếp | `ai/product_matcher.py` |
| 12 | Hành vi chống phát hiện bot và dừng bảo thủ | chính sách session crawler + guard phát hiện |
| 13 | Web UI + API (`GET /tbmt`, `GET /tbmt/{id}`) | module API + module frontend |
| 14 | Chỉ insert khi qua các cổng duplicate/hardware/spec | `services/pipeline.py`, guard ở repository |
| 15 | Bỏ qua khi lỗi download/extract/classification | xử lý lỗi theo từng stage và tiếp tục |
| 16 | Log bắt buộc ở mức run và popup/block | `services/logging_service.py`, bộ đếm metrics |

## 4) Kế Hoạch Triển Khai Theo Pha

### Pha 1 - Nền Tảng Ổn Định Crawler

Phạm vi:
- Giữ đúng chiến lược selector: role -> placeholder -> label -> text -> structural.
- Bổ sung log lỗi selector đầy đủ.
- Bắt buộc xử lý popup trước khi dùng ô tìm kiếm và trước tương tác ở trang chi tiết.

Đầu ra:
- Tiện ích xử lý popup mới với các chiến lược dialog/overlay/button text (`Dong`, `Close`, `Tat`, `Dong y`, `Xac nhan`).
- Sự kiện: `popup_detected`, `popup_closed`, `popup_close_failed`.
- Luồng search cố định theo từ khóa `camera`.

Nghiệm thu:
- Crawler tiếp tục chạy được khi có popup.
- Nếu popup không đóng được thì bỏ qua trang và ghi log.
- Không phụ thuộc selector chính vào class CSS tự sinh, dễ vỡ.

### Pha 2 - Xử Lý Trang Chi Tiết Và Tệp Đính Kèm

Phạm vi:
- Parse trang chi tiết TBMT và kiểm tra mã TBMT.
- Thu thập tệp kỹ thuật từ ngữ cảnh `Hồ sơ mời thầu` / `Yêu cầu về kỹ thuật`.
- Hỗ trợ định tuyến định dạng: PDF, DOC, DOCX và các định dạng tài liệu thông dụng.

Đầu ra:
- Bộ thu thập tệp đính kèm có lọc theo ngữ cảnh.
- Xử lý lỗi tải tệp theo từng file và logic bỏ qua an toàn.

Nghiệm thu:
- Không có tệp kỹ thuật -> bỏ qua TBMT.
- Lỗi tải tệp không làm dừng toàn bộ phiên chạy.

### Pha 3 - Trích Xuất Và Chuẩn Hóa Văn Bản

Phạm vi:
- Trích xuất văn bản thuần tiếng Việt đã làm sạch.
- Ưu tiên trích xuất text PDF, fallback OCR nếu PDF không có text layer.
- Hỗ trợ DOC/DOCX.

Đầu ra:
- Luồng định tuyến extractor quyết định được theo định dạng.
- Pipeline chuẩn hóa văn bản phù hợp cho bước phân loại.

Nghiệm thu:
- Luồng OCR được kích hoạt khi PDF không trích xuất được text.
- File không hỗ trợ phải được ghi log và bỏ qua an toàn.

### Pha 4 - Lọc Phần Cứng Và Suy Luận Thông Số

Phạm vi:
- Bắt buộc phân loại chỉ phần cứng.
- Ép dùng mã lý do: `NON_HARDWARE_PROCUREMENT`, `NO_TECHNICAL_SPECIFICATION_FOUND`.
- Chỉ suy luận `product_type` khi đã xác nhận là phần cứng.
- Trích xuất yêu cầu kỹ thuật có cấu trúc và loại nhiễu pháp lý/hành chính.

Đầu ra:
- Classifier và spec extractor bám sát các chỉ dấu trong rules.
- Cổng chặn để loại kết quả service/software.

Nghiệm thu:
- TBMT dịch vụ/không phải phần cứng không bao giờ được insert.
- Văn bản trích xuất rỗng hoặc không mang tính kỹ thuật không bao giờ được insert.

### Pha 5 - Ghép Sản Phẩm Và Datasheet

Phạm vi:
- Ghép sản phẩm phần cứng thương mại thực tế từ thông số trích xuất.
- Ưu tiên domain nhà sản xuất chính thức.

Đầu ra:
- Tầng trừu tượng provider cho product matching.
- Bộ kiểm tra URL datasheet (ưu tiên domain chính thức, nhận diện link trực tiếp).

Nghiệm thu:
- `matched_product_name` và `datasheet_url` có thể NULL nếu không tìm thấy.
- Lỗi ở bước matching không làm vỡ toàn bộ phiên chạy.

### Pha 6 - Kiểm Soát Chống Phát Hiện Bot

Phạm vi:
- Stealth trình duyệt: ngẫu nhiên user-agent, viewport thực tế, timezone/locale, harden cờ automation.
- Tương tác giống người dùng: chờ ngẫu nhiên, cuộn dần, tránh điều hướng quá nhanh.
- Kiểm soát request: giới hạn số TBMT/run và jitter giữa các trang chi tiết.
- Guard phát hiện: nếu phát hiện captcha/trang bị chặn thì dừng session theo hướng bảo thủ và ghi log.

Đầu ra:
- Cấu hình chính sách session trong `config.py`.
- Mô hình sự kiện phát hiện block và hành vi dừng.

Nghiệm thu:
- Có tín hiệu phát hiện thì dừng + ghi log, không được retry hung hăng.
- Cơ chế pacing request được áp dụng nhất quán.

### Pha 7 - Web API Và UI

Phạm vi:
- REST API: `GET /tbmt` với bộ lọc (`ma_tbmt`, `product_type`, `matched_product_name`, `from_date`, `to_date`, `page`, `page_size`) và `GET /tbmt/{id}`.
- Phân trang và sắp xếp phía server.
- Bảng UI để lọc và duyệt bản ghi.

Đầu ra:
- Dịch vụ API với query builder dựa trên repository.
- Trang frontend có form lọc, phân trang, sort theo `created_at`, rút gọn spec có mở rộng, datasheet mở tab mới.

Nghiệm thu:
- UI hỗ trợ đầy đủ bộ lọc theo rules.
- API trả metadata phân trang và thứ tự ổn định.

### Pha 8 - Vận Hành, Logging Và Tăng Cứng

Phạm vi:
- Chạy cron hằng ngày.
- Metrics đầy đủ và logging có cấu trúc.
- Xác nhận độ bền end-to-end.

Log bắt buộc ở mức run:
- Thời gian bắt đầu crawl.
- Tổng số TBMT tìm thấy.
- Số bản ghi bỏ qua do trùng.
- Số bản ghi bỏ qua do không phải phần cứng.
- Số bản ghi bỏ qua do không có thông số kỹ thuật.
- Số bản ghi thành công.
- Số lỗi.
- Sự kiện phát hiện/chặn.
- Sự kiện phát hiện popup.
- Số lần đóng popup thất bại.

Nghiệm thu:
- Lỗi của một TBMT không được làm sập job hằng ngày.
- Luôn phát ra run summary ở cuối mỗi lần chạy.

## 5) Định Nghĩa Cổng Insert (Bất Di Bất Dịch)

Chỉ insert vào `tbmt_hardware` khi tất cả điều kiện sau đều đúng:
- `ma_tbmt` chưa tồn tại.
- Phân loại xác nhận là gói mua sắm phần cứng.
- `technical_spec_text` không rỗng và mang tính kỹ thuật.

Nếu bất kỳ điều kiện nào thất bại, bỏ qua TBMT và ghi log lý do.

## 6) Kế Hoạch Test (Bám Sát Rules)

Unit test:
- Thứ tự fallback của selector resolver và log lỗi.
- Luồng thành công/thất bại của popup handler.
- Lọc tệp đính kèm và định tuyến extension.
- Logic kích hoạt OCR fallback.
- Mapping mã lý do của classifier.
- Hành vi cổng insert và bỏ qua bản ghi trùng.

Integration test:
- Luồng Search -> Detail -> Extraction -> Classification -> Insert.
- Hành vi session khi mô phỏng blocked/captcha.

API/UI test:
- `/tbmt`: lọc, phân trang, khoảng ngày, sắp xếp.
- `/tbmt/{id}`: toàn vẹn dữ liệu.
- Hành vi bảng UI cho spec rút gọn/mở rộng và link datasheet.

Resilience test:
- Link hỏng, định dạng không hỗ trợ, lỗi extraction, lỗi classifier.
- Trường hợp không đóng được popup và hành vi bỏ qua.

## 7) Thứ Tự Thực Hiện Và Mốc

1. Pha 1 + Pha 2 (ưu tiên độ tin cậy crawler trước).
2. Pha 3 + Pha 4 (các cổng trí tuệ tài liệu).
3. Pha 5 (hoàn thiện matching và datasheet).
4. Pha 6 (tăng cứng chống phát hiện bot).
5. Pha 7 (triển khai API/UI).
6. Pha 8 (vận hành và sẵn sàng phát hành).

Quy tắc hoàn thành milestone:
- Một milestone chỉ hoàn thành khi toàn bộ nghiệm thu và test của milestone đó đều đạt.

## 8) Checklist Tuân Thủ Cuối Cùng

- [ ] Đã cấu hình chạy cron hằng ngày.
- [ ] Schema một bảng đúng như rules.
- [ ] Bỏ qua trùng theo unique `ma_tbmt`.
- [ ] Đảm bảo đúng thứ tự ưu tiên selector.
- [ ] Xử lý popup bắt buộc và có log.
- [ ] Tìm đúng tệp kỹ thuật ở trang chi tiết.
- [ ] OCR fallback cho PDF hoạt động.
- [ ] DOC/DOCX hoạt động.
- [ ] Bỏ qua gói không phải phần cứng với mã lý do.
- [ ] Bỏ qua trường hợp không có thông số kỹ thuật với mã lý do.
- [ ] Chỉ suy luận `product_type` cho phần cứng.
- [ ] `technical_spec_text` được làm sạch và lưu.
- [ ] Đã thử product match + URL datasheet chính thức.
- [ ] Không bao giờ tải file datasheet.
- [ ] Kiểm soát chống phát hiện bot đang bật.
- [ ] Block/captcha gây dừng session theo hướng bảo thủ.
- [ ] API có endpoint với phân trang/lọc.
- [ ] Web UI có lọc và phân trang phía server.
- [ ] Đã phát log đầy đủ theo yêu cầu.
- [ ] Lỗi theo từng item không làm sập toàn bộ job.
