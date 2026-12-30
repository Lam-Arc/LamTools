from __future__ import annotations

import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from lamtools_core.app.base_agent import core_events_to_run_items
from lamtools_core.app.live_router import CoreLiveConnection
from lamtools_core.kernel.loop import CoreLoopKernel
from lamtools_core.runtime import RuntimeState
from lamtools_core.tool import ToolCall, ToolResult

class DummyWebSocket:
    async def close(self, code=1000, reason=""):
        pass


def _frame(*, kind="tool_call", item_id="call-item", status="running", inner=None, event_id="evt"):
    value = {"kind": kind, "item_id": item_id, "thread_id": "thread-1",
             "event_id": event_id, "status": status, "payload": dict(inner or {})}
    return {"method": "core/runItem", "params": {"thread_id": "thread-1", "payload": value}}


@pytest.mark.asyncio
@pytest.mark.parametrize("queued", [False, True])
async def test_terminal_tool_result_preserves_unsent_call_details(queued):
    events = []

    async def emit(event):
        events.append(event)

    kernel = SimpleNamespace(event_sink=SimpleNamespace(emit=emit), kit=SimpleNamespace())
    state = RuntimeState(session_id="thread-live", run_id="run-live")
    call = ToolCall(id="call-1", name="write_file", arguments={"path": "report.txt", "content": "sample"})
    await CoreLoopKernel._emit_tool_started(kernel, state, call)
    await CoreLoopKernel._emit_tool_finished(
        kernel, state, call, ToolResult(call_id=call.id, name=call.name, status="ok", content="written")
    )
    items = core_events_to_run_items(events, thread_id=state.session_id)
    progress = next(item for item in items if item.kind == "tool_call" and item.status == "running")
    terminal = next(item for item in items if item.kind == "tool_result")
    assert progress.item_id == terminal.item_id

    def envelope(item):
        return {"method": "core/runItem", "thread_id": item.thread_id, "event_id": item.event_id,
                "seq": item.seq, "turn_id": item.turn_id, "item_id": item.item_id, "payload": item.to_dict()}

    connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace(), outbound_limit=1)
    if not queued:
        # An unrelated frame occupies the lossy queue; terminal details must
        # not depend on being able to enqueue the buffered progress frame.
        await connection._send(_frame(item_id="unrelated", inner={"arguments": {"path": "other"}}))
    original = envelope(terminal)
    untouched = deepcopy(original)
    await connection._enqueue_run_item(envelope(progress))
    if queued:
        await connection._flush_run_item_buffer()
    await connection._enqueue_run_item(original)
    final = await asyncio.wait_for(connection._next_outbound(), timeout=1)
    payload = final["params"]["payload"]
    assert payload["kind"] == "tool_result"
    assert payload["status"] == "completed"
    assert payload["payload"]["tool_result"] == "written"
    assert payload["payload"]["arguments"] == progress.payload["arguments"]
    assert payload["payload"]["input_preview"] == progress.payload["input_preview"]
    assert original == untouched
    if queued:
        with pytest.raises(asyncio.QueueEmpty):
            connection._take_outbound()



    else:
        assert connection._take_outbound()["params"]["payload"]["item_id"] == "unrelated"


@pytest.mark.asyncio
async def test_terminal_preserves_explicit_values_and_other_threads():
    connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace())
    other = _frame(inner={"arguments": {"path": "other"}, "input_preview": "other"}, event_id="other")
    other["params"]["thread_id"] = other["params"]["payload"]["thread_id"] = "other-thread"
    await connection._send(other)
    await connection._send(_frame(inner={"arguments": {"path": "old"}, "input_preview": "same"}, event_id="start"))
    terminal = _frame(kind="tool_result", status="completed",
                      inner={"arguments": {"path": "final"}, "tool_result": "ok"}, event_id="done")
    await connection._send(terminal)
    final = await asyncio.wait_for(connection._next_outbound(), timeout=1)
    assert final["params"]["payload"]["payload"] == {
        "arguments": {"path": "final"}, "tool_result": "ok", "input_preview": "same"
    }
    assert "input_preview" not in terminal["params"]["payload"]["payload"]
    assert connection._take_outbound()["params"]["thread_id"] == "other-thread"
    with pytest.raises(asyncio.QueueEmpty):
        connection._take_outbound()


@pytest.mark.asyncio
async def test_malformed_notification_retains_reliable_lane():
    connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace())
    malformed = {"method": "core/runItem", "params": None}
    await connection._send(malformed)
    assert await asyncio.wait_for(connection._next_outbound(), timeout=1) == malformed
