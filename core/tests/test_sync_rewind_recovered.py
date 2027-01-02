import os
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.live.threads import handle_sync_start_operation

@pytest.mark.asyncio
@pytest.mark.parametrize("empty", [True, False])
async def test_restored_database_requires_snapshot(tmp_path: Path, empty: bool):
    path = tmp_path / "core.db"
    backup = tmp_path / "backup.db"
    db = await open_core_app_db(path, workspace_id="rewind")
    if not empty:
        await db.project_store.create_with_initial_session(tmp_path / "old", name="Old project")
    old_cursor = await db.sync_journal.current_cursor()
    await db.close()
    copyfile(path, backup)
    db = await open_core_app_db(path, workspace_id="rewind")
    try:
        await db.project_store.create_with_initial_session(tmp_path / "new", name="New project")
        client_cursor = await db.sync_journal.current_cursor()
        assert client_cursor > old_cursor
    finally:
        await db.close()
    copyfile(backup, path)
    db = await open_core_app_db(path, workspace_id="rewind")
    if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
        assert db.sync_journal._active_rust_db() is not None
    ctx = SimpleNamespace(host=SimpleNamespace(sync_journal=db.sync_journal))
    async def sync(cursor):
        return (await handle_sync_start_operation(request_id=1, params={"cursor":cursor}, context=ctx)).response["result"]
    try:
        stale = await sync(client_cursor)
        assert stale["ok"] is False and stale["error"] == "SYNC_CURSOR_EXPIRED", stale
        assert stale["cursor"] == old_cursor
        snap = await sync(None)
        assert snap["mode"] == "snapshot" and snap["cursor"] == old_cursor
        assert [p["name"] for p in snap["projects"]] == ([] if empty else ["Old project"])
        current = await sync(old_cursor)
        assert current["ok"] is True and current["mode"] == "delta" and current["changes"] == []
    finally:
        await db.close()
