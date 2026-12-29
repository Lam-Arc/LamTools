import asyncio
import fnmatch
import threading
import os

import pytest

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.library.everything import EverythingProvider, EverythingError, SearchSpec
from lamtools_core.library.progressive_inventory import LocalCatalogs, ProgressiveInventory
from lamtools_core.library.operations import register_library_operations
from lamtools_core.library.service import LibraryFileService
from lamtools_core.app.core_db import CoreDbBase
from lamtools_core.library.store import FileAssetStore
from lamtools_core.library.file_inventory import TrackedInventory
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
import pytest_asyncio


@pytest_asyncio.fixture
async def store(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'assets.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(CoreDbBase.metadata.create_all)
    try:
        yield FileAssetStore(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


def finish(catalog, batch):
    for _ in range(10):
        state = catalog.step(threading.Event(), max_entries=batch, max_seconds=3)
        if state.finished:
            return
    pytest.fail("Catalog did not finish")


@pytest.mark.asyncio
@pytest.mark.parametrize("scoped", [False, True])
async def test_cancel_active_catalog_query_stops_sql_scan(tmp_path, monkeypatch, store, scoped):
    root = tmp_path / "root"
    root.mkdir()
    for i in range(1800):
        (root / f"note-{i:04d}.txt").touch()
    owner = LocalCatalogs(tmp_path / "index.db", [str(root)], live=False)
    catalog = ProgressiveInventory(owner.path, str(root))
    owner._catalogs[owner.roots[0]] = catalog
    service = LibraryFileService(store, EverythingProvider(), inventory_path=owner.path,
                                 catalog_roots=(str(root),))
    service.catalog = owner
    rpc = OperationCatalog()
    register_library_operations(rpc, service=service)
    entered, release = threading.Event(), threading.Event()
    calls = []
    original = fnmatch.fnmatchcase

    def observe(name, pattern):
        if name.startswith("note-"):
            calls.append(name)
            if len(calls) == 1:
                entered.set()
                assert release.wait(5)
        return original(name, pattern)

    try:
        finish(catalog, batch=1000)
        monkeypatch.setattr(fnmatch, "fnmatchcase", observe)
        args = {"query": "*.txt", "search_id": "cancel-me", "limit": 3}
        if scoped:
            args["scope"] = str(root)
        task = asyncio.create_task(rpc.execute("libraryfs.search", args))
        assert await asyncio.to_thread(entered.wait, 5)
        result = (await rpc.execute("libraryfs.search.cancel", {"search_id": "cancel-me"})).payload
        assert result["cancelled"]
        release.set()
        page = (await asyncio.wait_for(task, 5)).payload
        assert page["error"]["code"] == "cancelled"
        print(f"scoped={scoped}: observed {len(calls)} predicate calls after cancellation at first row")
        assert len(calls) < 400, f"Cancelled search still scanned {len(calls)} rows"
        monkeypatch.setattr(fnmatch, "fnmatchcase", original)
        resumed = (await rpc.execute("libraryfs.search", {**args, "search_id": "next"})).payload
        assert resumed["snapshot_total"] == 1800
        assert [item["name"] for item in resumed["items"]] == ["note-0000.txt", "note-0001.txt", "note-0002.txt"]
    finally:
        release.set()
        await service.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows native directory watch")
def test_tracked_cursor_cancellation_releases_reader(tmp_path, monkeypatch):
    root = tmp_path / "tracked"
    root.mkdir()
    for i in range(1800):
        (root / f"note-{i:04d}.txt").touch()
    tracked = TrackedInventory(tmp_path / "tracked.db")
    spec = SearchSpec(scope=str(root), query="*.txt", limit=3)
    cancel = threading.Event()
    calls = 0
    original = fnmatch.fnmatchcase

    def observe(name, pattern):
        nonlocal calls
        if name.startswith("note-"):
            calls += 1
            cancel.set()
        return original(name, pattern)

    try:
        before = tracked.query(spec, threading.Event())
        monkeypatch.setattr(fnmatch, "fnmatchcase", observe)
        with pytest.raises(EverythingError) as exc:
            tracked.query(spec, cancel, expected_scanned_at=before.coverage.scanned_at)
        assert exc.value.code == "cancelled"
        print(f"tracked: observed {calls} predicate calls after cancellation")
        assert calls < 400
        monkeypatch.setattr(fnmatch, "fnmatchcase", original)
        after = tracked.query(spec, threading.Event(), expected_scanned_at=before.coverage.scanned_at)
        assert after == before
    finally:
        tracked.close()
