"""Losslessly archive legacy Arrange turn results on a closed, offline DB copy.

Does not run at Core startup and never VACUUMs. Verify a candidate copy before
any replacement. Keep the untouched input for rollback until validated.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import sqlite3

from lamtools_core.runtime.arrange_history import (
    ARRANGE_ARCHIVE_DELETE_TRIGGER,
    LegacyArrangeResult,
    MAX_LEGACY_RAW_BYTES,
    pack_legacy_result,
    unpack_legacy_result,
)

_MIN_BYTES = 32 * 1024


@dataclass
class Report:
    moved_rows: int = 0
    skipped_rows: int = 0
    original_bytes: int = 0
    archived_bytes: int = 0


def migrate_copy(db_copy: Path, *, restore: bool = False) -> Report:
    """Apply or reverse the archive in one transaction; operate on a verified copy only."""
    path = db_copy.resolve(strict=True)
    if not path.is_file() or any(path.with_name(path.name + suffix).exists()
                                 for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Expected a closed, standalone SQLite copy (no sidecars)")
    out = Report()
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)) as db:
        if db.execute("PRAGMA encoding").fetchone()[0] != "UTF-8":
            raise ValueError("Expected a UTF-8 Core database copy")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN EXCLUSIVE")
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS core_arrange_result_archive (
                occurrence_id VARCHAR(64) NOT NULL PRIMARY KEY
                    REFERENCES core_arrange_occurrences(id) ON DELETE CASCADE,
                compressed BLOB NOT NULL, original_size INTEGER NOT NULL,
                sha256_hex VARCHAR(64) NOT NULL
            )""")
            db.execute(ARRANGE_ARCHIVE_DELETE_TRIGGER)
            if restore:
                _restore(db, out)
            else:
                _archive(db, out)
    return out


def _archive(db: sqlite3.Connection, out: Report) -> None:
    cursor = ""
    while row := db.execute(
        """SELECT o.id, length(CAST(o.result_json AS BLOB))
           FROM core_arrange_occurrences o LEFT JOIN core_arrange_result_archive a ON a.occurrence_id=o.id
           WHERE o.id>? AND o.status='completed' AND a.occurrence_id IS NULL
             AND length(CAST(o.result_json AS BLOB))>=?
           ORDER BY o.id LIMIT 1""", (cursor, _MIN_BYTES)
    ).fetchone():
        cursor, length = row
        if length > MAX_LEGACY_RAW_BYTES:
            out.skipped_rows += 1
            continue
        raw, = db.execute("SELECT CAST(result_json AS BLOB) FROM core_arrange_occurrences WHERE id=?", (cursor,)).fetchone()
        candidate = pack_legacy_result(raw)
        if candidate is None:
            out.skipped_rows += 1
            continue
        db.execute("INSERT INTO core_arrange_result_archive VALUES (?, ?, ?, ?)",
                   (cursor, candidate.compressed, candidate.original_size, candidate.sha256_hex))
        db.execute("UPDATE core_arrange_occurrences SET result_json='{}' WHERE id=?", (cursor,))
        out.moved_rows += 1
        out.original_bytes += candidate.original_size
        out.archived_bytes += len(candidate.compressed)


def _restore(db: sqlite3.Connection, out: Report) -> None:
    while row := db.execute(
        """SELECT a.occurrence_id, a.compressed, a.original_size, a.sha256_hex, o.result_json
           FROM core_arrange_result_archive a LEFT JOIN core_arrange_occurrences o ON o.id=a.occurrence_id
           ORDER BY a.occurrence_id LIMIT 1"""
    ).fetchone():
        occurrence, blob, size, fingerprint, stored = row
        if stored != "{}":
            raise ValueError("Archived result was changed or its occurrence is missing; not replacing it")
        original = unpack_legacy_result(LegacyArrangeResult(blob, size, fingerprint))
        db.execute("UPDATE core_arrange_occurrences SET result_json=? WHERE id=?", (original.decode("utf-8"), occurrence))
        db.execute("DELETE FROM core_arrange_result_archive WHERE occurrence_id=?", (occurrence,))
        out.moved_rows += 1
        out.original_bytes += size
        out.archived_bytes += len(blob)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline-copy", required=True, type=Path,
                        help="Closed standalone Core database COPY on the data drive, never the installed DB.")
    parser.add_argument("--restore", action="store_true", help="Recreate each original result byte for byte.")
    args = parser.parse_args()
    if os.name == "nt" and args.offline_copy.resolve().drive.casefold() == os.environ.get(
        "SystemDrive", "C:"
    ).casefold():
        parser.error("Place this closed backup copy on the data drive, not the system drive.")
    print(json.dumps(asdict(migrate_copy(args.offline_copy, restore=args.restore))))


if __name__ == "__main__":
    main()
