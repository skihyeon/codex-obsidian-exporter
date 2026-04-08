#!/usr/bin/env python3
"""Export Codex CLI session logs into an Obsidian inbox."""

from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterable
from collections import Counter


UTC = timezone.utc
DEFAULT_DAYS_BACK = 3
DEFAULT_IDLE_SECONDS = 180
DEFAULT_POLL_SECONDS = 30
MASK = "[REDACTED]"

SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgho_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}\b", re.IGNORECASE),
    re.compile(
        r"\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY|ACCESS_KEY)[A-Z0-9_]*)=([^\s]+)\b"
    ),
    re.compile(
        r"(?i)\b(api[_ -]?key|token|secret|password)\b\s*[:=]\s*([^\s][^\n]{4,})"
    ),
)

HEADING_BUCKETS = {
    "key_outcomes": ("outcome", "result", "핵심", "결과", "성과", "changes", "요약"),
    "decisions": ("decision", "결정"),
    "experiments": ("experiment", "실험", "검증", "test", "테스트"),
    "open_questions": ("question", "리스크", "open question", "미해결", "unknown"),
    "next_actions": ("next", "다음", "follow-up", "todo", "후속"),
}


@dataclass
class SessionSummary:
    session_id: str
    session_path: Path
    started_at: str
    updated_at: str
    cwd: str
    cli_version: str
    originator: str
    source: str
    user_messages: list[str]
    assistant_updates: list[str]
    assistant_finals: list[str]
    task_complete_count: int
    raw_task_complete_messages: list[str]
    referenced_paths: list[str]
    exec_commands: list[str]
    failed_commands: list[str]
    web_search_count: int
    turns: list[dict[str, object]]


@dataclass
class ExportTarget:
    relative_path: Path
    content: str


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export Codex CLI session logs into Obsidian inbox notes."
    )
    parser.add_argument(
        "--codex-home",
        default=str(Path.home() / ".codex"),
        help="Codex home directory. Default: ~/.codex",
    )
    parser.add_argument(
        "--claude-home",
        default=str(Path.home() / ".claude"),
        help="Claude Code home directory. Default: ~/.claude",
    )
    parser.add_argument(
        "--vault-root",
        default="",
        help="Root path of the Obsidian vault to write into. Required for filesystem mode.",
    )
    parser.add_argument(
        "--inbox-dir",
        default="Inbox/Codex",
        help="Inbox directory inside the vault.",
    )
    parser.add_argument(
        "--raw-archive-dir",
        default="Archive/Codex Raw",
        help="Raw archive directory inside the vault.",
    )
    parser.add_argument(
        "--raw-filesystem-root",
        default="",
        help="Optional filesystem root for raw notes. When set, raw notes are written outside the Obsidian vault.",
    )
    parser.add_argument(
        "--state-path",
        default="/tmp/codex-obsidian-exporter-state.json",
        help="Path to exporter state JSON.",
    )
    parser.add_argument(
        "--days-back",
        type=int,
        default=DEFAULT_DAYS_BACK,
        help="Only scan session files modified within this many days.",
    )
    parser.add_argument(
        "--idle-seconds",
        type=int,
        default=DEFAULT_IDLE_SECONDS,
        help="Mark a session complete after this many seconds without changes.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=int,
        default=DEFAULT_POLL_SECONDS,
        help="Polling interval for --watch mode.",
    )
    parser.add_argument(
        "--write-raw-archive",
        action="store_true",
        help="Write sanitized raw transcript notes after sessions become complete.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one scan and exit.",
    )
    parser.add_argument(
        "--writer-mode",
        choices=("filesystem", "obsidian-rest-api"),
        default="filesystem",
        help="Where to write exported notes.",
    )
    parser.add_argument(
        "--obsidian-rest-api-url",
        default="https://127.0.0.1:27124",
        help="Base URL for the Obsidian Local REST API plugin.",
    )
    parser.add_argument(
        "--obsidian-rest-api-key",
        default=None,
        help="API key for Obsidian Local REST API. If omitted, reads from --obsidian-rest-api-key-env.",
    )
    parser.add_argument(
        "--obsidian-rest-api-key-env",
        default="OBSIDIAN_REST_API_KEY",
        help="Environment variable containing the API key for Obsidian Local REST API.",
    )
    parser.add_argument(
        "--obsidian-rest-api-insecure",
        action="store_true",
        help="Disable TLS verification for the self-signed local Obsidian REST API certificate.",
    )
    parser.add_argument(
        "--obsidian-rest-api-cert",
        default=None,
        help="Optional certificate file path to trust for Obsidian Local REST API.",
    )
    return parser.parse_args(argv)


def iso_to_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def now_utc() -> datetime:
    return datetime.now(tz=UTC)


def load_state(state_path: Path) -> dict:
    if not state_path.exists():
        return {"sessions": {}}
    try:
        return json.loads(state_path.read_text())
    except (OSError, json.JSONDecodeError):
        return {"sessions": {}}


def save_state(state_path: Path, state: dict) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile("w", encoding="utf-8", dir=str(state_path.parent), delete=False)
    with tmp:
        json.dump(state, tmp, ensure_ascii=False, indent=2, sort_keys=True)
    Path(tmp.name).replace(state_path)


def sanitize_text(text: str | None) -> str:
    sanitized = text or ""
    for pattern in SECRET_PATTERNS:
        sanitized = pattern.sub(_mask_match, sanitized)
    sanitized = re.sub(r"\b[A-Za-z0-9_-]{48,}\b", MASK, sanitized)
    return sanitized.strip()


def _mask_match(match: re.Match[str]) -> str:
    groups = match.groups()
    if len(groups) >= 2 and groups[0]:
        return f"{groups[0]}={MASK}" if "=" in match.group(0) else f"{groups[0]}: {MASK}"
    return MASK


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def clip_text(text: str, limit: int) -> str:
    normalized = normalize_whitespace(text)
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3].rstrip() + "..."


def slugify(text: str, fallback: str = "unknown") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or fallback


def extract_paths(text: str) -> list[str]:
    return re.findall(r"/Users/[^\s)\]]+", text)


def stringify_command(command: object) -> str:
    if isinstance(command, list):
        return " ".join(str(part) for part in command)
    if isinstance(command, str):
        return command
    return ""


def resolve_gitdir_pointer(git_file: Path) -> Path | None:
    try:
        first_line = git_file.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError, UnicodeDecodeError):
        return None
    prefix = "gitdir:"
    if not first_line.lower().startswith(prefix):
        return None
    raw_target = first_line[len(prefix):].strip()
    target = Path(raw_target)
    if not target.is_absolute():
        target = (git_file.parent / target).resolve()
    return target


def canonical_repo_root_from_gitdir(gitdir: Path) -> Path | None:
    parts = gitdir.parts
    if gitdir.name == ".git":
        return gitdir.parent
    if ".git" in parts:
        idx = parts.index(".git")
        if idx == 0:
            return None
        return Path(*parts[:idx]).resolve()
    if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
        return gitdir.parent.parent.parent.resolve()
    return None


def discover_repo_root(path_like: str | Path | None) -> Path | None:
    if not path_like:
        return None
    path = Path(path_like).expanduser()
    current = path if path.exists() and path.is_dir() else path.parent
    for candidate in [current, *current.parents]:
        git_entry = candidate / ".git"
        if git_entry.is_dir():
            return candidate.resolve()
        if git_entry.is_file():
            gitdir = resolve_gitdir_pointer(git_entry)
            if gitdir is None:
                return candidate.resolve()
            canonical = canonical_repo_root_from_gitdir(gitdir)
            return canonical or candidate.resolve()
    return None


def extract_repo_name_hints(text: str) -> list[str]:
    hints: list[str] = []
    normalized = normalize_whitespace(text)
    patterns = [
        r"/Users/[^/\s]+/(?:Desktop/)?Workspace/([^/\s)]+)",
        r"/home/[^/\s]+/Workspace/([^/\s)]+)",
        r"\b([A-Z][A-Za-z0-9_-]+(?:-[A-Za-z0-9_-]+)+)\b",
    ]
    for pattern in patterns:
        hints.extend(re.findall(pattern, normalized))
    return unique(slugify(hint, "") for hint in hints if hint)


def is_blob_like_segment(text: str) -> bool:
    normalized = text.strip()
    if not normalized:
        return False
    if "-----BEGIN" in normalized or "PRIVATE KEY" in normalized:
        return True
    if normalized.startswith("{") and normalized.count("\n") >= 6:
        return True
    if normalized.startswith("[") and normalized.count("\n") >= 6:
        return True
    if normalized.count("\n") >= 14:
        return True
    if len(normalized) >= 900:
        return True
    if re.search(r"^\s*(import |from |def |class )", normalized, re.MULTILINE):
        return True
    if re.search(r"^\d{4}-\d{2}-\d{2}.*\b(INFO|ERROR|WARN|DEBUG)\b", normalized, re.MULTILINE):
        return True
    if "Traceback (most recent call last)" in normalized:
        return True
    return False


def semantic_fragments(text: str, max_items: int = 4, clip_limit: int = 220) -> list[str]:
    normalized = normalize_whitespace(text)
    if not normalized:
        return []
    raw_parts = re.split(r"\n\s*\n", normalized)
    fragments: list[str] = []
    for part in raw_parts:
        stripped = part.strip()
        if not stripped or is_blob_like_segment(stripped):
            continue
        first_line = stripped.splitlines()[0].strip()
        if first_line:
            fragments.append(clip_text(first_line, clip_limit))
        if len(fragments) >= max_items:
            break
    if not fragments:
        first_line = normalized.splitlines()[0].strip()
        if first_line:
            fragments.append(clip_text(first_line, clip_limit))
    return unique(fragments[:max_items])


def append_turn(turns: list[dict[str, object]], role: str, text: str, **extra: object) -> None:
    normalized = sanitize_text(text)
    if not normalized:
        return
    turn = {"role": role, "text": normalized}
    turn.update(extra)
    turns.append(turn)


def unique(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        normalized = item.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def flatten_content(payload: dict) -> str:
    parts = []
    for item in payload.get("content", []):
        if item.get("type") in {"input_text", "output_text"}:
            parts.append(item.get("text", ""))
    return sanitize_text(normalize_whitespace("".join(parts)))


def parse_session(session_path: Path) -> SessionSummary | None:
    session_id = ""
    started_at = ""
    updated_at = ""
    cwd = ""
    cli_version = ""
    originator = ""
    source = ""
    user_messages: list[str] = []
    assistant_updates: list[str] = []
    assistant_finals: list[str] = []
    raw_task_complete_messages: list[str] = []
    task_complete_count = 0
    referenced_paths: list[str] = []
    exec_commands: list[str] = []
    failed_commands: list[str] = []
    web_search_count = 0
    turns: list[dict[str, object]] = []

    with session_path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            record_type = obj.get("type")
            timestamp = obj.get("timestamp")
            if timestamp:
                updated_at = timestamp
            if record_type == "session_meta":
                payload = obj.get("payload", {})
                session_id = payload.get("id", session_id)
                started_at = payload.get("timestamp", started_at)
                cwd = payload.get("cwd", cwd)
                cli_version = payload.get("cli_version", cli_version)
                originator = payload.get("originator", originator)
                source = payload.get("source", source)
            elif record_type == "event_msg":
                payload = obj.get("payload", {})
                event_type = payload.get("type")
                if event_type == "user_message":
                    message = sanitize_text(payload.get("message", ""))
                    user_messages.append(message)
                    referenced_paths.extend(extract_paths(message))
                    append_turn(turns, "user", message, timestamp=timestamp, event_type=event_type)
                elif event_type == "task_complete":
                    task_complete_count += 1
                    task_message = sanitize_text(payload.get("last_agent_message", ""))
                    raw_task_complete_messages.append(task_message)
                    referenced_paths.extend(extract_paths(task_message))
                    append_turn(turns, "system", f"task_complete: {clip_text(task_message, 220)}", timestamp=timestamp, event_type=event_type)
                elif event_type == "exec_command_end":
                    command_text = sanitize_text(stringify_command(payload.get("command")))
                    if command_text:
                        exec_commands.append(command_text)
                        turn_text = f"exec_command_end(exit={payload.get('exit_code')}): {clip_text(command_text, 220)}"
                        append_turn(turns, "tool", turn_text, timestamp=timestamp, event_type=event_type)
                    if payload.get("exit_code") not in (0, None) and command_text:
                        failed_commands.append(command_text)
                elif event_type == "web_search_end":
                    web_search_count += 1
                    append_turn(turns, "tool", "web_search_end", timestamp=timestamp, event_type=event_type)
            elif record_type == "response_item":
                payload = obj.get("payload", {})
                if payload.get("type") != "message":
                    continue
                role = payload.get("role")
                if role != "assistant":
                    continue
                text = flatten_content(payload)
                if not text:
                    continue
                referenced_paths.extend(extract_paths(text))
                if payload.get("phase") == "final_answer":
                    assistant_finals.append(text)
                elif payload.get("phase") == "commentary":
                    assistant_updates.append(text)
                append_turn(
                    turns,
                    "assistant",
                    text,
                    timestamp=timestamp,
                    phase=payload.get("phase"),
                )

    if not session_id:
        return None

    return SessionSummary(
        session_id=session_id,
        session_path=session_path,
        started_at=started_at,
        updated_at=updated_at,
        cwd=cwd,
        cli_version=cli_version,
        originator=originator,
        source=source,
        user_messages=unique(user_messages),
        assistant_updates=unique(assistant_updates),
        assistant_finals=unique(assistant_finals),
        task_complete_count=task_complete_count,
        raw_task_complete_messages=unique(raw_task_complete_messages),
        referenced_paths=unique(referenced_paths),
        exec_commands=unique(exec_commands),
        failed_commands=unique(failed_commands),
        web_search_count=web_search_count,
        turns=turns,
    )


def derive_status(session_path: Path, idle_seconds: int, current_time: datetime) -> str:
    modified = datetime.fromtimestamp(session_path.stat().st_mtime, tz=UTC)
    if current_time - modified >= timedelta(seconds=idle_seconds):
        return "complete"
    return "active"


def frontmatter_block(metadata: dict[str, object]) -> str:
    lines = ["---"]
    for key, value in metadata.items():
        if isinstance(value, list):
            lines.append(f"{key}:")
            for entry in value:
                lines.append(f"  - {entry}")
        else:
            lines.append(f"{key}: {value}")
    lines.append("---")
    return "\n".join(lines)


def section_bucket(heading: str) -> str | None:
    lowered = heading.lower()
    for bucket, keywords in HEADING_BUCKETS.items():
        if any(keyword in lowered for keyword in keywords):
            return bucket
    return None


def best_effort_sections(summary_text: str) -> dict[str, list[str]]:
    sections = {key: [] for key in HEADING_BUCKETS}
    active_bucket: str | None = None
    for raw_line in summary_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            active_bucket = section_bucket(line.lstrip("#").strip())
            continue
        if active_bucket and re.match(r"^[-*]\s+|^\d+\.\s+", line):
            sections[active_bucket].append(re.sub(r"^[-*]\s+|^\d+\.\s+", "", line))
            continue
        if active_bucket and not sections[active_bucket]:
            sections[active_bucket].append(line)

    if not sections["key_outcomes"]:
        bullets = [
            re.sub(r"^[-*]\s+|^\d+\.\s+", "", line.strip())
            for line in summary_text.splitlines()
            if re.match(r"^\s*[-*]\s+|^\s*\d+\.\s+", line)
        ]
        sections["key_outcomes"] = unique(bullets[:5])

    if not sections["key_outcomes"]:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", summary_text) if p.strip()]
        if paragraphs:
            sections["key_outcomes"] = [paragraphs[0]]

    return {key: unique(values) for key, values in sections.items()}


def choose_summary_text(summary: SessionSummary) -> str:
    candidates = summary.assistant_finals or summary.raw_task_complete_messages or summary.assistant_updates
    return candidates[-1] if candidates else ""


def infer_task_kind(summary: SessionSummary, summary_text: str) -> str:
    semantic_user = [" ".join(semantic_fragments(message, max_items=2, clip_limit=140)) for message in summary.user_messages]
    corpus = " ".join(semantic_user + semantic_fragments(summary_text, max_items=4, clip_limit=180)).lower()
    if any(word in corpus for word in ("review", "code review", "security review")):
        return "review"
    if any(word in corpus for word in ("debug", "error", "traceback", "fix", "bug")):
        return "debugging"
    if any(word in corpus for word in ("implement", "build", "write code", "make code")):
        return "implementation"
    if any(word in corpus for word in ("research", "investigate", "analyze")):
        return "research"
    return "architecture"


def collect_repo_roots(summary: SessionSummary) -> list[Path]:
    candidates: list[Path] = []
    if summary.cwd:
        root = discover_repo_root(summary.cwd)
        if root is not None:
            candidates.append(root)
    for path in summary.referenced_paths:
        root = discover_repo_root(path)
        if root is not None:
            candidates.append(root)
    return candidates


def infer_project_fields(summary: SessionSummary) -> tuple[str, str]:
    repo_roots = collect_repo_roots(summary)
    if repo_roots:
        counter = Counter(root.resolve() for root in repo_roots)
        repo_root = counter.most_common(1)[0][0]
        project_label = repo_root.name or "workspace"
        return slugify(project_label), project_label

    semantic_texts = []
    semantic_texts.extend(summary.user_messages[:4])
    semantic_texts.extend(summary.assistant_finals[-2:])
    semantic_texts.extend(summary.raw_task_complete_messages[-2:])
    for text in semantic_texts:
        for raw_hint in extract_repo_name_hints(text):
            if raw_hint and raw_hint not in {"workspace", "users", "desktop"}:
                return raw_hint, raw_hint

    cwd_path = Path(summary.cwd) if summary.cwd else Path("workspace")
    project_label = cwd_path.name or "workspace"
    return slugify(project_label), project_label


def infer_topic_ids(summary: SessionSummary, summary_text: str) -> list[str]:
    semantic_user = [" ".join(semantic_fragments(message, max_items=2, clip_limit=160)) for message in summary.user_messages]
    semantic_summary = semantic_fragments(summary_text, max_items=6, clip_limit=180)
    corpus = " ".join(semantic_user + semantic_summary).lower()
    topic_ids: list[str] = []

    project_id, _ = infer_project_fields(summary)
    if project_id and project_id != "workspace":
        topic_ids.append(project_id)

    keyword_map = (
        ("obsidian", "obsidian-memory"),
        ("openclaw", "openclaw-ingestion"),
        ("오픈클로", "openclaw-ingestion"),
        ("codex", "codex-exporter"),
        ("rest api", "obsidian-rest-api"),
        ("launchd", "launchd-automation"),
        ("gemini", "gemini-inference"),
        ("vertex", "vertex-ai"),
        ("docker", "docker-runtime"),
        ("table", "table-processing"),
        ("otsl", "table-otsl"),
        ("review", "review-ui"),
        ("preset", "preset-config"),
        ("mode", "parse-mode"),
        ("sync", "obsidian-sync"),
        ("memory", "session-memory"),
    )
    for token, label in keyword_map:
        if token in corpus:
            topic_ids.append(label)

    return unique(topic_ids or ["general"])[:8]


def infer_why_this_session(summary: SessionSummary) -> str:
    if summary.user_messages:
        return semantic_fragments(summary.user_messages[0], max_items=1, clip_limit=180)[0]
    return "Capture and preserve the purpose of this Codex session"


def infer_desired_outcome(summary: SessionSummary, summary_text: str) -> str:
    if summary.assistant_finals:
        return clip_text(summary.assistant_finals[-1].splitlines()[0], 180)
    if summary_text:
        return clip_text(summary_text.splitlines()[0], 180)
    return "Persist session results in a form that future sessions can reuse"


def infer_constraints(summary: SessionSummary, summary_text: str) -> list[str]:
    corpus_lines = []
    for line in summary.user_messages + summary.assistant_updates[:3] + [summary_text]:
        corpus_lines.extend(semantic_fragments(line, max_items=3, clip_limit=220))
    constraints: list[str] = []
    keywords = (
        "only",
        "must",
        "cannot",
        "can't",
        "should",
        "without",
        "don't",
        "do not",
        "분리",
        "유일",
        "그대로",
        "놔두고",
        "안 ",
        "하지 말",
    )
    for line in corpus_lines:
        normalized = normalize_whitespace(line)
        if not normalized:
            continue
        lowered = normalized.lower()
        if any(keyword in lowered for keyword in keywords):
            constraints.append(clip_text(normalized, 220))
    return unique(constraints)[:6]


def infer_external_systems(summary: SessionSummary, summary_text: str) -> list[str]:
    semantic_user = [" ".join(semantic_fragments(message, max_items=2, clip_limit=140)) for message in summary.user_messages]
    corpus = " ".join(semantic_user + semantic_fragments(summary_text, max_items=5, clip_limit=180)).lower()
    systems: list[str] = []
    mapping = (
        ("obsidian", "Obsidian"),
        ("openclaw", "OpenClaw"),
        ("오픈클로", "OpenClaw"),
        ("rest api", "Obsidian Local REST API"),
        ("launchd", "launchd"),
        ("tmux", "tmux"),
        ("docker", "Docker"),
        ("vertex", "Vertex AI"),
        ("gemini", "Gemini"),
        ("github", "GitHub"),
    )
    for token, label in mapping:
        if token in corpus:
            systems.append(label)
    return unique(systems)


def infer_session_scope(summary: SessionSummary) -> str:
    prompts: list[str] = []
    for item in summary.user_messages[:4]:
        prompts.extend(semantic_fragments(item, max_items=1, clip_limit=120))
        if len(prompts) >= 3:
            break
    if not prompts:
        return "No explicit scope captured"
    return " | ".join(prompts)


def infer_primary_repo(summary: SessionSummary) -> str:
    repo_roots = collect_repo_roots(summary)
    if repo_roots:
        counter = Counter(root.resolve() for root in repo_roots)
        return str(counter.most_common(1)[0][0])
    if summary.cwd:
        return summary.cwd
    if summary.referenced_paths:
        return summary.referenced_paths[0]
    return "unknown"


def summarize_execution_evidence(summary: SessionSummary) -> list[str]:
    evidence: list[str] = []
    if summary.exec_commands:
        evidence.append(f"commands_run={len(summary.exec_commands)}")
    if summary.failed_commands:
        evidence.append(f"failed_commands={len(summary.failed_commands)}")
    if summary.web_search_count:
        evidence.append(f"web_searches={summary.web_search_count}")
    if summary.task_complete_count:
        evidence.append(f"task_complete_events={summary.task_complete_count}")
    return evidence


def recent_command_samples(summary: SessionSummary, limit: int = 6) -> list[str]:
    return [clip_text(cmd, 180) for cmd in summary.exec_commands[-limit:]]


def infer_decision_candidates(summary_text: str, sections: dict[str, list[str]]) -> list[str]:
    candidates = list(sections["decisions"])
    for item in sections["key_outcomes"]:
        lowered = item.lower()
        if any(token in lowered for token in ("use ", "prefer ", "switch ", "adopt ", "keep ", "replace ", "채택", "전환", "유지")):
            candidates.append(item)
    return unique(clip_text(item, 180) for item in candidates if item)[:8]


def infer_experiment_candidates(summary: SessionSummary, sections: dict[str, list[str]]) -> list[str]:
    candidates = list(sections["experiments"])
    for cmd in summary.exec_commands:
        lowered = cmd.lower()
        if any(token in lowered for token in ("pytest", "unittest", "ruff", "mypy", "curl", "docker", "run ", "test ", "check ")):
            candidates.append(cmd)
    return unique(clip_text(item, 180) for item in candidates if item)[:8]


def infer_question_candidates(summary_text: str, sections: dict[str, list[str]]) -> list[str]:
    candidates = list(sections["open_questions"])
    for fragment in semantic_fragments(summary_text, max_items=12, clip_limit=180):
        lowered = fragment.lower()
        if "?" in fragment or any(token in lowered for token in ("unknown", "unclear", "need to", "should we", "어떻게", "남은", "미해결", "필요")):
            candidates.append(fragment)
    return unique(candidates)[:8]


def infer_artifact_candidates(summary: SessionSummary) -> list[str]:
    return unique(clip_text(path, 180) for path in summary.referenced_paths[:12])[:10]


def infer_action_candidates(summary_text: str, sections: dict[str, list[str]]) -> list[str]:
    candidates = list(sections["next_actions"])
    for fragment in semantic_fragments(summary_text, max_items=12, clip_limit=180):
        lowered = fragment.lower()
        if any(token in lowered for token in ("next", "follow", "then", "need to", "should", "다음", "이제", "남은", "바로")):
            candidates.append(fragment)
    return unique(candidates)[:8]


def collect_outcome_envelope(summary: SessionSummary, summary_text: str) -> dict[str, object]:
    project_id, project_label = infer_project_fields(summary)
    repos_touched = unique(summary.referenced_paths + ([summary.cwd] if summary.cwd else []))[:8]
    sections = best_effort_sections(summary_text)
    return {
        "project_id": project_id,
        "project_label": project_label,
        "topic_ids": infer_topic_ids(summary, summary_text),
        "task_kind": infer_task_kind(summary, summary_text),
        "why_this_session": infer_why_this_session(summary),
        "desired_outcome": infer_desired_outcome(summary, summary_text),
        "session_scope": infer_session_scope(summary),
        "primary_repo": infer_primary_repo(summary),
        "repos_touched": repos_touched,
        "constraints": infer_constraints(summary, summary_text),
        "external_systems": infer_external_systems(summary, summary_text),
        "execution_evidence": summarize_execution_evidence(summary),
        "recent_commands": recent_command_samples(summary),
        "sections": sections,
        "decision_candidates": infer_decision_candidates(summary_text, sections),
        "experiment_candidates": infer_experiment_candidates(summary, sections),
        "question_candidates": infer_question_candidates(summary_text, sections),
        "artifact_candidates": infer_artifact_candidates(summary),
        "action_candidates": infer_action_candidates(summary_text, sections),
    }


def render_bullets(items: list[str], empty_text: str = "_(none yet)_") -> str:
    if not items:
        return empty_text
    return "\n".join(f"- {item}" for item in items)


def render_digest_markdown(summary: SessionSummary, status: str, raw_reference: str) -> str:
    summary_text = choose_summary_text(summary)
    envelope = collect_outcome_envelope(summary, summary_text)
    first_intent = summary.user_messages[0] if summary.user_messages else "_(no user message captured)_"
    frontmatter_source = "claude-code" if summary.source == "claude-code" else "codex-cli"
    metadata = {
        "type": "codex_session_digest",
        "source": frontmatter_source,
        "session_id": summary.session_id,
        "project_id": envelope["project_id"],
        "project_label": quote_yaml_scalar(str(envelope["project_label"])),
        "topic_ids": envelope["topic_ids"],
        "task_kind": envelope["task_kind"],
        "session_scope": quote_yaml_scalar(str(envelope["session_scope"])),
        "why_this_session": quote_yaml_scalar(str(envelope["why_this_session"])),
        "desired_outcome": quote_yaml_scalar(str(envelope["desired_outcome"])),
        "created_at": quote_yaml_scalar(summary.started_at),
        "updated_at": quote_yaml_scalar(summary.updated_at),
        "cwd": quote_yaml_scalar(summary.cwd),
        "status": status,
        "originator": quote_yaml_scalar(summary.originator),
        "cli_version": quote_yaml_scalar(summary.cli_version),
        "primary_repo": quote_yaml_scalar(str(envelope["primary_repo"])),
        "repos_touched": [quote_yaml_scalar(path) for path in envelope["repos_touched"]],
        "external_systems": envelope["external_systems"],
        "constraints": [quote_yaml_scalar(item) for item in envelope["constraints"]],
        "execution_evidence": envelope["execution_evidence"],
        "task_complete_count": summary.task_complete_count,
        "raw_note": quote_yaml_scalar(raw_reference),
        "tags": ["codex", "digest"],
    }
    if status == "complete":
        metadata["completed_at"] = quote_yaml_scalar(summary.updated_at)

    sections = envelope["sections"]
    lines = [
        frontmatter_block(metadata),
        "",
        f"# Codex Session {summary.session_id}",
        "",
        "## Context",
        f"- Primary project: [[Projects/{envelope['project_id']}]]",
        f"- Primary topics: {', '.join(f'[[Topics/{topic_id}]]' for topic_id in envelope['topic_ids'])}",
        f"- Primary repo: {envelope['primary_repo']}",
        f"- Task kind: {envelope['task_kind']}",
        "",
        "## User Goal",
        first_intent,
        "",
        "## Why Now",
        str(envelope["why_this_session"]),
        "",
        "## Session Scope",
        str(envelope["session_scope"]),
        "",
        "## Constraints & Assumptions",
        render_bullets([clip_text(item, 220) for item in envelope["constraints"]], "_(none extracted)_"),
        "",
        "## External Systems",
        render_bullets([str(item) for item in envelope["external_systems"]], "_(none identified)_"),
        "",
        "## Outcome Summary",
        summary_text or "_(no assistant summary captured yet)_",
        "",
        "## Structured Facts",
        "",
        "### Decision Candidates",
        render_bullets([str(item) for item in envelope["decision_candidates"]], "_(none extracted)_"),
        "",
        "### Experiment Candidates",
        render_bullets([str(item) for item in envelope["experiment_candidates"]], "_(none extracted)_"),
        "",
        "### Question Candidates",
        render_bullets([str(item) for item in envelope["question_candidates"]], "_(none extracted)_"),
        "",
        "### Artifact Candidates",
        render_bullets([str(item) for item in envelope["artifact_candidates"]], "_(none extracted)_"),
        "",
        "### Action Candidates",
        render_bullets([str(item) for item in envelope["action_candidates"]], "_(none extracted)_"),
        "",
        "## Key Outcomes",
        render_bullets(sections["key_outcomes"]),
        "",
        "## Decisions",
        render_bullets(sections["decisions"]),
        "",
        "## Experiments",
        render_bullets(sections["experiments"]),
        "",
        "## Open Questions",
        render_bullets(sections["open_questions"]),
        "",
        "## Next Actions",
        render_bullets(sections["next_actions"]),
        "",
        "## Execution Evidence",
        render_bullets([str(item) for item in envelope["execution_evidence"]], "_(no execution evidence captured)_"),
        "",
        "## Recent Commands",
        render_bullets([str(item) for item in envelope["recent_commands"]], "_(no commands captured)_"),
        "",
        "## Repositories",
        render_bullets([clip_text(item, 180) for item in envelope["repos_touched"]], "_(none identified)_"),
        "",
        "## Raw Note",
        f"- {raw_reference}",
        "",
    ]
    return "\n".join(lines)


def render_raw_archive_markdown(summary: SessionSummary) -> str:
    summary_text = choose_summary_text(summary)
    envelope = collect_outcome_envelope(summary, summary_text)
    turn_blocks: list[str] = []
    for idx, turn in enumerate(summary.turns, start=1):
        role = str(turn.get("role", "unknown")).title()
        text = str(turn.get("text", ""))
        timestamp = turn.get("timestamp")
        header = f"### Turn {idx}"
        body = [header, f"**{role}**"]
        if timestamp:
            body.append(f"- timestamp: {timestamp}")
        if turn.get("phase"):
            body.append(f"- phase: {turn.get('phase')}")
        if turn.get("event_type"):
            body.append(f"- event: {turn.get('event_type')}")
        body.append("")
        body.append(text)
        turn_blocks.append("\n".join(body))

    frontmatter_source = "claude-code" if summary.source == "claude-code" else "codex-cli"
    source_tag = "claude-code" if summary.source == "claude-code" else "codex"
    metadata = {
        "type": "codex_session_raw",
        "source": frontmatter_source,
        "session_id": summary.session_id,
        "project_id": envelope["project_id"],
        "project_label": quote_yaml_scalar(str(envelope["project_label"])),
        "topic_ids": envelope["topic_ids"],
        "task_kind": envelope["task_kind"],
        "created_at": quote_yaml_scalar(summary.started_at),
        "updated_at": quote_yaml_scalar(summary.updated_at),
        "cwd": quote_yaml_scalar(summary.cwd),
        "tags": [source_tag, "raw"],
    }
    lines = [
        frontmatter_block(metadata),
        "",
        f"# Raw Codex Session {summary.session_id}",
        "",
        "## Turns",
        "",
        "\n\n".join(turn_blocks) if turn_blocks else "_(no turns captured)_",
        "",
        "## Execution Evidence",
        render_bullets([str(item) for item in envelope["execution_evidence"]], "_(no execution evidence captured)_"),
        "",
        "## Recent Commands",
        render_bullets([str(item) for item in envelope["recent_commands"]], "_(no commands captured)_"),
        "",
        "## Metadata",
        f"- session_path: {summary.session_path}",
        f"- cli_version: {summary.cli_version or 'unknown'}",
        f"- originator: {summary.originator or 'unknown'}",
        "",
    ]
    return "\n".join(lines)


def quote_yaml_scalar(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def session_note_relative_path(inbox_dir: str, summary: SessionSummary) -> Path:
    started = iso_to_datetime(summary.started_at)
    prefix = started.astimezone().strftime("%Y-%m-%d-%H%M") if started else "unknown"
    return Path(inbox_dir) / f"{prefix}-session-{summary.session_id}.md"


def raw_archive_relative_path(raw_archive_dir: str, summary: SessionSummary) -> Path:
    started = iso_to_datetime(summary.started_at)
    prefix = started.astimezone().strftime("%Y-%m-%d-%H%M") if started else "unknown"
    return Path(raw_archive_dir) / f"{prefix}-session-{summary.session_id}.md"


def raw_archive_filesystem_path(raw_filesystem_root: str, raw_archive_dir: str, summary: SessionSummary) -> Path:
    return Path(raw_filesystem_root).expanduser() / raw_archive_relative_path(raw_archive_dir, summary)


def raw_reference_for_digest(raw_relative_path: Path, raw_filesystem_root: str) -> str:
    if raw_filesystem_root:
        return str(Path(raw_filesystem_root).expanduser() / raw_relative_path)
    return f"[[{raw_relative_path.as_posix()}]]"


def write_text_if_changed(path: Path, content: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == content:
                return False
        except OSError:
            pass
    path.write_text(content, encoding="utf-8")
    return True


def ensure_filesystem_writer_args(args: argparse.Namespace) -> Path:
    if not args.vault_root:
        raise SystemExit("--vault-root is required in filesystem writer mode.")
    return Path(args.vault_root).expanduser()


def build_ssl_context(args: argparse.Namespace) -> ssl.SSLContext:
    if args.obsidian_rest_api_insecure:
        return ssl._create_unverified_context()
    if args.obsidian_rest_api_cert:
        return ssl.create_default_context(cafile=args.obsidian_rest_api_cert)
    return ssl.create_default_context()


def resolve_rest_api_key(args: argparse.Namespace) -> str:
    key = args.obsidian_rest_api_key or os.environ.get(args.obsidian_rest_api_key_env, "")
    if not key:
        raise SystemExit(
            "Obsidian REST API writer mode requires --obsidian-rest-api-key or "
            f"env {args.obsidian_rest_api_key_env}."
        )
    return key


def make_rest_note_url(base_url: str, relative_path: Path) -> str:
    quoted = "/".join(urllib.parse.quote(part) for part in relative_path.parts)
    return f"{base_url.rstrip('/')}/vault/{quoted}"


def rest_request(
    *,
    url: str,
    method: str,
    api_key: str,
    context: ssl.SSLContext,
    data: bytes | None = None,
    content_type: str = "text/markdown; charset=utf-8",
) -> tuple[int, bytes]:
    headers = {"Authorization": f"Bearer {api_key}"}
    if data is not None:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        open_kwargs = {"timeout": 20}
        if url.startswith("https://"):
            open_kwargs["context"] = context
        with urllib.request.urlopen(request, **open_kwargs) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def write_via_rest_api_if_changed(
    *,
    base_url: str,
    api_key: str,
    context: ssl.SSLContext,
    relative_path: Path,
    content: str,
) -> bool:
    url = make_rest_note_url(base_url, relative_path)
    status, existing = rest_request(url=url, method="GET", api_key=api_key, context=context)
    if status == 200:
        try:
            existing_text = existing.decode("utf-8")
        except UnicodeDecodeError:
            existing_text = existing.decode("utf-8", errors="replace")
        if existing_text == content:
            return False
    elif status not in {404}:
        raise RuntimeError(f"Obsidian REST API GET failed for {relative_path}: HTTP {status}")

    put_status, _ = rest_request(
        url=url,
        method="PUT",
        api_key=api_key,
        context=context,
        data=content.encode("utf-8"),
    )
    if put_status not in {200, 201, 204}:
        raise RuntimeError(f"Obsidian REST API PUT failed for {relative_path}: HTTP {put_status}")
    return True


def iter_recent_session_files(codex_home: Path, days_back: int) -> list[Path]:
    session_root = codex_home / "sessions"
    if not session_root.exists():
        return []
    cutoff = time.time() - days_back * 86400
    paths = []
    for path in session_root.rglob("rollout-*.jsonl"):
        try:
            if path.stat().st_mtime >= cutoff:
                paths.append(path)
        except OSError:
            continue
    return sorted(paths)


def iter_recent_claude_code_session_files(claude_home: Path, days_back: int) -> list[Path]:
    projects_root = claude_home / "projects"
    if not projects_root.exists():
        return []
    cutoff = time.time() - days_back * 86400
    paths = []
    for path in projects_root.rglob("*.jsonl"):
        if "subagents" in path.parts:
            continue
        try:
            if path.stat().st_mtime >= cutoff:
                paths.append(path)
        except OSError:
            continue
    return sorted(paths)


def parse_claude_code_session(session_path: Path) -> SessionSummary | None:
    session_id = ""
    started_at = ""
    updated_at = ""
    cwd = ""
    cli_version = ""
    originator = ""
    source = "claude-code"
    user_messages: list[str] = []
    assistant_updates: list[str] = []
    assistant_finals: list[str] = []
    raw_task_complete_messages: list[str] = []
    task_complete_count = 0
    referenced_paths: list[str] = []
    exec_commands: list[str] = []
    failed_commands: list[str] = []
    web_search_count = 0
    turns: list[dict[str, object]] = []

    with session_path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            record_type = obj.get("type")
            timestamp = obj.get("timestamp", "")

            if not session_id and obj.get("sessionId"):
                session_id = obj["sessionId"]
            if not cwd and obj.get("cwd"):
                cwd = obj["cwd"]
            if not cli_version and obj.get("version"):
                cli_version = obj["version"]
            if not originator and obj.get("entrypoint"):
                originator = obj["entrypoint"]
            if not started_at and timestamp:
                started_at = timestamp if isinstance(timestamp, str) else ""
            if timestamp and isinstance(timestamp, str):
                updated_at = timestamp

            if record_type == "user":
                message_obj = obj.get("message", {})
                content = message_obj.get("content", "")
                if isinstance(content, str):
                    message = sanitize_text(content)
                elif isinstance(content, list):
                    parts = []
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "text":
                            parts.append(block.get("text", ""))
                        elif isinstance(block, str):
                            parts.append(block)
                    message = sanitize_text(" ".join(parts))
                else:
                    message = ""
                if message:
                    user_messages.append(message)
                    referenced_paths.extend(extract_paths(message))
                    append_turn(turns, "user", message, timestamp=timestamp)

            elif record_type == "assistant":
                message_obj = obj.get("message", {})
                content = message_obj.get("content", [])
                if not isinstance(content, list):
                    continue
                text_parts: list[str] = []
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    block_type = block.get("type")
                    if block_type == "text":
                        text_parts.append(block.get("text", ""))
                    elif block_type == "tool_use":
                        tool_name = block.get("name", "")
                        tool_input = block.get("input", {})
                        if tool_name == "Bash":
                            command = sanitize_text(str(tool_input.get("command", "")))
                            if command:
                                exec_commands.append(command)
                        elif tool_name in ("WebSearch", "WebFetch"):
                            web_search_count += 1
                text = sanitize_text(normalize_whitespace("".join(text_parts)))
                if text:
                    assistant_updates.append(text)
                    referenced_paths.extend(extract_paths(text))
                    append_turn(turns, "assistant", text, timestamp=timestamp)

    if not session_id:
        return None

    if assistant_updates:
        assistant_finals = [assistant_updates[-1]]

    return SessionSummary(
        session_id=session_id,
        session_path=session_path,
        started_at=started_at,
        updated_at=updated_at,
        cwd=cwd,
        cli_version=cli_version,
        originator=originator,
        source=source,
        user_messages=unique(user_messages),
        assistant_updates=unique(assistant_updates),
        assistant_finals=unique(assistant_finals),
        task_complete_count=task_complete_count,
        raw_task_complete_messages=unique(raw_task_complete_messages),
        referenced_paths=unique(referenced_paths),
        exec_commands=unique(exec_commands),
        failed_commands=unique(failed_commands),
        web_search_count=web_search_count,
        turns=turns,
    )


def _export_session(
    *,
    session_path: Path,
    parser: object,
    args: argparse.Namespace,
    state: dict,
    current_time: datetime,
    vault_root: Path | None,
    rest_api_key: str,
    rest_ssl_context: ssl.SSLContext | None,
) -> tuple[int, int]:
    stat = session_path.stat()
    record = state["sessions"].get(str(session_path), {})
    status = derive_status(session_path, args.idle_seconds, current_time)
    file_sig = {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size}
    needs_reparse = (
        record.get("mtime_ns") != file_sig["mtime_ns"]
        or record.get("size") != file_sig["size"]
        or record.get("status") != status
    )
    if not needs_reparse:
        return 0, 0

    summary = parser(session_path)
    if summary is None:
        return 0, 0

    writes = 0
    note_relative_path = session_note_relative_path(args.inbox_dir, summary)
    archive_relative_path = raw_archive_relative_path(args.raw_archive_dir, summary)
    raw_reference = raw_reference_for_digest(archive_relative_path, args.raw_filesystem_root)
    digest_content = render_digest_markdown(summary, status, raw_reference)
    if args.writer_mode == "filesystem":
        assert vault_root is not None
        note_path = vault_root / note_relative_path
        if write_text_if_changed(note_path, digest_content):
            writes += 1
    else:
        assert rest_ssl_context is not None
        if write_via_rest_api_if_changed(
            base_url=args.obsidian_rest_api_url,
            api_key=rest_api_key,
            context=rest_ssl_context,
            relative_path=note_relative_path,
            content=digest_content,
        ):
            writes += 1

    if args.write_raw_archive and status == "complete":
        archive_content = render_raw_archive_markdown(summary)
        if args.raw_filesystem_root:
            archive_path = raw_archive_filesystem_path(args.raw_filesystem_root, args.raw_archive_dir, summary)
            if write_text_if_changed(archive_path, archive_content):
                writes += 1
        elif args.writer_mode == "filesystem":
            assert vault_root is not None
            archive_path = vault_root / archive_relative_path
            if write_text_if_changed(archive_path, archive_content):
                writes += 1
        else:
            assert rest_ssl_context is not None
            if write_via_rest_api_if_changed(
                base_url=args.obsidian_rest_api_url,
                api_key=rest_api_key,
                context=rest_ssl_context,
                relative_path=archive_relative_path,
                content=archive_content,
            ):
                writes += 1

    state["sessions"][str(session_path)] = {
        **file_sig,
        "status": status,
        "last_exported_at": current_time.isoformat(),
        "note_path": str(note_relative_path),
        "writer_mode": args.writer_mode,
    }
    return 1, writes


def process_once(args: argparse.Namespace) -> tuple[int, int]:
    codex_home = Path(args.codex_home).expanduser()
    claude_home = Path(args.claude_home).expanduser()
    state_path = Path(args.state_path).expanduser()
    state = load_state(state_path)
    current_time = now_utc()
    writes = 0
    processed = 0

    vault_root: Path | None = None
    rest_api_key = ""
    rest_ssl_context: ssl.SSLContext | None = None
    if args.writer_mode == "filesystem":
        vault_root = ensure_filesystem_writer_args(args)
    else:
        rest_api_key = resolve_rest_api_key(args)
        rest_ssl_context = build_ssl_context(args)

    common = dict(
        args=args,
        state=state,
        current_time=current_time,
        vault_root=vault_root,
        rest_api_key=rest_api_key,
        rest_ssl_context=rest_ssl_context,
    )

    for session_path in iter_recent_session_files(codex_home, args.days_back):
        p, w = _export_session(session_path=session_path, parser=parse_session, **common)
        processed += p
        writes += w

    for session_path in iter_recent_claude_code_session_files(claude_home, args.days_back):
        p, w = _export_session(session_path=session_path, parser=parse_claude_code_session, **common)
        processed += p
        writes += w

    save_state(state_path, state)
    return processed, writes


def watch(args: argparse.Namespace) -> int:
    while True:
        processed, writes = process_once(args)
        print(
            f"[codex-obsidian-exporter] processed={processed} writes={writes} at {now_utc().isoformat()}",
            flush=True,
        )
        time.sleep(args.poll_seconds)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.once:
        processed, writes = process_once(args)
        print(
            f"[codex-obsidian-exporter] processed={processed} writes={writes}",
            flush=True,
        )
        return 0
    return watch(args)


if __name__ == "__main__":
    raise SystemExit(main())
