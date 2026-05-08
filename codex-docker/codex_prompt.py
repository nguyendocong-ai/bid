#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
IMAGE_NAME = os.environ.get("CODEX_DOCKER_IMAGE", "codex-cli-local:latest")
ENV_FILE = Path(os.environ.get("CODEX_DOCKER_ENV_FILE", BASE_DIR / ".env.codex"))
CODEX_HOME_DIR = Path(
    os.environ.get("CODEX_DOCKER_HOME_DIR", BASE_DIR / ".codex-home")
).resolve()
HOST_UID = str(os.getuid())
HOST_GID = str(os.getgid())
CONTAINER_WORKDIR = "/workspace"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a Codex prompt via the Codex Docker wrapper."
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        help="Prompt to send to Codex. If omitted, stdin will be used.",
    )
    parser.add_argument(
        "--cwd",
        default=os.getcwd(),
        help="Host directory to mount into the container as /workspace.",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Run Codex with a read-only sandbox.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print newline-delimited JSON events from codex exec.",
    )
    parser.add_argument(
        "--model",
        help="Override the configured Codex model for this run.",
    )
    parser.add_argument(
        "--yolo",
        action="store_true",
        help="Pass through --yolo to Codex. Dangerous: disables sandbox and approvals.",
    )
    parser.add_argument(
        "--print-command",
        action="store_true",
        help="Print the underlying docker command before running it.",
    )
    return parser.parse_args()


def resolve_prompt(raw_prompt: str | None) -> str:
    if raw_prompt and raw_prompt != "-":
        return raw_prompt

    if sys.stdin.isatty():
        raise SystemExit("Missing prompt. Pass a prompt argument or pipe stdin.")

    prompt = sys.stdin.read().strip()
    if not prompt:
        raise SystemExit("Prompt from stdin is empty.")
    return prompt


def build_command(args: argparse.Namespace, prompt: str) -> list[str]:
    if args.read_only and args.yolo:
        raise SystemExit("Use either --read-only or --yolo, not both.")

    workspace_dir = Path(args.cwd).resolve()
    command = ["docker", "run", "--rm"]

    if ENV_FILE.is_file():
        command.extend(["--env-file", str(ENV_FILE)])

    command.extend(
        [
            "--user",
            f"{HOST_UID}:{HOST_GID}",
            "-e",
            "CODEX_HOME=/codex-home",
            "-v",
            f"{workspace_dir}:{CONTAINER_WORKDIR}",
            "-v",
            f"{CODEX_HOME_DIR}:/codex-home",
            "-w",
            CONTAINER_WORKDIR,
            IMAGE_NAME,
            "codex",
            "exec",
            "--skip-git-repo-check",
        ]
    )

    if args.yolo:
        command.append("--yolo")
    else:
        sandbox_mode = "read-only" if args.read_only else "workspace-write"
        command.extend(["--sandbox", sandbox_mode])

    if args.json:
        command.append("--json")

    if args.model:
        command.extend(["--model", args.model])

    command.append(prompt)
    return command


def main() -> int:
    args = parse_args()
    prompt = resolve_prompt(args.prompt)

    workspace_dir = Path(args.cwd).resolve()
    if not workspace_dir.exists() or not workspace_dir.is_dir():
        raise SystemExit(f"Invalid --cwd: {workspace_dir}")

    CODEX_HOME_DIR.mkdir(parents=True, exist_ok=True)

    command = build_command(args, prompt)

    if args.print_command:
        print(" ".join(shlex.quote(part) for part in command))

    result = subprocess.run(command)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
