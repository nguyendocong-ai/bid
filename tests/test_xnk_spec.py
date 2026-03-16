from __future__ import annotations

import json

from src.services.xnk_spec import (
    build_xnk_spec_hints,
    load_xnk_spec_hint_profiles,
    load_xnk_spec_hints,
    select_xnk_spec_hint,
)


def test_build_xnk_spec_hints_from_comtrade_json(tmp_path) -> None:
    source = tmp_path / "comtrade.json"
    output = tmp_path / "hints.json"
    payload = {
        "dataset": [
            {
                "cmdCode": "852580",
                "cmdDesc": "Television cameras and digital cameras",
                "period": 2024,
                "primaryValue": 125000.5,
                "qty": 220,
                "netWgt": 640,
            },
            {
                "cmdCode": "851762",
                "cmdDesc": "Machines for the reception, conversion and transmission of data",
                "period": 2024,
                "primaryValue": 998877.0,
                "qty": 120,
                "netWgt": 750,
            },
        ]
    }
    source.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")

    result = build_xnk_spec_hints(
        input_path=str(source),
        output_path=str(output),
        top_k=5,
        hs6_top_k=10,
    )

    assert result["source_format"] == "json"
    assert result["rows_detected"] == 2
    assert result["rows_classified"] == 2
    assert result["total_hints"] >= 2
    assert result["total_hs6_hints"] >= 2
    assert output.exists()
    product_types = {item["product_type"] for item in result["hints"]}
    hs6_codes = {item["hs6_code"] for item in result["hs6_hints"]}
    hs6_modes = {item["classification_mode"] for item in result["hs6_hints"]}
    assert "Camera" in product_types
    assert "Network switch" in product_types
    assert "852580" in hs6_codes
    assert "851762" in hs6_codes
    assert hs6_modes == {"classified"}
    hs6_by_code = {item["hs6_code"]: item for item in result["hs6_hints"]}
    assert "Television cameras and digital cameras" in hs6_by_code["852580"]["technical_spec_text"]


def test_build_xnk_spec_hints_from_world_bank_xml_returns_warning(tmp_path) -> None:
    source = tmp_path / "worldbank.xml"
    xml = """<?xml version="1.0" encoding="utf-8"?>
<wb:data page="1" pages="1" xmlns:wb="http://www.worldbank.org">
  <wb:data>
    <wb:indicator id="NE.EXP.GNFS.CD">Exports of goods and services (current US$)</wb:indicator>
    <wb:country id="VN">Viet Nam</wb:country>
    <wb:date>2024</wb:date>
    <wb:value>429484098196.194</wb:value>
  </wb:data>
</wb:data>"""
    source.write_text(xml, encoding="utf-8")

    result = build_xnk_spec_hints(input_path=str(source), output_path=None, top_k=5)

    assert result["source_format"] == "xml"
    assert result["rows_detected"] >= 1
    assert result["rows_classified"] == 0
    assert result["hints"] == []
    assert result["hs6_hints"] == []
    assert any("World Bank" in warning for warning in result["warnings"])


def test_build_xnk_spec_hints_handles_upstream_error_payload(tmp_path) -> None:
    source = tmp_path / "api_error.json"
    source.write_text(
        json.dumps({"statusCode": 404, "message": "Resource not found"}, ensure_ascii=True),
        encoding="utf-8",
    )

    result = build_xnk_spec_hints(input_path=str(source), output_path=None, top_k=5)

    assert result["source_format"] == "json"
    assert result["rows_detected"] == 0
    assert result["rows_classified"] == 0
    assert result["hints"] == []
    assert result["hs6_hints"] == []
    assert any("statusCode=404" in warning for warning in result["warnings"])


def test_build_xnk_spec_hints_expands_taxonomy_for_medical_and_electrical(tmp_path) -> None:
    source = tmp_path / "comtrade_extended.json"
    payload = {
        "dataset": [
            {
                "cmdCode": "901890",
                "cmdDesc": "Medical instruments and appliances",
                "period": 2024,
                "primaryValue": 450000.0,
            },
            {
                "cmdCode": "853710",
                "cmdDesc": "Boards, panels and consoles for electric control",
                "period": 2024,
                "primaryValue": 550000.0,
            },
        ]
    }
    source.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")

    result = build_xnk_spec_hints(input_path=str(source), output_path=None, top_k=20, hs6_top_k=20)

    product_types = {item["product_type"] for item in result["hints"]}
    hs6_types = {item["product_type"] for item in result["hs6_hints"]}
    assert "Medical device" in product_types
    assert "Electrical equipment" in product_types
    assert "Medical device" in hs6_types
    assert "Electrical equipment" in hs6_types


def test_build_xnk_spec_hints_expands_taxonomy_for_semiconductor_battery_and_pcb(tmp_path) -> None:
    source = tmp_path / "comtrade_semiconductor.json"
    payload = {
        "dataset": [
            {"cmdCode": "854239", "period": 2024, "primaryValue": 1000.0},
            {"cmdCode": "850760", "period": 2024, "primaryValue": 2000.0},
            {"cmdCode": "853400", "period": 2024, "primaryValue": 3000.0},
        ]
    }
    source.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")

    result = build_xnk_spec_hints(input_path=str(source), output_path=None, top_k=20, hs6_top_k=20)

    product_types = {item["product_type"] for item in result["hints"]}
    hs6_types = {item["product_type"] for item in result["hs6_hints"]}
    assert "Semiconductor component" in product_types
    assert "Battery" in product_types
    assert "PCB & electronic board" in product_types
    assert "Semiconductor component" in hs6_types
    assert "Battery" in hs6_types
    assert "PCB & electronic board" in hs6_types


def test_build_xnk_spec_hints_outputs_fallback_for_unclassified_hs6(tmp_path) -> None:
    source = tmp_path / "comtrade_fallback_hs6.json"
    payload = {
        "dataset": [
            {"cmdCode": "210690", "period": 2024, "primaryValue": 1000.0},
            {"cmdCode": "271019", "period": 2024, "primaryValue": 2000.0},
        ]
    }
    source.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")

    result = build_xnk_spec_hints(input_path=str(source), output_path=None, top_k=20, hs6_top_k=20)

    assert result["rows_detected"] == 2
    assert result["rows_classified"] == 0
    assert result["hints"] == []
    assert result["total_hs6_hints"] == 2
    hs6_modes = {item["classification_mode"] for item in result["hs6_hints"]}
    assert hs6_modes == {"fallback_unclassified_hs6"}
    hs6_codes = {item["hs6_code"] for item in result["hs6_hints"]}
    assert hs6_codes == {"210690", "271019"}


def test_load_xnk_spec_hints_and_select_by_product_type(tmp_path) -> None:
    source = tmp_path / "hints.json"
    source.write_text(
        json.dumps(
            {
                "hints": [
                    {"product_type": "Camera", "technical_spec_text": "IP camera, 4MP"},
                    {"product_type": "Server", "technical_spec_text": "Rack server, ECC RAM"},
                ]
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )

    hints = load_xnk_spec_hints(str(source))
    assert hints["Camera"] == "IP camera, 4MP"
    assert hints["Server"] == "Rack server, ECC RAM"

    selected_type, selected_hint = select_xnk_spec_hint(
        hints_by_product_type=hints,
        preferred_product_type="Camera",
        context_text="He thong camera an ninh",
    )
    assert selected_type == "Camera"
    assert selected_hint == "IP camera, 4MP"


def test_load_xnk_spec_hint_profiles_includes_hs6_hints(tmp_path) -> None:
    source = tmp_path / "hints_profiles.json"
    source.write_text(
        json.dumps(
            {
                "hints": [
                    {"product_type": "Camera", "technical_spec_text": "IP camera, 4MP"},
                ],
                "hs6_hints": [
                    {
                        "hs6_code": "852580",
                        "product_type": "Camera",
                        "classification_mode": "classified",
                        "technical_spec_text": "HS6 evidence: 852580 (Television cameras and digital cameras).",
                    }
                ],
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )

    profiles = load_xnk_spec_hint_profiles(str(source))
    assert len(profiles) == 2
    product_profiles = [item for item in profiles if item.hs6_code is None]
    hs6_profiles = [item for item in profiles if item.hs6_code is not None]
    assert len(product_profiles) == 1
    assert len(hs6_profiles) == 1
    assert hs6_profiles[0].hs6_code == "852580"
    assert hs6_profiles[0].classification_mode == "classified"


def test_select_xnk_spec_hint_by_context_fallback(tmp_path) -> None:
    source = tmp_path / "hints.json"
    source.write_text(
        json.dumps(
            {
                "hints": [
                    {"product_type": "Camera", "technical_spec_text": "IP camera, 4MP"},
                    {"product_type": "Network switch", "technical_spec_text": "L2/L3 switch, VLAN"},
                ]
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )
    hints = load_xnk_spec_hints(str(source))

    selected_type, selected_hint = select_xnk_spec_hint(
        hints_by_product_type=hints,
        preferred_product_type="Hardware equipment",
        context_text="Yeu cau switch 48 port va uplink 10G",
    )
    assert selected_type == "Network switch"
    assert "switch" in selected_hint.lower()
