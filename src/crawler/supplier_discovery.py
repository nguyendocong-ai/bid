from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.crawler.supplier_datasheet import SupplierDatasheetCrawler


DIRECT_PDF_DISCOVERY_STRATEGY_NAME = "direct_pdf_seed"


@dataclass
class SupplierDiscoveryRequest:
    product_type: str
    supplier: str
    homepage: str
    query: str
    excluded_urls: set[str]
    max_results: int
    allowed_document_domains: tuple[str, ...]


@dataclass
class SupplierDiscoveryResult:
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
        return crawler._discover_sony_monitor_category_pdf_docs(
            homepage=request.homepage,
            query=request.query,
            excluded_urls=request.excluded_urls,
            max_results=request.max_results,
        )


def build_supplier_discovery_strategy_registry() -> dict[tuple[str, str] | str, tuple[SupplierDiscoveryStrategy, ...]]:
    return {
        "__default__": (DirectPdfSeedStrategy(),),
        ("Monitor", "Samsung"): (
            SamsungMonitorCategorySupportDocsStrategy(),
            SamsungMonitorDownloadCenterStrategy(),
        ),
        ("Monitor", "Sony"): (
            SonyMonitorCategoryPdfStrategy(),
        ),
    }
