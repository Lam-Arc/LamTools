import json
import os
from pathlib import Path
import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.rust_db import get_rust_db
from lamtools_core.plugin_system import PluginHost
from lamtools_core.plugin_system.session_visibility import PluginSessionVisibility
from lamtools_core.session import SessionRecord

@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["enabled", "disabled_legacy", "ordinary"])
async def test_pin_receipt_respects_current_plugin_visibility(tmp_path: Path, monkeypatch, case):
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "home"))
    plugins = tmp_path / "plugins"
    p = plugins / "test-plugin"
    p.mkdir(parents=True)
    (p / "plugin.json").write_text(json.dumps({"name": "test-plugin", "version": "1", "session": {"legacyPrefixes": ["legacy_"]}}))
    host = PluginHost(roots=[plugins], state_path=tmp_path / "plugin-system.jsonc")
    host.enable("test-plugin")
    visibility = PluginSessionVisibility(host=host)
    assert visibility("owned", {"owner_plugin":"test-plugin"})
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
            assert get_rust_db(db.session_factory).is_active
        sessions = CoreDbSessionStore(lambda: db, session_visible=visibility)
        store = db.project_store
        store.set_session_visibility(visibility)
        project, _ = await store.create(tmp_path / "project")
        for sid, meta in [("ordinary", {}), ("owned", {"owner_plugin":"test-plugin"}), ("legacy_item", {})]:
            await sessions.create(SessionRecord(id=sid, member_id="core", title=sid, status="idle", metadata={"work_root":project.work_root, **meta}))
        if case == "enabled":
            assert await store.pin_session(project.id, "owned") == ["owned"]
            assert await store.pinned_session_ids(project.id) == ["owned"]
            assert await store.pin_session(project.id, "ordinary") == ["ordinary", "owned"]
            assert await store.unpin_session(project.id, "ordinary") == ["owned"]
        elif case == "disabled_legacy":
            assert await store.pin_session(project.id, "legacy_item") == ["legacy_item"]
            host.disable("test-plugin")
            assert not visibility("legacy_item", {})
            # Mutation receipt is produced by Python on both backends.
            assert await store.pin_session(project.id, "ordinary") == ["ordinary"]
            assert await store.pinned_session_ids(project.id) == ["ordinary"]
            assert await store.unpin_session(project.id, "ordinary") == []
            host.enable("test-plugin")
            assert await store.pinned_session_ids(project.id) == ["legacy_item"]
        else:
            assert await store.pin_session(project.id, "ordinary") == ["ordinary"]
            assert await store.pinned_session_ids(project.id) == ["ordinary"]
            assert await store.unpin_session(project.id, "ordinary") == []
    finally:
        await db.close()
