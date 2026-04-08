#!/bin/zsh
set -euo pipefail

EXPORTER_HOME="/Users/seokihyeon/Library/Application Support/CodexObsidianExporter"
EXPORTER="$EXPORTER_HOME/exporter.py"
ENV_FILE="$EXPORTER_HOME/rest_api.env"
STATE_PATH="$EXPORTER_HOME/state.json"
LOG_DIR="/Users/seokihyeon/Library/Logs/CodexObsidianExporter"

mkdir -p "$EXPORTER_HOME" "$LOG_DIR"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

API_URL="${CODEX_OBSIDIAN_REST_API_URL:-https://127.0.0.1:27124}"
HEALTH_URL="${CODEX_OBSIDIAN_REST_API_URL:-https://127.0.0.1:27124}/"
WRITE_RAW_ARCHIVE="${CODEX_EXPORTER_WRITE_RAW_ARCHIVE:-1}"
RAW_ARCHIVE_DIR="${CODEX_EXPORTER_RAW_ARCHIVE_DIR:-Archive/Codex Raw}"
RAW_FILESYSTEM_ROOT="${CODEX_EXPORTER_RAW_FILESYSTEM_ROOT:-}"

if ! /usr/bin/curl -k -sS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
  exit 0
fi

args=(
  --once
  --writer-mode obsidian-rest-api
  --obsidian-rest-api-url "$API_URL"
  --obsidian-rest-api-insecure
  --days-back 3
  --idle-seconds 180
  --state-path "$STATE_PATH"
  --raw-archive-dir "$RAW_ARCHIVE_DIR"
)
if [[ -n "$RAW_FILESYSTEM_ROOT" ]]; then
  args+=(--raw-filesystem-root "$RAW_FILESYSTEM_ROOT")
fi
if [[ "$WRITE_RAW_ARCHIVE" == "1" ]]; then
  args+=(--write-raw-archive)
fi

/usr/bin/python3 "$EXPORTER" "${args[@]}"
