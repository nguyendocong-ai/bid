from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from src.ai.product_matcher import ProductMatchResult


# Bộ rule này tách `technical_spec_text` thành từng block thiết bị rồi ghép với product matcher.
GENERIC_PRODUCT_TYPE = "Hardware equipment"
DEFAULT_SUPPLIER_LIMIT = 5
# Gợi ý nhà cung cấp theo từng `product_type` để product matcher có thêm hướng tìm kiếm.
SUPPLIER_HINTS_BY_PRODUCT_TYPE: dict[str, tuple[str, ...]] = {
    "Camera": ("Axis", "Hikvision", "Dahua", "Bosch", "Hanwha Vision"),
    "Camera accessory": ("Axis", "Hikvision", "Dahua", "TP-Link", "D-Link"),
    "Computer accessory": ("StarTech.com", "i-tec", "ACT", "Kensington", "Lenovo", "Ergonomic Solutions"),
    "Biometric terminal": ("Hikvision", "ZKTeco", "Dahua", "Suprema", "Anviz"),
    "Measurement instrument": ("Dahua", "Axis", "Hikvision", "Jenoptik", "Kustom Signals"),
    "Network switch": ("Cisco", "HPE Aruba", "Juniper", "MikroTik", "Ruijie"),
    "Server": ("Dell", "HPE", "Lenovo", "Supermicro", "Fujitsu"),
    "Computer": ("Dell", "HP", "Lenovo", "ASUS", "Acer"),
    "Monitor": ("LG", "Samsung", "Dell", "Sony", "Panasonic"),
    "Storage device": ("Seagate", "Western Digital", "Toshiba", "Synology", "QNAP"),
    "Cable": ("CommScope", "Corning", "Belden", "Panduit", "Legrand"),
    "Conduit": ("Dura-Line", "Legrand", "Panduit", "Dintek", "Schneider Electric"),
    "Fiber enclosure": ("CommScope", "Corning", "Panduit", "Legrand", "Dintek"),
    "Network cabinet": ("APC", "Rittal", "Legrand", "Schneider Electric", "Dintek"),
    "Transceiver module": ("Cisco", "HPE Aruba", "Juniper", "TP-Link", "MikroTik"),
    "Media converter": ("WINTOP", "TP-Link", "Planet", "D-Link", "Allied Telesis"),
    "Video converter": ("Kramer", "ATEN", "Crestron", "WyreStorm", "Aurora Multimedia"),
    "Audio equipment": ("TOA", "Bosch", "Shure", "JBL", "Yamaha"),
    "Mounting hardware": ("Ergotron", "StarTech.com", "Legrand", "Chief", "Peerless-AV"),
    "Electrical equipment": ("Schneider Electric", "Legrand", "Panasonic", "Simon", "Sino"),
}
ITEM_ROW_PIPE_PATTERN = re.compile(r"^\s*(\d?\s*\d{1,2}(?:\.\d{1,2}){0,2})\s*\|\s*([^|]+)(?:\||$)")
ITEM_ROW_TEXT_PATTERN = re.compile(r"^\s*(\d{1,2})\s+(.+?)\s*$")
HIERARCHICAL_ITEM_ROW_PATTERN = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){1,2})\s+(.+?)\s*$")
HIERARCHICAL_ITEM_MARKER_ONLY_PATTERN = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){1,2})\s*$")
INLINE_HIERARCHICAL_ITEM_MARKER_PATTERN = re.compile(r"(?<!\S)(\d{1,2}(?:\.\d{1,2}){1,2})(?=\s+)")
GENERIC_CABLE_LABEL_PATTERN = re.compile(
    r"\b(?:cable|quang|fiber|om3|utp|cat\s*(?:5e|6a?|7|8)|cat(?:5e|6a?|7|8))\b",
    re.IGNORECASE,
)
ITEM_ROW_PLUS_PATTERN = re.compile(r"^\s*\+\s*(.+?)\s*$")
PAGE_NUMBER_LINE_PATTERN = re.compile(r"^\s*\d{2,4}\s*$")
NON_ITEM_LABEL_PATTERN = re.compile(
    r"^(yeu\s*cau|cac\s*yeu\s*cau|chuc\s*nang|giai\s*phap|phuong\s*phap|dong\s*bo|bao\s*hanh)\b",
    re.IGNORECASE,
)
LABEL_FIELD_START_PATTERN = re.compile(
    r"\b("
    r"so\s*cong|fixed\s*lan\s*port|nat\s*throughput|vpn\s*performance|"
    r"bang\s*thong|cong\s*suat|toc\s*do|do\s*phan\s*giai|kich\s*thuoc|"
    r"dung\s*luong|nguon\s*dien|he\s*so\s*cong\s*suat|tieu\s*cu|"
    r"he\s*dieu\s*hanh|vi\s*xu\s*ly|bo\s*xu\s*ly|bo\s*nho|ram|o\s*cung|man\s*hinh|"
    r"cam\s*bien\s*hinh\s*anh|tam\s*quan\s*sat|tam\s*nhin|chuan\s*bao\s*ve"
    r")\b",
    re.IGNORECASE,
)
LABEL_TECHNICAL_SIGNAL_PATTERN = re.compile(
    r"(>=|<=|=|≥|≤|\d+(?:[.,]\d+)?\s*"
    r"(?:gbps|mbps|kbps|mpps|ghz|mhz|khz|hz|tb|gb|mb|kb|w|kw|v|kv|a|ma|"
    r"mm|cm|m|inch|in|mp|fps|gbe|sfp|poe|fo|rpm))",
    re.IGNORECASE,
)
LABEL_QUANTITY_SIGNAL_PATTERN = re.compile(
    r"\b(chiec|cai|bo|goi|met|soi|thung|cuon|license|ban\s*quyen)\s+\d+\b",
    re.IGNORECASE,
)
LABEL_FIELD_START_MARKERS: tuple[str, ...] = (
    "so cong",
    "fixed lan port",
    "nat throughput",
    "vpn performance",
    "bang thong",
    "cong suat",
    "toc do",
    "do phan giai",
    "kich thuoc",
    "dung luong",
    "nguon dien",
    "he so cong suat",
    "tieu cu",
    "he dieu hanh",
    "vi xu ly",
    "bo xu ly",
    "bo nho",
    "ram",
    "o cung",
    "man hinh",
    "cam bien hinh anh",
    "tam quan sat",
    "tam nhin",
    "chuan bao ve",
)
LABEL_EMBEDDED_SPEC_BREAK_MARKERS: tuple[str, ...] = (
    "so cong",
    "fixed lan port",
    "nat throughput",
    "vpn performance",
    "bang thong",
    "do phan giai",
    "he dieu hanh",
    "vi xu ly",
    "bo xu ly",
    "bo nho",
    "ram",
    "o cung",
    "man hinh",
    "cam bien hinh anh",
    "tam quan sat",
    "tam nhin",
    "chuan bao ve",
)
GENERIC_ITEM_SECTION_LABELS = {
    "thiet bi chinh",
    "vat tu thi cong",
    "phan mem",
    "hang muc ha tang",
    "hang muc",
}
HIERARCHICAL_MEASUREMENT_PREFIXES = {
    "gbps",
    "mbps",
    "kbps",
    "mpps",
    "ghz",
    "mhz",
    "khz",
    "hz",
    "tb",
    "gb",
    "mb",
    "kb",
    "rpm",
    "w",
    "kw",
    "v",
    "kv",
    "a",
    "ma",
    "kg",
    "mm",
    "cm",
    "m",
    "inch",
    "inches",
    "in",
    "lux",
    "fps",
    "fo",
    "gbe",
    "gbase",
    "phut",
    "minute",
    "minutes",
    "min",
    "giay",
    "second",
    "seconds",
    "ms",
}
ITEM_LABEL_CONTINUATION_PREFIXES = (
    "ho tro",
    "bao hanh",
    "bao dam chat luong",
    "dong dinh muc",
    "mau ",
)
ITEM_LABEL_SUSPICIOUS_FIRST_TOKENS = {
    *HIERARCHICAL_MEASUREMENT_PREFIXES,
    "usb",
    "sata",
    "nvme",
    "pcie",
    "pciex",
    "ddr3",
    "ddr4",
    "ddr5",
    "hdmi",
    "vga",
    "rj45",
}
NON_TECHNICAL_LABEL_BREAK_MARKERS: tuple[str, ...] = (
    "dong dinh muc",
    "bao dam chat luong",
    "bang sat",
)
NON_DEVICE_SERVICE_TERMS = (
    "nhan cong",
    "thuc hien lap dat",
    "khac phuc he thong",
    "cau hinh",
    "tich hop",
    "phan mem",
    "vat tu phu",
    "goi vat tu phu",
    "thi cong",
    "ban giao",
    "dao tao",
    "huong dan",
    "chuyen giao",
    "bao tri",
    "bao hanh",
)
DEVICE_BLOCK_COMPLIANCE_START_PATTERNS = (
    re.compile(r"^\s*-?\s*he\s*thong\s*quan\s*ly\b", re.IGNORECASE),
    re.compile(r"^\s*-?\s*duoc\s*cong\s*bo\s*hop\s*quy\b", re.IGNORECASE),
    re.compile(r"^\s*dap\s*ung\s*thong\s*tu\b", re.IGNORECASE),
    re.compile(r"^\s*-?\s*iso(?:/iec)?\s*(?:9001|14001|17025|27001|45001)\b", re.IGNORECASE),
)
DEVICE_BLOCK_BOILERPLATE_BREAK_PATTERNS = (
    re.compile(r"^\s*-\s*bat\s*ky\s*thuong\s*hieu\b", re.IGNORECASE),
    re.compile(r"^\s*-\s*trong\s*yeu\s*cau\s*ve\s*ky\s*thuat\b", re.IGNORECASE),
    re.compile(r"^\s*-\s*khi\s*lap\s*danh\s*sach\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\d+\.\s*cac\s*yeu\s*cau\s*khac\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s*ban\s*ve\b", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s*kiem\s*tra\s*va\s*thu\s*nghiem\b", re.IGNORECASE),
)
TABLE_HEADER_FRAGMENT_LINES = {
    "stt",
    "danh muc",
    "hang hoa thiet",
    "bi",
    "mo ta thong so ky thuat",
    "mo ta thong so ky thuat don vi",
    "mo ta thong so ky thuat on vi",
    "tinh so luong",
    "danh muc hang hoa thiet bi",
}
ITEM_LABEL_HEADER_NOISE_PHRASES: tuple[tuple[str, ...], ...] = (
    tuple("stt danh muc hang hoa thiet bi".split()),
    tuple("mo ta thong so ky thuat don vi tinh so luong".split()),
    tuple("stt ten hang hoa yeu cau ve ky thuat toi thieu dvt so luong".split()),
    tuple("stt ten hang hoa thong so ky thuat don vi tinh so luong".split()),
)
DEVICE_BLOCK_RESUME_FIELD_PATTERN = re.compile(r"^[a-z][a-z0-9 /()\"'.,+-]{0,60}:", re.IGNORECASE)
SECTION_HEADING_START_PATTERNS = (
    re.compile(r"^\s*[a-z]\s*/\s+\S", re.IGNORECASE),
    re.compile(r"^\s*[a-z]\.(?:\d+)?(?:\s+\S.*)?$", re.IGNORECASE),
    re.compile(r"^\s*[a-z]\s+he\s*thong\b", re.IGNORECASE),
    re.compile(r"^\s*[ivxlcdm]{1,6}\b[.\)|]?\s+\S", re.IGNORECASE),
    re.compile(r"^\s*[a-z]\b[.\)|]\s+\S", re.IGNORECASE),
    re.compile(
        r"^\s*(?:muc|chuong|phan|section|item|trang\s*thiet\s*bi|hang\s*muc)\s+([ivxlcdm]+|\d+|[a-z])\b",
        re.IGNORECASE,
    ),
)
HARDWARE_SIGNAL_TERMS = (
    "camera",
    "switch",
    "chuyen mach",
    "server",
    "may chu",
    "may tinh",
    "desktop",
    "workstation",
    "mini pc",
    "thin client",
    "man hinh",
    "monitor",
    "tv",
    "tivi",
    "dau ghi",
    "nvr",
    "dvr",
    "storage",
    "o cung",
    "ssd",
    "hdd",
    "nas",
    "odf",
    "cap ",
    "cap quang",
    "cap mang",
    "day nhay quang",
    "module quang",
    "sfp",
    "rack",
    "tu mang",
    "tu ky thuat",
    "cabinet",
    "radar",
    "ups",
    "luu dien",
    "ong luon mem",
)
LARGE_GAP_ITEM_SIGNAL_TERMS = (
    "camera",
    "switch",
    "server",
    "may chu",
    "may tinh",
    "man hinh",
    "monitor",
    "dau ghi",
    "radar",
    "ups",
    "luu dien",
    "cham cong",
    "tu ky thuat",
    "tu rack",
    "rack",
    "odf",
    "cap mang",
    "cap quang",
    "cap nguon",
    "day nhay quang",
    "module quang",
    "ong luon mem",
    "ong nhua luon",
)
LARGE_GAP_SPEC_PREFIXES = {
    "cong",
    "port",
    "do",
    "tan",
    "kich",
    "bo",
    "cpu",
    "ram",
    "hdd",
    "ssd",
    "power",
    "incoming",
    "outgoing",
    "audio",
    "video",
}
CAMERA_ACCESSORY_LABEL_TERMS = (
    "camera accessory",
    "camera mount",
    "mounting bracket",
    "wall mount",
    "ceiling mount",
    "junction box",
    "back box",
    "mounting box",
    "mount box",
    "hop de",
    "hop noi day",
    "hop noi",
    "de camera",
    "thanh gia",
    "gia bat",
    "gia treo",
    "gia do",
    "chan de",
    "phu kien camera",
)
COMPUTER_ACCESSORY_LABEL_TERMS = (
    "chuot",
    "ban phim",
    "mouse",
    "keyboard",
    "wireless keyboard",
    "wireless mouse",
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
VIDEO_CONVERTER_LABEL_TERMS = (
    "cap chuyen doi vga sang hdmi",
    "vga sang hdmi",
    "bo chuyen doi vga hdmi",
    "bo chuyen doi vga sang hdmi",
    "bo gop man hinh",
    "bo gop hdmi",
    "bo chia hdmi",
    "hdmi splitter",
    "hdmi switch",
    "hdmi selector",
)
MOUNTING_HARDWARE_LABEL_TERMS = (
    "gia treo tivi",
    "gia treo tv",
    "gia treo man hinh",
    "tv mount",
    "monitor mount",
)
ELECTRICAL_CABLE_LABEL_TERMS = (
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
    "tcvn 6610",
    "iec 60227",
    "iec 60228",
)
FIBER_CABLE_LABEL_TERMS = (
    "day nhay quang",
    "cap quang",
    "cap soi quang",
    "fiber optic cable",
    "fibre optic cable",
    "fiber cable",
    "fibre cable",
    "patch cord",
    "jumper cord",
    "single mode",
    "singlemode",
    "multi mode",
    "multimode",
    "duplex",
    "simplex",
    "sc-lc",
    "lc-sc",
    "lc lc",
    "sc sc",
)
FIBER_ENCLOSURE_LABEL_TERMS = (
    "odf",
    "be phoi quang",
    "tu be phoi quang",
    "hop phoi quang",
    "optical distribution frame",
    "fiber distribution frame",
    "fibre distribution frame",
)
FIBER_ENCLOSURE_STRONG_TERMS = (
    "be phoi quang",
    "tu be phoi quang",
    "hop phoi quang",
    "optical distribution frame",
    "fiber distribution frame",
    "fibre distribution frame",
)
STRONG_CONDUIT_LABEL_TERMS = (
    "ong sun",
    "ong sun mem",
    "ong nhua gan xoan",
    "ong nhua xoan",
    "ong nhua hdpe",
    "ong hdpe",
    "mang ghen",
    "mang gen",
    "ghen vuong",
    "gen vuong",
    "conduit",
    "trunking",
    "corrugated pipe",
    "corrugated conduit",
    "hdpe pipe",
)
PROTECTIVE_CABLE_LABEL_TERMS = (
    "ong bao ve day",
    "ong luon day",
    "ong luon mem",
    "ong nhua luon",
)
FIBER_INSTALLATION_TERMS = (
    "lap dat",
    "han noi",
    "han quang",
    "keo day",
    "soi quang",
)
MEASUREMENT_INSTRUMENT_LABEL_TERMS = (
    "ban toc do",
    "do toc do",
    "speed radar",
    "traffic radar",
    "radar module",
    "vehicle speed",
    "vehicle speed detector",
)
MEASUREMENT_INSTRUMENT_SUPPORT_TERMS = (
    "radar",
    "camera do toc do",
    "speed camera",
    "rad-ir",
    "lpr393",
    "den tro sang",
    "bo mach",
    "cam bien",
)
BIOMETRIC_TERMINAL_STRONG_TERMS = (
    "cham cong",
    "biometric",
    "fingerprint",
    "van tay",
    "time attendance",
    "attendance terminal",
    "access control terminal",
    "kiem soat cua",
    "kiem soat truy cap",
)
BIOMETRIC_FACE_TERMS = (
    "khuon mat",
    "nhan dien khuon mat",
    "face recognition",
    "facial recognition",
)
ACCESS_GATE_LABEL_TERMS = (
    "swing barrier",
    "turnstile",
    "tripod turnstile",
    "flap barrier",
    "speed gate",
    "barrier gate",
    "canh cua chan",
    "cua chan rong",
)
COMPUTER_PROCESSING_LABEL_TERMS = (
    "thiet bi xu ly",
    "xu ly ai",
    "ai processor",
    "ai processing",
    "workstation",
    "desktop",
    "may tinh",
    "computer",
)
COMPUTER_CPU_SIGNAL_TERMS = (
    "intel core",
    "core ultra",
    "xeon",
    "ryzen",
    "threadripper",
    "cpu",
    "processor",
)
COMPUTER_OS_SIGNAL_TERMS = (
    "windows",
    "ubuntu",
    "linux",
)
COMPUTER_GPU_SIGNAL_TERMS = (
    "nvidia",
    "rtx",
    "quadro",
    "radeon",
    "gpu",
)
COMPUTER_MEMORY_SIGNAL_TERMS = (
    "ddr4",
    "ddr5",
    "ram",
)
COMPUTER_STORAGE_SIGNAL_TERMS = (
    "ssd",
    "hdd",
    "nvme",
    "pcie",
)
COMPUTER_STRONG_ANCHOR_TERMS = (
    "workstation",
    "desktop",
    "may tinh",
    "computer",
    "windows",
    "intel core",
    "core ultra",
    "ryzen",
    "xeon",
    "nvidia",
    "rtx",
    "quadro",
    "ddr5",
    "ddr4",
)


@dataclass(frozen=True)
class DeviceSpecBlock:
    # Một block thiết bị đã được tách ra từ technical spec.
    index: int
    label: str
    text: str
    product_type: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DeviceMatch:
    # Kết quả ghép cho từng block thiết bị.
    index: int
    label: str
    product_type: str
    matched_product_name: str | None
    datasheet_url: str | None


@dataclass(frozen=True)
class RowCandidate:
    # Ứng viên dòng mở block mới trước khi qua bước scoring/quyết định.
    index: int
    label: str
    raw_line: str
    kind: str
    explicit_index: bool
    score: int = 0
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SegmentationState:
    # Giữ nhiều phương án tách block song song để tránh split sai quá sớm.
    blocks: tuple[DeviceSpecBlock, ...] = ()
    current_index: int | None = None
    current_label: str = ""
    current_lines: tuple[str, ...] = ()
    score: float = 0.0


class TbmtDeviceMatcher:
    """Tách từng block thiết bị từ technical spec rồi ghép sang datasheet/product phù hợp."""

    def __init__(self, spec_extractor, product_matcher) -> None:
        self._spec_extractor = spec_extractor
        self._product_matcher = product_matcher

    def match_devices(self, technical_spec_text: str, fallback_product_type: str) -> list[DeviceMatch]:
        # Bước cuối: mỗi block được đưa qua product matcher rồi gom lại thành danh sách kết quả.
        blocks = self.extract_device_blocks(
            technical_spec_text=technical_spec_text,
            fallback_product_type=fallback_product_type,
        )
        cache: dict[str, ProductMatchResult] = {}
        output: list[DeviceMatch] = []

        for block in blocks:
            cache_key = self._cache_key(block)
            if cache_key not in cache:
                cache[cache_key] = self._product_matcher.match(
                    product_type=block.product_type,
                    technical_spec_text=block.text,
                    supplier_hints=SUPPLIER_HINTS_BY_PRODUCT_TYPE.get(block.product_type, ()),
                )
            matched = cache[cache_key]
            output.append(
                DeviceMatch(
                    index=block.index,
                    label=block.label,
                    product_type=block.product_type,
                    matched_product_name=matched.matched_product_name,
                    datasheet_url=matched.datasheet_url,
                )
            )
        return output

    def extract_device_blocks(self, technical_spec_text: str, fallback_product_type: str) -> list[DeviceSpecBlock]:
        # Bước giữa: biến raw technical spec thành các block có index/label/text riêng.
        lines = [
            line.strip()
            for line in (technical_spec_text or "").splitlines()
            if line.strip() and not self._is_page_number_line(line)
        ]
        if not lines:
            return []
        lines = self._split_inline_hierarchical_item_rows(lines)
        lines = self._merge_standalone_hierarchical_item_markers(lines)
        states: list[SegmentationState] = [SegmentationState()]
        for position, line in enumerate(lines):
            next_line = lines[position + 1] if position + 1 < len(lines) else ""
            next_states: list[SegmentationState] = []
            for state in states:
                next_states.extend(
                    self._expand_segmentation_state_for_line(
                        state=state,
                        line=line,
                        next_line=next_line,
                        fallback_product_type=fallback_product_type,
                    )
                )
            states = self._prune_segmentation_states(next_states)

        finalized_states = [
            self._finalize_segmentation_state(
                state=state,
                fallback_product_type=fallback_product_type,
            )
            for state in states
        ]
        best_state = max(
            finalized_states or [SegmentationState()],
            key=lambda state: (state.score, len(state.blocks)),
        )
        blocks = list(best_state.blocks)
        if blocks:
            return blocks

        fallback_text = "\n".join(lines).strip()
        if self.is_non_meaningful_technical_spec_text(fallback_text):
            return []
        return [
            DeviceSpecBlock(
                index=1,
                label=self._infer_fallback_label(lines, fallback_product_type),
                text=fallback_text,
                product_type=self._resolve_product_type(
                    fallback_text,
                    self._infer_fallback_label(lines, fallback_product_type),
                    fallback_product_type,
                    use_global_fallback=True,
                ),
            )
        ]

    def _expand_segmentation_state_for_line(
        self,
        *,
        state: SegmentationState,
        line: str,
        next_line: str,
        fallback_product_type: str,
    ) -> list[SegmentationState]:
        if self._is_section_heading_line(line):
            return [
                self._score_segmentation_state(
                    self._flush_segmentation_state(
                        state=state,
                        fallback_product_type=fallback_product_type,
                    )
                )
            ]

        current_lines = list(state.current_lines)
        current_index = state.current_index
        current_label = state.current_label

        if (
            current_index is not None
            and len(current_lines) == 1
            and self._looks_like_duplicate_wrapped_item_label(
                current_lines=current_lines,
                continuation=line,
            )
        ):
            return [self._score_segmentation_state(state)]

        if current_index is not None and self._should_merge_wrapped_item_label(
            current_lines=current_lines,
            line=line,
        ):
            merged_label = self._merge_wrapped_item_label(current_label, line)
            merged_lines = list(current_lines)
            merged_lines[0] = f"{current_index} {merged_label}".strip()
            return [
                self._score_segmentation_state(
                    SegmentationState(
                        blocks=state.blocks,
                        current_index=current_index,
                        current_label=merged_label,
                        current_lines=tuple(merged_lines),
                    )
                )
            ]

        candidate = self._parse_item_row_candidate(
            line,
            next_implicit_index=1 if current_index is None else current_index + 1,
        )
        scored_candidate = None
        should_start = False
        if candidate is not None:
            scored_candidate = self._score_row_candidate(
                candidate=candidate,
                current_index=current_index,
                current_lines=current_lines,
                next_line=next_line,
            )
            should_start = scored_candidate.score > 0 and not self._is_probable_spec_fragment_label(
                scored_candidate.label
            )

        options: list[SegmentationState] = []

        if current_index is not None and current_lines:
            appended_lines = tuple([*current_lines, line])
            options.append(
                self._score_segmentation_state(
                    SegmentationState(
                        blocks=state.blocks,
                        current_index=current_index,
                        current_label=current_label,
                        current_lines=appended_lines,
                    )
                )
            )

        if candidate is not None and should_start:
            options.append(
                self._score_segmentation_state(
                    self._start_new_segmentation_block(
                        state=state,
                        candidate=scored_candidate,
                        raw_line=line,
                        fallback_product_type=fallback_product_type,
                    )
                )
            )

        if options:
            return options

        if current_index is None:
            return [self._score_segmentation_state(state)]

        return [
            self._score_segmentation_state(
                SegmentationState(
                    blocks=state.blocks,
                    current_index=current_index,
                    current_label=current_label,
                    current_lines=tuple([*current_lines, line]),
                )
            )
        ]

    def _start_new_segmentation_block(
        self,
        *,
        state: SegmentationState,
        candidate: RowCandidate,
        raw_line: str,
        fallback_product_type: str,
    ) -> SegmentationState:
        flushed_state = self._flush_segmentation_state(
            state=state,
            fallback_product_type=fallback_product_type,
        )
        return SegmentationState(
            blocks=flushed_state.blocks,
            current_index=candidate.index,
            current_label=candidate.label,
            current_lines=self._build_initial_block_lines(line=raw_line, parsed_label=candidate.label),
        )

    def _flush_segmentation_state(
        self,
        *,
        state: SegmentationState,
        fallback_product_type: str,
    ) -> SegmentationState:
        if state.current_index is None or not state.current_lines:
            return state

        block = self._build_device_block_from_lines(
            index=state.current_index,
            label=state.current_label,
            lines=list(state.current_lines),
            fallback_product_type=fallback_product_type,
        )
        if block is None:
            return SegmentationState(
                blocks=state.blocks,
                current_index=None,
                current_label="",
                current_lines=(),
            )
        return SegmentationState(
            blocks=tuple([*state.blocks, block]),
            current_index=None,
            current_label="",
            current_lines=(),
        )

    def _finalize_segmentation_state(
        self,
        *,
        state: SegmentationState,
        fallback_product_type: str,
    ) -> SegmentationState:
        flushed_state = self._flush_segmentation_state(
            state=state,
            fallback_product_type=fallback_product_type,
        )
        return self._score_segmentation_state(flushed_state)

    def _build_device_block_from_lines(
        self,
        *,
        index: int,
        label: str,
        lines: list[str],
        fallback_product_type: str,
    ) -> DeviceSpecBlock | None:
        cleaned_lines = self._clean_block_lines(lines)
        if not cleaned_lines:
            return None
        block_text = "\n".join(cleaned_lines).strip()
        product_type = self._resolve_product_type(
            block_text,
            label,
            fallback_product_type,
            use_global_fallback=False,
        )
        if self.should_exclude_device_block(
            label=label,
            text=block_text,
            product_type=product_type,
        ):
            return None
        return DeviceSpecBlock(
            index=index,
            label=label or f"Item {index}",
            text=block_text,
            product_type=product_type,
        )

    def _score_segmentation_state(self, state: SegmentationState) -> SegmentationState:
        score = 0.0
        ordered_blocks = list(state.blocks)
        if ordered_blocks:
            score += min(len(ordered_blocks), 12) * 2.5
        for position, block in enumerate(ordered_blocks):
            score += self._score_segmentation_block(block)
            if position > 0:
                score += self._score_segmentation_transition(
                    previous=ordered_blocks[position - 1],
                    candidate=block,
                )

        preview_block = self._build_preview_block(state=state)
        if preview_block is not None:
            score += self._score_segmentation_block(preview_block, preview=True)
            previous_block = ordered_blocks[-1] if ordered_blocks else None
            if previous_block is not None:
                score += self._score_segmentation_transition(
                    previous=previous_block,
                    candidate=preview_block,
                )

        return SegmentationState(
            blocks=state.blocks,
            current_index=state.current_index,
            current_label=state.current_label,
            current_lines=state.current_lines,
            score=score,
        )

    def _build_preview_block(self, *, state: SegmentationState) -> DeviceSpecBlock | None:
        if state.current_index is None or not state.current_lines:
            return None
        preview_text = "\n".join(line.strip() for line in state.current_lines if line.strip()).strip()
        if not preview_text:
            return None
        inferred_type = self._infer_product_type_from_label(state.current_label) or GENERIC_PRODUCT_TYPE
        return DeviceSpecBlock(
            index=state.current_index,
            label=state.current_label or f"Item {state.current_index}",
            text=preview_text,
            product_type=inferred_type,
        )

    def _score_segmentation_block(self, block: DeviceSpecBlock, *, preview: bool = False) -> float:
        label = str(getattr(block, "label", "") or "").strip()
        text = str(getattr(block, "text", "") or "").strip()
        product_type = str(getattr(block, "product_type", "") or "").strip()
        index = int(getattr(block, "index", 0) or 0)
        lines = [line.strip() for line in text.splitlines() if line.strip()]

        if not label:
            return -24.0

        score = 0.0
        if self._is_probable_item_label(max(1, index), label):
            score += 7.0
        else:
            score -= 7.0

        if product_type and product_type != GENERIC_PRODUCT_TYPE:
            score += 4.0
        if self._looks_like_spec_continuation_label(label):
            score -= 18.0
        if self._is_probable_spec_fragment_label(label):
            score -= 18.0
        if self.should_exclude_device_block(
            label=label,
            text=text,
            product_type=product_type or GENERIC_PRODUCT_TYPE,
        ):
            score -= 20.0

        late_header_position = self._find_late_item_header_position(
            lines=lines,
            current_index=index,
            current_label=label,
        )
        if late_header_position is not None:
            score -= 16.0

        word_count = len(label.split())
        if 1 <= word_count <= 10:
            score += 2.0
        elif word_count >= 18:
            score -= 4.0

        if len(lines) > 1:
            score += 1.5
        elif not preview:
            score -= 1.0

        return score

    def _score_segmentation_transition(self, *, previous: DeviceSpecBlock, candidate: DeviceSpecBlock) -> float:
        previous_index = int(getattr(previous, "index", 0) or 0)
        candidate_index = int(getattr(candidate, "index", 0) or 0)
        candidate_label = str(getattr(candidate, "label", "") or "").strip()

        if candidate_index < previous_index:
            return -18.0
        if candidate_index == previous_index:
            if self._looks_like_spec_continuation_label(candidate_label) or self._is_probable_spec_fragment_label(
                candidate_label
            ):
                return -2.0
            return -10.0
        if candidate_index == previous_index + 1:
            return 2.5
        if candidate_index <= previous_index + 3:
            return 1.0
        return -2.0

    @staticmethod
    def _segmentation_block_signature(block: DeviceSpecBlock) -> tuple[int, str, str, str]:
        return (
            int(getattr(block, "index", 0) or 0),
            TbmtDeviceMatcher._normalize_text(str(getattr(block, "label", "") or ""))[:120],
            TbmtDeviceMatcher._normalize_text(str(getattr(block, "product_type", "") or ""))[:80],
            TbmtDeviceMatcher._normalize_text(str(getattr(block, "text", "") or ""))[:200],
        )

    @staticmethod
    def _segmentation_state_signature(state: SegmentationState) -> tuple[tuple[int, str, str, str], ...] | tuple:
        return (
            *[TbmtDeviceMatcher._segmentation_block_signature(block) for block in state.blocks],
            (
                int(state.current_index or 0),
                TbmtDeviceMatcher._normalize_text(state.current_label)[:120],
                "",
                "\n".join(
                    TbmtDeviceMatcher._normalize_text(line)[:80]
                    for line in state.current_lines[-3:]
                ),
            ),
        )

    def _prune_segmentation_states(
        self,
        states: list[SegmentationState],
        *,
        beam_width: int = 8,
    ) -> list[SegmentationState]:
        if not states:
            return [SegmentationState()]

        best_by_signature: dict[tuple[tuple[int, str, str, str], ...] | tuple, SegmentationState] = {}
        for state in states:
            signature = self._segmentation_state_signature(state)
            current_best = best_by_signature.get(signature)
            if current_best is None or state.score > current_best.score:
                best_by_signature[signature] = state

        ordered = sorted(
            best_by_signature.values(),
            key=lambda item: (item.score, len(item.blocks), len(item.current_lines)),
            reverse=True,
        )
        return ordered[: max(1, int(beam_width or 1))]

    @staticmethod
    def _is_probable_spec_fragment_label(label: str) -> bool:
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return False

        inferred_type = TbmtDeviceMatcher._infer_product_type_from_label(label)
        if inferred_type and inferred_type != GENERIC_PRODUCT_TYPE:
            return False
        has_hardware_signal = any(term in normalized for term in HARDWARE_SIGNAL_TERMS)

        compact_first_token = re.sub(r"[^a-z0-9.]+", "", normalized.split()[0]) if normalized.split() else ""
        if compact_first_token:
            if compact_first_token in {"input", "output", "nguon", "audio", "video", "hdcp"}:
                return True
            if re.fullmatch(
                r"\d+(?:[.,]\d+)?(?:khz|mhz|ghz|hz|tb|gb|mb|kb|w|kw|v|a|ma|mm|cm|m|inch|in|bit)?",
                compact_first_token,
            ):
                return True
        if not has_hardware_signal and DEVICE_BLOCK_RESUME_FIELD_PATTERN.match(str(label or "").strip()):
            return True
        if not has_hardware_signal and LABEL_FIELD_START_PATTERN.search(normalized) and len(normalized.split()) <= 8:
            return True
        if not has_hardware_signal and LABEL_TECHNICAL_SIGNAL_PATTERN.search(str(label or "")) and len(normalized.split()) <= 6:
            return True
        return False

    def _find_late_item_header_position(
        self,
        *,
        lines: list[str],
        current_index: int,
        current_label: str,
    ) -> int | None:
        if len(lines) < 2:
            return None

        current_label_is_continuation = self._looks_like_spec_continuation_label(current_label)
        for position, line in enumerate(lines[1:], start=1):
            candidate = self._parse_item_row_candidate(line, next_implicit_index=None)
            if candidate is None or not bool(getattr(candidate, "explicit_index", False)):
                continue
            candidate_label = str(getattr(candidate, "label", "") or "").strip()
            if self._looks_like_spec_continuation_label(candidate_label):
                continue
            candidate_index = int(getattr(candidate, "index", 0) or 0)
            if candidate_index < current_index:
                continue
            if candidate_index == current_index:
                if not current_label_is_continuation:
                    continue
            else:
                next_line = lines[position + 1] if position + 1 < len(lines) else ""
                scored = self._score_row_candidate(
                    candidate=candidate,
                    current_index=current_index,
                    current_lines=lines[:position],
                    next_line=next_line,
                )
                if float(getattr(scored, "score", 0.0) or 0.0) <= 0.0:
                    continue
            return position
        return None

    def _should_start_new_block(
        self,
        *,
        candidate: RowCandidate | None,
        current_index: int | None,
        current_lines: list[str],
        next_line: str,
    ) -> bool:
        if candidate is None:
            return False
        scored = self._score_row_candidate(
            candidate=candidate,
            current_index=current_index,
            current_lines=current_lines,
            next_line=next_line,
        )
        return scored.score > 0

    def _score_row_candidate(
        self,
        *,
        candidate: RowCandidate,
        current_index: int | None,
        current_lines: list[str],
        next_line: str,
    ) -> RowCandidate:
        score = 0
        reasons: list[str] = []
        normalized_label = self._normalize_text(candidate.label)
        normalized_next_line = self._normalize_text(next_line)

        if candidate.explicit_index:
            score += 2
            reasons.append("explicit_index")
        else:
            score += 1
            reasons.append("implicit_index")

        if current_index is None:
            if candidate.index <= 20:
                score += 1
                reasons.append("initial_index_in_range")
            else:
                score -= 3
                reasons.append("initial_index_too_large")
        else:
            if candidate.index <= current_index:
                # Nếu index nhỏ hơn hoặc bằng hiện tại (ví dụ quay về 1), 
                # ta chỉ trừ điểm nặng nếu label KHÔNG giống label phần cứng.
                if self._is_probable_item_label(candidate.index, candidate.label):
                    score -= 1  # Giảm trừ điểm nếu trông rất giống item mới (có thể sang section mới)
                    reasons.append("possible_section_restart")
                else:
                    score -= 6
                    reasons.append("non_increasing_index")
            elif candidate.index == current_index + 1:
                score += 2
                reasons.append("sequential_index")
            elif candidate.index <= current_index + 3:
                score += 1
                reasons.append("small_index_gap")
            elif self._should_accept_large_index_gap(
                current_index=current_index,
                next_index=candidate.index,
                label=candidate.label,
            ):
                score += 1
                reasons.append("accepted_large_gap")
            else:
                score -= 3
                reasons.append("rejected_large_gap")
            if candidate.index > current_index + 3 and len(candidate.label.split()) <= 4:
                score -= 2
                reasons.append("short_large_gap_candidate")

        if self._is_probable_item_label(max(1, candidate.index), candidate.label):
            score += 2
            reasons.append("probable_item_label")
        else:
            score -= 3
            reasons.append("improbable_item_label")

        if self._looks_like_spec_continuation_label(candidate.label):
            score -= 4
            reasons.append("spec_continuation_label")

        if candidate.kind in {"hierarchical", "pipe_hierarchical"}:
            score -= 1
            reasons.append("hierarchical_penalty")

        if normalized_label.startswith(ITEM_LABEL_CONTINUATION_PREFIXES):
            score -= 4
            reasons.append("continuation_prefix")

        if normalized_next_line and self._is_device_block_resume_line(normalized_next_line):
            score += 1
            reasons.append("next_line_looks_like_spec")

        if normalized_next_line and self._is_section_heading_line(next_line):
            score -= 1
            reasons.append("next_line_section_heading")

        if current_lines and len(current_lines) == 1 and self._looks_like_duplicate_wrapped_item_label(
            current_lines=current_lines,
            continuation=candidate.raw_line,
        ):
            score -= 3
            reasons.append("duplicate_wrapped_label")

        return RowCandidate(
            index=candidate.index,
            label=candidate.label,
            raw_line=candidate.raw_line,
            kind=candidate.kind,
            explicit_index=candidate.explicit_index,
            score=score,
            reasons=tuple(reasons),
        )

    @staticmethod
    def _looks_like_spec_continuation_label(label: str) -> bool:
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return False
        if normalized.startswith(ITEM_LABEL_CONTINUATION_PREFIXES):
            return True
        first_token = normalized.split()[0] if normalized.split() else ""
        if normalized.startswith(("channel ", "trieu mau")) or first_token.startswith("gen"):
            return True
        if normalized.startswith("cong "):
            return any(
                term in normalized
                for term in ("poe", "rj45", "lan", "toc do", "gigabit", "10/100", "1000")
            )
        if normalized.startswith(("port ", "ports ", "usb ", "hdmi ", "vga ", "rj45 ", "sata ")):
            return True
        return False

    @staticmethod
    def format_matched_product_names(device_matches: list[DeviceMatch]) -> str | None:
        # Render danh sách tên sản phẩm đã ghép để đưa vào UI/log.
        if not device_matches:
            return None
        lines = [
            f"{match.index}. {match.label}: {match.matched_product_name or 'N/A'}"
            for match in device_matches
        ]
        return "\n".join(lines)

    @staticmethod
    def format_datasheet_urls(device_matches: list[DeviceMatch]) -> str | None:
        # Render danh sách URL datasheet song song với label từng block.
        if not device_matches:
            return None
        lines = [
            f"{match.index}. {match.label}: {match.datasheet_url or 'N/A'}"
            for match in device_matches
        ]
        return "\n".join(lines)

    @staticmethod
    def summarize_product_types(product_types: list[str], fallback_product_type: str) -> str:
        # Gộp nhiều product_type thành một chuỗi ngắn, ổn định để hiển thị hoặc lưu log.
        unique_types: list[str] = []
        seen: set[str] = set()
        for value in product_types:
            product_type = (value or "").strip()
            if not product_type or product_type in seen:
                continue
            seen.add(product_type)
            unique_types.append(product_type)

        if not unique_types:
            return (fallback_product_type or GENERIC_PRODUCT_TYPE).strip()

        summary = ", ".join(unique_types)
        if len(summary) <= 255:
            return summary

        clipped: list[str] = []
        for product_type in unique_types:
            candidate = ", ".join(clipped + [product_type])
            if len(candidate) > 255:
                break
            clipped.append(product_type)
        if clipped:
            return ", ".join(clipped)
        return unique_types[0][:255]

    @staticmethod
    def format_suppliers_by_product_type(
        product_types: list[str],
        max_suppliers_per_type: int = DEFAULT_SUPPLIER_LIMIT,
        supplier_hints_by_product_type: dict[str, tuple[str, ...]] | None = None,
    ) -> str | None:
        # Sinh chuỗi gợi ý nhà cung cấp theo từng loại sản phẩm để product matcher ưu tiên đúng vendor.
        unique_types: list[str] = []
        seen: set[str] = set()
        for value in product_types:
            product_type = (value or "").strip()
            if not product_type or product_type in seen:
                continue
            seen.add(product_type)
            unique_types.append(product_type)

        lines: list[str] = []
        max_count = max(1, int(max_suppliers_per_type))
        for product_type in unique_types:
            supplier_hints = (
                tuple((supplier_hints_by_product_type or {}).get(product_type, ()))
                or SUPPLIER_HINTS_BY_PRODUCT_TYPE.get(product_type, ())
            )
            suppliers = []
            seen_suppliers: set[str] = set()
            for value in supplier_hints:
                supplier = " ".join((value or "").split()).strip()
                if not supplier:
                    continue
                key = supplier.lower()
                if key in seen_suppliers:
                    continue
                seen_suppliers.add(key)
                suppliers.append(supplier)
            if not suppliers:
                continue
            supplier_text = ", ".join(suppliers[:max_count])
            lines.append(f"{product_type}: {supplier_text}")

        if not lines:
            return None
        return "\n".join(lines)

    def _resolve_product_type(
        self,
        text: str,
        label: str,
        fallback_product_type: str,
        *,
        use_global_fallback: bool,
    ) -> str:
        # Ưu tiên label trước, rồi đến extractor, cuối cùng mới rơi về fallback chung.
        label_inferred = self._infer_product_type_from_label(label)
        inferred = self._spec_extractor.extract(text).product_type

        if self._should_keep_access_gate_generic(
            label=label,
            text=text,
            label_inferred=label_inferred,
            spec_inferred=inferred,
        ):
            return GENERIC_PRODUCT_TYPE

        if self._should_prefer_computer_over_biometric(
            label=label,
            text=text,
            label_inferred=label_inferred,
            spec_inferred=inferred,
        ):
            return "Computer"
        if self._should_prefer_computer_over_storage(
            label=label,
            text=text,
            label_inferred=label_inferred,
            spec_inferred=inferred,
        ):
            return "Computer"

        if label_inferred:
            return label_inferred
        if inferred and inferred != GENERIC_PRODUCT_TYPE:
            return inferred

        if use_global_fallback and fallback_product_type and fallback_product_type != GENERIC_PRODUCT_TYPE:
            return fallback_product_type
        return inferred or GENERIC_PRODUCT_TYPE

    @staticmethod
    def _should_keep_access_gate_generic(
        *,
        label: str,
        text: str,
        label_inferred: str | None,
        spec_inferred: str | None,
    ) -> bool:
        # Một số item biometric có chữ khóa/cổng ra vào nhưng vẫn nên giữ type chung thay vì ép sang biometric terminal.
        if label_inferred == GENERIC_PRODUCT_TYPE:
            return True
        if label_inferred != "Biometric terminal" and spec_inferred != "Biometric terminal":
            return False
        normalized = TbmtDeviceMatcher._normalize_text(" ".join(value for value in (label, text) if value))
        if not normalized:
            return False
        return any(token in normalized for token in ACCESS_GATE_LABEL_TERMS)

    @staticmethod
    def _should_prefer_computer_over_biometric(
        *,
        label: str,
        text: str,
        label_inferred: str | None,
        spec_inferred: str | None,
    ) -> bool:
        # Khi label/spec có nhiều tín hiệu máy tính hơn biometric thì ưu tiên Computer.
        if label_inferred != "Biometric terminal" and spec_inferred != "Biometric terminal":
            return False

        normalized = TbmtDeviceMatcher._normalize_text(" ".join(value for value in (label, text) if value))
        if not normalized:
            return False
        if any(token in normalized for token in BIOMETRIC_TERMINAL_STRONG_TERMS):
            return False

        signal_groups = 0
        if any(token in normalized for token in COMPUTER_CPU_SIGNAL_TERMS):
            signal_groups += 1
        if any(token in normalized for token in COMPUTER_OS_SIGNAL_TERMS):
            signal_groups += 1
        if any(token in normalized for token in COMPUTER_GPU_SIGNAL_TERMS):
            signal_groups += 1
        if any(token in normalized for token in COMPUTER_MEMORY_SIGNAL_TERMS):
            signal_groups += 1
        if any(token in normalized for token in COMPUTER_STORAGE_SIGNAL_TERMS):
            signal_groups += 1

        if signal_groups < 2:
            return False

        has_anchor = any(token in normalized for token in COMPUTER_STRONG_ANCHOR_TERMS) or any(
            token in normalized for token in COMPUTER_PROCESSING_LABEL_TERMS
        )
        return has_anchor

    @staticmethod
    def _should_prefer_computer_over_storage(
        *,
        label: str,
        text: str,
        label_inferred: str | None,
        spec_inferred: str | None,
    ) -> bool:
        if label_inferred != "Storage device" and spec_inferred != "Storage device":
            return False

        normalized = TbmtDeviceMatcher._normalize_text(" ".join(value for value in (label, text) if value))
        if not normalized:
            return False

        has_cpu_signal = any(token in normalized for token in COMPUTER_CPU_SIGNAL_TERMS)
        has_os_signal = any(token in normalized for token in COMPUTER_OS_SIGNAL_TERMS)
        has_gpu_signal = any(token in normalized for token in COMPUTER_GPU_SIGNAL_TERMS)
        has_memory_signal = any(token in normalized for token in COMPUTER_MEMORY_SIGNAL_TERMS)
        has_storage_signal = any(token in normalized for token in COMPUTER_STORAGE_SIGNAL_TERMS)
        signal_groups = sum(
            (
                has_cpu_signal,
                has_os_signal,
                has_gpu_signal,
                has_memory_signal,
                has_storage_signal,
            )
        )
        if signal_groups < 3:
            return False

        has_anchor = any(token in normalized for token in COMPUTER_STRONG_ANCHOR_TERMS) or any(
            token in normalized for token in COMPUTER_PROCESSING_LABEL_TERMS
        )
        if has_anchor:
            return True
        return has_cpu_signal and has_os_signal and (has_gpu_signal or has_memory_signal)

    @staticmethod
    def _split_inline_hierarchical_item_rows(lines: list[str]) -> list[str]:
        # Tách các dòng có nhiều marker item dính liền nhau thành từng dòng riêng.
        output: list[str] = []
        for raw_line in lines:
            line = re.sub(r"\s+", " ", raw_line or "").strip()
            if not line:
                continue

            split_points: list[int] = [0]
            for match in INLINE_HIERARCHICAL_ITEM_MARKER_PATTERN.finditer(line):
                marker = (match.group(1) or "").strip()
                prefix = line[: match.start(1)]
                tail = line[match.end() :]
                if TbmtDeviceMatcher._looks_like_inline_measurement_marker(prefix, marker, tail):
                    continue
                if not TbmtDeviceMatcher._is_probable_hierarchical_item_label(marker, tail):
                    continue
                split_points.append(match.start(1))

            if len(split_points) == 1:
                output.append(line)
                continue

            split_points = sorted(set(split_points))
            for index, start in enumerate(split_points):
                end = split_points[index + 1] if index + 1 < len(split_points) else len(line)
                chunk = line[start:end].strip(" ,;")
                if chunk:
                    output.append(chunk)
        return output

    @staticmethod
    def _looks_like_inline_measurement_marker(prefix: str, marker: str, tail: str) -> bool:
        normalized_prefix = TbmtDeviceMatcher._normalize_text(prefix)
        normalized_tail = TbmtDeviceMatcher._normalize_text(tail)
        if not normalized_tail:
            return False
        if TbmtDeviceMatcher._looks_like_measurement_range_continuation(normalized_tail):
            return True
        first_token = normalized_tail.split()[0]
        if first_token in HIERARCHICAL_MEASUREMENT_PREFIXES:
            return True
        if first_token.startswith("gen") or first_token in {"channel", "trieu", "million"}:
            return True
        if normalized_prefix.endswith(
            (
                " usb",
                " audio",
                " high definition",
                " pcie",
                " hdmi",
                " displayport",
            )
        ):
            return True
        marker_parts = [part for part in str(marker or "").split(".") if part]
        if len(marker_parts) != 2:
            return False
        try:
            leading_value = int(marker_parts[0])
        except ValueError:
            return False
        return leading_value >= 20 and first_token in {"inch", "inches", "hz", "ghz", "mhz", "kg", "mm", "cm"}

    @staticmethod
    def _looks_like_measurement_range_continuation(normalized_label: str) -> bool:
        tokens = [re.sub(r"[^a-z0-9.,]+", "", token) for token in str(normalized_label or "").split()]
        tokens = [token for token in tokens if token]
        if len(tokens) < 3:
            return False
        if tokens[0] not in {"den", "to"}:
            return False

        numeric_seen = 0
        for token in tokens[1:5]:
            compact = re.sub(r"[^a-z0-9]+", "", token)
            if not compact:
                continue
            if re.fullmatch(r"\d+(?:[.,]\d+)?", token):
                numeric_seen += 1
                continue
            if compact in HIERARCHICAL_MEASUREMENT_PREFIXES:
                return numeric_seen > 0
            break
        return False

    @staticmethod
    def _merge_standalone_hierarchical_item_markers(lines: list[str]) -> list[str]:
        # Ghép marker đứng một mình với dòng kế tiếp nếu chúng thực sự là cùng một item phân cấp.
        if not lines:
            return []

        output: list[str] = []
        index = 0
        while index < len(lines):
            current = re.sub(r"\s+", " ", lines[index] or "").strip()
            marker_match = HIERARCHICAL_ITEM_MARKER_ONLY_PATTERN.match(current)
            if marker_match is None or index + 1 >= len(lines):
                if current:
                    output.append(current)
                index += 1
                continue

            marker = (marker_match.group(1) or "").strip()
            next_line = re.sub(r"\s+", " ", lines[index + 1] or "").strip()
            merged_line: str | None = None
            consumed = 1

            if next_line and TbmtDeviceMatcher._is_probable_hierarchical_item_label(marker, next_line):
                merged_line = f"{marker} {next_line}"
                consumed = 2
            elif index + 2 < len(lines):
                next_line_2 = re.sub(r"\s+", " ", lines[index + 2] or "").strip()
                joined = re.sub(r"\s+", " ", f"{next_line} {next_line_2}").strip()
                if joined and TbmtDeviceMatcher._is_probable_hierarchical_item_label(marker, joined):
                    merged_line = f"{marker} {joined}"
                    consumed = 3

            if merged_line:
                output.append(merged_line)
                index += consumed
                continue

            output.append(current)
            index += 1

        return output

    @staticmethod
    def _compact_item_label(label: str) -> str:
        # Rút gọn label item để bỏ phần số lượng/metadata dư thừa lẫn trong cùng một dòng.
        cleaned = re.sub(r"\s+", " ", label or "").strip(" ,;")
        if not cleaned:
            return ""

        quantity_match = LABEL_QUANTITY_SIGNAL_PATTERN.search(cleaned)
        if quantity_match is not None and quantity_match.start() > 0:
            candidate = cleaned[: quantity_match.start()].strip(" -,:;")
            if candidate:
                return TbmtDeviceMatcher._trim_label_before_field_markers(candidate)

        original_words = cleaned.split()
        normalized_words = TbmtDeviceMatcher._normalize_text(cleaned).split()
        normalized_tokens = [re.sub(r"[^a-z0-9]+", "", token) for token in normalized_words]
        quantity_start_index = TbmtDeviceMatcher._find_quantity_start_word_index(normalized_words)
        if (
            quantity_start_index is not None
            and quantity_start_index > 0
            and len(original_words) == len(normalized_words)
        ):
            candidate = " ".join(original_words[:quantity_start_index]).strip(" -,:;")
            if candidate:
                return TbmtDeviceMatcher._trim_label_before_field_markers(candidate)

        if original_words and normalized_tokens and len(original_words) == len(normalized_tokens):
            for marker in NON_TECHNICAL_LABEL_BREAK_MARKERS:
                marker_words = marker.split()
                marker_len = len(marker_words)
                if marker_len <= 0 or marker_len >= len(normalized_tokens):
                    continue
                for start_index in range(1, len(normalized_tokens) - marker_len + 1):
                    if normalized_tokens[start_index : start_index + marker_len] != marker_words:
                        continue
                    candidate = " ".join(original_words[:start_index]).strip(" -,:;")
                    if candidate:
                        return candidate

        if original_words and normalized_tokens and len(original_words) == len(normalized_tokens):
            for marker in LABEL_EMBEDDED_SPEC_BREAK_MARKERS:
                marker_words = marker.split()
                marker_len = len(marker_words)
                if marker_len <= 0 or marker_len >= len(normalized_tokens):
                    continue
                for start_index in range(1, len(normalized_tokens) - marker_len + 1):
                    if normalized_tokens[start_index : start_index + marker_len] != marker_words:
                        continue
                    tail = " ".join(original_words[start_index:])
                    if not LABEL_TECHNICAL_SIGNAL_PATTERN.search(tail):
                        continue
                    candidate = " ".join(original_words[:start_index]).strip(" -,:;")
                    if candidate:
                        return candidate

        return TbmtDeviceMatcher._trim_label_before_field_markers(
            TbmtDeviceMatcher._strip_inline_table_header_noise_from_label(cleaned)
        )

    @staticmethod
    def _find_quantity_start_word_index(normalized_words: list[str]) -> int | None:
        # Tìm vị trí bắt đầu của cụm số lượng trong label để cắt bớt phần hậu tố thừa.
        single_token_units = {"chiec", "cai", "bo", "goi", "met", "soi", "thung", "cuon", "license"}
        for index, token in enumerate(normalized_words):
            if token in single_token_units:
                if index + 1 < len(normalized_words) and re.fullmatch(r"\d+(?:[.,]\d+)?", normalized_words[index + 1]):
                    return index
                continue
            if token == "ban" and index + 2 < len(normalized_words):
                if normalized_words[index + 1] == "quyen" and re.fullmatch(r"\d+(?:[.,]\d+)?", normalized_words[index + 2]):
                    return index
        return None

    @staticmethod
    def _trim_label_before_field_markers(label: str) -> str:
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -,:;")
        if not cleaned:
            return ""

        original_words = cleaned.split()
        normalized_words = TbmtDeviceMatcher._normalize_text(cleaned).split()
        normalized_tokens = [re.sub(r"[^a-z0-9]+", "", token) for token in normalized_words]
        if not original_words or len(original_words) != len(normalized_tokens):
            return cleaned

        for marker in LABEL_EMBEDDED_SPEC_BREAK_MARKERS:
            marker_words = marker.split()
            marker_len = len(marker_words)
            if marker_len <= 0 or marker_len >= len(normalized_tokens):
                continue
            for start_index in range(1, len(normalized_tokens) - marker_len + 1):
                if normalized_tokens[start_index : start_index + marker_len] != marker_words:
                    continue
                candidate = " ".join(original_words[:start_index]).strip(" -,:;")
                if candidate:
                    return candidate
        return cleaned

    @staticmethod
    def _strip_inline_table_header_noise_from_label(label: str) -> str:
        # Cắt phần header bảng/tiêu đề cột bị dính vào label item.
        cleaned = re.sub(r"\s+", " ", label or "").strip(" ,;")
        if not cleaned:
            return ""

        original_words = cleaned.split()
        normalized_words = TbmtDeviceMatcher._normalize_text(cleaned).split()
        if len(original_words) != len(normalized_words):
            return cleaned

        cut_index = len(normalized_words)
        for phrase in ITEM_LABEL_HEADER_NOISE_PHRASES:
            phrase_len = len(phrase)
            if phrase_len <= 0 or phrase_len > len(normalized_words):
                continue
            for start_index in range(0, len(normalized_words) - phrase_len + 1):
                if tuple(normalized_words[start_index : start_index + phrase_len]) != phrase:
                    continue
                cut_index = min(cut_index, start_index)
                break

        if cut_index <= 0 or cut_index >= len(original_words):
            return cleaned
        candidate = " ".join(original_words[:cut_index]).strip(" -,:;")
        return candidate or cleaned

    @staticmethod
    def _parse_item_row_candidate(line: str, *, next_implicit_index: int | None = None) -> RowCandidate | None:
        # Parse thô một dòng có khả năng mở block item, chưa quyết định split ngay.
        pipe_match = ITEM_ROW_PIPE_PATTERN.match(line or "")
        if pipe_match is not None:
            marker = (pipe_match.group(1) or "").strip()
            cells = TbmtDeviceMatcher._split_pipe_row_cells(line)
            raw_label = re.sub(r"\s+", " ", pipe_match.group(2)).strip()
            spec_hint = TbmtDeviceMatcher._build_pipe_row_spec_hint(cells[2] if len(cells) > 2 else "")
            label = raw_label
            if "." in marker:
                if TbmtDeviceMatcher._is_probable_hierarchical_item_label(marker, label):
                    compact_label = TbmtDeviceMatcher._compact_item_label(label)
                    if next_implicit_index is not None:
                        return RowCandidate(
                            index=next_implicit_index,
                            label=compact_label,
                            raw_line=str(line or "").strip(),
                            kind="pipe_hierarchical",
                            explicit_index=False,
                        )
                    return RowCandidate(
                        index=int(marker.split(".", 1)[0]),
                        label=compact_label,
                        raw_line=str(line or "").strip(),
                        kind="pipe_hierarchical",
                        explicit_index=True,
                    )
                combined_label = TbmtDeviceMatcher._combine_pipe_row_label(raw_label, spec_hint)
                if combined_label and TbmtDeviceMatcher._is_probable_hierarchical_item_label(marker, combined_label):
                    compact_label = TbmtDeviceMatcher._compact_item_label(combined_label)
                    if next_implicit_index is not None:
                        return RowCandidate(
                            index=next_implicit_index,
                            label=compact_label,
                            raw_line=str(line or "").strip(),
                            kind="pipe_hierarchical",
                            explicit_index=False,
                        )
                    return RowCandidate(
                        index=int(marker.split(".", 1)[0]),
                        label=compact_label,
                        raw_line=str(line or "").strip(),
                        kind="pipe_hierarchical",
                        explicit_index=True,
                    )
                return None
            index = int(marker)
            if TbmtDeviceMatcher._is_probable_item_label(index, label):
                compacted = TbmtDeviceMatcher._compact_item_label(label)
                if TbmtDeviceMatcher._should_compact_plain_item_label(label):
                    return RowCandidate(
                        index=index,
                        label=compacted,
                        raw_line=str(line or "").strip(),
                        kind="pipe",
                        explicit_index=True,
                    )
                return RowCandidate(
                    index=index,
                    label=label,
                    raw_line=str(line or "").strip(),
                    kind="pipe",
                    explicit_index=True,
                )
            combined_label = TbmtDeviceMatcher._combine_pipe_row_label(raw_label, spec_hint)
            if combined_label and TbmtDeviceMatcher._is_probable_item_label(index, combined_label):
                compacted = TbmtDeviceMatcher._compact_item_label(combined_label)
                if TbmtDeviceMatcher._should_compact_plain_item_label(combined_label):
                    return RowCandidate(
                        index=index,
                        label=compacted,
                        raw_line=str(line or "").strip(),
                        kind="pipe",
                        explicit_index=True,
                    )
                return RowCandidate(
                    index=index,
                    label=combined_label,
                    raw_line=str(line or "").strip(),
                    kind="pipe",
                    explicit_index=True,
                )
            return None

        hierarchical_match = HIERARCHICAL_ITEM_ROW_PATTERN.match(line or "")
        if hierarchical_match is not None:
            marker = (hierarchical_match.group(1) or "").strip()
            label = re.sub(r"\s+", " ", hierarchical_match.group(2)).strip()
            if TbmtDeviceMatcher._is_probable_hierarchical_item_label(marker, label):
                compact_label = TbmtDeviceMatcher._compact_item_label(label)
                if next_implicit_index is not None:
                    return RowCandidate(
                        index=next_implicit_index,
                        label=compact_label,
                        raw_line=str(line or "").strip(),
                        kind="hierarchical",
                        explicit_index=False,
                    )
                return RowCandidate(
                    index=int(marker.split(".", 1)[0]),
                    label=compact_label,
                    raw_line=str(line or "").strip(),
                    kind="hierarchical",
                    explicit_index=True,
                )

        text_match = ITEM_ROW_TEXT_PATTERN.match(line or "")
        if text_match is not None:
            index = int(text_match.group(1))
            label = re.sub(r"\s+", " ", text_match.group(2)).strip()
            if TbmtDeviceMatcher._is_probable_item_label(index, label):
                compacted = TbmtDeviceMatcher._compact_item_label(label)
                if TbmtDeviceMatcher._should_compact_plain_item_label(label):
                    return RowCandidate(
                        index=index,
                        label=compacted,
                        raw_line=str(line or "").strip(),
                        kind="text",
                        explicit_index=True,
                    )
                return RowCandidate(
                    index=index,
                    label=label,
                    raw_line=str(line or "").strip(),
                    kind="text",
                    explicit_index=True,
                )

        if next_implicit_index is None:
            return None

        plus_match = ITEM_ROW_PLUS_PATTERN.match(line or "")
        if plus_match is None:
            return None
        label = re.sub(r"\s+", " ", plus_match.group(1)).strip()
        if not TbmtDeviceMatcher._is_probable_plus_item_label(label):
            return None
        return RowCandidate(
            index=next_implicit_index,
            label=label,
            raw_line=str(line or "").strip(),
            kind="plus",
            explicit_index=False,
        )

    @staticmethod
    def _parse_item_row(line: str, *, next_implicit_index: int | None = None) -> tuple[int, str] | None:
        candidate = TbmtDeviceMatcher._parse_item_row_candidate(
            line,
            next_implicit_index=next_implicit_index,
        )
        if candidate is None:
            return None
        return candidate.index, candidate.label

    @staticmethod
    def _is_probable_hierarchical_item_label(marker: str, label: str) -> bool:
        # Chỉ nhận marker phân cấp khi label đủ giống một item thiết bị thực sự.
        marker_parts = [part for part in (marker or "").split(".") if part]
        if len(marker_parts) < 2:
            return False
        if len(marker_parts) > 2:
            return False
        try:
            numeric_parts = [int(part) for part in marker_parts]
        except ValueError:
            return False
        if numeric_parts[0] <= 0 or numeric_parts[0] > 99:
            return False
        if any(part <= 0 or part > 99 for part in numeric_parts[1:]):
            return False

        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*")
        if not cleaned:
            return False
        if not TbmtDeviceMatcher._is_probable_item_label(max(1, numeric_parts[0]), cleaned):
            return False

        normalized = TbmtDeviceMatcher._normalize_text(cleaned)
        if not normalized:
            return False
        if TbmtDeviceMatcher._looks_like_measurement_range_continuation(normalized):
            return False
        if normalized.startswith(ITEM_LABEL_CONTINUATION_PREFIXES):
            return False
        first_token = re.sub(r"[^a-z0-9]+", "", normalized.split()[0])
        if not first_token:
            return False
        for prefix in HIERARCHICAL_MEASUREMENT_PREFIXES:
            if first_token == prefix:
                return False
            suffix = first_token[len(prefix) :] if first_token.startswith(prefix) else ""
            if suffix and suffix.isdigit():
                return False
        if first_token in LARGE_GAP_SPEC_PREFIXES:
            if first_token != "bo" or not TbmtDeviceMatcher._is_bo_prefixed_hardware_label(
                cleaned=cleaned,
                normalized=normalized,
            ):
                return False
        if re.fullmatch(r"\d+(?:[.,]\d+)?", first_token):
            return False
        inferred = TbmtDeviceMatcher._infer_product_type_from_label(cleaned)
        if len(cleaned.split()) == 1 and (not inferred or inferred == GENERIC_PRODUCT_TYPE):
            return False
        return True

    @staticmethod
    def _is_probable_item_label(index: int, label: str) -> bool:
        # Dùng cho item đánh số đơn giản, tránh nhầm heading chung hoặc câu mô tả.
        if index <= 0 or index > 99:
            return False
        cleaned = re.sub(r"\s+", " ", label or "").strip(" -:+*")
        if not cleaned or len(cleaned) < 3:
            return False
        if cleaned[0] in ".,;/)]":
            return False
        normalized = TbmtDeviceMatcher._normalize_text(cleaned)
        if normalized.startswith(ITEM_LABEL_CONTINUATION_PREFIXES):
            return False
        if NON_ITEM_LABEL_PATTERN.search(normalized):
            return False
        if normalized in GENERIC_ITEM_SECTION_LABELS:
            return False
        if not re.search(r"[A-Za-zÀ-ỹà-ỹ]", cleaned):
            return False
        first_token = re.sub(r"[^a-z0-9]+", "", normalized.split()[0]) if normalized.split() else ""
        if not first_token:
            return False
        if first_token in ITEM_LABEL_SUSPICIOUS_FIRST_TOKENS:
            return False
        if re.fullmatch(r"gen\d+", first_token):
            return False
        if re.fullmatch(r"\d+(?:[.,]\d+)?", first_token):
            return False
        return True

    @staticmethod
    def _is_probable_plus_item_label(label: str) -> bool:
        # Dạng "+ ..." thường là item phụ, nhưng chỉ giữ khi nó giống label phần cứng.
        cleaned = TbmtDeviceMatcher._sanitize_fallback_label(label)
        if not cleaned or TbmtDeviceMatcher._is_generic_heading_label(cleaned):
            return False
        if cleaned.endswith((".", ";", ":")):
            return False
        if len(cleaned.split()) > 14:
            return False

        normalized = TbmtDeviceMatcher._normalize_text(cleaned)
        if NON_ITEM_LABEL_PATTERN.search(normalized):
            return False
        if not re.search(r"[a-z]", normalized):
            return False
        if normalized.startswith(
            (
                "chong ",
                "tao ",
                "ho tro ",
                "su dung ",
                "co the ",
                "tu dong ",
                "chay ",
                "ghi ",
                "nhan dien ",
                "hien ",
                "ghi lai ",
                "tinh nang ",
            )
        ):
            return False

        inferred = TbmtDeviceMatcher._infer_product_type_from_label(cleaned)
        if inferred and inferred != GENERIC_PRODUCT_TYPE:
            return True
        return any(
            term in normalized
            for term in (
                "camera",
                "switch",
                "server",
                "may chu",
                "may tinh",
                "desktop",
                "workstation",
                "man hinh",
                "monitor",
                "dau ghi",
                "nvr",
                "dvr",
                "radar",
                "ups",
                "luu dien",
                "cap quang",
                "cap mang",
                "module quang",
                "odf",
                "tu rack",
                "tu ky thuat",
                "rack",
            )
        )

        if not re.search(r"[A-Za-zÃ€-á»¹Ã -á»¹]", cleaned):
            return False
        return False

    @staticmethod
    def _should_merge_wrapped_item_label(*, current_lines: list[str], line: str) -> bool:
        # Quyết định xem dòng kế tiếp có phải là phần nối tiếp của label item hiện tại không.
        if len(current_lines) != 1:
            return False

        cleaned = re.sub(r"\s+", " ", line or "").strip()
        if not cleaned:
            return False
        if TbmtDeviceMatcher._is_page_number_line(cleaned):
            return False
        if cleaned[0] in "-+*•":
            return False
        if (
            ITEM_ROW_PIPE_PATTERN.match(cleaned)
            or ITEM_ROW_TEXT_PATTERN.match(cleaned)
            or HIERARCHICAL_ITEM_ROW_PATTERN.match(cleaned)
        ):
            return False
        if ":" in cleaned:
            return False

        normalized = TbmtDeviceMatcher._normalize_text(cleaned)
        if TbmtDeviceMatcher._looks_like_duplicate_wrapped_item_label(
            current_lines=current_lines,
            continuation=cleaned,
        ):
            return False
        if cleaned[0].islower():
            return True

        parts = cleaned.split()
        if len(parts) == 1 and any(char.isdigit() for char in cleaned):
            return True

        # Một số bảng gói tên thiết bị sang dòng hiển thị tiếp theo, ví dụ
        # "Thiet bi xu ly" + "AI Khuon mat". Giữ continuation ngắn như một phần của label,
        # nhưng tránh nhập nhầm các field kỹ thuật riêng biệt.
        if len(parts) <= 4 and not any(char.isdigit() for char in cleaned):
            if NON_ITEM_LABEL_PATTERN.search(normalized):
                return False
            if normalized in GENERIC_ITEM_SECTION_LABELS:
                return False
            if LABEL_FIELD_START_PATTERN.search(normalized):
                return False
            return True
        return False

    @staticmethod
    def _merge_wrapped_item_label(label: str, continuation: str) -> str:
        merged = f"{label or ''} {continuation or ''}"
        return re.sub(r"\s+", " ", merged).strip()

    @staticmethod
    def _should_compact_plain_item_label(label: str) -> bool:
        # Xác định label dạng text thường nào cần rút gọn trước khi hiển thị/ghép.
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return False
        if ":" in str(label or ""):
            return True
        if "stt" in normalized or "danh muc hang hoa thiet bi" in normalized:
            return True
        if LABEL_FIELD_START_PATTERN.search(normalized):
            return True
        if any(marker in normalized for marker in NON_TECHNICAL_LABEL_BREAK_MARKERS):
            return True
        return False

    @staticmethod
    def _looks_like_duplicate_wrapped_item_label(*, current_lines: list[str], continuation: str) -> bool:
        # Bỏ qua continuation nếu nó chỉ lặp lại gần như nguyên xi label đã có.
        if not current_lines:
            return False
        current_header = re.sub(
            r"^\s*(?:\d{1,2}(?:\.\d{1,2}){0,2})\s+",
            "",
            str(current_lines[0] or "").strip(),
        )
        normalized_header = TbmtDeviceMatcher._normalize_text(current_header)
        normalized_continuation = TbmtDeviceMatcher._normalize_text(continuation)
        if not normalized_header or not normalized_continuation:
            return False
        if normalized_continuation == normalized_header:
            return True
        if normalized_continuation in normalized_header:
            return True
        header_tokens = normalized_header.split()
        continuation_tokens = normalized_continuation.split()
        return bool(continuation_tokens) and all(token in header_tokens for token in continuation_tokens)

    @staticmethod
    def _is_bo_prefixed_hardware_label(*, cleaned: str, normalized: str) -> bool:
        # "Bo ..." chỉ nên giữ nếu thật sự là cụm hardware chứ không phải cụm mô tả chung.
        if not normalized.startswith("bo "):
            return False
        inferred = TbmtDeviceMatcher._infer_product_type_from_label(cleaned)
        if inferred and inferred != GENERIC_PRODUCT_TYPE:
            return True
        return any(term in normalized for term in HARDWARE_SIGNAL_TERMS)

    @staticmethod
    def _should_accept_large_index_gap(*, current_index: int, next_index: int, label: str) -> bool:
        # Cho phép nhảy index lớn hơn khi label có tín hiệu mạnh rằng đây vẫn là item hardware hợp lệ.
        if next_index <= current_index + 3 or next_index > 99:
            return False

        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return False

        first_token = normalized.split()[0]
        if first_token in LARGE_GAP_SPEC_PREFIXES:
            if first_token != "bo" or not TbmtDeviceMatcher._is_bo_prefixed_hardware_label(
                cleaned=label,
                normalized=normalized,
            ):
                return False

        return any(term in normalized for term in LARGE_GAP_ITEM_SIGNAL_TERMS)

    @staticmethod
    def _normalize_block_header_line(*, line: str, parsed_label: str) -> str:
        # Chuẩn hóa dòng header item để dùng label đã compact thay cho label thô nếu cần.
        original = str(line or "").strip()
        if not original:
            return ""

        pipe_match = ITEM_ROW_PIPE_PATTERN.match(original)
        if pipe_match is not None:
            index = pipe_match.group(1)
            original_label = re.sub(r"\s+", " ", pipe_match.group(2)).strip()
            if (
                parsed_label
                and parsed_label != original_label
                and TbmtDeviceMatcher._should_compact_plain_item_label(original_label)
            ):
                return f"{index} {parsed_label}".strip()
            return original

        hierarchical_match = HIERARCHICAL_ITEM_ROW_PATTERN.match(original)
        if hierarchical_match is not None:
            marker = (hierarchical_match.group(1) or "").strip()
            original_label = re.sub(r"\s+", " ", hierarchical_match.group(2)).strip()
            if (
                parsed_label
                and parsed_label != original_label
                and TbmtDeviceMatcher._should_compact_plain_item_label(original_label)
            ):
                return f"{marker} {parsed_label}".strip()
            return original

        text_match = ITEM_ROW_TEXT_PATTERN.match(original)
        if text_match is not None:
            index = text_match.group(1)
            original_label = re.sub(r"\s+", " ", text_match.group(2)).strip()
            if (
                parsed_label
                and parsed_label != original_label
                and TbmtDeviceMatcher._should_compact_plain_item_label(original_label)
            ):
                return f"{index} {parsed_label}".strip()
            return original

        return original

    @staticmethod
    def _build_initial_block_lines(*, line: str, parsed_label: str) -> tuple[str, ...]:
        header_line = TbmtDeviceMatcher._normalize_block_header_line(line=line, parsed_label=parsed_label)
        continuation = TbmtDeviceMatcher._extract_inline_header_continuation(line=line, parsed_label=parsed_label)
        if continuation and continuation != header_line:
            return (header_line, continuation)
        return (header_line,)

    @staticmethod
    def _extract_inline_header_continuation(*, line: str, parsed_label: str) -> str:
        original = str(line or "").strip()
        if not original or not parsed_label:
            return ""

        original_label = ""
        for pattern in (ITEM_ROW_PIPE_PATTERN, HIERARCHICAL_ITEM_ROW_PATTERN, ITEM_ROW_TEXT_PATTERN):
            match = pattern.match(original)
            if match is None:
                continue
            original_label = re.sub(r"\s+", " ", match.group(2)).strip()
            break
        if not original_label:
            return ""

        original_words = original_label.split()
        parsed_words = re.sub(r"\s+", " ", parsed_label or "").strip().split()
        normalized_original_words = [TbmtDeviceMatcher._normalize_text(word) for word in original_words]
        normalized_parsed_words = [TbmtDeviceMatcher._normalize_text(word) for word in parsed_words]
        if not normalized_original_words or not normalized_parsed_words:
            return ""

        shared_prefix_length = 0
        for original_word, parsed_word in zip(normalized_original_words, normalized_parsed_words):
            if original_word != parsed_word:
                break
            shared_prefix_length += 1
        if shared_prefix_length < len(normalized_parsed_words):
            return ""

        tail_words = original_words[shared_prefix_length:]
        if not tail_words:
            return ""

        tail_words = TbmtDeviceMatcher._strip_leading_quantity_words(tail_words)
        tail_words = TbmtDeviceMatcher._strip_leading_header_noise_words(tail_words)
        continuation = " ".join(tail_words).strip(" -,:;|")
        return re.sub(r"\s+", " ", continuation)

    @staticmethod
    def _strip_leading_quantity_words(words: list[str]) -> list[str]:
        if len(words) < 2:
            return words
        if TbmtDeviceMatcher._normalize_text(words[0]) not in {"chiec", "cai", "bo", "goi", "met", "soi", "cuon", "thung", "license"}:
            return words
        if not re.fullmatch(r"\d+(?:[.,]\d+)?", TbmtDeviceMatcher._normalize_text(words[1])):
            return words
        return words[2:]

    @staticmethod
    def _strip_leading_header_noise_words(words: list[str]) -> list[str]:
        if not words:
            return words

        remaining_words = list(words)
        while remaining_words:
            normalized_words = [TbmtDeviceMatcher._normalize_text(word) for word in remaining_words]
            matched_phrase = False
            for phrase in ITEM_LABEL_HEADER_NOISE_PHRASES:
                phrase_len = len(phrase)
                if phrase_len <= 0 or len(normalized_words) < phrase_len:
                    continue
                if tuple(normalized_words[:phrase_len]) != phrase:
                    continue
                remaining_words = remaining_words[phrase_len:]
                matched_phrase = True
                break
            if matched_phrase:
                continue
            break
        return remaining_words

    @staticmethod
    def _split_pipe_row_cells(line: str) -> list[str]:
        # Tách từng cột trong dòng bảng pipe-delimited.
        stripped = str(line or "").strip().strip("|")
        if not stripped:
            return []
        return [re.sub(r"\s+", " ", cell).strip() for cell in stripped.split("|")]

    @staticmethod
    def _build_pipe_row_spec_hint(value: str) -> str:
        # Lấy một cụm ngắn từ cột spec để hỗ trợ nhận diện label thật của dòng bảng.
        cleaned = re.sub(r"\s+", " ", value or "").strip(" -|")
        if not cleaned:
            return ""
        before_colon = cleaned.split(":", 1)[0].strip()
        if before_colon and len(before_colon.split()) <= 6:
            return before_colon
        return " ".join(cleaned.split()[:6]).strip()

    @staticmethod
    def _combine_pipe_row_label(label: str, spec_hint: str) -> str:
        # Ghép label và hint spec khi cột bảng bị tách ngữ nghĩa nhưng vẫn là cùng một item.
        left = re.sub(r"\s+", " ", label or "").strip(" -|")
        right = re.sub(r"\s+", " ", spec_hint or "").strip(" -|")
        if not right:
            return left
        if not left:
            return right
        normalized_left = TbmtDeviceMatcher._normalize_text(left)
        normalized_right = TbmtDeviceMatcher._normalize_text(right)
        if normalized_right and normalized_right in normalized_left:
            return left
        return f"{left} {right}".strip()

    def _clean_block_lines(self, lines: list[str]) -> list[str]:
        # Dọn block trước khi match: bỏ header bảng, compliance block và boilerplate thừa.
        if not lines:
            return []

        cleaned: list[str] = [lines[0]]
        skipping_compliance = False

        for line in lines[1:]:
            normalized = self._normalize_text(line)
            if self._is_table_header_fragment_line(normalized):
                continue
            if self._is_device_block_boilerplate_break_line(normalized):
                break

            if skipping_compliance:
                if self._is_device_block_resume_line(normalized):
                    skipping_compliance = False
                else:
                    continue

            if self._is_device_block_compliance_line(normalized):
                skipping_compliance = True
                continue

            cleaned.append(line)

        return cleaned

    @staticmethod
    def _is_device_block_compliance_line(normalized_line: str) -> bool:
        return any(pattern.search(normalized_line) for pattern in DEVICE_BLOCK_COMPLIANCE_START_PATTERNS)

    @staticmethod
    def _is_device_block_boilerplate_break_line(normalized_line: str) -> bool:
        return any(pattern.search(normalized_line) for pattern in DEVICE_BLOCK_BOILERPLATE_BREAK_PATTERNS)

    @staticmethod
    def _is_table_header_fragment_line(normalized_line: str) -> bool:
        compact = re.sub(r"\s+", " ", normalized_line or "").strip()
        if not compact:
            return False
        if compact in TABLE_HEADER_FRAGMENT_LINES:
            return True
        if compact.startswith("stt ") and "danh muc" in compact:
            return True
        if compact.startswith("mo ta thong so ky thuat") and ("don vi" in compact or "on vi" in compact):
            return True
        if "danh muc" in compact and "hang hoa thiet" in compact and "bi" in compact:
            return True
        return False

    @staticmethod
    def _is_device_block_resume_line(normalized_line: str) -> bool:
        stripped = normalized_line.strip(" -+*")
        if not stripped:
            return False
        if stripped.startswith("bao hanh"):
            return True
        if TbmtDeviceMatcher._is_device_block_compliance_line(normalized_line):
            return False
        if TbmtDeviceMatcher._is_device_block_boilerplate_break_line(normalized_line):
            return False
        return bool(DEVICE_BLOCK_RESUME_FIELD_PATTERN.match(stripped))

    @staticmethod
    def _is_section_heading_line(line: str) -> bool:
        normalized = TbmtDeviceMatcher._normalize_text(line)
        if not normalized:
            return False
        return any(pattern.match(normalized) for pattern in SECTION_HEADING_START_PATTERNS)

    @staticmethod
    def _infer_fallback_label(lines: list[str], fallback_product_type: str) -> str:
        for line in lines:
            if "|" in line:
                continue
            cleaned = TbmtDeviceMatcher._sanitize_fallback_label(line)
            if not cleaned:
                continue
            if TbmtDeviceMatcher._is_generic_heading_label(cleaned):
                continue
            if cleaned:
                return cleaned[:160]
        return fallback_product_type or "Device"

    @staticmethod
    def _sanitize_fallback_label(line: str) -> str:
        cleaned = re.sub(r"\s+", " ", line or "").strip()
        if not cleaned:
            return ""
        cleaned = re.sub(r"^[+\-*•]+", "", cleaned).strip()
        cleaned = re.sub(r"^\d+(?:\.\d+){1,2}\s*", "", cleaned)
        cleaned = re.sub(r"^\d+\s*[\.\)]\s*", "", cleaned)
        cleaned = re.sub(r"^[a-z]\s*[\.\)]\s+", "", cleaned, flags=re.IGNORECASE)
        cleaned = cleaned.strip(" -:+*•")
        return cleaned

    @staticmethod
    def _is_generic_heading_label(label: str) -> bool:
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return True
        normalized = re.sub(r"^[a-z]\s*[\.\)]\s+", "", normalized, flags=re.IGNORECASE)
        generic_prefixes = (
            "yeu cau ky thuat",
            "thong so ky thuat",
            "dac tinh ky thuat",
            "yeu cau ve ky thuat",
            "technical requirement",
            "technical requirements",
            "technical specification",
            "specification",
        )
        return normalized.startswith(generic_prefixes)

    @staticmethod
    def _cache_key(block: DeviceSpecBlock) -> str:
        normalized = re.sub(r"\s+", " ", block.text).strip().lower()[:600]
        return f"{block.product_type}::{normalized}"

    @staticmethod
    def should_exclude_device_block(*, label: str, text: str, product_type: str) -> bool:
        normalized_label = TbmtDeviceMatcher._normalize_text(label)
        if not normalized_label:
            return False
        service_hits = {term for term in NON_DEVICE_SERVICE_TERMS if term in normalized_label}
        if not service_hits:
            return False
        strong_service_hits = {
            "nhan cong",
            "thuc hien lap dat",
            "khac phuc he thong",
            "cau hinh",
            "tich hop",
            "phan mem",
            "vat tu phu",
            "goi vat tu phu",
            "thi cong",
            "ban giao",
            "dao tao",
            "huong dan",
            "chuyen giao",
            "bao tri",
            "bao hanh",
        }
        if service_hits.intersection(strong_service_hits):
            return True
        has_hardware_signal_in_label = any(term in normalized_label for term in HARDWARE_SIGNAL_TERMS)
        if has_hardware_signal_in_label:
            return False
        return bool(NON_ITEM_LABEL_PATTERN.search(normalized_label))

    @staticmethod
    def is_non_meaningful_technical_spec_text(text: str | None) -> bool:
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        if not lines:
            return True

        meaningful_lines: list[str] = []
        for line in lines:
            cleaned = TbmtDeviceMatcher._sanitize_fallback_label(line)
            if not cleaned:
                continue
            if TbmtDeviceMatcher._is_generic_heading_label(cleaned):
                continue
            meaningful_lines.append(cleaned)

        if not meaningful_lines:
            return True

        if len(meaningful_lines) == 1 and TbmtDeviceMatcher.should_exclude_device_block(
            label=meaningful_lines[0],
            text="\n".join(lines),
            product_type=GENERIC_PRODUCT_TYPE,
        ):
            return True

        return False

    @staticmethod
    def _infer_product_type_from_label(label: str) -> str | None:
        normalized = TbmtDeviceMatcher._normalize_text(label)
        if not normalized:
            return None

        if any(token in normalized for token in MEASUREMENT_INSTRUMENT_LABEL_TERMS) and any(
            token in normalized for token in MEASUREMENT_INSTRUMENT_SUPPORT_TERMS
        ):
            return "Measurement instrument"
        if any(token in normalized for token in ACCESS_GATE_LABEL_TERMS):
            return GENERIC_PRODUCT_TYPE
        if any(token in normalized for token in COMPUTER_ACCESSORY_LABEL_TERMS):
            return "Computer accessory"
        if any(token in normalized for token in VIDEO_CONVERTER_LABEL_TERMS):
            return "Video converter"
        if any(token in normalized for token in MOUNTING_HARDWARE_LABEL_TERMS):
            return "Mounting hardware"
        if any(token in normalized for token in CAMERA_ACCESSORY_LABEL_TERMS) and (
            "camera" in normalized
            or any(
                token in normalized
                for token in (
                    "hop de",
                    "hop noi day",
                    "junction box",
                    "camera mount",
                    "phu kien camera",
                )
            )
        ):
            return "Camera accessory"
        if any(token in normalized for token in BIOMETRIC_TERMINAL_STRONG_TERMS):
            return "Biometric terminal"
        if any(token in normalized for token in BIOMETRIC_FACE_TERMS):
            if any(token in normalized for token in COMPUTER_PROCESSING_LABEL_TERMS):
                return "Computer"
            return "Biometric terminal"
        if any(
            token in normalized
            for token in (
                "biometric terminal",
                "terminal cham cong",
            )
        ):
            return "Biometric terminal"
        if any(token in normalized for token in STRONG_CONDUIT_LABEL_TERMS):
            return "Conduit"
        if any(token in normalized for token in PROTECTIVE_CABLE_LABEL_TERMS):
            return "Cable"
        if any(token in normalized for token in ("bang phan", "bang viet", "bang truot")):
            return GENERIC_PRODUCT_TYPE
        if re.search(r"\b(?:loa|am ly|amply|micro khong day|microphone)\b", normalized):
            return "Audio equipment"
        has_fiber_cable_signal = any(token in normalized for token in FIBER_CABLE_LABEL_TERMS)
        has_fiber_installation_signal = any(token in normalized for token in FIBER_INSTALLATION_TERMS)
        if any(token in normalized for token in FIBER_ENCLOSURE_LABEL_TERMS):
            if has_fiber_cable_signal or has_fiber_installation_signal:
                return "Cable"
            if any(token in normalized for token in FIBER_ENCLOSURE_STRONG_TERMS):
                return "Fiber enclosure"
            if "odf" in normalized:
                return "Cable"
            return "Fiber enclosure"
        if any(
            token in normalized
            for token in (
                "tu mang",
                "tu ky thuat",
                "tu rack",
                "rack 19",
                "network cabinet",
                "cabinet",
            )
        ):
            return "Network cabinet"
        if any(
            token in normalized
            for token in (
                "phan mem",
                "vms",
                "hrm",
                "dao tao",
                "tich hop",
                "khac phuc he thong",
            )
        ):
            return GENERIC_PRODUCT_TYPE
        if any(
            token in normalized
            for token in (
                "module quang",
                "sfp module",
                "sfp 1gb",
                "sfp 1g",
                "sfp 10g",
                "transceiver module",
                "mini gbic",
                "mini-gbic",
                "gbic",
                "module sfp",
            )
        ):
            return "Transceiver module"
        if any(
            token in normalized
            for token in (
                "thiet bi chuyen doi tin hieu quang",
                "bo chuyen doi tin hieu quang",
                "chuyen doi tin hieu quang",
                "conver quang",
                "converter quang",
                "bo chuyen doi quang",
                "bo chuyen doi quang dien",
                "chuyen doi quang dien",
                "bo converter quang",
                "media converter",
                "gigabit ethernet media converter",
                "quang dien gigabit ethernet",
            )
        ):
            return "Media converter"
        if any(token in normalized for token in ELECTRICAL_CABLE_LABEL_TERMS):
            return "Cable"
        if any(
            token in normalized
            for token in (
                "hdmi sang ip",
                "hdmi over ip",
                "bo chuyen doi hdmi",
                "bo chuyen doi vga",
                "vga sang hdmi",
                "video encoder",
                "video decoder",
            )
        ):
            return "Video converter"
        if any(token in normalized for token in ("dau ghi", "nvr", "dvr", "xvr", "recorder")):
            return "Video recorder"
        if any(
            token in normalized
            for token in (
                "may photocopy",
                "photocopy",
                "photocopier",
                "copier",
                "may copy",
            )
        ):
            return "Photocopier"
        if any(
            token in normalized
            for token in (
                "may in",
                "printer",
                "laser printer",
                "inkjet printer",
                "laserjet",
                "inkjet",
            )
        ):
            return "Printer"
        if any(
            token in normalized
            for token in (
                "may scan",
                "may quet",
                "document scanner",
                "flatbed scanner",
                "scanner",
            )
        ):
            return "Scanner"
        if any(token in normalized for token in ("o cung", "storage", "hdd", "ssd", "nas")):
            return "Storage device"
        if any(
            token in normalized
            for token in (
                "hat mang",
                "nhan mang",
                "dau mang",
                "cap mang",
                "day cap mang",
                "day hdmi",
                "cap hdmi",
                "keystone",
                "modular plug",
                "module plug",
                "odf",
                "day nhay quang",
                "cap quang",
            )
        ):
            return "Cable"
        if GENERIC_CABLE_LABEL_PATTERN.search(normalized):
            return "Cable"
        if any(
            token in normalized
            for token in ("switch", "chuyen mach", "poe", "sfp", "mach mang", "mang 24 cong ethernet")
        ):
            return "Network switch"
        if any(
            token in normalized
            for token in (
                "may tinh xach tay",
                "laptop",
                "notebook",
                "ultrabook",
                "macbook",
                "may vi tinh",
                "may tinh de ban",
                "may tinh giam sat",
                "bo may tinh",
                "desktop",
                "workstation",
                "mini pc",
                "all-in-one",
                "all in one",
                "thin client",
                "pc",
            )
        ):
            return "Computer"
        if any(token in normalized for token in ("server", "may chu")):
            return "Server"
        if any(token in normalized for token in ("man hinh", "monitor", "tivi", "tv")):
            return "Monitor"
        if "camera" in normalized or "dome" in normalized or re.search(r"\bthan(?:\s+tru)?\b", normalized):
            return "Camera"
        return None

    @staticmethod
    def _normalize_text(text: str) -> str:
        if not text:
            return ""
        normalized = unicodedata.normalize("NFD", text)
        without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D")
        return re.sub(r"\s+", " ", without_marks).strip().lower()

    @staticmethod
    def _is_page_number_line(text: str) -> bool:
        return bool(PAGE_NUMBER_LINE_PATTERN.match(text or ""))
