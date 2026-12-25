"""Read-only QA request phases: no real screen, microphone, model or network."""
from types import SimpleNamespace
import asyncio

import pytest

from lamtools_core.llm import ChatMessage
from lamtools_core.local_models import realtime_agent as agent


@pytest.mark.asyncio
async def test_request_phase_diagnostics_are_opt_in_and_do_not_change_model_evidence(monkeypatch):
    sample = SimpleNamespace(window=object(), jpeg="synthetic-screen", captured_at=1)
    view = object()
    fresh_calls = []
    checks = []
    windows = []

    class Source:
        async def fresh(self, **kwargs):
            fresh_calls.append(kwargs)
            await asyncio.sleep(.001)
            return sample

        def latest(self):
            return sample

    def current_window(_sample):
        checks.append(1)
        return None if len(checks) % 2 else object()

    def visible_windows(_monitor):
        windows.append(1)
        return ()

    monkeypatch.setattr(agent.screen, "current_window", current_window)
    monkeypatch.setattr(agent.desktop.NativeDesktop, "sample_view", lambda _sample: view)
    monkeypatch.setattr(agent.desktop, "visible_windows", visible_windows)
    session = SimpleNamespace(error=None, screen=Source(), monitor=object())
    tools = agent._RealtimeTools(SimpleNamespace(session=session), session)
    monkeypatch.setattr(tools, "_remember_view", lambda observed: observed)
    monkeypatch.setattr(tools, "_view_label", lambda observed: {"title": "synthetic-title"})

    kit = object.__new__(agent._RealtimeKit)
    kit.config = SimpleNamespace(model_id="synthetic-model")
    kit.realtime_screen = tools.automatic_shared_message
    kit.realtime_system = lambda: "synthetic-private-prompt"
    kit._realtime_output_limit = 64
    kit._filtered_tools = lambda: [{"function": {"name": "test-tool"}}]
    state = SimpleNamespace(session_id="synthetic-session")
    history = [ChatMessage(role="user", content="synthetic-private-message")]

    async def request():
        context = await kit.build_context(state, None, history, 1)
        return await kit.build_model_request(state, context)

    monkeypatch.setattr(agent._qa, "DIRECTORY", None)
    normal = await request()
    assert "_qa_realtime_phases" not in normal.metadata
    assert agent._request_phases.get() is None

    monkeypatch.setattr(agent._qa, "DIRECTORY", "test-opt-in")
    observed = await request()
    assert observed.messages == normal.messages
    assert observed.tools == normal.tools
    assert observed.parallel_tool_calls == normal.parallel_tool_calls
    assert len(fresh_calls) == 4 and len(checks) == 4 and len(windows) == 2
    assert agent._request_phases.get() is None

    rows = []
    monkeypatch.setattr(agent._qa, "stamp", lambda layer, event, **fields: rows.append((layer, event, fields)))
    wrapper = agent._ObservedRealtimeClient(None)
    # Even if another metadata producer adds an arbitrary field, only closed
    # numeric phase names enter diagnostic output; nothing crosses the wire.
    observed.metadata["_qa_realtime_phases"]["untrusted_text"] = "synthetic-private-message"
    wire, forwarded = wrapper._prepare(observed, stream=True)
    assert "_qa_realtime_phases" not in forwarded.metadata
    assert forwarded.messages == normal.messages and forwarded.tools == normal.tools
    assert len(rows) == 1 and rows[0][:2] == ("core", "request_built")
    fields = rows[0][2]
    phases = fields["request_phases"]
    assert set(phases) == set(agent._REQUEST_PHASE_FIELDS)
    assert all(type(value) is int for value in phases.values())
    assert phases["context_started_ns"] <= phases["context_finished_ns"] <= phases["build_started_ns"] <= phases["build_finished_ns"]
    assert phases["screen_total_ns"] >= sum(phases[name] for name in (
        "screen_fresh_ns", "screen_window_check_ns", "screen_refetch_ns",
        "screen_refetch_check_ns", "screen_windows_ns",
    ))
    assert "synthetic" not in str(fields)
    assert fields["wire"] == wire

    # Disable in the same kit after one traced request: no stale phase data.
    monkeypatch.setattr(agent._qa, "DIRECTORY", None)
    disabled = await request()
    assert "_qa_realtime_phases" not in disabled.metadata
    assert agent._request_phases.get() is None


@pytest.mark.asyncio
async def test_request_phase_context_is_reset_after_failure(monkeypatch):
    monkeypatch.setattr(agent._qa, "DIRECTORY", "test-opt-in")
    kit = object.__new__(agent._RealtimeKit)
    async def fail(_history):
        assert agent._request_phases.get() is not None
        raise RuntimeError("synthetic failure")
    kit.realtime_screen = fail
    state = SimpleNamespace(session_id="synthetic-session")
    context = await kit.build_context(state, None, [], 1)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await kit.build_model_request(state, context)
    assert agent._request_phases.get() is None

@pytest.mark.asyncio
async def test_concurrent_request_phase_buckets_do_not_mix(monkeypatch):
    monkeypatch.setattr(agent._qa, "DIRECTORY", "test-opt-in")
    arrived = [asyncio.Event(), asyncio.Event()]
    release = asyncio.Event()
    names = ("screen_fresh_ns", "screen_windows_ns")

    async def build(index):
        kit = object.__new__(agent._RealtimeKit)
        kit.config = SimpleNamespace(model_id="synthetic-model")
        kit.realtime_system = lambda: "synthetic-prompt"
        kit._realtime_output_limit = 64
        kit._filtered_tools = lambda: []

        async def measured_operation():
            arrived[index].set()
            await release.wait()
            return None

        async def screen(_history):
            return await agent._request_phase(names[index], measured_operation())

        kit.realtime_screen = screen
        state = SimpleNamespace(session_id="synthetic-session")
        context = await kit.build_context(state, None, [], 1)
        result = await kit.build_model_request(state, context)
        assert agent._request_phases.get() is None
        return result.metadata["_qa_realtime_phases"]

    tasks = [asyncio.create_task(build(i)) for i in range(2)]
    try:
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in arrived)), 2)
        assert agent._request_phases.get() is None
    finally:
        release.set()
    first, second = await asyncio.gather(*tasks)
    assert names[0] in first and names[1] not in first
    assert names[1] in second and names[0] not in second
    assert first is not second
