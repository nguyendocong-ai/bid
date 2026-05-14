# Kế Hoạch Thêm Tính Năng Sửa Thông Số Trong Datasheet

Mục tiêu:
- Cho phép sửa, thêm, xóa các thông số đã parse từ datasheet theo từng `datasheet_url`.
- Giá trị đã sửa phải được dùng lại trong UI, evidence/matching và các lần truy xuất sau.
- Nút `Sửa thông số` chỉ hiển thị với datasheet của Dahua.
- Khi bấm `Sửa thông số`, hệ thống tự tạo bản sửa nháp trước; người dùng kiểm tra và bấm `Lưu`.
- Sau khi lưu, hệ thống tự xuất PDF datasheet đã sửa và lưu cả file PDF đó vào DB.
- File PDF xuất ra chỉ thay đổi nội dung thông số được sửa; không chèn watermark, không chèn text giải thích, không đổi layout/trình bày nếu có thể patch trực tiếp trên PDF gốc.
- Tên file PDF xuất ra bắt buộc dùng cơ chế đổi tên: sửa 1-2 ký tự cuối của basename và thêm 1 ký tự trong bảng chữ cái, không dùng hậu tố `_edited`.

Nguyên tắc bắt buộc:
- Không ghi đè datasheet gốc, raw text gốc hoặc cache gốc.
- Không ghi đè trực tiếp `datasheet_normalized_specs.specs_json` bằng dữ liệu manual, vì bảng này là dữ liệu sinh từ pipeline/backfill.
- Manual edit phải nằm ở lớp override riêng và được merge khi đọc.
- Hệ thống phải lưu audit/provenance trong DB: URL gốc, normalized URL, hash/nguồn file gốc nếu có, nội dung field đã sửa, thời điểm sửa, revision.
- File PDF có thể không có dấu hiệu hiển thị trên trang PDF, nhưng trong hệ thống vẫn phải được gắn là bản sinh ra từ thao tác sửa, không phải datasheet gốc của nhà sản xuất.
- Không patch PDF nếu không xác định được vị trí text cũ một cách duy nhất và an toàn.

## 1. Phạm Vi MVP

MVP sẽ hỗ trợ:
- Sửa giá trị các field normalized specs hiện có.
- Thêm field mới nếu datasheet chưa có field đó.
- Ẩn/xóa field generated bằng tombstone override.
- Lưu revision cho từng lần sửa.
- Lưu lịch sử append-only để truy vết mọi lần sửa, kể cả khi cùng một field được sửa nhiều lần.
- Xem lại effective specs sau khi merge generated specs + overrides.
- Chỉ bật nút sửa với datasheet được xác định là Dahua từ metadata, URL, supplier hoặc product name.
- Khi bấm `Sửa thông số`, tự chạy auto-draft để điền sẵn thay đổi vào editor, nhưng chưa ghi DB cho tới khi bấm `Lưu`.
- Khi bấm `Lưu`, ghi override, xuất PDF và lưu full PDF bytes vào DB trong cùng luồng thao tác.
- Xuất PDF mới cho datasheet gốc là PDF và chỉ patch khi xác định được text anchor/toạ độ an toàn.

Ngoài phạm vi MVP:
- Auth/phân quyền đầy đủ. MVP dùng feature flag + local/admin guard hoặc env token.
- Patch PDF scan/image-only bằng OCR edit.
- Re-layout toàn bộ PDF nếu giá trị mới dài hơn vùng text cũ.
- Re-embed vector index tự động sau mỗi lần sửa. Có thể làm follow-up.
- LLM auto-edit. MVP chỉ dùng rule deterministic/registry rõ ràng.

## 2. Feature Flags Và Guard

Biến môi trường đề xuất:

```env
TBMT_DATASHEET_SPEC_EDITING_ENABLED=false
TBMT_DATASHEET_PDF_EXPORT_ENABLED=false
TBMT_DATASHEET_EDIT_TOKEN=
TBMT_DATASHEET_PDF_EXPORT_DIR=./tmp/datasheet_pdf_exports
TBMT_DATASHEET_PDF_EXPORT_STORE_FILE=true
TBMT_DATASHEET_PDF_EXPORT_MAX_BYTES=26214400
TBMT_DATASHEET_AUTO_DRAFT_MIN_CONFIDENCE=0.90
```

Yêu cầu:
- Mặc định tắt `TBMT_DATASHEET_SPEC_EDITING_ENABLED` và `TBMT_DATASHEET_PDF_EXPORT_ENABLED`.
- Các endpoint ghi (`PATCH`, `POST auto-draft`, `POST export-pdf`) chỉ hoạt động khi feature flag tương ứng bật.
- Nếu `TBMT_DATASHEET_EDIT_TOKEN` có giá trị, request ghi và request tải PDF đã xuất phải gửi header `X-TBMT-Edit-Token`.
- Nếu token không đúng, trả `403`.
- Nếu feature flag tắt, trả `404` hoặc `403` nhất quán; MVP ưu tiên `404` để không lộ endpoint.
- `GET /datasheet/specs` có thể cho đọc không token, nhưng trường `can_edit` phải là `false` nếu feature flag tắt hoặc token thiếu.

## 3. Data Model

### `datasheet_spec_overrides`

Bảng current-state cho effective specs. Mỗi `(normalized_url, field_name)` giữ trạng thái mới nhất.

- `id`
- `normalized_url`
- `datasheet_url`
- `field_name`
- `display_label`
- `value`
- `normalized_value`
- `unit`
- `value_kind`
- `comparator`
- `source_label`
- `source_text`
- `old_value`
- `old_normalized_value`
- `note`
- `is_deleted`
- `revision`
- `source_kind` (`manual`, `auto_draft`)
- `confidence`
- `page_number`
- `text_anchor`
- `rects_json`
- `created_at`
- `updated_at`

Unique/index:
- unique `(normalized_url, field_name)`
- index `normalized_url`
- index `(normalized_url, revision)`

Ghi chú:
- `page_number`, `text_anchor`, `rects_json`, `old_value` phục vụ patch PDF an toàn.
- Nếu không có anchor/toạ độ đủ tin cậy thì vẫn có thể lưu override, nhưng không được export PDF trong cùng luồng.

### `datasheet_spec_override_events`

Bảng append-only cho audit/provenance. Không update/delete row ở bảng này.

- `id`
- `normalized_url`
- `datasheet_url`
- `field_name`
- `action` (`upsert`, `delete`)
- `revision`
- `previous_payload_json`
- `new_payload_json`
- `source_kind`
- `confidence`
- `actor`
- `request_id`
- `created_at`

Index:
- index `(normalized_url, revision)`
- index `(normalized_url, field_name)`
- index `request_id`

Ghi chú:
- `datasheet_spec_overrides` là snapshot hiện tại.
- `datasheet_spec_override_events` là lịch sử để trả lời "field này đã bị sửa mấy lần, sửa từ gì sang gì".

### `datasheet_pdf_exports`

Bảng lưu PDF đã xuất và metadata tải lại.

- `id`
- `normalized_url`
- `datasheet_url`
- `source_pdf_url`
- `source_pdf_hash`
- `override_revision`
- `exported_file_name`
- `exported_file_path`
- `pdf_bytes` (`LargeBinary`)
- `pdf_size_bytes`
- `pdf_mime_type`
- `patch_manifest_json`
- `filename_mutation_strategy`
- `created_at`

Index:
- index `normalized_url`
- index `(normalized_url, override_revision)`

Ghi chú:
- `datasheet_pdf_exports` không thay thế cache gốc.
- `pdf_bytes` lưu toàn bộ nội dung PDF đã xuất để có thể lấy lại trực tiếp từ DB.
- `exported_file_path` chỉ là bản tiện truy cập trên filesystem.
- `list_datasheet_pdf_exports()` không được load `pdf_bytes`; chỉ `get_datasheet_pdf_export(export_id)` mới load blob.
- Nếu PDF lớn hơn `TBMT_DATASHEET_PDF_EXPORT_MAX_BYTES`, không lưu DB và trả lỗi `PDF_EXPORT_TOO_LARGE`.
- Nếu PDF gốc không lấy được hoặc không patch được, không tạo file giả lập layout.

## 4. Repository

File liên quan:
- `src/db/models.py`
- `src/db/session.py`
- `src/db/repository.py`

Cần thêm DTO:
- `DatasheetSpecOverrideInsertData`
- `DatasheetSpecOverrideRecord`
- `DatasheetSpecOverrideEventInsertData`
- `DatasheetSpecOverrideEventRecord`
- `DatasheetPdfExportInsertData`
- `DatasheetPdfExportRecord`
- `DatasheetPdfExportBlobRecord`

Cần thêm method:
- `get_datasheet_spec_override_map(urls: list[str])`
- `upsert_datasheet_spec_overrides(items, commit=True)`
- `replace_datasheet_spec_overrides_for_revision(...)` nếu muốn ghi nhiều field trong một transaction.
- `insert_datasheet_spec_override_events(items, commit=True)`
- `list_datasheet_spec_override_events(datasheet_url)`
- `delete_datasheet_spec_override(datasheet_url, field_name, commit=True)` hoặc tombstone bằng `is_deleted=True`
- `get_effective_datasheet_normalized_spec_map(urls)` nếu không muốn sửa contract cũ
- `get_generated_datasheet_normalized_spec_map(urls)`
- `insert_datasheet_pdf_export(item, commit=True)`
- `list_datasheet_pdf_exports(datasheet_url)` không load `pdf_bytes`
- `get_datasheet_pdf_export(export_id)` có load `pdf_bytes`
- `get_latest_datasheet_pdf_export(datasheet_url)`
- `get_next_datasheet_spec_revision(datasheet_url)`

Merge rule:
1. Đọc generated specs từ `datasheet_normalized_specs`.
2. Đọc overrides theo `normalized_url`.
3. Nếu override `is_deleted=True`, loại field generated cùng `field_name`.
4. Nếu override có value, field override thắng field generated.
5. Nếu override là field mới, append vào danh sách effective specs.

Để giảm refactor, có thể sửa `get_datasheet_normalized_spec_map()` để trả effective specs luôn, và thêm method riêng `get_generated_datasheet_normalized_spec_map()` khi cần debug.

## 5. Nhận Diện Dahua

Tạo helper/service riêng, ví dụ:
- `src/services/dahua_datasheet_detection.py`

Input:
- `datasheet_url`
- metadata từ `datasheet_metadata`
- `product_name`
- `supplier`
- `datasheet_spec_text`
- optional raw text preview

Rule:
- Ưu tiên metadata `supplier == "Dahua"` hoặc normalized supplier chứa `dahua`.
- Nếu metadata thiếu, kiểm tra `datasheet_url` có domain/path chứa `dahua`, `dahuasecurity`, hoặc domain chính thức Dahua.
- Nếu URL không đủ rõ, kiểm tra `product_name`, `source_label`, `datasheet_spec_text` có token Dahua rõ ràng.
- Không nhận diện Dahua nếu chỉ match mơ hồ, ví dụ tên file ngẫu nhiên có chuỗi gần giống.

Output:
- `is_dahua_datasheet: bool`
- `confidence: float`
- `signals: list[str]`

MVP chỉ render nút `Sửa thông số` khi `is_dahua_datasheet=true` và `confidence >= 0.80`.

## 6. Auto-Draft Cho Dahua

Thêm service:
- `src/services/dahua_datasheet_auto_draft.py`

Endpoint auto-draft chỉ tạo bản nháp, không ghi DB.

Field registry MVP cho Dahua camera:
- `resolution`
- `sensor_format`
- `video_compression`
- `frame_rate_fps`
- `focal_length_mm`
- `ir_range_m`
- `wdr_support`
- `protection_rating`
- `poe_support`
- `audio_function`
- `storage_capacity_gb`

Rule auto-apply:
- Chỉ apply field có confidence >= `TBMT_DATASHEET_AUTO_DRAFT_MIN_CONFIDENCE` (mặc định `0.90`).
- Rule deterministic được phép auto-apply:
  - chuẩn hóa resolution, ví dụ `2688 × 1520` -> `2688 x 1520`
  - chuẩn hóa `MP`, `fps`, `mm`, `m`, `lux`, `dB`
  - chuẩn hóa boolean từ `Yes/No`, `Support`, `Built-in`, `PoE`
  - chuẩn hóa protection rating như `IP67`, `IK10`
  - chuẩn hóa video compression như `H.265, H.264`
- Field confidence từ `0.75` đến dưới ngưỡng auto-apply trả trong `warnings`, không đưa vào `proposed_changes`.
- Field dưới `0.75` bỏ qua.
- Không dùng LLM trong MVP.

Response của auto-draft phải có:
- `proposed_changes`
- `delete_fields`
- `effective_draft`
- `confidence`
- `warnings`
- `patch_candidates` gồm `field_name`, `old_value`, `new_value`, `page_number`, `text_anchor`, `rects_json`, `is_unique_match`

## 7. API

File liên quan:
- `src/web/server.py`

### `GET /datasheet/specs?url=...`

Trả về:
- `datasheet_url`
- `normalized_url`
- `generated_specs`
- `overrides`
- `override_events`
- `effective_specs`
- `latest_revision`
- `pdf_exports`
- `is_dahua_datasheet`
- `dahua_detection`
- `can_edit`

### `POST /datasheet/specs/auto-draft`

Input JSON:

```json
{
  "datasheet_url": "https://example.com/dahua-file.pdf"
}
```

Response:
- `datasheet_url`
- `normalized_url`
- `generated_specs`
- `proposed_changes`
- `delete_fields`
- `effective_draft`
- `confidence`
- `warnings`
- `patch_candidates`
- `is_dahua_datasheet`

Hành vi:
- Chỉ tạo bản nháp, không ghi DB.
- Chỉ cho phép chạy nếu feature flag bật và datasheet được nhận diện là Dahua.
- Nếu token được cấu hình, request phải có `X-TBMT-Edit-Token`.

### `PATCH /datasheet/specs`

Input JSON:

```json
{
  "datasheet_url": "https://example.com/file.pdf",
  "auto_export_pdf": true,
  "changes": [
    {
      "field_name": "resolution",
      "display_label": "Resolution",
      "value": "3840 x 2160",
      "normalized_value": "3840 x 2160",
      "value_kind": "enum",
      "comparator": "exact",
      "unit": null,
      "old_value": "3840×2160",
      "source_label": "Display resolution",
      "note": "manual correction",
      "page_number": 2,
      "text_anchor": "Display resolution",
      "rects_json": "[[120.0, 340.0, 220.0, 352.0]]"
    }
  ],
  "delete_fields": ["old_field_name"]
}
```

Response:
- effective specs sau khi merge
- revision mới
- `pdf_export` nếu `auto_export_pdf=true`

Validate:
- `datasheet_url` phải normalize được.
- Chỉ cho phép ghi nếu feature flag bật, token hợp lệ nếu cần, và datasheet được nhận diện là Dahua.
- `field_name` không rỗng và chỉ gồm lowercase letters, digits, `_`.
- Giới hạn số changes mỗi request.
- Giới hạn kích thước body.
- Nếu `auto_export_pdf=true`, mọi field cần patch PDF phải có `old_value` và patch candidate an toàn.

### `POST /datasheet/specs/export-pdf`

Input JSON:

```json
{
  "datasheet_url": "https://example.com/file.pdf",
  "revision": 3
}
```

Response:
- `exported_file_name`
- `exported_file_path`
- `export_id`
- `pdf_size_bytes`
- `override_revision`
- `source_pdf_hash`

Điều kiện:
- Chỉ export nếu feature flag bật, token hợp lệ nếu cần, và datasheet được nhận diện là Dahua.
- Chỉ export khi có PDF gốc hoặc source PDF có thể tải/lấy lại.
- Chỉ export khi engine patch tìm được vị trí text cần thay duy nhất.
- Nếu không patch được mà không đổi layout, trả lỗi rõ ràng thay vì tạo PDF render lại.
- File PDF đã xuất phải được lưu trong DB (`pdf_bytes`) và có thể lưu thêm trên filesystem nếu cấu hình bật.

### `GET /datasheet/specs/export-pdf?id=...`

Trả về nội dung PDF đã lưu trong DB theo `export_id`.

Response headers bắt buộc:
- `Content-Type: application/pdf`
- `Content-Disposition: attachment; filename="<exported_file_name>"`
- `Content-Length: <pdf_size_bytes>` nếu biết được kích thước.

Endpoint này là cách tải chính của người dùng vì đọc trực tiếp từ `datasheet_pdf_exports.pdf_bytes`.

### `GET /datasheet/specs/exports?url=...`

Trả về danh sách PDF đã xuất cho URL đó, không trả `pdf_bytes`.

## 8. Transaction Cho `Lưu` + Export PDF

MVP dùng chiến lược generate-before-commit để tránh trạng thái "đã sửa nhưng chưa có PDF".

Luồng bắt buộc khi `PATCH /datasheet/specs` có `auto_export_pdf=true`:
1. Validate feature flag, token, Dahua, payload.
2. Tính revision mới nhưng chưa commit.
3. Build effective specs tạm thời từ generated specs + payload changes.
4. Tải/đọc source PDF và generate PDF bytes trong memory.
5. Nếu generate PDF lỗi, trả lỗi và không ghi override.
6. Nếu PDF bytes vượt `TBMT_DATASHEET_PDF_EXPORT_MAX_BYTES`, trả lỗi và không ghi override.
7. Mở DB transaction.
8. Upsert `datasheet_spec_overrides`.
9. Insert `datasheet_spec_override_events`.
10. Insert `datasheet_pdf_exports` gồm `pdf_bytes` và `patch_manifest_json`.
11. Commit DB transaction.
12. Sau commit, nếu `TBMT_DATASHEET_PDF_EXPORT_STORE_FILE=true`, ghi bản cache ra filesystem. Nếu filesystem write lỗi, log warning nhưng không rollback DB.

Nếu `auto_export_pdf=false`:
- Có thể ghi override mà không export PDF, nhưng UI MVP mặc định luôn gửi `auto_export_pdf=true`.
- API response phải nói rõ `pdf_export=null`.

## 9. UI

File liên quan:
- `src/web/static/index.html`

Thêm:
- Nút sửa thông số ở mỗi datasheet entry có URL và được nhận diện là Dahua.
- Modal/panel editor cho datasheet specs.
- Bảng fields:
  - field name
  - label
  - value
  - normalized value
  - unit
  - comparator
  - source: generated/manual/deleted
  - confidence/warning nếu đến từ auto-draft
- Nút:
  - thêm field
  - đánh dấu xóa field
  - lưu thay đổi
  - xuất PDF
  - xem các PDF đã xuất

Hành vi:
- Khi bấm `Sửa thông số`, UI gọi `POST /datasheet/specs/auto-draft`, rồi mở editor với `effective_draft` đã được tự điền.
- Nếu datasheet không phải Dahua, không render nút `Sửa thông số`.
- Sau khi lưu, UI gửi `PATCH /datasheet/specs` với `auto_export_pdf=true`, rồi refetch `GET /datasheet/specs`.
- Reload lại row hiện tại để UI hiện effective specs mới.
- Khi lưu/export PDF thành công, hiện link/path file đã tạo và `export_id` để tải lại PDF từ DB.
- Ngay sau khi lưu thành công, UI phải hiện nút/link `Tải PDF mới` trỏ tới `GET /datasheet/specs/export-pdf?id=<export_id>`.
- Trong editor hoặc datasheet entry, UI phải có mục `Các PDF đã xuất` lấy dữ liệu từ `GET /datasheet/specs/exports?url=...` và render link tải cho từng `export_id`.

## 10. Xuất PDF Sau Khi Sửa

Thêm service mới:
- `src/services/datasheet_pdf_export.py`

Thư viện để xuất PDF:
- Ưu tiên `PyMuPDF` (`fitz`) để patch PDF gốc tại tọa độ text cũ.
- Có thể cần `pypdf` chỉ để đọc metadata/hash, không dùng để render lại layout.

Flow:
1. Nhận `datasheet_url`, revision và changes/effective specs.
2. Normalize URL.
3. Tìm source PDF:
   - URL gốc nếu là `.pdf`.
   - cache download nếu đã lưu file.
   - tải lại PDF nếu cần.
4. Tính hash PDF gốc.
5. Với từng field cần patch, tìm `old_value` theo `text_anchor`, `page_number`, `rects_json`.
6. Chỉ patch nếu match duy nhất hoặc `rects_json` đã xác định rõ vùng patch.
7. Nếu cùng `old_value` xuất hiện nhiều lần mà không có rect rõ ràng, trả lỗi `PDF_PATCH_AMBIGUOUS_ANCHOR`.
8. Patch đúng vùng text cũ bằng redaction + insert text mới.
9. Nếu value mới dài hơn vùng cũ và có nguy cơ vỡ layout, trả lỗi `PDF_PATCH_LAYOUT_RISK`.
10. Tạo tên file theo rule bắt buộc.
11. Trả về PDF bytes + `patch_manifest_json`.

Patch manifest:
- `field_name`
- `old_value`
- `new_value`
- `page_number`
- `text_anchor`
- `rects`
- `patch_status`

Tên file:
- Không dùng `_edited`.
- Không thêm hậu tố minh bạch vào filename.
- Bắt buộc sửa 1-2 ký tự cuối của basename và thêm 1 chữ cái `[A-Z]`.
- Giữ extension `.pdf`.
- Đảm bảo không trùng với file đã tồn tại.

Ví dụ:
- Gốc: `DS-2CD1023G2-LIU.pdf`
- Có thể xuất: `DS-2CD1023G2-LIAQ.pdf`

Hàm đề xuất:
- `mutate_datasheet_pdf_filename(original_name: str, revision: int, existing_names: set[str]) -> str`

Quy tắc filename chi tiết:
1. Tách basename và extension.
2. Nếu basename dài >= 2: thay 1 hoặc 2 ký tự cuối bằng chữ cái deterministic theo revision.
3. Thêm 1 ký tự alphabet deterministic ngay trước `.pdf`.
4. Nếu trùng, tăng revision/letter tiếp theo.
5. Luôn trả về `.pdf`.

## 11. Ảnh Hưởng Đến Matching/Retrieval

Ngay trong MVP:
- UI và requirement matching dùng effective normalized specs sau khi merge override.
- Datasheet evidence text nên render từ effective specs trước, rồi fallback về structured/raw như hiện tại.
- Auto-draft chỉ áp dụng cho Dahua datasheet, không chạy cho supplier khác.

Follow-up:
- Nếu muốn edit ảnh hưởng tới first-stage vector retrieval, thêm job reindex:
  - cập nhật `product_vector_index.content`
  - tính lại embedding
  - chỉ reindex row có `normalized_url` bị sửa

## 12. Test

Thêm/sửa test:
- `tests/test_repository.py`
  - upsert override
  - override thắng generated
  - tombstone ẩn field generated
  - thêm field manual mới
  - lưu/list PDF export không load `pdf_bytes`
  - PDF export lưu và đọc lại được `pdf_bytes`
  - override events là append-only khi sửa cùng field nhiều lần
- `tests/test_web_server_utils.py`
  - `GET /datasheet/specs`
  - `POST /datasheet/specs/auto-draft` chỉ chạy với Dahua
  - token sai trả `403` cho endpoint ghi
  - feature flag tắt thì endpoint ghi không hoạt động
  - `PATCH /datasheet/specs`
  - `PATCH /datasheet/specs` với `auto_export_pdf=true` lưu PDF vào DB
  - export lỗi thì không ghi override
  - validate URL/field
  - `POST /datasheet/specs/export-pdf` khi service mock thành công
  - `GET /datasheet/specs/export-pdf?id=...` trả đúng PDF bytes và header download
  - `GET /datasheet/specs/exports?url=...` trả danh sách export không gồm `pdf_bytes`
  - export fail khi PDF source không patch được
- Test UI/render helper:
  - nút `Sửa thông số` hiện với Dahua
  - nút `Sửa thông số` không hiện với datasheet không phải Dahua
  - sau khi lưu thành công, UI hiện link `Tải PDF mới`
  - danh sách `Các PDF đã xuất` render link tải theo `export_id`
- Test service PDF:
  - filename mutation không dùng `_edited`
  - filename mutation đổi 1-2 ký tự cuối và thêm 1 chữ cái
  - filename mutation tránh trùng
  - patch PDF chỉ thay giá trị target
  - ambiguous anchor trả `PDF_PATCH_AMBIGUOUS_ANCHOR`
  - layout risk trả `PDF_PATCH_LAYOUT_RISK`
  - PDF vượt max bytes trả `PDF_EXPORT_TOO_LARGE`
- Test auto-draft service:
  - tự sửa nháp các field confidence cao
  - không ghi DB khi chỉ auto-draft
  - trả warning cho field confidence thấp
  - không dùng LLM trong MVP

Lệnh test tối thiểu:

```bash
pytest tests/test_repository.py tests/test_web_server_utils.py
```

Nếu thêm service PDF:

```bash
pytest tests/test_datasheet_pdf_export.py
```

Nếu thêm auto-draft service:

```bash
pytest tests/test_dahua_datasheet_auto_draft.py
```

## 13. Thứ Tự Triển Khai Để AI Code

1. Thêm settings/feature flags/token guard.
2. Thêm model + init schema cho override, override events và PDF export.
3. Thêm repository DTO/method + test repository.
4. Sửa read path để merge effective normalized specs.
5. Thêm helper/service nhận diện Dahua datasheet + test.
6. Thêm auto-draft service cho Dahua + test.
7. Thêm API `GET/PATCH /datasheet/specs` và `POST /datasheet/specs/auto-draft` + test.
8. Thêm UI editor specs, nút chỉ hiện cho Dahua, và gọi auto-draft khi bấm `Sửa thông số`.
9. Thêm service mutate filename + PDF export skeleton + test filename.
10. Thêm patch PDF bằng PyMuPDF + test PDF nhỏ, gồm ambiguous/layout-risk cases.
11. Thêm API export PDF, lưu full PDF bytes vào DB, và gắn `auto_export_pdf=true` sau khi lưu.
12. Chạy full test liên quan.
13. Nếu cần, thêm job reindex vector sau khi edit.

## 14. Acceptance Criteria

- Feature flag mặc định tắt; endpoint ghi không hoạt động khi chưa bật.
- Token sai bị từ chối nếu `TBMT_DATASHEET_EDIT_TOKEN` được cấu hình.
- Sửa field `resolution` của một datasheet, reload UI vẫn thấy giá trị mới.
- Nút `Sửa thông số` chỉ hiện với datasheet Dahua, không hiện với datasheet supplier khác.
- Bấm `Sửa thông số` trên datasheet Dahua tự tạo draft thay đổi trong editor, chưa ghi DB trước khi bấm `Lưu`.
- Auto-draft chỉ auto-apply field confidence cao và trả warning cho field thấp hơn ngưỡng.
- Matching/evidence dùng giá trị đã sửa trong effective normalized specs.
- Xóa field generated bằng tombstone thì field đó không còn hiện trong effective specs.
- Backfill normalized specs không làm mất manual override.
- Sửa cùng một field nhiều lần vẫn truy vết được từng lần sửa trong `datasheet_spec_override_events`.
- Xuất PDF thành công khi source PDF patch được và anchor duy nhất.
- Ambiguous PDF anchor không patch, trả lỗi rõ ràng, và không ghi override nếu đang trong luồng `Lưu`.
- Sau khi bấm `Lưu`, PDF datasheet đã sửa được lưu cả trong DB dưới dạng `pdf_bytes`.
- Sau khi bấm `Lưu`, UI hiện link `Tải PDF mới` và tải được file qua `GET /datasheet/specs/export-pdf?id=<export_id>`.
- Người dùng mở lại datasheet vẫn xem được danh sách `Các PDF đã xuất` và tải lại từng file từ DB.
- File PDF xuất ra không có `_edited` trong tên.
- Tên PDF xuất ra đã đổi 1-2 ký tự cuối basename và thêm 1 chữ cái.
- PDF export không chèn watermark/text giải thích/nội dung mới ngoài các thông số được sửa.
- DB vẫn lưu provenance đầy đủ để truy vết bản PDF đã xuất từ URL gốc và revision nào.
