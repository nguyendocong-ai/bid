from __future__ import annotations

import datetime
import email.utils
import html
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
# `ProductMatcher` là lớp nối giữa search web, nhận diện model,
# và chọn datasheet/product URL phù hợp nhất.
from dataclasses import dataclass


# Fallback domain theo product_type để ưu tiên nguồn chính hãng khi tìm product URL.
OFFICIAL_DOMAIN_HINTS = {
    "Camera": ("axis.com", "hikvision.com", "hanwhavision.com", "dahuasecurity.com", "dahuatech.com", "dahuavietnam.com.vn", "dahua.vn"),
    "Network switch": ("cisco.com", "meraki.com", "juniper.net", "arubanetworks.com", "hpe.com"),
    "Server": ("lenovopress.lenovo.com", "lenovo.com", "hpe.com", "dell.com", "supermicro.com"),
    "Computer": ("dell.com", "hp.com", "lenovo.com", "asus.com", "acer.com"),
    "Computer accessory": ("startech.com", "i-tec.pro", "kensington.com", "ergonomic.solutions"),
    "Monitor": ("lg.com", "samsung.com", "iiyama.com", "dell.com"),
    "Storage device": ("synology.com", "qnap.com", "seagate.com", "wd.com", "westerndigital.com", "dahuasecurity.com", "dahuatech.com", "dahuavietnam.com.vn", "dahua.vn"),
    "Cable": ("corning.com", "commscope.com", "panduit.com", "legrand.com", "belden.com"),
    "Conduit": ("legrand.com", "panduit.com", "schneider-electric.com"),
    "Fiber enclosure": ("commscope.com", "corning.com", "panduit.com", "legrand.com"),
    "Network cabinet": ("apc.com", "rittal.com", "legrand.com"),
    "Video converter": ("kramerav.com", "aten.com", "crestron.com"),
}
# Một số product_type cần alias query rộng hơn để search ra datasheet dễ hơn.
PRODUCT_TYPE_DATASHEET_QUERY_ALIASES = {
    "Monitor": (
        "commercial display",
        "digital signage display",
        "professional display",
        "large format display",
    ),
    "Computer": (
        "workstation",
        "desktop",
        "mini pc",
        "thin client",
        "all in one pc",
    ),
    "Computer accessory": (
        "docking station",
        "usb-c dock",
        "pos mount",
        "screen mount",
        "vesa mount",
    ),
    "Network switch": (
        "ethernet switch",
        "managed switch",
    ),
    "Storage device": (
        "network video recorder",
        "digital video recorder",
        "nas",
        "nvr",
        "dvr",
        "xvr",
        "dahua nvr",
        "dahua dvr",
    ),
    "Camera": (
        "ip camera",
        "ptz camera",
        "dome camera",
        "bullet camera",
        "thermal camera",
        "full-color camera",
        "wizmind camera",
        "wizsense camera",
        "hdcvi camera",
        "eyeball camera",
        "panoramic camera",
    ),
}
# Gợi ý supplier mặc định cho từng product_type khi người dùng không cung cấp hint.
SUPPLIER_HINTS_BY_PRODUCT_TYPE = {
    "Camera": ("Axis", "Hikvision", "Dahua", "Hanwha Vision", "Bosch"),
    "Network switch": ("Cisco", "Juniper", "HPE Aruba", "Ruijie", "MikroTik", "Dahua"),
    "Server": ("Lenovo", "HPE", "Dell", "Supermicro", "Fujitsu"),
    "Computer": ("Dell", "HP", "Lenovo", "ASUS", "Acer"),
    "Computer accessory": ("StarTech.com", "i-tec", "Kensington", "Ergonomic Solutions", "Lenovo"),
    "Monitor": ("LG", "Samsung", "iiyama", "Dell", "Sony", "Dahua"),
    "Storage device": ("Synology", "QNAP", "Seagate", "Western Digital", "Toshiba", "Dahua"),
    "Cable": ("Corning", "CommScope", "Panduit", "Legrand", "Belden"),
    "Conduit": ("Legrand", "Panduit", "Schneider Electric", "Dura-Line"),
    "Fiber enclosure": ("CommScope", "Corning", "Panduit", "Legrand", "Dintek"),
    "Network cabinet": ("APC", "Rittal", "Legrand", "Schneider Electric", "Dintek"),
    "Video converter": ("Kramer", "ATEN", "Crestron", "Aurora Multimedia", "WyreStorm"),
}
# Map supplier -> domain chính hãng để filter search result tốt hơn.
SUPPLIER_DOMAIN_HINTS = {
    "Axis": ("axis.com",),
    "Hikvision": ("hikvision.com",),
    "Dahua": ("dahuatech.com", "dahuasecurity.com", "dahuavietnam.com.vn", "dahua.vn"),
    "Bosch": ("boschsecurity.com", "bosch.com"),
    "Hanwha Vision": ("hanwhavision.com", "hanwha-security.com"),
    "Cisco": ("cisco.com", "meraki.com"),
    "HPE Aruba": ("arubanetworks.com", "hpe.com"),
    "Juniper": ("juniper.net",),
    "MikroTik": ("mikrotik.com",),
    "Ruijie": ("ruijienetworks.com",),
    "Dell": ("dell.com",),
    "HP": ("hp.com",),
    "HPE": ("hpe.com",),
    "Lenovo": ("lenovo.com", "lenovopress.lenovo.com"),
    "Supermicro": ("supermicro.com",),
    "Fujitsu": ("fujitsu.com",),
    "ASUS": ("asus.com",),
    "Acer": ("acer.com",),
    "LG": ("lg.com",),
    "Samsung": ("samsung.com",),
    "iiyama": ("iiyama.com",),
    "Sony": ("sony.com",),
    "Panasonic": ("panasonic.com",),
    "Seagate": ("seagate.com",),
    "Western Digital": ("wd.com", "westerndigital.com"),
    "Toshiba": ("toshiba.com",),
    "Synology": ("synology.com",),
    "QNAP": ("qnap.com",),
    "CommScope": ("commscope.com",),
    "Corning": ("corning.com",),
    "Belden": ("belden.com",),
    "Panduit": ("panduit.com",),
    "Legrand": ("legrand.com",),
    "APC": ("apc.com",),
    "Rittal": ("rittal.com",),
    "Schneider Electric": ("se.com", "schneider-electric.com"),
    "Dintek": ("dintek.com",),
    "Kramer": ("kramerav.com",),
    "ATEN": ("aten.com",),
    "Crestron": ("crestron.com",),
    "WyreStorm": ("wyrestorm.com",),
    "Aurora Multimedia": ("auroramm.com",),
}

MODEL_PATTERN = re.compile(r"\b([A-Z]{2,}[A-Z0-9\-]{2,})\b")
URL_PATTERN = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)
MODEL_STOPWORDS = {
    "IP",
    "RJ",
    "RS",
    "USB",
    "HDMI",
    "VGA",
    "SATA",
    "RAID",
    "ONVIF",
    "POE",
    "CE",
    "FCC",
    "ROHS",
    "IEEE",
    "TCPIP",
    "TCP",
    "SFF",
    "DDM",
    "MAC",
    "CPU",
    "RAM",
    "DRAM",
    "MIPS",
}
MODEL_EXCLUDED_PATTERN = re.compile(
    r"^(IP\d+|RS\d+|RJ\d+|USB\d*|HDMI|VGA|SATA\d*|RAID\d*|ONVIF|POE\+?|CE|FCC|ROHS|IK\d+|H265\+?|H264\+?|G\d+|SFF-?\d+|M\d+)$",
    re.IGNORECASE,
)
MODEL_MUST_HAVE_PATTERN = re.compile(r"(?=.*[A-Z])(?=.*\d)")
PRODUCT_INFO_FIELD_PATTERN = re.compile(
    r"(?im)\b(model|model\s*name|product|product\s*name|series|part\s*number|part\s*no\.?)\s*[:\-]\s*([^\n\r|]{3,140})"
)
GENERIC_NAME_STOPWORDS = {
    "datasheet",
    "technical datasheet",
    "technical data sheet",
    "data sheet",
    "specification",
    "technical specification",
    "product specification",
    "overview",
    "features",
}
DATASHEET_HIGHLIGHT_KEYWORDS = (
    "resolution",
    "throughput",
    "capacity",
    "power",
    "voltage",
    "ports",
    "interface",
    "memory",
    "storage",
    "cpu",
    "weight",
    "dimension",
    "speed",
)
SPEC_UNIT_PATTERN = re.compile(
    r"\b(mm|cm|m|inch|inches|mp|fps|gbps|mbps|ghz|mhz|tb|gb|w|v|a|db|kg|g|mah|port|ports)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProductMatchResult:
    matched_product_name: str | None
    datasheet_url: str | None


@dataclass(frozen=True)
class ProductProfile:
    product_type: str
    supplier: str | None
    product_name: str | None
    model_hint: str | None
    datasheet_url: str | None
    datasheet_domain: str | None
    summary_text: str


class ProductMatcher:
    def __init__(
        self,
        enable_web_search: bool = True,
        enable_supplier_discovery_web_search: bool = True,
        enable_datasheet_web_search: bool = True,
        supplier_site_search_enabled: bool = False,
        supplier_site_search_headless: bool = True,
        supplier_site_search_timeout_ms: int = 20000,
        supplier_site_search_max_result_links: int = 8,
        supplier_site_search_max_crawl_pages: int = 1200,
        supplier_site_search_min_action_delay_ms: int = 250,
        supplier_site_search_max_action_delay_ms: int = 1000,
        supplier_site_search_locale: str = "en-US",
        supplier_site_search_timezone_id: str = "UTC",
        supplier_site_search_stealth_enabled: bool = True,
        supplier_site_url_seeding_enabled: bool = True,
        supplier_site_url_seeding_source: str = "sitemap+cc",
        supplier_site_url_seeding_max_urls: int = 4000,
        supplier_site_url_seeding_live_check: bool = False,
        supplier_site_url_seeding_pattern: str = "*.pdf",
        supplier_site_seed_only_mode: bool = True,
        supplier_site_seed_cache_enabled: bool = False,
        supplier_site_seed_cache_file: str | None = None,
        logger=None,
        timeout_seconds: int = 8,
        search_retry_attempts: int = 3,
        search_backoff_base_seconds: float = 1.0,
        search_backoff_max_seconds: float = 8.0,
        search_min_interval_seconds: float = 0.5,
        search_providers: tuple[str, ...] | None = None,
        search_result_limit: int = 20,
    ) -> None:
        # Constructor này gom 3 nhóm cấu hình chính:
        # bật/tắt web search, cấu hình supplier-site crawler, và tham số retry/cooldown cho search engine.
        self._enable_web_search = bool(enable_web_search)
        self._enable_supplier_discovery_web_search = (
            self._enable_web_search and bool(enable_supplier_discovery_web_search)
        )
        self._enable_datasheet_web_search = self._enable_web_search and bool(enable_datasheet_web_search)
        self._logger = logger
        self._timeout_seconds = timeout_seconds
        self._search_retry_attempts = max(1, int(search_retry_attempts))
        self._search_backoff_base_seconds = max(0.0, float(search_backoff_base_seconds))
        self._search_backoff_max_seconds = max(self._search_backoff_base_seconds, float(search_backoff_max_seconds))
        self._search_min_interval_seconds = max(0.0, float(search_min_interval_seconds))
        self._search_providers = self._normalize_search_providers(search_providers)
        self._search_result_limit = max(1, min(20, int(search_result_limit)))
        self._search_cache: dict[str, list[str]] = {}
        self._supplier_discovery_cache: dict[str, tuple[str, ...]] = {}
        self._last_search_request_monotonic = 0.0
        self._search_provider_cooldown_until: dict[str, float] = {}
        self._supplier_site_search_enabled = bool(supplier_site_search_enabled)
        self._supplier_site_crawler = None
        if self._supplier_site_search_enabled:
            try:
                from src.crawler.supplier_datasheet import SupplierDatasheetCrawler

                self._supplier_site_crawler = SupplierDatasheetCrawler(
                    timeout_ms=supplier_site_search_timeout_ms,
                    headless=supplier_site_search_headless,
                    max_result_links=supplier_site_search_max_result_links,
                    max_crawl_pages=supplier_site_search_max_crawl_pages,
                    min_action_delay_ms=supplier_site_search_min_action_delay_ms,
                    max_action_delay_ms=supplier_site_search_max_action_delay_ms,
                    locale=supplier_site_search_locale,
                    timezone_id=supplier_site_search_timezone_id,
                    stealth_enabled=supplier_site_search_stealth_enabled,
                    url_seeding_enabled=supplier_site_url_seeding_enabled,
                    url_seeding_source=supplier_site_url_seeding_source,
                    url_seeding_max_urls=supplier_site_url_seeding_max_urls,
                    url_seeding_live_check=supplier_site_url_seeding_live_check,
                    url_seeding_pattern=supplier_site_url_seeding_pattern,
                    seed_only_mode=supplier_site_seed_only_mode,
                    seed_cache_enabled=supplier_site_seed_cache_enabled,
                    seed_cache_file=supplier_site_seed_cache_file,
                    logger=logger,
                )
            except Exception as exc:  # pragma: no cover - optional runtime dependencies
                self._supplier_site_crawler = None
                if self._logger is not None:
                    self._logger.info(
                        "supplier_site_search_init_failed",
                        extra={"event": "supplier_site_search_init_failed", "error": str(exc)},
                    )

    @staticmethod
    def supplier_hints_for_product_type(product_type: str | None) -> tuple[str, ...]:
        # Lấy danh sách supplier gợi ý theo product_type nếu người gọi không truyền hint riêng.
        if not product_type:
            return ()
        return SUPPLIER_HINTS_BY_PRODUCT_TYPE.get(product_type, ())

    def match(
        self,
        product_type: str,
        technical_spec_text: str,
        supplier_hints: tuple[str, ...] | list[str] | None = None,
    ) -> ProductMatchResult:
        # Entry point chính: rút model hint từ spec rồi thử tìm datasheet URL phù hợp.
        search_text = self._sanitize_search_text(technical_spec_text)
        model_hint = self._extract_model_hint(search_text)
        normalized_suppliers = self._normalize_supplier_hints(supplier_hints, product_type=product_type)
        matched_name: str | None = model_hint
        datasheet_url: str | None = None

        if self._enable_datasheet_web_search and matched_name:
            datasheet_url = self._search_datasheet_url(
                product_type=product_type,
                matched_product_name=matched_name,
                model_hint=model_hint,
                supplier_hints=normalized_suppliers,
            )

        return ProductMatchResult(matched_product_name=matched_name, datasheet_url=datasheet_url)

    def search_datasheet_by_product_type(
        self,
        product_type: str,
        supplier_hints: tuple[str, ...] | list[str] | None = None,
        excluded_urls: set[str] | None = None,
    ) -> str | None:
        # Wrapper tiện dụng: lấy 1 datasheet URL tốt nhất cho product_type.
        urls = self.search_datasheets_by_product_type(
            product_type=product_type,
            supplier_hints=supplier_hints,
            excluded_urls=excluded_urls,
            max_results=1,
        )
        if urls:
            return urls[0]
        return None

    def search_datasheets_by_product_type(
        self,
        product_type: str,
        supplier_hints: tuple[str, ...] | list[str] | None = None,
        excluded_urls: set[str] | None = None,
        max_results: int = 20,
    ) -> list[str]:
        # Luồng chính để lấy nhiều datasheet URL:
        # ưu tiên supplier-site search, rồi mới fallback sang web search tổng quát.
        limit = max(1, int(max_results))
        excluded = self._normalize_excluded_urls(excluded_urls)
        seen: set[str] = set()
        output: list[str] = []
        normalized_suppliers = self._normalize_supplier_hints(supplier_hints, product_type=product_type)
        supplier_site_urls = self._search_datasheets_from_supplier_site(
            product_type=product_type,
            supplier_hints=normalized_suppliers,
            excluded_urls=excluded,
            max_results=limit,
        )
        for url in supplier_site_urls:
            normalized = self._normalize_url_for_compare(url)
            if not normalized or normalized in excluded or normalized in seen:
                continue
            seen.add(normalized)
            output.append(url)
            if len(output) >= limit:
                return output
        if not self._enable_datasheet_web_search:
            return output
        preferred_domains = self._preferred_domains_for_suppliers(
            product_type=product_type,
            supplier_hints=normalized_suppliers,
        )
        queries = self._build_product_type_datasheet_queries(
            product_type=product_type,
            supplier_hints=normalized_suppliers,
            preferred_domains=preferred_domains,
        )
        for query in queries:
            urls = self._search_urls(query)
            urls = self._filter_urls_by_domains(urls, preferred_domains)
            if not urls:
                continue
            for url in urls:
                normalized = self._normalize_url_for_compare(url)
                if not normalized or normalized in excluded or normalized in seen:
                    continue
                if not self._is_probable_datasheet(url):
                    continue
                seen.add(normalized)
                output.append(url)
                if len(output) >= limit:
                    return output
        return output

    def discover_suppliers_by_product_type(
        self,
        product_type: str,
        max_suppliers: int = 5,
    ) -> tuple[str, ...]:
        # Tìm supplier khả dĩ cho product_type bằng web search, rồi trộn với hint mặc định.
        normalized_product_type = " ".join((product_type or "").split()).strip()
        if not normalized_product_type:
            return ()

        limit = max(1, int(max_suppliers))
        cache_key = normalized_product_type.lower()
        cached = self._supplier_discovery_cache.get(cache_key)
        if cached is not None:
            return cached[:limit]

        fallback_suppliers = self.supplier_hints_for_product_type(normalized_product_type)
        if not self._enable_supplier_discovery_web_search:
            self._supplier_discovery_cache[cache_key] = fallback_suppliers
            return fallback_suppliers[:limit]

        discovery_limit = max(limit, 10)
        discovered: list[str] = []
        seen: set[str] = set()
        queries = self._build_supplier_discovery_queries(
            product_type=normalized_product_type,
            supplier_hints=fallback_suppliers,
        )
        for query in queries:
            urls = self._search_urls(query)
            for url in urls:
                supplier = self._supplier_from_domain(self._extract_domain(url))
                if not supplier:
                    continue
                key = supplier.lower()
                if key in seen:
                    continue
                seen.add(key)
                discovered.append(supplier)
                if len(discovered) >= discovery_limit:
                    break
            if len(discovered) >= discovery_limit:
                break

        for supplier in fallback_suppliers:
            key = supplier.lower()
            if key in seen:
                continue
            seen.add(key)
            discovered.append(supplier)
            if len(discovered) >= discovery_limit:
                break

        result = tuple(discovered)
        self._supplier_discovery_cache[cache_key] = result
        return result[:limit]

    def _extract_model_hint(self, text: str) -> str | None:
        # Rút model code đầu tiên đủ "giống model" từ text đã sanitize.
        for match in MODEL_PATTERN.findall(text or ""):
            candidate = match.strip().upper()
            if not candidate:
                continue
            if not self._is_valid_model_hint(candidate):
                continue
            return candidate
        return None

    def _search_product_name(
        self,
        product_type: str,
        search_text: str,
        model_hint: str | None,
        supplier_hints: tuple[str, ...],
    ) -> str | None:
        # Dùng search engine để suy ra product name từ query + model hint.
        queries = self._build_product_name_queries(
            search_text=search_text,
            supplier_hints=supplier_hints,
        )
        for query in queries:
            urls = self._search_urls(query)
            selected = self._select_best_product_url(
                product_type=product_type,
                urls=urls,
                model_hint=model_hint,
            )
            if selected:
                matched_name = model_hint or self._infer_name_from_url(selected)
                if matched_name and self._is_valid_matched_name(matched_name):
                    return matched_name
        return None

    def _search_datasheet_url(
        self,
        product_type: str,
        matched_product_name: str,
        model_hint: str | None,
        supplier_hints: tuple[str, ...],
    ) -> str | None:
        # Tìm URL datasheet tốt nhất cho một product name đã xác định.
        preferred_domains = self._preferred_domains_for_suppliers(
            product_type=product_type,
            supplier_hints=supplier_hints,
        )
        queries = self._build_datasheet_queries(
            product_type=product_type,
            matched_product_name=matched_product_name,
            supplier_hints=supplier_hints,
            preferred_domains=preferred_domains,
        )
        for query in queries:
            urls = self._search_urls(query)
            urls = self._filter_urls_by_domains(urls, preferred_domains)
            if not urls:
                continue
            selected = self._select_best_datasheet_url(
                product_type=product_type,
                urls=urls,
                model_hint=model_hint or matched_product_name,
                preferred_domains=preferred_domains,
            )
            if selected:
                return selected
        return None

    def _search_datasheet_from_supplier_site(
        self,
        *,
        product_type: str,
        supplier_hints: tuple[str, ...],
    ) -> str | None:
        # Lấy 1 URL datasheet đầu tiên từ luồng supplier-site search.
        urls = self._search_datasheets_from_supplier_site(
            product_type=product_type,
            supplier_hints=supplier_hints,
            excluded_urls=set(),
            max_results=1,
        )
        if urls:
            return urls[0]
        return None

    def _search_datasheets_from_supplier_site(
        self,
        *,
        product_type: str,
        supplier_hints: tuple[str, ...],
        excluded_urls: set[str],
        max_results: int,
    ) -> list[str]:
        # Wrapper cho crawler supplier-site, có guard khi feature bị tắt hoặc crawler chưa khởi tạo.
        if not self._supplier_site_search_enabled:
            return []
        if self._supplier_site_crawler is None:
            return []
        if not supplier_hints:
            return []
        try:
            urls = self._supplier_site_crawler.search_datasheets(
                product_type=product_type,
                supplier_hints=supplier_hints,
                excluded_urls=excluded_urls,
                max_results=max_results,
            )
            return list(urls or [])
        except Exception as exc:
            if self._logger is not None:
                self._logger.info(
                    "supplier_site_search_failed",
                    extra={
                        "event": "supplier_site_search_failed",
                        "product_type": product_type,
                        "error": str(exc),
                    },
                )
            return []

    @staticmethod
    def _build_product_name_queries(search_text: str, supplier_hints: tuple[str, ...]) -> list[str]:
        # Tạo query ngắn gọn cho bài toán đoán product name.
        normalized = " ".join((search_text or "").split())
        if not normalized:
            return []
        queries = [normalized[:350]]
        for supplier in supplier_hints[:2]:
            queries.append(f"{supplier} {normalized}"[:350])
        return ProductMatcher._dedupe_queries(queries)

    @staticmethod
    def _build_datasheet_queries(
        product_type: str,
        matched_product_name: str,
        supplier_hints: tuple[str, ...],
        preferred_domains: tuple[str, ...] = (),
    ) -> list[str]:
        # Tạo query nhiều lớp: tên model, product_type, supplier, rồi domain site:.
        queries = [
            f"\"{matched_product_name}\" datasheet",
            f"{product_type} {matched_product_name} datasheet pdf",
            f"{matched_product_name} specification pdf",
        ]
        for domain in preferred_domains[:5]:
            queries.append(f"site:{domain} {matched_product_name} datasheet pdf")
            queries.append(f"site:{domain} {product_type} {matched_product_name} specification pdf")
        for supplier in supplier_hints[:3]:
            queries.append(f"{supplier} {matched_product_name} datasheet pdf")
            queries.append(f"{supplier} {product_type} {matched_product_name} specification pdf")
        return ProductMatcher._dedupe_queries(queries)

    @staticmethod
    def _build_product_type_datasheet_queries(
        product_type: str,
        supplier_hints: tuple[str, ...],
        preferred_domains: tuple[str, ...] = (),
    ) -> list[str]:
        # Khi chưa có model cụ thể, dùng product_type + alias + supplier/domain để search datasheet.
        query_terms: list[str] = []
        for alias in PRODUCT_TYPE_DATASHEET_QUERY_ALIASES.get(product_type, ()):
            normalized = " ".join((alias or "").split()).strip()
            if normalized:
                query_terms.append(normalized)
        normalized_product_type = " ".join((product_type or "").split()).strip()
        if normalized_product_type and normalized_product_type not in query_terms:
            query_terms.append(normalized_product_type)
        queries: list[str] = []
        for supplier in supplier_hints[:5]:
            for term in query_terms:
                queries.append(f"{supplier} {term} datasheet pdf")
                queries.append(f"{supplier} {term} specification pdf")
                queries.append(f"{supplier} {term} product datasheet")
        for domain in preferred_domains[:5]:
            for term in query_terms:
                queries.append(f"site:{domain} {term} datasheet pdf")
                queries.append(f"site:{domain} {term} technical specification pdf")
        for term in query_terms:
            queries.append(f"{term} datasheet pdf")
            queries.append(f"{term} technical specification pdf")
        return ProductMatcher._dedupe_queries(queries)

    @staticmethod
    def _build_supplier_discovery_queries(
        product_type: str,
        supplier_hints: tuple[str, ...],
    ) -> list[str]:
        # Tạo query để suy ra supplier tiềm năng từ product_type.
        queries = [
            f"{product_type} manufacturer",
            f"{product_type} supplier",
            f"{product_type} brand",
        ]
        for supplier in supplier_hints[:5]:
            queries.append(f"{supplier} {product_type}")
        return ProductMatcher._dedupe_queries(queries)

    def _search_urls(self, query: str) -> list[str]:
        # Chạy qua các search provider theo thứ tự ưu tiên.
        for index, provider in enumerate(self._search_providers):
            urls = self._search_urls_by_provider(provider=provider, query=query)
            if not urls:
                continue
            if index > 0 and self._logger is not None:
                self._logger.info(
                    "product_match_search_fallback_engine_used",
                    extra={
                        "event": "product_match_search_fallback_engine_used",
                        "query": query,
                        "engine": provider,
                    },
                )
            return urls
        return []

    def _search_urls_by_provider(self, provider: str, query: str) -> list[str]:
        # Điều phối Brave/DuckDuckGo và bỏ qua provider đang cooldown.
        if self._is_search_provider_in_cooldown(provider):
            if self._logger is not None:
                self._logger.info(
                    "product_match_search_provider_cooldown",
                    extra={
                        "event": "product_match_search_provider_cooldown",
                        "provider": provider,
                        "query": query,
                    },
                )
            return []
        if provider in {"brave", "brave_search"}:
            return self._search_urls_brave_html(query)
        if provider in {"duckduckgo", "duckduckgo_html", "ddg"}:
            return self._search_urls_duckduckgo_html(query)
        if self._logger is not None:
            self._logger.info(
                "product_match_search_provider_unknown",
                extra={
                    "event": "product_match_search_provider_unknown",
                    "provider": provider,
                    "query": query,
                },
            )
        return []

    def _search_urls_brave_html(self, query: str) -> list[str]:
        # Search Brave bằng HTML response để tránh phụ thuộc API không ổn định.
        endpoint = f"https://search.brave.com/search?q={urllib.parse.quote_plus(query)}"
        cache_key = f"brave:{endpoint}:count={self._search_result_limit}"
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return list(cached)

        request = urllib.request.Request(
            endpoint,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        for attempt in range(1, self._search_retry_attempts + 1):
            self._wait_for_search_interval()
            try:
                with urllib.request.urlopen(request, timeout=self._timeout_seconds) as response:
                    self._mark_search_request_time()
                    body = response.read().decode("utf-8", errors="ignore")
                links = self._extract_urls_from_brave_html(body)
                self._search_cache[cache_key] = list(links)
                return links
            except urllib.error.HTTPError as exc:
                self._mark_search_request_time()
                status_code = getattr(exc, "code", None)
                retry_after = self._parse_retry_after_seconds(
                    exc.headers.get("Retry-After") if exc.headers is not None else None
                )
                if status_code in {429, 503}:
                    self._mark_search_provider_cooldown("brave", retry_after_seconds=retry_after)
                if status_code in {429, 503} and attempt < self._search_retry_attempts:
                    self._sleep_before_retry(
                        endpoint=endpoint,
                        status_code=status_code,
                        attempt=attempt,
                        retry_after_seconds=retry_after,
                    )
                    continue
                if self._logger is not None:
                    self._logger.info(
                        "product_match_search_unavailable",
                        extra={
                            "event": "product_match_search_unavailable",
                            "query": query,
                            "provider": "brave",
                            "status_code": status_code,
                            "error": str(exc),
                        },
                    )
                self._search_cache[cache_key] = []
                return []
            except Exception as exc:
                self._mark_search_request_time()
                if self._logger is not None:
                    self._logger.info(
                        "product_match_search_unavailable",
                        extra={
                            "event": "product_match_search_unavailable",
                            "provider": "brave",
                            "query": query,
                            "error": str(exc),
                        },
                    )
                self._search_cache[cache_key] = []
                return []
        self._search_cache[cache_key] = []
        return []

    def _search_urls_duckduckgo_html(self, query: str) -> list[str]:
        # Search DuckDuckGo HTML fallback khi Brave không có hoặc bị rate limit.
        endpoint = f"https://duckduckgo.com/html/?q={urllib.parse.quote_plus(query)}"
        cache_key = f"duckduckgo:{endpoint}:count={self._search_result_limit}"
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return list(cached)

        request = urllib.request.Request(
            endpoint,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                )
            },
        )
        for attempt in range(1, self._search_retry_attempts + 1):
            self._wait_for_search_interval()
            try:
                with urllib.request.urlopen(request, timeout=self._timeout_seconds) as response:
                    self._mark_search_request_time()
                    body = response.read().decode("utf-8", errors="ignore")
                links = self._extract_urls_from_duckduckgo_html(body)
                self._search_cache[cache_key] = list(links)
                return links
            except urllib.error.HTTPError as exc:
                self._mark_search_request_time()
                status_code = getattr(exc, "code", None)
                retry_after = self._parse_retry_after_seconds(
                    exc.headers.get("Retry-After") if exc.headers is not None else None
                )
                if status_code in {429, 503}:
                    self._mark_search_provider_cooldown("duckduckgo", retry_after_seconds=retry_after)
                if status_code in {429, 503} and attempt < self._search_retry_attempts:
                    self._sleep_before_retry(
                        endpoint=endpoint,
                        status_code=status_code,
                        attempt=attempt,
                        retry_after_seconds=retry_after,
                    )
                    continue
                if self._logger is not None:
                    self._logger.info(
                        "product_match_search_unavailable",
                        extra={
                            "event": "product_match_search_unavailable",
                            "query": query,
                            "provider": "duckduckgo",
                            "status_code": status_code,
                            "error": str(exc),
                        },
                    )
                self._search_cache[cache_key] = []
                return []
            except Exception as exc:
                self._mark_search_request_time()
                if self._logger is not None:
                    self._logger.info(
                        "product_match_search_unavailable",
                        extra={
                            "event": "product_match_search_unavailable",
                            "provider": "duckduckgo",
                            "query": query,
                            "error": str(exc),
                        },
                    )
                self._search_cache[cache_key] = []
                return []
        self._search_cache[cache_key] = []
        return []

    def _extract_urls_from_duckduckgo_html(self, body: str) -> list[str]:
        # Bóc URL kết quả từ HTML DuckDuckGo và giới hạn theo search_result_limit.
        links: list[str] = []
        seen: set[str] = set()
        for raw_url in URL_PATTERN.findall(body or ""):
            url = self._normalize_search_url(raw_url)
            if not url:
                continue
            if url in seen:
                continue
            seen.add(url)
            links.append(url)
            if len(links) >= self._search_result_limit:
                break
        return links

    def _extract_urls_from_brave_html(self, body: str) -> list[str]:
        # Bóc URL kết quả từ HTML Brave và lọc lại link quảng cáo/assets.
        links: list[str] = []
        seen: set[str] = set()
        for raw_url in URL_PATTERN.findall(body or ""):
            url = self._normalize_brave_search_url(raw_url)
            if not url:
                continue
            if url in seen:
                continue
            seen.add(url)
            links.append(url)
            if len(links) >= self._search_result_limit:
                break
        return links

    @staticmethod
    def _normalize_brave_search_url(raw_url: str) -> str | None:
        # Brave trả nhiều URL trung gian/assets, nên cần normalize và loại bỏ link rác.
        candidate = html.unescape((raw_url or "").strip())
        if not candidate:
            return None
        parsed = urllib.parse.urlparse(candidate)
        domain = ProductMatcher._normalize_domain_hint(parsed.netloc)
        if parsed.scheme not in {"http", "https"} or not domain:
            return None
        if domain.endswith("search.brave.com"):
            return None
        if domain.endswith("cdn.search.brave.com"):
            return None
        if domain.endswith("imgs.search.brave.com") or domain.endswith("tiles.search.brave.com"):
            return None
        path = (parsed.path or "").lower()
        if path.endswith(
            (".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".webmanifest")
        ):
            return None
        return candidate

    @staticmethod
    def _normalize_search_url(raw_url: str) -> str | None:
        # DuckDuckGo có redirect URL `/l/?uddg=...`, nên phải resolve target thật.
        candidate = (raw_url or "").strip()
        if not candidate:
            return None
        if candidate.startswith("//"):
            candidate = "https:" + candidate
        if candidate.startswith("/"):
            candidate = "https://duckduckgo.com" + candidate
        parsed = urllib.parse.urlparse(candidate)
        if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
            query = urllib.parse.parse_qs(parsed.query)
            encoded_target = query.get("uddg", [None])[0]
            if not encoded_target:
                return None
            target = urllib.parse.unquote(encoded_target)
            parsed_target = urllib.parse.urlparse(target)
            if parsed_target.scheme in {"http", "https"} and parsed_target.netloc:
                return target
            return None
        if parsed.scheme in {"http", "https"} and parsed.netloc and "duckduckgo.com" not in parsed.netloc:
            return candidate
        return None

    @staticmethod
    def _normalize_search_providers(search_providers: tuple[str, ...] | None) -> tuple[str, ...]:
        # Chuẩn hóa alias provider và giữ thứ tự duy nhất.
        if not search_providers:
            return ("duckduckgo",)
        alias = {
            "brave": "brave",
            "brave_search": "brave",
            "duckduckgo": "duckduckgo",
            "duckduckgo_html": "duckduckgo",
            "ddg": "duckduckgo",
        }
        normalized: list[str] = []
        seen: set[str] = set()
        for value in search_providers:
            provider = alias.get((value or "").strip().lower())
            if not provider:
                continue
            if provider in seen:
                continue
            seen.add(provider)
            normalized.append(provider)
        if not normalized:
            return ("duckduckgo",)
        return tuple(normalized)

    def _wait_for_search_interval(self) -> None:
        # Chèn khoảng nghỉ tối thiểu giữa hai search request.
        if self._search_min_interval_seconds <= 0:
            return
        now = time.monotonic()
        elapsed = now - self._last_search_request_monotonic
        if elapsed >= self._search_min_interval_seconds:
            return
        time.sleep(self._search_min_interval_seconds - elapsed)

    def _mark_search_request_time(self) -> None:
        # Ghi nhận thời điểm request search gần nhất để tính interval.
        self._last_search_request_monotonic = time.monotonic()

    def _is_search_provider_in_cooldown(self, provider: str) -> bool:
        # Kiểm tra provider còn trong cooldown hay đã dùng lại được.
        cooldown_until = self._search_provider_cooldown_until.get(provider)
        if cooldown_until is None:
            return False
        if time.monotonic() >= cooldown_until:
            self._search_provider_cooldown_until.pop(provider, None)
            return False
        return True

    def _mark_search_provider_cooldown(self, provider: str, retry_after_seconds: float | None = None) -> None:
        # Đưa provider vào cooldown khi bị 429/503 hoặc retry-after.
        duration_seconds = retry_after_seconds if retry_after_seconds is not None else 60.0
        duration_seconds = max(10.0, min(300.0, float(duration_seconds)))
        self._search_provider_cooldown_until[provider] = time.monotonic() + duration_seconds

    def _sleep_before_retry(
        self,
        endpoint: str,
        status_code: int | None,
        attempt: int,
        retry_after_seconds: float | None,
    ) -> None:
        # Sleep trước lần retry tiếp theo với log đầy đủ để dễ debug rate limit.
        backoff_seconds = self._compute_backoff_seconds(attempt=attempt, retry_after_seconds=retry_after_seconds)
        if self._logger is not None:
            self._logger.info(
                "product_match_search_retry",
                extra={
                    "event": "product_match_search_retry",
                    "query": endpoint,
                    "status_code": status_code,
                    "attempt": attempt,
                    "sleep_seconds": round(backoff_seconds, 3),
                    "retry_after_seconds": retry_after_seconds,
                },
            )
        time.sleep(backoff_seconds)

    def _compute_backoff_seconds(self, attempt: int, retry_after_seconds: float | None) -> float:
        # Tính backoff exponential + jitter, hoặc dùng retry-after nếu server trả về.
        if retry_after_seconds is not None:
            base = retry_after_seconds
        else:
            base = self._search_backoff_base_seconds * (2 ** max(0, attempt - 1))
        base = min(max(0.0, base), self._search_backoff_max_seconds)
        jitter = random.uniform(0.0, min(0.25, self._search_backoff_max_seconds / 10.0))
        return min(base + jitter, self._search_backoff_max_seconds)

    @staticmethod
    def _parse_retry_after_seconds(value: str | None) -> float | None:
        # Parse Retry-After theo cả dạng số giây và HTTP date.
        if not value:
            return None
        stripped = value.strip()
        try:
            return max(0.0, float(stripped))
        except ValueError:
            pass
        try:
            retry_at = email.utils.parsedate_to_datetime(stripped)
        except (TypeError, ValueError):
            return None
        if retry_at is None:
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=datetime.timezone.utc)
        now = time.time()
        return max(0.0, retry_at.timestamp() - now)

    def _select_best_product_url(self, product_type: str, urls: list[str], model_hint: str | None) -> str | None:
        # Ưu tiên URL từ domain chính hãng, rồi mới tới URL còn lại.
        preferred_domains = OFFICIAL_DOMAIN_HINTS.get(product_type, ())
        official_hits: list[str] = []
        non_official_hits: list[str] = []
        for url in urls:
            domain = urllib.parse.urlparse(url).netloc.lower()
            if preferred_domains and any(token in domain for token in preferred_domains):
                official_hits.append(url)
            else:
                non_official_hits.append(url)

        if preferred_domains and official_hits:
            for url in official_hits:
                if not self._is_probable_datasheet(url):
                    return url
            return official_hits[0]

        if not preferred_domains and not model_hint:
            return None

        if model_hint:
            lowered_hint = model_hint.lower()
            for url in non_official_hits:
                if lowered_hint in url.lower():
                    return url
            for url in non_official_hits:
                if not self._is_probable_datasheet(url):
                    return url
            if non_official_hits:
                return non_official_hits[0]
            return None
        return None

    def _select_best_datasheet_url(
        self,
        product_type: str,
        urls: list[str],
        model_hint: str | None,
        preferred_domains: tuple[str, ...] | None = None,
    ) -> str | None:
        # Chọn datasheet URL tốt nhất: official domain trước, datasheet/pdf trước, rồi mới theo model_hint.
        domains = preferred_domains if preferred_domains is not None else OFFICIAL_DOMAIN_HINTS.get(product_type, ())
        official_hits: list[str] = []
        non_official_hits: list[str] = []
        for url in urls:
            domain = urllib.parse.urlparse(url).netloc.lower()
            if domains and any(token in domain for token in domains):
                official_hits.append(url)
            else:
                non_official_hits.append(url)

        for url in official_hits:
            if self._is_probable_datasheet(url):
                return url
        if official_hits:
            return official_hits[0]

        for url in non_official_hits:
            if self._is_probable_datasheet(url):
                return url

        if model_hint:
            lowered_hint = model_hint.lower()
            for url in non_official_hits:
                if lowered_hint in url.lower():
                    return url
        return None

    @staticmethod
    def _is_probable_datasheet(url: str) -> bool:
        # Heuristic nhẹ để nhận diện URL gần như chắc chắn là datasheet.
        lowered = url.lower()
        return any(token in lowered for token in ("datasheet", "specification", ".pdf"))

    @staticmethod
    def _normalize_excluded_urls(urls: set[str] | None) -> set[str]:
        # Chuẩn hóa tập excluded URL để so trùng ổn định hơn.
        output: set[str] = set()
        for value in urls or set():
            normalized = ProductMatcher._normalize_url_for_compare(value)
            if normalized:
                output.add(normalized)
        return output

    @staticmethod
    def _normalize_url_for_compare(url: str | None) -> str:
        # Chuẩn hóa URL phục vụ so sánh: lowercase và bỏ slash cuối.
        candidate = (url or "").strip().lower()
        if not candidate:
            return ""
        return candidate.rstrip("/")

    @staticmethod
    def _is_probable_product_url(url: str) -> bool:
        # Tránh nhầm datasheet/download URL với product page thật.
        lowered = url.lower()
        if any(token in lowered for token in ("datasheet", ".pdf", "/download/")):
            return False
        return any(token in lowered for token in ("/product", "/products", "/model", "/item"))

    @staticmethod
    def _infer_name_from_url(url: str) -> str | None:
        # Suy ra tên sản phẩm từ path URL khi không có title/model rõ ràng.
        parsed = urllib.parse.urlparse(url)
        parts = [part for part in parsed.path.split("/") if part]
        if not parts:
            return None
        for raw_part in reversed(parts):
            part = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", raw_part)
            part = part.replace("-", " ").replace("_", " ").strip()
            lowered = part.lower()
            if lowered in {"datasheet", "specification", "specifications", "products", "product", "download"}:
                continue
            cleaned = re.sub(r"\s+", " ", part).strip()
            if cleaned:
                return cleaned[:120]
        return None

    @staticmethod
    def _is_valid_model_hint(candidate: str) -> bool:
        # Chỉ nhận model hint trông giống mã máy thật, không phải ký hiệu kỹ thuật chung.
        normalized = re.sub(r"[^A-Z0-9\-]", "", candidate.upper())
        if len(normalized) < 5:
            return False
        if not MODEL_MUST_HAVE_PATTERN.search(normalized):
            return False
        if MODEL_EXCLUDED_PATTERN.match(normalized):
            return False
        prefix = re.match(r"^[A-Z]+", normalized)
        if prefix and prefix.group(0) in MODEL_STOPWORDS:
            return False
        if normalized.endswith(("MB", "GB", "TB", "MHZ", "GHZ", "FPS", "DB", "W", "V", "MM")):
            return False
        return True

    @staticmethod
    def _is_valid_matched_name(name: str) -> bool:
        # Loại các matched name quá ngắn hoặc quá chung chung.
        if not name:
            return False
        normalized = re.sub(r"\s+", " ", name).strip()
        if len(normalized) < 3:
            return False
        lowered = normalized.lower()
        if lowered in {"datasheet", "specification", "product", "products"}:
            return False
        return True

    def build_product_profile(
        self,
        *,
        product_type: str,
        matched_product_name: str | None,
        datasheet_url: str | None,
        datasheet_text: str | None = None,
        supplier_hints: tuple[str, ...] | list[str] | None = None,
    ) -> ProductProfile:
        # Gom mọi tín hiệu đã match thành một profile duy nhất để caller ghi log/render.
        normalized_suppliers = self._normalize_supplier_hints(supplier_hints, product_type=product_type)
        product_name = self._resolve_product_name(
            matched_product_name=matched_product_name,
            datasheet_url=datasheet_url,
            datasheet_text=datasheet_text,
        )
        datasheet_domain = self._extract_domain(datasheet_url)
        supplier = self._infer_supplier(
            matched_product_name=product_name,
            datasheet_url=datasheet_url,
            datasheet_text=datasheet_text,
            supplier_hints=normalized_suppliers,
        )
        model_hint = (
            self._extract_model_hint(datasheet_text or "")
            or self._extract_model_hint(product_name or "")
            or self._extract_model_hint(datasheet_url or "")
            or self._extract_model_hint(product_type or "")
        )
        highlights = self._extract_datasheet_highlights(datasheet_text)
        spec_lines = self._extract_datasheet_spec_lines(datasheet_text)
        chunks = [
            f"product_type: {product_type}".strip(),
            f"supplier: {supplier or 'N/A'}",
            f"product_name: {product_name or 'N/A'}",
            f"model_hint: {model_hint or 'N/A'}",
            f"datasheet_url: {datasheet_url or 'N/A'}",
            f"datasheet_domain: {datasheet_domain or 'N/A'}",
        ]
        if highlights:
            chunks.extend(f"datasheet_highlight: {value}" for value in highlights)
        if spec_lines:
            chunks.extend(f"datasheet_spec: {value}" for value in spec_lines)
        return ProductProfile(
            product_type=product_type,
            supplier=supplier,
            product_name=product_name,
            model_hint=model_hint,
            datasheet_url=datasheet_url,
            datasheet_domain=datasheet_domain,
            summary_text="\n".join(chunks),
        )

    @staticmethod
    def _dedupe_queries(queries: list[str]) -> list[str]:
        # Chuẩn hóa query, loại trùng và giữ thứ tự xuất hiện đầu tiên.
        output: list[str] = []
        seen: set[str] = set()
        for query in queries:
            normalized = " ".join((query or "").split()).strip()
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            output.append(normalized)
        return output

    @staticmethod
    def _preferred_domains_for_suppliers(
        *,
        product_type: str,
        supplier_hints: tuple[str, ...],
    ) -> tuple[str, ...]:
        # Lấy domain ưu tiên từ supplier hints, nếu không có thì fallback sang domain theo product_type.
        output: list[str] = []
        seen: set[str] = set()
        supplier_domains_found = False

        for supplier in supplier_hints:
            for domain in SUPPLIER_DOMAIN_HINTS.get(supplier, ()):
                normalized = ProductMatcher._normalize_domain_hint(domain)
                if not normalized or normalized in seen:
                    continue
                seen.add(normalized)
                output.append(normalized)
                supplier_domains_found = True

        if supplier_domains_found:
            return tuple(output)

        for domain in OFFICIAL_DOMAIN_HINTS.get(product_type, ()):
            normalized = ProductMatcher._normalize_domain_hint(domain)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(normalized)
        return tuple(output)

    @staticmethod
    def _normalize_domain_hint(value: str | None) -> str:
        # Chuẩn hóa domain hint thành dạng so sánh ổn định.
        candidate = (value or "").strip().lower()
        if not candidate:
            return ""
        if candidate.startswith("www."):
            return candidate[4:]
        return candidate

    @staticmethod
    def _filter_urls_by_domains(urls: list[str], preferred_domains: tuple[str, ...]) -> list[str]:
        # Giữ lại URL thuộc domain ưu tiên để giảm nhiễu search engine.
        if not preferred_domains:
            return urls
        output: list[str] = []
        for url in urls:
            domain = ProductMatcher._extract_domain(url)
            if not domain:
                continue
            if any(domain == preferred or domain.endswith(f".{preferred}") for preferred in preferred_domains):
                output.append(url)
        return output

    @staticmethod
    def _extract_domain(url: str | None) -> str | None:
        # Bóc domain thuần từ URL bất kỳ.
        candidate = (url or "").strip()
        if not candidate:
            return None
        parsed = urllib.parse.urlparse(candidate)
        domain = (parsed.netloc or "").lower().strip()
        if not domain:
            return None
        if domain.startswith("www."):
            return domain[4:]
        return domain

    @staticmethod
    def _supplier_from_domain(domain: str | None) -> str | None:
        # Map domain ngược về supplier bằng bảng hint đã khai báo ở đầu file.
        normalized_domain = ProductMatcher._normalize_domain_hint(domain)
        if not normalized_domain:
            return None
        for supplier, domain_hints in SUPPLIER_DOMAIN_HINTS.items():
            for value in domain_hints:
                normalized_hint = ProductMatcher._normalize_domain_hint(value)
                if not normalized_hint:
                    continue
                if normalized_domain == normalized_hint or normalized_domain.endswith(f".{normalized_hint}"):
                    return supplier
        return None

    def _resolve_product_name(
        self,
        matched_product_name: str | None,
        datasheet_url: str | None,
        datasheet_text: str | None = None,
    ) -> str | None:
        # Ưu tiên tên đã match sẵn, rồi datasheet text, cuối cùng là suy từ URL.
        explicit_name = " ".join((matched_product_name or "").split()).strip()
        if explicit_name:
            return explicit_name
        from_datasheet = self._extract_product_name_from_datasheet_text(datasheet_text)
        if from_datasheet:
            return from_datasheet
        inferred = self._infer_name_from_url(datasheet_url or "")
        if not inferred:
            return None
        cleaned = re.sub(
            r"\b(datasheet|specification|specifications|product|products|download)\b",
            "",
            inferred,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" -:_")
        return cleaned or None

    def _extract_product_name_from_datasheet_text(self, datasheet_text: str | None) -> str | None:
        # Bóc product name từ metadata hoặc các dòng đầu của datasheet text.
        normalized = self._normalize_datasheet_text(datasheet_text)
        if not normalized:
            return None

        for _, raw_value in PRODUCT_INFO_FIELD_PATTERN.findall(normalized):
            candidate = self._clean_candidate_name(raw_value)
            if candidate:
                return candidate

        lines = [line.strip() for line in normalized.splitlines() if line.strip()]
        for line in lines[:20]:
            candidate = self._clean_candidate_name(line)
            if not candidate:
                continue
            if len(candidate.split()) > 12:
                continue
            return candidate
        return None

    def _extract_datasheet_highlights(self, datasheet_text: str | None, max_items: int = 5) -> list[str]:
        # Lấy các dòng highlight ngắn để đưa vào summary/profile.
        normalized = self._normalize_datasheet_text(datasheet_text)
        if not normalized:
            return []
        output: list[str] = []
        seen: set[str] = set()
        lines = [line.strip() for line in normalized.splitlines() if line.strip()]
        for line in lines[:250]:
            if len(line) < 8 or len(line) > 180:
                continue
            lowered = line.lower()
            is_kv = ":" in line and len(line.split(":", 1)[0].strip()) <= 50
            has_keyword = any(keyword in lowered for keyword in DATASHEET_HIGHLIGHT_KEYWORDS)
            if not (is_kv or has_keyword):
                continue
            cleaned = re.sub(r"\s+", " ", line).strip()
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            output.append(cleaned)
            if len(output) >= max(1, int(max_items)):
                break
        return output

    def _extract_datasheet_spec_lines(self, datasheet_text: str | None, max_items: int = 20) -> list[str]:
        # Lấy các dòng spec có số liệu/đơn vị để làm mô tả kỹ thuật ngắn.
        normalized = self._normalize_datasheet_text(datasheet_text)
        if not normalized:
            return []
        output: list[str] = []
        seen: set[str] = set()
        lines = [line.strip() for line in normalized.splitlines() if line.strip()]
        for line in lines[:600]:
            if len(line) < 6 or len(line) > 220:
                continue
            lowered = line.lower()
            has_numeric = any(char.isdigit() for char in line)
            has_unit = SPEC_UNIT_PATTERN.search(line) is not None
            is_key_value = ":" in line and len(line.split(":", 1)[0].strip()) <= 60
            has_keyword = any(keyword in lowered for keyword in DATASHEET_HIGHLIGHT_KEYWORDS)
            if not (is_key_value or (has_numeric and has_unit) or has_keyword):
                continue
            cleaned = re.sub(r"\s+", " ", line).strip()
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            output.append(cleaned)
            if len(output) >= max(1, int(max_items)):
                break
        return output

    def _clean_candidate_name(self, value: str) -> str | None:
        # Làm sạch tên ứng viên trước khi dùng làm product name.
        candidate = re.sub(r"\s+", " ", (value or "").strip())
        candidate = re.sub(r"[|]+", " ", candidate)
        candidate = re.sub(r"\b(datasheet|specification|download)\b", "", candidate, flags=re.IGNORECASE)
        candidate = re.sub(r"^[\-\*\u2022]+\s*", "", candidate).strip(" -:_")
        if not candidate:
            return None
        lowered = candidate.lower()
        if lowered in GENERIC_NAME_STOPWORDS:
            return None
        if len(candidate) < 3:
            return None
        if len(candidate) > 140:
            return None
        if not re.search(r"[A-Za-z0-9]", candidate):
            return None
        return candidate

    @staticmethod
    def _normalize_datasheet_text(datasheet_text: str | None) -> str:
        # Chuẩn hóa text datasheet để dễ tách dòng và giới hạn độ dài.
        text = (datasheet_text or "").strip()
        if not text:
            return ""
        text = re.sub(r"\r\n?", "\n", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        if len(text) > 12000:
            return text[:12000]
        return text

    def _infer_supplier(
        self,
        *,
        matched_product_name: str | None,
        datasheet_url: str | None,
        datasheet_text: str | None,
        supplier_hints: tuple[str, ...],
    ) -> str | None:
        # Suy ra supplier từ name/url/text; nếu không có tín hiệu rõ thì dùng hint đầu tiên.
        if not supplier_hints:
            return None
        lowered_name = (matched_product_name or "").lower()
        lowered_url = (datasheet_url or "").lower()
        lowered_datasheet_text = (datasheet_text or "").lower()
        for supplier in supplier_hints:
            token = supplier.lower().replace(" ", "")
            if token and token in lowered_name.replace(" ", ""):
                return supplier
            if token and token in lowered_url.replace("-", "").replace("_", ""):
                return supplier
            if token and token in lowered_datasheet_text.replace("-", "").replace("_", "").replace(" ", ""):
                return supplier
        return supplier_hints[0]

    def _normalize_supplier_hints(
        self,
        supplier_hints: tuple[str, ...] | list[str] | None,
        *,
        product_type: str,
    ) -> tuple[str, ...]:
        # Chuẩn hóa supplier hints và bổ sung default hints theo product_type khi cần.
        base = tuple(supplier_hints or ()) or self.supplier_hints_for_product_type(product_type)
        normalized: list[str] = []
        seen: set[str] = set()
        for value in base:
            supplier = " ".join((value or "").split()).strip()
            if not supplier:
                continue
            key = supplier.lower()
            if key in seen:
                continue
            seen.add(key)
            normalized.append(supplier)
        return tuple(normalized)

    @staticmethod
    def _sanitize_search_text(text: str) -> str:
        # Chuẩn hóa text đầu vào để search query bớt noise từ bullet/table numbering.
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        cleaned_lines: list[str] = []
        for line in lines:
            item_label = ProductMatcher._extract_item_label_from_row(line)
            if item_label:
                cleaned_lines.append(item_label)
                continue

            cleaned = re.sub(r"^[\-\*\u2022]+\s*", "", line).strip()
            cleaned = re.sub(r"^\d+\s*[\.\)]\s*", "", cleaned).strip()
            if cleaned:
                cleaned_lines.append(cleaned)

        return "\n".join(cleaned_lines).strip()

    @staticmethod
    def _extract_item_label_from_row(line: str) -> str | None:
        # Một số input là bảng pipe-delimited; helper này lấy cột label ra trước.
        parts = [part.strip() for part in line.split("|")]
        if len(parts) < 4:
            return None
        if not re.fullmatch(r"\d+", parts[0] or ""):
            return None
        label = re.sub(r"\s+", " ", parts[1]).strip(" -:")
        return label or None
