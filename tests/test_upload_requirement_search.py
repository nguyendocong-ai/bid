from __future__ import annotations

import time
from types import SimpleNamespace
from pathlib import Path

from src.db.repository import ProductVectorMatch
from src.services.retrieval_service import DatasheetRetrievalResult
from src.use_cases.upload_requirement_search import UploadRequirementSearchUseCase


def _normalized_entry(
    *,
    field_name: str,
    value: str,
    normalized_value: str | None = None,
    comparator: str = "exact",
    value_kind: str = "text",
    display_label: str | None = None,
    unit: str | None = None,
) -> dict[str, str]:
    payload = {
        "field_name": field_name,
        "display_label": display_label or field_name,
        "value": value,
        "normalized_value": normalized_value or value,
        "value_kind": value_kind,
        "comparator": comparator,
    }
    if unit is not None:
        payload["unit"] = unit
    return payload


def test_upload_requirement_search_orchestrates_parse_retrieve_and_match() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    captured_calls: list[dict[str, object]] = []

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        assert filename == "spec.pdf"
        return content.decode("utf-8")

    def fake_search_fn(**kwargs) -> DatasheetRetrievalResult:
        captured_calls.append(kwargs)
        return DatasheetRetrievalResult(
            technical_spec=kwargs["technical_spec"],
            effective_technical_spec=kwargs["technical_spec"],
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=list(kwargs["normalized_specs"]),
            matches=[
                ProductVectorMatch(
                    vector_key="vec-pass",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor 27",
                    datasheet_url="https://example.com/pass.pdf",
                    score=0.91,
                ),
                ProductVectorMatch(
                    vector_key="vec-fail",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor 24",
                    datasheet_url="https://example.com/fail.pdf",
                    score=0.95,
                ),
            ],
            datasheet_content_map={
                "https://example.com/pass.pdf": "Screen Size: 27 inch\nResolution: 3840 x 2160",
                "https://example.com/fail.pdf": "Screen Size: 24 inch\nResolution: 3840 x 2160",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={
                "https://example.com/pass.pdf": [
                    _normalized_entry(
                        field_name="screen_size_inch",
                        value="27 inch",
                        normalized_value="27",
                        comparator="numeric_exactish",
                        value_kind="number",
                        display_label="Screen Size",
                        unit="inch",
                    ),
                    _normalized_entry(
                        field_name="resolution",
                        value="3840 x 2160",
                        comparator="exact",
                        value_kind="enum",
                        display_label="Resolution",
                    ),
                    _normalized_entry(
                        field_name="brightness_nits",
                        value="400 nits",
                        normalized_value="400",
                        comparator="numeric_min",
                        value_kind="number",
                        display_label="Brightness",
                        unit="nits",
                    ),
                    _normalized_entry(
                        field_name="refresh_rate_hz",
                        value="75 Hz",
                        normalized_value="75",
                        comparator="numeric_min",
                        value_kind="number",
                        display_label="Refresh Rate",
                        unit="Hz",
                    ),
                ],
                "https://example.com/fail.pdf": [
                    _normalized_entry(
                        field_name="screen_size_inch",
                        value="24 inch",
                        normalized_value="24",
                        comparator="numeric_exactish",
                        value_kind="number",
                        display_label="Screen Size",
                        unit="inch",
                    ),
                    _normalized_entry(
                        field_name="resolution",
                        value="3840 x 2160",
                        comparator="exact",
                        value_kind="enum",
                        display_label="Resolution",
                    ),
                ],
            },
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=(
            "YEU CAU KY THUAT\n"
            "1 Man hinh giam sat 27 inch\n"
            "- Do phan giai: 3840 x 2160\n"
            "- Do sang: 350 nits\n"
            "- Tan so quet: 60 Hz\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
        supplier="ACME",
    )

    assert result.file_name == "spec.pdf"
    assert result.total_devices == 1
    assert result.total_items == 2
    assert result.product_type == "Monitor"
    assert len(result.requirement_blocks) == 1
    assert captured_calls
    assert captured_calls[0]["product_type"] == "Monitor"
    assert captured_calls[0]["supplier"] == "ACME"
    assert captured_calls[0]["normalized_specs"]

    device_row = result.device_rows[0]
    assert device_row["requirement_match_count"] == 1
    assert device_row["datasheets"][0]["url"] == "https://example.com/pass.pdf"
    assert device_row["datasheets"][0]["match"]["passed"] is True
    assert device_row["datasheets"][1]["match"]["passed"] is False
    assert any(
        item["status"] == "mismatched" and item["field"] == "screen_size_inch"
        for item in device_row["datasheets"][1]["match"]["details"]
    )


def test_upload_requirement_search_preserves_block_order_when_search_runs_in_parallel() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

    def fake_search_fn(**kwargs) -> DatasheetRetrievalResult:
        technical_spec = str(kwargs["technical_spec"])
        if "32 inch" in technical_spec:
            time.sleep(0.01)
        else:
            time.sleep(0.05)
        return DatasheetRetrievalResult(
            technical_spec=technical_spec,
            effective_technical_spec=technical_spec,
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=list(kwargs["normalized_specs"]),
            matches=[],
            datasheet_content_map={},
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="multi.pdf",
        content=(
            "1 Man hinh 27 inch\n"
            "- Do phan giai: 1920 x 1080\n"
            "2 Man hinh 32 inch\n"
            "- Do phan giai: 3840 x 2160\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
    )

    assert [row["index"] for row in result.device_rows] == [1, 2]
    assert [block["index"] for block in result.requirement_blocks] == [1, 2]
    assert result.total_devices == 2
    assert result.total_items == 0


def test_upload_requirement_search_pdf_extractor_enables_optional_pdfplumber(monkeypatch, tmp_path) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def extract_text(self, file_path: Path) -> str:
            captured["file_path"] = file_path
            return "spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    extracted = use_case._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
    )

    assert extracted == "spec text"
    assert captured["enable_ocr_fallback"] is True
    assert captured["pdf_extraction_strategy"] == "auto"
    assert captured["try_pdfplumber_pdf"] is True
    assert captured["try_docling_pdf"] is False


def test_upload_requirement_search_pdf_extractor_supports_docling_backend(monkeypatch, tmp_path) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def extract_text(self, file_path: Path) -> str:
            captured["file_path"] = file_path
            return "docling spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    extracted = use_case._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="docling",
    )

    assert extracted == "docling spec text"
    assert captured["enable_ocr_fallback"] is True
    assert captured["pdf_extraction_strategy"] == "auto"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is True


def test_upload_requirement_search_pdf_extractor_supports_procurement_backend(monkeypatch, tmp_path) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def extract_text(self, file_path: Path) -> str:
            captured["file_path"] = file_path
            return "procurement spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    extracted = use_case._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="procurement",
    )

    assert extracted == "procurement spec text"
    assert captured["try_procurement_table_pdf"] is True
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is False


def test_upload_requirement_search_pdf_extractor_supports_hybrid_backend(monkeypatch, tmp_path) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
    )
    captured: dict[str, object] = {}

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def extract_text(self, file_path: Path) -> str:
            captured["file_path"] = file_path
            return "hybrid spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    extracted = use_case._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="hybrid",
    )

    assert extracted == "hybrid spec text"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is True
    assert captured["try_surya_pdf"] is True


def test_upload_requirement_search_prefers_better_evidence_quality_before_vector_score() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

    def fake_search_fn(**kwargs) -> DatasheetRetrievalResult:
        return DatasheetRetrievalResult(
            technical_spec=kwargs["technical_spec"],
            effective_technical_spec=kwargs["technical_spec"],
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=list(kwargs["normalized_specs"]),
            matches=[
                ProductVectorMatch(
                    vector_key="vec-weak",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor Weak Evidence",
                    datasheet_url="https://example.com/weak.pdf",
                    score=0.97,
                ),
                ProductVectorMatch(
                    vector_key="vec-strong",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor Strong Evidence",
                    datasheet_url="https://example.com/strong.pdf",
                    score=0.91,
                ),
            ],
            datasheet_content_map={
                "https://example.com/weak.pdf": "Brightness 400 nits",
                "https://example.com/strong.pdf": "Brightness 400 nits",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={
                "https://example.com/weak.pdf": [
                    {
                        "field_name": "brightness_nits",
                        "value": "400 nits",
                        "normalized_value": "400",
                    }
                ],
                "https://example.com/strong.pdf": [
                    {
                        "field_name": "brightness_nits",
                        "display_label": "Brightness",
                        "source_label": "Panel specification",
                        "value": "400 nits",
                        "normalized_value": "400",
                        "unit": "nits",
                    }
                ],
            },
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=(
            "YEU CAU KY THUAT\n"
            "1 Man hinh 27 inch\n"
            "- Do sang: 350 nits\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["url"] for item in datasheets] == [
        "https://example.com/strong.pdf",
        "https://example.com/weak.pdf",
    ]
    assert datasheets[0]["match"]["evidence_quality"] > datasheets[1]["match"]["evidence_quality"]
    assert datasheets[0]["score"] < datasheets[1]["score"]


def test_upload_requirement_search_sanitizes_fragment_like_product_names() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

    def fake_search_fn(**kwargs) -> DatasheetRetrievalResult:
        return DatasheetRetrievalResult(
            technical_spec=kwargs["technical_spec"],
            effective_technical_spec=kwargs["technical_spec"],
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=list(kwargs["normalized_specs"]),
            matches=[
                ProductVectorMatch(
                    vector_key="vec-fragment-1",
                    product_type="Network switch",
                    supplier="ACME",
                    product_name="kg Gia treo",
                    datasheet_url="https://example.com/frag1.pdf",
                    score=0.91,
                ),
                ProductVectorMatch(
                    vector_key="vec-fragment-2",
                    product_type="Server",
                    supplier="ACME",
                    product_name="Gen1 ports (2 ports at mid-board, 2 at back panel)",
                    datasheet_url="https://example.com/frag2.pdf",
                    score=0.90,
                ),
            ],
            datasheet_content_map={
                "https://example.com/frag1.pdf": "datasheet_spec: Mounting accessory",
                "https://example.com/frag2.pdf": "datasheet_spec: Internal expansion layout",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=("1 Bo chuyen mach\n- Cong: 24\n").encode("utf-8"),
        requested_product_type="Network switch",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert datasheets[0]["product_name"] == ""
    assert datasheets[1]["product_name"] == ""
