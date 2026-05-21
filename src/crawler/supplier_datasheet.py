from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from collections import deque
import html
import inspect
import json
from pathlib import Path
import re
import threading
import time
import urllib.parse

from src.crawler.anti_detection import build_session_profile, chromium_launch_args, random_delay_ms
from src.crawler.supplier_discovery import (
    DIRECT_PDF_DISCOVERY_STRATEGY_NAME,
    SupplierDiscoveryRequest,
    SupplierDiscoveryResult,
    SupplierDiscoveryStrategy,
    build_supplier_discovery_strategy_registry,
)


SUPPLIER_HOMEPAGES: dict[str, str] = {
    "Axis": "https://www.axis.com/",
    "Hikvision": "https://www.hikvision.com/",
    "Dahua": "https://www.dahuatech.com/",
    "Bosch": "https://www.boschsecurity.com/",
    "Hanwha Vision": "https://hanwhavision.com/",
    "Cisco": "https://www.cisco.com/",
    "HPE Aruba": "https://www.arubanetworks.com/",
    "Juniper": "https://www.juniper.net/",
    "MikroTik": "https://mikrotik.com/",
    "Ruijie": "https://www.ruijienetworks.com/",
    "Dell": "https://www.dell.com/",
    "HPE": "https://www.hpe.com/",
    "Lenovo": "https://www.lenovo.com/",
    "Supermicro": "https://www.supermicro.com/",
    "Fujitsu": "https://www.fujitsu.com/",
    "LG": "https://www.lg.com/",
    "Samsung": "https://www.samsung.com/",
    "Sony": "https://www.sony.com/",
    "Panasonic": "https://www.panasonic.com/",
    "Seagate": "https://www.seagate.com/",
    "Western Digital": "https://www.westerndigital.com/",
    "Toshiba": "https://www.toshiba.com/",
    "Synology": "https://www.synology.com/",
    "QNAP": "https://www.qnap.com/",
    "CommScope": "https://www.commscope.com/",
    "Corning": "https://www.corning.com/",
    "Belden": "https://www.belden.com/",
    "Panduit": "https://www.panduit.com/",
    "Legrand": "https://www.legrand.com/",
    "APC": "https://www.apc.com/",
    "Rittal": "https://www.rittal.com/",
    "Schneider Electric": "https://www.se.com/",
    "Dintek": "https://www.dintek.com/",
    "Kramer": "https://www.kramerav.com/",
    "ATEN": "https://www.aten.com/",
    "Crestron": "https://www.crestron.com/",
    "WyreStorm": "https://www.wyrestorm.com/",
    "Aurora Multimedia": "https://www.auroramm.com/",
}
SUPPLIER_PRODUCT_TYPE_HOMEPAGES: dict[tuple[str, str], str] = {
    ("Server", "Lenovo"): "https://lenovopress.lenovo.com/",
    ("Server", "HPE"): "https://www.hpe.com/psnow/",
    ("Network switch", "HPE Aruba"): "https://www.hpe.com/psnow/",
    ("Monitor", "LG"): "https://www.lg.com/us/business/downloads",
    ("Monitor", "Samsung"): "https://www.samsung.com/us/support/computing/monitors/",
    ("Monitor", "Sony"): "https://pro.sony/ue_US/products/pro-displays",
}
SUPPLIER_PRODUCT_TYPE_REPO_ENTRYPOINTS: dict[tuple[str, str], tuple[str, ...]] = {
    (
        "Monitor",
        "LG",
    ): (
        "https://www.lg.com/us/business/downloads",
        "https://www.lg.com/us/business/commercial-display/resources-hub",
        "https://www.lg.com/us/business/commercial-displays",
    ),
    (
        "Monitor",
        "Samsung",
    ): (
        "https://www.samsung.com/us/support/computing/monitors/",
        "https://www.samsung.com/us/business/displays/",
        "https://www.samsung.com/us/support_sitemap.xml",
        "https://www.samsung.com/us/us-pd-b2b-sitemap.xml",
    ),
    (
        "Monitor",
        "Sony",
    ): (
        "https://pro.sony/ue_US/products/pro-displays",
    ),
}
SUPPLIER_PRODUCT_TYPE_ALLOWED_CRAWL_PREFIXES: dict[tuple[str, str], tuple[str, ...]] = {
    (
        "Monitor",
        "LG",
    ): (
        "https://www.lg.com/us/business/downloads",
        "https://www.lg.com/us/business/commercial-display/",
        "https://www.lg.com/us/business/commercial-displays",
        "https://solutions.lg.com/us/digital-signage",
        "https://solutions.lg.com/us/led-signage",
        "https://solutions.lg.com/us/video-wall",
        "https://solutions.lg.com/us/outdoor-displays",
        "https://solutions.lg.com/us/medical-monitors",
        "https://solutions.lg.com/us/surgical-monitors",
        "https://solutions.lg.com/us/clinical-review-monitors",
        "https://solutions.lg.com/us/diagnostic-monitors",
    ),
    (
        "Monitor",
        "Samsung",
    ): (
        "https://www.samsung.com/us/business/displays/",
        "https://www.samsung.com/us/business/computing/monitors/",
        "https://www.samsung.com/us/support/computing/monitors/",
    ),
    (
        "Monitor",
        "Sony",
    ): (
        "https://pro.sony/ue_US/products/pro-displays",
        "https://pro.sony/ue_US/products/monitors",
    ),
}
SUPPLIER_ADDITIONAL_DOCUMENT_DOMAINS: dict[str, tuple[str, ...]] = {
    "LG": ("media.us.lg.com", "solutions.lg.com"),
    "Samsung": ("image-us.samsung.com", "org.downloadcenter.samsung.com"),
    "Sony": ("sony.com", "pro.sony"),
    "Dahua": (
        "dahuasecurity.com",
        "materialfile.dahuasecurity.com",
        "material.dahuasecurity.com",
    ),
}
SUPPLIER_PRODUCT_TYPE_PRIMARY_QUERY_ONLY: set[tuple[str, str]] = {
    ("Server", "Lenovo"),
    ("Server", "HPE"),
    ("Server", "Dell"),
    ("Server", "Supermicro"),
    ("Server", "Fujitsu"),
    ("Monitor", "Samsung"),
    ("Monitor", "Sony"),
}
PRODUCT_TYPE_QUERY_ALIASES: dict[str, tuple[str, ...]] = {
    "Camera": ("ip camera", "network camera", "security camera"),
    "Network switch": ("managed switch", "ethernet switch", "poe switch"),
    "Server": ("rack server", "tower server", "server system"),
    "Computer": ("desktop", "workstation", "mini pc", "thin client", "all-in-one"),
    "Monitor": ("monitor", "display", "commercial display"),
    "Storage device": ("nas", "nvr", "dvr", "diskstation", "rackstation"),
    "Cable": ("fiber optic cable", "ethernet cable", "patch cable"),
    "Conduit": ("hdpe conduit", "corrugated conduit", "cable trunking"),
    "Fiber enclosure": ("optical distribution frame", "fiber patch panel", "fiber enclosure"),
    "Network cabinet": ("rack cabinet", "network cabinet"),
    "Media converter": ("media converter", "ethernet media converter", "fiber media converter"),
    "Video converter": ("video converter", "hdmi adapter", "media converter"),
}
# Dành cho các fallback crawl có chủ đích trong tương lai,
# khi một cặp `supplier + product_type` đã được xác nhận là có tài liệu hữu ích và đủ nhanh.
SEED_ONLY_CRAWL_FALLBACK_QUERIES: dict[str, str] = {}
SUPPLIER_PRODUCT_TYPE_CRAWL_FALLBACK_QUERIES: dict[tuple[str, str], str] = {
    ("Monitor", "LG"): "commercial display",
    ("Monitor", "Samsung"): "monitor",
    ("Monitor", "Sony"): "professional display",
}
SUPPLIER_PRODUCT_TYPE_FALLBACK_CRAWL_LIMITS: dict[tuple[str, str], int] = {
    ("Monitor", "LG"): 60,
    ("Monitor", "Samsung"): 30,
    ("Monitor", "Sony"): 60,
}
SUPPLIER_PRODUCT_TYPE_CRAWL_STALL_LIMITS: dict[tuple[str, str], int] = {
    ("Monitor", "LG"): 12,
    ("Monitor", "Samsung"): 8,
    ("Monitor", "Sony"): 12,
}
SUPPLIER_PRODUCT_TYPE_MAX_OUTPUT_URLS: dict[tuple[str, str], int] = {
    ("Monitor", "LG"): 80,
    ("Monitor", "Samsung"): 20,
    ("Monitor", "Sony"): 40,
}
SUPPLIER_PRODUCT_TYPE_FALLBACK_EXTRACT_PAGE_LIMITS: dict[tuple[str, str], int] = {
    ("Monitor", "LG"): 20,
    ("Monitor", "Samsung"): 8,
}
SUPPLIER_PRODUCT_TYPE_DENIED_CRAWL_PATH_FRAGMENTS: dict[tuple[str, str], tuple[str, ...]] = {
    (
        "Monitor",
        "LG",
    ): (
        "/support/",
        "/help-library/",
        "/announcements",
        "/announcements-detail/",
        "/discontinued",
        "/request-ra-service",
        "/request-swap-service",
        "/shop-with-an-agent",
        "/battery-embedded-product-chemistry-disclosure",
    ),
    (
        "Monitor",
        "Samsung",
    ): (
        "/displayses/",
    ),
}
SUPPLIER_PRODUCT_TYPE_DENIED_DATASHEET_URL_FRAGMENTS: dict[tuple[str, str], tuple[str, ...]] = {
    (
        "Monitor",
        "LG",
    ): (
        "gram",
        "chromebook",
        "projector",
        "probeam",
        "cloi",
        "servebot",
        "carrybot",
        "ops",
        "stb-",
        "stb_",
        "cruise-tv",
        "cruise_tvs",
        "thin_client",
    ),
}
SUPPLIER_PRODUCT_TYPE_DIRECT_DISCOVERY_ONLY: set[tuple[str, str]] = {
    ("Monitor", "Samsung"),
    ("Monitor", "Sony"),
}
SUPPLIER_PRODUCT_TYPE_DIRECT_DISCOVERY_MODEL_LIMITS: dict[tuple[str, str], int] = {
    ("Monitor", "Samsung"): 24,
}
SUPPLIER_PRODUCT_TYPE_DIRECT_DISCOVERY_WORKERS: dict[tuple[str, str], int] = {
    ("Monitor", "Samsung"): 6,
}
SAMSUNG_DOWNLOAD_CENTER_BASE_URL = "https://www.samsung.com/global/displaysolutions-download/?siteCode=us"
SAMSUNG_DOWNLOAD_CENTER_API_BASE = "https://searchapi.samsung.com/v6/front/ebdc"
SAMSUNG_DOWNLOAD_CENTER_SITE_CODE = "us"
PRIMARY_DATASHEET_URL_PATTERNS = (
    re.compile(r"https?://lenovopress\.lenovo\.com/ds[0-9a-z_-]*\.pdf(?:$|[?#])", re.IGNORECASE),
    re.compile(r"https?://pro\.sony/[^/]+/pdf/products/pro-displays/[^/?#]+(?:$|[?#])", re.IGNORECASE),
)

SEARCH_INPUT_SELECTORS = (
    "input[type='search']",
    "input[name*='search' i]",
    "input[name='q' i]",
    "input[id*='search' i]",
    "input[placeholder*='search' i]",
    "input[placeholder*='keyword' i]",
    "input[aria-label*='search' i]",
)
SEARCH_BUTTON_SELECTORS = (
    "button[type='submit']",
    "button[aria-label*='search' i]",
    "button[class*='search' i]",
    "button:has-text('Search')",
)
DOWNLOAD_TRIGGER_SELECTORS = (
    "button:has-text('Datasheet')",
    "button:has-text('Data Sheet')",
    "button:has-text('Specification')",
    "button:has-text('Download')",
    "a:has-text('Datasheet')",
    "a:has-text('Data Sheet')",
    "a:has-text('Specification')",
    "a:has-text('Download')",
)

DOCUMENT_HINT_PATTERN = re.compile(r"(datasheet|data[-\s]?sheet|specification|\.pdf)", re.IGNORECASE)
PRODUCT_HINT_PATTERN = re.compile(r"(product|products|model|series|camera|switch|server|monitor|storage)", re.IGNORECASE)
SKIP_LINK_PATTERN = re.compile(r"^(javascript:|mailto:|tel:|#)", re.IGNORECASE)
PRIMARY_DATASHEET_HINT_PATTERN = re.compile(
    r"(datasheet|data[-_/ ]?sheet|spec[-_/ ]?sheet|technical[-_/ ]?data|technical[-_/ ]?spec|product[-_/ ]?spec)",
    re.IGNORECASE,
)
AUXILIARY_DOCUMENT_HINT_PATTERN = re.compile(
    r"(manual|user[-_/ ]?guide|quick[-_/ ]?start|warranty|certificate|certification|declaration|compliance|firmware|driver|how[-_/ ]?to|application[-_/ ]?note|release[-_/ ]?note|brochure|flyer|catalog[-_/ ]?overview|whitepaper|case[-_/ ]?study)",
    re.IGNORECASE,
)
LANGUAGE_CODE_PATTERN = re.compile(r"(?<![a-z0-9])([a-z]{2})(?:[-_](?:[a-z]{2}))?(?![a-z0-9])", re.IGNORECASE)
KNOWN_LANGUAGE_CODES = {
    "ar",
    "cs",
    "da",
    "de",
    "el",
    "en",
    "es",
    "fi",
    "fr",
    "hu",
    "id",
    "it",
    "ja",
    "ko",
    "ms",
    "nl",
    "no",
    "pl",
    "pt",
    "ro",
    "ru",
    "sk",
    "sv",
    "th",
    "tr",
    "uk",
    "vi",
    "zh",
}
ALLOWED_SEED_LANGUAGE_CODES = {"en", "vi"}
NON_CRAWLABLE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".css",
    ".js",
    ".json",
    ".xml",
    ".zip",
    ".rar",
    ".7z",
    ".tar",
    ".gz",
    ".mp4",
    ".mp3",
    ".avi",
    ".mov",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
}
LOW_VALUE_PATH_PATTERN = re.compile(
    r"/(about|company|investor|news|blog|press|events|careers|contact|legal|privacy|cookies?|terms|sustainability|solutions)(/|$)",
    re.IGNORECASE,
)
HIGH_VALUE_PATH_PATTERN = re.compile(
    r"/(product|products|camera|switch|server|monitor|storage|datasheet|download|spec|support|resource|document)(/|$)",
    re.IGNORECASE,
)
HTML_URL_PATTERN = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)

STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'platform', { get: () => 'Win32' });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4] });
window.chrome = window.chrome || { runtime: {} };
"""


class SupplierDatasheetCrawler:
    def __init__(
        self,
        *,
        timeout_ms: int = 15000,
        headless: bool = True,
        max_result_links: int = 8,
        max_crawl_pages: int = 1200,
        min_action_delay_ms: int = 250,
        max_action_delay_ms: int = 1000,
        locale: str = "en-US",
        timezone_id: str = "UTC",
        stealth_enabled: bool = True,
        url_seeding_enabled: bool = True,
        url_seeding_source: str = "sitemap+cc",
        url_seeding_max_urls: int = 4000,
        url_seeding_live_check: bool = False,
        url_seeding_pattern: str = "*.pdf",
        seed_only_mode: bool = True,
        seed_cache_enabled: bool = False,
        seed_cache_file: str | None = None,
        logger=None,
    ) -> None:
        # Crawler này giữ toàn bộ policy chạy vendor-specific:
        # timeout, headless, pacing, seeding, cache và logger.
        self._timeout_ms = max(5000, int(timeout_ms))
        self._headless = bool(headless)
        self._max_result_links = max(1, int(max_result_links))
        self._max_crawl_pages = max(10, int(max_crawl_pages))
        self._min_action_delay_ms = max(80, int(min_action_delay_ms))
        self._max_action_delay_ms = max(self._min_action_delay_ms, int(max_action_delay_ms))
        self._locale = (locale or "en-US").strip() or "en-US"
        self._timezone_id = (timezone_id or "UTC").strip() or "UTC"
        self._stealth_enabled = bool(stealth_enabled)
        self._url_seeding_enabled = bool(url_seeding_enabled)
        self._url_seeding_source = (url_seeding_source or "sitemap+cc").strip() or "sitemap+cc"
        self._url_seeding_max_urls = max(1, int(url_seeding_max_urls))
        self._url_seeding_live_check = bool(url_seeding_live_check)
        self._url_seeding_pattern = (url_seeding_pattern or "*.pdf").strip() or "*.pdf"
        self._seed_only_mode = bool(seed_only_mode)
        self._seed_cache_enabled = bool(seed_cache_enabled)
        raw_seed_cache_file = (seed_cache_file or "").strip()
        self._seed_cache_file = Path(raw_seed_cache_file) if raw_seed_cache_file else Path("./tmp/supplier_seed_url_cache.txt")
        self._seed_cache_lock = threading.Lock()
        self._seed_url_cache: set[str] = set()
        self._logger = logger
        self._load_seed_url_cache()
        self._discovery_strategy_registry = self._build_discovery_strategy_registry()

    @staticmethod
    def _build_discovery_strategy_registry() -> dict[tuple[str, str] | str, tuple[SupplierDiscoveryStrategy, ...]]:
        # Mỗi vendor/product_type có thể đi theo một chuỗi strategy khác nhau.
        # Registry này gom toàn bộ strategy đã khai báo vào một chỗ.
        return build_supplier_discovery_strategy_registry()

    def _resolve_discovery_strategies(
        self,
        *,
        product_type: str | None,
        supplier: str | None,
    ) -> tuple[SupplierDiscoveryStrategy, ...]:
        # Chọn đúng chuỗi strategy theo cặp `product_type + supplier`,
        # nếu không có rule riêng thì rơi về default strategy set.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        resolved = self._discovery_strategy_registry.get((normalized_product_type, normalized_supplier))
        if resolved:
            return resolved
        return self._discovery_strategy_registry.get("__default__", ())

    def _run_discovery_strategies(
        self,
        *,
        product_type: str,
        supplier: str,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
        allowed_document_domains: tuple[str, ...],
    ) -> list[SupplierDiscoveryResult]:
        # Chạy từng strategy và ghép candidate URL lại theo thứ tự ưu tiên.
        # Nếu đã đủ URL thì dừng sớm để tránh crawl dư.
        request = SupplierDiscoveryRequest(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
            query=query,
            excluded_urls=set(excluded_urls or set()),
            max_results=max_results,
            allowed_document_domains=allowed_document_domains,
        )
        results: list[SupplierDiscoveryResult] = []
        merged_candidates: list[str] = []
        for strategy in self._resolve_discovery_strategies(product_type=product_type, supplier=supplier):
            self._log_info(
                "vendor_strategy_started",
                supplier=supplier,
                product_type=product_type,
                strategy_name=strategy.name,
                homepage=homepage,
                query=query,
            )
            started_at = time.monotonic()
            try:
                result = strategy.discover(crawler=self, request=request)
            except Exception as exc:
                self._log_info(
                    "vendor_strategy_failed",
                    supplier=supplier,
                    product_type=product_type,
                    strategy_name=strategy.name,
                    homepage=homepage,
                    query=query,
                    elapsed_seconds=round(time.monotonic() - started_at, 2),
                    error=str(exc),
                )
                continue
            elapsed_seconds = round(time.monotonic() - started_at, 2)
            result = result or SupplierDiscoveryResult(strategy_name=strategy.name)
            result.strategy_name = result.strategy_name or strategy.name
            if result.product_urls:
                self._log_info(
                    "vendor_product_links_found",
                    supplier=supplier,
                    product_type=product_type,
                    strategy_name=result.strategy_name,
                    product_count=len(result.product_urls),
                )
            if result.support_urls:
                self._log_info(
                    "vendor_support_links_found",
                    supplier=supplier,
                    product_type=product_type,
                    strategy_name=result.strategy_name,
                    support_count=len(result.support_urls),
                )
            if result.candidate_urls:
                self._log_info(
                    "vendor_public_docs_found",
                    supplier=supplier,
                    product_type=product_type,
                    strategy_name=result.strategy_name,
                    public_doc_count=len(result.candidate_urls),
                )
            self._log_info(
                "vendor_strategy_completed",
                supplier=supplier,
                product_type=product_type,
                strategy_name=result.strategy_name,
                homepage=homepage,
                query=query,
                elapsed_seconds=elapsed_seconds,
                candidate_count=len(result.candidate_urls),
                product_count=len(result.product_urls),
                support_count=len(result.support_urls),
                public_doc_count=len(result.candidate_urls),
            )
            results.append(result)
            merged_candidates = self._merge_urls(merged_candidates, result.candidate_urls)
            selected_candidates = self._select_output_urls(
                urls=merged_candidates,
                excluded_urls=excluded_urls,
                max_results=max_results,
            )
            if selected_candidates and bool((result.metadata or {}).get("terminal")):
                self._log_info(
                    "vendor_strategy_terminal_short_circuit",
                    supplier=supplier,
                    product_type=product_type,
                    strategy_name=result.strategy_name,
                    homepage=homepage,
                    query=query,
                    candidate_count=len(selected_candidates),
                    max_results=max_results,
                )
                break
            if len(selected_candidates) >= max(1, int(max_results)):
                break
        return results

    def search_datasheet(
        self,
        *,
        product_type: str,
        supplier_hints: tuple[str, ...] | list[str],
    ) -> str | None:
        urls = self.search_datasheets(
            product_type=product_type,
            supplier_hints=supplier_hints,
            excluded_urls=None,
            max_results=1,
        )
        if urls:
            return urls[0]
        return None

    def search_datasheets(
        self,
        *,
        product_type: str,
        supplier_hints: tuple[str, ...] | list[str],
        excluded_urls: set[str] | None = None,
        max_results: int | None = None,
    ) -> list[str]:
        # Public entrypoint: trả về danh sách datasheet URL đã được
        # sắp xếp và lọc theo `product_type` cùng supplier hints.
        queries = self._query_variants_for_product_type(product_type)
        if not queries:
            return []

        normalized_excluded = {
            self._normalize_compare_url(value)
            for value in (excluded_urls or set())
            if self._normalize_compare_url(value)
        }
        normalized_seen: set[str] = set()
        output: list[str] = []
        limit = max(1, int(max_results if max_results is not None else self._max_result_links))

        for supplier in tuple(supplier_hints or ()):
            homepage = self._homepage_for_supplier(product_type=product_type, supplier=supplier)
            if not homepage:
                continue
            supplier_queries = self._queries_for_supplier(
                product_type=product_type,
                supplier=supplier,
                queries=queries,
            )
            supplier_output_before = len(output)
            for query in supplier_queries:
                datasheet_urls = self._search_datasheets_for_supplier(
                    product_type=product_type,
                    supplier=supplier,
                    homepage=homepage,
                    query=query,
                    excluded_urls=normalized_excluded | normalized_seen,
                    max_results=limit - len(output),
                )
                if not datasheet_urls:
                    continue
                for datasheet_url in datasheet_urls:
                    normalized = self._normalize_compare_url(datasheet_url)
                    if not normalized or normalized in normalized_seen or normalized in normalized_excluded:
                        continue
                    normalized_seen.add(normalized)
                    output.append(datasheet_url)
                    if len(output) >= limit:
                        return output
            if len(output) == supplier_output_before:
                fallback_query = self._seed_only_crawl_fallback_query(
                    product_type=product_type,
                    supplier=supplier,
                    queries=supplier_queries,
                )
                if fallback_query:
                    datasheet_urls = self._search_datasheets_for_supplier(
                        product_type=product_type,
                        supplier=supplier,
                        homepage=homepage,
                        query=fallback_query,
                        excluded_urls=normalized_excluded | normalized_seen,
                        max_results=limit - len(output),
                        force_site_crawl=True,
                    )
                    for datasheet_url in datasheet_urls:
                        normalized = self._normalize_compare_url(datasheet_url)
                        if not normalized or normalized in normalized_seen or normalized in normalized_excluded:
                            continue
                        normalized_seen.add(normalized)
                        output.append(datasheet_url)
                        if len(output) >= limit:
                            return output
        return output

    @staticmethod
    def _query_variants_for_product_type(product_type: str | None) -> tuple[str, ...]:
        # Từ một product_type, sinh ra tập query gốc + alias để mở rộng khả năng tìm được datasheet.
        query = " ".join((product_type or "").split()).strip()
        if not query:
            return ()
        aliases = PRODUCT_TYPE_QUERY_ALIASES.get(query, ())
        seen: set[str] = set()
        output: list[str] = []
        for value in (query, *aliases):
            normalized = " ".join((value or "").split()).strip()
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            output.append(normalized)
        return tuple(output)

    @staticmethod
    def _homepage_for_supplier(*, product_type: str | None, supplier: str | None) -> str | None:
        # Ưu tiên homepage override theo cặp `product_type + supplier`,
        # nếu không có thì dùng homepage mặc định của supplier.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        if not normalized_supplier:
            return None
        override = SUPPLIER_PRODUCT_TYPE_HOMEPAGES.get((normalized_product_type, normalized_supplier))
        if override:
            return override
        return SUPPLIER_HOMEPAGES.get(normalized_supplier)

    @staticmethod
    def _seed_only_crawl_fallback_query(
        *,
        product_type: str | None,
        supplier: str | None = None,
        queries: tuple[str, ...] | list[str],
    ) -> str | None:
        # Một số vendor chỉ nên dừng ở seed/direct-discovery, không nên crawl site sâu.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        if SupplierDatasheetCrawler._should_skip_site_crawl_for_supplier(
            product_type=normalized_product_type,
            supplier=normalized_supplier,
        ):
            return None
        supplier_specific = SUPPLIER_PRODUCT_TYPE_CRAWL_FALLBACK_QUERIES.get(
            (normalized_product_type, normalized_supplier)
        )
        if supplier_specific:
            for query in queries:
                if query.lower() == supplier_specific.lower():
                    return query
            return supplier_specific
        preferred = SEED_ONLY_CRAWL_FALLBACK_QUERIES.get(normalized_product_type)
        if preferred:
            for query in queries:
                if query.lower() == preferred.lower():
                    return query
            return preferred
        return None

    @staticmethod
    def _queries_for_supplier(
        *,
        product_type: str | None,
        supplier: str | None,
        queries: tuple[str, ...] | list[str],
    ) -> tuple[str, ...]:
        # Một số vendor chỉ cần query chính, số khác cần thêm alias theo từng nhóm sản phẩm.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        if (normalized_product_type, normalized_supplier) in SUPPLIER_PRODUCT_TYPE_PRIMARY_QUERY_ONLY:
            return tuple(queries[:1])
        return tuple(queries)

    def _search_datasheet_for_supplier(
        self,
        *,
        product_type: str,
        supplier: str,
        homepage: str,
        query: str,
    ) -> str | None:
        # Helper đơn giản: lấy 1 URL datasheet đầu tiên nếu có.
        urls = self._search_datasheets_for_supplier(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
            query=query,
            excluded_urls=set(),
            max_results=1,
        )
        if urls:
            return urls[0]
        return None

    def _search_datasheets_for_supplier(
        self,
        *,
        product_type: str,
        supplier: str,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
        force_site_crawl: bool = False,
    ) -> list[str]:
        # Đây là nhánh điều phối chính cho một vendor:
        # seed URL -> direct discovery -> site crawl fallback -> cache kết quả.
        def cache_and_return(urls: list[str]) -> list[str]:
            self._cache_crawled_seed_urls(urls)
            return urls

        allowed_document_domains = self._allowed_document_domains_for_supplier(
            supplier=supplier,
            homepage=homepage,
        )
        strategy_results = self._run_discovery_strategies(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
            query=query,
            excluded_urls=excluded_urls,
            max_results=max_results,
            allowed_document_domains=allowed_document_domains,
        )
        seeded_candidates: list[str] = []
        direct_candidates: list[str] = []
        for result in strategy_results:
            if result.strategy_name == DIRECT_PDF_DISCOVERY_STRATEGY_NAME:
                seeded_candidates = self._merge_urls(seeded_candidates, result.candidate_urls)
            else:
                direct_candidates = self._merge_urls(direct_candidates, result.candidate_urls)
        if len(seeded_candidates) >= max(1, int(max_results)):
            self._log_info(
                "supplier_site_seed_short_circuit",
                supplier=supplier,
                homepage=homepage,
                query=query,
                seeded_count=len(seeded_candidates),
                max_results=max_results,
            )
            return cache_and_return(seeded_candidates)
        if len(direct_candidates) >= max(1, int(max_results)):
            self._log_info(
                "supplier_direct_discovery_short_circuit",
                supplier=supplier,
                homepage=homepage,
                query=query,
                discovered_count=len(direct_candidates),
                max_results=max_results,
            )
            return cache_and_return(direct_candidates)
        prevalidated_candidates = self._merge_urls(seeded_candidates, direct_candidates)
        if self._should_skip_site_crawl_for_supplier(product_type=product_type, supplier=supplier):
            self._log_info(
                "supplier_site_crawl_skipped",
                supplier=supplier,
                homepage=homepage,
                query=query,
                reason="direct_discovery_only",
                seeded_count=len(seeded_candidates),
                discovered_count=len(direct_candidates),
            )
            return cache_and_return(
                self._select_output_urls(
                    urls=prevalidated_candidates,
                    excluded_urls=excluded_urls,
                    max_results=max_results,
                )
            )
        if self._seed_only_mode and not force_site_crawl:
            self._log_info(
                "supplier_site_seed_only_mode",
                supplier=supplier,
                homepage=homepage,
                query=query,
                seeded_count=len(prevalidated_candidates),
                max_results=max_results,
            )
            return cache_and_return(
                self._select_output_urls(
                    urls=prevalidated_candidates,
                    excluded_urls=excluded_urls,
                    max_results=max_results,
                )
            )
        if self._seed_only_mode and force_site_crawl:
            fallback_crawl_limit = self._fallback_crawl_limit_for_supplier(
                product_type=product_type,
                supplier=supplier,
                max_results=max_results,
                max_crawl_pages=self._max_crawl_pages,
            )
            self._log_info(
                "supplier_site_seed_miss_crawl_fallback",
                supplier=supplier,
                homepage=homepage,
                query=query,
                seeded_count=len(seeded_candidates),
                max_results=max_results,
                fallback_crawl_limit=fallback_crawl_limit,
            )
        else:
            fallback_crawl_limit = None

        if self._is_running_in_event_loop():
            progress_state: dict[str, object] = {
                "stage": "queued",
                "supplier": supplier,
                "homepage": homepage,
                "query": query,
                "max_results": max_results,
                "seeded_candidate_count": len(seeded_candidates),
                "seeded_candidates": seeded_candidates,
            }
            # Playwright Sync API cannot run directly inside an active asyncio loop.
            output = self._run_in_thread(
                self._search_datasheets_on_supplier_site,
                product_type=product_type,
                supplier=supplier,
                homepage=homepage,
                query=query,
                excluded_urls=excluded_urls,
                max_results=max_results,
                allowed_document_domains=allowed_document_domains,
                seeded_candidates=seeded_candidates,
                crawl_limit_override=fallback_crawl_limit,
                progress_state=progress_state,
            )
            if output:
                return cache_and_return(
                    self._select_output_urls(
                        urls=self._merge_urls(prevalidated_candidates, output),
                        excluded_urls=excluded_urls,
                        max_results=max_results,
                    )
                )
            return cache_and_return(
                self._select_output_urls(
                    urls=prevalidated_candidates,
                    excluded_urls=excluded_urls,
                    max_results=max_results,
                )
            )

        output = self._search_datasheets_on_supplier_site(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
            query=query,
            excluded_urls=excluded_urls,
            max_results=max_results,
            allowed_document_domains=allowed_document_domains,
            seeded_candidates=seeded_candidates,
            crawl_limit_override=fallback_crawl_limit,
        )
        if output:
            return cache_and_return(
                self._select_output_urls(
                    urls=self._merge_urls(prevalidated_candidates, output),
                    excluded_urls=excluded_urls,
                    max_results=max_results,
                )
            )
        return cache_and_return(
            self._select_output_urls(
                urls=prevalidated_candidates,
                excluded_urls=excluded_urls,
                max_results=max_results,
            )
        )

    def _search_datasheet_on_supplier_site(
        self,
        *,
        product_type: str,
        supplier: str,
        homepage: str,
        query: str,
    ) -> str | None:
        allowed_document_domains = self._allowed_document_domains_for_supplier(
            supplier=supplier,
            homepage=homepage,
        )
        urls = self._search_datasheets_on_supplier_site(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
            query=query,
            excluded_urls=set(),
            max_results=1,
            allowed_document_domains=allowed_document_domains,
        )
        if urls:
            return urls[0]
        return None

    def _search_datasheets_on_supplier_site(
        self,
        *,
        product_type: str,
        supplier: str,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
        allowed_document_domains: tuple[str, ...],
        seeded_candidates: list[str] | None = None,
        crawl_limit_override: int | None = None,
        progress_state: dict[str, object] | None = None,
    ) -> list[str]:
        # Nhánh Playwright nặng nhất: mở homepage/vendor page, xử lý popup,
        # crawl theo prefix cho phép, rồi rút ra datasheet candidate.
        self._update_progress(
            progress_state,
            stage="init",
            supplier=supplier,
            homepage=homepage,
            query=query,
            max_results=max_results,
            max_crawl_pages=self._max_crawl_pages,
        )
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover - depends on optional runtime setup
            self._update_progress(progress_state, stage="playwright_import_failed", error=str(exc))
            self._log_info(
                "supplier_site_search_unavailable",
                supplier=supplier,
                homepage=homepage,
                error=str(exc),
            )
            return []

        supplier_domain = self._extract_domain(homepage)
        if not supplier_domain:
            self._update_progress(progress_state, stage="invalid_supplier_domain")
            return []
        allowed_crawl_prefixes = self._allowed_crawl_prefixes_for_supplier(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
        )

        try:
            self._update_progress(progress_state, stage="launch_playwright")
            with sync_playwright() as playwright:
                session_profile = build_session_profile(
                    locale=self._locale,
                    timezone_id=self._timezone_id,
                )
                self._update_progress(progress_state, stage="launch_browser")
                browser = playwright.chromium.launch(
                    headless=self._headless,
                    args=chromium_launch_args(),
                )
                context_options = {"ignore_https_errors": True}
                if self._stealth_enabled:
                    context_options.update(
                        user_agent=session_profile.user_agent,
                        viewport=session_profile.viewport,
                        locale=session_profile.locale,
                        timezone_id=session_profile.timezone_id,
                    )
                context = browser.new_context(**context_options)
                if self._stealth_enabled:
                    try:
                        context.add_init_script(STEALTH_INIT_SCRIPT)
                    except Exception:
                        pass
                    try:
                        context.set_extra_http_headers({"Accept-Language": "en-US,en;q=0.9"})
                    except Exception:
                        pass
                page = context.new_page()
                try:
                    self._update_progress(progress_state, stage="open_homepage")
                    page.set_default_timeout(self._timeout_ms)
                    page.goto(homepage, wait_until="domcontentloaded")
                    self._wait_after_action(page, min_delay_ms=120, max_delay_ms=420)
                    self._dismiss_popups(page)
                    per_call_limit = self._max_output_urls_for_supplier(
                        product_type=product_type,
                        supplier=supplier,
                        max_results=max_results,
                    )
                    if crawl_limit_override is not None:
                        crawl_limit = max(5, int(crawl_limit_override))
                    else:
                        crawl_limit = min(self._max_crawl_pages, max(40, per_call_limit * 20))
                    self._update_progress(
                        progress_state,
                        stage="crawl_site",
                        per_call_limit=per_call_limit,
                        crawl_limit=crawl_limit,
                        allowed_crawl_prefixes=allowed_crawl_prefixes,
                    )
                    if seeded_candidates is None:
                        seeded_candidates = self._seed_datasheet_urls(
                            product_type=product_type,
                            supplier=supplier,
                            homepage=homepage,
                            supplier_domain=supplier_domain,
                            allowed_document_domains=allowed_document_domains,
                            query=query,
                            progress_state=progress_state,
                        )
                    seeded_candidates = self._select_output_urls(
                        urls=seeded_candidates,
                        excluded_urls=excluded_urls,
                        max_results=per_call_limit,
                    )
                    self._update_progress(
                        progress_state,
                        seeded_candidate_count=len(seeded_candidates),
                        seeded_candidates=seeded_candidates,
                    )
                    if len(seeded_candidates) >= per_call_limit:
                        self._update_progress(
                            progress_state,
                            stage="seed_short_circuit",
                            output_count=len(seeded_candidates),
                            datasheet_candidate_count=len(seeded_candidates),
                        )
                        self._log_info(
                            "supplier_site_seed_short_circuit",
                            supplier=supplier,
                            homepage=homepage,
                            query=query,
                            seeded_count=len(seeded_candidates),
                            max_results=per_call_limit,
                        )
                        return seeded_candidates
                    crawled_urls, datasheet_candidates = self._crawl_all_site_urls(
                        context=context,
                        product_type=product_type,
                        supplier=supplier,
                        start_urls=self._crawl_entrypoints_for_supplier(
                            product_type=product_type,
                            supplier=supplier,
                            homepage=homepage,
                        ),
                        supplier_domain=supplier_domain,
                        allowed_document_domains=allowed_document_domains,
                        allowed_crawl_prefixes=allowed_crawl_prefixes,
                        query=query,
                        max_pages=crawl_limit,
                        progress_state=progress_state,
                    )
                    combined_candidates = self._merge_urls(seeded_candidates, datasheet_candidates)
                    primary_candidates = self._filter_primary_datasheet_urls(combined_candidates)
                    primary_candidates = self._filter_datasheet_urls_for_supplier(
                        urls=primary_candidates,
                        product_type=product_type,
                        supplier=supplier,
                    )
                    self._update_progress(
                        progress_state,
                        stage="rank_candidates",
                        crawled_urls=len(crawled_urls),
                        datasheet_candidate_count=len(primary_candidates),
                    )

                    prioritized_candidates = self._sort_urls_by_query_relevance(
                        urls=primary_candidates,
                        query=query,
                    )
                    output: list[str] = []
                    seen: set[str] = set()
                    for datasheet_url in prioritized_candidates:
                        normalized = self._normalize_compare_url(datasheet_url)
                        if not normalized or normalized in seen or normalized in excluded_urls:
                            continue
                        seen.add(normalized)
                        output.append(datasheet_url)
                        if len(output) >= per_call_limit:
                            break

                    if len(output) < per_call_limit:
                        self._update_progress(progress_state, stage="fallback_extract")
                        # Fallback pass: inspect crawled pages to reveal hidden datasheet links.
                        fallback_extract_page_limit = self._fallback_extract_page_limit_for_supplier(
                            product_type=product_type,
                            supplier=supplier,
                        )
                        for result_url in self._sort_urls_by_query_relevance(
                            urls=crawled_urls[:fallback_extract_page_limit],
                            query=query,
                        ):
                            if self._is_probable_datasheet_url(result_url):
                                continue
                            if not self._is_crawlable_page_url(result_url):
                                continue
                            datasheet_urls = self._extract_datasheet_links_from_product_page(
                                context=context,
                                product_url=result_url,
                                supplier_domain=supplier_domain,
                                allowed_document_domains=allowed_document_domains,
                                max_results=per_call_limit,
                            )
                            for datasheet_url in datasheet_urls:
                                if not self._is_primary_datasheet_url(datasheet_url):
                                    continue
                                normalized = self._normalize_compare_url(datasheet_url)
                                if not normalized or normalized in seen or normalized in excluded_urls:
                                    continue
                                seen.add(normalized)
                                output.append(datasheet_url)
                                if len(output) >= per_call_limit:
                                    break
                            if len(output) >= per_call_limit:
                                break

                    if output:
                        self._update_progress(
                            progress_state,
                            stage="completed",
                            output_count=len(output),
                            crawled_urls=len(crawled_urls),
                            datasheet_candidate_count=len(datasheet_candidates),
                        )
                        self._log_info(
                            "supplier_site_datasheet_found",
                            supplier=supplier,
                            homepage=homepage,
                            query=query,
                            crawled_urls=len(crawled_urls),
                            candidate_count=len(primary_candidates),
                            datasheet_count=len(output),
                        )
                    return output
                except PlaywrightTimeoutError:
                    self._update_progress(progress_state, stage="playwright_timeout")
                    self._log_info(
                        "supplier_site_search_timeout",
                        supplier=supplier,
                        homepage=homepage,
                        query=query,
                    )
                    return []
                finally:
                    context.close()
                    browser.close()
        except Exception as exc:
            self._update_progress(progress_state, stage="search_failed", error=str(exc))
            self._log_info(
                "supplier_site_search_failed",
                supplier=supplier,
                homepage=homepage,
                query=query,
                error=str(exc),
            )
            return []
        return []

    @staticmethod
    def _is_running_in_event_loop() -> bool:
        # Dùng để biết có cần chuyển sang thread riêng khi chạy Playwright/async seeding không.
        try:
            asyncio.get_running_loop()
            return True
        except RuntimeError:
            return False

    def _run_in_thread(self, callback, /, **kwargs):
        # Khi đang ở event loop, bọc callback sync vào thread riêng để tránh block loop chính.
        holder: dict[str, object] = {"result": None}
        errors: list[Exception] = []
        progress_state = kwargs.get("progress_state") if isinstance(kwargs, dict) else None

        def _worker() -> None:
            try:
                holder["result"] = callback(**kwargs)
            except Exception as exc:  # pragma: no cover - defensive branch
                errors.append(exc)

        timeout_seconds = max(20.0, (self._timeout_ms / 1000.0) * 3.0)
        started_at = time.monotonic()
        thread = threading.Thread(target=_worker, daemon=True, name="supplier-site-search")
        thread.start()
        thread.join(timeout=timeout_seconds)
        elapsed_seconds = time.monotonic() - started_at
        if thread.is_alive():
            extra_fields: dict[str, object] = {
                "timeout_seconds": round(timeout_seconds, 3),
                "elapsed_seconds": round(elapsed_seconds, 3),
                "supplier": kwargs.get("supplier"),
                "homepage": kwargs.get("homepage"),
                "query": kwargs.get("query"),
                "max_results": kwargs.get("max_results"),
            }
            if isinstance(progress_state, dict):
                for key in (
                    "stage",
                    "per_call_limit",
                    "crawl_limit",
                    "visited_pages",
                    "queue_size",
                    "datasheet_candidate_count",
                    "output_count",
                    "current_url",
                    "last_error",
                ):
                    value = progress_state.get(key)
                    if value is None or value == "":
                        continue
                    extra_fields[key] = value
            self._log_info(
                "supplier_site_search_thread_timeout",
                **extra_fields,
            )
            fallback = self._seeded_fallback_urls(
                progress_state=progress_state,
                max_results=kwargs.get("max_results"),
            )
            if fallback:
                self._log_info(
                    "supplier_site_search_timeout_seed_fallback",
                    supplier=kwargs.get("supplier"),
                    homepage=kwargs.get("homepage"),
                    query=kwargs.get("query"),
                    fallback_count=len(fallback),
                )
                return fallback
            return []
        if errors:
            raise errors[0]
        return holder.get("result")

    @staticmethod
    def _seeded_fallback_urls(*, progress_state: dict[str, object] | None, max_results: int | None) -> list[str]:
        # Nếu crawl chính timeout, trả về seed candidates đã tích lũy sẵn như một fallback an toàn.
        if not isinstance(progress_state, dict):
            return []
        seeded = progress_state.get("seeded_candidates")
        if not isinstance(seeded, list):
            return []
        try:
            limit = max(1, int(max_results))
        except (TypeError, ValueError):
            limit = max(1, len(seeded))
        output: list[str] = []
        seen: set[str] = set()
        for value in seeded:
            if not isinstance(value, str):
                continue
            normalized = SupplierDatasheetCrawler._normalize_compare_url(value)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(value)
            if len(output) >= limit:
                break
        return output

    def _load_seed_url_cache(self) -> None:
        # Nạp cache seed URL từ đĩa để tránh lặp lại các nguồn đã crawl trước đó.
        if not self._seed_cache_enabled:
            return
        try:
            content = self._seed_cache_file.read_text(encoding="utf-8")
        except OSError:
            return
        loaded: set[str] = set()
        for raw_line in content.splitlines():
            normalized = self._normalize_compare_url(raw_line)
            if normalized:
                loaded.add(normalized)
        if not loaded:
            return
        with self._seed_cache_lock:
            self._seed_url_cache.update(loaded)

    def _filter_cached_seed_urls(self, urls: list[str]) -> tuple[list[str], int]:
        # Loại các seed URL đã có trong cache và trả thêm số lượng URL bị bỏ qua.
        if not self._seed_cache_enabled:
            return list(urls or []), 0
        cached: set[str]
        with self._seed_cache_lock:
            cached = set(self._seed_url_cache)
        output: list[str] = []
        skipped = 0
        for value in urls or []:
            normalized = self._normalize_compare_url(value)
            if not normalized:
                continue
            if normalized in cached:
                skipped += 1
                continue
            output.append(value)
        return output, skipped

    def _cache_crawled_seed_urls(self, urls: list[str]) -> None:
        # Ghi ngược seed URL mới vào cache để lần chạy sau không crawl lại cùng nguồn.
        if not self._seed_cache_enabled:
            return
        pending: list[str] = []
        with self._seed_cache_lock:
            for value in urls or []:
                normalized = self._normalize_compare_url(value)
                if not normalized or normalized in self._seed_url_cache:
                    continue
                self._seed_url_cache.add(normalized)
                pending.append(normalized)
        if not pending:
            return
        try:
            self._seed_cache_file.parent.mkdir(parents=True, exist_ok=True)
            with self._seed_cache_file.open("a", encoding="utf-8") as file:
                for normalized in pending:
                    file.write(normalized + "\n")
        except OSError:
            self._log_info(
                "supplier_seed_cache_write_failed",
                cache_file=str(self._seed_cache_file),
                pending_count=len(pending),
            )

    def _submit_search(self, page, *, query: str) -> bool:
        # Cố gắng submit query vào các ô search phổ biến nhất trên trang vendor.
        for selector in SEARCH_INPUT_SELECTORS:
            locator = page.locator(selector)
            count = min(locator.count(), 3)
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if not candidate.is_visible():
                        continue
                    candidate.click()
                    candidate.fill("")
                    candidate.fill(query)
                    try:
                        candidate.press("Enter")
                    except Exception:
                        self._click_search_button(page)
                    self._wait_after_action(page)
                    return True
                except Exception:
                    continue
        return False

    def _click_search_button(self, page) -> bool:
        # Fallback nếu nhập Enter không hoạt động thì click nút search rõ ràng.
        for selector in SEARCH_BUTTON_SELECTORS:
            locator = page.locator(selector)
            if locator.count() <= 0:
                continue
            try:
                locator.first.click()
                self._wait_after_action(page)
                return True
            except Exception:
                continue
        return False

    def _collect_result_urls(self, page, *, base_url: str, supplier_domain: str, max_links: int | None = None) -> list[str]:
        # Lấy các link ứng viên từ trang kết quả, ưu tiên document link rồi tới product link.
        links = page.locator("a[href]")
        total = min(links.count(), 250)
        product_candidates: list[str] = []
        document_candidates: list[str] = []
        seen: set[str] = set()
        for index in range(total):
            link = links.nth(index)
            raw_href = ""
            text = ""
            try:
                raw_href = link.get_attribute("href") or ""
                text = (link.inner_text() or "").strip()
            except Exception:
                continue
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_href)
            if not normalized or normalized in seen:
                continue
            if not self._url_matches_domain(normalized, supplier_domain):
                continue
            if not self._is_allowed_seed_language_url(normalized):
                continue
            seen.add(normalized)
            hint = f"{text} {normalized}".strip()
            if DOCUMENT_HINT_PATTERN.search(hint):
                document_candidates.append(normalized)
            elif PRODUCT_HINT_PATTERN.search(hint):
                product_candidates.append(normalized)

        ordered = document_candidates + product_candidates
        limit = max(1, int(max_links if max_links is not None else self._max_result_links))
        return ordered[:limit]

    def _crawl_all_site_urls(
        self,
        *,
        context,
        product_type: str | None,
        supplier: str | None,
        start_urls: tuple[str, ...],
        supplier_domain: str,
        allowed_document_domains: tuple[str, ...],
        allowed_crawl_prefixes: tuple[str, ...],
        query: str,
        max_pages: int,
        progress_state: dict[str, object] | None = None,
    ) -> tuple[list[str], list[str]]:
        # Crawl kiểu BFS trên site vendor: tích lũy page đã ghé, URL datasheet,
        # và dừng sớm nếu crawl bắt đầu "đứng" mà không sinh thêm candidate.
        normalized_start_urls = tuple(
            value
            for value in start_urls
            if value and self._normalize_compare_url(value)
        )
        if not normalized_start_urls:
            return [], []
        queue: deque[str] = deque(normalized_start_urls)
        queued: set[str] = {
            self._normalize_compare_url(value)
            for value in normalized_start_urls
            if self._normalize_compare_url(value)
        }
        visited: set[str] = set()
        crawled_urls: list[str] = []
        datasheet_candidates: list[str] = []
        datasheet_seen: set[str] = set()
        page_limit = max(1, int(max_pages))
        stall_limit = self._crawl_stall_limit_for_supplier(
            product_type=product_type,
            supplier=supplier,
        )
        stagnant_pages = 0

        while queue and len(visited) < page_limit:
            current_url = queue.popleft()
            current_norm = self._normalize_compare_url(current_url)
            if not current_norm or current_norm in visited:
                continue
            if not self._is_allowed_seed_language_url(current_url):
                continue
            visited.add(current_norm)
            crawled_urls.append(current_url)
            self._update_progress(
                progress_state,
                stage="crawl_page",
                visited_pages=len(visited),
                queue_size=len(queue),
                datasheet_candidate_count=len(datasheet_candidates),
                crawl_stagnant_pages=stagnant_pages,
                current_url=current_url,
            )
            if len(visited) % 10 == 0:
                self._log_info(
                    "supplier_site_crawl_progress",
                    stage="crawl_page",
                    visited_pages=len(visited),
                    queue_size=len(queue),
                    datasheet_candidate_count=len(datasheet_candidates),
                    crawl_stagnant_pages=stagnant_pages,
                    current_url=current_url,
                )

            candidate_count_before = len(datasheet_candidates)
            if self._is_probable_datasheet_url(current_url):
                if current_norm not in datasheet_seen:
                    datasheet_seen.add(current_norm)
                    datasheet_candidates.append(current_url)
            else:
                if not self._is_crawlable_page_url(current_url):
                    continue
                if not self._url_matches_any_prefix(current_url, allowed_crawl_prefixes):
                    continue
                if self._is_denied_crawl_path(
                    url=current_url,
                    product_type=product_type,
                    supplier=supplier,
                ):
                    continue

                page = context.new_page()
                try:
                    page.set_default_timeout(self._timeout_ms)
                    page.goto(current_url, wait_until="domcontentloaded")
                    self._wait_after_action(page, min_delay_ms=100, max_delay_ms=350)
                    self._dismiss_popups(page)

                    self._scan_page_links(
                        page=page,
                        base_url=current_url,
                        supplier_domain=supplier_domain,
                        allowed_document_domains=allowed_document_domains,
                        allowed_crawl_prefixes=allowed_crawl_prefixes,
                        product_type=product_type,
                        supplier=supplier,
                        queue=queue,
                        queued=queued,
                        visited=visited,
                        datasheet_candidates=datasheet_candidates,
                        datasheet_seen=datasheet_seen,
                        queue_limit=page_limit * 2,
                    )
                    self._trigger_download_sections(page)
                    self._wait_after_action(page)
                    self._scan_page_links(
                        page=page,
                        base_url=current_url,
                        supplier_domain=supplier_domain,
                        allowed_document_domains=allowed_document_domains,
                        allowed_crawl_prefixes=allowed_crawl_prefixes,
                        product_type=product_type,
                        supplier=supplier,
                        queue=queue,
                        queued=queued,
                        visited=visited,
                        datasheet_candidates=datasheet_candidates,
                        datasheet_seen=datasheet_seen,
                        queue_limit=page_limit * 2,
                    )
                except Exception:
                    continue
                finally:
                    page.close()

            if len(datasheet_candidates) > candidate_count_before:
                stagnant_pages = 0
            else:
                stagnant_pages += 1
            if self._should_stop_crawl_early(
                datasheet_candidate_count=len(datasheet_candidates),
                stagnant_pages=stagnant_pages,
                stall_limit=stall_limit,
            ):
                self._update_progress(
                    progress_state,
                    stage="crawl_early_stop",
                    visited_pages=len(visited),
                    queue_size=len(queue),
                    datasheet_candidate_count=len(datasheet_candidates),
                    crawl_stagnant_pages=stagnant_pages,
                    current_url=current_url,
                )
                self._log_info(
                    "supplier_site_crawl_early_stop",
                    supplier=supplier,
                    product_type=product_type,
                    visited_pages=len(visited),
                    queue_size=len(queue),
                    datasheet_candidate_count=len(datasheet_candidates),
                    crawl_stagnant_pages=stagnant_pages,
                    current_url=current_url,
                )
                break

        self._update_progress(
            progress_state,
            stage="crawl_completed",
            visited_pages=len(visited),
            queue_size=len(queue),
            datasheet_candidate_count=len(datasheet_candidates),
            crawl_stagnant_pages=stagnant_pages,
        )
        return crawled_urls, self._sort_urls_by_query_relevance(urls=datasheet_candidates, query=query)

    @staticmethod
    def _crawl_entrypoints_for_supplier(
        *,
        product_type: str | None,
        supplier: str | None,
        homepage: str,
    ) -> tuple[str, ...]:
        # Điểm khởi đầu crawl thường gồm homepage + các entrypoint đã curated sẵn.
        output: list[str] = []
        seen: set[str] = set()
        for value in (homepage, *SupplierDatasheetCrawler._repo_entrypoints_for_supplier(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
        )):
            normalized = " ".join((value or "").split()).strip()
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            output.append(normalized)

        return tuple(output)

        return tuple(output)

    def _scan_page_links(
        self,
        *,
        page,
        base_url: str,
        supplier_domain: str,
        allowed_document_domains: tuple[str, ...],
        allowed_crawl_prefixes: tuple[str, ...],
        product_type: str | None,
        supplier: str | None,
        queue: deque[str],
        queued: set[str],
        visited: set[str],
        datasheet_candidates: list[str],
        datasheet_seen: set[str],
        queue_limit: int,
    ) -> None:
        # Quét link trên page, rồi đẩy các URL có ích vào queue/candidate tương ứng.
        links = page.locator("a[href]")
        total = min(links.count(), 700)
        for index in range(total):
            link = links.nth(index)
            raw_href = ""
            text = ""
            try:
                raw_href = link.get_attribute("href") or ""
                text = (link.inner_text() or "").strip()
            except Exception:
                continue
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_href)
            if not normalized:
                continue
            if not self._url_matches_domain(normalized, supplier_domain):
                continue
            if not self._is_allowed_seed_language_url(normalized):
                continue

            compare = self._normalize_compare_url(normalized)
            if not compare:
                continue
            hint = f"{text} {normalized}".strip()
            if DOCUMENT_HINT_PATTERN.search(hint) and self._url_matches_any_domain(
                normalized,
                allowed_document_domains,
            ):
                if compare not in datasheet_seen:
                    datasheet_seen.add(compare)
                    datasheet_candidates.append(normalized)

            if compare in visited or compare in queued:
                continue
            if not self._is_crawlable_page_url(normalized):
                continue
            if len(queue) >= max(1, int(queue_limit)):
                continue
            if self._is_low_value_path(normalized):
                continue
            if not self._url_matches_any_prefix(normalized, allowed_crawl_prefixes):
                continue
            if self._is_denied_crawl_path(url=normalized, product_type=product_type, supplier=supplier):
                continue
            queued.add(compare)
            priority = self._queue_priority_score(url=normalized, hint=hint)
            if priority >= 2:
                queue.appendleft(normalized)
            else:
                queue.append(normalized)

    def _seed_datasheet_urls(
        self,
        *,
        product_type: str | None = None,
        supplier: str | None = None,
        homepage: str,
        supplier_domain: str,
        allowed_document_domains: tuple[str, ...] | None = None,
        query: str,
        progress_state: dict[str, object] | None = None,
    ) -> list[str]:
        # Seeding là bước rẻ nhất: tận dụng sitemap/repo entrypoint/common crawl
        # trước khi đụng Playwright crawl thật.
        if not self._url_seeding_enabled:
            return []
        normalized_allowed_document_domains = tuple(
            domain for domain in (allowed_document_domains or (supplier_domain,)) if domain
        )
        repo_seeded = self._seed_datasheet_urls_from_repo_entrypoints(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
            query=query,
            allowed_document_domains=normalized_allowed_document_domains,
        )
        if repo_seeded:
            self._log_info(
                "supplier_repo_seed_completed",
                homepage=homepage,
                query=query,
                seeded_count=len(repo_seeded),
                supplier=supplier,
                product_type=product_type,
            )
        self._update_progress(progress_state, stage="seed_urls")
        self._log_info(
            "supplier_url_seeding_started",
            homepage=homepage,
            query=query,
            source=self._url_seeding_source,
            pattern=self._url_seeding_pattern,
            max_urls=self._url_seeding_max_urls,
            live_check=self._url_seeding_live_check,
        )
        try:
            seeded = self._run_async_with_timeout(
                self._seed_datasheet_urls_async(homepage=homepage, query=query),
                timeout_seconds=max(20.0, (self._timeout_ms / 1000.0) * 2.0),
                timeout_event="supplier_url_seeding_timeout",
                timeout_extra={"homepage": homepage, "query": query},
            )
        except Exception as exc:
            self._log_info(
                "supplier_url_seeding_failed",
                homepage=homepage,
                query=query,
                error=str(exc),
            )
            self._update_progress(
                progress_state,
                stage="seed_urls_failed",
                last_error=str(exc),
            )
            return []
        if not seeded:
            seeded = []

        output: list[str] = []
        seen: set[str] = set()
        filtered_language_count = 0
        for raw_url in self._merge_urls(repo_seeded, seeded):
            normalized = self._normalize_url(base_url=homepage, raw_url=raw_url)
            if not normalized:
                continue
            if not self._url_matches_any_domain(normalized, normalized_allowed_document_domains):
                continue
            if not self._is_probable_datasheet_url(normalized):
                continue
            if not self._is_allowed_seed_language_url(normalized):
                filtered_language_count += 1
                continue
            compare = self._normalize_compare_url(normalized)
            if not compare or compare in seen:
                continue
            seen.add(compare)
            output.append(normalized)

        ranked = self._sort_urls_by_query_relevance(urls=output, query=query)
        primary_ranked = self._filter_primary_datasheet_urls(ranked)
        primary_ranked = self._filter_datasheet_urls_for_supplier(
            urls=primary_ranked,
            product_type=product_type,
            supplier=supplier,
        )
        cached_filtered_ranked, filtered_cached_count = self._filter_cached_seed_urls(primary_ranked)
        self._update_progress(
            progress_state,
            stage="seed_urls_completed",
            datasheet_candidate_count=len(cached_filtered_ranked),
        )
        self._log_info(
            "supplier_url_seeding_completed",
            homepage=homepage,
            query=query,
            seeded_count=len(cached_filtered_ranked),
            raw_seed_count=len(seeded),
            candidate_count=len(ranked),
            filtered_auxiliary_count=max(0, len(ranked) - len(primary_ranked)),
            filtered_non_en_vi_count=filtered_language_count,
            filtered_cached_count=filtered_cached_count,
        )
        return cached_filtered_ranked

    def _seed_datasheet_urls_from_repo_entrypoints(
        self,
        *,
        product_type: str | None,
        supplier: str | None,
        homepage: str,
        query: str,
        allowed_document_domains: tuple[str, ...],
    ) -> list[str]:
        # Quét thẳng các entrypoint đã biết của vendor để lấy URL seed chất lượng cao.
        entrypoints = self._repo_entrypoints_for_supplier(
            product_type=product_type,
            supplier=supplier,
            homepage=homepage,
        )
        if not entrypoints:
            return []
        output: list[str] = []
        seen: set[str] = set()
        for entrypoint in entrypoints:
            raw_urls = self._collect_candidate_urls_from_repo_entrypoint(entrypoint=entrypoint)
            body = ""
            if not raw_urls:
                body = self._safe_request_text_url(url=entrypoint)
            # Nếu request thông thường không có nội dung hoặc quá ngắn, thử dùng Playwright
            if not raw_urls and (not body or len(body) < 1000):
                body = self._safe_fetch_page_html_with_playwright(url=entrypoint)

            if not raw_urls and not body:
                continue

            if not raw_urls:
                raw_urls = self._extract_candidate_urls_from_html(body=body, base_url=entrypoint)

            for raw_url in raw_urls:
                normalized = self._normalize_url(base_url=entrypoint, raw_url=raw_url)
                if not normalized:
                    continue
                if not self._url_matches_any_domain(normalized, allowed_document_domains):
                    continue
                if not self._is_allowed_seed_language_url(normalized):
                    continue
                if not self._is_probable_datasheet_url(normalized):
                    continue
                compare = self._normalize_compare_url(normalized)
                if not compare or compare in seen:
                    continue
                seen.add(compare)
                output.append(normalized)
        ranked = self._sort_urls_by_query_relevance(urls=output, query=query)
        ranked = self._filter_primary_datasheet_urls(ranked)
        return self._filter_datasheet_urls_for_supplier(
            urls=ranked,
            product_type=product_type,
            supplier=supplier,
        )

    def _extract_candidate_urls_from_html(self, *, body: str, base_url: str) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        for raw_url in self._extract_urls_from_html_document(body):
            normalized = self._normalize_url(base_url=base_url, raw_url=html.unescape(raw_url or ""))
            if not normalized:
                continue
            compare = self._normalize_compare_url(normalized)
            if not compare or compare in seen:
                continue
            seen.add(compare)
            output.append(normalized)
        return output

    def _discover_datasheet_urls_for_supplier(
        self,
        *,
        product_type: str | None,
        supplier: str | None,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
    ) -> list[str]:
        # Wrapper cho direct discovery:
        # bỏ qua strategy PDF trực tiếp và chỉ lấy candidate từ các strategy còn lại.
        allowed_document_domains = self._allowed_document_domains_for_supplier(
            supplier=supplier,
            homepage=homepage,
        )
        results = self._run_discovery_strategies(
            product_type=" ".join((product_type or "").split()).strip(),
            supplier=" ".join((supplier or "").split()).strip(),
            homepage=homepage,
            query=query,
            excluded_urls=excluded_urls,
            max_results=max_results,
            allowed_document_domains=allowed_document_domains,
        )
        output: list[str] = []
        for result in results:
            if result.strategy_name == DIRECT_PDF_DISCOVERY_STRATEGY_NAME:
                continue
            output = self._merge_urls(output, result.candidate_urls)
        return self._select_output_urls(
            urls=output,
            excluded_urls=excluded_urls,
            max_results=max_results,
        )

    def _discover_samsung_monitor_category_support_docs(
        self,
        *,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
        allowed_document_domains: tuple[str, ...],
    ) -> SupplierDiscoveryResult:
        # Case đặc thù cho Samsung Monitor:
        # đi từ category page -> product/support page -> document center để gom datasheet.
        category_urls = self._samsung_monitor_category_urls(homepage=homepage)
        product_urls: list[str] = []
        support_urls: list[str] = []
        candidate_urls: list[str] = []
        inspected_pages = 0

        for category_url in category_urls[:4]:
            body = self._safe_request_text_url(url=category_url)
            if not body:
                continue
            inspected_pages += 1
            product_urls = self._merge_urls(
                product_urls,
                self._extract_samsung_monitor_product_urls_from_html(
                    body=body,
                    base_url=category_url,
                ),
            )
            support_urls = self._merge_urls(
                support_urls,
                self._extract_samsung_monitor_support_urls_from_html(
                    body=body,
                    base_url=category_url,
                ),
            )
            candidate_urls = self._merge_urls(
                candidate_urls,
                self._extract_document_urls_from_html(
                    body=body,
                    base_url=category_url,
                    allowed_document_domains=allowed_document_domains,
                ),
            )

        for product_url in product_urls[:6]:
            body = self._safe_request_text_url(url=product_url)
            if not body:
                continue
            inspected_pages += 1
            support_urls = self._merge_urls(
                support_urls,
                self._extract_samsung_monitor_support_urls_from_html(
                    body=body,
                    base_url=product_url,
                ),
            )
            candidate_urls = self._merge_urls(
                candidate_urls,
                self._extract_document_urls_from_html(
                    body=body,
                    base_url=product_url,
                    allowed_document_domains=allowed_document_domains,
                ),
            )

        for support_url in self._merge_urls(
            support_urls,
            ["https://www.samsung.com/us/business/support/resource-center/?resource_type=Datasheets,Brochures"],
        )[:4]:
            body = self._safe_request_text_url(url=support_url)
            if not body:
                continue
            inspected_pages += 1
            candidate_urls = self._merge_urls(
                candidate_urls,
                self._extract_document_urls_from_html(
                    body=body,
                    base_url=support_url,
                    allowed_document_domains=allowed_document_domains,
                ),
            )

        candidate_urls = self._sort_urls_by_query_relevance(urls=candidate_urls, query=query)
        candidate_urls = self._filter_primary_datasheet_urls(candidate_urls)
        candidate_urls = self._filter_datasheet_urls_for_supplier(
            urls=candidate_urls,
            product_type="Monitor",
            supplier="Samsung",
        )
        candidate_urls = self._select_output_urls(
            urls=candidate_urls,
            excluded_urls=excluded_urls,
            max_results=max_results,
        )
        return SupplierDiscoveryResult(
            strategy_name="samsung_monitor_category_support_docs",
            candidate_urls=candidate_urls,
            product_urls=product_urls[:12],
            support_urls=support_urls[:12],
            metadata={
                "inspected_pages": inspected_pages,
                "category_url_count": len(category_urls),
            },
        )

    def _discover_samsung_monitor_download_center_docs(
        self,
        *,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
    ) -> list[str]:
        # Samsung có download center riêng nên strategy này fetch model list
        # rồi lấy filePath trực tiếp thay vì crawl site generic.
        site_code = SAMSUNG_DOWNLOAD_CENTER_SITE_CODE
        model_limit = self._direct_discovery_model_limit_for_supplier(
            product_type="Monitor",
            supplier="Samsung",
            max_results=max_results,
        )
        popular_models = self._extract_samsung_download_center_popular_models(homepage=homepage)
        queried_models = self._fetch_samsung_download_center_models_by_keyword(
            site_code=site_code,
            query=query,
            limit=model_limit,
        )
        model_names: list[str] = []
        seen_models: set[str] = set()
        for value in (*popular_models, *queried_models):
            normalized = " ".join((value or "").split()).strip()
            if not normalized:
                continue
            compare = normalized.lower()
            if compare in seen_models:
                continue
            seen_models.add(compare)
            model_names.append(normalized)
            if len(model_names) >= model_limit:
                break
        if not model_names:
            return []
        docs = self._fetch_samsung_download_center_docs_for_models(
            site_code=site_code,
            model_names=model_names,
        )
        output: list[str] = []
        seen_urls: set[str] = set()
        for doc in docs:
            if not self._is_samsung_download_center_primary_doc(doc):
                continue
            url = " ".join((doc.get("filePath") or "").split()).strip()
            if not url or not self._is_allowed_seed_language_url(url):
                continue
            normalized = self._normalize_compare_url(url)
            if not normalized or normalized in seen_urls or normalized in excluded_urls:
                continue
            seen_urls.add(normalized)
            output.append(url)
            if len(output) >= max(1, int(max_results)):
                break
        if output:
            self._log_info(
                "supplier_direct_discovery_completed",
                supplier="Samsung",
                product_type="Monitor",
                homepage=homepage,
                query=query,
                model_count=len(model_names),
                candidate_count=len(output),
            )
        return output

    def _discover_samsung_monitor_datasheet_urls(
        self,
        *,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
    ) -> list[str]:
        # Samsung Monitor ưu tiên download center docs trước, sau đó mới tới fallback khác.
        return self._discover_samsung_monitor_download_center_docs(
            homepage=homepage,
            query=query,
            excluded_urls=excluded_urls,
            max_results=max_results,
        )

    @staticmethod
    def _samsung_monitor_category_urls(*, homepage: str) -> tuple[str, ...]:
        # Samsung có vài entrypoint category cố định nên gom vào helper này
        # để các strategy phía trên tái sử dụng cùng một danh sách nguồn.
        output: list[str] = []
        seen: set[str] = set()
        for value in (
            homepage,
            "https://www.samsung.com/us/business/computing/monitors/",
            "https://www.samsung.com/us/business/computing/monitors/explore/",
            "https://www.samsung.com/us/business/monitors/viewfinity-high-resolution-monitor/",
            "https://www.samsung.com/us/business/displays/",
        ):
            normalized = SupplierDatasheetCrawler._normalize_compare_url(value)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(value)
        return tuple(output)

    def _discover_sony_monitor_category_pdf_docs(
        self,
        *,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
    ) -> SupplierDiscoveryResult:
        # Sony Monitor cũng có luồng riêng: quét category page,
        # lấy PDF công khai rồi lọc lại theo tiêu chí datasheet chính.
        category_urls = self._sony_monitor_category_urls(homepage=homepage)
        product_urls: list[str] = []
        candidate_urls: list[str] = []
        inspected_pages = 0

        for category_url in category_urls[:3]:
            body = self._safe_request_text_url(url=category_url)
            if not body:
                body = self._safe_fetch_page_html_with_playwright(url=category_url)
            if not body:
                continue
            inspected_pages += 1
            product_urls = self._merge_urls(
                product_urls,
                self._extract_sony_monitor_product_urls_from_html(
                    body=body,
                    base_url=category_url,
                ),
            )
            candidate_urls = self._merge_urls(
                candidate_urls,
                self._extract_sony_monitor_pdf_urls_from_html(
                    body=body,
                    base_url=category_url,
                ),
            )

        candidate_urls = self._sort_urls_by_query_relevance(urls=candidate_urls, query=query)
        candidate_urls = self._filter_primary_datasheet_urls(candidate_urls)
        candidate_urls = self._filter_datasheet_urls_for_supplier(
            urls=candidate_urls,
            product_type="Monitor",
            supplier="Sony",
        )
        candidate_urls = self._select_output_urls(
            urls=candidate_urls,
            excluded_urls=excluded_urls,
            max_results=max_results,
        )
        return SupplierDiscoveryResult(
            strategy_name="sony_monitor_category_pdf_docs",
            candidate_urls=candidate_urls,
            product_urls=product_urls[:24],
            metadata={
                "inspected_pages": inspected_pages,
                "category_url_count": len(category_urls),
            },
        )

    def _discover_dahua_product_sitemap_datasheets(
        self,
        *,
        product_type: str | None,
        query: str,
        excluded_urls: set[str],
        max_results: int,
        allowed_document_domains: tuple[str, ...],
    ) -> SupplierDiscoveryResult:
        # Dahua product pages are listed in the English sitemap and include direct datasheet
        # PDF links in static HTML, avoiding Playwright and search provider rate limits.
        sitemap_url = "https://www.dahuasecurity.com/en/sitemap.xml"
        body = self._safe_request_text_url(url=sitemap_url)
        product_urls = self._extract_dahua_product_urls_from_sitemap(
            body=body,
            product_type=product_type,
            query=query,
        )
        candidate_urls: list[str] = []
        seen_candidates: set[str] = set()
        inspected_pages = 0
        page_limit = max(10, min(len(product_urls), max(1, int(max_results)) * 8))
        for product_url in product_urls[:page_limit]:
            page_body = self._safe_request_text_url(url=product_url)
            inspected_pages += 1
            if not page_body:
                continue
            for datasheet_url in self._extract_dahua_datasheet_urls_from_product_html(
                body=page_body,
                base_url=product_url,
                allowed_document_domains=allowed_document_domains,
            ):
                normalized = self._normalize_compare_url(datasheet_url)
                if not normalized or normalized in seen_candidates or normalized in excluded_urls:
                    continue
                seen_candidates.add(normalized)
                candidate_urls.append(datasheet_url)
                if len(candidate_urls) >= max(1, int(max_results)):
                    break
            if len(candidate_urls) >= max(1, int(max_results)):
                break
        candidate_urls = self._sort_urls_by_query_relevance(urls=candidate_urls, query=query)
        candidate_urls = self._select_output_urls(
            urls=candidate_urls,
            excluded_urls=excluded_urls,
            max_results=max_results,
        )
        return SupplierDiscoveryResult(
            strategy_name="dahua_product_sitemap_datasheets",
            candidate_urls=candidate_urls,
            product_urls=product_urls[:page_limit],
            metadata={
                "inspected_pages": inspected_pages,
                "sitemap_url": sitemap_url,
                "terminal": bool(candidate_urls),
            },
        )

    def _extract_dahua_product_urls_from_sitemap(
        self,
        *,
        body: str,
        product_type: str | None,
        query: str,
    ) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        product_tokens = self._dahua_product_path_tokens(product_type=product_type, query=query)
        for raw_url in re.findall(r"<loc>(.*?)</loc>", body or "", flags=re.IGNORECASE):
            normalized = html.unescape(" ".join((raw_url or "").split()).strip())
            if not normalized:
                continue
            parsed = urllib.parse.urlparse(normalized)
            path = (parsed.path or "").lower()
            if not self._url_matches_domain(normalized, "dahuasecurity.com"):
                continue
            if "/products/" not in path:
                continue
            if "discontinued-products" in path:
                continue
            if not any(token in path for token in product_tokens):
                continue
            key = self._normalize_compare_url(normalized)
            if not key or key in seen:
                continue
            seen.add(key)
            output.append(normalized)
        return self._sort_urls_by_query_relevance(urls=output, query=query)

    @staticmethod
    def _dahua_product_path_tokens(*, product_type: str | None, query: str) -> tuple[str, ...]:
        text = f"{product_type or ''} {query or ''}".lower()
        if "switch" in text:
            return ("switch", "transmission")
        if "monitor" in text or "display" in text:
            return ("monitor", "display", "digital-signage", "lcd-video-walls", "led-displays")
        if any(token in text for token in ("storage", "nvr", "dvr", "xvr", "recorder")):
            return ("network-recorders", "hdcvi-recorders", "wi-fi-nvr", "storage")
        return (
            "network-cameras",
            "ptz-cameras",
            "pt-cameras",
            "hdcvi-cameras",
            "thermal-cameras",
            "indoor-cameras",
            "outdoor-cameras",
            "4g-cameras",
        )

    def _extract_dahua_datasheet_urls_from_product_html(
        self,
        *,
        body: str,
        base_url: str,
        allowed_document_domains: tuple[str, ...],
    ) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        for raw_url in self._extract_urls_from_html_document(body):
            normalized = self._normalize_url(base_url=base_url, raw_url=html.unescape(raw_url or ""))
            if not normalized:
                continue
            if not self._url_matches_any_domain(normalized, allowed_document_domains):
                continue
            if not self._is_primary_datasheet_url(normalized):
                continue
            key = self._normalize_compare_url(normalized)
            if not key or key in seen:
                continue
            seen.add(key)
            output.append(normalized)
        return output

    @staticmethod
    def _sony_monitor_category_urls(*, homepage: str) -> tuple[str, ...]:
        output: list[str] = []
        seen: set[str] = set()
        for value in (
            "https://pro.sony/ue_US/products/pro-displays?cpint=spt-proside_projection",
            homepage,
            f"{homepage}?cpint=spt-proside_projection" if homepage and "?" not in homepage else "",
            "https://pro.sony/ue_US/products/professional-displays?cpint=spt-proside_projection",
        ):
            normalized = " ".join((value or "").split()).strip()
            if not normalized:
                continue
            compare = normalized.lower()
            if compare in seen:
                continue
            seen.add(compare)
            output.append(normalized)
        return tuple(output)

    def _extract_sony_monitor_product_urls_from_html(
        self,
        *,
        body: str,
        base_url: str,
    ) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        for match in re.findall(r"/ue_US/products/pro-displays/[a-z0-9][a-z0-9\\-]+", body or "", flags=re.IGNORECASE):
            normalized = self._normalize_url(base_url=base_url, raw_url=match)
            if not normalized or not self._url_matches_domain(normalized, "pro.sony"):
                continue
            compare = self._normalize_compare_url(normalized)
            if not compare or compare in seen:
                continue
            seen.add(compare)
            output.append(normalized)
        return output

    def _extract_sony_monitor_pdf_urls_from_html(
        self,
        *,
        body: str,
        base_url: str,
    ) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        product_urls = self._extract_sony_monitor_product_urls_from_html(body=body, base_url=base_url)
        for product_url in product_urls:
            pdf_url = self._sony_monitor_pdf_url_for_product_url(product_url)
            compare = self._normalize_compare_url(pdf_url)
            if not compare or compare in seen:
                continue
            seen.add(compare)
            output.append(pdf_url)
        return output

    @staticmethod
    def _sony_monitor_pdf_url_for_product_url(product_url: str) -> str:
        # Sony monitor dùng path PDF riêng, nên biến đổi từ product URL sang PDF URL trực tiếp.
        parsed = urllib.parse.urlparse((product_url or "").strip())
        path = (parsed.path or "").strip()
        if not path:
            return ""
        pdf_path = path.replace("/ue_US/products/", "/ue_US/pdf/products/", 1)
        return urllib.parse.urlunparse(
            (
                parsed.scheme or "https",
                parsed.netloc or "pro.sony",
                pdf_path,
                "",
                "",
                "",
            )
        )

    def _safe_fetch_page_html_with_playwright(self, *, url: str) -> str:
        # Wrapper an toàn cho Playwright HTML fetch: lỗi thì trả chuỗi rỗng.
        try:
            return self._fetch_page_html_with_playwright(url=url)
        except Exception:
            return ""

    def _safe_request_text_url(
        self,
        *,
        url: str,
        query_params: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        # Wrapper an toàn cho HTTP text fetch: lỗi thì trả chuỗi rỗng.
        try:
            return self._request_text_url(url=url, query_params=query_params, headers=headers)
        except Exception:
            return ""

    @staticmethod
    def _extract_urls_from_html_document(body: str) -> list[str]:
        # Quét toàn bộ URL thô từ HTML/text để feed cho các bộ lọc chuyên biệt phía sau.
        output: list[str] = []
        seen: set[str] = set()
        for raw_url in (
            HTML_URL_PATTERN.findall(body or "")
            + re.findall(r"https?://[^\s\"'<>]+", body or "", flags=re.IGNORECASE)
        ):
            candidate = " ".join((raw_url or "").split()).strip()
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            output.append(candidate)
        return output

    def _extract_samsung_monitor_product_urls_from_html(
        self,
        *,
        body: str,
        base_url: str,
    ) -> list[str]:
        # Samsung monitor có path rất riêng, nên lọc thêm bằng heuristic theo path.
        output: list[str] = []
        seen: set[str] = set()
        for raw_url in self._extract_urls_from_html_document(body):
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_url)
            if not normalized or not self._url_matches_domain(normalized, "samsung.com"):
                continue
            parsed = urllib.parse.urlparse(normalized)
            path = (parsed.path or "").strip().lower()
            if not path:
                continue
            if path in {
                "/us/business/computing/monitors/",
                "/us/business/computing/monitors/explore/",
                "/us/business/displays/",
                "/us/business/support/",
                "/us/business/support/resource-center/",
            }:
                continue
            is_monitor_product = (
                (path.startswith("/us/business/computing/monitors/") and path.count("/") >= 6)
                or (path.startswith("/us/business/displays/") and path.count("/") >= 6)
                or (path.startswith("/us/business/monitors/") and path.count("/") >= 5)
            )
            if not is_monitor_product:
                continue
            if any(
                fragment in path
                for fragment in ("/shop/", "/all-deals/", "/support/", "/partners/", "/success-stories/")
            ):
                continue
            compare = self._normalize_compare_url(normalized)
            if not compare or compare in seen:
                continue
            seen.add(compare)
            output.append(normalized)
        return output

    def _extract_samsung_monitor_support_urls_from_html(
        self,
        *,
        body: str,
        base_url: str,
    ) -> list[str]:
        # Support/resource-center là nơi dễ lộ datasheet nên gom riêng thành một helper.
        output: list[str] = []
        seen: set[str] = set()
        for raw_url in self._extract_urls_from_html_document(body):
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_url)
            if not normalized or not self._url_matches_domain(normalized, "samsung.com"):
                continue
            lowered = normalized.lower()
            if not any(
                value in lowered
                for value in (
                    "/us/business/support/",
                    "/us/support/downloads/",
                    "/us/support/",
                    "resource-center",
                )
            ):
                continue
            compare = self._normalize_compare_url(normalized)
            if not compare or compare in seen:
                continue
            seen.add(compare)
            output.append(normalized)
            if compare == self._normalize_compare_url("https://www.samsung.com/us/business/support/resource-center/"):
                filtered = "https://www.samsung.com/us/business/support/resource-center/?resource_type=Datasheets,Brochures"
                filtered_compare = self._normalize_compare_url(filtered)
                if filtered_compare and filtered_compare not in seen:
                    seen.add(filtered_compare)
                    output.append(filtered)
        return output

    def _extract_document_urls_from_html(
        self,
        *,
        body: str,
        base_url: str,
        allowed_document_domains: tuple[str, ...],
    ) -> list[str]:
        # Từ HTML chung, chỉ giữ các URL có domain được phép và có dấu hiệu datasheet.
        output: list[str] = []
        seen: set[str] = set()
        for raw_url in self._extract_urls_from_html_document(body):
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_url)
            if not normalized:
                continue
            if not self._url_matches_any_domain(normalized, allowed_document_domains):
                continue
            if not self._is_probable_datasheet_url(normalized):
                continue
            if not self._is_allowed_seed_language_url(normalized):
                continue
            compare = self._normalize_compare_url(normalized)
            if not compare or compare in seen:
                continue
            seen.add(compare)
            output.append(normalized)
        return output

    def _fetch_samsung_download_center_models_by_keyword(
        self,
        *,
        site_code: str,
        query: str,
        limit: int,
    ) -> list[str]:
        # Tìm model theo keyword trên Samsung download center để lấy tập candidate ban đầu.
        payload = self._request_json_url(
            url=f"{SAMSUNG_DOWNLOAD_CENTER_API_BASE}/productModelListByKeyword",
            query_params={
                "siteCode": site_code,
                "searchKeyWord": query,
                "sort": "ASC",
            },
        )
        try:
            items = payload["response"]["resultData"]["productModelList"]
        except Exception:
            return []
        output: list[str] = []
        seen: set[str] = set()
        for item in items or []:
            if not isinstance(item, dict):
                continue
            model_name = " ".join(str(item.get("modelName") or "").split()).strip()
            if not model_name:
                continue
            compare = model_name.lower()
            if compare in seen:
                continue
            seen.add(compare)
            output.append(model_name)
            if len(output) >= max(1, int(limit)):
                break
        return output

    def _extract_samsung_download_center_popular_models(self, *, homepage: str) -> list[str]:
        # Bóc danh sách model phổ biến từ homepage download center để seed thêm candidate.
        body = self._request_text_url(url=SAMSUNG_DOWNLOAD_CENTER_BASE_URL or homepage)
        if not body:
            return []
        match = re.search(
            r'data-sdf-prop="popularModels">(?P<payload>.*?)</li>',
            body,
            re.IGNORECASE | re.DOTALL,
        )
        if not match:
            return []
        try:
            raw_payload = html.unescape(match.group("payload") or "")
            decoded = json.loads(raw_payload)
        except Exception:
            return []
        output: list[str] = []
        seen: set[str] = set()
        for entry in decoded or []:
            if not isinstance(entry, dict):
                continue
            for model in entry.get("models") or []:
                if not isinstance(model, dict):
                    continue
                model_name = " ".join(str(model.get("modelName") or "").split()).strip()
                if not model_name:
                    continue
                compare = model_name.lower()
                if compare in seen:
                    continue
                seen.add(compare)
                output.append(model_name)
        return output

    def _fetch_samsung_download_center_docs_for_models(
        self,
        *,
        site_code: str,
        model_names: list[str],
    ) -> list[dict[str, object]]:
        # Lấy tài liệu cho nhiều model song song để không phải query từng model tuần tự.
        workers = self._direct_discovery_worker_count_for_supplier(
            product_type="Monitor",
            supplier="Samsung",
        )
        output: list[dict[str, object]] = []
        seen_keys: set[tuple[str, str]] = set()

        def _fetch(model_name: str) -> tuple[str, list[dict[str, object]]]:
            return (
                model_name,
                self._fetch_samsung_download_center_doc_list(
                    site_code=site_code,
                    model_name=model_name,
                ),
            )

        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(model_names)))) as executor:
            for model_name, docs in executor.map(_fetch, model_names):
                for doc in docs:
                    url = " ".join(str(doc.get("filePath") or "").split()).strip()
                    if not url:
                        continue
                    key = (model_name.lower(), self._normalize_compare_url(url) or url)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    output.append(doc)
        return output

    def _fetch_samsung_download_center_doc_list(
        self,
        *,
        site_code: str,
        model_name: str,
    ) -> list[dict[str, object]]:
        # Gọi API modelDetailConts để lấy danh sách tài liệu/raw filePath cho một model.
        payload = self._request_json_url(
            url=f"{SAMSUNG_DOWNLOAD_CENTER_API_BASE}/modelDetailConts",
            query_params={
                "siteCode": site_code,
                "modelName": model_name,
                "defaultLangCode": "en",
            },
        )
        try:
            items = payload["response"]["resultData"]["downloadContents"]
        except Exception:
            return []
        output: list[dict[str, object]] = []
        for item in items or []:
            if isinstance(item, dict):
                output.append(item)
        return output

    @staticmethod
    def _is_samsung_download_center_primary_doc(doc: dict[str, object]) -> bool:
        # Chỉ giữ tài liệu thật sự là datasheet/brochure chính, loại manual/guide phụ.
        text = " ".join(
            str(doc.get(key) or "")
            for key in ("category", "name", "realFileName")
        ).lower()
        if not text:
            return False
        if str(doc.get("downloadPermission") or "").strip().upper() == "Y":
            return False
        if not re.search(r"(datasheet|data[-\s]?sheet|spec|brochure)", text, re.IGNORECASE):
            return False
        if re.search(r"(manual|guide|firmware|release note|drawing|revit|leaflet|thermal)", text, re.IGNORECASE):
            return False
        return True

    @staticmethod
    def _repo_entrypoints_for_supplier(
        *,
        product_type: str | None,
        supplier: str | None,
        homepage: str,
    ) -> tuple[str, ...]:
        # Các entrypoint curated sẵn trong repo để seed nhanh hơn crawl tự do.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        output: list[str] = []
        seen: set[str] = {homepage.lower().strip("/")}

        # Thêm các entrypoint chuyên sâu cho Dahua Việt Nam
        if normalized_supplier == "Dahua":
            dahua_entrypoints = [
                "https://dahuavietnam.com.vn/dau-ghi-hinh-nvr/",
                "https://dahuavietnam.com.vn/dau-ghi-hinh-xvr/",
                "https://dahuavietnam.com.vn/camera-quan-sat-ip/",
                "https://dahuavietnam.com.vn/camera-quan-sat-hdcvi/",
                "https://dahua.vn/category/san-pham/dau-ghi-hinh/",
                "https://dahua.vn/category/san-pham/camera-quan-sat/",
            ]
            for ep in dahua_entrypoints:
                ep_norm = ep.lower().strip("/")
                if ep_norm not in seen:
                    output.append(ep)
                    seen.add(ep_norm)

        for value in SUPPLIER_PRODUCT_TYPE_REPO_ENTRYPOINTS.get((normalized_product_type, normalized_supplier), ()):
            normalized = " ".join((value or "").split()).strip()
            if not normalized:
                continue
            key = normalized.lower().strip("/")
            if key in seen:
                continue
            seen.add(key)
            output.append(normalized)
        return tuple(output)

    def _collect_candidate_urls_from_repo_entrypoint(self, *, entrypoint: str) -> list[str]:
        # Bóc URL candidate từ sitemap, HTML hoặc text của entrypoint đã biết.
        import urllib.request

        request = urllib.request.Request(
            entrypoint,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=max(5, self._timeout_ms // 1000)) as response:
                content_type = (response.headers.get("Content-Type") or "").lower()
                body = response.read().decode("utf-8", errors="ignore")
        except Exception:
            return []
        candidate_urls: list[str] = []
        if entrypoint.lower().endswith(".xml") or "xml" in content_type:
            candidate_urls.extend(re.findall(r"<loc>(.*?)</loc>", body, flags=re.IGNORECASE))
        candidate_urls.extend(HTML_URL_PATTERN.findall(body or ""))
        candidate_urls.extend(re.findall(r"https?://[^\\s\"'<>]+", body or "", flags=re.IGNORECASE))
        return candidate_urls

    async def _seed_datasheet_urls_async(self, *, homepage: str, query: str) -> list[str]:
        # Chạy seeding async để tận dụng nguồn URL rẻ trước khi crawl sâu.
        try:
            from crawl4ai import AsyncUrlSeeder, SeedingConfig
        except Exception as exc:
            self._log_info(
                "supplier_url_seeding_unavailable",
                homepage=homepage,
                query=query,
                error=str(exc),
            )
            return []

        config_kwargs = {
            "source": self._url_seeding_source,
            "query": query,
            "pattern": self._url_seeding_pattern,
            "scoring_method": "bm25",
            "score_threshold": 0.0,
            "max_urls": self._url_seeding_max_urls,
            "live_check": self._url_seeding_live_check,
            "filter_nonsense_urls": False,
        }
        config = self._build_seeding_config(SeedingConfig, config_kwargs)
        if config is None:
            self._log_info(
                "supplier_url_seeding_config_failed",
                homepage=homepage,
                query=query,
            )
            return []

        seeder = AsyncUrlSeeder()
        try:
            if hasattr(seeder, "__aenter__") and hasattr(seeder, "__aexit__"):
                async with seeder as active:
                    seed_result = await self._invoke_async_url_seeder(active, homepage=homepage, config=config)
            else:
                seed_result = await self._invoke_async_url_seeder(seeder, homepage=homepage, config=config)
        except Exception as exc:
            self._log_info(
                "supplier_url_seeding_failed",
                homepage=homepage,
                query=query,
                error=str(exc),
            )
            return []
        finally:
            for closer_name in ("close", "aclose"):
                close_method = getattr(seeder, closer_name, None)
                if not callable(close_method):
                    continue
                try:
                    close_result = close_method()
                    if inspect.isawaitable(close_result):
                        await close_result
                except Exception:
                    pass

        return self._extract_urls_from_seed_result(seed_result)

    async def _invoke_async_url_seeder(self, seeder, *, homepage: str, config) -> object:
        # Gọi seeder theo nhiều tên method khác nhau vì mỗi version library có API hơi khác.
        methods = ("urls", "seed_urls", "run")
        errors: list[str] = []
        domain = self._extract_domain(homepage) or homepage
        args_candidates = (
            (homepage, config),
            (domain, config),
            (homepage,),
            (domain,),
        )
        for method_name in methods:
            method = getattr(seeder, method_name, None)
            if not callable(method):
                continue
            for args in args_candidates:
                try:
                    result = method(*args)
                    if inspect.isawaitable(result):
                        result = await result
                    return result
                except TypeError:
                    continue
                except Exception as exc:
                    errors.append(f"{method_name}: {exc}")
                    break
        detail = " | ".join(errors) if errors else "missing urls/seed_urls/run method"
        raise RuntimeError(f"Unable to invoke AsyncUrlSeeder: {detail}")

    def _run_async_with_timeout(
        self,
        coroutine,
        *,
        timeout_seconds: float,
        timeout_event: str,
        timeout_extra: dict[str, object] | None = None,
    ) -> list[str]:
        # Chạy coroutine trong thread riêng và cắt timeout để không làm kẹt crawler.
        holder: dict[str, object] = {"result": []}
        errors: list[Exception] = []

        def _worker() -> None:
            try:
                holder["result"] = asyncio.run(coroutine)
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=_worker, daemon=True, name="supplier-url-seeding")
        thread.start()
        thread.join(timeout=timeout_seconds)
        if thread.is_alive():
            fields = {"timeout_seconds": round(timeout_seconds, 3)}
            if timeout_extra:
                fields.update(timeout_extra)
            self._log_info(timeout_event, **fields)
            return []
        if errors:
            raise errors[0]
        result = holder.get("result")
        if isinstance(result, list):
            return result
        return []

    @staticmethod
    def _build_seeding_config(config_cls, config_kwargs: dict[str, object]):
        # Tạo config seeding theo kiểu mềm: thử full kwargs trước, rồi lọc theo signature nếu cần.
        try:
            return config_cls(**config_kwargs)
        except TypeError:
            pass
        try:
            signature = inspect.signature(config_cls)
        except (TypeError, ValueError):
            return None
        params = signature.parameters
        has_var_kwargs = any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values())
        if has_var_kwargs:
            try:
                return config_cls(**config_kwargs)
            except Exception:
                return None
        filtered = {key: value for key, value in config_kwargs.items() if key in params}
        if not filtered:
            return None
        try:
            return config_cls(**filtered)
        except Exception:
            return None

    @classmethod
    def _extract_urls_from_seed_result(cls, value) -> list[str]:
        # Kéo URL ra khỏi result dạng list/dict/object lồng nhau mà seeder có thể trả về.
        output: list[str] = []
        if value is None:
            return output
        if isinstance(value, str):
            output.append(value)
            return output
        if isinstance(value, dict):
            direct = cls._extract_url_from_seed_item(value)
            if direct:
                output.append(direct)
            for key in ("urls", "results", "items", "data", "records"):
                if key in value:
                    output.extend(cls._extract_urls_from_seed_result(value.get(key)))
            return output
        if isinstance(value, (list, tuple, set)):
            for item in value:
                output.extend(cls._extract_urls_from_seed_result(item))
            return output
        direct = cls._extract_url_from_seed_item(value)
        if direct:
            output.append(direct)
            return output
        nested_urls = getattr(value, "urls", None)
        if nested_urls is not None and nested_urls is not value:
            output.extend(cls._extract_urls_from_seed_result(nested_urls))
        return output

    @staticmethod
    def _extract_url_from_seed_item(value) -> str | None:
        # Cố gắng bóc URL từ từng item đơn lẻ bất kể là dict hay object.
        if isinstance(value, dict):
            for key in ("url", "loc", "href", "link"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    return candidate.strip()
            return None
        for attr in ("url", "loc", "href", "link"):
            candidate = getattr(value, attr, None)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        return None

    def _merge_urls(self, left: list[str], right: list[str]) -> list[str]:
        # Hợp nhất hai danh sách URL và giữ thứ tự xuất hiện đầu tiên của mỗi URL.
        output: list[str] = []
        seen: set[str] = set()
        for group in (left or [], right or []):
            for value in group:
                compare = self._normalize_compare_url(value)
                if not compare or compare in seen:
                    continue
                seen.add(compare)
                output.append(value)
        return output

    def _select_output_urls(self, *, urls: list[str], excluded_urls: set[str], max_results: int) -> list[str]:
        # Lọc cuối cùng trước khi trả ra:
        # bỏ URL trùng, bỏ URL đã loại và cắt theo `max_results`.
        limit = max(1, int(max_results))
        output: list[str] = []
        seen: set[str] = set()
        for value in urls or []:
            normalized = self._normalize_compare_url(value)
            if not normalized or normalized in seen or normalized in excluded_urls:
                continue
            seen.add(normalized)
            output.append(value)
            if len(output) >= limit:
                break
        return output

    @staticmethod
    def _sort_urls_by_query_relevance(*, urls: list[str], query: str) -> list[str]:
        # Sắp xếp URL theo độ khớp với query để datasheet gần nhất đứng trước.
        if not urls:
            return []
        query_tokens = SupplierDatasheetCrawler._query_tokens(query)
        return sorted(
            urls,
            key=lambda value: SupplierDatasheetCrawler._score_url_relevance(value, query_tokens),
            reverse=True,
        )

    @staticmethod
    def _score_url_relevance(url: str, query_tokens: tuple[str, ...]) -> int:
        # Chấm điểm URL theo dấu hiệu datasheet/spec và token từ query.
        lowered = (url or "").lower()
        score = 0
        if ".pdf" in lowered:
            score += 4
        if "datasheet" in lowered or "data-sheet" in lowered:
            score += 5
        if "specification" in lowered or "spec" in lowered:
            score += 2
        if PRODUCT_HINT_PATTERN.search(lowered):
            score += 1
        for token in query_tokens:
            if token in lowered:
                score += 3
        return score

    @staticmethod
    def _query_tokens(query: str | None) -> tuple[str, ...]:
        # Tách query thành token ngắn gọn để dùng khi tính relevance URL.
        parts = re.findall(r"[a-z0-9]+", (query or "").lower())
        filtered = [part for part in parts if len(part) >= 3]
        seen: set[str] = set()
        output: list[str] = []
        for value in filtered:
            if value in seen:
                continue
            seen.add(value)
            output.append(value)
        return tuple(output)

    @staticmethod
    def _is_crawlable_page_url(url: str) -> bool:
        # Chỉ crawl các URL có vẻ là page HTML, không phải file tĩnh hay PDF.
        parsed = urllib.parse.urlparse((url or "").strip())
        path = (parsed.path or "").lower()
        if not path:
            return True
        if path.endswith(".pdf"):
            return False
        for extension in NON_CRAWLABLE_EXTENSIONS:
            if path.endswith(extension):
                return False
        return True

    @staticmethod
    def _is_low_value_path(url: str) -> bool:
        # Path giá trị thấp thường là category phụ, legal, or trợ giúp nên ưu tiên bỏ qua.
        parsed = urllib.parse.urlparse((url or "").strip())
        path = (parsed.path or "").strip()
        if not path:
            return False
        return bool(LOW_VALUE_PATH_PATTERN.search(path))

    @staticmethod
    def _queue_priority_score(*, url: str, hint: str) -> int:
        # Ưu tiên queue theo URL/hint có tín hiệu datasheet mạnh hơn.
        score = 0
        lowered_url = (url or "").lower()
        lowered_hint = (hint or "").lower()
        if ".pdf" in lowered_url:
            score += 4
        if DOCUMENT_HINT_PATTERN.search(lowered_hint):
            score += 4
        if PRODUCT_HINT_PATTERN.search(lowered_hint):
            score += 2
        parsed = urllib.parse.urlparse((url or "").strip())
        path = (parsed.path or "").strip()
        if HIGH_VALUE_PATH_PATTERN.search(path):
            score += 2
        return score

    def _extract_datasheet_from_product_page(
        self,
        *,
        context,
        product_url: str,
        supplier_domain: str,
        allowed_document_domains: tuple[str, ...],
    ) -> str | None:
        urls = self._extract_datasheet_links_from_product_page(
            context=context,
            product_url=product_url,
            supplier_domain=supplier_domain,
            allowed_document_domains=allowed_document_domains,
            max_results=1,
        )
        if urls:
            return urls[0]
        return None

    def _extract_datasheet_links_from_product_page(
        self,
        *,
        context,
        product_url: str,
        supplier_domain: str,
        allowed_document_domains: tuple[str, ...],
        max_results: int | None = None,
    ) -> list[str]:
        # Khi đã vào product/support page, bước này bóc link tài liệu từ DOM/text
        # thay vì chỉ dựa vào URL seed ban đầu.
        limit = max(1, int(max_results if max_results is not None else self._max_result_links))
        if (
            self._is_probable_datasheet_url(product_url)
            and self._url_matches_any_domain(product_url, allowed_document_domains)
            and self._is_allowed_seed_language_url(product_url)
        ):
            return [product_url]

        page = context.new_page()
        try:
            page.set_default_timeout(self._timeout_ms)
            page.goto(product_url, wait_until="domcontentloaded")
            self._wait_after_action(page, min_delay_ms=100, max_delay_ms=350)
            self._dismiss_popups(page)

            direct = self._extract_datasheet_links_on_page(
                page,
                base_url=product_url,
                supplier_domain=supplier_domain,
                allowed_document_domains=allowed_document_domains,
                max_results=limit,
            )
            output: list[str] = list(direct)

            # Một số trang vendor chỉ hiện datasheet sau khi click nút download/spec.
            self._trigger_download_sections(page)
            self._wait_after_action(page)
            revealed = self._extract_datasheet_links_on_page(
                page,
                base_url=product_url,
                supplier_domain=supplier_domain,
                allowed_document_domains=allowed_document_domains,
                max_results=limit,
            )
            for value in revealed:
                if value not in output:
                    output.append(value)
            return output[:limit]
        except Exception:
            return []
        finally:
            page.close()

    def _extract_datasheet_links_on_page(
        self,
        page,
        *,
        base_url: str,
        supplier_domain: str,
        allowed_document_domains: tuple[str, ...],
        max_results: int | None = None,
    ) -> list[str]:
        limit = max(1, int(max_results if max_results is not None else self._max_result_links))
        links = page.locator("a[href]")
        total = min(links.count(), 300)
        output: list[str] = []
        seen: set[str] = set()
        for index in range(total):
            anchor = links.nth(index)
            try:
                raw_href = anchor.get_attribute("href") or ""
                text = (anchor.inner_text() or "").strip()
            except Exception:
                continue
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_href)
            if not normalized or normalized in seen:
                continue
            if not self._url_matches_any_domain(normalized, allowed_document_domains):
                continue
            if not self._is_allowed_seed_language_url(normalized):
                continue
            if not DOCUMENT_HINT_PATTERN.search(f"{text} {normalized}"):
                continue
            seen.add(normalized)
            output.append(normalized)
            if len(output) >= limit:
                break
        return output

    def _trigger_download_sections(self, page) -> None:
        # Click các nút download/spec phổ biến để lộ thêm tài liệu ẩn sau DOM động.
        for selector in DOWNLOAD_TRIGGER_SELECTORS:
            locator = page.locator(selector)
            count = min(locator.count(), 3)
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if candidate.is_visible():
                        candidate.click()
                except Exception:
                    continue

    @staticmethod
    def _normalize_url(*, base_url: str, raw_url: str) -> str | None:
        # Chuẩn hóa URL tương đối thành URL tuyệt đối và bỏ các link không crawl được.
        candidate = (raw_url or "").strip()
        if not candidate:
            return None
        if SKIP_LINK_PATTERN.search(candidate):
            return None
        absolute = urllib.parse.urljoin(base_url, candidate)
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        return absolute

    @staticmethod
    def _extract_domain(url: str | None) -> str:
        # Chuẩn hóa domain để so khớp ổn định, bỏ tiền tố www nếu có.
        parsed = urllib.parse.urlparse((url or "").strip())
        domain = (parsed.netloc or "").lower().strip()
        if domain.startswith("www."):
            return domain[4:]
        return domain

    @staticmethod
    def _url_matches_any_domain(url: str, domains: tuple[str, ...]) -> bool:
        # So khớp domain với một danh sách domain cho phép, tính cả subdomain.
        candidate_domain = SupplierDatasheetCrawler._extract_domain(url)
        if not candidate_domain:
            return False
        for domain in domains:
            normalized = SupplierDatasheetCrawler._extract_domain(f"https://{domain}")
            if not normalized:
                continue
            if candidate_domain == normalized or candidate_domain.endswith(f".{normalized}"):
                return True
        return False

    @staticmethod
    def _url_matches_any_prefix(url: str, prefixes: tuple[str, ...]) -> bool:
        # Kiểm tra URL có nằm trong một prefix đã cho hay không.
        if not prefixes:
            return True
        candidate = SupplierDatasheetCrawler._normalize_compare_url(url)
        if not candidate:
            return False
        for prefix in prefixes:
            normalized_prefix = SupplierDatasheetCrawler._normalize_compare_url(prefix)
            if not normalized_prefix:
                continue
            if candidate == normalized_prefix:
                return True
            if candidate.startswith(f"{normalized_prefix}/"):
                return True
            if candidate.startswith(f"{normalized_prefix}?"):
                return True
            if candidate.startswith(f"{normalized_prefix}#"):
                return True
        return False

    @staticmethod
    def _url_matches_domain(url: str, domain: str) -> bool:
        # So khớp domain đơn lẻ, cho phép subdomain.
        candidate_domain = SupplierDatasheetCrawler._extract_domain(url)
        if not candidate_domain:
            return False
        return candidate_domain == domain or candidate_domain.endswith(f".{domain}")

    @staticmethod
    def _allowed_document_domains_for_supplier(*, supplier: str | None, homepage: str | None) -> tuple[str, ...]:
        # Một số vendor dùng domain tài liệu riêng,
        # nên không thể giới hạn chỉ theo domain homepage.
        output: list[str] = []
        seen: set[str] = set()
        homepage_domain = SupplierDatasheetCrawler._extract_domain(homepage)
        for value in (homepage_domain, *SUPPLIER_ADDITIONAL_DOCUMENT_DOMAINS.get((supplier or "").strip(), ())):
            normalized = SupplierDatasheetCrawler._extract_domain(f"https://{value}") if value else ""
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(normalized)
        return tuple(output)

    @staticmethod
    def _allowed_crawl_prefixes_for_supplier(
        *,
        product_type: str | None,
        supplier: str | None,
        homepage: str | None,
    ) -> tuple[str, ...]:
        # Chỉ cho crawl trong các prefix đã curate sẵn để tránh lan sang khu vực ngoài ý định.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        output: list[str] = []
        seen: set[str] = set()
        configured = SUPPLIER_PRODUCT_TYPE_ALLOWED_CRAWL_PREFIXES.get(
            (normalized_product_type, normalized_supplier),
            (),
        )
        for value in (*configured, homepage or ""):
            normalized = SupplierDatasheetCrawler._normalize_compare_url(value)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(normalized)
        return tuple(output)

    @staticmethod
    def _direct_discovery_model_limit_for_supplier(
        *,
        product_type: str | None,
        supplier: str | None,
        max_results: int,
    ) -> int:
        # Giới hạn số model đem đi direct discovery cho từng vendor.
        limit = max(1, int(max_results))
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        override = SUPPLIER_PRODUCT_TYPE_DIRECT_DISCOVERY_MODEL_LIMITS.get(
            (normalized_product_type, normalized_supplier)
        )
        if override is not None:
            limit = min(limit, max(1, int(override)))
        return limit

    @staticmethod
    def _direct_discovery_worker_count_for_supplier(*, product_type: str | None, supplier: str | None) -> int:
        # Số worker song song cho direct discovery, có thể hạ/tăng theo vendor.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        return max(
            1,
            int(
                SUPPLIER_PRODUCT_TYPE_DIRECT_DISCOVERY_WORKERS.get(
                    (normalized_product_type, normalized_supplier),
                    4,
                )
            ),
        )

    @staticmethod
    def _should_skip_site_crawl_for_supplier(*, product_type: str | None, supplier: str | None) -> bool:
        # Một số cặp vendor/product_type chỉ nên dừng ở direct discovery, không crawl site sâu.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        return (normalized_product_type, normalized_supplier) in SUPPLIER_PRODUCT_TYPE_DIRECT_DISCOVERY_ONLY

    def _request_text_url(
        self,
        *,
        url: str,
        query_params: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        # Wrapper HTTP đơn giản bằng urllib để lấy text mà không cần Playwright.
        import urllib.request

        target = self._build_request_url(url=url, query_params=query_params)
        request = urllib.request.Request(
            target,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept-Language": "en-US,en;q=0.9",
                **(headers or {}),
            },
        )
        with urllib.request.urlopen(request, timeout=max(5, self._timeout_ms // 1000)) as response:
            return response.read().decode("utf-8", errors="ignore")

    def _request_json_url(
        self,
        *,
        url: str,
        query_params: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, object]:
        # Parse JSON từ text wrapper ở trên và giữ fallback an toàn về dict rỗng.
        body = self._request_text_url(url=url, query_params=query_params, headers=headers)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            return {}
        return payload

    def _fetch_page_html_with_playwright(self, *, url: str) -> str:
        # Fallback nặng hơn: dùng Playwright khi HTML tĩnh không đủ để bóc link.
        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            return ""
        try:
            with sync_playwright() as playwright:
                session_profile = build_session_profile(
                    locale=self._locale,
                    timezone_id=self._timezone_id,
                )
                browser = playwright.chromium.launch(
                    headless=self._headless,
                    args=chromium_launch_args(),
                )
                context_options = {"ignore_https_errors": True}
                if self._stealth_enabled:
                    context_options.update(
                        user_agent=session_profile.user_agent,
                        viewport=session_profile.viewport,
                        locale=session_profile.locale,
                        timezone_id=session_profile.timezone_id,
                    )
                context = browser.new_context(**context_options)
                if self._stealth_enabled:
                    try:
                        context.add_init_script(STEALTH_INIT_SCRIPT)
                    except Exception:
                        pass
                    try:
                        context.set_extra_http_headers({"Accept-Language": "en-US,en;q=0.9"})
                    except Exception:
                        pass
                page = context.new_page()
                try:
                    page.set_default_timeout(self._timeout_ms)
                    page.goto(url, wait_until="domcontentloaded")
                    self._wait_after_action(page, min_delay_ms=120, max_delay_ms=420)
                    self._dismiss_popups(page)
                    return page.content() or ""
                finally:
                    page.close()
                    context.close()
                    browser.close()
        except Exception:
            return ""

    @staticmethod
    def _build_request_url(*, url: str, query_params: dict[str, object] | None = None) -> str:
        # Ghép query string vào URL nhưng bỏ các tham số rỗng/None.
        if not query_params:
            return url
        encoded = urllib.parse.urlencode(
            {
                key: value
                for key, value in (query_params or {}).items()
                if value is not None and str(value).strip() != ""
            },
            doseq=True,
        )
        if not encoded:
            return url
        separator = "&" if "?" in url else "?"
        return f"{url}{separator}{encoded}"

    @staticmethod
    def _fallback_crawl_limit_for_supplier(
        *,
        product_type: str | None,
        supplier: str | None,
        max_results: int,
        max_crawl_pages: int | None = None,
    ) -> int:
        # Giới hạn crawl fallback để không đi quá sâu ngoài ý định của vendor.
        limit = min(
            max(10, int(max_crawl_pages if max_crawl_pages is not None else 1200)),
            max(8, int(max_results) * 4),
        )
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        override = SUPPLIER_PRODUCT_TYPE_FALLBACK_CRAWL_LIMITS.get(
            (normalized_product_type, normalized_supplier)
        )
        if override is not None:
            limit = min(limit, max(5, int(override)))
        return limit

    @staticmethod
    def _max_output_urls_for_supplier(
        *,
        product_type: str | None,
        supplier: str | None,
        max_results: int,
    ) -> int:
        # Mỗi vendor có thể có trần output riêng, luôn lấy min với max_results.
        limit = max(1, int(max_results))
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        override = SUPPLIER_PRODUCT_TYPE_MAX_OUTPUT_URLS.get(
            (normalized_product_type, normalized_supplier)
        )
        if override is not None:
            limit = min(limit, max(1, int(override)))
        return limit

    @staticmethod
    def _crawl_stall_limit_for_supplier(*, product_type: str | None, supplier: str | None) -> int:
        # Số page đứng yên liên tiếp trước khi xem là crawl bị khựng.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        return max(
            4,
            int(
                SUPPLIER_PRODUCT_TYPE_CRAWL_STALL_LIMITS.get(
                    (normalized_product_type, normalized_supplier),
                    20,
                )
            ),
        )

    @staticmethod
    def _fallback_extract_page_limit_for_supplier(*, product_type: str | None, supplier: str | None) -> int:
        # Số page tối đa cho nhánh fallback extract khi crawl chính không đủ dữ liệu.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        return max(
            4,
            int(
                SUPPLIER_PRODUCT_TYPE_FALLBACK_EXTRACT_PAGE_LIMITS.get(
                    (normalized_product_type, normalized_supplier),
                    30,
                )
            ),
        )

    @staticmethod
    def _should_stop_crawl_early(
        *,
        datasheet_candidate_count: int,
        stagnant_pages: int,
        stall_limit: int,
    ) -> bool:
        # Khi đã có đủ candidate mà crawl cứ đứng lại, dừng sớm để tiết kiệm thời gian.
        if datasheet_candidate_count < 40:
            return False
        return stagnant_pages >= max(4, int(stall_limit))

    @staticmethod
    def _is_denied_crawl_path(*, url: str, product_type: str | None, supplier: str | None) -> bool:
        # Chặn những path đã biết là không có giá trị cho vendor/product_type này.
        parsed = urllib.parse.urlparse((url or "").strip())
        path = (parsed.path or "").lower().strip()
        if not path:
            return False
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        fragments = SUPPLIER_PRODUCT_TYPE_DENIED_CRAWL_PATH_FRAGMENTS.get(
            (normalized_product_type, normalized_supplier),
            (),
        )
        for fragment in fragments:
            normalized_fragment = (fragment or "").strip().lower()
            if normalized_fragment and normalized_fragment in path:
                return True
        return False

    @staticmethod
    def _filter_datasheet_urls_for_supplier(
        *,
        urls: list[str],
        product_type: str | None,
        supplier: str | None,
    ) -> list[str]:
        # Loại các URL datasheet mà mình biết chắc là không phù hợp cho vendor/product_type này.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        normalized_supplier = " ".join((supplier or "").split()).strip()
        fragments = SUPPLIER_PRODUCT_TYPE_DENIED_DATASHEET_URL_FRAGMENTS.get(
            (normalized_product_type, normalized_supplier),
            (),
        )
        if not fragments:
            return urls
        output: list[str] = []
        for url in urls:
            lowered = (url or "").lower()
            if any((fragment or "").strip().lower() in lowered for fragment in fragments):
                continue
            output.append(url)
        return output

    @staticmethod
    def _is_probable_datasheet_url(url: str) -> bool:
        # Heuristic nhẹ để nhận diện URL gần như chắc chắn là datasheet/doc chính.
        lowered = (url or "").lower()
        for pattern in PRIMARY_DATASHEET_URL_PATTERNS:
            if pattern.search(lowered):
                return True
        return ".pdf" in lowered or "datasheet" in lowered or "specification" in lowered

    @staticmethod
    def _is_allowed_seed_language_url(url: str) -> bool:
        # Chỉ giữ các URL có ngôn ngữ seed phù hợp với luồng crawl hiện tại.
        parsed = urllib.parse.urlparse((url or "").strip())
        source = " ".join(
            part
            for part in (
                parsed.path or "",
                parsed.query or "",
                parsed.fragment or "",
            )
            if part
        ).lower()
        if not source:
            return True

        detected_codes: set[str] = set()
        for match in LANGUAGE_CODE_PATTERN.finditer(source):
            base_code = (match.group(1) or "").lower()
            if base_code in KNOWN_LANGUAGE_CODES:
                detected_codes.add(base_code)

        if not detected_codes:
            return True
        return detected_codes.issubset(ALLOWED_SEED_LANGUAGE_CODES)

    @staticmethod
    def _is_primary_datasheet_url(url: str) -> bool:
        # URL primary là URL tài liệu chính, không phải manual hay tài liệu phụ.
        lowered = (url or "").lower()
        if not lowered:
            return False
        for pattern in PRIMARY_DATASHEET_URL_PATTERNS:
            if pattern.search(lowered):
                return True
        if ".pdf" not in lowered:
            return False
        if AUXILIARY_DOCUMENT_HINT_PATTERN.search(lowered):
            return False
        return bool(PRIMARY_DATASHEET_HINT_PATTERN.search(lowered))

    def _filter_primary_datasheet_urls(self, urls: list[str]) -> list[str]:
        if not urls:
            return []
        # Ưu tiên URL "primary" trước để UI và pipeline dùng datasheet chính thay vì tài liệu phụ.
        output: list[str] = []
        seen: set[str] = set()
        for url in urls:
            if not self._is_primary_datasheet_url(url):
                continue
            normalized = self._normalize_compare_url(url)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(url)
        return output

    @staticmethod
    def _normalize_compare_url(url: str | None) -> str:
        # Chuẩn hóa URL để so trùng ổn định: lowercase và bỏ slash cuối.
        candidate = (url or "").strip().lower()
        if not candidate:
            return ""
        return candidate.rstrip("/")

    def _wait_after_action(self, page, *, min_delay_ms: int | None = None, max_delay_ms: int | None = None) -> None:
        # Sau mỗi click hoặc chuyển trang, chừa một khoảng nghỉ ngắn để DOM
        # kịp render và giảm rủi ro gặp race condition.
        wait_for_timeout = getattr(page, "wait_for_timeout", None)
        if callable(wait_for_timeout):
            lower = self._min_action_delay_ms if min_delay_ms is None else max(0, int(min_delay_ms))
            upper = self._max_action_delay_ms if max_delay_ms is None else max(lower, int(max_delay_ms))
            wait_for_timeout(random_delay_ms(lower, upper))

    def _dismiss_popups(self, page) -> None:
        # Đóng các popup/consent thường gặp để overlay không chặn thao tác crawl.
        selectors = (
            "button:has-text('Accept')",
            "button:has-text('I Agree')",
            "button:has-text('OK')",
            "button:has-text('Close')",
            "button[aria-label*='close' i]",
            ".close",
            ".modal-close",
            ".cookie-accept",
        )
        for selector in selectors:
            locator = page.locator(selector)
            if locator.count() <= 0:
                continue
            try:
                locator.first.click(timeout=700)
            except Exception:
                continue

    def _log_info(self, event: str, **extra_fields) -> None:
        # Wrapper nhỏ cho log có cấu trúc; nếu logger lỗi thì bỏ qua
        # để crawler không bị dừng giữa chừng.
        if self._logger is None:
            return
        try:
            self._logger.info(event, extra={"event": event, **extra_fields})
        except Exception:
            pass

    @staticmethod
    def _update_progress(progress_state: dict[str, object] | None, **fields) -> None:
        # Cập nhật trạng thái progress theo kiểu an toàn: bỏ field rỗng,
        # chuẩn hóa error về `last_error`, rồi merge vào state hiện có.
        if not isinstance(progress_state, dict):
            return
        sanitized: dict[str, object] = {}
        for key, value in fields.items():
            if value is None:
                continue
            sanitized[key] = value
        if not sanitized:
            return
        if "error" in sanitized:
            sanitized["last_error"] = sanitized.pop("error")
        progress_state.update(sanitized)
