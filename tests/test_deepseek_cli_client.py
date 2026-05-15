from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from src.services.deepseek_cli_client import (
    DeepSeekCliApiError,
    DeepSeekCliRequirementLLMClient,
    build_deepseek_cli_requirement_llm_parser,
)
from src.services.llm_requirement_parser import LlmRequirementParser
from src.use_cases.upload_requirement_search import UploadRequirementSearchUseCase


def test_deepseek_cli_client_runs_with_stdin_schema_and_parses_json(tmp_path: Path) -> None:
    calls: list[dict[str, object]] = []

    def runner(args, **kwargs):
        calls.append({"args": list(args), "input": kwargs.get("input"), "cwd": kwargs.get("cwd")})
        return subprocess.CompletedProcess(
            args,
            0,
            stdout='log line\n```json\n{"technical_spec_text":"spec","blocks":[]}\n```',
            stderr="",
        )

    client = DeepSeekCliRequirementLLMClient(
        command="deepseek chat",
        model="deepseek-chat",
        cwd=tmp_path,
        timeout_seconds=12,
        extra_args=("--temperature", "0"),
        runner=runner,
    )

    payload = client.generate_json(
        system_prompt="sys",
        user_prompt="user",
        schema_hint={"type": "object"},
    )

    assert payload["technical_spec_text"] == "spec"
    assert len(calls) == 1
    call_args = calls[0]["args"]
    assert call_args[:2] == ["deepseek", "chat"]
    assert call_args[call_args.index("--model") + 1] == "deepseek-chat"
    assert call_args[-2:] == ["--temperature", "0"]
    assert calls[0]["cwd"] == str(tmp_path.resolve())
    prompt = str(calls[0]["input"])
    assert "SYSTEM INSTRUCTIONS:\nsys" in prompt
    assert "USER INPUT:\nuser" in prompt
    assert "JSON SCHEMA:" in prompt


def test_deepseek_cli_client_supports_prompt_arg_mode() -> None:
    calls: list[dict[str, object]] = []

    def runner(args, **kwargs):
        calls.append({"args": list(args), "input": kwargs.get("input")})
        return subprocess.CompletedProcess(args, 0, stdout='{"ok": true}', stderr="")

    client = DeepSeekCliRequirementLLMClient(
        command="deepseek",
        prompt_mode="arg",
        model_arg=None,
        runner=runner,
    )

    payload = client.generate_json(system_prompt="sys", user_prompt="user")

    assert payload == {"ok": True}
    assert calls[0]["input"] is None
    assert str(calls[0]["args"][-1]).startswith("SYSTEM INSTRUCTIONS:\nsys")


def test_deepseek_cli_client_raises_clear_nonzero_error() -> None:
    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 2, stdout="out", stderr="bad auth")

    client = DeepSeekCliRequirementLLMClient(runner=runner)

    try:
        client.generate_json(system_prompt="sys", user_prompt="user")
        assert False, "Expected DeepSeekCliApiError"
    except DeepSeekCliApiError as exc:
        assert str(exc) == "DeepSeek CLI exited with status 2: bad auth"


def test_deepseek_cli_client_raises_clear_missing_command_error() -> None:
    def runner(args, **kwargs):
        raise FileNotFoundError("missing")

    client = DeepSeekCliRequirementLLMClient(command="missing-deepseek", runner=runner)

    try:
        client.generate_json(system_prompt="sys", user_prompt="user")
        assert False, "Expected DeepSeekCliApiError"
    except DeepSeekCliApiError as exc:
        assert str(exc) == "DeepSeek CLI command not found: missing-deepseek"


def test_deepseek_cli_client_raises_clear_timeout_error() -> None:
    def runner(args, **kwargs):
        raise subprocess.TimeoutExpired(args, timeout=3)

    client = DeepSeekCliRequirementLLMClient(timeout_seconds=3, runner=runner)

    try:
        client.generate_json(system_prompt="sys", user_prompt="user")
        assert False, "Expected DeepSeekCliApiError"
    except DeepSeekCliApiError as exc:
        assert str(exc) == "DeepSeek CLI timed out after 3s"


def test_build_deepseek_cli_requirement_llm_parser_uses_settings(tmp_path: Path) -> None:
    settings = SimpleNamespace(
        llm_deepseek_cli_enabled=True,
        deepseek_cli_command="deepseek chat",
        deepseek_cli_model="deepseek-reasoner",
        deepseek_cli_cwd=str(tmp_path),
        deepseek_cli_timeout_seconds=30,
        deepseek_cli_prompt_mode="arg",
        deepseek_cli_model_arg="-m",
        deepseek_cli_extra_args=("--json",),
        deepseek_cli_max_existing_blocks_per_call=3,
        deepseek_cli_max_failed_existing_block_chunks=2,
    )

    parser = build_deepseek_cli_requirement_llm_parser(settings=settings, logger=None)

    assert isinstance(parser, LlmRequirementParser)
    assert getattr(parser, "_max_existing_blocks_per_call") == 3
    assert getattr(parser, "_max_failed_existing_block_chunks") == 2
    client = getattr(parser, "_llm_client")
    assert getattr(client, "_command") == "deepseek chat"
    assert getattr(client, "_model") == "deepseek-reasoner"
    assert getattr(client, "_cwd") == tmp_path.resolve()
    assert getattr(client, "_timeout_seconds") == 30
    assert getattr(client, "_prompt_mode") == "arg"
    assert getattr(client, "_model_arg") == "-m"
    assert getattr(client, "_extra_args") == ("--json",)


def test_upload_requirement_search_uses_deepseek_cli_parser_when_enabled(tmp_path: Path) -> None:
    settings = SimpleNamespace(
        max_attachment_size_bytes=1024 * 1024,
        max_attachment_size_mb=1,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
        llm_deepseek_cli_enabled=True,
        deepseek_cli_command="deepseek",
        deepseek_cli_model="deepseek-chat",
        deepseek_cli_cwd=str(tmp_path),
        deepseek_cli_timeout_seconds=40,
        deepseek_cli_prompt_mode="stdin",
        deepseek_cli_model_arg="--model",
        deepseek_cli_extra_args=(),
        deepseek_cli_max_existing_blocks_per_call=2,
        deepseek_cli_max_failed_existing_block_chunks=1,
        llm_fallback_min_confidence=0.6,
    )

    use_case = UploadRequirementSearchUseCase(settings=settings, logger=None)

    parser = use_case._parser
    primary_parser = getattr(parser, "_llm_parser")
    assert primary_parser is not None
    client = getattr(primary_parser, "_llm_client")
    assert getattr(client, "provider_name") == "deepseek_cli"
    assert getattr(client, "_model") == "deepseek-chat"
