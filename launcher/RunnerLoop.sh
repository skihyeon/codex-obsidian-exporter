#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
EXPORTER="$SCRIPT_DIR/exporter.py"

VAULT_ROOT="${CODEX_EXPORTER_VAULT_ROOT:-/Users/seokihyeon/Documents/Obsidian Vault}"
APP_SUPPORT_DIR="${CODEX_EXPORTER_APP_SUPPORT_DIR:-$HOME/Library/Application Support/CodexObsidianExporter}"
LOGS_DIR="${CODEX_EXPORTER_LOGS_DIR:-$HOME/Library/Logs/CodexObsidianExporter}"
STATE_PATH="${CODEX_EXPORTER_STATE_PATH:-$APP_SUPPORT_DIR/state.json}"
POLL_SECONDS="${CODEX_EXPORTER_POLL_SECONDS:-45}"
DAYS_BACK="${CODEX_EXPORTER_DAYS_BACK:-3}"
IDLE_SECONDS="${CODEX_EXPORTER_IDLE_SECONDS:-180}"
WRITER_MODE="${CODEX_EXPORTER_WRITER_MODE:-filesystem}"
OBSIDIAN_API_URL="${CODEX_OBSIDIAN_REST_API_URL:-https://127.0.0.1:27124}"
OBSIDIAN_API_INSECURE="${CODEX_OBSIDIAN_REST_API_INSECURE:-1}"
LOCK_DIR="$APP_SUPPORT_DIR/worker.lock"
PID_FILE="$APP_SUPPORT_DIR/worker.pid"

mkdir -p "$APP_SUPPORT_DIR" "$LOGS_DIR"

log() {
  printf '[%s] %s\n' "$(/bin/date -u '+%Y-%m-%dT%H:%M:%SZ')" "$1" >> "$LOGS_DIR/launcher.log"
}

run_once() {
  log "starting export"
  args=(
    --once
    --vault-root "$VAULT_ROOT"
    --write-raw-archive
    --days-back "$DAYS_BACK"
    --idle-seconds "$IDLE_SECONDS"
    --state-path "$STATE_PATH"
    --writer-mode "$WRITER_MODE"
  )
  if [[ "$WRITER_MODE" == "obsidian-rest-api" ]]; then
    args+=(--obsidian-rest-api-url "$OBSIDIAN_API_URL")
    if [[ "$OBSIDIAN_API_INSECURE" == "1" ]]; then
      args+=(--obsidian-rest-api-insecure)
    fi
  fi
  if /usr/bin/python3 "$EXPORTER" \
    "${args[@]}" >> "$LOGS_DIR/stdout.log" 2>> "$LOGS_DIR/stderr.log"; then
    log "export finished exit=0"
  else
    exit_code=$?
    log "export finished exit=$exit_code"
  fi
}

cleanup() {
  rm -f "$PID_FILE"
  rmdir "$LOCK_DIR" 2>/dev/null || true
}

if [[ "${1:-}" == "--run-once" ]]; then
  run_once
  exit 0
fi

if [[ "${1:-}" == "--worker" ]]; then
  if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    log "worker already running"
    exit 0
  fi
  trap cleanup EXIT INT TERM
  echo $$ > "$PID_FILE"
  log "worker started pid=$$"
  run_once
  while true; do
    sleep "$POLL_SECONDS"
    run_once
  done
fi

if [[ -f "$PID_FILE" ]]; then
  existing_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "$existing_pid" ]] && kill -0 "$existing_pid" 2>/dev/null; then
    log "worker already active pid=$existing_pid"
    exit 0
  fi
fi

nohup "$0" --worker >/dev/null 2>&1 &
exit 0
