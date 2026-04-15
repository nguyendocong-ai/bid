from __future__ import annotations

from docx import Document

from src.ai.classifier import HardwareClassifier
from src.files.extractor import DocumentTextExtractor
from src.files.structured_document import StructuredDocument


class _FakeLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None


def test_docx_table_text_contributes_to_metric_hits(tmp_path) -> None:
    document = Document()
    document.add_paragraph("Yeu cau ky thuat camera.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Thong so"
    table.cell(0, 1).text = "Gia tri"
    table.cell(1, 0).text = "Do phan giai"
    table.cell(1, 1).text = "4MP"

    file_path = tmp_path / "spec.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    text = extractor.extract_text(file_path)

    classifier = HardwareClassifier()
    result = classifier.classify(text)

    assert "Do phan giai" in text
    assert "4MP" in text
    assert result.metric_hits >= 1
    assert result.is_hardware is True


def test_docx_extractor_preserves_paragraph_table_order(tmp_path) -> None:
    document = Document()
    document.add_paragraph("Mo dau")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Thong so"
    table.cell(0, 1).text = "Gia tri"
    table.cell(1, 0).text = "Do sang"
    table.cell(1, 1).text = "350 nits"
    document.add_paragraph("Ket thuc")

    file_path = tmp_path / "ordered.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    text = extractor.extract_text(file_path)

    assert text.index("Mo dau") < text.index("Thong so | Gia tri") < text.index("Ket thuc")


def test_docx_extractor_converts_procurement_table_to_device_blocks(tmp_path) -> None:
    document = Document()
    document.add_paragraph("Yeu cau ky thuat")
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "TT"
    table.cell(0, 1).text = "Ten hang hoa/dich vu"
    table.cell(0, 2).text = "Yeu cau ky thuat"
    table.cell(1, 0).text = "1"
    table.cell(1, 1).text = "Camera IP"
    table.cell(1, 2).text = "Do phan giai: 4MP\nChuan bao ve: IP67"
    table.cell(2, 0).text = "2"
    table.cell(2, 1).text = "Switch PoE"
    table.cell(2, 2).text = "So cong: 8xRJ45"

    file_path = tmp_path / "procurement.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    text = extractor.extract_text(file_path)

    assert "1 Camera IP" in text
    assert "- Do phan giai: 4MP" in text
    assert "- Chuan bao ve: IP67" in text
    assert "2 Switch PoE" in text
    assert "- So cong: 8xRJ45" in text
    assert "TT | Ten hang hoa/dich vu | Yeu cau ky thuat" not in text


def test_docx_extractor_converts_ten_thiet_bi_table_to_device_blocks(tmp_path) -> None:
    document = Document()
    table = document.add_table(rows=3, cols=4)
    table.cell(0, 0).text = "STT"
    table.cell(0, 1).text = "Tên Thiết bị"
    table.cell(0, 2).text = "Thông số kỹ thuật"
    table.cell(0, 3).text = "Thông số kỹ thuật"
    table.cell(1, 0).text = "1"
    table.cell(1, 1).text = "Máy tính"
    table.cell(1, 2).text = "Máy tính"
    table.cell(1, 3).text = "CPU: Core i5\nRAM: 16 GB"
    table.cell(2, 0).text = "2"
    table.cell(2, 1).text = "Màn hình"
    table.cell(2, 2).text = "Màn hình"
    table.cell(2, 3).text = "Kích thước: 27 inch"

    file_path = tmp_path / "technical.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    text = extractor.extract_text(file_path)

    assert "1 Máy tính" in text
    assert "- CPU: Core i5" in text
    assert "- RAM: 16 GB" in text
    assert "2 Màn hình" in text
    assert "- Kích thước: 27 inch" in text


def test_docx_extractor_converts_boq_table_and_skips_service_rows(tmp_path) -> None:
    document = Document()
    table = document.add_table(rows=5, cols=4)
    table.cell(0, 0).text = "STT"
    table.cell(0, 1).text = "Nội dung"
    table.cell(0, 2).text = "ĐVT"
    table.cell(0, 3).text = "Số lượng"
    table.cell(1, 0).text = "1- Nút giao A"
    table.cell(1, 1).text = ""
    table.cell(1, 2).text = ""
    table.cell(1, 3).text = ""
    table.cell(2, 0).text = "1"
    table.cell(2, 1).text = "Camera nhận dạng biển số"
    table.cell(2, 2).text = "Cái"
    table.cell(2, 3).text = "2"
    table.cell(3, 0).text = "2"
    table.cell(3, 1).text = "Công kiểm tra và cài đặt lại hệ thống camera"
    table.cell(3, 2).text = "Gói"
    table.cell(3, 3).text = "1"
    table.cell(4, 0).text = "3"
    table.cell(4, 1).text = "Switch 8 cổng"
    table.cell(4, 2).text = "Cái"
    table.cell(4, 3).text = "1"

    file_path = tmp_path / "boq.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    text = extractor.extract_text(file_path)

    assert "1 Camera nhận dạng biển số" in text
    assert "- Vị trí lắp đặt: 1- Nút giao A" in text
    assert "2 Switch 8 cổng" in text
    assert "Công kiểm tra và cài đặt lại hệ thống camera" not in text


def test_docx_extractor_exposes_structured_document_for_docx(tmp_path) -> None:
    document = Document()
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "TT"
    table.cell(0, 1).text = "Ten hang hoa/dich vu"
    table.cell(0, 2).text = "Yeu cau ky thuat"
    table.cell(1, 0).text = "1"
    table.cell(1, 1).text = "Camera IP"
    table.cell(1, 2).text = "Do phan giai: 4MP"
    table.cell(2, 0).text = "2"
    table.cell(2, 1).text = "Switch"
    table.cell(2, 2).text = "So cong: 8xRJ45"

    file_path = tmp_path / "structured.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    structured = extractor.extract_document(file_path)

    assert isinstance(structured, StructuredDocument)
    assert structured is extractor.last_structured_document
    assert structured.archetype == "technical_spec_table"
    assert [row.label for row in structured.rows if row.row_type == "device_item"] == ["Camera IP", "Switch"]


def test_docx_extractor_detects_hang_muc_so_technical_spec_table(tmp_path) -> None:
    document = Document()
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "Hạng mục số"
    table.cell(0, 1).text = "Tên hàng hóa/dịch vụ liên quan"
    table.cell(0, 2).text = "Thông số kỹ thuật và các tiêu chuẩn"
    table.cell(1, 0).text = "1"
    table.cell(1, 1).text = "Cáp mạng"
    table.cell(1, 2).text = "Chuẩn cáp: Category 6A\nBăng thông: 500 MHz"
    table.cell(2, 0).text = "2"
    table.cell(2, 1).text = "Switch 8 cổng"
    table.cell(2, 2).text = "Số cổng: 8xRJ45"

    file_path = tmp_path / "hang-muc-so.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    structured = extractor.extract_document(file_path)
    text = extractor.extract_text(file_path)

    assert structured.archetype == "technical_spec_table"
    assert [row.label for row in structured.rows if row.row_type == "device_item"] == ["Cáp mạng", "Switch 8 cổng"]
    assert "- Chuẩn cáp: Category 6A" in text
    assert "- Số cổng: 8xRJ45" in text


def test_docx_extractor_skips_service_rows_in_hang_muc_so_technical_spec_table(tmp_path) -> None:
    document = Document()
    table = document.add_table(rows=4, cols=3)
    table.cell(0, 0).text = "Hạng mục số"
    table.cell(0, 1).text = "Tên hàng hóa/dịch vụ liên quan"
    table.cell(0, 2).text = "Thông số kỹ thuật và các tiêu chuẩn"
    table.cell(1, 0).text = "1"
    table.cell(1, 1).text = "Công kiểm tra và cài đặt lại hệ thống camera"
    table.cell(1, 2).text = "- Kiểm tra tín hiệu camera"
    table.cell(2, 0).text = "2"
    table.cell(2, 1).text = "Switch 8 cổng"
    table.cell(2, 2).text = "Số cổng: 8xRJ45"
    table.cell(3, 0).text = "3"
    table.cell(3, 1).text = "Cáp mạng"
    table.cell(3, 2).text = "Chuẩn cáp: Category 6A"

    file_path = tmp_path / "hang-muc-so-service.docx"
    document.save(str(file_path))

    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    structured = extractor.extract_document(file_path)
    text = extractor.extract_text(file_path)

    assert structured.archetype == "technical_spec_table"
    assert [row.label for row in structured.rows if row.row_type == "device_item"] == ["Switch 8 cổng", "Cáp mạng"]
    assert "Công kiểm tra và cài đặt lại hệ thống camera" not in text
    assert "- Số cổng: 8xRJ45" in text
