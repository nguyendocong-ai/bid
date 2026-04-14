"""Intermediate structured representation for extracted documents."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class StructuredRow:
    row_type: str
    text: str = ""
    index: str | None = None
    label: str | None = None
    spec_lines: tuple[str, ...] = ()
    section: str | None = None
    unit: str | None = None
    quantity: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_text(self) -> str:
        cleaned_text = str(self.text or "").strip()
        if self.row_type == "paragraph":
            return cleaned_text

        label = str(self.label or "").strip()
        index = str(self.index or "").strip()
        if not label:
            return cleaned_text

        lines = [f"{index} {label}".strip() if index else label]
        if self.section:
            lines.append(f"- Vị trí lắp đặt: {self.section}".strip())
        if self.unit or self.quantity:
            detail = " ".join(part for part in (str(self.unit or "").strip(), str(self.quantity or "").strip()) if part)
            if detail:
                lines.append(f"- {detail}".strip())
        for line in self.spec_lines:
            cleaned_line = str(line or "").strip()
            if not cleaned_line:
                continue
            lines.append(cleaned_line if cleaned_line.startswith("-") else f"- {cleaned_line}")
        return "\n".join(line for line in lines if line).strip()


@dataclass(frozen=True)
class StructuredDocument:
    source_format: str
    archetype: str
    rows: tuple[StructuredRow, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_text(self) -> str:
        parts = [row.to_text() for row in self.rows if row.to_text()]
        return "\n\n".join(parts).strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_format": self.source_format,
            "archetype": self.archetype,
            "rows": [
                {
                    "row_type": row.row_type,
                    "text": row.text,
                    "index": row.index,
                    "label": row.label,
                    "spec_lines": list(row.spec_lines),
                    "section": row.section,
                    "unit": row.unit,
                    "quantity": row.quantity,
                    "metadata": dict(row.metadata),
                }
                for row in self.rows
            ],
            "metadata": dict(self.metadata),
        }
