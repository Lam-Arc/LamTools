"""A model path that was replaced with a link is not permission to delete its target."""
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

import pytest
from lamtools_core.local_models import library, runtime

from lamtools_core.local_models.router import create_router


@asynccontextmanager
async def native_route(models):
    app = FastAPI()
    app.include_router(create_router(models, "fixture"), prefix="/api/core")
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 38191))
    async with httpx.AsyncClient(transport=transport, base_url="http://fixture") as client:
        async def command(action, **args):
            result = await client.post("/api/core/local-models", json={"action": action, **args},
                                       headers={"X-Sunday-Models": "fixture"})
            assert result.status_code == 200
            return result.json()
        yield command


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["primary", "companion", "parent"])
@pytest.mark.parametrize("action", ["library_remove", "library_move"])
async def test_changed_model_path_does_not_modify_link_target(tmp_path, kind, action):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    original = tmp_path / "original"
    original.mkdir()
    destination = tmp_path / "new"
    destination.mkdir()
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    primary = original / "main.gguf"
    companion = original / "companion.gguf"
    primary.write_bytes(b"main")
    companion.write_bytes(b"companion")
    records = {"model": {"ref": "model", "name": "Model", "engine": "llama",
        "acquisition": "ready", "configured": True, "path": str(primary),
        "assetFiles": [{"path": str(primary)}, {"path": str(companion)}]}}
    library.persist(models, records)
    victim = unrelated / ("companion.gguf" if kind == "companion" else "main.gguf")
    victim.write_bytes(b"unrelated content")
    try:
        if kind == "parent":
            primary.unlink()
            companion.unlink()
            original.rmdir()
            (unrelated / companion.name).write_bytes(b"another unrelated file")
            original.symlink_to(unrelated, target_is_directory=True)
        else:
            changed = companion if kind == "companion" else primary
            changed.unlink()
            changed.symlink_to(victim)
    except OSError as error:
        pytest.skip(f"symbolic links unavailable: {error}")
    async with native_route(models) as command:
        reply = await command(action, ref="model", deleteFiles=True, directory=str(destination))
        if reply.get("moving"):
            await models.library_moves["model"]["task"]
    assert victim.exists() and victim.read_bytes() == b"unrelated content"
    assert models._registry() == records
    assert not list(destination.iterdir())
    assert reply.get("error"), reply


@pytest.mark.asyncio
async def test_registry_only_removal_still_works_after_path_changed(tmp_path):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    victim = tmp_path / "keep.txt"
    victim.write_bytes(b"keep")
    primary = tmp_path / "model.gguf"
    try:
        primary.symlink_to(victim)
    except OSError as error:
        pytest.skip(f"symbolic links unavailable: {error}")
    library.persist(models, {"model": {"ref": "model", "name": "Model", "path": str(primary),
        "engine": "llama", "acquisition": "ready"}})
    async with native_route(models) as command:
        reply = await command("library_remove", ref="model", deleteFiles=False)
    assert reply["removed"] == "model"
    assert victim.read_bytes() == b"keep" and primary.is_symlink()
