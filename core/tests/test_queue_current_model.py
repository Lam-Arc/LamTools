from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.live import runtime_tasks
from lamtools_core.app.live.context import CoreLiveContext
from lamtools_core.app.live_hub import CoreAppEventHub
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.runtime import RuntimeTaskRegistry
from lamtools_core.session import SessionRecord
from lamtools_core.app.live.queue_dispatch import _dispatch_next_queue_item

from .test_core_checkpoint_graph import _append_production_turn, _runtime, _tool_call_history


@pytest.mark.parametrize("last_model,new_model,expected", [
    ("model-a", "model-b", "model-b"),
    ("", "model-b", "model-b"),
    ("model-a", "", "model-a"),
])
async def test_queued_turn_uses_current_composer_model(tmp_path, monkeypatch, last_model, new_model, expected):
    db = await open_core_app_db(tmp_path / "queued-model.db")
    store = CoreDbSessionStore(lambda: db)
    context = CoreLiveContext(
        session_factory=db.session_factory, persistence=db.persistence, operations=OperationCatalog(),
        hub=CoreAppEventHub(), runtime_task_registry=RuntimeTaskRegistry(), runtime_state_store=db.runtime_state_store,
    )
    context.host.session_store = store
    start = AsyncMock()
    monkeypatch.setattr(runtime_tasks, "_start_runtime_task", start)
    try:
        await store.create(SessionRecord(id="source", member_id="core", title="Source", status="idle",
                                         metadata={"work_root": str(tmp_path)}))
        await _append_production_turn(db, "source", "old-turn", "original")
        await _runtime(db, "source", history=_tool_call_history("original"))
        state = await db.runtime_state_store.get("source")
        state.metadata["runtime_snapshot"] = {"model_id": last_model}
        await db.runtime_state_store.save(state)
        queued = await context.host.execute("queue.create", request_id=1, context=context, params={
            "thread_id": "source", "input": [{"type": "text", "text": "queued input"}],
            "model_id": "model-a", "include_snapshot": False,
        })
        assert queued.response["result"]["accepted"]
        if new_model:
            switched = await context.host.execute("session.composer.set", request_id=2, context=context, params={
                "thread_id": "source", "model_id": new_model,
            })
            assert switched.response["result"]["composer_state"]["model_id"] == new_model
        await _dispatch_next_queue_item(context=context, thread_id="source", work_root=str(tmp_path),
                                        completed_turn_id="old-turn")
        start.assert_awaited_once()
        launch = start.await_args.kwargs["runtime_start"]
        assert launch["text"] == "queued input"
        assert launch["model_id"] == expected
        assert launch["runtime_snapshot"]["model_id"] == expected
        async with db.session_factory() as session:
            events = await db.event_store.list_thread(session, thread_id="source")
        accepts = [event for event in events if event.method == "turn/accepted" and event.turn_id != "old-turn"]
        assert len(accepts) == 1
        assert accepts[0].payload["runtime_snapshot"]["model_id"] == expected
        assert sum(event.method == "queue/itemDispatched" for event in events) == 1
    finally:
        context.runtime_task_registry.clear()
        await db.close()
