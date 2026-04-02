from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NormalizedSpecFieldDefinition:
    field_name: str
    display_label: str
    value_kind: str
    canonical_unit: str | None = None
    comparator: str = "exact"
    aliases: tuple[str, ...] = ()
    required: bool = False
    description: str = ""


MONITOR_NORMALIZED_SPEC_FIELDS: tuple[NormalizedSpecFieldDefinition, ...] = (
    NormalizedSpecFieldDefinition(
        field_name="screen_size_inch",
        display_label="Screen Size",
        value_kind="number",
        canonical_unit="inch",
        comparator="numeric_exactish",
        aliases=("screen size", "display size", "diagonal", "display diagonal", "panel size", "inch"),
        description="Primary panel diagonal used for direct size matching.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="resolution",
        display_label="Resolution",
        value_kind="enum",
        comparator="exact",
        aliases=("resolution", "native resolution", "max resolution", "display resolution", "uhd", "4k", "fhd", "qhd"),
        description="Canonical display resolution such as 3840 x 2160.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="brightness_nits",
        display_label="Brightness",
        value_kind="number",
        canonical_unit="nits",
        comparator="numeric_min",
        aliases=("brightness", "display brightness", "luminance", "cd/m2", "cd/m^2", "nits"),
        description="Panel brightness normalized to nits for threshold comparisons.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="refresh_rate_hz",
        display_label="Refresh Rate",
        value_kind="number",
        canonical_unit="Hz",
        comparator="numeric_min",
        aliases=("refresh rate", "vertical frequency", "native refresh", "hz"),
        description="Refresh capability used for video wall and desktop monitor checks.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="response_time_ms",
        display_label="Response Time",
        value_kind="number",
        canonical_unit="ms",
        comparator="numeric_max",
        aliases=("response time", "gtg", "ms"),
        description="Optional performance field for gaming or signage requirements.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="panel_type",
        display_label="Panel Type",
        value_kind="enum",
        comparator="token_overlap",
        aliases=("panel type", "display technology", "ips", "va", "tn", "oled"),
        description="Panel technology for image quality and use-case filtering.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="contrast_ratio",
        display_label="Contrast Ratio",
        value_kind="text",
        comparator="contains",
        aliases=("contrast ratio", "static contrast ratio"),
        description="Stored as text initially because vendor formats vary.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="aspect_ratio",
        display_label="Aspect Ratio",
        value_kind="enum",
        comparator="exact",
        aliases=("aspect ratio", "native aspect ratio"),
        description="Useful when wide-format monitors are requested explicitly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="hdmi_ports",
        display_label="HDMI Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("hdmi", "hdmi ports", "hdmi input", "inputs hdmi"),
        description="Count of HDMI inputs when the datasheet exposes them clearly.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="displayport_ports",
        display_label="DisplayPort Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("displayport", "display port", "dp", "displayport input"),
        description="Count of DisplayPort inputs or outputs when relevant.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="usb_c_ports",
        display_label="USB-C Ports",
        value_kind="number",
        canonical_unit="ports",
        comparator="numeric_min",
        aliases=("usb-c", "type-c", "usb c", "usb-c input"),
        description="Count of USB-C ports used in workstation and docking scenarios.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="vesa_mount",
        display_label="VESA Mount",
        value_kind="text",
        comparator="contains",
        aliases=("vesa", "vesa mount", "wall mount", "mounting"),
        description="Mounting pattern such as 100 x 100 mm.",
    ),
    NormalizedSpecFieldDefinition(
        field_name="touch_support",
        display_label="Touch Support",
        value_kind="boolean",
        comparator="exact",
        aliases=("touch", "touchscreen", "touch support", "pcap", "multi-touch"),
        description="Boolean-friendly field for touch displays and kiosks.",
    ),
)


NORMALIZED_SPEC_SCHEMA_BY_PRODUCT_TYPE: dict[str, tuple[NormalizedSpecFieldDefinition, ...]] = {
    "Monitor": MONITOR_NORMALIZED_SPEC_FIELDS,
}


def get_normalized_spec_fields(product_type: str | None) -> tuple[NormalizedSpecFieldDefinition, ...]:
    normalized_type = str(product_type or "").strip()
    if not normalized_type:
        return ()
    return NORMALIZED_SPEC_SCHEMA_BY_PRODUCT_TYPE.get(normalized_type, ())


def supports_normalized_specs(product_type: str | None) -> bool:
    return bool(get_normalized_spec_fields(product_type))


def list_normalized_field_names(product_type: str | None) -> tuple[str, ...]:
    return tuple(item.field_name for item in get_normalized_spec_fields(product_type))
