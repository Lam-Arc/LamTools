from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lamtools_core.app.core_db import CoreDbBase
from lamtools_core.app.sqlite_write import SQLiteWriteCoordinator
from lamtools_core.file_library.http import create_file_library_router
from lamtools_core.library.service import LibraryFileService
from lamtools_core.library.store import FileAssetStore


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["none", "replace", "modify", "remove"])
async def test_project_rename_checks_version_at_execution(tmp_path, monkeypatch, change):
    root = tmp_path / "project"
    root.mkdir()
    original = root / "old.txt"
    original.write_bytes(b"original")
    replacement = root / "replacement.txt"
    replacement.write_bytes(b"new unrelated content")
    target = root / "renamed.txt"
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'library.db').as_posix()}")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(CoreDbBase.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        store = FileAssetStore(factory, SQLiteWriteCoordinator(factory))
        service = LibraryFileService(store, None)
        get_assets = store.assets_for_paths

        async def assets_for_paths(paths):
            result = await get_assets(paths)
            if change == "replace":
                original.unlink()
                replacement.rename(original)
            elif change == "modify":
                original.write_bytes(b"updated contents")
            elif change == "remove":
                original.unlink()
            return result

        monkeypatch.setattr(store, "assets_for_paths", assets_for_paths)

        async def get_project(project_id):
            return SimpleNamespace(id=project_id, work_root=str(root))

        core = SimpleNamespace(project_store=SimpleNamespace(get=get_project),
                               artifact_store=SimpleNamespace(session_factory=factory))
        app = FastAPI()
        app.include_router(create_file_library_router(lambda: core, tmp_path, lambda: service))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            endpoint = "/file-library/projects/p"
            capability = (await client.get(endpoint + "/rename-capability", params={"path": "old.txt"})).json()
            assert capability["supported"] is True
            reply = await client.post(endpoint + "/action", json={
                "action": "rename", "paths": ["old.txt"], "new_name": "renamed.txt",
                "expected_version": capability["version"],
            })
            if change != "none":
                assert reply.status_code == 409, reply.text
                if change == "remove":
                    assert not original.exists()
                else:
                    assert original.read_bytes() == (b"new unrelated content" if change == "replace" else b"updated contents")
                assert not target.exists()
            else:
                assert reply.status_code == 200, reply.text
                assert target.read_bytes() == b"original"
                assert not original.exists()
    finally:
        await engine.dispose()
