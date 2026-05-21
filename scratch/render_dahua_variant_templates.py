from __future__ import annotations

import base64
import html
import mimetypes
import ssl
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request
from urllib.request import urlopen

import fitz
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "tmp" / "datasheet_template_demo"
ASSET_DIR = OUT_DIR / "dahua_variant_assets"
HTML_PATH = OUT_DIR / "dahua_variant_template_preview.html"
PDF_PATH = OUT_DIR / "dahua_variant_template_preview.pdf"


@dataclass(frozen=True)
class Crop:
    name: str
    page: int
    rect: tuple[float, float, float, float]


@dataclass(frozen=True)
class Variant:
    slug: str
    url: str
    series_text: str
    series_logo_crop: Crop | None
    model: str
    subtitle: str
    kind: str
    product_crop: Crop
    icon_crop: Crop | None
    onvif_crop: Crop | None
    extra_logo_crop: Crop | None
    bullets: tuple[str, ...]
    left_sections: tuple[tuple[str, str], ...]
    right_sections: tuple[tuple[str, str], ...]
    tables: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()


DATA_URI_CACHE: dict[Path, str] = {}


def esc(value: str) -> str:
    return html.escape(" ".join(str(value or "").split()))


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


def download_pdf(variant: Variant) -> Path:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    path = ASSET_DIR / f"{variant.slug}.pdf"
    if path.exists() and path.stat().st_size > 0:
        return path
    request = Request(variant.url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=60, context=ssl._create_unverified_context()) as response:
        path.write_bytes(response.read())
    return path


def crop_pdf_asset(pdf_path: Path, crop: Crop, *, scale: float = 3.0) -> Path:
    path = ASSET_DIR / f"{pdf_path.stem}_{crop.name}.png"
    if path.exists() and path.stat().st_size > 0:
        return path
    with fitz.open(pdf_path) as doc:
        page = doc[crop.page]
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=fitz.Rect(crop.rect), alpha=False)
        pix.save(path)
    return path


def dahua_logo_crop() -> Crop:
    return Crop("dahua_logo", 0, (464, 12, 580, 54))


def variant_assets(variant: Variant) -> dict[str, str]:
    pdf_path = download_pdf(variant)
    crops = {
        "dahua": dahua_logo_crop(),
        "product": variant.product_crop,
    }
    if variant.series_logo_crop:
        crops["series_logo"] = variant.series_logo_crop
    if variant.icon_crop:
        crops["icons"] = variant.icon_crop
    if variant.onvif_crop:
        crops["onvif"] = variant.onvif_crop
    if variant.extra_logo_crop:
        crops["extra_logo"] = variant.extra_logo_crop
    return {key: data_uri(crop_pdf_asset(pdf_path, crop)) for key, crop in crops.items()}


def table_html(title: str, rows: tuple[tuple[str, str], ...]) -> str:
    body = "".join(f"<tr><td>{esc(label)}</td><td>{esc(value)}</td></tr>" for label, value in rows)
    return f'<section class="spec-card"><h3>{esc(title)}</h3><table>{body}</table></section>'


def body_section_html(sections: tuple[tuple[str, str], ...]) -> str:
    return "".join(
        f'<section class="body-section"><h3>{esc(title)}</h3><p>{esc(body)}</p></section>'
        for title, body in sections
    )


def header_html(variant: Variant, assets: dict[str, str]) -> str:
    if variant.series_logo_crop:
        series = f'<img class="series-logo" src="{assets["series_logo"]}" alt="{esc(variant.series_text)}">'
    else:
        series = f'<span class="series-text">{esc(variant.series_text)}</span>'
    return (
        '<div class="top-header">'
        f"{series}<span class=\"pipe\">|</span><span class=\"header-model\">{esc(variant.model)}</span>"
        f'<img class="dahua-logo" src="{assets["dahua"]}" alt="Dahua Technology">'
        "</div>"
    )


def render_variant_page(variant: Variant) -> str:
    assets = variant_assets(variant)
    bullets = "".join(f"<li>{esc(item)}</li>" for item in variant.bullets)
    icon_strip = f'<img class="icon-strip-image" src="{assets["icons"]}" alt="Feature icons">' if "icons" in assets else ""
    onvif = f'<img class="onvif-logo" src="{assets["onvif"]}" alt="ONVIF">' if "onvif" in assets else ""
    extra_logo = (
        f'<img class="extra-series-logo" src="{assets["extra_logo"]}" alt="{esc(variant.series_text)}">'
        if "extra_logo" in assets
        else ""
    )
    tables = "".join(table_html(title, rows) for title, rows in variant.tables)
    page_class = f"page {variant.kind}"
    return f"""
<section class="{page_class}">
  {header_html(variant, assets)}
  <div class="title-band"><h1>{esc(variant.model)}</h1><p>{esc(variant.subtitle)}</p></div>
  <div class="hero-grid">
    <div class="visual-col">
      <img class="product-image" src="{assets["product"]}" alt="{esc(variant.model)}">
      {extra_logo}
      {body_section_html(variant.left_sections)}
    </div>
    <div class="detail-col">
      <ul class="feature-list">{bullets}</ul>
      {icon_strip}
      {body_section_html(variant.right_sections)}
      {tables}
    </div>
  </div>
  {onvif}
  <div class="footer">www.dahuasecurity.com</div>
</section>
"""


VARIANTS: tuple[Variant, ...] = (
    Variant(
        slug="wizsense_sd5a432xa_hnr",
        url="https://www.dahuasecurity.com/asset/upload/uploads/soft/20220209/SD5A432XA-HNR_datasheet_20220209.pdf",
        series_text="WizSense",
        series_logo_crop=Crop("wizsense_header", 0, (35, 20, 116, 38)),
        model="DH-SD5A432XA-HNR",
        subtitle="4MP 32x Starlight IR WizSense Network PTZ Camera",
        kind="camera-page",
        product_crop=Crop("product", 0, (118, 133, 232, 294)),
        icon_crop=Crop("icons", 0, (318, 268, 552, 305)),
        onvif_crop=None,
        extra_logo_crop=Crop("wizsense_inline_v2", 0, (218, 296, 301, 318)),
        bullets=(
            '1/2.8" 4Megapixel STARVIS CMOS',
            "Powerful 32x optical zoom",
            "Max. 25/30 fps@4M",
            "IR distance up to 175 m",
            "Deep-learning-based auto tracking and perimeter protection",
            "SMD PLUS",
            "PoE+",
            "IP67, IK10",
            "Face Detection",
        ),
        left_sections=(
            (
                "System Overview",
                "Featuring powerful optical zoom and accurate pan/tilt/zoom performance, this camera provides an all-in-one solution for capturing long distance video surveillance for outdoor applications. Together with infrared illumination and Starlight Technology, the camera is suitable for dark, low-light applications. The series combines a day/night mechanical IR cut filter for the highest image quality in variable lighting conditions.",
            ),
            (
                "Functions",
                "Perimeter Protection automatically filters out false alarms caused by animals, rustling leaves and bright lights. It enables the system to act on secondary recognition for targets and improve alarm accuracy.",
            ),
            (
                "Starlight+ Technology",
                "For challenging low-light applications, Dahua Starlight Ultra-low Light Technology offers best-in-class light sensitivity, capturing color detail in low light down to 0.005 lux. The camera uses a set of optical features to balance light throughout the scene.",
            ),
            (
                "PFA Technology",
                "PFA technology has innovatively introduced new methods of judgment to ensure the accuracy and predictability of the direction of subject distance adjustment. The result is a set of advanced focusing algorithms that substantially improve user experience.",
            ),
        ),
        right_sections=(
            (
                "SMD PLUS",
                "With deep-learning algorithm, Dahua SMD PLUS filters the motion detection alarm triggered by non-concerned targets and recognizes human and vehicle effectively, sending alarms when human and vehicles intrude.",
            ),
            (
                "Wide Dynamic Range",
                "The camera achieves vivid images, even in the most intense contrast lighting conditions, using industry-leading wide dynamic range technology. For applications with both bright and low lighting conditions that change quickly, True WDR optimizes both areas at the same time.",
            ),
            (
                "Auto-tracking",
                "This feature controls the pan/tilt/zoom actions of the camera to automatically track an object in motion and keep it in the scene. Tracking action can be triggered manually or automatically by defined rules.",
            ),
            (
                "Smart H.265+",
                "Smart H.265+ is an optimized implementation of the H.265 codec that uses scene-adaptive encoding, dynamic GOP, dynamic ROI and flexible multi-frame reference structure to reduce bit rate and storage requirements.",
            ),
        ),
    ),
    Variant(
        slug="essential_ls550ucm_ef",
        url="https://material.dahuasecurity.com/uploads/soft/20221020/DHI-LS550UCM-EF_Datasheet_2022.10.pdf",
        series_text="Essential Series",
        series_logo_crop=None,
        model="DHI-LS550UCM-EF",
        subtitle="55'' FHD Video Wall Display Unit (Ultra Narrow Bezel 3.5mm)",
        kind="monitor-page",
        product_crop=Crop("product", 0, (42, 151, 294, 320)),
        icon_crop=Crop("icons", 0, (318, 391, 558, 421)),
        onvif_crop=None,
        extra_logo_crop=None,
        bullets=(
            "Industrial level ADS LCD panel, suitable for continuous 24h/7 operation",
            "Ultra-narrow 3.5mm bezel-to-bezel design",
            "Anti-glare panel, vivid and memorable image quality",
            "Factory calibration technology for high color uniformity",
            "Built-in 3D noise reduction system and picture splicing function",
            "Abundant interfaces HDMI, DVI, VGA, BNC, USB, supporting HDMI daisy chain",
            "Infrared, RS232 dual mode, supporting remote control by computer",
            "Professional thermal design to extend device lifespan",
            "Built-in power, low energy consumption, ultra-quiet",
            "Modular structure design, multiple installation modes",
        ),
        left_sections=(),
        right_sections=(),
        tables=(
            (
                "Technical Specification",
                (
                    ("Model", "DHI-LS550UCM-EF"),
                    ("Diagonal Size", "55'' (16:9)"),
                    ("Panel Type", "ADS"),
                    ("Resolution", "1920 x 1080 (FHD)"),
                    ("Bezel Width", "2.3mm (T/L), 1.2mm (B/R)"),
                    ("Brightness", "500 cd/m2"),
                    ("Contrast Ratio", "1200:1"),
                    ("Pixel Density", "40dpi"),
                    ("Viewing Angle", "H178, V178"),
                    ("Response Time", "8ms"),
                    ("Color Depth", "8bit (16.7M)"),
                    ("Color Temperature", "10,000K"),
                    ("Surface Treatment", "Haze 25%, 3H"),
                    ("MTBF", "50,000h"),
                    ("Input", "CVBS(BNC)x1, VGA(D-Sub)x1, DVI-Dx1, HDMIx1, RS232x1, USBx2"),
                    ("Output", "CVBS(BNC)x1, RS232x1, HDMIx2, VGAx1, Audiox1"),
                ),
            ),
            (
                "General",
                (
                    ("Power Supply", "AC100V-AC240V, 50/60 Hz"),
                    ("Power Consumption (Standby)", "<0.5W"),
                    ("Power Consumption (Typical)", "175W"),
                    ("Power Consumption (Max.)", "195W"),
                    ("Energy Efficiency Class (EU)", "G"),
                    ("Installation Mode", "Floor-standing, wall-mounted"),
                    ("VESA", "600 x 400mm, M6"),
                    ("Control Mode", "Infrared, RS232 dual mode"),
                    ("Gross Weight", "34.3kg"),
                    ("Net Weight", "27kg"),
                    ("Product Dimension", "1213.7mm x 684.5mm x 121.8mm"),
                    ("Package Dimension", "1360mm x 945mm x 280mm"),
                    ("Operating Temperature", "0 C - +40 C"),
                    ("Humidity", "10%RH-80%RH, non-condensing"),
                ),
            ),
        ),
    ),
    Variant(
        slug="cooper_xvr1b04_08",
        url="https://www.dahuasecurity.com/asset/upload/uploads/soft/20201030/DH-XVR1B04-08_datasheet_20201027.pdf",
        series_text="Cooper Series",
        series_logo_crop=None,
        model="DH-XVR1B04/08",
        subtitle="4/8 Channel Penta-brid 1080N/720P Cooper 1U Digital Video Recorder",
        kind="recorder-page",
        product_crop=Crop("product", 0, (70, 210, 282, 305)),
        icon_crop=Crop("icons", 0, (327, 289, 547, 382)),
        onvif_crop=Crop("onvif_v2", 0, (515, 722, 585, 754)),
        extra_logo_crop=None,
        bullets=(
            "H.265+/H.265 dual-stream video compression",
            "Supports HDCVI/AHD/TVI/CVBS/IP video inputs",
            "Max 5/10 channels IP camera inputs, each channel up to 2MP/6MP",
            "Max 20/40Mbps incoming bandwidth",
            "Long transmission distance over coax cable",
            "Supports 1 SATA HDD, up to 6TB",
        ),
        left_sections=(
            (
                "System Overview",
                "Dahua Cooper Series XVR is designed as a full compatibility product, providing the simplicity of analog systems with lower system cost, simple installation and use of existing cable. With Smart H.265+/H.265, the series improves encoding efficiency and saves bandwidth and storage cost.",
            ),
            (
                "Functions",
                "Smart H.265+ can reduce up to 90% bit rate and storage requirements compared with H.264 without requiring investment in new cameras.",
            ),
            (
                "HDCVI/AHD/TVI/CVBS/IP Auto-detect",
                "The XVR can automatically recognize the signal of front-camera without any setting. It makes operation more friendly and convenient for mixed analog and IP deployments.",
            ),
            (
                "IPC Input Supported",
                "XVR1B04 supports up to 2MP IPC input, and XVR1B08 supports up to 6MP IPC input, extending existing coaxial systems with network camera input.",
            ),
        ),
        right_sections=(
            (
                "Coaxial Audio/Upgrade/Alarm",
                "The integrated design reduces wiring troubles, making installation more cost-effective and convenient for deployment and maintenance.",
            ),
            (
                "Long Distance Transmission",
                "The HDCVI system supports long distance transmission over coaxial cable and UTP, max. 800m for 1080P and 1200m for 720P.",
            ),
            (
                "Smart Search",
                "This function helps users find motion detection video quickly by drawing a region during playback. It is useful when an emergency occurs and operators need rapid evidence review.",
            ),
            (
                "Perfect Image Quality",
                "High performance chip provides perfect image quality with better color reproduction for analog and IP video inputs.",
            ),
            (
                "P2P",
                "Monitor anytime and anywhere, with convenient remote device management.",
            ),
        ),
    ),
)


def html_document() -> str:
    pages = "\n".join(render_variant_page(variant) for variant in VARIANTS)
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Dahua Variant Template Preview</title>
<style>
@page {{ size: Letter; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{
  color: #333;
  background: #fff;
  font-family: Arial, Helvetica, sans-serif;
  font-size: 7.1pt;
  line-height: 1.36;
}}
.page {{
  position: relative;
  width: 612pt;
  height: 792pt;
  overflow: hidden;
  page-break-after: always;
  padding: 19pt 36pt 24pt;
  background: white;
}}
.page:last-child {{ page-break-after: auto; }}
.top-header {{
  height: 35pt;
  display: flex;
  align-items: center;
  gap: 7pt;
  color: #111;
  font-size: 10.5pt;
  line-height: 1;
}}
.series-text {{
  color: #1269bd;
  font-size: 10.5pt;
  line-height: 1.05;
}}
.series-logo {{
  width: 91pt;
  height: 19pt;
  object-fit: contain;
  object-position: left center;
  margin-top: -2pt;
}}
.pipe {{
  color: #777;
  font-size: 12pt;
  line-height: 1;
}}
.header-model {{
  font-size: 10.5pt;
  line-height: 1;
}}
.dahua-logo {{
  width: 90pt;
  height: auto;
  object-fit: contain;
  margin-left: auto;
  margin-top: -1pt;
}}
.title-band {{
  margin: 0 -36pt 13pt;
  height: 66pt;
  padding: 12pt 36pt 0;
  background: #2b70b7;
  color: white;
}}
.title-band h1 {{
  margin: 0 0 4pt;
  font-size: 24pt;
  line-height: 1;
  font-weight: 300;
  letter-spacing: 0;
}}
.title-band p {{
  margin: 0;
  font-size: 11.2pt;
  line-height: 1.1;
  font-weight: 300;
}}
.hero-grid {{
  display: grid;
  grid-template-columns: 270pt 262pt;
  column-gap: 18pt;
}}
.product-image {{
  display: block;
  object-fit: contain;
}}
.camera-page .product-image {{
  width: 128pt;
  height: 170pt;
  margin: 6pt auto 2pt;
}}
.monitor-page .product-image {{
  width: 255pt;
  height: 176pt;
  margin: 37pt 0 36pt 4pt;
}}
.recorder-page .product-image {{
  width: 252pt;
  height: 174pt;
  margin: 42pt 0 47pt 9pt;
}}
.extra-series-logo {{
  width: 72pt;
  height: auto;
  display: block;
  object-fit: contain;
  margin: 0 0 13pt 183pt;
}}
.feature-list {{
  margin: 8pt 0 10pt 6pt;
  padding: 0;
  list-style-position: outside;
  color: #555;
  font-size: 7.7pt;
  line-height: 1.55;
}}
.feature-list li {{
  margin-bottom: 2.2pt;
}}
.icon-strip-image {{
  display: block;
  width: 228pt;
  height: auto;
  object-fit: contain;
  margin: 7pt 0 19pt 4pt;
}}
.monitor-page .feature-list {{
  margin-top: 26pt;
  font-size: 9.2pt;
  line-height: 1.44;
}}
.monitor-page .detail-col::before {{
  content: "Features:";
  position: absolute;
  margin-top: 18pt;
  font-weight: 700;
  font-size: 8.5pt;
}}
.monitor-page .icon-strip-image {{
  width: 237pt;
  margin: 3pt 0 10pt 0;
}}
.recorder-page .feature-list {{
  margin-top: 28pt;
  font-size: 8.2pt;
  line-height: 1.55;
}}
.recorder-page .icon-strip-image {{
  width: 220pt;
  margin: 26pt 0 53pt 14pt;
}}
.body-section {{
  margin-bottom: 7pt;
}}
.body-section h3 {{
  margin: 0 0 2pt;
  color: #333;
  font-size: 7.35pt;
  line-height: 1.1;
  font-weight: 700;
}}
.body-section p {{
  margin: 0;
  color: #555;
  font-size: 7.45pt;
  line-height: 1.45;
}}
.visual-col > .body-section:first-of-type h3,
.visual-col > .body-section:nth-of-type(2) h3 {{
  background: #cfd3d6;
  padding: 2.7pt 4pt;
  color: #111;
  font-size: 8.2pt;
}}
.camera-page .detail-col .body-section p {{
  font-size: 7.25pt;
  line-height: 1.44;
}}
.recorder-page .body-section p {{
  font-size: 7.25pt;
  line-height: 1.43;
}}
.spec-card {{
  width: 100%;
  margin: 0 0 7pt;
  break-inside: avoid;
}}
.spec-card h3 {{
  margin: 0;
  padding: 4pt 7pt;
  background: #cfd3d6;
  color: #222;
  font-size: 8.2pt;
  line-height: 1;
}}
.spec-card table {{
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: 6.15pt;
  line-height: 1.18;
}}
.spec-card td {{
  border: 0.8pt solid white;
  background: #eeeeef;
  padding: 3.15pt 5pt;
  vertical-align: top;
  overflow-wrap: anywhere;
}}
.spec-card td:first-child {{
  width: 42%;
  color: #4d4d4d;
}}
.monitor-page .spec-card {{
  width: 259pt;
}}
.monitor-page .spec-card:first-of-type {{
  position: absolute;
  left: 36pt;
  top: 386pt;
}}
.monitor-page .spec-card:nth-of-type(2) {{
  position: absolute;
  right: 35pt;
  top: 433pt;
}}
.onvif-logo {{
  position: absolute;
  right: 40pt;
  bottom: 31pt;
  width: 62pt;
  height: auto;
  object-fit: contain;
}}
.footer {{
  position: absolute;
  left: 0;
  right: 0;
  bottom: 13pt;
  padding-top: 4pt;
  border-top: 1.3pt solid #2b70b7;
  color: #777;
  text-align: center;
  font-size: 5.1pt;
}}
</style>
</head>
<body>
{pages}
</body>
</html>"""


def render() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    html_doc = html_document()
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
    print(f"assets={len(DATA_URI_CACHE)}")


if __name__ == "__main__":
    render()
