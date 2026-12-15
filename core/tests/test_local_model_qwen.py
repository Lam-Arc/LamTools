"""Opt-in, real Windows Qwen4 smoke. No CI download, mock endpoint or daily provider store."""
# (实际流式调用，再由正式 Agent 读取随机生成的取件码。)
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import secrets
import sys
import time

import pytest

from lamtools_core.app.default_agent import CoreAgentPaths, CoreAgentSpec, create_core_agent_operations
from lamtools_core.app.http_agent_app import CoreConfigRoutingLLMClient
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.local_models.assets import ARCHIVES
from lamtools_core.local_models.runtime import DesktopModels


async def stream_reply(router):
    question = "一件商品原价 128 元，先打八折，再减 12 元。请直接回答最终应付金额，单位为元。"
    request = LLMRequest(messages=[ChatMessage("user", question)], max_tokens=512, temperature=0)
    started = time.perf_counter()
    reply, first, usage, finish = [], None, None, None
    async with asyncio.timeout(150):
        async for event in router.stream(request):
            if event.kind == "content_delta" and event.content:
                if first is None:
                    first = time.perf_counter()
                reply.append(event.content)
            if event.usage:
                usage = event.usage.to_dict()
            if event.finish_reason:
                finish = event.finish_reason
            assert event.kind != "error"
    text = "".join(reply).strip()
    result = {
        "question": question, "reply": text[:200], "firstTextSeconds": round(first - started, 3) if first else None,
        "totalSeconds": round(time.perf_counter() - started, 3), "usage": usage, "finish": finish,
    }
    print("chat", json.dumps(result, ensure_ascii=False), flush=True)
    assert "90.4" in text and usage and usage["completion_tokens"] > 0
    return result


async def register(live, work):
    catalog = build_config_operation_catalog()
    result = await catalog.execute("config.provider.create", {
        "name": f"Strata · {live['name']}", "api_type": "openai-compatible",
        "base_url": f"http://127.0.0.1:{live['port']}/v1",
        "extra": {"local_runtime": "strata", "local_ref": live["ref"], "adapter_profile_id": "openai-compatible"},
        "models": [{
            "model_id": live["model"], "display_name": live["name"], "capability": "text", "enabled": True,
            "thinking_supported": False, "context_window": 32768, "max_output_tokens": 4096,
            "is_default": False, "temperature": .2,
        }],
    })
    assert result.status == "ok" and not result.payload["provider"]["has_api_key"]
    ref = result.payload["models"][0]["id"]
    return ref, CoreConfigRoutingLLMClient(
        default_model_ref=ref, work_root=str(work), temperature=0, thinking_enabled=False, thinking_budget=0, max_tokens=512,
    )


async def run_agent(root, ref, router):
    # A permission tier gates execution; loadtools separately scopes the advertised schema.
    from lamtools_core.config.root import core_config_file
    load_tools = core_config_file("loadtools.jsonc")
    assert load_tools.resolve().is_relative_to(root.resolve())
    load_tools.parent.mkdir(parents=True, exist_ok=True)
    with load_tools.open("x", encoding="utf-8") as file:
        json.dump({"modes": {"chat": {
            "description": "Read only the temporary project files", "tools": ["read_file", "list_dir"],
        }}}, file)
    work = root / "project"
    work.mkdir(exist_ok=True)
    code = secrets.token_hex(4).upper()
    rows = [f"A{index:02d},{code if index == 17 else secrets.token_hex(4).upper()}" for index in range(12, 20)]
    fixture = work / "orders.csv"
    fixture.write_text("order,pickup_code\n" + "\n".join(rows) + "\n", encoding="utf-8")
    start = time.perf_counter()
    ops = create_core_agent_operations(
        spec=CoreAgentSpec(default_model=ref),
        paths=CoreAgentPaths(data_dir=root / "agent", work_root=work),
        model_provider=router, plugin_roots=[root / "empty_plugins"],
        command_core_roots=[], command_member_roots=[],
    )
    question = "请用 read_file 读取当前项目的 orders.csv，查找 A17 对应的取件码。只回复该取件码本身，不要猜测。"
    async with asyncio.timeout(420):
        result = await ops.execute("turn.start", {
            "thread_id": "qwen-proof-" + secrets.token_hex(4),
            "message": question, "model_id": ref, "max_tokens": 512, "temperature": 0.0,
            "work_root": str(work), "active_tier": "read_only", "active_mode": "chat", "approval_policy": "require",
            "tier_tools": {"read_only": ["read_file", "list_dir"]},
            "thinking_enabled": False, "allow_access_outside_workdir": False,
        })
    report = result.payload
    items = report.get("run_items", [])
    tools = [i for i in items if i["kind"] in ("tool_call", "tool_result")]
    actual = str(report.get("message", "")).strip()
    reads = [item for item in tools if item["kind"] == "tool_result" and item.get("status") == "completed"
             and "read_file" in json.dumps(item) and code in json.dumps(item)]
    usage = [item["payload"].get("runtime_metrics", {}) for item in items if item["kind"] == "usage"]
    # Core emits one usage item per response, not a cumulative counter.
    calls = [metrics.get("llm_calls") for metrics in usage]
    evidence = {
        "operation": "turn.start", "mode": "chat", "toolset": ["read_file", "list_dir"], "question": question, "status": result.status,
        "snapshot": report.get("snapshot", {}).get("status"), "decision": report.get("decision"),
        "confirmedReads": len(reads), "source": rows[4:7],
        "llmCalls": sum(calls) if calls and all(isinstance(n, int) for n in calls) else None,
        "item_kinds": [i["kind"] for i in items],
        "expected": code, "answer": actual[:200], "matches": actual == code,
        "seconds": round(time.perf_counter() - start, 2),
    }
    print("agent", json.dumps(evidence, ensure_ascii=False), flush=True)
    assert result.status == "ok" and evidence["snapshot"] == "completed"
    assert all(any(i["kind"] == k for i in items) for k in ("tool_call", "tool_result"))
    assert reads, "no completed read_file result contained the generated code"
    assert code not in question and actual == code
    return evidence


# Only the test profile is narrowed; the real integration below uses Core's own file reader.
@pytest.mark.asyncio
async def test_qwen_fixture_loads_only_two_read_only_tools(tmp_path, isolated_config_root):
    from lamtools_core.llm import LLMStreamEvent, LLMToolCall
    import re

    requests = []

    class Fixture:
        async def complete(self, request):
            raise AssertionError("This fixture must reach streaming Agent dispatch")

        async def stream(self, request):
            requests.append({tool["function"]["name"] for tool in request.tools})
            results = [m for m in request.messages if m.role == "tool"]
            if not results:
                call = LLMToolCall(id="fixture", name="read_file", arguments={"path": "orders.csv"})
                yield LLMStreamEvent(kind="done", tool_calls=[call])
                return
            match = re.search(r"A17,([0-9A-F]{8})", str(results[-1].content))
            assert match
            yield LLMStreamEvent(kind="content_delta", content=match[1])
            yield LLMStreamEvent(kind="done")

    evidence = await run_agent(tmp_path, "fixture", Fixture())
    assert evidence["confirmedReads"] == 1
    assert requests == [{"read_file", "list_dir"}] * 2
    assert evidence["llmCalls"] == len(requests)


async def wait_for_worker(runtime, timeout):
    phase, started = "", time.perf_counter()
    async with asyncio.timeout(timeout):
        while runtime.worker and not runtime.worker.done():
            if phase != runtime.phase:
                phase = runtime.phase
                print("stage", phase, round(time.perf_counter() - started, 1), flush=True)
            await asyncio.sleep(.4)
    status = await runtime.action({"action": "status"})
    assert not status["error"], status["error"]
    return status


@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("SUNDAY_QWEN_TEST_ROOT"),
                    reason="requires an isolated installation with verified Qwen4 weights and CUDA engine")
@pytest.mark.asyncio
async def test_real_qwen4_agent(tmp_path, isolated_config_root, monkeypatch):
    root = Path(os.environ["SUNDAY_QWEN_TEST_ROOT"]).resolve(strict=True)
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "projects"))
    runtime = DesktopModels(root)
    assert (runtime.cache / ARCHIVES["strata"][0].split("/")[-1]).is_file()
    assert (root / "components").is_dir()
    assert (runtime.weights / "models" / "qwen4-35b-a3b" / "Qwen4-35B-A3B-Compact.strata").is_file()
    try:
        status = await runtime.action({"action": "status"})
        print("hardware", status["device"], flush=True)
        await runtime.action({"action": "plan", "model": "Compact"})
        status = await wait_for_worker(runtime, 120)
        plan = status["plan"]
        print("plan", plan["name"], plan["gb"], plan["engineMissing"], flush=True)
        assert plan["gb"] == 0 and not plan["engineMissing"], "refusing to fetch missing files"
        start = time.perf_counter()
        await runtime.action({"action": "deploy", "ticket": plan["ticket"]})
        status = await wait_for_worker(runtime, 600)
        live = status["active"]
        assert runtime.job and runtime.job.owns(live["port"])
        print("ready", live["model"], round(time.perf_counter() - start, 2), status["device"], flush=True)
        work = tmp_path / "project"
        work.mkdir()
        ref, router = await register(live, work)
        await stream_reply(router)
        await runtime.action({"action": "verify"})
        await runtime.checker
        check = (await runtime.action({"action": "status"}))["check"]
        print("tool check", check, flush=True)
        await run_agent(tmp_path, ref, router)
        assert check["state"] == "passed"
    finally:
        await runtime.close()
        assert runtime.job is None and runtime.active is None
