import asyncio

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.http import create_core_router
from lamtools_core.session import SessionRecord


@pytest.mark.asyncio
@pytest.mark.parametrize("late_patch,early_patch", [
    ({"favorite": True}, {"runtime_preferences": {"permission_preset": "auto"}}),
    ({"runtime_preferences": {"permission_preset": "auto"}}, {"favorite": True}),
    ({"composer_state": {"active_mode": "work"}}, {"runtime_preferences": {"permission_preset": "auto"}}),
    ({"runtime_preferences": {"permission_preset": "auto"}}, {"composer_state": {"active_mode": "work"}}),
])
async def test_concurrent_rest_metadata_updates_keep_independent_changes(
    tmp_path, monkeypatch, late_patch, early_patch
):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        store = CoreDbSessionStore(lambda: db)
        await store.create(SessionRecord(
            id="qa", member_id="core", title="Original", status="idle",
            metadata={"favorite": False, "composer_state": {"active_mode": "auto"}, "runtime_preferences": {
                "base_tier": "read_only",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "ask",
            }},
        ))
        entered, release = asyncio.Event(), asyncio.Event()
        original_patch = store.patch
        first = True

        async def gate(session_id, **kwargs):
            nonlocal first
            if first:
                first = False
                entered.set()
                await release.wait()
            return await original_patch(session_id, **kwargs)

        monkeypatch.setattr(store, "patch", gate)
        app = FastAPI()
        app.include_router(create_core_router(session_store=store))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            late = asyncio.create_task(client.patch("/sessions/qa", json={"metadata": late_patch}))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                early = await client.patch("/sessions/qa", json={"metadata": early_patch})
                assert early.status_code == 200, early.text
            finally:
                release.set()
                result = await late
            assert result.status_code == 200, result.text
            current = await client.get("/sessions/qa")
            metadata = current.json()["metadata"]
            if "favorite" in late_patch or "favorite" in early_patch:
                assert metadata["favorite"] is True
            else:
                assert metadata["composer_state"]["active_mode"] == "work"
            assert metadata["runtime_preferences"]["permission_preset"] == "auto"
            assert metadata["runtime_preferences"]["base_tier"] == "read_only"
            assert metadata["runtime_preferences"]["base_allow_access_outside_workdir"] is False
    finally:
        await db.close()

@pytest.mark.asyncio
async def test_rest_patch_preserves_project_ownership_and_permission_base(tmp_path):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        store = CoreDbSessionStore(lambda: db)
        await store.create(SessionRecord(
            id="qa", member_id="core", title="Original", status="idle",
            metadata={"work_root": str(tmp_path), "runtime_preferences": {
                "base_tier": "read_only",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "ask",
            }},
        ))
        app = FastAPI()
        app.include_router(create_core_router(session_store=store))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            result = await client.patch("/sessions/qa", json={"metadata": {
                "work_root": str(tmp_path / "other"), "runtime_preferences": {
                    "base_tier": "full_edit", "base_allow_access_outside_workdir": True,
                    "permission_preset": "auto",
                },
            }})
            assert result.status_code == 200, result.text
            meta = result.json()["metadata"]
            assert meta["work_root"] == str(tmp_path)
            assert meta["runtime_preferences"] == {
                "base_tier": "read_only", "base_allow_access_outside_workdir": False,
                "permission_preset": "auto",
            }
            invalid = await client.patch("/sessions/qa", json={"metadata": {
                "runtime_preferences": {"permission_preset": "invalid"},
            }})
            assert invalid.status_code == 422, invalid.text
            assert (await client.get("/sessions/qa")).json()["metadata"] == meta
    finally:
        await db.close()
