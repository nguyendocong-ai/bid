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
        return "https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"

    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: True)
    monkeypatch.setattr(crawler, "_run_in_thread", fake_run_in_thread)

    url = crawler.search_datasheet(product_type="Camera", supplier_hints=("Axis",))

    assert url is not None
    assert "axis.com" in url
    assert captured["callback"] == crawler._search_datasheet_on_supplier_site
    assert isinstance(captured["kwargs"], dict)
    assert captured["kwargs"]["supplier"] == "Axis"
    assert captured["kwargs"]["query"] == "Camera"


def test_supplier_datasheet_calls_sync_search_when_not_in_event_loop(monkeypatch) -> None:
    crawler = SupplierDatasheetCrawler(timeout_ms=5000, headless=True)
    calls: list[tuple[str, str, str]] = []

    def fake_sync_search(*, supplier: str, homepage: str, query: str) -> str | None:
        calls.append((supplier, homepage, query))
        return "https://www.axis.com/dam/public/1a/2b/camera-datasheet.pdf"

    monkeypatch.setattr(crawler, "_is_running_in_event_loop", lambda: False)
    monkeypatch.setattr(crawler, "_search_datasheet_on_supplier_site", fake_sync_search)

    url = crawler.search_datasheet(product_type="Camera", supplier_hints=("Axis", "Hikvision"))

    assert url is not None
    assert len(calls) == 1
    assert calls[0][0] == "Axis"
    assert calls[0][2] == "Camera"
