from __future__ import annotations

from collections import deque

from src.crawler.supplier_datasheet import (
    DIRECT_PDF_DISCOVERY_STRATEGY_NAME,
    SupplierDatasheetCrawler,
    SupplierDiscoveryResult,
)


class _FakeLink:
    def __init__(self, href: str, text: str = "") -> None:
        self._href = href
        self._text = text

    def get_attribute(self, name: str) -> str | None:
        if name == "href":
            return self._href
        return None

    def inner_text(self) -> str:
        return self._text


class _FakeLocator:
    def __init__(self, links: list[_FakeLink]) -> None:
        self._links = links

    def count(self) -> int:
        return len(self._links)

    def nth(self, index: int) -> _FakeLink:
        return self._links[index]


class _FakePage:
    def __init__(self, links: list[_FakeLink]) -> None:
        self._links = links

    def locator(self, selector: str) -> _FakeLocator:
        assert selector == "a[href]"
        return _FakeLocator(self._links)


def test_supplier_datasheet_returns_none_for_empty_query() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    url = crawler.search_datasheet(product_type="   ", supplier_hints=("Axis",))
    assert url is None


def test_supplier_datasheet_does_not_use_thread_bridge_inside_event_loop_in_seed_only_mode(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    called = {"run_in_thread": False}

    def fake_run_in_thread(callback, /, **kwargs):
        called["run_in_thread"] = True
        return []

    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: True)
    monkeypatch.setattr(
        crawler,
        "_seed_datasheet_urls",
        lambda **_kwargs: ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"],
    )
    monkeypatch.setattr(crawler, "_run_in_thread", fake_run_in_thread)

    url = crawler.search_datasheet(product_type="Camera", supplier_hints=("Axis",))

    assert url is not None
    assert "axis.com" in url
    assert called["run_in_thread"] is False


def test_supplier_datasheet_does_not_call_sync_search_in_seed_only_mode(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    calls = {"sync_search": False}

    def fake_sync_search(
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
        progress_state=None,
    ) -> list[str]:
        calls["sync_search"] = True
        return ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"]

    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: False)
    monkeypatch.setattr(
        crawler,
        "_seed_datasheet_urls",
        lambda **_kwargs: ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"],
    )
    monkeypatch.setattr(crawler, "_search_datasheets_on_supplier_site", fake_sync_search)

    url = crawler.search_datasheet(product_type="Camera", supplier_hints=("Axis", "Hikvision"))

    assert url is not None
    assert calls["sync_search"] is False


def test_supplier_datasheet_uses_thread_bridge_when_seed_only_disabled(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True, seed_only_mode=False)
    captured: dict[str, object] = {}

    def fake_run_in_thread(callback, /, **kwargs):
        captured["callback"] = callback
        captured["kwargs"] = kwargs
        return ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"]

    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: True)
    monkeypatch.setattr(crawler, "_seed_datasheet_urls", lambda **_kwargs: [])
    monkeypatch.setattr(crawler, "_run_in_thread", fake_run_in_thread)

    url = crawler.search_datasheet(product_type="Camera", supplier_hints=("Axis",))

    assert url is not None
    assert captured["callback"] == crawler._search_datasheets_on_supplier_site
    assert isinstance(captured["kwargs"], dict)
    assert captured["kwargs"]["supplier"] == "Axis"
    assert captured["kwargs"]["query"] == "Camera"


def test_supplier_datasheet_calls_sync_search_when_seed_only_disabled(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True, seed_only_mode=False)
    calls: list[tuple[str, str, str]] = []

    def fake_sync_search(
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
        progress_state=None,
    ) -> list[str]:
        calls.append((supplier, homepage, query))
        return ["https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"]

    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: False)
    monkeypatch.setattr(crawler, "_seed_datasheet_urls", lambda **_kwargs: [])
    monkeypatch.setattr(crawler, "_search_datasheets_on_supplier_site", fake_sync_search)

    url = crawler.search_datasheet(product_type="Camera", supplier_hints=("Axis", "Hikvision"))

    assert url is not None
    assert len(calls) == 1
    assert calls[0][0] == "Axis"
    assert calls[0][2] == "Camera"


def test_supplier_datasheet_filters_excluded_urls(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    monkeypatch.setattr(
        crawler,
        "_seed_datasheet_urls",
        lambda **_kwargs: [
            "https://www.axis.com/dam/public/1a/2b/camera-a.pdf",
            "https://www.axis.com/dam/public/1a/2b/camera-b.pdf",
        ],
    )

    urls = crawler.search_datasheets(
        product_type="Camera",
        supplier_hints=("Axis",),
        excluded_urls={"https://www.axis.com/dam/public/1a/2b/camera-a.pdf"},
        max_results=8,
    )

    assert urls == ["https://www.axis.com/dam/public/1a/2b/camera-b.pdf"]


def test_supplier_datasheet_primary_url_filter_rejects_auxiliary_docs() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    urls = crawler._filter_primary_datasheet_urls(
        [
            "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf",
            "https://www.axis.com/dam/public/1a/2b/axis-5-year-limited-hardware-warranty-en-US_78097.pdf",
            "https://www.axis.com/dam/public/b1/35/ec/how-to--2n-and-axis-camera-station-pro-en-US-453156.pdf",
        ]
    )

    assert urls == ["https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf"]


def test_supplier_datasheet_seed_filters_auxiliary_docs(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    def fake_run_async_with_timeout(coroutine, **_kwargs):
        close_fn = getattr(coroutine, "close", None)
        if callable(close_fn):
            close_fn()
        return [
            "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf",
            "https://www.axis.com/dam/public/1a/2b/axis-5-year-limited-hardware-warranty-en-US_78097.pdf",
            "https://www.axis.com/dam/public/b1/35/ec/how-to--2n-and-axis-camera-station-pro-en-US-453156.pdf",
        ]

    monkeypatch.setattr(crawler, "_run_async_with_timeout", fake_run_async_with_timeout)

    seeded = crawler._seed_datasheet_urls(
        homepage="https://www.axis.com/",
        supplier_domain="axis.com",
        allowed_document_domains=("axis.com",),
        query="Camera",
    )

    assert seeded == ["https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf"]


def test_supplier_datasheet_seed_filters_non_en_vi_language_urls(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    def fake_run_async_with_timeout(coroutine, **_kwargs):
        close_fn = getattr(coroutine, "close", None)
        if callable(close_fn):
            close_fn()
        return [
            "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet-en-US.pdf",
            "https://www.axis.com/dam/public/1a/2b/camera-b-datasheet-vi-VN.pdf",
            "https://www.axis.com/dam/public/1a/2b/camera-c-datasheet-de-DE.pdf",
            "https://www.axis.com/dam/public/1a/2b/camera-d-datasheet.pdf",
        ]

    monkeypatch.setattr(crawler, "_run_async_with_timeout", fake_run_async_with_timeout)

    seeded = crawler._seed_datasheet_urls(
        homepage="https://www.axis.com/",
        supplier_domain="axis.com",
        allowed_document_domains=("axis.com",),
        query="Camera",
    )

    assert seeded == [
        "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet-en-US.pdf",
        "https://www.axis.com/dam/public/1a/2b/camera-b-datasheet-vi-VN.pdf",
        "https://www.axis.com/dam/public/1a/2b/camera-d-datasheet.pdf",
    ]


def test_is_allowed_seed_language_url_accepts_en_vi_and_neutral_rejects_other_lang() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    assert crawler._is_allowed_seed_language_url(
        "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet-en-US.pdf"
    )
    assert crawler._is_allowed_seed_language_url(
        "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet-vi-VN.pdf"
    )
    assert crawler._is_allowed_seed_language_url(
        "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf"
    )
    assert not crawler._is_allowed_seed_language_url(
        "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet-de-DE.pdf"
    )


def test_scan_page_links_skips_non_en_vi_urls() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    page = _FakePage(
        links=[
            _FakeLink("/dam/public/1a/2b/camera-a-datasheet-en-US.pdf", "Datasheet"),
            _FakeLink("/dam/public/1a/2b/camera-b-datasheet-de-DE.pdf", "Datasheet"),
            _FakeLink("/products/camera/c123-en-US", "Camera Product"),
            _FakeLink("/products/camera/c456-de-DE", "Camera Product"),
        ]
    )
    queue: deque[str] = deque()
    queued: set[str] = set()
    visited: set[str] = set()
    datasheet_candidates: list[str] = []
    datasheet_seen: set[str] = set()

    crawler._scan_page_links(
        page=page,
        base_url="https://www.axis.com/",
        supplier_domain="axis.com",
        allowed_document_domains=("axis.com",),
        allowed_crawl_prefixes=("https://www.axis.com/products/",),
        product_type="Camera",
        supplier="Axis",
        queue=queue,
        queued=queued,
        visited=visited,
        datasheet_candidates=datasheet_candidates,
        datasheet_seen=datasheet_seen,
        queue_limit=20,
    )

    assert datasheet_candidates == [
        "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet-en-US.pdf"
    ]
    assert list(queue) == ["https://www.axis.com/products/camera/c123-en-US"]


def test_extract_datasheet_links_on_page_skips_non_en_vi_urls() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    page = _FakePage(
        links=[
            _FakeLink("/dam/public/1a/2b/camera-a-datasheet-en-US.pdf", "Datasheet"),
            _FakeLink("/dam/public/1a/2b/camera-b-datasheet-de-DE.pdf", "Datasheet"),
            _FakeLink("/dam/public/1a/2b/camera-c-datasheet.pdf", "Datasheet"),
        ]
    )

    urls = crawler._extract_datasheet_links_on_page(
        page=page,
        base_url="https://www.axis.com/",
        supplier_domain="axis.com",
        allowed_document_domains=("axis.com",),
        max_results=10,
    )

    assert urls == [
        "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet-en-US.pdf",
        "https://www.axis.com/dam/public/1a/2b/camera-c-datasheet.pdf",
    ]


def test_supplier_datasheet_seed_cache_skips_urls_on_next_run(monkeypatch, tmp_path) -> None:
    cache_file = tmp_path / "supplier-seed-cache.txt"

    def fake_run_async_with_timeout(coroutine, **_kwargs):
        close_fn = getattr(coroutine, "close", None)
        if callable(close_fn):
            close_fn()
        return [
            "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf",
        ]

    crawler_first = SupplierDatasheetCrawler(
        timeout_ms=5000,
        headless=True,
        seed_only_mode=True,
        seed_cache_enabled=True,
        seed_cache_file=str(cache_file),
    )
    monkeypatch.setattr(crawler_first, "_run_async_with_timeout", fake_run_async_with_timeout)

    first_urls = crawler_first.search_datasheets(
        product_type="Camera",
        supplier_hints=("Axis",),
        max_results=5,
    )

    crawler_second = SupplierDatasheetCrawler(
        timeout_ms=5000,
        headless=True,
        seed_only_mode=True,
        seed_cache_enabled=True,
        seed_cache_file=str(cache_file),
    )
    monkeypatch.setattr(crawler_second, "_run_async_with_timeout", fake_run_async_with_timeout)
    second_urls = crawler_second.search_datasheets(
        product_type="Camera",
        supplier_hints=("Axis",),
        max_results=5,
    )

    assert first_urls == ["https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf"]
    assert second_urls == []


def test_supplier_datasheet_short_circuits_when_seeded_candidates_enough(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    called = {"crawl": False}

    def fake_sync_search(**_kwargs):
        called["crawl"] = True
        return []

    monkeypatch.setattr(
        crawler,
        "_seed_datasheet_urls",
        lambda **_kwargs: [
            "https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf",
            "https://www.axis.com/dam/public/1a/2b/camera-b-datasheet.pdf",
        ],
    )
    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: False)
    monkeypatch.setattr(crawler, "_search_datasheets_on_supplier_site", fake_sync_search)

    urls = crawler.search_datasheets(
        product_type="Camera",
        supplier_hints=("Axis",),
        max_results=1,
    )

    assert urls == ["https://www.axis.com/dam/public/1a/2b/camera-a-datasheet.pdf"]
    assert called["crawl"] is False


def test_supplier_datasheet_query_variants_include_computer_aliases() -> None:
    queries = SupplierDatasheetCrawler._query_variants_for_product_type("Computer")

    assert queries == (
        "Computer",
        "desktop",
        "workstation",
        "mini pc",
        "thin client",
        "all-in-one",
    )


def test_supplier_datasheet_uses_product_type_specific_homepage_override() -> None:
    assert (
        SupplierDatasheetCrawler._homepage_for_supplier(product_type="Server", supplier="Lenovo")
        == "https://lenovopress.lenovo.com/"
    )
    assert (
        SupplierDatasheetCrawler._homepage_for_supplier(product_type="Server", supplier="HPE")
        == "https://www.hpe.com/psnow/"
    )
    assert (
        SupplierDatasheetCrawler._homepage_for_supplier(product_type="Computer", supplier="Lenovo")
        == "https://www.lenovo.com/"
    )
    assert (
        SupplierDatasheetCrawler._homepage_for_supplier(product_type="Monitor", supplier="LG")
        == "https://www.lg.com/us/business/downloads"
    )
    assert (
        SupplierDatasheetCrawler._homepage_for_supplier(product_type="Monitor", supplier="Samsung")
        == "https://www.samsung.com/us/support/computing/monitors/"
    )
    assert (
        SupplierDatasheetCrawler._homepage_for_supplier(product_type="Monitor", supplier="Sony")
        == "https://pro.sony/ue_US/products/pro-displays"
    )


def test_supplier_datasheet_allowed_document_domains_include_vendor_cdn() -> None:
    lg_domains = SupplierDatasheetCrawler._allowed_document_domains_for_supplier(
        supplier="LG",
        homepage="https://www.lg.com/us/business/downloads",
    )
    samsung_domains = SupplierDatasheetCrawler._allowed_document_domains_for_supplier(
        supplier="Samsung",
        homepage="https://www.samsung.com/us/support/computing/monitors/",
    )

    assert "lg.com" in lg_domains
    assert "media.us.lg.com" in lg_domains
    assert "samsung.com" in samsung_domains
    assert "image-us.samsung.com" in samsung_domains
    assert "org.downloadcenter.samsung.com" in samsung_domains


def test_supplier_datasheet_allowed_crawl_prefixes_keep_monitor_crawl_in_vendor_sections() -> None:
    lg_prefixes = SupplierDatasheetCrawler._allowed_crawl_prefixes_for_supplier(
        product_type="Monitor",
        supplier="LG",
        homepage="https://www.lg.com/us/business/downloads",
    )

    assert "https://www.lg.com/us/business/downloads" in lg_prefixes
    assert "https://www.lg.com/us/business/commercial-displays" in lg_prefixes
    assert "https://solutions.lg.com/us/medical-monitors" in lg_prefixes
    assert "https://solutions.lg.com/us/support" not in lg_prefixes


def test_supplier_datasheet_uses_smaller_fallback_crawl_limit_for_lg_monitor() -> None:
    limit = SupplierDatasheetCrawler._fallback_crawl_limit_for_supplier(
        product_type="Monitor",
        supplier="LG",
        max_results=800,
        max_crawl_pages=300,
    )

    assert limit == 60


def test_supplier_datasheet_uses_tighter_fallback_crawl_limit_for_samsung_monitor() -> None:
    limit = SupplierDatasheetCrawler._fallback_crawl_limit_for_supplier(
        product_type="Monitor",
        supplier="Samsung",
        max_results=800,
        max_crawl_pages=300,
    )

    assert limit == 30


def test_supplier_datasheet_caps_monitor_output_urls_by_supplier() -> None:
    assert SupplierDatasheetCrawler._max_output_urls_for_supplier(
        product_type="Monitor",
        supplier="LG",
        max_results=800,
    ) == 80
    assert SupplierDatasheetCrawler._max_output_urls_for_supplier(
        product_type="Monitor",
        supplier="Samsung",
        max_results=800,
    ) == 20


def test_supplier_datasheet_detects_denied_crawl_paths_for_lg_monitor() -> None:
    assert SupplierDatasheetCrawler._is_denied_crawl_path(
        url="https://solutions.lg.com/us/medical-monitors/discontinued",
        product_type="Monitor",
        supplier="LG",
    )
    assert SupplierDatasheetCrawler._is_denied_crawl_path(
        url="https://solutions.lg.com/us/support/announcements-detail/foo",
        product_type="Monitor",
        supplier="LG",
    )
    assert not SupplierDatasheetCrawler._is_denied_crawl_path(
        url="https://solutions.lg.com/us/medical-monitors/lg-32hq713d-b",
        product_type="Monitor",
        supplier="LG",
    )
    assert SupplierDatasheetCrawler._is_denied_crawl_path(
        url="https://www.samsung.com/us/business/displayses/65-bet-h-series/",
        product_type="Monitor",
        supplier="Samsung",
    )


def test_supplier_datasheet_stops_early_only_after_enough_candidates_stall() -> None:
    assert not SupplierDatasheetCrawler._should_stop_crawl_early(
        datasheet_candidate_count=20,
        stagnant_pages=50,
        stall_limit=12,
    )
    assert SupplierDatasheetCrawler._should_stop_crawl_early(
        datasheet_candidate_count=266,
        stagnant_pages=12,
        stall_limit=12,
    )


def test_supplier_datasheet_filters_lg_monitor_noise_urls() -> None:
    urls = SupplierDatasheetCrawler._filter_datasheet_urls_for_supplier(
        urls=[
            "https://media.us.lg.com/m/47bac1/original/UH5J-M-Series-Spec-Sheet.pdf",
            "https://media.us.lg.com/m/5088d/original/16Z90S-V-Series-gram-Spec-Sheet.pdf",
            "https://media.us.lg.com/m/5355f/original/CLOi-ServeBot-Spec-Sheet.pdf",
            "https://media.us.lg.com/m/694ec/original/BU50RG-Laser-Projector-Spec-Sheet.pdf",
        ],
        product_type="Monitor",
        supplier="LG",
    )

    assert urls == [
        "https://media.us.lg.com/m/47bac1/original/UH5J-M-Series-Spec-Sheet.pdf",
    ]


def test_supplier_datasheet_extracts_samsung_popular_models_from_download_center_html(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    monkeypatch.setattr(
        crawler,
        "_request_text_url",
        lambda **_kwargs: """
        <li data-sdf-prop="popularModels">[{&quot;iaCode&quot;:&quot;5401&quot;,&quot;models&quot;:[{&quot;modelName&quot;:&quot;QB43C&quot;},{&quot;modelName&quot;:&quot;S34C652UAU&quot;},{&quot;modelName&quot;:&quot;QB43C&quot;}]}]</li>
        """,
    )

    models = crawler._extract_samsung_download_center_popular_models(
        homepage="https://www.samsung.com/us/support/computing/monitors/",
    )

    assert models == ["QB43C", "S34C652UAU"]


def test_supplier_datasheet_identifies_samsung_primary_download_center_doc() -> None:
    assert not SupplierDatasheetCrawler._is_samsung_download_center_primary_doc(
        {
            "category": "EB Technical(B2B)",
            "name": "Technical Datasheet",
            "realFileName": "TCO10_D1024110054_2_S34C652UAU_S34C650VAE.PDF",
            "downloadPermission": "Y",
        }
    )
    assert SupplierDatasheetCrawler._is_samsung_download_center_primary_doc(
        {
            "category": "EB Technical(B2B)",
            "name": "Technical Datasheet",
            "realFileName": "TCO10_D1024110054_2_S34C652UAU_S34C650VAE.PDF",
            "downloadPermission": "N",
        }
    )
    assert not SupplierDatasheetCrawler._is_samsung_download_center_primary_doc(
        {
            "category": "User Manual",
            "name": "User Manual",
            "realFileName": "manual.pdf",
            "downloadPermission": "Y",
        }
    )
    assert not SupplierDatasheetCrawler._is_samsung_download_center_primary_doc(
        {
            "category": "EB Technical(B2B)",
            "name": "Thermal guide",
            "realFileName": "thermal_guide.pdf",
            "downloadPermission": "N",
        }
    )


def test_supplier_datasheet_resolves_strategy_chain_for_samsung_monitor() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    strategies = crawler._resolve_discovery_strategies(
        product_type="Monitor",
        supplier="Samsung",
    )

    assert [strategy.name for strategy in strategies] == [
        "samsung_monitor_category_support_docs",
        "samsung_monitor_download_center_api",
    ]


def test_supplier_datasheet_resolves_strategy_chain_for_sony_monitor() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    strategies = crawler._resolve_discovery_strategies(
        product_type="Monitor",
        supplier="Sony",
    )

    assert [strategy.name for strategy in strategies] == [
        "sony_monitor_category_pdf_docs",
    ]


def test_supplier_datasheet_resolves_strategy_chain_for_dahua_camera() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    strategies = crawler._resolve_discovery_strategies(
        product_type="Camera",
        supplier="Dahua",
    )

    assert [strategy.name for strategy in strategies] == [
        "dahua_product_sitemap_datasheets",
        DIRECT_PDF_DISCOVERY_STRATEGY_NAME,
    ]


def test_supplier_datasheet_stops_after_terminal_strategy_with_candidates(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    called: list[str] = []

    class _TerminalStrategy:
        name = "terminal_strategy"

        def discover(self, *, crawler, request):
            called.append(self.name)
            return SupplierDiscoveryResult(
                strategy_name=self.name,
                candidate_urls=["https://materialfile.dahuasecurity.com/example-datasheet.pdf"],
                metadata={"terminal": True},
            )

    class _FallbackStrategy:
        name = "fallback_strategy"

        def discover(self, *, crawler, request):
            called.append(self.name)
            return SupplierDiscoveryResult(strategy_name=self.name)

    monkeypatch.setattr(
        crawler,
        "_resolve_discovery_strategies",
        lambda **_kwargs: (_TerminalStrategy(), _FallbackStrategy()),
    )

    results = crawler._run_discovery_strategies(
        product_type="Camera",
        supplier="Dahua",
        homepage="https://www.dahuatech.com/",
        query="Camera",
        excluded_urls=set(),
        max_results=800,
        allowed_document_domains=("dahuasecurity.com", "materialfile.dahuasecurity.com"),
    )

    assert called == ["terminal_strategy"]
    assert [result.strategy_name for result in results] == ["terminal_strategy"]


def test_supplier_datasheet_uses_direct_pdf_seed_strategy_by_default() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    strategies = crawler._resolve_discovery_strategies(
        product_type="Camera",
        supplier="Axis",
    )

    assert [strategy.name for strategy in strategies] == [DIRECT_PDF_DISCOVERY_STRATEGY_NAME]


def test_supplier_datasheet_extracts_dahua_product_urls_from_sitemap() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    body = """
    <url><loc>https://www.dahuasecurity.com/products/network-products/network-cameras/WizSense-2-Series/Smart-Dual-Light/IPC-HFW2849T-AS-IL</loc></url>
    <url><loc>https://www.dahuasecurity.com/products/All-Products/Discontinued-Products/Network-Cameras/IPC-HF8630F-E</loc></url>
    <url><loc>https://www.dahuasecurity.com/products/network-products/network-recorders/nvr-series/DHI-NVR5216</loc></url>
    """

    urls = crawler._extract_dahua_product_urls_from_sitemap(
        body=body,
        product_type="Camera",
        query="ip camera",
    )

    assert urls == [
        "https://www.dahuasecurity.com/products/network-products/network-cameras/WizSense-2-Series/Smart-Dual-Light/IPC-HFW2849T-AS-IL"
    ]


def test_supplier_datasheet_extracts_dahua_datasheet_urls_from_product_html() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    body = """
    <a href="https://materialfile.dahuasecurity.com/uploads/cpq/prm-os-srv-res/smart/datasheetzipfiles/IPC-HFW2849T-AS-IL_S0_datasheet_20250219.pdf">Datasheet</a>
    <a href="https://materialfile.dahuasecurity.com/uploads/cpq/52747/user_manual/Dahua_Bullet_Network_Camera_Quick_Start_Guide_V1.0.4.pdf">Manual</a>
    """

    urls = crawler._extract_dahua_datasheet_urls_from_product_html(
        body=body,
        base_url="https://www.dahuasecurity.com/products/network-products/network-cameras/WizSense-2-Series/Smart-Dual-Light/IPC-HFW2849T-AS-IL",
        allowed_document_domains=("dahuasecurity.com", "materialfile.dahuasecurity.com"),
    )

    assert urls == [
        "https://materialfile.dahuasecurity.com/uploads/cpq/prm-os-srv-res/smart/datasheetzipfiles/IPC-HFW2849T-AS-IL_S0_datasheet_20250219.pdf"
    ]


def test_supplier_datasheet_extracts_samsung_monitor_product_and_support_urls_from_category_html() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    body = """
    <a href="/us/business/monitors/viewfinity-high-resolution-monitor/">Viewfinity</a>
    <a href="/us/business/computing/monitors/800-series/cj890-series-43-curved-lc43j890dknxza/">CJ890</a>
    <a href="/us/business/support/resource-center/">Resource Center</a>
    <a href="/us/business/support/">Product Support</a>
    """

    product_urls = crawler._extract_samsung_monitor_product_urls_from_html(
        body=body,
        base_url="https://www.samsung.com/us/business/computing/monitors/",
    )
    support_urls = crawler._extract_samsung_monitor_support_urls_from_html(
        body=body,
        base_url="https://www.samsung.com/us/business/computing/monitors/",
    )

    assert "https://www.samsung.com/us/business/monitors/viewfinity-high-resolution-monitor/" in product_urls
    assert (
        "https://www.samsung.com/us/business/computing/monitors/800-series/cj890-series-43-curved-lc43j890dknxza/"
        in product_urls
    )
    assert "https://www.samsung.com/us/business/support/" in support_urls
    assert (
        "https://www.samsung.com/us/business/support/resource-center/?resource_type=Datasheets,Brochures"
        in support_urls
    )


def test_supplier_datasheet_category_support_strategy_discovers_public_docs_from_product_and_support_pages(
    monkeypatch,
) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    pages = {
        "https://www.samsung.com/us/business/computing/monitors/": """
            <a href="/us/business/computing/monitors/800-series/cj890-series-43-curved-lc43j890dknxza/">CJ890</a>
            <a href="/us/business/support/resource-center/">Resource Center</a>
        """,
        "https://www.samsung.com/us/business/computing/monitors/explore/": "",
        "https://www.samsung.com/us/business/monitors/viewfinity-high-resolution-monitor/": "",
        "https://www.samsung.com/us/business/displays/": "",
        "https://www.samsung.com/us/business/computing/monitors/800-series/cj890-series-43-curved-lc43j890dknxza/": """
            <a href="https://image-us.samsung.com/business/monitors/CJ890-datasheet.pdf">Datasheet</a>
            <a href="/us/business/support/">Support</a>
        """,
        "https://www.samsung.com/us/business/support/resource-center/": """
            <a href="https://image-us.samsung.com/business/monitors/CJ890-brochure.pdf">Brochure</a>
        """,
        "https://www.samsung.com/us/business/support/resource-center/?resource_type=Datasheets,Brochures": """
            <a href="https://image-us.samsung.com/business/monitors/CJ890-datasheet.pdf">Datasheet</a>
        """,
        "https://www.samsung.com/us/business/support/": "",
    }

    monkeypatch.setattr(
        crawler,
        "_safe_request_text_url",
        lambda **kwargs: pages.get(kwargs["url"], ""),
    )

    result = crawler._discover_samsung_monitor_category_support_docs(
        homepage="https://www.samsung.com/us/business/computing/monitors/",
        query="Monitor",
        excluded_urls=set(),
        max_results=5,
        allowed_document_domains=("samsung.com", "image-us.samsung.com"),
    )

    assert isinstance(result, SupplierDiscoveryResult)
    assert result.strategy_name == "samsung_monitor_category_support_docs"
    assert (
        "https://www.samsung.com/us/business/computing/monitors/800-series/cj890-series-43-curved-lc43j890dknxza/"
        in result.product_urls
    )
    assert "https://www.samsung.com/us/business/support/" in result.support_urls
    assert result.candidate_urls == [
        "https://image-us.samsung.com/business/monitors/CJ890-datasheet.pdf",
    ]


def test_supplier_datasheet_extracts_sony_monitor_product_and_pdf_urls_from_category_html() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    body = """
    <a href="/ue_US/products/pro-displays/fw-98bz53l">FW-98BZ53L</a>
    <a href="/ue_US/products/pro-displays/bravia-bz40p-series">BZ40P Series</a>
    """

    product_urls = crawler._extract_sony_monitor_product_urls_from_html(
        body=body,
        base_url="https://pro.sony/ue_US/products/pro-displays?cpint=spt-proside_projection",
    )
    candidate_urls = crawler._extract_sony_monitor_pdf_urls_from_html(
        body=body,
        base_url="https://pro.sony/ue_US/products/pro-displays?cpint=spt-proside_projection",
    )

    assert product_urls == [
        "https://pro.sony/ue_US/products/pro-displays/fw-98bz53l",
        "https://pro.sony/ue_US/products/pro-displays/bravia-bz40p-series",
    ]
    assert candidate_urls == [
        "https://pro.sony/ue_US/pdf/products/pro-displays/fw-98bz53l",
        "https://pro.sony/ue_US/pdf/products/pro-displays/bravia-bz40p-series",
    ]


def test_supplier_datasheet_sony_category_strategy_discovers_public_pdf_docs(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    pages = {
        "https://pro.sony/ue_US/products/pro-displays?cpint=spt-proside_projection": """
            <a href="/ue_US/products/pro-displays/fw-98bz53l">FW-98BZ53L</a>
            <a href="/ue_US/products/pro-displays/bravia-bz40p-series">BZ40P Series</a>
        """,
        "https://pro.sony/ue_US/products/pro-displays": "",
        "https://pro.sony/ue_US/products/professional-displays?cpint=spt-proside_projection": "",
    }

    monkeypatch.setattr(
        crawler,
        "_safe_request_text_url",
        lambda **kwargs: pages.get(kwargs["url"], ""),
    )
    monkeypatch.setattr(
        crawler,
        "_safe_fetch_page_html_with_playwright",
        lambda **_kwargs: "",
    )

    result = crawler._discover_sony_monitor_category_pdf_docs(
        homepage="https://pro.sony/ue_US/products/pro-displays",
        query="professional display",
        excluded_urls=set(),
        max_results=5,
    )

    assert isinstance(result, SupplierDiscoveryResult)
    assert result.strategy_name == "sony_monitor_category_pdf_docs"
    assert result.product_urls == [
        "https://pro.sony/ue_US/products/pro-displays/fw-98bz53l",
        "https://pro.sony/ue_US/products/pro-displays/bravia-bz40p-series",
    ]
    assert result.candidate_urls == [
        "https://pro.sony/ue_US/pdf/products/pro-displays/fw-98bz53l",
        "https://pro.sony/ue_US/pdf/products/pro-displays/bravia-bz40p-series",
    ]


def test_supplier_datasheet_sony_category_strategy_uses_playwright_html_fallback(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    monkeypatch.setattr(
        crawler,
        "_safe_request_text_url",
        lambda **_kwargs: "",
    )
    monkeypatch.setattr(
        crawler,
        "_safe_fetch_page_html_with_playwright",
        lambda **_kwargs: """
            <a href="/ue_US/products/pro-displays/fw-98bz53l">FW-98BZ53L</a>
        """,
    )

    result = crawler._discover_sony_monitor_category_pdf_docs(
        homepage="https://pro.sony/ue_US/products/pro-displays",
        query="professional display",
        excluded_urls=set(),
        max_results=5,
    )

    assert result.candidate_urls == [
        "https://pro.sony/ue_US/pdf/products/pro-displays/fw-98bz53l",
    ]


def test_supplier_datasheet_skips_site_crawl_for_samsung_monitor_when_direct_discovery_enabled(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    called = {"site_search": False}

    monkeypatch.setattr(
        crawler,
        "_run_discovery_strategies",
        lambda **_kwargs: [
            SupplierDiscoveryResult(
                strategy_name="samsung_monitor_category_support_docs",
                candidate_urls=[
                    "https://org.downloadcenter.samsung.com/downloadfile/ContentsFileVDEB.aspx?CttFileID=1"
                ],
            )
        ],
    )
    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: False)

    def fake_site_search(**_kwargs):
        called["site_search"] = True
        return []

    monkeypatch.setattr(crawler, "_search_datasheets_on_supplier_site", fake_site_search)

    urls = crawler._search_datasheets_for_supplier(
        product_type="Monitor",
        supplier="Samsung",
        homepage="https://www.samsung.com/us/support/computing/monitors/",
        query="display",
        excluded_urls=set(),
        max_results=5,
    )

    assert urls == ["https://org.downloadcenter.samsung.com/downloadfile/ContentsFileVDEB.aspx?CttFileID=1"]
    assert called["site_search"] is False


def test_supplier_datasheet_skips_site_crawl_for_sony_monitor_when_direct_discovery_enabled(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    called = {"site_search": False}

    monkeypatch.setattr(
        crawler,
        "_run_discovery_strategies",
        lambda **_kwargs: [
            SupplierDiscoveryResult(
                strategy_name="sony_monitor_category_pdf_docs",
                candidate_urls=[
                    "https://pro.sony/ue_US/pdf/products/pro-displays/fw-98bz53l"
                ],
            )
        ],
    )
    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: False)

    def fake_site_search(**_kwargs):
        called["site_search"] = True
        return []

    monkeypatch.setattr(crawler, "_search_datasheets_on_supplier_site", fake_site_search)

    urls = crawler._search_datasheets_for_supplier(
        product_type="Monitor",
        supplier="Sony",
        homepage="https://pro.sony/ue_US/products/pro-displays",
        query="professional display",
        excluded_urls=set(),
        max_results=5,
    )

    assert urls == ["https://pro.sony/ue_US/pdf/products/pro-displays/fw-98bz53l"]
    assert called["site_search"] is False


def test_supplier_datasheet_crawl_entrypoints_include_repo_pages() -> None:
    entrypoints = SupplierDatasheetCrawler._crawl_entrypoints_for_supplier(
        product_type="Monitor",
        supplier="LG",
        homepage="https://www.lg.com/us/business/downloads",
    )

    assert entrypoints[0] == "https://www.lg.com/us/business/downloads"
    assert "https://www.lg.com/us/business/commercial-display/resources-hub" in entrypoints
    assert "https://www.lg.com/us/business/commercial-displays" in entrypoints


def test_supplier_datasheet_prefers_supplier_specific_monitor_fallback_query() -> None:
    query = SupplierDatasheetCrawler._seed_only_crawl_fallback_query(
        product_type="Monitor",
        supplier="LG",
        queries=("Monitor", "monitor", "display", "commercial display"),
    )

    assert query == "commercial display"


def test_supplier_datasheet_disables_seed_only_fallback_for_direct_discovery_pairs() -> None:
    query = SupplierDatasheetCrawler._seed_only_crawl_fallback_query(
        product_type="Monitor",
        supplier="Samsung",
        queries=("Monitor", "display", "commercial display"),
    )

    assert query is None


def test_supplier_datasheet_repo_seed_accepts_vendor_cdn_pdf(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    monkeypatch.setattr(
        crawler,
        "_collect_candidate_urls_from_repo_entrypoint",
        lambda **_kwargs: [
            "https://media.us.lg.com/m/example/original/LG_SPEC-SHEET_UH5J-H.pdf",
            "https://cdn.search.brave.com/asset.css",
        ],
    )

    urls = crawler._seed_datasheet_urls_from_repo_entrypoints(
        product_type="Monitor",
        supplier="LG",
        homepage="https://www.lg.com/us/business/downloads",
        query="commercial display",
        allowed_document_domains=("lg.com", "media.us.lg.com"),
    )

    assert urls == ["https://media.us.lg.com/m/example/original/LG_SPEC-SHEET_UH5J-H.pdf"]


def test_scan_page_links_respects_allowed_crawl_prefixes_but_keeps_vendor_pdf_candidates() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    page = _FakePage(
        links=[
            _FakeLink(
                "https://www.lg.com/us/business/commercial-displays/lg-75uh5j-h",
                "Commercial Display",
            ),
            _FakeLink(
                "https://www.lg.com/us/support/help-library/lg-monitor-help-123",
                "Help Library",
            ),
            _FakeLink(
                "https://solutions.lg.com/us/medical-monitors/lg-32hq713d-b",
                "Medical Monitor",
            ),
            _FakeLink(
                "https://media.us.lg.com/m/example/original/LG_SPEC-SHEET_UH5J-H.pdf",
                "Datasheet",
            ),
        ]
    )
    queue: deque[str] = deque()
    queued: set[str] = set()
    visited: set[str] = set()
    datasheet_candidates: list[str] = []
    datasheet_seen: set[str] = set()

    crawler._scan_page_links(
        page=page,
        base_url="https://www.lg.com/us/business/downloads",
        supplier_domain="lg.com",
        allowed_document_domains=("lg.com", "solutions.lg.com", "media.us.lg.com"),
        allowed_crawl_prefixes=(
            "https://www.lg.com/us/business/downloads",
            "https://www.lg.com/us/business/commercial-displays",
            "https://solutions.lg.com/us/medical-monitors",
        ),
        product_type="Monitor",
        supplier="LG",
        queue=queue,
        queued=queued,
        visited=visited,
        datasheet_candidates=datasheet_candidates,
        datasheet_seen=datasheet_seen,
        queue_limit=20,
    )

    assert datasheet_candidates == [
        "https://media.us.lg.com/m/example/original/LG_SPEC-SHEET_UH5J-H.pdf"
    ]
    assert set(queue) == {
        "https://www.lg.com/us/business/commercial-displays/lg-75uh5j-h",
        "https://solutions.lg.com/us/medical-monitors/lg-32hq713d-b",
    }


def test_supplier_datasheet_primary_url_filter_accepts_vendor_specific_datasheet_repos() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)

    urls = crawler._filter_primary_datasheet_urls(
        [
            "https://lenovopress.lenovo.com/ds0037.pdf",
            "https://www.axis.com/dam/public/1a/2b/axis-5-year-limited-hardware-warranty-en-US_78097.pdf",
        ]
    )

    assert urls == [
        "https://lenovopress.lenovo.com/ds0037.pdf",
    ]


def test_supplier_datasheet_search_tries_alias_queries_until_match(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    queries_seen: list[str] = []

    def fake_search_for_supplier(
        *,
        product_type: str,
        supplier: str,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
    ) -> list[str]:
        queries_seen.append(query)
        if query == "workstation":
            return ["https://www.dell.com/en-us/workstation-datasheet.pdf"]
        return []

    monkeypatch.setattr(crawler, "_search_datasheets_for_supplier", fake_search_for_supplier)

    urls = crawler.search_datasheets(
        product_type="Computer",
        supplier_hints=("Dell",),
        max_results=1,
    )

    assert urls == ["https://www.dell.com/en-us/workstation-datasheet.pdf"]
    assert queries_seen == ["Computer", "desktop", "workstation"]


def test_supplier_datasheet_queries_for_server_supplier_use_primary_only() -> None:
    queries = SupplierDatasheetCrawler._queries_for_supplier(
        product_type="Server",
        supplier="Dell",
        queries=("Server", "rack server", "tower server", "server system"),
    )

    assert queries == ("Server",)


def test_seeded_fallback_urls_limits_and_dedupes() -> None:
    output = SupplierDatasheetCrawler._seeded_fallback_urls(
        progress_state={
            "seeded_candidates": [
                "https://www.axis.com/a.pdf",
                "https://www.axis.com/a.pdf",
                "https://www.axis.com/b.pdf",
                123,
                "",
            ]
        },
        max_results=2,
    )

    assert output == [
        "https://www.axis.com/a.pdf",
        "https://www.axis.com/b.pdf",
    ]
