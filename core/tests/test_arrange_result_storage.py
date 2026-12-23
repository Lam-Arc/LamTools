from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import sqlite3

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.runtime.arrange import ArrangeManager

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_arrange_preview_does_not_load_or_expose_saved_result(tmp_path):
    handle = await open_core_app_db(tmp_path / "synthetic.db")
    payload = {"name": "example", "payload": {"immutable_result": "x" * 32768}}
    try:
        manager = ArrangeManager(handle.arrange_store)
        job = await manager.create(thread_id="thread", work_root="synthetic", kind="routine",
                                   operation="example", payload={}, now=NOW,
                                   trigger={"type": "once", "run_at": NOW.isoformat()})
        (claim,) = await handle.arrange_store.claim_due(now=NOW, worker_id='test', lease_seconds=30, limit=1)
        await handle.arrange_store.complete_run(job_id=job.id, worker_id='test', now=NOW, result=payload,
                                                fencing_token=claim.fencing_token, execution_id=claim.execution_id)
        full = (await manager.list_occurrences(job_id=job.id))[0]
        preview = (await manager.list_occurrences(job_id=job.id, include_result=False))[0]
        assert full.result == payload
        assert preview.result == {}
        assert (preview.id, preview.status, preview.completed_at) == (
            full.id, full.status, full.completed_at
        )
    finally:
        await handle.close()



@pytest.mark.asyncio
async def test_old_snapshot_archive_is_lossless_through_core_rpc_and_rollback(tmp_path):
    from lamtools_core.app.durable_operations import register_durable_operations
    from lamtools_core.app.operation_catalog import OperationCatalog
    from lamtools_core.runtime.arrange_history_migration import migrate_copy
    from lamtools_core.runtime.goal import GoalManager, InMemoryGoalStore

    path = tmp_path / "synthetic-history.db"
    handle = await open_core_app_db(path)
    result = {
        "name": "turn.start", "status": "ok", "metadata": {"version": "historical"},
        "payload": {
            "thread_id": "legacy-thread", "run_id": "legacy-run", "message": "早先的结果",
            "snapshot": {"revision": 71, "items": [{"text": "早先的上下文\n" * 12000}]},
            "events": [{"id": "original-event", "metadata": {"unique": ["甲", "ab"]}}],
        },
    }
    try:
        manager = ArrangeManager(handle.arrange_store)
        job = await manager.create(thread_id="legacy-thread", work_root="synthetic", kind="routine",
                                   operation="turn.start", payload={"message": "test"}, now=NOW,
                                   trigger={"type": "once", "run_at": NOW.isoformat()})
        (claim,) = await handle.arrange_store.claim_due(now=NOW, worker_id="test", lease_seconds=30, limit=1)
        await handle.arrange_store.complete_run(
            job_id=job.id, worker_id="test", now=NOW, result=result,
            fencing_token=claim.fencing_token, execution_id=claim.execution_id,
        )
        oid = claim.occurrence_id
    finally:
        await handle.close()

    def raw_result() -> bytes:
        with closing(sqlite3.connect(path)) as db:
            return db.execute("SELECT CAST(result_json AS BLOB) FROM core_arrange_occurrences WHERE id=?",
                              (oid,)).fetchone()[0]

    original = raw_result()
    archive = migrate_copy(path)
    assert archive.moved_rows == 1
    assert archive.original_bytes == len(original)
    assert archive.archived_bytes < len(original) // 4
    assert raw_result() == b"{}"
    assert not migrate_copy(path).moved_rows

    handle = await open_core_app_db(path)
    try:
        catalog = OperationCatalog()
        register_durable_operations(
            catalog, goal_manager=GoalManager(InMemoryGoalStore()),
            arrange_manager=ArrangeManager(handle.arrange_store),
        )
        detail = await catalog.execute("arrange.occurrence.get", {"occurrence_id": oid})
        assert detail.payload["occurrence"]["result"] == result
        original_list = await catalog.execute("arrange.occurrence.list", {"job_id": job.id})
        assert original_list.payload["occurrences"][0]["result"] == result
        preview = await catalog.execute("arrange.occurrence.list", {"job_id": job.id, "include_result": False})
        assert preview.payload["occurrences"][0]["result"] == {}
    finally:
        await handle.close()

    assert migrate_copy(path, restore=True).moved_rows == 1
    assert raw_result() == original
    assert not migrate_copy(path, restore=True).moved_rows
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert migrate_copy(path).moved_rows == 1
    from lamtools_core.app.core_session_store import delete_session_records
    handle = await open_core_app_db(path)
    try:
        await handle.persistence.write(lambda db: delete_session_records(db, ["legacy-thread"]))
        assert await handle.arrange_store.get_occurrence(oid) is None
    finally:
        await handle.close()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM core_arrange_result_archive").fetchone() == (0,)


def test_canonical_turn_pointer_only_replaces_persisted_arrange_snapshot():
    from lamtools_core.runtime.arrange_history import turn_snapshot_fields

    snapshot = {"revision": 99, "items": [{"text": "history unchanged"}]}
    target = {"thread_id": "thread", "run_id": "run", "turn_id": "thread:turn:run"}
    assert turn_snapshot_fields(snapshot, arranged=True, persisted=True, **target) == {
        "snapshot_ref": {"kind": "core-turn", **target},
    }
    assert turn_snapshot_fields(snapshot, arranged=False, persisted=True, **target) == {"snapshot": snapshot}
    assert turn_snapshot_fields(snapshot, arranged=True, persisted=False, **target) == {"snapshot": snapshot}


def test_migration_refuses_an_active_wal_copy_and_keeps_bytes(tmp_path):
    from lamtools_core.runtime.arrange_history_migration import migrate_copy

    path = tmp_path / "synthetic.db"
    path.write_bytes(b"synthetic marker must remain")
    path.with_name(path.name + "-wal").touch()
    with pytest.raises(ValueError, match="no sidecars"):
        migrate_copy(path)
    assert path.read_bytes() == b"synthetic marker must remain"


def test_corrupt_or_unrepresentable_legacy_payload_never_silently_becomes_empty():
    from dataclasses import replace
    import json
    from lamtools_core.runtime.arrange_history import pack_legacy_result, unpack_legacy_result

    assert pack_legacy_result(b'{"name":"other","payload":{"snapshot":{"preserve":1}}}') is None
    assert pack_legacy_result(b"broken") is None
    raw = json.dumps({"name": "turn.start", "payload": {"snapshot": {"content": "s" * 4096}}}).encode()
    stored = pack_legacy_result(raw)
    assert stored is not None
    assert unpack_legacy_result(stored) == raw
    for broken in (
        replace(stored, compressed=stored.compressed[:-2]),
        replace(stored, sha256_hex="0" * 64),
        replace(stored, original_size=stored.original_size - 1),
    ):
        with pytest.raises(ValueError):
            unpack_legacy_result(broken)



@pytest.mark.asyncio
async def test_real_arranged_turn_persists_reference_and_keeps_normal_turn_response(tmp_path, monkeypatch):
    from lamtools_core.app.default_agent import CoreAgentPaths, CoreAgentSpec, create_core_agent_operations
    from lamtools_core.app.live_hub import CoreAppEventHub
    from lamtools_core.llm import LLMStreamEvent

    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    root.mkdir()
    handle = await open_core_app_db(tmp_path / "synthetic-turns.db")

    class SyntheticModel:
        async def complete(self, request):
            raise AssertionError("The fixture must run the real streaming path")

        async def stream(self, request):
            yield LLMStreamEvent(kind="content_delta", content="The synthetic scheduled report.")
            yield LLMStreamEvent(kind="done")

    try:
        await handle.project_store.create(root)
        operations = create_core_agent_operations(
            spec=CoreAgentSpec(), paths=CoreAgentPaths(data_dir=tmp_path / "data", work_root=root),
            model_provider=SyntheticModel(), db_session_factory=handle.session_factory,
            app_event_store=handle.event_store, thread_snapshot_store=handle.snapshot_store,
            runtime_state_store=handle.runtime_state_store, app_event_hub=CoreAppEventHub(),
        )
        normal = await operations.execute("turn.start", {"thread_id": "ordinary", "message": "fixture"})
        assert normal.status == "ok"
        assert "snapshot" in normal.payload and "snapshot_ref" not in normal.payload

        manager = ArrangeManager(handle.arrange_store)
        job = await manager.create(thread_id="arrangement-owner", work_root=str(root), kind="routine",
                                   operation="turn.start", payload={"message": "fixture"}, now=NOW,
                                   session_strategy="new", trigger={"type": "once", "run_at": NOW.isoformat()})
        runtime_thread = "scheduled-new-thread"
        (claim,) = await handle.arrange_store.claim_due(now=NOW, worker_id="test", lease_seconds=300, limit=1)
        occurrence = claim.occurrence_id
        turn = f"{runtime_thread}:turn:{occurrence}"
        arranged = await operations.execute(
            "turn.start", {"thread_id": runtime_thread, "message": "fixture", "run_id": occurrence,
                           "turn_id": turn, "work_root": str(root)},
            metadata={"source": "arrange", "arrange_job_id": job.id, "occurrence_id": occurrence},
        )
        assert arranged.status == "ok"
        assert "snapshot" not in arranged.payload
        assert arranged.payload["snapshot_ref"] == {
            "kind": "core-turn", "thread_id": runtime_thread, "run_id": occurrence, "turn_id": turn,
        }
        assert arranged.payload["events"] and arranged.payload["run_items"]
        assert arranged.payload["message"] == "The synthetic scheduled report."
        await handle.arrange_store.complete_run(
            job_id=job.id, worker_id="test", now=NOW,
            result={"name": arranged.name, "status": arranged.status, "payload": arranged.payload,
                    "metadata": arranged.metadata},
            fencing_token=claim.fencing_token, execution_id=claim.execution_id,
        )
        saved = await manager.get_occurrence(occurrence)
        assert saved.result["payload"] == arranged.payload
        async with handle.session_factory() as db:
            canonical = await handle.snapshot_store.load(db, runtime_thread)
        assert canonical["thread_id"] == runtime_thread
        assert "The synthetic scheduled report." in str(canonical)

        from lamtools_core.app.core_session_store import delete_session_records
        await handle.persistence.write(lambda db: delete_session_records(db, [runtime_thread]))
        async with handle.session_factory() as db:
            deleted = await handle.snapshot_store.load(db, runtime_thread)
        assert "The synthetic scheduled report." not in str(deleted)
        still = await manager.get_occurrence(occurrence)
        assert still.result["payload"] == arranged.payload
        assert "snapshot" not in still.result["payload"]
        await handle.persistence.write(lambda db: delete_session_records(db, [job.thread_id]))
        assert await manager.get_occurrence(occurrence) is None
    finally:
        await handle.close()
