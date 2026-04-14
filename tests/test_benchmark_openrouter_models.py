from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace


def _load_benchmark_module():
    module_path = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_openrouter_models.py"
    spec = importlib.util.spec_from_file_location("benchmark_openrouter_models", module_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_benchmark_main_writes_partial_report_when_interrupted(tmp_path, monkeypatch, capsys) -> None:
    benchmark = _load_benchmark_module()
    input_path = tmp_path / "spec.txt"
    input_path.write_text("Thong so ky thuat", encoding="utf-8")
    output_path = tmp_path / "report.json"

    args = SimpleNamespace(
        input_path=str(input_path),
        models="model-a,model-b",
        requested_product_type="Camera",
        pdf_backend="opendataloader",
        force_llm=True,
        timeout_seconds=15.0,
        max_tokens=2048,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_num_ctx=8192,
        max_existing_blocks_per_call=2,
        local_safe_mode=True,
        llm_allowed_fields="resolution,port_count",
        output=str(output_path),
    )
    settings = SimpleNamespace(
        openrouter_api_key="or-key",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_site_url=None,
        openrouter_app_name=None,
        openrouter_enable_response_healing=True,
        openrouter_timeout_seconds=90.0,
        openrouter_max_tokens=2048,
        llm_fallback_min_confidence=0.75,
    )
    benchmark_calls = {"count": 0}

    def fake_build_model_parser(**kwargs):
        logger = SimpleNamespace(events=[{"model": kwargs["model_spec"].raw_value}])
        return object(), logger

    def fake_benchmark_model(**kwargs):
        benchmark_calls["count"] += 1
        if benchmark_calls["count"] == 1:
            return object(), 0.12
        if benchmark_calls["count"] == 2:
            return object(), 1.5
        raise KeyboardInterrupt()

    monkeypatch.setattr(benchmark, "_parse_args", lambda: args)
    monkeypatch.setattr(benchmark, "Settings", SimpleNamespace(from_env=lambda: settings))
    monkeypatch.setattr(benchmark, "_read_input_text", lambda **kwargs: ("Tai lieu dau vao", None))
    monkeypatch.setattr(benchmark, "_serialize_result", lambda result: {"ok": True})
    monkeypatch.setattr(benchmark, "_build_model_parser", fake_build_model_parser)
    monkeypatch.setattr(benchmark, "_benchmark_model", fake_benchmark_model)
    monkeypatch.setattr(benchmark, "TechnicalRequirementParser", lambda: object())

    exit_code = benchmark.main()

    assert exit_code == 130
    report = json.loads(output_path.read_text(encoding="utf-8"))
    assert report["status"] == "interrupted"
    assert report["interrupted_model"] == "model-b"
    assert report["llm_timeout_seconds"] == 15.0
    assert report["llm_max_tokens"] == 2048
    assert report["openrouter_timeout_seconds"] == 15.0
    assert report["openrouter_max_tokens"] == 2048
    assert report["ollama_base_url"] == "http://127.0.0.1:11434"
    assert report["ollama_num_ctx"] == 8192
    assert report["llm_max_existing_blocks_per_call"] == 2
    assert report["local_safe_mode"] is True
    assert report["llm_allowed_fields"] == ["resolution", "port_count"]
    assert report["baseline_rule"]["result"] == {"ok": True}
    assert [item["model"] for item in report["models"]] == ["model-a", "model-b"]
    assert [item["provider"] for item in report["models"]] == ["openrouter", "openrouter"]
    assert report["models"][0]["result"] == {"ok": True}
    assert report["models"][1]["error"] == "Interrupted by user"

    captured = capsys.readouterr()
    assert "[1/2] Benchmarking model-a" in captured.err
    assert "Interrupted while benchmarking model-b" in captured.err
    assert captured.out == ""


def test_parse_model_specs_supports_ollama_prefix() -> None:
    benchmark = _load_benchmark_module()

    model_specs = benchmark._parse_model_specs("openai/gpt-oss-120b:free, ollama/qwen3:4b")

    assert [(item.provider, item.model, item.raw_value) for item in model_specs] == [
        ("openrouter", "openai/gpt-oss-120b:free", "openai/gpt-oss-120b:free"),
        ("ollama", "qwen3:4b", "ollama/qwen3:4b"),
    ]


def test_parse_allowed_fields_normalizes_and_deduplicates() -> None:
    benchmark = _load_benchmark_module()

    allowed_fields = benchmark._parse_allowed_fields(" resolution, port_count ,resolution,,PORT_COUNT ")

    assert allowed_fields == ("resolution", "port_count")
