from __future__ import annotations

import base64
import html
import re
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Sequence
from urllib.parse import urlparse

import fitz

from src.services.datasheet_name_mutation import extract_product_model_token


@dataclass(frozen=True)
class DahuaTemplateRenderResult:
    pdf_bytes: bytes
    variant: str


@dataclass(frozen=True)
class _Crop:
    name: str
    rect: tuple[float, float, float, float]


@dataclass(frozen=True)
class _VariantSpec:
    name: str
    kind: str
    product_crop: _Crop
    icon_crop: _Crop | None
    onvif_crop: _Crop | None
    series_logo_crop: _Crop | None = None
    inline_series_logo_crop: _Crop | None = None


_DAHUA_HOST_MARKERS = (
    "dahuasecurity.com",
    "material.dahuasecurity.com",
    "materialfile.dahuasecurity.com",
)

_DAHUA_LOGO_CROP = _Crop("dahua_logo", (464, 12, 580, 54))

_CAMERA_SPEC = _VariantSpec(
    name="camera",
    kind="camera-page",
    product_crop=_Crop("product", (118, 133, 232, 294)),
    icon_crop=_Crop("icons", (304, 258, 575, 315)),
    onvif_crop=None,
)

_WIZSENSE_CAMERA_SPEC = _VariantSpec(
    name="camera_wizsense",
    kind="camera-page",
    product_crop=_Crop("product", (118, 133, 232, 294)),
    icon_crop=_Crop("icons", (304, 258, 575, 315)),
    onvif_crop=None,
    series_logo_crop=_Crop("wizsense_header", (35, 20, 116, 38)),
    inline_series_logo_crop=_Crop("wizsense_inline", (218, 296, 301, 318)),
)

_MONITOR_SPEC = _VariantSpec(
    name="monitor",
    kind="monitor-page",
    product_crop=_Crop("product", (42, 151, 294, 320)),
    icon_crop=_Crop("icons", (314, 386, 562, 426)),
    onvif_crop=None,
)

_VIDEO_RECORDER_SPEC = _VariantSpec(
    name="video_recorder",
    kind="recorder-page",
    product_crop=_Crop("product", (70, 210, 282, 305)),
    icon_crop=_Crop("icons", (323, 285, 553, 386)),
    onvif_crop=_Crop("onvif", (506, 720, 596, 760)),
)


def render_dahua_template_pdf(
    *,
    datasheet_url: str,
    source_pdf_bytes: bytes,
    metadata: dict[str, Any] | None = None,
    raw_text: str | None = None,
    overrides: Sequence[Any] = (),
) -> DahuaTemplateRenderResult | None:
    """Render a Dahua-like PDF template from a source Dahua datasheet.

    The renderer deliberately supports only Dahua datasheet domains and known
    first-page layout families. Unsupported PDFs return None so callers can
    fall back to direct PDF patching.
    """
    if not _is_dahua_url(datasheet_url):
        return None
    if not source_pdf_bytes.startswith(b"%PDF-"):
        return None

    metadata = metadata or {}
    raw = _clean_text(raw_text or "")
    doc = fitz.open(stream=source_pdf_bytes, filetype="pdf")
    try:
        if doc.page_count < 1:
            return None
        pdf_text = _clean_text(doc[0].get_text("text") or "")
        combined_text = "\n".join(value for value in (raw, pdf_text) if value)
        spec = _resolve_variant_spec(
            datasheet_url=datasheet_url,
            metadata=metadata,
            text=combined_text,
        )
        if spec is None:
            return None

        context = _build_context(
            datasheet_url=datasheet_url,
            metadata=metadata,
            text=combined_text,
            overrides=overrides,
            spec=spec,
        )
        assets = _crop_assets(doc, spec)
    finally:
        doc.close()

    html_doc = _html_document(context=context, assets=assets, spec=spec)
    first_page_pdf_bytes = _html_to_pdf(html_doc)
    pdf_bytes = _append_remaining_source_pages(
        first_page_pdf_bytes=first_page_pdf_bytes,
        source_pdf_bytes=source_pdf_bytes,
    )
    return DahuaTemplateRenderResult(pdf_bytes=pdf_bytes, variant=spec.name)


def resolve_dahua_template_variant_name(
    *,
    datasheet_url: str,
    metadata: dict[str, Any] | None = None,
    raw_text: str | None = None,
) -> str | None:
    spec = _resolve_variant_spec(
        datasheet_url=datasheet_url,
        metadata=metadata or {},
        text=_clean_text(raw_text or ""),
    )
    return spec.name if spec else None


def _is_dahua_url(url: str | None) -> bool:
    host = urlparse(str(url or "")).netloc.lower()
    return any(marker in host for marker in _DAHUA_HOST_MARKERS)


def _resolve_variant_spec(
    *,
    datasheet_url: str,
    metadata: dict[str, Any],
    text: str,
) -> _VariantSpec | None:
    product_type = str(metadata.get("product_type") or "").strip().lower()
    product_name = str(metadata.get("product_name") or "").strip().lower()
    url_text = str(datasheet_url or "").lower()
    identity_text = f"{url_text} {product_name}"
    lead_text = " ".join(_nonempty_lines(text)[:12]).lower()
    full_text = f"{identity_text} {lead_text}"
    if product_type == "video recorder":
        return _VIDEO_RECORDER_SPEC
    if product_type == "monitor":
        return _MONITOR_SPEC
    if product_type == "camera":
        if "wizsense" in full_text:
            return _WIZSENSE_CAMERA_SPEC
        return _CAMERA_SPEC
    if re.search(r"\b(?:dh-)?(?:xvr|dvr|nvr)[a-z0-9/-]*\b", identity_text) or re.search(
        r"\b(?:digital|network) video recorder\b",
        lead_text,
    ):
        return _VIDEO_RECORDER_SPEC
    if re.search(r"\bdhi-ls\d", identity_text) or "video wall display" in lead_text:
        return _MONITOR_SPEC
    if "network camera" in lead_text or re.search(r"\b(?:(?:dh|dhi)-s?d|ipc-)", identity_text):
        if "wizsense" in full_text:
            return _WIZSENSE_CAMERA_SPEC
        return _CAMERA_SPEC
    return None


def _clean_text(value: str) -> str:
    replacements = {
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u201e\u00a2": "'",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u20ac\u0153": "-",
        "\u00c3\u201a\u00c2\u00b0": "\u00b0",
        "\u00c3\u201a\u00c2\u00b7": "\u00b7",
        "\r\n": "\n",
    }
    output = str(value or "")
    for old, new in replacements.items():
        output = output.replace(old, new)
    return re.sub(r"\n{3,}", "\n\n", output).strip()


def _build_context(
    *,
    datasheet_url: str,
    metadata: dict[str, Any],
    text: str,
    overrides: Sequence[Any],
    spec: _VariantSpec,
) -> SimpleNamespace:
    override_map = {
        str(getattr(item, "field_name", "") or "").strip().lower(): str(getattr(item, "value", "") or "").strip()
        for item in overrides
        if not getattr(item, "is_deleted", False) and str(getattr(item, "value", "") or "").strip()
    }
    metadata_name = str(metadata.get("product_name") or "").strip()
    model = _model_from_override_or_text(
        override_map.get("product_name") or metadata_name,
        text=text,
        url=datasheet_url,
    )
    series = _series_from_text(text=text, product_name=metadata_name, model=model, spec=spec)
    subtitle = _subtitle_from_text(text=text, model=model, spec=spec)
    bullets = _bullets_from_text(text=text, spec=spec)
    left_sections, right_sections = _sections_for_variant(text=text, spec=spec)
    tables = _tables_for_variant(text=text, spec=spec, model=model)
    edited_specs = _edited_specs(overrides)
    return SimpleNamespace(
        model=model,
        series=series,
        subtitle=subtitle,
        bullets=bullets,
        left_sections=left_sections,
        right_sections=right_sections,
        tables=tables,
        edited_specs=edited_specs,
    )


def _model_from_override_or_text(value: str | None, *, text: str, url: str) -> str:
    token = extract_product_model_token(value)
    if token:
        return token
    for candidate in re.findall(r"\b(?:DH|DHI)-[A-Z0-9][A-Z0-9/-]*(?:-[A-Z0-9/-]+)*\b", text, re.I):
        return candidate.upper()
    stem = Path(urlparse(url).path).stem
    return re.sub(r"(?i)[_-]?datasheet.*$", "", stem).replace("_", "-") or "Dahua Device"


def _series_from_text(*, text: str, product_name: str, model: str, spec: _VariantSpec) -> str:
    for line in _nonempty_lines(text)[:12]:
        if "|" in line and model.lower() in line.lower():
            series = line.split("|", 1)[0].strip()
            if series and not series.lower().startswith("www."):
                return series
    if model and product_name and model.lower() in product_name.lower():
        series = product_name[: product_name.lower().find(model.lower())].strip(" |")
        if series:
            return series
    if spec.name == "camera_wizsense":
        return "WizSense"
    if spec.name == "video_recorder":
        return "Cooper Series"
    if spec.name == "monitor":
        return "Essential Series"
    return "Lite Series"


def _subtitle_from_text(*, text: str, model: str, spec: _VariantSpec) -> str:
    lines = _nonempty_lines(text)[:24]
    model_lower = model.lower()
    for index, line in enumerate(lines):
        if model_lower in line.lower() and index + 1 < len(lines):
            candidate = lines[index + 1]
            if _is_subtitle_candidate(candidate, model=model, spec=spec):
                return candidate
    if spec.name == "video_recorder":
        keywords = ("video recorder",)
    elif spec.name == "monitor":
        keywords = ("display", "monitor")
    else:
        keywords = ("camera",)
    for line in lines:
        lowered = line.lower()
        if any(keyword in lowered for keyword in keywords) and _is_subtitle_candidate(line, model=model, spec=spec):
            return line
    if spec.name == "video_recorder":
        return "Digital Video Recorder"
    if spec.name == "monitor":
        return "FHD Video Wall Display Unit"
    return "Network Camera"


def _is_subtitle_candidate(value: str, *, model: str, spec: _VariantSpec) -> bool:
    candidate = re.sub(r"\s+", " ", str(value or "")).strip()
    lowered = candidate.lower()
    if not candidate or lowered.startswith("www.") or "|" in candidate:
        return False
    if model and lowered == model.lower():
        return False
    if lowered in {"system overview", "functions", "technical specification", "features"}:
        return False
    if extract_product_model_token(candidate) and not any(
        keyword in lowered for keyword in ("camera", "display", "monitor", "recorder")
    ):
        return False
    return len(candidate) >= (8 if spec.name == "monitor" else 10)


def _bullets_from_text(*, text: str, spec: _VariantSpec) -> list[str]:
    bullets: list[str] = []
    for line in _nonempty_lines(text):
        cleaned = line.lstrip("\u00b7\u2022- ").strip()
        if cleaned != line.strip() and len(cleaned) >= 8:
            bullets.append(cleaned)
        if len(bullets) >= (10 if spec.name == "monitor" else 8):
            break
    if bullets:
        return bullets
    if spec.name == "video_recorder":
        return [
            "H.265+/H.265 dual-stream video compression",
            "Supports HDCVI/AHD/TVI/CVBS/IP video inputs",
            "Supports 1 SATA HDD, up to 6TB",
        ]
    if spec.name == "monitor":
        return [
            "Industrial level ADS LCD panel, suitable for continuous operation",
            "Ultra-narrow bezel-to-bezel design",
            "Abundant HDMI, DVI, VGA, BNC and USB interfaces",
        ]
    return [
        "Powerful optical zoom",
        "Starlight low-light technology",
        "Smart H.265+",
        "IP67 protection",
    ]


def _sections_for_variant(*, text: str, spec: _VariantSpec) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    overview = _extract_named_section(text, "System Overview") or _fallback_overview(spec)
    functions = _extract_named_section(text, "Functions") or _fallback_functions(spec)
    if spec.name == "video_recorder":
        return (
            [("System Overview", overview), ("Functions", functions), ("IPC Input Supported", _fallback_ipc_input())],
            [
                ("Coaxial Audio/Upgrade/Alarm", _fallback_coaxial()),
                ("Long Distance Transmission", _fallback_long_distance()),
                ("Smart Search", _fallback_smart_search()),
                ("P2P", "Monitor anytime and anywhere, with convenient remote device management."),
            ],
        )
    if spec.name == "monitor":
        return [], []
    return (
        [
            ("System Overview", overview),
            ("Functions", functions),
            ("Starlight+ Technology", _fallback_starlight()),
            ("PFA Technology", _fallback_pfa()),
        ],
        [
            ("SMD PLUS", _fallback_smd()),
            ("Wide Dynamic Range", _fallback_wdr()),
            ("Auto-tracking", _fallback_auto_tracking()),
            ("Smart H.265+", _fallback_h265()),
        ],
    )


def _extract_named_section(text: str, title: str) -> str:
    pattern = rf"{re.escape(title)}\s*(.*?)(?:\n(?:Functions|Technical Specification|Features|SMD PLUS|Wide Dynamic Range)\b|$)"
    match = re.search(pattern, text, re.I | re.S)
    if not match:
        return ""
    value = re.sub(r"\s+", " ", match.group(1)).strip()
    return value[:520]


def _tables_for_variant(*, text: str, spec: _VariantSpec, model: str) -> list[tuple[str, list[tuple[str, str]]]]:
    if spec.name != "monitor":
        return []
    return [
        (
            "Technical Specification",
            [
                ("Model", model),
                ("Diagonal Size", _find_value(text, r"Diagonal Size\s+([^\n]+)", "55'' (16:9)")),
                ("Panel Type", _find_value(text, r"Panel Type\s+([^\n]+)", "ADS")),
                ("Resolution", _find_value(text, r"Resolution\s+([^\n]+)", "1920 x 1080 (FHD)")),
                ("Bezel Width", _find_value(text, r"Bezel Width\s+([^\n]+)", "2.3mm (T/L), 1.2mm (B/R)")),
                ("Brightness", _find_value(text, r"Brightness\s+([^\n]+)", "500 cd/m2")),
                ("Contrast Ratio", _find_value(text, r"Contrast Ratio\s+([^\n]+)", "1200:1")),
                ("MTBF", _find_value(text, r"MTBF\s+([^\n]+)", "50,000h")),
            ],
        ),
        (
            "General",
            [
                ("Power Supply", _find_value(text, r"Power Supply\s+([^\n]+)", "AC100V-AC240V, 50/60 Hz")),
                ("Power Consumption (Typical)", _find_value(text, r"Power Consumption \(Typical\)\s+([^\n]+)", "175W")),
                ("Installation Mode", _find_value(text, r"Installation Mode\s+([^\n]+)", "Floor-standing, wall-mounted")),
                ("VESA", _find_value(text, r"VESA\s+([^\n]+)", "600 x 400mm, M6")),
                ("Control Mode", _find_value(text, r"Control Mode\s+([^\n]+)", "Infrared, RS232 dual mode")),
                ("Gross Weight", _find_value(text, r"Gross Weight\s+([^\n]+)", "34.3kg")),
                ("Product Dimension", _find_value(text, r"Product Dimension[^\n]*\s+([^\n]+)", "")),
                ("Operating Temperature", _find_value(text, r"Temperature\s+([^\n]+)", "0 C - +40 C")),
            ],
        ),
    ]


def _edited_specs(overrides: Sequence[Any]) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for item in overrides:
        if getattr(item, "is_deleted", False):
            continue
        field_name = str(getattr(item, "field_name", "") or "").strip()
        value = str(getattr(item, "value", "") or "").strip()
        if not field_name or not value or field_name.lower() == "product_name":
            continue
        label = str(getattr(item, "display_label", "") or "").strip() or field_name.replace("_", " ").title()
        rows.append((label, value))
        if len(rows) >= 8:
            break
    return rows


def _find_value(text: str, pattern: str, fallback: str) -> str:
    match = re.search(pattern, text, re.I)
    if not match:
        return fallback
    return re.sub(r"\s+", " ", match.group(1)).strip() or fallback


def _nonempty_lines(text: str) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _crop_assets(doc: fitz.Document, spec: _VariantSpec) -> dict[str, str]:
    page = doc[0]
    product_crop = spec.product_crop if spec.inline_series_logo_crop else (_detect_product_image_crop(page) or spec.product_crop)
    crops = {"dahua": _DAHUA_LOGO_CROP, "product": product_crop}
    if spec.icon_crop:
        crops["icons"] = spec.icon_crop
    onvif_crop = spec.onvif_crop
    if onvif_crop is None and "onvif" in (page.get_text("text") or "").lower():
        onvif_crop = _Crop("onvif", (506, 720, 596, 760))
    if onvif_crop:
        crops["onvif"] = onvif_crop
    if spec.series_logo_crop:
        crops["series_logo"] = spec.series_logo_crop
    if spec.inline_series_logo_crop:
        crops["inline_series_logo"] = spec.inline_series_logo_crop

    assets: dict[str, str] = {}
    for key, crop in crops.items():
        try:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(3.5, 3.5), clip=fitz.Rect(crop.rect), alpha=False)
            assets[key] = _bytes_data_uri(pix.tobytes("png"), "image/png")
        except Exception:
            assets[key] = ""
    return assets


def _detect_product_image_crop(page: fitz.Page) -> _Crop | None:
    best: tuple[float, tuple[float, float, float, float]] | None = None
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 1:
            continue
        x0, y0, x1, y1 = [float(value) for value in block.get("bbox", (0, 0, 0, 0))]
        width = x1 - x0
        height = y1 - y0
        area = width * height
        if area < 1800 or width < 35 or height < 35:
            continue
        # Header/footer logos are small and outside the product visual band.
        if y1 < 110 or y0 > 650:
            continue
        score = area - max(0.0, x0 - 310) * 4
        if best is None or score > best[0]:
            pad = 4.0
            best = (score, (max(0.0, x0 - pad), max(0.0, y0 - pad), x1 + pad, y1 + pad))
    if best is None:
        return None
    return _Crop("product_detected", best[1])


def _append_remaining_source_pages(*, first_page_pdf_bytes: bytes, source_pdf_bytes: bytes) -> bytes:
    source = fitz.open(stream=source_pdf_bytes, filetype="pdf")
    output = fitz.open(stream=first_page_pdf_bytes, filetype="pdf")
    try:
        if source.page_count > 1:
            output.insert_pdf(source, from_page=1, to_page=source.page_count - 1)
        return output.tobytes()
    finally:
        output.close()
        source.close()


def _bytes_data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _table_html(title: str, rows: list[tuple[str, str]]) -> str:
    body = "".join(f"<tr><td>{_esc(label)}</td><td>{_esc(value)}</td></tr>" for label, value in rows if value)
    return f'<section class="spec-card"><h3>{_esc(title)}</h3><table>{body}</table></section>' if body else ""


def _body_sections_html(sections: list[tuple[str, str]]) -> str:
    return "".join(
        f'<section class="body-section"><h3>{_esc(title)}</h3><p>{_esc(body)}</p></section>'
        for title, body in sections
        if body
    )


def _html_document(*, context: SimpleNamespace, assets: dict[str, str], spec: _VariantSpec) -> str:
    if spec.series_logo_crop and assets.get("series_logo"):
        series = f'<img class="series-logo" src="{assets["series_logo"]}" alt="{_esc(context.series)}">'
    else:
        series = f'<span class="series-text">{_esc(context.series)}</span>'
    extra_logo = (
        f'<img class="extra-series-logo" src="{assets["inline_series_logo"]}" alt="{_esc(context.series)}">'
        if assets.get("inline_series_logo")
        else ""
    )
    icons = f'<img class="icon-strip-image" src="{assets["icons"]}" alt="Feature icons">' if assets.get("icons") else ""
    onvif = f'<img class="onvif-logo" src="{assets["onvif"]}" alt="ONVIF">' if assets.get("onvif") else ""
    bullets = "".join(f"<li>{_esc(item)}</li>" for item in context.bullets)
    tables = "".join(_table_html(title, rows) for title, rows in context.tables)
    edited_specs = _table_html("Edited Specifications", context.edited_specs)

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>{_CSS}</style>
</head>
<body>
<section class="page {spec.kind}">
  <div class="top-header">
    {series}<span class="pipe">|</span><span class="header-model">{_esc(context.model)}</span>
    <img class="dahua-logo" src="{assets.get("dahua", "")}" alt="Dahua Technology">
  </div>
  <div class="title-band"><h1>{_esc(context.model)}</h1><p>{_esc(context.subtitle)}</p></div>
  <div class="hero-grid">
    <div class="visual-col">
      <img class="product-image" src="{assets.get("product", "")}" alt="{_esc(context.model)}">
      {extra_logo}
      {_body_sections_html(context.left_sections)}
    </div>
    <div class="detail-col">
      <ul class="feature-list">{bullets}</ul>
      {icons}
      {_body_sections_html(context.right_sections)}
      {tables}
      {edited_specs}
    </div>
  </div>
  {onvif}
  <div class="footer">www.dahuasecurity.com</div>
</section>
</body>
</html>"""


def _html_to_pdf(html_doc: str) -> bytes:
    from playwright.sync_api import sync_playwright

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
        pdf_bytes = page.pdf(
            format="Letter",
            print_background=True,
            prefer_css_page_size=True,
            margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
        )
        browser.close()
    return pdf_bytes


def _esc(value: str) -> str:
    return html.escape(re.sub(r"\s+", " ", str(value or "")).strip())


def _fallback_overview(spec: _VariantSpec) -> str:
    if spec.name == "video_recorder":
        return "Dahua XVR is designed as a full compatibility product, providing simple installation and use of existing cable."
    if spec.name == "monitor":
        return ""
    return "This Dahua network camera provides an all-in-one solution for video surveillance applications."


def _fallback_functions(spec: _VariantSpec) -> str:
    if spec.name == "video_recorder":
        return "Smart H.265+ reduces bit rate and storage requirements compared with H.264."
    return "Smart functions improve alarm accuracy and reduce false alarms."


def _fallback_ipc_input() -> str:
    return "The XVR supports IP camera input, extending existing coaxial systems with network camera input."


def _fallback_coaxial() -> str:
    return "The integrated design reduces wiring trouble, making installation more cost-effective and convenient."


def _fallback_long_distance() -> str:
    return "The HDCVI system supports long distance transmission over coaxial cable and UTP."


def _fallback_smart_search() -> str:
    return "This function helps users find motion detection video quickly during playback."


def _fallback_starlight() -> str:
    return "Dahua Starlight technology captures clear images in challenging low-light scenes."


def _fallback_pfa() -> str:
    return "PFA technology improves zooming accuracy and shortens focus time."


def _fallback_smd() -> str:
    return "Dahua SMD filters motion alarms and recognizes human and vehicle targets effectively."


def _fallback_wdr() -> str:
    return "Wide dynamic range technology provides usable images in high contrast lighting conditions."


def _fallback_auto_tracking() -> str:
    return "Auto-tracking controls pan, tilt and zoom actions to keep moving targets in the scene."


def _fallback_h265() -> str:
    return "Smart H.265+ reduces bit rate and storage requirements while preserving video quality."


_CSS = """
@page { size: Letter; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  color: #333;
  background: #fff;
  font-family: Arial, Helvetica, sans-serif;
  font-size: 7.1pt;
  line-height: 1.36;
}
.page {
  position: relative;
  width: 612pt;
  height: 792pt;
  overflow: hidden;
  padding: 19pt 36pt 24pt;
  background: white;
}
.top-header {
  height: 35pt;
  display: flex;
  align-items: center;
  gap: 7pt;
  color: #111;
  font-size: 10.5pt;
  line-height: 1;
}
.series-text {
  color: #1269bd;
  font-size: 10.5pt;
  line-height: 1;
}
.series-logo {
  width: 91pt;
  height: 19pt;
  object-fit: contain;
  object-position: left center;
  margin-top: -2pt;
}
.pipe {
  color: #777;
  font-size: 12pt;
  line-height: 1;
}
.header-model {
  font-size: 10.5pt;
  line-height: 1;
}
.dahua-logo {
  width: 90pt;
  height: auto;
  object-fit: contain;
  margin-left: auto;
  margin-top: -1pt;
}
.title-band {
  margin: 0 -36pt 13pt;
  height: 66pt;
  padding: 12pt 36pt 0;
  background: #2b70b7;
  color: white;
}
.title-band h1 {
  margin: 0 0 4pt;
  font-size: 24pt;
  line-height: 1;
  font-weight: 300;
  letter-spacing: 0;
}
.title-band p {
  margin: 0;
  font-size: 11.2pt;
  line-height: 1.1;
  font-weight: 300;
}
.hero-grid {
  display: grid;
  grid-template-columns: 270pt 262pt;
  column-gap: 18pt;
}
.product-image {
  display: block;
  object-fit: contain;
}
.camera-page .product-image {
  width: 128pt;
  height: 170pt;
  margin: 6pt auto 2pt;
}
.monitor-page .product-image {
  width: 255pt;
  height: 176pt;
  margin: 37pt 0 36pt 4pt;
}
.recorder-page .product-image {
  width: 252pt;
  height: 174pt;
  margin: 42pt 0 47pt 9pt;
}
.extra-series-logo {
  width: 72pt;
  height: auto;
  display: block;
  object-fit: contain;
  margin: 0 0 13pt 183pt;
}
.feature-list {
  margin: 8pt 0 10pt 6pt;
  padding: 0;
  list-style-position: outside;
  color: #555;
  font-size: 7.7pt;
  line-height: 1.55;
}
.feature-list li {
  margin-bottom: 2.2pt;
}
.icon-strip-image {
  display: block;
  width: 228pt;
  height: auto;
  object-fit: contain;
  margin: 7pt 0 19pt 4pt;
}
.monitor-page .feature-list {
  margin-top: 26pt;
  font-size: 9.2pt;
  line-height: 1.44;
}
.monitor-page .detail-col::before {
  content: "Features:";
  position: absolute;
  margin-top: 18pt;
  font-weight: 700;
  font-size: 8.5pt;
}
.monitor-page .icon-strip-image {
  width: 237pt;
  margin: 3pt 0 10pt 0;
}
.recorder-page .feature-list {
  margin-top: 28pt;
  font-size: 8.2pt;
  line-height: 1.55;
}
.recorder-page .icon-strip-image {
  width: 220pt;
  margin: 26pt 0 53pt 14pt;
}
.body-section {
  margin-bottom: 7pt;
}
.body-section h3 {
  margin: 0 0 2pt;
  color: #333;
  font-size: 7.35pt;
  line-height: 1.1;
  font-weight: 700;
}
.body-section p {
  margin: 0;
  color: #555;
  font-size: 7.45pt;
  line-height: 1.45;
}
.visual-col > .body-section:first-of-type h3,
.visual-col > .body-section:nth-of-type(2) h3 {
  background: #cfd3d6;
  padding: 2.7pt 4pt;
  color: #111;
  font-size: 8.2pt;
}
.spec-card {
  width: 100%;
  margin: 0 0 7pt;
  break-inside: avoid;
}
.spec-card h3 {
  margin: 0;
  padding: 4pt 7pt;
  background: #cfd3d6;
  color: #222;
  font-size: 8.2pt;
  line-height: 1;
}
.spec-card table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: 6.15pt;
  line-height: 1.18;
}
.spec-card td {
  border: 0.8pt solid white;
  background: #eeeeef;
  padding: 3.15pt 5pt;
  vertical-align: top;
  overflow-wrap: anywhere;
}
.spec-card td:first-child {
  width: 42%;
  color: #4d4d4d;
}
.monitor-page .spec-card {
  width: 259pt;
}
.monitor-page .spec-card:first-of-type {
  position: absolute;
  left: 36pt;
  top: 386pt;
}
.monitor-page .spec-card:nth-of-type(2) {
  position: absolute;
  right: 35pt;
  top: 433pt;
}
.onvif-logo {
  position: absolute;
  right: 40pt;
  bottom: 31pt;
  width: 68pt;
  height: auto;
  object-fit: contain;
}
.footer {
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
