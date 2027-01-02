"""Stable Shell message IDs must recover the committed receipt after a turn ends."""
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreAppEvent
from lamtools_core.app.event_store import AppEventInput
from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router
from test_sunday_history_archive import live, turn


@pytest.mark.asyncio
@pytest.mark.parametrize("operation,method", [
    ("conversation.guide", "turn/steered"),
    ("conversation.resume", "turn/started"),
])
async def test_shell_recovers_exact_finished_turn_receipt(tmp_path, monkeypatch, operation, method):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = live(db)
        await turn(db, thread.id, "old")
        # Durable source receipt from the accepted command; the execution has
        # settled by the time a disconnected client replays its message ID.
        await db.persistence.append_batch_atomic(app_events=[AppEventInput(
            thread_id=thread.id, turn_id="old", method=method, client_message_id="retry-id",
            payload=({"type":"turn", "input":[{"type":"text","text":"continue"}]}
                     if method == "turn/steered" else {"status":"running", "resumed":True, "run_id":"old-run"}),
        )], project_snapshot=False)
        # Resume commits its supplement as a distinct steering receipt.
        if operation == "conversation.resume":
            await db.persistence.append_batch_atomic(app_events=[AppEventInput(
                thread_id=thread.id, turn_id="old", method="turn/steered",
                client_message_id="resume-guide:retry-id",
                payload={"type":"turn", "input":[{"type":"text","text":"continue"}]},
            )], project_snapshot=False)
        await db.persistence.append_batch_atomic(app_events=[AppEventInput(
            thread_id=thread.id, turn_id="old", method="turn/started", client_message_id="initial-id",
            payload={"status":"running", "run_id":"initial-run"},
        )], project_snapshot=False)
        await turn(db, thread.id, "new")
        api = FastAPI()
        key = SundayApiKey(tmp_path / "api.key")
        api.include_router(create_sunday_router(key=key, context=lambda: ctx))
        headers = {"Authorization": "Bearer " + key.read()}
        body = {"thread_id": thread.id, "turn_id":"old", "text":"continue", "client_message_id":"retry-id"}
        async with AsyncClient(transport=ASGITransport(app=api),base_url="http://test") as client:
            url = "/api/sunday/v1/operations/" + operation
            response = await client.post(url,headers=headers,json=body)
            assert response.status_code == 200, response.text
            events=response.json()["result"]["events"]
            assert len(events)==1 and events[0]["client_message_id"]=="retry-id"
            # A genuinely new or differently scoped stale command must not
            # be reinterpreted as a new turn or reactivated.
            for change in ({"client_message_id":"unknown"},{"turn_id":"other"},{"client_message_id":"initial-id"}):
                stale=await client.post(url,headers=headers,json={**body,**change})
                assert stale.status_code==409,stale.text
        async with db.session_factory() as session:
            events=(await session.scalars(select(CoreAppEvent).where(
                CoreAppEvent.thread_id==thread.id, CoreAppEvent.client_message_id=="retry-id"))).all()
            assert len(events)==1
    finally:
        await db.close()
