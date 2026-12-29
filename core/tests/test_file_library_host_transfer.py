from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.file_library.http import create_file_library_router


def test_host_file_transfer_resolves_local_file_without_project(tmp_path, monkeypatch):
    secret = "unit-test-local-host-token"
    monkeypatch.setenv("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN", secret)
    app = FastAPI()
    app.include_router(create_file_library_router(lambda: None, tmp_path / "appdata", lambda: None))
    client = TestClient(app)
    endpoint = "/file-library/native/transfer-source"
    headers = {"X-Sunday-Local-Host": secret}
    outside = tmp_path / "outside-project.bin"
    outside.write_bytes(b"paired file transfer")
    data = {"scope": "host", "path": str(outside)}

    assert client.post(endpoint, json=data).status_code == 403
    assert client.post(endpoint, json=data, headers=headers).json() == {
        "source": str(outside.resolve()), "name": outside.name, "size": 20,
    }
    for path in ("outside-project.bin", r"C:outside-project.bin", str(tmp_path / ".." / outside.name)):
        assert client.post(endpoint, json={"scope": "host", "path": path}, headers=headers).status_code in (404, 422)
    assert client.post(endpoint, json={"scope": "host", "path": str(tmp_path)}, headers=headers).status_code == 404



def test_project_copy_receipts_preserve_completed_and_retry_failed_staging(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from lamtools_core.library.service import LibraryFileService
    from lamtools_core.library import file_ops

    root = tmp_path / "project"
    source, dest = root / "src", root / "dest"
    source.mkdir(parents=True)
    dest.mkdir()
    for name in ("a.txt", "b.txt", "c.txt"):
        (source / name).write_bytes(b"original")
    (dest / "a.txt").write_bytes(b"existing")
    real_copy = file_ops.shutil.copy2

    def fail_some(src, target, *args, **kwargs):
        if Path(src).name == "b.txt":
            raise OSError("before write")
        if Path(src).name == "c.txt":
            Path(target).write_bytes(b"partial")
            raise OSError("after partial write")
        return real_copy(src, target, *args, **kwargs)

    from pathlib import Path
    monkeypatch.setattr(file_ops.shutil, "copy2", fail_some)

    async def get_project(project_id):
        return SimpleNamespace(work_root=str(root)) if project_id == "p" else None

    core = SimpleNamespace(project_store=SimpleNamespace(get=get_project))
    service = LibraryFileService(None, None)  # copy does not mutate the asset index
    app = FastAPI()
    app.include_router(create_file_library_router(lambda: core, tmp_path / "appdata", lambda: service))
    with TestClient(app) as client:
        result = client.post("/file-library/projects/p/action", json={
            "action": "copy", "paths": ["src/a.txt", "src/b.txt", "src/c.txt"], "directory": "dest",
        }).json()
        assert result["ok"] == 1 and result["failed"] == 2
        a, b, c = result["items"]
        assert [Path(row["path"]) for row in (a, b, c)] == [source / name for name in ("a.txt", "b.txt", "c.txt")]
        assert a["status"] == "ok" and a["decision"] == "renamed"
        assert Path(a["target"]).read_bytes() == b"original"
        assert b["status"] == "failed" and not Path(b["target"]).exists()
        assert c["status"] == "failed" and not Path(c["target"]).exists()
        assert (source / "c.txt").read_bytes() == b"original"
        assert (dest / "a.txt").read_bytes() == b"existing"
        monkeypatch.setattr(file_ops.shutil, "copy2", real_copy)
        retry = client.post("/file-library/projects/p/action", json={
            "action": "copy", "paths": ["src/b.txt", "src/c.txt"], "directory": "dest",
        }).json()
        assert retry["ok"] == 2
        assert {p.name for p in dest.iterdir()} == {"a.txt", Path(a["target"]).name, "b.txt", "c.txt"}
        assert (dest / "c.txt").read_bytes() == b"original"
        assert (dest / "b.txt").read_bytes() == b"original"
