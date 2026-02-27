from __future__ import annotations

import io
import json

from src.services.logging_service import setup_logger


class _TtyStringIO(io.StringIO):
    def __init__(self, tty: bool) -> None:
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def test_setup_logger_auto_uses_json_for_non_tty_stream() -> None:
    stream = _TtyStringIO(tty=False)
    logger = setup_logger("INFO", log_format="auto", stream=stream)

    logger.info("crawl_start", extra={"event": "crawl_start", "keyword": "camera"})

    payload = json.loads(stream.getvalue().strip())
    assert payload["event"] == "crawl_start"
    assert payload["message"] == "crawl_start"
    assert payload["keyword"] == "camera"


def test_setup_logger_auto_uses_pretty_format_for_tty_stream(monkeypatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    stream = _TtyStringIO(tty=True)
    logger = setup_logger("INFO", log_format="auto", stream=stream)

    logger.info("crawl_start", extra={"event": "crawl_start", "keyword": "camera"})

    line = stream.getvalue().strip()
    assert line.startswith("[")
    assert "INFO" in line
    assert "crawl_start" in line
    assert "keyword=camera" in line


def test_json_formatter_keeps_extra_request_field() -> None:
    stream = _TtyStringIO(tty=False)
    logger = setup_logger("INFO", log_format="json", stream=stream)

    logger.info(
        "api_access_log",
        extra={
            "event": "api_access_log",
            "request": "GET /health HTTP/1.1",
            "client": "127.0.0.1",
        },
    )

    payload = json.loads(stream.getvalue().strip())
    assert payload["event"] == "api_access_log"
    assert payload["message"] == "api_access_log"
    assert payload["request"] == "GET /health HTTP/1.1"
    assert payload["client"] == "127.0.0.1"
