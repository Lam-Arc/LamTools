"""Tide verification using an actual disk and the production desktop action path, no GPU or network."""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import os
from pathlib import Path
import struct
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import runtime, tide_compact as tide, tide_service, hf_download
from lamtools_core.local_models.file_verification import stamp_path, Verification
from lamtools_core.local_models.router import create_router
from lamtools_core.local_models.job import OwnerStatus


def strata(path, byte):
    data = bytearray(4096)
    struct.pack_into("<8sIHH", data, 0, b"STRATA\0\1", 1, 0, 6)
    for i in range(6):
        section = byte * 40_000
        struct.pack_into("<QQ32sIIQ", data, 32 + 64 * i, len(data), len(section), hashlib.sha256(section).digest(), i, 0, 0)
        data.extend(section)
    path.write_bytes(data)
    return bytes(data)


def companion_paths(monkeypatch, weights):
    result = []
    for name in ("MODEL", "PLE", "TOKENIZER"):
        files = getattr(tide, name)
        files = files if isinstance(files, tuple) else (files,)
        pins = []
        for model in files:
            data = model.filename.encode() * 9000
            pin = dataclasses.replace(model, size=len(data), digest=hashlib.sha256(data).hexdigest())
            path = tide.destination(weights / tide.REF, pin)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            pins.append(pin)
            result.append(path)
        monkeypatch.setattr(tide, name, tuple(pins) if name == "TOKENIZER" else pins[0])
    return result


def count_bytes(monkeypatch, files):
    watched = {Path(f) for f in files}
    reads = {f: 0 for f in watched}
    real_open = Path.open

    class Reader:
        def __init__(self, path, delegate):
            self.delegate = delegate
            self.path = path

        def __getattr__(self, key):
            return getattr(self.delegate, key)

        def __enter__(self):
            self.delegate.__enter__()
            return self

        def __exit__(self, *args):
            return self.delegate.__exit__(*args)

        def read(self, size=-1):
            result = self.delegate.read(size)
            reads[self.path] += len(result)
            return result

    def opening(path, mode="r", *args, **kwargs):
        delegate = real_open(path, mode, *args, **kwargs)
        return Reader(path, delegate) if path in watched and mode == "rb" else delegate

    monkeypatch.setattr(Path, "open", opening)
    return reads


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    source = tmp_path / "local.strata"
    source_bytes = strata(source, b"A")
    root = tmp_path / "config"
    weights = root / "models"
    official, ple, *tokenizers = companion_paths(monkeypatch, weights)
    test_files = [source, official, ple, *tokenizers]
    count = count_bytes(monkeypatch, test_files)
    runtime_root = tmp_path / "fixture-control"
    runtime_root.mkdir()
    exe = runtime_root / "tide-fixture.exe"
    exe.touch()
    gpu = tide.Gpu(8, 9, 12282, 10045, "621.47")
    artifacts = []
    serving = {"failure": False}

    async def forbid_remote(*args, **kwargs):
        pytest.fail("cold download should never be queried for local fixtures")

    def job_spawn(command, cwd, env):
        if "prepare" in command:
            request, output = map(Path, command[-2:])
            # All file choice derives from the production deployment entry.
            plan = json.loads(request.read_text(encoding="utf-8"))
            target = Path(plan["target"])
            target.mkdir(parents=True, exist_ok=True)
            files = {k: str(target / k) for k in ("gguf", "pack", "profile")}
            for path in files.values():
                Path(path).touch()
            output.write_text(json.dumps(files), encoding="utf-8")
            artifacts.append(plan)
            code = 0
        else:
            assert "serve" in command
            code = None
        return SimpleNamespace(process=SimpleNamespace(poll=lambda: code, pid=7301),
                               owns=lambda port: True, owner_status=lambda port: OwnerStatus("owned", "fixture"),
                               close=lambda: None)

    async def ready(job, port, key, model):
        if serving["failure"]:
            raise ValueError("fixture engine failed after verification")

    async def mount():
        models = runtime.DesktopModels(root)
        models.enabled, models.tide_gpu = True, gpu

        async def hardware(*, force=False):
            pass

        async def control(_):
            return runtime_root

        models._refresh_device = hardware
        models._engine = control
        return models

    async def cuda(*args, **kwargs):
        return runtime_root, None

    monkeypatch.setattr(runtime, "_free_port", lambda port=0: port or 31851)
    monkeypatch.setattr(runtime, "_space", lambda _: 10**12)
    monkeypatch.setattr(tide, "bundle_exe", lambda: exe)
    monkeypatch.setattr(tide, "bundle_check", lambda: exe)
    monkeypatch.setattr(tide, "worker_script", lambda: exe)
    monkeypatch.setattr(tide, "gpu_snapshot", lambda: gpu)
    monkeypatch.setattr(tide, "get_cuda", cuda)
    async def prepare_vision(*args, **kwargs):
        return tide.VisionAssets(runtime_root / "strata-vision.exe", runtime_root / "fixture-vision.gguf")
    async def live_vision(*args, **kwargs):
        pass
    monkeypatch.setattr(tide_service.TideDeployment, "_prepare_tide_vision", prepare_vision)
    monkeypatch.setattr(tide_service, "require_live_vision", live_vision)
    monkeypatch.setattr(tide, "vision_dependency_plan", lambda *_: [])
    monkeypatch.setattr(tide, "configured_vision", lambda *_: None)
    monkeypatch.setattr(tide_service, "ModelJob", job_spawn)
    monkeypatch.setattr(tide_service, "_wait_tide_ready", ready)
    monkeypatch.setattr(hf_download, "probe", forbid_remote)
    memory = lambda: {"ramFreeMiB": 30000, "commitFreeMiB": 30000}
    monkeypatch.setattr(runtime, "memory_snapshot", memory)
    monkeypatch.setattr(tide_service, "memory_snapshot", memory)
    return SimpleNamespace(source=source, source_bytes=source_bytes, weights=weights, official=official, ple=ple,
                           tokenizers=tokenizers, mount=mount, artifacts=artifacts, count=count, serving=serving)

async def invoke(models, operation, **args):
    app = FastAPI()
    app.include_router(create_router(models, "local-fixture"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.post("/local-models", headers={"X-Sunday-Models": "local-fixture"},
                                     json={"action": operation, **args})
        assert response.status_code == 200
        return response.json()


async def select(models, source):
    plan = (await invoke(models, "tide_import", path=str(source)))["plan"]
    await invoke(models, "deploy", ticket=plan["ticket"])
    await models.worker
    return models._status()


@pytest.mark.asyncio
async def test_cold_and_warm_restart_use_real_registered_actions_and_same_derived_folder(desktop):
    first = await desktop.mount()
    result = await select(first, desktop.source)
    ref = result["active"]["ref"]
    assert len(result["saved"]) == 1
    assert desktop.count[desktop.source] == len(desktop.source_bytes) + 2 * 4096
    assert desktop.count[desktop.ple] == tide.PLE.size
    assert desktop.count[desktop.official] == 0
    assert sum(desktop.count[p] for p in desktop.tokenizers) == sum(m.size for m in tide.TOKENIZER)
    await first.close()

    second = await desktop.mount()
    previous = desktop.count.copy()
    await invoke(second, "prepare", ref=ref)
    await second.worker
    assert second.active is not None and second.active["ref"] == ref
    assert len(second._status()["saved"]) == 1
    assert desktop.count[desktop.source] - previous[desktop.source] == 2 * 4096
    assert all(desktop.count[p] == previous[p] for p in [desktop.ple, *desktop.tokenizers])
    assert desktop.artifacts[0]["target"] == desktop.artifacts[1]["target"]
    print("desktop cold counted bytes", sum(previous.values()),
          "warm counted bytes", sum(desktop.count.values()) - sum(previous.values()))
    await second.close()


@pytest.mark.skipif(os.name != "nt", reason="native Windows change-time assertion")
@pytest.mark.asyncio
async def test_same_size_same_write_time_changes_identity_and_new_import_never_reuses_old_view(desktop):
    first = await desktop.mount()
    old = (await select(first, desktop.source))["active"]
    await first.close()
    original_stat = desktop.source.stat()
    earlier = stamp_path(desktop.source)
    assert earlier.kind == "nt-change"
    time.sleep(.025)
    changed = strata(desktop.source, b"B")
    os.utime(desktop.source, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    now = stamp_path(desktop.source)
    assert (earlier.file_id, earlier.size, earlier.write) == (now.file_id, now.size, now.write)
    assert earlier.change != now.change
    second = await desktop.mount()
    await invoke(second, "prepare", ref=old["ref"])
    await second.worker
    assert second.active is None and "重新选择" in second.error
    assert len(desktop.artifacts) == 1
    assert second._registry()[old["ref"]]["strata_digest"] == hashlib.sha256(desktop.source_bytes).hexdigest()
    previous = desktop.count[desktop.source]
    current = (await select(second, desktop.source))["active"]
    assert desktop.count[desktop.source] - previous == 3 * 4096  # freshly verified content identity reused
    assert current["model"] != old["model"]
    assert hashlib.sha256(changed).hexdigest() in desktop.artifacts[-1]["target"]
    assert desktop.artifacts[-1]["target"] != desktop.artifacts[0]["target"]
    await second.close()


@pytest.mark.asyncio
async def test_local_ple_modified_does_not_reuse_validated_main_as_a_companion_pass(desktop):
    first = await desktop.mount()
    old = (await select(first, desktop.source))["active"]
    await first.close()
    original_stat = desktop.ple.stat()
    time.sleep(.025)
    desktop.ple.write_bytes(b"!" * original_stat.st_size)
    os.utime(desktop.ple, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    previous = desktop.count.copy()
    second = await desktop.mount()
    await invoke(second, "prepare", ref=old["ref"])
    await second.worker
    assert second.active is None and "校验失败" in second.error
    assert desktop.count[desktop.ple] - previous[desktop.ple] == tide.PLE.size
    assert len(desktop.artifacts) == 1
    changed = stamp_path(desktop.ple)
    assert Verification(second._registry()[tide_service.TIDE_VERIFICATION_REF]["files"]).known(changed) is None
    await second.close()


@pytest.mark.asyncio
async def test_verified_files_survive_engine_start_error_but_no_deployment_is_registered(desktop):
    desktop.serving["failure"] = True
    first = await desktop.mount()
    result = await select(first, desktop.source)
    assert result["active"] is None and not result["saved"] and "fixture engine" in result["error"]
    await first.close()

    desktop.serving["failure"] = False
    second = await desktop.mount()
    previous = desktop.count.copy()
    result = await select(second, desktop.source)
    assert result["active"] is not None
    assert desktop.count[desktop.source] - previous[desktop.source] == 3 * 4096
    assert all(desktop.count[p] == previous[p] for p in [desktop.ple, *desktop.tokenizers])
    await second.close()


@pytest.mark.asyncio
async def test_fresh_download_uses_its_streaming_pin_without_a_second_full_read(tmp_path, monkeypatch):
    data = bytes(160_000)
    pin = dataclasses.replace(tide.PLE, size=len(data), digest=hashlib.sha256(data).hexdigest())
    file = tide.destination(tmp_path, pin)
    counted = count_bytes(monkeypatch, [file])

    def fake_asset(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=data)), **kwargs)

    monkeypatch.setattr(hf_download, "asset_client", fake_asset)
    memo = Verification()
    assert await hf_download.acquire(tmp_path, pin, False, lambda *_: None, verification=memo) == file
    assert counted[file] == 0 and memo.known(stamp_path(file)) == pin.digest
    wrong = dataclasses.replace(tide.PLE, filename="other.gguf", size=len(data))
    with pytest.raises(ValueError, match="校验失败"):
        await hf_download.acquire(tmp_path, wrong, False, lambda *_: None, verification=memo)
    assert not tide.destination(tmp_path, wrong).exists()



@pytest.mark.asyncio
async def test_move_or_replace_keeps_content_identity_only_when_bytes_match(desktop):
    first = await desktop.mount()
    old = (await select(first, desktop.source))["active"]
    await first.close()
    renamed = desktop.source.with_name("renamed.strata")
    desktop.source.rename(renamed)
    second = await desktop.mount()
    moved = (await select(second, renamed))["active"]
    assert moved["model"] == old["model"]
    assert desktop.artifacts[0]["target"] != desktop.artifacts[1]["target"]
    assert desktop.artifacts[1]["main"] == str(renamed)
    await second.close()

    candidate = renamed.with_name("incoming.strata")
    changed = strata(candidate, b"C")
    old_time = renamed.stat()
    os.utime(candidate, ns=(old_time.st_atime_ns, old_time.st_mtime_ns))
    before = stamp_path(renamed)
    candidate.replace(renamed)
    after = stamp_path(renamed)
    assert before.file_id != after.file_id and before.size == after.size and before.write == after.write
    third = await desktop.mount()
    replaced = (await select(third, renamed))["active"]
    assert replaced["model"] != moved["model"]
    assert hashlib.sha256(changed).hexdigest() in desktop.artifacts[-1]["target"]
    await third.close()


@pytest.mark.asyncio
async def test_changed_during_read_or_cancelled_never_trusts_partial_result(tmp_path):
    source = tmp_path / "racing.strata"
    strata(source, b"Z")
    verification = Verification()

    def interrupted(phase, percent):
        if phase == "hf_check" and percent == 0:
            time.sleep(.05)  # distinguish the fixture's initial write from the in-read mutation
            with source.open("r+b") as writer:
                writer.seek(4500)
                writer.write(b"changed")
                writer.flush()

    with pytest.raises(ValueError, match="被修改"):
        await tide.identify_import(source, interrupted, verification=verification)
    assert not verification.records and not verification.checked

    def cancel(*_):
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await tide.identify_import(source, cancel, verification=verification)
    assert not verification.records and not verification.checked


@pytest.mark.skipif(os.name != "nt", reason="native Windows fallback")
@pytest.mark.asyncio
async def test_no_native_change_time_still_works_without_persisting_a_false_hit(tmp_path, monkeypatch):
    from lamtools_core.local_models import file_verification

    source = tmp_path / "basic.strata"
    data = strata(source, b"X")
    read = count_bytes(monkeypatch, [source])

    def unavailable():
        raise OSError("fixture unavailable for this filesystem")

    monkeypatch.setattr(file_verification, "_win_file_info", unavailable)
    verification = Verification()
    one = await tide.identify_import(source, lambda *_: None, verification=verification)
    two = await tide.identify_import(source, lambda *_: None, verification=verification)
    assert one.digest == two.digest == hashlib.sha256(data).hexdigest()
    assert read[source] == 2 * len(data)
    assert not verification.records



@pytest.mark.asyncio
async def test_two_official_starts_keep_pins_and_skip_all_warm_asset_body_reads(desktop):
    cold = await desktop.mount()
    await invoke(cold, "tide_deploy")
    await cold.worker
    assert cold.active["ref"] == tide.REF and cold.active["model"] == tide.MODEL_ID
    assert desktop.count[desktop.official] == tide.MODEL.size and desktop.count[desktop.ple] == tide.PLE.size
    assert sum(desktop.count[p] for p in desktop.tokenizers) == sum(m.size for m in tide.TOKENIZER)
    await cold.close()

    warm = await desktop.mount()
    previous = desktop.count.copy()
    await invoke(warm, "tide_deploy")
    await warm.worker
    assert warm.active["ref"] == tide.REF and desktop.count == previous
    assert desktop.artifacts[-2]["target"] == desktop.artifacts[-1]["target"]
    print("official cold counted bytes", sum(previous.values()), "warm counted bytes", 0)
    await warm.close()


@pytest.mark.asyncio
async def test_tide_text_only_option_keeps_existing_offline_and_low_memory_path(desktop):
    first = await desktop.mount()
    plan = (await invoke(first, "tide_import", path=str(desktop.source)))["plan"]
    assert plan["visionEnabled"] is True
    plan = (await invoke(first, "tide_vision_config", ticket=plan["ticket"], visionEnabled=False))["plan"]
    assert plan["visionEnabled"] is False
    await invoke(first, "deploy", ticket=plan["ticket"])
    await first.worker
    assert first.active["capability"] == "text"
    ref = first.active["ref"]
    assert first._registry()[ref]["visionEnabled"] is False
    await first.close()
    second = await desktop.mount()
    await invoke(second, "start_saved", ref=ref)
    await second.worker
    assert second.active["capability"] == "text"
    assert second._registry()[ref]["visionEnabled"] is False
    await second.close()
