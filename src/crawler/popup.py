"""Xử lý popup/modal cản trở thao tác crawl trên trang web."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from src.crawler.anti_detection import human_pause


class PopupCloseError(RuntimeError):
    """Bắn ra khi popup chặn thao tác nhưng không đóng được."""


@dataclass(frozen=True)
class PopupHandlingResult:
    # Kết quả xử lý popup để caller biết có thấy popup và có đóng được hay không.
    detected_count: int
    close_failures: int


class PopupHandler:
    """Tìm và đóng popup theo vài chiến lược an toàn trước khi crawl."""

    def __init__(self, logger, min_delay_ms: int, max_delay_ms: int) -> None:
        self._logger = logger
        self._min_delay_ms = min_delay_ms
        self._max_delay_ms = max_delay_ms
        self._close_button_pattern = re.compile(
            r"dong|close|tat|dong y|xac nhan|agree|accept|ok",
            re.IGNORECASE,
        )

    async def close_popups(self, page: Any, page_url: str, max_attempts: int = 3) -> PopupHandlingResult:
        # Cố gắng đóng nhiều lần vì một số popup bật nối tiếp nhau.
        detected = 0
        close_failures = 0

        for attempt in range(1, max_attempts + 1):
            has_popup = await self._has_any_popup(page)
            if not has_popup:
                break
            detected += 1
            self._logger.info(
                "popup_detected",
                extra={"event": "popup_detected", "page_url": page_url, "attempt": attempt},
            )
            closed = await self._close_once(page)
            if not closed:
                close_failures += 1
                self._logger.warning(
                    "popup_close_failed",
                    extra={"event": "popup_close_failed", "page_url": page_url, "attempt": attempt},
                )
                break
            self._logger.info(
                "popup_closed",
                extra={"event": "popup_closed", "page_url": page_url, "attempt": attempt},
            )
            await human_pause(page, self._min_delay_ms, self._max_delay_ms)

        if close_failures > 0:
            raise PopupCloseError(f"Unable to close popup at {page_url}")
        return PopupHandlingResult(detected_count=detected, close_failures=close_failures)

    async def _has_any_popup(self, page: Any) -> bool:
        # Chỉ cần thấy dialog/modal/overlay là coi như có popup cần xử lý.
        locators = [
            page.get_by_role("dialog"),
            page.locator("[aria-modal='true']"),
            page.locator("[class*='modal']"),
            page.locator("[class*='overlay']"),
            page.locator("[id*='modal']"),
        ]
        for locator in locators:
            try:
                count = await locator.count()
                if count > 0 and await locator.first.is_visible():
                    return True
            except Exception:
                continue
        return False

    async def _close_once(self, page: Any) -> bool:
        # Thử nhiều nút đóng khác nhau vì site thường đặt label không đồng nhất.
        click_targets = [
            page.get_by_role("button", name=self._close_button_pattern),
            page.get_by_text(self._close_button_pattern),
            page.locator("[aria-label*='close' i], [title*='close' i], [class*='close' i]"),
            page.locator("button, [role='button']"),
        ]

        for locator in click_targets:
            try:
                count = await locator.count()
            except Exception:
                continue
            for idx in range(count):
                candidate = locator.nth(idx)
                try:
                    if not await candidate.is_visible():
                        continue
                    if locator == click_targets[-1]:
                        text = ((await candidate.inner_text()) or "").strip()
                        if not self._close_button_pattern.search(text):
                            continue
                    await human_pause(page, self._min_delay_ms, self._max_delay_ms)
                    await candidate.click(timeout=1500)
                    await page.wait_for_timeout(350)
                    if not await self._has_any_popup(page):
                        return True
                except Exception:
                    continue

        try:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(250)
            return not await self._has_any_popup(page)
        except Exception:
            return False
