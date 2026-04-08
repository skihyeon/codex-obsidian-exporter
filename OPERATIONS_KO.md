# Codex Obsidian Exporter 운영 문서

## 목적

이 프로젝트는 Codex CLI 세션을 장기 자산으로 남기기 위한 exporter다.

현재 운영 원칙:

- `digest`는 Obsidian vault 안에 저장한다
- `raw`는 Obsidian vault 밖 로컬 경로에 저장한다
- OpenClaw는 `digest-first`, `raw-fallback`으로 읽는다

## 현재 저장 구조

### Digest

Obsidian vault 안에 저장:

- `/Users/seokihyeon/Documents/Obsidian Vault/Inbox/Codex/`

digest note 타입:

- `type: codex_session_digest`

digest note 목적:

- 프로젝트 / 주제 / 목적 / 제약 / 결과를 요약
- OpenClaw가 바로 ingestion 할 수 있는 semantic envelope 제공

### Raw

Obsidian vault 밖 로컬 경로에 저장:

- `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/raw_archive/`

raw note 타입:

- `type: codex_session_raw`

raw note 목적:

- 증거 보존
- turn-preserving transcript 저장
- OpenClaw가 digest만으로 부족할 때만 fallback 참조

중요:

- raw는 더 이상 Obsidian vault 안에 저장하지 않는다
- Obsidian Sync / Remotely Save 부담을 줄이기 위한 결정이다

## digest 안의 raw 참조

digest frontmatter의 `raw_note`는 이제 위키링크가 아니라 외부 절대경로를 가진다.

예:

```yaml
raw_note: "/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/raw_archive/2026-03-13-0949-session-....md"
```

즉 raw는 Obsidian graph 노드가 아니라 external evidence file이다.

## 런타임 파일 위치

런타임 디렉터리:

- `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/`

주요 파일:

- exporter runtime:
  - `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/exporter.py`
- raw 저장 경로:
  - `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/raw_archive/`
- env 설정:
  - `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/rest_api.env`
- 상태 파일:
  - `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/state.json`
- launch wrapper:
  - `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/run_exporter_via_rest_api.sh`
- raw chunk manifest:
  - `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/raw_chunks_manifest.json`

로그:

- stdout:
  - `/Users/seokihyeon/Library/Logs/CodexObsidianExporter/stdout.log`
- stderr:
  - `/Users/seokihyeon/Library/Logs/CodexObsidianExporter/stderr.log`

## 자동 실행

자동 실행은 `launchd`로 관리한다.

launch agent:

- `/Users/seokihyeon/Library/LaunchAgents/com.seokihyeon.codex-obsidian-exporter.plist`

역할:

- 매일 밤 `00:00`에 exporter wrapper 실행
- Obsidian Local REST API가 살아 있으면 digest를 Obsidian에 씀
- raw는 로컬 filesystem에 저장

## 현재 env 설정

현재 핵심 설정은 다음과 같다.

- `OBSIDIAN_REST_API_KEY`
- `CODEX_OBSIDIAN_REST_API_URL='http://127.0.0.1:27123'`
- `CODEX_EXPORTER_WRITE_RAW_ARCHIVE='1'`
- `CODEX_EXPORTER_RAW_ARCHIVE_DIR='raw_archive'`
- `CODEX_EXPORTER_RAW_FILESYSTEM_ROOT='/Users/seokihyeon/Library/Application Support/CodexObsidianExporter'`

즉:

- digest는 REST API를 통해 vault에 저장
- raw는 `raw_archive/`에 저장

## 의존 요소

Obsidian 측 필수 요소:

- Obsidian 실행 중일 것
- `Local REST API` 플러그인 활성화
- API endpoint 응답 가능할 것

기본 확인:

```bash
curl -sS http://127.0.0.1:27123/
```

## 운영 중 확인 포인트

### digest가 정상 저장되는지

확인 경로:

- `/Users/seokihyeon/Documents/Obsidian Vault/Inbox/Codex/`

### raw가 정상 저장되는지

확인 경로:

- `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/raw_archive/`

### 자동 exporter가 살아 있는지

```bash
launchctl print gui/$(id -u)/com.seokihyeon.codex-obsidian-exporter
```

현재 의도된 스케줄:

- 매일 `00:00`
- 부팅 즉시 실행은 하지 않음

### 최근 실행 로그

```bash
tail -n 50 '/Users/seokihyeon/Library/Logs/CodexObsidianExporter/stdout.log'
tail -n 50 '/Users/seokihyeon/Library/Logs/CodexObsidianExporter/stderr.log'
```

## OpenClaw 기준 해석

OpenClaw는 다음 규칙을 따른다.

- digest-first
- raw-fallback
- digest note를 장기 지식 그래프의 입력으로 사용
- raw는 evidence only

즉 OpenClaw는 raw를 기본 입력으로 삼지 않는다.

## 중요한 배경 결정

왜 raw를 vault 밖으로 뺐는가:

- Obsidian이 raw까지 감당하면 렌더링과 sync가 무거워짐
- Remotely Save / 동기화에서 write 폭탄이 발생함
- raw는 graph보다 evidence 성격이 강함

따라서:

- digest만 vault 안에 남긴다
- raw는 외부 경로에 저장한다

## 문제 발생 시 우선 순위

1. Obsidian UI 문제 발생:
   - raw를 vault 안으로 다시 넣지 말 것
   - Local REST API와 plugin 상태 먼저 확인

2. sync 문제 발생:
   - raw는 sync 대상이 아니어야 함
   - digest만 sync 대상으로 유지

3. exporter 문제 발생:
   - `rest_api.env`
   - `stdout.log`
   - `stderr.log`
   - `launchctl print ...`
   순으로 확인

## 운영 원칙 요약

- workspace 루트에 운영 문서를 두지 않는다
- 이 exporter 프로젝트 안에서 관리한다
- digest는 Obsidian
- raw는 외부 로컬 저장소
- OpenClaw는 digest 위주로 지식 노드화
