"""Crawler tìm TBMT từ trang danh sách trước khi đi sang trang chi tiết."""

from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from src.crawler.anti_detection import (
    build_session_profile,
    chromium_launch_args,
    gradual_scroll,
    human_pause,
)
from src.crawler.guard import CrawlBlockedError, detect_block_signal
from src.crawler.popup import PopupHandler
from src.crawler.selectors import SelectorResolver


# Các pattern phổ biến để bóc mã TBMT từ text hoặc URL.
MA_TBMT_PATTERNS = [
    re.compile(r"\bTBMT[-\s:]*([A-Za-z0-9/_\-]+)\b", re.IGNORECASE),
    re.compile(r"\b(IB\d{8,})\b", re.IGNORECASE),
    re.compile(r"\b(\d{8,})\b"),
]


def extract_ma_tbmt(text: str) -> str | None:
    # Dùng chung ở nhiều chỗ: từ text tiêu đề, parent text hoặc URL.
    for pattern in MA_TBMT_PATTERNS:
        match = pattern.search(text)
        if match:
            if match.lastindex:
                return match.group(1).strip()
            return match.group(0).strip()
    return None


@dataclass(frozen=True)
class SearchResult:
    ma_tbmt: str
    title: str
    detail_url: str


class TbmtSearchCrawler:
    """Chạy search keyword, gom danh sách TBMT rồi trả về detail URL."""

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
        self.last_reported_total_found: int | None = None

    async def search(self, keyword: str) -> list[SearchResult]:
        # Đây là luồng chính: mở trang search, nhập keyword, rồi gom kết quả.
        from playwright.async_api import async_playwright

        self.last_popup_detected_events = 0
        self.last_popup_close_failures = 0
        self.last_reported_total_found = None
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
                self.last_reported_total_found = await self._extract_reported_total(page)
                if self.last_reported_total_found is not None:
                    self._logger.info(
                        "search_result_reported_total",
                        extra={
                            "event": "search_result_reported_total",
                            "reported_total": self.last_reported_total_found,
                        },
                    )
                return await self._collect_results(page)
            finally:
                await context.close()
                await browser.close()

    async def _resolve_search_input(self, page: Any):
        # Thử nhiều selector strategy vì mỗi site render ô search khác nhau.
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
        # Chỉ chọn locator thật sự nhập được, tránh dính vào nhãn/placeholder.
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
        # Từ DOM search result, lọc link detail hợp lệ và dedupe theo TBMT + URL.
        anchors = page.locator("a[href]")
        count = await anchors.count()
        items: list[SearchResult] = []
        seen_keys: set[str] = set()

        for index in range(min(count, self._max_results * 15)):
            anchor = anchors.nth(index)
            text = (await anchor.inner_text() or "").strip()
            href = await anchor.get_attribute("href")
            href = (href or "").strip()
            raw_url = self._normalize_link_value(href)
            if not raw_url:
                raw_url = self._extract_url_from_onclick(await anchor.get_attribute("onclick"))
            if not raw_url:
                continue
            absolute_url = urljoin(self._base_url, raw_url)
            if not self._is_likely_detail_url(absolute_url):
                continue

            ma_tbmt = extract_ma_tbmt(text)
            if not ma_tbmt:
                parent_text = await self._safe_parent_text(anchor)
                ma_tbmt = extract_ma_tbmt(parent_text)
            if not ma_tbmt:
                ma_tbmt = self._derive_ma_tbmt_from_url(absolute_url)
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

        if not items:
            fallback_items = await self._collect_results_from_page_content(page, seen_keys)
            items.extend(fallback_items)

        self._logger.info(
            "search_result_collected",
            extra={"event": "search_result_collected", "total_found": len(items)},
        )
        return items

    async def _collect_results_from_page_content(self, page: Any, seen_keys: set[str]) -> list[SearchResult]:
        # Fallback khi DOM không đủ rõ thì quét page HTML thô để tìm URL detail.
        try:
            content = await page.content()
        except Exception:
            return []

        if not content:
            return []

        items: list[SearchResult] = []
        url_pattern = re.compile(r"""['"](?P<url>(?:https?://|/)[^'"]*contractor-selection[^'"]*)['"]""", re.IGNORECASE)
        for match in url_pattern.finditer(content):
            raw_url = self._normalize_link_value(match.group("url"))
            if not raw_url:
                continue
            absolute_url = urljoin(self._base_url, raw_url)
            if not self._is_likely_detail_url(absolute_url):
                continue

            ma_tbmt = self._derive_ma_tbmt_from_url(absolute_url)
            if not ma_tbmt:
                continue

            title = f"TBMT {ma_tbmt}"
            dedupe_key = f"{ma_tbmt}|{absolute_url}"
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)
            items.append(SearchResult(ma_tbmt=ma_tbmt, title=title, detail_url=absolute_url))
            if len(items) >= self._max_results:
                break

        if items:
            self._logger.info(
                "search_result_collected_fallback_content",
                extra={"event": "search_result_collected_fallback_content", "count": len(items)},
            )
        return items

    async def _safe_parent_text(self, anchor: Any) -> str:
        # Lấy text của container gần nhất để recover mã TBMT khi anchor text quá ngắn.
        try:
            parent = anchor.locator("xpath=ancestor-or-self::*[self::tr or self::li or self::div][1]")
            return (await parent.inner_text() or "").strip()
        except Exception:  # pragma: no cover - depends on runtime DOM
            return ""

    async def _extract_reported_total(self, page: Any) -> int | None:
        # Một số trang có text "tìm thấy N kết quả" để đối chiếu total.
        try:
            body_text = await page.inner_text("body")
        except Exception:
            return None
        return self._parse_reported_total_from_text(body_text)

    @staticmethod
    def _parse_reported_total_from_text(text: str) -> int | None:
        # Hỗ trợ cả text có dấu và không dấu.
        if not text:
            return None
        patterns = (
            re.compile(r"tìm\s*thấy\s*([\d\.,\s]+)\s*kết\s*quả", re.IGNORECASE),
            re.compile(r"tim\s*thay\s*([\d\.,\s]+)\s*ket\s*qua", re.IGNORECASE),
            re.compile(r"([\d\.,\s]+)\s*kết\s*quả", re.IGNORECASE),
            re.compile(r"([\d\.,\s]+)\s*ket\s*qua", re.IGNORECASE),
        )
        for pattern in patterns:
            match = pattern.search(text)
            if not match:
                continue
            digits = re.sub(r"\D", "", match.group(1) or "")
            if not digits:
                continue
            try:
                return int(digits)
            except ValueError:
                continue
        return None

    @staticmethod
    def _normalize_link_value(value: str | None) -> str | None:
        # Bỏ link giả và chuẩn hóa ký tự entity cơ bản.
        if not value:
            return None
        normalized = (value or "").strip()
        normalized = re.sub(r"&amp;", "&", normalized, flags=re.IGNORECASE)
        normalized = normalized.replace("&#38;", "&")
        lowered = normalized.lower()
        if not lowered or lowered.startswith("javascript:") or lowered.startswith("#"):
            return None
        return normalized

    @staticmethod
    def _extract_url_from_onclick(onclick: str | None) -> str | None:
        # Nhiều site nhét URL vào window.open/location.href thay vì href.
        if not onclick:
            return None
        patterns = (
            re.compile(r"""window\.open\(\s*['"]([^'"]+)['"]""", re.IGNORECASE),
            re.compile(r"""location(?:\.href)?\s*=\s*['"]([^'"]+)['"]""", re.IGNORECASE),
            re.compile(r"""['"]((?:https?://|/)[^'"]+)['"]""", re.IGNORECASE),
        )
        for pattern in patterns:
            match = pattern.search(onclick)
            if not match:
                continue
            candidate = (match.group(1) or "").strip()
            normalized = TbmtSearchCrawler._normalize_link_value(candidate)
            if normalized:
                return normalized
        return None

    @staticmethod
    def _derive_ma_tbmt_from_url(url: str) -> str | None:
        # Nếu text không có mã TBMT thì suy từ query string hoặc đường dẫn.
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        key_priority = ("notifyNo", "pno", "ma_tbmt", "maTbmt", "tbmt", "bidNo", "noticeNo", "id")
        for key in key_priority:
            values = query.get(key)
            if not values:
                continue
            value = (values[0] or "").strip()
            if not value or value.lower() == "undefined":
                continue
            ib_match = re.search(r"\b(IB\d{8,})\b", value, re.IGNORECASE)
            if ib_match:
                return ib_match.group(1).strip()
            if key != "id":
                return value
            if re.fullmatch(r"\d{8,}", value):
                return value

        ib_match = re.search(r"\b(IB\d{8,})\b", url, re.IGNORECASE)
        if ib_match:
            return ib_match.group(1).strip()

        numeric_match = re.search(r"\b(\d{8,})\b", url)
        if numeric_match:
            return numeric_match.group(1).strip()
        return None

    @staticmethod
    def _is_likely_detail_url(url: str) -> bool:
        # Chỉ giữ URL trông giống trang chi tiết thật, không giữ link điều hướng khác.
        parsed = urlparse(url)
        path = (parsed.path or "").lower()
        if "web/guest/contractor-selection" not in path:
            return False
        query = parse_qs(parsed.query)
        render_keys = (
            "render",
            "_egpportalcontractorselectionv2_WAR_egpportalcontractorselectionv2_render",
            "_egpportalcontractorselection_WAR_egpportalcontractorselection_render",
        )
        render_values = " ".join(
            (query.get(key, [""])[0] or "").lower().strip()
            for key in render_keys
            if query.get(key)
        )
        if "detail" in render_values:
            return True
        if "view" in render_values and any(key in query for key in ("id", "notifyNo", "notifyId", "stepCode")):
            return True
        if any(key in query for key in ("notifyNo", "notifyId", "stepCode")):
            return True
        if re.search(r"\bIB\d{8,}\b", url, re.IGNORECASE):
            return True
        return False
