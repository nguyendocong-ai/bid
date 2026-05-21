from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from pathlib import Path

import pytest

from src.db.repository import ProductVectorMatch
from src.files.structured_document import StructuredDocument, StructuredRow
from src.services.requirement_parser import ParsedRequirementBlock, RequirementParseResult
from src.services.requirement_schema import RequirementSchema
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


def _parsed_block(
    *,
    index: int,
    label: str,
    product_type: str,
    technical_spec_text: str,
    display_technical_spec_text: str | None = None,
) -> ParsedRequirementBlock:
    return ParsedRequirementBlock(
        index=index,
        label=label,
        product_type=product_type,
        technical_spec_text=technical_spec_text,
        display_technical_spec_text=display_technical_spec_text or technical_spec_text,
        normalized_specs=(),
        schema=RequirementSchema(request_id=f"req-{index}", device_type=product_type, confidence=0.9),
    )


def _parse_result(
    *,
    request_id: str,
    raw_text: str,
    technical_spec_text: str,
    display_technical_spec_text: str,
    product_type: str,
    blocks: tuple[ParsedRequirementBlock, ...],
    confidence: float = 0.9,
) -> RequirementParseResult:
    return RequirementParseResult(
        request_id=request_id,
        raw_text=raw_text,
        technical_spec_text=technical_spec_text,
        display_technical_spec_text=display_technical_spec_text,
        product_type=product_type,
        source_file=None,
        confidence=confidence,
        blocks=blocks,
    )


def _empty_retrieval_result(**kwargs) -> DatasheetRetrievalResult:
    return DatasheetRetrievalResult(
        technical_spec=kwargs["technical_spec"],
        effective_technical_spec=kwargs["technical_spec"],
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


def test_upload_requirement_search_builds_hybrid_parser_when_local_and_openrouter_enabled() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
        llm_ollama_enabled=True,
        ollama_model="qwen2.5:7b",
        ollama_base_url="http://127.0.0.1:11435",
        ollama_timeout_seconds=30,
        ollama_max_tokens=256,
        ollama_num_ctx=2048,
        llm_ollama_allowed_fields=("resolution", "screen_size_inch", "focal_length_mm", "port_count", "dimensions"),
        llm_openrouter_enabled=True,
        openrouter_api_key="or-key",
        openrouter_model="openai/gpt-oss-120b:free",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_site_url=None,
        openrouter_app_name="TBMT",
        openrouter_timeout_seconds=45,
        openrouter_max_tokens=1024,
        openrouter_enable_response_healing=True,
        llm_fallback_min_confidence=0.6,
    )

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    parser = use_case._parser
    assert getattr(parser, "_llm_parser") is not None
    assert getattr(parser, "_llm_secondary_parser") is not None
    assert getattr(parser, "_llm_enrichment_missing_info_only") is True
    assert getattr(parser, "_secondary_llm_enrichment_missing_info_only") is True
    primary_parser = getattr(parser, "_llm_parser")
    secondary_parser = getattr(parser, "_llm_secondary_parser")
    assert getattr(getattr(primary_parser, "_llm_client"), "_model") == "qwen2.5:7b"
    assert getattr(primary_parser, "_allowed_existing_block_fields") == (
        "resolution",
        "screen_size_inch",
        "focal_length_mm",
        "port_count",
        "dimensions",
    )
    assert getattr(getattr(secondary_parser, "_llm_client"), "_model") == "openai/gpt-oss-120b:free"


def test_upload_requirement_search_uses_codex_as_remote_parser_when_enabled(tmp_path: Path) -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
        llm_ollama_enabled=True,
        ollama_model="qwen2.5:7b",
        ollama_base_url="http://127.0.0.1:11435",
        ollama_timeout_seconds=30,
        ollama_max_tokens=256,
        ollama_num_ctx=2048,
        llm_ollama_allowed_fields=("resolution", "screen_size_inch"),
        llm_codex_enabled=True,
        codex_command="codex",
        codex_model="gpt-5.2",
        codex_cwd=str(tmp_path),
        codex_sandbox="read-only",
        codex_timeout_seconds=120,
        codex_max_existing_blocks_per_call=2,
        codex_max_failed_existing_block_chunks=1,
        llm_openrouter_enabled=True,
        openrouter_api_key="or-key",
        llm_fallback_min_confidence=0.6,
    )

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    parser = use_case._parser
    primary_parser = getattr(parser, "_llm_parser")
    secondary_parser = getattr(parser, "_llm_secondary_parser")
    assert getattr(getattr(primary_parser, "_llm_client"), "_model") == "qwen2.5:7b"
    secondary_client = getattr(secondary_parser, "_llm_client")
    assert getattr(secondary_client, "_command") == "codex"
    assert getattr(secondary_client, "_model") == "gpt-5.2"
    assert getattr(secondary_client, "_cwd") == tmp_path.resolve()
    assert getattr(secondary_parser, "_max_existing_blocks_per_call") == 2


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


def test_upload_requirement_search_extract_only_skips_retrieval() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        assert filename == "spec.pdf"
        return content.decode("utf-8")

    def fail_search_fn(**_kwargs) -> DatasheetRetrievalResult:
        raise AssertionError("extract_only must not call datasheet retrieval")

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fail_search_fn,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=(
            "YEU CAU KY THUAT\n"
            "1 Man hinh giam sat 27 inch\n"
            "- Do phan giai: 3840 x 2160\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
        extract_only=True,
    )

    assert result.total_devices == 1
    assert result.total_items == 0
    assert result.items == ()
    assert result.device_rows[0]["device_name"] == "Man hinh giam sat 27 inch"
    assert result.device_rows[0]["datasheets"] == []
    assert result.device_rows[0]["extract_only"] is True


def test_upload_requirement_search_uses_camera_should_have_to_break_ties() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        assert filename == "camera.pdf"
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
                    vector_key="vec-hard-only",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera Basic",
                    datasheet_url="https://example.com/camera-hard-only.pdf",
                    score=0.96,
                ),
                ProductVectorMatch(
                    vector_key="vec-hard-plus-soft",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera PoE IP67",
                    datasheet_url="https://example.com/camera-hard-plus-soft.pdf",
                    score=0.92,
                ),
            ],
            datasheet_content_map={},
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={
                "https://example.com/camera-hard-only.pdf": [
                    _normalized_entry(
                        field_name="resolution",
                        value="4 MP",
                        normalized_value="4 MP",
                        comparator="exact",
                        value_kind="enum",
                        display_label="Resolution",
                    ),
                    _normalized_entry(
                        field_name="sensor_format",
                        value='1/2.9"',
                        normalized_value='1/2.9"',
                        comparator="exact",
                        value_kind="enum",
                        display_label="Image Sensor",
                    ),
                    _normalized_entry(
                        field_name="focal_length_mm",
                        value="3.6 mm",
                        normalized_value="3.6",
                        comparator="numeric_exactish",
                        value_kind="number",
                        display_label="Focal Length",
                        unit="mm",
                    ),
                    _normalized_entry(
                        field_name="ir_range_m",
                        value="50 m",
                        normalized_value="50",
                        comparator="numeric_min",
                        value_kind="number",
                        display_label="IR Range",
                        unit="m",
                    ),
                ],
                "https://example.com/camera-hard-plus-soft.pdf": [
                    _normalized_entry(
                        field_name="resolution",
                        value="4 MP",
                        normalized_value="4 MP",
                        comparator="exact",
                        value_kind="enum",
                        display_label="Resolution",
                    ),
                    _normalized_entry(
                        field_name="sensor_format",
                        value='1/2.9"',
                        normalized_value='1/2.9"',
                        comparator="exact",
                        value_kind="enum",
                        display_label="Image Sensor",
                    ),
                    _normalized_entry(
                        field_name="focal_length_mm",
                        value="3.6 mm",
                        normalized_value="3.6",
                        comparator="numeric_exactish",
                        value_kind="number",
                        display_label="Focal Length",
                        unit="mm",
                    ),
                    _normalized_entry(
                        field_name="ir_range_m",
                        value="50 m",
                        normalized_value="50",
                        comparator="numeric_min",
                        value_kind="number",
                        display_label="IR Range",
                        unit="m",
                    ),
                    _normalized_entry(
                        field_name="poe_support",
                        value="Yes",
                        normalized_value="true",
                        comparator="exact",
                        value_kind="boolean",
                        display_label="PoE",
                    ),
                    _normalized_entry(
                        field_name="protection_rating",
                        value="IP67",
                        normalized_value="IP67",
                        comparator="exact",
                        value_kind="enum",
                        display_label="Protection",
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
        filename="camera.pdf",
        content=(
            "1 Camera giam sat\n"
            "- Do phan giai 4MP @1/2.9\" CMOS cam bien hinh anh\n"
            "- Tieu cu: 3.6mm\n"
            "- Tam nhin ban dem: 50m hong ngoai\n"
            "- 12VDC, PoE\n"
            "- Kim loai, IP67\n"
        ).encode("utf-8"),
        requested_product_type="Camera",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert datasheets[0]["url"] == "https://example.com/camera-hard-plus-soft.pdf"
    assert datasheets[0]["match"]["matched_constraints"] == 4
    assert datasheets[0]["match"]["soft_score"] == 0.9
    assert datasheets[1]["url"] == "https://example.com/camera-hard-only.pdf"
    assert datasheets[1]["match"]["matched_constraints"] == 4
    assert datasheets[1]["match"]["soft_score"] == 0.0


def test_upload_requirement_search_drops_zero_match_and_image_candidates_when_positive_matches_exist() -> None:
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
                    vector_key="vec-pass",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor 27",
                    datasheet_url="https://example.com/pass.pdf",
                    score=0.91,
                ),
                ProductVectorMatch(
                    vector_key="vec-image",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor hero image",
                    datasheet_url="https://example.com/hero.png",
                    score=0.98,
                ),
                ProductVectorMatch(
                    vector_key="vec-zero",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor brochure",
                    datasheet_url="https://example.com/zero.pdf",
                    score=0.96,
                ),
                ProductVectorMatch(
                    vector_key="vec-partial",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor 24",
                    datasheet_url="https://example.com/partial.pdf",
                    score=0.95,
                ),
            ],
            datasheet_content_map={
                "https://example.com/pass.pdf": "Screen Size: 27 inch\nResolution: 3840 x 2160",
                "https://example.com/hero.png": "",
                "https://example.com/zero.pdf": "Generic monitor brochure",
                "https://example.com/partial.pdf": "Screen Size: 24 inch\nResolution: 3840 x 2160",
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
                ],
                "https://example.com/partial.pdf": [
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

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["url"] for item in datasheets] == [
        "https://example.com/pass.pdf",
        "https://example.com/partial.pdf",
    ]
    assert all(int(item["match"]["matched_constraints"]) > 0 for item in datasheets)


def test_upload_requirement_search_keeps_zero_match_candidates_when_no_positive_match_exists() -> None:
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
                    vector_key="vec-zero-a",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor Brochure A",
                    datasheet_url="https://example.com/zero-a.pdf",
                    score=0.91,
                ),
                ProductVectorMatch(
                    vector_key="vec-zero-b",
                    product_type="Monitor",
                    supplier="ACME",
                    product_name="ACME Monitor Brochure B",
                    datasheet_url="https://example.com/zero-b.pdf",
                    score=0.90,
                ),
            ],
            datasheet_content_map={
                "https://example.com/zero-a.pdf": "Generic brochure A",
                "https://example.com/zero-b.pdf": "Generic brochure B",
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
        content=(
            "YEU CAU KY THUAT\n"
            "1 Man hinh giam sat 27 inch\n"
            "- Do phan giai: 3840 x 2160\n"
            "- Do sang: 350 nits\n"
        ).encode("utf-8"),
        requested_product_type="Monitor",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["url"] for item in datasheets] == [
        "https://example.com/zero-a.pdf",
        "https://example.com/zero-b.pdf",
    ]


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


def test_upload_requirement_search_builds_final_spec_texts_in_parallel(monkeypatch) -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=3,
        upload_requirement_block_max_workers=1,
        upload_requirement_final_spec_max_workers=3,
    )
    active = 0
    max_active = 0
    lock = threading.Lock()

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            return _parse_result(
                request_id=kwargs["request_id"],
                raw_text=raw_text,
                technical_spec_text=raw_text,
                display_technical_spec_text=raw_text,
                product_type="Monitor",
                blocks=(
                    _parsed_block(
                        index=1,
                        label="Monitor",
                        product_type="Monitor",
                        technical_spec_text="Do phan giai: 4K",
                    ),
                ),
                confidence=0.9,
            )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

    def fake_search_fn(**kwargs) -> DatasheetRetrievalResult:
        matches = [
            ProductVectorMatch(
                vector_key=f"vec-{index}",
                product_type="Monitor",
                supplier="ACME",
                product_name=f"Monitor {index}",
                datasheet_url=f"https://example.com/monitor-{index}.pdf",
                score=1.0 - index / 10,
            )
            for index in range(1, 4)
        ]
        return DatasheetRetrievalResult(
            technical_spec=kwargs["technical_spec"],
            effective_technical_spec=kwargs["technical_spec"],
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=list(kwargs["normalized_specs"]),
            matches=matches,
            datasheet_content_map={
                f"https://example.com/monitor-{index}.pdf": f"content {index}"
                for index in range(1, 4)
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        )

    def fake_build_candidate_datasheet_spec_text(**kwargs) -> str:
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        try:
            time.sleep(0.05)
            return f"built {kwargs['datasheet_content']}"
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(
        "src.use_cases.upload_requirement_search.build_candidate_datasheet_spec_text",
        fake_build_candidate_datasheet_spec_text,
    )
    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        parser=_FakeParser(),
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(filename="spec.pdf", content=b"1 Monitor\n- 4K")

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["datasheet_spec_text"] for item in datasheets] == [
        "built content 1",
        "built content 2",
        "built content 3",
    ]
    assert max_active > 1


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
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is True
    assert captured["try_surya_pdf"] is False
    assert captured["try_pdftotext_layout_pdf"] is True
    assert captured["try_opendataloader_pdf"] is False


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


def test_upload_requirement_search_pdf_extractor_supports_opendataloader_backend(monkeypatch, tmp_path) -> None:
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
            return "opendataloader spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    extracted = use_case._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="opendataloader",
    )

    assert extracted == "opendataloader spec text"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_docling_pdf"] is False
    assert captured["try_opendataloader_pdf"] is True


def test_upload_requirement_search_pdf_extractor_supports_mineru_backend(monkeypatch, tmp_path) -> None:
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
            return "mineru spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    extracted = use_case._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="mineru",
    )

    assert extracted == "mineru spec text"
    assert captured["try_docling_pdf"] is False
    assert captured["try_mineru_pdf"] is True
    assert captured["try_opendataloader_pdf"] is False


def test_upload_requirement_search_pdf_extractor_supports_camelot_backend(monkeypatch, tmp_path) -> None:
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
            return "camelot spec text"

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    extracted = use_case._extract_uploaded_file_text(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="camelot",
    )

    assert extracted == "camelot spec text"
    assert captured["try_pdfplumber_pdf"] is False
    assert captured["try_camelot_pdf"] is True
    assert captured["try_docling_pdf"] is False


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
    assert captured["try_pdfplumber_pdf"] is True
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
    assert captured["try_surya_pdf"] is False


def test_upload_requirement_search_runs_hybrid_pdf_candidates_in_parallel(monkeypatch, tmp_path) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
        upload_pdf_candidate_parallel_enabled=True,
    )
    candidate_backends = {
        "pypdf",
        "pdftotext_layout",
        "pdfplumber",
        "procurement",
        "camelot",
        "docling",
        "opendataloader",
    }
    barrier = threading.Barrier(len(candidate_backends))
    lock = threading.Lock()
    started_backends: list[str] = []

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            strict_backend = str(kwargs.get("strict_pdf_backend") or "").strip()
            if strict_backend:
                self.backend = strict_backend
            elif kwargs.get("try_camelot_pdf"):
                self.backend = "camelot"
            elif kwargs.get("try_procurement_table_pdf"):
                self.backend = "procurement"
            elif kwargs.get("try_pdfplumber_pdf"):
                self.backend = "pdfplumber"
            elif kwargs.get("try_docling_pdf"):
                self.backend = "docling"
            elif kwargs.get("try_opendataloader_pdf"):
                self.backend = "opendataloader"
            elif kwargs.get("try_pdftotext_layout_pdf"):
                self.backend = "pdftotext_layout"
            else:
                self.backend = "pypdf"
            self.last_extraction_details: dict[str, object] = {}
            self.last_structured_document = None

        def extract_text(self, file_path: Path) -> str:
            text = f"1 {self.backend} device\n- Do phan giai: 4MP"
            with lock:
                started_backends.append(self.backend)
            barrier.wait(timeout=1.0)
            self.last_extraction_details = {
                "used_backend": self.backend,
                "attempted_backends": [self.backend],
                "backend_failures": {},
                "text_length": len(text),
            }
            return text

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            backend = raw_text.split()[1]
            return _parse_result(
                request_id=kwargs["request_id"],
                raw_text=raw_text,
                technical_spec_text=raw_text,
                display_technical_spec_text=raw_text,
                product_type="Camera",
                blocks=(
                    _parsed_block(
                        index=1,
                        label=f"{backend} device",
                        product_type="Camera",
                        technical_spec_text="Do phan giai: 4MP",
                    ),
                ),
                confidence=0.9,
            )

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)
    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        search_fn=_empty_retrieval_result,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="hybrid",
    )

    assert set(started_backends) == candidate_backends
    assert result.raw_text.startswith("1 pypdf device")
    metadata = getattr(use_case, "_last_upload_extract_metadata", {})
    assert metadata["attempted_backends"] == [
        "pypdf",
        "pdftotext_layout",
        "pdfplumber",
        "procurement",
        "camelot",
        "docling",
        "opendataloader",
    ]
    assert metadata["backend_selection_mode"] == "score_and_pick"


def test_upload_requirement_search_shares_ocr_cache_across_hybrid_pdf_candidates(monkeypatch, tmp_path) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=3,
        upload_pdf_candidate_parallel_enabled=True,
    )
    ocr_calls = 0
    ocr_lock = threading.Lock()
    cache_keys: list[str | None] = []

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            self.ocr_cache = kwargs.get("ocr_cache")
            self.ocr_cache_key = kwargs.get("ocr_cache_key")
            cache_keys.append(self.ocr_cache_key)
            self.last_extraction_details: dict[str, object] = {}
            self.last_structured_document = None

        def extract_text(self, _file_path: Path) -> str:
            from src.files.extractor import OcrExtractionResult

            def run_ocr() -> OcrExtractionResult:
                nonlocal ocr_calls
                with ocr_lock:
                    ocr_calls += 1
                time.sleep(0.02)
                return OcrExtractionResult(text="1 Camera\n- Do phan giai: 4MP", structured_document=None)

            result = self.ocr_cache.get_or_extract(key=self.ocr_cache_key, extract_fn=run_ocr)
            self.last_extraction_details = {
                "used_backend": "ocr",
                "attempted_backends": ["pypdf", "ocr"],
                "backend_failures": {},
                "text_length": len(result.text),
            }
            return result.text

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            return _parse_result(
                request_id=kwargs["request_id"],
                raw_text=raw_text,
                technical_spec_text=raw_text,
                display_technical_spec_text=raw_text,
                product_type="Camera",
                blocks=(
                    _parsed_block(
                        index=1,
                        label="Camera",
                        product_type="Camera",
                        technical_spec_text="Do phan giai: 4MP",
                    ),
                ),
                confidence=0.9,
            )

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)
    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        search_fn=_empty_retrieval_result,
    )

    result = use_case.execute(filename="scan.pdf", content=b"%PDF-1.7 scan", pdf_backend="hybrid")

    assert result.total_devices == 1
    assert ocr_calls == 1
    assert len(cache_keys) == 7
    assert len(set(cache_keys)) == 1


def test_upload_requirement_search_keeps_successful_parallel_pdf_candidate_when_one_backend_fails(
    monkeypatch,
    tmp_path,
) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
        upload_pdf_candidate_parallel_enabled=True,
    )
    started_backends: list[str] = []

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            strict_backend = str(kwargs.get("strict_pdf_backend") or "").strip()
            if strict_backend:
                self.backend = strict_backend
            elif kwargs.get("try_camelot_pdf"):
                self.backend = "camelot"
            elif kwargs.get("try_procurement_table_pdf"):
                self.backend = "procurement"
            elif kwargs.get("try_pdfplumber_pdf"):
                self.backend = "pdfplumber"
            elif kwargs.get("try_docling_pdf"):
                self.backend = "docling"
            elif kwargs.get("try_opendataloader_pdf"):
                self.backend = "opendataloader"
            elif kwargs.get("try_pdftotext_layout_pdf"):
                self.backend = "pdftotext_layout"
            else:
                self.backend = "pypdf"
            self.last_extraction_details: dict[str, object] = {}
            self.last_structured_document = None

        def extract_text(self, file_path: Path) -> str:
            started_backends.append(self.backend)
            if self.backend == "pdftotext_layout":
                raise RuntimeError("deadlock detected by _ModuleLock('pypdf._utils')")
            text = f"1 {self.backend} device\n- Do phan giai: 4MP"
            if self.backend == "procurement":
                text += "\n\n2 procurement device 2\n- Ong kinh: 2.8mm"
            self.last_extraction_details = {
                "used_backend": self.backend,
                "attempted_backends": [self.backend],
                "backend_failures": {},
                "text_length": len(text),
            }
            return text

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            backend = raw_text.split()[1]
            blocks = [
                _parsed_block(
                    index=1,
                    label=f"{backend} device",
                    product_type="Camera",
                    technical_spec_text="Do phan giai: 4MP",
                )
            ]
            if backend == "procurement":
                blocks.append(
                    _parsed_block(
                        index=2,
                        label="procurement device 2",
                        product_type="Camera",
                        technical_spec_text="Ong kinh: 2.8mm",
                    )
                )
            return _parse_result(
                request_id=kwargs["request_id"],
                raw_text=raw_text,
                technical_spec_text=raw_text,
                display_technical_spec_text=raw_text,
                product_type="Camera",
                blocks=tuple(blocks),
                confidence=0.9,
            )

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)
    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        search_fn=_empty_retrieval_result,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="hybrid",
    )

    assert set(started_backends) == {
        "pypdf",
        "pdftotext_layout",
        "pdfplumber",
        "procurement",
        "camelot",
        "docling",
        "opendataloader",
    }
    assert result.raw_text.startswith("1 procurement device")
    metadata = getattr(use_case, "_last_upload_extract_metadata", {})
    assert metadata["used_backend"] == "procurement"
    assert metadata["selected_backend"] == "procurement"
    assert metadata["evaluated_backends"] == [
        "pypdf",
        "pdftotext_layout",
        "pdfplumber",
        "procurement",
        "camelot",
        "docling",
        "opendataloader",
    ]
    assert "deadlock detected" in metadata["backend_failures"]["pdftotext_layout"]


def test_upload_requirement_search_pdf_extractor_raises_clear_error_for_scan_pdf_without_ocr(
    monkeypatch,
    tmp_path,
) -> None:
    settings = SimpleNamespace(
        download_dir=tmp_path,
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
    )

    class _FakeExtractor:
        def __init__(self, **kwargs) -> None:
            self.last_extraction_details = {
                "used_backend": None,
                "attempted_backends": ["opendataloader", "pypdf", "ocr"],
                "backend_failures": {"ocr": "OCR is unavailable"},
                "text_length": 0,
            }

        def extract_text(self, file_path: Path) -> str:
            return ""

    monkeypatch.setattr("src.files.extractor.DocumentTextExtractor", _FakeExtractor)

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    with pytest.raises(ValueError, match="image-only/scanned.*OCR is unavailable"):
        use_case._extract_uploaded_file_text(
            filename="scan.pdf",
            content=b"%PDF-1.7 fake",
            pdf_backend="opendataloader",
        )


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


def test_upload_requirement_search_prioritizes_dahua_datasheets_in_returned_results() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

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
                    vector_key="vec-acme",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera 4MP",
                    datasheet_url="https://example.com/acme-camera.pdf",
                    score=0.99,
                ),
                ProductVectorMatch(
                    vector_key="vec-dahua",
                    product_type="Camera",
                    supplier="Dahua Technology",
                    product_name="Dahua DH-IPC-HFW1230S-S5 Camera",
                    datasheet_url="https://example.com/dahua-camera.pdf",
                    score=0.55,
                ),
            ],
            datasheet_content_map={
                "https://example.com/acme-camera.pdf": "IP camera 4MP PoE",
                "https://example.com/dahua-camera.pdf": "Dahua Technology IP camera 4MP PoE",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        search_fn=fake_search_fn,
        persist_audit=False,
    )

    result = use_case._search_requirement_block(
        block=_parsed_block(
            index=1,
            label="Camera IP",
            product_type="Camera",
            technical_spec_text="Camera IP 4MP PoE",
        ),
        supplier=None,
        min_score=0.12,
        top_k=2,
    )

    assert [item["supplier"] for item in result["device_row"]["datasheets"]] == [
        "Dahua Technology",
        "ACME",
    ]


def test_upload_requirement_search_does_not_prioritize_non_pdf_dahua_sources() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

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
                    vector_key="vec-acme",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera 4MP",
                    datasheet_url="https://example.com/acme-camera.pdf",
                    score=0.99,
                ),
                ProductVectorMatch(
                    vector_key="vec-dahua-html",
                    product_type="Camera",
                    supplier="Dahua Technology",
                    product_name="Dahua DH-IPC-HFW1230S-S5 Camera",
                    datasheet_url="https://example.com/dahua-camera.html",
                    score=0.55,
                ),
            ],
            datasheet_content_map={
                "https://example.com/acme-camera.pdf": "IP camera 4MP PoE",
                "https://example.com/dahua-camera.html": "Dahua Technology IP camera 4MP PoE",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        search_fn=fake_search_fn,
        persist_audit=False,
    )

    result = use_case._search_requirement_block(
        block=_parsed_block(
            index=1,
            label="Camera IP",
            product_type="Camera",
            technical_spec_text="Camera IP 4MP PoE",
        ),
        supplier=None,
        min_score=0.12,
        top_k=2,
    )

    assert [item["url"] for item in result["device_row"]["datasheets"]] == [
        "https://example.com/acme-camera.pdf",
        "https://example.com/dahua-camera.html",
    ]


def test_upload_requirement_search_recomputes_video_recorder_channels_from_structured_specs() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    captured_calls: list[dict[str, object]] = []

    def fake_extract_text(*, filename: str, content: bytes) -> str:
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
                    vector_key="vec-64",
                    product_type="Storage device",
                    supplier="ACME",
                    product_name="Recorder 64ch",
                    datasheet_url="https://example.com/64.pdf",
                    score=0.91,
                ),
                ProductVectorMatch(
                    vector_key="vec-16",
                    product_type="Storage device",
                    supplier="ACME",
                    product_name="Recorder 16ch",
                    datasheet_url="https://example.com/16.pdf",
                    score=0.95,
                ),
            ],
            datasheet_content_map={
                "https://example.com/64.pdf": "Network video recorder\n64-ch IP video input\nRAID levels: 0, 1, 5, 6, 10",
                "https://example.com/16.pdf": "Network video recorder\n16-ch IP video input\nRAID levels: 0, 1, 5, 6, 10",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={
                "https://example.com/64.pdf": [
                    {"label": "Video input channels", "value": "64 channels", "normalized_label": "video_input_channels"},
                    {"label": "RAID levels", "value": "0, 1, 5, 6, 10", "normalized_label": "raid_levels"},
                ],
                "https://example.com/16.pdf": [
                    {"label": "Video input channels", "value": "16 channels", "normalized_label": "video_input_channels"},
                    {"label": "RAID levels", "value": "0, 1, 5, 6, 10", "normalized_label": "raid_levels"},
                ],
            },
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=(
            "1 Dau ghi hinh 64 kenh camera IP 3U 16HDD\n"
            "- RAID: 0/1/5/6/10\n"
        ).encode("utf-8"),
        requested_product_type="Video recorder",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert captured_calls[0]["top_k"] == 20
    assert datasheets[0]["url"] == "https://example.com/64.pdf"
    assert datasheets[0]["match"]["matched_constraints"] >= 1
    assert "IP Video Input" in datasheets[0]["datasheet_spec_text"]
    assert "64" in datasheets[0]["datasheet_spec_text"]
    assert datasheets[1]["url"] == "https://example.com/16.pdf"
    assert datasheets[1]["match"]["mismatched_constraints"] >= 1


def test_upload_requirement_search_recomputes_camera_specs_from_raw_text_when_stored_structured_specs_are_stale() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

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
                    vector_key="vec-camera-stale",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera 4MP",
                    datasheet_url="https://example.com/camera-stale.pdf",
                    score=0.91,
                ),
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
                ],
            },
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="camera.pdf",
        content=(
            "1 Camera giam sat\n"
            "- Do phan giai 4MP @1/2.9\" CMOS cam bien hinh anh\n"
            "- Tieu cu: 3.6mm\n"
            "- Tam nhin ban dem: 50m hong ngoai\n"
            "- 12VDC, PoE\n"
            "- Kim loai, IP67\n"
        ).encode("utf-8"),
        requested_product_type="Camera",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert len(datasheets) == 1
    assert datasheets[0]["url"] == "https://example.com/camera-stale.pdf"
    assert datasheets[0]["match"]["matched_constraints"] == 4
    assert datasheets[0]["match"]["soft_score"] == 0.9
    assert '1/2.9"' in datasheets[0]["datasheet_spec_text"]
    assert "PoE" in datasheets[0]["datasheet_spec_text"]
    assert "IP67" in datasheets[0]["datasheet_spec_text"]


def test_upload_requirement_search_dedupes_storage_overlay_fields_from_candidate_specs() -> None:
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
                    vector_key="vec-storage-10tb",
                    product_type="Storage device",
                    supplier="ACME",
                    product_name="ACME HDD 10TB",
                    datasheet_url="https://example.com/storage-10tb.pdf",
                    score=0.93,
                ),
            ],
            datasheet_content_map={
                "https://example.com/storage-10tb.pdf": "summary: storage preview only",
            },
            datasheet_raw_text_map={},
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
                ],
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
                ],
            },
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="storage.pdf",
        content=(
            "1 O cung luu tru\n"
            "- Dung luong o cung: 10 TB\n"
            "- Kich thuoc: 3.5\"\n"
            "- Toc do quay: 7200 RPM\n"
            "- Bo nho Cache: 256 MB\n"
            "- Chuan giao tiep: SATA\n"
        ).encode("utf-8"),
        requested_product_type="Storage device",
        supplier="ACME",
    )

    datasheet_text = result.device_rows[0]["datasheets"][0]["datasheet_spec_text"]
    assert "- Dung luong o cung: 10 TB" in datasheet_text
    assert '- Kich thuoc: 3.5"' in datasheet_text
    assert "- Toc do quay: 7200 RPM" in datasheet_text
    assert "- Bo nho Cache: 256 MB" in datasheet_text
    assert "- Chuan giao tiep: transfer rate: 6 Gbit/s; Serial ATA" in datasheet_text
    assert "Storage Capacity:" not in datasheet_text
    assert "Drive Form Factor:" not in datasheet_text
    assert "Spindle Speed:" not in datasheet_text


def test_upload_requirement_search_prefers_explicit_video_recorder_channel_evidence_over_missing() -> None:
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
                    vector_key="vec-missing",
                    product_type="Storage device",
                    supplier="ACME",
                    product_name="Recorder missing channels",
                    datasheet_url="https://example.com/missing.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="vec-explicit",
                    product_type="Storage device",
                    supplier="ACME",
                    product_name="Recorder 16ch",
                    datasheet_url="https://example.com/16.pdf",
                    score=0.91,
                ),
            ],
            datasheet_content_map={
                "https://example.com/missing.pdf": "Network video recorder\nRAID levels: 0, 1, 5, 6, 10",
                "https://example.com/16.pdf": "Network video recorder\n16-ch IP video input\nRAID levels: 0, 1, 5, 6, 10",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={
                "https://example.com/missing.pdf": [
                    {"label": "RAID levels", "value": "0, 1, 5, 6, 10", "normalized_label": "raid_levels"},
                ],
                "https://example.com/16.pdf": [
                    {"label": "Video input channels", "value": "16 channels", "normalized_label": "video_input_channels"},
                    {"label": "RAID levels", "value": "0, 1, 5, 6, 10", "normalized_label": "raid_levels"},
                ],
            },
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=b"1 Dau ghi hinh 64 kenh camera IP 3U 16HDD\n",
        requested_product_type="Video recorder",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert datasheets[0]["url"] == "https://example.com/16.pdf"
    assert datasheets[0]["match"]["explicit_required_evidence_count"] >= 1
    assert datasheets[1]["url"] == "https://example.com/missing.pdf"
    assert datasheets[1]["match"]["explicit_required_evidence_count"] == 0


def test_upload_requirement_search_uses_wider_pool_for_storage_drive_blocks() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    captured_calls: list[dict[str, object]] = []

    def fake_extract_text(*, filename: str, content: bytes) -> str:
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
                    vector_key="vec-storage",
                    product_type="Storage device",
                    supplier="Seagate",
                    product_name="Seagate Enterprise 10TB",
                    datasheet_url="https://example.com/seagate-10tb.pdf",
                    score=0.82,
                ),
            ],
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
        filename="spec.pdf",
        content=(
            "1 O cung luu tru du lieu\n"
            "- Dung luong o cung: 10TB\n"
            "- Kich thuoc: 3.5Inch\n"
            "- Toc do quay: 7200rpm\n"
            "- Chuan giao tiep: SATA3\n"
        ).encode("utf-8"),
        requested_product_type="Storage device",
        supplier="Seagate",
    )

    assert captured_calls[0]["product_type"] == "Storage device"
    assert captured_calls[0]["top_k"] == 20
    normalized_fields = {item.field_name for item in captured_calls[0]["normalized_specs"]}
    assert {"storage_capacity_gb", "interface_type", "drive_form_factor", "spindle_speed_rpm"} <= normalized_fields
    datasheets = result.device_rows[0]["datasheets"]
    assert len(datasheets) == 1
    assert datasheets[0]["url"] == "https://example.com/seagate-10tb.pdf"


def test_upload_requirement_search_uses_wider_pool_for_camera_blocks() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    captured_calls: list[dict[str, object]] = []

    def fake_extract_text(*, filename: str, content: bytes) -> str:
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
                    vector_key="vec-camera",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera 4MP",
                    datasheet_url="https://example.com/camera.pdf",
                    score=0.82,
                ),
            ],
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
        filename="camera.pdf",
        content=(
            "1 Camera giam sat\n"
            "- Do phan giai 4MP @1/2.9\" CMOS cam bien hinh anh\n"
            "- Tieu cu: 3.6mm\n"
            "- Tam nhin ban dem: 50m hong ngoai\n"
            "- 12VDC, PoE\n"
            "- Kim loai, IP67\n"
        ).encode("utf-8"),
        requested_product_type="Camera",
        supplier="ACME",
    )

    assert captured_calls[0]["product_type"] == "Camera"
    assert captured_calls[0]["top_k"] == 10
    datasheets = result.device_rows[0]["datasheets"]
    assert len(datasheets) == 1
    assert datasheets[0]["url"] == "https://example.com/camera.pdf"


def test_upload_requirement_search_filters_camera_accessory_and_non_camera_candidates() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    def fake_extract_text(*, filename: str, content: bytes) -> str:
        return content.decode("utf-8")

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
                                ],
                            }
                        ]
                    }
                }
            }
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )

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
                    vector_key="vec-camera-good",
                    product_type="Camera",
                    supplier="ACME",
                    product_name="ACME Camera 4MP",
                    datasheet_url="https://example.com/camera-good.pdf",
                    score=0.92,
                ),
                ProductVectorMatch(
                    vector_key="vec-camera-accessory",
                    product_type="Camera",
                    supplier="Axis",
                    product_name="AXIS security camera accessory wall mount",
                    datasheet_url="https://example.com/camera-mount.pdf",
                    score=0.99,
                ),
                ProductVectorMatch(
                    vector_key="vec-camera-false",
                    product_type="Camera",
                    supplier="HP",
                    product_name="HP Mobile Thin Client mt46",
                    datasheet_url="https://example.com/thin-client.pdf",
                    score=0.98,
                ),
            ],
            datasheet_content_map={
                "https://example.com/camera-mount.pdf": "Security camera accessory wall mount for outdoor use",
                "https://example.com/thin-client.pdf": "Mobile thin client with Windows 11 and Intel Core processor",
            },
            datasheet_raw_text_map={
                "https://example.com/camera-good.pdf": raw_payload,
            },
            datasheet_structured_spec_map={
                "https://example.com/camera-mount.pdf": [
                    {"label": "Type", "value": "Camera accessory", "normalized_label": "type"},
                ],
                "https://example.com/thin-client.pdf": [
                    {"label": "Operating system", "value": "Windows 11 IoT", "normalized_label": "operating_system"},
                    {"label": "Processor family", "value": "Intel Core i5", "normalized_label": "processor_family"},
                ],
            },
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="camera.pdf",
        content=(
            "1 Camera giam sat\n"
            "- Do phan giai 4MP @1/2.9\" CMOS cam bien hinh anh\n"
            "- Tieu cu: 3.6mm\n"
            "- Tam nhin ban dem: 50m hong ngoai\n"
        ).encode("utf-8"),
        requested_product_type="Camera",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["url"] for item in datasheets] == ["https://example.com/camera-good.pdf"]


def test_upload_requirement_search_keeps_thin_camera_candidate_when_no_richer_option_exists() -> None:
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
                    vector_key="vec-camera-thin",
                    product_type="Camera",
                    supplier="Netatmo",
                    product_name="Netatmo NOC-S-W-UK security camera",
                    datasheet_url="https://example.com/netatmo.pdf",
                    score=0.77,
                ),
            ],
            datasheet_content_map={
                "https://example.com/netatmo.pdf": "Netatmo NOC-S-W-UK security camera",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={
                "https://example.com/netatmo.pdf": [
                    {"label": "Model", "value": "NOC-S-W-UK", "normalized_label": "model"},
                ],
            },
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="camera.pdf",
        content=(
            "1 Camera giam sat\n"
            "- Do phan giai 4MP @1/2.9\" CMOS cam bien hinh anh\n"
            "- Tieu cu: 3.6mm\n"
        ).encode("utf-8"),
        requested_product_type="Camera",
        supplier="Netatmo",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert len(datasheets) == 1
    assert datasheets[0]["url"] == "https://example.com/netatmo.pdf"


def test_upload_requirement_search_filters_cable_tray_and_usb_c_charger_for_network_cable_block() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    class _FakeParser:
        def parse_text(self, **kwargs):
            block = ParsedRequirementBlock(
                index=1,
                label="Cap mang cat6 cuon 305m",
                product_type="Cable",
                technical_spec_text=kwargs["raw_text"],
                display_technical_spec_text=kwargs["raw_text"],
                normalized_specs=(),
                schema=RequirementSchema(
                    request_id=kwargs["request_id"],
                    device_type="Cable",
                    context="network cable",
                    confidence=0.0,
                ),
            )
            return RequirementParseResult(
                request_id=kwargs["request_id"],
                raw_text=kwargs["raw_text"],
                technical_spec_text=kwargs["raw_text"],
                display_technical_spec_text=kwargs["raw_text"],
                product_type="Cable",
                source_file=kwargs.get("source_file"),
                confidence=0.9,
                blocks=(block,),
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
                    vector_key="vec-tray",
                    product_type="Cable",
                    supplier="Legrand",
                    product_name="Legrand 487443 cable tray",
                    datasheet_url="https://example.com/cable-tray.pdf",
                    score=0.99,
                ),
                ProductVectorMatch(
                    vector_key="vec-charger",
                    product_type="Cable",
                    supplier="j5create",
                    product_name="j5create 65W GaN USB-C 3-Port Traveler Charger with changeable AC plugs and USB-C cable",
                    datasheet_url="https://example.com/charger.pdf",
                    score=0.98,
                ),
                ProductVectorMatch(
                    vector_key="vec-network",
                    product_type="Cable",
                    supplier="Dahua Technology",
                    product_name="Dahua Technology PFM922I-6UN-C networking cable White 305 m Cat6 U/UTP (UTP)",
                    datasheet_url="https://example.com/cat6.pdf",
                    score=0.83,
                ),
            ],
            datasheet_content_map={
                "https://example.com/cable-tray.pdf": "Cable tray for rack wire management and installation accessory.",
                "https://example.com/charger.pdf": "65W travel charger with replaceable AC plugs and USB-C charging cable.",
                "https://example.com/cat6.pdf": "Category 6 installation networking cable, 23 AWG, U/UTP, 305 m box.",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={
                "https://example.com/cat6.pdf": [
                    {"label": "Cable category", "value": "Cat6", "normalized_label": "cable_category"},
                    {"label": "AWG wire size", "value": "23 AWG", "normalized_label": "awg_wire_size"},
                    {"label": "Cable shielding", "value": "U/UTP", "normalized_label": "cable_shielding"},
                    {"label": "Cable length", "value": "305 m", "normalized_label": "cable_length"},
                ],
            },
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        parser=_FakeParser(),
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="cable.txt",
        content=(
            "1 Cap mang cat6 cuon 305m\n"
            "- Cau truc U/UTP\n"
            "- 23 AWG\n"
            "- Chieu dai 305m\n"
        ).encode("utf-8"),
        requested_product_type="Cable",
        supplier="ACME",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["url"] for item in datasheets] == ["https://example.com/cat6.pdf"]


def test_upload_requirement_search_classifies_noisy_network_cable_payload_as_network_cable() -> None:
    metadata = UploadRequirementSearchUseCase._build_cable_candidate_quality_metadata(
        candidate_product_type="Cable",
        product_name="Dahua Technology PFM923I-6UN-C networking cable White 305 m Cat6 U/UTP (UTP)",
        datasheet_url="https://example.com/cat6.pdf",
        datasheet_content="Category 6 installation networking cable, 24 AWG, U/UTP, 305 m box.",
        raw_text=(
            '{"props":{"pageprops":{"initialData":{"dictionary":{"lang_specs":"Specs","score":"100"}}}}}'
            " marketing payload with many words like specs, score, description, pageprops"
        ),
        retrieval_spec_text="AWG wire size: 24\nCable shielding: U/UTP (UTP)\nCable standard: Cat6",
        structured_specs=[
            {"label": "AWG wire size", "value": "24", "normalized_label": "awg_wire_size"},
            {"label": "Cable shielding", "value": "U/UTP (UTP)", "normalized_label": "cable_shielding"},
            {"label": "Cable standard", "value": "Cat6", "normalized_label": "cable_standard"},
        ],
        normalized_specs=[
            _normalized_entry(field_name="awg_wire_size", value="24 AWG", normalized_value="24"),
            _normalized_entry(field_name="cable_shielding", value="U/UTP (UTP)", normalized_value="U/UTP"),
            _normalized_entry(field_name="cable_standard", value="Cat6", normalized_value="Cat6"),
        ],
    )

    assert metadata["_cable_candidate_class"] == "network_cable"


def test_upload_requirement_search_classifies_noisy_fiber_payload_as_fiber_cable() -> None:
    metadata = UploadRequirementSearchUseCase._build_cable_candidate_quality_metadata(
        candidate_product_type="Cable",
        product_name=(
            "StarTech.com 10m (32.8ft) LC to SC (UPC) OS2 Single Mode Simplex Fiber Optic Cable, "
            "9/125µm, 40G/100G, Bend Insensitive, Low Insertion Loss, LSZH Fiber Jumper Cord"
        ),
        datasheet_url="https://example.com/fiber.pdf",
        datasheet_content="OS2 single mode simplex fiber optic cable, LC to SC, LSZH.",
        raw_text=(
            '{"props":{"pageprops":{"initialData":{"dictionary":{"lang_specs":"Specs","description":"Example"}}}}}'
            " pageprops score description initialdata"
        ),
        retrieval_spec_text="Cable length: 10 m\nConnector 1: LC\nConnector 2: SC\nType: Fiber optic cable",
        structured_specs=[
            {"label": "Cable length", "value": "10 m", "normalized_label": "cable_length"},
            {"label": "Connector 1", "value": "LC", "normalized_label": "connector_1"},
            {"label": "Connector 2", "value": "SC", "normalized_label": "connector_2"},
        ],
        normalized_specs=[
            _normalized_entry(field_name="connector_1", value="LC", normalized_value="LC"),
            _normalized_entry(field_name="connector_2", value="SC", normalized_value="SC"),
            _normalized_entry(field_name="cable_length_m", value="10 m", normalized_value="10"),
        ],
    )

    assert metadata["_cable_candidate_class"] == "fiber_cable"


def test_upload_requirement_search_filters_network_cable_for_power_source_block() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    class _FakeParser:
        def parse_text(self, **kwargs):
            block = ParsedRequirementBlock(
                index=1,
                label="Dây nguồn",
                product_type="Cable",
                technical_spec_text=kwargs["raw_text"],
                display_technical_spec_text=kwargs["raw_text"],
                normalized_specs=(),
                schema=RequirementSchema(
                    request_id=kwargs["request_id"],
                    device_type="Cable",
                    context="power cable",
                    confidence=0.0,
                ),
            )
            return RequirementParseResult(
                request_id=kwargs["request_id"],
                raw_text=kwargs["raw_text"],
                technical_spec_text=kwargs["raw_text"],
                display_technical_spec_text=kwargs["raw_text"],
                product_type="Cable",
                source_file=kwargs.get("source_file"),
                confidence=0.9,
                blocks=(block,),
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
                    vector_key="vec-network",
                    product_type="Cable",
                    supplier="ACT",
                    product_name="ACT FB8102 networking cable Black 2 m Cat8 U/FTP (STP)",
                    datasheet_url="https://example.com/network.pdf",
                    score=0.93,
                ),
                ProductVectorMatch(
                    vector_key="vec-power",
                    product_type="Cable",
                    supplier="ACT",
                    product_name="ACT Powercord C14 - C15 (angled left) IEC60320 black 2 m",
                    datasheet_url="https://example.com/power.pdf",
                    score=0.89,
                ),
            ],
            datasheet_content_map={
                "https://example.com/network.pdf": "Cat8 networking cable with RJ45 connectors.",
                "https://example.com/power.pdf": "IEC60320 powercord C14 to C15, 250V, black 2 m.",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        parser=_FakeParser(),
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="power.txt",
        content=("1 Dây nguồn\n- C14 sang C15\n- Chiều dài 2m\n").encode("utf-8"),
        requested_product_type="Cable",
        supplier="ACT",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["url"] for item in datasheets] == ["https://example.com/power.pdf"]


def test_upload_requirement_search_classifies_installation_wire_payload_as_installation_wire() -> None:
    metadata = UploadRequirementSearchUseCase._build_cable_candidate_quality_metadata(
        candidate_product_type="Cable",
        product_name="Electrical cable 300/500V copper conductor PVC insulated PVC sheathed cable 2 x 1.5 mm2",
        datasheet_url="https://example.com/install-wire.pdf",
        datasheet_content="Building wire, copper conductor, PVC insulated, PVC sheathed, 300/500V.",
        raw_text="Electrical wire 2 x 1.5 mm2, IEC 60227, IEC 60228, PVC insulation, PVC sheath.",
        retrieval_spec_text="Voltage: 300/500V\nConductor: Copper\nInsulation: PVC\nSheath: PVC",
        structured_specs=[
            {"label": "Voltage", "value": "300/500V", "normalized_label": "voltage"},
            {"label": "Conductor", "value": "Copper", "normalized_label": "conductor"},
            {"label": "Insulation", "value": "PVC", "normalized_label": "insulation"},
        ],
        normalized_specs=[],
    )

    assert metadata["_cable_candidate_class"] == "electrical_installation_cable"


def test_upload_requirement_search_classifies_m12_power_cable_as_power_cord() -> None:
    metadata = UploadRequirementSearchUseCase._build_cable_candidate_quality_metadata(
        candidate_product_type="Cable",
        product_name="Zebra CBL-PWRD035-M12M12 power cable Black 3.5 m M12",
        datasheet_url="https://example.com/power-m12.pdf",
        datasheet_content="Connectorized power cable assembly with M12 connectors, black, 3.5 m.",
        raw_text="Industrial power cable, M12 male to M12 female, 3.5 m cable assembly.",
        retrieval_spec_text="Cable type: power cable\nConnector 1: M12\nConnector 2: M12\nLength: 3.5 m",
        structured_specs=[
            {"label": "Cable type", "value": "Power cable", "normalized_label": "cable_type"},
            {"label": "Connector 1", "value": "M12", "normalized_label": "connector_1"},
            {"label": "Connector 2", "value": "M12", "normalized_label": "connector_2"},
        ],
        normalized_specs=[],
    )

    assert metadata["_cable_candidate_class"] == "power_cord"


def test_upload_requirement_search_filters_powercord_for_installation_wire_block() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )

    class _FakeParser:
        def parse_text(self, **kwargs):
            block = ParsedRequirementBlock(
                index=1,
                label="Dây điện 2x1.5 - 300/500V",
                product_type="Cable",
                technical_spec_text=kwargs["raw_text"],
                display_technical_spec_text=kwargs["raw_text"],
                normalized_specs=(),
                schema=RequirementSchema(
                    request_id=kwargs["request_id"],
                    device_type="Cable",
                    context="electrical installation wire",
                    confidence=0.0,
                ),
            )
            return RequirementParseResult(
                request_id=kwargs["request_id"],
                raw_text=kwargs["raw_text"],
                technical_spec_text=kwargs["raw_text"],
                display_technical_spec_text=kwargs["raw_text"],
                product_type="Cable",
                source_file=kwargs.get("source_file"),
                confidence=0.9,
                blocks=(block,),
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
                    vector_key="vec-powercord",
                    product_type="Cable",
                    supplier="ACT",
                    product_name="ACT Powercord C14 - C15 (angled left) IEC60320 black 2 m",
                    datasheet_url="https://example.com/powercord.pdf",
                    score=0.94,
                ),
                ProductVectorMatch(
                    vector_key="vec-power-m12",
                    product_type="Cable",
                    supplier="Zebra",
                    product_name="Zebra CBL-PWRD035-M12M12 power cable Black 3.5 m M12",
                    datasheet_url="https://example.com/power-m12.pdf",
                    score=0.92,
                ),
                ProductVectorMatch(
                    vector_key="vec-install",
                    product_type="Cable",
                    supplier="Cadivi",
                    product_name="Electrical cable 300/500V copper conductor PVC insulated PVC sheathed cable 2 x 1.5 mm2",
                    datasheet_url="https://example.com/install-wire.pdf",
                    score=0.88,
                ),
            ],
            datasheet_content_map={
                "https://example.com/powercord.pdf": "IEC60320 powercord C14 to C15, black 2 m.",
                "https://example.com/power-m12.pdf": "Connectorized power cable assembly with M12 connectors, black, 3.5 m.",
                "https://example.com/install-wire.pdf": "Building wire 300/500V, copper conductor, PVC insulated, PVC sheathed.",
            },
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        parser=_FakeParser(),
        extract_text_fn=fake_extract_text,
        search_fn=fake_search_fn,
    )

    result = use_case.execute(
        filename="wire.txt",
        content=(
            "1 Dây điện 2x1.5 - 300/500V\n"
            "- Tiết diện: 2 x 1.5 mm2\n"
            "- Vật liệu: Ruột đồng, cách điện PVC, vỏ ngoài PVC\n"
            "- Tiêu chuẩn: IEC 60227, IEC 60228\n"
        ).encode("utf-8"),
        requested_product_type="Cable",
        supplier="Cadivi",
    )

    datasheets = result.device_rows[0]["datasheets"]
    assert [item["url"] for item in datasheets] == ["https://example.com/install-wire.pdf"]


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


def test_upload_requirement_search_passes_structured_document_from_bound_extract_callback() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    captured: dict[str, object] = {}
    structured_document = StructuredDocument(
        source_format="docx",
        archetype="technical_spec_table",
        rows=(
            StructuredRow(row_type="device_item", index="1", label="Camera IP", spec_lines=("Do phan giai: 4MP",)),
        ),
    )

    class _CallbackOwner:
        def __init__(self) -> None:
            self._last_upload_structured_document = structured_document

        def extract_text(self, *, filename: str, content: bytes, pdf_backend: str | None = None) -> str:
            return "1 Camera IP\n- Do phan giai: 4MP"

    class _FakeParser:
        def parse_text(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                raw_text=kwargs["raw_text"],
                technical_spec_text=kwargs["raw_text"],
                display_technical_spec_text=kwargs["raw_text"],
                product_type="Camera",
                confidence=0.9,
                blocks=(),
            )

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        extract_text_fn=_CallbackOwner().extract_text,
        search_fn=lambda **kwargs: DatasheetRetrievalResult(
            technical_spec=kwargs["technical_spec"],
            effective_technical_spec=kwargs["technical_spec"],
            product_type=kwargs["product_type"],
            requested_product_type=kwargs["product_type"],
            supplier=kwargs["supplier"],
            min_score=kwargs["min_score"],
            top_k=kwargs["top_k"],
            normalized_specs=[],
            matches=[],
            datasheet_content_map={},
            datasheet_raw_text_map={},
            datasheet_structured_spec_map={},
            datasheet_normalized_spec_map={},
        ),
    )

    use_case.execute(
        filename="spec.docx",
        content=b"fake-docx",
    )

    assert captured["structured_document"] is structured_document


def test_upload_requirement_search_score_and_pick_prefers_pypdf_when_opendataloader_parse_is_noisy() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    extract_calls: list[str | None] = []
    opendataloader_text = "\n".join(
        [
            "# CHƯƠNG V. YÊU CẦU VỀ KỸ THUẬT",
            "1.1. Giới thiệu chung về dự toán mua sắm, gói thầu",
            "|STT|Tên loại thiết bị|Thông số kỹ thuật|Đơn vị tính|Số lượng|",
            "| | |Thông số 1| | |",
            "| | |Thông số 2| | |",
            "| | |Thông số 3| | |",
        ]
    )
    pypdf_text = "\n".join(
        [
            "1 Máy in đen trắng",
            "- Tốc độ in: 40 trang/phút",
            "2 Màn hình",
            "- Kích thước: 23.8 inch",
        ]
    )

    class _CallbackOwner:
        def extract_text(self, *, filename: str, content: bytes, pdf_backend: str | None = None) -> str:
            extract_calls.append(pdf_backend)
            if pdf_backend == "opendataloader":
                return opendataloader_text
            if pdf_backend == "pypdf":
                return pypdf_text
            raise AssertionError(f"unexpected backend: {pdf_backend}")

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            if raw_text == opendataloader_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text="Thông số kỹ thuật đã lọc",
                    display_technical_spec_text="Thông số kỹ thuật đã lọc",
                    product_type="Computer",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="# CHƯƠNG V. YÊU CẦU VỀ KỸ THUẬT",
                            product_type="Computer",
                            technical_spec_text=raw_text,
                        ),
                    ),
                    confidence=0.92,
                )
            if raw_text == pypdf_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text=pypdf_text,
                    display_technical_spec_text=pypdf_text,
                    product_type="Printer, Monitor",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="Máy in đen trắng",
                            product_type="Printer",
                            technical_spec_text="Tốc độ in: 40 trang/phút",
                        ),
                        _parsed_block(
                            index=2,
                            label="Màn hình",
                            product_type="Monitor",
                            technical_spec_text="Kích thước: 23.8 inch",
                        ),
                    ),
                    confidence=0.92,
                )
            raise AssertionError(f"unexpected raw_text: {raw_text}")

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        extract_text_fn=_CallbackOwner().extract_text,
        search_fn=_empty_retrieval_result,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="opendataloader",
    )

    assert extract_calls == ["opendataloader", "pypdf"]
    assert result.raw_text == pypdf_text
    assert result.display_technical_spec_text == pypdf_text
    assert [row["device_name"] for row in result.device_rows] == ["Máy in đen trắng", "Màn hình"]


def test_upload_requirement_search_score_and_pick_keeps_opendataloader_when_it_scores_best() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    extract_calls: list[str | None] = []
    opendataloader_text = "\n".join(
        [
            "1 Máy in đen trắng",
            "- Tốc độ in: 40 trang/phút",
            "2 Màn hình",
            "- Kích thước: 23.8 inch",
        ]
    )

    pypdf_text = "\n".join(
        [
            "# CHƯƠNG V. YÊU CẦU VỀ KỸ THUẬT",
            "1.1. Giới thiệu chung về dự toán mua sắm, gói thầu",
            "|STT|Tên loại thiết bị|Thông số kỹ thuật|Đơn vị tính|Số lượng|",
            "| | |Thông số 1| | |",
            "| | |Thông số 2| | |",
        ]
    )

    class _CallbackOwner:
        def extract_text(self, *, filename: str, content: bytes, pdf_backend: str | None = None) -> str:
            extract_calls.append(pdf_backend)
            if pdf_backend == "opendataloader":
                return opendataloader_text
            if pdf_backend == "pypdf":
                return pypdf_text
            raise AssertionError(f"unexpected backend: {pdf_backend}")

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            if raw_text == opendataloader_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text=raw_text,
                    display_technical_spec_text=raw_text,
                    product_type="Printer, Monitor",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="Máy in đen trắng",
                            product_type="Printer",
                            technical_spec_text="Tốc độ in: 40 trang/phút",
                        ),
                        _parsed_block(
                            index=2,
                            label="Màn hình",
                            product_type="Monitor",
                            technical_spec_text="Kích thước: 23.8 inch",
                        ),
                    ),
                    confidence=0.92,
                )
            if raw_text == pypdf_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text="Thông số kỹ thuật đã lọc",
                    display_technical_spec_text="Thông số kỹ thuật đã lọc",
                    product_type="Computer",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="# CHƯƠNG V. YÊU CẦU VỀ KỸ THUẬT",
                            product_type="Computer",
                            technical_spec_text=raw_text,
                        ),
                    ),
                    confidence=0.92,
                )
            raise AssertionError(f"unexpected raw_text: {raw_text}")

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        extract_text_fn=_CallbackOwner().extract_text,
        search_fn=_empty_retrieval_result,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="opendataloader",
    )

    assert extract_calls == ["opendataloader", "pypdf"]
    assert result.raw_text == opendataloader_text
    assert [row["device_name"] for row in result.device_rows] == ["Máy in đen trắng", "Màn hình"]


def test_upload_requirement_search_score_and_pick_penalizes_service_like_installation_blocks() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    extract_calls: list[str | None] = []
    opendataloader_text = "\n".join(
        [
            "1 Case máy tính đồng bộ",
            "2 Chuột, bàn phím",
            "3 Màn hình Tivi",
            "4 Lắp đặt cài đặt bộ máy tính",
            "5 Kéo rải, lắp đặt dây HDMI",
        ]
    )
    pypdf_text = "\n".join(
        [
            "1 Case máy tính đồng bộ",
            "2 Chuột, bàn phím",
            "3 Màn hình Tivi",
        ]
    )

    class _CallbackOwner:
        def extract_text(self, *, filename: str, content: bytes, pdf_backend: str | None = None) -> str:
            extract_calls.append(pdf_backend)
            if pdf_backend == "opendataloader":
                return opendataloader_text
            if pdf_backend == "pypdf":
                return pypdf_text
            raise AssertionError(f"unexpected backend: {pdf_backend}")

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            if raw_text == opendataloader_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text=raw_text,
                    display_technical_spec_text=raw_text,
                    product_type="Computer, Monitor",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="Case máy tính đồng bộ",
                            product_type="Computer",
                            technical_spec_text="CPU: Intel Core i5",
                        ),
                        _parsed_block(
                            index=2,
                            label="Chuột, bàn phím",
                            product_type="Hardware equipment",
                            technical_spec_text="Chuột quang + bàn phím USB",
                        ),
                        _parsed_block(
                            index=3,
                            label="Màn hình Tivi",
                            product_type="Monitor",
                            technical_spec_text="Kích thước: 55 inch",
                        ),
                        _parsed_block(
                            index=4,
                            label="Lắp đặt cài đặt bộ máy tính",
                            product_type="Computer",
                            technical_spec_text="Thi công và cài đặt",
                        ),
                        _parsed_block(
                            index=5,
                            label="Kéo rải, lắp đặt dây HDMI",
                            product_type="Hardware equipment",
                            technical_spec_text="Thi công kéo rải",
                        ),
                    ),
                    confidence=0.92,
                )
            if raw_text == pypdf_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text=raw_text,
                    display_technical_spec_text=raw_text,
                    product_type="Computer, Monitor",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="Case máy tính đồng bộ",
                            product_type="Computer",
                            technical_spec_text="CPU: Intel Core i5",
                        ),
                        _parsed_block(
                            index=2,
                            label="Chuột, bàn phím",
                            product_type="Hardware equipment",
                            technical_spec_text="Chuột quang + bàn phím USB",
                        ),
                        _parsed_block(
                            index=3,
                            label="Màn hình Tivi",
                            product_type="Monitor",
                            technical_spec_text="Kích thước: 55 inch",
                        ),
                    ),
                    confidence=0.78,
                )
            raise AssertionError(f"unexpected raw_text: {raw_text}")

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        extract_text_fn=_CallbackOwner().extract_text,
        search_fn=_empty_retrieval_result,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="opendataloader",
    )

    assert extract_calls == ["opendataloader", "pypdf"]
    assert result.raw_text == pypdf_text
    assert [row["device_name"] for row in result.device_rows] == [
        "Case máy tính đồng bộ",
        "Chuột, bàn phím",
        "Màn hình Tivi",
    ]


def test_upload_requirement_search_score_and_pick_rejects_quantity_only_supply_rows() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    extract_calls: list[str | None] = []
    opendataloader_text = "\n".join(
        [
            "Bảng thông số kỹ thuật:",
            "I. Case máy tính đồng bộ",
            "II Màn hình Tivi 50 inch",
            "III. Dây HDMI 2.0 dài 30m",
            "1 Case máy tính đồng bộ",
            "- Máy 20",
            "2 Màn hình Tivi",
            "- Cái 20",
            "3 Dây HDMI",
            "- Chiếc 32",
        ]
    )
    pypdf_text = "\n".join(
        [
            "Bảng thông số kỹ thuật:",
            "I. Case máy tính đồng bộ",
            "- CPU: Intel Core i5",
            "- RAM: 16GB DDR5",
            "II Màn hình Tivi 50 inch",
            "- Độ phân giải: 4K",
            "- HDMI: 3",
            "III. Dây HDMI 2.0 dài 30m",
            "- Độ phân giải hỗ trợ: 4K@60Hz",
            "- Băng thông: 18Gbps",
        ]
    )

    class _CallbackOwner:
        def extract_text(self, *, filename: str, content: bytes, pdf_backend: str | None = None) -> str:
            extract_calls.append(pdf_backend)
            if pdf_backend == "opendataloader":
                return opendataloader_text
            if pdf_backend == "pypdf":
                return pypdf_text
            raise AssertionError(f"unexpected backend: {pdf_backend}")

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            if raw_text == opendataloader_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text=raw_text,
                    display_technical_spec_text=raw_text,
                    product_type="Computer, Monitor, Cable",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="Case máy tính đồng bộ",
                            product_type="Computer",
                            technical_spec_text="1 Case máy tính đồng bộ\n- Máy 20",
                            display_technical_spec_text="- Máy 20",
                        ),
                        _parsed_block(
                            index=2,
                            label="Màn hình Tivi",
                            product_type="Monitor",
                            technical_spec_text="2 Màn hình Tivi\n- Cái 20",
                            display_technical_spec_text="- Cái 20",
                        ),
                        _parsed_block(
                            index=3,
                            label="Dây HDMI",
                            product_type="Cable",
                            technical_spec_text="3 Dây HDMI\n- Chiếc 32",
                            display_technical_spec_text="- Chiếc 32",
                        ),
                    ),
                    confidence=0.95,
                )
            if raw_text == pypdf_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text=pypdf_text,
                    display_technical_spec_text=pypdf_text,
                    product_type="Computer, Monitor, Cable",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="Case máy tính đồng bộ",
                            product_type="Computer",
                            technical_spec_text="CPU: Intel Core i5\nRAM: 16GB DDR5",
                        ),
                        _parsed_block(
                            index=2,
                            label="Màn hình Tivi 50 inch",
                            product_type="Monitor",
                            technical_spec_text="Độ phân giải: 4K\nHDMI: 3",
                        ),
                        _parsed_block(
                            index=3,
                            label="Dây HDMI 2.0 dài 30m",
                            product_type="Cable",
                            technical_spec_text="Độ phân giải hỗ trợ: 4K@60Hz\nBăng thông: 18Gbps",
                        ),
                    ),
                    confidence=0.8,
                )
            raise AssertionError(f"unexpected raw_text: {raw_text}")

    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        extract_text_fn=_CallbackOwner().extract_text,
        search_fn=_empty_retrieval_result,
    )

    result = use_case.execute(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="opendataloader",
    )

    assert extract_calls == ["opendataloader", "pypdf"]
    assert result.raw_text == pypdf_text
    assert [row["device_name"] for row in result.device_rows] == [
        "Case máy tính đồng bộ",
        "Màn hình Tivi 50 inch",
        "Dây HDMI 2.0 dài 30m",
    ]


def test_upload_requirement_search_updates_bound_extract_metadata_to_selected_backend() -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
    )
    opendataloader_text = "# CHƯƠNG V. YÊU CẦU VỀ KỸ THUẬT\n1.1. Giới thiệu chung về dự toán mua sắm, gói thầu"
    pypdf_text = "1 Máy in đen trắng\n- Tốc độ in: 40 trang/phút"

    class _CallbackOwner:
        def __init__(self) -> None:
            self._last_upload_extract_metadata = {}
            self._last_upload_structured_document = None

        def extract_text(self, *, filename: str, content: bytes, pdf_backend: str | None = None) -> str:
            if pdf_backend == "opendataloader":
                self._last_upload_extract_metadata = {
                    "used_backend": "opendataloader",
                    "attempted_backends": ["opendataloader"],
                    "backend_failures": {},
                }
                return opendataloader_text
            if pdf_backend == "pypdf":
                self._last_upload_extract_metadata = {
                    "used_backend": "pypdf",
                    "attempted_backends": ["pypdf"],
                    "backend_failures": {},
                }
                return pypdf_text
            raise AssertionError(f"unexpected backend: {pdf_backend}")

    class _FakeParser:
        def parse_text(self, **kwargs):
            raw_text = kwargs["raw_text"]
            if raw_text == opendataloader_text:
                return _parse_result(
                    request_id=kwargs["request_id"],
                    raw_text=raw_text,
                    technical_spec_text="Thông số kỹ thuật đã lọc",
                    display_technical_spec_text="Thông số kỹ thuật đã lọc",
                    product_type="Computer",
                    blocks=(
                        _parsed_block(
                            index=1,
                            label="# CHƯƠNG V. YÊU CẦU VỀ KỸ THUẬT",
                            product_type="Computer",
                            technical_spec_text=raw_text,
                        ),
                    ),
                    confidence=0.92,
                )
            return _parse_result(
                request_id=kwargs["request_id"],
                raw_text=raw_text,
                technical_spec_text=raw_text,
                display_technical_spec_text=raw_text,
                product_type="Printer",
                blocks=(
                    _parsed_block(
                        index=1,
                        label="Máy in đen trắng",
                        product_type="Printer",
                        technical_spec_text="Tốc độ in: 40 trang/phút",
                    ),
                ),
                confidence=0.92,
            )

    callback_owner = _CallbackOwner()
    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        logger=None,
        parser=_FakeParser(),
        matcher=None,
        extract_text_fn=callback_owner.extract_text,
        search_fn=_empty_retrieval_result,
    )

    use_case.execute(
        filename="spec.pdf",
        content=b"%PDF-1.7 fake",
        pdf_backend="opendataloader",
    )

    assert callback_owner._last_upload_extract_metadata["used_backend"] == "pypdf"
    assert callback_owner._last_upload_extract_metadata["attempted_backends"] == ["opendataloader", "pypdf"]
