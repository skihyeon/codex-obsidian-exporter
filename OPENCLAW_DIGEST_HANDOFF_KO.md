# OpenClaw Digest 인계 문서

이 문서는 현재 구조에서 OpenClaw가 `digest`를 기준으로 무엇을 해야 하는지 정리한 최종 지침이다.

## 1. 현재 전제

현재 Codex exporter는 다음처럼 동작한다.

- `digest`는 Obsidian vault 안에 저장
- `raw`는 Obsidian vault 밖 로컬 경로에 저장

즉 OpenClaw의 기본 입력은 `digest`이며, raw는 기본 입력이 아니다.

### digest 위치

- `/Users/seokihyeon/Documents/Obsidian Vault/Inbox/Codex/`

### raw 위치

- `/Users/seokihyeon/Library/Application Support/CodexObsidianExporter/raw_archive/`

중요:

- OpenClaw는 원본 Codex JSONL를 읽지 않는다
- OpenClaw는 digest note를 먼저 읽는다
- raw는 정말 필요할 때만 외부 증거 파일로 참조한다

## 2. OpenClaw의 핵심 역할

OpenClaw는 digest를 읽어서 장기 지식 노드로 변환해야 한다.

즉 해야 할 일은:

1. digest note 읽기
2. 세션의 의미 추출
3. 장기 노드 생성 또는 갱신
4. 노드 간 링크 생성
5. Obsidian graph에서 탐색 가능한 구조 만들기

## 3. digest note에서 읽어야 하는 것

### frontmatter

중요 필드:

- `project_id`
- `project_label`
- `topic_ids`
- `task_kind`
- `session_scope`
- `why_this_session`
- `desired_outcome`
- `primary_repo`
- `repos_touched`
- `external_systems`
- `constraints`
- `execution_evidence`
- `raw_note`

### 본문 섹션

중요 섹션:

- `Context`
- `User Goal`
- `Why Now`
- `Session Scope`
- `Constraints & Assumptions`
- `External Systems`
- `Outcome Summary`
- `Structured Facts`
- `Key Outcomes`
- `Decisions`
- `Experiments`
- `Open Questions`
- `Next Actions`
- `Execution Evidence`
- `Recent Commands`
- `Repositories`

## 4. 가장 중요한 섹션

### Structured Facts

OpenClaw는 우선 이 섹션을 읽어야 한다.

이 안에는 node 후보가 들어 있다.

- `Decision Candidates`
- `Experiment Candidates`
- `Question Candidates`
- `Artifact Candidates`
- `Action Candidates`

즉 OpenClaw는 긴 자유서술을 다시 해석하기 전에,
이 후보 리스트를 먼저 사용해서 노드 생성 후보를 잡아야 한다.

### 보조 섹션

Structured Facts가 충분하지 않으면 다음을 본다.

- `Outcome Summary`
- `Key Outcomes`
- `Decisions`
- `Experiments`
- `Open Questions`
- `Next Actions`

## 5. OpenClaw가 만들어야 하는 노드

최소 노드 종류:

- `Projects/<project-id>.md`
- `Topics/<topic-id>.md`
- `Decisions/<decision-slug>.md`
- `Experiments/<experiment-slug>.md`
- `Questions/<question-slug>.md`
- `Indexes/<project-id>-moc.md`

## 6. 기본 처리 순서

OpenClaw는 아래 순서로 처리한다.

1. `Inbox/Codex/`에서 새 digest note 탐지
2. frontmatter 파싱
3. `Structured Facts` 파싱
4. project/topic 판정
5. decision/experiment/question 후보 판정
6. 기존 노드와 dedupe
7. 새 노드 생성 또는 기존 노드 갱신
8. 링크 생성
9. source session backlink 기록

## 7. 노드화 규칙

### Project

- `project_id`는 강한 힌트다
- 하지만 절대값은 아니다
- `primary_repo`와 `repos_touched`를 함께 봐야 한다

### Topic

- `topic_ids`를 우선 사용
- `topic_ids`가 빈약하거나 `general` 성격이면 `Outcome Summary`, `Key Outcomes`, `Artifact Candidates`에서 보강

### Decision

- `Decision Candidates` 우선
- 없으면 `Decisions` 섹션
- 그래도 없으면 `Key Outcomes` / `Outcome Summary`에서 선택 문장 추출

### Experiment

- `Experiment Candidates` 우선
- 없으면 `Experiments` 섹션
- 그래도 없으면 `Execution Evidence`와 `Recent Commands`에서 보강

### Question

- `Question Candidates` 우선
- 없으면 `Open Questions`
- 그래도 없으면 `Next Actions`와 `Outcome Summary`에서 unresolved issue 추출

## 8. 링크 규칙

세션은 허브가 아니라 출처다.

기본 링크:

- `Session -> Project`
- `Session -> Topic`
- `Session -> Decision`
- `Session -> Experiment`
- `Session -> Question`

장기 노드 링크:

- `Project -> Topics`
- `Project -> Decisions`
- `Project -> Experiments`
- `Project -> Questions`
- `Topic -> Decisions`
- `Topic -> Experiments`
- `Topic -> Questions`

모든 장기 노드는 source digest session backlink를 유지해야 한다.

## 9. dedupe 규칙

### Project dedupe

- `project_id` 우선
- `primary_repo` 보조
- `repos_touched` 공통 경로 보조

### Topic dedupe

- 같은 의미의 주제는 병합
- 긴 문장을 topic title로 쓰지 말 것

### Decision / Experiment / Question dedupe

- semantic identity 기준
- source session은 누적

## 10. 가장 중요한 주의점

브랜치/워크트리 이름을 프로젝트로 승격하지 말 것.

예:

- `refactor-*`
- `feat-*`
- `fix-*`
- `chore-*`
- `*-team`
- `*-worktree`

이런 값은 project가 아니라 workstream/topic 가능성이 높다.

프로젝트 판정 우선순위:

1. `primary_repo`
2. `repos_touched`
3. 마지막 fallback으로만 `project_id`

`workspace`는 기본적으로 진짜 project로 승격하지 말 것.

## 11. raw는 언제 보나

raw는 기본적으로 읽지 않는다.

raw를 열어도 되는 경우:

- digest가 지나치게 애매할 때
- 특정 decision / experiment / question의 출처를 정확히 복원해야 할 때
- sequence가 중요할 때

raw는 현재 turn-preserving 구조지만, 여전히 evidence 용도다.

## 12. OpenClaw가 하면 안 되는 것

- Codex JSONL 직접 읽기
- raw를 기본 ingestion surface로 사용
- raw 내용을 장기 노트에 그대로 복사
- 세션끼리 전부 직접 연결
- 파일 경로만 보고 topic 생성
- 세션마다 비슷한 노드를 새로 찍기

## 13. 첫 구현 슬라이스

OpenClaw의 첫 실전 구현은 이 정도면 충분하다.

1. 새 digest note 감지
2. `Projects/<project-id>.md` 생성/갱신
3. `Topics/<topic-id>.md` 생성/갱신
4. `Decision Candidates / Experiment Candidates / Question Candidates` 기반 노드 생성
5. source session backlink 생성
6. `Indexes/<project-id>-moc.md` 갱신

## 14. 완료 기준

완료로 볼 수 있는 최소 기준:

1. 새 digest가 들어오면 project note가 갱신된다
2. topic note가 project와 연결된다
3. structured facts에서 decision / experiment / question 중 최소 하나는 실제 노드화된다
4. source session으로 backlink가 남는다
5. raw를 기본적으로 읽지 않아도 된다

## 15. OpenClaw에 바로 보낼 지시문

```text
이 문서만 기준으로 작업해라:
/Users/seokihyeon/Desktop/Workspace/codex_obsidian_exporter/OPENCLAW_DIGEST_HANDOFF_KO.md

현재 구조:
- digest: /Users/seokihyeon/Documents/Obsidian Vault/Inbox/Codex/
- raw: /Users/seokihyeon/Library/Application Support/CodexObsidianExporter/raw_archive/

규칙:
- digest-first
- raw-fallback
- Codex JSONL 직접 읽지 말 것
- Structured Facts를 우선 사용해 노드 후보를 추출할 것
- Project / Topic / Decision / Experiment / Question 노드 생성
- source digest backlink 유지
- branch/worktree 이름을 project로 승격하지 말 것

우선 구현:
1. digest note 파싱
2. project/topic 노드 생성 및 갱신
3. structured facts 기반 decision/experiment/question 노드 생성
4. MOC 갱신
5. semantic dedupe 적용
```
