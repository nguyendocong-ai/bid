from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
from collections.abc import Mapping, Sequence
from typing import Any

_ALLOWED_OPERATORS = {
    "between",
    "contains",
    "ends_with",
    "eq",
    "exists",
    "gt",
    "gte",
    "in",
    "lt",
    "lte",
    "neq",
    "not_contains",
    "not_in",
    "regex",
    "starts_with",
}

_OPERATOR_ALIASES = {
    "=": "eq",
    "==": "eq",
    "eq": "eq",
    "equals": "eq",
    "equal": "eq",
    "is": "eq",
    "!=": "neq",
    "<>": "neq",
    "neq": "neq",
    "not_equal": "neq",
    "not_equals": "neq",
    ">": "gt",
    "gt": "gt",
    "greater_than": "gt",
    ">=": "gte",
    "=>": "gte",
    "gte": "gte",
    "greater_than_or_equal": "gte",
    "greater_than_or_equal_to": "gte",
    "at_least": "gte",
    "<": "lt",
    "lt": "lt",
    "less_than": "lt",
    "<=": "lte",
    "=<": "lte",
    "lte": "lte",
    "less_than_or_equal": "lte",
    "less_than_or_equal_to": "lte",
    "at_most": "lte",
    "in": "in",
    "not in": "not_in",
    "not_in": "not_in",
    "contains": "contains",
    "not_contains": "not_contains",
    "does_not_contain": "not_contains",
    "exists": "exists",
    "present": "exists",
    "between": "between",
    "range": "between",
    "regex": "regex",
    "matches": "regex",
    "starts_with": "starts_with",
    "startswith": "starts_with",
    "ends_with": "ends_with",
    "endswith": "ends_with",
}

_EVIDENCE_STATUS_ALIASES = {
    "verified": "verified",
    "inferred": "inferred",
    "unverified": "unverified",
    "unknown": "unverified",
    "guess": "inferred",
}

_FILE_TYPE_ALIASES = {
    "application/pdf": "pdf",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.ms-excel": "xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/plain": "txt",
    "text/html": "html",
}


def _to_plain_data(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_to_plain_data(item) for item in value]
    if isinstance(value, list):
        return [_to_plain_data(item) for item in value]
    if isinstance(value, dict):
        return {key: _to_plain_data(item) for key, item in value.items()}
    return value


def _strip_text(value: Any | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_key(value: Any, *, field_name: str) -> str:
    text = _strip_text(value)
    if not text:
        raise ValueError(f"{field_name} is required")
    normalized = re.sub(r"[^0-9a-zA-Z]+", "_", text.lower())
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    if not normalized:
        raise ValueError(f"{field_name} is required")
    return normalized


def _normalize_file_type(value: Any) -> str:
    text = _strip_text(value)
    if not text:
        raise ValueError("type is required")
    lowered = text.lower().lstrip(".")
    lowered = _FILE_TYPE_ALIASES.get(lowered, lowered)
    if "/" in lowered:
        lowered = lowered.rsplit("/", 1)[-1]
        lowered = _FILE_TYPE_ALIASES.get(lowered, lowered)
    if "." in lowered:
        suffix = Path(lowered).suffix.lstrip(".")
        if suffix:
            lowered = suffix
    if not lowered:
        raise ValueError("type is required")
    return lowered


def _coerce_int(value: Any, *, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if re.fullmatch(r"[+-]?\d+", cleaned):
            return int(cleaned)
    raise ValueError(f"{field_name} must be an integer")


def _coerce_number(value: Any, *, field_name: str) -> int | float:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be numeric")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if re.fullmatch(r"[+-]?\d+", cleaned):
            return int(cleaned)
        if re.fullmatch(r"[+-]?(?:\d+\.\d*|\d*\.\d+)", cleaned):
            numeric = float(cleaned)
            return int(numeric) if numeric.is_integer() else numeric
    raise ValueError(f"{field_name} must be numeric")


def _coerce_float(value: Any, *, field_name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a number between 0 and 1")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if re.fullmatch(r"[+-]?(?:\d+\.\d*|\d*\.\d+|\d+)", cleaned):
            return float(cleaned)
    raise ValueError(f"{field_name} must be a number between 0 and 1")


def _normalize_operator(value: Any) -> str:
    text = _strip_text(value)
    if not text:
        raise ValueError("op is required")
    lowered = text.lower().replace("-", "_")
    lowered = re.sub(r"\s+", "_", lowered)
    normalized = _OPERATOR_ALIASES.get(lowered, _OPERATOR_ALIASES.get(text.lower(), lowered))
    if normalized not in _ALLOWED_OPERATORS:
        raise ValueError(f"Unsupported operator: {value!r}")
    return normalized


def _coerce_mapping(value: Any, *, field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{field_name} must be a mapping")
    return value


def _constraint_from_item(value: Any) -> "RequirementConstraint":
    if isinstance(value, RequirementConstraint):
        return value
    if isinstance(value, Mapping):
        return RequirementConstraint.from_dict(value)
    raise TypeError("constraint entries must be RequirementConstraint or mapping objects")


def _coerce_constraint_sequence(value: Any, *, field_name: str) -> tuple["RequirementConstraint", ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)):
        raise TypeError(f"{field_name} must be a sequence of constraints")
    if not isinstance(value, Sequence):
        raise TypeError(f"{field_name} must be a sequence of constraints")
    items = []
    for item in value:
        if item is None:
            continue
        items.append(_constraint_from_item(item))
    return tuple(items)


def _coerce_string_sequence(value: Any, *, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        text = _strip_text(value)
        return (text,) if text else ()
    if isinstance(value, (bytes,)):
        raise TypeError(f"{field_name} must be a sequence of strings")
    if not isinstance(value, Sequence):
        raise TypeError(f"{field_name} must be a sequence of strings")
    items = []
    for item in value:
        text = _strip_text(item)
        if text:
            items.append(text)
    return tuple(items)


@dataclass(frozen=True)
class RequirementSourceFile:
    name: str
    type: str
    path: str | None = None
    size_bytes: int | None = None
    page_count: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _strip_text(self.name) or "")
        object.__setattr__(self, "type", _normalize_file_type(self.type))
        object.__setattr__(self, "path", _strip_text(self.path))
        if self.size_bytes is not None:
            object.__setattr__(self, "size_bytes", _coerce_int(self.size_bytes, field_name="size_bytes"))
        if self.page_count is not None:
            object.__setattr__(self, "page_count", _coerce_int(self.page_count, field_name="page_count"))
        metadata = self.metadata or {}
        if not isinstance(metadata, Mapping):
            raise TypeError("metadata must be a mapping")
        object.__setattr__(self, "metadata", dict(metadata))
        if not self.name:
            raise ValueError("name is required")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | "RequirementSourceFile") -> "RequirementSourceFile":
        if isinstance(data, cls):
            return data
        mapping = _coerce_mapping(data, field_name="source_file")
        payload = dict(mapping)
        metadata = dict(payload.pop("metadata", {}) or {})
        known_keys = {"name", "type", "path", "size_bytes", "page_count"}
        extras = {key: payload.pop(key) for key in list(payload.keys()) if key not in known_keys}
        if extras:
            metadata.update(extras)
        return cls(
            name=payload.get("name"),
            type=payload.get("type"),
            path=payload.get("path"),
            size_bytes=payload.get("size_bytes"),
            page_count=payload.get("page_count"),
            metadata=metadata,
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain_data(asdict(self))


@dataclass(frozen=True)
class RequirementBudget:
    max_value: int | float
    currency: str = "VND"
    min_value: int | float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_value", _coerce_number(self.max_value, field_name="max_value"))
        if self.min_value is not None:
            object.__setattr__(self, "min_value", _coerce_number(self.min_value, field_name="min_value"))
        object.__setattr__(self, "currency", (_strip_text(self.currency) or "VND").upper())
        if self.min_value is not None and self.min_value > self.max_value:
            raise ValueError("min_value cannot be greater than max_value")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | "RequirementBudget") -> "RequirementBudget":
        if isinstance(data, cls):
            return data
        mapping = _coerce_mapping(data, field_name="budget")
        payload = dict(mapping)
        max_value = payload.get("max_value", payload.get("value"))
        if max_value is None:
            raise ValueError("budget.max_value is required")
        return cls(
            max_value=max_value,
            min_value=payload.get("min_value"),
            currency=payload.get("currency", "VND"),
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain_data(asdict(self))


@dataclass(frozen=True)
class RequirementConstraint:
    field: str
    op: str
    value: Any
    unit: str | None = None
    weight: float | None = None
    source: str | None = None
    confidence: float | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "field", _normalize_key(self.field, field_name="field"))
        object.__setattr__(self, "op", _normalize_operator(self.op))
        object.__setattr__(self, "unit", _strip_text(self.unit))
        object.__setattr__(self, "source", _strip_text(self.source))
        object.__setattr__(self, "description", _strip_text(self.description))
        if self.weight is not None:
            weight = _coerce_float(self.weight, field_name="weight")
            if not 0.0 <= weight <= 1.0:
                raise ValueError("weight must be between 0 and 1")
            object.__setattr__(self, "weight", weight)
        if self.confidence is not None:
            confidence = _coerce_float(self.confidence, field_name="confidence")
            if not 0.0 <= confidence <= 1.0:
                raise ValueError("confidence must be between 0 and 1")
            object.__setattr__(self, "confidence", confidence)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | "RequirementConstraint") -> "RequirementConstraint":
        if isinstance(data, cls):
            return data
        mapping = _coerce_mapping(data, field_name="constraint")
        payload = dict(mapping)
        field_name = payload.get("field", payload.get("field_name", payload.get("normalized_field")))
        op = payload.get("op", payload.get("operator"))
        value = payload.get("value", payload.get("normalized_value"))
        return cls(
            field=field_name,
            op=op,
            value=value,
            unit=payload.get("unit"),
            weight=payload.get("weight"),
            source=payload.get("source"),
            confidence=payload.get("confidence", payload.get("score")),
            description=payload.get("description"),
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain_data(asdict(self))

    @property
    def is_soft(self) -> bool:
        return self.weight is not None

    @property
    def is_hard(self) -> bool:
        return self.weight is None


@dataclass(frozen=True)
class RequirementEvidence:
    field: str
    value: Any
    source: str | None = None
    status: str = "verified"
    excerpt: str | None = None
    confidence: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "field", _normalize_key(self.field, field_name="field"))
        object.__setattr__(self, "source", _strip_text(self.source))
        object.__setattr__(self, "excerpt", _strip_text(self.excerpt))
        status = _normalize_key(self.status, field_name="status")
        normalized_status = _EVIDENCE_STATUS_ALIASES.get(status, status)
        if normalized_status not in {"verified", "inferred", "unverified"}:
            raise ValueError(f"Unsupported evidence status: {self.status!r}")
        object.__setattr__(self, "status", normalized_status)
        if self.confidence is not None:
            confidence = _coerce_float(self.confidence, field_name="confidence")
            if not 0.0 <= confidence <= 1.0:
                raise ValueError("confidence must be between 0 and 1")
            object.__setattr__(self, "confidence", confidence)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | "RequirementEvidence") -> "RequirementEvidence":
        if isinstance(data, cls):
            return data
        mapping = _coerce_mapping(data, field_name="evidence")
        payload = dict(mapping)
        field_name = payload.get("field", payload.get("field_name", payload.get("normalized_field")))
        return cls(
            field=field_name,
            value=payload.get("value"),
            source=payload.get("source"),
            status=payload.get("status", payload.get("state", "verified")),
            excerpt=payload.get("excerpt"),
            confidence=payload.get("confidence"),
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain_data(asdict(self))


@dataclass(frozen=True)
class RequirementSchema:
    request_id: str
    source_file: RequirementSourceFile | Mapping[str, Any] | None = None
    device_type: str | None = None
    context: str | None = None
    quantity: int | None = None
    budget: RequirementBudget | Mapping[str, Any] | None = None
    must_have: Sequence[RequirementConstraint | Mapping[str, Any]] = ()
    should_have: Sequence[RequirementConstraint | Mapping[str, Any]] = ()
    exclusions: Sequence[RequirementConstraint | Mapping[str, Any]] = ()
    missing_info: Sequence[str] = ()
    confidence: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        request_id = _strip_text(self.request_id)
        if not request_id:
            raise ValueError("request_id is required")
        object.__setattr__(self, "request_id", request_id)

        device_type = _strip_text(self.device_type)
        object.__setattr__(self, "device_type", device_type)

        context = _strip_text(self.context)
        object.__setattr__(self, "context", context)

        if self.quantity is not None:
            quantity = _coerce_int(self.quantity, field_name="quantity")
            if quantity <= 0:
                raise ValueError("quantity must be greater than 0")
            object.__setattr__(self, "quantity", quantity)

        object.__setattr__(self, "confidence", _coerce_float(self.confidence, field_name="confidence"))
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")

        if self.source_file is not None:
            object.__setattr__(self, "source_file", RequirementSourceFile.from_dict(self.source_file))
        if self.budget is not None:
            object.__setattr__(self, "budget", RequirementBudget.from_dict(self.budget))

        object.__setattr__(self, "must_have", _coerce_constraint_sequence(self.must_have, field_name="must_have"))
        object.__setattr__(self, "should_have", _coerce_constraint_sequence(self.should_have, field_name="should_have"))
        object.__setattr__(self, "exclusions", _coerce_constraint_sequence(self.exclusions, field_name="exclusions"))
        object.__setattr__(self, "missing_info", _coerce_string_sequence(self.missing_info, field_name="missing_info"))

        metadata = self.metadata or {}
        if not isinstance(metadata, Mapping):
            raise TypeError("metadata must be a mapping")
        object.__setattr__(self, "metadata", dict(metadata))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | "RequirementSchema") -> "RequirementSchema":
        if isinstance(data, cls):
            return data
        mapping = _coerce_mapping(data, field_name="schema")
        payload = dict(mapping)
        metadata = dict(payload.pop("metadata", {}) or {})
        known_keys = {
            "request_id",
            "source_file",
            "device_type",
            "context",
            "quantity",
            "budget",
            "must_have",
            "should_have",
            "exclusions",
            "missing_info",
            "confidence",
        }
        extras = {key: payload.pop(key) for key in list(payload.keys()) if key not in known_keys}
        if extras:
            metadata.update(extras)
        return cls(
            request_id=payload.get("request_id"),
            source_file=payload.get("source_file"),
            device_type=payload.get("device_type"),
            context=payload.get("context"),
            quantity=payload.get("quantity"),
            budget=payload.get("budget"),
            must_have=payload.get("must_have"),
            should_have=payload.get("should_have"),
            exclusions=payload.get("exclusions"),
            missing_info=payload.get("missing_info"),
            confidence=payload.get("confidence", 0.0),
            metadata=metadata,
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain_data(asdict(self))

    def iter_constraints(self) -> tuple[RequirementConstraint, ...]:
        return tuple((*self.must_have, *self.should_have, *self.exclusions))

    @property
    def hard_constraints(self) -> tuple[RequirementConstraint, ...]:
        return tuple((*self.must_have, *self.exclusions))

    @property
    def soft_constraints(self) -> tuple[RequirementConstraint, ...]:
        return tuple(self.should_have)
