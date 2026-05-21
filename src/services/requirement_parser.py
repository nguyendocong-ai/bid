from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Any, Mapping

from src.ai.device_matcher import GENERIC_PRODUCT_TYPE, DeviceSpecBlock, TbmtDeviceMatcher
from src.ai.spec_extractor import TechnicalSpecExtractor
from src.files.structured_document import StructuredDocument, StructuredRow
from src.services.datasheet_normalized_specs import NormalizedDatasheetSpecEntry
from src.services.datasheet_relevance import (
    format_technical_spec_text_for_display,
    normalize_for_spec_match,
    split_technical_spec_entries,
)
from src.services.llm_requirement_parser import (
    LlmRequirementBlockDraft,
    LlmRequirementParseDraft,
    LlmRequirementParser,
)
from src.services.requirement_schema import (
    RequirementConstraint,
    RequirementSchema,
    RequirementSourceFile,
)
from src.services.tbmt_normalized_specs import extract_normalized_tbmt_specs

TECHNICAL_REQUIREMENT_PARSER_VERSION = 8
_MONITOR_BUNDLE_ENTRY_TERMS = ("monitor", "man hinh")
_CPU_ALTERNATIVE_SPLIT_PATTERN = re.compile(r"\s+(?:hoac|or)\s+", re.IGNORECASE)
_CPU_MODEL_IDENTIFIER_PATTERN = re.compile(r"\b[a-z]?\d{4,5}[a-z]{0,3}\b", re.IGNORECASE)
_CPU_INTEL_FAMILY_PATTERN = re.compile(r"\bcore\s*i(?P<family>[3579])\b", re.IGNORECASE)
_CPU_INTEL_GENERATION_PATTERN = re.compile(r"\b(?:the he|generation|gen)\s*(?P<generation>\d{1,2})\b", re.IGNORECASE)
_MONITOR_BUNDLE_FIELD_TERMS = (
    "do phan giai",
    "resolution",
    "tan so quet",
    "refresh rate",
    "do sang",
    "brightness",
    "ty le man hinh",
    "aspect ratio",
    "anti glare",
    "anti-glare",
    "display diagonal",
    "kich co man hinh",
    "kich thuoc man hinh",
    "panel",
    "vesa",
    "hdmi",
    "displayport",
)
_MONITOR_BUNDLE_COMPUTER_TERMS = (
    "bo vi xu ly",
    "bo xu ly",
    "cpu",
    "memory",
    "bo nho",
    "ram",
    "o cung",
    "storage",
    "ssd",
    "graphics",
    "do hoa",
    "he dieu hanh",
    "nguon",
    "bo mach chu",
    "mainboard",
    "motherboard",
    "tpm",
    "pcie",
    "ps/2",
    "d-sub",
    "dvi-d",
    "com port",
    "parallel connector",
)
_MONITOR_BUNDLE_INCH_PATTERN = re.compile(r"\b\d{1,2}(?:[.,]\d+)?\s*(?:inch|inches|in)\b", re.IGNORECASE)
_MONITOR_BUNDLE_RESOLUTION_PATTERN = re.compile(r"\b\d{3,5}\s*x\s*\d{3,5}\b", re.IGNORECASE)
_MONITOR_BUNDLE_HZ_PATTERN = re.compile(r"\b\d+(?:[.,]\d+)?\s*hz\b", re.IGNORECASE)

_COMPARATOR_TO_OPERATOR = {
    "contains": "contains",
    "exact": "eq",
    "numeric_exactish": "eq",
    "numeric_max": "lte",
    "numeric_min": "gte",
    "token_overlap": "contains",
}

_NOISY_LABEL_TERMS = (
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
_NON_TECHNICAL_BLOCK_LABEL_TERMS = (
    "chuong",
    "muc",
    "ghi chu",
    "gioi thieu",
    "gioi thieu chung",
    "du toan",
    "mua sam",
    "goi thau",
    "thong tin goi thau",
    "chu dau tu",
    "dia diem thuc hien",
)
_RULE_CANDIDATE_FIELD_LABEL_TERMS = (
    "tong quan",
    "loai san pham",
    "video engine",
    "am thanh",
    "smart service",
    "smart feature",
    "ket noi",
    "kha nang truy cap",
    "power",
    "phu kien",
    "hien thi",
    "he dieu hanh",
)
_RULE_CANDIDATE_ITEM_SIGNAL_TERMS = (
    "case",
    "printer",
    "scanner",
    "photocopy",
    "copier",
    "cable",
    "camera",
    "switch",
    "server",
    "may chu",
    "may tinh",
    "man hinh",
    "monitor",
    "tivi",
    "chuot",
    "ban phim",
    "day hdmi",
    "hdmi",
    "vga",
    "bo gop",
    "gia treo",
    "o cam",
    "cap mang",
    "hat mang",
    "rj45",
    "odf",
    "cap quang",
    "day dien",
)

_STRONG_SOFT_CONSTRAINT_TERMS = (
    "uu tien",
    "khuyen nghi",
    "de xuat",
    "khuyen khich",
    "nen co",
    "nen uu tien",
    "recommended",
    "recommend",
    "preferred",
    "desirable",
    "suggested",
    "suggest",
)

_WEAK_SOFT_CONSTRAINT_TERMS = (
    "optional",
    "mong muon",
    "tham khao",
)

_SOFT_CONSTRAINT_TERMS = _STRONG_SOFT_CONSTRAINT_TERMS + _WEAK_SOFT_CONSTRAINT_TERMS

_EXCLUSION_CONSTRAINT_TERMS = (
    "khong chap nhan",
    "khong cho phep",
    "khong duoc phep",
    "khong duoc chap nhan",
    "khong duoc su dung",
    "khong su dung",
    "loai tru",
    "loai bo",
    "cam su dung",
    "exclude",
    "excluding",
    "must not",
    "not allowed",
    "not acceptable",
    "not permitted",
    "reject",
)

_SOFT_PREFERENCE_FIELD_TERMS = (
    "brand",
    "supplier",
    "manufacturer",
    "vendor",
    "thuong hieu",
    "hang san xuat",
    "nha san xuat",
)

_DEFAULT_HARD_FIELDS_BY_PRODUCT_TYPE: dict[str, frozenset[str]] = {
    "camera": frozenset(
        {
            "resolution",
            "sensor_format",
            "focal_length_mm",
            "ir_range_m",
        }
    ),
}

_DEFAULT_SOFT_FIELD_WEIGHTS_BY_PRODUCT_TYPE: dict[str, dict[str, float]] = {
    "camera": {
        "poe_support": 0.45,
        "protection_rating": 0.45,
        "wdr_support": 0.35,
        "frame_rate_fps": 0.3,
        "min_illumination_lux": 0.3,
        "video_compression": 0.3,
        "built_in_microphone": 0.25,
        "audio_function": 0.25,
        "protocols": 0.25,
        "analytics": 0.25,
        "event_alarm": 0.2,
        "sdk_api": 0.2,
        "browser_support": 0.15,
    },
}

_LLM_ENRICHMENT_FIELD_PRIORITY_BY_PRODUCT_TYPE: dict[str, tuple[str, ...]] = {
    "camera": (
        "sensor_format",
        "resolution",
        "focal_length_mm",
        "ir_range_m",
        "frame_rate_fps",
        "video_compression",
        "wdr_support",
        "audio_function",
        "protocols",
        "poe_support",
        "protection_rating",
    ),
}

_DISPLAY_LABEL_TO_CONSTRAINT_FIELD_BY_PRODUCT_TYPE: dict[str, dict[str, str]] = {
    "camera": {
        normalize_for_spec_match("Cảm biến"): "sensor_format",
        normalize_for_spec_match("Độ phân giải"): "resolution",
        normalize_for_spec_match("Độ nhạy sáng"): "min_illumination_lux",
        normalize_for_spec_match("Độ dài tiêu cự"): "focal_length_mm",
        normalize_for_spec_match("Hồng ngoại (IR)"): "ir_range_m",
        normalize_for_spec_match("Tốc độ khung hình"): "frame_rate_fps",
        normalize_for_spec_match("Chuẩn nén"): "video_compression",
        normalize_for_spec_match("Chuẩn nén video"): "video_compression",
        normalize_for_spec_match("Chống ngược sáng"): "wdr_support",
        normalize_for_spec_match("Chức năng thu âm"): "audio_function",
        normalize_for_spec_match("Giao thức"): "protocols",
        normalize_for_spec_match("PoE"): "poe_support",
        normalize_for_spec_match("Tiêu chuẩn bảo vệ"): "protection_rating",
    },
}

_LLM_FIELD_GROUNDING_ALIASES: dict[str, tuple[str, ...]] = {
    "accessories": ("phu kien",),
    "audio_function": ("thu am", "micro", "microphone", "audio", "audio input", "audio output"),
    "brightness_nits": ("do sang",),
    "color": ("mau sac", "mau"),
    "color_options": ("lua chon mau sac", "mau sac"),
    "dimensions": ("kich thuoc",),
    "feature": ("tinh nang", "cong nghe"),
    "fiber_count": ("so soi quang", "fo"),
    "focal_length_mm": ("tieu cu", "do dai tieu cu"),
    "form_factor": ("thiet ke", "dang rack", "rack"),
    "installation_support": ("lap dat", "ho tro lap dat", "noi lap dat"),
    "ir_range_m": ("hong ngoai", "hồng ngoại", "ir", "night vision", "tam nhin ban dem"),
    "material": ("chat lieu", "vat lieu", "vo"),
    "operating_system": ("he dieu hanh",),
    "panel_type": ("loai man hinh", "tam nen", "den nen"),
    "port_count": ("so cong", "cong"),
    "port_speed": ("toc do", "gigabit", "mbps"),
    "poe_support": ("poe", "802.3af", "802.3at", "802.3bt"),
    "processor": ("bo xu ly", "chip", "processor"),
    "protocols": ("giao thuc", "giao thức", "protocol", "onvif", "rtsp", "http", "https"),
    "protection_rating": ("tieu chuan bao ve", "tiêu chuẩn bảo vệ", "protection", "ip67", "ik10", "ik08"),
    "refresh_rate_hz": ("tan so quet",),
    "resolution": ("do phan giai",),
    "screen_size_inch": ("kich co man hinh", "kich thuoc man hinh", "man hinh"),
    "sensor_format": ("cam bien", "cảm biến", "sensor", "image sensor", "cmos"),
    "use_case": ("nhu cau su dung", "chuyen cho"),
    "video_compression": ("chuan nen", "chuẩn nén", "video compression", "encoding", "h.265", "h.264"),
    "warranty": ("bao hanh",),
    "warranty_period": ("bao hanh",),
    "wdr_support": ("wdr", "chong nguoc sang", "chống ngược sáng", "wide dynamic range"),
}

_SPECULATIVE_LLM_METADATA_KEYS = (
    "assumption",
    "assumptions",
    "comment",
    "comments",
    "explanation",
    "guess",
    "guesses",
    "hypothesis",
    "inference",
    "inferred",
    "note",
    "notes",
    "rationale",
    "reasoning",
)

_NON_TECHNICAL_LLM_FIELD_NAMES = {
    "accessories",
    "color",
    "color_options",
    "delivery_time",
    "guarantee",
    "guarantee_period",
    "installation_support",
    "intended_use",
    "maintenance_support",
    "service_support",
}


@dataclass(frozen=True)
class ParsedRequirementBlock:
    index: int
    label: str
    product_type: str
    technical_spec_text: str
    display_technical_spec_text: str
    normalized_specs: tuple[NormalizedDatasheetSpecEntry, ...]
    schema: RequirementSchema

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "label": self.label,
            "product_type": self.product_type,
            "technical_spec_text": self.technical_spec_text,
            "display_technical_spec_text": self.display_technical_spec_text,
            "normalized_specs": [item.to_dict() for item in self.normalized_specs],
            "schema": self.schema.to_dict(),
        }


@dataclass(frozen=True)
class RequirementParseResult:
    request_id: str
    raw_text: str
    technical_spec_text: str
    display_technical_spec_text: str
    product_type: str
    source_file: RequirementSourceFile | None
    confidence: float
    blocks: tuple[ParsedRequirementBlock, ...]

    @property
    def schemas(self) -> tuple[RequirementSchema, ...]:
        return tuple(block.schema for block in self.blocks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "raw_text": self.raw_text,
            "technical_spec_text": self.technical_spec_text,
            "display_technical_spec_text": self.display_technical_spec_text,
            "product_type": self.product_type,
            "source_file": self.source_file.to_dict() if self.source_file is not None else None,
            "confidence": self.confidence,
            "blocks": [block.to_dict() for block in self.blocks],
        }


@dataclass(frozen=True)
class RuleParseCandidate:
    source: str
    priority: int
    result: RequirementParseResult


@dataclass(frozen=True)
class PostProcessState:
    blocks: tuple[DeviceSpecBlock, ...]
    score: float


class TechnicalRequirementParser:
    def __init__(
        self,
        *,
        spec_extractor: TechnicalSpecExtractor | None = None,
        llm_parser: LlmRequirementParser | None = None,
        llm_secondary_parser: LlmRequirementParser | None = None,
        llm_fallback_min_confidence: float = 0.6,
        llm_enrichment_missing_info_only: bool = False,
        secondary_llm_enrichment_missing_info_only: bool = False,
        logger: Any | None = None,
    ) -> None:
        self._spec_extractor = spec_extractor or TechnicalSpecExtractor()
        self._device_matcher = TbmtDeviceMatcher(
            spec_extractor=self._spec_extractor,
            product_matcher=None,
        )
        self._llm_parser = llm_parser
        self._llm_secondary_parser = llm_secondary_parser
        self._llm_fallback_min_confidence = min(max(float(llm_fallback_min_confidence or 0.6), 0.0), 1.0)
        self._llm_enrichment_missing_info_only = bool(llm_enrichment_missing_info_only)
        self._secondary_llm_enrichment_missing_info_only = bool(secondary_llm_enrichment_missing_info_only)
        self._logger = logger

    def parse_text(
        self,
        *,
        request_id: str,
        raw_text: str,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
        structured_document: StructuredDocument | None = None,
    ) -> RequirementParseResult:
        try:
            rule_result = self._parse_text_rule_based(
                request_id=request_id,
                raw_text=raw_text,
                source_file=source_file,
                requested_product_type=requested_product_type,
                structured_document=structured_document,
            )
        except ValueError as exc:
            llm_fallback_parser = self._llm_secondary_parser or self._llm_parser
            if llm_fallback_parser is None or "Could not extract meaningful technical requirements from text" not in str(exc):
                raise
            return self._parse_text_with_llm(
                request_id=request_id,
                raw_text=raw_text,
                source_file=source_file,
                requested_product_type=requested_product_type,
                structured_document=structured_document,
                technical_spec_hint=None,
                llm_parser=llm_fallback_parser,
            )

        current_result = self._apply_llm_enrichment_stage(
            request_id=request_id,
            raw_text=raw_text,
            base_result=rule_result,
            source_file=source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
            llm_parser=self._llm_parser,
            missing_info_only=self._llm_enrichment_missing_info_only,
            stage_name="primary",
        )
        current_result = self._apply_llm_enrichment_stage(
            request_id=request_id,
            raw_text=raw_text,
            base_result=current_result,
            source_file=source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
            llm_parser=self._llm_secondary_parser,
            missing_info_only=self._secondary_llm_enrichment_missing_info_only,
            stage_name="secondary",
        )
        return current_result

    def _parse_text_rule_based(
        self,
        *,
        request_id: str,
        raw_text: str,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
        structured_document: StructuredDocument | None = None,
    ) -> RequirementParseResult:
        cleaned_request_id = str(request_id or "").strip()
        if not cleaned_request_id:
            raise ValueError("request_id is required")

        source_text = str(raw_text or "").strip()
        if not source_text:
            raise ValueError("raw_text is required")

        normalized_source_file: RequirementSourceFile | None = None
        if source_file is not None:
            normalized_source_file = RequirementSourceFile.from_dict(source_file)

        extracted_spec = self._spec_extractor.extract(source_text)
        technical_spec_text = str(extracted_spec.technical_spec_text or source_text).strip()
        fallback_product_type = self._resolve_fallback_product_type(
            requested_product_type=requested_product_type,
            extracted_product_type=extracted_spec.product_type,
        )

        candidates = self._build_rule_parse_candidates(
            request_id=cleaned_request_id,
            source_text=source_text,
            technical_spec_text=technical_spec_text,
            source_file=normalized_source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
            fallback_product_type=fallback_product_type,
        )
        if not candidates:
            raise ValueError("Could not extract meaningful technical requirements from text")
        selected_candidate = self._select_best_rule_parse_candidate(candidates=candidates)
        if len(candidates) > 1 and self._logger is not None and hasattr(self._logger, "info"):
            self._logger.info(
                "technical_requirement_parser_rule_candidates_scored",
                extra={
                    "event": "technical_requirement_parser_rule_candidates_scored",
                    "request_id": cleaned_request_id,
                    "selected_source": selected_candidate.source,
                    "candidate_scores": [
                        {
                            "source": candidate.source,
                            "score": round(self._score_rule_parse_candidate(candidate), 4),
                        }
                        for candidate in candidates
                    ],
                },
            )
        return selected_candidate.result

    def _build_rule_parse_candidates(
        self,
        *,
        request_id: str,
        source_text: str,
        technical_spec_text: str,
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
        structured_document: StructuredDocument | None,
        fallback_product_type: str,
    ) -> list[RuleParseCandidate]:
        candidates: list[RuleParseCandidate] = []

        if structured_document is not None:
            structured_blocks = self._build_device_blocks_from_structured_document(
                structured_document=structured_document,
                fallback_product_type=fallback_product_type,
            )
            structured_blocks = self._post_process_device_blocks(
                device_blocks=structured_blocks,
                fallback_product_type=fallback_product_type,
            )
            if structured_blocks:
                structured_text = self._build_technical_spec_text_from_device_blocks(
                    structured_blocks,
                    canonicalize=True,
                )
                candidates.append(
                    self._build_rule_parse_candidate(
                        source="structured_document",
                        priority=3,
                        request_id=request_id,
                        raw_text=source_text,
                        technical_spec_text=structured_text,
                        source_file=source_file,
                        requested_product_type=requested_product_type,
                        fallback_product_type=fallback_product_type,
                        device_blocks=structured_blocks,
                    )
                )
                if str(structured_document.metadata.get("extractor") or "").strip() == "pdftotext_layout":
                    return candidates

        filtered_blocks = self._device_matcher.extract_device_blocks(
            technical_spec_text=technical_spec_text,
            fallback_product_type=fallback_product_type,
        )
        filtered_blocks = self._post_process_device_blocks(
            device_blocks=filtered_blocks,
            fallback_product_type=fallback_product_type,
        )
        if filtered_blocks:
            candidates.append(
                self._build_rule_parse_candidate(
                    source="filtered_text",
                    priority=2,
                    request_id=request_id,
                    raw_text=source_text,
                    technical_spec_text=technical_spec_text,
                    source_file=source_file,
                    requested_product_type=requested_product_type,
                    fallback_product_type=fallback_product_type,
                    device_blocks=filtered_blocks,
                )
            )

        if source_text != technical_spec_text:
            source_blocks = self._device_matcher.extract_device_blocks(
                technical_spec_text=source_text,
                fallback_product_type=fallback_product_type,
            )
            source_blocks = self._post_process_device_blocks(
                device_blocks=source_blocks,
                fallback_product_type=fallback_product_type,
            )
            if source_blocks:
                source_candidate_text = self._build_technical_spec_text_from_device_blocks(source_blocks)
                candidates.append(
                    self._build_rule_parse_candidate(
                        source="source_text",
                        priority=1,
                        request_id=request_id,
                        raw_text=source_text,
                        technical_spec_text=source_candidate_text,
                        source_file=source_file,
                        requested_product_type=requested_product_type,
                        fallback_product_type=fallback_product_type,
                        device_blocks=source_blocks,
                    )
                )

        return candidates

    def _build_rule_parse_candidate(
        self,
        *,
        source: str,
        priority: int,
        request_id: str,
        raw_text: str,
        technical_spec_text: str,
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
        fallback_product_type: str,
        device_blocks: list[DeviceSpecBlock],
    ) -> RuleParseCandidate:
        result = self._build_rule_parse_result(
            request_id=request_id,
            raw_text=raw_text,
            technical_spec_text=technical_spec_text,
            source_file=source_file,
            requested_product_type=requested_product_type,
            fallback_product_type=fallback_product_type,
            device_blocks=device_blocks,
        )
        return RuleParseCandidate(source=source, priority=int(priority or 0), result=result)

    def _build_rule_parse_result(
        self,
        *,
        request_id: str,
        raw_text: str,
        technical_spec_text: str,
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
        fallback_product_type: str,
        device_blocks: list[DeviceSpecBlock],
    ) -> RequirementParseResult:
        total_blocks = len(device_blocks)
        parsed_blocks = tuple(
            self._build_parsed_block(
                block=block,
                request_id=request_id,
                total_blocks=total_blocks,
                source_file=source_file,
                requested_product_type=requested_product_type,
            )
            for block in device_blocks
        )
        summarized_product_type = TbmtDeviceMatcher.summarize_product_types(
            [block.product_type for block in parsed_blocks],
            fallback_product_type=fallback_product_type,
        )
        display_technical_spec_text = format_technical_spec_text_for_display(
            technical_spec_text,
            product_type=summarized_product_type,
        )
        confidence = self._estimate_parse_confidence(parsed_blocks)

        return RequirementParseResult(
            request_id=request_id,
            raw_text=raw_text,
            technical_spec_text=technical_spec_text,
            display_technical_spec_text=display_technical_spec_text,
            product_type=summarized_product_type,
            source_file=source_file,
            confidence=confidence,
            blocks=parsed_blocks,
        )

    def _select_best_rule_parse_candidate(
        self,
        *,
        candidates: list[RuleParseCandidate],
    ) -> RuleParseCandidate:
        best_candidate: RuleParseCandidate | None = None
        best_score: float | None = None

        for candidate in candidates:
            score = self._score_rule_parse_candidate(candidate)
            if best_candidate is None or best_score is None:
                best_candidate = candidate
                best_score = score
                continue
            if score > best_score + 1e-6:
                best_candidate = candidate
                best_score = score
                continue
            if abs(score - best_score) <= 1e-6 and candidate.priority > best_candidate.priority:
                best_candidate = candidate
                best_score = score

        if best_candidate is None:
            raise ValueError("Could not extract meaningful technical requirements from text")
        return best_candidate

    def _score_rule_parse_candidate(self, candidate: RuleParseCandidate) -> float:
        result = candidate.result
        blocks = tuple(result.blocks)
        high_quality_blocks = tuple(
            block
            for block in blocks
            if not self._is_low_quality_rule_candidate_block(block)
        )
        low_quality_block_count = max(0, len(blocks) - len(high_quality_blocks))

        score = float(result.confidence or 0.0) * 20.0
        score += min(len(high_quality_blocks), 12) * 8.0

        non_generic_count = sum(
            1
            for block in high_quality_blocks
            if str(block.product_type or "").strip() and str(block.product_type or "").strip() != GENERIC_PRODUCT_TYPE
        )
        score += min(non_generic_count, 12) * 3.0

        distinct_labels = {
            normalize_for_spec_match(str(block.label or ""))
            for block in high_quality_blocks
            if normalize_for_spec_match(str(block.label or ""))
        }
        score += min(len(distinct_labels), 12) * 2.0

        concise_labels = sum(
            1
            for block in high_quality_blocks
            if self._is_concise_technical_block_label(block.label)
        )
        score += min(concise_labels, 12) * 1.5
        score -= low_quality_block_count * 10.0
        if low_quality_block_count >= max(2, len(blocks) // 3):
            score -= 20.0

        if self._parse_result_has_non_technical_heading_block(result):
            score -= 80.0
        if blocks and self._is_non_technical_block_label(blocks[0].label):
            score -= 50.0
        if len(blocks) <= 2 and self._text_looks_like_table_payload(result.technical_spec_text):
            score -= 30.0
        if len(blocks) >= 3 and self._text_looks_like_table_payload(result.technical_spec_text):
            score += 10.0

        score += float(candidate.priority or 0) * 0.1
        return score

    def _parse_text_with_llm(
        self,
        *,
        request_id: str,
        raw_text: str,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
        structured_document: StructuredDocument | None = None,
        technical_spec_hint: str | None = None,
        llm_parser: LlmRequirementParser | None = None,
    ) -> RequirementParseResult:
        active_llm_parser = llm_parser or self._llm_parser
        if active_llm_parser is None:
            raise ValueError("llm_parser is not configured")

        normalized_source_file: RequirementSourceFile | None = None
        if source_file is not None:
            normalized_source_file = RequirementSourceFile.from_dict(source_file)

        draft = active_llm_parser.parse_text(
            request_id=request_id,
            raw_text=raw_text,
            source_file=normalized_source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
            technical_spec_hint=technical_spec_hint,
        )
        return self._build_result_from_llm_draft(
            request_id=request_id,
            raw_text=raw_text,
            source_file=normalized_source_file,
            requested_product_type=requested_product_type,
            draft=draft,
        )

    def _enrich_rule_result_with_llm(
        self,
        *,
        request_id: str,
        raw_text: str,
        rule_result: RequirementParseResult,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
        structured_document: StructuredDocument | None = None,
        llm_parser: LlmRequirementParser | None = None,
        missing_info_only: bool | None = None,
    ) -> RequirementParseResult:
        active_llm_parser = llm_parser or self._llm_parser
        if active_llm_parser is None:
            raise ValueError("llm_parser is not configured")

        normalized_source_file: RequirementSourceFile | None = None
        if source_file is not None:
            normalized_source_file = RequirementSourceFile.from_dict(source_file)

        target_blocks = self._select_rule_blocks_for_llm_enrichment(
            rule_result.blocks,
            missing_info_only=missing_info_only,
            llm_parser=active_llm_parser,
        )
        if not target_blocks:
            return rule_result

        # Sử dụng cửa sổ ngữ cảnh để giảm tải cho LLM local
        full_spec_text = rule_result.technical_spec_text or ""
        windowed_hint = full_spec_text
        if full_spec_text and len(full_spec_text) > 4000:
            # Lấy block đầu tiên làm tâm điểm cho cửa sổ
            first_block_text = target_blocks[0].technical_spec_text or ""
            pos = full_spec_text.find(first_block_text[:50]) if first_block_text else -1
            if pos != -1:
                start = max(0, pos - 1500)
                end = min(len(full_spec_text), pos + len(first_block_text) + 2000)
                windowed_hint = f"... {full_spec_text[start:end]} ..."
            else:
                windowed_hint = full_spec_text[:4000]

        draft = active_llm_parser.enrich_existing_blocks(
            request_id=request_id,
            raw_text=raw_text,
            existing_blocks=[
                self._serialize_rule_block_for_llm_enrichment(block)
                for block in target_blocks
            ],
            source_file=normalized_source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
            technical_spec_hint=windowed_hint,
        )
        return self._build_result_from_rule_result_and_llm_draft(
            rule_result=rule_result,
            requested_product_type=requested_product_type,
            draft=draft,
        )

    def _apply_llm_enrichment_stage(
        self,
        *,
        request_id: str,
        raw_text: str,
        base_result: RequirementParseResult,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
        structured_document: StructuredDocument | None = None,
        llm_parser: LlmRequirementParser | None,
        missing_info_only: bool,
        stage_name: str,
    ) -> RequirementParseResult:
        if llm_parser is None or not self._should_try_llm(
            rule_result=base_result,
            llm_parser=llm_parser,
            missing_info_only=missing_info_only,
        ):
            return base_result

        started_at = time.perf_counter()
        if self._logger is not None and hasattr(self._logger, "info"):
            self._logger.info(
                "technical_requirement_parser_llm_enrichment_started",
                extra={
                    "event": "technical_requirement_parser_llm_enrichment_started",
                    "request_id": request_id,
                    "stage_name": stage_name,
                    "parser_class": llm_parser.__class__.__name__,
                    "missing_info_only": bool(missing_info_only),
                    "base_block_count": len(base_result.blocks),
                    "base_confidence": base_result.confidence,
                },
            )
        try:
            llm_result = self._enrich_rule_result_with_llm(
                request_id=request_id,
                raw_text=raw_text,
                rule_result=base_result,
                source_file=source_file,
                requested_product_type=requested_product_type,
                structured_document=structured_document,
                llm_parser=llm_parser,
                missing_info_only=missing_info_only,
            )
        except Exception as exc:
            if self._logger is not None and hasattr(self._logger, "info"):
                self._logger.info(
                    "technical_requirement_parser_llm_enrichment_timed",
                    extra={
                        "event": "technical_requirement_parser_llm_enrichment_timed",
                        "request_id": request_id,
                        "stage_name": stage_name,
                        "parser_class": llm_parser.__class__.__name__,
                        "status": "failed",
                        "elapsed_seconds": round(time.perf_counter() - started_at, 4),
                        "error": str(exc),
                    },
                )
            self._log_llm_fallback_failure(
                request_id=request_id,
                error=exc,
                stage_name=stage_name,
            )
            return base_result

        preferred = self._should_prefer_llm_result(rule_result=base_result, llm_result=llm_result)
        if self._logger is not None and hasattr(self._logger, "info"):
            self._logger.info(
                "technical_requirement_parser_llm_enrichment_timed",
                extra={
                    "event": "technical_requirement_parser_llm_enrichment_timed",
                    "request_id": request_id,
                    "stage_name": stage_name,
                    "parser_class": llm_parser.__class__.__name__,
                    "status": "preferred" if preferred else "discarded",
                    "elapsed_seconds": round(time.perf_counter() - started_at, 4),
                    "base_block_count": len(base_result.blocks),
                    "llm_block_count": len(llm_result.blocks),
                    "base_confidence": base_result.confidence,
                    "llm_confidence": llm_result.confidence,
                },
            )
        if preferred:
            return llm_result
        return base_result

    def _build_result_from_llm_draft(
        self,
        *,
        request_id: str,
        raw_text: str,
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
        draft: LlmRequirementParseDraft,
    ) -> RequirementParseResult:
        cleaned_request_id = str(request_id or "").strip()
        if not cleaned_request_id:
            raise ValueError("request_id is required")

        source_text = str(raw_text or "").strip()
        if not source_text:
            raise ValueError("raw_text is required")

        if not draft.blocks:
            raise ValueError("LLM parse did not produce any requirement blocks")

        total_blocks = len(draft.blocks)
        parsed_blocks: list[ParsedRequirementBlock] = []
        for block in draft.blocks:
            resolved_product_type = self._resolve_block_product_type(
                block_product_type=block.product_type or draft.product_type,
                requested_product_type=requested_product_type,
            )
            block_confidence = max(0.0, min(float(block.confidence or draft.confidence or 0.0), 1.0))
            display_technical_spec_text = format_technical_spec_text_for_display(
                block.technical_spec_text,
                product_type=resolved_product_type,
            )
            schema_metadata = {
                "parser_version": TECHNICAL_REQUIREMENT_PARSER_VERSION,
                "parser_backend": "llm",
                "block_index": block.index,
                "block_label": block.label,
                "technical_spec_text": block.technical_spec_text,
                "display_technical_spec_text": display_technical_spec_text,
                "requested_product_type": (requested_product_type or "").strip() or None,
                "normalized_specs": [],
                "constraint_classification": self._serialize_llm_constraint_classification(block),
                "llm_parse_metadata": dict(block.metadata),
                "llm_response_metadata": dict(draft.metadata),
            }
            schema_metadata.update(
                self._extract_llm_provider_metadata(
                    block_metadata=block.metadata,
                    response_metadata=draft.metadata,
                )
            )
            schema = RequirementSchema(
                request_id=self._build_block_request_id(
                    base_request_id=cleaned_request_id,
                    block_index=block.index,
                    total_blocks=total_blocks,
                ),
                source_file=source_file,
                device_type=resolved_product_type,
                context=block.context,
                quantity=block.quantity,
                must_have=block.must_have,
                should_have=block.should_have,
                exclusions=block.exclusions,
                missing_info=block.missing_info,
                confidence=block_confidence,
                metadata=schema_metadata,
            )
            parsed_blocks.append(
                ParsedRequirementBlock(
                    index=block.index,
                    label=block.label,
                    product_type=resolved_product_type,
                    technical_spec_text=block.technical_spec_text,
                    display_technical_spec_text=display_technical_spec_text,
                    normalized_specs=(),
                    schema=schema,
                )
            )

        fallback_product_type = self._resolve_fallback_product_type(
            requested_product_type=requested_product_type,
            extracted_product_type=draft.product_type,
        )
        summarized_product_type = TbmtDeviceMatcher.summarize_product_types(
            [block.product_type for block in parsed_blocks],
            fallback_product_type=fallback_product_type,
        )
        technical_spec_text = str(draft.technical_spec_text or "").strip()
        if not technical_spec_text:
            technical_spec_text = "\n\n".join(
                block.technical_spec_text for block in parsed_blocks if str(block.technical_spec_text or "").strip()
            ).strip()
        display_technical_spec_text = format_technical_spec_text_for_display(
            technical_spec_text,
            product_type=summarized_product_type,
        )
        confidence = max(0.0, min(float(draft.confidence or self._estimate_parse_confidence(tuple(parsed_blocks))), 1.0))

        return RequirementParseResult(
            request_id=cleaned_request_id,
            raw_text=source_text,
            technical_spec_text=technical_spec_text,
            display_technical_spec_text=display_technical_spec_text,
            product_type=summarized_product_type,
            source_file=source_file,
            confidence=confidence,
            blocks=tuple(parsed_blocks),
        )

    def _build_result_from_rule_result_and_llm_draft(
        self,
        *,
        rule_result: RequirementParseResult,
        requested_product_type: str | None,
        draft: LlmRequirementParseDraft,
    ) -> RequirementParseResult:
        llm_blocks_by_index = {block.index: block for block in draft.blocks}
        merged_blocks: list[ParsedRequirementBlock] = []

        for rule_block in rule_result.blocks:
            llm_block, llm_classification_details = self._sanitize_llm_enrichment_for_rule_block(
                rule_block=rule_block,
                llm_block=llm_blocks_by_index.get(rule_block.index),
            )
            if not self._should_apply_llm_enrichment_to_rule_block(
                rule_block=rule_block,
                llm_block=llm_block,
            ):
                merged_blocks.append(rule_block)
                continue

            resolved_product_type = rule_block.product_type
            if (
                resolved_product_type == GENERIC_PRODUCT_TYPE
                and llm_block is not None
                and str(llm_block.product_type or "").strip()
            ):
                resolved_product_type = self._resolve_block_product_type(
                    block_product_type=llm_block.product_type,
                    requested_product_type=requested_product_type,
                )

            must_have = self._merge_constraint_sequences(
                primary=rule_block.schema.must_have,
                secondary=llm_block.must_have if llm_block is not None else (),
            )
            should_have = self._merge_constraint_sequences(
                primary=rule_block.schema.should_have,
                secondary=llm_block.should_have if llm_block is not None else (),
            )
            exclusions = self._merge_constraint_sequences(
                primary=rule_block.schema.exclusions,
                secondary=llm_block.exclusions if llm_block is not None else (),
            )
            missing_info = self._merge_missing_info(
                primary=llm_block.missing_info if llm_block is not None else (),
                secondary=rule_block.schema.missing_info,
                has_constraints=bool(must_have or should_have or exclusions),
            )
            metadata = dict(rule_block.schema.metadata)
            metadata["rule_constraint_classification"] = list(metadata.get("constraint_classification") or [])
            metadata["constraint_classification"] = (
                llm_classification_details
                if llm_block is not None
                else list(metadata.get("constraint_classification") or [])
            )
            metadata["parser_backend"] = "rule+llm"
            metadata["llm_enrichment_applied"] = True
            metadata["llm_parse_metadata"] = self._sanitize_llm_metadata(getattr(llm_block, "metadata", {}) or {})
            metadata["llm_response_metadata"] = self._sanitize_llm_metadata(draft.metadata)
            metadata.update(
                self._extract_llm_provider_metadata(
                    block_metadata=getattr(llm_block, "metadata", {}) or {},
                    response_metadata=draft.metadata,
                )
            )

            schema = RequirementSchema(
                request_id=rule_block.schema.request_id,
                source_file=rule_block.schema.source_file,
                device_type=resolved_product_type,
                context=(llm_block.context if llm_block is not None else None) or rule_block.schema.context,
                quantity=(llm_block.quantity if llm_block is not None else None) or rule_block.schema.quantity,
                budget=rule_block.schema.budget,
                must_have=must_have,
                should_have=should_have,
                exclusions=exclusions,
                missing_info=missing_info,
                confidence=max(
                    float(rule_block.schema.confidence or 0.0),
                    float(getattr(llm_block, "confidence", 0.0) or 0.0),
                ),
                metadata=metadata,
            )
            technical_spec_text = rule_block.technical_spec_text
            display_technical_spec_text = rule_block.display_technical_spec_text

            if llm_block is not None and str(llm_block.technical_spec_text or "").strip():
                llm_spec_text = str(llm_block.technical_spec_text).strip()
                # Nếu LLM trả về text khác với rule-based (đã được làm sạch), dùng của LLM
                if llm_spec_text != technical_spec_text.strip():
                    technical_spec_text = llm_spec_text
                    display_technical_spec_text = format_technical_spec_text_for_display(
                        technical_spec_text,
                        product_type=resolved_product_type,
                    )

            merged_blocks.append(
                ParsedRequirementBlock(
                    index=rule_block.index,
                    label=rule_block.label,
                    product_type=resolved_product_type,
                    technical_spec_text=technical_spec_text,
                    display_technical_spec_text=display_technical_spec_text,
                    normalized_specs=rule_block.normalized_specs,
                    schema=schema,
                )
            )

        merged_blocks_tuple = tuple(merged_blocks)
        fallback_product_type = self._resolve_fallback_product_type(
            requested_product_type=requested_product_type,
            extracted_product_type=draft.product_type or rule_result.product_type,
        )
        summarized_product_type = TbmtDeviceMatcher.summarize_product_types(
            [block.product_type for block in merged_blocks_tuple],
            fallback_product_type=fallback_product_type,
        )
        confidence = max(
            rule_result.confidence,
            self._estimate_parse_confidence(merged_blocks_tuple),
        )

        return RequirementParseResult(
            request_id=rule_result.request_id,
            raw_text=rule_result.raw_text,
            technical_spec_text=rule_result.technical_spec_text,
            display_technical_spec_text=rule_result.display_technical_spec_text,
            product_type=summarized_product_type,
            source_file=rule_result.source_file,
            confidence=confidence,
            blocks=merged_blocks_tuple,
        )

    def parse_structured_document(
        self,
        *,
        request_id: str,
        structured_document: StructuredDocument,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
    ) -> RequirementParseResult:
        fallback_product_type = self._resolve_fallback_product_type(
            requested_product_type=requested_product_type,
            extracted_product_type=None,
        )
        structured_blocks = self._build_device_blocks_from_structured_document(
            structured_document=structured_document,
            fallback_product_type=fallback_product_type,
        )
        structured_blocks = self._post_process_device_blocks(
            device_blocks=structured_blocks,
            fallback_product_type=fallback_product_type,
        )
        canonical_raw_text = structured_document.to_text()
        if structured_blocks:
            canonical_raw_text = (
                self._build_technical_spec_text_from_device_blocks(
                    structured_blocks,
                    canonicalize=True,
                )
                or canonical_raw_text
            )
        return self.parse_text(
            request_id=request_id,
            raw_text=canonical_raw_text,
            source_file=source_file,
            requested_product_type=requested_product_type,
            structured_document=structured_document,
        )

    def build_parsed_block_with_enrichment(
        self,
        *,
        block: DeviceSpecBlock,
        request_id: str,
        total_blocks: int,
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
    ) -> ParsedRequirementBlock:
        rule_block = self._build_parsed_block(
            block=block,
            request_id=request_id,
            total_blocks=total_blocks,
            source_file=source_file,
            requested_product_type=requested_product_type,
        )
        rule_result = RequirementParseResult(
            request_id=str(request_id or "").strip(),
            raw_text=rule_block.technical_spec_text,
            technical_spec_text=rule_block.technical_spec_text,
            display_technical_spec_text=rule_block.display_technical_spec_text,
            product_type=rule_block.product_type,
            source_file=source_file,
            confidence=self._estimate_parse_confidence((rule_block,)),
            blocks=(rule_block,),
        )
        current_result = self._apply_llm_enrichment_stage(
            request_id=request_id,
            raw_text=rule_block.technical_spec_text,
            base_result=rule_result,
            source_file=source_file,
            requested_product_type=requested_product_type,
            structured_document=None,
            llm_parser=self._llm_parser,
            missing_info_only=self._llm_enrichment_missing_info_only,
            stage_name="primary",
        )
        current_result = self._apply_llm_enrichment_stage(
            request_id=request_id,
            raw_text=rule_block.technical_spec_text,
            base_result=current_result,
            source_file=source_file,
            requested_product_type=requested_product_type,
            structured_document=None,
            llm_parser=self._llm_secondary_parser,
            missing_info_only=self._secondary_llm_enrichment_missing_info_only,
            stage_name="secondary",
        )
        return current_result.blocks[0] if current_result.blocks else rule_block

    def _build_parsed_block(
        self,
        *,
        block: DeviceSpecBlock,
        request_id: str,
        total_blocks: int,
        source_file: RequirementSourceFile | None,
        requested_product_type: str | None,
    ) -> ParsedRequirementBlock:
        resolved_product_type = self._resolve_block_product_type(
            block_product_type=block.product_type,
            requested_product_type=requested_product_type,
        )
        display_technical_spec_text = format_technical_spec_text_for_display(
            block.text,
            product_type=resolved_product_type,
        )
        normalized_specs = tuple(
            extract_normalized_tbmt_specs(
                technical_spec_text=block.text,
                product_type=resolved_product_type,
                device_label=block.label,
            )
        )
        if normalize_for_spec_match(resolved_product_type) == "computer" and display_technical_spec_text:
            display_normalized_specs = tuple(
                extract_normalized_tbmt_specs(
                    technical_spec_text=display_technical_spec_text,
                    product_type=resolved_product_type,
                    device_label=block.label,
                )
            )
            normalized_specs = self._merge_normalized_spec_entries(
                primary=normalized_specs,
                secondary=display_normalized_specs,
            )
        must_have, should_have, exclusions, classification_details = self._classify_constraints(
            normalized_specs=normalized_specs,
            technical_spec_text=block.text,
            product_type=resolved_product_type,
        )
        missing_info = ()
        if not any((must_have, should_have, exclusions)):
            missing_info = ("Could not extract structured technical constraints",)

        block_metadata = dict(getattr(block, "metadata", {}) or {})
        quantity = self._coerce_block_quantity(block_metadata.get("quantity"))
        schema = RequirementSchema(
            request_id=self._build_block_request_id(
                base_request_id=request_id,
                block_index=block.index,
                total_blocks=total_blocks,
            ),
            source_file=source_file,
            device_type=resolved_product_type,
            quantity=quantity,
            must_have=must_have,
            should_have=should_have,
            exclusions=exclusions,
            missing_info=missing_info,
            confidence=self._estimate_block_confidence(
                label=block.label,
                product_type=resolved_product_type,
                normalized_specs=normalized_specs,
            ),
            metadata={
                "parser_version": TECHNICAL_REQUIREMENT_PARSER_VERSION,
                "block_index": block.index,
                "block_label": block.label,
                "technical_spec_text": block.text,
                "display_technical_spec_text": display_technical_spec_text,
                "requested_product_type": (requested_product_type or "").strip() or None,
                "normalized_specs": [item.to_dict() for item in normalized_specs],
                "constraint_classification": classification_details,
                "source_metadata": block_metadata,
            },
        )

        return ParsedRequirementBlock(
            index=block.index,
            label=block.label,
            product_type=resolved_product_type,
            technical_spec_text=block.text,
            display_technical_spec_text=display_technical_spec_text,
            normalized_specs=normalized_specs,
            schema=schema,
        )

    @staticmethod
    def _coerce_block_quantity(value: Any) -> int | None:
        text = str(value or "").strip()
        if not text:
            return None
        cleaned = text.replace(",", "")
        if re.fullmatch(r"\d+", cleaned):
            parsed = int(cleaned)
            return parsed if parsed > 0 else None
        return None

    @staticmethod
    def _serialize_rule_block_for_llm_enrichment(block: ParsedRequirementBlock) -> dict[str, Any]:
        normalized_product_type = normalize_for_spec_match(block.product_type or "")
        is_complex_device = any(term in normalized_product_type for term in (
            "camera", "dau ghi", "nvr", "dvr", "monitor", "man hinh", "screen", "tivi", "tv"
        ))
        
        target_fields = []
        if not is_complex_device:
             target_fields = list(TechnicalRequirementParser._target_fields_for_llm_enrichment(block=block))

        return {
            "index": block.index,
            "label": block.label,
            "product_type": block.product_type,
            "technical_spec_text": block.technical_spec_text,
            "context": block.schema.context,
            "quantity": block.schema.quantity,
            "missing_info": list(block.schema.missing_info),
            "existing_constraint_fields": [
                item.field
                for item in (
                    *(block.schema.must_have or ()),
                    *(block.schema.should_have or ()),
                    *(block.schema.exclusions or ()),
                )
            ],
            "target_fields": target_fields,
        }

    def _select_rule_blocks_for_llm_enrichment(
        self,
        blocks: tuple[ParsedRequirementBlock, ...],
        *,
        missing_info_only: bool | None = None,
        llm_parser: LlmRequirementParser | None = None,
    ) -> tuple[ParsedRequirementBlock, ...]:
        use_missing_info_only = (
            self._llm_enrichment_missing_info_only
            if missing_info_only is None
            else bool(missing_info_only)
        )
        if not use_missing_info_only:
            return blocks
        return tuple(
            block
            for block in blocks
            if block.schema.missing_info
            or self._target_fields_for_llm_enrichment(block=block, llm_parser=llm_parser)
            or normalize_for_spec_match(block.product_type or "") in ("camera", "dau ghi", "nvr", "dvr", "dau ghi hinh")
        )

    def _build_device_blocks_from_structured_document(
        self,
        *,
        structured_document: StructuredDocument,
        fallback_product_type: str,
    ) -> list[DeviceSpecBlock]:
        preferred_device_rows = [
            row
            for row in structured_document.rows
            if row.row_type == "device_item" and str(row.label or "").strip()
        ]
        fallback_boq_rows = [
            row
            for row in structured_document.rows
            if row.row_type == "boq_item" and str(row.label or "").strip()
        ]
        device_rows = preferred_device_rows or fallback_boq_rows
        if not device_rows:
            return []

        blocks: list[DeviceSpecBlock] = []
        for order, row in enumerate(device_rows, start=1):
            block = self._device_block_from_structured_row(
                row=row,
                fallback_index=order,
                fallback_product_type=fallback_product_type,
            )
            if block is not None:
                blocks.append(block)
        return blocks

    @staticmethod
    def _build_technical_spec_text_from_device_blocks(
        blocks: list[DeviceSpecBlock],
        *,
        canonicalize: bool = False,
    ) -> str:
        parts: list[str] = []
        seen_parts: set[str] = set()
        for block in blocks:
            if canonicalize:
                text = TechnicalRequirementParser._canonicalize_device_block_text(block)
            else:
                text = str(block.text or "").strip()
            if not text or text in seen_parts:
                continue
            seen_parts.add(text)
            parts.append(text)
        return "\n\n".join(parts).strip()

    @staticmethod
    def _canonicalize_device_block_text(block: DeviceSpecBlock) -> str:
        label = str(block.label or "").strip()
        lines = [str(line or "").strip() for line in str(block.text or "").splitlines() if str(line or "").strip()]
        if not lines:
            return label

        normalized_label = normalize_for_spec_match(label)
        canonical_lines: list[str] = [label] if label else []
        for line_index, raw_line in enumerate(lines):
            cleaned_line = re.sub(r"^\s*[-+*•●◦▪‣]+\s*", "", raw_line).strip()
            if not cleaned_line:
                continue
            if line_index == 0:
                cleaned_first_line = re.sub(r"^\s*\d{1,3}(?:\.\d{1,3}){0,3}\s+", "", cleaned_line).strip()
                if not cleaned_first_line:
                    continue
                if normalize_for_spec_match(cleaned_first_line) == normalized_label:
                    continue
                if not canonical_lines:
                    canonical_lines.append(cleaned_first_line)
                continue
            if normalize_for_spec_match(cleaned_line) == normalized_label:
                continue
            canonical_lines.append(cleaned_line)

        if canonical_lines:
            return "\n".join(canonical_lines).strip()
        return "\n".join(lines).strip()

    def _device_block_from_structured_row(
        self,
        *,
        row: StructuredRow,
        fallback_index: int,
        fallback_product_type: str,
    ) -> DeviceSpecBlock | None:
        index = self._coerce_structured_row_index(row.index, fallback_index=fallback_index)
        label = str(row.label or "").strip() or f"Item {index}"

        if row.spec_lines:
            import dataclasses
            merged_lines = self._spec_extractor._merge_wrapped_spec_lines(list(row.spec_lines))
            deduped_lines = self._spec_extractor._dedupe_preserve_order(merged_lines)
            row = dataclasses.replace(row, spec_lines=tuple(deduped_lines))

        block_text = row.to_text()
        product_type = self._device_matcher._resolve_product_type(
            block_text,
            label,
            fallback_product_type,
            use_global_fallback=False,
        )
        if self._device_matcher.should_exclude_device_block(
            label=label,
            text=block_text,
            product_type=product_type,
        ):
            return None
        return DeviceSpecBlock(
            index=index,
            label=label,
            text=block_text,
            product_type=product_type,
            metadata={
                **dict(row.metadata or {}),
                "unit": str(row.unit or "").strip() or None,
                "quantity": str(row.quantity or "").strip() or None,
                "structured_row_type": row.row_type,
            },
        )

    @staticmethod
    def _should_preserve_item_boundary(block: DeviceSpecBlock) -> bool:
        metadata = getattr(block, "metadata", {}) or {}
        return bool(metadata.get("preserve_item_boundary"))

    def _classify_constraints(
        self,
        *,
        normalized_specs: tuple[NormalizedDatasheetSpecEntry, ...],
        technical_spec_text: str,
        product_type: str | None = None,
    ) -> tuple[
        tuple[RequirementConstraint, ...],
        tuple[RequirementConstraint, ...],
        tuple[RequirementConstraint, ...],
        list[dict[str, Any]],
    ]:
        lines = [str(line or "").strip() for line in technical_spec_text.splitlines() if str(line or "").strip()]
        must_have: list[RequirementConstraint] = []
        should_have: list[RequirementConstraint] = []
        exclusions: list[RequirementConstraint] = []
        classification_details: list[dict[str, Any]] = []

        for entry in normalized_specs:
            base_constraint = self._constraint_from_entry(entry)
            context_lines = self._find_constraint_context_lines(entry=entry, lines=lines)
            normalized_context = " ".join(normalize_for_spec_match(line) for line in context_lines if line).strip()

            classification = "must_have"
            if self._is_exclusion_context(normalized_context) and self._can_classify_as_exclusion(entry):
                classification = "exclusions"
                exclusions.append(base_constraint)
            elif self._is_soft_context(normalized_context) and self._can_classify_as_soft_preference(entry):
                classification = "should_have"
                should_have.append(self._build_soft_constraint(base_constraint, normalized_context=normalized_context))
            elif (
                default_soft_weight := self._default_soft_constraint_weight_for_field(
                    field_name=entry.field_name,
                    product_type=product_type,
                )
            ) is not None:
                classification = "should_have"
                should_have.append(self._build_soft_constraint(base_constraint, weight=default_soft_weight))
            else:
                must_have.append(base_constraint)

            classification_details.append(
                {
                    "field": base_constraint.field,
                    "classification": classification,
                    "context_lines": context_lines,
                }
            )

        return tuple(must_have), tuple(should_have), tuple(exclusions), classification_details

    @staticmethod
    def _build_block_request_id(*, base_request_id: str, block_index: int, total_blocks: int) -> str:
        if total_blocks <= 1:
            return base_request_id
        return f"{base_request_id}#device-{int(block_index or 0)}"

    @staticmethod
    def _resolve_fallback_product_type(
        *,
        requested_product_type: str | None,
        extracted_product_type: str | None,
    ) -> str:
        requested = str(requested_product_type or "").strip()
        if requested:
            return requested
        extracted = str(extracted_product_type or "").strip()
        if extracted:
            return extracted
        return GENERIC_PRODUCT_TYPE

    @staticmethod
    def _resolve_block_product_type(
        *,
        block_product_type: str | None,
        requested_product_type: str | None,
    ) -> str:
        requested = str(requested_product_type or "").strip()
        if requested:
            return requested
        candidate = str(block_product_type or "").strip()
        return candidate or requested or GENERIC_PRODUCT_TYPE

    @staticmethod
    def _constraint_from_entry(entry: NormalizedDatasheetSpecEntry) -> RequirementConstraint:
        cpu_model_pattern = TechnicalRequirementParser._build_cpu_model_alternative_pattern(entry)
        if cpu_model_pattern:
            return RequirementConstraint(
                field=entry.field_name,
                op="regex",
                value=cpu_model_pattern,
                unit=entry.unit,
                source=entry.source_label or "technical_requirement",
                description=entry.display_label,
            )
        return RequirementConstraint(
            field=entry.field_name,
            op=TechnicalRequirementParser._map_operator(entry.comparator),
            value=TechnicalRequirementParser._coerce_entry_value(entry),
            unit=entry.unit,
            source=entry.source_label or "technical_requirement",
            description=entry.display_label,
        )

    @staticmethod
    def _build_soft_constraint(
        constraint: RequirementConstraint,
        *,
        normalized_context: str | None = None,
        weight: float | None = None,
    ) -> RequirementConstraint:
        resolved_weight = weight
        if resolved_weight is None:
            resolved_weight = TechnicalRequirementParser._soft_constraint_weight(normalized_context or "")
        return RequirementConstraint(
            field=constraint.field,
            op=constraint.op,
            value=constraint.value,
            unit=constraint.unit,
            weight=resolved_weight,
            source=constraint.source,
            confidence=constraint.confidence,
            description=constraint.description,
        )

    @staticmethod
    def _build_cpu_model_alternative_pattern(entry: NormalizedDatasheetSpecEntry) -> str | None:
        if str(entry.field_name or "").strip().lower() != "cpu_model":
            return None

        normalized_value = normalize_for_spec_match(str(entry.value or entry.normalized_value or ""))
        if not normalized_value or not _CPU_ALTERNATIVE_SPLIT_PATTERN.search(normalized_value):
            return None

        alternatives = [
            part.strip(" ,;.")
            for part in _CPU_ALTERNATIVE_SPLIT_PATTERN.split(normalized_value)
            if part.strip(" ,;.")
        ]
        if len(alternatives) <= 1:
            return None

        patterns: list[str] = []
        seen_patterns: set[str] = set()
        for alternative in alternatives:
            for candidate in TechnicalRequirementParser._build_cpu_model_patterns_for_alternative(alternative):
                if not candidate or candidate in seen_patterns:
                    continue
                seen_patterns.add(candidate)
                patterns.append(candidate)

        if len(patterns) <= 1:
            return None
        return "(?:" + "|".join(patterns) + ")"

    @staticmethod
    def _build_cpu_model_patterns_for_alternative(alternative: str) -> tuple[str, ...]:
        normalized_alternative = normalize_for_spec_match(alternative)
        if not normalized_alternative:
            return ()

        patterns: list[str] = []
        for identifier in _CPU_MODEL_IDENTIFIER_PATTERN.findall(normalized_alternative):
            patterns.append(rf"\b{re.escape(identifier.lower())}\b")

        intel_family_match = _CPU_INTEL_FAMILY_PATTERN.search(normalized_alternative)
        intel_generation_match = _CPU_INTEL_GENERATION_PATTERN.search(normalized_alternative)
        if intel_family_match is not None and intel_generation_match is not None:
            family = str(intel_family_match.group("family") or "").strip()
            try:
                generation = int(intel_generation_match.group("generation"))
            except (TypeError, ValueError):
                generation = 0
            generation_prefix_pattern = TechnicalRequirementParser._build_min_generation_prefix_pattern(generation)
            if family and generation_prefix_pattern:
                patterns.append(
                    rf"\b(?:core\s*i{family}\b.*\bi{family}[- ]?(?:{generation_prefix_pattern})\d{{3}}[a-z]{{0,2}}"
                    rf"|\bi{family}[- ]?(?:{generation_prefix_pattern})\d{{3}}[a-z]{{0,2}})\b"
                )

        if not patterns:
            patterns.append(re.escape(normalized_alternative))
        return tuple(patterns)

    @staticmethod
    def _build_min_generation_prefix_pattern(generation: int) -> str:
        if generation < 10:
            return ""
        if generation >= 20:
            return rf"(?:[{generation // 10}-9]\d)"

        prefixes: list[str] = []
        if generation <= 19:
            ones = generation % 10
            if ones == 0:
                prefixes.append(r"1\d")
            elif ones == 9:
                prefixes.append("19")
            else:
                prefixes.append(rf"1[{ones}-9]")
        prefixes.append(r"[2-9]\d")
        return "(?:" + "|".join(prefixes) + ")"

    def _sanitize_llm_enrichment_for_rule_block(
        self,
        *,
        rule_block: ParsedRequirementBlock,
        llm_block: LlmRequirementBlockDraft | None,
    ) -> tuple[LlmRequirementBlockDraft | None, list[dict[str, Any]]]:
        if llm_block is None:
            return None, []

        lines = [
            str(line or "").strip()
            for line in str(rule_block.technical_spec_text or "").splitlines()
            if str(line or "").strip()
        ]
        must_have: list[RequirementConstraint] = []
        should_have: list[RequirementConstraint] = []
        exclusions: list[RequirementConstraint] = []
        classification_details: list[dict[str, Any]] = []
        accepted_keys: set[tuple[str, str, str | None, str]] = set()
        accepted_fields: set[str] = set()
        dropped_constraint_count = 0

        for constraint in (
            *(llm_block.must_have or ()),
            *(llm_block.should_have or ()),
            *(llm_block.exclusions or ()),
        ):
            if self._is_non_technical_llm_constraint(constraint):
                dropped_constraint_count += 1
                continue
            context_lines = self._find_llm_constraint_context_lines(
                constraint=constraint,
                lines=lines,
            )
            if not context_lines:
                dropped_constraint_count += 1
                continue

            normalized_context = " ".join(
                normalize_for_spec_match(line) for line in context_lines if line
            ).strip()
            base_constraint = self._hard_constraint_copy(constraint)
            if (
                self._is_exclusion_context(normalized_context)
                and self._can_classify_llm_constraint_as_exclusion(base_constraint)
            ):
                classification = "exclusions"
                classified_constraint = base_constraint
                target = exclusions
            elif (
                self._is_soft_context(normalized_context)
                and self._can_classify_llm_constraint_as_soft_preference(base_constraint)
            ):
                classification = "should_have"
                classified_constraint = self._build_soft_constraint(
                    base_constraint,
                    normalized_context=normalized_context,
                )
                target = should_have
            elif (
                default_soft_weight := self._default_soft_constraint_weight_for_field(
                    field_name=base_constraint.field,
                    product_type=rule_block.product_type,
                )
            ) is not None:
                classification = "should_have"
                classified_constraint = self._build_soft_constraint(
                    base_constraint,
                    weight=default_soft_weight,
                )
                target = should_have
            else:
                classification = "must_have"
                classified_constraint = base_constraint
                target = must_have

            merge_key = self._constraint_merge_key(classified_constraint)
            if merge_key in accepted_keys or classified_constraint.field in accepted_fields:
                continue

            target.append(classified_constraint)
            accepted_keys.add(merge_key)
            accepted_fields.add(classified_constraint.field)
            classification_details.append(
                {
                    "field": classified_constraint.field,
                    "classification": classification,
                    "context_lines": context_lines,
                    "grounded_by_llm_merge": True,
                }
            )

        sanitized_metadata = self._sanitize_llm_metadata(getattr(llm_block, "metadata", {}) or {})
        if dropped_constraint_count > 0:
            sanitized_metadata["grounding_dropped_constraint_count"] = dropped_constraint_count

        return (
            LlmRequirementBlockDraft(
                index=llm_block.index,
                label=llm_block.label,
                product_type=llm_block.product_type,
                technical_spec_text=llm_block.technical_spec_text,
                must_have=tuple(must_have),
                should_have=tuple(should_have),
                exclusions=tuple(exclusions),
                missing_info=llm_block.missing_info,
                context=llm_block.context,
                quantity=llm_block.quantity,
                confidence=llm_block.confidence,
                metadata=sanitized_metadata,
            ),
            classification_details,
        )

    @staticmethod
    def _hard_constraint_copy(constraint: RequirementConstraint) -> RequirementConstraint:
        return RequirementConstraint(
            field=constraint.field,
            op=constraint.op,
            value=constraint.value,
            unit=constraint.unit,
            weight=None,
            source=constraint.source,
            confidence=constraint.confidence,
            description=constraint.description,
        )

    @staticmethod
    def _is_non_technical_llm_constraint(constraint: RequirementConstraint) -> bool:
        field = str(getattr(constraint, "field", "") or "").strip().lower()
        if not field:
            return False
        if field.startswith(("warranty", "guarantee")):
            return True
        return field in _NON_TECHNICAL_LLM_FIELD_NAMES

    def _find_llm_constraint_context_lines(
        self,
        *,
        constraint: RequirementConstraint,
        lines: list[str],
    ) -> list[str]:
        if not lines:
            return []

        field_tokens = self._build_llm_constraint_field_tokens(constraint)
        value_tokens, numeric_tokens = self._build_llm_constraint_value_tokens(constraint)
        strong_matches: list[str] = []
        value_only_matches: list[str] = []

        for line in lines:
            normalized_line = normalize_for_spec_match(line)
            has_field = any(token and token in normalized_line for token in field_tokens)
            has_value = any(token and token in normalized_line for token in value_tokens)
            has_numeric = any(token and token in normalized_line for token in numeric_tokens)
            supports_field_only_grounding = self._can_ground_llm_constraint_by_field_presence(constraint)

            if has_field and (has_value or has_numeric or supports_field_only_grounding):
                strong_matches.append(line)
                continue
            if has_value:
                value_only_matches.append(line)

        if strong_matches:
            return strong_matches
        return value_only_matches

    @staticmethod
    def _build_llm_constraint_field_tokens(constraint: RequirementConstraint) -> list[str]:
        candidates: list[str] = []
        for candidate in (
            constraint.description,
            constraint.source,
            constraint.field.replace("_", " "),
            *_LLM_FIELD_GROUNDING_ALIASES.get(constraint.field, ()),
        ):
            normalized = normalize_for_spec_match(candidate or "")
            if normalized and normalized not in candidates:
                candidates.append(normalized)
        return candidates

    @staticmethod
    def _build_llm_constraint_value_tokens(
        constraint: RequirementConstraint,
    ) -> tuple[list[str], list[str]]:
        value_tokens: list[str] = []
        numeric_tokens: list[str] = []

        for raw_value in TechnicalRequirementParser._flatten_constraint_value_tokens(constraint.value):
            normalized = normalize_for_spec_match(raw_value)
            if TechnicalRequirementParser._can_use_value_token(normalized) and normalized not in value_tokens:
                value_tokens.append(normalized)
            for numeric_token in re.findall(r"[+-]?\d+(?:[.,/x]\d+)*", normalized):
                if numeric_token not in numeric_tokens:
                    numeric_tokens.append(numeric_token)

        normalized_unit = normalize_for_spec_match(constraint.unit or "")
        if normalized_unit:
            unit_aliases = {
                "month": ("thang", "month"),
                "months": ("thang", "month"),
            }.get(normalized_unit, (normalized_unit,))
            for token in unit_aliases:
                if token and token not in value_tokens:
                    value_tokens.append(token)

        return value_tokens, numeric_tokens

    @staticmethod
    def _can_ground_llm_constraint_by_field_presence(constraint: RequirementConstraint) -> bool:
        if str(constraint.op or "").strip().lower() == "exists":
            return True

        if isinstance(constraint.value, bool):
            return constraint.value

        normalized_values = [
            normalize_for_spec_match(raw_value)
            for raw_value in TechnicalRequirementParser._flatten_constraint_value_tokens(constraint.value)
        ]
        return any(token in {"true", "yes", "supported", "support"} for token in normalized_values if token)

    @staticmethod
    def _flatten_constraint_value_tokens(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, Mapping):
            flattened: list[str] = []
            for item in value.values():
                flattened.extend(TechnicalRequirementParser._flatten_constraint_value_tokens(item))
            return flattened
        if isinstance(value, (list, tuple, set)):
            flattened = []
            for item in value:
                flattened.extend(TechnicalRequirementParser._flatten_constraint_value_tokens(item))
            return flattened
        cleaned = str(value).strip()
        return [cleaned] if cleaned else []

    @staticmethod
    def _can_classify_llm_constraint_as_exclusion(constraint: RequirementConstraint) -> bool:
        if constraint.op not in {"eq", "contains"}:
            return False
        if isinstance(constraint.value, bool):
            return False
        normalized_value = normalize_for_spec_match(constraint.value or "")
        if normalized_value in {"true", "false", "yes", "no", "1", "0"}:
            return False
        return bool(normalized_value)

    @staticmethod
    def _can_classify_llm_constraint_as_soft_preference(constraint: RequirementConstraint) -> bool:
        if constraint.op not in {"eq", "contains"}:
            return False
        normalized_signals = " ".join(
            normalize_for_spec_match(candidate or "")
            for candidate in (
                constraint.field.replace("_", " "),
                constraint.description,
                constraint.source,
            )
            if candidate
        )
        return any(term in normalized_signals for term in _SOFT_PREFERENCE_FIELD_TERMS)

    def _sanitize_llm_metadata(self, value: Any) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            return {}
        sanitized = self._sanitize_llm_metadata_value(value)
        return sanitized if isinstance(sanitized, dict) else {}

    def _extract_llm_provider_metadata(
        self,
        *,
        block_metadata: Mapping[str, Any] | None,
        response_metadata: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        output: dict[str, Any] = {}
        for source in (block_metadata, response_metadata):
            if not isinstance(source, Mapping):
                continue
            for output_key, source_key in (
                ("llm_provider", "llm_provider"),
                ("llm_model", "llm_model"),
            ):
                if output_key in output:
                    continue
                value = str(source.get(source_key) or "").strip()
                if value:
                    output[output_key] = value
        return output

    def _sanitize_llm_metadata_value(self, value: Any) -> Any:
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        if isinstance(value, Mapping):
            sanitized_mapping: dict[str, Any] = {}
            for raw_key, raw_value in value.items():
                cleaned_key = str(raw_key or "").strip()
                if not cleaned_key:
                    continue
                normalized_key = normalize_for_spec_match(cleaned_key)
                if any(term in normalized_key for term in _SPECULATIVE_LLM_METADATA_KEYS):
                    continue
                sanitized_value = self._sanitize_llm_metadata_value(raw_value)
                if sanitized_value in (None, {}, []):
                    continue
                sanitized_mapping[cleaned_key] = sanitized_value
            return sanitized_mapping
        if isinstance(value, (list, tuple)):
            sanitized_items = []
            for item in value:
                sanitized_item = self._sanitize_llm_metadata_value(item)
                if sanitized_item in (None, {}, []):
                    continue
                sanitized_items.append(sanitized_item)
            return sanitized_items
        return None

    @staticmethod
    def _find_constraint_context_lines(
        *,
        entry: NormalizedDatasheetSpecEntry,
        lines: list[str],
    ) -> list[str]:
        if not lines:
            return []

        source_tokens = []
        for candidate in (
            entry.source_label,
            entry.display_label,
            entry.field_name.replace("_", " "),
        ):
            normalized = normalize_for_spec_match(candidate or "")
            if normalized and normalized not in source_tokens:
                source_tokens.append(normalized)

        value_tokens = []
        for candidate in (entry.value, entry.normalized_value):
            normalized = normalize_for_spec_match(candidate or "")
            if TechnicalRequirementParser._can_use_value_token(normalized) and normalized not in value_tokens:
                value_tokens.append(normalized)

        matched_by_label = [
            line
            for line in lines
            if any(token and token in normalize_for_spec_match(line) for token in source_tokens)
        ]
        if matched_by_label:
            return matched_by_label

        matched_by_value = [
            line
            for line in lines
            if any(token and token in normalize_for_spec_match(line) for token in value_tokens)
        ]
        return matched_by_value

    @staticmethod
    def _coerce_structured_row_index(raw_index: str | None, *, fallback_index: int) -> int:
        candidate = str(raw_index or "").strip()
        if re.fullmatch(r"\d+", candidate):
            return max(1, int(candidate))
        return max(1, int(fallback_index))

    @staticmethod
    def _can_use_value_token(value: str) -> bool:
        normalized = str(value or "").strip()
        if not normalized:
            return False
        if re.fullmatch(r"\d+(?:[._x]\d+)*", normalized):
            return False
        return len(normalized) >= 3

    @staticmethod
    def _is_soft_context(normalized_context: str) -> bool:
        return any(term in normalized_context for term in _SOFT_CONSTRAINT_TERMS)

    @staticmethod
    def _is_exclusion_context(normalized_context: str) -> bool:
        return any(term in normalized_context for term in _EXCLUSION_CONSTRAINT_TERMS)

    @staticmethod
    def _soft_constraint_weight(normalized_context: str) -> float:
        if any(term in normalized_context for term in _WEAK_SOFT_CONSTRAINT_TERMS):
            return 0.4
        if "khuyen nghi" in normalized_context or "recommended" in normalized_context:
            return 0.55
        if "de xuat" in normalized_context or "suggested" in normalized_context or "suggest" in normalized_context:
            return 0.5
        return 0.6

    @staticmethod
    def _can_classify_as_exclusion(entry: NormalizedDatasheetSpecEntry) -> bool:
        if entry.value_kind not in {"enum", "text"}:
            return False
        normalized_value = normalize_for_spec_match(entry.normalized_value or entry.value or "")
        if normalized_value in {"true", "false", "yes", "no", "1", "0"}:
            return False
        return TechnicalRequirementParser._map_operator(entry.comparator) in {"eq", "contains"}

    @staticmethod
    def _can_classify_as_soft_preference(entry: NormalizedDatasheetSpecEntry) -> bool:
        if entry.value_kind not in {"enum", "text"}:
            return False
        if TechnicalRequirementParser._map_operator(entry.comparator) not in {"eq", "contains"}:
            return False
        normalized_entry_signals = " ".join(
            normalize_for_spec_match(candidate or "")
            for candidate in (
                entry.field_name.replace("_", " "),
                entry.display_label,
                entry.source_label,
            )
            if candidate
        )
        return any(term in normalized_entry_signals for term in _SOFT_PREFERENCE_FIELD_TERMS)

    @staticmethod
    def _default_soft_constraint_weight_for_field(
        *,
        field_name: str | None,
        product_type: str | None,
    ) -> float | None:
        normalized_product_type = normalize_for_spec_match(product_type or "")
        normalized_field_name = str(field_name or "").strip().lower()
        if not normalized_product_type or not normalized_field_name:
            return None
        hard_fields = _DEFAULT_HARD_FIELDS_BY_PRODUCT_TYPE.get(normalized_product_type, frozenset())
        if normalized_field_name in hard_fields:
            return None
        return _DEFAULT_SOFT_FIELD_WEIGHTS_BY_PRODUCT_TYPE.get(normalized_product_type, {}).get(
            normalized_field_name
        )

    @staticmethod
    def _map_operator(comparator: str) -> str:
        normalized = str(comparator or "").strip().lower()
        return _COMPARATOR_TO_OPERATOR.get(normalized, "eq")

    @staticmethod
    def _coerce_entry_value(entry: NormalizedDatasheetSpecEntry) -> Any:
        raw_value = str(entry.normalized_value or entry.value or "").strip()
        if not raw_value:
            return raw_value

        if entry.value_kind == "number":
            return TechnicalRequirementParser._parse_number(raw_value)
        if entry.value_kind == "boolean":
            lowered = raw_value.lower()
            if lowered in {"true", "yes", "1"}:
                return True
            if lowered in {"false", "no", "0"}:
                return False
        return raw_value

    @staticmethod
    def _parse_number(value: str) -> int | float | str:
        cleaned = value.strip().replace(",", "")
        if re.fullmatch(r"[+-]?\d+", cleaned):
            return int(cleaned)
        if re.fullmatch(r"[+-]?(?:\d+\.\d*|\d*\.\d+)", cleaned):
            numeric = float(cleaned)
            return int(numeric) if numeric.is_integer() else numeric
        return value

    @staticmethod
    def _merge_normalized_spec_entries(
        *,
        primary: tuple[NormalizedDatasheetSpecEntry, ...],
        secondary: tuple[NormalizedDatasheetSpecEntry, ...],
    ) -> tuple[NormalizedDatasheetSpecEntry, ...]:
        if not primary:
            return secondary
        if not secondary:
            return primary

        merged = list(primary)
        seen_fields = {str(item.field_name or "").strip().lower() for item in primary if item.field_name}
        seen_signatures = {
            (
                str(item.field_name or "").strip().lower(),
                str(item.normalized_value or item.value or "").strip().lower(),
            )
            for item in primary
        }
        for item in secondary:
            field_name = str(item.field_name or "").strip().lower()
            signature = (
                field_name,
                str(item.normalized_value or item.value or "").strip().lower(),
            )
            if signature in seen_signatures or (field_name and field_name in seen_fields):
                continue
            merged.append(item)
            seen_signatures.add(signature)
            if field_name:
                seen_fields.add(field_name)
        return tuple(merged)

    @staticmethod
    def _estimate_parse_confidence(blocks: tuple[ParsedRequirementBlock, ...]) -> float:
        if not blocks:
            return 0.0
        average = sum(block.schema.confidence for block in blocks) / len(blocks)
        return round(min(max(average, 0.0), 1.0), 4)

    @staticmethod
    def _estimate_block_confidence(
        *,
        label: str,
        product_type: str,
        normalized_specs: tuple[NormalizedDatasheetSpecEntry, ...],
    ) -> float:
        confidence = 0.35
        if normalized_specs:
            confidence += 0.35
        if product_type and product_type != GENERIC_PRODUCT_TYPE:
            confidence += 0.15
        if label and not TechnicalRequirementParser._is_noisy_label(label):
            confidence += 0.05
        if len(normalized_specs) >= 3:
            confidence += 0.05
        return round(min(confidence, 1.0), 4)

    @staticmethod
    def _count_constraints(*, must_have: tuple[RequirementConstraint, ...], should_have: tuple[RequirementConstraint, ...], exclusions: tuple[RequirementConstraint, ...]) -> int:
        return len(must_have) + len(should_have) + len(exclusions)

    def _should_apply_llm_enrichment_to_rule_block(
        self,
        *,
        rule_block: ParsedRequirementBlock,
        llm_block: Any | None,
    ) -> bool:
        if llm_block is None:
            return False

        rule_constraint_count = self._count_constraints(
            must_have=rule_block.schema.must_have,
            should_have=rule_block.schema.should_have,
            exclusions=rule_block.schema.exclusions,
        )
        llm_constraint_count = self._count_constraints(
            must_have=llm_block.must_have,
            should_have=llm_block.should_have,
            exclusions=llm_block.exclusions,
        )
        has_llm_constraints = llm_constraint_count > 0
        rule_missing = len(rule_block.schema.missing_info)
        llm_missing = len(llm_block.missing_info)
        rule_fields = {
            item.field
            for item in (
                *(rule_block.schema.must_have or ()),
                *(rule_block.schema.should_have or ()),
                *(rule_block.schema.exclusions or ()),
            )
        }
        llm_fields = {
            item.field
            for item in (
                *(llm_block.must_have or ()),
                *(llm_block.should_have or ()),
                *(llm_block.exclusions or ()),
            )
        }

        if llm_constraint_count > rule_constraint_count:
            return True
        if any(field not in rule_fields for field in llm_fields):
            return True
        if rule_constraint_count == 0 and has_llm_constraints:
            return True
        if llm_constraint_count == rule_constraint_count and has_llm_constraints and llm_missing < rule_missing:
            return True
        if (
            rule_block.product_type == GENERIC_PRODUCT_TYPE
            and str(llm_block.product_type or "").strip()
            and llm_block.product_type != GENERIC_PRODUCT_TYPE
        ):
            return True
        if has_llm_constraints and rule_block.schema.context is None and llm_block.context is not None:
            return True
        if has_llm_constraints and rule_block.schema.quantity is None and llm_block.quantity is not None:
            return True
        if has_llm_constraints and int((getattr(llm_block, "metadata", {}) or {}).get("grounding_dropped_constraint_count", 0) or 0) > 0:
            return True
        return False

    @staticmethod
    def _constraint_merge_key(constraint: RequirementConstraint) -> tuple[str, str, str | None, str]:
        return (
            constraint.field,
            constraint.op,
            constraint.unit,
            repr(constraint.value),
        )

    def _merge_constraint_sequences(
        self,
        *,
        primary: tuple[RequirementConstraint, ...],
        secondary: tuple[RequirementConstraint, ...],
    ) -> tuple[RequirementConstraint, ...]:
        if not primary:
            return secondary
        merged = list(primary)
        merged_keys = {self._constraint_merge_key(item) for item in merged}
        merged_fields = {item.field for item in merged}
        for item in secondary:
            merge_key = self._constraint_merge_key(item)
            if merge_key in merged_keys or item.field in merged_fields:
                continue
            merged.append(item)
            merged_keys.add(merge_key)
            merged_fields.add(item.field)
        return tuple(merged)

    @staticmethod
    def _merge_missing_info(
        *,
        primary: tuple[str, ...],
        secondary: tuple[str, ...],
        has_constraints: bool,
    ) -> tuple[str, ...]:
        items: list[str] = []
        for candidate in (*primary, *secondary):
            cleaned = str(candidate or "").strip()
            if not cleaned or cleaned in items:
                continue
            if has_constraints and cleaned == "Could not extract structured technical constraints":
                continue
            items.append(cleaned)
        return tuple(items)

    @staticmethod
    def _target_fields_for_llm_enrichment(
        *,
        block: ParsedRequirementBlock,
        llm_parser: LlmRequirementParser | None = None,
    ) -> tuple[str, ...]:
        normalized_product_type = normalize_for_spec_match(block.product_type or "")
        display_field_map = _DISPLAY_LABEL_TO_CONSTRAINT_FIELD_BY_PRODUCT_TYPE.get(normalized_product_type, {})
        if not display_field_map:
            return ()

        display_text = str(block.display_technical_spec_text or block.technical_spec_text or "").strip()
        if not display_text:
            return ()

        signaled_fields: set[str] = set()
        for entry in split_technical_spec_entries(display_text):
            cleaned_entry = str(entry or "").strip()
            if not cleaned_entry:
                continue
            match = re.match(r"^(?:[-+•●◦▪‣*]\s*)?(?P<label>[^:\n]{2,80}):", cleaned_entry)
            if match is None:
                continue
            normalized_label = normalize_for_spec_match(match.group("label") or "")
            field_name = display_field_map.get(normalized_label)
            if field_name:
                signaled_fields.add(field_name)
        if not signaled_fields:
            return ()

        existing_fields = {
            str(item.field or "").strip().lower()
            for item in (
                *(block.schema.must_have or ()),
                *(block.schema.should_have or ()),
                *(block.schema.exclusions or ()),
            )
            if str(item.field or "").strip()
        }
        existing_fields.update(
            str(item.field_name or "").strip().lower()
            for item in (block.normalized_specs or ())
            if str(item.field_name or "").strip()
        )

        allowed_fields_raw = getattr(llm_parser, "_allowed_existing_block_fields", ()) if llm_parser is not None else ()
        allowed_fields = {
            str(field or "").strip().lower()
            for field in (allowed_fields_raw or ())
            if str(field or "").strip()
        }
        ordered_fields = _LLM_ENRICHMENT_FIELD_PRIORITY_BY_PRODUCT_TYPE.get(normalized_product_type, ())
        return tuple(
            field_name
            for field_name in ordered_fields
            if field_name in signaled_fields
            and field_name not in existing_fields
            and (not allowed_fields or field_name in allowed_fields)
        )

    def _should_try_llm(
        self,
        *,
        rule_result: RequirementParseResult,
        llm_parser: LlmRequirementParser | None = None,
        missing_info_only: bool | None = None,
    ) -> bool:
        if self._logger:
            self._logger.warning(
                f"Checking LLM trigger: confidence={rule_result.confidence}, blocks={len(rule_result.blocks)}, missing_info_only={missing_info_only}"
            )

        use_missing_info_only = (
            self._llm_enrichment_missing_info_only
            if missing_info_only is None
            else bool(missing_info_only)
        )
        # Nếu chỉ enrichment những block thiếu thông tin:
        if use_missing_info_only:
            # Luôn kích hoạt nếu có block bị xé lẻ (fragment) dù ở chế độ missing_info_only
            if any(self._is_low_quality_rule_candidate_block(block) for block in rule_result.blocks):
                return True
            return any(
                block.schema.missing_info
                or self._target_fields_for_llm_enrichment(block=block, llm_parser=llm_parser)
                for block in rule_result.blocks
            )

        # Ép buộc chạy LLM cho luồng Upload (request_id thường bắt đầu bằng 'upload-')
        if str(rule_result.request_id or "").startswith("upload-"):
            if self._logger:
                self._logger.warning(
                    "technical_requirement_parser_llm_trigger_forced",
                    extra={"event": "llm_trigger_forced", "request_id": rule_result.request_id}
                )
            return True

        # Ưu tiên kích hoạt Codex CLI nếu kết quả Rule-based không đạt độ tin cậy tuyệt đối:
        # Tăng ngưỡng lên 1.0 để ép chạy LLM rộng hơn cho Upload Flow
        if rule_result.confidence < 1.0:
            if self._logger:
                self._logger.warning(f"LLM TRIGGER: Confidence {rule_result.confidence} is less than 1.0")
            return True
        
        # Nếu rule-based tìm thấy quá ít block (ví dụ < 5) trong khi đoạn text dài (> 1000 ký tự)
        # thì chắc chắn là đã bỏ sót cấu trúc.
        if len(rule_result.blocks) < 5 and len(rule_result.raw_text) > 1000:
            if self._logger:
                self._logger.warning(f"LLM TRIGGER: Too few blocks ({len(rule_result.blocks)}) for long text")
            return True

        for i, block in enumerate(rule_result.blocks):
            if self._is_low_quality_rule_candidate_block(block):
                if self._logger:
                    self._logger.warning(
                        f"!!! LLM TRIGGER: Detected fragment block at index {i}. Label: '{block.label}', Text: '{block.technical_spec_text}'"
                    )
                return True

    def _should_prefer_llm_result(
        self,
        *,
        rule_result: RequirementParseResult,
        llm_result: RequirementParseResult,
    ) -> bool:
        epsilon = 1e-6
        rule_missing = sum(len(block.schema.missing_info) for block in rule_result.blocks)
        llm_missing = sum(len(block.schema.missing_info) for block in llm_result.blocks)
        
        rule_constraints = sum(
            len(block.schema.must_have) + len(block.schema.should_have) 
            for block in rule_result.blocks
        )
        llm_constraints = sum(
            len(block.schema.must_have) + len(block.schema.should_have) 
            for block in llm_result.blocks
        )

        # Nếu LLM tìm thấy nhiều thiết bị hơn đáng kể (ví dụ nhiều hơn 2 block)
        if len(llm_result.blocks) >= len(rule_result.blocks) + 2 and llm_result.confidence > 0.4:
            return True

        # Nếu LLM trích xuất được nhiều ràng buộc kỹ thuật (constraints) hơn hẳn
        if llm_constraints > rule_constraints + 5 and llm_result.confidence + 0.1 >= rule_result.confidence:
            return True

        rule_enriched_blocks = sum(
            1
            for block in rule_result.blocks
            if str(block.schema.metadata.get("parser_backend") or "").strip().lower() == "rule+llm"
        )
        llm_enriched_blocks = sum(
            1
            for block in llm_result.blocks
            if str(block.schema.metadata.get("parser_backend") or "").strip().lower() == "rule+llm"
        )
        rule_low_quality = sum(1 for block in rule_result.blocks if self._is_low_quality_rule_candidate_block(block))
        llm_low_quality = sum(1 for block in llm_result.blocks if self._is_low_quality_rule_candidate_block(block))

        # Nếu LLM giúp giảm số lượng block "rác/mảnh vỡ", hãy ưu tiên LLM
        if llm_low_quality < rule_low_quality:
            return True

        if llm_result.confidence + epsilon >= rule_result.confidence + 0.05:
            return True
            
        if (
            llm_enriched_blocks > rule_enriched_blocks
            and llm_result.confidence + epsilon >= max(0.0, rule_result.confidence - 0.05)
        ):
            return True
        return False
        if llm_missing < rule_missing and llm_result.confidence + epsilon >= max(0.0, rule_result.confidence - 0.05):
            return True
        rule_generic = sum(1 for block in rule_result.blocks if block.product_type == GENERIC_PRODUCT_TYPE)
        llm_generic = sum(1 for block in llm_result.blocks if block.product_type == GENERIC_PRODUCT_TYPE)
        if llm_generic < rule_generic and llm_result.confidence + epsilon >= max(0.0, rule_result.confidence - 0.05):
            return True
        return False

    @staticmethod
    def _serialize_llm_constraint_classification(block: Any) -> list[dict[str, Any]]:
        details: list[dict[str, Any]] = []
        for classification, constraints in (
            ("must_have", getattr(block, "must_have", ()) or ()),
            ("should_have", getattr(block, "should_have", ()) or ()),
            ("exclusions", getattr(block, "exclusions", ()) or ()),
        ):
            for constraint in constraints:
                details.append(
                    {
                        "field": constraint.field,
                        "classification": classification,
                        "context_lines": [],
                    }
                )
        return details

    def _log_llm_fallback_failure(
        self,
        *,
        request_id: str,
        error: Exception,
        stage_name: str = "primary",
    ) -> None:
        if self._logger is None or not hasattr(self._logger, "warning"):
            return
        self._logger.warning(
            "llm_requirement_parser_failed",
            extra={
                "event": "llm_requirement_parser_failed",
                "request_id": str(request_id or "").strip() or None,
                "stage_name": str(stage_name or "").strip() or "primary",
                "error": str(error),
            },
        )

    def _post_process_device_blocks(
        self,
        *,
        device_blocks: list[DeviceSpecBlock],
        fallback_product_type: str,
    ) -> list[DeviceSpecBlock]:
        if not device_blocks:
            return []

        states: list[PostProcessState] = [PostProcessState(blocks=(), score=0.0)]
        for block in sorted(device_blocks, key=lambda item: int(getattr(item, "index", 0) or 0)):
            option_sets = self._generate_post_process_block_options(
                block=block,
                fallback_product_type=fallback_product_type,
            )
            next_states: list[PostProcessState] = []
            for state in states:
                for option_blocks in option_sets:
                    next_states.extend(
                        self._expand_post_process_state(
                            state=state,
                            option_blocks=option_blocks,
                        )
                    )
            states = self._prune_post_process_states(next_states)

        if not states:
            return self._ensure_strictly_increasing_block_indexes(list(device_blocks))

        best_state = max(
            states,
            key=lambda state: (state.score, len(state.blocks)),
        )
        return self._ensure_strictly_increasing_block_indexes(list(best_state.blocks))

    def _generate_post_process_block_options(
        self,
        *,
        block: DeviceSpecBlock,
        fallback_product_type: str,
    ) -> list[list[DeviceSpecBlock]]:
        if self._should_preserve_item_boundary(block):
            return [[block]]

        options: list[list[DeviceSpecBlock]] = [[block]]

        reparsed_option = self._reparse_device_block_option(
            block=block,
            fallback_product_type=fallback_product_type,
        )
        if reparsed_option:
            options.append(reparsed_option)

        late_header_split = self._split_device_block_on_late_item_header(
            block=block,
            fallback_product_type=fallback_product_type,
        )
        if late_header_split:
            options.append(late_header_split)

        bundle_split = self._split_bundle_device_block_if_needed(block=block)
        if len(bundle_split) > 1:
            options.append(bundle_split)

        deduped: list[list[DeviceSpecBlock]] = []
        seen_signatures: set[tuple[tuple[int, str, str, str], ...]] = set()
        for option in options:
            signature = self._post_process_option_signature(option)
            if signature in seen_signatures:
                continue
            seen_signatures.add(signature)
            deduped.append(option)
        return deduped or [[block]]

    def _expand_post_process_state(
        self,
        *,
        state: PostProcessState,
        option_blocks: list[DeviceSpecBlock],
    ) -> list[PostProcessState]:
        branches: list[list[DeviceSpecBlock]] = [list(state.blocks)]
        for block in option_blocks:
            next_branches: list[list[DeviceSpecBlock]] = []
            for branch in branches:
                kept_branch = list(branch)
                kept_branch.append(block)
                next_branches.append(kept_branch)
                if branch and self._should_merge_block_with_previous(previous=branch[-1], candidate=block):
                    merged_branch = list(branch)
                    merged_branch[-1] = self._merge_block_into_previous(previous=merged_branch[-1], candidate=block)
                    next_branches.append(merged_branch)
            branches = self._prune_post_process_branch_lists(next_branches)

        return [
            PostProcessState(
                blocks=tuple(branch),
                score=self._score_post_process_blocks(branch),
            )
            for branch in branches
        ]

    def _prune_post_process_branch_lists(
        self,
        branches: list[list[DeviceSpecBlock]],
        *,
        beam_width: int = 4,
    ) -> list[list[DeviceSpecBlock]]:
        states = [
            PostProcessState(
                blocks=tuple(branch),
                score=self._score_post_process_blocks(branch),
            )
            for branch in branches
        ]
        return [list(state.blocks) for state in self._prune_post_process_states(states, beam_width=beam_width)]

    def _prune_post_process_states(
        self,
        states: list[PostProcessState],
        *,
        beam_width: int = 8,
    ) -> list[PostProcessState]:
        best_by_signature: dict[tuple[tuple[int, str, str, str], ...], PostProcessState] = {}
        for state in states:
            signature = self._post_process_option_signature(list(state.blocks))
            current_best = best_by_signature.get(signature)
            if current_best is None or state.score > current_best.score:
                best_by_signature[signature] = state
        ordered = sorted(
            best_by_signature.values(),
            key=lambda state: (state.score, len(state.blocks)),
            reverse=True,
        )
        return ordered[: max(1, int(beam_width or 1))]

    def _score_post_process_blocks(self, blocks: list[DeviceSpecBlock] | tuple[DeviceSpecBlock, ...]) -> float:
        ordered_blocks = tuple(blocks)
        if not ordered_blocks:
            return 0.0

        score = min(len(ordered_blocks), 12) * 2.0
        for position, block in enumerate(ordered_blocks):
            score += self._score_post_process_block(block)
            if position > 0:
                score += self._score_post_process_transition(
                    previous=ordered_blocks[position - 1],
                    candidate=block,
                )
        return score

    def _score_post_process_block(self, block: DeviceSpecBlock) -> float:
        label = str(getattr(block, "label", "") or "").strip()
        product_type = str(getattr(block, "product_type", "") or "").strip()
        lines = [line.strip() for line in str(getattr(block, "text", "") or "").splitlines() if line.strip()]

        score = 0.0
        if not label:
            return -20.0
        if self._is_non_technical_block_label(label):
            score -= 18.0
        if self._is_low_quality_block(block):
            score -= 8.0
        else:
            score += 8.0
        if product_type and product_type != GENERIC_PRODUCT_TYPE:
            score += 4.0
        if self._is_concise_technical_block_label(label):
            score += 3.0
        if TbmtDeviceMatcher._looks_like_spec_continuation_label(label):
            score -= 16.0
        if self._find_late_item_header_position(
            lines=lines,
            current_index=int(getattr(block, "index", 0) or 0),
            current_label=label,
        ) is not None:
            score -= 14.0
        if self._block_has_type_conflict(block):
            score -= 8.0
        if self._block_matches_product_type_signals(block):
            score += 3.0
        if len(lines) <= 1:
            score -= 1.0
        return score

    def _score_post_process_transition(self, *, previous: DeviceSpecBlock, candidate: DeviceSpecBlock) -> float:
        previous_index = int(getattr(previous, "index", 0) or 0)
        candidate_index = int(getattr(candidate, "index", 0) or 0)
        candidate_label = str(getattr(candidate, "label", "") or "").strip()
        score = 0.0

        if candidate_index < previous_index:
            score -= 24.0
        elif candidate_index == previous_index:
            if TbmtDeviceMatcher._looks_like_spec_continuation_label(candidate_label):
                score += 1.5
            else:
                score -= 12.0
        elif candidate_index == previous_index + 1:
            score += 2.0
        elif candidate_index <= previous_index + 3:
            score += 0.5
        else:
            score -= 1.5

        previous_type = normalize_for_spec_match(getattr(previous, "product_type", "") or "")
        candidate_type = normalize_for_spec_match(getattr(candidate, "product_type", "") or "")
        candidate_label_normalized = normalize_for_spec_match(candidate_label)
        if previous_type == "computer" and candidate_type == "monitor":
            score += 2.0
        if previous_type == "monitor" and candidate_type == "computer":
            if any(token in candidate_label_normalized for token in ("xach tay", "laptop", "notebook", "may tinh")):
                score += 2.0
        return score

    def _reparse_device_block_option(
        self,
        *,
        block: DeviceSpecBlock,
        fallback_product_type: str,
    ) -> list[DeviceSpecBlock]:
        reparsed = self._device_matcher.extract_device_blocks(
            technical_spec_text=block.text,
            fallback_product_type=fallback_product_type,
        )
        if len(reparsed) <= 1:
            return []

        reparsed = sorted(reparsed, key=lambda item: int(getattr(item, "index", 0) or 0))
        distinct_indexes = {int(getattr(item, "index", 0) or 0) for item in reparsed}
        if len(distinct_indexes) <= 1:
            return []

        return reparsed

    def _split_device_block_if_needed(
        self,
        *,
        block: DeviceSpecBlock,
        fallback_product_type: str,
    ) -> list[DeviceSpecBlock]:
        options = self._generate_post_process_block_options(
            block=block,
            fallback_product_type=fallback_product_type,
        )
        best_option = max(
            options,
            key=self._score_post_process_blocks,
        )
        return best_option or [block]

    def _split_device_block_on_late_item_header(
        self,
        *,
        block: DeviceSpecBlock,
        fallback_product_type: str,
    ) -> list[DeviceSpecBlock]:
        lines = [line.strip() for line in str(block.text or "").splitlines() if line.strip()]
        if len(lines) < 3:
            return []

        current_index = int(getattr(block, "index", 0) or 0)
        current_label = str(getattr(block, "label", "") or "").strip()
        header_position = self._find_late_item_header_position(
            lines=lines,
            current_index=current_index,
            current_label=current_label,
        )

        if header_position is None:
            return []

        prefix_lines = lines[:header_position]
        suffix_lines = lines[header_position:]
        split_blocks: list[DeviceSpecBlock] = []

        if prefix_lines:
            split_blocks.append(
                DeviceSpecBlock(
                    index=current_index,
                    label=str(getattr(block, "label", "") or "").strip(),
                    text="\n".join(prefix_lines).strip(),
                    product_type=str(getattr(block, "product_type", "") or "").strip() or fallback_product_type,
                )
            )

        suffix_text = "\n".join(suffix_lines).strip()
        if suffix_text:
            reparsed_suffix = self._device_matcher.extract_device_blocks(
                technical_spec_text=suffix_text,
                fallback_product_type=fallback_product_type,
            )
            if reparsed_suffix:
                start_index = current_index + (1 if prefix_lines else 0)
                split_blocks.extend(
                    self._rebase_split_block_indexes(
                        blocks=reparsed_suffix,
                        start_index=max(1, start_index),
                    )
                )
            else:
                split_blocks.append(
                    DeviceSpecBlock(
                        index=current_index + (1 if prefix_lines else 0),
                        label=str(getattr(block, "label", "") or "").strip() or f"Item {current_index}",
                        text=suffix_text,
                        product_type=str(getattr(block, "product_type", "") or "").strip() or fallback_product_type,
                    )
                )

        return split_blocks if len(split_blocks) > 1 else []

    def _find_late_item_header_position(
        self,
        *,
        lines: list[str],
        current_index: int,
        current_label: str,
    ) -> int | None:
        if len(lines) < 2:
            return None

        current_label_is_continuation = TbmtDeviceMatcher._looks_like_spec_continuation_label(current_label)
        for position, line in enumerate(lines[1:], start=1):
            candidate = self._device_matcher._parse_item_row_candidate(line, next_implicit_index=None)
            if candidate is None or not bool(getattr(candidate, "explicit_index", False)):
                continue
            candidate_label = str(getattr(candidate, "label", "") or "").strip()
            if TbmtDeviceMatcher._looks_like_spec_continuation_label(candidate_label):
                continue
            candidate_index = int(getattr(candidate, "index", 0) or 0)
            if candidate_index < current_index:
                continue
            if candidate_index == current_index:
                if not current_label_is_continuation:
                    continue
            else:
                next_line = lines[position + 1] if position + 1 < len(lines) else ""
                scored = self._device_matcher._score_row_candidate(
                    candidate=candidate,
                    current_index=current_index,
                    current_lines=lines[:position],
                    next_line=next_line,
                )
                if float(getattr(scored, "score", 0.0) or 0.0) <= 0.0:
                    continue
            return position
        return None

    @staticmethod
    def _rebase_split_block_indexes(
        *,
        blocks: list[DeviceSpecBlock],
        start_index: int,
    ) -> list[DeviceSpecBlock]:
        rebased: list[DeviceSpecBlock] = []
        next_index = max(1, int(start_index or 1))
        for block in blocks:
            rebased.append(
                DeviceSpecBlock(
                    index=next_index,
                    label=str(getattr(block, "label", "") or "").strip(),
                    text=str(getattr(block, "text", "") or "").strip(),
                    product_type=str(getattr(block, "product_type", "") or "").strip() or GENERIC_PRODUCT_TYPE,
                )
            )
            next_index += 1
        return rebased

    def _split_bundle_device_block_if_needed(self, *, block: DeviceSpecBlock) -> list[DeviceSpecBlock]:
        normalized_type = normalize_for_spec_match(block.product_type or "")
        normalized_label = normalize_for_spec_match(block.label or "")
        if any(token in normalized_label for token in ("xach tay", "laptop", "notebook")):
            return [block]
        if normalized_type != "computer" and not any(
            token in normalized_label for token in ("may tinh", "desktop", "computer", "workstation")
        ):
            return [block]

        entries = [entry.strip() for entry in split_technical_spec_entries(block.text) if str(entry or "").strip()]
        if len(entries) < 2:
            return [block]

        computer_entries: list[str] = []
        monitor_entries: list[str] = []
        in_monitor_section = False
        for entry in entries:
            if self._is_explicit_monitor_bundle_entry(entry):
                in_monitor_section = True
                monitor_entries.append(entry)
                continue
            if in_monitor_section and self._looks_like_monitor_bundle_follow_up_entry(entry):
                monitor_entries.append(entry)
                continue
            in_monitor_section = False
            computer_entries.append(entry)

        if not computer_entries or not monitor_entries:
            return [block]

        computer_index = int(block.index or 0)
        monitor_index = computer_index + 1 if computer_index > 0 else 2

        return [
            DeviceSpecBlock(
                index=computer_index,
                label=str(block.label or "").strip() or "Computer",
                text="\n".join(computer_entries).strip(),
                product_type="Computer",
            ),
            DeviceSpecBlock(
                index=monitor_index,
                label=self._build_bundle_monitor_label(block),
                text="\n".join(monitor_entries).strip(),
                product_type="Monitor",
            ),
        ]

    @staticmethod
    def _build_bundle_monitor_label(block: DeviceSpecBlock) -> str:
        source_label = str(getattr(block, "label", "") or "").strip()
        if any(ord(char) > 127 for char in source_label):
            return "Màn hình"
        return "Monitor"

    @staticmethod
    def _is_explicit_monitor_bundle_entry(entry: str) -> bool:
        normalized = normalize_for_spec_match(entry or "")
        return any(term in normalized for term in _MONITOR_BUNDLE_ENTRY_TERMS)

    @staticmethod
    def _looks_like_monitor_bundle_follow_up_entry(entry: str) -> bool:
        normalized = normalize_for_spec_match(entry or "")
        if not normalized:
            return False
        if any(term in normalized for term in _MONITOR_BUNDLE_COMPUTER_TERMS):
            return False
        if any(term in normalized for term in _MONITOR_BUNDLE_ENTRY_TERMS):
            return True
        has_size = _MONITOR_BUNDLE_INCH_PATTERN.search(normalized) is not None
        has_resolution = _MONITOR_BUNDLE_RESOLUTION_PATTERN.search(normalized) is not None
        has_refresh = _MONITOR_BUNDLE_HZ_PATTERN.search(normalized) is not None
        has_display_field = any(term in normalized for term in _MONITOR_BUNDLE_FIELD_TERMS)
        return bool((has_size and (has_resolution or has_refresh or has_display_field)) or ((has_resolution or has_refresh) and has_display_field))

    @staticmethod
    def _ensure_strictly_increasing_block_indexes(blocks: list[DeviceSpecBlock]) -> list[DeviceSpecBlock]:
        if not blocks:
            return []
        normalized_blocks: list[DeviceSpecBlock] = []
        previous_index = 0
        for position, block in enumerate(blocks, start=1):
            candidate_index = int(getattr(block, "index", 0) or 0)
            if candidate_index <= previous_index:
                candidate_index = previous_index + 1
            if candidate_index <= 0:
                candidate_index = max(1, position)
            if candidate_index != int(getattr(block, "index", 0) or 0):
                block = DeviceSpecBlock(
                    index=candidate_index,
                    label=str(getattr(block, "label", "") or "").strip(),
                    text=str(getattr(block, "text", "") or "").strip(),
                    product_type=str(getattr(block, "product_type", "") or "").strip() or GENERIC_PRODUCT_TYPE,
                    metadata=dict(getattr(block, "metadata", {}) or {}),
                )
            normalized_blocks.append(block)
            previous_index = candidate_index
        return normalized_blocks

    @staticmethod
    def _should_merge_block_with_previous(*, previous: DeviceSpecBlock, candidate: DeviceSpecBlock) -> bool:
        candidate_index = int(getattr(candidate, "index", 0) or 0)
        previous_index = int(getattr(previous, "index", 0) or 0)
        if candidate_index < previous_index:
            return False

        candidate_label = str(getattr(candidate, "label", "") or "").strip()
        candidate_text = str(getattr(candidate, "text", "") or "").strip()
        candidate_lines = [line.strip() for line in candidate_text.splitlines() if line.strip()]
        if not candidate_label or not candidate_lines:
            return True

        looks_like_continuation = TbmtDeviceMatcher._looks_like_spec_continuation_label(candidate_label)
        if candidate_index == previous_index:
            return looks_like_continuation
        if looks_like_continuation:
            return True

        # Gộp các thông số phần cứng (CPU, RAM, HDD) nếu candidate_label là thông số phụ.
        if TechnicalSpecExtractor._looks_like_wrapped_spec_continuation(previous.text, candidate_label):
            return True

        if TechnicalRequirementParser._is_low_quality_block(candidate) and len(candidate_lines) <= 3:
            return True

        candidate_type = str(getattr(candidate, "product_type", "") or "").strip()
        previous_type = str(getattr(previous, "product_type", "") or "").strip()
        if (
            candidate_type == GENERIC_PRODUCT_TYPE
            and previous_type
            and previous_type != GENERIC_PRODUCT_TYPE
            and len(candidate_label.split()) <= 3
            and TechnicalRequirementParser._is_noisy_label(candidate_label)
        ):
            return True

        return False

    @staticmethod
    def _merge_block_into_previous(*, previous: DeviceSpecBlock, candidate: DeviceSpecBlock) -> DeviceSpecBlock:
        candidate_lines = [line.strip() for line in str(getattr(candidate, "text", "") or "").splitlines() if line.strip()]
        candidate_label = str(getattr(candidate, "label", "") or "").strip()
        if (
            candidate_lines
            and re.match(r"^\s*\d{1,2}(?:\.\d{1,2}){0,2}\s+", candidate_lines[0])
            and not TbmtDeviceMatcher._looks_like_spec_continuation_label(candidate_label)
        ):
            candidate_lines = candidate_lines[1:] or candidate_lines

        merged_text = str(getattr(previous, "text", "") or "").strip()
        if candidate_lines:
            merged_text = "\n".join(part for part in (merged_text, "\n".join(candidate_lines)) if part).strip()

        return DeviceSpecBlock(
            index=int(getattr(previous, "index", 0) or 0),
            label=str(getattr(previous, "label", "") or "").strip() or str(getattr(candidate, "label", "") or "").strip(),
            text=merged_text,
            product_type=str(getattr(previous, "product_type", "") or "").strip()
            or str(getattr(candidate, "product_type", "") or "").strip()
            or GENERIC_PRODUCT_TYPE,
            metadata={
                **dict(getattr(candidate, "metadata", {}) or {}),
                **dict(getattr(previous, "metadata", {}) or {}),
            },
        )

    @staticmethod
    def _post_process_option_signature(blocks: list[DeviceSpecBlock] | tuple[DeviceSpecBlock, ...]) -> tuple[tuple[int, str, str, str], ...]:
        return tuple(
            (
                int(getattr(block, "index", 0) or 0),
                normalize_for_spec_match(str(getattr(block, "label", "") or "")),
                normalize_for_spec_match(str(getattr(block, "product_type", "") or "")),
                normalize_for_spec_match(str(getattr(block, "text", "") or ""))[:240],
            )
            for block in blocks
        )

    def _block_has_type_conflict(self, block: DeviceSpecBlock) -> bool:
        normalized_type = normalize_for_spec_match(getattr(block, "product_type", "") or "")
        normalized_text = normalize_for_spec_match(getattr(block, "text", "") or "")
        if not normalized_text or not normalized_type:
            return False

        monitor_hits = sum(
            1
            for term in (*_MONITOR_BUNDLE_ENTRY_TERMS, *_MONITOR_BUNDLE_FIELD_TERMS)
            if term in normalized_text
        )
        computer_hits = sum(1 for term in _MONITOR_BUNDLE_COMPUTER_TERMS if term in normalized_text)
        if normalized_type == "monitor":
            return computer_hits >= 2 and monitor_hits <= max(1, computer_hits // 2)
        if normalized_type == "computer":
            label = str(getattr(block, "label", "") or "").strip()
            if TbmtDeviceMatcher._looks_like_spec_continuation_label(label):
                return True
            return monitor_hits >= 3 and computer_hits == 0
        return False

    def _block_matches_product_type_signals(self, block: DeviceSpecBlock) -> bool:
        normalized_type = normalize_for_spec_match(getattr(block, "product_type", "") or "")
        normalized_text = normalize_for_spec_match(getattr(block, "text", "") or "")
        normalized_label = normalize_for_spec_match(getattr(block, "label", "") or "")
        if not normalized_type:
            return False
        if normalized_type == "monitor":
            return any(term in normalized_text for term in _MONITOR_BUNDLE_ENTRY_TERMS) or any(
                term in normalized_text for term in _MONITOR_BUNDLE_FIELD_TERMS
            )
        if normalized_type == "computer":
            return any(term in normalized_text or term in normalized_label for term in ("may tinh", "desktop", "workstation", "xach tay", "laptop", "notebook", "cpu", "ram", "ssd"))
        return normalized_type != normalize_for_spec_match(GENERIC_PRODUCT_TYPE)

    @staticmethod
    def _merge_device_blocks(
        *,
        primary_blocks: list[DeviceSpecBlock],
        fallback_blocks: list[DeviceSpecBlock],
    ) -> list[DeviceSpecBlock]:
        if not primary_blocks:
            return list(fallback_blocks)
        if not fallback_blocks:
            return list(primary_blocks)

        merged_by_index: dict[int, DeviceSpecBlock] = {}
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
                if TechnicalRequirementParser._should_prefer_block(
                    candidate=candidate,
                    current=current,
                ):
                    merged_by_index[index] = candidate
                continue

            if TechnicalRequirementParser._is_low_quality_block(candidate):
                continue
            merged_by_index[index] = candidate
            order.append(index)

        ordered = [merged_by_index[idx] for idx in order if idx in merged_by_index]
        return sorted(ordered, key=lambda item: int(getattr(item, "index", 0) or 0))

    @staticmethod
    def _should_prefer_block(*, candidate: DeviceSpecBlock, current: DeviceSpecBlock) -> bool:
        candidate_label = str(getattr(candidate, "label", "") or "").strip()
        current_label = str(getattr(current, "label", "") or "").strip()
        if not candidate_label:
            return False
        if TbmtDeviceMatcher._looks_like_spec_continuation_label(candidate_label):
            return False

        candidate_type = str(getattr(candidate, "product_type", "") or "").strip()
        current_type = str(getattr(current, "product_type", "") or "").strip()
        if current_type == GENERIC_PRODUCT_TYPE and candidate_type and candidate_type != GENERIC_PRODUCT_TYPE:
            return True

        candidate_noisy = TechnicalRequirementParser._is_noisy_label(candidate_label)
        current_noisy = TechnicalRequirementParser._is_noisy_label(current_label)
        if current_noisy and not candidate_noisy:
            return True

        if current_label and len(candidate_label) < int(len(current_label) * 0.7):
            if len(candidate_label.split()) >= 2:
                return True
        return False

    @staticmethod
    def _is_low_quality_block(block: DeviceSpecBlock) -> bool:
        label = str(getattr(block, "label", "") or "").strip()
        if not label:
            return True
        product_type = str(getattr(block, "product_type", "") or "").strip()
        if product_type != GENERIC_PRODUCT_TYPE:
            return False
        if len(label.split()) > 14:
            return True
        return TechnicalRequirementParser._is_noisy_label(label)

    @staticmethod
    def _is_low_quality_rule_candidate_block(block: ParsedRequirementBlock) -> bool:
        label = str(getattr(block, "label", "") or "").strip()
        if not label:
            return True
        if TechnicalRequirementParser._is_non_technical_block_label(label):
            return True
        if TbmtDeviceMatcher._looks_like_spec_continuation_label(label):
            return True
        if TechnicalRequirementParser._is_noisy_label(label):
            return True

        normalized_label = normalize_for_spec_match(label)
        if not normalized_label:
            return True
        if any(normalized_label.startswith(term) for term in _RULE_CANDIDATE_FIELD_LABEL_TERMS):
            return True
        if label[:1].isdigit():
            return True
        if ":" in label and not TechnicalRequirementParser._label_has_item_signal(normalized_label):
            return True
        if len(normalized_label.split()) <= 3 and not TechnicalRequirementParser._label_has_item_signal(normalized_label):
            return True
            
        # MỚI: Nhận diện các nhãn bị xé lẻ (fragments)
        # Nếu nhãn kết thúc bằng các từ nối hoặc giới từ, khả năng cao là bị ngắt câu sai.
        if any(normalized_label.endswith(f" {term}") for term in ("cua", "phia", "va", "voi", "tai", "cho", "la", "theo")):
            return True
            
        if normalized_label in ("ket noi cua", "man hinh cong", "ket noi phia"):
            return True

        # MỚI: Kiểm tra cả nội dung spec text và label
        spec_text = str(block.technical_spec_text or "").strip()
        label_text = str(block.label or "").strip()
        
        # Nếu cả nhãn và nội dung đều quá ngắn (dưới 50 ký tự) và KHÔNG CÓ SỐ
        # thì 99% đây là một phần của câu bị xé lẻ từ PDF layout.
        combined_text = f"{label_text} {spec_text}".strip()
        if len(combined_text) < 50 and not any(char.isdigit() for char in combined_text):
             return True
        
        # Kiểm tra nếu kết thúc bằng các từ lửng lơ
        normalized_combined = normalize_for_spec_match(combined_text)
        if any(normalized_combined.endswith(f" {term}") for term in ("cua", "phia", "va", "voi", "tai", "cho", "la", "theo", "gom")):
            return True

        return False

    @staticmethod
    def _label_has_item_signal(normalized_label: str) -> bool:
        return any(term in normalized_label for term in _RULE_CANDIDATE_ITEM_SIGNAL_TERMS)

    @staticmethod
    def _parse_result_has_non_technical_heading_block(parse_result: RequirementParseResult) -> bool:
        for block in parse_result.blocks:
            if TechnicalRequirementParser._is_non_technical_block_label(block.label):
                return True
            block_text = str(block.display_technical_spec_text or block.technical_spec_text or "")[:600]
            if TechnicalRequirementParser._contains_non_technical_block_terms(block_text):
                return True
        return False

    @staticmethod
    def _contains_non_technical_block_terms(value: str | None) -> bool:
        normalized = normalize_for_spec_match(value or "")
        if not normalized:
            return False
        return any(term in normalized for term in _NON_TECHNICAL_BLOCK_LABEL_TERMS)

    @staticmethod
    def _is_non_technical_block_label(value: str | None) -> bool:
        label = str(value or "").strip()
        if not label:
            return True
        if label.lstrip().startswith("#"):
            return True
        return TechnicalRequirementParser._contains_non_technical_block_terms(label)

    @staticmethod
    def _is_concise_technical_block_label(value: str | None) -> bool:
        label = str(value or "").strip()
        if not label or TechnicalRequirementParser._is_non_technical_block_label(label):
            return False
        return 1 <= len(label.split()) <= 8

    @staticmethod
    def _text_looks_like_table_payload(value: str | None) -> bool:
        text = str(value or "").strip()
        if not text:
            return False
        table_line_count = sum(
            1 for line in text.splitlines() if str(line or "").strip().startswith("|") and str(line or "").strip().endswith("|")
        )
        return table_line_count >= 3

    @staticmethod
    def _is_noisy_label(label: str) -> bool:
        normalized = normalize_for_spec_match(label)
        if not normalized:
            return True
        if len(normalized.split()) > 18:
            return True
        return any(term in normalized for term in _NOISY_LABEL_TERMS)
