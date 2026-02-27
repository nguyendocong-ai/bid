from __future__ import annotations

import re
import urllib.parse
import urllib.request
from dataclasses import dataclass


KNOWN_PRODUCT_HINTS = {
    "Camera": (
        "AXIS P3265-LVE Network Camera",
        "https://www.axis.com/products/axis-p3265-lve",
    ),
    "Network switch": (
        "Cisco Catalyst 9200 Series Switch",
        "https://www.cisco.com/c/en/us/products/switches/catalyst-9200-series-switches/",
    ),
    "Server": (
        "Dell PowerEdge R650",
        "https://www.dell.com/en-us/shop/povw/poweredge-r650",
    ),
    "Monitor": (
        "LG 24MP400 Monitor",
        "https://www.lg.com/us/monitors/lg-24mp400-b-led-monitor",
    ),
    "Storage device": (
        "Seagate Exos X18",
        "https://www.seagate.com/products/enterprise-drives/exos-x/x18/",
    ),
}

OFFICIAL_DOMAIN_HINTS = {
    "Camera": ("axis.com", "hikvision.com", "dahuatech.com"),
    "Network switch": ("cisco.com", "arubanetworks.com", "juniper.net"),
    "Server": ("dell.com", "hpe.com", "lenovo.com"),
    "Monitor": ("lg.com", "samsung.com", "dell.com"),
    "Storage device": ("seagate.com", "wd.com", "synology.com"),
}

MODEL_PATTERN = re.compile(r"\b([A-Z]{2,}[A-Z0-9\-]{2,})\b")
URL_PATTERN = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)


@dataclass(frozen=True)
class ProductMatchResult:
    matched_product_name: str | None
    datasheet_url: str | None


class ProductMatcher:
    def __init__(self, enable_web_search: bool = True, logger=None, timeout_seconds: int = 8) -> None:
        self._enable_web_search = enable_web_search
        self._logger = logger
        self._timeout_seconds = timeout_seconds

    def match(self, product_type: str, technical_spec_text: str) -> ProductMatchResult:
        model_hint = self._extract_model_hint(technical_spec_text)

        web_match = None
        if self._enable_web_search:
            web_match = self._search_web_match(
                product_type=product_type,
                technical_spec_text=technical_spec_text,
                model_hint=model_hint,
            )
        if web_match is not None:
            return web_match

        if model_hint:
            return ProductMatchResult(
                matched_product_name=model_hint,
                datasheet_url=None,
            )

        default_match = KNOWN_PRODUCT_HINTS.get(product_type)
        if default_match:
            return ProductMatchResult(
                matched_product_name=default_match[0],
                datasheet_url=default_match[1],
            )
        return ProductMatchResult(matched_product_name=None, datasheet_url=None)

    @staticmethod
    def _extract_model_hint(text: str) -> str | None:
        for match in MODEL_PATTERN.findall(text or ""):
            if any(char.isdigit() for char in match):
                return match
        return None

    def _search_web_match(
        self,
        product_type: str,
        technical_spec_text: str,
        model_hint: str | None,
    ) -> ProductMatchResult | None:
        queries = self._build_queries(
            product_type=product_type,
            technical_spec_text=technical_spec_text,
            model_hint=model_hint,
        )
        for query in queries:
            urls = self._search_urls(query)
            selected = self._select_best_url(product_type=product_type, urls=urls)
            if selected:
                matched_name = model_hint or self._infer_name_from_url(selected)
                datasheet_url = selected if self._is_probable_datasheet(selected) else None
                return ProductMatchResult(matched_product_name=matched_name, datasheet_url=datasheet_url)
        return None

    def _build_queries(self, product_type: str, technical_spec_text: str, model_hint: str | None) -> list[str]:
        lead_text = " ".join((technical_spec_text or "").split()[:20])
        if model_hint:
            return [
                f"{model_hint} datasheet",
                f"{product_type} {model_hint} official datasheet",
            ]
        return [
            f"{product_type} official datasheet {lead_text}",
            f"{product_type} manufacturer specifications {lead_text}",
        ]

    def _search_urls(self, query: str) -> list[str]:
        endpoint = f"https://duckduckgo.com/html/?q={urllib.parse.quote_plus(query)}"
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
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_seconds) as response:
                body = response.read().decode("utf-8", errors="ignore")
        except Exception as exc:
            if self._logger is not None:
                self._logger.info(
                    "product_match_search_unavailable",
                    extra={"event": "product_match_search_unavailable", "query": query, "error": str(exc)},
                )
            return []

        links: list[str] = []
        seen: set[str] = set()
        for raw_url in URL_PATTERN.findall(body):
            normalized = self._normalize_search_url(raw_url)
            if not normalized:
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            links.append(normalized)
            if len(links) >= 20:
                break
        return links

    @staticmethod
    def _normalize_search_url(raw_url: str) -> str | None:
        candidate = raw_url.strip()
        if candidate.startswith("//"):
            candidate = "https:" + candidate
        if candidate.startswith("/"):
            candidate = "https://duckduckgo.com" + candidate
        parsed = urllib.parse.urlparse(candidate)
        if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
            query = urllib.parse.parse_qs(parsed.query)
            encoded_target = query.get("uddg", [None])[0]
            if encoded_target:
                return urllib.parse.unquote(encoded_target)
        if parsed.scheme in {"http", "https"} and parsed.netloc and "duckduckgo.com" not in parsed.netloc:
            return candidate
        return None

    def _select_best_url(self, product_type: str, urls: list[str]) -> str | None:
        preferred_domains = OFFICIAL_DOMAIN_HINTS.get(product_type, ())
        official_hits: list[str] = []
        non_official_hits: list[str] = []
        for url in urls:
            domain = urllib.parse.urlparse(url).netloc.lower()
            if preferred_domains and any(token in domain for token in preferred_domains):
                official_hits.append(url)
            else:
                non_official_hits.append(url)

        for candidate_list in (official_hits, non_official_hits):
            for url in candidate_list:
                if self._is_probable_datasheet(url):
                    return url
        if official_hits:
            return official_hits[0]
        if non_official_hits:
            return non_official_hits[0]
        return None

    @staticmethod
    def _is_probable_datasheet(url: str) -> bool:
        lowered = url.lower()
        return any(token in lowered for token in ("datasheet", "specification", ".pdf"))

    @staticmethod
    def _infer_name_from_url(url: str) -> str | None:
        parsed = urllib.parse.urlparse(url)
        parts = [part for part in parsed.path.split("/") if part]
        if not parts:
            return None
        last_part = parts[-1].replace("-", " ").replace("_", " ").strip()
        if not last_part:
            return None
        return re.sub(r"\s+", " ", last_part)[:120]
