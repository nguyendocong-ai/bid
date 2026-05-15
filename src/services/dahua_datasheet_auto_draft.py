from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from src.config import Settings
from src.services.datasheet_name_mutation import mutate_product_name_text


@dataclass(frozen=True)
class DahuaAutoDraftChange:
    field_name: str
    display_label: str
    old_value: str
    new_value: str
    confidence: float
    note: str


@dataclass(frozen=True)
class DahuaAutoDraftResult:
    proposed_changes: list[DahuaAutoDraftChange]
    delete_fields: list[str]
    effective_draft: dict[str, Any]
    patch_candidates: list[dict[str, Any]]
    warnings: list[str]
    confidence: float


class DahuaDatasheetAutoDraftService:
    """Service to automatically suggest draft edits for Dahua datasheets."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def generate_draft(
        self,
        *,
        generated_specs: dict[str, Any],
    ) -> DahuaAutoDraftResult:
        proposed_changes: list[DahuaAutoDraftChange] = []
        warnings: list[str] = []
        
        # Thresholds
        auto_apply_threshold = self.settings.datasheet_auto_draft_min_confidence
        warning_threshold = 0.75

        for field_name, spec in generated_specs.items():
            value = spec.get("value")
            if not value:
                continue

            # Rule 1: Product name mutation. The model code is changed, not
            # the datasheet filename suffix.
            if field_name == "product_name":
                normalized = mutate_product_name_text(str(value), revision=1)
                if normalized != value:
                    proposed_changes.append(
                        DahuaAutoDraftChange(
                            field_name=field_name,
                            display_label=spec.get("display_label", "Product Name"),
                            old_value=value,
                            new_value=normalized,
                            confidence=1.0,
                            note="Mutated product model name",
                        )
                    )

            # Rule 2: Resolution normalization (2688 × 1520 -> 2688 x 1520)
            elif field_name == "resolution":
                normalized = self._normalize_resolution(value)
                if normalized != value:
                    change = DahuaAutoDraftChange(
                        field_name=field_name,
                        display_label=spec.get("display_label", "Resolution"),
                        old_value=value,
                        new_value=normalized,
                        confidence=1.0,
                        note="Normalized resolution format",
                    )
                    proposed_changes.append(change)

            # Rule 3: Units normalization (MP, fps, mm, m, lux, dB)
            elif field_name in {"frame_rate_fps", "focal_length_mm", "ir_range_m"}:
                normalized = self._normalize_units(field_name, value)
                if normalized != value:
                    proposed_changes.append(
                        DahuaAutoDraftChange(
                            field_name=field_name,
                            display_label=spec.get("display_label", field_name),
                            old_value=value,
                            new_value=normalized,
                            confidence=0.95,
                            note="Normalized units",
                        )
                    )

            # Rule 4: Boolean normalization (Yes/No, Support, etc.)
            # These are semantic enrichments – the PDF usually shows a
            # numeric value (e.g. "120 dB") rather than the boolean keyword.
            # Record the draft change for the editor UI but do NOT emit a
            # PDF patch candidate (searching for "Yes" in the PDF will fail).
            elif field_name in {"wdr_support", "poe_support", "audio_function"}:
                normalized = self._normalize_boolean(value)
                if normalized != value:
                    proposed_changes.append(
                        DahuaAutoDraftChange(
                            field_name=field_name,
                            display_label=spec.get("display_label", field_name),
                            old_value=value,
                            new_value=normalized,
                            confidence=0.9,
                            note="Normalized boolean status (no PDF patch – semantic enrichment)",
                        )
                    )

        # Calculate overall confidence (simple average of change confidences or 1.0 if no changes)
        overall_confidence = (
            sum(c.confidence for c in proposed_changes) / len(proposed_changes)
            if proposed_changes
            else 1.0
        )

        # Boolean / semantic fields – the value is a derived interpretation
        # (e.g. "Yes") that does not appear verbatim in the source PDF.
        # PDF patching needs a text anchor that exists in the PDF, so skip
        # these fields when building patch candidates.
        _SEMANTIC_FIELDS = {"wdr_support", "poe_support", "audio_function"}

        valid_changes = [c for c in proposed_changes if c.confidence >= auto_apply_threshold]

        # Build effective draft and patch candidates
        import copy
        effective_draft = copy.deepcopy(generated_specs)
        patch_candidates = []

        for c in valid_changes:
            # Update effective draft
            if c.field_name in effective_draft:
                effective_draft[c.field_name]["value"] = c.new_value
                effective_draft[c.field_name]["normalized_value"] = c.new_value
            else:
                effective_draft[c.field_name] = {
                    "field_name": c.field_name,
                    "display_label": c.display_label,
                    "value": c.new_value,
                    "normalized_value": c.new_value,
                }

            # Build patch candidate only when the old value is PDF text.
            if c.field_name in _SEMANTIC_FIELDS:
                continue

            orig_spec = generated_specs.get(c.field_name, {})
            patch_candidates.append({
                "field_name": c.field_name,
                "old_value": c.old_value,
                "new_value": c.new_value,
                "page_number": orig_spec.get("page_number"),
                "text_anchor": (
                    orig_spec.get("text_anchor")
                    or orig_spec.get("source_label")
                    or orig_spec.get("display_label")
                ),
                "rects_json": orig_spec.get("rects_json"),
                "is_unique_match": True,  # Assume true for now, PDF patch handles ambiguous check
            })

        return DahuaAutoDraftResult(
            proposed_changes=valid_changes,
            delete_fields=[],  # Dahua draft doesn't actively delete fields yet
            effective_draft=effective_draft,
            patch_candidates=patch_candidates,
            warnings=[
                f"Low confidence change for {c.field_name}: {c.old_value} -> {c.new_value}"
                for c in proposed_changes
                if warning_threshold <= c.confidence < auto_apply_threshold
            ],
            confidence=overall_confidence,
        )

    def _normalize_resolution(self, value: str) -> str:
        # 2688 × 1520 -> 2688 x 1520
        return value.replace("×", "x").replace("  ", " ").strip()

    def _normalize_units(self, field_name: str, value: str) -> str:
        # Standardize space before unit
        # 4MP -> 4 MP, 30fps -> 30 fps
        normalized = re.sub(r"(\d+)\s*(MP|fps|mm|m|lux|dB)", r"\1 \2", value, flags=re.IGNORECASE)
        return normalized.strip()

    def _normalize_boolean(self, value: str) -> str:
        val_lower = value.lower()
        if val_lower in {"yes", "support", "supported", "built-in", "true"}:
            return "Support"
        if val_lower in {"no", "not support", "not supported", "false"}:
            return "No"
        return value
