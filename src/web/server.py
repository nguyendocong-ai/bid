from __future__ import annotations

import html as html_module
import inspect
import json
import re
import tempfile
import time
import unicodedata
import urllib.request
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime
from email.parser import BytesParser
from email.policy import default as EMAIL_POLICY
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import ceil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping
from urllib.parse import parse_qs, urlparse

from src.ai.device_matcher import GENERIC_PRODUCT_TYPE, TbmtDeviceMatcher
from src.config import Settings
from src.services.datasheet_candidate_specs import resolve_candidate_datasheet_context
from src.services.datasheet_evidence import (
    build_candidate_datasheet_spec_text,
    dedupe_datasheet_spec_labels,
    render_normalized_datasheet_specs,
    render_structured_datasheet_specs,
)
from src.services.datasheet_url_utils import canonicalize_icecat_html_page_url, normalize_datasheet_url
from src.services.datasheet_relevance import (
    extract_relevant_datasheet_specs,
    format_technical_spec_text_for_display,
)


ID_ROUTE = re.compile(r"^/tbmt/(?P<id>\d+)$")
SPEC_DEVICE_ROW_PIPE_PATTERN = re.compile(r"^\s*(\d?\s*\d+)\s*\|\s*([^|]+)(?:\||$)")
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
    """HTTP server giữ settings, logger, session factory và cache live datasheet dùng chung cho handler."""

    def __init__(self, server_address, request_handler_class, *, settings: Settings, logger, session_factory, ui_path: Path):
        super().__init__(server_address, request_handler_class)
        self.settings = settings
        self.logger = logger
        self.session_factory = session_factory
        self.ui_path = ui_path
        self.live_datasheet_text_cache: dict[str, str] = {}


class TbmtRequestHandler(BaseHTTPRequestHandler):
    """Request handler cho toàn bộ route UI, TBMT, datasheet search và upload requirement."""

    server: TbmtHttpServer

    def do_GET(self) -> None:  # noqa: N802
        # `do_GET()` chỉ làm nhiệm vụ route request.
        # Mỗi nhánh bên dưới sẽ tự gọi helper phù hợp để giữ handler gọn hơn.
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
            if parsed.path == "/requirement/parser-metrics":
                self._serve_requirement_parser_metrics(parsed.query)
                return
            if parsed.path == "/requirement/parser-metrics/ui":
                self._serve_requirement_parser_metrics(parsed.query, as_html=True)
                return
            if parsed.path == "/datasheet/specs":
                self._serve_datasheet_specs(parsed.query)
                return
            if parsed.path == "/datasheet/pdf-export/download":
                self._serve_datasheet_pdf_export_download(parsed.query)
                return
            if parsed.path == "/datasheet/pdf-export/preview":
                self._serve_datasheet_pdf_export_preview(parsed.query)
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
        # POST chủ yếu phục vụ upload và các endpoint ghi audit/labels.
        # Tách riêng theo path giúp phần xử lý body dễ đọc hơn.
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/datasheet/search/upload":
                self._serve_datasheet_search_upload()
                return
            if parsed.path == "/requirement/parser-labels":
                self._serve_requirement_parser_labels()
                return
            if parsed.path == "/datasheet/specs/auto-draft":
                self._serve_datasheet_specs_auto_draft()
                return
            if parsed.path == "/datasheet/pdf-export/preview":
                self._serve_datasheet_pdf_draft_preview()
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

    def do_PATCH(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/datasheet/specs":
                self._serve_datasheet_specs_patch()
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
        # UI là file HTML tĩnh, server chỉ bơm thêm giá trị cấu hình mặc định rồi trả về cho trình duyệt.
        html = self.server.ui_path.read_text(encoding="utf-8")
        html = html.replace("__DEFAULT_PAGE_SIZE__", str(self.server.settings.api_default_page_size))
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    def _serve_cache_clear(self) -> None:
        """Xóa cache phía server, chủ yếu phục vụ dev/test."""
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

        # Endpoint danh sách TBMT:
        # parse filter từ query string, query DB theo page, rồi gắn thêm device rows cho UI.
        request_started_at = time.perf_counter()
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
            query_started_at = time.perf_counter()
            items, total_items = repository.list_records(
                filters=filters,
                page=page,
                page_size=page_size,
                sort_direction=sort_direction,
            )
            query_elapsed = round(time.perf_counter() - query_started_at, 4)
            serialize_started_at = time.perf_counter()
            serialized_items = [self._serialize_tbmt_record(item) for item in items]
            serialize_elapsed = round(time.perf_counter() - serialize_started_at, 4)
            attach_started_at = time.perf_counter()
            payload_items = serialized_items
            attach_elapsed = round(time.perf_counter() - attach_started_at, 4)

        total_pages = ceil(total_items / page_size) if total_items else 0
        payload = {
            "items": payload_items,
            "page": page,
            "page_size": page_size,
            "total_items": total_items,
            "total_pages": total_pages,
            "sort_dir": sort_direction,
        }
        self.server.logger.info(
            "tbmt_list_profile",
            extra={
                "event": "tbmt_list_profile",
                "page": page,
                "page_size": page_size,
                "returned_item_count": len(payload_items),
                "total_items": total_items,
                "query_seconds": query_elapsed,
                "serialize_seconds": serialize_elapsed,
                "attach_device_rows_seconds": attach_elapsed,
                "total_elapsed_seconds": round(time.perf_counter() - request_started_at, 4),
            },
        )
        self._send_json(HTTPStatus.OK, payload)

    def _serialize_tbmt_record(self, record) -> dict[str, Any]:
        # Response cho UI không chỉ trả raw row,
        # mà còn refresh lại text hiển thị để spec dễ đọc hơn.
        payload = record.to_dict()
        payload["technical_spec_text"] = self._build_display_technical_spec_text(record)
        payload["display_technical_spec_text"] = self._format_display_technical_spec_text(
            payload["technical_spec_text"],
            product_type=str(payload.get("product_type") or None),
        )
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
    def _format_display_technical_spec_text(
        technical_spec_text: str,
        *,
        product_type: str | None = None,
    ) -> str:
        return format_technical_spec_text_for_display(technical_spec_text, product_type=product_type)

    def _attach_device_rows(self, items: list[dict[str, Any]], repository, *, is_debug: bool = False) -> list[dict[str, Any]]:
        if not items:
            return items

        # Sau khi có record TBMT, server gắn thêm các block thiết bị và datasheet tương ứng
        # để UI có thể render dạng "1 TBMT -> nhiều thiết bị -> nhiều datasheet".
        attach_started_at = time.perf_counter()
        parsed_datasheet_groups: list[list[dict[str, Any]]] = []
        all_urls_by_key: dict[str, str] = {}
        parse_groups_started_at = time.perf_counter()
        for item in items:
            groups = self._parse_datasheet_groups(item.get("datasheet_url"))
            parsed_datasheet_groups.append(groups)
            for group in groups:
                for url in group["urls"]:
                    normalized = self._normalize_datasheet_url(url)
                    if normalized:
                        all_urls_by_key.setdefault(normalized, url)
        parse_groups_elapsed = round(time.perf_counter() - parse_groups_started_at, 4)

        load_maps_started_at = time.perf_counter()
        datasheet_metadata_map = repository.get_datasheet_metadata_map(list(all_urls_by_key))
        datasheet_content_map = repository.get_datasheet_content_map(list(all_urls_by_key), max_chars=12000)
        datasheet_raw_text_map = repository.get_datasheet_raw_text_map(list(all_urls_by_key), max_chars=0)
        datasheet_structured_spec_map = repository.get_datasheet_structured_spec_map(list(all_urls_by_key))
        datasheet_normalized_spec_map = repository.get_datasheet_normalized_spec_map(list(all_urls_by_key))
        load_maps_elapsed = round(time.perf_counter() - load_maps_started_at, 4)
        prefetch_started_at = time.perf_counter()
        datasheet_content_map = self._prefetch_live_datasheet_contents(
            urls=list(all_urls_by_key.values()),
            datasheet_content_map=datasheet_content_map,
            datasheet_raw_text_map=datasheet_raw_text_map,
            datasheet_structured_spec_map=datasheet_structured_spec_map,
            datasheet_normalized_spec_map=datasheet_normalized_spec_map,
        )
        prefetch_elapsed = round(time.perf_counter() - prefetch_started_at, 4)

        output: list[dict[str, Any]] = []
        build_rows_started_at = time.perf_counter()
        for item, groups in zip(items, parsed_datasheet_groups):
            device_rows = self._build_device_rows(
                technical_spec_text=str(item.get("technical_spec_text") or ""),
                fallback_label=str(item.get("product_type") or "Device"),
                datasheet_groups=groups,
                datasheet_content_map=datasheet_content_map,
                datasheet_raw_text_map=datasheet_raw_text_map,
                datasheet_structured_spec_map=datasheet_structured_spec_map,
                datasheet_normalized_spec_map=datasheet_normalized_spec_map,
                datasheet_metadata_map=datasheet_metadata_map,
            )
            device_rows = self._merge_duplicate_device_rows(device_rows)
            device_rows = self._sort_device_rows_for_display(device_rows)
            device_rows = self._assign_display_indexes(device_rows)
            enriched = dict(item)
            enriched["device_rows"] = device_rows
            output.append(enriched)
        build_rows_elapsed = round(time.perf_counter() - build_rows_started_at, 4)
        if hasattr(self, "server") and getattr(self.server, "logger", None):
            self.server.logger.info(
                "tbmt_attach_device_rows_profile",
                extra={
                    "event": "tbmt_attach_device_rows_profile",
                    "item_count": len(items),
                    "parsed_group_count": sum(len(groups) for groups in parsed_datasheet_groups),
                    "unique_datasheet_url_count": len(all_urls_by_key),
                    "metadata_hit_count": len(datasheet_metadata_map),
                    "content_hit_count": len(datasheet_content_map),
                    "raw_text_hit_count": len(datasheet_raw_text_map),
                    "structured_spec_hit_count": len(datasheet_structured_spec_map),
                    "normalized_spec_hit_count": len(datasheet_normalized_spec_map),
                    "parse_groups_seconds": parse_groups_elapsed,
                    "load_maps_seconds": load_maps_elapsed,
                    "prefetch_seconds": prefetch_elapsed,
                    "build_rows_seconds": build_rows_elapsed,
                    "total_elapsed_seconds": round(time.perf_counter() - attach_started_at, 4),
                },
            )
        return output

    def _build_device_rows(
        self,
        *,
        technical_spec_text: str,
        fallback_label: str,
        datasheet_groups: list[dict[str, Any]],
        datasheet_content_map: dict[str, str],
        datasheet_raw_text_map: dict[str, str] | None = None,
        datasheet_structured_spec_map: dict[str, list[dict[str, str]]] | None = None,
        datasheet_normalized_spec_map: dict[str, list[dict[str, str]]] | None = None,
        datasheet_metadata_map: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        # Đây là lõi hiển thị của trang detail:
        # tách spec theo device block, ghép datasheet vào từng block,
        # rồi lọc bỏ datasheet không còn phù hợp.
        datasheet_metadata_map = datasheet_metadata_map or {}
        datasheet_raw_text_map = datasheet_raw_text_map or {}
        datasheet_structured_spec_map = datasheet_structured_spec_map or {}
        datasheet_normalized_spec_map = datasheet_normalized_spec_map or {}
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
            requirement_block = self._build_requirement_block_for_spec_row(spec_row=spec)
            requirement_schema = (
                requirement_block.schema
                if requirement_block is not None
                and self._requirement_schema_has_constraints(requirement_block.schema)
                else None
            )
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
                            is_debug=is_debug,
                            group=datasheet_groups[next_group_position],
                            datasheet_content_map=datasheet_content_map,
                            datasheet_raw_text_map=datasheet_raw_text_map,
                            datasheet_structured_spec_map=datasheet_structured_spec_map,
                            datasheet_normalized_spec_map=datasheet_normalized_spec_map,
                            datasheet_metadata_map=datasheet_metadata_map,
                        )
                    )
                    next_group_position += 1
                group = datasheet_groups[group_match_position]
                next_group_position = group_match_position + 1

            datasheets = []
            if group is not None:
                for url in group["urls"]:
                    normalized_url = self._normalize_datasheet_url(url)
                    candidate_context = resolve_candidate_datasheet_context(
                        datasheet_url=url,
                        normalized_url=normalized_url,
                        product_type=str(spec.get("product_type") or fallback_label or "").strip() or None,
                        datasheet_content_map=datasheet_content_map,
                        datasheet_raw_text_map=datasheet_raw_text_map,
                        datasheet_structured_spec_map=datasheet_structured_spec_map,
                        datasheet_normalized_spec_map=datasheet_normalized_spec_map,
                        resolve_datasheet_content_fn=self._resolve_datasheet_content,
                    )
                    candidate_match = self._evaluate_requirement_match_for_datasheet(
                        requirement_block=requirement_block,
                        candidate_normalized_specs=candidate_context.normalized_specs,
                    )
                    datasheet_spec_text = self._build_datasheet_spec_text(
                        technical_spec_text=spec["technical_spec_text"],
                        datasheet_content=candidate_context.preview_text,
                        datasheet_raw_text=candidate_context.raw_text,
                        structured_specs=candidate_context.structured_specs,
                        normalized_specs=candidate_context.normalized_specs,
                        requirement_schema=requirement_schema,
                    )
                    datasheet_metadata = self._build_datasheet_entry_metadata(
                        is_debug=is_debug,
                        detector=dahua_detector,
                        url=url,
                        datasheet_content=(
                            candidate_context.raw_text
                            or candidate_context.preview_text
                            or self._render_structured_datasheet_specs(candidate_context.structured_specs)
                            or self._render_normalized_datasheet_specs(candidate_context.normalized_specs)
                        ),
                        datasheet_metadata_map=datasheet_metadata_map,
                    )
                    metadata_signals = " ".join(
                        value
                        for value in (
                            str(datasheet_metadata.get("product_name") or ""),
                            str(datasheet_metadata.get("supplier") or ""),
                            str(datasheet_metadata.get("product_subtype") or ""),
                            " ".join(
                                str(item or "").strip()
                                for item in (datasheet_metadata.get("capabilities") or [])
                                if str(item or "").strip()
                            ),
                            " ".join(
                                str(item or "").strip()
                                for item in (datasheet_metadata.get("secondary_product_types") or [])
                                if str(item or "").strip()
                            ),
                        )
                        if value
                    )
                    compatibility_content = (
                        datasheet_spec_text
                        or self._render_normalized_datasheet_specs(candidate_context.normalized_specs)
                        or self._render_structured_datasheet_specs(candidate_context.structured_specs)
                        or metadata_signals
                        or candidate_context.raw_text
                        or candidate_context.preview_text
                    )
                    if not self._is_datasheet_compatible_for_spec_row(
                        technical_spec_text=spec["technical_spec_text"],
                        device_name=spec["device_name"],
                        datasheet_url=url,
                        product_name=str(datasheet_metadata.get("product_name") or ""),
                        datasheet_content=compatibility_content,
                    ):
                        continue
                    datasheet_entry = {
                        "url": url,
                        "datasheet_spec_text": datasheet_spec_text,
                        **datasheet_metadata,
                    }
                    if candidate_match is not None:
                        datasheet_entry["match"] = candidate_match
                    datasheets.append(datasheet_entry)

            rows.append(
                {
                    "index": spec["index"],
                    "device_name": spec["device_name"],
                    "technical_spec_text": spec["technical_spec_text"],
                    "product_type": str(spec.get("product_type") or fallback_label or "Device").strip() or "Device",
                    "display_technical_spec_text": self._format_display_technical_spec_text(
                        spec["technical_spec_text"],
                        product_type=str(spec.get("product_type") or fallback_label or "Device").strip() or "Device",
                    ),
                    "datasheets": datasheets,
                }
            )

        while next_group_position < len(datasheet_groups):
            rows.append(
                self._build_orphan_datasheet_row(
                            is_debug=is_debug,
                    group=datasheet_groups[next_group_position],
                    datasheet_content_map=datasheet_content_map,
                    datasheet_raw_text_map=datasheet_raw_text_map,
                    datasheet_structured_spec_map=datasheet_structured_spec_map,
                    datasheet_normalized_spec_map=datasheet_normalized_spec_map,
                    datasheet_metadata_map=datasheet_metadata_map,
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
                "product_type": (fallback_label or "Device").strip() or "Device",
                "display_technical_spec_text": self._format_display_technical_spec_text(
                    fallback_text,
                    product_type=(fallback_label or "Device").strip() or "Device",
                ),
                "datasheets": [],
            }
        ]

    def _merge_duplicate_device_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return rows

        # UI thường nhận nhiều nguồn cùng một block.
        # Gom trùng ở đây để tránh lặp card và giữ datasheet list gọn hơn.
        merged_rows: list[dict[str, Any]] = []
        position_by_key: dict[tuple[str, str], int] = {}

        for row in rows:
            display_spec = re.sub(
                r"\s+",
                " ",
                str(row.get("display_technical_spec_text") or row.get("technical_spec_text") or "").strip(),
            )
            product_type = re.sub(r"\s+", " ", str(row.get("product_type") or "").strip())
            device_name = re.sub(r"\s+", " ", str(row.get("device_name") or row.get("label") or "").strip())
            merge_key = (display_spec, product_type, device_name)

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

            merged_datasheets = merged_row.setdefault("datasheets", [])
            existing_datasheet_keys = {
                (
                    self._normalize_datasheet_url(str(entry.get("url") or "")),
                    re.sub(r"\s+", " ", str(entry.get("datasheet_spec_text") or "").strip()),
                )
                for entry in merged_datasheets
            }
            for entry in (row.get("datasheets") or []):
                entry_key = (
                    self._normalize_datasheet_url(str(entry.get("url") or "")),
                    re.sub(r"\s+", " ", str(entry.get("datasheet_spec_text") or "").strip()),
                )
                if entry_key in existing_datasheet_keys:
                    continue
                merged_datasheets.append(dict(entry))
                existing_datasheet_keys.add(entry_key)

        return merged_rows

    @staticmethod
    def _sort_device_rows_for_display(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return rows
        # UI cần bám theo thứ tự block xuất hiện trong tài liệu gốc.
        # Sau bước merge_duplicate_device_rows, vị trí của từng row đầu tiên đã phản ánh đúng thứ tự nguồn,
        # nên ở đây chỉ trả lại theo input order thay vì re-sort theo product_type/index.
        return list(rows)

    @staticmethod
    def _assign_display_indexes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return rows
        output: list[dict[str, Any]] = []
        for position, row in enumerate(rows, start=1):
            enriched_row = dict(row)
            enriched_row["display_index"] = position
            output.append(enriched_row)
        return output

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
        is_debug: bool = False,
        group: dict[str, Any],
        datasheet_content_map: dict[str, str],
        datasheet_raw_text_map: dict[str, str] | None = None,
        datasheet_structured_spec_map: dict[str, list[dict[str, str]]] | None = None,
        datasheet_normalized_spec_map: dict[str, list[dict[str, str]]] | None = None,
        datasheet_metadata_map: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        # Nếu datasheet không khớp block nào, vẫn render nó như "orphan row"
        # để người dùng không bị mất dữ liệu tham chiếu.
        datasheet_metadata_map = datasheet_metadata_map or {}
        datasheet_raw_text_map = datasheet_raw_text_map or {}
        datasheet_structured_spec_map = datasheet_structured_spec_map or {}
        datasheet_normalized_spec_map = datasheet_normalized_spec_map or {}
        group_index = int(group["index"])
        device_name = str(group.get("device_name") or f"Item {group_index}").strip() or f"Item {group_index}"
        inferred_type = TbmtDeviceMatcher._infer_product_type_from_label(device_name) or "Device"
        datasheets = []
        for url in group["urls"]:
            normalized_url = self._normalize_datasheet_url(url)
            candidate_context = resolve_candidate_datasheet_context(
                datasheet_url=url,
                normalized_url=normalized_url,
                product_type=inferred_type,
                datasheet_content_map=datasheet_content_map,
                datasheet_raw_text_map=datasheet_raw_text_map,
                datasheet_structured_spec_map=datasheet_structured_spec_map,
                datasheet_normalized_spec_map=datasheet_normalized_spec_map,
                resolve_datasheet_content_fn=self._resolve_datasheet_content,
            )
            datasheet_spec_text = self._build_datasheet_spec_text(
                technical_spec_text="",
                datasheet_content=candidate_context.preview_text,
                datasheet_raw_text=candidate_context.raw_text,
                structured_specs=candidate_context.structured_specs,
                normalized_specs=candidate_context.normalized_specs,
            )
            datasheet_metadata = self._build_datasheet_entry_metadata(
                        is_debug=is_debug,
                        detector=dahua_detector,
                url=url,
                datasheet_content=(
                    candidate_context.raw_text
                    or candidate_context.preview_text
                    or self._render_structured_datasheet_specs(candidate_context.structured_specs)
                    or self._render_normalized_datasheet_specs(candidate_context.normalized_specs)
                ),
                datasheet_metadata_map=datasheet_metadata_map,
            )
            datasheets.append(
                {
                    "url": url,
                    "datasheet_spec_text": datasheet_spec_text,
                    **datasheet_metadata,
                }
            )
        technical_spec_text = f"{group_index} {device_name}"
        return {
            "index": group_index,
            "device_name": device_name,
            "technical_spec_text": technical_spec_text,
            "display_technical_spec_text": self._format_display_technical_spec_text(
                technical_spec_text,
                product_type=inferred_type,
            ),
            "product_type": inferred_type,
            "datasheets": datasheets,
        }

    def _repair_spec_rows_with_datasheet_hints(
        self,
        *,
        spec_rows: list[dict[str, Any]],
        datasheet_groups: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        # Một số file upload bị dính dòng của item kế bên.
        # Hàm này dùng hint từ datasheet groups để sửa lại block bị dính.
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
                    "product_type": TbmtDeviceMatcher._infer_product_type_from_label(split_result["device_name"]) or GENERIC_PRODUCT_TYPE,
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
        parser = self._get_requirement_parser()
        split_blocks = []
        for block in blocks:
            split_blocks.extend(parser._split_bundle_device_block_if_needed(block=block))
        return [
            {
                "index": block.index,
                "device_name": block.label,
                "technical_spec_text": block.text,
                "product_type": block.product_type,
            }
            for block in split_blocks
        ]

    def _build_requirement_block_for_spec_row(self, *, spec_row: dict[str, Any]):
        from src.ai.device_matcher import DeviceSpecBlock

        technical_spec = str(spec_row.get("technical_spec_text") or "").strip()
        product_type = str(spec_row.get("product_type") or "").strip()
        device_name = str(spec_row.get("device_name") or "").strip()
        if not technical_spec or not product_type:
            return None

        parser = self._get_requirement_parser()
        return parser.build_parsed_block_with_enrichment(
            block=DeviceSpecBlock(
                index=int(spec_row.get("index") or 0),
                label=device_name or product_type,
                text=technical_spec,
                product_type=product_type,
            ),
            request_id=f"tbmt-system-row-{int(spec_row.get('index') or 0)}",
            total_blocks=1,
            source_file=None,
            requested_product_type=None,
        )

    def _get_requirement_parser(self):
        parser = getattr(self, "_requirement_parser", None)
        if parser is not None:
            return parser

        from src.services.requirement_parser import TechnicalRequirementParser

        server = getattr(self, "server", None)
        parser = TechnicalRequirementParser(logger=getattr(server, "logger", None) if server else None)
        self._requirement_parser = parser
        return parser

    @staticmethod
    def _requirement_schema_has_constraints(schema: Any | None) -> bool:
        if schema is None:
            return False
        return bool(getattr(schema, "must_have", ()) or getattr(schema, "should_have", ()) or getattr(schema, "exclusions", ()))

    def _evaluate_requirement_match_for_datasheet(
        self,
        *,
        requirement_block: Any | None,
        candidate_normalized_specs: list[dict[str, Any]] | tuple[Any, ...] | None,
    ) -> dict[str, Any] | None:
        if requirement_block is None:
            return None
        schema = getattr(requirement_block, "schema", None)
        if not self._requirement_schema_has_constraints(schema):
            return None

        from src.services.requirement_matcher import RequirementMatcher

        matcher = getattr(self, "_requirement_matcher", None)
        if matcher is None:
            matcher = RequirementMatcher()
            self._requirement_matcher = matcher

        evaluation = matcher.evaluate(
            schema=schema,
            candidate_normalized_specs=list(candidate_normalized_specs or []),
        )
        payload = evaluation.to_dict()
        payload["explicit_required_evidence_count"] = sum(
            1
            for detail in (payload.get("details") or [])
            if str(detail.get("status") or "").strip() in {"matched", "mismatched"}
        )
        return payload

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
        # Chuyển chuỗi datasheet_url đã render trong DB thành các group có index, device_name và danh sách URL.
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
        return normalize_datasheet_url(value)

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

    @staticmethod
    def _render_normalized_datasheet_specs(normalized_specs: Any) -> str:
        return render_normalized_datasheet_specs(normalized_specs)

    @staticmethod
    def _render_structured_datasheet_specs(structured_specs: list[dict[str, str]] | None) -> str:
        return render_structured_datasheet_specs(structured_specs)

    def _build_datasheet_spec_text(
        self,
        *,
        technical_spec_text: str,
        datasheet_content: str,
        datasheet_raw_text: str = "",
        structured_specs: list[dict[str, str]] | None = None,
        normalized_specs: Any = None,
        requirement_schema: Any = None,
    ) -> str:
        return build_candidate_datasheet_spec_text(
            technical_spec_text=technical_spec_text,
            datasheet_content=datasheet_content,
            datasheet_raw_text=datasheet_raw_text,
            structured_specs=structured_specs,
            normalized_specs=normalized_specs,
            requirement_schema=requirement_schema,
        )

    @staticmethod
    def _dedupe_datasheet_spec_labels(value: str) -> str:
        return dedupe_datasheet_spec_labels(value)

    def _build_datasheet_entry_metadata(
        self,
        *,
        url: str,
        datasheet_content: str,
        datasheet_metadata_map: dict[str, dict[str, Any]],
        detector: Any = None,
        is_debug: bool = False,
    ) -> dict[str, Any]:
        from src.services.datasheet_metadata import resolve_datasheet_display_product_name

        normalized_url = self._normalize_datasheet_url(url)
        stored_metadata = datasheet_metadata_map.get(normalized_url, {})
        product_name = str(stored_metadata.get("product_name") or "").strip()
        supplier = str(stored_metadata.get("supplier") or "").strip()
        product_subtype = str(stored_metadata.get("product_subtype") or "").strip() or None
        capabilities = [
            str(value or "").strip()
            for value in (stored_metadata.get("capabilities") or [])
            if str(value or "").strip()
        ]
        secondary_product_types = [
            str(value or "").strip()
            for value in (stored_metadata.get("secondary_product_types") or [])
            if str(value or "").strip()
        ]
        product_name = resolve_datasheet_display_product_name(
            product_name=product_name,
            supplier=supplier,
            datasheet_content=datasheet_content,
        )

        from src.services.catalog_authority import CatalogAuthority
        authority = CatalogAuthority()
        is_editable = authority.is_editable(
            datasheet_url=url,
            supplier=supplier,
            product_name=product_name,
            datasheet_spec_text=datasheet_content,
            is_debug=is_debug,
        )

        return {
            "product_name": product_name,
            "supplier": supplier,
            "product_subtype": product_subtype,
            "capabilities": capabilities,
            "secondary_product_types": secondary_product_types,
            "editable": is_editable and self.server.settings.datasheet_spec_editing_enabled,
        }

    def _is_datasheet_compatible_for_spec_row(
        self,
        *,
        technical_spec_text: str,
        device_name: str,
        datasheet_url: str,
        product_name: str,
        datasheet_content: str,
    ) -> bool:
        from src.ai.device_matcher import TbmtDeviceMatcher
        from src.services.pipeline import TbmtPipeline

        inferred_type = TbmtDeviceMatcher._infer_product_type_from_label(device_name or "") or TbmtDeviceMatcher._infer_product_type_from_label(
            " ".join(value for value in (device_name, technical_spec_text) if value)
        )
        if not inferred_type:
            return True

        block_context = TbmtPipeline._normalize_match_text(" ".join(value for value in (device_name, technical_spec_text) if value))
        requires_compatibility_filter = (
            inferred_type == "Camera accessory"
        ) or (
            inferred_type == "Computer accessory"
        ) or (
            inferred_type == "Camera" and TbmtPipeline._camera_block_prefers_accessory(block_context)
        ) or (
            inferred_type == "Cable"
            and (
                TbmtPipeline._cable_block_prefers_connector(block_context)
                or TbmtPipeline._cable_block_prefers_electrical_cable(block_context)
                or TbmtPipeline._cable_block_prefers_networking_cable(block_context)
                or TbmtPipeline._cable_block_prefers_fiber_cable(block_context)
            )
        ) or (
            inferred_type in {"Monitor", "Computer", "Storage device", "Video recorder", "Video converter", "Media converter", "Network cabinet", "Fiber enclosure", "Conduit", "Transceiver module", "Biometric terminal", "Measurement instrument", "Computer accessory"}
        )
        if not requires_compatibility_filter:
            return True

        compatibility_product_name = " ".join(value for value in (product_name, datasheet_content) if value).strip()
        compatibility_content = datasheet_content
        if inferred_type == "Monitor":
            compatibility_product_name = product_name.strip() or datasheet_content.strip()
            compatibility_content = ""

        match = SimpleNamespace(
            product_type=inferred_type,
            product_name=compatibility_product_name,
            datasheet_url=datasheet_url,
        )
        return TbmtPipeline._is_vector_match_compatible(
            match=match,
            block_label=device_name,
            block_text=technical_spec_text,
            product_type=inferred_type,
        )

    @staticmethod
    def _extract_datasheet_product_name(datasheet_content: str) -> str:
        from src.services.datasheet_metadata import extract_datasheet_product_name

        return extract_datasheet_product_name(datasheet_content)

    @staticmethod
    def _extract_datasheet_content_field(datasheet_content: str, *labels: str) -> str:
        from src.services.datasheet_metadata import extract_datasheet_content_field

        return extract_datasheet_content_field(datasheet_content, *labels)

    @staticmethod
    def _is_generic_datasheet_product_name(value: str) -> bool:
        from src.services.datasheet_metadata import is_generic_datasheet_product_name

        return is_generic_datasheet_product_name(value)

    def _resolve_datasheet_content(
        self,
        *,
        url: str,
        datasheet_content_map: dict[str, str],
        datasheet_raw_text_map: dict[str, str] | None = None,
    ) -> str:
        # Ưu tiên raw text đã persist.
        # Chỉ khi thiếu mới thử fetch live từ web.
        normalized_url = self._normalize_datasheet_url(url)
        raw_text = (datasheet_raw_text_map or {}).get(normalized_url, "")
        if raw_text:
            return raw_text
        stored_content = datasheet_content_map.get(normalized_url, "")
        if not hasattr(self, "server"):
            return stored_content
        if not self._should_fetch_live_datasheet_text(url=url, datasheet_content=stored_content):
            return stored_content

        live_text = self._fetch_live_datasheet_text(url)
        return live_text or stored_content

    def _prefetch_live_datasheet_contents(
        self,
        *,
        urls: list[str],
        datasheet_content_map: dict[str, str],
        datasheet_raw_text_map: dict[str, str] | None = None,
        datasheet_structured_spec_map: dict[str, list[dict[str, str]]] | None = None,
        datasheet_normalized_spec_map: dict[str, list[dict[str, str]]] | None = None,
    ) -> dict[str, str]:
        # Đây là bước giảm latency cho UI:
        # chỉ fetch live với URL chưa có cache/raw text/spec, và có thể chạy song song.
        if not hasattr(self, "server") or not urls:
            return datasheet_content_map
        started_at = time.perf_counter()
        logger = getattr(self.server, "logger", None)
        datasheet_raw_text_map = datasheet_raw_text_map or {}
        datasheet_structured_spec_map = datasheet_structured_spec_map or {}
        datasheet_normalized_spec_map = datasheet_normalized_spec_map or {}

        urls_by_key: dict[str, str] = {}
        for url in urls:
            normalized_url = self._normalize_datasheet_url(url)
            if not normalized_url:
                continue
            urls_by_key.setdefault(normalized_url, url)

        if not urls_by_key:
            return datasheet_content_map

        candidates: list[tuple[str, str]] = []
        cached_count = 0
        skipped_raw_count = 0
        skipped_structured_count = 0
        skipped_normalized_count = 0
        skipped_not_live_count = 0
        for normalized_url, url in urls_by_key.items():
            if datasheet_raw_text_map.get(normalized_url):
                skipped_raw_count += 1
                continue
            if datasheet_structured_spec_map.get(normalized_url):
                skipped_structured_count += 1
                continue
            if datasheet_normalized_spec_map.get(normalized_url):
                skipped_normalized_count += 1
                continue
            stored_content = datasheet_content_map.get(normalized_url, "")
            cached = self.server.live_datasheet_text_cache.get(normalized_url)
            if cached is not None:
                cached_count += 1
                datasheet_content_map[normalized_url] = cached
                datasheet_raw_text_map[normalized_url] = cached
                continue
            if not self._should_fetch_live_datasheet_text(url=url, datasheet_content=stored_content):
                skipped_not_live_count += 1
                continue
            candidates.append((normalized_url, url))

        if logger is not None and hasattr(logger, "info"):
            logger.info(
                "live_datasheet_prefetch_planned",
                extra={
                    "event": "live_datasheet_prefetch_planned",
                    "input_url_count": len(urls),
                    "unique_url_count": len(urls_by_key),
                    "candidate_count": len(candidates),
                    "cached_count": cached_count,
                    "skipped_raw_count": skipped_raw_count,
                    "skipped_structured_count": skipped_structured_count,
                    "skipped_normalized_count": skipped_normalized_count,
                    "skipped_not_live_count": skipped_not_live_count,
                },
            )
        if not candidates:
            if logger is not None and hasattr(logger, "info"):
                logger.info(
                    "live_datasheet_prefetch_finished",
                    extra={
                        "event": "live_datasheet_prefetch_finished",
                        "candidate_count": 0,
                        "fetched_count": 0,
                        "elapsed_seconds": round(time.perf_counter() - started_at, 4),
                    },
                )
            return datasheet_content_map

        max_workers = min(LIVE_DATASHEET_FETCH_MAX_WORKERS, len(candidates))
        fetched_count = 0
        if max_workers <= 1:
            for normalized_url, url in candidates:
                live_text = self._fetch_live_datasheet_text(url)
                if live_text:
                    fetched_count += 1
                    datasheet_content_map[normalized_url] = live_text
                    datasheet_raw_text_map[normalized_url] = live_text
            if logger is not None and hasattr(logger, "info"):
                logger.info(
                    "live_datasheet_prefetch_finished",
                    extra={
                        "event": "live_datasheet_prefetch_finished",
                        "candidate_count": len(candidates),
                        "fetched_count": fetched_count,
                        "max_workers": max_workers,
                        "elapsed_seconds": round(time.perf_counter() - started_at, 4),
                    },
                )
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
                    fetched_count += 1
                    datasheet_content_map[normalized_url] = live_text
                    datasheet_raw_text_map[normalized_url] = live_text
        if logger is not None and hasattr(logger, "info"):
            logger.info(
                "live_datasheet_prefetch_finished",
                extra={
                    "event": "live_datasheet_prefetch_finished",
                    "candidate_count": len(candidates),
                    "fetched_count": fetched_count,
                    "max_workers": max_workers,
                    "elapsed_seconds": round(time.perf_counter() - started_at, 4),
                },
            )
        return datasheet_content_map

    def _should_fetch_live_datasheet_text(self, *, url: str, datasheet_content: str) -> bool:
        # Chỉ fetch live khi nội dung hiện có đủ giống preview/cached placeholder,
        # tránh tải lại những URL đã có text hữu ích.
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
        from src.files.extractor import (
            DocumentTextExtractor,
            UnsupportedFormatError,
            build_empty_extraction_error_message,
        )

        # Fallback cuối cùng cho UI: tải live datasheet, extract text,
        # rồi cache lại vào memory và DB nếu lấy được nội dung hợp lệ.
        started_at = time.perf_counter()
        logger = getattr(self.server, "logger", None)
        normalized_url = self._normalize_datasheet_url(url)
        cached = self.server.live_datasheet_text_cache.get(normalized_url)
        if cached is not None:
            if logger is not None and hasattr(logger, "info"):
                logger.info(
                    "live_datasheet_fetch_timed",
                    extra={
                        "event": "live_datasheet_fetch_timed",
                        "datasheet_url": url,
                        "cache_hit": True,
                        "success": bool(cached),
                        "text_length": len(cached or ""),
                        "elapsed_seconds": round(time.perf_counter() - started_at, 4),
                    },
                )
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
                request_url = canonicalize_icecat_html_page_url(url) or url
                request = urllib.request.Request(
                    request_url,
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
        if extracted_text:
            self._persist_live_datasheet_text(url=url, raw_text=extracted_text)
        if logger is not None and hasattr(logger, "info"):
            logger.info(
                "live_datasheet_fetch_timed",
                extra={
                    "event": "live_datasheet_fetch_timed",
                    "datasheet_url": url,
                    "cache_hit": False,
                    "success": bool(extracted_text),
                    "text_length": len(extracted_text or ""),
                    "elapsed_seconds": round(time.perf_counter() - started_at, 4),
                },
            )
        return extracted_text

    def _persist_live_datasheet_text(self, *, url: str, raw_text: str) -> None:
        if not raw_text or not hasattr(self, "server") or not getattr(self.server, "session_factory", None):
            return
        try:
            from src.db.repository import DatasheetTextCacheInsertData, TbmtHardwareRepository

            with self.server.session_factory() as session:
                repository = TbmtHardwareRepository(session)
                repository.upsert_datasheet_text_cache(
                    [DatasheetTextCacheInsertData(datasheet_url=url, raw_text=raw_text)]
                )
        except Exception as exc:  # pragma: no cover - defensive persistence fallback
            self.server.logger.warning(
                "live_datasheet_persist_failed",
                extra={
                    "event": "live_datasheet_persist_failed",
                    "datasheet_url": url,
                    "error": str(exc),
                },
            )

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

    def _serve_datasheet_specs(self, query: str) -> None:
        from src.db.repository import TbmtHardwareRepository
        from src.services.dahua_datasheet_detection import DahuaDatasheetDetector

        params = parse_qs(query)
        url = self._clean_param(params.get("url", [None])[0])
        if not url:
            raise ValueError("url is required")

        dahua_detector = DahuaDatasheetDetector()
        
        with self.server.session_factory() as session:
            repo = TbmtHardwareRepository(session)
            n_url = repo._normalize_datasheet_url(url)
            
            # 1. Effective specs
            effective_map = repo.get_effective_datasheet_normalized_spec_map([url])
            effective_specs = effective_map.get(n_url, {})

            # 2. Raw overrides
            override_map = repo.get_datasheet_spec_override_map([url])
            overrides = override_map.get(n_url, [])

            # 3. PDF Exports
            pdf_exports = repo.list_datasheet_pdf_exports(url)

            # 4. Dahua Detection
            metadata_map = repo.get_datasheet_metadata_map([n_url])
            metadata = metadata_map.get(n_url, {})
            
            content_map = repo.get_datasheet_content_map([n_url], max_chars=2000)
            content = content_map.get(n_url, "")
            dahua_detection = dahua_detector.detect(
                datasheet_url=url,
                supplier=metadata.get("supplier"),
                product_name=metadata.get("product_name"),
                datasheet_spec_text=content,
            )

            from src.services.catalog_authority import CatalogAuthority
            authority = CatalogAuthority()
            is_debug = "1" in params.get("debug", [])
            is_editable = authority.is_editable(
                datasheet_url=url,
                supplier=metadata.get("supplier"),
                product_name=metadata.get("product_name"),
                datasheet_spec_text=content,
                is_debug=is_debug,
            )

            if "product_name" not in effective_specs and metadata.get("product_name"):
                effective_specs["product_name"] = {
                    "field_name": "product_name",
                    "display_label": "Product Name",
                    "value": metadata["product_name"],
                    "normalized_value": metadata["product_name"],
                    "value_kind": "text",
                    "comparator": "contains",
                    "source_label": "Model",
                    "old_value": metadata["product_name"],
                }

            if is_editable:
                raw_text_map = repo.get_datasheet_raw_text_map([n_url], max_chars=0)
                structured_spec_map = repo.get_datasheet_structured_spec_map([n_url])
                pdf_bytes = None
                editable_raw_text = raw_text_map.get(n_url, "")
                if getattr(self.server.settings, "datasheet_pdf_export_enabled", False):
                    try:
                        from src.services.datasheet_pdf_export import DatasheetPdfExportService

                        exporter = DatasheetPdfExportService(
                            settings=self.server.settings,
                            repository=repo,
                            logger=self.server.logger,
                        )
                        pdf_bytes = exporter._fetch_original_pdf(url)
                        pdf_text = self._extract_pdf_text_for_editable_specs(pdf_bytes)
                        if pdf_text:
                            editable_raw_text = pdf_text
                    except Exception as exc:
                        self.server.logger.warning(
                            f"Editable field PDF anchor resolution skipped: {exc}"
                        )

                from src.services.datasheet_editable_fields import build_editable_datasheet_specs

                deleted_field_names = {
                    ovr.field_name
                    for ovr in overrides
                    if getattr(ovr, "is_deleted", False)
                }
                editable_existing_specs = {
                    field_name: spec
                    for field_name, spec in effective_specs.items()
                    if not self._needs_editable_pdf_metadata_backfill(spec)
                }
                editable_specs = build_editable_datasheet_specs(
                    structured_specs=structured_spec_map.get(n_url, []),
                    raw_text=editable_raw_text,
                    content_preview=content,
                    existing_specs=editable_existing_specs,
                    deleted_field_names=deleted_field_names,
                    pdf_bytes=pdf_bytes,
                )
                for field_name, spec in editable_specs.items():
                    if field_name in effective_specs:
                        self._backfill_effective_spec_pdf_metadata(effective_specs[field_name], spec)
                    else:
                        effective_specs[field_name] = spec

            payload = {
                "url": url,
                "normalized_url": n_url,
                "effective_specs": effective_specs,
                "overrides": [self._record_to_json_payload(o) for o in overrides],
                "has_overrides": bool(overrides),
                "pdf_exports": [self._record_to_json_payload(e) for e in pdf_exports],
                "detection": {
                    "is_dahua": dahua_detection.is_dahua_datasheet,
                    "confidence": dahua_detection.confidence,
                    "signals": dahua_detection.signals,
                },
                "editable": is_editable and self.server.settings.datasheet_spec_editing_enabled,
                "pdf_edit_mode": self._datasheet_pdf_edit_mode(is_editable=is_editable),
            }
            payload["pdf_anchor_ui_enabled"] = payload["pdf_edit_mode"] == "patch"
            self._send_json(HTTPStatus.OK, payload)

    def _datasheet_pdf_edit_mode(self, *, is_editable: bool) -> str:
        if not is_editable:
            return "none"
        settings = self.server.settings
        if not getattr(settings, "datasheet_pdf_export_enabled", False):
            return "none"
        if (
            getattr(settings, "mineru_datasheet_template_export_enabled", True)
            or getattr(settings, "dahua_datasheet_template_export_enabled", True)
        ):
            return "template"
        return "patch"

    @staticmethod
    def _extract_pdf_text_for_editable_specs(pdf_bytes: bytes | None) -> str:
        if not pdf_bytes:
            return ""
        try:
            import fitz

            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        except Exception:
            return ""

        try:
            return "\n".join(page.get_text("text") for page in doc)
        except Exception:
            return ""
        finally:
            doc.close()

    @staticmethod
    def _needs_editable_pdf_metadata_backfill(spec: Any) -> bool:
        return (
            isinstance(spec, dict)
            and bool(spec.get("is_override"))
            and bool(spec.get("value"))
            and not (spec.get("old_value") or spec.get("rects_json"))
        )

    @staticmethod
    def _backfill_effective_spec_pdf_metadata(target: Any, source: Mapping[str, Any]) -> None:
        if not isinstance(target, dict) or not isinstance(source, Mapping):
            return
        for key in (
            "old_value",
            "old_normalized_value",
            "page_number",
            "text_anchor",
            "rects_json",
            "pdf_anchor_status",
            "pdf_anchor_candidates",
        ):
            if not target.get(key) and source.get(key):
                target[key] = source[key]

    def _serve_datasheet_specs_auto_draft(self) -> None:
        from src.services.dahua_datasheet_auto_draft import DahuaDatasheetAutoDraftService
        
        payload = self._parse_json_request_body()
        if not isinstance(payload, dict):
            raise ValueError("Invalid request body")
            
        url = self._clean_param(payload.get("url"))
        generated_specs = payload.get("generated_specs", {})
        
        if not url:
            raise ValueError("url is required")
            
        service = DahuaDatasheetAutoDraftService(settings=self.server.settings)
        result = service.generate_draft(generated_specs=generated_specs)
        
        self._send_json(HTTPStatus.OK, {
            "proposed_changes": [
                {
                    "field_name": c.field_name,
                    "display_label": c.display_label,
                    "old_value": c.old_value,
                    "new_value": c.new_value,
                    "confidence": c.confidence,
                    "note": c.note,
                }
                for c in result.proposed_changes
            ],
            "delete_fields": result.delete_fields,
            "effective_draft": result.effective_draft,
            "patch_candidates": result.patch_candidates,
            "warnings": result.warnings,
            "confidence": result.confidence
        })

    def _build_datasheet_spec_override_items_from_changes(
        self,
        *,
        url: str,
        changes: list[Any],
        revision: int,
    ) -> list[Any]:
        from src.db.repository import DatasheetSpecOverrideInsertData

        override_items: list[Any] = []
        for chg in changes:
            if not isinstance(chg, dict):
                continue
            field_name = self._clean_param(chg.get("field_name"))
            if not field_name:
                continue

            override_items.append(DatasheetSpecOverrideInsertData(
                datasheet_url=url,
                field_name=field_name,
                display_label=self._clean_param(chg.get("display_label")),
                value=self._clean_param(chg.get("value")),
                normalized_value=self._clean_param(chg.get("normalized_value")),
                unit=self._clean_param(chg.get("unit")),
                value_kind=self._clean_param(chg.get("value_kind")),
                comparator=self._clean_param(chg.get("comparator")),
                source_label=self._clean_param(chg.get("source_label")),
                source_text=self._clean_param(chg.get("source_text")),
                old_value=self._clean_param(chg.get("old_value")),
                old_normalized_value=self._clean_param(chg.get("old_normalized_value")),
                note=self._clean_param(chg.get("note")),
                is_deleted=bool(chg.get("is_deleted")),
                revision=revision,
                source_kind=self._clean_param(chg.get("source_kind") or "manual"),
                confidence=parse_float(chg.get("confidence"), 1.0),
                page_number=self._parse_optional_positive_int(chg.get("page_number")),
                text_anchor=self._clean_param(chg.get("text_anchor")),
                rects_json=self._clean_param(chg.get("rects_json")),
            ))
        return override_items

    def _merge_datasheet_pdf_overrides(
        self,
        *,
        repo: Any,
        url: str,
        normalized_url: str,
        override_items: list[Any],
    ) -> list[Any]:
        current_overrides_map = repo.get_datasheet_spec_override_map([url])
        current_overrides = list(current_overrides_map.get(normalized_url, []))

        # Older rows may not have patch anchors because they were saved before
        # PDF patch metadata was enforced; do not let those stale rows block
        # a new preview/export unless the user is editing that field again.
        needs_patch_metadata = any(
            not getattr(ovr, "is_deleted", False)
            and getattr(ovr, "value", None)
            and not (getattr(ovr, "old_value", None) or getattr(ovr, "rects_json", None))
            for ovr in [*current_overrides, *override_items]
        ) or any(
            str(getattr(ovr, "field_name", "") or "").strip() == "built_in_ir_led_max_ir_distance"
            for ovr in [*current_overrides, *override_items]
        )
        patch_specs = (
            self._build_datasheet_pdf_patch_spec_map(
                repo=repo,
                url=url,
                normalized_url=normalized_url,
            )
            if needs_patch_metadata
            else {}
        )
        requested_fields = {ovr.field_name for ovr in override_items}
        merged_overrides = {
            enriched.field_name: enriched
            for ovr in current_overrides
            if ovr.field_name not in requested_fields
            for enriched in [self._enrich_pdf_override_metadata(ovr, patch_specs)]
            if enriched.is_deleted or enriched.old_value or enriched.rects_json
        }
        for ovr in override_items:
            enriched = self._enrich_pdf_override_metadata(ovr, patch_specs)
            merged_overrides[enriched.field_name] = enriched
        return self._expand_pdf_override_aliases(list(merged_overrides.values()), patch_specs)

    def _build_datasheet_pdf_patch_spec_map(
        self,
        *,
        repo: Any,
        url: str,
        normalized_url: str,
    ) -> dict[str, dict[str, Any]]:
        if not getattr(self.server.settings, "datasheet_pdf_export_enabled", False):
            return {}
        try:
            from src.services.datasheet_pdf_export import DatasheetPdfExportService
            from src.services.datasheet_editable_fields import build_editable_datasheet_specs

            exporter = DatasheetPdfExportService(
                settings=self.server.settings,
                repository=repo,
                logger=self.server.logger,
            )
            pdf_bytes = exporter._fetch_original_pdf(url)
            pdf_text = self._extract_pdf_text_for_editable_specs(pdf_bytes)
            raw_text = pdf_text or repo.get_datasheet_raw_text_map([normalized_url], max_chars=0).get(normalized_url, "")
            structured_specs = repo.get_datasheet_structured_spec_map([normalized_url]).get(normalized_url, [])
            return build_editable_datasheet_specs(
                structured_specs=structured_specs,
                raw_text=raw_text,
                pdf_bytes=pdf_bytes,
            )
        except Exception as exc:
            self.server.logger.warning(f"PDF patch metadata enrichment skipped: {exc}")
            return {}

    def _enrich_pdf_override_metadata(self, override: Any, patch_specs: dict[str, dict[str, Any]]) -> Any:
        if (
            getattr(override, "is_deleted", False)
            or getattr(override, "old_value", None)
            or getattr(override, "rects_json", None)
            or not getattr(override, "value", None)
        ):
            return override

        spec = self._patch_spec_for_override(override, patch_specs)
        if not spec:
            return override

        old_value = self._clean_param(spec.get("old_value") or spec.get("value"))
        if not old_value or old_value == getattr(override, "value", None):
            return override

        data = {
            name: getattr(override, name, None)
            for name in (
                "field_name",
                "display_label",
                "value",
                "normalized_value",
                "unit",
                "value_kind",
                "comparator",
                "source_label",
                "source_text",
                "old_value",
                "old_normalized_value",
                "note",
                "is_deleted",
                "revision",
                "source_kind",
                "confidence",
                "page_number",
                "text_anchor",
                "rects_json",
            )
        }
        data["old_value"] = old_value
        data["old_normalized_value"] = self._clean_param(
            spec.get("old_normalized_value") or spec.get("normalized_value") or old_value
        )
        data["page_number"] = data["page_number"] or self._parse_optional_positive_int(spec.get("page_number"))
        data["text_anchor"] = data["text_anchor"] or self._clean_param(
            spec.get("text_anchor") or spec.get("source_label") or spec.get("display_label")
        )
        data["rects_json"] = data["rects_json"] or self._clean_param(spec.get("rects_json"))
        return SimpleNamespace(**data)

    @staticmethod
    def _patch_spec_for_override(override: Any, patch_specs: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        field_name = str(getattr(override, "field_name", "") or "").strip()
        if field_name in patch_specs:
            return patch_specs[field_name]
        aliases = {
            "built_in_ir_led_max_ir_distance": (
                "built_in_ir_led_max_ir_distance",
                "camera_ir_distance",
                "ir_distance",
                "ir_range_m",
            ),
        }
        for alias in aliases.get(field_name, ()):
            if alias in patch_specs:
                return patch_specs[alias]
        return None

    def _expand_pdf_override_aliases(
        self,
        overrides: list[Any],
        patch_specs: dict[str, dict[str, Any]],
    ) -> list[Any]:
        field_names = {str(getattr(ovr, "field_name", "") or "").strip() for ovr in overrides}
        output = list(overrides)
        for override in overrides:
            if str(getattr(override, "field_name", "") or "").strip() != "built_in_ir_led_max_ir_distance":
                continue
            if getattr(override, "is_deleted", False) or not getattr(override, "value", None):
                continue
            if "camera_ir_distance" in field_names:
                continue
            spec = patch_specs.get("camera_ir_distance") or patch_specs.get("ir_distance")
            if not spec:
                continue
            old_value = self._clean_param(spec.get("old_value") or spec.get("value"))
            if not old_value or old_value == getattr(override, "value", None):
                continue
            output.append(SimpleNamespace(
                field_name="camera_ir_distance",
                display_label=spec.get("display_label") or "Camera - IR Distance",
                value=getattr(override, "value", None),
                normalized_value=getattr(override, "normalized_value", None) or getattr(override, "value", None),
                unit=getattr(override, "unit", None),
                value_kind=getattr(override, "value_kind", None) or "text",
                comparator=getattr(override, "comparator", None),
                source_label=spec.get("source_label") or spec.get("display_label") or "IR Distance",
                source_text=spec.get("source_text"),
                old_value=old_value,
                old_normalized_value=spec.get("old_normalized_value") or spec.get("normalized_value") or old_value,
                note=None,
                is_deleted=False,
                revision=getattr(override, "revision", None),
                source_kind="alias_pdf_patch",
                confidence=getattr(override, "confidence", None) or 1.0,
                page_number=self._parse_optional_positive_int(spec.get("page_number")),
                text_anchor=spec.get("text_anchor") or spec.get("source_label") or "IR Distance",
                rects_json=spec.get("rects_json"),
            ))
        return output

    def _ensure_datasheet_edit_allowed(
        self,
        *,
        repo: Any,
        url: str,
        normalized_url: str,
        is_debug: bool,
    ) -> bool:
        metadata_map = repo.get_datasheet_metadata_map([normalized_url])
        metadata = metadata_map.get(normalized_url, {})
        content_map = repo.get_datasheet_content_map([normalized_url], max_chars=2000)
        content = content_map.get(normalized_url, "")

        from src.services.catalog_authority import CatalogAuthority
        authority = CatalogAuthority()
        return authority.is_editable(
            datasheet_url=url,
            supplier=metadata.get("supplier"),
            product_name=metadata.get("product_name"),
            datasheet_spec_text=content,
            is_debug=is_debug,
        )

    def _serve_datasheet_pdf_draft_preview(self) -> None:
        from src.db.repository import TbmtHardwareRepository
        from src.services.datasheet_pdf_export import (
            DatasheetPdfExportService,
            PdfPatchError,
        )

        payload = self._parse_json_request_body()
        if not isinstance(payload, dict):
            raise ValueError("Invalid request body")

        url = self._clean_param(payload.get("url"))
        changes = payload.get("changes", [])
        token = self._clean_param(self.headers.get("X-TBMT-Edit-Token") or payload.get("token"))
        if not url:
            raise ValueError("url is required")
        if not isinstance(changes, list):
            raise ValueError("changes must be a list")

        expected_token = self.server.settings.datasheet_edit_token
        if expected_token and token != expected_token:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid edit token"})
            return

        with self.server.session_factory() as session:
            repo = TbmtHardwareRepository(session)
            normalized_url = repo._normalize_datasheet_url(url)
            is_debug = str(payload.get("debug", "")) == "1"
            if not self._ensure_datasheet_edit_allowed(
                repo=repo,
                url=url,
                normalized_url=normalized_url,
                is_debug=is_debug,
            ):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"error": "Datasheet is not recognized as editable. Preview not permitted."},
                )
                return

            revision = repo.get_next_datasheet_spec_revision(url)
            override_items = self._build_datasheet_spec_override_items_from_changes(
                url=url,
                changes=changes,
                revision=revision,
            )
            if not override_items:
                self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "No changes to preview", "code": "NO_CHANGES"})
                return

            merged_overrides = self._merge_datasheet_pdf_overrides(
                repo=repo,
                url=url,
                normalized_url=normalized_url,
                override_items=override_items,
            )
            exporter = DatasheetPdfExportService(
                settings=self.server.settings,
                repository=repo,
                logger=self.server.logger,
            )
            try:
                pdf_bytes = exporter.preview_pdf(
                    datasheet_url=url,
                    overrides=merged_overrides,
                )
            except PdfPatchError as exc:
                self._send_json(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    {"error": exc.message, "code": exc.code},
                )
                return
            except Exception as exc:
                self.server.logger.exception(f"PDF preview unexpected error: {exc}")
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": "PDF preview failed unexpectedly."},
                )
                return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/pdf")
        self.send_header(
            "Content-Disposition",
            self._build_pdf_content_disposition(
                disposition="inline",
                file_name=f"preview-{Path(urlparse(url).path).name or 'datasheet.pdf'}",
            ),
        )
        self.send_header("Content-Length", str(len(pdf_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(pdf_bytes)

    def _serve_datasheet_specs_patch(self) -> None:
        from src.db.repository import (
            TbmtHardwareRepository,
            DatasheetSpecOverrideEventInsertData,
        )

        payload = self._parse_json_request_body()
        if not isinstance(payload, dict):
            raise ValueError("Invalid request body")

        url = self._clean_param(payload.get("url"))
        changes = payload.get("changes", [])
        token = self._clean_param(self.headers.get("X-TBMT-Edit-Token") or payload.get("token"))
        auto_export_pdf = bool(payload.get("auto_export_pdf", True))

        if not url:
            raise ValueError("url is required")
        if not isinstance(changes, list):
            raise ValueError("changes must be a list")

        # Security: token check
        expected_token = self.server.settings.datasheet_edit_token
        if expected_token and token != expected_token:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid edit token"})
            return

        with self.server.session_factory() as session:
            repo = TbmtHardwareRepository(session)
            n_url = repo._normalize_datasheet_url(url)

            # Critical Fix 1: authority gate rejects non-editable datasheets.
            is_debug = str(payload.get("debug", "")) == "1"
            if not self._ensure_datasheet_edit_allowed(
                repo=repo,
                url=url,
                normalized_url=n_url,
                is_debug=is_debug,
            ):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {
                        "error": "Datasheet is not recognized as editable. Edit not permitted.",
                    },
                )
                return

            # Build override / event items
            revision = repo.get_next_datasheet_spec_revision(url)
            override_items = self._build_datasheet_spec_override_items_from_changes(
                url=url,
                changes=changes,
                revision=revision,
            )
            event_items: list[DatasheetSpecOverrideEventInsertData] = []

            for chg in changes:
                if not isinstance(chg, dict):
                    continue
                field_name = self._clean_param(chg.get("field_name"))
                if not field_name:
                    continue

                event_items.append(DatasheetSpecOverrideEventInsertData(
                    datasheet_url=url,
                    field_name=field_name,
                    action="delete" if chg.get("is_deleted") else "upsert",
                    revision=revision,
                    previous_payload_json=None,
                    new_payload_json=json.dumps(chg),
                    source_kind=self._clean_param(chg.get("source_kind") or "manual"),
                    confidence=parse_float(chg.get("confidence"), 1.0),
                ))

            # Critical Fix 2: Generate PDF BEFORE any DB write.
            # If PDF generation fails, return error and no DB changes are committed.
            export_result = None
            if auto_export_pdf and self.server.settings.datasheet_pdf_export_enabled:
                from src.services.datasheet_pdf_export import (
                    DatasheetPdfExportService,
                    PdfPatchError,
                )
                exporter = DatasheetPdfExportService(
                    settings=self.server.settings,
                    repository=repo,
                    logger=self.server.logger,
                )
                merged_overrides = self._merge_datasheet_pdf_overrides(
                    repo=repo,
                    url=url,
                    normalized_url=n_url,
                    override_items=override_items,
                )

                try:
                    # export_pdf uses commit=False internally — no DB write yet
                    export_result_data = exporter.export_pdf(
                        datasheet_url=url,
                        overrides=merged_overrides,
                        revision=revision,
                    )
                except PdfPatchError as exc:
                    self._send_json(
                        HTTPStatus.UNPROCESSABLE_ENTITY,
                        {"error": exc.message, "code": exc.code},
                    )
                    return
                except Exception as exc:
                    self.server.logger.exception(f"PDF export unexpected error: {exc}")
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": "PDF export failed unexpectedly. Override not saved."},
                    )
                    return

                if export_result_data:
                    export_result = {
                        "export_id": export_result_data.export_id,
                        "file_name": export_result_data.file_name,
                        "file_size": export_result_data.file_size,
                    }

            # Critical Fix 3: Single atomic commit — overrides + events + PDF in one shot.
            # PDF row was staged with commit=False inside export_pdf(), so it is included here.
            if override_items:
                repo.upsert_datasheet_spec_overrides(override_items, commit=False)
            if event_items:
                repo.insert_datasheet_spec_override_events(event_items, commit=False)
            session.commit()

        self._send_json(HTTPStatus.OK, {
            "status": "ok",
            "revision": revision,
            "export": export_result,
        })

    def _serve_datasheet_pdf_export_download(self, query: str) -> None:
        self._serve_datasheet_pdf_export_blob(query, disposition="attachment")

    def _serve_datasheet_pdf_export_preview(self, query: str) -> None:
        self._serve_datasheet_pdf_export_blob(query, disposition="inline")

    def _serve_datasheet_pdf_export_blob(self, query: str, *, disposition: str) -> None:
        from src.db.repository import TbmtHardwareRepository

        params = parse_qs(query)
        export_id_str = self._clean_param(params.get("id", [None])[0])
        if not export_id_str:
            raise ValueError("id is required")
        
        export_id = int(export_id_str)
        
        with self.server.session_factory() as session:
            repo = TbmtHardwareRepository(session)
            export = repo.get_datasheet_pdf_export(export_id)
            if export is None or not export.pdf_bytes:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Export or PDF blob not found"})
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", export.pdf_mime_type or "application/pdf")
            self.send_header(
                "Content-Disposition",
                self._build_pdf_content_disposition(
                    disposition=disposition,
                    file_name=export.exported_file_name or "datasheet.pdf",
                ),
            )
            self.send_header("Content-Length", str(len(export.pdf_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(export.pdf_bytes)

    @staticmethod
    def _build_pdf_content_disposition(*, disposition: str, file_name: str) -> str:
        safe_disposition = "inline" if disposition == "inline" else "attachment"
        safe_name = re.sub(r'[\r\n"]+', "_", str(file_name or "datasheet.pdf")).strip() or "datasheet.pdf"
        return f'{safe_disposition}; filename="{safe_name}"'

    def _serve_tbmt_detail(self, item_id: int) -> None:
        from src.db.repository import TbmtHardwareRepository
        from urllib.parse import urlparse, parse_qs
        parsed_path = urlparse(self.path)
        query_params = parse_qs(parsed_path.query)
        is_debug = "1" in query_params.get("debug", [])

        with self.server.session_factory() as session:
            repository = TbmtHardwareRepository(session)
            item = repository.get_by_id(item_id)
            if item is None:
                payload = None
            else:
                serialized_item = self._serialize_tbmt_record(item)
                attached_items = self._attach_device_rows(
                    [serialized_item],
                    repository=repository,
                    is_debug=is_debug,
                )
                payload = attached_items[0] if attached_items else serialized_item
        if payload is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"TBMT id {item_id} not found"})
            return
        self._send_json(HTTPStatus.OK, payload)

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
                # Inject editable flag for UI
        from src.services.catalog_authority import CatalogAuthority
        authority = CatalogAuthority()
        is_debug = "1" in params.get("debug", [])
        for item in payload.get("items", []):
            ds_url = item.get("datasheet_url")
            if ds_url:
                is_editable = authority.is_editable(
                    datasheet_url=ds_url,
                    supplier=item.get("supplier"),
                    product_name=item.get("product_name") or item.get("matched_product_name"),
                    datasheet_spec_text=item.get("datasheet_spec_text") or item.get("content"),
                    is_debug=is_debug,
                )
                item["editable"] = is_editable and self.server.settings.datasheet_spec_editing_enabled
        self._send_json(HTTPStatus.OK, payload)

    def _serve_requirement_parser_metrics(self, query: str, *, as_html: bool = False) -> None:
        params = parse_qs(query)
        request_id = self._clean_param(params.get("request_id", [None])[0])
        top_fields = parse_positive_int(
            params.get("top_fields", [None])[0],
            default=10,
            minimum=1,
            maximum=50,
        )
        report = self._get_requirement_parser_metrics_report(
            request_id=request_id,
            top_fields=top_fields,
        )
        if as_html:
            self._send_html(
                HTTPStatus.OK,
                self._render_requirement_parser_metrics_html(report),
            )
            return
        self._send_json(HTTPStatus.OK, report)

    def _serve_requirement_parser_labels(self) -> None:
        # Endpoint này nhận nhãn hồi cứu từ UI/admin,
        # rồi trả lại report mới nhất để kiểm tra parser quality ngay.
        payload = self._parse_json_request_body()
        request_id = None
        block_index = None
        top_fields = 10
        if isinstance(payload, dict):
            request_id = self._clean_param(payload.get("request_id"))
            block_index = self._parse_optional_positive_int(payload.get("block_index"))
            top_fields = parse_positive_int(
                str(payload.get("top_fields")) if payload.get("top_fields") is not None else None,
                default=10,
                minimum=1,
                maximum=50,
            )

        apply_result = self._apply_requirement_parser_label_payload(
            payload=payload,
            request_id=request_id,
            block_index=block_index,
        )
        effective_request_id = request_id
        if not effective_request_id and int(apply_result.get("request_count") or 0) == 1:
            requests = list(apply_result.get("requests") or [])
            if requests:
                effective_request_id = self._clean_param(requests[0].get("request_id"))

        response_payload: dict[str, Any] = {"apply": apply_result}
        if effective_request_id:
            response_payload["report"] = self._get_requirement_parser_metrics_report(
                request_id=effective_request_id,
                top_fields=top_fields,
            )
        self._send_json(HTTPStatus.OK, response_payload)

    def _serve_datasheet_search_upload(self) -> None:
        # Upload requirement/datasheet là luồng nặng nhất của UI:
        # đọc multipart, validate kích thước, rồi gọi use case riêng để làm phần nghiệp vụ.
        request_started_at = time.perf_counter()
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
        pdf_backend = self._resolve_upload_pdf_backend(fields.get("pdf_backend"))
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
        extract_only = self._parse_bool_field(fields.get("extract_only"), default=False)

        use_case = self._build_upload_requirement_search_use_case(extract_only=extract_only)
        self._last_upload_structured_document = None
        self._last_upload_extract_metadata = {}
        use_case_started_at = time.perf_counter()
        result = use_case.execute(
            filename=str(uploaded.get("filename") or "upload"),
            content=file_bytes,
            content_type=str(uploaded.get("content_type") or ""),
            pdf_backend=pdf_backend,
            requested_product_type=requested_product_type,
            supplier=supplier,
            min_score=min_score,
            top_k=top_k,
            extract_only=extract_only,
        )
        self._last_upload_structured_document = getattr(use_case, "_last_extracted_structured_document", None)
        self._last_upload_extract_metadata = dict(getattr(use_case, "_last_upload_extract_metadata", {}) or {})
        use_case_elapsed_seconds = round(time.perf_counter() - use_case_started_at, 4)
        payload = result.to_dict()
        device_rows = self._merge_duplicate_device_rows(
            [dict(row) for row in payload.get("device_rows", [])]
        )
        device_rows = self._sort_device_rows_for_display(device_rows)
        device_rows = self._assign_display_indexes(device_rows)
        payload["device_rows"] = device_rows
        payload["total_devices"] = len(device_rows)
        payload["total_items"] = len(payload.get("items", []))
        payload["product_type"] = TbmtDeviceMatcher.summarize_product_types(
            [str(row.get("product_type") or "") for row in device_rows],
            fallback_product_type=(
                requested_product_type
                or str(payload.get("product_type") or "").strip()
                or GENERIC_PRODUCT_TYPE
            ),
        )
        payload["upload_extraction"] = {
            "requested_backend": pdf_backend,
            "extract_only": extract_only,
            **dict(getattr(self, "_last_upload_extract_metadata", {}) or {}),
        }
                # Inject editable flag for UI
        from src.services.catalog_authority import CatalogAuthority
        authority = CatalogAuthority()
        is_debug = str(fields.get("debug") or "") == "1"
        for row in payload.get("device_rows", []):
            for ds in row.get("datasheets", []):
                ds_url = ds.get("url") or ds.get("datasheet_url")
                if ds_url:
                    is_editable = authority.is_editable(
                        datasheet_url=ds_url,
                        supplier=ds.get("supplier"),
                        product_name=ds.get("product_name") or ds.get("matched_product_name"),
                        datasheet_spec_text=ds.get("datasheet_spec_text") or ds.get("content"),
                        is_debug=is_debug,
                    )
                    ds["editable"] = is_editable and self.server.settings.datasheet_spec_editing_enabled
        logger = getattr(self.server, "logger", None)
        if logger is not None and hasattr(logger, "info"):
            logger.info(
                "datasheet_search_upload_request_timed",
                extra={
                    "event": "datasheet_search_upload_request_timed",
                    "request_id": getattr(result, "request_id", None) or payload.get("request_id"),
                    "file_name": getattr(result, "file_name", None) or payload.get("file_name"),
                    "file_size_bytes": (
                        getattr(result, "file_size_bytes", None)
                        if getattr(result, "file_size_bytes", None) is not None
                        else payload.get("file_size_bytes")
                    ),
                    "extract_only": bool(extract_only),
                    "device_count": len(payload.get("device_rows") or []),
                    "item_count": len(payload.get("items") or []),
                    "use_case_elapsed_seconds": use_case_elapsed_seconds,
                    "elapsed_seconds": round(time.perf_counter() - request_started_at, 4),
                },
            )
        self._send_json(HTTPStatus.OK, payload)

    def _build_upload_requirement_search_use_case(self, *, extract_only: bool = False):
        from src.use_cases.upload_requirement_search import UploadRequirementSearchUseCase

        # Luôn để Use Case tự xây dựng Parser (parser=None) để đảm bảo logic ưu tiên Gemini/Ollama
        # được áp dụng đồng nhất từ hàm _build_default_parser của Use Case.
        return UploadRequirementSearchUseCase(
            settings=self.server.settings,
            session_factory=getattr(self.server, "session_factory", None),
            logger=getattr(self.server, "logger", None),
            parser=None,
            prefetch_datasheet_contents_fn=self._prefetch_live_datasheet_contents,
        )

    def _apply_requirement_parser_label_payload(
        self,
        *,
        payload: object,
        request_id: str | None = None,
        block_index: int | None = None,
    ) -> dict[str, Any]:
        from src.use_cases.requirement_parser_audit import apply_requirement_parser_label_payload

        return apply_requirement_parser_label_payload(
            payload=payload,
            request_id=request_id,
            block_index=block_index,
            settings=self.server.settings,
            session_factory=getattr(self.server, "session_factory", None),
        )

    def _get_requirement_parser_metrics_report(
        self,
        *,
        request_id: str | None = None,
        top_fields: int = 10,
    ) -> dict[str, Any]:
        from src.use_cases.requirement_parser_audit import build_requirement_parser_metrics_report

        return build_requirement_parser_metrics_report(
            request_id=request_id,
            top_fields=top_fields,
            settings=self.server.settings,
            session_factory=getattr(self.server, "session_factory", None),
        )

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
        # Mỗi block của file upload được search độc lập,
        # sau đó ghép lại theo đúng thứ tự gốc để UI dễ đọc.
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
                        "display_technical_spec_text": self._format_display_technical_spec_text(
                            block.text,
                            product_type=result["product_type"],
                        ),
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
                    "display_technical_spec_text": self._format_display_technical_spec_text(
                        block.text,
                        product_type=result["product_type"],
                    ),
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

    def _merge_upload_device_blocks(
        self,
        *,
        primary_blocks: list[Any],
        fallback_blocks: list[Any],
    ) -> list[Any]:
        # Khi upload trả về cả block chính lẫn block dự phòng, ghép lại theo index để UI giữ đúng thứ tự.
        if not primary_blocks:
            return list(fallback_blocks)
        if not fallback_blocks:
            return list(primary_blocks)

        merged_by_index: dict[int, Any] = {}
        order: list[int] = []
        for block in primary_blocks:
            index = int(getattr(block, "index", 0) or 0)
            if index not in merged_by_index:
                order.append(index)
            merged_by_index[index] = block

        for candidate in fallback_blocks:
            index = int(getattr(candidate, "index", 0) or 0)
            if index in merged_by_index:
                current = merged_by_index[index]
                if self._should_prefer_upload_block(candidate=candidate, current=current):
                    merged_by_index[index] = candidate
                continue

            if self._is_low_quality_upload_block(candidate):
                continue
            merged_by_index[index] = candidate
            order.append(index)

        ordered = [merged_by_index[idx] for idx in order if idx in merged_by_index]
        return sorted(ordered, key=lambda item: int(getattr(item, "index", 0) or 0))

    def _should_prefer_upload_block(self, *, candidate: Any, current: Any) -> bool:
        # Ưu tiên block upload nếu nó mang type cụ thể hơn hoặc label sạch hơn block hiện tại.
        candidate_label = str(getattr(candidate, "label", "") or "").strip()
        current_label = str(getattr(current, "label", "") or "").strip()
        if not candidate_label:
            return False

        candidate_type = str(getattr(candidate, "product_type", "") or "").strip()
        current_type = str(getattr(current, "product_type", "") or "").strip()
        if current_type == "Hardware equipment" and candidate_type and candidate_type != "Hardware equipment":
            return True

        candidate_noisy = self._is_noisy_upload_label(candidate_label)
        current_noisy = self._is_noisy_upload_label(current_label)
        if current_noisy and not candidate_noisy:
            return True

        if current_label and len(candidate_label) < int(len(current_label) * 0.7):
            if len(candidate_label.split()) >= 2:
                return True
        return False

    def _is_low_quality_upload_block(self, block: Any) -> bool:
        # Loại block upload quá chung chung để tránh đưa rác vào kết quả match.
        label = str(getattr(block, "label", "") or "").strip()
        if not label:
            return True
        product_type = str(getattr(block, "product_type", "") or "").strip()
        if product_type != "Hardware equipment":
            return False
        if len(label.split()) > 14:
            return True
        if self._is_noisy_upload_label(label):
            return True
        return False

    def _is_noisy_upload_label(self, label: str) -> bool:
        # Những label quá nhiều token kỹ thuật hoặc quá chung chung thường không nên dùng làm block chính.
        normalized = self._normalize_for_match(label)
        if not normalized:
            return True
        if len(normalized.split()) > 18:
            return True
        noisy_terms = (
            "ghz",
            "gb",
            "mb",
            "rpm",
            "windows",
            "intel core",
            "nvidia",
            "ddr",
            "sata",
            "throughput",
            "vpn",
            "fixed lan port",
            "nat",
            "psu",
            "mt/s",
        )
        return any(term in normalized for term in noisy_terms)

    def _search_datasheets_by_technical_spec(
        self,
        *,
        technical_spec: str,
        product_type: str | None,
        supplier: str | None,
        min_score: float,
        top_k: int,
    ) -> dict[str, Any]:
        from src.ai.vector_index import SimpleVectorIndexer
        from src.db.repository import TbmtHardwareRepository
        from src.services.retrieval_service import DatasheetRetrievalService

        # Search datasheet không đi thẳng qua repository:
        # server dựng retrieval service, rồi lấy cả matches lẫn các map phụ trợ cho UI.
        vector_indexer = SimpleVectorIndexer.from_settings(self.server.settings)

        with self.server.session_factory() as session:
            repository = TbmtHardwareRepository(
                session,
                settings=self.server.settings,
                logger=getattr(self.server, "logger", None),
            )
            retrieval_service_kwargs = {
                "settings": self.server.settings,
                "repository": repository,
                "vector_indexer": vector_indexer,
            }
            if "logger" in inspect.signature(DatasheetRetrievalService).parameters:
                retrieval_service_kwargs["logger"] = getattr(self.server, "logger", None)
            retrieval_service = DatasheetRetrievalService(**retrieval_service_kwargs)
            result = retrieval_service.search_datasheets_by_technical_spec(
                technical_spec=technical_spec,
                product_type=product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
            )
            datasheet_urls = [
                item.datasheet_url for item in result.matches if self._normalize_datasheet_url(item.datasheet_url)
            ]
            datasheet_content_map = result.datasheet_content_map
            datasheet_raw_text_map = result.datasheet_raw_text_map
            datasheet_structured_spec_map = result.datasheet_structured_spec_map
            datasheet_normalized_spec_map = result.datasheet_normalized_spec_map
            datasheet_content_map = self._prefetch_live_datasheet_contents(
                urls=datasheet_urls,
                datasheet_content_map=datasheet_content_map,
                datasheet_raw_text_map=datasheet_raw_text_map,
                datasheet_structured_spec_map=datasheet_structured_spec_map,
                datasheet_normalized_spec_map=datasheet_normalized_spec_map,
            )

        items: list[dict[str, Any]] = []
        for item in result.matches:
            normalized_url = self._normalize_datasheet_url(item.datasheet_url)
            candidate_context = resolve_candidate_datasheet_context(
                datasheet_url=item.datasheet_url,
                normalized_url=normalized_url,
                product_type=(item.product_type or result.product_type or "").strip() or None,
                datasheet_content_map=datasheet_content_map,
                datasheet_raw_text_map=datasheet_raw_text_map,
                datasheet_structured_spec_map=datasheet_structured_spec_map,
                datasheet_normalized_spec_map=datasheet_normalized_spec_map,
                resolve_datasheet_content_fn=self._resolve_datasheet_content,
            )
            items.append(
                {
                    "vector_key": item.vector_key,
                    "product_type": item.product_type,
                    "supplier": item.supplier,
                    "product_name": item.product_name,
                    "datasheet_url": item.datasheet_url,
                    "source": "xnk" if self._is_xnk_spec_url(item.datasheet_url) else "datasheet",
                    "retrieval_spec_text": self._build_datasheet_spec_text(
                        technical_spec_text=technical_spec,
                        datasheet_content=candidate_context.preview_text,
                        datasheet_raw_text=candidate_context.raw_text,
                        structured_specs=candidate_context.structured_specs,
                        normalized_specs=candidate_context.normalized_specs,
                    ),
                    "score": round(item.score, 6),
                }
            )

        return {
            "technical_spec": technical_spec,
            "effective_technical_spec": result.effective_technical_spec,
            "product_type": result.product_type,
            "requested_product_type": result.requested_product_type,
            "supplier": result.supplier,
            "min_score": result.min_score,
            "top_k": result.top_k,
            "total_items": len(result.matches),
            "items": items,
        }

    def _extract_uploaded_file_text(
        self,
        *,
        filename: str,
        content: bytes,
        pdf_backend: str | None = None,
    ) -> str:
        from src.files.extractor import (
            DocumentTextExtractor,
            UnsupportedFormatError,
            build_empty_extraction_error_message,
        )
        from src.files.structured_document import StructuredDocument

        # Upload cần đi qua extractor như pipeline thật,
        # nhưng dùng thư mục tạm riêng để không làm bẩn dữ liệu chạy nền.
        cleaned_name = self._sanitize_upload_filename(filename)
        suffix = Path(cleaned_name).suffix.lower()
        supported_suffixes = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip"}
        if suffix not in supported_suffixes:
            raise ValueError("Unsupported file type. Allowed: .pdf, .doc, .docx, .xls, .xlsx, .zip")

        upload_dir = self.server.settings.download_dir / "ui_uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        self._last_upload_structured_document = None
        resolved_pdf_backend = self._resolve_upload_pdf_backend(pdf_backend)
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
            extractor = DocumentTextExtractor(
                logger=self.server.logger,
                enable_ocr_fallback=True,
                pdf_extraction_strategy="auto",
                try_procurement_table_pdf=resolved_pdf_backend == "procurement",
                try_pdfplumber_pdf=resolved_pdf_backend in {"procurement", "pdfplumber"},
                try_camelot_pdf=resolved_pdf_backend == "camelot",
                try_docling_pdf=resolved_pdf_backend in {"docling", "hybrid"},
                try_mineru_pdf=resolved_pdf_backend == "mineru",
                try_opendataloader_pdf=resolved_pdf_backend == "opendataloader",
                try_surya_pdf=resolved_pdf_backend == "surya",
                try_pdftotext_layout_pdf=(
                    resolved_pdf_backend
                    in {
                        "opendataloader",
                        "procurement",
                        "pdfplumber",
                        "pdftotext",
                        "pdftotext_layout",
                        "hybrid",
                    }
                ),
            )
            extracted_text = extractor.extract_text(temp_path)
            extraction_details = dict(getattr(extractor, "last_extraction_details", {}) or {})
            structured_document = getattr(extractor, "last_structured_document", None)
            self._last_upload_structured_document = (
                structured_document if isinstance(structured_document, StructuredDocument) else None
            )
            self._last_upload_extract_metadata = {
                "file_type": suffix.lstrip("."),
                "used_backend": extraction_details.get("used_backend"),
                "attempted_backends": list(extraction_details.get("attempted_backends") or []),
                "backend_failures": dict(extraction_details.get("backend_failures") or {}),
                "text_length": int(extraction_details.get("text_length") or len(extracted_text)),
                "structured_archetype": getattr(self._last_upload_structured_document, "archetype", None),
                "structured_row_count": len(getattr(self._last_upload_structured_document, "rows", ()) or ()),
            }
            if not extracted_text.strip():
                empty_error = build_empty_extraction_error_message(
                    file_suffix=suffix,
                    extraction_details=extraction_details,
                )
                raise ValueError(empty_error or "Could not extract text from uploaded file")
            return extracted_text
        except (UnsupportedFormatError, RuntimeError) as exc:
            raise ValueError(f"Could not extract text from uploaded file: {exc}") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def _sanitize_upload_filename(value: str | None) -> str:
        # Rút tên file về dạng an toàn để tạo file tạm trên disk.
        raw_name = (value or "").strip().replace("\\", "/")
        name = Path(raw_name).name
        normalized = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip(" .")
        return normalized or "upload"

    @staticmethod
    def _resolve_upload_pdf_backend(value: str | None) -> str:
        # Chuẩn hóa backend PDF upload về một backend hợp lệ.
        normalized = str(value or "").strip().lower()
        if not normalized:
            return "hybrid"
        if normalized == "classic":
            return "pypdf"
        if normalized == "layout":
            return "pdftotext_layout"
        if normalized not in {"pypdf", "pdftotext", "pdftotext_layout", "pdfplumber", "camelot", "docling", "mineru", "opendataloader", "surya", "hybrid", "procurement"}:
            raise ValueError(
                "pdf_backend must be one of: pypdf, pdftotext_layout, pdfplumber, camelot, docling, mineru, opendataloader, surya, hybrid, procurement"
            )
        return normalized

    @staticmethod
    def _parse_multipart_form_data(*, content_type: str, body: bytes) -> tuple[dict[str, str], list[dict[str, Any]]]:
        # Parser multipart tối giản để nhận form fields + file upload mà không kéo thêm dependency.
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

    def _parse_json_request_body(self, *, max_bytes: int = 512 * 1024) -> object:
        content_length = parse_positive_int(
            self.headers.get("Content-Length"),
            default=0,
            minimum=0,
        )
        if content_length <= 0:
            raise ValueError("Request body is empty")
        if content_length > max_bytes:
            raise ValueError("JSON request body is too large")

        content_type = str(self.headers.get("Content-Type") or "").lower()
        if "application/json" not in content_type:
            raise ValueError("Content-Type must be application/json")

        body = self.rfile.read(content_length)
        try:
            return json.loads(body.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ValueError("Request body must be valid UTF-8 JSON") from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON payload: {exc}") from exc

    @staticmethod
    def _clean_param(value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @staticmethod
    def _parse_bool_field(value: str | None, *, default: bool = False) -> bool:
        if value is None:
            return bool(default)
        normalized = str(value or "").strip().lower()
        if not normalized:
            return bool(default)
        if normalized in {"1", "true", "yes", "y", "on"}:
            return True
        if normalized in {"0", "false", "no", "n", "off"}:
            return False
        return bool(default)

    @staticmethod
    def _parse_optional_positive_int(value: Any) -> int | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        return parse_positive_int(cleaned, default=1, minimum=1)

    @staticmethod
    def _is_xnk_spec_url(value: str | None) -> bool:
        return (value or "").strip().lower().startswith(XNK_SPEC_URL_PREFIX)

    @staticmethod
    def _render_requirement_parser_metrics_html(report: dict[str, Any]) -> str:
        def esc(value: Any) -> str:
            return html_module.escape(str(value if value is not None else ""))

        def render_rows(rows: list[dict[str, Any]], columns: list[tuple[str, str]]) -> str:
            if not rows:
                return "<tr><td colspan=\"%d\">No data</td></tr>" % len(columns)
            rendered = []
            for row in rows:
                cells = "".join(f"<td>{esc(row.get(key))}</td>" for key, _ in columns)
                rendered.append(f"<tr>{cells}</tr>")
            return "".join(rendered)

        summary_rows = "".join(
            [
                f"<tr><th>Request Id</th><td>{esc(report.get('request_id') or 'All')}</td></tr>",
                f"<tr><th>Precision</th><td>{esc(report.get('precision'))}</td></tr>",
                f"<tr><th>Predicted Constraints</th><td>{esc(report.get('predicted_constraint_count', 0))}</td></tr>",
                f"<tr><th>Labeled Constraints</th><td>{esc(report.get('labeled_constraint_count', 0))}</td></tr>",
                f"<tr><th>Unlabeled Constraints</th><td>{esc(report.get('unlabeled_constraint_count', 0))}</td></tr>",
                f"<tr><th>Correct Constraints</th><td>{esc(report.get('correct_constraint_count', 0))}</td></tr>",
            ]
        )

        focus_columns = [
            ("field_name", "Field"),
            ("precision", "Precision"),
            ("labeled_constraint_count", "Labeled"),
            ("predicted_constraint_count", "Predicted"),
            ("unlabeled_constraint_count", "Unlabeled"),
            ("confusion_pairs", "Confusion"),
        ]
        classification_columns = [
            ("predicted_classification", "Predicted Classification"),
            ("precision", "Precision"),
            ("labeled_constraint_count", "Labeled"),
            ("predicted_constraint_count", "Predicted"),
            ("unlabeled_constraint_count", "Unlabeled"),
        ]
        block_columns = [
            ("block_index", "Block"),
            ("precision", "Precision"),
            ("labeled_constraint_count", "Labeled"),
            ("predicted_constraint_count", "Predicted"),
            ("unlabeled_constraint_count", "Unlabeled"),
        ]

        return (
            "<!doctype html><html><head><meta charset=\"utf-8\">"
            "<title>Requirement Parser Metrics</title>"
            "<style>"
            "body{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#1f2937;background:#f8fafc;}"
            "h1,h2{margin:0 0 12px;}section{margin:0 0 24px;padding:16px;background:#fff;border:1px solid #dbe2ea;border-radius:10px;}"
            "table{width:100%;border-collapse:collapse;font-size:14px;}"
            "th,td{border:1px solid #dbe2ea;padding:8px 10px;text-align:left;vertical-align:top;}"
            "th{background:#eff6ff;font-weight:600;}code{background:#eef2ff;padding:2px 4px;border-radius:4px;}"
            "a{color:#0f766e;text-decoration:none;}a:hover{text-decoration:underline;}"
            "</style></head><body>"
            "<h1>Requirement Parser Metrics</h1>"
            f"<p><a href=\"/requirement/parser-metrics?request_id={esc(report.get('request_id') or '')}&top_fields={esc(report.get('top_fields') or 10)}\">View JSON</a></p>"
            f"<section><h2>Summary</h2><table>{summary_rows}</table></section>"
            "<section><h2>Focus Fields</h2><table><tr>"
            + "".join(f"<th>{esc(label)}</th>" for _, label in focus_columns)
            + "</tr>"
            + render_rows(list(report.get("focus_fields") or []), focus_columns)
            + "</table></section>"
            "<section><h2>By Classification</h2><table><tr>"
            + "".join(f"<th>{esc(label)}</th>" for _, label in classification_columns)
            + "</tr>"
            + render_rows(list(report.get("by_classification") or []), classification_columns)
            + "</table></section>"
            "<section><h2>By Block</h2><table><tr>"
            + "".join(f"<th>{esc(label)}</th>" for _, label in block_columns)
            + "</tr>"
            + render_rows(list(report.get("blocks") or []), block_columns)
            + "</table></section>"
            "</body></html>"
        )

    def _send_html(self, status_code: HTTPStatus, content: str) -> None:
        payload = content.encode("utf-8")
        self.send_response(status_code.value)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _send_json(self, status_code: HTTPStatus, payload: dict) -> None:
        content = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        self.send_response(status_code.value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    @staticmethod
    def _record_to_json_payload(record: Any) -> dict[str, Any]:
        if hasattr(record, "__dataclass_fields__"):
            payload = asdict(record)
        elif isinstance(record, dict):
            payload = dict(record)
        else:
            return {}

        output: dict[str, Any] = {}
        for key, value in payload.items():
            if key == "pdf_bytes":
                continue
            if isinstance(value, datetime):
                output[key] = value.isoformat()
            else:
                output[key] = value
        return output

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
    # Bootstrap web server: tạo DB, dựng session factory, rồi chạy HTTP server cho UI/API.
    from src.db.session import build_engine, build_session_factory, init_db_for_web_server

    startup_started_at = time.perf_counter()

    engine_started_at = time.perf_counter()
    engine = build_engine(settings.database_url)
    logger.info(
        "web_server_boot_phase",
        extra={
            "event": "web_server_boot_phase",
            "phase": "build_engine",
            "elapsed_seconds": round(time.perf_counter() - engine_started_at, 4),
            "startup_elapsed_seconds": round(time.perf_counter() - startup_started_at, 4),
            "database_url_scheme": str(settings.database_url).split(":", 1)[0],
        },
    )

    db_init_metrics = init_db_for_web_server(engine)
    logger.info(
        "web_server_boot_phase",
        extra={
            "event": "web_server_boot_phase",
            "phase": "init_db",
            "startup_elapsed_seconds": round(time.perf_counter() - startup_started_at, 4),
            **db_init_metrics,
        },
    )

    session_factory_started_at = time.perf_counter()
    session_factory = build_session_factory(engine)
    logger.info(
        "web_server_boot_phase",
        extra={
            "event": "web_server_boot_phase",
            "phase": "build_session_factory",
            "elapsed_seconds": round(time.perf_counter() - session_factory_started_at, 4),
            "startup_elapsed_seconds": round(time.perf_counter() - startup_started_at, 4),
        },
    )

    bind_host = host or settings.api_host
    bind_port = port or settings.api_port
    ui_path = Path(__file__).resolve().parent / "static" / "index.html"
    http_server_started_at = time.perf_counter()
    server = TbmtHttpServer(
        (bind_host, bind_port),
        TbmtRequestHandler,
        settings=settings,
        logger=logger,
        session_factory=session_factory,
        ui_path=ui_path,
    )
    logger.info(
        "web_server_boot_phase",
        extra={
            "event": "web_server_boot_phase",
            "phase": "create_http_server",
            "elapsed_seconds": round(time.perf_counter() - http_server_started_at, 4),
            "startup_elapsed_seconds": round(time.perf_counter() - startup_started_at, 4),
        },
    )
    logger.info(
        "web_server_started",
        extra={
            "event": "web_server_started",
            "host": bind_host,
            "port": bind_port,
            "startup_elapsed_seconds": round(time.perf_counter() - startup_started_at, 4),
        },
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info(
            "web_server_stopped",
            extra={
                "event": "web_server_stopped",
                "reason": "keyboard_interrupt",
                "host": bind_host,
                "port": bind_port,
            },
        )
    finally:
        server.server_close()
        engine.dispose()
