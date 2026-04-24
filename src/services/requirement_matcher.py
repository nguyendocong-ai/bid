from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping, Sequence

from src.services.datasheet_relevance import normalize_for_spec_match
from src.services.requirement_schema import RequirementConstraint, RequirementSchema


@dataclass(frozen=True)
class ConstraintMatchDetail:
    field: str
    op: str
    expected_value: Any
    actual_value: Any | None
    actual_normalized_value: Any | None
    status: str
    unit: str | None = None
    description: str | None = None
    source: str | None = None
    actual_display_label: str | None = None
    actual_source_label: str | None = None
    actual_unit: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "op": self.op,
            "expected_value": self.expected_value,
            "actual_value": self.actual_value,
            "actual_normalized_value": self.actual_normalized_value,
            "status": self.status,
            "unit": self.unit,
            "description": self.description,
            "source": self.source,
            "actual_display_label": self.actual_display_label,
            "actual_source_label": self.actual_source_label,
            "actual_unit": self.actual_unit,
        }


@dataclass(frozen=True)
class CandidateConstraintEvaluation:
    status: str
    actual_value: Any | None
    actual_normalized_value: Any | None
    candidate: Any | None = None


@dataclass(frozen=True)
class RequirementMatchResult:
    passed: bool
    fully_matched: bool
    has_unknown_constraints: bool
    matched_constraints: int
    missing_constraints: int
    mismatched_constraints: int
    exclusion_violations: int
    soft_score: float
    evidence_quality: float
    total_constraints: int
    details: tuple[ConstraintMatchDetail, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "fully_matched": self.fully_matched,
            "has_unknown_constraints": self.has_unknown_constraints,
            "matched_constraints": self.matched_constraints,
            "missing_constraints": self.missing_constraints,
            "mismatched_constraints": self.mismatched_constraints,
            "exclusion_violations": self.exclusion_violations,
            "soft_score": self.soft_score,
            "evidence_quality": self.evidence_quality,
            "total_constraints": self.total_constraints,
            "details": [item.to_dict() for item in self.details],
        }


class RequirementMatcher:
    def evaluate(
        self,
        *,
        schema: RequirementSchema,
        candidate_normalized_specs: Sequence[Mapping[str, Any]] | Sequence[Any],
    ) -> RequirementMatchResult:
        candidate_by_field: dict[str, list[Any]] = {}
        for item in candidate_normalized_specs:
            field_name = self._candidate_field_name(item)
            if field_name:
                candidate_by_field.setdefault(field_name, []).append(item)

        details: list[ConstraintMatchDetail] = []
        matched_constraints = 0
        missing_constraints = 0
        mismatched_constraints = 0
        exclusion_violations = 0
        soft_score = 0.0

        for constraint in schema.must_have:
            candidates = candidate_by_field.get(constraint.field, [])
            if not candidates:
                missing_constraints += 1
                details.append(self._build_constraint_detail(constraint=constraint, status="missing"))
                continue
            evaluation = self._evaluate_constraint_against_candidates(
                constraint=constraint,
                candidates=candidates,
            )
            if evaluation.status == "matched":
                matched_constraints += 1
                details.append(
                    self._build_constraint_detail(
                        constraint=constraint,
                        status=evaluation.status,
                        actual_value=evaluation.actual_value,
                        actual_normalized_value=evaluation.actual_normalized_value,
                        candidate=evaluation.candidate,
                    )
                )
            elif evaluation.status == "mismatched":
                mismatched_constraints += 1
                details.append(
                    self._build_constraint_detail(
                        constraint=constraint,
                        status=evaluation.status,
                        actual_value=evaluation.actual_value,
                        actual_normalized_value=evaluation.actual_normalized_value,
                        candidate=evaluation.candidate,
                    )
                )
            else:
                missing_constraints += 1
                details.append(
                    self._build_constraint_detail(
                        constraint=constraint,
                        status=evaluation.status,
                        actual_value=evaluation.actual_value,
                        actual_normalized_value=evaluation.actual_normalized_value,
                        candidate=evaluation.candidate,
                    )
                )

        for constraint in schema.exclusions:
            candidates = candidate_by_field.get(constraint.field, [])
            if not candidates:
                continue
            evaluation = self._evaluate_constraint_against_candidates(
                constraint=constraint,
                candidates=candidates,
            )
            if evaluation.status == "matched":
                exclusion_violations += 1
                details.append(
                    self._build_constraint_detail(
                        constraint=constraint,
                        status="violation",
                        actual_value=evaluation.actual_value,
                        actual_normalized_value=evaluation.actual_normalized_value,
                        candidate=evaluation.candidate,
                    )
                )

        for constraint in schema.should_have:
            candidates = candidate_by_field.get(constraint.field, [])
            if not candidates:
                continue
            evaluation = self._evaluate_constraint_against_candidates(
                constraint=constraint,
                candidates=candidates,
            )
            if evaluation.status == "matched":
                soft_score += float(constraint.weight or 1.0)
                details.append(
                    self._build_constraint_detail(
                        constraint=constraint,
                        status="soft_matched",
                        actual_value=evaluation.actual_value,
                        actual_normalized_value=evaluation.actual_normalized_value,
                        candidate=evaluation.candidate,
                    )
                )

        total_constraints = len(schema.must_have) + len(schema.exclusions)
        passed = mismatched_constraints == 0 and exclusion_violations == 0
        has_unknown_constraints = missing_constraints > 0
        evidence_quality = self._compute_evidence_quality(details)
        return RequirementMatchResult(
            passed=passed,
            fully_matched=passed and not has_unknown_constraints,
            has_unknown_constraints=has_unknown_constraints,
            matched_constraints=matched_constraints,
            missing_constraints=missing_constraints,
            mismatched_constraints=mismatched_constraints,
            exclusion_violations=exclusion_violations,
            soft_score=round(soft_score, 4),
            evidence_quality=evidence_quality,
            total_constraints=total_constraints,
            details=tuple(details),
        )

    @staticmethod
    def _build_constraint_detail(
        *,
        constraint: RequirementConstraint,
        status: str,
        actual_value: Any | None = None,
        actual_normalized_value: Any | None = None,
        candidate: Any | None = None,
    ) -> ConstraintMatchDetail:
        return ConstraintMatchDetail(
            field=constraint.field,
            op=constraint.op,
            expected_value=constraint.value,
            actual_value=actual_value,
            actual_normalized_value=actual_normalized_value,
            status=status,
            unit=constraint.unit,
            description=constraint.description,
            source=constraint.source,
            actual_display_label=RequirementMatcher._coerce_text(RequirementMatcher._candidate_entry_value(candidate, "display_label")),
            actual_source_label=RequirementMatcher._coerce_text(RequirementMatcher._candidate_entry_value(candidate, "source_label")),
            actual_unit=RequirementMatcher._coerce_text(RequirementMatcher._candidate_entry_value(candidate, "unit")),
        )

    @classmethod
    def _evaluate_constraint_against_candidates(
        cls,
        *,
        constraint: RequirementConstraint,
        candidates: Sequence[Any],
    ) -> CandidateConstraintEvaluation:
        best_missing: CandidateConstraintEvaluation | None = None
        best_mismatch: CandidateConstraintEvaluation | None = None
        for candidate in candidates:
            actual_value, actual_normalized_value = cls._resolve_candidate_actual_values(candidate)
            if actual_value is None and actual_normalized_value is None:
                if best_missing is None:
                    best_missing = CandidateConstraintEvaluation(
                        status="missing",
                        actual_value=None,
                        actual_normalized_value=None,
                        candidate=candidate,
                    )
                continue
            comparable_value = actual_normalized_value if actual_normalized_value is not None else actual_value
            if cls._constraint_matches(constraint=constraint, actual_value=comparable_value):
                return CandidateConstraintEvaluation(
                    status="matched",
                    actual_value=actual_value,
                    actual_normalized_value=actual_normalized_value,
                    candidate=candidate,
                )
            if best_mismatch is None:
                best_mismatch = CandidateConstraintEvaluation(
                    status="mismatched",
                    actual_value=actual_value,
                    actual_normalized_value=actual_normalized_value,
                    candidate=candidate,
                )
        if best_mismatch is not None:
            return best_mismatch
        return best_missing or CandidateConstraintEvaluation(
            status="missing",
            actual_value=None,
            actual_normalized_value=None,
            candidate=None,
        )

    @classmethod
    def _constraint_matches(cls, *, constraint: RequirementConstraint, actual_value: Any) -> bool:
        op = str(constraint.op or "").strip().lower()
        expected = constraint.value

        if op == "exists":
            return actual_value not in (None, "", (), [], {})
        if actual_value is None:
            return False

        if op in {"gt", "gte", "lt", "lte"}:
            actual_number = cls._parse_numeric_value(actual_value)
            expected_number = cls._parse_numeric_value(expected)
            if actual_number is None or expected_number is None:
                return False
            if op == "gt":
                return actual_number > expected_number
            if op == "gte":
                return actual_number >= expected_number
            if op == "lt":
                return actual_number < expected_number
            return actual_number <= expected_number

        if op == "between":
            bounds = cls._parse_between_bounds(expected)
            actual_number = cls._parse_numeric_value(actual_value)
            if bounds is None or actual_number is None:
                return False
            minimum, maximum = bounds
            return minimum <= actual_number <= maximum

        if op in {"eq", "neq"}:
            actual_number = cls._parse_numeric_value(actual_value)
            expected_number = cls._parse_numeric_value(expected)
            if actual_number is not None and expected_number is not None:
                matched = abs(actual_number - expected_number) <= 1e-9
            else:
                matched = cls._normalize_value_for_match(actual_value) == cls._normalize_value_for_match(expected)
            return matched if op == "eq" else not matched

        if op == "contains":
            return cls._contains_value(haystack=actual_value, needle=expected)
        if op == "not_contains":
            return not cls._contains_value(haystack=actual_value, needle=expected)

        if op in {"in", "not_in"}:
            candidates = cls._coerce_sequence(expected)
            actual_normalized = cls._normalize_value_for_match(actual_value)
            matched = actual_normalized in {cls._normalize_value_for_match(item) for item in candidates}
            return matched if op == "in" else not matched

        if op == "regex":
            pattern = str(expected or "").strip()
            if not pattern:
                return False
            actual_text = str(actual_value or "")
            if re.search(pattern, actual_text, re.IGNORECASE):
                return True
            normalized_actual_text = cls._normalize_value_for_match(actual_value)
            if normalized_actual_text and normalized_actual_text != actual_text:
                return re.search(pattern, normalized_actual_text, re.IGNORECASE) is not None
            return False

        if op == "starts_with":
            return cls._normalize_value_for_match(actual_value).startswith(cls._normalize_value_for_match(expected))
        if op == "ends_with":
            return cls._normalize_value_for_match(actual_value).endswith(cls._normalize_value_for_match(expected))

        return cls._normalize_value_for_match(actual_value) == cls._normalize_value_for_match(expected)

    @staticmethod
    def _contains_value(*, haystack: Any, needle: Any) -> bool:
        haystack_text = RequirementMatcher._normalize_value_for_match(haystack)
        needle_text = RequirementMatcher._normalize_value_for_match(needle)
        if not haystack_text or not needle_text:
            return False
        if needle_text in haystack_text:
            return True
        needle_tokens = set(needle_text.split())
        haystack_tokens = set(haystack_text.split())
        return bool(needle_tokens) and needle_tokens.issubset(haystack_tokens)

    @staticmethod
    def _coerce_sequence(value: Any) -> tuple[Any, ...]:
        if isinstance(value, (list, tuple, set)):
            return tuple(value)
        return (value,)

    @classmethod
    def _compute_evidence_quality(cls, details: Sequence[ConstraintMatchDetail]) -> float:
        relevant_details = tuple(
            detail for detail in details if detail.status in {"matched", "soft_matched", "mismatched", "violation"}
        )
        if not relevant_details:
            return 0.0

        total_score = 0.0
        for detail in relevant_details:
            detail_score = 0.0
            if cls._has_meaningful_value(detail.actual_normalized_value):
                detail_score += 0.45
            if cls._coerce_text(detail.actual_display_label):
                detail_score += 0.25
            if cls._coerce_text(detail.actual_source_label):
                detail_score += 0.20
            if cls._coerce_text(detail.actual_unit) or cls._coerce_text(detail.unit):
                detail_score += 0.10
            total_score += detail_score
        return round(total_score / len(relevant_details), 4)

    @staticmethod
    def _parse_between_bounds(value: Any) -> tuple[float, float] | None:
        if isinstance(value, (list, tuple)) and len(value) == 2:
            first = RequirementMatcher._parse_numeric_value(value[0])
            second = RequirementMatcher._parse_numeric_value(value[1])
            if first is None or second is None:
                return None
            return min(first, second), max(first, second)
        if isinstance(value, str):
            parts = re.split(r"\s*(?:,|to|-)\s*", value.strip())
            if len(parts) == 2:
                return RequirementMatcher._parse_between_bounds(parts)
        return None

    @staticmethod
    def _parse_numeric_value(value: Any) -> float | None:
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        if isinstance(value, (int, float)):
            return float(value)
        match = re.search(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", str(value or "").replace(",", "."))
        if not match:
            return None
        try:
            return float(match.group(0))
        except ValueError:
            return None

    @staticmethod
    def _normalize_value_for_match(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if value is None:
            return ""
        return normalize_for_spec_match(str(value))

    @staticmethod
    def _candidate_field_name(item: Any) -> str:
        value = RequirementMatcher._candidate_entry_value(item, "field_name")
        return RequirementMatcher._coerce_text(value) or ""

    @staticmethod
    def _resolve_candidate_actual_values(item: Any) -> tuple[Any | None, Any | None]:
        normalized_value = RequirementMatcher._candidate_entry_value(item, "normalized_value")
        raw_value = RequirementMatcher._candidate_entry_value(item, "value")
        normalized_present = RequirementMatcher._has_meaningful_value(normalized_value)
        raw_present = RequirementMatcher._has_meaningful_value(raw_value)
        return (
            raw_value if raw_present else (normalized_value if normalized_present else None),
            normalized_value if normalized_present else None,
        )

    @staticmethod
    def _has_meaningful_value(value: Any) -> bool:
        if value is None:
            return False
        if isinstance(value, str):
            return bool(value.strip())
        return True

    @staticmethod
    def _coerce_text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _candidate_entry_value(item: Any, key: str) -> Any:
        if item is None:
            return None
        if isinstance(item, Mapping):
            value = item.get(key)
        else:
            value = getattr(item, key, None)
        if isinstance(value, str):
            return value.strip()
        return value
