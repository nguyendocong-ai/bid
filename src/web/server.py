from __future__ import annotations

import json
import re
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import ceil
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from src.config import Settings


ID_ROUTE = re.compile(r"^/tbmt/(?P<id>\d+)$")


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
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:  # pragma: no cover
            self.server.logger.exception(
                "api_request_failed",
                extra={"event": "api_request_failed", "path": parsed.path, "error": str(exc)},
            )
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error"})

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

        total_pages = ceil(total_items / page_size) if total_items else 0
        payload = {
            "items": [item.to_dict() for item in items],
            "page": page,
            "page_size": page_size,
            "total_items": total_items,
            "total_pages": total_pages,
            "sort_dir": sort_direction,
        }
        self._send_json(HTTPStatus.OK, payload)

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
        from src.ai.vector_index import SimpleVectorIndexer
        from src.db.repository import TbmtHardwareRepository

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

        vector_indexer = SimpleVectorIndexer(dimensions=self.server.settings.vector_embedding_dimensions)
        query_embedding = vector_indexer.embed_text(technical_spec)

        with self.server.session_factory() as session:
            repository = TbmtHardwareRepository(session)
            items = repository.search_product_vector_matches(
                query_embedding=query_embedding,
                product_type=product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
            )

        payload = {
            "technical_spec": technical_spec,
            "product_type": product_type,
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
                    "score": round(item.score, 6),
                }
                for item in items
            ],
        }
        self._send_json(HTTPStatus.OK, payload)

    @staticmethod
    def _clean_param(value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    def _send_json(self, status_code: HTTPStatus, payload: dict) -> None:
        content = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        self.send_response(status_code.value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)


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
