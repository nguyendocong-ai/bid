from __future__ import annotations

import json

from src.services.llm_requirement_parser import LlmRequirementParser
from src.services.requirement_parser import RequirementParseResult, TechnicalRequirementParser
from src.services.requirement_schema import RequirementSourceFile


class _StubRequirementLLMClient:
    def __init__(self, payload, *, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls: list[dict[str, object]] = []
        self._call_count = 0

    def generate_json(self, *, system_prompt: str, user_prompt: str, schema_hint=None):
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "schema_hint": schema_hint,
            }
        )
        if self.error is not None:
            raise self.error
        if isinstance(self.payload, list):
            position = min(self._call_count, len(self.payload) - 1)
            response = self.payload[position]
            self._call_count += 1
            if isinstance(response, Exception):
                raise response
            return response
        return self.payload


def _build_llm_parser(payload, *, error: Exception | None = None) -> tuple[LlmRequirementParser, _StubRequirementLLMClient]:
    client = _StubRequirementLLMClient(payload, error=error)
    return LlmRequirementParser(llm_client=client), client


def test_llm_requirement_parser_normalizes_payload_into_draft() -> None:
    parser, client = _build_llm_parser(
        {
            "technical_spec_text": "1 Man hinh 27 inch\n- Do phan giai: 3840 x 2160",
            "product_type": "Monitor",
            "confidence": "0.81",
            "blocks": [
                {
                    "index": "1",
                    "label": "Man hinh 27 inch",
                    "product_type": "Monitor",
                    "technical_spec_text": "1 Man hinh 27 inch\n- Do phan giai: 3840 x 2160",
                    "confidence": "0.9",
                    "must_have": [
                        {"field_name": "Screen Size", "operator": ">=", "value": 27, "unit": "inch"},
                        {"field": "Resolution", "op": "eq", "value": "3840 x 2160"},
                    ],
                    "should_have": [
                        {"field": "Brand", "op": "contains", "value": "LG", "weight": 0.6},
                    ],
                    "exclusions": [
                        {"field": "Panel Type", "op": "not in", "value": ["TN"]},
                    ],
                    "missing_info": ["brightness"],
                }
            ],
        }
    )

    draft = parser.parse_text(
        request_id="req-llm-1",
        raw_text="Tai lieu thiet bi",
        source_file=RequirementSourceFile(name="spec.pdf", type="application/pdf"),
        requested_product_type="Monitor",
    )

    assert client.calls
    assert draft.product_type == "Monitor"
    assert draft.confidence == 0.81
    assert len(draft.blocks) == 1
    block = draft.blocks[0]
    assert block.index == 1
    assert block.label == "Man hinh 27 inch"
    assert block.must_have[0].field == "screen_size"
    assert block.must_have[0].op == "gte"
    assert block.should_have[0].weight == 0.6
    assert block.exclusions[0].op == "not_in"
    assert block.missing_info == ("brightness",)


def test_llm_requirement_parser_enrich_existing_blocks_preserves_rule_segmentation() -> None:
    parser, client = _build_llm_parser(
        {
            "confidence": "0.9",
            "blocks": [
                {
                    "index": 2,
                    "must_have": [
                        {"field": "resolution", "op": "eq", "value": "4MP"},
                    ],
                    "missing_info": ["focal_length"],
                }
            ],
        }
    )

    draft = parser.enrich_existing_blocks(
        request_id="req-enrich-1",
        raw_text="Tai lieu thiet bi",
        existing_blocks=[
            {
                "index": 1,
                "label": "Dau ghi hinh",
                "product_type": "NVR",
                "technical_spec_text": "1 Dau ghi hinh\n- Ho tro 16 kenh",
            },
            {
                "index": 2,
                "label": "Camera IP Dome",
                "product_type": "Camera",
                "technical_spec_text": "2 Camera IP Dome\n- Do phan giai: 4MP",
            },
        ],
        requested_product_type="Camera",
    )

    assert client.calls
    assert draft.metadata["enrichment_mode"] == "existing_blocks"
    assert len(draft.blocks) == 1
    block = draft.blocks[0]
    assert block.index == 2
    assert block.label == "Camera IP Dome"
    assert block.technical_spec_text == "2 Camera IP Dome\n- Do phan giai: 4MP"
    assert block.must_have[0].field == "resolution"
    assert block.missing_info == ("focal_length",)


def test_llm_requirement_parser_enrich_existing_blocks_batches_requests() -> None:
    parser, client = _build_llm_parser(
        [
            {
                "confidence": "0.9",
                "blocks": [
                    {"index": 1, "must_have": [{"field": "channels", "op": "gte", "value": 16}]},
                    {"index": 2, "must_have": [{"field": "resolution", "op": "eq", "value": "4MP"}]},
                ],
            },
            {
                "confidence": "0.8",
                "blocks": [
                    {"index": 3, "must_have": [{"field": "poe_ports", "op": "gte", "value": 8}]},
                ],
            },
        ]
    )
    parser = LlmRequirementParser(llm_client=client, max_existing_blocks_per_call=2)

    draft = parser.enrich_existing_blocks(
        request_id="req-enrich-batch",
        raw_text="Tai lieu thiet bi",
        existing_blocks=[
            {"index": 1, "label": "Dau ghi", "product_type": "NVR", "technical_spec_text": "1 Dau ghi"},
            {"index": 2, "label": "Camera", "product_type": "Camera", "technical_spec_text": "2 Camera"},
            {"index": 3, "label": "Switch", "product_type": "Switch", "technical_spec_text": "3 Switch"},
        ],
        requested_product_type="Camera",
    )

    assert len(client.calls) == 2
    assert [block.index for block in draft.blocks] == [1, 2, 3]
    assert draft.metadata["successful_chunk_count"] == 2
    assert draft.metadata["failed_chunk_count"] == 0


def test_llm_requirement_parser_enrich_existing_blocks_keeps_successful_chunks_when_one_chunk_fails() -> None:
    parser, client = _build_llm_parser(
        [
            RuntimeError("chunk timeout"),
            {
                "confidence": "0.8",
                "blocks": [
                    {"index": 3, "must_have": [{"field": "poe_ports", "op": "gte", "value": 8}]},
                ],
            },
        ]
    )
    parser = LlmRequirementParser(llm_client=client, max_existing_blocks_per_call=2)

    draft = parser.enrich_existing_blocks(
        request_id="req-enrich-best-effort",
        raw_text="Tai lieu thiet bi",
        existing_blocks=[
            {"index": 1, "label": "Dau ghi", "product_type": "NVR", "technical_spec_text": "1 Dau ghi"},
            {"index": 2, "label": "Camera", "product_type": "Camera", "technical_spec_text": "2 Camera"},
            {"index": 3, "label": "Switch", "product_type": "Switch", "technical_spec_text": "3 Switch"},
        ],
        requested_product_type="Camera",
    )

    assert len(client.calls) == 2
    assert [block.index for block in draft.blocks] == [3]
    assert draft.metadata["successful_chunk_count"] == 1
    assert draft.metadata["failed_chunk_count"] == 1
    assert draft.metadata["chunk_failures"][0]["chunk_number"] == 1


def test_llm_requirement_parser_enrich_existing_blocks_local_safe_mode_uses_compact_prompt_and_filters_fields() -> None:
    parser, client = _build_llm_parser(
        {
            "confidence": "0.8",
            "blocks": [
                {
                    "index": 2,
                    "must_have": [
                        {"field": "resolution", "op": "eq", "value": "4MP"},
                        {"field": "operating_system", "op": "eq", "value": "webOS 25"},
                    ],
                    "missing_info": ["focal_length_mm"],
                }
            ],
        }
    )
    parser = LlmRequirementParser(
        llm_client=client,
        existing_block_local_safe_mode=True,
        allowed_existing_block_fields=("resolution", "focal_length_mm"),
    )

    draft = parser.enrich_existing_blocks(
        request_id="req-enrich-local-safe",
        raw_text="Tai lieu thiet bi rat dai",
        existing_blocks=[
            {
                "index": 2,
                "label": "Camera IP Dome",
                "product_type": "Camera",
                "technical_spec_text": "2 Camera IP Dome\n- Do phan giai: 4MP",
                "missing_info": ["Could not extract structured technical constraints"],
                "existing_constraint_fields": ["screen_size_inch"],
            }
        ],
        requested_product_type="Camera",
    )

    assert len(draft.blocks) == 1
    block = draft.blocks[0]
    assert [item.field for item in block.must_have] == ["resolution"]
    assert block.missing_info == ("focal_length_mm",)

    assert client.calls
    prompt_payload = json.loads(client.calls[0]["user_prompt"])
    assert "raw_text_excerpt" not in prompt_payload
    assert "structured_document" not in prompt_payload
    assert prompt_payload["allowed_fields"] == ["resolution", "focal_length_mm"]
    assert prompt_payload["existing_blocks"][0]["missing_info"] == ["Could not extract structured technical constraints"]
    assert "Only return constraints for these allowed fields" in client.calls[0]["system_prompt"]


def test_llm_requirement_parser_enrich_existing_blocks_can_fail_fast_after_first_failed_chunk() -> None:
    parser, client = _build_llm_parser(
        [
            RuntimeError("chunk timeout"),
            {
                "confidence": "0.8",
                "blocks": [
                    {"index": 3, "must_have": [{"field": "poe_ports", "op": "gte", "value": 8}]},
                ],
            },
        ]
    )
    parser = LlmRequirementParser(
        llm_client=client,
        max_existing_blocks_per_call=2,
        max_failed_existing_block_chunks=1,
    )

    try:
        parser.enrich_existing_blocks(
            request_id="req-enrich-fail-fast",
            raw_text="Tai lieu thiet bi",
            existing_blocks=[
                {"index": 1, "label": "Dau ghi", "product_type": "NVR", "technical_spec_text": "1 Dau ghi"},
                {"index": 2, "label": "Camera", "product_type": "Camera", "technical_spec_text": "2 Camera"},
                {"index": 3, "label": "Switch", "product_type": "Switch", "technical_spec_text": "3 Switch"},
            ],
            requested_product_type="Camera",
        )
        assert False, "Expected enrich_existing_blocks to fail after first failed chunk"
    except ValueError as exc:
        assert str(exc) == "LLM enrichment did not yield any valid blocks"

    assert len(client.calls) == 1


def test_technical_requirement_parser_falls_back_to_llm_when_rule_parse_fails(monkeypatch) -> None:
    llm_parser, client = _build_llm_parser(
        {
            "technical_spec_text": "1 Camera IP Dome\n- Do phan giai: 4MP",
            "product_type": "Camera",
            "confidence": 0.88,
            "blocks": [
                {
                    "index": 1,
                    "label": "Camera IP Dome",
                    "product_type": "Camera",
                    "technical_spec_text": "1 Camera IP Dome\n- Do phan giai: 4MP",
                    "confidence": 0.88,
                    "must_have": [
                        {"field": "resolution", "op": "eq", "value": "4MP"},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(llm_parser=llm_parser)

    def _raise_rule_error(**kwargs) -> RequirementParseResult:
        raise ValueError("Could not extract meaningful technical requirements from text")

    monkeypatch.setattr(parser, "_parse_text_rule_based", _raise_rule_error)

    result = parser.parse_text(
        request_id="req-llm-fallback",
        raw_text="Tai lieu scan loi",
        requested_product_type="Camera",
    )

    assert client.calls
    assert result.product_type == "Camera"
    assert result.confidence == 0.88
    assert result.blocks[0].schema.metadata["parser_backend"] == "llm"
    assert result.blocks[0].schema.must_have[0].field == "resolution"


def test_technical_requirement_parser_prefers_llm_when_rule_result_is_low_confidence() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "technical_spec_text": "1 Man hinh 27 inch\n- Do phan giai: 3840 x 2160\n- Do sang: 350 nits",
            "product_type": "Monitor",
            "confidence": 0.97,
            "blocks": [
                {
                    "index": 1,
                    "label": "Man hinh 27 inch",
                    "product_type": "Monitor",
                    "technical_spec_text": "1 Man hinh 27 inch\n- Do phan giai: 3840 x 2160\n- Do sang: 350 nits",
                    "confidence": 0.97,
                    "must_have": [
                        {"field": "screen_size_inch", "op": "eq", "value": 27, "unit": "inch"},
                        {"field": "resolution", "op": "eq", "value": "3840 x 2160"},
                        {"field": "operating_system", "op": "eq", "value": "webOS 25"},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
    )

    result = parser.parse_text(
        request_id="req-monitor-llm",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        - He dieu hanh: webOS 25
        """,
        requested_product_type="Monitor",
    )

    assert client.calls
    assert result.confidence == 0.97
    assert result.blocks[0].schema.metadata["parser_backend"] == "rule+llm"
    must_have = {item.field: item.value for item in result.blocks[0].schema.must_have}
    assert must_have["screen_size_inch"] == 27
    assert must_have["operating_system"] == "webOS 25"


def test_technical_requirement_parser_keeps_rule_block_count_when_llm_returns_fewer_blocks() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "confidence": 1.0,
            "blocks": [
                {
                    "index": 1,
                    "confidence": 1.0,
                        "must_have": [
                            {"field": "screen_size_inch", "op": "eq", "value": 27, "unit": "inch"},
                            {"field": "resolution", "op": "eq", "value": "3840 x 2160"},
                            {"field": "operating_system", "op": "eq", "value": "webOS 25"},
                        ],
                    }
                ],
            }
    )
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
    )

    result = parser.parse_text(
        request_id="req-monitor-multi",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        - He dieu hanh: webOS 25
        2 Man hinh 32 inch
        - Do phan giai: 1920 x 1080
        """,
        requested_product_type="Monitor",
    )

    assert client.calls
    assert [block.index for block in result.blocks] == [1, 2]
    assert result.blocks[0].schema.metadata["parser_backend"] == "rule+llm"
    assert result.blocks[1].schema.metadata.get("parser_backend") != "llm"
    first_must_have = {item.field: item.value for item in result.blocks[0].schema.must_have}
    second_must_have = {item.field: item.value for item in result.blocks[1].schema.must_have}
    assert first_must_have["operating_system"] == "webOS 25"
    assert second_must_have["screen_size_inch"] == 32


def test_technical_requirement_parser_keeps_rule_result_when_llm_fails() -> None:
    llm_parser, client = _build_llm_parser({}, error=RuntimeError("LLM timeout"))
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=0.95,
    )

    result = parser.parse_text(
        request_id="req-monitor-rule",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        """,
        requested_product_type="Monitor",
    )

    assert client.calls
    assert result.product_type == "Monitor"
    assert result.blocks[0].schema.device_type == "Monitor"
    assert result.blocks[0].schema.metadata.get("parser_backend") != "llm"
    assert any(item.field == "screen_size_inch" for item in result.blocks[0].schema.must_have)


def test_technical_requirement_parser_keeps_rule_constraints_when_llm_conflicts() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "confidence": 1.0,
            "blocks": [
                {
                    "index": 1,
                    "confidence": 1.0,
                        "must_have": [
                            {"field": "screen_size_inch", "op": "eq", "value": 27, "unit": "inch"},
                            {"field": "resolution", "op": "eq", "value": "1920 x 1080"},
                            {"field": "operating_system", "op": "eq", "value": "webOS 25"},
                        ],
                    }
                ],
            }
    )
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
    )

    result = parser.parse_text(
        request_id="req-monitor-rule-first",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        - He dieu hanh: webOS 25
        """,
        requested_product_type="Monitor",
    )

    assert client.calls
    assert result.blocks[0].schema.metadata["parser_backend"] == "rule+llm"
    must_have = {item.field: item.value for item in result.blocks[0].schema.must_have}
    assert must_have["screen_size_inch"] == 27
    assert must_have["resolution"] == "3840 x 2160"
    assert must_have["operating_system"] == "webOS 25"


def test_technical_requirement_parser_reclassifies_grounded_llm_should_have_without_soft_cue() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "confidence": 0.96,
            "metadata": {"notes": "assumed from product page"},
            "blocks": [
                {
                    "index": 1,
                    "confidence": 0.96,
                    "should_have": [
                        {"field": "operating_system", "op": "eq", "value": "webOS 25"},
                        {"field": "resolution", "op": "contains", "value": "4K"},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
    )

    result = parser.parse_text(
        request_id="req-llm-grounded-must",
        raw_text="""
        1 Man hinh quan sat
        - Kich co man hinh: 75 inch
        - He dieu hanh: webOS 25
        - Do phan giai: 4K
        """,
        requested_product_type="Monitor",
    )

    assert client.calls
    block = result.blocks[0]
    must_have = {item.field: item.value for item in block.schema.must_have}
    assert must_have["operating_system"] == "webOS 25"
    assert not block.schema.should_have
    assert block.schema.metadata["constraint_classification"][-1]["classification"] == "must_have"


def test_technical_requirement_parser_filters_non_technical_llm_constraints_and_metadata() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "confidence": 0.93,
            "metadata": {
                "notes": "assumed from brand defaults",
                "chunk_count": 1,
                "comment": "model guess",
            },
            "blocks": [
                {
                    "index": 1,
                    "confidence": 0.93,
                    "metadata": {
                        "notes": "assumed from category",
                        "source": "llm",
                    },
                    "must_have": [
                        {"field": "port_count", "op": "eq", "value": 24},
                        {"field": "color", "op": "eq", "value": "Trang"},
                    ],
                    "should_have": [
                        {"field": "warranty", "op": "eq", "value": "12 months"},
                        {"field": "installation_support", "op": "exists", "value": True},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
    )

    result = parser.parse_text(
        request_id="req-llm-grounding-filter",
        raw_text="""
        1 Switch 24 port
        - 24 cong RJ45 10/100/1000 Mbps
        - Mau sac: Trang
        - Bao hanh 1 doi 1 trong 12 thang tai noi lap dat
        """,
        requested_product_type="Network switch",
    )

    assert client.calls
    block = result.blocks[0]
    must_have = {item.field: item.value for item in block.schema.must_have}
    assert must_have["port_count"] == 24
    assert "warranty" not in must_have
    assert "installation_support" not in must_have
    assert "color" not in must_have
    assert not block.schema.should_have
    assert block.schema.metadata["parser_backend"] == "rule+llm"
    assert "notes" not in block.schema.metadata["llm_parse_metadata"]
    assert block.schema.metadata["llm_parse_metadata"]["source"] == "llm"
    assert block.schema.metadata["llm_parse_metadata"]["grounding_dropped_constraint_count"] == 3
    assert "notes" not in block.schema.metadata["llm_response_metadata"]
    assert block.schema.metadata["llm_response_metadata"]["chunk_count"] == 1


def test_technical_requirement_parser_keeps_rule_result_when_llm_enrichment_has_no_grounded_technical_constraints() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "confidence": 0.9,
            "blocks": [
                {
                    "index": 1,
                    "confidence": 0.9,
                    "must_have": [
                        {"field": "color", "op": "eq", "value": "Trang"},
                    ],
                    "should_have": [
                        {"field": "warranty", "op": "eq", "value": "12 months"},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
    )

    result = parser.parse_text(
        request_id="req-llm-no-useful-constraints",
        raw_text="""
        1 Thanh gia bat camera
        - Mau sac: Trang
        - Bao hanh 12 thang
        """,
        requested_product_type="Camera accessory",
    )

    assert client.calls
    block = result.blocks[0]
    assert block.schema.metadata.get("parser_backend") != "rule+llm"
    assert not block.schema.must_have
    assert block.schema.missing_info == ("Could not extract structured technical constraints",)


def test_technical_requirement_parser_marks_codex_enriched_blocks() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "technical_spec_text": "1 Man hinh 27 inch\n- Do phan giai: 3840 x 2160\n- He dieu hanh: webOS 25",
            "product_type": "Monitor",
            "confidence": 0.97,
            "blocks": [
                {
                    "index": 1,
                    "label": "Man hinh 27 inch",
                    "product_type": "Monitor",
                    "technical_spec_text": "1 Man hinh 27 inch\n- Do phan giai: 3840 x 2160\n- He dieu hanh: webOS 25",
                    "confidence": 0.97,
                    "must_have": [
                        {"field": "screen_size_inch", "op": "eq", "value": 27, "unit": "inch"},
                        {"field": "resolution", "op": "eq", "value": "3840 x 2160"},
                        {"field": "operating_system", "op": "eq", "value": "webOS 25"},
                    ],
                }
            ],
        }
    )
    client.provider_name = "codex"
    client._model = "gpt-5.2"
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
    )

    result = parser.parse_text(
        request_id="req-llm-codex-provider",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        - He dieu hanh: webOS 25
        """,
        requested_product_type="Monitor",
    )

    metadata = result.blocks[0].schema.metadata
    assert metadata["parser_backend"] == "rule+llm"
    assert metadata["llm_enrichment_applied"] is True
    assert metadata["llm_provider"] == "codex"
    assert metadata["llm_model"] == "gpt-5.2"
    assert metadata["llm_parse_metadata"]["llm_provider"] == "codex"
    assert metadata["llm_response_metadata"]["llm_provider"] == "codex"


def test_technical_requirement_parser_local_safe_mode_only_targets_blocks_with_missing_info() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "confidence": 0.92,
            "blocks": [
                {
                    "index": 2,
                    "confidence": 0.92,
                    "must_have": [
                        {"field": "dimensions", "op": "contains", "value": "600 x 450 x 350"},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=llm_parser,
        llm_fallback_min_confidence=1.0,
        llm_enrichment_missing_info_only=True,
    )

    rule_result = parser._parse_text_rule_based(
        request_id="req-llm-missing-only",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        2 Tu rack 6u
        - Kich thuoc: 600 x 450 x 350 mm
        """,
    )
    result = parser._enrich_rule_result_with_llm(
        request_id="req-llm-missing-only",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        2 Tu rack 6u
        - Kich thuoc: 600 x 450 x 350 mm
        """,
        rule_result=rule_result,
    )

    assert client.calls
    prompt_payload = json.loads(client.calls[0]["user_prompt"])
    assert [block["index"] for block in prompt_payload["existing_blocks"]] == [2]
    assert prompt_payload["existing_blocks"][0]["missing_info"] == ["Could not extract structured technical constraints"]

    assert result.blocks[0].schema.metadata.get("parser_backend") != "rule+llm"
    assert result.blocks[1].schema.metadata["parser_backend"] == "rule+llm"
    must_have = {item.field: item.value for item in result.blocks[1].schema.must_have}
    assert must_have["dimensions"] == "600 x 450 x 350"


def test_technical_requirement_parser_local_safe_mode_targets_camera_field_gaps_without_missing_info() -> None:
    llm_parser, client = _build_llm_parser(
        {
            "confidence": 0.91,
            "blocks": [
                {
                    "index": 1,
                    "confidence": 0.91,
                    "must_have": [
                        {"field": "focal_length_mm", "op": "eq", "value": 3.6, "unit": "mm"},
                        {"field": "video_compression", "op": "contains", "value": "H.265, H.264"},
                        {"field": "ir_range_m", "op": "gte", "value": 30, "unit": "m"},
                        {"field": "wdr_support", "op": "eq", "value": True},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=LlmRequirementParser(
            llm_client=client,
            existing_block_local_safe_mode=True,
            allowed_existing_block_fields=(
                "sensor_format",
                "resolution",
                "frame_rate_fps",
                "focal_length_mm",
                "ir_range_m",
                "video_compression",
                "wdr_support",
                "poe_support",
                "protection_rating",
            ),
        ),
        llm_fallback_min_confidence=1.0,
        llm_enrichment_missing_info_only=True,
    )

    result = parser.parse_text(
        request_id="req-llm-camera-field-gaps",
        raw_text="""
        1 Camera giám sát
        - Cảm biến tối thiểu 1/2.9" 4MP PS CMOS, 4 MP (2688 x 1520) @25/30 fps
        - Hỗ trợ chuẩn H.265, H.264 encoding
        - WDR (≥120dB), Day/Night (ICR), 3D NR
        - Hỗ trợ tối thiểu Dual stream, 3.6 mm Fixed Lens và dải IR tối thiểu 30 Mtr
        - 12 VDC/PoE (802.3af), IP67
        """,
        requested_product_type="Camera",
    )

    assert client.calls
    prompt_payload = json.loads(client.calls[0]["user_prompt"])
    assert prompt_payload["existing_blocks"][0]["missing_info"] == []
    assert prompt_payload["existing_blocks"][0]["target_fields"] == [
        "focal_length_mm",
        "ir_range_m",
        "video_compression",
        "wdr_support",
    ]

    block = result.blocks[0]
    assert block.schema.metadata["parser_backend"] == "rule+llm"
    must_have = {item.field: item.value for item in block.schema.must_have}
    should_have = {item.field: item.value for item in block.schema.should_have}
    assert must_have["focal_length_mm"] == 3.6
    assert must_have["ir_range_m"] == 30
    assert should_have["video_compression"] == "H.265, H.264"
    assert should_have["wdr_support"] is True


def test_technical_requirement_parser_hybrid_runs_secondary_only_on_remaining_missing_blocks() -> None:
    primary_llm_parser, primary_client = _build_llm_parser(
        {
            "confidence": 0.8,
            "blocks": [
                {
                    "index": 2,
                    "confidence": 0.8,
                    "must_have": [
                        {"field": "dimensions", "op": "eq", "value": "30 x 54 x 50", "unit": "cm"},
                    ],
                }
            ],
        }
    )
    secondary_llm_parser, secondary_client = _build_llm_parser(
        {
            "confidence": 0.94,
            "blocks": [
                {
                    "index": 3,
                    "confidence": 0.94,
                    "must_have": [
                        {"field": "dimensions", "op": "eq", "value": "300 x 220 x 120", "unit": "mm"},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=primary_llm_parser,
        llm_secondary_parser=secondary_llm_parser,
        llm_fallback_min_confidence=1.0,
        llm_enrichment_missing_info_only=True,
        secondary_llm_enrichment_missing_info_only=True,
    )

    result = parser.parse_text(
        request_id="req-llm-hybrid",
        raw_text="""
        1 Man hinh 27 inch
        - Do phan giai: 3840 x 2160
        2 Tu rack 6u
        - Kich thuoc: 30 x 54 x 50 cm
        3 Tu dien ngoai troi co mai che
        - Kich thuoc: 300 x 220 x 120 mm
        """,
    )

    assert primary_client.calls
    assert secondary_client.calls
    secondary_prompt = json.loads(secondary_client.calls[0]["user_prompt"])
    assert [block["index"] for block in secondary_prompt["existing_blocks"]] == [3]

    assert result.blocks[0].schema.metadata.get("parser_backend") != "rule+llm"
    assert result.blocks[1].schema.metadata["parser_backend"] == "rule+llm"
    assert result.blocks[2].schema.metadata["parser_backend"] == "rule+llm"
    rack_constraints = {item.field: item.value for item in result.blocks[1].schema.must_have}
    electrical_constraints = {item.field: item.value for item in result.blocks[2].schema.must_have}
    assert rack_constraints["dimensions"] == "30 x 54 x 50"
    assert electrical_constraints["dimensions"] == "300 x 220 x 120"


def test_technical_requirement_parser_rule_failure_prefers_secondary_llm_full_parse_when_available(monkeypatch) -> None:
    primary_llm_parser, primary_client = _build_llm_parser(
        {
            "technical_spec_text": "bad local parse",
            "product_type": "Camera",
            "confidence": 0.4,
            "blocks": [
                {
                    "index": 1,
                    "label": "Local Item",
                    "product_type": "Camera",
                    "technical_spec_text": "bad local parse",
                }
            ],
        }
    )
    secondary_llm_parser, secondary_client = _build_llm_parser(
        {
            "technical_spec_text": "1 Camera IP Dome\n- Do phan giai: 4MP",
            "product_type": "Camera",
            "confidence": 0.88,
            "blocks": [
                {
                    "index": 1,
                    "label": "Camera IP Dome",
                    "product_type": "Camera",
                    "technical_spec_text": "1 Camera IP Dome\n- Do phan giai: 4MP",
                    "confidence": 0.88,
                    "must_have": [
                        {"field": "resolution", "op": "eq", "value": "4MP"},
                    ],
                }
            ],
        }
    )
    parser = TechnicalRequirementParser(
        llm_parser=primary_llm_parser,
        llm_secondary_parser=secondary_llm_parser,
        llm_fallback_min_confidence=1.0,
        llm_enrichment_missing_info_only=True,
        secondary_llm_enrichment_missing_info_only=True,
    )

    def _raise_rule_error(**kwargs) -> RequirementParseResult:
        raise ValueError("Could not extract meaningful technical requirements from text")

    monkeypatch.setattr(parser, "_parse_text_rule_based", _raise_rule_error)

    result = parser.parse_text(
        request_id="req-llm-secondary-fallback",
        raw_text="Tai lieu scan loi",
        requested_product_type="Camera",
    )

    assert not primary_client.calls
    assert secondary_client.calls
    assert result.blocks[0].schema.metadata["parser_backend"] == "llm"
    assert result.blocks[0].schema.must_have[0].field == "resolution"
