from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.http_agent_app import _register_core_session_operations
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.http import create_core_router
from lamtools_core.session import SessionRecord


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["running", "rename", "none"])
async def test_rest_delete_revalidates_session(tmp_path: Path, monkeypatch, change):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        store = CoreDbSessionStore(lambda: db)
        await store.create(SessionRecord(id="qa-session", member_id="core", title="Original", status="idle"))
        original_delete = store.delete

        async def delete_after_change(session_id, **kwargs):
            if change == "running":
                await store.patch(session_id, status="running")
            if change == "rename":
                await store.patch(session_id, title="Renamed")
            return await original_delete(session_id, **kwargs)

        monkeypatch.setattr(store, "delete", delete_after_change)
        app = FastAPI()
        app.include_router(create_core_router(session_store=store))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            result = await c.delete("/sessions/qa-session")
        record = await store.get("qa-session")
        if change == "none":
            assert result.status_code == 204
            assert record is None
        else:
            assert result.status_code == 409, result.text
            assert record is not None
            assert (record.status, record.title) == (("running", "Original") if change == "running" else ("idle", "Renamed"))
    finally:
        await db.engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["running", "waiting", "interrupting", "missing", "idle"])
async def test_rpc_delete_matches_session_ui(tmp_path: Path, monkeypatch, status):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        store = CoreDbSessionStore(lambda: db)
        if status != "missing":
            await store.create(SessionRecord(id="qa-session", member_id="core", title="Original", status=status))
        shutdown = AsyncMock()
        monkeypatch.setattr("lamtools_core.sub_agent_supervisor.shutdown_parent_sub_agents", shutdown)
        cleanup = Mock()
        registry = SimpleNamespace(cleanup_session=cleanup)
        catalog = OperationCatalog()
        _register_core_session_operations(catalog, session_store=store, background_process_registry=registry)
        result = await catalog.execute("session.delete", {"session_id": "qa-session"})
        record = await store.get("qa-session")
        if status == "idle":
            assert result.status == "ok"
            assert record is None
            shutdown.assert_awaited_once_with("qa-session")
            cleanup.assert_called_once_with("qa-session", force=True)
        else:
            assert result.status == "error", result.payload
            assert (record is None) == (status == "missing")
            shutdown.assert_not_awaited()
            cleanup.assert_not_called()
    finally:
        await db.engine.dispose()

@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["running", "rename", "gone"])
async def test_rpc_delete_does_not_claim_success_on_conflict(tmp_path: Path, monkeypatch, change):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        store = CoreDbSessionStore(lambda: db)
        await store.create(SessionRecord(id="qa-session", member_id="core", title="Original", status="idle"))
        original_delete = store.delete

        async def delete_after_change(session_id, **kwargs):
            if change == "running":
                await store.patch(session_id, status="running")
            elif change == "rename":
                await store.patch(session_id, title="Renamed")
            else:
                await original_delete(session_id)
            return await original_delete(session_id, **kwargs)

        monkeypatch.setattr(store, "delete", delete_after_change)
        monkeypatch.setattr("lamtools_core.sub_agent_supervisor.shutdown_parent_sub_agents", AsyncMock())
        cleanup = Mock()
        catalog = OperationCatalog()
        _register_core_session_operations(catalog, session_store=store,
                                          background_process_registry=SimpleNamespace(cleanup_session=cleanup))
        result = await catalog.execute("session.delete", {"session_id": "qa-session"})
        assert result.status == "error", result.payload
        cleanup.assert_not_called()
        record = await store.get("qa-session")
        if change == "gone":
            assert record is None
        else:
            assert record is not None
            assert (record.status, record.title) == (("running", "Original") if change == "running" else ("idle", "Renamed"))
    finally:
        await db.engine.dispose()
