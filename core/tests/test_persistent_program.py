"""Tests through the existing CoreBaseAgentKit tool boundary and real workspace."""
import asyncio

import pytest

from lamtools_core.app.base_agent import CoreBaseAgentKit
from lamtools_core.plugin_system.program_access import PersistentProgramRuntime
from lamtools_core.runtime import RuntimeState
from lamtools_core.tool import ToolCall


@pytest.mark.asyncio
async def test_program_ordinary_agent_tool_dispatch_and_cross_turn_state(tmp_path):
    (tmp_path / "numbers.txt").write_text("7", encoding="utf-8")
    runtime = PersistentProgramRuntime()
    kit = CoreBaseAgentKit(work_root=tmp_path, persistent_programs=runtime)
    state = RuntimeState(session_id="session-a")
    assert "run_code" in {tool["function"]["name"] for tool in kit._filtered_tools()}
    async def run(kit, state, source, tools=None):
        result = await kit.execute_tool(state, ToolCall("program", "run_code", {
            "source": source, "tools": tools or [],
        }))
        return result, result.metadata.get("program", {})
    result, data = await run(kit, state, 'file = tool("read_file", {"path": "numbers.txt"})\nvalue = int(file["content"])\nvalue', ["read_file"])
    assert result.status == "ok", result.to_dict()
    assert data["result"] == 7
    assert len(data["receipts"]) == 1
    assert data["receipts"][0]["name"] == "read_file" and data["receipts"][0]["status"] == "ok"
    assert data["receipts"][0]["call_id"]
    assert data["state_reset"]
    rebuilt_kit = CoreBaseAgentKit(work_root=tmp_path, persistent_programs=runtime)
    result, second = await run(rebuilt_kit, RuntimeState(session_id="session-a"), "value = value * 6\nvalue")
    assert result.status == "ok" and second["result"] == 42
    assert not second["state_reset"] and second["generation"] == data["generation"]
    result, other = await run(rebuilt_kit, RuntimeState(session_id="session-b"), "value")
    assert result.status == "failed" and other["state_reset"]
    result, blocked = await run(rebuilt_kit, state, 'tool("read_file", {"path":"numbers.txt"})')
    assert result.status == "failed" and not blocked["receipts"]
    result, blocked = await run(rebuilt_kit, state, 'tool("run_command", {"command":"echo no"})', ["run_command"])
    assert result.status == "failed" and "host-registered" in blocked["error"]
    rebuilt_kit.toolbox.disabled_tools.add("read_file")
    result, blocked = await run(rebuilt_kit, state, 'tool("read_file", {"path":"numbers.txt"})', ["read_file"])
    assert result.status == "failed" and blocked["receipts"][0]["status"] in {"failed", "blocked"}


@pytest.mark.asyncio
async def test_program_cancel_stops_after_inflight_without_replaying():
    runtime = PersistentProgramRuntime()
    calls = []
    entered = asyncio.Event()
    async def invoke(name, args):
        calls.append(args)
        entered.set()
        await asyncio.Event().wait()
    task = asyncio.create_task(runtime.run("session", 'saved = 3\ntool("x", {"id":1})\ntool("x", {"id":2})',
                                          invoke=invoke, tools=["x"]))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls == [{"id": 1}]
    outcome = await runtime.run("session", "saved", invoke=invoke)
    assert outcome["result"] == 3
    assert not outcome["state_reset"]
    runtime.reset("session")
    outcome = await runtime.run("session", "saved", invoke=invoke)
    assert outcome["status"] == "failed" and outcome["state_reset"]


@pytest.mark.asyncio
async def test_program_data_only_byte_budget_and_failed_tool_receipts():
    runtime = PersistentProgramRuntime()
    calls = []
    async def invoke(name, args):
        calls.append(args)
        return {"status": "blocked", "error": "approval required"}
    result = await runtime.run("s", 'tool("x", {})\nimport os', invoke=invoke, tools=["x"])
    assert result["status"] == "failed" and not calls
    result = await runtime.run("s", 'tool("x", {"n":1})\ntool("x", {"n":2})', invoke=invoke, tools=["x"])
    assert result["status"] == "failed" and calls == [{"n":1}]
    assert result["receipts"][0]["status"] == "blocked"
    result = await runtime.run("s", "while True:\n pass", invoke=invoke)
    assert result["status"] == "failed" and "budget" in result["error"]

@pytest.mark.asyncio
async def test_two_ordinary_turns_use_same_persistent_namespace(tmp_path):
    """Drive the public operation catalog, with a deterministic model stream."""
    from lamtools_core.app import CoreAgentPaths, CoreAgentSpec, create_core_agent_operations
    from lamtools_core.llm import LLMStreamEvent, LLMToolCall

    work = tmp_path / "work"
    work.mkdir()
    (work / "numbers.txt").write_text("7", encoding="utf-8")
    class Model:
        def __init__(self):
            self.requests = []
        async def complete(self, request):
            raise AssertionError("expected stream")
        async def stream(self, request):
            self.requests.append(request)
            index = len(self.requests)
            if index in (1, 3):
                source = ('n = int(tool("read_file", {"path":"numbers.txt"})["content"])\nn'
                          if index == 1 else 'n = n * 6\nn')
                yield LLMStreamEvent(kind="done", tool_calls=[LLMToolCall(
                    id=f"program-{index}", name="run_code", arguments={
                        "source": source, "tools": ["read_file"] if index == 1 else [],
                        "reset": False,
                    })])
                return
            yield LLMStreamEvent(kind="content_delta", content="Done")
            yield LLMStreamEvent(kind="done")

    llm = Model()
    catalog = create_core_agent_operations(spec=CoreAgentSpec(),
        paths=CoreAgentPaths(data_dir=tmp_path / "data", work_root=work),
        model_provider=llm)
    one = await catalog.execute("turn.start", {"thread_id":"program-thread","message":"Read the number."})
    assert one.status == "ok", one.payload
    two = await catalog.execute("turn.start", {"thread_id":"program-thread","message":"Multiply by six."})
    assert two.status == "ok", two.payload
    assert len(llm.requests) == 4
    last_messages = [str(message.content) for message in llm.requests[-1].messages if message.role == "tool"]
    assert any('"result": 42' in message for message in last_messages), last_messages

@pytest.mark.asyncio
async def test_fifo_waiter_cancel_and_independent_session():
    runtime = PersistentProgramRuntime()
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    async def invoke(name, args):
        calls.append(args["n"])
        if args["n"] == 1:
            entered.set()
            await release.wait()
        return {"status": "ok"}
    first = asyncio.create_task(runtime.run("s", 'n = 1\ntool("x", {"n":1})',
                                            invoke=invoke, tools=["x"]))
    await entered.wait()
    second = asyncio.create_task(runtime.run("s", 'n = n + 2\ntool("x", {"n":2})',
                                             invoke=invoke, tools=["x"]))
    await asyncio.sleep(0)
    third = asyncio.create_task(runtime.run("s", 'n = n + 3\ntool("x", {"n":3})\nn',
                                            invoke=invoke, tools=["x"]))
    await asyncio.sleep(0)
    other = await asyncio.wait_for(runtime.run("other", "42", invoke=invoke), 1)
    assert other["result"] == 42 and not first.done() and not third.done()
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    release.set()
    assert (await first)["status"] == "completed"
    result = await third
    assert result["result"] == 4 and calls == [1, 3]
    assert (await runtime.run("s", "n", invoke=invoke))["result"] == 4


@pytest.mark.asyncio
async def test_explicit_reset_retires_old_waiters_and_destruction_retires_queued_reset():
    from lamtools_core.plugin_system.persistent_program import current_program_cancelled
    runtime = PersistentProgramRuntime()
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    aborts = []
    async def invoke(name, args):
        calls.append(args["n"])
        if args["n"] == 1:
            entered.set()
            await release.wait()
            assert current_program_cancelled()
        return {"status": "ok"}
    async def abort(receipts):
        aborts.append(receipts)
    first = asyncio.create_task(runtime.run("s", 'old = 1\ntool("x", {"n":1})\ntool("x", {"n":9})',
        invoke=invoke, tools=["x"], on_abort=abort))
    await entered.wait()
    waiter = asyncio.create_task(runtime.run("s", 'tool("x", {"n":2})',
        invoke=invoke, tools=["x"]))
    await asyncio.sleep(0)
    reset = asyncio.create_task(runtime.run("s", 'new = 3\ntool("x", {"n":3})',
        invoke=invoke, tools=["x"], reset=True))
    await asyncio.sleep(0)
    assert runtime.reset("s")  # session deletion supersedes admitted reset
    release.set()
    assert (await first)["status"] == "failed"
    assert (await waiter)["error_code"] == "program/generation-mismatch"
    assert (await reset)["error_code"] == "program/generation-mismatch"
    assert calls == [1] and len(aborts) == 1
    assert aborts[0][0]["status"] == "ok"
    fresh = await runtime.run("s", "old", invoke=invoke)
    assert fresh["state_reset"] and fresh["status"] == "failed"
    initialized = await runtime.run("s", "new = 5\nnew", invoke=invoke, reset=True)
    assert initialized["state_reset"] and initialized["result"] == 5
    assert (await runtime.run("s", "new", invoke=invoke))["result"] == 5


@pytest.mark.asyncio
async def test_generation_precondition_rejects_side_effect_after_restart_idle(monkeypatch):
    from lamtools_core.plugin_system import persistent_program
    runtime = PersistentProgramRuntime()
    calls = []
    async def invoke(name, args):
        calls.append(args)
        return {"status": "ok"}
    first = await runtime.run("s", "n = 7", invoke=invoke, expected_generation="fresh")
    generation = first["generation"]
    restarted = PersistentProgramRuntime()
    result = await restarted.run("s", 'tool("x", {})', invoke=invoke, tools=["x"],
                                 expected_generation=generation)
    assert result["state_reset"] and result["error_code"] == "program/generation-mismatch"
    assert not calls
    monkeypatch.setattr(persistent_program, "IDLE_SECONDS", 0)
    result = await runtime.run("s", 'tool("x", {})', invoke=invoke, tools=["x"],
                               expected_generation=generation)
    assert result["state_reset"] and result["generation"] != generation
    assert not calls
    monkeypatch.setattr(persistent_program, "IDLE_SECONDS", 3600)
    accepted = await runtime.run("s", 'tool("x", {})', invoke=invoke, tools=["x"],
                                 expected_generation=result["generation"])
    assert accepted["status"] == "completed" and calls == [{}]


@pytest.mark.asyncio
async def test_cleanup_waits_for_related_tool_on_cancel_and_keeps_prior_values():
    runtime = PersistentProgramRuntime()
    entered, cleanup_started, release_cleanup = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls, aborts = [], []
    async def invoke(name, args):
        calls.append(args)
        entered.set()
        await asyncio.Event().wait()
    async def on_abort(receipts):
        aborts.append(receipts)
        cleanup_started.set()
        await release_cleanup.wait()
    task = asyncio.create_task(runtime.run("s", 'saved = 11\ntool("x", {"n":1})\ntool("x", {"n":2})',
        invoke=invoke, tools=["x"], on_abort=on_abort))
    await entered.wait()
    task.cancel()
    await cleanup_started.wait()
    task.cancel()
    assert not task.done()
    release_cleanup.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls == [{"n":1}] and len(aborts) == 1
    assert aborts[0][0]["status"] == "started"
    kept = await runtime.run("s", "saved", invoke=invoke)
    assert kept["result"] == 11


@pytest.mark.asyncio
async def test_instruction_budget_yields_to_other_session():
    runtime = PersistentProgramRuntime()
    async def invoke(*_):
        raise AssertionError("pure data program must not call host")
    loop = asyncio.create_task(runtime.run("busy", "while True:\n pass", invoke=invoke))
    await asyncio.sleep(0)
    result = await runtime.run("other", "6 * 7", invoke=invoke)
    assert result["result"] == 42 and not loop.done()
    failed = await loop
    assert failed["status"] == "failed" and "budget" in failed["error"]


@pytest.mark.asyncio
async def test_current_registered_tool_removed_mid_program_is_not_reused(tmp_path):
    (tmp_path / "file.txt").write_text("hello", encoding="utf-8")
    kit = CoreBaseAgentKit(work_root=tmp_path)
    state = RuntimeState(session_id="tool-unload")
    original = kit.toolbox._handlers["read_file"]
    calls = []
    async def first_then_unload(call):
        calls.append(call)
        result = await original(call)
        kit.toolbox.disabled_tools.add("read_file")
        return result
    kit.toolbox._handlers["read_file"] = first_then_unload
    result = await kit.execute_tool(state, ToolCall("program-unload", "run_code", {
        "source": 'first = tool("read_file", {"path":"file.txt"})\ntool("read_file", {"path":"file.txt"})',
        "tools": ["read_file"],
    }))
    assert result.status == "failed" and len(calls) == 1
    assert result.metadata["program"]["receipts"][0]["status"] == "ok"
    assert result.metadata["program"]["receipts"][1]["status"] in {"blocked", "failed"}
    kept = await kit.execute_tool(state, ToolCall("program-kept", "run_code", {"source":'first["content"]'}))
    assert kept.metadata["program"]["result"] == "hello"

@pytest.mark.asyncio
async def test_queued_reset_runs_new_generation_in_order_not_old_waiter():
    runtime = PersistentProgramRuntime()
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    async def invoke(name, args):
        calls.append(args["n"])
        if args["n"] == 1:
            entered.set()
            await release.wait()
        return {"status":"ok"}
    first = asyncio.create_task(runtime.run("s", 'old=7\ntool("x",{"n":1})', invoke=invoke, tools=["x"]))
    await entered.wait()
    before = asyncio.create_task(runtime.run("s", 'old=9\ntool("x",{"n":2})', invoke=invoke, tools=["x"]))
    await asyncio.sleep(0)
    reset = asyncio.create_task(runtime.run("s", 'new=42\ntool("x",{"n":3})\nnew', invoke=invoke, tools=["x"], reset=True))
    await asyncio.sleep(0)
    after = asyncio.create_task(runtime.run("s", 'tool("x",{"n":4})', invoke=invoke, tools=["x"]))
    await asyncio.sleep(0)
    release.set()
    old = await first
    assert old["status"] == "completed"
    assert (await before)["status"] == "completed"
    result = await reset
    assert result["state_reset"] and result["result"] == 42
    assert result["generation"] != old["generation"]
    assert (await after)["error_code"] == "program/generation-mismatch"
    assert calls == [1,2,3]
    assert (await runtime.run("s","old",invoke=invoke))["status"] == "failed"


@pytest.mark.asyncio
async def test_cancelling_queued_reset_does_not_clear_live_namespace():
    runtime = PersistentProgramRuntime()
    entered, release = asyncio.Event(), asyncio.Event()
    async def invoke(name, args):
        entered.set()
        await release.wait()
        return {"status":"ok"}
    first = asyncio.create_task(runtime.run("s", 'old=7\ntool("x",{})',
        invoke=invoke, tools=["x"]))
    await entered.wait()
    reset = asyncio.create_task(runtime.run("s", "new=42", invoke=invoke, reset=True))
    await asyncio.sleep(0)
    reset.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reset
    release.set()
    original = await first
    assert original["status"] == "completed"
    kept = await runtime.run("s", "old", invoke=invoke)
    assert kept["generation"] == original["generation"] and kept["result"] == 7


@pytest.mark.asyncio
async def test_stale_host_binding_cannot_execute_after_scope_exit():
    from lamtools_core.plugin_system.persistent_program import bind_program_host, handle_program_tool
    runtime = PersistentProgramRuntime()
    delayed = asyncio.Event()
    calls = []
    async def invoke(name,args):
        calls.append(name)
        return {"status":"ok"}
    async def late():
        await delayed.wait()
        return await handle_program_tool(ToolCall("late", "run_code", {
            "source": 'tool("x",{})', "tools": ["x"]}))
    with bind_program_host(runtime,"s",invoke):
        task = asyncio.create_task(late())
    delayed.set()
    result = await task
    assert result.status == "blocked" and not calls


@pytest.mark.asyncio
async def test_artifact_previews_stay_out_of_program_memory_without_losing_original():
    result = {"status": "ok", "artifacts": [{"kind": "image", "uri": "qa/image.png",
              "metadata": {"image_data_url": "data:image/png;base64," + "x" * 100000,
                           "file_hash": "test-only"}}]}
    async def invoke(name, arguments): return result
    runtime = PersistentProgramRuntime()
    outcome = await runtime.run("a", 'r = tool("fixture", {})\nr["artifacts"][0]',
                                invoke=invoke, tools=["fixture"])
    assert outcome["status"] == "completed"
    assert outcome["value"] == {"kind": "image", "uri": "qa/image.png", "metadata": {
        "inline_preview_omitted": True, "file_hash": "test-only"}}
    assert "image_data_url" in result["artifacts"][0]["metadata"]


@pytest.mark.asyncio
async def test_tool_description_program_example_is_executable(tmp_path):
    from lamtools_core.plugin_system.persistent_program import PROGRAM_DESCRIPTION
    import re
    (tmp_path / "a.json").write_text("[2, 3]", encoding="utf-8")
    (tmp_path / "b.json").write_text("[5, 7]", encoding="utf-8")
    source = re.search(r"source='([^']+)'", PROGRAM_DESCRIPTION).group(1).replace("\\n", "\n")
    kit = CoreBaseAgentKit(work_root=tmp_path, persistent_programs=PersistentProgramRuntime())
    result = await kit.execute_tool(RuntimeState(session_id="doc-example"), ToolCall(
        "program", "run_code", {"source": source, "tools": ["read_file"]},
    ))
    assert result.status == "ok", result.to_dict()
    assert result.metadata["program"]["result"] == 17
    assert len(result.metadata["program"]["receipts"]) == 2
