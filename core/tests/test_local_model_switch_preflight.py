from __future__ import annotations
import pytest
from lamtools_core.local_models import library, runtime
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI
from lamtools_core.local_models.router import create_router

@asynccontextmanager
async def native_route(models):
    app = FastAPI()
    app.include_router(create_router(models, "fixture"), prefix="/api/core")
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 38191))
    async with httpx.AsyncClient(transport=transport, base_url="http://fixture") as client:
        async def command(action, **args):
            result = await client.post("/api/core/local-models", json={"action": action, **args}, headers={"X-Sunday-Models": "fixture"})
            assert result.status_code == 200
            return result.json()
        yield command


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["downloading", "interrupted", "legacy_missing", "missing_companion", "wrong_size", "bad_header", "bad_backend", "missing_projector"])
async def test_switch_prevalidation_keeps_current_model_running(tmp_path, monkeypatch, case):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    current = {"name": "Current", "ref": "current"}
    models.active = current.copy()
    file = tmp_path / "model.gguf"
    file.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + b"\0" * 248)
    row = {"name": "Target", "ref": "target", "engine": "llama", "configured": True,
           "acquisition": "ready", "path": str(file), "backend": "cpu"}
    if case in ("downloading", "interrupted"):
        row["acquisition"] = case
    elif case == "legacy_missing":
        row.pop("acquisition"); file.unlink()
    elif case == "missing_companion":
        row["assetFiles"] = [{"path": str(file), "bytes": 256}, {"path": str(tmp_path / "missing.gguf"), "bytes": 12}]
    elif case == "wrong_size":
        row["assetFiles"] = [{"path": str(file), "bytes": 500}]
    elif case == "bad_header":
        file.write_bytes(b"not-a-gguf")
    elif case == "bad_backend":
        row["backend"] = "not-a-backend"
    elif case == "missing_projector":
        row["mmproj"] = str(tmp_path / "missing-mmproj.gguf")
    library.persist(models, {"target": row})
    stopped = []
    async def stop(*args, **kwargs):
        stopped.append(True)
        models.active = None
    async def downstream(*args, **kwargs):
        raise ValueError("downstream fixture cannot start")
    monkeypatch.setattr(models, "_stop", stop)
    monkeypatch.setattr(models, "_import", downstream)
    async with native_route(models) as command:
        refusal = await command("switch_saved", ref="target")
        assert "error" in refusal and "busy" not in refusal
        assert refusal["error"] != "downstream fixture cannot start"
        assert stopped == [] and models.active == current


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["start_saved", "prepare", "library_configure"])
async def test_direct_start_or_configure_rejects_incomplete_acquisition(tmp_path, monkeypatch, action):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    file = tmp_path / "model.gguf"
    file.write_bytes(b"fixture")
    library.persist(models, {"target": {"name": "Target", "engine": "llama", "acquisition": "interrupted",
        "path": str(file), "backend": "cpu"}})
    called = []
    async def downstream(*args, **kwargs):
        called.append(True)
        raise ValueError("downstream fixture cannot start")
    monkeypatch.setattr(models, "_import", downstream)
    async with native_route(models) as command:
        refusal = await command(action, ref="target")
        assert "error" in refusal and not called
