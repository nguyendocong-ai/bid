from __future__ import annotations

from typing import Any, Callable


def score_within_type_compatibility(
    *,
    technical_spec_text: str,
    product_type: str | None,
    match: Any,
    datasheet_content: str,
    normalize_text_fn: Callable[[str | None], str],
    score_handlers: dict[str, Callable[..., int]],
) -> int:
    normalized_type = normalize_text_fn(product_type)
    if not normalized_type:
        return 0
    title_text = normalize_text_fn(
        " ".join(
            value
            for value in (
                getattr(match, "product_name", "") or "",
                getattr(match, "datasheet_url", "") or "",
            )
            if value
        )
    )
    candidate_text = normalize_text_fn(
        " ".join(
            value
            for value in (
                getattr(match, "product_name", "") or "",
                getattr(match, "datasheet_url", "") or "",
                datasheet_content or "",
            )
            if value
        )
    )
    block_context = normalize_text_fn(technical_spec_text)
    if not candidate_text:
        return 0

    handler = score_handlers.get(normalized_type)
    if handler is None:
        return 0
    return handler(
        block_context=block_context,
        title_text=title_text,
        candidate_text=candidate_text,
    )


def score_camera_subtype_compatibility(
    *,
    technical_spec_text: str,
    product_type: str | None,
    match: Any,
    datasheet_content: str,
    normalize_text_fn: Callable[[str | None], str],
    extract_camera_subtypes_fn: Callable[[str], set[str]],
) -> int:
    if normalize_text_fn(product_type) != "camera":
        return 0
    requested_subtypes = extract_camera_subtypes_fn(technical_spec_text)
    if not requested_subtypes:
        return 0
    candidate_text = normalize_text_fn(
        " ".join(
            value
            for value in (
                getattr(match, "product_name", "") or "",
                getattr(match, "datasheet_url", "") or "",
                datasheet_content or "",
            )
            if value
        )
    )
    candidate_subtypes = extract_camera_subtypes_fn(candidate_text)
    if not candidate_subtypes:
        return 0
    if requested_subtypes.intersection(candidate_subtypes):
        return 1
    return -1
