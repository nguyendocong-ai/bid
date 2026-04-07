from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

from src.db.repository import RequirementSearchParserLabelInsertData


def apply_requirement_parser_labels(
    *,
    input_path: str,
    request_id: str | None = None,
    block_index: int | None = None,
    settings: Any | None = None,
    session_factory: Any | None = None,
) -> dict[str, Any]:
    label_items = _load_requirement_parser_label_items(
        input_path=input_path,
        request_id=request_id,
        block_index=block_index,
    )
    result = _persist_requirement_parser_label_items(
        label_items=label_items,
        settings=settings,
        session_factory=session_factory,
    )
    result["input_path"] = str(Path(input_path))
    return result


def apply_requirement_parser_label_payload(
    *,
    payload: object,
    request_id: str | None = None,
    block_index: int | None = None,
    settings: Any | None = None,
    session_factory: Any | None = None,
) -> dict[str, Any]:
    label_items = _build_requirement_parser_label_items(
        payload=payload,
        request_id=request_id,
        block_index=block_index,
    )
    result = _persist_requirement_parser_label_items(
        label_items=label_items,
        settings=settings,
        session_factory=session_factory,
    )
    result["input_path"] = None
    return result


def _persist_requirement_parser_label_items(
    *,
    label_items: list[RequirementSearchParserLabelInsertData],
    settings: Any | None = None,
    session_factory: Any | None = None,
) -> dict[str, Any]:
    from src.config import Settings
    from src.db.repository import TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db

    normalized_settings = settings or Settings.from_env()
    normalized_session_factory = session_factory
    if normalized_session_factory is None:
        engine = build_engine(normalized_settings.database_url)
        init_db(engine)
        normalized_session_factory = build_session_factory(engine)

    grouped_items: dict[tuple[str, int], list[RequirementSearchParserLabelInsertData]] = defaultdict(list)
    for item in label_items:
        grouped_items[(item.request_id, int(item.block_index))].append(item)

    request_summary: dict[str, dict[str, Any]] = {}
    applied_label_count = 0

    with normalized_session_factory() as session:
        repository = TbmtHardwareRepository(session)
        with session.begin():
            for (normalized_request_id, normalized_block_index), items in sorted(grouped_items.items()):
                applied_count = repository.replace_requirement_search_parser_labels(
                    request_id=normalized_request_id,
                    block_index=normalized_block_index,
                    items=items,
                    commit=False,
                )
                applied_label_count += applied_count
                request_bucket = request_summary.setdefault(
                    normalized_request_id,
                    {
                        "request_id": normalized_request_id,
                        "block_count": 0,
                        "applied_label_count": 0,
                    },
                )
                request_bucket["block_count"] = int(request_bucket["block_count"]) + 1
                request_bucket["applied_label_count"] = int(request_bucket["applied_label_count"]) + applied_count

            for normalized_request_id, bucket in request_summary.items():
                metrics = repository.get_requirement_parser_metrics(normalized_request_id) or {}
                bucket["precision"] = metrics.get("precision")
                bucket["predicted_constraint_count"] = metrics.get("predicted_constraint_count", 0)
                bucket["labeled_constraint_count"] = metrics.get("labeled_constraint_count", 0)
                bucket["unlabeled_constraint_count"] = metrics.get("unlabeled_constraint_count", 0)
                bucket["correct_constraint_count"] = metrics.get("correct_constraint_count", 0)

    return {
        "request_count": len(request_summary),
        "block_count": len(grouped_items),
        "applied_label_count": applied_label_count,
        "requests": sorted(request_summary.values(), key=lambda item: str(item.get("request_id") or "")),
    }


def build_requirement_parser_metrics_report(
    *,
    request_id: str | None = None,
    top_fields: int = 10,
    settings: Any | None = None,
    session_factory: Any | None = None,
) -> dict[str, Any]:
    from src.config import Settings
    from src.db.repository import TbmtHardwareRepository
    from src.db.session import build_engine, build_session_factory, init_db

    normalized_settings = settings or Settings.from_env()
    normalized_session_factory = session_factory
    if normalized_session_factory is None:
        engine = build_engine(normalized_settings.database_url)
        init_db(engine)
        normalized_session_factory = build_session_factory(engine)

    with normalized_session_factory() as session:
        repository = TbmtHardwareRepository(session)
        metrics = repository.get_requirement_parser_metrics(request_id) or {
            "request_id": request_id,
            "request_count": 0,
            "predicted_constraint_count": 0,
            "labeled_constraint_count": 0,
            "unlabeled_constraint_count": 0,
            "correct_constraint_count": 0,
            "precision": None,
            "by_field": [],
            "by_classification": [],
            "blocks": [],
        }

    max_fields = max(1, int(top_fields or 10))
    labeled_fields = [
        item
        for item in list(metrics.get("by_field") or [])
        if int(item.get("labeled_constraint_count") or 0) > 0
    ]
    focus_fields = sorted(
        labeled_fields,
        key=lambda item: (
            float(item.get("precision")) if item.get("precision") is not None else 1.1,
            -int(item.get("labeled_constraint_count") or 0),
            -int(item.get("predicted_constraint_count") or 0),
            str(item.get("field_name") or ""),
        ),
    )[:max_fields]

    return {
        "request_id": metrics.get("request_id"),
        "request_count": metrics.get("request_count", 0),
        "predicted_constraint_count": metrics.get("predicted_constraint_count", 0),
        "labeled_constraint_count": metrics.get("labeled_constraint_count", 0),
        "unlabeled_constraint_count": metrics.get("unlabeled_constraint_count", 0),
        "correct_constraint_count": metrics.get("correct_constraint_count", 0),
        "precision": metrics.get("precision"),
        "top_fields": max_fields,
        "focus_fields": focus_fields,
        "by_classification": list(metrics.get("by_classification") or []),
        "blocks": list(metrics.get("blocks") or []),
    }


def _load_requirement_parser_label_items(
    *,
    input_path: str,
    request_id: str | None = None,
    block_index: int | None = None,
) -> list[RequirementSearchParserLabelInsertData]:
    path = Path(str(input_path or "").strip())
    if not path.is_file():
        raise FileNotFoundError(f"Parser label file not found: {path}")

    try:
        raw_payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid parser label JSON: {exc}") from exc

    return _build_requirement_parser_label_items(
        payload=raw_payload,
        request_id=request_id,
        block_index=block_index,
    )


def _build_requirement_parser_label_items(
    *,
    payload: object,
    request_id: str | None = None,
    block_index: int | None = None,
) -> list[RequirementSearchParserLabelInsertData]:
    items_payload, payload_request_id, payload_block_index = _unwrap_parser_label_payload(payload)
    default_request_id = str(request_id or payload_request_id or "").strip()
    default_block_index = _coerce_optional_positive_int(block_index, field_name="block_index")
    if default_block_index is None:
        default_block_index = _coerce_optional_positive_int(payload_block_index, field_name="block_index")

    items: list[RequirementSearchParserLabelInsertData] = []
    for offset, item in enumerate(items_payload, start=1):
        if not isinstance(item, Mapping):
            raise ValueError(f"Parser label entry #{offset} must be an object")

        entry_request_id = str(item.get("request_id") or default_request_id or "").strip()
        if not entry_request_id:
            raise ValueError(f"Parser label entry #{offset} is missing request_id")

        entry_block_index = _coerce_optional_positive_int(item.get("block_index"), field_name="block_index")
        if entry_block_index is None:
            entry_block_index = default_block_index
        if entry_block_index is None:
            raise ValueError(f"Parser label entry #{offset} is missing block_index")

        constraint_index = _coerce_required_positive_int(
            item.get("constraint_index", item.get("index")),
            field_name=f"constraint_index for entry #{offset}",
        )
        expected_classification = str(
            item.get("expected_classification", item.get("expected", item.get("classification"))) or ""
        ).strip()
        if not expected_classification:
            raise ValueError(f"Parser label entry #{offset} is missing expected_classification")

        raw_constraint_payload = item.get("constraint_payload", item.get("payload"))
        constraint_payload_json: str | None = None
        if raw_constraint_payload is not None:
            if not isinstance(raw_constraint_payload, Mapping):
                raise ValueError(f"Parser label entry #{offset} has invalid constraint_payload")
            constraint_payload_json = json.dumps(
                dict(raw_constraint_payload),
                ensure_ascii=True,
                separators=(",", ":"),
            )

        items.append(
            RequirementSearchParserLabelInsertData(
                request_id=entry_request_id,
                block_index=entry_block_index,
                constraint_index=constraint_index,
                field_name=str(item.get("field_name", item.get("field")) or "").strip() or None,
                predicted_classification=str(item.get("predicted_classification", item.get("predicted")) or "").strip()
                or None,
                expected_classification=expected_classification,
                note=str(item.get("note") or "").strip() or None,
                constraint_payload_json=constraint_payload_json,
            )
        )

    if not items:
        raise ValueError("Parser label file does not contain any label items")
    return items


def _unwrap_parser_label_payload(
    payload: object,
) -> tuple[list[Mapping[str, Any]], str | None, int | None]:
    if isinstance(payload, Sequence) and not isinstance(payload, (str, bytes, bytearray)):
        return [item for item in payload if isinstance(item, Mapping)], None, None
    if not isinstance(payload, Mapping):
        raise ValueError("Parser label JSON must be an array or an object with a 'labels' field")

    items = payload.get("labels", payload.get("items"))
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes, bytearray)):
        raise ValueError("Parser label JSON object must contain a 'labels' array")

    return (
        [item for item in items if isinstance(item, Mapping)],
        str(payload.get("request_id") or "").strip() or None,
        _coerce_optional_positive_int(payload.get("block_index"), field_name="block_index"),
    )


def _coerce_optional_positive_int(value: Any, *, field_name: str) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    return _coerce_required_positive_int(value, field_name=field_name)


def _coerce_required_positive_int(value: Any, *, field_name: str) -> int:
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a positive integer") from exc
    if normalized <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return normalized
