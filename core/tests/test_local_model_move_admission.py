from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import library, runtime
from lamtools_core.local_models.router import create_router


@pytest.mark.asyncio
async def test_model_move_cannot_interleave_with_switch_preflight(tmp_path, monkeypatch):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    models.active = {"ref": "current", "name": "Current"}
    source = tmp_path / "target.gguf"
    source.write_bytes(b"fixture")
    destination = tmp_path / "new"
    destination.mkdir()
    library.persist(models, {"target": {"ref": "target", "name": "Target", "engine": "llama",
        "acquisition": "ready", "configured": True, "backend": "cpu", "path": str(source)}})
    preflight_entered = asyncio.Event()
    preflight_release = asyncio.Event()
    copy_release = asyncio.Event()
    stops = []
    imports = []
    actual_move = library.move

    async def preflight(saved):
        assert saved["path"] == str(source)
        preflight_entered.set()
        await preflight_release.wait()

    async def stop(*args, **kwargs):
        stops.append(models.active["ref"])
        models.active = None

    async def load(path, backend, requested=0, *, reference=None):
        assert source.is_file() and path == str(source)
        imports.append(reference)
        models.active = {"ref": reference, "name": "Target"}

    async def hold_copy(*args, **kwargs):
        await copy_release.wait()
        return await actual_move(*args, **kwargs)

    monkeypatch.setattr(models, "_preflight_switch", preflight)
    monkeypatch.setattr(models, "_stop", stop)
    monkeypatch.setattr(models, "_import", load)
    monkeypatch.setattr(library, "move", hold_copy)
    app = FastAPI()
    app.include_router(create_router(models, "fixture"), prefix="/api/core")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 38191)),
                                 base_url="http://fixture", headers={"X-Sunday-Models": "fixture"}) as client:
        switch = asyncio.create_task(client.post("/api/core/local-models", json={"action": "switch_saved", "ref": "target"}))
        await asyncio.wait_for(preflight_entered.wait(), 2)
        move = asyncio.create_task(client.post("/api/core/local-models", json={"action": "library_move", "ref": "target", "directory": str(destination)}))
        try:
            # The request must wait for switch admission, not reserve the source during preflight.
            await asyncio.wait({move}, timeout=0.05)
            preflight_release.set()
            switched, moved = await asyncio.wait_for(asyncio.gather(switch, move), 3)
            assert switched.status_code == moved.status_code == 200
            assert not switched.json().get("error"), switched.json()
            assert moved.json().get("error") and "busy" not in moved.json(), moved.json()
            assert stops == ["current"] and imports == ["target"]
            assert models.active["ref"] == "target"
            assert source.is_file() and not (destination / source.name).exists()
            assert "target" not in models.library_moves
        finally:
            preflight_release.set()
            copy_release.set()
            await asyncio.gather(switch, move, return_exceptions=True)
            if "target" in models.library_moves:
                await models.library_moves["target"]["task"]


@pytest.mark.asyncio
async def test_in_progress_model_move_leaves_running_model_and_status_available(tmp_path, monkeypatch):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    models.active = {"ref": "current", "name": "Current"}
    source = tmp_path / "target.gguf"
    source.write_bytes(b"fixture")
    destination = tmp_path / "new"
    destination.mkdir()
    library.persist(models, {"target": {"ref": "target", "name": "Target", "engine": "llama",
        "acquisition": "ready", "configured": True, "backend": "cpu", "path": str(source)}})
    release = asyncio.Event()
    real_move = library.move

    async def hold_copy(*args, **kwargs):
        await release.wait()
        return await real_move(*args, **kwargs)

    async def never_stop(*args, **kwargs):
        pytest.fail("a moving target must be rejected before stopping the active model")

    async def no_device_probe(*args, **kwargs):
        pass

    monkeypatch.setattr(library, "move", hold_copy)
    monkeypatch.setattr(models, "_stop", never_stop)
    monkeypatch.setattr(models, "_refresh_device", no_device_probe)
    app = FastAPI()
    app.include_router(create_router(models, "fixture"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture",
                                 headers={"X-Sunday-Models": "fixture"}) as client:
        async def command(action, **args):
            response = await asyncio.wait_for(client.post("/local-models", json={"action": action, **args}), 2)
            assert response.status_code == 200
            return response.json()

        assert (await command("library_move", ref="target", directory=str(destination)))["moving"]
        try:
            assert (await command("switch_saved", ref="target")).get("error")
            assert (await command("status"))["active"]["ref"] == "current"
            assert source.is_file()
        finally:
            release.set()
            await models.library_moves["target"]["task"]
        assert models.library_moves["target"]["state"] == "complete"
        assert (destination / source.name).read_bytes() == b"fixture"
        assert not source.exists()
        assert models._registry()["target"]["path"] == str(destination / source.name)
        assert models.active["ref"] == "current"

@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["write", "changed", "already_referenced", "source_shared", "target_replaced"])
async def test_model_move_registry_failure_recovery(tmp_path, monkeypatch, failure):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    source = tmp_path / "model.gguf"
    source.write_bytes(b"fixture-model")
    dst = tmp_path / "new"
    dst.mkdir()
    target = dst / source.name
    unrelated = dst / "unrelated.txt"
    unrelated.write_bytes(b"keep")
    row = {"ref": "model", "name": "Model", "engine": "llama", "acquisition": "ready",
           "configured": True, "path": str(source), "bytes": len(b"fixture-model")}
    library.persist(models, {"model": row})
    original_registry = models._registry
    original_persist = library.persist
    injected = False

    def fail_write(manager, records):
        nonlocal injected
        if not injected and target.exists() and records["model"]["path"] == str(target):
            injected = True
            raise OSError("fixture registry write failure")
        original_persist(manager, records)

    def changed_registry():
        nonlocal injected
        records = original_registry()
        if not injected and target.exists():
            injected = True
            if failure in ("changed", "already_referenced"):
                records["model"]["name"] = "Renamed"
            if failure == "already_referenced":
                records["other"] = {**row, "ref": "other", "path": str(target)}
            elif failure == "source_shared":
                records["other"] = {**row, "ref": "other"}
            elif failure == "target_replaced":
                target.write_bytes(b"not-our-copy")
            original_persist(models, records)
        return records

    if failure == "write":
        monkeypatch.setattr(library, "persist", fail_write)
    else:
        monkeypatch.setattr(models, "_registry", changed_registry)
    app = FastAPI()
    app.include_router(create_router(models, "fixture"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture",
                                 headers={"X-Sunday-Models": "fixture"}) as client:
        async def command(action, **args):
            response = await client.post("/local-models", json={"action": action, **args})
            assert response.status_code == 200
            return response.json()

        assert (await command("library_move", ref="model", directory=str(dst)))["moving"]
        await models.library_moves["model"]["task"]
        status = (await command("library_status"))["library"]
        item = next(item for item in status if item["ref"] == "model")
        assert injected and item["migration"]["state"] == "error"
        assert source.read_bytes() == b"fixture-model"
        assert original_registry()["model"]["path"] == str(source)
        assert unrelated.read_bytes() == b"keep"
        if failure == "already_referenced":
            assert target.read_bytes() == b"fixture-model"
            assert original_registry()["other"]["path"] == str(target)
            return
        if failure == "target_replaced":
            assert target.read_bytes() == b"not-our-copy"
            assert item["migration"]["retainedCopies"] == [str(target)]
            return
        assert not target.exists(), "failed commit must not obstruct retry with its own copy"
        if failure == "source_shared":
            assert original_registry()["other"]["path"] == str(source)
            return
        assert (await command("library_move", ref="model", directory=str(dst)))["moving"]
        await models.library_moves["model"]["task"]
        assert models.library_moves["model"]["state"] == "complete"
        assert target.read_bytes() == b"fixture-model" and not source.exists()
        assert original_registry()["model"]["path"] == str(target)

@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["commit_failure", "unlink_failure", "shared_mmproj", "replacement", "success"])
async def test_model_remove_commit_before_cleanup(tmp_path, monkeypatch, case):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    primary = tmp_path / "model.gguf"
    companion = tmp_path / "vision.gguf"
    primary.write_bytes(b"primary")
    companion.write_bytes(b"companion")
    row = {"ref": "model", "name": "Model", "engine": "llama", "acquisition": "ready",
           "configured": True, "path": str(primary),
           "assetFiles": [{"path": str(primary)}, {"path": str(companion)}]}
    records = {"model": row}
    if case == "shared_mmproj":
        other = tmp_path / "other.gguf"
        other.write_bytes(b"other")
        records["other"] = {"ref": "other", "name": "Other", "path": str(other), "mmproj": str(companion)}
    library.persist(models, records)
    original_persist = library.persist
    real_unlink = type(primary).unlink

    def fail_commit(manager, records):
        if "model" not in records:
            raise OSError("fixture commit failure")
        original_persist(manager, records)

    def replace_after_commit(manager, records):
        original_persist(manager, records)
        companion.write_bytes(b"replacement")

    def fail_unlink(self, *args, **kwargs):
        if self == companion:
            raise PermissionError("fixture file locked")
        return real_unlink(self, *args, **kwargs)

    if case == "commit_failure":
        monkeypatch.setattr(library, "persist", fail_commit)
    elif case == "unlink_failure":
        monkeypatch.setattr(type(primary), "unlink", fail_unlink)
    elif case == "replacement":
        monkeypatch.setattr(library, "persist", replace_after_commit)
    app = FastAPI()
    app.include_router(create_router(models, "fixture"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture",
                                 headers={"X-Sunday-Models": "fixture"}) as client:
        response = await client.post("/local-models", json={"action": "library_remove", "ref": "model", "deleteFiles": True})
        assert response.status_code == 200
        receipt = response.json()
        if case == "commit_failure":
            assert receipt.get("error")
            assert models._registry() == records
            assert primary.read_bytes() == b"primary" and companion.read_bytes() == b"companion"
        else:
            assert receipt["removed"] == "model" and not receipt.get("error")
            assert "model" not in models._registry() and not primary.exists()
            if case == "unlink_failure":
                assert receipt["retainedCopies"] == [str(companion)]
                assert receipt["deleted"] == [str(primary)]
                assert companion.read_bytes() == b"companion"
            elif case == "replacement":
                assert receipt["retainedCopies"] == [str(companion)]
                assert companion.read_bytes() == b"replacement"
            elif case == "shared_mmproj":
                assert models._registry()["other"]["mmproj"] == str(companion)
                assert companion.read_bytes() == b"companion"
                assert receipt["deleted"] == [str(primary)]
            else:
                assert not companion.exists()
                assert receipt["deleted"] == [str(primary), str(companion)]

@pytest.mark.asyncio
@pytest.mark.parametrize("replace_first", [False, True])
async def test_model_move_copy_failure_does_not_unlink_replaced_destination(tmp_path, monkeypatch, replace_first):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    primary = tmp_path / "model.gguf"
    companion = tmp_path / "vision.gguf"
    primary.write_bytes(b"primary")
    companion.write_bytes(b"companion")
    dst = tmp_path / "new"
    dst.mkdir()
    first, second = dst / primary.name, dst / companion.name
    row = {"ref": "model", "name": "Model", "engine": "llama", "acquisition": "ready",
           "configured": True, "path": str(primary),
           "assetFiles": [{"path": str(primary)}, {"path": str(companion)}]}
    library.persist(models, {"model": row})
    original_fsync = library.os.fsync
    writes = 0

    def concurrent_write(fd):
        nonlocal writes
        original_fsync(fd)
        writes += 1
        if writes == 2:
            assert first.exists()
            if replace_first:
                first.write_bytes(b"unrelated replacement")
            second.write_bytes(b"concurrent destination")

    monkeypatch.setattr(library.os, "fsync", concurrent_write)
    app = FastAPI()
    app.include_router(create_router(models, "fixture"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 38191)),
                                 base_url="http://fixture", headers={"X-Sunday-Models": "fixture"}) as client:
        response = await client.post("/local-models", json={"action": "library_move", "ref": "model", "directory": str(dst)})
        assert response.json()["moving"]
        await models.library_moves["model"]["task"]
        migration = models.library_moves["model"]
        assert migration["state"] == "error"
        assert primary.read_bytes() == b"primary" and companion.read_bytes() == b"companion"
        assert models._registry()["model"]["path"] == str(primary)
        assert second.read_bytes() == b"concurrent destination"
        assert not list(dst.glob(".sunday-moving-*"))
        if replace_first:
            assert first.read_bytes() == b"unrelated replacement"
            assert migration["retainedCopies"] == [str(first)]
        else:
            assert not first.exists()


@pytest.mark.asyncio
async def test_model_move_retains_source_replaced_after_registry_commit(tmp_path, monkeypatch):
    models = runtime.DesktopModels(tmp_path / "app")
    models.enabled = True
    source = tmp_path / "model.gguf"
    source.write_bytes(b"original")
    dst = tmp_path / "new"
    dst.mkdir()
    target = dst / source.name
    row = {"ref": "model", "name": "Model", "engine": "llama", "acquisition": "ready",
           "configured": True, "path": str(source)}
    library.persist(models, {"model": row})
    original_persist = library.persist

    def replace_after_commit(manager, records):
        original_persist(manager, records)
        if records["model"]["path"] == str(target):
            source.write_bytes(b"unrelated new source")

    monkeypatch.setattr(library, "persist", replace_after_commit)
    assert library.begin_move(models, "model", str(dst))["moving"]
    await models.library_moves["model"]["task"]
    migration = models.library_moves["model"]
    assert migration["state"] == "complete"
    assert source.read_bytes() == b"unrelated new source"
    assert target.read_bytes() == b"original"
    assert migration["retainedCopies"] == [str(source)]
    assert models._registry()["model"]["path"] == str(target)
