from __future__ import annotations

from src.files.docling_pdf_extractor import DoclingPdfExtractor
from src.services.requirement_parser import TechnicalRequirementParser


def test_docling_pdf_extractor_converts_markdown_tables_into_grouped_procurement_blocks() -> None:
    raw_text = """
    Chuong V. YEU CAU VE KY THUAT

    | STT | Danh muc hang hoa thiet bi | Mo ta Thong so ky thuat | Don vi tinh | So luong |
    |-----|----------------------------|--------------------------|-------------|----------|
    | 1.6 | O cung HDD                 | Dung luong: 8TB          | Cai         | 5        |
    |     | 8TB                        | Toc do quay o cung (RPM) >= 7200 RPM | | |
    | 1.7 | Converter                  | Bo chuyen doi quang dien 1 cong >= 10/ >= 100/ >= 1000Mbps Gigabit Ethernet. | Cai | 16 |
    |     | Converter                  | Ket noi cong mang RJ45. | | |
    """.strip()

    adapted = DoclingPdfExtractor._adapt_markdown_tables_to_procurement_text(raw_text)

    assert "|-----|" not in adapted
    assert "STT | Danh muc hang hoa thiet bi" not in adapted
    assert "1.6 O cung HDD" in adapted
    assert "Dung luong: 8TB" in adapted
    assert "Toc do quay o cung (RPM) >= 7200 RPM" in adapted
    assert "1.7 Converter Bo chuyen doi quang dien 1 cong" in adapted
    assert "Ket noi cong mang RJ45." in adapted


def test_technical_requirement_parser_extracts_multiple_blocks_from_docling_style_table_rows() -> None:
    raw_text = DoclingPdfExtractor._adapt_markdown_tables_to_procurement_text("""
    Chuong V. YEU CAU VE KY THUAT
    | STT | Danh muc hang hoa thiet bi | Mo ta Thong so ky thuat | Don vi tinh | So luong |
    |-----|----------------------------|--------------------------|-------------|----------|
    | 1.6 | O cung HDD | Dung luong: 8TB | Cai | 5 |
    |     | 8TB | Toc do quay o cung (RPM) >= 7200 RPM | | |
    |     | 8TB | Thoi gian trung binh giua cac lan hong hoc (MTBF, hours) >= 2.000.000 gio | | |
    | 1.7 | Converter | Bo chuyen doi quang dien 1 cong >= 10/ >= 100/ >= 1000Mbps Gigabit Ethernet. | Cai | 16 |
    |     | Converter | Ket noi cong mang RJ45. | | |
    | 1.8 | Bo luu dien | Dien ap dau vao: 110VAC~288VAC | Bo | 1 |
    |     | Bo luu dien | Pha: Mot pha vao, mot pha ra | | |
    """.strip())

    parser = TechnicalRequirementParser()

    result = parser.parse_text(
        request_id="req-docling-adapter",
        raw_text=raw_text,
    )

    assert len(result.blocks) == 3
    assert result.blocks[0].label == "O cung HDD"
    assert result.blocks[0].product_type == "Storage device"
    assert result.blocks[1].label.startswith("Converter Bo chuyen doi quang dien")
    assert result.blocks[1].product_type == "Media converter"
    assert result.blocks[2].label == "Bo luu dien"
    assert result.blocks[2].product_type == "Electrical equipment"


def test_docling_pdf_extractor_adapts_tt_header_and_repeated_table_headers() -> None:
    raw_text = """
    # 2.2 Yeu cau cu the

    | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
    |----|-----------------------|------------------|
    | 1 | Dau ghi hinh | - Dau ghi hinh 64 kenh |

    | TT | Ten hang hoa/dich vu | Yeu cau ky thuat |
    |----|-----------------------|------------------|
    |   |   | - Ho tro 16 o cung<br>- Ho tro Raid0/1/5 |
    | 2 | Camera giam sat | - Do phan giai 4MP |
    """.strip()

    adapted = DoclingPdfExtractor._adapt_markdown_tables_to_procurement_text(raw_text)

    assert "1 Dau ghi hinh" in adapted
    assert "Ho tro 16 o cung" in adapted
    assert "Ho tro Raid0/1/5" in adapted
    assert "2 Camera giam sat" in adapted
    assert "TT | Ten hang hoa/dich vu" not in adapted
