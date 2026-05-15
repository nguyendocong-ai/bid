#!/usr/bin/env python3
"""
Sandbox AI CLI — run Claude or Codex prompts inside a Docker sandbox.

User config is read from .env; CLI flags override those values.
Deployment overrides (image, home dirs, etc.) are shell env vars only.

Usage:
  python sandbox.py "Fix the bug in main.py"
  python sandbox.py --provider claude "Explain this code"
  echo "Summarise logs" | python sandbox.py -
  python sandbox.py --print-command "test prompt"   # dry-run

Shell env overrides (not in .env):
  AI_IMAGE          Docker image name  (default: codex-cli-local:latest)
  AI_ENV_FILE       Path to .env file  (default: .env next to this script)
  AI_CODEX_HOME     Codex config dir   (default: .codex-home/ next to script)
  AI_CLAUDE_HOME    Claude config dir  (default: .claude-home/ next to script)
  AI_WORKSPACE_DIR  Default workspace  (default: current working directory)
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


# ── Constants ─────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent
CONTAINER_WORKDIR = "/workspace"
HOST_UID = os.getuid()
HOST_GID = os.getgid()

# Deployment overrides — shell env only, not read from .env
DEFAULT_IMAGE = "codex-cli-local:latest"
IMAGE = os.environ.get("AI_IMAGE", DEFAULT_IMAGE)
CODEX_HOME = Path(os.environ.get("AI_CODEX_HOME", str(BASE_DIR / ".codex-home"))).resolve()
CLAUDE_HOME = Path(os.environ.get("AI_CLAUDE_HOME", str(BASE_DIR / ".claude-home"))).resolve()
DEFAULT_ENV_FILE = Path(os.environ.get("AI_ENV_FILE", str(BASE_DIR / ".env")))
DEFAULT_WORKSPACE = Path(os.environ.get("AI_WORKSPACE_DIR", os.getcwd()))


# ── Config ────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Config:
    provider: str   # "claude" | "codex"
    auth_mode: str  # "api-key" | "cli-login"
    model: str      # empty string = let the CLI decide


def load_env(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        result[key.strip()] = value.strip()
    return result


def build_config(env_file: Path, args: argparse.Namespace) -> Config:
    env = load_env(env_file)

    provider = (args.provider or env.get("AI_PROVIDER", "")).lower()
    if not provider:
        raise SystemExit(
            f"AI_PROVIDER not set. Add AI_PROVIDER=claude or AI_PROVIDER=codex to {env_file}"
        )
    if provider not in ("claude", "codex"):
        raise SystemExit(f"Unknown AI_PROVIDER={provider!r}. Use 'claude' or 'codex'.")

    auth_mode = (args.auth or env.get("AUTH_MODE", "api-key")).lower()
    if auth_mode not in ("api-key", "cli-login"):
        raise SystemExit(f"Unknown AUTH_MODE={auth_mode!r}. Use 'api-key' or 'cli-login'.")

    if auth_mode == "api-key":
        if provider == "claude":
            # Accept ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN (used with custom endpoints)
            has_key = (
                env.get("ANTHROPIC_API_KEY")
                or env.get("ANTHROPIC_AUTH_TOKEN")
                or os.environ.get("ANTHROPIC_API_KEY")
                or os.environ.get("ANTHROPIC_AUTH_TOKEN")
            )
            if not has_key:
                raise SystemExit(
                    f"AUTH_MODE=api-key but neither ANTHROPIC_API_KEY nor ANTHROPIC_AUTH_TOKEN "
                    f"is set in {env_file} or the current shell environment.\n"
                    f"Add one of those variables or set AUTH_MODE=cli-login."
                )
        else:
            if not env.get("OPENAI_API_KEY") and not os.environ.get("OPENAI_API_KEY"):
                raise SystemExit(
                    f"AUTH_MODE=api-key but OPENAI_API_KEY is missing from {env_file}.\n"
                    f"Either add OPENAI_API_KEY or set AUTH_MODE=cli-login."
                )

    model_key = "CLAUDE_MODEL" if provider == "claude" else "CODEX_MODEL"
    return Config(
        provider=provider,
        auth_mode=auth_mode,
        model=args.model or env.get(model_key, ""),
    )


# ── Command builders ──────────────────────────────────────────────────────────

# Shell env vars forwarded into the container when set (supplement .env file)
_CLAUDE_PASSTHROUGH = [
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS",
]
_CODEX_PASSTHROUGH = [
    "OPENAI_BASE_URL",
    "OPENAI_API_KEY",
]


def _forward_shell_env(cmd: list[str], var_names: list[str]) -> None:
    """Append -e VAR=value for each var that is set in the current shell env."""
    for var in var_names:
        val = os.environ.get(var)
        if val is not None:
            cmd += ["-e", f"{var}={val}"]


def _docker_base(env_file: Path, workspace: Path) -> list[str]:
    cmd = ["docker", "run", "--rm", "--network", "host", "-i"]
    if sys.stdin.isatty() and sys.stdout.isatty():
        cmd.append("-t")
    # Chúng ta sẽ thêm -i linh hoạt ở hàm main nếu cần đọc từ stdin
    if env_file.is_file():
        cmd += ["--env-file", str(env_file)]
    cmd += ["--user", f"{HOST_UID}:{HOST_GID}"]
    cmd += ["-v", f"{workspace}:{CONTAINER_WORKDIR}", "-w", CONTAINER_WORKDIR]
    return cmd


def _codex_command(
    cfg: Config, env_file: Path, workspace: Path, args: argparse.Namespace, prompt: str
) -> list[str]:
    if args.read_only and args.yolo:
        raise SystemExit("--read-only and --yolo are mutually exclusive.")

    CODEX_HOME.mkdir(parents=True, exist_ok=True)
    cmd = _docker_base(env_file, workspace)
    cmd += ["-e", "CODEX_HOME=/codex-home", "-v", f"{CODEX_HOME}:/codex-home"]
    _forward_shell_env(cmd, _CODEX_PASSTHROUGH)
    cmd += [IMAGE, "codex", "exec", "--skip-git-repo-check"]

    if args.yolo:
        cmd.append("--yolo")
    else:
        cmd += ["--sandbox", "read-only" if args.read_only else "workspace-write"]
    if args.json:
        cmd.append("--json")
    if cfg.model:
        cmd += ["--model", cfg.model]
    cmd.append(prompt)
    return cmd


def _claude_command(cfg: Config, env_file: Path, workspace: Path, prompt: str) -> list[str]:
    CLAUDE_HOME.mkdir(parents=True, exist_ok=True)
    cmd = _docker_base(env_file, workspace)
    cmd += ["-e", "CLAUDE_CONFIG_DIR=/claude-home", "-v", f"{CLAUDE_HOME}:/claude-home"]
    _forward_shell_env(cmd, _CLAUDE_PASSTHROUGH)
    # When using stored credentials, clear any placeholder API key from the env file
    # so Claude Code falls back to the OAuth session in CLAUDE_CONFIG_DIR.
    if cfg.auth_mode == "cli-login":
        cmd += ["-e", "ANTHROPIC_API_KEY="]
    cmd += [IMAGE, "claude", "--print"]
    if cfg.model:
        cmd += ["--model", cfg.model]
    cmd.append(prompt)
    return cmd


# ── CLI ───────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sandbox AI CLI — route prompts to Claude or Codex via Docker."
    )
    parser.add_argument("prompt", nargs="?", help="Prompt text. Pass '-' or omit to read stdin.")
    parser.add_argument("--provider", choices=["claude", "codex"], help="Override AI_PROVIDER.")
    parser.add_argument("--auth", choices=["api-key", "cli-login"], help="Override AUTH_MODE.")
    parser.add_argument("--model", help="Model override for this run.")
    parser.add_argument("--cwd", type=Path, default=DEFAULT_WORKSPACE,
                        help="Workspace directory (default: cwd or AI_WORKSPACE_DIR).")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE,
                        help="Path to .env file (default: .env next to script or AI_ENV_FILE).")
    parser.add_argument("--read-only", action="store_true", help="Read-only sandbox (Codex).")
    parser.add_argument("--yolo", action="store_true", help="Disable sandbox/approvals (Codex).")
    parser.add_argument("--json", action="store_true", help="JSON output (Codex).")
    parser.add_argument("--print-command", action="store_true", help="Print docker command and exit.")
    return parser.parse_args()


def resolve_prompt(raw: str | None) -> str:
    if raw == "-":
        return "-"
    if raw:
        return raw
    if sys.stdin.isatty():
        raise SystemExit("Missing prompt. Pass a prompt argument or pipe input.")
    text = sys.stdin.read().strip()
    if not text:
        raise SystemExit("Stdin prompt is empty.")
    return text


def main() -> int:
    args = parse_args()

    workspace = args.cwd.resolve()
    if not workspace.is_dir():
        raise SystemExit(f"--cwd is not a directory: {workspace}")

    cfg = build_config(args.env_file, args)
    prompt = resolve_prompt(args.prompt)

    command = (
        _codex_command(cfg, args.env_file, workspace, args, prompt)
        if cfg.provider == "codex"
        else _claude_command(cfg, args.env_file, workspace, prompt)
    )

    # Nếu đang đọc từ stdin (prompt lấy từ stdin hoặc không có đối số), ta cần thêm -i vào lệnh docker
    # và đảm bảo subprocess.run cũng nhận stdin từ cha.
    kwargs = {}
    if args.prompt == "-" or not args.prompt:
        if "-it" not in command and "-i" not in command:
            # Chèn -i vào sau 'run' (vị trí index 2)
            command.insert(2, "-i")
        # Không cần capture stdin ở đây vì sandbox.py đang chạy trực tiếp từ sys.stdin
        # subprocess.run mặc định kế thừa stdin.

    if args.print_command:
        print(" ".join(shlex.quote(p) for p in command))
        return 0

    return subprocess.run(command).returncode


if __name__ == "__main__":
    raise SystemExit(main())
