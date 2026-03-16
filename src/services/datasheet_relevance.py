from __future__ import annotations

import re
import unicodedata


SPEC_NUMERIC_PATTERN = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mp|fps|hz|khz|mhz|ghz|gb|tb|mb|mm|cm|m|kg|w|kw|v|a|mah|inch|in|lux|db|%)\b",
    re.IGNORECASE,
)
SPEC_RESOLUTION_PATTERN = re.compile(r"\b\d{3,5}\s*[x\u00d7]\s*\d{3,5}\b", re.IGNORECASE)
SPEC_WORD_PATTERN = re.compile(r"[a-z0-9][a-z0-9/_+\-]{2,}", re.IGNORECASE)
SPEC_SHORT_TOKEN_PATTERN = re.compile(
    r"\b(?:4k|5k|8k|usb-c|usb|vga|hdmi|dp|poe|ram|cpu|ssd|hdd|nas|nvr|dvr|sfp\+?|rj45|uhd|fhd|qhd|raid|ecc)\b",
    re.IGNORECASE,
)
SPEC_INCH_PATTERN = re.compile(r"\b\d{1,3}(?:[.,]\d+)?(?:\s*|-)\s*inch\b", re.IGNORECASE)
SPEC_STOPWORDS = {
    "thiet",
    "bi",
    "yeu",
    "cau",
    "ky",
    "thuat",
    "thong",
    "so",
    "stt",
    "hang",
    "hoa",
    "model",
    "name",
    "item",
    "type",
    "with",
    "from",
    "that",
    "this",
    "for",
    "the",
    "and",
}
SPEC_CATEGORY_TERMS: dict[str, tuple[str, ...]] = {
    "image_sensor": ("cam bien", "image sensor", "sensor", "progressive scan", "cmos"),
    "camera_resolution": ("do phan giai", "resolution", "megapixel", "mp", "1920x1080"),
    "compression": ("h.265", "h265", "h.264", "h264", "video compression", "compression", "sub-stream", "main stream"),
    "image_enhancement": ("dwdr", "wdr", "3dnr", "3d dnr", "hlc", "blc", "digital watermark", "watermark"),
    "human_detection": ("nhan dien nguoi", "human detection", "person detection", "people detection"),
    "audio": ("micro", "microphone", "audio", "thu am"),
    "power": ("poe", "802.3af", "802.3at", "12vdc", "dc12v", "power supply", "100 - 240 v", "100-240v"),
    "event_alarm": ("tampering", "illegal access", "ip conflict", "network disconnection", "mat mang", "xung dot ip", "truy cap trai phep", "alarm"),
    "ip_rating": ("ip67", "ip66", "ik10", "ik08", "protection level", "weatherproof", "weather proof"),
    "ir_warm_light": ("warm light", "ir distance", "night vision", "illumination distance", "ir range"),
    "server_cpu": ("cpu", "processor", "xeon", "epyc", "core", "cores", "thread", "threads", "cache", "turbo"),
    "server_memory": ("memory", "ram", "ddr4", "ddr5", "ecc", "dimm"),
    "server_storage": ("storage", "hdd", "ssd", "sata", "sas", "nvme", "raid", "disk", "hot-swap", "hotswap"),
    "server_form_factor": ("rack", "1u", "2u", "tower", "chassis", "form factor", "rackmount"),
    "server_management": ("idrac", "ilo", "ipmi", "bmc", "remote management"),
    "display_size": ("inch", "screen size", "display size", "diagonal", "panel size"),
    "display_resolution": ("3840x2160", "3840 x 2160", "1920x1080", "1920 x 1080", "uhd", "4k", "fhd", "full hd", "qhd"),
    "display_refresh": ("refresh rate", "60 hz", "75 hz", "100 hz", "120 hz", "144 hz", "native"),
    "display_ports": ("hdmi", "displayport", "display port", "usb-c", "usb", "vga", "inputs", "input"),
    "switch_ports": ("port", "ports", "rj45", "sfp", "sfp+", "uplink", "gigabit", "10gbe", "poe"),
    "switch_capacity": ("switching capacity", "forwarding", "mpps", "gbps", "mac table", "mac address", "stack"),
    "switch_features": ("vlan", "stp", "rstp", "mstp", "ospf", "bgp", "acl", "lacp", "igmp", "dhcp snooping"),
    "storage_recording": ("nvr", "dvr", "recording", "video output", "incoming bandwidth", "outgoing bandwidth"),
    "cable_spec": ("cat6", "cat5", "utp", "fiber", "single mode", "multimode", "awg", "odf", "sfp module"),
}
SUMMARY_PREFERRED_PREFIXES = (
    "summary:",
    "hs6 evidence:",
    "icecat product:",
    "brand:",
    "category:",
)
SUMMARY_METADATA_PREFIXES = (
    "ma_tbmt:",
    "device_index:",
    "device_label:",
    "product_type:",
    "supplier:",
    "product_name:",
    "datasheet_url:",
    "source:",
)
CONTENT_LABELS = (
    "ma_tbmt",
    "device_index",
    "device_label",
    "product_type",
    "supplier",
    "product_name",
    "model_hint",
    "datasheet_url",
    "datasheet_domain",
    "datasheet_highlight",
    "datasheet_spec",
    "summary",
    "hs6 evidence",
    "icecat product",
    "brand",
    "category",
    "source",
)
CONTENT_LABEL_SPLIT_PATTERN = re.compile(
    r"\s+(?=(?:"
    + "|".join(re.escape(label) for label in CONTENT_LABELS)
    + r")\s*:)",
    re.IGNORECASE,
)
CONTENT_LABEL_PATTERN = re.compile(
    r"^(?P<label>"
    + "|".join(re.escape(label) for label in CONTENT_LABELS)
    + r")\s*:\s*(?P<body>.*)$",
    re.IGNORECASE,
)
CONTENT_METADATA_LABELS = {
    "ma_tbmt",
    "device_index",
    "device_label",
    "product_type",
    "supplier",
    "product_name",
    "model_hint",
    "datasheet_url",
    "datasheet_domain",
    "source",
}
CONTENT_STRIP_OUTPUT_LABELS = {"datasheet_spec", "datasheet_highlight"}
DISPLAY_PORT_TERMS = ("hdmi", "displayport", "usb-c", "usb", "vga", "rj45")
DISPLAY_RESOLUTION_TERMS = ("3840 x 2160", "3840x2160", "4k", "uhd", "qhd", "fhd", "full hd", "1920 x 1080", "1920x1080")
NEGATIVE_CHUNK_PATTERN = re.compile(
    r"\b(?:no|without|lack(?:ing)?|not supported|unsupported|khong|khong co|khong ho tro)\b",
    re.IGNORECASE,
)


def normalize_for_spec_match(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value or "")
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    without_marks = without_marks.replace("Ã„â€˜", "d").replace("Ã„Â", "D").replace("Ãƒâ€”", "x")
    without_marks = re.sub(r"(?<=\d)\s*(?:[\"'”″])", " inch", without_marks)
    without_marks = re.sub(r"(?<=\d)\s*\?", " inch", without_marks)
    lowered = without_marks.lower()
    lowered = lowered.replace("display port", "displayport")
    lowered = re.sub(r"(?<=\d)\s*-\s*(?=inch\b)", " ", lowered)
    lowered = re.sub(r"[^a-z0-9\.\+\-:/% ]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def extract_spec_match_tokens(technical_spec_text: str) -> tuple[set[str], set[str]]:
    normalized_spec = normalize_for_spec_match(technical_spec_text)
    if not normalized_spec:
        return set(), set()

    numeric_tokens = {
        token.strip().lower()
        for token in SPEC_NUMERIC_PATTERN.findall(normalized_spec)
        if token and token.strip()
    }
    numeric_tokens.update(
        token.strip().lower()
        for token in SPEC_RESOLUTION_PATTERN.findall(normalized_spec)
        if token and token.strip()
    )
    numeric_tokens.update(
        token.strip().lower()
        for token in SPEC_INCH_PATTERN.findall(normalized_spec)
        if token and token.strip()
    )

    keyword_tokens = {
        token.strip().lower()
        for token in SPEC_WORD_PATTERN.findall(normalized_spec)
        if token
        and len(token.strip()) >= 4
        and token.strip().lower() not in SPEC_STOPWORDS
        and not token.strip().isdigit()
    }
    keyword_tokens.update(
        token.strip().lower()
        for token in SPEC_SHORT_TOKEN_PATTERN.findall(normalized_spec)
        if token and token.strip()
    )
    if len(keyword_tokens) > 60:
        keyword_tokens = set(sorted(keyword_tokens, key=len, reverse=True)[:60])
    return keyword_tokens, numeric_tokens


def detect_spec_categories(normalized_spec: str) -> set[str]:
    categories: set[str] = set()
    if not normalized_spec:
        return categories

    for category, terms in SPEC_CATEGORY_TERMS.items():
        if any(_term_in_normalized_text(normalized_spec, term) for term in terms):
            categories.add(category)
    return categories


def split_datasheet_chunks(content: str) -> list[str]:
    prepared = (content or "").replace("\r", "\n").replace("•", "\n")
    prepared = CONTENT_LABEL_SPLIT_PATTERN.sub("\n", prepared)
    lines = [
        re.sub(r"\s+", " ", line).strip(" \t-")
        for line in prepared.splitlines()
        if line and line.strip()
    ]
    chunks: list[str] = []
    for line in lines:
        if len(line) < 8:
            continue
        if len(line) > 360:
            parts = [part.strip() for part in re.split(r"(?<=[\.;:])\s+", line) if part.strip()]
            chunks.extend(parts if parts else [line])
            continue
        chunks.append(line)

    if chunks:
        return chunks

    collapsed = re.sub(r"\s+", " ", content or "").strip()
    if not collapsed:
        return []
    return [chunk.strip() for chunk in re.split(r"(?<=[\.;:])\s+", collapsed) if chunk.strip()]


def _parse_content_label(chunk: str) -> tuple[str | None, str]:
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    if not cleaned:
        return None, ""
    match = CONTENT_LABEL_PATTERN.match(cleaned)
    if not match:
        return None, cleaned
    label = (match.group("label") or "").strip().lower()
    body = re.sub(r"\s+", " ", match.group("body") or "").strip()
    return label, body


def _format_chunk_for_output(*, label: str | None, body: str) -> str:
    cleaned_body = re.sub(r"\s+", " ", body or "").strip()
    if not cleaned_body:
        return ""
    if label and label not in CONTENT_STRIP_OUTPUT_LABELS and label not in CONTENT_METADATA_LABELS:
        title = {
            "hs6 evidence": "HS6 evidence",
            "icecat product": "Icecat product",
        }.get(label, label[:1].upper() + label[1:])
        return f"{title}: {cleaned_body}"
    return cleaned_body


def _term_in_normalized_text(normalized_text: str, term: str) -> bool:
    normalized_term = normalize_for_spec_match(term)
    if not normalized_term:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(normalized_term)}(?![a-z0-9])", normalized_text) is not None


def _extract_overlap_terms(normalized_text: str, terms: tuple[str, ...]) -> set[str]:
    found: set[str] = set()
    for term in terms:
        normalized_term = normalize_for_spec_match(term)
        if normalized_term and _term_in_normalized_text(normalized_text, term):
            found.add(normalized_term)
    return found


def _score_datasheet_chunks(technical_spec_text: str, datasheet_content: str) -> list[tuple[int, int, int, int, tuple[str, ...], str]]:
    source_spec = (technical_spec_text or "").strip()
    content = (datasheet_content or "").strip()
    if not source_spec or not content:
        return []

    normalized_source = normalize_for_spec_match(source_spec)
    keyword_tokens, numeric_tokens = extract_spec_match_tokens(source_spec)
    categories = detect_spec_categories(normalized_source)
    category_terms = {
        category: SPEC_CATEGORY_TERMS.get(category, ())
        for category in categories
        if SPEC_CATEGORY_TERMS.get(category)
    }
    requested_display_ports = _extract_overlap_terms(normalized_source, DISPLAY_PORT_TERMS)
    requested_display_resolution = _extract_overlap_terms(normalized_source, DISPLAY_RESOLUTION_TERMS)
    requested_inches = {
        token.strip().lower()
        for token in SPEC_INCH_PATTERN.findall(normalized_source)
        if token and token.strip()
    }

    if not keyword_tokens and not numeric_tokens and not categories:
        return []

    scored: list[tuple[int, int, int, int, tuple[str, ...], str]] = []
    for chunk in split_datasheet_chunks(content):
        label, body = _parse_content_label(chunk)
        if label in CONTENT_METADATA_LABELS:
            continue

        candidate_text = body or chunk
        normalized_chunk = normalize_for_spec_match(candidate_text)
        if len(normalized_chunk) < 12:
            continue

        category_hits = [
            category
            for category, terms in category_terms.items()
            if any(_term_in_normalized_text(normalized_chunk, term) for term in terms)
        ]
        numeric_hits = [token for token in numeric_tokens if token in normalized_chunk]
        keyword_hits = [token for token in keyword_tokens if token in normalized_chunk]
        display_port_overlap = requested_display_ports & _extract_overlap_terms(normalized_chunk, DISPLAY_PORT_TERMS)
        display_resolution_overlap = requested_display_resolution & _extract_overlap_terms(normalized_chunk, DISPLAY_RESOLUTION_TERMS)
        display_size_overlap = requested_inches & {
            token.strip().lower()
            for token in SPEC_INCH_PATTERN.findall(normalized_chunk)
            if token and token.strip()
        }

        if not category_hits and not numeric_hits and len(keyword_hits) < 2:
            continue
        if (
            category_hits
            and not numeric_hits
            and not keyword_hits
            and not display_port_overlap
            and not display_resolution_overlap
            and not display_size_overlap
            and len(normalized_chunk.split()) <= 3
        ):
            continue

        unique_category_hits = tuple(sorted(set(category_hits)))
        unique_numeric_hits = set(numeric_hits)
        unique_keyword_hits = set(keyword_hits)

        score = len(unique_category_hits) * 10 + len(unique_numeric_hits) * 4 + min(8, len(unique_keyword_hits))
        if ":" in candidate_text or "|" in candidate_text:
            score += 1
        if re.search(r"\b(h\.?265\+?|h\.?264\+?|dwdr|wdr|3d\s*dnr|hlc|blc|poe|ip67|ip66|cmos|microphone|raid|ddr5|ddr4|hdmi|displayport|sfp\+?)\b", normalized_chunk):
            score += 2
        if label == "datasheet_spec":
            score += 2
        elif label == "datasheet_highlight":
            score -= 2
        if requested_display_ports:
            if display_port_overlap:
                score += len(display_port_overlap) * 3
            elif "display_ports" in unique_category_hits:
                score -= 4
        if requested_display_resolution:
            if display_resolution_overlap:
                score += len(display_resolution_overlap) * 4
            elif "display_resolution" in unique_category_hits and not unique_numeric_hits:
                score -= 3
        if requested_inches:
            if display_size_overlap:
                score += len(display_size_overlap) * 4
            elif "display_size" in unique_category_hits:
                score -= 2
        if NEGATIVE_CHUNK_PATTERN.search(normalized_chunk):
            score -= 4
        if len(candidate_text) > 320:
            score -= 1
        if (
            "display_ports" in unique_category_hits
            and not display_port_overlap
            and not unique_numeric_hits
            and len(unique_keyword_hits) < 2
        ):
            continue
        if score <= 0:
            continue

        output_text = _format_chunk_for_output(label=label, body=candidate_text)
        if not output_text:
            continue
        scored.append(
            (
                score,
                len(unique_category_hits),
                len(unique_numeric_hits),
                len(unique_keyword_hits),
                unique_category_hits,
                output_text,
            )
        )

    scored.sort(key=lambda value: (value[0], value[1], value[2], value[3], -len(value[5])), reverse=True)
    return scored


def extract_relevant_datasheet_specs(technical_spec_text: str, datasheet_content: str, *, max_chunks: int = 8) -> str:
    scored = _score_datasheet_chunks(technical_spec_text, datasheet_content)
    if not scored:
        return ""

    selected: list[str] = []
    seen_chunks: set[str] = set()
    covered_categories: set[str] = set()

    for prioritize_new_categories in (True, False):
        for _, _, _, _, category_hits, chunk in scored:
            normalized = re.sub(r"\s+", " ", chunk).strip().lower()
            if normalized in seen_chunks:
                continue

            category_set = set(category_hits)
            if prioritize_new_categories and category_set and category_set.issubset(covered_categories):
                continue
            if prioritize_new_categories and not category_set:
                continue

            seen_chunks.add(normalized)
            selected.append(chunk)
            covered_categories.update(category_set)
            if len(selected) >= max(1, int(max_chunks)):
                break
        if len(selected) >= max(1, int(max_chunks)):
            break

    return "\n".join(selected)


def score_datasheet_relevance(technical_spec_text: str, datasheet_content: str) -> int:
    scored = _score_datasheet_chunks(technical_spec_text, datasheet_content)
    if not scored:
        return 0
    return sum(item[0] for item in scored[:4])


def summarize_datasheet_content(datasheet_content: str, *, max_chunks: int = 4) -> str:
    content = (datasheet_content or "").strip()
    if not content:
        return ""

    chunks = split_datasheet_chunks(content)
    if not chunks:
        return ""

    preferred: list[str] = []
    spec_like: list[str] = []
    neutral: list[str] = []
    highlight_like: list[str] = []
    seen: set[str] = set()

    for chunk in chunks:
        label, body = _parse_content_label(chunk)
        if label in CONTENT_METADATA_LABELS:
            continue
        cleaned = _format_chunk_for_output(label=label, body=body or chunk)
        if len(cleaned) < 12:
            continue
        lowered = cleaned.lower()
        if lowered.startswith(SUMMARY_METADATA_PREFIXES):
            continue
        if lowered in seen:
            continue
        seen.add(lowered)
        if lowered.startswith(SUMMARY_PREFERRED_PREFIXES):
            preferred.append(cleaned)
            continue
        if label == "datasheet_spec":
            spec_like.append(cleaned)
            continue
        if label == "datasheet_highlight":
            highlight_like.append(cleaned)
            continue
        if len(cleaned) <= 220:
            neutral.append(cleaned)

    selected = preferred + spec_like + neutral + highlight_like
    if not selected:
        return ""
    return "\n".join(selected[: max(1, int(max_chunks))])
