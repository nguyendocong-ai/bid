from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.request import Request

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select

from src.ai.product_matcher import ProductMatcher
from src.db.models import (
    DatasheetMetadata,
    DatasheetNormalizedSpec,
    DatasheetStructuredSpec,
    DatasheetTextCache,
    ProductVectorIndex,
)
from src.db.repository import (
    DatasheetMetadataInsertData,
    DatasheetNormalizedSpecInsertData,
    DatasheetStructuredSpecInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorInsertData,
    TbmtHardwareRepository,
)
from src.db.session import build_engine, build_session_factory
from src.files.downloader import FileDownloader
from src.files.extractor import DocumentTextExtractor
from src.services.datasheet_structured_specs import StructuredDatasheetSpecEntry
from src.services.datasheet_structured_specs_ollama import StructuredDatasheetSpecExtractionOutcome
from src.use_cases.datasheet_catalog import build_datasheet_catalog
from src.use_cases.workflows import (
    backfill_datasheet_metadata,
    backfill_datasheet_normalized_specs,
    backfill_datasheet_structured_specs,
    backfill_datasheet_text_cache,
    backfill_datasheet_text_cache_parallel,
    reindex_product_vectors,
)


def test_build_datasheet_catalog_persists_raw_text_cache_separately(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()
    stub_pdf_path = download_path / "spec-a.pdf"
    stub_pdf_path.write_bytes(b"%PDF-1.4")

    raw_text = ("RAW DATASHEET TEXT: brightness 500 nits\n" * 500).strip()

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_URL_SEEDING_ENABLED", "false")
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "false")

    import src.ai.product_matcher as product_matcher_module

    monkeypatch.setattr(
        product_matcher_module,
        "SUPPLIER_HINTS_BY_PRODUCT_TYPE",
        {"Monitor": ("Sony",)},
    )
    monkeypatch.setattr(
        ProductMatcher,
        "search_datasheets_by_product_type",
        lambda self, **kwargs: ["https://example.com/spec-a.pdf"],
    )
    monkeypatch.setattr(
        FileDownloader,
        "download",
        lambda self, url: SimpleNamespace(path=stub_pdf_path),
    )
    monkeypatch.setattr(
        DocumentTextExtractor,
        "extract_text",
        lambda self, path: raw_text,
    )

    result = build_datasheet_catalog(
        product_types_filter=("Monitor",),
        suppliers_filter=("Sony",),
    )

    assert result["datasheet_found_urls"] == 1
    assert result["vector_rows_upserted"] == 1

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        cache_row = session.execute(select(DatasheetTextCache)).scalar_one()
        structured_row = session.execute(select(DatasheetStructuredSpec)).scalar_one()
        normalized_row = session.execute(select(DatasheetNormalizedSpec)).scalar_one()
        vector_row = session.execute(select(ProductVectorIndex)).scalar_one()

        assert cache_row.normalized_url == "https://example.com/spec-a.pdf"
        assert cache_row.raw_text == raw_text
        assert structured_row.normalized_url == "https://example.com/spec-a.pdf"
        assert structured_row.entry_count > 0
        assert "brightness" in structured_row.specs_json.lower()
        assert normalized_row.normalized_url == "https://example.com/spec-a.pdf"
        assert normalized_row.entry_count > 0
        assert vector_row.datasheet_url == "https://example.com/spec-a.pdf"
        assert "datasheet_url: https://example.com/spec-a.pdf" in vector_row.content


def test_backfill_datasheet_text_cache_fills_only_missing_raw_text(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()
    stub_pdf_path = download_path / "spec-b.pdf"
    stub_pdf_path.write_bytes(b"%PDF-1.4")

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-a",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec A",
                    datasheet_url="https://example.com/spec-a.pdf",
                    content="summary a",
                    embedding="[0.1,0.2]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-b",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=2,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec B",
                    datasheet_url="https://Example.com/Spec-B.pdf",
                    content="summary b",
                    embedding="[0.3,0.4]",
                ),
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    raw_text="EXISTING RAW A",
                )
            ]
        )

    downloaded_urls: list[str] = []

    monkeypatch.setattr(
        FileDownloader,
        "download",
        lambda self, url: downloaded_urls.append(url) or SimpleNamespace(path=stub_pdf_path),
    )
    monkeypatch.setattr(
        DocumentTextExtractor,
        "extract_text",
        lambda self, path: "NEW RAW B",
    )

    result = backfill_datasheet_text_cache()

    assert result["total_urls"] == 2
    assert result["pending_urls"] == 1
    assert result["skipped_existing"] == 1
    assert result["processed_urls"] == 1
    assert result["cached_written"] == 1
    assert downloaded_urls == ["https://Example.com/Spec-B.pdf"]

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        raw_map = repo.get_datasheet_raw_text_map(
            ["https://example.com/spec-a.pdf", "https://example.com/spec-b.pdf"],
            max_chars=0,
        )

    assert raw_map == {
        "https://example.com/spec-a.pdf": "EXISTING RAW A",
        "https://example.com/spec-b.pdf": "NEW RAW B",
    }


def test_backfill_datasheet_text_cache_supports_deterministic_batches(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()
    stub_pdf_path = download_path / "spec-c.pdf"
    stub_pdf_path.write_bytes(b"%PDF-1.4")

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-a",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec A",
                    datasheet_url="https://example.com/spec-a.pdf",
                    content="summary a",
                    embedding="[0.1,0.2]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-b",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=2,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec B",
                    datasheet_url="https://example.com/spec-b.pdf",
                    content="summary b",
                    embedding="[0.2,0.3]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-c",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=3,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec C",
                    datasheet_url="https://example.com/spec-c.pdf",
                    content="summary c",
                    embedding="[0.3,0.4]",
                ),
            ]
        )

    downloaded_urls: list[str] = []

    monkeypatch.setattr(
        FileDownloader,
        "download",
        lambda self, url: downloaded_urls.append(url) or SimpleNamespace(path=stub_pdf_path),
    )
    monkeypatch.setattr(
        DocumentTextExtractor,
        "extract_text",
        lambda self, path: f"RAW::{Path(path).name}",
    )

    result = backfill_datasheet_text_cache(batch_count=2, batch_index=2)

    assert result["total_urls"] == 3
    assert result["selected_urls"] == 1
    assert result["pending_urls"] == 1
    assert result["processed_urls"] == 1
    assert result["cached_written"] == 1
    assert result["batch_count"] == 2
    assert result["batch_index"] == 2
    assert downloaded_urls == ["https://example.com/spec-c.pdf"]


def test_backfill_datasheet_text_cache_extracts_icecat_html_page_without_downloader(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-icecat-html",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Icecat",
                    product_name="Icecat HTML",
                    datasheet_url="https://coc.icecat.biz/test-page-id",
                    content="summary html",
                    embedding="[0.1,0.2]",
                )
            ]
        )

    def _unexpected_download(*args, **kwargs):
        raise AssertionError("FileDownloader.download should not run for coc.icecat.biz HTML pages")

    monkeypatch.setattr(FileDownloader, "download", _unexpected_download)
    monkeypatch.setattr(
        DocumentTextExtractor,
        "extract_text",
        lambda self, path: (_ for _ in ()).throw(AssertionError("DocumentTextExtractor.extract_text should not run")),
    )

    class _FakeHeaders:
        @staticmethod
        def get_content_charset():
            return "utf-8"

    class _FakeResponse:
        headers = _FakeHeaders()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        @staticmethod
        def read():
            return b'<html><script id="__NEXT_DATA__">{"props":{"pageProps":{"title":"Icecat Example"}}}</script></html>'

    def _fake_urlopen(request, timeout=0):
        assert isinstance(request, Request)
        assert request.full_url == "https://coc.icecat.biz/test-page-id"
        assert timeout >= 5
        return _FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    result = backfill_datasheet_text_cache()

    assert result["processed_urls"] == 1
    assert result["cached_written"] == 1
    assert result["extract_failed"] == 0

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        raw_map = repo.get_datasheet_raw_text_map(["https://coc.icecat.biz/test-page-id"], max_chars=0)

    assert "icecat example" in raw_map["https://coc.icecat.biz/test-page-id"].lower()


def test_backfill_datasheet_text_cache_fetches_english_variant_for_localized_icecat_url(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-icecat-html-vi",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Icecat",
                    product_name="Icecat HTML VI",
                    datasheet_url="https://coc.icecat.biz/vi/test-page-id",
                    content="summary html vi",
                    embedding="[0.1,0.2]",
                )
            ]
        )

    def _unexpected_download(*args, **kwargs):
        raise AssertionError("FileDownloader.download should not run for coc.icecat.biz HTML pages")

    monkeypatch.setattr(FileDownloader, "download", _unexpected_download)
    monkeypatch.setattr(
        DocumentTextExtractor,
        "extract_text",
        lambda self, path: (_ for _ in ()).throw(AssertionError("DocumentTextExtractor.extract_text should not run")),
    )

    class _FakeHeaders:
        @staticmethod
        def get_content_charset():
            return "utf-8"

    class _FakeResponse:
        headers = _FakeHeaders()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        @staticmethod
        def read():
            return b'<html><script id="__NEXT_DATA__">{"props":{"pageProps":{"title":"Icecat Example EN"}}}</script></html>'

    def _fake_urlopen(request, timeout=0):
        assert isinstance(request, Request)
        assert request.full_url == "https://coc.icecat.biz/en/test-page-id"
        assert timeout >= 5
        return _FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    result = backfill_datasheet_text_cache()

    assert result["processed_urls"] == 1
    assert result["cached_written"] == 1
    assert result["extract_failed"] == 0

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        raw_map = repo.get_datasheet_raw_text_map(["https://coc.icecat.biz/vi/test-page-id"], max_chars=0)

    assert "icecat example en" in raw_map["https://coc.icecat.biz/test-page-id"].lower()


def test_backfill_datasheet_text_cache_skips_synthetic_and_non_text_asset_sources(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()
    stub_pdf_path = download_path / "spec-real.pdf"
    stub_pdf_path.write_bytes(b"%PDF-1.4")

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-xnk",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="XNK",
                    product_name="Synthetic spec",
                    datasheet_url="https://xnk.local/spec/hs6",
                    content="summary xnk",
                    embedding="[0.1,0.2]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-media",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=2,
                    product_type="Camera",
                    supplier="Icecat",
                    product_name="Media asset",
                    datasheet_url="https://objects.icecat.biz/objects/demo-video.mp4",
                    content="summary video",
                    embedding="[0.2,0.3]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-image",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=3,
                    product_type="Camera",
                    supplier="Icecat",
                    product_name="Image asset",
                    datasheet_url="https://objects.icecat.biz/objects/demo-image.png",
                    content="summary image",
                    embedding="[0.25,0.35]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-zip",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=4,
                    product_type="Camera",
                    supplier="Icecat",
                    product_name="Zip asset",
                    datasheet_url="https://objects.icecat.biz/objects/demo-bundle.zip",
                    content="summary zip",
                    embedding="[0.27,0.37]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-real",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=5,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Real PDF",
                    datasheet_url="https://example.com/spec-real.pdf",
                    content="summary real",
                    embedding="[0.3,0.4]",
                ),
            ]
        )

    downloaded_urls: list[str] = []
    monkeypatch.setattr(
        FileDownloader,
        "download",
        lambda self, url: downloaded_urls.append(url) or SimpleNamespace(path=stub_pdf_path),
    )
    monkeypatch.setattr(DocumentTextExtractor, "extract_text", lambda self, path: "REAL RAW TEXT")

    result = backfill_datasheet_text_cache()

    assert result["processed_urls"] == 5
    assert result["skipped_unsupported_source"] == 4
    assert result["cached_written"] == 1
    assert downloaded_urls == ["https://example.com/spec-real.pdf"]


def test_backfill_datasheet_text_cache_retries_failed_cached_coc_icecat_urls(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()
    failed_cache_file = tmp_path / "failed_urls.txt"
    failed_cache_file.write_text("https://coc.icecat.biz/retry-me\nhttps://xnk.local/spec/hs6\n", encoding="utf-8")

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "true")
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_FILE", str(failed_cache_file))

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-retry-icecat",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Icecat",
                    product_name="Retry HTML",
                    datasheet_url="https://coc.icecat.biz/retry-me",
                    content="summary retry",
                    embedding="[0.1,0.2]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-retry-xnk",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=2,
                    product_type="Camera",
                    supplier="XNK",
                    product_name="Synthetic",
                    datasheet_url="https://xnk.local/spec/hs6",
                    content="summary xnk",
                    embedding="[0.2,0.3]",
                ),
            ]
        )

    class _FakeHeaders:
        @staticmethod
        def get_content_charset():
            return "utf-8"

    class _FakeResponse:
        headers = _FakeHeaders()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        @staticmethod
        def read():
            return b"<html>ICECAT RETRY</html>"

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout=0: _FakeResponse())
    monkeypatch.setattr(
        FileDownloader,
        "download",
        lambda self, url: (_ for _ in ()).throw(AssertionError("Unsupported source should never download")),
    )

    result = backfill_datasheet_text_cache()

    assert result["processed_urls"] == 2
    assert result["skipped_failed_cached"] == 0
    assert result["skipped_unsupported_source"] == 1
    assert result["cached_written"] == 1
    assert result["purged_failed_cache_urls"] >= 1
    cache_lines = [line.strip() for line in failed_cache_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert "https://xnk.local/spec/hs6" not in cache_lines


def test_backfill_datasheet_text_cache_purges_failed_cache_for_non_text_icecat_assets(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"
    download_path = tmp_path / "downloads"
    download_path.mkdir()
    failed_cache_file = tmp_path / "failed_urls.txt"
    failed_cache_file.write_text(
        "https://objects.icecat.biz/objects/demo-image.png\n"
        "https://objects.icecat.biz/objects/demo-bundle.zip\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_path))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "true")
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_FILE", str(failed_cache_file))

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-failed-image",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Camera",
                    supplier="Icecat",
                    product_name="Failed image asset",
                    datasheet_url="https://objects.icecat.biz/objects/demo-image.png",
                    content="summary image",
                    embedding="[0.1,0.2]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-failed-zip",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=2,
                    product_type="Camera",
                    supplier="Icecat",
                    product_name="Failed zip asset",
                    datasheet_url="https://objects.icecat.biz/objects/demo-bundle.zip",
                    content="summary zip",
                    embedding="[0.2,0.3]",
                ),
            ]
        )

    monkeypatch.setattr(
        FileDownloader,
        "download",
        lambda self, url: (_ for _ in ()).throw(AssertionError("Unsupported source should never download")),
    )

    result = backfill_datasheet_text_cache()

    assert result["processed_urls"] == 2
    assert result["skipped_unsupported_source"] == 2
    assert result["skipped_failed_cached"] == 0
    assert result["purged_failed_cache_urls"] == 2
    cache_lines = [line.strip() for line in failed_cache_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert cache_lines == []


def test_backfill_datasheet_text_cache_rejects_invalid_batch_index(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")

    with pytest.raises(ValueError, match="batch_index must be between 1 and batch_count"):
        backfill_datasheet_text_cache(batch_count=2, batch_index=3)


def test_backfill_datasheet_text_cache_parallel_aggregates_child_batch_results(monkeypatch, tmp_path, capsys) -> None:
    download_dir = tmp_path / "downloads"
    failed_cache_file = tmp_path / "catalog_failed_datasheet_urls.txt"

    monkeypatch.setenv("TBMT_DOWNLOAD_DIR", str(download_dir))
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED", "true")
    monkeypatch.setenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_FILE", str(failed_cache_file))

    launched_commands: list[dict[str, str]] = []

    class _FakePopen:
        def __init__(self, command, cwd, env, stdout, stderr, text, encoding, errors, bufsize):
            batch_count = int(command[command.index("--datasheet-text-cache-batch-count") + 1])
            batch_index = int(command[command.index("--datasheet-text-cache-batch-index") + 1])
            launched_commands.append(
                {
                    "batch_index": str(batch_index),
                    "batch_count": str(batch_count),
                    "download_dir": env["TBMT_DOWNLOAD_DIR"],
                    "failed_cache_file": env["TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_FILE"],
                }
            )
            Path(env["TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_FILE"]).write_text(
                f"https://example.com/failed-b{batch_index}.pdf\n",
                encoding="utf-8",
            )
            payload = {
                "total_urls": 6,
                "selected_urls": 3,
                "pending_urls": 3,
                "processed_urls": 3,
                "skipped_existing": 0,
                "skipped_failed_cached": 0,
                "extract_failed": 1,
                "cached_written": 2,
                "batch_index": batch_index,
                "batch_count": batch_count,
            }
            self._returncode = 0
            self.stdout = [
                f"[2026-03-27 10:00:0{batch_index}] INFO datasheet_text_cache_backfill_started | batch={batch_index}\n",
                f"[2026-03-27 10:00:1{batch_index}] INFO datasheet_text_cache_backfill_progress | batch={batch_index} processed_urls=3\n",
                json.dumps(payload, ensure_ascii=True) + "\n",
                f"[2026-03-27 10:00:2{batch_index}] INFO datasheet_text_cache_backfill_completed | batch={batch_index}\n",
            ]

        def wait(self):
            return self._returncode

    monkeypatch.setattr("src.main.subprocess.Popen", _FakePopen)

    result = backfill_datasheet_text_cache_parallel(batch_count=2, parallel_workers=2)

    assert result["total_urls"] == 6
    assert result["selected_urls"] == 6
    assert result["pending_urls"] == 6
    assert result["processed_urls"] == 6
    assert result["cached_written"] == 4
    assert result["extract_failed"] == 2
    assert result["completed_batches"] == 2
    assert result["failed_batches"] == 0
    assert result["parallel_workers"] == 2
    assert result["failed_urls_cached"] == 2
    assert len(result["batches"]) == 2
    assert {item["batch_index"] for item in result["batches"]} == {1, 2}
    assert {item["batch_index"] for item in launched_commands} == {"1", "2"}
    assert all("downloads-b" in item["download_dir"] for item in launched_commands)
    assert failed_cache_file.read_text(encoding="utf-8").count("https://example.com/failed-b") == 2
    captured = capsys.readouterr()
    assert "[dtc 1/2] [2026-03-27 10:00:11] INFO datasheet_text_cache_backfill_progress | batch=1 processed_urls=3" in captured.out
    assert "[dtc summary] completed_batches=2/2 running_batches=0 succeeded=2 failed=0" in captured.out
    assert "datasheet_text_cache_backfill_started" not in captured.out
    assert '"batch_index": 1' not in captured.out


def test_reindex_product_vectors_recomputes_embeddings_from_existing_content(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "vectors.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_VECTOR_EMBEDDING_PROVIDER", "hash")
    monkeypatch.setenv("TBMT_VECTOR_EMBEDDING_DIMENSIONS", "48")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-monitor",
                    ma_tbmt="CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Dell",
                    product_name="Dell UltraSharp 27",
                    datasheet_url="https://example.com/dell-monitor.pdf",
                    content="monitor 27 inch 4k hdmi displayport",
                    embedding="[0.1]",
                ),
                ProductVectorInsertData(
                    vector_key="vec-camera",
                    ma_tbmt="CATALOG",
                    device_index=2,
                    product_type="Camera",
                    supplier="Axis",
                    product_name="Axis P3265",
                    datasheet_url="https://example.com/axis-camera.pdf",
                    content="camera dome 4mp poe varifocal",
                    embedding="[0.2]",
                ),
            ]
        )

    result = reindex_product_vectors(
        product_types_filter=("Monitor",),
        suppliers_filter=("Dell",),
    )

    assert result["total_rows"] == 2
    assert result["selected_rows"] == 1
    assert result["reindexed_rows"] == 1
    assert result["failed_rows"] == 0
    assert result["embedding_provider"] == "hash"

    with session_factory() as session:
        rows = session.execute(select(ProductVectorIndex).order_by(ProductVectorIndex.id.asc())).scalars().all()

    assert rows[0].vector_key == "vec-monitor"
    assert rows[0].embedding != "[0.1]"
    assert len(json.loads(rows[0].embedding)) == 48
    assert rows[1].vector_key == "vec-camera"
    assert rows[1].embedding == "[0.2]"


def test_backfill_datasheet_metadata_prefers_raw_text_enrichment(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED", "false")
    monkeypatch.setenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED", "false")
    monkeypatch.setenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED", "false")

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_product_vectors(
            [
                ProductVectorInsertData(
                    vector_key="vec-a",
                    ma_tbmt="DATASHEET-CATALOG",
                    device_index=1,
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="FW-98BZ53L",
                    datasheet_url="https://pro.sony/ue_US/pdf/products/pro-displays/fw-98bz53l",
                    content="summary a",
                    embedding="[0.1,0.2]",
                )
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://pro.sony/ue_US/pdf/products/pro-displays/fw-98bz53l",
                    raw_text="Product Name: Sony BRAVIA FW-98BZ53L professional display",
                )
            ]
        )

    result = backfill_datasheet_metadata()

    assert result["total_urls"] == 1
    assert result["urls_with_raw_text"] == 1
    assert result["metadata_written"] == 1

    with session_factory() as session:
        row = session.execute(select(DatasheetMetadata)).scalar_one()

    assert row.product_type == "Monitor"
    assert row.source_kind == "backfill_raw_text"
    assert row.model_hint == "FW-98BZ53L"
    assert "FW-98BZ53L" in (row.product_name or "")


def test_backfill_datasheet_structured_specs_uses_raw_text_cache_and_skips_unchanged(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")

    raw_text = "Brightness: 500 nits\nResolution: 3840 x 2160"
    from src.services.datasheet_structured_specs import build_structured_specs_content_hash

    raw_hash = build_structured_specs_content_hash(raw_text)

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_datasheet_metadata(
            [
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec A",
                    model_hint="A",
                    source_kind="vendor_catalog",
                ),
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/spec-b.pdf",
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec B",
                    model_hint="B",
                    source_kind="vendor_catalog",
                ),
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    raw_text=raw_text,
                ),
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/spec-b.pdf",
                    raw_text=raw_text,
                ),
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    entry_count=2,
                    specs_json='[{"label":"Brightness","value":"500 nits","normalized_label":"brightness"},{"label":"Resolution","value":"3840 x 2160","normalized_label":"resolution"}]',
                    source_kind="backfill_raw_text",
                    content_hash=raw_hash,
                )
            ]
        )

    result = backfill_datasheet_structured_specs()

    assert result["total_urls"] == 2
    assert result["processed_urls"] == 2
    assert result["skipped_unchanged"] == 1
    assert result["structured_written"] == 1

    with session_factory() as session:
        rows = session.execute(select(DatasheetStructuredSpec).order_by(DatasheetStructuredSpec.datasheet_url.asc())).scalars().all()

    assert len(rows) == 2
    assert rows[0].entry_count == 2
    assert rows[1].entry_count == 2


def test_backfill_datasheet_structured_specs_uses_ollama_fallback_when_enabled(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("TBMT_DATASHEET_STRUCTURED_SPECS_OLLAMA_ENABLED", "true")
    monkeypatch.setenv("TBMT_OLLAMA_MODEL", "qwen3:4b")

    raw_text = "Sony professional display brochure with flattened specs"
    from src.services.datasheet_structured_specs import build_structured_specs_content_hash

    legacy_hash = build_structured_specs_content_hash(raw_text)
    ollama_hash = build_structured_specs_content_hash(
        raw_text,
        extraction_profile="rule+ollama",
    )

    class _FakeExtractor:
        content_hash_profile = "rule+ollama"

        def should_attempt(self, *, datasheet_content, rule_entries):  # noqa: ANN001
            return True

        def extract(self, *, datasheet_content, rule_entries=None, max_items=32):  # noqa: ANN001
            return StructuredDatasheetSpecExtractionOutcome(
                entries=(
                    StructuredDatasheetSpecEntry(
                        label="Brightness",
                        value="500 nits",
                        normalized_label="brightness",
                    ),
                    StructuredDatasheetSpecEntry(
                        label="Resolution",
                        value="3840 x 2160 pixels",
                        normalized_label="resolution",
                    ),
                ),
                source="ollama",
                ollama_attempted=True,
                ollama_applied=True,
            )

    monkeypatch.setattr(
        "src.services.datasheet_structured_specs_ollama.build_ollama_datasheet_structured_specs_extractor",
        lambda **kwargs: _FakeExtractor(),
    )

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_datasheet_metadata(
            [
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec A",
                    model_hint="A",
                    source_kind="vendor_catalog",
                ),
            ]
        )
        repo.upsert_datasheet_text_cache(
            [
                DatasheetTextCacheInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    raw_text=raw_text,
                ),
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    entry_count=1,
                    specs_json='[{"label":"Brightness","value":"500 nits","normalized_label":"brightness"}]',
                    source_kind="backfill_raw_text",
                    content_hash=legacy_hash,
                )
            ]
        )

    result = backfill_datasheet_structured_specs()

    assert result["processed_urls"] == 1
    assert result["skipped_unchanged"] == 0
    assert result["structured_written"] == 1
    assert result["ollama_candidate_urls"] == 1
    assert result["ollama_requests"] == 1
    assert result["ollama_applied"] == 1
    assert result["ollama_failures"] == 0

    with session_factory() as session:
        row = session.execute(select(DatasheetStructuredSpec)).scalar_one()

    assert row.content_hash == ollama_hash
    assert row.entry_count == 2


def test_backfill_datasheet_normalized_specs_uses_structured_specs_and_skips_unchanged(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / "catalog.db"

    monkeypatch.setenv("TBMT_DATABASE_URL", f"sqlite+pysqlite:///{database_path.as_posix()}")

    structured_specs = [
        {"label": "Display diagonal", "value": '68.6 cm (27")', "normalized_label": "display_diagonal"},
        {"label": "Display resolution", "value": "3840 x 2160 pixels", "normalized_label": "display_resolution"},
        {"label": "Brightness", "value": "350 cd/m²", "normalized_label": "brightness"},
        {"label": "HDMI ports quantity", "value": "2", "normalized_label": "hdmi_ports_quantity"},
    ]

    from src.services.datasheet_normalized_specs import (
        build_normalized_specs_content_hash,
        extract_normalized_datasheet_specs,
        serialize_normalized_datasheet_specs,
    )
    norm_hash = build_normalized_specs_content_hash(product_type="Monitor", structured_specs=structured_specs)
    normalized_entries = extract_normalized_datasheet_specs(product_type="Monitor", structured_specs=structured_specs)

    engine = build_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    from src.db.session import init_db

    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        repo.upsert_datasheet_metadata(
            [
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec A",
                    model_hint="A",
                    source_kind="vendor_catalog",
                ),
                DatasheetMetadataInsertData(
                    datasheet_url="https://example.com/spec-b.pdf",
                    product_type="Monitor",
                    supplier="Sony",
                    product_name="Spec B",
                    model_hint="B",
                    source_kind="vendor_catalog",
                ),
            ]
        )
        repo.upsert_datasheet_structured_specs(
            [
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    entry_count=len(structured_specs),
                    specs_json=json.dumps(structured_specs, ensure_ascii=True, separators=(",", ":")),
                    source_kind="backfill_raw_text",
                    content_hash="legacy-hash-a",
                ),
                DatasheetStructuredSpecInsertData(
                    datasheet_url="https://example.com/spec-b.pdf",
                    product_type="Monitor",
                    entry_count=len(structured_specs),
                    specs_json=json.dumps(structured_specs, ensure_ascii=True, separators=(",", ":")),
                    source_kind="backfill_raw_text",
                    content_hash="legacy-hash-b",
                ),
            ]
        )
        repo.upsert_datasheet_normalized_specs(
            [
                DatasheetNormalizedSpecInsertData(
                    datasheet_url="https://example.com/spec-a.pdf",
                    product_type="Monitor",
                    entry_count=len(normalized_entries),
                    specs_json=serialize_normalized_datasheet_specs(normalized_entries),
                    source_kind="backfill_structured_specs",
                    content_hash=norm_hash,
                )
            ]
        )

    result = backfill_datasheet_normalized_specs()

    assert result["total_urls"] == 2
    assert result["candidate_urls"] == 2
    assert result["processed_urls"] == 2
    assert result["skipped_unchanged"] == 1
    assert result["normalized_written"] == 1

    with session_factory() as session:
        rows = session.execute(select(DatasheetNormalizedSpec).order_by(DatasheetNormalizedSpec.datasheet_url.asc())).scalars().all()

    assert len(rows) == 2
    assert rows[0].entry_count > 0
    assert rows[1].entry_count > 0
