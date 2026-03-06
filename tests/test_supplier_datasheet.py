from __future__ import annotations

from src.crawler.supplier_datasheet import SupplierDatasheetCrawler


def test_supplier_datasheet_returns_none_for_empty_query() -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    url = crawler.search_datasheet(product_type="   ", supplier_hints=("Axis",))
    assert url is None


def test_supplier_datasheet_uses_thread_bridge_inside_event_loop(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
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
    assert "axis.com" in url
    assert captured["callback"] == crawler._search_datasheets_on_supplier_site
    assert isinstance(captured["kwargs"], dict)
    assert captured["kwargs"]["supplier"] == "Axis"
    assert captured["kwargs"]["query"] == "Camera"


def test_supplier_datasheet_calls_sync_search_when_not_in_event_loop(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    calls: list[tuple[str, str, str]] = []

    def fake_sync_search(
        *,
        supplier: str,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
        seeded_candidates: list[str] | None = None,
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

    def fake_sync_search(
        *,
        supplier: str,
        homepage: str,
        query: str,
        excluded_urls: set[str],
        max_results: int,
        seeded_candidates: list[str] | None = None,
    ) -> list[str]:
        return [
            "https://www.axis.com/dam/public/1a/2b/camera-a.pdf",
            "https://www.axis.com/dam/public/1a/2b/camera-b.pdf",
        ]

    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: False)
    monkeypatch.setattr(crawler, "_seed_datasheet_urls", lambda **_kwargs: [])
    monkeypatch.setattr(crawler, "_search_datasheets_on_supplier_site", fake_sync_search)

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
