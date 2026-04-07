from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping

from src.ai.device_matcher import GENERIC_PRODUCT_TYPE, DeviceSpecBlock, TbmtDeviceMatcher
from src.ai.spec_extractor import TechnicalSpecExtractor
from src.services.datasheet_normalized_specs import NormalizedDatasheetSpecEntry
from src.services.datasheet_relevance import format_technical_spec_text_for_display, normalize_for_spec_match
from src.services.requirement_schema import (
    RequirementConstraint,
    RequirementSchema,
    RequirementSourceFile,
)
from src.services.tbmt_normalized_specs import extract_normalized_tbmt_specs

TECHNICAL_REQUIREMENT_PARSER_VERSION = 4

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


class TechnicalRequirementParser:
    def __init__(self, *, spec_extractor: TechnicalSpecExtractor | None = None) -> None:
        self._spec_extractor = spec_extractor or TechnicalSpecExtractor()
        self._device_matcher = TbmtDeviceMatcher(
            spec_extractor=self._spec_extractor,
            product_matcher=None,
        )

    def parse_text(
        self,
        *,
        request_id: str,
        raw_text: str,
        source_file: RequirementSourceFile | Mapping[str, Any] | None = None,
        requested_product_type: str | None = None,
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

        device_blocks = self._device_matcher.extract_device_blocks(
            technical_spec_text=technical_spec_text,
            fallback_product_type=fallback_product_type,
        )
        if source_text != technical_spec_text:
            fallback_blocks = self._device_matcher.extract_device_blocks(
                technical_spec_text=source_text,
                fallback_product_type=fallback_product_type,
            )
            device_blocks = self._merge_device_blocks(
                primary_blocks=device_blocks,
                fallback_blocks=fallback_blocks,
            )
        if not device_blocks and source_text != technical_spec_text:
            technical_spec_text = source_text
            device_blocks = self._device_matcher.extract_device_blocks(
                technical_spec_text=technical_spec_text,
                fallback_product_type=fallback_product_type,
            )
        if not device_blocks:
            raise ValueError("Could not extract meaningful technical requirements from text")

        total_blocks = len(device_blocks)
        parsed_blocks = tuple(
            self._build_parsed_block(
                block=block,
                request_id=cleaned_request_id,
                total_blocks=total_blocks,
                source_file=normalized_source_file,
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
            request_id=cleaned_request_id,
            raw_text=source_text,
            technical_spec_text=technical_spec_text,
            display_technical_spec_text=display_technical_spec_text,
            product_type=summarized_product_type,
            source_file=normalized_source_file,
            confidence=confidence,
            blocks=parsed_blocks,
        )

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
        normalized_specs = tuple(
            extract_normalized_tbmt_specs(
                technical_spec_text=block.text,
                product_type=resolved_product_type,
                device_label=block.label,
            )
        )
        display_technical_spec_text = format_technical_spec_text_for_display(
            block.text,
            product_type=resolved_product_type,
        )
        must_have, should_have, exclusions, classification_details = self._classify_constraints(
            normalized_specs=normalized_specs,
            technical_spec_text=block.text,
        )
        missing_info = ()
        if not any((must_have, should_have, exclusions)):
            missing_info = ("Could not extract structured technical constraints",)

        schema = RequirementSchema(
            request_id=self._build_block_request_id(
                base_request_id=request_id,
                block_index=block.index,
                total_blocks=total_blocks,
            ),
            source_file=source_file,
            device_type=resolved_product_type,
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

    def _classify_constraints(
        self,
        *,
        normalized_specs: tuple[NormalizedDatasheetSpecEntry, ...],
        technical_spec_text: str,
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
        normalized_context: str,
    ) -> RequirementConstraint:
        weight = TechnicalRequirementParser._soft_constraint_weight(normalized_context)
        return RequirementConstraint(
            field=constraint.field,
            op=constraint.op,
            value=constraint.value,
            unit=constraint.unit,
            weight=weight,
            source=constraint.source,
            confidence=constraint.confidence,
            description=constraint.description,
        )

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
    def _is_noisy_label(label: str) -> bool:
        normalized = normalize_for_spec_match(label)
        if not normalized:
            return True
        if len(normalized.split()) > 18:
            return True
        return any(term in normalized for term in _NOISY_LABEL_TERMS)
