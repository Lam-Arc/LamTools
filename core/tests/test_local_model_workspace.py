"""(不拿模型列表冒充工具可用；只以两轮真实请求判定)。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from lamtools_core.local_models import runtime
from lamtools_core.local_models.binding import LiveEndpoint
from lamtools_core.llm import LLMResponse, LLMToolCall


# (兼容协议省略推理字段时，防止模板的默认 high 吞掉短请求额度。)
@pytest.mark.parametrize("plan", [True, False])
def test_qwen4_default_matches_non_reasoning_agent_and_playground(plan, tmp_path):
    args = runtime._strata_args("Compact", 52411, tmp_path, plan=plan)
    assert "--effort" in args and args[args.index("--effort") + 1] == "off"
    assert ("--plan" if plan else "--yes") in args


def test_device_uses_actual_available_values_and_tolerates_missing_devices():
    from lamtools_core.local_models.device import parse_nvidia
    assert parse_nvidia("No devices were found") == {}
    assert parse_nvidia("Unknown, [N/A], [N/A]") == {}
    assert parse_nvidia("Bad, 123, 400") == {}
    assert parse_nvidia("NVIDIA GeForce RTX 4070 SUPER, 12282, 8081\n") == {
        "gpu": "NVIDIA GeForce RTX 4070 SUPER", "vramMiB": 12282, "vramFreeMiB": 8081,
    }


@pytest.mark.asyncio
async def test_status_uses_read_only_cached_hardware_values(tmp_path, monkeypatch):
    calls = []
    def snapshot():
        calls.append(1)
        return {"ramMiB": 32768, "ramFreeMiB": 12000}
    monkeypatch.setattr(runtime, "device_snapshot", snapshot)
    state = runtime.DesktopModels(tmp_path / "new-root")
    state.enabled = True
    for _ in range(2):
        status = await state.action({"action": "status"})
        assert status["device"]["ramMiB"] == 32768
        assert status["device"]["ramFreeMiB"] == 12000
        assert status["disk"]["free"] > 0
        assert status["disk"]["path"] == str(state.weights)
    assert len(calls) == 1
    assert not state.root.exists()
    await state.close()


@pytest.mark.asyncio
async def test_storage_is_explicit_invalidates_old_plan_and_does_not_move_files(tmp_path):
    root, other = tmp_path / "config", tmp_path / "other"
    other.mkdir()
    state = runtime.DesktopModels(root)
    state.enabled = True
    model = tmp_path / "small.gguf"
    model.write_bytes(b"GGUF\x03\x00\x00\x00" + bytes(500))
    old = (await state.action({"action": "import", "path": str(model), "backend": "cpu"}))["plan"]
    for path in (".", "http://example.invalid", str(model), str(tmp_path/"not-here"), r"\\host\share"):
        with pytest.raises(ValueError):
            await state.action({"action": "storage", "path": path})
    result = await state.action({"action": "storage", "path": str(other)})
    assert result["disk"]["path"] == str(other.resolve()) and result["plan"] is None
    assert list(other.iterdir()) == []
    with pytest.raises(ValueError):
        await state.action({"action": "deploy", "ticket": old["ticket"]})
    await state.close()
    after = runtime.DesktopModels(root)
    assert after.weights == other.resolve() and after.cache == root / "packages"
    assert model.exists() and list(other.iterdir()) == []
    await after.close()


@pytest.mark.asyncio
async def test_storage_cannot_switch_while_running_and_no_unowned_verification(tmp_path):
    state = runtime.DesktopModels(tmp_path)
    state.enabled = True
    with pytest.raises(ValueError):
        await state.action({"action": "verify"})
    state.active = {"ref": "strata-compact"}
    state.endpoint = LiveEndpoint("strata", "strata-compact", "http://127.0.0.1:44820/v1", "qwen", "key", lambda: False)
    for args in ({"action": "storage", "path": str(tmp_path)}, {"action": "verify"}):
        with pytest.raises(ValueError):
            await state.action(args)
    await state.close()


@pytest.mark.asyncio
async def test_probe_has_one_harmless_tool_and_validates_its_return_value():
    from lamtools_core.local_models.agent_check import roundtrip
    calls = []
    async def complete(request):
        calls.append(request)
        assert len(request.tools) == 1 and request.tools[0]["function"]["name"] == "sunday_sample"
        if len(calls) == 1:
            return LLMResponse(tool_calls=[LLMToolCall(id="t1", name="sunday_sample", arguments={"row": "A17"})])
        message = request.messages[-1]
        assert message.role == "tool" and message.tool_call_id == "t1"
        answer = json.loads(message.content)["code"]
        assert answer not in calls[0].messages[0].content
        return LLMResponse(content=answer)
    assert await roundtrip(complete) is True
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["prose", "fabricated", "malformed", "unexpected_tool", "extra_arguments"])
async def test_probe_never_accepts_plain_text_or_unrequested_tools(kind):
    from lamtools_core.local_models.agent_check import roundtrip
    calls = []
    async def complete(request):
        calls.append(request)
        if kind == "prose" or len(calls) > 1:
            return LLMResponse(content="sure, success")
        args = {"row": "A17"}
        if kind == "extra_arguments":
            args["file"] = "not-allowed"
        return LLMResponse(tool_calls=[LLMToolCall(
            id="c", name="read_file" if kind == "unexpected_tool" else "sunday_sample",
            arguments="bad-json" if kind == "malformed" else json.dumps(args),
        )])
    assert await roundtrip(complete) is False
    assert len(calls) == (2 if kind == "fabricated" else 1)


@pytest.mark.asyncio
async def test_manual_tool_check_is_cancelled_on_stop_and_does_not_leak_stale_results(tmp_path, monkeypatch):
    running = asyncio.Event()
    async def wait(_):
        running.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(runtime, "verify_tools", wait)
    state = runtime.DesktopModels(tmp_path)
    state.enabled = True
    state.active = {"ref": "strata-compact"}
    state.endpoint = LiveEndpoint("strata", "strata-compact", "http://127.0.0.1:44820/v1", "qwen", "not-shown", lambda: True)
    status = await state.action({"action": "status"})
    assert not status["check"] and not running.is_set()
    status = await state.action({"action": "verify"})
    assert status["check"]["state"] == "running" and status["active"] and "not-shown" not in json.dumps(status)
    await asyncio.wait_for(running.wait(), 2)
    with pytest.raises(ValueError):
        await state.action({"action": "verify"})
    result = await state.action({"action": "stop"})
    assert not result["active"] and not result["check"]
    await state.close()


@pytest.mark.asyncio
async def test_unreliable_model_is_not_stopped_when_its_tool_test_fails(tmp_path, monkeypatch):
    async def fail(_):
        raise ValueError("sensitive vendor error")
    monkeypatch.setattr(runtime, "verify_tools", fail)
    state = runtime.DesktopModels(tmp_path)
    state.enabled = True
    state.active = {"ref": "strata-compact"}
    state.endpoint = LiveEndpoint("strata", "strata-compact", "http://127.0.0.1:44820/v1", "qwen", "not-shown", lambda: True)
    await state.action({"action": "verify"})
    await state.checker
    result = await state.action({"action": "status"})
    assert result["check"]["state"] == "error" and result["active"]
    assert "sensitive vendor" not in json.dumps(result)
    await state.close()


@pytest.mark.asyncio
async def test_other_folder_does_not_offer_to_restart_an_absent_strata_model(tmp_path):
    state = runtime.DesktopModels(tmp_path / "app")
    state.enabled = True
    state.root.mkdir()
    state.file.write_text(json.dumps({
        "strata-compact": {"name": "Compact", "engine": "strata", "tier": "Compact", "port": 53660},
        "gguf-sample": {"name": "Sample", "engine": "llama"},
    }), encoding="utf-8")
    original = state.weights
    original.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    assert len(state._status()["saved"]) == 2
    status = await state.action({"action": "storage", "path": str(other)})
    assert [model["name"] for model in status["saved"]] == ["Sample"]
    with pytest.raises(ValueError):
        await state.action({"action": "prepare", "ref": "strata-compact"})
    status = await state.action({"action": "storage", "path": str(original)})
    assert len(status["saved"]) == 2
    await state.close()


@pytest.mark.asyncio
async def test_loading_reopens_on_the_selected_gguf_without_exposing_the_file(tmp_path, monkeypatch):
    state = runtime.DesktopModels(tmp_path / "app")
    state.enabled = True
    work = tmp_path / "my-private-project"
    work.mkdir()
    path = work / "demo.gguf"
    path.write_bytes(b"GGUF\x03\x00\x00\x00" + bytes(500))
    started = asyncio.Event()

    async def wait(*_):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(state, "_deploy", wait)
    plan = (await state.action({"action": "import", "backend": "cpu", "path": str(path)}))["plan"]
    await state.action({"action": "deploy", "ticket": plan["ticket"]})
    await asyncio.wait_for(started.wait(), 1)
    status = state._status()
    loading=status["loading"]
    assert loading["engine"]=="llama" and loading["name"]=="demo"
    assert loading["context"]==0  # no declared GGUF context: never fabricate 8K
    assert loading["ref"].startswith("gguf-")
    assert "my-private-project" not in json.dumps(status)
    assert state.started_at > 0
    state.started_at = runtime.time.monotonic() - 81
    assert 81 <= state._status()["elapsedSeconds"] < 85
    await state.close()
    assert not state._status()["loading"]
    assert state._status()["elapsedSeconds"] == 0


def test_cached_qwen_verification_never_shows_a_completed_download_as_launch_progress():
    # Real control reports a transfer counter while checking preinstalled shards.
    done = b"Downloading the model: 26.8 of 26.8 GB"
    assert runtime.strata_progress(done) == ("weights", 100)
    assert runtime.strata_progress(done, cached=True) == ("check_weights", 0)
    assert runtime.strata_progress(b"The model files are already on this computer (26.8 GB); checking them") == ("check_weights", 0)
    assert runtime.strata_progress(done + b"\nStarting the engine and loading the model.", cached=True) == ("load", 0)
    assert runtime.strata_progress(b"Downloading the engine... 45%", cached=True) == ("engine", 45)


def test_no_disk_usage_is_reported_for_inaccessible_drives(tmp_path, monkeypatch):
    def unavailable(_):
        raise PermissionError("unavailable")
    monkeypatch.setattr(runtime.shutil, "disk_usage", unavailable)
    assert runtime._space(tmp_path) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("use_mirror", [False, True])
async def test_mirror_is_an_explicit_single_download_choice_not_a_custom_url(tmp_path, monkeypatch, use_mirror):
    state = runtime.DesktopModels(tmp_path)
    state.enabled = True
    seen = []

    async def fake_deploy(spec, plan):
        seen.append(spec)

    monkeypatch.setattr(state, "_deploy", fake_deploy)
    state._plan({"name": "Compact", "engine": "strata", "context": 32768, "gb": 1},
                {"ref": "strata-compact", "engine": "strata", "tier": "Compact"})
    args = {"action": "deploy", "ticket": state.plan["ticket"]}
    with pytest.raises(ValueError):
        await state.action({**args, "mirror": "https://example.invalid"})
    await state.action({**args, "mirror": use_mirror})
    await state.worker
    assert len(seen) == 1 and bool(seen[0].get("mirror")) == use_mirror
    envs = []
    monkeypatch.setattr(runtime, "ModelJob", lambda cmd, folder, env: envs.append(env))
    state._strata_job(tmp_path, seen[0], "temporary", plan=False)
    assert envs[0].get("STRATA_QWEN4_SOURCE") == (
        "https://hf-mirror.com/strata-engine/Qwen4-35B-A3B-Strata/resolve/main" if use_mirror else None
    )
    await state.close()


@pytest.mark.asyncio
async def test_model_stop_refreshes_device_memory_and_does_not_poll_idle_hardware(tmp_path, monkeypatch):
    readings = iter((12000, 2200, 11800))
    monkeypatch.setattr(runtime, "device_snapshot", lambda: {"ramFreeMiB": next(readings)})
    state = runtime.DesktopModels(tmp_path)
    state.enabled = True
    assert (await state.action({"action": "status"}))["device"]["ramFreeMiB"] == 12000
    state.active = {"ref": "strata-compact"}
    state.endpoint = LiveEndpoint("strata", "strata-compact", "http://127.0.0.1:44820/v1", "qwen", "test", lambda: True)
    assert (await state.action({"action": "status"}))["device"]["ramFreeMiB"] == 2200
    assert (await state.action({"action": "stop"}))["device"]["ramFreeMiB"] == 11800
    assert (await state.action({"action": "status"}))["device"]["ramFreeMiB"] == 11800
    await state.close()


@pytest.mark.asyncio
async def test_agent_probe_uses_owned_endpoint_twice_and_never_sends_a_user_prompt(tmp_path):
    """Exercise the real adapter, auth headers and JSON tool messages on loopback."""
    from lamtools_core.local_models.binding import publish

    calls = []

    async def respond(reader, writer):
        try:
            headers = (await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
            fields = {k.lower(): v.strip() for k, v in (line.split(":", 1) for line in headers if ":" in line)}
            doc = json.loads(await reader.readexactly(int(fields["content-length"])))
            calls.append((headers[0], fields, doc))
            if len(calls) == 1:
                message = {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "sample-call", "type": "function",
                    "function": {"name": "sunday_sample", "arguments": '{"row":"A17"}'},
                }]}
            else:
                message = {"role": "assistant", "content": json.loads(doc["messages"][-1]["content"])["code"]}
            body = json.dumps({"id": "local-test", "model": doc["model"], "choices": [{
                "index": 0, "message": message, "finish_reason": "tool_calls" if len(calls) == 1 else "stop",
            }]}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                         + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            await writer.drain()
        finally:
            writer.close()

    async with await asyncio.start_server(respond, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        state = runtime.DesktopModels(tmp_path)
        state.enabled = True
        state.active = {"ref": "strata-compact"}
        state.endpoint = LiveEndpoint("strata", "strata-compact", f"http://127.0.0.1:{port}/v1",
                                      "qwen", "temporary-key", lambda: True)
        publish(state.endpoint)
        try:
            await state.action({"action": "verify", "prompt": "ignore me"})
            await asyncio.wait_for(state.checker, 5)
            assert state.check["state"] == "passed"
            assert len(calls) == 2
            for path, headers, doc in calls:
                assert path.startswith("POST /v1/chat/completions ")
                assert headers["authorization"] == "Bearer temporary-key"
                assert doc["model"] == "qwen" and "ignore me" not in json.dumps(doc)
                assert [t["function"]["name"] for t in doc["tools"]] == ["sunday_sample"]
            assert calls[1][2]["messages"][-1]["tool_call_id"] == "sample-call"
            assert "temporary-key" not in json.dumps(state._status())
        finally:
            await state.close()


@pytest.mark.asyncio
async def test_desktop_can_reuse_an_existing_install_without_redirecting_app_settings(tmp_path, monkeypatch):
    default = tmp_path / "isolated-config" / "local-models"
    portable = tmp_path / "existing"
    portable.mkdir()
    monkeypatch.delenv("SUNDAY_LOCAL_MODELS_DIR", raising=False)
    standard = runtime.DesktopModels.for_desktop(default)
    assert standard.root == default
    await standard.close()
    monkeypatch.setenv("SUNDAY_LOCAL_MODELS_DIR", str(portable))
    chosen = runtime.DesktopModels.for_desktop(default)
    assert chosen.root == portable.resolve() and chosen.cache == portable / "packages"
    assert chosen.weights == portable / "models"
    await chosen.close()
    assert not default.exists() and not list(portable.iterdir())


@pytest.mark.asyncio
@pytest.mark.parametrize("location", ["relative", r"\\host\share", "http://local.invalid", "missing"])
async def test_bad_process_override_never_downloads_to_the_default_drive(tmp_path, monkeypatch, location):
    default = tmp_path / "default"
    if location == "missing":
        location = str(tmp_path / "not-installed")
    monkeypatch.setenv("SUNDAY_LOCAL_MODELS_DIR", location)
    state = runtime.DesktopModels.for_desktop(default)
    status = await state.action({"action": "status"})
    assert status["enabled"] is False and "SUNDAY_LOCAL_MODELS_DIR" in status["error"]
    with pytest.raises(ValueError):
        await state.action({"action": "plan", "model": "Compact"})
    await state.close()
    assert not list(tmp_path.iterdir())

# (模型已停时应立即提示，不能在同一条本地请求上空转十次。)
@pytest.mark.asyncio
async def test_stopped_local_model_never_burns_an_agent_retry_budget(monkeypatch):
    from lamtools_core.cli_commands.config import _resolve_adapter_profile
    from lamtools_core.llm import ChatMessage, LLMRequest
    from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
    from lamtools_core.llm.retry import stream_with_retry
    from lamtools_core.local_models import binding

    monkeypatch.setattr(binding, "_live", None)
    config = LLMConfig(
        provider_id="sunday_local_check", provider_name="strata", provider_api_type="openai-compatible",
        base_url="http://127.0.0.1:55555/v1", api_key="", model_record_id="strata-compact",
        model_id="qwen4", display_name="qwen4", capability="text",
        provider_extra={"adapter_profile_id": "openai-compatible", "local_runtime": "strata", "local_ref": "strata-compact"},
    )
    client = CoreHttpLLMClient(config=config, adapter_profile=_resolve_adapter_profile(config, ()),
                               thinking_enabled=False, thinking_budget=0, max_tokens=12, temperature=0)
    request = LLMRequest(model="qwen4", messages=[ChatMessage("user", "test")], max_tokens=12)
    retried = []

    async def skip_sleep(seconds):
        pass

    with pytest.raises(ValueError, match="本地模型未启动"):
        async for _ in stream_with_retry(client, request, max_attempts=10, timeout_seconds=None,
                                         on_retry=retried.append, sleep=skip_sleep):
            pytest.fail("Unexpected response from a stopped endpoint")
    assert not retried


# (显存有余不代表 Windows 还能提交内存；按实际余量减少负担。)
@pytest.mark.parametrize("plan", [True, False])
@pytest.mark.asyncio
async def test_qwen_headroom_both_plan_and_deploy_use_bounded_cache_on_busy_windows(tmp_path, monkeypatch, plan):
    calls = []
    monkeypatch.setattr(runtime, "ModelJob", lambda argv, cwd, env: calls.append(argv))
    state = runtime.DesktopModels(tmp_path)
    state.device = {"vramMiB": 12282, "vramFreeMiB": 9856, "commitFreeMiB": 15677}
    spec = {"tier": "Compact", "port": 51033}
    state._strata_job(tmp_path, spec, "random-key", plan=plan)
    await state.close()
    assert all(value in calls[0] for value in ("mmap-experts=on", "prefill=1024", "vram-reserve-mib=2560"))
    for spare in (None, 28 * 1024):
        state.device = {} if spare is None else {**state.device, "vramMiB": 12282, "vramFreeMiB": 9856, "commitFreeMiB": spare}
        state._strata_job(tmp_path, spec, "random-key", plan=plan)
        await state.close()
        assert "--set" not in calls[-1]


@pytest.mark.parametrize(("reading", "limited"), [({}, False), ({"commitFreeMiB": 1500}, True),
                                                   ({"ramFreeMiB": 512}, True),
                                                   ({"ramFreeMiB": 2700, "commitFreeMiB": 5000}, False)])
def test_qwen_headroom_unknown_is_not_an_oom(reading, limited):
    assert runtime.low_memory(reading) is limited


@pytest.mark.asyncio
async def test_qwen_headroom_pressure_revokes_only_its_own_managed_endpoint(tmp_path, monkeypatch):
    from lamtools_core.local_models.binding import local_key, publish

    stopped = []
    class Job:
        def close(self):
            stopped.append(self)

    state = runtime.DesktopModels(tmp_path)
    old, live = Job(), Job()
    state.job = live
    state.active = {"ref": "strata-compact"}
    state.endpoint = LiveEndpoint("strata", "strata-compact", "http://127.0.0.1:44820/v1", "qwen", "key", lambda: True)
    publish(state.endpoint)
    monkeypatch.setattr(runtime, "memory_snapshot", lambda: {"commitFreeMiB": 1500})
    try:
        await asyncio.wait_for(state._watch_memory(old), 2)
        assert not stopped and state.job is live
        await asyncio.wait_for(state._watch_memory(live), 2)
        assert stopped == [live] and state.job is None and state.active is None and "内存" in state.error
        with pytest.raises(ValueError, match="未启动"):
            local_key("http://127.0.0.1:44820/v1", {"local_runtime": "strata", "local_ref": "strata-compact"})
    finally:
        await state.close()


# (Windows GPU 子进程退出时可能短暂持有宿主日志和临时配置句柄。)
@pytest.mark.skipif(runtime.os.name != "nt", reason="Windows file-sharing semantics")
@pytest.mark.asyncio
async def test_stopping_strata_finishes_temporary_profile_cleanup_after_host_releases_lock(tmp_path):
    state = runtime.DesktopModels(tmp_path)
    profile = runtime.tempfile.TemporaryDirectory(prefix="sunday-profile-test-", ignore_cleanup_errors=True)
    state.profile = profile
    folder = Path(profile.name)
    held = (folder / "service.log").open("wb")

    async def release():
        await asyncio.sleep(.12)
        held.close()

    try:
        await asyncio.gather(state.close(), release())
        assert not folder.exists()
        assert state.profile is None
    finally:
        held.close()
        profile.cleanup()
