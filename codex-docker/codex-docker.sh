#!/usr/bin/env bash

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST_UID="$(id -u)"
HOST_GID="$(id -g)"

# Shell env overrides — not read from .env
IMAGE_NAME="${AI_IMAGE:-codex-cli-local:latest}"
ENV_FILE="${AI_ENV_FILE:-$BASE_DIR/.env}"
CODEX_HOME_DIR="${AI_CODEX_HOME:-$BASE_DIR/.codex-home}"
CLAUDE_HOME_DIR="${AI_CLAUDE_HOME:-$BASE_DIR/.claude-home}"
SERVICE_NAME="${AI_SERVICE_NAME:-ai-sandbox-service}"
SERVICE_PORT="${AI_SERVICE_PORT:-8765}"
WORKSPACE_DIR="${AI_WORKSPACE_DIR:-$PWD}"
CONTAINER_WORKDIR="/workspace"

info() { printf '%s\n' "[info] $*"; }
ok()   { printf '%s\n' "[ok] $*"; }
err()  { printf '%s\n' "[err] $*" >&2; }

usage() {
  cat <<EOF
AI Sandbox Docker wrapper

Usage:
  $(basename "$0") build
  $(basename "$0") version
  $(basename "$0") serve
  $(basename "$0") stop

Codex:
  $(basename "$0") login
  $(basename "$0") login-api-key
  $(basename "$0") status
  $(basename "$0") run [codex-exec-args...] <prompt>
  $(basename "$0") tui [codex-args...]

Claude Code:
  $(basename "$0") claude-run [claude-args...] <prompt>
  $(basename "$0") claude-tui [claude-args...]
  $(basename "$0") claude-shell

Codex shell:
  $(basename "$0") codex-shell

Shell env overrides:
  AI_IMAGE, AI_ENV_FILE, AI_CODEX_HOME, AI_CLAUDE_HOME
  AI_SERVICE_NAME, AI_SERVICE_PORT, AI_WORKSPACE_DIR
EOF
}

require_env_file() {
  if [[ ! -f "$ENV_FILE" ]]; then
    err "Missing env file: $ENV_FILE"
    echo "Copy .env.example to .env and fill in your keys."
    return 1
  fi
}

# Sets DOCKER_ARGS to common docker run flags for the given provider.
#   provider     — codex | claude
#   with_workspace — yes | no  (mount WORKSPACE_DIR as /workspace)
prepare_docker() {
  local provider="${1:-codex}"
  local with_workspace="${2:-no}"

  DOCKER_ARGS=()

  if [[ -f "$ENV_FILE" ]]; then
    DOCKER_ARGS+=(--env-file "$ENV_FILE")
  fi

  DOCKER_ARGS+=(--user "$HOST_UID:$HOST_GID")

  if [[ "$provider" == "claude" ]]; then
    mkdir -p "$CLAUDE_HOME_DIR"
    DOCKER_ARGS+=(-e CLAUDE_CONFIG_DIR=/claude-home)
    DOCKER_ARGS+=(-v "$CLAUDE_HOME_DIR:/claude-home")
  else
    mkdir -p "$CODEX_HOME_DIR"
    DOCKER_ARGS+=(-e CODEX_HOME=/codex-home)
    DOCKER_ARGS+=(-v "$CODEX_HOME_DIR:/codex-home")
  fi

  if [[ "$with_workspace" == "yes" ]]; then
    DOCKER_ARGS+=(-v "$WORKSPACE_DIR:$CONTAINER_WORKDIR")
    DOCKER_ARGS+=(-w "$CONTAINER_WORKDIR")
  fi
}

has_flag() {
  local target="$1"; shift
  local arg
  for arg in "$@"; do
    [[ "$arg" == "$target" || "$arg" == "$target="* ]] && return 0
  done
  return 1
}

cmd_build() {
  info "Building $IMAGE_NAME..."
  docker build -f "$BASE_DIR/Dockerfile" -t "$IMAGE_NAME" "$BASE_DIR"
  ok "Build complete."
}

cmd_version() {
  docker run --rm "$IMAGE_NAME" codex --version
}

cmd_login() {
  prepare_docker codex
  info "Starting Codex login using device auth..."
  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" codex login --device-auth
}

cmd_login_api_key() {
  require_env_file || return 1
  prepare_docker codex
  info "Logging into Codex using OPENAI_API_KEY from $ENV_FILE..."
  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" \
    sh -lc 'printenv OPENAI_API_KEY | codex login --with-api-key'
}

cmd_status() {
  prepare_docker codex
  docker run --rm "${DOCKER_ARGS[@]}" "$IMAGE_NAME" codex login status
}

cmd_serve() {
  prepare_docker codex
  info "Starting AI sandbox service on http://127.0.0.1:$SERVICE_PORT ..."
  docker rm -f "$SERVICE_NAME" >/dev/null 2>&1 || true
  docker run -d \
    --name "$SERVICE_NAME" \
    --restart unless-stopped \
    "${DOCKER_ARGS[@]}" \
    -e CODEX_SERVICE_PORT="$SERVICE_PORT" \
    -e CODEX_SERVICE_HOST_ROOT=/host \
    -v /:/host \
    -p "$SERVICE_PORT:$SERVICE_PORT" \
    "$IMAGE_NAME" \
    node /opt/codex-docker/codex_service.js >/dev/null
  ok "Service started."
}

cmd_stop() {
  docker rm -f "$SERVICE_NAME" >/dev/null 2>&1 || true
  ok "Service stopped."
}

cmd_run() {
  if [[ $# -eq 0 ]]; then
    err "Missing prompt or codex exec args."
    return 1
  fi

  prepare_docker codex yes

  local extra_args=()
  has_flag --skip-git-repo-check "$@" || extra_args+=(--skip-git-repo-check)
  has_flag --sandbox "$@" || has_flag --yolo "$@" || has_flag --dangerously-bypass-approvals-and-sandbox "$@" \
    || extra_args+=(--sandbox workspace-write)

  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" \
    codex exec "${extra_args[@]}" "$@"
}

cmd_tui() {
  prepare_docker codex yes
  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" codex "$@"
}

cmd_claude_run() {
  if [[ $# -eq 0 ]]; then
    err "Missing prompt."
    return 1
  fi
  prepare_docker claude yes
  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" claude --print "$@"
}

cmd_claude_tui() {
  prepare_docker claude yes
  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" claude "$@"
}

cmd_claude_shell() {
  prepare_docker claude yes
  info "Opening shell in Claude container (changes to /claude-home persist)..."
  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" bash
}

cmd_codex_shell() {
  prepare_docker codex yes
  info "Opening shell in Codex container (changes to /codex-home persist)..."
  docker run --rm -it "${DOCKER_ARGS[@]}" "$IMAGE_NAME" bash
}

main() {
  local cmd="${1:-help}"
  shift || true

  case "$cmd" in
    build)         cmd_build "$@" ;;
    version)       cmd_version "$@" ;;
    login)         cmd_login "$@" ;;
    login-api-key) cmd_login_api_key "$@" ;;
    status)        cmd_status "$@" ;;
    serve)         cmd_serve "$@" ;;
    stop)          cmd_stop "$@" ;;
    run|exec)      cmd_run "$@" ;;
    tui)           cmd_tui "$@" ;;
    claude-run)    cmd_claude_run "$@" ;;
    claude-tui)    cmd_claude_tui "$@" ;;
    claude-shell)  cmd_claude_shell "$@" ;;
    codex-shell)   cmd_codex_shell "$@" ;;
    help|-h|--help) usage ;;
    *)
      err "Unknown command: $cmd"
      echo
      usage
      return 1
      ;;
  esac
}

main "$@"
