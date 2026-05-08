from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from src.services.codex_cli_client import (
    CodexCliApiError,
    CodexCliRequirementLLMClient,
    build_codex_cli_requirement_llm_parser,
)
from src.services.llm_requirement_parser import LlmRequirementParser


def test_codex_cli_client_runs_exec_with_schema_and_parses_last_message(tmp_path: Path) -> None:
    calls: list[dict[str, object]] = []

    def runner(args, **kwargs):
        calls.append({"args": list(args), "input": kwargs.get("input")})
        output_path = Path(args[args.index("-o") + 1])
        schema_path = Path(args[args.index("--output-schema") + 1])
        assert json.loads(schema_path.read_text(encoding="utf-8")) == {"type": "object"}
        output_path.write_text(
            '{"technical_spec_text":"spec","product_type":"Monitor","blocks":[]}',
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    client = CodexCliRequirementLLMClient(
        command="codex",
        model="gpt-5.2",
        cwd=tmp_path,
        timeout_seconds=12,
        runner=runner,
    )

    payload = client.generate_json(
        system_prompt="sys",
        user_prompt="user",
        schema_hint={"type": "object"},
    )

    assert payload["product_type"] == "Monitor"
    assert len(calls) == 1
    call_args = calls[0]["args"]
    assert call_args[:2] == ["codex", "exec"]
    assert "--skip-git-repo-check" in call_args
    assert "--ephemeral" in call_args
    assert "--ignore-rules" in call_args
    assert call_args[call_args.index("-C") + 1] == str(tmp_path.resolve())
    assert call_args[call_args.index("--sandbox") + 1] == "read-only"
    assert call_args[call_args.index("--model") + 1] == "gpt-5.2"
    assert call_args[-1] == "-"
    prompt = str(calls[0]["input"])
    assert "SYSTEM INSTRUCTIONS:\nsys" in prompt
    assert "USER INPUT:\nuser" in prompt
    assert "JSON SCHEMA:" in prompt


def test_codex_cli_client_raises_clear_nonzero_error(tmp_path: Path) -> None:
    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 2, stdout="out", stderr="bad auth")

    client = CodexCliRequirementLLMClient(cwd=tmp_path, runner=runner)

    try:
        client.generate_json(system_prompt="sys", user_prompt="user")
        assert False, "Expected CodexCliApiError"
    except CodexCliApiError as exc:
        assert str(exc) == "Codex CLI exited with status 2: bad auth"


def test_codex_cli_client_raises_clear_missing_command_error(tmp_path: Path) -> None:
    def runner(args, **kwargs):
        raise FileNotFoundError("missing")

    client = CodexCliRequirementLLMClient(command="missing-codex", cwd=tmp_path, runner=runner)

    try:
        client.generate_json(system_prompt="sys", user_prompt="user")
        assert False, "Expected CodexCliApiError"
    except CodexCliApiError as exc:
        assert str(exc) == "Codex CLI command not found: missing-codex"


def test_build_codex_cli_requirement_llm_parser_uses_settings(tmp_path: Path) -> None:
    settings = SimpleNamespace(
        llm_codex_enabled=True,
        codex_command="codex",
        codex_model="gpt-5.2",
        codex_cwd=str(tmp_path),
        codex_sandbox="read-only",
        codex_timeout_seconds=30,
        codex_max_existing_blocks_per_call=3,
        codex_max_failed_existing_block_chunks=2,
    )

    parser = build_codex_cli_requirement_llm_parser(settings=settings, logger=None)

    assert isinstance(parser, LlmRequirementParser)
    assert getattr(parser, "_max_existing_blocks_per_call") == 3
    assert getattr(parser, "_max_failed_existing_block_chunks") == 2
    client = getattr(parser, "_llm_client")
    assert getattr(client, "_command") == "codex"
    assert getattr(client, "_model") == "gpt-5.2"
    assert getattr(client, "_cwd") == tmp_path.resolve()
    assert getattr(client, "_sandbox") == "read-only"
    assert getattr(client, "_timeout_seconds") == 30
