from __future__ import annotations

from pathlib import Path

from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError


class _FakeLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None


def test_extractor_routing_pdf(monkeypatch) -> None:
    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    called = {"pdf": False}

    def fake_pdf(path):
        called["pdf"] = True
        return "abc"

    monkeypatch.setattr(extractor, "_extract_pdf_text", fake_pdf)
    text = extractor.extract_text(Path("sample.pdf"))
    assert called["pdf"] is True
    assert text == "abc"


def test_extractor_routing_docx(monkeypatch) -> None:
    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    called = {"docx": False}

    def fake_docx(path):
        called["docx"] = True
        return "docx content"

    monkeypatch.setattr(extractor, "_extract_docx_text", fake_docx)
    text = extractor.extract_text(Path("sample.docx"))
    assert called["docx"] is True
    assert text == "docx content"


def test_extractor_unsupported_extension() -> None:
    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    try:
        extractor.extract_text(Path("sample.png"))
    except UnsupportedFormatError:
        assert True
    else:
        assert False, "expected UnsupportedFormatError"
