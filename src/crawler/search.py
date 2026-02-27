from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

from src.crawler.anti_detection import (
    build_session_profile,
    chromium_launch_args,
    gradual_scroll,
    human_pause,
)
from src.crawler.guard import CrawlBlockedError, detect_block_signal
from src.crawler.popup import PopupHandler
from src.crawler.selectors import SelectorResolver


MA_TBMT_PATTERNS = [
    re.compile(r"\bTBMT[-\s:]*([A-Za-z0-9/_\-]+)\b", re.IGNORECASE),
    re.compile(r"\b(\d{8,})\b"),
]


def extract_ma_tbmt(text: str) -> str | None:
    for pattern in MA_TBMT_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    return None


@dataclass(frozen=True)
class SearchResult:
    ma_tbmt: str
    title: str
    detail_url: str


class TbmtSearchCrawler:
    def __init__(
        self,
        base_url: str,
        timeout_ms: int,
        headless: bool,
        max_results: int,
        locale: str,
        timezone_id: str,
        min_action_delay_ms: int,
        max_action_delay_ms: int,
        logger,
    ) -> None:
        self._base_url = base_url
        self._timeout_ms = timeout_ms
        self._headless = headless
        self._max_results = max_results
        self._locale = locale
        self._timezone_id = timezone_id
        self._min_action_delay_ms = min_action_delay_ms
        self._max_action_delay_ms = max_action_delay_ms
        self._logger = logger
        self._selector_resolver = SelectorResolver(logger=logger)
        self._popup_handler = PopupHandler(
            logger=logger,
            min_delay_ms=min_action_delay_ms,
            max_delay_ms=max_action_delay_ms,
        )
        self.last_popup_detected_events = 0
        self.last_popup_close_failures = 0

    async def search(self, keyword: str) -> list[SearchResult]:
        from playwright.async_api import async_playwright

        self.last_popup_detected_events = 0
        self.last_popup_close_failures = 0
        async with async_playwright() as playwright:
            profile = build_session_profile(locale=self._locale, timezone_id=self._timezone_id)
            browser = await playwright.chromium.launch(
                headless=self._headless,
                args=chromium_launch_args(),
            )
            context = await browser.new_context(
                user_agent=profile.user_agent,
                viewport=profile.viewport,
                locale=profile.locale,
                timezone_id=profile.timezone_id,
            )
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page = await context.new_page()
            try:
                page.set_default_timeout(self._timeout_ms)
                await page.goto(self._base_url, wait_until="domcontentloaded")
                if await detect_block_signal(page):
                    self._logger.warning(
                        "crawl_blocked_detected",
                        extra={"event": "crawl_blocked_detected", "stage": "search_home", "url": self._base_url},
                    )
                    raise CrawlBlockedError(f"Blocked at search page: {self._base_url}")

                popup_result = await self._popup_handler.close_popups(page, page_url=self._base_url)
                self.last_popup_detected_events += popup_result.detected_count
                self.last_popup_close_failures += popup_result.close_failures

                await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)
                search_input = await self._resolve_search_input(page)
                await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)
                await search_input.fill(keyword)
                await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)
                await search_input.press("Enter")
                await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)
                await page.wait_for_load_state("networkidle")
                await gradual_scroll(page, self._min_action_delay_ms, self._max_action_delay_ms)
                if await detect_block_signal(page):
                    self._logger.warning(
                        "crawl_blocked_detected",
                        extra={"event": "crawl_blocked_detected", "stage": "search_result", "url": page.url},
                    )
                    raise CrawlBlockedError(f"Blocked at search result page: {page.url}")
                return await self._collect_results(page)
            finally:
                await context.close()
                await browser.close()

    async def _resolve_search_input(self, page: Any):
        strategies = [
            ("get_by_role_searchbox", lambda p: p.get_by_role("searchbox")),
            (
                "get_by_placeholder_tim_kiem",
                lambda p: p.get_by_placeholder(re.compile(r"tìm kiếm|tim kiem|search", re.IGNORECASE)),
            ),
            (
                "get_by_label_tim_kiem",
                lambda p: p.get_by_label(re.compile(r"tìm kiếm|tim kiem|search", re.IGNORECASE)),
            ),
            ("text_based", lambda p: p.get_by_text(re.compile(r"tìm kiếm|tim kiem|search", re.IGNORECASE))),
            (
                "structural_fallback",
                lambda p: p.locator(
                    "input[type='search'], input[name*='search' i], input[placeholder*='tim' i], "
                    "input[placeholder*='search' i], textarea, [contenteditable='true'], input:not([type='hidden'])"
                ),
            ),
        ]
        resolved = await self._selector_resolver.resolve(
            page=page,
            strategies=strategies,
            validator=self._is_fillable_locator,
        )
        self._logger.info(
            "selector_success",
            extra={"event": "selector_success", "selector_strategy": resolved.strategy_name},
        )
        return resolved.locator

    @staticmethod
    async def _is_fillable_locator(locator: Any) -> bool:
        try:
            if not await locator.is_visible():
                return False
        except Exception:
            return False

        try:
            return bool(
                await locator.evaluate(
                    """
                    (el) => {
                      const tag = (el.tagName || "").toLowerCase();
                      const role = (el.getAttribute("role") || "").toLowerCase();
                      const type = (el.getAttribute("type") || "").toLowerCase();
                      const ariaReadonly = (el.getAttribute("aria-readonly") || "false").toLowerCase() === "true";
                      const disabled = !!el.disabled || el.hasAttribute("disabled");
                      if (disabled || ariaReadonly) return false;
                      if (tag === "input") return type !== "hidden";
                      if (tag === "textarea" || tag === "select") return true;
                      if (el.isContentEditable) return true;
                      return ["textbox", "searchbox", "combobox", "spinbutton"].includes(role);
                    }
                    """
                )
            )
        except Exception:
            return False

    async def _collect_results(self, page: Any) -> list[SearchResult]:
        anchors = page.locator("a[href]")
        count = await anchors.count()
        items: list[SearchResult] = []
        seen_keys: set[str] = set()

        for index in range(min(count, self._max_results * 15)):
            anchor = anchors.nth(index)
            text = (await anchor.inner_text() or "").strip()
            href = await anchor.get_attribute("href")
            if not href:
                continue
            absolute_url = urljoin(self._base_url, href)
            if not self._is_likely_detail_url(absolute_url):
                continue

            ma_tbmt = extract_ma_tbmt(text)
            if not ma_tbmt:
                parent_text = await self._safe_parent_text(anchor)
                ma_tbmt = extract_ma_tbmt(parent_text)
            if not ma_tbmt:
                continue

            title = text or f"TBMT {ma_tbmt}"
            dedupe_key = f"{ma_tbmt}|{absolute_url}"
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)
            items.append(SearchResult(ma_tbmt=ma_tbmt, title=title, detail_url=absolute_url))
            if len(items) >= self._max_results:
                break

        self._logger.info(
            "search_result_collected",
            extra={"event": "search_result_collected", "total_found": len(items)},
        )
        return items

    async def _safe_parent_text(self, anchor: Any) -> str:
        try:
            parent = anchor.locator("xpath=ancestor-or-self::*[self::tr or self::li or self::div][1]")
            return (await parent.inner_text() or "").strip()
        except Exception:  # pragma: no cover - depends on runtime DOM
            return ""

    @staticmethod
    def _is_likely_detail_url(url: str) -> bool:
        lowered = url.lower()
        return any(token in lowered for token in ("tbmt", "thong-tin", "chi-tiet", "detail", "notice"))
