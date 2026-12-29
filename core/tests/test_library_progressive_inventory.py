import os
import sqlite3
import threading

import pytest

from lamtools_core.library.everything import EverythingError, SearchSpec, EverythingProvider
from lamtools_core.library.progressive_inventory import ProgressiveInventory
from lamtools_core.library import local_search
from tests.test_library_fs_assets import store


def finish(catalog, batch=13):
    for _ in range(1000):
        state = catalog.step(threading.Event(), max_entries=batch, max_seconds=3)
        if state.finished:
            return state
    pytest.fail("traversal failed to converge")


def test_large_directory_pause_resume_and_query_scope(tmp_path, monkeypatch):
    root = tmp_path / "root"
    sub = root / "sub"
    sibling = root / "sub-extra"
    sub.mkdir(parents=True); sibling.mkdir()
    for i in range(123):
        (root / f"root-{i:04}.txt").touch()
    for i in range(77):
        (sub / f"note-{i:04}.txt").write_bytes(b"x" * (i+1))
    (sibling / "note-extra.txt").touch()
    catalog = ProgressiveInventory(tmp_path / "index.db", str(root))
    opens = []
    original = os.scandir
    def observe(path):
        opens.append(str(path))
        return original(path)
    monkeypatch.setattr(os, "scandir", observe)
    try:
        first = catalog.step(threading.Event(), max_entries=5)
        assert first.coverage.count > 0 and not first.finished and not first.coverage.complete
        cancel = threading.Event(); cancel.set()
        assert catalog.step(cancel) == first
        partial = catalog.query(SearchSpec(scope=str(root), limit=500), threading.Event())
        assert partial.snapshot_total == first.coverage.count
        state = finish(catalog)
        assert state.coverage.complete and state.coverage.count == 203
        assert opens.count(str(root)) == 1 and opens.count(str(sub)) == 1
        spec = SearchSpec(scope=str(sub), query="note", limit=500, sort="size", descending=True)
        direct = local_search.scan(spec, threading.Event()).hits
        assert catalog.query(spec, threading.Event()).items == direct
        assert catalog.query(spec, threading.Event()).snapshot_total == 77
        # Scope filters do not duplicate any stored rows.
        with sqlite3.connect(catalog.path) as db:
            assert db.execute("SELECT count(*) FROM files").fetchone()[0] == 203
        with pytest.raises(EverythingError) as exc:
            catalog.query(SearchSpec(scope=str(root)), threading.Event(),
                          expected_scanned_at=first.coverage.scanned_at)
        assert exc.value.code == "snapshot_changed"
    finally:
        catalog.close()


def test_restart_reconciles_offline_changes_with_old_snapshot_available(tmp_path, monkeypatch):
    root = tmp_path / "root"
    sub = root / "sub"
    sub.mkdir(parents=True)
    for i in range(90):
        (sub / f"note-{i:03}.txt").touch()
    path = tmp_path / "index.db"
    catalog = ProgressiveInventory(path, str(root))
    first = catalog.step(threading.Event(), max_entries=24)
    assert not first.finished and first.coverage.count > 10
    assert catalog._folder == str(sub)
    catalog.close()
    # Already-inspected files may change while the process is absent.
    (sub / "note-000.txt").unlink()
    (sub / "note-001.txt").rename(root / "relocated note.txt")
    (root / "new while offline.txt").write_bytes(b"new")
    (sub / "note-002.txt").write_bytes(b"changed size")
    opens = []
    original = os.scandir
    def observe(path):
        opens.append(str(path))
        return original(path)
    monkeypatch.setattr(os, "scandir", observe)
    reopened = ProgressiveInventory(path, str(root))
    try:
        assert reopened.progress().coverage.count == first.coverage.count
        assert reopened.progress().stale
        state = finish(reopened)
        assert state.finished and state.coverage.complete and not state.stale
        assert state.coverage.count == 91
        assert opens == [str(root),str(sub)]
        page = reopened.query(SearchSpec(scope=str(root), limit=500), threading.Event())
        assert page.snapshot_total == 91
        hits = {hit.name: hit for hit in page.items}
        assert "note-000.txt" not in hits and "note-001.txt" not in hits
        assert "relocated note.txt" in hits and "new while offline.txt" in hits
        assert hits["note-002.txt"].size == len(b"changed size")
    finally:
        reopened.close()


def test_self_database_excluded_and_replaced_root_invalidates(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "data.txt").touch()
    catalog = ProgressiveInventory(root / "index.db", str(root))
    try:
        state = finish(catalog)
        assert state.coverage.complete and state.coverage.count == 1
        assert catalog.query(SearchSpec(scope=str(root)), threading.Event()).items[0].name == "data.txt"
        # Identity replacement tested with the DB outside the root separately.
    finally:
        catalog.close()
    other = tmp_path / "other"
    other.mkdir()
    (other / "before.txt").touch()
    catalog = ProgressiveInventory(tmp_path / "outside.db", str(other))
    try:
        finish(catalog)
        other.rename(tmp_path / "old-other")
        other.mkdir()
        (other / "after.txt").touch()
        with pytest.raises(EverythingError) as exc:
            catalog.query(SearchSpec(scope=str(other)), threading.Event())
        assert exc.value.code == "refresh_required"
        state = finish(catalog)
        assert state.coverage.complete and state.coverage.count == 1
        assert catalog.query(SearchSpec(scope=str(other)), threading.Event()).items[0].name == "after.txt"
    finally:
        catalog.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows actual Library route")
@pytest.mark.asyncio
async def test_registered_library_reads_progressive_catalog(tmp_path, monkeypatch, store):
    from lamtools_core.app.operation_catalog import OperationCatalog
    from lamtools_core.library.operations import register_library_operations
    from lamtools_core.library.service import LibraryFileService
    root = tmp_path / "root"
    root.mkdir()
    for i in range(52):
        (root / f"note-{i:03}.txt").touch()
    provider = EverythingProvider()
    monkeypatch.setattr(provider, "resolve_es_path", lambda: None)
    path = tmp_path / "progressive.db"
    service = LibraryFileService(store, provider, inventory_path=path)
    # Inject the new catalog through the existing service interface. This
    # does not enable volume discovery or auto-start a production scan.
    service.inventory = catalog = ProgressiveInventory(path, str(root))
    rpc = OperationCatalog()
    register_library_operations(rpc, service=service)
    args = {"query":"note","scope":str(root),"limit":3,"resumable":True}
    try:
        catalog.step(threading.Event(), max_entries=12)
        first = (await rpc.execute("libraryfs.search",args)).payload
        assert first["snapshot_total"] == 11 and not first["coverage"]["complete"]
        assert first["cursor"].startswith("inventory:")
        finish(catalog)
        now = (await rpc.execute("libraryfs.search",args)).payload
        assert now["snapshot_total"] == 52 and now["coverage"]["complete"]
        stale = (await rpc.execute("libraryfs.search",{**args,"offset":3,"cursor":first["cursor"]})).payload
        assert stale["error"]["code"] == "invalid_search_cursor"
        catalog.close()
        (root / "note-000.txt").unlink()
        (root / "note-001.txt").rename(root / "note-renamed.txt")
        (root / "note-new.txt").write_bytes(b"new")
        service.inventory = catalog = ProgressiveInventory(path,str(root))
        historical = (await rpc.execute("libraryfs.search",args)).payload
        assert historical["coverage"]["stale"] and not historical["coverage"]["complete"]
        assert historical["snapshot_total"] == 52 and historical["total_exact"] is False
        assert next(x for x in historical["items"] if x["name"] == "note-000.txt")["missing"]
        finish(catalog)
        current = (await rpc.execute("libraryfs.search",{**args,"limit":100})).payload
        names = {item["name"] for item in current["items"]}
        assert current["coverage"]["complete"] and not current["coverage"]["stale"]
        assert current["snapshot_total"] == 52
        assert {"note-renamed.txt","note-new.txt"} <= names
        assert not {"note-000.txt","note-001.txt"} & names
        assert not any(item["missing"] for item in current["items"])
    finally:
        catalog.close()


def test_background_pause_search_and_resume(tmp_path, monkeypatch):
    import time
    root = tmp_path / "root"
    root.mkdir()
    for i in range(120):
        (root / f"note-{i:03}.txt").touch()
    catalog = ProgressiveInventory(tmp_path / "index.db",str(root))
    original = catalog.step
    entered, release = threading.Event(), threading.Event()
    def slow_step(cancel, **kwargs):
        result = original(cancel, max_entries=12, max_seconds=1)
        entered.set()
        assert release.wait(5)
        return result
    monkeypatch.setattr(catalog,"step",slow_step)
    try:
        assert not catalog.running
        assert catalog.start()
        assert entered.wait(3)
        assert not catalog.start()
        started = time.monotonic()
        page = catalog.query(SearchSpec(scope=str(root)),threading.Event())
        assert time.monotonic() - started < .5
        assert page.snapshot_total > 0 and page.pending_directories
        assert not catalog.pause(timeout=.01)
        release.set()
        assert catalog.pause(timeout=3)
        before = catalog.progress()
        assert not before.finished and not catalog.running
        monkeypatch.setattr(catalog,"step",original)
        assert catalog.start()
        deadline = time.monotonic() + 5
        while catalog.running and time.monotonic() < deadline:
            time.sleep(.02)
        assert not catalog.running and catalog.failure is None
        assert catalog.progress().coverage.complete and catalog.progress().coverage.count == 120
    finally:
        release.set()
        catalog.close()


def test_inaccessible_folder_does_not_block_other_results(tmp_path, monkeypatch):
    root = tmp_path / "root"
    bad = root / "forbidden"
    bad.mkdir(parents=True)
    (bad / "hidden.txt").touch()
    (root / "visible.txt").touch()
    real = os.scandir
    def scan(folder):
        if str(folder) == str(bad):
            raise PermissionError("simulated access denied")
        return real(folder)
    monkeypatch.setattr(os,"scandir",scan)
    catalog = ProgressiveInventory(tmp_path / "index.db", str(root))
    try:
        state = finish(catalog)
        assert state.finished and not state.coverage.complete and state.coverage.skipped == 1
        page = catalog.query(SearchSpec(scope=str(root)),threading.Event())
        assert {hit.name for hit in page.items} == {"visible.txt","forbidden"}
        assert page.pending_directories == 0 and not page.stale
    finally:
        catalog.close()


def test_reader_sees_previous_commit_during_batch(tmp_path, monkeypatch):
    from lamtools_core.library import progressive_inventory as module
    root = tmp_path / "root"
    root.mkdir()
    for i in range(80):
        (root / f"note-{i:03}.txt").touch()
    catalog = ProgressiveInventory(tmp_path / "index.db",str(root))
    first = catalog.step(threading.Event(), max_entries=7)
    entered, release = threading.Event(),threading.Event()
    raw = module.metadata_row
    def block(*args):
        entered.set()
        assert release.wait(5)
        return raw(*args)
    monkeypatch.setattr(module,"metadata_row",block)
    try:
        assert catalog.start()
        assert entered.wait(3)
        snap = catalog.query(SearchSpec(scope=str(root)),threading.Event())
        assert snap.coverage == first.coverage
        assert snap.snapshot_total == first.coverage.count
        assert not catalog.pause(.01)
        release.set()
        assert catalog.pause(3)
        assert catalog.progress().coverage.count > first.coverage.count
    finally:
        release.set()
        catalog.close()


def test_batch_rollback_replays_uncommitted_iterator(tmp_path, monkeypatch):
    from lamtools_core.library import progressive_inventory as module
    root = tmp_path / "root"
    root.mkdir()
    for i in range(55):
        (root / f"note-{i:03}.txt").touch()
    catalog = ProgressiveInventory(tmp_path / "index.db",str(root))
    first = catalog.step(threading.Event(), max_entries=10)
    raw = module.metadata_row
    n = 0
    def fail(*args):
        nonlocal n
        n += 1
        if n == 5: raise RuntimeError("simulated storage failure")
        return raw(*args)
    monkeypatch.setattr(module,"metadata_row",fail)
    try:
        with pytest.raises(RuntimeError,match="simulated storage failure"):
            catalog.step(threading.Event(),max_entries=20)
        assert catalog.progress() == first
        monkeypatch.setattr(module,"metadata_row",raw)
        state = finish(catalog)
        assert state.finished and state.coverage.count == 55
        assert state.stale and not state.coverage.complete
    finally:
        catalog.close()


def test_replacement_cannot_read_old_volume_during_reset(tmp_path, monkeypatch):
    from lamtools_core.library import progressive_inventory as module
    root = tmp_path / "root"
    root.mkdir()
    (root / "old.txt").touch()
    catalog = ProgressiveInventory(tmp_path / "index.db",str(root))
    finish(catalog)
    root.rename(tmp_path / "old-root")
    root.mkdir()
    (root / "new.txt").touch()
    entered, release = threading.Event(),threading.Event()
    raw = module.metadata_row
    def block(*args):
        entered.set()
        assert release.wait(5)
        return raw(*args)
    monkeypatch.setattr(module,"metadata_row",block)
    try:
        assert catalog.start()
        assert entered.wait(3)
        with pytest.raises(EverythingError) as exc:
            catalog.query(SearchSpec(scope=str(root)),threading.Event())
        assert exc.value.code == "refresh_required"
    finally:
        release.set()
        catalog.close()


def test_completed_snapshot_repairs_mass_deletion_and_rename_in_bounded_batches(tmp_path):
    root = tmp_path / "root"
    old = root / "old-directory"
    old.mkdir(parents=True)
    for i in range(100):
        (old / f"note-{i}.txt").write_bytes(b"a")
    path = tmp_path / "index.db"
    catalog = ProgressiveInventory(path,str(root))
    original = finish(catalog)
    assert original.coverage.count == 101
    catalog.close()
    moved = root / "moved-directory"
    old.rename(moved)
    for i in range(80):
        (moved / f"note-{i}.txt").unlink()
    # Set a deterministic directory timestamp after the fixture mutations.
    # NTFS may defer a directory last-write update until handles close,
    # otherwise the independent scan can straddle a one-second boundary.
    os.utime(moved,(1700000000,1700000000))
    (root / "new file.txt").write_bytes(b"new")
    catalog = ProgressiveInventory(path,str(root))
    try:
        before = catalog.progress()
        assert before.stale and before.repairing and not before.coverage.complete
        assert before.coverage.count == original.coverage.count
        with pytest.raises(EverythingError) as exc:
            catalog.query(SearchSpec(scope=str(root)),threading.Event(),expected_scanned_at=original.coverage.scanned_at)
        assert exc.value.code == "snapshot_changed"
        sweep_steps = 0
        for _ in range(300):
            step = catalog.step(threading.Event(),max_entries=7,max_seconds=3)
            if step.pending == 0 and step.repairing:
                sweep_steps += 1
                assert step.stale and not step.coverage.complete and not step.finished
            if step.finished:
                break
        else:
            pytest.fail("repair did not converge")
        assert sweep_steps >= 10
        assert step.coverage.count == 22 and step.coverage.complete and not step.stale
        spec = SearchSpec(scope=str(root),limit=500)
        page = catalog.query(spec,threading.Event())
        assert page.items == local_search.scan(spec,threading.Event()).hits
    finally:
        catalog.close()


def wait_for_catalog(catalog, predicate, timeout=10):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        state = catalog.progress()
        if predicate(state):
            return state
        time.sleep(.025)
    pytest.fail(f"catalog did not converge: {catalog.progress()!r}, failure={catalog.failure!r}")


@pytest.mark.skipif(os.name != "nt", reason="actual Windows native file notifications")
def test_live_files_subtree_move_pause_repair_and_no_own_db_feedback(tmp_path):
    import time
    root = tmp_path / "root"
    root.mkdir()
    source = root / "old"
    source.mkdir()
    for i in range(125):
        (source / f"note-{i:03}.txt").write_bytes(b"old")
    (root / "root-file.txt").write_bytes(b"old")
    # The catalog can observe its own WAL/SHM. Do not perpetually invalidate.
    catalog = ProgressiveInventory(root / "catalog.db", str(root), live=True)
    spec = SearchSpec(scope=str(root),limit=500)
    try:
        assert catalog.start()
        initial = wait_for_catalog(catalog,lambda p:p.finished and p.coverage.complete and p.coverage.count==127)
        new = root / "new"
        source.rename(new)
        (new / "note-000.txt").unlink()
        (root / "root-file.txt").write_bytes(b"updated-size")
        (root / "file created.txt").write_bytes(b"new")
        def correct(progress):
            if not progress.finished or not progress.coverage.complete:
                return False
            page = catalog.query(spec,threading.Event())
            by_name = {item.name:item for item in page.items}
            return (len(by_name)==127 and "new" in by_name and "old" not in by_name
                    and "note-000.txt" not in by_name and "file created.txt" in by_name
                    and by_name["root-file.txt"].size==12
                    and all(not item.path.startswith(str(source)+os.sep) for item in page.items))
        updated = wait_for_catalog(catalog,correct)
        assert updated.inspected < initial.inspected + 260
        # A case-only rename must publish the new spelling and no duplicate.
        (root / "file created.txt").rename(root / "File Created.txt")
        wait_for_catalog(catalog,lambda p:p.finished and p.coverage.complete and
                         "File Created.txt" in {i.name for i in catalog.query(spec,threading.Event()).items})
        time.sleep(.6)
        quiet = catalog.progress()
        time.sleep(.6)
        assert catalog.progress()==quiet
        assert catalog.pause(3)
        assert catalog.progress().stale and not catalog.progress().coverage.complete
        (root / "root-file.txt").unlink()
        (root / "offline new.txt").write_bytes(b"off")
        assert catalog.start()
        wait_for_catalog(catalog,lambda p:p.finished and p.coverage.complete and
                         "offline new.txt" in {i.name for i in catalog.query(spec,threading.Event()).items})
        actual={i.name for i in catalog.query(spec,threading.Event()).items}
        assert "root-file.txt" not in actual
    finally:
        catalog.close()


def test_live_prune_resumes_across_budget_and_replaced_directory_to_file(tmp_path):
    from lamtools_core.library.file_changes import Change
    root=tmp_path / "root"
    folder=root / "target"
    folder.mkdir(parents=True)
    for i in range(25):
        (folder / f"{i}.txt").touch()
    (root / "target-sibling.txt").touch()
    catalog=ProgressiveInventory(tmp_path/"catalog.db",str(root),live=True)
    finish(catalog)
    for f in folder.iterdir():
        f.unlink()
    folder.rmdir()
    folder.write_bytes(b"replacement")
    try:
        catalog._queue_changes([Change(str(folder),3)])
        state=catalog._apply_events(threading.Event(),max_entries=4)
        assert state.event_pending==1 and not state.coverage.complete
        for _ in range(20):
            state=catalog._apply_events(threading.Event(),max_entries=4)
            if not state.event_pending:
                break
        assert state.finished and state.coverage.complete and state.coverage.count==2
        by_name={i.name:i for i in catalog.query(SearchSpec(scope=str(root)),threading.Event()).items}
        assert set(by_name)=={"target","target-sibling.txt"}
        assert by_name["target"].size==len(b"replacement")
    finally:
        catalog.close()


@pytest.mark.skipif(os.name != "nt", reason="actual Windows notification during build")
def test_live_event_during_open_enumeration_and_loss_repair(tmp_path,monkeypatch):
    import time
    from lamtools_core.library import progressive_inventory as module
    from lamtools_core.library.file_changes import ChangesLost, DirectoryChanges
    root=tmp_path/"root"
    root.mkdir()
    for i in range(300):
        (root/f"note-{i:03}.txt").write_bytes(b"old")
    catalog=ProgressiveInventory(tmp_path/"catalog.db",str(root),live=True)
    entered,release=threading.Event(),threading.Event()
    real_row=module.metadata_row
    def delayed(*args):
        if not entered.is_set():
            entered.set()
            assert release.wait(4)
        return real_row(*args)
    monkeypatch.setattr(module,"metadata_row",delayed)
    inject_loss=threading.Event()
    observed_loss=threading.Event()
    real_drain=DirectoryChanges.drain_events
    def drain(watch):
        if inject_loss.is_set() and not observed_loss.is_set():
            observed_loss.set()
            raise ChangesLost("simulated buffer overflow")
        return real_drain(watch)
    monkeypatch.setattr(DirectoryChanges,"drain_events",drain)
    spec=SearchSpec(scope=str(root),limit=500)
    try:
        catalog.start()
        assert entered.wait(3)
        (root/"note-000.txt").unlink()
        (root/"note-001.txt").rename(root/"renamed.txt")
        (root/"note-299.txt").write_bytes(b"changed")
        (root/"new.txt").touch()
        release.set()
        def correct(state):
            if not state.finished or not state.coverage.complete:
                return False
            actual={i.name:i for i in catalog.query(spec,threading.Event()).items}
            return (len(actual)==300 and "note-000.txt" not in actual and "note-001.txt" not in actual
                    and "renamed.txt" in actual and "new.txt" in actual and actual["note-299.txt"].size==7)
        wait_for_catalog(catalog,correct)
        before=catalog.progress()
        inject_loss.set()
        assert observed_loss.wait(3)
        wait_for_catalog(catalog,lambda p:p.stale and not p.coverage.complete)
        (root/"new.txt").unlink()
        (root/"after-loss.txt").touch()
        wait_for_catalog(catalog,lambda p:p.coverage.complete and p.finished and
                         "after-loss.txt" in {i.name for i in catalog.query(spec,threading.Event()).items})
        assert "new.txt" not in {i.name for i in catalog.query(spec,threading.Event()).items}
        assert catalog.progress().coverage.scanned_at > before.coverage.scanned_at
    finally:
        release.set()
        catalog.close()


def test_delete_does_not_confuse_unicode_search_fold_with_path_identity(tmp_path):
    from lamtools_core.library.file_changes import Change
    root=tmp_path/"root"
    root.mkdir()
    one=root/"straße"
    other=root/"strasse"
    one.mkdir(); other.mkdir()
    (one/"one.txt").touch()
    (other/"other.txt").touch()
    catalog=ProgressiveInventory(tmp_path/"index.db",str(root),live=True)
    try:
        finish(catalog)
        (one/"one.txt").unlink()
        one.rmdir()
        catalog._queue_changes([Change(str(one),2)])
        state=catalog._apply_events(threading.Event())
        assert state.coverage.count==2
        assert {i.name for i in catalog.query(SearchSpec(scope=str(root)),threading.Event()).items}=={"strasse","other.txt"}
    finally:
        catalog.close()


@pytest.mark.skipif(os.name != "nt", reason="actual Windows native notifications")
def test_live_ordinary_file_updates_do_not_rescan_parent(tmp_path,monkeypatch):
    root=tmp_path/"root"
    root.mkdir()
    for i in range(300):
        (root/f"item-{i:03}.txt").write_bytes(b"old")
    catalog=ProgressiveInventory(tmp_path/"catalog.db",str(root),live=True)
    try:
        catalog.start()
        initial=wait_for_catalog(catalog,lambda p:p.finished and p.coverage.complete)
        real=os.scandir
        opened=[]
        def track(path):
            opened.append(str(path))
            return real(path)
        monkeypatch.setattr(os,"scandir",track)
        (root/"item-000.txt").write_bytes(b"new text")
        (root/"item-001.txt").unlink()
        (root/"item-new.txt").touch()
        def correct(p):
            hits={i.name:i for i in catalog.query(SearchSpec(scope=str(root),limit=500),threading.Event()).items}
            return (p.finished and p.coverage.complete and hits["item-000.txt"].size==8
                    and "item-new.txt" in hits and "item-001.txt" not in hits)
        updated=wait_for_catalog(catalog,correct)
        assert updated.inspected==initial.inspected and str(root) not in opened
        assert updated.coverage.count==300
    finally:
        catalog.close()


def test_global_catalog_sorts_and_paginates_one_snapshot(tmp_path):
    from dataclasses import replace
    from lamtools_core.library.file_changes import Change
    a=tmp_path/"volume-a"; a.mkdir()
    b=tmp_path/"volume-b"; b.mkdir()
    for root,names in [(a,["alfa","charlie","echo"]),(b,["bravo","delta","foxtrot"])]:
        for name in names: (root/(name+".txt")).touch()
    db=tmp_path/"catalog.db"
    first=ProgressiveInventory(db,str(a))
    second=ProgressiveInventory(db,str(b))
    try:
        finish(first)
        finish(second)
        roots={first.root:first._identity,second.root:second._identity}
        spec=SearchSpec(limit=2,sort="name")
        page=first.index.search(spec,catalog_roots=roots)
        assert page.coverage.complete and page.snapshot_total==6
        assert [x.name for x in page.items]==["alfa.txt","bravo.txt"]
        middle=first.index.search(replace(spec,offset=2),catalog_roots=roots,expected_generation=page.generation)
        assert [x.name for x in middle.items]==["charlie.txt","delta.txt"]
        last=first.index.search(replace(spec,offset=4),catalog_roots=roots,expected_generation=page.generation)
        assert [x.name for x in last.items]==["echo.txt","foxtrot.txt"]
        # Updating the older catalog must invalidate the global page even
        # when the other volume has the greatest scanned_at timestamp.
        with first.index._connect() as conn:
            conn.execute("UPDATE coverage SET scanned_at=scanned_at+100000 WHERE scope=?",(second.scope,))
        old=first.index.search(spec,catalog_roots=roots)
        first._queue_changes([Change(str(a/"alfa.txt"),3)])
        first._apply_events(threading.Event())
        now=first.index.search(spec,catalog_roots=roots)
        assert now.coverage.scanned_at==old.coverage.scanned_at and now.generation!=old.generation
        with pytest.raises(EverythingError) as exc:
            first.index.search(replace(spec,offset=2),catalog_roots=roots,expected_generation=old.generation)
        assert exc.value.code=="snapshot_changed"
        # Disconnected or swapped volume is excluded, never mistaken for
        # the currently mounted volume even if the drive letter is reused.
        partial=first.index.search(SearchSpec(limit=20),catalog_roots={first.root:first._identity,second.root:None})
        assert partial.snapshot_total==3 and not partial.coverage.complete and partial.stale
        assert partial.unavailable_roots==(second.root,)
        replaced=first.index.search(SearchSpec(limit=20),catalog_roots={first.root:first._identity,second.root:"other-volume"})
        assert replaced.items==partial.items and replaced.unavailable_roots==(second.root,)
        assert first.index.search(SearchSpec(limit=20),catalog_roots={first.root:None,second.root:None}).snapshot_total==0
    finally:
        first.close(); second.close()


def test_multi_root_owner_shared_sql_lifecycle_and_disconnected_scope(tmp_path):
    import time
    from lamtools_core.library.progressive_inventory import LocalCatalogs
    first=tmp_path/"root-a"; first.mkdir()
    second=tmp_path/"root-b"; second.mkdir()
    missing=tmp_path/"missing"
    (first/"one.txt").touch(); (second/"two.txt").touch()
    with pytest.raises(ValueError,match="overlap"):
        LocalCatalogs(tmp_path/"overlap.db",[str(first),str(first/"nested")])
    manager=LocalCatalogs(tmp_path/"global.db",[str(first),str(second),str(missing)],live=False)
    try:
        manager.start()
        end=time.monotonic()+5
        while time.monotonic()<end:
            progress=manager.progress()
            if all(x is not None and x.finished for x in [progress[str(first)],progress[str(second)]]):
                break
            time.sleep(.02)
        else:
            pytest.fail("multi-root catalog did not finish")
        page=manager.query(SearchSpec(limit=10),threading.Event())
        assert {i.name for i in page.items}=={"one.txt","two.txt"} and page.unavailable_roots==(str(missing),)
        assert not page.coverage.complete
        assert [i.name for i in manager.query(SearchSpec(scope=str(first),limit=10),threading.Event()).items]==["one.txt"]
        # Disconnect a root, then recreate its path with a different identity.
        second.rename(tmp_path/"disconnected")
        disconnected=manager.query(SearchSpec(limit=10),threading.Event())
        assert disconnected.snapshot_total==1 and set(disconnected.unavailable_roots)=={str(second),str(missing)}
        second.mkdir(); (second/"replacement.txt").touch()
        replacement=manager.query(SearchSpec(limit=10),threading.Event())
        assert replacement.items==disconnected.items
        with pytest.raises(EverythingError) as exc:
            manager.query(SearchSpec(limit=10),threading.Event(),expected_generation=page.generation)
        assert exc.value.code=="snapshot_changed"
        with sqlite3.connect(manager.path) as db:
            assert db.execute("SELECT count(*) FROM files").fetchone()[0]==2
    finally:
        manager.close()


def test_global_name_merge_matches_individual_catalogs_for_filters_and_ties(tmp_path):
    from dataclasses import replace
    db=tmp_path/"merged.db"
    catalogs=[]
    try:
        for label in ("alpha", "beta", "gamma"):
            root=tmp_path/label; root.mkdir()
            (root/"Notes").mkdir()
            for folder in (root, root/"Notes"):
                for name in ("Same.txt", "alpha.txt", "zeta.md", "BETA.txt", "unicode-资料.txt"):
                    (folder/name).touch()
            catalog=ProgressiveInventory(db,str(root))
            catalogs.append(catalog)
            finish(catalog)
        roots={c.root:c._identity for c in catalogs}
        index=catalogs[0].index
        for kwargs in ({}, {"query":"Same"}, {"query":"*.txt"},
                       {"query":"BETA", "case_sensitive":True}, {"kinds":["folder"]}, {"extensions":["txt"],"size_max":0}, {"query":"Notes","match_path":True}):
            for descending in (False, True):
                spec=SearchSpec(limit=5,sort="name",descending=descending,**kwargs)
                hits=[]
                for c in catalogs:
                    hits.extend(index.search(replace(spec,scope=c.root,limit=500),
                        catalog_root=c.root,catalog_identity=c._identity).items)
                expected=sorted(hits,key=lambda x:(x.name.casefold(),x.path.casefold(),x.path),reverse=descending)
                first=index.search(spec,catalog_roots=roots)
                assert first.snapshot_total==len(expected)
                found=[]
                for offset in range(0,len(expected)+5,5):
                    page=index.search(replace(spec,offset=offset),catalog_roots=roots,expected_generation=first.generation)
                    assert page.snapshot_total==len(expected)
                    found.extend(page.items)
                assert found==expected
    finally:
        for c in catalogs:
            c.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows strong file identities")
@pytest.mark.asyncio
async def test_native_sparse_asset_filters_use_identity_candidates_and_validate_live_files(tmp_path, monkeypatch, store):
    import asyncio
    import time
    from lamtools_core.library.service import LibraryFileService
    from lamtools_core.app.core_db import CoreFileAsset
    a=tmp_path/"root-a"; a.mkdir(); b=tmp_path/"root-b"; b.mkdir()
    for n in range(1200):
        (a/f"entry-{n:04}.txt").touch()
    original=b/"entry-z-favorite.txt"; original.write_text("saved",encoding="utf8")
    saved=await store.update_path(str(original),favorite=True,tags=["saved"],rating=5)
    alias=b/"entry-y-link.txt"; os.link(original,alias)
    other=b/"entry-x-other.txt"; other.touch()
    # Favorite after indexing an existing path is replaced before the watcher
    # updates the hint; include the saved path as well as strong identities.
    provider=EverythingProvider()
    def forbidden(*args,**kwargs):
        pytest.fail("native search touched Everything")
    monkeypatch.setattr(provider,"search",forbidden)
    service=LibraryFileService(store,provider,inventory_path=tmp_path/"data"/"inventory.db",catalog_roots=(str(a),str(b)))
    observed=[]
    original_lookup=store.assets_for_paths
    async def observe(paths):
        observed.extend(paths)
        return await original_lookup(paths)
    monkeypatch.setattr(store,"assets_for_paths",observe)
    try:
        await service.start_engine()
        end=time.monotonic()+15
        while time.monotonic()<end:
            if (await service.status())["state"]=="ready": break
            await asyncio.sleep(.03)
        else: pytest.fail("native catalog did not converge")
        args={"query":"entry","favorite_only":True,"tags":["saved"],"rating_min":5,"resumable":True,"limit":1}
        first=await service.search(args)
        assert first["snapshot_total"]==1203 and first["items"][0]["path"]==str(alias)
        assert first["has_more"] and first["cursor"] and len(observed)==2
        second=await service.search({**args,"offset":1,"cursor":first["cursor"]})
        assert second["total"]==2 and second["items"][0]["asset"]["asset_id"]==saved["asset_id"]
        assert (await store.get(saved["asset_id"])).path==str(original)
        # An asset-filter mutation changes the candidate set, invalidating a
        # continuation instead of silently skipping or duplicating items.
        await store.update_path(str(other),favorite=True,tags=["saved"],rating=5)
        assert (await service.search({**args,"offset":1,"cursor":first["cursor"]}))["error"]["code"]=="invalid_search_cursor"
        # Unknown hints remain eligible and are resolved against current FS;
        # stale/mismatching hints must never confer asset ownership.
        cat=service.catalog
        assert cat is not None
        assert await asyncio.to_thread(cat.pause,3)
        with cat.index._connect() as db:
            db.execute("UPDATE files SET asset_identity=NULL WHERE path=?",(str(alias),))
            db.execute("UPDATE files SET asset_identity=? WHERE path=?",(saved["identity_key"],str(a/"entry-0000.txt")))
        result=await service.search({**args,"limit":10})
        assert {x["path"] for x in result["items"]}=={str(original),str(alias),str(other)}
        replaced=a/"entry-0001.txt"
        replaced.rename(tmp_path/"previous-object.txt")
        replaced.write_text("new file",encoding="utf8")
        replacement=await store.update_path(str(replaced),favorite=True,tags=["saved"],rating=5)
        result=await service.search({**args,"limit":10})
        assert {x["path"] for x in result["items"]}=={str(original),str(alias),str(other),str(replaced)}
        assert next(x for x in result["items"] if x["path"]==str(replaced))["asset"]["asset_id"]==replacement["asset_id"]
        # A large old/unknown catalog falls back to the original page query;
        # it must not collect or count every uncertain candidate in memory.
        with cat.index._connect() as db:
            db.execute("UPDATE files SET asset_identity=NULL")
        keys=await store.matching_catalog_keys(["saved"],5,True)
        assert keys is not None
        spec=SearchSpec(query="entry",limit=20,sort="name")
        assert cat.query(spec,threading.Event(),asset_keys=keys)==cat.query(spec,threading.Event())
        # Legacy identity stays on the conservative scan route.
        stat=other.stat()
        async with store.session_factory() as db:
            rows=await store.get_by_path(str(other))
            row=await db.get(CoreFileAsset,rows.asset_id)
            row.identity_key=f"{stat.st_size >> 32:08x}:{stat.st_ino & 0xffffffff:08x}00000000"
            await db.commit()
        assert await store.matching_catalog_keys(["saved"],5,True) is None
    finally:
        await service.close()

@pytest.mark.skipif(os.name != "nt", reason="actual Windows notification burst")
def test_live_large_rename_burst_does_not_force_a_volume_rescan(tmp_path, monkeypatch):
    from lamtools_core.library.file_changes import ChangesLost, DirectoryChanges
    root = tmp_path / "root"
    root.mkdir()
    folder = root / "batch"
    folder.mkdir()
    names = [f"{i:04d}-" + "x" * 110 + ".txt" for i in range(550)]
    for name in names:
        (folder / name).touch()
    catalog = ProgressiveInventory(tmp_path / "catalog.db", str(root), live=True)
    gate, entered, release = threading.Event(), threading.Event(), threading.Event()
    losses = []
    raw_drain = DirectoryChanges.drain_events

    def drain(watch):
        if gate.is_set() and not entered.is_set():
            entered.set()
            assert release.wait(15)
        try:
            return raw_drain(watch)
        except ChangesLost as exc:
            losses.append(str(exc))
            raise

    monkeypatch.setattr(DirectoryChanges, "drain_events", drain)
    try:
        catalog.start()
        initial = wait_for_catalog(catalog, lambda p: p.finished and p.coverage.complete)
        gate.set()
        assert entered.wait(3)
        for name in names:
            (folder / name).rename(folder / ("new-" + name))
        release.set()
        spec = SearchSpec(scope=str(root), query="new-*.txt", limit=1000)
        def correct(p):
            return (p.finished and p.coverage.complete and
                    catalog.query(spec, threading.Event()).snapshot_total == len(names))
        final = wait_for_catalog(catalog, correct, timeout=20)
        assert not losses, losses
        assert final.inspected == initial.inspected  # only delta, no re-enumeration
        assert final.coverage.count == len(names) + 1
    finally:
        release.set()
        catalog.close()


def test_global_browse_count_matches_partial_roots_and_scoped_filters(tmp_path, monkeypatch):
    from contextlib import contextmanager
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    (a / "child").mkdir()
    (a / "child" / "one.txt").touch()
    (a / "two.txt").touch()
    (b / "three.txt").touch()
    db = tmp_path / "catalog.db"
    first = ProgressiveInventory(db, str(a))
    second = ProgressiveInventory(db, str(b))
    try:
        finish(first); finish(second)
        roots = {first.root: first._identity, second.root: second._identity}
        index = first.index
        connect = index._connect
        statements = []

        @contextmanager
        def tracing():
            with connect() as conn:
                conn.set_trace_callback(statements.append)
                yield conn

        monkeypatch.setattr(index, "_connect", tracing)
        assert index.search(SearchSpec(), catalog_roots=roots).snapshot_total == 4
        assert index.search(SearchSpec(), catalog_roots={**roots, second.root: None}).snapshot_total == 3
        assert not any("count(*)" in sql.lower() for sql in statements)
        statements.clear()
        scoped = index.search(SearchSpec(scope=str(a / "child")), catalog_root=first.root,
                              catalog_identity=first._identity)
        assert scoped.snapshot_total == 1
        assert index.search(SearchSpec(extensions=["txt"]), catalog_roots=roots).snapshot_total == 3
        assert sum("count(*)" in sql.lower() for sql in statements) == 2
    finally:
        first.close(); second.close()

@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive path identity")
def test_scoped_search_does_not_merge_unicode_fold_equivalent_siblings(tmp_path):
    root = tmp_path / "root"
    first = root / "straße"
    second = root / "strasse"
    first.mkdir(parents=True)
    second.mkdir()
    nested = first / "nested"
    nested.mkdir()
    (first / "a.txt").touch()
    (nested / "b.txt").touch()
    (second / "foreign.txt").touch()
    catalog = ProgressiveInventory(tmp_path / "index.db", str(root))
    try:
        finish(catalog)
        assert first.name.casefold() == second.name.casefold()
        cancel = threading.Event()
        # Case-insensitive lookup still resolves the requested actual folder.
        for target in (first, root / "STRAßE"):
            spec = SearchSpec(scope=str(target), query=".txt", limit=1)
            page = catalog.query(spec, cancel)
            assert page.snapshot_total == 2
            assert [hit.name for hit in page.items] == ["a.txt"]
            following = catalog.query(
                SearchSpec(scope=str(target), query=".txt", limit=1, offset=1),
                cancel, expected_scanned_at=page.coverage.scanned_at)
            assert [hit.name for hit in following.items] == ["b.txt"]
        other = catalog.query(SearchSpec(scope=str(second)), cancel)
        assert other.snapshot_total == 1
        assert [hit.name for hit in other.items] == ["foreign.txt"]
        # Global fuzzy search behavior remains intentionally broad.
        global_page = catalog.query(SearchSpec(scope=str(root), query=".txt"), cancel)
        assert global_page.snapshot_total == 3
    finally:
        catalog.close()

@pytest.mark.skipif(os.name != "nt", reason="Windows actual Library route")
@pytest.mark.asyncio
async def test_registered_scoped_library_excludes_fold_equivalent_sibling(tmp_path, store):
    from lamtools_core.app.operation_catalog import OperationCatalog
    from lamtools_core.library.operations import register_library_operations
    from lamtools_core.library.service import LibraryFileService
    from lamtools_core.library.progressive_inventory import LocalCatalogs

    root = tmp_path / "root"
    first, second = root / "straße", root / "strasse"
    first.mkdir(parents=True); second.mkdir()
    (first / "a.txt").touch()
    (first / "b.txt").touch()
    (second / "foreign.txt").touch()
    path = tmp_path / "inventory.db"
    service = LibraryFileService(store, EverythingProvider(), inventory_path=path,
                                 catalog_roots=(str(root),))
    owner = LocalCatalogs(tmp_path / "catalog.db", [str(root)], live=False)
    # Use the actual catalog query path, with a deterministic foreground build.
    owner._catalogs[owner.roots[0]] = catalog = ProgressiveInventory(owner.path, str(root))
    service.catalog = owner
    rpc = OperationCatalog()
    register_library_operations(rpc, service=service)
    try:
        finish(catalog)
        args = {"query": ".txt", "scope": str(first), "limit": 1, "resumable": True}
        page = (await rpc.execute("libraryfs.search", args)).payload
        assert page["snapshot_total"] == 2
        assert [item["name"] for item in page["items"]] == ["a.txt"]
        assert page["cursor"].startswith("catalog:")
        next_page = (await rpc.execute("libraryfs.search", {**args, "offset": 1, "cursor": page["cursor"]})).payload
        assert next_page["snapshot_total"] == 2
        assert [item["name"] for item in next_page["items"]] == ["b.txt"]
    finally:
        await service.close()
