from __future__ import annotations

import re
from typing import Callable


CABLE_CONNECTOR_TERMS = (
    "rj45",
    "keystone",
    "modular plug",
    "connector",
    "jack",
    "cat6 connector",
    "cat5e connector",
    "hat mang",
)

NETWORK_CABLE_REQUEST_TERMS = (
    "cat5",
    "cat5e",
    "cat6",
    "cat6a",
    "ethernet",
    "lan",
    "utp",
    "ftp",
    "stp",
    "patch cord",
    "patch cable",
    "day mang",
    "cap mang",
)

ELECTRICAL_CABLE_REQUEST_TERMS = (
    "cvv",
    "cxv",
    "cv",
    "electrical cable",
    "power cable",
    "day nguon",
    "cap nguon",
    "day dien",
    "cap dien",
    "copper wire",
    "pvc insulated",
    "cadivi",
    "installation wire",
)

CABLE_FIBER_TERMS = (
    "fiber",
    "fibre",
    "optic",
    "quang",
    "single mode",
    "singlemode",
    "multimode",
    "multi mode",
    "os2",
    "om3",
    "om4",
    "fo",
)

CABLE_FIBER_ALIAS_GROUPS = {
    "single_mode": ("single mode", "singlemode", "os1", "os2", "sm", "smf"),
    "multimode": ("multimode", "multi mode", "om1", "om2", "om3", "om4", "mm", "mmf"),
}

ACCESS_GATE_CONTEXT_TERMS = (
    "barie",
    "barrier gate",
    "boom gate",
    "cua tu dong",
    "cong tu dong",
    "gate barrier",
)

CAMERA_TERMS = (
    "camera",
    "ip camera",
    "cctv",
    "dome",
    "bullet",
    "turret",
    "ptz",
    "surveillance",
)

BIOMETRIC_TERMINAL_REQUEST_TERMS = (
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

COMPUTER_ACCESSORY_REQUEST_TERMS = (
    "dock",
    "docking station",
    "thunderbolt dock",
    "usb-c dock",
    "usb c dock",
    "port replicator",
    "hub",
    "adapter",
    "adaptor",
    "bo chia cong",
    "bo chuyen doi cong",
    "bo dock",
)

CAMERA_ACCESSORY_TERMS = (
    "junction box",
    "camera mount",
    "mount bracket",
    "wall mount",
    "ceiling mount",
    "hop de",
    "hop noi day",
    "phu kien camera",
    "bracket",
)

DISPLAY_INCH_PATTERN = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:-\s*)?(?:inch(?:es)?|in\b|\")", re.IGNORECASE)
DISPLAY_CM_INCH_PATTERN = re.compile(r"\b\d+(?:\.\d+)?\s*cm\s*\((\d+(?:\.\d+)?)\s*\"\)", re.IGNORECASE)


def extract_cable_fiber_alias_groups(
    text: str,
    *,
    normalize_text_fn: Callable[[str | None], str],
) -> set[str]:
    normalized = normalize_text_fn(text)
    groups: set[str] = set()
    for group, terms in CABLE_FIBER_ALIAS_GROUPS.items():
        if any(term in normalized for term in terms):
            groups.add(group)
    return groups


def extract_fiber_core_count(
    text: str,
    *,
    normalize_text_fn: Callable[[str | None], str],
) -> int | None:
    normalized = normalize_text_fn(text)
    patterns = (
        r"\b(\d{1,2})\s*fo\b",
        r"\b(\d{1,2})\s*fiber(?:s)?\b",
        r"\b(\d{1,2})\s*core(?:s)?\b",
        r"\b(\d{1,2})\s*loi\b",
        r"\b(\d{1,2})\s*soi\b",
    )
    for pattern in patterns:
        match = re.search(pattern, normalized)
        if not match:
            continue
        try:
            return int(match.group(1))
        except (TypeError, ValueError):
            continue
    return None


def extract_max_display_inches(
    text: str,
    *,
    normalize_text_fn: Callable[[str | None], str],
) -> float | None:
    normalized = normalize_text_fn(text)
    values: list[float] = []
    for match in DISPLAY_CM_INCH_PATTERN.finditer(normalized):
        try:
            values.append(float(match.group(1)))
        except (TypeError, ValueError):
            continue
    for match in DISPLAY_INCH_PATTERN.finditer(normalized):
        try:
            values.append(float(match.group(1)))
        except (TypeError, ValueError):
            continue
    if not values:
        return None
    return max(values)


def cable_block_prefers_connector(block_context: str) -> bool:
    if not block_context:
        return False
    return any(token in block_context for token in CABLE_CONNECTOR_TERMS)


def cable_block_prefers_networking_cable(block_context: str) -> bool:
    if not block_context:
        return False
    return any(token in block_context for token in NETWORK_CABLE_REQUEST_TERMS)


def cable_block_prefers_fiber_cable(block_context: str) -> bool:
    if not block_context:
        return False
    return any(token in block_context for token in CABLE_FIBER_TERMS)


def cable_block_prefers_electrical_cable(block_context: str) -> bool:
    if not block_context:
        return False
    return any(token in block_context for token in ELECTRICAL_CABLE_REQUEST_TERMS)


def computer_accessory_block_prefers_accessory(block_context: str) -> bool:
    if not block_context:
        return False
    return any(token in block_context for token in COMPUTER_ACCESSORY_REQUEST_TERMS)


def camera_block_prefers_accessory(block_context: str) -> bool:
    if not block_context:
        return False
    return any(token in block_context for token in CAMERA_ACCESSORY_TERMS)


def biometric_block_prefers_terminal(block_context: str) -> bool:
    if not block_context:
        return False
    if any(token in block_context for token in ACCESS_GATE_CONTEXT_TERMS):
        return False
    return any(token in block_context for token in BIOMETRIC_TERMINAL_REQUEST_TERMS)


def infer_target_type_from_block_context(block_context: str) -> str | None:
    if not block_context:
        return None
    if any(token in block_context for token in ACCESS_GATE_CONTEXT_TERMS):
        return None
    if any(token in block_context for token in ("ban toc do", "do toc do", "speed radar", "traffic radar")) and any(
        token in block_context
        for token in ("radar", "camera do toc do", "speed camera", "rad-ir", "lpr393", "den tro sang", "bo mach", "cam bien")
    ):
        return "Measurement instrument"
    if computer_accessory_block_prefers_accessory(block_context):
        return "Computer accessory"
    if camera_block_prefers_accessory(block_context) and (
        "camera" in block_context
        or any(
            token in block_context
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
    if any(token in block_context for token in ("man hinh", "monitor", "display", "tv")):
        return "Monitor"
    if any(token in block_context for token in ("may chu", "server", "rack 1u", "rack 2u", "rackmount")):
        return "Server"
    if any(token in block_context for token in ("may tinh", "desktop", "workstation", "pc", "computer")):
        return "Computer"
    if "windows" in block_context and any(
        token in block_context for token in ("cpu", "intel core", "ryzen", "mainboard", "ram")
    ):
        return "Computer"
    if any(token in block_context for token in ("luu tru", "o cung")) and any(
        token in block_context
        for token in ("hard drive", "hdd", "ssd", "3.5inch", "2.5inch", "rpm", "cache", "allframe", "sata", "sas")
    ):
        return "Storage device"
    if any(token in block_context for token in ("dau ghi", "nvr", "dvr", "xvr", "recorder")):
        return "Video recorder"
    if any(token in block_context for token in ("luu tru", "o cung")):
        return "Storage device"
    if biometric_block_prefers_terminal(block_context):
        return "Biometric terminal"
    if any(token in block_context for token in CAMERA_TERMS):
        return "Camera"
    if any(
        token in block_context
        for token in (
            "ong nhua gan xoan",
            "ong nhua xoan",
            "ong nhua hdpe",
            "ong hdpe",
            "ong bao ve day",
            "ong luon day",
            "ong luon mem",
            "ong nhua luon",
            "conduit",
            "trunking",
            "corrugated conduit",
            "corrugated pipe",
            "hdpe pipe",
        )
    ):
        return "Conduit"
    if any(
        token in block_context
        for token in (
            "odf",
            "be phoi quang",
            "tu be phoi quang",
            "hop phoi quang",
            "optical distribution frame",
            "fiber distribution frame",
            "fibre distribution frame",
        )
    ):
        return "Fiber enclosure"
    if any(
        token in block_context
        for token in ("tu rack", "tu mang", "tu ky thuat", "rack cabinet", "network cabinet", "wall mounted rack")
    ):
        return "Network cabinet"
    if any(
        token in block_context
        for token in (
            "module quang",
            "sfp module",
            "sfp 1gb",
            "sfp 1g",
            "sfp 10g",
            "transceiver module",
            "module sfp",
            "mini gbic",
            "mini-gbic",
            "gbic",
        )
    ):
        return "Transceiver module"
    if any(
        token in block_context
        for token in (
            "thiet bi chuyen doi tin hieu quang",
            "bo chuyen doi tin hieu quang",
            "chuyen doi tin hieu quang",
            "conver quang",
            "converter quang",
            "media converter",
            "gigabit ethernet media converter",
            "chuyen doi quang dien",
            "bo chuyen doi quang dien",
        )
    ):
        return "Media converter"
    if cable_block_prefers_electrical_cable(block_context):
        return "Cable"
    if any(token in block_context for token in ("wdm", "mdi/mdix", "auto-mdi/mdix", "auto mdi/mdix")) and any(
        token in block_context
        for token in (
            "rj45",
            "quang",
            "fiber",
            "fibre",
            "singlemode",
            "single mode",
            "mot soi quang",
            "soi quang",
        )
    ):
        return "Media converter"
    if any(token in block_context for token in ("switch", "chuyen mach", "poe", "sfp")):
        return "Network switch"
    if any(token in block_context for token in ("cap", "cable", "cat6", "cat5", "fiber", "quang")):
        return "Cable"
    return None
