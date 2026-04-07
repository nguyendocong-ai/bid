from __future__ import annotations

from pathlib import Path

from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError


class _FakeLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None


class _FakePdfPage:
    def __init__(self, *, plain_text: str, layout_text: str) -> None:
        self._plain_text = plain_text
        self._layout_text = layout_text

    def extract_text(self, *args, **kwargs):
        extraction_mode = kwargs.get("extraction_mode")
        if extraction_mode == "layout":
            return self._layout_text
        return self._plain_text


class _FakePdfReader:
    def __init__(self, pages) -> None:
        self.pages = list(pages)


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


def test_extractor_repairs_inline_pdf_table_header_noise_and_hierarchical_rows() -> None:
    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    raw_text = """
    1.6 O cung HDD Dung luong: 8TB Cai 5 STT Danh muc hang hoa thiet bi Mo ta Thong so ky thuat Don vi tinh So luong 8TB Toc do quay o cung (RPM) >= 7200 RPM Do tre trung binh (ms) <= 4.16 1.7 Converter Bo chuyen doi quang dien 1 cong >= 10/ >= 100/ >= 1000Mbps Gigabit Ethernet. Cai 16 Khoang cach truyen cap quang: >= 20km. 1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC Bo 1 Pha: Mot pha vao, mot pha ra
    """.strip()

    repaired = extractor._repair_pdf_text(raw_text)

    assert "STT Danh muc hang hoa thiet bi" not in repaired
    assert "Mo ta Thong so ky thuat Don vi tinh So luong" not in repaired
    assert repaired.startswith("1.6 O cung HDD Dung luong: 8TB Cai 5")
    assert "\n1.7 Converter Bo chuyen doi quang dien" in repaired
    assert "\n1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC" in repaired


def test_extractor_auto_strategy_prefers_layout_candidate_when_blocks_are_cleaner() -> None:
    extractor = DocumentTextExtractor(
        logger=_FakeLogger(),
        enable_ocr_fallback=False,
        pdf_extraction_strategy="auto",
    )
    plain_text = """
    1.6 O cung HDD Dung luong: 8TB Cai 5 STT Danh muc hang hoa thiet bi Mo ta Thong so ky thuat Don vi tinh So luong 8TB Toc do quay o cung (RPM) >= 7200 RPM Do tre trung binh (ms) <= 4.16 1.7 Converter Bo chuyen doi quang dien 1 cong >= 10/ >= 100/ >= 1000Mbps Gigabit Ethernet. Cai 16 Khoang cach truyen cap quang: >= 20km. 1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC Bo 1 Pha: Mot pha vao, mot pha ra
    """.strip()
    layout_text = """
    1.6 O cung HDD Dung luong: 8TB Cai 5
    Toc do quay o cung (RPM) >= 7200 RPM
    Do tre trung binh (ms) <= 4.16
    1.7 Converter Bo chuyen doi quang dien 1 cong >= 10/ >= 100/ >= 1000Mbps Gigabit Ethernet.
    Khoang cach truyen cap quang: >= 20km.
    1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC Bo 1 Pha: Mot pha vao, mot pha ra
    """.strip()

    selected = extractor._select_best_pdf_text_candidate(
        plain_text=plain_text,
        layout_text=layout_text,
    )

    assert selected == layout_text


def test_extractor_auto_strategy_selects_best_mode_per_page() -> None:
    extractor = DocumentTextExtractor(
        logger=_FakeLogger(),
        enable_ocr_fallback=False,
        pdf_extraction_strategy="auto",
    )
    reader = _FakePdfReader(
            [
                _FakePdfPage(
                    plain_text=(
                        "1.6 O cung HDD Dung luong: 8TB Cai 5 "
                        "STT Danh muc hang hoa thiet bi Mo ta Thong so ky thuat Don vi tinh So luong "
                        "Toc do quay o cung (RPM) >= 7200 RPM Do tre trung binh (ms) <= 4.16"
                    ),
                    layout_text=(
                        "1.6 O cung HDD Dung luong: 8TB Cai 5\n"
                        "Toc do quay o cung (RPM) >= 7200 RPM\n"
                        "Do tre trung binh (ms) <= 4.16"
                    ),
                ),
            _FakePdfPage(
                plain_text=(
                    "1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC\n"
                    "Bo 1 Pha: Mot pha vao, mot pha ra"
                ),
                layout_text=(
                    "1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC Bo 1 "
                    "STT Danh muc hang hoa thiet bi"
                ),
            ),
        ]
    )

    selected = extractor._select_best_pdf_page_candidates(
        plain_pages=extractor._extract_pdf_pages_with_mode(reader, extraction_mode="plain"),
        layout_pages=extractor._extract_pdf_pages_with_mode(reader, extraction_mode="layout"),
    )

    assert "1.6 O cung HDD Dung luong: 8TB Cai 5\nToc do quay o cung (RPM) >= 7200 RPM\nDo tre trung binh (ms) <= 4.16" in selected
    assert "1.8 Bo luu dien Dien ap dau vao: 110VAC-288VAC\nBo 1 Pha: Mot pha vao, mot pha ra" in selected
    assert "STT Danh muc hang hoa thiet bi" not in selected
