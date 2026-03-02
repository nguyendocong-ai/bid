from __future__ import annotations

import asyncio
import re
import threading
import urllib.parse


SUPPLIER_HOMEPAGES: dict[str, str] = {
    "Axis": "https://www.axis.com/",
    "Hikvision": "https://www.hikvision.com/",
    "Dahua": "https://www.dahuatech.com/",
    "Bosch": "https://www.boschsecurity.com/",
    "Hanwha Vision": "https://hanwhavision.com/",
    "Cisco": "https://www.cisco.com/",
    "HPE Aruba": "https://www.arubanetworks.com/",
    "Juniper": "https://www.juniper.net/",
    "MikroTik": "https://mikrotik.com/",
    "Ruijie": "https://www.ruijienetworks.com/",
    "Dell": "https://www.dell.com/",
    "HPE": "https://www.hpe.com/",
    "Lenovo": "https://www.lenovo.com/",
    "Supermicro": "https://www.supermicro.com/",
    "Fujitsu": "https://www.fujitsu.com/",
    "LG": "https://www.lg.com/",
    "Samsung": "https://www.samsung.com/",
    "Sony": "https://www.sony.com/",
    "Panasonic": "https://www.panasonic.com/",
    "Seagate": "https://www.seagate.com/",
    "Western Digital": "https://www.westerndigital.com/",
    "Toshiba": "https://www.toshiba.com/",
    "Synology": "https://www.synology.com/",
    "QNAP": "https://www.qnap.com/",
    "CommScope": "https://www.commscope.com/",
    "Corning": "https://www.corning.com/",
    "Belden": "https://www.belden.com/",
    "Panduit": "https://www.panduit.com/",
    "Legrand": "https://www.legrand.com/",
    "APC": "https://www.apc.com/",
    "Rittal": "https://www.rittal.com/",
    "Schneider Electric": "https://www.se.com/",
    "Dintek": "https://www.dintek.com/",
    "Kramer": "https://www.kramerav.com/",
    "ATEN": "https://www.aten.com/",
    "Crestron": "https://www.crestron.com/",
    "WyreStorm": "https://www.wyrestorm.com/",
    "Aurora Multimedia": "https://www.auroramm.com/",
}

SEARCH_INPUT_SELECTORS = (
    "input[type='search']",
    "input[name*='search' i]",
    "input[name='q' i]",
    "input[id*='search' i]",
    "input[placeholder*='search' i]",
    "input[placeholder*='keyword' i]",
    "input[aria-label*='search' i]",
)
SEARCH_BUTTON_SELECTORS = (
    "button[type='submit']",
    "button[aria-label*='search' i]",
    "button[class*='search' i]",
    "button:has-text('Search')",
)
DOWNLOAD_TRIGGER_SELECTORS = (
    "button:has-text('Datasheet')",
    "button:has-text('Data Sheet')",
    "button:has-text('Specification')",
    "button:has-text('Download')",
    "a:has-text('Datasheet')",
    "a:has-text('Data Sheet')",
    "a:has-text('Specification')",
    "a:has-text('Download')",
)

DOCUMENT_HINT_PATTERN = re.compile(r"(datasheet|data[-\s]?sheet|specification|\.pdf)", re.IGNORECASE)
PRODUCT_HINT_PATTERN = re.compile(r"(product|products|model|series|camera|switch|server|monitor|storage)", re.IGNORECASE)
SKIP_LINK_PATTERN = re.compile(r"^(javascript:|mailto:|tel:|#)", re.IGNORECASE)


class SupplierDatasheetCrawler:
    def __init__(
        self,
        *,
        timeout_ms: int = 15000,
        headless: bool = True,
        max_result_links: int = 8,
        logger=None,
    ) -> None:
        self._timeout_ms = max(5000, int(timeout_ms))
        self._headless = bool(headless)
        self._max_result_links = max(1, int(max_result_links))
        self._logger = logger

    def search_datasheet(
        self,
        *,
        product_type: str,
        supplier_hints: tuple[str, ...] | list[str],
    ) -> str | None:
        query = " ".join((product_type or "").split()).strip()
        if not query:
            return None

        for supplier in tuple(supplier_hints or ()):
            homepage = SUPPLIER_HOMEPAGES.get(supplier)
            if not homepage:
                continue
            datasheet_url = self._search_datasheet_for_supplier(
                supplier=supplier,
                homepage=homepage,
                query=query,
            )
            if datasheet_url:
                return datasheet_url
        return None

    def _search_datasheet_for_supplier(
        self,
        *,
        supplier: str,
        homepage: str,
        query: str,
    ) -> str | None:
        if self._is_running_in_event_loop():
            # Playwright Sync API cannot run directly inside an active asyncio loop.
            return self._run_in_thread(
                self._search_datasheet_on_supplier_site,
                supplier=supplier,
                homepage=homepage,
                query=query,
            )
        return self._search_datasheet_on_supplier_site(
            supplier=supplier,
            homepage=homepage,
            query=query,
        )

    def _search_datasheet_on_supplier_site(
        self,
        *,
        supplier: str,
        homepage: str,
        query: str,
    ) -> str | None:
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover - depends on optional runtime setup
            self._log_info(
                "supplier_site_search_unavailable",
                supplier=supplier,
                homepage=homepage,
                error=str(exc),
            )
            return None

        supplier_domain = self._extract_domain(homepage)
        if not supplier_domain:
            return None

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=self._headless,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                context = browser.new_context(ignore_https_errors=True)
                page = context.new_page()
                try:
                    page.set_default_timeout(self._timeout_ms)
                    page.goto(homepage, wait_until="domcontentloaded")
                    self._dismiss_popups(page)

                    search_submitted = self._submit_search(page, query=query)
                    if not search_submitted:
                        self._log_info(
                            "supplier_site_search_input_not_found",
                            supplier=supplier,
                            homepage=homepage,
                            query=query,
                        )

                    result_urls = self._collect_result_urls(page, base_url=homepage, supplier_domain=supplier_domain)
                    for result_url in result_urls:
                        datasheet_url = self._extract_datasheet_from_product_page(
                            context=context,
                            product_url=result_url,
                            supplier_domain=supplier_domain,
                        )
                        if datasheet_url:
                            self._log_info(
                                "supplier_site_datasheet_found",
                                supplier=supplier,
                                homepage=homepage,
                                query=query,
                                datasheet_url=datasheet_url,
                            )
                            return datasheet_url
                except PlaywrightTimeoutError:
                    self._log_info(
                        "supplier_site_search_timeout",
                        supplier=supplier,
                        homepage=homepage,
                        query=query,
                    )
                    return None
                finally:
                    context.close()
                    browser.close()
        except Exception as exc:
            self._log_info(
                "supplier_site_search_failed",
                supplier=supplier,
                homepage=homepage,
                query=query,
                error=str(exc),
            )
            return None
        return None

    @staticmethod
    def _is_running_in_event_loop() -> bool:
        try:
            asyncio.get_running_loop()
            return True
        except RuntimeError:
            return False

    def _run_in_thread(self, callback, /, **kwargs) -> str | None:
        holder: dict[str, str | None] = {"result": None}
        errors: list[Exception] = []

        def _worker() -> None:
            try:
                holder["result"] = callback(**kwargs)
            except Exception as exc:  # pragma: no cover - defensive branch
                errors.append(exc)

        timeout_seconds = max(20.0, (self._timeout_ms / 1000.0) * 3.0)
        thread = threading.Thread(target=_worker, daemon=True, name="supplier-site-search")
        thread.start()
        thread.join(timeout=timeout_seconds)
        if thread.is_alive():
            self._log_info(
                "supplier_site_search_thread_timeout",
                timeout_seconds=round(timeout_seconds, 3),
            )
            return None
        if errors:
            raise errors[0]
        return holder.get("result")

    def _submit_search(self, page, *, query: str) -> bool:
        for selector in SEARCH_INPUT_SELECTORS:
            locator = page.locator(selector)
            count = min(locator.count(), 3)
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if not candidate.is_visible():
                        continue
                    candidate.click()
                    candidate.fill("")
                    candidate.fill(query)
                    try:
                        candidate.press("Enter")
                    except Exception:
                        self._click_search_button(page)
                    self._wait_after_action(page)
                    return True
                except Exception:
                    continue
        return False

    def _click_search_button(self, page) -> bool:
        for selector in SEARCH_BUTTON_SELECTORS:
            locator = page.locator(selector)
            if locator.count() <= 0:
                continue
            try:
                locator.first.click()
                self._wait_after_action(page)
                return True
            except Exception:
                continue
        return False

    def _collect_result_urls(self, page, *, base_url: str, supplier_domain: str) -> list[str]:
        links = page.locator("a[href]")
        total = min(links.count(), 250)
        product_candidates: list[str] = []
        document_candidates: list[str] = []
        seen: set[str] = set()
        for index in range(total):
            link = links.nth(index)
            raw_href = ""
            text = ""
            try:
                raw_href = link.get_attribute("href") or ""
                text = (link.inner_text() or "").strip()
            except Exception:
                continue
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_href)
            if not normalized or normalized in seen:
                continue
            if not self._url_matches_domain(normalized, supplier_domain):
                continue
            seen.add(normalized)
            hint = f"{text} {normalized}".strip()
            if DOCUMENT_HINT_PATTERN.search(hint):
                document_candidates.append(normalized)
            elif PRODUCT_HINT_PATTERN.search(hint):
                product_candidates.append(normalized)

        ordered = document_candidates + product_candidates
        return ordered[: self._max_result_links]

    def _extract_datasheet_from_product_page(self, *, context, product_url: str, supplier_domain: str) -> str | None:
        if self._is_probable_datasheet_url(product_url) and self._url_matches_domain(product_url, supplier_domain):
            return product_url

        page = context.new_page()
        try:
            page.set_default_timeout(self._timeout_ms)
            page.goto(product_url, wait_until="domcontentloaded")
            self._dismiss_popups(page)

            direct = self._extract_datasheet_links_on_page(page, base_url=product_url, supplier_domain=supplier_domain)
            if direct:
                return direct[0]

            # Some supplier pages reveal datasheet links after clicking download/spec buttons.
            self._trigger_download_sections(page)
            self._wait_after_action(page)
            revealed = self._extract_datasheet_links_on_page(page, base_url=product_url, supplier_domain=supplier_domain)
            if revealed:
                return revealed[0]
            return None
        except Exception:
            return None
        finally:
            page.close()

    def _extract_datasheet_links_on_page(self, page, *, base_url: str, supplier_domain: str) -> list[str]:
        links = page.locator("a[href]")
        total = min(links.count(), 300)
        output: list[str] = []
        seen: set[str] = set()
        for index in range(total):
            anchor = links.nth(index)
            try:
                raw_href = anchor.get_attribute("href") or ""
                text = (anchor.inner_text() or "").strip()
            except Exception:
                continue
            normalized = self._normalize_url(base_url=base_url, raw_url=raw_href)
            if not normalized or normalized in seen:
                continue
            if not self._url_matches_domain(normalized, supplier_domain):
                continue
            if not DOCUMENT_HINT_PATTERN.search(f"{text} {normalized}"):
                continue
            seen.add(normalized)
            output.append(normalized)
            if len(output) >= self._max_result_links:
                break
        return output

    def _trigger_download_sections(self, page) -> None:
        for selector in DOWNLOAD_TRIGGER_SELECTORS:
            locator = page.locator(selector)
            count = min(locator.count(), 3)
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if candidate.is_visible():
                        candidate.click()
                except Exception:
                    continue

    @staticmethod
    def _normalize_url(*, base_url: str, raw_url: str) -> str | None:
        candidate = (raw_url or "").strip()
        if not candidate:
            return None
        if SKIP_LINK_PATTERN.search(candidate):
            return None
        absolute = urllib.parse.urljoin(base_url, candidate)
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        return absolute

    @staticmethod
    def _extract_domain(url: str | None) -> str:
        parsed = urllib.parse.urlparse((url or "").strip())
        domain = (parsed.netloc or "").lower().strip()
        if domain.startswith("www."):
            return domain[4:]
        return domain

    @staticmethod
    def _url_matches_domain(url: str, domain: str) -> bool:
        candidate_domain = SupplierDatasheetCrawler._extract_domain(url)
        if not candidate_domain:
            return False
        return candidate_domain == domain or candidate_domain.endswith(f".{domain}")

    @staticmethod
    def _is_probable_datasheet_url(url: str) -> bool:
        lowered = (url or "").lower()
        return ".pdf" in lowered or "datasheet" in lowered or "specification" in lowered

    @staticmethod
    def _wait_after_action(page) -> None:
        wait_for_timeout = getattr(page, "wait_for_timeout", None)
        if callable(wait_for_timeout):
            wait_for_timeout(900)

    def _dismiss_popups(self, page) -> None:
        selectors = (
            "button:has-text('Accept')",
            "button:has-text('I Agree')",
            "button:has-text('OK')",
            "button:has-text('Close')",
            "button[aria-label*='close' i]",
            ".close",
            ".modal-close",
            ".cookie-accept",
        )
        for selector in selectors:
            locator = page.locator(selector)
            if locator.count() <= 0:
                continue
            try:
                locator.first.click(timeout=700)
            except Exception:
                continue

    def _log_info(self, event: str, **extra_fields) -> None:
        if self._logger is None:
            return
        try:
            self._logger.info(event, extra={"event": event, **extra_fields})
        except Exception:
            pass
