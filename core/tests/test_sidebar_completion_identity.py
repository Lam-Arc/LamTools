from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import update

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreThreadSnapshot, CoreThreadSnapshotTurn
from lamtools_core.app.core_session_store import CoreDbSessionStore


@pytest.mark.asyncio
async def test_sidebar_completion_identity_uses_completed_turn_not_session_update(tmp_path: Path) -> None:
    path = tmp_path / "completion.db"
    db = await open_core_app_db(path)
    try:
        async with db.session_factory() as connection:
            connection.add_all([
                CoreThreadSnapshot(thread_id="normal", snapshot_seq=0, snapshot_json={
                    "status": "completed", "session": {"title": "Before rename"},
                }),
                CoreThreadSnapshot(thread_id="inline", snapshot_seq=0, snapshot_json={
                    "status": "completed",
                    "turns": {"inline-first": {"status": "completed", "last_seq": 1}},
                    "core": {"turns": {
                        "inline-last": {"status": "done", "last_seq": 8},
                        "inline-waiting": {"status": "paused", "last_seq": 20},
                    }},
                }),
                CoreThreadSnapshotTurn(thread_id="normal", turn_id="older", seq=1, status="completed"),
                CoreThreadSnapshotTurn(thread_id="normal", turn_id="latest", seq=9, status="completed"),
                CoreThreadSnapshotTurn(thread_id="normal", turn_id="paused", seq=12, status="paused"),
            ])
            await connection.commit()
        store = CoreDbSessionStore(lambda: db)
        assert await store.list_completion_ids(["normal", "inline", "unknown"]) == {
            "normal": "latest", "inline": "inline-last",
        }

        async with db.session_factory() as connection:
            await connection.execute(update(CoreThreadSnapshot)
                .where(CoreThreadSnapshot.thread_id == "normal")
                .values(snapshot_json={"status": "completed", "session": {"title": "After rename"}},
                        snapshot_seq=90))
            await connection.commit()
        assert await store.list_completion_ids(["normal"]) == {"normal": "latest"}
    finally:
        await db.close()

    reopened = await open_core_app_db(path)
    try:
        store = CoreDbSessionStore(lambda: reopened)
        assert await store.list_completion_ids(["normal"]) == {"normal": "latest"}
        async with reopened.session_factory() as connection:
            connection.add(CoreThreadSnapshotTurn(
                thread_id="normal", turn_id="new-completion", seq=20, status="completed",
            ))
            await connection.commit()
        assert await store.list_completion_ids(["normal"]) == {"normal": "new-completion"}
    finally:
        await reopened.close()
