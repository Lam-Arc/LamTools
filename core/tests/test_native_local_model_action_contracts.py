from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import library, runtime
from lamtools_core.local_models.router import create_router


@asynccontextmanager
async def native_route(models):
    """Real desktop HTTP route; no production DB, model, or network service."""
    app = FastAPI()
    app.include_router(create_router(models, "fixture"), prefix="/api/core")
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 38191))
    async with httpx.AsyncClient(transport=transport, base_url="http://fixture") as client:
        async def command(action, **args):
            result = await client.post("/api/core/local-models", json={"action": action, **args},
                                       headers={"X-Sunday-Models": "fixture"})
            assert result.status_code == 200
            reply = result.json()
            # The actual Tauri bridge rejects any 200 response lacking busy.
            # Domain errors are deliberately not turned into successes.
            return reply
        yield command


def native_success(reply):
    assert "error" not in reply, reply
    assert isinstance(reply.get("busy"), bool), reply
    return reply


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["pause", "resume", "cancel", "retry"])
async def test_native_library_transfer_success_reports_queue_receipt(tmp_path, operation):
    models = runtime.DesktopModels(tmp_path / "app")
    file = tmp_path / "model.gguf"
    library.persist(models, {"sample": {"ref": "sample", "name": "Sample", "engine": "llama",
        "acquisition": "downloading", "path": str(file), "assetFiles": [{"path": str(file), "gid": "fixture-gid"}]}})
    calls = []
    async def download(method, params):
        calls.append((method, params))
        return {}
    models.download_call = download
    async with native_route(models) as command:
        receipt = await command("library_transfer", ref="sample", gid="fixture-gid", operation=operation)
        assert calls == [("transfer.action", {"gid": "fixture-gid", "action": operation})]
        assert native_success(receipt) == {"busy": False, "ref": "sample", "gid": "fixture-gid"}
        refusal = await command("library_transfer", ref="sample", gid="wrong", operation=operation)
        assert "error" in refusal and "busy" not in refusal
        assert len(calls) == 1


@pytest.mark.asyncio
async def test_native_library_remove_success_preserves_file(tmp_path):
    models = runtime.DesktopModels(tmp_path / "app")
    file = tmp_path / "model.gguf"
    file.write_bytes(b"fixture")
    library.persist(models, {"sample": {"ref": "sample", "name": "Sample", "engine": "llama",
        "acquisition": "imported", "path": str(file)}})
    async with native_route(models) as command:
        receipt = await command("library_remove", ref="sample", deleteFiles=False)
        assert file.read_bytes() == b"fixture" and not models._registry()
        assert native_success(receipt) == {"busy": False, "removed": "sample", "deleted": []}


@pytest.mark.asyncio
async def test_native_library_move_success_reports_moving_and_eventual_path(tmp_path):
    models = runtime.DesktopModels(tmp_path / "app")
    old = tmp_path / "old"; old.mkdir()
    target = tmp_path / "new"; target.mkdir()
    file = old / "model.gguf"; file.write_bytes(b"fixture")
    library.persist(models, {"sample": {"ref": "sample", "name": "Sample", "engine": "llama",
        "acquisition": "imported", "path": str(file)}})
    async with native_route(models) as command:
        receipt = await command("library_move", ref="sample", directory=str(target))
        # Let this fixture's background copy finish even when testing the old broken receipt.
        await models.library_moves["sample"]["task"]
        assert (target / file.name).read_bytes() == b"fixture" and not file.exists()
        assert native_success(receipt) == {"busy": False, "ref": "sample", "moving": True}
        state = native_success(await command("library_status"))
        assert state["library"][0]["migration"]["state"] == "complete"
        assert Path(state["library"][0]["path"]) == target / file.name


@pytest.mark.asyncio
async def test_native_library_connect_success_preserves_discovered_capabilities(tmp_path, monkeypatch):
    models = runtime.DesktopModels(tmp_path / "app")
    async def discover(port):
        assert port == 11434
        return ["fixture-vision"], {"fixture-vision": "multimodal"}
    # Fake only the external model server boundary; actual API/router and registry execute.
    monkeypatch.setattr(runtime, "discover_details", discover)
    async with native_route(models) as command:
        receipt = await command("library_connect", port=11434, models=["fixture-vision"])
        assert len(receipt["imported"]) == 1
        assert receipt["capabilities"] == {"fixture-vision": "multimodal"}
        assert models._registry()[receipt["imported"][0]]["capability"] == "multimodal"
        assert native_success(receipt)["busy"] is False
        refusal = await command("library_connect", port=11434, models=["missing-model"])
        assert "error" in refusal and "busy" not in refusal


@pytest.mark.asyncio
async def test_library_admission_failure_can_be_retried_after_reentering_library(tmp_path, monkeypatch):
    from lamtools_core.local_models import online_catalog
    models = runtime.DesktopModels(tmp_path / "app")
    queued = {}
    fail_admission = True
    async def detail(*args):
        return {"provider": "huggingface", "repo": "fixture/model", "revision": "pinned",
                "url": "https://huggingface.co/fixture/model", "files": [
            {"path": "model.gguf", "bytes": 4, "sha256": None, "url": "https://huggingface.co/fixture/model/resolve/pinned/model.gguf"}]}
    monkeypatch.setattr(online_catalog, "detail", detail)
    monkeypatch.setattr(library, "artifact", lambda p: {"name": p.stem, "path": str(p), "engine": "llama", "bytes": 4, "configured": False})
    async def download(action, params):
        if action == "transfer.list": return {"tasks": list(queued.values())}
        assert action == "transfer.add"
        if fail_admission: raise OSError("fixture queue admission failed")
        row = {**params, "gid": "accepted", "status": "active", "completedLength": "0", "totalLength": "4"}
        queued[row["gid"]] = row
        return row
    models.download_call = download
    request = {"source": {"provider": "huggingface", "repo": "fixture/model", "revision": "pinned"},
               "primary": "model.gguf", "files": ["model.gguf"]}
    async with native_route(models) as command:
        first = native_success(await command("library_download", **request))["download"]
        row = native_success(await command("library_status"))["library"][0]
        assert row["acquisition"] == "interrupted"
        assert row["files"][0]["status"] == "error" and not row["files"][0]["gid"]
        assert row["files"][0]["error"] == "fixture queue admission failed"
        # Reentering the library only reads durable metadata; retry uses the same source identity.
        models = runtime.DesktopModels(models.root)
        models.download_call = download
    fail_admission = False
    async with native_route(models) as command:
        row = native_success(await command("library_status"))["library"][0]
        assert row["acquisition"] == "interrupted"
        retry = native_success(await command("library_download", **request))["download"]
        assert retry["ref"] == first["ref"] and len(queued) == 1
        row = native_success(await command("library_status"))["library"][0]
        assert row["acquisition"] == "downloading" and row["files"][0]["gid"] == "accepted"
        target = Path(row["path"]); target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(b"GGUF")
        queued["accepted"]["status"] = "complete"
        row = native_success(await command("library_status"))["library"][0]
        assert row["acquisition"] == "ready" and row["files"][0]["status"] == "complete"


@pytest.mark.asyncio
async def test_library_reattaches_queue_identity_after_lost_gid_and_does_not_invent_completion(tmp_path):
    models = runtime.DesktopModels(tmp_path / "app")
    target = tmp_path / "model.gguf"
    asset = {"path": str(target), "repositoryPath": target.name, "bytes": 4, "sha256": None,
             "gid": None, "issue": "admission receipt was lost"}
    library.persist(models, {"sample": {"name": "Sample", "engine": "llama", "path": str(target),
        "acquisition": "downloading", "assetFiles": [asset]}})
    calls = []
    task = {"source": "model", "filename": target.name, "directory": str(target.parent), "sha256": None,
            "gid": "real", "status": "active", "completedLength": "2", "totalLength": "4"}
    async def download(action, params):
        calls.append((action, params))
        if action == "transfer.list": return {"tasks": [task]}
        assert action == "transfer.action"
        return {}
    models.download_call = download
    async with native_route(models) as command:
        row = native_success(await command("library_status"))["library"][0]
        assert row["acquisition"] == "downloading"
        assert row["files"][0]["gid"] == "real" and row["files"][0]["status"] == "active"
        assert models._registry()["sample"]["assetFiles"][0]["gid"] == "real"
        native_success(await command("library_transfer", ref="sample", gid="real", operation="pause"))
        assert calls[-1] == ("transfer.action", {"gid": "real", "action": "pause"})
        assert not target.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("malformed", [False, True])
async def test_library_missing_gid_stays_unknown_if_queue_snapshot_unavailable(tmp_path, malformed):
    models = runtime.DesktopModels(tmp_path / "app")
    target = tmp_path / "model.gguf"
    library.persist(models, {"sample": {"name": "Sample", "engine": "llama", "path": str(target),
        "acquisition": "downloading", "assetFiles": [{"path": str(target), "gid": None, "bytes": 4}]}})
    async def download(action, params):
        if malformed: return {}
        raise OSError("fixture queue offline")
    models.download_call = download
    async with native_route(models) as command:
        row = native_success(await command("library_status"))["library"][0]
        assert row["transferUnknown"] and row["acquisition"] == "downloading"
        assert models._registry()["sample"]["acquisition"] == "downloading"
