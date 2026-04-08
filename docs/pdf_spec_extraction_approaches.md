# Các phương pháp trích xuất thông số kỹ thuật từ PDF

> Áp dụng cho: `Chương 5.pdf` — tài liệu đấu thầu phần cứng tiếng Việt

---

## Tổng quan kiến trúc hiện tại

Hệ thống đã có sẵn một pipeline trích xuất theo chiến lược **fallback tuần tự**:

```
ProcurementTableExtractor → pdfplumber → Docling → Surya OCR → pypdf → pytesseract
```

Điểm vào chính: `src/files/extractor.py` — class `DocumentTextExtractor`.

---

## Phương pháp 1: ProcurementTableExtractor (Ưu tiên cao nhất)

**File:** `src/files/procurement_table_extractor.py`

**Phù hợp khi:** PDF có bảng đấu thầu chuẩn với cột STT / Tên hàng hóa / Yêu cầu kỹ thuật

**Cách hoạt động:**
1. Dùng `pdfplumber` để trích từng từ với tọa độ (x, y)
2. Cluster từ theo trục Y → xác định hàng
3. Phát hiện hàng tiêu đề bằng từ khóa: `"tt"`, `"ten hang hoa dich vu"`, `"yeu cau ky thuat"`
4. Map cột dữ liệu → tái tạo từng mục thiết bị kèm thông số nhiều dòng

**Khi nào dùng:**
```python
extractor = DocumentTextExtractor(
    try_procurement_table_pdf=True,
    try_pdfplumber_pdf=False,
    try_docling_pdf=False,
)
```

**Hạn chế:**
- Yêu cầu bố cục bảng đúng chuẩn — nếu bảng bị merge cell hoặc lệch cột sẽ thất bại
- Cần ít nhất `min_item_count=3` mục để tính là thành công

---

## Phương pháp 2: pdfplumber (Layout-aware)

**File:** `src/files/pdfplumber_pdf_extractor.py`

**Phù hợp khi:** PDF có văn bản thật (không phải ảnh scan), bố cục nhiều cột

**Cách hoạt động:**
- Dùng `pdfplumber` để trích text theo bố cục không gian
- Chế độ `prefer_layout=True` giữ nguyên vị trí tương đối của text trên trang

**Khi nào dùng:**
```python
extractor = DocumentTextExtractor(
    try_procurement_table_pdf=False,
    try_pdfplumber_pdf=True,
    try_docling_pdf=False,
)
```

**Hạn chế:**
- Không tái cấu trúc bảng thành dạng item/spec
- Kết quả là raw text, cần thêm bước parse

---

## Phương pháp 3: Docling (Phân tích cấu trúc nâng cao)

**File:** `src/files/docling_pdf_extractor.py`

**Phù hợp khi:** PDF phức tạp — bảng nhiều cấp, header/footer, cột lồng nhau

**Cách hoạt động:**
1. Docling phân tích layout toàn trang, nhận diện bảng, tiêu đề, danh sách
2. Xuất sang Markdown có cấu trúc (bảng dạng `|col1|col2|`)
3. `DoclingPdfExtractor` chuyển bảng Markdown → định dạng procurement text

**Khi nào dùng:**
```python
extractor = DocumentTextExtractor(
    try_docling_pdf=True,
    docling_do_table_structure=True,
    docling_do_ocr=False,           # True nếu PDF là ảnh scan
    docling_document_timeout_seconds=120,
)
```

**Hạn chế:**
- Chậm (90–120s/trang phức tạp)
- Cần cài thêm: `pip install docling`
- Tốn RAM cao

---

## Phương pháp 4: Surya OCR

**File:** `src/files/surya_pdf_extractor.py`

**Phù hợp khi:** PDF là ảnh scan, chụp màn hình, hoặc text bị encode lạ

**Cách hoạt động:**
1. Gọi CLI `surya_ocr` xử lý từng trang → lưu `results.json`
2. Parse JSON, ghép text từng trang
3. Sửa lỗi mojibake/encoding tiếng Việt

**Khi nào dùng:**
```python
extractor = DocumentTextExtractor(
    try_surya_pdf=True,
    surya_timeout_seconds=300,
)
```

**Hạn chế:**
- Cần cài: `pip install surya-ocr` + model download (~1GB)
- Chậm nếu không có GPU
- Chỉ nên dùng khi các phương pháp trên thất bại

---

## Phương pháp 5: pypdf (Fallback cơ bản)

**Phù hợp khi:** PDF đơn giản, không cần giữ cấu trúc bảng

**Cách hoạt động:**
- Trích text thô từng trang
- Chế độ `"layout"` dùng `extract_text(extraction_mode="layout")` của pypdf
- Chế độ `"auto"` chấm điểm và chọn mode tốt hơn

**Khi nào dùng:**
```python
extractor = DocumentTextExtractor(
    pdf_extraction_strategy="auto"  # hoặc "plain" / "layout"
)
```

**Hạn chế:**
- Không nhận diện cấu trúc bảng
- Text có thể bị trộn lộn nếu PDF nhiều cột

---

## Phương pháp 6: pytesseract OCR (Phương án cuối)

**File:** `src/files/ocr.py`

**Phù hợp khi:** Mọi phương án trên đều thất bại, PDF là ảnh hoàn toàn

**Khi nào dùng:**
```python
extractor = DocumentTextExtractor(enable_ocr_fallback=True)
```

**Cần cài thêm:**
```bash
# Tesseract engine
# Windows: https://github.com/UB-Mannheim/tesseract/wiki
# Sau đó:
pip install pytesseract pdf2image
```

---

## Chiến lược đề xuất cho Chương 5.pdf

### Bước 1 — Thử chiến lược tự động với toàn bộ backend

```python
from src.files.extractor import DocumentTextExtractor

extractor = DocumentTextExtractor(
    pdf_extraction_strategy="auto",
    try_procurement_table_pdf=True,
    try_pdfplumber_pdf=True,
    try_docling_pdf=True,
    docling_do_table_structure=True,
)

with open("Chương 5.pdf", "rb") as f:
    text = extractor.extract(f.read(), filename="Chương 5.pdf")

print(text[:3000])
print("\n--- Extraction details ---")
print(extractor.last_extraction_details)
```

### Bước 2 — Sau khi có text thô, dùng AI parse thông số

Pipeline đã có sẵn trong `src/ai/spec_extractor.py` (`TechnicalSpecExtractor`):

```python
from src.ai.spec_extractor import TechnicalSpecExtractor

spec_extractor = TechnicalSpecExtractor(llm_client=...)
specs = spec_extractor.extract(text)
```

### Bước 3 — Match thiết bị vào danh mục

Dùng `src/ai/device_matcher.py` (`TbmtDeviceMatcher`) để map thiết bị trích xuất được
vào catalog phần cứng trong DB.

---

## So sánh nhanh

| Phương pháp | Tốc độ | Cấu trúc bảng | PDF scan | Cần cài thêm |
|---|---|---|---|---|
| ProcurementTable | Nhanh | Tốt nhất | Không | Không |
| pdfplumber | Nhanh | Trung bình | Không | Không |
| Docling | Chậm | Rất tốt | Có (tùy chọn) | `docling` |
| Surya OCR | Rất chậm | Trung bình | Tốt nhất | `surya-ocr` |
| pypdf | Rất nhanh | Kém | Không | Không |
| pytesseract | Chậm | Kém | Tốt | `pytesseract` + Tesseract |

---

## Ghi chú về Chương 5.pdf

Nếu file là bảng đấu thầu tiêu chuẩn (cột STT / Tên / Yêu cầu KT):
→ **ProcurementTableExtractor** sẽ cho kết quả tốt nhất

Nếu file là scan từ bản cứng:
→ Dùng **Docling với `do_ocr=True`** hoặc **Surya OCR**

Nếu cần tốc độ nhanh và chấp nhận text thô:
→ **pypdf `"layout"` mode** + parse thủ công hoặc qua LLM
