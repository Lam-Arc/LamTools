import asyncio
from unittest.mock import AsyncMock
from lamtools_core.app import open_core_app_db
from lamtools_core.app.live import runtime_tasks
from lamtools_core.app.live.background import wait_live_background_tasks
from lamtools_core.app.live.queue import handle_queue_create_operation, handle_queue_guidance_operation
from tests.test_sunday_history_archive import live, turn

async def test_stale_guide_after_completion_wakes_existing_queue_once(tmp_path, monkeypatch):
    db = await open_core_app_db(tmp_path / "queue.db")
    ctx = live(db)
    start = AsyncMock()
    try:
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        await turn(db, thread.id, "old-turn")
        queued = await handle_queue_create_operation(request_id=1, context=ctx, params={
            "thread_id": thread.id, "input": [{"type":"text","text":"original"}], "include_snapshot":False})
        item = queued.response["result"]["queue_item"]["queue_item_id"]
        monkeypatch.setattr(runtime_tasks, "_start_runtime_task", start)
        params = {"thread_id":thread.id,"turn_id":"old-turn","queue_item_id":item,"include_snapshot":False}
        edited = await handle_queue_guidance_operation(request_id=2,context=ctx,params={**params,"text":"draft"})
        assert not edited.response["result"]["applied"]
        await asyncio.wait_for(wait_live_background_tasks(),5)
        start.assert_not_awaited()
        result = await handle_queue_guidance_operation(request_id=3,context=ctx,params=params)
        assert not result.response["result"]["applied"]
        await asyncio.wait_for(wait_live_background_tasks(),5)
        start.assert_awaited_once()
        assert start.await_args.kwargs["runtime_start"]["text"] == "original"
        await handle_queue_guidance_operation(request_id=4,context=ctx,params=params)
        await asyncio.wait_for(wait_live_background_tasks(),5)
        start.assert_awaited_once()
        async with db.session_factory() as session:
            events = await db.event_store.list_thread(session,thread_id=thread.id)
        assert sum(e.method=="queue/itemDispatched" and e.item_id==item for e in events)==1
    finally:
        ctx.runtime_task_registry.clear()
        await db.close()
