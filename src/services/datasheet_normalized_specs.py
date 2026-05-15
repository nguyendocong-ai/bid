"""Bộ quy tắc chuẩn hóa thông số datasheet theo từng loại sản phẩm."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from src.services.datasheet_relevance import normalize_for_spec_match

# Version của schema chuẩn hóa để hash và dữ liệu lưu DB có thể đổi theo từng lần
# nâng cấp bộ quy tắc.
NORMALIZED_SPECS_VERSION = 12
_CPU_FREQUENCY_ONLY_PATTERN = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:ghz|mhz)\b", re.IGNORECASE)
_CPU_MODEL_TOKEN_PATTERN = re.compile(
    r"\b(?:i[3579]-\d{4,5}[a-z]{0,2}|[a-z]+-\d{4,5}[a-z]{0,2}|[1-9]\d{3,4}[a-z]{0,2})\b",
    re.IGNORECASE,
)
_CPU_SIGNAL_PATTERN = re.compile(
    r"\b(?:intel|amd|xeon|epyc|ryzen|threadripper|core\s*i[3579]|core\s+ultra|celeron|pentium|atom|athlon)\b",
    re.IGNORECASE,
)
_CPU_FAMILY_LINE_PATTERN = re.compile(
    r"processor family\s*\*?\s*:?\s*(?P<value>.+?)(?=\s+processor model\b|\s+processor generation\b|\s+processor cores\b|\s+processor threads\b|\s+processor boost\b|\s+memory\b|\s+storage\b|$)",
    re.IGNORECASE,
)
_CPU_MODEL_LINE_PATTERN = re.compile(r"processor model\s*\*?\s*:?\s*(?P<value>[a-z0-9\-]+)", re.IGNORECASE)
_CPU_BLOB_PATTERN = re.compile(
    r"((?:Intel(?:®)?\s+(?:Core(?:™)?\s+(?:i[3579]|Ultra(?:\s+\d+)?)|Xeon(?:\s+\w+)?|Celeron(?:®)?|Pentium(?:®)?|Atom)"
    r"|AMD\s+(?:Ryzen(?:\s+\w+)?|Ryzen\s+Threadripper(?:\s+\w+)?|EPYC|Athlon(?:\s+\w+)?))[^\n]{0,120})",
    re.IGNORECASE,
)
_CPU_BLOB_STOP_PATTERN = re.compile(
    r"\b(?:\d+\s*gb\b|ddr\d|ssd\b|hdd\b|windows\b|graphics\b|lan\b|wifi\b|bluetooth\b|mini pc\b|desktop\b|tower\b|sff\b|mff\b|all[- ]in[- ]one\b|product type\b)\b",
    re.IGNORECASE,
)
_CPU_TRAILING_STOP_PATTERN = re.compile(
    r"[\s,.;:]+(?:internal(?:\s+\w+)?|memory\b|storage\b|operating system\b|os\b|network\b|lan\b|wifi\b|bluetooth\b|audio\b|motherboard chipset\b|chipset\b).*$",
    re.IGNORECASE,
)
_CPU_LEADING_BULLET_PATTERN = re.compile(r"^[•▪◦·*\-]+\s*")
_COMPUTER_CPU_LABEL_EXCLUDE_TERMS = (
    "frequency",
    "generation",
    "cores",
    "threads",
    "cache",
    "power",
    "manufacturer",
    "socket",
    "turbo",
    "base",
)
_COMPUTER_CPU_GENERIC_LINE_TERMS = (
    "chipset",
    "selected intel",
    "generation processors",
    "processors mini",
    "all hp",
    "models featuring",
    "technology include",
    "technical specifications - processors",
    "processors section",
)


# Mỗi datasheet được chuẩn hóa theo một schema riêng cho từng nhóm sản phẩm.
@dataclass(frozen=True)
class NormalizedSpecFieldDefinition:
    field_name: str
    display_label: str
    value_kind: str
    canonical_unit: str | None = None
    comparator: str = "exact"
    aliases: tuple[str, ...] = ()
    required: bool = False
    description: str = ""


@dataclass(frozen=True)
class NormalizedDatasheetSpecEntry:
    field_name: str
    display_label: str
    value: str
    normalized_value: str
    value_kind: str
    comparator: str
    unit: str | None = None
    source_label: str | None = None
    required: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return {key: value for key, value in payload.items() if value not in (None, "", False)}


# Schema chuẩn hóa theo từng nhóm sản phẩm. Mỗi nhóm chỉ giữ các field thật sự
# hữu ích cho việc match/relevance sau này.
MONITOR_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="screen_size_inch",
        display_label="Screen Size",
        value_kind="number",
        canonical_unit="inch",
        comparator="numeric_exactish",
        aliases=("screen size", "display size", "diagonal", "display diagonal", "panel size", "inch"),
        required=True,
        description="Primary panel diagonal used for direct size matching.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="resolution",
        display_label="Resolution",
        value_kind="enum",
        comparator="exact",
        aliases=("resolution", "native resolution", "max resolution", "display resolution", "uhd", "4k", "fhd", "qhd"),
        required=True,
        description="Canonical display resolution such as 3840 x 2160.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="brightness_nits",
        display_label="Brightness",
        value_kind="number",
        canonical_unit="nits",
        comparator="numeric_min",
        aliases=("brightness", "display brightness", "luminance", "cd/m2", "cd/m^2", "nits"),
        description="Panel brightness normalized to nits for threshold comparisons.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="refresh_rate_hz",
        display_label="Refresh Rate",
        value_kind="number",
        canonical_unit="Hz",
        comparator="numeric_min",
        aliases=("refresh rate", "vertical frequency", "native refresh", "hz"),
        description="Refresh capability used for video wall and desktop monitor checks.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="response_time_ms",
        display_label="Response Time",
        value_kind="number",
        canonical_unit="ms",
        comparator="numeric_max",
        aliases=("response time", "gtg", "ms"),
        description="Optional performance field for gaming or signage requirements.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="panel_type",
        display_label="Panel Type",
        value_kind="enum",
        comparator="token_overlap",
        aliases=("panel type", "display technology", "ips", "va", "tn", "oled"),
        description="Panel technology for image quality and use-case filtering.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="contrast_ratio",
        display_label="Contrast Ratio",
        value_kind="text",
        comparator="contains",
        aliases=("contrast ratio", "static contrast ratio"),
        description="Stored as text initially because vendor formats vary.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="aspect_ratio",
        display_label="Aspect Ratio",
        value_kind="enum",
        comparator="exact",
        aliases=("aspect ratio", "native aspect ratio"),
        description="Useful when wide-format monitors are requested explicitly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="hdmi_ports",
        display_label="HDMI Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("hdmi", "hdmi ports", "hdmi input", "inputs hdmi"),
        description="Count of HDMI inputs when the datasheet exposes them clearly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="displayport_ports",
        display_label="DisplayPort Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("displayport", "display port", "dp", "displayport input"),
        description="Count of DisplayPort inputs or outputs when relevant.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="usb_c_ports",
        display_label="USB-C Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("usb-c", "type-c", "usb c", "usb-c input"),
        description="Count of USB-C ports used in workstation and docking scenarios.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="vesa_mount",
        display_label="VESA Mount",
        value_kind="text",
        comparator="contains",
        aliases=("vesa", "vesa mount", "wall mount", "mounting"),
        description="Mounting pattern such as 100 x 100 mm.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="touch_support",
        display_label="Touch Support",
        value_kind="boolean",
        comparator="exact",
        aliases=("touch", "touchscreen", "touch support", "pcap", "multi-touch"),
        description="Boolean-friendly field for touch displays and kiosks.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)

CAMERA_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="sensor_format",
        display_label="Sensor",
        value_kind="text",
        comparator="contains",
        aliases=("image sensor", "sensor", "cmos"),
        required=True,
        description="Sensor format such as 1/2.8 inch CMOS.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="resolution",
        display_label="Resolution",
        value_kind="enum",
        comparator="exact",
        aliases=("resolution", "max resolution", "4mp", "8mp", "2mp"),
        required=True,
        description="Canonical camera resolution or megapixel class.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="min_illumination_lux",
        display_label="Min Illumination",
        value_kind="number",
        canonical_unit="lux",
        comparator="numeric_max",
        aliases=("min illumination", "illumination", "lux", "do nhay sang"),
        description="Lowest usable illumination level in lux.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="focal_length_mm",
        display_label="Focal Length",
        value_kind="number",
        canonical_unit="mm",
        comparator="numeric_exactish",
        aliases=("lens", "focal length", "fixed lens", "do dai tieu cu"),
        description="Lens focal length when clearly exposed as a millimeter value.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="horizontal_fov_deg",
        display_label="Horizontal FOV",
        value_kind="number",
        canonical_unit="deg",
        comparator="numeric_min",
        aliases=("horizontal fov", "horizontal field of view", "h fov"),
        description="Horizontal field of view normalized to degrees.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="vertical_fov_deg",
        display_label="Vertical FOV",
        value_kind="number",
        canonical_unit="deg",
        comparator="numeric_min",
        aliases=("vertical fov", "vertical field of view", "v fov"),
        description="Vertical field of view normalized to degrees.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="diagonal_fov_deg",
        display_label="Diagonal FOV",
        value_kind="number",
        canonical_unit="deg",
        comparator="numeric_min",
        aliases=("diagonal fov", "diagonal field of view", "d fov"),
        description="Diagonal field of view normalized to degrees.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="ir_range_m",
        display_label="IR Range",
        value_kind="number",
        canonical_unit="m",
        comparator="numeric_min",
        aliases=("ir range", "infrared", "hong ngoai", "smart ir"),
        description="Infrared illumination distance in meters.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_capacity_gb",
        display_label="Storage",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("memory", "storage", "memory card", "sd card", "micro sd"),
        description="Built-in or supported storage capacity normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="frame_rate_fps",
        display_label="Frame Rate",
        value_kind="number",
        canonical_unit="fps",
        comparator="numeric_min",
        aliases=("frame rate", "fps", "toc do khung hinh"),
        description="Maximum supported frame rate.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="video_compression",
        display_label="Video Compression",
        value_kind="text",
        comparator="contains",
        aliases=("video compression", "video compression formats", "compression", "encoding", "h.264", "h.265"),
        description="Supported compression codecs such as H.264/H.265.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="wdr_support",
        display_label="WDR",
        value_kind="boolean",
        comparator="exact",
        aliases=("wdr", "wide dynamic range", "chong nguoc sang"),
        description="Whether the camera advertises WDR support.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="audio_function",
        display_label="Audio",
        value_kind="boolean",
        comparator="exact",
        aliases=("audio", "audio i/o", "microphone", "built-in microphone", "mic"),
        description="Whether the camera exposes audio or microphone capability.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="protocols",
        display_label="Protocols",
        value_kind="text",
        comparator="contains",
        aliases=("protocols", "network protocols", "supported network protocols", "onvif", "rtsp", "http"),
        description="Supported network and interoperability protocols.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="poe_support",
        display_label="PoE",
        value_kind="boolean",
        comparator="exact",
        aliases=("poe", "power over ethernet", "802.3af", "802.3at"),
        description="Whether the camera supports PoE power delivery.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="protection_rating",
        display_label="Protection",
        value_kind="text",
        comparator="contains",
        aliases=("protection", "ip66", "ip67", "ik10", "ik08"),
        description="Ingress and vandal ratings such as IP67 / IK10.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)

SERVER_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="cpu_model",
        display_label="CPU",
        value_kind="text",
        comparator="contains",
        aliases=("cpu", "processor", "xeon", "epyc"),
        required=True,
        description="Primary processor family or model.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="memory_ram_gb",
        display_label="Memory",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("memory", "internal memory", "ram", "ddr4", "ddr5"),
        required=True,
        description="Installed memory normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_capacity_gb",
        display_label="Storage Capacity",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("total storage capacity", "storage capacity", "hdd", "ssd", "nvme"),
        description="Total storage capacity normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_type",
        display_label="Storage Type",
        value_kind="enum",
        comparator="token_overlap",
        aliases=("storage media", "ssd", "hdd", "nvme", "sas", "sata"),
        description="Primary storage medium such as SSD or HDD.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="form_factor",
        display_label="Form Factor",
        value_kind="text",
        comparator="contains",
        aliases=("form factor", "chassis type", "rack", "tower", "1u", "2u"),
        description="Server chassis form factor such as Rack (1U) or Tower.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="power_supply_w",
        display_label="Power Supply",
        value_kind="number",
        canonical_unit="W",
        comparator="numeric_min",
        aliases=("power supply", "power", "watt"),
        description="Nominal power supply capacity in watts.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="operating_system",
        display_label="Operating System",
        value_kind="text",
        comparator="contains",
        aliases=("operating system", "os", "windows server"),
        description="Installed or supported operating system.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="warranty_months",
        display_label="Warranty",
        value_kind="number",
        canonical_unit="months",
        comparator="numeric_min",
        aliases=("warranty", "warranty period", "bao hanh"),
        description="Warranty duration normalized to months.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)

COMPUTER_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="cpu_model",
        display_label="CPU",
        value_kind="text",
        comparator="contains",
        aliases=("cpu", "processor", "processor family", "processor model", "intel core", "ryzen"),
        required=True,
        description="Primary processor family or model for desktop, workstation, mini PC, or all-in-one devices.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="memory_ram_gb",
        display_label="Memory",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("memory", "internal memory", "ram", "ddr4", "ddr5"),
        required=True,
        description="Installed system memory normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_capacity_gb",
        display_label="Storage Capacity",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("total storage capacity", "storage capacity", "ssd capacity", "hdd capacity", "storage"),
        description="Primary or total storage capacity normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_type",
        display_label="Storage Type",
        value_kind="enum",
        comparator="token_overlap",
        aliases=("storage media", "ssd", "hdd", "nvme", "sas", "sata"),
        description="Primary storage technology such as SSD, HDD, SATA, or NVMe.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="graphics_model",
        display_label="Graphics",
        value_kind="text",
        comparator="contains",
        aliases=("graphics", "graphics card", "graphics card model", "on-board graphics card model", "discrete graphics card model", "gpu"),
        description="Integrated or discrete graphics model when present in the datasheet.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="operating_system",
        display_label="Operating System",
        value_kind="text",
        comparator="contains",
        aliases=("operating system", "operating system installed", "os", "windows", "ubuntu", "linux"),
        description="Installed operating system or platform family.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="form_factor",
        display_label="Form Factor",
        value_kind="text",
        comparator="contains",
        aliases=("form factor", "chassis type", "product type", "desktop", "mini pc", "all-in-one", "all in one", "tower", "sff", "cff"),
        description="Desktop chassis or physical class such as SFF, mini PC, tower, or all-in-one.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="power_supply_w",
        display_label="Power Supply",
        value_kind="number",
        canonical_unit="W",
        comparator="numeric_min",
        aliases=("power supply", "power", "watt"),
        description="Nominal power supply capacity in watts when stated clearly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)

VIDEO_CONVERTER_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="wavelength_nm",
        display_label="Wavelength",
        value_kind="number",
        canonical_unit="nm",
        comparator="numeric_exactish",
        aliases=("ethernet wavelength", "wavelength", "nm"),
        description="Optical wavelength normalized to nanometers.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="data_rate_mbps",
        display_label="Data Rate",
        value_kind="number",
        canonical_unit="Mbit/s",
        comparator="numeric_min",
        aliases=("maximum data transfer rate", "data transfer rate", "rate", "mbit/s", "gbps"),
        description="Maximum transfer rate normalized to Mbit/s.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="interface_type",
        display_label="Interface",
        value_kind="text",
        comparator="contains",
        aliases=("interface type", "interface", "form factor", "sfp", "sfp+"),
        description="Physical interface such as SFP, SFP+, or RJ-45.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="connector_type",
        display_label="Connector",
        value_kind="text",
        comparator="contains",
        aliases=("fiber optic connector", "connector", "rj-45", "lc", "sc"),
        description="Connector type for optical or copper termination.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="max_distance_m",
        display_label="Max Distance",
        value_kind="number",
        canonical_unit="m",
        comparator="numeric_min",
        aliases=("maximum transfer distance", "transfer distance", "distance"),
        description="Maximum transfer distance normalized to meters.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="ethernet_interface",
        display_label="Ethernet Interface",
        value_kind="text",
        comparator="contains",
        aliases=("ethernet interface type", "ethernet lan", "gigabit ethernet", "10 gigabit ethernet"),
        description="Ethernet-side interface class such as Gigabit Ethernet.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="transceiver_type",
        display_label="Transceiver Type",
        value_kind="text",
        comparator="contains",
        aliases=("sfp transceiver type", "transceiver type", "copper", "fiber"),
        description="Media/transceiver family like Copper or Fiber.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)

STORAGE_DEVICE_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="ip_camera_input_channels",
        display_label="IP Video Input",
        value_kind="number",
        canonical_unit="channels",
        comparator="numeric_exactish",
        aliases=("video input channels", "ip video input", "max number of cameras", "number of cameras"),
        description="Supported IP camera input channels for NVR/DVR devices.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="incoming_bandwidth_mbps",
        display_label="Incoming Bandwidth",
        value_kind="number",
        canonical_unit="Mbit/s",
        comparator="numeric_min",
        aliases=("incoming bandwidth", "incoming"),
        description="Recorder ingest bandwidth normalized to Mbit/s.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="outgoing_bandwidth_mbps",
        display_label="Outgoing Bandwidth",
        value_kind="number",
        canonical_unit="Mbit/s",
        comparator="numeric_min",
        aliases=("outgoing bandwidth", "outgoing"),
        description="Recorder egress bandwidth normalized to Mbit/s.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="frame_rate_fps",
        display_label="Frame Rate",
        value_kind="number",
        canonical_unit="fps",
        comparator="numeric_min",
        aliases=("frame rate", "frame rate ntsc", "pal", "ntsc", "recording frame rate"),
        description="Primary recorder frame rate normalized to FPS.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="max_output_resolution",
        display_label="Max Output Resolution",
        value_kind="enum",
        comparator="exact",
        aliases=("hdmi", "vga", "main output", "aux output", "display resolution"),
        description="Highest advertised local display output resolution.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="raid_support",
        display_label="RAID",
        value_kind="text",
        comparator="contains",
        aliases=("raid", "raid levels", "raid support"),
        description="Supported RAID levels for recorder/storage devices.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="storage_capacity_gb",
        display_label="Storage Capacity",
        value_kind="number",
        canonical_unit="GB",
        comparator="numeric_min",
        aliases=("storage capacity", "total installed storage capacity", "hdd capacity", "maximum storage capacity"),
        description="Total or primary storage capacity normalized to gigabytes.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="interface_type",
        display_label="Interface",
        value_kind="text",
        comparator="contains",
        aliases=("interface", "supported storage drive interfaces", "serial ata", "sas", "m.2", "usb", "thunderbolt", "pcie"),
        description="Primary host or drive interface.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="drive_form_factor",
        display_label="Drive Form Factor",
        value_kind="text",
        comparator="contains",
        aliases=("hdd size", "storage drive size", "storage drive sizes", "2.5", "3.5"),
        description="Physical drive size such as 2.5 inch or 3.5 inch.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="spindle_speed_rpm",
        display_label="Spindle Speed",
        value_kind="number",
        canonical_unit="RPM",
        comparator="numeric_min",
        aliases=("hdd speed", "rpm", "rotation speed"),
        description="Rotational speed normalized to RPM for HDD devices.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="data_rate_mbps",
        display_label="Data Rate",
        value_kind="number",
        canonical_unit="Mbit/s",
        comparator="numeric_min",
        aliases=("data transfer rate", "transfer rate", "gbit/s", "gbps", "mbit/s"),
        description="Advertised transfer rate normalized to Mbit/s.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)

CABLE_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="connector_1",
        display_label="Connector 1",
        value_kind="text",
        comparator="contains",
        aliases=("connector 1", "source connector", "input connector"),
        description="Connector type on side 1 of the cable assembly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="connector_2",
        display_label="Connector 2",
        value_kind="text",
        comparator="contains",
        aliases=("connector 2", "destination connector", "output connector"),
        description="Connector type on side 2 of the cable assembly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="cable_length_m",
        display_label="Cable Length",
        value_kind="number",
        canonical_unit="m",
        comparator="numeric_exactish",
        aliases=("cable length", "length"),
        description="Cable length normalized to meters.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="data_rate_mbps",
        display_label="Data Rate",
        value_kind="number",
        canonical_unit="Mbit/s",
        comparator="numeric_min",
        aliases=("data transfer rate", "maximum data transfer rate", "gbit/s", "mbit/s"),
        description="Advertised throughput normalized to Mbit/s.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="cable_type",
        display_label="Cable Type",
        value_kind="text",
        comparator="contains",
        aliases=("cable type", "aoc", "dac", "round cable", "copper cable"),
        description="Cable family such as AOC, DAC, or copper patch cable.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="ethernet_interface",
        display_label="Ethernet Interface",
        value_kind="text",
        comparator="contains",
        aliases=("ethernet interface type", "gigabit ethernet", "10 gigabit ethernet", "40 gigabit ethernet", "100 gigabit ethernet"),
        description="Ethernet signaling class when explicitly stated.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="awg_wire_size",
        display_label="AWG",
        value_kind="text",
        comparator="contains",
        aliases=("awg wire size", "awg"),
        description="Conductor gauge specification.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="cable_standard",
        display_label="Cable Standard",
        value_kind="text",
        comparator="contains",
        aliases=("cable standard", "cat5e", "cat6", "cat6a", "cat7"),
        description="Structured cabling standard where provided.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="cable_shielding",
        display_label="Shielding",
        value_kind="text",
        comparator="contains",
        aliases=("cable shielding", "utp", "ftp", "s/ftp", "u/utp"),
        description="Shielding construction of the cable.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)

NETWORK_SWITCH_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="port_count",
        display_label="Port Count",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("ethernet ports quantity", "basic switching rj-45 ethernet ports quantity", "ports"),
        description="Primary Ethernet port count.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="poe_support",
        display_label="PoE",
        value_kind="boolean",
        comparator="exact",
        aliases=("poe", "power over ethernet", "802.3af", "802.3at", "802.3bt"),
        description="Whether the switch supports Power over Ethernet.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="poe_standard",
        display_label="PoE Standard",
        value_kind="text",
        comparator="contains",
        aliases=("poe standard", "networking standards", "802.3af", "802.3at", "802.3bt"),
        description="PoE standards such as IEEE 802.3af or IEEE 802.3at.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="uplink_port_count",
        display_label="Uplink Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("uplink ports", "uplink ports quantity", "sfp ports", "combo ports"),
        description="Dedicated uplink or expansion port count.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="uplink_speed_mbps",
        display_label="Uplink Speed",
        value_kind="number",
        canonical_unit="Mbit/s",
        comparator="numeric_min",
        aliases=("uplink speed", "uplink rate", "sfp speed", "1000base-x", "10g uplink"),
        description="Uplink interface speed normalized to Mbit/s.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="poe_power_budget_w",
        display_label="PoE Power Budget",
        value_kind="number",
        canonical_unit="W",
        comparator="numeric_min",
        aliases=("poe power budget", "power budget", "poe budget", "power"),
        description="Total PoE power budget in watts.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="switching_capacity_mbps",
        display_label="Switching Capacity",
        value_kind="number",
        canonical_unit="Mbit/s",
        comparator="numeric_min",
        aliases=("switching capacity", "switch capacity", "backplane bandwidth"),
        description="Switching fabric capacity normalized to Mbit/s.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="mac_table_entries",
        display_label="MAC Table",
        value_kind="number",
        canonical_unit="entries",
        comparator="numeric_min",
        aliases=("mac address table", "mac addresses per system", "mac table"),
        description="MAC address table size in entries.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="switch_layer",
        display_label="Switch Layer",
        value_kind="text",
        comparator="contains",
        aliases=("switch layer", "l2", "l3", "l2/l3"),
        description="Layer capability such as L2, L3, or L2/L3.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="product_name",
        display_label="Product Name",
        value_kind="text",
        comparator="contains",
        aliases=("product name", "model", "model name"),
        description="The primary product model name used for identification and PDF patching.",
    ),
)


NORMALIZED_SPEC_SCHEMA_BY_PRODUCT_TYPE: dict[str, tuple[NormalizedSpecFieldDefinition, ...]] = {
    "Monitor": MONITOR_NORMALIZED_SPEC_FIELDS,
    "Camera": CAMERA_NORMALIZED_SPEC_FIELDS,
    "Server": SERVER_NORMALIZED_SPEC_FIELDS,
    "Computer": COMPUTER_NORMALIZED_SPEC_FIELDS,
    "Video converter": VIDEO_CONVERTER_NORMALIZED_SPEC_FIELDS,
    "Storage device": STORAGE_DEVICE_NORMALIZED_SPEC_FIELDS,
    "Video recorder": STORAGE_DEVICE_NORMALIZED_SPEC_FIELDS,
    "Cable": CABLE_NORMALIZED_SPEC_FIELDS,
    "Network switch": NETWORK_SWITCH_NORMALIZED_SPEC_FIELDS,
}


# Các pattern dùng chung để bóc tách số đo, đơn vị và các giá trị chuẩn hóa.
_NUMBER_PATTERN = re.compile(r"\d+(?:[.,]\d+)?")
_RESOLUTION_PATTERN = re.compile(r"(?P<width>\d{3,5})\s*[x×]\s*(?P<height>\d{3,5})", re.IGNORECASE)
_RATIO_PATTERN = re.compile(r"\b\d{1,3}\s*:\s*\d{1,3}\b")
_VESA_PATTERN = re.compile(r"\b\d{2,4}\s*[x×]\s*\d{2,4}\s*mm\b", re.IGNORECASE)
_PANEL_TYPE_TOKENS = ("ips", "va", "tn", "oled", "qled")
_SENSOR_PATTERN = re.compile(r"\b\d+\s*/\s*\d+(?:[.,]\d+)?\s*(?:inch|in\b|\"|”)?", re.IGNORECASE)
_MEGAPIXEL_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*mp\b", re.IGNORECASE)
_LUX_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:lux|lx)\b", re.IGNORECASE)
_MM_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*mm\b", re.IGNORECASE)
_METER_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:m|meter|met)\b", re.IGNORECASE)
_DEGREE_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:°|deg(?:ree)?s?)", re.IGNORECASE)
_FPS_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*fps\b", re.IGNORECASE)
_DB_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*d[bB]\b")
_PROTECTION_TOKEN_PATTERN = re.compile(r"\b(?:IP\d{2,3}|IK\d{2})\b", re.IGNORECASE)
_VIDEO_COMPRESSION_TOKEN_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:H\.?\s*265\+?|H\.?\s*264\+?|M-?JPEG|MJPEG|HEVC|AVC)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_CAPACITY_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(tb|gb|mb)\b", re.IGNORECASE)
_MULTIPLIED_CAPACITY_PATTERN = re.compile(r"(\d+)\s*x\s*(\d+(?:[.,]\d+)?)\s*(tb|gb|mb)\b", re.IGNORECASE)
_POWER_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*w\b", re.IGNORECASE)
_YEAR_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:years?|year\(s\)|nam|năm)\b", re.IGNORECASE)
_MONTH_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:months?|month\(s\)|thang|tháng)\b", re.IGNORECASE)
_NM_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*nm\b", re.IGNORECASE)
_MBPS_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:mbit/s|mbps)\b", re.IGNORECASE)
_GBPS_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:gbit/s|gbps)\b", re.IGNORECASE)
_TBPS_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:tbit/s|tbps)\b", re.IGNORECASE)
_MB_PER_SEC_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*mb/s\b", re.IGNORECASE)
_GB_PER_SEC_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*gb/s\b", re.IGNORECASE)
_KM_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*km\b", re.IGNORECASE)
_RESOLUTION_NAME_MAP = {
    "full hd": "1920 x 1080",
    "fhd": "1920 x 1080",
    "uhd": "3840 x 2160",
    "4k": "3840 x 2160",
    "qhd": "2560 x 1440",
    "wqhd": "3440 x 1440",
    "hd": "1366 x 768",
    "8mp": "8 MP",
    "6mp": "6 MP",
    "5mp": "5 MP",
    "4mp": "4 MP",
    "3mp": "3 MP",
    "2mp": "2 MP",
}
_TRUE_TOKENS = ("yes", "supported", "true", "touch", "touchscreen", "pcap", "multi touch", "multi-touch")
_FALSE_TOKENS = ("no", "unsupported", "false", "non-touch", "non touch")
_MONITOR_COMPOSITE_SUBTYPES_SKIP_GENERIC_NORMALIZATION = frozenset({"baby_monitor", "video_intercom"})
_CAMERA_PROTOCOL_HINTS = (
    "tcp/ip",
    "http",
    "https",
    "rtsp",
    "rtp",
    "rtcp",
    "dhcp",
    "dns",
    "ntp",
    "ipv4",
    "ipv6",
    "udp",
    "onvif",
    "pppoe",
    "smtp",
    "ssl",
    "ftp",
    "nfs",
    "sdk",
    "api",
)


# Các helper public này là lớp API mỏng để những service khác lấy schema,
# kiểm tra khả năng hỗ trợ và serialize/deserialize dữ liệu chuẩn hóa.
def get_normalized_spec_fields(product_type: str | None) -> tuple[NormalizedSpecFieldDefinition, ...]:
    normalized_type = str(product_type or "").strip()
    if not normalized_type:
        return ()
    return NORMALIZED_SPEC_SCHEMA_BY_PRODUCT_TYPE.get(normalized_type, ())


def supports_normalized_specs(product_type: str | None) -> bool:
    return bool(get_normalized_spec_fields(product_type))


def blocks_normalized_specs(
    *,
    product_type: str | None,
    product_subtype: str | None = None,
) -> bool:
    normalized_type = str(product_type or "").strip()
    normalized_subtype = str(product_subtype or "").strip().lower()
    return (
        normalized_type == "Monitor"
        and normalized_subtype in _MONITOR_COMPOSITE_SUBTYPES_SKIP_GENERIC_NORMALIZATION
    )


def list_normalized_field_names(product_type: str | None) -> tuple[str, ...]:
    return tuple(item.field_name for item in get_normalized_spec_fields(product_type))


def serialize_normalized_datasheet_specs(entries: list[NormalizedDatasheetSpecEntry]) -> str:
    return json.dumps([entry.to_dict() for entry in entries], ensure_ascii=True, separators=(",", ":"))


def deserialize_normalized_datasheet_specs(payload: str | None) -> list[dict[str, Any]]:
    if not payload:
        return []
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if not isinstance(decoded, list):
        return []
    output: list[dict[str, Any]] = []
    for item in decoded:
        if not isinstance(item, dict):
            continue
        field_name = str(item.get("field_name") or "").strip()
        display_label = str(item.get("display_label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_value = str(item.get("normalized_value") or "").strip()
        value_kind = str(item.get("value_kind") or "").strip()
        comparator = str(item.get("comparator") or "").strip()
        unit = str(item.get("unit") or "").strip() or None
        source_label = str(item.get("source_label") or "").strip() or None
        required = bool(item.get("required"))
        if not field_name or not display_label or not value or not normalized_value or not value_kind or not comparator:
            continue
        payload_item = {
            "field_name": field_name,
            "display_label": display_label,
            "value": value,
            "normalized_value": normalized_value,
            "value_kind": value_kind,
            "comparator": comparator,
        }
        if unit:
            payload_item["unit"] = unit
        if source_label:
            payload_item["source_label"] = source_label
        if required:
            payload_item["required"] = True
        output.append(payload_item)
    return output


def build_normalized_specs_content_hash(
    *,
    product_type: str | None,
    product_subtype: str | None = None,
    structured_specs: list[dict[str, str]] | None,
) -> str:
    # Hash này giúp phát hiện khi nội dung chuẩn hóa đổi mà không cần so sánh
    # từng field thủ công.
    payload = {
        "version": NORMALIZED_SPECS_VERSION,
        "product_type": str(product_type or "").strip(),
        "product_subtype": str(product_subtype or "").strip(),
        "structured_specs": [
            {
                "label": str(item.get("label") or "").strip(),
                "value": str(item.get("value") or "").strip(),
                "normalized_label": str(item.get("normalized_label") or "").strip(),
            }
            for item in (structured_specs or [])
            if isinstance(item, dict)
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    import hashlib

    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def extract_normalized_structured_specs(
    *,
    product_type: str | None,
    product_subtype: str | None = None,
    structured_specs: list[dict[str, str]] | None,
) -> list[NormalizedDatasheetSpecEntry]:
    # Từ structured specs, chọn bộ extractor phù hợp với product_type.
    normalized_type = str(product_type or "").strip()
    entries = [item for item in (structured_specs or []) if isinstance(item, dict)]
    if not normalized_type or not entries or not supports_normalized_specs(normalized_type):
        return []
    if blocks_normalized_specs(product_type=normalized_type, product_subtype=product_subtype):
        return []
    if normalized_type == "Monitor":
        return _extract_monitor_normalized_specs(entries)
    if normalized_type == "Camera":
        return _extract_camera_normalized_specs(entries)
    if normalized_type == "Server":
        return _extract_server_normalized_specs(entries)
    if normalized_type == "Computer":
        return _extract_computer_normalized_specs(entries)
    if normalized_type == "Video converter":
        return _extract_video_converter_normalized_specs(entries)
    if normalized_type in {"Storage device", "Video recorder"}:
        return _extract_storage_device_normalized_specs(entries)
    if normalized_type == "Cable":
        return _extract_cable_normalized_specs(entries)
    if normalized_type == "Network switch":
        return _extract_network_switch_normalized_specs(entries)
    return []


def extract_normalized_datasheet_specs(
    *,
    product_type: str | None,
    product_subtype: str | None = None,
    structured_specs: list[dict[str, str]] | None,
) -> list[NormalizedDatasheetSpecEntry]:
    # Datasheet đã ở dạng label/value có cấu trúc nên đi thẳng vào tầng
    # structured -> normalized dùng chung.
    return extract_normalized_structured_specs(
        product_type=product_type,
        product_subtype=product_subtype,
        structured_specs=structured_specs,
    )


# Ba hàm dưới đây là extractor chính cho từng nhóm thiết bị.
# Mỗi hàm duyệt structured specs, chấm điểm candidate và giữ kết quả tốt nhất
# cho từng field.
def _extract_monitor_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in MONITOR_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_value = normalize_for_spec_match(value)
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")

        if normalized_label in {"display_diagonal", "screen_size"} or "diagonal" in normalized_label_text:
            parsed = _parse_screen_size_inch(value)
            if parsed:
                add("screen_size_inch", value, parsed, source_label=label, priority=100)

        if normalized_label in {"display_resolution", "resolution", "native_resolution", "hd_type"} or "resolution" in normalized_label_text or "hd type" in normalized_label_text:
            parsed = _parse_resolution(value)
            if parsed:
                priority = 100 if _RESOLUTION_PATTERN.search(value) else 70
                add("resolution", value, parsed, source_label=label, priority=priority)

        if "brightness" in normalized_label_text or "luminance" in normalized_label_text:
            parsed = _parse_numeric_value(value, unit_tokens=("nits", "nit", "cd/m", "cd/m2", "cd/m^2"))
            if parsed:
                add("brightness_nits", value, parsed, unit="nits", source_label=label, priority=100)

        if "refresh" in normalized_label_text or normalized_label in {"vertical_frequency", "maximum_refresh_rate"}:
            parsed = _parse_numeric_value(value, unit_tokens=("hz",))
            if parsed:
                add("refresh_rate_hz", value, parsed, unit="Hz", source_label=label, priority=100)

        if "response_time" in normalized_label or normalized_label_text == "response time":
            parsed = _parse_numeric_value(value, unit_tokens=("ms",))
            if parsed:
                add("response_time_ms", value, parsed, unit="ms", source_label=label, priority=100)

        if normalized_label in {"panel_type", "display_technology", "display_type"} or "panel type" in normalized_label_text or "display technology" in normalized_label_text:
            parsed = _parse_panel_type(value)
            if parsed:
                add("panel_type", value, parsed, source_label=label, priority=100)

        if "contrast ratio" in normalized_label_text:
            parsed = _parse_ratio(value)
            if parsed:
                add("contrast_ratio", value, parsed, source_label=label, priority=100)

        if normalized_label in {"aspect_ratio_16", "native_aspect_ratio_16"}:
            parsed = _parse_split_aspect_ratio(label=label, value=value)
            if parsed:
                add("aspect_ratio", f"{label}: {value}", parsed, source_label=label, priority=80)
        elif "aspect ratio" in normalized_label_text:
            parsed = _parse_ratio(value)
            if parsed:
                add("aspect_ratio", value, parsed, source_label=label, priority=100)

        if normalized_label in {"hdmi_ports_quantity", "hdmi_ports"} or normalized_label.startswith("hdmi"):
            parsed = _parse_port_count(value)
            if parsed:
                add("hdmi_ports", value, parsed, unit="ports", source_label=label, priority=100)

        if normalized_label in {"displayports_quantity", "displayport_ports_quantity", "displayport_ports"} or "displayport" in normalized_label_text:
            parsed = _parse_port_count(value)
            if parsed:
                add("displayport_ports", value, parsed, unit="ports", source_label=label, priority=100)

        if "usb c" in normalized_label_text or normalized_label in {"usb_type_c", "usb_c_ports"}:
            parsed = _parse_port_count(value)
            if parsed:
                add("usb_c_ports", value, parsed, unit="ports", source_label=label, priority=100)

        if "vesa" in normalized_label_text or "mount" in normalized_label_text:
            parsed = _parse_vesa_mount(value)
            if parsed:
                add("vesa_mount", value, parsed, source_label=label, priority=90)

        if "touch" in normalized_label_text or normalized_label == "touchscreen":
            parsed = _parse_boolean(value)
            if parsed is not None:
                add("touch_support", value, parsed, source_label=label, priority=100 if parsed == "true" else 80)

        if "ips" in normalized_value or "va" in normalized_value or "tn" in normalized_value or "oled" in normalized_value or "qled" in normalized_value:
            parsed = _parse_panel_type(value)
            if parsed:
                add("panel_type", value, parsed, source_label=label, priority=60)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_camera_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in CAMERA_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_value = normalize_for_spec_match(value)
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")
        normalized_label_hint_text = normalize_for_spec_match(normalized_label).replace("_", " ")
        combined_label_text = normalized_label_text
        if normalized_label_hint_text and normalized_label_hint_text not in combined_label_text:
            combined_label_text = f"{combined_label_text} {normalized_label_hint_text}".strip()
        stream_profile_signal = (
            "stream" in combined_label_text
            or normalized_label.endswith("_60hz")
            or normalized_label.endswith("_50hz")
            or normalized_label in {"mainstream_60hz", "sub_stream_60hz", "third_stream_60hz"}
        )

        if normalized_label in {"image_sensor", "sensor", "optical_sensor_size", "sensor_size", "sensor_type"} or "image sensor" in combined_label_text or combined_label_text == "cam bien":
            parsed = _parse_sensor_format(value)
            if parsed:
                priority = 100 if normalized_label in {"image_sensor", "sensor"} else 80
                add("sensor_format", value, parsed, source_label=label, priority=priority)

        if (
            normalized_label in {"resolution", "max_resolution"}
            or "resolution" in combined_label_text
            or "do phan giai" in combined_label_text
            or any(token in normalized_value for token in ("front camera resolution", "rear camera resolution", "camera resolution"))
            or (stream_profile_signal and any(token in normalized_value for token in ("mp", "1080p", "720p", "4k", "2k", "uhd", "qhd")))
        ):
            parsed = _parse_camera_resolution(value)
            if parsed:
                priority = 100 if "resolution" in combined_label_text or normalized_label in {"resolution", "max_resolution"} else 70
                add("resolution", value, parsed, source_label=label, priority=priority)

        if (
            normalized_label in {"min_illumination", "minimum_illumination", "min_illumination_color", "color", "b_w", "color_night_vision"}
            or "illumination" in combined_label_text
            or "do nhay sang" in combined_label_text
            or "night vision" in combined_label_text
        ):
            parsed = _parse_lux_value(value)
            if parsed:
                priority = 100 if normalized_label in {"min_illumination", "minimum_illumination"} else 80
                add("min_illumination_lux", value, parsed, unit="lux", source_label=label, priority=priority)

        if normalized_label in {"lens_fov", "focal_length", "fixed_focal_length"} or "focal" in combined_label_text or "tieu cu" in combined_label_text or "lens" in combined_label_text:
            parsed = _parse_millimeter_value(value)
            if parsed:
                add("focal_length_mm", value, parsed, unit="mm", source_label=label, priority=90)

        if normalized_label in {"ir_range", "range_ir", "detect_distance", "night_vision_distance", "built_in_ir_led_max_ir_distance"} or combined_label_text.startswith("ir") or "hong ngoai" in combined_label_text or "detect distance" in combined_label_text or "night vision distance" in combined_label_text or "max ir distance" in combined_label_text:
            parsed = _parse_meter_value(value)
            if parsed:
                priority = 100 if normalized_label in {"ir_range", "range_ir", "built_in_ir_led_max_ir_distance"} else 75
                add("ir_range_m", value, parsed, unit="m", source_label=label, priority=priority)

        if normalized_label in {"horizontal_fov", "horizontal_field_of_view", "h_fov"} or "horizontal fov" in combined_label_text or "horizontal field of view" in combined_label_text:
            parsed = _parse_degree_value(value)
            if parsed:
                add("horizontal_fov_deg", value, parsed, unit="deg", source_label=label, priority=95)

        if normalized_label in {"vertical_fov", "vertical_field_of_view", "v_fov"} or "vertical fov" in combined_label_text or "vertical field of view" in combined_label_text:
            parsed = _parse_degree_value(value)
            if parsed:
                add("vertical_fov_deg", value, parsed, unit="deg", source_label=label, priority=95)

        if normalized_label in {"diagonal_fov", "diagonal_field_of_view", "d_fov"} or "diagonal fov" in combined_label_text or "diagonal field of view" in combined_label_text:
            parsed = _parse_degree_value(value)
            if parsed:
                add("diagonal_fov_deg", value, parsed, unit="deg", source_label=label, priority=95)

        if (
            normalized_label in {"memory", "internal_memory", "storage", "card_size", "memory_card_size"}
            or "memory" in combined_label_text
            or "sd card" in normalized_value
            or "micro sd" in normalized_value
            or "microsd" in normalized_value
        ):
            parsed = _parse_capacity_gb(value)
            if parsed:
                priority = 100 if normalized_label in {"memory", "card_size", "memory_card_size"} or "card size" in combined_label_text else 75
                add("storage_capacity_gb", value, parsed, unit="GB", source_label=label, priority=priority)

        if (
            normalized_label in {"frame_rate"}
            or "frame rate" in combined_label_text
            or "toc do khung hinh" in combined_label_text
            or (stream_profile_signal and "fps" in normalized_value)
        ):
            parsed = _parse_fps_value(value)
            if parsed:
                priority = 100 if "frame rate" in combined_label_text or normalized_label == "frame_rate" else 70
                add("frame_rate_fps", value, parsed, unit="fps", source_label=label, priority=priority)

        if (
            normalized_label in {"video_compression", "compression", "video_compression_formats", "video_formats_supported"}
            or "compression" in combined_label_text
            or "encoding" in combined_label_text
            or "chuan nen" in combined_label_text
            or any(token in normalized_value for token in ("h 265", "h 264", "mjpeg", "hevc", "avc"))
        ):
            parsed = _parse_camera_video_compression(value)
            if parsed:
                priority = 100 if normalized_label in {"video_compression", "video_compression_formats"} else 80
                add("video_compression", value, parsed, source_label=label, priority=priority)

        if normalized_label == "wdr" or "wdr" in combined_label_text or "wide dynamic range" in normalized_value or "chong nguoc sang" in combined_label_text:
            parsed = _parse_camera_boolean(value, truthy_tokens=("wdr", "digital wdr", "true", "yes"))
            if parsed is not None:
                add("wdr_support", value, parsed, source_label=label, priority=100 if parsed == "true" else 70)

        if (
            normalized_label in {"audio", "audio_i_o", "built_in_microphone", "built_in_mic", "microphone", "micro", "audio_system"}
            or "audio" in combined_label_text
            or "microphone" in combined_label_text
            or "thu am" in combined_label_text
        ):
            parsed = _parse_camera_boolean(
                value,
                truthy_tokens=("audio", "microphone", "micro", "mic", "built-in microphone", "two-way"),
            )
            if parsed is not None:
                add("audio_function", value, parsed, source_label=label, priority=100 if parsed == "true" else 70)

        if (
            normalized_label in {"protocols", "supported_network_protocols", "network_protocols", "management_protocols"}
            or "protocol" in combined_label_text
            or "giao thuc" in combined_label_text
            or any(normalize_for_spec_match(token) in normalized_value for token in _CAMERA_PROTOCOL_HINTS)
        ):
            parsed = _parse_camera_protocols(value)
            if parsed:
                priority = 100 if normalized_label in {"protocols", "supported_network_protocols"} else 80
                add("protocols", value, parsed, source_label=label, priority=priority)

        if (
            normalized_label in {"poe_standard", "power_source_type", "networking_standards"}
            or "poe" in combined_label_text
            or "power source" in combined_label_text
            or "power over ethernet" in normalized_value
            or "802 3af" in normalized_value
            or "802 3at" in normalized_value
            or "802 3bt" in normalized_value
        ):
            parsed = _parse_camera_boolean(value, truthy_tokens=("poe", "802.3af", "802.3at", "802.3bt", "true", "yes"))
            if parsed is not None:
                add("poe_support", value, parsed, source_label=label, priority=100 if parsed == "true" else 70)

        if normalized_label in {"protection_rating", "international_protection_ip_code"} or "protection" in combined_label_text or "ip67" in normalized_value or "ik10" in normalized_value:
            parsed = _parse_protection_rating(value)
            if parsed:
                add("protection_rating", value, parsed, source_label=label, priority=100)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_server_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in SERVER_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")
        normalized_value = normalize_for_spec_match(value)

        if normalized_label == "cpu" or "processor" in normalized_label_text or normalized_label_text == "cpu":
            parsed = _parse_cpu_model(value)
            if parsed:
                priority = 100 if "model" in normalized_label_text or normalized_label == "cpu" else 70
                add("cpu_model", value, parsed, source_label=label, priority=priority)
        elif normalized_label == "supported":
            parsed_cpu = _parse_server_cpu_from_blob(value)
            if parsed_cpu:
                add("cpu_model", value, parsed_cpu, source_label=label, priority=55)

        if normalized_label == "memory" or "memory" in normalized_label_text or normalized_label_text == "ram":
            if "maximum internal memory" in normalized_label_text or "supported memory" in normalized_label_text:
                pass
            else:
                parsed = _parse_capacity_gb(value)
                if parsed:
                    add("memory_ram_gb", value, parsed, unit="GB", source_label=label, priority=100)

        if (
            normalized_label in {"storage_capacity", "hard_disks"}
            or normalized_label_text in {"storage capacity", "hard disks", "storage media"}
            or "storage capacity" in normalized_label_text
            or "storage" in normalized_label_text
            or normalized_label_text in {"ssd", "hdd", "nvme"}
        ):
            parsed_capacity = _parse_capacity_gb(value)
            if parsed_capacity:
                priority = 100 if "total storage capacity" in normalized_label_text or normalized_label == "storage_capacity" else 70
                add("storage_capacity_gb", value, parsed_capacity, unit="GB", source_label=label, priority=priority)
            parsed_type = _parse_storage_type(value)
            if parsed_type:
                type_priority = 100 if "storage media" in normalized_label_text else 80
                add("storage_type", value, parsed_type, source_label=label, priority=type_priority)
        elif normalized_label == "supported":
            parsed_type = _parse_storage_type(value)
            if parsed_type:
                add("storage_type", value, parsed_type, source_label=label, priority=55)

        if normalized_label == "form_factor" or "form factor" in normalized_label_text or "chassis type" in normalized_label_text or "rack" in normalized_value or "tower" in normalized_value:
            parsed = _parse_form_factor(value)
            if parsed:
                add("form_factor", value, parsed, source_label=label, priority=100)

        if normalized_label == "power" or "power" in normalized_label_text:
            parsed = _parse_power_watts(value)
            if parsed:
                add("power_supply_w", value, parsed, unit="W", source_label=label, priority=100)

        if normalized_label == "window" or "operating system" in normalized_label_text or normalized_label_text == "os":
            parsed = _parse_operating_system(value)
            if parsed:
                add("operating_system", value, parsed, source_label=label, priority=100)

        if normalized_label == "warranty" or "warranty" in normalized_label_text or "bao hanh" in normalized_label_text:
            parsed = _parse_warranty_months(value)
            if parsed:
                add("warranty_months", value, parsed, unit="months", source_label=label, priority=100)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_computer_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in COMPUTER_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}
    cpu_family_value = ""
    cpu_family_source_label: str | None = None
    cpu_model_value = ""
    cpu_model_source_label: str | None = None

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")
        normalized_value = normalize_for_spec_match(value)

        if _is_computer_cpu_label(
            normalized_label=normalized_label,
            normalized_label_text=normalized_label_text,
        ):
            parsed = _parse_computer_cpu_value(
                value,
                normalized_label=normalized_label,
                normalized_label_text=normalized_label_text,
            )
            if parsed:
                if normalized_label == "processor_family" or "family" in normalized_label_text:
                    cpu_family_value = parsed
                    cpu_family_source_label = label
                if normalized_label in {"processor_model", "cpu"} or "model" in normalized_label_text:
                    cpu_model_value = parsed
                    cpu_model_source_label = label
                priority = 100 if normalized_label in {"processor_model", "cpu"} or "model" in normalized_label_text else 80
                add("cpu_model", value, parsed, source_label=label, priority=priority)

        if normalized_label in {"memory", "internal_memory"} or normalized_label_text == "ram" or "memory" in normalized_label_text:
            if "maximum internal memory" in normalized_label_text or "memory slots" in normalized_label_text or "memory layout" in normalized_label_text:
                pass
            else:
                parsed = _parse_capacity_gb(value)
                if parsed:
                    add("memory_ram_gb", value, parsed, unit="GB", source_label=label, priority=100)

        if (
            normalized_label in {"storage_capacity", "total_storage_capacity", "total_ssds_capacity", "ssd_capacity", "hdd_capacity", "capacity"}
            or "storage capacity" in normalized_label_text
            or normalized_label_text in {"storage media", "storage", "ssd", "hdd", "nvme"}
        ):
            parsed_capacity = _parse_capacity_gb(value)
            if parsed_capacity:
                priority = 100 if normalized_label in {"storage_capacity", "total_storage_capacity"} or "total storage" in normalized_label_text else 80
                add("storage_capacity_gb", value, parsed_capacity, unit="GB", source_label=label, priority=priority)
            parsed_type = _parse_storage_type(value)
            if parsed_type:
                type_priority = 100 if normalized_label_text == "storage media" else 80
                add("storage_type", value, parsed_type, source_label=label, priority=type_priority)
        elif normalized_label in {"internal", "drive_bays_external"}:
            parsed_type = _parse_storage_type(value)
            if parsed_type:
                add("storage_type", value, parsed_type, source_label=label, priority=55)

        if (
            normalized_label in {"graphics", "on_board_graphics_card_model", "discrete_graphics_card_model", "integrated", "discrete"}
            or "graphics" in normalized_label_text
            or normalized_label_text == "gpu"
        ):
            parsed = _parse_graphics_model(value)
            if parsed:
                priority = 100 if "graphics card model" in normalized_label_text or normalized_label in {"on_board_graphics_card_model", "discrete_graphics_card_model"} else 70
                add("graphics_model", value, parsed, source_label=label, priority=priority)

        if normalized_label in {"window", "operating_system_installed", "operating_system"} or "operating system" in normalized_label_text or normalized_label_text == "os":
            parsed = _parse_operating_system(value)
            if parsed:
                add("operating_system", value, parsed, source_label=label, priority=100)

        if (
            normalized_label in {"form_factor", "chassis_type", "product_type", "type"}
            or "form factor" in normalized_label_text
            or "chassis type" in normalized_label_text
            or "product type" in normalized_label_text
            or any(token in normalized_value for token in ("desktop", "tower", "mini pc", "mini computer", "all in one", "all-in-one", "sff", "cff", "nuc"))
        ):
            parsed = _parse_form_factor(value)
            if parsed:
                priority = 100 if normalized_label in {"form_factor", "chassis_type", "product_type"} else 70
                add("form_factor", value, parsed, source_label=label, priority=priority)

        if normalized_label == "power" or "power supply" in normalized_label_text or normalized_label_text == "power":
            parsed = _parse_power_watts(value)
            if parsed:
                add("power_supply_w", value, parsed, unit="W", source_label=label, priority=100)

    combined_cpu = _combine_cpu_family_and_model(
        family_value=cpu_family_value,
        model_value=cpu_model_value,
    )
    if cpu_family_value and cpu_model_value and combined_cpu:
        add(
            "cpu_model",
            combined_cpu,
            combined_cpu,
            source_label=cpu_model_source_label or cpu_family_source_label,
            priority=110,
        )

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def extract_cpu_model_from_datasheet_text(*, product_type: str | None, raw_text: str | None) -> str:
    normalized_type = normalize_for_spec_match(product_type or "")
    payload = str(raw_text or "").strip()
    if not payload:
        return ""
    if normalized_type == "computer":
        return _parse_computer_cpu_from_blob(payload)
    if normalized_type == "server":
        return _parse_server_cpu_from_blob(payload)
    return ""


def _extract_video_converter_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in VIDEO_CONVERTER_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")

        if normalized_label == "ethernet_wavelength" or "wavelength" in normalized_label_text:
            parsed = _parse_wavelength_nm(value)
            if parsed:
                add("wavelength_nm", value, parsed, unit="nm", source_label=label, priority=100)

        if normalized_label in {"maximum_data_transfer_rate", "rate"} or "data transfer rate" in normalized_label_text:
            parsed = _parse_data_rate_mbps(value)
            if parsed:
                add("data_rate_mbps", value, parsed, unit="Mbit/s", source_label=label, priority=100)

        if normalized_label in {"interface_type", "form_factor", "type"} or "interface type" in normalized_label_text or normalized_label_text == "interface":
            parsed = _parse_compact_text(value)
            if parsed:
                priority = 100 if normalized_label in {"interface_type", "form_factor"} else 70
                add("interface_type", value, parsed, source_label=label, priority=priority)

        if normalized_label == "fiber_optic_connector" or "connector" in normalized_label_text:
            parsed = _parse_compact_text(value)
            if parsed:
                add("connector_type", value, parsed, source_label=label, priority=100)

        if normalized_label == "maximum_transfer_distance" or "transfer distance" in normalized_label_text:
            parsed = _parse_distance_m(value)
            if parsed:
                add("max_distance_m", value, parsed, unit="m", source_label=label, priority=100)

        if normalized_label in {"ethernet_interface_type", "ethernet_lan"} or "ethernet interface" in normalized_label_text or normalized_label_text == "ethernet lan":
            parsed = _parse_compact_text(value)
            if parsed:
                add("ethernet_interface", value, parsed, source_label=label, priority=100)

        if normalized_label == "sfp_transceiver_type" or "transceiver type" in normalized_label_text:
            parsed = _parse_compact_text(value)
            if parsed:
                add("transceiver_type", value, parsed, source_label=label, priority=100)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_storage_device_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in STORAGE_DEVICE_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")

        if (
            normalized_label in {
                "video_input_channels",
                "maximum_number_of_ip_cameras",
                "max_number_of_cameras",
            }
            or "video input channels" in normalized_label_text
            or "ip video input" in normalized_label_text
            or "number of cameras" in normalized_label_text
        ):
            parsed = _parse_channel_count(value)
            if parsed:
                priority = 100 if "video input channels" in normalized_label_text or normalized_label == "video_input_channels" else 85
                add("ip_camera_input_channels", value, parsed, unit="channels", source_label=label, priority=priority)

        if normalized_label in {"incoming", "incoming_bandwidth"} or "incoming bandwidth" in normalized_label_text or normalized_label_text == "incoming":
            parsed = _parse_data_rate_mbps(value)
            if parsed:
                add("incoming_bandwidth_mbps", value, parsed, unit="Mbit/s", source_label=label, priority=100)

        if normalized_label in {"outgoing", "outgoing_bandwidth"} or "outgoing bandwidth" in normalized_label_text or normalized_label_text == "outgoing":
            parsed = _parse_data_rate_mbps(value)
            if parsed:
                add("outgoing_bandwidth_mbps", value, parsed, unit="Mbit/s", source_label=label, priority=100)

        if normalized_label in {"frame_rate_ntsc", "frame_rate", "pal", "ntsc"} or "frame rate" in normalized_label_text or normalized_label_text in {"pal", "ntsc"}:
            parsed = _parse_fps_value(value)
            if parsed:
                priority = 100 if normalized_label in {"frame_rate_ntsc", "frame_rate"} else 90
                add("frame_rate_fps", value, parsed, unit="fps", source_label=label, priority=priority)

        if (
            normalized_label in {"hdmi", "hdmi_1", "hdmi2", "hdmi3", "hdmi4", "vga", "vga_1", "main_output"}
            or normalized_label_text.startswith("hdmi")
            or normalized_label_text.startswith("vga")
            or "main output" in normalized_label_text
            or "aux output" in normalized_label_text
        ):
            parsed = _parse_resolution(value)
            if parsed:
                priority = 100 if normalized_label in {"hdmi", "hdmi_1", "hdmi2", "hdmi3", "hdmi4"} else 90 if normalized_label in {"vga", "vga_1"} else 70
                add("max_output_resolution", value, parsed, source_label=label, priority=priority)

        if normalized_label in {"raid", "raid_levels", "raid_support"} or "raid" in normalized_label_text:
            parsed = _parse_raid_support(value)
            if parsed:
                add("raid_support", value, parsed, source_label=label, priority=100)

        if normalized_label in {
            "storage_capacity",
            "total_installed_storage_capacity",
            "hdd_capacity",
            "maximum_storage_capacity",
            "capacity",
            "pb_capacity",
            "ssd_capacity",
        } or "storage capacity" in normalized_label_text:
            parsed = _parse_capacity_gb(value)
            if parsed:
                priority = (
                    100
                    if normalized_label in {"storage_capacity", "total_installed_storage_capacity", "hdd_capacity", "maximum_storage_capacity"}
                    else 90
                    if normalized_label == "ssd_capacity"
                    else 75
                )
                add("storage_capacity_gb", value, parsed, unit="GB", source_label=label, priority=priority)

        if (
            normalized_label in {"interface", "supported_storage_drive_interfaces", "usb", "hdd_interface", "usb_connector", "usb_version"}
            or "interface" in normalized_label_text
            or normalized_label_text.startswith("usb")
        ):
            parsed = _parse_storage_interface(f"{label} {value}")
            if parsed:
                priority = (
                    100
                    if normalized_label == "supported_storage_drive_interfaces"
                    else 90
                    if normalized_label == "interface"
                    else 80
                    if normalized_label == "usb_connector"
                    else 70
                )
                add("interface_type", value, parsed, source_label=label, priority=priority)

        if normalized_label in {"hdd_size", "storage_drive_size", "storage_drive_sizes", "ssd_form_factor"} or "drive size" in normalized_label_text or "form factor" in normalized_label_text:
            parsed = _parse_drive_form_factor(value)
            if parsed:
                priority = 100 if normalized_label in {"hdd_size", "storage_drive_size", "storage_drive_sizes"} else 95 if normalized_label == "ssd_form_factor" else 70
                add("drive_form_factor", value, parsed, source_label=label, priority=priority)

        if normalized_label == "hdd_speed" or "rpm" in normalized_label_text or "speed" == normalized_label_text:
            parsed = _parse_rpm_value(value)
            if parsed:
                add("spindle_speed_rpm", value, parsed, unit="RPM", source_label=label, priority=100)

        if normalized_label in {"data_transfer_rate", "speed", "size", "read_speed", "write_speed"} or "data transfer rate" in normalized_label_text:
            parsed = _parse_data_rate_mbps(value)
            if parsed:
                priority = 100 if normalized_label == "data_transfer_rate" else 80 if normalized_label == "read_speed" else 75 if normalized_label == "write_speed" else 65
                add("data_rate_mbps", value, parsed, unit="Mbit/s", source_label=label, priority=priority)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_cable_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in CABLE_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")

        if normalized_label == "connector_1" or normalized_label_text == "connector 1":
            parsed = _parse_connector_name(value)
            if parsed:
                add("connector_1", value, parsed, source_label=label, priority=100)
        elif normalized_label == "fiber_optic_connector" or "connector" in normalized_label_text:
            parsed = _parse_connector_name(value)
            if parsed:
                add("connector_1", value, parsed, source_label=label, priority=70)

        if normalized_label == "connector_2" or normalized_label_text == "connector 2":
            parsed = _parse_connector_name(value)
            if parsed:
                add("connector_2", value, parsed, source_label=label, priority=100)

        if normalized_label == "cable_length" or normalized_label_text == "cable length" or normalized_label == "length":
            parsed = _parse_distance_m(value)
            if parsed:
                priority = 100 if normalized_label == "cable_length" else 70
                add("cable_length_m", value, parsed, unit="m", source_label=label, priority=priority)

        if normalized_label in {"data_transfer_rate", "maximum_data_transfer_rate", "rate", "transfer_rate"} or "data transfer rate" in normalized_label_text:
            parsed = _parse_data_rate_mbps(value)
            if parsed:
                priority = 100 if normalized_label in {"data_transfer_rate", "maximum_data_transfer_rate"} else 70
                add("data_rate_mbps", value, parsed, unit="Mbit/s", source_label=label, priority=priority)

        if normalized_label == "cable_type" or normalized_label_text == "cable type":
            parsed = _parse_cable_type(value)
            if parsed:
                add("cable_type", value, parsed, source_label=label, priority=100)
        elif normalized_label in {"interface_type", "form_factor", "type"} or normalized_label_text in {"interface type", "form factor", "type"}:
            parsed = _parse_cable_type(value)
            if parsed:
                add("cable_type", value, parsed, source_label=label, priority=65)

        if normalized_label == "ethernet_interface_type" or "ethernet interface" in normalized_label_text:
            parsed = _parse_compact_text(value)
            if parsed:
                add("ethernet_interface", value, parsed, source_label=label, priority=100)

        if normalized_label == "awg_wire_size" or "awg" in normalized_label_text:
            parsed = _parse_awg_wire_size(value)
            if parsed:
                add("awg_wire_size", value, parsed, source_label=label, priority=100)

        if normalized_label == "cable_standard" or "cable standard" in normalized_label_text:
            parsed = _parse_compact_text(value)
            if parsed:
                add("cable_standard", value, parsed, source_label=label, priority=100)

        if normalized_label == "cable_shielding" or "shielding" in normalized_label_text:
            parsed = _parse_compact_text(value)
            if parsed:
                add("cable_shielding", value, parsed, source_label=label, priority=100)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _extract_network_switch_normalized_specs(structured_specs: list[dict[str, str]]) -> list[NormalizedDatasheetSpecEntry]:
    field_defs = {item.field_name: item for item in NETWORK_SWITCH_NORMALIZED_SPEC_FIELDS}
    best: dict[str, tuple[int, NormalizedDatasheetSpecEntry]] = {}

    def add(field_name: str, raw_value: str, normalized_value: str, *, unit: str | None = None, source_label: str | None = None, priority: int = 10) -> None:
        definition = field_defs[field_name]
        entry = NormalizedDatasheetSpecEntry(
            field_name=definition.field_name,
            display_label=definition.display_label,
            value=str(raw_value).strip(),
            normalized_value=str(normalized_value).strip(),
            value_kind=definition.value_kind,
            comparator=definition.comparator,
            unit=unit or definition.canonical_unit,
            source_label=source_label or None,
            required=definition.required,
        )
        existing = best.get(field_name)
        if existing is None or priority > existing[0]:
            best[field_name] = (priority, entry)

    for item in structured_specs:
        label = str(item.get("label") or "").strip()
        value = str(item.get("value") or "").strip()
        normalized_label = str(item.get("normalized_label") or "").strip()
        if not label or not value:
            continue
        normalized_label_text = normalize_for_spec_match(label).replace("_", " ")
        normalized_value = normalize_for_spec_match(value)

        if (
            normalized_label in {
                "ethernet_ports_quantity",
                "basic_switching_rj_45_ethernet_ports_quantity",
                "serial_ports_quantity",
                "sfp_module_slots_quantity",
                "sfp_module_slots_quantity",
                "installed_sfp_modules_quantity",
                "installed_sfp_module_quantity",
            }
            or "ethernet ports quantity" in normalized_label_text
            or "serial ports quantity" in normalized_label_text
            or "ethernet ports quantity" in normalized_value
        ):
            parsed = _parse_switch_port_count(value)
            if parsed:
                priority = 100 if normalized_label == "basic_switching_rj_45_ethernet_ports_quantity" else 85
                if normalized_label in {"sfp_module_slots_quantity", "sfp_module_slots_quantity", "installed_sfp_modules_quantity", "installed_sfp_module_quantity"}:
                    priority = 60
                add("port_count", value, parsed, unit="ports", source_label=label, priority=priority)

        if (
            normalized_label in {"switching_capacity", "capacity"}
            or "switching capacity" in normalized_label_text
            or ("switching" in normalized_label_text and "capacity" in normalized_value)
            or (normalized_label == "capacity" and any(token in normalized_value for token in ("gbit/s", "gbps", "mbit/s", "mbps", "tbit/s", "tbps")))
        ):
            parsed = _parse_data_rate_mbps(value)
            if parsed:
                add("switching_capacity_mbps", value, parsed, unit="Mbit/s", source_label=label, priority=100)

        if (
            normalized_label in {"poe", "poe_standard", "power_over_ethernet", "networking_standards"}
            or "poe" in normalized_label_text
            or "power over ethernet" in normalized_label_text
            or any(token in normalized_value for token in ("poe", "802 3af", "802 3at", "802 3bt"))
        ):
            parsed = _parse_camera_boolean(value, truthy_tokens=("poe", "802.3af", "802.3at", "802.3bt", "true", "yes"))
            if parsed:
                add("poe_support", value, parsed, source_label=label, priority=100 if parsed == "true" else 70)
            if poe_standard := _parse_poe_standard(value):
                add("poe_standard", value, poe_standard, source_label=label, priority=100)

        if (
            normalized_label in {"uplink_ports", "uplink_ports_quantity", "uplink_port_count"}
            or "uplink port" in normalized_label_text
            or "combo port" in normalized_label_text
        ):
            parsed = _parse_switch_port_count(value)
            if parsed:
                add("uplink_port_count", value, parsed, unit="ports", source_label=label, priority=100)

        if (
            normalized_label in {"uplink_speed", "uplink_rate", "sfp_speed", "uplink_port_speed"}
            or "uplink speed" in normalized_label_text
            or "sfp speed" in normalized_label_text
        ):
            parsed = _parse_network_rate_mbps(value)
            if parsed:
                add("uplink_speed_mbps", value, parsed, unit="Mbit/s", source_label=label, priority=100)

        if (
            normalized_label in {"poe_power_budget", "power_budget", "poe_budget"}
            or "power budget" in normalized_label_text
            or "poe budget" in normalized_label_text
        ):
            parsed = _parse_power_watts(value)
            if parsed:
                add("poe_power_budget_w", value, parsed, unit="W", source_label=label, priority=100)

        if normalized_label in {"mac_address_table", "mac_addresses_per_system"} or "mac address table" in normalized_label_text:
            parsed = _parse_plain_integer(value)
            if parsed:
                add("mac_table_entries", value, parsed, unit="entries", source_label=label, priority=100)

        if (
            normalized_label in {"switch_layer", "switch_type"}
            or normalized_label_text == "switch layer"
            or normalized_label_text == "switch type"
            or "switch type" in normalized_value
            or "layer 3 routing" in normalized_value
            or "virtual chassis" in normalized_value
            or "managed l2" in normalized_value
            or "managed l3" in normalized_value
            or "unmanaged" in normalized_value
        ):
            parsed = _parse_switch_layer(f"{label} {value}")
            if parsed:
                priority = 80
                if normalized_label == "switch_layer" or normalized_label_text == "switch layer":
                    priority = 100
                elif "layer 3 routing" in normalized_value or parsed == "L3":
                    priority = 95
                elif parsed == "L2/L3":
                    priority = 90
                add("switch_layer", value, parsed, source_label=label, priority=priority)

    ordered = [field_defs[field].field_name for field in field_defs]
    return [best[field][1] for field in ordered if field in best]


def _parse_screen_size_inch(value: str) -> str:
    # Ưu tiên inch; nếu datasheet cho cm thì đổi sang inch để chuẩn hóa.
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""
    inch_match = re.search(r"(\d{1,3}(?:[.,]\d+)?)\s*(?:inch|in\b|\"|″)", compact, re.IGNORECASE)
    if inch_match:
        return _normalize_decimal(inch_match.group(1))
    cm_match = re.search(r"(\d{2,3}(?:[.,]\d+)?)\s*cm\b", compact, re.IGNORECASE)
    if cm_match:
        cm_value = float(cm_match.group(1).replace(",", "."))
        inches = round(cm_value / 2.54, 1)
        return _normalize_decimal(str(inches))
    return ""


def _parse_resolution(value: str) -> str:
    # Chấp nhận cả dạng 1920 x 1080 và tên thương mại như FHD/UHD.
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""
    match = _RESOLUTION_PATTERN.search(compact)
    if match:
        return f"{match.group('width')} x {match.group('height')}"
    lowered = normalize_for_spec_match(compact)
    for token, canonical in _RESOLUTION_NAME_MAP.items():
        if token in lowered:
            return canonical
    return ""


def _parse_camera_resolution(value: str) -> str:
    parsed = _parse_resolution(value)
    if parsed:
        if _MEGAPIXEL_PATTERN.fullmatch(parsed):
            return re.sub(r"(?P<number>\d)(?P<unit>MP)\b", r"\g<number> \g<unit>", parsed.upper().replace(" ", ""))
        return parsed
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = _MEGAPIXEL_PATTERN.search(compact)
    if not match:
        return ""
    return re.sub(r"(?P<number>\d)(?P<unit>MP)\b", r"\g<number> \g<unit>", match.group(0).upper().replace(" ", ""))


def _parse_numeric_value(value: str, *, unit_tokens: tuple[str, ...]) -> str:
    # Helper chung cho các field số có đơn vị đi kèm.
    compact = normalize_for_spec_match(value)
    if not compact:
        return ""
    if unit_tokens:
        for token in unit_tokens:
            token_pattern = re.escape(normalize_for_spec_match(token))
            match = re.search(rf"(\d+(?:[.,]\d+)?)\s*{token_pattern}", compact)
            if match:
                return _normalize_decimal(match.group(1))
    generic = _NUMBER_PATTERN.search(compact)
    if generic:
        return _normalize_decimal(generic.group(0))
    return ""


def _parse_sensor_format(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    parenthesized_match = re.search(r"\((?P<ratio>\d+\s*/\s*\d+(?:[.,]\d+)?\s*(?:\"|”|inch|in)?)\)", compact, re.IGNORECASE)
    if parenthesized_match:
        output = parenthesized_match.group("ratio").replace("”", '"')
        if not any(token in output.lower() for token in ('"', "inch", "in")):
            output = f'{output}"'
        return output.replace(" ", "")
    match = _SENSOR_PATTERN.search(compact)
    if match:
        output = match.group(0).replace("”", '"')
        if not any(token in output.lower() for token in ('"', "inch", "in")):
            output = f'{output}"'
        return output.replace(" ", "")
    normalized = normalize_for_spec_match(compact)
    for token in ("progressive scan cmos", "back illuminated cmos", "cmos", "ccd", "exmor", "mos"):
        if token in normalized:
            return token.upper() if token in {"cmos", "ccd", "mos"} else token.title()
    return ""


def _parse_lux_value(value: str) -> str:
    # Lấy mức lux nhỏ nhất hợp lệ để ưu tiên độ nhạy sáng tốt hơn.
    numeric_values: list[float] = []
    for match in _LUX_PATTERN.finditer(value or ""):
        try:
            numeric_values.append(float(match.group(1).replace(",", ".")))
        except ValueError:
            continue
    if not numeric_values:
        return ""
    positive_values = [item for item in numeric_values if item > 0]
    target = min(positive_values) if positive_values else min(numeric_values)
    if 0 < target < 0.001:
        return f"{target:.4f}".rstrip("0").rstrip(".")
    return _normalize_decimal(str(target))


def _parse_millimeter_value(value: str) -> str:
    match = _MM_PATTERN.search(value or "")
    if not match:
        return ""
    return _normalize_decimal(match.group(1))


def _parse_meter_value(value: str) -> str:
    # Với khoảng IR, chọn giá trị lớn nhất vì đó là tầm hỗ trợ tối đa.
    numeric_values: list[float] = []
    for match in _METER_PATTERN.finditer(value or ""):
        try:
            numeric_values.append(float(match.group(1).replace(",", ".")))
        except ValueError:
            continue
    if not numeric_values:
        return ""
    return _normalize_decimal(str(max(numeric_values)))


def _parse_degree_value(value: str) -> str:
    match = _DEGREE_PATTERN.search(value or "")
    if match:
        return _normalize_decimal(match.group(1))
    return _parse_numeric_value(value, unit_tokens=())


def _parse_fps_value(value: str) -> str:
    match = _FPS_PATTERN.search(value or "")
    if match:
        return _normalize_decimal(match.group(1))
    return _parse_numeric_value(value, unit_tokens=())


def _parse_camera_video_compression(value: str) -> str:
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _VIDEO_COMPRESSION_TOKEN_PATTERN.finditer(value or ""):
        raw_token = re.sub(r"\s+", "", match.group(0).upper())
        canonical = {
            "H265": "H.265",
            "H265+": "H.265+",
            "H264": "H.264",
            "H264+": "H.264+",
            "MJPEG": "MJPEG",
            "M-JPEG": "M-JPEG",
            "HEVC": "HEVC",
            "AVC": "AVC",
        }.get(raw_token, raw_token)
        if canonical in seen:
            continue
        seen.add(canonical)
        tokens.append(canonical)
    return ", ".join(tokens)


def _parse_camera_protocols(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip(" ,;.")
    if not compact:
        return ""
    normalized = normalize_for_spec_match(compact)
    if not any(normalize_for_spec_match(token) in normalized for token in _CAMERA_PROTOCOL_HINTS):
        return ""
    return compact


def _parse_ratio(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = _RATIO_PATTERN.search(compact)
    return match.group(0).replace(" ", "") if match else ""


def _parse_split_aspect_ratio(*, label: str, value: str) -> str:
    normalized_label = normalize_for_spec_match(label)
    label_match = re.search(r"(\d{1,2})(?:\D*)$", normalized_label)
    value_match = re.search(r"(\d{1,2})", value or "")
    if not label_match or not value_match:
        return ""
    return f"{label_match.group(1)}:{value_match.group(1)}"


def _parse_panel_type(value: str) -> str:
    lowered = normalize_for_spec_match(value)
    for token in _PANEL_TYPE_TOKENS:
        if token in lowered:
            return token.upper() if token != "oled" else "OLED"
    return ""


def _parse_port_count(value: str) -> str:
    compact = normalize_for_spec_match(value)
    if not compact:
        return ""
    if compact in {"yes", "supported"}:
        return "1"
    match = _NUMBER_PATTERN.search(compact)
    return _normalize_decimal(match.group(0)) if match else ""


def _parse_vesa_mount(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = _VESA_PATTERN.search(compact)
    if match:
        return match.group(0).replace("×", "x")
    return ""


def _parse_boolean(value: str) -> str | None:
    lowered = normalize_for_spec_match(value)
    if any(token in lowered for token in _TRUE_TOKENS):
        return "true"
    if any(token in lowered for token in _FALSE_TOKENS):
        return "false"
    return None


def _parse_camera_boolean(value: str, *, truthy_tokens: tuple[str, ...]) -> str | None:
    parsed = _parse_boolean(value)
    if parsed is not None:
        return parsed
    lowered = normalize_for_spec_match(value)
    if any(normalize_for_spec_match(token) in lowered for token in truthy_tokens):
        return "true"
    if _DB_PATTERN.search(value or ""):
        return "true"
    return None


def _parse_protection_rating(value: str) -> str:
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _PROTECTION_TOKEN_PATTERN.finditer(value or ""):
        token = match.group(0).upper()
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return ", ".join(tokens)


def _parse_cpu_model(value: str) -> str:
    compact = _clean_cpu_candidate_text(value)
    if not compact:
        return ""
    normalized = normalize_for_spec_match(compact)
    if not normalized:
        return ""
    if _CPU_FREQUENCY_ONLY_PATTERN.fullmatch(normalized):
        return ""
    if not (_CPU_SIGNAL_PATTERN.search(normalized) or _CPU_MODEL_TOKEN_PATTERN.search(normalized)):
        return ""
    return compact


def _parse_computer_cpu_from_blob(value: str) -> str:
    source_text = str(value or "")
    compact = re.sub(r"\s+", " ", source_text).strip()
    if not compact:
        return ""

    family_match = _CPU_FAMILY_LINE_PATTERN.search(compact)
    model_match = _CPU_MODEL_LINE_PATTERN.search(compact)
    family_value = _parse_cpu_model(family_match.group("value")) if family_match else ""
    model_value = _parse_cpu_model(model_match.group("value")) if model_match else ""
    combined = _combine_cpu_family_and_model(family_value=family_value, model_value=model_value)
    if combined:
        return combined

    distinct_model_tokens = _extract_distinct_cpu_model_tokens(source_text)
    ambiguous_catalog_sheet = len(distinct_model_tokens) >= 4

    line_candidate = _extract_computer_cpu_from_lines(
        source_text,
        max_nonempty_lines=2 if ambiguous_catalog_sheet else None,
    )
    if line_candidate:
        return line_candidate
    if ambiguous_catalog_sheet:
        return ""

    blob_match = _CPU_BLOB_PATTERN.search(compact)
    if not blob_match:
        return ""
    output = blob_match.group(1).strip(" ,.;:")
    output = _CPU_BLOB_STOP_PATTERN.split(output, maxsplit=1)[0].strip(" ,.;:")
    return _parse_cpu_model(output)


def _is_computer_cpu_label(*, normalized_label: str, normalized_label_text: str) -> bool:
    if normalized_label in {"cpu", "processor_model", "processor_family"} or normalized_label_text == "cpu":
        return True
    if "processor" not in normalized_label_text:
        return False
    return not any(term in normalized_label_text for term in _COMPUTER_CPU_LABEL_EXCLUDE_TERMS)


def _parse_computer_cpu_value(
    value: str,
    *,
    normalized_label: str,
    normalized_label_text: str,
) -> str:
    if normalized_label in {"processor_model", "processor_family"} or "model" in normalized_label_text or "family" in normalized_label_text:
        parsed = _parse_cpu_model(value)
        if parsed:
            return parsed
    return _parse_computer_cpu_from_blob(value) or _parse_cpu_model(value)


def _combine_cpu_family_and_model(*, family_value: str, model_value: str) -> str:
    family = str(family_value or "").strip()
    model = str(model_value or "").strip()
    if family and model:
        normalized_family = normalize_for_spec_match(family)
        normalized_model = normalize_for_spec_match(model)
        if normalized_model and normalized_model in normalized_family:
            return family
        return f"{family} {model}".strip()
    return family or model


def _clean_cpu_candidate_text(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""
    compact = _CPU_LEADING_BULLET_PATTERN.sub("", compact).strip()
    compact = _CPU_TRAILING_STOP_PATTERN.sub("", compact).strip(" ,.;:")
    compact = re.sub(r"\bprocessor\d*\b$", "", compact, flags=re.IGNORECASE).strip(" ,.;:")
    compact = re.sub(r"\bwith\b$", "", compact, flags=re.IGNORECASE).strip(" ,.;:")
    return compact


def _extract_distinct_cpu_model_tokens(value: str) -> tuple[str, ...]:
    normalized = normalize_for_spec_match(value)
    if not normalized:
        return ()
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _CPU_MODEL_TOKEN_PATTERN.finditer(normalized):
        token = match.group(0).lower()
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return tuple(tokens)


def _extract_computer_cpu_from_lines(value: str, *, max_nonempty_lines: int | None = None) -> str:
    fallback_family = ""
    nonempty_line_count = 0
    for raw_line in str(value or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line or "").strip()
        if not line:
            continue
        nonempty_line_count += 1
        if max_nonempty_lines is not None and nonempty_line_count > max_nonempty_lines:
            break
        normalized_line = normalize_for_spec_match(line)
        if not normalized_line:
            continue

        if normalized_line.startswith("processor family"):
            family_match = _CPU_FAMILY_LINE_PATTERN.search(line)
            parsed_family = _parse_cpu_model(family_match.group("value")) if family_match else ""
            if parsed_family and not fallback_family:
                fallback_family = parsed_family
            continue

        if normalized_line.startswith("processor model"):
            model_match = _CPU_MODEL_LINE_PATTERN.search(line)
            parsed_model = _parse_cpu_model(model_match.group("value")) if model_match else ""
            if parsed_model:
                return _combine_cpu_family_and_model(family_value=fallback_family, model_value=parsed_model)
            continue

        if any(term in normalized_line for term in _COMPUTER_CPU_GENERIC_LINE_TERMS):
            continue
        if not (_CPU_SIGNAL_PATTERN.search(normalized_line) and _CPU_MODEL_TOKEN_PATTERN.search(normalized_line)):
            continue

        blob_match = _CPU_BLOB_PATTERN.search(line)
        candidate = blob_match.group(1) if blob_match else line
        candidate = _CPU_BLOB_STOP_PATTERN.split(candidate, maxsplit=1)[0].strip(" ,.;:")
        parsed_candidate = _parse_cpu_model(candidate)
        if parsed_candidate and _CPU_MODEL_TOKEN_PATTERN.search(normalize_for_spec_match(parsed_candidate)):
            return parsed_candidate

    return fallback_family


def _parse_server_cpu_from_blob(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""
    match = re.search(
        r"((?:Intel(?:®)?|AMD)\s+(?:Xeon(?:\s+\w+)?|Core(?:™)?\s+i[3579]|Celeron(?:®)?|Pentium(?:®)?|Atom|EPYC|Ryzen(?:\s+\w+)?)[^\"]{0,120})",
        compact,
        re.IGNORECASE,
    )
    if not match:
        return ""
    output = match.group(1).strip(" ,\"")
    output = re.split(r"\b(?:Intel\s+UHD\s+Graphics|AMD\s+Radeon|Ethernet\s+LAN|DHCP\s+server|Cooling)\b", output, maxsplit=1)[0]
    output = re.sub(r"\s+", " ", output).strip(" ,\"")
    return output


def _parse_capacity_gb(value: str) -> str:
    # Hỗ trợ cả cụm kiểu "2 x 1 TB" lẫn giá trị đơn lẻ.
    compact = re.sub(r"\s+", " ", value or "").strip()
    if not compact:
        return ""

    total_gb = 0.0
    matched = False
    for match in _MULTIPLIED_CAPACITY_PATTERN.finditer(compact):
        try:
            count = float(match.group(1))
            amount = float(match.group(2).replace(",", "."))
        except ValueError:
            continue
        total_gb += count * _capacity_to_gb(amount, match.group(3))
        matched = True

    if not matched:
        unit_matches = list(_CAPACITY_PATTERN.finditer(compact))
        if not unit_matches:
            return ""
        if len(unit_matches) == 1:
            amount = float(unit_matches[0].group(1).replace(",", "."))
            total_gb = _capacity_to_gb(amount, unit_matches[0].group(2))
        else:
            values = [
                _capacity_to_gb(float(match.group(1).replace(",", ".")), match.group(2))
                for match in unit_matches
            ]
            total_gb = max(values)

    return _normalize_decimal(str(total_gb))


def _capacity_to_gb(amount: float, unit: str) -> float:
    normalized_unit = normalize_for_spec_match(unit)
    if normalized_unit == "tb":
        return amount * 1024.0
    if normalized_unit == "mb":
        return amount / 1024.0
    return amount


def _parse_storage_type(value: str) -> str:
    lowered = normalize_for_spec_match(value)
    if "nvme" in lowered:
        return "NVMe"
    if "ssd" in lowered:
        return "SSD"
    if "hdd" in lowered:
        return "HDD"
    if "sas" in lowered:
        return "SAS"
    if "sata" in lowered:
        return "SATA"
    return ""


def _parse_channel_count(value: str) -> str:
    compact = normalize_for_spec_match(value)
    if not compact:
        return ""
    match = re.search(r"\b(\d{1,3})\s*(?:-\s*)?(?:ch|channels?|kenh)\b", compact, re.IGNORECASE)
    if not match:
        match = re.search(r"\b(\d{1,3})\b", compact)
    if not match:
        return ""
    return _normalize_decimal(match.group(1))


def _parse_raid_support(value: str) -> str:
    compact = normalize_for_spec_match(value)
    if not compact:
        return ""
    tokens = re.findall(r"\b\d{1,2}\b", compact)
    if not tokens:
        return ""
    ordered: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        ordered.append(token)
    return "/".join(ordered)


def _parse_form_factor(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    return compact


def _parse_poe_standard(value: str) -> str:
    compact = str(value or "")
    if not compact:
        return ""
    normalized = normalize_for_spec_match(compact)
    standards: list[str] = []
    for suffix in re.findall(r"\b802[.\s]*3\s*(af|at|bt)\b", normalized, flags=re.IGNORECASE):
        standard = f"IEEE 802.3{suffix.lower()}"
        if standard not in standards:
            standards.append(standard)
    for first, second in re.findall(r"\b802\s*[.]?\s*3\s*(af|at|bt)\s*/\s*(af|at|bt)\b", compact, flags=re.IGNORECASE):
        for suffix in (first, second):
            standard = f"IEEE 802.3{suffix.lower()}"
            if standard not in standards:
                standards.append(standard)
    return ", ".join(standards)


def _parse_network_rate_mbps(value: str) -> str:
    parsed = _parse_data_rate_mbps(value)
    if parsed:
        return parsed
    base_match = re.search(r"\b(\d{3,5})\s*base\s*[- ]?[a-z0-9]*\b", value or "", re.IGNORECASE)
    if base_match:
        return _normalize_decimal(base_match.group(1))
    ten_g_match = re.search(r"\b10\s*g(?:be|bps|bit/s)?\b", value or "", re.IGNORECASE)
    if ten_g_match:
        return "10240"
    return ""


def _parse_power_watts(value: str) -> str:
    numeric_values: list[float] = []
    for match in _POWER_PATTERN.finditer(value or ""):
        try:
            numeric_values.append(float(match.group(1).replace(",", ".")))
        except ValueError:
            continue
    if not numeric_values:
        return ""
    return _normalize_decimal(str(max(numeric_values)))


def _parse_operating_system(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    return compact


def _parse_graphics_model(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip().strip(" .,:;")
    if not compact:
        return ""
    return compact


def _parse_compact_text(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip().strip(" .,:;\"'")
    if not compact:
        return ""
    return compact


def _parse_wavelength_nm(value: str) -> str:
    match = _NM_PATTERN.search(value or "")
    if not match:
        return ""
    return _normalize_decimal(match.group(1))


def _parse_data_rate_mbps(value: str) -> str:
    tbps_match = _TBPS_PATTERN.search(value or "")
    if tbps_match:
        try:
            numeric = float(tbps_match.group(1).replace(",", ".")) * 1024.0 * 1024.0
        except ValueError:
            return ""
        return _normalize_decimal(str(numeric))
    gbps_match = _GBPS_PATTERN.search(value or "")
    if gbps_match:
        try:
            numeric = float(gbps_match.group(1).replace(",", ".")) * 1024.0
        except ValueError:
            return ""
        return _normalize_decimal(str(numeric))
    mbps_match = _MBPS_PATTERN.search(value or "")
    if mbps_match:
        return _normalize_decimal(mbps_match.group(1))
    gb_per_sec_match = _GB_PER_SEC_PATTERN.search(value or "")
    if gb_per_sec_match:
        try:
            numeric = float(gb_per_sec_match.group(1).replace(",", ".")) * 8.0 * 1024.0
        except ValueError:
            return ""
        return _normalize_decimal(str(numeric))
    mb_per_sec_match = _MB_PER_SEC_PATTERN.search(value or "")
    if mb_per_sec_match:
        try:
            numeric = float(mb_per_sec_match.group(1).replace(",", ".")) * 8.0
        except ValueError:
            return ""
        return _normalize_decimal(str(numeric))
    return ""


def _parse_distance_m(value: str) -> str:
    km_match = _KM_PATTERN.search(value or "")
    if km_match:
        try:
            numeric = float(km_match.group(1).replace(",", ".")) * 1000.0
        except ValueError:
            return ""
        return _normalize_decimal(str(numeric))
    meter_match = _METER_PATTERN.search(value or "")
    if meter_match:
        return _normalize_decimal(meter_match.group(1))
    return ""


def _parse_storage_interface(value: str) -> str:
    lowered = normalize_for_spec_match(value)
    if "thunderbolt" in lowered:
        return "Thunderbolt"
    if "usb" in lowered:
        return "USB"
    if "pcie" in lowered or "pci express" in lowered:
        return "PCIe"
    if "m.2" in lowered or "m 2" in lowered:
        return "M.2"
    if "sas" in lowered:
        return "SAS"
    if "sata" in lowered or "serial ata" in lowered:
        return "SATA"
    return _parse_compact_text(value)


def _parse_drive_form_factor(value: str) -> str:
    compact = re.sub(r"\s+", " ", value or "").strip()
    match = re.search(r'\b(\d(?:\.\d)?)\s*(?:inch|in\b|")', compact, re.IGNORECASE)
    if match:
        return f'{match.group(1)}"'
    return ""


def _parse_rpm_value(value: str) -> str:
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*rpm\b", value or "", re.IGNORECASE)
    if not match:
        return ""
    return _normalize_decimal(match.group(1))


def _parse_connector_name(value: str) -> str:
    compact = _parse_compact_text(value)
    if not compact:
        return ""
    parts = re.split(r",|\.", compact, maxsplit=1)
    return parts[0].strip()


def _parse_cable_type(value: str) -> str:
    compact = _parse_compact_text(value)
    if not compact:
        return ""
    lowered = normalize_for_spec_match(compact)
    if "aoc" in lowered:
        return "AOC"
    if "dac" in lowered:
        return "DAC"
    if "round cable" in lowered:
        return "Round cable"
    if "copper" in lowered:
        return "Copper"
    return compact


def _parse_awg_wire_size(value: str) -> str:
    match = re.search(r"\b\d{1,2}(?:/\d{1,2})?\b", value or "")
    if not match:
        return ""
    return match.group(0)


def _parse_port_count_value(value: str) -> str:
    match = re.search(r"\b(\d{1,3})\b", value or "")
    if not match:
        return ""
    return _normalize_decimal(match.group(1))


def _parse_switch_port_count(value: str) -> str:
    compact = str(value or "")
    leading_match = re.match(r"^\s*(\d{1,3})\b", compact)
    if leading_match:
        return _normalize_decimal(leading_match.group(1))
    scoped_match = re.search(r"(?:ports quantity|serial ports quantity)[^0-9]{0,12}(\d{1,3})", compact, re.IGNORECASE)
    if scoped_match:
        return _normalize_decimal(scoped_match.group(1))
    dashed_match = re.search(r"\b(\d{1,3})\s*-\s*port\b", compact, re.IGNORECASE)
    if dashed_match:
        return _normalize_decimal(dashed_match.group(1))
    return _parse_port_count_value(compact)


def _parse_plain_integer(value: str) -> str:
    compact = str(value or "").strip()
    match = re.search(r"\b(\d+(?:[.,]\d+)?)\s*([kKmM])?\b", compact)
    if not match:
        return ""
    numeric_text = str(match.group(1) or "").strip()
    suffix = str(match.group(2) or "").strip().lower()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", numeric_text):
        numeric = float(numeric_text.replace(",", ""))
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", numeric_text):
        numeric = float(numeric_text.replace(".", ""))
    else:
        numeric = float(numeric_text.replace(",", "."))
    if suffix == "k":
        numeric *= 1000.0
    elif suffix == "m":
        numeric *= 1_000_000.0
    return _normalize_decimal(str(numeric))


def _parse_switch_layer(value: str) -> str:
    lowered = normalize_for_spec_match(value)
    if "l2/l3" in lowered or ("layer 2" in lowered and "layer 3" in lowered):
        return "L2/L3"
    if "l2+" in lowered or "layer 2+" in lowered:
        return "L2+"
    if "l3" in lowered or "layer 3" in lowered:
        return "L3"
    if "managed" in lowered or "unmanaged" in lowered or "virtual chassis" in lowered:
        return "L2"
    if "l2" in lowered or "layer 2" in lowered:
        return "L2"
    return ""


def _parse_warranty_months(value: str) -> str:
    for pattern, multiplier in ((_MONTH_PATTERN, 1.0), (_YEAR_PATTERN, 12.0)):
        match = pattern.search(value or "")
        if not match:
            continue
        try:
            numeric = float(match.group(1).replace(",", "."))
        except ValueError:
            continue
        return _normalize_decimal(str(numeric * multiplier))
    return ""


def _normalize_decimal(value: str) -> str:
    cleaned = str(value or "").strip().replace(",", ".")
    try:
        numeric = float(cleaned)
    except ValueError:
        return ""
    if numeric.is_integer():
        return str(int(numeric))
    return str(round(numeric, 2)).rstrip("0").rstrip(".")
