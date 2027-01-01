"""A live project tree must survive concurrent changes by the agent."""
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from lamtools_core.app import open_core_app_db
from lamtools_core.http import create_core_router


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["deleted", "removed_before_stat", "replaced", "broken_link", "loop", "directory_deleted", "directory_replaced", "normal"])
async def test_stage_tree_tracks_live_files_without_failing(tmp_path, monkeypatch, scenario):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        root = tmp_path / "workspace"
        project, _ = await db.project_store.create(root)
        folder = root / "working"
        folder.mkdir()
        source = folder / "temporary.txt"
        stable = folder / "report.txt"
        source.write_bytes(b"old")
        stable.write_bytes(b"report")
        (folder / "A-dir").mkdir()
        (folder / "node_modules").mkdir()
        if scenario in {"broken_link", "loop"}:
            source.unlink()
            try:
                source.symlink_to(source if scenario == "loop" else folder / "absent.txt")
            except (OSError, NotImplementedError):
                pytest.skip("host cannot create file symlinks")
        real_stat = Path.stat
        real_iterdir = Path.iterdir
        calls = []
        def racing_stat(path, *args, **kwargs):
            if path == source and scenario in {"deleted", "removed_before_stat", "replaced"}:
                calls.append(scenario)
                # One real mutation after the first metadata read. Simulate
                # an agent replacing its temporary output while the tree opens.
                if len(calls) == 1:
                    if scenario == "removed_before_stat":
                        source.unlink()
                        return real_stat(path, *args, **kwargs)
                    info = real_stat(path, *args, **kwargs)
                    source.unlink()
                    if scenario == "replaced":
                        source.mkdir()
                    return info
            return real_stat(path, *args, **kwargs)
        def racing_iterdir(path):
            if path == folder and scenario in {"directory_deleted", "directory_replaced"}:
                folder.rename(root / "moved")
                if scenario == "directory_replaced":
                    folder.write_bytes(b"replacement")
            return real_iterdir(path)
        monkeypatch.setattr(Path, "stat", racing_stat)
        monkeypatch.setattr(Path, "iterdir", racing_iterdir)
        app = FastAPI()
        app.include_router(create_core_router(project_store=db.project_store), prefix="/api/core")
        async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as client:
            response = await client.get(f"/api/core/projects/{project.id}/files", params={"path": "working"})
            if scenario in {"directory_deleted", "directory_replaced"}:
                assert response.status_code == (404 if scenario == "directory_deleted" else 400), response.text
                return
            assert response.status_code == 200, response.text
            entries = response.json()["entries"]
            names = [row["name"] for row in entries]
            assert names[:2] == ["A-dir", "report.txt"]
            assert "node_modules" not in names
            assert next(row for row in entries if row["name"] == "report.txt") == {
                "name": "report.txt", "type": "file", "size": 6, "ext": "txt",
            }
            if scenario in {"broken_link", "loop", "removed_before_stat"}:
                assert "temporary.txt" not in names
            else:
                # A listing is a snapshot: it can show the old entry if a
                # successful stat captured it before deletion/replacement,
                # but must never compose contradictory type/size fields.
                assert [row for row in entries if row["name"] == "temporary.txt"] == [
                    {"name": "temporary.txt", "type": "file", "size": 3, "ext": "txt"}
                ]
            if scenario in {"deleted", "removed_before_stat", "replaced"}:
                assert calls == [scenario], "each entry must use a single metadata snapshot"
    finally:
        await db.close()
