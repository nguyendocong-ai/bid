from __future__ import annotations

import base64
import html
import shutil
import sys
from pathlib import Path
from typing import Iterable

import fitz

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scratch.render_dahua_full_template_demo import (  # noqa: E402
    build_full_template_html,
    crop_page_asset,
    parse_accessory_rows,
    parse_ordering_rows,
    parse_spec_sections,
)
from src.services.dahua_pdf_template_export import (  # noqa: E402
    _build_context,
    _clean_text,
    _crop_assets,
    _html_to_pdf,
    _resolve_variant_spec,
)


SOURCE_PDF = Path(r"C:\Users\Admin\Downloads\DH-SD49425XB-HNR-AJ_Datasheet.pdf")
MINERU_CLONE_PDF = ROOT / "tmp" / "datasheet_template_demo" / "DH-SD49425XB-HNR-AJ_template_clone.pdf"
DATASHEET_URL = "https://www.dahuasecurity.com/asset/upload/DH-SD49425XB-HNR-AJ_Datasheet.pdf"
OUT_DIR = ROOT / "tmp" / "datasheet_template_demo" / "extractor_compare"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    outputs.append(copy_mineru_clone_demo())
    outputs.append(render_pymupdf_raw_template_demo())
    outputs.append(render_pdfplumber_table_demo())
    outputs.append(render_camelot_stream_table_demo())
    for pdf_path in outputs:
        write_previews(pdf_path)
    write_index(outputs)
    print(f"out_dir={OUT_DIR.resolve()}")
    for pdf_path in outputs:
        with fitz.open(pdf_path) as doc:
            print(f"pdf={pdf_path.resolve()} pages={doc.page_count} bytes={pdf_path.stat().st_size}")


def copy_mineru_clone_demo() -> Path:
    if not MINERU_CLONE_PDF.exists():
        raise FileNotFoundError(f"Missing MinerU clone PDF: {MINERU_CLONE_PDF}")
    output = OUT_DIR / "demo_01_mineru_markdown_clone_aj.pdf"
    shutil.copyfile(MINERU_CLONE_PDF, output)
    return output


def render_pymupdf_raw_template_demo() -> Path:
    pdf_bytes = SOURCE_PDF.read_bytes()
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        raw_text = "\n".join(page.get_text("text") for page in doc)
        text = _clean_text(raw_text)
        metadata = {
            "supplier": "Dahua",
            "product_type": "Camera",
            "product_name": "Lite AI Series DH-SD49425XB-HNR-AJ",
        }
        spec = _resolve_variant_spec(datasheet_url=DATASHEET_URL, metadata=metadata, text=text)
        if spec is None:
            raise RuntimeError("Unsupported Dahua variant")
        context = _build_context(
            datasheet_url=DATASHEET_URL,
            metadata=metadata,
            text=text,
            overrides=[],
            spec=spec,
        )
        assets = _crop_assets(doc, spec)
        sections = parse_spec_sections(doc)
        ordering_rows = parse_ordering_rows(doc)
        accessory_rows = parse_accessory_rows(doc)
        assets["mounts"] = crop_page_asset(doc, page_index=3, rect=(34, 46, 300, 270))
        assets["dimensions"] = crop_page_asset(doc, page_index=3, rect=(35, 315, 303, 612))

    html_doc = build_full_template_html(
        context=context,
        assets=assets,
        spec_kind=spec.kind,
        sections=sections,
        ordering_rows=ordering_rows,
        accessory_rows=accessory_rows,
    )
    output_html = OUT_DIR / "demo_02_pymupdf_raw_template_aj.html"
    output_pdf = OUT_DIR / "demo_02_pymupdf_raw_template_aj.pdf"
    output_html.write_text(html_doc, encoding="utf-8")
    output_pdf.write_bytes(_html_to_pdf(html_doc))
    return output_pdf


def render_pdfplumber_table_demo() -> Path:
    import pdfplumber

    tables_by_page: list[tuple[int, list[list[list[str | None]]]]] = []
    with pdfplumber.open(SOURCE_PDF) as pdf:
        for page_index, page in enumerate(pdf.pages, 1):
            tables = page.extract_tables()
            if tables:
                tables_by_page.append((page_index, tables))
    html_doc = table_demo_html(
        title="pdfplumber table extraction",
        subtitle="Tables extracted directly from the native PDF.",
        tables_by_page=tables_by_page,
    )
    output_html = OUT_DIR / "demo_03_pdfplumber_tables_aj.html"
    output_pdf = OUT_DIR / "demo_03_pdfplumber_tables_aj.pdf"
    output_html.write_text(html_doc, encoding="utf-8")
    output_pdf.write_bytes(_html_to_pdf(html_doc))
    return output_pdf


def render_camelot_stream_table_demo() -> Path:
    import camelot

    tables_by_page: list[tuple[int, list[list[list[str | None]]]]] = []
    table_list = camelot.read_pdf(str(SOURCE_PDF), pages="2,3,4", flavor="stream")
    by_page: dict[int, list[list[list[str | None]]]] = {}
    for table in table_list:
        page = int(table.page)
        rows = table.df.fillna("").astype(str).values.tolist()
        by_page.setdefault(page, []).append(rows)
    for page in sorted(by_page):
        tables_by_page.append((page, by_page[page]))
    html_doc = table_demo_html(
        title="Camelot stream table extraction",
        subtitle="Stream-mode table detection. Useful as a fallback benchmark, not a layout clone.",
        tables_by_page=tables_by_page,
    )
    output_html = OUT_DIR / "demo_04_camelot_stream_tables_aj.html"
    output_pdf = OUT_DIR / "demo_04_camelot_stream_tables_aj.pdf"
    output_html.write_text(html_doc, encoding="utf-8")
    output_pdf.write_bytes(_html_to_pdf(html_doc))
    return output_pdf


def table_demo_html(
    *,
    title: str,
    subtitle: str,
    tables_by_page: list[tuple[int, list[list[list[str | None]]]]],
) -> str:
    pages = []
    for page_number, tables in tables_by_page:
        table_blocks = []
        for table_index, table in enumerate(tables, 1):
            table_blocks.append(
                f"<section class=\"extract-table\"><h2>Source page {page_number} - table {table_index}</h2>"
                f"{rows_to_html(table)}</section>"
            )
        pages.append(
            "<section class=\"demo-page\">"
            f"<div class=\"demo-header\"><span>{esc(title)}</span><strong>DH-SD49425XB-HNR-AJ</strong></div>"
            f"<div class=\"demo-band\"><h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>"
            + "".join(table_blocks)
            + "<div class=\"demo-footer\">www.dahuasecurity.com</div>"
            + "</section>"
        )
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"<style>{TABLE_DEMO_CSS}</style></head><body>{''.join(pages)}</body></html>"
    )


def rows_to_html(table: list[list[str | None]]) -> str:
    rows = normalized_rows(table)
    body = []
    for row_index, row in enumerate(rows):
        tag = "th" if row_index == 0 and looks_like_header(row) else "td"
        cells = "".join(f"<{tag}>{esc(cell)}</{tag}>" for cell in row)
        body.append(f"<tr>{cells}</tr>")
    return "<table>" + "".join(body) + "</table>"


def normalized_rows(table: list[list[str | None]]) -> list[list[str]]:
    rows: list[list[str]] = []
    max_cols = max((len(row) for row in table), default=0)
    for row in table:
        values = [clean_cell(cell) for cell in row]
        if not any(values):
            continue
        if len(values) < max_cols:
            values += [""] * (max_cols - len(values))
        rows.append(values)
    return rows


def clean_cell(value: str | None) -> str:
    text = str(value or "").replace("\ufb01", "fi").replace("\u00ad", "")
    return " ".join(text.split())


def looks_like_header(row: list[str]) -> bool:
    filled = [value for value in row if value]
    return bool(filled) and len(filled) <= 3 and all(len(value) <= 40 for value in filled)


def write_previews(pdf_path: Path) -> None:
    stem = pdf_path.stem
    with fitz.open(pdf_path) as doc:
        for page_index in range(min(2, doc.page_count)):
            out = OUT_DIR / f"{stem}_page{page_index + 1}.png"
            doc[page_index].get_pixmap(matrix=fitz.Matrix(1.6, 1.6), alpha=False).save(out)


def write_index(outputs: Iterable[Path]) -> None:
    links = []
    for pdf_path in outputs:
        previews = sorted(OUT_DIR.glob(f"{pdf_path.stem}_page*.png"))
        preview_links = "".join(
            f'<a href="{preview.name}"><img src="{preview.name}" alt="{preview.name}"></a>'
            for preview in previews
        )
        links.append(
            "<section>"
            f"<h2><a href=\"{pdf_path.name}\">{esc(pdf_path.name)}</a></h2>"
            f"<p>{pdf_path.stat().st_size:,} bytes</p>"
            f"<div class=\"previews\">{preview_links}</div>"
            "</section>"
        )
    html_doc = (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<style>body{font-family:Arial,sans-serif;margin:24px;color:#222}"
        "section{margin-bottom:28px} .previews{display:flex;gap:16px;align-items:flex-start}"
        "img{width:260px;border:1px solid #ccc}</style></head><body>"
        "<h1>Dahua extractor comparison demos</h1>"
        + "".join(links)
        + "</body></html>"
    )
    (OUT_DIR / "index.html").write_text(html_doc, encoding="utf-8")


def esc(value: object) -> str:
    return html.escape(str(value or ""))


TABLE_DEMO_CSS = """
@page { size: Letter; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  color: #333;
  background: #fff;
  font-family: Arial, Helvetica, sans-serif;
}
.demo-page {
  width: 612pt;
  min-height: 792pt;
  padding: 19pt 36pt 30pt;
  break-after: page;
  position: relative;
}
.demo-page:last-child { break-after: auto; }
.demo-header {
  height: 35pt;
  display: flex;
  gap: 10pt;
  align-items: center;
  font-size: 10.5pt;
}
.demo-header span {
  color: #1269bd;
}
.demo-band {
  margin: 0 -36pt 14pt;
  padding: 10pt 36pt 9pt;
  background: #2b70b7;
  color: #fff;
}
.demo-band h1 {
  margin: 0 0 3pt;
  font-size: 20pt;
  line-height: 1;
  font-weight: 300;
}
.demo-band p {
  margin: 0;
  font-size: 8.5pt;
}
.extract-table {
  margin: 0 0 9pt;
}
.extract-table h2 {
  margin: 0;
  padding: 4pt 6pt;
  background: #cfd3d6;
  font-size: 8pt;
  line-height: 1;
}
.extract-table table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: 5.7pt;
  line-height: 1.15;
}
.extract-table td,
.extract-table th {
  border: .65pt solid #fff;
  background: #eeeeef;
  padding: 2.4pt 3pt;
  vertical-align: top;
  text-align: left;
  overflow-wrap: anywhere;
}
.extract-table th {
  background: #dfe2e4;
  font-weight: 700;
}
.demo-footer {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 13pt;
  padding-top: 4pt;
  border-top: 1.3pt solid #2b70b7;
  color: #777;
  text-align: center;
  font-size: 5.1pt;
}
"""


if __name__ == "__main__":
    main()
