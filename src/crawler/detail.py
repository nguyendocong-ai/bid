"""Crawler trang chi tiết TBMT để lấy mã TBMT và link tài liệu kỹ thuật."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

from src.crawler.anti_detection import (
    build_session_profile,
    chromium_launch_args,
    gradual_scroll,
    human_pause,
)
from src.crawler.guard import CrawlBlockedError, detect_block_signal
from src.crawler.popup import PopupHandler
from src.crawler.search import extract_ma_tbmt


# Các đuôi file kỹ thuật phổ biến mà crawler cần chấp nhận.
SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".zip",
}
TENDER_TAB_PATTERN = re.compile(r"Hồ sơ mời thầu|ho so moi thau", re.IGNORECASE)
TECHNICAL_DOCUMENT_PATTERN = re.compile(
    r"Yêu cầu(?:\s+về)?\s+kỹ thuật|yeu cau(?:\s+ve)?\s+ky thuat|Chương\s*V|chuong\s*v",
    re.IGNORECASE,
)
URL_IN_SCRIPT_PATTERN = re.compile(r"https?://[^\s\"'<>]+|/[^\s\"'<>]+")


@dataclass(frozen=True)
class DetailInfo:
    ma_tbmt: str
    source_url: str
    technical_document_urls: list[str]
    popup_detected_events: int = 0
    popup_close_failures: int = 0


class TbmtDetailCrawler:
    """Đi vào trang chi tiết TBMT, lấy mã hồ sơ và tài liệu đính kèm."""

    def __init__(
        self,
        base_url: str,
        timeout_ms: int,
        headless: bool,
        locale: str,
        timezone_id: str,
        min_action_delay_ms: int,
        max_action_delay_ms: int,
        logger,
    ) -> None:
        self._base_url = base_url
        self._timeout_ms = timeout_ms
        self._headless = headless
        self._locale = locale
        self._timezone_id = timezone_id
        self._min_action_delay_ms = min_action_delay_ms
        self._max_action_delay_ms = max_action_delay_ms
        self._logger = logger
        self._popup_handler = PopupHandler(
            logger=logger,
            min_delay_ms=min_action_delay_ms,
            max_delay_ms=max_action_delay_ms,
        )

    async def fetch_detail(self, detail_url: str, expected_ma_tbmt: str | None) -> DetailInfo:
        # Đây là luồng chính: mở trang, né block/popup, trích TBMT, rồi gom link file.
        from playwright.async_api import async_playwright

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
                await page.goto(detail_url, wait_until="domcontentloaded")
                if await detect_block_signal(page):
                    self._logger.warning(
                        "crawl_blocked_detected",
                        extra={"event": "crawl_blocked_detected", "stage": "detail_open", "url": detail_url},
                    )
                    raise CrawlBlockedError(f"Blocked at detail page: {detail_url}")

                popup_result = await self._popup_handler.close_popups(page, page_url=detail_url)
                await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)
                await gradual_scroll(page, self._min_action_delay_ms, self._max_action_delay_ms)
                if await detect_block_signal(page):
                    self._logger.warning(
                        "crawl_blocked_detected",
                        extra={"event": "crawl_blocked_detected", "stage": "detail_after_popup", "url": detail_url},
                    )
                    raise CrawlBlockedError(f"Blocked after popup handling: {detail_url}")

                body_text = (await page.content()) or ""
                ma_tbmt = extract_ma_tbmt(body_text) or expected_ma_tbmt or ""
                if not ma_tbmt:
                    raise ValueError("TBMT code not found in detail page")
                if expected_ma_tbmt and ma_tbmt != expected_ma_tbmt:
                    self._logger.warning(
                        "tbmt_code_mismatch",
                        extra={
                            "event": "tbmt_code_mismatch",
                            "expected_ma_tbmt": expected_ma_tbmt,
                            "actual_ma_tbmt": ma_tbmt,
                            "detail_url": detail_url,
                        },
                    )

                links = await self._collect_document_links(page, detail_url)
                return DetailInfo(
                    ma_tbmt=ma_tbmt,
                    source_url=detail_url,
                    technical_document_urls=links,
                    popup_detected_events=popup_result.detected_count,
                    popup_close_failures=popup_result.close_failures,
                )
            finally:
                await context.close()
                await browser.close()

    async def _collect_document_links(self, page, detail_url: str) -> list[str]:
        # Chỉ lấy link trong tab hồ sơ mời thầu và ưu tiên link có dấu hiệu là tài liệu kỹ thuật.
        if not await self._open_tender_document_tab(page, detail_url):
            return []

        scope = await self._resolve_tender_tab_scope(page)
        candidates = scope.locator(
            "a[href], a, .file-download-all, .fileAttach, [class*='fileAttach'], [class*='download']"
        )
        count = await candidates.count()
        urls: list[str] = []
        seen: set[str] = set()

        for index in range(count):
            candidate = candidates.nth(index)
            hint_text = await self._extract_link_hint_text(candidate)
            if not TECHNICAL_DOCUMENT_PATTERN.search(hint_text):
                continue
            absolute_url = await self._resolve_candidate_document_url(page, candidate, detail_url)
            if not absolute_url:
                continue
            extension = self._find_extension(absolute_url)
            if extension not in SUPPORTED_EXTENSIONS and not self._is_probable_document_url(absolute_url):
                continue

            if absolute_url in seen:
                continue
            seen.add(absolute_url)
            urls.append(absolute_url)

        self._logger.info(
            "technical_file_links_collected",
            extra={"event": "technical_file_links_collected", "detail_url": detail_url, "count": len(urls)},
        )
        return urls

    async def _resolve_candidate_document_url(self, page, candidate, detail_url: str) -> str | None:
        # Ưu tiên thuộc tính link trực tiếp, rồi mới tới script attribute và click-capture.
        for attribute in (
            "href",
            "data-href",
            "data-url",
            "data-download-url",
            "download-url",
            "file-url",
            "src",
        ):
            raw_value = await self._safe_get_attribute(candidate, attribute)
            normalized = self._normalize_candidate_url(raw_value)
            if normalized:
                return normalized

        for attribute in ("onclick", "ng-click", "v-on:click"):
            raw_value = await self._safe_get_attribute(candidate, attribute)
            extracted = self._extract_url_from_script_attribute(raw_value)
            if extracted:
                return extracted

        try:
            anchor = candidate.locator("xpath=ancestor-or-self::a[1]").first
            if await anchor.count() > 0:
                href = await anchor.get_attribute("href")
                normalized = self._normalize_candidate_url(href)
                if normalized:
                    return normalized
                onclick = await anchor.get_attribute("onclick")
                extracted = self._extract_url_from_script_attribute(onclick)
                if extracted:
                    return extracted
        except Exception:
            pass

        return await self._capture_document_url_from_click(page, candidate, detail_url)

    async def _capture_document_url_from_click(self, page, candidate, detail_url: str) -> str | None:
        # Một số site chỉ lộ file sau khi click, nên phải bắt request/url phát sinh.
        if not hasattr(page, "on") or not hasattr(page, "remove_listener"):
            return None

        captured_urls: list[str] = []
        current_url = getattr(page, "url", "")

        def _on_request(request) -> None:
            request_url = getattr(request, "url", "")
            normalized = self._normalize_candidate_url(request_url)
            if not normalized:
                return
            if self._find_extension(normalized) in SUPPORTED_EXTENSIONS or self._is_probable_document_url(normalized):
                captured_urls.append(normalized)

        page.on("request", _on_request)
        try:
            try:
                await candidate.click(timeout=min(self._timeout_ms, 5000), force=True, no_wait_after=True)
            except TypeError:
                await candidate.click(timeout=min(self._timeout_ms, 5000), force=True)
            except Exception as exc:
                self._logger.warning(
                    "technical_file_click_capture_failed",
                    extra={
                        "event": "technical_file_click_capture_failed",
                        "detail_url": detail_url,
                        "error": str(exc),
                    },
                )
                return None

            wait_for_timeout = getattr(page, "wait_for_timeout", None)
            if callable(wait_for_timeout):
                await wait_for_timeout(900)
            else:
                await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)

            updated_url = getattr(page, "url", "")
            if updated_url and updated_url != current_url:
                normalized = self._normalize_candidate_url(updated_url)
                if normalized:
                    captured_urls.append(normalized)
                go_back = getattr(page, "go_back", None)
                if callable(go_back):
                    try:
                        await go_back(wait_until="domcontentloaded", timeout=min(self._timeout_ms, 5000))
                        await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)
                    except Exception:
                        pass
        finally:
            page.remove_listener("request", _on_request)

        seen: set[str] = set()
        for candidate_url in captured_urls:
            if candidate_url in seen:
                continue
            seen.add(candidate_url)
            if self._find_extension(candidate_url) in SUPPORTED_EXTENSIONS:
                return candidate_url
        for candidate_url in captured_urls:
            if self._is_probable_document_url(candidate_url):
                return candidate_url
        return None

    def _normalize_candidate_url(self, raw_value: str | None) -> str | None:
        # Chuẩn hóa URL tương đối thành absolute URL và loại pseudo URL.
        if not raw_value:
            return None
        cleaned = raw_value.strip()
        if not cleaned:
            return None
        lowered = cleaned.lower()
        if lowered.startswith(("javascript:", "blob:", "data:")) or cleaned == "#":
            return None
        return cleaned if lowered.startswith(("http://", "https://")) else urljoin(self._base_url, cleaned)

    def _extract_url_from_script_attribute(self, raw_value: str | None) -> str | None:
        # Bóc URL nếu trang nhúng đường dẫn vào onclick/ng-click.
        if not raw_value:
            return None
        for match in URL_IN_SCRIPT_PATTERN.finditer(raw_value):
            normalized = self._normalize_candidate_url(match.group(0))
            if not normalized:
                continue
            if self._find_extension(normalized) in SUPPORTED_EXTENSIONS or self._is_probable_document_url(normalized):
                return normalized
        return None

    @staticmethod
    async def _safe_get_attribute(node, attribute: str) -> str | None:
        try:
            return await node.get_attribute(attribute)
        except Exception:
            return None

    async def _open_tender_document_tab(self, page, detail_url: str) -> bool:
        # Thử nhiều strategy vì từng site render tab theo một kiểu khác nhau.
        locator_strategies = [
            ("role_tab", lambda p: p.get_by_role("tab", name=TENDER_TAB_PATTERN)),
            ("role_button", lambda p: p.get_by_role("button", name=TENDER_TAB_PATTERN)),
            ("role_link", lambda p: p.get_by_role("link", name=TENDER_TAB_PATTERN)),
            ("text", lambda p: p.get_by_text(TENDER_TAB_PATTERN)),
            ("css_text", lambda p: p.locator("text=/Hồ sơ mời thầu|Ho so moi thau/i")),
        ]
        for strategy_name, factory in locator_strategies:
            try:
                candidate = factory(page).first
            except Exception:
                continue

            try:
                if await candidate.count() == 0:
                    continue
                await candidate.click(timeout=min(self._timeout_ms, 5000))
                await human_pause(page, self._min_action_delay_ms, self._max_action_delay_ms)
                self._logger.info(
                    "detail_tab_opened",
                    extra={"event": "detail_tab_opened", "strategy": strategy_name, "detail_url": detail_url},
                )
                return True
            except Exception as exc:
                self._logger.warning(
                    "detail_tab_open_failed",
                    extra={
                        "event": "detail_tab_open_failed",
                        "strategy": strategy_name,
                        "detail_url": detail_url,
                        "error": str(exc),
                    },
                )
                continue

        self._logger.warning(
            "detail_tab_missing",
            extra={"event": "detail_tab_missing", "detail_url": detail_url, "tab_label": "Hồ sơ mời thầu"},
        )
        return False

    async def _resolve_tender_tab_scope(self, page):
        # Chỉ scan trong panel đang active để tránh nhặt nhầm link ở tab khác.
        try:
            selected_tab = page.locator("[role='tab'][aria-selected='true']").filter(has_text=TENDER_TAB_PATTERN).first
            if await selected_tab.count() > 0:
                controls_id = await selected_tab.get_attribute("aria-controls")
                if controls_id:
                    panel = page.locator(f"#{controls_id}")
                    if await panel.count() > 0:
                        return panel
        except Exception:
            pass

        try:
            panels = page.locator("[role='tabpanel']")
            panel_count = await panels.count()
        except Exception:
            return page

        for index in range(panel_count):
            panel = panels.nth(index)
            try:
                panel_text = await panel.inner_text()
            except Exception:
                continue
            if panel_text and TECHNICAL_DOCUMENT_PATTERN.search(panel_text):
                return panel
        return page

    async def _extract_link_hint_text(self, anchor) -> str:
        # Ghép text/title/aria/context để đoán link nào thực sự là tài liệu kỹ thuật.
        parts: list[str] = []
        try:
            text = (await anchor.inner_text() or "").strip()
            if text:
                parts.append(text)
        except Exception:
            pass

        for attribute in ("title", "aria-label"):
            try:
                value = (await anchor.get_attribute(attribute) or "").strip()
            except Exception:
                value = ""
            if value:
                parts.append(value)

        context_text = await self._extract_link_context_text(anchor)
        if context_text:
            parts.append(context_text)
        return " ".join(parts)

    async def _extract_link_context_text(self, anchor) -> str:
        # Lấy context của dòng chứa link khi anchor text quá ngắn.
        try:
            node = anchor.locator("xpath=ancestor-or-self::*[self::tr or self::li or self::div][1]")
            return (await node.inner_text() or "").strip()
        except Exception:  # pragma: no cover - depends on runtime DOM
            return ""

    @staticmethod
    def _is_probable_document_url(url: str) -> bool:
        # Không có đuôi file vẫn giữ nếu URL có tín hiệu download/file rõ ràng.
        lowered = url.lower()
        return any(
            token in lowered
            for token in (
                "download",
                "file",
                "attachment",
                "tai-lieu",
                "tailieu",
                "dinh-kem",
                "dinhkem",
            )
        )

    @staticmethod
    def _find_extension(url: str) -> str:
        # Chỉ cần đuôi file quen thuộc là có thể coi đây là tài liệu đính kèm.
        lowered = url.lower()
        for extension in SUPPORTED_EXTENSIONS:
            if lowered.endswith(extension):
                return extension
        return ""
