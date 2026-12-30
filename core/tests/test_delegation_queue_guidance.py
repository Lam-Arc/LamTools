"""Real Sunday delegation ledger follows queue-to-guidance handoffs."""
import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient
from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.app.live_plugin_service import LiveTurnService
from lamtools_core.llm import LLMStreamEvent
from .test_core_http_agent_app import (
    CoreHttpLLMClient, _write_jsonc_config, _initialize_websocket, _receive_rpc_response,
)


@pytest.mark.parametrize('terminal', ['completed', 'failed'])
def test_queued_delegation_guided_into_later_turn(tmp_path, monkeypatch, isolated_config_root, terminal):
    _write_jsonc_config(isolated_config_root)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    first_entered, first_release, next_entered, next_release = (threading.Event() for _ in range(4))
    from lamtools_core.app.live_hub import CoreAppEventHub
    from lamtools_core.app.session_notifications import settled_session_notice
    first_terminal, settle = threading.Event(), threading.Event()
    original_publish = CoreAppEventHub.publish

    async def publish_with_gap(self, event):
        await original_publish(self, event)
        notice = settled_session_notice(event)
        if notice and notice["payload"]["session"]["status"] == "completed" and not first_terminal.is_set():
            first_terminal.set()
            while not settle.is_set():
                await asyncio.sleep(.005)

    monkeypatch.setattr(CoreAppEventHub, "publish", publish_with_gap)
    original = LiveTurnService._deliver_message

    async def route(self, *, thread_id, text, client_message_id, work_root=""):
        if text.startswith("queued handoff"):
            # Deterministically exercise the product's steer-to-queue fallback.
            _, outcome = await self._execute("queue.create", {
                "thread_id": thread_id, "client_message_id": client_message_id,
                "queue_item_id": "queued-handoff", "input": [{"type": "text", "text": text}],
            })
            return {**self._result(outcome), "mode": "queued"}
        return await original(self, thread_id=thread_id, text=text,
                              client_message_id=client_message_id, work_root=work_root)

    async def stream(self, request):
        if "queued handoff" in str(request.messages):
            next_entered.set()
            while not next_release.is_set():
                await asyncio.sleep(.005)
            if terminal == "failed":
                raise RuntimeError("model not found: QA handoff failure")
            yield LLMStreamEvent(kind="content_delta", content="guided done")
            yield LLMStreamEvent(kind="done")
            return
        first_entered.set()
        while not first_release.is_set():
            await asyncio.sleep(.005)
        yield LLMStreamEvent(kind="content_delta", content="initial done")
        yield LLMStreamEvent(kind="done")

    async def complete(self, request):
        raise RuntimeError("model not found: QA handoff failure")

    monkeypatch.setattr(LiveTurnService, "_deliver_message", route)
    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    monkeypatch.setattr(CoreHttpLLMClient, "complete", complete)
    def make_app():
        return create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
            data_dir=tmp_path/"data", work_root=tmp_path/"workspace")

    def helper(client, app):
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        def call(op, body):
            r = client.post("/api/sunday/v1/operations/conversation."+op, json=body, headers=auth)
            assert r.status_code == 200, r.text
            return r.json()
        return call

    app = make_app()
    with TestClient(app) as client:
        call = helper(client, app)
        home = call("protagonist", {})["thread_id"]
        target = client.post("/api/core/projects", json={
            "work_root": str(tmp_path/"task"), "name": "Task"}).json()["session"]["id"]
        def submit(text, key):
            return call("submit", {"thread_id": target, "source_thread_id": home,
                "text": text, "client_message_id": key})
        def ledger(**kw):
            return call("delegations", {"thread_id": home, **kw})
        first = submit("initial long task", "initial")
        try:
            assert first_entered.wait(10)
            queued = submit("queued handoff", "queue")
            task_id = queued["delegation_id"]
            assert ledger()["tasks"][0]["status"] == "queued"
            # The user's actual "send as guidance" RPC has its own message ID,
            # distinct from the original delegation's queue acceptance ID.
            with client.websocket_connect("/api/core/app-server") as ws:
                _initialize_websocket(ws)
                ws.send_json({"id": 181, "method": "queue/guide", "params": {
                    "thread_id": target, "turn_id": first["turn_id"],
                    "queue_item_id": "queued-handoff", "client_message_id": "explicit-guide"}})
                response = _receive_rpc_response(ws, 181)
                assert response["result"]["applied"], response
            assert ledger()["tasks"][0]["turn_id"] == first["turn_id"]
            # Make that task older than the first page to check the compact card.
            later = submit("other instructions", "later")
            first_release.set()
            assert first_terminal.wait(15)
            # The exact notification the UI receives before the next turn is
            # accepted must not claim the unconsumed guide has completed.
            pending = {row["id"]: row for row in ledger(limit=1)["active_tasks"]}
            assert pending[task_id]["status"] == "accepted", pending
            settle.set()
            assert next_entered.wait(15), "unconsumed guide never reached next model turn"
            state = ledger(limit=1)
            active = {row["id"]: row for row in state["active_tasks"]}
            assert task_id in active
            assert active[task_id]["turn_id"] != first["turn_id"], active
            assert active[task_id]["turn_id"] == active[later["delegation_id"]]["turn_id"]
            assert active[task_id]["status"] in {"running", "accepted"}, active
        finally:
            first_release.set()
            next_release.set()
            settle.set()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            rows = {row["id"]: row for row in ledger()["tasks"]}
            if rows[later["delegation_id"]]["status"] == terminal:
                break
            time.sleep(.05)
        assert rows[task_id]["status"] == terminal, rows
        assert rows[task_id]["turn_id"] == rows[later["delegation_id"]]["turn_id"]
        assert (task_id in {row["id"] for row in ledger(limit=1)["active_tasks"]}) == (terminal == "completed")

    app = make_app()
    with TestClient(app) as client:
        state = helper(client, app)("delegations", {"thread_id": home})
        rows = {row["id"]: row for row in state["tasks"]}
        assert rows[task_id]["status"] == terminal
        assert rows[task_id]["turn_id"] != first["turn_id"]
        assert (task_id in {row["id"] for row in state["active_tasks"]}) == (terminal == "completed")

