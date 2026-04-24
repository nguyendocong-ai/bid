from __future__ import annotations

import re
from typing import Callable, Sequence


_LEADING_ITEM_NUMBER_PATTERN = re.compile(r"^\s*\d{1,3}(?:\s*[\)\.\:\-]\s*|\s+)")
_KEYWORD_MODEL_TOKEN_PATTERN = re.compile(r"\b[a-z0-9]{2,}(?:[-_/][a-z0-9]{2,}){1,}\b", re.IGNORECASE)


def clean_vector_query_part(value: str | None) -> str:
    candidate = " ".join((value or "").split()).strip()
    if not candidate:
        return ""
    return _LEADING_ITEM_NUMBER_PATTERN.sub("", candidate).strip()


def build_vector_query_text(
    *,
    block_label: str | None,
    block_text: str | None,
    product_type: str | None,
    normalized_query_text: str | None = None,
    aliases: list[str] | None = None,
    normalize_text_fn: Callable[[str | None], str],
) -> str:
    raw_parts = [
        cleaned
        for cleaned in (
            clean_vector_query_part(block_label),
            clean_vector_query_part(block_text),
            clean_vector_query_part(normalized_query_text),
        )
        if cleaned
    ]
    output: list[str] = []
    seen_normalized: set[str] = set()
    seen_literals: set[str] = set()

    normalized_product_type = " ".join((product_type or "").split()).strip()
    if normalized_product_type:
        output.append(normalized_product_type)
        seen_normalized.add(normalize_text_fn(normalized_product_type))
        seen_literals.add(normalized_product_type.lower())

    for part in raw_parts:
        normalized_part = normalize_text_fn(part)
        if not normalized_part or normalized_part in seen_normalized:
            continue
        output.append(part)
        seen_normalized.add(normalized_part)
        seen_literals.add(part.lower())

    for part in raw_parts:
        ascii_part = normalize_text_fn(part)
        if not ascii_part:
            continue
        if part.strip().lower() == ascii_part:
            continue
        if ascii_part in seen_literals:
            continue
        output.append(ascii_part)
        seen_literals.add(ascii_part)

    for alias in aliases or []:
        normalized_alias = normalize_text_fn(alias)
        if not normalized_alias or normalized_alias in seen_normalized:
            continue
        output.append(alias)
        seen_normalized.add(normalized_alias)
        seen_literals.add(alias.lower())

    return "\n".join(output)


def build_vector_query_aliases(
    *,
    product_type: str | None,
    block_label: str | None,
    block_text: str | None,
    normalize_text_fn: Callable[[str | None], str],
    extract_max_display_inches_fn: Callable[[str], float | None],
    cable_block_prefers_connector_fn: Callable[[str], bool],
    cable_block_prefers_electrical_cable_fn: Callable[[str], bool],
    cable_block_prefers_networking_cable_fn: Callable[[str], bool],
    extract_cable_fiber_alias_groups_fn: Callable[[str], set[str]],
    extract_fiber_core_count_fn: Callable[[str], int | None],
    infer_target_type_from_block_context_fn: Callable[[str], str | None],
    cable_fiber_terms: Sequence[str],
) -> list[str]:
    normalized_type = normalize_text_fn(product_type)
    block_context = normalize_text_fn(" ".join(value for value in (block_label, block_text) if value))
    aliases: list[str] = []

    if normalized_type == "monitor":
        aliases.extend(("monitor display", "screen display"))
        requested_size = extract_max_display_inches_fn(block_context)
        if requested_size is not None:
            display_inches = int(round(requested_size))
            aliases.extend(
                (
                    f"{display_inches} inch monitor 4k",
                    f"{display_inches} inch commercial display",
                    f"{display_inches} inch digital signage",
                )
            )
    elif normalized_type == "server":
        aliases.extend(("server system", "rack tower server"))
    elif normalized_type == "computer":
        aliases.extend(
            (
                "desktop pc workstation",
                "mini pc thin client",
                "all in one pc",
                "business desktop computer",
            )
        )
    elif normalized_type == "measurement instrument":
        aliases.extend(
            (
                "speed radar module",
                "traffic speed radar",
                "vehicle speed detector radar",
                "measurement instrument sensor module",
            )
        )
    elif normalized_type == "computer accessory":
        aliases.extend(
            (
                "docking station",
                "usb-c dock",
                "thunderbolt dock",
                "port replicator",
                "usb hub ethernet hdmi displayport",
            )
        )
    elif normalized_type == "camera":
        aliases.extend(("surveillance camera", "ip camera"))
    elif normalized_type == "camera accessory":
        aliases.extend(
            (
                "camera accessory",
                "security camera accessory",
                "camera mount bracket",
                "junction box wall mount",
                "ceiling mount camera bracket",
            )
        )
    elif normalized_type == "network switch":
        aliases.extend(("network switch", "ethernet switch poe sfp"))
    elif normalized_type == "network cabinet":
        aliases.extend(("network cabinet", "rack cabinet enclosure", "wall mounted rack cabinet"))
    elif normalized_type == "video recorder":
        aliases.extend(("network video recorder", "digital video recorder", "nvr dvr xvr recorder"))
    elif normalized_type == "fiber enclosure":
        aliases.extend(("optical distribution frame", "fiber distribution frame", "fiber patch panel", "fiber enclosure"))
    elif normalized_type == "transceiver module":
        aliases.extend(("sfp transceiver module", "gigabit sfp module", "mini gbic transceiver"))
    elif normalized_type == "conduit":
        aliases.extend(("hdpe conduit", "corrugated conduit", "electrical conduit", "cable trunking"))
    elif normalized_type == "storage device":
        if any(token in block_context for token in ("ssd", "nvme", "m.2", "pcie")):
            aliases.extend(("solid state drive ssd", "nvme ssd", "m.2 storage drive"))
        else:
            aliases.extend(("hard drive hdd", "internal hard disk drive"))
            if any(token in block_context for token in ("camera", "allframe", "surveillance", "dvr", "nvr")):
                aliases.extend(("surveillance hard drive", "allframe surveillance drive"))
            if any(token in block_context for token in ("3.5inch", '3.5"', "3.5 inch")):
                aliases.append("3.5 inch hard drive")
            if "sata" in block_context:
                aliases.append("serial ata hard drive")
    elif normalized_type == "media converter":
        aliases.extend(("media converter", "fiber ethernet media converter", "gigabit ethernet media converter"))
    elif normalized_type == "video converter":
        aliases.extend(("video converter", "hdmi displayport adapter converter"))
    elif normalized_type == "cable":
        aliases.append("cable")
        if cable_block_prefers_connector_fn(block_context):
            aliases.extend(
                (
                    "rj45 connector",
                    "rj45 keystone jack",
                    "rj45 modular plug 8p8c",
                    "cat6 connector amp",
                )
            )
        elif cable_block_prefers_electrical_cable_fn(block_context):
            aliases.extend(("electrical cable", "power cable", "pvc insulated copper wire"))
        elif cable_block_prefers_networking_cable_fn(block_context):
            aliases.extend(("networking cable", "ethernet cable", "lan cable cat5e cat6 utp"))
        if not cable_block_prefers_connector_fn(block_context) and any(token in block_context for token in cable_fiber_terms):
            aliases.extend(("fiber optic cable", "optical fiber cable"))
        alias_groups = extract_cable_fiber_alias_groups_fn(block_context)
        if "single_mode" in alias_groups:
            aliases.append("single mode os2")
        if "multimode" in alias_groups:
            aliases.append("multimode om3 om4")
        fiber_core_count = extract_fiber_core_count_fn(block_context)
        if fiber_core_count is not None:
            aliases.append(f"{fiber_core_count} core {fiber_core_count} fiber")

    inferred_type = infer_target_type_from_block_context_fn(block_context)
    inferred_type_normalized = normalize_text_fn(inferred_type)
    if (
        inferred_type
        and inferred_type_normalized
        and inferred_type_normalized != normalized_type
        and not (normalized_type == "computer" and inferred_type_normalized == "computer accessory")
    ):
        aliases.append(inferred_type)
    return aliases


def extract_keyword_search_terms(
    *,
    block_label: str | None,
    block_text: str | None,
) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()

    raw_label = clean_vector_query_part(block_label)
    raw_text = clean_vector_query_part(block_text)
    raw_combined = " ".join(part for part in (raw_label, raw_text) if part)
    for match in _KEYWORD_MODEL_TOKEN_PATTERN.findall(raw_combined):
        candidate = str(match or "").strip()
        lowered = candidate.lower()
        if len(candidate) < 6 or lowered in seen:
            continue
        terms.append(candidate)
        seen.add(lowered)

    for part in (raw_label, raw_text):
        candidate = " ".join((part or "").split()).strip()
        if not candidate:
            continue
        lowered = candidate.lower()
        if lowered in seen:
            continue
        if len(candidate) <= 120:
            terms.append(candidate)
            seen.add(lowered)

    return terms[:5]


def block_has_sparse_specs(
    *,
    block_label: str | None,
    block_text: str | None,
    normalize_text_fn: Callable[[str | None], str],
) -> bool:
    cleaned_label = clean_vector_query_part(block_label)
    normalized_label = normalize_text_fn(cleaned_label)
    lines = [line.strip() for line in str(block_text or "").splitlines() if line.strip()]
    if not lines:
        return bool(cleaned_label)

    non_label_lines = [
        line for line in lines if normalize_text_fn(clean_vector_query_part(line)) != normalized_label
    ]
    if not non_label_lines:
        return True

    detailed_lines = [
        line for line in non_label_lines if ":" in line or line.lstrip().startswith(("-", "+", "*")) or len(line) > 80
    ]
    if not detailed_lines:
        return True
    return sum(len(line) for line in detailed_lines) < 40
