from __future__ import annotations

import asyncio
import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.ai.classifier import (
    HARDWARE_CONFIRMED,
    NO_TECHNICAL_SPECIFICATION_FOUND,
    NON_HARDWARE_PROCUREMENT,
    HardwareClassifier,
)
from src.ai.device_matcher import DeviceMatch, TbmtDeviceMatcher
from src.ai.product_matcher import ProductMatcher
from src.ai.spec_extractor import TECHNICAL_SPEC_EXTRACTOR_VERSION, TechnicalSpecExtractor
from src.ai.vector_index import SimpleVectorIndexer
from src.config import Settings
from src.crawler.detail import TbmtDetailCrawler
from src.crawler.guard import CrawlBlockedError
from src.crawler.popup import PopupCloseError
from src.crawler.search import SearchResult, TbmtSearchCrawler
from src.db.repository import (
    DatasheetMetadataInsertData,
    DatasheetNormalizedSpecInsertData,
    DatasheetStructuredSpecInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorInsertData,
    TbmtHardwareRepository,
    TbmtInsertData,
    TbmtNormalizedSpecInsertData,
)
from src.files.downloader import FileDownloadError, FileDownloader
from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError
from src.crawler.anti_detection import random_delay_ms
from src.services.datasheet_evidence import build_datasheet_relevance_corpus
from src.services.datasheet_metadata import infer_datasheet_metadata_enrichment
from src.services.datasheet_normalized_specs import (
    build_normalized_specs_content_hash,
    extract_normalized_structured_specs,
    serialize_normalized_datasheet_specs,
    supports_normalized_specs as supports_datasheet_normalized_specs,
)
from src.services.datasheet_structured_specs import (
    build_structured_specs_content_hash,
    serialize_structured_datasheet_specs,
)
from src.services.datasheet_structured_specs_ollama import (
    build_ollama_datasheet_structured_specs_extractor,
    extract_structured_datasheet_specs_with_fallback as extract_structured_datasheet_specs_with_ollama_fallback,
)
from src.services.datasheet_structured_specs_deepseek import (
    build_deepseek_cli_datasheet_structured_specs_extractor,
    extract_structured_datasheet_specs_with_deepseek_fallback,
)
from src.services.datasheet_structured_specs_codex import (
    build_codex_datasheet_structured_specs_extractor,
    extract_structured_datasheet_specs_with_codex_fallback,
)
from src.services.datasheet_compatibility_runtime import (
    build_pipeline_datasheet_compatibility_runtime,
)
from src.services.datasheet_compatibility_rules import (
    score_cable_within_type as score_cable_within_type_rule,
    score_camera_within_type as score_camera_within_type_rule,
    score_computer_within_type as score_computer_within_type_rule,
    score_conduit_within_type as score_conduit_within_type_rule,
    score_fiber_enclosure_within_type as score_fiber_enclosure_within_type_rule,
    score_monitor_within_type as score_monitor_within_type_rule,
    score_media_converter_within_type as score_media_converter_within_type_rule,
    score_network_cabinet_within_type as score_network_cabinet_within_type_rule,
    score_server_within_type as score_server_within_type_rule,
    score_storage_within_type as score_storage_within_type_rule,
    score_switch_within_type as score_switch_within_type_rule,
    score_video_converter_within_type as score_video_converter_within_type_rule,
    score_video_recorder_within_type as score_video_recorder_within_type_rule,
)
from src.services.datasheet_match_policy import (
    dedupe_ranked_matches,
    filter_disabled_sources,
    rerank_matches_by_datasheet_relevance,
    select_pre_rerank_candidates,
)
from src.services.datasheet_match_fallbacks import (
    augment_monitor_keyword_terms,
    candidate_pool_sizes,
    collect_compatible_vector_matches,
    collect_keyword_fallback_matches,
    collect_server_workstation_fallback_matches,
    estimate_rerank_candidate_target,
    estimate_scoped_candidate_pool_limit,
    is_large_monitor_request,
    should_force_keyword_fallback_for_large_monitor,
    should_keep_expanding_scoped_monitor_pool,
)
from src.services.datasheet_schema_alignment import (
    normalized_spec_entry_bool,
    normalized_spec_entry_value,
    parse_first_numeric_value,
    schema_values_match,
    score_normalized_schema_alignment,
)
from src.services.metrics import RunMetrics
from src.services.datasheet_relevance import score_datasheet_relevance
from src.services.retrieval_domain_context import (
    CABLE_FIBER_TERMS as RETRIEVAL_CABLE_FIBER_TERMS,
    biometric_block_prefers_terminal,
    cable_block_prefers_electrical_cable,
    cable_block_prefers_connector,
    cable_block_prefers_fiber_cable,
    cable_block_prefers_networking_cable,
    camera_block_prefers_accessory,
    computer_accessory_block_prefers_accessory,
    extract_cable_fiber_alias_groups,
    extract_fiber_core_count,
    extract_max_display_inches,
    infer_target_type_from_block_context,
)
from src.services.datasheet_url_utils import (
    format_ranked_datasheet_urls,
    is_xnk_spec_url,
    normalize_datasheet_url,
    normalize_match_text,
    score_datasheet_url_quality,
)
from src.services.tbmt_normalized_specs import (
    build_normalized_tbmt_query_text,
    build_tbmt_normalized_specs_content_hash,
    extract_normalized_tbmt_specs,
    serialize_normalized_tbmt_specs,
)
from src.services.vector_query_builder import (
    block_has_sparse_specs,
    build_vector_query_aliases as build_vector_query_aliases_helper,
    build_vector_query_text as build_vector_query_text_helper,
    clean_vector_query_part,
    extract_keyword_search_terms,
)
from src.services.vector_match_compatibility import (
    filter_incompatible_matches as filter_incompatible_matches_helper,
)
from src.services.vector_match_gate import (
    is_vector_match_compatible as is_vector_match_compatible_helper,
)
from src.services.xnk_spec import (
    load_xnk_spec_hint_profiles,
    load_xnk_spec_hints,
    select_xnk_spec_hint,
)


@dataclass
class PipelineRuntime:
    settings: Settings
    repository: TbmtHardwareRepository
    logger: any


_XNK_SPEC_URL_PREFIX = "https://xnk.local/spec/"
_CAMERA_TERMS = (
    "camera",
    "ip camera",
    "cctv",
    "dome",
    "bullet",
    "turret",
    "ptz",
    "surveillance",
)
_BIOMETRIC_TERMINAL_REQUEST_TERMS = (
    "cham cong",
    "khuon mat",
    "nhan dien khuon mat",
    "face recognition",
    "facial recognition",
    "biometric",
    "fingerprint",
    "van tay",
    "time attendance",
    "attendance terminal",
    "access control",
    "access control terminal",
    "kiem soat truy cap",
    "kiem soat cua",
    "mat na",
    "phat hien song",
    "liveness",
)
_BIOMETRIC_TERMINAL_DEVICE_TERMS = (
    "attendance terminal",
    "time attendance",
    "face recognition terminal",
    "facial recognition terminal",
    "biometric terminal",
    "access control terminal",
    "face recognition",
    "facial recognition",
    "fingerprint terminal",
    "fingerprint reader",
    "fingerprint",
    "biometric",
    "access controller",
    "door access",
    "time clock",
)
_BIOMETRIC_TERMINAL_FEATURE_TERMS = (
    "touchscreen",
    "lcd",
    "7 inch",
    "7-inch",
    "mask detection",
    "liveness",
    "fingerprint",
    "face recognition",
    "attendance",
    "access control",
)
_ACCESS_GATE_CONTEXT_TERMS = (
    "swing barrier",
    "turnstile",
    "tripod turnstile",
    "flap barrier",
    "speed gate",
    "barrier gate",
    "canh cua chan",
    "cua chan rong",
)
_MEASUREMENT_INSTRUMENT_TERMS = (
    "radar",
    "speed radar",
    "traffic radar",
    "radar module",
    "vehicle speed",
    "vehicle speed detector",
    "speed detector",
    "doppler",
    "measurement instrument",
    "sensor module",
    "ban toc do",
    "do toc do",
    "camera do toc do",
    "speed camera",
    "traffic camera",
    "rad-ir",
    "lpr393",
)
_MEASUREMENT_INSTRUMENT_BOARD_TERMS = (
    "board",
    "pcb",
    "sensor board",
    "main board",
    "circuit board",
    "bo mach",
    "cam bien",
)
_MEASUREMENT_INSTRUMENT_FALSE_TERMS = (
    "wireless router",
    "ethernet switch",
    "poe switch",
    "docking station",
    "adapter cable",
    "display adapter",
    "hdmi cable",
    "displayport cable",
    "usb-c cable",
    "power cable",
)
_CAMERA_SUBTYPE_TERMS = {
    "bullet": (
        "bullet",
        "camera ong",
        "camere ong",
    ),
    "dome": (
        "dome",
    ),
    "turret": (
        "turret",
    ),
    "ptz": (
        "ptz",
        "speed dome",
        "pan tilt zoom",
    ),
    "fisheye": (
        "fisheye",
        "fish eye",
    ),
}
_MONITOR_TERMS = (
    "monitor",
    "display",
    "lcd",
    "led monitor",
    "screen",
    "man hinh",
    "uhd",
    "4k",
    "displayport",
    "hdmi",
    "inch",
    "tv",
)
_MONITOR_SPARE_PART_TERMS = (
    "monitor spare part",
    "spare part display",
    "replacement display",
    "replacement screen",
    "service part",
    "lcd0",
)
_SERVER_COMPONENT_TERMS = (
    "processor",
    "cpu",
    "internal solid state drive",
    "solid state drive",
    "ssd",
    "hdd",
    "dimm",
    "memory",
    "adapter",
    "module",
    "card",
    "controller",
    "raid card",
)
_COMPONENT_CATEGORY_TERMS = {
    "cpu": (
        "processor",
        "cpu",
        "xeon",
        "epyc",
        "bo vi xu ly",
        "vi xu ly",
    ),
    "memory": (
        "memory",
        "ram",
        "dimm",
        "ddr4",
        "ddr5",
        "ecc",
        "bo nho",
    ),
    "storage": (
        "internal solid state drive",
        "solid state drive",
        "hard drive",
        "ssd",
        "hdd",
        "nvme",
        "sata",
        "sas",
        "disk",
        "o cung",
        "luu tru",
    ),
    "controller": (
        "raid card",
        "raid controller",
        "smart array",
        "controller",
        "hba",
        "raid",
    ),
    "power": (
        "power supply",
        "psu",
        "redundant power",
        "nguon",
    ),
    "network": (
        "network adapter",
        "ethernet adapter",
        "nic",
        "lan",
        "ethernet",
    ),
}
_SERVER_DEVICE_TERMS = (
    "server",
    "rack",
    "tower",
    "blade",
    "barebone",
    "chassis",
    "node",
    "proliant",
    "poweredge",
    "thinksystem",
)
_SERVER_FALSE_TERMS = (
    "camera",
    "dome",
    "bullet",
    "ptz",
    "monitor",
    "display",
    "switch",
    "access point",
    "printer",
    "scanner",
    "ppm",
    "ipm",
    "console server",
    "power supply unit",
    "20+4 pin atx",
    "atx power supply",
    "power cord",
    "power cable",
    "motherboard",
    "mainboard",
    "micro atx",
    "micro-atx",
    "mini-itx",
)
_STORAGE_TERMS = (
    "storage",
    "ssd",
    "hdd",
    "hard drive",
    "solid state drive",
    "diskstation",
    "rackstation",
    "nas",
    "san",
    "nvr",
    "dvr",
    "recorder",
)
_STORAGE_DRIVE_TERMS = (
    "hdd",
    "ssd",
    "hard drive",
    "solid state drive",
    "internal drive",
    "surveillance drive",
    "wd purple",
    "skyhawk",
    "ultrastar",
    "deskstar",
)
_STORAGE_RECORDER_TERMS = (
    "nvr",
    "dvr",
    "xvr",
    "recorder",
    "digital video recorder",
    "network video recorder",
)
_VIDEO_RECORDER_TERMS = (
    "nvr",
    "dvr",
    "xvr",
    "recorder",
    "digital video recorder",
    "network video recorder",
    "ip video input",
)
_VIDEO_RECORDER_FALSE_TERMS = (
    "hard drive",
    "hdd",
    "ssd",
    "internal drive",
    "surveillance drive",
    "wd purple",
    "skyhawk",
    "deskstar",
    "ultrastar",
    "diskstation",
    "rackstation",
    "nas drive",
    "case for hard drive",
    "drive case",
    "enclosure",
)
_STORAGE_DRIVE_FALSE_TERMS = (
    "enclosure",
    "external box",
    "external hard drive",
    "portable hard drive",
    "external portable hard drive",
    "usb hard drive",
    "drive tray",
    "caddy",
    "adapter bracket",
    "dock",
    "docking station",
    "case for hard drive",
    "hard drive case",
    "drive case",
    "protective case",
)
_STORAGE_FALSE_TERMS = (
    "laptop",
    "notebook",
    "desktop",
    "mini pc",
    "workstation",
    "motherboard",
    "socket",
)
_CABLE_TERMS = (
    "cable",
    "cat6",
    "cat5",
    "rj45",
    "hdmi",
    "displayport",
    "adapter",
    "adaptor",
    "converter",
    "usb-c",
    "usb cable",
    "networking cable",
)
_CABLE_CONNECTOR_TERMS = (
    "hat mang",
    "nhan mang",
    "dau mang",
    "dau noi",
    "connector",
    "modular plug",
    "module plug",
    "modun",
    "jack",
    "keystone",
    "8p8c",
    "8p/8c",
    "8 vi tri",
    "8p",
    "phich cam",
)
_CABLE_CONNECTOR_FALSE_TERMS = (
    "ethernet cable",
    "networking cable",
    "hdmi extender",
    "extender",
    "mains connector",
    "powercord",
    "power cord",
    "iec60320",
    "cee7",
    "schuko",
    "c13",
    "c14",
    "c15",
    "c16",
    "c19",
    "c20",
    "dock",
    "docking station",
    "hub",
    "multiport",
    "multi-port",
    "port replicator",
    "usb-c dock",
    "usb-c cable",
    "usb c cable",
    "thunderbolt dock",
    "charger cord",
    "charging cable",
    "power delivery",
    "jacket",
    "type-c",
    "type c",
    "hdmi",
    "vga",
    "displayport",
    "display port",
    "ports quantity",
    "input ports",
    "output ports",
    "ethernet lan (rj-45) ports",
    "media converter",
    "switch",
    "router",
    "access point",
    "camera",
)
_CABLE_CONNECTOR_STRONG_TERMS = (
    "hat mang",
    "nhan mang",
    "connector",
    "modular plug",
    "module plug",
    "jack",
    "keystone",
    "8p8c",
    "8p/8c",
    "phich cam",
)
_NETWORK_CABLE_REQUEST_TERMS = (
    "cap mang",
    "day mang",
    "network cable",
    "networking cable",
    "ethernet cable",
    "lan cable",
    "cat5",
    "cat5e",
    "cat6",
    "cat6a",
    "utp",
    "ftp",
    "stp",
    "awg",
    "305m",
    "305 m",
    "dong nguyen chat",
    "4 cap day xoan",
)
_NETWORK_CABLE_STRONG_TERMS = (
    "networking cable",
    "network cable",
    "ethernet cable",
    "lan cable",
    "cat5",
    "cat5e",
    "cat6",
    "cat6a",
)
_NETWORK_CABLE_SUPPORT_TERMS = (
    "rj45",
    "utp",
    "ftp",
    "stp",
    "awg",
    "copper",
    "solid copper",
    "patch cable",
    "patch cord",
)
_ELECTRICAL_CABLE_REQUEST_TERMS = (
    "day dien",
    "cap dien",
    "day nguon",
    "cap nguon",
    "electrical cable",
    "power cable",
    "300/500v",
    "450/750v",
    "600/1000v",
    "ruot dong",
    "cach dien pvc",
    "vo ngoai pvc",
    "cap dien ap",
    "tcvn 6610",
    "iec 60227",
    "iec 60228",
)
_ELECTRICAL_CABLE_STRONG_TERMS = (
    "electrical cable",
    "power cable",
    "building wire",
    "electrical wire",
    "pvc insulated cable",
    "pvc sheathed cable",
    "copper conductor",
    "copper wire",
    "pvc insulation",
    "pvc sheath",
    "300/500v",
    "300/500 v",
    "450/750v",
    "450/750 v",
    "600/1000v",
    "600/1000 v",
    "60227",
    "60228",
)
_ELECTRICAL_CABLE_SUPPORT_TERMS = (
    "wire",
    "cable",
    "copper",
    "conductor",
    "insulated",
    "insulation",
    "sheath",
    "sheathed",
    "pvc",
    "voltage",
    "mm2",
)
_ELECTRICAL_CABLE_FALSE_TERMS = (
    "camera",
    "security camera",
    "networking cable",
    "ethernet cable",
    "lan cable",
    "cat5",
    "cat5e",
    "cat6",
    "cat6a",
    "fiber optic cable",
    "fibre optic cable",
    "patch cable",
    "usb-c",
    "usb c",
    "hdmi",
    "displayport",
    "adapter",
    "dock",
    "switch",
    "media converter",
    "transceiver",
)
_ELECTRICAL_CABLE_DETACHABLE_CORD_TERMS = (
    "power plug",
    "power cord",
    "powercord",
    "iec60320",
    "cee7",
    "schuko",
    "c7",
    "c13",
    "c14",
    "c15",
    "c19",
    "c20",
    "coupler",
)
_ELECTRICAL_INSTALLATION_WIRE_REQUEST_TERMS = (
    "300/500v",
    "450/750v",
    "600/1000v",
    "ruot dong",
    "cach dien pvc",
    "vo ngoai pvc",
    "day dan",
    "loi dan",
    "so ruot dan",
    "tiet dien",
    "mat cat",
    "tcvn 6610",
    "iec 60227",
    "iec 60228",
    "mm2",
)
_NETWORK_CABLE_FALSE_TERMS = (
    "dock",
    "docking station",
    "hub",
    "router",
    "vpn router",
    "usb-c dock",
    "thunderbolt dock",
    "power cable",
    "power cord",
    "power plug",
    "iec60320",
    "cee7",
    "schuko",
    "c7",
    "c13",
    "c14",
    "c15",
    "c19",
    "coupler",
    "displayport",
    "display port",
    "hdmi",
    "vga",
    "usb-c",
    "usb c",
    "type-c",
    "charging cable",
    "power delivery",
    "adapter",
    "adaptor",
    "converter",
    "extender",
    "camera",
)
_CONDUIT_DEVICE_TERMS = (
    "conduit",
    "trunking",
    "corrugated conduit",
    "corrugated pipe",
    "hdpe conduit",
    "hdpe pipe",
    "electrical conduit",
    "ong nhua",
    "ong hdpe",
    "ong nhua xoan",
    "ong nhua gan xoan",
    "ong nhua luon",
    "ong luon",
)
_CONDUIT_FALSE_TERMS = (
    "fiber optic cable",
    "fibre optic cable",
    "ethernet cable",
    "networking cable",
    "patch cable",
    "patch cord",
    "displayport",
    "hdmi",
    "usb-c",
    "usb c",
    "media converter",
    "transceiver",
    "dock",
    "docking station",
    "adapter",
    "converter",
)
_COMPUTER_ACCESSORY_REQUEST_TERMS = (
    "docking station",
    "dock mo rong",
    "dock",
    "usb-c dock",
    "usb c dock",
    "thunderbolt dock",
    "port replicator",
    "usb hub",
    "thunderbolt hub",
    "pos mount",
    "screen mount",
    "display mount",
    "vesa mount",
    "back-to-back screen mount",
)
_COMPUTER_ACCESSORY_DEVICE_TERMS = (
    "docking station",
    "usb-c dock",
    "usb c dock",
    "thunderbolt dock",
    "thunderbolt 4 dock",
    "thunderbolt 3 dock",
    "port replicator",
    "usb hub",
    "thunderbolt hub",
    "usb-c hub",
    "usb c hub",
    "pos mount",
    "screen mount",
    "display mount",
    "vesa mount",
    "back-to-back screen mount",
)
_COMPUTER_ACCESSORY_FALSE_TERMS = (
    "desktop computer",
    "desktop pc",
    "mini pc",
    "workstation",
    "all-in-one pc",
    "all in one pc",
    "motherboard",
    "mainboard",
    "network card",
    "ethernet card",
    "adapter card",
    "expansion card",
    "adapter cable",
    "display adapter",
    "monitor stand",
    "monitor mount",
    "wall mount workstation",
    "router",
    "switch",
    "camera",
    "power cable",
)
_COMPUTER_TERMS = (
    "mini pc",
    "mini computer",
    "workstation",
    "all in one",
    "all in one pc",
    "all-in-one pc",
    "aio",
    "thin client",
    "desktop computer",
    "desktop pc",
    "tower pc",
    "sff pc",
    "mini tower pc",
    "pc/workstation",
    "pc workstation",
    "htpc",
    "nuc",
)
_SERVER_WORKSTATION_FALLBACK_TERMS = (
    "workstation",
    "tower workstation",
    "mobile workstation",
    "thinkstation",
    "precision workstation",
    "precision tower",
    "celsius",
)
_SERVER_HARD_REQUIREMENT_TERMS = (
    "rack",
    "rackmount",
    "rack mount",
    "1u",
    "2u",
    "4u",
    "blade",
    "chassis",
    "redundant power",
    "dual psu",
    "hot swap",
    "hot-swap",
    "raid",
    "idrac",
    "ilo",
)
_SWITCH_TERMS = (
    "switch",
    "poe",
    "sfp",
    "ethernet switch",
    "managed switch",
    "access point",
)
_MONITOR_ACCESSORY_TERMS = (
    "floor stand",
    "monitor stand",
    "monitor mount",
    "mount / stand",
    "tv/monitor floor stand",
    "wall mount",
    "desk mount",
    "desk stand",
    "ceiling mount",
    "mounting bracket",
    "privacy screen",
    "privacy filter",
    "screen protector",
    "monitor arm",
    "trolley",
    "cart",
    "docking station",
    " dock",
    "adapter",
    "splitter",
    "extender",
    "hdmi cable",
    "displayport cable",
    "usb-c cable",
    "usb c cable",
    "monitor cord",
    " cable",
    " cord",
    "mst",
    "controller appliance",
    "controller",
    "matrix",
)
_MONITOR_DEVICE_SIGNAL_TERMS = (
    "computer monitor",
    "commercial display",
    "digital signage",
    "interactive display",
    "signage display",
    "display diagonal",
    "display resolution",
    "refresh rate",
    "panel type",
    "response time",
    "native resolution",
)
_MONITOR_FALSE_TERMS = (
    "baby monitor",
    "radio monitor",
    "parent unit",
    "outstanding visibility",
    "for illustrative purposes only",
    "all images in this",
    "door station",
    "indoor monitor display",
    "smart plug",
    "energy monitoring",
    "monitor light",
    "light bar",
)
_CAMERA_ACCESSORY_TERMS = (
    "camera accessory",
    "camera bracket",
    "interchangeable lens",
    "zoom lens",
    "telephoto lens",
    "wide lens",
    "tripod",
    "gimbal",
    "housing",
    "enclosure",
    "camera mount",
    "junction box",
    "back box",
    "mounting box",
    "mount box",
    "adapter plate",
    "bracket",
    "wall mount",
    "ceiling mount",
    "hop de",
    "hop noi day",
    "hop noi",
    "de camera",
    "thanh gia",
    "thanh gia bat",
    "gia bat",
    "gia treo",
    "gia do",
    "chan de",
    "phu kien camera",
    "hop noi day tu chong chay",
    "battery grip",
    "flash",
)
_CAMERA_DEVICE_SIGNAL_TERMS = (
    "ip camera",
    "network camera",
    "security camera",
    "surveillance camera",
    "image sensor",
    "video compression",
)
_SERVER_ACCESSORY_TERMS = (
    "rail kit",
    "rack rail",
    "bezel",
    "cable management arm",
    "power cord",
    "service pack",
    "warranty",
)
_SWITCH_ACCESSORY_TERMS = (
    "transceiver",
    "sfp module",
    "module quang",
    "sfp transceiver",
    "gbic",
    "power injector",
    "power supply",
    "psu",
    "switch component",
    "switch module",
    "fan tray",
    "rack mount kit",
    "license",
)
_NETWORK_CABINET_DEVICE_TERMS = (
    "network cabinet",
    "rack cabinet",
    "cabinet rack",
    "rack enclosure",
    "wall mounted rack",
    "wall mount rack",
    "wall cabinet",
    "cabinet 10u",
    "cabinet 12u",
    "cabinet 15u",
    "cabinet 20u",
    "cabinet 42u",
    "tu rack",
    "tu mang",
    "tu ky thuat",
)
_NETWORK_CABINET_FALSE_TERMS = (
    "ups",
    "airtight cable throughput",
    "cable throughput",
    "cable entry",
    "cable gland",
    "contents page",
    "table of contents",
    "thickness of covers",
    "thickness of cover",
    "flammability according to ul94",
    "ul94",
    "1/3",
    "2/3",
    "3/3",
    "rack shelf",
    "shelf",
    "pdu",
    "power strip",
    "drawer",
    "backplane",
    "mobile rack",
    "drive bay",
    "drive tray",
    "removable tray",
    "tray cadd",
    "cadd",
    "mini-sas",
    "mini sas",
    "u.2 drives",
    "u.2 (",
    "hdd/ssds",
    "hard drive",
    "ssd",
    "sas hd cables",
)
_FIBER_ENCLOSURE_DEVICE_TERMS = (
    "odf",
    "optical distribution frame",
    "fiber distribution frame",
    "fibre distribution frame",
    "fiber enclosure",
    "fibre enclosure",
    "fiber patch panel",
    "fibre patch panel",
    "splice tray",
    "hop phoi quang",
    "tu be phoi quang",
    "be phoi quang",
)
_FIBER_ENCLOSURE_FALSE_TERMS = (
    "media converter",
    "transceiver",
    "fiber optic cable",
    "fibre optic cable",
    "patch cable",
    "patch cord",
    "ftth cable",
    "usb c cable",
    "usb-c cable",
    "ethernet cable",
)
_STORAGE_ACCESSORY_TERMS = (
    "drive tray",
    "caddy",
    "mounting kit",
    "adapter bracket",
)
_VIDEO_CONVERTER_SIGNAL_TERMS = (
    "converter",
    "chuyen doi",
    "dongle",
    "adapter",
    "adaptor",
    "media converter",
    "transceiver",
)
_MEDIA_CONVERTER_SIGNAL_TERMS = (
    "converter",
    "chuyen doi",
    "media converter",
    "quang dien",
    "ethernet to fiber",
    "fiber to ethernet",
    "fibre to ethernet",
)
_MEDIA_CONVERTER_MODULE_TERMS = (
    "transceiver module",
    "sfp transceiver",
    "sfp module",
    "gbic module",
    "mini gbic",
    "mini-gbic",
    "xfp module",
    "qsfp module",
    "qsfp+ module",
    "copper transceiver",
)
_VIDEO_CONVERTER_AV_TERMS = (
    "hdmi",
    "displayport",
    "display port",
    "vga",
    "dvi",
    "sdi",
    "projector",
    "monitor",
    "video",
)
_VIDEO_CONVERTER_NETWORK_TERMS = (
    "media converter",
    "transceiver",
    "ethernet",
    "rj45",
    "fiber",
    "fibre",
    "optic",
    "optical",
    "sfp",
    "sfp+",
    "qsfp",
    "qsfp+",
    "gbic",
    "lc",
    "sc",
)
_VIDEO_CONVERTER_FALSE_TERMS = (
    "playstation",
    "ps5",
    "xbox",
    "nintendo switch",
    "gaming console",
    "game console",
    "console bundle",
)
_COMPUTER_FALSE_TERMS = (
    "mobile workstation",
    "laptop",
    "notebook",
    "tablet",
    "smartphone",
    "mobile phone",
    "wireless router",
    "vpn router",
    "ethernet switch",
    "poe switch",
    "presentation switch",
    "docking station",
    "wireless display adapter",
    "display adapter",
    "adapter cable",
    "video converter",
    "power adapter",
    "adapter/inverter",
    "monitor stand",
    "monitor mount",
    "monitor arm",
    "wall mount workstation",
    "wall-mounted workstation",
    "keyboard tray",
    "vesa mount",
    "smart plug",
    "spare part/accessory",
    "power strip",
    "installation support",
    "support for mini pc",
)
_COMPUTER_COMPONENT_ONLY_TITLE_TERMS = (
    "network card",
    "ethernet card",
    "lan card",
    "nic",
    "adapter card",
    "expansion card",
    "capture card",
    "controller card",
    "graphics card",
    "gpu card",
    "sound card",
    "motherboard",
    "mainboard",
    "system board",
    "logic board",
    "pcie ethernet",
    "pcie nic",
    "m.2 network card",
    "m.2 nic",
    "wifi card",
    "wireless card",
)
_SPECIFIC_HARDWARE_MATCH_TERMS = (
    "xeon",
    "epyc",
    "ryzen",
    "silver",
    "gold",
    "bronze",
    "platinum",
    "ssd",
    "nvme",
    "sata",
    "sas",
    "ddr4",
    "ddr5",
    "ecc",
    "raid",
    "1u",
    "2u",
    "4u",
    "rack",
    "redundant",
    "hotswap",
    "hot-swap",
)
_INTERFACE_GROUP_TERMS = {
    "hdmi": ("hdmi",),
    "displayport": ("displayport", "display port", "dp80", "dp "),
    "usb-c": ("usb-c", "usb c", "type-c", "type c", "usbc", "thunderbolt"),
    "usb-a": ("usb-a", "usb a", "type-a", "type a"),
    "vga": ("vga", "d-sub"),
    "ethernet": ("ethernet", "rj45"),
    "fiber": (
        "fiber",
        "fibre",
        "singlemode",
        "single mode",
        "single-mode",
        "multimode",
        "multi mode",
        "multi-mode",
        "optical",
        "optic",
        "fiber optic",
        "cap quang",
        "quang",
        "os2",
        "om3",
        "om4",
        "lc",
        "sc",
        "sfp",
        "sfp+",
    ),
    "power": ("power cable", "power cord", "c13", "c14", "cee7"),
}
_MONITOR_FEATURE_TERMS = (
    "4k",
    "uhd",
    "qhd",
    "full hd",
    "fhd",
    "oled",
    "ips",
    "va",
    "touchscreen",
    "displayport",
    "hdmi",
    "usb-c",
)
_COMPUTER_FEATURE_TERMS = (
    "desktop",
    "workstation",
    "mini pc",
    "thin client",
    "all in one",
    "windows 11",
    "windows 10",
    "intel core",
    "ryzen",
    "ssd",
    "nvme",
    "ddr5",
    "ddr4",
    "hdmi",
    "displayport",
    "usb-c",
    "usb 3",
    "ethernet",
)
_SERVER_FEATURE_TERMS = (
    "1u",
    "2u",
    "rack",
    "tower",
    "xeon",
    "epyc",
    "ddr5",
    "ddr4",
    "ecc",
    "raid",
    "nvme",
    "sas",
    "sata",
)
_SWITCH_FEATURE_TERMS = (
    "poe",
    "sfp",
    "sfp+",
    "gigabit",
    "10gbe",
    "managed",
    "24-port",
    "48-port",
    "vlan",
    "lacp",
)
_STORAGE_FEATURE_TERMS = (
    "nas",
    "nvr",
    "dvr",
    "raid",
    "ssd",
    "hdd",
    "nvme",
    "sata",
    "sas",
)
_VIDEO_RECORDER_FEATURE_TERMS = (
    "nvr",
    "dvr",
    "xvr",
    "ip video input",
    "incoming bandwidth",
    "outgoing bandwidth",
    "hdmi",
    "vga",
    "playback",
    "remote connection",
    "rj-45",
    "network interface",
)
_STORAGE_DRIVE_REQUEST_TERMS = (
    "o cung",
    "hard drive",
    "hdd",
    "ssd",
    "3.5inch",
    '3.5"',
    "2.5inch",
    '2.5"',
    "rpm",
    "cache",
    "allframe",
    "sata",
    "sas",
)
_CABLE_FEATURE_TERMS = (
    "cat6",
    "cat6a",
    "cat5",
    "cat5e",
    "usb-c",
    "usb a",
    "thunderbolt",
    "hdmi",
    "displayport",
    "vga",
    "rj45",
    "ethernet",
    "fiber",
    "fibre",
    "fiber optic",
    "optical",
    "optic",
    "single mode",
    "single-mode",
    "singlemode",
    "multimode",
    "multi mode",
    "multi-mode",
    "os2",
    "om3",
    "om4",
    "lc",
    "sc",
    "simplex",
    "duplex",
    "quang",
    "power cable",
)
_CABLE_FIBER_TERMS = (
    "fiber",
    "fibre",
    "fiber optic",
    "optic",
    "optical",
    "single mode",
    "single-mode",
    "singlemode",
    "multimode",
    "multi mode",
    "multi-mode",
    "os2",
    "om3",
    "om4",
    "simplex",
    "duplex",
    "lc",
    "sc",
    "cap quang",
    "quang",
)
_CABLE_FIBER_ALIAS_GROUPS = {
    "single_mode": ("single mode", "single-mode", "singlemode", "os2"),
    "multimode": ("multimode", "multi mode", "multi-mode", "om3", "om4"),
}
_CABLE_NON_FIBER_TERMS = (
    "usb-c",
    "usb c",
    "usb-a",
    "usb a",
    "thunderbolt",
    "hdmi",
    "displayport",
    "display port",
    "vga",
    "rj45",
    "ethernet",
    "cat6",
    "cat6a",
    "cat5",
    "cat5e",
    "sas",
    "scsi",
    "serial attached scsi",
    "thunderbolt",
)
_DISPLAY_INCH_PATTERN = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:-\s*)?(?:inch(?:es)?|in\b|\")", re.IGNORECASE)
_DISPLAY_CM_INCH_PATTERN = re.compile(r"\b\d+(?:\.\d+)?\s*cm\s*\((\d+(?:\.\d+)?)\s*\"\)", re.IGNORECASE)


class TbmtPipeline:
    def __init__(self, runtime: PipelineRuntime) -> None:
        self._settings = runtime.settings
        self._repository = runtime.repository
        self._logger = runtime.logger

        # Kh?i t?o c�c th�nh ph?n theo th? t? c?a pipeline:
        # crawl TBMT -> tải/extract file -> classify/spec -> match/retrieve -> lưu DB.
        self._search_crawler = TbmtSearchCrawler(
            base_url=self._settings.base_url,
            timeout_ms=self._settings.timeout_ms,
            headless=self._settings.headless,
            max_results=min(self._settings.max_results, self._settings.max_tbmt_per_run),
            locale=self._settings.locale,
            timezone_id=self._settings.timezone_id,
            min_action_delay_ms=self._settings.min_action_delay_ms,
            max_action_delay_ms=self._settings.max_action_delay_ms,
            logger=self._logger,
        )
        self._detail_crawler = TbmtDetailCrawler(
            base_url=self._settings.base_url,
            timeout_ms=self._settings.timeout_ms,
            headless=self._settings.headless,
            locale=self._settings.locale,
            timezone_id=self._settings.timezone_id,
            min_action_delay_ms=self._settings.min_action_delay_ms,
            max_action_delay_ms=self._settings.max_action_delay_ms,
            logger=self._logger,
        )
        self._downloader = FileDownloader(
            target_dir=self._settings.download_dir,
            max_file_size_bytes=self._settings.max_attachment_size_bytes,
            timeout_seconds=max(5, self._settings.timeout_ms // 1000),
            logger=self._logger,
            origin_url=self._settings.base_url,
            referer_url=f"{self._settings.base_url.rstrip('/')}/",
            download_proxy_base_url=self._settings.download_proxy_base_url,
        )
        self._datasheet_downloader = FileDownloader(
            target_dir=self._settings.download_dir,
            max_file_size_bytes=self._settings.max_attachment_size_bytes,
            timeout_seconds=max(5, self._settings.timeout_ms // 1000),
            logger=self._logger,
        )
        self._extractor = DocumentTextExtractor(logger=self._logger, enable_ocr_fallback=True)
        self._classifier = HardwareClassifier()
        self._spec_extractor = TechnicalSpecExtractor()
        self._datasheet_structured_specs_ollama_extractor = build_ollama_datasheet_structured_specs_extractor(
            settings=self._settings,
            logger=self._logger,
        )
        self._datasheet_structured_specs_deepseek_extractor = build_deepseek_cli_datasheet_structured_specs_extractor(
            settings=self._settings,
            logger=self._logger,
        )
        self._datasheet_structured_specs_codex_extractor = build_codex_datasheet_structured_specs_extractor(
            settings=self._settings,
            logger=self._logger,
        )
        self._product_matcher = ProductMatcher(
            enable_web_search=self._settings.web_search_enabled,
            enable_supplier_discovery_web_search=self._settings.web_search_supplier_discovery_enabled,
            enable_datasheet_web_search=self._settings.web_search_datasheet_enabled,
            supplier_site_search_enabled=self._settings.supplier_site_search_enabled,
            supplier_site_search_headless=self._settings.headless,
            supplier_site_search_timeout_ms=self._settings.timeout_ms,
            supplier_site_search_max_result_links=self._settings.supplier_site_max_result_links,
            supplier_site_search_max_crawl_pages=self._settings.supplier_site_max_crawl_pages,
            supplier_site_search_min_action_delay_ms=self._settings.min_action_delay_ms,
            supplier_site_search_max_action_delay_ms=self._settings.max_action_delay_ms,
            supplier_site_search_locale=self._settings.locale,
            supplier_site_search_timezone_id=self._settings.timezone_id,
            supplier_site_url_seeding_enabled=self._settings.supplier_site_url_seeding_enabled,
            supplier_site_url_seeding_source=self._settings.supplier_site_url_seeding_source,
            supplier_site_url_seeding_max_urls=self._settings.supplier_site_url_seeding_max_urls,
            supplier_site_url_seeding_live_check=self._settings.supplier_site_url_seeding_live_check,
            supplier_site_url_seeding_pattern=self._settings.supplier_site_url_seeding_pattern,
            supplier_site_seed_only_mode=self._settings.supplier_site_seed_only_mode,
            supplier_site_seed_cache_enabled=self._settings.supplier_site_seed_cache_enabled,
            supplier_site_seed_cache_file=self._settings.supplier_site_seed_cache_file,
            logger=self._logger,
            search_providers=self._settings.web_search_providers,
            search_result_limit=self._settings.web_search_result_limit,
        )
        self._device_matcher = TbmtDeviceMatcher(
            spec_extractor=self._spec_extractor,
            product_matcher=self._product_matcher,
        )
        self._vector_indexer = SimpleVectorIndexer.from_settings(self._settings)

        # XNK hint được nạp 1 lần khi khởi tạo runtime để có thể:
        # 1) bổ sung technical spec cho TBMT, 2) đưa vào vector index như nguồn retrieval phụ.
        self._xnk_spec_hints_by_product_type: dict[str, str] = {}
        self._xnk_hint_profiles = []
        self._xnk_spec_hints_by_product_type = load_xnk_spec_hints(self._settings.xnk_spec_hints_file)
        self._xnk_hint_profiles = load_xnk_spec_hint_profiles(self._settings.xnk_spec_hints_file)
        xnk_vector_upserted = 0
        if self._settings.xnk_vector_index_enabled and self._xnk_hint_profiles:
            xnk_vector_upserted = self._upsert_xnk_spec_hint_vectors()
        hs6_hint_count = sum(1 for item in self._xnk_hint_profiles if item.hs6_code)
        self._logger.info(
            "xnk_spec_runtime_ready",
            extra={
                "event": "xnk_spec_runtime_ready",
                "hints_path": self._settings.xnk_spec_hints_file,
                "hint_count": len(self._xnk_spec_hints_by_product_type),
                "vector_hint_count": len(self._xnk_hint_profiles),
                "hs6_hint_count": hs6_hint_count,
                "vector_index_enabled": self._settings.xnk_vector_index_enabled,
                "vector_upserted": xnk_vector_upserted,
                "spec_enrichment_enabled": self._settings.xnk_spec_enrichment_enabled,
            },
        )

    async def run(self, keyword: str | None = None) -> RunMetrics:
        metrics = RunMetrics.start()
        query = keyword or self._settings.search_keyword
        self._logger.info("crawl_start", extra={"event": "crawl_start", "keyword": query})
        try:
            search_results = await self._search_crawler.search(query)
        except PopupCloseError as exc:
            metrics.popup_close_failures += 1
            self._logger.warning(
                "crawl_stopped_popup_failure",
                extra={"event": "crawl_stopped_popup_failure", "error": str(exc)},
            )
            self._logger.info("crawl_summary", extra={"event": "crawl_summary", **metrics.to_dict()})
            return metrics
        except CrawlBlockedError as exc:
            metrics.detection_block_events += 1
            self._logger.warning(
                "crawl_stopped_detection_block",
                extra={"event": "crawl_stopped_detection_block", "error": str(exc)},
            )
            self._logger.info("crawl_summary", extra={"event": "crawl_summary", **metrics.to_dict()})
            return metrics

        metrics.popup_detected_events += self._search_crawler.last_popup_detected_events
        metrics.popup_close_failures += self._search_crawler.last_popup_close_failures
        metrics.total_found = (
            self._search_crawler.last_reported_total_found
            if self._search_crawler.last_reported_total_found is not None
            else len(search_results)
        )

        # Mỗi TBMT được xử lý độc lập; lỗi của 1 item không làm dừng toàn bộ run.
        for index, result in enumerate(search_results):
            if index >= self._settings.max_tbmt_per_run:
                break
            if index > 0:
                delay_ms = random_delay_ms(
                    self._settings.min_tbmt_page_delay_ms,
                    self._settings.max_tbmt_page_delay_ms,
                )
                await asyncio.sleep(delay_ms / 1000.0)
            try:
                await self._process_one(result=result, metrics=metrics)
            except CrawlBlockedError as exc:
                metrics.detection_block_events += 1
                self._logger.warning(
                    "crawl_stopped_detection_block",
                    extra={
                        "event": "crawl_stopped_detection_block",
                        "ma_tbmt": result.ma_tbmt,
                        "error": str(exc),
                    },
                )
                break
            except Exception as exc:  # pragma: no cover - catches unpredictable runtime errors
                metrics.error_count += 1
                self._logger.exception(
                    "tbmt_processing_error",
                    extra={"event": "tbmt_processing_error", "ma_tbmt": result.ma_tbmt, "error": str(exc)},
                )

        self._logger.info("crawl_summary", extra={"event": "crawl_summary", **metrics.to_dict()})
        return metrics

    async def _process_one(self, result: SearchResult, metrics: RunMetrics) -> None:
        if not getattr(self._settings, "tbmt_auto_document_extraction_enabled", True):
            metrics.skipped_no_technical_spec += 1
            self._logger.info(
                "tbmt_auto_document_extraction_disabled",
                extra={
                    "event": "tbmt_auto_document_extraction_disabled",
                    "ma_tbmt": result.ma_tbmt,
                    "detail_url": result.detail_url,
                },
            )
            return

        # Bu?c 1: v�o trang chi ti?t d? l?y danh s�ch t�i li?u k? thu?t c?a TBMT.
        try:
            detail = await self._detail_crawler.fetch_detail(
                detail_url=result.detail_url,
                expected_ma_tbmt=result.ma_tbmt,
            )
        except PopupCloseError as exc:
            metrics.popup_close_failures += 1
            self._logger.warning(
                "tbmt_skipped_popup_close_failed",
                extra={"event": "tbmt_skipped_popup_close_failed", "ma_tbmt": result.ma_tbmt, "error": str(exc)},
            )
            return

        metrics.popup_detected_events += detail.popup_detected_events
        metrics.popup_close_failures += detail.popup_close_failures
        if not detail.technical_document_urls:
            metrics.skipped_no_technical_spec += 1
            self._logger.info(
                "tbmt_skipped_no_tech_file",
                extra={"event": "tbmt_skipped_no_tech_file", "ma_tbmt": result.ma_tbmt},
            )
            return

        text_chunks: list[str] = []
        temporary_files: list[Path] = []

        # Bước 2: tải và trích xuất text từ tất cả file đính kèm.
        # Chú ý: một file lỗi/không hỗ trợ chỉ bị skip, không làm hỏng cả TBMT.
        for document_url in detail.technical_document_urls:
            try:
                downloaded = self._downloader.download(document_url)
                temporary_files.append(downloaded.path)
            except FileDownloadError as exc:
                self._logger.warning(
                    "document_download_failed",
                    extra={
                        "event": "document_download_failed",
                        "ma_tbmt": result.ma_tbmt,
                        "document_url": document_url,
                        "error": str(exc),
                    },
                )
                continue

            try:
                text = self._extractor.extract_text(downloaded.path)
            except UnsupportedFormatError:
                self._logger.info(
                    "document_skipped_unsupported_format",
                    extra={
                        "event": "document_skipped_unsupported_format",
                        "ma_tbmt": result.ma_tbmt,
                        "document_url": document_url,
                    },
                )
                continue
            except Exception as exc:
                self._logger.warning(
                    "text_extraction_failed",
                    extra={
                        "event": "text_extraction_failed",
                        "ma_tbmt": result.ma_tbmt,
                        "document_url": document_url,
                        "error": str(exc),
                    },
                )
                continue

            if text.strip():
                text_chunks.append(text)

        if self._settings.keep_downloaded_files:
            self._logger.info(
                "temporary_files_kept",
                extra={
                    "event": "temporary_files_kept",
                    "ma_tbmt": result.ma_tbmt,
                    "count": len(temporary_files),
                },
            )
        else:
            self._cleanup_temporary_files(temporary_files)

        if not text_chunks:
            metrics.skipped_no_technical_spec += 1
            self._logger.info(
                "tbmt_skipped_no_extracted_text",
                extra={"event": "tbmt_skipped_no_extracted_text", "ma_tbmt": result.ma_tbmt},
            )
            return

        raw_text = "\n\n".join(text_chunks)

        # Ch? ti?p t?c nh?ng g�i du?c classifier x�c nh?n l� hardware.
        # ��y l� "c?a l?c" quan tr?ng d? tr�nh dua noise v�o spec/matching/vector DB.
        classification = self._classifier.classify(raw_text)
        if not classification.is_hardware:
            if classification.reason_code == NON_HARDWARE_PROCUREMENT:
                metrics.skipped_non_hardware += 1
            elif classification.reason_code == NO_TECHNICAL_SPECIFICATION_FOUND:
                metrics.skipped_no_technical_spec += 1
            else:
                metrics.error_count += 1
            self._logger.info(
                "tbmt_skipped_by_classifier",
                extra={
                    "event": "tbmt_skipped_by_classifier",
                    "ma_tbmt": result.ma_tbmt,
                    "reason_code": classification.reason_code,
                    "hardware_score": classification.hardware_score,
                    "service_score": classification.service_score,
                    "metric_hits": classification.metric_hits,
                },
            )
            return

        if classification.reason_code != HARDWARE_CONFIRMED:
            metrics.error_count += 1
            return

        # Rút gọn raw text thành technical spec có thể xử lý được,
        # sau đó có thể bổ sung thêm hint từ XNK nếu bật tính năng này.
        spec_result = self._spec_extractor.extract(raw_text)
        if self._settings.xnk_spec_enrichment_enabled:
            enriched_spec_text, enriched_product_type, xnk_enrichment_mode = self._enrich_spec_with_xnk(
                title=result.title,
                raw_text=raw_text,
                technical_spec_text=spec_result.technical_spec_text,
                product_type=spec_result.product_type,
            )
            if xnk_enrichment_mode is not None:
                self._logger.info(
                    "xnk_spec_enrichment_applied",
                    extra={
                        "event": "xnk_spec_enrichment_applied",
                        "ma_tbmt": result.ma_tbmt,
                        "mode": xnk_enrichment_mode,
                        "product_type": enriched_product_type,
                    },
                )
        else:
            enriched_spec_text = spec_result.technical_spec_text
            enriched_product_type = spec_result.product_type

        if not enriched_spec_text.strip():
            metrics.skipped_no_technical_spec += 1
            self._logger.info(
                "tbmt_skipped_empty_spec_after_extraction",
                extra={"event": "tbmt_skipped_empty_spec_after_extraction", "ma_tbmt": result.ma_tbmt},
            )
            return

        # T�ch technical spec th�nh t?ng block thi?t b? d? retrieval theo t?ng item,
        # đồng thời tổng hợp supplier hint cho mục đích hiển thị và lưu kết quả.
        device_blocks = self._device_matcher.extract_device_blocks(
            technical_spec_text=enriched_spec_text,
            fallback_product_type=enriched_product_type,
        )
        product_type_summary = TbmtDeviceMatcher.summarize_product_types(
            [item.product_type for item in device_blocks],
            fallback_product_type=enriched_product_type,
        )
        supplier_hints_by_product_type: dict[str, tuple[str, ...]] = {}
        for item in device_blocks:
            product_type = (item.product_type or "").strip()
            if not product_type or product_type in supplier_hints_by_product_type:
                continue
            supplier_hints_by_product_type[product_type] = self._product_matcher.discover_suppliers_by_product_type(
                product_type=product_type,
            )
        suppliers = TbmtDeviceMatcher.format_suppliers_by_product_type(
            [item.product_type for item in device_blocks],
            supplier_hints_by_product_type=supplier_hints_by_product_type,
        )
        normalized_specs_by_block = self._extract_tbmt_normalized_specs_by_block(device_blocks)
        with self._repository.begin():
            normalized_tbmt_count = self._replace_tbmt_normalized_specs(
                ma_tbmt=result.ma_tbmt,
                device_blocks=device_blocks,
                normalized_specs_by_block=normalized_specs_by_block,
                commit=False,
            )
            vector_count = self._upsert_product_vectors(
                ma_tbmt=result.ma_tbmt,
                device_blocks=device_blocks,
                commit=False,
            )
            device_matches = self._retrieve_vector_matches(
                device_blocks,
                normalized_specs_by_block=normalized_specs_by_block,
            )
            matched_product_name = TbmtDeviceMatcher.format_matched_product_names(device_matches)
            datasheet_url = TbmtDeviceMatcher.format_datasheet_urls(device_matches)

            upsert_action = self._repository.upsert_record_by_ma_tbmt(
                TbmtInsertData(
                    ma_tbmt=result.ma_tbmt,
                    title=result.title,
                    product_type=product_type_summary,
                    technical_spec_text=enriched_spec_text,
                    matched_product_name=matched_product_name,
                    datasheet_url=datasheet_url,
                    source_url=result.detail_url,
                    raw_extracted_text=raw_text,
                    spec_extractor_version=TECHNICAL_SPEC_EXTRACTOR_VERSION,
                    suppliers=suppliers,
                ),
                commit=False,
            )

        # B?n ghi TBMT luu summary c?p g�i th?u; vector rows d� du?c c?p nh?t ri�ng ? ph�a tr�n
        # d? ph?c v? retrieval c?p thi?t b? cho c�c l?n ch?y sau.
        self._logger.info(
            "device_matching_completed",
            extra={
                "event": "device_matching_completed",
                "ma_tbmt": result.ma_tbmt,
                "device_count": len(device_matches),
                "matched_count": sum(1 for item in device_matches if item.matched_product_name),
                "datasheet_count": sum(1 for item in device_matches if item.datasheet_url),
                "normalized_tbmt_count": normalized_tbmt_count,
            },
        )
        if upsert_action != "failed":
            metrics.success_count += 1
            self._logger.info(
                "tbmt_processed_success",
                extra={
                    "event": "tbmt_processed_success",
                    "ma_tbmt": result.ma_tbmt,
                    "product_type": product_type_summary,
                    "matched_product_name": matched_product_name,
                    "vector_indexed_count": vector_count,
                    "normalized_tbmt_count": normalized_tbmt_count,
                    "db_action": upsert_action,
                },
            )
        else:
            metrics.error_count += 1
            self._logger.warning(
                "tbmt_upsert_failed",
                extra={"event": "tbmt_upsert_failed", "ma_tbmt": result.ma_tbmt},
            )

    def _enrich_spec_with_xnk(
        self,
        *,
        title: str,
        raw_text: str,
        technical_spec_text: str,
        product_type: str,
    ) -> tuple[str, str, str | None]:
        normalized_spec = (technical_spec_text or "").strip()
        normalized_product_type = (product_type or "").strip()
        if not self._xnk_spec_hints_by_product_type:
            return normalized_spec, normalized_product_type, None

        # XNK chỉ can thiệp theo 3 mode:
        # - fallback khi spec rỗng
        # - append khi spec qu� ng?n
        # - ch? s?a product_type n?u spec hi?n t?i d� d? d�i
        hint_product_type, hint_spec = select_xnk_spec_hint(
            hints_by_product_type=self._xnk_spec_hints_by_product_type,
            preferred_product_type=normalized_product_type,
            context_text=f"{title}\n{raw_text[:2000]}",
        )
        if not hint_spec:
            return normalized_spec, normalized_product_type, None

        resolved_product_type = normalized_product_type
        if self._is_generic_product_type(resolved_product_type) and hint_product_type:
            resolved_product_type = hint_product_type

        if not normalized_spec:
            return hint_spec, resolved_product_type, "fallback_empty_spec"

        min_chars = max(80, int(self._settings.xnk_spec_enrichment_min_chars))
        if len(normalized_spec) >= min_chars:
            if resolved_product_type != normalized_product_type:
                return normalized_spec, resolved_product_type, "product_type_only"
            return normalized_spec, normalized_product_type, None

        compact_spec = re.sub(r"\s+", " ", normalized_spec).strip().lower()
        compact_hint = re.sub(r"\s+", " ", hint_spec).strip().lower()
        if compact_hint and compact_hint not in compact_spec:
            merged = f"{normalized_spec}\nXNK hint: {hint_spec}"
            return merged, resolved_product_type, "append_short_spec"
        return normalized_spec, resolved_product_type, "product_type_only"

    @staticmethod
    def _is_generic_product_type(value: str | None) -> bool:
        candidate = (value or "").strip().lower()
        return candidate in {"", "hardware equipment"}

    def _upsert_xnk_spec_hint_vectors(self) -> int:
        if not self._xnk_hint_profiles:
            return 0

        # Đưa XNK hint vào vector index như một nguồn "datasheet ảo",
        # để retrieval có thêm bộ tri thức khi catalog/datasheet thật còn mỏng.
        rows: list[ProductVectorInsertData] = []
        ordered_profiles = sorted(
            self._xnk_hint_profiles,
            key=lambda item: (0 if item.hs6_code is None else 1, item.product_type.lower(), item.hs6_code or ""),
        )
        for index, profile in enumerate(ordered_profiles, start=1):
            product_type = (profile.product_type or "").strip()
            spec_text = (profile.technical_spec_text or "").strip()
            hs6_code = (profile.hs6_code or "").strip()
            if not product_type or not spec_text:
                continue

            ma_tbmt = "XNK-SPEC-HINTS"
            product_name = f"XNK spec hint - {product_type}"
            device_label = f"XNK {product_type}"
            xnk_url = self._build_xnk_spec_url(product_type)
            if hs6_code:
                ma_tbmt = "XNK-HS6-SPEC-HINTS"
                product_name = f"XNK HS6 spec hint - {hs6_code} - {product_type}"
                device_label = f"XNK HS6 {hs6_code} | {product_type}"
                xnk_url = self._build_xnk_hs6_spec_url(hs6_code=hs6_code, product_type=product_type)

            profile_text = spec_text
            classification_mode = (profile.classification_mode or "").strip()
            if classification_mode:
                profile_text = f"{profile_text}\nclassification_mode: {classification_mode}"
            document = self._vector_indexer.build_document(
                ma_tbmt=ma_tbmt,
                device_index=index,
                device_label=device_label,
                product_type=product_type,
                supplier=None,
                product_name=product_name,
                datasheet_url=xnk_url,
                product_profile_text=profile_text,
            )
            rows.append(
                ProductVectorInsertData(
                    vector_key=document.vector_key,
                    ma_tbmt=ma_tbmt,
                    device_index=document.device_index,
                    product_type=document.product_type,
                    supplier=document.supplier,
                    product_name=document.product_name,
                    datasheet_url=document.datasheet_url,
                    content=document.content,
                    embedding=document.embedding_json,
                )
            )

        if not rows:
            return 0

        upserted = self._repository.upsert_product_vectors(rows)
        if upserted:
            self._logger.info(
                "xnk_spec_vectors_upserted",
                extra={
                    "event": "xnk_spec_vectors_upserted",
                    "rows": upserted,
                    "hint_count": len(rows),
                    "product_hint_count": sum(1 for item in ordered_profiles if not item.hs6_code),
                    "hs6_hint_count": sum(1 for item in ordered_profiles if item.hs6_code),
                },
            )
        return upserted

    def _build_retrieval_service(self):
        from src.services.retrieval_service import DatasheetRetrievalService

        return DatasheetRetrievalService(
            settings=self._settings,
            repository=self._repository,
            vector_indexer=self._vector_indexer,
        )

    @staticmethod
    def _build_xnk_spec_url(product_type: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", (product_type or "").strip().lower()).strip("-")
        if not slug:
            slug = "hardware"
        return f"{_XNK_SPEC_URL_PREFIX}{slug}"

    @staticmethod
    def _build_xnk_hs6_spec_url(*, hs6_code: str, product_type: str | None = None) -> str:
        normalized_hs6 = re.sub(r"[^0-9]+", "", (hs6_code or "").strip())[:6]
        if not normalized_hs6:
            normalized_hs6 = "000000"
        product_slug = re.sub(r"[^a-z0-9]+", "-", (product_type or "").strip().lower()).strip("-")
        if product_slug:
            return f"{_XNK_SPEC_URL_PREFIX}hs6/{normalized_hs6}/{product_slug}"
        return f"{_XNK_SPEC_URL_PREFIX}hs6/{normalized_hs6}"

    def _cleanup_temporary_files(self, files: list[Path]) -> None:
        for file_path in files:
            try:
                if file_path.exists():
                    os.remove(file_path)
            except OSError:
                self._logger.warning(
                    "cleanup_failed",
                    extra={"event": "cleanup_failed", "file_path": str(file_path)},
                )

    def _upsert_product_vectors(self, ma_tbmt: str, device_blocks, *, commit: bool = True) -> int:
        if not self._settings.vector_index_enabled:
            return 0

        # Mỗi product_type trong 1 TBMT sẽ có tối đa 1 vector row đại diện.
        # Mục tiêu là lưu profile sản phẩm/datasheet để dùng lại cho retrieval về sau.
        unique_product_types: list[str] = []
        seen: set[str] = set()
        for block in device_blocks:
            product_type = (block.product_type or "").strip()
            if not product_type or product_type in seen:
                continue
            seen.add(product_type)
            unique_product_types.append(product_type)

        vector_rows: list[ProductVectorInsertData] = []
        raw_text_rows: list[DatasheetTextCacheInsertData] = []
        metadata_rows: list[DatasheetMetadataInsertData] = []
        structured_rows: list[DatasheetStructuredSpecInsertData] = []
        normalized_rows: list[DatasheetNormalizedSpecInsertData] = []
        for index, product_type in enumerate(unique_product_types, start=1):
            supplier_hints = self._product_matcher.supplier_hints_for_product_type(product_type)
            datasheet_url = self._product_matcher.search_datasheet_by_product_type(
                product_type=product_type,
                supplier_hints=supplier_hints,
            )
            if not datasheet_url:
                continue
            datasheet_text = self._extract_datasheet_text(
                ma_tbmt=ma_tbmt,
                product_type=product_type,
                datasheet_url=datasheet_url,
            )
            if not datasheet_text:
                continue
            profile_datasheet_text = datasheet_text[:12000] if len(datasheet_text) > 12000 else datasheet_text
            profile = self._product_matcher.build_product_profile(
                product_type=product_type,
                matched_product_name=None,
                datasheet_url=datasheet_url,
                datasheet_text=profile_datasheet_text,
                supplier_hints=supplier_hints,
            )
            document = self._vector_indexer.build_document(
                ma_tbmt=ma_tbmt,
                device_index=index,
                device_label=product_type,
                product_type=profile.product_type,
                supplier=profile.supplier,
                product_name=profile.product_name,
                datasheet_url=profile.datasheet_url,
                product_profile_text=profile.summary_text,
            )
            vector_rows.append(
                ProductVectorInsertData(
                    vector_key=document.vector_key,
                    ma_tbmt=ma_tbmt,
                    device_index=document.device_index,
                    product_type=document.product_type,
                    supplier=document.supplier,
                    product_name=document.product_name,
                    datasheet_url=document.datasheet_url,
                    content=document.content,
                    embedding=document.embedding_json,
                )
            )
            storage_datasheet_url = profile.datasheet_url or datasheet_url
            raw_text_rows.append(
                DatasheetTextCacheInsertData(
                    datasheet_url=storage_datasheet_url,
                    raw_text=datasheet_text,
                )
            )
            metadata_enrichment = infer_datasheet_metadata_enrichment(
                product_type=profile.product_type,
                product_name=profile.product_name,
                datasheet_content=datasheet_text,
            )
            metadata_rows.append(
                DatasheetMetadataInsertData(
                    datasheet_url=storage_datasheet_url,
                    product_type=profile.product_type,
                    product_subtype=metadata_enrichment.product_subtype,
                    supplier=profile.supplier,
                    product_name=profile.product_name,
                    model_hint=profile.model_hint,
                    capabilities=metadata_enrichment.capabilities,
                    secondary_product_types=metadata_enrichment.secondary_product_types,
                    source_kind="tbmt_pipeline",
                    content_hash=hashlib.sha256(datasheet_text.encode("utf-8")).hexdigest(),
                )
            )
            # Ưu tiên sử dụng Codex nếu được bật, sau đó đến DeepSeek CLI, Ollama, cuối cùng là Regex
            if self._datasheet_structured_specs_codex_extractor is not None:
                structured_outcome = extract_structured_datasheet_specs_with_codex_fallback(
                    datasheet_text,
                    codex_extractor=self._datasheet_structured_specs_codex_extractor,
                )
                if structured_outcome.codex_error:
                    self._logger.warning(
                        "datasheet_structured_specs_codex_extraction_failed",
                        extra={
                            "event": "datasheet_structured_specs_codex_extraction_failed",
                            "datasheet_url": storage_datasheet_url,
                            "product_name": profile.product_name,
                            "product_type": profile.product_type,
                            "error": structured_outcome.codex_error,
                        },
                    )
            elif self._datasheet_structured_specs_deepseek_extractor is not None:
                structured_outcome = extract_structured_datasheet_specs_with_deepseek_fallback(
                    datasheet_text,
                    deepseek_extractor=self._datasheet_structured_specs_deepseek_extractor,
                )
                if getattr(structured_outcome, "deepseek_error", None):
                    self._logger.warning(
                        "datasheet_structured_specs_deepseek_cli_extraction_failed",
                        extra={
                            "event": "datasheet_structured_specs_deepseek_cli_extraction_failed",
                            "datasheet_url": storage_datasheet_url,
                            "product_name": profile.product_name,
                            "product_type": profile.product_type,
                            "error": getattr(structured_outcome, "deepseek_error"),
                        },
                    )
            else:
                structured_outcome = extract_structured_datasheet_specs_with_ollama_fallback(
                    datasheet_text,
                    ollama_extractor=self._datasheet_structured_specs_ollama_extractor,
                )
                if getattr(structured_outcome, "ollama_error", None):
                    self._logger.warning(
                        "datasheet_structured_specs_ollama_extraction_failed",
                        extra={
                            "event": "datasheet_structured_specs_ollama_extraction_failed",
                            "datasheet_url": storage_datasheet_url,
                            "product_name": profile.product_name,
                            "product_type": profile.product_type,
                            "error": getattr(structured_outcome, "ollama_error"),
                        },
                    )
            structured_specs = list(structured_outcome.entries)
            if structured_specs:
                structured_spec_dicts = [entry.to_dict() for entry in structured_specs]
                structured_rows.append(
                    DatasheetStructuredSpecInsertData(
                        datasheet_url=storage_datasheet_url,
                        product_type=profile.product_type,
                        entry_count=len(structured_specs),
                        specs_json=serialize_structured_datasheet_specs(structured_specs),
                        source_kind="tbmt_pipeline",
                        content_hash=build_structured_specs_content_hash(
                            datasheet_text,
                            extraction_profile=(
                                self._datasheet_structured_specs_codex_extractor.content_hash_profile
                                if self._datasheet_structured_specs_codex_extractor is not None
                                else (
                                    self._datasheet_structured_specs_deepseek_extractor.content_hash_profile
                                    if self._datasheet_structured_specs_deepseek_extractor is not None
                                    else (
                                        self._datasheet_structured_specs_ollama_extractor.content_hash_profile
                                        if self._datasheet_structured_specs_ollama_extractor is not None
                                        else "rule"
                                    )
                                )
                            ),
                        ),
                    )
                )
                if supports_datasheet_normalized_specs(profile.product_type):
                    normalized_specs = extract_normalized_structured_specs(
                        product_type=profile.product_type,
                        product_subtype=metadata_enrichment.product_subtype,
                        structured_specs=structured_spec_dicts,
                    )
                    if normalized_specs:
                        normalized_rows.append(
                            DatasheetNormalizedSpecInsertData(
                                datasheet_url=storage_datasheet_url,
                                product_type=profile.product_type,
                                entry_count=len(normalized_specs),
                                specs_json=serialize_normalized_datasheet_specs(normalized_specs),
                                source_kind="tbmt_pipeline",
                                content_hash=build_normalized_specs_content_hash(
                                    product_type=profile.product_type,
                                    product_subtype=metadata_enrichment.product_subtype,
                                    structured_specs=structured_spec_dicts,
                                ),
                            )
                        )

        if not vector_rows:
            return 0
        upserted_count = self._repository.upsert_product_vectors(vector_rows, commit=False)
        self._repository.upsert_datasheet_text_cache(raw_text_rows, commit=False)
        self._repository.upsert_datasheet_metadata(metadata_rows, commit=False)
        self._repository.upsert_datasheet_structured_specs(structured_rows, commit=False)
        self._repository.upsert_datasheet_normalized_specs(normalized_rows, commit=False)
        if commit and not self._repository.commit():
            return 0
        self._logger.info(
            "product_vector_indexed",
            extra={
                "event": "product_vector_indexed",
                "ma_tbmt": ma_tbmt,
                "rows": upserted_count,
            },
        )
        return upserted_count

    def _extract_tbmt_normalized_specs_by_block(self, device_blocks) -> dict[int, list[Any]]:
        output: dict[int, list[Any]] = {}
        for block in device_blocks or []:
            try:
                block_index = int(getattr(block, "index", 0) or 0)
            except (TypeError, ValueError):
                continue
            if block_index <= 0:
                continue
            technical_spec_text = str(getattr(block, "text", "") or "").strip()
            normalized_specs = extract_normalized_tbmt_specs(
                technical_spec_text=getattr(block, "text", ""),
                product_type=getattr(block, "product_type", ""),
                device_label=getattr(block, "label", ""),
                codex_extractor=self._datasheet_structured_specs_codex_extractor,
            )
            if normalized_specs:
                output[block_index] = normalized_specs
        return output

    def _replace_tbmt_normalized_specs(
        self,
        *,
        ma_tbmt: str,
        device_blocks,
        normalized_specs_by_block: dict[int, list[Any]] | None = None,
        commit: bool = True,
    ) -> int:
        normalized_specs_by_block = normalized_specs_by_block or {}
        items: list[TbmtNormalizedSpecInsertData] = []
        for block in device_blocks or []:
            try:
                block_index = int(getattr(block, "index", 0) or 0)
            except (TypeError, ValueError):
                continue
            if block_index <= 0:
                continue
            normalized_specs = normalized_specs_by_block.get(block_index, [])
            if not normalized_specs:
                continue
            block_text = str(getattr(block, "text", "") or "").strip()
            product_type = str(getattr(block, "product_type", "") or "").strip()
            device_label = str(getattr(block, "label", "") or "").strip()
            items.append(
                TbmtNormalizedSpecInsertData(
                    ma_tbmt=ma_tbmt,
                    device_index=block_index,
                    device_label=device_label or None,
                    product_type=product_type or None,
                    technical_spec_text=block_text or None,
                    entry_count=len(normalized_specs),
                    specs_json=serialize_normalized_tbmt_specs(normalized_specs),
                    source_kind="tbmt_device_block",
                    content_hash=build_tbmt_normalized_specs_content_hash(
                        product_type=product_type,
                        device_label=device_label,
                        technical_spec_text=block_text,
                    ),
                )
            )
        written = self._repository.replace_tbmt_normalized_specs(ma_tbmt=ma_tbmt, items=items, commit=commit)
        self._logger.info(
            "tbmt_normalized_specs_updated",
            extra={
                "event": "tbmt_normalized_specs_updated",
                "ma_tbmt": ma_tbmt,
                "device_count": len(device_blocks or []),
                "normalized_blocks": len(items),
                "rows_written": written,
            },
        )
        return written

    def _retrieve_vector_matches(self, device_blocks, *, normalized_specs_by_block: dict[int, list[Any]] | None = None) -> list[DeviceMatch]:
        # Cho mỗi block thiết bị:
        # build query -> lấy candidate theo vector -> rerank theo datasheet -> format URL để hiển thị/lưu.
        retrieval_service = self._build_retrieval_service()
        output: list[DeviceMatch] = []
        normalized_specs_by_block = normalized_specs_by_block or {}
        for block in device_blocks:
            normalized_specs = normalized_specs_by_block.get(int(getattr(block, "index", 0) or 0), [])
            output.append(
                retrieval_service.build_device_match(
                    index=int(getattr(block, "index", 0) or 0),
                    label=str(getattr(block, "label", "") or ""),
                    technical_spec_text=str(getattr(block, "text", "") or ""),
                    product_type=getattr(block, "product_type", None),
                    normalized_specs=normalized_specs,
                )
            )
        return output

    @classmethod
    def _filter_incompatible_matches(
        cls,
        *,
        matches,
        block_label: str,
        block_text: str,
        product_type: str | None,
    ):
        return filter_incompatible_matches_helper(
            matches=matches,
            block_label=block_label,
            block_text=block_text,
            product_type=product_type,
            is_vector_match_compatible_fn=cls._is_vector_match_compatible,
        )

    @classmethod
    def _collect_compatible_vector_matches(
        cls,
        *,
        repository,
        query_embedding,
        product_type: str | None,
        block_label: str,
        block_text: str,
        min_score: float,
        top_k: int,
        xnk_retrieval_enabled: bool,
        strict_product_type_matching: bool,
        exclude_icecat: bool = False,
        log_fn=None,
    ):
        return collect_compatible_vector_matches(
            repository=repository,
            query_embedding=query_embedding,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            min_score=min_score,
            top_k=top_k,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            strict_product_type_matching=strict_product_type_matching,
            normalize_text_fn=cls._normalize_match_text,
            candidate_pool_sizes_fn=cls._candidate_pool_sizes,
            estimate_rerank_candidate_target_fn=cls._estimate_rerank_candidate_target,
            estimate_scoped_candidate_pool_limit_fn=cls._estimate_scoped_candidate_pool_limit,
            should_keep_expanding_scoped_monitor_pool_fn=cls._should_keep_expanding_scoped_monitor_pool,
            should_force_keyword_fallback_for_large_monitor_fn=cls._should_force_keyword_fallback_for_large_monitor,
            collect_keyword_fallback_matches_fn=cls._collect_keyword_fallback_matches,
            collect_server_workstation_fallback_matches_fn=cls._collect_server_workstation_fallback_matches,
            filter_incompatible_matches_fn=cls._filter_incompatible_matches,
            filter_disabled_sources_fn=cls._filter_disabled_sources,
            dedupe_ranked_matches_fn=cls._dedupe_ranked_matches,
            select_pre_rerank_candidates_fn=cls._select_pre_rerank_candidates,
            exclude_icecat=exclude_icecat,
            log_fn=log_fn,
        )

    @classmethod
    def _collect_server_workstation_fallback_matches(
        cls,
        *,
        repository,
        query_embedding,
        product_type: str | None,
        block_label: str,
        block_text: str,
        min_score: float,
        xnk_retrieval_enabled: bool,
        candidate_pool_k: int,
        max_candidate_pool_k: int,
        rerank_candidate_target: int,
        exclude_icecat: bool = False,
        log_fn=None,
    ):
        return collect_server_workstation_fallback_matches(
            repository=repository,
            query_embedding=query_embedding,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            min_score=min_score,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            candidate_pool_k=candidate_pool_k,
            max_candidate_pool_k=max_candidate_pool_k,
            rerank_candidate_target=rerank_candidate_target,
            normalize_text_fn=cls._normalize_match_text,
            server_block_allows_workstation_fallback_fn=cls._server_block_allows_workstation_fallback,
            candidate_pool_sizes_fn=cls._candidate_pool_sizes,
            filter_incompatible_matches_fn=cls._filter_incompatible_matches,
            filter_disabled_sources_fn=cls._filter_disabled_sources,
            dedupe_ranked_matches_fn=cls._dedupe_ranked_matches,
            select_pre_rerank_candidates_fn=cls._select_pre_rerank_candidates,
            exclude_icecat=exclude_icecat,
            log_fn=log_fn,
        )

    @classmethod
    def _collect_keyword_fallback_matches(
        cls,
        *,
        repository,
        product_type: str | None,
        block_label: str,
        block_text: str,
        top_k: int,
        xnk_retrieval_enabled: bool,
        limit: int,
        force: bool = False,
        exclude_icecat: bool = False,
        log_fn=None,
    ):
        return collect_keyword_fallback_matches(
            repository=repository,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            top_k=top_k,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            limit=limit,
            force=force,
            block_has_sparse_specs_fn=cls._block_has_sparse_specs,
            extract_keyword_search_terms_fn=cls._extract_keyword_search_terms,
            augment_monitor_keyword_terms_fn=cls._augment_monitor_keyword_terms,
            filter_incompatible_matches_fn=cls._filter_incompatible_matches,
            filter_disabled_sources_fn=cls._filter_disabled_sources,
            dedupe_ranked_matches_fn=cls._dedupe_ranked_matches,
            select_pre_rerank_candidates_fn=cls._select_pre_rerank_candidates,
            exclude_icecat=exclude_icecat,
            log_fn=log_fn,
        )

    @classmethod
    def _should_force_keyword_fallback_for_large_monitor(
        cls,
        *,
        product_type: str | None,
        block_label: str,
        block_text: str,
        matches,
    ) -> bool:
        return should_force_keyword_fallback_for_large_monitor(
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            matches=matches,
            normalize_text_fn=cls._normalize_match_text,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
            monitor_candidate_is_device_fn=cls._monitor_candidate_is_device,
        )

    @classmethod
    def _augment_monitor_keyword_terms(
        cls,
        *,
        keywords: list[str],
        product_type: str | None,
        block_label: str | None,
        block_text: str | None,
    ) -> list[str]:
        return augment_monitor_keyword_terms(
            keywords=keywords,
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            normalize_text_fn=cls._normalize_match_text,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
        )

    @staticmethod
    def _candidate_pool_sizes(start: int, limit: int) -> list[int]:
        return candidate_pool_sizes(start, limit)

    @classmethod
    def _estimate_scoped_candidate_pool_limit(
        cls,
        *,
        product_type: str | None,
        block_label: str,
        block_text: str,
        candidate_pool_k: int,
    ) -> int:
        return estimate_scoped_candidate_pool_limit(
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            candidate_pool_k=candidate_pool_k,
            normalize_text_fn=cls._normalize_match_text,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
        )

    @classmethod
    def _estimate_rerank_candidate_target(
        cls,
        *,
        product_type: str | None,
        block_label: str,
        block_text: str,
        top_k: int,
    ) -> int:
        return estimate_rerank_candidate_target(
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            top_k=top_k,
            normalize_text_fn=cls._normalize_match_text,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
        )

    @classmethod
    def _select_pre_rerank_candidates(
        cls,
        *,
        matches,
        technical_spec_text: str,
        product_type: str | None,
        limit: int,
    ):
        return select_pre_rerank_candidates(
            matches=matches,
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            limit=limit,
            normalize_match_text_fn=cls._normalize_match_text,
            within_type_score_fn=cls._score_within_type_compatibility,
            camera_subtype_score_fn=cls._score_camera_subtype_compatibility,
            url_quality_fn=cls._score_datasheet_url_quality,
        )

    @classmethod
    def _should_keep_expanding_scoped_monitor_pool(
        cls,
        *,
        product_type: str | None,
        block_label: str,
        block_text: str,
        matches,
    ) -> bool:
        return should_keep_expanding_scoped_monitor_pool(
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            matches=matches,
            normalize_text_fn=cls._normalize_match_text,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
            score_within_type_fn=cls._score_within_type_compatibility,
        )

    @classmethod
    def _is_large_monitor_request(cls, *, product_type: str | None, block_label: str, block_text: str) -> bool:
        return is_large_monitor_request(
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            normalize_text_fn=cls._normalize_match_text,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
        )

    @classmethod
    def _filter_disabled_sources(cls, *, matches, xnk_retrieval_enabled: bool):
        return filter_disabled_sources(
            matches=matches,
            xnk_retrieval_enabled=xnk_retrieval_enabled,
            is_xnk_spec_url_fn=cls._is_xnk_spec_url,
        )

    @classmethod
    def _dedupe_ranked_matches(cls, matches):
        return dedupe_ranked_matches(
            matches=matches,
            normalize_match_text_fn=cls._normalize_match_text,
            normalize_datasheet_url_fn=cls._normalize_datasheet_url,
        )

    @classmethod
    def _rerank_matches_by_datasheet_relevance(
        cls,
        *,
        repository,
        technical_spec_text: str,
        product_type: str | None,
        matches,
        normalized_specs: list[Any] | None = None,
        datasheet_reranker=None,
        reranker_top_n: int = 0,
        reranker_weight: float = 0.0,
        schema_score_weight: float = 1.0,
        relevance_score_weight: float = 1.0,
        quality_score_weight: float = 2.0,
        vector_score_weight: float = 3.0,
    ):
        return rerank_matches_by_datasheet_relevance(
            repository=repository,
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            matches=matches,
            normalized_specs=normalized_specs,
            normalize_datasheet_url_fn=cls._normalize_datasheet_url,
            build_relevance_corpus_fn=build_datasheet_relevance_corpus,
            within_type_score_fn=cls._score_within_type_compatibility,
            camera_subtype_score_fn=cls._score_camera_subtype_compatibility,
            schema_alignment_fn=cls._score_normalized_schema_alignment,
            relevance_score_fn=score_datasheet_relevance,
            url_quality_fn=cls._score_datasheet_url_quality,
            datasheet_reranker=datasheet_reranker,
            reranker_top_n=reranker_top_n,
            reranker_weight=reranker_weight,
            schema_score_weight=schema_score_weight,
            relevance_score_weight=relevance_score_weight,
            quality_score_weight=quality_score_weight,
            vector_score_weight=vector_score_weight,
        )

    @staticmethod
    def _normalized_spec_entry_value(item: Any, key: str) -> str:
        return normalized_spec_entry_value(item, key)

    @staticmethod
    def _normalized_spec_entry_bool(item: Any, key: str) -> bool:
        return normalized_spec_entry_bool(item, key)

    @classmethod
    def _parse_first_numeric_value(cls, value: str) -> float | None:
        return parse_first_numeric_value(value)

    @classmethod
    def _schema_values_match(
        cls,
        *,
        comparator: str,
        required_value: str,
        candidate_value: str,
    ) -> bool:
        return schema_values_match(
            comparator=comparator,
            required_value=required_value,
            candidate_value=candidate_value,
            normalize_text_fn=cls._normalize_match_text,
        )

    @classmethod
    def _score_normalized_schema_alignment(
        cls,
        *,
        required_specs: list[Any] | None,
        candidate_specs: list[Any] | None,
        product_type: str | None = None,
    ) -> tuple[int, int, int, bool]:
        return score_normalized_schema_alignment(
            required_specs=required_specs,
            candidate_specs=candidate_specs,
            product_type=product_type,
            normalize_text_fn=cls._normalize_match_text,
        )

    @classmethod
    def _score_within_type_compatibility(
        cls,
        *,
        technical_spec_text: str,
        product_type: str | None,
        match,
        datasheet_content: str,
    ) -> int:
        compatibility_runtime = build_pipeline_datasheet_compatibility_runtime()
        return compatibility_runtime.within_type_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=match,
            datasheet_content=datasheet_content,
        )

    @classmethod
    def _score_monitor_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_monitor_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            monitor_accessory_terms=_MONITOR_ACCESSORY_TERMS,
            monitor_device_signal_terms=_MONITOR_DEVICE_SIGNAL_TERMS,
            monitor_feature_terms=_MONITOR_FEATURE_TERMS,
            monitor_candidate_has_false_signal_fn=cls._monitor_candidate_has_false_signal,
            monitor_candidate_is_device_fn=cls._monitor_candidate_is_device,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
            extract_monitor_candidate_size_fn=cls._extract_monitor_candidate_size,
            score_display_size_similarity_from_sizes_fn=cls._score_display_size_similarity_from_sizes,
            score_interface_group_overlap_fn=cls._score_interface_group_overlap,
            score_term_overlap_fn=cls._score_term_overlap,
        )

    @classmethod
    def _score_camera_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_camera_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            camera_accessory_terms=_CAMERA_ACCESSORY_TERMS,
            camera_device_signal_terms=_CAMERA_DEVICE_SIGNAL_TERMS,
            camera_block_prefers_accessory_fn=cls._camera_block_prefers_accessory,
            camera_candidate_is_accessory_fn=cls._camera_candidate_is_accessory,
            extract_camera_subtypes_fn=cls._extract_camera_subtypes,
        )

    @classmethod
    def _score_biometric_terminal_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        del title_text
        if not cls._biometric_terminal_candidate_is_device(candidate_text):
            return -3
        score = 3
        score += cls._score_term_overlap(
            block_context=block_context,
            candidate_text=candidate_text,
            terms=_BIOMETRIC_TERMINAL_FEATURE_TERMS,
        )
        return score

    @classmethod
    def _score_measurement_instrument_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        del title_text
        if cls._measurement_instrument_candidate_has_false_signal(candidate_text):
            return -3
        if not cls._measurement_instrument_candidate_is_device(block_context=block_context, candidate_text=candidate_text):
            return -3
        score = 3
        score += cls._score_specific_hardware_overlap(
            block_context=block_context,
            candidate_text=candidate_text,
        ) * 2
        score += cls._score_term_overlap(
            block_context=block_context,
            candidate_text=candidate_text,
            terms=_MEASUREMENT_INSTRUMENT_TERMS,
        )
        if "radar" in block_context and "radar" in candidate_text:
            score += 2
        if any(token in block_context for token in ("ban toc do", "do toc do", "speed camera")) and any(
            token in candidate_text for token in ("speed", "traffic", "vehicle speed", "do toc do")
        ):
            score += 1
        return score

    @classmethod
    def _score_computer_accessory_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        del title_text
        if any(token in candidate_text for token in _COMPUTER_ACCESSORY_FALSE_TERMS):
            return -3
        if not cls._computer_accessory_candidate_is_device(candidate_text):
            return -3
        score = 3
        score += cls._score_interface_group_overlap(
            block_context=block_context,
            candidate_text=candidate_text,
            require_overlap=False,
        )
        score += cls._score_term_overlap(
            block_context=block_context,
            candidate_text=candidate_text,
            terms=("thunderbolt", "usb-c", "usb c", "displayport", "hdmi", "ethernet", "pd", "power delivery"),
        )
        return score

    @classmethod
    def _score_server_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_server_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            server_accessory_terms=_SERVER_ACCESSORY_TERMS,
            server_device_terms=_SERVER_DEVICE_TERMS,
            server_component_terms=_SERVER_COMPONENT_TERMS,
            server_feature_terms=_SERVER_FEATURE_TERMS,
            computer_feature_terms=_COMPUTER_FEATURE_TERMS,
            has_requested_component_overlap_fn=cls._has_requested_component_overlap,
            score_specific_hardware_overlap_fn=cls._score_specific_hardware_overlap,
            server_block_prefers_full_system_fn=cls._server_block_prefers_full_system,
            is_server_workstation_fallback_candidate_fn=cls._is_server_workstation_fallback_candidate,
            server_block_allows_workstation_fallback_fn=cls._server_block_allows_workstation_fallback,
            score_term_overlap_fn=cls._score_term_overlap,
        )

    @classmethod
    def _score_computer_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_computer_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            computer_feature_terms=_COMPUTER_FEATURE_TERMS,
            has_computer_noise_signal_fn=cls._has_computer_noise_signal,
            computer_candidate_is_component_only_fn=cls._computer_candidate_is_component_only,
            computer_candidate_has_device_signal_fn=cls._computer_candidate_has_device_signal,
            has_requested_component_overlap_fn=cls._has_requested_component_overlap,
            score_interface_group_overlap_fn=cls._score_interface_group_overlap,
            score_term_overlap_fn=cls._score_term_overlap,
        )

    @classmethod
    def _score_switch_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_switch_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            switch_accessory_terms=_SWITCH_ACCESSORY_TERMS,
            switch_feature_terms=_SWITCH_FEATURE_TERMS,
            score_term_overlap_fn=cls._score_term_overlap,
        )

    @classmethod
    def _score_storage_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_storage_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            storage_accessory_terms=_STORAGE_ACCESSORY_TERMS,
            storage_feature_terms=_STORAGE_FEATURE_TERMS,
            storage_block_prefers_drive_device_fn=cls._storage_block_prefers_drive_device,
            storage_candidate_is_drive_fn=cls._storage_candidate_is_drive,
            storage_candidate_is_recorder_fn=cls._storage_candidate_is_recorder,
            storage_drive_matches_requested_specs_fn=cls._storage_drive_matches_requested_specs,
            score_term_overlap_fn=cls._score_term_overlap,
        )

    @staticmethod
    def _storage_block_prefers_drive_device(block_context: str) -> bool:
        return any(token in block_context for token in _STORAGE_DRIVE_REQUEST_TERMS)

    @staticmethod
    def _storage_candidate_is_drive(candidate_text: str) -> bool:
        if any(token in candidate_text for token in _STORAGE_DRIVE_FALSE_TERMS):
            return False
        return any(token in candidate_text for token in _STORAGE_DRIVE_TERMS) or bool(
            re.search(
                r'\b(?:2\.5|3\.5)\s*(?:inch|in|["”″]|(?=\s*(?:hard\s+drives?|hdd|ssd|internal\s+drive)))',
                candidate_text,
            )
        )

    @staticmethod
    def _storage_candidate_is_recorder(candidate_text: str) -> bool:
        return any(token in candidate_text for token in _STORAGE_RECORDER_TERMS)

    @staticmethod
    def _video_recorder_candidate_has_false_signal(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(token in candidate_text for token in _VIDEO_RECORDER_TERMS):
            return False
        return any(token in candidate_text for token in _VIDEO_RECORDER_FALSE_TERMS)

    @staticmethod
    def _video_recorder_candidate_is_device(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if TbmtPipeline._video_recorder_candidate_has_false_signal(candidate_text):
            return False
        return any(token in candidate_text for token in _VIDEO_RECORDER_TERMS)

    @staticmethod
    def _extract_storage_capacity_values(text: str) -> set[int]:
        values: set[int] = set()
        for match in re.finditer(r"\b(\d+(?:[.,]\d+)?)\s*(tb|gb)\b(?!\s*/?\s*s)", text or "", re.IGNORECASE):
            raw_value = (match.group(1) or "").replace(",", ".")
            unit = (match.group(2) or "").lower()
            try:
                numeric_value = float(raw_value)
            except ValueError:
                continue
            if unit == "tb":
                normalized = int(round(numeric_value * 1024 * 1024))
            else:
                normalized = int(round(numeric_value * 1024))
            values.add(normalized)
        return values

    @staticmethod
    def _extract_storage_rpm_values(text: str) -> set[int]:
        values: set[int] = set()
        for match in re.finditer(r"\b(\d{4,5})\s*rpm\b", text or "", re.IGNORECASE):
            try:
                values.add(int(match.group(1)))
            except (TypeError, ValueError):
                continue
        return values

    @staticmethod
    def _extract_storage_drive_sizes(text: str) -> set[str]:
        sizes: set[str] = set()
        for match in re.finditer(
            r'\b(2\.5|3\.5)\s*(?:inch|in|["”″]|(?=\s*(?:hard\s+drives?|hdd|ssd|internal\s+drive)))',
            text or "",
            re.IGNORECASE,
        ):
            size = re.sub(r"\s+", "", match.group(1) or "")
            if size:
                sizes.add(size)
        return sizes

    @staticmethod
    def _extract_storage_cache_values_mb(text: str) -> set[int]:
        values: set[int] = set()
        for match in re.finditer(r"\b(\d+(?:[.,]\d+)?)\s*mb\b", text or "", re.IGNORECASE):
            raw_value = (match.group(1) or "").replace(",", ".")
            try:
                values.add(int(round(float(raw_value))))
            except ValueError:
                continue
        return values

    @staticmethod
    def _extract_storage_interface_terms(text: str) -> set[str]:
        normalized = TbmtPipeline._normalize_match_text(text)
        interfaces: set[str] = set()
        if "sata" in normalized:
            interfaces.add("sata")
        if "sas" in normalized:
            interfaces.add("sas")
        if "nvme" in normalized:
            interfaces.add("nvme")
        if "pcie" in normalized or "pcie" in normalized:
            interfaces.add("pcie")
        return interfaces

    @classmethod
    def _storage_drive_matches_requested_specs(cls, block_context: str, candidate_text: str) -> bool:
        requested_capacities = cls._extract_storage_capacity_values(block_context)
        candidate_capacities = cls._extract_storage_capacity_values(candidate_text)
        if requested_capacities and candidate_capacities and not requested_capacities.intersection(candidate_capacities):
            return False

        requested_rpms = cls._extract_storage_rpm_values(block_context)
        candidate_rpms = cls._extract_storage_rpm_values(candidate_text)
        if requested_rpms and candidate_rpms and not requested_rpms.intersection(candidate_rpms):
            return False

        requested_sizes = cls._extract_storage_drive_sizes(block_context)
        candidate_sizes = cls._extract_storage_drive_sizes(candidate_text)
        if requested_sizes and candidate_sizes and not requested_sizes.intersection(candidate_sizes):
            return False

        requested_cache_values = cls._extract_storage_cache_values_mb(block_context)
        candidate_cache_values = cls._extract_storage_cache_values_mb(candidate_text)
        if requested_cache_values and candidate_cache_values and not requested_cache_values.intersection(candidate_cache_values):
            return False

        requested_interfaces = cls._extract_storage_interface_terms(block_context)
        candidate_interfaces = cls._extract_storage_interface_terms(candidate_text)
        if requested_interfaces and candidate_interfaces and not requested_interfaces.intersection(candidate_interfaces):
            return False

        return True

    @classmethod
    def _score_conduit_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_conduit_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            conduit_candidate_has_false_signal_fn=cls._conduit_candidate_has_false_signal,
            conduit_candidate_is_device_fn=cls._conduit_candidate_is_device,
            extract_conduit_diameter_tokens_fn=cls._extract_conduit_diameter_tokens,
        )

    @classmethod
    def _score_cable_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_cable_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            cable_feature_terms=_CABLE_FEATURE_TERMS,
            cable_fiber_terms=_CABLE_FIBER_TERMS,
            cable_non_fiber_terms=_CABLE_NON_FIBER_TERMS,
            cable_block_prefers_connector_fn=cls._cable_block_prefers_connector,
            cable_candidate_is_connector_fn=cls._cable_candidate_is_connector,
            cable_block_prefers_electrical_cable_fn=cls._cable_block_prefers_electrical_cable,
            cable_candidate_is_electrical_cable_fn=cls._cable_candidate_is_electrical_cable,
            electrical_cable_query_prefers_installation_wire_fn=cls._electrical_cable_query_prefers_installation_wire,
            electrical_cable_candidate_is_detachable_power_cord_fn=cls._electrical_cable_candidate_is_detachable_power_cord,
            cable_block_prefers_networking_cable_fn=cls._cable_block_prefers_networking_cable,
            cable_candidate_is_networking_cable_fn=cls._cable_candidate_is_networking_cable,
            score_interface_group_overlap_fn=cls._score_interface_group_overlap,
            score_term_overlap_fn=cls._score_term_overlap,
            extract_cable_fiber_alias_groups_fn=cls._extract_cable_fiber_alias_groups,
            extract_fiber_core_count_fn=cls._extract_fiber_core_count,
            extract_interface_groups_fn=cls._extract_interface_groups,
        )

    @classmethod
    def _score_video_recorder_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_video_recorder_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            video_recorder_feature_terms=_VIDEO_RECORDER_FEATURE_TERMS,
            video_recorder_candidate_has_false_signal_fn=cls._video_recorder_candidate_has_false_signal,
            video_recorder_candidate_is_device_fn=cls._video_recorder_candidate_is_device,
            score_term_overlap_fn=cls._score_term_overlap,
        )

    @classmethod
    def _score_video_converter_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_video_converter_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            video_converter_signal_terms=_VIDEO_CONVERTER_SIGNAL_TERMS,
            has_video_converter_false_signal_fn=cls._has_video_converter_false_signal,
            video_converter_query_prefers_av_fn=cls._video_converter_query_prefers_av,
            video_converter_query_prefers_network_fn=cls._video_converter_query_prefers_network,
            video_converter_candidate_has_av_signal_fn=cls._video_converter_candidate_has_av_signal,
            video_converter_candidate_has_network_signal_fn=cls._video_converter_candidate_has_network_signal,
            extract_interface_groups_fn=cls._extract_interface_groups,
            score_interface_group_overlap_fn=cls._score_interface_group_overlap,
        )

    @classmethod
    def _score_media_converter_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_media_converter_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            has_video_converter_false_signal_fn=cls._has_video_converter_false_signal,
            video_converter_query_prefers_network_fn=cls._video_converter_query_prefers_network,
            video_converter_candidate_has_network_signal_fn=cls._video_converter_candidate_has_network_signal,
            media_converter_candidate_has_device_signal_fn=cls._media_converter_candidate_has_device_signal,
            media_converter_query_prefers_module_fn=cls._media_converter_query_prefers_module,
            media_converter_candidate_is_module_only_fn=cls._media_converter_candidate_is_module_only,
            video_converter_candidate_has_av_signal_fn=cls._video_converter_candidate_has_av_signal,
            extract_interface_groups_fn=cls._extract_interface_groups,
            score_interface_group_overlap_fn=cls._score_interface_group_overlap,
        )

    @classmethod
    def _score_network_cabinet_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_network_cabinet_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            network_cabinet_candidate_has_false_signal_fn=cls._network_cabinet_candidate_has_false_signal,
            network_cabinet_candidate_is_device_fn=cls._network_cabinet_candidate_is_device,
            extract_rack_unit_size_fn=cls._extract_rack_unit_size,
            network_cabinet_query_prefers_wall_mount_fn=cls._network_cabinet_query_prefers_wall_mount,
            network_cabinet_candidate_has_wall_mount_signal_fn=cls._network_cabinet_candidate_has_wall_mount_signal,
        )

    @classmethod
    def _score_fiber_enclosure_within_type(cls, *, block_context: str, title_text: str, candidate_text: str) -> int:
        return score_fiber_enclosure_within_type_rule(
            block_context=block_context,
            title_text=title_text,
            candidate_text=candidate_text,
            fiber_enclosure_candidate_has_false_signal_fn=cls._fiber_enclosure_candidate_has_false_signal,
            fiber_enclosure_candidate_is_device_fn=cls._fiber_enclosure_candidate_is_device,
            extract_fiber_enclosure_capacity_fn=cls._extract_fiber_enclosure_capacity,
        )

    @classmethod
    def _is_server_workstation_fallback_candidate(cls, candidate_text: str) -> bool:
        if "mobile workstation" in candidate_text:
            return False
        if any(token in candidate_text for token in _SERVER_WORKSTATION_FALLBACK_TERMS):
            return True
        if re.search(r"\bhp z[2468]\b", candidate_text):
            return True
        return False

    @classmethod
    def _server_block_allows_workstation_fallback(cls, block_context: str) -> bool:
        return not any(token in block_context for token in _SERVER_HARD_REQUIREMENT_TERMS)

    @staticmethod
    def _server_block_prefers_full_system(block_context: str) -> bool:
        requested_categories = TbmtPipeline._extract_component_categories(block_context)
        if any(token in block_context for token in _SERVER_HARD_REQUIREMENT_TERMS):
            return True
        if any(token in block_context for token in ("server", "may chu", "máy chủ", "rack", "tower", "blade", "chassis", "node")):
            return True
        return len(requested_categories) >= 2

    @staticmethod
    def _has_computer_noise_signal(candidate_text: str) -> bool:
        return any(token in candidate_text for token in _COMPUTER_FALSE_TERMS)

    @staticmethod
    def _computer_candidate_is_component_only(title_text: str) -> bool:
        return any(token in title_text for token in _COMPUTER_COMPONENT_ONLY_TITLE_TERMS)

    @classmethod
    def _computer_candidate_has_device_signal(cls, candidate_text: str) -> bool:
        if any(token in candidate_text for token in _COMPUTER_TERMS):
            return True
        if re.search(r"\b(?:desktop|tower|mini|micro|sff|mff|htpc)\s+pc\b", candidate_text):
            return True
        if re.search(r"\ball[- ]in[- ]one\s+pc\b", candidate_text):
            return True
        if "thinksmart hub" in candidate_text and any(
            token in candidate_text
            for token in (
                "all in one pc",
                "all-in-one pc",
                "intel core",
                "windows",
                "ssd",
            )
        ):
            return True
        return False

    @classmethod
    def _score_specific_hardware_overlap(cls, *, block_context: str, candidate_text: str) -> int:
        requested_tokens = {
            token
            for token in re.findall(r"[a-z0-9.+-]+", block_context)
            if any(char.isdigit() for char in token) or token in _SPECIFIC_HARDWARE_MATCH_TERMS
        }
        if not requested_tokens:
            return 0
        candidate_tokens = set(re.findall(r"[a-z0-9.+-]+", candidate_text))
        if not candidate_tokens:
            return 0
        overlap = requested_tokens.intersection(candidate_tokens)
        return min(len(overlap), 4)

    @staticmethod
    def _has_video_converter_false_signal(candidate_text: str) -> bool:
        return any(token in candidate_text for token in _VIDEO_CONVERTER_FALSE_TERMS)

    @classmethod
    def _video_converter_query_prefers_av(cls, block_context: str) -> bool:
        requested_groups = cls._extract_interface_groups(block_context)
        if requested_groups.intersection({"hdmi", "displayport", "vga", "usb-c"}):
            return True
        return any(token in block_context for token in _VIDEO_CONVERTER_AV_TERMS)

    @classmethod
    def _video_converter_query_prefers_network(cls, block_context: str) -> bool:
        requested_groups = cls._extract_interface_groups(block_context)
        if requested_groups.intersection({"ethernet", "fiber"}):
            return True
        return any(token in block_context for token in _VIDEO_CONVERTER_NETWORK_TERMS)

    @staticmethod
    def _video_converter_candidate_has_av_signal(candidate_text: str) -> bool:
        return any(token in candidate_text for token in _VIDEO_CONVERTER_AV_TERMS)

    @staticmethod
    def _video_converter_candidate_has_network_signal(candidate_text: str) -> bool:
        return any(token in candidate_text for token in _VIDEO_CONVERTER_NETWORK_TERMS)

    @classmethod
    def _media_converter_candidate_has_device_signal(cls, candidate_text: str) -> bool:
        return any(token in candidate_text for token in _MEDIA_CONVERTER_SIGNAL_TERMS)

    @classmethod
    def _media_converter_query_prefers_module(cls, block_context: str) -> bool:
        return any(
            token in block_context
            for token in (
                "transceiver module",
                "sfp transceiver",
                "sfp module",
                "module quang",
                "transceiver",
                "sfp",
                "gbic",
                "mini gbic",
                "mini-gbic",
            )
        )

    @classmethod
    def _media_converter_candidate_is_module_only(cls, candidate_text: str) -> bool:
        has_module_signal = any(token in candidate_text for token in _MEDIA_CONVERTER_MODULE_TERMS)
        if not has_module_signal and "transceiver" in candidate_text and "media converter" not in candidate_text:
            has_module_signal = True
        if not has_module_signal:
            return False
        return not any(
            token in candidate_text
            for token in (
                "media converter",
                "ethernet to fiber",
                "fiber to ethernet",
                "fibre to ethernet",
                "quang dien",
                "bo chuyen doi",
                "thiet bi chuyen doi",
            )
        )

    @classmethod
    def _score_term_overlap(cls, *, block_context: str, candidate_text: str, terms: tuple[str, ...]) -> int:
        requested = {term for term in terms if term in block_context}
        if not requested:
            return 0
        overlap = {term for term in requested if term in candidate_text}
        return len(overlap)

    @classmethod
    def _score_interface_group_overlap(
        cls,
        *,
        block_context: str,
        candidate_text: str,
        require_overlap: bool,
    ) -> int:
        requested_groups = cls._extract_interface_groups(block_context)
        if not requested_groups:
            return 0
        candidate_groups = cls._extract_interface_groups(candidate_text)
        overlap = requested_groups.intersection(candidate_groups)
        if require_overlap and not overlap:
            return -2
        return len(overlap) * 2

    @classmethod
    def _extract_interface_groups(cls, text: str) -> set[str]:
        normalized = cls._normalize_match_text(text)
        groups: set[str] = set()
        for group, terms in _INTERFACE_GROUP_TERMS.items():
            if any(token in normalized for token in terms):
                groups.add(group)
        return groups

    @classmethod
    def _extract_cable_fiber_alias_groups(cls, text: str) -> set[str]:
        return extract_cable_fiber_alias_groups(
            text,
            normalize_text_fn=cls._normalize_match_text,
        )

    @classmethod
    def _extract_fiber_core_count(cls, text: str) -> int | None:
        return extract_fiber_core_count(
            text,
            normalize_text_fn=cls._normalize_match_text,
        )

    @classmethod
    def _score_display_size_similarity(cls, *, block_context: str, candidate_text: str) -> int:
        requested_size = cls._extract_max_display_inches(block_context)
        candidate_size = cls._select_display_inches_for_request(
            requested_size=requested_size,
            text=candidate_text,
        )
        return cls._score_display_size_similarity_from_sizes(
            requested_size=requested_size,
            candidate_size=candidate_size,
        )

    @staticmethod
    def _score_display_size_similarity_from_sizes(*, requested_size: float | None, candidate_size: float | None) -> int:
        if requested_size is None or candidate_size is None:
            return 0
        gap = candidate_size - requested_size
        delta = abs(gap)
        if delta <= 3:
            return 4
        if delta <= 8:
            return 3 if gap <= 0 else 2
        if delta <= 15:
            return 1 if gap >= 0 else 0
        if requested_size >= 50 and candidate_size >= max(50.0, requested_size - 20.0):
            return 2
        if requested_size >= 50 and candidate_size < 40:
            return -5
        if gap <= -30:
            return -4
        if gap <= -20:
            return -3
        if gap <= -10:
            return -2
        if gap <= -5:
            return -1
        if gap >= 20:
            return -1
        return 0

    @classmethod
    def _select_display_inches_for_request(
        cls,
        *,
        requested_size: float | None,
        text: str,
        minimum: float = 5.0,
        maximum: float = 120.0,
    ) -> float | None:
        normalized = cls._normalize_match_text(text)
        values: list[float] = []
        for match in _DISPLAY_CM_INCH_PATTERN.finditer(normalized):
            try:
                candidate = float(match.group(1))
            except (TypeError, ValueError):
                continue
            if minimum <= candidate <= maximum:
                values.append(candidate)
        for match in _DISPLAY_INCH_PATTERN.finditer(normalized):
            try:
                candidate = float(match.group(1))
            except (TypeError, ValueError):
                continue
            if minimum <= candidate <= maximum:
                values.append(candidate)
        if not values:
            return None
        if requested_size is None:
            return max(values)
        return min(
            values,
            key=lambda value: (
                abs(value - requested_size),
                0 if value <= requested_size else 1,
                -value,
            ),
        )

    @classmethod
    def _extract_monitor_candidate_size(
        cls,
        *,
        requested_size: float | None,
        title_text: str,
        candidate_text: str,
    ) -> float | None:
        for source_text in (
            title_text,
            candidate_text[:1200],
            candidate_text,
        ):
            candidate_size = cls._select_display_inches_for_request(
                requested_size=requested_size,
                text=source_text,
            )
            if candidate_size is not None:
                return candidate_size
        return None

    @classmethod
    def _extract_max_display_inches(cls, text: str) -> float | None:
        return extract_max_display_inches(
            text,
            normalize_text_fn=cls._normalize_match_text,
        )

    @classmethod
    def _monitor_candidate_has_false_signal(cls, candidate_text: str) -> bool:
        if any(token in candidate_text for token in _MONITOR_FALSE_TERMS):
            return True
        return any(token in candidate_text for token in _MONITOR_ACCESSORY_TERMS)

    @classmethod
    def _monitor_candidate_is_device(cls, candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if cls._monitor_candidate_has_false_signal(candidate_text):
            return False
        if any(token in candidate_text for token in _MONITOR_DEVICE_SIGNAL_TERMS):
            return True
        return bool(re.search(r"\bmonitor\b", candidate_text)) or any(
            token in candidate_text
            for token in (
                "commercial display",
                "digital signage",
                "interactive display",
                "signage display",
            )
        )

    @classmethod
    def _is_vector_match_compatible(
        cls,
        *,
        match,
        block_label: str,
        block_text: str,
        product_type: str | None,
    ) -> bool:
        return is_vector_match_compatible_helper(
            match=match,
            block_label=block_label,
            block_text=block_text,
            product_type=product_type,
            normalize_text_fn=cls._normalize_match_text,
            infer_target_type_from_block_context_fn=cls._infer_target_type_from_block_context,
            video_recorder_candidate_is_device_fn=cls._video_recorder_candidate_is_device,
            video_recorder_candidate_has_false_signal_fn=cls._video_recorder_candidate_has_false_signal,
            biometric_terminal_candidate_is_device_fn=cls._biometric_terminal_candidate_is_device,
            measurement_instrument_candidate_is_device_fn=cls._measurement_instrument_candidate_is_device,
            computer_accessory_candidate_is_device_fn=cls._computer_accessory_candidate_is_device,
            monitor_candidate_is_device_fn=cls._monitor_candidate_is_device,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
            is_server_workstation_fallback_candidate_fn=cls._is_server_workstation_fallback_candidate,
            server_block_allows_workstation_fallback_fn=cls._server_block_allows_workstation_fallback,
            has_requested_component_overlap_fn=cls._has_requested_component_overlap,
            score_term_overlap_fn=cls._score_term_overlap,
            storage_candidate_is_drive_fn=cls._storage_candidate_is_drive,
            storage_candidate_is_recorder_fn=cls._storage_candidate_is_recorder,
            storage_block_prefers_drive_device_fn=cls._storage_block_prefers_drive_device,
            storage_drive_matches_requested_specs_fn=cls._storage_drive_matches_requested_specs,
            conduit_candidate_has_false_signal_fn=cls._conduit_candidate_has_false_signal,
            conduit_candidate_is_device_fn=cls._conduit_candidate_is_device,
            cable_block_prefers_connector_fn=cls._cable_block_prefers_connector,
            cable_block_prefers_fiber_cable_fn=cls._cable_block_prefers_fiber_cable,
            cable_block_prefers_electrical_cable_fn=cls._cable_block_prefers_electrical_cable,
            electrical_cable_query_prefers_installation_wire_fn=cls._electrical_cable_query_prefers_installation_wire,
            electrical_cable_candidate_is_detachable_power_cord_fn=cls._electrical_cable_candidate_is_detachable_power_cord,
            cable_candidate_is_connector_fn=cls._cable_candidate_is_connector,
            cable_candidate_is_electrical_cable_fn=cls._cable_candidate_is_electrical_cable,
            cable_block_prefers_networking_cable_fn=cls._cable_block_prefers_networking_cable,
            cable_candidate_is_networking_cable_fn=cls._cable_candidate_is_networking_cable,
            extract_cable_fiber_alias_groups_fn=cls._extract_cable_fiber_alias_groups,
            camera_block_prefers_accessory_fn=cls._camera_block_prefers_accessory,
            extract_camera_subtypes_fn=cls._extract_camera_subtypes,
            camera_candidate_is_accessory_fn=cls._camera_candidate_is_accessory,
            has_computer_noise_signal_fn=cls._has_computer_noise_signal,
            computer_candidate_is_component_only_fn=cls._computer_candidate_is_component_only,
            computer_candidate_has_device_signal_fn=cls._computer_candidate_has_device_signal,
            network_cabinet_candidate_has_false_signal_fn=cls._network_cabinet_candidate_has_false_signal,
            network_cabinet_candidate_is_device_fn=cls._network_cabinet_candidate_is_device,
            extract_rack_unit_size_fn=cls._extract_rack_unit_size,
            network_cabinet_query_prefers_wall_mount_fn=cls._network_cabinet_query_prefers_wall_mount,
            network_cabinet_candidate_has_wall_mount_signal_fn=cls._network_cabinet_candidate_has_wall_mount_signal,
            network_cabinet_query_prefers_floor_standing_fn=cls._network_cabinet_query_prefers_floor_standing,
            fiber_enclosure_candidate_has_false_signal_fn=cls._fiber_enclosure_candidate_has_false_signal,
            fiber_enclosure_candidate_is_device_fn=cls._fiber_enclosure_candidate_is_device,
            extract_fiber_enclosure_capacity_fn=cls._extract_fiber_enclosure_capacity,
            transceiver_candidate_is_device_fn=cls._transceiver_candidate_is_device,
            has_video_converter_false_signal_fn=cls._has_video_converter_false_signal,
            video_converter_candidate_has_av_signal_fn=cls._video_converter_candidate_has_av_signal,
            video_converter_candidate_has_network_signal_fn=cls._video_converter_candidate_has_network_signal,
            video_converter_query_prefers_av_fn=cls._video_converter_query_prefers_av,
            video_converter_query_prefers_network_fn=cls._video_converter_query_prefers_network,
            media_converter_candidate_has_device_signal_fn=cls._media_converter_candidate_has_device_signal,
            media_converter_candidate_is_module_only_fn=cls._media_converter_candidate_is_module_only,
            media_converter_query_prefers_module_fn=cls._media_converter_query_prefers_module,
            camera_terms=_CAMERA_TERMS,
            monitor_terms=_MONITOR_TERMS,
            monitor_device_signal_terms=_MONITOR_DEVICE_SIGNAL_TERMS,
            monitor_spare_part_terms=_MONITOR_SPARE_PART_TERMS,
            switch_terms=_SWITCH_TERMS,
            storage_terms=_STORAGE_TERMS,
            storage_false_terms=_STORAGE_FALSE_TERMS,
            cable_terms=_CABLE_TERMS,
            cable_fiber_terms=_CABLE_FIBER_TERMS,
            cable_non_fiber_terms=_CABLE_NON_FIBER_TERMS,
            server_device_terms=_SERVER_DEVICE_TERMS,
            server_component_terms=_SERVER_COMPONENT_TERMS,
            server_false_terms=_SERVER_FALSE_TERMS,
            computer_feature_terms=_COMPUTER_FEATURE_TERMS,
            video_converter_signal_terms=_VIDEO_CONVERTER_SIGNAL_TERMS,
        )

    @staticmethod
    def _infer_target_type_from_block_context(block_context: str) -> str | None:
        return infer_target_type_from_block_context(block_context)

    @staticmethod
    def _camera_block_prefers_accessory(block_context: str) -> bool:
        return camera_block_prefers_accessory(block_context)

    @staticmethod
    def _biometric_block_prefers_terminal(block_context: str) -> bool:
        return biometric_block_prefers_terminal(block_context)

    @staticmethod
    def _biometric_terminal_candidate_is_device(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(token in candidate_text for token in _CAMERA_TERMS) and not any(
            token in candidate_text for token in _BIOMETRIC_TERMINAL_DEVICE_TERMS
        ):
            return False
        return any(token in candidate_text for token in _BIOMETRIC_TERMINAL_DEVICE_TERMS)

    @staticmethod
    def _measurement_instrument_candidate_has_false_signal(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in _MEASUREMENT_INSTRUMENT_FALSE_TERMS)

    @classmethod
    def _measurement_instrument_candidate_is_device(cls, *, block_context: str, candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if cls._measurement_instrument_candidate_has_false_signal(candidate_text):
            return False
        has_measurement_signal = any(token in candidate_text for token in _MEASUREMENT_INSTRUMENT_TERMS)
        if has_measurement_signal:
            return True
        specific_overlap = cls._score_specific_hardware_overlap(
            block_context=block_context,
            candidate_text=candidate_text,
        )
        if specific_overlap > 0 and any(token in candidate_text for token in _MEASUREMENT_INSTRUMENT_BOARD_TERMS):
            return True
        return False

    @staticmethod
    def _computer_accessory_block_prefers_accessory(block_context: str) -> bool:
        return computer_accessory_block_prefers_accessory(block_context)

    @staticmethod
    def _computer_accessory_candidate_is_device(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(token in candidate_text for token in _COMPUTER_ACCESSORY_FALSE_TERMS):
            return False
        return any(token in candidate_text for token in _COMPUTER_ACCESSORY_DEVICE_TERMS)

    @staticmethod
    def _camera_candidate_is_accessory(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(
            token in candidate_text
            for token in (
                "camera accessory",
                "security camera accessory",
                "surveillance camera accessory",
            )
        ):
            return True
        accessory_hits = sum(1 for token in _CAMERA_ACCESSORY_TERMS if token in candidate_text)
        if accessory_hits <= 0:
            return False
        device_hits = sum(1 for token in _CAMERA_DEVICE_SIGNAL_TERMS if token in candidate_text)
        return accessory_hits > device_hits

    @staticmethod
    def _cable_block_prefers_connector(block_context: str) -> bool:
        return cable_block_prefers_connector(block_context)

    @staticmethod
    def _cable_block_prefers_networking_cable(block_context: str) -> bool:
        return cable_block_prefers_networking_cable(block_context)

    @staticmethod
    def _cable_block_prefers_fiber_cable(block_context: str) -> bool:
        return cable_block_prefers_fiber_cable(block_context)

    @staticmethod
    def _cable_block_prefers_electrical_cable(block_context: str) -> bool:
        return cable_block_prefers_electrical_cable(block_context)

    @staticmethod
    def _electrical_cable_query_prefers_installation_wire(block_context: str) -> bool:
        if not block_context:
            return False
        return any(token in block_context for token in _ELECTRICAL_INSTALLATION_WIRE_REQUEST_TERMS)

    @staticmethod
    def _electrical_cable_candidate_is_detachable_power_cord(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(token in candidate_text for token in _ELECTRICAL_CABLE_DETACHABLE_CORD_TERMS):
            return True
        has_power_cable_signal = any(
            token in candidate_text
            for token in ("power cable", "power cord", "powercord", "power plug")
        )
        has_connectorized_signal = any(
            token in candidate_text
            for token in ("m12", "m8", "m23", "7/8", "cordset", "cord set", "connectorized", "cable assembly")
        )
        return has_power_cable_signal and has_connectorized_signal

    @staticmethod
    def _cable_candidate_is_connector(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(token in candidate_text for token in _CABLE_CONNECTOR_FALSE_TERMS):
            return False
        requires_network_connector_signal = any(
            token in candidate_text
            for token in (
                "rj45",
                "8p8c",
                "8p/8c",
                "keystone",
                "modular plug",
                "module plug",
                "ethernet jack",
                "network connector",
                "lan connector",
            )
        ) or bool(re.search(r"\bjack\b", candidate_text))
        if not requires_network_connector_signal:
            return False
        connector_hits = sum(1 for token in _CABLE_CONNECTOR_TERMS if token != "jack" and token in candidate_text)
        if re.search(r"\bjack\b", candidate_text):
            connector_hits += 1
        if connector_hits <= 0:
            return False
        if any(token in candidate_text for token in _CABLE_CONNECTOR_STRONG_TERMS):
            return True
        return "rj45" in candidate_text and (
            any(token in candidate_text for token in ("connector", "keystone", "plug", "modular"))
            or bool(re.search(r"\bjack\b", candidate_text))
        )

    @staticmethod
    def _cable_candidate_is_networking_cable(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(token in candidate_text for token in _NETWORK_CABLE_FALSE_TERMS):
            return False
        strong_hits = sum(1 for token in _NETWORK_CABLE_STRONG_TERMS if token in candidate_text)
        support_hits = sum(1 for token in _NETWORK_CABLE_SUPPORT_TERMS if token in candidate_text)
        if strong_hits > 0:
            return True
        return support_hits >= 2

    @staticmethod
    def _cable_candidate_is_electrical_cable(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        if any(token in candidate_text for token in _ELECTRICAL_CABLE_FALSE_TERMS):
            return False
        strong_hits = sum(1 for token in _ELECTRICAL_CABLE_STRONG_TERMS if token in candidate_text)
        support_hits = sum(1 for token in _ELECTRICAL_CABLE_SUPPORT_TERMS if token in candidate_text)
        if strong_hits > 0:
            return True
        return support_hits >= 3 and any(token in candidate_text for token in ("cable", "wire"))

    @staticmethod
    def _extract_conduit_diameter_tokens(text: str) -> set[str]:
        if not text:
            return set()
        tokens: set[str] = set()
        for match in re.finditer(r"(?:phi|ø|d)?\s*(\d{1,3}\s*/\s*\d{1,3}|\d{1,3})", text):
            value = re.sub(r"\s+", "", match.group(1) or "")
            if value:
                tokens.add(value.lower())
                tokens.add(f"phi {value.lower()}")
        return tokens

    @staticmethod
    def _conduit_candidate_is_device(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in _CONDUIT_DEVICE_TERMS)

    @staticmethod
    def _conduit_candidate_has_false_signal(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in _CONDUIT_FALSE_TERMS)

    @staticmethod
    def _extract_rack_unit_size(text: str) -> int | None:
        if not text:
            return None
        match = re.search(r"\b(\d{1,2})\s*u\b", text)
        if not match:
            return None
        try:
            return int(match.group(1))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _extract_fiber_enclosure_capacity(text: str) -> int | None:
        if not text:
            return None
        match = re.search(r"\b(\d{1,3})\s*(?:fo|fibre|fiber|soi)\b", text)
        if not match:
            return None
        try:
            return int(match.group(1))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _network_cabinet_candidate_is_device(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in _NETWORK_CABINET_DEVICE_TERMS)

    @staticmethod
    def _network_cabinet_candidate_has_false_signal(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in _NETWORK_CABINET_FALSE_TERMS)

    @staticmethod
    def _network_cabinet_query_prefers_wall_mount(block_context: str) -> bool:
        if not block_context:
            return False
        return any(token in block_context for token in ("treo tuong", "wall mount", "wall mounted", "wall cabinet"))

    @staticmethod
    def _network_cabinet_query_prefers_floor_standing(block_context: str) -> bool:
        if not block_context:
            return False
        return any(
            token in block_context
            for token in (
                "banh xe",
                "caster",
                "casters",
                "floor standing",
                "free standing",
                "standing rack",
                "chan de",
            )
        )

    @staticmethod
    def _network_cabinet_candidate_has_wall_mount_signal(candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in ("wall mounted", "wall mount", "wall cabinet"))

    @classmethod
    def _fiber_enclosure_candidate_is_device(cls, candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in _FIBER_ENCLOSURE_DEVICE_TERMS)

    @classmethod
    def _fiber_enclosure_candidate_has_false_signal(cls, candidate_text: str) -> bool:
        if not candidate_text:
            return False
        return any(token in candidate_text for token in _FIBER_ENCLOSURE_FALSE_TERMS)

    @classmethod
    def _transceiver_candidate_is_device(cls, candidate_text: str) -> bool:
        if not candidate_text:
            return False
        required_signal = any(
            token in candidate_text
            for token in (
                "transceiver",
                "sfp module",
                "sfp transceiver",
                "module quang",
                "mini gbic",
                "mini-gbic",
                "gbic",
            )
        )
        if not required_signal:
            return False
        return not any(
            token in candidate_text
            for token in (
                "fiber optic cable",
                "fibre optic cable",
                "patch cable",
                "patch cord",
                "jumper cord",
                "simplex cable",
                "duplex cable",
                "media converter",
            )
        )

    @classmethod
    def _has_requested_component_overlap(cls, *, block_context: str, candidate_text: str) -> bool:
        requested_categories = cls._extract_component_categories(block_context)
        if not requested_categories:
            return False
        candidate_categories = cls._extract_component_categories(candidate_text)
        if not candidate_categories:
            return False
        return bool(requested_categories.intersection(candidate_categories))

    @staticmethod
    def _extract_component_categories(text: str) -> set[str]:
        categories: set[str] = set()
        for category, terms in _COMPONENT_CATEGORY_TERMS.items():
            if any(token in text for token in terms):
                categories.add(category)
        return categories

    @classmethod
    def _score_camera_subtype_compatibility(
        cls,
        *,
        technical_spec_text: str,
        product_type: str | None,
        match,
        datasheet_content: str,
    ) -> int:
        compatibility_runtime = build_pipeline_datasheet_compatibility_runtime()
        return compatibility_runtime.camera_subtype_score_fn(
            technical_spec_text=technical_spec_text,
            product_type=product_type,
            match=match,
            datasheet_content=datasheet_content,
        )

    @staticmethod
    def _extract_camera_subtypes(text: str) -> set[str]:
        normalized = TbmtPipeline._normalize_match_text(text)
        subtypes: set[str] = set()
        for subtype, terms in _CAMERA_SUBTYPE_TERMS.items():
            if any(token in normalized for token in terms):
                subtypes.add(subtype)
        return subtypes

    @classmethod
    def build_vector_query_text(
        cls,
        *,
        block_label: str | None,
        block_text: str | None,
        product_type: str | None,
        normalized_specs: list[Any] | None = None,
    ) -> str:
        return build_vector_query_text_helper(
            block_label=block_label,
            block_text=block_text,
            product_type=product_type,
            normalized_query_text=build_normalized_tbmt_query_text(
                technical_spec_text="",
                normalized_specs=normalized_specs,
            ),
            aliases=cls._build_vector_query_aliases(
                product_type=product_type,
                block_label=block_label,
                block_text=block_text,
            ),
            normalize_text_fn=cls._normalize_match_text,
        )

    @classmethod
    def _clean_vector_query_part(cls, value: str | None) -> str:
        return clean_vector_query_part(value)

    @classmethod
    def _extract_keyword_search_terms(
        cls,
        *,
        block_label: str | None,
        block_text: str | None,
    ) -> list[str]:
        return extract_keyword_search_terms(
            block_label=block_label,
            block_text=block_text,
        )

    @classmethod
    def _block_has_sparse_specs(cls, *, block_label: str | None, block_text: str | None) -> bool:
        return block_has_sparse_specs(
            block_label=block_label,
            block_text=block_text,
            normalize_text_fn=cls._normalize_match_text,
        )

    @classmethod
    def _build_vector_query_aliases(
        cls,
        *,
        product_type: str | None,
        block_label: str | None,
        block_text: str | None,
    ) -> list[str]:
        return build_vector_query_aliases_helper(
            product_type=product_type,
            block_label=block_label,
            block_text=block_text,
            normalize_text_fn=cls._normalize_match_text,
            extract_max_display_inches_fn=cls._extract_max_display_inches,
            cable_block_prefers_connector_fn=cls._cable_block_prefers_connector,
            cable_block_prefers_electrical_cable_fn=cls._cable_block_prefers_electrical_cable,
            cable_block_prefers_networking_cable_fn=cls._cable_block_prefers_networking_cable,
            extract_cable_fiber_alias_groups_fn=cls._extract_cable_fiber_alias_groups,
            extract_fiber_core_count_fn=cls._extract_fiber_core_count,
            infer_target_type_from_block_context_fn=cls._infer_target_type_from_block_context,
            cable_fiber_terms=RETRIEVAL_CABLE_FIBER_TERMS,
        )

    @staticmethod
    def _normalize_match_text(value: str | None) -> str:
        return normalize_match_text(value)

    @staticmethod
    def _normalize_datasheet_url(value: str | None) -> str:
        return normalize_datasheet_url(value)

    @staticmethod
    def _is_xnk_spec_url(value: str | None) -> bool:
        return is_xnk_spec_url(value)

    @staticmethod
    def _format_ranked_datasheet_urls(
        *,
        matches,
        product_type: str | None,
        min_quality_score: float,
        quality_weight: float,
    ) -> str | None:
        return format_ranked_datasheet_urls(
            matches=matches,
            product_type=product_type,
            min_quality_score=min_quality_score,
            quality_weight=quality_weight,
        )

    @staticmethod
    def _score_datasheet_url_quality(
        *,
        url: str,
        supplier: str | None,
        product_type: str | None,
    ) -> float:
        return score_datasheet_url_quality(
            url=url,
            supplier=supplier,
            product_type=product_type,
        )

    def _extract_datasheet_text(self, *, ma_tbmt: str, product_type: str, datasheet_url: str) -> str | None:
        # Datasheet được tải và trích xuất theo luồng riêng, sau đó cắt ngưỡng
        # d? tr�nh dua van b?n qu� d�i v�o product profile/vector document.
        downloaded_path: Path | None = None
        try:
            downloaded = self._datasheet_downloader.download(datasheet_url)
            downloaded_path = downloaded.path
        except FileDownloadError as exc:
            self._logger.info(
                "datasheet_download_failed",
                extra={
                    "event": "datasheet_download_failed",
                    "ma_tbmt": ma_tbmt,
                    "product_type": product_type,
                    "datasheet_url": datasheet_url,
                    "error": str(exc),
                },
            )
            return None

        try:
            text = self._extractor.extract_text(downloaded.path)
        except UnsupportedFormatError:
            self._logger.info(
                "datasheet_unsupported_format",
                extra={
                    "event": "datasheet_unsupported_format",
                    "ma_tbmt": ma_tbmt,
                    "product_type": product_type,
                    "datasheet_url": datasheet_url,
                },
            )
            return None
        except Exception as exc:
            self._logger.warning(
                "datasheet_text_extraction_failed",
                extra={
                    "event": "datasheet_text_extraction_failed",
                    "ma_tbmt": ma_tbmt,
                    "product_type": product_type,
                    "datasheet_url": datasheet_url,
                    "error": str(exc),
                },
            )
            return None
        finally:
            if downloaded_path is not None and not self._settings.keep_downloaded_files:
                self._cleanup_temporary_files([downloaded_path])

        normalized = (text or "").strip()
        if not normalized:
            return None
        return normalized
