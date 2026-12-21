"""手动会话历史索引（P2）：Stop hook 之外的补索引入口。

用法：
  py scripts/session_index.py --work-root <项目根> [--thread-id <会话id>] [--core-db <core.db>]

缺省 --thread-id 时，只索引指定来源数据库中属于当前工作区的已结束、可见会话。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag_engine.session_indexer import core_db_path, index_session, visible_sessions
from rag_engine.runtime_options import load_runtime


def main() -> int:
    parser = argparse.ArgumentParser(description="Index session history into rag.db (P2)")
    parser.add_argument("--work-root", required=True, help="Project/work root (rag.db lives under its .lamtools/rag-index/)")
    parser.add_argument("--thread-id", default="", help="Session thread id (default: all sessions)")
    parser.add_argument("--core-db", default="", help="core.db path (default: LAMTOOLS_CORE_DB or {repo}/data/core.db)")
    parser.add_argument("--data-dir", default="", help="Optional Sunday host data/config directory")
    args = parser.parse_args()
    db_path = Path(args.core_db or core_db_path())
    try:
        runtime = load_runtime(args.work_root, args.data_dir or None)
        _, visible = visible_sessions(
            db_path, runtime.work_root, [args.thread_id] if args.thread_id else None,
            settled_only=True,
        )
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"无法打开指定来源或确认工作区：{type(exc).__name__}", flush=True)
        return 1
    if args.thread_id and not visible:
        print("指定会话不属于当前可见工作区，或仍在运行。", flush=True)
        return 1
    thread_ids = sorted(visible)

    total_indexed = 0
    total_chunks = 0
    failed = 0
    for thread_id in thread_ids:
        result = index_session(
            thread_id=thread_id, work_root=runtime.work_root, core_db=db_path, runtime=runtime,
        )
        if result.get("error"):
            failed += 1
            print(f"{thread_id}: {result['error']}", flush=True)
            continue
        total_indexed += result["indexed"]
        total_chunks += result["chunks"]
        print(
            f"{thread_id}: indexed={result['indexed']} chunks={result['chunks']} "
            f"watermark={result['watermark']}",
            flush=True,
        )
    print(f"done: {len(thread_ids)} sessions, {total_indexed} messages, {total_chunks} chunks", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
