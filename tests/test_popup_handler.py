from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from src.crawler.popup import PopupCloseError, PopupHandler


class _FakeLogger:
    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None


def test_popup_handler_counts_detected_popup(monkeypatch) -> None:
    handler = PopupHandler(logger=_FakeLogger(), min_delay_ms=1, max_delay_ms=1)
    monkeypatch.setattr(handler, "_has_any_popup", AsyncMock(side_effect=[True, False]))
    monkeypatch.setattr(handler, "_close_once", AsyncMock(return_value=True))
    monkeypatch.setattr("src.crawler.popup.human_pause", AsyncMock(return_value=None))

    result = asyncio.run(handler.close_popups(page=object(), page_url="https://example.com"))

    assert result.detected_count == 1
    assert result.close_failures == 0


def test_popup_handler_raises_when_cannot_close(monkeypatch) -> None:
    handler = PopupHandler(logger=_FakeLogger(), min_delay_ms=1, max_delay_ms=1)
    monkeypatch.setattr(handler, "_has_any_popup", AsyncMock(return_value=True))
    monkeypatch.setattr(handler, "_close_once", AsyncMock(return_value=False))

    with pytest.raises(PopupCloseError):
        asyncio.run(handler.close_popups(page=object(), page_url="https://example.com"))
