"""Actual Library operation catalog with native directory notifications.

No Everything and no user files; generated directories on the current OS.
"""
import asyncio
import os
import threading
import time

import pytest

from tests.test_library_fs_assets import store
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.library.everything import EverythingProvider, EverythingError, SearchSpec
from lamtools_core.library.file_changes import ChangesLost
from lamtools_core.library.file_inventory import TrackedInventory
from lamtools_core.library.operations import register_library_operations
from lamtools_core.library.service import LibraryFileService


@pytest.mark.skipif(os.name != "nt", reason="Windows notification")
@pytest.mark.asyncio
async def test_registered_search_without_everything(tmp_path, monkeypatch, store):
    root = tmp_path / "scope"
    root.mkdir()
    a, b = root / "a", root / "b"
    a.mkdir(); b.mkdir()
    for i in range(2301):
        (a / f"note-{i:04d}.txt").touch()
    db = tmp_path / "data" / "inventory.db"
    provider = EverythingProvider()
    monkeypatch.setattr(provider, "resolve_es_path", lambda: None)
    service = LibraryFileService(store, provider, inventory_path=db)
    rpc = OperationCatalog()
    register_library_operations(rpc, service=service)
    assert not db.exists()
    args = {"query": "note", "scope": str(root), "limit": 3, "resumable": True}
    try:
        first = (await rpc.execute("libraryfs.search", args)).payload
        assert first["source"] == "local" and first["index_error"] == "missing_cli"
        assert first["coverage"]["complete"] and first["snapshot_total"] == 2301
        assert first["total"] is None and first["total_exact"] is False
        assert first["cursor"].startswith("inventory:") and db.exists()
        generation = first["coverage"]["scanned_at"]
        old = a / "note-0000.txt"
        await store.update_path(str(old), favorite=True)
        moved = b / "note-moved.txt"
        old.rename(moved)
        (b / "note-new.txt").touch()
        await asyncio.sleep(.05)
        second = (await rpc.execute("libraryfs.search", {**args, "offset": 3, "cursor": first["cursor"]})).payload
        assert second["coverage"]["scanned_at"] == generation
        paths = {hit["path"] for hit in first["items"] + second["items"]}
        assert len(paths) == 6
        current = (await rpc.execute("libraryfs.search", {**args, "query": "note-moved"})).payload
        assert current["coverage"]["scanned_at"] > generation
        assert [hit["path"] for hit in current["items"]] == [str(moved)]
        assert current["items"][0]["missing"] is False
        assert current["items"][0]["asset"]["favorite"] is True
        stale = (await rpc.execute("libraryfs.search", {**args, "offset": 3, "cursor": first["cursor"]})).payload
        assert stale["error"]["code"] == "invalid_search_cursor"
    finally:
        service.inventory.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows notification")
def test_tracking_loss_and_during_scan_reconciled(tmp_path, monkeypatch):
    root = tmp_path / "scope"
    root.mkdir()
    a = root / "a"
    a.mkdir()
    (a / "old.txt").touch()
    tracked = TrackedInventory(tmp_path / "inventory.db")
    spec = SearchSpec(scope=str(root), query="*.txt")
    cancel = threading.Event()
    try:
        before = tracked.query(spec, cancel)
        assert before.snapshot_total == 1
        oldwatch = tracked._watch
        monkeypatch.setattr(oldwatch, "drain", lambda: (_ for _ in ()).throw(ChangesLost("overflow")))
        (a / "old.txt").unlink()
        (a / "new.txt").touch()
        raw_refresh = tracked._index.refresh
        def refresh(*args, **kwargs):
            page = raw_refresh(*args, **kwargs)
            (a / "during.txt").touch()
            return page
        monkeypatch.setattr(tracked._index, "refresh", refresh)
        current = tracked.query(spec, cancel)
        assert [item.name for item in current.items] == ["new.txt"]
        time.sleep(.03)
        after = tracked.query(spec, cancel)
        assert {item.name for item in after.items} == {"new.txt", "during.txt"}
        assert tracked._watch is not oldwatch and not oldwatch._file
    finally:
        tracked.close()
    (a / "offline.txt").touch()
    restarted = TrackedInventory(tracked.path)
    try:
        after_restart = restarted.query(spec, cancel)
        assert {item.name for item in after_restart.items} == {"new.txt", "during.txt", "offline.txt"}
    finally:
        restarted.close()

@pytest.mark.skipif(os.name != "nt", reason="Windows notification")
def test_real_core_http_and_lazy_inventory(tmp_path, monkeypatch, isolated_config_root):
    import json
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app

    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "projects"))
    monkeypatch.setenv("SUNDAY_LOCAL_MODELS_TOKEN", "isolated-test-only")
    monkeypatch.delenv("SUNDAY_LOCAL_MODELS_DIR", raising=False)
    (tmp_path / "projects").mkdir()
    data = tmp_path / "data"
    state = data / "plugins" / "easynet" / "data"
    state.mkdir(parents=True)
    (state / "state.json").write_text(json.dumps({
        "revision": 0, "local_enabled": False,
        "settings": {"mode": "local", "_easynet_local_enabled": False},
        "transactions": [], "downloads": [],
    }), encoding="utf8")
    root = tmp_path / "scope"
    root.mkdir()
    sub = root / "folder"
    sub.mkdir()
    old = sub / "before.txt"
    old.touch()
    monkeypatch.setattr(EverythingProvider, "resolve_es_path", lambda self: None)
    app = create_core_agent_http_app(core_db=tmp_path / "core.db",
        data_dir=data, work_root=tmp_path / "workspace")
    db = data / "library" / "inventory.db"
    with TestClient(app) as client:
        assert not db.exists()
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        def search():
            response = client.post("/api/sunday/v1/operations/libraryfs.search",
                headers=auth, json={"scope": str(root), "query": "*.txt", "resumable": True})
            assert response.status_code == 200, response.text
            return response.json()
        first = search()
        assert first["snapshot_total"] == 1 and first["items"][0]["name"] == "before.txt"
        assert db.exists()
        old.rename(sub / "after.txt")
        time.sleep(.03)
        second = search()
        assert second["snapshot_total"] == 1 and second["items"][0]["name"] == "after.txt"
        assert second["coverage"]["scanned_at"] > first["coverage"]["scanned_at"]
        assert not second["total_exact"]

@pytest.mark.skipif(os.name != "nt", reason="Windows notification")
def test_tracked_inventory_scope_cache_is_bounded(tmp_path):
    import sqlite3
    tracked = TrackedInventory(tmp_path / "inventory.db")
    cancel = threading.Event()
    generations = []
    try:
        for i in range(7):
            root = tmp_path / f"scope-{i}"
            root.mkdir()
            (root / "one.txt").touch()
            (root / "two.txt").touch()
            spec = SearchSpec(scope=str(root), limit=1)
            page = tracked.query(spec, cancel)
            generations.append((spec, page.coverage.scanned_at))
        with sqlite3.connect(tracked.path) as db:
            assert db.execute("SELECT count(*) FROM coverage").fetchone()[0] == 4
            assert db.execute("SELECT count(*) FROM files").fetchone()[0] == 8
        # A retained cursor still sees its prior generation; an evicted cursor
        # must fail explicitly, not silently switch to a new search.
        spec, stamp = generations[-2]
        assert tracked.query(spec, cancel, expected_scanned_at=stamp).snapshot_total == 2
        spec, stamp = generations[0]
        with pytest.raises(EverythingError) as exc:
            tracked.query(spec, cancel, expected_scanned_at=stamp)
        assert exc.value.code == "snapshot_changed"
    finally:
        tracked.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows notification")
@pytest.mark.asyncio
async def test_native_search_slow_io_has_bounded_wait(tmp_path, monkeypatch, store):
    from lamtools_core.library import local_search
    root = tmp_path / "scope"
    root.mkdir()
    provider = EverythingProvider()
    monkeypatch.setattr(provider, "resolve_es_path", lambda: None)
    service = LibraryFileService(store, provider, inventory_path=tmp_path / "inventory.db")
    rpc = OperationCatalog()
    register_library_operations(rpc, service=service)
    observed_cancel = threading.Event()
    def slow_query(spec, cancel, **kwargs):
        if cancel.wait(2):
            observed_cancel.set()
        raise EverythingError("cancelled", "slow test operation")
    monkeypatch.setattr(service.inventory, "query", slow_query)
    monkeypatch.setattr(local_search, "TIME_BUDGET", .05)
    monkeypatch.setattr(local_search, "scan", lambda *a, **k: pytest.fail("must not launch another scan after timeout"))
    try:
        started = time.monotonic()
        result = (await rpc.execute("libraryfs.search", {"scope": str(root), "query": "one"})).payload
        assert time.monotonic() - started < 1.4
        assert result["error"]["code"] == "local_timeout"
        assert await asyncio.to_thread(observed_cancel.wait, 1)
    finally:
        service.inventory.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows notification")
def test_real_core_native_catalog_setup_and_global_search(tmp_path, monkeypatch, isolated_config_root):
    import json
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app

    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING","0")
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT",str(tmp_path/"projects"))
    monkeypatch.delenv("SUNDAY_LOCAL_MODELS_DIR",raising=False)
    (tmp_path/"projects").mkdir()
    data=tmp_path/"data"
    state=data/"plugins"/"easynet"/"data"
    state.mkdir(parents=True)
    (state/"state.json").write_text(json.dumps({
        "revision":0,"local_enabled":False,"settings":{"mode":"local","_easynet_local_enabled":False},
        "transactions":[],"downloads":[],
    }),encoding="utf8")
    a=tmp_path/"volume-a"; a.mkdir()
    b=tmp_path/"volume-b"; b.mkdir()
    names=["alfa","bravo","charlie","delta","echo","foxtrot"]
    for i,name in enumerate(names):
        ((a if i%2==0 else b)/(name+".txt")).write_text(name,encoding="utf8")
    def forbidden(*args,**kwargs):
        pytest.fail("native catalog touched Everything")
    for name in ("status","search","refresh","start_engine","resolve_es_path"):
        monkeypatch.setattr(EverythingProvider,name,forbidden)
    # Same opt-in as a packaged Core; only discovery is redirected to isolated
    # roots. No actual user's C:/ or E:/ content is enumerated.
    monkeypatch.setenv("SUNDAY_LIBRARY_NATIVE_INDEX","1")
    monkeypatch.setattr("lamtools_core.library.progressive_inventory.fixed_local_roots",lambda:(str(a),str(b)))
    app=create_core_agent_http_app(core_db=tmp_path/"core.db",data_dir=data,
        work_root=tmp_path/"workspace")
    db=data/"library"/"catalog.db"
    with TestClient(app) as client:
        auth={"Authorization":"Bearer "+app.state.sunday_api_key.read()}
        def rpc(name,payload=None):
            response=client.post("/api/sunday/v1/operations/libraryfs."+name,headers=auth,json=payload or {})
            assert response.status_code==200,response.text
            return response.json()
        assert rpc("status")["state"]=="not_running" and not db.exists()
        assert rpc("search",{"query":"*.txt"})["error"]["code"]=="index_not_started"
        before_setup=rpc("search",{"scope":str(a),"query":"alfa.txt"})
        assert not before_setup.get("error"),before_setup
        assert [x["name"] for x in before_setup["items"]]==["alfa.txt"]
        assert not db.exists()
        assert rpc("setup")["installation"]["engine"]=="native"
        assert rpc("start_engine")["started"] and db.exists()
        end=time.monotonic()+8
        while time.monotonic()<end:
            status=rpc("status")
            if status["state"]=="ready":
                break
            time.sleep(.03)
        else:
            pytest.fail(status)
        args={"query":"*.txt","sort":"name","limit":2,"resumable":True}
        first=rpc("search",args)
        assert first["engine"]=="native" and first["total"]==6 and first["total_exact"]
        assert [x["name"] for x in first["items"]]==["alfa.txt","bravo.txt"]
        assert first["cursor"].startswith("catalog:")
        second=rpc("search",{**args,"offset":2,"cursor":first["cursor"]})
        assert [x["name"] for x in second["items"]]==["charlie.txt","delta.txt"]
        assert rpc("search",{**args,"offset":3,"cursor":first["cursor"]})["error"]["code"]=="invalid_search_cursor"
        scoped=rpc("search",{**args,"scope":str(a)})
        assert [x["name"] for x in scoped["items"]]==["alfa.txt","charlie.txt"]
        assert rpc("search",{**args,"scope":str(a),"offset":2,"cursor":scoped["cursor"]})["items"][0]["name"]=="echo.txt"
        assert rpc("asset.update",{"path":str(b/"bravo.txt"),"favorite":True})
        filtered=rpc("search",{**args,"favorite_only":True})
        assert [x["name"] for x in filtered["items"]]==["bravo.txt"]
        assert filtered["items"][0]["asset"]["favorite"] and filtered["total"]==1
        (a/"alfa.txt").rename(a/"zulu.txt")
        end=time.monotonic()+5
        while time.monotonic()<end:
            current=rpc("search",{"query":"zulu.txt"})
            if current["items"]:
                break
            time.sleep(.03)
        else:
            pytest.fail(current)
        assert rpc("search",{**args,"offset":2,"cursor":first["cursor"]})["error"]["code"]=="invalid_search_cursor"
        assert rpc("search",{"scope":str(tmp_path),"query":"foxtrot.txt"})["items"]
        assert rpc("preview",{"path":str(b/"bravo.txt")})["text"]=="bravo"
        # Existing Agent tool dispatch, not a second file capability.
        from lamtools_core.library.tools import make_library_files_handler, LIBRARY_FILES_TOOL_NAME
        from lamtools_core.tool import ToolCall
        operations=app.state.core_agent_app_state["operations"]
        async def agent_search():
            async def execute(name,payload,metadata):
                return (await operations.execute(name,payload,metadata=metadata)).payload
            return await make_library_files_handler(execute)(ToolCall(id="probe",name=LIBRARY_FILES_TOOL_NAME,
                arguments={"action":"search","query":"zulu.txt"}))
        tool_result=client.portal.call(agent_search)
        assert tool_result.status=="ok" and "zulu.txt" in tool_result.content
        assert tool_result.metadata["coverage"]["complete"]
    service=app.state.core_agent_app_state["library_file_service"]
    assert not any(c.running for c in service.catalog._snapshot().values())

    # Close/reopen without calling setup again; while disconnected, mutate the
    # generated fixture. The first search reactivates the existing catalog.
    (b/"bravo.txt").rename(b/"new-bravo.txt")
    restarted=create_core_agent_http_app(core_db=tmp_path/"core.db",data_dir=data,
        work_root=tmp_path/"workspace")
    with TestClient(restarted) as client:
        auth={"Authorization":"Bearer "+restarted.state.sunday_api_key.read()}
        end=time.monotonic()+8
        while time.monotonic()<end:
            response=client.post("/api/sunday/v1/operations/libraryfs.search",headers=auth,json={"query":"new-bravo.txt"})
            assert response.status_code==200,response.text
            result=response.json()
            if result.get("items") and result.get("coverage",{}).get("complete"):
                break
            time.sleep(.03)
        else:
            pytest.fail(result)
        assert result["items"][0]["asset"]["favorite"]


@pytest.mark.skipif(os.name != "nt", reason="Windows notification")
@pytest.mark.asyncio
async def test_native_stopped_worker_does_not_claim_indexing(tmp_path, monkeypatch, store):
    from lamtools_core.library.progressive_inventory import ProgressiveInventory
    root=tmp_path/"volume";root.mkdir(); (root/"note.txt").touch()
    actual=ProgressiveInventory._maintain
    def fail(self):
        raise RuntimeError("fixture worker failed")
    monkeypatch.setattr(ProgressiveInventory,"_maintain",fail)
    service=LibraryFileService(store,EverythingProvider(),inventory_path=tmp_path/"catalog-data"/"inventory.db",catalog_roots=(str(root),))
    try:
        await service.start_engine()
        worker=next(iter(service.catalog._snapshot().values()))
        deadline=time.monotonic()+3
        while worker.running and time.monotonic()<deadline: await asyncio.sleep(.02)
        assert not worker.running
        state=await service.status()
        assert state["state"]=="partial" and state["can_start"]
        assert state["roots"][0]["worker_running"] is False
        assert "fixture worker failed" in state["roots"][0]["failure"]
        monkeypatch.setattr(ProgressiveInventory,"_maintain",actual)
        await service.start_engine()
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            state=await service.status()
            if state["state"]=="ready": break
            await asyncio.sleep(.05)
        else: pytest.fail(state)
        assert state["roots"][0]["worker_running"] and state["roots"][0]["failure"] is None
    finally:
        service.catalog.close()

@pytest.mark.skipif(os.name != "nt", reason="Windows package")
@pytest.mark.asyncio
async def test_native_package_opt_in_preserves_legacy_asset_ledger(tmp_path, monkeypatch, store):
    import sys
    from lamtools_core.library.operations import build_library_service
    from lamtools_core.library.file_inventory import FileInventory
    from lamtools_core.library import progressive_inventory

    monkeypatch.delenv("SUNDAY_LIBRARY_NATIVE_INDEX", raising=False)
    root = tmp_path / "volume"
    root.mkdir()
    file = root / "before.txt"
    file.write_text("legacy", encoding="utf8")
    data = tmp_path / "profile"
    old_index = data / "library" / "inventory.db"
    FileInventory(old_index).refresh(str(root), threading.Event())
    old_bytes = old_index.read_bytes()
    await store.update_path(str(file), favorite=True, tags=["legacy"])
    monkeypatch.setattr(progressive_inventory, "fixed_local_roots", lambda: (str(root),))
    def forbidden(*args, **kwargs):
        pytest.fail("native package touched Everything")
    for name in ("status", "search", "refresh", "start_engine", "resolve_es_path"):
        monkeypatch.setattr(EverythingProvider, name, forbidden)

    backend = tmp_path / "installed" / "sunday-backend"
    backend.mkdir(parents=True)
    executable = backend / "sunday-core.exe"
    executable.touch()
    marker = backend / "native-library-index.enabled"
    def build():
        # Isolate the frozen-launcher simulation from unrelated app code.
        with monkeypatch.context() as frozen:
            frozen.setattr(sys, "frozen", True, raising=False)
            frozen.setattr(sys, "executable", str(executable))
            return build_library_service(session_factory=store.session_factory,
                                         data_dir=str(data))

    legacy = build()
    assert legacy.catalog_roots is None
    await legacy.close()
    marker.write_text("1\n", encoding="ascii")
    native = build()
    try:
        assert native.catalog_roots == (str(root),)
        state = await native.status()
        assert state["engine"] == "native" and state["state"] == "not_running"
        assert not native.catalog_path.exists()
        await native.install_engine()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = await native.search({"query": "before.txt", "favorite_only": True})
            if result.get("total_exact"):
                break
            await asyncio.sleep(.03)
        else:
            pytest.fail(result)
        assert result["total"] == 1 and result["items"][0]["asset"]["favorite"]
        assert result["items"][0]["asset"]["tags"] == ["legacy"]
    finally:
        await native.close()
    assert old_index.read_bytes() == old_bytes
    marker.unlink()
    rollback = build()
    assert rollback.catalog_roots is None
    await rollback.close()
    assert old_index.read_bytes() == old_bytes
