from __future__ import annotations

import base64
import html
import mimetypes
import re
from pathlib import Path

import fitz
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = Path(r"C:\Users\Admin\Downloads\DH_SD49425XB_HNR_AJ_Datasheet")
MARKDOWN_PATH = SOURCE_DIR / "DH-SD49425XB-HNR-AJ_Datasheet.md"
REFERENCE_PDF = Path(r"C:\Users\Admin\Downloads\DH-SD49425XB-HNR-AJ_Datasheet.pdf")
OUT_DIR = ROOT / "tmp" / "datasheet_template_demo"
LOGO_DIR = OUT_DIR / "logo_crops"
HTML_PATH = OUT_DIR / "DH-SD49425XB-HNR-AJ_template_clone.html"
PDF_PATH = OUT_DIR / "DH-SD49425XB-HNR-AJ_template_clone.pdf"


def repair_text(value: str) -> str:
    replacements = {
        "Dahuaâ€™s": "Dahua's",
        "â€™": "'",
        "â€“": "-",
        "â‰¤": "<=",
        "Â°C": "\u00b0C",
        "Â°F": "\u00b0F",
        "Â°": "\u00b0",
        "Â·": "\u2022",
        "Ã—": "x",
        "Î¦": "\u03a6",
        "Darhua": "Dahua",
    }
    for bad, good in replacements.items():
        value = value.replace(bad, good)
    return value


def compact(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def esc(value: str) -> str:
    return html.escape(compact(value))


def line_match(text: str, pattern: str, default: str = "") -> str:
    match = re.search(pattern, text, re.M)
    return match.group(1).strip() if match else default


def block_match(text: str, pattern: str, default: str = "") -> str:
    match = re.search(pattern, text, re.M | re.S)
    return match.group(1).strip() if match else default


DATA_URI_CACHE: dict[Path, str] = {}


def data_uri(path: Path) -> str:
    path = path.resolve()
    cached = DATA_URI_CACHE.get(path)
    if cached:
        return cached
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    uri = f"data:{mime};base64,{encoded}"
    DATA_URI_CACHE[path] = uri
    return uri


def rewrite_table_images(table_html: str) -> str:
    def replace(match: re.Match[str]) -> str:
        return f'src="{data_uri(SOURCE_DIR / "images" / match.group(1))}"'

    return re.sub(r'src="images/([^"]+)"', replace, table_html)


def extract_sections(text: str) -> dict[str, str]:
    spec_area = block_match(text, r"Technical Specification\s*(.*?)\s*##\s+Accessories")
    sections: dict[str, str] = {}
    for match in re.finditer(
        r"(?:^|\n)([A-Za-z][A-Za-z0-9 /.+()\-]*?)\s*\n\s*(<table>.*?</table>)",
        spec_area,
        re.S,
    ):
        label = compact(match.group(1))
        table = rewrite_table_images(match.group(2))
        table = table.replace("<table>", '<table class="spec-table">', 1)
        sections[label] = table
    return sections


def split_table_rows(table_html: str, first_count: int) -> tuple[str, str]:
    rows = re.findall(r"<tr>.*?</tr>", table_html, re.S)
    open_tag = '<table class="spec-table">'
    first = open_tag + "".join(rows[:first_count]) + "</table>"
    rest = open_tag + "".join(rows[first_count:]) + "</table>"
    return first, rest


def section_html(title: str, table_html: str, *, class_name: str = "") -> str:
    extra = f" {class_name}" if class_name else ""
    return f'<section class="spec-section{extra}"><h2>{esc(title)}</h2>{table_html}</section>'


def image_tag(path: Path, class_name: str, alt: str = "") -> str:
    return f'<img class="{class_name}" src="{data_uri(path)}" alt="{html.escape(alt)}">'


def crop_reference_logo(doc: fitz.Document, page_index: int, rect: tuple[float, float, float, float], name: str) -> Path:
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    path = LOGO_DIR / name
    page = doc[page_index]
    pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), clip=fitz.Rect(rect), alpha=False)
    pix.save(path)
    return path


def reference_logo_assets() -> dict[str, str]:
    if not REFERENCE_PDF.exists():
        return {}

    with fitz.open(REFERENCE_PDF) as doc:
        assets = {
            "dahua_top": crop_reference_logo(doc, 0, (464, 12, 580, 53), "dahua_top.png"),
            "onvif": crop_reference_logo(doc, 0, (516, 728, 588, 762), "onvif.png"),
            "dahua_bottom": crop_reference_logo(doc, 3, (472, 716, 587, 754), "dahua_bottom.png"),
        }
    return {name: data_uri(path) for name, path in assets.items()}


def accessory_cards(accessories_block: str, limit: int = 9) -> str:
    cards: list[str] = []
    for img, code, desc in re.findall(
        r"!\[\]\(([^)]+)\)\s*\n([^\n]+?)\s*\n([^\n]+?)(?=\n\n|$)",
        accessories_block,
        re.S,
    ):
        code_text = compact(code)
        desc_text = compact(desc)
        if not code_text or not desc_text:
            continue
        cards.append(
            "<div class=\"acc-card\">"
            f"<img src=\"{data_uri(SOURCE_DIR / img)}\" alt=\"{esc(code_text)}\">"
            f"<strong>{esc(code_text)}</strong>"
            f"<span>{esc(desc_text)}</span>"
            "</div>"
        )
        if len(cards) >= limit:
            break
    if not cards:
        return ""
    included = cards[0]
    optional = "".join(cards[1:])
    return (
        '<div class="subhead">Included:</div>'
        f'<div class="acc-grid included-grid">{included}</div>'
        '<div class="subhead optional-head">Optional:</div>'
        f'<div class="acc-grid">{optional}</div>'
    )


def accessory_model_table() -> str:
    rows = [
        ("PFB305W", "Wall Mount"),
        ("PFA111", "Mount Adapter"),
        ("DC12V/3A", "Power Adapter"),
        ("PFA140", "Power Box"),
        ("PFB300C", "Ceiling Mount"),
        ("PFA120", "Water-proof Junction Box"),
        ("PFA150", "Pole Mount"),
        ("PFA151", "Corner Mount"),
        ("PFB303S", "Parapet Mount"),
    ]
    body = "".join(f"<tr><td>{esc(model)}</td><td>{esc(desc)}</td></tr>" for model, desc in rows)
    return (
        '<table class="spec-table compact-table">'
        "<tr><td>Model</td><td>Description</td></tr>"
        f"{body}</table>"
    )


def render() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    text = repair_text(MARKDOWN_PATH.read_text(encoding="utf-8"))
    logos = reference_logo_assets()
    model = line_match(text, r"^#\s+([^\n]+)$", "DH-SD49425XB-HNR-AJ")
    title = line_match(text, r"^##\s+([^\n]+)$", "4MP 25x Starlight IR 4G PTZ AI Network Camera")
    intro = block_match(text, r"</details>\s*(.*?)\s*##\s+System Overview")
    overview = block_match(text, r"##\s+System Overview\s*(.*?)\s*###\s+Functions")
    functions_block = block_match(text, r"###\s+Functions\s*(.*?)\s*Technical Specification")
    accessories_block = block_match(text, r"##\s+Accessories\s*(.*?)\s*Dimensions")
    sections = extract_sections(text)

    image_refs = re.findall(r"!\[\]\(([^)]+)\)", text)
    product_img = SOURCE_DIR / image_refs[0]
    icon_refs = image_refs[1:8]
    icon_strip = "".join(
        f'<img src="{data_uri(SOURCE_DIR / ref)}" alt="feature icon">'
        for ref in icon_refs
    )

    feature_items = [
        line.lstrip("\u2022\u00b7 ").strip()
        for line in functions_block.splitlines()
        if line.strip().startswith(("\u2022", "\u00b7"))
    ]
    feature_list = "".join(f"<li>{esc(item)}</li>" for item in feature_items)

    function_items: list[tuple[str, str]] = []
    parts = re.split(r"^###\s+(.+)$", functions_block, flags=re.M)
    for i in range(1, len(parts), 2):
        heading = parts[i].strip()
        body = re.sub(r"!\[\]\([^)]+\)", "", parts[i + 1])
        body = "\n".join(
            line for line in body.splitlines()
            if not line.strip().startswith(("\u2022", "\u00b7"))
        )
        body = compact(body)
        if heading and body:
            function_items.append((heading, body))

    left_functions = function_items[:3]
    right_functions = function_items[3:]
    left_function_html = "".join(
        f'<section class="body-section"><h3>{esc(name)}</h3><p>{esc(body)}</p></section>'
        for name, body in left_functions
    )
    right_function_html = "".join(
        f'<section class="body-section"><h3>{esc(name)}</h3><p>{esc(body)}</p></section>'
        for name, body in right_functions
    )

    network_first, network_rest = split_table_rows(sections["Network"], 2)

    page2_left = '<div class="main-spec-title">Technical Specification</div>' + "".join(
        section_html(name, sections[name])
        for name in ["Camera", "Lens", "PTZ"]
    )
    page2_right = "".join(
        [
            section_html("General Intelligence", sections["General Intelligence"], class_name="tight"),
            section_html("Artificial Intelligence", sections["Artificial Intelligence"], class_name="tight"),
            section_html("Video", sections["Video"], class_name="video-table tight"),
            section_html("Audio", sections["Audio"], class_name="tight"),
            section_html("Network", network_first, class_name="tight"),
        ]
    )
    page3_left = "".join(
        [
            section_html("", network_rest, class_name="continued tight"),
            section_html("Certification", sections["Certification"], class_name="tight"),
            section_html("Port", sections["Port"], class_name="tight"),
            section_html("Power", sections["Power"], class_name="tight"),
            section_html("Environment", sections["Environment"], class_name="tight"),
            section_html("Structure", sections["Structure"], class_name="tight"),
            section_html("Ordering Information", sections["Ordering Information"], class_name="ordering tight"),
        ]
    )

    cards = accessory_cards(accessories_block)
    mounting_img = SOURCE_DIR / "images" / "284067b2668ae4e1217f17a6bb649441aee032384a73143061e16b677ad31a7d.jpg"
    dimensions_img = SOURCE_DIR / "images" / "ccbe9d8579ef1f8e4946847faf7b7c2fd02a3264002856d53683da3c5bf2a22f.jpg"

    html_doc = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>{esc(model)} Dahua Clone Template</title>
<style>
@page {{ size: Letter; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{
  background: #fff;
  color: #222;
  font-family: Arial, Helvetica, sans-serif;
  font-size: 6.4pt;
  line-height: 1.24;
}}
.page {{
  position: relative;
  width: 612pt;
  height: 792pt;
  overflow: hidden;
  page-break-after: always;
  padding: 21pt 35pt 22pt;
  background: white;
}}
.page:last-child {{ page-break-after: auto; }}
.top-header {{
  height: 34pt;
  display: flex;
  align-items: flex-start;
  gap: 7pt;
  color: #111;
  font-size: 7.2pt;
}}
.series {{ color: #2371b7; }}
.pipe {{ color: #888; }}
.brand-logo {{
  margin-left: auto;
  margin-top: -5pt;
  color: #d71920;
  font-size: 27pt;
  font-weight: 800;
  font-style: italic;
  line-height: 0.8;
  letter-spacing: -2pt;
}}
.brand-logo small {{
  display: block;
  color: #777;
  font-size: 4.8pt;
  letter-spacing: 0;
  text-align: right;
  margin-top: -2pt;
  font-style: normal;
}}
.brand-logo-img {{
  margin-left: auto;
  margin-top: 0;
  width: 78pt;
  height: auto;
  object-fit: contain;
  display: block;
}}
.blue-line {{
  height: 3pt;
  background: #2b70b7;
  margin-bottom: 7pt;
}}
.title-band {{
  margin: 0 -35pt 14pt;
  height: 65pt;
  padding: 12pt 35pt 0;
  background: #2b70b7;
  color: white;
}}
.title-band h1 {{
  margin: 0 0 4pt;
  font-size: 19.5pt;
  line-height: 1;
  font-weight: 400;
  letter-spacing: 0;
}}
.title-band p {{
  margin: 0;
  font-size: 8.4pt;
}}
.p1-grid {{
  display: grid;
  grid-template-columns: 267pt 250pt;
  column-gap: 18pt;
}}
.product {{
  display: block;
  width: 128pt;
  max-height: 168pt;
  object-fit: contain;
  margin: 0 auto 7pt;
}}
p {{ margin: 0 0 6pt; }}
.intro-text {{ color: #555; }}
.feature-list {{
  margin: 4pt 0 8pt 8pt;
  padding: 0;
  color: #4d4d4d;
  font-size: 6.7pt;
  line-height: 1.52;
}}
.icon-strip {{
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 3pt;
  margin: 3pt 0 8pt;
}}
.icon-strip img {{
  width: 29pt;
  height: 23pt;
  object-fit: contain;
}}
.body-section {{
  margin-bottom: 6pt;
}}
.body-section h2,
.body-section h3 {{
  margin: 0 0 2.6pt;
  color: #111;
  font-weight: 700;
  font-size: 7.05pt;
}}
.body-section h3 {{
  color: #2b70b7;
  font-size: 6.75pt;
}}
.body-section p {{
  color: #4d4d4d;
  font-size: 6.9pt;
  line-height: 1.42;
}}
.p1-grid .intro-text,
.p1-grid .body-section p {{
  font-size: 7.25pt;
  line-height: 1.47;
}}
.p1-grid .body-section h2 {{
  font-size: 7.35pt;
}}
.p1-grid .body-section h3 {{
  font-size: 7pt;
}}
.footer {{
  position: absolute;
  left: 0;
  right: 0;
  bottom: 13pt;
  border-top: 1.6pt solid #2b70b7;
  text-align: center;
  color: #7a7a7a;
  font-size: 4.8pt;
  padding-top: 4pt;
}}
.onvif {{
  position: absolute;
  right: 39pt;
  bottom: 28pt;
  color: #1d5fae;
  font-size: 12pt;
  letter-spacing: 0.5pt;
  font-weight: 700;
}}
.onvif-logo {{
  position: absolute;
  right: 36pt;
  bottom: 26pt;
  width: 54pt;
  height: auto;
  object-fit: contain;
}}
.spec-grid {{
  display: grid;
  grid-template-columns: 269pt 269pt;
  column-gap: 14pt;
}}
.spec-section {{
  margin-bottom: 4.4pt;
  break-inside: avoid;
}}
.spec-section h2 {{
  margin: 0;
  padding: 2.2pt 4pt;
  background: #cfd3d6;
  color: #111;
  font-size: 5.8pt;
  line-height: 1;
  font-weight: 700;
}}
.main-spec-title {{
  margin: 0;
  padding: 2.2pt 4pt;
  background: #cfd3d6;
  color: #111;
  font-size: 5.8pt;
  line-height: 1;
  font-weight: 700;
  border-bottom: 0.7pt solid #fff;
}}
.spec-section.continued h2 {{
  display: none;
}}
.spec-table {{
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: 6.65pt;
  line-height: 1.24;
}}
.spec-table td {{
  border: 0.7pt solid #fff;
  background: #eeeeef;
  padding: 3.25pt 3.6pt;
  vertical-align: top;
  overflow-wrap: anywhere;
}}
.spec-table td:first-child {{
  width: 35%;
  color: #333;
}}
.tight .spec-table {{
  font-size: 6.15pt;
  line-height: 1.2;
}}
.tight .spec-table td {{
  padding: 2.45pt 3pt;
}}
.video-table .spec-table {{
  font-size: 5.65pt;
  line-height: 1.15;
}}
.video-table .spec-table td {{
  padding: 1.95pt 2.35pt;
}}
.ordering .spec-table {{
  font-size: 5.35pt;
}}
.page3-right .spec-section {{
  margin-bottom: 7pt;
}}
.compact-table {{
  font-size: 5.55pt;
}}
.accessories-title {{
  margin: 6pt 0 4pt;
  padding: 2.2pt 4pt;
  background: #cfd3d6;
  font-size: 5.8pt;
  font-weight: 700;
}}
.subhead {{
  font-size: 6pt;
  font-weight: 700;
  margin: 4pt 0 3pt;
}}
.optional-head {{
  margin-top: 6pt;
}}
.acc-grid {{
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  column-gap: 12pt;
  row-gap: 6pt;
  align-items: start;
}}
.included-grid {{
  margin-bottom: 1pt;
}}
.acc-card {{
  text-align: center;
  min-height: 54pt;
  font-size: 4.8pt;
  color: #555;
}}
.acc-card img {{
  width: 37pt;
  height: 34pt;
  object-fit: contain;
  display: block;
  margin: 0 auto 2pt;
}}
.acc-card strong {{
  display: block;
  color: #222;
  font-size: 5pt;
  line-height: 1;
}}
.acc-card span {{
  display: block;
  line-height: 1.08;
}}
.mounting-img {{
  width: 268pt;
  height: auto;
  object-fit: contain;
  display: block;
}}
.dimensions-bar {{
  margin: 20pt 0 7pt;
  width: 268pt;
  padding: 2.2pt 4pt;
  background: #cfd3d6;
  font-size: 5.8pt;
  font-weight: 700;
}}
.dimension-img {{
  width: 170pt;
  height: auto;
  display: block;
  margin-left: 45pt;
}}
.bottom-logo {{
  position: absolute;
  right: 35pt;
  bottom: 34pt;
  color: #d71920;
  font-size: 31pt;
  font-weight: 800;
  font-style: italic;
  line-height: 0.8;
  letter-spacing: -2pt;
}}
.bottom-logo-img {{
  position: absolute;
  right: 35pt;
  bottom: 34pt;
  width: 90pt;
  height: auto;
  object-fit: contain;
}}
.bottom-logo small {{
  display: block;
  color: #777;
  font-size: 5pt;
  text-align: right;
  letter-spacing: 0;
  font-style: normal;
  margin-top: -2pt;
}}
.rev-note {{
  position: absolute;
  left: 35pt;
  right: 160pt;
  bottom: 33pt;
  color: #999;
  font-size: 4.5pt;
  line-height: 1.2;
}}
</style>
</head>
<body>
<section class="page">
  <div class="top-header"><span class="series">Lite AI Series</span><span class="pipe">|</span><span>{esc(model)}</span><img class="brand-logo-img" src="{logos.get("dahua_top", "")}" alt="Dahua Technology"></div>
  <div class="title-band"><h1>{esc(model)}</h1><p>{esc(title)}</p></div>
  <div class="p1-grid">
    <div>
      {image_tag(product_img, "product", "Product image")}
      <p class="intro-text">{esc(intro)}</p>
      <section class="body-section"><h2>System Overview</h2><p>{esc(overview)}</p></section>
      <section class="body-section"><h2>Functions</h2></section>
      {left_function_html}
    </div>
    <div>
      <ul class="feature-list">{feature_list}</ul>
      <div class="icon-strip">{icon_strip}</div>
      {right_function_html}
    </div>
  </div>
  <img class="onvif-logo" src="{logos.get("onvif", "")}" alt="ONVIF">
  <div class="footer">www.dahuasecurity.com</div>
</section>

<section class="page">
  <div class="top-header"><span class="series">Lite AI Series</span><span class="pipe">|</span><span>{esc(model)}</span></div>
  <div class="blue-line"></div>
  <div class="spec-grid"><div>{page2_left}</div><div>{page2_right}</div></div>
  <div class="footer">www.dahuasecurity.com</div>
</section>

<section class="page">
  <div class="top-header"><span class="series">Lite AI Series</span><span class="pipe">|</span><span>{esc(model)}</span></div>
  <div class="blue-line"></div>
  <div class="spec-grid">
    <div>{page3_left}</div>
    <div class="page3-right">
      {accessory_model_table()}
      <div class="accessories-title">Accessories</div>
      {cards}
    </div>
  </div>
  <div class="footer">www.dahuasecurity.com</div>
</section>

<section class="page">
  <div class="top-header"><span class="series">Lite AI Series</span><span class="pipe">|</span><span>{esc(model)}</span></div>
  <div class="blue-line"></div>
  {image_tag(mounting_img, "mounting-img", "Mounting combinations")}
  <div class="dimensions-bar">Dimensions (mm [inch])</div>
  {image_tag(dimensions_img, "dimension-img", "Dimensions")}
  <div class="rev-note">Rev 001.001 &nbsp;&nbsp;&nbsp; Copyright 2019 Dahua. All rights reserved. Design and specifications are subject to change without notice. Pictures in the document are for reference only, and the actual product shall prevail.</div>
  <img class="bottom-logo-img" src="{logos.get("dahua_bottom", "")}" alt="Dahua Technology">
  <div class="footer">www.dahuasecurity.com</div>
</section>
</body>
</html>"""

    HTML_PATH.write_text(html_doc, encoding="utf-8")

    fallback_browser = Path(
        r"C:\Users\Admin\AppData\Local\ms-playwright\chromium_headless_shell-1208"
        r"\chrome-headless-shell-win64\chrome-headless-shell.exe"
    )
    with sync_playwright() as playwright:
        executable = fallback_browser if fallback_browser.exists() else Path(playwright.chromium.executable_path)
        browser = playwright.chromium.launch(executable_path=str(executable), headless=True)
        page = browser.new_page(viewport={"width": 816, "height": 1056})
        page.set_content(html_doc, wait_until="load")
        page.emulate_media(media="print")
        page.pdf(
            path=str(PDF_PATH),
            format="Letter",
            print_background=True,
            prefer_css_page_size=True,
            margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
        )
        browser.close()

    print(PDF_PATH)
    print(HTML_PATH)
    print(f"images={len(DATA_URI_CACHE)}")


if __name__ == "__main__":
    render()
