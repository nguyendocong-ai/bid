# Thiết kế luồng upload yêu cầu kỹ thuật

## Mục tiêu

Người dùng upload một file yêu cầu kỹ thuật. Hệ thống trích xuất nội dung, chuyển nó thành một schema yêu cầu có cấu trúc, rồi chỉ trả về những thiết bị thật sự thỏa yêu cầu đó.

Quy tắc cốt lõi là:

- Kết quả từ vector search chỉ là ứng viên.
- Một thiết bị chỉ được xem là phù hợp nếu nó vượt qua các ràng buộc cứng.
- Các ưu tiên mềm chỉ dùng để xếp hạng, không được phép ghi đè một ràng buộc cứng bị fail.

## Luồng end-to-end

```text
Upload file
  -> trích xuất text/bảng/OCR
  -> chia đoạn tài liệu
  -> ghép schema yêu cầu
  -> chuẩn hóa + phát hiện mâu thuẫn
  -> truy xuất ứng viên
  -> đối chiếu ràng buộc cứng
  -> xếp hạng mềm
  -> tạo evidence
  -> trả response
```

## Kiểu đầu vào

- PDF
- DOCX
- XLSX
- TXT
- HTML
- Ảnh scan có OCR

File có thể chứa:

- mô tả chung
- bảng thông số
- yêu cầu bắt buộc
- điều kiện loại trừ
- số lượng
- thương hiệu hoặc tính năng ưu tiên

## Schema yêu cầu

Schema là hợp đồng đọc được bởi máy giữa tài liệu upload và bộ matcher.

```json
{
  "request_id": "uuid",
  "source_file": {
    "name": "yeu_cau_ky_thuat.pdf",
    "type": "pdf"
  },
  "device_type": "monitor",
  "context": "office",
  "quantity": 10,
  "must_have": [
    {"field": "screen_size", "op": "gte", "value": 27, "unit": "inch"},
    {"field": "resolution", "op": "gte", "value": "1920x1080"},
    {"field": "duplex_printing", "op": "eq", "value": true}
  ],
  "should_have": [
    {"field": "refresh_rate", "op": "gte", "value": 75, "unit": "hz", "weight": 0.6},
    {"field": "panel_type", "op": "in", "value": ["IPS"], "weight": 0.4}
  ],
  "exclusions": [
    {"field": "panel_type", "op": "eq", "value": "TN"}
  ],
  "missing_info": [],
  "confidence": 0.92
}
```

### Ý nghĩa các trường

- `must_have`: nếu bất kỳ điều kiện nào fail thì thiết bị bị loại.
- `should_have`: chỉ ảnh hưởng đến ranking.
- `exclusions`: nếu khớp thì thiết bị bị loại.
- `missing_info`: các trường quá mơ hồ hoặc chưa đủ dữ kiện để quyết định an toàn.
- `confidence`: mức độ tự tin của parser đối với schema vừa trích xuất.

## Quy tắc matching

### Ràng buộc cứng

Đây là những yêu cầu tuyệt đối:

- loại thiết bị
- mức giá trần
- số lượng hoặc điều kiện triển khai
- ngưỡng số học
- khả năng boolean
- điều kiện loại trừ rõ ràng

Nếu một yêu cầu cứng không thể xác minh, hệ thống không được kết luận rằng thiết bị đạt yêu cầu.

### Ưu tiên mềm

Những yếu tố này chỉ dùng để chấm điểm:

- thương hiệu ưu tiên
- loại panel ưu tiên
- refresh rate cao hơn
- bộ tính năng phong phú hơn
- mức độ bao phủ evidence của datasheet tốt hơn

### Quy tắc evidence

Mỗi kết quả trả về nên giải thích:

- điều kiện nào đã pass
- trường nào tìm thấy trong datasheet
- trường nào chưa xác minh được

## Các module pipeline đề xuất

### 1. `src/services/upload_extractor.py`

Trách nhiệm:

- đọc file upload
- trích text
- trích bảng
- chạy OCR khi cần
- trả về các đoạn tài liệu đã chuẩn hóa và metadata

### 2. `src/services/requirement_schema.py`

Trách nhiệm:

- định nghĩa các object schema
- chuẩn hóa đơn vị và operator
- validate cấu trúc

Các object gợi ý:

- `RequirementDocument`
- `RequirementSchema`
- `RequirementConstraint`
- `RequirementEvidence`

### 3. `src/services/requirement_parser.py`

Trách nhiệm:

- chuyển text đã trích xuất thành schema yêu cầu
- nhận diện điều khoản bắt buộc
- nhận diện điều kiện loại trừ
- phát hiện các đoạn mơ hồ
- chia tài liệu dài thành các block yêu cầu

### 4. `src/services/requirement_matcher.py`

Trách nhiệm:

- áp dụng hard filter
- chấm điểm soft preference
- sinh lý do pass/fail
- tạo evidence cho từng ứng viên
- Trang thai: da duoc implement de danh gia candidate theo `RequirementSchema`.
- Ghi chu: `missing evidence` hien duoc xem la `unknown`, khong auto-fail ngay; metric `final_recall` duoc dung de do tac dong cua matcher sau khi gan nhan relevant.
- Ghi chu: matcher hien danh gia tat ca normalized spec cung `field`, chon evidence tot nhat thay vi chi lay gia tri dau tien, va detail match tra them thong tin label/source/unit cua evidence duoc chon.
- Ghi chu: matcher hien tinh them `evidence_quality` de phan biet candidate co evidence "sach" hon; upload search dung diem nay de uu tien ranking truoc khi fallback ve vector score.

### 5. `src/use_cases/upload_requirement_search.py`

Trách nhiệm:

- điều phối toàn bộ workflow
- gọi extractor, parser, retriever, matcher
- trả response cuối cùng cho API hoặc CLI

### 6. `src/web/server.py`

Trách nhiệm:

- nhận request upload
- validate shape của request
- trả response JSON hoặc HTML

## Cách tích hợp vào codebase hiện tại

Codebase hiện tại đã có một số khối rất hữu ích:

- `src/services/retrieval_service.py` cho candidate retrieval
- `src/services/product_vector_search.py` cho hỗ trợ search/ranking
- `src/services/datasheet_structured_specs.py` cho trích xuất spec có cấu trúc
- `src/services/datasheet_normalized_specs.py` cho map feature đã chuẩn hóa
- `src/db/repository.py` cho persistence và read model
- `src/use_cases/*` cho orchestration

Luồng yêu cầu mới nên tái sử dụng những phần này thay vì viết lại.

## Mô hình lưu trữ

Với MVP, có thể lưu tối thiểu. Nếu cần audit trail thì nên có các bảng sau:

- `uploaded_requirements`
  - metadata file
  - thời điểm upload
  - trạng thái parser
- `requirement_documents`
  - text đã trích xuất
  - metadata page/chunk/table
- `requirement_items`
  - các constraint đã parse
  - field, operator, value, unit
- `requirement_matches`
  - dòng thiết bị
  - kết quả pass/fail
  - score
  - payload evidence

Trang thai:

- da persist audit snapshot cho `requirement_search` vao DB, gom request run, requirement blocks va candidate pass/fail.
- `src/services/requirement_parser.py` hien xem technical spec trich xuat duoc la `must_have` theo mac dinh; `should_have` chi dung cho truong hop uu tien thuong hieu/nha san xuat rat ro, con `exclusions` chi bat khi co cau loai tru minh bach.
- Huong nay phu hop hon voi domain hien tai: ho so ky thuat chu yeu la tap yeu cau can dat, khong phai danh sach soft preference.
- Da co bang audit cho parser feedback labels, cho phep gan expected classification theo tung constraint de do `precision` tong quan va `precision theo field`.

Vi du file JSON de gan parser labels:

```json
{
  "request_id": "req-parser-001",
  "block_index": 1,
  "labels": [
    {"constraint_index": 1, "expected_classification": "must_have"},
    {"constraint_index": 2, "expected_classification": "must_have"},
    {"constraint_index": 3, "expected_classification": "exclusions", "note": "Khong duoc chap nhan"}
  ]
}
```

CLI hien co:

```bash
python -m src.main --apply-requirement-parser-labels --parser-labels-input ./tmp/parser_labels.json
python -m src.main --report-requirement-parser-metrics --requirement-request-id req-parser-001
```

Web/API hien co:

```text
POST /requirement/parser-labels
GET  /requirement/parser-metrics?request_id=req-parser-001
GET  /requirement/parser-metrics/ui?request_id=req-parser-001
```

## Dạng response

```json
{
  "request": {
    "request_id": "uuid",
    "device_type": "monitor",
    "confidence": 0.92,
    "missing_info": []
  },
  "summary": {
    "candidates_retrieved": 120,
    "hard_passed": 18,
    "returned": 10
  },
  "matches": [
    {
      "device_index": 123,
      "product_name": "Example Monitor",
      "matched": true,
      "score": 0.87,
      "passed": [
        "screen_size >= 27 inch",
        "resolution >= 1920x1080"
      ],
      "failed": [],
      "evidence": [
        {
          "field": "screen_size",
          "value": "27 inch",
          "source": "datasheet"
        }
      ]
    }
  ]
}
```

## Chiến lược làm rõ

Nếu file upload thiếu thông tin quan trọng, hệ thống không nên đoán.

Ví dụ:

- không có loại thiết bị
- có các ngưỡng mâu thuẫn trong cùng một tài liệu
- đơn vị không thể chuẩn hóa an toàn

Trong những trường hợp đó, hệ thống nên trả về:

- schema đã parse
- các trường còn thiếu
- một câu hỏi làm rõ ngắn gọn

## Chỉ số đánh giá

Để biết hệ thống có hoạt động tốt hay không, nên đo:

- tỷ lệ vi phạm ràng buộc cứng
- top-k recall
- tỷ lệ chấp nhận câu trả lời
- độ chính xác của câu hỏi làm rõ
- mức độ bao phủ evidence

Chỉ số quan trọng nhất là tỷ lệ vi phạm ràng buộc cứng. Nếu chỉ số này cao, hệ thống chưa đủ an toàn để dùng production.

## Kế hoạch triển khai

1. Hỗ trợ trước cho PDF, DOCX, TXT.
2. Định nghĩa schema yêu cầu tối thiểu.
3. Implement hard constraint matching cho các field phổ biến nhất.
4. Thêm evidence và lý do loại.
5. Bổ sung OCR và hỗ trợ tài liệu nặng bảng.
6. Thêm storage cho audit và phân tích.

## Nguyên tắc thiết kế

Vector search nên chỉ là công cụ truy xuất ứng viên, không phải nơi quyết định cuối cùng.

Quyết định cuối cùng phải đến từ việc đối chiếu ràng buộc có cấu trúc với requirement schema.
