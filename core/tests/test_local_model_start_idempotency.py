"""Retrying a model start must not reload an already running engine."""
import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import library, runtime
from lamtools_core.local_models.router import create_router


@asynccontextmanager
async def native_route(models):
    app = FastAPI()
    app.include_router(create_router(models, "fixture"), prefix="/api/core")
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 38192))
    async with httpx.AsyncClient(transport=transport, base_url="http://fixture") as client:
        async def command(action, ref):
            response = await client.post("/api/core/local-models", json={"action": action, "ref": ref},
                                         headers={"X-Sunday-Models": "fixture"})
            assert response.status_code == 200
            return response.json()
        yield command


@pytest.fixture
def models(tmp_path):
    result = runtime.DesktopModels(tmp_path / "app")
    result.enabled = True
    records = {}
    for ref in ("first", "second"):
        path = tmp_path / f"{ref}.gguf"
        path.write_bytes(b"GGUF fixture")
        records[ref] = {"ref": ref, "engine": "llama", "name": ref, "path": str(path),
                        "backend": "cpu", "configured": True, "acquisition": "ready"}
    library.persist(result, records)
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["start_saved", "switch_saved"])
async def test_replayed_start_for_active_model_preserves_runtime(models, monkeypatch, action):
    active = {"ref": "first", "name": "first", "engine": "llama"}
    models.active = active
    calls = []
    async def preflight(saved):
        calls.append("preflight")
    async def stop():
        calls.append("stop")
        models.active = None
    async def import_model(*args, **kwargs):
        calls.append("import")
        raise ValueError("fixture import")
    monkeypatch.setattr(models, "_preflight_switch", preflight)
    monkeypatch.setattr(models, "_stop", stop)
    monkeypatch.setattr(models, "_import", import_model)
    async with native_route(models) as command:
        response = await command(action, "first")
    assert response.get("active") == active
    assert response.get("busy") is False
    assert calls == []
    assert models.active is active


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["start_saved", "switch_saved"])
async def test_duplicate_request_during_same_model_start_returns_current_progress(models, action):
    gate = asyncio.Event()
    models.worker = asyncio.create_task(gate.wait())
    models.loading = {"ref": "first", "name": "first", "engine": "llama"}
    worker = models.worker
    try:
        async with native_route(models) as command:
            response = await command(action, "first")
            other = await command(action, "second")
        assert response.get("busy") is True
        assert response["loading"]["ref"] == "first"
        assert "busy" not in other and other.get("error")
        assert models.worker is worker and not worker.done()
    finally:
        gate.set()
        await worker


@pytest.mark.asyncio
async def test_distinct_active_target_still_uses_explicit_switch(models, monkeypatch):
    models.active = {"ref": "first", "engine": "llama", "name": "first"}
    calls = []
    async def preflight(saved):
        calls.append(("preflight", saved["ref"]))
    async def stop():
        calls.append(("stop", "first"))
        models.active = None
    async def import_model(*args, **kwargs):
        calls.append(("import", kwargs["reference"]))
        models.plan = None
    monkeypatch.setattr(models, "_preflight_switch", preflight)
    monkeypatch.setattr(models, "_stop", stop)
    monkeypatch.setattr(models, "_import", import_model)
    async with native_route(models) as command:
        await command("switch_saved", "second")
    assert calls == [("preflight", "second"), ("stop", "first"), ("import", "second")]
