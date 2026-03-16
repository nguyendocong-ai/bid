from __future__ import annotations

import re
import unicodedata


SPEC_NUMERIC_PATTERN = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mp|fps|hz|khz|mhz|ghz|gb|tb|mb|mm|cm|m|kg|w|kw|v|a|mah|inch|in|lux|db|%)\b",
    re.IGNORECASE,
)
SPEC_RESOLUTION_PATTERN = re.compile(r"\b\d{3,5}\s*[x\u00d7]\s*\d{3,5}\b", re.IGNORECASE)
SPEC_WORD_PATTERN = re.compile(r"[a-z0-9][a-z0-9/_+\-]{2,}", re.IGNORECASE)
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
    "display_ports": ("hdmi", "displayport", "usb-c", "vga", "inputs", "input", "rj45"),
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


def normalize_for_spec_match(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value or "")
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    without_marks = without_marks.replace("Ä‘", "d").replace("Ä", "D").replace("Ã—", "x")
    lowered = without_marks.lower()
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

    keyword_tokens = {
        token.strip().lower()
        for token in SPEC_WORD_PATTERN.findall(normalized_spec)
        if token
        and len(token.strip()) >= 4
        and token.strip().lower() not in SPEC_STOPWORDS
        and not token.strip().isdigit()
    }
    if len(keyword_tokens) > 60:
        keyword_tokens = set(sorted(keyword_tokens, key=len, reverse=True)[:60])
    return keyword_tokens, numeric_tokens


def detect_spec_categories(normalized_spec: str) -> set[str]:
    categories: set[str] = set()
    if not normalized_spec:
        return categories

    for category, terms in SPEC_CATEGORY_TERMS.items():
        if any(term in normalized_spec for term in terms):
            categories.add(category)
    return categories


def split_datasheet_chunks(content: str) -> list[str]:
    lines = [
        re.sub(r"\s+", " ", line).strip(" \t-")
        for line in (content or "").splitlines()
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

    if not keyword_tokens and not numeric_tokens and not categories:
        return []

    scored: list[tuple[int, int, int, int, tuple[str, ...], str]] = []
    for chunk in split_datasheet_chunks(content):
        normalized_chunk = normalize_for_spec_match(chunk)
        if len(normalized_chunk) < 12:
            continue

        category_hits = [
            category
            for category, terms in category_terms.items()
            if any(term in normalized_chunk for term in terms)
        ]
        numeric_hits = [token for token in numeric_tokens if token in normalized_chunk]
        keyword_hits = [token for token in keyword_tokens if token in normalized_chunk]
        if not category_hits and not numeric_hits and len(keyword_hits) < 2:
            continue

        unique_category_hits = tuple(sorted(set(category_hits)))
        unique_numeric_hits = set(numeric_hits)
        unique_keyword_hits = set(keyword_hits)

        score = len(unique_category_hits) * 10 + len(unique_numeric_hits) * 4 + min(8, len(unique_keyword_hits))
        if ":" in chunk or "|" in chunk:
            score += 1
        if re.search(r"\b(h\.?265\+?|h\.?264\+?|dwdr|wdr|3d\s*dnr|hlc|blc|poe|ip67|ip66|cmos|microphone|raid|ddr5|ddr4|hdmi|displayport|sfp\+?)\b", normalized_chunk):
            score += 2
        if len(chunk) > 320:
            score -= 1
        if score <= 0:
            continue

        scored.append(
            (
                score,
                len(unique_category_hits),
                len(unique_numeric_hits),
                len(unique_keyword_hits),
                unique_category_hits,
                chunk.strip(),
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
    neutral: list[str] = []
    seen: set[str] = set()

    for chunk in chunks:
        cleaned = re.sub(r"\s+", " ", chunk).strip()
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
        if len(cleaned) <= 220:
            neutral.append(cleaned)

    selected = preferred + neutral
    if not selected:
        return ""
    return "\n".join(selected[: max(1, int(max_chunks))])
