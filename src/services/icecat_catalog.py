from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import http.client
import io
import json
import os
import re
import socket
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree


ICECAT_INDEX_URL_TEMPLATE = "https://data.icecat.biz/export/freexml/{language}/files.index.xml.gz"
ICECAT_DEFAULT_PRODUCT_BASE_URL_TEMPLATE = "https://data.icecat.biz/export/freexml/{language}/"
ICECAT_PRODUCT_CACHE_VERSION = 1
ICECAT_REMOTE_INDEX_MIN_CACHE_BYTES = 1024
ICECAT_PROGRESS_ENTRIES_CHECKPOINT = 10000
ICECAT_PROGRESS_ITEMS_CHECKPOINT = 5000

_PRODUCT_TYPE_KEYWORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        (
            "security camera accessory",
            "surveillance camera accessory",
            "camera accessory",
            "camera junction box",
            "junction box",
            "pendant bracket",
            "mount adapter",
            "housing & mount",
            "housing and mount",
        ),
        "Camera accessory",
    ),
    (
        (
            "face recognition",
            "facial recognition",
            "biometric terminal",
            "attendance terminal",
            "time attendance",
            "access control terminal",
            "fingerprint terminal",
            "fingerprint reader",
        ),
        "Biometric terminal",
    ),
    (("ip camera", "cctv", "surveillance", "camera", "webcam", "camcorder", "digital camera", "cyber-shot", "powershot"), "Camera"),
    (("network switch", "ethernet switch", "managed switch", "poe switch"), "Network switch"),
    (
        ("rack cabinet", "network cabinet", "server cabinet", "cabinet rack", "rack enclosure"),
        "Network cabinet",
    ),
    (
        (
            "rack server",
            "blade server",
            "tower server",
            "server node",
            "server system",
            "proliant",
            "poweredge",
            "thinksystem",
            "rackmount server",
            "server",
        ),
        "Server",
    ),
    (
        (
            "docking station",
            "usb-c dock",
            "usb c dock",
            "thunderbolt dock",
            "port replicator",
            "usb hub",
            "pos mount",
            "screen mount",
            "display mount",
            "vesa mount",
            "back-to-back screen mount",
        ),
        "Computer accessory",
    ),
    (
        (
            "network video recorder",
            "digital video recorder",
            "video recorder",
            "ip video input",
            "nvr",
            "dvr",
            "xvr",
        ),
        "Video recorder",
    ),
    (
        ("workstation", "desktop pc", "desktop", "mini pc", "thin client", "all-in-one", "all in one", "aio", "sff pc", "tower pc"),
        "Computer",
    ),
    (("monitor", "display", "lcd", "oled", "screen"), "Monitor"),
    (("nas", "storage array", "storage drive", "hard drive", "hdd", "ssd", "tape cartridge"), "Storage device"),
    (("hdpe conduit", "corrugated conduit", "corrugated pipe", "cable trunking", "electrical conduit"), "Conduit"),
    (("optical distribution frame", "fiber distribution frame", "fibre distribution frame", "fiber patch panel", "odf"), "Fiber enclosure"),
    (("fiber optic", "fibre", "cat6", "cat6a", "patch cord", "cable"), "Cable"),
    (("media converter", "transceiver"), "Media converter"),
    (("encoder", "decoder", "converter"), "Video converter"),
)

_NON_DEVICE_OFFER_KEYWORDS: tuple[str, ...] = (
    "supportpack",
    "support pack",
    "care pack",
    "post warranty",
    "warranty service",
    "onsite response",
    "next day onsite",
    "next business day",
    "call-to-repair",
    "maintenance service",
    "service contract",
    "subscription",
    "license",
    "licence",
    "software",
    "saas",
    "consulting",
    "training service",
)
_MONITOR_NON_DEVICE_KEYWORDS: tuple[str, ...] = (
    "laptop stand",
    "monitor/tv mount",
    "wall mount",
    "ceiling mount",
    "desk mount",
    "mounting bracket",
    "printer",
    "printing paper",
    "photo paper",
    "ink cartridge",
    "toner cartridge",
    "designjet",
)
_MONITOR_SPARE_PART_KEYWORDS: tuple[str, ...] = (
    "monitor spare part",
    "spare part display",
    "replacement display",
    "replacement screen",
    "service part",
    "lcd0",
)
_MONITOR_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "camera",
    "webcam",
    "camcorder",
    "dslr",
    "notebook",
    "laptop",
    "tablet",
    "smartphone",
    "mobile phone",
    "handheld",
)
_CAMERA_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "smartphone",
    "mobile phone",
    "cell phone",
    "feature phone",
    "tablet",
    "phablet",
    "dual sim",
    "android",
    "ios",
    "ipados",
)
_CAMERA_DEVICE_KEYWORDS: tuple[str, ...] = (
    "ip camera",
    "network camera",
    "security camera",
    "surveillance camera",
    "cctv",
    "webcam",
    "camcorder",
    "digital camera",
    "dslr camera",
    "mirrorless camera",
    "dome camera",
    "bullet camera",
)
_CAMERA_MOBILE_SIGNAL_KEYWORDS: tuple[str, ...] = (
    "dual sim",
    "sim card capability",
    "android",
    "ios",
    "snapdragon",
    "processor family",
    "ram capacity",
    "internal storage capacity",
    "battery capacity",
    "5g",
    "4g",
    "usb type-c",
)
_CAMERA_ACCESSORY_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    " lens",
    "lenses",
    "interchangeable lens",
    "zoom lens",
    "telephoto lens",
    "wide lens",
    "stereoscopic lens",
)
_CAMERA_ACCESSORY_TARGET_KEYWORDS: tuple[str, ...] = (
    "security camera accessory",
    "surveillance camera accessory",
    "camera accessory",
    "camera junction box",
    "junction box",
    "pendant bracket",
    "mount adapter",
    "housing & mount",
    "housing and mount",
    "camera mount",
)
_CABLE_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "keyboard",
    "headset",
    "webcam",
    "mouse",
    "microphone",
    "camera",
    "camcorder",
    "printer",
    "laptop",
    "notebook",
    "tablet",
    "workstation",
    "mini pc",
    "desktop",
    "sff pc",
    "tower pc",
    "hybrid (2-in-1)",
    "2-in-1",
)
_STORAGE_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "laptop",
    "notebook",
    "workstation",
    "mini pc",
    "desktop pc",
    "desktop",
    "sff pc",
    "tower pc",
    "ultraportable",
    "hybrid (2-in-1)",
    "2-in-1",
    "all-in-one",
    "portable game console",
    "gaming console",
    "tablet",
    "motherboard",
    "mainboard",
    "socket",
)
_COMPUTE_DEVICE_KEYWORDS: tuple[str, ...] = (
    "laptop",
    "notebook",
    "ultraportable",
    "workstation",
    "desktop",
    "mini pc",
    "sff pc",
    "tower pc",
    "all-in-one",
    "2-in-1",
    "hybrid (2-in-1)",
    "tablet",
    "portable game console",
    "gaming console",
    "chromebook",
    "windows 11",
    "windows 10",
    "intel core",
    "ryzen",
    "copilot+ pc",
    "geforce",
    "radeon",
    "prozessor",
)
_COMPUTER_TARGET_KEYWORDS: tuple[str, ...] = (
    "workstation",
    "desktop pc",
    "desktop",
    "mini pc",
    "thin client",
    "all-in-one",
    "all in one",
    "aio",
    "sff pc",
    "tower pc",
)
_COMPUTER_ACCESSORY_TARGET_KEYWORDS: tuple[str, ...] = (
    "docking station",
    "usb-c dock",
    "usb c dock",
    "thunderbolt dock",
    "port replicator",
    "usb hub",
    "pos mount",
    "screen mount",
    "display mount",
    "vesa mount",
    "back-to-back screen mount",
)
_COMPUTER_ACCESSORY_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "desktop computer",
    "desktop pc",
    "mini pc",
    "workstation",
    "motherboard",
    "mainboard",
    "network card",
    "adapter cable",
    "monitor stand",
    "wall mount workstation",
    "power cable",
)
_COMPUTER_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "mobile workstation",
    "laptop",
    "notebook",
    "tablet",
    "smartphone",
    "mobile phone",
    "chromebook",
    "2-in-1",
    "hybrid (2-in-1)",
    "portable game console",
    "gaming console",
    "motherboard",
    "mainboard",
    "power supply",
    "psu",
)
_COMPUTER_NON_DEVICE_KEYWORDS: tuple[str, ...] = (
    "spare part/accessory",
    "power strip",
    "installation support",
    "support for mini pc",
    "mini pc support",
)
_SERVER_STRONG_KEYWORDS: tuple[str, ...] = (
    "rack server",
    "blade server",
    "tower server",
    "server node",
    "server system",
    "proliant",
    "poweredge",
    "thinksystem",
    "rackmount server",
    "xeon",
    "ecc memory",
    "idrac",
    "ilo",
)
_SERVER_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "usb hub",
    "usb-c hub",
    "usb c hub",
    "docking station",
    "usb-c dock",
    "usb c dock",
    "thunderbolt dock",
    "port replicator",
    "travel adapter",
    "universal travel adapter",
    "power strip",
    "socket strip",
    "headset",
)
_VIDEO_CONVERTER_AV_KEYWORDS: tuple[str, ...] = (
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
_VIDEO_CONVERTER_NETWORK_KEYWORDS: tuple[str, ...] = (
    "media converter",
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
_VIDEO_CONVERTER_FALSE_POSITIVE_KEYWORDS: tuple[str, ...] = (
    "playstation",
    "ps5",
    "xbox",
    "nintendo switch",
    "gaming console",
    "game console",
    "console bundle",
)
_CABLE_EXCLUDED_KEYWORDS: tuple[str, ...] = (
    "power supply",
    "power supply unit",
    "psu",
    "atx",
)
_CABLE_NAME_KEYWORDS: tuple[str, ...] = (
    "cable",
    "cord",
    "adapter",
    "adaptor",
    "converter",
    "dongle",
    "connector",
)
_SERVER_NON_DEVICE_KEYWORDS: tuple[str, ...] = (
    "print server",
    "console server",
    "jetdirect",
    "server adapter",
    "adapter card",
    "interface card",
    "service processor",
    "management module",
    "power supply unit",
    "20+4 pin atx",
    "atx power supply",
)

_SPEC_MAX_SUMMARY_CHARS = 1600
_SPEC_MAX_FEATURES = 28
_TEXT_COMPACT_PATTERN = re.compile(r"\s+")


@dataclass(frozen=True)
class IcecatCatalogItem:
    product_id: str
    product_type: str
    product_name: str
    brand: str | None
    category: str | None
    datasheet_url: str
    spec_text: str


@dataclass(frozen=True)
class IcecatRawCatalogItem:
    product_id: str
    product_name: str
    brand: str | None
    category: str | None
    datasheet_url: str
    spec_text: str


@dataclass(frozen=True)
class _IndexEntry:
    path: str
    product_id: str | None = None
    category_hint: str | None = None
    brand_hint: str | None = None
    product_name_hint: str | None = None


def crawl_open_icecat_catalog(
    *,
    username: str | None = None,
    password: str | None = None,
    language: str = "EN",
    index_url: str | None = None,
    index_input_path: str | None = None,
    max_products: int = 200,
    max_index_entries: int = 200000,
    timeout_seconds: int = 30,
    max_workers: int = 8,
    category_keywords: tuple[str, ...] | None = None,
    cache_enabled: bool = True,
    cache_dir: str | None = "./tmp/icecat_cache",
    index_cache_ttl_seconds: int = 86400,
    logger=None,
) -> dict:
    raw_result = crawl_open_icecat_catalog_raw(
        username=username,
        password=password,
        language=language,
        index_url=index_url,
        index_input_path=index_input_path,
        max_products=max_products,
        max_index_entries=max_index_entries,
        timeout_seconds=timeout_seconds,
        max_workers=max_workers,
        category_keywords=category_keywords,
        cache_enabled=cache_enabled,
        cache_dir=cache_dir,
        index_cache_ttl_seconds=index_cache_ttl_seconds,
        logger=logger,
    )
    raw_items = list(raw_result.pop("items", []))
    classify_result = classify_open_icecat_catalog_items(raw_items)
    return {
        **raw_result,
        "entries_unclassified": classify_result["entries_unclassified"],
        "entries_filtered_by_rule": classify_result["entries_filtered_by_rule"],
        "items_before_classify": classify_result["items_before_classify"],
        "items_before_dedup": classify_result["items_before_dedup"],
        "items_count": classify_result["items_count"],
        "items": classify_result["items"],
    }


def crawl_open_icecat_catalog_raw(
    *,
    username: str | None = None,
    password: str | None = None,
    language: str = "EN",
    index_url: str | None = None,
    index_input_path: str | None = None,
    max_products: int = 200,
    max_index_entries: int = 200000,
    timeout_seconds: int = 30,
    max_workers: int = 8,
    category_keywords: tuple[str, ...] | None = None,
    cache_enabled: bool = True,
    cache_dir: str | None = "./tmp/icecat_cache",
    index_cache_ttl_seconds: int = 86400,
    logger=None,
) -> dict:
    crawl_started_at = time.perf_counter()
    normalized_language = (language or "EN").strip().upper() or "EN"
    normalized_max_products = max(1, int(max_products))
    normalized_max_index_entries = max(1000, int(max_index_entries))
    normalized_timeout = max(5, int(timeout_seconds))
    normalized_max_workers = max(1, min(32, int(max_workers)))
    normalized_cache_enabled = bool(cache_enabled)
    normalized_index_cache_ttl_seconds = max(0, int(index_cache_ttl_seconds))
    normalized_keywords = tuple(
        value.strip().lower() for value in (category_keywords or ()) if value and value.strip()
    )
    headers = _build_headers(username=username, password=password)
    cache_root = _ensure_cache_dir(cache_dir) if normalized_cache_enabled else None
    index_cache_dir = _ensure_cache_dir(cache_root / "index") if cache_root is not None else None
    product_cache_dir = _ensure_cache_dir(cache_root / "products") if cache_root is not None else None

    resolved_index_source = (
        (index_input_path or "").strip()
        or (index_url or "").strip()
        or ICECAT_INDEX_URL_TEMPLATE.format(language=normalized_language)
    )
    index_base_url = _resolve_index_base_url(
        index_source=resolved_index_source,
        language=normalized_language,
    )
    index_bytes, index_cache_used, index_cache_path = _read_source_bytes_with_cache(
        source=resolved_index_source,
        headers=headers,
        timeout_seconds=normalized_timeout,
        cache_dir=index_cache_dir,
        cache_enabled=normalized_cache_enabled,
        ttl_seconds=normalized_index_cache_ttl_seconds,
    )
    entries = _parse_index_entries(
        index_bytes,
        max_entries=normalized_max_index_entries,
    )
    if index_cache_used and _should_refresh_suspicious_index_cache(
        source=resolved_index_source,
        index_bytes=index_bytes,
        entries=entries,
    ):
        index_bytes, index_cache_used, index_cache_path = _read_source_bytes_with_cache(
            source=resolved_index_source,
            headers=headers,
            timeout_seconds=normalized_timeout,
            cache_dir=index_cache_dir,
            cache_enabled=False,
            ttl_seconds=normalized_index_cache_ttl_seconds,
        )
        if index_cache_path is not None:
            _write_bytes_atomic(index_cache_path, index_bytes)
        entries = _parse_index_entries(
            index_bytes,
            max_entries=normalized_max_index_entries,
        )
    entries = _prioritize_recent_index_entries(entries)

    if logger is not None:
        logger.info(
            "icecat_crawl_started",
            extra={
                "event": "icecat_crawl_started",
                "index_source": resolved_index_source,
                "index_entries_total": len(entries),
                "index_entries_limit": normalized_max_index_entries,
                "max_products": normalized_max_products,
                "max_workers": normalized_max_workers,
                "cache_enabled": normalized_cache_enabled,
                "category_keywords": list(normalized_keywords),
            },
        )

    output_items: list[IcecatRawCatalogItem] = []
    seen_identity: set[str] = set()
    scanned_entries = 0
    index_filtered_entries = 0
    fetch_failed_entries = 0
    parse_failed_entries = 0
    product_cache_hits = 0
    product_cache_writes = 0
    pending_entries = iter(entries)
    next_entries_checkpoint = max(ICECAT_PROGRESS_ENTRIES_CHECKPOINT, 1)
    next_items_checkpoint = max(ICECAT_PROGRESS_ITEMS_CHECKPOINT, 1)

    def log_progress(force: bool = False) -> None:
        nonlocal next_entries_checkpoint, next_items_checkpoint
        if logger is None:
            return
        checkpoint_reason: list[str] = []
        if force:
            checkpoint_reason.append("final")
        if scanned_entries >= next_entries_checkpoint:
            checkpoint_reason.append("entries")
        if len(output_items) >= next_items_checkpoint:
            checkpoint_reason.append("items")
        if not checkpoint_reason:
            return
        now = time.perf_counter()
        elapsed_seconds = max(now - crawl_started_at, 0.001)
        entries_per_second = scanned_entries / elapsed_seconds if scanned_entries > 0 else 0.0
        items_per_second = len(output_items) / elapsed_seconds if output_items else 0.0
        index_total = max(1, len(entries))
        entries_progress_pct = round((scanned_entries / index_total) * 100, 2)
        items_progress_pct = round((len(output_items) / normalized_max_products) * 100, 2)
        eta_candidates: list[float] = []
        if scanned_entries < index_total and entries_per_second > 0:
            eta_candidates.append((index_total - scanned_entries) / entries_per_second)
        if len(output_items) < normalized_max_products and items_per_second > 0:
            eta_candidates.append((normalized_max_products - len(output_items)) / items_per_second)
        eta_seconds = round(min(eta_candidates), 2) if eta_candidates else 0.0
        logger.info(
            "icecat_crawl_progress",
            extra={
                "event": "icecat_crawl_progress",
                "entries_scanned": scanned_entries,
                "index_entries_total": len(entries),
                "entries_progress_pct": entries_progress_pct,
                "items_collected": len(output_items),
                "max_products": normalized_max_products,
                "items_progress_pct": items_progress_pct,
                "entries_filtered_by_keyword": index_filtered_entries,
                "entries_fetch_failed": fetch_failed_entries,
                "entries_parse_failed": parse_failed_entries,
                "product_cache_hits": product_cache_hits,
                "product_cache_writes": product_cache_writes,
                "entries_per_second": round(entries_per_second, 2),
                "items_per_second": round(items_per_second, 2),
                "eta_seconds": eta_seconds,
                "checkpoint_reason": checkpoint_reason,
            },
        )
        while scanned_entries >= next_entries_checkpoint:
            next_entries_checkpoint += ICECAT_PROGRESS_ENTRIES_CHECKPOINT
        while len(output_items) >= next_items_checkpoint:
            next_items_checkpoint += ICECAT_PROGRESS_ITEMS_CHECKPOINT

    def submit_pending(executor: ThreadPoolExecutor, pending: dict[Future, None]) -> None:
        nonlocal scanned_entries, index_filtered_entries
        while len(pending) < normalized_max_workers and len(output_items) < normalized_max_products:
            try:
                entry = next(pending_entries)
            except StopIteration:
                return
            scanned_entries += 1
            should_apply_index_keyword_filter = bool(normalized_keywords) and _entry_supports_keyword_prefilter(entry)
            if should_apply_index_keyword_filter and not _entry_matches_keywords(entry, normalized_keywords):
                index_filtered_entries += 1
                continue
            future = executor.submit(
                _process_index_entry,
                entry=entry,
                index_base_url=index_base_url,
                language=normalized_language,
                headers=headers,
                timeout_seconds=normalized_timeout,
                normalized_keywords=normalized_keywords,
                should_apply_index_keyword_filter=should_apply_index_keyword_filter,
                cache_enabled=normalized_cache_enabled,
                product_cache_dir=product_cache_dir,
            )
            pending[future] = None

    with ThreadPoolExecutor(max_workers=normalized_max_workers) as executor:
        pending: dict[Future, None] = {}
        submit_pending(executor, pending)
        while pending and len(output_items) < normalized_max_products:
            done, _ = wait(tuple(pending.keys()), return_when=FIRST_COMPLETED)
            for future in done:
                pending.pop(future, None)
                try:
                    result = future.result()
                except Exception:
                    fetch_failed_entries += 1
                    continue
                if result.status == "fetch_failed":
                    fetch_failed_entries += 1
                elif result.status == "parse_failed":
                    parse_failed_entries += 1
                elif result.status == "keyword_filtered":
                    index_filtered_entries += 1
                elif result.status == "success" and result.item is not None:
                    if result.from_cache:
                        product_cache_hits += 1
                    elif result.cache_written:
                        product_cache_writes += 1
                    identity = (result.identity or "").strip().lower()
                    if identity and identity not in seen_identity:
                        seen_identity.add(identity)
                        output_items.append(result.item)
            log_progress()
            submit_pending(executor, pending)
        for future in pending:
            future.cancel()

    log_progress(force=True)

    return {
        "source": "Open Icecat",
        "index_source": resolved_index_source,
        "index_base_url": index_base_url,
        "language": normalized_language,
        "max_workers": normalized_max_workers,
        "cache_enabled": normalized_cache_enabled,
        "cache_dir": str(cache_root) if cache_root is not None else "",
        "index_cache_ttl_seconds": normalized_index_cache_ttl_seconds,
        "index_cache_used": index_cache_used,
        "index_cache_path": str(index_cache_path) if index_cache_path is not None else "",
        "index_entries_total": len(entries),
        "index_entries_limit": normalized_max_index_entries,
        "index_entries_truncated": len(entries) >= normalized_max_index_entries,
        "entries_scanned": scanned_entries,
        "entries_filtered_by_keyword": index_filtered_entries,
        "entries_fetch_failed": fetch_failed_entries,
        "entries_parse_failed": parse_failed_entries,
        "entries_unclassified": 0,
        "entries_filtered_by_rule": 0,
        "product_cache_hits": product_cache_hits,
        "product_cache_writes": product_cache_writes,
        "items_count": len(output_items),
        "items": output_items,
    }


def classify_open_icecat_catalog_items(raw_items: list[IcecatRawCatalogItem]) -> dict:
    classified_items: list[IcecatCatalogItem] = []
    unclassified_entries = 0
    rule_filtered_entries = 0
    for raw_item in raw_items:
        product_type = _infer_product_type(
            raw_item.spec_text,
            product_name=raw_item.product_name,
            category=raw_item.category,
        )
        if not product_type:
            unclassified_entries += 1
            continue
        parsed_item = _ParsedProduct(
            product_id=raw_item.product_id,
            product_name=raw_item.product_name,
            brand=raw_item.brand,
            category=raw_item.category,
            datasheet_url=raw_item.datasheet_url,
            spec_text=raw_item.spec_text,
        )
        if _is_excluded_non_device_offer(parsed_item, product_type=product_type):
            rule_filtered_entries += 1
            continue
        classified_items.append(
            IcecatCatalogItem(
                product_id=raw_item.product_id,
                product_type=product_type,
                product_name=raw_item.product_name,
                brand=raw_item.brand,
                category=raw_item.category,
                datasheet_url=raw_item.datasheet_url,
                spec_text=raw_item.spec_text,
            )
        )
    deduped_items = _dedupe_classified_icecat_items(classified_items)
    return {
        "items_before_classify": len(raw_items),
        "items_before_dedup": len(classified_items),
        "entries_unclassified": unclassified_entries,
        "entries_filtered_by_rule": rule_filtered_entries,
        "items_count": len(deduped_items),
        "items": deduped_items,
    }


def _dedupe_classified_icecat_items(items: list[IcecatCatalogItem]) -> list[IcecatCatalogItem]:
    deduped: dict[tuple[str, str], IcecatCatalogItem] = {}
    for item in items:
        product_type = (item.product_type or "").strip().lower()
        datasheet_url = (item.datasheet_url or "").strip().lower()
        product_id = (item.product_id or "").strip().lower()
        identity = datasheet_url or product_id
        if not identity:
            continue
        key = (product_type, identity)
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = item
            continue
        existing_score = len((existing.spec_text or "").strip())
        candidate_score = len((item.spec_text or "").strip())
        if candidate_score > existing_score:
            deduped[key] = item
    return list(deduped.values())


def serialize_icecat_raw_item(item: IcecatRawCatalogItem) -> dict[str, str | None]:
    return {
        "product_id": item.product_id,
        "product_name": item.product_name,
        "brand": item.brand,
        "category": item.category,
        "datasheet_url": item.datasheet_url,
        "spec_text": item.spec_text,
    }


def deserialize_icecat_raw_item(payload: dict) -> IcecatRawCatalogItem | None:
    if not isinstance(payload, dict):
        return None
    product_id = _normalize_text(payload.get("product_id"))
    product_name = _normalize_text(payload.get("product_name"))
    datasheet_url = _normalize_text(payload.get("datasheet_url"))
    spec_text = _normalize_text(payload.get("spec_text"))
    if not product_id or not product_name or not datasheet_url or not spec_text:
        return None
    brand = _normalize_text(payload.get("brand")) or None
    category = _normalize_text(payload.get("category")) or None
    return IcecatRawCatalogItem(
        product_id=product_id,
        product_name=product_name,
        brand=brand,
        category=category,
        datasheet_url=datasheet_url,
        spec_text=spec_text,
    )


def serialize_icecat_catalog_item(item: IcecatCatalogItem) -> dict[str, str | None]:
    return {
        "product_id": item.product_id,
        "product_type": item.product_type,
        "product_name": item.product_name,
        "brand": item.brand,
        "category": item.category,
        "datasheet_url": item.datasheet_url,
        "spec_text": item.spec_text,
    }


def deserialize_icecat_catalog_item(payload: dict) -> IcecatCatalogItem | None:
    if not isinstance(payload, dict):
        return None
    product_id = _normalize_text(payload.get("product_id"))
    product_type = _normalize_text(payload.get("product_type"))
    product_name = _normalize_text(payload.get("product_name"))
    datasheet_url = _normalize_text(payload.get("datasheet_url"))
    spec_text = _normalize_text(payload.get("spec_text"))
    if not product_id or not product_type or not product_name or not datasheet_url or not spec_text:
        return None
    brand = _normalize_text(payload.get("brand")) or None
    category = _normalize_text(payload.get("category")) or None
    return IcecatCatalogItem(
        product_id=product_id,
        product_type=product_type,
        product_name=product_name,
        brand=brand,
        category=category,
        datasheet_url=datasheet_url,
        spec_text=spec_text,
    )


@dataclass(frozen=True)
class _ParsedProduct:
    product_id: str
    product_name: str
    brand: str | None
    category: str | None
    datasheet_url: str
    spec_text: str


@dataclass(frozen=True)
class _ProcessedEntryResult:
    status: str
    item: IcecatCatalogItem | None = None
    identity: str | None = None
    from_cache: bool = False
    cache_written: bool = False


def _process_index_entry(
    *,
    entry: _IndexEntry,
    index_base_url: str,
    language: str,
    headers: dict[str, str],
    timeout_seconds: int,
    normalized_keywords: tuple[str, ...],
    should_apply_index_keyword_filter: bool,
    cache_enabled: bool,
    product_cache_dir: Path | None,
) -> _ProcessedEntryResult:
    product_url = _resolve_product_url(
        entry_path=entry.path,
        index_base_url=index_base_url,
        language=language,
    )
    from_cache = False
    cache_written = False
    parsed_item = _load_cached_parsed_product(
        product_url=product_url,
        cache_dir=product_cache_dir,
    ) if cache_enabled else None
    if parsed_item is None:
        try:
            xml_bytes = _fetch_bytes(
                url=product_url,
                headers=headers,
                timeout_seconds=timeout_seconds,
            )
        except RuntimeError:
            return _ProcessedEntryResult(status="fetch_failed")

        parsed_item = _extract_item_from_product_xml(
            xml_bytes=xml_bytes,
            product_url=product_url,
            fallback_entry=entry,
        )
        if parsed_item is None:
            return _ProcessedEntryResult(status="parse_failed")
        if cache_enabled and _store_cached_parsed_product(
            product_url=product_url,
            parsed_product=parsed_item,
            cache_dir=product_cache_dir,
        ):
            cache_written = True
    else:
        from_cache = True

    if normalized_keywords and not should_apply_index_keyword_filter:
        if not _parsed_item_matches_keywords(parsed_item, normalized_keywords):
            return _ProcessedEntryResult(status="keyword_filtered")

    identity = (parsed_item.product_id or "").strip() or parsed_item.datasheet_url.strip().lower()
    item = IcecatRawCatalogItem(
        product_id=parsed_item.product_id,
        product_name=parsed_item.product_name,
        brand=parsed_item.brand,
        category=parsed_item.category,
        datasheet_url=parsed_item.datasheet_url,
        spec_text=parsed_item.spec_text,
    )
    return _ProcessedEntryResult(
        status="success",
        item=item,
        identity=identity,
        from_cache=from_cache,
        cache_written=cache_written,
    )


def _extract_item_from_product_xml(
    *,
    xml_bytes: bytes,
    product_url: str,
    fallback_entry: _IndexEntry,
) -> _ParsedProduct | None:
    xml_text = _decode_maybe_gzip(xml_bytes)
    if not xml_text:
        return None
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return None

    product_id = (
        _pick_attr(root, ("ID", "Product_ID", "ProductID", "Icecat_ID", "IcecatId"))
        or fallback_entry.product_id
        or ""
    ).strip()
    product_name = (
        _extract_product_name(root)
        or (fallback_entry.product_name_hint or "").strip()
        or product_id
        or "Icecat product"
    )
    brand = (
        _extract_brand(root, product_name=product_name)
        or (fallback_entry.brand_hint or "").strip()
        or None
    )
    category = _extract_category(root) or (fallback_entry.category_hint or "").strip() or None
    summary = _extract_summary(root)
    feature_lines = _extract_feature_lines(root, max_lines=_SPEC_MAX_FEATURES)
    preferred_language = _infer_language_from_url(product_url) or "en"
    datasheet_url = (
        _extract_datasheet_url(
            root,
            product_id=product_id,
            preferred_language=preferred_language,
        )
        or product_url
    )
    spec_text = _build_spec_text(
        product_name=product_name,
        brand=brand,
        category=category,
        summary=summary,
        feature_lines=feature_lines,
        source_url=datasheet_url,
    )
    if not spec_text:
        return None

    if not product_id:
        product_id = _infer_id_from_url(datasheet_url) or _infer_id_from_url(product_url) or product_name
    return _ParsedProduct(
        product_id=product_id.strip(),
        product_name=product_name.strip(),
        brand=brand,
        category=category,
        datasheet_url=datasheet_url.strip(),
        spec_text=spec_text,
    )


def _infer_id_from_url(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    tail = path.rsplit("/", 1)[-1]
    if not tail:
        return ""
    if "." in tail:
        tail = tail.rsplit(".", 1)[0]
    return tail.strip()


def _infer_language_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    tokens = [token for token in parsed.path.split("/") if token]
    for index, token in enumerate(tokens):
        if token.lower() == "freexml" and index + 1 < len(tokens):
            language = _normalize_text(tokens[index + 1]).lower()
            if 2 <= len(language) <= 5 and language.isalpha():
                return language
    query_map = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
    language = _choose_first_candidate(query_map.get("lang", []) + query_map.get("language", []), min_length=2)
    return language.lower() if language else ""


def _extract_product_name(root: ElementTree.Element) -> str:
    product_keys = (
        "Title",
        "GeneratedLocalTitle",
        "GeneratedIntTitle",
        "LongProductName",
        "ProductName",
        "Name",
        "ModelName",
        "Model_Name",
        "IntName",
        "LocalName",
    )
    prioritized: list[str] = []
    product_node = _find_first_node(root, ("Product",))
    if product_node is not None:
        prioritized.extend(_pick_attr_values(product_node, product_keys))
    prioritized.extend(_pick_attr_values(root, product_keys))
    general_info = _find_first_node(root, ("GeneralInfo",))
    if general_info is not None:
        prioritized.extend(_pick_attr_values(general_info, product_keys))
    summary_node = _find_first_node(root, ("SummaryDescription",))
    if summary_node is not None:
        prioritized.extend(
            _pick_attr_values(
                summary_node,
                (
                    "GeneratedLocalTitle",
                    "GeneratedIntTitle",
                    "LongProductName",
                    "ProductName",
                    "Name",
                    "Title",
                ),
            )
        )
    strong_match = _choose_first_candidate(prioritized, min_length=2)
    if strong_match:
        return strong_match

    fallback: list[str] = []
    for node in root.iter():
        local = _local_name(node.tag)
        if local in {
            "LongProductName",
            "ProductName",
            "ModelName",
            "Title",
            "GeneratedIntTitle",
            "GeneratedLocalTitle",
        }:
            fallback.append(_normalize_text(node.text))
    return _choose_first_candidate(fallback, min_length=2)


def _extract_brand(root: ElementTree.Element, *, product_name: str = "") -> str:
    # In Icecat XML, Product.Name is often a model code, not brand. Only trust brand/supplier nodes.
    primary_keys = ("Name", "BrandName", "SupplierName", "ManufacturerName", "MfrName")
    secondary_keys = ("Value",)
    prioritized: list[str] = []
    for node in root.iter():
        local = _local_name(node.tag)
        if local in {"Brand", "BrandInfo", "Supplier", "Manufacturer"}:
            prioritized.extend(_pick_attr_values(node, primary_keys))
            prioritized.extend(_pick_attr_values(node, secondary_keys))
    strong_match = _choose_best_brand_candidate(prioritized, product_name=product_name)
    if strong_match:
        return strong_match

    fallback: list[str] = []
    for node in root.iter():
        local = _local_name(node.tag)
        if local in {"BrandName", "ManufacturerName", "SupplierName"}:
            fallback.append(_normalize_text(node.text))
    return _choose_best_brand_candidate(fallback, product_name=product_name)


def _extract_category(root: ElementTree.Element) -> str:
    category_keys = ("Name", "CategoryName", "Category", "Value")
    prioritized: list[str] = []
    for node in root.iter():
        local = _local_name(node.tag)
        if local in {"Category", "CategoryInfo"}:
            prioritized.extend(_pick_attr_values(node, category_keys))
    strong_match = _choose_first_candidate(prioritized, min_length=3)
    if strong_match:
        return strong_match

    fallback: list[str] = []
    for node in root.iter():
        if _local_name(node.tag) == "CategoryName":
            fallback.append(_normalize_text(node.text))
    return _choose_first_candidate(fallback, min_length=3)


def _extract_summary(root: ElementTree.Element) -> str:
    candidates: list[str] = []
    summary_nodes = {
        "Description",
        "SummaryDescription",
        "LongSummaryDescription",
        "ShortSummaryDescription",
        "LongDesc",
        "MiddleDesc",
        "ShortDesc",
    }
    for node in root.iter():
        local = _local_name(node.tag)
        if local in summary_nodes:
            candidates.extend(
                _pick_attr_values(
                    node,
                    (
                        "LongSummaryDescription",
                        "ShortSummaryDescription",
                        "LongDesc",
                        "MiddleDesc",
                        "ShortDesc",
                        "Value",
                        "Title",
                    ),
                )
            )
            node_text = _normalize_text(node.text)
            if node_text:
                candidates.append(node_text)
    summary = _choose_best_candidate(candidates, prefer_long=True)
    if len(summary) > _SPEC_MAX_SUMMARY_CHARS:
        return summary[:_SPEC_MAX_SUMMARY_CHARS].rstrip()
    return summary


def _extract_feature_lines(root: ElementTree.Element, *, max_lines: int) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    for node in root.iter():
        if _local_name(node.tag) != "Feature":
            continue
        name = _pick_attr(node, ("Name", "FeatureName", "Feature_Name", "Description")) or ""
        value = _pick_attr(
            node,
            ("Presentation_Value", "PresentationValue", "Value", "RawValue", "LocalValue"),
        ) or ""
        if not name or not value:
            for child in list(node):
                local = _local_name(child.tag)
                if not name and local in {"Name", "FeatureName", "Description"}:
                    name = _pick_attr(child, ("Value", "Name")) or _normalize_text(child.text)
                if not value and local in {"Value", "Presentation_Value", "RawValue", "LocalValue"}:
                    value = _pick_attr(child, ("Value", "Presentation_Value")) or _normalize_text(child.text)
        normalized_name = _normalize_text(name)
        normalized_value = _normalize_text(value)
        if not normalized_name or not normalized_value:
            continue
        line = f"{normalized_name}: {normalized_value}"
        canonical = line.lower()
        if canonical in seen:
            continue
        seen.add(canonical)
        lines.append(line)
        if len(lines) >= max_lines:
            break
    return lines


def _extract_datasheet_url(
    root: ElementTree.Element,
    *,
    product_id: str = "",
    preferred_language: str = "en",
) -> str:
    candidates: list[str] = []
    url_keys = (
        "URL",
        "PdfURL",
        "PDFURL",
        "ManualPDFURL",
        "DataSheetURL",
        "DatasheetURL",
        "ProductPageURL",
        "ProductPage",
    )
    for node in root.iter():
        candidates.extend(_pick_attr_values(node, url_keys))
        node_text = _normalize_text(node.text)
        if node_text.startswith("http://") or node_text.startswith("https://"):
            candidates.append(node_text)
    preferred = _pick_preferred_datasheet_url(
        candidates,
        product_id=product_id,
        preferred_language=preferred_language,
    )
    if preferred:
        return preferred
    return _build_icecat_product_pdf_url(product_id=product_id, language=preferred_language)


def _build_spec_text(
    *,
    product_name: str,
    brand: str | None,
    category: str | None,
    summary: str,
    feature_lines: list[str],
    source_url: str,
) -> str:
    lines = [
        f"Icecat product: {product_name}",
        f"Brand: {brand or 'N/A'}",
        f"Category: {category or 'N/A'}",
    ]
    if summary:
        lines.append(f"Summary: {summary}")
    if feature_lines:
        lines.append("Technical specs:")
        lines.extend(f"- {line}" for line in feature_lines)
    lines.append(f"Source: {source_url}")
    return "\n".join(lines).strip()


def _infer_product_type(
    text: str,
    *,
    product_name: str = "",
    category: str | None = None,
) -> str | None:
    normalized = _normalize_text(text).lower()
    normalized_product_name = _normalize_text(product_name).lower()
    normalized_category = _normalize_text(category).lower()
    if not normalized_product_name:
        normalized_product_name = _extract_prefixed_line(text, "Icecat product:")
    if not normalized_category:
        normalized_category = _extract_prefixed_line(text, "Category:")
    header = " ".join(value for value in (normalized_product_name, normalized_category) if value)
    matched_scope = header or normalized
    if not normalized:
        return None

    if any(keyword in normalized for keyword in _SERVER_NON_DEVICE_KEYWORDS):
        return None
    has_compute_profile = any(keyword in header for keyword in _COMPUTE_DEVICE_KEYWORDS)

    for keywords, product_type in _PRODUCT_TYPE_KEYWORDS:
        matched = any(keyword in matched_scope for keyword in keywords) or any(
            keyword in normalized for keyword in keywords
        )
        if matched:
            if product_type == "Camera accessory":
                if any(keyword in matched_scope for keyword in _CAMERA_ACCESSORY_TARGET_KEYWORDS) or any(
                    keyword in normalized for keyword in _CAMERA_ACCESSORY_TARGET_KEYWORDS
                ):
                    if "camera" in matched_scope or "camera" in normalized:
                        return product_type
                continue
            if product_type == "Camera":
                if any(keyword in matched_scope for keyword in _CAMERA_FALSE_POSITIVE_KEYWORDS):
                    continue
                if any(keyword in matched_scope for keyword in _CAMERA_ACCESSORY_FALSE_POSITIVE_KEYWORDS):
                    continue
                mobile_signal_count = sum(1 for keyword in _CAMERA_MOBILE_SIGNAL_KEYWORDS if keyword in normalized)
                has_camera_device_signal = any(keyword in matched_scope for keyword in _CAMERA_DEVICE_KEYWORDS) or any(
                    keyword in normalized for keyword in _CAMERA_DEVICE_KEYWORDS
                )
                if mobile_signal_count >= 2:
                    continue
                if has_compute_profile and not has_camera_device_signal:
                    continue
                if not has_camera_device_signal:
                    continue
                return product_type
            if product_type == "Video recorder":
                if has_compute_profile:
                    continue
                if any(keyword in normalized for keyword in _STORAGE_FALSE_POSITIVE_KEYWORDS):
                    continue
                if any(keyword in matched_scope for keyword in ("nvr", "dvr", "xvr", "video recorder")) or any(
                    keyword in normalized for keyword in ("network video recorder", "digital video recorder", "ip video input")
                ):
                    return product_type
                continue
            if product_type == "Monitor":
                if any(keyword in normalized for keyword in _MONITOR_FALSE_POSITIVE_KEYWORDS):
                    continue
                if any(keyword in matched_scope for keyword in _MONITOR_SPARE_PART_KEYWORDS) or any(
                    keyword in normalized for keyword in _MONITOR_SPARE_PART_KEYWORDS
                ):
                    continue
                if "monitor" in matched_scope or "crt" in matched_scope:
                    return product_type
                continue
            if product_type == "Server":
                if any(keyword in matched_scope for keyword in _SERVER_FALSE_POSITIVE_KEYWORDS) or any(
                    keyword in normalized for keyword in _SERVER_FALSE_POSITIVE_KEYWORDS
                ):
                    continue
                if any(keyword in normalized_product_name for keyword in _SERVER_STRONG_KEYWORDS) or any(
                    keyword in normalized for keyword in _SERVER_STRONG_KEYWORDS
                ):
                    return product_type
                if "server" in normalized_product_name:
                    return product_type
                continue
            if product_type == "Computer":
                if any(keyword in matched_scope for keyword in _COMPUTER_FALSE_POSITIVE_KEYWORDS):
                    continue
                if any(keyword in matched_scope for keyword in _COMPUTER_TARGET_KEYWORDS) or any(
                    keyword in normalized for keyword in _COMPUTER_TARGET_KEYWORDS
                ):
                    return product_type
                continue
            if product_type == "Computer accessory":
                if any(keyword in matched_scope for keyword in _COMPUTER_ACCESSORY_FALSE_POSITIVE_KEYWORDS):
                    continue
                if any(keyword in matched_scope for keyword in _COMPUTER_ACCESSORY_TARGET_KEYWORDS) or any(
                    keyword in normalized for keyword in _COMPUTER_ACCESSORY_TARGET_KEYWORDS
                ):
                    return product_type
                continue
            if product_type == "Media converter":
                if any(keyword in matched_scope for keyword in _VIDEO_CONVERTER_FALSE_POSITIVE_KEYWORDS) or any(
                    keyword in normalized for keyword in _VIDEO_CONVERTER_FALSE_POSITIVE_KEYWORDS
                ):
                    continue
                has_network_signal = any(keyword in matched_scope for keyword in _VIDEO_CONVERTER_NETWORK_KEYWORDS) or any(
                    keyword in normalized for keyword in _VIDEO_CONVERTER_NETWORK_KEYWORDS
                )
                if "transceiver" in matched_scope and not has_network_signal:
                    continue
                if has_network_signal:
                    return product_type
                continue
            if product_type == "Fiber enclosure":
                if any(keyword in normalized for keyword in ("media converter", "transceiver", "fiber optic cable", "fibre optic cable")):
                    continue
                has_enclosure_signal = any(
                    keyword in matched_scope
                    for keyword in ("odf", "optical distribution frame", "fiber distribution frame", "fibre distribution frame", "fiber patch panel")
                ) or any(
                    keyword in normalized
                    for keyword in ("odf", "optical distribution frame", "fiber distribution frame", "fibre distribution frame", "fiber patch panel")
                )
                if has_enclosure_signal:
                    return product_type
                continue
            if product_type == "Conduit":
                if any(keyword in normalized for keyword in ("fiber optic cable", "fibre optic cable", "displayport", "hdmi", "usb-c", "media converter", "transceiver")):
                    continue
                has_conduit_signal = any(
                    keyword in matched_scope
                    for keyword in ("hdpe conduit", "corrugated conduit", "corrugated pipe", "cable trunking", "electrical conduit")
                ) or any(
                    keyword in normalized
                    for keyword in ("hdpe conduit", "corrugated conduit", "corrugated pipe", "cable trunking", "electrical conduit")
                )
                if has_conduit_signal:
                    return product_type
                continue
            if product_type == "Video converter":
                if any(keyword in matched_scope for keyword in _VIDEO_CONVERTER_FALSE_POSITIVE_KEYWORDS) or any(
                    keyword in normalized for keyword in _VIDEO_CONVERTER_FALSE_POSITIVE_KEYWORDS
                ):
                    continue
                has_av_signal = any(keyword in matched_scope for keyword in _VIDEO_CONVERTER_AV_KEYWORDS) or any(
                    keyword in normalized for keyword in _VIDEO_CONVERTER_AV_KEYWORDS
                )
                has_network_signal = any(keyword in matched_scope for keyword in _VIDEO_CONVERTER_NETWORK_KEYWORDS) or any(
                    keyword in normalized for keyword in _VIDEO_CONVERTER_NETWORK_KEYWORDS
                )
                if "transceiver" in matched_scope and not has_network_signal:
                    continue
                if has_av_signal or has_network_signal:
                    return product_type
                continue
            if product_type == "Storage device":
                storage_core_tokens = (
                    "hard drive",
                    "hdd",
                    "tape cartridge",
                    "storage drive",
                    "storage array",
                    "solid state drive",
                    "ssd drive",
                    "nas",
                    "nvr",
                    "dvr",
                    "disk array",
                )
                has_core_storage = any(token in matched_scope for token in storage_core_tokens) or any(
                    token in normalized for token in storage_core_tokens
                )
                if has_compute_profile:
                    continue
                if any(keyword in normalized for keyword in _STORAGE_FALSE_POSITIVE_KEYWORDS):
                    continue
                if "server" in normalized and not has_core_storage:
                    continue
                if not has_core_storage:
                    continue
                return product_type
            if product_type == "Cable":
                has_explicit_cable_name = any(keyword in normalized_product_name for keyword in _CABLE_NAME_KEYWORDS)
                if any(keyword in normalized for keyword in _CABLE_EXCLUDED_KEYWORDS):
                    continue
                if has_compute_profile and not has_explicit_cable_name:
                    continue
                if any(keyword in normalized for keyword in _CABLE_FALSE_POSITIVE_KEYWORDS) and not has_explicit_cable_name:
                    continue
                cable_core_tokens = (
                    "cable",
                    "cord",
                    "cat6",
                    "cat6a",
                    "fiber optic",
                    "fibre",
                    "connector",
                    "rj45",
                    "hdmi",
                    "displayport",
                    "vga",
                    "usb cable",
                )
                if any(token in matched_scope for token in cable_core_tokens) or (
                    has_explicit_cable_name and any(token in normalized for token in cable_core_tokens)
                ):
                    return product_type
                continue
            if product_type == "Network switch":
                if "switch" in matched_scope and any(
                    token in matched_scope for token in ("ethernet", "network", "port", "l2", "l3")
                ):
                    return product_type
                if "network switch" in matched_scope or "managed switch" in matched_scope:
                    return product_type
                continue
            return product_type
    return None


def infer_datasheet_product_type(
    text: str,
    *,
    product_name: str = "",
    category: str | None = None,
) -> str | None:
    return _infer_product_type(
        text,
        product_name=product_name,
        category=category,
    )


def _parse_index_entries(raw_bytes: bytes, *, max_entries: int | None = None) -> list[_IndexEntry]:
    stream = _open_payload_stream(raw_bytes)
    prefix = _read_text_prefix(stream)
    if not prefix:
        return []
    stripped = prefix.lstrip()
    if not stripped:
        return []
    try:
        stream.seek(0)
    except (AttributeError, OSError):
        return []
    if stripped[0] == "<":
        return _parse_index_xml_stream(stream, max_entries=max_entries)
    return _parse_index_csv_stream(stream, max_entries=max_entries)


def _parse_index_xml_stream(stream, *, max_entries: int | None = None) -> list[_IndexEntry]:
    try:
        iterator = ElementTree.iterparse(stream, events=("end",))
    except ElementTree.ParseError:
        return []
    output: list[_IndexEntry] = []
    output_tail = deque(maxlen=max_entries) if max_entries is not None else None
    try:
        for _, node in iterator:
            local = _local_name(node.tag).lower()
            if local not in {"file", "product"}:
                node.clear()
                continue
            path = _pick_attr(node, ("path", "Path", "file", "File", "url", "URL")) or ""
            if not path:
                node.clear()
                continue
            entry = _IndexEntry(
                path=path.strip(),
                product_id=_pick_attr(
                    node,
                    ("prod_id", "Product_ID", "product_id", "ID", "icecat_id", "Icecat_ID"),
                ),
                category_hint=_pick_attr(node, ("catname", "category", "CategoryName", "category_name")),
                brand_hint=_pick_attr(node, ("brand", "supplier", "BrandName", "supplier_name")),
                product_name_hint=_pick_attr(node, ("model_name", "name", "product_name", "ProductName")),
            )
            if output_tail is not None:
                output_tail.append(entry)
            else:
                output.append(entry)
            node.clear()
    except ElementTree.ParseError:
        if output_tail is not None:
            return list(output_tail)
        return output
    if output_tail is not None:
        return list(output_tail)
    return output


def _parse_index_csv_stream(stream, *, max_entries: int | None = None) -> list[_IndexEntry]:
    rows: list[_IndexEntry] = []
    rows_tail = deque(maxlen=max_entries) if max_entries is not None else None
    text_stream = io.TextIOWrapper(stream, encoding="utf-8", errors="replace", newline="")
    reader = csv.DictReader(text_stream)
    for row in reader:
        if not isinstance(row, dict):
            continue
        path = _pick_from_dict(row, ("path", "Path", "file", "File", "url", "URL", "xml"))
        if not path:
            continue
        entry = _IndexEntry(
            path=path.strip(),
            product_id=_pick_from_dict(
                row,
                ("prod_id", "product_id", "Product_ID", "ID", "icecat_id", "Icecat_ID"),
            ),
            category_hint=_pick_from_dict(row, ("catname", "category", "category_name", "CategoryName")),
            brand_hint=_pick_from_dict(row, ("brand", "supplier", "supplier_name", "BrandName")),
            product_name_hint=_pick_from_dict(row, ("model_name", "name", "product_name", "ProductName")),
        )
        if rows_tail is not None:
            rows_tail.append(entry)
        else:
            rows.append(entry)
    if rows_tail is not None:
        return list(rows_tail)
    return rows


def _pick_from_dict(row: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        if key in row and row[key] not in (None, ""):
            value = _normalize_text(row[key])
            if value:
                return value
    return ""


def _resolve_product_url(*, entry_path: str, index_base_url: str, language: str) -> str:
    normalized_entry_path = (entry_path or "").strip()
    if not normalized_entry_path:
        return ""
    if normalized_entry_path.startswith(("http://", "https://")):
        return normalized_entry_path
    base_parsed = urllib.parse.urlparse(index_base_url)
    root_url = f"{base_parsed.scheme}://{base_parsed.netloc}/" if base_parsed.scheme and base_parsed.netloc else index_base_url
    normalized_entry_path_slash = normalized_entry_path.lstrip("/")
    if normalized_entry_path_slash.startswith("export/"):
        return urllib.parse.urljoin(root_url, normalized_entry_path_slash)
    if normalized_entry_path.startswith("/"):
        return urllib.parse.urljoin(root_url, normalized_entry_path)
    return urllib.parse.urljoin(index_base_url, normalized_entry_path)


def _resolve_index_base_url(*, index_source: str, language: str) -> str:
    normalized_source = (index_source or "").strip()
    if normalized_source.startswith(("http://", "https://")):
        return normalized_source.rsplit("/", 1)[0] + "/"
    return ICECAT_DEFAULT_PRODUCT_BASE_URL_TEMPLATE.format(language=language)


def _read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
    if source.startswith(("http://", "https://")):
        return _fetch_bytes(url=source, headers=headers, timeout_seconds=timeout_seconds)
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"Icecat index source not found: {path}")
    return path.read_bytes()


def _read_source_bytes_with_cache(
    *,
    source: str,
    headers: dict[str, str],
    timeout_seconds: int,
    cache_dir: Path | None,
    cache_enabled: bool,
    ttl_seconds: int,
) -> tuple[bytes, bool, Path | None]:
    if not source.startswith(("http://", "https://")) or not cache_enabled or cache_dir is None:
        return _read_source_bytes(source=source, headers=headers, timeout_seconds=timeout_seconds), False, None
    cache_path = cache_dir / f"{_stable_cache_key(source)}.bin"
    if _is_cache_fresh(cache_path, ttl_seconds=ttl_seconds):
        try:
            return cache_path.read_bytes(), True, cache_path
        except OSError:
            pass
    payload = _read_source_bytes(source=source, headers=headers, timeout_seconds=timeout_seconds)
    _write_bytes_atomic(cache_path, payload)
    return payload, False, cache_path


def _should_refresh_suspicious_index_cache(
    *,
    source: str,
    index_bytes: bytes,
    entries: list[_IndexEntry],
) -> bool:
    normalized_source = (source or "").strip().lower()
    if not normalized_source.startswith(("http://", "https://")):
        return False
    if not normalized_source.endswith("files.index.xml.gz"):
        return False
    if len(index_bytes) < ICECAT_REMOTE_INDEX_MIN_CACHE_BYTES:
        return True
    return len(entries) < 10


def _fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
    request = urllib.request.Request(url, headers=headers)
    effective_timeout = max(5, int(timeout_seconds))
    try:
        with urllib.request.urlopen(request, timeout=effective_timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        message = f"Icecat request failed with HTTP {exc.code}"
        detail = _extract_error_message(body)
        if detail:
            message = f"{message}: {detail}"
        raise RuntimeError(message) from exc
    except http.client.RemoteDisconnected as exc:
        raise RuntimeError("Icecat remote closed connection without response") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise RuntimeError(f"Icecat request timed out after {effective_timeout}s") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Icecat request failed: {exc.reason}") from exc


def _ensure_cache_dir(path: str | Path | None) -> Path | None:
    if path is None:
        return None
    cache_path = Path(path)
    cache_path.mkdir(parents=True, exist_ok=True)
    return cache_path


def _stable_cache_key(value: str) -> str:
    normalized = (value or "").strip().encode("utf-8", errors="ignore")
    return hashlib.sha1(normalized).hexdigest()


def _is_cache_fresh(path: Path, *, ttl_seconds: int) -> bool:
    if not path.exists() or ttl_seconds <= 0:
        return False
    try:
        age_seconds = max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return False
    return age_seconds <= float(ttl_seconds)


def _product_cache_path(*, product_url: str, cache_dir: Path | None) -> Path | None:
    if cache_dir is None:
        return None
    return cache_dir / f"{_stable_cache_key(product_url)}.json"


def _load_cached_parsed_product(*, product_url: str, cache_dir: Path | None) -> _ParsedProduct | None:
    cache_path = _product_cache_path(product_url=product_url, cache_dir=cache_dir)
    if cache_path is None or not cache_path.exists():
        return None
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if int(payload.get("version", 0) or 0) != ICECAT_PRODUCT_CACHE_VERSION:
        return None
    product_id = _normalize_text(payload.get("product_id"))
    product_name = _normalize_text(payload.get("product_name"))
    datasheet_url = _normalize_text(payload.get("datasheet_url"))
    spec_text = _normalize_text(payload.get("spec_text"))
    if not product_id or not product_name or not datasheet_url or not spec_text:
        return None
    return _ParsedProduct(
        product_id=product_id,
        product_name=product_name,
        brand=_normalize_text(payload.get("brand")) or None,
        category=_normalize_text(payload.get("category")) or None,
        datasheet_url=datasheet_url,
        spec_text=spec_text,
    )


def _store_cached_parsed_product(
    *,
    product_url: str,
    parsed_product: _ParsedProduct,
    cache_dir: Path | None,
) -> bool:
    cache_path = _product_cache_path(product_url=product_url, cache_dir=cache_dir)
    if cache_path is None:
        return False
    payload = json.dumps(
        {
            "version": ICECAT_PRODUCT_CACHE_VERSION,
            "product_id": parsed_product.product_id,
            "product_name": parsed_product.product_name,
            "brand": parsed_product.brand,
            "category": parsed_product.category,
            "datasheet_url": parsed_product.datasheet_url,
            "spec_text": parsed_product.spec_text,
        },
        ensure_ascii=True,
    )
    try:
        _write_text_atomic(cache_path, payload)
    except OSError:
        return False
    return True


def _write_bytes_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f"{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        Path(temp_name).replace(path)
    except Exception:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _write_text_atomic(path: Path, text: str) -> None:
    _write_bytes_atomic(path, text.encode("utf-8"))


def _extract_error_message(text: str) -> str:
    stripped = (text or "").strip()
    if not stripped:
        return ""
    try:
        payload = json.loads(stripped)
        if isinstance(payload, dict):
            for key in ("message", "error", "detail"):
                value = _normalize_text(payload.get(key))
                if value:
                    return value
            return _normalize_text(json.dumps(payload, ensure_ascii=True))
    except json.JSONDecodeError:
        pass
    compact = _TEXT_COMPACT_PATTERN.sub(" ", stripped)
    return compact[:240]


def _build_headers(*, username: str | None, password: str | None) -> dict[str, str]:
    headers = {"User-Agent": "tbmt-hardware-crawler/0.1"}
    normalized_username = (username or "").strip()
    normalized_password = (password or "").strip()
    if normalized_username and normalized_password:
        token = base64.b64encode(f"{normalized_username}:{normalized_password}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    return headers


def _decode_maybe_gzip(raw_bytes: bytes) -> str:
    if not raw_bytes:
        return ""
    payload = raw_bytes
    if len(payload) >= 2 and payload[0] == 0x1F and payload[1] == 0x8B:
        try:
            payload = gzip.decompress(payload)
        except OSError:
            return ""
    return payload.decode("utf-8", errors="replace")


def _open_payload_stream(raw_bytes: bytes):
    payload = io.BytesIO(raw_bytes)
    if len(raw_bytes) >= 2 and raw_bytes[0] == 0x1F and raw_bytes[1] == 0x8B:
        return gzip.GzipFile(fileobj=payload, mode="rb")
    return payload


def _read_text_prefix(stream, size: int = 4096) -> str:
    data = stream.read(max(1, int(size)))
    if not data:
        return ""
    if isinstance(data, str):
        return _normalize_text(data)
    return data.decode("utf-8", errors="replace")


def _entry_matches_keywords(entry: _IndexEntry, keywords: tuple[str, ...]) -> bool:
    haystack = " ".join(
        value
        for value in (
            entry.path,
            entry.category_hint or "",
            entry.brand_hint or "",
            entry.product_name_hint or "",
        )
        if value
    ).lower()
    return any(keyword in haystack for keyword in keywords)


def _entry_supports_keyword_prefilter(entry: _IndexEntry) -> bool:
    if entry.category_hint or entry.brand_hint or entry.product_name_hint:
        return True
    basename = entry.path.strip().rsplit("/", 1)[-1]
    if "." in basename:
        basename = basename.rsplit(".", 1)[0]
    if not basename:
        return False
    # Most Icecat XML index rows are numeric IDs (e.g. 1399.xml), which cannot be keyword-filtered.
    return not basename.isdigit()


def _parsed_item_matches_keywords(item: _ParsedProduct, keywords: tuple[str, ...]) -> bool:
    if not keywords:
        return True
    haystack = " ".join(
        value
        for value in (
            item.product_name,
            item.brand or "",
            item.category or "",
            item.spec_text,
        )
        if value
    ).lower()
    return any(keyword in haystack for keyword in keywords)


def _is_excluded_non_device_offer(item: _ParsedProduct, *, product_type: str) -> bool:
    haystack = " ".join(
        value
        for value in (
            item.product_name,
            item.brand or "",
            item.category or "",
            item.spec_text,
            item.datasheet_url,
        )
        if value
    ).lower()
    if any(keyword in haystack for keyword in _NON_DEVICE_OFFER_KEYWORDS):
        return True

    if product_type == "Monitor":
        if any(keyword in haystack for keyword in _MONITOR_NON_DEVICE_KEYWORDS):
            return True
        if any(keyword in haystack for keyword in _MONITOR_SPARE_PART_KEYWORDS):
            return True
    if product_type == "Server":
        if any(keyword in haystack for keyword in _SERVER_NON_DEVICE_KEYWORDS):
            return True
    if product_type == "Computer":
        if any(keyword in haystack for keyword in _COMPUTER_NON_DEVICE_KEYWORDS):
            return True
    if product_type in {"Video converter", "Media converter"}:
        if any(keyword in haystack for keyword in _VIDEO_CONVERTER_FALSE_POSITIVE_KEYWORDS):
            return True
    return False


def _pick_attr(node: ElementTree.Element, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = node.attrib.get(key)
        normalized = _normalize_text(value)
        if normalized:
            return normalized
    return ""


def _pick_attr_values(node: ElementTree.Element, keys: tuple[str, ...]) -> list[str]:
    output: list[str] = []
    for key in keys:
        value = _normalize_text(node.attrib.get(key))
        if value:
            output.append(value)
    return output


def _normalize_text(value) -> str:
    if value is None:
        return ""
    return _TEXT_COMPACT_PATTERN.sub(" ", str(value)).strip()


def _extract_prefixed_line(text: str, prefix: str) -> str:
    normalized_prefix = _normalize_text(prefix).lower()
    for line in (text or "").splitlines():
        compact = _normalize_text(line)
        if not compact:
            continue
        lowered = compact.lower()
        if not lowered.startswith(normalized_prefix):
            continue
        return _normalize_text(compact[len(normalized_prefix) :]).lower()
    return ""


def _local_name(tag: str) -> str:
    if "}" not in tag:
        return tag
    return tag.split("}", 1)[1]


def _choose_best_candidate(candidates: list[str], *, prefer_long: bool = False) -> str:
    cleaned = [value for value in (_normalize_text(item) for item in candidates) if value]
    if not cleaned:
        return ""
    if prefer_long:
        cleaned.sort(key=len, reverse=True)
        return cleaned[0]
    cleaned.sort(key=lambda value: (len(value) < 3, len(value)))
    return cleaned[-1]


def _choose_first_candidate(candidates: list[str], *, min_length: int = 1) -> str:
    cleaned = [value for value in (_normalize_text(item) for item in candidates) if value]
    if not cleaned:
        return ""
    threshold = max(1, int(min_length))
    for value in cleaned:
        if len(value) >= threshold:
            return value
    return cleaned[0]


def _choose_best_brand_candidate(candidates: list[str], *, product_name: str = "") -> str:
    cleaned = [value for value in (_normalize_text(item) for item in candidates) if value]
    if not cleaned:
        return ""
    candidate_counts: dict[str, int] = {}
    candidate_first_index: dict[str, int] = {}
    for value in cleaned:
        candidate_counts[value] = candidate_counts.get(value, 0) + 1
        if value not in candidate_first_index:
            candidate_first_index[value] = len(candidate_first_index)

    normalized_product_name = _normalize_text(product_name).lower()

    def score(value: str) -> tuple[int, int, int, int, int]:
        lowered = value.lower()
        starts_with = 1
        contains_word = 1
        if normalized_product_name:
            starts_with = 0 if normalized_product_name.startswith(f"{lowered} ") or normalized_product_name == lowered else 1
            contains_word = 0 if re.search(rf"\b{re.escape(lowered)}\b", normalized_product_name) else 1
        return (
            starts_with,
            contains_word,
            -candidate_counts[value],
            candidate_first_index[value],
            len(value),
        )

    ranked = sorted(candidate_counts.keys(), key=score)
    return ranked[0]


def _find_first_node(root: ElementTree.Element, local_names: tuple[str, ...]) -> ElementTree.Element | None:
    wanted = {name.lower() for name in local_names}
    if _local_name(root.tag).lower() in wanted:
        return root
    for node in root.iter():
        if _local_name(node.tag).lower() in wanted:
            return node
    return None


def _extract_entry_numeric_id(entry: _IndexEntry) -> int | None:
    candidates = [entry.product_id or ""]
    basename = entry.path.strip().rsplit("/", 1)[-1]
    if "." in basename:
        basename = basename.rsplit(".", 1)[0]
    candidates.append(basename)
    for candidate in candidates:
        normalized = _normalize_text(candidate)
        if normalized.isdigit():
            try:
                return int(normalized)
            except ValueError:
                continue
    return None


def _prioritize_recent_index_entries(entries: list[_IndexEntry]) -> list[_IndexEntry]:
    if not entries:
        return entries
    scored: list[tuple[int, int, _IndexEntry]] = []
    numeric_count = 0
    for index, entry in enumerate(entries):
        numeric_id = _extract_entry_numeric_id(entry)
        if numeric_id is None:
            scored.append((1, index, entry))
            continue
        numeric_count += 1
        scored.append((0, -numeric_id, entry))
    if numeric_count < max(1, len(entries) // 2):
        return entries
    scored.sort(key=lambda row: (row[0], row[1]))
    return [entry for _, _, entry in scored]


def _pick_preferred_datasheet_url(
    candidates: list[str],
    *,
    product_id: str,
    preferred_language: str,
) -> str:
    unique: list[str] = []
    seen: set[str] = set()
    for raw in candidates:
        candidate = _normalize_text(raw)
        if not candidate.startswith(("http://", "https://")):
            continue
        if not _is_supported_datasheet_candidate(candidate):
            continue
        canonical = _canonicalize_datasheet_url(
            candidate,
            product_id=product_id,
            preferred_language=preferred_language,
        )
        key = canonical.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(canonical)
    if not unique:
        return ""
    ranked = sorted(unique, key=_datasheet_url_rank)
    return ranked[0]


def _is_supported_datasheet_candidate(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    if host.endswith("icecat.biz") and path == "/rest/product-pdf":
        return True
    if any(
        path.endswith(extension)
        for extension in (
            ".mp4",
            ".mov",
            ".avi",
            ".wmv",
            ".mkv",
            ".webm",
            ".mp3",
            ".wav",
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".webp",
            ".bmp",
            ".svg",
            ".zip",
        )
    ):
        return False
    return True


def _datasheet_url_rank(url: str) -> tuple[int, int, int]:
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    scheme_rank = 0 if parsed.scheme.lower() == "https" else 1
    if host.endswith("icecat.biz") and path == "/rest/product-pdf":
        host_rank = 0
    elif host == "coc.icecat.biz":
        host_rank = 1
    elif host.endswith("icecat.biz"):
        host_rank = 2
    elif path.endswith(".pdf"):
        host_rank = 3
    else:
        host_rank = 4
    return (host_rank, scheme_rank, len(path))


def _canonicalize_datasheet_url(url: str, *, product_id: str, preferred_language: str) -> str:
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    if host.endswith("icecat.biz") and path == "/rest/product-pdf":
        query_map = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        resolved_product_id = _choose_first_candidate(
            query_map.get("productId", []) + query_map.get("productid", []) + [product_id],
            min_length=1,
        )
        resolved_language = _choose_first_candidate(
            query_map.get("lang", []) + query_map.get("language", []) + [preferred_language],
            min_length=1,
        )
        if not resolved_product_id:
            return urllib.parse.urlunparse(
                (
                    parsed.scheme or "https",
                    parsed.netloc,
                    parsed.path,
                    parsed.params,
                    parsed.query,
                    parsed.fragment,
                )
            )
        normalized_query = urllib.parse.urlencode(
            [
                ("productId", resolved_product_id),
                ("lang", resolved_language.lower()),
            ]
        )
        return urllib.parse.urlunparse(("https", "icecat.biz", "/rest/product-pdf", "", normalized_query, ""))
    return urllib.parse.urlunparse(
        (
            parsed.scheme or "https",
            parsed.netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )


def _build_icecat_product_pdf_url(*, product_id: str, language: str) -> str:
    normalized_id = _normalize_text(product_id)
    if not normalized_id:
        return ""
    normalized_language = (_normalize_text(language) or "en").lower()
    query = urllib.parse.urlencode([("productId", normalized_id), ("lang", normalized_language)])
    return urllib.parse.urlunparse(("https", "icecat.biz", "/rest/product-pdf", "", query, ""))
