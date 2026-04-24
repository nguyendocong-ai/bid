from __future__ import annotations

from src.files.pdf_structured_extractor import MarkdownPdfStructuredExtractor


def test_markdown_pdf_structured_extractor_keeps_spec_continuation_across_table_blocks() -> None:
    extractor = MarkdownPdfStructuredExtractor()

    document = extractor.extract_document(
        """
        | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
        |----|-----------------------|------------------|
        | 1 | Dau ghi hinh | - Dau ghi 64 kenh |

        | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
        |----|-----------------------|------------------|
        |   |   | - Ho tro 16 o cung |
        | 2 | Camera | - Do phan giai 4MP |
        """.strip()
    )

    assert document.archetype == "technical_spec_table"
    device_rows = [row for row in document.rows if row.row_type == "device_item"]
    assert [row.label for row in device_rows] == ["Dau ghi hinh", "Camera"]
    assert device_rows[0].spec_lines == ("Dau ghi 64 kenh", "Ho tro 16 o cung")
    assert device_rows[1].spec_lines == ("Do phan giai 4MP",)


def test_markdown_pdf_structured_extractor_keeps_pure_middle_continuation_block() -> None:
    extractor = MarkdownPdfStructuredExtractor()

    document = extractor.extract_document(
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
        """.strip()
    )

    assert document.archetype == "technical_spec_table"
    device_rows = [row for row in document.rows if row.row_type == "device_item"]
    assert [row.label for row in device_rows] == ["Man hinh quan sat", "Switch 16 port"]
    assert device_rows[0].spec_lines == (
        "Loai Tivi: Smart Tivi",
        "Cong nghe hinh anh: HDR10",
        "Tan so quet thuc: 60 Hz",
        "Bao hanh 24 thang",
    )
    assert device_rows[1].spec_lines == ("16 cong toc do 10/100/1000 Mbps",)


def test_markdown_pdf_structured_extractor_ignores_standalone_markdown_images() -> None:
    extractor = MarkdownPdfStructuredExtractor()

    document = extractor.extract_document(
        """
        ![image 1](sample_images/image1.png)

        ![image 2](sample_images/image2.png)
        """.strip()
    )

    assert document.archetype == "plain_text"
    assert document.rows == ()
    assert document.to_text() == ""
