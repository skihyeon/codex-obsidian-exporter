#!/usr/bin/env python3
"""Prepare and apply chunked raw-note backfills for Obsidian."""

from __future__ import annotations

import argparse
import json
import ssl
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
PARENT_DIR = SCRIPT_DIR.parent
if str(PARENT_DIR) not in sys.path:
    sys.path.insert(0, str(PARENT_DIR))

from codex_obsidian_exporter.exporter import (
    iter_recent_session_files,
    parse_session,
    raw_archive_relative_path,
    render_raw_archive_markdown,
    write_via_rest_api_if_changed,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Chunk raw-note generation into smaller batches.")
    parser.add_argument("--codex-home", default=str(Path.home() / ".codex"))
    parser.add_argument("--days-back", type=int, default=30)
    parser.add_argument("--chunks", type=int, default=10)
    parser.add_argument("--chunk-index", type=int, default=1, help="1-based chunk index to apply")
    parser.add_argument(
        "--manifest-path",
        default=str(Path.home() / "Library" / "Application Support" / "CodexObsidianExporter" / "raw_chunks_manifest.json"),
    )
    parser.add_argument("--raw-archive-dir", default="Archive/Codex Raw")
    parser.add_argument("--obsidian-rest-api-url", default="https://127.0.0.1:27124")
    parser.add_argument("--obsidian-rest-api-key", required=True)
    parser.add_argument("--obsidian-rest-api-insecure", action="store_true")
    parser.add_argument("--prepare-only", action="store_true")
    return parser.parse_args()


def build_manifest(args: argparse.Namespace) -> dict:
    codex_home = Path(args.codex_home).expanduser()
    sessions = []
    for session_path in iter_recent_session_files(codex_home, args.days_back):
        summary = parse_session(session_path)
        if summary is None:
            continue
        sessions.append(
            {
                "session_id": summary.session_id,
                "session_path": str(session_path),
                "raw_relative_path": str(raw_archive_relative_path(args.raw_archive_dir, summary)),
            }
        )
    sessions.sort(key=lambda item: item["raw_relative_path"])
    chunks = [[] for _ in range(args.chunks)]
    for idx, item in enumerate(sessions):
        chunks[idx % args.chunks].append(item)
    return {"chunks": chunks, "days_back": args.days_back, "raw_archive_dir": args.raw_archive_dir}


def save_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def load_manifest(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def apply_chunk(args: argparse.Namespace, manifest: dict) -> tuple[int, int]:
    idx = args.chunk_index - 1
    chunk = manifest["chunks"][idx]
    ctx = ssl._create_unverified_context() if args.obsidian_rest_api_insecure else ssl.create_default_context()
    processed = 0
    writes = 0
    for item in chunk:
        summary = parse_session(Path(item["session_path"]))
        if summary is None:
            continue
        rel = Path(item["raw_relative_path"])
        content = render_raw_archive_markdown(summary)
        if write_via_rest_api_if_changed(
            base_url=args.obsidian_rest_api_url,
            api_key=args.obsidian_rest_api_key,
            context=ctx,
            relative_path=rel,
            content=content,
        ):
            writes += 1
        processed += 1
    return processed, writes


def main() -> int:
    args = parse_args()
    manifest_path = Path(args.manifest_path).expanduser()
    manifest = build_manifest(args)
    save_manifest(manifest_path, manifest)
    if args.prepare_only:
        print(json.dumps({"manifest": str(manifest_path), "chunks": len(manifest["chunks"])}, ensure_ascii=False))
        return 0
    processed, writes = apply_chunk(args, manifest)
    print(json.dumps({"chunk_index": args.chunk_index, "processed": processed, "writes": writes}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
