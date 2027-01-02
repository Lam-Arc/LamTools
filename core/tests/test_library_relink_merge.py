"""Regression: explicit relinking to an already managed file is atomic."""
import pytest
from sqlalchemy import select

from lamtools_core.app.core_db import CoreFileCollectionItem
from lamtools_core.library.service import LibraryFileService
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from lamtools_core.app.core_db import CoreDbBase
from lamtools_core.library.store import FileAssetStore


@pytest.fixture
async def store(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'library.db'}")
    try:
        async with engine.begin() as db:
            await db.run_sync(CoreDbBase.metadata.create_all)
        yield FileAssetStore(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_relink_merge_keeps_metadata_and_all_collections(store, tmp_path):
    old = tmp_path / "old.txt"
    new = tmp_path / "new.txt"
    old.write_text("same file", encoding="utf-8")
    first = await store.update_path(str(old), favorite=True, tags=["first"], note="original note")
    old.rename(new)
    # A weak-path identity is the documented fallback when a durable file ID
    # cannot be obtained. The new path can already have its own asset record.
    second = await store.update_path(str(new), rating=5, tags=["second"])
    if first["asset_id"] == second["asset_id"]:
        pytest.skip("filesystem returned stable identity, no weak-path duplicate")
    common = await store.create_collection("Both")
    source_only = await store.create_collection("Original")
    target_only = await store.create_collection("New location")
    for col, ids in ((common, [first["asset_id"], second["asset_id"]]),
                     (source_only, [first["asset_id"]]),
                     (target_only, [second["asset_id"]])):
        await store.add_to_collection(col["collection_id"], ids)
    service = LibraryFileService(store, None)
    result = (await service.asset_relink(first["asset_id"], str(new)))["asset"]
    assert result["asset_id"] == first["asset_id"]
    assert result["favorite"] and result["rating"] == 5
    assert result["tags"] == ["first", "second"] and result["note"] == "original note"
    assert result["path"] == str(new) and not result["missing"]
    assert new.read_text(encoding="utf-8") == "same file" and not old.exists()
    assert [row.asset_id for row in await store.list_all()] == [first["asset_id"]]
    for col in (common, source_only, target_only):
        assert [row.asset_id for row in await store.collection_assets(col["collection_id"])] == [first["asset_id"]]
    async with store.session_factory() as db:
        rows = (await db.execute(select(CoreFileCollectionItem))).scalars().all()
        assert len(rows) == 3 and {row.asset_id for row in rows} == {first["asset_id"]}


@pytest.mark.asyncio
async def test_normal_relink_does_not_duplicate_membership(store, tmp_path):
    old = tmp_path / "old.txt"
    new = tmp_path / "new.txt"
    old.write_text("original", encoding="utf-8")
    first = await store.update_path(str(old), favorite=True)
    col = await store.create_collection("Saved")
    await store.add_to_collection(col["collection_id"], [first["asset_id"]])
    old.rename(new)
    service = LibraryFileService(store, None)
    for _ in range(2):
        record = (await service.asset_relink(first["asset_id"], str(new)))["asset"]
        assert record["path"] == str(new) and record["favorite"]
    assert [row.asset_id for row in await store.collection_assets(col["collection_id"])] == [first["asset_id"]]


@pytest.mark.asyncio
async def test_relink_merge_rolls_back_membership_and_duplicate_on_late_sqlite_failure(store, tmp_path):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    old = tmp_path / "old.txt"
    new = tmp_path / "new.txt"
    old.write_text("same", encoding="utf-8")
    first = await store.update_path(str(old), favorite=True)
    old.rename(new)
    second = await store.update_path(str(new), rating=4)
    if first["asset_id"] == second["asset_id"]:
        pytest.skip("filesystem returned stable identity, no weak-path duplicate")
    col = await store.create_collection("Saved")
    await store.add_to_collection(col["collection_id"], [second["asset_id"]])
    # Simulate failure after the duplicate was deleted and membership transferred,
    # but before the surviving record receives its new identity.
    async with store.session_factory() as db:
        await db.execute(text("""
          CREATE TRIGGER fail_relink BEFORE UPDATE OF identity_key ON core_file_assets
          WHEN NEW.identity_key != OLD.identity_key
          BEGIN SELECT RAISE(ABORT, 'test write failure'); END
        """))
        await db.commit()
    with pytest.raises(IntegrityError):
        await LibraryFileService(store, None).asset_relink(first["asset_id"], str(new))
    rows = {row.asset_id: row for row in await store.list_all()}
    assert set(rows) == {first["asset_id"], second["asset_id"]}
    assert rows[first["asset_id"]].path == str(old) and rows[first["asset_id"]].favorite
    assert rows[second["asset_id"]].path == str(new) and rows[second["asset_id"]].rating == 4
    assert [row.asset_id for row in await store.collection_assets(col["collection_id"])] == [second["asset_id"]]
    assert new.read_text(encoding="utf-8") == "same"


def test_relink_and_collection_round_trip_via_actual_app_rpc(tmp_path):
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app
    from tests.test_core_http_agent_app import _initialize_websocket, _receive_rpc_response
    old, new = tmp_path / "old.txt", tmp_path / "new.txt"
    old.write_text("same", encoding="utf-8")
    app = create_core_agent_http_app(
        core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=tmp_path,
    )
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as ws:
        _initialize_websocket(ws)
        seq = 2
        def send(method, params):
            nonlocal seq
            seq += 1
            ws.send_json({"id": seq, "method": method, "params": params})
            return _receive_rpc_response(ws, seq)
        old_record = send("libraryfs.asset.update", {"path": str(old), "favorite": True})["result"]["asset"]
        old.rename(new)
        new_record = send("libraryfs.asset.update", {"path": str(new), "rating": 5})["result"]["asset"]
        if old_record["asset_id"] == new_record["asset_id"]:
            pytest.skip("filesystem returned stable identity")
        cid = send("libraryfs.collection.create", {"name": "Saved"})["result"]["collection"]["collection_id"]
        assert send("libraryfs.collection.add", {"collection_id": cid, "paths": [str(new)]})["result"]["added"] == 1
        reply = send("libraryfs.asset.relink", {"asset_id": old_record["asset_id"], "path": str(new)})
        assert "error" not in reply, reply
        merged = reply["result"]["asset"]
        assert merged["asset_id"] == old_record["asset_id"] and merged["favorite"] and merged["rating"] == 5
        items = send("libraryfs.collection.items", {"collection_id": cid})["result"]
        assert items["total"] == 1 and items["items"][0]["path"] == str(new)
        assert send("libraryfs.asset.get", {"path": str(new)})["result"]["asset"]["asset_id"] == old_record["asset_id"]
