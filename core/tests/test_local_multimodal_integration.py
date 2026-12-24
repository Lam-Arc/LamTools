import asyncio
import dataclasses
import hashlib
import io
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from lamtools_core.local_models import runtime, tide_compact as tide, tide_service
from lamtools_core.local_models.binding import LiveEndpoint, publish, revoke, managed_model_capability
from lamtools_core.local_models.file_verification import Verification
from lamtools_core.local_models.realtime import Realtime
from fastapi import HTTPException
from test_gguf_context import _gguf, _Job


@pytest.mark.asyncio
async def test_first_install_prepares_vision_and_reuses_without_manual_json(tmp_path, monkeypatch):
    weights = tmp_path / "weights"
    source = weights / "models" / tide.FAMILY / tide.VISION_SOURCE.filename
    source.parent.mkdir(parents=True)
    source.write_bytes(b"official fixture vision source")
    projector_bytes, exe_bytes = b"converted fixture vision", b"fixture sidecar"
    sha = lambda data: hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(tide, "VISION_SOURCE", dataclasses.replace(tide.VISION_SOURCE, size=source.stat().st_size, digest=sha(source.read_bytes())))
    monkeypatch.setattr(tide, "VISION_MMPROJ_SIZE", len(projector_bytes))
    monkeypatch.setattr(tide, "VISION_MMPROJ_SHA", sha(projector_bytes))
    monkeypatch.setattr(tide, "VISION_EXE_SIZE", len(exe_bytes))
    monkeypatch.setattr(tide, "VISION_EXE_SHA", sha(exe_bytes))
    monkeypatch.setattr(tide, "DLLS", {})
    archive = tmp_path / "engine.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        member = tarfile.TarInfo("bin/strata-vision.exe")
        member.size = len(exe_bytes)
        tar.addfile(member, io.BytesIO(exe_bytes))
    dlls = tmp_path / "engine"
    dlls.mkdir()
    tide._take_dlls(archive, dlls, True)
    assert tide.verified_vision_exe(dlls / "strata-vision.exe")
    root = tmp_path / "root"
    root.mkdir()
    m = runtime.DesktopModels(root)
    m.weights = weights
    assert tide.configured_vision(root, {}) is None
    assert tide.vision_dependency_plan(root, weights, None, {})[0]["state"] == "present"
    calls = []
    def create_job(args, cwd, env):
        calls.append(args)
        assert Path(args[args.index("--strata") + 1]) == source
        Path(args[args.index("--out") + 1]).write_bytes(projector_bytes)
        return SimpleNamespace(process=SimpleNamespace(poll=lambda: 0), close=lambda: None)
    monkeypatch.setattr(tide_service, "ModelJob", create_job)
    def no_fetch(*a, **k):
        raise AssertionError("existing verified visual weights must not be downloaded")
    monkeypatch.setattr(tide.hf_download, "acquire", no_fetch)
    assets = await m._prepare_tide_vision(tmp_path, dlls, None, lambda *_: None, Verification(), {}, lambda *_: None)
    assert assets.mmproj.read_bytes() == projector_bytes
    assert len(calls) == 1
    assert tide.vision_dependency_plan(root, weights, None, {})[0]["name"] == tide.VISION_PROJECTOR
    again = await m._prepare_tide_vision(tmp_path, dlls, None, lambda *_: None, Verification(), {}, lambda *_: None)
    assert again == assets and len(calls) == 1
    assets.mmproj.write_bytes(b"x" * len(projector_bytes))
    with pytest.raises(ValueError):
        await m._prepare_tide_vision(tmp_path, dlls, None, lambda *_: None, Verification(), {}, lambda *_: None)


@pytest.mark.asyncio
@pytest.mark.parametrize("reported", [True, False])
async def test_gguf_explicit_mmproj_only_claims_runtime_confirmed_vision(tmp_path, monkeypatch, reported):
    model = _gguf(tmp_path / "model.gguf", 32768)
    mmproj = _gguf(tmp_path / "mmproj.gguf", arch="clip")
    manager = runtime.DesktopModels(tmp_path / "root")
    manager.enabled = True
    monkeypatch.setattr(runtime, "device_snapshot", lambda: dict(ramFreeMiB=32768, commitFreeMiB=32768))
    monkeypatch.setattr(runtime, "ModelJob", _Job)
    monkeypatch.setattr(runtime, "_space", lambda _: 30 << 30)
    async def engine(*_, **__): return tmp_path
    monkeypatch.setattr(manager, "_engine", engine)
    original = httpx.AsyncClient
    def handler(req):
        argv = manager.job.args
        assert argv[argv.index("--mmproj")+1] == str(mmproj)
        if req.url.path == "/props":
            return httpx.Response(200, json={"total_slots":1, "default_generation_settings":{"n_ctx":32768}, "modalities":{"vision":reported}})
        return httpx.Response(200, json={"data":[{"id":argv[argv.index("--alias")+1]}]})
    monkeypatch.setattr(runtime.httpx, "AsyncClient", lambda **_: original(transport=httpx.MockTransport(handler)))
    plan = (await manager.action({"action":"import","path":str(model),"backend":"cpu"}))["plan"]
    assert not plan["mmproj"]
    plan = (await manager.action({"action":"gguf_projector","ticket":plan["ticket"],"path":str(mmproj)}))["plan"]
    await manager.action({"action":"deploy","ticket":plan["ticket"]})
    await manager.worker
    if reported:
        active = manager.active
        assert active["capability"] == "multimodal"
        assert manager.endpoint.capability == "multimodal"
        reference = active["ref"]
        await manager.action({"action":"stop"})
        plan = (await manager.action({"action":"prepare","ref":reference}))["plan"]
        assert plan["mmproj"] == str(mmproj)
        plan = (await manager.action({"action":"gguf_projector","ticket":plan["ticket"]}))["plan"]
        assert not plan["mmproj"]
    else:
        assert manager.active is None and manager.error
    await manager.close()


@pytest.mark.asyncio
async def test_external_discovery_uses_declared_image_not_name(tmp_path, monkeypatch):
    original = httpx.AsyncClient
    models = [{"id":"vision-in-name-only"}, {"id":"custom", "architecture":{"input_modalities":["image","text"]}},
              {"id":"actually-text","architecture":{"input_modalities":["text"]}}]
    monkeypatch.setattr(runtime.httpx, "AsyncClient", lambda **_: original(transport=httpx.MockTransport(lambda _:httpx.Response(200,json={"data":models}))))
    manager = runtime.DesktopModels(tmp_path)
    result = await manager.action({"action":"discover", "port":12345})
    assert result["capabilities"] == {"custom":"multimodal","actually-text":"text"}
    connected = await manager.action({"action":"library_connect","port":12345,"models":["custom","vision-in-name-only"]})
    assert connected["capabilities"] == {"custom":"multimodal"}


def test_custom_live_identity_and_capability_use_live_port_not_old_registration():
    ep = LiveEndpoint("strata","imported-custom","http://127.0.0.1:57483/v1","sunday-tide-compact-custom","fixture",
                      lambda:True, capability="multimodal")
    manager = SimpleNamespace(active={"capability":"multimodal"}, endpoint=ep)
    extra = {"local_runtime":"strata","local_ref":ep.ref}
    publish(ep)
    try:
        assert Realtime(manager).endpoint() is ep
        assert managed_model_capability("http://127.0.0.1:57482/v1",extra,ep.model) == "multimodal"
        assert managed_model_capability("http://127.0.0.1:57482/v1",{**extra,"local_ref":"wrong"},ep.model) is None
        assert managed_model_capability("http://127.0.0.1:57482/v1",extra,"wrong") is None
        manager.active["capability"] = "text"
        with pytest.raises(HTTPException):
            Realtime(manager).endpoint()
    finally:
        revoke(ep)


def test_realtime_composer_catalog_old_port_and_custom_id(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app
    from lamtools_core.config.model_store import resolve_model_capability
    config = tmp_path / ".lam" / "core" / "config"
    for name in ("providers", "models"):
        (config / name).mkdir(parents=True)
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / ".lam"))
    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(tmp_path / ".lam" / "core"))
    monkeypatch.setenv("SUNDAY_LOCAL_MODELS_TOKEN", "local-test-token")
    ep = LiveEndpoint("strata","custom-ref","http://127.0.0.1:57555/v1","sunday-tide-compact-custom","fixture",
                      lambda:True, capability="multimodal")
    provider = dict(id="test-local",name="Test Local",api_type="openai-compatible",base_url="http://127.0.0.1:57554/v1",
                    extra={"local_runtime":"strata","local_ref":ep.ref})
    (config/"providers"/"test-local.jsonc").write_text(json.dumps(provider),encoding="utf8")
    for record, model_id, enabled in [("stale-text",ep.model,True),("wrong-model","other",True),("disabled",ep.model,False)]:
        model = dict(id=record, model_id=model_id, display_name=record, provider_id=provider["id"], capability="text", enabled=enabled)
        (config/"models"/(record+".jsonc")).write_text(json.dumps(model),encoding="utf8")
    manager = runtime.DesktopModels(tmp_path/"manager")
    manager.active = {"capability":"multimodal"}
    manager.endpoint = ep
    monkeypatch.setattr(runtime.DesktopModels, "for_desktop", classmethod(lambda cls, root:manager))
    publish(ep)
    try:
        app = create_core_agent_http_app(core_db=tmp_path/"test.db",data_dir=tmp_path/"data",work_root=tmp_path/"project")
        with TestClient(app, client=("127.0.0.1",50003)) as client:
            assert resolve_model_capability("stale-text") == "multimodal"
            response=client.post("/api/core/realtime",headers={"Origin":"http://tauri.localhost"},
                                 json={"action":"model_options","id":"ffffffffffffffffffffffffffffffff",
                                       "modelRecords":["stale-text","wrong-model","disabled"]})
            assert response.status_code==200
            assert response.json()=={"models":[{"id":"stale-text","label":"stale-text","external":False}]}
    finally:
        revoke(ep)
