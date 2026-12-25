from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreThreadSnapshot, CoreThreadSnapshotItem, CoreThreadSnapshotTurn
from lamtools_core.app.live.runtime_tasks import _ensure_turn_terminal
from lamtools_core.app.live.recovery import _turn_is_terminal
from lamtools_core.app.queue_state import effective_thread_status, latest_active_turn_id


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [False, True])
async def test_terminal_guard_metadata_has_same_decisions_as_full_snapshot(tmp_path, monkeypatch, native):
    if not native:
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(str(tmp_path / "terminal.db"))
    try:
        store = db.snapshot_store
        if native and not (store._rust_db and store._rust_db.is_active):
            pytest.skip("matching native database library unavailable")
        # Legacy metadata and current rows both carry the same guard-relevant
        # data. Include a large body which must not be loaded by the guard.
        cases = [
            ("empty_queue", "completed", "completed", False, False, False),
            ("queued_completed", "completed", "completed", True, False, False),
            ("queued_paused", "paused", "paused", True, False, False),
            ("queued_waiting", "waiting", "waiting", True, False, True),
            ("queued_running", "running", "running", True, False, False),
            ("other_active", "running", "completed", True, True, False),
            ("stale_running", "running", "completed", True, False, False),
            ("failed", "failed", "failed", True, False, False),
            ("split_turn", "running", "running", True, False, False),
            ("orphan_approval", "running", "completed", True, False, False),
        ]
        async with db.session_factory() as session:
            for name, status, turn_status, queued, other, waiting in cases:
                state = store.projector.empty(name)
                state["queue"] = [{"queue_item_id": "q", "status": "queued"}] if queued else []
                state["status"] = state["core"]["status"] = status
                # Use the normal read repair and current split turn model.
                turns = {"t": {"turn_id": "t", "status": turn_status, "last_seq": 2, "items": ["i"]}}
                if other:
                    turns["other"] = {"turn_id": "other", "status": "running", "last_seq": 3}
                if name == "orphan_approval":
                    turns["orphan"] = {"turn_id": "orphan", "status": "running", "last_seq": 3, "last_kind": "approval_response", "items": []}
                if name == "split_turn":
                    turn = turns.pop("t")
                    session.add(CoreThreadSnapshotTurn(thread_id=name, turn_id="t", seq=2, status=turn_status, core_turn_json=turn, app_turn_json=turn))
                state["turns"] = dict(turns)
                state["core"]["turns"] = dict(turns)
                if waiting:
                    state["core"]["requests"] = {"r": {"turn_id": "t", "status": "open"}}
                session.add(CoreThreadSnapshot(thread_id=name, snapshot_seq=3, revision=3, snapshot_json=state))
                session.add(CoreThreadSnapshotItem(thread_id=name, item_id="i", seq=1, item_type="message", item_json={"type": "message", "text": "body" * 32768, "turn_id": "t", "status": "completed"}))
            await session.commit()

        async def decision(loader, thread_id):
            sink = AsyncMock(return_value=object())
            monkeypatch.setattr("lamtools_core.app.live.events._append_run_item", sink)
            async def write(fn):
                return await fn(None)
            full = AsyncMock(side_effect=AssertionError("guard must not read full body"))
            context = SimpleNamespace(
                session_factory=db.session_factory,
                persistence=SimpleNamespace(load_metadata=loader, load=full, write=write),
                hub=SimpleNamespace(publish=AsyncMock()),
            )
            await _ensure_turn_terminal(context=context, thread_id=thread_id, turn_id="t")
            full.assert_not_awaited()
            if sink.await_count:
                assert sink.await_count == context.hub.publish.await_count == 1
                result = sink.call_args.kwargs["event"].to_dict()
                # The equivalent calls create separate timestamps.
                result.pop("created_at_ms", None)
                return result
            assert context.hub.publish.await_count == 0
            return None

        def guard_signature(snapshot):
            return (
                snapshot.get("queue"), effective_thread_status(snapshot),
                latest_active_turn_id({"core": snapshot.get("core") or {}, "turns": snapshot.get("turns", {})}),
                _turn_is_terminal(snapshot, "t"),
            )

        for name in [case[0] for case in cases] + ["missing_thread"]:
            async with db.session_factory() as session:
                full_snapshot = await store.load(session, name)
            async with db.session_factory() as session:
                metadata_snapshot = await store.load_metadata(session, name)
            assert guard_signature(full_snapshot) == guard_signature(metadata_snapshot), name
            expected = await decision(store.load, name)
            observed = await decision(store.load_metadata, name)
            assert observed == expected, name
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_terminal_guard_read_exception_remains_visible(tmp_path):
    db = await open_core_app_db(str(tmp_path / "terminal-error.db"))
    try:
        failure = RuntimeError("database read failed")
        context = SimpleNamespace(
            session_factory=db.session_factory,
            persistence=SimpleNamespace(
                load_metadata=AsyncMock(side_effect=failure),
                load=AsyncMock(side_effect=AssertionError("unexpected full-load fallback")),
                write=AsyncMock(),
            ),
            hub=SimpleNamespace(publish=AsyncMock()),
        )
        with pytest.raises(RuntimeError, match="database read failed") as caught:
            await _ensure_turn_terminal(context=context, thread_id="t", turn_id="turn")
        assert caught.value is failure
        context.persistence.write.assert_not_awaited()
        context.hub.publish.assert_not_awaited()
    finally:
        await db.close()
