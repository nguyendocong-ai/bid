from __future__ import annotations

from typing import Any, Callable, Sequence


def filter_incompatible_matches(
    *,
    matches: Sequence[Any],
    block_label: str,
    block_text: str,
    product_type: str | None,
    is_vector_match_compatible_fn: Callable[..., bool],
) -> list[Any]:
    if not matches:
        return []
    return [
        item
        for item in matches
        if is_vector_match_compatible_fn(
            match=item,
            block_label=block_label,
            block_text=block_text,
            product_type=product_type,
        )
    ]
