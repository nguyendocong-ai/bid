from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

from src.files.opendataloader_pdf_extractor import OpenDataLoaderPdfExtractor
from src.files.structured_document import StructuredDocument


class _FakeLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[tuple, dict]] = []

    def info(self, *args, **kwargs):
        self.info_calls.append((args, kwargs))


def test_opendataloader_pdf_extractor_reads_markdown_output_and_adapts_procurement_tables(
    monkeypatch,
    tmp_path: Path,
) -> None:
    logger = _FakeLogger()
    extractor = OpenDataLoaderPdfExtractor(logger=logger)
    source_pdf = tmp_path / "sample.pdf"
    source_pdf.write_bytes(b"%PDF-1.7 fake")

    def fake_convert(*, input_path: str, output_dir: str, **kwargs) -> None:
        assert input_path == str(source_pdf)
        assert kwargs["format"] == "markdown"
        Path(output_dir, "sample.md").write_text(
            """
            Chuong V. YEU CAU VE KY THUAT
            | STT | Danh muc hang hoa thiet bi | Mo ta Thong so ky thuat | Don vi tinh | So luong |
            |-----|----------------------------|--------------------------|-------------|----------|
            | 1.6 | O cung HDD | Dung luong: 8TB | Cai | 5 |
            |     | 8TB | Toc do quay o cung (RPM) >= 7200 RPM | | |
            """.strip(),
            encoding="utf-8",
        )

    monkeypatch.setitem(sys.modules, "opendataloader_pdf", SimpleNamespace(convert=fake_convert))

    text = extractor.extract_text(source_pdf)

    assert "1.6 O cung HDD" in text
    assert "Toc do quay o cung (RPM) >= 7200 RPM" in text
    assert logger.info_calls[0][0][0] == "opendataloader_pdf_extraction_finished"


def test_opendataloader_pdf_extractor_prefers_nested_markdown_match(tmp_path: Path) -> None:
    output_dir = tmp_path / "output"
    nested = output_dir / "nested" / "sample.md"
    nested.parent.mkdir(parents=True)
    nested.write_text("content", encoding="utf-8")

    found = OpenDataLoaderPdfExtractor._find_markdown_output(
        output_dir=output_dir,
        input_path=tmp_path / "sample.pdf",
    )

    assert found == nested


def test_opendataloader_pdf_extractor_adapts_tt_style_markdown_tables(monkeypatch, tmp_path: Path) -> None:
    extractor = OpenDataLoaderPdfExtractor(logger=_FakeLogger())
    source_pdf = tmp_path / "sample.pdf"
    source_pdf.write_bytes(b"%PDF-1.7 fake")

    def fake_convert(*, output_dir: str, **kwargs) -> None:
        Path(output_dir, "sample.md").write_text(
            """
            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            | 1 | Dau ghi hinh | - Dau ghi hinh 64 kenh |
            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            |   |   | - Ho tro 16 o cung<br>- Ho tro Raid0/1/5 |
            """.strip(),
            encoding="utf-8",
        )

    monkeypatch.setitem(sys.modules, "opendataloader_pdf", SimpleNamespace(convert=fake_convert))

    text = extractor.extract_text(source_pdf)

    assert "1 Dau ghi hinh" in text
    assert "Ho tro 16 o cung" in text
    assert "Ho tro Raid0/1/5" in text


def test_opendataloader_pdf_extractor_keeps_continuation_when_table_restarts_on_new_page(
    monkeypatch,
    tmp_path: Path,
) -> None:
    extractor = OpenDataLoaderPdfExtractor(logger=_FakeLogger())
    source_pdf = tmp_path / "sample.pdf"
    source_pdf.write_bytes(b"%PDF-1.7 fake")

    def fake_convert(*, output_dir: str, **kwargs) -> None:
        Path(output_dir, "sample.md").write_text(
            """
            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            | 1 | Dau ghi hinh | - Dau ghi 64 kenh |

            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            |   |   | - Ho tro 16 o cung |
            | 2 | Camera | - Do phan giai 4MP |
            """.strip(),
            encoding="utf-8",
        )

    monkeypatch.setitem(sys.modules, "opendataloader_pdf", SimpleNamespace(convert=fake_convert))

    text = extractor.extract_text(source_pdf)
    document = extractor.extract_document(source_pdf)

    assert "1 Dau ghi hinh" in text
    assert "- Ho tro 16 o cung" in text
    device_rows = [row for row in document.rows if row.row_type == "device_item"]
    assert [row.label for row in device_rows] == ["Dau ghi hinh", "Camera"]
    assert device_rows[0].spec_lines == ("Dau ghi 64 kenh", "Ho tro 16 o cung")


def test_opendataloader_pdf_extractor_keeps_middle_continuation_only_page(
    monkeypatch,
    tmp_path: Path,
) -> None:
    extractor = OpenDataLoaderPdfExtractor(logger=_FakeLogger())
    source_pdf = tmp_path / "sample.pdf"
    source_pdf.write_bytes(b"%PDF-1.7 fake")

    def fake_convert(*, output_dir: str, **kwargs) -> None:
        Path(output_dir, "sample.md").write_text(
            """
            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            | 5 | Man hinh quan sat | - Loai Tivi: Smart Tivi |

            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            |   |   | - Cong nghe hinh anh: HDR10 |
            |   |   | - Tan so quet thuc: 60 Hz |

            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            |   |   | - Bao hanh 24 thang |
            | 6 | Switch 16 port | - 16 cong toc do 10/100/1000 Mbps |
            """.strip(),
            encoding="utf-8",
        )

    monkeypatch.setitem(sys.modules, "opendataloader_pdf", SimpleNamespace(convert=fake_convert))

    text = extractor.extract_text(source_pdf)
    document = extractor.extract_document(source_pdf)

    assert "5 Man hinh quan sat" in text
    assert "- Cong nghe hinh anh: HDR10" in text
    assert "- Tan so quet thuc: 60 Hz" in text
    assert "- Bao hanh 24 thang" in text
    device_rows = [row for row in document.rows if row.row_type == "device_item"]
    assert [row.label for row in device_rows] == ["Man hinh quan sat", "Switch 16 port"]
    assert device_rows[0].spec_lines == (
        "Loai Tivi: Smart Tivi",
        "Cong nghe hinh anh: HDR10",
        "Tan so quet thuc: 60 Hz",
        "Bao hanh 24 thang",
    )


def test_opendataloader_pdf_extractor_exposes_structured_document(monkeypatch, tmp_path: Path) -> None:
    extractor = OpenDataLoaderPdfExtractor(logger=_FakeLogger())
    source_pdf = tmp_path / "sample.pdf"
    source_pdf.write_bytes(b"%PDF-1.7 fake")

    def fake_convert(*, output_dir: str, **kwargs) -> None:
        Path(output_dir, "sample.md").write_text(
            """
            | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
            |----|-----------------------|------------------|
            | 1 | Camera IP | Do phan giai: 4MP |
            | 2 | Switch PoE | So cong: 8xRJ45 |
            """.strip(),
            encoding="utf-8",
        )

    monkeypatch.setitem(sys.modules, "opendataloader_pdf", SimpleNamespace(convert=fake_convert))

    document = extractor.extract_document(source_pdf)

    assert isinstance(document, StructuredDocument)
    assert document.archetype == "technical_spec_table"
    assert [row.label for row in document.rows if row.row_type == "device_item"] == ["Camera IP", "Switch PoE"]


def test_opendataloader_pdf_extractor_returns_empty_for_image_only_markdown(monkeypatch, tmp_path: Path) -> None:
    extractor = OpenDataLoaderPdfExtractor(logger=_FakeLogger())
    source_pdf = tmp_path / "scan.pdf"
    source_pdf.write_bytes(b"%PDF-1.7 fake")

    def fake_convert(*, output_dir: str, **kwargs) -> None:
        Path(output_dir, "scan.md").write_text(
            """
            ![image 1](scan_images/image1.png)
            ![image 2](scan_images/image2.png)
            """.strip(),
            encoding="utf-8",
        )

    monkeypatch.setitem(sys.modules, "opendataloader_pdf", SimpleNamespace(convert=fake_convert))

    text = extractor.extract_text(source_pdf)

    assert text == ""
