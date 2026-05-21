from __future__ import annotations

import hashlib
import mimetypes
import re
import ssl
import urllib.parse
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from ipaddress import ip_address
from pathlib import Path


@dataclass(frozen=True)
class DownloadedFile:
    path: Path
    url: str
    size_bytes: int


class FileDownloadError(RuntimeError):
    """Raised when file download fails."""


_DEFAULT_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
)
_CONTENT_TYPE_TO_EXTENSION = {
    "application/msword": ".doc",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
}
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_FILENAME_STAR_PATTERN = re.compile(r"filename\*\s*=\s*([^;]+)", re.IGNORECASE)
_FILENAME_PATTERN = re.compile(
    r'filename\s*=\s*"(?P<quoted>[^"]+)"|filename\s*=\s*(?P<plain>[^;]+)',
    re.IGNORECASE,
)
_PDF_SIGNATURE = b"%PDF-"
_NON_PDF_CONTENT_TYPE_HINTS = (
    "text/html",
    "text/plain",
    "text/xml",
    "application/json",
    "application/javascript",
    "application/xml",
)


class FileDownloader:
    def __init__(
        self,
        target_dir: Path,
        max_file_size_bytes: int,
        timeout_seconds: int,
        logger,
        origin_url: str | None = None,
        referer_url: str | None = None,
        download_proxy_base_url: str | None = None,
    ) -> None:
        self._target_dir = target_dir
        self._max_file_size_bytes = max_file_size_bytes
        self._timeout_seconds = timeout_seconds
        self._logger = logger
        self._origin_url = (origin_url or "").strip() or None
        self._referer_url = (referer_url or "").strip() or (
            f"{self._origin_url.rstrip('/')}/" if self._origin_url else None
        )
        self._download_proxy_base_url = (download_proxy_base_url or "").strip() or None
        self._target_dir.mkdir(parents=True, exist_ok=True)

    def _log_info(self, event: str, *, extra: dict[str, object]) -> None:
        if self._logger is None:
            return
        log_method = getattr(self._logger, "info", None)
        if callable(log_method):
            log_method(event, extra=extra)

    def download(self, url: str) -> DownloadedFile:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise FileDownloadError(f"Unsupported URL scheme: {parsed.scheme}")

        errors: list[str] = []
        for candidate_url in self._build_candidate_urls(url):
            try:
                return self._download_one(source_url=url, download_url=candidate_url)
            except FileDownloadError as exc:
                errors.append(str(exc))

        joined_errors = " | ".join(errors) if errors else "unknown error"
        raise FileDownloadError(f"Download failed for {url}: {joined_errors}")

    def _download_one(self, source_url: str, download_url: str) -> DownloadedFile:
        parsed = urllib.parse.urlparse(download_url)
        request = urllib.request.Request(download_url, headers=self._build_headers(download_url))
        target_path: Path | None = None
        temporary_path: Path | None = None
        total = 0
        content_type = ""
        pdf_expected = False

        try:
            ssl_context = _build_urlopen_ssl_context(download_url)
            if ssl_context is None:
                response_handle = urllib.request.urlopen(request, timeout=self._timeout_seconds)
            else:
                try:
                    response_handle = urllib.request.urlopen(
                        request,
                        timeout=self._timeout_seconds,
                        context=ssl_context,
                    )
                except RecursionError:
                    response_handle = urllib.request.urlopen(request, timeout=self._timeout_seconds)
            with response_handle as response:
                content_length = response.headers.get("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > self._max_file_size_bytes:
                            raise FileDownloadError(f"File too large: {content_length} bytes")
                    except ValueError:
                        pass

                filename = self._resolve_filename(parsed, response.headers)
                content_type = self._normalize_content_type(response.headers.get("Content-Type"))
                pdf_expected = self._is_pdf_expected(download_url=download_url, filename=filename, content_type=content_type)
                if pdf_expected and self._is_non_pdf_content_type(content_type):
                    self._log_info(
                        "file_download_rejected_non_pdf_content_type",
                        extra={
                            "event": "file_download_rejected_non_pdf_content_type",
                            "source_url": source_url,
                            "download_url": download_url,
                            "resolved_filename": filename,
                            "content_type": content_type,
                        },
                    )
                    raise FileDownloadError(f"Unexpected content-type for PDF: {content_type or 'unknown'}")
                target_path = self._target_dir / filename
                temporary_path = self._target_dir / f".{target_path.name}.part"
                with temporary_path.open("wb") as handle:
                    while True:
                        chunk = response.read(64 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > self._max_file_size_bytes:
                            raise FileDownloadError("File exceeded max allowed size during streaming")
                        handle.write(chunk)

                if pdf_expected:
                    if not self._has_pdf_signature(temporary_path):
                        signature_preview = self._read_signature_preview(temporary_path)
                        self._log_info(
                            "file_download_rejected_invalid_pdf_signature",
                            extra={
                                "event": "file_download_rejected_invalid_pdf_signature",
                                "source_url": source_url,
                                "download_url": download_url,
                                "resolved_filename": filename,
                                "content_type": content_type or "unknown",
                                "signature_preview": signature_preview,
                            },
                        )
                        raise FileDownloadError(
                            f"Invalid PDF signature: first_bytes={signature_preview or 'empty'}"
                        )

                if target_path.exists():
                    target_path.unlink(missing_ok=True)
                temporary_path.replace(target_path)
        except Exception as exc:
            if temporary_path and temporary_path.exists():
                temporary_path.unlink(missing_ok=True)
            raise FileDownloadError(f"{download_url}: {exc}") from exc

        if target_path is None:
            raise FileDownloadError(f"{download_url}: unable to resolve target path")

        self._log_info(
            "file_downloaded",
            extra={
                "event": "file_downloaded",
                "source_url": source_url,
                "download_url": download_url,
                "path": str(target_path),
                "size_bytes": total,
            },
        )
        return DownloadedFile(path=target_path, url=download_url, size_bytes=total)

    def _build_headers(self, download_url: str) -> dict[str, str]:
        parsed = urllib.parse.urlparse(download_url)
        download_origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else None
        if self._is_local_proxy_url(parsed):
            origin = download_origin
            referer = f"{download_origin.rstrip('/')}/" if download_origin else None
        else:
            origin = self._origin_url or download_origin
            referer = self._referer_url or (f"{origin.rstrip('/')}/" if origin else None)
        headers = {
            "User-Agent": _DEFAULT_BROWSER_USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        if origin:
            headers["Origin"] = origin
        if referer:
            headers["Referer"] = referer
        return headers

    @staticmethod
    def _is_local_proxy_url(parsed_url: urllib.parse.ParseResult) -> bool:
        hostname = (parsed_url.hostname or "").strip().lower()
        if not hostname:
            return False
        if hostname == "localhost":
            return True
        try:
            return ip_address(hostname).is_loopback
        except ValueError:
            return False

    def _build_candidate_urls(self, source_url: str) -> list[str]:
        source_parsed = urllib.parse.urlparse(source_url)
        file_id = self._extract_file_id(source_parsed)
        candidates: list[str] = []

        if self._download_proxy_base_url:
            if file_id:
                candidates.append(self._build_public_download_url(self._download_proxy_base_url, file_id))
            candidates.append(self._rewrite_url_base(source_url, self._download_proxy_base_url))

        candidates.append(source_url)
        if file_id:
            source_base = f"{source_parsed.scheme}://{source_parsed.netloc}"
            candidates.append(self._build_public_download_url(source_base, file_id))

        deduped: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            deduped.append(candidate)
        return deduped

    @staticmethod
    def _rewrite_url_base(source_url: str, base_url: str) -> str:
        source_parsed = urllib.parse.urlparse(source_url)
        base_parsed = urllib.parse.urlparse(base_url)
        if not base_parsed.scheme or not base_parsed.netloc:
            return source_url
        base_path = base_parsed.path.rstrip("/")
        source_path = source_parsed.path or "/"
        rewritten_path = f"{base_path}{source_path}" if base_path else source_path
        return urllib.parse.urlunparse(
            (
                base_parsed.scheme,
                base_parsed.netloc,
                rewritten_path,
                "",
                source_parsed.query,
                "",
            )
        )

    @staticmethod
    def _build_public_download_url(base_url: str, file_id: str) -> str:
        base_parsed = urllib.parse.urlparse(base_url)
        if not base_parsed.scheme or not base_parsed.netloc:
            return ""
        base_path = base_parsed.path.rstrip("/")
        endpoint_path = f"{base_path}/api/download/file/browser/public" if base_path else "/api/download/file/browser/public"
        query = urllib.parse.urlencode({"fileId": file_id})
        return urllib.parse.urlunparse((base_parsed.scheme, base_parsed.netloc, endpoint_path, "", query, ""))

    @staticmethod
    def _extract_file_id(parsed_url: urllib.parse.ParseResult) -> str | None:
        query = urllib.parse.parse_qs(parsed_url.query)
        for key in ("fileId", "fileid", "id"):
            values = query.get(key)
            if values and values[0].strip():
                return values[0].strip()
        return None

    def _resolve_filename(self, parsed_url: urllib.parse.ParseResult, headers) -> str:
        for source, raw_candidate in (
            ("content_disposition", self._extract_filename_from_content_disposition(headers.get("Content-Disposition"))),
            ("query", self._extract_filename_from_query(parsed_url)),
            ("path", urllib.parse.unquote(Path(parsed_url.path).name.strip())),
        ):
            filename = self._sanitize_filename(raw_candidate)
            if not filename:
                continue
            if not Path(filename).suffix:
                extension = self._guess_extension(headers)
                if extension:
                    filename = f"{filename}{extension}"
            return self._scope_filename_by_url(filename, parsed_url, source=source)

        file_id = self._extract_file_id(parsed_url)
        fallback_stem = f"attachment-{file_id}" if file_id else "attachment"
        extension = self._guess_extension(headers) or ".bin"
        return self._scope_filename_by_url(
            f"{fallback_stem}{extension}",
            parsed_url,
            source="fallback",
        )

    @staticmethod
    def _scope_filename_by_url(filename: str, parsed_url: urllib.parse.ParseResult, *, source: str) -> str:
        cleaned = FileDownloader._sanitize_filename(filename) or "attachment.bin"
        query = (parsed_url.query or "").strip()
        if source == "content_disposition":
            return cleaned
        if source == "query":
            return cleaned
        file_id = FileDownloader._extract_file_id(parsed_url)
        if source == "fallback" and file_id:
            return cleaned
        if not query:
            return cleaned

        suffix = Path(cleaned).suffix
        stem = Path(cleaned).stem or "attachment"
        fingerprint = hashlib.sha1(parsed_url.geturl().encode("utf-8")).hexdigest()[:10]
        scoped = f"{stem}-{fingerprint}{suffix}"
        return FileDownloader._sanitize_filename(scoped) or cleaned

    @staticmethod
    def _extract_filename_from_query(parsed_url: urllib.parse.ParseResult) -> str | None:
        query = urllib.parse.parse_qs(parsed_url.query)
        for key in ("fileName", "filename", "name", "file"):
            values = query.get(key) or query.get(key.lower())
            if values and values[0].strip():
                return urllib.parse.unquote(values[0].strip())
        return None

    @staticmethod
    def _extract_filename_from_content_disposition(header_value: str | None) -> str | None:
        if not header_value:
            return None
        star_match = _FILENAME_STAR_PATTERN.search(header_value)
        if star_match:
            raw_value = star_match.group(1).strip().strip('"')
            encoded_part = raw_value.split("''", 1)[1] if "''" in raw_value else raw_value
            decoded = urllib.parse.unquote(encoded_part)
            if decoded:
                return decoded

        direct_match = _FILENAME_PATTERN.search(header_value)
        if not direct_match:
            return None
        raw_name = (direct_match.group("quoted") or direct_match.group("plain") or "").strip().strip('"')
        if not raw_name:
            return None
        return urllib.parse.unquote(raw_name)

    @staticmethod
    def _sanitize_filename(filename: str | None) -> str | None:
        if not filename:
            return None
        cleaned = Path(filename).name.strip().strip(".")
        if not cleaned:
            return None
        cleaned = _INVALID_FILENAME_CHARS.sub("_", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            return None
        return cleaned[:180]

    @staticmethod
    def _guess_extension(headers) -> str:
        content_type = (headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if not content_type:
            return ""
        if content_type in _CONTENT_TYPE_TO_EXTENSION:
            return _CONTENT_TYPE_TO_EXTENSION[content_type]
        guessed = mimetypes.guess_extension(content_type) or ""
        if guessed == ".jpe":
            return ".jpg"
        return guessed

    @staticmethod
    def _normalize_content_type(value: str | None) -> str:
        return (value or "").split(";", 1)[0].strip().lower()

    @staticmethod
    def _is_non_pdf_content_type(content_type: str) -> bool:
        lowered = (content_type or "").lower()
        if not lowered:
            return False
        return any(lowered.startswith(prefix) for prefix in _NON_PDF_CONTENT_TYPE_HINTS)

    @staticmethod
    def _is_pdf_expected(*, download_url: str, filename: str, content_type: str) -> bool:
        lowered_url = (download_url or "").lower()
        lowered_name = (filename or "").lower()
        lowered_type = (content_type or "").lower()
        if lowered_type == "application/pdf":
            return True
        if lowered_url.endswith(".pdf") or ".pdf?" in lowered_url:
            return True
        return lowered_name.endswith(".pdf")

    @staticmethod
    def _has_pdf_signature(path: Path) -> bool:
        try:
            with path.open("rb") as handle:
                prefix = handle.read(len(_PDF_SIGNATURE))
        except OSError:
            return False
        return prefix.startswith(_PDF_SIGNATURE)

    @staticmethod
    def _read_signature_preview(path: Path) -> str:
        try:
            with path.open("rb") as handle:
                prefix = handle.read(8)
        except OSError:
            return ""
        if not prefix:
            return ""
        return prefix.hex()


def _build_urlopen_ssl_context(download_url: str) -> ssl.SSLContext | None:
    parsed = urllib.parse.urlparse(download_url)
    if parsed.scheme != "https":
        return None
    return _get_system_trust_ssl_context()


@lru_cache(maxsize=1)
def _get_system_trust_ssl_context() -> ssl.SSLContext | None:
    try:
        import truststore
    except Exception:
        return None
    try:
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return None
