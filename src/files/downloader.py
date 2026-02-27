from __future__ import annotations

import mimetypes
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DownloadedFile:
    path: Path
    url: str
    size_bytes: int


class FileDownloadError(RuntimeError):
    """Raised when file download fails."""


class FileDownloader:
    def __init__(self, target_dir: Path, max_file_size_bytes: int, timeout_seconds: int, logger) -> None:
        self._target_dir = target_dir
        self._max_file_size_bytes = max_file_size_bytes
        self._timeout_seconds = timeout_seconds
        self._logger = logger
        self._target_dir.mkdir(parents=True, exist_ok=True)

    def download(self, url: str) -> DownloadedFile:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise FileDownloadError(f"Unsupported URL scheme: {parsed.scheme}")

        filename = self._resolve_filename(parsed)
        target_path = self._target_dir / filename
        request = urllib.request.Request(url, headers={"User-Agent": "tbmt-hardware-crawler/1.0"})

        try:
            with urllib.request.urlopen(request, timeout=self._timeout_seconds) as response:
                content_length = response.headers.get("Content-Length")
                if content_length and int(content_length) > self._max_file_size_bytes:
                    raise FileDownloadError(f"File too large: {content_length} bytes")

                total = 0
                with target_path.open("wb") as handle:
                    while True:
                        chunk = response.read(64 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > self._max_file_size_bytes:
                            raise FileDownloadError("File exceeded max allowed size during streaming")
                        handle.write(chunk)

            self._logger.info(
                "file_downloaded",
                extra={"event": "file_downloaded", "url": url, "path": str(target_path), "size_bytes": total},
            )
            return DownloadedFile(path=target_path, url=url, size_bytes=total)
        except Exception as exc:
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            raise FileDownloadError(f"Download failed for {url}: {exc}") from exc

    @staticmethod
    def _resolve_filename(parsed_url: urllib.parse.ParseResult) -> str:
        name = Path(parsed_url.path).name.strip()
        if name:
            return name
        guessed = mimetypes.guess_extension(parsed_url.path or "") or ".bin"
        return f"attachment{guessed}"
