from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from src.crawler.detail import TbmtDetailCrawler


class _FakeLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None


class _FakeContextNode:
    def __init__(self, text: str) -> None:
        self._text = text

    async def inner_text(self) -> str:
        return self._text


class _FakeAnchor:
    def __init__(self, href: str | None, text: str, context_text: str = "", attrs: dict[str, str] | None = None) -> None:
        self._href = href
        self._text = text
        self._context_text = context_text
        self._attrs = attrs or {}

    async def get_attribute(self, name: str) -> str | None:
        if name == "href":
            return self._href
        return self._attrs.get(name)

    async def inner_text(self) -> str:
        return self._text

    def locator(self, _selector: str):
        return _FakeContextNode(self._context_text)


class _FakeAnchorLocator:
    def __init__(self, anchors: list[_FakeAnchor]) -> None:
        self._anchors = anchors

    async def count(self) -> int:
        return len(self._anchors)

    def nth(self, index: int) -> _FakeAnchor:
        return self._anchors[index]


class _FakeScope:
    def __init__(self, anchors: list[_FakeAnchor]) -> None:
        self._anchors = anchors

    def locator(self, _selector: str) -> _FakeAnchorLocator:
        return _FakeAnchorLocator(self._anchors)


def _build_crawler() -> TbmtDetailCrawler:
    return TbmtDetailCrawler(
        base_url="https://muasamcong.mpi.gov.vn",
        timeout_ms=1000,
        headless=True,
        locale="vi-VN",
        timezone_id="Asia/Ho_Chi_Minh",
        min_action_delay_ms=1,
        max_action_delay_ms=1,
        logger=_FakeLogger(),
    )


def test_collect_document_links_requires_tender_tab_open(monkeypatch) -> None:
    crawler = _build_crawler()
    open_tab = AsyncMock(return_value=False)
    resolve_scope = AsyncMock()
    page = object()
    monkeypatch.setattr(crawler, "_open_tender_document_tab", open_tab)
    monkeypatch.setattr(crawler, "_resolve_tender_tab_scope", resolve_scope)

    urls = asyncio.run(crawler._collect_document_links(page=page, detail_url="https://example.com/detail"))

    assert urls == []
    open_tab.assert_awaited_once_with(page, "https://example.com/detail")
    resolve_scope.assert_not_called()


def test_collect_document_links_finds_technical_file_in_tender_tab(monkeypatch) -> None:
    crawler = _build_crawler()
    scope = _FakeScope(
        anchors=[
            _FakeAnchor(href="/files/spec.pdf", text="Yêu cầu về kỹ thuật"),
            _FakeAnchor(href="/files/other.pdf", text="Hồ sơ năng lực"),
        ]
    )
    monkeypatch.setattr(crawler, "_open_tender_document_tab", AsyncMock(return_value=True))
    monkeypatch.setattr(crawler, "_resolve_tender_tab_scope", AsyncMock(return_value=scope))

    urls = asyncio.run(crawler._collect_document_links(page=object(), detail_url="https://example.com/detail"))

    assert urls == ["https://muasamcong.mpi.gov.vn/files/spec.pdf"]


def test_collect_document_links_skips_non_http_href(monkeypatch) -> None:
    crawler = _build_crawler()
    scope = _FakeScope(
        anchors=[
            _FakeAnchor(href="javascript:void(0)", text="Yêu cầu về kỹ thuật"),
            _FakeAnchor(href="#", text="Yêu cầu về kỹ thuật"),
        ]
    )
    monkeypatch.setattr(crawler, "_open_tender_document_tab", AsyncMock(return_value=True))
    monkeypatch.setattr(crawler, "_resolve_tender_tab_scope", AsyncMock(return_value=scope))

    urls = asyncio.run(crawler._collect_document_links(page=object(), detail_url="https://example.com/detail"))

    assert urls == []


def test_collect_document_links_supports_onclick_download_pattern(monkeypatch) -> None:
    crawler = _build_crawler()
    scope = _FakeScope(
        anchors=[
            _FakeAnchor(
                href=None,
                text="Chuong V. Yeu cau ve ky thuat.doc",
                context_text="Chương V: Yêu cầu về kỹ thuật",
                attrs={"onclick": "downloadFile('/api/file/download?fileId=abc123')"},
            )
        ]
    )
    monkeypatch.setattr(crawler, "_open_tender_document_tab", AsyncMock(return_value=True))
    monkeypatch.setattr(crawler, "_resolve_tender_tab_scope", AsyncMock(return_value=scope))

    urls = asyncio.run(crawler._collect_document_links(page=object(), detail_url="https://example.com/detail"))

    assert urls == ["https://muasamcong.mpi.gov.vn/api/file/download?fileId=abc123"]


def test_resolve_candidate_document_url_falls_back_to_click_capture(monkeypatch) -> None:
    crawler = _build_crawler()
    page = object()
    candidate = _FakeAnchor(
        href=None,
        text="Chuong V. Yeu cau ve ky thuat.doc",
        attrs={"id": "48011243-1b2e-4f08-96b7-d56673e50aea,Chuong V. Yeu cau ve ky thuat.doc"},
    )
    click_capture = AsyncMock(return_value="https://muasamcong.mpi.gov.vn/api/file/download?fileId=xyz")
    monkeypatch.setattr(crawler, "_capture_document_url_from_click", click_capture)

    resolved = asyncio.run(
        crawler._resolve_candidate_document_url(page=page, candidate=candidate, detail_url="https://example.com/detail")
    )

    assert resolved == "https://muasamcong.mpi.gov.vn/api/file/download?fileId=xyz"
    click_capture.assert_awaited_once_with(page, candidate, "https://example.com/detail")
