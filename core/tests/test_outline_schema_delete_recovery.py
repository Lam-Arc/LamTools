"""Current-version databases must get every table needed by subagent deletion."""
import sqlite3

import pytest
from sqlalchemy import text

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CORE_SCHEMA_VERSION
from lamtools_core.sub_agent_supervisor import SubAgentSupervisor
from test_sub_agent_supervisor import FakeRunner, seed_model, _seed_session_family


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_outline", [False, True])
async def test_delete_subagent_after_current_schema_restart(tmp_path, monkeypatch, missing_outline):
    # The Python path must work independently of the optional Rust library.
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    seed_model(tmp_path)
    path = tmp_path / "core.db"
    first = await open_core_app_db(path)
    await first.close()
    with sqlite3.connect(path) as raw:
        assert raw.execute("SELECT value FROM core_db_metadata WHERE key='schema_version'").fetchone()[0] == str(CORE_SCHEMA_VERSION)
        if missing_outline:
            raw.execute("DROP TABLE core_thread_outlines")
        else:
            raw.execute("INSERT INTO core_thread_outlines VALUES ('parent', 100, 1, 1, '{}', 0)")

    db = await open_core_app_db(path)
    try:
        runner = FakeRunner(tmp_path)
        runner.state_store = db.runtime_state_store
        sup = SubAgentSupervisor(parent_thread_id="parent", runner=runner, database_path=tmp_path / "state.sqlite3")
        for name in ("worker", "other"):
            await sup.create(type="execute", name=name, model="test-model", reasoning_level="high")
            await _seed_session_family(db, session_id=f"parent:sub:{name}", history=1)
        # Exercise the real user-visible delete operation, before any outline
        # generation could incidentally create the missing table.
        receipt = await sup.delete_operation(name="worker")
        assert receipt["freed_sub_session"] is True
        assert sup._load("worker") is None
        assert sup._load("other") is not None
        async with db.session_factory() as session:
            assert (await session.execute(text(
                "SELECT thread_id FROM core_runtime_sessions ORDER BY thread_id"
            ))).scalars().all() == ["parent:sub:other"]
            assert (await session.execute(text(
                "SELECT thread_id FROM core_thread_outlines ORDER BY thread_id"
            ))).scalars().all() == ([] if missing_outline else ["parent"])
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_outline_cascade_preserves_unrelated_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    seed_model(tmp_path)
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        runner = FakeRunner(tmp_path)
        runner.state_store = db.runtime_state_store
        sup = SubAgentSupervisor(parent_thread_id="parent", runner=runner, database_path=tmp_path / "state.sqlite3")
        for name in ("worker", "other"):
            await sup.create(type="execute", name=name, model="test-model", reasoning_level="high")
            await _seed_session_family(db, session_id=f"parent:sub:{name}", history=1)
        async with db.session_factory() as session:
            for thread in ("parent", "parent:sub:worker", "parent:sub:other"):
                for limit in (100, 200):
                    await session.execute(text("INSERT INTO core_thread_outlines VALUES (:thread, :limit, 1, 1, '{}', 0)"), {"thread": thread, "limit": limit})
            await session.commit()
        await sup.delete_operation(name="worker")
        async with db.session_factory() as session:
            assert (await session.execute(text(
                "SELECT thread_id, char_limit FROM core_thread_outlines ORDER BY thread_id, char_limit"
            ))).all() == [("parent", 100), ("parent", 200), ("parent:sub:other", 100), ("parent:sub:other", 200)]
    finally:
        await db.close()
