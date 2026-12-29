"""(按实际余量规划；网络与安装独立，不把缓存命中当作验证成功。)"""
from __future__ import annotations

import asyncio
from dataclasses import replace
import hashlib
from pathlib import Path
import re

import httpx
import pytest

from lamtools_core.local_models import runtime, hub, hf_download
from lamtools_core.local_models.assets import ARCHIVES


PC = dict(gpu="RTX 4070 SUPER", vramMiB=12282, vramFreeMiB=9000, ramMiB=32300, ramFreeMiB=15000,
          commitFreeMiB=15300, vulkan=True, threads=16)
BLOB = b"GGUF\x03\x00\x00\x00" + bytes(range(256))


def catalog(root, device=None, space=lambda path: 60 << 30, **kwargs):
    picks = hub.catalog(device if device is not None else PC, root / "weights", root / "packages", space, **kwargs)
    return {item["id"]: item for item in picks}


def small_model():
    return replace(hub.MODELS["smol135"], size=len(BLOB), digest=hashlib.sha256(BLOB).hexdigest())


def fake_client(monkeypatch, handler):
    def client(*_args, **_kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False, follow_redirects=False)

    monkeypatch.setattr(hf_download, "_client", client)
    monkeypatch.setattr(hf_download, "asset_client", client)


def test_curated_pins_not_arbitrary_repos_or_commands():
    assert len(hub.MODELS) >= 10
    for key, model in hub.MODELS.items():
        assert re.fullmatch("[a-z0-9-]+", key)
        assert re.fullmatch("[a-f0-9]{40}", model.revision) and re.fullmatch("[a-f0-9]{64}", model.digest)
        assert model.repo.count("/") == 1 and model.filename.endswith(".gguf")
        assert Path(model.filename).name == model.filename and model.size > 90_000_000
    assert hub.MODELS["smol135"].digest == "bcc3af2849ad6095af57e9b5cd43775256efdc66e306acb529172f92d0c04b03"


def test_ranking_uses_free_not_total_memory_and_actual_quantization(tmp_path):
    items = catalog(tmp_path)
    top = next(iter(items.values()))
    assert top["context"] >= 32768 and top["available"]
    standard = items["q3-8"]
    assert standard["bytes"] == 5_027_783_488 and standard["context"] == 32768
    assert standard["backend"] == "cpu" and standard["gpuLayers"] == "0"
    assert standard["downloadBytes"] == standard["bytes"] + ARCHIVES["cpu"][2]
    assert standard["threads"] == 6 and standard["ramNeedMiB"] < PC["ramFreeMiB"]
    assert standard["temperature"] == .7 and items["coder7"]["temperature"] == .2
    assert items["q3-32"]["available"] and items["q3-32"]["memoryWarning"] == "memory"
    assert catalog(tmp_path, {**PC, "vramFreeMiB": 6800})["q3-8"]["context"] == 32768
    for device in ({**PC, "vramFreeMiB": 1024}, {**PC, "vulkan": False}, {**PC, "gpu": ""}):
        assert all(x["backend"] == "cpu" for x in catalog(tmp_path, device).values())
    assert all(item["available"] and item["memoryWarning"] == "unknown"
               for item in catalog(tmp_path, {}).values())
    assert all(item["available"] and item["memoryWarning"] == "memory"
               for item in catalog(tmp_path, {**PC, "commitFreeMiB": 1200}).values())
    assert catalog(tmp_path, {**PC, "vramFreeMiB": 0, "ramFreeMiB": 4200})["smol135"]["available"]
    assert catalog(tmp_path, cpu_only=True)["q3-8"]["backend"] == "cpu"


def test_disk_cache_and_media_accounting(tmp_path):
    items = catalog(tmp_path, space=lambda path: 4 << 30)
    assert items["q3-8"]["reason"] == "disk" and items["smol135"]["available"]
    assert not any(i["available"] for i in catalog(tmp_path, space=lambda path: 0).values())
    assert catalog(tmp_path, space=lambda p: 0 if p.name == "packages" else 60 << 30)["q3-8"]["reason"] == "engine_disk"
    model = hub.MODELS["smol135"]
    file = hub.destination(tmp_path / "weights", model)
    file.parent.mkdir(parents=True)
    file.write_bytes(b"do not replace")
    assert catalog(tmp_path)["smol135"]["reason"] == "conflict"
    assert file.read_bytes() == b"do not replace"
    with file.open("wb") as output:
        output.truncate(model.size)
    cached = catalog(tmp_path)["smol135"]
    assert cached["cached"] and cached["downloadBytes"] == ARCHIVES["cpu"][2]
    assert cached["ticket"] != items["smol135"]["ticket"]
    assert catalog(tmp_path / "other")["smol135"]["ticket"] != items["smol135"]["ticket"]


@pytest.mark.asyncio
async def test_hub_probe_only_reads_public_metadata_and_checks_identity(monkeypatch):
    def respond(req):
        assert req.url.host == "huggingface.co"
        pin = hub.MODELS["q3-8"]
        assert req.url.path == f"/api/models/{pin.repo}/revision/{pin.revision}"
        assert req.url.params.get("blobs") == "true"
        assert "authorization" not in req.headers and "cookie" not in req.headers
        return httpx.Response(200, json={"id": pin.repo, "sha": pin.revision, "private": False, "gated": False,
                                         "siblings": [{"rfilename": pin.filename, "size": pin.size,
                                                       "lfs": {"sha256": pin.digest}}]})
    fake_client(monkeypatch, respond)
    assert await hf_download.probe(False, hub.MODELS["q3-8"]) == "online"
    assert await hf_download.probe(False, replace(hub.MODELS["q3-8"], digest="0" * 64)) == "mismatch"
    for code, state in [(401, "denied"), (403, "denied"), (429, "limited"), (200, "offline")]:
        fake_client(monkeypatch, lambda req: httpx.Response(code, text="<html>login</html>"))
        assert await hf_download.probe(True, hub.MODELS["q3-8"]) == state


@pytest.mark.asyncio
@pytest.mark.parametrize("change,expected", [
    ({"repo": "other/pinned"}, "denied"),
    ({"revision": "1" * 40}, "mismatch"),
    ({"filename": "other.gguf"}, "mismatch"),
    ({"size": len(BLOB) + 1}, "mismatch"),
])
async def test_hub_status_rechecks_distinct_pinned_file(tmp_path, monkeypatch, change, expected):
    original = small_model()
    calls = []

    def respond(req):
        calls.append(req.url)
        if req.url.path.startswith("/api/models/other/"):
            return httpx.Response(403)
        return httpx.Response(200, json={
            "id": original.repo, "sha": original.revision,
            "siblings": [{"rfilename": original.filename, "size": original.size,
                          "lfs": {"sha256": original.digest}}],
        })

    fake_client(monkeypatch, respond)
    monkeypatch.setattr(runtime, "device_snapshot", lambda: PC)
    monkeypatch.setitem(hub.MODELS, "smol135", original)
    manager = runtime.DesktopModels(tmp_path)
    manager.enabled = True
    args = {"action": "hub_status", "model": "smol135", "mirror": False}
    assert (await manager.action(args))["hubStatus"] == "online"
    assert (await manager.action(args))["hubStatus"] == "online"
    assert len(calls) == 1
    monkeypatch.setitem(hub.MODELS, "smol135", replace(original, **change))
    assert (await manager.action(args))["hubStatus"] == expected
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_pinned_redirect_integrity_and_cached_offline_recheck(tmp_path, monkeypatch):
    model = small_model()
    calls = []
    def respond(req):
        calls.append(req.url)
        assert "authorization" not in req.headers and "cookie" not in req.headers
        if len(calls) == 1:
            return httpx.Response(302, headers={"Location": "https://cas-bridge.xethub.hf.co/foo?signature=hidden"})
        return httpx.Response(200, content=BLOB)
    fake_client(monkeypatch, respond)
    events = []
    dest = await hf_download.acquire(tmp_path, model, True, lambda a,b: events.append((a,b)))
    assert str(calls[0]) == f"https://hf-mirror.com/{model.repo}/resolve/{model.revision}/{model.filename}"
    assert dest.read_bytes() == BLOB and len(calls) == 2 and events
    assert await hf_download.acquire(tmp_path, model, False, lambda *_: None) == dest
    assert len(calls) == 2
    damaged = BLOB[:-1] + b"x"
    dest.write_bytes(damaged)
    with pytest.raises(ValueError, match="校验"):
        await hf_download.acquire(tmp_path, model, True, lambda *_: None)
    assert dest.read_bytes() == damaged and len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    httpx.Response(302, headers={"Location": uri}) for uri in (
        "https://hf-mirror.com/model", "https://huggingface.co.attacker.test/x",
        "https://huggingface.co:9000/x", "http://huggingface.co/x", "https://token@huggingface.co/x",
    )
] + [httpx.Response(200, content=data) for data in (BLOB[1:], BLOB + b"a", BLOB[:-1] + b"x")] + [
    httpx.Response(401), httpx.Response(403), httpx.Response(429), httpx.Response(500),
])
async def test_bad_responses_never_install_or_follow_untrusted_redirects(tmp_path, monkeypatch, response):
    calls = []
    def respond(req):
        calls.append(req.url)
        return response
    fake_client(monkeypatch, respond)
    with pytest.raises(ValueError) as exc:
        await hf_download.acquire(tmp_path, small_model(), False, lambda *_: None)
    assert len(calls) == 1 and "https://" not in str(exc.value)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


@pytest.mark.asyncio
async def test_cancel_mid_download_discards_only_own_temporary_file(tmp_path, monkeypatch):
    entered = asyncio.Event()
    async def respond(req):
        entered.set()
        await asyncio.Future()
    fake_client(monkeypatch, respond)
    other = tmp_path / "prior.part"
    other.write_bytes(b"prior")
    task = asyncio.create_task(hf_download.acquire(tmp_path, small_model(), False, lambda *_: None))
    await asyncio.wait_for(entered.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [other]


@pytest.mark.asyncio
async def test_hub_revalidates_before_network_and_threads_through_real_deploy(tmp_path, monkeypatch):
    manager = runtime.DesktopModels(tmp_path)
    manager.enabled = True
    machine = dict(PC)
    monkeypatch.setattr(runtime, "device_snapshot", lambda: machine.copy())
    monkeypatch.setitem(hub.MODELS, "smol135", small_model())
    status = await manager.action({"action": "status"})
    assert "hub" in status and not manager.weights.exists()
    item = next(x for x in status["hub"] if x["id"] == "smol135")
    args = {"action": "hub_deploy", "model": item["id"], "ticket": item["ticket"], "mirror": False}
    for invalid in ({"model": "../bad"}, {"ticket": "stale"}, {"url": "https://other"}, {"mirror": 1}):
        with pytest.raises(ValueError):
            await manager.action({**args, **invalid})
    machine["commitFreeMiB"] = 800
    with pytest.raises(ValueError):
        await manager.action(args)
    assert not manager.worker and not manager.weights.exists()
    machine.update(PC)
    fake_client(monkeypatch, lambda req: httpx.Response(200, content=BLOB))
    seen = []
    async def deploy(spec, plan):
        seen.append((spec, plan))
    monkeypatch.setattr(manager, "_deploy", deploy)
    result = await manager.action(args)
    assert result["busy"] and result["loading"]["hf"] == "smol135"
    await manager.worker
    assert not manager.error, manager.error
    spec, plan = seen[0]
    assert spec["ref"] == "hf-smol135" and Path(spec["path"]).read_bytes() == BLOB
    assert spec["backend"] == "cpu" and spec["threads"] == item["threads"]
    assert plan["context"] == item["context"] and plan["temperature"] == item["temperature"]
    await manager.close()


@pytest.mark.asyncio
async def test_resume_requires_exact_offset_and_original_checksum(tmp_path, monkeypatch):
    class Interrupted(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield BLOB[:40]
            raise httpx.ReadError("disconnected")

    attempts = []
    def respond(req):
        attempts.append(req.headers.get("Range"))
        if len(attempts) == 1:
            return httpx.Response(200, stream=Interrupted())
        return httpx.Response(206, content=BLOB[40:], headers={"Content-Range": f"bytes 40-{len(BLOB)-1}/{len(BLOB)}"})
    monkeypatch.setattr(hf_download, "_CHUNK", 40)
    fake_client(monkeypatch, respond)
    file = await hf_download.acquire(tmp_path, small_model(), False, lambda *_: None)
    assert file.read_bytes() == BLOB
    assert attempts == [None, "bytes=40-"]


@pytest.mark.asyncio
async def test_missing_drive_and_blocked_directory_do_not_leak_or_download(tmp_path, monkeypatch):
    manager = runtime.DesktopModels(tmp_path)
    manager.enabled = True
    monkeypatch.setattr(runtime, "device_snapshot", lambda: PC)
    monkeypatch.setattr(runtime, "disk_media", lambda _: "ssd")
    start = await manager.action({"action": "status"})
    assert start["disk"]["media"] == "ssd"
    forced = await manager.action({"action": "hub_refresh", "backend": "cpu"})
    assert forced["cpuOnly"] and all(item["backend"] == "cpu" for item in forced["hub"])
    with pytest.raises(ValueError):
        await manager.action({"action": "hub_refresh", "backend": "custom.exe"})
    with pytest.raises(ValueError):
        await manager.action({"action": "hub_status", "model": "q3-8", "mirror": False, "token": "bogus"})
    manager.storage_error = True
    assert (await manager.action({"action": "status"}))["hub"] == []
    with pytest.raises(ValueError):
        await manager.action({"action": "hub_deploy", "model": "smol135", "ticket": "stale"})
    assert not manager.worker
    await manager.close()


@pytest.mark.asyncio
async def test_cached_only_never_silently_redownloads_damaged_runtime(tmp_path):
    from lamtools_core.local_models.assets import get_archive
    archive = tmp_path / ARCHIVES["cpu"][0].split("/")[-1]
    archive.write_bytes(b"keep this file")
    with pytest.raises(ValueError, match="校验"):
        await get_archive(tmp_path, "cpu", lambda _: None, cached_only=True)
    assert archive.read_bytes() == b"keep this file"


def test_missing_readings_and_saved_context_are_not_silently_overstated(tmp_path):
    unknown = {**PC, "vramFreeMiB": None}
    assert all(item["backend"] == "cpu" for item in catalog(tmp_path, unknown).values())
    device = {**PC, "vramFreeMiB": 6800}
    selected = catalog(tmp_path, device, selection=("q3-8", 131072))["q3-8"]
    assert selected["context"] == 131072 and selected["backend"] == "cpu"
    assert selected["available"] and selected["memoryWarning"] == "memory"
    assert catalog(tmp_path, device, selection=("q3-8", 2048))["q3-8"]["backend"] == "vulkan"
    assert catalog(tmp_path, {}, selection=("smol135", 4096))["smol135"]["memoryWarning"] == "unknown"



@pytest.mark.asyncio
async def test_rate_limit_respected_across_models_without_blocking_cached_weights(tmp_path, monkeypatch):
    requests = []
    def limited(req):
        requests.append(req.url.host)
        return httpx.Response(429, headers={"Retry-After": "180"})
    fake_client(monkeypatch, limited)
    monkeypatch.setattr(runtime, "device_snapshot", lambda: PC)
    manager = runtime.DesktopModels(tmp_path)
    manager.enabled = True
    for key in ("q3-8", "q3-4", "smol135"):
        result = await manager.action({"action": "hub_status", "model": key, "mirror": True})
        assert result["hubStatus"] == "limited"
    assert requests == ["hf-mirror.com"]
    item = next(x for x in manager._hub_catalog() if x["id"] == "smol135")
    with pytest.raises(ValueError, match="限流"):
        await manager.action({"action": "hub_deploy", "model": "smol135", "mirror": True, "ticket": item["ticket"]})
    assert not manager.worker
    assert manager.sources.wait(True) >= 170 and manager.sources.wait(False) == 0
    model = small_model()
    monkeypatch.setitem(hub.MODELS, "smol135", model)
    file = hub.destination(manager.weights, model)
    file.parent.mkdir(parents=True)
    file.write_bytes(BLOB)
    launched = []
    async def deploy(spec, plan):
        launched.append(spec["ref"])
    monkeypatch.setattr(manager, "_deploy", deploy)
    item = next(x for x in manager._hub_catalog() if x["id"] == "smol135")
    result = await manager.action({"action": "hub_deploy", "model": "smol135", "mirror": True, "ticket": item["ticket"]})
    assert result["busy"]
    await manager.worker
    assert not manager.error and launched == ["hf-smol135"] and len(requests) == 1
    await manager.close()
