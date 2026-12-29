from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import job, runtime, tide_service
from lamtools_core.local_models.file_verification import Verification
from test_local_model_stop_responsiveness import ReaderGate, desktop, stop, wait_for_gate


@pytest.fixture(params=["vision", "prepare"])
def preparation(request, tmp_path, monkeypatch):
    t = tide_service.t
    models = runtime.DesktopModels(tmp_path / "root")
    models.enabled = True
    models.weights = tmp_path / "weights"
    models.weights.mkdir()
    gate = ReaderGate()
    worker = job.ModelJob.__new__(job.ModelJob)
    calls = []
    worker.readers = [gate]
    worker.process = SimpleNamespace(
        pid=28742, job_handle=1, poll=lambda: 0,
        terminate_tree=lambda: calls.append("terminate"),
        release_job=lambda: calls.append("release"),
        close=lambda: calls.append("close"),
    )
    spawned = []
    artifact = b"fixture visual conversion"
    monkeypatch.setattr(t, "verified_vision_exe", lambda _: True)
    monkeypatch.setattr(t, "VISION_MMPROJ_SIZE", len(artifact))
    monkeypatch.setattr(t, "VISION_MMPROJ_SHA", hashlib.sha256(artifact).hexdigest())

    async def acquire_vision(*args, **kwargs):
        return models.weights / "source.strata"

    async def acquire_models(*args, **kwargs):
        return models.weights / "main.strata", models.weights / "ple.strata", []

    async def cuda(*args, **kwargs):
        return tmp_path, None

    async def engine(*args, **kwargs):
        return tmp_path

    async def noop(*args, **kwargs):
        pass

    monkeypatch.setattr(t, "acquire_vision_source", acquire_vision)
    monkeypatch.setattr(t, "acquire_models", acquire_models)
    monkeypatch.setattr(t, "get_cuda", cuda)
    monkeypatch.setattr(t, "bundle_check", lambda: tmp_path / "fixture.exe")
    monkeypatch.setattr(t, "worker_script", lambda: tmp_path / "worker.py")
    monkeypatch.setattr(t, "prepared_folder", lambda *args: models.weights)
    monkeypatch.setattr(t, "gpu_snapshot", lambda: {})
    monkeypatch.setattr(t, "reason", lambda *args, **kwargs: None)
    monkeypatch.setattr(t, "launch_profile", lambda *args, **kwargs: {})
    monkeypatch.setattr(runtime, "managed_port", lambda _: 32949)
    monkeypatch.setattr(models, "_engine", engine)
    monkeypatch.setattr(models, "_refresh_device", noop)
    monkeypatch.setattr(tide_service, "_wait_tide_ready", noop)

    def spawn(args, *unused):
        spawned.append(args)
        if "--out" in args:
            Path(args[-1]).write_bytes(artifact)
        elif "prepare" in args:
            files = {k: str(models.weights / k) for k in ("gguf", "pack", "profile")}
            for path in files.values():
                Path(path).touch()
            Path(args[-1]).write_text(json.dumps(files), encoding="utf-8")
        elif "serve" in args:
            assert gate.released and models.job is None
            return SimpleNamespace(process=SimpleNamespace(poll=lambda: None), close=lambda: None,
                                   owns=lambda _: True)
        else:
            raise AssertionError(args)
        return worker

    monkeypatch.setattr(tide_service, "ModelJob", spawn)

    async def work():
        if request.param == "vision":
            await models._prepare_tide_vision(tmp_path, tmp_path, None, lambda *_: None,
                                              Verification(), {}, lambda *_: None)
        else:
            await models._tide_deploy(None, vision_enabled=False)

    return models, gate, worker, calls, spawned, work, request.param


@pytest.mark.asyncio
async def test_preparation_cleanup_keeps_unrelated_requests_responsive(preparation):
    models, gate, worker, calls, spawned, work, mode = preparation
    models._schedule(work, "load")
    async with desktop(models) as client:
        try:
            await wait_for_gate(gate)
            assert (await client.get("/ping")).json() == {"ok": True}
            assert not models.worker.done() and models.job is worker
            assert len(spawned) == 1
            gate.release.set()
            await models.worker
            assert gate.released and not models.error
            assert calls == ["terminate", "release", "close"]
            if mode == "vision":
                assert models.job is None
                assert tide_service.t.vision_projector(models.weights).is_file()
            else:
                assert len(spawned) == 2 and models.active["tide"]
        finally:
            gate.release.set()
            await asyncio.gather(models.worker, return_exceptions=True)
            await stop(client)


@pytest.mark.asyncio
async def test_stop_during_preparation_cleanup_retains_ownership_and_does_not_launch(preparation):
    models, gate, worker, calls, spawned, work, mode = preparation
    models._schedule(work, "load")
    stop_task = None
    async with desktop(models) as client:
        try:
            await wait_for_gate(gate)
            assert not models.worker.done() and models.job is worker
            stop_task = asyncio.create_task(stop(client))
            await asyncio.sleep(.03)
            assert not stop_task.done() and models.lock.locked()
            assert models.job is worker and len(spawned) == 1
            gate.release.set()
            result = await stop_task
            assert result.status_code == 200 and result.json()["active"] is None
            assert models.worker.done() and models.job is None and gate.released
            assert len(spawned) == 1
            assert calls == ["terminate", "release", "close"]
        finally:
            gate.release.set()
            await asyncio.gather(models.worker, *([stop_task] if stop_task else []), return_exceptions=True)
            await stop(client)
