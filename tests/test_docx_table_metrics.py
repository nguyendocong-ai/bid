from __future__ import annotations

from docx import Document

from src.ai.classifier import HardwareClassifier
from src.files.extractor import DocumentTextExtractor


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
