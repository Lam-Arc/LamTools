from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import binding, job, runtime
from lamtools_core.local_models.router import create_router


class ReaderGate:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.released = False

    def join(self, timeout):
        self.entered.set()
        # Bounded so a synchronous regression fails rather than hanging pytest.
        self.released = self.release.wait(timeout)


@pytest.fixture
def running(tmp_path, monkeypatch):
    models = runtime.DesktopModels(tmp_path)
    models.enabled = True
    gate = ReaderGate()
    worker = models.job = job.ModelJob.__new__(job.ModelJob)
    worker.readers = [gate]
    calls = []
    worker.process = SimpleNamespace(
        pid=28741, job_handle=1, poll=lambda: None,
        terminate_tree=lambda: calls.append("terminate"),
        release_job=lambda: calls.append("release"),
        close=lambda: calls.append("close"),
    )
    models.active = {"engine": "strata", "ref": "fixture", "model": "fixture", "port": 32948}
    endpoint = binding.LiveEndpoint("strata", "fixture", "http://127.0.0.1:32948/v1",
                                    "fixture", "synthetic", lambda: True)
    models.endpoint = endpoint
    monkeypatch.setattr(binding, "_live", endpoint)

    async def skip_device():
        pass

    monkeypatch.setattr(models, "_refresh_device", skip_device)
    return models, worker, endpoint, gate, calls


async def wait_for_gate(gate):
    async with asyncio.timeout(3):
        while not gate.entered.is_set():
            await asyncio.sleep(.005)


def desktop(models):
    app = FastAPI()
    app.include_router(create_router(models, "fixture"))

    @app.get("/ping")
    async def ping():
        return {"ok": True}

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture")


async def stop(client):
    return await client.post("/local-models", json={"action": "stop"},
                             headers={"X-Sunday-Models": "fixture"})


@pytest.mark.parametrize("source", ["user", "supervisor", "startup_failure"])
@pytest.mark.asyncio
async def test_native_job_reader_join_does_not_block_unrelated_requests(running, source):
    models, worker, endpoint, gate, calls = running
    async with desktop(models) as client:
        if source == "user":
            task = asyncio.create_task(stop(client))
        elif source == "supervisor":
            worker.process.poll = lambda: 17
            task = models.memory_watch = asyncio.create_task(models._watch_memory(worker, check_memory=False))
        else:
            async def work():
                raise ValueError("synthetic startup failure")
            models._schedule(work, "load")
            task = models.worker
        try:
            await wait_for_gate(gate)
            reply = await client.get("/ping")
            assert reply.json() == {"ok": True}
            assert not task.done(), "unrelated request waited for native shutdown"
            assert not binding.is_published(endpoint)
            gate.release.set()
            result = await task
            if source == "user":
                assert result.status_code == 200 and result.json()["active"] is None
            assert gate.released
            assert models.job is None and models.active is None
            assert calls == ["terminate", "release", "close"]
        finally:
            gate.release.set()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_cancelled_stop_retains_exclusive_ownership_until_native_cleanup_finishes(running):
    models, worker, endpoint, gate, calls = running
    async with desktop(models) as client:
        task = asyncio.create_task(stop(client))
        next_stop = None
        try:
            await wait_for_gate(gate)
            assert not task.done()
            task.cancel()
            await asyncio.sleep(.03)
            assert not task.done() and models.lock.locked()
            assert not binding.is_published(endpoint)
            next_stop = asyncio.create_task(stop(client))
            await asyncio.sleep(.03)
            assert not next_stop.done()
            gate.release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            result = await next_stop
            assert result.status_code == 200 and result.json()["active"] is None
            assert models.job is None and gate.released
            assert calls == ["terminate", "release", "close"]
        finally:
            gate.release.set()
            await asyncio.gather(task, *([next_stop] if next_stop else []), return_exceptions=True)


@pytest.mark.asyncio
async def test_stop_during_startup_failure_waits_for_same_native_cleanup(running):
    models, worker, endpoint, gate, calls = running

    async def work():
        raise ValueError("synthetic startup failure")

    models._schedule(work, "load")
    task = None
    async with desktop(models) as client:
        try:
            await wait_for_gate(gate)
            assert not models.worker.done()
            task = asyncio.create_task(stop(client))
            await asyncio.sleep(.03)
            assert not task.done() and models.lock.locked()
            assert models.job is worker and not binding.is_published(endpoint)
            gate.release.set()
            result = await task
            assert result.status_code == 200 and result.json()["active"] is None
            assert models.worker.done() and models.job is None and gate.released
            assert calls == ["terminate", "release", "close"]
        finally:
            gate.release.set()
            await asyncio.gather(models.worker, *([task] if task else []), return_exceptions=True)
