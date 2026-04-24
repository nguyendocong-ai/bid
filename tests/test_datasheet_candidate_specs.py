from __future__ import annotations

from src.services.datasheet_candidate_specs import resolve_candidate_runtime_specs


def test_resolve_candidate_runtime_specs_replaces_frequency_only_cpu_with_raw_text_cpu() -> None:
    _, normalized_specs = resolve_candidate_runtime_specs(
        product_type="Computer",
        raw_text=(
            "ASUS PN52-S7128AD. Processor family: AMD Ryzen™ 7\n"
            "Processor model: 5800H\n"
        ),
        structured_specs=[
            {
                "label": "ASUS PN52-S7128AD. Processor frequency",
                "value": "3.2 GHz",
                "normalized_label": "asus_pn52_s7128ad_processor_frequency",
            },
            {"label": "Processor family", "value": "AMD Ryzen™ 7", "normalized_label": "processor_family"},
        ],
        stored_specs=[
            {
                "field_name": "cpu_model",
                "display_label": "CPU",
                "value": "3.2 GHz",
                "normalized_value": "3.2 GHz",
                "value_kind": "text",
                "comparator": "contains",
                "source_label": "Processor frequency",
                "required": True,
            }
        ],
    )

    cpu_model = next(item for item in normalized_specs if item.get("field_name") == "cpu_model")
    assert cpu_model["value"] == "AMD Ryzen™ 7 5800H"
    assert cpu_model["source_label"] == "raw_text_fallback"


def test_resolve_candidate_runtime_specs_adds_cpu_from_raw_text_when_structured_specs_miss_it() -> None:
    _, normalized_specs = resolve_candidate_runtime_specs(
        product_type="Computer",
        raw_text=(
            "HP Pro 800 G9 Intel® Core™ i7 i7-14700 16 GB DDR5-SDRAM 256 GB SSD Windows 11 Pro Mini PC Black\n"
            "Processor family * Intel® Core™ i7\n"
            "Processor model * i7-14700\n"
        ),
        structured_specs=[
            {"label": "memory", "value": "16 GB Maximum internal", "normalized_label": "memory"},
            {"label": "capacity", "value": "256 GB", "normalized_label": "capacity"},
        ],
        stored_specs=[],
    )

    cpu_model = next(item for item in normalized_specs if item.get("field_name") == "cpu_model")
    assert cpu_model["value"] == "Intel® Core™ i7 i7-14700"
    assert cpu_model["source_label"] == "raw_text_fallback"


def test_resolve_candidate_runtime_specs_skips_ambiguous_family_cpu_catalog_raw_text() -> None:
    _, normalized_specs = resolve_candidate_runtime_specs(
        product_type="Computer",
        raw_text=(
            "• Latest commercial class Intel® Q670 chipsets supporting Intel® Core™ 12th, 13th and latest 14th Generation processors\n"
            "PROCESSORS\n"
            "Intel® Core™ i7-12700 Processor1\n"
            "Intel® Core™ i5-13500 processor with Intel® UHD Graphics 770\n"
            "Intel® Core™ i5-14500 with Intel UHD Graphics 770\n"
            "Intel® Core™ i3-14100 with Intel UHD Graphics 730\n"
        ),
        structured_specs=[],
        stored_specs=[],
    )

    assert all(item.get("field_name") != "cpu_model" for item in normalized_specs)
