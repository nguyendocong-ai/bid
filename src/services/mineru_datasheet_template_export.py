from __future__ import annotations

import base64
import html
import io
import mimetypes
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence
from urllib.parse import urlparse

import fitz

from src.services.datasheet_name_mutation import extract_product_model_token
from src.services.dahua_pdf_template_export import _html_to_pdf


@dataclass(frozen=True)
class MinerUDatasheetTemplateRenderResult:
    pdf_bytes: bytes
    variant: str
    markdown_path: Path


@dataclass(frozen=True)
class MinerUSpecSection:
    title: str
    rows: tuple[tuple[str, str], ...]


_DAHUA_HOST_MARKERS = (
    "dahuasecurity.com",
    "material.dahuasecurity.com",
    "materialfile.dahuasecurity.com",
)

_DEFAULT_MINERU_ROOTS = (
    Path("./tmp/mineru_output_direct"),
    Path("./tmp/mineru_output_g"),
    Path("./tmp/mineru_output"),
)

_SECTION_ORDER = (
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
    "Ordering Information",
    "Accessories",
)

_SECTION_TITLES = set(_SECTION_ORDER) | {"Technical Specification"}

_PDF_TABLE_REPAIR_TITLES = {
    "Camera",
    "Lens",
    "DORI Distance",
    "PTZ",
    "General Intelligence",
    "Artificial Intelligence",
    "Video",
    "Audio",
    "Network",
}

_ROW_SECTION_HINTS: dict[str, str] = {
    "image sensor": "Camera",
    "effective pixels": "Camera",
    "max. resolution": "Camera",
    "rom": "Camera",
    "ram": "Camera",
    "electronic shutter speed": "Camera",
    "scanning system": "Camera",
    "min. illumination": "Camera",
    "ir distance": "Camera",
    "ir on/off control": "Camera",
    "ir leds number": "Camera",
    "focal length": "Lens",
    "max. aperture": "Lens",
    "field of view": "Lens",
    "optical zoom": "Lens",
    "focus control": "Lens",
    "close focus distance": "Lens",
    "iris control": "Lens",
    "pan/tilt range": "PTZ",
    "manual control speed": "PTZ",
    "preset speed": "PTZ",
    "presets": "PTZ",
    "tour": "PTZ",
    "pattern number": "PTZ",
    "scanning number": "PTZ",
    "speed adjustment": "PTZ",
    "power-off memory": "PTZ",
    "idle motion": "PTZ",
    "event trigger": "General Intelligence",
    "perimeter protection": "Artificial Intelligence",
    "smd": "Artificial Intelligence",
    "video metadata": "Artificial Intelligence",
    "streaming capability": "Video",
    "resolution": "Video",
    "frame rate": "Video",
    "bit rate control": "Video",
    "bit rate": "Video",
    "day/night": "Video",
    "blc": "Video",
    "wdr": "Video",
    "hlc": "Video",
    "white balance": "Video",
    "gain control": "Video",
    "noise reduction": "Video",
    "motion detection": "Video",
    "region of interest": "Video",
    "electronic image stabilization": "Video",
    "electronic defog": "Video",
    "digital zoom": "Video",
    "flip": "Video",
    "privacy masking": "Video",
    "ethernet": "Network",
    "4g network type": "Network",
    "4g frequency band": "Network",
    "protocol": "Network",
    "interoperability": "Network",
    "streaming method": "Network",
    "user/host": "Network",
    "edge storage": "Network",
    "browser": "Network",
    "management software": "Network",
    "smart phone": "Network",
    "certifications": "Certification",
    "audio in": "Port",
    "audio out": "Port",
    "alarm port": "Port",
    "power supply": "Power",
    "power consumption": "Power",
    "operating temperature": "Environment",
    "operating humidity": "Environment",
    "ingress protection": "Environment",
    "casing": "Structure",
    "dimensions": "Structure",
    "net weight": "Structure",
    "gross weight": "Structure",
}

_ORDERING_VALUE_SEPARATOR = "__ORDERING_SEPARATOR__"
_PDF_LINE_BREAK = "__PDF_LINE_BREAK__"


def default_mineru_output_roots() -> tuple[Path, ...]:
    return _DEFAULT_MINERU_ROOTS


def find_mineru_markdown_path(
    *,
    datasheet_url: str,
    metadata: dict[str, Any] | None = None,
    overrides: Sequence[Any] = (),
    search_roots: Sequence[str | Path] = (),
) -> Path | None:
    roots = tuple(Path(root) for root in (search_roots or _DEFAULT_MINERU_ROOTS))
    candidates = _model_candidates(datasheet_url=datasheet_url, metadata=metadata or {}, overrides=overrides)
    scored: list[tuple[int, float, Path]] = []
    for markdown_path in _iter_markdown_paths(roots):
        score = _score_markdown_path(markdown_path, candidates)
        if score <= 0:
            continue
        try:
            text = markdown_path.read_text(encoding="utf-8", errors="ignore")[:12000]
        except OSError:
            continue
        if not _looks_like_mineru_datasheet(text, markdown_path):
            continue
        content_score = sum(18 for candidate in candidates if candidate and candidate.lower() in text.lower())
        scored.append((score + content_score, markdown_path.stat().st_mtime, markdown_path))
    if not scored:
        return None
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return scored[0][2]


def render_mineru_datasheet_template_pdf(
    *,
    datasheet_url: str,
    source_pdf_bytes: bytes,
    metadata: dict[str, Any] | None = None,
    raw_text: str | None = None,
    overrides: Sequence[Any] = (),
    search_roots: Sequence[str | Path] = (),
    auto_extract_enabled: bool = False,
    auto_extract_command: Sequence[str] = (),
    auto_extract_output_root: str | Path | None = None,
    auto_extract_backend: str = "pipeline",
    auto_extract_timeout_seconds: float = 300.0,
) -> MinerUDatasheetTemplateRenderResult | None:
    if not _is_dahua_url(datasheet_url):
        return None
    if not source_pdf_bytes.startswith(b"%PDF-"):
        return None

    roots = tuple(Path(root) for root in (search_roots or _DEFAULT_MINERU_ROOTS))
    metadata = metadata or {}
    markdown_path = find_mineru_markdown_path(
        datasheet_url=datasheet_url,
        metadata=metadata,
        overrides=overrides,
        search_roots=roots,
    )
    if markdown_path is None and auto_extract_enabled:
        output_root = Path(auto_extract_output_root) if auto_extract_output_root else (roots[0] if roots else _DEFAULT_MINERU_ROOTS[0])
        markdown_path = _extract_with_mineru(
            datasheet_url=datasheet_url,
            source_pdf_bytes=source_pdf_bytes,
            output_root=output_root,
            command=auto_extract_command or ("mineru",),
            backend=auto_extract_backend,
            timeout_seconds=auto_extract_timeout_seconds,
        )
    if markdown_path is None:
        return None

    source_dir = _resolve_mineru_source_dir(markdown_path)
    if source_dir is None:
        return None

    pdf_bytes = _render_dahua_camera_pdf(
        datasheet_url=datasheet_url,
        source_pdf_bytes=source_pdf_bytes,
        markdown_path=markdown_path,
        source_dir=source_dir,
        metadata=metadata,
        raw_text=raw_text or "",
        overrides=overrides,
    )
    if not pdf_bytes:
        return None
    return MinerUDatasheetTemplateRenderResult(
        pdf_bytes=pdf_bytes,
        variant="dahua_camera_markdown",
        markdown_path=markdown_path,
    )


def _extract_with_mineru(
    *,
    datasheet_url: str,
    source_pdf_bytes: bytes,
    output_root: Path,
    command: Sequence[str],
    backend: str,
    timeout_seconds: float,
) -> Path | None:
    executable = command[0] if command else "mineru"
    if shutil.which(executable) is None and not Path(executable).exists():
        return None
    output_root.mkdir(parents=True, exist_ok=True)
    stem = _safe_output_stem(datasheet_url)
    with tempfile.TemporaryDirectory(prefix="mineru-datasheet-") as tmp:
        input_path = Path(tmp) / f"{stem}.pdf"
        input_path.write_bytes(source_pdf_bytes)
        args = [*command, "-p", str(input_path), "-o", str(output_root)]
        if backend:
            args.extend(["-b", backend])
        try:
            subprocess.run(
                args,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=max(1.0, float(timeout_seconds or 300.0)),
            )
        except Exception:
            return None
    return find_mineru_markdown_path(
        datasheet_url=datasheet_url,
        metadata={},
        overrides=(),
        search_roots=(output_root,),
    )


def _render_dahua_camera_pdf(
    *,
    datasheet_url: str,
    source_pdf_bytes: bytes,
    markdown_path: Path,
    source_dir: Path,
    metadata: dict[str, Any],
    raw_text: str,
    overrides: Sequence[Any],
) -> bytes | None:
    text = _repair_text(markdown_path.read_text(encoding="utf-8", errors="ignore"))
    if "Technical Specification" not in text or "## Accessories" not in text:
        return None

    override_map = _override_map(overrides)
    original_model = _line_match(text, r"^#\s+([^\n]+)$", "")
    model = _model_from_override_or_text(
        override_map.get("product_name") or metadata.get("product_name") or original_model,
        text="\n".join((text, raw_text or "")),
        url=datasheet_url,
    )
    title = _apply_text_overrides(
        _line_match(text, r"^#\s+[^\n]+\s*\n\s*([^\n#!][^\n]+)", "Network Camera"),
        overrides,
    )
    intro = _apply_text_overrides(_intro_text(text), overrides)
    overview = _apply_text_overrides(_block_match(text, r"##\s+System Overview\s*(.*?)\s*##\s+Functions"), overrides)
    functions_block = _block_match(text, r"##\s+Functions\s*(.*?)\s*Technical Specification")
    accessories_block = _block_match(text, r"##\s+Accessories\s*(.*?)\s*##\s+Dimensions", "")
    dimensions_block = _block_match(text, r"##\s+Dimensions[^\n]*\s*(.*?)(?:www\.dahuasecurity\.com|$)", "")
    image_refs = _image_refs(text)
    if not image_refs:
        return None

    product_ref = image_refs[0]
    icon_ref = _first_existing_image_ref(source_dir, image_refs[1:3])
    sections = _parse_spec_sections(text)
    sections = _merge_pdfplumber_sections(sections, _extract_pdfplumber_spec_sections(source_pdf_bytes, page_index=1))
    sections = _apply_section_overrides(sections, overrides)
    if not sections:
        return None

    logos = _reference_logo_assets(source_pdf_bytes)
    series = _series_from_text(text=text, metadata=metadata, model=model)
    body_sections = _function_sections(functions_block, overrides)
    left_sections = body_sections[:3]
    right_sections = body_sections[3:]
    bullets = _feature_bullets(functions_block)
    if not bullets:
        bullets = _feature_bullets(text)[:10]

    network_head, network_tail = _split_section(_section_by_title(sections, "Network"), first_count=2)
    page2_left_sections = _pick_sections(sections, ("Camera", "Lens", "DORI Distance", "PTZ"))
    page2_right_sections = (
        *_pick_sections(sections, ("General Intelligence", "Artificial Intelligence", "Video", "Audio")),
        *([network_head] if network_head else []),
    )
    page3_left_sections = (
        *([network_tail] if network_tail else []),
        *_pick_sections(sections, ("Certification", "Port", "Power", "Environment", "Structure", "Ordering Information")),
    )
    accessories_section = _section_by_title(sections, "Accessories")
    accessory_model_table = _accessory_model_table(accessories_section)
    accessory_cards = _accessory_cards(accessories_block, source_dir=source_dir, accessories_section=accessories_section)
    mounting_html = _mounting_grid(accessories_block, source_dir=source_dir)
    dimension_ref = _first_existing_image_ref(source_dir, _image_refs(dimensions_block)) or _last_existing_image_ref(source_dir, image_refs)

    html_doc = _html_document(
        model=model,
        title=title,
        series=series,
        intro=intro,
        overview=overview,
        left_sections=left_sections,
        right_sections=right_sections,
        bullets=bullets,
        source_dir=source_dir,
        product_ref=product_ref,
        icon_ref=icon_ref,
        page2_left_sections=page2_left_sections,
        page2_right_sections=page2_right_sections,
        page3_left_sections=page3_left_sections,
        page3_right_sections=(),
        accessory_model_table=accessory_model_table,
        accessory_cards=accessory_cards,
        mounting_html=mounting_html,
        dimension_ref=dimension_ref,
        logos=logos,
    )
    return _html_to_pdf(html_doc)


def _is_dahua_url(url: str | None) -> bool:
    host = urlparse(str(url or "")).netloc.lower()
    return any(marker in host for marker in _DAHUA_HOST_MARKERS)


def _iter_markdown_paths(roots: Iterable[Path]) -> Iterable[Path]:
    seen: set[Path] = set()
    for root in roots:
        root = Path(root)
        if root.is_file() and root.suffix.lower() == ".md":
            resolved = root.resolve()
            if resolved not in seen:
                seen.add(resolved)
                yield root
            continue
        if not root.exists() or not root.is_dir():
            continue
        for markdown_path in root.rglob("*.md"):
            resolved = markdown_path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            yield markdown_path


def _model_candidates(
    *,
    datasheet_url: str,
    metadata: dict[str, Any],
    overrides: Sequence[Any],
) -> tuple[str, ...]:
    values: list[str] = []
    for item in overrides:
        field_name = str(getattr(item, "field_name", "") or "").lower()
        if field_name == "product_name":
            values.extend([str(getattr(item, "old_value", "") or ""), str(getattr(item, "value", "") or "")])
    values.extend([
        str(metadata.get("product_name") or ""),
        Path(urlparse(datasheet_url).path).stem,
        re.sub(r"(?i)[_-]?datasheet.*$", "", Path(urlparse(datasheet_url).path).stem).replace("_", "-"),
    ])
    candidates: list[str] = []
    for value in values:
        token = extract_product_model_token(value) or str(value or "").strip()
        token = re.sub(r"(?i)[_-]?datasheet.*$", "", token).replace("_", "-").strip(" -")
        if token and token.lower() not in {item.lower() for item in candidates}:
            candidates.append(token)
    return tuple(candidates)


def _score_markdown_path(markdown_path: Path, candidates: Sequence[str]) -> int:
    normalized_path = _normalize_lookup(" ".join(markdown_path.parts))
    score = 0
    for candidate in candidates:
        normalized_candidate = _normalize_lookup(candidate)
        if not normalized_candidate:
            continue
        if normalized_candidate in normalized_path:
            score += 80
        elif normalized_candidate.replace("-", "") in normalized_path.replace("-", ""):
            score += 55
    if "datasheet" in normalized_path:
        score += 8
    if markdown_path.parent.name.lower() == "txt":
        score += 6
    return score


def _looks_like_mineru_datasheet(text: str, markdown_path: Path) -> bool:
    if not (markdown_path.parent / "images").exists():
        return False
    lowered = text.lower()
    return "technical specification" in lowered and lowered.count("<table") >= 2


def _resolve_mineru_source_dir(markdown_path: Path) -> Path | None:
    for candidate in (markdown_path.parent, markdown_path.parent.parent):
        if (candidate / "images").exists():
            return candidate
    return None


def _safe_output_stem(datasheet_url: str) -> str:
    stem = Path(urlparse(datasheet_url).path).stem or "datasheet"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "datasheet"


def _repair_text(value: str) -> str:
    replacements = {
        "Dahua\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u201e\u00a2s": "Dahua's",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u201e\u00a2": "'",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u20ac\u0153": "-",
        "\u00e2\u201e\u00a2": "\u2122",
        "\u00c3\u00a2\u00e2\u20ac\u00b0\u00c2\u00a4": "<=",
        "\u00c3\u201a\u00c2\u00b0C": " C",
        "\u00c3\u201a\u00c2\u00b0F": " F",
        "\u00c3\u201a\u00c2\u00b0": " deg",
        "\u00c3\u201a\u00c2\u00b7": "*",
        "\u00c3\u0192\u00e2\u20ac\u201d": "x",
        "\u00c3\u017d\u00c2\u00a6": "Phi",
        "Darhua": "Dahua",
    }
    output = str(value or "")
    for old, new in replacements.items():
        output = output.replace(old, new)
    return output


def _compact(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _esc(value: object) -> str:
    return html.escape(_compact(value))


def _inline_text(value: object) -> str:
    text = _esc(value).replace(_PDF_LINE_BREAK, "<br>")
    text = re.sub(r"\s*<br>\s*", "<br>", text)
    text = re.sub(r"(?<=\d)\s*[x\u00d7]\s*(?=\d)", "&nbsp;\u00d7&nbsp;", text)
    return text.replace("\u2122", '<sup class="tm">TM</sup>')


def _spec_value_text(label: object, value: object) -> str:
    text = str(value or "")
    if _normalize_label(str(label or "")) == "resolution":
        text = text.replace(_PDF_LINE_BREAK, " ")
    return _inline_text(text)


def _line_match(text: str, pattern: str, default: str = "") -> str:
    match = re.search(pattern, text, re.M)
    return _compact(match.group(1)) if match else default


def _block_match(text: str, pattern: str, default: str = "") -> str:
    match = re.search(pattern, text, re.M | re.S)
    return match.group(1).strip() if match else default


def _intro_text(text: str) -> str:
    match = re.search(r"!\[\]\([^)]+\)\s*(.*?)\s*##\s+System Overview", text, re.S)
    return match.group(1).strip() if match else ""


def _image_refs(text: str) -> list[str]:
    refs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    refs.extend(re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', text, re.I))
    deduped: list[str] = []
    for ref in refs:
        ref = ref.strip()
        if ref and ref not in deduped:
            deduped.append(ref)
    return deduped


def _first_existing_image_ref(source_dir: Path, refs: Iterable[str]) -> str:
    for ref in refs:
        if _image_path(source_dir, ref).exists():
            return ref
    return ""


def _last_existing_image_ref(source_dir: Path, refs: Iterable[str]) -> str:
    for ref in reversed(list(refs)):
        if _image_path(source_dir, ref).exists():
            return ref
    return ""


def _data_uri(path: Path, cache: dict[Path, str]) -> str:
    path = path.resolve()
    cached = cache.get(path)
    if cached:
        return cached
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    uri = f"data:{mime};base64,{encoded}"
    cache[path] = uri
    return uri


def _image_path(source_dir: Path, ref: str) -> Path:
    path = Path(ref)
    if path.is_absolute():
        return path
    return source_dir / path


def _reference_logo_assets(source_pdf_bytes: bytes) -> dict[str, str]:
    assets: dict[str, str] = {}
    try:
        with fitz.open(stream=source_pdf_bytes, filetype="pdf") as doc:
            if doc.page_count < 1:
                return assets
            assets["dahua_top"] = _crop_pdf_asset(doc, 0, (464, 12, 580, 54))
            first_text = (doc[0].get_text("text") or "").lower()
            if "onvif" in first_text:
                assets["onvif"] = _crop_pdf_asset(doc, 0, (506, 720, 596, 760))
            last_page = doc.page_count - 1
            assets["dahua_bottom"] = _crop_pdf_asset(doc, last_page, (472, 716, 587, 754))
    except Exception:
        return {}
    return assets


def _crop_pdf_asset(doc: fitz.Document, page_index: int, rect: tuple[float, float, float, float]) -> str:
    page_index = max(0, min(page_index, doc.page_count - 1))
    pix = doc[page_index].get_pixmap(matrix=fitz.Matrix(3.2, 3.2), clip=fitz.Rect(rect), alpha=False)
    return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode("ascii")


def _override_map(overrides: Sequence[Any]) -> dict[str, str]:
    return {
        str(getattr(item, "field_name", "") or "").strip().lower(): str(getattr(item, "value", "") or "").strip()
        for item in overrides
        if not getattr(item, "is_deleted", False) and str(getattr(item, "value", "") or "").strip()
    }


def _model_from_override_or_text(value: object, *, text: str, url: str) -> str:
    token = extract_product_model_token(value)
    if token:
        return token
    for candidate in re.findall(r"\b(?:DH|DHI)-[A-Z0-9][A-Z0-9/-]*(?:-[A-Z0-9/-]+)*\b", text, re.I):
        return candidate.upper()
    stem = Path(urlparse(url).path).stem
    return re.sub(r"(?i)[_-]?datasheet.*$", "", stem).replace("_", "-") or "Dahua Device"


def _series_from_text(*, text: str, metadata: dict[str, Any], model: str) -> str:
    product_name = str(metadata.get("product_name") or "")
    for line in (line.strip() for line in text.splitlines() if line.strip()):
        if "|" in line and model.lower() in line.lower():
            return line.split("|", 1)[0].strip()
    if product_name and model.lower() in product_name.lower():
        series = product_name[: product_name.lower().find(model.lower())].strip(" |")
        if series:
            return series
    return "Lite AI Series"


def _feature_bullets(text: str) -> list[str]:
    items: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        cleaned = stripped.lstrip("*-\u00b7\u2022 ").strip()
        if cleaned != stripped and len(cleaned) >= 4:
            items.append(cleaned)
        if len(items) >= 10:
            break
    return items


def _function_sections(functions_block: str, overrides: Sequence[Any]) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    parts = re.split(r"^##\s+(.+)$", functions_block, flags=re.M)
    for index in range(1, len(parts), 2):
        heading = _compact(parts[index])
        body = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", parts[index + 1])
        body = body.split("<table", 1)[0]
        body = "\n".join(
            line
            for line in body.splitlines()
            if not line.strip().startswith(("*", "-", "\u00b7", "\u2022"))
        )
        body = _apply_text_overrides(body, overrides)
        if heading and body:
            sections.append((heading, _compact(body)))
    return sections


def _apply_text_overrides(value: str, overrides: Sequence[Any]) -> str:
    output = str(value or "")
    for item in overrides:
        if getattr(item, "is_deleted", False):
            continue
        old_value = str(getattr(item, "old_value", "") or "").strip()
        new_value = str(getattr(item, "value", "") or "").strip()
        if old_value and new_value:
            output = output.replace(old_value, new_value)
    return output


def _apply_section_overrides(
    sections: Sequence[MinerUSpecSection],
    overrides: Sequence[Any],
) -> tuple[MinerUSpecSection, ...]:
    updated: list[MinerUSpecSection] = []
    for section in sections:
        rows = tuple(
            (
                label,
                _override_value_for_section_row(
                    section_title=section.title,
                    label=label,
                    value=_apply_text_overrides(value, overrides),
                    overrides=overrides,
                ),
            )
            for label, value in section.rows
        )
        updated.append(MinerUSpecSection(section.title, rows))
    return tuple(updated)


def _override_value_for_section_row(
    *,
    section_title: str,
    label: str,
    value: str,
    overrides: Sequence[Any],
) -> str:
    for item in overrides:
        if getattr(item, "is_deleted", False):
            continue
        new_value = str(getattr(item, "value", "") or "").strip()
        if not new_value:
            continue
        if _override_matches_section_row(item, section_title=section_title, label=label, value=value):
            return new_value
    return value


def _override_matches_section_row(item: Any, *, section_title: str, label: str, value: str) -> bool:
    field_name = _field_key(getattr(item, "field_name", ""))
    section_key = _field_key(section_title)
    label_key = _field_key(label)
    if not field_name or not label_key:
        return False

    candidates = {label_key}
    if section_key:
        candidates.add(f"{section_key}_{label_key}")
    for source in (getattr(item, "display_label", None), getattr(item, "source_label", None)):
        display_key = _field_key(_strip_label_section_prefix(str(source or "")))
        if display_key and display_key == label_key:
            candidates.add(display_key)
            if section_key:
                candidates.add(f"{section_key}_{display_key}")

    if field_name in candidates:
        return True

    old_value = _compact(getattr(item, "old_value", "")).lower()
    if old_value and old_value == _compact(value).lower():
        return field_name.endswith(f"_{label_key}") or field_name == label_key
    return False


def _strip_label_section_prefix(value: str) -> str:
    value = _compact(value)
    if " - " in value:
        return value.rsplit(" - ", 1)[-1]
    if ":" in value:
        return value.rsplit(":", 1)[-1]
    return value


def _field_key(value: object) -> str:
    normalized = _compact(value).lower().replace("/", " ")
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized)
    return re.sub(r"_+", "_", normalized).strip("_")


def _parse_spec_sections(text: str) -> tuple[MinerUSpecSection, ...]:
    tables = re.findall(r"<table\b[^>]*>.*?</table>", text, re.I | re.S)
    sections: dict[str, list[tuple[str, str]]] = {}
    current_title = ""

    for table in tables:
        rows = _table_rows(table)
        if not rows:
            continue
        if _looks_like_ordering_table(rows):
            _extend_section(sections, "Ordering Information", _ordering_rows(rows))
            current_title = "Ordering Information"
            continue
        if _looks_like_accessory_table(rows):
            _extend_section(sections, "Accessories", _accessory_rows(rows))
            current_title = "Accessories"
            continue
        if _looks_like_mounting_table(rows):
            continue
        index = 0
        while index < len(rows):
            row = rows[index]
            cells = [cell for cell in row if cell]
            if not cells:
                index += 1
                continue
            if (
                _section_title(cells[0]) == "DORI Distance"
                and len(cells) >= 5
                and index + 1 < len(rows)
            ):
                value_cells = [cell for cell in rows[index + 1] if cell]
                if len(value_cells) >= len(cells) - 1:
                    _extend_section(
                        sections,
                        "DORI Distance",
                        zip(cells[1:], value_cells[: len(cells) - 1]),
                    )
                    current_title = "DORI Distance"
                    index += 2
                    continue
            title = _section_title(cells[0])
            if title == "Technical Specification":
                index += 1
                continue
            if title:
                repeated_title_value = _compact(" ".join(cells[1:]))
                if title == current_title and repeated_title_value:
                    _extend_section(sections, current_title, ((title, repeated_title_value),))
                    index += 1
                    continue
                current_title = title
                if len(cells) == 1:
                    index += 1
                    continue
                cells = cells[1:]
                if not cells:
                    index += 1
                    continue
            label = cells[0]
            if _section_title(label):
                current_title = _section_title(label) or current_title
                index += 1
                continue
            hinted = _ROW_SECTION_HINTS.get(_normalize_label(label))
            if _normalize_label(label) == "protocol" and current_title == "PTZ":
                hinted = None
            if hinted and hinted != current_title:
                current_title = hinted
            if not current_title:
                index += 1
                continue
            value = _compact(" ".join(cells[1:]))
            if not value and len(cells) == 1:
                index += 1
                continue
            _extend_section(sections, current_title, ((label, value),))
            index += 1

    ordered: list[MinerUSpecSection] = []
    for title in _SECTION_ORDER:
        rows = sections.get(title)
        if rows:
            ordered.append(MinerUSpecSection(title=title, rows=tuple(rows)))
    return tuple(ordered)


def _table_rows(table_html: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for row_html in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table_html, re.I | re.S):
        cells: list[str] = []
        for cell_html in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row_html, re.I | re.S):
            clean = re.sub(r"<img\b[^>]*>", " ", cell_html, flags=re.I)
            clean = re.sub(r"<[^>]+>", " ", clean)
            clean = html.unescape(clean)
            cells.append(_compact(clean))
        if any(cells):
            rows.append(cells)
    return rows


def _section_title(value: str) -> str:
    normalized = _compact(value).lower()
    for title in _SECTION_TITLES:
        if normalized == title.lower():
            return title
    return ""


def _normalize_label(value: str) -> str:
    return re.sub(r"[^a-z0-9/+ ]+", "", _compact(value).lower())


def _normalize_lookup(value: str) -> str:
    return re.sub(r"[^a-z0-9-]+", " ", str(value or "").lower()).strip()


def _extend_section(
    sections: dict[str, list[tuple[str, str]]],
    title: str,
    rows: Iterable[tuple[str, str]],
) -> None:
    bucket = sections.setdefault(title, [])
    for label, value in rows:
        label = _compact(label)
        value = _compact(value)
        if not label:
            continue
        if not value and bucket:
            continue
        bucket.append((label, value))


def _looks_like_ordering_table(rows: list[list[str]]) -> bool:
    flat = " ".join(cell.lower() for row in rows[:2] for cell in row)
    return "type" in flat and "model" in flat and "description" in flat


def _looks_like_accessory_table(rows: list[list[str]]) -> bool:
    flat = " ".join(cell.lower() for row in rows[:2] for cell in row)
    return "accessories" in flat and "description" in flat


def _looks_like_mounting_table(rows: list[list[str]]) -> bool:
    flat = " ".join(cell.lower() for row in rows[:3] for cell in row)
    mount_markers = ("ceiling mount", "junction mount", "power box mount", "pole mount", "corner mount")
    return sum(1 for marker in mount_markers if marker in flat) >= 3


def _ordering_rows(rows: list[list[str]]) -> tuple[tuple[str, str], ...]:
    parsed: list[tuple[str, str, str]] = []
    current_type = ""
    pending_model = ""
    for row in rows:
        cells = [cell for cell in row if cell]
        if not cells or cells[0].lower() in {"type", "model"}:
            continue
        if len(cells) >= 3 and _looks_like_ordering_model(cells[1]):
            current_type = _format_ordering_type(cells[0]) or current_type
            parsed.append((current_type, cells[1], _compact(" ".join(cells[2:]))))
            pending_model = ""
            continue
        if len(cells) >= 2 and _looks_like_ordering_model(cells[0]):
            model = cells[0]
            desc = _compact(" ".join(cells[1:]))
            if desc:
                parsed.append((current_type, model, desc))
                pending_model = ""
            else:
                pending_model = model
            continue
        if len(cells) == 1 and _looks_like_ordering_model(cells[0]):
            pending_model = cells[0]
            continue
        if len(cells) == 1 and pending_model and _looks_like_ordering_description(cells[0]):
            parsed.append((current_type, pending_model, cells[0]))
            pending_model = ""

    type_values = [item[0] for item in parsed if item[0]]
    if type_values:
        first_type = type_values[0]
        if any(value.lower() == "camera" for value in type_values[1:]) and first_type.lower() != "camera":
            combined_type = _format_ordering_type(f"{first_type} Camera")
            parsed = [(combined_type, model, desc) for _type, model, desc in parsed]
        elif all(value == first_type or not value for value in type_values):
            parsed = [(first_type, model, desc) for _type, model, desc in parsed]

    return tuple(
        (type_name, _ORDERING_VALUE_SEPARATOR.join((model, desc)))
        for type_name, model, desc in parsed
        if model and desc
    )


def _looks_like_ordering_model(value: str) -> bool:
    return bool(re.search(r"\b(?:DH-)?[A-Z]{0,4}\d[A-Z0-9]*-[A-Z0-9-]+\b", _compact(value), re.I))


def _looks_like_ordering_description(value: str) -> bool:
    lowered = _compact(value).lower()
    return "network camera" in lowered or "wdr" in lowered or "pal" in lowered or "ntsc" in lowered


def _format_ordering_type(value: str) -> str:
    text = _compact(value)
    text = re.sub(r"(?i)([A-Z0-9])Camera\b", r"\1 Camera", text)
    return text


def _accessory_rows(rows: list[list[str]]) -> tuple[tuple[str, str], ...]:
    output: list[tuple[str, str]] = []
    for row in rows:
        cells = [cell for cell in row if cell]
        if len(cells) >= 3 and cells[0].lower() == "accessories":
            output.append((cells[1], cells[2]))
        elif len(cells) >= 2 and cells[0].lower() not in {"model", "accessories"}:
            output.append((cells[0], cells[1]))
    return tuple(output)


def _extract_pdfplumber_spec_sections(
    source_pdf_bytes: bytes,
    *,
    page_index: int,
) -> tuple[MinerUSpecSection, ...]:
    try:
        import pdfplumber
    except Exception:
        return ()

    try:
        with pdfplumber.open(io.BytesIO(source_pdf_bytes)) as document:
            if page_index < 0 or page_index >= len(document.pages):
                return ()
            tables = document.pages[page_index].extract_tables()
    except Exception:
        return ()
    return _sections_from_pdfplumber_tables(tables)


def _sections_from_pdfplumber_tables(
    tables: Sequence[Sequence[Sequence[object | None]]],
) -> tuple[MinerUSpecSection, ...]:
    blocks: list[str] = ["Technical Specification"]
    for table in tables:
        rows: list[str] = []
        for row in table:
            if not row:
                continue
            cells = [f"<td>{_pdfplumber_cell_html(cell)}</td>" for cell in row if _compact(cell)]
            if cells:
                rows.append("<tr>" + "".join(cells) + "</tr>")
        if rows:
            blocks.append("<table>" + "".join(rows) + "</table>")
    if len(blocks) == 1:
        return ()
    return _parse_spec_sections("\n".join(blocks))


def _pdfplumber_cell_html(value: object) -> str:
    return html.escape(str(value)).replace("\n", f" {_PDF_LINE_BREAK} ")


def _merge_pdfplumber_sections(
    sections: Sequence[MinerUSpecSection],
    repaired_sections: Sequence[MinerUSpecSection],
) -> tuple[MinerUSpecSection, ...]:
    if not sections or not repaired_sections:
        return tuple(sections)

    merged_map = {section.title: section for section in sections if section.title}
    for section in repaired_sections:
        if section.title in _PDF_TABLE_REPAIR_TITLES and section.rows:
            original = merged_map.get(section.title)
            merged_map[section.title] = (
                MinerUSpecSection(section.title, _merge_section_rows(section.rows, original.rows))
                if original is not None
                else section
            )

    output: list[MinerUSpecSection] = []
    seen_titles: set[str] = set()
    for title in _SECTION_ORDER:
        section = merged_map.get(title)
        if section is not None:
            output.append(section)
            seen_titles.add(title)
    for section in sections:
        if not section.title or section.title not in seen_titles:
            output.append(section)
    return tuple(output)


def _merge_section_rows(
    preferred_rows: Sequence[tuple[str, str]],
    fallback_rows: Sequence[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    merged = list(preferred_rows)
    seen_labels = {_normalize_label(label) for label, _value in preferred_rows if label}
    for label, value in fallback_rows:
        if not label or _normalize_label(label) in seen_labels:
            continue
        merged.append((label, value))
    return tuple(merged)


def _pick_sections(sections: Sequence[MinerUSpecSection], names: Sequence[str]) -> tuple[MinerUSpecSection, ...]:
    section_map = {section.title: section for section in sections}
    return tuple(section_map[name] for name in names if name in section_map)


def _section_by_title(sections: Sequence[MinerUSpecSection], title: str) -> MinerUSpecSection | None:
    return next((section for section in sections if section.title == title), None)


def _split_section(
    section: MinerUSpecSection | None,
    *,
    first_count: int,
) -> tuple[MinerUSpecSection | None, MinerUSpecSection | None]:
    if section is None:
        return None, None
    first_rows = section.rows[:first_count]
    rest_rows = section.rows[first_count:]
    first = MinerUSpecSection(section.title, first_rows) if first_rows else None
    rest = MinerUSpecSection("", rest_rows) if rest_rows else None
    return first, rest


def _rewrite_image_sources(fragment: str, *, source_dir: Path, cache: dict[Path, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        return f'src="{_data_uri(_image_path(source_dir, match.group(1)), cache)}"'

    return re.sub(r'src=["\']([^"\']+)["\']', replace, fragment)


_ACCESSORY_CARD_ORDER = (
    "PFA111",
    "DC12V/3A",
    "PFA140",
    "PFB300C",
    "PFA120",
    "PFA150",
    "PFA151",
    "PFB303S",
)


def _accessory_model_table(section: MinerUSpecSection | None) -> str:
    if section is None or not section.rows:
        return ""
    entries = [(model, desc) for model, desc in section.rows if model and desc]
    if not entries:
        return ""
    rows: list[str] = []
    for index, (model, desc) in enumerate(entries):
        label_cell = (
            f'<td class="accessory-table-label" rowspan="{len(entries)}">Accessories</td>'
            if index == 0
            else ""
        )
        rows.append(
            "<tr>"
            f"{label_cell}"
            f'<td class="accessory-model">{_inline_text(model)}</td>'
            f'<td class="accessory-desc">{_inline_text(desc)}</td>'
            "</tr>"
        )
    return (
        '<section class="spec-card tight accessory-model-list">'
        f'<table class="accessory-table">{"".join(rows)}</table></section>'
    )


def _accessory_cards(
    accessories_block: str,
    *,
    source_dir: Path,
    accessories_section: MinerUSpecSection | None = None,
) -> str:
    cache: dict[Path, str] = {}
    items = _accessory_items(accessories_block, source_dir=source_dir, accessories_section=accessories_section)
    if not items:
        return ""

    included = [item for item in items if item[3] == "included"] or items[:1]
    optional = [item for item in items if item[3] != "included"]
    optional = sorted(optional, key=lambda item: _ACCESSORY_CARD_ORDER.index(item[0]) if item[0] in _ACCESSORY_CARD_ORDER else 99)

    def card(item: tuple[str, str, str, str]) -> str:
        code, desc, ref, _group = item
        image_path = _image_path(source_dir, ref)
        image_html = f'<img src="{_data_uri(image_path, cache)}" alt="{_esc(code)}">' if image_path.exists() else ""
        return (
            '<div class="acc-card">'
            f"{image_html}<strong>{_esc(code)}</strong><span>{_esc(desc)}</span></div>"
        )

    parts = ['<div class="accessories-title">Accessories</div>']
    if included:
        parts.append('<div class="subhead">Included:</div>')
        parts.append('<div class="acc-grid included-grid">' + "".join(card(item) for item in included) + "</div>")
    if optional:
        parts.append('<div class="subhead optional-head">Optional:</div>')
        parts.append('<div class="acc-grid">' + "".join(card(item) for item in optional) + "</div>")
    return "".join(parts)


def _accessory_items(
    accessories_block: str,
    *,
    source_dir: Path,
    accessories_section: MinerUSpecSection | None,
) -> list[tuple[str, str, str, str]]:
    rows = list(accessories_section.rows if accessories_section is not None else ())
    descriptions = {model: desc for model, desc in rows}
    groups: dict[str, str] = {}
    refs_by_code: dict[str, str] = {}
    unassigned_refs: list[str] = []
    group = "optional"
    pending_ref: str | None = None
    pending_ref_used = False

    def close_pending() -> None:
        nonlocal pending_ref, pending_ref_used
        if pending_ref and not pending_ref_used:
            unassigned_refs.append(pending_ref)
        pending_ref = None
        pending_ref_used = False

    for raw_line in accessories_block.splitlines():
        line = _compact(raw_line)
        if not line:
            continue
        heading = re.sub(r"^#+\s*", "", line).strip(":").lower()
        if heading == "included":
            close_pending()
            group = "included"
            continue
        if heading == "optional":
            close_pending()
            group = "optional"
            continue
        img_match = re.search(r"!\[[^\]]*\]\(([^)]+)\)", line)
        if img_match:
            close_pending()
            pending_ref = img_match.group(1)
            pending_ref_used = False
            continue
        if line.startswith("<table"):
            close_pending()
            break
        code_match = re.match(r"((?:PFA|PFB)\d+[A-Z]?|DC12V/3A)\b\s*(.*)", line, re.I)
        if not code_match:
            continue
        code = code_match.group(1).upper()
        desc = _clean_accessory_desc(code_match.group(2))
        if desc:
            descriptions.setdefault(code, desc)
        groups[code] = group
        if pending_ref and code not in refs_by_code:
            if code in {"DC12V/3A", "PFA120", "PFA151"} and unassigned_refs:
                refs_by_code[code] = unassigned_refs.pop(0)
                unassigned_refs.append(pending_ref)
            else:
                refs_by_code[code] = pending_ref
                pending_ref_used = True
    close_pending()

    for code in ("PFA151", "PFA120", "DC12V/3A"):
        if code in descriptions and code not in refs_by_code and unassigned_refs:
            refs_by_code[code] = unassigned_refs.pop(0)

    output: list[tuple[str, str, str, str]] = []
    for code, desc in rows:
        if not re.match(r"^(?:PFA|PFB)\d+[A-Z]?|DC12V/3A$", code, re.I):
            continue
        ref = refs_by_code.get(code)
        if not ref and unassigned_refs:
            ref = unassigned_refs.pop(0)
        output.append((code, descriptions.get(code, desc), ref or "", groups.get(code, "optional")))
    return output


def _clean_accessory_desc(value: str) -> str:
    desc = _compact(value)
    desc = re.sub(r"\b(?:Included|Optional)\s*:?\s*$", "", desc, flags=re.I).strip()
    return desc


def _mounting_grid(accessories_block: str, *, source_dir: Path) -> str:
    tables = re.findall(r"<table\b[^>]*>.*?</table>", accessories_block, re.I | re.S)
    if not tables:
        return ""
    table = tables[-1]
    rows = _table_cells_with_images(table)
    if not rows:
        return ""
    cache: dict[Path, str] = {}
    title_rows = [
        row for row in rows
        if len(row) >= 3 and _looks_like_mount_title_row([cell["text"] for cell in row])
    ]
    top_titles = [cell["text"] for cell in title_rows[0]][:3] if title_rows else [
        "Ceiling Mount",
        "Junction Mount",
        "Power Box Mount",
    ]
    bottom_titles = [cell["text"] for cell in title_rows[1]][:3] if len(title_rows) > 1 else [
        "Pole Mount",
        "Corner Mount",
        "Parapet Mount",
    ]
    top_codes = _mount_codes_after_title(rows, top_titles) or [
        "PFA111+PFB300C",
        "PFB305W + PFA120",
        "PFB305W + PFA140",
    ]
    bottom_codes = _mount_codes_after_title(rows, bottom_titles) or [
        "PFB305W+PFA150",
        "PFB305W+PFA151",
        "PFA111+PFB303S",
    ]
    image_rows = [sum((cell["images"] for cell in row), []) for row in rows if any(cell["images"] for cell in row)]
    if len(image_rows) >= 2 and len(image_rows[0]) >= 3:
        top_images = image_rows[0][:3]
        bottom_images = image_rows[1][:3] if len(image_rows) > 1 else []
        if len(rows) and any(len(row) == 1 and len(row[0]["images"]) >= 3 for row in rows):
            top_images = [top_images[2], top_images[0], top_images[1]]
    else:
        refs = _image_refs(table)
        if len(refs) < 6:
            return _mounting_table_fallback(accessories_block, source_dir=source_dir)
        top_images = [refs[2], refs[0], refs[1]]
        bottom_images = refs[3:6]
    items = list(zip(top_titles, top_codes, top_images)) + list(zip(bottom_titles, bottom_codes, bottom_images))
    cells = []
    for title, code, ref in items:
        image_path = _image_path(source_dir, ref)
        image_html = f'<img src="{_data_uri(image_path, cache)}" alt="{_esc(title)}">' if image_path.exists() else ""
        cells.append(
            '<div class="mount-cell">'
            f'<div class="mount-title">{_inline_text(title)}</div>'
            f'<div class="mount-code">{_inline_text(code)}</div>'
            f"{image_html}</div>"
        )
    return '<div class="mounting-grid">' + "".join(cells) + "</div>"


def _mounting_table_fallback(accessories_block: str, *, source_dir: Path) -> str:
    tables = re.findall(r"<table\b[^>]*>.*?</table>", accessories_block, re.I | re.S)
    if not tables:
        return ""
    cache: dict[Path, str] = {}
    table = _rewrite_image_sources(tables[-1], source_dir=source_dir, cache=cache)
    table = re.sub(r"<table\b[^>]*>", '<table class="mount-table">', table, count=1, flags=re.I)
    return table


def _table_cells_with_images(table_html: str) -> list[list[dict[str, Any]]]:
    rows: list[list[dict[str, Any]]] = []
    for row_html in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table_html, re.I | re.S):
        row: list[dict[str, Any]] = []
        for cell_match in re.finditer(r"<t[dh]\b([^>]*)>(.*?)</t[dh]>", row_html, re.I | re.S):
            attrs = cell_match.group(1)
            cell_html = cell_match.group(2)
            images = _image_refs(cell_html)
            clean = re.sub(r"<img\b[^>]*>", " ", cell_html, flags=re.I)
            clean = re.sub(r"<[^>]+>", " ", clean)
            text = _compact(html.unescape(clean))
            colspan_match = re.search(r"colspan\s*=\s*[\"']?(\d+)", attrs, re.I)
            colspan = int(colspan_match.group(1)) if colspan_match else 1
            row.append({"text": text, "images": images, "colspan": colspan})
        if row:
            rows.append(row)
    return rows


def _looks_like_mount_title_row(values: Sequence[str]) -> bool:
    text = " ".join(_compact(value).lower() for value in values)
    return "mount" in text and not re.search(r"\b(?:PFA|PFB)\d+|DC12V", text, re.I)


def _mount_codes_after_title(rows: list[list[dict[str, Any]]], titles: Sequence[str]) -> list[str]:
    title_index = next(
        (
            index
            for index, row in enumerate(rows)
            if len(row) >= 3 and [cell["text"] for cell in row[:3]] == list(titles)
        ),
        -1,
    )
    if title_index < 0:
        return []
    for row in rows[title_index + 1:]:
        texts = [cell["text"] for cell in row if cell["text"]]
        if not texts:
            continue
        if _looks_like_mount_title_row(texts):
            return []
        codes = re.findall(r"(?:PFA|PFB)\d+[A-Z]?(?:\s*\+\s*(?:PFA|PFB)\d+[A-Z]?)*", " ".join(texts), re.I)
        if len(texts) >= 3:
            return texts[:3]
        if len(codes) >= 3:
            return [_compact(code) for code in codes[:3]]
    return []


def _html_document(
    *,
    model: str,
    title: str,
    series: str,
    intro: str,
    overview: str,
    left_sections: Sequence[tuple[str, str]],
    right_sections: Sequence[tuple[str, str]],
    bullets: Sequence[str],
    source_dir: Path,
    product_ref: str,
    icon_ref: str,
    page2_left_sections: Sequence[MinerUSpecSection],
    page2_right_sections: Sequence[MinerUSpecSection],
    page3_left_sections: Sequence[MinerUSpecSection],
    page3_right_sections: Sequence[MinerUSpecSection],
    accessory_model_table: str,
    accessory_cards: str,
    mounting_html: str,
    dimension_ref: str,
    logos: dict[str, str],
) -> str:
    cache: dict[Path, str] = {}
    product_uri = _data_uri(_image_path(source_dir, product_ref), cache)
    icon_html = ""
    if icon_ref:
        icon_html = f'<img class="icon-strip-image" src="{_data_uri(_image_path(source_dir, icon_ref), cache)}" alt="Feature icons">'
    dimension_html = ""
    if dimension_ref:
        dimension_html = f'<img class="dimension-img" src="{_data_uri(_image_path(source_dir, dimension_ref), cache)}" alt="Dimensions">'
    onvif = f'<img class="onvif-logo" src="{logos["onvif"]}" alt="ONVIF">' if logos.get("onvif") else ""
    page2_left_cards = '<div class="main-spec-title">Technical Specification</div>' + "".join(
        _spec_section_html(section) for section in page2_left_sections
    )
    page2_right_cards = "".join(_spec_section_html(section, tight=True) for section in page2_right_sections)
    page3_left_cards = "".join(_spec_section_html(section, tight=True) for section in page3_left_sections)
    page3_right_cards = "".join(_spec_section_html(section, tight=True) for section in page3_right_sections)
    bullet_html = "".join(f"<li>{_esc(item)}</li>" for item in bullets)
    overview_html = _body_sections_html((("System Overview", overview),))
    left_functions_html = _body_sections_html(left_sections)
    right_html = _body_sections_html(right_sections)

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>{_esc(model)} MinerU Datasheet Template</title>
<style>{_CSS}</style>
</head>
<body>
<section class="page cover-page">
  <div class="top-header"><span class="series-text">{_esc(series)}</span><span class="pipe">|</span><span class="header-model">{_esc(model)}</span><img class="dahua-logo" src="{logos.get("dahua_top", "")}" alt="Dahua Technology"></div>
  <div class="title-band"><h1>{_esc(model)}</h1><p>{_esc(title)}</p></div>
  <div class="cover-top-grid">
    <div class="visual-col">
      <img class="product-image" src="{product_uri}" alt="{_esc(model)}">
    </div>
    <div class="feature-col">
      <ul class="feature-list">{bullet_html}</ul>
      {icon_html}
    </div>
  </div>
  <div class="cover-body-grid">
    <div class="cover-copy-left">
      <p class="intro-text">{_esc(intro)}</p>
      {overview_html}
      <div class="cover-band-header">Functions</div>
      {left_functions_html}
    </div>
    <div class="cover-copy-right">{right_html}</div>
  </div>
  {onvif}
  <div class="footer">www.dahuasecurity.com</div>
</section>
<section class="page spec-page">
  {_mini_header(model=model, series=series, logo=logos.get("dahua_top", ""))}
  <div class="blue-line"></div>
  <div class="spec-grid page2-grid"><div class="page2-left">{page2_left_cards}</div><div class="page2-right">{page2_right_cards}</div></div>
  <div class="footer">www.dahuasecurity.com</div>
</section>
<section class="page spec-page">
  {_mini_header(model=model, series=series, logo=logos.get("dahua_top", ""))}
  <div class="blue-line"></div>
  <div class="spec-grid page3-grid"><div class="page3-left">{page3_left_cards}</div><div class="page3-right">{page3_right_cards}{accessory_model_table}{accessory_cards}</div></div>
  <div class="footer">www.dahuasecurity.com</div>
</section>
<section class="page spec-page drawings-page">
  {_mini_header(model=model, series=series, logo=logos.get("dahua_top", ""))}
  <div class="blue-line"></div>
  <section class="drawing-card mounting-card"><h3>Mounting Options</h3>{mounting_html}</section>
  <section class="drawing-card dimensions-card"><h3>Dimensions (mm [inch])</h3>{dimension_html}</section>
  <p class="rev-note">Rev 001.001. Design and specifications are subject to change without notice. Pictures are for reference only.</p>
  <img class="bottom-logo" src="{logos.get("dahua_bottom", "")}" alt="Dahua Technology">
  <div class="footer">www.dahuasecurity.com</div>
</section>
</body>
</html>"""


def _mini_header(*, model: str, series: str, logo: str) -> str:
    return (
        '<div class="top-header">'
        f'<span class="series-text">{_esc(series)}</span><span class="pipe">|</span>'
        f'<span class="header-model">{_esc(model)}</span>'
        f'<img class="dahua-logo" src="{logo}" alt="Dahua Technology"></div>'
    )


def _body_sections_html(sections: Sequence[tuple[str, str]]) -> str:
    return "".join(
        f'<section class="body-section"><h3>{_inline_text(title)}</h3><p>{_inline_text(body)}</p></section>'
        for title, body in sections
        if body
    )


def _spec_section_html(section: MinerUSpecSection, *, tight: bool = False) -> str:
    if section.title == "DORI Distance":
        return _dori_section_html(section, tight=tight)
    if section.title == "Ordering Information":
        return _ordering_section_html(section, tight=tight)

    rows = "".join(
        f"<tr><td>{_inline_text(label)}</td><td>{_spec_value_text(label, value)}</td></tr>"
        for label, value in section.rows
        if value
    )
    if not rows:
        return ""
    class_name = "spec-card tight" if tight else "spec-card"
    heading = f"<h3>{_esc(section.title)}</h3>" if section.title else ""
    return f'<section class="{class_name}">{heading}<table>{rows}</table></section>'


def _dori_section_html(section: MinerUSpecSection, *, tight: bool = False) -> str:
    columns = [(label, value) for label, value in section.rows if label and value]
    if not columns:
        return ""
    class_name = "spec-card dori-card tight" if tight else "spec-card dori-card"
    headers = "".join(f"<th>{_inline_text(label)}</th>" for label, _value in columns)
    values = "".join(f"<td>{_inline_text(value)}</td>" for _label, value in columns)
    return (
        f'<section class="{class_name}"><table>'
        f'<tr><td class="dori-label" rowspan="2">{_inline_text(section.title)}</td>{headers}</tr>'
        f"<tr>{values}</tr></table></section>"
    )


def _ordering_section_html(section: MinerUSpecSection, *, tight: bool = False) -> str:
    entries: list[tuple[str, str, str]] = []
    for type_name, value in section.rows:
        parts = value.split(_ORDERING_VALUE_SEPARATOR, 1)
        if len(parts) != 2:
            entries.append((type_name, type_name, value))
            continue
        entries.append((type_name, parts[0], parts[1]))
    if not entries:
        return ""
    class_name = "spec-card ordering-card tight" if tight else "spec-card ordering-card"
    rows: list[str] = ["<tr><th>Type</th><th>Model</th><th>Description</th></tr>"]
    index = 0
    while index < len(entries):
        type_name = entries[index][0]
        group_end = index + 1
        while group_end < len(entries) and entries[group_end][0] == type_name:
            group_end += 1
        group = entries[index:group_end]
        for offset, (_type_name, model, desc) in enumerate(group):
            type_cell = (
                f'<td class="ordering-type" rowspan="{len(group)}">{_inline_text(type_name)}</td>'
                if offset == 0
                else ""
            )
            rows.append(f"<tr>{type_cell}<td>{_inline_text(model)}</td><td>{_inline_text(desc)}</td></tr>")
        index = group_end
    return (
        f'<section class="{class_name}"><h3>{_esc(section.title)}</h3>'
        f"<table>{''.join(rows)}</table></section>"
    )


_CSS = """
@page { size: Letter; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
:root {
  --brand-blue: #3479be;
  --header-fill: #cfd3d6;
  --header-text: #111;
  --accent-blue: #2371b7;
}
sup.tm {
  font-size: 58%;
  line-height: 0;
  vertical-align: super;
}
body {
  background: #fff;
  color: #222;
  font-family: Arial, Helvetica, sans-serif;
  font-size: 6.8pt;
  line-height: 1.24;
}
.page {
  position: relative;
  width: 612pt;
  height: 792pt;
  overflow: hidden;
  page-break-after: always;
  padding: 21pt 35pt 22pt;
  background: #fff;
}
.page:last-child { page-break-after: auto; }
.top-header {
  height: 43pt;
  display: flex;
  align-items: flex-start;
  gap: 8pt;
  color: #111;
  font-size: 11pt;
  line-height: 1;
}
.cover-page .top-header {
  height: 45pt;
  font-size: 11.4pt;
}
.series-text { color: var(--accent-blue); }
.pipe { color: #777; font-size: 10.2pt; }
.header-model { color: #111; }
.dahua-logo {
  width: 102pt;
  height: auto;
  object-fit: contain;
  margin-left: auto;
  margin-top: -1pt;
}
.title-band {
  margin: 0 -35pt 14pt;
  height: 70pt;
  padding: 13pt 35pt 0;
  background: var(--brand-blue);
  color: #fff;
}
.title-band h1 {
  margin: 0 0 4pt;
  font-size: 22.8pt;
  line-height: 1;
  font-weight: 400;
}
.title-band p {
  margin: 0;
  font-size: 11pt;
  line-height: 1.1;
}
.cover-top-grid {
  display: grid;
  grid-template-columns: 252pt 283pt;
  column-gap: 18pt;
}
.cover-body-grid {
  display: grid;
  grid-template-columns: 252pt 283pt;
  column-gap: 18pt;
  margin-top: 10pt;
}
.product-image {
  display: block;
  width: 154pt;
  max-height: 188pt;
  object-fit: contain;
  margin: 0 auto 0;
}
.intro-text,
.body-section p {
  margin: 0 0 6pt;
  color: #555;
  font-size: 7.45pt;
  line-height: 1.46;
}
.cover-copy-left .intro-text {
  margin-bottom: 7pt;
}
.body-section { margin-bottom: 6pt; }
.body-section h3 {
  margin: 0 0 2.6pt;
  color: #111;
  font-size: 7.25pt;
  line-height: 1.1;
}
.cover-band-header,
.cover-copy-left > .body-section:first-of-type h3 {
  background: var(--header-fill);
  color: var(--header-text);
  padding: 2.2pt 4pt;
  font-size: 7.45pt;
  font-weight: 700;
}
.cover-band-header {
  margin: 2pt 0 5pt;
  line-height: 1;
}
.feature-list {
  margin: 1pt 0 9pt 10pt;
  padding: 0;
  color: #555;
  font-size: 7.2pt;
  line-height: 1.58;
}
.feature-list li { margin-bottom: 3pt; }
.icon-strip-image {
  display: block;
  width: 258pt;
  max-height: 41pt;
  object-fit: contain;
  object-position: left center;
  margin: 4pt 0 0 0;
}
.onvif-logo {
  position: absolute;
  right: 36pt;
  bottom: 26pt;
  width: 62pt;
  height: auto;
  object-fit: contain;
}
.footer {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 13pt;
  border-top: 1.6pt solid #2b70b7;
  padding-top: 4pt;
  text-align: center;
  color: #777;
  font-size: 4.8pt;
}
.spec-page .dahua-logo {
  display: none;
}
.blue-line {
  height: 3pt;
  background: var(--brand-blue);
  margin-bottom: 7pt;
}
.spec-grid {
  display: grid;
  grid-template-columns: 269pt 269pt;
  column-gap: 14pt;
}
.spec-card,
.drawing-card {
  break-inside: avoid;
  margin: 0 0 4.4pt;
}
.main-spec-title,
.drawing-card h3 {
  margin: 0;
  padding: 2.2pt 4pt;
  background: var(--header-fill);
  color: var(--header-text);
  font-size: 6.35pt;
  line-height: 1;
  font-weight: 700;
}
.main-spec-title {
  border-bottom: 0.7pt solid #fff;
}
.spec-card h3 {
  margin: 0;
  padding: 2.3pt 4pt 2.1pt;
  background: #fff;
  color: #111;
  font-size: 7.25pt;
  line-height: 1;
  font-weight: 400;
}
.spec-card table,
.mount-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  font-size: 7.05pt;
  line-height: 1.22;
}
.spec-card td,
.spec-card th,
.mount-table td {
  border: 0.7pt solid #fff;
  background: #eeeeef;
  padding: 3.05pt 3.35pt;
  vertical-align: top;
  overflow-wrap: break-word;
  word-break: normal;
}
.spec-card th {
  font-weight: 700;
  text-align: left;
}
.spec-card td:first-child {
  width: 34%;
  color: #444;
}
.page2-grid .spec-card,
.page2-grid .main-spec-title {
  margin-bottom: 4.9pt;
}
.page2-grid .spec-card table {
  font-size: 7.15pt;
  line-height: 1.23;
}
.page2-grid .spec-card td,
.page2-grid .spec-card th {
  padding: 3.2pt 3.4pt;
}
.page2-grid .tight table {
  font-size: 6.7pt;
  line-height: 1.19;
}
.page2-grid .tight td,
.page2-grid .tight th {
  padding: 2.7pt 3pt;
}
.page2-right .spec-card td:first-child {
  width: 29%;
}
.page2-right .spec-card td:nth-child(2) {
  width: 71%;
}
.page2-right .tight table {
  font-size: 6.55pt;
}
.page3-grid .spec-card,
.page3-grid .main-spec-title {
  margin-bottom: 4.4pt;
}
.tight table {
  font-size: 6.55pt;
  line-height: 1.18;
}
.tight td,
.tight th {
  padding: 2.55pt 2.9pt;
}
.dori-card table {
  table-layout: fixed;
}
.dori-card .dori-label {
  width: 29%;
  color: #444;
  vertical-align: middle;
}
.dori-card th {
  width: 17.75%;
  text-align: center;
  vertical-align: middle;
  white-space: nowrap;
  overflow-wrap: normal;
}
.dori-card td {
  width: 17.75%;
}
.dori-card th,
.dori-card td {
  font-size: 6.15pt;
  padding: 2.45pt 2pt;
}
.ordering-card table {
  table-layout: fixed;
}
.ordering-card h3 {
  background: var(--header-fill);
  color: var(--header-text);
  font-size: 6.35pt;
  font-weight: 700;
}
.ordering-card th:nth-child(1),
.ordering-card td:nth-child(1) {
  width: 16%;
}
.ordering-card th:nth-child(2),
.ordering-card td:nth-child(2) {
  width: 30%;
}
.ordering-card th:nth-child(3),
.ordering-card td:nth-child(3) {
  width: 54%;
}
.ordering-card .ordering-type {
  vertical-align: middle;
}
.page3-right .spec-card {
  margin-bottom: 6pt;
}
.accessory-model-list {
  margin-bottom: 4.5pt;
}
.accessory-table {
  table-layout: fixed;
}
.accessory-table .accessory-table-label {
  width: 15%;
  text-align: center;
  vertical-align: middle;
  color: #444;
}
.accessory-table .accessory-model {
  width: 26%;
}
.accessory-table .accessory-desc {
  width: 59%;
}
.accessories-title {
  margin: 4pt 0 3.2pt;
  padding: 2.2pt 4pt;
  background: #cfd3d6;
  color: #111;
  font-size: 6.05pt;
  line-height: 1;
  font-weight: 700;
}
.subhead {
  font-size: 6.05pt;
  font-weight: 700;
  margin: 3.2pt 0 2.4pt;
}
.optional-head {
  margin-top: 5.1pt;
}
.acc-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  column-gap: 10pt;
  row-gap: 5.2pt;
  break-inside: avoid;
  margin-top: 0;
}
.included-grid {
  margin-bottom: 0.5pt;
}
.acc-card {
  min-height: 50pt;
  text-align: center;
  color: #555;
  font-size: 4.7pt;
}
.acc-card img {
  width: 39pt;
  height: 36pt;
  display: block;
  object-fit: contain;
  margin: 0 auto 1.5pt;
}
.acc-card strong {
  display: block;
  color: #222;
  font-size: 4.95pt;
  line-height: 1;
}
.acc-card span {
  display: block;
  line-height: 1.05;
}
.mounting-card {
  position: absolute;
  left: 35pt;
  top: 70pt;
  width: 268pt;
}
.dimensions-card {
  position: absolute;
  left: 35pt;
  top: 322pt;
  width: 268pt;
}
.mount-table {
  font-size: 5.1pt;
}
.mount-table img {
  display: inline-block;
  max-width: 82pt;
  max-height: 66pt;
  object-fit: contain;
}
.mounting-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  border-left: 0.7pt solid #777;
  border-top: 0.7pt solid #777;
  background: #fff;
}
.mount-cell {
  min-height: 108pt;
  border-right: 0.7pt solid #777;
  border-bottom: 0.7pt solid #777;
  text-align: center;
  overflow: hidden;
}
.mount-title {
  padding: 2.4pt 2pt 1.5pt;
  background: #cfd3d6;
  border-bottom: 0.7pt solid #777;
  font-size: 7pt;
  line-height: 1;
}
.mount-code {
  padding: 2pt 1pt 1.5pt;
  font-size: 4.7pt;
  line-height: 1;
}
.mount-cell img {
  display: block;
  width: 78pt;
  height: 79pt;
  object-fit: contain;
  margin: 0 auto;
}
.dimension-img {
  display: block;
  width: 129pt;
  max-height: 310pt;
  object-fit: contain;
  margin: 8.5pt auto 0;
}
.rev-note {
  position: absolute;
  left: 35pt;
  right: 160pt;
  bottom: 33pt;
  margin: 0;
  color: #888;
  font-size: 4.5pt;
}
.bottom-logo {
  position: absolute;
  right: 35pt;
  bottom: 34pt;
  width: 90pt;
  height: auto;
  object-fit: contain;
}
"""
