from __future__ import annotations

import urllib.error
import urllib.request

from src.ai.product_matcher import ProductMatcher


class _FakeResponse:
    def __init__(self, body: str) -> None:
        self._body = body.encode("utf-8")

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


class _FakeSupplierDatasheetCrawler:
    def __init__(self, return_url: str | None) -> None:
        self._return_url = return_url
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def search_datasheet(self, *, product_type: str, supplier_hints: tuple[str, ...] | list[str]) -> str | None:
        self.calls.append((product_type, tuple(supplier_hints)))
        return self._return_url

    def search_datasheets(
        self,
        *,
        product_type: str,
        supplier_hints: tuple[str, ...] | list[str],
        excluded_urls: set[str] | None = None,
        max_results: int | None = None,
    ) -> list[str]:
        self.calls.append((product_type, tuple(supplier_hints)))
        if not self._return_url:
            return []
        if excluded_urls and self._return_url.lower() in excluded_urls:
            return []
        limit = max(1, int(max_results if max_results is not None else 1))
        return [self._return_url][:limit]


def test_product_matcher_uses_model_hint_when_search_disabled() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    result = matcher.match(product_type="Camera", technical_spec_text="Model AXISP3265 4MP 30fps")
    assert result.matched_product_name == "AXISP3265"
    assert result.datasheet_url is None


def test_product_matcher_prefers_official_datasheet_link(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)
    monkeypatch.setattr(
        matcher,
        "_search_urls",
        lambda _query: [
            "https://example.org/random-doc",
            "https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf",
        ],
    )
    result = matcher.match(product_type="Camera", technical_spec_text="Model AXISP3265 Camera 4MP 30fps")
    assert result.datasheet_url is not None
    assert "axis.com" in result.datasheet_url


def test_product_matcher_ignores_metric_tokens_as_model_hint() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    result = matcher.match(
        product_type="Camera",
        technical_spec_text="Chuan IP67, cong RS232, mang RJ45, onvif",
    )
    assert result.matched_product_name is None
    assert result.datasheet_url is None


def test_product_matcher_does_not_use_default_guess_without_signal() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    result = matcher.match(
        product_type="Monitor",
        technical_spec_text="Man hinh tivi 55 inch, ket noi LAN va Wi-Fi",
    )
    assert result.matched_product_name is None
    assert result.datasheet_url is None


def test_product_matcher_skips_non_official_result_when_no_model_hint(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)
    monkeypatch.setattr(
        matcher,
        "_search_urls",
        lambda _query: [
            "https://example.org/product-page",
            "https://example.org/specification.pdf",
        ],
    )
    result = matcher.match(
        product_type="Electrical equipment",
        technical_spec_text="Tu mang 19 inch va ong bao ve day",
    )
    assert result.matched_product_name is None
    assert result.datasheet_url is None


def test_product_matcher_extract_urls_from_duckduckgo_html() -> None:
    matcher = ProductMatcher(enable_web_search=True)
    payload = """
    <html>
      <body>
        <a href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.axis.com%2Fproducts%2Faxis-p3265-lve&rut=abc">r1</a>
        <a href="/l/?uddg=https%3A%2F%2Fwww.axis.com%2Fproducts%2Faxis-p3265-lve&rut=def">r2</a>
        <a href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.axis.com%2Fdam%2Fpublic%2F1a%2F2b%2Faxis-p3265-lve-datasheet.pdf">r3</a>
        <a href="mailto:invalid">bad</a>
      </body>
    </html>
    """

    urls = matcher._extract_urls_from_duckduckgo_html(payload)

    assert urls == [
        "https://www.axis.com/products/axis-p3265-lve",
        "https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf",
    ]


def test_product_matcher_extract_urls_from_brave_html() -> None:
    matcher = ProductMatcher(enable_web_search=True, search_providers=("brave",))
    payload = """
    <html>
      <body>
        <a href="https://cdn.search.brave.com/serp/v3/_app/immutable/assets/app.css">asset</a>
        <a href="https://www.lg.com/us/business/download/resources/BT00001837/BT00001837_640.pdf">pdf</a>
        <a href="https://www.lg.com/us/business/commercial-displays">page</a>
        <a href="https://imgs.search.brave.com/example.png">img</a>
      </body>
    </html>
    """

    urls = matcher._extract_urls_from_brave_html(payload)

    assert urls == [
        "https://www.lg.com/us/business/download/resources/BT00001837/BT00001837_640.pdf",
        "https://www.lg.com/us/business/commercial-displays",
    ]


def test_product_matcher_accepts_brave_as_search_provider() -> None:
    matcher = ProductMatcher(enable_web_search=True, search_providers=("bing", "brave"))

    assert matcher._search_providers == ("brave",)


def test_product_matcher_skips_provider_requests_during_cooldown(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True, search_providers=("brave",))
    calls: list[str] = []

    def fake_search_urls_brave_html(query: str) -> list[str]:
        calls.append(query)
        return ["https://www.lg.com/us/business/download/resources/BT00001837/BT00001837_640.pdf"]

    monkeypatch.setattr(matcher, "_search_urls_brave_html", fake_search_urls_brave_html)
    matcher._mark_search_provider_cooldown("brave", retry_after_seconds=60)

    urls = matcher._search_urls_by_provider("brave", "LG commercial display datasheet pdf")

    assert urls == []
    assert calls == []


def test_product_matcher_falls_back_to_duckduckgo_when_only_unknown_providers_configured(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True, search_providers=("bing", "yahoo"))
    provider_calls: list[str] = []

    def fake_search_by_provider(provider: str, query: str) -> list[str]:
        provider_calls.append(provider)
        return ["https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf"]

    monkeypatch.setattr(matcher, "_search_urls_by_provider", fake_search_by_provider)

    result = matcher.match(product_type="Camera", technical_spec_text="Model AXISP3265 Camera 4MP 30fps")

    assert result.datasheet_url is not None
    assert "axis.com" in result.datasheet_url
    assert provider_calls
    assert all(value == "duckduckgo" for value in provider_calls)


def test_product_matcher_does_not_search_product_name_from_web(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)
    captured_queries: list[str] = []

    def fake_search_urls(query: str) -> list[str]:
        captured_queries.append(query)
        return ["https://www.axis.com/products/axis-p3265-lve"]

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    result = matcher.match(product_type="Camera", technical_spec_text="Camera IP Dome 4MP")

    assert result.matched_product_name is None
    assert result.datasheet_url is None
    assert captured_queries == []


def test_product_matcher_searches_datasheet_by_model_hint_only(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)
    captured_queries: list[str] = []

    def fake_search_urls(query: str) -> list[str]:
        captured_queries.append(query)
        return []

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)
    result = matcher.match(
        product_type="Camera",
        technical_spec_text=(
            "1 | Camera IP Dome AXISP3265 (Camera lap dat trong nha) | Chiec | 74\n"
            "-Do phan giai: 4MP (2560x1440)"
        ),
    )

    assert result.matched_product_name == "AXISP3265"
    assert captured_queries
    first_query = captured_queries[0].lower()
    assert "axisp3265" in first_query
    assert "datasheet" in first_query
    assert "1 |" not in first_query
    assert "chiec" not in first_query
    assert "camera lap dat trong nha" not in first_query


def test_product_matcher_retries_on_429_then_succeeds(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True, search_retry_attempts=3, search_min_interval_seconds=0)
    calls = {"count": 0}
    retry_attempts: list[int] = []

    def fake_urlopen(_request, timeout=0):
        calls["count"] += 1
        if calls["count"] == 1:
            raise urllib.error.HTTPError(
                url="https://duckduckgo.com/html/?q=camera",
                code=429,
                msg="Too Many Requests",
                hdrs={"Retry-After": "0"},
                fp=None,
            )
        return _FakeResponse(
            '<a href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.axis.com%2Fproducts%2Faxis-p3265-lve">x</a>'
        )

    def fake_sleep_retry(endpoint: str, status_code: int | None, attempt: int, retry_after_seconds: float | None) -> None:
        retry_attempts.append(attempt)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(matcher, "_sleep_before_retry", fake_sleep_retry)

    urls = matcher._search_urls_duckduckgo_html("camera ip dome 4mp")

    assert calls["count"] == 2
    assert retry_attempts == [1]
    assert urls == ["https://www.axis.com/products/axis-p3265-lve"]


def test_product_matcher_caches_search_result_by_endpoint(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True, search_min_interval_seconds=0)
    calls = {"count": 0}

    def fake_urlopen(_request, timeout=0):
        calls["count"] += 1
        return _FakeResponse(
            '<a href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.axis.com%2Fproducts%2Faxis-p3265-lve">x</a>'
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    first = matcher._search_urls_duckduckgo_html("camera ip dome 4mp")
    second = matcher._search_urls_duckduckgo_html("camera ip dome 4mp")

    assert first == ["https://www.axis.com/products/axis-p3265-lve"]
    assert second == first
    assert calls["count"] == 1


def test_product_matcher_builds_supplier_aware_datasheet_queries() -> None:
    queries = ProductMatcher._build_datasheet_queries(
        product_type="Camera",
        matched_product_name="AXIS P3265-LVE",
        supplier_hints=("Axis", "Hikvision"),
    )

    assert any("axis p3265-lve" in query.lower() for query in queries)
    assert any("axis axis p3265-lve datasheet pdf" in query.lower() for query in queries)
    assert any("hikvision camera axis p3265-lve specification pdf" in query.lower() for query in queries)


def test_product_matcher_builds_monitor_datasheet_queries_with_vendor_aliases() -> None:
    queries = ProductMatcher._build_product_type_datasheet_queries(
        product_type="Monitor",
        supplier_hints=("LG", "Sony"),
        preferred_domains=("lg.com", "sony.com"),
    )

    lowered = [query.lower() for query in queries]
    assert any("commercial display datasheet pdf" in query for query in lowered)
    assert any("digital signage display technical specification pdf" in query for query in lowered)
    assert any("site:lg.com professional display datasheet pdf" in query for query in lowered)
    assert any("sony professional display product datasheet" in query for query in lowered)


def test_product_matcher_builds_computer_datasheet_queries_with_aliases() -> None:
    queries = ProductMatcher._build_product_type_datasheet_queries(
        product_type="Computer",
        supplier_hints=("Dell", "Lenovo"),
        preferred_domains=("dell.com", "lenovo.com"),
    )

    lowered = [query.lower() for query in queries]
    assert any("workstation datasheet pdf" in query for query in lowered)
    assert any("mini pc technical specification pdf" in query for query in lowered)
    assert any("site:lenovo.com thin client datasheet pdf" in query for query in lowered)
    assert any("dell all in one pc product datasheet" in query for query in lowered)


def test_product_matcher_prefers_supplier_domains_over_product_type_domains() -> None:
    domains = ProductMatcher._preferred_domains_for_suppliers(
        product_type="Monitor",
        supplier_hints=("LG",),
    )

    assert domains == ("lg.com",)


def test_product_matcher_falls_back_to_product_type_domains_without_supplier_domains() -> None:
    domains = ProductMatcher._preferred_domains_for_suppliers(
        product_type="Monitor",
        supplier_hints=(),
    )

    assert "lg.com" in domains
    assert "samsung.com" in domains


def test_product_matcher_extracts_product_profile_with_supplier_hint() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    profile = matcher.build_product_profile(
        product_type="Camera",
        matched_product_name="AXIS P3265-LVE",
        datasheet_url="https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf",
        supplier_hints=("Axis", "Hikvision"),
    )

    assert profile.supplier == "Axis"
    assert profile.datasheet_domain == "axis.com"
    assert profile.model_hint is None
    assert "supplier: Axis" in profile.summary_text


def test_product_matcher_searches_datasheet_by_product_type_and_suppliers(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)
    captured_queries: list[str] = []

    def fake_search_urls(query: str) -> list[str]:
        captured_queries.append(query)
        if "axis camera datasheet pdf" in query.lower():
            return ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"]
        return []

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    url = matcher.search_datasheet_by_product_type(
        product_type="Camera",
        supplier_hints=("Axis", "Hikvision"),
    )

    assert url is not None
    assert "axis.com" in url
    assert any("camera datasheet pdf" in query.lower() for query in captured_queries)
    assert any("axis camera datasheet pdf" in query.lower() for query in captured_queries)


def test_product_matcher_prefers_supplier_site_crawler_before_web_search(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True, supplier_site_search_enabled=True)
    fake_crawler = _FakeSupplierDatasheetCrawler("https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf")
    matcher._supplier_site_crawler = fake_crawler
    captured_queries: list[str] = []

    def fake_search_urls(query: str) -> list[str]:
        captured_queries.append(query)
        return []

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    url = matcher.search_datasheet_by_product_type(product_type="Camera", supplier_hints=("Axis",))

    assert url == "https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"
    assert fake_crawler.calls == [("Camera", ("Axis",))]
    assert captured_queries == []


def test_product_matcher_falls_back_to_web_search_when_supplier_site_has_no_result(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True, supplier_site_search_enabled=True)
    matcher._supplier_site_crawler = _FakeSupplierDatasheetCrawler(None)
    captured_queries: list[str] = []

    def fake_search_urls(query: str) -> list[str]:
        captured_queries.append(query)
        return ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"]

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    url = matcher.search_datasheet_by_product_type(product_type="Camera", supplier_hints=("Axis",))

    assert url is not None
    assert "axis.com" in url
    assert captured_queries


def test_product_matcher_datasheet_search_filters_to_supplier_homepage_domains(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)

    def fake_search_urls(_query: str) -> list[str]:
        return [
            "https://example.org/camera-datasheet.pdf",
            "https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf",
        ]

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    url = matcher.search_datasheet_by_product_type(
        product_type="Camera",
        supplier_hints=("Axis",),
    )

    assert url == "https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"


def test_product_matcher_search_datasheets_filters_excluded_urls(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True, supplier_site_search_enabled=True)
    matcher._supplier_site_crawler = _FakeSupplierDatasheetCrawler("https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf")
    monkeypatch.setattr(matcher, "_search_urls", lambda _query: [])

    urls = matcher.search_datasheets_by_product_type(
        product_type="Camera",
        supplier_hints=("Axis",),
        excluded_urls={"https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"},
        max_results=5,
    )

    assert urls == []


def test_product_matcher_supplier_site_search_still_works_when_web_search_disabled(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=False, supplier_site_search_enabled=True)
    matcher._supplier_site_crawler = _FakeSupplierDatasheetCrawler("https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf")
    monkeypatch.setattr(matcher, "_search_urls", lambda _query: [])

    urls = matcher.search_datasheets_by_product_type(
        product_type="Camera",
        supplier_hints=("Axis",),
        max_results=5,
    )

    assert urls == ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"]


def test_product_matcher_profile_infers_product_name_from_datasheet_url() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    profile = matcher.build_product_profile(
        product_type="Camera",
        matched_product_name=None,
        datasheet_url="https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf",
        supplier_hints=("Axis",),
    )

    assert profile.product_name is not None
    assert "axis p3265 lve" in profile.product_name.lower()


def test_product_matcher_profile_extracts_name_from_datasheet_text() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    profile = matcher.build_product_profile(
        product_type="Camera",
        matched_product_name=None,
        datasheet_url="https://www.axis.com/some/generic-datasheet.pdf",
        datasheet_text="""
        AXIS P3265-LVE Network Camera
        Product name: AXIS P3265-LVE Network Camera
        Resolution: 1920x1080
        """,
        supplier_hints=("Axis", "Hikvision"),
    )

    assert profile.product_name is not None
    assert "axis p3265-lve network camera" in profile.product_name.lower()
    assert profile.supplier == "Axis"
    assert "datasheet_highlight: Resolution: 1920x1080" in profile.summary_text


def test_product_matcher_profile_uses_datasheet_text_for_model_hint() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    profile = matcher.build_product_profile(
        product_type="Network switch",
        matched_product_name=None,
        datasheet_url="https://www.cisco.com/docs/catalyst.pdf",
        datasheet_text="""
        Cisco Catalyst 9200 Series
        Model: C9200-24T-E
        Throughput: 176 Gbps
        """,
        supplier_hints=("Cisco",),
    )

    assert profile.product_name == "C9200-24T-E"
    assert "datasheet_highlight: Throughput: 176 Gbps" in profile.summary_text


def test_product_matcher_discovers_suppliers_by_product_type_from_web_search(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)

    def fake_search_urls(_query: str) -> list[str]:
        return [
            "https://www.axis.com/products/network-cameras",
            "https://www.hikvision.com/en/products/network-cameras/",
            "https://example.org/camera-news",
        ]

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    suppliers = matcher.discover_suppliers_by_product_type(product_type="Camera", max_suppliers=4)

    assert suppliers[:2] == ("Axis", "Hikvision")
    assert "Dahua" in suppliers


def test_product_matcher_discover_suppliers_falls_back_to_hints_when_search_empty(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)
    monkeypatch.setattr(matcher, "_search_urls", lambda _query: [])

    suppliers = matcher.discover_suppliers_by_product_type(product_type="Camera", max_suppliers=3)

    assert suppliers == ("Axis", "Hikvision", "Dahua")


def test_product_matcher_can_enable_supplier_discovery_web_search_while_disabling_datasheet_web_search(monkeypatch) -> None:
    matcher = ProductMatcher(
        enable_web_search=True,
        enable_supplier_discovery_web_search=True,
        enable_datasheet_web_search=False,
    )
    captured_queries: list[str] = []

    def fake_search_urls(query: str) -> list[str]:
        captured_queries.append(query)
        return [
            "https://www.axis.com/products/network-cameras",
            "https://www.hikvision.com/en/products/network-cameras/",
        ]

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    suppliers = matcher.discover_suppliers_by_product_type(product_type="Camera", max_suppliers=3)
    datasheet_urls = matcher.search_datasheets_by_product_type(
        product_type="Camera",
        supplier_hints=("Axis",),
        max_results=5,
    )

    assert suppliers == ("Axis", "Hikvision", "Dahua")
    assert datasheet_urls == []
    assert captured_queries


def test_product_matcher_can_disable_supplier_discovery_web_search_independently(monkeypatch) -> None:
    matcher = ProductMatcher(
        enable_web_search=True,
        enable_supplier_discovery_web_search=False,
        enable_datasheet_web_search=True,
    )
    called = {"search_urls": False}

    def fake_search_urls(_query: str) -> list[str]:
        called["search_urls"] = True
        return []

    monkeypatch.setattr(matcher, "_search_urls", fake_search_urls)

    suppliers = matcher.discover_suppliers_by_product_type(product_type="Camera", max_suppliers=3)

    assert suppliers == ("Axis", "Hikvision", "Dahua")
    assert called["search_urls"] is False


def test_product_matcher_uses_curated_monitor_suppliers_when_supplier_discovery_is_disabled() -> None:
    matcher = ProductMatcher(
        enable_web_search=True,
        enable_supplier_discovery_web_search=False,
        enable_datasheet_web_search=False,
    )

    suppliers = matcher.discover_suppliers_by_product_type(product_type="Monitor", max_suppliers=4)

    assert suppliers == ("LG", "Samsung", "iiyama", "Dell")


def test_product_matcher_uses_curated_server_suppliers_when_supplier_discovery_is_disabled() -> None:
    matcher = ProductMatcher(
        enable_web_search=True,
        enable_supplier_discovery_web_search=False,
        enable_datasheet_web_search=False,
    )

    suppliers = matcher.discover_suppliers_by_product_type(product_type="Server", max_suppliers=3)

    assert suppliers == ("Lenovo", "HPE", "Dell")
