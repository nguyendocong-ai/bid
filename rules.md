# HỆ THỐNG CRAWLER TBMT PHẦN CỨNG

---

## 1. MỤC TIÊU

Xây dựng một hệ thống tự động:

1. Crawl website:
Hệ thống mạng đấu thầu quốc gia (Vietnam National Procurement Network)
2. Tìm kiếm hằng ngày với từ khóa: "camera"
3. Xử lý từng kết quả TBMT
4. Chỉ trích xuất thông số kỹ thuật của phần cứng hữu hình
5. Ghép với sản phẩm phần cứng thương mại
6. Lưu tên sản phẩm và URL datasheet
7. Lưu toàn bộ thông tin vào một bảng cơ sở dữ liệu duy nhất
8. Bỏ qua TBMT đã có trong cơ sở dữ liệu
9. Cung cấp Web UI để xem và lọc dữ liệu đã lưu
10. Triển khai kỹ thuật chống phát hiện để giảm rủi ro bị chặn

Hệ thống chạy tự động mỗi ngày một lần.

---

## 2. CHẾ ĐỘ THỰC THI

- Chạy tự động bằng cron job (1 lần/ngày)
- Dùng tự động hóa trình duyệt headless (ưu tiên Playwright)
- Hệ thống không được sập nếu một TBMT lỗi

---

## 3. THIẾT KẾ CƠ SỞ DỮ LIỆU

Sử dụng MỘT bảng duy nhất:

Tên bảng: `tbmt_hardware`

Các trường:

- id (khóa chính)
- ma_tbmt (string, UNIQUE, bắt buộc)
- title (text)
- product_type (string)
- technical_spec_text (long text)
- matched_product_name (string, nullable)
- datasheet_url (string, nullable)
- source_url (string)
- created_at (timestamp)

Quy tắc:

- `ma_tbmt` BẮT BUỘC phải UNIQUE
- Nếu `ma_tbmt` đã tồn tại -> bỏ qua toàn bộ TBMT

---

## 4. QUY TẮC WEB CRAWLING

### 4.1 Chiến Lược Selector (Ưu Tiên Ổn Định)

KHÔNG dựa vào class CSS dễ vỡ.

Thứ tự ưu tiên:

1. `get_by_role()`
2. `get_by_placeholder()`
3. `get_by_label()`
4. khớp theo text
5. fallback theo cấu trúc

Tránh:

- Tên class tự sinh
- XPath tuyệt đối

Nếu selector thất bại:

- Thử lại bằng chiến lược locator thay thế
- Ghi log lỗi selector

---

### 4.2 Luồng Tìm Kiếm

1. Mở trang chủ
2. Tìm ô tìm kiếm
3. Nhập từ khóa: "camera"
4. Gửi tìm kiếm
5. Chờ kết quả

Với mỗi kết quả tìm kiếm:

- Trích xuất:
    - Mã TBMT (`ma_tbmt`)
    - Tiêu đề
    - URL trang chi tiết

Trước khi xử lý:
Kiểm tra DB theo `ma_tbmt`.
Nếu tồn tại -> bỏ qua.

---

### 4.3 XỬ LÝ POPUP (BẮT BUỘC)

Khi vào trang chủ hoặc điều hướng sang trang chi tiết,
hệ thống BẮT BUỘC phải phát hiện và đóng popup/modal nếu có.

Các loại popup có thể gặp:

- Modal thông báo
- Banner thông báo
- Cookie consent
- Overlay chặn tương tác
- Popup gợi ý đăng nhập

Chiến lược phát hiện:

1. Phát hiện phần tử modal/dialog đang hiển thị
2. Phát hiện overlay chặn thao tác trên màn hình
3. Tìm nút chứa text như:
    - Đóng
    - Close
    - Tắt
    - Đồng ý
    - Xác nhận
4. Ưu tiên chọn theo role:
    - `get_by_role("dialog")`
    - `get_by_role("button", name="Đóng")`
5. Nếu popup tồn tại:
    - Click nút đóng
    - Chờ overlay biến mất
    - Xác nhận trang có thể tương tác trước khi tiếp tục

Quy tắc:

- Xử lý popup không được làm sập hệ thống
- Nếu không đóng được popup -> ghi log sự kiện và bỏ qua trang
- Luôn kiểm tra popup TRƯỚC KHI tương tác ô tìm kiếm

---

## 5. XỬ LÝ TRANG CHI TIẾT

Trong mỗi trang chi tiết TBMT:

1. Xác nhận mã TBMT
2. Tìm:
    - Hồ sơ mời thầu
    - Tài liệu đính kèm
3. Tải tệp yêu cầu kỹ thuật (nếu có)

Định dạng hỗ trợ:

- PDF
- DOC/DOCX
- XLS/XLSX
- ZIP (nếu bên trong có tài liệu)
- Các định dạng tài liệu phổ biến khác

Nếu không tìm thấy tệp kỹ thuật:
Bỏ qua TBMT

---

## 6. XỬ LÝ TỆP

Sau khi tải tệp:

1. Trích xuất nội dung văn bản

Nếu là PDF:

- Thử trích xuất text
- Nếu không trích xuất được text -> dùng OCR

Nếu là DOC/DOCX:

- Chuyển đổi sang text

Nếu là XLS/XLSX:

- Trích xuất các ô có nội dung văn bản

Đầu ra:
Văn bản thuần tiếng Việt đã làm sạch

---

## 7. PHÁT HIỆN CHỈ PHẦN CỨNG (BỘ LỌC BẮT BUỘC)

Hệ thống BẮT BUỘC chỉ xử lý thiết bị phần cứng vật lý hữu hình.

KHÔNG xử lý:

- Gói thầu chỉ phần mềm
- Dịch vụ CNTT
- Dịch vụ tư vấn
- Hợp đồng bảo trì
- Dịch vụ đào tạo
- Dịch vụ thuê bao
- Dịch vụ cloud
- Dịch vụ tích hợp hệ thống không có bóc tách phần cứng rõ ràng

---

### 7.1 Logic Phát Hiện

Sau bước trích xuất văn bản:

AI phải xác định tài liệu có chứa
thông số kỹ thuật của phần cứng hữu hình hay không.

Các chỉ dấu phần cứng hợp lệ:

- Tham số vật lý đo được (kích thước, trọng lượng, điện áp, độ phân giải, dung lượng, kích cỡ, cổng, đầu nối)
- Bảng cấu hình
- Tham chiếu model phần cứng
- Số lượng thiết bị
- Chỉ số hiệu năng kỹ thuật

Nếu tài liệu chủ yếu chứa:

- Điều khoản pháp lý
- Hướng dẫn hành chính
- Kế hoạch triển khai
- Mô tả dịch vụ
- Thông tin bản quyền/giấy phép phần mềm

Thì:
BỎ QUA TBMT

Ghi lý do:
"NON_HARDWARE_PROCUREMENT"

Nếu không phát hiện thông số kỹ thuật:
BỎ QUA TBMT

Ghi lý do:
"NO_TECHNICAL_SPECIFICATION_FOUND"

---

## 8. NHẬN DIỆN LOẠI SẢN PHẨM

Nếu tồn tại thông số kỹ thuật phần cứng:

1. AI phải suy luận `product_type`
2. Phải thuộc nhóm phần cứng hữu hình
3. Lưu vào:

`product_type` (string)

Nếu AI xác định là phần mềm/dịch vụ:
BỎ QUA TBMT

---

## 9. TRÍCH XUẤT THÔNG SỐ KỸ THUẬT

AI phải:

1. Trích xuất yêu cầu kỹ thuật phần cứng có cấu trúc
2. Loại bỏ nội dung pháp lý/hành chính
3. Giữ lại các tham số đo lường được
4. Giữ lại các chỉ số hiệu năng
5. Giữ lại số lượng nếu có

Lưu vào:
`technical_spec_text`

---

## 10. GHÉP SẢN PHẨM

Dựa trên thông số kỹ thuật đã trích xuất:

1. Thực hiện tìm kiếm cơ sở dữ liệu
2. Chọn kết quả khớp tốt nhất

Lưu:
`matched_product_name`

Nếu không tìm thấy sản phẩm phù hợp:
Để NULL

---

## 11. TRÍCH XUẤT URL DATASHEET

Lưu:
`datasheet_url`

Nếu không tìm thấy:
Để NULL

---

## 12. CHIẾN LƯỢC CHỐNG PHÁT HIỆN

Hệ thống phải giảm rủi ro bị website đích chặn.

### 12.1 Stealth Trình Duyệt

- Dùng non-headless nếu cần
- Ngẫu nhiên User-Agent
- Thiết lập viewport thực tế
- Thiết lập timezone & locale
- Ẩn chỉ dấu automation
- Tắt các cờ automation rõ ràng

### 12.2 Tương Tác Giống Người Dùng

- Delay ngẫu nhiên giữa các thao tác
- Delay ngẫu nhiên trước khi click
- Cuộn trang từ từ
- Tránh điều hướng quá nhanh
- Chờ animation popup kết thúc trước khi click

### 12.3 Kiểm Soát Request

- Giới hạn số TBMT xử lý mỗi lần chạy
- Không gửi request quá mức
- Thêm khoảng chờ ngẫu nhiên giữa các trang TBMT

### 12.4 Xử Lý Lỗi

Nếu nghi ngờ bị phát hiện (captcha / trang bị chặn):

- Dừng phiên crawl
- Ghi log sự kiện
- Không retry hung hăng

Hệ thống phải hoạt động theo hướng bảo thủ.

---

## 13. WEB UI (YÊU CẦU FRONTEND)

Hệ thống phải cung cấp giao diện web để xem và lọc dữ liệu đã lưu.

### 13.1 Tính Năng

Người dùng có thể:

- Tìm theo `ma_tbmt`
- Lọc theo `product_type`
- Tìm theo tên sản phẩm
- Lọc theo khoảng ngày
- Xem nội dung thông số kỹ thuật
- Mở URL datasheet
- Sắp xếp theo `created_at`
- Bắt buộc có phân trang

---

### 13.2 Backend API

Cung cấp REST API:

- `GET /tbmt`
    - query parameters:
        - `ma_tbmt`
        - `product_type`
        - `matched_product_name`
        - `from_date`
        - `to_date`
        - `page`
        - `page_size`
- `GET /tbmt/{id}`

Response phải hỗ trợ phân trang.

---

### 13.3 Yêu Cầu UI

- Bố cục bảng rõ ràng, dễ đọc
- Lọc phía server
- Phân trang
- Sắp xếp cơ bản
- Hiển thị spec rút gọn và có thể mở rộng
- Mở link datasheet ở tab mới

---

## 14. LOGIC INSERT

Chỉ insert vào DB nếu:

- `ma_tbmt` chưa tồn tại
- Đã xác nhận là phần cứng
- Đã trích xuất được thông số kỹ thuật

Hệ thống không được insert các bản ghi thiếu dữ liệu hoặc không liên quan.

---

## 15. XỬ LÝ LỖI

- Nếu tải file lỗi -> bỏ qua TBMT
- Nếu trích xuất text lỗi -> ghi log và bỏ qua
- Nếu phân loại lỗi -> bỏ qua
- Tiếp tục xử lý các TBMT còn lại
- Tuyệt đối không làm sập toàn bộ job hằng ngày

---

## 16. LOGGING

Ghi log:

- Thời gian bắt đầu crawl
- Tổng số TBMT tìm thấy
- Số TBMT bỏ qua (trùng)
- Số TBMT bỏ qua (không phải phần cứng)
- Số TBMT bỏ qua (không có thông số kỹ thuật)
- Số bản ghi xử lý thành công
- Lỗi
- Sự kiện phát hiện/chặn
- Sự kiện phát hiện popup
- Số lần đóng popup thất bại

---

KẾT THÚC QUY TẮC
