"""Exercise configuration vs other model-library operations through the real API."""
import asyncio
import threading

import pytest
from lamtools_core.local_models import runtime
from contextlib import asynccontextmanager
import struct
import httpx
from fastapi import FastAPI
from lamtools_core.local_models.router import create_router


def _gguf(path, context):
    def string(value):
        data = value.encode()
        return struct.pack("<Q", len(data)) + data
    fields = (string("general.architecture") + struct.pack("<I", 8) + string("qwen3")
              + string("qwen3.context_length") + struct.pack("<II", 4, context))
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 2) + fields + bytes(256))
    return path


@asynccontextmanager
async def native_route(models):
    app = FastAPI()
    app.include_router(create_router(models, "fixture"), prefix="/api/core")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 38191)),
                                 base_url="http://fixture") as client:
        async def command(action, **args):
            result = await client.post("/api/core/local-models", json={"action": action, **args},
                                       headers={"X-Sunday-Models": "fixture"})
            assert result.status_code == 200
            return result.json()
        yield command


@pytest.fixture
def models(tmp_path, monkeypatch):
    manager = runtime.DesktopModels(tmp_path / "app")
    manager.enabled = True
    async def refresh(**_):
        manager.device = {"ramMiB": 32768, "ramFreeMiB": 32768}
    monkeypatch.setattr(manager, "_refresh_device", refresh)
    return manager


async def prepare(command, path):
    receipt = await command("library_import", paths=[str(path)])
    ref = receipt["imported"][0]
    plan = (await command("library_configure", ref=ref, backend="cpu"))["plan"]
    return ref, plan["ticket"]


@pytest.mark.asyncio
async def test_save_configuration_does_not_lose_concurrent_import(models, tmp_path, monkeypatch):
    a = _gguf(tmp_path / "first.gguf", 32768)
    b = tmp_path / "second.onnx"
    b.write_bytes(b"fixture")
    async with native_route(models) as command:
        ref, ticket = await prepare(command, a)
        entered, release = threading.Event(), threading.Event()
        original = runtime.read_context
        def read_context(path):
            if path == a:
                entered.set()
                if not release.wait(10):
                    raise RuntimeError("configuration test barrier timeout")
            return original(path)
        monkeypatch.setattr(runtime, "read_context", read_context)
        saving = asyncio.create_task(command("library_save_configuration", ticket=ticket, context=8192))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            imported = await command("library_import", paths=[str(b)])
            second = imported["imported"][0]
            assert second in models._registry()
        finally:
            release.set()
            saved = await saving
        assert not saved["error"]
        rows = {x["ref"]: x for x in (await command("library_status"))["library"]}
        assert rows[ref]["configured"] and rows[ref]["requestedContext"] == 8192
        assert rows[second]["path"] == str(b)
        assert not rows[second]["configured"]


@pytest.mark.asyncio
async def test_save_configuration_after_model_removed_is_explicit(models, tmp_path):
    a = _gguf(tmp_path / "first.gguf", 32768)
    async with native_route(models) as command:
        ref, ticket = await prepare(command, a)
        assert (await command("library_remove", ref=ref, deleteFiles=False))["removed"] == ref
        saved = await command("library_save_configuration", ticket=ticket, context=8192)
        assert "模型记录" in saved["error"]
        assert ref not in models._registry() and a.is_file()

@pytest.mark.asyncio
async def test_save_configuration_rejects_plan_after_model_move(models, tmp_path):
    a = _gguf(tmp_path / "first.gguf", 32768)
    destination = tmp_path / "moved"
    destination.mkdir()
    async with native_route(models) as command:
        ref, ticket = await prepare(command, a)
        assert (await command("library_move", ref=ref, directory=str(destination)))["moving"]
        await models.library_moves[ref]["task"]
        assert models.library_moves[ref]["state"] == "complete"
        saved = await command("library_save_configuration", ticket=ticket, context=8192)
        assert saved["error"], "configuration derived from the previous location was accepted"
        row = models._registry()[ref]
        assert row["path"] == str(destination / a.name) and not row["configured"]
        # The moved file can be configured again normally.
        plan = (await command("library_configure", ref=ref, backend="cpu"))["plan"]
        assert not (await command("library_save_configuration", ticket=plan["ticket"], context=8192))["error"]
        assert models._registry()[ref]["configured"]


@pytest.mark.asyncio
async def test_save_configuration_rejects_missing_projector(models, tmp_path):
    a = _gguf(tmp_path / "first.gguf", 32768)
    projector = _gguf(tmp_path / "projector.gguf", 32768)
    async with native_route(models) as command:
        ref, ticket = await prepare(command, a)
        assert not (await command("gguf_projector", ticket=ticket, path=str(projector)))["error"]
        projector.unlink()
        saved = await command("library_save_configuration", ticket=ticket, context=8192)
        assert saved["error"], "missing vision weights were saved"
        assert not models._registry()[ref]["configured"]
