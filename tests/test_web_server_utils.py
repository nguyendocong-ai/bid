from __future__ import annotations

from http import HTTPStatus
from io import BytesIO
import json
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from src.ai.device_matcher import DeviceSpecBlock
from src.db.repository import TbmtRecord
from src.services.datasheet_evidence import dedupe_datasheet_spec_labels
from src.services.datasheet_relevance import (
    _format_technical_spec_label,
    format_technical_spec_text_for_display,
    split_technical_spec_entries,
)
from src.web.server import TbmtRequestHandler, parse_date, parse_float, parse_positive_int, run_web_server
from src.services.datasheet_relevance import summarize_datasheet_content


class _FakeLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[str, dict]] = []
        self.warning_calls: list[tuple[str, dict]] = []
        self.exception_calls: list[tuple[str, dict]] = []

    def info(self, message: str, *, extra: dict | None = None) -> None:
        self.info_calls.append((message, extra or {}))

    def warning(self, message: str, *, extra: dict | None = None) -> None:
        self.warning_calls.append((message, extra or {}))

    def exception(self, message: str, *, extra: dict | None = None) -> None:
        self.exception_calls.append((message, extra or {}))


def test_parse_positive_int_clamps_range() -> None:
    assert parse_positive_int("0", default=10, minimum=1) == 1
    assert parse_positive_int("200", default=10, minimum=1, maximum=100) == 100
    assert parse_positive_int("abc", default=7, minimum=1) == 7


def test_parse_date_parses_yyyy_mm_dd() -> None:
    result = parse_date("2026-02-26")
    assert result is not None
    assert result.year == 2026
    assert result.month == 2
    assert result.day == 26


def test_parse_float_clamps_range() -> None:
    assert parse_float("0.9", default=0.1, minimum=0.0, maximum=1.0) == 0.9
    assert parse_float("-1", default=0.1, minimum=0.0, maximum=1.0) == 0.0
    assert parse_float("3", default=0.1, minimum=0.0, maximum=1.0) == 1.0
    assert parse_float("abc", default=0.25, minimum=0.0, maximum=1.0) == 0.25


def test_run_web_server_handles_keyboard_interrupt(monkeypatch) -> None:
    calls: list[str] = []

    class _FakeEngine:
        def dispose(self) -> None:
            calls.append("dispose")

    class _FakeServer:
        def __init__(self, server_address, request_handler_class, **kwargs) -> None:
            calls.append("server_init")
            self.server_address = server_address
            self.request_handler_class = request_handler_class
            self.kwargs = kwargs

        def serve_forever(self) -> None:
            calls.append("serve_forever")
            raise KeyboardInterrupt()

        def server_close(self) -> None:
            calls.append("server_close")

    engine = _FakeEngine()
    monkeypatch.setattr("src.db.session.build_engine", lambda _database_url: engine)
    monkeypatch.setattr("src.db.session.init_db_for_web_server", lambda _engine: {})
    monkeypatch.setattr("src.db.session.build_session_factory", lambda _engine: object())
    monkeypatch.setattr("src.web.server.TbmtHttpServer", _FakeServer)

    logger = _FakeLogger()
    settings = SimpleNamespace(
        database_url="sqlite+pysqlite:///:memory:",
        api_host="127.0.0.1",
        api_port=8765,
    )

    run_web_server(settings=settings, logger=logger)

    assert calls == ["server_init", "serve_forever", "server_close", "dispose"]
    assert logger.info_calls[-1] == (
        "web_server_stopped",
        {
            "event": "web_server_stopped",
            "reason": "keyboard_interrupt",
            "host": "127.0.0.1",
            "port": 8765,
        },
    )


def test_do_get_routes_pdf_export_preview() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(logger=logger)
    handler.client_address = ("127.0.0.1", 12345)
    handler.path = "/datasheet/pdf-export/preview?id=42"
    captured_queries: list[str] = []

    handler._serve_datasheet_pdf_export_preview = lambda query: captured_queries.append(query)

    handler.do_GET()

    assert captured_queries == ["id=42"]


def test_do_post_routes_pdf_export_draft_preview() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(logger=logger)
    handler.client_address = ("127.0.0.1", 12345)
    handler.path = "/datasheet/pdf-export/preview"
    called: list[bool] = []

    handler._serve_datasheet_pdf_draft_preview = lambda: called.append(True)

    handler.do_POST()

    assert called == [True]


def test_pdf_export_preview_streams_pdf_inline(monkeypatch) -> None:
    class _DummySessionContext:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    class _FakeRepository:
        def __init__(self, _session):
            pass

        def get_datasheet_pdf_export(self, export_id: int):
            assert export_id == 7
            return SimpleNamespace(
                pdf_bytes=b"%PDF-1.4\npreview",
                pdf_mime_type="application/pdf",
                exported_file_name="edited.pdf",
            )

    monkeypatch.setattr("src.db.repository.TbmtHardwareRepository", _FakeRepository)

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(session_factory=lambda: _DummySessionContext())
    sent: dict[str, object] = {"headers": []}
    handler.send_response = lambda status: sent.update(status=status)
    handler.send_header = lambda key, value: sent["headers"].append((key, value))
    handler.end_headers = lambda: sent.update(ended=True)
    handler.wfile = BytesIO()

    handler._serve_datasheet_pdf_export_preview("id=7")

    headers = dict(sent["headers"])
    assert sent["status"] == HTTPStatus.OK
    assert headers["Content-Type"] == "application/pdf"
    assert headers["Content-Disposition"] == 'inline; filename="edited.pdf"'
    assert headers["Cache-Control"] == "no-store"
    assert handler.wfile.getvalue() == b"%PDF-1.4\npreview"


def test_pdf_export_download_streams_pdf_as_attachment(monkeypatch) -> None:
    class _DummySessionContext:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    class _FakeRepository:
        def __init__(self, _session):
            pass

        def get_datasheet_pdf_export(self, export_id: int):
            assert export_id == 8
            return SimpleNamespace(
                pdf_bytes=b"%PDF-1.4\ndownload",
                pdf_mime_type="application/pdf",
                exported_file_name='bad"name.pdf',
            )

    monkeypatch.setattr("src.db.repository.TbmtHardwareRepository", _FakeRepository)

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(session_factory=lambda: _DummySessionContext())
    sent: dict[str, object] = {"headers": []}
    handler.send_response = lambda status: sent.update(status=status)
    handler.send_header = lambda key, value: sent["headers"].append((key, value))
    handler.end_headers = lambda: None
    handler.wfile = BytesIO()

    handler._serve_datasheet_pdf_export_download("id=8")

    headers = dict(sent["headers"])
    assert sent["status"] == HTTPStatus.OK
    assert headers["Content-Disposition"] == 'attachment; filename="bad_name.pdf"'
    assert handler.wfile.getvalue() == b"%PDF-1.4\ndownload"


def test_pdf_export_draft_preview_streams_unsaved_pdf(monkeypatch) -> None:
    class _DummySessionContext:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    class _FakeRepository:
        def __init__(self, _session):
            pass

        def _normalize_datasheet_url(self, url: str) -> str:
            return url

        def get_next_datasheet_spec_revision(self, _url: str) -> int:
            return 3

        def get_datasheet_spec_override_map(self, _urls: list[str]) -> dict[str, list[object]]:
            return {}

    captured: dict[str, object] = {}

    class _FakePdfExportService:
        def __init__(self, *, settings, repository, logger):
            captured["service_args"] = (settings, repository, logger)

        def preview_pdf(self, *, datasheet_url: str, overrides: list[object]) -> bytes:
            captured["datasheet_url"] = datasheet_url
            captured["overrides"] = overrides
            return b"%PDF-1.4\nunsaved-preview"

    monkeypatch.setattr("src.db.repository.TbmtHardwareRepository", _FakeRepository)
    monkeypatch.setattr("src.services.datasheet_pdf_export.DatasheetPdfExportService", _FakePdfExportService)

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        session_factory=lambda: _DummySessionContext(),
        settings=SimpleNamespace(datasheet_edit_token=None),
        logger=_FakeLogger(),
    )
    handler._parse_json_request_body = lambda: {
        "url": "https://example.com/camera.pdf",
        "changes": [
            {
                "field_name": "resolution",
                "display_label": "Resolution",
                "old_value": "2MP",
                "value": "4MP",
            }
        ],
    }
    handler._ensure_datasheet_edit_allowed = lambda **_kwargs: True
    sent: dict[str, object] = {"headers": []}
    handler.send_response = lambda status: sent.update(status=status)
    handler.send_header = lambda key, value: sent["headers"].append((key, value))
    handler.end_headers = lambda: sent.update(ended=True)
    handler.wfile = BytesIO()
    handler.headers = {}

    handler._serve_datasheet_pdf_draft_preview()

    headers = dict(sent["headers"])
    overrides = captured["overrides"]
    assert sent["status"] == HTTPStatus.OK
    assert headers["Content-Type"] == "application/pdf"
    assert headers["Content-Disposition"] == 'inline; filename="preview-camera.pdf"'
    assert handler.wfile.getvalue() == b"%PDF-1.4\nunsaved-preview"
    assert captured["datasheet_url"] == "https://example.com/camera.pdf"
    assert len(overrides) == 1
    assert overrides[0].field_name == "resolution"
    assert overrides[0].value == "4MP"


def test_serialize_tbmt_record_rederives_display_technical_spec_text_from_raw_source(monkeypatch) -> None:
    handler = object.__new__(TbmtRequestHandler)
    record = TbmtRecord(
        id=1,
        ma_tbmt="TBMT-001",
        title="Mua may tinh",
        product_type="Computer",
        technical_spec_text=(
            "25 Bo may tinh de ban\n"
            "- CPU: Intel Core i7.\n"
            "- He thong quan ly: ISO 9001:2015.\n"
            "- Duoc cong bo hop quy theo Thong tu 02/2024/TT-BTTTT."
        ),
        raw_extracted_text=(
            "25 Bo may tinh de ban\n"
            "- CPU: Intel Core i7.\n"
            "- He thong quan ly: ISO 9001:2015.\n"
            "- Duoc cong bo hop quy theo Thong tu 02/2024/TT-BTTTT."
        ),
        spec_extractor_version=0,
        matched_product_name=None,
        datasheet_url=None,
        suppliers=None,
        source_url="https://example.com/tbmt-001",
        created_at=datetime(2026, 3, 19, 8, 0, 0),
    )

    from src.ai.spec_extractor import TechnicalSpecExtractor

    monkeypatch.setattr(
        TechnicalSpecExtractor,
        "extract",
        lambda self, _raw_text: SimpleNamespace(technical_spec_text="25 Bo may tinh de ban\n- CPU: Intel Core i7."),
    )

    payload = handler._serialize_tbmt_record(record)

    assert payload["technical_spec_text"] == "25 Bo may tinh de ban\n- CPU: Intel Core i7."
    assert payload["display_technical_spec_text"] == "- CPU: Intel Core i7"


def test_serialize_tbmt_record_rederives_display_technical_spec_text_from_existing_spec_when_raw_missing(monkeypatch) -> None:
    handler = object.__new__(TbmtRequestHandler)
    record = TbmtRecord(
        id=2,
        ma_tbmt="TBMT-002",
        title="Mua may tinh",
        product_type="Computer",
        technical_spec_text="25 Bo may tinh de ban\n- CPU: Intel Core i7.\n- ISO 9001:2015.",
        raw_extracted_text=None,
        spec_extractor_version=0,
        matched_product_name=None,
        datasheet_url=None,
        suppliers=None,
        source_url="https://example.com/tbmt-002",
        created_at=datetime(2026, 3, 19, 8, 5, 0),
    )

    from src.ai.spec_extractor import TechnicalSpecExtractor

    monkeypatch.setattr(
        TechnicalSpecExtractor,
        "extract",
        lambda self, raw_text: SimpleNamespace(technical_spec_text=f"CLEAN::{raw_text.splitlines()[0]}"),
    )

    payload = handler._serialize_tbmt_record(record)

    assert payload["technical_spec_text"] == "CLEAN::25 Bo may tinh de ban"
    assert payload["display_technical_spec_text"] == "CLEAN::25 Bo may tinh de ban"


def test_serve_tbmt_detail_uses_serialized_payload_and_attached_device_rows(monkeypatch) -> None:
    handler = object.__new__(TbmtRequestHandler)
    record = TbmtRecord(
        id=3,
        ma_tbmt="TBMT-003",
        title="Camera",
        product_type="Camera",
        technical_spec_text='2 Camera giám sát\n- Độ phân giải 4MP @1/2.9" CMOS cảm biến hình ảnh',
        raw_extracted_text=None,
        spec_extractor_version=0,
        matched_product_name=None,
        datasheet_url=None,
        suppliers=None,
        source_url="https://example.com/tbmt-003",
        created_at=datetime(2026, 4, 21, 10, 0, 0),
    )

    class _DummySessionContext:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    class _FakeRepository:
        def __init__(self, _session):
            pass

        def get_by_id(self, item_id: int):
            return record if item_id == 3 else None

    monkeypatch.setattr("src.db.repository.TbmtHardwareRepository", _FakeRepository)

    handler.server = SimpleNamespace(session_factory=lambda: _DummySessionContext())

    serialized_calls: list[int] = []
    attached_calls: list[int] = []
    sent: dict[str, object] = {}

    def _fake_serialize(item):
        serialized_calls.append(int(item.id))
        return {
            "id": item.id,
            "technical_spec_text": item.technical_spec_text,
            "display_technical_spec_text": "- Cảm biến: 1/2.9\" CMOS\n- Độ phân giải: 4 MP",
            "product_type": item.product_type,
        }

    def _fake_attach(items, *, repository):
        attached_calls.append(len(items))
        assert repository is not None
        return [
            {
                **items[0],
                "device_rows": [
                    {
                        "index": 2,
                        "device_name": "Camera giám sát",
                        "technical_spec_text": record.technical_spec_text,
                        "display_technical_spec_text": "- Cảm biến: 1/2.9\" CMOS\n- Độ phân giải: 4 MP",
                        "product_type": "Camera",
                        "datasheets": [],
                    }
                ],
            }
        ]

    handler._serialize_tbmt_record = _fake_serialize
    handler._attach_device_rows = _fake_attach
    handler._send_json = lambda _status, payload: sent.update(payload)

    handler._serve_tbmt_detail(3)

    assert serialized_calls == [3]
    assert attached_calls == [1]
    assert sent["display_technical_spec_text"] == "- Cảm biến: 1/2.9\" CMOS\n- Độ phân giải: 4 MP"
    assert sent["device_rows"][0]["display_technical_spec_text"] == "- Cảm biến: 1/2.9\" CMOS\n- Độ phân giải: 4 MP"


def test_assign_display_indexes_renumbers_rows_sequentially_without_overwriting_index() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._assign_display_indexes(
        [
            {"index": 5, "device_name": "Cáp mạng"},
            {"index": 8, "device_name": "Camera"},
            {"index": 11, "device_name": "Switch"},
        ]
    )

    assert [row["index"] for row in rows] == [5, 8, 11]
    assert [row["display_index"] for row in rows] == [1, 2, 3]


def test_do_get_ignores_client_disconnect_without_logging_internal_error() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(logger=logger)
    handler.client_address = ("127.0.0.1", 12345)
    handler.path = "/tbmt?sort_dir=desc&page=1&page_size=20"

    def _raise_disconnect(_query: str) -> None:
        raise ConnectionAbortedError(10053, "socket closed by client")

    handler._serve_tbmt_list = _raise_disconnect

    handler.do_GET()

    assert logger.exception_calls == []
    assert logger.info_calls
    assert logger.info_calls[0][0] == "api_client_disconnected"
    assert logger.info_calls[0][1]["path"] == "/tbmt"


def test_do_get_swallows_disconnect_while_sending_internal_error_response() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(logger=logger)
    handler.client_address = ("127.0.0.1", 12345)
    handler.path = "/tbmt?sort_dir=desc&page=1&page_size=20"

    def _raise_runtime(_query: str) -> None:
        raise RuntimeError("boom")

    def _raise_disconnect(_status_code, _payload) -> None:
        raise ConnectionAbortedError(10053, "socket closed by client")

    handler._serve_tbmt_list = _raise_runtime
    handler._send_json = _raise_disconnect

    handler.do_GET()

    assert len(logger.exception_calls) == 1
    assert logger.exception_calls[0][0] == "api_request_failed"
    assert logger.info_calls
    assert logger.info_calls[0][0] == "api_client_disconnected"


def test_prefetch_live_datasheet_contents_fetches_unique_urls_and_updates_map() -> None:
    logger = _FakeLogger()
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        logger=logger,
        live_datasheet_text_cache={},
    )
    fetched_urls: list[str] = []

    def _fake_fetch(url: str) -> str:
        fetched_urls.append(url)
        return f"text::{url.rsplit('/', 1)[-1]}"

    handler._fetch_live_datasheet_text = _fake_fetch

    content_map = handler._prefetch_live_datasheet_contents(
        urls=[
            "https://example.com/spec-a.pdf",
            "https://example.com/spec-a.pdf",
            "https://example.com/spec-b.pdf",
        ],
        datasheet_content_map={},
    )

    assert fetched_urls.count("https://example.com/spec-a.pdf") == 1
    assert fetched_urls.count("https://example.com/spec-b.pdf") == 1
    assert content_map["https://example.com/spec-a.pdf"] == "text::spec-a.pdf"
    assert content_map["https://example.com/spec-b.pdf"] == "text::spec-b.pdf"


def test_prefetch_live_datasheet_contents_uses_runtime_cache_without_refetch() -> None:
    logger = _FakeLogger()
    normalized_url = "https://example.com/spec-a.pdf"
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        logger=logger,
        live_datasheet_text_cache={normalized_url: "cached-live-text"},
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("fetch should not be called when runtime cache already has the datasheet text")

    handler._fetch_live_datasheet_text = _raise_if_called

    content_map = handler._prefetch_live_datasheet_contents(
        urls=["https://example.com/spec-a.pdf"],
        datasheet_content_map={},
    )

    assert content_map[normalized_url] == "cached-live-text"


def test_prefetch_live_datasheet_contents_skips_urls_that_already_have_persisted_raw_text() -> None:
    logger = _FakeLogger()
    normalized_url = "https://example.com/spec-a.pdf"
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        logger=logger,
        live_datasheet_text_cache={},
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("fetch should not be called when raw text already exists in DB cache")

    handler._fetch_live_datasheet_text = _raise_if_called

    content_map = handler._prefetch_live_datasheet_contents(
        urls=["https://example.com/spec-a.pdf"],
        datasheet_content_map={"https://example.com/spec-a.pdf": "summary-preview"},
        datasheet_raw_text_map={normalized_url: "persisted raw text"},
    )

    assert content_map[normalized_url] == "summary-preview"


def test_prefetch_live_datasheet_contents_skips_urls_that_already_have_structured_specs() -> None:
    logger = _FakeLogger()
    normalized_url = "https://example.com/spec-a.pdf"
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        logger=logger,
        live_datasheet_text_cache={},
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("fetch should not be called when structured specs already exist in DB")

    handler._fetch_live_datasheet_text = _raise_if_called

    content_map = handler._prefetch_live_datasheet_contents(
        urls=["https://example.com/spec-a.pdf"],
        datasheet_content_map={"https://example.com/spec-a.pdf": "summary-preview"},
        datasheet_structured_spec_map={
            normalized_url: [
                {"label": "Brightness", "value": "500 nits", "normalized_label": "brightness"}
            ]
        },
    )

    assert content_map[normalized_url] == "summary-preview"


def test_prefetch_live_datasheet_contents_skips_urls_that_already_have_normalized_specs() -> None:
    logger = _FakeLogger()
    normalized_url = "https://example.com/spec-a.pdf"
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        logger=logger,
        live_datasheet_text_cache={},
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("fetch should not be called when normalized specs already exist in DB")

    handler._fetch_live_datasheet_text = _raise_if_called

    content_map = handler._prefetch_live_datasheet_contents(
        urls=["https://example.com/spec-a.pdf"],
        datasheet_content_map={"https://example.com/spec-a.pdf": "summary-preview"},
        datasheet_normalized_spec_map={
            normalized_url: [
                {
                    "field_name": "brightness_nits",
                    "display_label": "Brightness",
                    "display_value": "500 nits",
                }
            ]
        },
    )

    assert content_map[normalized_url] == "summary-preview"


def test_resolve_datasheet_content_prefers_persisted_raw_text_without_live_fetch() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(live_datasheet_text_cache={})

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("live fetch should not be called when raw text exists in DB cache")

    handler._fetch_live_datasheet_text = _raise_if_called

    content = handler._resolve_datasheet_content(
        url="https://example.com/spec-a.pdf",
        datasheet_content_map={"https://example.com/spec-a.pdf": "summary-preview"},
        datasheet_raw_text_map={"https://example.com/spec-a.pdf": "persisted raw text"},
    )

    assert content == "persisted raw text"


def test_persist_live_datasheet_text_writes_db_cache(tmp_path) -> None:
    pytest.importorskip("sqlalchemy")
    from src.db.repository import TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db

    database_url = f"sqlite+pysqlite:///{(tmp_path / 'live-cache.db').as_posix()}"
    engine = build_engine(database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        session_factory=session_factory,
        logger=_FakeLogger(),
    )

    handler._persist_live_datasheet_text(
        url="https://example.com/spec-a.pdf",
        raw_text="persisted raw text",
    )

    with session_factory() as session:
        repo = TbmtHardwareRepository(session)
        raw_map = repo.get_datasheet_raw_text_map(["https://example.com/spec-a.pdf"])

    assert raw_map == {"https://example.com/spec-a.pdf": "persisted raw text"}


def test_search_upload_device_blocks_runs_multiple_blocks_in_parallel_and_preserves_order() -> None:
    handler = object.__new__(TbmtRequestHandler)
    thread_ids: list[int] = []
    completion_order: list[str] = []
    lock = threading.Lock()
    delays = {
        "spec block 1": 0.09,
        "spec block 2": 0.03,
        "spec block 3": 0.01,
    }

    def _fake_search_datasheets_by_technical_spec(
        *,
        technical_spec: str,
        product_type: str | None,
        supplier: str | None,
        min_score: float,
        top_k: int,
    ) -> dict:
        time.sleep(delays[technical_spec])
        with lock:
            thread_ids.append(threading.get_ident())
            completion_order.append(technical_spec)
        return {
            "product_type": product_type or "Hardware equipment",
            "items": [
                {
                    "datasheet_url": f"https://example.com/{technical_spec.replace(' ', '-')}.pdf",
                    "retrieval_spec_text": f"matched::{technical_spec}",
                    "source": "datasheet",
                    "score": 0.9,
                    "supplier": supplier,
                    "product_name": technical_spec.upper(),
                    "vector_key": f"key::{technical_spec}",
                }
            ],
        }

    handler._search_datasheets_by_technical_spec = _fake_search_datasheets_by_technical_spec

    results = handler._search_upload_device_blocks(
        device_blocks=[
            DeviceSpecBlock(index=1, label="Device 1", text="spec block 1", product_type="Hardware equipment"),
            DeviceSpecBlock(index=2, label="Device 2", text="spec block 2", product_type="Camera"),
            DeviceSpecBlock(index=3, label="Device 3", text="spec block 3", product_type="Network switch"),
        ],
        requested_product_type="Monitor",
        supplier="Test Supplier",
        min_score=0.1,
        top_k=3,
        generic_product_type="Hardware equipment",
    )

    assert completion_order != ["spec block 1", "spec block 2", "spec block 3"]
    assert len(set(thread_ids)) >= 2
    assert [entry["device_row"]["index"] for entry in results] == [1, 2, 3]
    assert [entry["device_row"]["device_name"] for entry in results] == ["Device 1", "Device 2", "Device 3"]
    assert results[0]["device_row"]["product_type"] == "Monitor"
    assert results[1]["device_row"]["product_type"] == "Camera"
    assert results[2]["device_row"]["product_type"] == "Network switch"
    assert [item["device_index"] for entry in results for item in entry["items"]] == [1, 2, 3]


def test_extract_relevant_datasheet_specs_matches_related_technical_lines() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Do phan giai toi thieu 2MP (1920x1080)
    Cam bien 1/2.7 CMOS
    Chuan nen H.265/H.264+
    Ho tro DWDR, 3DNR, HLC, BLC
    Ho tro PoE hoac 12VDC
    Chuan bao ve IP67
    """
    datasheet_text = """
    Image Sensor 1/3" Progressive Scan CMOS
    Video Compression: Main stream: H.265+/H.265/H.264+/H.264, Sub-stream: H.265/H.264/MJPEG
    Image Enhancement BLC, HLC, 3D DNR
    Power Supply 12 VDC +/- 25%, PoE (802.3af)
    Protection Level IP67
    Warranty period: 24 months
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert 'Cam bien: 1/3" Progressive Scan CMOS' in extracted
    assert "Video Compression" in extracted
    assert "BLC, HLC, 3D DNR" in extracted
    assert "PoE" in extracted
    assert "IP67" in extracted
    assert "Warranty period" not in extracted


def test_is_xnk_spec_url() -> None:
    handler = object.__new__(TbmtRequestHandler)
    assert handler._is_xnk_spec_url("https://xnk.local/spec/camera") is True
    assert handler._is_xnk_spec_url("https://example.com/spec.pdf") is False


def test_parse_multipart_form_data_extracts_fields_and_file() -> None:
    body = (
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="product_type"\r\n\r\n'
        b"Camera\r\n"
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="top_k"\r\n\r\n'
        b"5\r\n"
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="file"; filename="yeu-cau.docx"\r\n'
        b"Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n"
        b"fake-docx-content\r\n"
        b"--boundary123--\r\n"
    )

    fields, files = TbmtRequestHandler._parse_multipart_form_data(
        content_type="multipart/form-data; boundary=boundary123",
        body=body,
    )

    assert fields == {"product_type": "Camera", "top_k": "5"}
    assert len(files) == 1
    assert files[0]["name"] == "file"
    assert files[0]["filename"] == "yeu-cau.docx"
    assert files[0]["content"] == b"fake-docx-content"


def test_serve_datasheet_search_upload_uses_upload_requirement_use_case_and_merges_rows() -> None:
    body = (
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="product_type"\r\n\r\n'
        b"Monitor\r\n"
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="supplier"\r\n\r\n'
        b"ACME\r\n"
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="pdf_backend"\r\n\r\n'
        b"docling\r\n"
        b"--boundary123\r\n"
        b'Content-Disposition: form-data; name="file"; filename="yeu-cau.docx"\r\n'
        b"Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n"
        b"fake-docx-content\r\n"
        b"--boundary123--\r\n"
    )

    handler = object.__new__(TbmtRequestHandler)
    handler.headers = {
        "Content-Length": str(len(body)),
        "Content-Type": "multipart/form-data; boundary=boundary123",
    }
    handler.rfile = BytesIO(body)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(
            max_attachment_size_bytes=1024 * 1024,
            max_attachment_size_mb=1,
            vector_retrieval_min_score=0.12,
            vector_retrieval_top_k=5,
        ),
        session_factory=None,
        logger=_FakeLogger(),
    )

    captured_call: dict[str, object] = {}
    sent_payload: dict[str, object] = {}

    class _FakeUseCase:
        def execute(self, **kwargs):
            captured_call.update(kwargs)
            return SimpleNamespace(
                to_dict=lambda: {
                    "request_id": "upload-001",
                    "file_name": "yeu-cau.docx",
                    "file_size_bytes": len(b"fake-docx-content"),
                    "raw_text": "raw text",
                    "technical_spec_text": "1 Man hinh 27 inch",
                    "display_technical_spec_text": "1 Man hinh 27 inch",
                    "product_type": "Monitor",
                    "requested_product_type": "Monitor",
                    "supplier": "ACME",
                    "min_score": 0.12,
                    "top_k": 5,
                    "parse_confidence": 0.9,
                    "total_devices": 2,
                    "total_items": 1,
                    "requirement_blocks": [],
                    "device_rows": [
                        {
                            "index": 2,
                            "device_name": "Man hinh B",
                            "product_type": "Monitor",
                            "technical_spec_text": "Spec A",
                            "display_technical_spec_text": "Spec A",
                            "datasheets": [
                                {
                                    "url": "https://example.com/spec-a.pdf",
                                    "datasheet_spec_text": "matched::A",
                                }
                            ],
                        },
                        {
                            "index": 1,
                            "device_name": "Man hinh B",
                            "product_type": "Monitor",
                            "technical_spec_text": "Spec A",
                            "display_technical_spec_text": "Spec A",
                            "datasheets": [
                                {
                                    "url": "https://example.com/spec-a.pdf",
                                    "datasheet_spec_text": "matched::A",
                                }
                            ],
                        },
                    ],
                    "items": [{"device_index": 1}],
                }
            )

    handler._build_upload_requirement_search_use_case = lambda **_kwargs: _FakeUseCase()
    handler._send_json = lambda _status, payload: sent_payload.update(payload)

    handler._serve_datasheet_search_upload()

    assert captured_call["filename"] == "yeu-cau.docx"
    assert captured_call["content"] == b"fake-docx-content"
    assert captured_call["content_type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert captured_call["pdf_backend"] == "docling"
    assert captured_call["requested_product_type"] == "Monitor"
    assert captured_call["supplier"] == "ACME"
    assert captured_call["extract_only"] is False
    assert sent_payload["request_id"] == "upload-001"
    assert sent_payload["total_devices"] == 1
    assert sent_payload["total_items"] == 1
    assert sent_payload["product_type"] == "Monitor"
    assert len(sent_payload["device_rows"]) == 1
    assert sent_payload["device_rows"][0]["merged_count"] == 2
    assert sent_payload["device_rows"][0]["merged_indexes"] == [2, 1]
    assert sent_payload["device_rows"][0]["display_index"] == 1


def test_serve_requirement_parser_labels_uses_parser_audit_use_case_and_returns_report() -> None:
    body = json.dumps(
        {
            "request_id": "req-parser-001",
            "block_index": 1,
            "labels": [
                {"constraint_index": 1, "expected_classification": "must_have"},
                {"constraint_index": 2, "expected_classification": "exclusions"},
            ],
        }
    ).encode("utf-8")

    handler = object.__new__(TbmtRequestHandler)
    handler.headers = {
        "Content-Length": str(len(body)),
        "Content-Type": "application/json; charset=utf-8",
    }
    handler.rfile = BytesIO(body)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(),
        session_factory=None,
        logger=_FakeLogger(),
    )

    captured_call: dict[str, object] = {}
    sent_payload: dict[str, object] = {}

    def _fake_apply(**kwargs):
        captured_call.update(kwargs)
        return {
            "request_count": 1,
            "block_count": 1,
            "applied_label_count": 2,
            "requests": [{"request_id": "req-parser-001", "precision": 0.5}],
        }

    handler._apply_requirement_parser_label_payload = _fake_apply
    handler._get_requirement_parser_metrics_report = lambda **kwargs: {
        "request_id": kwargs["request_id"],
        "precision": 0.5,
        "top_fields": kwargs["top_fields"],
        "focus_fields": [],
        "by_classification": [],
        "blocks": [],
    }
    handler._send_json = lambda _status, payload: sent_payload.update(payload)

    handler._serve_requirement_parser_labels()

    assert captured_call["request_id"] == "req-parser-001"
    assert captured_call["block_index"] == 1
    assert captured_call["payload"]["labels"][1]["expected_classification"] == "exclusions"
    assert sent_payload["apply"]["applied_label_count"] == 2
    assert sent_payload["report"]["request_id"] == "req-parser-001"
    assert sent_payload["report"]["precision"] == 0.5


def test_serve_requirement_parser_metrics_returns_json_report() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(),
        session_factory=None,
        logger=_FakeLogger(),
    )

    captured_call: dict[str, object] = {}
    sent_payload: dict[str, object] = {}

    def _fake_report(**kwargs):
        captured_call.update(kwargs)
        return {
            "request_id": kwargs["request_id"],
            "precision": 0.75,
            "top_fields": kwargs["top_fields"],
            "focus_fields": [{"field_name": "refresh_rate_hz", "precision": 0.0}],
            "by_classification": [],
            "blocks": [],
        }

    handler._get_requirement_parser_metrics_report = _fake_report
    handler._send_json = lambda _status, payload: sent_payload.update(payload)

    handler._serve_requirement_parser_metrics("request_id=req-parser-001&top_fields=7")

    assert captured_call == {"request_id": "req-parser-001", "top_fields": 7}
    assert sent_payload["request_id"] == "req-parser-001"
    assert sent_payload["precision"] == 0.75
    assert sent_payload["top_fields"] == 7


def test_serve_requirement_parser_metrics_supports_html_report() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(),
        session_factory=None,
        logger=_FakeLogger(),
    )

    sent_html: dict[str, object] = {}
    handler._get_requirement_parser_metrics_report = lambda **kwargs: {
        "request_id": kwargs["request_id"],
        "precision": 0.75,
        "top_fields": kwargs["top_fields"],
        "predicted_constraint_count": 4,
        "labeled_constraint_count": 4,
        "unlabeled_constraint_count": 0,
        "correct_constraint_count": 3,
        "focus_fields": [
            {
                "field_name": "refresh_rate_hz",
                "precision": 0.0,
                "labeled_constraint_count": 1,
                "predicted_constraint_count": 1,
                "unlabeled_constraint_count": 0,
                "confusion_pairs": {"should_have->must_have": 1},
            }
        ],
        "by_classification": [
            {
                "predicted_classification": "should_have",
                "precision": 0.0,
                "labeled_constraint_count": 1,
                "predicted_constraint_count": 1,
                "unlabeled_constraint_count": 0,
            }
        ],
        "blocks": [
            {
                "block_index": 1,
                "precision": 0.75,
                "labeled_constraint_count": 4,
                "predicted_constraint_count": 4,
                "unlabeled_constraint_count": 0,
            }
        ],
    }
    handler._send_html = lambda _status, content: sent_html.update({"content": content})

    handler._serve_requirement_parser_metrics("request_id=req-parser-001&top_fields=3", as_html=True)

    assert "Requirement Parser Metrics" in sent_html["content"]
    assert "req-parser-001" in sent_html["content"]
    assert "refresh_rate_hz" in sent_html["content"]
    assert "should_have-&gt;must_have" in sent_html["content"]


def test_sanitize_upload_filename_strips_paths() -> None:
    assert TbmtRequestHandler._sanitize_upload_filename("../tmp/spec.pdf") == "spec.pdf"
    assert TbmtRequestHandler._sanitize_upload_filename(r"..\\tmp\\thong-so.xlsx") == "thong-so.xlsx"


def test_server_upload_pdf_extractor_enables_optional_pdfplumber(monkeypatch, tmp_path) -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def extract_text(self, file_path) -> str:
            captured["file_path"] = file_path
            return "web spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    extracted = handler._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
    )

    assert extracted == "web spec text"
    assert captured["enable_ocr_fallback"] is True
    assert captured["pdf_extraction_strategy"] == "auto"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is True
    assert captured["try_surya_pdf"] is False
    assert captured["try_pdftotext_layout_pdf"] is True
    assert captured["try_opendataloader_pdf"] is False


def test_server_upload_pdf_extractor_supports_docling_backend(monkeypatch, tmp_path) -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)
            self.last_extraction_details = {
                "used_backend": "docling",
                "attempted_backends": ["docling"],
                "backend_failures": {},
                "text_length": 123,
            }

        def extract_text(self, file_path) -> str:
            captured["file_path"] = file_path
            return "web docling text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    extracted = handler._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="docling",
    )

    assert extracted == "web docling text"
    assert captured["enable_ocr_fallback"] is True
    assert captured["pdf_extraction_strategy"] == "auto"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is True
    assert handler._last_upload_extract_metadata["used_backend"] == "docling"


def test_server_upload_pdf_extractor_supports_opendataloader_backend(monkeypatch, tmp_path) -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)
            self.last_extraction_details = {
                "used_backend": "opendataloader",
                "attempted_backends": ["opendataloader"],
                "backend_failures": {},
                "text_length": 123,
            }

        def extract_text(self, file_path) -> str:
            captured["file_path"] = file_path
            return "web opendataloader text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    extracted = handler._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="opendataloader",
    )

    assert extracted == "web opendataloader text"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is False
    assert captured["try_opendataloader_pdf"] is True
    assert handler._last_upload_extract_metadata["used_backend"] == "opendataloader"


def test_server_upload_pdf_extractor_supports_camelot_backend(monkeypatch, tmp_path) -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)
            self.last_extraction_details = {
                "used_backend": "camelot",
                "attempted_backends": ["camelot"],
                "backend_failures": {},
                "text_length": 123,
            }

        def extract_text(self, file_path) -> str:
            captured["file_path"] = file_path
            return "web camelot text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    extracted = handler._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="camelot",
    )

    assert extracted == "web camelot text"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_camelot_pdf"] is True
    assert captured["try_docling_pdf"] is False
    assert handler._last_upload_extract_metadata["used_backend"] == "camelot"


def test_server_upload_pdf_extractor_supports_procurement_backend(monkeypatch, tmp_path) -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)
            self.last_extraction_details = {
                "used_backend": "procurement",
                "attempted_backends": ["procurement"],
                "backend_failures": {},
                "text_length": 123,
            }

        def extract_text(self, file_path) -> str:
            captured["file_path"] = file_path
            return "web procurement text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    extracted = handler._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="procurement",
    )

    assert extracted == "web procurement text"
    assert captured["try_procurement_table_pdf"] is True
    assert captured["try_pdfplumber_pdf"] is True
    assert captured["try_docling_pdf"] is False
    assert handler._last_upload_extract_metadata["used_backend"] == "procurement"


def test_server_upload_pdf_extractor_supports_hybrid_backend(monkeypatch, tmp_path) -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)
            self.last_extraction_details = {
                "used_backend": "docling",
                "attempted_backends": ["docling"],
                "backend_failures": {},
                "text_length": 123,
            }

        def extract_text(self, file_path) -> str:
            captured["file_path"] = file_path
            return "web hybrid text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    extracted = handler._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="hybrid",
    )

    assert extracted == "web hybrid text"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is True
    assert captured["try_surya_pdf"] is False
    assert handler._last_upload_extract_metadata["used_backend"] == "docling"


def test_server_upload_pdf_extractor_raises_clear_error_for_scan_pdf_without_ocr(monkeypatch, tmp_path) -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            self.last_extraction_details = {
                "used_backend": None,
                "attempted_backends": ["opendataloader", "pypdf", "ocr"],
                "backend_failures": {"ocr": "OCR is unavailable"},
                "text_length": 0,
            }

        def extract_text(self, file_path) -> str:
            return ""

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    with pytest.raises(ValueError, match="image-only/scanned.*OCR is unavailable"):
        handler._extract_uploaded_file_text(
            filename="scan.pdf",
            content=b"%PDF-1.7 fake",
            pdf_backend="opendataloader",
        )


def test_server_upload_docx_extractor_stores_structured_document_metadata(monkeypatch, tmp_path) -> None:
    from src.files.structured_document import StructuredDocument, StructuredRow

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(download_dir=tmp_path),
        logger=_FakeLogger(),
    )

    structured_document = StructuredDocument(
        source_format="docx",
        archetype="technical_spec_table",
        rows=(StructuredRow(row_type="device_item", index="1", label="Camera IP"),),
    )

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            self.last_extraction_details = {
                "used_backend": "docx",
                "attempted_backends": [],
                "backend_failures": {},
                "text_length": 42,
            }
            self.last_structured_document = structured_document

        def extract_text(self, file_path) -> str:
            return "1 Camera IP"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    extracted = handler._extract_uploaded_file_text(
        filename="spec.docx",
        content=b"fake-docx",
    )

    assert extracted == "1 Camera IP"
    assert handler._last_upload_structured_document is structured_document
    assert handler._last_upload_extract_metadata["structured_archetype"] == "technical_spec_table"
    assert handler._last_upload_extract_metadata["structured_row_count"] == 1


def test_extract_relevant_datasheet_specs_supports_server_style_specs() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    CPU: E-2434 3.4 GHz
    Memory: 16GB DDR5
    Hard Disks: 2TB SATA x2 RAID 1
    Form Factor: 1U Rack
    """
    datasheet_text = """
    Summary: Rack server with multi-core CPU support
    Memory: DDR5 ECC support up to 128 GB
    Storage: 2 x SATA / RAID 1 supported
    Form factor: 1U rackmount chassis
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "DDR5" in extracted
    assert "RAID" in extracted
    assert "1U rackmount chassis" in extracted


def test_extract_relevant_datasheet_specs_hides_unmatched_raid_support_line_for_nvr_without_raid_evidence() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Hỗ trợ tối thiểu các RAID 0/1/5/6/10
    """
    datasheet_text = """
    Dahua Technology Lite NVR4232-4KS3 network video recorder 1U
    32CH 1U 2HDDs Network Video Recorder
    HDD capacity: 0 GB
    Number of HDDs supported: 2
    Maximum storage capacity: 6 TB
    Internal SATA ports quantity: 2
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert extracted == ""


def test_extract_relevant_datasheet_specs_maps_abnormal_alarm_field_separately() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Đầu ghi hình
    - Cảnh báo bất thường: Camera offline, storage error, disk full, IP conflict, MAC conflict, login lock, abnormal behaviour of fan
    """
    datasheet_text = """
    Alarm event: Camera offline, storage error, disk full, IP conflict, MAC conflict, login lock, abnormal behaviour of fan
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Cảnh báo bất thường: Camera offline; Storage error; Disk full; IP conflict; MAC conflict; Login lock; Fan abnormal" in extracted


def test_extract_relevant_datasheet_specs_keeps_only_abnormal_tokens_for_event_alarm_field() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Đầu ghi hình
    - Cảnh báo bất thường: IP conflict, illegal login
    """
    datasheet_text = """
    Basic Event Motion detection, video tampering alarm, exception (IP address conflict, illegal login)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Cảnh báo bất thường: IP conflict; Illegal login; Tampering" in extracted
    assert "Motion detection" not in extracted


def test_extract_relevant_datasheet_specs_aligns_each_spec_line_and_hides_unmatched_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    2 May tinh giam sat
    - CPU: i7-12700 (2.1 GHz-4.9 GHz, 25 MB Cache, 12 Cores, 20 Threads).
    - Memory: Ram 8GBx2.
    - Hard Disks: 1TB SSDx1.
    - Graphic Card: UHD Graphics 770 (intergrated in i5-12500/ i7-12700).
    - Window: Windows 11 Pro/3 years PSP.
    """
    datasheet_text = """
    Processor: Intel Core i7-12700, 2.1 GHz base frequency, up to 4.9 GHz, 12 cores, 20 threads
    Internal memory: 16 GB DDR4-SDRAM
    Storage: 1 TB SSD
    Operating system: No OS installed
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Core i7-12700, 2.1 GHz base frequency, up to 4.9 GHz, 12 cores, 20 threads" in extracted
    assert "- Memory: 16 GB DDR4-SDRAM" in extracted
    assert "- Hard Disks: 1 TB SSD" in extracted
    assert "- Graphic Card:" not in extracted
    assert "- Window:" not in extracted


def test_extract_relevant_datasheet_specs_handles_flattened_icecat_summary_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - CPU: Intel Core 7 150U.
    - Memory: Ram 8GBx2.
    - Hard Disks: 1TB SSDx1.
    - Graphic Card: Intel Graphics.
    - Window: Windows 11 Pro.
    """
    datasheet_text = """
    ma_tbmt: ICECAT-CATALOG device_index: 5666 product_type: Computer supplier: MSI
    product_name: MSI Cubi NUC 1M Intel Core 7 150U Desktop PC, NUC, SFF, Mini Computer, HTPC, (16GB RAM, 1TB Storage, Windows 11 PRO), Intel Graphics/DDR5/Dual ThunderBolt 4/Dual HDMI/Dual LAN/WiFi 6E/BT 5.3/VESA
    icecat product: MSI Cubi NUC 1M Intel Core 7 150U Desktop PC, NUC, SFF, Mini Computer, HTPC, (16GB RAM, 1TB Storage, Windows 11 PRO), Intel Graphics/DDR5/Dual ThunderBolt 4/Dual HDMI/Dual LAN/WiFi 6E/BT 5.3/VESA
    summary: MSI Cubi NUC 1M Intel Core 7 150U Desktop PC, NUC, SFF, Mini Computer, HTPC, (16GB RAM, 1TB Storage, Windows 11 PRO), Intel Graphics/DDR5/Dual ThunderBolt 4/Dual HDMI/Dual LAN/WiFi 6E/BT 5.3/VESA. Processor family: Intel Core 7, Processor model: 150U. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM, Memory clock speed: 5200 MHz. Total storage capacity: 1 TB, Storage media: SSD, Card reader integrated. On-board graphics card model: Intel Graphics. Operating system installed: Windows 11 Pro. Power supply: 120 W.
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Core 7; 150U" in extracted
    assert "- Memory: 16 GB; DDR5-SDRAM; 5200 MHz" in extracted
    assert "- Hard Disks: 1 TB; SSD, Card reader integrated" in extracted
    assert "- Graphic Card: Intel Graphics" in extracted
    assert "- Window: Windows 11 Pro" in extracted
    assert "MSI Cubi NUC" not in extracted


def test_extract_relevant_datasheet_specs_enriches_cpu_and_appends_missing_graphics_and_window() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - CPU: Intel Core 7.
    - Memory: Ram 16GB DDR5.
    """
    datasheet_text = """
    summary: MSI Cubi NUC 1M. Processor family: Intel Core 7, Processor model: 150U. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. On-board graphics card model: Intel Graphics. Operating system installed: Windows 11 Pro.
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Core 7; 150U" in extracted
    assert "- Memory: 16 GB; DDR5-SDRAM" in extracted
    assert "- Graphic Card: Intel Graphics" in extracted
    assert "- Window: Windows 11 Pro" in extracted


def test_extract_relevant_datasheet_specs_formats_power_and_trims_storage_tail() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    CPU: E-2434 3.4 GHz
    Memory: 16GB DDR5
    Hard Disks: 4TB SATA x2 RAID 1
    Power 600 W Platinum 100 - 240 VAC or 240 VDC (Single / Dual power).
    Window: Win Svr 2019 Std/3 years PSP.
    Form Factor: 1U Rack
    Bao hanh: 12 thang.
    """
    datasheet_text = """
    summary: DELL PowerEdge R360. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz, Processor model: E-2414. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. Total storage capacity: 4 TB, HDD interface: SATA III. Ethernet LAN. Power supply: 600 W. Chassis type: Rack (1U)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "CPU: Intel Xeon E; E-2414; 2.6 GHz" in extracted
    assert "Memory: 16 GB; DDR5-SDRAM" in extracted
    assert "Hard Disks: 4 TB; SATA III" in extracted
    assert "Power: 600 W" in extracted
    assert "Window:" not in extracted
    assert "Form Factor: Rack (1U)" in extracted
    assert "Bao hanh:" not in extracted
    assert "Ethernet LAN" not in extracted


def test_extract_relevant_datasheet_specs_skips_product_summary_chunks() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Camera Bullet
    Do phan giai toi thieu 4MP
    Cam bien 1/2.7 CMOS
    """
    datasheet_text = """
    icecat product: TP-Link INSIGHT S385 Bullet IP security camera Outdoor 3840 x 2160 pixels Wall
    datasheet_spec: CMOS, Optical sensor size: 1 / 2.7"
    datasheet_spec: 3840 x 2160
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "1 / 2.7" in extracted
    assert "Icecat product:" not in extracted


def test_extract_relevant_datasheet_specs_keeps_camera_bullet_lines_and_skips_graphics_false_positive() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    + Camera Bullet (camere ong)
    ?Do phan giai toi thieu 2MP (1920x1080).
    ?Cam bien 1/2.7" CMOS, ho tro anh sang yeu.
    ?Chuan nen H.265/H.264+ tiet kiem bang thong.
    ?Ho tro: DWDR, 3DNR, HLC, BLC, Digital Watermarking.
    ?Ho tro nhan dien nguoi (Human Detection).
    ?Tich hop Micro thu am.
    ?Ho tro PoE hoac 12VDC.
    ?Nguon cap 12VDC/PoE.
    ?Canh bao: Tampering, mat mang, xung dot IP, truy cap trai phep.
    ?Chuan bao ve: IP67.
    ?Tam nhin IR/Warm Light >= 50m.
    ?Hoat dong ngoai troi, chiu moi truong nhiet do cao/thap.
    """
    datasheet_text = """
    + Camera Bullet (camere ong) TP-Link INSIGHT S385 Bullet IP security camera Outdoor 3840 x 2160 pixels Wall
    Image sensor number: 1
    Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")
    Video compression formats H.264, H.264+, H.265, H.265+
    VBR, BLC/3D DNR/HLC/SmartIR, 120 dB, 12V DC +- 5%, Max. 10.5 W, 5.5 mm Coaxial Power Plug, PoE: 802.3af/at, class 0, Max. 11.5 W, IP67, 184 x 74 x 74 mm, 0.525 kg, White
    Audio output channels: 1.0 channels
    Built-in microphone yes
    Night vision distance: 50 m
    LED type: IR/Warm Light
    Power source type: DC, PoE
    Supported graphics resolutions
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert 'Optical sensor size: 25.4 / 2.7 mm (1 / 2.7")' in extracted
    assert "Video compression formats H.264, H.264+, H.265, H.265+" in extracted
    assert "Built-in microphone yes" in extracted
    assert "50 m" in extracted
    assert "Power source type: DC, PoE" in extracted
    assert "?Canh bao:" not in extracted
    assert "Graphic Card" not in extracted
    assert "Supported graphics resolutions" not in extracted
    assert "1.0 channels" not in extracted
    assert "Image sensor number" not in extracted
    assert "IR/Warm Light" not in extracted


def test_extract_relevant_datasheet_specs_splits_icecat_html_breaks_before_matching_camera_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    + Camera Bullet (camere ong)
    ?Chuan nen H.265/H.264+ tiet kiem bang thong.
    ?Ho tro: DWDR, 3DNR, HLC, BLC, Digital Watermarking.
    ?Tam nhin IR/Warm Light >= 40m.
    """
    datasheet_text = r"""
    max IR distance: 40 m\u003cbr\u003e- ROI, SMART H.264+/H.265+, flexible coding, applicable to various bandwidth and storage environments\u003cbr\u003e- Rotation mode, WDR, 3D NR, HLC, BLC, digital watermarking, applicable to various monitoring scenes\u003cbr\u003e- Intelligent
    Video compression formats: H.264, H.264B, H.265, M-JPEG
    Video formats supported: H.264+, H.265+
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert r"\u003cbr\u003e" not in extracted
    assert "?Hong ngoai (IR): 40 m" in extracted
    assert "?Ho tro: Rotation mode, WDR, 3D NR, HLC, BLC, digital watermarking, applicable to various monitoring scenes" in extracted
    assert "Video compression formats H.264, H.264B, H.265, M-JPEG" in extracted
    assert "Video formats supported: H.264+, H.265+" in extracted
    assert "?Chuan nen: 40 m" not in extracted
    assert "?Ho tro: 40 m" not in extracted


def test_extract_relevant_datasheet_specs_strips_icecat_json_noise_from_video_compression() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    + Camera Bullet (camere ong)
    ?Chuan nen H.265/H.264+ tiet kiem bang thong.
    """
    datasheet_text = """
    H.265: 32 kbps–8192 kbps","description":"","value":"; H.264: 32 kbps–8192 kbps; Video compression formats H.264, H.264B, H.264H, H.265, M-JPEG
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert '?Chuan nen: Video compression formats H.264, H.264B, H.264H, H.265, M-JPEG' in extracted
    assert 'description":"","value":"' not in extracted
    assert "32 kbps" not in extracted


def test_extract_relevant_datasheet_specs_strips_icecat_json_noise_from_video_compression_with_supported_formats() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Camera giám sát
    - Chuẩn nén:
    """
    datasheet_text = """
    H.265: 3 kbps–20480 kbps","description":"","value":"H.264: 3 kbps–20480 kbps; Video compression formats H.264, H.265; Video formats supported: H.264, H.264B, H.265
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Chuẩn nén: Video compression formats H.264, H.265; Video formats supported: H.264, H.264B, H.265" in extracted
    assert 'description":"","value":"' not in extracted
    assert "20480 kbps" not in extracted


def test_extract_relevant_datasheet_specs_maps_video_recorder_ip_camera_input_channels() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Đầu ghi hình
    - Hỗ trợ đầu vào 64 kênh IP camera
    """
    datasheet_text = """
    Network video recorder
    64-ch IP video input
    Incoming bandwidth: 384 Mbps
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Đầu vào video IP: 64 kênh" in extracted
    assert "64-ch IP video input" not in extracted


def test_extract_relevant_datasheet_specs_strips_icecat_app_shell_tail() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Màn hình quan sát
    - Kích thước 27 inch
    """
    datasheet_text = """
    Display diagonal: 68.6 cm (27")","rtb":[],"story":null,"videos":[],"tour3d":[{"ID":"x"}],"related":[{"id":0,"productName":"Monitor arm"}],"multimedia":[{"id":"m"}],"reviews":[]}}
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert '68.6 cm (27")' in extracted
    assert '"tour3d":' not in extracted
    assert '"related":' not in extracted
    assert '"multimedia":' not in extracted
    assert '"rtb":' not in extracted


def test_extract_relevant_datasheet_specs_keeps_only_ip_codes_from_icecat_protection_marketing() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Camera giám sát
    - Tiêu chuẩn bảo vệ:
    """
    datasheet_text = r"""
    Reliable IP67 for stable outdoor performance","Flexible Management and; \u003cb\u003ePoE \u0026 IP67; \u003c/b\u003eOutdoor PoE connection makes your wiring remarkably easy. Reliable IP67 enables stable outdoor performance
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Tiêu chuẩn bảo vệ: IP67" in extracted
    assert "Reliable IP67" not in extracted
    assert "Outdoor PoE connection" not in extracted
    assert "Flexible Management" not in extracted
    assert r"\u003cb\u003e" not in extracted


def test_extract_relevant_datasheet_specs_shortens_bullet_camera_labels_to_field_names() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = (
        "\u2022\u0110\u1ed9 ph\u00e2n gi\u1ea3i t\u1ed1i thi\u1ec3u 2MP (1920\u00d71080).\n"
        "\u2022C\u1ea3m bi\u1ebfn 1/2.7\" CMOS, h\u1ed7 tr\u1ee3 \u00e1nh s\u00e1ng y\u1ebfu.\n"
        "\u2022Chu\u1ea9n n\u00e9n H.265/H.264+ ti\u1ebft ki\u1ec7m b\u0103ng th\u00f4ng.\n"
    )
    datasheet_text = """
    Max. Resolution 2304 x 1296 pixels
    Optical sensor size: 25.4 / 2.8 mm (1 / 2.8")
    Video compression formats H.264, H.265
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "\u2022\u0110\u1ed9 ph\u00e2n gi\u1ea3i: Max. Resolution 2304 x 1296 pixels" in extracted
    assert "\u2022C\u1ea3m bi\u1ebfn: Optical sensor size: 25.4 / 2.8 mm (1 / 2.8\")" in extracted
    assert "\u2022Chu\u1ea9n n\u00e9n: Video compression formats H.264, H.265" in extracted
    assert "\u2022C\u1ea3m bi\u1ebfn 1/2.7" not in extracted
    assert "\u2022Chu\u1ea9n n\u00e9n H.265/H.264+" not in extracted


def test_extract_relevant_datasheet_specs_ignores_inline_procurement_quantity_noise() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = (
        '1.1 Camera Dome IP Cam bien hinh anh: >= 1/2.7" Progressive Scan CMOS Cai 56\n'
        "Do phan giai toi da >= 1920 x 1080\n"
    )
    datasheet_text = """
    Image Sensor: 1/2.8" Progressive Scan CMOS
    Max. Resolution 1920 x 1080
    Video compression formats H.265, H.264
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert 'Cam bien: 1/2.8" Progressive Scan CMOS' in extracted
    assert "Do phan giai: Max. Resolution 1920 x 1080" in extracted
    assert "Cai 56" not in extracted


def test_split_technical_spec_entries_strips_pipe_row_prefix_and_dedupes_tail_lines() -> None:
    technical_spec = (
        "1 | IR Fixed-Focal Dome Network Camera | IR Fixed-Focal Dome Network Camera | C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u 1/2.9\u201d 4MP PS CMOS, 4 MP (2688 \u00d71520) @25/30 fps,\n"
        "H\u1ed7 tr\u1ee3 chu\u1ea9n H.265, H.264 encoding\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, RTP, HTTP\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c tr\u00ecnh duy\u1ec7t IE, Chrome, Firefox\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, RTP, HTTP\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c tr\u00ecnh duy\u1ec7t IE, Chrome, Firefox.\n"
    )

    entries = split_technical_spec_entries(technical_spec)
    labels = [_format_technical_spec_label(entry) for entry in entries]

    assert entries[0].startswith("C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u")
    assert labels == [
        "C\u1ea3m bi\u1ebfn:",
        "Chu\u1ea9n n\u00e9n:",
        "Giao th\u1ee9c:",
        "Tr\u00ecnh duy\u1ec7t h\u1ed7 tr\u1ee3:",
    ]


def test_split_technical_spec_entries_shortens_mixed_camera_requirement_labels() -> None:
    technical_spec = (
        "C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u 1/2.9” 4MP PS CMOS, 4 MP (2688 \u00d71520) @25/30 fps,\n"
        "H\u1ed7 tr\u1ee3 chu\u1ea9n H.265, H.264 encoding\n"
        "WDR (\u2265120dB), Day/Night (ICR), 3D NR, ROI, AWB, AGC, BLC, HLC.\n"
        "H\u1ed7 tr\u1ee3 t\u1ed1i thi\u1ec3u Dual stream, 3.6 mm Fixed Lens v\u00e0 d\u1ea3i IR t\u1ed1i thi\u1ec3u 30 Mtr\n"
        "Micro t\u00edch h\u1ee3p, t\u1ed1i thi\u1ec3u 1 k\u00eanh Audio input v\u00e0 1 k\u00eanh Audio output.\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, DNS,RTCP, NTP, RTP, HTTP, HTTPS, TCP/IP, PPPoE, NFS, UDP, ICMP, SSL, DHCP, SMTP, RTSPS, ONVIF (Profie S, Profie G, Profie T); SFTP, NAS\u2026.\n"
        "Alarm event: Network disconnection, IP conflict, illegal access, Motion detection, Video tampering, Tripwire, Intrusion, Scene changing, Audio detection, External alarm, SMD, Security exception.\n"
        "H\u1ed7 tr\u1ee3 SDK, API, v\u00e0 \u0111\u00e1p \u1ee9ng c\u00e1c ti\u00eau chu\u1ea9n an to\u00e0n theo qui \u0111\u1ecbnh.\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c tr\u00ecnh duy\u1ec7t IE, Chrome, Firefox\n"
        "\u0110\u00e1p \u1ee9ng chu\u1ea9n IP67 & IK10, 12 VDC/PoE (802.3af)"
    )

    entries = split_technical_spec_entries(technical_spec)
    labels = [_format_technical_spec_label(entry) for entry in entries]

    assert labels == [
        "C\u1ea3m bi\u1ebfn:",
        "Chu\u1ea9n n\u00e9n:",
        "Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng:",
        "\u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1:",
        "Ch\u1ee9c n\u0103ng thu \u00e2m:",
        "Giao th\u1ee9c:",
        "Tinh nang phan tich:",
        "SDK/API:",
        "Tr\u00ecnh duy\u1ec7t h\u1ed7 tr\u1ee3:",
        "Ti\u00eau chu\u1ea9n b\u1ea3o v\u1ec7:",
    ]


def test_split_technical_spec_entries_keeps_non_redundant_pipe_table_rows() -> None:
    technical_spec = (
        "1 | \u0110\u1ea7u ghi h\u00ecnh | M\u00e3 hi\u1ec7u: DHI-NVR5208-EI | C\u00e1i | 1\n"
        "2 | Camera c\u1ed1 \u0111\u1ecbnh | DAHUA DHI-ITC413-PW4D-IZ1 | C\u00e1i | 2\n"
        "3 | Camera quay qu\u00e9t | DH-SD6CE225DB-HNY | C\u00e1i | 1"
    )

    entries = split_technical_spec_entries(technical_spec)
    formatted = format_technical_spec_text_for_display(technical_spec)

    assert entries == [technical_spec]
    assert formatted == technical_spec


def test_split_technical_spec_entries_keeps_switch_port_label_intact() -> None:
    technical_spec = (
        "1 Thiet bi chuyen mach\n"
        "- Giao dien cong ket noi:\n"
        "- Tieu chuan PoE:\n"
    )

    entries = split_technical_spec_entries(technical_spec)

    assert entries == [
        "- Giao dien cong ket noi:",
        "- Tieu chuan PoE:",
    ]


def test_format_technical_spec_text_for_display_renders_short_labels_with_requirement_values() -> None:
    technical_spec = (
        "1 | IR Fixed-Focal Dome Network Camera | IR Fixed-Focal Dome Network Camera | C\u1ea3m bi\u1ebfn t\u1ed1i thi\u1ec3u 1/2.9\u201d 4MP PS CMOS, 4 MP (2688 \u00d71520) @25/30 fps,\n"
        "H\u1ed7 tr\u1ee3 chu\u1ea9n H.265, H.264 encoding\n"
        "Micro t\u00edch h\u1ee3p, t\u1ed1i thi\u1ec3u 1 k\u00eanh Audio input v\u00e0 1 k\u00eanh Audio output.\n"
        "H\u1ed7 tr\u1ee3 c\u00e1c giao th\u1ee9c: IPv6, IPv4, RTP, HTTP\n"
        "Alarm event: Network disconnection, IP conflict, illegal access.\n"
        "\u0110\u00e1p \u1ee9ng chu\u1ea9n IP67 & IK10, 12 VDC/PoE (802.3af)"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert 'C\u1ea3m bi\u1ebfn: 1/2.9" Progressive Scan CMOS' in formatted
    assert "\u0110\u1ed9 ph\u00e2n gi\u1ea3i: 4 MP (2688 \u00d71520)" in formatted
    assert "T\u1ed1c \u0111\u1ed9 khung h\u00ecnh: 25/30 fps" in formatted
    assert "Chu\u1ea9n n\u00e9n: H.265, H.264 encoding" in formatted
    assert "Ch\u1ee9c n\u0103ng thu \u00e2m: t\u1ed1i thi\u1ec3u 1 k\u00eanh Audio input" in formatted
    assert "Giao th\u1ee9c: IPv6, IPv4, RTP, HTTP" in formatted
    assert "Tinh nang phan tich: Network disconnection, IP conflict, illegal access" in formatted
    assert "Ti\u00eau chu\u1ea9n b\u1ea3o v\u1ec7: IP67; IK10" in formatted
    assert formatted.count("Giao th\u1ee9c:") == 1


def test_format_technical_spec_text_for_display_splits_compound_camera_sensor_line() -> None:
    technical_spec = (
        'Camera gi\u00e1m s\u00e1t\n'
        '- C\u1ea3m bi\u1ebfn h\u00ecnh \u1ea3nh: 1/2.7" Progressive Scan CMOS, 2 megapixel, 1920 x 1080 @25/30 fps\n'
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Camera")

    assert 'C\u1ea3m bi\u1ebfn: 1/2.7" Progressive Scan CMOS' in formatted
    assert "\u0110\u1ed9 ph\u00e2n gi\u1ea3i: 2 MP (1920 x 1080)" in formatted
    assert "T\u1ed1c \u0111\u1ed9 khung h\u00ecnh: 25/30 fps" in formatted


def test_format_technical_spec_text_for_display_splits_compound_camera_lens_ir_line() -> None:
    technical_spec = (
        "Camera gi\u00e1m s\u00e1t\n"
        "H\u1ed7 tr\u1ee3 t\u1ed1i thi\u1ec3u Dual stream, 3.6 mm Fixed Lens v\u00e0 d\u1ea3i IR t\u1ed1i thi\u1ec3u 30 Mtr\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Camera")

    assert "\u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1: 3.6 mm Fixed Lens" in formatted
    assert "H\u1ed3ng ngo\u1ea1i (IR): 30 m" in formatted


def test_format_technical_spec_text_for_display_skips_inline_table_header_noise_between_camera_lines() -> None:
    technical_spec = (
        "Camera gi\u00e1m s\u00e1t\n"
        "- Kim lo\u1ea1i, IP67\n"
        "141 TT T\u00ean h\u00e0ng h\u00f3a/d\u1ecbch v\u1ee5 Y\u00eau c\u1ea7u k\u1ef9 thu\u1eadt\n"
        "- Dolynk Care, SmartDDNS, Auto Register, ONVIF,...\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Camera")

    assert "141 TT T\u00ean h\u00e0ng h\u00f3a/d\u1ecbch v\u1ee5 Y\u00eau c\u1ea7u k\u1ef9 thu\u1eadt" not in formatted
    assert "Ti\u00eau chu\u1ea9n b\u1ea3o v\u1ec7: IP67" in formatted
    assert "Giao th\u1ee9c: Dolynk Care, SmartDDNS, Auto Register, ONVIF" in formatted


def test_format_technical_spec_text_for_display_maps_camera_alarm_audio_wdr_and_warranty_lines() -> None:
    technical_spec = (
        "Camera gi\u00e1m s\u00e1t\n"
        "- WDR, 3D NR, HLC, BLC\n"
        "- Alarm I/O: 1 v\u00e0o, 1 ra; Audio I/O: 1 v\u00e0o, 1 ra\n"
        "- B\u1ea3o h\u00e0nh 1 \u0111\u1ed5i 1 trong 12 th\u00e1ng t\u1ea1i n\u01a1i l\u1eafp \u0111\u1eb7t\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Camera")

    assert "Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng: WDR, 3D NR, HLC, BLC" in formatted
    assert "Alarm I/O: 1 v\u00e0o, 1 ra" in formatted
    assert "Audio I/O: 1 v\u00e0o, 1 ra" in formatted
    assert "B\u1ea3o h\u00e0nh: 1 \u0111\u1ed5i 1 trong 12 th\u00e1ng t\u1ea1i n\u01a1i l\u1eafp \u0111\u1eb7t" in formatted


def test_format_technical_spec_text_for_display_repairs_broken_vietnamese_syllables() -> None:
    technical_spec = (
        "Camera gi\u00e1m s\u00e1t\n"
        "- SMD 4.0, Ph\u00e2n bi\u1ec7t chuy\u1ec3n \u0111\u1ed9ng c\u1ee7a Ng\u01b0\u1eddi v \u00e0 Ph\u01b0\u01a1ng ti\u1ec7n\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Camera")

    assert "Ng\u01b0\u1eddi v\u00e0 Ph\u01b0\u01a1ng ti\u1ec7n" in formatted
    assert "v \u00e0" not in formatted


def test_format_technical_spec_text_for_display_splits_desktop_requirements_into_correct_labels() -> None:
    technical_spec = (
        "B\u1ed9 x\u1eed l\u00fd AMD RyzenTM 5 Pro 8600G (4.35 GHz up to 5.00GHz) ho\u1eb7c core i5 th\u1ebf h\u1ec7 14 tr\u1edf l\u00ean (t\u1ed1i thi\u1ec3u 14 core v\u00e0 20 lu\u1ed3ng, 5.00GHz)\n"
        "Ngu\u1ed3n t\u1ed1i thi\u1ec3u 300W\n"
        "Windows 11 Pro 64bit, English\n"
        "1x16 GB DDR5-5200MHz\n"
        "256 GB SSD M.2 PCIe Gen3x4\n"
        "Video Card AMD/ Gigabyte Radeon RX6400 4GB GDDR6\n"
        "Ports: 1 x displayport to HDMI adapter\n"
        "2.4GHz Wireless Combo Keyboard & Mouse,\n"
        "Monitor 23.8 inches: 1920 x 1080 100Hz, Anti-glare, 1 x HDMI and cable 1.8m, 1 x audio out, 16:9 ratio"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "CPU: AMD RyzenTM 5 Pro 8600G" in formatted
    assert "Power: t\u1ed1i thi\u1ec3u 300W" in formatted
    assert "Window: 11 Pro 64bit, English" in formatted
    assert "Memory: 1x16 GB DDR5-5200MHz" in formatted
    assert "Hard Disks: 256 GB SSD M.2 PCIe Gen3x4" in formatted
    assert "Graphic Card: AMD/ Gigabyte Radeon RX6400 4GB GDDR6" in formatted
    assert "Ports: 1 x displayport to HDMI adapter" in formatted
    assert "Power: B\u1ed9 x\u1eed l\u00fd AMD" not in formatted
    assert "Window: s 11 Pro" not in formatted


def test_format_technical_spec_text_for_display_formats_desktop_bundle_from_chuong5() -> None:
    technical_spec = (
        "B\u1ed9 m\u00e1y t\u00ednh \u0111\u1ec3 b\u00e0n\n"
        "- Ki\u1ec3u d\u00e1ng: SLIM case nh\u1ecf g\u1ecdn, c\u00f3 qu\u1ea1t l\u00e0m m\u00e1t th\u00f9ng m\u00e1y.\n"
        "- Ngu\u1ed3n 250W c\u00f4ng su\u1ea5t th\u1ef1c, AC input 145 -240V, 50/60 Hz\n"
        "- Bo mach chu: Chipset Intel H610; H\u1ed7 tr\u1ee3 Intel\n"
        "Core i7 + i5 + i3, 4 x DDR4 DIMM t\u1ed1i \u0111a \u0111\u1ebfn 128GB.\n"
        "- 2 x TPM (1 x TPM2.0 IC onboard, 1 x TPM module connector) 1 x Chassis intrusion header; 4x EZ Debug LED onboard.\n"
        "- C\u00f4ng ngh\u1ec7 ph\u00e1t hi\u1ec7n c\u00e1c h\u01b0 h\u1ecfng CPU, RAM, VGA, BOOT tr\u00ean bo m\u1ea1ch ch\u1ee7 b\u1eb1ng \u0111\u00e8n led tr\u1ef1c quan.\n"
        "- B\u1ea3o m\u1eadt/ T\u00ednh n\u0103ng kh\u00e1c: T\u0103ng c\u01b0\u1eddng b\u1ea3o m\u1eadt v\u1edbi TPM2.0, T\u0103ng t\u1ed1c \u1ed5 c\u1ee9ng, usb, \u1ee9ng d\u1ee5ng v\u0103n ph\u00f2ng.\n"
        "- B\u1ed9 vi x\u1eed l\u00fd: Intel Pentium Gold G7400 b\u1ed9 nh\u1edb \u0111\u1ec7m 6M, 3,70 GHz\n"
        "- B\u1ed9 nh\u1edb: 8GB DDR4; \u1ed4 c\u1ee9ng: 512 GB SSD\n"
        "- \u0110\u1ed3 ho\u1ea1: T\u00edch h\u1ee3p Intel UHD Graphics K\u1ebft n\u1ed1i m\u1ea1ng: Gigabit LAN Controller B\u00e0n ph\u00edm, chu\u1ed9t: CMS K\u1ebft n\u1ed1i USB\n"
        "- H\u1ec7 \u0111i\u1ec1u h\u00e0nh: Windows 11 b\u1ea3n quy\u1ec1n\n"
        "B\u1ea3o h\u00e0nh: 12 th\u00e1ng t\u1ea1i \u0111\u01a1n v\u1ecb s\u1eed d\u1ee5ng\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Computer")

    assert "- Ki\u1ec3u d\u00e1ng: SLIM case nh\u1ecf g\u1ecdn, c\u00f3 qu\u1ea1t l\u00e0m m\u00e1t th\u00f9ng m\u00e1y" in formatted
    assert "- Ngu\u1ed3n: 250W c\u00f4ng su\u1ea5t th\u1ef1c, AC input 145 -240V, 50/60 Hz" in formatted
    assert "- Bo mach chu: Chipset Intel H610; H\u1ed7 tr\u1ee3 Intel Core i7 + i5 + i3, 4 x DDR4 DIMM t\u1ed1i \u0111a \u0111\u1ebfn 128GB" in formatted
    assert "CPU: Core i7 + i5 + i3" not in formatted
    assert "- B\u1ea3o m\u1eadt: 2 x TPM (1 x TPM2.0 IC onboard, 1 x TPM module connector) 1 x Chassis intrusion header; 4x EZ Debug LED onboard" in formatted
    assert "- T\u00ednh n\u0103ng kh\u00e1c: C\u00f4ng ngh\u1ec7 ph\u00e1t hi\u1ec7n c\u00e1c h\u01b0 h\u1ecfng CPU, RAM, VGA, BOOT tr\u00ean bo m\u1ea1ch ch\u1ee7 b\u1eb1ng \u0111\u00e8n led tr\u1ef1c quan" in formatted
    assert "- T\u00ednh n\u0103ng kh\u00e1c: T\u0103ng c\u01b0\u1eddng b\u1ea3o m\u1eadt v\u1edbi TPM2.0, T\u0103ng t\u1ed1c \u1ed5 c\u1ee9ng, usb, \u1ee9ng d\u1ee5ng v\u0103n ph\u00f2ng" in formatted
    assert "- \u0110\u1ed3 ho\u1ea1: T\u00edch h\u1ee3p Intel UHD Graphics" in formatted
    assert "- K\u1ebft n\u1ed1i m\u1ea1ng: Gigabit LAN Controller" in formatted
    assert "- B\u00e0n ph\u00edm, chu\u1ed9t: CMS K\u1ebft n\u1ed1i USB" in formatted
    assert "Memory: C\u00f4ng ngh\u1ec7 ph\u00e1t hi\u1ec7n" not in formatted
    assert "Tinh nang phan tich: 2 x TPM" not in formatted


def test_format_technical_spec_text_for_display_splits_storage_requirements_into_correct_labels() -> None:
    technical_spec = (
        "O cung luu tru du lieu\n"
        "- Dung luong o cung: 10TB\n"
        "- Kich thuoc: 3.5Inch\n"
        "- Toc do quay: 7200rpm\n"
        "- Bo nho Cache: 256MB Chuan giao tiep: SATA3\n"
        "- Nhu cau su dung: Chuyen cho Camera\n"
        "- Tinh nang khac: Su dung cong nghe AllFrame ho tro len den 32 camera HD/kenh, hoat dong\n"
        "24/7. Toi uu hoa phuc vu cho muc dich luu tru giam sat/ DVR/ STB.\n"
        "- Bao hanh: 1 doi 1 trong 12 thang tai noi lap dat"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "- Dung luong o cung: 10TB" in formatted
    assert "- Kich thuoc: 3.5Inch" in formatted
    assert "- Toc do quay: 7200rpm" in formatted
    assert "- Bo nho Cache: 256MB" in formatted
    assert "- Chuan giao tiep: SATA3" in formatted
    assert "- Nhu cau su dung: Chuyen cho Camera" in formatted
    assert "- Tinh nang khac: Su dung cong nghe AllFrame" in formatted
    assert "- Bao hanh: 1 doi 1 trong 12 thang tai noi lap dat" in formatted


def test_format_technical_spec_text_for_display_strips_trailing_procurement_unit_from_header_lines() -> None:
    technical_spec = "1 Cap mang CAT5 Thung 9 x2"

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert formatted == "1 Cap mang CAT5"


def test_format_technical_spec_text_for_display_strips_trailing_count_multiplier_after_capacity() -> None:
    technical_spec = "O cung camera 6TB x2"

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert formatted == "O cung camera 6TB"


def test_format_technical_spec_text_for_display_removes_inline_camera_quantity_noise() -> None:
    technical_spec = (
        '1.1 Camera Dome IP Cam bien hinh anh: >= 1/2.7" Progressive Scan CMOS Cai 56\n'
        "Do phan giai toi da >= 1920 x 1080\n"
    )

    entries = split_technical_spec_entries(technical_spec)
    formatted = format_technical_spec_text_for_display(technical_spec)

    assert len(entries) >= 2
    assert "Cam bien hinh anh:" in entries[0]
    assert any("Do phan giai toi da" in entry for entry in entries)
    assert 'Cam bien: >= 1/2.7" Progressive Scan CMOS' in formatted
    assert "Do phan giai:" in formatted
    assert "1920 x 1080" in formatted
    assert "Cai 56" not in formatted


def test_format_technical_spec_text_for_display_strips_trailing_table_header_noise() -> None:
    technical_spec = (
        "Man hinh giam sat\n"
        "- Kich thuoc: 65-inch\n"
        "- Do phan giai: 4K Monitor (3840 x 2160)\n"
        "- Multiple inputs: HDMI, USB, VGA, Display Port. 146 TT Ten hang hoa/dich vu Yeu cau ky thuat\n"
        "- Bao hanh: 12 thang\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "- Multiple inputs: HDMI, USB, VGA, Display Port" in formatted
    assert "TT Ten hang hoa/dich vu Yeu cau ky thuat" not in formatted


def test_format_technical_spec_text_for_display_strips_trailing_table_header_noise_with_row_prefix() -> None:
    technical_spec = (
        "Man hinh giam sat\n"
        "- Multiple inputs: HDMI, USB, VGA, Display Port. 146 TT Ten hang hoa/dich vu Yeu cau ky thuat\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "- Multiple inputs: HDMI, USB, VGA, Display Port" in formatted
    assert "146 TT" not in formatted


def test_format_technical_spec_text_for_display_removes_monitor_tv_noise_when_product_type_is_monitor() -> None:
    technical_spec = (
        "Man hinh quan Sat\n"
        "- Loai Tivi: Smart Tivi Kich co man hinh: 75 inch\n"
        "- Do phan giai: 4K (Ultra HD)\n"
        "- He dieu hanh: webOS 25\n"
        "- Tiện ích: LG ThinQ, Alexa\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Monitor")

    assert "Loai Tivi" not in formatted
    assert "webOS" not in formatted
    assert "ThinQ" not in formatted
    assert "Kich co man hinh: 75 inch" in formatted
    assert "Do phan giai: 4K (Ultra HD)" in formatted


def test_format_technical_spec_text_for_display_keeps_only_core_monitor_fields_from_mixed_tv_line() -> None:
    technical_spec = (
        "Man hinh hien thi 75inch\n"
        "Kich thuoc man hinh: 75 inch\n"
        "Do phan giai: 3840 x 2160 (UHD)\n"
        "Tan so quet: 60 Hz native\n"
        "Ty le man hinh: 16:9 Ket noi: >= 3 x HDMI in; >= 2 x USB 2.0 Type A; 1 x RJ45 in; wifi\n"
        "Ho tro thiet bi lap lich Bat / tat man hinh, Cong nghe phan chieu hinh anh\n"
        "Nguon dien: AC 100 - 240 V ~, 50 / 60 Hz\n"
        "Loa tich hop 20w\n"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Monitor")

    assert "Kich thuoc man hinh: 75 inch" in formatted
    assert "Do phan giai: 3840 x 2160 (UHD)" in formatted
    assert "Tan so quet: 60 Hz native" in formatted
    assert "Ty le man hinh: 16:9" in formatted
    assert "Ket noi: >= 3 x HDMI in; >= 2 x USB 2.0 Type A; 1 x RJ45 in; wifi" in formatted
    assert "Ho tro thiet bi lap lich" not in formatted
    assert "Cong nghe phan chieu hinh anh" not in formatted
    assert "Nguon dien: AC 100 - 240 V ~, 50 / 60 Hz" in formatted
    assert "Loa tich hop 20w" in formatted


def test_format_technical_spec_text_for_display_merges_monitor_connector_fragments() -> None:
    technical_spec = (
        "Cổng kết nối của màn hình: cổng kết nối - phía sau màn hình: RJ45x1, "
        "USB type A x 2, - HDMI x 1, Audio out. - Cổng kết nối phía trước màn hình: "
        "TOUCH - USB, TYPE-C, HDMI, USB type A"
    )

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Monitor")

    assert "Cổng kết nối phía sau màn hình: RJ45 x 1, USB type A x 2, HDMI x 1, Audio out" in formatted
    assert "Cổng kết nối phía trước màn hình: TOUCH USB, TYPE-C, HDMI, USB type A" in formatted
    assert "\nCổng\n" not in f"\n{formatted}\n"
    assert "\nmàn hình: TOUCH\n" not in f"\n{formatted}\n"


def test_format_technical_spec_text_for_display_uses_network_connector_label_for_rj45_entries() -> None:
    technical_spec = """
    Dau mang RJ45 Cat5
    - Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui
    """

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "Do dai tieu cu" not in formatted
    assert "Độ dài tiêu cự" not in formatted
    assert "Dau mang:" in formatted
    assert "8P/8C" in formatted


def test_format_technical_spec_text_for_display_keeps_recorder_heading_without_hard_disks_false_positive() -> None:
    technical_spec = """
    1 Đầu ghi hình
    - Đầu ghi hình 64 kênh camera IP 3U 16HDD
    - Chuẩn nén hình ảnh H.265+/H.265. Hỗ trợ camera 32MP. Băng thông đầu vào max 1280Mpbs
    """

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Video recorder")

    assert "- Hard Disks:" not in formatted
    assert "Đầu ghi hình 64 kênh camera IP 3U 16HDD" in formatted
    assert "Chuẩn nén:" in formatted


def test_format_technical_spec_text_for_display_maps_raid_support_line() -> None:
    technical_spec = """
    Đầu ghi hình
    - Hỗ trợ tối thiểu các RAID 0/1/5/6/10
    """

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Video recorder")

    assert "- RAID: 0/1/5/6/10" in formatted
    assert "Hỗ trợ tối thiểu các RAID 0/1/5/6/10 0/1/5/6/10" not in formatted


def test_format_technical_spec_text_for_display_maps_abnormal_alarm_line() -> None:
    technical_spec = """
    Đầu ghi hình
    - Cảnh báo bất thường: Camera offline, storage error, disk full, IP conflict, MAC conflict, login lock, abnormal behaviour of fan
    """

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Video recorder")

    assert "- Cảnh báo bất thường: Camera offline; Storage error; Disk full; IP conflict; MAC conflict; Login lock; Fan abnormal" in formatted


def test_format_technical_spec_text_for_display_maps_video_recorder_ip_camera_input_channels() -> None:
    technical_spec = """
    Đầu ghi hình
    - Hỗ trợ đầu vào 64 kênh IP camera
    - Băng thông đầu vào: 384 Mbps
    """

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Video recorder")

    assert "- Đầu vào video IP: 64 kênh" in formatted
    assert "Hỗ trợ đầu vào 64 kênh IP camera" not in formatted


def test_format_technical_spec_text_for_display_infers_video_recorder_ip_camera_input_channels_from_title() -> None:
    technical_spec = """
    Đầu ghi hình 64 kênh camera IP 3U 16HDD
    - Chuẩn nén: H.265+
    """

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Video recorder")

    assert "- Đầu vào video IP: 64 kênh" in formatted


def test_format_technical_spec_text_for_display_does_not_map_general_length_or_mm_lines_to_lens_fov() -> None:
    technical_spec = """
    Day quang 2FO ong long co gia cuong
    - Ban kinh cong dat nho nhat khi lap dat gap 20 lan duong kinh ngoai cua cap va cho phep luc nen lon nhat 2000N/100mm
    - Toan bo tu duoc lam bang thep day 1.0mm - 1,5mm va duoc son tinh dien chong gi
    """

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "Do dai tieu cu" not in formatted
    assert "Độ dài tiêu cự" not in formatted
    assert "Ban kinh cong" in formatted
    assert "1.0mm - 1,5mm" in formatted


def test_format_technical_spec_text_for_display_does_not_map_outdoor_hardware_lines_to_wdr() -> None:
    technical_spec = """
    Hop nhua ODF 8 ngoai troi
    - Hop phoi quang VFV ODF 8FO ngoai troi Nhua ABS
    - Bang sat, thiet ke phu hop lap camera ngoai troi
    """

    formatted = format_technical_spec_text_for_display(technical_spec)

    assert "Chong nguoc sang" not in formatted
    assert "Chống ngược sáng" not in formatted
    assert "Hop phoi quang VFV ODF 8FO ngoai troi Nhua ABS" in formatted
    assert "Bang sat, thiet ke phu hop lap camera ngoai troi" in formatted


def test_format_technical_spec_text_for_display_does_not_map_pc_io_list_to_network_connector() -> None:
    technical_spec = """
    Bo may tinh de ban
    - 2 x PCIe 4.0/3.0 x16; 1 x PCIe x1; 1 x PCI; 2 x PS/2; 1 x D-Sub port; 1 x DVI-D port; 1 x HDMI port; 1 x Display port; 1x LAN (RJ45) ports; 2 x COM (1 x COM port at back panel, 1 x COM connector); 1 x Parallel connector; 1 x Speaker connector; 1x Front panel audio connector
    """

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Computer")

    assert "Dau mang:" not in formatted
    assert "Đầu mạng:" not in formatted
    assert "PCIe 4.0/3.0 x16" in formatted
    assert "HDMI port" in formatted


def test_format_technical_spec_text_for_display_keeps_only_ip_tokens_for_unlabeled_protection_lines() -> None:
    technical_spec = """
    Camera giam sat
    - Kim loai, IP67
    """

    formatted = format_technical_spec_text_for_display(technical_spec, product_type="Camera")

    assert "Kim loai" not in formatted
    assert "Kim loại" not in formatted
    assert "IP67" in formatted
    assert "Tieu chuan bao ve:" in formatted or "Tiêu chuẩn bảo vệ:" in formatted


def test_extract_icecat_next_data_payload_strips_html_shell() -> None:
    html = """
    <!DOCTYPE html><html lang="en"><head>
    <script id="__NEXT_DATA__" type="application/json">
    {"props":{"pageProps":{"data":{"featureGroups":[
        {"features":[{"name":"Audio system","value":"2-way"},{"name":"Fixed focal length","value":"3.6 mm"}]}
    ]}}}}
    </script>
    </head><body><iframe src='https://www.googletagmanager.com/ns.html?id=GTM-TSBDZMFT'></iframe></body></html>
    """

    payload = TbmtRequestHandler._extract_icecat_next_data_payload(html)

    assert "Audio system" in payload
    assert "Fixed focal length" in payload
    assert "googletagmanager" not in payload
    assert "<iframe" not in payload


def test_extract_relevant_datasheet_specs_maps_hikvision_camera_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Do phan giai: Max. Resolution 1920 x 1080
    - Cam bien hinh anh:
    - Do nhay sang:
    - Do dai tieu cu: diagonal FOV: 62°
    - Hong ngoai (IR):
    - Toc do khung hinh: 60Hz: 30fps (640 x 480, 640 x 360, 320 x 240)
    - Chuan nen video:
    - Chong nguoc sang:
    - Chuc nang thu am:
    - Giao thuc:
    - Tieu chuan bao mat:
    - Tinh nang phan tich:
    """
    datasheet_text = """
    Image Sensor 1/2.8\" Progressive Scan CMOS
    Min. Illumination Color: 0.028 Lux @ (F2.0, AGC ON)
    WDR Digital WDR
    FOV
    6 mm: Horizontal FOV: 54°, vertical FOV: 31°, diagonal FOV: 62°
    IR Range Up to 30 m
    Max. Resolution 1920 x 1080
    Main Stream 50Hz: 25fps (1920 x 1080, 1280 x 960, 1280 x 720)
    60Hz: 30fps (640 x 480, 640 x 360, 320 x 240)
    Video Compression
    Main stream: H.265/H.264
    H.264+ Main stream supports
    H.265+ Main stream supports
    Protocols TCP/IP, ICMP, HTTP, HTTPS, FTP, DHCP, DNS, DDNS, RTP, RTSP
    API ONVIF (PROFILE S), ISAPI, SDK
    Security Password protection, complicated password, HTTPS encryption
    Smart Event Line crossing detection, 1 line configurable
    Basic Event Motion detection, video tampering alarm, exception (IP address conflict, illegal login)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Do phan giai: Max. Resolution 1920 x 1080" in extracted
    assert '- Cam bien hinh anh: 1/2.8" Progressive Scan CMOS' in extracted
    assert "- Do nhay sang: Color: 0.028 Lux @ (F2.0, AGC ON)" in extracted
    assert "- Do dai tieu cu: diagonal FOV: 62" in extracted
    assert "- Hong ngoai (IR): Up to 30 m" in extracted
    assert "- Toc do khung hinh: Main Stream 50Hz: 25fps (1920 x 1080, 1280 x 960, 1280 x 720); 60Hz: 30fps (640 x 480, 640 x 360, 320 x 240)" in extracted
    assert "- Chuan nen video: Main stream: H.265/H.264" in extracted
    assert "- Chong nguoc sang: Digital WDR" in extracted
    assert "- Chuc nang thu am:" not in extracted
    assert "- Giao thuc: TCP/IP, ICMP, HTTP, HTTPS, FTP, DHCP, DNS, DDNS, RTP, RTSP; ONVIF (PROFILE S), ISAPI, SDK" in extracted
    assert "- Tieu chuan bao mat: Password protection, complicated password, HTTPS encryption" in extracted
    assert "- Tinh nang phan tich: Line crossing detection, 1 line configurable; Motion detection, video tampering alarm, exception (IP address conflict, illegal login)" in extracted


def test_extract_relevant_datasheet_specs_maps_hikvision_colorvu_camera_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Do phan giai: Max. Resolution 1920 x 1080
    - Cam bien hinh anh:
    - Do nhay sang: B/W: 0 Lux with IR
    - Do dai tieu cu: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    - Hong ngoai (IR): 0 Lux with IR
    - Toc do khung hinh:
    - Chuan nen video:
    - Chong nguoc sang:
    - Chuc nang thu am:
    - Giao thuc:
    - Tieu chuan bao mat:
    - Tinh nang phan tich:
    """
    datasheet_text = """
    Image Sensor 1/2.9" Progressive Scan CMOS
    Max. Resolution 1920 x 1080
    Min. Illumination Color: 0.005 Lux @ (F1.6, AGC ON), B/W: 0 Lux with IR
    Focal Length & FOV 2.8 mm, horizontal FOV 103, vertical FOV 56, diagonal FOV 121
    4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    Supplement Light Type IR, White Light
    Supplement Light Range Up to 30 m
    IR Wavelength 850 nm
    Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720)
    60 Hz: 30 fps (1920 x 1080, 1280 x 720)
    Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)
    60 Hz: 30 fps (640 x 480, 640 x 360)
    Video Compression Main stream: H.265+/H.265/H.264+/H.264,
    Sub-stream: H.265/H.264/MJPEG
    Region of Interest (ROI) 1 fixed region for main stream
    Built-in microphone for real-time audio security
    Protocols TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP
    Security Password protection, complicated password, watermark
    Wide Dynamic Range (WDR) Digital WDR
    Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception
    API Open Network Video Interface (Profile S), ISAPI, SDK
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Do phan giai: Max. Resolution 1920 x 1080" in extracted
    assert '- Cam bien hinh anh: 1/2.9" Progressive Scan CMOS' in extracted
    assert "- Do nhay sang: Color: 0.005 Lux @ (F1.6, AGC ON); 0 Lux with IR" in extracted
    assert "- Do dai tieu cu: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99" in extracted
    assert "- Hong ngoai (IR): 0 Lux with IR" in extracted
    assert "- Toc do khung hinh: Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720); 60 Hz: 30 fps (1920 x 1080, 1280 x 720); Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)" in extracted
    assert "- Chuan nen video: Video Compression: Main stream: H.265+/H.265/H.264+/H.264,; Sub-stream: H.265/H.264/MJPEG" in extracted
    assert "- Chong nguoc sang: Wide Dynamic Range (WDR) Digital WDR" in extracted
    assert "- Chuc nang thu am: Built-in microphone for real-time audio security" in extracted
    assert "- Giao thuc: TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP; Open Network Video Interface (Profile S), ISAPI, SDK" in extracted
    assert "- Tieu chuan bao mat: Password protection, complicated password, watermark" in extracted
    assert "- Tinh nang phan tich: Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception" in extracted
    assert "Region of Interest" not in extracted
    assert "compression technology" not in extracted


def test_extract_relevant_datasheet_specs_maps_loai_ong_kinh_to_lens_fov_chunks() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Loai ong kinh:
    - Do dai tieu cu: >= 2.8 mm, diagonal FOV >= 120
    """
    datasheet_text = """
    Lens Type: Fixed focal lens
    Focal Length & FOV: 2.8 mm, horizontal FOV 103, vertical FOV 56, diagonal FOV 121
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Loai ong kinh:" in extracted
    assert "Fixed focal lens" in extracted
    assert "diagonal FOV 121" in extracted


def test_extract_relevant_datasheet_specs_handles_vietnamese_labels_and_wrapped_hikvision_camera_pdf() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = (
        "- \u0110\u1ed9 ph\u00e2n gi\u1ea3i: Max. Resolution 1920 x 1080\n"
        "- C\u1ea3m bi\u1ebfn h\u00ecnh \u1ea3nh:\n"
        "- \u0110\u1ed9 nh\u1ea1y s\u00e1ng: B/W: 0 Lux with IR\n"
        "- \u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99\n"
        "- H\u1ed3ng ngo\u1ea1i (IR): 0 Lux with IR\n"
        "- T\u1ed1c \u0111\u1ed9 khung h\u00ecnh:\n"
        "- Chu\u1ea9n n\u00e9n video: Video Compression Main stream: H.265+/H.265/H.264+/H.264,; Sub-stream: H.265/H.264/MJPEG\n"
        "- Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng:\n"
        "- Ch\u1ee9c n\u0103ng thu \u00e2m:\n"
        "- Giao th\u1ee9c:\n"
        "- Ti\u00eau chu\u1ea9n b\u1ea3o m\u1eadt:\n"
        "- T\u00ednh n\u0103ng ph\u00e2n t\u00edch:\n"
    )
    datasheet_text = """
    Image Sensor 1/2.9" Progressive Scan CMOS
    Max. Resolution 1920 x 1080
    Min. Illumination Color: 0.005 Lux @ (F1.6, AGC ON), B/W: 0 Lux with IR
    Focal Length & FOV 2.8 mm, horizontal FOV 103, vertical FOV 56, diagonal FOV 121
    4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720)
    60 Hz: 30 fps (1920 x 1080, 1280 x 720)
    Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)
    Video Compression Main stream: H.265+/H.265/H.264+/H.264,
    Sub-stream: H.265/H.264/MJPEG
    Wide Dynamic Range (WDR) Digital WDR
    \uf06e Built-in microphone for real-time audio security
    Security
    Password protection, complicated password, watermark, basic and digest
    authentication for HTTP, WSSE and digest authentication for Open Network Video
    Interface, security audit log, host authentication (MAC address)
    API Open Network Video Interface (Profile S, Profile T, Profile G (only -F model supports)),
    ISAPI, SDK
    Protocols TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP, NTP, IGMP, IPv4, IPv6, UDP, QoS,
    FTP, SMTP
    Basic Event Motion detection (support alarm triggering by specified target types (human and
    vehicle)), video tampering alarm, exception
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- \u0110\u1ed9 ph\u00e2n gi\u1ea3i: Max. Resolution 1920 x 1080" in extracted
    assert '- C\u1ea3m bi\u1ebfn h\u00ecnh \u1ea3nh: 1/2.9" Progressive Scan CMOS' in extracted
    assert "- \u0110\u1ed9 nh\u1ea1y s\u00e1ng: Color: 0.005 Lux @ (F1.6, AGC ON); 0 Lux with IR" in extracted
    assert "- \u0110\u1ed9 d\u00e0i ti\u00eau c\u1ef1: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99" in extracted
    assert "- H\u1ed3ng ngo\u1ea1i (IR): 0 Lux with IR" in extracted
    assert "- T\u1ed1c \u0111\u1ed9 khung h\u00ecnh: Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720); 60 Hz: 30 fps (1920 x 1080, 1280 x 720); Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)" in extracted
    assert "- Chu\u1ea9n n\u00e9n video: Video Compression: Main stream: H.265+/H.265/H.264+/H.264,; Sub-stream: H.265/H.264/MJPEG" in extracted
    assert "- Ch\u1ed1ng ng\u01b0\u1ee3c s\u00e1ng: Wide Dynamic Range (WDR) Digital WDR" in extracted
    assert "- Ch\u1ee9c n\u0103ng thu \u00e2m: Built-in microphone for real-time audio security" in extracted
    assert "FTP, SMTP" in extracted
    assert "ISAPI, SDK" in extracted
    assert "Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception" in extracted
    assert "\uf06e" not in extracted


def test_extract_relevant_datasheet_specs_reads_switch_fields_from_icecat_html_json() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Giao dien cong ket noi:
    - Tieu chuan PoE:
    - Power:
    - Kha nang chuyen mach (Switching):
    - Kha nang chuyen tiep (Forwarding):
    - Bang dia chi MAC:
    - Ho tro cac tinh nang co ban:
    """
    datasheet_text = """
    "name":"Basic switching RJ-45 Ethernet ports quantity","groupId":"12","type":"numerical","required":true,"rawValue":"48","description":"","value":"48"}
    {"name":"Basic switching RJ-45 Ethernet ports type","groupId":"12","type":"dropdown","required":true,"rawValue":"Gigabit Ethernet (10/100/1000)","description":"","value":"Gigabit Ethernet (10/100/1000)"}
    {"name":"SFP+ module slots quantity","groupId":"12","type":"numerical","required":false,"rawValue":"6","description":"","value":"6"}
    {"name":"Networking standards","groupId":"35","type":"multi_dropdown","required":true,"rawValue":"IEEE 802.11d,IEEE 802.1Q,IEEE 802.1p,IEEE 802.1w,IEEE 802.3,IEEE 802.3ab,IEEE 802.3ad,IEEE 802.3ae,IEEE 802.3af,IEEE 802.3at,IEEE 802.3az,IEEE 802.3u,IEEE 802.3x","description":"","value":"IEEE 802.11d, IEEE 802.1Q, IEEE 802.1p, IEEE 802.1w, IEEE 802.3, IEEE 802.3ab, IEEE 802.3ad, IEEE 802.3ae, IEEE 802.3af, IEEE 802.3at, IEEE 802.3az, IEEE 802.3u, IEEE 802.3x"}
    {"name":"Power over Ethernet (PoE)","groupId":"174","type":"y_n","required":true,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Total Power over Ethernet (PoE) budget","groupId":"174","type":"numerical","required":false,"rawValue":"450","description":"","value":"450 W"}
    {"name":"Power over Ethernet (PoE) power per port","groupId":"174","type":"numerical","required":false,"rawValue":"30","description":"","value":"30 W"}
    {"name":"Switching capacity","groupId":"62","type":"numerical","required":true,"rawValue":"216","description":"","value":"216 Gbit/s"}
    {"name":"Forwarding rate","groupId":"62","type":"numerical","required":false,"rawValue":"160.704","description":"","value":"160.704 Mpps"}
    {"name":"MAC address table","groupId":"62","type":"numerical","required":true,"rawValue":"32000","description":"","value":"32000 entries"}
    {"name":"Port mirroring","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"IGMP snooping","groupId":"75","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Management protocols","groupId":"34","type":"text","required":false,"rawValue":"SNMP","description":"","value":"SNMP"}
    {"name":"VLAN support","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Giao dien cong ket noi: 48; Gigabit Ethernet (10/100/1000); 6" in extracted
    assert "- Tieu chuan PoE: IEEE 802.3af; IEEE 802.3at" in extracted
    assert "- Power: 450 W; 30 W" in extracted
    assert "- Kha nang chuyen mach (Switching): 216 Gbit/s" in extracted
    assert "- Kha nang chuyen tiep (Forwarding): 160.704 Mpps" in extracted
    assert "- Bang dia chi MAC: 32000 entries" in extracted
    assert "- Ho tro cac tinh nang co ban: Port mirroring; IGMP snooping; SNMP; VLAN support" in extracted
    assert "Networking standards:" not in extracted
    assert "Power over Ethernet (PoE): Yes" not in extracted


def test_summarize_datasheet_content_skips_metadata_and_keeps_summary_lines() -> None:
    datasheet_text = """
    ma_tbmt: XNK-HS6-SPEC-HINTS
    device_index: 5005
    product_type: Server
    Summary: Rack server; ECC RAM; RAID support
    HS6 evidence: 847150 (Processing units for automatic data processing machines)
    Source: https://xnk.local/spec/hs6/847150/server
    """

    summary = summarize_datasheet_content(datasheet_text)

    assert "Summary: Rack server" in summary
    assert "HS6 evidence:" in summary
    assert "ma_tbmt:" not in summary


def test_extract_relevant_datasheet_specs_cleans_flattened_monitor_content() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Man hinh giam sat
    - Kich thuoc: 65-inch
    - Do phan giai: 4K Monitor (3840 x 2160)
    - Multiple inputs: HDMI, USB, VGA, Display Port
    """
    datasheet_text = """
    ma_tbmt: 27/01/2026 device_index: 2 device_label: Monitor product_type: Monitor supplier: LG product_name: 47LS33A/35A/53A/55A
    datasheet_url: https://www.lg.com/gr/download/resources/CT32004442/CT32004442_409.pdf
    datasheet_highlight: SuperSign embedded player with RJ45 interface allows easy content transfer and
    datasheet_highlight: No RJ45 interface.
    datasheet_spec: RJ45 port and Ethernet cable
    datasheet_spec: Native Resolution
    datasheet_spec: HDMI / USB / VGA / DisplayPort
    datasheet_spec: 55 inch : 330nit / 65 inch : 350nit
    datasheet_spec: 3840 x 2160 UHD
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "HDMI / USB / VGA / DisplayPort" in extracted
    assert "65 inch : 350nit" in extracted
    assert "3840 x 2160 UHD" in extracted
    assert "RJ45 port and Ethernet cable" not in extracted
    assert "No RJ45 interface" not in extracted
    assert "datasheet_spec:" not in extracted


def test_extract_relevant_datasheet_specs_reads_monitor_fields_from_icecat_next_data_html() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - Kich thuoc:
    - Do phan giai:
    - Multiple inputs:
    """
    datasheet_text = '''
    <!DOCTYPE html><html lang="en"><head><script id="__NEXT_DATA__" type="application/json">
    {"props":{"pageProps":{"data":{"featureGroups":[
        {"id":"5","name":"Display","features":[
            {"id":"944","name":"Display diagonal","value":"61 cm (24\\")"},
            {"id":"1585","name":"Display resolution","value":"1920 x 1080 pixels"},
            {"id":"11424","name":"HD type","value":"Full HD"}
        ]},
        {"id":"12","name":"Ports & interfaces","features":[
            {"id":"3566","name":"HDMI ports quantity","value":"1"},
            {"id":"6611","name":"DisplayPorts quantity","value":"1"},
            {"id":"2323","name":"VGA (D-Sub) ports quantity","value":"1"},
            {"id":"2319","name":"DVI port","value":"Yes"}
        ]}
    ]}}}}</script></head><body class="ltr bg-icecat"></body></html>
    '''

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert '- Kich thuoc: 61 cm (24")' in extracted
    assert "- Do phan giai: Full HD; 1920 x 1080 pixels" in extracted
    assert "- Multiple inputs: HDMI 1; DisplayPort 1; VGA 1; DVI" in extracted
    assert "<!DOCTYPE html>" not in extracted
    assert "<html" not in extracted.lower()


def test_summarize_datasheet_content_handles_flattened_labeled_chunks() -> None:
    datasheet_text = """
    ma_tbmt: ICECAT-CATALOG device_index: 1 product_type: Monitor supplier: Samsung
    product_name: LS57CG950NLXZX datasheet_url: https://example.com/spec.pdf
    brand: Samsung
    category: Monitor
    datasheet_spec: 57 inch dual UHD panel
    datasheet_highlight: HDMI 2.1 and DisplayPort 1.4
    """

    summary = summarize_datasheet_content(datasheet_text)

    assert "Brand: Samsung" in summary
    assert "Category: Monitor" in summary
    assert "57 inch dual UHD panel" in summary
    assert "ma_tbmt:" not in summary


def test_parse_device_spec_rows_excludes_service_and_software_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    1 Camera dome
    Do phan giai 4MP
    2 Khac phuc he thong
    Bao dam ket noi van hanh
    3 Cau hinh, tich hop
    Ket noi voi he thong hien huu
    4 Phan mem VMS - Chuc nang
    Quan ly tap trung
    5 Switch Access PoE
    24 cong PoE
    """

    rows = handler._parse_device_spec_rows(
        technical_spec_text=technical_spec,
        fallback_label="Camera",
    )

    assert [row["index"] for row in rows] == [1, 5]
    assert [row["device_name"] for row in rows] == ["Camera dome", "Switch Access PoE"]


def test_parse_device_spec_rows_splits_plus_prefixed_device_sections() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    b. Yeu cau ky thuat
    + Camera Bullet (camere ong)
    Do phan giai toi thieu 2MP
    + Camera Dome (camera ban cau)
    Chuan bao ve IP67 + IK08
    """

    rows = handler._parse_device_spec_rows(
        technical_spec_text=technical_spec,
        fallback_label="Camera",
    )

    assert [row["index"] for row in rows] == [1, 2]
    assert [row["device_name"] for row in rows] == [
        "Camera Bullet (camere ong)",
        "Camera Dome (camera ban cau)",
    ]


def test_parse_device_spec_rows_merges_wrapped_device_labels() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    10 Thiet bi Radar
    - Tan so lam viec: 60 den 64 GHz.
    11 Cham cong khuon
    mat
    - Man hinh cam ung: LCD 7 inch.
    12 Tu Ky thuat trung
    tam Tu rack 19 inches 42UD800
    146
    """

    rows = handler._parse_device_spec_rows(
        technical_spec_text=technical_spec,
        fallback_label="Hardware equipment",
    )

    assert [row["device_name"] for row in rows] == [
        "Thiet bi Radar",
        "Cham cong khuon mat",
        "Tu Ky thuat trung tam Tu rack 19 inches 42UD800",
    ]
    assert rows[1]["technical_spec_text"].startswith("11 Cham cong khuon mat\n- Man hinh cam ung: LCD 7 inch.")
    assert rows[2]["technical_spec_text"] == "12 Tu Ky thuat trung tam Tu rack 19 inches 42UD800"


def test_parse_device_spec_rows_does_not_split_fiber_bullet_into_camera_item() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    7 | Day thue bao quang ong long 2FO | - Duong kinh trung binh cua day thue bao (mm): 4,0 ± 0,2
    - Ban kinh uon cong nho nhat (mm): Khi lap dat: 10D; Sau khi lap dat: 20D
    - Cau truc cua day thue bao:
    * Ong long:
    + Vat lieu: PBT
    + Thanh phan gia cuong: Aramid Yarn
    8 | Camera nhan dang bien so phuong tien |
    - Cong nghe xu ly hinh anh: Tich hop tren thiet bi
    - Hinh anh: Do phan giai 5MP; Toc do khung hinh: 30 fps
    """

    rows = handler._parse_device_spec_rows(
        technical_spec_text=technical_spec,
        fallback_label="Hardware equipment",
    )

    assert [row["index"] for row in rows] == [7, 8]
    assert [row["device_name"] for row in rows] == [
        "Day thue bao quang ong long 2FO",
        "Camera nhan dang bien so phuong tien",
    ]
    assert "Thanh phan gia cuong: Aramid Yarn" in rows[0]["technical_spec_text"]
    assert rows[1]["technical_spec_text"].startswith(
        "8 | Camera nhan dang bien so phuong tien |\n- Cong nghe xu ly hinh anh: Tich hop tren thiet bi"
    )


def test_build_device_rows_falls_back_to_datasheet_summary_without_matching_chunks() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera dome
        Do phan giai 4MP
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Camera dome",
                "urls": ["https://example.com/spec.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/spec.pdf": """
            brand: TP-Link
            category: Camera
            summary: Bullet IP camera
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "Summary: Bullet IP camera" in datasheet_spec_text
    assert datasheet_spec_text != ""


def test_build_device_rows_attaches_datasheet_product_name_and_supplier_metadata() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera dome
        Do phan giai 4MP
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Camera dome",
                "urls": ["https://example.com/spec.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/spec.pdf": """
            datasheet_spec: Do phan giai 4MP
            """
        },
        datasheet_metadata_map={
            "https://example.com/spec.pdf": {
                "product_name": "AXIS P3265-LVE Outdoor Dome Camera",
                "supplier": "Axis",
            }
        },
    )

    assert rows[0]["datasheets"][0]["product_name"] == "AXIS P3265-LVE Outdoor Dome Camera"
    assert rows[0]["datasheets"][0]["supplier"] == "Axis"


def test_build_datasheet_entry_metadata_attaches_composite_metadata() -> None:
    handler = object.__new__(TbmtRequestHandler)

    metadata = handler._build_datasheet_entry_metadata(
        url="https://example.com/baby-monitor.pdf",
        datasheet_content="summary: video baby monitor",
        datasheet_metadata_map={
            "https://example.com/baby-monitor.pdf": {
                "product_name": "VTech DM1211 video baby monitor",
                "supplier": "VTech",
                "product_subtype": "baby_monitor",
                "capabilities": ["video_monitoring", "two_way_audio"],
                "secondary_product_types": ["Camera"],
            }
        },
    )

    assert metadata["product_subtype"] == "baby_monitor"
    assert metadata["capabilities"] == ["video_monitoring", "two_way_audio"]
    assert metadata["secondary_product_types"] == ["Camera"]


def test_build_device_rows_carries_inferred_product_type_for_debug_display() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera dome
        Do phan giai 4MP
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Camera"


def test_build_device_rows_infers_media_converter_type_for_optical_signal_converter() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        5 Thiet bi chuyen doi tin hieu quang Chiec 2
        - Buoc song: 1310nm
        - Loai soi: MMF/SMF
        - Toc do truyen: 1 Gb
        - Khoang cach truyen: 10 km
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Media converter"


def test_build_device_rows_infers_media_converter_type_for_converter_quang_shorthand() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        5 Conver quang
        - 1 cong RJ45 tu dong dam phan 10/100/1000Mbps ho tro Auto-MDI/MDIX
        - Ap dung cong nghe WDM, truyen va nhan du lieu tren mot soi quang duy nhat
        - Mo rong khoang cach cap quang len den 20 km
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Media converter"


def test_build_device_rows_infers_camera_accessory_type_for_mount_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        7 Thanh gia bat camera - Bang sat, thiet ke phu hop lap camera ngoai troi
        - Bao hanh: 12 thang
        """,
        fallback_label="Camera",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Camera accessory"


def test_build_device_rows_filters_incompatible_camera_datasheets_for_accessory_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        6 Hop de Camera Chiec 59
        - Hop noi day tu chong chay (co lo cho san)
        - Kich thuoc: 110x110x80 mm
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 6,
                "device_name": "Hop de Camera Chiec 59",
                "urls": ["https://example.com/camera.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/camera.pdf": """
            datasheet_spec: Optical sensor size: 25.4 / 2.8 mm (1 / 2.8")
            datasheet_spec: 2688 x 1520 pixels
            """
        },
        datasheet_metadata_map={
            "https://example.com/camera.pdf": {
                "product_name": "TP-Link VIGI C445 Turret IP security camera Indoor & outdoor 2688 x 1520 pixels Ceiling/wall",
                "supplier": "TP-Link",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Camera accessory"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_incompatible_camera_datasheets_for_mount_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        7 Thanh gia bat camera - Bang sat, thiet ke phu hop lap camera ngoai troi
        - Bao hanh: 12 thang
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 7,
                "device_name": "Thanh gia bat camera - Bang sat, thiet ke phu hop lap camera ngoai troi",
                "urls": ["https://example.com/camera.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/camera.pdf": """
            datasheet_spec: Type: IP security camera
            datasheet_spec: Placement supported: Outdoor
            """
        },
        datasheet_metadata_map={
            "https://example.com/camera.pdf": {
                "product_name": "Imou Bullet 3 IP security camera Outdoor 2304 x 1296 pixels Ceiling/wall",
                "supplier": "Imou",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Camera accessory"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_incompatible_video_converter_datasheets_for_optical_converter_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        5 Thiet bi chuyen doi tin hieu quang Chiec 2
        - Buoc song: 1310nm
        - Loai soi: MMF/SMF
        - Toc do truyen: 1 Gb
        - Khoang cach truyen: 10 km
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {
                "index": 5,
                "device_name": "Thiet bi chuyen doi tin hieu quang Chiec 2",
                "urls": [
                    "https://example.com/fiber-cable.pdf",
                    "https://example.com/usb-c-cable.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/fiber-cable.pdf": """
            datasheet_spec: Cladding diameter: 125 µm
            """,
            "https://example.com/usb-c-cable.pdf": """
            datasheet_spec: USB version: USB 3.2 Gen 2
            datasheet_spec: Connector 1: USB C
            """,
        },
        datasheet_metadata_map={
            "https://example.com/fiber-cable.pdf": {
                "product_name": "Event IM1421 InfiniBand/fibre optic cable 2 m SC FTTH White",
                "supplier": "Event",
            },
            "https://example.com/usb-c-cable.pdf": {
                "product_name": "StarTech.com 3m Active USB-C Cable USB 3.2 Gen 2 USB C to C cable",
                "supplier": "StarTech.com",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Media converter"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_incompatible_fiber_cable_datasheets_for_converter_quang_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        5 Conver quang
        - 1 cong RJ45 tu dong dam phan 10/100/1000Mbps ho tro Auto-MDI/MDIX
        - Ap dung cong nghe WDM, truyen va nhan du lieu tren mot soi quang duy nhat
        - Mo rong khoang cach cap quang len den 20 km
        - Bao hanh: 12 thang
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {
                "index": 5,
                "device_name": "Conver quang",
                "urls": [
                    "https://example.com/fiber-2m.pdf",
                    "https://example.com/fiber-10m.pdf",
                    "https://example.com/fiber-5m.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/fiber-2m.pdf": "datasheet_spec: Cable length: 2 m\ndatasheet_spec: Fibre optic type: OM3",
            "https://example.com/fiber-10m.pdf": "datasheet_spec: Cable length: 10 m\ndatasheet_spec: Fibre optic type: OM3",
            "https://example.com/fiber-5m.pdf": "datasheet_spec: Cable length: 5 m\ndatasheet_spec: Fibre optic type: OM3",
        },
        datasheet_metadata_map={
            "https://example.com/fiber-2m.pdf": {
                "product_name": "Origin Storage SC-SC OM3 Fibre Optic Cable Multimode Duplex - Aqua 2m",
                "supplier": "Origin Storage",
            },
            "https://example.com/fiber-10m.pdf": {
                "product_name": "Origin Storage SC-ST OM3 Fibre Optic Cable Multimode Duplex - Aqua 10m",
                "supplier": "Origin Storage",
            },
            "https://example.com/fiber-5m.pdf": {
                "product_name": "Origin Storage SC-SC OM3 Fibre Optic Cable Multimode Duplex - Aqua 5m",
                "supplier": "Origin Storage",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Media converter"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_transceiver_module_datasheets_for_media_converter_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        5 Thiet bi chuyen doi tin hieu quang Chiec 2
        - Buoc song: 1310nm
        - Loai soi: MMF/SMF
        - Kich thuoc loi: 62,5 um
        - Bang thong: 500 MHz
        - Toc do truyen: 1 Gb
        - Khoang cach truyen: 10 km
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {
                "index": 5,
                "device_name": "Thiet bi chuyen doi tin hieu quang",
                "urls": [
                    "https://coc.icecat.biz/en/0b242b87-3b70-43bc-8dab-ccf71beec0b1",
                ],
            }
        ],
        datasheet_content_map={
            "https://coc.icecat.biz/en/0b242b87-3b70-43bc-8dab-ccf71beec0b1": """
            datasheet_spec: Compatible: In System tested in over 90 OEM switches, routers and servers.
            datasheet_spec: SFP transceiver type: Copper
            datasheet_spec: Data transfer rate: 1250 Mbit/s
            """,
        },
        datasheet_metadata_map={
            "https://coc.icecat.biz/en/0b242b87-3b70-43bc-8dab-ccf71beec0b1": {
                "product_name": "Legrand SFP-GE-T-ASR-N-A network transceiver module Copper 1250 Mbit/s",
                "supplier": "Legrand",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Media converter"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_mismatched_storage_guide_and_drive_case_for_hdd_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        3 O cung luu tru du lieu
        - Dung luong o cung: 10TB
        - Kich thuoc: 3.5Inch
        - Toc do quay: 7200rpm
        - Bo nho Cache: 256MB
        - Chuan giao tiep: SATA3
        - Nhu cau su dung: Chuyen cho Camera
        - Tinh nang khac: Su dung cong nghe AllFrame ho tro len den 32 camera HD/kenh, hoat dong 24/7
        """,
        fallback_label="Storage device",
        datasheet_groups=[
            {
                "index": 3,
                "device_name": "O cung luu tru du lieu",
                "urls": [
                    "https://example.com/exos-guide.pdf",
                    "https://example.com/deskstar.pdf",
                    "https://example.com/drive-case.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/exos-guide.pdf": """
            product_name: Best-Fit Applications
            model_hint: ST18000NM000J
            datasheet_spec: Best-Fit Applications
            datasheet_spec: 18 TB
            datasheet_spec: 7200 RPM
            datasheet_spec: SATA 6Gb/s
            """,
            "https://example.com/deskstar.pdf": """
            product_name: Deskstar
            datasheet_spec: Capacity 4TB, 6TB, 8TB and 10TB
            datasheet_spec: 3.5-Inch High-Performance Hard Drive
            datasheet_spec: Rotational Speed 7200 RPM
            datasheet_spec: 256MB cache buffer (10TB)
            datasheet_spec: 6Gb/s SATA interface
            """,
            "https://example.com/drive-case.pdf": """
            product_name: Case for Hard Drive
            datasheet_spec: Simply insert a SATA 3.5 inch hard disk
            datasheet_spec: 5400 RPM
            """,
        },
        datasheet_metadata_map={
            "https://example.com/exos-guide.pdf": {
                "product_name": "Best-Fit Applications",
                "supplier": "Seagate",
            },
            "https://example.com/deskstar.pdf": {
                "product_name": "Deskstar",
                "supplier": "Western Digital",
            },
            "https://example.com/drive-case.pdf": {
                "product_name": "Case for Hard Drive",
                "supplier": "Seagate",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Storage device"
    assert [entry["product_name"] for entry in rows[0]["datasheets"]] == ["Deskstar"]


def test_build_datasheet_entry_metadata_uses_model_hint_when_title_is_generic() -> None:
    handler = object.__new__(TbmtRequestHandler)

    metadata = handler._build_datasheet_entry_metadata(
        url="https://example.com/skyhawk.pdf",
        datasheet_content="""
        product_name: Best-Fit Applications
        model_hint: ST10000VX0008
        """,
        datasheet_metadata_map={
            "https://example.com/skyhawk.pdf": {
                "product_name": "Best-Fit Applications",
                "supplier": "Seagate",
            }
        },
    )

    assert metadata["product_name"] == "Seagate ST10000VX0008"
    assert metadata["supplier"] == "Seagate"


def test_build_datasheet_entry_metadata_blanks_fragment_like_titles_without_model_hint() -> None:
    handler = object.__new__(TbmtRequestHandler)

    metadata = handler._build_datasheet_entry_metadata(
        url="https://example.com/fragment.pdf",
        datasheet_content="""
        product_name: Gen1 ports (2 ports at mid-board, 2 at back panel)
        """,
        datasheet_metadata_map={
            "https://example.com/fragment.pdf": {
                "product_name": "kg Gia treo",
                "supplier": "ACME",
            }
        },
    )

    assert metadata["product_name"] == ""
    assert metadata["supplier"] == "ACME"


def test_build_device_rows_infers_transceiver_module_type_for_sfp_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        19 Module quang Module quang SFP 1GB
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Transceiver module"


def test_build_device_rows_filters_fiber_jumper_datasheets_for_sfp_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        19 Module quang Module quang SFP 1GB
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {
                "index": 19,
                "device_name": "Module quang Module quang SFP 1GB",
                "urls": [
                    "https://example.com/fiber-jumper-3m.pdf",
                    "https://example.com/fiber-jumper-2m.pdf",
                    "https://example.com/fiber-jumper-5m.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/fiber-jumper-3m.pdf": "datasheet_spec: Insertion Loss: ≤0.3dB",
            "https://example.com/fiber-jumper-2m.pdf": "datasheet_spec: Insertion Loss: ≤0.3dB",
            "https://example.com/fiber-jumper-5m.pdf": "datasheet_spec: Insertion Loss: ≤0.3dB",
        },
        datasheet_metadata_map={
            "https://example.com/fiber-jumper-3m.pdf": {
                "product_name": "StarTech.com 3m LC to LC (UPC) OS2 Single Mode Simplex Fiber Optic Cable LSZH Fiber Jumper Cord",
                "supplier": "StarTech.com",
            },
            "https://example.com/fiber-jumper-2m.pdf": {
                "product_name": "StarTech.com 2m LC to LC (UPC) OS2 Single Mode Simplex Fiber Optic Cable LSZH Fiber Jumper Cord",
                "supplier": "StarTech.com",
            },
            "https://example.com/fiber-jumper-5m.pdf": {
                "product_name": "StarTech.com 5m LC to LC (UPC) OS2 Single Mode Simplex Fiber Optic Cable LSZH Fiber Jumper Cord",
                "supplier": "StarTech.com",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Transceiver module"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_incompatible_network_cabinet_datasheets_for_rack_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        6 Tu rack 10U Chiec 2
        - Kich thuoc: H500xW540xD500 (mm)
        - Vat lieu: Thep tam day 1.8mm, duoc xu ly be mat va son tinh dien
        - Tan nhiet: 01 Quat thong gio
        - O dien: 03 O cam dien da nang
        """,
        fallback_label="Network cabinet",
        datasheet_groups=[
            {
                "index": 6,
                "device_name": "Tu rack 10U Chiec 2",
                "urls": [
                    "https://example.com/cable-throughput.pdf",
                    "https://example.com/ups.pdf",
                    "https://example.com/rack-4u.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/cable-throughput.pdf": """
            datasheet_spec: Airtight cable throughput Catalogue number(s): A00M1-00000
            """,
            "https://example.com/ups.pdf": """
            datasheet_spec: Keor FLEX 1200 kVA
            datasheet_spec: Three-phase modular UPS system
            """,
            "https://example.com/rack-4u.pdf": """
            datasheet_spec: Rack capacity: 4U
            datasheet_spec: Type: Wall mounted rack
            """,
        },
        datasheet_metadata_map={
            "https://example.com/cable-throughput.pdf": {
                "product_name": "Airtight cable throughput Catalogue number(s)",
                "supplier": "Legrand",
            },
            "https://example.com/ups.pdf": {
                "product_name": "Keor FLEX 1200 kVA Three-phase modular UPS system",
                "supplier": "Legrand",
            },
            "https://example.com/rack-4u.pdf": {
                "product_name": "Rackmount.IT ER-E4-BLK rack cabinet 4U Wall mounted rack Black",
                "supplier": "Rackmount.IT",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Network cabinet"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_catalog_page_datasheets_for_rack_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        6 Tu rack 10U Chiec 2
        - Kich thuoc: 60 x 54 x 50 cm
        - Phu kien bao gom, 04 banh xe
        """,
        fallback_label="Network cabinet",
        datasheet_groups=[
            {
                "index": 6,
                "device_name": "Tu rack 10U Chiec 2",
                "urls": ["https://example.com/catalog-page.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/catalog-page.pdf": """
            datasheet_spec: Thickness of Covers [mm] Up to 1.5mm
            datasheet_spec: Flammability according to UL94 V-0 at 1.5mm
            """,
        },
        datasheet_metadata_map={
            "https://example.com/catalog-page.pdf": {
                "product_name": "1/3",
                "supplier": "Legrand",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Network cabinet"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_infers_fiber_enclosure_type_for_odf_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Tu be phoi quang ngoai troi ODF 96FO Cai 1
        - Dung luong 96FO
        - Ho tro 6 loi cap vao va 1 loi cap vao phu
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Fiber enclosure"


def test_build_device_rows_filters_incompatible_fiber_enclosure_datasheets_for_odf_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Tu be phoi quang ngoai troi ODF 96FO Cai 1
        - Kich thuoc: 1035 x 560 x 310 mm
        - Dung luong 96FO
        - Ho tro 6 loi cap vao va 1 loi cap vao phu
        """,
        fallback_label="Fiber enclosure",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Tu be phoi quang ngoai troi ODF 96FO Cai 1",
                "urls": [
                    "https://example.com/media-converter.pdf",
                    "https://example.com/fiber-cable.pdf",
                    "https://example.com/transceiver.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/media-converter.pdf": """
            datasheet_spec: Fiber mode structure: Single-mode
            datasheet_spec: Fiber ports quantity 1
            """,
            "https://example.com/fiber-cable.pdf": """
            datasheet_spec: InfiniBand/fibre optic cable QSFP28 Twinax
            """,
            "https://example.com/transceiver.pdf": """
            datasheet_spec: SFP transceiver type: Fiber optic
            datasheet_spec: Fiber optic connector LC
            """,
        },
        datasheet_metadata_map={
            "https://example.com/media-converter.pdf": {
                "product_name": "TP-Link FC111PB-20 network media converter 100 Mbit/s Single-mode Black",
                "supplier": "TP-Link",
            },
            "https://example.com/fiber-cable.pdf": {
                "product_name": "TP-Link Omada SM9220-1M InfiniBand/fibre optic cable QSFP28 Twinax Black",
                "supplier": "TP-Link",
            },
            "https://example.com/transceiver.pdf": {
                "product_name": "ATGBICS FTLF8519F2MTL Finisar Compatible Transceiver",
                "supplier": "ATGBICS",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Fiber enclosure"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_infers_conduit_type_for_hdpe_pipe_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        4 Ong nhua gan xoan HDPE chay ngam va len tu ODF 96FO m 45
        - Ong nhua xoan HDPE phi 50/65
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Conduit"


def test_build_device_rows_filters_incompatible_conduit_datasheets_for_hdpe_pipe_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        4 Ong nhua gan xoan HDPE chay ngam va len tu ODF 96FO m 45
        - Ong nhua xoan HDPE phi 50/65
        """,
        fallback_label="Conduit",
        datasheet_groups=[
            {
                "index": 4,
                "device_name": "Ong nhua gan xoan HDPE chay ngam va len tu ODF 96FO m 45",
                "urls": [
                    "https://example.com/fiber-cable.pdf",
                    "https://example.com/display-cable.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/fiber-cable.pdf": """
            datasheet_spec: Fiber mode structure: Single-mode
            """,
            "https://example.com/display-cable.pdf": """
            datasheet_spec: DisplayPort version: 2.1
            """,
        },
        datasheet_metadata_map={
            "https://example.com/fiber-cable.pdf": {
                "product_name": "Microconnect FIB421005S-APC InfiniBand/fibre optic cable 5 m LC SC Yellow",
                "supplier": "Microconnect",
            },
            "https://example.com/display-cable.pdf": {
                "product_name": "CLUB3D Mini DisplayPort to DisplayPort Bi-Directional Cable 1m",
                "supplier": "CLUB3D",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Conduit"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_network_cable_and_router_datasheets_for_fiber_drop_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        Day quang 2FO ong long co gia cuong
        - Chieu dai dat muc toi da: 5.000m
        - So luong soi quang: 2 soi
        - Chat lieu vo bao ve: Nhua HDPE mau den
        - Ban kinh cong dat nho nhat khi lap dat gap 20 lan duong kinh ngoai cua cap
        - Do dai tieu cu: Duong kinh cap giao dong tu 5,5mm den 8,5mm
        - Bao hanh: 12 Thang
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Day quang 2FO ong long co gia cuong",
                "urls": [
                    "https://example.com/lindy-cat6a.pdf",
                    "https://example.com/router.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/lindy-cat6a.pdf": """
            datasheet_spec: Product code: 47592
            datasheet_spec: 1m Cat.6A U/FTP Ultra Slim Network Cable
            """,
            "https://example.com/router.pdf": """
            datasheet_spec: Product family: Omada Pro
            datasheet_spec: AX3000 Gigabit VPN Router
            """,
        },
        datasheet_metadata_map={
            "https://example.com/lindy-cat6a.pdf": {
                "product_name": "Lindy 1m Cat.6A U/FTP Ultra Slim Network Cable, Grey",
                "supplier": "Lindy",
            },
            "https://example.com/router.pdf": {
                "product_name": "TP-Link Omada Pro 4G+ Cat6 AX3000 Gigabit VPN Router",
                "supplier": "TP-Link",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_incompatible_cable_datasheets_for_connector_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        9 Dau mang RJ45 Cat5 Tui 1
        - Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 9,
                "device_name": "Dau mang RJ45 Cat5 Tui 1",
                "urls": [
                    "https://example.com/extender.pdf",
                    "https://example.com/network-cable.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/extender.pdf": """
            datasheet_spec: RJ-45 input ports: 1
            datasheet_spec: RJ-45 output ports: 1
            """,
            "https://example.com/network-cable.pdf": """
            datasheet_spec: AWG wire size: 24
            datasheet_spec: Cable shielding: U/UTP (UTP)
            """,
        },
        datasheet_metadata_map={
            "https://example.com/extender.pdf": {
                "product_name": "Marmitek MegaView 90 HDMI extender ethernet 100-120 m",
                "supplier": "Marmitek",
            },
            "https://example.com/network-cable.pdf": {
                "product_name": "Dahua Technology PFM922I-5EUN-C networking cable Orange 100 m Cat5e U/UTP (UTP)",
                "supplier": "Dahua Technology",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_usb_c_dock_datasheets_for_connector_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        9 Dau mang RJ45 Cat5 Tui 1
        - Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 9,
                "device_name": "Dau mang RJ45 Cat5 Tui 1",
                "urls": ["https://example.com/usb-c-dock.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/usb-c-dock.pdf": """
            datasheet_spec: HDMI ports quantity: 1
            datasheet_spec: VGA (D-Sub) ports quantity: 1
            datasheet_spec: Ethernet LAN (RJ-45) ports 1
            """,
        },
        datasheet_metadata_map={
            "https://example.com/usb-c-dock.pdf": {
                "product_name": "AISENS USB-C Dock 8 in 1, USB-C A 1xHDMI, 1xVGA, 1xRJ45, 2xUSB-A, 2xUSB-C 5G",
                "supplier": "AISENS",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_usb_c_cable_datasheets_for_connector_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        9 Dau mang RJ45 Cat5 Tui 1
        - Dau mang: Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 9,
                "device_name": "Dau mang RJ45 Cat5 Tui 1",
                "urls": ["https://example.com/usb-c-cable.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/usb-c-cable.pdf": """
            datasheet_spec: AWG wire size: 24/30
            """,
        },
        datasheet_metadata_map={
            "https://example.com/usb-c-cable.pdf": {
                "product_name": "StarTech.com 10ft (3m) White USB-C Charging Cable, USB C Cable, USB 2.0 Type-C Laptop Charger Cord, 60W 3A Power Delivery, TPE Jacket, USB-C Data Transfer Cable, M/M",
                "supplier": "StarTech.com",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_powercord_connector_datasheets_for_connector_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        9 Dau mang RJ45 Cat5 Tui 1
        - Dau mang: Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 9,
                "device_name": "Dau mang RJ45 Cat5 Tui 1",
                "urls": ["https://example.com/powercord-connector.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/powercord-connector.pdf": """
            datasheet_spec: Connector 1 gender: Female
            datasheet_spec: Connector 2 gender: Male
            datasheet_spec: Cable length: 2 m
            """,
        },
        datasheet_metadata_map={
            "https://example.com/powercord-connector.pdf": {
                "product_name": "ACT Powercord mains connector CEE7/7 male (angled) - C15 (angled left) IEC60320 black 2 m",
                "supplier": "ACT",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_patch_and_networking_cable_datasheets_for_hat_mang_lan_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        14 | Hat mang LAN | RJ45 cat6 AMP | Cai | 20
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 14,
                "device_name": "Hat mang LAN",
                "urls": [
                    "https://example.com/profinet-patch-cable.pdf",
                    "https://example.com/ugreen-network-cable.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/profinet-patch-cable.pdf": """
            datasheet_spec: AWG wire size: 26
            datasheet_spec: Cable shielding: SF/UTP (S-FTP)
            """,
            "https://example.com/ugreen-network-cable.pdf": """
            datasheet_spec: Cable type: CAT6
            datasheet_spec: Cable shielding: U/UTP (UTP)
            datasheet_spec: Cable Gauge: 26 AWG
            """,
        },
        datasheet_metadata_map={
            "https://example.com/profinet-patch-cable.pdf": {
                "product_name": "ACT Industrial 12.50 meters Profinet cable RJ45 male to RJ45 male Superflex CAT6A SF/UTP TPE cable shielded",
                "supplier": "ACT",
            },
            "https://example.com/ugreen-network-cable.pdf": {
                "product_name": "Ugreen 20166 networking cable Black 20 m Cat6 U/UTP (UTP)",
                "supplier": "Ugreen",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_incompatible_router_and_adapter_datasheets_for_computer_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Bo may tinh de ban
        - CPU: Intel Core i7
        - Memory: 16GB DDR5
        - Hard Disks: 512GB SSD
        - Window: Windows 11 Pro
        - Ports: HDMI, DisplayPort
        """,
        fallback_label="Computer",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Bo may tinh de ban",
                "urls": [
                "https://example.com/router.pdf",
                "https://example.com/adapter.pdf",
                "https://example.com/network-card.pdf",
                "https://example.com/mini-pc.pdf",
            ],
        }
    ],
    datasheet_content_map={
        "https://example.com/router.pdf": "wireless router with 2.5 gigabit ethernet and tri-band wi-fi",
        "https://example.com/adapter.pdf": "displayport to hdmi adapter cable active video converter",
        "https://example.com/network-card.pdf": (
            "1-port 2.5gbe m.2 2280 network card\n"
            "nbase-t nic\n"
            "pcie ethernet interface for sff desktop pcs"
        ),
        "https://example.com/mini-pc.pdf": "mini pc intel core i7 16 gb ddr5 512 gb ssd windows 11 pro hdmi displayport",
    },
    datasheet_metadata_map={
        "https://example.com/router.pdf": {
            "product_name": "TP-Link Archer GXE75 wireless router 2.5 Gigabit Ethernet Tri-band",
            "supplier": "TP-Link",
        },
        "https://example.com/adapter.pdf": {
            "product_name": "StarTech.com 3m DisplayPort to HDMI Adapter Cable Active Video Converter",
            "supplier": "StarTech.com",
        },
        "https://example.com/network-card.pdf": {
            "product_name": (
                "StarTech.com 1-Port 2.5GbE M.2 2280 Network Card, Multi-Gigabit Speeds "
                "(2.5G/1G/100M/10M), NBASE-T (802.3bz) NIC, M.2 B+M Key, PCIe Ethernet Interface, "
                "For SFF/Desktop PCs - TAA"
            ),
            "supplier": "StarTech.com",
        },
        "https://example.com/mini-pc.pdf": {
            "product_name": "Lenovo ThinkCentre M90q Gen 5 Intel Core i7 16 GB DDR5 512 GB SSD Windows 11 Pro Mini PC",
            "supplier": "Lenovo",
        },
    },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Computer"
    assert len(rows[0]["datasheets"]) == 1
    assert rows[0]["datasheets"][0]["product_name"].startswith("Lenovo ThinkCentre M90q Gen 5")


def test_build_device_rows_filters_desktop_datasheets_for_computer_accessory_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Thunderbolt 4 Docking Station
        - Thunderbolt 4
        - 2 x DisplayPort
        - Ethernet LAN
        - USB-C Power Delivery
        """,
        fallback_label="Computer accessory",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Thunderbolt 4 Docking Station",
                "urls": [
                    "https://example.com/dock.pdf",
                    "https://example.com/desktop.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/dock.pdf": "docking station\nthunderbolt 4\n2x displayport\nethernet lan\nusb-c power delivery",
            "https://example.com/desktop.pdf": "desktop computer\nintel core i7\n16 gb ddr5\n512 gb ssd\nwindows 11 pro",
        },
        datasheet_metadata_map={
            "https://example.com/dock.pdf": {
                "product_name": "i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
                "supplier": "i-tec",
            },
            "https://example.com/desktop.pdf": {
                "product_name": "Dell OptiPlex 7010 desktop computer Intel Core i7 16GB DDR5 512GB SSD Windows 11 Pro",
                "supplier": "Dell",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Computer accessory"
    assert len(rows[0]["datasheets"]) == 1
    assert rows[0]["datasheets"][0]["product_name"].startswith("i-tec Thunderbolt 4 Dual DisplayPort Docking Station")


def test_build_device_rows_filters_plain_camera_datasheets_for_measurement_instrument_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        11 Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z
        - Radar do toc do cho camera giao thong
        """,
        fallback_label="Measurement instrument",
        datasheet_groups=[
            {
                "index": 11,
                "device_name": "Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z",
                "urls": [
                    "https://example.com/plain-camera.pdf",
                    "https://example.com/radar-module.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/plain-camera.pdf": "image sensor cmos video compression h.265 bullet ip security camera",
            "https://example.com/radar-module.pdf": "speed radar module for traffic camera vehicle speed detector",
        },
        datasheet_metadata_map={
            "https://example.com/plain-camera.pdf": {
                "product_name": "TP-Link VIGI C345 Bullet IP security camera Outdoor 2688 x 1520 pixels Wall",
                "supplier": "TP-Link",
            },
            "https://example.com/radar-module.pdf": {
                "product_name": "Dahua DAS-LPR393-RAD-IR8Z speed radar module for traffic camera",
                "supplier": "Dahua",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Measurement instrument"
    assert len(rows[0]["datasheets"]) == 1
    assert rows[0]["datasheets"][0]["product_name"] == "Dahua DAS-LPR393-RAD-IR8Z speed radar module for traffic camera"


def test_build_device_rows_filters_storage_backplane_datasheet_for_network_cabinet_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        6 Tu rack 10U Chiec 2
        - Kich thuoc: H500xW540xD500 (mm)
        - Vat lieu: Thep tam day 1.8mm, duoc xu ly be mat va son tinh dien
        - Tan nhiet: 01 Quat thong gio
        - O dien: 03 O cam dien da nang
        """,
        fallback_label="Network cabinet",
        datasheet_groups=[
            {
                "index": 6,
                "device_name": "Tu rack 10U Chiec 2",
                "urls": ["https://example.com/u2-backplane.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/u2-backplane.pdf": """
            datasheet_spec: Kich thuoc: 13.3 cm (5.25")
            datasheet_spec: WELL VENTILATED: Quad U.2 mobile rack with four perforated drive trays/caddies
            """,
        },
        datasheet_metadata_map={
            "https://example.com/u2-backplane.pdf": {
                "product_name": "StarTech.com 4-Bay Backplane for U.2 Drives, Fits in a 5.25inch Bay, Quad-Bay Mobile Rack Enclosure for 2.5inch U.2 (SFF-8639) HDD/SSDs, Includes Mini-SAS HD Cables and Removeable Trays - Backplane with Fans",
                "supplier": "StarTech.com",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Network cabinet"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_non_network_cable_datasheets_for_cat5e_roll_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        8 Day mang cat 5e cuon 305m
        - Loi dan: Gom 8 soi dan duoc lam bang dong nguyen chat voi duong kinh 0.40mm
        - Quy cach: 305m/cuon, mau trang, dong hop
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 8,
                "device_name": "Day mang cat 5e cuon 305m",
                "urls": [
                    "https://example.com/dock.pdf",
                    "https://example.com/usb-c.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/dock.pdf": """
            datasheet_spec: Connectivity technology: Wired
            datasheet_spec: Host interface: Thunderbolt 4
            """,
            "https://example.com/usb-c.pdf": """
            datasheet_spec: USB version: USB 2.0
            datasheet_spec: Connector 1: USB C
            """,
        },
        datasheet_metadata_map={
            "https://example.com/dock.pdf": {
                "product_name": "i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
                "supplier": "i-tec",
            },
            "https://example.com/usb-c.pdf": {
                "product_name": "Nanocable USB-C 2.0 60W 3A Cable USB-C/M-USB-C/M White 2 m",
                "supplier": "Nanocable",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_power_cable_datasheets_for_network_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        Cap mang
        - Cau truc: F/UTP (co lop boc chong nhieu tong)
        - So cap day: 4 doi
        - So luong day dan: 8 loi
        - Tiet dien loi: 23AWG
        - Bang thong: Len toi 500 MHz
        - Chieu dai cuon: 305m
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Cap mang",
                "urls": [
                    "https://example.com/power-1.pdf",
                    "https://example.com/power-2.pdf",
                    "https://example.com/power-3.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/power-1.pdf": """
            datasheet_spec: Power plug type C C7 coupler
            datasheet_spec: Cable length: 0.5 m
            """,
            "https://example.com/power-2.pdf": """
            datasheet_spec: Power plug type C C7 coupler
            datasheet_spec: Cable length: 1 m
            """,
            "https://example.com/power-3.pdf": """
            datasheet_spec: Power plug type E+F C13 coupler
            datasheet_spec: Cable length: 1.8 m
            """,
        },
        datasheet_metadata_map={
            "https://example.com/power-1.pdf": {
                "product_name": "Microconnect PE030705W power cable White 0.5 m Power plug type C C7 coupler",
                "supplier": "Microconnect",
            },
            "https://example.com/power-2.pdf": {
                "product_name": "Microconnect PE030710W power cable White 1 m Power plug type C C7 coupler",
                "supplier": "Microconnect",
            },
            "https://example.com/power-3.pdf": {
                "product_name": "Microconnect MC-SCHUANGC13180B power cable Blue 1.8 m Power plug type E+F C13 coupler",
                "supplier": "Microconnect",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_keeps_network_cable_datasheet_for_cat5e_roll_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        8 Day mang cat 5e cuon 305m
        - Loi dan: Gom 8 soi dan duoc lam bang dong nguyen chat voi duong kinh 0.40mm
        - Quy cach: 305m/cuon, mau trang, dong hop
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 8,
                "device_name": "Day mang cat 5e cuon 305m",
                "urls": ["https://example.com/cat5e.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/cat5e.pdf": """
            datasheet_spec: AWG wire size: 24
            datasheet_spec: Cable shielding: U/UTP (UTP)
            """,
        },
        datasheet_metadata_map={
            "https://example.com/cat5e.pdf": {
                "product_name": "Dahua Technology PFM922I-5EUN-C networking cable Orange 100 m Cat5e U/UTP (UTP)",
                "supplier": "Dahua Technology",
            }
        },
    )

    assert len(rows) == 1
    assert [item["product_name"] for item in rows[0]["datasheets"]] == [
        "Dahua Technology PFM922I-5EUN-C networking cable Orange 100 m Cat5e U/UTP (UTP)"
    ]


def test_build_device_rows_infers_cable_type_for_electrical_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        6 Day dien 2x1.5 - 300/500V
        - Tiet dien: 2 x 1.5 mm2
        - Cap dien ap: 300/500V
        - Vat lieu: Ruot dong, cach dien PVC, vo ngoai PVC
        - Tieu chuan: TCVN 6610-4/IEC 60227-4 va TCVN 6612/IEC 60228
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[],
        datasheet_content_map={},
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"


def test_build_device_rows_filters_camera_datasheets_for_electrical_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        6 Day dien 2x1.5 - 300/500V
        - Tiet dien: 2 x 1.5 mm2
        - Cap dien ap: 300/500V
        - Vat lieu: Ruot dong, cach dien PVC, vo ngoai PVC
        - Tieu chuan: TCVN 6610-4/IEC 60227-4 va TCVN 6612/IEC 60228
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {
                "index": 6,
                "device_name": "Day dien 2x1.5 - 300/500V",
                "urls": [
                    "https://example.com/camera-a.pdf",
                    "https://example.com/camera-b.pdf",
                    "https://example.com/camera-c.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/camera-a.pdf": "datasheet_spec: Power: 9.7 W; 10.7 W",
            "https://example.com/camera-b.pdf": "datasheet_spec: Power: 10.7 W; DC; PoE",
            "https://example.com/camera-c.pdf": "datasheet_spec: Power: 11.5 W; 12.5 W",
        },
        datasheet_metadata_map={
            "https://example.com/camera-a.pdf": {
                "product_name": "TP-Link VIGI C345 Bullet IP security camera Outdoor 2688 x 1520 pixels Wall",
                "supplier": "TP-Link",
            },
            "https://example.com/camera-b.pdf": {
                "product_name": "TP-Link VIGI C355 Bullet IP security camera Outdoor 2880 x 1620 pixels Wall",
                "supplier": "TP-Link",
            },
            "https://example.com/camera-c.pdf": {
                "product_name": "TP-Link VIGI C485 Turret IP security camera Outdoor 3840 x 2160 pixels Ceiling",
                "supplier": "TP-Link",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_dock_and_usb_c_datasheets_for_electrical_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        Day dien
        - Day dien 2x1,5
        - Ruot dan: Gom nhieu soi dong mem duoc xoan lai voi nhau
        - Dien ap dinh danh: 450/750V hoac 300/500V
        - Mat cat dinh danh cua day dan: Tu 0.75 len den 10mm2
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Day dien",
                "urls": [
                    "https://example.com/dock.pdf",
                    "https://example.com/usb-c-1.pdf",
                    "https://example.com/usb-c-2.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/dock.pdf": """
            datasheet_spec: Dien ap dinh danh: 92 W; 28 V
            """,
            "https://example.com/usb-c-1.pdf": """
            datasheet_spec: Dien ap dinh danh: 60 W
            """,
            "https://example.com/usb-c-2.pdf": """
            datasheet_spec: USB version: USB 2.0
            datasheet_spec: Connector 1: USB C
            datasheet_spec: Connector 2: USB A
            """,
        },
        datasheet_metadata_map={
            "https://example.com/dock.pdf": {
                "product_name": "i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
                "supplier": "i-tec",
            },
            "https://example.com/usb-c-1.pdf": {
                "product_name": "Nanocable USB-C 2.0 60W 3A Cable, USB-C/M-USB-C/M, White, 2 m",
                "supplier": "Nanocable",
            },
            "https://example.com/usb-c-2.pdf": {
                "product_name": "Nanocable USB 2.0 3A cable, USB-C/M-A/M type, White, 2 m",
                "supplier": "Nanocable",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_power_cord_datasheets_for_electrical_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        Day dien
        - Day dien 2x1,5
        - Ruot dan: Gom nhieu soi dong mem duoc xoan lai voi nhau
        - Dien ap dinh danh: 450/750V hoac 300/500V
        - Mat cat dinh danh cua day dan: Tu 0.75 len den 10mm2
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Day dien",
                "urls": [
                    "https://example.com/power-c7.pdf",
                    "https://example.com/power-c7-1m.pdf",
                    "https://example.com/power-c13.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/power-c7.pdf": "datasheet_spec: Power plug type C C7 coupler",
            "https://example.com/power-c7-1m.pdf": "datasheet_spec: Power plug type C C7 coupler",
            "https://example.com/power-c13.pdf": "datasheet_spec: Power plug type E+F C13 coupler",
        },
        datasheet_metadata_map={
            "https://example.com/power-c7.pdf": {
                "product_name": "Microconnect PE030705W power cable White 0.5 m Power plug type C C7 coupler",
                "supplier": "Microconnect",
            },
            "https://example.com/power-c7-1m.pdf": {
                "product_name": "Microconnect PE030710W power cable White 1 m Power plug type C C7 coupler",
                "supplier": "Microconnect",
            },
            "https://example.com/power-c13.pdf": {
                "product_name": "Microconnect MC-SCHUANGC13180B power cable Blue 1.8 m Power plug type E+F C13 coupler",
                "supplier": "Microconnect",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_dock_datasheets_for_accented_vietnamese_electrical_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        Dây điện
        - Dây điện 2x1,5
        - Ruột dẫn: Gồm nhiều sợi đồng mềm được xoắn lại với nhau
        - Điện áp định danh: 450/ 750V hoặc 300/ 500V
        - Mặt cắt định danh của dây dẫn: Từ 0.75 lên đến 10mm2
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Dây điện",
                "urls": [
                    "https://example.com/dock.pdf",
                    "https://example.com/usb-c-1.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/dock.pdf": "datasheet_spec: Điện áp định danh: 92 W; 28 V",
            "https://example.com/usb-c-1.pdf": "datasheet_spec: Điện áp định danh: 60 W",
        },
        datasheet_metadata_map={
            "https://example.com/dock.pdf": {
                "product_name": "i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
                "supplier": "i-tec",
            },
            "https://example.com/usb-c-1.pdf": {
                "product_name": "Nanocable USB-C 2.0 60W 3A Cable, USB-C/M-USB-C/M, White, 2 m",
                "supplier": "Nanocable",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_camera_datasheets_for_face_attendance_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        11 Cham cong khuon mat
        - Man hinh cam ung: LCD 7 inch
        - Ho tro nhan dang: Mot nguoi va nhieu nguoi
        - Luu tru: Dung luong 10.000 khuon mat, 10.000 dau van tay
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {
                "index": 11,
                "device_name": "Cham cong khuon mat",
                "urls": [
                    "https://example.com/camera-a.pdf",
                    "https://example.com/camera-b.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/camera-a.pdf": """
            datasheet_spec: Type: IP security camera
            datasheet_spec: Total megapixels: 5 MP
            """,
            "https://example.com/camera-b.pdf": """
            datasheet_spec: Type: IP security camera
            datasheet_spec: Wide Dynamic Range (WDR): Yes
            """,
        },
        datasheet_metadata_map={
            "https://example.com/camera-a.pdf": {
                "product_name": "TP-Link INSIGHT S345 Bullet IP security camera Outdoor 2688 x 1520 pixels Wall",
                "supplier": "TP-Link",
            },
            "https://example.com/camera-b.pdf": {
                "product_name": "TP-Link VIGI C355 Bullet IP security camera Outdoor 2880 x 1620 pixels Wall",
                "supplier": "TP-Link",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Biometric terminal"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_monitor_brochure_preview_and_baby_monitor() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        Man hinh hien thi 75inch
        Kich thuoc man hinh: 75 inch
        Do phan giai: 3840 x 2160 (UHD)
        Tan so quet: 60 Hz native
        Ty le man hinh: 16:9 Ket noi: >= 3 x HDMI in; >= 2 x USB 2.0 Type A; 1 x RJ45; wifi
        Nguon dien: AC 100 - 240 V ~, 50 / 60 Hz
        """,
        fallback_label="Monitor",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Man hinh hien thi 75inch",
                "urls": [
                    "https://example.com/lg-brochure.pdf",
                    "https://example.com/lenovo-86.pdf",
                    "https://example.com/baby-monitor.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/lg-brochure.pdf": """
            product_name: Outstanding Visibility
            datasheet_spec: 55 inch FHD
            datasheet_spec: Native Resolution 1,920 x 1,080
            """,
            "https://example.com/lenovo-86.pdf": """
            product_name: Lenovo ThinkVision T86 computer monitor 2.18 m (86") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black
            datasheet_spec: Display diagonal: 2.18 m (86")
            datasheet_spec: 3840 x 2160
            """,
            "https://example.com/baby-monitor.pdf": """
            product_name: VTech DM1211 video baby monitor 75 m Radio White
            datasheet_spec: Power: Battery
            """,
        },
        datasheet_metadata_map={
            "https://example.com/lg-brochure.pdf": {
                "product_name": "Outstanding Visibility",
                "supplier": "LG",
            },
            "https://example.com/lenovo-86.pdf": {
                "product_name": 'Lenovo ThinkVision T86 computer monitor 2.18 m (86") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black',
                "supplier": "Lenovo",
            },
            "https://example.com/baby-monitor.pdf": {
                "product_name": "VTech DM1211 video baby monitor 75 m Radio White",
                "supplier": "VTech",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Monitor"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_monitor_smart_plug_and_indoor_monitor_display() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        Man hinh hien thi 75inch
        Kich thuoc man hinh: 75 inch
        Do phan giai: 3840 x 2160 (UHD)
        Tan so quet: 60 Hz native
        Ty le man hinh: 16:9 Ket noi: >= 3 x HDMI in; >= 2 x USB 2.0 Type A; 1 x RJ45 in, wifi
        Nguon dien: AC 100 - 240 V ~, 50 / 60 Hz
        """,
        fallback_label="Monitor",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Man hinh hien thi 75inch",
                "urls": [
                    "https://example.com/smart-plug.pdf",
                    "https://example.com/indoor-monitor-display.pdf",
                    "https://example.com/lenovo-t75.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/smart-plug.pdf": """
            product_name: TP-Link Tapo Mini Smart Wi-Fi Plug, Energy Monitoring
            datasheet_spec: Works with Wi-Fi
            """,
            "https://example.com/indoor-monitor-display.pdf": """
            product_name: Dahua Technology 2-wire IP Villa Door Station & Indoor Monitor Display
            datasheet_spec: Indoor monitor display
            """,
            "https://example.com/lenovo-t75.pdf": """
            product_name: Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black
            datasheet_spec: Display diagonal: 190.5 cm (75")
            datasheet_spec: 3840 x 2160
            datasheet_spec: HDMI ports quantity: 5
            datasheet_spec: RJ-45 ports quantity: 1
            """,
        },
        datasheet_metadata_map={
            "https://example.com/smart-plug.pdf": {
                "product_name": "TP-Link Tapo Mini Smart Wi-Fi Plug, Energy Monitoring",
                "supplier": "TP-Link",
            },
            "https://example.com/indoor-monitor-display.pdf": {
                "product_name": "Dahua Technology 2-wire IP Villa Door Station & Indoor Monitor Display",
                "supplier": "Dahua Technology",
            },
            "https://example.com/lenovo-t75.pdf": {
                "product_name": 'Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black',
                "supplier": "Lenovo",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Monitor"
    assert [entry["product_name"] for entry in rows[0]["datasheets"]] == [
        'Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black'
    ]


def test_build_device_rows_keeps_monitor_datasheet_when_raw_icecat_html_contains_camera_server_noise() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        5 Man hinh quan Sat
        - Loai Tivi: Smart Tivi Kich co man hinh: 75 inch
        - Do phan giai: 4K (Ultra HD)
        - He dieu hanh: webOS 25
        - Cong ket noi Ket noi Internet: Wi-Fi
        - Cong mang LAN
        - Cong nhan hinh anh, am thanh: 3 cong HDMI
        """,
        fallback_label="Monitor",
        datasheet_groups=[
            {
                "index": 5,
                "device_name": "Man hinh quan Sat",
                "urls": ["https://example.com/lenovo-t75.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/lenovo-t75.pdf": "summary: commercial display preview",
        },
        datasheet_raw_text_map={
            "https://example.com/lenovo-t75.pdf": """
            {"props":{"pageProps":{"dictionary":{"lang_specs":"specs","lang_the_story":"the story about server racks and camera systems"}}}}
            Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black
            Display diagonal: 190.5 cm (75")
            HD type: 4K Ultra HD
            HDMI ports quantity: 5
            RJ-45 ports quantity: 1
            camera accessory server rack unrelated noise
            """,
        },
        datasheet_metadata_map={
            "https://example.com/lenovo-t75.pdf": {
                "product_name": 'Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black',
                "supplier": "Lenovo",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Monitor"
    assert "Loai Tivi" not in rows[0]["display_technical_spec_text"]
    assert "webOS" not in rows[0]["display_technical_spec_text"]
    assert "Kich co man hinh: 75 inch" in rows[0]["display_technical_spec_text"]
    assert [entry["product_name"] for entry in rows[0]["datasheets"]] == [
        'Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black'
    ]


def test_build_device_rows_filters_laptop_lock_datasheets_for_fiber_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        4 Cap quang 8Fo Singlemode luon ong xoan chon dat m 450
        - Dau mang: Fiber OSP cable, PE, Gel-filled Central Tube, 8 fiber, Singlemode G.652.D and G.657.A1
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 4,
                "device_name": "Cap quang 8Fo Singlemode luon ong xoan chon dat",
                "urls": ["https://example.com/laptop-lock.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/laptop-lock.pdf": """
            datasheet_spec: Product colour: Black
            datasheet_spec: Best uses: Laptop
            datasheet_spec: Lock type: Key
            datasheet_spec: Cable lock slot type: Kensington
            """,
        },
        datasheet_metadata_map={
            "https://example.com/laptop-lock.pdf": {
                "product_name": "Manhattan Keyed Laptop Lock For Nano Security Slot Secure Anti-theft Notebook Lock, Two Included Keys, 1.5 m (5 ft.), Steel Cable, Translucent Black PVC Jacket, Silver",
                "supplier": "Manhattan",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_usb_c_charge_cable_datasheets_for_fiber_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        4 Cap quang 8Fo Singlemode luon ong xoan chon dat m 450
        - Dau mang: Fiber OSP cable, PE, Gel-filled Central Tube, 8 fiber, Singlemode G.652.D and G.657.A1, Meters jacket marking, Black jacket color
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 4,
                "device_name": "Cap quang 8Fo Singlemode luon ong xoan chon dat",
                "urls": ["https://example.com/startech-usbc.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/startech-usbc.pdf": """
            datasheet_spec: AWG wire size: 24/30
            datasheet_spec: Cable jacket material: Thermoplastic elastomer (TPE)
            """,
        },
        datasheet_metadata_map={
            "https://example.com/startech-usbc.pdf": {
                "product_name": "StarTech.com 3m (9.8ft) USB-C Charging Cable, USB C Cable, USB 2.0 Type-C Laptop Charger Cord, 60W 3A Power Delivery, TPE Jacket, USB-C Data Transfer Cable, M/M",
                "supplier": "StarTech.com",
            }
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_filters_media_converter_sas_and_hdmi_aoc_for_fiber_drop_cable_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        7 Day thue bao quang ong long 2FO
        - Duong kinh trung binh cua day thue bao (mm): 4,0 ± 0,2
        - Ban kinh uon cong nho nhat (mm): Khi lap dat: 10D; Sau khi lap dat: 20D
        - Cau truc cua day thue bao: ong long loose tube, 2FO
        """,
        fallback_label="Cable",
        datasheet_groups=[
            {
                "index": 7,
                "device_name": "Day thue bao quang ong long 2FO",
                "urls": [
                    "https://example.com/media-converter.pdf",
                    "https://example.com/sas-cable.pdf",
                    "https://example.com/hdmi-aoc.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/media-converter.pdf": "datasheet_spec: Width: 94.5 mm",
            "https://example.com/sas-cable.pdf": "datasheet_spec: Cable length: 1 m\ndatasheet_spec: Connector 1: SFF-8644",
            "https://example.com/hdmi-aoc.pdf": "datasheet_spec: Package width: 235 mm\ndatasheet_spec: Package depth: 220 mm",
        },
        datasheet_metadata_map={
            "https://example.com/media-converter.pdf": {
                "product_name": "TP-Link FC111PB-20 network media converter 100 Mbit/s Single-mode Black",
                "supplier": "TP-Link",
            },
            "https://example.com/sas-cable.pdf": {
                "product_name": "QNAP CAB-PCIE10M-8644-8X Serial Attached SCSI (SAS) cable 1 m Black",
                "supplier": "QNAP",
            },
            "https://example.com/hdmi-aoc.pdf": {
                "product_name": "StarTech.com 100ft (30.4m) HDMI 2.1 Hybrid Active Optical Cable (AOC)",
                "supplier": "StarTech.com",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Cable"
    assert rows[0]["datasheets"] == []


def test_build_device_rows_does_not_fallback_product_name_to_spec_device_name() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera dome
        Do phan giai 4MP
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Camera dome",
                "urls": ["https://example.com/spec.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/spec.pdf": """
            datasheet_spec: Do phan giai 4MP
            """
        },
    )

    assert rows[0]["datasheets"][0]["product_name"] == ""


def test_build_datasheet_spec_text_falls_back_to_summary_when_structured_match_is_empty() -> None:
    handler = object.__new__(TbmtRequestHandler)

    datasheet_spec_text = handler._build_datasheet_spec_text(
        technical_spec_text="Camera dome\nDo phan giai 4MP",
        datasheet_content="""
        brand: TP-Link
        category: Camera
        summary: Bullet IP camera
        """,
    )

    assert "Summary: Bullet IP camera" in datasheet_spec_text
    assert datasheet_spec_text != ""


def test_build_datasheet_spec_text_falls_back_from_structured_to_raw_text_when_needed() -> None:
    handler = object.__new__(TbmtRequestHandler)

    datasheet_spec_text = handler._build_datasheet_spec_text(
        technical_spec_text="Man hinh 27 inch\nBrightness: 500 nits\nResolution: 3840 x 2160",
        datasheet_content="summary: Commercial display preview",
        datasheet_raw_text="""
        Panel type: IPS
        Brightness: 500 nits
        Resolution: 3840 x 2160
        Contrast ratio: 1000:1
        """,
        structured_specs=[
            {"label": "Screen size", "value": "27 inch", "normalized_label": "screen_size"},
        ],
    )

    assert "Brightness: 500 nits" in datasheet_spec_text
    assert "Resolution: 3840 x 2160" in datasheet_spec_text


def test_dedupe_datasheet_spec_labels_merges_duplicate_fields_without_cross_field_noise() -> None:
    value = """
    - CPU: Intel Core i7; i7-12700; 2.1 GHz; 4.9 GHz boost; 12 cores; 20 threads; 25 MB cache
    - Memory: 16 GB; Memory slots 2x SO-DIMM; Discrete graphics card memory 4 GB; 512 GB SSD storage
    - Hard Disks: 512 GB; Number of storage drives installed 1
    - Graphic Card: Intel UHD Graphics 770; On-board graphics card family Intel UHD Graphics; NVIDIA T600
    - Window: Windows 11 Pro; , with
    - CPU: Intel Core i7; i7-12700; 2.1 GHz
    - Memory: 16 GB; DDR5-SDRAM; 4800 MHz
    - Hard Disks: 512 GB; SSD
    - Graphic Card: Intel UHD Graphics 770; NVIDIA T600
    - Window: Windows 11 Pro
    """

    deduped = dedupe_datasheet_spec_labels(value)

    assert deduped.count("- CPU:") == 1
    assert deduped.count("- Memory:") == 1
    assert deduped.count("- Hard Disks:") == 1
    assert deduped.count("- Graphic Card:") == 1
    assert deduped.count("- Window:") == 1
    assert "Discrete graphics card memory 4 GB" not in deduped
    assert "512 GB SSD storage" not in deduped
    assert ", with" not in deduped
    assert "- CPU: Intel Core i7; i7-12700; 2.1 GHz; 4.9 GHz boost; 12 cores; 20 threads; 25 MB cache" in deduped
    assert "- Memory: 16 GB; Memory slots 2x SO-DIMM; DDR5-SDRAM; 4800 MHz" in deduped
    assert "- Hard Disks: 512 GB; Number of storage drives installed 1; SSD" in deduped
    assert "- Graphic Card: Intel UHD Graphics 770; On-board graphics card family Intel UHD Graphics; NVIDIA T600" in deduped
    assert "- Window: Windows 11 Pro" in deduped


def test_build_device_rows_extracts_structured_fields_from_flattened_icecat_summary() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Thiet bi may chu
        CPU: E-2434 3.4 GHz
        Memory: 16GB DDR5
        Hard Disks: 2TB SATA x2 RAID 1
        Form Factor: 1U Rack
        """,
        fallback_label="Server",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Thiet bi may chu",
                "urls": ["https://icecat.biz/rest/product-pdf?productId=121686358&lang=en"],
            }
        ],
        datasheet_content_map={
            "https://icecat.biz/rest/product-pdf?productid=121686358&lang=en": """
            ma_tbmt: ICECAT-CATALOG
            device_index: 11504
            device_label: Server | DELL
            product_type: Server
            supplier: DELL
            product_name: DELL PowerEdge R360 server 1.2 TB Rack (1U) Intel Xeon E E-2414 2.6 GHz 16 GB DDR5-SDRAM 600 W
            datasheet_url: https://icecat.biz/rest/product-pdf?productId=121686358&lang=en
            icecat product: DELL PowerEdge R360 server 1.2 TB Rack (1U) Intel Xeon E E-2414 2.6 GHz 16 GB DDR5-SDRAM 600 W
            brand: DELL
            category: N/A
            summary: DELL PowerEdge R360. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz, Processor model: E-2414. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. Total storage capacity: 1.2 TB, HDD size: 2.5", HDD interface: Serial Attached SCSI (SAS). Ethernet LAN. Power supply: 600 W. Chassis type: Rack (1U)
            source: https://icecat.biz/rest/product-pdf?productId=121686358&lang=en
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "CPU: Intel Xeon E; E-2414; 2.6 GHz" in datasheet_spec_text
    assert "Memory: 16 GB; DDR5-SDRAM" in datasheet_spec_text
    assert "Hard Disks: 1.2 TB" in datasheet_spec_text
    assert '2.5"' in datasheet_spec_text
    assert "Form Factor: Rack (1U)" in datasheet_spec_text


def test_build_device_rows_prefers_live_icecat_pdf_text_when_summary_only_is_stored() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )
    handler._fetch_live_datasheet_text = lambda url: """
    Processor family: Intel Xeon E
    Processor model: E-2434
    Internal memory: 16 GB
    Internal memory type: DDR5-SDRAM
    Total storage capacity: 4 TB
    HDD interface: SATA III
    Power supply: 700 W
    Operating system installed: Windows Server 2019 Standard
    Warranty period: 12 months
    Chassis type: Rack (1U)
    """

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Thiet bi may chu
        - CPU: E-2434 (3.4 GHz-5.0 GHz, 12 MB Cache, 4 Cores, 8 Threads).
        - Memory: Ram 16GB DDR5*1.
        - Hard Disks: 2T 7.2K SATAx2(RAID_1).
        Power 600 W Platinum 100 - 240 VAC or 240 VDC (Single / Dual power).
        - Window: Win Svr 2019 Std/3 years PSP.
        - Form Factor: 1U Rack.
        - Bao hanh: 12 thang.
        """,
        fallback_label="Server",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Thiet bi may chu",
                "urls": ["https://icecat.biz/rest/product-pdf?productId=122274803&lang=en"],
            }
        ],
        datasheet_content_map={
            "https://icecat.biz/rest/product-pdf?productid=122274803&lang=en": """
            ma_tbmt: ICECAT-CATALOG
            icecat product: DELL PowerEdge R260
            summary: DELL PowerEdge R260. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz.
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "- Window: Windows Server 2019 Standard" in datasheet_spec_text
    assert "- Bao hanh: 12 months" in datasheet_spec_text
    assert "- CPU: Intel Xeon E; E-2434" in datasheet_spec_text
    assert "- Memory: 16 GB; DDR5-SDRAM" in datasheet_spec_text


def test_build_device_rows_prefers_structured_specs_without_live_fetch() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("live fetch should not be called when structured specs already exist")

    handler._fetch_live_datasheet_text = _raise_if_called

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Man hinh giam sat
        - Brightness: 500 nits.
        - Resolution: 3840 x 2160.
        """,
        fallback_label="Monitor",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Man hinh giam sat",
                "urls": ["https://example.com/spec-a.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/spec-a.pdf": "summary: monitor preview only",
        },
        datasheet_structured_spec_map={
            "https://example.com/spec-a.pdf": [
                {"label": "Brightness", "value": "500 nits", "normalized_label": "brightness"},
                {"label": "Resolution", "value": "3840 x 2160", "normalized_label": "resolution"},
            ]
        },
        datasheet_metadata_map={
            "https://example.com/spec-a.pdf": {
                "product_name": "LG 4K Monitor",
                "supplier": "LG",
            }
        },
    )

    assert len(rows) == 1
    datasheet = rows[0]["datasheets"][0]
    assert datasheet["product_name"] == "LG 4K Monitor"
    assert datasheet["supplier"] == "LG"
    assert "- Brightness: 500 nits" in datasheet["datasheet_spec_text"]
    assert "- Resolution: 3840 x 2160" in datasheet["datasheet_spec_text"]


def test_build_device_rows_uses_normalized_specs_without_live_fetch() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("live fetch should not be called when normalized specs already exist")

    handler._fetch_live_datasheet_text = _raise_if_called

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Man hinh giam sat
        - Brightness: 500 nits.
        - Resolution: 3840 x 2160.
        """,
        fallback_label="Monitor",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Man hinh giam sat",
                "urls": ["https://example.com/spec-a.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/spec-a.pdf": "summary: monitor preview only",
        },
        datasheet_normalized_spec_map={
            "https://example.com/spec-a.pdf": [
                {
                    "field_name": "brightness_nits",
                    "display_label": "Brightness",
                    "display_value": "500 nits",
                },
                {
                    "field_name": "resolution",
                    "display_label": "Resolution",
                    "display_value": "3840 x 2160",
                },
            ]
        },
        datasheet_metadata_map={
            "https://example.com/spec-a.pdf": {
                "product_name": "LG 4K Monitor",
                "supplier": "LG",
            }
        },
    )

    assert len(rows) == 1
    datasheet = rows[0]["datasheets"][0]
    assert datasheet["product_name"] == "LG 4K Monitor"
    assert datasheet["supplier"] == "LG"
    assert "- Brightness: 500 nits" in datasheet["datasheet_spec_text"]
    assert "- Resolution: 3840 x 2160" in datasheet["datasheet_spec_text"]


def test_build_device_rows_attaches_requirement_match_for_system_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("live fetch should not be called when normalized specs already exist")

    handler._fetch_live_datasheet_text = _raise_if_called

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Man hinh giam sat
        - Brightness: 500 nits.
        - Resolution: 3840 x 2160.
        """,
        fallback_label="Monitor",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Man hinh giam sat",
                "urls": ["https://example.com/spec-a.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/spec-a.pdf": "summary: monitor preview only",
        },
        datasheet_normalized_spec_map={
            "https://example.com/spec-a.pdf": [
                {
                    "field_name": "brightness_nits",
                    "display_label": "Brightness",
                    "display_value": "500 nits",
                    "normalized_value": "500",
                    "unit": "nits",
                    "comparator": "numeric_min",
                    "value_kind": "number",
                    "source_label": "Brightness",
                },
                {
                    "field_name": "resolution",
                    "display_label": "Resolution",
                    "display_value": "3840 x 2160",
                    "normalized_value": "3840 x 2160",
                    "comparator": "exact",
                    "value_kind": "enum",
                    "source_label": "Resolution",
                },
            ]
        },
    )

    assert len(rows) == 1
    datasheet = rows[0]["datasheets"][0]
    assert datasheet["match"]["matched_constraints"] == 2
    assert datasheet["match"]["mismatched_constraints"] == 0
    assert datasheet["match"]["explicit_required_evidence_count"] == 2
    assert {
        detail["field"]
        for detail in datasheet["match"]["details"]
        if detail["status"] == "matched"
    } == {"brightness_nits", "resolution"}


def test_build_device_rows_dedupes_storage_overlay_fields_from_candidate_specs() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )

    def _raise_if_called(_url: str) -> str:
        raise AssertionError("live fetch should not be called when candidate specs already exist")

    handler._fetch_live_datasheet_text = _raise_if_called

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 O cung luu tru
        - Dung luong o cung: 10 TB
        - Kich thuoc: 3.5"
        - Toc do quay: 7200 RPM
        - Bo nho Cache: 256 MB
        - Chuan giao tiep: SATA
        """,
        fallback_label="Storage device",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "O cung luu tru",
                "urls": ["https://example.com/storage-10tb.pdf"],
            }
        ],
        datasheet_content_map={
            "https://example.com/storage-10tb.pdf": "summary: storage preview only",
        },
        datasheet_structured_spec_map={
            "https://example.com/storage-10tb.pdf": [
                {
                    "label": "HDD capacity",
                    "value": "10 TB",
                    "normalized_label": "hdd_capacity",
                },
                {
                    "label": "HDD speed",
                    "value": "7200 RPM",
                    "normalized_label": "hdd_speed",
                },
                {
                    "label": "Storage drive buffer size",
                    "value": "256 MB",
                    "normalized_label": "storage_drive_buffer_size",
                },
                {
                    "label": "HDD size",
                    "value": '3.5"',
                    "normalized_label": "hdd_size",
                },
                {
                    "label": "Interface",
                    "value": "Serial ATA",
                    "normalized_label": "interface",
                },
                {
                    "label": "HDD interface transfer rate",
                    "value": "6 Gbit/s",
                    "normalized_label": "hdd_interface_transfer_rate",
                },
            ]
        },
        datasheet_normalized_spec_map={
            "https://example.com/storage-10tb.pdf": [
                {
                    "field_name": "storage_capacity_gb",
                    "display_label": "Storage Capacity",
                    "value": "10 TB",
                    "normalized_value": "10240",
                },
                {
                    "field_name": "interface_type",
                    "display_label": "Interface",
                    "value": "Serial ATA",
                    "normalized_value": "SATA",
                },
                {
                    "field_name": "drive_form_factor",
                    "display_label": "Drive Form Factor",
                    "value": '3.5"',
                    "normalized_value": '3.5"',
                },
                {
                    "field_name": "spindle_speed_rpm",
                    "display_label": "Spindle Speed",
                    "value": "7200 RPM",
                    "normalized_value": "7200",
                },
            ]
        },
    )

    assert len(rows) == 1
    datasheet_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "- Dung luong o cung: 10 TB" in datasheet_text
    assert '- Kich thuoc: 3.5"' in datasheet_text
    assert "- Toc do quay: 7200 RPM" in datasheet_text
    assert "- Bo nho Cache: 256 MB" in datasheet_text
    assert "- Chuan giao tiep: transfer rate: 6 Gbit/s; Serial ATA" in datasheet_text
    assert "Storage Capacity:" not in datasheet_text
    assert "Drive Form Factor:" not in datasheet_text
    assert "Spindle Speed:" not in datasheet_text


def test_build_device_rows_uses_runtime_candidate_specs_when_stored_specs_are_stale() -> None:
    handler = object.__new__(TbmtRequestHandler)
    captured_calls: list[dict[str, object]] = []

    raw_payload = json.dumps(
        {
            "props": {
                "pageProps": {
                    "data": {
                        "featureGroups": [
                            {
                                "id": "95",
                                "name": "Camera",
                                "features": [
                                    {"id": "1", "name": "Image sensor", "value": '1/2.9" CMOS'},
                                    {"id": "2", "name": "Resolution", "value": "4 MP"},
                                    {"id": "3", "name": "Fixed focal length", "value": "3.6 mm"},
                                    {"id": "4", "name": "Night vision distance", "value": "50 m"},
                                    {"id": "5", "name": "Power source type", "value": "DC, PoE"},
                                    {"id": "6", "name": "International Protection (IP) code", "value": "IP67"},
                                ],
                            }
                        ],
                        "bulletPoints": [
                            "PoE/12V DC: Two types of power supply not only give you more convenience",
                            "IP67 Weatherproof: Reliable outdoor performance",
                        ],
                    }
                }
            }
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )

    def _fake_build_datasheet_spec_text(**kwargs) -> str:
        captured_calls.append(
            {
                "structured_specs": list(kwargs.get("structured_specs") or []),
                "normalized_specs": list(kwargs.get("normalized_specs") or []),
            }
        )
        return "- Resolution: 4 MP"

    handler._build_datasheet_spec_text = _fake_build_datasheet_spec_text
    handler._is_datasheet_compatible_for_spec_row = lambda **kwargs: True

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera giam sat
        - Do phan giai: 4MP @1/2.9" CMOS cam bien hinh anh
        - Tieu cu: 3.6mm
        - Tam nhin ban dem: 50m hong ngoai
        - 12VDC, PoE
        - Kim loai, IP67
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Camera giam sat",
                "urls": ["https://example.com/camera-stale.pdf"],
            }
        ],
        datasheet_content_map={},
        datasheet_raw_text_map={
            "https://example.com/camera-stale.pdf": raw_payload,
        },
        datasheet_structured_spec_map={
            "https://example.com/camera-stale.pdf": [
                {
                    "label": "PoE/12V DC",
                    "value": "Two types of power supply not only give you more convenience",
                    "normalized_label": "poe_12v_dc",
                },
                {
                    "label": "IP67 Weatherproof",
                    "value": "Reliable outdoor performance",
                    "normalized_label": "ip67_weatherproof",
                },
            ]
        },
        datasheet_normalized_spec_map={},
    )

    assert len(rows) == 1
    assert rows[0]["datasheets"][0]["datasheet_spec_text"] == "- Resolution: 4 MP"
    assert len(captured_calls) == 1
    structured_labels = {
        item.get("label")
        for item in captured_calls[0]["structured_specs"]
        if isinstance(item, dict)
    }
    normalized_fields = {
        item.get("field_name")
        for item in captured_calls[0]["normalized_specs"]
        if isinstance(item, dict)
    }
    assert {"Image sensor", "Fixed focal length", "Night vision distance", "Power source type"} <= structured_labels
    assert {"sensor_format", "focal_length_mm", "ir_range_m", "poe_support", "protection_rating"} <= normalized_fields


def test_build_device_rows_prefers_live_coc_icecat_html_when_stored_content_is_stale() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )
    handler._fetch_live_datasheet_text = lambda url: """
    {"name":"Basic switching RJ-45 Ethernet ports quantity","groupId":"12","type":"numerical","required":true,"rawValue":"48","description":"","value":"48"}
    {"name":"Basic switching RJ-45 Ethernet ports type","groupId":"12","type":"dropdown","required":true,"rawValue":"Gigabit Ethernet (10/100/1000)","description":"","value":"Gigabit Ethernet (10/100/1000)"}
    {"name":"SFP+ module slots quantity","groupId":"12","type":"numerical","required":false,"rawValue":"6","description":"","value":"6"}
    {"name":"Networking standards","groupId":"35","type":"multi_dropdown","required":true,"rawValue":"IEEE 802.11d,IEEE 802.1Q,IEEE 802.1p,IEEE 802.1w,IEEE 802.3,IEEE 802.3ab,IEEE 802.3ad,IEEE 802.3ae,IEEE 802.3af,IEEE 802.3at,IEEE 802.3az,IEEE 802.3u,IEEE 802.3x","description":"","value":"IEEE 802.11d, IEEE 802.1Q, IEEE 802.1p, IEEE 802.1w, IEEE 802.3, IEEE 802.3ab, IEEE 802.3ad, IEEE 802.3ae, IEEE 802.3af, IEEE 802.3at, IEEE 802.3az, IEEE 802.3u, IEEE 802.3x"}
    {"name":"Power over Ethernet (PoE)","groupId":"174","type":"y_n","required":true,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Total Power over Ethernet (PoE) budget","groupId":"174","type":"numerical","required":false,"rawValue":"450","description":"","value":"450 W"}
    {"name":"Power over Ethernet (PoE) power per port","groupId":"174","type":"numerical","required":false,"rawValue":"30","description":"","value":"30 W"}
    {"name":"Switching capacity","groupId":"62","type":"numerical","required":true,"rawValue":"216","description":"","value":"216 Gbit/s"}
    {"name":"Forwarding rate","groupId":"62","type":"numerical","required":false,"rawValue":"160.704","description":"","value":"160.704 Mpps"}
    {"name":"MAC address table","groupId":"62","type":"numerical","required":true,"rawValue":"32000","description":"","value":"32000 entries"}
    {"name":"Port mirroring","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"IGMP snooping","groupId":"75","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    {"name":"Management protocols","groupId":"34","type":"text","required":false,"rawValue":"SNMP","description":"","value":"SNMP"}
    {"name":"VLAN support","groupId":"35","type":"y_n","required":false,"rawValue":"Y","description":"","value":"Yes"}
    """

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Thiet bi chuyen mach
        - Giao dien cong ket noi:
        - Tieu chuan PoE:
        - Power:
        - Kha nang chuyen mach (Switching):
        - Kha nang chuyen tiep (Forwarding):
        - Bang dia chi MAC:
        - Ho tro cac tinh nang co ban:
        """,
        fallback_label="Network switch",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Thiet bi chuyen mach",
                "urls": ["https://coc.icecat.biz/a07a98c0-b3ec-440d-afd5-853dd3711624"],
            }
        ],
        datasheet_content_map={
            "https://coc.icecat.biz/a07a98c0-b3ec-440d-afd5-853dd3711624": """
            Networking standards: IEEE 802.11d, IEEE 802.1Q, IEEE 802.1p
            Power over Ethernet (PoE)
            Rack mounting
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "- Giao dien cong ket noi: 48; Gigabit Ethernet (10/100/1000); 6" in datasheet_spec_text
    assert "- Tieu chuan PoE: IEEE 802.3af; IEEE 802.3at" in datasheet_spec_text
    assert "- Power: 450 W; 30 W" in datasheet_spec_text
    assert "- Kha nang chuyen mach (Switching): 216 Gbit/s" in datasheet_spec_text
    assert "- Kha nang chuyen tiep (Forwarding): 160.704 Mpps" in datasheet_spec_text
    assert "- Bang dia chi MAC: 32000 entries" in datasheet_spec_text
    assert "- Ho tro cac tinh nang co ban: Port mirroring; IGMP snooping; SNMP; VLAN support" in datasheet_spec_text
    assert "Networking standards:" not in datasheet_spec_text


def test_extract_relevant_datasheet_specs_hides_unmatched_switch_fields_when_other_matches_exist() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    Switch core
    + Kha nang chuyen mach (Switching):
    + Tong so dia chi MAC:
    + So luong IPv4 routes:
    + IPv4 routing entries:
    + IPv6 routing entries:
    """
    datasheet_text = """
    Switching capacity: 216 Gbit/s
    Port mirroring supported
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "216 Gbit/s" in extracted
    assert "Tong so dia chi MAC:" not in extracted
    assert "So luong IPv4 routes:" not in extracted
    assert "IPv4 routing entries:" not in extracted
    assert "IPv6 routing entries:" not in extracted


def test_build_device_rows_prefers_live_standard_pdf_when_stored_content_is_catalog_preview() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        live_datasheet_text_cache={},
        settings=SimpleNamespace(
            download_dir=None,
            max_attachment_size_bytes=10 * 1024 * 1024,
            timeout_ms=5000,
            keep_downloaded_files=False,
        ),
        logger=SimpleNamespace(warning=lambda *args, **kwargs: None),
    )
    handler._fetch_live_datasheet_text = lambda url: """
    Image Sensor 1/2.9" Progressive Scan CMOS
    Max. Resolution 1920 x 1080
    Min. Illumination Color: 0.005 Lux @ (F1.6, AGC ON), B/W: 0 Lux with IR
    4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
    Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720)
    60 Hz: 30 fps (1920 x 1080, 1280 x 720)
    Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)
    Video Compression Main stream: H.265+/H.265/H.264+/H.264,
    Sub-stream: H.265/H.264/MJPEG
    Built-in microphone for real-time audio security
    Protocols TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP
    Security Password protection, complicated password, watermark
    Wide Dynamic Range (WDR) Digital WDR
    Motion detection (support alarm triggering by specified target types (human and vehicle)), video tampering alarm, exception
    API Open Network Video Interface (Profile S), ISAPI, SDK
    """

    url = "https://www.hikvision.com/content/dam/hikvision/products/S000000001/S000000002/S000000003/S000000004/OFR010251/M000064177/SM000042451/Data_Sheet/DS-2CD1123G2-LIUF_Datasheet_20230914.pdf"
    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera
        - Do phan giai: Max. Resolution 1920 x 1080
        - Cam bien hinh anh:
        - Do nhay sang: B/W: 0 Lux with IR
        - Do dai tieu cu: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
        - Hong ngoai (IR): 0 Lux with IR
        - Toc do khung hinh:
        - Chuan nen video:
        - Chong nguoc sang:
        - Chuc nang thu am:
        - Giao thuc:
        - Tieu chuan bao mat:
        - Tinh nang phan tich:
        """,
        fallback_label="Camera",
        datasheet_groups=[
            {
                "index": 1,
                "device_name": "Camera",
                "urls": [url],
            }
        ],
        datasheet_content_map={
            url: """
            ma_tbmt: DATASHEET-CATALOG
            product_name: DS-2CD1123G2-LIU(F)
            datasheet_highlight: Max. Resolution 1920 x 1080
            datasheet_spec: Max. Resolution 1920 x 1080
            datasheet_spec: 4 mm, horizontal FOV 83, vertical FOV 44, diagonal FOV 99
            datasheet_spec: Video Compression Main stream: H.265+/H.265/H.264+/H.264,
            """
        },
    )

    assert len(rows) == 1
    datasheet_spec_text = rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert '- Cam bien hinh anh: 1/2.9" Progressive Scan CMOS' in datasheet_spec_text
    assert "- Toc do khung hinh: Main Stream 50 Hz: 25 fps (1920 x 1080, 1280 x 720); 60 Hz: 30 fps (1920 x 1080, 1280 x 720); Sub-Stream 50 Hz: 25 fps (640 x 480, 640 x 360)" in datasheet_spec_text
    assert "- Chuc nang thu am: Built-in microphone for real-time audio security" in datasheet_spec_text
    assert "- Giao thuc: TCP/IP, ICMP, DHCP, DNS, HTTP, RTP, RTSP, RTCP; Open Network Video Interface (Profile S), ISAPI, SDK" in datasheet_spec_text
    assert "- Tieu chuan bao mat: Password protection, complicated password, watermark" in datasheet_spec_text
    assert "ma_tbmt: DATASHEET-CATALOG" not in datasheet_spec_text


def test_extract_relevant_datasheet_specs_normalizes_live_pdf_table_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    - CPU: E-2434 (3.4 GHz-5.0 GHz, 12 MB Cache, 4 Cores, 8 Threads).
    - Memory: Ram 16GB DDR5*1.
    - Hard Disks: 2T 7.2K SATAx2(RAID_1).
    Power 600 W Platinum 100 - 240 VAC or 240 VDC (Single / Dual power).
    - Window: Win Svr 2019 Std/3 years PSP.
    - Form Factor: 1U Rack.
    - Bao hanh: 12 thang.
    """
    datasheet_text = """
    summary: DELL PowerEdge R260. Processor family: Intel Xeon E, Processor frequency: 2.6 GHz, Processor model: E-2414. Internal memory: 16 GB, Internal memory type: DDR5-SDRAM. Total storage capacity: 4 TB. Power supply: 700 W. Chassis type: Rack (1U)
    Processor family * Intel Xeon E
    Processor model:
    E-2414
    Processor frequency * 2.6 GHz
    Processor boost frequency 4.5 GHz
    Processor cores 4
    Processor threads 8
    Processor cache 12 MB
    Internal memory type * DDR5-SDRAM
    Internal memory * 16 GB
    Total storage capacity * 4 TB
    HDD capacity 2 TB
    Number of HDDs installed 2
    HDD interface SATA III
    HDD speed 7200 RPM
    Power supply * 700 W
    Redundant power supply (RPS) support * ×
    Operating system installed * ×
    Chassis type * Rack (1U)
    Warranty period 12 month(s)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- CPU: Intel Xeon E; E-2414; 2.6 GHz" in extracted
    assert "4.5 GHz boost" in extracted
    assert "Processor model:\n" not in extracted
    assert "- Memory: 16 GB; DDR5-SDRAM" in extracted
    assert "- Hard Disks: 4 TB; 2 TB" in extracted
    assert "SATA III" in extracted
    assert "7200 RPM" in extracted
    assert "2 HDDs" in extracted
    assert "Power: 700 W" in extracted
    assert "Operating system installed" not in extracted
    assert "Redundant power supply" not in extracted
    assert "Processor family *" not in extracted
    assert "Internal memory *" not in extracted
    assert "- Form Factor: Rack (1U)" in extracted
    assert "- Bao hanh: 12 month(s)" in extracted


def test_extract_relevant_datasheet_specs_aligns_storage_requirements_by_individual_fields() -> None:
    handler = object.__new__(TbmtRequestHandler)
    technical_spec = """
    O cung luu tru du lieu
    - Dung luong o cung: 10TB
    - Kich thuoc: 3.5Inch
    - Toc do quay: 7200rpm
    - Bo nho Cache: 256MB Chuan giao tiep: SATA3
    - Nhu cau su dung: Chuyen cho Camera
    - Tinh nang khac: Su dung cong nghe AllFrame ho tro len den 32 camera HD/kenh, hoat dong
    24/7. Toi uu hoa phuc vu cho muc dich luu tru giam sat/ DVR/ STB.
    - Bao hanh: 1 doi 1 trong 12 thang tai noi lap dat
    """
    datasheet_text = """
    HDD capacity: 10 TB
    HDD size: 3.5"
    HDD speed: 7200 RPM
    Buffer size: 256 MB
    HDD interface: SATA III
    Usage: Surveillance storage
    AllFrame technology supports workloads of up to 180 TB/year and up to 64 HD cameras; 24/7 operation for DVR/NVR systems
    Warranty period: 12 month(s)
    """

    extracted = handler._extract_relevant_datasheet_specs(
        technical_spec_text=technical_spec,
        datasheet_content=datasheet_text,
    )

    assert "- Dung luong o cung: 10 TB" in extracted
    assert '- Kich thuoc: 3.5"' in extracted
    assert "- Toc do quay: 7200 RPM" in extracted
    assert "- Bo nho Cache: 256 MB" in extracted
    assert "- Chuan giao tiep: SATA III" in extracted
    assert "- Nhu cau su dung: Surveillance storage" in extracted
    assert "- Tinh nang khac: AllFrame technology" in extracted
    assert "24/7 operation" in extracted
    assert "- Bao hanh: 12 month(s)" in extracted


def test_build_device_rows_repairs_missing_row_from_datasheet_hints_and_skips_orphans() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        10 Thiet bi Radar
        - Tan so lam viec: 60 den 64 GHz.
        - Pham vi phat hien: 0,2 den 6 m.
        - Goc phat hien ngang, doc: -45 den 45, -30
        den 30.
        mat
        - Man hinh cam ung: LCD 7 inch.
        - Do phan giai: Ong kinh goc rong, 2 Mega pixel.
        hien mat na.
        16 Cap mang Cap mang UTP CAT6E
        17 Cap quang Cap quang Single Mode 8FO
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {"index": 10, "device_name": "Thiet bi Radar", "urls": ["https://example.com/radar.pdf"]},
            {"index": 11, "device_name": "Cham cong khuon", "urls": ["https://example.com/face.pdf"]},
            {"index": 12, "device_name": "Tu Ky thuat trung", "urls": ["https://example.com/rack.pdf"]},
            {"index": 16, "device_name": "Cap mang Cap mang UTP CAT6E", "urls": ["https://example.com/cat6e.pdf"]},
            {"index": 17, "device_name": "Cap quang Cap quang Single Mode 8FO", "urls": ["https://example.com/8fo.pdf"]},
        ],
        datasheet_content_map={
            "https://example.com/face.pdf": """
            product_name: Face recognition attendance terminal
            datasheet_spec: 7 inch touchscreen
            datasheet_spec: fingerprint reader
            """,
        },
    )

    assert [row["index"] for row in rows] == [10, 11, 12, 16, 17]
    assert rows[0]["device_name"] == "Thiet bi Radar"
    assert rows[0]["technical_spec_text"].endswith("- Goc phat hien ngang, doc: -45 den 45, -30\nden 30.")
    assert rows[0]["display_technical_spec_text"].startswith("Tan so lam viec:")
    assert rows[1]["device_name"] == "Cham cong khuon mat"
    assert rows[1]["product_type"] == "Biometric terminal"
    assert rows[1]["technical_spec_text"].startswith("11 Cham cong khuon mat\n- Man hinh cam ung: LCD 7 inch.")
    assert rows[1]["technical_spec_text"].endswith("- Do phan giai: Ong kinh goc rong, 2 Mega pixel.\nhien mat na.")
    assert rows[1]["display_technical_spec_text"].startswith("Man hinh cam ung: LCD 7 inch")
    assert rows[1]["datasheets"][0]["url"] == "https://example.com/face.pdf"
    assert rows[2]["device_name"] == "Tu Ky thuat trung"
    assert rows[2]["technical_spec_text"] == "12 Tu Ky thuat trung"
    assert rows[2]["display_technical_spec_text"] == "12 Tu Ky thuat trung"


def test_build_device_rows_preserves_section_order_and_does_not_reuse_datasheet_groups_after_index_reset() -> None:
    handler = object.__new__(TbmtRequestHandler)
    handler._resolve_datasheet_content = lambda **kwargs: ""
    handler._build_datasheet_spec_text = lambda **kwargs: ""

    rows = handler._build_device_rows(
        technical_spec_text="""
        1 Camera IP than tru 2MP Chiec 59
        - Do phan giai: 1920 x 1080
        2 Dau ghi hinh IP 32 kenh Chiec 2
        b/ NHA KTX 2 VA 3
        1 Camera IP than tru 2MP Chiec 38
        4 Thiet bi chuyen mach cho camera Chiec 3
        C He thong cap quang
        C.1 Tu sau thu vien vao phong may chu
        1 Tu be phoi quang ngoai troi ODF 96FO Cai 1
        2 Cap quang 96Fo singlemode met 85
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {"index": 1, "device_name": "Camera IP than tru 2MP Chiec 59", "urls": ["https://example.com/cam-a.pdf"]},
            {"index": 2, "device_name": "Dau ghi hinh IP 32 kenh Chiec 2", "urls": ["https://example.com/nvr-a.pdf"]},
        ],
        datasheet_content_map={},
    )

    assert [row["device_name"] for row in rows] == [
        "Camera IP than tru 2MP Chiec 59",
        "Dau ghi hinh IP 32 kenh Chiec 2",
        "Camera IP than tru 2MP Chiec 38",
        "Thiet bi chuyen mach cho camera Chiec 3",
        "Tu be phoi quang ngoai troi ODF 96FO Cai 1",
        "Cap quang 96Fo singlemode met 85",
    ]
    assert [row["index"] for row in rows] == [1, 2, 1, 4, 1, 2]
    assert rows[0]["datasheets"][0]["url"] == "https://example.com/cam-a.pdf"
    assert rows[1]["datasheets"][0]["url"] == "https://example.com/nvr-a.pdf"
    assert rows[2]["datasheets"] == []
    assert rows[4]["datasheets"] == []


def test_build_device_rows_filters_hdd_datasheet_for_video_recorder_rows() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._build_device_rows(
        technical_spec_text="""
        2 Dau ghi hinh IP 32 kenh Chiec 2
        - Dau vao video IP: 32 kenh
        - Bang thong vao: 256 Mbps
        - Bang thong ra: 160 Mbps
        - Dau ra HDMI: 1 kenh, 4K (3840 x 2160)/30Hz
        - Dau ra VGA: 1 kenh, 1920 x 1080/60Hz
        - Giao dien mang: 2 x RJ-45 10/100/1000 Mbps
        - Ho tro 4 o cung, dung luong toi da moi o 10TB
        """,
        fallback_label="Hardware equipment",
        datasheet_groups=[
            {
                "index": 2,
                "device_name": "Dau ghi hinh IP 32 kenh Chiec 2",
                "urls": [
                    "https://example.com/deskstar.pdf",
                    "https://example.com/ds-7632ni-k2.pdf",
                ],
            }
        ],
        datasheet_content_map={
            "https://example.com/deskstar.pdf": """
            datasheet_spec: Capacity 10TB
            datasheet_spec: 3.5-Inch Hard Drive
            datasheet_spec: SATA 6Gb/s
            """,
            "https://example.com/ds-7632ni-k2.pdf": """
            datasheet_spec: Network video recorder
            datasheet_spec: 32-ch IP video input
            datasheet_spec: Incoming bandwidth: 256 Mbps
            datasheet_spec: Outgoing bandwidth: 160 Mbps
            datasheet_spec: HDMI output: 4K
            datasheet_spec: VGA output: 1920 x 1080
            datasheet_spec: Network interface: 2 x RJ-45 10/100/1000 Mbps
            """,
        },
        datasheet_metadata_map={
            "https://example.com/deskstar.pdf": {
                "product_name": "Deskstar NAS 3.5-Inch Hard Drive 10TB",
                "supplier": "Western Digital",
            },
            "https://example.com/ds-7632ni-k2.pdf": {
                "product_name": "Hikvision DS-7632NI-K2 32-ch network video recorder",
                "supplier": "Hikvision",
            },
        },
    )

    assert len(rows) == 1
    assert rows[0]["product_type"] == "Video recorder"
    assert [item["url"] for item in rows[0]["datasheets"]] == ["https://example.com/ds-7632ni-k2.pdf"]


def test_parse_datasheet_groups_preserves_repeated_indices_across_sections() -> None:
    handler = object.__new__(TbmtRequestHandler)

    groups = handler._parse_datasheet_groups(
        """
        1. Camera IP than tru 2MP Chiec 59: 1) https://example.com/cam-a-1.pdf ; 2) https://example.com/cam-a-2.pdf
        2. Dau ghi hinh IP 32 kenh Chiec 2: 1) https://example.com/nvr-a-1.pdf
        1. Camera IP than tru 2MP Chiec 38: 1) https://example.com/cam-b-1.pdf ; 2) https://example.com/cam-b-2.pdf
        4. Thiet bi chuyen mach cho camera Chiec 3: 1) https://example.com/sw-b-1.pdf
        1. Tu be phoi quang ngoai troi ODF 96FO Cai 1: 1) https://example.com/odf-c-1.pdf
        2. Cap quang 96Fo singlemode met 85: 1) https://example.com/fiber-c-1.pdf
        """
    )

    assert [(group["index"], group["device_name"], len(group["urls"])) for group in groups] == [
        (1, "Camera IP than tru 2MP Chiec 59", 2),
        (2, "Dau ghi hinh IP 32 kenh Chiec 2", 1),
        (1, "Camera IP than tru 2MP Chiec 38", 2),
        (4, "Thiet bi chuyen mach cho camera Chiec 3", 1),
        (1, "Tu be phoi quang ngoai troi ODF 96FO Cai 1", 1),
        (2, "Cap quang 96Fo singlemode met 85", 1),
    ]


def test_merge_duplicate_device_rows_groups_same_spec_and_preserves_first_position() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._merge_duplicate_device_rows(
        [
            {
                "index": 4,
                "device_name": "Cap quang 8Fo Singlemode luon ong xoan chon dat m 150",
                "technical_spec_text": "4 Cap quang 8Fo Singlemode luon ong xoan chon dat m 150",
                "display_technical_spec_text": "- Fiber OSP cable, PE, Gel-filled Central Tube, 8 fiber",
                "datasheets": [
                    {
                        "url": "https://example.com/fiber.pdf",
                        "datasheet_spec_text": "Datasheet spec A",
                    }
                ],
            },
            {
                "index": 4,
                "device_name": "Cap quang 8Fo Singlemode luon ong xoan chon dat m 250",
                "technical_spec_text": "4 Cap quang 8Fo Singlemode luon ong xoan chon dat m 250",
                "display_technical_spec_text": "- Fiber OSP cable, PE, Gel-filled Central Tube, 8 fiber",
                "datasheets": [
                    {
                        "url": "https://example.com/fiber.pdf",
                        "datasheet_spec_text": "Datasheet spec A",
                    }
                ],
            },
            {
                "index": 5,
                "device_name": "Day nhay quang doi SC-LC 3m",
                "technical_spec_text": "5 Day nhay quang doi SC-LC 3m",
                "display_technical_spec_text": "- Fiber Optic Patch Cord, Duplex, Singlemode",
                "datasheets": [
                    {
                        "url": "https://example.com/patch.pdf",
                        "datasheet_spec_text": "Datasheet spec B",
                    }
                ],
            },
        ]
    )

    assert len(rows) == 2
    assert rows[0]["device_name"] == "Cap quang 8Fo Singlemode luon ong xoan chon dat m 150"
    assert rows[0]["merged_count"] == 2
    assert rows[0]["merged_device_names"] == [
        "Cap quang 8Fo Singlemode luon ong xoan chon dat m 150",
        "Cap quang 8Fo Singlemode luon ong xoan chon dat m 250",
    ]
    assert rows[0]["merged_indexes"] == [4]
    assert rows[1]["device_name"] == "Day nhay quang doi SC-LC 3m"
    assert rows[1]["merged_count"] == 1


def test_merge_duplicate_device_rows_merges_same_spec_even_when_datasheets_differ() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._merge_duplicate_device_rows(
        [
            {
                "index": 1,
                "device_name": "Camera IP than tru 2MP Chiec 59",
                "technical_spec_text": "1 Camera IP than tru 2MP Chiec 59",
                "display_technical_spec_text": "- Do phan giai: 1920 x 1080 | - Tieu cu: 2.8 mm",
                "product_type": "Camera",
                "datasheets": [
                    {
                        "url": "https://example.com/cam-a.pdf",
                        "datasheet_spec_text": "Datasheet spec A",
                    }
                ],
            },
            {
                "index": 1,
                "device_name": "Camera IP than tru 2MP Chiec 38",
                "technical_spec_text": "1 Camera IP than tru 2MP Chiec 38",
                "display_technical_spec_text": "- Do phan giai: 1920 x 1080 | - Tieu cu: 2.8 mm",
                "product_type": "Camera",
                "datasheets": [
                    {
                        "url": "https://example.com/cam-b.pdf",
                        "datasheet_spec_text": "Datasheet spec B",
                    }
                ],
            },
        ]
    )

    assert len(rows) == 1
    assert rows[0]["merged_count"] == 2
    assert rows[0]["merged_device_names"] == [
        "Camera IP than tru 2MP Chiec 59",
        "Camera IP than tru 2MP Chiec 38",
    ]
    assert [entry["url"] for entry in rows[0]["datasheets"]] == [
        "https://example.com/cam-a.pdf",
        "https://example.com/cam-b.pdf",
    ]


def test_sort_device_rows_for_display_preserves_source_order() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._sort_device_rows_for_display(
        [
            {"index": 5, "device_name": "Switch B", "product_type": "Network switch"},
            {"index": 3, "device_name": "Camera B", "product_type": "Camera"},
            {"index": 1, "device_name": "Cable A", "product_type": "Cable"},
            {"index": 2, "device_name": "Camera A", "product_type": "Camera"},
            {"index": 9, "device_name": "Unknown", "product_type": "Hardware equipment"},
        ]
    )

    assert [(row["product_type"], row["index"], row["device_name"]) for row in rows] == [
        ("Network switch", 5, "Switch B"),
        ("Camera", 3, "Camera B"),
        ("Cable", 1, "Cable A"),
        ("Camera", 2, "Camera A"),
        ("Hardware equipment", 9, "Unknown"),
    ]


def test_parse_device_spec_rows_returns_empty_for_heading_only_text() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._parse_device_spec_rows(
        technical_spec_text="3. Yeu cau ky thuat cua goi thau:",
        fallback_label="Hardware equipment",
    )

    assert rows == []


def test_parse_device_spec_rows_splits_computer_bundle_with_monitor_component() -> None:
    handler = object.__new__(TbmtRequestHandler)

    rows = handler._parse_device_spec_rows(
        technical_spec_text="""
        1 Bộ máy tính để bàn
        - Bộ vi xử lý: Intel Core i7-14700
        - Bộ nhớ: 16GB DDR5
        - 512 GB SSD
        - Monitor 23.8 inches: 1920 x 1080 100Hz, Anti-glare, 1 x HDMI
        """,
        fallback_label="Computer",
    )

    assert len(rows) == 2
    assert [row["product_type"] for row in rows] == ["Computer", "Monitor"]
    assert rows[0]["device_name"] == "Bộ máy tính để bàn"
    assert rows[1]["device_name"] in {"Màn hình", "Monitor"}
    assert "Bộ vi xử lý" in rows[0]["technical_spec_text"]
    assert "23.8 inches" in rows[1]["technical_spec_text"]


def test_search_datasheets_by_technical_spec_uses_candidate_normalized_specs_for_retrieval_text(monkeypatch) -> None:
    from src.services.retrieval_service import DatasheetRetrievalResult

    class _DummySessionContext:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

    class _DummyRepository:
        def __init__(self, session: object) -> None:
            self.session = session

    class _DummyVectorIndexer:
        def __init__(self, dimensions: int) -> None:
            self.dimensions = dimensions

        @classmethod
        def from_settings(cls, settings: object) -> "_DummyVectorIndexer":
            return cls(dimensions=int(getattr(settings, "vector_embedding_dimensions", 1536)))

    class _FakeRetrievalService:
        def __init__(self, *, settings: object, repository: object, vector_indexer: object) -> None:
            self.settings = settings
            self.repository = repository
            self.vector_indexer = vector_indexer

        def search_datasheets_by_technical_spec(
            self,
            *,
            technical_spec: str,
            product_type: str | None,
            supplier: str | None,
            min_score: float,
            top_k: int,
        ) -> DatasheetRetrievalResult:
            return DatasheetRetrievalResult(
                technical_spec=technical_spec,
                effective_technical_spec=technical_spec,
                product_type=product_type,
                requested_product_type=product_type,
                supplier=supplier,
                min_score=min_score,
                top_k=top_k,
                normalized_specs=[
                    {
                        "field_name": "query_storage_capacity_gb",
                        "display_label": "Storage Capacity",
                        "value": "12 TB",
                    }
                ],
                matches=[
                    SimpleNamespace(
                        vector_key="vec-storage-10tb",
                        product_type="Storage device",
                        supplier="ACME",
                        product_name="ACME HDD 10TB",
                        datasheet_url="https://example.com/storage-10tb.pdf",
                        score=0.93,
                    )
                ],
                datasheet_content_map={},
                datasheet_raw_text_map={},
                datasheet_structured_spec_map={},
                datasheet_normalized_spec_map={
                    "https://example.com/storage-10tb.pdf": [
                        {
                            "field_name": "storage_capacity_gb",
                            "display_label": "Storage Capacity",
                            "value": "10 TB",
                        },
                        {
                            "field_name": "interface_type",
                            "display_label": "Interface",
                            "value": "Serial ATA",
                        },
                    ]
                },
            )

    import src.ai.vector_index as vector_index_module
    import src.db.repository as repository_module
    import src.services.retrieval_service as retrieval_service_module

    monkeypatch.setattr(vector_index_module, "SimpleVectorIndexer", _DummyVectorIndexer)
    monkeypatch.setattr(repository_module, "TbmtHardwareRepository", _DummyRepository)
    monkeypatch.setattr(retrieval_service_module, "DatasheetRetrievalService", _FakeRetrievalService)

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        settings=SimpleNamespace(vector_embedding_dimensions=1536),
        session_factory=lambda: _DummySessionContext(),
    )
    handler._prefetch_live_datasheet_contents = lambda **kwargs: dict(kwargs["datasheet_content_map"])
    handler._resolve_datasheet_content = lambda **kwargs: ""

    captured_normalized_specs: list[list[dict[str, str]]] = []

    def _fake_build_datasheet_spec_text(**kwargs) -> str:
        captured_normalized_specs.append(list(kwargs.get("normalized_specs") or []))
        return "deduped storage specs"

    handler._build_datasheet_spec_text = _fake_build_datasheet_spec_text

    result = handler._search_datasheets_by_technical_spec(
        technical_spec="- Dung luong o cung: 10 TB",
        product_type="Storage device",
        supplier="ACME",
        min_score=0.1,
        top_k=3,
    )

    assert result["items"][0]["retrieval_spec_text"] == "deduped storage specs"
    assert captured_normalized_specs == [
        [
            {
                "field_name": "storage_capacity_gb",
                "display_label": "Storage Capacity",
                "value": "10 TB",
            },
            {
                "field_name": "interface_type",
                "display_label": "Interface",
                "value": "Serial ATA",
            },
        ]
    ]
