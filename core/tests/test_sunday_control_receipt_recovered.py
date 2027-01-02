"""Exercise Shell HTTP receipt validation through durable Core events."""
import os
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from lamtools_core.app import open_core_app_db
from lamtools_core.app.event_store import AppEventInput
from lamtools_core.app.rust_db import get_rust_db
from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router
from tests.test_sunday_history_archive import live, turn

@pytest.mark.asyncio
@pytest.mark.parametrize("op", ["guide", "resume"])
@pytest.mark.parametrize("current", ["old", "new"])
async def test_conflicting_receipt_never_acknowledged(tmp_path, op, current):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = live(db)
        await turn(db, thread.id, "old", status="running" if current == "old" else "completed")
        events = [AppEventInput(thread_id=thread.id, turn_id="old",
            method="turn/steered" if op == "guide" else "turn/started", client_message_id="stable",
            payload=({"type":"turn","input":[{"type":"text","text":"original"}],"guidance_id":"stable"}
                     if op == "guide" else {"status":"running","resumed":True,"run_id":"old-run"}))]
        if op == "resume":
            events.append(AppEventInput(thread_id=thread.id, turn_id="old", method="turn/steered",
                client_message_id="resume-guide:stable", payload={"type":"turn", "input":[{"type":"text","text":"original"}],
                    "guidance_id":"resume-guide:stable"}))
        await db.persistence.append_batch_atomic(app_events=events, project_snapshot=False)
        if current == "new":
            await turn(db, thread.id, "new", status="running")
        api = FastAPI()
        key = SundayApiKey(tmp_path / "api.key")
        api.include_router(create_sunday_router(key=key, context=lambda:ctx))
        headers = {"Authorization":"Bearer " + key.read()}
        body = {"thread_id":thread.id,"turn_id":"old","text":"original","client_message_id":"stable"}
        async with AsyncClient(transport=ASGITransport(app=api),base_url="http://test") as client:
            url = "/api/sunday/v1/operations/conversation." + op
            before = await client.post(url,headers=headers,json=body)
            assert before.status_code == 200, before.text
            changed = await client.post(url,headers=headers,json={**body,"text":"DIFFERENT"})
            assert changed.status_code == 409, changed.text
            if current == "new":
                wrong = await client.post(url,headers=headers,json={**body,"turn_id":"new"})
                assert wrong.status_code == 409, wrong.text
            again = await client.post(url,headers=headers,json=body)
            assert again.status_code == 200, again.text
        async with db.session_factory() as session:
            rows = await db.persistence.list_after(session, thread_id=thread.id,after_seq=0)
        assert len([e for e in rows if e.client_message_id == "stable"]) == 1
    finally:
        await db.close()

@pytest.mark.asyncio
async def test_first_guide_and_conflicting_concurrent_request(tmp_path):
    import asyncio
    task = None
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = live(db)
        await turn(db, thread.id, "run", status="running")
        registry = ctx.host.runtime_task_registry
        task=asyncio.create_task(asyncio.sleep(60))
        assert registry.register(thread.id,task,run_id="run",turn_id="run")
        api=FastAPI()
        key=SundayApiKey(tmp_path / "api.key")
        api.include_router(create_sunday_router(key=key, context=lambda:ctx))
        headers={"Authorization":"Bearer " + key.read()}
        body={"thread_id":thread.id,"turn_id":"run","client_message_id":"same-id"}
        url="/api/sunday/v1/operations/conversation.guide"
        async with AsyncClient(transport=ASGITransport(app=api),base_url="http://test") as client:
            replies=await asyncio.gather(*[client.post(url,headers=headers,json={**body,"text":text}) for text in ["one","two"]])
            assert sorted(r.status_code for r in replies)==[200,409], [r.text for r in replies]
            winner = ["one","two"][next(i for i,r in enumerate(replies) if r.status_code==200)]
            assert registry.consume_guidance(thread.id,run_id="run")==[winner]
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            registry.release_run(thread.id,run_id="run")
            task=asyncio.create_task(asyncio.sleep(60))
            assert registry.register(thread.id,task,run_id="run",turn_id="run")
            retry=await client.post(url,headers=headers,json={**body,"text":winner})
            assert retry.status_code==200, retry.text
            assert registry.consume_guidance(thread.id,run_id="run")==[]
        async with db.session_factory() as session:
            rows=await db.persistence.list_after(session,thread_id=thread.id,after_seq=0)
        assert len([e for e in rows if e.client_message_id=="same-id"])==1
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        await db.close()
