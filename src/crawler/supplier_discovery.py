"""Định nghĩa các chiến lược khám phá nguồn datasheet theo từng nhà cung cấp."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.crawler.supplier_datasheet import SupplierDatasheetCrawler


# Chiến lược mặc định là gieo hạt trực tiếp từ URL PDF/doc đã biết.
DIRECT_PDF_DISCOVERY_STRATEGY_NAME = "direct_pdf_seed"


@dataclass
class SupplierDiscoveryRequest:
    # Request này gom toàn bộ ngữ cảnh cần cho một lượt khám phá nguồn.
    product_type: str
    supplier: str
    homepage: str
    query: str
    excluded_urls: set[str]
    max_results: int
    allowed_document_domains: tuple[str, ...]


@dataclass
class SupplierDiscoveryResult:
    # Kết quả khám phá có thể chứa candidate URL, URL sản phẩm và URL hỗ trợ.
    strategy_name: str
    candidate_urls: list[str] = field(default_factory=list)
    product_urls: list[str] = field(default_factory=list)
    support_urls: list[str] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)


class SupplierDiscoveryStrategy:
    name = "base"

    def discover(
        self,
        *,
        crawler: "SupplierDatasheetCrawler",
        request: SupplierDiscoveryRequest,
    ) -> SupplierDiscoveryResult:
        raise NotImplementedError


class DirectPdfSeedStrategy(SupplierDiscoveryStrategy):
    name = DIRECT_PDF_DISCOVERY_STRATEGY_NAME

    def discover(
        self,
        *,
        crawler: "SupplierDatasheetCrawler",
        request: SupplierDiscoveryRequest,
    ) -> SupplierDiscoveryResult:
        # Chiến lược cơ bản: lấy domain của homepage rồi gieo hạt datasheet trực tiếp.
        supplier_domain = crawler._extract_domain(request.homepage)
        if not supplier_domain:
            return SupplierDiscoveryResult(strategy_name=self.name)
        candidate_urls = crawler._seed_datasheet_urls(
            product_type=request.product_type,
            supplier=request.supplier,
            homepage=request.homepage,
            supplier_domain=supplier_domain,
            allowed_document_domains=request.allowed_document_domains,
            query=request.query,
        )
        candidate_urls = crawler._select_output_urls(
            urls=candidate_urls,
            excluded_urls=request.excluded_urls,
            max_results=request.max_results,
        )
        return SupplierDiscoveryResult(
            strategy_name=self.name,
            candidate_urls=candidate_urls,
            metadata={"seeded_count": len(candidate_urls)},
        )


class SamsungMonitorCategorySupportDocsStrategy(SupplierDiscoveryStrategy):
    name = "samsung_monitor_category_support_docs"

    def discover(
        self,
        *,
        crawler: "SupplierDatasheetCrawler",
        request: SupplierDiscoveryRequest,
    ) -> SupplierDiscoveryResult:
        # Samsung monitor thường có luồng category/support docs riêng.
        return crawler._discover_samsung_monitor_category_support_docs(
            homepage=request.homepage,
            query=request.query,
            excluded_urls=request.excluded_urls,
            max_results=request.max_results,
            allowed_document_domains=request.allowed_document_domains,
        )


class SamsungMonitorDownloadCenterStrategy(SupplierDiscoveryStrategy):
    name = "samsung_monitor_download_center_api"

    def discover(
        self,
        *,
        crawler: "SupplierDatasheetCrawler",
        request: SupplierDiscoveryRequest,
    ) -> SupplierDiscoveryResult:
        # Một số tài liệu Samsung nằm trong download center/API riêng.
        candidate_urls = crawler._discover_samsung_monitor_download_center_docs(
            homepage=request.homepage,
            query=request.query,
            excluded_urls=request.excluded_urls,
            max_results=request.max_results,
        )
        return SupplierDiscoveryResult(
            strategy_name=self.name,
            candidate_urls=candidate_urls,
            metadata={"candidate_count": len(candidate_urls)},
        )


class SonyMonitorCategoryPdfStrategy(SupplierDiscoveryStrategy):
    name = "sony_monitor_category_pdf_docs"

    def discover(
        self,
        *,
        crawler: "SupplierDatasheetCrawler",
        request: SupplierDiscoveryRequest,
    ) -> SupplierDiscoveryResult:
        # Sony monitor thường lộ PDF trực tiếp từ trang category.
        return crawler._discover_sony_monitor_category_pdf_docs(
            homepage=request.homepage,
            query=request.query,
            excluded_urls=request.excluded_urls,
            max_results=request.max_results,
        )


class DahuaProductSitemapDatasheetStrategy(SupplierDiscoveryStrategy):
    name = "dahua_product_sitemap_datasheets"

    def discover(
        self,
        *,
        crawler: "SupplierDatasheetCrawler",
        request: SupplierDiscoveryRequest,
    ) -> SupplierDiscoveryResult:
        # Dahua exposes product detail pages in its public sitemap; those pages include direct
        # materialfile PDF datasheet links in the HTML, so this path avoids Playwright/search APIs.
        return crawler._discover_dahua_product_sitemap_datasheets(
            product_type=request.product_type,
            query=request.query,
            excluded_urls=request.excluded_urls,
            max_results=request.max_results,
            allowed_document_domains=request.allowed_document_domains,
        )


def build_supplier_discovery_strategy_registry() -> dict[tuple[str, str] | str, tuple[SupplierDiscoveryStrategy, ...]]:
    # Registry ánh xạ theo supplier/product_type để chọn đúng chiến lược.
    return {
        "__default__": (DirectPdfSeedStrategy(),),
        ("Monitor", "Samsung"): (
            SamsungMonitorCategorySupportDocsStrategy(),
            SamsungMonitorDownloadCenterStrategy(),
        ),
        ("Monitor", "Sony"): (
            SonyMonitorCategoryPdfStrategy(),
        ),
        ("Camera", "Dahua"): (
            DahuaProductSitemapDatasheetStrategy(),
            DirectPdfSeedStrategy(),
        ),
        ("Network switch", "Dahua"): (
            DahuaProductSitemapDatasheetStrategy(),
            DirectPdfSeedStrategy(),
        ),
        ("Monitor", "Dahua"): (
            DahuaProductSitemapDatasheetStrategy(),
            DirectPdfSeedStrategy(),
        ),
        ("Storage device", "Dahua"): (
            DahuaProductSitemapDatasheetStrategy(),
            DirectPdfSeedStrategy(),
        ),
    }
