from __future__ import annotations

import gzip
import http.client
import threading
import time

from src.services import icecat_catalog


def test_parse_index_entries_supports_gzip_csv() -> None:
    payload = gzip.compress(
        (
            "path,prod_id,catname,brand,model_name\n"
            "products/monitor-1.xml,1001,Computer Monitors,Acme,UltraView 27\n"
        ).encode("utf-8")
    )

    entries = icecat_catalog._parse_index_entries(payload)

    assert len(entries) == 1
    assert entries[0].path == "products/monitor-1.xml"
    assert entries[0].product_id == "1001"
    assert entries[0].category_hint == "Computer Monitors"
    assert entries[0].brand_hint == "Acme"
    assert entries[0].product_name_hint == "UltraView 27"


def test_parse_index_entries_respects_max_entries_limit() -> None:
    payload = (
        "path,prod_id,catname,brand,model_name\n"
        "products/a.xml,1,Monitors,Acme,A\n"
        "products/b.xml,2,Monitors,Acme,B\n"
    ).encode("utf-8")

    entries = icecat_catalog._parse_index_entries(payload, max_entries=1)

    assert len(entries) == 1
    assert entries[0].path == "products/b.xml"


def test_parse_index_entries_supports_xml_stream() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<Index>
  <file path="products/monitor.xml" prod_id="1001" catname="Computer Monitors" brand="Acme" model_name="UltraView 27" />
</Index>
""".encode("utf-8")

    entries = icecat_catalog._parse_index_entries(payload)

    assert len(entries) == 1
    assert entries[0].path == "products/monitor.xml"
    assert entries[0].product_id == "1001"


def test_resolve_product_url_handles_export_prefixed_path() -> None:
    resolved = icecat_catalog._resolve_product_url(
        entry_path="export/freexml/EN/1399.xml",
        index_base_url="https://data.icecat.biz/export/freexml/EN/",
        language="EN",
    )
    assert resolved == "https://data.icecat.biz/export/freexml/EN/1399.xml"


def test_crawl_open_icecat_catalog_filters_by_keyword_and_indexes_items(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "products/monitor-1.xml,1001,Computer Monitors,Acme,UltraView 27\n"
        "products/cable-1.xml,1002,Cables,Acme,Patch Cord\n"
    )

    monitor_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1001">
  <GeneralInfo ProductName="UltraView 27" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor with full HD panel" />
  <Feature Name="Display diagonal" Presentation_Value="27 inch" />
  <Feature Name="Display resolution" Presentation_Value="1920 x 1080" />
</Product>
"""

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        assert url.endswith("products/monitor-1.xml")
        return monitor_xml.encode("utf-8")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_input_path="dummy-index.csv",
        category_keywords=("monitor",),
        max_products=5,
        cache_enabled=False,
    )

    assert result["index_entries_total"] == 2
    assert result["entries_scanned"] == 2
    assert result["entries_filtered_by_keyword"] == 1
    assert result["items_count"] == 1
    item = result["items"][0]
    assert item.product_type == "Monitor"
    assert item.product_name == "UltraView 27"
    assert "Display resolution" in item.spec_text


def test_crawl_open_icecat_catalog_raw_keeps_items_before_classification(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "products/mystery.xml,1001,Other Devices,Acme,Mystery Unit\n"
    )
    mystery_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1001">
  <GeneralInfo ProductName="Mystery Unit" />
  <Brand Name="Acme" />
  <Category Name="Other Devices" />
  <SummaryDescription LongSummaryDescription="Enterprise appliance for office workflow" />
</Product>
"""

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return mystery_xml.encode("utf-8")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    raw_result = icecat_catalog.crawl_open_icecat_catalog_raw(
        index_input_path="dummy-index.csv",
        max_products=5,
        cache_enabled=False,
    )
    classified_result = icecat_catalog.crawl_open_icecat_catalog(
        index_input_path="dummy-index.csv",
        max_products=5,
        cache_enabled=False,
    )

    assert raw_result["items_count"] == 1
    assert raw_result["entries_unclassified"] == 0
    assert classified_result["items_count"] == 0
    assert classified_result["entries_unclassified"] == 1


def test_classify_open_icecat_catalog_items_works_from_raw_items() -> None:
    raw_item = icecat_catalog.IcecatRawCatalogItem(
        product_id="1001",
        product_name="UltraView 27",
        brand="Acme",
        category="Computer Monitors",
        datasheet_url="https://icecat.biz/rest/product-pdf?productId=1001&lang=en",
        spec_text="Icecat product: UltraView 27\nBrand: Acme\nCategory: Computer Monitors\nSummary: 27 inch office monitor",
    )

    result = icecat_catalog.classify_open_icecat_catalog_items([raw_item])

    assert result["entries_unclassified"] == 0
    assert result["entries_filtered_by_rule"] == 0
    assert result["items_count"] == 1
    item = result["items"][0]
    assert item.product_type == "Monitor"
    assert item.product_name == "UltraView 27"


def test_crawl_open_icecat_catalog_keyword_filter_deferred_for_numeric_index_paths(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "export/freexml/EN/1399.xml,1399,,,\n"
        "export/freexml/EN/1400.xml,1400,,,\n"
    )
    monitor_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1399">
  <GeneralInfo ProductName="UltraView 27" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor" />
</Product>
"""
    cable_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1400">
  <GeneralInfo ProductName="Patch Cord" />
  <Brand Name="Acme" />
  <Category Name="Cables" />
  <SummaryDescription LongSummaryDescription="Ethernet patch cable" />
</Product>
"""
    fetched_urls: list[str] = []

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        fetched_urls.append(url)
        if url.endswith("/1399.xml"):
            return monitor_xml.encode("utf-8")
        if url.endswith("/1400.xml"):
            return cable_xml.encode("utf-8")
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        category_keywords=("monitor",),
        max_products=5,
        cache_enabled=False,
    )

    assert len(fetched_urls) == 2
    assert result["items_count"] == 1
    assert result["entries_filtered_by_keyword"] == 1
    assert result["entries_fetch_failed"] == 0
    assert result["index_entries_truncated"] is False
    assert result["items"][0].datasheet_url == "https://icecat.biz/rest/product-pdf?productId=1399&lang=en"


def test_crawl_open_icecat_catalog_counts_unclassified_entries(monkeypatch) -> None:
    index_csv = "path,prod_id,catname,brand,model_name\nproducts/unknown.xml,1003,Accessories,Acme,Unknown\n"
    unknown_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1003">
  <GeneralInfo ProductName="Unknown item" />
  <Brand Name="Acme" />
  <Category Name="Accessories" />
  <SummaryDescription LongSummaryDescription="Accessory item for office setup" />
</Product>
"""

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return unknown_xml.encode("utf-8")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_input_path="dummy-index.csv",
        max_products=5,
        cache_enabled=False,
    )

    assert result["entries_unclassified"] == 1
    assert result["items_count"] == 0


def test_crawl_open_icecat_catalog_treats_timeout_as_fetch_failed(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "export/freexml/EN/1399.xml,1399,,,\n"
        "export/freexml/EN/1400.xml,1400,,,\n"
    )
    monitor_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1400">
  <GeneralInfo ProductName="UltraView 27" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor" />
</Product>
"""
    calls = {"fetch": 0}

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        calls["fetch"] += 1
        if calls["fetch"] == 1:
            raise RuntimeError("Icecat request timed out after 30s")
        return monitor_xml.encode("utf-8")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        max_products=5,
        cache_enabled=False,
    )

    assert result["entries_fetch_failed"] == 1
    assert result["items_count"] == 1


def test_crawl_open_icecat_catalog_treats_remote_disconnect_as_fetch_failed(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "export/freexml/EN/1399.xml,1399,,,\n"
        "export/freexml/EN/1400.xml,1400,,,\n"
    )
    monitor_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1400">
  <GeneralInfo ProductName="UltraView 27" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor" />
</Product>
"""
    calls = {"fetch": 0}

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        calls["fetch"] += 1
        if calls["fetch"] == 1:
            raise http.client.RemoteDisconnected("remote closed")
        return monitor_xml.encode("utf-8")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        max_products=5,
        cache_enabled=False,
    )

    assert result["entries_fetch_failed"] == 1
    assert result["items_count"] == 1


def test_crawl_open_icecat_catalog_continues_when_worker_raises_unexpected_exception(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "export/freexml/EN/1399.xml,1399,,,\n"
        "export/freexml/EN/1400.xml,1400,,,\n"
    )
    monitor_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1400">
  <GeneralInfo ProductName="UltraView 27" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor" />
</Product>
"""
    calls = {"fetch": 0}

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        calls["fetch"] += 1
        if calls["fetch"] == 1:
            raise ValueError("unexpected parser bug")
        return monitor_xml.encode("utf-8")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        max_products=5,
        cache_enabled=False,
    )

    assert result["entries_fetch_failed"] == 1
    assert result["items_count"] == 1


def test_crawl_open_icecat_catalog_fetches_entries_in_parallel(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "export/freexml/EN/1399.xml,1399,,,\n"
        "export/freexml/EN/1400.xml,1400,,,\n"
    )
    monitor_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1399">
  <GeneralInfo ProductName="UltraView 27" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor" />
</Product>
""".encode("utf-8")
    switch_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="1400">
  <GeneralInfo ProductName="EX Switch" />
  <Brand Name="Acme" />
  <Category Name="Managed switches" />
  <SummaryDescription LongSummaryDescription="24-port managed network switch" />
</Product>
""".encode("utf-8")
    state = {"active": 0, "max_active": 0}
    lock = threading.Lock()

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        with lock:
            state["active"] += 1
            if state["active"] > state["max_active"]:
                state["max_active"] = state["active"]
        try:
            time.sleep(0.03)
            if url.endswith("/1399.xml"):
                return monitor_xml
            if url.endswith("/1400.xml"):
                return switch_xml
            raise AssertionError(f"Unexpected URL: {url}")
        finally:
            with lock:
                state["active"] -= 1

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        max_products=5,
        max_workers=2,
        cache_enabled=False,
    )

    assert result["items_count"] == 2
    assert result["max_workers"] == 2
    assert state["max_active"] >= 2


def test_crawl_open_icecat_catalog_filters_non_device_offer_by_rule(monkeypatch) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        "export/freexml/EN/2001.xml,2001,,,\n"
        "export/freexml/EN/2002.xml,2002,,,\n"
    )
    supportpack_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="2001">
  <GeneralInfo ProductName="HP Supportpack - post warranty service, next day onsite, 1 year" />
  <Brand Name="HP" />
  <Category Name="Server services" />
  <SummaryDescription LongSummaryDescription="Support service package for rack server hardware" />
</Product>
"""
    monitor_xml = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="2002">
  <GeneralInfo ProductName="UltraView 27" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor with full HD panel" />
</Product>
"""

    def fake_read_source_bytes(*, source: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        return index_csv.encode("utf-8")

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        if url.endswith("/2001.xml"):
            return supportpack_xml.encode("utf-8")
        if url.endswith("/2002.xml"):
            return monitor_xml.encode("utf-8")
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(icecat_catalog, "_read_source_bytes", fake_read_source_bytes)
    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        max_products=5,
        cache_enabled=False,
    )

    assert result["entries_filtered_by_rule"] == 1
    assert result["items_count"] == 1
    assert result["items"][0].product_type == "Monitor"


def test_extract_item_from_product_xml_prefers_root_product_title() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="2384" Title="FRITZ! Network Distributed ISDN">
  <GeneralInfo ProductName="FRITZ! Network Distributed ISDN" />
  <Brand Name="FRITZ!" />
  <Category Name="ISDN devices" />
  <Feature Name="Compatible server" Presentation_Value="ProLiant DL385 AMD Opteron Processor 2.60 GHz long compatibility text" />
</Product>
""".encode("utf-8")

    parsed = icecat_catalog._extract_item_from_product_xml(
        xml_bytes=payload,
        product_url="https://data.icecat.biz/export/freexml/EN/2384.xml",
        fallback_entry=icecat_catalog._IndexEntry(path="export/freexml/EN/2384.xml"),
    )

    assert parsed is not None
    assert parsed.product_name == "FRITZ! Network Distributed ISDN"
    assert parsed.brand == "FRITZ!"


def test_extract_datasheet_url_prefers_icecat_pdf_and_normalizes_query() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="4046">
  <GeneralInfo ProductName="Sample monitor" />
  <ProductPage URL="http://vendor.example.com/legacy-page" />
  <MultimediaObject URL="https://coc.icecat.biz/abcdef" />
  <MultimediaObject URL="https://icecat.biz/rest/product-pdf?productid=4046&amp;lang=EN" />
</Product>
"""
    root = icecat_catalog.ElementTree.fromstring(payload)

    url = icecat_catalog._extract_datasheet_url(
        root,
        product_id="4046",
        preferred_language="en",
    )

    assert url == "https://icecat.biz/rest/product-pdf?productId=4046&lang=en"


def test_extract_datasheet_url_builds_icecat_pdf_fallback_from_product_id() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="8888">
  <GeneralInfo ProductName="Sample switch" />
</Product>
"""
    root = icecat_catalog.ElementTree.fromstring(payload)

    url = icecat_catalog._extract_datasheet_url(
        root,
        product_id="8888",
        preferred_language="en",
    )

    assert url == "https://icecat.biz/rest/product-pdf?productId=8888&lang=en"


def test_extract_datasheet_url_ignores_mp4_media_candidates() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="9999">
  <GeneralInfo ProductName="Sample display" />
  <MultimediaObject URL="https://objects.icecat.biz/objects/120542773_63186740.mp4" />
  <MultimediaObject URL="https://icecat.biz/rest/product-pdf?productid=9999&amp;lang=EN" />
</Product>
"""
    root = icecat_catalog.ElementTree.fromstring(payload)

    url = icecat_catalog._extract_datasheet_url(
        root,
        product_id="9999",
        preferred_language="en",
    )

    assert url == "https://icecat.biz/rest/product-pdf?productId=9999&lang=en"


def test_extract_datasheet_url_ignores_zip_media_candidates() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="9998">
  <GeneralInfo ProductName="Sample display" />
  <MultimediaObject URL="https://objects.icecat.biz/objects/demo-bundle.zip" />
  <MultimediaObject URL="https://icecat.biz/rest/product-pdf?productid=9998&amp;lang=EN" />
</Product>
"""
    root = icecat_catalog.ElementTree.fromstring(payload)

    url = icecat_catalog._extract_datasheet_url(
        root,
        product_id="9998",
        preferred_language="en",
    )

    assert url == "https://icecat.biz/rest/product-pdf?productId=9998&lang=en"


def test_prioritize_recent_index_entries_prefers_larger_numeric_ids() -> None:
    entries = [
        icecat_catalog._IndexEntry(path="export/freexml/EN/1399.xml", product_id="1399"),
        icecat_catalog._IndexEntry(path="export/freexml/EN/2400.xml", product_id="2400"),
        icecat_catalog._IndexEntry(path="products/monitor.xml", product_id=None),
    ]

    ranked = icecat_catalog._prioritize_recent_index_entries(entries)

    assert ranked[0].product_id == "2400"
    assert ranked[1].product_id == "1399"


def test_extract_brand_uses_supplier_node_not_product_name() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<ICECAT-interface>
  <Product ID="488621" Name="LTO-920es 400 - 800GB" Title="Freecom TapeWare LTO..." />
  <Supplier ID="14" Name="Freecom" />
  <Supplier ID="912" Name="Hama" />
</ICECAT-interface>
"""
    root = icecat_catalog.ElementTree.fromstring(payload)

    brand = icecat_catalog._extract_brand(root)

    assert brand == "Freecom"


def test_extract_brand_prefers_supplier_matching_product_name_prefix() -> None:
    payload = """<?xml version="1.0" encoding="utf-8"?>
<ICECAT-interface>
  <Product ID="488540" Title="Lenovo ThinkPad T60 Intel Core Duo" />
  <Supplier ID="290" Name="Neomounts" />
  <Supplier ID="728" Name="Lenovo" />
  <Supplier ID="728" Name="Lenovo" />
</ICECAT-interface>
"""
    root = icecat_catalog.ElementTree.fromstring(payload)

    brand = icecat_catalog._extract_brand(root, product_name="Lenovo ThinkPad T60 Intel Core Duo")

    assert brand == "Lenovo"


def test_infer_product_type_monitor_avoids_camera_false_positive() -> None:
    text = (
        "Icecat product: Canon PowerShot A640\n"
        "Brand: Canon\n"
        "Category: Digital camera\n"
        "Summary: 2.5 inch TFT LCD display with 10 MP sensor\n"
        "Technical specs:\n"
        "- Display diagonal: 2.5 inch\n"
        "- Megapixel: 10 MP\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Camera"


def test_infer_product_type_laptop_text_is_not_monitor_without_monitor_keyword() -> None:
    text = (
        "Icecat product: Lenovo ThinkPad T60\n"
        "Brand: Lenovo\n"
        "Summary: 14.1 inch display diagonal, Intel Core Duo, Windows XP Professional\n"
        "Technical specs:\n"
        "- Display diagonal: 14.1 inch\n"
        "- Processor family: Intel Core Duo\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_monitor_spare_part_is_not_monitor() -> None:
    text = (
        "Icecat product: ASUS SIC2706297LCD0 monitor spare part Display\n"
        "Brand: ASUS\n"
        "Category: Computer Monitors\n"
        "Summary: Replacement display service part for internal repair use\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_webcam_prefers_camera_over_cable() -> None:
    text = (
        "Icecat product: Philips SPC650NC VGA CMOS Webcam\n"
        "Brand: Philips\n"
        "Summary: USB webcam for desktop video calls\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Camera"


def test_infer_product_type_keyboard_with_usb_cable_is_not_cable() -> None:
    text = (
        "Icecat product: Fujitsu Slim keyboard USB\n"
        "Brand: Fujitsu\n"
        "Summary: Wired USB keyboard with attached cable\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_storage_server_prefers_server() -> None:
    text = (
        "Icecat product: Fujitsu PRIMERGY Econel 200 server Tower\n"
        "Brand: Fujitsu\n"
        "Summary: Entry server with Xeon processor and DDR memory\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Server"


def test_infer_product_type_usb_hub_with_server_category_is_not_server() -> None:
    text = (
        "Icecat product: Nanocable USB-C Hub to 3xUSB3.0/F + 1xUSB-C/F Aluminum 10 cm, Gray\n"
        "Brand: Nanocable\n"
        "Category: Servers\n"
        "Summary: USB hub with three USB 3.0 ports and one USB-C port\n"
    )

    product_type = icecat_catalog._infer_product_type(
        text,
        product_name="Nanocable USB-C Hub to 3xUSB3.0/F + 1xUSB-C/F Aluminum 10 cm, Gray",
        category="Servers",
    )

    assert product_type == "Computer accessory"


def test_infer_product_type_laptop_with_ssd_is_not_storage_device() -> None:
    text = (
        "Icecat product: ASUS Vivobook laptop\n"
        "Brand: ASUS\n"
        "Summary: Laptop with 1 TB SSD and Windows 11\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_laptop_with_cable_lock_slot_is_not_cable() -> None:
    text = (
        "Icecat product: Lenovo LOQ laptop\n"
        "Brand: Lenovo\n"
        "Summary: Gaming laptop with cable lock slot and Wi-Fi 6\n"
        "Technical specs:\n"
        "- Cable lock slot: Yes\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_power_supply_is_not_cable() -> None:
    text = (
        "Icecat product: PURE POWER 12 750W\n"
        "Brand: be quiet!\n"
        "Summary: power supply unit 20+4 pin ATX\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_hdmi_to_vga_adapter_is_cable() -> None:
    text = (
        "Icecat product: StarTech HDMI to VGA Adapter\n"
        "Brand: StarTech\n"
        "Summary: active video converter, HDMI source to VGA monitor\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Video converter"


def test_infer_product_type_desktop_pc_with_nvme_ssd_is_computer() -> None:
    text = (
        "Icecat product: BUSINESSline T5600 Intel Core i5, Windows 11 Pro\n"
        "Summary: Desktop PC with 250 GB NVMe SSD and UHD graphics\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Computer"


def test_infer_product_type_thin_client_is_computer() -> None:
    text = (
        "Icecat product: Dell OptiPlex 3000 Thin Client\n"
        "Summary: thin client with Intel processor, 8 GB RAM and 256 GB SSD\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Computer"


def test_infer_product_type_mobile_workstation_is_not_computer() -> None:
    text = (
        "Icecat product: DELL Precision 5690 Mobile workstation\n"
        "Summary: Mobile workstation 16 inch, 32 GB RAM, 1 TB SSD, Windows 11 Pro\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_playstation_is_not_video_converter() -> None:
    text = (
        "Icecat product: Sony PlayStation 5 Digital 1 TB Wi-Fi Black, White\n"
        "Summary: Gaming console bundle with 1 TB storage and Wi-Fi\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_all_in_one_is_computer() -> None:
    text = (
        "Icecat product: ASUS ExpertCenter all-in-one E5402WVAK\n"
        "Summary: all-in-one PC with Intel Core processor, Windows 11 and SSD\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Computer"


def test_infer_product_type_nvr_is_video_recorder() -> None:
    text = (
        "Icecat product: WizSense NVR4108HS-EI\n"
        "Summary: NVR for security recording\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Video recorder"


def test_infer_product_type_security_camera_accessory_is_camera_accessory() -> None:
    text = (
        "Icecat product: D-Link DCS-F460JB security camera accessory Junction box\n"
        "Summary: junction box for ceiling mounted network camera\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Camera accessory"


def test_infer_product_type_power_supply_unit_is_not_server() -> None:
    text = (
        "Icecat product: Chieftec Atmos power supply unit 750 W 20+4 pin ATX ATX Black\n"
        "Summary: power supply unit 20+4 pin ATX\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_motherboard_is_not_storage_device() -> None:
    text = (
        "Icecat product: ASUS PROART Z890-CREATOR WIFI Intel Z890 LGA 1851 (Socket V1) ATX\n"
        "Summary: motherboard with PCIe slots and DDR5 support\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_smartphone_with_camera_is_not_camera() -> None:
    text = (
        "Icecat product: Honor 200 5G smartphone\n"
        "Brand: Honor\n"
        "Category: Smartphones\n"
        "Summary: Dual SIM Android phone with 50 MP camera and OLED display\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_tablet_with_camera_is_not_camera() -> None:
    text = (
        "Icecat product: Lenovo Tab M9 tablet\n"
        "Brand: Lenovo\n"
        "Category: Tablets\n"
        "Summary: Android tablet with rear camera and Wi-Fi\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_phone_style_specs_are_not_camera() -> None:
    text = (
        "Icecat product: Honor 200 5G\n"
        "Brand: Honor\n"
        "Category: N/A\n"
        "Summary: Display diagonal: 17 cm (6.7 in), Processor family: Snapdragon, RAM capacity: 12 GB, "
        "Internal storage capacity: 512 GB, Rear camera resolution: 50 MP, SIM card capability: Dual SIM, "
        "Operating system installed: Android 14, Battery capacity: 5200 mAh\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_camera_lens_is_not_camera() -> None:
    text = (
        "Icecat product: Canon RF 70-200mm F2.8L IS USM Z MILC Telephoto zoom lens\n"
        "Brand: Canon\n"
        "Category: Interchangeable lenses\n"
        "Summary: Telephoto zoom lens for mirrorless camera systems\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type is None


def test_infer_product_type_pos_screen_mount_is_computer_accessory() -> None:
    text = (
        "Icecat product: Ergonomic Solutions SpacePole POS Back-to-back screen mount, Engage One/VESA 0,8 m cable\n"
        "Brand: Ergonomic Solutions\n"
        "Category: POS accessories\n"
        "Summary: POS mount with VESA screen mount support for HP Engage One dual-screen setup\n"
    )

    product_type = icecat_catalog._infer_product_type(text)

    assert product_type == "Computer accessory"


def test_crawl_open_icecat_catalog_reuses_cache_for_index_and_product(monkeypatch, tmp_path) -> None:
    index_csv = (
        "path,prod_id,catname,brand,model_name\n"
        + "".join(
            f"products/monitor-{index}.xml,{1000 + index},Computer Monitors,Acme,UltraView {index} {'x' * 80}\n"
            for index in range(10)
        )
    )
    monitor_xml_template = """<?xml version="1.0" encoding="utf-8"?>
<Product ID="{product_id}">
  <GeneralInfo ProductName="UltraView {product_id}" />
  <Brand Name="Acme" />
  <Category Name="Computer Monitors" />
  <SummaryDescription LongSummaryDescription="27 inch office monitor with full HD panel" />
</Product>
"""
    calls = {"index": 0, "product": 0}

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        if url.endswith("files.index.xml.gz"):
            calls["index"] += 1
            return index_csv.encode("utf-8")
        if "products/monitor-" in url:
            calls["product"] += 1
            product_id = url.rsplit("monitor-", 1)[-1].split(".", 1)[0]
            return monitor_xml_template.format(product_id=1000 + int(product_id)).encode("utf-8")
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    first_result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        cache_enabled=True,
        cache_dir=str(tmp_path / "icecat-cache"),
        max_products=1,
        max_workers=1,
    )

    assert first_result["index_cache_used"] is False
    assert first_result["product_cache_hits"] == 0
    assert first_result["product_cache_writes"] == 1
    assert calls == {"index": 1, "product": 1}

    def fail_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        raise AssertionError(f"Network should not be used on cached run: {url}")

    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fail_fetch_bytes)

    second_result = icecat_catalog.crawl_open_icecat_catalog(
        index_url="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        cache_enabled=True,
        cache_dir=str(tmp_path / "icecat-cache"),
        max_products=1,
        max_workers=1,
    )

    assert second_result["index_cache_used"] is True
    assert second_result["product_cache_hits"] == 1
    assert second_result["items_count"] == 1


def test_read_source_bytes_with_cache_respects_ttl(monkeypatch, tmp_path) -> None:
    calls = {"count": 0}

    def fake_fetch_bytes(*, url: str, headers: dict[str, str], timeout_seconds: int) -> bytes:
        calls["count"] += 1
        return f"payload-{calls['count']}".encode("utf-8")

    monkeypatch.setattr(icecat_catalog, "_fetch_bytes", fake_fetch_bytes)

    first_payload, first_cache_hit, _ = icecat_catalog._read_source_bytes_with_cache(
        source="https://example.com/files.index.xml.gz",
        headers={},
        timeout_seconds=10,
        cache_dir=tmp_path,
        cache_enabled=True,
        ttl_seconds=3600,
    )
    second_payload, second_cache_hit, _ = icecat_catalog._read_source_bytes_with_cache(
        source="https://example.com/files.index.xml.gz",
        headers={},
        timeout_seconds=10,
        cache_dir=tmp_path,
        cache_enabled=True,
        ttl_seconds=0,
    )

    assert first_payload == b"payload-1"
    assert first_cache_hit is False
    assert second_payload == b"payload-2"
    assert second_cache_hit is False
    assert calls["count"] == 2


def test_should_refresh_suspicious_index_cache_for_tiny_remote_payload() -> None:
    suspicious = icecat_catalog._should_refresh_suspicious_index_cache(
        source="https://data.icecat.biz/export/freexml/EN/files.index.xml.gz",
        index_bytes=b"path,prod_id\nx,1\n",
        entries=[],
    )

    assert suspicious is True


def test_should_not_refresh_cache_for_local_index_payload() -> None:
    suspicious = icecat_catalog._should_refresh_suspicious_index_cache(
        source="raw/test.index.xml.gz",
        index_bytes=b"path,prod_id\nx,1\n",
        entries=[],
    )

    assert suspicious is False
