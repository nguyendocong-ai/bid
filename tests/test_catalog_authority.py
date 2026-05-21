from __future__ import annotations

from src.services.catalog_authority import CatalogAuthority


def test_catalog_authority_allows_dahua_pdf_datasheet() -> None:
    authority = CatalogAuthority()

    assert authority.is_editable(
        datasheet_url="https://example.com/vendor/spec-sheet.pdf",
        supplier="Dahua Technology",
    ) is True


def test_catalog_authority_rejects_non_dahua_pdf_datasheet() -> None:
    authority = CatalogAuthority()

    assert authority.is_editable(
        datasheet_url="https://example.com/vendor/spec-sheet.pdf",
        supplier="Any Vendor",
    ) is False


def test_catalog_authority_keeps_non_pdf_dahua_sources_locked() -> None:
    authority = CatalogAuthority()

    assert authority.is_editable(
        datasheet_url="https://example.com/vendor/product-page.html",
        supplier="Dahua Technology",
    ) is False


def test_catalog_authority_uses_product_name_signal_for_dahua_pdf() -> None:
    authority = CatalogAuthority()

    assert authority.is_editable(
        datasheet_url="https://example.com/vendor/spec-sheet.pdf",
        product_name="DH-IPC-HFW1230S-S5",
    ) is True


def test_catalog_authority_rejects_competitor_domain_even_with_dahua_supplier() -> None:
    authority = CatalogAuthority()

    assert authority.is_editable(
        datasheet_url="https://assets.hikvision.com/path/DS-2CD1043G0-I-C_Datasheet.pdf",
        supplier="Dahua Technology",
    ) is False


def test_catalog_authority_rejects_dahua_manual_pdf() -> None:
    authority = CatalogAuthority()

    assert authority.is_editable(
        datasheet_url="https://www.dahuasecurity.com/asset/upload/Dahua-Network-Camera-Operation-Manual.pdf",
        supplier="Dahua Technology",
    ) is False
