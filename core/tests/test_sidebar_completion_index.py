"""The sidebar completion lookup must not sort an entire completed history."""
import sqlite3
from contextlib import closing

import pytest
from sqlalchemy import event

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreThreadSnapshot, CoreThreadSnapshotTurn
from lamtools_core.app.core_session_store import CoreDbSessionStore


@pytest.mark.asyncio
@pytest.mark.parametrize('upgrade', [False, True])
async def test_completion_lookup_uses_bounded_latest_turn_index(tmp_path, upgrade):
    path = tmp_path / "completion-index.db"
    db = await open_core_app_db(path)
    try:
        async with db.session_factory() as connection:
            connection.add(CoreThreadSnapshot(thread_id="chat", snapshot_seq=0, snapshot_json={}))
            connection.add_all([
                CoreThreadSnapshotTurn(thread_id="chat", turn_id=f"turn-{seq:04}", seq=seq, status="completed")
                for seq in range(200)
            ] + [
                CoreThreadSnapshotTurn(thread_id="chat", turn_id="z-tie", seq=199, status="done"),
                CoreThreadSnapshotTurn(thread_id="chat", turn_id="paused", seq=205, status="paused"),
            ])
            await connection.commit()
    finally:
        await db.close()
    # Simulate a database which predates this index, without changing its schema version.
    if upgrade:
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("DROP INDEX IF EXISTS idx_core_snapshot_turns_latest_completed")

    db = await open_core_app_db(path)
    try:
        queries = []
        def capture(_conn, _cursor, statement, parameters, _context, _many):
            if "core_thread_snapshot_turns" in statement and "ORDER BY" in statement:
                queries.append((statement, parameters))
        event.listen(db.engine.sync_engine, "before_cursor_execute", capture)
        try:
            assert await CoreDbSessionStore(lambda: db).list_completion_ids(["chat", "missing"]) == {"chat": "z-tie"}
        finally:
            event.remove(db.engine.sync_engine, "before_cursor_execute", capture)
        assert len(queries) == 1
        with closing(sqlite3.connect(path)) as connection:
            plan = connection.execute("EXPLAIN QUERY PLAN " + queries[0][0], queries[0][1]).fetchall()
        assert any("idx_core_snapshot_turns_latest_completed" in row[3] for row in plan), plan
        assert not any("TEMP B-TREE" in row[3] for row in plan), plan
    finally:
        await db.close()

