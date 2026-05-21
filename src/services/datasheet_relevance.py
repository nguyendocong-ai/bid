from __future__ import annotations

import html
import functools
import json
import re
import unicodedata
from src.ai.spec_extractor import TechnicalSpecExtractor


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
NUMBERED_OR_HIERARCHICAL_ITEM_PREFIX_PATTERN = re.compile(r"^\s*\d{1,2}(?:\.\d{1,2}){0,2}\s+")
PAGE_NUMBER_LINE_PATTERN = re.compile(r"^\s*\d{2,4}\s*$")
HTML_BREAK_PATTERN = re.compile(r"(?:\\u003c|<)\s*/?\s*br\s*/?(?:\\u003e|>)", re.IGNORECASE)
INLINE_JSON_VALUE_SPLIT_PATTERN = re.compile(
    r'"\s*,\s*"(?:description|value|rawValue|groupId|type|required|id|name)"\s*:\s*"',
    re.IGNORECASE,
)
ICECAT_JSON_SHELL_MARKERS = (
    '","rtb":',
    '"rtb":',
    '","story":',
    '"story":',
    '","videos":',
    '"videos":',
    '","tour3d":',
    '"tour3d":',
    '","3dtour":',
    '"3dtour":',
    '","related":',
    '"related":',
    '","coclink":',
    '"coclink":',
    '","multimedia":',
    '"multimedia":',
    '","reviews":',
    '"reviews":',
    '","previewurl":',
    '"previewurl":',
    '","previewsize":',
    '"previewsize":',
    '","previewheight":',
    '"previewheight":',
    '","previewwidth":',
    '"previewwidth":',
    '","buildid":',
    '"buildid":',
    '","__n_ssp":',
    '"__n_ssp":',
    '","scriptloader":',
    '"scriptloader":',
    '","page":"/[lang]/digital-product-passport"',
    '"page":"/[lang]/digital-product-passport"',
    '","query":{"uuid"',
    '"query":{"uuid"',
)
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
    "event_alarm": (
        "camera offline",
        "storage error",
        "disk full",
        "disk error",
        "ip conflict",
        "ip address conflict",
        "mac conflict",
        "mac address conflict",
        "network disconnection",
        "login lock",
        "illegal login",
        "tampering",
        "illegal access",
        "abnormal behaviour of fan",
        "abnormal behavior of fan",
        "fan abnormal",
        "exception",
        "alarm",
    ),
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
    "network_connector": ("rj45 connector", "connector", "modular plug", "8p8c", "keystone", "jack"),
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
DISPLAY_CONNECTOR_VALUE_TERMS = (
    "hdmi",
    "displayport",
    "display port",
    "usb",
    "usb c",
    "usb-c",
    "type c",
    "type-c",
    "vga",
    "rj45",
    "lan",
    "audio out",
    "audio output",
    "touch",
)
DISPLAY_CONNECTOR_CONTEXT_TERMS = ("cong ket noi", "ket noi", "multiple inputs", "inputs", "ports")
DISPLAY_CONNECTOR_REAR_TERMS = ("phia sau", "mat sau", "sau man hinh", "rear", "back")
DISPLAY_CONNECTOR_FRONT_TERMS = ("phia truoc", "mat truoc", "truoc man hinh", "front")
DISPLAY_RESOLUTION_TERMS = ("3840 x 2160", "3840x2160", "4k", "uhd", "qhd", "fhd", "full hd", "1920 x 1080", "1920x1080")
NEGATIVE_CHUNK_PATTERN = re.compile(
    r"\b(?:no|without|lack(?:ing)?|not supported|unsupported|khong|khong co|khong ho tro)\b",
    re.IGNORECASE,
)

# Mẫu dùng để dọn text lặp và text marketing.
MARKETING_TEXT_PATTERNS = [
    re.compile(r"feeling\s+protected", re.IGNORECASE),
    re.compile(r"from\s+the\s+bios\s+to\s+the\s+browser", re.IGNORECASE),
    re.compile(r"security\s+suite", re.IGNORECASE),
    re.compile(r"wolf\s+security", re.IGNORECASE),
    re.compile(r"hp\s+wolf", re.IGNORECASE),
    re.compile(r"above,?\s+in,?\s+and\s+below\s+the\s+os", re.IGNORECASE),
]

# Mẫu nhận diện spec bị lặp hoặc lặp gần giống nhau.
REDUNDANT_ELEMENT_PATTERN = re.compile(
    r"^([^;]+?)(?:;\s*\1)+", re.IGNORECASE
)  # ví dụ: "512 GB; 512 GB" -> "512 GB"

# Cả module này là một pipeline heuristic:
# chuẩn hóa text -> tách chunk -> chấm điểm -> ghép output dễ đọc.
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
    "storage_capacity": (
        "hdd capacity",
        "total storage capacity",
        "storage capacity",
        "capacity",
    ),
    "drive_size": (
        "hdd size",
        "drive size",
        "form factor",
        '3.5"',
        "3.5 inch",
        '2.5"',
        "2.5 inch",
    ),
    "spindle_speed": (
        "hdd speed",
        "rotation speed",
        "spindle speed",
        "rpm",
    ),
    "cache": (
        "buffer size",
        "cache",
        "buffer",
    ),
    "interface": (
        "hdd interface",
        "storage drive interface",
        "drive interface",
        "interface",
        "sata",
        "sas",
        "nvme",
        "pcie",
    ),
    "usage": (
        "usage",
        "surveillance storage",
        "surveillance",
    ),
    "storage_features": (
        "allframe",
        "24/7",
        "24 x 7",
        "dvr",
        "nvr",
        "stb",
        "workload rate",
        "hd cameras",
        "workloads",
    ),
    "raid_support": (
        "raid levels",
        "raid support",
        "raid controller",
        "raid",
    ),
    "mtbf": (
        "mean time to failure",
        "mean time between failures",
        "mttf",
        "mtbf",
        "reliability",
        "hours",
    ),
    "power_on_hours": (
        "power-on hours per year",
        "power on hours per year",
        "power-on hours",
        "annual power on hours",
    ),
    "bytes_per_sector": (
        "bytes per sector",
        "sector size",
    ),
    "nonrecoverable_read_errors": (
        "non-recoverable read errors per bits read",
        "nonrecoverable read errors per bits read",
        "read errors per bits read",
        "sector per 10e15",
    ),
    "sustained_transfer_rate": (
        "sustained transfer rate",
        "transfer rate",
        "transfer rate od",
        "max. sustained transfer rate",
        "mb/s",
    ),
    "average_latency": (
        "average latency",
        "latency",
        "rotational latency",
        "ms",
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
        "maximum resolution",
        "hd type",
        "max. resolution",
        "display resolution",
        "uhd",
        "4k",
        "resolution",
    ),
    "image_sensor": (
        "optical sensor size",
        "sensor format",
        "image sensor",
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
        "night vision distance",
        "supplement light range",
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
    "ip_camera_input_channels": (
        "ip video input",
        "video input",
        "video inputs",
        "max number of ip cameras",
        "max number of cameras",
        "camera input",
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
        "built-in microphone",
        "two-way audio",
        "microphone",
        "audio input",
        "audio output",
        "audio",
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
        "alarm event",
        "line crossing detection",
        "intrusion detection",
        "motion detection",
        "video tampering",
        "tripwire",
        "scene changing",
        "audio detection",
        "smd",
        "illegal login",
    ),
    "event_alarm": (
        "camera offline",
        "storage error",
        "disk full",
        "disk error",
        "ip conflict",
        "ip address conflict",
        "mac conflict",
        "mac address conflict",
        "network disconnection",
        "login lock",
        "illegal login",
        "tampering",
        "illegal access",
        "abnormal behaviour of fan",
        "abnormal behavior of fan",
        "fan abnormal",
        "exception",
    ),
    "sdk_api": (
        "sdk",
        "api",
        "isapi",
        "onvif",
        "profile s",
        "profile g",
        "profile t",
    ),
    "browser_support": (
        "browser",
        "internet explorer",
        "ie",
        "chrome",
        "firefox",
        "edge",
    ),
    "protection_rating": (
        "protection level",
        "ip67",
        "ip66",
        "ik10",
        "ik08",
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
    "network_connector": (
        "rj45 connector",
        "connector",
        "modular plug",
        "module plug",
        "8p8c",
        "8p/8c",
        "keystone",
        "jack",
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
TECHNICAL_SPEC_LABEL_VARIANTS: dict[str, tuple[str, str, str]] = {
    "resolution": ("Độ phân giải:", "Do phan giai:", "Resolution:"),
    "image_sensor": ("Cảm biến:", "Cam bien:", "Image Sensor:"),
    "min_illumination": ("Độ nhạy sáng:", "Do nhay sang:", "Min. Illumination:"),
    "lens_fov": ("Độ dài tiêu cự:", "Do dai tieu cu:", "Lens/FOV:"),
    "ir_range": ("Hồng ngoại (IR):", "Hong ngoai (IR):", "IR:"),
    "frame_rate": ("Tốc độ khung hình:", "Toc do khung hinh:", "Frame Rate:"),
    "video_compression": ("Chuẩn nén:", "Chuan nen:", "Video Compression:"),
    "ip_camera_input_channels": ("Đầu vào video IP:", "Dau vao video IP:", "IP Video Input:"),
    "wdr": ("Chống ngược sáng:", "Chong nguoc sang:", "WDR:"),
    "audio_function": ("Chức năng thu âm:", "Chuc nang thu am:", "Audio:"),
    "protocols": ("Giao thức:", "Giao thuc:", "Protocols:"),
    "security": ("Tiêu chuẩn bảo mật:", "Tieu chuan bao mat:", "Security:"),
    "analytics": ("Tính năng phân tích:", "Tinh nang phan tich:", "Analytics:"),
    "event_alarm": ("Cảnh báo bất thường:", "Canh bao bat thuong:", "Abnormal Alarm:"),
    "display_size": ("Kích thước:", "Kich thuoc:", "Display Size:"),
    "display_resolution": ("Độ phân giải:", "Do phan giai:", "Display Resolution:"),
    "display_ports": ("Multiple inputs:", "Multiple inputs:", "Multiple inputs:"),
    "switch_ports": ("Giao diện cổng kết nối:", "Giao dien cong ket noi:", "Ports:"),
    "poe_standard": ("Tiêu chuẩn PoE:", "Tieu chuan PoE:", "PoE:"),
    "switching_capacity": (
        "Khả năng chuyển mạch (Switching):",
        "Kha nang chuyen mach (Switching):",
        "Switching:",
    ),
    "forwarding_rate": (
        "Khả năng chuyển tiếp (Forwarding):",
        "Kha nang chuyen tiep (Forwarding):",
        "Forwarding:",
    ),
    "mac_table": ("Bảng địa chỉ MAC:", "Bang dia chi MAC:", "MAC Table:"),
    "switch_features": (
        "Hỗ trợ các tính năng cơ bản:",
        "Ho tro cac tinh nang co ban:",
        "Features:",
    ),
}
TECHNICAL_SPEC_ENGLISH_HINTS: dict[str, tuple[str, ...]] = {
    "storage_capacity": ("storage capacity", "capacity", "hdd capacity"),
    "drive_size": ("drive size", "size", "form factor"),
    "spindle_speed": ("spindle speed", "rotation speed", "rpm"),
    "mtbf": ("mtbf", "mttf", "mean time to failure", "mean time between failures"),
    "power_on_hours": ("power-on hours", "power-on hours per year", "annual power on hours"),
    "bytes_per_sector": ("bytes per sector", "sector size"),
    "nonrecoverable_read_errors": (
        "non-recoverable read errors per bits read",
        "nonrecoverable read errors per bits read",
        "read errors per bits read",
    ),
    "sustained_transfer_rate": ("sustained transfer rate", "transfer rate", "transfer rate od", "mb/s"),
    "average_latency": ("average latency", "latency", "rotational latency"),
    "cache": ("cache", "buffer size", "buffer"),
    "interface": ("interface", "hdd interface", "storage drive interface"),
    "usage": ("usage", "surveillance", "camera"),
    "storage_features": ("allframe", "24/7", "dvr", "nvr", "stb", "features"),
    "raid_support": ("raid", "raid support", "raid levels", "raid controller"),
    "resolution": ("resolution", "max resolution"),
    "image_sensor": ("image sensor", "sensor"),
    "min_illumination": ("illumination", "lux"),
    "lens_fov": ("fov", "focal", "lens"),
    "ir_range": ("ir", "infrared"),
    "frame_rate": ("frame rate", "fps"),
    "video_compression": ("video compression", "compression"),
    "ip_camera_input_channels": (
        "ip video input",
        "video input",
        "camera input",
        "max number of ip cameras",
        "max number of cameras",
    ),
    "wdr": ("wdr",),
    "audio_function": ("audio", "microphone"),
    "protocols": ("protocol", "api"),
    "security": ("security", "authentication"),
    "analytics": ("analytics", "smart event"),
    "event_alarm": (
        "abnormal alarm",
        "exception",
        "camera offline",
        "storage error",
        "disk full",
        "ip conflict",
        "mac conflict",
        "login lock",
        "illegal login",
        "fan abnormal",
    ),
    "sdk_api": ("sdk", "api", "isapi", "onvif"),
    "browser_support": ("browser", "chrome", "firefox", "internet explorer"),
    "protection_rating": ("protection", "ip67", "ik10"),
    "display_size": ("display size", "screen size", "display diagonal"),
    "display_resolution": ("display resolution", "resolution"),
    "display_ports": ("multiple inputs", "hdmi", "displayport", "vga"),
    "switch_ports": ("port", "ethernet", "rj-45", "gigabit"),
    "poe_standard": ("poe", "power over ethernet"),
    "switching_capacity": ("switching", "capacity"),
    "forwarding_rate": ("forwarding",),
    "mac_table": ("mac address", "mac table"),
    "switch_features": ("feature", "qos", "vlan", "snmp"),
    "network_connector": ("connector", "modular plug", "8p8c", "jack", "keystone", "rj45"),
}
# Gán lại bằng literal Unicode an toàn để formatter vẫn in ra nhãn tiếng Việt ngắn gọn,
# kể cả khi lịch sử file từng có mojibake.
TECHNICAL_SPEC_LABEL_VARIANTS = {
    "resolution": ("\u0110\u1ed9 ph\u00e2n gi\u1ea3i:", "Do phan giai:", "Resolution:"),
    "image_sensor": ("C\u1ea3m bi\u1ebfn:", "Cam bien:", "Image Sensor:"),
    "min_illumination": ("\u0110\u1ed9 nh\u1ea1y s\u00e1ng:", "Do nhay sang:", "Min. Illumination:"),
    "lens_fov": ("\u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1:", "Do dai tieu cu:", "Lens/FOV:"),
    "ir_range": ("H\u1ed3ng ngo\u1ea1i (IR):", "Hong ngoai (IR):", "IR:"),
    "frame_rate": ("T\u1ed1c \u0111\u1ed9 khung h\u00ecnh:", "Toc do khung hinh:", "Frame Rate:"),
    "ip_camera_input_channels": (
        "\u0110\u1ea7u v\u00e0o video IP:",
        "Dau vao video IP:",
        "IP Video Input:",
    ),
    "video_compression": ("Chu\u1ea9n n\u00e9n:", "Chuan nen:", "Video Compression:"),
    "wdr": ("Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng:", "Chong nguoc sang:", "WDR:"),
    "audio_function": ("Ch\u1ee9c n\u0103ng thu \u00e2m:", "Chuc nang thu am:", "Audio:"),
    "protocols": ("Giao th\u1ee9c:", "Giao thuc:", "Protocols:"),
    "security": ("Ti\u00eau chu\u1ea9n b\u1ea3o m\u1eadt:", "Tieu chuan bao mat:", "Security:"),
    "analytics": ("T\u00ednh n\u0103ng ph\u00e2n t\u00edch:", "Tinh nang phan tich:", "Analytics:"),
    "event_alarm": (
        "C\u1ea3nh b\u00e1o b\u1ea5t th\u01b0\u1eddng:",
        "Canh bao bat thuong:",
        "Abnormal Alarm:",
    ),
    "sdk_api": ("SDK/API:", "SDK/API:", "SDK/API:"),
    "browser_support": ("Tr\u00ecnh duy\u1ec7t h\u1ed7 tr\u1ee3:", "Trinh duyet ho tro:", "Browser Support:"),
    "protection_rating": ("Ti\u00eau chu\u1ea9n b\u1ea3o v\u1ec7:", "Tieu chuan bao ve:", "Protection:"),
    "display_size": ("K\u00edch th\u01b0\u1edbc:", "Kich thuoc:", "Display Size:"),
    "display_resolution": ("\u0110\u1ed9 ph\u00e2n gi\u1ea3i:", "Do phan giai:", "Display Resolution:"),
    "display_ports": ("Multiple inputs:", "Multiple inputs:", "Multiple inputs:"),
    "switch_ports": ("Giao di\u1ec7n c\u1ed5ng k\u1ebft n\u1ed1i:", "Giao dien cong ket noi:", "Ports:"),
    "poe_standard": ("Ti\u00eau chu\u1ea9n PoE:", "Tieu chuan PoE:", "PoE:"),
    "switching_capacity": (
        "Kh\u1ea3 n\u0103ng chuy\u1ec3n m\u1ea1ch (Switching):",
        "Kha nang chuyen mach (Switching):",
        "Switching:",
    ),
    "forwarding_rate": (
        "Kh\u1ea3 n\u0103ng chuy\u1ec3n ti\u1ebfp (Forwarding):",
        "Kha nang chuyen tiep (Forwarding):",
        "Forwarding:",
    ),
    "mac_table": ("B\u1ea3ng \u0111\u1ecba ch\u1ec9 MAC:", "Bang dia chi MAC:", "MAC Table:"),
    "switch_features": (
        "H\u1ed7 tr\u1ee3 c\u00e1c t\u00ednh n\u0103ng c\u01a1 b\u1ea3n:",
        "Ho tro cac tinh nang co ban:",
        "Features:",
    ),
    "network_connector": ("\u0110\u1ea7u m\u1ea1ng:", "Dau mang:", "Connector:"),
    "storage_capacity": (
        "Dung l\u01b0\u1ee3ng \u1ed5 c\u1ee9ng:",
        "Dung luong o cung:",
        "Storage Capacity:",
    ),
    "raid_support": ("RAID:", "RAID:", "RAID:"),
    "drive_size": (
        "K\u00edch th\u01b0\u1edbc:",
        "Kich thuoc:",
        "Drive Size:",
    ),
    "spindle_speed": (
        "T\u1ed1c \u0111\u1ed9 quay:",
        "Toc do quay:",
        "Spindle Speed:",
    ),
    "cache": (
        "B\u1ed9 nh\u1edb Cache:",
        "Bo nho Cache:",
        "Cache:",
    ),
    "interface": (
        "Chu\u1ea9n giao ti\u1ebfp:",
        "Chuan giao tiep:",
        "Interface:",
    ),
    "usage": (
        "Nhu c\u1ea7u s\u1eed d\u1ee5ng:",
        "Nhu cau su dung:",
        "Usage:",
    ),
    "storage_features": (
        "T\u00ednh n\u0103ng kh\u00e1c:",
        "Tinh nang khac:",
        "Other Features:",
    ),
    "mtbf": ("MTBF:", "MTBF:", "MTBF:"),
    "power_on_hours": (
        "Gi\u1edd b\u1eadt ngu\u1ed3n m\u1ed7i n\u0103m:",
        "Gio bat nguon moi nam:",
        "Power-On Hours Per Year:",
    ),
    "bytes_per_sector": ("Bytes per Sector:", "Bytes per Sector:", "Bytes per Sector:"),
    "nonrecoverable_read_errors": ("Read Errors:", "Read Errors:", "Read Errors:"),
    "sustained_transfer_rate": (
        "T\u1ed1c \u0111\u1ed9 truy\u1ec1n OD:",
        "Toc do truyen OD:",
        "Sustained Transfer Rate:",
    ),
    "average_latency": (
        "\u0110\u1ed9 tr\u1ec5 trung b\u00ecnh:",
        "Do tre trung binh:",
        "Average Latency:",
    ),
}
EMBEDDED_TECHNICAL_LABEL_SPLIT_PATTERN = re.compile(
    r"\s*(?:[;|–—]|(?<=\s)[-](?=\s))\s*|\s+(?=(?:"
    r"Do\s+phan\s+giai(?:\s+toi\s+da|\s+toi\s+thieu)?|"
    r"Tan\s+so\s+quet|"
    r"Ty\s+le\s+man\s+hinh|"
    r"Ket\s+noi|"
    r"Nguon\s+dien|"
    r"Loa\s+tich\s+hop|"
    r"Ho\s+tro\s+thiet\s+bi\s+lap\s+lich|"
    r"Cong\s+nghe\s+phan\s+chieu\s+hinh\s+anh|"
    r"Thoi\s+gian\s+man\s+trap|"
    r"Do\s+sang\s+toi\s+thieu|"
    r"Bo\s+loc\s+cat\s+IR|"
    r"Dieu\s+chinh\s+goc|"
    r"Loai\s+ong\s+kinh|"
    r"Do\s+dai\s+tieu\s+cu(?:\s*&\s*FOV)?|"
    r"(?:Tam\s+quan\s+sat|Tam\s+nhin)\s+hong\s+ngoai|"
    r"Hong\s+ngoai\s*\(IR\)|"
    r"Toc\s+do\s+khung\s+hinh|"
    r"Chuan\s+nen(?:\s+hinh\s+anh)?|"
    r"Chong\s+nguoc\s+sang(?:\s+WDR)?|"
    r"WDR|"
    r"Tinh\s+nang\s+phan\s+tich|"
    r"Phat\s+hien\s+con\s+nguoi|"
    r"Tieu\s+chuan\s+bao\s+ve|"
    r"Tieu\s+chuan\s+chong\s+nuoc|"
    r"IP\s*\d{2}|"
    r"Tich\s+hop\s+MIC|"
    r"Giao\s+thuc|"
    r"Alarm\s+event|"
    r"Canh\s+bao\s+bat\s+thuong|"
    r"Dung\s+l(?:u[oô]ng)\s+o\s+cung|"
    r"Kich\s+thuoc|"
    r"Toc\s+do\s+quay(?:\s+o\s+cung)?(?:\s*\(RPM\))?|"
    r"Bo\s+nho\s+Cache|"
    r"Chuan\s+giao\s+tiep|"
    r"Nhu\s+cau\s+su\s+dung|"
    r"Tinh\s+nang\s+khac|"
    r"Bao\s+hanh|"
    r"Thoi\s+gian\s+trung\s+binh\s+giua\s+cac\s+lan\s+hong\s+hoc(?:\s*\(MTBF,\s*hours\))?|"
    r"Gio\s+bat\s+nguon\s+moi\s+nam(?:\s*\(Power-On\s+Hours\s+per\s+Year\))?|"
    r"Bytes\s+per\s+Sector|"
    r"Non-recoverable\s+Read\s+Errors\s+per\s+Bits\s+Read|"
    r"Toc\s+do\s+truyen\s+lien\s+tuc(?:\s+OD)?|"
    r"Do\s+tre\s+trung\s+binh(?:\s*\(ms\))?|"
    r"Dung\s+l\u01b0\u1ee3ng\s+\u1ed5\s+c\u1ee9ng|"
    r"K\u00edch\s+th\u01b0\u1edbc|"
    r"T\u1ed1c\s+\u0111\u1ed9\s+quay(?:\s+\u1ed5\s+c\u1ee9ng)?(?:\s*\(RPM\))?|"
    r"B\u1ed9\s+nh\u1edb\s+Cache|"
    r"Chu\u1ea9n\s+giao\s+ti\u1ebfp|"
    r"Nhu\s+c\u1ea7u\s+s\u1eed\s+d\u1ee5ng|"
    r"T\u00ednh\s+n\u0103ng\s+kh\u00e1c|"
    r"B\u1ea3o\s+h\u00e0nh)(?:\s*:|\s*(?:>=|<=|=|>|<|\u2265|\u2264)))",
    re.IGNORECASE,
)
PROTECTED_EMBEDDED_TECHNICAL_LABEL_PATTERNS = (
    re.compile(re.escape("Giao diện cổng kết nối:"), re.IGNORECASE),
    re.compile(re.escape("Giao dien cong ket noi:"), re.IGNORECASE),
    re.compile(re.escape("Giao tiếp cổng kết nối:"), re.IGNORECASE),
    re.compile(re.escape("Giao tiep cong ket noi:"), re.IGNORECASE),
)
EXTRA_DATASHEET_FIELDS = ("graphic_card", "window")
COMPUTE_EXTRA_FIELD_ANCHORS = {
    "cpu",
    "memory",
    "hard_disks",
    "storage_capacity",
}
GRAPHICS_CARD_FALSE_POSITIVE_LABELS = {
    "supported graphics resolutions",
    "display resolution",
    "max resolution",
    "max. resolution",
    "maximum resolution",
    "hd type",
    "resolution",
}
GRAPHICS_CARD_REQUIRED_MARKERS = (
    "graphics card",
    "graphics card model",
    "intel graphics",
    "intel uhd",
    "intel iris",
    "iris xe",
    "nvidia",
    "geforce",
    "quadro",
    "radeon",
    "rtx",
    "gtx",
    "arc graphics",
    "gpu",
)
IMAGE_SENSOR_FALSE_POSITIVE_LABELS = {
    "image sensor number",
}
AUDIO_FUNCTION_FALSE_POSITIVE_LABELS = {
    "audio input channels",
    "audio output channels",
    "audio formats supported",
    "built-in speaker(s)",
    "built in speaker(s)",
    "number of microphones",
    "sample rate",
}
IR_RANGE_FALSE_POSITIVE_LABELS = {
    "day/night mode",
    "day night mode",
    "detect distance",
    "led type",
    "night vision",
    "observe distance",
    "recognize distance",
    "supplement light type",
}
EVENT_ALARM_FALSE_POSITIVE_LABELS = {
    "alarm input channels",
    "alarm output channels",
    "alarm input",
    "alarm output",
}
VIDEO_COMPRESSION_FALSE_POSITIVE_LABELS = {
    "date",
    "width",
    "height",
    "depth",
    "package width",
    "package height",
    "package depth",
}
EVENT_ALARM_CANONICAL_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bcamera offline\b|\bvideo loss\b", "Camera offline"),
    (r"\bstorage error\b|\bdisk error\b|\bhdd error\b", "Storage error"),
    (r"\bdisk full\b|\bstorage full\b|\bhdd full\b", "Disk full"),
    (r"\bip(?: address)? conflict\b", "IP conflict"),
    (r"\bmac(?: address)? conflict\b", "MAC conflict"),
    (r"\blogin lock\b", "Login lock"),
    (r"\billegal login\b", "Illegal login"),
    (r"\bnetwork disconnection\b|\bnetwork offline\b", "Network disconnection"),
    (r"\btampering\b|\bvideo tampering\b", "Tampering"),
    (r"\billegal access\b", "Illegal access"),
    (r"\babnormal behavio[u]?r of fan\b|\bfan abnormal\b|\babnormal fan\b", "Fan abnormal"),
)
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
    "Mean time to failure (MTTF)",
    "Mean time between failures (MTBF)",
    "Power-On Hours per Year",
    "Bytes per Sector",
    "Non-recoverable Read Errors per Bits Read",
    "Sustained transfer rate OD",
    "Maximum sustained transfer rate OD",
    "Average latency",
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


# Giữ lại định nghĩa cuối cùng để logic match phía sau luôn nhất quán,
# kể cả khi lịch sử file từng có nhiều bản normalize trùng nhau.
def normalize_for_spec_match(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value or "")
    without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    without_marks = without_marks.replace("\u0111", "d").replace("\u0110", "D")
    without_marks = without_marks.replace("ÃƒÆ’Ã¢â‚¬Å¾ÃƒÂ¢Ã¢â€šÂ¬Ã‹Å“", "d").replace("ÃƒÆ’Ã¢â‚¬Å¾Ãƒâ€šÃ‚Â", "D").replace("ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Â", "x")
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
    # Chuẩn hóa label một lần rồi cache để mọi bước parse bảng PDF dùng cùng
    # một danh sách ưu tiên.
    labels = tuple(
        (normalize_for_spec_match(label), label)
        for label in DATASHEET_FIELD_LABELS
        if normalize_for_spec_match(label)
    )
    return tuple(sorted(labels, key=lambda item: len(item[0]), reverse=True))


def _normalize_datasheet_pdf_table_line(line: str) -> str:
    # Nhiều datasheet PDF trộn bảng, bullet và label/body trên cùng dòng,
    # nên helper này đưa về format `label: body` trước khi split tiếp.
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
    # Quyết định xem dòng sau chỉ là phần value nối tiếp hay là một entry mới.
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
    # Ghép các dòng value-only vào entry trước để tránh tách vụn dữ liệu bảng PDF.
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
    # Bóc phần body ra khỏi chunk `label: body` nếu có.
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    if ":" not in cleaned:
        return cleaned
    return cleaned.split(":", 1)[1].strip()


def _is_empty_or_negative_field_value(value: str) -> bool:
    # Nhận diện các giá trị rỗng hoặc phủ định để bỏ khỏi output cuối.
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
    # Bóc các cặp name/value từ JSON-like text thành chunk có thể score được.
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
        value = _normalize_datasheet_html_breaks(decoded_value or "")
        value = re.sub(r"\s*\n\s*", "; ", value)
        value = re.sub(r"\s+", " ", value).strip()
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
    # Nhận diện dòng chỉ là vỏ HTML/script để không đưa vào chunk spec.
    cleaned = re.sub(r"\s+", " ", line or "").strip().lower()
    if not cleaned:
        return False
    if any(token in cleaned for token in ("googletagmanager", "ns.html?id=gtm", "gtm-", "iframe src=")):
        return True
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
    # Bóc token từ technical spec thành 2 nhóm:
    # từ khóa và token số học để phục vụ scoring ở các bước sau.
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
    # Suy ra nhóm spec lớn như display, power, storage... từ term gợi ý.
    categories: set[str] = set()
    if not normalized_spec:
        return categories

    for category, terms in SPEC_CATEGORY_TERMS.items():
        if any(_term_in_normalized_text(normalized_spec, term) for term in terms):
            categories.add(category)
    return categories


def _normalize_datasheet_html_breaks(content: str) -> str:
    # Chuẩn hóa line break kiểu HTML/Icecat để tránh gộp nhiều bullet vào một chunk.
    cleaned = re.sub(
        r"\\u([0-9a-fA-F]{4})",
        lambda match: chr(int(match.group(1), 16)),
        str(content or ""),
    )
    cleaned = html.unescape(cleaned)
    cleaned = HTML_BREAK_PATTERN.sub("\n", cleaned)
    return cleaned


def _strip_icecat_json_shell_tail(content: str) -> str:
    # Bỏ phần shell JSON của Icecat Next.js như `tour3d/related/multimedia/__N_SSP` nếu bị dính vào cùng chunk.
    cleaned = str(content or "")
    lowered = cleaned.lower()
    cut_positions = [position for marker in ICECAT_JSON_SHELL_MARKERS if (position := lowered.find(marker)) >= 0]
    if cut_positions:
        cleaned = cleaned[: min(cut_positions)]
    return cleaned.strip().strip(",:;")


def _looks_like_icecat_json_shell_line(line: str) -> bool:
    # Nhận diện chunk shell/metadata của Icecat để không dùng làm spec hoặc summary.
    cleaned = re.sub(r"\s+", " ", str(line or "")).strip()
    if not cleaned:
        return False

    lowered = cleaned.lower()
    if any(marker in lowered for marker in ICECAT_JSON_SHELL_MARKERS):
        return True

    return lowered.startswith(
        (
            '{"props":{"pageprops"',
            '"props":{"pageprops"',
            '{"page":"/[lang]/digital-product-passport"',
            '"page":"/[lang]/digital-product-passport"',
        )
    )


def _sanitize_inline_json_value_noise(content: str) -> str:
    # Cắt các mảnh JSON nội tuyến bị rò vào text flatten từ Icecat như `","description":"","value":"`.
    sanitized_segments: list[str] = []
    for raw_segment in re.split(r"\s*;\s*", str(content or "").replace(r"\"", '"')):
        segment = re.sub(r"\s+", " ", raw_segment or "").strip()
        if not segment:
            continue
        segment = INLINE_JSON_VALUE_SPLIT_PATTERN.split(segment, maxsplit=1)[0].strip()
        if not segment:
            continue
        sanitized_segments.append(segment)
    return "; ".join(sanitized_segments)


def _is_codec_bitrate_segment(text: str) -> bool:
    normalized = normalize_for_spec_match(text)
    if not normalized or "kbps" not in normalized:
        return False
    return re.fullmatch(r"(?:h\.?26[45][a-z0-9+.-]*|m-?jpeg)\s*:\s*.+\bkbps\b.*", normalized) is not None


def _strip_video_compression_bitrate_noise(content: str) -> str:
    # Loại các cặp `H.264/H.265: ... kbps` khi chúng chỉ là bitrate, không phải danh sách chuẩn nén.
    kept_segments = [
        segment.strip()
        for segment in re.split(r"\s*;\s*", str(content or ""))
        if segment and segment.strip() and not _is_codec_bitrate_segment(segment)
    ]
    return "; ".join(kept_segments)


def _extract_protection_rating_tokens(content: str) -> list[str]:
    # Với field bảo vệ, chỉ giữ các mã IP/IK thật sự có giá trị và bỏ marketing text xung quanh.
    normalized = _normalize_datasheet_html_breaks(content)
    normalized = re.sub(r"<[^>]+>", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        return []

    tokens: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"\b(?:IP\s*\d{2}[A-Z]?|IK\s*\d{2})\b", normalized, re.IGNORECASE):
        token = re.sub(r"\s+", "", match.group(0)).upper()
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return tokens


def _extract_ip_camera_input_channel_count(content: str) -> str:
    # Chuẩn hóa các biến thể `64-ch IP video input`, `64 kênh IP camera` về một giá trị ngắn gọn.
    normalized = normalize_for_spec_match(content)
    if not normalized:
        return ""
    if "audio" in normalized and "video input" not in normalized and "ip video input" not in normalized:
        return ""

    match = re.search(r"\b(\d{1,3})\s*(?:-\s*)?(?:ch|channels?|kenh)\b", normalized, re.IGNORECASE)
    if match is None:
        match = re.search(r"\b(?:max(?:imum)?\s+number\s+of\s+(?:ip\s+)?cameras?|video input|ip video input)\s*[:\-]?\s*(\d{1,3})\b", normalized, re.IGNORECASE)
    if match is None:
        match = re.search(r"\b(\d{1,3})\s*(?:ip\s*)?cameras?\b", normalized, re.IGNORECASE)
    if match is None:
        return ""
    return f"{int(match.group(1))} kênh"


def _extract_raid_support_value(content: str) -> str:
    # Rút gọn các biến thể RAID về định dạng `RAID 0/1/5/6/10`.
    normalized = normalize_for_spec_match(content)
    if "raid" not in normalized:
        return ""

    match = re.search(
        r"\braid(?:\s+levels?)?\s*[:\-]?\s*((?:\d{1,2})(?:\s*(?:/|,|;|and|or)\s*\d{1,2})*)\b",
        normalized,
        re.IGNORECASE,
    )
    if match is None:
        match = re.search(r"\braid\s*(\d{1,2})\b", normalized, re.IGNORECASE)
    if match is None:
        if "supported" in normalized or "support" in normalized:
            return "RAID supported"
        return "RAID"

    levels = re.findall(r"\d{1,2}", match.group(1))
    if not levels:
        return "RAID"
    deduped_levels: list[str] = []
    seen_levels: set[str] = set()
    for level in levels:
        if level in seen_levels:
            continue
        seen_levels.add(level)
        deduped_levels.append(level)
    return f"RAID {'/'.join(deduped_levels)}"


def _extract_event_alarm_value(content: str) -> str:
    # Giữ riêng các bất thường hệ thống/cảnh báo bất thường và bỏ các nhãn alarm channel.
    cleaned = _normalize_datasheet_html_breaks(content)
    cleaned = re.sub(r"\s+", " ", cleaned or "").strip()
    if not cleaned:
        return ""

    chunk_label = _extract_output_chunk_label(cleaned)
    if chunk_label in EVENT_ALARM_FALSE_POSITIVE_LABELS:
        return ""

    normalized = normalize_for_spec_match(cleaned)
    content_label, content_body = _parse_content_label(cleaned)
    normalized_label = normalize_for_spec_match(content_label or chunk_label)
    normalized_body = normalize_for_spec_match(content_body or "")
    if re.fullmatch(r"\d+(?:\.\d+)?\s*channels?", normalized_body):
        return ""

    selected_terms: list[str] = []
    seen_terms: set[str] = set()
    for pattern, display_value in EVENT_ALARM_CANONICAL_PATTERNS:
        if re.search(pattern, normalized, re.IGNORECASE) is None:
            continue
        normalized_display = normalize_for_spec_match(display_value)
        if normalized_display in seen_terms:
            continue
        seen_terms.add(normalized_display)
        selected_terms.append(display_value)
    if selected_terms:
        return "; ".join(selected_terms)

    if any(token in normalized_label for token in ("canh bao bat thuong", "abnormal", "exception")):
        fallback_body = strip_trailing_table_header_noise(content_body or "").strip(" -,:;.")
        if fallback_body:
            return fallback_body
    return ""


def split_datasheet_chunks(content: str) -> list[str]:
    # Chuẩn hóa text thô thành các chunk nhỏ để scoring và summarize ổn định hơn.
    raw_content = str(content or "")
    json_named_value_chunks = _extract_json_named_value_chunks(raw_content)
    prepared = _normalize_datasheet_html_breaks(raw_content).replace("\r", "\n").replace("•", "\n")
    prepared = CONTENT_LABEL_SPLIT_PATTERN.sub("\n", prepared)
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
        if _looks_like_html_shell_line(line) or _looks_like_icecat_json_shell_line(line):
            continue
        line = _strip_icecat_json_shell_tail(line)
        line = re.sub(r"\s+", " ", line).strip()
        if not line or _looks_like_icecat_json_shell_line(line):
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
    # Một số nguồn dồn nhiều field trên cùng một dòng, nên tách thêm theo label.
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


def _clean_datasheet_chunk(chunk: str) -> str:
    """
    Dọn nội dung lặp và marketing trong một chunk.
    Ví dụ: "512 GB; SSD; 512 GB SSD storage" -> "512 GB SSD storage"
    """
    if not chunk:
        return chunk

    chunk = _strip_icecat_json_shell_tail(chunk)
    if not chunk or _looks_like_icecat_json_shell_line(chunk):
        return ""

    # Bỏ các đoạn marketing để giữ lại spec thật.
    for pattern in MARKETING_TEXT_PATTERNS:

        chunk = pattern.sub(" ", chunk)  # Thay bằng khoảng trắng để tránh dính từ.

    # Dọn khoảng trắng và dấu câu thừa.
    chunk = re.sub(r"\s*;+\s*;+", " ", chunk)  # Bỏ semicolon lặp.
    chunk = re.sub(r"\s+", " ", chunk)  # Gộp whitespace.
    chunk = chunk.strip()

    if not chunk:
        return chunk

    # Nếu chunk giống mô tả sản phẩm dài hơn là spec, chỉ giữ phần có ích nhất.
    if ";" in chunk:
        word_count = len(chunk.split())
        semicolon_count = chunk.count(";")
        if word_count > 30 and semicolon_count > 3:
            parts = [p.strip() for p in chunk.split(";") if p.strip() and len(p.strip()) > 3]
            if parts:
                chunk = "; ".join(parts[:min(3, len(parts))])

    # Gỡ các phần lặp trong chuỗi ngăn cách bằng semicolon.
    if ";" in chunk:
        parts = [p.strip() for p in chunk.split(";") if p.strip()]
        cleaned_parts = []
        seen_exact = set()
        seen_storage_units = set()  # Chỉ theo dõi các giá trị storage (GB/TB/MB).

        for part in parts:
            part_lower = part.lower()

            if part_lower in seen_exact:
                continue

            # Với storage thì tránh lặp cùng dung lượng; không áp dụng cho fps/hz.
            is_storage_spec = any(unit in part_lower for unit in ["gb", "tb", "mb", "storage", "disk", "ssd"])
            if is_storage_spec:
                numeric_vals = re.findall(r"(\d+(?:\.\d+)?)\s*(gb|tb|mb)", part_lower)
                is_duplicate_storage = False
                for num, unit in numeric_vals:
                    val_key = f"{num}{unit}"
                    if val_key in seen_storage_units:
                        is_duplicate_storage = True
                        break
                
                if is_duplicate_storage:
                    continue

                for num, unit in numeric_vals:
                    val_key = f"{num}{unit}"
                    seen_storage_units.add(val_key)

            # Giữ bản mô tả dài hơn nếu hai phần chỉ khác nhau ở mức bao hàm.
            is_substring = False
            for i, existing_part in enumerate(cleaned_parts):
                existing_lower = existing_part.lower()
                if part_lower in existing_lower and part_lower != existing_lower:
                    is_substring = True
                    break
                elif existing_lower in part_lower and existing_lower != part_lower:
                    cleaned_parts[i] = part  # Thay bằng bản dài hơn.
                    is_substring = "skip_adding"
                    break

            if is_substring != "skip_adding" and not is_substring:
                cleaned_parts.append(part)
                seen_exact.add(part_lower)

        if cleaned_parts:
            chunk = "; ".join(cleaned_parts)

    return chunk.strip()


def split_technical_spec_entries(technical_spec_text: str) -> list[str]:
    # Chia technical_spec thành từng entry/spec line riêng để align từng field.
    technical_spec_text = repair_broken_vietnamese_syllables(technical_spec_text or "")

    def _strip_table_row_prefix(line: str) -> str:
        # Bỏ prefix kiểu bảng nhiều cột để giữ lại phần spec thật ở cuối dòng.
        cleaned_line = re.sub(r"\s+", " ", line or "").strip()
        if not cleaned_line:
            return ""
        parts = [part.strip() for part in cleaned_line.split("|")]
        if len(parts) >= 4 and parts[0].strip().isdigit():
            normalized_second = normalize_for_spec_match(parts[1]) if len(parts) > 1 else ""
            normalized_third = normalize_for_spec_match(parts[2]) if len(parts) > 2 else ""
            if normalized_second and normalized_third and (
                normalized_second == normalized_third
                or normalized_second in normalized_third
                or normalized_third in normalized_second
            ):
                return parts[-1]
        return cleaned_line

    lines = [
        _strip_table_row_prefix(line)
        for line in (technical_spec_text or "").splitlines()
        if line
        and line.strip()
        and not PAGE_NUMBER_LINE_PATTERN.match(line.strip())
        and not _is_inline_table_header_noise_line(line.strip())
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
            
        # Kiểm tra xem dòng này có thực sự là một bullet mới không, hay là phần nối tiếp
        is_bullet = bool(SPEC_BULLET_PATTERN.match(cleaned))
        is_continuation = False
        
        if current:
            # Nếu dòng trước chưa kết thúc câu (không có dấu chấm/hai chấm) 
            # HOẶC dòng hiện tại bắt đầu bằng chữ thường/số/ngoặc đơn
            # thì ta coi là phần nối tiếp (ngay cả khi có dấu bullet dư thừa)
            prev_content = current.strip()
            curr_content = cleaned.lstrip("-+*• ").strip()
            
            if not prev_content.endswith((".", ":", "!", "?")):
                if not curr_content or curr_content[0].islower() or curr_content[0].isdigit() or curr_content[0] == "(":
                    # Tránh gộp nếu dòng hiện tại chứa từ khóa chỉ phía (sau/trước) cho cổng kết nối
                    if any(term in normalize_for_spec_match(curr_content) for term in DISPLAY_CONNECTOR_REAR_TERMS + DISPLAY_CONNECTOR_FRONT_TERMS):
                        is_continuation = False
                    else:
                        is_continuation = True
            elif "(" in prev_content and ")" not in prev_content[prev_content.rfind("("):]:
                is_continuation = True

        if is_bullet and not is_continuation:
            if current:
                entries.append(current.strip())
            current = cleaned
            continue
            
        if current:
            # Nối dòng, dọn dẹp bullet dư thừa nếu là continuation
            if is_continuation:
                cleaned = cleaned.lstrip("-+*• ").strip()
            current = f"{current} {cleaned}"
            continue
            
        current = cleaned

    if current:
        entries.append(current.strip())

    deduped_entries: list[str] = []
    seen_entries: set[str] = set()
    for entry in entries:
        for expanded_entry in _split_embedded_technical_spec_entry(entry):
            normalized_entry = normalize_for_spec_match((expanded_entry or "").rstrip(" ."))
            if not normalized_entry or normalized_entry in seen_entries:
                continue
            seen_entries.add(normalized_entry)
            deduped_entries.append(expanded_entry)
    return deduped_entries


def _should_skip_first_technical_line(lines: list[str]) -> bool:
    # Một số file có dòng đầu chỉ là header phụ, nên bỏ nếu nó không phải spec thật.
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
    # Nhận diện dòng spec độc lập để tránh dính sang entry trước đó khi ghép multiline.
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
    if bool(
        re.search(
            r"\b(cpu|processor|bo xu ly|ryzen|intel core|core i[3579]|memory|ram|ddr4|ddr5|storage|hdd|ssd|nvme|m\.?2|graphic|graphics|video card|window|windows|monitor|form factor|power|nguon|warranty|bao hanh|keyboard|mouse|wireless combo)\b",
            normalized,
        )
        and (SPEC_NUMERIC_PATTERN.search(normalized) or re.search(r"\b\d+\b", normalized))
    ):
        return True
    return bool(
        re.search(
            r"\b(do phan giai|thoi gian man trap|do sang toi thieu|bo loc cat ir|dieu chinh goc|loai ong kinh|do dai tieu cu|cam bien|cmos|min illumination|toc do khung hinh|loa tich hop|speaker|h\.265|h\.264|encoding|wdr|day night|3d nr|roi|awb|agc|blc|hlc|fixed lens|lens|ir|micro|audio input|audio output|giao thuc|protocol|onvif|alarm event|tripwire|intrusion|scene changing|audio detection|smd|sdk|api|chrome|firefox|internet explorer|ip67|ik10|ik08|poe)\b",
            normalized,
        )
    )


def _looks_like_previous_spec_continuation(previous: str, line: str) -> bool:
    # PDF bảng desktop hay xuống dòng giữa câu của một thông số; giữ chúng trong cùng entry.
    normalized_previous = normalize_for_spec_match(previous)
    normalized_line = normalize_for_spec_match(line)
    if not normalized_previous or not normalized_line:
        return False
    if any(token in normalized_previous for token in ("bo mach chu", "motherboard", "mainboard")):
        if (
            normalized_line.startswith(("core i", "intel core", "amd ryzen", "4 x ddr", "2 x pcie"))
            or "dimm" in normalized_line
            or "toi da" in normalized_line
            or "socket" in normalized_line
            or "chipset" in normalized_line
        ):
            return True
    return False


def _split_technical_spec_bullet_prefix(entry: str) -> tuple[str, str]:
    # Tách prefix bullet để phần còn lại có thể so khớp label/body dễ hơn.
    cleaned = re.sub(r"\s+", " ", entry or "").strip()
    if not cleaned:
        return "", ""

    match = SPEC_BULLET_PATTERN.match(cleaned)
    if not match:
        return "", cleaned
    return match.group(0), cleaned[match.end() :].strip()


def _split_embedded_technical_spec_entry(entry: str) -> list[str]:
    # Một entry đôi khi chứa nhiều field gộp lại, nên tách thêm trước khi dedupe.
    bullet_prefix, cleaned = _split_technical_spec_bullet_prefix(entry)
    if not cleaned:
        return [entry.strip()]
    
    # Tách kể cả khi không có dấu hai chấm, nếu có dấu gạch ngang phân tách đặc thù.
    if ":" not in cleaned and " – " not in cleaned and " — " not in cleaned and " - " not in cleaned:
        return [entry.strip()]

    protected_cleaned = cleaned
    protected_labels: dict[str, str] = {}
    protected_index = 0

    for pattern in PROTECTED_EMBEDDED_TECHNICAL_LABEL_PATTERNS:
        def _protect_label(match: re.Match[str]) -> str:
            # Tạm thay label "khó cắt" bằng placeholder để split không làm vỡ cụm đó.
            nonlocal protected_index
            placeholder = f"__TBMT_PROTECTED_LABEL_{protected_index}__:"
            protected_index += 1
            protected_labels[placeholder] = match.group(0)
            return placeholder

        protected_cleaned = pattern.sub(_protect_label, protected_cleaned)

    parts = [
        part.strip()
        for part in EMBEDDED_TECHNICAL_LABEL_SPLIT_PATTERN.split(protected_cleaned)
        if part and part.strip()
    ]
    if len(parts) <= 1:
        return [entry.strip()]

    if protected_labels:
        parts = [
            functools.reduce(
                lambda current, replacement: current.replace(replacement[0], replacement[1]),
                protected_labels.items(),
                part,
            )
            for part in parts
        ]

    first_part = parts[0]
    normalized_first_part = normalize_for_spec_match(first_part)
    if (
        first_part
        and ":" not in first_part
        and NUMBERED_OR_HIERARCHICAL_ITEM_PREFIX_PATTERN.match(normalized_first_part)
    ):
        parts = parts[1:]
    if not parts:
        return []

    return [f"{bullet_prefix}{part}".strip() if bullet_prefix else part for part in parts]


def _extract_raw_technical_spec_label(entry: str) -> tuple[str, str]:
    # Bóc phần label thô từ một entry để quyết định còn giữ nguyên hay chuẩn hóa lại.
    bullet_prefix, cleaned = _split_technical_spec_bullet_prefix(entry)
    if not cleaned:
        return bullet_prefix, ""

    colon_index = cleaned.find(":")
    if 0 < colon_index <= 80:
        return bullet_prefix, cleaned[: colon_index + 1].strip()
    
    # Nếu không có dấu hai chấm, kiểm tra xem có phải là label tiếng Anh đã biết không
    if _looks_like_english_technical_label(normalize_for_spec_match(cleaned)):
        return bullet_prefix, cleaned
        
    return bullet_prefix, ""


def _looks_like_english_technical_label(normalized_label: str) -> bool:
    # Một số label tiếng Anh nên giữ nguyên dạng English thay vì ép sang nhãn Việt.
    english_prefixes = (
        "resolution",
        "image sensor",
        "min illumination",
        "lens",
        "fov",
        "ir range",
        "frame rate",
        "ip video input",
        "video compression",
        "abnormal alarm",
        "protocols",
        "security",
        "analytics",
        "browser support",
        "protection",
    )
    return any(normalized_label.startswith(prefix) for prefix in english_prefixes)


def _should_preserve_raw_technical_label(field_key: str, raw_label: str) -> bool:
    # Giữ nguyên label gốc nếu nó đã ngắn, rõ và không phải dạng label phụ.
    if NUMBERED_OR_HIERARCHICAL_ITEM_PREFIX_PATTERN.match(normalize_for_spec_match(raw_label)):
        return False
    normalized_label = normalize_for_spec_match(raw_label)
    short_labels = {
        normalize_for_spec_match(label)
        for label in (
            CANONICAL_TECHNICAL_SPEC_LABELS.get(field_key, ""),
            *(TECHNICAL_SPEC_LABEL_VARIANTS.get(field_key, ())),
        )
        if label
    }
    if normalized_label in short_labels:
        return True
    return not normalized_label.startswith(
        (
            "ho tro",
            "dap ung",
            "alarm event",
            "canh bao",
            "micro tich hop",
            "tich hop",
        )
    )


def _preferred_technical_spec_label(field_key: str, raw_label: str) -> str | None:
    # Chọn label hiển thị tốt nhất cho field: ưu tiên canonical, rồi label Việt/Anh phù hợp.
    variants = TECHNICAL_SPEC_LABEL_VARIANTS.get(field_key)
    normalized_label = normalize_for_spec_match(raw_label)
    if variants and field_key == "analytics":
        return variants[0]

    if raw_label.endswith(":") and _should_preserve_raw_technical_label(field_key, raw_label):
        return raw_label

    canonical_label = CANONICAL_TECHNICAL_SPEC_LABELS.get(field_key)
    if canonical_label:
        return canonical_label

    if not variants:
        return None

    if any(ord(char) > 127 for char in raw_label):
        return variants[0]
    if _looks_like_english_technical_label(normalized_label) and any(
        term in normalized_label for term in TECHNICAL_SPEC_ENGLISH_HINTS.get(field_key, ())
    ):
        return variants[2]
    return variants[1]


def _format_technical_spec_label(entry: str) -> str:
    # Ghép bullet prefix + label đã chuẩn hóa để render lại technical spec cho UI.
    bullet_prefix, raw_label = _extract_raw_technical_spec_label(entry)
    field_key = _identify_technical_spec_field(entry)
    
    if field_key:
        # Nếu đã nhận diện được field_key, ưu tiên dùng nhãn chuẩn (canonical)
        label_text = _preferred_technical_spec_label(field_key, raw_label) or raw_label
        if not label_text.endswith(":"):
            label_text = f"{label_text}:"
    elif raw_label:
        label_text = raw_label if raw_label.endswith(":") else f"{raw_label}:"
    else:
        return ""

    if field_key in _DISPLAY_FIELDS_WITHOUT_BULLET_PREFIX:
        return label_text.strip()
    return f"{bullet_prefix}{label_text}".strip()


TECHNICAL_SPEC_DISPLAY_VALUE_PREFIX_PATTERNS: dict[str, tuple[str, ...]] = {
    "operating_frequency": (r"^(?:tần số làm việc|tan so lam viec|operating frequency)\s*[:,-]?\s*",),
    "detection_range": (r"^(?:phạm vi phát hiện|pham vi phat hien|detection range)\s*[:,-]?\s*",),
    "detection_angle": (
        r"^(?:góc phát hiện(?: ngang, dọc)?|goc phat hien(?: ngang, doc)?|detection angle)\s*[:,-]?\s*",
    ),
    "touchscreen": (r"^(?:màn hình cảm ứng|man hinh cam ung|touchscreen)\s*[:,-]?\s*",),
    "cpu": (r"^(?:bộ xử lý|bo xu ly|cpu|processor)\s*[:,-]?\s*",),
    "memory": (r"^(?:memory|ram)\s*[:,-]?\s*",),
    "hard_disks": (r"^(?:hard disks?|storage|ssd|hdd|nvme|m\.?2)\s*[:,-]?\s*",),
    "storage_capacity": (r"^(?:dung luong o cung|storage capacity|capacity)\s*[:,-]?\s*",),
    "drive_size": (r"^(?:kich thuoc|drive size|size)\s*[:,-]?\s*",),
    "spindle_speed": (
        r"^(?:toc do quay(?:\s+o\s+cung)?(?:\s*\(rpm\))?|spindle speed|rotation speed)\s*[:<>=,\-]*\s*",
    ),
    "mtbf": (
        r"^(?:thoi\s+gian\s+trung\s+binh\s+giua\s+cac\s+lan\s+hong\s+hoc(?:\s*\(mtbf,\s*hours\))?|mtbf|mttf|mean time to (?:failure|between failures))\s*[:<>=,\-]*\s*",
    ),
    "power_on_hours": (
        r"^(?:gio\s+bat\s+nguon\s+moi\s+nam(?:\s*\(power-on\s+hours\s+per\s+year\))?|power-on hours per year|power on hours per year)\s*[:<>=,\-]*\s*",
    ),
    "bytes_per_sector": (r"^(?:bytes per sector|sector size)\s*[:<>=,\-]*\s*",),
    "nonrecoverable_read_errors": (
        r"^(?:non-recoverable read errors per bits read|nonrecoverable read errors per bits read|read errors per bits read)\s*[:<>=,\-]*\s*",
    ),
    "sustained_transfer_rate": (
        r"^(?:toc\s+do\s+truyen\s+lien\s+tuc(?:\s+od)?|sustained transfer rate(?:\s+od)?|maximum sustained transfer rate(?:\s+od)?)\s*[:<>=,\-]*\s*",
    ),
    "average_latency": (
        r"^(?:do\s+tre\s+trung\s+binh(?:\s*\(ms\))?|average latency|latency|rotational latency)\s*[:<>=,\-]*\s*",
    ),
    "cache": (r"^(?:bo nho cache|cache|buffer size|buffer)\s*[:,-]?\s*",),
    "interface": (r"^(?:chuan giao tiep|interface|hdd interface|storage drive interface)\s*[:,-]?\s*",),
    "usage": (r"^(?:nhu cau su dung|usage)\s*[:,-]?\s*",),
    "storage_features": (r"^(?:tinh nang khac|other features)\s*[:,-]?\s*",),
    "raid_support": (
        r"^(?:hỗ trợ(?:\s+tối thiểu)?\s+các?\s+|ho tro(?:\s+toi thieu)?\s+cac?\s+)?raid(?:\s+levels?)?\s*[:,-]?\s*",
    ),
    "graphic_card": (r"^(?:video card|graphic card|graphics?)\s*[:,-]?\s*",),
    "window": (r"^(?:windows|window|operating system)\s*[:,-]?\s*",),
    "form_factor": (r"^(?:form factor)\s*[:,-]?\s*",),
    "power": (r"^(?:nguồn|nguon|power)\s*[:,-]?\s*",),
    "warranty": (r"^(?:bảo hành|bao hanh|warranty)\s*[:,-]?\s*",),
    "resolution": (r"^(?:độ phân giải(?: tối thiểu)?|do phan giai(?: toi thieu)?|resolution)\s*[:,-]?\s*",),
    "image_sensor": (r"^(?:cảm biến(?: tối thiểu)?|cam bien(?: toi thieu)?|image sensor)\s*[:,-]?\s*",),
    "min_illumination": (r"^(?:độ nhạy sáng|do nhay sang|min\.?\s*illumination)\s*[:,-]?\s*",),
    "lens_fov": (r"^(?:độ dài tiêu cự|do dai tieu cu|lens/?fov)\s*[:,-]?\s*",),
    "ir_range": (r"^(?:hồng ngoại\s*\(ir\)|hong ngoai\s*\(ir\)|ir(?: range)?)\s*[:,-]?\s*",),
    "frame_rate": (r"^(?:tốc độ khung hình|toc do khung hinh|frame rate)\s*[:,-]?\s*",),
    "ip_camera_input_channels": (
        r"^(?:hỗ trợ\s+)?(?:đầu vào video ip|dau vao video ip|ip video input|video input|camera input|max(?:imum)? number of (?:ip )?cameras?)\s*[:,-]?\s*",
    ),
    "video_compression": (
        r"^(?:hỗ trợ chuẩn|ho tro chuan|chuẩn nén|chuan nen|video compression)\s*[:,-]?\s*",
    ),
    "wdr": (r"^(?:chống ngược sáng|chong nguoc sang)\s*[:,-]?\s*",),
    "audio_function": (
        r"^(?:micro tích hợp|micro tich hop|tích hợp micro|tich hop micro|chức năng thu âm|chuc nang thu am|audio)\s*[:,-]?\s*",
    ),
    "protocols": (
        r"^(?:hỗ trợ các giao thức|ho tro cac giao thuc|giao thức|giao thuc|protocols?)\s*[:,-]?\s*",
    ),
    "security": (
        r"^(?:tiêu chuẩn bảo mật|tieu chuan bao mat|security)\s*[:,-]?\s*",
    ),
    "analytics": (
        r"^(?:alarm event|cảnh báo|canh bao|tính năng phân tích|tinh nang phan tich|analytics)\s*[:,-]?\s*",
    ),
    "event_alarm": (
        r"^(?:cảnh báo bất thường|canh bao bat thuong|abnormal(?: alarm)?|exception(?: alarm)?|alert)\s*[:,-]?\s*",
    ),
    "sdk_api": (
        r"^(?:hỗ trợ\s+|ho tro\s+)",
        r"^(?:sdk/api|sdk|api)\s*[:,-]?\s*",
    ),
    "browser_support": (
        r"^(?:hỗ trợ các trình duyệt|ho tro cac trinh duyet|trình duyệt hỗ trợ|trinh duyet ho tro|browser support)\s*[:,-]?\s*",
    ),
    "protection_rating": (
        r"^(?:đáp ứng chuẩn|dap ung chuan|tiêu chuẩn bảo vệ|tieu chuan bao ve|protection)\s*[:,-]?\s*",
    ),
    "switch_ports": (
        r"^(?:giao diện cổng kết nối|giao dien cong ket noi|ports?)\s*[:,-]?\s*",
    ),
    "poe_standard": (
        r"^(?:tiêu chuẩn poe|tieu chuan poe|poe)\s*[:,-]?\s*",
    ),
    "switching_capacity": (
        r"^(?:khả năng chuyển mạch\s*\(switching\)|kha nang chuyen mach\s*\(switching\)|switching(?: capacity)?)\s*[:,-]?\s*",
    ),
    "forwarding_rate": (
        r"^(?:khả năng chuyển tiếp\s*\(forwarding\)|kha nang chuyen tiep\s*\(forwarding\)|forwarding(?: rate)?)\s*[:,-]?\s*",
    ),
    "mac_table": (
        r"^(?:bảng địa chỉ mac|bang dia chi mac|mac table)\s*[:,-]?\s*",
    ),
    "switch_features": (
        r"^(?:hỗ trợ các tính năng cơ bản|ho tro cac tinh nang co ban|features?)\s*[:,-]?\s*",
    ),
    "network_connector": (
        r"^(?:dau mang|dau noi mang|connector|modular plug|keystone jack|jack)\s*[:,-]?\s*",
    ),
}

_DISPLAY_FIELDS_WITHOUT_BULLET_PREFIX = {
    "detection_angle",
    "detection_range",
    "operating_frequency",
    "touchscreen",
}

TECHNICAL_SPEC_DISPLAY_VALUE_PREFIX_PATTERNS["display_ports"] = (
    r"^(?:ports?|multiple inputs?|inputs?|input)\s*[:,-]?\s*",
)

TRAILING_PROCUREMENT_UNIT_PATTERN = re.compile(
    r"\s+(?:chiec|chi[eế]c|cai|c[aá]i|bo|b[oộ]|thung|th[uù]ng|tui|t[uú]i|cuon|cu[oộ]n|met|m[eé]t|m|soi|s[oợ]i|hop|h[oộ]p|goi|g[oó]i|cay|c[aâ]y|cap|c[aặ]p)\s+\d+(?:[.,]\d+)?(?:\s*x\s*\d+)?$",
    re.IGNORECASE,
)

TRAILING_COUNT_MULTIPLIER_PATTERN = re.compile(
    r"(?:\b(?:\d+(?:[.,]\d+)?(?:tb|gb|mb|kb|fo|u|mp|rpm|hz|w|v|a|mm|cm|m|inch|in)?|cat5e?|cat6a?|rj45))\s*[x×]\s*\d+$",
    re.IGNORECASE,
)


TRAILING_TABLE_HEADER_NOISE_PATTERNS = (
    re.compile(
        r"(?:^|[\s;,.|])(?:\d{1,4}\s+)?(?:stt|tt|hang\s*muc\s*so)\s+ten\s+hang\s+hoa(?:\s*/\s*(?:dich\s*vu|dịch\s*vụ)|\s+li[eê]n\s+quan)?\b.*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:^|[\s;,.|])(?:\d{1,4}\s+)?(?:yeu\s*cau|yêu\s*cầu|thong\s*so|thông\s*số)\s+ky\s*thuat(?:\s+va\s+cac\s+tieu\s*chuan|\s+và\s+các\s+tiêu\s*chuẩn)?\b.*$",
        re.IGNORECASE,
    ),
)

GENERIC_TRAILING_TABLE_CUTOFF_PATTERN = re.compile(
    r"(?:^|[\s;,.|])(?:\d{1,4}\s+)?(?:stt|tt|hang\s*muc\s*so)\b.*$",
    re.IGNORECASE,
)
BROKEN_VIETNAMESE_SYLLABLE_PATTERN = re.compile(
    r"\b(?P<head>[BCDGHKLMNPQRSTVXĐYbcdghklmnpqrstvxđy])\s+(?P<tail>[A-Za-zÀ-ỹ]{1,5})\b",
    re.UNICODE,
)
INLINE_TABLE_HEADER_NOISE_LINE_PATTERNS = (
    re.compile(
        r"^(?:\d{1,4}\s+)?(?:stt|tt|hang\s*muc\s*so)\s+ten\s+hang\s+hoa(?:\s*/\s*dich\s*vu|\s+dich\s*vu|\s+lien\s+quan)?(?:\s+(?:yeu\s*cau|thong\s*so)\s+ky\s*thuat(?:\s+va\s+cac\s+tieu\s*chuan)?)?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:\d{1,4}\s+)?(?:yeu\s*cau|thong\s*so)\s+ky\s*thuat(?:\s+va\s+cac\s+tieu\s*chuan)?$",
        re.IGNORECASE,
    ),
)


def _is_inline_table_header_noise_line(value: str) -> bool:
    cleaned = re.sub(r"\s+", " ", value or "").strip()
    if not cleaned:
        return False
    normalized = normalize_for_spec_match(cleaned)
    return any(pattern.match(normalized) for pattern in INLINE_TABLE_HEADER_NOISE_LINE_PATTERNS)


def repair_broken_vietnamese_syllables(value: str) -> str:
    repaired = str(value or "")
    if not repaired:
        return ""

    def _join_if_broken(match: re.Match[str]) -> str:
        head = str(match.group("head") or "")
        tail = str(match.group("tail") or "")
        if not any(ord(char) > 127 for char in tail):
            return match.group(0)
        return f"{head}{tail}"

    while True:
        updated = BROKEN_VIETNAMESE_SYLLABLE_PATTERN.sub(_join_if_broken, repaired)
        if updated == repaired:
            return updated
        repaired = updated


def strip_trailing_table_header_noise(value: str) -> str:
    # Cắt các đoạn header/table noise ở cuối giá trị spec.
    cleaned = re.sub(r"\s+", " ", value or "").strip()
    if not cleaned:
        return ""
    output = cleaned
    for pattern in TRAILING_TABLE_HEADER_NOISE_PATTERNS:
        stripped = pattern.sub("", output).strip(" -,:;.|")
        if stripped != output:
            output = stripped
    fallback_match = GENERIC_TRAILING_TABLE_CUTOFF_PATTERN.search(output)
    if fallback_match and fallback_match.start() >= 8:
        output = output[: fallback_match.start()].strip(" -,:;.|")
    return output or cleaned


MONITOR_TV_NOISE_TERMS = (
    "smart tivi",
    "loai tivi",
    "tivi",
    "webos",
    "lg thinq",
    "alexa",
    "airplay",
    "google cast",
    "youtube",
    "netflix",
    "vieon",
    "tv 360",
    "voice recognition",
    "voice search",
    "magic remote",
    "remote thong minh",
    "tien ich",
    "tien ich thong minh",
    "tinh nang ai",
    "ai agent",
    "ai concierge",
    "ai chatbot",
    "ai search",
    "copilot",
    "web browser",
    "trinh duyet",
    "sound sync",
    "sound mode",
    "sound pro",
    "filmmaker mode",
    "dynamic tone mapping",
    "super upscaling",
    "game mode",
    "allm",
    "hgig",
    "hdr10",
    "hdr10+",
    "web browser",
    "operating system",
    "he dieu hanh",
    "ket noi internet",
    "kết nối internet",
    "ung dung",
    "ứng dụng",
    "noi dung",
    "nội dung",
    "dien thoai",
    "điện thoại",
)

MONITOR_TV_KEEP_TERMS = (
    "kich co man hinh",
    "kich thuoc man hinh",
    "kich thuoc",
    "do phan giai",
    "loai man hinh",
    "den nen",
    "tan so quet",
    "ty le man hinh",
    "bo xu ly",
    "ket noi",
    "cong hdmi",
    "displayport",
    "usb c",
    "usb-c",
)

MONITOR_DISPLAY_ALLOWED_TERMS = (
    "kich co man hinh",
    "kich thuoc man hinh",
    "kich thuoc",
    "do phan giai",
    "tan so quet",
    "ty le man hinh",
    "ket noi",
    "wifi",
    "wi-fi",
    "wireless",
    "hdmi",
    "displayport",
    "display port",
    "usb c",
    "usb-c",
    "rj45",
    "nguon dien",
    "dien ap",
    "loa tich hop",
    "speaker",
    "do sang",
    "brightness",
    "cam ung",
    "touch",
    "panel",
    "vesa",
    "response time",
)

MONITOR_DISPLAY_PORT_VALUE_CUTOFF_PATTERN = re.compile(
    r"\b(?:ho\s+tro|cong\s+nghe)\b.*$",
    re.IGNORECASE,
)
CAMERA_DISPLAY_SENSOR_RATIO_PATTERN = re.compile(
    r'\b\d+\s*/\s*\d+(?:[.,]\d+)?\s*(?:inch|in|["”″])?\b',
    re.IGNORECASE,
)
CAMERA_DISPLAY_MEGAPIXEL_PATTERN = re.compile(
    r"\b\d{1,2}\s*(?:mp|megapixel(?:s)?)\b",
    re.IGNORECASE,
)
CAMERA_DISPLAY_FPS_PATTERN = re.compile(
    r"(?:@\s*)?(?P<value>\d+(?:[.,]\d+)?(?:\s*/\s*\d+(?:[.,]\d+)?)?)\s*fps\b",
    re.IGNORECASE,
)
CAMERA_DISPLAY_LENS_PATTERN = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*mm\b(?:[^,\n;]*?\b(?:fixed\s*lens|lens|fov)\b)?",
    re.IGNORECASE,
)
CAMERA_DISPLAY_IR_DISTANCE_PATTERN = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?:mtr|m)\b",
    re.IGNORECASE,
)
CAMERA_DISPLAY_ALARM_IO_PATTERN = re.compile(
    r"alarm\s*i\s*/\s*o\s*:\s*(?P<value>[^;\n]+)",
    re.IGNORECASE,
)
CAMERA_DISPLAY_AUDIO_IO_PATTERN = re.compile(
    r"audio\s*i\s*/\s*o\s*:\s*(?P<value>[^;\n]+)",
    re.IGNORECASE,
)
COMPUTER_DISPLAY_INLINE_LABEL_SPLIT_PATTERN = re.compile(
    r"\s+(?=(?:"
    r"O\s*cung|"
    r"Ổ\s*cứng|"
    r"Kết\s*nối\s*mạng|"
    r"Ket\s*noi\s*mang|"
    r"Bàn\s*phím,\s*chuột|"
    r"Ban\s*phim,\s*chuot|"
    r"Hệ\s*điều\s*hành|"
    r"He\s*dieu\s*hanh|"
    r"Bảo\s*hành|"
    r"Bao\s*hanh"
    r")\s*:)",
    re.IGNORECASE,
)
CAMERA_DISPLAY_PROTOCOL_HINTS = (
    "onvif",
    "smartddns",
    "ddns",
    "auto register",
    "rtsp",
    "rtp",
    "http",
    "https",
    "tcp/ip",
    "udp",
    "dns",
    "ftp",
    "smtp",
)


def strip_monitor_tv_noise_from_display_text(technical_spec_text: str) -> str:
    # Với monitor/tv, lọc bớt noise marketing và các dòng display phụ để UI dễ đọc.
    lines: list[str] = []
    for raw_line in (technical_spec_text or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line or "").strip()
        if not line:
            continue
        normalized = normalize_for_spec_match(line)

        if "loai tivi" in normalized:
            line = re.sub(
                r"^\s*-?\s*loai\s*tivi\s*:\s*(?:smart\s*tivi\s*)?",
                "",
                line,
                flags=re.IGNORECASE,
            ).strip(" -,:;.|")
            normalized = normalize_for_spec_match(line)

        if not line:
            continue

        if any(term in normalized for term in MONITOR_TV_NOISE_TERMS) and not any(
            term in normalized for term in MONITOR_TV_KEEP_TERMS
        ):
            continue

        lines.append(line)

    return "\n".join(lines).strip()


def _trim_monitor_display_value(field_key: str, value: str) -> str:
    # Một số field display có thể kéo theo đoạn mô tả thừa, nên cắt gọn lại.
    cleaned = str(value or "").strip()
    if not cleaned:
        return ""
    if field_key == "display_ports":
        trimmed = MONITOR_DISPLAY_PORT_VALUE_CUTOFF_PATTERN.sub("", cleaned).strip(" ,;.|")
        if trimmed:
            cleaned = trimmed
    return cleaned


def _should_keep_monitor_display_entry(entry: str, field_key: str) -> bool:
    # Với monitor, chỉ giữ các entry thật sự thuộc nhóm display/spec chính.
    normalized_entry = normalize_for_spec_match(entry)
    if not normalized_entry:
        return False
    if field_key in {"display_size", "display_resolution", "display_ports"}:
        return True
    return any(term in normalized_entry for term in MONITOR_DISPLAY_ALLOWED_TERMS)


def strip_trailing_procurement_unit(value: str) -> str:
    # Bỏ các hậu tố procurement/unit/case thường xuất hiện ở datasheet nguồn thô.
    if "\n" in (value or ""):
        return (value or "").strip()
    cleaned = strip_trailing_table_header_noise(value)
    if not cleaned:
        return ""
    stripped = TRAILING_PROCUREMENT_UNIT_PATTERN.sub("", cleaned).strip()
    if TRAILING_COUNT_MULTIPLIER_PATTERN.search(stripped):
        stripped = re.sub(r"\s*[x×]\s*\d+$", "", stripped, flags=re.IGNORECASE).strip()
    return stripped or cleaned


def _extract_display_technical_spec_value(entry: str, field_key: str) -> str:
    # Khi render ra UI, lấy phần value ngắn gọn thay vì giữ toàn bộ câu mô tả dài.
    _bullet_prefix, cleaned = _split_technical_spec_bullet_prefix(entry)
    if not cleaned:
        return ""

    colon_index = cleaned.find(":")
    if 0 < colon_index <= 80:
        value = cleaned[colon_index + 1 :].strip()
    else:
        value = cleaned

    for pattern in TECHNICAL_SPEC_DISPLAY_VALUE_PREFIX_PATTERNS.get(field_key, ()):
        stripped = re.sub(pattern, "", value, count=1, flags=re.IGNORECASE).strip()
        if stripped != value:
            value = stripped
            break

    if field_key == "ip_camera_input_channels":
        parsed_channel_count = _extract_ip_camera_input_channel_count(value)
        if not parsed_channel_count:
            parsed_channel_count = _extract_ip_camera_input_channel_count(cleaned)
        if parsed_channel_count:
            value = parsed_channel_count
    if field_key == "raid_support":
        parsed_raid_support = _extract_raid_support_value(value)
        if not parsed_raid_support:
            parsed_raid_support = _extract_raid_support_value(cleaned)
        if parsed_raid_support:
            value = parsed_raid_support.removeprefix("RAID ").strip()
    if field_key == "event_alarm":
        parsed_event_alarm = _extract_event_alarm_value(value)
        if not parsed_event_alarm:
            parsed_event_alarm = _extract_event_alarm_value(cleaned)
        if parsed_event_alarm:
            value = parsed_event_alarm
    if field_key not in {"resolution", "display_resolution"}:
        value = strip_trailing_procurement_unit(value)
    value = strip_trailing_table_header_noise(value)
    if field_key == "protection_rating":
        ratings = re.findall(r"\b(?:IP\s*\d{2}[A-Z]?|IK\s*\d{2})\b", value, re.IGNORECASE)
        if ratings:
            deduped_ratings: list[str] = []
            seen_ratings: set[str] = set()
            for rating in ratings:
                normalized_rating = normalize_for_spec_match(rating)
                if normalized_rating in seen_ratings:
                    continue
                seen_ratings.add(normalized_rating)
                deduped_ratings.append(re.sub(r"\s+", "", rating).upper())
            value = "; ".join(deduped_ratings)
    return value.strip(" -,:;.")


def _build_synthetic_display_entry(*, field_key: str, value: str, source_text: str, bullet_prefix: str = "") -> str:
    display_value = str(value or "").strip()
    if not display_value:
        return ""
    variants = TECHNICAL_SPEC_LABEL_VARIANTS.get(field_key, ("", "", ""))
    label = variants[0] if any(ord(char) > 127 for char in str(source_text or "")) else (variants[1] or variants[0])
    if not label:
        label = CANONICAL_TECHNICAL_SPEC_LABELS.get(field_key, "").strip()
    prefix = bullet_prefix or ""
    return f"{prefix}{label} {display_value}".strip()


def _build_direct_display_entry(*, label: str, value: str, bullet_prefix: str = "") -> str:
    display_label = str(label or "").strip()
    display_value = str(value or "").strip()
    if not display_label or not display_value:
        return ""
    prefix = bullet_prefix or ""
    return f"{prefix}{display_label} {display_value}".strip()


def _extract_camera_display_sensor_value(entry: str) -> str:
    compact = re.sub(r"\s+", " ", entry or "").strip()
    if not compact:
        return ""
    comparator = ""
    if re.search(r"(?:>=|≥)\s*\d+\s*/\s*\d+(?:[.,]\d+)?", compact):
        comparator = ">= "
    ratio_match = CAMERA_DISPLAY_SENSOR_RATIO_PATTERN.search(compact)
    ratio = ""
    if ratio_match:
        ratio = ratio_match.group(0).replace("”", '"').replace("″", '"').strip()
        if not any(token in ratio.lower() for token in ('"', "inch", "in")):
            ratio = f'{ratio}"'
        ratio = ratio.replace(" ", "")
    normalized = normalize_for_spec_match(compact)
    sensor_type = ""
    if "progressive scan cmos" in normalized or "ps cmos" in normalized:
        sensor_type = "Progressive Scan CMOS"
    elif "back illuminated cmos" in normalized:
        sensor_type = "Back Illuminated CMOS"
    elif "cmos" in normalized:
        sensor_type = "CMOS"
    elif "ccd" in normalized:
        sensor_type = "CCD"
    value = " ".join(part for part in (ratio, sensor_type) if part).strip()
    if comparator and value:
        return f"{comparator}{value}".strip()
    return value


def _extract_camera_display_resolution_value(entry: str) -> str:
    compact = re.sub(r"\s+", " ", entry or "").strip()
    if not compact:
        return ""
    megapixel_match = CAMERA_DISPLAY_MEGAPIXEL_PATTERN.search(compact)
    pixel_match = SPEC_RESOLUTION_PATTERN.search(compact)
    megapixel = ""
    if megapixel_match:
        megapixel = megapixel_match.group(0).upper().replace("MEGAPIXELS", "MP").replace("MEGAPIXEL", "MP")
        megapixel = re.sub(r"\s+", " ", megapixel).strip()
        megapixel = re.sub(r"(?P<number>\d)(?P<unit>MP)\b", r"\g<number> \g<unit>", megapixel)
    pixels = pixel_match.group(0).strip() if pixel_match else ""
    if megapixel and pixels:
        return f"{megapixel} ({pixels})"
    return megapixel or pixels


def _extract_camera_display_frame_rate_value(entry: str) -> str:
    match = CAMERA_DISPLAY_FPS_PATTERN.search(entry or "")
    if not match:
        return ""
    value = re.sub(r"\s+", " ", str(match.group("value") or "").strip())
    return f"{value} fps" if value else ""


def _extract_camera_display_lens_value(entry: str) -> str:
    compact = re.sub(r"\s+", " ", entry or "").strip()
    if not compact:
        return ""
    match = CAMERA_DISPLAY_LENS_PATTERN.search(compact)
    if not match:
        return ""
    value = re.sub(r"\s+", " ", match.group(0)).strip(" ,;.")
    normalized = normalize_for_spec_match(value)
    if "fixed lens" not in normalized and "fixed lens" in normalize_for_spec_match(compact):
        value = f"{value} Fixed Lens".strip()
    return value


def _extract_camera_display_ir_value(entry: str) -> str:
    compact = re.sub(r"\s+", " ", entry or "").strip()
    normalized = normalize_for_spec_match(compact)
    if not any(token in normalized for token in ("hong ngoai", "infrared", " ir ", "dai ir", "ir toi thieu")):
        return ""
    match = re.search(
        r"(?:dải\s*ir|dai\s*ir|hồng\s+ngoại|hong\s+ngoai|infrared|ir)[^0-9]{0,24}(?P<value>\d+(?:[.,]\d+)?)\s*(?:mtr|m)\b",
        compact,
        re.IGNORECASE,
    )
    if not match:
        match = CAMERA_DISPLAY_IR_DISTANCE_PATTERN.search(compact)
    if not match:
        return ""
    raw_value = match.groupdict().get("value") if hasattr(match, "groupdict") else None
    if not raw_value:
        raw_value = match.group(1) if match.groups() else match.group(0)
    return f"{re.sub(r',', '.', str(raw_value)).strip()} m"


def _extract_camera_display_alarm_io_value(entry: str) -> str:
    match = CAMERA_DISPLAY_ALARM_IO_PATTERN.search(entry or "")
    if not match:
        return ""
    return re.sub(r"\s+", " ", str(match.group("value") or "").strip(" ,;.:"))


def _extract_camera_display_audio_io_value(entry: str) -> str:
    match = CAMERA_DISPLAY_AUDIO_IO_PATTERN.search(entry or "")
    if not match:
        return ""
    return re.sub(r"\s+", " ", str(match.group("value") or "").strip(" ,;.:"))


def _extract_camera_display_protocols_value(entry: str) -> str:
    compact = strip_trailing_table_header_noise(re.sub(r"\s+", " ", entry or "").strip())
    if not compact:
        return ""
    normalized = normalize_for_spec_match(compact)
    if not any(term in normalized for term in CAMERA_DISPLAY_PROTOCOL_HINTS):
        return ""
    return compact.strip(" ,;.:")


def _split_computer_display_entry(cleaned: str) -> list[str]:
    compact = re.sub(r"\s+", " ", cleaned or "").strip()
    if not compact:
        return []
    parts = [part.strip() for part in COMPUTER_DISPLAY_INLINE_LABEL_SPLIT_PATTERN.split(compact) if part and part.strip()]
    return parts or [compact]


def _extract_computer_security_and_features_values(entry: str) -> tuple[str, str]:
    compact = strip_trailing_table_header_noise(re.sub(r"\s+", " ", entry or "").strip())
    if not compact or ":" not in compact:
        return "", ""
    body = compact.split(":", 1)[1].strip(" ,;.")
    if not body:
        return "", ""
    segments = [segment.strip(" ,;.") for segment in re.split(r"\s*,\s*", body) if segment and segment.strip()]
    if not segments:
        return "", ""

    security_segments: list[str] = []
    feature_segments: list[str] = []
    security_markers = ("bao mat", "tpm", "chassis intrusion", "intrusion")
    for index, segment in enumerate(segments):
        normalized_segment = normalize_for_spec_match(segment)
        if index == 0 or any(marker in normalized_segment for marker in security_markers):
            security_segments.append(segment)
        else:
            feature_segments.append(segment)
    return ", ".join(security_segments).strip(), ", ".join(feature_segments).strip()


def _expand_compound_technical_display_entries(
    entries: list[str],
    *,
    product_type: str | None = None,
) -> list[str]:
    expanded_entries: list[str] = []
    normalized_product_type = normalize_for_spec_match(product_type or "")

    for entry in entries:
        bullet_prefix, cleaned = _split_technical_spec_bullet_prefix(entry)
        normalized_entry = normalize_for_spec_match(cleaned)
        if not cleaned:
            continue

        if normalized_product_type == "computer":
            split_entries = _split_computer_display_entry(cleaned)
            if len(split_entries) > 1:
                expanded_entries.extend(
                    f"{bullet_prefix}{part}".strip() if bullet_prefix else part
                    for part in split_entries
                )
                continue

            if ":" not in cleaned and normalized_entry.startswith("nguon ") and "w" in normalized_entry:
                synthetic_entry = _build_direct_display_entry(
                    label="Nguồn:",
                    value=re.sub(r"^(?:nguồn|nguon)\s*", "", cleaned, count=1, flags=re.IGNORECASE).strip(" -,:;."),
                    bullet_prefix=bullet_prefix,
                )
                if synthetic_entry:
                    expanded_entries.append(synthetic_entry)
                    continue

            if normalized_entry.startswith("bao mat/ tinh nang khac:") or normalized_entry.startswith("bao mat / tinh nang khac:"):
                security_value, features_value = _extract_computer_security_and_features_values(cleaned)
                synthetic_items = [
                    _build_direct_display_entry(
                        label="Bảo mật:",
                        value=security_value,
                        bullet_prefix=bullet_prefix,
                    ),
                    _build_direct_display_entry(
                        label="Tính năng khác:",
                        value=features_value,
                        bullet_prefix=bullet_prefix,
                    ),
                ]
                synthetic_items = [item for item in synthetic_items if item]
                if synthetic_items:
                    expanded_entries.extend(synthetic_items)
                    continue

            if ":" not in cleaned and any(token in normalized_entry for token in ("tpm", "chassis intrusion")):
                synthetic_entry = _build_direct_display_entry(
                    label="Bảo mật:",
                    value=cleaned,
                    bullet_prefix=bullet_prefix,
                )
                if synthetic_entry:
                    expanded_entries.append(synthetic_entry)
                    continue

            if ":" not in cleaned and normalized_entry.startswith("cong nghe phat hien"):
                synthetic_entry = _build_direct_display_entry(
                    label="Tính năng khác:",
                    value=cleaned,
                    bullet_prefix=bullet_prefix,
                )
                if synthetic_entry:
                    expanded_entries.append(synthetic_entry)
                    continue

        camera_sensor_like = (
            normalized_product_type == "camera"
            or "cam bien" in normalized_entry
            or "image sensor" in normalized_entry
            or "cmos" in normalized_entry
        )
        if camera_sensor_like and (
            CAMERA_DISPLAY_SENSOR_RATIO_PATTERN.search(cleaned)
            or CAMERA_DISPLAY_MEGAPIXEL_PATTERN.search(cleaned)
            or CAMERA_DISPLAY_FPS_PATTERN.search(cleaned)
        ):
            synthetic_items = [
                _build_synthetic_display_entry(
                    field_key="image_sensor",
                    value=_extract_camera_display_sensor_value(cleaned),
                    source_text=cleaned,
                    bullet_prefix=bullet_prefix,
                ),
                _build_synthetic_display_entry(
                    field_key="resolution",
                    value=_extract_camera_display_resolution_value(cleaned),
                    source_text=cleaned,
                    bullet_prefix=bullet_prefix,
                ),
                _build_synthetic_display_entry(
                    field_key="frame_rate",
                    value=_extract_camera_display_frame_rate_value(cleaned),
                    source_text=cleaned,
                    bullet_prefix=bullet_prefix,
                ),
            ]
            synthetic_items = [item for item in synthetic_items if item]
            if synthetic_items:
                expanded_entries.extend(synthetic_items)
                continue

        if (
            normalized_product_type == "camera"
            or "fixed lens" in normalized_entry
            or "tieu cu" in normalized_entry
            or "ong kinh" in normalized_entry
        ) and ("hong ngoai" in normalized_entry or "dai ir" in normalized_entry or "infrared" in normalized_entry or " ir " in normalized_entry):
            synthetic_items = [
                _build_synthetic_display_entry(
                    field_key="lens_fov",
                    value=_extract_camera_display_lens_value(cleaned),
                    source_text=cleaned,
                    bullet_prefix=bullet_prefix,
                ),
                _build_synthetic_display_entry(
                    field_key="ir_range",
                    value=_extract_camera_display_ir_value(cleaned),
                    source_text=cleaned,
                    bullet_prefix=bullet_prefix,
                ),
            ]
            synthetic_items = [item for item in synthetic_items if item]
            if synthetic_items:
                expanded_entries.extend(synthetic_items)
                continue

        if normalized_product_type == "camera" and ":" not in cleaned:
            if any(term in normalized_entry for term in ("mm", "ong kinh", "lens")) and not any(term in normalized_entry for term in ("ir ", "hong ngoai")):
                expanded_entries.append(_build_synthetic_display_entry(
                    field_key="lens_fov",
                    value=cleaned,
                    source_text=cleaned,
                    bullet_prefix=bullet_prefix,
                ))
                continue
            if any(term in normalized_entry for term in ("hong ngoai", "ir ", "tam xa")) and not any(term in normalized_entry for term in ("mm", "ong kinh", "lens")):
                expanded_entries.append(_build_synthetic_display_entry(
                    field_key="ir_range",
                    value=cleaned,
                    source_text=cleaned,
                    bullet_prefix=bullet_prefix,
                ))
                continue

        if normalized_product_type == "camera" and (
            "alarm i/o" in normalized_entry or "audio i/o" in normalized_entry
        ):
            synthetic_items = [
                _build_direct_display_entry(
                    label="Alarm I/O:",
                    value=_extract_camera_display_alarm_io_value(cleaned),
                    bullet_prefix=bullet_prefix,
                ),
                _build_direct_display_entry(
                    label="Audio I/O:",
                    value=_extract_camera_display_audio_io_value(cleaned),
                    bullet_prefix=bullet_prefix,
                ),
            ]
            synthetic_items = [item for item in synthetic_items if item]
            if synthetic_items:
                expanded_entries.extend(synthetic_items)
                continue

        if normalized_product_type == "camera" and any(term in normalized_entry for term in ("wdr", "3d nr", "hlc", "blc")):
            synthetic_entry = _build_direct_display_entry(
                label="Chống ngược sáng:",
                value=_extract_display_technical_spec_value(cleaned, "wdr"),
                bullet_prefix=bullet_prefix,
            )
            if synthetic_entry:
                expanded_entries.append(synthetic_entry)
                continue

        if normalized_product_type == "camera" and any(term in normalized_entry for term in CAMERA_DISPLAY_PROTOCOL_HINTS):
            synthetic_entry = _build_direct_display_entry(
                label="Giao thức:",
                value=_extract_camera_display_protocols_value(cleaned),
                bullet_prefix=bullet_prefix,
            )
            if synthetic_entry:
                expanded_entries.append(synthetic_entry)
                continue

        if normalized_product_type == "camera" and any(term in normalized_entry for term in ("bao hanh", "warranty")):
            synthetic_entry = _build_direct_display_entry(
                label="Bảo hành:",
                value=_extract_display_technical_spec_value(cleaned, "warranty"),
                bullet_prefix=bullet_prefix,
            )
            if synthetic_entry:
                expanded_entries.append(synthetic_entry)
                continue

        if normalized_product_type == "camera" and any(term in normalized_entry for term in ("chuan nen", "compression", "h.265", "h.264")):
            # Fix mislabeled focal length: "Độ dài tiêu cự: H.264"
            target_value = _extract_display_technical_spec_value(cleaned, "video_compression")
            expanded_entries.append(_build_synthetic_display_entry(
                field_key="video_compression",
                value=target_value,
                source_text=cleaned,
                bullet_prefix=bullet_prefix,
            ))
            if ":" in cleaned and any(term in normalized_entry for term in ("tieu cu", "lens", "focal")):
                # Nếu có cả hai, không continue để còn xử lý phần lens phía dưới
                pass
            else:
                continue

        if normalized_product_type == "camera" and any(term in normalized_entry for term in ("ip67", "ip66", "protection", "bao ve", "chong nuoc")):
            expanded_entries.append(_build_synthetic_display_entry(
                field_key="protection_rating",
                value=_extract_display_technical_spec_value(cleaned, "protection_rating"),
                source_text=cleaned,
                bullet_prefix=bullet_prefix,
            ))
            # Không continue để tránh mất các spec khác cùng dòng
            if ":" not in cleaned:
                continue

        if normalized_product_type == "camera" and any(term in normalized_entry for term in ("analytics", "smart", "intelligent", "phan tich", "phat hien")):
            expanded_entries.append(_build_synthetic_display_entry(
                field_key="analytics",
                value=_extract_display_technical_spec_value(cleaned, "analytics"),
                source_text=cleaned,
                bullet_prefix=bullet_prefix,
            ))
            if ":" not in cleaned:
                continue

        if normalized_product_type == "camera" and "mic" in normalized_entry:
            expanded_entries.append(_build_direct_display_entry(
                label="Tích hợp MIC:",
                value="Có",
                bullet_prefix=bullet_prefix,
            ))
            if ":" not in cleaned:
                continue

        if normalized_entry.startswith("alarm event"):
            colon_index = cleaned.find(":")
            body = cleaned[colon_index + 1 :].strip() if 0 < colon_index <= 80 else cleaned
            synthetic_entry = _build_synthetic_display_entry(
                field_key="analytics",
                value=body,
                source_text=cleaned,
                bullet_prefix=bullet_prefix,
            )
            if synthetic_entry:
                expanded_entries.append(synthetic_entry)
                continue

        expanded_entries.append(entry)

    return expanded_entries


def _group_analytics_entries(entries: list[str]) -> list[str]:
    # Gom nhóm các tính năng phân tích (AI/Smart) vào một dòng duy nhất cho gọn UI.
    analytics_values: list[str] = []
    other_entries: list[str] = []
    seen_analytics: set[str] = set()

    for entry in entries:
        cleaned = re.sub(r"\s+", " ", entry or "").strip()
        if not cleaned:
            continue
        
        normalized = normalize_for_spec_match(cleaned)
        field_key = _identify_technical_spec_field(cleaned)
        
        if field_key == "analytics" or any(term in normalized for term in (
            "phan tich video", "smd plus", "bao ve vanh dai", "hang rao ao", "tripwire", "intrusion",
            "phan tich khuon mat", "nhan dien khuon mat", "phat hien con nguoi", "phat hien phuong tien"
        )):
            value = _extract_display_technical_spec_value(cleaned, "analytics")
            if not value or value.lower() in ("co", "yes", "support", "ho tro"):
                # Nếu chỉ là label rỗng hoặc "có", thử lấy chính label làm giá trị nếu nó cụ thể
                if "phan tich" not in normalized and "analytics" not in normalized:
                    value = cleaned.lstrip("-+*• ").strip(": ")
                else:
                    continue
            
            norm_val = normalize_for_spec_match(value)
            if norm_val and norm_val not in seen_analytics:
                seen_analytics.add(norm_val)
                analytics_values.append(value)
            continue
        
        other_entries.append(entry)

    if not analytics_values:
        return entries
    
    # Tạo entry tổng hợp
    joined_analytics = ", ".join(analytics_values)
    synthetic_analytics = f"Tính năng phân tích: {joined_analytics}"
    
    # Chèn vào vị trí đầu tiên hoặc giữ nguyên thứ tự? 
    # Thường thì cho lên gần đầu hoặc giữ chỗ cũ. Ở đây ta cho lên đầu danh sách trả về.
    return [synthetic_analytics] + other_entries


def _merge_display_connector_entries(entries: list[str], *, product_type: str | None = None) -> list[str]:
    # Gộp các fragment cổng kết nối bị tách bởi layout PDF/bullet giả.
    is_monitor = normalize_for_spec_match(product_type or "") == "monitor"
    if not is_monitor and not any(
        "man hinh" in normalize_for_spec_match(entry)
        and any(term in normalize_for_spec_match(entry) for term in DISPLAY_CONNECTOR_CONTEXT_TERMS)
        for entry in entries
    ):
        return entries

    output: list[str] = []
    active_side: str | None = None
    active_values: list[str] = []
    in_connector_context = False

    def _flush_active() -> None:
        nonlocal active_side, active_values
        if active_side is None:
            return
        value = _join_display_connector_values(active_values)
        if value:
            output.append(f"Cổng kết nối {active_side} màn hình: {value}")
        active_side = None
        active_values = []

    expanded_entries: list[str] = []
    for entry in entries:
        cleaned = re.sub(r"\s+", " ", entry or "").strip()
        if not cleaned:
            continue
        
        # Nếu một dòng chứa cả phía sau và phía trước, ta chủ động tách chúng ra
        rear_match = re.search(r"\b(?:phía\s+sau|phia\s+sau|mặt\s+sau|mat\s+sau)\b", cleaned, re.IGNORECASE)
        front_match = re.search(r"\b(?:phía\s+trước|phia\s+truoc|mặt\s+trước|mat\s+truoc)\b", cleaned, re.IGNORECASE)
        
        if rear_match and front_match:
            first_idx = min(rear_match.start(), front_match.start())
            second_idx = max(rear_match.start(), front_match.start())
            if first_idx > 0:
                expanded_entries.append(cleaned[:first_idx].strip())
            expanded_entries.append(cleaned[first_idx:second_idx].strip())
            expanded_entries.append(cleaned[second_idx:].strip())
        else:
            expanded_entries.append(cleaned)

    for entry in expanded_entries:
        cleaned = entry.strip()
        if not cleaned:
            continue

        normalized = normalize_for_spec_match(cleaned)
        side = _extract_display_connector_side(normalized)
        is_context_heading = _is_display_connector_context_heading(cleaned)

        if side is not None and (in_connector_context or _has_display_connector_token(cleaned)):
            _flush_active()
            active_side = side
            active_values = []
            side_value = _extract_display_connector_side_value(cleaned)
            if _is_useful_display_connector_value(side_value):
                active_values.append(_normalize_display_connector_value(side_value))
            in_connector_context = True
            continue

        if active_side is not None and _looks_like_display_connector_continuation(cleaned):
            continuation_value = _extract_display_connector_side_value(cleaned)
            active_values.append(_normalize_display_connector_value(continuation_value or cleaned))
            continue

        if is_context_heading:
            _flush_active()
            in_connector_context = True
            continue

        _flush_active()
        in_connector_context = False
        output.append(entry)

    _flush_active()
    return output


def _extract_display_connector_side(normalized_entry: str) -> str | None:
    if any(term in normalized_entry for term in DISPLAY_CONNECTOR_REAR_TERMS):
        return "phía sau"
    if any(term in normalized_entry for term in DISPLAY_CONNECTOR_FRONT_TERMS):
        return "phía trước"
    return None


def _is_display_connector_context_heading(entry: str) -> bool:
    normalized = normalize_for_spec_match(entry)
    if not normalized:
        return False
    if normalized in {
        "cong", "ket noi", "ket noi cua", "man hinh cong", "man hinh: cong",
        "ket noi cua man hinh", "ket noi cua man hinh: cong", "cong ket noi cua"
    }:
        return True
    if not any(term in normalized for term in DISPLAY_CONNECTOR_CONTEXT_TERMS):
        return False
    if _extract_display_connector_side(normalized) is not None:
        return False
    without_context = normalized
    for term in DISPLAY_CONNECTOR_CONTEXT_TERMS:
        without_context = without_context.replace(term, " ")
    without_context = re.sub(r"\b(?:cua|man hinh|display|monitor)\b", " ", without_context)
    without_context = re.sub(r"\s+", " ", without_context).strip()
    return not _has_display_connector_token(without_context)


def _has_display_connector_token(value: str) -> bool:
    normalized = normalize_for_spec_match(value)
    return any(term in normalized for term in DISPLAY_CONNECTOR_VALUE_TERMS)


def _looks_like_display_connector_continuation(entry: str) -> bool:
    if not _has_display_connector_token(entry):
        return False
    label, _value = _split_display_connector_label(entry)
    if not label:
        return True
    normalized_label = normalize_for_spec_match(label)
    if normalized_label in {"man hinh", "display", "monitor"}:
        return True
    if _extract_display_connector_side(normalized_label) is not None:
        return False
    return any(term in normalized_label for term in DISPLAY_CONNECTOR_CONTEXT_TERMS)


def _split_display_connector_label(entry: str) -> tuple[str, str]:
    cleaned = re.sub(r"\s+", " ", entry or "").strip()
    colon_index = cleaned.find(":")
    if 0 < colon_index <= 80:
        return cleaned[:colon_index].strip(), cleaned[colon_index + 1 :].strip()
    return "", cleaned


def _extract_display_connector_side_value(entry: str) -> str:
    # Bóc phần giá trị thật, loại bỏ các label thừa lặp lại do layout.
    label, value = _split_display_connector_label(entry)
    cleaned = re.sub(r"\s+", " ", value or entry or "").strip()
    
    # Xử lý các tiền tố lặp lại (ví dụ "màn hình: HDMI" -> "HDMI")
    if ":" in cleaned:
        potential_label, potential_value = _split_display_connector_label(cleaned)
        if potential_label and potential_value:
            cleaned = potential_value

    # Cắt bỏ phần bắt đầu của "phía" tiếp theo nếu có (do gộp dòng lỗi)
    next_side_match = re.search(
        r"\b(?:phía\s+sau|phia\s+sau|mặt\s+sau|mat\s+sau|phía\s+trước|phia\s+truoc|mặt\s+trước|mat\s+truoc|cổng|cong)\b",
        cleaned,
        re.IGNORECASE,
    )
    # Chỉ cắt nếu nó KHÔNG phải ở ngay đầu chuỗi (vì đó là label ta đã nhận diện)
    if next_side_match and next_side_match.start() > 5:
        cleaned = cleaned[: next_side_match.start()].strip()

    cleaned = re.sub(
        r"\b(?:cổng\s+kết\s+nối|cong\s+ket\s+noi|kết\s+nối|ket\s+noi)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b(?:phía\s+sau|phia\s+sau|mặt\s+sau|mat\s+sau|phía\s+trước|phia\s+truoc|mặt\s+trước|mat\s+truoc|màn\s+hình|man\s+hinh|của)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -,:;.")
    normalized = normalize_for_spec_match(cleaned)
    if normalized in {
        "phia sau",
        "mat sau",
        "phia truoc",
        "mat truoc",
        "ket noi phia sau",
        "ket noi mat sau",
        "ket noi phia truoc",
        "ket noi mat truoc",
    }:
        return ""
    return cleaned


def _is_useful_display_connector_value(value: str) -> bool:
    normalized = normalize_for_spec_match(value)
    if not normalized:
        return False
    return normalized not in {"cong ket noi", "ket noi", "man hinh"}


def _normalize_display_connector_value(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", value or "").strip(" -,:;.")
    cleaned = re.sub(
        r"\b(RJ-?45|HDMI|VGA|LAN|USB|DisplayPort)\s*[x×]\s*(\d+)\b",
        lambda match: f"{match.group(1).replace('-', '').upper()} x {match.group(2)}",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.strip(" -,:;.")


def _join_display_connector_values(values: list[str]) -> str:
    cleaned_values: list[str] = []
    seen_values: set[str] = set()
    for value in values:
        cleaned = _normalize_display_connector_value(value)
        normalized = normalize_for_spec_match(cleaned)
        if not normalized or normalized in seen_values:
            continue
        seen_values.add(normalized)
        cleaned_values.append(cleaned)
    if not cleaned_values:
        return ""
    if len(cleaned_values) >= 2 and normalize_for_spec_match(cleaned_values[0]) == "touch":
        return f"{cleaned_values[0]} {', '.join(cleaned_values[1:])}".strip()
    return ", ".join(cleaned_values)


def format_technical_spec_text_for_display(
    technical_spec_text: str,
    *,
    product_type: str | None = None,
) -> str:
    # Format lại technical_spec để hiển thị: gộp, lọc noise, giữ field quan trọng.
    normalized_product_type = normalize_for_spec_match(product_type or "")
    is_monitor = normalized_product_type == "monitor"
    if is_monitor:
        technical_spec_text = strip_monitor_tv_noise_from_display_text(technical_spec_text)
    entries = split_technical_spec_entries(technical_spec_text)
    entries = _group_analytics_entries(entries)
    entries = _merge_display_connector_entries(entries, product_type=product_type)
    entries = _expand_compound_technical_display_entries(entries, product_type=product_type)
    if not entries:
        return (technical_spec_text or "").strip()

    grouped_entries: dict[str, list[str]] = {}
    entry_order: list[str] = []
    seen_entries: set[str] = set()
    seen_fields: set[str] = set()
    
    for entry in entries:
        cleaned_entry = (entry or "").strip()
        if not cleaned_entry:
            continue

        bullet_prefix, content = _split_technical_spec_bullet_prefix(cleaned_entry)
        field_key = _identify_technical_spec_field(cleaned_entry)
        
        if not field_key:
            display_value = strip_trailing_procurement_unit(content or cleaned_entry)
            display_entry = f"{bullet_prefix}{display_value}".strip() if bullet_prefix else display_value
            normalized_entry = normalize_for_spec_match(display_entry)
            if not normalized_entry or normalized_entry in seen_entries:
                continue
            seen_entries.add(normalized_entry)
            
            # For unlabeled entries, use the whole thing as label to keep them separate
            label = display_entry
            if label not in grouped_entries:
                grouped_entries[label] = []
                entry_order.append(label)
        else:
            display_label = _format_technical_spec_label(cleaned_entry) or cleaned_entry
            if not display_label.endswith(":"):
                display_label = f"{display_label}:"
            
            display_value = _extract_display_technical_spec_value(cleaned_entry, field_key)
            if is_monitor:
                display_value = _trim_monitor_display_value(field_key, display_value)
            
            if not display_value:
                continue
                
            display_entry = f"{display_label} {display_value}".strip()
            if is_monitor and not _should_keep_monitor_display_entry(display_entry, field_key):
                continue

            normalized_entry = normalize_for_spec_match(display_entry)
            if not normalized_entry or normalized_entry in seen_entries:
                continue
            seen_entries.add(normalized_entry)
            seen_fields.add(field_key)

            if display_label not in grouped_entries:
                grouped_entries[display_label] = []
                entry_order.append(display_label)
            
            if display_value not in grouped_entries[display_label]:
                grouped_entries[display_label].append(display_value)

    formatted_entries: list[str] = []
    for label in entry_order:
        values = grouped_entries[label]
        if not values:
            formatted_entries.append(label)
        else:
            # Group multiple values with comma
            joined_values = ", ".join(values)
            if label.endswith(":"):
                formatted_entries.append(f"{label} {joined_values}")
            else:
                formatted_entries.append(joined_values)

    if normalized_product_type == "video recorder" and "ip_camera_input_channels" not in seen_fields:
        parsed_channel_count = _extract_ip_camera_input_channel_count((technical_spec_text or "").splitlines()[0])
        if not parsed_channel_count:
            parsed_channel_count = _extract_ip_camera_input_channel_count(technical_spec_text)
        if parsed_channel_count:
            synthetic_entry = f"- Đầu vào video IP: {parsed_channel_count}"
            normalized_synthetic_entry = normalize_for_spec_match(synthetic_entry)
            if normalized_synthetic_entry and normalized_synthetic_entry not in seen_entries:
                formatted_entries.append(synthetic_entry)

    formatted_text = "\n".join(formatted_entries) if formatted_entries else (technical_spec_text or "").strip()
    return TechnicalSpecExtractor._fix_duplicate_leading_chars(formatted_text)


def _parse_content_label(chunk: str) -> tuple[str | None, str]:
    # Tách các chunk có prefix dạng `label: body` để phân loại metadata/spec.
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
    # Định dạng lại chunk theo label; label metadata thì thường chỉ giữ body.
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
    # Match term theo biên từ để tránh dính substring giả.
    normalized_term = normalize_for_spec_match(term)
    if not normalized_term:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(normalized_term)}(?![a-z0-9])", normalized_text) is not None


def _extract_output_chunk_label(chunk: str) -> str:
    # Bóc label từ chunk đã format để biết nó thuộc field nào.
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    colon_index = cleaned.find(":")
    if 0 < colon_index <= 80:
        return normalize_for_spec_match(cleaned[:colon_index])
    return ""


def _field_match_chunk_limit(field_key: str) -> int:
    # Mỗi field có giới hạn chunk khác nhau để output không bị loãng quá mức.
    return {
        "cpu": 7,
        "memory": 4,
        "hard_disks": 5,
        "storage_capacity": 2,
        "drive_size": 1,
        "spindle_speed": 1,
        "mtbf": 1,
        "power_on_hours": 1,
        "bytes_per_sector": 1,
        "nonrecoverable_read_errors": 1,
        "sustained_transfer_rate": 1,
        "average_latency": 1,
        "cache": 1,
        "interface": 2,
        "usage": 2,
        "storage_features": 3,
        "raid_support": 1,
        "event_alarm": 2,
        "graphic_card": 2,
        "window": 2,
        "power": 2,
        "form_factor": 2,
        "warranty": 2,
        "resolution": 1,
        "image_sensor": 1,
        "min_illumination": 1,
        "lens_fov": 2,
        "ir_range": 1,
        "frame_rate": 4,
        "ip_camera_input_channels": 1,
        "video_compression": 3,
        "wdr": 1,
        "audio_function": 1,
        "protocols": 2,
        "security": 1,
        "analytics": 2,
        "sdk_api": 2,
        "browser_support": 2,
        "protection_rating": 3,
        "display_size": 2,
        "display_resolution": 2,
        "display_ports": 4,
        "switch_ports": 3,
        "poe_standard": 2,
        "switching_capacity": 1,
        "forwarding_rate": 1,
        "mac_table": 1,
        "switch_features": 6,
        "network_connector": 3,
    }.get(field_key, 2)


def _compact_chunk_for_display(field_key: str, chunk: str) -> str:
    # Rút gọn chunk theo field để output hiển thị ngắn, đúng trọng tâm hơn.
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    cleaned = LEADING_SYMBOL_BULLETS_PATTERN.sub("", cleaned).strip()
    if not cleaned:
        return ""
    if field_key == "ip_camera_input_channels":
        parsed_channel_count = _extract_ip_camera_input_channel_count(cleaned)
        if parsed_channel_count:
            return parsed_channel_count
    if field_key == "raid_support":
        parsed_raid_support = _extract_raid_support_value(cleaned)
        if parsed_raid_support:
            return parsed_raid_support
    if field_key == "event_alarm":
        parsed_event_alarm = _extract_event_alarm_value(cleaned)
        if parsed_event_alarm:
            return parsed_event_alarm
    if ":" not in cleaned:
        return cleaned

    label, body = cleaned.split(":", 1)
    body = body.strip()
    body = LEADING_SYMBOL_BULLETS_PATTERN.sub("", body).strip()
    if not body:
        return ""

    normalized_label = normalize_for_spec_match(label)
    normalized_body = normalize_for_spec_match(body)
    custom_compactors = {
        normalize_for_spec_match("processor boost frequency"): lambda value: f"{value} boost",
        normalize_for_spec_match("processor cores"): lambda value: f"{value} cores",
        normalize_for_spec_match("processor threads"): lambda value: f"{value} threads",
        normalize_for_spec_match("processor cache"): lambda value: f"{value} cache",
        normalize_for_spec_match("number of hdds installed"): lambda value: f"{value} HDDs",
        normalize_for_spec_match("max. resolution"): lambda value: f"Max. Resolution {value}",
        normalize_for_spec_match("maximum resolution"): lambda value: f"Max. Resolution {value}",
        normalize_for_spec_match("optical sensor size"): lambda value: f"Optical sensor size: {value}",
        normalize_for_spec_match("video compression formats"): lambda value: f"Video compression formats {value}",
        normalize_for_spec_match("built-in microphone"): lambda value: f"Built-in microphone: {value}",
        normalize_for_spec_match("hdmi ports quantity"): lambda value: f"HDMI {value}",
        normalize_for_spec_match("displayports quantity"): lambda value: f"DisplayPort {value}",
        normalize_for_spec_match("vga (d-sub) ports quantity"): lambda value: f"VGA {value}",
        normalize_for_spec_match("number of usb type-b upstream ports quantity"): lambda value: f"USB Type-B upstream {value}",
        normalize_for_spec_match("usb type-a downstream ports quantity"): lambda value: f"USB Type-A downstream {value}",
    }
    compact = custom_compactors.get(normalized_label)
    if compact is not None:
        return compact(body)
    if field_key == "ir_range":
        unit_prefixed_distance = re.fullmatch(r"m\s*:\s*(\d+(?:\.\d+)?)", normalized_body)
        if unit_prefixed_distance:
            return f"{unit_prefixed_distance.group(1)} m"
        if normalized_label in {normalize_for_spec_match("ir range m"), normalize_for_spec_match("ir_range_m")}:
            numeric_distance = re.fullmatch(r"\d+(?:\.\d+)?", normalized_body)
            if numeric_distance:
                return f"{numeric_distance.group(0)} m"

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
    if field_key == "wdr" and normalize_for_spec_match(body) == "yes":
        return label.strip()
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
        "storage_capacity",
        "drive_size",
        "spindle_speed",
        "mtbf",
        "power_on_hours",
        "bytes_per_sector",
        "nonrecoverable_read_errors",
        "sustained_transfer_rate",
        "average_latency",
        "cache",
        "interface",
        "usage",
        "storage_features",
        "raid_support",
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
        "protocols",
        "security",
        "analytics",
        "event_alarm",
        "sdk_api",
        "browser_support",
        "protection_rating",
        "display_size",
        "display_resolution",
        "switch_ports",
        "poe_standard",
        "switching_capacity",
        "forwarding_rate",
        "mac_table",
        "switch_features",
        "network_connector",
    }:
        return body

    return cleaned


def _compact_match_for_display(field_key: str, match: str) -> str:
    # Nén lại toàn bộ match nhiều dòng thành chuỗi ngắn gọn, không lặp.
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
    # Thứ tự càng nhỏ thì chunk càng khớp với hint field chính.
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
    # Kiểm tra chunk có thật sự thuộc field_key đang xét hay chỉ là noise gần giống.
    preferred_terms = TECHNICAL_SPEC_FIELD_HINTS.get(field_key, ())
    if not preferred_terms:
        return False
    if field_key == "graphic_card":
        return _looks_like_graphics_card_chunk(chunk)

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
    # Dọn chunk được chọn cuối cùng: bỏ noise, cắt phần lạc field và giữ câu liên quan.
    cleaned = _strip_icecat_json_shell_tail(chunk)
    cleaned = re.sub(r"\s+", " ", cleaned or "").strip()
    cleaned = _sanitize_inline_json_value_noise(cleaned).strip().rstrip(" .")
    if field_key == "video_compression":
        cleaned = re.sub(r"^Video Compression\s*;\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = _strip_video_compression_bitrate_noise(cleaned).strip().rstrip(" .")
        if normalize_for_spec_match(cleaned) in {"video compression", "video compression formats"}:
            return ""
        if re.match(r"^Video Compression(?::)?\s+Main stream:", cleaned, re.IGNORECASE) and not cleaned.endswith(","):
            cleaned = f"{cleaned},"
    if not cleaned:
        return ""
    normalized_cleaned = normalize_for_spec_match(cleaned)
    chunk_label = _extract_output_chunk_label(cleaned)
    normalized_body = normalize_for_spec_match(_extract_chunk_body(cleaned))
    if any(token in normalized_cleaned for token in ("googletagmanager", "ns html", "iframe src")) or _looks_like_icecat_json_shell_line(cleaned):
        return ""
    if field_key == "ip_camera_input_channels":
        if chunk_label in AUDIO_FUNCTION_FALSE_POSITIVE_LABELS:
            return ""
        parsed_channel_count = _extract_ip_camera_input_channel_count(cleaned)
        if parsed_channel_count:
            return f"IP video input: {parsed_channel_count}"
        return ""
    if field_key == "raid_support":
        parsed_raid_support = _extract_raid_support_value(cleaned)
        if parsed_raid_support:
            return f"RAID: {parsed_raid_support.removeprefix('RAID ').strip()}"
        return ""
    if field_key == "event_alarm":
        if chunk_label in EVENT_ALARM_FALSE_POSITIVE_LABELS:
            return ""
        parsed_event_alarm = _extract_event_alarm_value(cleaned)
        if parsed_event_alarm:
            return f"Abnormal alarm: {parsed_event_alarm}"
        return ""
    if field_key == "protection_rating":
        protection_tokens = _extract_protection_rating_tokens(cleaned)
        if protection_tokens:
            return "; ".join(protection_tokens)
    if field_key == "graphic_card" and not _looks_like_graphics_card_chunk(cleaned):
        return ""
    if field_key == "resolution" and (
        "supported graphics resolutions" in normalized_cleaned
        or "listed resolutions" in normalized_cleaned
        or "high quality imaging" in normalized_cleaned
    ):
        return ""
    if field_key == "image_sensor" and (
        "image sensor number" in normalized_cleaned
        or chunk_label in IMAGE_SENSOR_FALSE_POSITIVE_LABELS
        or normalized_body.startswith("number:")
    ):
        return ""
    if field_key == "audio_function":
        if chunk_label in AUDIO_FUNCTION_FALSE_POSITIVE_LABELS:
            return ""
        if re.fullmatch(r"\d+(?:\.\d+)?\s*channels?", normalized_body):
            return ""
    if field_key == "ir_range":
        if chunk_label in IR_RANGE_FALSE_POSITIVE_LABELS:
            return ""
        if normalized_body in {"yes", "no", "true", "false"}:
            return ""
        unit_prefixed_distance = re.fullmatch(r"m\s*:\s*(\d+(?:\.\d+)?)", normalized_body)
        if unit_prefixed_distance:
            return f"IR Range: {unit_prefixed_distance.group(1)} m"
        if chunk_label in {normalize_for_spec_match("ir range m"), normalize_for_spec_match("ir_range_m")}:
            numeric_distance = re.fullmatch(r"\d+(?:\.\d+)?", normalized_body)
            if numeric_distance:
                return f"IR Range: {numeric_distance.group(0)} m"
    if (
        field_key == "video_compression"
        and (
            chunk_label in VIDEO_COMPRESSION_FALSE_POSITIVE_LABELS
            or
            _is_codec_bitrate_segment(cleaned)
            or
            "publication date" in normalized_cleaned
            or "prints or copies of information" in normalized_cleaned
            or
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
    # Suy ra field_key chuẩn từ label thô trong technical spec.
    _, raw_label = _extract_raw_technical_spec_label(entry)
    label = normalize_for_spec_match(raw_label)
    normalized_entry = normalize_for_spec_match(re.sub(r"\s+", " ", entry or "").strip())
    if not label:
        # Fallback: nhận diện theo từ khóa trong toàn bộ dòng cho các trường quan trọng của Camera/NVR
        if any(term in normalized_entry for term in (
            "analytics", "phan tich video", "smd plus", "anpr", "heat map", "stereo analysis", 
            "phan tich khuon mat", "intrusion", "tripwire", "face detection", "bao ve vanh dai", 
            "mat do phuong tien", "hang rao ao", "phat hien con nguoi", "phat hien phuong tien",
            "dam dong", "dem nguoi", "biens o xe", "ai boi camera", "ai boi dau ghi",
            "phat hien khuon mat", "nhan dien khuon mat"
        )):
            return "analytics"
        if any(term in normalized_entry for term in ("h.265", "h.264", "chuan nen", "compression")):
            return "video_compression"
        if any(term in normalized_entry for term in ("ip67", "ip66", "chong nuoc", "protection")):
            return "protection_rating"
        if any(term in normalized_entry for term in ("tam nhin", "hong ngoai", "ir/warm", "warm light", "night vision")):
            return "ir_range"
        return ""
    label_core = label.rstrip(":").strip()
    if label_core.startswith(("bo mach chu", "motherboard", "mainboard")):
        return ""
    if "tan so lam viec" in label_core or label_core == "operating frequency":
        return "operating_frequency"
    if "pham vi phat hien" in label_core or label_core == "detection range":
        return "detection_range"
    if "goc phat hien" in label_core or label_core == "detection angle":
        return "detection_angle"
    if "man hinh cam ung" in label_core or label_core == "touchscreen":
        return "touchscreen"
    if "dung luong o cung" in label_core or (
        label_core in {"dung luong", "capacity"} and any(term in normalized_entry for term in ("hdd", "o cung", "storage"))
    ):
        return "storage_capacity"
    if label_core in {"kich thuoc", "kich co", "size"}:
        if re.search(r'\b(?:2\.5|3\.5)\s*(?:inch|in|")\b', normalized_entry):
            return "drive_size"
        return "display_size"
    if "toc do quay" in label_core or "spindle speed" in label_core or "rotation speed" in label_core:
        return "spindle_speed"
    if "thoi gian trung binh giua cac lan hong hoc" in label_core or "mtbf" in label_core or "mttf" in label_core:
        return "mtbf"
    if "gio bat nguon moi nam" in label_core or "power-on hours per year" in label_core or "power on hours per year" in label_core:
        return "power_on_hours"
    if "bytes per sector" in label_core or "sector size" in label_core:
        return "bytes_per_sector"
    if "non-recoverable read errors per bits read" in label_core or "nonrecoverable read errors per bits read" in label_core:
        return "nonrecoverable_read_errors"
    if "toc do truyen lien tuc" in label_core or "sustained transfer rate" in label_core:
        return "sustained_transfer_rate"
    if "do tre trung binh" in label_core or "average latency" in label_core or label_core == "latency":
        return "average_latency"
    if "bo nho cache" in label_core or label_core == "cache":
        return "cache"
    if "chuan giao tiep" in label_core or (
        label_core == "interface" and any(term in normalized_entry for term in ("sata", "sas", "nvme", "pcie", "usb"))
    ):
        return "interface"
    if "nhu cau su dung" in label_core or (
        label_core == "usage" and any(term in normalized_entry for term in ("camera", "surveillance"))
    ):
        return "usage"
    if (
        "raid" in label_core
        and not any(term in label_core for term in ("hard disk", "storage", "hdd", "ssd", "o cung", "sata", "sas", "nvme"))
    ):
        return "raid_support"
    if (
        ("tinh nang khac" in label_core or label_core in {"feature", "features", "other features"})
        and any(term in normalized_entry for term in ("allframe", "24/7", "camera", "dvr", "nvr", "stb", "surveillance"))
    ):
        return "storage_features"
    if label_core.startswith("do phan giai") or label_core in {"resolution", "max resolution"}:
        return "resolution"
    if "cam bien" in label_core or label_core == "image sensor":
        return "image_sensor"
    if "do nhay sang" in label_core or label_core == "min illumination":
        return "min_illumination"
    connector_terms = ("modular plug", "connector", "jack", "keystone", "8p8c", "8p/8c", "phich cam")
    strong_connector_terms = ("modular plug", "keystone", "8p8c", "8p/8c", "phich cam")
    pc_io_terms = (
        "pcie",
        "pci",
        "ps/2",
        "hdmi",
        "display port",
        "displayport",
        "d-sub",
        "dvi",
        "com port",
        "parallel connector",
        "speaker connector",
    )
    looks_like_pc_io_line = (
        ":" not in raw_label
        and sum(1 for term in pc_io_terms if term in normalized_entry) >= 3
    )
    if (
        not looks_like_pc_io_line
        and (
            (("dau mang" in label_core or "dau noi mang" in label_core) and (raw_label.endswith(":") or any(term in normalized_entry for term in connector_terms)))
            or any(_term_in_normalized_text(label_core, term) for term in strong_connector_terms)
            or (
                "rj45" in label_core
                and any(term in normalized_entry for term in connector_terms)
            )
            or (
                any(_term_in_normalized_text(label_core, term) for term in ("connector", "jack"))
                and any(term in normalized_entry for term in ("rj45", *strong_connector_terms))
            )
        )
    ):
        return "network_connector"
    if (
        "loai ong kinh" in label_core
        or re.search(r"\bong kinh\b", label_core) is not None
        or "do dai tieu cu" in label_core
        or label_core == "tieu cu"
        or "focal length" in label_core
        or "diagonal fov" in label_core
        or label_core == "fov"
        or ("fixed lens" in label_core and "ir" not in label_core)
        or ("fov" in label_core and re.search(r"\b\d+(?:\.\d+)?\s*mm\b", label_core))
    ):
        return "lens_fov"
    if (
        label_core.startswith("hong ngoai")
        or label_core.startswith("ir")
        or label_core == "ir range"
        or "tam nhin" in label_core
        or "night vision" in label_core
        or "warm light" in label_core
        or ("ir" in label_core and ("fixed lens" in label_core or "mtr" in label_core or re.search(r"\b\d+\s*m\b", label_core)))
    ):
        return "ir_range"
    if "toc do khung hinh" in label_core or label_core == "frame rate" or "fps" in label_core:
        return "frame_rate"
    if (
        "ip video input" in label_core
        or "max number of ip cameras" in label_core
        or (
            (
                "camera input" in label_core
                or "video input" in label_core
                or "ho tro dau vao" in label_core
                or label_core.startswith("dau vao")
            )
            and re.search(r"\b\d{1,3}\s*(?:-\s*)?(?:ch|channels?|kenh)\b", normalized_entry)
            and any(
                term in normalized_entry
                for term in (
                    "ip camera",
                    "ip cameras",
                    "camera ip",
                    "ip video",
                    "nvr",
                    "network video recorder",
                )
            )
            and "audio" not in label_core
        )
    ):
        return "ip_camera_input_channels"
    if (
        "chuan nen" in label_core
        or label_core in {"nen video", "video compression"}
        or (("h.265" in label_core or "h.264" in label_core) and ("encoding" in label_core or "encode" in label_core))
    ):
        return "video_compression"
    if (
        "chong nguoc sang" in label_core
        or label_core == "wdr"
        or _term_in_normalized_text(label_core, "wdr")
        or "day night" in label_core
        or _term_in_normalized_text(label_core, "3d nr")
        or _term_in_normalized_text(label_core, "roi")
        or _term_in_normalized_text(label_core, "awb")
        or _term_in_normalized_text(label_core, "agc")
        or _term_in_normalized_text(label_core, "blc")
        or _term_in_normalized_text(label_core, "hlc")
    ):
        return "wdr"
    if (
        "thu am" in label_core
        or "micro" in label_core
        or label_core == "audio"
        or "audio input" in label_core
        or "audio output" in label_core
    ):
        return "audio_function"
    if "giao thuc" in label_core or label_core in {"protocols", "protocol"}:
        return "protocols"
    if (
        "canh bao bat thuong" in label_core
        or "canh bao su co" in label_core
        or "abnormal" in label_core
        or label_core.startswith("exception")
        or (
            "canh bao" in label_core
            and any(
                marker in normalized_entry
                for marker in (
                    "camera offline",
                    "storage error",
                    "disk full",
                    "disk error",
                    "ip conflict",
                    "mac conflict",
                    "login lock",
                    "illegal login",
                    "network disconnection",
                    "tampering",
                    "illegal access",
                    "fan abnormal",
                )
            )
        )
        or (
            label_core.startswith("alarm event")
            and any(
                marker in normalized_entry
                for marker in (
                    "camera offline",
                    "storage error",
                    "disk full",
                    "disk error",
                    "ip conflict",
                    "mac conflict",
                    "login lock",
                    "illegal login",
                    "network disconnection",
                    "tampering",
                    "illegal access",
                    "fan abnormal",
                )
            )
        )
    ):
        return "event_alarm"
    if "bao mat" in label_core or label_core == "security":
        return "security"
    if (
        "phan tich" in label_core
        or label_core == "smart event"
        or label_core.startswith(("alarm event", "ho tro ai", "smart", "phat hien khuon mat", "nhan dien khuon mat"))
        or any(term in label_core for term in ("tripwire", "intrusion", "motion detection", "scene changing", "audio detection", "smd", "bao ve vanh dai", "mat do phuong tien"))
    ):
        return "analytics"
    if "sdk" in label_core or "isapi" in label_core or ("api" in label_core and "giao thuc" not in label_core):
        return "sdk_api"
    if (
        "trinh duyet" in label_core
        or "browser" in label_core
        or "chrome" in label_core
        or "firefox" in label_core
        or "internet explorer" in label_core
        or re.search(r"\bie\b", label_core)
    ):
        return "browser_support"
    if (
        "chuan bao ve" in label_core
        or "ip67" in label_core
        or "ip66" in label_core
        or "ik10" in label_core
        or "ik08" in label_core
        or "12 vdc" in label_core
        or ("poe" in label_core and "802.3" in label_core)
    ):
        return "protection_rating"
    if label_core in {"display size", "screen size"}:
        return "display_size"
    if label_core in {"hd type"}:
        return "display_resolution"
    if "cong ket noi" in label_core and (
        "man hinh" in label_core
        or any(term in label_core for term in DISPLAY_CONNECTOR_REAR_TERMS)
        or any(term in label_core for term in DISPLAY_CONNECTOR_FRONT_TERMS)
    ):
        return "display_ports"
    if label_core in {"multiple inputs", "multiple input", "inputs", "input", "ket noi", "kết nối"}:
        return "display_ports"
    if label_core == "ports":
        return "display_ports"
    if (
        "bo xu ly" in label_core
        or "ryzen" in label_core
        or "intel core" in label_core
        or re.search(r"\bcore i[3579]\b", label_core)
    ):
        return "cpu"
    if (
        "ddr4" in label_core
        or "ddr5" in label_core
        or ("gb" in label_core and "ram" in label_core)
        or re.search(r"\b\d+\s*x\s*\d+\s*gb\b", label_core)
    ):
        return "memory"
    explicit_storage_label = (
        "hard disk" in label_core
        or "storage" in label_core
        or "o cung" in label_core
    )
    storage_media_token = (
        "ssd" in label_core
        or "hdd" in label_core
        or "nvme" in label_core
        or "m.2" in label_core
        or "m2" in label_core
    )
    looks_like_recorder_heading = (
        ":" not in raw_label
        and storage_media_token
        and any(token in normalized_entry for token in ("dau ghi", "recorder", "nvr", "dvr", "xvr"))
        and not explicit_storage_label
    )
    if explicit_storage_label or (storage_media_token and not looks_like_recorder_heading):
        return "hard_disks"
    if "video card" in label_core or "radeon" in label_core or "geforce" in label_core:
        return "graphic_card"
    if label_core.startswith("windows ") or re.search(r"\bwindows\s+\d+", label_core):
        return "window"
    if label_core.startswith("monitor ") or re.search(r"\b\d+(?:\.\d+)?\s*inches\b", label_core):
        return "display_size"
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
    if "hard disk" in label or "storage" in label or "o cung" in label:
        return "hard_disks"
    if "graphic" in label or "gpu" in label:
        return "graphic_card"
    if "window" in label or "operating system" in label or label == "os":
        return "window"
    if "memory" in label or "ram" in label:
        if not (raw_label.endswith(":") or label_core.startswith(("memory", "ram"))):
            return ""
        return "memory"
    if "cpu" in label or "processor" in label:
        if not (raw_label.endswith(":") or label_core.startswith(("cpu", "processor"))):
            return ""
        return "cpu"
    if "form factor" in label or "chassis" in label:
        return "form_factor"
    return ""


def _extract_overlap_terms(normalized_text: str, terms: tuple[str, ...]) -> set[str]:
    # Lấy các term gốc nào thật sự xuất hiện trong text đã normalize.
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
    # Đây là bộ máy chấm điểm chính: đối chiếu token từ technical spec với từng chunk.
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
    # Ưu tiên chunk có label/term khớp field hiện tại rồi ghép thành một chuỗi ngắn.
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
    # Khi cần, lấy thẳng các chunk khớp field thay vì chỉ dựa vào score tổng hợp.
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
        if field_key == "graphic_card" and not _looks_like_graphics_card_chunk(cleaned_chunk):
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
    # Nếu match chính còn thiếu, ghép thêm các chunk trực tiếp cùng field để bù tín hiệu.
    if field_key not in {
        "cpu",
        "memory",
        "hard_disks",
        "storage_capacity",
        "drive_size",
        "spindle_speed",
        "mtbf",
        "power_on_hours",
        "bytes_per_sector",
        "nonrecoverable_read_errors",
        "sustained_transfer_rate",
        "average_latency",
        "cache",
        "interface",
        "usage",
        "storage_features",
        "graphic_card",
        "window",
        "form_factor",
        "power",
        "warranty",
        "resolution",
        "image_sensor",
        "min_illumination",
        "lens_fov",
        "ir_range",
        "frame_rate",
        "ip_camera_input_channels",
        "video_compression",
        "wdr",
        "audio_function",
        "protocols",
        "security",
        "analytics",
        "event_alarm",
        "sdk_api",
        "browser_support",
        "protection_rating",
        "display_size",
        "display_ports",
        "switch_ports",
        "poe_standard",
        "switching_capacity",
        "forwarding_rate",
        "mac_table",
        "switch_features",
        "network_connector",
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
        "sdk_api",
        "browser_support",
        "protection_rating",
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
    # Lấy bullet prefix mặc định từ entry đầu tiên có bullet để giữ format đồng nhất.
    for entry in entries:
        bullet_prefix, _ = _split_technical_spec_bullet_prefix(entry)
        if bullet_prefix:
            return bullet_prefix
    return ""


def _format_aligned_entry_block(entry: str, match: str) -> str:
    # Ghép label technical_spec với match datasheet thành một block hiển thị ngắn gọn.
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
    # Chỉ thêm field phụ nếu technical_spec đã có đủ tín hiệu gốc từ nhóm chính.
    return bool(existing_fields & COMPUTE_EXTRA_FIELD_ANCHORS)


def _looks_like_graphics_card_chunk(chunk: str) -> bool:
    cleaned = re.sub(r"\s+", " ", chunk or "").strip()
    if not cleaned:
        return False

    normalized_chunk = normalize_for_spec_match(cleaned)
    chunk_label = _extract_output_chunk_label(cleaned)
    normalized_body = normalize_for_spec_match(_extract_chunk_body(cleaned))

    if chunk_label in GRAPHICS_CARD_FALSE_POSITIVE_LABELS:
        return False
    if "supported graphics resolutions" in normalized_chunk:
        return False
    if any(marker in normalized_body for marker in GRAPHICS_CARD_REQUIRED_MARKERS):
        return True
    if any(marker in normalized_chunk for marker in GRAPHICS_CARD_REQUIRED_MARKERS):
        return True
    if re.search(r"\b\d{3,5}\s*x\s*\d{3,5}\b", normalized_chunk):
        return False
    return False


def _build_missing_datasheet_extra_blocks(
    *,
    existing_fields: set[str],
    datasheet_content: str,
    bullet_prefix: str = "",
) -> list[str]:
    # Bổ sung thêm field liên quan nếu datasheet có sẵn nhưng technical_spec chưa nhắc tới.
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
    # Ghép từng entry của technical_spec với chunk khớp nhất bên datasheet.
    entries = split_technical_spec_entries(technical_spec_text)
    if not entries:
        return [], False

    bullet_prefix = _find_default_bullet_prefix(entries)
    existing_fields: set[str] = set()
    seen_fields: set[str] = set()
    blocks: list[str] = []
    any_match = False

    for entry in entries[: max(1, int(max_lines))]:
        field_key = _identify_technical_spec_field(entry)
        if field_key and field_key in seen_fields:
            continue
        if field_key:
            existing_fields.add(field_key)
        match = extract_best_matching_datasheet_chunk(
            entry,
            datasheet_content,
            include_non_spec_labels=include_non_spec_labels,
        )
        if not match:
            continue
        any_match = True
        if field_key:
            seen_fields.add(field_key)
        formatted_block = _format_aligned_entry_block(entry, match)
        if formatted_block:
            blocks.append(formatted_block)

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
    # Tách các token trông giống model code để hỗ trợ match theo tên máy.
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
    # Entry point chính: ưu tiên align theo field, rồi mới fallback sang scoring chunk.
    entries = split_technical_spec_entries(technical_spec_text)
    if len(entries) >= 2:
        aligned_blocks, has_match = _build_aligned_datasheet_blocks(
            technical_spec_text,
            datasheet_content,
            max_lines=max(max(1, int(max_chunks)), len(entries)),
        )
        if has_match:
            cleaned_blocks = [_clean_datasheet_chunk(block) for block in aligned_blocks if block and block.strip()]
            return "\n".join(block for block in cleaned_blocks if block and block.strip())

        aligned = extract_aligned_datasheet_specs(
            technical_spec_text,
            datasheet_content,
            max_lines=max(max(1, int(max_chunks)), len(entries)),
        )
    elif len(entries) == 1:
        field_key = _identify_technical_spec_field(entries[0])
        single_match = extract_best_matching_datasheet_chunk(entries[0], datasheet_content)
        if single_match:
            cleaned_match = _clean_datasheet_chunk(single_match)
            if cleaned_match:
                return cleaned_match
        if field_key:
            return ""

    scored = _score_datasheet_chunks(technical_spec_text, datasheet_content)
    if not scored:
        return ""

    selected: list[str] = []
    seen_chunks: set[str] = set()
    covered_categories: set[str] = set()

    for prioritize_new_categories in (True, False):
        for _, _, _, _, category_hits, chunk in scored:
            # Dọn chunk trước khi xét đưa vào kết quả.
            cleaned_chunk = _clean_datasheet_chunk(chunk)
            if not cleaned_chunk:
                continue
            
            normalized = re.sub(r"\s+", " ", cleaned_chunk).strip().lower()
            if normalized in seen_chunks:
                continue

            category_set = set(category_hits)
            if prioritize_new_categories and category_set and category_set.issubset(covered_categories):
                continue
            if prioritize_new_categories and not category_set:
                continue

            seen_chunks.add(normalized)
            selected.append(cleaned_chunk)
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
    # Trả về chunk khớp nhất cho một dòng spec đơn lẻ, có fallback nếu field chưa khớp.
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
    # Dùng khi cần output theo thứ tự field của technical_spec, không chỉ theo score.
    blocks, _ = _build_aligned_datasheet_blocks(
        technical_spec_text,
        datasheet_content,
        max_lines=max_lines,
        include_non_spec_labels=include_non_spec_labels,
    )
    return "\n".join(block for block in blocks if block and block.strip())


def score_datasheet_relevance(technical_spec_text: str, datasheet_content: str) -> int:
    # Điểm tổng hợp dùng cho ranking / debug nhanh, lấy từ vài chunk tốt nhất.
    scored = _score_datasheet_chunks(technical_spec_text, datasheet_content)
    if not scored:
        return 0
    return sum(item[0] for item in scored[:4])


def summarize_datasheet_content(datasheet_content: str, *, max_chunks: int = 4) -> str:
    # Tóm tắt datasheet theo thứ tự ưu tiên: metadata hữu ích -> spec-like -> neutral.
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
        
        # Dọn lại chunk trước khi đưa vào summary để bỏ phần marketing/lặp.
        cleaned = _clean_datasheet_chunk(cleaned)
        if not cleaned or len(cleaned) < 12:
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
