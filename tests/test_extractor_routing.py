from __future__ import annotations

from pathlib import Path

import pytest

import src.files.extractor as extractor_module
from src.files.extractor import DocumentTextExtractor, OcrResultCache, UnsupportedFormatError
from src.files.isolated_pdf_backend import IsolatedPdfBackendExtractor
from src.files.structured_document import StructuredDocument, StructuredRow


class _FakeLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[tuple, dict]] = []
        self.warning_calls: list[tuple[tuple, dict]] = []

    def info(self, *args, **kwargs):
        self.info_calls.append((args, kwargs))

    def warning(self, *args, **kwargs):
        self.warning_calls.append((args, kwargs))


class _FakePdfPage:
    def __init__(self, *, plain_text: str, layout_text: str) -> None:
        self._plain_text = plain_text
        self._layout_text = layout_text

    def extract_text(self, *args, **kwargs):
        extraction_mode = kwargs.get("extraction_mode")
        if extraction_mode == "layout":
            return self._layout_text
        return self._plain_text


class _FakeLegacyPdfPage:
    def __init__(self, *, plain_text: str) -> None:
        self._plain_text = plain_text

    def extract_text(self, *args, **kwargs):
        if kwargs:
            raise TypeError("legacy pypdf extract_text does not accept keyword arguments")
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


def test_extractor_doc_falls_back_to_docx_when_renamed_zip(monkeypatch) -> None:
    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    monkeypatch.setattr(extractor_module.zipfile, "is_zipfile", lambda path: True)
    monkeypatch.setattr(extractor, "_extract_docx_text", lambda path: "renamed docx content")

    text = extractor.extract_text(Path("sample.doc"))

    assert text == "renamed docx content"
    assert extractor.last_extraction_details["used_backend"] == "doc"


def test_extractor_doc_missing_antiword_reports_actionable_error(monkeypatch) -> None:
    extractor = DocumentTextExtractor(logger=_FakeLogger(), enable_ocr_fallback=False)
    monkeypatch.setattr(extractor_module.zipfile, "is_zipfile", lambda path: False)
    monkeypatch.setattr(extractor_module.shutil, "which", lambda name: None)

    with pytest.raises(RuntimeError, match="antiword is not installed"):
        extractor.extract_text(Path("sample.doc"))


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


def test_extractor_normalize_text_repairs_broken_vietnamese_syllables() -> None:
    repaired = DocumentTextExtractor._normalize_text(
        "Phân biệt chuyển động của Người v à Phương tiện\n"
        "đáp ứng đầy đủ các y êu cầu kỹ thuật"
    )

    assert "Người và Phương tiện" in repaired
    assert "yêu cầu kỹ thuật" in repaired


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


def test_extractor_layout_mode_falls_back_to_plain_text_for_legacy_pypdf() -> None:
    extractor = DocumentTextExtractor(
        logger=_FakeLogger(),
        enable_ocr_fallback=False,
    )

    page = _FakeLegacyPdfPage(plain_text="legacy plain text")

    extracted = extractor._extract_pdf_page_text(page, extraction_mode="layout")

    assert extracted == "legacy plain text"


def test_extractor_pdf_uses_docling_when_enabled(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_docling_pdf=True,
    )

    class _FakeDoclingExtractor:
        def extract_text(self, _path: Path) -> str:
            return "docling text"

    monkeypatch.setattr(extractor, "_build_docling_pdf_extractor", lambda: _FakeDoclingExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "docling text"


def test_extractor_pdf_strict_backend_does_not_fall_back_to_pypdf(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_camelot_pdf=False,
        try_pdftotext_layout_pdf=True,
        strict_pdf_backend="pdftotext_layout",
    )

    class _FakePdfToTextLayoutExtractor:
        def __init__(self) -> None:
            self.last_structured_document = None

        def extract_text(self, _path: Path) -> str:
            return ""

    monkeypatch.setattr(extractor, "_build_pdftotext_layout_extractor", lambda: _FakePdfToTextLayoutExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("pypdf fallback should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == ""
    assert extractor.last_extraction_details["attempted_backends"] == ["pdftotext_layout"]


def test_extractor_pdf_uses_opendataloader_when_enabled(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_opendataloader_pdf=True,
    )

    class _FakeOpenDataLoaderExtractor:
        def extract_text(self, _path: Path) -> str:
            return "opendataloader text"

    monkeypatch.setattr(extractor, "_build_opendataloader_pdf_extractor", lambda: _FakeOpenDataLoaderExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "opendataloader text"


def test_extractor_pdf_uses_mineru_when_enabled(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_camelot_pdf=False,
        try_mineru_pdf=True,
    )

    class _FakeMinerUExtractor:
        last_structured_document = None

        def extract_text(self, _path: Path) -> str:
            return "mineru text"

    monkeypatch.setattr(extractor, "_build_mineru_pdf_extractor", lambda: _FakeMinerUExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "mineru text"


def test_extractor_pdf_stores_structured_document_from_opendataloader(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_opendataloader_pdf=True,
    )

    class _FakeOpenDataLoaderExtractor:
        def __init__(self) -> None:
            self.last_structured_document = StructuredDocument(
                source_format="pdf",
                archetype="technical_spec_table",
                rows=(StructuredRow(row_type="device_item", index="1", label="Camera IP"),),
            )

        def extract_text(self, _path: Path) -> str:
            return "1 Camera IP"

    monkeypatch.setattr(extractor, "_build_opendataloader_pdf_extractor", lambda: _FakeOpenDataLoaderExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "1 Camera IP"
    assert extractor.last_structured_document is not None
    assert extractor.last_structured_document.archetype == "technical_spec_table"


def test_isolated_pdf_backend_reports_child_process_failure(monkeypatch, tmp_path: Path) -> None:
    class _FailedProcess:
        returncode = 3221225477
        stdout = ""
        stderr = "Stage preprocess failed for run 1, pages [10]: std::bad_alloc"

    monkeypatch.setattr("src.files.isolated_pdf_backend.subprocess.run", lambda *_args, **_kwargs: _FailedProcess())

    extractor = IsolatedPdfBackendExtractor(
        logger=_FakeLogger(),
        backend="opendataloader",
        timeout_seconds=1,
    )

    with pytest.raises(RuntimeError) as exc_info:
        extractor.extract_text(tmp_path / "sample.pdf")

    message = str(exc_info.value)
    assert "isolated process failed" in message
    assert "std::bad_alloc" in message


def test_extractor_pdf_falls_back_after_empty_opendataloader_output(monkeypatch) -> None:
    extractor = DocumentTextExtractor(
        logger=_FakeLogger(),
        enable_ocr_fallback=False,
        try_opendataloader_pdf=True,
    )

    class _FakeOpenDataLoaderExtractor:
        def extract_text(self, _path: Path) -> str:
            return ""

    monkeypatch.setattr(extractor, "_build_opendataloader_pdf_extractor", lambda: _FakeOpenDataLoaderExtractor())
    monkeypatch.setattr(extractor, "_extract_pdf_text", lambda _path: "pypdf text")

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "pypdf text"
    assert extractor.last_extraction_details["used_backend"] == "pypdf"


def test_extractor_builds_scan_pdf_error_when_ocr_is_unavailable() -> None:
    message = DocumentTextExtractor.build_empty_extraction_error_message(
        file_suffix=".pdf",
        extraction_details={
            "used_backend": None,
            "attempted_backends": ["opendataloader", "pypdf", "ocr"],
            "backend_failures": {"ocr": "OCR is unavailable"},
        },
    )

    assert message is not None
    assert "image-only/scanned" in message
    assert "OCR is unavailable" in message


def test_extractor_pdf_stores_structured_document_from_ocr(monkeypatch) -> None:
    extractor = DocumentTextExtractor(
        logger=_FakeLogger(),
        enable_ocr_fallback=True,
        try_camelot_pdf=False,
    )
    structured_document = StructuredDocument(
        source_format="pdf",
        archetype="ocr_technical_spec_table",
        rows=(StructuredRow(row_type="device_item", index="1", label="Camera"),),
    )

    class _FakeOcrExtractor:
        last_structured_document = structured_document

        def extract_pdf(self, _path: Path) -> str:
            return "1 Camera\n- 4MP"

    monkeypatch.setattr(extractor, "_extract_pdf_text", lambda _path: "")
    extractor._ocr_extractor = _FakeOcrExtractor()

    text = extractor.extract_text(Path("scan.pdf"))

    assert text == "1 Camera\n- 4MP"
    assert extractor.last_structured_document is structured_document
    assert extractor.last_extraction_details["structured_archetype"] == "ocr_technical_spec_table"
    assert extractor.last_extraction_details["structured_row_count"] == 1


def test_extractor_pdf_reuses_shared_ocr_cache(monkeypatch) -> None:
    cache = OcrResultCache()
    structured_document = StructuredDocument(
        source_format="pdf",
        archetype="ocr_technical_spec_table",
        rows=(StructuredRow(row_type="device_item", index="1", label="Camera"),),
    )
    calls: list[Path] = []

    class _FakeOcrExtractor:
        last_structured_document = structured_document

        def extract_pdf(self, path: Path) -> str:
            calls.append(path)
            return "1 Camera\n- 4MP"

    first = DocumentTextExtractor(
        logger=_FakeLogger(),
        enable_ocr_fallback=True,
        ocr_cache=cache,
        ocr_cache_key="same-upload",
    )
    second = DocumentTextExtractor(
        logger=_FakeLogger(),
        enable_ocr_fallback=True,
        ocr_cache=cache,
        ocr_cache_key="same-upload",
    )
    monkeypatch.setattr(first, "_extract_pdf_text", lambda _path: "")
    monkeypatch.setattr(second, "_extract_pdf_text", lambda _path: "")
    first._ocr_extractor = _FakeOcrExtractor()
    second._ocr_extractor = _FakeOcrExtractor()

    assert first.extract_text(Path("first.pdf")) == "1 Camera\n- 4MP"
    assert second.extract_text(Path("second.pdf")) == "1 Camera\n- 4MP"
    assert calls == [Path("first.pdf")]
    assert second.last_structured_document is structured_document


def test_extractor_pdf_uses_pdfplumber_when_enabled(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_pdfplumber_pdf=True,
    )

    class _FakePdfPlumberExtractor:
        def extract_text(self, _path: Path) -> str:
            return "pdfplumber text"

    monkeypatch.setattr(extractor, "_build_pdfplumber_pdf_extractor", lambda: _FakePdfPlumberExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "pdfplumber text"


def test_extractor_pdf_uses_procurement_backend_when_enabled(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_procurement_table_pdf=True,
    )

    class _FakeProcurementExtractor:
        def extract_text(self, _path: Path) -> str:
            return "procurement text"

    monkeypatch.setattr(extractor, "_build_procurement_table_pdf_extractor", lambda: _FakeProcurementExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "procurement text"


def test_extractor_pdf_falls_back_to_classic_when_pdfplumber_fails(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_pdfplumber_pdf=True,
    )

    class _FailingPdfPlumberExtractor:
        def extract_text(self, _path: Path) -> str:
            raise RuntimeError("pdfplumber is not installed")

    monkeypatch.setattr(extractor, "_build_pdfplumber_pdf_extractor", lambda: _FailingPdfPlumberExtractor())
    monkeypatch.setattr(extractor, "_extract_pdf_text", lambda _path: "classic text")

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "classic text"
    assert logger.warning_calls
    assert logger.warning_calls[0][0][0] == "pdfplumber_pdf_extraction_failed"


def test_extractor_pdf_falls_back_to_classic_when_procurement_backend_fails(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_procurement_table_pdf=True,
    )

    class _FailingProcurementExtractor:
        def extract_text(self, _path: Path) -> str:
            raise RuntimeError("procurement parse failed")

    monkeypatch.setattr(extractor, "_build_procurement_table_pdf_extractor", lambda: _FailingProcurementExtractor())
    monkeypatch.setattr(extractor, "_extract_pdf_text", lambda _path: "classic text")

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "classic text"
    assert logger.warning_calls
    assert logger.warning_calls[0][0][0] == "procurement_table_pdf_extraction_failed"


def test_extractor_pdf_falls_back_to_classic_when_docling_fails(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_camelot_pdf=False,
        try_docling_pdf=True,
    )

    class _FailingDoclingExtractor:
        def extract_text(self, _path: Path) -> str:
            raise RuntimeError("docling is not installed")

    monkeypatch.setattr(extractor, "_build_docling_pdf_extractor", lambda: _FailingDoclingExtractor())
    monkeypatch.setattr(extractor, "_extract_pdf_text", lambda _path: "classic text")

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "classic text"
    assert logger.warning_calls
    assert logger.warning_calls[0][0][0] == "docling_pdf_extraction_failed"


def test_extractor_pdf_falls_back_to_classic_when_opendataloader_fails(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_camelot_pdf=False,
        try_opendataloader_pdf=True,
    )

    class _FailingOpenDataLoaderExtractor:
        def extract_text(self, _path: Path) -> str:
            raise RuntimeError("opendataloader-pdf is not installed")

    monkeypatch.setattr(extractor, "_build_opendataloader_pdf_extractor", lambda: _FailingOpenDataLoaderExtractor())
    monkeypatch.setattr(extractor, "_extract_pdf_text", lambda _path: "classic text")

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "classic text"
    assert logger.warning_calls
    assert logger.warning_calls[0][0][0] == "opendataloader_pdf_extraction_failed"


def test_extractor_pdf_uses_surya_when_enabled(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_surya_pdf=True,
    )

    class _FakeSuryaExtractor:
        def extract_text(self, _path: Path) -> str:
            return "surya text"

    monkeypatch.setattr(extractor, "_build_surya_pdf_extractor", lambda: _FakeSuryaExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "surya text"


def test_extractor_pdf_hybrid_falls_back_to_surya_after_docling_failure(monkeypatch) -> None:
    logger = _FakeLogger()
    extractor = DocumentTextExtractor(
        logger=logger,
        enable_ocr_fallback=False,
        try_camelot_pdf=False,
        try_docling_pdf=True,
        try_surya_pdf=True,
    )

    class _FailingDoclingExtractor:
        def extract_text(self, _path: Path) -> str:
            raise RuntimeError("docling failed")

    class _FakeSuryaExtractor:
        def extract_text(self, _path: Path) -> str:
            return "surya text"

    monkeypatch.setattr(extractor, "_build_docling_pdf_extractor", lambda: _FailingDoclingExtractor())
    monkeypatch.setattr(extractor, "_build_surya_pdf_extractor", lambda: _FakeSuryaExtractor())
    monkeypatch.setattr(
        extractor,
        "_extract_pdf_text",
        lambda _path: (_ for _ in ()).throw(AssertionError("classic pdf extractor should not run")),
    )

    text = extractor.extract_text(Path("sample.pdf"))

    assert text == "surya text"
    assert logger.warning_calls
    assert logger.warning_calls[0][0][0] == "docling_pdf_extraction_failed"
