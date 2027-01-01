"""Model status polls must not block Core while slow/offline disks are inspected."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.local_models import library, runtime
from lamtools_core.local_models.router import create_router


@pytest.mark.parametrize("probe", ["primary", "legacy_size", "ready_asset", "downloaded_asset"])
def test_model_library_status_keeps_core_responsive(tmp_path, monkeypatch, probe):
    models = runtime.DesktopModels(tmp_path / "state")
    model = tmp_path / "model.gguf"
    asset = tmp_path / "companion.gguf"
    model.write_bytes(b"GGUF")
    asset.write_bytes(b"DATA")
    row = {"name": "Fixture", "engine": "llama", "configured": True,
           "path": str(model), "bytes": 4, "acquisition": "ready"}
    if probe == "legacy_size":
        row.pop("bytes")
    if probe in ("ready_asset", "downloaded_asset"):
        row["assetFiles"] = [{"path": str(asset), "bytes": 4, "gid": "fixture"}]
    if probe == "downloaded_asset":
        row["acquisition"] = "downloading"
        async def queue(method, payload):
            assert method == "transfer.list"
            return {"tasks": [{"gid": "fixture", "status": "complete", "completedLength": "4", "totalLength": "4"}]}
        models.download_call = queue
        monkeypatch.setattr(library, "artifact", lambda path: {"path": str(path), "bytes": 4, "engine": "llama"})
    library.persist(models, {"saved": row})

    app = FastAPI()
    app.include_router(create_router(models, "fixture"), prefix="/api/core")
    @app.get("/ping")
    async def ping():
        return {"ok": True}

    target = asset if probe.endswith("asset") else model
    entered, release = threading.Event(), threading.Event()
    completed = []
    real_stat, real_is_file = Path.stat, Path.is_file
    def gate(path):
        if path == target and not entered.is_set():
            entered.set()
            completed.append(release.wait(2))
    def slow_stat(path, *args, **kwargs):
        gate(path)
        return real_stat(path, *args, **kwargs)
    def slow_is_file(path, *args, **kwargs):
        gate(path)
        return real_is_file(path, *args, **kwargs)

    with TestClient(app) as client, ThreadPoolExecutor(max_workers=2) as pool:
        monkeypatch.setattr(Path, "stat", slow_stat)
        monkeypatch.setattr(Path, "is_file", slow_is_file)
        pending = pool.submit(client.post, "/api/core/local-models",
                               json={"action": "library_status"}, headers={"X-Sunday-Models": "fixture"})
        try:
            assert entered.wait(5), ("disk probe not reached", pending.result(timeout=1).json() if pending.done() else "pending")
            assert client.get("/ping").json() == {"ok": True}
            assert not pending.done(), "model disk probe stalled unrelated request"
        finally:
            release.set()
        reply = pending.result(5)
    assert completed == [True], "probe blocked the Core event loop"
    assert reply.status_code == 200
    result = reply.json()
    assert result["activeRef"] is None and result["busy"] is False
    actual = result["library"][0]
    assert actual["ref"] == "saved" and actual["runtimeState"] == "stopped"
    assert actual["bytes"] == 4
    if probe.endswith("asset"):
        assert actual["files"][0]["status"] == "complete"
        assert actual["files"][0]["completedBytes"] == 4
