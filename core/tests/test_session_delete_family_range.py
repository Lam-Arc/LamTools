"""Delete only the requested session family, even in a large history DB."""
import sqlite3
import time

import pytest
from sqlalchemy import event, select

from lamtools_core.app.core_db import (
    CoreHistoryEntry, CoreThreadOutline, CoreThreadSnapshotArtifact,
    CoreThreadSnapshotTurn, open_core_app_db,
)
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.session import SessionRecord


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [False, True], ids=["python", "native"])
async def test_session_family_delete_is_scoped(tmp_path, monkeypatch, native):
    if native:
        monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    else:
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    path = tmp_path / "core.db"
    db = await open_core_app_db(path)
    try:
        if native and not (db.rust_db and db.rust_db.is_active):
            pytest.skip("Native DB unavailable")
        if not native:
            assert not (db.rust_db and db.rust_db.is_active)
        store = CoreDbSessionStore(lambda: db)
        root = "QA_%"
        await store.create(SessionRecord(id=root, member_id="core", title="Remove", status="idle"))
        keep = ["qa_%:sub:lower", "QA_X:sub:wildcard", root + ":subject", root + ":sub;"]
        owned = [root, root + ":sub:worker:sub:child"]
        async with db.session_factory() as connection:
            connection.add_all([
                CoreHistoryEntry(thread_id=tid, seq=1, message_json={"role":"user","content":"hello"})
                for tid in keep + owned
            ])
            # No runtime/snapshot/history row exists for these three old derived records.
            connection.add(CoreThreadSnapshotArtifact(thread_id=root+":sub:artifact", artifact_id="a"))
            connection.add(CoreThreadSnapshotTurn(thread_id=root+":sub:turn", turn_id="t"))
            connection.add(CoreThreadOutline(thread_id=root+":sub:outline", char_limit=100,
                       revision=1, snapshot_seq=1, outline_json="{}", updated_at=1.0))
            connection.add(CoreThreadOutline(thread_id=keep[0], char_limit=100,
                       revision=1, snapshot_seq=1, outline_json="{}", updated_at=1.0))
            await connection.commit()
        # Populate irrelevant history without hydrating ORM objects.
        with sqlite3.connect(path) as connection:
            connection.executemany(
                "INSERT INTO core_history_entries(thread_id,seq,revision,message_json,created_at) VALUES(?, ?, 0, '{}', '2026-12-31')",
                ((f"unrelated-{i//100}", i%100+1) for i in range(20000)),
            )
        statements = []
        def capture(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT") and "FROM core_history_entries" in statement:
                statements.append((statement, parameters))
        event.listen(db.write_engine.sync_engine, "before_cursor_execute", capture)
        try:
            start = time.perf_counter()
            assert await store.delete(root)
            print(f"delete 20000 unrelated history rows native={native}: {(time.perf_counter()-start)*1000:.2f}ms")
        finally:
            event.remove(db.write_engine.sync_engine, "before_cursor_execute", capture)
        with sqlite3.connect(path) as connection:
            if not native:
                assert statements
                for sql, params in statements:
                    plan = connection.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
                    assert all("SEARCH" in x[3] for x in plan), plan
                    print(plan)
            assert connection.execute("SELECT count(*) FROM core_history_entries").fetchone()[0] == 20000 + len(keep)
            for tid in keep:
                assert connection.execute("SELECT count(*) FROM core_history_entries WHERE thread_id=?", (tid,)).fetchone()[0] == 1
            for table in ("core_thread_snapshot_artifacts", "core_thread_snapshot_turns", "core_thread_outlines"):
                assert connection.execute(f"SELECT count(*) FROM {table} WHERE thread_id>=? AND thread_id<?",
                                          (root+":sub:", root+":sub;")).fetchone()[0] == 0
            assert connection.execute("SELECT count(*) FROM core_thread_outlines WHERE thread_id=?", (keep[0],)).fetchone()[0] == 1
    finally:
        await db.close()

@pytest.mark.asyncio
async def test_large_project_delete_keeps_other_project_history(tmp_path, monkeypatch):
    from lamtools_core.app.core_session_store import delete_session_records
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    roots = [f"project-a-{i:03d}" for i in range(103)]
    retained = [roots[0] + ":subject", roots[-1] + ":sub;", "project-b:sub:worker"]
    try:
        async with db.session_factory() as connection:
            connection.add_all([
                CoreHistoryEntry(thread_id=tid, seq=1, message_json={})
                for tid in roots + [r + ":sub:orphan" for r in roots] + retained
            ])
            await connection.commit()
        await db.persistence.write(lambda connection: delete_session_records(connection, roots))
        async with db.session_factory() as connection:
            remaining = (await connection.scalars(select(CoreHistoryEntry.thread_id))).all()
        assert set(remaining) == set(retained)
    finally:
        await db.close()
