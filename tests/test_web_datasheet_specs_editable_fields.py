from __future__ import annotations

from http import HTTPStatus
from types import SimpleNamespace

from src.web.server import TbmtRequestHandler


class _DummySessionContext:
    def __enter__(self):
        return object()

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeLogger:
    def warning(self, message: str, *, extra: dict | None = None) -> None:
        pass


def test_datasheet_specs_merges_auto_detected_editable_fields_for_dahua(monkeypatch) -> None:
    url = "https://example.com/dahua-camera.pdf"

    class _FakeRepository:
        def __init__(self, _session):
            pass

        def _normalize_datasheet_url(self, value: str) -> str:
            return value.strip().lower().rstrip("/")

        def get_effective_datasheet_normalized_spec_map(self, _urls):
            return {
                url: {
                    "resolution": {
                        "field_name": "resolution",
                        "display_label": "Resolution",
                        "value": "2688 x 1520",
                        "normalized_value": "2688 x 1520",
                    }
                }
            }

        def get_datasheet_spec_override_map(self, _urls):
            return {}

        def list_datasheet_pdf_exports(self, _url):
            return []

        def get_datasheet_metadata_map(self, _urls):
            return {
                url: {
                    "supplier": "Dahua Technology",
                    "product_name": "Dahua DH-IPC-HFW1230S-S5",
                }
            }

        def get_datasheet_content_map(self, _urls, max_chars=600):
            return {url: "datasheet_spec: Video Compression: H.265; H.264"}

        def get_datasheet_raw_text_map(self, _urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, _urls):
            return {
                url: [
                    {
                        "label": "Video Compression",
                        "value": "H.265; H.264",
                        "normalized_label": "video_compression",
                    }
                ]
            }

    monkeypatch.setattr("src.db.repository.TbmtHardwareRepository", _FakeRepository)

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        session_factory=lambda: _DummySessionContext(),
        settings=SimpleNamespace(
            datasheet_spec_editing_enabled=True,
            datasheet_pdf_export_enabled=False,
        ),
        logger=_FakeLogger(),
    )
    captured = {}
    handler._send_json = lambda status, payload: captured.update(status=status, payload=payload)

    handler._serve_datasheet_specs(f"url={url}")

    assert captured["status"] == HTTPStatus.OK
    payload = captured["payload"]
    assert payload["editable"] is True
    assert payload["pdf_edit_mode"] == "none"
    assert payload["pdf_anchor_ui_enabled"] is False
    assert payload["detection"]["is_dahua"] is True
    assert payload["effective_specs"]["resolution"]["value"] == "2688 x 1520"
    assert payload["effective_specs"]["video_compression"]["old_value"] == "H.265; H.264"


def test_datasheet_specs_marks_template_mode_when_template_export_enabled(monkeypatch) -> None:
    url = "https://example.com/dahua-camera.pdf"

    class _FakeRepository:
        def __init__(self, _session):
            pass

        def _normalize_datasheet_url(self, value: str) -> str:
            return value.strip().lower().rstrip("/")

        def get_effective_datasheet_normalized_spec_map(self, _urls):
            return {url: {}}

        def get_datasheet_spec_override_map(self, _urls):
            return {}

        def list_datasheet_pdf_exports(self, _url):
            return []

        def get_datasheet_metadata_map(self, _urls):
            return {url: {"supplier": "Dahua", "product_name": "Dahua DH-IPC-HFW1230S-S5"}}

        def get_datasheet_content_map(self, _urls, max_chars=600):
            return {url: "Dahua datasheet"}

        def get_datasheet_raw_text_map(self, _urls, max_chars=12000):
            return {}

        def get_datasheet_structured_spec_map(self, _urls):
            return {}

    monkeypatch.setattr("src.db.repository.TbmtHardwareRepository", _FakeRepository)

    handler = object.__new__(TbmtRequestHandler)
    handler.server = SimpleNamespace(
        session_factory=lambda: _DummySessionContext(),
        settings=SimpleNamespace(
            datasheet_spec_editing_enabled=True,
            datasheet_pdf_export_enabled=True,
            mineru_datasheet_template_export_enabled=True,
            dahua_datasheet_template_export_enabled=True,
        ),
        logger=_FakeLogger(),
    )
    captured = {}
    handler._send_json = lambda status, payload: captured.update(status=status, payload=payload)
    handler._extract_pdf_text_for_editable_specs = lambda _pdf_bytes: ""

    class _FakePdfExportService:
        def __init__(self, *, settings, repository, logger):
            pass

        def _fetch_original_pdf(self, _url):
            return None

    monkeypatch.setattr("src.services.datasheet_pdf_export.DatasheetPdfExportService", _FakePdfExportService)

    handler._serve_datasheet_specs(f"url={url}")

    assert captured["status"] == HTTPStatus.OK
    assert captured["payload"]["pdf_edit_mode"] == "template"
    assert captured["payload"]["pdf_anchor_ui_enabled"] is False
