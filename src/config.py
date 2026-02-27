from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _as_bool(value: str, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _as_int(value: str, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    base_url: str
    search_keyword: str
    database_url: str
    download_dir: Path
    headless: bool
    timeout_ms: int
    max_attachment_size_mb: int
    max_results: int
    max_tbmt_per_run: int
    locale: str
    timezone_id: str
    min_action_delay_ms: int
    max_action_delay_ms: int
    min_tbmt_page_delay_ms: int
    max_tbmt_page_delay_ms: int
    log_level: str
    log_format: str
    web_search_enabled: bool
    api_host: str
    api_port: int
    api_default_page_size: int
    api_max_page_size: int

    @classmethod
    def from_env(cls) -> "Settings":
        max_results = _as_int(os.getenv("TBMT_MAX_RESULTS"), 200)
        return cls(
            base_url=os.getenv("TBMT_BASE_URL", "https://muasamcong.mpi.gov.vn"),
            search_keyword=os.getenv("TBMT_SEARCH_KEYWORD", "camera"),
            database_url=os.getenv("TBMT_DATABASE_URL", "sqlite:///./tbmt_hardware.db"),
            download_dir=Path(os.getenv("TBMT_DOWNLOAD_DIR", "./tmp/downloads")),
            headless=_as_bool(os.getenv("TBMT_HEADLESS"), True),
            timeout_ms=_as_int(os.getenv("TBMT_TIMEOUT_MS"), 30000),
            max_attachment_size_mb=_as_int(os.getenv("TBMT_MAX_ATTACHMENT_SIZE_MB"), 30),
            max_results=max_results,
            max_tbmt_per_run=_as_int(os.getenv("TBMT_MAX_TBMT_PER_RUN"), max_results),
            locale=os.getenv("TBMT_LOCALE", "vi-VN"),
            timezone_id=os.getenv("TBMT_TIMEZONE_ID", "Asia/Ho_Chi_Minh"),
            min_action_delay_ms=_as_int(os.getenv("TBMT_MIN_ACTION_DELAY_MS"), 200),
            max_action_delay_ms=_as_int(os.getenv("TBMT_MAX_ACTION_DELAY_MS"), 900),
            min_tbmt_page_delay_ms=_as_int(os.getenv("TBMT_MIN_PAGE_DELAY_MS"), 1000),
            max_tbmt_page_delay_ms=_as_int(os.getenv("TBMT_MAX_PAGE_DELAY_MS"), 2500),
            log_level=os.getenv("TBMT_LOG_LEVEL", "INFO").upper(),
            log_format=os.getenv("TBMT_LOG_FORMAT", "auto").lower(),
            web_search_enabled=_as_bool(os.getenv("TBMT_WEB_SEARCH_ENABLED"), True),
            api_host=os.getenv("TBMT_API_HOST", "127.0.0.1"),
            api_port=_as_int(os.getenv("TBMT_API_PORT"), 8080),
            api_default_page_size=_as_int(os.getenv("TBMT_API_DEFAULT_PAGE_SIZE"), 20),
            api_max_page_size=_as_int(os.getenv("TBMT_API_MAX_PAGE_SIZE"), 100),
        )

    @property
    def max_attachment_size_bytes(self) -> int:
        return self.max_attachment_size_mb * 1024 * 1024
