"""Read-only report for the retired Constant database cleanup tool.

The old mutation path guessed image references from message text and pruned
the synchronization log. Do not enable it for a live or copied database.
This command requires an explicit path and never starts or stops Sunday.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.apply:
        parser.error("旧版数据库清理已停用；本工具只能生成只读统计。")

    try:
        db = args.db.resolve(strict=True)
        if not db.is_file():
            raise OSError("数据库路径不是文件")
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as connection:
            connection.execute("PRAGMA query_only=ON")
            images = connection.execute(
                "SELECT COUNT(*) FROM core_history_entries WHERE message_json LIKE '%data:image%'"
            ).fetchone()[0]
            events = connection.execute("SELECT COUNT(*) FROM core_sync_changes").fetchone()[0]
    except (OSError, sqlite3.Error) as error:
        parser.exit(2, f"无法读取数据库：{error}\n")

    print(f"只读统计：含内联图片的历史 {images} 条；同步记录 {events} 条。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
