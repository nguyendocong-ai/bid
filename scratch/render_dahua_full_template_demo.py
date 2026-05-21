from __future__ import annotations

import base64
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import fitz

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.services.dahua_pdf_template_export import (
    _CSS,
    _body_sections_html,
    _build_context,
    _clean_text,
    _crop_assets,
    _esc,
    _html_to_pdf,
    _resolve_variant_spec,
)


SOURCE_PDF = Path(r"C:\Users\Admin\Downloads\DH-SD49425XB-HNR-G_Datasheet.pdf")
DATASHEET_URL = (
    "https://www.dahuasecurity.com/asset/upload/uploads/soft/20191029/"
    "DH-SD49425XB-HNR-G_Datasheet.pdf"
)
OUT_DIR = ROOT / "tmp" / "datasheet_template_demo"
OUT_HTML = OUT_DIR / "dahua_full_template_practical_hnr_g.html"
OUT_PDF = OUT_DIR / "dahua_full_template_practical_hnr_g.pdf"


@dataclass(frozen=True)
class SpecSection:
    title: str
    rows: list[tuple[str, str]]


SECTION_TITLES = {
    "Camera",
    "Lens",
    "DORI Distance",
    "PTZ",
    "General Intelligence",
    "Artificial Intelligence",
    "Video",
    "Audio",
    "Network",
    "Certification",
    "Port",
    "Power",
    "Environment",
    "Structure",
}

ROW_LABELS = {
    "Camera": {
        "Image Sensor",
        "Effective Pixels",
        "Max. Resolution",
        "ROM",
        "RAM",
        "Electronic Shutter Speed",
        "Scanning System",
        "Min. Illumination",
        "IR Distance",
        "IR On/Off Control",
        "IR LEDs Number",
    },
    "Lens": {
        "Focal Length",
        "Max. Aperture",
        "Field of View",
        "Optical Zoom",
        "Focus Control",
        "Close Focus Distance",
        "Iris Control",
    },
    "PTZ": {
        "Pan/Tilt Range",
        "Manual Control Speed",
        "Preset Speed",
        "Presets",
        "Tour",
        "Pattern Number",
        "Scanning Number",
        "Speed Adjustment",
        "Power-off Memory",
        "Idle Motion",
        "Protocol",
    },
    "General Intelligence": {"Event Trigger", "General Intelligence"},
    "Artificial Intelligence": {"Perimeter Protection", "SMD", "Video Metadata"},
    "Video": {
        "Compression",
        "Streaming Capability",
        "Resolution",
        "Frame Rate",
        "Bit Rate Control",
        "Bit Rate",
        "Day/Night",
        "BLC",
        "WDR",
        "HLC",
        "White Balance",
        "Gain Control",
        "Noise Reduction",
        "Motion Detection",
        "Region of Interest",
        "Electronic Image Stabilization",
        "Electronic Defog",
        "Digital Zoom",
        "Flip",
        "Privacy Masking",
    },
    "Audio": {"Compression"},
    "Network": {
        "Ethernet",
        "4G Network Type",
        "4G Frequency Band",
        "Protocol",
        "Interoperability",
        "Streaming Method",
        "User/Host",
        "Edge Storage",
        "Browser",
        "Management Software",
        "Smart Phone",
    },
    "Certification": {"Certifications"},
    "Port": {"Audio In", "Audio Out", "Alarm Port"},
    "Power": {"Power Supply", "Power Consumption"},
    "Environment": {"Operating Temperature", "Operating Humidity", "Ingress Protection"},
    "Structure": {"Casing", "Dimensions", "Net Weight", "Gross Weight"},
}


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pdf_bytes = SOURCE_PDF.read_bytes()
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        raw_text = "\n".join(page.get_text("text") for page in doc)
        text = _clean_text(raw_text)
        metadata = {
            "supplier": "Dahua",
            "product_type": "Camera",
            "product_name": "Lite AI Series DH-SD49425XB-HNR-G",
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
    OUT_HTML.write_text(html_doc, encoding="utf-8")
    pdf = _html_to_pdf(html_doc)
    OUT_PDF.write_bytes(pdf)
    with fitz.open(stream=pdf, filetype="pdf") as rendered:
        page_images: list[Path] = []
        for page_index in range(rendered.page_count):
            image_path = OUT_DIR / f"dahua_full_template_practical_hnr_g_page{page_index + 1}.png"
            rendered[page_index].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).save(image_path)
            page_images.append(image_path)
        print(f"pdf={OUT_PDF.resolve()}")
        print(f"html={OUT_HTML.resolve()}")
        for image_path in page_images:
            print(f"page_image={image_path.resolve()}")
        print(f"pages={rendered.page_count}")
        print(f"sections={len(sections)}")


def parse_spec_sections(doc: fitz.Document) -> list[SpecSection]:
    lines = spec_lines(doc)
    sections: list[SpecSection] = []
    current_title = ""
    current_rows: list[tuple[str, str]] = []
    current_label = ""
    current_value: list[str] = []
    dori_lines: list[str] | None = None

    def flush_row() -> None:
        nonlocal current_label, current_value
        if current_label:
            value = normalize_value(" ".join(current_value))
            current_rows.append((current_label, value))
        current_label = ""
        current_value = []

    def flush_section() -> None:
        nonlocal current_title, current_rows
        flush_row()
        if current_title and current_rows:
            sections.append(SpecSection(title=current_title, rows=current_rows))
        current_title = ""
        current_rows = []

    for line in lines:
        if line == "DORI Distance":
            flush_section()
            current_title = "DORI Distance"
            dori_lines = []
            continue
        if dori_lines is not None and line != "PTZ":
            dori_lines.append(line)
            continue
        if dori_lines is not None and line == "PTZ":
            current_rows = dori_rows(dori_lines)
            flush_section()
            dori_lines = None
            current_title = "PTZ"
            continue

        labels = ROW_LABELS.get(current_title, set())
        if current_title and line in labels:
            flush_row()
            current_label = line
            continue
        if line in SECTION_TITLES:
            flush_section()
            current_title = line
            continue
        if current_label:
            current_value.append(line)

    if dori_lines is not None:
        current_rows = dori_rows(dori_lines)
    flush_section()
    return sections


def spec_lines(doc: fitz.Document) -> list[str]:
    collected: list[str] = []
    capture = False
    for page_index in (1, 2):
        for line in page_lines(doc[page_index]):
            if "Technical Specification" in line:
                capture = True
                continue
            if line == "Ordering Information":
                return collected
            if not capture and page_index == 2:
                capture = True
            if capture and is_content_line(line):
                collected.append(line)
    return collected


def page_lines(page: fitz.Page) -> list[str]:
    return [clean_line(line) for line in page.get_text("text").splitlines() if clean_line(line)]


def clean_line(value: str) -> str:
    text = value.replace("\ufb01", "fi").replace("\u00ad", "")
    return re.sub(r"\s+", " ", text).strip()


def is_content_line(line: str) -> bool:
    if line.startswith("Lite AI Series") or line.startswith("www.dahuasecurity.com"):
        return False
    if line.startswith("Rev ") or "Dahua. All rights reserved" in line:
        return False
    return True


def dori_rows(lines: list[str]) -> list[tuple[str, str]]:
    labels = ["Detect", "Observe", "Recognize", "Identify"]
    values = [line for line in lines if line not in labels]
    rows: list[tuple[str, str]] = []
    index = 0
    for label in labels:
        main = values[index] if index < len(values) else ""
        detail = values[index + 1] if index + 1 < len(values) and values[index + 1].startswith("(") else ""
        rows.append((label, normalize_value(f"{main} {detail}")))
        index += 2 if detail else 1
    return rows


def normalize_value(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    value = value.replace(" × ", " x ").replace("–", "-")
    return value


def parse_ordering_rows(doc: fitz.Document) -> list[tuple[str, str, str]]:
    lines = page_lines(doc[2])
    try:
        start = lines.index("Ordering Information")
        end = lines.index("Accessories")
    except ValueError:
        return []
    body = [line for line in lines[start + 1 : end] if is_content_line(line)]
    model_pattern = re.compile(r"^(?:DH-)?S?D49425XBN?-HNR-G$", re.I)
    rows: list[tuple[str, str, str]] = []
    type_parts: list[str] = []
    index = 0
    while index < len(body):
        line = body[index]
        if line in {"Type", "Model", "Description"}:
            index += 1
            continue
        if model_pattern.match(line):
            model = line
            desc_parts: list[str] = []
            index += 1
            while index < len(body) and not model_pattern.match(body[index]) and body[index] != "Accessories":
                if body[index].endswith("-") and index + 1 < len(body):
                    maybe_model = body[index] + body[index + 1]
                    if model_pattern.match(maybe_model):
                        break
                desc_parts.append(body[index])
                index += 1
            rows.append((" ".join(type_parts) or "4MP PTZ Camera", model, normalize_value(" ".join(desc_parts))))
            continue
        if line.endswith("-") and index + 1 < len(body):
            combined = line + body[index + 1]
            if model_pattern.match(combined):
                body[index + 1] = combined
                index += 1
                continue
        if not rows:
            type_parts.append(line)
        index += 1
    return rows


def parse_accessory_rows(doc: fitz.Document) -> list[tuple[str, str]]:
    lines = page_lines(doc[2])
    try:
        start = lines.index("Accessories")
    except ValueError:
        return []
    body = [line for line in lines[start + 1 :] if is_content_line(line)]
    rows: list[tuple[str, str]] = []
    index = 0
    code_pattern = re.compile(r"^(?:PFA|PFB)\d+[A-Z]?|DC12V/3A$", re.I)
    while index < len(body) - 1:
        code = body[index]
        name = body[index + 1]
        if code in {"Accessories", "Included:", "Optional:"}:
            index += 1
            continue
        if code_pattern.match(code) and name not in {"Included:", "Optional:"}:
            rows.append((code, name))
            index += 2
            if len(rows) >= 8:
                break
            continue
        index += 1
    return rows


def crop_page_asset(doc: fitz.Document, *, page_index: int, rect: tuple[float, float, float, float]) -> str:
    pix = doc[page_index].get_pixmap(matrix=fitz.Matrix(3, 3), clip=fitz.Rect(rect), alpha=False)
    encoded = base64.b64encode(pix.tobytes("png")).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def build_full_template_html(
    *,
    context,
    assets: dict[str, str],
    spec_kind: str,
    sections: list[SpecSection],
    ordering_rows: list[tuple[str, str, str]],
    accessory_rows: list[tuple[str, str]],
) -> str:
    section_map = {section.title: section for section in sections}
    pages = [
        page1_html(context=context, assets=assets, spec_kind=spec_kind),
        spec_page_html(
            context=context,
            assets=assets,
            title="Technical Specification",
            sections=pick_sections(section_map, ["Camera", "Lens", "DORI Distance", "PTZ"]),
        ),
        spec_page_html(
            context=context,
            assets=assets,
            title="Technical Specification",
            sections=pick_sections(
                section_map,
                ["General Intelligence", "Artificial Intelligence", "Video", "Audio", "Network"],
            ),
        ),
        spec_page_html(
            context=context,
            assets=assets,
            title="Technical Specification",
            sections=pick_sections(section_map, ["Certification", "Port", "Power", "Environment", "Structure"]),
            ordering_rows=ordering_rows,
            accessory_rows=accessory_rows,
        ),
        drawings_page_html(context=context, assets=assets),
    ]
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>{_CSS}
{FULL_TEMPLATE_CSS}</style>
</head>
<body>
{''.join(pages)}
</body>
</html>"""


def pick_sections(section_map: dict[str, SpecSection], names: Iterable[str]) -> list[SpecSection]:
    return [section_map[name] for name in names if name in section_map]


def page1_html(*, context, assets: dict[str, str], spec_kind: str) -> str:
    series = f'<span class="series-text">{_esc(context.series)}</span>'
    icons = f'<img class="icon-strip-image" src="{assets["icons"]}" alt="Feature icons">' if assets.get("icons") else ""
    onvif = f'<img class="onvif-logo" src="{assets["onvif"]}" alt="ONVIF">' if assets.get("onvif") else ""
    bullets = "".join(f"<li>{_esc(item)}</li>" for item in context.bullets)
    return f"""
<section class="page {spec_kind}">
  <div class="top-header">
    {series}<span class="pipe">|</span><span class="header-model">{_esc(context.model)}</span>
    <img class="dahua-logo" src="{assets.get("dahua", "")}" alt="Dahua Technology">
  </div>
  <div class="title-band"><h1>{_esc(context.model)}</h1><p>{_esc(context.subtitle)}</p></div>
  <div class="hero-grid">
    <div class="visual-col">
      <img class="product-image" src="{assets.get("product", "")}" alt="{_esc(context.model)}">
      {_body_sections_html(context.left_sections)}
    </div>
    <div class="detail-col">
      <ul class="feature-list">{bullets}</ul>
      {icons}
      {_body_sections_html(context.right_sections)}
    </div>
  </div>
  {onvif}
  <div class="footer">www.dahuasecurity.com</div>
</section>
"""


def spec_page_html(
    *,
    context,
    assets: dict[str, str],
    title: str,
    sections: list[SpecSection],
    ordering_rows: list[tuple[str, str, str]] | None = None,
    accessory_rows: list[tuple[str, str]] | None = None,
) -> str:
    cards = "".join(spec_card_html(section) for section in sections)
    if ordering_rows:
        cards += ordering_table_html(ordering_rows)
    if accessory_rows:
        cards += accessory_table_html(accessory_rows)
    return f"""
<section class="page spec-page">
  {mini_header(context=context, assets=assets)}
  <div class="spec-title-band">{_esc(title)}</div>
  <div class="spec-columns">{cards}</div>
  <div class="footer">www.dahuasecurity.com</div>
</section>
"""


def drawings_page_html(*, context, assets: dict[str, str]) -> str:
    return f"""
<section class="page spec-page drawings-page">
  {mini_header(context=context, assets=assets)}
  <div class="spec-title-band">Dimensions and Accessories</div>
  <div class="drawing-layout">
    <section class="drawing-card mounts-card">
      <h3>Mounting Options</h3>
      <img src="{assets.get("mounts", "")}" alt="Mounting options">
    </section>
    <section class="drawing-card dimensions-card">
      <h3>Dimensions (mm [inch])</h3>
      <img src="{assets.get("dimensions", "")}" alt="Dimensions">
    </section>
  </div>
  <p class="notice">Rev 001.001. Design and specifications are subject to change without notice. Pictures are for reference only.</p>
  <div class="footer">www.dahuasecurity.com</div>
</section>
"""


def mini_header(*, context, assets: dict[str, str]) -> str:
    return f"""
  <div class="top-header">
    <span class="series-text">{_esc(context.series)}</span>
    <span class="pipe">|</span>
    <span class="header-model">{_esc(context.model)}</span>
    <img class="dahua-logo" src="{assets.get("dahua", "")}" alt="Dahua Technology">
  </div>
"""


def spec_card_html(section: SpecSection) -> str:
    rows = "".join(
        f"<tr><td>{_esc(label)}</td><td>{_esc(value)}</td></tr>"
        for label, value in section.rows
        if value
    )
    return f'<section class="full-spec-card"><h3>{_esc(section.title)}</h3><table>{rows}</table></section>'


def ordering_table_html(rows: list[tuple[str, str, str]]) -> str:
    body = "".join(
        f"<tr><td>{_esc(kind)}</td><td>{_esc(model)}</td><td>{_esc(desc)}</td></tr>"
        for kind, model, desc in rows
    )
    return (
        '<section class="full-spec-card wide-card ordering-card">'
        "<h3>Ordering Information</h3>"
        "<table><thead><tr><th>Type</th><th>Model</th><th>Description</th></tr></thead>"
        f"<tbody>{body}</tbody></table></section>"
    )


def accessory_table_html(rows: list[tuple[str, str]]) -> str:
    body = "".join(f"<tr><td>{_esc(code)}</td><td>{_esc(name)}</td></tr>" for code, name in rows)
    return (
        '<section class="full-spec-card accessory-card">'
        "<h3>Accessories</h3>"
        f"<table>{body}</table></section>"
    )


FULL_TEMPLATE_CSS = """
.page {
  page-break-after: always;
}
.page:last-child {
  page-break-after: auto;
}
.spec-page {
  padding-bottom: 30pt;
}
.spec-title-band {
  margin: 0 -36pt 14pt;
  height: 34pt;
  padding: 8pt 36pt 0;
  background: #2b70b7;
  color: #fff;
  font-size: 17pt;
  font-weight: 300;
}
.spec-columns {
  column-count: 2;
  column-gap: 18pt;
}
.full-spec-card,
.drawing-card {
  break-inside: avoid;
  margin: 0 0 7pt;
}
.full-spec-card h3,
.drawing-card h3 {
  margin: 0;
  padding: 4pt 6pt;
  background: #cfd3d6;
  color: #222;
  font-size: 8.2pt;
  line-height: 1;
}
.full-spec-card table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: 6.4pt;
  line-height: 1.18;
}
.full-spec-card td,
.full-spec-card th {
  border: 0.7pt solid #fff;
  background: #eeeeef;
  padding: 3pt 4pt;
  vertical-align: top;
  overflow-wrap: anywhere;
}
.full-spec-card th {
  background: #dfe2e4;
  font-weight: 700;
  text-align: left;
}
.full-spec-card td:first-child {
  width: 38%;
  color: #4d4d4d;
}
.ordering-card table {
  font-size: 5.8pt;
}
.ordering-card td:first-child {
  width: 20%;
}
.ordering-card td:nth-child(2) {
  width: 31%;
}
.wide-card {
  column-span: all;
}
.drawing-layout {
  display: grid;
  grid-template-columns: 286pt 250pt;
  column-gap: 17pt;
  align-items: start;
}
.drawing-card img {
  display: block;
  width: 100%;
  height: auto;
  border: 0.7pt solid #ddd;
  border-top: 0;
}
.dimensions-card img {
  width: 225pt;
  margin: 0 auto;
}
.notice {
  position: absolute;
  left: 36pt;
  right: 36pt;
  bottom: 42pt;
  margin: 0;
  color: #777;
  font-size: 5.6pt;
}
"""


if __name__ == "__main__":
    main()
