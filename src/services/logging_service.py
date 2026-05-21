from __future__ import annotations

import json
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, TextIO


_ANSI_RESET = "\x1b[0m"
_ANSI_DIM = "\x1b[90m"
_ANSI_CYAN = "\x1b[36m"
_LEVEL_COLORS = {
    "DEBUG": "\x1b[34m",
    "INFO": "\x1b[32m",
    "WARNING": "\x1b[33m",
    "ERROR": "\x1b[31m",
    "CRITICAL": "\x1b[35m",
}
_BASE_LOG_RECORD_ATTRS = frozenset(
    logging.LogRecord(name="base", level=logging.INFO, pathname="", lineno=0, msg="", args=(), exc_info=None).__dict__.keys()
)


def _extract_extra_fields(record: logging.LogRecord) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key, value in record.__dict__.items():
        if key.startswith("_"):
            continue
        if key in _BASE_LOG_RECORD_ATTRS:
            continue
        payload[key] = value
    return payload


def _serialize_value(value: Any) -> str:
    if isinstance(value, str):
        if not value:
            return '""'
        if any(char.isspace() for char in value):
            return json.dumps(value, ensure_ascii=True)
        return value
    if isinstance(value, (int, float, bool)) or value is None:
        return str(value)
    return json.dumps(value, ensure_ascii=True, default=str)


def _normalize_log_format(log_format: str | None) -> str:
    normalized = (log_format or "auto").strip().lower()
    if normalized in {"pretty", "human"}:
        return "pretty"
    if normalized in {"json", "auto"}:
        return normalized
    return "auto"


def _is_tty(stream: TextIO) -> bool:
    isatty = getattr(stream, "isatty", None)
    return bool(callable(isatty) and isatty())


def _supports_color(stream: TextIO) -> bool:
    if os.getenv("NO_COLOR"):
        return False
    return _is_tty(stream)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        extras = _extract_extra_fields(record)
        detail_message = extras.pop("message", None)
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            "event": extras.pop("event", "log"),
        }
        if detail_message is not None and detail_message != payload["message"]:
            payload["detail"] = detail_message
        for key in sorted(extras):
            value = extras[key]
            payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=True, default=str)


class PrettyFormatter(logging.Formatter):
    def __init__(self, *, use_color: bool) -> None:
        super().__init__()
        self._use_color = use_color

    def _format_level(self, level_name: str) -> str:
        padded = f"{level_name:<8}"
        if not self._use_color:
            return padded
        color = _LEVEL_COLORS.get(level_name, "")
        return f"{color}{padded}{_ANSI_RESET}" if color else padded

    def _format_timestamp(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        if not self._use_color:
            return f"[{timestamp}]"
        return f"{_ANSI_DIM}[{timestamp}]{_ANSI_RESET}"

    def _format_event(self, event: str) -> str:
        if not self._use_color:
            return event
        return f"{_ANSI_CYAN}{event}{_ANSI_RESET}"

    def format(self, record: logging.LogRecord) -> str:
        extras = _extract_extra_fields(record)
        event = str(extras.pop("event", record.getMessage()))
        detail_message = extras.pop("message", None)
        fields: list[str] = []
        if detail_message is not None and detail_message != record.getMessage():
            fields.append(f"detail={_serialize_value(detail_message)}")
        for key in sorted(extras):
            fields.append(f"{key}={_serialize_value(extras[key])}")
        if record.exc_info:
            fields.append(f"exception={_serialize_value(self.formatException(record.exc_info))}")
        line = f"{self._format_timestamp(record)} {self._format_level(record.levelname)} {self._format_event(event)}"
        if fields:
            line = f"{line} | {' '.join(fields)}"
        return line


def setup_logger(
    level: str,
    log_format: str = "auto",
    stream: TextIO | None = None,
    *,
    log_file: str | os.PathLike[str] | None = None,
    file_max_bytes: int = 10 * 1024 * 1024,
    file_backup_count: int = 5,
) -> logging.Logger:
    logger = logging.getLogger("tbmt_hardware")
    logger.setLevel(level.upper())
    logger.handlers.clear()
    stream_handler = logging.StreamHandler(stream=stream)
    normalized_format = _normalize_log_format(log_format)
    effective_format = normalized_format
    if normalized_format == "auto":
        effective_format = "pretty" if _is_tty(stream_handler.stream) else "json"
    if effective_format == "pretty":
        stream_handler.setFormatter(PrettyFormatter(use_color=_supports_color(stream_handler.stream)))
    else:
        stream_handler.setFormatter(JsonFormatter())
    logger.addHandler(stream_handler)
    if log_file is not None:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=max(1, int(file_max_bytes or 1)),
            backupCount=max(0, int(file_backup_count or 0)),
            encoding="utf-8",
        )
        file_handler.setFormatter(JsonFormatter())
        logger.addHandler(file_handler)
    logger.propagate = False
    return logger
