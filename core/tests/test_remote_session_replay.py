from types import SimpleNamespace
from contextlib import asynccontextmanager

import pytest

from lamtools_core.app.live.threads import handle_thread_resume_operation


@pytest.mark.asyncio
async def test_remote_replay_applies_byte_budget_without_loading_snapshot():
    @asynccontextmanager
    async def session():
        yield None

    class Event:
        def __init__(self, seq):
            self.seq = seq

        def to_dict(self):
            return {"seq": self.seq, "payload": "x" * 45_000}

    async def list_after(db, *, thread_id, after_seq, limit, replay_page_bytes):
        assert replay_page_bytes == 65_536
        return [Event(seq) for seq in range(after_seq + 1, 6)][:limit]

    context = SimpleNamespace(host=None, session_factory=session, persistence=SimpleNamespace(list_after=list_after))
    params = {"thread_id": "thread-1", "include_snapshot": False, "replay_page_bytes": 65_536}
    first = await handle_thread_resume_operation(request_id=1, params={**params, "last_seen_seq": 3}, context=context)
    second = await handle_thread_resume_operation(request_id=2, params={**params, "last_seen_seq": 4}, context=context)
    assert [row["seq"] for row in first.response["result"]["events"]] == [4]
    assert first.response["result"]["has_more"] is True
    assert [row["seq"] for row in second.response["result"]["events"]] == [5]
    assert second.response["result"]["has_more"] is False

    async def after_prune(db, *, thread_id, after_seq, limit, replay_page_bytes):
        assert replay_page_bytes == 65_536
        return [Event(5)]

    context.persistence.list_after = after_prune
    pruned = await handle_thread_resume_operation(request_id=3, params={**params, "last_seen_seq": 3}, context=context)
    assert pruned.response["result"]["snapshot_required"] is True
    assert pruned.response["result"]["events"] == []
    assert pruned.response["result"]["next_after_seq"] == 3

@pytest.mark.asyncio
async def test_native_hint_keeps_exact_python_replay_and_old_native_compatibility(tmp_path):
    import json
    import sqlite3
    from lamtools_core.app.rust_db import RustCoreDb
    from lamtools_core.app.event_store import SqlAlchemyAppEventStore
    from lamtools_core.app.persistence_host import AppPersistenceHost

    path = tmp_path / "events.db"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA synchronous=OFF")  # Scratch fixture only.
        conn.executescript("""
          CREATE TABLE core_app_events (
            event_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, seq INT NOT NULL,
            turn_id TEXT, item_id TEXT, parent_item_id TEXT, client_message_id TEXT,
            payload_json TEXT NOT NULL, method TEXT NOT NULL, workspace_id TEXT NOT NULL,
            entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, event_seq INT NOT NULL,
            revision INT NOT NULL, event_type TEXT NOT NULL, created_at TEXT
          );
          CREATE UNIQUE INDEX idx_fixture_event_seq ON core_app_events(thread_id, seq);
        """)
        def insert(thread, seq, payload):
            conn.execute("INSERT INTO core_app_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                f"{thread}-{seq}", thread, seq, None, None, None, None, json.dumps(payload, ensure_ascii=True),
                "core/runItem", "", "thread.event", thread, seq, seq, "core/runItem", "2026-12-25 02:00:00",
            ))
        for seq in range(1, 34):
            insert("small", seq, {"nested": ["\u4e2d\\\n\"", None, 1.2e-9]})
            insert("moderate", seq, {"result": "x" * 32768})
        insert("oversize", 1, {"result": "x" * 65537})
        insert("oversize", 2, {})
        insert("gap_first", 2, {"result": "x" * 70000})
        insert("gap_first", 3, {})
        insert("gap_later", 1, {"result": "small"})
        insert("gap_later", 3, {"result": "x" * 70000})
        insert("pairs", 1, [["x", "x" * 65537], ["x", "b"]])
        insert("pairs", 2, {"value": "small"})
        # Exact wire-byte equality, adjusted to this real envelope's overhead.
        probe_store = SqlAlchemyAppEventStore(None)
        row = {"event_id": "exact-1", "thread_id": "exact", "seq": 1, "payload": {"text": ""},
               "method": "core/runItem", "workspace_id": "", "entity_type": "thread.event",
               "entity_id": "exact", "event_seq": 1, "revision": 1, "event_type": "core/runItem",
               "created_at": "2026-12-25 02:00:00"}
        overhead = len(json.dumps(probe_store._envelope_from_dict(row).to_dict(), ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8")) + 1
        insert("exact", 1, {"text": "x" * (65536 - overhead)})
        insert("exact", 2, {"text": "x"})
        conn.commit()

    rust = RustCoreDb.try_open(path)
    if rust is None:
        pytest.skip("matching native Rust database not available")
    counts = []

    class Native:
        is_active = True
        def __init__(self, ignore_hint):
            self.ignore_hint = ignore_hint
        async def call(self, method, payload):
            payload = dict(payload)
            if self.ignore_hint:
                payload.pop("replay_page_bytes", None)  # Older native dispatch ignored unknown fields.
            rows = await rust.call(method, payload)
            counts.append((self.ignore_hint, len(rows)))
            return rows

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(in_transaction=lambda: False, new=[], dirty=[], deleted=[])

    def context(old):
        store = SqlAlchemyAppEventStore(None, rust_db=Native(old))
        return SimpleNamespace(host=None, session_factory=session,
                               persistence=AppPersistenceHost(store, None))

    cases = [
        ("small", 32, 0), ("small", 5, 25), ("moderate", 32, 0),
        ("oversize", 32, 0), ("gap_first", 32, 0), ("gap_later", 32, 0),
        ("pairs", 32, 0), ("exact", 32, 0),
    ]
    try:
        for thread, limit, after in cases:
            params = {"thread_id": thread, "include_snapshot": False, "replay_page_bytes": 65536,
                      "limit": limit, "last_seen_seq": after}
            before = await handle_thread_resume_operation(request_id=1, params=params, context=context(True))
            after_reply = await handle_thread_resume_operation(request_id=1, params=params, context=context(False))
            assert after_reply.response == before.response
            old, new = counts[-2:]
            assert old[0] and not new[0] and new[1] <= old[1]
            if thread == "moderate":
                assert old[1] == 33 and new[1] == 3
            if thread == "oversize":
                assert old[1] == 2 and new[1] == 1
                assert after_reply.response["result"]["snapshot_required"]
            if thread == "exact":
                assert len(after_reply.response["result"]["events"]) == 1
                event = after_reply.response["result"]["events"][0]
                assert len(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1 == 65536
    finally:
        rust.close()
