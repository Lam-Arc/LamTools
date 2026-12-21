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

