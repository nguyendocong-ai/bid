from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree


HS_PREFIX_TO_PRODUCT_TYPE: tuple[tuple[str, str], ...] = (
    ("852580", "Camera"),
    ("8525", "Camera"),
    ("851762", "Network switch"),
    ("851769", "Network switch"),
    ("8517", "Network switch"),
    ("847150", "Server"),
    ("847141", "Server"),
    ("847149", "Server"),
    ("8471", "Server"),
    ("8528", "Monitor"),
    ("847170", "Storage device"),
    ("8523", "Storage device"),
    ("8544", "Cable"),
    ("854470", "Cable"),
    ("8536", "Cable"),
    ("940320", "Network cabinet"),
    ("9403", "Network cabinet"),
    ("854370", "Video converter"),
    ("854231", "Semiconductor component"),
    ("854232", "Semiconductor component"),
    ("854233", "Semiconductor component"),
    ("854239", "Semiconductor component"),
    ("854149", "Semiconductor component"),
    ("8541", "Semiconductor component"),
    ("850760", "Battery"),
    ("850780", "Battery"),
    ("850790", "Battery"),
    ("8507", "Battery"),
    ("852411", "Display module"),
    ("852412", "Display module"),
    ("852491", "Display module"),
    ("852492", "Display module"),
    ("852499", "Display module"),
    ("853400", "PCB & electronic board"),
    ("847790", "Industrial machinery component"),
    ("847982", "Industrial machinery component"),
    ("847989", "Industrial machinery component"),
    ("847990", "Industrial machinery component"),
    ("392690", "Plastic component"),
    ("732690", "Metal component"),
    ("903149", "Measurement instrument"),
    ("9018", "Medical device"),
    ("9022", "Medical device"),
    ("940290", "Medical device"),
    ("8537", "Electrical equipment"),
    ("8504", "Electrical equipment"),
)

KEYWORD_TO_PRODUCT_TYPE: tuple[tuple[tuple[str, ...], str], ...] = (
    (("camera", "cctv", "surveillance"), "Camera"),
    (("switch", "ethernet", "router", "network"), "Network switch"),
    (("server", "rack server"), "Server"),
    (("monitor", "display", "lcd"), "Monitor"),
    (("hard drive", "ssd", "storage", "nas"), "Storage device"),
    (("cable", "fiber", "fibre", "cat6", "cat5"), "Cable"),
    (("rack", "cabinet", "enclosure"), "Network cabinet"),
    (("converter", "decoder", "encoder", "transceiver"), "Video converter"),
    (("integrated circuit", "chip", "microcontroller", "mcu", "soc", "semiconductor"), "Semiconductor component"),
    (("lithium battery", "li-ion", "li ion", "accumulator", "battery pack"), "Battery"),
    (("lcd module", "oled", "tft", "display module"), "Display module"),
    (("pcb", "printed circuit board", "circuit board"), "PCB & electronic board"),
    (("machinery parts", "machine part", "industrial machine"), "Industrial machinery component"),
    (("metal part", "steel part"), "Metal component"),
    (("plastic part", "polymer part"), "Plastic component"),
    (("measurement instrument", "measuring instrument", "sensor module"), "Measurement instrument"),
    (("medical", "x ray", "x-ray", "patient monitor", "ultrasound", "ct scanner"), "Medical device"),
    (("voltage", "power supply", "ups", "transformer", "electrical panel"), "Electrical equipment"),
)

SPEC_TEMPLATE_BY_PRODUCT_TYPE: dict[str, str] = {
    "Camera": (
        "IP camera; min 4MP; H.265/H.264; PoE (802.3af/at); ONVIF; "
        "WDR, low-light performance, IP66/IK10."
    ),
    "Network switch": (
        "Managed L2/L3 switch; 1G/10G uplink; PoE budget; VLAN, QoS, STP, LACP; "
        "SNMP/CLI management."
    ),
    "Server": (
        "Rack server; multi-core CPU; ECC RAM; RAID support; redundant PSU; "
        "remote management (iDRAC/iLO)."
    ),
    "Monitor": (
        "Panel size and resolution (FHD/2K/4K); brightness; contrast ratio; "
        "HDMI/DP ports; VESA mount."
    ),
    "Storage device": (
        "Capacity; RAID level; read/write throughput; interface (SATA/SAS/NVMe); "
        "endurance and data protection."
    ),
    "Cable": (
        "Cable category/spec (Cat6/Cat6A/Fiber OM3/OM4); length; shielding; "
        "fire rating and connector type."
    ),
    "Network cabinet": (
        "Rack unit (U); dimensions; load capacity; ventilation; cable management; "
        "PDU compatibility."
    ),
    "Video converter": (
        "Signal in/out format; max resolution and frame rate; latency; "
        "protocol support and power requirements."
    ),
    "Semiconductor component": (
        "Semiconductor/IC component; package type; logic/power rating; operating voltage range; "
        "thermal limits and reliability grade."
    ),
    "Battery": (
        "Battery chemistry and capacity; nominal voltage; cycle life; "
        "charge/discharge safety and protection requirements."
    ),
    "Display module": (
        "Display type (LCD/OLED/TFT); size and resolution; interface standard; "
        "brightness/contrast and operating temperature range."
    ),
    "PCB & electronic board": (
        "PCB layer/material and copper thickness; board dimensions/tolerance; "
        "signal integrity and environmental reliability requirements."
    ),
    "Industrial machinery component": (
        "Mechanical/electromechanical component specification; material grade; "
        "dimensional tolerance and operating duty requirements."
    ),
    "Metal component": (
        "Metal component grade/composition; dimensions and tolerance; "
        "surface treatment and corrosion resistance requirements."
    ),
    "Plastic component": (
        "Polymer material grade; mechanical/thermal properties; "
        "dimension tolerance and chemical resistance requirements."
    ),
    "Measurement instrument": (
        "Measurement range and accuracy; calibration and repeatability; "
        "interface/output protocol and environmental tolerance requirements."
    ),
    "Chemical material": (
        "Material purity and composition; hazardous handling class; "
        "storage, transport, and safety compliance requirements."
    ),
    "Generic industrial material": (
        "Define exact technical requirements by HS6 description, material grade, "
        "and applicable standards before procurement."
    ),
    "Medical device": (
        "Medical-grade compliance; clinical measurement accuracy; "
        "safety standard support and calibration/maintenance requirements."
    ),
    "Electrical equipment": (
        "Rated voltage/current; protection standard; efficiency class; "
        "thermal limits and safety certification requirements."
    ),
}

NUMERIC_PATTERN = re.compile(r"\d{4,12}")
NON_ALNUM_PATTERN = re.compile(r"[^a-z0-9]+")
GENERIC_PRODUCT_TYPE_VALUES = {"", "hardware equipment"}
HS2_TO_FALLBACK_PRODUCT_TYPE: dict[str, str] = {
    "84": "Industrial machinery component",
    "85": "Electrical equipment",
    "90": "Measurement instrument",
    "94": "Network cabinet",
    "73": "Metal component",
    "72": "Metal component",
    "39": "Plastic component",
    "87": "Industrial machinery component",
    "40": "Plastic component",
    "38": "Chemical material",
    "29": "Chemical material",
    "28": "Chemical material",
}

HS6_DESCRIPTION_HINTS: dict[str, str] = {
    "847130": "Portable automatic data processing machines (laptops/notebooks)",
    "847141": "Automatic data processing machines with processing units and I/O units",
    "847149": "Automatic data processing system units",
    "847150": "Processing units for automatic data processing machines",
    "847160": "Input or output units for automatic data processing machines",
    "847170": "Storage units for automatic data processing machines",
    "850440": "Static converters (including power supplies and UPS modules)",
    "850490": "Parts of electrical transformers, static converters and inductors",
    "850760": "Lithium-ion accumulators",
    "851713": "Smartphones and related cellular handsets",
    "851762": "Machines for reception, conversion and transmission/regeneration of data",
    "851769": "Other communication apparatus for wired or wireless networks",
    "851771": "Antennae and antenna reflectors; parts suitable for communication apparatus",
    "852411": "Flat panel display modules using liquid crystal devices",
    "852412": "Flat panel display modules using OLED technology",
    "852491": "Flat panel display modules with touch capability",
    "852492": "Other flat panel display modules",
    "852580": "Television cameras, digital cameras and video camera recorders",
    "852852": "Monitors capable of directly connecting to ADP systems",
    "852859": "Other monitors not incorporating television reception apparatus",
    "853400": "Printed circuits",
    "853669": "Plugs and sockets for a voltage not exceeding 1,000 V",
    "853690": "Electrical apparatus for switching/protecting or making connections",
    "853710": "Boards, panels and consoles for electric control/distribution",
    "854110": "Diodes (excluding photosensitive or light-emitting diodes)",
    "854129": "Other transistors",
    "854141": "Photosensitive semiconductor devices, including photovoltaic cells",
    "854142": "Photovoltaic cells assembled in modules or made up into panels",
    "854149": "Other photosensitive semiconductor devices",
    "854159": "Other semiconductor devices",
    "854160": "Mounted piezo-electric crystals",
    "854231": "Electronic integrated circuits: processors and controllers",
    "854232": "Electronic integrated circuits: memories",
    "854233": "Electronic integrated circuits: amplifiers",
    "854239": "Electronic integrated circuits: other",
    "854370": "Electrical machines and apparatus having individual functions",
    "854411": "Insulated winding wire of copper",
    "854420": "Co-axial cable and other co-axial electric conductors",
    "854442": "Insulated electric conductors fitted with connectors",
    "854449": "Insulated electric conductors not fitted with connectors",
    "854470": "Optical fibre cables",
}

HS4_DESCRIPTION_HINTS: dict[str, str] = {
    "8471": "Automatic data processing machines and units thereof",
    "8504": "Electrical transformers, static converters and inductors",
    "8507": "Electric accumulators, including separators",
    "8517": "Telephone/network communication apparatus and parts",
    "8525": "Transmission apparatus, television cameras and digital cameras",
    "8528": "Monitors and projectors",
    "8534": "Printed circuits",
    "8536": "Electrical apparatus for switching/protecting circuits",
    "8537": "Boards, panels and consoles for electric control/distribution",
    "8541": "Diodes, transistors and similar semiconductor devices",
    "8542": "Electronic integrated circuits",
    "8544": "Insulated wire, cable and optical fibre cable",
}

HS2_DESCRIPTION_HINTS: dict[str, str] = {
    "28": "Inorganic chemicals; inorganic or organic compounds of precious/rare elements",
    "29": "Organic chemicals",
    "30": "Pharmaceutical products",
    "38": "Miscellaneous chemical products",
    "39": "Plastics and articles thereof",
    "40": "Rubber and articles thereof",
    "72": "Iron and steel",
    "73": "Articles of iron or steel",
    "74": "Copper and articles thereof",
    "76": "Aluminium and articles thereof",
    "82": "Tools, implements and cutlery of base metal",
    "84": "Nuclear reactors, boilers, machinery and mechanical appliances",
    "85": "Electrical machinery and equipment and parts thereof",
    "87": "Vehicles and parts/accessories thereof",
    "90": "Optical, photographic, measuring and medical instruments",
    "94": "Furniture; bedding and lighting fittings",
}


@dataclass
class _ProductAggregation:
    rows: int = 0
    trade_value_usd: float = 0.0
    quantity_total: float = 0.0
    net_weight_kg_total: float = 0.0
    latest_year: int | None = None
    hs_code_counter: Counter[str] = field(default_factory=Counter)
    hs_description_by_code: dict[str, str] = field(default_factory=dict)


@dataclass
class _Hs6Aggregation:
    product_type: str
    hs6_code: str
    rows: int = 0
    trade_value_usd: float = 0.0
    quantity_total: float = 0.0
    net_weight_kg_total: float = 0.0
    latest_year: int | None = None
    description_counter: Counter[str] = field(default_factory=Counter)
    hs_description: str = ""


@dataclass(frozen=True)
class XnkSpecHintProfile:
    product_type: str
    technical_spec_text: str
    hs6_code: str | None = None
    classification_mode: str | None = None


def build_xnk_spec_hints(
    *,
    input_path: str,
    output_path: str | None = None,
    top_k: int = 20,
    hs6_top_k: int = 5000,
) -> dict:
    source = Path(input_path)
    if not source.exists():
        raise FileNotFoundError(f"XNK source not found: {source}")

    raw_text = source.read_text(encoding="utf-8", errors="replace")
    source_format, rows, warnings = _load_rows(raw_text)

    aggregations: dict[str, _ProductAggregation] = {}
    hs6_aggregations: dict[tuple[str, str], _Hs6Aggregation] = {}
    hs6_fallback_aggregations: dict[str, _Hs6Aggregation] = {}
    classified_rows = 0
    for row in rows:
        hs_code = _normalize_hs_code(
            _pick(
                row,
                (
                    "cmdCode",
                    "commodityCode",
                    "hsCode",
                    "hs_code",
                    "productCode",
                    "code",
                    "cmd_code",
                ),
            )
        )
        description = _normalize_text(
            _pick(
                row,
                (
                    "cmdDesc",
                    "commodityDesc",
                    "description",
                    "desc",
                    "productDesc",
                    "commodity",
                    "indicator",
                    "customsDesc",
                    "cmdDescE",
                ),
            )
        )
        hs6_code = _normalize_hs6_code(hs_code)
        hs_description = _infer_hs_description(
            hs_code=hs6_code or hs_code,
            source_description=description,
        )
        trade_value = _as_float(
            _pick(
                row,
                (
                    "primaryValue",
                    "tradeValue",
                    "TradeValue",
                    "cifValue",
                    "CIFValue",
                    "fobValue",
                    "FOBValue",
                    "value",
                ),
            )
        )
        quantity_total = _as_float(_pick(row, ("qty", "quantity", "Qty")))
        net_weight_total = _as_float(_pick(row, ("netWgt", "netWeight", "NetWeight")))
        year = _as_year(_pick(row, ("period", "refYear", "year", "date")))
        product_type = _infer_product_type(hs_code=hs_code, description=description)
        if not product_type:
            if hs6_code:
                fallback_product_type = _infer_fallback_product_type_from_hs6(hs6_code)
                hs6_bucket = hs6_fallback_aggregations.setdefault(
                    hs6_code,
                    _Hs6Aggregation(product_type=fallback_product_type, hs6_code=hs6_code),
                )
                hs6_bucket.rows += 1
                hs6_bucket.trade_value_usd += trade_value
                hs6_bucket.quantity_total += quantity_total
                hs6_bucket.net_weight_kg_total += net_weight_total
                if year is not None and (hs6_bucket.latest_year is None or year > hs6_bucket.latest_year):
                    hs6_bucket.latest_year = year
                if description:
                    hs6_bucket.description_counter[description] += 1
                if hs_description and (
                    not hs6_bucket.hs_description or len(hs_description) > len(hs6_bucket.hs_description)
                ):
                    hs6_bucket.hs_description = hs_description
            continue

        classified_rows += 1
        bucket = aggregations.setdefault(product_type, _ProductAggregation())
        bucket.rows += 1
        bucket.trade_value_usd += trade_value
        bucket.quantity_total += quantity_total
        bucket.net_weight_kg_total += net_weight_total
        if year is not None and (bucket.latest_year is None or year > bucket.latest_year):
            bucket.latest_year = year
        if hs_code:
            bucket.hs_code_counter[hs_code] += 1
            if hs_description and hs_code not in bucket.hs_description_by_code:
                bucket.hs_description_by_code[hs_code] = hs_description
        if hs6_code:
            hs6_bucket = hs6_aggregations.setdefault(
                (product_type, hs6_code),
                _Hs6Aggregation(product_type=product_type, hs6_code=hs6_code),
            )
            hs6_bucket.rows += 1
            hs6_bucket.trade_value_usd += trade_value
            hs6_bucket.quantity_total += quantity_total
            hs6_bucket.net_weight_kg_total += net_weight_total
            if year is not None and (hs6_bucket.latest_year is None or year > hs6_bucket.latest_year):
                hs6_bucket.latest_year = year
            if description:
                hs6_bucket.description_counter[description] += 1
            if hs_description and (
                not hs6_bucket.hs_description or len(hs_description) > len(hs6_bucket.hs_description)
            ):
                hs6_bucket.hs_description = hs_description

    hints = _build_hint_payload(aggregations, top_k=max(1, int(top_k)))
    hs6_limit = max(1, int(hs6_top_k))
    hs6_hints = _build_hs6_hint_payload(
        hs6_aggregations,
        top_k=hs6_limit,
        classification_mode="classified",
    )
    if len(hs6_hints) < hs6_limit:
        hs6_hints.extend(
            _build_hs6_hint_payload(
                hs6_fallback_aggregations,
                top_k=hs6_limit - len(hs6_hints),
                classification_mode="fallback_unclassified_hs6",
            )
        )
    if rows and not classified_rows:
        warnings.append("No HS-level rows could be classified into supported hardware product types.")
    if source_format == "xml" and not classified_rows:
        warnings.append(
            "XML source appears to be macro-level data (e.g. World Bank indicator); no HS-level technical spec hints generated."
        )

    result = {
        "input_path": str(source),
        "source_format": source_format,
        "rows_detected": len(rows),
        "rows_classified": classified_rows,
        "total_hints": len(hints),
        "hints": hints,
        "total_hs6_hints": len(hs6_hints),
        "hs6_hints": hs6_hints,
        "warnings": warnings,
    }

    if output_path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=True, indent=2), encoding="utf-8")
        result["output_path"] = str(target)

    return result


def load_xnk_spec_hints(path: str) -> dict[str, str]:
    profiles = load_xnk_spec_hint_profiles(path)
    output: dict[str, str] = {}
    for profile in profiles:
        if profile.hs6_code:
            continue
        existing = output.get(profile.product_type)
        if existing is None or len(profile.technical_spec_text) > len(existing):
            output[profile.product_type] = profile.technical_spec_text
    return output


def load_xnk_spec_hint_profiles(path: str) -> list[XnkSpecHintProfile]:
    source = Path(path)
    if not source.exists():
        return []
    try:
        payload = json.loads(source.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return []

    rows: list[dict] = []
    hs6_rows: list[dict] = []
    if isinstance(payload, dict):
        hints = payload.get("hints")
        if isinstance(hints, list):
            rows = [item for item in hints if isinstance(item, dict)]
        hs6_hints = payload.get("hs6_hints")
        if isinstance(hs6_hints, list):
            hs6_rows = [item for item in hs6_hints if isinstance(item, dict)]
    elif isinstance(payload, list):
        rows = [item for item in payload if isinstance(item, dict)]

    deduped: dict[tuple[str, ...], XnkSpecHintProfile] = {}
    for item in rows:
        product_type = _normalize_text(item.get("product_type"))
        technical_spec_text = _normalize_text(
            item.get("technical_spec_text") or item.get("technical_spec") or item.get("spec")
        )
        if not product_type or not technical_spec_text:
            continue
        key = ("product_type", product_type.lower())
        profile = XnkSpecHintProfile(
            product_type=product_type,
            technical_spec_text=technical_spec_text,
            hs6_code=None,
            classification_mode=None,
        )
        existing = deduped.get(key)
        if existing is None or len(profile.technical_spec_text) > len(existing.technical_spec_text):
            deduped[key] = profile

    for item in hs6_rows:
        hs6_code = _normalize_hs6_code(_normalize_hs_code(item.get("hs6_code")))
        product_type = _normalize_text(item.get("product_type"))
        if not product_type and hs6_code:
            product_type = _infer_fallback_product_type_from_hs6(hs6_code)
        technical_spec_text = _normalize_text(
            item.get("technical_spec_text") or item.get("technical_spec") or item.get("spec")
        )
        classification_mode = _normalize_text(item.get("classification_mode")) or None
        if not product_type or not technical_spec_text or not hs6_code:
            continue
        key = ("hs6", hs6_code, product_type.lower())
        profile = XnkSpecHintProfile(
            product_type=product_type,
            technical_spec_text=technical_spec_text,
            hs6_code=hs6_code,
            classification_mode=classification_mode,
        )
        existing = deduped.get(key)
        if existing is None or len(profile.technical_spec_text) > len(existing.technical_spec_text):
            deduped[key] = profile

    output = list(deduped.values())
    output.sort(key=lambda item: (0 if item.hs6_code is None else 1, item.product_type.lower(), item.hs6_code or ""))
    return output


def select_xnk_spec_hint(
    *,
    hints_by_product_type: dict[str, str],
    preferred_product_type: str | None = None,
    context_text: str | None = None,
) -> tuple[str | None, str | None]:
    if not hints_by_product_type:
        return (None, None)

    indexed = {_normalize_text(key).lower(): (key, value) for key, value in hints_by_product_type.items() if key and value}
    if not indexed:
        return (None, None)

    preferred = _normalize_text(preferred_product_type)
    if preferred and preferred.lower() in indexed and preferred.lower() not in GENERIC_PRODUCT_TYPE_VALUES:
        return indexed[preferred.lower()]

    inferred = _infer_product_type(hs_code="", description=_normalize_text(context_text))
    if inferred and inferred.lower() in indexed:
        return indexed[inferred.lower()]

    if len(indexed) == 1:
        return next(iter(indexed.values()))
    return (None, None)


def _build_hint_payload(aggregations: dict[str, _ProductAggregation], *, top_k: int) -> list[dict]:
    ranked = sorted(
        aggregations.items(),
        key=lambda item: (item[1].trade_value_usd, item[1].rows),
        reverse=True,
    )
    output: list[dict] = []
    for product_type, aggregate in ranked[:top_k]:
        top_codes = [code for code, _ in aggregate.hs_code_counter.most_common(3)]
        top_hs_evidence: list[dict[str, str]] = []
        for code in top_codes:
            hs_description = aggregate.hs_description_by_code.get(code) or _infer_hs_description(
                hs_code=code,
                source_description="",
            )
            top_hs_evidence.append({"hs_code": code, "hs_description": hs_description})
        technical_spec_text = SPEC_TEMPLATE_BY_PRODUCT_TYPE.get(
            product_type,
            "Use HS code cluster and product datasheet lookup to refine exact technical requirements.",
        )
        if top_hs_evidence:
            parts = [
                f"{item['hs_code']} ({item['hs_description']})" if item["hs_description"] else item["hs_code"]
                for item in top_hs_evidence
            ]
            technical_spec_text = f"HS evidence: {', '.join(parts)}. {technical_spec_text}"
        output.append(
            {
                "product_type": product_type,
                "technical_spec_text": technical_spec_text,
                "evidence": {
                    "rows": aggregate.rows,
                    "latest_year": aggregate.latest_year,
                    "trade_value_usd": round(aggregate.trade_value_usd, 2),
                    "quantity_total": round(aggregate.quantity_total, 2),
                    "net_weight_kg_total": round(aggregate.net_weight_kg_total, 2),
                    "top_hs_codes": top_codes,
                    "top_hs_evidence": top_hs_evidence,
                },
            }
        )
    return output


def _build_hs6_hint_payload(
    aggregations: dict[tuple[str, str], _Hs6Aggregation] | dict[str, _Hs6Aggregation],
    *,
    top_k: int,
    classification_mode: str,
) -> list[dict]:
    ranked = sorted(
        aggregations.values(),
        key=lambda item: (item.trade_value_usd, item.rows),
        reverse=True,
    )
    output: list[dict] = []
    for aggregate in ranked[:top_k]:
        hs_description = aggregate.hs_description or _infer_hs_description(
            hs_code=aggregate.hs6_code,
            source_description="",
        )
        technical_spec_text = SPEC_TEMPLATE_BY_PRODUCT_TYPE.get(
            aggregate.product_type,
            "Use HS code cluster and product datasheet lookup to refine exact technical requirements.",
        )
        prefix = f"HS6 evidence: {aggregate.hs6_code}"
        if hs_description:
            prefix = f"{prefix} ({hs_description})"
        technical_spec_text = f"{prefix}. {technical_spec_text}"
        output.append(
            {
                "hs6_code": aggregate.hs6_code,
                "product_type": aggregate.product_type,
                "classification_mode": classification_mode,
                "technical_spec_text": technical_spec_text,
                "evidence": {
                    "rows": aggregate.rows,
                    "latest_year": aggregate.latest_year,
                    "trade_value_usd": round(aggregate.trade_value_usd, 2),
                    "quantity_total": round(aggregate.quantity_total, 2),
                    "net_weight_kg_total": round(aggregate.net_weight_kg_total, 2),
                    "hs_description": hs_description,
                    "description_samples": [desc for desc, _ in aggregate.description_counter.most_common(2)],
                },
            }
        )
    return output


def _load_rows(raw_text: str) -> tuple[str, list[dict], list[str]]:
    warnings: list[str] = []
    stripped = (raw_text or "").lstrip()
    if not stripped:
        return ("unknown", [], ["Input file is empty."])

    if stripped[0] in {"{", "["}:
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            return ("json", [], [f"Invalid JSON source: {exc}"])
        if (
            isinstance(payload, dict)
            and "statusCode" in payload
            and "message" in payload
            and not any(isinstance(payload.get(key), list) for key in ("dataset", "data", "results", "items"))
        ):
            warnings.append(f"Upstream source error: statusCode={payload.get('statusCode')} message={payload.get('message')}")
            return ("json", [], warnings)
        return ("json", _extract_rows_from_json(payload), warnings)

    try:
        root = ElementTree.fromstring(raw_text)
    except ElementTree.ParseError as exc:
        return ("unknown", [], [f"Unsupported source format: {exc}"])
    rows = _extract_rows_from_xml(root)
    if "worldbank.org" in stripped.lower():
        warnings.append("Detected World Bank XML format.")
    return ("xml", rows, warnings)


def _extract_rows_from_json(payload) -> list[dict]:
    if isinstance(payload, dict):
        for key in ("dataset", "data", "results", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [payload]

    if isinstance(payload, list):
        if len(payload) >= 2 and isinstance(payload[1], list):
            return [item for item in payload[1] if isinstance(item, dict)]
        return [item for item in payload if isinstance(item, dict)]

    return []


def _extract_rows_from_xml(root: ElementTree.Element) -> list[dict]:
    rows: list[dict] = []
    for node in root.iter():
        if _local_name(node.tag) != "data":
            continue
        values: dict[str, str] = {}
        for child in list(node):
            key = _local_name(child.tag)
            text = _normalize_text(child.text)
            if text:
                values[key] = text
        if values:
            rows.append(values)
    return rows


def _local_name(tag: str) -> str:
    if "}" not in tag:
        return tag
    return tag.split("}", 1)[1]


def _pick(row: dict, keys: tuple[str, ...]):
    for key in keys:
        if key in row and row[key] not in (None, ""):
            return row[key]
    return None


def _normalize_hs_code(value) -> str:
    if value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    if not text:
        return ""
    matched = NUMERIC_PATTERN.search(text)
    if matched is None:
        return ""
    return matched.group(0)


def _normalize_hs6_code(value: str) -> str:
    normalized = (value or "").strip()
    if len(normalized) < 6:
        return ""
    return normalized[:6]


def _infer_hs_description(*, hs_code: str, source_description: str) -> str:
    normalized_description = _normalize_text(source_description)
    if normalized_description:
        return normalized_description

    normalized_hs6 = _normalize_hs6_code(hs_code)
    if normalized_hs6:
        mapped_hs6_description = HS6_DESCRIPTION_HINTS.get(normalized_hs6)
        if mapped_hs6_description:
            return mapped_hs6_description
        mapped_hs4_description = HS4_DESCRIPTION_HINTS.get(normalized_hs6[:4])
        if mapped_hs4_description:
            return mapped_hs4_description
        mapped_hs2_description = HS2_DESCRIPTION_HINTS.get(normalized_hs6[:2])
        if mapped_hs2_description:
            return mapped_hs2_description
        return f"HS chapter {normalized_hs6[:2]} commodity group"

    normalized_hs = _normalize_hs_code(hs_code)
    if len(normalized_hs) >= 2:
        mapped_hs2_description = HS2_DESCRIPTION_HINTS.get(normalized_hs[:2])
        if mapped_hs2_description:
            return mapped_hs2_description
    return ""


def _infer_fallback_product_type_from_hs6(hs6_code: str) -> str:
    hs2_code = (hs6_code or "")[:2]
    return HS2_TO_FALLBACK_PRODUCT_TYPE.get(hs2_code, "Generic industrial material")


def _normalize_text(value) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split()).strip()


def _as_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def _as_year(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1900 <= value <= 2200 else None
    text = str(value).strip()
    if not text:
        return None
    matched = re.search(r"\b(19|20)\d{2}\b", text)
    if matched is None:
        return None
    return int(matched.group(0))


def _infer_product_type(*, hs_code: str, description: str) -> str | None:
    normalized_hs_code = hs_code.strip()
    for prefix, product_type in HS_PREFIX_TO_PRODUCT_TYPE:
        if normalized_hs_code.startswith(prefix):
            return product_type

    normalized_desc = NON_ALNUM_PATTERN.sub(" ", description.lower()).strip()
    if not normalized_desc:
        return None
    if normalized_hs_code:
        hs2_code = normalized_hs_code[:2]
        keyword_whitelist_hs2 = {"28", "29", "38", "39", "40", "72", "73", "84", "85", "90", "94"}
        if hs2_code and hs2_code not in keyword_whitelist_hs2:
            return None
    for keyword_group, product_type in KEYWORD_TO_PRODUCT_TYPE:
        if any(keyword in normalized_desc for keyword in keyword_group):
            return product_type
    return None
