from pathlib import Path
from unittest.mock import patch

import pytest

from lamtools_core.app.core_db import CoreThreadSnapshot, open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.session import SessionRecord


@pytest.mark.asyncio
@pytest.mark.parametrize("custom_visibility", [False, True])
@pytest.mark.parametrize("method", ["patch", "update", "rename"])
async def test_legacy_metadata_write_keeps_existing_ask_default(tmp_path: Path, method: str, custom_visibility: bool):
    db = await open_core_app_db(tmp_path / "core.db")
    visibility = (lambda _id, _meta: True) if custom_visibility else None
    store = CoreDbSessionStore(lambda: db, session_visible=visibility)
    try:
        await store.create(SessionRecord(id="legacy", member_id="core", title="Legacy", status="idle"))
        async with db.session_factory() as conn:
            row = await conn.get(CoreThreadSnapshot, "legacy")
            state = dict(row.snapshot_json)
            session = dict(state["session"])
            session["metadata"] = {"source": "legacy"}
            state["session"] = session
            row.snapshot_json = state
            await conn.commit()
        with patch("lamtools_core.config.settings_store.get_setting", return_value={}):
            assert (await store.get("legacy")).metadata["runtime_preferences"]["permission_preset"] == "ask"
            if method == "patch":
                await store.patch("legacy", metadata={"source": "edited"})
            elif method == "update":
                record = await store.get_readonly("legacy")
                record.metadata = {"source": "edited"}
                await store.update(record)
            else:
                await store.patch("legacy", title="Renamed")
                assert store.runtime_preferences("legacy")["permission_preset"] == "ask"
                assert (await store.get_readonly("legacy")).title == "Renamed"
                return
            saved = await store.get_readonly("legacy")
            assert saved.metadata["runtime_preferences"]["permission_preset"] == "ask"
            assert saved.metadata["source"] == "edited"
            assert store.runtime_preferences("legacy")["permission_preset"] == "ask"
    finally:
        await db.close()
