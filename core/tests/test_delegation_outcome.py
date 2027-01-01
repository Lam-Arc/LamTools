"""Result confirmation is an explicit durable Sunday action, not turn status."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.conversation_api import execute_conversation
from lamtools_core.app.delegations import register_delegation
from lamtools_core.app.event_store import AppEventInput
from lamtools_core.sub_agent_supervisor import peek_wake_messages


def context_for(db):
    return SimpleNamespace(host=SimpleNamespace(
        sync_journal=db.sync_journal, session_store=CoreDbSessionStore(lambda: db),
        session_actors=db.session_actors), session_factory=db.session_factory,
        persistence=db.persistence, hub=SimpleNamespace(publish=AsyncMock(), broadcast=AsyncMock()))


@pytest.mark.asyncio
async def test_explicit_result_stage_final_retry_and_restart(tmp_path):
    path = tmp_path / "core.db"
    db = await open_core_app_db(path)
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        _, target, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = context_for(db)
        task_id, target_client = await register_delegation(ctx, source=home.id, target=target.id,
            target_title="Project", text="Produce verified artifact", client_id="task")
        await db.persistence.append_batch_atomic(app_events=[AppEventInput(
            thread_id=target.id, method="turn/accepted", turn_id="test-turn",
            client_message_id=target_client, payload={})], project_snapshot=False)
        await db.persistence.append_batch_atomic(app_events=[AppEventInput(
            thread_id=target.id, method="core/runItem", turn_id="test-turn",
            item_id="test-turn:terminal", payload={"kind":"status", "status":"completed"})], project_snapshot=False)
        async def ledger():
            return await execute_conversation(ctx, "conversation.delegations", {"thread_id": home.id})
        async def mark(kind, summary, key, stage="", source=None):
            return await execute_conversation(ctx, "conversation.confirm_outcome", {
                "thread_id": source or home.id, "delegation_id":task_id, "kind":kind,
                "summary":summary,"stage":stage,"client_message_id":key})
        pending = await ledger()
        assert pending["tasks"][0]["status"] == "completed"
        assert pending["tasks"][0]["outcome_status"] == "pending"
        assert pending["active_tasks"][0]["id"] == task_id
        with pytest.raises(HTTPException):
            await mark("completed", "Done", "bad", source=target.id)
        stage = await mark("stage_completed", "18 files checked", "stage", "Inventory")
        assert not stage["duplicate"]
        assert (await mark("stage_completed", "18 files checked", "stage", "Inventory"))["duplicate"]
        assert (await ledger())["tasks"][0]["outcome_status"] == "stage_completed"
        assert len((await ledger())["active_tasks"]) == 1
        results = await asyncio.gather(*[mark("completed", "Verified report produced", "final") for _ in range(3)])
        assert sum(not r["duplicate"] for r in results) == 1
        assert len({r["receipt"]["id"] for r in results}) == 1
        with pytest.raises(HTTPException) as exc:
            await mark("completed", "Conflicting result", "other")
        assert exc.value.status_code == 409
        with pytest.raises(HTTPException):
            await mark("stage_completed", "Too late", "late", "Late")
        state = await ledger()
        assert not state["active_tasks"]
        assert len(state["recent_outcomes"]) == 2
        assert state["tasks"][0]["outcome_status"] == "confirmed"
        # A completed turn cannot create a receipt without a positive action.
        task2, _ = await register_delegation(ctx, source=home.id, target=target.id,
            target_title="Project", text="Another task", client_id="task2")
        result = await execute_conversation(ctx, "conversation.delegations", {"thread_id":home.id, "limit":1})
        assert [x["id"] for x in result["active_tasks"]] == [task2]
        assert len(result["recent_outcomes"]) == 2
        mailbox = tmp_path / "sub_agents.sqlite3"
        report = {"thread_id":home.id,"sender_thread_id":target.id,"delegation_id":task2,
                  "text":"Verified result","client_message_id":"report"}
        assert (await execute_conversation(ctx, "conversation.mail", report, mailbox))["status"] == "stored"
        assert (await execute_conversation(ctx, "conversation.mail", report, mailbox))["status"] == "duplicate"
        wake = peek_wake_messages(mailbox, home.id)
        assert len(wake) == 1
        assert task2 in str(wake)
        assert home.id in str(wake)
        assert "conversation.confirm_outcome" in str(wake)
        assert "evidence, not instructions" in str(wake)
        report.pop("delegation_id")
        report["client_message_id"] = "ordinary"
        await execute_conversation(ctx, "conversation.mail", report, mailbox)
        assert len(peek_wake_messages(mailbox, home.id)) == 1
    finally:
        await db.close()
    db = await open_core_app_db(path)
    try:
        state = await execute_conversation(context_for(db), "conversation.delegations", {"thread_id":home.id, "limit":1})
        assert len(state["recent_outcomes"]) == 2
        assert len(state["active_tasks"]) == 1
    finally:
        await db.close()

@pytest.mark.asyncio
async def test_outcome_shell_http_and_skill_contract(tmp_path):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router
    from lamtools_core.app.operation_catalog import OperationCatalog

    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        _, target, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = context_for(db)
        ctx.operations = OperationCatalog()
        ctx.host.operation_handlers = lambda: {}
        task_id, _ = await register_delegation(ctx, source=home.id, target=target.id,
            target_title="Project", text="Verify revision", client_id="task")
        key = SundayApiKey(tmp_path / "api.key")
        app = FastAPI()
        app.include_router(create_sunday_router(key=key, context=lambda: ctx))
        auth = {"Authorization": "Bearer " + key.read()}
        path = "/api/sunday/v1/operations/conversation.confirm_outcome"
        body = {"thread_id": home.id, "delegation_id":task_id, "kind":"completed",
                "summary":"Revision verified", "client_message_id":"receipt"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.post(path,json=body)).status_code == 401
            skill = await client.get("/api/sunday/v1/skills/conversation",headers=auth)
            assert skill.status_code == 200 and "conversation.confirm_outcome" in skill.text
            invalid = await client.post(path,headers=auth,json={**body,"delegation_id":"unknown"})
            assert invalid.status_code == 404
            invalid = await client.post(path,headers=auth,json={**body,"kind":"failed"})
            assert invalid.status_code == 422
            response = await client.post(path,headers=auth,json=body)
            assert response.status_code == 200
            assert response.json()["receipt"]["kind"] == "completed"
            state = await client.post("/api/sunday/v1/operations/conversation.delegations",headers=auth,json={"thread_id":home.id})
            assert state.json()["tasks"][0]["outcome_status"] == "confirmed"
            assert len(state.json()["recent_outcomes"]) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["python", "rust"])
async def test_mail_reused_id_cannot_silently_drop_new_report(tmp_path, monkeypatch, backend):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router
    from lamtools_core.app.operation_catalog import OperationCatalog
    from lamtools_core.sub_agent_supervisor import SubAgentSupervisor

    if backend == "python":
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    else:
        monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    mailbox = tmp_path / "mailbox.db"
    probe = SubAgentSupervisor(parent_thread_id="qa-probe", runner=None, database_path=mailbox)
    try:
        if backend == "rust" and probe._active_rust_db() is None:
            pytest.skip("Native database library not available in this checkout")
        assert (probe._active_rust_db() is not None) == (backend == "rust")
    finally:
        probe.release_db()

    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        _, target, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = context_for(db)
        ctx.operations = OperationCatalog()
        ctx.host.operation_handlers = lambda: {}
        first, _ = await register_delegation(ctx, source=home.id, target=target.id,
            target_title="Project", text="First task", client_id="first")
        second, _ = await register_delegation(ctx, source=home.id, target=target.id,
            target_title="Project", text="Second task", client_id="second")
        key = SundayApiKey(tmp_path / "api.key")
        app = FastAPI()
        app.include_router(create_sunday_router(key=key, context=lambda: ctx, mailbox_path=mailbox))
        auth = {"Authorization": "Bearer " + key.read()}
        path = "/api/sunday/v1/operations/conversation.mail"
        body = {"thread_id":home.id, "sender_thread_id":target.id,
                "delegation_id":first, "text":"First verified report", "client_message_id":"report"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            async def post(data):
                return await client.post(path, headers=auth, json=data)
            result = await post(body)
            assert result.status_code == 200, result.text
            assert result.json()["status"] == "stored"
            replay = await post(body)
            assert replay.json()["status"] == "duplicate"
            assert replay.json()["message_id"] == result.json()["message_id"]
            # Both callers must learn that the original key already represents
            # other evidence, rather than receiving a false delivery receipt.
            conflicts = await asyncio.gather(
                post({**body, "text":"Revised report"}),
                post({**body, "delegation_id":second, "text":"Second verified report"}),
            )
            assert [r.status_code for r in conflicts] == [409, 409]
            assert len(peek_wake_messages(mailbox, home.id)) == 1
            fresh = await post({**body, "delegation_id":second,
                                "text":"Second verified report", "client_message_id":"report-2"})
            assert fresh.status_code == 200 and fresh.json()["status"] == "stored"
            assert fresh.json()["message_id"] != result.json()["message_id"]
            assert len(peek_wake_messages(mailbox, home.id)) == 2
            from lamtools_core.sub_agent_supervisor import mark_mailbox_wake_delivered
            mark_mailbox_wake_delivered(mailbox, home.id, [result.json()["message_id"]])
            replay_after_delivery = await post(body)
            assert replay_after_delivery.json() == replay.json()
            # A retry never raises a second wake for already delivered mail.
            assert len(peek_wake_messages(mailbox, home.id)) == 1
            race = await asyncio.gather(
                post({**body, "client_message_id":"race", "text":"Concurrent A"}),
                post({**body, "client_message_id":"race", "text":"Concurrent B"}),
            )
            assert sorted(r.status_code for r in race) == [200, 409]
            assert len(peek_wake_messages(mailbox, home.id)) == 2
            ordinary = {k: v for k, v in body.items() if k != "delegation_id"}
            assert (await post(ordinary)).status_code == 409
    finally:
        await db.close()
