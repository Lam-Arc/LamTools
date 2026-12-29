from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.file_library.http import create_file_library_router


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["host", "missing", "legacy", "android"])
async def test_import_uses_the_receiving_host_directory(tmp_path, monkeypatch, source):
    from hashlib import sha256

    root = tmp_path / "project"
    root.mkdir()
    data = tmp_path / "core"
    data.mkdir()
    legacy = tmp_path / "instance" / "received"
    inbox = tmp_path / "host" / "received"
    relative = "2026-12-29/note.txt"
    content = b"actual file"
    decoy = b"wrong file!"
    assert len(content) == len(decoy)
    for directory in (legacy, inbox):
        (directory / "2026-12-29").mkdir(parents=True)
    (legacy / relative).write_bytes(decoy if source in {"host", "missing"} else content)
    monkeypatch.setenv("LAMTOOLS_HOME", str(legacy.parent))
    monkeypatch.delenv("SUNDAY_RECEIVED_ROOT", raising=False)
    receipt = {"receipt_id": "receipt", "from_peer": "phone", "name": "note.txt",
               "size": len(content), "relative": relative}
    if source in {"host", "missing"}:
        monkeypatch.setenv("SUNDAY_RECEIVED_ROOT", str(inbox))
        if source == "host":
            (inbox / relative).write_bytes(content)
    elif source == "android":
        key = sha256(b"phone:receipt").hexdigest()
        stage = data.parent / "file-library-stage"
        stage.mkdir()
        (stage / key).write_bytes(content)
        receipt.pop("relative")
        receipt["staging_key"] = key
        monkeypatch.setenv("SUNDAY_RECEIVED_ROOT", str(inbox))

    db = await open_core_app_db(data / "test.db")
    try:
        project, _ = await db.project_store.create(root)
        core = SimpleNamespace(project_store=db.project_store, artifact_store=db.artifact_store)
        app = FastAPI()
        app.include_router(create_file_library_router(lambda: core, data, lambda: None))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            url = f"/file-library/projects/{project.id}/received"
            response = await client.post(url, json=receipt)
            if source == "missing":
                assert response.status_code == 404, response.text
                assert not await db.artifact_store.list(project.id)
                return
            assert response.status_code == 200, response.text
            result = response.json()
            assert (root / result["file"]["path"]).read_bytes() == content
            assert result["received_revision"] == "sha256:" + sha256(content).hexdigest()
            assert (await client.post(url, json=receipt)).json() == result
            assert len(await db.artifact_store.list(project.id)) == 1
    finally:
        await db.close()
