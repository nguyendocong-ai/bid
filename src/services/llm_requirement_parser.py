from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

from src.files.structured_document import StructuredDocument
from src.services.requirement_schema import RequirementConstraint, RequirementSourceFile

LLM_REQUIREMENT_PARSER_VERSION = 1
DEFAULT_LLM_REQUIREMENT_SCHEMA_HINT: dict[str, Any] = {
    "type": "object",
    "required": ["technical_spec_text", "blocks"],
    "properties": {
        "technical_spec_text": {"type": "string"},
        "product_type": {"type": "string"},
        "confidence": {"type": "number"},
        "blocks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index", "label", "technical_spec_text"],
                "properties": {
                    "index": {"type": "integer"},
                    "label": {"type": "string"},
                    "product_type": {"type": "string"},
                    "technical_spec_text": {"type": "string"},
                    "context": {"type": "string"},
                    "quantity": {"type": "integer"},
                    "confidence": {"type": "number"},
                    "must_have": {"type": "array"},
                    "should_have": {"type": "array"},
                    "exclusions": {"type": "array"},
                    "missing_info": {"type": "array"},
                    "metadata": {"type": "object"},
                },
            },
        },
    },
}

EXISTING_BLOCK_ENRICHMENT_SCHEMA_HINT: dict[str, Any] = {
    "type": "object",
    "required": ["blocks"],
    "properties": {
        "confidence": {"type": "number"},
        "metadata": {"type": "object"},
        "blocks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index"],
                "properties": {
                    "index": {"type": "integer"},
                    "product_type": {"type": "string"},
                    "context": {"type": "string"},
                    "quantity": {"type": "integer"},
                    "confidence": {"type": "number"},
                    "must_have": {"type": "array"},
                    "should_have": {"type": "array"},
                    "exclusions": {"type": "array"},
                    "missing_info": {"type": "array"},
                    "metadata": {"type": "object"},
                },
            },
        },
    },
}


class RequirementLLMClient(Protocol):
    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """Return a JSON-like mapping produced by the LLM."""


@dataclass(frozen=True)
class LlmRequirementBlockDraft:
    index: int
    label: str
    product_type: str
    technical_spec_text: str
    must_have: tuple[RequirementConstraint, ...] = ()
    should_have: tuple[RequirementConstraint, ...] = ()
    exclusions: tuple[RequirementConstraint, ...] = ()
    missing_info: tuple[str, ...] = ()
    context: str | None = None
    quantity: int | None = None
    confidence: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LlmRequirementParseDraft:
    technical_spec_text: str
    product_type: str
    confidence: float
    blocks: tuple[LlmRequirementBlockDraft, ...]
    metadata: dict[str, Any] = field(default_factory=dict)


class LlmRequirementParser:
    SYSTEM_PROMPT = """
You extract structured technical requirements from Vietnamese procurement documents (Hồ sơ mời thầu).
Return one JSON object only.
Never add markdown fences.
Never invent requirements that are not grounded in the text.
Split independent devices into separate blocks. Independent devices are usually numbered (STT) or listed in a table (Bảng danh mục hàng hóa).
IMPORTANT: PDF extraction often breaks sentences into multiple lines and adds redundant bullet points (•, -, *). You MUST reconstruct these into coherent, human-readable sentences and remove the redundant layout artifacts.
For each device, identify its name (label), product type, and all technical specifications.
Use must_have for explicit mandatory requirements (e.g., "Tối thiểu", "Ít nhất", ">= ", "phải có").
Use should_have only for explicit preference cues such as "ưu tiên", "khuyến nghị", "đề xuất".
Use exclusions only for explicit negative cues such as "không chấp nhận", "loại trừ", "must not".
Use normalized operators such as eq, gte, lte, contains, not_contains, in, not_in, between, exists.
If a detail is unclear, leave the constraint out and record it in missing_info.

IMPORTANT: For hardware like Cameras, Servers, Switches, or Monitors, be very precise about units (GB, Mbps, MP, Inch).
IMPORTANT: For any AI, smart, or video analytics features (e.g., ANPR, SMD, Face Detection, Intrusion, Perimeter Protection, ...):
3. CHỈ VỚI thiết bị Camera/NVR: Gộp tất cả các tính năng phân tích/thông minh (VCA, AI, phát hiện chuyển động, ...) vào một mục duy nhất là "Tính năng phân tích".
4. Với các thiết bị khác (Máy tính, Màn hình, ...): Sử dụng các nhãn kỹ thuật tiêu chuẩn (ví dụ: Màn hình, Cổng kết nối, Hiệu năng, ...). KHÔNG đưa thông số màn hình vào "Tính năng phân tích".
""".strip()

    ENRICH_EXISTING_BLOCKS_SYSTEM_PROMPT = """
Bạn là chuyên gia xử lý dữ liệu Hồ sơ mời thầu Việt Nam.
Nhiệm vụ: Làm giàu và chỉnh sửa các khối (blocks) kỹ thuật đã được phân đoạn.

QUY TẮC BẮT BUỘC:
1. Trả về DUY NHẤT một đối tượng JSON. Không giải thích, không dùng markdown fences, KHÔNG dùng comment (// hoặc /* */) bên trong JSON.
2. KHÔNG tự chế ra yêu cầu không có trong văn bản gốc.
3. BẮT BUỘC giữ nguyên chỉ số 'index' của các khối.
4. KHÔNG gộp, tách, hoặc đổi thứ tự các khối.

QUAN TRỌNG NHẤT (XỬ LÝ LAYOUT):
Văn bản trích xuất từ PDF thường bị lỗi xuống dòng lung tung (ví dụ: "Cổng kết nối\ncủa màn hình").
=> Bạn BẮT BUỘC phải ghép các dòng bị xé lẻ này thành một câu hoàn chỉnh, trơn tru trong trường 'technical_spec_text'. 
=> Xóa bỏ các dấu đầu dòng dư thừa (•, -, *).

Ví dụ làm sạch:
Gốc: "Cổng kết nối\ncủa màn hình:\n- RJ45x1\n- HDMI x 2"
Sạch: "Cổng kết nối của màn hình: RJ45x1, HDMI x 2"

Trích xuất tiêu chí (constraints) cho từng khối:
- must_have: Các yêu cầu bắt buộc (Tối thiểu, >=, phải có...).
- should_have: Các yêu cầu ưu tiên (khuyến nghị, ưu tiên...).
- exclusions: Các yêu cầu loại trừ (không chấp nhận, không bao gồm...).
- Toán tử: eq, gte, lte, contains, not_contains, in, not_in, between, exists.
- Nếu thiếu thông tin, hãy ghi chú vào 'missing_info'.

LƯU Ý: Đối với các tính năng AI/Phân tích video (ANPR, SMD, Face Detection...), luôn dùng trường 'analytics' và nhãn tiếng Việt 'Tính năng phân tích:'.
""".strip()

    def __init__(
        self,
        *,
        llm_client: RequirementLLMClient,
        logger: Any | None = None,
        max_raw_text_chars: int = 24_000,
        max_structured_rows: int = 40,
        max_existing_blocks_per_call: int = 6,
        max_failed_existing_block_chunks: int | None = None,
        existing_block_local_safe_mode: bool = False,
        allowed_existing_block_fields: tuple[str, ...] | None = None,
    ) -> None:
        self._llm_client = llm_client
        self._logger = logger
        self._max_raw_text_chars = max(2_000, int(max_raw_text_chars or 24_000))
        self._max_structured_rows = max(5, int(max_structured_rows or 40))
        self._max_existing_blocks_per_call = max(1, int(max_existing_blocks_per_call or 2))
        self._existing_block_local_safe_mode = bool(existing_block_local_safe_mode)
        self._allowed_existing_block_fields = tuple(
            dict.fromkeys(
                str(field or "").strip().lower()
                for field in (allowed_existing_block_fields or ())
                if str(field or "").strip()
            )
        )
        if max_failed_existing_block_chunks is None:
            self._max_failed_existing_block_chunks: int | None = None
        else:
            self._max_failed_existing_block_chunks = max(1, int(max_failed_existing_block_chunks or 1))

    def parse_text(
        self,
        *,
        request_id: str,
        raw_text: str,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
        structured_document: StructuredDocument | None = None,
        technical_spec_hint: str | None = None,
    ) -> LlmRequirementParseDraft:
        cleaned_request_id = str(request_id or "").strip()
        if not cleaned_request_id:
            raise ValueError("request_id is required")

        source_text = str(raw_text or "").strip()
        if not source_text:
            raise ValueError("raw_text is required")

        normalized_source_file: RequirementSourceFile | None = None
        if source_file is not None:
            normalized_source_file = RequirementSourceFile.from_dict(source_file)

        prompt = self._build_user_prompt(
            request_id=cleaned_request_id,
            raw_text=source_text,
            source_file=normalized_source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
            technical_spec_hint=technical_spec_hint,
        )
        payload = self._llm_client.generate_json(
            system_prompt=self.SYSTEM_PROMPT,
            user_prompt=prompt,
            schema_hint=DEFAULT_LLM_REQUIREMENT_SCHEMA_HINT,
        )
        return self._normalize_payload(
            payload=payload,
            requested_product_type=requested_product_type,
        )

    def enrich_existing_blocks(
        self,
        *,
        request_id: str,
        raw_text: str,
        existing_blocks: list[Mapping[str, Any]],
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
        structured_document: StructuredDocument | None = None,
        technical_spec_hint: str | None = None,
    ) -> LlmRequirementParseDraft:
        cleaned_request_id = str(request_id or "").strip()
        if not cleaned_request_id:
            raise ValueError("request_id is required")

        source_text = str(raw_text or "").strip()
        if not source_text:
            raise ValueError("raw_text is required")

        normalized_blocks = self._normalize_existing_blocks(existing_blocks)
        if not normalized_blocks:
            raise ValueError("existing_blocks must contain at least one block")

        normalized_source_file: RequirementSourceFile | None = None
        if source_file is not None:
            normalized_source_file = RequirementSourceFile.from_dict(source_file)

        all_blocks: list[LlmRequirementBlockDraft] = []
        chunk_confidences: list[float] = []
        chunk_metadata: list[dict[str, Any]] = []
        chunk_failures: list[dict[str, Any]] = []

        for chunk_number, block_chunk in enumerate(
            self._chunk_blocks(normalized_blocks, chunk_size=self._max_existing_blocks_per_call),
            start=1,
        ):
            # Rút gọn văn bản trong từng block để giảm tải cho LLM
            blocks_to_send = []
            for b in block_chunk:
                b_copy = dict(b)
                spec_text = str(b_copy.get("technical_spec_text") or "").strip()
                if len(spec_text) > 3000:
                    b_copy["technical_spec_text"] = spec_text[:2800] + "... [TRUNCATED]"
                blocks_to_send.append(b_copy)

            try:
                chunk_draft = self._enrich_existing_block_chunk(
                    request_id=cleaned_request_id,
                    raw_text=source_text,
                    existing_blocks=blocks_to_send,
                    source_file=normalized_source_file,
                    requested_product_type=requested_product_type,
                    structured_document=structured_document,
                    technical_spec_hint=technical_spec_hint,
                )
            except Exception as exc:
                self._log_existing_block_enrichment_failure(
                    request_id=cleaned_request_id,
                    chunk_number=chunk_number,
                    block_indexes=[int(block["index"]) for block in block_chunk],
                    error=exc,
                )
                chunk_failures.append(
                    {
                        "chunk_number": chunk_number,
                        "block_indexes": [int(block["index"]) for block in block_chunk],
                        "error": str(exc),
                    }
                )
                if (
                    self._max_failed_existing_block_chunks is not None
                    and len(chunk_failures) >= self._max_failed_existing_block_chunks
                ):
                    self._log_existing_block_enrichment_abort(
                        request_id=cleaned_request_id,
                        attempted_chunk_count=chunk_number,
                        failed_chunk_count=len(chunk_failures),
                    )
                    break
                continue

            all_blocks.extend(chunk_draft.blocks)
            chunk_confidences.append(float(chunk_draft.confidence or 0.0))
            chunk_metadata.append(dict(chunk_draft.metadata))

        if not all_blocks:
            raise ValueError("LLM enrichment did not yield any valid blocks")

        all_blocks.sort(key=lambda block: (block.index, block.label))
        overall_confidence = (
            round(sum(chunk_confidences) / max(1, len(chunk_confidences)), 4)
            if chunk_confidences
            else 0.0
        )
        combined_metadata: dict[str, Any] = {
            "llm_parser_version": LLM_REQUIREMENT_PARSER_VERSION,
            "enrichment_mode": "existing_blocks",
            "chunk_count": len(chunk_metadata) + len(chunk_failures),
            "successful_chunk_count": len(chunk_metadata),
            "failed_chunk_count": len(chunk_failures),
        }
        combined_metadata.update(self._llm_provider_metadata())
        if chunk_failures:
            combined_metadata["chunk_failures"] = chunk_failures
        if chunk_metadata:
            combined_metadata["chunk_metadata"] = chunk_metadata

        return LlmRequirementParseDraft(
            technical_spec_text=str(technical_spec_hint or "").strip()
            or "\n\n".join(
                str(block.technical_spec_text or "").strip()
                for block in all_blocks
                if str(block.technical_spec_text or "").strip()
            ).strip(),
            product_type=str(requested_product_type or "").strip() or self._summarize_product_type(all_blocks),
            confidence=max(0.0, min(overall_confidence, 1.0)),
            blocks=tuple(all_blocks),
            metadata=combined_metadata,
        )

    def _enrich_existing_block_chunk(
        self,
        *,
        request_id: str,
        raw_text: str,
        existing_blocks: list[dict[str, Any]],
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
        structured_document: StructuredDocument | None,
        technical_spec_hint: str | None,
    ) -> LlmRequirementParseDraft:
        prompt = self._build_existing_block_enrichment_prompt(
            request_id=request_id,
            raw_text=raw_text,
            existing_blocks=existing_blocks,
            source_file=source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
            technical_spec_hint=technical_spec_hint,
        )
        payload = self._llm_client.generate_json(
            system_prompt=self._build_existing_block_enrichment_system_prompt(),
            user_prompt=prompt,
            schema_hint=EXISTING_BLOCK_ENRICHMENT_SCHEMA_HINT,
        )
        return self._normalize_existing_block_enrichment_payload(
            payload=payload,
            existing_blocks=existing_blocks,
            requested_product_type=requested_product_type,
            technical_spec_hint=technical_spec_hint,
        )

    def _build_user_prompt(
        self,
        *,
        request_id: str,
        raw_text: str,
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
        structured_document: StructuredDocument | None,
        technical_spec_hint: str | None,
    ) -> str:
        prompt_payload = {
            "request_id": request_id,
            "requested_product_type": str(requested_product_type or "").strip() or None,
            "source_file": source_file.to_dict() if source_file is not None else None,
            "technical_spec_hint": self._truncate_text(technical_spec_hint),
            "raw_text": self._truncate_text(raw_text),
            "structured_document": self._summarize_structured_document(structured_document),
            "response_contract": {
                "technical_spec_text": "string",
                "product_type": "string",
                "confidence": "0..1",
                "blocks": [
                    {
                        "index": "int",
                        "label": "string",
                        "product_type": "string",
                        "technical_spec_text": "string",
                        "context": "string|null",
                        "quantity": "int|null",
                        "confidence": "0..1",
                        "must_have": [
                            {
                                "field": "snake_case field name",
                                "op": "eq|gte|lte|contains|not_contains|in|not_in|between|exists",
                                "value": "json scalar or array",
                                "unit": "string|null",
                                "description": "string|null",
                                "confidence": "0..1|null",
                            }
                        ],
                        "should_have": [],
                        "exclusions": [],
                        "missing_info": ["string"],
                        "metadata": {"notes": "optional"},
                    }
                ],
            },
        }
        return json.dumps(prompt_payload, ensure_ascii=False, indent=2)

    def _build_existing_block_enrichment_prompt(
        self,
        *,
        request_id: str,
        raw_text: str,
        existing_blocks: list[dict[str, Any]],
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
        structured_document: StructuredDocument | None,
        technical_spec_hint: str | None,
    ) -> str:
        if self._existing_block_local_safe_mode:
            prompt_payload = {
                "request_id": request_id,
                "instruction": "TUYỆT ĐỐI KHÔNG copy các chuỗi ví dụ như 'string' hay 'json scalar'. Hãy điền dữ liệu thực tế trích xuất được.",
                "requested_product_type": str(requested_product_type or "").strip() or None,
                "allowed_fields": list(self._allowed_existing_block_fields) or None,
                "existing_blocks": existing_blocks,
                "response_contract": {
                    "blocks": [
                        {
                            "index": "Bắt buộc: index của block đang xử lý",
                            "technical_spec_text": "văn bản đã được làm sạch và nối dòng hoàn chỉnh (merged lines)",
                            "must_have": [
                                {
                                    "field": "allowed snake_case field name only",
                                    "op": "eq|gte|lte|contains|not_contains|in|not_in|between|exists",
                                    "value": "json scalar or array",
                                    "unit": "string|null",
                                },
                            ],
                            "missing_info": ["string"],
                        }
                    ],
                },
            }
            return json.dumps(prompt_payload, ensure_ascii=False, indent=2)

        prompt_payload = {
            "instruction": "Reconstruct sentences that were broken by PDF layout issues and remove redundant bullet points to produce a clean 'technical_spec_text' for each block.",
            "request_id": request_id,
            "requested_product_type": str(requested_product_type or "").strip() or None,
            "source_file": source_file.to_dict() if source_file is not None else None,
            "technical_spec_hint": self._truncate_text(technical_spec_hint, limit=4_000),
            "raw_text_excerpt": self._truncate_text(raw_text, limit=3_000),
            "structured_document": self._summarize_structured_document(structured_document),
            "existing_blocks": existing_blocks,
            "allowed_fields": list(self._allowed_existing_block_fields) or None,
            "response_contract": {
                "confidence": "0..1",
                "blocks": [
                    {
                        "index": "existing block index only",
                        "product_type": "string|null",
                        "context": "string|null",
                        "quantity": "int|null",
                        "confidence": "0..1",
                        "must_have": [
                            {
                                "field": "snake_case field name",
                                "op": "eq|gte|lte|contains|not_contains|in|not_in|between|exists",
                                "value": "json scalar or array",
                                "unit": "string|null",
                                "description": "string|null",
                                "confidence": "0..1|null",
                            }
                        ],
                        "should_have": [],
                        "exclusions": [],
                        "missing_info": ["string"],
                        "metadata": {"notes": "optional"},
                    }
                ],
            },
        }
        return json.dumps(prompt_payload, ensure_ascii=False, indent=2)

    def _build_existing_block_enrichment_system_prompt(self) -> str:
        if not self._allowed_existing_block_fields:
            return (
                f"{self.ENRICH_EXISTING_BLOCKS_SYSTEM_PROMPT}\n"
                "If a block provides target_fields, prioritize extracting those fields first."
            )
        allowed_fields = ", ".join(self._allowed_existing_block_fields)
        return (
            f"{self.ENRICH_EXISTING_BLOCKS_SYSTEM_PROMPT}\n"
            f"Only return constraints for these allowed fields: {allowed_fields}.\n"
            "If a block provides target_fields, prioritize extracting those fields first.\n"
            "If a block does not explicitly mention one of those fields, return empty constraint arrays for that block."
        )

    def _normalize_payload(
        self,
        *,
        payload: Mapping[str, Any],
        requested_product_type: str | None,
    ) -> LlmRequirementParseDraft:
        if not isinstance(payload, Mapping):
            raise TypeError("LLM payload must be a mapping")

        provider_metadata = self._llm_provider_metadata()
        requested = str(requested_product_type or "").strip()
        top_product_type = str(payload.get("product_type") or requested).strip()
        top_technical_spec_text = str(
            payload.get("technical_spec_text")
            or payload.get("technical_spec")
            or ""
        ).strip()

        raw_blocks = payload.get("blocks")
        if not isinstance(raw_blocks, list) or not raw_blocks:
            if any(key in payload for key in ("must_have", "should_have", "exclusions", "label")):
                raw_blocks = [dict(payload)]
            else:
                raise ValueError("LLM payload must contain at least one block")

        blocks: list[LlmRequirementBlockDraft] = []
        for order, raw_block in enumerate(raw_blocks, start=1):
            if not isinstance(raw_block, Mapping):
                continue
            index = self._coerce_positive_int(raw_block.get("index"), default=order)
            label = str(raw_block.get("label") or raw_block.get("device_name") or raw_block.get("title") or "").strip()
            if not label:
                label = f"Item {index}"
            block_product_type = str(raw_block.get("product_type") or top_product_type or requested).strip()
            block_text = str(
                raw_block.get("technical_spec_text")
                or raw_block.get("text")
                or raw_block.get("technical_spec")
                or ""
            ).strip()
            if not block_text:
                block_text = top_technical_spec_text

            block_metadata = self._coerce_metadata(raw_block.get("metadata"))
            block_metadata.update(provider_metadata)
            block = LlmRequirementBlockDraft(
                index=index,
                label=label,
                product_type=block_product_type,
                technical_spec_text=block_text,
                must_have=self._coerce_constraints(raw_block.get("must_have") or raw_block.get("constraints")),
                should_have=self._coerce_constraints(raw_block.get("should_have")),
                exclusions=self._coerce_constraints(raw_block.get("exclusions")),
                missing_info=self._coerce_missing_info(raw_block.get("missing_info")),
                context=str(raw_block.get("context") or "").strip() or None,
                quantity=self._coerce_optional_positive_int(raw_block.get("quantity")),
                confidence=self._coerce_confidence(raw_block.get("confidence"), default=0.0),
                metadata=block_metadata,
            )
            blocks.append(block)

        if not blocks:
            raise ValueError("LLM payload did not yield any valid blocks")

        if not top_technical_spec_text:
            top_technical_spec_text = "\n\n".join(
                block.technical_spec_text
                for block in blocks
                if str(block.technical_spec_text or "").strip()
            ).strip()

        if not top_product_type:
            top_product_type = requested or self._summarize_product_type(blocks)

        confidence = self._coerce_confidence(payload.get("confidence"), default=-1.0)
        if confidence < 0.0:
            confidence = round(
                sum(max(0.0, block.confidence) for block in blocks) / max(1, len(blocks)),
                4,
            )

        metadata = self._coerce_metadata(payload.get("metadata"))
        metadata.setdefault("llm_parser_version", LLM_REQUIREMENT_PARSER_VERSION)
        metadata.update(provider_metadata)
        return LlmRequirementParseDraft(
            technical_spec_text=top_technical_spec_text,
            product_type=top_product_type,
            confidence=max(0.0, min(confidence, 1.0)),
            blocks=tuple(blocks),
            metadata=metadata,
        )

    def _normalize_existing_block_enrichment_payload(
        self,
        *,
        payload: Mapping[str, Any],
        existing_blocks: list[dict[str, Any]],
        requested_product_type: str | None,
        technical_spec_hint: str | None,
    ) -> LlmRequirementParseDraft:
        if not isinstance(payload, Mapping):
            raise TypeError("LLM payload must be a mapping")

        provider_metadata = self._llm_provider_metadata()
        requested = str(requested_product_type or "").strip()
        existing_by_index = {
            self._coerce_positive_int(block.get("index"), default=order): block
            for order, block in enumerate(existing_blocks, start=1)
        }
        raw_blocks = payload.get("blocks")
        if not isinstance(raw_blocks, list) or not raw_blocks:
            raise ValueError("LLM payload must contain at least one block")

        blocks: list[LlmRequirementBlockDraft] = []
        for raw_block in raw_blocks:
            if not isinstance(raw_block, Mapping):
                continue
            index = self._coerce_positive_int(raw_block.get("index"), default=1)
            base_block = existing_by_index.get(index)
            if base_block is None:
                continue
            block_product_type = str(
                raw_block.get("product_type")
                or base_block.get("product_type")
                or requested
                or ""
            ).strip()
            block_metadata = self._coerce_metadata(raw_block.get("metadata"))
            block_metadata.update(provider_metadata)
            block_text = str(raw_block.get("technical_spec_text") or "").strip()
            if not block_text:
                block_text = str(base_block.get("technical_spec_text") or "").strip()

            block = LlmRequirementBlockDraft(
                index=index,
                label=str(base_block.get("label") or f"Item {index}").strip() or f"Item {index}",
                product_type=block_product_type,
                technical_spec_text=block_text,
                must_have=self._filter_existing_block_constraints(
                    self._coerce_constraints(raw_block.get("must_have") or raw_block.get("constraints"))
                ),
                should_have=self._filter_existing_block_constraints(
                    self._coerce_constraints(raw_block.get("should_have"))
                ),
                exclusions=self._filter_existing_block_constraints(
                    self._coerce_constraints(raw_block.get("exclusions"))
                ),
                missing_info=self._coerce_missing_info(raw_block.get("missing_info")),
                context=(
                    str(raw_block.get("context") or base_block.get("context") or "").strip()
                    or None
                ),
                quantity=(
                    self._coerce_optional_positive_int(raw_block.get("quantity"))
                    or self._coerce_optional_positive_int(base_block.get("quantity"))
                ),
                confidence=self._coerce_confidence(raw_block.get("confidence"), default=0.0),
                metadata=block_metadata,
            )
            blocks.append(block)

        if not blocks:
            raise ValueError("LLM payload did not yield any valid enrichment blocks")

        top_technical_spec_text = str(
            payload.get("technical_spec_text")
            or technical_spec_hint
            or "\n\n".join(
                str(block.get("technical_spec_text") or "").strip()
                for block in existing_blocks
                if str(block.get("technical_spec_text") or "").strip()
            )
        ).strip()
        top_product_type = str(payload.get("product_type") or requested).strip()
        if not top_product_type:
            top_product_type = self._summarize_product_type(blocks)

        confidence = self._coerce_confidence(payload.get("confidence"), default=-1.0)
        if confidence < 0.0:
            confidence = round(
                sum(max(0.0, block.confidence) for block in blocks) / max(1, len(blocks)),
                4,
            )

        metadata = self._coerce_metadata(payload.get("metadata"))
        metadata.setdefault("llm_parser_version", LLM_REQUIREMENT_PARSER_VERSION)
        metadata["enrichment_mode"] = "existing_blocks"
        metadata.update(provider_metadata)
        return LlmRequirementParseDraft(
            technical_spec_text=top_technical_spec_text,
            product_type=top_product_type,
            confidence=max(0.0, min(confidence, 1.0)),
            blocks=tuple(blocks),
            metadata=metadata,
        )

    def _normalize_existing_blocks(self, existing_blocks: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
        normalized_blocks: list[dict[str, Any]] = []
        for order, raw_block in enumerate(existing_blocks, start=1):
            if not isinstance(raw_block, Mapping):
                continue
            index = self._coerce_positive_int(raw_block.get("index"), default=order)
            label = str(raw_block.get("label") or raw_block.get("device_name") or f"Item {index}").strip() or f"Item {index}"
            block_text = str(raw_block.get("technical_spec_text") or raw_block.get("text") or "").strip()
            if not block_text:
                continue
            normalized_blocks.append(
                {
                    "index": index,
                    "label": label,
                    "product_type": str(raw_block.get("product_type") or "").strip() or None,
                    "technical_spec_text": self._truncate_text(block_text, limit=1_200),
                    "context": str(raw_block.get("context") or "").strip() or None,
                    "quantity": self._coerce_optional_positive_int(raw_block.get("quantity")),
                    "missing_info": list(self._coerce_missing_info(raw_block.get("missing_info"))),
                    "existing_constraint_fields": self._coerce_field_names(
                        raw_block.get("existing_constraint_fields")
                    ),
                    "target_fields": self._coerce_field_names(raw_block.get("target_fields")),
                }
            )
        return normalized_blocks

    def _filter_existing_block_constraints(
        self,
        constraints: tuple[RequirementConstraint, ...],
    ) -> tuple[RequirementConstraint, ...]:
        if not self._allowed_existing_block_fields:
            return constraints
        allowed_fields = set(self._allowed_existing_block_fields)
        return tuple(
            constraint
            for constraint in constraints
            if str(getattr(constraint, "field", "") or "").strip().lower() in allowed_fields
        )

    def _llm_provider_metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {}
        provider = (
            getattr(self._llm_client, "provider_name", None)
            or getattr(self._llm_client, "provider", None)
        )
        model = (
            getattr(self._llm_client, "model_name", None)
            or getattr(self._llm_client, "_model", None)
        )
        if str(provider or "").strip():
            metadata["llm_provider"] = str(provider).strip()
        if str(model or "").strip():
            metadata["llm_model"] = str(model).strip()
        return metadata

    @staticmethod
    def _chunk_blocks(existing_blocks: list[dict[str, Any]], *, chunk_size: int) -> list[list[dict[str, Any]]]:
        if chunk_size <= 0:
            chunk_size = 1
        return [
            existing_blocks[offset : offset + chunk_size]
            for offset in range(0, len(existing_blocks), chunk_size)
        ]

    def _log_existing_block_enrichment_failure(
        self,
        *,
        request_id: str,
        chunk_number: int,
        block_indexes: list[int],
        error: Exception,
    ) -> None:
        if self._logger is None or not hasattr(self._logger, "warning"):
            return
        self._logger.warning(
            "llm_existing_block_enrichment_failed",
            extra={
                "event": "llm_existing_block_enrichment_failed",
                "request_id": request_id,
                "chunk_number": chunk_number,
                "block_indexes": block_indexes,
                "error": str(error),
            },
        )

    def _log_existing_block_enrichment_abort(
        self,
        *,
        request_id: str,
        attempted_chunk_count: int,
        failed_chunk_count: int,
    ) -> None:
        if self._logger is None or not hasattr(self._logger, "warning"):
            return
        self._logger.warning(
            "llm_existing_block_enrichment_aborted",
            extra={
                "event": "llm_existing_block_enrichment_aborted",
                "request_id": request_id,
                "attempted_chunk_count": attempted_chunk_count,
                "failed_chunk_count": failed_chunk_count,
            },
        )

    def _summarize_structured_document(self, document: StructuredDocument | None) -> dict[str, Any] | None:
        if document is None:
            return None
        rows = []
        for row in document.rows[: self._max_structured_rows]:
            rows.append(
                {
                    "row_type": row.row_type,
                    "index": row.index,
                    "label": row.label,
                    "text": self._truncate_text(row.text, limit=500),
                    "spec_lines": [self._truncate_text(line, limit=200) for line in row.spec_lines[:8]],
                    "section": row.section,
                    "unit": row.unit,
                    "quantity": row.quantity,
                }
            )
        truncated = len(document.rows) > self._max_structured_rows
        return {
            "source_format": document.source_format,
            "archetype": document.archetype,
            "row_count": len(document.rows),
            "rows_truncated": truncated,
            "rows": rows,
        }

    def _truncate_text(self, value: str | None, *, limit: int | None = None) -> str | None:
        text = str(value or "").strip()
        if not text:
            return None
        text_limit = max(500, int(limit or self._max_raw_text_chars))
        if len(text) <= text_limit:
            return text
        head_size = max(300, int(text_limit * 0.7))
        tail_size = max(120, text_limit - head_size - 32)
        return "\n".join(
            [
                text[:head_size].rstrip(),
                "... [truncated for llm parser] ...",
                text[-tail_size:].lstrip(),
            ]
        ).strip()

    @staticmethod
    def _coerce_constraints(value: Any) -> tuple[RequirementConstraint, ...]:
        if value is None:
            return ()
        if isinstance(value, Mapping):
            value = [value]
        if not isinstance(value, list):
            return ()
        constraints: list[RequirementConstraint] = []
        for item in value:
            if not isinstance(item, Mapping):
                continue
            try:
                constraints.append(RequirementConstraint.from_dict(item))
            except (TypeError, ValueError):
                continue
        return tuple(constraints)

    @staticmethod
    def _coerce_missing_info(value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            cleaned = value.strip()
            return (cleaned,) if cleaned else ()
        if not isinstance(value, list):
            return ()
        items = []
        for item in value:
            cleaned = str(item or "").strip()
            if cleaned:
                items.append(cleaned)
        return tuple(items)

    @staticmethod
    def _coerce_field_names(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return [cleaned] if cleaned else []
        if not isinstance(value, (list, tuple, set)):
            return []
        items: list[str] = []
        for item in value:
            cleaned = str(item or "").strip().lower()
            if cleaned and cleaned not in items:
                items.append(cleaned)
        return items

    @staticmethod
    def _coerce_metadata(value: Any) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            return {}
        return dict(value)

    @staticmethod
    def _coerce_positive_int(value: Any, *, default: int) -> int:
        try:
            normalized = int(str(value).strip())
        except (TypeError, ValueError):
            return max(1, int(default))
        return max(1, normalized)

    @staticmethod
    def _coerce_optional_positive_int(value: Any) -> int | None:
        if value is None or str(value).strip() == "":
            return None
        try:
            normalized = int(str(value).strip())
        except (TypeError, ValueError):
            return None
        return normalized if normalized > 0 else None

    @staticmethod
    def _coerce_confidence(value: Any, *, default: float) -> float:
        if value is None or str(value).strip() == "":
            return default
        try:
            normalized = float(str(value).strip())
        except (TypeError, ValueError):
            return default
        return max(0.0, min(normalized, 1.0))

    @staticmethod
    def _summarize_product_type(blocks: list[LlmRequirementBlockDraft]) -> str:
        counts: dict[str, int] = {}
        for block in blocks:
            key = str(block.product_type or "").strip()
            if not key:
                continue
            counts[key] = counts.get(key, 0) + 1
        if not counts:
            return ""
        return max(counts.items(), key=lambda item: (item[1], item[0]))[0]
