#!/usr/bin/env bash

set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CALLER_PWD="${CODEX_DOCKER_WORKSPACE_DIR:-$PWD}"
HOST_UID="$(id -u)"
HOST_GID="$(id -g)"

IMAGE_NAME="${CODEX_DOCKER_IMAGE:-codex-cli-local:latest}"
ENV_FILE="${CODEX_DOCKER_ENV_FILE:-$BASE_DIR/.env.codex}"
CODEX_HOME_DIR="${CODEX_DOCKER_HOME_DIR:-$BASE_DIR/.codex-home}"
SERVICE_NAME="${CODEX_DOCKER_SERVICE_NAME:-codex-cli-local-service}"
SERVICE_PORT="${CODEX_DOCKER_PORT:-8765}"
WORKSPACE_DIR="$CALLER_PWD"
CONTAINER_WORKDIR="/workspace"

info() { printf '%s\n' "[info] $*"; }
ok() { printf '%s\n' "[ok] $*"; }
err() { printf '%s\n' "[err] $*" >&2; }

usage() {
  cat <<EOF
Codex Docker wrapper

Usage:
  ./codex-docker/codex-docker.sh build
  ./codex-docker/codex-docker.sh version
  ./codex-docker/codex-docker.sh login
  ./codex-docker/codex-docker.sh login-api-key
  ./codex-docker/codex-docker.sh status
  ./codex-docker/codex-docker.sh serve
  ./codex-docker/codex-docker.sh stop
  ./codex-docker/codex-docker.sh run [codex-exec-args...] <prompt>
  ./codex-docker/codex-docker.sh tui [codex-args...]
EOF
}

require_env_file() {
  if [[ ! -f "$ENV_FILE" ]]; then
    err "Missing env file: $ENV_FILE"
    echo "Create it with:"
    echo "  OPENAI_API_KEY=sk-..."
    echo "  CODEX_HOME=/root/.codex"
    return 1
  fi
}

collect_env_args() {
  ENV_ARGS=()
  if [[ -f "$ENV_FILE" ]]; then
    ENV_ARGS=(--env-file "$ENV_FILE")
  fi
}

ensure_codex_home() {
  mkdir -p "$CODEX_HOME_DIR"
}

has_sandbox_flag() {
  local arg
  for arg in "$@"; do
    case "$arg" in
      --sandbox|--sandbox=*|--yolo|--dangerously-bypass-approvals-and-sandbox)
        return 0
        ;;
    esac
  done
  return 1
}

has_repo_check_flag() {
  local arg
  for arg in "$@"; do
    case "$arg" in
      --skip-git-repo-check)
        return 0
        ;;
    esac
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
  collect_env_args
  ensure_codex_home
  info "Starting Codex login using device auth..."
  docker run --rm -it \
    "${ENV_ARGS[@]}" \
    --user "$HOST_UID:$HOST_GID" \
    -e CODEX_HOME=/codex-home \
    -v "$CODEX_HOME_DIR:/codex-home" \
    "$IMAGE_NAME" \
    codex login --device-auth
}

cmd_login_api_key() {
  require_env_file || return 1
  collect_env_args
  ensure_codex_home
  info "Logging into Codex using OPENAI_API_KEY from $ENV_FILE..."
  docker run --rm -it \
    "${ENV_ARGS[@]}" \
    --user "$HOST_UID:$HOST_GID" \
    -e CODEX_HOME=/codex-home \
    -v "$CODEX_HOME_DIR:/codex-home" \
    "$IMAGE_NAME" \
    sh -lc 'printenv OPENAI_API_KEY | codex login --with-api-key'
}

cmd_status() {
  collect_env_args
  ensure_codex_home
  docker run --rm \
    "${ENV_ARGS[@]}" \
    --user "$HOST_UID:$HOST_GID" \
    -e CODEX_HOME=/codex-home \
    -v "$CODEX_HOME_DIR:/codex-home" \
    "$IMAGE_NAME" \
    codex login status
}

cmd_serve() {
  collect_env_args
  ensure_codex_home
  info "Starting local Codex service on http://127.0.0.1:$SERVICE_PORT ..."
  docker rm -f "$SERVICE_NAME" >/dev/null 2>&1 || true
  docker run -d \
    --name "$SERVICE_NAME" \
    --restart unless-stopped \
    "${ENV_ARGS[@]}" \
    --user "$HOST_UID:$HOST_GID" \
    -e CODEX_HOME=/codex-home \
    -e CODEX_SERVICE_PORT=8765 \
    -e CODEX_SERVICE_HOST_ROOT=/host \
    -v "$CODEX_HOME_DIR:/codex-home" \
    -v /:/host \
    -p "$SERVICE_PORT:8765" \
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

  collect_env_args
  ensure_codex_home

  local extra_args=()
  if ! has_repo_check_flag "$@"; then
    extra_args+=(--skip-git-repo-check)
  fi
  if ! has_sandbox_flag "$@"; then
    extra_args+=(--sandbox workspace-write)
  fi

  docker run --rm -it \
    "${ENV_ARGS[@]}" \
    --user "$HOST_UID:$HOST_GID" \
    -e CODEX_HOME=/codex-home \
    -v "$WORKSPACE_DIR:$CONTAINER_WORKDIR" \
    -v "$CODEX_HOME_DIR:/codex-home" \
    -w "$CONTAINER_WORKDIR" \
    "$IMAGE_NAME" \
    codex exec "${extra_args[@]}" "$@"
}

cmd_tui() {
  collect_env_args
  ensure_codex_home
  docker run --rm -it \
    "${ENV_ARGS[@]}" \
    --user "$HOST_UID:$HOST_GID" \
    -e CODEX_HOME=/codex-home \
    -v "$WORKSPACE_DIR:$CONTAINER_WORKDIR" \
    -v "$CODEX_HOME_DIR:/codex-home" \
    -w "$CONTAINER_WORKDIR" \
    "$IMAGE_NAME" \
    codex "$@"
}

main() {
  local cmd="${1:-help}"
  shift || true

  case "$cmd" in
    build) cmd_build "$@" ;;
    version) cmd_version "$@" ;;
    login) cmd_login "$@" ;;
    login-api-key) cmd_login_api_key "$@" ;;
    status) cmd_status "$@" ;;
    serve) cmd_serve "$@" ;;
    stop) cmd_stop "$@" ;;
    run|exec) cmd_run "$@" ;;
    tui) cmd_tui "$@" ;;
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
