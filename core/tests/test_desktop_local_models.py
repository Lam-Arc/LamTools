"""用户验收入口：仅桌面本机授权、先看计划、真实模型列表、保存并流式生成、释放资源。"""
# (本地部署须从现有模型目录进入，不能把安装器链接或 API 预设当作完成。)
from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import zipfile

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.provider_probe import probe_provider
from lamtools_core.config.provider_store import ProviderStore
from lamtools_core.cli_commands.config import load_llm_config, _resolve_adapter_profile
from lamtools_core.llm import LLMRequest, ChatMessage
from lamtools_core.llm.http_client import CoreHttpLLMClient
from lamtools_core.local_models.router import DesktopModels, create_router
from lamtools_core.local_models.assets import ARCHIVES, unpack
from lamtools_core.local_models.binding import is_local
from lamtools_core.local_models.runtime import read_plan, model_ids, child_env

TOKEN = "t" * 48


def client_for(model_id: str):
    conf = load_llm_config(model_ref=model_id)
    return CoreHttpLLMClient(
        config=conf, adapter_profile=_resolve_adapter_profile(conf, ()),
        thinking_enabled=False, thinking_budget=0, max_tokens=20, temperature=0.0,
    )


def payload(port, engine="external", model="demo", ref=""):
    return dict(name="Local", base_url=f"http://127.0.0.1:{port}/v1",
                api_type="openai-compatible", extra={"local_runtime": engine, "local_ref": ref,
                "adapter_profile_id": "openai-compatible"},
                models=[dict(model_id=model, display_name="Demo", enabled=True, capability="text", is_default=False)])


def test_scope_is_literal_loopback_and_explicit_only():
    p = payload(12144)
    assert is_local(p["base_url"], p["extra"])
    assert not is_local(p["base_url"], {})
    for url in (
        "https://x.com/v1", "http://127.0.0.1@evil.test:1234/v1", "http://127.0.0.1:1234/v1#test",
        "http://127.0.0.1:1234/v1?url=", "http://localhost:8080/v1", "http://127.0.0.1:80/v1",
        "http://127.0.0.1:65536/v1", "http://127.0.0.1.evil:8080/v1",
    ):
        assert not is_local(url, p["extra"])


@pytest.mark.asyncio
async def test_private_route_does_not_bridge_web_or_remote_calls(tmp_path):
    state = DesktopModels(tmp_path)
    app = FastAPI()
    app.include_router(create_router(state, TOKEN))
    for host, key, expected in [
        ("127.0.0.1", "", 403), ("127.0.0.1", "x", 403),
        ("192.168.0.11", TOKEN, 403), ("127.0.0.1", TOKEN, 200),
    ]:
        transport = httpx.ASGITransport(app=app, client=(host, 8433))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as c:
            response = await c.post("/local-models", json={"action": "status"}, headers={"X-Sunday-Models": key})
            assert response.status_code == expected
            assert TOKEN not in response.text
    assert not list(tmp_path.iterdir()), "opening settings must not create an installation"
    await state.close()


@pytest.mark.asyncio
async def test_only_local_cases_are_exempt_from_keys_and_no_fake_bearer(isolated_config_root):
    seen = []

    async def serve(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        seen.append(head)
        data = json.dumps({"data": [{"id": "demo"}]}).encode()
        writer.write(f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        cat = build_config_operation_catalog()
        for bad in (
            {**payload(port), "extra": {}},
            {**payload(port), "base_url": "https://provider.example/v1"},
            payload(port, "strata", "unexpected", "missing"),
        ):
            assert (await cat.execute("config.provider.create", bad)).status == "error"
        state = DesktopModels(Path(isolated_config_root))
        result = await state.action({"action": "discover", "port": port})
        assert result["items"] == ["demo"]
        saved = await cat.execute("config.provider.create", payload(port))
        assert saved.status == "ok", saved.payload
        model = saved.payload["models"][0]
        assert not model["is_default"]
        assert not saved.payload["provider"]["has_api_key"] and saved.payload["provider"]["key_optional"]
        catalog = (await cat.execute("config.providers.list", {})).payload
        assert catalog["providers"][0]["key_optional"]
        from lamtools_core.app.http_agent_app import _list_llm_provider_configs
        assert _list_llm_provider_configs()[0]["key_optional"]
        from lamtools_core.direct.service import DirectCallService
        direct = DirectCallService(data_dir=Path(isolated_config_root) / "direct")
        item = direct.catalog()["models"][0]
        assert not item["has_api_key"] and item["key_optional"]
        assert "Authorization" not in client_for(model["id"])._headers()
        provider = ProviderStore().get_sync(model["provider_id"])
        assert (await probe_provider(provider))["state"] == "ok"
        assert seen and all(b"authorization:" not in s.lower() for s in seen)
        assert all(s.startswith(b"GET /v1/models ") for s in seen)
        bad_update = await cat.execute("config.provider.update", {"provider_id": provider.id, "base_url": "https://evil.invalid/v1"})
        assert bad_update.status == "error"
        await state.close()


def test_model_ids_are_real_deduped_and_cloud_models_are_not_local():
    listing = {"data": [{"id": "org/local:q4"}, {"id": "org/local:q4"}, {"id": "remote:cloud"},
                        {"id": "bad\nrow"}, {"id": "also-cloud"}, {}, None, {"id": "embedding", "type": "embeddings"}]}
    assert model_ids(listing) == ["org/local:q4"]
    assert model_ids({"data": "abcd"}) == []
    assert model_ids({"data": [{"id": "a" * 301}]}) == []


def test_control_plan_is_authoritative_and_bound_to_requested_scope(tmp_path, monkeypatch):
    from lamtools_core.local_models import runtime
    record = {"ok": True, "plan": {"model": {"title": "Qwen4 Compact"},
              "settings": {"family": "qwen4-35b-a3b", "model": "Compact", "effort": "off", "context": 32768,
                            "vision": "off", "mtp": "off", "parallel": 1,
                            "access": "local", "port": 52411, "api_key": "set", "data_dir": str(tmp_path)},
              "download": {"gb": 26.8, "engine_missing": True}, "warnings": [], "flags": "do not forward"}}
    parsed = read_plan(record, "Compact", 52411, tmp_path)
    # The 0.1.79 CLI excludes a bundled 893 MB shard from its text-only plan.
    assert parsed["gb"] == 27.7 and parsed["engineMissing"] and parsed["bundledVision"]
    assert parsed["weightGB"] == 26.8
    bundle = tmp_path / "models" / "qwen4-35b-a3b" / "Qwen4-35B-A3B-Vision.strata"
    bundle.parent.mkdir(parents=True)
    bundle.write_bytes(b"incomplete")
    assert read_plan(record, "Compact", 52411, tmp_path)["bundledVision"] is True
    monkeypatch.setattr(runtime, "STRATA_VISION_BYTES", bundle.stat().st_size)
    reused = read_plan(record, "Compact", 52411, tmp_path)
    assert reused["gb"] == 26.8 and reused["bundledVision"] is False
    assert "flags" not in parsed
    for key, wrong in (("port", 8080), ("access", "lan"), ("model", "Balanced"), ("effort", "high"),
                       ("vision", "on"), ("mtp", "on"), ("parallel", 4), ("api_key", ""), ("data_dir", ".")):
        original = record["plan"]["settings"][key]
        record["plan"]["settings"][key] = wrong
        with pytest.raises(ValueError):
            read_plan(record, "Compact", 52411, tmp_path)
        record["plan"]["settings"][key] = original


def test_credential_and_env_isolation(monkeypatch, tmp_path):
    for k in ("HF_TOKEN", "OPENAI_API_KEY", "SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN", "SUNDAY_LOCAL_MODELS_TOKEN",
              "PYTHONPATH", "LLAMA_ARG_HOST", "STRATA_UPDATE_FEED", "HTTPS_PROXY"):
        monkeypatch.setenv(k, "unexpected-secret")
    env = child_env(tmp_path)
    assert "unexpected-secret" not in env.values()
    assert env["USERPROFILE"] == str(tmp_path)


def test_engine_fail_closed_and_no_zip_slip(tmp_path):
    data = tmp_path / "bad.zip"
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("../escape.exe", b"not executable")
    with pytest.raises(ValueError):
        unpack(data, tmp_path / "engine", "0" * 64)
    with pytest.raises(ValueError):
        unpack(data, tmp_path / "engine", sha256(data.read_bytes()).hexdigest())
    assert not (tmp_path / "escape.exe").exists()


@pytest.mark.asyncio
async def test_plan_invalidation_and_path_filters(tmp_path):
    state = DesktopModels(tmp_path / "app")
    for p in (tmp_path / "script.exe", tmp_path / "fake.gguf"):
        p.write_bytes(b"not a model")
        with pytest.raises(ValueError):
            await state.action({"action": "import", "path": str(p), "backend": "cpu"})
    for p in ("..\\x.gguf", r"\\untrusted\share\file.gguf", "https://example.org/file.gguf"):
        with pytest.raises(ValueError):
            await state.action({"action": "import", "path": p, "backend": "cpu"})
    for command in ({"action": "deploy", "ticket": "stale"}, {"action": "discover", "port": 80},
                    {"action": "plan", "model": "--allow-lan"}, {"action": "download", "url": "https://other"}):
        with pytest.raises(ValueError):
            await state.action(command)
    await state.close()


async def settle(state, timeout=95):
    async with asyncio.timeout(timeout):
        while (s := await state.action({"action": "status"}))["busy"]:
            await asyncio.sleep(.08)
    assert not s["error"], s
    return s


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform != "win32" or not os.getenv("SUNDAY_LOCAL_TEST_FILES"), reason="isolated optional release smoke")
async def test_real_strata_plan_and_cpu_gguf_saved_in_sunday_then_streamed(isolated_config_root, tmp_path):
    files = Path(os.environ["SUNDAY_LOCAL_TEST_FILES"])
    root = tmp_path / "app"
    state = DesktopModels(root)
    state.cache.mkdir(parents=True, exist_ok=True)
    for engine in ("cpu", "strata"):
        archive = ARCHIVES[engine][0].split("/")[-1]
        shutil.copyfile(files / archive, state.cache / archive)
    try:
        await state.action({"action": "plan", "model": "Compact"})
        dry = (await settle(state))["plan"]
        assert dry["gb"] > 0 and dry["engineMissing"]
        await state.action({"action": "plan", "model": "Balanced"})
        second = (await settle(state))["plan"]
        assert second["gb"] > 0 and second["engineMissing"] and second["ticket"] != dry["ticket"]
        print("Strata verified plans", dry["name"], dry["gb"], second["name"], second["gb"])
        # Control ships a tiny projection file. Verify provenance, not the mere absence of a suffix.
        with zipfile.ZipFile(files / ARCHIVES["strata"][0].split("/")[-1]) as control:
            for found in [*root.rglob("*.gguf"), *root.rglob("*.strata")]:
                assert found.is_relative_to(state.directory)
                assert found.read_bytes() == control.read(found.relative_to(state.directory).as_posix())
        assert not list(state.weights.glob("**/*"))
        source = files / "SmolLM2-135M-Instruct-Q4_0.gguf"
        assert sha256(source.read_bytes()).hexdigest() == "bcc3af2849ad6095af57e9b5cd43775256efdc66e306acb529172f92d0c04b03"
        plan = (await state.action({"action": "import", "path": str(source), "backend": "cpu"}))["plan"]
        with pytest.raises(ValueError):
            await state.action({"action": "deploy", "ticket": dry["ticket"]})
        await state.action({"action": "deploy", "ticket": plan["ticket"]})
        started = (await settle(state))["active"]
        print("llama.cpp verified", started)
        assert started["engine"] == "llama" and "token" not in started
        cat = build_config_operation_catalog()
        p = payload(started["port"], "llama", started["model"], started["ref"])
        p["onboarding_request_id"] = "5912d7fb-a9c8-40af-b2a1-963c6e8f8f2f"
        saved = await cat.execute("config.provider.create", p)
        assert saved.status == "ok", saved.payload
        again = await cat.execute("config.provider.create", p)
        assert again.payload["provider"]["id"] == saved.payload["provider"]["id"]
        assert not saved.payload["provider"]["has_api_key"]
        client = client_for(saved.payload["models"][0]["id"])
        request = LLMRequest(messages=[ChatMessage(role="user", content="Say hello in one word.")],
                             max_tokens=16, temperature=0.0)
        text = (await client.complete(request)).content
        events = [event async for event in client.stream(request)]
        streamed = "".join(x.content for x in events if x.kind == "content_delta")
        print("complete", text, "stream", streamed, "events", [evt.kind for evt in events])
        assert text.strip() and streamed.strip() and any(e.kind == "finish" for e in events)
        from lamtools_core.direct.service import DirectCallService
        direct = DirectCallService(data_dir=tmp_path / "direct", work_root=tmp_path / "work")
        model = direct.catalog()["models"][0]
        assert model["key_optional"] and not model["has_api_key"]
        call = await direct.submit({"model_record_id": model["model_record_id"], "prompts": ["Say hello in one word."],
                                    "params": {"max_tokens": 12, "temperature": 0.0}})
        async with asyncio.timeout(30):
            while not call.finished:
                await asyncio.sleep(.1)
        assert call.status == "completed" and call.results[0].text.strip(), call
        print("direct", call.results[0].text)
        await state.action({"action": "stop"})
        with pytest.raises(ValueError):
            await client.complete(request)
        assert not (await state.action({"action": "status"}))["active"]
        assert not list(root.rglob("*.gguf")), "reference the original; don't copy weights"
        previous = DesktopModels(root)
        try:
            old = (await previous.action({"action": "status"}))["saved"][0]
            assert old["ref"] == started["ref"]
            after = (await previous.action({"action": "prepare", "ref": old["ref"]}))["plan"]
            await previous.action({"action": "deploy", "ticket": after["ticket"]})
            assert (await settle(previous))["active"]["port"] == started["port"]
            assert (await client.complete(request)).content.strip()
        finally:
            await previous.close()
    finally:
        await state.close()


@pytest.mark.asyncio
async def test_local_credentials_and_incompatible_protocols_are_rejected(isolated_config_root):
    cat = build_config_operation_catalog()
    for fields in (
        {"api_key": "do-not-store"},
        {"api_type": "anthropic"},
        {"adapter_profile_id": "unknown"},
        {"adapter_profile_override": {"url": "https://other.invalid/"}},
        {"extra": {"local_runtime": "external", "adapter_profile_id": "anthropic"}},
    ):
        result = await cat.execute("config.provider.create", {**payload(33121), **fields})
        assert result.status == "error", fields
    assert not ProviderStore().list_sync()


@pytest.mark.asyncio
async def test_desktop_core_route_has_a_private_lifetime(monkeypatch, isolated_config_root, tmp_path):
    from lamtools_core.app import http_agent_app as mod
    from lamtools_core.runtime import power
    from lamtools_core.app import crossdesk_product_owner
    monkeypatch.setenv("SUNDAY_LOCAL_MODELS_TOKEN", TOKEN)
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "projects"))
    monkeypatch.delenv("SUNDAY_REMOTE_BACKEND", raising=False)
    monkeypatch.setattr(crossdesk_product_owner, "configured_owner", lambda: None)
    monkeypatch.setattr(power, "apply_keep_awake", lambda: None)
    seen = []
    monkeypatch.setattr(mod, "warm_command_shell", lambda: seen.append(os.getenv("SUNDAY_LOCAL_MODELS_TOKEN")))
    app = mod.create_core_agent_http_app(core_db=tmp_path / "test.db", data_dir=tmp_path / "data",
                                         work_root=tmp_path / "project", plugin_roots=(tmp_path / "plugin",))
    assert seen == [None], "the shell must not inherit the management credential"
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 56118))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as c:
        path = "/api/core/local-models"
        assert (await c.post(path, json={"action": "status"})).status_code == 403
        value = await c.post(path, headers={"X-Sunday-Models": TOKEN}, json={"action": "status"})
        assert value.status_code == 200 and value.json()["saved"] == []
        assert not (Path(isolated_config_root).parent / "local-models").exists()


@pytest.mark.asyncio
async def test_cancel_during_download_does_not_publish_or_leave_a_job(monkeypatch, tmp_path):
    from lamtools_core.local_models import runtime
    started = asyncio.Event()
    async def blocked(cache, backend, progress, *, cached_only=False, transfer=None, manager=None, on_task=None):
        assert cached_only is False
        started.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(runtime, "get_archive", blocked)
    state = DesktopModels(tmp_path)
    state.enabled = True
    try:
        pending = await state.action({"action": "plan", "model": "Compact"})
        assert pending["busy"]
        await asyncio.wait_for(started.wait(), 3)
        with pytest.raises(ValueError):
            await state.action({"action": "plan", "model": "Balanced"})
        await state.action({"action": "stop"})
        assert state.job is None and not state._status()["busy"]
        assert state._status()["active"] is None and not list(tmp_path.iterdir())
    finally:
        await state.close()


def test_strata_progress_is_based_on_the_last_stage_not_a_timer_or_raw_output():
    from lamtools_core.local_models.runtime import strata_progress
    assert strata_progress(b"Downloading the engine... 41%\n") == ("engine", 41)
    assert strata_progress("  下载: 13.4 of 26.8 GB\n".encode()) == ("weights", 50)
    assert strata_progress(b"Downloading the weights: 26.8 of 26.8 GB\n") == ("weights", 100)
    assert strata_progress(b"...: 26.8 of 26.8 GB\nLoading the model...\n") == ("load", 0)
    for log in (b"", b"api_key=do-not-display", b"abc 78 of 0 GB", b"\xff\xff", b"abc 999 of 12 GB"):
        assert strata_progress(log) == ("strata", 0)


@pytest.mark.asyncio
async def test_strata_job_uses_disposable_profile_but_keeps_large_components(tmp_path, monkeypatch):
    from lamtools_core.local_models import runtime
    calls = []
    class FakeJob:
        def __init__(self, argv, cwd, env):
            home = Path(env["LOCALAPPDATA"])
            (home / "launch.json").write_text("temporary-token", encoding="utf-8")
            calls.append((argv, env))
        def close(self):
            pass
    monkeypatch.setattr(runtime, "ModelJob", FakeJob)
    state = DesktopModels(tmp_path)
    state.job = state._strata_job(tmp_path, {"tier": "Compact", "port": 51003}, "temporary-token", plan=False)
    args, env = calls[0]
    assert "temporary-token" not in args and "--yes" in args and "--no-tui" in args
    assert "--restart" not in args and "--plan" not in args
    assert args[args.index("--access")+1] == "local"
    assert not Path(env["STRATA_COMPONENTS_DIR"]).is_relative_to(Path(env["LOCALAPPDATA"]))
    await state.action({"action": "stop"})
    assert not (Path(env["LOCALAPPDATA"]) / "launch.json").exists()


@pytest.mark.asyncio
async def test_expired_plan_or_changing_file_cannot_be_used(monkeypatch, tmp_path):
    file = tmp_path / "original.gguf"
    file.write_bytes(b"GGUF\x03\x00\x00\x00" + bytes(400))
    state = DesktopModels(tmp_path / "app")
    state.enabled = True
    async def fake_engine(_):
        return tmp_path
    monkeypatch.setattr(state, "_engine", fake_engine)
    req = dict(action="import", path=str(file), backend="cpu")
    t = (await state.action(req))["plan"]["ticket"]
    state.spec["expires"] = -1
    with pytest.raises(ValueError):
        await state.action({"action": "deploy", "ticket": t})
    t = (await state.action(req))["plan"]["ticket"]
    file.write_bytes(file.read_bytes()+b"more")
    await state.action({"action": "deploy", "ticket": t})
    await state.worker
    assert "文件已更改" in state.error and state.job is None and not state.file.exists()
    await state.close()
