import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient
from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.llm import LLMStreamEvent
from .test_core_http_agent_app import CoreHttpLLMClient, _write_jsonc_config


@pytest.mark.parametrize("mode", ["started", "steered", "resumed", "queued"])
def test_identical_delivery_retries_but_changed_text_conflicts(tmp_path, monkeypatch, isolated_config_root, mode):
    _write_jsonc_config(isolated_config_root)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    entered, release = threading.Event(), threading.Event()

    async def stream(self, request):
        entered.set()
        while not release.is_set():
            await asyncio.sleep(.005)
        yield LLMStreamEvent(kind="content_delta", content="done")
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    if mode == "queued":
        from lamtools_core.app.live_plugin_service import LiveTurnService
        original_route = LiveTurnService._deliver_message

        async def queue_route(self, *, thread_id, text, client_message_id, work_root=""):
            if client_message_id != "stable":
                return await original_route(self, thread_id=thread_id, text=text,
                    client_message_id=client_message_id, work_root=work_root)
            _, outcome = await self._execute("queue.create", {
                "thread_id": thread_id, "client_message_id": client_message_id,
                "queue_item_id": "qa-message-queue", "input": [{"type": "text", "text": text}],
            })
            return {**self._result(outcome), "mode": "queued", "turn_id": ""}

        monkeypatch.setattr(LiveTurnService, "_deliver_message", queue_route)
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client:
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        def post(op, body):
            return client.post("/api/sunday/v1/operations/conversation."+op, json=body, headers=auth)
        target = client.post("/api/core/projects", json={
            "work_root": str(tmp_path/"project"), "name": "QA"}).json()["session"]["id"]
        body = {"thread_id": target, "client_message_id": "stable", "text": "Original message"}
        try:
            if mode != "started":
                initial = post("submit", dict(body, client_message_id="initial", text="Long task"))
                assert initial.status_code == 200, initial.text
                assert entered.wait(10)
                if mode == "resumed":
                    pause = post("pause", {"thread_id": target, "turn_id": initial.json()["turn_id"]})
                    assert pause.status_code == 200, pause.text
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        if post("status", {"thread_id": target}).json().get("paused_turn_id"):
                            break
                        time.sleep(.05)
                    else:
                        pytest.fail("Turn did not pause")
            first = post("submit", body)
            assert first.status_code == 200, first.text
            retry = post("submit", body)
            assert retry.status_code == 200, retry.text
            assert retry.json()["turn_id"] == first.json()["turn_id"]
            conflict = post("submit", dict(body, text="Different message"))
            assert conflict.status_code == 409, conflict.text
            assert conflict.json()["detail"]["code"] == "MESSAGE_ID_CONFLICT"
            new = post("submit", dict(body, client_message_id="new", text="Different message"))
            assert new.status_code == 200, new.text
        finally:
            release.set()
