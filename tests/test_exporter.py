from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from codex_obsidian_exporter.exporter import (
    infer_project_fields,
    infer_topic_ids,
    parse_claude_code_session,
    parse_session,
    process_once,
    raw_reference_for_digest,
    semantic_fragments,
    render_digest_markdown,
    render_raw_archive_markdown,
    raw_archive_relative_path,
    session_note_relative_path,
)


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


class ExporterTests(unittest.TestCase):
    def test_parse_session_and_mask_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_path = Path(tmp) / "sessions" / "2026" / "04" / "07" / "rollout-test.jsonl"
            rows = [
                {
                    "timestamp": "2026-04-07T00:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "session-1",
                        "timestamp": "2026-04-07T00:00:00Z",
                        "cwd": "/tmp/project",
                        "cli_version": "0.118.0",
                        "originator": "codex-tui",
                        "source": "cli",
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:01Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "api_key=sk-abcdefghijklmnopqrstuvwxyz123456"},
                },
                {
                    "timestamp": "2026-04-07T00:00:02Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "phase": "final_answer",
                        "content": [{"type": "output_text", "text": "## Key Outcomes\n- exporter works"}],
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:03Z",
                    "type": "event_msg",
                    "payload": {"type": "task_complete", "last_agent_message": "## Key Outcomes\n- exporter works"},
                },
            ]
            write_jsonl(session_path, rows)
            summary = parse_session(session_path)
            assert summary is not None
            self.assertEqual(summary.session_id, "session-1")
            self.assertIn("[REDACTED]", summary.user_messages[0])
            raw_ref = raw_reference_for_digest(raw_archive_relative_path("Archive/Codex Raw", summary), "")
            note = render_digest_markdown(summary, "complete", raw_ref)
            self.assertIn("## Key Outcomes", note)
            self.assertIn("exporter works", note)
            self.assertIn("type: codex_session_digest", note)
            self.assertIn("## Context", note)
            self.assertIn("## Constraints & Assumptions", note)
            self.assertIn("## Execution Evidence", note)
            self.assertIn("## Structured Facts", note)
            self.assertIn("### Decision Candidates", note)
            raw_note = render_raw_archive_markdown(summary)
            self.assertIn("type: codex_session_raw", raw_note)
            self.assertIn("### Turn 1", raw_note)
            self.assertIn("**User**", raw_note)
            self.assertIn("**Assistant**", raw_note)

    def test_process_once_writes_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / ".codex"
            vault_root = root / "vault"
            state_path = root / "state.json"
            session_path = codex_home / "sessions" / "2026" / "04" / "07" / "rollout-test.jsonl"
            rows = [
                {
                    "timestamp": "2026-04-07T00:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "session-2",
                        "timestamp": "2026-04-07T00:00:00Z",
                        "cwd": "/tmp/project",
                        "cli_version": "0.118.0",
                        "originator": "codex-tui",
                        "source": "cli",
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:01Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "write a note"},
                },
                {
                    "timestamp": "2026-04-07T00:00:02Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "phase": "commentary",
                        "content": [{"type": "output_text", "text": "processing"}],
                    },
                },
            ]
            write_jsonl(session_path, rows)
            old = time.time() - 360
            os.utime(session_path, (old, old))

            args = Namespace(
                codex_home=str(codex_home),
                claude_home=str(root / ".claude"),
                vault_root=str(vault_root),
                inbox_dir="Inbox/Codex",
                raw_archive_dir="Archive/Codex Raw",
                raw_filesystem_root="",
                state_path=str(state_path),
                days_back=7,
                idle_seconds=180,
                poll_seconds=30,
                write_raw_archive=False,
                once=True,
                writer_mode="filesystem",
                obsidian_rest_api_url="https://127.0.0.1:27124",
                obsidian_rest_api_key=None,
                obsidian_rest_api_key_env="OBSIDIAN_REST_API_KEY",
                obsidian_rest_api_insecure=False,
                obsidian_rest_api_cert=None,
            )

            processed, writes = process_once(args)
            self.assertEqual(processed, 1)
            self.assertEqual(writes, 1)
            inbox = vault_root / "Inbox" / "Codex"
            notes = list(inbox.glob("*.md"))
            self.assertEqual(len(notes), 1)
            content = notes[0].read_text(encoding="utf-8")
            self.assertIn('status: complete', content)
            self.assertIn('write a note', content)
            self.assertIn('type: codex_session_digest', content)
            self.assertIn('## Why Now', content)
            self.assertIn('## Session Scope', content)
            self.assertIn('## Recent Commands', content)

    def test_process_once_writes_via_rest_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / ".codex"
            state_path = root / "state.json"
            session_path = codex_home / "sessions" / "2026" / "04" / "07" / "rollout-test.jsonl"
            rows = [
                {
                    "timestamp": "2026-04-07T00:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "session-rest",
                        "timestamp": "2026-04-07T00:00:00Z",
                        "cwd": "/tmp/project",
                        "cli_version": "0.118.0",
                        "originator": "codex-tui",
                        "source": "cli",
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:01Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "write via api"},
                },
                {
                    "timestamp": "2026-04-07T00:00:02Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "phase": "final_answer",
                        "content": [{"type": "output_text", "text": "## Key Outcomes\n- sent over api"}],
                    },
                },
            ]
            write_jsonl(session_path, rows)
            old = time.time() - 360
            os.utime(session_path, (old, old))
            stored: dict[str, bytes] = {}

            def fake_rest_request(*, url: str, method: str, api_key: str, context, data=None, content_type="text/markdown; charset=utf-8"):
                self.assertEqual(api_key, "test-key")
                if method == "GET":
                    body = stored.get(url)
                    return (200, body) if body is not None else (404, b"")
                if method == "PUT":
                    assert data is not None
                    stored[url] = data
                    return 204, b""
                raise AssertionError(f"unexpected method {method}")

            args = Namespace(
                codex_home=str(codex_home),
                claude_home=str(root / ".claude"),
                vault_root="",
                inbox_dir="Inbox/Codex",
                raw_archive_dir="Archive/Codex Raw",
                raw_filesystem_root="",
                state_path=str(state_path),
                days_back=7,
                idle_seconds=180,
                poll_seconds=30,
                write_raw_archive=False,
                once=True,
                writer_mode="obsidian-rest-api",
                obsidian_rest_api_url="https://127.0.0.1:27124",
                obsidian_rest_api_key="test-key",
                obsidian_rest_api_key_env="OBSIDIAN_REST_API_KEY",
                obsidian_rest_api_insecure=True,
                obsidian_rest_api_cert=None,
            )

            with patch("codex_obsidian_exporter.exporter.rest_request", side_effect=fake_rest_request):
                processed, writes = process_once(args)

            self.assertEqual(processed, 1)
            self.assertEqual(writes, 1)
            summary = parse_session(session_path)
            assert summary is not None
            expected_url = "https://127.0.0.1:27124/vault/" + str(
                session_note_relative_path("Inbox/Codex", summary)
            ).replace("\\", "/")
            text = stored[expected_url].decode("utf-8")
            self.assertIn("write via api", text)
            self.assertIn("sent over api", text)
            self.assertIn("type: codex_session_digest", text)
            self.assertIn("## External Systems", text)

    def test_semantic_fragments_drop_large_blob_and_topics_use_repo_context(self) -> None:
        noisy = """응 preset 하나 추가할거야. 다른건 놔두고 table 모델만 바꿀거야.

{
  "type": "service_account",
  "private_key": "-----BEGIN PRIVATE KEY-----
ABCDEF
-----END PRIVATE KEY-----",
  "client_email": "x@y"
}
"""
        fragments = semantic_fragments(noisy)
        self.assertEqual(len(fragments), 1)
        self.assertIn("preset", fragments[0])
        self.assertNotIn("PRIVATE KEY", fragments[0])

        with tempfile.TemporaryDirectory() as tmp:
            session_path = Path(tmp) / "sessions" / "2026" / "04" / "07" / "rollout-test.jsonl"
            rows = [
                {
                    "timestamp": "2026-04-07T00:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "session-topic",
                        "timestamp": "2026-04-07T00:00:00Z",
                        "cwd": "/Users/seokihyeon/Desktop/Workspace/DeepParser",
                        "cli_version": "0.118.0",
                        "originator": "codex-tui",
                        "source": "cli",
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:01Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": noisy},
                },
            ]
            write_jsonl(session_path, rows)
            summary = parse_session(session_path)
            assert summary is not None
            topics = infer_topic_ids(summary, "gemini review table mode")
            self.assertIn("deepparser", topics)
            self.assertIn("table-processing", topics)

    def test_process_once_writes_raw_outside_vault(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / ".codex"
            vault_root = root / "vault"
            raw_root = root / "raw_store"
            state_path = root / "state.json"
            session_path = codex_home / "sessions" / "2026" / "04" / "07" / "rollout-test.jsonl"
            rows = [
                {
                    "timestamp": "2026-04-07T00:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "session-raw-outside",
                        "timestamp": "2026-04-07T00:00:00Z",
                        "cwd": "/tmp/project",
                        "cli_version": "0.118.0",
                        "originator": "codex-tui",
                        "source": "cli",
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:01Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "store raw outside"},
                },
                {
                    "timestamp": "2026-04-07T00:00:02Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "phase": "final_answer",
                        "content": [{"type": "output_text", "text": "## Key Outcomes\n- done"}],
                    },
                },
            ]
            write_jsonl(session_path, rows)
            old = time.time() - 360
            os.utime(session_path, (old, old))

            args = Namespace(
                codex_home=str(codex_home),
                claude_home=str(root / ".claude"),
                vault_root=str(vault_root),
                inbox_dir="Inbox/Codex",
                raw_archive_dir="raw_archive",
                raw_filesystem_root=str(raw_root),
                state_path=str(state_path),
                days_back=7,
                idle_seconds=180,
                poll_seconds=30,
                write_raw_archive=True,
                once=True,
                writer_mode="filesystem",
                obsidian_rest_api_url="https://127.0.0.1:27124",
                obsidian_rest_api_key=None,
                obsidian_rest_api_key_env="OBSIDIAN_REST_API_KEY",
                obsidian_rest_api_insecure=False,
                obsidian_rest_api_cert=None,
            )

            processed, writes = process_once(args)
            self.assertEqual(processed, 1)
            self.assertEqual(writes, 2)
            digest = next((vault_root / "Inbox" / "Codex").glob("*.md")).read_text(encoding="utf-8")
            self.assertIn(str(raw_root / "raw_archive"), digest)
            raw_files = list((raw_root / "raw_archive").glob("*.md"))
            self.assertEqual(len(raw_files), 1)
            self.assertIn("type: codex_session_raw", raw_files[0].read_text(encoding="utf-8"))

    def test_infer_project_fields_prefers_repo_root_over_worktree_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main_repo = root / "DeepParser"
            worktree = root / "refactor-ci-cd-team"
            (main_repo / ".git").mkdir(parents=True)
            worktree.mkdir(parents=True)
            gitdir = main_repo / ".git" / "worktrees" / "refactor-ci-cd-team"
            gitdir.mkdir(parents=True)
            (worktree / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")

            summary = parse_session(write_simple_session(root, str(worktree), "session-worktree"))
            assert summary is not None
            project_id, project_label = infer_project_fields(summary)
            self.assertEqual(project_id, "deepparser")
            self.assertEqual(project_label, "DeepParser")

    def test_infer_project_fields_uses_referenced_repo_when_cwd_is_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "Workspace"
            repo = workspace / "Parser-bench"
            (repo / ".git").mkdir(parents=True)
            session_path = write_simple_session(root, str(workspace), "session-repo-fallback")
            rows = [
                {
                    "timestamp": "2026-04-07T00:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "session-repo-fallback",
                        "timestamp": "2026-04-07T00:00:00Z",
                        "cwd": str(workspace),
                        "cli_version": "0.118.0",
                        "originator": "codex-tui",
                        "source": "cli",
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:01Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "user_message",
                        "message": f"check {repo / 'tests' / 'test_eval.py'}",
                    },
                },
            ]
            write_jsonl(session_path, rows)
            summary = parse_session(session_path)
            assert summary is not None
            summary.referenced_paths = [str(repo / "tests" / "test_eval.py")]
            project_id, project_label = infer_project_fields(summary)
            self.assertEqual(project_id, "parser-bench")
            self.assertEqual(project_label, "Parser-bench")

    def test_infer_project_fields_uses_textual_workspace_hint_when_repo_root_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "Workspace"
            session_path = write_simple_session(root, str(workspace), "session-text-hint")
            rows = [
                {
                    "timestamp": "2026-04-07T00:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "session-text-hint",
                        "timestamp": "2026-04-07T00:00:00Z",
                        "cwd": str(workspace),
                        "cli_version": "0.118.0",
                        "originator": "codex-tui",
                        "source": "cli",
                    },
                },
                {
                    "timestamp": "2026-04-07T00:00:01Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "user_message",
                        "message": "anlyze /home/ginnie/Workspace/PolarisConverter/POConvertLibrary_all_x64_20260126",
                    },
                },
            ]
            write_jsonl(session_path, rows)
            summary = parse_session(session_path)
            assert summary is not None
            project_id, project_label = infer_project_fields(summary)
            self.assertEqual(project_id, "polarisconverter")
            self.assertEqual(project_label, "polarisconverter")


    def test_parse_claude_code_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_path = Path(tmp) / "projects" / "-proj" / "aaaa-bbbb.jsonl"
            rows = [
                {
                    "type": "permission-mode",
                    "permissionMode": "default",
                    "sessionId": "aaaa-bbbb",
                },
                {
                    "type": "user",
                    "message": {"role": "user", "content": "api_key=sk-abcdefghijklmnopqrstuvwxyz123456 분석해줘"},
                    "sessionId": "aaaa-bbbb",
                    "timestamp": "2026-04-08T01:00:00Z",
                    "cwd": "/Users/seokihyeon/Desktop/Workspace/DeepParser",
                    "version": "2.1.94",
                    "entrypoint": "cli",
                    "uuid": "u1",
                },
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "internal reasoning"},
                            {"type": "text", "text": "## Key Outcomes\n- analysis done"},
                            {"type": "tool_use", "name": "Bash", "input": {"command": "ls -la"}},
                        ],
                    },
                    "sessionId": "aaaa-bbbb",
                    "timestamp": "2026-04-08T01:00:05Z",
                    "cwd": "/Users/seokihyeon/Desktop/Workspace/DeepParser",
                    "version": "2.1.94",
                    "entrypoint": "cli",
                    "uuid": "a1",
                },
            ]
            write_jsonl(session_path, rows)
            summary = parse_claude_code_session(session_path)
            assert summary is not None
            self.assertEqual(summary.session_id, "aaaa-bbbb")
            self.assertEqual(summary.source, "claude-code")
            self.assertEqual(summary.cwd, "/Users/seokihyeon/Desktop/Workspace/DeepParser")
            self.assertEqual(summary.cli_version, "2.1.94")
            self.assertIn("[REDACTED]", summary.user_messages[0])
            self.assertEqual(len(summary.exec_commands), 1)
            self.assertIn("ls -la", summary.exec_commands[0])
            # thinking blocks should not appear
            for turn in summary.turns:
                self.assertNotIn("internal reasoning", str(turn.get("text", "")))
            # renders correctly
            raw_ref = raw_reference_for_digest(raw_archive_relative_path("Archive/Codex Raw", summary), "")
            digest = render_digest_markdown(summary, "complete", raw_ref)
            self.assertIn("source: claude-code", digest)
            self.assertIn("analysis done", digest)
            raw_note = render_raw_archive_markdown(summary)
            self.assertIn("source: claude-code", raw_note)
            self.assertIn("claude-code", raw_note)  # tag

    def test_process_once_includes_claude_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / ".codex"
            claude_home = root / ".claude"
            vault_root = root / "vault"
            state_path = root / "state.json"

            # Create a Claude Code session
            cc_session = claude_home / "projects" / "-proj" / "cc-session.jsonl"
            rows = [
                {
                    "type": "user",
                    "message": {"role": "user", "content": "hello from claude code"},
                    "sessionId": "cc-session-1",
                    "timestamp": "2026-04-08T01:00:00Z",
                    "cwd": "/tmp/project",
                    "version": "2.1.94",
                    "entrypoint": "cli",
                    "uuid": "u1",
                },
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "## Key Outcomes\n- hello back"}],
                    },
                    "sessionId": "cc-session-1",
                    "timestamp": "2026-04-08T01:00:05Z",
                    "cwd": "/tmp/project",
                    "version": "2.1.94",
                    "entrypoint": "cli",
                    "uuid": "a1",
                },
            ]
            write_jsonl(cc_session, rows)
            old = time.time() - 360
            os.utime(cc_session, (old, old))

            args = Namespace(
                codex_home=str(codex_home),
                claude_home=str(claude_home),
                vault_root=str(vault_root),
                inbox_dir="Inbox/Codex",
                raw_archive_dir="Archive/Codex Raw",
                raw_filesystem_root="",
                state_path=str(state_path),
                days_back=7,
                idle_seconds=180,
                poll_seconds=30,
                write_raw_archive=False,
                once=True,
                writer_mode="filesystem",
                obsidian_rest_api_url="https://127.0.0.1:27124",
                obsidian_rest_api_key=None,
                obsidian_rest_api_key_env="OBSIDIAN_REST_API_KEY",
                obsidian_rest_api_insecure=False,
                obsidian_rest_api_cert=None,
            )

            processed, writes = process_once(args)
            self.assertEqual(processed, 1)
            self.assertEqual(writes, 1)
            inbox = vault_root / "Inbox" / "Codex"
            notes = list(inbox.glob("*.md"))
            self.assertEqual(len(notes), 1)
            content = notes[0].read_text(encoding="utf-8")
            self.assertIn("source: claude-code", content)
            self.assertIn("hello from claude code", content)


def write_simple_session(root: Path, cwd: str, session_id: str) -> Path:
    session_path = root / "sessions" / "2026" / "04" / "07" / f"{session_id}.jsonl"
    rows = [
        {
            "timestamp": "2026-04-07T00:00:00Z",
            "type": "session_meta",
            "payload": {
                "id": session_id,
                "timestamp": "2026-04-07T00:00:00Z",
                "cwd": cwd,
                "cli_version": "0.118.0",
                "originator": "codex-tui",
                "source": "cli",
            },
        },
        {
            "timestamp": "2026-04-07T00:00:01Z",
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "hello"},
        },
    ]
    write_jsonl(session_path, rows)
    return session_path


if __name__ == "__main__":
    unittest.main()
