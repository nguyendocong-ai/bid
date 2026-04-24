from __future__ import annotations

from src.services.datasheet_relevance import normalize_for_spec_match
from src.services.retrieval_domain_context import (
    CABLE_FIBER_TERMS,
    cable_block_prefers_connector,
    cable_block_prefers_electrical_cable,
    cable_block_prefers_networking_cable,
    extract_cable_fiber_alias_groups,
    extract_fiber_core_count,
    extract_max_display_inches,
    infer_target_type_from_block_context,
)
from src.services.vector_query_builder import build_vector_query_aliases


def _build_aliases(*, product_type: str | None, block_label: str | None, block_text: str | None) -> list[str]:
    return build_vector_query_aliases(
        product_type=product_type,
        block_label=block_label,
        block_text=block_text,
        normalize_text_fn=normalize_for_spec_match,
        extract_max_display_inches_fn=lambda text: extract_max_display_inches(
            text,
            normalize_text_fn=normalize_for_spec_match,
        ),
        cable_block_prefers_connector_fn=cable_block_prefers_connector,
        cable_block_prefers_electrical_cable_fn=cable_block_prefers_electrical_cable,
        cable_block_prefers_networking_cable_fn=cable_block_prefers_networking_cable,
        extract_cable_fiber_alias_groups_fn=lambda text: extract_cable_fiber_alias_groups(
            text,
            normalize_text_fn=normalize_for_spec_match,
        ),
        extract_fiber_core_count_fn=lambda text: extract_fiber_core_count(
            text,
            normalize_text_fn=normalize_for_spec_match,
        ),
        infer_target_type_from_block_context_fn=infer_target_type_from_block_context,
        cable_fiber_terms=CABLE_FIBER_TERMS,
    )


def test_build_vector_query_aliases_skips_computer_accessory_inference_for_computer_blocks() -> None:
    aliases = _build_aliases(
        product_type="Computer",
        block_label="Bộ máy tính theo dõi hệ thống",
        block_text="Ports: 1 x displayport to HDMI adapter",
    )

    assert "Computer accessory" not in aliases
    assert "desktop pc workstation" in aliases


def test_build_vector_query_aliases_keeps_computer_accessory_inference_for_generic_blocks() -> None:
    aliases = _build_aliases(
        product_type=None,
        block_label="Bộ chuyển đổi cổng",
        block_text="USB-C adapter hub với HDMI và Ethernet",
    )

    assert "Computer accessory" in aliases
