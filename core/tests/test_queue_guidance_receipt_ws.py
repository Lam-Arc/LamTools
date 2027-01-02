"""Exercise the actual Core WebSocket, model-request and queue dispatch boundary."""
import asyncio
import threading
import time

from fastapi.testclient import TestClient

from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.llm import LLMStreamEvent, LLMToolCall

from .test_core_http_agent_app import (
    CoreHttpLLMClient, _initialize_websocket, _receive_rpc_response, _write_jsonc_config,
)


def test_queue_guide_receipt_replay_over_websocket(
    tmp_path, monkeypatch, isolated_config_root,
):
    _write_jsonc_config(isolated_config_root)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    entered = [threading.Event() for _ in range(3)]
    release = [threading.Event() for _ in range(3)]
    requests = []
    thread = "delivery-boundary"
    app = create_core_agent_http_app(
        model_id="model-record", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=tmp_path / "workspace",
    )
    registry = app.state.core_agent_runtime_task_registry

    async def stream(self, request):
        i = len(requests)
        requests.append((registry.active_run_id(thread), [
            m.content for m in request.messages if m.role == "user" and isinstance(m.content, str)
        ]))
        assert i < len(entered), "unexpected duplicate model round"
        entered[i].set()
        while not release[i].is_set():
            await asyncio.sleep(.005)
        if i == 0:
            yield LLMStreamEvent(kind="done", finish_reason="tool_calls", tool_calls=[
                LLMToolCall(id="fixture-list", name="list_dir", arguments={"path": "."})])
            return
        yield LLMStreamEvent(kind="content_delta", content=f"answer {i}")
        yield LLMStreamEvent(kind="done", finish_reason="stop")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    with TestClient(app) as client:
        try:
            with client.websocket_connect("/api/core/app-server") as ws:
                _initialize_websocket(ws)
                serial = 10

                def rpc(method, **params):
                    nonlocal serial
                    serial += 1
                    ws.send_json({"id": serial, "method": method, "params": {"thread_id": thread, **params}})
                    answer = _receive_rpc_response(ws, serial)
                    assert "error" not in answer, answer
                    return answer["result"]

                def message(text):
                    return dict(client_message_id=text, input=[{"type": "text", "text": text}])

                first = rpc("turn/start", **message("marker-original"))["runtime_start"]["turn_id"]
                assert entered[0].wait(5)
                assert rpc("turn/steer", turn_id=first, **message("marker-guide"))["applied"]
                promoted = rpc("queue/create", **message("marker-promote"))["queue_item"]["queue_item_id"]
                queued = rpc("queue/create", **message("marker-queue"))["queue_item"]["queue_item_id"]
                assert queued != promoted
                guide = rpc("queue/guide", turn_id=first, queue_item_id=promoted,
                            client_message_id="promote-request", include_snapshot=False)
                assert guide["applied"]
                replay = rpc("queue/guide", turn_id=first, queue_item_id=promoted,
                             client_message_id="promote-request", include_snapshot=False)
                assert replay["applied"] and replay["events"] == guide["events"]
                serial += 1
                ws.send_json({"id":serial, "method":"queue/guide", "params":{
                    "thread_id":thread,"turn_id":first,"queue_item_id":queued,
                    "client_message_id":"promote-request","include_snapshot":False}})
                assert "error" in _receive_rpc_response(ws, serial)
                assert requests == [(first, ["marker-original"])]
                release[0].set()
                assert entered[1].wait(5), requests
                assert requests[1] == (first, ["marker-original", "marker-guide", "marker-promote"])
                assert not entered[2].is_set()
                release[1].set()
                assert entered[2].wait(5), requests
                second, history = requests[2]
                assert second and second != first
                assert history[-1] == "marker-queue"
                assert history.count("marker-promote") == 1
                assert history.count("marker-queue") == 1
                release[2].set()
                deadline = time.monotonic() + 10
                while registry.active_run_id(thread) is not None and time.monotonic() < deadline:
                    time.sleep(.01)
                assert registry.active_run_id(thread) is None
                assert len(requests) == 3
                snapshot = rpc("thread.read")["snapshot"]
                assert snapshot.get("queue") == []
        finally:
            for event in release:
                event.set()
            registry.clear()
