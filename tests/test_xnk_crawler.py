from __future__ import annotations

import json
import urllib.parse

import pytest

from src.services import xnk_crawler


def test_crawl_un_comtrade_requires_api_key(tmp_path) -> None:
    with pytest.raises(ValueError):
        xnk_crawler.crawl_un_comtrade(
            api_key="",
            period=2024,
            output_path=str(tmp_path / "xnk.json"),
        )


def test_crawl_un_comtrade_paginates_and_writes_output(tmp_path, monkeypatch) -> None:
    calls: list[str] = []
    payloads = [
        {"dataset": [{"cmdCode": "852580"}, {"cmdCode": "851762"}]},
        {"dataset": [{"cmdCode": "847150"}]},
    ]

    def fake_fetch_json(*, url: str, headers: dict[str, str], timeout_seconds: int):
        calls.append(url)
        index = len(calls) - 1
        return payloads[index]

    monkeypatch.setattr(xnk_crawler, "_fetch_json", fake_fetch_json)
    output_path = tmp_path / "crawled.json"
    result = xnk_crawler.crawl_un_comtrade(
        api_key="demo-key",
        period=2024,
        output_path=str(output_path),
        max_records=2,
        max_pages=10,
    )

    assert result["total_records"] == 3
    assert result["pages_fetched"] == 2
    assert output_path.exists()

    first_query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[0]).query)
    second_query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[1]).query)
    assert first_query["offset"] == ["0"]
    assert second_query["offset"] == ["2"]
    assert first_query["includeDesc"] == ["true"]
    assert second_query["includeDesc"] == ["true"]

    written = json.loads(output_path.read_text(encoding="utf-8"))
    assert len(written["dataset"]) == 3


def test_crawl_un_comtrade_raises_for_api_error_payload(tmp_path, monkeypatch) -> None:
    def fake_fetch_json(*, url: str, headers: dict[str, str], timeout_seconds: int):
        return {"statusCode": 401, "message": "Access denied due to missing subscription key."}

    monkeypatch.setattr(xnk_crawler, "_fetch_json", fake_fetch_json)
    with pytest.raises(RuntimeError):
        xnk_crawler.crawl_un_comtrade(
            api_key="demo-key",
            period=2024,
            output_path=str(tmp_path / "xnk.json"),
        )


def test_crawl_un_comtrade_supports_data_key_payload(tmp_path, monkeypatch) -> None:
    calls: list[str] = []
    payloads = [
        {"count": 3, "data": [{"cmdCode": "852580"}, {"cmdCode": "851762"}], "error": ""},
        {"count": 3, "data": [{"cmdCode": "847150"}], "error": ""},
    ]

    def fake_fetch_json(*, url: str, headers: dict[str, str], timeout_seconds: int):
        calls.append(url)
        index = len(calls) - 1
        return payloads[index]

    monkeypatch.setattr(xnk_crawler, "_fetch_json", fake_fetch_json)
    output_path = tmp_path / "crawled_data_key.json"
    result = xnk_crawler.crawl_un_comtrade(
        api_key="demo-key",
        period=2025,
        output_path=str(output_path),
        max_records=2,
        max_pages=10,
    )

    assert result["total_records"] == 3
    assert result["pages_fetched"] == 2

    first_query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[0]).query)
    second_query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[1]).query)
    assert first_query["offset"] == ["0"]
    assert second_query["offset"] == ["2"]
    assert first_query["includeDesc"] == ["true"]
    assert second_query["includeDesc"] == ["true"]


def test_crawl_un_comtrade_raises_for_nested_error_payload(tmp_path, monkeypatch) -> None:
    def fake_fetch_json(*, url: str, headers: dict[str, str], timeout_seconds: int):
        return {"count": 0, "data": [], "error": {"statusCode": 429, "message": "Too many requests"}}

    monkeypatch.setattr(xnk_crawler, "_fetch_json", fake_fetch_json)
    with pytest.raises(RuntimeError, match="429"):
        xnk_crawler.crawl_un_comtrade(
            api_key="demo-key",
            period=2025,
            output_path=str(tmp_path / "xnk_error.json"),
        )
