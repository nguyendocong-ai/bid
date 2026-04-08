# Plan: Nhúng SVG trực tiếp vào proposal.docx khi build

## Context

Hiện tại pipeline dùng **PNG** để nhúng diagram vào DOCX: DrawIO XML → PNG → Pandoc → DOCX.
PNG là raster nên có thể bị mờ khi zoom hoặc in ở DPI cao. Mục tiêu là dùng **SVG (vector)** để ảnh sắc nét ở mọi zoom level và khi in.

**Vấn đề cốt lõi**: Pandoc tự động rasterize SVG thành PNG khi xuất DOCX — không thể dùng SVG trực tiếp qua Pandoc. Giải pháp là dùng **Python post-processing** (đã có sẵn trong `build_proposal.sh`) để inject SVG vào OOXML sau khi Pandoc chạy.

---

## Giải pháp được chọn: SVG Injection via OOXML Post-Processing

Pipeline mới:
```
DrawIO XML → [export] → docs/svg/*.svg  (nguồn)
                      → docs/png/*.png  (fallback cho Pandoc)
Pandoc: markdown + PNG → DOCX (như cũ)
Python post-processor: thay thế PNG trong word/media/ bằng SVG
                        + patch relationship type + content type
```

Word 2019+ hỗ trợ SVG native. Với fallback PNG, Word cũ vẫn hiển thị được.

---

## Các file cần thay đổi

1. **`export_diagrams.sh`** — thêm export SVG song song với PNG
2. **`build_proposal.sh`** — thêm bước SVG injection vào Python post-processor

---

## Chi tiết implementation

### Bước 1: Cập nhật `export_diagrams.sh`

```bash
#!/usr/bin/env bash
# Export PNG (dùng bởi Pandoc)
xvfb-run -a drawio -x -f png -o docs/png/ docs/diagrams/
# Export SVG (vector, nhúng vào DOCX)
xvfb-run -a drawio -x -f svg --embed-svg-images -o docs/svg/ docs/diagrams/
```

Tạo thêm thư mục `docs/svg/` với 7 file `.drawio.svg`.

### Bước 2: Bổ sung hàm `inject_svg_images()` vào Python post-processor trong `build_proposal.sh`

Hàm này chạy **sau** `patch_image_widths()` và `patch_table_widths()`. Nó:

1. Đọc `word/_rels/document.xml.rels` để lấy map `rId → media filename`
2. Với mỗi PNG trong `word/media/` mà có file SVG tương ứng trong `docs/svg/`:
   - Đổi tên PNG → giữ lại như fallback KHÔNG (Word dùng chính SVG)
   - Thêm SVG file mới vào `word/media/` (e.g. `image1.svg`)
   - Thêm relationship mới trong `_rels/document.xml.rels` với type SVG
   - Patch `document.xml`: trong mỗi `<w:drawing>` có `<a:blip r:embed="rIdX">`, thêm `<a:extLst>` với SVG extension trỏ tới SVG mới
3. Cập nhật `[Content_Types].xml` để thêm MIME type `image/svg+xml` cho `.svg`

**OOXML pattern cho SVG trong Word 2019+:**
```xml
<a:blip r:embed="rId10">          <!-- PNG fallback (rasterized) -->
  <a:extLst>
    <a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">
      <asvg:svgBlip xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main"
                    r:embed="rId11"/>   <!-- SVG reference -->
    </a:ext>
  </a:extLst>
</a:blip>
```

**Mapping PNG → SVG**: Dựa trên tên file. Ví dụ:
- `word/media/image1.png` (từ `arch_overview.drawio.png`) → `docs/svg/arch_overview.drawio.svg`
- Dùng tên gốc được lưu trong `word/media/` (Pandoc đặt tên theo hash hoặc sequential)
- Cần track trong `_rels` file: `Target="../media/image1.png"` → xác định file gốc

**Fallback handling**: Giữ lại PNG trong `word/media/` làm fallback cho Word cũ. Word 2019+ sẽ tự dùng SVG từ `<asvg:svgBlip>`.

### Bước 3: Thêm content type cho SVG

Trong `[Content_Types].xml`, thêm nếu chưa có:
```xml
<Default Extension="svg" ContentType="image/svg+xml"/>
```

---

## Thứ tự thay đổi trong `patch_doc()`

```python
def patch_doc(xml, zin, zout_extra_files):
    xml = patch_table_widths(xml)
    xml, img_count = patch_image_widths(xml)
    xml = patch_bookmarks(xml)
    xml, svg_count = inject_svg_images(xml, zin, zout_extra_files)  # MỚI
    ...
```

Cần thay đổi cấu trúc main loop để `inject_svg_images` có thể thêm file vào DOCX ZIP trong lần đọc/ghi duy nhất.

---

## Điều kiện tiên quyết

- Phải chạy `export_diagrams.sh` trước khi `build_proposal.sh` (đã đúng thứ tự)
- DrawIO CLI cần hỗ trợ flag `--embed-svg-images` (kiểm tra với `drawio --help`)
- Thư mục `docs/svg/` phải tồn tại với các file `.drawio.svg`

---

## Cách kiểm tra

1. Chạy `./export_diagrams.sh` → kiểm tra `docs/svg/` có 7 file `.svg`
2. Chạy `./build_proposal.sh` → kiểm tra output stats:
   - `→ N svg(s) injected` in ra trong post-processor
3. Mở `proposal.docx` bằng LibreOffice/Word → zoom 400% → diagram phải sắc nét (không pixelated)
4. Unzip `proposal.docx` và kiểm tra:
   - `word/media/` chứa cả `.png` và `.svg` files
   - `word/_rels/document.xml.rels` có entries với type `...SVG/main`
   - `[Content_Types].xml` có `Extension="svg"`
5. Thử mở trên Word cũ (2016/2019) → vẫn hiển thị (dùng PNG fallback)
