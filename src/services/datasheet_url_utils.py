from __future__ import annotations

import re
import unicodedata
from typing import Any, Sequence
from urllib.parse import urlparse, urlunparse


XNK_SPEC_URL_PREFIX = "https://xnk.local/spec/"

DATASHEET_POSITIVE_HINTS = (
    "datasheet",
    "data-sheet",
    "data_sheet",
    "spec",
    "specification",
    "technical",
    "catalog",
    "catalogue",
)
DATASHEET_NEGATIVE_HINTS = (
    "manual",
    "user-guide",
    "quickstart",
    "quick-start",
    "warranty",
    "certificate",
    "certification",
    "declaration",
    "compliance",
    "firmware",
    "driver",
    "blog",
    "news",
    "privacy",
    "terms",
    "contact",
    "support",
)
MODEL_TOKEN_PATTERN = re.compile(r"\b[a-z]{1,6}[-_ ]?\d{2,}[a-z0-9-]{0,}\b", re.IGNORECASE)
ICECAT_HTML_LOCALE_PATTERN = re.compile(r"^[a-z]{2}(?:-[a-z]{2})?$", re.IGNORECASE)


def normalize_match_text(value: str | None) -> str:
    normalized = unicodedata.normalize("NFD", (value or ""))
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    without_marks = without_marks.replace("đ", "d").replace("Đ", "D").replace("Ä‘", "d").replace("Ä", "D")
    without_marks = re.sub(r"\s*/\s*", "/", without_marks)
    compact = re.sub(r"\s+", " ", without_marks).strip().lower()
    return compact


def normalize_datasheet_url(value: str | None) -> str:
    candidate = (value or "").strip()
    if not candidate:
        return ""
    normalized = candidate.rstrip("/").lower()
    parsed = urlparse(normalized)
    if (parsed.netloc or "").strip().lower() != "coc.icecat.biz":
        return normalized

    path_segments = [segment for segment in (parsed.path or "").split("/") if segment]
    if len(path_segments) >= 2 and ICECAT_HTML_LOCALE_PATTERN.fullmatch(path_segments[0]):
        stripped_path = "/" + "/".join(path_segments[1:])
        return urlunparse(
            (
                parsed.scheme or "https",
                parsed.netloc,
                stripped_path,
                parsed.params,
                parsed.query,
                parsed.fragment,
            )
        ).rstrip("/")
    return normalized


def canonicalize_icecat_html_page_url(value: str | None, *, preferred_language: str = "en") -> str:
    candidate = (value or "").strip()
    if not candidate:
        return ""

    parsed = urlparse(candidate)
    host = (parsed.netloc or "").strip().lower()
    if host != "coc.icecat.biz":
        return candidate

    path_segments = [segment for segment in (parsed.path or "").split("/") if segment]
    normalized_language = (preferred_language or "en").strip().lower() or "en"
    if len(path_segments) < 2 or not ICECAT_HTML_LOCALE_PATTERN.fullmatch(path_segments[0]):
        return candidate
    if path_segments[0].lower() == normalized_language:
        return candidate

    path_segments[0] = normalized_language
    updated_path = "/" + "/".join(path_segments)
    return urlunparse(
        (
            parsed.scheme or "https",
            parsed.netloc,
            updated_path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )


def is_xnk_spec_url(value: str | None) -> bool:
    return normalize_datasheet_url(value).startswith(XNK_SPEC_URL_PREFIX)


def score_datasheet_url_quality(
    *,
    url: str,
    supplier: str | None,
    product_type: str | None,
) -> float:
    candidate = (url or "").strip()
    if not candidate:
        return 0.0

    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return 0.0

    lowered = candidate.lower()
    compact = re.sub(r"[^a-z0-9]+", "", lowered)
    score = 0.12

    if ".pdf" in lowered:
        score += 0.34

    positive_hits = sum(1 for hint in DATASHEET_POSITIVE_HINTS if hint in lowered)
    score += min(0.30, 0.10 * positive_hits)

    if MODEL_TOKEN_PATTERN.search(lowered):
        score += 0.10

    normalized_supplier = re.sub(r"[^a-z0-9]+", "", (supplier or "").lower())
    if normalized_supplier and len(normalized_supplier) >= 3 and normalized_supplier in compact:
        score += 0.10

    product_tokens = [token for token in re.split(r"[^a-z0-9]+", (product_type or "").lower()) if len(token) >= 4]
    if any(token in compact for token in product_tokens):
        score += 0.05

    negative_hits = sum(1 for hint in DATASHEET_NEGATIVE_HINTS if hint in lowered)
    score -= min(0.42, 0.14 * negative_hits)

    if parsed.query.count("=") >= 6:
        score -= 0.05

    if score < 0.0:
        return 0.0
    if score > 1.0:
        return 1.0
    return score


def format_ranked_datasheet_urls(
    *,
    matches: Sequence[Any],
    product_type: str | None,
    min_quality_score: float,
    quality_weight: float,
) -> str | None:
    if not matches:
        return None
    _ = min(max(float(min_quality_score), 0.0), 1.0)
    _ = min(max(float(quality_weight), 0.0), 1.0)

    scored: list[tuple[float, float, str, str | None]] = []
    for item in matches:
        url = (getattr(item, "datasheet_url", "") or "").strip()
        if not url:
            continue
        quality_score = score_datasheet_url_quality(
            url=url,
            supplier=getattr(item, "supplier", None),
            product_type=product_type,
        )
        scored.append((quality_score, float(getattr(item, "score", 0.0) or 0.0), url, getattr(item, "supplier", None)))

    if not scored:
        return None

    lines = []
    for index, item in enumerate(scored, start=1):
        quality_score, vector_score, url, supplier = item
        supplier_text = f" | supplier={supplier.strip()}" if (supplier or "").strip() else ""
        lines.append(f"{index}) {url} [score={vector_score:.3f} | quality={quality_score:.3f}{supplier_text}]")
    return " ; ".join(lines)
