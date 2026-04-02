from src.services.datasheet_normalized_specs import (
    get_normalized_spec_fields,
    list_normalized_field_names,
    supports_normalized_specs,
)


def test_monitor_normalized_spec_schema_is_available() -> None:
    fields = get_normalized_spec_fields("Monitor")

    assert len(fields) >= 10
    assert fields[0].field_name == "screen_size_inch"
    assert supports_normalized_specs("Monitor") is True


def test_monitor_normalized_spec_schema_is_sparse_by_default() -> None:
    fields = get_normalized_spec_fields("Monitor")

    assert all(field.required is False for field in fields)


def test_monitor_normalized_spec_schema_includes_high_roi_fields() -> None:
    field_names = set(list_normalized_field_names("Monitor"))

    assert {
        "screen_size_inch",
        "resolution",
        "brightness_nits",
        "refresh_rate_hz",
        "hdmi_ports",
        "displayport_ports",
        "usb_c_ports",
    }.issubset(field_names)


def test_unknown_product_type_has_no_normalized_schema() -> None:
    assert get_normalized_spec_fields("Conduit") == ()
    assert supports_normalized_specs("Conduit") is False
