"""Slow @file lookup and preview navigation must not stall unrelated Core work."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

import pytest
from fastapi.testclient import TestClient
from lamtools_core.app.http_agent_app import create_core_agent_http_app


@pytest.mark.parametrize("operation", ["search", "resolve", "download", "siblings"])
def test_reference_metadata_does_not_block_core(tmp_path, monkeypatch, operation):
    root = tmp_path / "workspace"
    root.mkdir()
    source = root / "sample.txt"
    source.write_bytes(b"reference content")
    app = create_core_agent_http_app(core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=root)
    with TestClient(app) as client:
        created = client.post("/api/core/projects", json={"work_root": str(root), "name": "Workspace"})
        assert created.status_code in (200, 201), created.text
        pid = created.json()["project"]["id"]
        project_url = "/api/core/projects/" + pid
        if operation == "search":
            url, params = project_url + "/references", {"q": "sample"}
        elif operation == "siblings":
            url, params = "/api/core/files/list", {"path": str(root), "work_root": str(root)}
        else:
            url = "/api/core/files/" + ("resolve-reference" if operation == "resolve" else "read-reference")
            params = {"path": source.name, "work_root": str(root)}

        entered = threading.Event()
        release = threading.Event()
        completed = []
        def gate(path):
            if path == root and not entered.is_set():
                entered.set()
                completed.append(release.wait(2))
        real_resolve, real_is_dir = Path.resolve, Path.is_dir
        def slow_resolve(path, *args, **kwargs):
            if operation == "search":
                gate(path)
            return real_resolve(path, *args, **kwargs)
        def slow_dir(path, *args, **kwargs):
            if operation != "search":
                gate(path)
            return real_is_dir(path, *args, **kwargs)
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
            patch.setattr(Path, "resolve", slow_resolve)
            patch.setattr(Path, "is_dir", slow_dir)
            pending = pool.submit(client.get, url, params=params)
            try:
                assert entered.wait(5), "slow filesystem operation not reached"
                response = client.get(project_url)
                assert response.status_code == 200, response.text
                assert not pending.done(), "the slow file request should still be waiting"
            finally:
                release.set()
            result = pending.result(5)
        assert completed == [True], "filesystem preflight blocked another Core request"
        assert result.status_code == 200, result.text
        if operation == "search":
            assert result.json()["items"] == [{"name": source.name, "path": source.resolve().as_posix()}]
        elif operation == "resolve":
            assert result.json()["path"] == source.resolve().as_posix()
        elif operation == "download":
            assert result.content == source.read_bytes()
        else:
            assert source.name in [row["name"] for row in result.json()["entries"]]
        bad = client.get("/api/core/files/list", params={"path": str(root / "missing"), "work_root": str(root)})
        assert bad.status_code == 404
        absent = client.get("/api/core/files/resolve-reference", params={"path": "absent.txt", "work_root": str(root)})
        assert absent.status_code == 404

