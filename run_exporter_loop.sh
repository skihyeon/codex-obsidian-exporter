#!/bin/zsh
set -euo pipefail

EXPORTER_DIR="/Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter"
VAULT_ROOT="/Users/seokihyeon/Documents/Obsidian Vault"
STATE_PATH="/tmp/codex-obsidian-exporter-state.json"
SLEEP_SECONDS=45
WRITER_MODE="${CODEX_EXPORTER_WRITER_MODE:-filesystem}"
OBSIDIAN_API_URL="${CODEX_OBSIDIAN_REST_API_URL:-https://127.0.0.1:27124}"
OBSIDIAN_API_INSECURE="${CODEX_OBSIDIAN_REST_API_INSECURE:-1}"

cd "$EXPORTER_DIR"

while true; do
  args=(
    --once
    --vault-root "$VAULT_ROOT"
    --write-raw-archive
    --days-back 3
    --idle-seconds 180
    --state-path "$STATE_PATH"
    --writer-mode "$WRITER_MODE"
  )
  if [[ "$WRITER_MODE" == "obsidian-rest-api" ]]; then
    args+=(--obsidian-rest-api-url "$OBSIDIAN_API_URL")
    if [[ "$OBSIDIAN_API_INSECURE" == "1" ]]; then
      args+=(--obsidian-rest-api-insecure)
    fi
  fi
  /usr/bin/python3 "$EXPORTER_DIR/exporter.py" \
    "${args[@]}" \
    >> /tmp/codex-obsidian-exporter.stdout.log 2>> /tmp/codex-obsidian-exporter.stderr.log || true
  sleep "$SLEEP_SECONDS"
done
