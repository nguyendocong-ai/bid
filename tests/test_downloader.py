from __future__ import annotations

import urllib.error

import pytest

from src.files.downloader import FileDownloadError, FileDownloader


class _FakeLogger:
    def info(self, *args, **kwargs):
        return None


class _CapturingLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def info(self, *args, **kwargs):
        self.calls.append((args, kwargs))


class _FakeResponse:
    def __init__(self, body: bytes, headers: dict[str, str]) -> None:
        self._body = body
        self._offset = 0
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None

    def read(self, chunk_size: int) -> bytes:
        if self._offset >= len(self._body):
            return b""
        if chunk_size <= 0:
            chunk = self._body[self._offset :]
            self._offset = len(self._body)
            return chunk
        end = min(self._offset + chunk_size, len(self._body))
        chunk = self._body[self._offset : end]
        self._offset = end
        return chunk


def _http_error(url: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url=url, code=403, msg="Forbidden", hdrs=None, fp=None)


def test_download_falls_back_to_public_endpoint_on_same_host(monkeypatch, tmp_path) -> None:
    source_url = "https://muasamcong.mpi.gov.vn/api/file/download?fileId=abc123"
    fallback_url = "https://muasamcong.mpi.gov.vn/api/download/file/browser/public?fileId=abc123"
    called_urls: list[str] = []

    def fake_urlopen(request, timeout, **_kwargs):  # noqa: ANN001
        called_urls.append(request.full_url)
        if request.full_url == fallback_url:
            return _FakeResponse(
                body=b"%PDF-1.4",
                headers={
                    "Content-Length": "8",
                    "Content-Type": "application/pdf",
                    "Content-Disposition": "attachment; filename*=UTF-8''spec.pdf",
                },
            )
        raise _http_error(request.full_url)

    monkeypatch.setattr("src.files.downloader.urllib.request.urlopen", fake_urlopen)
    downloader = FileDownloader(
        target_dir=tmp_path,
        max_file_size_bytes=1024,
        timeout_seconds=5,
        logger=_FakeLogger(),
        origin_url="https://muasamcong.mpi.gov.vn",
    )

    downloaded = downloader.download(source_url)

    assert called_urls == [source_url, fallback_url]
    assert downloaded.url == fallback_url
    assert downloaded.path.name == "spec.pdf"
    assert downloaded.path.read_bytes() == b"%PDF-1.4"


def test_download_uses_proxy_public_endpoint_with_browser_headers(monkeypatch, tmp_path) -> None:
    source_url = "https://muasamcong.mpi.gov.vn/api/file/download?fileId=xyz789"
    proxy_url = "http://localhost:1234/api/download/file/browser/public?fileId=xyz789"
    calls: list[tuple[str, dict[str, str]]] = []

    def fake_urlopen(request, timeout, **_kwargs):  # noqa: ANN001
        headers = {key.lower(): value for key, value in request.header_items()}
        calls.append((request.full_url, headers))
        if request.full_url == proxy_url:
            return _FakeResponse(
                body=b"abcdef",
                headers={
                    "Content-Length": "6",
                    "Content-Type": "application/octet-stream",
                    "Content-Disposition": 'attachment; filename="chapter-v.doc"',
                },
            )
        raise _http_error(request.full_url)

    monkeypatch.setattr("src.files.downloader.urllib.request.urlopen", fake_urlopen)
    downloader = FileDownloader(
        target_dir=tmp_path,
        max_file_size_bytes=1024,
        timeout_seconds=5,
        logger=_FakeLogger(),
        origin_url="https://muasamcong.mpi.gov.vn",
        download_proxy_base_url="http://localhost:1234",
    )

    downloaded = downloader.download(source_url)

    assert calls[0][0] == proxy_url
    assert calls[0][1]["origin"] == "http://localhost:1234"
    assert calls[0][1]["referer"] == "http://localhost:1234/"
    assert "mozilla/5.0" in calls[0][1]["user-agent"].lower()
    assert downloaded.url == proxy_url
    assert downloaded.path.name == "chapter-v.doc"


def test_download_uses_system_trust_context_for_https(monkeypatch, tmp_path) -> None:
    source_url = "https://example.com/spec.pdf"
    ssl_context = object()
    contexts: list[object | None] = []

    def fake_urlopen(request, timeout, context=None):  # noqa: ANN001
        contexts.append(context)
        return _FakeResponse(
            body=b"%PDF-1.4",
            headers={
                "Content-Length": "8",
                "Content-Type": "application/pdf",
                "Content-Disposition": 'attachment; filename="spec.pdf"',
            },
        )

    monkeypatch.setattr("src.files.downloader._build_urlopen_ssl_context", lambda _url: ssl_context)
    monkeypatch.setattr("src.files.downloader.urllib.request.urlopen", fake_urlopen)
    downloader = FileDownloader(
        target_dir=tmp_path,
        max_file_size_bytes=1024,
        timeout_seconds=5,
        logger=_FakeLogger(),
    )

    downloaded = downloader.download(source_url)

    assert contexts == [ssl_context]
    assert downloaded.path.name == "spec.pdf"


def test_download_rejects_pdf_url_with_html_content_type(monkeypatch, tmp_path) -> None:
    source_url = "https://example.com/spec.pdf"
    logger = _CapturingLogger()

    def fake_urlopen(request, timeout, **_kwargs):  # noqa: ANN001
        return _FakeResponse(
            body=b"<html><body>blocked</body></html>",
            headers={
                "Content-Length": "33",
                "Content-Type": "text/html; charset=utf-8",
                "Content-Disposition": 'attachment; filename="spec.pdf"',
            },
        )

    monkeypatch.setattr("src.files.downloader.urllib.request.urlopen", fake_urlopen)
    downloader = FileDownloader(
        target_dir=tmp_path,
        max_file_size_bytes=1024,
        timeout_seconds=5,
        logger=logger,
    )

    with pytest.raises(FileDownloadError, match="Unexpected content-type for PDF"):
        downloader.download(source_url)
    assert logger.calls
    assert logger.calls[0][1]["extra"]["resolved_filename"] == "spec.pdf"
    assert "filename" not in logger.calls[0][1]["extra"]
    assert not list(tmp_path.glob("*.pdf"))


def test_download_rejects_pdf_url_with_invalid_signature(monkeypatch, tmp_path) -> None:
    source_url = "https://example.com/spec.pdf"

    def fake_urlopen(request, timeout, **_kwargs):  # noqa: ANN001
        return _FakeResponse(
            body=b"NOT_A_PDF_CONTENT",
            headers={
                "Content-Length": "17",
                "Content-Type": "application/pdf",
                "Content-Disposition": 'attachment; filename="spec.pdf"',
            },
        )

    monkeypatch.setattr("src.files.downloader.urllib.request.urlopen", fake_urlopen)
    downloader = FileDownloader(
        target_dir=tmp_path,
        max_file_size_bytes=1024,
        timeout_seconds=5,
        logger=_FakeLogger(),
    )

    with pytest.raises(FileDownloadError, match="Invalid PDF signature"):
        downloader.download(source_url)
    assert not list(tmp_path.glob("*.pdf"))


def test_download_allows_missing_logger(monkeypatch, tmp_path) -> None:
    source_url = "https://example.com/spec.pdf"

    def fake_urlopen(request, timeout, **_kwargs):  # noqa: ANN001
        return _FakeResponse(
            body=b"%PDF-1.4",
            headers={
                "Content-Length": "8",
                "Content-Type": "application/pdf",
                "Content-Disposition": 'attachment; filename="spec.pdf"',
            },
        )

    monkeypatch.setattr("src.files.downloader.urllib.request.urlopen", fake_urlopen)
    downloader = FileDownloader(
        target_dir=tmp_path,
        max_file_size_bytes=1024,
        timeout_seconds=5,
        logger=None,
    )

    downloaded = downloader.download(source_url)

    assert downloaded.path.name == "spec.pdf"
    assert downloaded.path.read_bytes() == b"%PDF-1.4"


def test_download_scopes_generic_path_filenames_by_query_to_avoid_collisions(monkeypatch, tmp_path) -> None:
    calls: list[str] = []

    def fake_urlopen(request, timeout, **_kwargs):  # noqa: ANN001
        calls.append(request.full_url)
        return _FakeResponse(
            body=b"%PDF-1.4",
            headers={
                "Content-Length": "8",
                "Content-Type": "application/pdf",
            },
        )

    monkeypatch.setattr("src.files.downloader.urllib.request.urlopen", fake_urlopen)
    downloader = FileDownloader(
        target_dir=tmp_path,
        max_file_size_bytes=1024,
        timeout_seconds=5,
        logger=_FakeLogger(),
    )

    first = downloader.download("https://icecat.biz/rest/product-pdf?productId=119172488&lang=en")
    second = downloader.download("https://icecat.biz/rest/product-pdf?productId=121686358&lang=en")

    assert first.path.name.endswith(".pdf")
    assert second.path.name.endswith(".pdf")
    assert first.path.name != second.path.name
    assert first.path.name.startswith("product-pdf-")
    assert second.path.name.startswith("product-pdf-")
