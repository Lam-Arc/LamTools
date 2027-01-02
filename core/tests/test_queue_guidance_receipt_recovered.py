"""Actual Core RPC queue guidance uses both durable receipts on retry."""
import asyncio
import os
import pytest
from lamtools_core.app import open_core_app_db
from lamtools_core.app.rust_db import get_rust_db
from tests.test_sunday_history_archive import live, turn, call

@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["retry", "wrong_item", "wrong_turn", "wrong_text", "omitted_edit", "added_edit", "direct_receipt", "legacy_retry"])
async def test_queue_guidance_receipt(tmp_path, case):
    db = await open_core_app_db(tmp_path / "core.db")
    task = None
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = live(db)
        await turn(db, thread.id, "run", status="running")
        registry = ctx.host.runtime_task_registry
        task = asyncio.create_task(asyncio.sleep(60))
        assert registry.register(thread.id, task, run_id="run", turn_id="run")
        async def queue(text):
            result = await call(ctx, "queue.create", {"thread_id":thread.id, "input":[{"type":"text","text":text}]})
            return result["result"]["queue_item"]["queue_item_id"]
        a, b = await queue("original"), await queue("other")
        params = {"thread_id":thread.id,"turn_id":"run","queue_item_id":a,"client_message_id":"same-id","include_snapshot":False}
        if case != "added_edit":
            params["text"] = "edited"
        if case == "direct_receipt":
            result = await call(ctx,"turn.steer",{"thread_id":thread.id,"turn_id":"run","client_message_id":"same-id","input":[{"type":"text","text":"edited"}]})
            assert result["result"]["applied"]
            bad = await call(ctx, "queue.guide", params)
            assert "error" in bad, bad
            return
        first = await call(ctx, "queue.guide", params)
        assert first["result"]["applied"], first
        assert [e["method"] for e in first["result"]["events"]] == ["turn/steered","queue/itemDeleted"]
        assert registry.consume_guidance(thread.id,run_id="run") == ["original" if case == "added_edit" else "edited"]
        if case == "legacy_retry":
            # Exercise old receipt shape by removing only the new marker in a
            # Python event read; actual durable events and all routing are intact.
            original = ctx.persistence.find_client_event
            async def legacy(*args, **kwargs):
                event = await original(*args, **kwargs)
                if event is not None:
                    event.payload.pop("queue_guidance_edited", None)
                return event
            ctx.persistence.find_client_event = legacy
        change = {"wrong_item":{"queue_item_id":b},"wrong_turn":{"turn_id":"other-run"},
                  "wrong_text":{"text":"changed"},"omitted_edit":{"text":None},
                  "added_edit":{"text":"original"}}.get(case,{})
        replay = await call(ctx, "queue.guide", {**params, **change})
        if case in {"retry", "legacy_retry"}:
            assert replay["result"]["applied"] and replay["result"]["reason"] == "already_applied", replay
            assert [e["method"] for e in replay["result"]["events"]] == ["turn/steered","queue/itemDeleted"], replay
            assert [e["event_id"] for e in replay["result"]["events"]] == [e["event_id"] for e in first["result"]["events"]]
        else:
            assert "error" in replay, replay
        assert registry.consume_guidance(thread.id,run_id="run") == []
        async with db.session_factory() as session:
            rows = await db.persistence.list_thread(session, thread_id=thread.id)
            state = await db.persistence.load_metadata(session, thread.id)
        assert [e.method for e in rows if e.client_message_id == "same-id"] == ["turn/steered","queue/itemDeleted"]
        assert [i["queue_item_id"] for i in state["queue"]] == [b]
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        await db.close()
