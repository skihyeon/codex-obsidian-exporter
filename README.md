# Codex Obsidian Exporter

`Codex CLI` 세션 로그를 읽어 Obsidian vault에 `digest + raw` note를 자동 생성한다.

## What It Does

- `~/.codex/sessions/**/*.jsonl`를 스캔한다.
- 세션이 바뀌면 OpenClaw가 읽기 좋은 `digest` note를 생성하거나 갱신한다.
- 세션이 일정 시간 idle이면 `status: complete`로 승격한다.
- 옵션으로 증거 보존용 `raw` archive note도 쓴다.

## Why This Exists

현재 토폴로지에서는 Codex PC와 OpenClaw PC가 분리되어 있고, 공통 표면은 Obsidian Sync vault뿐이다.

따라서 이 exporter의 역할은:

`Codex local logs -> Obsidian Inbox`

OpenClaw의 역할은:

`Obsidian Inbox -> structured graph notes`

## Usage

One-shot scan:

```bash
python3 /Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/exporter.py \
  --once \
  --vault-root "/ABSOLUTE/PATH/TO/YOUR/VAULT" \
  --write-raw-archive
```

Recommended for `Documents`-based vaults:

Use Obsidian's `Local REST API` plugin so the exporter writes through Obsidian instead of touching the vault files directly.

Setup:

1. Install and enable `Local REST API` in Obsidian.
2. Copy the plugin API key from `Settings -> Local REST API`.
3. Export it in your shell:

```bash
export OBSIDIAN_REST_API_KEY='YOUR_API_KEY'
```

Then run:

```bash
python3 /Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/exporter.py \
  --once \
  --writer-mode obsidian-rest-api \
  --obsidian-rest-api-url https://127.0.0.1:27124 \
  --obsidian-rest-api-insecure \
  --write-raw-archive
```

This uses the official local API endpoints described in the plugin README:

- `Authorization: Bearer <api-key>`
- `GET/PUT /vault/{path}`
- self-signed local HTTPS on `127.0.0.1:27124`

Watch mode:

```bash
python3 /Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/exporter.py \
  --vault-root "/ABSOLUTE/PATH/TO/YOUR/VAULT" \
  --write-raw-archive
```

Recommended flags:

- `--days-back 3`
- `--idle-seconds 180`
- `--write-raw-archive`
- `--writer-mode obsidian-rest-api` for `Documents` vaults
- `--obsidian-rest-api-insecure` unless you explicitly trust the plugin certificate

## Output Paths

Inside the vault:

- `Inbox/Codex/YYYY-MM-DD-HHmm-session-<session_id>.md`
- `Archive/Codex Raw/YYYY-MM-DD-HHmm-session-<session_id>.md`

Digest notes are intended for OpenClaw ingestion.

Raw notes are intended for human audit and evidence lookup.

## Note Design

The exporter now separates:

- `digest`: semantic envelope for machine understanding
- `raw`: detailed transcript evidence

Digest frontmatter includes:

- `project_id`
- `project_label`
- `topic_ids`
- `task_kind`
- `session_scope`
- `why_this_session`
- `desired_outcome`
- `primary_repo`
- `repos_touched`
- `constraints`
- `external_systems`
- `execution_evidence`
- `raw_note`

Digest sections include:

- `Context`
- `User Goal`
- `Why Now`
- `Session Scope`
- `Constraints & Assumptions`
- `External Systems`
- `Outcome Summary`
- `Key Outcomes`
- `Decisions`
- `Experiments`
- `Execution Evidence`
- `Recent Commands`
- `Open Questions`
- `Next Actions`

This is designed so OpenClaw can understand:

- what project the session belongs to
- what topics it relates to
- why the session happened
- what constraints shaped the work
- which external systems were involved
- what concrete execution evidence exists
- what changed or was decided

## Launchd Recommendation

상시 프로세스보다 `launchd + --once` 주기 실행이 더 단순하고 안정적이다.

Example:

```bash
cp /Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/com.seokihyeon.codex-obsidian-exporter.plist.example \
  ~/Library/LaunchAgents/com.seokihyeon.codex-obsidian-exporter.plist
```

그 다음 plist 안의 placeholder를 실제 경로로 바꾼다.

Load:

```bash
launchctl unload ~/Library/LaunchAgents/com.seokihyeon.codex-obsidian-exporter.plist 2>/dev/null || true
launchctl load ~/Library/LaunchAgents/com.seokihyeon.codex-obsidian-exporter.plist
```

Ready-made plist for this machine:

- `/Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/com.seokihyeon.codex-obsidian-exporter.plist`

This file already points at:

- vault root: `/Users/seokihyeon/Documents/Obsidian Vault`
- runtime script: `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/exporter.py`
- state path: `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/state.json`
- logs: `/Users/seokihyeon/Library/Logs/CodexObsidianExporter/`
- poll interval: `45s`

Recommended reboot-safe install:

1. Copy `exporter.py` into `~/Library/Application Support/CodexObsidianExporter/`
2. Copy the plist into `~/Library/LaunchAgents/`
3. Load the agent with `launchctl`
4. Verify the log files under `~/Library/Logs/CodexObsidianExporter/`

## Tmux Fallback

macOS privacy settings can block `launchd` from opening scripts under `Desktop` or writing into `Documents`.

If that happens, use the tmux runner instead:

```bash
tmux new-session -d -s codex-obsidian-exporter '/Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/run_exporter_loop.sh'
```

Check logs:

```bash
tail -n 100 /tmp/codex-obsidian-exporter.stdout.log
tail -n 100 /tmp/codex-obsidian-exporter.stderr.log
```

Stop it:

```bash
tmux kill-session -t codex-obsidian-exporter
```

## App Bundle Mode

`launchd`와 시스템 Python 권한이 번거로우면, `Codex Obsidian Exporter.app`를 만들어서 다음 두 군데에 추가하면 된다.

- `전체 디스크 접근 권한`
- `로그인 항목`

Build:

```bash
/Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/build_app.sh
```

Built app path:

- `/Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/build/Codex Obsidian Exporter.app`

The app is a background-only stay-open AppleScript app. It runs the exporter every `45s`.

Local logic test from Terminal:

```bash
open -a '/Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/build/Codex Obsidian Exporter.app' --args --run-once
```

Runtime files written by the app:

- `~/Library/Application Support/CodexObsidianExporter/state.json`
- `~/Library/Logs/CodexObsidianExporter/launcher.log`
- `~/Library/Logs/CodexObsidianExporter/stdout.log`
- `~/Library/Logs/CodexObsidianExporter/stderr.log`

## Notes

- note 생성은 stable filename을 사용하므로 세션 진행 중에는 같은 파일을 덮어쓴다.
- exporter는 민감 정보로 보이는 token/key/password 문자열을 간단히 마스킹한다.
- 고급 topic/decision/experiment 분해는 OpenClaw가 처리하도록 설계되어 있다.
- REST API writer mode is the recommended path when the vault lives under `~/Documents` and direct background file writes are blocked by macOS TCC.
