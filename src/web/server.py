from __future__ import annotations

import json
import re
import tempfile
import unicodedata
import urllib.request
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from email.parser import BytesParser
from email.policy import default as EMAIL_POLICY
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import ceil
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

from src.ai.device_matcher import TbmtDeviceMatcher
from src.config import Settings
from src.services.datasheet_relevance import (
    extract_relevant_datasheet_specs,
    format_technical_spec_text_for_display,
    summarize_datasheet_content,
)


ID_ROUTE = re.compile(r"^/tbmt/(?P<id>\d+)$")
SPEC_DEVICE_ROW_PIPE_PATTERN = re.compile(r"^\s*(\d+)\s*\|\s*([^|]+)\|")
SPEC_DEVICE_ROW_TEXT_PATTERN = re.compile(r"^\s*(\d{1,2})\s+(.+?)\s*$")
NON_ITEM_LABEL_PATTERN = re.compile(
    r"^(yeu\s*cau|cac\s*yeu\s*cau|chuc\s*nang|giai\s*phap|phuong\s*phap|dong\s*bo|bao\s*hanh)\b",
    re.IGNORECASE,
)
DATASHEET_DEVICE_ROW_PATTERN = re.compile(r"^\s*(\d+)\.\s*(.+?):\s*(.*)$")
URL_EXTRACT_PATTERN = re.compile(r"https?://[^\s<>\"'`)\]]+", re.IGNORECASE)
XNK_SPEC_URL_PREFIX = "https://xnk.local/spec/"
SPEC_NUMERIC_PATTERN = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mp|fps|hz|khz|mhz|ghz|gb|tb|mb|mm|cm|m|kg|w|kw|v|a|mah|inch|in|lux|db|%)\b",
    re.IGNORECASE,
)
SPEC_RESOLUTION_PATTERN = re.compile(r"\b\d{3,5}\s*[x\u00d7]\s*\d{3,5}\b", re.IGNORECASE)
SPEC_WORD_PATTERN = re.compile(r"[a-z0-9][a-z0-9/_-]{2,}", re.IGNORECASE)
SPEC_STOPWORDS = {
    "thiet",
    "bi",
    "yeu",
    "cau",
    "ky",
    "thuat",
    "thong",
    "so",
    "stt",
    "hang",
    "hoa",
    "model",
    "name",
    "item",
    "type",
    "and",
    "for",
    "with",
    "the",
}
LIVE_DATASHEET_FETCH_MAX_WORKERS = 4
UPLOAD_DEVICE_BLOCK_MAX_WORKERS = 4
ICECAT_NEXT_DATA_SCRIPT_PATTERN = re.compile(
    r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(?P<payload>.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
SPEC_CATEGORY_TERMS: dict[str, tuple[str, ...]] = {
    "image_sensor": (
        "cam bien",
        "image sensor",
        "sensor",
        "progressive scan",
        "cmos",
    ),
    "resolution": (
        "do phan giai",
        "resolution",
        "megapixel",
        "mp",
        "1920x1080",
    ),
    "compression": (
        "h.265",
        "h265",
        "h.264",
        "h264",
        "video compression",
        "compression",
        "sub-stream",
        "main stream",
    ),
    "image_enhancement": (
        "dwdr",
        "wdr",
        "3dnr",
        "3d dnr",
        "hlc",
        "blc",
        "digital watermark",
        "watermark",
    ),
    "human_detection": (
        "nhan dien nguoi",
        "human detection",
        "person detection",
        "people detection",
    ),
    "audio": (
        "micro",
        "microphone",
        "audio",
        "thu am",
    ),
    "power": (
        "poe",
        "802.3af",
        "802.3at",
        "12vdc",
        "dc12v",
        "power supply",
    ),
    "event_alarm": (
        "tampering",
        "illegal access",
        "ip conflict",
        "network disconnection",
        "mat mang",
        "xung dot ip",
        "truy cap trai phep",
        "alarm",
    ),
    "ip_rating": (
        "ip67",
        "protection level",
        "ingress protection",
        "weatherproof",
        "weather proof",
    ),
    "ir_warm_light": (
        "warm light",
        "ir distance",
        "night vision",
        "illumination distance",
        "ir range",
        "smart hybrid light",
        "50m",
        "50 m",
    ),
    "outdoor_temperature": (
        "outdoor",
        "operating temperature",
        "working temperature",
        "temperature",
    ),
}


def parse_date(value: str | None) -> datetime | None:
    if value is None or not value.strip():
        return None
    return datetime.strptime(value.strip(), "%Y-%m-%d")


def parse_positive_int(value: str | None, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    try:
        parsed = int(value) if value is not None else default
    except (TypeError, ValueError):
        parsed = default
    parsed = max(minimum, parsed)
    if maximum is not None:
        parsed = min(maximum, parsed)
    return parsed


def parse_float(value: str | None, default: float, minimum: float | None = None, maximum: float | None = None) -> float:
    try:
        parsed = float(value) if value is not None else default
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    if maximum is not None:
        parsed = min(maximum, parsed)
    return parsed


class TbmtHttpServer(ThreadingHTTPServer):
    def __init__(self, server_address, request_handler_class, *, settings: Settings, logger, session_factory, ui_path: Path):
        super().__init__(server_address, request_handler_class)
        self.settings = settings
        self.logger = logger
        self.session_factory = session_factory
        self.ui_path = ui_path
        self.live_datasheet_text_cache: dict[str, str] = {}


class TbmtRequestHandler(BaseHTTPRequestHandler):
    server: TbmtHttpServer

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            if parsed.path in {"/", "/index.html"}:
                self._serve_ui()
                return
            if parsed.path == "/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
                return
            if parsed.path == "/api/cache/clear":
                self._serve_cache_clear()
                return
            if parsed.path == "/tbmt":
                self._serve_tbmt_list(parsed.query)
                return
            if parsed.path == "/datasheet/search":
                self._serve_datasheet_search(parsed.query)
                return
            detail_match = ID_ROUTE.match(parsed.path)
            if detail_match:
                self._serve_tbmt_detail(int(detail_match.group("id")))
                return
            self._send_json_handling_disconnect(HTTPStatus.NOT_FOUND, {"error": "Not found"}, path=parsed.path)
        except ValueError as exc:
            self._send_json_handling_disconnect(HTTPStatus.BAD_REQUEST, {"error": str(exc)}, path=parsed.path)
        except Exception as exc:  # pragma: no cover
            if self._is_client_disconnect_error(exc):
                self._log_client_disconnect(parsed.path, exc)
                return
            self.server.logger.exception(
                "api_request_failed",
                extra={"event": "api_request_failed", "path": parsed.path, "error": str(exc)},
            )
            self._send_json_handling_disconnect(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "Internal server error"},
                path=parsed.path,
            )

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/datasheet/search/upload":
                self._serve_datasheet_search_upload()
                return
            self._send_json_handling_disconnect(HTTPStatus.NOT_FOUND, {"error": "Not found"}, path=parsed.path)
        except ValueError as exc:
            self._send_json_handling_disconnect(HTTPStatus.BAD_REQUEST, {"error": str(exc)}, path=parsed.path)
        except Exception as exc:  # pragma: no cover
            if self._is_client_disconnect_error(exc):
                self._log_client_disconnect(parsed.path, exc)
                return
            self.server.logger.exception(
                "api_request_failed",
                extra={"event": "api_request_failed", "path": parsed.path, "error": str(exc)},
            )
            self._send_json_handling_disconnect(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "Internal server error"},
                path=parsed.path,
            )

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        self.server.logger.info(
            "api_access_log",
            extra={"event": "api_access_log", "client": self.client_address[0], "request": format % args},
        )

    def _serve_ui(self) -> None:
        html = self.server.ui_path.read_text(encoding="utf-8")
        html = html.replace("__DEFAULT_PAGE_SIZE__", str(self.server.settings.api_default_page_size))
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    def _serve_cache_clear(self) -> None:
        """Clear server-side caches (for development/testing)."""
        cleared_count = len(self.server.live_datasheet_text_cache)
        self.server.live_datasheet_text_cache.clear()
        self._send_json(
            HTTPStatus.OK,
            {
                "message": "Cache cleared",
                "cleared_items": cleared_count,
            },
        )

    def _serve_tbmt_list(self, query: str) -> None:
        from src.db.repository import TbmtHardwareRepository, TbmtQueryFilters

        params = parse_qs(query)
        page = parse_positive_int(
            params.get("page", [None])[0],
            default=1,
            minimum=1,
        )
        page_size = parse_positive_int(
            params.get("page_size", [None])[0],
            default=self.server.settings.api_default_page_size,
            minimum=1,
            maximum=self.server.settings.api_max_page_size,
        )
        sort_direction = (params.get("sort_dir", ["desc"])[0] or "desc").lower()
        if sort_direction not in {"asc", "desc"}:
            sort_direction = "desc"

        filters = TbmtQueryFilters(
            ma_tbmt=self._clean_param(params.get("ma_tbmt", [None])[0]),
            product_type=self._clean_param(params.get("product_type", [None])[0]),
            matched_product_name=self._clean_param(params.get("matched_product_name", [None])[0]),
            from_date=parse_date(params.get("from_date", [None])[0]),
            to_date=parse_date(params.get("to_date", [None])[0]),
        )

        with self.server.session_factory() as session:
            repository = TbmtHardwareRepository(session)
            items, total_items = repository.list_records(
                filters=filters,
                page=page,
                page_size=page_size,
                sort_direction=sort_direction,
            )
            payload_items = self._attach_device_rows(
                [self._serialize_tbmt_record(item) for item in items],
                repository=repository,
            )

        total_pages = ceil(total_items / page_size) if total_items else 0
        payload = {
            "items": payload_items,
            "page": page,
            "page_size": page_size,
            "total_items": total_items,
            "total_pages": total_pages,
            "sort_dir": sort_direction,
        }
        self._send_json(HTTPStatus.OK, payload)

    def _serialize_tbmt_record(self, record) -> dict[str, Any]:
        payload = record.to_dict()
        payload["technical_spec_text"] = self._build_display_technical_spec_text(record)
        payload["display_technical_spec_text"] = self._format_display_technical_spec_text(payload["technical_spec_text"])
        return payload

    def _build_display_technical_spec_text(self, record) -> str:
        technical_spec_text = str(getattr(record, "technical_spec_text", "") or "").strip()
        raw_extracted_text = str(getattr(record, "raw_extracted_text", "") or "").strip()
        source_text = raw_extracted_text or technical_spec_text
        if not source_text:
            return technical_spec_text

        from src.ai.spec_extractor import TECHNICAL_SPEC_EXTRACTOR_VERSION, TechnicalSpecExtractor

        current_version = int(TECHNICAL_SPEC_EXTRACTOR_VERSION)
        row_version = int(getattr(record, "spec_extractor_version", 0) or 0)
        if row_version >= current_version and technical_spec_text:
            return technical_spec_text

        spec_result = TechnicalSpecExtractor().extract(source_text)
        refreshed_spec_text = (spec_result.technical_spec_text or "").strip()
        return refreshed_spec_text or technical_spec_text

    @staticmethod
    def _format_display_technical_spec_text(technical_spec_text: str) -> str:
        return format_technical_spec_text_for_display(technical_spec_text)

    def _attach_device_rows(self, items: list[dict[str, Any]], repository) -> list[dict[str, Any]]:
        if not items:
            return items

        parsed_datasheet_groups: list[list[dict[str, Any]]] = []
        all_urls_by_key: dict[str, str] = {}
        for item in items:
            groups = self._parse_datasheet_groups(item.get("datasheet_url"))
            parsed_datasheet_groups.append(groups)
            for group in groups:
                for url in group["urls"]:
                    normalized = self._normalize_datasheet_url(url)
                    if normalized:
                        all_urls_by_key.setdefault(normalized, url)

        datasheet_content_map = repository.get_datasheet_content_map(list(all_urls_by_key), max_chars=12000)
        datasheet_content_map = self._prefetch_live_datasheet_contents(
            urls=list(all_urls_by_key.values()),
            datasheet_content_map=datasheet_content_map,
        )

        output: list[dict[str, Any]] = []
        for item, groups in zip(items, parsed_datasheet_groups):
            device_rows = self._build_device_rows(
                technical_spec_text=str(item.get("technical_spec_text") or ""),
                fallback_label=str(item.get("product_type") or "Device"),
                datasheet_groups=groups,
                datasheet_content_map=datasheet_content_map,
            )
            device_rows = self._merge_duplicate_device_rows(device_rows)
            enriched = dict(item)
            enriched["device_rows"] = device_rows
            output.append(enriched)
        return output

    def _build_device_rows(
        self,
        *,
        technical_spec_text: str,
        fallback_label: str,
        datasheet_groups: list[dict[str, Any]],
        datasheet_content_map: dict[str, str],
    ) -> list[dict[str, Any]]:
        spec_rows = self._parse_device_spec_rows(
            technical_spec_text=technical_spec_text,
            fallback_label=fallback_label,
        )
        spec_rows = self._repair_spec_rows_with_datasheet_hints(
            spec_rows=spec_rows,
            datasheet_groups=datasheet_groups,
        )

        next_group_position = 0
        rows: list[dict[str, Any]] = []

        for spec in spec_rows:
            group_match_position = self._find_matching_datasheet_group_position(
                spec_row=spec,
                datasheet_groups=datasheet_groups,
                start_position=next_group_position,
            )
            group = None
            if group_match_position is not None:
                while next_group_position < group_match_position:
                    rows.append(
                        self._build_orphan_datasheet_row(
                            group=datasheet_groups[next_group_position],
                            datasheet_content_map=datasheet_content_map,
                        )
                    )
                    next_group_position += 1
                group = datasheet_groups[group_match_position]
                next_group_position = group_match_position + 1

            datasheets = []
            if group is not None:
                for url in group["urls"]:
                    raw_datasheet_text = self._resolve_datasheet_content(
                        url=url,
                        datasheet_content_map=datasheet_content_map,
                    )
                    datasheet_spec_text = self._build_datasheet_spec_text(
                        technical_spec_text=spec["technical_spec_text"],
                        datasheet_content=raw_datasheet_text,
                    )
                    datasheets.append(
                        {
                            "url": url,
                            "datasheet_spec_text": datasheet_spec_text,
                        }
                    )

            rows.append(
                {
                    "index": spec["index"],
                    "device_name": spec["device_name"],
                    "technical_spec_text": spec["technical_spec_text"],
                    "display_technical_spec_text": self._format_display_technical_spec_text(spec["technical_spec_text"]),
                    "datasheets": datasheets,
                }
            )

        while next_group_position < len(datasheet_groups):
            rows.append(
                self._build_orphan_datasheet_row(
                    group=datasheet_groups[next_group_position],
                    datasheet_content_map=datasheet_content_map,
                )
            )
            next_group_position += 1

        if rows:
            return rows

        fallback_text = (technical_spec_text or "").strip()
        if not fallback_text:
            return []
        return [
            {
                "index": 1,
                "device_name": (fallback_label or "Device").strip() or "Device",
                "technical_spec_text": fallback_text,
                "display_technical_spec_text": self._format_display_technical_spec_text(fallback_text),
                "datasheets": [],
            }
        ]

    def _merge_duplicate_device_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return rows

        merged_rows: list[dict[str, Any]] = []
        position_by_key: dict[tuple[str, tuple[tuple[str, str], ...], str], int] = {}

        for row in rows:
            display_spec = re.sub(
                r"\s+",
                " ",
                str(row.get("display_technical_spec_text") or row.get("technical_spec_text") or "").strip(),
            )
            datasheet_signature = tuple(
                (
                    self._normalize_datasheet_url(str(entry.get("url") or "")),
                    re.sub(r"\s+", " ", str(entry.get("datasheet_spec_text") or "").strip()),
                )
                for entry in (row.get("datasheets") or [])
            )
            product_type = re.sub(r"\s+", " ", str(row.get("product_type") or "").strip())
            merge_key = (display_spec, datasheet_signature, product_type)

            existing_position = position_by_key.get(merge_key)
            if existing_position is None:
                merged_row = dict(row)
                merged_row["merged_count"] = 1
                device_name = str(row.get("device_name") or "").strip()
                merged_row["merged_device_names"] = [device_name] if device_name else []
                row_index = int(row.get("index") or 0)
                merged_row["merged_indexes"] = [row_index] if row_index else []
                merged_rows.append(merged_row)
                position_by_key[merge_key] = len(merged_rows) - 1
                continue

            merged_row = merged_rows[existing_position]
            merged_row["merged_count"] = int(merged_row.get("merged_count") or 1) + 1

            device_name = str(row.get("device_name") or "").strip()
            merged_names = merged_row.setdefault("merged_device_names", [])
            if device_name and device_name not in merged_names:
                merged_names.append(device_name)

            row_index = int(row.get("index") or 0)
            merged_indexes = merged_row.setdefault("merged_indexes", [])
            if row_index and row_index not in merged_indexes:
                merged_indexes.append(row_index)

        return merged_rows

    def _find_matching_datasheet_group_position(
        self,
        *,
        spec_row: dict[str, Any],
        datasheet_groups: list[dict[str, Any]],
        start_position: int,
    ) -> int | None:
        spec_label = self._normalize_label(str(spec_row.get("device_name") or ""))
        spec_index = int(spec_row.get("index") or 0)

        if spec_label:
            for group_position in range(start_position, len(datasheet_groups)):
                group = datasheet_groups[group_position]
                group_label = self._normalize_label(str(group.get("device_name") or ""))
                if group_label and group_label == spec_label:
                    return group_position

        for group_position in range(start_position, len(datasheet_groups)):
            group = datasheet_groups[group_position]
            if int(group.get("index") or 0) == spec_index:
                return group_position

        return None

    def _build_orphan_datasheet_row(
        self,
        *,
        group: dict[str, Any],
        datasheet_content_map: dict[str, str],
    ) -> dict[str, Any]:
        group_index = int(group["index"])
        device_name = str(group.get("device_name") or f"Item {group_index}").strip() or f"Item {group_index}"
        datasheets = []
        for url in group["urls"]:
            raw_datasheet_text = self._resolve_datasheet_content(
                url=url,
                datasheet_content_map=datasheet_content_map,
            )
            datasheet_spec_text = self._build_datasheet_spec_text(
                technical_spec_text="",
                datasheet_content=raw_datasheet_text,
            )
            datasheets.append(
                {
                    "url": url,
                    "datasheet_spec_text": datasheet_spec_text,
                }
            )
        technical_spec_text = f"{group_index} {device_name}"
        return {
            "index": group_index,
            "device_name": device_name,
            "technical_spec_text": technical_spec_text,
            "display_technical_spec_text": self._format_display_technical_spec_text(technical_spec_text),
            "datasheets": datasheets,
        }

    def _repair_spec_rows_with_datasheet_hints(
        self,
        *,
        spec_rows: list[dict[str, Any]],
        datasheet_groups: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not spec_rows or not datasheet_groups:
            return spec_rows

        groups_by_index = {int(group["index"]): group for group in datasheet_groups}
        repaired_rows = [dict(row) for row in spec_rows]
        index = 0

        while index < len(repaired_rows):
            current_row = repaired_rows[index]
            current_index = int(current_row["index"])
            next_index = (
                int(repaired_rows[index + 1]["index"])
                if index + 1 < len(repaired_rows)
                else None
            )
            missing_index = current_index + 1
            if next_index is not None and missing_index >= next_index:
                index += 1
                continue

            hinted_group = groups_by_index.get(missing_index)
            if hinted_group is None:
                index += 1
                continue

            split_result = self._split_missing_row_from_trailing_spec(
                technical_spec_text=str(current_row.get("technical_spec_text") or ""),
                missing_index=missing_index,
                hinted_label=str(hinted_group.get("device_name") or ""),
            )
            if split_result is None:
                index += 1
                continue

            current_row["technical_spec_text"] = split_result["current_text"]
            repaired_rows[index] = current_row
            repaired_rows.insert(
                index + 1,
                {
                    "index": missing_index,
                    "device_name": split_result["device_name"],
                    "technical_spec_text": split_result["missing_text"],
                },
            )
            index += 1

        return [row for row in repaired_rows if str(row.get("technical_spec_text") or "").strip()]

    def _split_missing_row_from_trailing_spec(
        self,
        *,
        technical_spec_text: str,
        missing_index: int,
        hinted_label: str,
    ) -> dict[str, str] | None:
        lines = [line.strip() for line in (technical_spec_text or "").splitlines() if line.strip()]
        if len(lines) < 3:
            return None

        for split_at in range(2, len(lines)):
            continuation = lines[split_at]
            if not self._looks_like_missing_label_continuation(continuation):
                continue

            current_lines = lines[:split_at]
            trailing_lines = lines[split_at + 1 :]
            if not current_lines:
                continue

            device_name = self._merge_hinted_device_name(hinted_label, continuation)
            missing_lines = [f"{missing_index} {device_name}"]
            if trailing_lines:
                missing_lines.extend(trailing_lines)

            return {
                "current_text": "\n".join(current_lines).strip(),
                "device_name": device_name,
                "missing_text": "\n".join(missing_lines).strip(),
            }

        return None

    def _looks_like_missing_label_continuation(self, value: str) -> bool:
        candidate = re.sub(r"\s+", " ", value or "").strip()
        if not candidate:
            return False
        if candidate[0] in "-+*•":
            return False
        if self._parse_device_spec_header_line(candidate) is not None:
            return False
        if ":" in candidate:
            return False
        if candidate.endswith((".", ";", ",")):
            return False
        if not candidate[0].islower():
            return False

        normalized = self._normalize_for_match(candidate)
        if not normalized:
            return False
        words = normalized.split()
        if len(words) <= 4:
            return True
        return any(char.isdigit() for char in candidate)

    @staticmethod
    def _merge_hinted_device_name(hinted_label: str, continuation: str) -> str:
        return re.sub(r"\s+", " ", f"{hinted_label or ''} {continuation or ''}").strip()

    def _parse_device_spec_rows(self, *, technical_spec_text: str, fallback_label: str) -> list[dict[str, Any]]:
        from src.ai.spec_extractor import TechnicalSpecExtractor

        matcher = TbmtDeviceMatcher(
            spec_extractor=TechnicalSpecExtractor(),
            product_matcher=None,
        )
        blocks = matcher.extract_device_blocks(
            technical_spec_text=technical_spec_text,
            fallback_product_type=(fallback_label or "Device").strip() or "Device",
        )
        return [
            {
                "index": block.index,
                "device_name": block.label,
                "technical_spec_text": block.text,
            }
            for block in blocks
        ]

    def _parse_device_spec_header_line(self, line: str) -> tuple[int, str] | None:
        pipe_match = SPEC_DEVICE_ROW_PIPE_PATTERN.match(line or "")
        if pipe_match is not None:
            index = int(pipe_match.group(1))
            label = re.sub(r"\s+", " ", pipe_match.group(2)).strip()
            if self._is_probable_item_label(index, label):
                return index, label
            return None

        text_match = SPEC_DEVICE_ROW_TEXT_PATTERN.match(line or "")
        if text_match is None:
            return None
        index = int(text_match.group(1))
        label = re.sub(r"\s+", " ", text_match.group(2)).strip()
        if not self._is_probable_item_label(index, label):
            return None
        return index, label

    @staticmethod
    def _is_probable_item_label(index: int, label: str) -> bool:
        if index <= 0 or index > 99:
            return False
        cleaned = re.sub(r"\s+", " ", (label or "")).strip(" -:+*â€¢")
        if not cleaned or len(cleaned) < 3:
            return False
        normalized = TbmtRequestHandler._normalize_for_match(cleaned)
        if NON_ITEM_LABEL_PATTERN.search(normalized):
            return False
        if not re.search(r"[a-z]", normalized):
            return False
        return True

    def _parse_datasheet_groups(self, value: str | None) -> list[dict[str, Any]]:
        text = (value or "").strip()
        if not text:
            return []

        groups: list[dict[str, Any]] = []
        for line in [line.strip() for line in text.splitlines() if line.strip()]:
            parsed = DATASHEET_DEVICE_ROW_PATTERN.match(line)
            if parsed is None:
                continue
            group_index = int(parsed.group(1))
            device_name = re.sub(r"\s+", " ", parsed.group(2)).strip() or f"Item {group_index}"
            payload = parsed.group(3)
            normalized_device_name = self._normalize_label(device_name)

            entry = None
            if groups:
                previous_entry = groups[-1]
                previous_name = self._normalize_label(str(previous_entry.get("device_name") or ""))
                if previous_entry["index"] == group_index and previous_name == normalized_device_name:
                    entry = previous_entry

            if entry is None:
                entry = {"index": group_index, "device_name": device_name, "urls": []}
                groups.append(entry)

            existing_keys = {
                self._normalize_datasheet_url(candidate)
                for candidate in entry["urls"]
                if self._normalize_datasheet_url(candidate)
            }
            for url in self._extract_urls(payload):
                normalized = self._normalize_datasheet_url(url)
                if not normalized or normalized in existing_keys:
                    continue
                existing_keys.add(normalized)
                entry["urls"].append(url)

        if groups:
            return groups

        fallback_urls = self._extract_urls(text)
        if not fallback_urls:
            return []
        return [{"index": 1, "device_name": "Item 1", "urls": fallback_urls}]

    @staticmethod
    def _extract_urls(value: str) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        for raw in URL_EXTRACT_PATTERN.findall(value or ""):
            candidate = raw.rstrip("),.;")
            normalized = TbmtRequestHandler._normalize_datasheet_url(candidate)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(candidate)
        return output

    @staticmethod
    def _normalize_label(value: str) -> str:
        return re.sub(r"\s+", " ", (value or "").strip()).lower()

    @staticmethod
    def _normalize_datasheet_url(value: str | None) -> str:
        candidate = (value or "").strip()
        if not candidate:
            return ""
        return candidate.rstrip("/").lower()

    @staticmethod
    def _is_icecat_product_pdf_url(value: str | None) -> bool:
        candidate = (value or "").strip()
        if not candidate:
            return False
        parsed = urlparse(candidate)
        host = (parsed.netloc or "").strip().lower()
        path = (parsed.path or "").strip().rstrip("/").lower()
        return host.endswith("icecat.biz") and path == "/rest/product-pdf"

    @staticmethod
    def _is_icecat_html_page_url(value: str | None) -> bool:
        candidate = (value or "").strip()
        if not candidate:
            return False
        parsed = urlparse(candidate)
        host = (parsed.netloc or "").strip().lower()
        path = (parsed.path or "").strip().rstrip("/").lower()
        return host == "coc.icecat.biz" and bool(path)

    @staticmethod
    def _is_pdf_url(value: str | None) -> bool:
        candidate = (value or "").strip()
        if not candidate:
            return False
        parsed = urlparse(candidate)
        path = (parsed.path or "").strip().lower()
        return path.endswith(".pdf")

    @staticmethod
    def _looks_like_catalog_preview_content(datasheet_content: str) -> bool:
        normalized = TbmtRequestHandler._normalize_for_match(datasheet_content or "")
        if not normalized:
            return True
        preview_markers = (
            "ma_tbmt: datasheet-catalog",
            "ma_tbmt: icecat-catalog",
            "datasheet_spec:",
            "datasheet_highlight:",
            "product_name:",
            "model_hint:",
        )
        return any(marker in normalized for marker in preview_markers) or len(datasheet_content or "") < 3000

    def _extract_relevant_datasheet_specs(self, *, technical_spec_text: str, datasheet_content: str) -> str:
        return extract_relevant_datasheet_specs(technical_spec_text, datasheet_content)

    def _build_datasheet_spec_text(self, *, technical_spec_text: str, datasheet_content: str) -> str:
        datasheet_spec_text = self._extract_relevant_datasheet_specs(
            technical_spec_text=technical_spec_text,
            datasheet_content=datasheet_content,
        )
        if datasheet_spec_text:
            return datasheet_spec_text
        return summarize_datasheet_content(datasheet_content)

    def _resolve_datasheet_content(self, *, url: str, datasheet_content_map: dict[str, str]) -> str:
        normalized_url = self._normalize_datasheet_url(url)
        stored_content = datasheet_content_map.get(normalized_url, "")
        if not hasattr(self, "server"):
            return stored_content
        if not self._should_fetch_live_datasheet_text(url=url, datasheet_content=stored_content):
            return stored_content

        live_text = self._fetch_live_datasheet_text(url)
        return live_text or stored_content

    def _prefetch_live_datasheet_contents(self, *, urls: list[str], datasheet_content_map: dict[str, str]) -> dict[str, str]:
        if not hasattr(self, "server") or not urls:
            return datasheet_content_map

        urls_by_key: dict[str, str] = {}
        for url in urls:
            normalized_url = self._normalize_datasheet_url(url)
            if not normalized_url:
                continue
            urls_by_key.setdefault(normalized_url, url)

        if not urls_by_key:
            return datasheet_content_map

        candidates: list[tuple[str, str]] = []
        for normalized_url, url in urls_by_key.items():
            stored_content = datasheet_content_map.get(normalized_url, "")
            cached = self.server.live_datasheet_text_cache.get(normalized_url)
            if cached is not None:
                datasheet_content_map[normalized_url] = cached
                continue
            if not self._should_fetch_live_datasheet_text(url=url, datasheet_content=stored_content):
                continue
            candidates.append((normalized_url, url))

        if not candidates:
            return datasheet_content_map

        max_workers = min(LIVE_DATASHEET_FETCH_MAX_WORKERS, len(candidates))
        if max_workers <= 1:
            for normalized_url, url in candidates:
                live_text = self._fetch_live_datasheet_text(url)
                if live_text:
                    datasheet_content_map[normalized_url] = live_text
            return datasheet_content_map

        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="datasheet-live-fetch") as executor:
            future_to_url = {
                executor.submit(self._fetch_live_datasheet_text, url): (normalized_url, url)
                for normalized_url, url in candidates
            }
            for future in as_completed(future_to_url):
                normalized_url, url = future_to_url[future]
                try:
                    live_text = future.result()
                except Exception as exc:  # pragma: no cover
                    self.server.logger.warning(
                        "live_datasheet_prefetch_failed",
                        extra={
                            "event": "live_datasheet_prefetch_failed",
                            "datasheet_url": url,
                            "error": str(exc),
                        },
                    )
                    continue
                if live_text:
                    datasheet_content_map[normalized_url] = live_text
        return datasheet_content_map

    def _should_fetch_live_datasheet_text(self, *, url: str, datasheet_content: str) -> bool:
        if self._is_icecat_html_page_url(url):
            return True
        if self._is_icecat_product_pdf_url(url):
            normalized = self._normalize_for_match(datasheet_content or "")
            if not normalized:
                return True
            return "icecat product:" in normalized or "ma_tbmt: icecat-catalog" in normalized
        if not self._is_pdf_url(url):
            return False
        normalized = self._normalize_for_match(datasheet_content or "")
        if not normalized:
            return True
        return self._looks_like_catalog_preview_content(datasheet_content)

    @staticmethod
    def _extract_icecat_next_data_payload(html_text: str) -> str:
        match = ICECAT_NEXT_DATA_SCRIPT_PATTERN.search(html_text or "")
        if not match:
            return ""
        payload = re.sub(r"\s+", " ", match.group("payload") or "").strip()
        return payload

    def _fetch_live_datasheet_text(self, url: str) -> str:
        from src.files.downloader import FileDownloadError, FileDownloader
        from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError

        normalized_url = self._normalize_datasheet_url(url)
        cached = self.server.live_datasheet_text_cache.get(normalized_url)
        if cached is not None:
            return cached

        downloaded = None
        extracted_text = ""
        timeout_seconds = max(5, self.server.settings.timeout_ms // 1000)
        user_agent = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/123.0 Safari/537.36"
        )
        try:
            if self._is_icecat_html_page_url(url):
                request = urllib.request.Request(
                    url,
                    headers={"User-Agent": user_agent},
                )
                with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                    charset = response.headers.get_content_charset() or "utf-8"
                    html_text = response.read().decode(charset, errors="replace")
                    extracted_text = self._extract_icecat_next_data_payload(html_text) or html_text.strip()
            else:
                try:
                    downloader = FileDownloader(
                        target_dir=self.server.settings.download_dir / "datasheet_runtime_cache",
                        max_file_size_bytes=self.server.settings.max_attachment_size_bytes,
                        timeout_seconds=timeout_seconds,
                        logger=self.server.logger,
                    )
                    downloaded = downloader.download(url)
                except FileDownloadError:
                    response = requests.get(
                        url,
                        timeout=timeout_seconds,
                        headers={"User-Agent": user_agent},
                        allow_redirects=True,
                    )
                    response.raise_for_status()
                    suffix = Path(urlparse(url).path).suffix or ".pdf"
                    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
                        handle.write(response.content)
                        downloaded = SimpleNamespace(path=Path(handle.name))
                extractor = DocumentTextExtractor(logger=self.server.logger, enable_ocr_fallback=True)
                extracted_text = (extractor.extract_text(downloaded.path) or "").strip()
        except (FileDownloadError, UnsupportedFormatError, RuntimeError, OSError, UnicodeDecodeError, requests.RequestException) as exc:
            self.server.logger.warning(
                "live_datasheet_extract_failed",
                extra={
                    "event": "live_datasheet_extract_failed",
                    "datasheet_url": url,
                    "error": str(exc),
                },
            )
            extracted_text = ""
        finally:
            if downloaded is not None and not self.server.settings.keep_downloaded_files:
                downloaded.path.unlink(missing_ok=True)

        self.server.live_datasheet_text_cache[normalized_url] = extracted_text
        return extracted_text

    @staticmethod
    def _should_fallback_to_datasheet_summary(datasheet_content: str) -> bool:
        normalized = TbmtRequestHandler._normalize_for_match(datasheet_content or "")
        if not normalized:
            return False
        return (
            "icecat product:" in normalized
            or "ma_tbmt: icecat-catalog" in normalized
            or "ma_tbmt: xnk-hs6-spec-hints" in normalized
            or "hs6 evidence:" in normalized
        )

    @staticmethod
    def _extract_spec_match_tokens(technical_spec_text: str) -> tuple[set[str], set[str]]:
        normalized_spec = TbmtRequestHandler._normalize_for_match(technical_spec_text)
        if not normalized_spec:
            return set(), set()

        numeric_tokens = {
            token.strip().lower()
            for token in SPEC_NUMERIC_PATTERN.findall(normalized_spec)
            if token and token.strip()
        }
        numeric_tokens.update(
            token.strip().lower()
            for token in SPEC_RESOLUTION_PATTERN.findall(normalized_spec)
            if token and token.strip()
        )

        keyword_tokens = {
            token.strip().lower()
            for token in SPEC_WORD_PATTERN.findall(normalized_spec)
            if token
            and len(token.strip()) >= 4
            and token.strip().lower() not in SPEC_STOPWORDS
            and not token.strip().isdigit()
        }
        if len(keyword_tokens) > 50:
            keyword_tokens = set(sorted(keyword_tokens, key=len, reverse=True)[:50])
        return keyword_tokens, numeric_tokens

    @staticmethod
    def _detect_spec_categories(normalized_spec: str) -> set[str]:
        categories: set[str] = set()
        if not normalized_spec:
            return categories

        for category, terms in SPEC_CATEGORY_TERMS.items():
            if any(term in normalized_spec for term in terms):
                categories.add(category)
        return categories

    @staticmethod
    def _split_datasheet_chunks(content: str) -> list[str]:
        lines = [
            re.sub(r"\s+", " ", line).strip(" \t-")
            for line in (content or "").splitlines()
            if line and line.strip()
        ]
        chunks: list[str] = []
        for line in lines:
            if len(line) < 8:
                continue
            if len(line) > 320:
                parts = [part.strip() for part in re.split(r"(?<=[\.;:])\s+", line) if part.strip()]
                chunks.extend(parts if parts else [line])
                continue
            chunks.append(line)

        if chunks:
            return chunks

        collapsed = re.sub(r"\s+", " ", content or "").strip()
        if not collapsed:
            return []
        return [chunk.strip() for chunk in re.split(r"(?<=[\.;:])\s+", collapsed) if chunk.strip()]

    @staticmethod
    def _normalize_for_match(value: str) -> str:
        normalized = unicodedata.normalize("NFD", value or "")
        without_marks = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
        without_marks = without_marks.replace("đ", "d").replace("Đ", "D").replace("×", "x")
        lowered = without_marks.lower()
        lowered = re.sub(r"[^a-z0-9\.\+\-:/% ]+", " ", lowered)
        return re.sub(r"\s+", " ", lowered).strip()

    def _serve_tbmt_detail(self, item_id: int) -> None:
        from src.db.repository import TbmtHardwareRepository

        with self.server.session_factory() as session:
            repository = TbmtHardwareRepository(session)
            item = repository.get_by_id(item_id)
        if item is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"TBMT id {item_id} not found"})
            return
        self._send_json(HTTPStatus.OK, item.to_dict())

    def _serve_datasheet_search(self, query: str) -> None:
        params = parse_qs(query)
        technical_spec = self._clean_param(params.get("technical_spec", [None])[0])
        if not technical_spec:
            raise ValueError("technical_spec is required")

        product_type = self._clean_param(params.get("product_type", [None])[0])
        supplier = self._clean_param(params.get("supplier", [None])[0])
        min_score = parse_float(
            params.get("min_score", [None])[0],
            default=self.server.settings.vector_retrieval_min_score,
            minimum=0.0,
            maximum=1.0,
        )
        top_k = parse_positive_int(
            params.get("top_k", [None])[0],
            default=self.server.settings.vector_retrieval_top_k,
            minimum=1,
            maximum=20,
        )
        payload = self._search_datasheets_by_technical_spec(
            technical_spec=technical_spec,
            product_type=product_type,
            supplier=supplier,
            min_score=min_score,
            top_k=top_k,
        )
        self._send_json(HTTPStatus.OK, payload)

    def _serve_datasheet_search_upload(self) -> None:
        from src.ai.device_matcher import GENERIC_PRODUCT_TYPE, TbmtDeviceMatcher
        from src.ai.spec_extractor import TechnicalSpecExtractor

        content_length = parse_positive_int(
            self.headers.get("Content-Length"),
            default=0,
            minimum=0,
        )
        if content_length <= 0:
            raise ValueError("Request body is empty")

        max_upload_bytes = int(self.server.settings.max_attachment_size_bytes)
        max_request_bytes = max_upload_bytes + 1024 * 1024
        if content_length > max_request_bytes:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"Uploaded file is too large. Max size is {self.server.settings.max_attachment_size_mb} MB."},
            )
            return

        content_type = self.headers.get("Content-Type", "")
        body = self.rfile.read(content_length)
        fields, files = self._parse_multipart_form_data(content_type=content_type, body=body)

        uploaded = next((item for item in files if item.get("name") == "file"), None) or (files[0] if files else None)
        if uploaded is None:
            raise ValueError("file is required")

        file_bytes = uploaded.get("content") or b""
        if not file_bytes:
            raise ValueError("Uploaded file is empty")
        if len(file_bytes) > max_upload_bytes:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"Uploaded file is too large. Max size is {self.server.settings.max_attachment_size_mb} MB."},
            )
            return

        requested_product_type = self._clean_param(fields.get("product_type"))
        supplier = self._clean_param(fields.get("supplier"))
        min_score = parse_float(
            fields.get("min_score"),
            default=self.server.settings.vector_retrieval_min_score,
            minimum=0.0,
            maximum=1.0,
        )
        top_k = parse_positive_int(
            fields.get("top_k"),
            default=self.server.settings.vector_retrieval_top_k,
            minimum=1,
            maximum=20,
        )

        extracted_text = self._extract_uploaded_file_text(
            filename=str(uploaded.get("filename") or "upload"),
            content=file_bytes,
        )
        if not extracted_text.strip():
            raise ValueError("Could not extract text from uploaded file")

        spec_extractor = TechnicalSpecExtractor()
        extracted_spec = spec_extractor.extract(extracted_text)
        technical_spec_text = (extracted_spec.technical_spec_text or extracted_text).strip()
        fallback_product_type = requested_product_type or extracted_spec.product_type or GENERIC_PRODUCT_TYPE
        device_matcher = TbmtDeviceMatcher(spec_extractor=spec_extractor, product_matcher=None)
        device_blocks = device_matcher.extract_device_blocks(
            technical_spec_text=technical_spec_text,
            fallback_product_type=fallback_product_type,
        )
        if not device_blocks and technical_spec_text != extracted_text.strip():
            technical_spec_text = extracted_text.strip()
            device_blocks = device_matcher.extract_device_blocks(
                technical_spec_text=technical_spec_text,
                fallback_product_type=fallback_product_type,
            )
        if not device_blocks:
            raise ValueError("Could not extract meaningful technical requirements from uploaded file")

        block_results = self._search_upload_device_blocks(
            device_blocks=device_blocks,
            requested_product_type=requested_product_type,
            supplier=supplier,
            min_score=min_score,
            top_k=top_k,
            generic_product_type=GENERIC_PRODUCT_TYPE,
        )
        device_rows = self._merge_duplicate_device_rows([entry["device_row"] for entry in block_results])
        flattened_items = [item for entry in block_results for item in entry["items"]]

        payload = {
            "file_name": str(uploaded.get("filename") or "upload"),
            "file_size_bytes": len(file_bytes),
            "technical_spec_text": technical_spec_text,
            "display_technical_spec_text": self._format_display_technical_spec_text(technical_spec_text),
            "product_type": TbmtDeviceMatcher.summarize_product_types(
                [str(row.get("product_type") or "") for row in device_rows],
                fallback_product_type=fallback_product_type,
            ),
            "requested_product_type": requested_product_type,
            "supplier": supplier,
            "min_score": min_score,
            "top_k": top_k,
            "total_devices": len(device_rows),
            "total_items": len(flattened_items),
            "device_rows": device_rows,
            "items": flattened_items,
        }
        self._send_json(HTTPStatus.OK, payload)

    def _search_upload_device_blocks(
        self,
        *,
        device_blocks: list[Any],
        requested_product_type: str | None,
        supplier: str | None,
        min_score: float,
        top_k: int,
        generic_product_type: str,
    ) -> list[dict[str, Any]]:
        if not device_blocks:
            return []

        def process_block(position: int, block: Any) -> tuple[int, dict[str, Any]]:
            block_product_type = block.product_type
            if requested_product_type and (
                not block_product_type or block_product_type == generic_product_type
            ):
                block_product_type = requested_product_type

            result = self._search_datasheets_by_technical_spec(
                technical_spec=block.text,
                product_type=block_product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
            )
            datasheets: list[dict[str, Any]] = []
            flattened_items: list[dict[str, Any]] = []
            for item in result["items"]:
                datasheet_entry = {
                    "url": item["datasheet_url"],
                    "datasheet_spec_text": item["retrieval_spec_text"],
                    "source": item["source"],
                    "score": item["score"],
                    "supplier": item["supplier"],
                    "product_name": item["product_name"],
                    "vector_key": item["vector_key"],
                }
                datasheets.append(datasheet_entry)
                flattened_items.append(
                    {
                        "device_index": block.index,
                        "device_name": block.label,
                        "technical_spec_text": block.text,
                        "display_technical_spec_text": self._format_display_technical_spec_text(block.text),
                        "product_type": result["product_type"],
                        **datasheet_entry,
                    }
                )

            return position, {
                "device_row": {
                    "index": block.index,
                    "device_name": block.label,
                    "product_type": result["product_type"],
                    "technical_spec_text": block.text,
                    "display_technical_spec_text": self._format_display_technical_spec_text(block.text),
                    "datasheets": datasheets,
                },
                "items": flattened_items,
            }

        max_workers = min(UPLOAD_DEVICE_BLOCK_MAX_WORKERS, len(device_blocks))
        if max_workers <= 1:
            return [process_block(position, block)[1] for position, block in enumerate(device_blocks)]

        ordered_results: list[dict[str, Any] | None] = [None] * len(device_blocks)
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="upload-device-search") as executor:
            future_to_position = {
                executor.submit(process_block, position, block): position
                for position, block in enumerate(device_blocks)
            }
            for future in as_completed(future_to_position):
                position, payload = future.result()
                ordered_results[position] = payload

        return [result for result in ordered_results if result is not None]

    def _search_datasheets_by_technical_spec(
        self,
        *,
        technical_spec: str,
        product_type: str | None,
        supplier: str | None,
        min_score: float,
        top_k: int,
    ) -> dict[str, Any]:
        from src.ai.device_matcher import TbmtDeviceMatcher
        from src.ai.vector_index import SimpleVectorIndexer
        from src.db.repository import TbmtHardwareRepository
        from src.services.pipeline import TbmtPipeline

        effective_product_type = product_type or TbmtDeviceMatcher._infer_product_type_from_label(technical_spec)
        vector_indexer = SimpleVectorIndexer(dimensions=self.server.settings.vector_embedding_dimensions)
        query_text = TbmtPipeline.build_vector_query_text(
            block_label=technical_spec,
            block_text=technical_spec,
            product_type=effective_product_type,
        )
        query_embedding = vector_indexer.embed_text(query_text)

        with self.server.session_factory() as session:
            repository = TbmtHardwareRepository(session)
            xnk_retrieval_enabled = bool(getattr(self.server.settings, "xnk_retrieval_enabled", True))
            strict_product_type_matching = bool(
                getattr(self.server.settings, "vector_strict_product_type_matching", False)
            )
            if supplier:
                search_top_k = max(top_k, 25)
                items = repository.search_product_vector_matches(
                    query_embedding=query_embedding,
                    product_type=effective_product_type,
                    supplier=supplier,
                    min_score=min_score,
                    top_k=search_top_k,
                )
                items = TbmtPipeline._filter_incompatible_matches(
                    matches=items,
                    block_label=technical_spec,
                    block_text=technical_spec,
                    product_type=effective_product_type,
                )
                items = TbmtPipeline._filter_disabled_sources(
                    matches=items,
                    xnk_retrieval_enabled=xnk_retrieval_enabled,
                )
                items = TbmtPipeline._dedupe_ranked_matches(items)
                items = TbmtPipeline._select_pre_rerank_candidates(
                    matches=items,
                    technical_spec_text=technical_spec,
                    product_type=effective_product_type,
                    limit=max(top_k, 8),
                )
            else:
                items = TbmtPipeline._collect_compatible_vector_matches(
                    repository=repository,
                    query_embedding=query_embedding,
                    product_type=effective_product_type,
                    block_label=technical_spec,
                    block_text=technical_spec,
                    min_score=min_score,
                    top_k=top_k,
                    xnk_retrieval_enabled=xnk_retrieval_enabled,
                    strict_product_type_matching=strict_product_type_matching,
                )
            items = TbmtPipeline._rerank_matches_by_datasheet_relevance(
                repository=repository,
                technical_spec_text=technical_spec,
                product_type=effective_product_type,
                matches=items,
            )
            items = TbmtPipeline._dedupe_ranked_matches(items)[:top_k]
            datasheet_urls = [item.datasheet_url for item in items if self._normalize_datasheet_url(item.datasheet_url)]
            normalized_urls = [self._normalize_datasheet_url(url) for url in datasheet_urls]
            datasheet_content_map = repository.get_datasheet_content_map(normalized_urls, max_chars=6000)
            datasheet_content_map = self._prefetch_live_datasheet_contents(
                urls=datasheet_urls,
                datasheet_content_map=datasheet_content_map,
            )

        return {
            "technical_spec": technical_spec,
            "product_type": effective_product_type,
            "requested_product_type": product_type,
            "supplier": supplier,
            "min_score": min_score,
            "top_k": top_k,
            "total_items": len(items),
            "items": [
                {
                    "vector_key": item.vector_key,
                    "product_type": item.product_type,
                    "supplier": item.supplier,
                    "product_name": item.product_name,
                    "datasheet_url": item.datasheet_url,
                    "source": "xnk" if self._is_xnk_spec_url(item.datasheet_url) else "datasheet",
                    "retrieval_spec_text": self._build_datasheet_spec_text(
                        technical_spec_text=technical_spec,
                        datasheet_content=self._resolve_datasheet_content(
                            url=item.datasheet_url,
                            datasheet_content_map=datasheet_content_map,
                        ),
                    ),
                    "score": round(item.score, 6),
                }
                for item in items
            ],
        }

    def _extract_uploaded_file_text(self, *, filename: str, content: bytes) -> str:
        from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError

        cleaned_name = self._sanitize_upload_filename(filename)
        suffix = Path(cleaned_name).suffix.lower()
        supported_suffixes = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip"}
        if suffix not in supported_suffixes:
            raise ValueError("Unsupported file type. Allowed: .pdf, .doc, .docx, .xls, .xlsx, .zip")

        upload_dir = self.server.settings.download_dir / "ui_uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                delete=False,
                dir=upload_dir,
                prefix="ui_upload_",
                suffix=suffix,
            ) as handle:
                handle.write(content)
                temp_path = Path(handle.name)
            extractor = DocumentTextExtractor(logger=self.server.logger, enable_ocr_fallback=True)
            return extractor.extract_text(temp_path)
        except (UnsupportedFormatError, RuntimeError) as exc:
            raise ValueError(f"Could not extract text from uploaded file: {exc}") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def _sanitize_upload_filename(value: str | None) -> str:
        name = Path((value or "").strip()).name
        normalized = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip(" .")
        return normalized or "upload"

    @staticmethod
    def _parse_multipart_form_data(*, content_type: str, body: bytes) -> tuple[dict[str, str], list[dict[str, Any]]]:
        if "multipart/form-data" not in (content_type or "").lower():
            raise ValueError("Content-Type must be multipart/form-data")

        message = BytesParser(policy=EMAIL_POLICY).parsebytes(
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body
        )
        if not message.is_multipart():
            raise ValueError("Invalid multipart/form-data payload")

        fields: dict[str, str] = {}
        files: list[dict[str, Any]] = []
        for part in message.iter_parts():
            if part.get_content_disposition() != "form-data":
                continue
            field_name = part.get_param("name", header="content-disposition")
            if not field_name:
                continue
            payload = part.get_payload(decode=True) or b""
            filename = part.get_filename()
            if filename:
                files.append(
                    {
                        "name": field_name,
                        "filename": filename,
                        "content_type": part.get_content_type(),
                        "content": payload,
                    }
                )
                continue
            charset = part.get_content_charset() or "utf-8"
            fields[field_name] = payload.decode(charset, errors="replace")
        return fields, files

    @staticmethod
    def _clean_param(value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @staticmethod
    def _is_xnk_spec_url(value: str | None) -> bool:
        return (value or "").strip().lower().startswith(XNK_SPEC_URL_PREFIX)

    def _send_json(self, status_code: HTTPStatus, payload: dict) -> None:
        content = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        self.send_response(status_code.value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _send_json_handling_disconnect(self, status_code: HTTPStatus, payload: dict, *, path: str) -> bool:
        try:
            self._send_json(status_code, payload)
        except Exception as exc:
            if self._is_client_disconnect_error(exc):
                self._log_client_disconnect(path, exc)
                return False
            raise
        return True

    @staticmethod
    def _is_client_disconnect_error(exc: BaseException) -> bool:
        return isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError))

    def _log_client_disconnect(self, path: str, exc: BaseException) -> None:
        self.server.logger.info(
            "api_client_disconnected",
            extra={
                "event": "api_client_disconnected",
                "path": path,
                "client": self.client_address[0],
                "error": str(exc),
            },
        )


def run_web_server(settings: Settings, logger, host: str | None = None, port: int | None = None) -> None:
    from src.db.session import build_engine, build_session_factory, init_db

    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    bind_host = host or settings.api_host
    bind_port = port or settings.api_port
    ui_path = Path(__file__).resolve().parent / "static" / "index.html"
    server = TbmtHttpServer(
        (bind_host, bind_port),
        TbmtRequestHandler,
        settings=settings,
        logger=logger,
        session_factory=session_factory,
        ui_path=ui_path,
    )
    logger.info(
        "web_server_started",
        extra={"event": "web_server_started", "host": bind_host, "port": bind_port},
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
        engine.dispose()
