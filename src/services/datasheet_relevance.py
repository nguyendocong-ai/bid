from __future__ import annotations

import functools
import json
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
SPEC_BULLET_PATTERN = re.compile(r"^\s*[-+•●◦▪‣?]\s*")
NUMBERED_ITEM_HEADER_PATTERN = re.compile(r"^\s*(\d{1,2})\s+(.+?)\s*$")
PAGE_NUMBER_LINE_PATTERN = re.compile(r"^\s*\d{2,4}\s*$")
JSON_NAMED_VALUE_PATTERN = re.compile(
    r'"name":"(?P<label>(?:\\.|[^"\\]){1,160})"(?:(?!"name":).){0,1600}?"value":"(?P<value>(?:\\.|[^"\\]){1,600})"',
    re.IGNORECASE | re.DOTALL,
)
GENERIC_FIELD_CHUNK_PATTERN = re.compile(
    r"(^|(?<=[\.,;])\s+)(?P<label>(?!https?\b)[A-Za-z][A-Za-z0-9()/+\-&® ]{0,50}?):\s*"
)
GENERIC_FIELD_CHUNK_PATTERN = re.compile(
    r"(^|(?<=[\.,;])\s+)(?P<label>(?!https?\b)[A-Za-z][A-Za-z0-9()./+\-&Â® ]{0,50}?):\s*"
)
LEADING_SYMBOL_BULLETS_PATTERN = re.compile(r"^[\u2022\u25cf\u25cb\u25aa\u25e6\u2043\u2219\uf06e*+\-]+\s*")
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
    "warranty": ("bao hanh", "warranty", "warranty period"),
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
CONTENT_NON_SPEC_LABELS = {"summary", "hs6 evidence", "icecat product", "brand", "category"}
CONTENT_STRIP_OUTPUT_LABELS = {"datasheet_spec", "datasheet_highlight"}
DISPLAY_PORT_TERMS = ("hdmi", "displayport", "usb-c", "usb", "vga", "rj45")
DISPLAY_RESOLUTION_TERMS = ("3840 x 2160", "3840x2160", "4k", "uhd", "qhd", "fhd", "full hd", "1920 x 1080", "1920x1080")
NEGATIVE_CHUNK_PATTERN = re.compile(
    r"\b(?:no|without|lack(?:ing)?|not supported|unsupported|khong|khong co|khong ho tro)\b",
    re.IGNORECASE,
)
TECHNICAL_SPEC_FIELD_HINTS: dict[str, tuple[str, ...]] = {
    "cpu": (
        "processor family",
        "processor model",
        "processor frequency",
        "processor boost frequency",
        "processor cores",
        "processor threads",
        "processor cache",
        "processor",
        "cpu",
        "cores",
        "threads",
        "cache",
    ),
    "memory": (
        "internal memory",
        "memory",
        "internal memory type",
        "memory type",
        "memory clock speed",
        "supported memory types",
        "maximum internal memory",
        "max internal memory",
    ),
    "hard_disks": (
        "total storage capacity",
        "storage media",
        "storage",
        "hdd capacity",
        "number of hdds installed",
        "hdd interface",
        "hdd speed",
        "hdd size",
        "supported storage drive types",
        "storage drive interface",
        "ssd",
        "hdd",
        "drive",
    ),
    "graphic_card": (
        "on-board graphics card model",
        "on board graphics card model",
        "graphics card",
        "graphics",
        "gpu",
    ),
    "window": ("operating system installed", "compatible operating systems", "operating system", "os"),
    "form_factor": ("chassis type", "form factor", "product type", "rack", "tower", "mini pc"),
    "power": (
        "total power over ethernet (poe) budget",
        "power over ethernet (poe) budget",
        "poe budget",
        "power over ethernet (poe) power per port",
        "power consumption (max)",
        "ac input voltage",
        "power over ethernet (poe) budget",
        "poe power budget",
        "power budget",
        "power supply",
        "power consumption",
        "input voltage",
        "power",
        "watt",
        "voltage",
    ),
    "warranty": ("warranty period", "warranty", "support period"),
    "resolution": (
        "hd type",
        "max. resolution",
        "display resolution",
        "supported graphics resolutions",
        "uhd",
        "4k",
        "resolution",
    ),
    "image_sensor": (
        "image sensor",
        "optical sensor size",
        'progressive scan cmos',
        "sensor",
        "cmos",
    ),
    "min_illumination": (
        "min. illumination",
        "illumination",
        "lux",
    ),
    "lens_fov": (
        "diagonal fov",
        "horizontal fov",
        "vertical fov",
        "fov",
        "lens type",
        "fixed lens",
        "focal",
    ),
    "ir_range": (
        "ir range",
        "illumination distance",
        "ir distance",
        "wavelength",
        "ir",
    ),
    "frame_rate": (
        "sub stream",
        "main stream",
        "third stream",
        "fps",
        "frame rate",
        "50hz",
        "60hz",
    ),
    "video_compression": (
        "video compression formats",
        "video compression",
        "main stream",
        "sub-stream",
        "third stream",
        "h.265",
        "h.264",
        "mjpeg",
    ),
    "wdr": (
        "digital wdr",
        "wdr",
        "image enhancement",
        "blc",
        "hlc",
        "3d dnr",
    ),
    "audio_function": (
        "audio",
        "microphone",
        "built-in microphone",
        "two-way audio",
    ),
    "protocols": (
        "protocols",
        "api",
        "onvif",
        "rtsp",
        "http",
        "https",
    ),
    "security": (
        "password protection",
        "https encryption",
        "authentication",
        "wsse",
        "tls",
        "ssl",
    ),
    "analytics": (
        "smart event",
        "basic event",
        "line crossing detection",
        "intrusion detection",
        "motion detection",
        "video tampering",
        "illegal login",
    ),
    "display_size": (
        "display diagonal",
        "screen size",
        "display size",
        "viewable size",
        "inch",
        "size",
    ),
    "display_resolution": (
        "hd type",
        "display resolution",
        "supported graphics resolutions",
        "resolution",
        "full hd",
        "uhd",
        "4k",
    ),
    "display_ports": (
        "hdmi ports quantity",
        "displayports quantity",
        "vga (d-sub) ports quantity",
        "dvi port",
        "built-in usb hub",
        "number of usb type-b upstream ports quantity",
        "usb type-a downstream ports quantity",
        "hdmi",
        "displayport",
        "vga",
        "usb",
    ),
    "switch_ports": (
        "basic switching rj-45 ethernet ports quantity",
        "basic switching rj-45 ethernet ports type",
        "sfp+ module slots quantity",
        "sfp module slots quantity",
        "port",
        "ports",
        "uplink",
        "gigabit ethernet",
        "sfp+",
        "sfp",
    ),
    "poe_standard": (
        "networking standards",
        "ieee 802.3af",
        "ieee 802.3at",
        "power over ethernet (poe)",
        "poe",
    ),
    "switching_capacity": ("switching capacity",),
    "forwarding_rate": ("forwarding rate", "forwarding"),
    "mac_table": ("mac address table",),
    "switch_features": (
        "port mirroring",
        "igmp snooping",
        "management protocols",
        "virtual lan features",
        "link aggregation",
        "quality of service",
        "qos",
        "vlan",
        "rapid spanning tree",
        "spanning tree",
        "jumbo frames",
        "store-and-forward",
        "snmp",
        "dhcp snooping",
        "lacp",
    ),
}
CANONICAL_TECHNICAL_SPEC_LABELS = {
    "cpu": "CPU:",
    "memory": "Memory:",
    "hard_disks": "Hard Disks:",
    "graphic_card": "Graphic Card:",
    "window": "Window:",
    "form_factor": "Form Factor:",
    "power": "Power:",
    "warranty": "Bao hanh:",
}
EXTRA_DATASHEET_FIELDS = ("graphic_card", "window")
DATASHEET_FIELD_LABELS = (
    "Processor family",
    "Processor model",
    "Processor frequency",
    "Processor boost frequency",
    "Processor cores",
    "Processor threads",
    "Processor cache",
    "Internal memory",
    "Internal memory type",
    "Memory clock speed",
    "Maximum internal memory",
    "Supported memory types",
    "Total storage capacity",
    "Storage media",
    "HDD capacity",
    "Number of HDDs installed",
    "HDD interface",
    "HDD speed",
    "HDD size",
    "On-board graphics card model",
    "Operating system installed",
    "Compatible operating systems",
    "Power supply",
    "Power supply input voltage",
    "Redundant power supply (RPS) support",
    "Max. Resolution",
    "Image Sensor",
    "Optical sensor size",
    "Min. Illumination",
    "Lens Type",
    "FOV",
    "IR Range",
    "Video Compression",
    "Video compression formats",
    "WDR",
    "Image Enhancement",
    "Protocols",
    "API",
    "Security",
    "Smart Event",
    "Basic Event",
    "Display diagonal",
    "Display resolution",
    "HD type",
    "Supported graphics resolutions",
    "HDMI ports quantity",
    "DisplayPorts quantity",
    "VGA (D-Sub) ports quantity",
    "DVI port",
    "Built-in USB hub",
    "Number of USB Type-B upstream ports quantity",
    "USB Type-A downstream ports quantity",
    "Power over Ethernet (PoE)",
    "Power over Ethernet (PoE) budget",
    "PoE budget",
    "Basic switching RJ-45 Ethernet ports quantity",
    "Basic switching RJ-45 Ethernet ports type",
    "SFP+ module slots quantity",
    "Networking standards",
    "Switching capacity",
    "Forwarding rate",
    "MAC address table",
    "Port mirroring",
    "IGMP snooping",
    "Management protocols",
    "Link aggregation",
    "Quality of Service (QoS) support",
    "VLAN support",
    "Jumbo frames support",
    "Store-and-forward",
    "Chassis type",
    "Form factor",
    "Warranty period",
)
EMPTY_FIELD_VALUE_MARKERS = {
    "",
    "-",
    "?",
    "x",
    "n a",
    "n/a",
    "na",
    "none",
    "not available",
    "not installed",
    "not included",
}


def normalize_for_spec_match(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value or "")
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    without_marks = without_marks.replace("Ã„â€˜", "d").replace("Ã„Â", "D").replace("Ãƒâ€”", "x")
    without_marks = re.sub(r"(?<=\d)\s*(?:[\"'”″])", " inch", without_marks)
    without_marks = re.sub(r"(?<=\d)\s*\?", " inch", without_marks)
    lowered = without_marks.lower()
    lowered = lowered.replace("display port", "displayport")
    lowered = re.sub(r"(?<=[a-z])x(?=\d)", " x ", lowered)
    lowered = re.sub(r"(?<=\d)\s*-\s*(?=inch\b)", " ", lowered)
    lowered = re.sub(r"[^a-z0-9\.\+\-:/% ]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def normalize_for_spec_match(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value or "")
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
    without_marks = without_marks.replace("Ãƒâ€žÃ¢â‚¬Ëœ", "d").replace("Ãƒâ€žÃ‚Â", "D").replace("ÃƒÆ’Ã¢â‚¬â€", "x")
    without_marks = re.sub(r"(?<=\d)\s*(?:[\"'â€â€³])(?=\s|$|[),.;:/])", " inch", without_marks)
    without_marks = re.sub(r"(?<=\d)\s*\?(?=\s|$|[),.;:/])", " inch", without_marks)
    lowered = without_marks.lower()
    lowered = lowered.replace("display port", "displayport")
    lowered = re.sub(r"(?<=[a-z])x(?=\d)", " x ", lowered)
    lowered = re.sub(r"(?<=\d)\s*-\s*(?=inch\b)", " ", lowered)
    lowered = re.sub(r"[^a-z0-9\.\+\-:/% ]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def normalize_for_spec_match(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value or "")
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    without_marks = without_marks.replace("\u0111", "d").replace("\u0110", "D")
    without_marks = without_marks.replace("Ãƒâ€žÃ¢â‚¬Ëœ", "d").replace("Ãƒâ€žÃ‚Â", "D").replace("ÃƒÆ’Ã¢â‚¬â€", "x")
    without_marks = re.sub(r"(?<=\d)\s*(?:[\"'])(?=\s|$|[),.;:/])", " inch", without_marks)
    without_marks = re.sub(r"(?<=\d)\s*\?(?=\s|$|[),.;:/])", " inch", without_marks)
    lowered = without_marks.lower()
    lowered = lowered.replace("display port", "displayport")
    lowered = re.sub(r"(?<=[a-z])x(?=\d)", " x ", lowered)
    lowered = re.sub(r"(?<=\d)\s*-\s*(?=inch\b)", " ", lowered)
    lowered = re.sub(r"[^a-z0-9\.\+\-:/% ]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


@functools.lru_cache(maxsize=1)
def _normalized_datasheet_field_labels() -> tuple[tuple[str, str], ...]:
    labels = tuple(
        (normalize_for_spec_match(label), label)
        for label in DATASHEET_FIELD_LABELS
        if normalize_for_spec_match(label)
    )
    return tuple(sorted(labels, key=lambda item: len(item[0]), reverse=True))


def _normalize_datasheet_pdf_table_line(line: str) -> str:
    cleaned = re.sub(r"\s+", " ", line or "").strip(" \t-")
    cleaned = LEADING_SYMBOL_BULLETS_PATTERN.sub("", cleaned).strip()
    if not cleaned:
        return ""

    star_match = re.match(
        r"^(?P<label>[A-Za-z][A-Za-z0-9()/+\-&Â® ]{1,80}?)\s*[*]\s*(?P<body>.*)$",
        cleaned,
    )
    if star_match:
        label = re.sub(r"\s+", " ", star_match.group("label") or "").strip()
        body = re.sub(r"\s+", " ", star_match.group("body") or "").strip()
        return f"{label}: {body}" if body else f"{label}:"

    for normalized_label, canonical_label in _normalized_datasheet_field_labels():
        pattern = re.compile(
            rf"^(?P<label>{re.escape(canonical_label)})(?:\s*:\s*(?P<colon_body>.*)|\s+(?P<body>.+))?$",
            re.IGNORECASE,
        )
        match = pattern.match(cleaned)
        if not match:
            continue

        normalized_cleaned = normalize_for_spec_match(cleaned)
        if (
            normalized_cleaned != normalized_label
            and not normalized_cleaned.startswith(f"{normalized_label} ")
            and not normalized_cleaned.startswith(f"{normalized_label}:")
        ):
            continue

        body = match.group("colon_body")
        if body is None:
            body = match.group("body")
        body = re.sub(r"\s+", " ", body or "").strip()
        return f"{canonical_label}: {body}" if body else f"{canonical_label}:"

    return cleaned


def _should_append_value_only_line(current: str, next_line: str) -> bool:
    current_cleaned = re.sub(r"\s+", " ", current or "").strip()
    next_cleaned = re.sub(r"\s+", " ", next_line or "").strip()
    if not current_cleaned or not next_cleaned:
        return False
    if ":" in next_cleaned:
        return False
    if current_cleaned.endswith(":"):
        return True
    if ":" not in current_cleaned:
        return False
    if current_cleaned.endswith((",", ";", "(", "/", "-")):
        return True
    first_char = next_cleaned[0]
    return first_char.islower() or first_char.isdigit() or next_cleaned.startswith((")", "]"))


def _merge_datasheet_value_only_lines(lines: list[str]) -> list[str]:
    merged: list[str] = []
    index = 0
    while index < len(lines):
        current = lines[index]
        while index + 1 < len(lines) and _should_append_value_only_line(current, lines[index + 1]):
            current = f"{current} {lines[index + 1].strip()}".rstrip()
            index += 1
        merged.append(current)
        index += 1
    return merged


def _extract_chunk_body(chunk: str) -> str:
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    if ":" not in cleaned:
        return cleaned
    return cleaned.split(":", 1)[1].strip()


def _is_empty_or_negative_field_value(value: str) -> bool:
    stripped = re.sub(r"\s+", " ", value or "").strip()
    if not stripped:
        return True
    normalized = normalize_for_spec_match(stripped)
    if not normalized:
        return True
    if normalized in EMPTY_FIELD_VALUE_MARKERS:
        return True
    return NEGATIVE_CHUNK_PATTERN.search(normalized) is not None


def _extract_json_named_value_chunks(content: str) -> list[str]:
    chunks: list[str] = []
    seen: set[str] = set()
    for match in JSON_NAMED_VALUE_PATTERN.finditer(content or ""):
        raw_label = match.group("label") or ""
        raw_value = match.group("value") or ""
        try:
            decoded_label = json.loads(f'"{raw_label}"')
        except json.JSONDecodeError:
            decoded_label = raw_label.replace(r"\"", '"')
        try:
            decoded_value = json.loads(f'"{raw_value}"')
        except json.JSONDecodeError:
            decoded_value = raw_value.replace(r"\"", '"')

        label = re.sub(r"\s+", " ", decoded_label or "").strip()
        value = re.sub(r"\s+", " ", decoded_value or "").strip()
        if not label or not value:
            continue
        chunk = f"{label}: {value}"
        normalized = normalize_for_spec_match(chunk)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        chunks.append(chunk)
    return chunks


def _looks_like_html_shell_line(line: str) -> bool:
    cleaned = re.sub(r"\s+", " ", line or "").strip().lower()
    if not cleaned:
        return False
    if "<" in cleaned and ">" in cleaned:
        return True
    return cleaned.startswith(
        (
            "!doctype html",
            "html lang=",
            "head>",
            "body class=",
            "script ",
            "meta ",
            "link ",
            "div ",
            "iframe ",
            "noscript",
        )
    )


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
    json_named_value_chunks = _extract_json_named_value_chunks(prepared)
    raw_lines = [
        _normalize_datasheet_pdf_table_line(line)
        for line in prepared.splitlines()
        if line and line.strip()
    ]
    lines = _merge_datasheet_value_only_lines([line for line in raw_lines if line])
    chunks: list[str] = []
    if json_named_value_chunks:
        chunks.extend(json_named_value_chunks)
    for line in lines:
        if json_named_value_chunks and _looks_like_html_shell_line(line):
            continue
        stripped_line = (line or "").strip()
        if json_named_value_chunks and (
            stripped_line.startswith("{")
            or '"name"' in stripped_line
            or '"value"' in stripped_line
            or '"rawValue"' in stripped_line
        ):
            continue
        normalized_line = normalize_for_spec_match(line)
        if json_named_value_chunks and any(token in normalized_line for token in ("name:", "value:", "id:", "rawvalue")):
            continue
        structured_parts = _split_flattened_field_chunks(line)
        if len(structured_parts) > 1:
            chunks.extend(part for part in structured_parts if len(part) >= 8)
            continue
        line = structured_parts[0]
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


def _split_flattened_field_chunks(line: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", line or "").strip()
    if cleaned.count(":") < 2:
        return [cleaned] if cleaned else []

    matches = list(GENERIC_FIELD_CHUNK_PATTERN.finditer(cleaned))
    if len(matches) <= 1:
        return [cleaned]

    parts: list[str] = []
    for index, match in enumerate(matches):
        label = re.sub(r"\s+", " ", match.group("label") or "").strip()
        if not label:
            continue
        body_start = match.end()
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(cleaned)
        body = cleaned[body_start:body_end].strip(" \t,;")
        parts.append(f"{label}: {body}".strip() if body else f"{label}:")
    return parts or [cleaned]


def split_technical_spec_entries(technical_spec_text: str) -> list[str]:
    lines = [
        re.sub(r"\s+", " ", line).strip()
        for line in (technical_spec_text or "").splitlines()
        if line and line.strip() and not PAGE_NUMBER_LINE_PATTERN.match(line.strip())
    ]
    if not lines:
        return []

    if _should_skip_first_technical_line(lines):
        lines = lines[1:]

    entries: list[str] = []
    current = ""
    for line in lines:
        cleaned = re.sub(r"\s+", " ", line).strip()
        if not cleaned:
            continue
        if SPEC_BULLET_PATTERN.match(cleaned):
            if current:
                entries.append(current.strip())
            current = cleaned
            continue
        if current and _looks_like_standalone_spec_line(cleaned):
            entries.append(current.strip())
            current = cleaned
            continue
        if current:
            current = f"{current}\n{cleaned}"
            continue
        current = cleaned

    if current:
        entries.append(current.strip())
    return entries


def _should_skip_first_technical_line(lines: list[str]) -> bool:
    if len(lines) <= 1:
        return False
    first_line = re.sub(r"\s+", " ", lines[0]).strip()
    if not first_line:
        return False
    if not NUMBERED_ITEM_HEADER_PATTERN.match(first_line):
        return False
    return any(
        SPEC_BULLET_PATTERN.match(line) or _looks_like_standalone_spec_line(line)
        for line in lines[1:]
    )


def _looks_like_standalone_spec_line(line: str) -> bool:
    cleaned = re.sub(r"\s+", " ", line or "").strip()
    if not cleaned:
        return False
    if SPEC_BULLET_PATTERN.match(cleaned):
        return True
    if cleaned[0].islower():
        return False
    colon_index = cleaned.find(":")
    if 0 < colon_index <= 40:
        return True
    normalized = normalize_for_spec_match(cleaned)
    return bool(
        re.search(r"\b(cpu|memory|ram|storage|hdd|ssd|graphic|graphics|window|windows|form factor|power|warranty|bao hanh)\b", normalized)
        and (SPEC_NUMERIC_PATTERN.search(normalized) or re.search(r"\b\d+\b", normalized))
    )


def _split_technical_spec_bullet_prefix(entry: str) -> tuple[str, str]:
    cleaned = re.sub(r"\s+", " ", entry or "").strip()
    if not cleaned:
        return "", ""

    match = SPEC_BULLET_PATTERN.match(cleaned)
    if not match:
        return "", cleaned
    return match.group(0), cleaned[match.end() :].strip()


def _extract_raw_technical_spec_label(entry: str) -> tuple[str, str]:
    bullet_prefix, cleaned = _split_technical_spec_bullet_prefix(entry)
    if not cleaned:
        return bullet_prefix, ""

    colon_index = cleaned.find(":")
    if 0 < colon_index <= 80:
        return bullet_prefix, cleaned[: colon_index + 1].strip()
    return bullet_prefix, cleaned


def _format_technical_spec_label(entry: str) -> str:
    bullet_prefix, raw_label = _extract_raw_technical_spec_label(entry)
    if not raw_label:
        return ""

    field_key = _identify_technical_spec_field(entry)
    if field_key:
        label_text = CANONICAL_TECHNICAL_SPEC_LABELS.get(field_key, raw_label if raw_label.endswith(":") else f"{raw_label}:")
    elif raw_label.endswith(":"):
        label_text = raw_label
    else:
        label_text = raw_label
    return f"{bullet_prefix}{label_text}".strip()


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


def _extract_output_chunk_label(chunk: str) -> str:
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    colon_index = cleaned.find(":")
    if 0 < colon_index <= 80:
        return normalize_for_spec_match(cleaned[:colon_index])
    return ""


def _field_match_chunk_limit(field_key: str) -> int:
    return {
        "cpu": 7,
        "memory": 4,
        "hard_disks": 5,
        "graphic_card": 2,
        "window": 2,
        "power": 2,
        "form_factor": 2,
        "warranty": 2,
        "resolution": 2,
        "image_sensor": 1,
        "min_illumination": 1,
        "lens_fov": 1,
        "ir_range": 1,
        "frame_rate": 4,
        "video_compression": 3,
        "wdr": 1,
        "audio_function": 1,
        "protocols": 2,
        "security": 1,
        "analytics": 2,
        "display_size": 2,
        "display_resolution": 2,
        "display_ports": 4,
        "switch_ports": 3,
        "poe_standard": 2,
        "switching_capacity": 1,
        "forwarding_rate": 1,
        "mac_table": 1,
        "switch_features": 6,
    }.get(field_key, 2)


def _compact_chunk_for_display(field_key: str, chunk: str) -> str:
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    cleaned = LEADING_SYMBOL_BULLETS_PATTERN.sub("", cleaned).strip()
    if not cleaned:
        return ""
    if ":" not in cleaned:
        return cleaned

    label, body = cleaned.split(":", 1)
    body = body.strip()
    body = LEADING_SYMBOL_BULLETS_PATTERN.sub("", body).strip()
    if not body:
        return ""

    normalized_label = normalize_for_spec_match(label)
    custom_compactors = {
        normalize_for_spec_match("processor boost frequency"): lambda value: f"{value} boost",
        normalize_for_spec_match("processor cores"): lambda value: f"{value} cores",
        normalize_for_spec_match("processor threads"): lambda value: f"{value} threads",
        normalize_for_spec_match("processor cache"): lambda value: f"{value} cache",
        normalize_for_spec_match("number of hdds installed"): lambda value: f"{value} HDDs",
        normalize_for_spec_match("max. resolution"): lambda value: f"Max. Resolution {value}",
        normalize_for_spec_match("optical sensor size"): lambda value: f"Optical sensor size: {value}",
        normalize_for_spec_match("video compression formats"): lambda value: f"Video compression formats {value}",
        normalize_for_spec_match("hdmi ports quantity"): lambda value: f"HDMI {value}",
        normalize_for_spec_match("displayports quantity"): lambda value: f"DisplayPort {value}",
        normalize_for_spec_match("vga (d-sub) ports quantity"): lambda value: f"VGA {value}",
        normalize_for_spec_match("number of usb type-b upstream ports quantity"): lambda value: f"USB Type-B upstream {value}",
        normalize_for_spec_match("usb type-a downstream ports quantity"): lambda value: f"USB Type-A downstream {value}",
    }
    compact = custom_compactors.get(normalized_label)
    if compact is not None:
        return compact(body)

    if field_key == "poe_standard" and normalized_label == normalize_for_spec_match("networking standards"):
        standards = re.findall(r"IEEE\s*802\.3(?:af|at)\b", cleaned, re.IGNORECASE)
        if standards:
            deduped: list[str] = []
            seen_standards: set[str] = set()
            for standard in standards:
                normalized_standard = normalize_for_spec_match(standard)
                if normalized_standard in seen_standards:
                    continue
                seen_standards.add(normalized_standard)
                deduped.append(re.sub(r"\s+", " ", standard).strip())
            return "; ".join(deduped)
    if field_key in {"poe_standard", "power"} and normalize_for_spec_match(body) == "yes":
        return ""
    if field_key == "switch_features" and normalize_for_spec_match(body) == "yes":
        return label
    if field_key == "display_ports" and normalize_for_spec_match(body) == "yes":
        display_port_flags = {
            normalize_for_spec_match("dvi port"): "DVI",
            normalize_for_spec_match("built-in usb hub"): "USB hub",
            normalize_for_spec_match("hdmi"): "HDMI",
        }
        compacted_flag = display_port_flags.get(normalized_label)
        if compacted_flag is not None:
            return compacted_flag

    if field_key in {
        "cpu",
        "memory",
        "hard_disks",
        "graphic_card",
        "window",
        "form_factor",
        "power",
        "warranty",
        "resolution",
        "image_sensor",
        "min_illumination",
        "ir_range",
        "wdr",
        "audio_function",
        "security",
        "analytics",
        "display_size",
        "display_resolution",
        "switch_ports",
        "poe_standard",
        "switching_capacity",
        "forwarding_rate",
        "mac_table",
        "switch_features",
    }:
        return body

    return cleaned


def _compact_match_for_display(field_key: str, match: str) -> str:
    if not match:
        return ""

    seen: set[str] = set()
    lines: list[str] = []
    for raw_line in (match or "").splitlines():
        segments = [segment.strip() for segment in raw_line.split(";") if segment and segment.strip()]
        compacted_segments: list[str] = []
        for segment in segments:
            compacted = _compact_chunk_for_display(field_key, segment)
            if not compacted:
                continue
            normalized = normalize_for_spec_match(compacted)
            if normalized in seen:
                continue
            seen.add(normalized)
            compacted_segments.append(compacted)
        if compacted_segments:
            lines.append("; ".join(compacted_segments))
    return "\n".join(lines)


def _preferred_chunk_order(field_key: str, chunk: str) -> int:
    preferred_terms = TECHNICAL_SPEC_FIELD_HINTS.get(field_key, ())
    if not preferred_terms:
        return 999

    chunk_label = _extract_output_chunk_label(chunk)
    normalized_chunk = normalize_for_spec_match(chunk)
    if chunk_label:
        for index, term in enumerate(preferred_terms):
            normalized_term = normalize_for_spec_match(term)
            if chunk_label == normalized_term or _term_in_normalized_text(chunk_label, term):
                return index
    for index, term in enumerate(preferred_terms):
        if _term_in_normalized_text(normalized_chunk, term):
            return index
    return len(preferred_terms) + 1


def _field_chunk_matches_terms(field_key: str, chunk: str) -> bool:
    preferred_terms = TECHNICAL_SPEC_FIELD_HINTS.get(field_key, ())
    if not preferred_terms:
        return False

    normalized_chunk = normalize_for_spec_match(re.sub(r"\s+", " ", chunk or "").strip())
    if not normalized_chunk:
        return False

    chunk_label = _extract_output_chunk_label(chunk)
    if chunk_label and any(
        chunk_label == normalize_for_spec_match(term) or _term_in_normalized_text(chunk_label, term)
        for term in preferred_terms
    ):
        return True

    return any(_term_in_normalized_text(normalized_chunk, term) for term in preferred_terms)


def _clean_selected_chunk(field_key: str, chunk: str) -> str:
    cleaned = re.sub(r"\s+", " ", chunk or "").strip().rstrip(" .")
    if not cleaned:
        return ""
    normalized_cleaned = normalize_for_spec_match(cleaned)
    if field_key == "resolution" and (
        "listed resolutions" in normalized_cleaned
        or "high quality imaging" in normalized_cleaned
    ):
        return ""
    if (
        field_key == "video_compression"
        and (
            ("fps" in normalized_cleaned and not re.search(r"\bh\.?265\+?|h\.?264\+?|mjpeg\b", normalized_cleaned))
            or "region of interest" in normalized_cleaned
            or "bit rate" in normalized_cleaned
            or "profile" in normalized_cleaned
            or "main stream supports" in normalized_cleaned
            or "compression technology" in normalized_cleaned
        )
    ):
        return ""
    if (
        field_key == "frame_rate"
        and (
            "video compression" in normalized_cleaned
            or "region of interest" in normalized_cleaned
            or re.search(r"\bh\.?265\+?|h\.?264\+?|mjpeg\b", normalized_cleaned) is not None
        )
    ):
        return ""
    if ":" not in cleaned:
        return cleaned

    label, body = cleaned.split(":", 1)
    body = body.strip()
    if _is_empty_or_negative_field_value(body):
        return ""

    sentences = [part.strip() for part in re.split(r"(?<=\.)\s+", body) if part.strip()]
    if len(sentences) <= 1:
        return f"{label}: {body}".rstrip(" .")

    preferred_terms = TECHNICAL_SPEC_FIELD_HINTS.get(field_key, ())
    kept: list[str] = []
    for index, sentence in enumerate(sentences):
        normalized_sentence = normalize_for_spec_match(sentence)
        if index == 0:
            kept.append(sentence.rstrip(" ."))
            continue
        if ":" in sentence and any(_term_in_normalized_text(normalized_sentence, term) for term in preferred_terms):
            kept.append(sentence.rstrip(" ."))
            continue
        if any(_term_in_normalized_text(normalized_sentence, term) for term in preferred_terms):
            kept.append(sentence.rstrip(" ."))
            continue
        break

    body_text = ". ".join(part for part in kept if part).strip().rstrip(" .")
    return f"{label}: {body_text}".rstrip(" .") if body_text else f"{label}:"


def _identify_technical_spec_field(entry: str) -> str:
    _, raw_label = _extract_raw_technical_spec_label(entry)
    label = normalize_for_spec_match(raw_label)
    if not label:
        return ""
    label_core = label.rstrip(":").strip()
    if label_core.startswith("do phan giai") or label_core in {"resolution", "max resolution"}:
        return "resolution"
    if "cam bien" in label_core or label_core == "image sensor":
        return "image_sensor"
    if "do nhay sang" in label_core or label_core == "min illumination":
        return "min_illumination"
    if "do dai tieu cu" in label_core or label_core == "tieu cu" or "diagonal fov" in label_core or label_core == "fov":
        return "lens_fov"
    if label_core.startswith("hong ngoai") or label_core.startswith("ir") or label_core == "ir range":
        return "ir_range"
    if "toc do khung hinh" in label_core or label_core == "frame rate" or "fps" in label_core:
        return "frame_rate"
    if "chuan nen" in label_core or label_core in {"nen video", "video compression"}:
        return "video_compression"
    if "chong nguoc sang" in label_core or label_core == "wdr":
        return "wdr"
    if "thu am" in label_core or "micro" in label_core or label_core == "audio":
        return "audio_function"
    if "giao thuc" in label_core or label_core in {"protocols", "protocol"}:
        return "protocols"
    if "bao mat" in label_core or label_core == "security":
        return "security"
    if "phan tich" in label_core or label_core == "smart event":
        return "analytics"
    if label_core in {"kich thuoc", "kich co", "display size", "screen size"}:
        return "display_size"
    if label_core in {"hd type"}:
        return "display_resolution"
    if label_core in {"multiple inputs", "multiple input", "inputs", "input"}:
        return "display_ports"
    if "giao dien cong ket noi" in label or "giao tiep cong ket noi" in label or "cong ket noi" in label:
        return "switch_ports"
    if "tieu chuan poe" in label:
        return "poe_standard"
    if "kha nang chuyen mach" in label or "switching" in label:
        return "switching_capacity"
    if "kha nang chuyen tiep" in label or "forwarding" in label:
        return "forwarding_rate"
    if "bang dia chi mac" in label or "mac address" in label:
        return "mac_table"
    if "tinh nang co ban" in label or "basic feature" in label:
        return "switch_features"
    if "bao hanh" in label or "warranty" in label:
        return "warranty"
    if "power" in label or "nguon" in label or "dien ap" in label:
        return "power"
    if "hard disk" in label or "storage" in label:
        return "hard_disks"
    if "graphic" in label or "gpu" in label:
        return "graphic_card"
    if "window" in label or "operating system" in label or label == "os":
        return "window"
    if "memory" in label or "ram" in label:
        return "memory"
    if "cpu" in label or "processor" in label:
        return "cpu"
    if "form factor" in label or "chassis" in label:
        return "form_factor"
    return ""


def _extract_overlap_terms(normalized_text: str, terms: tuple[str, ...]) -> set[str]:
    found: set[str] = set()
    for term in terms:
        normalized_term = normalize_for_spec_match(term)
        if normalized_term and _term_in_normalized_text(normalized_text, term):
            found.add(normalized_term)
    return found


def _score_datasheet_chunks(
    technical_spec_text: str,
    datasheet_content: str,
    *,
    include_non_spec_labels: bool = False,
) -> list[tuple[int, int, int, int, tuple[str, ...], str]]:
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
        if label in CONTENT_NON_SPEC_LABELS and not include_non_spec_labels:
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


def _combine_preferred_scored_chunks(
    technical_spec_line: str,
    scored: list[tuple[int, int, int, int, tuple[str, ...], str]],
) -> str:
    field_key = _identify_technical_spec_field(technical_spec_line)
    if not field_key:
        return ""

    preferred_terms = TECHNICAL_SPEC_FIELD_HINTS.get(field_key, ())
    if not preferred_terms:
        return ""

    candidates: list[tuple[int, int, str, str]] = []
    selected: list[str] = []
    seen_labels: set[str] = set()
    seen_chunks: set[str] = set()

    for rank, (score, _, _, _, _, chunk) in enumerate(scored):
        normalized_chunk = re.sub(r"\s+", " ", chunk).strip()
        lowered_chunk = normalize_for_spec_match(normalized_chunk)
        if not lowered_chunk:
            continue
        chunk_label = _extract_output_chunk_label(normalized_chunk)
        matching_indexes: list[int] = []
        if chunk_label:
            matching_indexes = [
                index
                for index, term in enumerate(preferred_terms)
                if chunk_label == normalize_for_spec_match(term)
            ]
        if not matching_indexes and chunk_label:
            matching_indexes = [
                index
                for index, term in enumerate(preferred_terms)
                if _term_in_normalized_text(chunk_label, term)
            ]
        if not matching_indexes:
            matching_indexes = [
                index
                for index, term in enumerate(preferred_terms)
                if _term_in_normalized_text(lowered_chunk, term)
            ]
        if not matching_indexes:
            continue

        cleaned_chunk = _clean_selected_chunk(field_key, normalized_chunk)
        if not cleaned_chunk:
            continue
        candidates.append((matching_indexes[0], rank, cleaned_chunk, chunk_label))

    candidates.sort(key=lambda value: (value[0], value[1]))
    for _, _, chunk, chunk_label in candidates:
        lowered_chunk = normalize_for_spec_match(chunk)
        if chunk_label and chunk_label in seen_labels:
            continue
        if lowered_chunk in seen_chunks:
            continue

        seen_chunks.add(lowered_chunk)
        if chunk_label:
            seen_labels.add(chunk_label)
        selected.append(chunk)

        max_chunks = _field_match_chunk_limit(field_key)
        if len(selected) >= max_chunks:
            break

    if not selected:
        return ""
    return "; ".join(selected)


def _extract_direct_field_chunks(
    field_key: str,
    datasheet_content: str,
    *,
    skip_negative: bool = False,
) -> list[str]:
    preferred_terms = TECHNICAL_SPEC_FIELD_HINTS.get(field_key, ())
    if not preferred_terms:
        return []

    candidates: list[tuple[int, int, str, str]] = []
    for rank, chunk in enumerate(split_datasheet_chunks(datasheet_content)):
        content_label, content_body = _parse_content_label(chunk)
        if content_label in CONTENT_METADATA_LABELS:
            continue
        if content_label in CONTENT_NON_SPEC_LABELS:
            continue

        candidate_chunk = content_body or chunk
        normalized_chunk = normalize_for_spec_match(candidate_chunk)
        if not normalized_chunk:
            continue
        if skip_negative and _is_empty_or_negative_field_value(_extract_chunk_body(candidate_chunk)):
            continue

        chunk_label = _extract_output_chunk_label(candidate_chunk)
        matching_indexes: list[int] = []
        if chunk_label:
            matching_indexes = [
                index
                for index, term in enumerate(preferred_terms)
                if chunk_label == normalize_for_spec_match(term)
            ]
        if not matching_indexes and chunk_label:
            matching_indexes = [
                index
                for index, term in enumerate(preferred_terms)
                if _term_in_normalized_text(chunk_label, term)
            ]
        if not matching_indexes:
            matching_indexes = [
                index
                for index, term in enumerate(preferred_terms)
                if _term_in_normalized_text(normalized_chunk, term)
            ]
        if not matching_indexes:
            continue

        cleaned_chunk = _clean_selected_chunk(field_key, re.sub(r"\s+", " ", candidate_chunk).strip())
        if not cleaned_chunk:
            continue
        candidates.append((matching_indexes[0], rank, cleaned_chunk, chunk_label))

    candidates.sort(key=lambda value: (value[0], value[1]))
    selected: list[str] = []
    seen_labels: set[str] = set()
    seen_chunks: set[str] = set()
    max_chunks = _field_match_chunk_limit(field_key)

    for _, _, chunk, chunk_label in candidates:
        normalized_chunk = normalize_for_spec_match(chunk)
        if chunk_label and chunk_label in seen_labels:
            continue
        if normalized_chunk in seen_chunks:
            continue

        selected.append(chunk)
        seen_chunks.add(normalized_chunk)
        if chunk_label:
            seen_labels.add(chunk_label)
        if len(selected) >= max_chunks:
            break

    return selected


def _merge_field_match_with_direct_chunks(
    field_key: str,
    technical_spec_line: str,
    match: str,
    datasheet_content: str,
) -> str:
    if field_key not in {
        "cpu",
        "memory",
        "hard_disks",
        "graphic_card",
        "window",
        "form_factor",
        "power",
        "warranty",
        "resolution",
        "image_sensor",
        "min_illumination",
        "ir_range",
        "frame_rate",
        "video_compression",
        "wdr",
        "audio_function",
        "protocols",
        "security",
        "analytics",
        "display_size",
        "display_ports",
        "switch_ports",
        "poe_standard",
        "switching_capacity",
        "forwarding_rate",
        "mac_table",
        "switch_features",
    }:
        return match
    direct_chunks = _extract_direct_field_chunks(
        field_key,
        datasheet_content,
        skip_negative=True,
    )
    if not direct_chunks:
        return match
    normalized_match = normalize_for_spec_match(match or "")
    if field_key == "ir_range" and ("0 lux with ir" in normalized_match or "up to" in normalized_match):
        return match
    if field_key in {
        "resolution",
        "image_sensor",
        "min_illumination",
        "ir_range",
        "frame_rate",
        "video_compression",
        "wdr",
        "audio_function",
        "protocols",
        "security",
        "analytics",
    } and (
        not normalized_match
        or "listed resolutions" in normalized_match
        or len(match or "") > 260
    ):
        merged = []
    elif not match:
        merged = []
    else:
        merged = [part.strip() for part in match.split(";") if part and part.strip()]

    seen_labels = {
        label
        for label in (_extract_output_chunk_label(chunk) for chunk in merged)
        if label
    }
    seen_chunks = {
        normalize_for_spec_match(chunk)
        for chunk in merged
        if chunk and chunk.strip()
    }
    for chunk in direct_chunks:
        normalized_chunk = normalize_for_spec_match(chunk)
        chunk_label = _extract_output_chunk_label(chunk)
        if chunk_label and chunk_label in seen_labels:
            continue
        if normalized_chunk in seen_chunks:
            continue

        merged.append(chunk)
        seen_chunks.add(normalized_chunk)
        if chunk_label:
            seen_labels.add(chunk_label)

    ordered = [
        chunk
        for _, _, chunk in sorted(
            (_preferred_chunk_order(field_key, chunk), index, chunk)
            for index, chunk in enumerate(merged)
        )
    ]
    return "; ".join(ordered)


def _find_default_bullet_prefix(entries: list[str]) -> str:
    for entry in entries:
        bullet_prefix, _ = _split_technical_spec_bullet_prefix(entry)
        if bullet_prefix:
            return bullet_prefix
    return ""


def _format_aligned_entry_block(entry: str, match: str) -> str:
    cleaned_entry = (entry or "").strip()
    if not cleaned_entry:
        return ""
    display_label = _format_technical_spec_label(cleaned_entry) or cleaned_entry
    field_key = _identify_technical_spec_field(cleaned_entry)
    display_match = _compact_match_for_display(field_key, match) if field_key else match
    if not display_match:
        return display_label

    match_lines = [line.strip() for line in display_match.splitlines() if line and line.strip()]
    if not match_lines:
        return display_label
    inline_match = " ".join(match_lines).strip()
    return f"{display_label} {inline_match}".strip()


def _should_append_extra_datasheet_fields(existing_fields: set[str]) -> bool:
    return bool(existing_fields & {"cpu", "memory", "hard_disks", "form_factor", "power", "warranty"})


def _build_missing_datasheet_extra_blocks(
    *,
    existing_fields: set[str],
    datasheet_content: str,
    bullet_prefix: str = "",
) -> list[str]:
    if not _should_append_extra_datasheet_fields(existing_fields):
        return []

    blocks: list[str] = []
    for field_key in EXTRA_DATASHEET_FIELDS:
        if field_key in existing_fields:
            continue
        direct_chunks = _extract_direct_field_chunks(field_key, datasheet_content, skip_negative=True)
        if not direct_chunks:
            continue

        label = CANONICAL_TECHNICAL_SPEC_LABELS.get(field_key, f"{field_key}:")
        prefix = bullet_prefix if bullet_prefix else ""
        blocks.append(_format_aligned_entry_block(f"{prefix}{label}".strip(), "; ".join(direct_chunks)))
    return blocks


def _build_aligned_datasheet_blocks(
    technical_spec_text: str,
    datasheet_content: str,
    *,
    max_lines: int,
    include_non_spec_labels: bool = False,
) -> tuple[list[str], bool]:
    entries = split_technical_spec_entries(technical_spec_text)
    if not entries:
        return [], False

    bullet_prefix = _find_default_bullet_prefix(entries)
    existing_fields: set[str] = set()
    blocks: list[str] = []
    any_match = False

    for entry in entries[: max(1, int(max_lines))]:
        field_key = _identify_technical_spec_field(entry)
        if field_key:
            existing_fields.add(field_key)
        match = extract_best_matching_datasheet_chunk(
            entry,
            datasheet_content,
            include_non_spec_labels=include_non_spec_labels,
        )
        if match:
            any_match = True
        blocks.append(_format_aligned_entry_block(entry, match))

    extra_blocks = _build_missing_datasheet_extra_blocks(
        existing_fields=existing_fields,
        datasheet_content=datasheet_content,
        bullet_prefix=bullet_prefix,
    )
    if extra_blocks:
        any_match = True
        blocks.extend(extra_blocks)

    return blocks, any_match


def _extract_model_like_tokens(value: str) -> set[str]:
    normalized = normalize_for_spec_match(value)
    if not normalized:
        return set()
    patterns = (
        r"\bi[3579]-\d{4,5}[a-z]{0,2}\b",
        r"\b[a-z]-\d{4,5}[a-z]{0,2}\b",
        r"\b\d{3,5}[a-z]{1,3}\b",
    )
    tokens: set[str] = set()
    for pattern in patterns:
        tokens.update(match.group(0) for match in re.finditer(pattern, normalized))
    return tokens


def extract_relevant_datasheet_specs(technical_spec_text: str, datasheet_content: str, *, max_chunks: int = 8) -> str:
    entries = split_technical_spec_entries(technical_spec_text)
    if len(entries) >= 2:
        aligned_blocks, has_match = _build_aligned_datasheet_blocks(
            technical_spec_text,
            datasheet_content,
            max_lines=max(max(1, int(max_chunks)), len(entries)),
        )
        if has_match:
            return "\n".join(block for block in aligned_blocks if block and block.strip())

        aligned = extract_aligned_datasheet_specs(
            technical_spec_text,
            datasheet_content,
            max_lines=max(max(1, int(max_chunks)), len(entries)),
        )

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


def extract_best_matching_datasheet_chunk(
    technical_spec_line: str,
    datasheet_content: str,
    *,
    include_non_spec_labels: bool = False,
) -> str:
    field_key = _identify_technical_spec_field(technical_spec_line)
    scored = _score_datasheet_chunks(
        technical_spec_line,
        datasheet_content,
        include_non_spec_labels=include_non_spec_labels,
    )
    if not scored:
        if field_key:
            return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, "", datasheet_content)
        return ""

    combined = _combine_preferred_scored_chunks(technical_spec_line, scored)
    if combined:
        if field_key:
            return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, combined, datasheet_content)
        return combined

    best_chunk = scored[0][5]
    if field_key and not _field_chunk_matches_terms(field_key, best_chunk):
        return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, "", datasheet_content)
    if len(best_chunk) <= 220:
        if field_key:
            return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, best_chunk, datasheet_content)
        return best_chunk

    parts = [part.strip() for part in re.split(r"(?<=[\.;:])\s+", best_chunk) if len(part.strip()) >= 8]
    if len(parts) <= 1:
        if field_key:
            return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, best_chunk, datasheet_content)
        return best_chunk

    rescored = _score_datasheet_chunks(
        technical_spec_line,
        "\n".join(parts),
        include_non_spec_labels=include_non_spec_labels,
    )
    if not rescored:
        if field_key:
            return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, best_chunk, datasheet_content)
        return best_chunk

    merged_best = rescored[0][5]
    if field_key and not _field_chunk_matches_terms(field_key, merged_best):
        return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, "", datasheet_content)
    if field_key:
        return _merge_field_match_with_direct_chunks(field_key, technical_spec_line, merged_best, datasheet_content)
    return merged_best


def extract_aligned_datasheet_specs(
    technical_spec_text: str,
    datasheet_content: str,
    *,
    max_lines: int = 8,
    include_non_spec_labels: bool = False,
) -> str:
    blocks, _ = _build_aligned_datasheet_blocks(
        technical_spec_text,
        datasheet_content,
        max_lines=max_lines,
        include_non_spec_labels=include_non_spec_labels,
    )
    return "\n".join(block for block in blocks if block and block.strip())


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
